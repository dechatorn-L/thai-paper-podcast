"""Clean-room open-source Thai TTS text preprocessor, protected-span detector, and smart chunker.

Designed specifically for Thai/English mixed academic papers, lecture slides, and study notes
where naive TTS splitting breaks numbers, parenthetical clauses, formulas, and technical terms.
"""

from __future__ import annotations

import re
import unicodedata

from app.models import PreprocessResult, ProtectedSpan, TextChunk

# Thai combining vowels & tone marks that must NEVER be detached from their base consonant
_THAI_COMBINING_MARKS = set(
    "\u0e31\u0e34\u0e35\u0e36\u0e37\u0e38\u0e39\u0e3a\u0e47\u0e48\u0e49\u0e4a\u0e4b\u0e4c\u0e4d\u0e4e"
)

# Standard Thai PDF Private Use Area (PUA) glyph mapping from Windows/Word/LaTeX Thai fonts
_THAI_PDF_PUA_MAP = str.maketrans(
    {
        "\uf700": "\u0e10",  # ฐ (descless)
        "\uf701": "\u0e34",  # ิ
        "\uf702": "\u0e35",  # ี
        "\uf703": "\u0e36",  # ึ
        "\uf704": "\u0e37",  # ื
        "\uf705": "\u0e48",  # ่
        "\uf706": "\u0e49",  # ้
        "\uf707": "\u0e4a",  # ๊
        "\uf708": "\u0e4b",  # ๋
        "\uf709": "\u0e4c",  # ์
        "\uf70a": "\u0e48",  # ่ (low/left)
        "\uf70b": "\u0e49",  # ้
        "\uf70c": "\u0e4a",  # ๊
        "\uf70d": "\u0e4b",  # ๋
        "\uf70e": "\u0e4c",  # ์
        "\uf70f": "\u0e0d",  # ญ (descless)
        "\uf710": "\u0e31",  # ั
        "\uf711": "\u0e4d",  # ํ
        "\uf712": "\u0e47",  # ็
        "\uf713": "\u0e48",  # ่ (high)
        "\uf714": "\u0e49",  # ้
        "\uf715": "\u0e4a",  # ๊
        "\uf716": "\u0e4b",  # ๋
        "\uf717": "\u0e4c",  # ์
        "\uf718": "\u0e38",  # ุ
        "\uf719": "\u0e39",  # ู
        "\uf71a": "\u0e3a",  # ฺ
    }
)
# Contextual Tahoma/MuPDF shifted Thai tone-mark repair (only when adjacent to Thai characters)
_SHIFTED_THAI_TONE_RE = re.compile(r"(?<=[\u0e00-\u0e7f])([\u0477\u0478\u0479\u047a\u047b])")
_SHIFTED_TONE_LOOKUP = {
    "\u0477": "\u0e48",  # ่
    "\u0478": "\u0e49",  # ้
    "\u0479": "\u0e4a",  # ๊
    "\u047a": "\u0e4b",  # ๋
    "\u047b": "\u0e4c",  # ์
}

_THAI_CHAR_RANGE = r"\u0e00-\u0e7f"

# Common Thai abbreviations mapped to natural spoken Thai
_THAI_ABBREV_MAP: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"ฯลฯ"), " และอื่นๆ "),
    (re.compile(r"พ\.ศ\.\s*"), "พุทธศักราช "),
    (re.compile(r"ค\.ศ\.\s*"), "คริสต์ศักราช "),
    (re.compile(r"รศ\.ดร\.\s*"), "รองศาสตราจารย์ดอกเตอร์ "),
    (re.compile(r"ผศ\.ดร\.\s*"), "ผู้ช่วยศาสตราจารย์ดอกเตอร์ "),
    (re.compile(r"ศ\.ดร\.\s*"), "ศาสตราจารย์ดอกเตอร์ "),
    (re.compile(r"รศ\.\s*"), "รองศาสตราจารย์ "),
    (re.compile(r"ผศ\.\s*"), "ผู้ช่วยศาสตราจารย์ "),
    (re.compile(r"ดร\.\s*"), "ดอกเตอร์ "),
    (re.compile(r"น\.ศ\."), "นักศึกษา"),
    (re.compile(r"ต\.ย\."), "ตัวอย่าง"),
    (re.compile(r"กม\."), "กิโลเมตร"),
    (re.compile(r"ชม\."), "ชั่วโมง"),
    (re.compile(r"(?i)\be\.g\.,?\s*"), "เช่น "),
    (re.compile(r"(?i)\bi\.e\.,?\s*"), "กล่าวคือ "),
    (re.compile(r"(?i)\betc\."), "และอื่นๆ"),
    (re.compile(r"(?i)\bvs\.?(?=\s)"), "เทียบกับ"),
    (re.compile(r"(?i)\bet\s+al\."), "และคณะ"),
]

_THAI_MONTHS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"ม\.ค\."), "มกราคม"),
    (re.compile(r"ก\.พ\."), "กุมภาพันธ์"),
    (re.compile(r"มี\.ค\."), "มีนาคม"),
    (re.compile(r"เม\.ย\."), "เมษายน"),
    (re.compile(r"พ\.ค\."), "พฤษภาคม"),
    (re.compile(r"มิ\.ย\."), "มิถุนายน"),
    (re.compile(r"ก\.ค\."), "กรกฎาคม"),
    (re.compile(r"ส\.ค\."), "สิงหาคม"),
    (re.compile(r"ก\.ย\."), "กันยายน"),
    (re.compile(r"ต\.ค\."), "ตุลาคม"),
    (re.compile(r"พ\.ย\."), "พฤศจิกายน"),
    (re.compile(r"ธ\.ค\."), "ธันวาคม"),
]

# Protected span patterns (matched on cleaned text before splitting)
_PROTECTED_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("url_or_code", re.compile(r"https?://\S+|www\.\S+")),
    (
        "formula",
        re.compile(
            r"\b[A-Za-z][A-Za-z0-9_/-]*\s*(?:>=|<=|!=|==|≈|≥|≤|=)\s*[-+]?\d+(?:\.\d+)?%?"
            r"|\bO\([^)]{1,30}\)"
            r"|\b[A-Za-z]\s*=\s*[A-Za-z0-9^*/+\-\s]{2,20}"
        ),
    ),
    (
        "number",
        re.compile(
            r"[฿$€£]?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?:%|x|X|ms|s|GB|MB|KB|TB|Hz|kHz|MHz|GHz)?"
            r"|[฿$€£]?\d+(?:\.\d+)?(?:\s*[-–—]\s*\d+(?:\.\d+)?)?(?:%|x|X|ms|GB|MB|KB|TB|kHz|MHz|GHz)"
            r"|v\d+(?:\.\d+){1,3}"
            r"|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b"
            r"|\b\d+(?:\.\d+)?:\d+(?:\.\d+)?\b"
            r"|±\s*\d+(?:\.\d+)?%?"
        ),
    ),
    (
        "tech_term",
        re.compile(
            r"\b[A-Za-z][A-Za-z0-9]*(?:[-_./+#][A-Za-z0-9+#]+)+\b"
            r"|\b[A-Za-z]{2,}(?:\s+[A-Za-z]{2,}){0,2}\b"
        ),
    ),
]

_NUMERIC_CITATION_RE = re.compile(r"\s*\[\s*\d+(?:\s*[,–\-]\s*\d+)*\s*\]")
_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")
_HYPHEN_LINEBREAK_RE = re.compile(r"([A-Za-z])-\s*\n\s*([A-Za-z])")
_SPACE_BEFORE_COMBINING_RE = re.compile(r"\s+([\u0e31\u0e34-\u0e3a\u0e47-\u0e4e])")
_DECOMPOSED_SARA_AM_RE = re.compile(r"\u0e4d\u0e32")
_TONE_DECOMPOSED_SARA_AM_RE = re.compile(r"(?:\u0e4d([\u0e48-\u0e4b])\u0e32|([\u0e48-\u0e4b])\u0e4d\u0e32)")
_MARKDOWN_HEADING_RE = re.compile(r"(?m)^\s{0,3}#{1,6}\s+")
_MARKDOWN_BULLET_RE = re.compile(r"(?m)^\s*[-*•▪●]\s+")
_MARKDOWN_EMPHASIS_RE = re.compile(r"(\*\*|__|~~|`+)")

# Preferred Thai clause-boundary cue words for natural breathing pauses
_THAI_CLAUSE_CUES = (
    " แต่",
    " และ",
    " หรือ",
    " โดย",
    " ซึ่ง",
    " ทำให้",
    " เพราะ",
    " ดังนั้น",
    " จากนั้น",
    " นอกจากนี้",
    " อย่างไรก็ตาม",
    " รวมถึง",
    " สำหรับ",
    " เพื่อให้",
)


def clean_document_text(text: str, *, strip_citations: bool = True) -> str:
    """Clean PDF extraction artifacts, ligatures, broken hyphens, and markdown syntax."""
    if not text:
        return ""

    # Normalize compatibility ligatures (fi, fl, fullwidth chars) while preserving Thai composition
    cleaned = unicodedata.normalize("NFC", text)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = cleaned.replace("ﬁ", "fi").replace("ﬂ", "fl").replace("\u00a0", " ")
    # Soft hyphens from PDF extractors: preserve hyphen between Latin words, strip otherwise
    cleaned = re.sub(r"(?<=[A-Za-z])\u00ad(?=[A-Za-z])", "-", cleaned)
    cleaned = cleaned.replace("\u00ad", "")
    cleaned = _ZERO_WIDTH_RE.sub("", cleaned)

    # Repair Thai PDF PUA / shifted tone-mark glyphs from Windows/Word/LaTeX fonts
    cleaned = cleaned.translate(_THAI_PDF_PUA_MAP)
    cleaned = _SHIFTED_THAI_TONE_RE.sub(lambda m: _SHIFTED_TONE_LOOKUP[m.group(1)], cleaned)

    # Fix decomposed Thai sara-am (nikhahit + optional tone + sara-aa) and stray spaces before combining marks
    cleaned = _TONE_DECOMPOSED_SARA_AM_RE.sub(
        lambda m: f"{m.group(1) or m.group(2)}\u0e33", cleaned
    )
    cleaned = _DECOMPOSED_SARA_AM_RE.sub("\u0e33", cleaned)
    cleaned = _SPACE_BEFORE_COMBINING_RE.sub(r"\1", cleaned)

    # Rejoin English words split across PDF line breaks by hyphens
    cleaned = _HYPHEN_LINEBREAK_RE.sub(r"\1\2", cleaned)

    # Strip markdown decorators so TTS won't pronounce symbols
    cleaned = _MARKDOWN_HEADING_RE.sub("", cleaned)
    cleaned = _MARKDOWN_BULLET_RE.sub("", cleaned)
    cleaned = _MARKDOWN_EMPHASIS_RE.sub("", cleaned)

    if strip_citations:
        cleaned = _NUMERIC_CITATION_RE.sub("", cleaned)

    # Collapse excessive blank lines & inline whitespace while preserving paragraph structure
    paragraphs = re.split(r"\n\s*\n", cleaned)
    normalized_paragraphs: list[str] = []
    for para in paragraphs:
        joined = re.sub(r"\s*\n\s*", " ", para)
        joined = re.sub(r"[ \t]{2,}", " ", joined).strip()
        if joined:
            normalized_paragraphs.append(joined)

    return "\n\n".join(normalized_paragraphs)


def _find_balanced_brackets(text: str, max_span_len: int = 110) -> list[ProtectedSpan]:
    """Stack-based balanced bracket parser so nested/parenthetical expressions stay intact."""
    pairs = {"(": ")", "[": "]", "{": "}"}
    closing = {")": "(", "]": "[", "}": "{"}
    stack: list[tuple[str, int]] = []
    spans: list[ProtectedSpan] = []

    for idx, ch in enumerate(text):
        if ch in pairs:
            stack.append((ch, idx))
        elif ch in closing:
            if stack and stack[-1][0] == closing[ch]:
                _, start = stack.pop()
                # Keep outermost balanced bracket group if reasonably sized
                if not stack and 2 <= (idx - start + 1) <= max_span_len:
                    spans.append(
                        ProtectedSpan(
                            kind="bracket",
                            text=text[start : idx + 1],
                            start=start,
                            end=idx + 1,
                        )
                    )
            else:
                stack.clear()
    return spans


def find_protected_spans(text: str, max_bracket_len: int = 110) -> list[ProtectedSpan]:
    """Identify spans (brackets, formulas, numbers, URLs, tech terms) that must not be split."""
    candidates: list[ProtectedSpan] = _find_balanced_brackets(text, max_span_len=max_bracket_len)

    for kind, pattern in _PROTECTED_PATTERNS:
        for match in pattern.finditer(text):
            candidates.append(
                ProtectedSpan(
                    kind=kind,  # type: ignore[arg-type]
                    text=match.group(0),
                    start=match.start(),
                    end=match.end(),
                )
            )

    # Sort by start asc, then longer span first so outer brackets/formulas win overlaps
    candidates.sort(key=lambda s: (s.start, -(s.end - s.start)))

    merged: list[ProtectedSpan] = []
    for span in candidates:
        if not merged or span.start >= merged[-1].end:
            merged.append(span)
    return merged


def normalize_for_thai_tts(text: str) -> str:
    """Transform mixed Thai/English technical text into smooth, TTS-ready Thai reading form."""
    if not text:
        return ""

    out = text

    # URLs -> short spoken label instead of spelling out every slash
    out = re.sub(r"https?://[^\s)]+|www\.[^\s)]+", "ลิงก์เว็บไซต์", out)

    # Version numbers: v2.1.0 -> เวอร์ชัน 2 จุด 1 จุด 0
    def _version_repl(m: re.Match[str]) -> str:
        parts = m.group(1).split(".")
        return "เวอร์ชัน " + " จุด ".join(parts)

    out = re.sub(r"\b[vV](\d+(?:\.\d+){1,3})\b", _version_repl, out)

    # Big-O complexity: O(n log n) -> บิ๊กโอของ n log n
    out = re.sub(r"\bO\(([^)]{1,30})\)", r"บิ๊กโอของ \1", out)

    # Mathematical & logical operators
    out = re.sub(r"\s*(?:->|→|=>)\s*", " นำไปสู่ ", out)
    out = re.sub(r"\s*(?:>=|≥)\s*", " มากกว่าหรือเท่ากับ ", out)
    out = re.sub(r"\s*(?:<=|≤)\s*", " น้อยกว่าหรือเท่ากับ ", out)
    out = re.sub(r"\s*(?:!=|≠)\s*", " ไม่เท่ากับ ", out)
    out = re.sub(r"\s*≈\s*", " ประมาณ ", out)
    out = re.sub(r"(?<=[\s(])~\s*(?=\d)", "ประมาณ ", out)
    out = re.sub(r"±\s*", " บวกลบ ", out)
    out = re.sub(r"(?<=\w)\s*=\s*(?=\S)", " เท่ากับ ", out)
    out = re.sub(r"\s*&\s*", " และ ", out)

    # Numeric ranges with units: 40%–70% or 40-70% -> 40 ถึง 70 เปอร์เซ็นต์
    out = re.sub(
        r"(\d+(?:\.\d+)?)\s*%?\s*[-–—]\s*(\d+(?:\.\d+)?)\s*%",
        r"\1 ถึง \2 เปอร์เซ็นต์",
        out,
    )
    # Plain numeric ranges: 12-180 or 2027-2029 (avoid dates with 3 parts)
    out = re.sub(r"(?<!\d[-/])(\d+(?:\.\d+)?)\s*[–—]\s*(\d+(?:\.\d+)?)", r"\1 ถึง \2", out)

    # Currencies: ฿1,500 -> 1500 บาท, $49.99 -> 49.99 ดอลลาร์
    out = re.sub(
        r"฿\s*(\d{1,3}(?:,\d{3})*(?:\.\d+)?)",
        lambda m: f"{m.group(1).replace(',', '')} บาท",
        out,
    )
    out = re.sub(
        r"\$\s*(\d{1,3}(?:,\d{3})*(?:\.\d+)?)",
        lambda m: f"{m.group(1).replace(',', '')} ดอลลาร์",
        out,
    )

    # Multipliers: 5.3x or 27.32X -> 5.3 เท่า
    out = re.sub(r"(\d+(?:\.\d+)?)\s*[xX](?=\s|$|[.,)\u0e00-\u0e7f])", r"\1 เท่า", out)

    # Percentages: 98.5% -> 98.5 เปอร์เซ็นต์
    out = re.sub(r"(\d+(?:\.\d+)?)\s*%", r"\1 เปอร์เซ็นต์", out)

    # Technical units attached to numbers
    unit_patterns = [
        (r"(\d+(?:\.\d+)?)\s*ms\b", r"\1 มิลลิวินาที"),
        (r"(\d+(?:\.\d+)?)\s*GB\b", r"\1 กิกะไบต์"),
        (r"(\d+(?:\.\d+)?)\s*MB\b", r"\1 เมกะไบต์"),
        (r"(\d+(?:\.\d+)?)\s*KB\b", r"\1 กิโลไบต์"),
        (r"(\d+(?:\.\d+)?)\s*TB\b", r"\1 เทราไบต์"),
        (r"(\d+(?:\.\d+)?)\s*GHz\b", r"\1 กิกะเฮิรตซ์"),
        (r"(\d+(?:\.\d+)?)\s*MHz\b", r"\1 เมกะเฮิรตซ์"),
        (r"(\d+(?:\.\d+)?)\s*kHz\b", r"\1 กิโลเฮิรตซ์"),
        (r"(\d+(?:\.\d+)?)\s*Hz\b", r"\1 เฮิรตซ์"),
    ]
    for pat, repl in unit_patterns:
        out = re.sub(pat, repl, out)

    # Ratios like 16:9 -> 16 ต่อ 9 (avoid timestamps like 08:30:00)
    out = re.sub(r"(?<!:)\b(\d{1,3}):(\d{1,3})\b(?!:)", r"\1 ต่อ \2", out)

    # Fractions like 3/4 -> 3 ใน 4 (only small denominators, avoid dates like 24/12/2026)
    out = re.sub(r"(?<!/)\b([1-9]\d?)/([1-9]\d?)\b(?!/)", r"\1 ต่อ \2", out)

    # Remove thousands commas inside numbers so TTS reads them continuously
    out = re.sub(r"(?<=\d),(?=\d{3}\b)", "", out)

    # Thai abbreviations & month names
    for pattern, replacement in _THAI_ABBREV_MAP:
        out = pattern.sub(replacement, out)
    for pattern, replacement in _THAI_MONTHS:
        out = pattern.sub(replacement, out)

    # Convert parenthetical brackets into soft comma pauses so speech flows naturally
    out = re.sub(r"\(\s*([^()]+?)\s*\)", r", \1, ", out)
    out = re.sub(r"\[\s*([^\[\]]+?)\s*\]", r", \1, ", out)

    # Replace slash between words (e.g., ไทย/อังกฤษ, GPU/CPU) with spoken "หรือ" / pause
    out = re.sub(rf"([{_THAI_CHAR_RANGE}A-Za-z0-9]+)/([{_THAI_CHAR_RANGE}A-Za-z0-9]+)", r"\1 หรือ \2", out)

    # Insert clean space at Thai <-> ASCII Latin/Number boundaries for smoother bilingual TTS
    out = re.sub(rf"([{_THAI_CHAR_RANGE}])([A-Za-z0-9])", r"\1 \2", out)
    out = re.sub(rf"([A-Za-z0-9])([{_THAI_CHAR_RANGE}])", r"\1 \2", out)

    # Clean duplicate punctuation & extra spaces
    out = re.sub(r"\s*,\s*,+\s*", ", ", out)
    out = re.sub(r"\s+([,.;:!?])", r"\1", out)
    out = re.sub(r"[ \t]{2,}", " ", out)
    out = re.sub(r"\n{3,}", "\n\n", out)

    return out.strip()


def _is_inside_span(pos: int, spans: list[ProtectedSpan]) -> ProtectedSpan | None:
    for span in spans:
        if span.start < pos < span.end:
            return span
    return None


def _adjust_for_combining_mark(text: str, pos: int) -> int:
    """Never split immediately before a Thai combining vowel or tone mark."""
    while pos > 0 and pos < len(text) and text[pos] in _THAI_COMBINING_MARKS:
        pos -= 1
    return pos


def _choose_split_point(segment: str, max_chars: int, spans: list[ProtectedSpan]) -> int:
    """Choose the best natural split offset <= max_chars without cutting protected spans."""
    if len(segment) <= max_chars:
        return len(segment)

    min_chunk = max(30, int(max_chars * 0.45))

    def _is_safe(idx: int) -> bool:
        if idx <= 0 or idx >= len(segment):
            return False
        if _is_inside_span(idx, spans) is not None:
            return False
        if segment[idx] in _THAI_COMBINING_MARKS:
            return False
        return True

    # Priority 1: Sentence terminator (. ? ! followed by space or Thai)
    for idx in range(max_chars, min_chunk - 1, -1):
        if segment[idx - 1] in ".?!" and (idx == len(segment) or segment[idx] == " "):
            if _is_safe(idx):
                return idx

    # Priority 2: Thai clause cues (" แต่", " และ", " โดย", ...)
    best_cue = -1
    for cue in _THAI_CLAUSE_CUES:
        pos = segment.rfind(cue, min_chunk, max_chars)
        if pos > best_cue and _is_safe(pos):
            best_cue = pos
    if best_cue >= min_chunk:
        return best_cue

    # Priority 3: Comma / semicolon / colon / whitespace outside protected spans
    for idx in range(max_chars, min_chunk - 1, -1):
        if segment[idx - 1] in ",;:" and _is_safe(idx):
            return idx

    for idx in range(max_chars, min_chunk - 1, -1):
        if segment[idx - 1] == " " and _is_safe(idx):
            return idx

    # Priority 4: If max_chars lands inside a protected span, split BEFORE the span if viable,
    # or right AFTER the span if the span starts very early (so we never slice a number/bracket!)
    blocking = _is_inside_span(max_chars, spans)
    if blocking is not None:
        if blocking.start >= 20:
            return _adjust_for_combining_mark(segment, blocking.start)
        if blocking.end <= int(max_chars * 1.45):
            return _adjust_for_combining_mark(segment, blocking.end)

    # Priority 5: Look slightly earlier for any whitespace
    for idx in range(min_chunk - 1, 15, -1):
        if segment[idx - 1] == " " and _is_safe(idx):
            return idx

    # Final fallback: hard cut avoiding combining marks
    return max(1, _adjust_for_combining_mark(segment, max_chars))


def chunk_text_smart(
    text: str,
    *,
    max_chunk_chars: int = 180,
    strip_citations: bool = True,
) -> PreprocessResult:
    """Run full clean -> protected-span detection -> smart chunking -> Thai TTS normalization."""
    cleaned = clean_document_text(text, strip_citations=strip_citations)
    paragraphs = [p.strip() for p in cleaned.split("\n\n") if p.strip()]

    chunks: list[TextChunk] = []
    total_protected = 0

    for para in paragraphs:
        remaining = para
        while remaining:
            spans = find_protected_spans(remaining, max_bracket_len=max(60, max_chunk_chars - 20))
            if len(remaining) <= max_chunk_chars:
                piece = remaining.strip()
                piece_spans = [s.text for s in spans]
                remaining = ""
            else:
                split_at = _choose_split_point(remaining, max_chunk_chars, spans)
                piece = remaining[:split_at].strip()
                piece_spans = [s.text for s in spans if s.end <= split_at]
                remaining = remaining[split_at:].strip()

            if not piece:
                continue

            norm_piece = normalize_for_thai_tts(piece)
            total_protected += len(piece_spans)
            chunks.append(
                TextChunk(
                    index=len(chunks),
                    raw_text=piece,
                    normalized_text=norm_piece,
                    char_count=len(norm_piece),
                    protected_spans=piece_spans[:8],
                )
            )

    normalized_full = "\n\n".join(c.normalized_text for c in chunks)
    avg_len = round(sum(c.char_count for c in chunks) / len(chunks), 1) if chunks else 0.0
    max_len = max((c.char_count for c in chunks), default=0)

    return PreprocessResult(
        cleaned_text=cleaned,
        normalized_text=normalized_full,
        chunks=chunks,
        stats={
            "raw_chars": len(text),
            "cleaned_chars": len(cleaned),
            "normalized_chars": len(normalized_full),
            "paragraph_count": len(paragraphs),
            "chunk_count": len(chunks),
            "protected_spans_count": total_protected,
            "avg_chunk_chars": avg_len,
            "max_chunk_chars": max_len,
        },
    )
