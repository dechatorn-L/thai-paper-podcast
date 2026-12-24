"""Tests for PyMuPDF PDF extraction and Solo/Duo podcast script generation (local + mocked LLM)."""

from __future__ import annotations

import json

import httpx
import pymupdf
import pytest

from app.config import Settings
from app.models import GenerationConfig, LLMProvider, PodcastLength, PodcastMode, PodcastStyle
from app.services.pdf_extractor import extract_text_from_pdf_bytes
from app.services.samples import SAMPLE_DOCUMENTS
from app.services.script_generator import generate_podcast_script


def _make_sample_pdf_bytes() -> bytes:
    """Create a real 3-page PDF in memory with repeated header/footer for extraction testing."""
    doc = pymupdf.open()
    pages_content = [
        "Introduction to FastAPI and Async Queues\nFastAPI handles HTTP requests asynchronously with Pydantic validation.",
        "Audio Processing with FFmpeg\nFFmpeg stitches speech segments and applies EBU R128 loudness normalization at -16 LUFS.",
        "Observability and DevOps\nPrometheus metrics track P95 latency, queue depth, and Real-Time Factor (RTF = 0.15).",
    ]
    for idx, body in enumerate(pages_content, start=1):
        page = doc.new_page()
        page.insert_text((50, 40), "CS520347 DevOps Lecture Series", fontsize=10)
        page.insert_text((50, 110), body, fontsize=12)
        page.insert_text((50, 780), f"Page {idx} of 3", fontsize=10)
    data = doc.tobytes()
    doc.close()
    return data


def test_pdf_extraction_strips_repeated_headers_and_page_numbers() -> None:
    pdf_bytes = _make_sample_pdf_bytes()
    extracted = extract_text_from_pdf_bytes(pdf_bytes)
    assert extracted.page_count == 3
    assert "FastAPI handles HTTP requests" in extracted.text
    assert "EBU R128 loudness normalization" in extracted.text
    assert "Real-Time Factor" in extracted.text
    # Repeated header and page numbers should be removed cleanly
    assert "CS520347 DevOps Lecture Series" not in extracted.text
    assert "Page 2 of 3" not in extracted.text


def test_pdf_extraction_rejects_empty_bytes() -> None:
    with pytest.raises(ValueError):
        extract_text_from_pdf_bytes(b"")


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", [PodcastMode.DUO, PodcastMode.SOLO])
@pytest.mark.parametrize("style", [PodcastStyle.CONVERSATIONAL, PodcastStyle.ACADEMIC, PodcastStyle.EXAM_PREP])
async def test_local_extractive_script_modes_and_styles(
    mode: PodcastMode, style: PodcastStyle, tmp_path
) -> None:
    settings = Settings(data_dir=tmp_path)
    cfg = GenerationConfig(mode=mode, style=style, length=PodcastLength.QUICK)
    sample = SAMPLE_DOCUMENTS[0]

    res = await generate_podcast_script(sample.text, cfg, sample.title, settings)
    assert res.provider_used == "local_extractive"
    assert not res.fallback_triggered
    assert len(res.turns) >= 4
    if mode == PodcastMode.SOLO:
        assert all(t.speaker_id == "host_a" for t in res.turns)
    else:
        speakers = {t.speaker_id for t in res.turns}
        assert speakers == {"host_a", "host_b"}
    for turn in res.turns:
        assert turn.tts_text.strip()
        assert len(turn.chunks) >= 1


@pytest.mark.asyncio
async def test_gemini_fallback_when_api_key_missing(tmp_path) -> None:
    settings = Settings(data_dir=tmp_path, gemini_api_key="")
    cfg = GenerationConfig(llm_provider=LLMProvider.GEMINI, llm_api_key=None)
    res = await generate_podcast_script(SAMPLE_DOCUMENTS[1].text, cfg, "DevOps Notes", settings)
    assert res.provider_used == "local_extractive"
    assert res.fallback_triggered is True
    assert len(res.turns) >= 4


@pytest.mark.asyncio
async def test_gemini_script_success_with_mock_http(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    mock_json = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": json.dumps(
                                {
                                    "title": "เจาะลึก TTS Distillation ฉบับเข้าใจง่าย",
                                    "turns": [
                                        {"speaker": "host_a", "text": "สวัสดีค่ะ วันนี้มาดูโมเดล TTS v2.1 ที่เร็วขึ้น 5.3x"},
                                        {"speaker": "host_b", "text": "ใช่ครับ แถมลด VRAM ลงได้ถึง 40%–70% เลยทีเดียว"},
                                    ],
                                },
                                ensure_ascii=False,
                            )
                        }
                    ]
                }
            }
        ]
    }

    class _MockClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args) -> None:
            pass

        async def post(self, *args, **kwargs):
            return httpx.Response(200, json=mock_json, request=httpx.Request("POST", "https://example.com"))

    monkeypatch.setattr(httpx, "AsyncClient", _MockClient)
    settings = Settings(data_dir=tmp_path)
    cfg = GenerationConfig(
        mode=PodcastMode.DUO,
        llm_provider=LLMProvider.GEMINI,
        llm_api_key="test-ephemeral-key",
    )
    res = await generate_podcast_script(SAMPLE_DOCUMENTS[0].text, cfg, "Paper", settings)
    assert res.provider_used.startswith("gemini:")
    assert not res.fallback_triggered
    assert res.title == "เจาะลึก TTS Distillation ฉบับเข้าใจง่าย"
    assert len(res.turns) == 2
    assert "5.3 เท่า" in res.turns[0].tts_text
    assert "40 ถึง 70 เปอร์เซ็นต์" in res.turns[1].tts_text
