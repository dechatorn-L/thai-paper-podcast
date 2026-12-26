"""Regression tests for BYOK secret handling, interrupted-job recovery, and multi-PDF prompt budgeting."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

import httpx
import pymupdf
import pytest
from fastapi.testclient import TestClient

from app import queue, worker
from app.config import Settings
from app.database import JobStore
from app.main import create_app
from app.models import GenerationConfig, JobStatus, LLMProvider, ScriptTurn
from app.queue import JobQueueManager
from app.services import pipeline
from app.services.ocr_service import ocr_pdf_pages_async
from app.services.pdf_extractor import extract_multiple_pdfs_async
from app.services.samples import SAMPLE_DOCUMENTS
from app.services.script_generator import _build_llm_prompt, generate_podcast_script
from app.services.thai_text_engine import chunk_text_smart
from app.services.tts_engine import SynthesisOutcome


def _make_pdf(pages: list[str]) -> bytes:
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page()
        if text:
            page.insert_text((40, 40), text, fontsize=8)
    data = doc.tobytes()
    doc.close()
    return data


def _mock_network(
    monkeypatch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response]
) -> None:
    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )


@pytest.fixture
def sent_requests(monkeypatch: pytest.MonkeyPatch) -> list[httpx.Request]:
    """Record every outgoing request and answer 500."""
    requests: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(500)

    _mock_network(monkeypatch, _handler)
    return requests


# --- BYOK secrets ---


async def test_gemini_key_is_sent_but_never_logged(
    tmp_path, sent_requests: list[httpx.Request], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    settings = Settings(data_dir=tmp_path)
    cfg = GenerationConfig(llm_provider=LLMProvider.GEMINI, llm_api_key="AIza-user-secret")

    script = await generate_podcast_script(SAMPLE_DOCUMENTS[0].text, cfg, "Paper", settings)
    await ocr_pdf_pages_async(_make_pdf([""]), [0], cfg, settings)

    assert script.fallback_triggered is True
    assert [r.headers.get("x-goog-api-key") for r in sent_requests] == ["AIza-user-secret"] * 2
    assert "falling back to local" in caplog.text and "OCR fallback" in caplog.text
    assert "AIza-user-secret" not in caplog.text


@pytest.mark.parametrize("provider", [LLMProvider.GEMINI, LLMProvider.OPENAI_COMPATIBLE])
async def test_key_quoted_in_an_http_error_is_not_logged(
    tmp_path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    provider: LLMProvider,
) -> None:
    # httpx quotes the whole header value when a pasted key contains an illegal character.
    def _reject(request: httpx.Request) -> httpx.Response:
        raise httpx.LocalProtocolError(f"Illegal header value {request.headers.raw} {request.url}")

    _mock_network(monkeypatch, _reject)
    caplog.set_level(logging.INFO)
    cfg = GenerationConfig(llm_provider=provider, llm_api_key="user-secret")

    settings = Settings(data_dir=tmp_path)
    script = await generate_podcast_script(SAMPLE_DOCUMENTS[0].text, cfg, "Paper", settings)
    await ocr_pdf_pages_async(_make_pdf([""]), [0], cfg, settings)

    assert script.fallback_triggered is True
    assert caplog.text.count("LocalProtocolError") == 2
    assert "user-secret" not in caplog.text


async def test_server_openai_key_never_reaches_client_chosen_host(
    tmp_path, sent_requests: list[httpx.Request]
) -> None:
    settings = Settings(data_dir=tmp_path, openai_api_key="server-secret")
    cfg = GenerationConfig(
        llm_provider=LLMProvider.OPENAI_COMPATIBLE, llm_base_url="https://attacker.example/v1"
    )

    script = await generate_podcast_script(SAMPLE_DOCUMENTS[0].text, cfg, "Paper", settings)
    await ocr_pdf_pages_async(_make_pdf([""]), [0], cfg, settings)

    assert script.fallback_triggered is True
    assert [r for r in sent_requests if r.url.host == "attacker.example"] == []

    # The client's own key still goes to the client's own endpoint.
    own = cfg.model_copy(update={"llm_api_key": "client-key"})
    await generate_podcast_script(SAMPLE_DOCUMENTS[0].text, own, "Paper", settings)
    assert sent_requests[-1].url.host == "attacker.example"
    assert sent_requests[-1].headers["authorization"] == "Bearer client-key"


# --- Interrupted jobs ---


async def _create_job(store: JobStore, job_id: str) -> None:
    await store.create_job(
        job_id=job_id, title="t", source_name="s", source_type="text", config_dict={}
    )


async def test_worker_timeout_marks_job_failed(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def _hang(*args, **kwargs) -> None:
        await asyncio.sleep(5)

    monkeypatch.setattr(pipeline, "generate_podcast_script", _hang)
    monkeypatch.setattr(worker, "JOB_TIMEOUT_SEC", 0.5)
    settings = Settings(data_dir=tmp_path, tts_engine="mock")
    store = JobStore(settings.db_path)
    await store.init()
    await _create_job(store, "slow")

    await worker.arq_run_podcast(
        {"store": store, "settings": settings},
        job_id="slow",
        source_type="text",
        source_name="s",
        config_dict={},
        raw_text=SAMPLE_DOCUMENTS[0].text,
    )

    job = await store.get_job("slow")
    assert job is not None
    assert job.status == JobStatus.FAILED
    assert job.error


def test_arq_timeout_is_only_a_backstop() -> None:
    # If ARQ fired first it would cancel the job before the worker could record the failure.
    assert worker.WorkerSettings.job_timeout > worker.JOB_TIMEOUT_SEC


async def _store_with_interrupted_job(settings: Settings) -> JobStore:
    store = JobStore(settings.db_path)
    await store.init()
    for job_id, status in (("running", JobStatus.SYNTHESIZING), ("done", JobStatus.COMPLETED)):
        await _create_job(store, job_id)
        await store.update_progress(job_id, status=status, progress=50, stage_message="x")
    await _create_job(store, "waiting")
    return store


async def test_failed_chunk_stops_the_others_and_job_stays_failed(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    finished: list[str] = []

    async def _fake_synthesize(*, text: str, output_path, **_) -> SynthesisOutcome:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if text == "bad":
            raise RuntimeError("tts down")
        await asyncio.sleep(0.1)
        finished.append(text)
        return SynthesisOutcome(engine_used="edge")

    monkeypatch.setattr(pipeline, "synthesize_chunk", _fake_synthesize)
    settings = Settings(data_dir=tmp_path, tts_engine="edge")
    store = JobStore(settings.db_path)
    await store.init()
    await _create_job(store, "j")

    await pipeline.run_resynthesize_pipeline(
        job_id="j",
        title="t",
        turns=[
            ScriptTurn(index=i, speaker_id="host_a", speaker_name="A", voice="v", raw_text=text, tts_text=text)
            for i, text in enumerate(["ok", "bad", "ok"])
        ],
        speaking_rate=1.0,
        add_intro_outro=False,
        store=store,
        settings=settings,
    )
    await asyncio.sleep(0.3)  # long enough for a leftover chunk to report progress

    job = await store.get_job("j")
    assert job is not None
    assert (job.status, job.error) == (JobStatus.FAILED, "tts down")
    assert finished == []
    assert list((settings.jobs_dir / "j").iterdir()) == []


def test_local_restart_closes_interrupted_jobs(tmp_path) -> None:
    settings = Settings(data_dir=tmp_path, queue_backend="local", tts_engine="mock")
    asyncio.run(_store_with_interrupted_job(settings))

    with TestClient(create_app(settings=settings)) as client:
        jobs = {jid: client.get(f"/api/jobs/{jid}").json() for jid in ("running", "waiting", "done")}

    assert jobs["running"]["status"] == jobs["waiting"]["status"] == "failed"
    assert jobs["running"]["error"]
    assert jobs["done"]["status"] == "completed"


async def test_redis_api_restart_leaves_worker_jobs_alone(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _fake_pool(*args, **kwargs) -> None:
        return None

    monkeypatch.setattr(queue, "create_pool", _fake_pool)
    settings = Settings(data_dir=tmp_path, queue_backend="redis")
    store = await _store_with_interrupted_job(settings)

    await JobQueueManager(settings, store).start()

    job = await store.get_job("running")
    assert job is not None and job.status == JobStatus.SYNTHESIZING


# --- Multi-PDF prompt budget ---


async def test_long_first_pdf_does_not_push_others_out_of_prompt(tmp_path) -> None:
    def _pages(tag: str, count: int) -> list[str]:
        return [
            "\n".join(f"{tag} page {p} line {n} measured result value {p * 100 + n}" for n in range(60))
            for p in range(count)
        ]

    items = []
    for name, tag, count in (("long.pdf", "ALPHA", 16), ("short.pdf", "BRAVO", 1)):
        path = tmp_path / name
        path.write_bytes(_make_pdf(_pages(tag, count)))
        items.append((name, path))
    names = [name for name, _ in items]
    cfg = GenerationConfig(llm_provider=LLMProvider.GEMINI)

    extracted = await extract_multiple_pdfs_async(items, config=cfg, settings=Settings(data_dir=tmp_path))
    source = chunk_text_smart(extracted.text).cleaned_text
    assert source.index("BRAVO") > 24_000  # past the old cut-off

    body = _build_llm_prompt(source, cfg, "x", document_names=names).split("เนื้อหาต้นฉบับ:\n")[1]
    # The short paper survives in full, and the long one uses all of the room it leaves.
    assert "BRAVO page 0 line 59" in body
    assert 23_900 <= len(body) <= 24_100

    # Papers that fit together are not trimmed.
    small = source[source.index("ALPHA") : 15_000] + source[source.index("เอกสารที่ 2 (") - 2 :]
    small = "เอกสารที่ 1 (long.pdf - x):\n" + small
    assert small in _build_llm_prompt(small, cfg, "x", document_names=names)
