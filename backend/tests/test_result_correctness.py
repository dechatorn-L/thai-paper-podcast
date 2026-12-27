"""Regression tests for results that were wrong or silently incomplete."""

from __future__ import annotations

import asyncio
import json
import time
from datetime import UTC, datetime
from xml.etree import ElementTree as ET

import httpx
import pymupdf
from fastapi.testclient import TestClient

from app import queue, worker
from app.config import Settings
from app.database import JobStore
from app.main import create_app
from app.models import GenerationConfig, JobDetail, JobStatus, LLMProvider, PodcastLength, ScriptTurn
from app.queue import JobQueueManager
from app.services import pipeline
from app.services.pdf_extractor import extract_text_from_pdf_async
from app.services.rss_generator import build_podcast_rss_xml
from app.services.script_generator import generate_local_extractive_script

PARAGRAPH = "Queue workers keep the API latency below 40ms under load."


def _pdf(pages: list[str | None]) -> bytes:
    """One page per item: text, "" for a blank page, or None for a scan without a text layer."""
    doc = pymupdf.open()
    for text in pages:
        page = doc.new_page(width=200, height=200)
        if text is None:
            page.draw_rect(pymupdf.Rect(20, 20, 120, 120), fill=(0.5, 0.5, 0.5))
        elif text:
            page.insert_text((10, 40), text, fontsize=6)
    data = doc.tobytes()
    doc.close()
    return data


def _client(tmp_path) -> TestClient:
    return TestClient(create_app(settings=Settings(data_dir=tmp_path, tts_engine="mock")))


def _wait_done(client: TestClient, job_id: str) -> dict:
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        body = client.get(f"/api/jobs/{job_id}").json()
        if body["status"] in ("completed", "failed"):
            assert body["status"] == "completed", body["error"]
            return body
        time.sleep(0.1)
    raise AssertionError("job timed out")


# --- RSS feed ---


def test_control_characters_do_not_break_the_feed() -> None:
    now = datetime.now(UTC)
    episode = JobDetail(
        id="j",
        title="ตอน\x02ที่ 1",
        source_name="a\x0b.pdf",
        source_type="pdf",
        status=JobStatus.COMPLETED,
        source_excerpt="บท\x00นำ\ufffe\tA & B",
        audio_url="/api/jobs/j/audio",
        created_at=now,
        updated_at=now,
    )
    item = ET.fromstring(build_podcast_rss_xml(episodes=[episode], base_url="http://h")).find(".//item")
    assert item is not None
    assert item.findtext("title") == "ตอนที่ 1"
    assert item.findtext("description") == "Source: a.pdf — บทนำ\tA & B"


# --- Pronunciation dictionary ---


def test_blank_pronunciation_is_refused_and_an_old_one_can_be_deleted(tmp_path) -> None:
    with _client(tmp_path) as client:
        for body in ({"term": "CPU", "reading": "  "}, {"term": " ", "reading": "ซีพียู"}):
            assert client.post("/api/pronunciations", json=body).status_code == 422
        assert client.get("/api/pronunciations").json() == []

        # Rows saved before this check existed must not hide the whole dictionary.
        store = JobStore(Settings(data_dir=tmp_path).db_path)
        asyncio.run(store.upsert_pronunciation(term="CPU", reading=" "))
        [rule] = client.get("/api/pronunciations").json()
        assert client.delete(f"/api/pronunciations/{rule['id']}").status_code == 204


# --- Several PDFs in one episode ---


def test_every_document_gets_a_point_in_a_comparison() -> None:
    names = ["alpha.pdf", "bravo.pdf", "charlie.pdf"]
    # Distinct words and figures score high, so the second paper used to take every point.
    rich = "\n\n".join(
        " ".join(f"{word}{chr(97 + n)}" for word in ("Bravo", "graph", "cache", "shard", "token")) + f" = {n}1%"
        for n in range(8)
    )
    plain = "This paper describes how readers follow long text and what the readers remember later."
    bodies = [f"Alpha: {plain}", rich, f"Charlie: {plain}"]
    source = "\n\n".join(
        f"เอกสารที่ {i} ({name} - t): {body}" for i, (name, body) in enumerate(zip(names, bodies, strict=True), 1)
    )

    script = generate_local_extractive_script(
        source, GenerationConfig(length=PodcastLength.QUICK), "x", document_names=names
    )
    spoken = " ".join(turn.raw_text for turn in script.turns)
    positions = [spoken.find(word) for word in ("Alpha: This", "Bravo", "Charlie: This")]
    assert -1 not in positions
    assert positions == sorted(positions)


# --- Scanned pages that were not read ---


async def test_pages_ocr_did_not_read_are_counted(tmp_path, monkeypatch) -> None:
    calls = 0

    def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(500)
        parts = [{"text": f"{PARAGRAPH} Page {calls}."}]
        return httpx.Response(200, json={"candidates": [{"content": {"parts": parts}}]})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(_handler), **kw)
    )
    extracted = await extract_text_from_pdf_async(
        _pdf([PARAGRAPH, "", "12", *[None] * 14]),  # a blank page and a bare page number are not scans
        config=GenerationConfig(llm_provider=LLMProvider.GEMINI, llm_api_key="k"),
        settings=Settings(data_dir=tmp_path),
    )
    assert calls == 12
    assert extracted.ocr_pages_count == 11
    assert extracted.unread_pages_count == 3  # one failed, two past the limit


def test_unread_pages_are_reported_on_the_finished_episode(tmp_path) -> None:
    with _client(tmp_path) as client:
        job = client.post(
            "/api/jobs/multi-pdf",
            files=[
                ("files", ("a.pdf", _pdf([PARAGRAPH, None]), "application/pdf")),
                ("files", ("b.pdf", _pdf([PARAGRAPH, None, None]), "application/pdf")),
            ],
            data={"config_json": json.dumps({"length": "quick", "enable_ocr_fallback": False})},
        ).json()
        assert _wait_done(client, job["id"])["metrics"]["unread_pages_count"] == 3


# --- Resynthesizing an edited script ---

ORIGINAL_CONFIG = {
    "speaking_rate": 1.2,
    "add_intro_outro": False,
    "strip_citations": False,
    "max_chunk_chars": 80,
    "tts_engine": "mock",
    "custom_pronunciations": {"GPU": "จีพียู"},
}


def _turn(text: str) -> ScriptTurn:
    return ScriptTurn(index=0, speaker_id="host_a", speaker_name="A", voice="v", raw_text=text, tts_text=text)


def test_resynthesis_keeps_the_settings_of_the_episode(tmp_path, monkeypatch) -> None:
    settings = Settings(data_dir=tmp_path, tts_engine="edge")
    original = GenerationConfig.model_validate(ORIGINAL_CONFIG)

    async def _save_original() -> None:
        store = JobStore(settings.db_path)
        await store.init()
        await store.create_job(
            job_id="old", title="t", source_name="s", source_type="text", config_dict=original.model_dump()
        )

    asyncio.run(_save_original())
    used: list[tuple[float, str]] = []
    real_synthesize = pipeline.synthesize_chunk

    async def _spy(**kwargs):
        used.append((kwargs["speaking_rate"], kwargs["engine"]))
        return await real_synthesize(**kwargs)

    monkeypatch.setattr(pipeline, "synthesize_chunk", _spy)
    turn = _turn("GPU รุ่นใหม่ทำงานเร็วขึ้นมาก [1, 2] " * 5).model_dump()

    with TestClient(create_app(settings=settings)) as client:
        job = client.post("/api/jobs/old/resynthesize", json={"turns": [turn]}).json()
        done = _wait_done(client, job["id"])
        assert done["config"] == original.model_dump()
        [spoken] = done["script_turns"]
        assert "จีพียู" in spoken["tts_text"] and "GPU" not in spoken["tts_text"]
        assert "1, 2" in spoken["tts_text"]  # the citation is still there
        assert len(spoken["chunks"]) > 1
        assert set(used) == {(1.2, "mock")}

        # What the request does say wins, and the saved config shows it.
        changes = {"speaking_rate": 0.9, "custom_pronunciations": {"GPU": "การ์ดจอ"}}
        job = client.post("/api/jobs/old/resynthesize", json={"turns": [turn], **changes}).json()
        done = _wait_done(client, job["id"])
        assert done["config"] == {**original.model_dump(), **changes}
        assert "การ์ดจอ" in done["script_turns"][0]["tts_text"]
        assert used[-1] == (0.9, "mock")


async def test_redis_worker_resynthesizes_with_the_same_settings(tmp_path, monkeypatch) -> None:
    sent: dict = {}

    class _FakePool:
        async def enqueue_job(self, name: str, *, _queue_name: str, **kwargs) -> None:
            assert _queue_name == "podthai:audio"  # an edited script needs no text worker
            sent.update(kwargs)

    async def _fake_pool(*args, **kwargs) -> _FakePool:
        return _FakePool()

    async def _fake_pipeline(**kwargs) -> None:
        sent["received"] = kwargs

    monkeypatch.setattr(queue, "create_pool", _fake_pool)
    monkeypatch.setattr(worker, "run_resynthesize_pipeline", _fake_pipeline)
    settings = Settings(data_dir=tmp_path, queue_backend="redis")
    manager = JobQueueManager(settings, JobStore(settings.db_path))
    await manager.start()

    config = GenerationConfig.model_validate(ORIGINAL_CONFIG)
    await manager.enqueue_resynthesize(job_id="j", title="t", turns=[_turn("สวัสดี")], config=config)
    await worker.arq_run_resynthesize({"settings": settings, "store": manager.store}, **sent)
    assert sent["received"]["config"] == config
    assert sent["received"]["turns"] == [_turn("สวัสดี")]
