"""API and workers with a disk each: everything they share goes through Redis, the database and S3."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pymupdf
import pytest
from arq import Retry
from fastapi.testclient import TestClient
from prometheus_client import REGISTRY

from app import queue, storage, worker
from app.config import Settings
from app.database import JobStore
from app.main import create_app
from app.services import pipeline

USER_KEY = "user-secret-key"


def _pdf(text: str) -> bytes:
    with pymupdf.open() as doc:
        doc.new_page().insert_text((40, 40), text, fontsize=9)
        return doc.tobytes()


class _Cloud:
    """The API, and the two workers on other machines. S3 is a dict, Redis a list per queue."""

    def __init__(self, tmp_path: Path) -> None:
        shared = {
            "queue_backend": "redis",
            "tts_engine": "mock",
            "storage_backend": "s3",
            "s3_endpoint_url": "http://minio:9000",
            "s3_access_key_id": "id",
            "s3_secret_access_key": "secret",
        }
        self.api_settings = Settings(data_dir=tmp_path / "api", **shared)
        self.worker_settings = Settings(data_dir=tmp_path / "worker", **shared)
        self.objects: dict[str, bytes] = {}
        self.queued: dict[str, list[tuple[str, dict]]] = {queue.TEXT_QUEUE: [], queue.AUDIO_QUEUE: []}
        self.arq_ids: list[str | None] = []
        self.gemini_keys: list[str | None] = []
        self.failures = 0  # how many of the next S3 requests fail
        self.redis_down = False

    def answer(self, request: httpx.Request) -> httpx.Response:
        if request.url.host != "minio":
            self.gemini_keys.append(request.headers.get("x-goog-api-key"))
            return httpx.Response(500)
        if self.failures:
            self.failures -= 1
            return httpx.Response(503)
        key = request.url.path.removeprefix("/podthai-audio").removeprefix("/")
        if not key:
            prefix = parse_qs(request.url.query.decode())["prefix"][0]
            found = "".join(f"<Contents><Key>{k}</Key></Contents>" for k in self.objects if k.startswith(prefix))
            return httpx.Response(200, text=f"<ListBucketResult>{found}</ListBucketResult>")
        if request.method == "PUT":
            self.objects[key] = request.content
        elif request.method == "DELETE":
            self.objects.pop(key, None)
        elif key not in self.objects:
            return httpx.Response(404)
        # A stream, because the API relays audio without reading it first
        return httpx.Response(200, stream=httpx.ByteStream(self.objects.get(key, b"")))

    async def enqueue_job(
        self, name: str, *, _queue_name: str, _job_id: str | None = None, **kwargs
    ) -> None:
        if self.redis_down:
            raise ConnectionError("redis is down")
        self.queued[_queue_name].append((name, kwargs))
        self.arq_ids.append(_job_id)

    async def aclose(self) -> None:
        pass

    def _run_one(self, worker_settings: dict, job_try: int) -> None:
        name, kwargs = self.queued[worker_settings["queue_name"]][-1]
        [function] = [f for f in worker_settings["functions"] if f.__name__ == name]
        store = JobStore(self.api_settings.db_path)
        ctx = {"settings": self.worker_settings, "store": store, "redis": self, "job_try": job_try}
        asyncio.run(function(ctx, **kwargs))
        self.queued[worker_settings["queue_name"]].pop()  # like ARQ, only once the job has ended

    def run_text_worker(self, job_try: int = 1) -> None:
        self._run_one(worker.TextWorkerSettings, job_try)

    def run_audio_worker(self, job_try: int = 1) -> None:
        self._run_one(worker.AudioWorkerSettings, job_try)

    def files_on_disk(self) -> list[str]:
        folders = (self.api_settings.jobs_dir, self.worker_settings.jobs_dir)
        return [p.name for folder in folders for p in folder.rglob("*")]


@pytest.fixture
def cloud(tmp_path, monkeypatch: pytest.MonkeyPatch) -> _Cloud:
    cloud = _Cloud(tmp_path)

    async def _fake_pool(*_args, **_kwargs) -> _Cloud:
        return cloud

    real_client = httpx.AsyncClient
    transport = httpx.MockTransport(cloud.answer)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real_client(transport=transport, **kwargs))
    monkeypatch.setattr(queue, "create_pool", _fake_pool)
    monkeypatch.setattr(storage, "_RETRY_WAITS_SEC", (0, 0))
    return cloud


@pytest.fixture
def client(cloud: _Cloud) -> Iterator[TestClient]:
    with TestClient(create_app(settings=cloud.api_settings)) as client:
        yield client


def _upload_pdf(client: TestClient, config_json: str = "{}") -> httpx.Response:
    files = {"file": ("paper.pdf", _pdf("Alpha paper measured a latency of 42 ms."), "application/pdf")}
    return client.post("/api/jobs/pdf", files=files, data={"config_json": config_json})


def test_episode_from_two_pdfs_and_a_user_key(cloud: _Cloud, client: TestClient) -> None:
    files = [
        ("files", (f"{name}.pdf", _pdf(f"{name} paper measured a latency of 42 ms."), "application/pdf"))
        for name in ("Alpha", "Bravo")
    ]
    config = f'{{"llm_provider": "gemini", "llm_api_key": "{USER_KEY}"}}'
    job_id = client.post("/api/jobs/multi-pdf", files=files, data={"config_json": config}).json()["id"]

    assert sorted(cloud.objects) == [f"inputs/{job_id}/{n}" for n in (".key_share", "source_1.pdf", "source_2.pdf")]
    for place in (repr(cloud.queued), repr(cloud.objects)):  # neither place alone gives the key away
        assert USER_KEY not in place and USER_KEY.encode().hex() not in place
    assert client.get(f"/api/jobs/{job_id}/script").status_code == 404

    cloud.run_text_worker()

    # The documents and the key are gone before the audio starts, and its job says only which episode to read.
    assert cloud.objects == {}
    assert cloud.queued == {"podthai:text": [], "podthai:audio": [("arq_run_audio_stage", {"job_id": job_id})]}
    job = client.get(f"/api/jobs/{job_id}").json()
    assert (job["status"], job["audio_url"]) == ("synthesizing", None)

    cloud.run_audio_worker()

    job = client.get(f"/api/jobs/{job_id}").json()
    assert (job["status"], job["error"]) == ("completed", None)
    metrics = job["metrics"]
    assert (metrics["source_documents_count"], metrics["llm_fallback_triggered"]) == (2, True)
    assert [s["stage"] for s in metrics["stages"]] == [
        "extracting", "cleaning", "scripting", "synthesizing", "stitching",
    ]
    assert metrics["total_duration_sec"] >= sum(s["duration_ms"] for s in metrics["stages"]) / 1000 - 0.05
    assert cloud.gemini_keys and set(cloud.gemini_keys) == {USER_KEY}
    assert list(cloud.objects) == [f"episodes/{job_id}/podcast.mp3"]  # the documents are gone
    assert cloud.files_on_disk() == []

    assert client.get(f"/api/jobs/{job_id}/audio").content == cloud.objects[f"episodes/{job_id}/podcast.mp3"]
    assert job["title"] in client.get(f"/api/jobs/{job_id}/script?format=md").text
    assert client.get(f"/api/jobs/{job_id}/script?format=json").json()["turns"] == job["script_turns"]


def test_deleting_a_waiting_job_removes_its_document_and_never_stores_audio(
    cloud: _Cloud, client: TestClient
) -> None:
    text_job = client.post("/api/jobs/text", json={"text": "ทดสอบการลบงานที่ยังรอคิวอยู่ " * 5}).json()["id"]
    assert client.delete(f"/api/jobs/{text_job}").status_code == 204
    cloud.run_text_worker()
    assert cloud.objects == {}

    pdf_job = _upload_pdf(client).json()["id"]
    assert list(cloud.objects) == [f"inputs/{pdf_job}/source.pdf"]
    assert client.delete(f"/api/jobs/{pdf_job}").status_code == 204
    assert cloud.objects == {}
    cloud.run_text_worker()
    assert cloud.queued == {"podthai:text": [], "podthai:audio": []}
    assert cloud.files_on_disk() == []


def test_short_s3_failure_is_retried_and_a_long_one_is_reported(cloud: _Cloud, client: TestClient) -> None:
    cloud.failures = 1
    job_id = _upload_pdf(client).json()["id"]
    cloud.failures = 1
    cloud.run_text_worker()
    cloud.failures = 1
    cloud.run_audio_worker()
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "completed"

    cloud.failures = 99
    reply = _upload_pdf(client)
    assert (reply.status_code, "S3" in reply.json()["detail"]) == (502, True)
    reply = client.post(
        "/api/jobs/text", json={"text": "ก" * 50, "config": {"llm_provider": "gemini", "llm_api_key": "k"}}
    )
    assert reply.status_code == 502
    assert [job["id"] for job in client.get("/api/jobs").json()] == [job_id]  # nothing left waiting forever
    assert cloud.queued == {"podthai:text": [], "podthai:audio": []}


def test_audio_that_cannot_be_uploaded_fails_the_job(cloud: _Cloud, client: TestClient) -> None:
    job_id = client.post("/api/jobs/text", json={"text": "ทดสอบการอัปโหลดเสียงไม่สำเร็จ " * 5}).json()["id"]
    cloud.run_text_worker()
    cloud.failures = 99
    cloud.run_audio_worker(job_try=worker.MAX_TRIES)
    job = client.get(f"/api/jobs/{job_id}").json()
    assert (job["status"], job["audio_url"]) == ("failed", None)
    assert "S3" in job["error"] and "minio" not in job["error"]
    assert cloud.files_on_disk() == []


# --- Between the text worker and the audio worker ---


def _finished(status: str) -> float:
    return REGISTRY.get_sample_value("podcast_jobs_completed_total", {"status": status}) or 0.0


def _create_gemini_job(client: TestClient) -> str:
    config = {"length": "quick", "llm_provider": "gemini", "llm_api_key": USER_KEY}
    return client.post("/api/jobs/text", json={"text": "ทดสอบการส่งงานต่อระหว่างคิว " * 5, "config": config}).json()["id"]


def _break_tts(monkeypatch: pytest.MonkeyPatch, failures: int) -> None:
    real_synthesize = pipeline.synthesize_chunk
    left = failures

    async def _synthesize(**kwargs):
        nonlocal left
        if left:
            left -= 1
            raise RuntimeError("tts down")
        return await real_synthesize(**kwargs)

    monkeypatch.setattr(pipeline, "synthesize_chunk", _synthesize)


def test_tts_failure_repeats_only_the_audio(
    cloud: _Cloud, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    completed, failed = _finished("completed"), _finished("failed")
    job_id = _create_gemini_job(client)
    cloud.run_text_worker()
    script = client.get(f"/api/jobs/{job_id}").json()["script_turns"]
    llm_calls = len(cloud.gemini_keys)

    _break_tts(monkeypatch, failures=1)
    with pytest.raises(Retry):
        cloud.run_audio_worker()
    waiting = client.get(f"/api/jobs/{job_id}").json()
    assert (waiting["status"], waiting["error"]) == ("synthesizing", None)  # not failed: it will come back
    assert "รอลองใหม่" in waiting["stage_message"]
    assert (_finished("completed"), _finished("failed")) == (completed, failed)

    cloud.run_audio_worker(job_try=2)
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "completed"
    assert [t["raw_text"] for t in job["script_turns"]] == [t["raw_text"] for t in script]
    assert len(job["metrics"]["stages"]) == 5
    assert len(cloud.gemini_keys) == llm_calls == 1
    assert (_finished("completed"), _finished("failed")) == (completed + 1, failed)
    assert REGISTRY.get_sample_value("podcast_active_jobs") == 0


def test_last_failed_try_is_reported_once(
    cloud: _Cloud, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    failed = _finished("failed")
    job_id = _create_gemini_job(client)
    cloud.run_text_worker()
    _break_tts(monkeypatch, failures=99)
    for job_try in (1, 2):
        with pytest.raises(Retry):
            cloud.run_audio_worker(job_try)
    cloud.run_audio_worker(job_try=3)
    job = client.get(f"/api/jobs/{job_id}").json()
    assert (job["status"], job["error"]) == ("failed", "tts down")
    assert _finished("failed") == failed + 1


def test_edited_script_is_retried_without_a_text_worker(
    cloud: _Cloud, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = _create_gemini_job(client)
    cloud.run_text_worker()
    cloud.run_audio_worker()
    turns = client.get(f"/api/jobs/{original}").json()["script_turns"]

    edited = client.post(f"/api/jobs/{original}/resynthesize", json={"turns": turns}).json()["id"]
    assert cloud.queued["podthai:text"] == []
    assert USER_KEY not in repr(cloud.queued["podthai:audio"])
    _break_tts(monkeypatch, failures=1)
    with pytest.raises(Retry):
        cloud.run_audio_worker()
    cloud.run_audio_worker(job_try=2)
    job = client.get(f"/api/jobs/{edited}").json()
    assert (job["status"], job["metrics"]["llm_used"]) == ("completed", "edited_script")

    cloud.redis_down = True
    with pytest.raises(ConnectionError):
        client.post(f"/api/jobs/{original}/resynthesize", json={"turns": turns})
    assert {j["id"] for j in client.get("/api/jobs").json()} == {original, edited}  # nothing left waiting forever


def test_text_job_that_runs_again_does_not_repeat_the_script_or_the_audio(
    cloud: _Cloud, client: TestClient
) -> None:
    job_id = _create_gemini_job(client)
    text_job = cloud.queued["podthai:text"][-1]
    cloud.redis_down = True
    with pytest.raises(Retry):
        cloud.run_text_worker()
    assert client.get(f"/api/jobs/{job_id}").json()["status"] == "synthesizing"
    cloud.redis_down = False
    cloud.run_text_worker(job_try=2)

    cloud.queued["podthai:text"].append(text_job)  # stopped before ARQ noted that the job had ended
    cloud.run_text_worker(job_try=3)
    # Both have the same ID, so the real ARQ keeps only the first.
    assert cloud.arq_ids[-2:] == [f"{job_id}:audio"] * 2
    assert len(cloud.gemini_keys) == 1

    cloud.run_audio_worker()
    done = client.get(f"/api/jobs/{job_id}").json()
    cloud.run_audio_worker()  # a copy that was queued just after the first one ended
    assert client.get(f"/api/jobs/{job_id}").json() == done
    cloud.queued["podthai:text"].append(text_job)
    cloud.run_text_worker(job_try=3)
    assert cloud.queued["podthai:audio"] == []


def test_job_deleted_between_the_workers_makes_no_audio(cloud: _Cloud, client: TestClient) -> None:
    completed = _finished("completed")
    job_id = _create_gemini_job(client)
    cloud.run_text_worker()
    assert client.delete(f"/api/jobs/{job_id}").status_code == 204
    cloud.run_audio_worker()
    assert cloud.objects == {} and cloud.files_on_disk() == []
    assert client.get("/api/jobs").json() == []
    assert _finished("completed") == completed


def test_job_whose_worker_keeps_dying_is_closed(cloud: _Cloud, client: TestClient) -> None:
    job_id = _create_gemini_job(client)
    cloud.run_text_worker()
    for settings in (worker.TextWorkerSettings, worker.AudioWorkerSettings, worker.WorkerSettings):
        assert settings["max_tries"] > worker.MAX_TRIES  # or ARQ drops the job and nobody records the failure
    cloud.run_audio_worker(job_try=worker.MAX_TRIES + 1)
    job = client.get(f"/api/jobs/{job_id}").json()
    assert job["status"] == "failed" and job["error"]

    done = _create_gemini_job(client)
    cloud.run_text_worker()
    audio_job = cloud.queued["podthai:audio"][-1]
    cloud.run_audio_worker(job_try=worker.MAX_TRIES)
    cloud.queued["podthai:audio"].append(audio_job)  # killed right after it finished
    cloud.run_audio_worker(job_try=worker.MAX_TRIES + 1)
    assert client.get(f"/api/jobs/{done}").json()["status"] == "completed"
