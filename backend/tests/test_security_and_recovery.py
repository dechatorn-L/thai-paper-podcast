"""Regression tests for BYOK secret handling, interrupted-job recovery, and multi-PDF prompt budgeting."""

from __future__ import annotations

import asyncio
import json
import logging
import socket
from collections.abc import Callable
from xml.etree import ElementTree as ET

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
from app.services import ocr_service, pipeline, text_stage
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


@pytest.mark.parametrize("provider", [LLMProvider.GEMINI, LLMProvider.OPENAI_COMPATIBLE])
async def test_llm_requests_leave_out_sampling_settings(
    tmp_path, sent_requests: list[httpx.Request], provider: LLMProvider
) -> None:
    # Models that reason before answering can reject these with HTTP 400, which looks like a silent fallback.
    settings = Settings(data_dir=tmp_path)
    cfg = GenerationConfig(llm_provider=provider, llm_api_key="k")

    await generate_podcast_script(SAMPLE_DOCUMENTS[0].text, cfg, "Paper", settings)
    await ocr_pdf_pages_async(_make_pdf([""]), [0], cfg, settings)

    assert len(sent_requests) == 2
    for request in sent_requests:
        body = json.loads(request.content)
        assert not {"temperature", "top_p", "top_k"} & (body.keys() | body.get("generationConfig", {}).keys())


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

    monkeypatch.setattr(text_stage, "generate_podcast_script", _hang)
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
    for settings in (worker.TextWorkerSettings, worker.AudioWorkerSettings, worker.WorkerSettings):
        assert settings["job_timeout"] > worker.JOB_TIMEOUT_SEC


async def test_worker_serves_its_own_metrics(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    settings = Settings(data_dir=tmp_path, worker_metrics_port=port)
    monkeypatch.setattr(worker, "get_settings", lambda: settings)

    await worker.startup({"redis": None})

    metrics = httpx.get(f"http://127.0.0.1:{port}/metrics", trust_env=False).text
    # Present before any job ran, or rate() misses the first one.
    for series in (
        'podcast_stage_duration_seconds_count{stage="synthesizing"}',
        'podcast_jobs_completed_total{status="completed"}',
        'podcast_jobs_created_total{llm_provider="gemini",mode="solo",source_type="pdf"}',
        "podcast_active_jobs",
    ):
        assert f"\n{series} " in metrics


async def test_worker_runs_without_metrics_when_the_port_is_taken(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _port_taken(port: int) -> None:
        raise OSError("address already in use")

    monkeypatch.setattr(worker, "start_http_server", _port_taken)
    monkeypatch.setattr(worker, "get_settings", lambda: Settings(data_dir=tmp_path))
    ctx: dict = {"redis": None}

    await worker.startup(ctx)

    assert await ctx["store"].ping()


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
        config=GenerationConfig(add_intro_outro=False),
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
        items.append((name, _make_pdf(_pages(tag, count))))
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


# --- Password for the whole app ---


def test_password_guards_everything_but_probes(tmp_path) -> None:
    settings = Settings(data_dir=tmp_path, tts_engine="mock", app_password="รหัส-long")
    with TestClient(create_app(settings=settings)) as client:
        for path in ("/health", "/ready", "/metrics"):
            assert client.get(path).status_code == 200
        for path in ("/api/jobs", "/api/rss.xml", "/api/jobs/x/audio", "/docs", "/openapi.json"):
            refused = client.get(path)
            assert refused.status_code == 401, path
            assert refused.headers["www-authenticate"].startswith("Basic")
        assert client.delete("/api/jobs/x").status_code == 401
        # A crafted Host header must not make a private path look like an open one.
        assert client.get("/api/jobs", headers={"Host": "x/health?"}).status_code != 200

        for bad in ("Basic", "Basic %%%", "Basic /w==", "Bearer x"):
            assert client.get("/api/jobs", headers={"Authorization": bad}).status_code == 401
        assert client.get("/api/jobs", auth=("any", "wrong")).status_code == 401
        assert client.get("/api/jobs", auth=("any", "รหัส-long".encode())).status_code == 200


def test_feed_token_opens_only_the_feed_and_its_audio(tmp_path) -> None:
    settings = Settings(
        data_dir=tmp_path, tts_engine="mock", app_password="pw", rss_feed_token="feed+token"
    )
    with TestClient(create_app(settings=settings)) as client:
        client.auth = ("me", "pw")
        job_id = client.post(
            "/api/jobs/text",
            json={
                "text": SAMPLE_DOCUMENTS[0].text,
                "config": {"length": "quick", "mode": "solo", "add_intro_outro": False},
            },
        ).json()["id"]
        # Also proves that progress events still stream through the password check.
        assert '"completed"' in client.get(f"/api/jobs/{job_id}/events").text

        client.auth = None
        feed = client.get("/api/rss/feed+token.xml")
        assert feed.status_code == 200
        audio_url = ET.fromstring(feed.text).find("./channel/item/enclosure").attrib["url"]
        assert client.get(audio_url).status_code == 200

        assert client.get("/api/rss/wrong.xml").status_code == 403
        assert client.get(f"/api/jobs/{job_id}/audio?token=wrong").status_code == 401
        for path in ("/api/jobs", f"/api/jobs/{job_id}", f"/api/jobs/{job_id}/script", "/api/rss/info"):
            assert client.get(path, params={"token": "feed+token"}).status_code == 401, path


def test_production_without_password_is_logged(tmp_path, caplog: pytest.LogCaptureFixture) -> None:
    create_app(settings=Settings(data_dir=tmp_path, app_env="production", app_password=""))
    assert "APP_PASSWORD is not set" in caplog.text


# --- User-chosen LLM address ---


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        (None, True),
        ("https://api.openai.com/v1", True),
        ("https://API.OpenAI.com:443/v1", True),
        ("http://api.openai.com/v1", False),
        ("https://api.openai.com:8443/v1", False),
        ("https://api.openai.com.evil.example/v1", False),
        ("https://api.openai.com@evil.example/v1", False),
        ("http://127.0.0.1:6379", False),
        ("http://169.254.169.254/latest", False),
        ("https://\x00", False),
        ("   ", False),
    ],
)
def test_production_accepts_only_listed_llm_addresses(
    tmp_path, url: str | None, allowed: bool
) -> None:
    production = Settings(data_dir=tmp_path, app_env="production")
    assert production.allows_llm_base_url(url) is allowed
    assert Settings(data_dir=tmp_path, app_env="development").allows_llm_base_url(url) is True


def test_every_job_endpoint_refuses_an_internal_llm_address(tmp_path) -> None:
    settings = Settings(data_dir=tmp_path, tts_engine="mock", app_env="production")
    config = {"llm_provider": "openai_compatible", "llm_base_url": "http://127.0.0.1:1/v1"}
    form = {"config_json": json.dumps(config)}
    pdf = ("a.pdf", _make_pdf(["hello"]), "application/pdf")
    with TestClient(create_app(settings=settings)) as client:
        replies = [
            client.post("/api/jobs/text", json={"text": "x" * 40, "config": config}),
            client.post("/api/jobs/pdf", files={"file": pdf}, data=form),
            client.post("/api/jobs/multi-pdf", files=[("files", pdf), ("files", pdf)], data=form),
        ]
        assert [r.status_code for r in replies] == [422, 422, 422]
        assert client.get("/api/jobs").json() == []


# --- API key on its way through Redis ---


async def test_redis_never_sees_the_key_but_the_worker_does(
    tmp_path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    sent: dict = {}

    class _FakePool:
        async def enqueue_job(self, name: str, *, _queue_name: str, **kwargs) -> None:
            assert _queue_name == "podthai:text"
            sent.update(kwargs)

    async def _fake_pool(*args, **kwargs) -> _FakePool:
        return _FakePool()

    monkeypatch.setattr(queue, "create_pool", _fake_pool)
    settings = Settings(
        data_dir=tmp_path, queue_backend="redis", redis_url="rediss://default:redis-secret@h:6379"
    )
    manager = JobQueueManager(settings, JobStore(settings.db_path))
    await manager.start()
    assert "redis-secret" not in caplog.text

    await manager.enqueue_podcast(
        job_id="job1",
        source_type="text",
        source_name="n",
        config=GenerationConfig(llm_api_key="user-secret-ก"),
        raw_text="t",
    )
    assert "user-secret" not in repr(sent)
    assert b"user-secret".hex() not in repr(sent)

    seen: list[str | None] = []

    async def _fake_stage(*, config: GenerationConfig, **_) -> bool:
        seen.append(config.llm_api_key)
        return False

    monkeypatch.setattr(worker, "run_text_stage", _fake_stage)
    ctx = {"settings": settings, "store": manager.store}
    await worker.arq_run_podcast(ctx, **sent)
    # The half on disk is gone afterwards, so a copy of the Redis data no longer reveals the key.
    await worker.arq_run_podcast(ctx, **sent)
    assert seen == ["user-secret-ก", None]


# --- Uploaded audio ---

S3_KEYS = {
    "s3_endpoint_url": "http://minio:9000",
    "s3_access_key_id": "id",
    "s3_secret_access_key": "secret",
}


async def _store_with_uploaded_episode(settings: Settings) -> JobStore:
    store = JobStore(settings.db_path)
    await store.init()
    await _create_job(store, "ep1")
    await store.update_progress(
        "ep1",
        status=JobStatus.COMPLETED,
        progress=100,
        stage_message="",
        audio_path="s3://podthai-audio/episodes/ep1/podcast.mp3",
    )
    return store


@pytest.mark.parametrize("backend", ["s3", "local"])  # local: switched back after the upload
async def test_uploaded_audio_is_streamed_by_the_api(
    tmp_path, monkeypatch: pytest.MonkeyPatch, backend: str
) -> None:
    settings = Settings(data_dir=tmp_path, storage_backend=backend, **S3_KEYS)
    await _store_with_uploaded_episode(settings)
    requests: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if "range" in request.headers:
            headers = {"Content-Range": "bytes 2-4/10", "Content-Type": "binary/octet-stream"}
            return httpx.Response(206, stream=httpx.ByteStream(b"234"), headers=headers)
        headers = {"Content-Length": "10", "X-Amz-Request-Id": "internal"}
        return httpx.Response(200, stream=httpx.ByteStream(b"0123456789"), headers=headers)

    transport = httpx.ASGITransport(app=create_app(settings=settings))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        _mock_network(monkeypatch, _handler)
        part = await client.get("/api/jobs/ep1/audio", headers={"Range": "bytes=2-4"})
        full = await client.get("/api/jobs/ep1/audio?download=true")

    assert (part.status_code, part.content) == (206, b"234")
    assert part.headers["content-range"] == "bytes 2-4/10"
    assert part.headers["content-type"] == "audio/mpeg"
    assert "content-disposition" not in part.headers
    assert (full.status_code, full.content) == (200, b"0123456789")
    assert full.headers["content-length"] == "10"
    assert full.headers["content-disposition"] == 'attachment; filename="podcast-ep1.mp3"'
    assert "x-amz-request-id" not in full.headers

    assert [(r.method, str(r.url), r.headers.get("range")) for r in requests] == [
        ("GET", "http://minio:9000/podthai-audio/episodes/ep1/podcast.mp3", byte_range)
        for byte_range in ("bytes=2-4", None)
    ]
    assert requests[0].headers["authorization"].startswith("AWS4-HMAC-SHA256")


async def test_uploaded_audio_that_cannot_be_read_gives_a_clear_error(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _store_with_uploaded_episode(Settings(data_dir=tmp_path))

    async def _get(status: int, **settings) -> httpx.Response:
        app = create_app(settings=Settings(data_dir=tmp_path, **settings))
        with monkeypatch.context() as patch:
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                _mock_network(patch, lambda request: httpx.Response(status))
                return await client.get("/api/jobs/ep1/audio")

    assert (await _get(404, **S3_KEYS)).status_code == 404
    refused = await _get(403, **S3_KEYS)
    assert refused.status_code == 502
    assert "S3" in refused.json()["detail"]


async def test_uploaded_audio_without_s3_settings_does_not_redirect_to_itself(tmp_path) -> None:
    settings = Settings(data_dir=tmp_path, storage_backend="local", s3_endpoint_url="")
    await _store_with_uploaded_episode(settings)
    transport = httpx.ASGITransport(app=create_app(settings=settings))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/jobs/ep1/audio")
    assert resp.status_code == 502
    assert "S3" in resp.json()["detail"]


async def test_public_bucket_address_is_used_for_listening_only(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(data_dir=tmp_path, s3_public_base_url="https://cdn.example.com/", **S3_KEYS)
    await _store_with_uploaded_episode(settings)
    transport = httpx.ASGITransport(app=create_app(settings=settings))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        _mock_network(monkeypatch, lambda _: httpx.Response(200, stream=httpx.ByteStream(b"mp3")))
        listen = await client.get("/api/jobs/ep1/audio")
        download = await client.get("/api/jobs/ep1/audio?download=true")
    assert listen.status_code == 307
    assert listen.headers["location"] == "https://cdn.example.com/episodes/ep1/podcast.mp3"
    assert (download.status_code, download.content) == (200, b"mp3")


async def test_delete_removes_the_s3_file_or_keeps_the_job(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(data_dir=tmp_path, storage_backend="s3", **S3_KEYS)
    store = await _store_with_uploaded_episode(settings)

    replies = [httpx.Response(503), httpx.Response(204)]
    requests: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return replies.pop(0)

    transport = httpx.ASGITransport(app=create_app(settings=settings))
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        _mock_network(monkeypatch, _handler)
        assert (await client.delete("/api/jobs/ep1")).status_code == 502
        assert await store.get_job("ep1") is not None

        assert (await client.delete("/api/jobs/ep1")).status_code == 204
        assert await store.get_job("ep1") is None

    assert [(r.method, str(r.url)) for r in requests] == [
        ("DELETE", "http://minio:9000/podthai-audio/episodes/ep1/podcast.mp3")
    ] * 2
    assert requests[0].headers["authorization"].startswith("AWS4-HMAC-SHA256")


# --- Oversized PDF pages ---


@pytest.mark.parametrize("side_inches", [50, 200, 20_000])
def test_huge_page_is_rendered_within_the_pixel_limit(side_inches: int) -> None:
    doc = pymupdf.open()
    doc.new_page(width=side_inches * 72, height=side_inches * 72)
    png = ocr_service._render_pages_png_bytes(doc.tobytes(), [0])[0]
    pixmap = pymupdf.Pixmap(png)
    assert 1_000_000 < pixmap.width * pixmap.height <= ocr_service._MAX_PAGE_PIXELS * 1.01


def test_normal_page_keeps_its_ocr_resolution() -> None:
    pixmap = pymupdf.Pixmap(ocr_service._render_pages_png_bytes(_make_pdf([""]), [0])[0])
    assert (pixmap.width, pixmap.height) == (1323, 1872)
