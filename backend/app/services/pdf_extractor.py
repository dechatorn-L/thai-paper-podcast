from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pymupdf


@dataclass
class ExtractedDocument:
    text: str
    page_count: int
    char_count: int
    pages_preview: list[str]
    title_hint: str | None = None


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
        filtered: list[str] = []
        for idx, line in enumerate(lines):
            if idx == 0 and line in repeated_tops:
                continue
            if idx == len(lines) - 1 and line in repeated_bottoms:
                continue
            if _PAGE_NUM_RE.match(line):
                continue
            filtered.append(line)
        cleaned_pages.append("\n".join(filtered))

    return cleaned_pages


def extract_text_from_pdf_bytes(pdf_bytes: bytes, max_chars: int = 120_000) -> ExtractedDocument:
    """Extract clean reading-order text from a PDF using PyMuPDF."""
    if not pdf_bytes:
        raise ValueError("Empty PDF file")

    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        if doc.page_count == 0:
            raise ValueError("PDF contains zero pages")

        metadata_title = (doc.metadata or {}).get("title") or ""
        metadata_title = metadata_title.strip() or None

        raw_pages: list[str] = []
        for page in doc:
            # IMPORTANT: Do NOT pass sort=True — PyMuPDF's sort mode drops Thai combining
            # vowels and tone marks (zero-width/overlapping glyph bounding boxes).
            page_text = page.get_text("text") or ""
            raw_pages.append(page_text.strip())

        cleaned_pages = _strip_repeated_headers_footers(raw_pages)
        combined = "\n\n".join(p for p in cleaned_pages if p.strip()).strip()
        if not combined:
            raise ValueError(
                "ไม่พบข้อความที่ดึงได้จากไฟล์ PDF นี้ (อาจเป็นไฟล์ภาพสแกนที่ต้องผ่าน OCR ก่อน)"
            )

        if len(combined) > max_chars:
            combined = combined[:max_chars]

        title_hint = metadata_title
        if not title_hint:
            for line in combined.splitlines():
                candidate = line.strip()
                if 6 <= len(candidate) <= 120:
                    title_hint = candidate
                    break

        return ExtractedDocument(
            text=combined,
            page_count=doc.page_count,
            char_count=len(combined),
            pages_preview=[p[:240] for p in cleaned_pages[:5]],
            title_hint=title_hint,
        )
    finally:
        doc.close()


def extract_text_from_pdf_path(path: Path, max_chars: int = 120_000) -> ExtractedDocument:
    return extract_text_from_pdf_bytes(path.read_bytes(), max_chars=max_chars)
