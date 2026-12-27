"""Scanned PDF OCR Fallback supporting Vision LLMs (Gemini / OpenAI-compatible BYOK) and Tesseract CLI."""

from __future__ import annotations

import asyncio
import base64
import logging
import math
import shutil

import httpx
import pymupdf

from app.config import Settings
from app.metrics import OCR_PAGES_PROCESSED
from app.models import GenerationConfig, LLMProvider

logger = logging.getLogger(__name__)

_OCR_CONCURRENCY = 3
_MAX_PAGE_PIXELS = 8_000_000  # an A3 page at 160 dpi needs 5 million
_OCR_PROMPT = (
    "คุณคือระบบ OCR สำหรับเอกสารวิชาการภาษาไทยและอังกฤษ "
    "จงถอดข้อความทั้งหมดจากภาพหน้าเอกสารนี้อย่างถูกต้องตามลำดับการอ่าน "
    "รักษาตัวเลข สูตร เปอร์เซ็นต์ และศัพท์เทคนิคให้ครบถ้วน ห้ามแต่งข้อความเพิ่มและไม่ต้องใส่คำอธิบายเสริม"
)


def _render_page_png(page: pymupdf.Page, dpi: int) -> bytes:
    """Render at `dpi`, or lower for a huge page: its size comes from the uploaded file."""
    area = max(1.0, page.rect.width * page.rect.height)
    zoom = min(dpi / 72, math.sqrt(_MAX_PAGE_PIXELS / area))
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
    pixmap.set_dpi(dpi, dpi)
    return pixmap.tobytes("png")


def _render_pages_png_bytes(
    pdf_bytes: bytes, page_indices: list[int], dpi: int = 160
) -> dict[int, bytes]:
    """Open the PDF once and render all requested scanned pages to PNG bytes."""
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        return {idx: _render_page_png(doc[idx], dpi) for idx in page_indices}
    finally:
        doc.close()


async def _ocr_page_gemini_vision(
    client: httpx.AsyncClient, png_bytes: bytes, api_key: str, model: str
) -> str:
    b64 = base64.b64encode(png_bytes).decode("ascii")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": _OCR_PROMPT},
                    {"inline_data": {"mime_type": "image/png", "data": b64}},
                ]
            }
        ],
        "generationConfig": {"temperature": 0.0},
    }
    # Header, not ?key=: httpx logs full URLs and puts them in its error messages.
    resp = await client.post(url, headers={"x-goog-api-key": api_key}, json=payload)
    resp.raise_for_status()
    candidates = resp.json().get("candidates") or []
    if not candidates:
        return ""
    parts = candidates[0].get("content", {}).get("parts") or []
    return "\n".join(str(p.get("text") or "") for p in parts).strip()


async def _ocr_page_openai_vision(
    client: httpx.AsyncClient, png_bytes: bytes, api_key: str, base_url: str, model: str
) -> str:
    b64 = base64.b64encode(png_bytes).decode("ascii")
    endpoint = base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": model,
        "temperature": 0.0,
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": _OCR_PROMPT},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                ],
            }
        ],
    }
    resp = await client.post(endpoint, headers=headers, json=payload)
    resp.raise_for_status()
    return str(resp.json()["choices"][0]["message"]["content"] or "").strip()


async def _ocr_page_tesseract(png_bytes: bytes) -> str:
    tesseract = shutil.which("tesseract")
    if not tesseract:
        return ""
    proc = await asyncio.create_subprocess_exec(
        tesseract, "stdin", "stdout", "-l", "tha+eng",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, _ = await proc.communicate(input=png_bytes)
    return stdout.decode("utf-8", errors="ignore").strip() if proc.returncode == 0 else ""


def resolve_ocr_provider(config: GenerationConfig, settings: Settings) -> tuple[str, dict[str, str]]:
    """Determine best available OCR provider from ephemeral BYOK key, env key, or local Tesseract."""
    if config.llm_provider == LLMProvider.GEMINI:
        if key := (config.llm_api_key or settings.gemini_api_key or "").strip():
            return "gemini_vision", {
                "api_key": key,
                "model": (config.llm_model or settings.gemini_model).strip(),
            }
    if config.llm_provider == LLMProvider.OPENAI_COMPATIBLE:
        if key := config.openai_api_key(settings.openai_api_key):
            return "openai_vision", {
                "api_key": key,
                "base_url": (config.llm_base_url or settings.openai_base_url).strip(),
                "model": (config.llm_model or settings.openai_model).strip(),
            }

    if key := settings.gemini_api_key.strip():
        return "gemini_vision", {"api_key": key, "model": settings.gemini_model}
    if key := settings.openai_api_key.strip():
        return "openai_vision", {
            "api_key": key,
            "base_url": settings.openai_base_url,
            "model": settings.openai_model,
        }
    if shutil.which("tesseract"):
        return "tesseract", {}
    return "none", {}


async def ocr_pdf_pages_async(
    pdf_bytes: bytes,
    page_indices: list[int],
    config: GenerationConfig,
    settings: Settings,
    *,
    max_ocr_pages: int = 12,
) -> tuple[dict[int, str], str]:
    """Run bounded-parallel OCR fallback on image-only PDF pages up to max_ocr_pages."""
    provider, creds = resolve_ocr_provider(config, settings)
    target_indices = page_indices[:max_ocr_pages]
    if provider == "none" or not target_indices:
        return {}, provider

    rendered = await asyncio.to_thread(_render_pages_png_bytes, pdf_bytes, target_indices)
    sem = asyncio.Semaphore(_OCR_CONCURRENCY)
    results: dict[int, str] = {}

    async def _process_one(page_idx: int, client: httpx.AsyncClient | None) -> None:
        async with sem:
            try:
                png_bytes = rendered[page_idx]
                if provider == "gemini_vision" and client is not None:
                    text = await _ocr_page_gemini_vision(
                        client, png_bytes, creds["api_key"], creds["model"]
                    )
                elif provider == "openai_vision" and client is not None:
                    text = await _ocr_page_openai_vision(
                        client, png_bytes, creds["api_key"], creds["base_url"], creds["model"]
                    )
                else:
                    text = await _ocr_page_tesseract(png_bytes)
                if text:
                    results[page_idx] = text
                    OCR_PAGES_PROCESSED.labels(provider=provider).inc()
            except Exception as exc:
                # Type only: some httpx errors quote the header that carries the API key.
                logger.warning(
                    "OCR fallback (%s) failed for page %d: %s", provider, page_idx + 1, type(exc).__name__
                )

    if provider in ("gemini_vision", "openai_vision"):
        async with httpx.AsyncClient(timeout=60.0) as client:
            await asyncio.gather(*(_process_one(idx, client) for idx in target_indices))
    else:
        await asyncio.gather(*(_process_one(idx, None) for idx in target_indices))

    return results, provider
