"""PyMuPDF PDF text extraction with repeated header/footer stripping, Scanned PDF OCR fallback, and Multi-PDF support."""

from __future__ import annotations

import asyncio
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from app.config import Settings
from app.models import GenerationConfig
from app.services.ocr_service import ocr_pdf_pages_async


@dataclass
class ExtractedDocument:
    text: str
    page_count: int
    char_count: int
    pages_preview: list[str]
    title_hint: str | None = None
    ocr_pages_count: int = 0
    unread_pages_count: int = 0
    ocr_provider: str | None = None
    documents_count: int = 1


_PAGE_NUM_RE = re.compile(
    r"^\s*(?:[-–—•]*\s*\d+\s*[-–—•]*|page\s+\d+(?:\s*(?:of|/)\s*\d+)?|หน้า\s*\d+(?:\s*(?:/|จาก)\s*\d+)?)\s*$",
    re.IGNORECASE,
)


def _strip_repeated_headers_footers(pages: list[str]) -> list[str]:
    """Remove lines that repeat verbatim at top/bottom across >= 50% of pages (headers/footers)."""
    if len(pages) < 3:
        return pages

    top_counter: Counter[str] = Counter()
    bottom_counter: Counter[str] = Counter()
    split_pages: list[list[str]] = []

    for page in pages:
        lines = [ln.strip() for ln in page.splitlines() if ln.strip()]
        split_pages.append(lines)
        if lines:
            top_counter[lines[0]] += 1
            if len(lines) > 1:
                bottom_counter[lines[-1]] += 1

    threshold = max(2, int(len(pages) * 0.5))
    repeated_tops = {ln for ln, cnt in top_counter.items() if cnt >= threshold and len(ln) <= 120}
    repeated_bottoms = {
        ln for ln, cnt in bottom_counter.items() if cnt >= threshold and len(ln) <= 120
    }

    cleaned_pages: list[str] = []
    for lines in split_pages:
        last_idx = len(lines) - 1
        filtered = [
            line
            for idx, line in enumerate(lines)
            if not (idx == 0 and line in repeated_tops)
            and not (idx == last_idx and line in repeated_bottoms)
            and not _PAGE_NUM_RE.match(line)
        ]
        cleaned_pages.append("\n".join(filtered))
    return cleaned_pages


def _extract_raw_pages_sync(pdf_bytes: bytes) -> tuple[list[str], list[int], str | None, int]:
    """Extract per-page text and identify scanned/image-only pages needing OCR fallback."""
    if not pdf_bytes:
        raise ValueError("Empty PDF file")

    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        if doc.page_count == 0:
            raise ValueError("PDF contains zero pages")

        metadata_title = ((doc.metadata or {}).get("title") or "").strip() or None
        raw_pages: list[str] = []
        scanned_indices: list[int] = []
        for idx, page in enumerate(doc):
            # IMPORTANT: Do NOT pass sort=True — PyMuPDF's sort mode drops Thai combining
            # vowels and tone marks (zero-width/overlapping glyph bounding boxes).
            page_text = (page.get_text("text") or "").strip()
            raw_pages.append(page_text)
            # Something is drawn that the text layer does not cover; a blank page draws nothing.
            if len(page_text) < 20 and any(
                not page_text or "text" not in kind for kind, _ in page.get_bboxlog()
            ):
                scanned_indices.append(idx)
        return raw_pages, scanned_indices, metadata_title, doc.page_count
    finally:
        doc.close()


def count_pdf_pages(pdf_bytes: bytes) -> int:
    try:
        with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:
            return doc.page_count
    except RuntimeError as exc:  # PyMuPDF's errors for damaged files
        raise ValueError("Unreadable PDF file") from exc


def _finalize_extracted_document(
    raw_pages: list[str],
    metadata_title: str | None,
    page_count: int,
    max_chars: int,
    ocr_pages_count: int = 0,
    unread_pages_count: int = 0,
    ocr_provider: str | None = None,
) -> ExtractedDocument:
    cleaned_pages = _strip_repeated_headers_footers(raw_pages)
    combined = "\n\n".join(p for p in cleaned_pages if p.strip()).strip()
    if not combined:
        raise ValueError(
            "ไม่พบข้อความที่ดึงได้จากไฟล์ PDF นี้ (อาจเป็นไฟล์ภาพสแกน — "
            "กรุณาใส่ Gemini/OpenAI API Key เพื่อเปิดใช้ Vision OCR Fallback หรือติดตั้ง Tesseract)"
        )

    combined = combined[:max_chars]
    title_hint = metadata_title or next(
        (ln.strip() for ln in combined.splitlines() if 6 <= len(ln.strip()) <= 120), None
    )
    return ExtractedDocument(
        text=combined,
        page_count=page_count,
        char_count=len(combined),
        pages_preview=[p[:240] for p in cleaned_pages[:5]],
        title_hint=title_hint,
        ocr_pages_count=ocr_pages_count,
        unread_pages_count=unread_pages_count,
        ocr_provider=ocr_provider,
    )


def extract_text_from_pdf_bytes(pdf_bytes: bytes, max_chars: int = 120_000) -> ExtractedDocument:
    """Extract clean reading-order text from a PDF using PyMuPDF (synchronous, no OCR)."""
    raw_pages, _, metadata_title, page_count = _extract_raw_pages_sync(pdf_bytes)
    return _finalize_extracted_document(raw_pages, metadata_title, page_count, max_chars)


def extract_text_from_pdf_path(path: Path, max_chars: int = 120_000) -> ExtractedDocument:
    return extract_text_from_pdf_bytes(path.read_bytes(), max_chars=max_chars)


async def extract_text_from_pdf_async(
    pdf_bytes: bytes,
    *,
    config: GenerationConfig,
    settings: Settings,
    max_chars: int = 120_000,
) -> ExtractedDocument:
    """Async PDF extractor with automatic Scanned-PDF OCR Fallback for image-only pages."""
    raw_pages, scanned_indices, metadata_title, page_count = await asyncio.to_thread(
        _extract_raw_pages_sync, pdf_bytes
    )

    ocr_pages_count = 0
    ocr_provider: str | None = None
    if scanned_indices and config.enable_ocr_fallback:
        ocr_texts, provider = await ocr_pdf_pages_async(
            pdf_bytes, scanned_indices, config=config, settings=settings
        )
        if ocr_texts:
            ocr_provider = provider
            for page_idx, text in ocr_texts.items():
                if text.strip():
                    raw_pages[page_idx] = text.strip()
                    ocr_pages_count += 1

    return _finalize_extracted_document(
        raw_pages,
        metadata_title,
        page_count,
        max_chars,
        ocr_pages_count=ocr_pages_count,
        unread_pages_count=len(scanned_indices) - ocr_pages_count,
        ocr_provider=ocr_provider,
    )


async def extract_multiple_pdfs_async(
    pdf_items: list[tuple[str, bytes]],
    *,
    config: GenerationConfig,
    settings: Settings,
    max_chars: int = 120_000,
) -> ExtractedDocument:
    """Extract and label multiple PDFs concurrently for comparative Multi-Paper synthesis."""
    if not pdf_items:
        raise ValueError("ต้องระบุไฟล์ PDF อย่างน้อย 1 ไฟล์")

    per_doc_budget = max(8_000, max_chars // len(pdf_items))

    extracted_docs = await asyncio.gather(
        *(
            extract_text_from_pdf_async(raw, config=config, settings=settings, max_chars=per_doc_budget)
            for _, raw in pdf_items
        )
    )

    sections: list[str] = []
    previews: list[str] = []
    total_pages = 0
    total_ocr_pages = 0
    ocr_provider: str | None = None

    for idx, ((filename, _), extracted) in enumerate(zip(pdf_items, extracted_docs, strict=True), start=1):
        total_pages += extracted.page_count
        total_ocr_pages += extracted.ocr_pages_count
        if extracted.ocr_provider:
            ocr_provider = extracted.ocr_provider
        previews.extend(extracted.pages_preview[:2])
        doc_label = extracted.title_hint or filename
        sections.append(f"เอกสารที่ {idx} ({filename} - {doc_label}):\n{extracted.text}")

    combined = "\n\n".join(sections)[:max_chars]
    title_hint = f"สรุปเปรียบเทียบ {len(pdf_items)} เอกสาร: " + " & ".join(
        Path(name).stem for name, _ in pdf_items[:3]
    )
    return ExtractedDocument(
        text=combined,
        page_count=total_pages,
        char_count=len(combined),
        pages_preview=previews[:6],
        title_hint=title_hint[:140],
        ocr_pages_count=total_ocr_pages,
        unread_pages_count=sum(doc.unread_pages_count for doc in extracted_docs),
        ocr_provider=ocr_provider,
        documents_count=len(pdf_items),
    )
