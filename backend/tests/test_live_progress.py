"""Progress made in a worker process, shown live by the API process."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial

import pytest
from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError as RedisConnectionError

from app import events, main, queue, worker
from app.config import Settings
from app.database import JobStore
from app.main import create_app
from app.models import JobStatus

EVENT = {"job_id": "j1", "status": "synthesizing", "progress": 60, "stage_message": "กำลังทำ", "error": None}


class _FakeRedis:
    """Publish and subscribe on one channel, with the message shapes of redis-py."""

    def __init__(self, failed_connections: int = 0) -> None:
        self.failed_connections = failed_connections
        self.listeners: list[asyncio.Queue[dict]] = []

    async def publish(self, channel: str, data: str) -> None:
        assert channel == events.EVENTS_CHANNEL
        for listener in self.listeners:
            listener.put_nowait({"type": "message", "data": data.encode()})

    def pubsub(self) -> _FakePubSub:
        return _FakePubSub(self)

    async def aclose(self) -> None:
        assert not self.listeners, "the relay must stop before its connection pool closes"


class _FakePubSub:
    def __init__(self, redis: _FakeRedis) -> None:
        self.redis = redis
        self.inbox: asyncio.Queue[dict] = asyncio.Queue()

    async def __aenter__(self) -> _FakePubSub:
        return self

    async def __aexit__(self, *_) -> None:
        if self.inbox in self.redis.listeners:
            self.redis.listeners.remove(self.inbox)

    async def subscribe(self, _channel: str) -> None:
        if self.redis.failed_connections:
            self.redis.failed_connections -= 1
            raise RedisConnectionError("redis is down")
        self.inbox.put_nowait({"type": "subscribe", "data": 1})
        self.redis.listeners.append(self.inbox)

    async def get_message(self, timeout: float) -> dict | None:
        try:
            return await asyncio.wait_for(self.inbox.get(), timeout)
        except TimeoutError:
            return None

    async def ping(self) -> None:
        self.inbox.put_nowait({"type": "pong", "data": b""})


async def _create_job(store: JobStore) -> None:
    await store.create_job(job_id="j1", title="t", source_name="n", source_type="text", config_dict={})


def _wait_for(condition: Callable[[], object]) -> None:
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline
        time.sleep(0.01)


def test_worker_progress_is_streamed_without_asking_the_database(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    redis = _FakeRedis()

    async def _fake_pool(*args, **kwargs) -> _FakeRedis:
        return redis

    settings = Settings(data_dir=tmp_path, queue_backend="redis", worker_metrics_port=0)
    monkeypatch.setattr(queue, "create_pool", _fake_pool)
    monkeypatch.setattr(worker, "get_settings", lambda: settings)
    monkeypatch.setattr(main, "PROGRESS_CHECK_SEC", 20)  # longer than this test waits for the stream

    with TestClient(create_app(settings=settings)) as client, ThreadPoolExecutor() as threads:
        ctx: dict = {"redis": redis}
        client.portal.call(worker.startup, ctx)
        client.portal.call(_create_job, ctx["store"])
        _wait_for(lambda: redis.listeners)

        stream = threads.submit(lambda: client.get("/api/jobs/j1/events").text)
        _wait_for(lambda: client.app.state.store._subscribers)
        for status, progress in ((JobStatus.SYNTHESIZING, 60), (JobStatus.COMPLETED, 100)):
            client.portal.call(
                partial(ctx["store"].update_progress, "j1", status=status, progress=progress, stage_message="x")
            )
        lines = stream.result(timeout=10).splitlines()

    seen = [json.loads(line[6:]) for line in lines if line.startswith("data: ")]
    assert [e["status"] for e in seen] == ["queued", "synthesizing", "completed"]


def test_stream_catches_up_when_an_event_gets_lost(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "PROGRESS_CHECK_SEC", 0.05)
    settings = Settings(data_dir=tmp_path, tts_engine="mock")
    with TestClient(create_app(settings=settings)) as client:
        other_process = JobStore(settings.db_path)
        asyncio.run(_create_job(other_process))
        finish = partial(
            other_process.update_progress, "j1", status=JobStatus.COMPLETED, progress=100, stage_message="x"
        )
        threading.Timer(0.3, lambda: asyncio.run(finish())).start()

        assert '"completed"' in client.get("/api/jobs/j1/events").text


async def test_relay_reconnects_and_keeps_an_idle_connection_open(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(events, "RECONNECT_WAIT_SEC", 0)
    monkeypatch.setattr(events, "IDLE_PING_SEC", 0.01)
    redis = _FakeRedis(failed_connections=2)
    received: asyncio.Queue[dict] = asyncio.Queue()
    relay = asyncio.create_task(events.relay_progress(redis, received.put_nowait))

    async with asyncio.timeout(5):
        while not redis.listeners:
            await asyncio.sleep(0)
        await asyncio.sleep(0.05)  # idle long enough for a few pings
        await events.publish_progress(redis, EVENT)
        assert await received.get() == EVENT

        await redis.publish(events.EVENTS_CHANNEL, "not json")
        while redis.listeners:  # it drops the connection, and must come back
            await asyncio.sleep(0)
        while not redis.listeners:
            await asyncio.sleep(0)
        await events.publish_progress(redis, EVENT)
        assert await received.get() == EVENT
    relay.cancel()


@pytest.mark.parametrize("failure", ["refuses", "hangs"])
async def test_job_goes_on_when_progress_cannot_be_published(
    tmp_path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    class _BrokenRedis:
        async def publish(self, *_) -> None:
            if failure == "refuses":
                raise RedisConnectionError("redis is down")
            await asyncio.sleep(60)

    monkeypatch.setattr(events, "PUBLISH_TIMEOUT_SEC", 0.05)
    store = JobStore(tmp_path / "jobs.db")
    await store.init()
    await _create_job(store)
    store.publish = partial(events.publish_progress, _BrokenRedis())

    async with asyncio.timeout(5):
        await store.update_progress("j1", status=JobStatus.SCRIPTING, progress=32, stage_message="x")

    assert (await store.get_job_progress("j1"))["progress"] == 32
