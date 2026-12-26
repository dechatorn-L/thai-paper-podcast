"""Comprehensive tests for Phase 2 (VoiceStudio VoxCPM2, OCR, Dictionary), Phase 3 (S3 SigV4), and Phase 4 (Multi-PDF, Active Recall, RSS)."""

from __future__ import annotations

import io
import json
import struct
import time
import wave
from pathlib import Path
from xml.etree import ElementTree as ET

import edge_tts
import httpx
import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.database import JobStore
from app.main import create_app
from app.models import GenerationConfig, JobStatus, LLMProvider, ScriptTurn
from app.services import tts_engine
from app.services.pdf_extractor import extract_text_from_pdf_async
from app.services.pipeline import run_resynthesize_pipeline
from app.services.samples import SAMPLE_DOCUMENTS
from app.services.thai_text_engine import apply_custom_pronunciations, chunk_text_smart
from app.services.tts_engine import resolve_voicestudio_voice, synthesize_chunk
from app.storage import S3ObjectStorage, build_presigned_get_url


def _make_wav_bytes(duration_sec: float = 0.25, sample_rate: int = 24000) -> bytes:
    buf = io.BytesIO()
    n_samples = int(duration_sec * sample_rate)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(struct.pack("<" + "h" * n_samples, *([0] * n_samples)))
    return buf.getvalue()


def _make_pdf_bytes(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    if text:
        page.insert_text((50, 80), text, fontsize=12)
    else:
        # Draw a rectangle without any text layer to simulate a scanned image PDF
        page.draw_rect(pymupdf.Rect(40, 40, 260, 140), color=(0, 0, 0), fill=(0.9, 0.9, 0.9))
    data = doc.tobytes()
    doc.close()
    return data


def _wait_done(client: TestClient, job_id: str, timeout_sec: float = 25.0) -> dict:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        resp = client.get(f"/api/jobs/{job_id}")
        assert resp.status_code == 200
        body = resp.json()
        if body["status"] in ("completed", "failed"):
            return body
        time.sleep(0.15)
    raise AssertionError(f"Job {job_id} timed out")


# --- Phase 2: VoiceStudio (openbmb/VoxCPM2) Local GPU TTS ---


def test_voicestudio_voice_mapping(tmp_path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        voicestudio_host_a_voice="Taokon TK",
        voicestudio_host_b_voice="Demo Voice",
    )
    assert resolve_voicestudio_voice("th-TH-PremwadeeNeural", settings) == "Taokon TK"
    assert resolve_voicestudio_voice("th-TH-NiwatNeural", settings) == "Demo Voice"
    assert resolve_voicestudio_voice("CustomProfVoice", settings) == "CustomProfVoice"


@pytest.mark.asyncio
async def test_voicestudio_http_synthesis_and_mp3_transcode(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wav_payload = _make_wav_bytes(0.3)

    class _MockVSClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args) -> None:
            pass

        async def post(self, url: str, json: dict):
            assert url.endswith("/v1/audio/speech")
            assert json["model"] == "voxcpm2"
            assert json["voice"] == "Taokon TK"
            return httpx.Response(200, content=wav_payload, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "AsyncClient", _MockVSClient)
    settings = Settings(data_dir=tmp_path, tts_engine="voicestudio", voicestudio_cli_fallback=False)
    out_mp3 = tmp_path / "vs_out.mp3"

    outcome = await synthesize_chunk(
        text="ทดสอบสังเคราะห์เสียงด้วยโมเดล VoxCPM2",
        voice="th-TH-PremwadeeNeural",
        speaking_rate=1.0,
        output_path=out_mp3,
        engine="voicestudio",
        settings=settings,
    )
    assert outcome.engine_used == "voicestudio"
    assert outcome.fallback_triggered is False
    assert out_mp3.exists() and out_mp3.stat().st_size > 500


@pytest.mark.asyncio
async def test_voicestudio_graceful_fallback_when_offline(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _FailingClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args) -> None:
            pass

        async def post(self, url: str, json: dict):
            raise httpx.ConnectError("VoiceStudio server not running")

    monkeypatch.setattr(httpx, "AsyncClient", _FailingClient)
    # Server default tts_engine="mock" ensures deterministic offline fallback during tests
    settings = Settings(data_dir=tmp_path, tts_engine="mock", voicestudio_cli_fallback=False)
    out_mp3 = tmp_path / "fallback.mp3"

    outcome = await synthesize_chunk(
        text="ทดสอบระบบสลับอัตโนมัติเมื่อปิด VoiceStudio",
        voice="Taokon TK",
        speaking_rate=1.0,
        output_path=out_mp3,
        engine="voicestudio",
        settings=settings,
    )
    assert outcome.fallback_triggered is True
    assert outcome.engine_used == "mock"
    assert out_mp3.exists() and out_mp3.stat().st_size > 500


@pytest.mark.parametrize("requested_engine", ["voicestudio", "edge"])
async def test_hosts_keep_distinct_edge_voices_for_voicestudio_profiles(
    tmp_path, monkeypatch: pytest.MonkeyPatch, requested_engine: str
) -> None:
    voices_used: list[str] = []

    class _FakeCommunicate:
        def __init__(self, text: str, voice: str, rate: str) -> None:
            self.text, self.voice = text, voice

        async def save(self, path: str) -> None:
            voices_used.append(self.voice)
            await tts_engine._synthesize_mock(self.text, self.voice, 1.0, Path(path))

    monkeypatch.setattr(edge_tts, "Communicate", _FakeCommunicate)
    settings = Settings(
        data_dir=tmp_path,
        voicestudio_url="http://127.0.0.1:9",  # nothing listens here
        voicestudio_cli_fallback=False,
        tts_concurrency=1,
    )
    store = JobStore(settings.db_path)
    await store.init()
    await store.create_job(job_id="j", title="t", source_name="s", source_type="resynth", config_dict={})
    turns = [
        ScriptTurn(
            index=i, speaker_id=speaker, speaker_name=speaker, voice=voice, raw_text="สวัสดี", tts_text="สวัสดี"
        )
        for i, (speaker, voice) in enumerate([("host_a", "Prof Voice"), ("host_b", "my-cloned-voice")])
    ]

    await run_resynthesize_pipeline(
        job_id="j",
        title="t",
        turns=turns,
        speaking_rate=1.0,
        add_intro_outro=False,
        store=store,
        settings=settings,
        tts_engine=requested_engine,
    )

    job = await store.get_job("j")
    assert job is not None and job.status == JobStatus.COMPLETED, job
    assert voices_used == ["th-TH-PremwadeeNeural", "th-TH-NiwatNeural"]


# --- Phase 2: Scanned PDF OCR Fallback ---


@pytest.mark.asyncio
async def test_scanned_pdf_vision_ocr_fallback(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    scanned_pdf = _make_pdf_bytes("")  # Zero embedded text layer

    mock_gemini_ocr = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": "บทสรุปการทดลอง OCR ภาษาไทย: ค่าความแม่นยำ 97.5% บนเอกสารสแกน"
                        }
                    ]
                }
            }
        ]
    }

    class _MockVisionClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args) -> None:
            pass

        async def post(self, url: str, headers=None, json=None):
            assert "generateContent" in url
            return httpx.Response(200, json=mock_gemini_ocr, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "AsyncClient", _MockVisionClient)
    settings = Settings(data_dir=tmp_path)
    cfg = GenerationConfig(
        llm_provider=LLMProvider.GEMINI,
        llm_api_key="ephemeral-vision-key",
        enable_ocr_fallback=True,
    )

    extracted = await extract_text_from_pdf_async(scanned_pdf, config=cfg, settings=settings)
    assert extracted.ocr_pages_count == 1
    assert extracted.ocr_provider == "gemini_vision"
    assert "97.5%" in extracted.text


# --- Phase 2: Custom Pronunciation Dictionary ---


def test_custom_pronunciation_dictionary_unit() -> None:
    raw = "โมเดล VoxCPM2 และ PyMuPDF ทำงานคู่กับ ARQ บนระบบ PodThai"
    out = apply_custom_pronunciations(
        raw,
        {
            "VoxCPM2": "ว็อกซ์ซีพีเอ็มทู",
            "PyMuPDF": "ไพมูพีดีเอฟ",
            "ARQ": "เออาร์คิว",
        },
    )
    assert "ว็อกซ์ซีพีเอ็มทู" in out
    assert "ไพมูพีดีเอฟ" in out
    assert "เออาร์คิว" in out

    res = chunk_text_smart(
        "ใช้ VoxCPM2 เร็วขึ้น 2.5x",
        custom_pronunciations={"VoxCPM2": "ว็อกซ์ซีพีเอ็มทู"},
    )
    assert "ว็อกซ์ซีพีเอ็มทู" in res.normalized_text
    assert "2.5 เท่า" in res.normalized_text


def test_pronunciation_api_crud_and_live_preview(tmp_path) -> None:
    settings = Settings(data_dir=tmp_path / "data", queue_backend="local", tts_engine="mock")
    with TestClient(create_app(settings=settings)) as client:
        # Create rule
        c = client.post(
            "/api/pronunciations",
            json={"term": "VoxCPM2", "reading": "ว็อกซ์ซีพีเอ็มทู", "notes": "Local GPU TTS"},
        )
        assert c.status_code == 201
        rule_id = c.json()["id"]

        # List rules
        lst = client.get("/api/pronunciations")
        assert lst.status_code == 200
        assert any(r["term"] == "VoxCPM2" for r in lst.json())

        # Preview automatically uses persisted dictionary
        prev = client.post("/api/preprocess/preview", json={"text": "ทดสอบโมเดล VoxCPM2 48kHz"})
        assert prev.status_code == 200
        assert "ว็อกซ์ซีพีเอ็มทู" in prev.json()["normalized_text"]
        assert "48 กิโลเฮิรตซ์" in prev.json()["normalized_text"]

        # Delete rule
        d = client.delete(f"/api/pronunciations/{rule_id}")
        assert d.status_code == 204


# --- Phase 3: S3 / MinIO / R2 Storage Abstraction ---


@pytest.mark.asyncio
async def test_s3_presigned_url_and_upload(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    url = build_presigned_get_url(
        endpoint_url="http://localhost:9000",
        bucket="podthai-audio",
        object_key="episodes/abc123/podcast.mp3",
        region="us-east-1",
        access_key="AKIAEXAMPLE",
        secret_key="SECRETEXAMPLE",
    )
    assert "X-Amz-Algorithm=AWS4-HMAC-SHA256" in url
    assert "X-Amz-Signature=" in url
    assert "/podthai-audio/episodes/abc123/podcast.mp3?" in url

    class _MockS3Client:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args) -> None:
            pass

        async def put(self, target_url: str, content: bytes, headers: dict):
            assert "Authorization" in headers
            assert headers["Authorization"].startswith("AWS4-HMAC-SHA256")
            return httpx.Response(200, request=httpx.Request("PUT", target_url))

    monkeypatch.setattr(httpx, "AsyncClient", _MockS3Client)
    mp3_file = tmp_path / "podcast.mp3"
    mp3_file.write_bytes(b"ID3" + b"\x00" * 512)

    settings = Settings(
        data_dir=tmp_path,
        storage_backend="s3",
        s3_endpoint_url="http://minio:9000",
        s3_bucket="podthai-audio",
        s3_region="us-east-1",
        s3_access_key_id="podthaiadmin",
        s3_secret_access_key="podthaiadmin123",
    )
    storage = S3ObjectStorage(settings)
    ref = await storage.store_audio("abc123", mp3_file)
    assert ref == "s3://podthai-audio/episodes/abc123/podcast.mp3"
    signed = storage.build_public_url("abc123", ref)
    assert "X-Amz-Signature=" in signed


# --- Phase 4: Multi-PDF Synthesis, Active Recall Quiz Pauses & Private RSS Feed ---


def test_multi_pdf_active_recall_and_private_rss_end_to_end(tmp_path) -> None:
    pdf_a = _make_pdf_bytes(
        "Paper A: FastAPI Async Queue Architecture\n"
        "Using Redis ARQ keeps API latency below 40ms with horizontal worker scaling."
    )
    pdf_b = _make_pdf_bytes(
        "Paper B: Local GPU TTS with VoxCPM2\n"
        "VoxCPM2 produces 48kHz Thai speech locally under Apache-2.0 with RTF = 0.28."
    )

    settings = Settings(
        data_dir=tmp_path / "data",
        queue_backend="local",
        tts_engine="mock",
        tts_concurrency=2,
        rss_feed_token="silpakorn-secret-2026",
    )
    with TestClient(create_app(settings=settings)) as client:
        # 1. Check TTS engines catalog includes VoiceStudio VoxCPM2
        eng = client.get("/api/tts/engines")
        assert eng.status_code == 200
        engine_ids = [e["id"] for e in eng.json()]
        assert {"edge", "voicestudio", "mock"}.issubset(set(engine_ids))

        # 2. Submit Multi-PDF + Active Recall Mode job
        resp = client.post(
            "/api/jobs/multi-pdf",
            files=[
                ("files", ("paper-a-devops.pdf", pdf_a, "application/pdf")),
                ("files", ("paper-b-voxcpm2.pdf", pdf_b, "application/pdf")),
            ],
            data={
                "config_json": json.dumps(
                    {
                        "mode": "duo",
                        "style": "exam_prep",
                        "length": "quick",
                        "active_recall": True,
                        "add_intro_outro": False,
                    }
                )
            },
        )
        assert resp.status_code == 202
        job_id = resp.json()["id"]

        done = _wait_done(client, job_id)
        assert done["status"] == "completed", done.get("error")
        assert done["source_type"] == "multi_pdf"
        assert done["metrics"]["source_documents_count"] == 2
        assert done["metrics"]["source_pages"] == 2

        # Verify Active Recall questions + 3.5s thinking pause stitched into timeline
        turns = done["script_turns"]
        q_indices = [i for i, t in enumerate(turns) if t["turn_kind"] == "recall_question"]
        a_indices = [i for i, t in enumerate(turns) if t["turn_kind"] == "recall_answer"]
        assert len(q_indices) >= 2
        assert len(a_indices) == len(q_indices)

        first_q = turns[q_indices[0]]
        first_a = turns[q_indices[0] + 1]
        assert first_q["pause_after_sec"] == 3.5
        gap = first_a["start_sec"] - first_q["end_sec"]
        assert gap >= 3.35, f"Expected >=3.35s thinking pause after recall question, got {gap:.2f}s"

        # 3. Verify Private RSS Feed Token Enforcement + Valid RSS 2.0 XML
        info = client.get("/api/rss/info")
        assert info.status_code == 200
        assert info.json()["private_token_enabled"] is True
        assert info.json()["episode_count"] == 1
        assert "silpakorn-secret-2026" not in info.text  # this endpoint has no auth

        # Unauthenticated RSS request rejected
        assert client.get("/api/rss.xml").status_code == 403
        assert client.get("/api/rss/wrong-token.xml").status_code == 403

        # Valid token returns standards-compliant RSS 2.0 XML with enclosure
        rss_resp = client.get("/api/rss/silpakorn-secret-2026.xml")
        assert rss_resp.status_code == 200
        assert "application/rss+xml" in rss_resp.headers["content-type"]

        root = ET.fromstring(rss_resp.text)
        assert root.tag == "rss"
        assert root.attrib["version"] == "2.0"
        items = root.findall("./channel/item")
        assert len(items) == 1
        enclosure = items[0].find("enclosure")
        assert enclosure is not None
        assert enclosure.attrib["type"] == "audio/mpeg"
        assert f"/api/jobs/{job_id}/audio" in enclosure.attrib["url"]


def test_text_job_active_recall_solo(tmp_path) -> None:
    settings = Settings(data_dir=tmp_path / "data", queue_backend="local", tts_engine="mock")
    with TestClient(create_app(settings=settings)) as client:
        r = client.post(
            "/api/jobs/text",
            json={
                "text": SAMPLE_DOCUMENTS[1].text,
                "source_name": "devops-solo-recall.txt",
                "config": {
                    "mode": "solo",
                    "length": "quick",
                    "active_recall": True,
                    "add_intro_outro": False,
                },
            },
        )
        assert r.status_code == 202
        done = _wait_done(client, r.json()["id"])
        assert done["status"] == "completed"
        assert any(t["turn_kind"] == "recall_question" for t in done["script_turns"])
        assert all(t["speaker_id"] == "host_a" for t in done["script_turns"])


@pytest.mark.asyncio
async def test_edge_voice_auto_failover_on_ws_1006(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tts_engine._UNHEALTHY_EDGE_VOICES.clear()
    called_voices: list[str] = []

    class _FakeCommunicate:
        def __init__(self, text: str, voice: str, rate: str = "+0%") -> None:
            self.voice = voice

        async def save(self, audio_fname: str) -> None:
            called_voices.append(self.voice)
            if self.voice == "th-TH-PremwadeeNeural":
                raise RuntimeError("The service closed the connection (close code 1006)")
            with open(audio_fname, "wb") as f:
                f.write(b"ID3" + b"\x00" * 512)

    monkeypatch.setattr(edge_tts, "Communicate", _FakeCommunicate)
    out = tmp_path / "failover.mp3"
    outcome = await synthesize_chunk(
        text="ทดสอบระบบสลับเสียงอัตโนมัติ",
        voice="th-TH-PremwadeeNeural",
        speaking_rate=1.0,
        output_path=out,
        engine="edge",
    )
    assert outcome.engine_used == "edge"
    assert outcome.fallback_triggered is True
    assert "th-TH-PremwadeeNeural" in called_voices
    assert "en-US-AvaMultilingualNeural" in called_voices
    assert out.exists() and out.stat().st_size > 256
    tts_engine._UNHEALTHY_EDGE_VOICES.clear()


def test_wav_silence_and_duration_helpers(tmp_path) -> None:
    from app.services.audio_stitcher import read_wav_duration_seconds, write_silence_wav

    silence_wav = tmp_path / "silence.wav"
    written_dur = write_silence_wav(0.42, silence_wav)
    measured_dur = read_wav_duration_seconds(silence_wav)
    assert abs(written_dur - 0.42) < 0.001
    assert measured_dur == pytest.approx(written_dur, abs=1e-6)


@pytest.mark.asyncio
async def test_voicestudio_discovery_uses_ttl_cache(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import tts_engine

    tts_engine._VS_PROBE_CACHE.clear()
    calls = 0

    class _CountingClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args) -> None:
            pass

        async def get(self, url: str):
            nonlocal calls
            calls += 1
            if url.endswith("/health"):
                return httpx.Response(200, json={"status": "ok"}, request=httpx.Request("GET", url))
            return httpx.Response(200, json={"voices": []}, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "AsyncClient", _CountingClient)
    settings = Settings(data_dir=tmp_path, voicestudio_url="http://127.0.0.1:3999")

    avail1, _ = await tts_engine.discover_voicestudio_status(settings)
    avail2, _ = await tts_engine.discover_voicestudio_status(settings)
    assert avail1 is True and avail2 is True
    assert calls == 2  # /health + /v1/audio/voices only once, second call served from cache
    tts_engine._VS_PROBE_CACHE.clear()


def test_pronunciation_upsert_updates_existing_term(tmp_path) -> None:
    settings = Settings(data_dir=tmp_path / "data", queue_backend="local", tts_engine="mock")
    with TestClient(create_app(settings=settings)) as client:
        first = client.post("/api/pronunciations", json={"term": "ARQ", "reading": "อาร์ค"})
        assert first.status_code == 201
        second = client.post("/api/pronunciations", json={"term": "ARQ", "reading": "เออาร์คิว"})
        assert second.status_code == 201
        assert second.json()["id"] == first.json()["id"]
        assert second.json()["reading"] == "เออาร์คิว"
