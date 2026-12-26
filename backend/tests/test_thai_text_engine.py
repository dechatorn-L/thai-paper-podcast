"""Unit & regression tests for the clean-room Thai TTS text preprocessor and smart chunker."""

from __future__ import annotations

import pytest

from app.services.thai_text_engine import (
    _THAI_COMBINING_MARKS,
    apply_custom_pronunciations,
    chunk_text_smart,
    clean_document_text,
    find_protected_spans,
    normalize_for_thai_tts,
)


def test_clean_document_text_fixes_pdf_artifacts() -> None:
    raw = (
        "# บทคัดย่อ\n"
        "การท\u0e4d\u0e32งานของ trans-\nformer แบบ Text\u00adto\u00adSpeech ใน\u200bงานวิจัย [1, 2] "
        "ใช้ ﬁlter และ ﬂow matching **สำคัญมาก** `FP16` สวัสดี ่ครับ"
    )
    cleaned = clean_document_text(raw, strip_citations=True)
    assert "ทำงาน" in cleaned
    assert "transformer" in cleaned
    assert "Text-to-Speech" in cleaned
    assert "filter" in cleaned and "flow" in cleaned
    assert "[1, 2]" not in cleaned
    assert "**" not in cleaned and "`" not in cleaned
    assert "\u200b" not in cleaned
    assert "สวัสดี ่" not in cleaned


def test_clean_document_can_preserve_citations() -> None:
    raw = "ผลการทดลองสอดคล้องกับงานก่อนหน้า [3, 4]"
    kept = clean_document_text(raw, strip_citations=False)
    assert "[3, 4]" in kept


@pytest.mark.parametrize(
    ("raw", "expected_fragments"),
    [
        ("ค่าความแม่นยำ 98.5% และเร็วขึ้น 5.3x", ["98.5 เปอร์เซ็นต์", "5.3 เท่า"]),
        ("ลด VRAM ลง 40%–70% ใช้เวลา 120ms บนการ์ด 16GB", ["40 ถึง 70 เปอร์เซ็นต์", "120 มิลลิวินาที", "16 กิกะไบต์"]),
        ("ค่าใช้จ่าย ฿1,500 หรือ $49.99 ต่อเดือน", ["1500 บาท", "49.99 ดอลลาร์"]),
        ("โมเดล v2.1.0 มีความซับซ้อน O(n log n) และ SIM >= 0.89", ["เวอร์ชัน 2 จุด 1 จุด 0", "บิ๊กโอของ n log n", "มากกว่าหรือเท่ากับ 0.89"]),
        ("อัตราส่วน 16:9 และ CER = 2.4% ± 0.3%", ["16 ต่อ 9", "เท่ากับ", "บวกลบ 0.3 เปอร์เซ็นต์"]),
        ("พ.ศ. 2569 เดือน ม.ค. โดย รศ.ดร. สมชาย ฯลฯ", ["พุทธศักราช 2569", "มกราคม", "รองศาสตราจารย์ดอกเตอร์", "และอื่นๆ"]),
        ("Producer -> Consumer เปรียบเทียบ GPU/CPU และ BM25 vs. Vector", ["นำไปสู่", "GPU หรือ CPU", "เทียบกับ"]),
        ("ดูเพิ่มเติมที่ https://example.com/paper.pdf", ["ลิงก์เว็บไซต์"]),
    ],
)
def test_normalize_for_thai_tts_cases(raw: str, expected_fragments: list[str]) -> None:
    normalized = normalize_for_thai_tts(raw)
    for fragment in expected_fragments:
        assert fragment in normalized, f"Expected {fragment!r} inside {normalized!r}"


def test_bilingual_boundary_spacing() -> None:
    out = normalize_for_thai_tts("โมเดลTransformerแบบFP16ทำงานเร็วขึ้น")
    assert "โมเดล Transformer แบบ FP16 ทำงานเร็วขึ้น" == out


def test_protected_spans_detect_balanced_brackets_and_numbers() -> None:
    text = "ระบบ (เช่น Flow Matching และ Autoregressive Codec) ได้คะแนน F1 >= 0.95 ใน 1,250 ประโยค"
    spans = find_protected_spans(text)
    span_texts = [s.text for s in spans]
    assert any("Flow Matching" in s and s.startswith("(") and s.endswith(")") for s in span_texts)
    assert any("F1 >= 0.95" in s for s in span_texts)
    assert any("1,250" in s for s in span_texts)


def test_smart_chunker_never_splits_numbers_brackets_or_combining_marks() -> None:
    long_text = (
        "ในการทดลองระดับโปรดักชันกับข้อมูลภาษาไทยจำนวน 1,250 ประโยค เราพบว่าระบบเตรียมข้อความ "
        "(เช่น การตรวจจับวงเล็บซ้อนและตัวเลขทศนิยม 98.5%) ช่วยให้โมเดล Student v2.1 ทำงานเร็วขึ้น 5.3x "
        "โดยรักษาค่า Speaker Similarity (SIM >= 0.89) และความซับซ้อน O(n log n) ไว้ได้อย่างแม่นยำ "
        "นอกจากนี้ยังลดต้นทุนจาก ฿1,500 เหลือเพียง ฿450 ต่อแสนประโยคในระบบคิวแบบ Asynchronous ด้วย Redis และ Worker"
    )

    res = chunk_text_smart(long_text, max_chunk_chars=120)
    assert len(res.chunks) >= 3
    assert res.stats["protected_spans_count"] >= 5

    # Protected atomic expressions must remain whole inside a single chunk's raw_text
    atomic_items = [
        "1,250",
        "98.5%",
        "v2.1",
        "5.3x",
        "(SIM >= 0.89)",
        "O(n log n)",
        "฿1,500",
        "฿450",
    ]
    for item in atomic_items:
        assert any(item in c.raw_text for c in res.chunks), (
            f"Protected token {item!r} was sliced across chunks: {[c.raw_text for c in res.chunks]}"
        )

    # No chunk should begin with an orphaned Thai combining mark
    for chunk in res.chunks:
        assert chunk.raw_text and chunk.normalized_text
        assert chunk.raw_text[0] not in _THAI_COMBINING_MARKS
        assert chunk.normalized_text[0] not in _THAI_COMBINING_MARKS


def test_smart_chunker_handles_long_unspaced_thai_without_splitting_tone_marks() -> None:
    unspaced = "การประมวลผลภาษาธรรมชาติภาษาไทยสำหรับระบบสังเคราะห์เสียงอัจฉริยะที่มีความแม่นยำสูงมาก" * 4
    res = chunk_text_smart(unspaced, max_chunk_chars=90)
    assert len(res.chunks) >= 3
    for chunk in res.chunks:
        assert chunk.raw_text[0] not in _THAI_COMBINING_MARKS
        assert len(chunk.raw_text) <= 130


def test_nested_brackets_and_units_normalization() -> None:
    raw = "อัตราการสุ่ม 44.1kHz (เทียบเท่า 192KB ต่อวินาที) และ 3/4 ของกลุ่มตัวอย่างได้ >= 90%"
    res = chunk_text_smart(raw, max_chunk_chars=120)
    joined = res.normalized_text
    assert "44.1 กิโลเฮิรตซ์" in joined
    assert "192 กิโลไบต์" in joined
    assert "3 ต่อ 4" in joined
    assert "มากกว่าหรือเท่ากับ 90 เปอร์เซ็นต์" in joined


def test_thai_pdf_pua_and_shifted_tone_mark_repair() -> None:
    corrupted = "ความหน่วงต\uf70a\u0e4d\u0e32 งานวิจัยนี\uf714 เพื\u0477อลดขนาด"
    cleaned = clean_document_text(corrupted)
    assert "ความหน่วงต่ำ" in cleaned
    assert "งานวิจัยนี้" in cleaned
    assert "เพื่อลดขนาด" in cleaned


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # Rates are "per"; alternatives stay "or"
        ("วิ่ง 80 กม./ชม.", "วิ่ง 80 กิโลเมตร ต่อ ชั่วโมง"),
        ("ความเร็ว (กม./ชม.)", "ความเร็ว, กิโลเมตร ต่อ ชั่วโมง,"),
        ("อ่านได้ 5 MB/s", "อ่านได้ 5 เมกะไบต์ ต่อ วินาที"),
        ("จ่าย 300 บาท/เดือน", "จ่าย 300 บาท ต่อ เดือน"),
        ("กรอกวัน/เดือน/ปี", "กรอกวัน หรือ เดือน หรือ ปี"),
        ("นักเรียน/นักศึกษา", "นักเรียน หรือ นักศึกษา"),
        # Clock times versus ratios
        ("เริ่ม 10:30 น. ที่ห้องแล็บ", "เริ่ม 10 นาฬิกา 30 นาที ที่ห้องแล็บ"),
        ("เริ่มเวลา 9:05", "เริ่มเวลา 9 นาฬิกา 5 นาที"),
        ("เรียน 13:00 ถึง 14:30", "เรียน 13 นาฬิกา ถึง 14 นาฬิกา 30 นาที"),
        ("จอ 16:9", "จอ 16 ต่อ 9"),
        ("แบ่งข้อมูล 80:20", "แบ่งข้อมูล 80 ต่อ 20"),
        ("เจือจาง 1:10", "เจือจาง 1 ต่อ 10"),
        ("จอ 16:10", "จอ 16 ต่อ 10"),
        ("อัตราส่วน 12:15", "อัตราส่วน 12 ต่อ 15"),
        # Multiplication versus "times faster"
        ("เมทริกซ์ 3 x 4", "เมทริกซ์ 3 คูณ 4"),
        ("ภาพ 224x224", "ภาพ 224 คูณ 224"),
        ("เร็วขึ้น 5.3x 10 ครั้ง", "เร็วขึ้น 5.3 เท่า 10 ครั้ง"),
        ("รหัส 0x10", "รหัส 0x10"),
        # Dates are day first, unless that is impossible; fractions are untouched
        ("สอบ 5/12/2567", "สอบ 5 ธันวาคม 2567"),
        ("ส่ง 12/31/2024", "ส่ง 31 ธันวาคม 2024"),
        ("ราว 3/4 ของกลุ่ม", "ราว 3 ต่อ 4 ของกลุ่ม"),
    ],
)
def test_ambiguous_symbols_are_read_by_context(raw: str, expected: str) -> None:
    assert normalize_for_thai_tts(raw) == expected


def test_spaced_multiplication_is_never_split_across_chunks() -> None:
    text = "ตัวกรองขนาด 128 x 256 " * 12
    for max_chars in range(60, 90):
        chunks = chunk_text_smart(text, max_chunk_chars=max_chars).chunks
        assert len(chunks) > 1
        assert sum(c.raw_text.count("128 x 256") for c in chunks) == 12


def test_dictionary_reading_is_literal_text() -> None:
    assert apply_custom_pronunciations("ใช้ LaTeX", {"LaTeX": r"ลา\1เทค\n"}) == r"ใช้ ลา\1เทค\n"
