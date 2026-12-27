"""One contract for both databases. The PostgreSQL half needs TEST_DATABASE_URL and is skipped without it."""

from __future__ import annotations

import asyncio
import os
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import asyncpg
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.database import JobStore, create_job_store
from app.database_pg import _SCHEMA_LOCK_ID, _SCHEMA_SQL, PostgresJobStore
from app.main import create_app
from app.models import JobStatus, PipelineMetrics, ScriptTurn, TextChunk

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "")
needs_postgres = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not set")


@asynccontextmanager
async def _empty_postgres() -> AsyncIterator[str]:
    """A schema of its own for one test, so nothing else in that database is touched."""
    schema = f"test_{uuid.uuid4().hex[:8]}"
    conn = await asyncpg.connect(TEST_DATABASE_URL)
    await conn.execute(f"CREATE SCHEMA {schema}")
    try:
        yield f"{TEST_DATABASE_URL}{'&' if '?' in TEST_DATABASE_URL else '?'}search_path={schema}"
    finally:
        await conn.execute(f"DROP SCHEMA {schema} CASCADE")
        await conn.close()


@pytest.fixture
async def postgres_url() -> AsyncIterator[str]:
    async with _empty_postgres() as url:
        yield url


@pytest.fixture(params=["sqlite", pytest.param("postgres", marks=needs_postgres)])
async def store(request, tmp_path) -> AsyncIterator[JobStore]:
    if request.param == "sqlite":
        sqlite_store = create_job_store(Settings(data_dir=tmp_path))
        assert type(sqlite_store) is JobStore
        await sqlite_store.init()
        yield sqlite_store
        return
    async with _empty_postgres() as url:
        pg_store = create_job_store(Settings(data_dir=tmp_path, database_url=url))
        assert isinstance(pg_store, PostgresJobStore)
        await pg_store.init()
        yield pg_store
        await pg_store.close()
        assert not await pg_store.ping()  # /ready asks PostgreSQL itself
        assert not list(tmp_path.iterdir())  # and nothing fell back to a SQLite file


async def _create(store: JobStore, job_id: str, **extra):
    return await store.create_job(
        job_id=job_id, title=f"ตอน {job_id}", source_name="a.pdf", source_type="pdf", config_dict={}, **extra
    )


async def test_job_round_trip(store: JobStore) -> None:
    assert await store.ping()
    created = await store.create_job(
        job_id="j1",
        title="น้ำใจ & 'quotes' ?",
        source_name="สไลด์.pdf",
        source_type="multi_pdf",
        config_dict={"mode": "solo", "custom_pronunciations": {"GPU": "จีพียู"}},
        source_excerpt="ก" * 700,
    )
    assert await store.get_job("j1") == created  # every field, with timestamps to the microsecond

    chunk = TextChunk(index=0, raw_text="ทดสอบ", normalized_text="ทดสอบ", char_count=5)
    turn = ScriptTurn(
        index=0, speaker_id="host_a", speaker_name="A", voice="v", raw_text="สวัสดี", tts_text="สวัสดี", end_sec=1.25
    )
    metrics = PipelineMetrics(audio_duration_sec=61.234567, tts_engine_used="mock")
    events = store.subscribe("j1")
    await store.update_progress(
        "j1",
        status=JobStatus.COMPLETED,
        progress=140,
        stage_message="เสร็จ",
        preprocess_summary={"chunk_count": 1},
        preprocess_chunks=[chunk],
        script_turns=[turn],
        audio_path="s3://bucket/j1.mp3",
        audio_duration_sec=61.234567,
        audio_size_bytes=3_000_000_000,
        metrics=metrics,
    )
    job = await store.get_job("j1")
    assert job is not None
    assert (job.status, job.progress, job.title) == (JobStatus.COMPLETED, 100, created.title)
    assert (job.preprocess_summary, job.preprocess_chunks) == ({"chunk_count": 1}, [chunk])
    assert (job.script_turns, job.metrics) == ([turn], metrics)
    assert (job.audio_duration_sec, job.audio_size_bytes) == (61.234567, 3_000_000_000)
    assert (job.created_at, job.updated_at > created.updated_at) == (created.created_at, True)
    assert await store.get_audio_ref("j1") == "s3://bucket/j1.mp3"
    assert await store.get_job_progress("j1") == events.get_nowait()

    assert await store.delete_job("j1") is True
    assert await store.delete_job("j1") is False
    assert await store.get_job("j1") is None
    assert await store.get_job_progress("j1") is None
    assert await store.get_audio_ref("j1") is None


async def test_ping_does_not_wait_for_a_hung_connection(store: JobStore, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _hangs(*_args) -> None:
        try:
            await asyncio.sleep(60)
        finally:
            await asyncio.sleep(60)  # asyncpg cleans up on the same dead connection

    monkeypatch.setattr(store, "_fetch", _hangs)
    monkeypatch.setattr("app.database.PING_TIMEOUT_SEC", 0.1)
    async with asyncio.timeout(5):
        assert await store.ping() is False


async def test_lists_and_closing_interrupted_jobs(store: JobStore) -> None:
    for job_id in ("old", "mid", "new"):
        await _create(store, job_id)
    await store.update_progress(
        "old", status=JobStatus.COMPLETED, progress=100, stage_message="เสร็จ", audio_path="x.mp3"
    )
    assert [job.id for job in await store.list_jobs(limit=2)] == ["new", "mid"]
    assert [job.id for job in await store.list_completed_jobs()] == ["old"]

    assert await store.fail_unfinished_jobs(stage_message="หยุด", error="รีสตาร์ต") == 2
    assert await store.fail_unfinished_jobs(stage_message="หยุด", error="รีสตาร์ต") == 0
    assert {job.id: job.status.value for job in await store.list_jobs()} == {
        "old": "completed",
        "mid": "failed",
        "new": "failed",
    }


async def test_pronunciations(store: JobStore) -> None:
    first = await store.upsert_pronunciation(term=" GPU ", reading="จีพียู", notes="ชิป")
    again = await store.upsert_pronunciation(term="GPU", reading="จี-พี-ยู")
    assert (again.id, again.created_at) == (first.id, first.created_at)
    assert await store.list_pronunciations() == [again]
    assert await store.get_pronunciation_dict() == {"GPU": "จี-พี-ยู"}
    assert await store.delete_pronunciation(first.id) is True
    assert await store.delete_pronunciation(first.id) is False


async def test_nul_from_a_broken_pdf_does_not_stop_the_job(store: JobStore) -> None:
    await _create(store, "nul", source_excerpt="a\x00b")
    # The second one is the text backslash + u0000, as a programming paper would print it.
    summary = {"nul": "a\x00\x00b", "escape": "\\u0000", "both": "\\\x00"}
    await store.update_progress(
        "nul", status=JobStatus.CLEANING, progress=20, stage_message="x", preprocess_summary=summary
    )
    job = await store.get_job("nul")
    assert job is not None
    assert job.source_excerpt.replace("\x00", "") == "ab"
    assert {key: value.replace("\x00", "") for key, value in job.preprocess_summary.items()} == {
        "nul": "ab",
        "escape": "\\u0000",
        "both": "\\",
    }


@needs_postgres
async def test_two_processes_can_create_the_tables_at_once(postgres_url: str) -> None:
    store = PostgresJobStore(postgres_url)
    first_process = await asyncpg.connect(postgres_url)
    try:
        async with first_process.transaction():
            await first_process.execute("SELECT pg_advisory_xact_lock($1)", _SCHEMA_LOCK_ID)
            await first_process.execute(_SCHEMA_SQL)
            second_process = asyncio.create_task(store.init())
            await asyncio.sleep(0.5)  # it now waits; without the lock it fails when the first one commits
            assert not second_process.done()
        await second_process
        assert await store.list_jobs() == []
    finally:
        await first_process.close()
        await store.close()


@needs_postgres
def test_api_keeps_episodes_in_postgres_across_restarts(postgres_url: str, tmp_path) -> None:
    def start(data_dir: str) -> TestClient:
        settings = Settings(data_dir=tmp_path / data_dir, tts_engine="mock", database_url=postgres_url)
        return TestClient(create_app(settings=settings))

    with start("first") as client:
        assert client.get("/ready").json()["db"] is True
        payload = {"text": "ทดสอบระบบฐานข้อมูล PostgreSQL กับพอดแคสต์ภาษาไทย " * 4, "source_name": "note"}
        job_id = client.post("/api/jobs/text", json=payload).json()["id"]
        deadline = time.monotonic() + 60
        while (job := client.get(f"/api/jobs/{job_id}").json())["status"] not in ("completed", "failed"):
            assert time.monotonic() < deadline, job
            time.sleep(0.1)
        assert job["status"] == "completed", job
        assert client.get(f"/api/jobs/{job_id}/audio").status_code == 200

    with start("second") as client:  # another machine, with an empty disk
        assert client.get(f"/api/jobs/{job_id}").json() == job
        assert job_id in client.get("/api/rss.xml").text
        assert client.delete(f"/api/jobs/{job_id}").status_code == 204
        assert client.get("/api/jobs").json() == []
