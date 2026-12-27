"""Clean-room open-source Thai TTS text preprocessor, protected-span detector, and smart chunker.

Designed specifically for Thai/English mixed academic papers, lecture slides, and study notes
where naive TTS splitting breaks numbers, parenthetical clauses, formulas, and technical terms.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable

from app.models import PreprocessResult, ProtectedSpan, TextChunk

# Thai combining vowels & tone marks that must NEVER be detached from their base consonant
_THAI_COMBINING_MARKS = frozenset(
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
_ASCII_TERM_RE = re.compile(r"[A-Za-z0-9._+#/-]+")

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
            r"\d[\d,]*(?:\.\d+)?(?:\s*[xX×]\s*\d[\d,]*(?:\.\d+)?)+"
            r"|[฿$€£]?\d{1,3}(?:,\d{3})+(?:\.\d+)?(?:%|x|X|ms|s|GB|MB|KB|TB|Hz|kHz|MHz|GHz)?"
            r"|[฿$€£]?\d+(?:\.\d+)?(?:\s*[-–—]\s*\d+(?:\.\d+)?)?(?:%|x|X|ms|GB|MB|KB|TB|kHz|MHz|GHz)"
            r"|v\d+(?:\.\d+){1,3}"
            r"|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b"
            r"|\b\d+(?:\.\d+)?:\d+(?:\.\d+)?\b(?:\s*น\.)?"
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
_SOFT_HYPHEN_LATIN_RE = re.compile(r"(?<=[A-Za-z])\u00ad(?=[A-Za-z])")
_HYPHEN_LINEBREAK_RE = re.compile(r"([A-Za-z])-\s*\n\s*([A-Za-z])")
_SPACE_BEFORE_COMBINING_RE = re.compile(r"\s+([\u0e31\u0e34-\u0e3a\u0e47-\u0e4e])")
_DECOMPOSED_SARA_AM_RE = re.compile(r"\u0e4d\u0e32")
_TONE_DECOMPOSED_SARA_AM_RE = re.compile(r"(?:\u0e4d([\u0e48-\u0e4b])\u0e32|([\u0e48-\u0e4b])\u0e4d\u0e32)")
_MARKDOWN_CLEAN_RE = re.compile(r"^\s{0,3}#{1,6}\s+|^\s*[-*•▪●]\s+|\*\*|__|~~|`+", re.MULTILINE)
_PARA_SPLIT_RE = re.compile(r"\n\s*\n")
_INLINE_NEWLINE_RE = re.compile(r"\s*\n\s*")
_MULTI_SPACE_RE = re.compile(r"[ \t]{2,}")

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

_Repl = str | Callable[[re.Match[str]], str]

_THAI_MONTHS = (
    "มกราคม", "กุมภาพันธ์", "มีนาคม", "เมษายน", "พฤษภาคม", "มิถุนายน",
    "กรกฎาคม", "สิงหาคม", "กันยายน", "ตุลาคม", "พฤศจิกายน", "ธันวาคม",
)


def _read_date(m: re.Match[str]) -> str:
    """Read d/m/y as a Thai date, or m/d/y when the middle number cannot be a month."""
    day, month = int(m.group(1)), int(m.group(2))
    if month > 12:
        day, month = month, day
    if not (1 <= day <= 31 and 1 <= month <= 12):
        return m.group(0)
    return f"{day} {_THAI_MONTHS[month - 1]} {m.group(3)}"


def _read_clock(m: re.Match[str]) -> str:
    """Read h:mm as a time only with evidence for one; "1:10" and 16:10 screens stay ratios."""
    cue, hour, minute, suffix = m.groups()
    looks_like_time = minute.startswith("0") or (len(hour) == 2 and (hour, minute) != ("16", "10"))
    if not (cue or suffix or looks_like_time):
        return m.group(0)
    minutes = f" {int(minute)} นาที" if int(minute) else ""
    return f"{cue or ''}{int(hour)} นาฬิกา{minutes}"


# Pre-compiled Thai TTS normalization pipeline (order-sensitive)
_TTS_NORMALIZE_RULES: tuple[tuple[re.Pattern[str], _Repl], ...] = (
    (re.compile(r"https?://[^\s)]+|www\.[^\s)]+"), "ลิงก์เว็บไซต์"),
    (
        re.compile(r"\b[vV](\d+(?:\.\d+){1,3})\b"),
        lambda m: "เวอร์ชัน " + " จุด ".join(m.group(1).split(".")),
    ),
    (re.compile(r"\bO\(([^)]{1,30})\)"), r"บิ๊กโอของ \1"),
    # Math & logical operators
    (re.compile(r"\s*(?:->|→|=>)\s*"), " นำไปสู่ "),
    (re.compile(r"\s*(?:>=|≥)\s*"), " มากกว่าหรือเท่ากับ "),
    (re.compile(r"\s*(?:<=|≤)\s*"), " น้อยกว่าหรือเท่ากับ "),
    (re.compile(r"\s*(?:!=|≠)\s*"), " ไม่เท่ากับ "),
    (re.compile(r"\s*≈\s*"), " ประมาณ "),
    (re.compile(r"(?<=[\s(])~\s*(?=\d)"), "ประมาณ "),
    (re.compile(r"±\s*"), " บวกลบ "),
    (re.compile(r"(?<=\w)\s*=\s*(?=\S)"), " เท่ากับ "),
    (re.compile(r"\s*&\s*"), " และ "),
    # Ranges, currencies, multipliers, percentages, technical units
    (re.compile(r"(\d+(?:\.\d+)?)\s*%?\s*[-–—]\s*(\d+(?:\.\d+)?)\s*%"), r"\1 ถึง \2 เปอร์เซ็นต์"),
    (re.compile(r"(?<!\d[-/])(\d+(?:\.\d+)?)\s*[–—]\s*(\d+(?:\.\d+)?)"), r"\1 ถึง \2"),
    (
        re.compile(r"฿\s*(\d{1,3}(?:,\d{3})*(?:\.\d+)?)"),
        lambda m: f"{m.group(1).replace(',', '')} บาท",
    ),
    (
        re.compile(r"\$\s*(\d{1,3}(?:,\d{3})*(?:\.\d+)?)"),
        lambda m: f"{m.group(1).replace(',', '')} ดอลลาร์",
    ),
    # "3 x 4" and "224x224" multiply; "5.3x 10 ครั้ง" is a multiplier and "0x10" is hex
    (re.compile(r"(?<=\d)(?:\s+[xX×]\s*|×\s*|(?<!\b0)[xX])(?=\d)"), " คูณ "),
    (re.compile(r"(\d+(?:\.\d+)?)\s*[xX](?=\s|$|[.,)\u0e00-\u0e7f])"), r"\1 เท่า"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*%"), r"\1 เปอร์เซ็นต์"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*ms\b"), r"\1 มิลลิวินาที"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*GB\b"), r"\1 กิกะไบต์"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*MB\b"), r"\1 เมกะไบต์"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*KB\b"), r"\1 กิโลไบต์"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*TB\b"), r"\1 เทราไบต์"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*GHz\b"), r"\1 กิกะเฮิรตซ์"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*MHz\b"), r"\1 เมกะเฮิรตซ์"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*kHz\b"), r"\1 กิโลเฮิรตซ์"),
    (re.compile(r"(\d+(?:\.\d+)?)\s*Hz\b"), r"\1 เฮิรตซ์"),
    (re.compile(r"((?:อัตราส่วน|สัดส่วน)\D{0,20}\d{1,3}):(\d{1,3})\b(?!:)"), r"\1 ต่อ \2"),
    (
        re.compile(r"(เวลา\s*)?(?<![\d:.])([01]?\d|2[0-3]):([0-5]\d)(?![\d:]|\s*นาที)(\s*น\.)?"),
        _read_clock,
    ),
    (re.compile(r"(?<!:)\b(\d{1,3}):(\d{1,3})\b(?!:)"), r"\1 ต่อ \2"),
    (re.compile(r"(?<![\d/])(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})(?![\d/])"), _read_date),
    (re.compile(r"(?<!/)\b([1-9]\d?)/([1-9]\d?)\b(?!/)"), r"\1 ต่อ \2"),
    (re.compile(r"(?<=\d),(?=\d{3}\b)"), ""),
    # Thai & academic abbreviations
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
    # Rates: a counted amount or a plain unit "per" something; "วัน/เดือน/ปี" is still a list
    (re.compile(rf"(?<=[{_THAI_CHAR_RANGE}A-Za-z])/s\b"), " ต่อ วินาที"),
    (re.compile(r"(?<=\bkm)/h\b"), " ต่อ ชั่วโมง"),
    (
        re.compile(
            rf"(\d\s*[{_THAI_CHAR_RANGE}]+|เมตร|บาท|ครั้ง|ไบต์)/"
            r"(วินาที|นาที|ชั่วโมง|วัน|สัปดาห์|เดือน|ปี|คน|ครั้ง)(?!/|ที่)"
        ),
        r"\1 ต่อ \2",
    ),
    (re.compile(r"(?i)\be\.g\.,?\s*"), "เช่น "),
    (re.compile(r"(?i)\bi\.e\.,?\s*"), "กล่าวคือ "),
    (re.compile(r"(?i)\betc\."), "และอื่นๆ"),
    (re.compile(r"(?i)\bvs\.?(?=\s)"), "เทียบกับ"),
    (re.compile(r"(?i)\bet\s+al\."), "และคณะ"),
    # Thai abbreviated months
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
    # Brackets, word slashes, Thai <-> ASCII spacing, and whitespace cleanup
    (re.compile(r"\(\s*([^()]+?)\s*\)"), r", \1, "),
    (re.compile(r"\[\s*([^\[\]]+?)\s*\]"), r", \1, "),
    (re.compile(rf"(?<=[{_THAI_CHAR_RANGE}A-Za-z0-9])/(?=[{_THAI_CHAR_RANGE}A-Za-z0-9])"), " หรือ "),
    (re.compile(rf"([{_THAI_CHAR_RANGE}])([A-Za-z0-9])"), r"\1 \2"),
    (re.compile(rf"([A-Za-z0-9])([{_THAI_CHAR_RANGE}])"), r"\1 \2"),
    (re.compile(r"\s*,\s*,+\s*"), ", "),
    (re.compile(r"\s+([,.;:!?])"), r"\1"),
    (_MULTI_SPACE_RE, " "),
    (re.compile(r"\n{3,}"), "\n\n"),
)


def clean_document_text(text: str, *, strip_citations: bool = True) -> str:
    """Clean PDF extraction artifacts, ligatures, broken hyphens, and markdown syntax."""
    if not text:
        return ""

    cleaned = unicodedata.normalize("NFC", text)
    cleaned = cleaned.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = cleaned.replace("ﬁ", "fi").replace("ﬂ", "fl").replace("\u00a0", " ")
    cleaned = _SOFT_HYPHEN_LATIN_RE.sub("-", cleaned).replace("\u00ad", "")
    cleaned = _ZERO_WIDTH_RE.sub("", cleaned)

    # Repair Thai PDF PUA / shifted tone-mark glyphs from Windows/Word/LaTeX fonts
    cleaned = cleaned.translate(_THAI_PDF_PUA_MAP)
    cleaned = _SHIFTED_THAI_TONE_RE.sub(lambda m: _SHIFTED_TONE_LOOKUP[m.group(1)], cleaned)

    # Fix decomposed Thai sara-am (nikhahit + optional tone + sara-aa) and stray spaces before combining marks
    cleaned = _TONE_DECOMPOSED_SARA_AM_RE.sub(lambda m: f"{m.group(1) or m.group(2)}\u0e33", cleaned)
    cleaned = _DECOMPOSED_SARA_AM_RE.sub("\u0e33", cleaned)
    cleaned = _SPACE_BEFORE_COMBINING_RE.sub(r"\1", cleaned)
    cleaned = _HYPHEN_LINEBREAK_RE.sub(r"\1\2", cleaned)
    cleaned = _MARKDOWN_CLEAN_RE.sub("", cleaned)

    if strip_citations:
        cleaned = _NUMERIC_CITATION_RE.sub("", cleaned)

    normalized_paragraphs = []
    for para in _PARA_SPLIT_RE.split(cleaned):
        joined = _MULTI_SPACE_RE.sub(" ", _INLINE_NEWLINE_RE.sub(" ", para)).strip()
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
                if not stack and 2 <= (idx - start + 1) <= max_span_len:
                    spans.append(
                        ProtectedSpan(kind="bracket", text=text[start : idx + 1], start=start, end=idx + 1)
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

    candidates.sort(key=lambda s: (s.start, -(s.end - s.start)))
    merged: list[ProtectedSpan] = []
    for span in candidates:
        if not merged or span.start >= merged[-1].end:
            merged.append(span)
    return merged


def apply_custom_pronunciations(
    text: str,
    custom_pronunciations: dict[str, str] | None = None,
) -> str:
    """Apply user-defined pronunciation dictionary (longest-term-first, combining-mark safe)."""
    if not text or not custom_pronunciations:
        return text

    out = text
    pairs = sorted(
        ((k.strip(), v.strip()) for k, v in custom_pronunciations.items() if k.strip() and v.strip()),
        key=lambda item: len(item[0]),
        reverse=True,
    )
    for term, reading in pairs:
        if _ASCII_TERM_RE.fullmatch(term):
            literal = reading.replace("\\", r"\\")
            out = re.sub(rf"(?<![A-Za-z0-9]){re.escape(term)}(?![A-Za-z0-9])", literal, out, flags=re.IGNORECASE)
        else:
            out = out.replace(term, reading)
    return out


def normalize_for_thai_tts(
    text: str,
    *,
    custom_pronunciations: dict[str, str] | None = None,
) -> str:
    """Transform mixed Thai/English technical text into smooth, TTS-ready Thai reading form."""
    if not text:
        return ""

    out = apply_custom_pronunciations(text, custom_pronunciations)
    for pattern, repl in _TTS_NORMALIZE_RULES:
        out = pattern.sub(repl, out)
    return out.strip()


def _is_inside_span(pos: int, spans: list[ProtectedSpan]) -> ProtectedSpan | None:
    for span in spans:
        if span.start >= pos:
            break
        if pos < span.end:
            return span
    return None


def _adjust_for_combining_mark(text: str, pos: int) -> int:
    """Never split immediately before a Thai combining vowel or tone mark."""
    while 0 < pos < len(text) and text[pos] in _THAI_COMBINING_MARKS:
        pos -= 1
    return pos


def _choose_split_point(segment: str, max_chars: int, spans: list[ProtectedSpan]) -> int:
    """Choose the best natural split offset <= max_chars without cutting protected spans."""
    if len(segment) <= max_chars:
        return len(segment)

    min_chunk = max(30, int(max_chars * 0.45))

    def _is_safe(idx: int) -> bool:
        return (
            0 < idx < len(segment)
            and _is_inside_span(idx, spans) is None
            and segment[idx] not in _THAI_COMBINING_MARKS
        )

    # Priority 1: Sentence terminator
    for idx in range(max_chars, min_chunk - 1, -1):
        if segment[idx - 1] in ".?!" and (idx == len(segment) or segment[idx] == " ") and _is_safe(idx):
            return idx

    # Priority 2: Thai clause cues
    best_cue = -1
    for cue in _THAI_CLAUSE_CUES:
        pos = segment.rfind(cue, min_chunk, max_chars)
        if pos > best_cue and _is_safe(pos):
            best_cue = pos
    if best_cue >= min_chunk:
        return best_cue

    # Priority 3: Punctuation or whitespace outside protected spans
    for chars in (",;:", " "):
        for idx in range(max_chars, min_chunk - 1, -1):
            if segment[idx - 1] in chars and _is_safe(idx):
                return idx

    # Priority 4: Split immediately before/after a blocking protected span
    blocking = _is_inside_span(max_chars, spans)
    if blocking is not None:
        if blocking.start >= 20:
            return _adjust_for_combining_mark(segment, blocking.start)
        if blocking.end <= int(max_chars * 1.45):
            return _adjust_for_combining_mark(segment, blocking.end)

    # Priority 5: Earlier whitespace, then hard cut avoiding combining marks
    for idx in range(min_chunk - 1, 15, -1):
        if segment[idx - 1] == " " and _is_safe(idx):
            return idx
    return max(1, _adjust_for_combining_mark(segment, max_chars))


def chunk_text_smart(
    text: str,
    *,
    max_chunk_chars: int = 180,
    strip_citations: bool = True,
    custom_pronunciations: dict[str, str] | None = None,
) -> PreprocessResult:
    """Run full clean -> single-pass protected-span detection -> smart chunking -> Thai TTS normalization."""
    cleaned = clean_document_text(text, strip_citations=strip_citations)
    paragraphs = [p.strip() for p in cleaned.split("\n\n") if p.strip()]
    max_bracket_len = max(60, max_chunk_chars - 20)

    chunks: list[TextChunk] = []
    total_protected = 0

    for para in paragraphs:
        # Scan protected spans once per paragraph (O(k)) instead of rescanning every slice (O(k^2))
        para_spans = find_protected_spans(para, max_bracket_len=max_bracket_len)
        n = len(para)
        offset = 0
        span_cursor = 0

        while offset < n:
            while span_cursor < len(para_spans) and para_spans[span_cursor].end <= offset:
                span_cursor += 1

            remaining_len = n - offset
            if remaining_len <= max_chunk_chars:
                end = n
                piece_spans = [s.text for s in para_spans[span_cursor:]]
            else:
                window_limit = offset + int(max_chunk_chars * 1.5)
                rel_spans: list[ProtectedSpan] = []
                for s in para_spans[span_cursor:]:
                    if s.start >= window_limit:
                        break
                    rel_spans.append(
                        ProtectedSpan(
                            kind=s.kind,
                            text=s.text,
                            start=max(0, s.start - offset),
                            end=s.end - offset,
                        )
                    )
                split_at = _choose_split_point(para[offset:], max_chunk_chars, rel_spans)
                end = offset + split_at
                piece_spans = [s.text for s in para_spans[span_cursor:] if s.end <= end]

            piece = para[offset:end].strip()
            offset = end
            while offset < n and para[offset].isspace():
                offset += 1

            if not piece:
                continue

            norm_piece = normalize_for_thai_tts(piece, custom_pronunciations=custom_pronunciations)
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
