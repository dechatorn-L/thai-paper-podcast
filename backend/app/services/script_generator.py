"""Podcast script generator supporting Gemini, OpenAI-compatible APIs, Smart Local Extractive, Multi-Paper Synthesis, and Active Recall Quiz Mode."""

from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from app.config import Settings
from app.metrics import LLM_FALLBACKS
from app.models import (
    GenerationConfig,
    LLMProvider,
    PodcastLength,
    PodcastMode,
    PodcastStyle,
    ScriptTurn,
)
from app.services.thai_text_engine import chunk_text_smart, normalize_for_thai_tts

logger = logging.getLogger(__name__)

TurnKind = Literal["dialogue", "recall_question", "recall_answer"]

_LENGTH_TARGET_TURNS: dict[PodcastLength, tuple[int, int]] = {
    PodcastLength.QUICK: (4, 5),
    PodcastLength.STANDARD: (7, 9),
    PodcastLength.DEEP: (11, 14),
}

_LENGTH_MAX_POINTS: dict[PodcastLength, int] = {
    PodcastLength.QUICK: 2,
    PodcastLength.STANDARD: 3,
    PodcastLength.DEEP: 5,
}

_STYLE_GUIDANCE: dict[PodcastStyle, str] = {
    PodcastStyle.CONVERSATIONAL: (
        "ใช้ภาษาไทยแบบคุยกันเป็นกันเอง สนุก เข้าใจง่าย เหมือนรุ่นพี่เล่าให้รุ่นน้องฟังตอนนั่งรถหรือออกกำลังกาย "
        "แต่ยังคงความถูกต้องของศัพท์เทคนิคและตัวเลขสำคัญครบถ้วน"
    ),
    PodcastStyle.ACADEMIC: (
        "ใช้ภาษาไทยเชิงวิชาการที่สุภาพ กระชับ ชัดเจน เน้นโครงสร้าง ปัญหา วิธีการ ผลการทดลอง และข้อสรุป "
        "อธิบายศัพท์เทคนิคภาษาอังกฤษให้เข้าใจง่ายโดยไม่เสียความแม่นยำ"
    ),
    PodcastStyle.EXAM_PREP: (
        "เน้นสรุปจุดออกสอบ แนวคิดหลัก ความแตกต่างสำคัญ ตัวเลขหรือสูตรที่ต้องจำ พร้อมตั้งคำถามทบทวนความเข้าใจ "
        "และเฉลยสั้นๆ เพื่อให้ผู้ฟังจำเนื้อหาได้แม่น"
    ),
}

_DUO_LEAD_INS_A = (
    "ประเด็นแรกที่น่าสนใจมากเลยคือ ",
    "ต่อมาเป็นจุดที่สำคัญไม่แพ้กัน นั่นก็คือ ",
    "มาดูอีกหนึ่งไฮไลต์สำคัญในเอกสารนี้กันค่ะ ",
    "นอกจากนี้ยังมีรายละเอียดที่ควรรู้เพิ่มเติมคือ ",
    "และอีกประเด็นสุดท้ายที่อยากชวนโฟกัสคือ ",
)
_DUO_LEAD_INS_B = (
    "ตรงนี้น่าคิดมากครับ จุดที่เอกสารเน้นย้ำก็คือ ",
    "ใช่เลยครับ ถ้าเจาะลึกลงไปอีกนิด จะเห็นว่า ",
    "อีกมุมหนึ่งที่ช่วยให้เข้าใจภาพรวมชัดเจนขึ้นก็คือ ",
    "และที่สำคัญมากๆ สำหรับการนำไปใช้งานจริงคือ ",
    "สรุปใจความสำคัญของส่วนนี้ได้ชัดเลยว่า ",
)
_SOLO_PREFIXES = (
    "เริ่มจากประเด็นที่หนึ่ง ",
    "ประเด็นที่สองที่สำคัญมากคือ ",
    "ต่อมาในประเด็นที่สาม ",
    "ประเด็นที่สี่ที่น่าจับตามองคือ ",
    "และประเด็นสุดท้าย ",
)

_MAX_PROMPT_SOURCE_CHARS = 24_000

# Section header written by extract_multiple_pdfs_async
_DOC_SECTION_RE = re.compile(r"\n\n(?=เอกสารที่ \d+ \()")
_FENCE_JSON_RE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.DOTALL)
_WHITESPACE_RE = re.compile(r"\s+")
_ENGLISH_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_-]{1,}")
_THAI_RUN_RE = re.compile(r"[\u0e00-\u0e7f]{3,}")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.?!])\s+|\s{2,}")
_METRIC_HINT_RE = re.compile(r"\d+(?:\.\d+)?(?:%|x|ms|GB|MB)|>=|<=|=")
_RECALL_CUE_RE = re.compile(
    r"\b(?:[A-Za-z][A-Za-z0-9_-]{2,}|[฿$]?\d+(?:[.,]\d+)?(?:%|x|ms|GB|MB|kHz)?)"
)


@dataclass
class GeneratedScript:
    title: str
    turns: list[ScriptTurn]
    provider_used: str
    fallback_triggered: bool = False
    fallback_reason: str | None = None


def _build_turn(
    index: int,
    speaker_id: str,
    raw_text: str,
    config: GenerationConfig,
    *,
    pause_after_sec: float | None = None,
    turn_kind: TurnKind = "dialogue",
) -> ScriptTurn:
    is_a = speaker_id == "host_a"
    cleaned_raw = _WHITESPACE_RE.sub(" ", raw_text).strip()
    processed = chunk_text_smart(
        cleaned_raw,
        max_chunk_chars=config.max_chunk_chars,
        strip_citations=config.strip_citations,
        custom_pronunciations=config.custom_pronunciations,
    )
    chunk_texts = [c.normalized_text for c in processed.chunks if c.normalized_text]
    tts_text = (
        " ".join(chunk_texts)
        if chunk_texts
        else normalize_for_thai_tts(cleaned_raw, custom_pronunciations=config.custom_pronunciations)
    )
    return ScriptTurn(
        index=index,
        speaker_id="host_a" if is_a else "host_b",
        speaker_name=config.host_a_name if is_a else config.host_b_name,
        voice=config.host_a_voice if is_a else config.host_b_voice,
        raw_text=cleaned_raw,
        tts_text=tts_text,
        chunks=chunk_texts or [tts_text],
        pause_after_sec=pause_after_sec,
        turn_kind=turn_kind,
    )


def _extract_json_payload(raw_text: str) -> dict[str, Any]:
    """Safely parse JSON even if wrapped in markdown code fences."""
    text = raw_text.strip()
    if fence := _FENCE_JSON_RE.search(text):
        text = fence.group(1)
    else:
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("LLM JSON response is not an object")
    return data


def _fit_source_to_prompt(source_text: str, *, multi_doc: bool) -> str:
    """Trim to the prompt budget; short documents stay whole and the long ones share what is left."""
    sections = _DOC_SECTION_RE.split(source_text) if multi_doc else [source_text]
    budget = _MAX_PROMPT_SOURCE_CHARS
    shortest_first = sorted(range(len(sections)), key=lambda i: len(sections[i]))
    for done, i in enumerate(shortest_first):
        sections[i] = sections[i][: budget // (len(sections) - done)]
        budget -= len(sections[i])
    return "\n\n".join(sections)


def _build_llm_prompt(
    source_text: str,
    config: GenerationConfig,
    source_name: str,
    *,
    document_names: list[str] | None = None,
) -> str:
    min_turns, max_turns = _LENGTH_TARGET_TURNS[config.length]
    role_desc = (
        f"รูปแบบ: พอดแคสต์คุย 2 คน ระหว่าง host_a ชื่อ '{config.host_a_name}' (ผู้ดำเนินรายการหลัก) "
        f"และ host_b ชื่อ '{config.host_b_name}' (ผู้ร่วมรายการที่ช่วยถามจุดสำคัญ ยกตัวอย่าง และสรุปประเด็น) "
        f"สลับกันพูดอย่างเป็นธรรมชาติ {min_turns} ถึง {max_turns} ช่วง (turns)"
        if config.mode == PodcastMode.DUO
        else f"รูปแบบ: พอดแคสต์บรรยายคนเดียวโดย host_a ชื่อ '{config.host_a_name}' "
        f"แบ่งเป็น {min_turns} ถึง {max_turns} ช่วงสั้นๆ (ทุก turn ใช้ speaker='host_a') "
        "เริ่มจากเกริ่นนำ ประเด็นหลักทีละข้อ และปิดท้ายสรุป"
    )

    is_multi_doc = bool(document_names and len(document_names) > 1)
    multi_doc_clause = (
        f"\nโหมดเปรียบเทียบหลายเอกสาร ({len(document_names)} ฉบับ: {', '.join(document_names)}): "
        "กรุณาเปรียบเทียบจุดเหมือน จุดต่าง วิธีการ และข้อสรุปร่วมระหว่างเอกสารแต่ละฉบับอย่างชัดเจน\n"
        if is_multi_doc
        else ""
    )
    recall_clause = (
        '\nโหมด Active Recall ทบทวนความรู้: ต่อท้ายสคริปต์ด้วยช่วงคำถามทบทวน 3 ข้อ '
        'โดยแยกเป็น turn คำถาม (ใส่ "turn_kind": "recall_question" และ "pause_after_sec": 3.5) '
        'สลับกับ turn เฉลยสั้นๆ กระชับ (ใส่ "turn_kind": "recall_answer")\n'
        if config.active_recall
        else ""
    )

    return (
        "คุณคือนักเขียนสคริปต์พอดแคสต์ภาษาไทยสำหรับนักศึกษาและนักวิจัย "
        "จงแปลงเนื้อหาเอกสารด้านล่างให้เป็นสคริปต์เสียงพอดแคสต์ภาษาไทยที่ฟังลื่นไหล\n\n"
        f"{role_desc}\n"
        f"สไตล์: {_STYLE_GUIDANCE[config.style]}\n"
        f"{multi_doc_clause}{recall_clause}"
        "ข้อกำหนดสำคัญ:\n"
        "1. ห้ามใช้สัญลักษณ์มาร์กดาวน์ เช่น **, #, -, หรือบูลเล็ตในบทพูด\n"
        "2. แต่ละ turn ควรมีความยาวประมาณ 2-4 ประโยค (140-360 ตัวอักษร) เพื่อจังหวะการฟังที่พอดี\n"
        "3. รักษาตัวเลข สถิติ และศัพท์เทคนิคสำคัญจากต้นฉบับให้ถูกต้อง อย่าแต่งข้อเท็จจริงเพิ่ม\n"
        "4. ตอบกลับเป็น JSON เท่านั้น ตามโครงสร้างนี้:\n"
        '{"title": "ชื่อตอนภาษาไทยกระชับ", "turns": [{"speaker": "host_a", "text": "...", "turn_kind": "dialogue", "pause_after_sec": null}]}\n\n'
        f"ชื่อเอกสารอ้างอิง: {source_name}\n"
        f"เนื้อหาต้นฉบับ:\n{_fit_source_to_prompt(source_text, multi_doc=is_multi_doc)}"
    )


async def _generate_via_gemini(
    source_text: str,
    config: GenerationConfig,
    source_name: str,
    api_key: str,
    model: str,
    *,
    document_names: list[str] | None = None,
) -> GeneratedScript:
    prompt = _build_llm_prompt(source_text, config, source_name, document_names=document_names)
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }
    async with httpx.AsyncClient(timeout=60.0) as client:
        # Header, not ?key=: httpx logs full URLs and puts them in its error messages.
        resp = await client.post(url, headers={"x-goog-api-key": api_key}, json=payload)
        resp.raise_for_status()
        body = resp.json()

    candidates = body.get("candidates") or []
    if not candidates:
        raise ValueError("Gemini returned empty candidates")
    parsed = _extract_json_payload(candidates[0]["content"]["parts"][0]["text"])
    return _parse_llm_turns(parsed, config, source_name, provider_used=f"gemini:{model}")


async def _generate_via_openai_compatible(
    source_text: str,
    config: GenerationConfig,
    source_name: str,
    api_key: str,
    base_url: str,
    model: str,
    *,
    document_names: list[str] | None = None,
) -> GeneratedScript:
    prompt = _build_llm_prompt(source_text, config, source_name, document_names=document_names)
    endpoint = base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": model,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "You output strict JSON podcast scripts in natural Thai."},
            {"role": "user", "content": prompt},
        ],
    }
    # Not 60 s: a model that reasons first sends nothing until the whole script is written.
    async with httpx.AsyncClient(timeout=180.0) as client:
        resp = await client.post(endpoint, headers=headers, json=payload)
        resp.raise_for_status()
        body = resp.json()

    parsed = _extract_json_payload(body["choices"][0]["message"]["content"])
    return _parse_llm_turns(
        parsed, config, source_name, provider_used=f"openai_compatible:{model}"
    )


def _parse_llm_turns(
    parsed: dict[str, Any], config: GenerationConfig, source_name: str, provider_used: str
) -> GeneratedScript:
    raw_turns = parsed.get("turns")
    if not isinstance(raw_turns, list) or not raw_turns:
        raise ValueError("LLM response missing non-empty 'turns' array")

    turns: list[ScriptTurn] = []
    for item in raw_turns:
        if not isinstance(item, dict) or not (text := str(item.get("text") or "").strip()):
            continue
        raw_speaker = str(item.get("speaker") or "host_a").strip().lower()
        speaker_id = (
            "host_a"
            if config.mode == PodcastMode.SOLO
            else ("host_b" if raw_speaker in {"host_b", "b", "cohost"} else "host_a")
        )
        raw_kind = str(item.get("turn_kind") or "dialogue").strip().lower()
        turn_kind: TurnKind = (
            raw_kind if raw_kind in {"dialogue", "recall_question", "recall_answer"} else "dialogue"  # type: ignore[assignment]
        )
        raw_pause = item.get("pause_after_sec")
        pause_sec = (
            round(float(raw_pause), 2)
            if isinstance(raw_pause, int | float) and 0.0 < float(raw_pause) <= 10.0
            else (3.5 if turn_kind == "recall_question" else None)
        )
        turns.append(
            _build_turn(
                len(turns), speaker_id, text, config, pause_after_sec=pause_sec, turn_kind=turn_kind
            )
        )

    if not turns:
        raise ValueError("LLM produced zero valid turns")

    title = (config.title or str(parsed.get("title") or "") or source_name).strip()[:150]
    return GeneratedScript(title=title, turns=turns, provider_used=provider_used)


def _tokenize_for_scoring(text: str) -> list[str]:
    """Lightweight Thai/English token extractor for TF-IDF-style extractive sentence scoring."""
    english = _ENGLISH_TOKEN_RE.findall(text.lower())
    thai_grams: list[str] = []
    for run in _THAI_RUN_RE.findall(text):
        if len(run) <= 6:
            thai_grams.append(run)
        else:
            thai_grams.extend(run[i : i + 4] for i in range(0, len(run) - 3, 2))
    return english + thai_grams


def _split_into_candidate_segments(cleaned_text: str) -> list[str]:
    """Split cleaned text into meaningful paragraph/sentence segments for extractive summarization."""
    segments: list[str] = []
    for para in (p.strip() for p in cleaned_text.split("\n\n") if len(p.strip()) >= 20):
        if len(para) <= 360:
            segments.append(para)
            continue
        buf = ""
        for part in (p.strip() for p in _SENTENCE_SPLIT_RE.split(para) if p.strip()):
            if len(buf) + len(part) + 1 <= 320:
                buf = f"{buf} {part}".strip()
            else:
                if buf:
                    segments.append(buf)
                buf = part
        if buf:
            segments.append(buf)
    return segments or ([cleaned_text[:360]] if cleaned_text.strip() else [])


def _rank_key_segments(segments: list[str], target_count: int, doc_ids: list[int]) -> list[str]:
    """Select the most informative segments, at least one per document, in their original order."""
    if len(segments) <= target_count:
        return segments

    doc_tokens = [_tokenize_for_scoring(seg) for seg in segments]
    df: Counter[str] = Counter()
    for tokens in doc_tokens:
        df.update(set(tokens))

    total_docs = len(segments)
    scored: list[tuple[int, float]] = []
    for idx, (seg, tokens) in enumerate(zip(segments, doc_tokens, strict=False)):
        if not tokens:
            scored.append((idx, 0.0))
            continue
        tf = Counter(tokens)
        tfidf = sum(
            (count / len(tokens)) * math.log((total_docs + 1) / (df[tok] + 1))
            for tok, count in tf.items()
        )
        bonus = (0.25 if _METRIC_HINT_RE.search(seg) else 0.0) + (
            0.2 if idx in (0, total_docs - 1) else 0.0
        )
        scored.append((idx, tfidf + bonus))

    ranked = [idx for idx, _ in sorted(scored, key=lambda x: x[1], reverse=True)]
    best_of_doc: dict[int, int] = {}
    for idx in ranked:
        best_of_doc.setdefault(doc_ids[idx], idx)
    ranked.sort(key=lambda idx: best_of_doc[doc_ids[idx]] != idx)  # stable: the rest stay in score order
    return [segments[i] for i in sorted(ranked[:target_count])]


def _extract_recall_quiz_items(
    key_segments: list[str], title: str, max_questions: int = 3
) -> list[tuple[str, str]]:
    """Build deterministic Thai Active Recall Q&A pairs grounded in extracted key segments."""
    items: list[tuple[str, str]] = []
    for idx, seg in enumerate(key_segments[:max_questions], start=1):
        snippet = seg[:185].rstrip("., ")
        if metric_match := _RECALL_CUE_RE.search(seg):
            question = (
                f"คำถามทบทวนข้อที่ {idx} จากเรื่อง {title}: "
                f"ประเด็นสำคัญที่เกี่ยวข้องกับ {metric_match.group(0)} ที่เราเพิ่งสรุปไปมีใจความหลักว่าอย่างไร ลองนึกคำตอบในใจสักครู่ครับ"
            )
        else:
            question = (
                f"คำถามทบทวนข้อที่ {idx}: จากประเด็นที่ {idx} ของบทเรียนนี้ "
                "ข้อสรุปหรือแนวคิดแกนหลักคืออะไร ลองทบทวนในใจประมาณ 3 วินาทีครับ"
            )
        items.append((question, f"เฉลยข้อที่ {idx}: ใจความสำคัญคือ {snippet}"))

    return items or [
        (
            f"คำถามทบทวนข้อที่ 1: เป้าหมายหลักของเรื่อง {title} คืออะไร ลองนึกคำตอบในใจสักครู่ครับ",
            f"เฉลยข้อที่ 1: เรื่อง {title} มุ่งเน้นการสรุปปัญหา วิธีการ และผลลัพธ์สำคัญของเอกสารชุดนี้ให้เข้าใจและนำไปประยุกต์ใช้ได้ทันที",
        )
    ]


def generate_local_extractive_script(
    cleaned_text: str,
    config: GenerationConfig,
    source_name: str,
    *,
    document_names: list[str] | None = None,
    fallback_triggered: bool = False,
    fallback_reason: str | None = None,
) -> GeneratedScript:
    """Zero-API-key Thai podcast script generator using extractive ranking + conversational framing."""
    is_multi_doc = bool(document_names and len(document_names) > 1)
    sections = _DOC_SECTION_RE.split(cleaned_text) if is_multi_doc else [cleaned_text]
    segments: list[str] = []
    doc_ids: list[int] = []
    for doc_id, section in enumerate(sections):
        found = _split_into_candidate_segments(section)
        segments += found
        doc_ids += [doc_id] * len(found)
    max_points = _LENGTH_MAX_POINTS[config.length]
    if is_multi_doc:
        max_points = max(max_points, min(6, len(document_names or []) + 1))

    key_segments = _rank_key_segments(segments, target_count=max_points, doc_ids=doc_ids)

    inferred_title = config.title
    if not inferred_title:
        if is_multi_doc and document_names:
            inferred_title = f"เปรียบเทียบ {len(document_names)} เอกสาร: " + " vs ".join(document_names[:2])
        else:
            first_line = segments[0].split(":")[0] if segments else source_name
            inferred_title = first_line if 8 <= len(first_line) <= 90 else source_name
    title = inferred_title.strip()[:140]

    raw_dialogue: list[tuple[str, str, float | None, TurnKind]] = []

    def add(
        speaker: str,
        text: str,
        pause: float | None = None,
        kind: TurnKind = "dialogue",
    ) -> None:
        raw_dialogue.append((speaker, text, pause, kind))

    a, b, n_pts = config.host_a_name, config.host_b_name, len(key_segments)

    if config.mode == PodcastMode.DUO:
        if is_multi_doc and document_names:
            add(
                "host_a",
                f"สวัสดีค่ะทุกคน พบกับ{a} ในตอนพิเศษ Multi-Paper Synthesis "
                f"วันนี้เรานำเอกสารทั้งหมด {len(document_names)} ฉบับ ได้แก่ {', '.join(document_names[:3])} "
                "มาสรุปเทียบประเด็นสำคัญกันในตอนเดียวเลยค่ะ",
            )
            add(
                "host_b",
                f"สวัสดีครับ{a} ผม{b}พร้อมช่วยเทียบจุดเหมือนและจุดต่างของแต่ละเอกสาร "
                "เพื่อดูว่าแนวคิดไหนเสริมกันและนำไปใช้งานจริงอย่างไรครับ",
            )
        else:
            duo_intros: dict[PodcastStyle, tuple[str, str]] = {
                PodcastStyle.EXAM_PREP: (
                    f"สวัสดีครับ กลับมาเจอกันในพอดแคสต์ติวสรุปก่อนสอบ กับ{a} "
                    f"วันนี้เราจะมาเจาะประเด็นสำคัญจากเรื่อง {title} แบบเน้นจุดที่ต้องจำกันเลยครับ",
                    f"สวัสดีครับ{a} และผู้ฟังทุกคน ผม{b}พร้อมช่วยสรุปให้ฟังง่ายๆ "
                    f"เนื้อหานี้มีทั้งหมด {n_pts} ประเด็นหลักที่ออกสอบและเอาไปใช้ต่อได้บ่อย เริ่มที่จุดแรกกันเลยดีกว่าครับ",
                ),
                PodcastStyle.ACADEMIC: (
                    f"สวัสดีค่ะ ต้อนรับสู่สรุปบทความและเนื้อหาวิชาการ ดิฉัน{a} "
                    f"ร่วมกับ{b} วันนี้เรานำประเด็นสำคัญจากเอกสาร {title} มาสรุปให้ฟังอย่างกระชับค่ะ",
                    f"ครับผม เราได้คัดกรอง {n_pts} ประเด็นแกนหลักพร้อมตัวเลขและแนวคิดสำคัญจากต้นฉบับมาเรียบร้อยแล้ว "
                    "มาเริ่มดูภาพรวมและจุดตั้งต้นของเรื่องนี้กันเลยครับ",
                ),
                PodcastStyle.CONVERSATIONAL: (
                    f"สวัสดีค่ะทุกคน ยินดีต้อนรับสู่พอดแคสต์สรุปความรู้ฟังเพลินๆ กับ{a} "
                    f"วันนี้เราหยิบเรื่อง {title} มาย่อยให้เข้าใจง่าย ฟังระหว่างเดินทางหรือออกกำลังกายได้เลยค่ะ",
                    f"หวัดดีครับทุกคน {b}เองครับ เอกสารชุดนี้มีรายละเอียดเยอะพอสมควร "
                    "เดี๋ยวเราสองคนช่วยกันแกะทีละประเด็นสำคัญให้เห็นภาพชัดๆ กันครับ",
                ),
            }
            intro_a, intro_b = duo_intros[config.style]
            add("host_a", intro_a)
            add("host_b", intro_b)

        for idx, seg in enumerate(key_segments):
            if idx % 2 == 0:
                add("host_a", f"{_DUO_LEAD_INS_A[idx % len(_DUO_LEAD_INS_A)]}{seg}")
                if idx + 1 < n_pts:
                    add(
                        "host_b",
                        "ฟังแล้วเห็นภาพชัดขึ้นเยอะเลยครับ แล้วในส่วนถัดไปมีแนวคิดหรือผลลัพธ์อะไรที่น่าสนใจต่อจากนี้บ้างครับ",
                    )
            else:
                add("host_b", f"{_DUO_LEAD_INS_B[idx % len(_DUO_LEAD_INS_B)]}{seg}")
                if idx + 1 < n_pts:
                    add(
                        "host_a",
                        "เป็นจุดที่เชื่อมโยงกันได้ดีมากเลยค่ะ งั้นเราไปดูประเด็นสำคัญถัดไปกันต่อเลย",
                    )
    else:
        add(
            "host_a",
            f"สวัสดีค่ะ ดิฉัน{a} วันนี้จะมาสรุปเนื้อหาสำคัญจากเรื่อง {title} "
            f"แบบกระชับเข้าใจง่าย รวมทั้งหมด {n_pts} ประเด็นหลักค่ะ",
        )
        for idx, seg in enumerate(key_segments):
            add("host_a", f"{_SOLO_PREFIXES[idx % len(_SOLO_PREFIXES)]}{seg}")

    # Shared Active Recall Quiz Segment (3 questions with 3.5s thinking pause)
    if config.active_recall:
        quiz_items = _extract_recall_quiz_items(key_segments, title, max_questions=3)
        answer_speaker = "host_b" if config.mode == PodcastMode.DUO else "host_a"
        add(
            "host_a",
            f"ก่อนจบตอน มาเข้าสู่ช่วง Active Recall ทบทวนความจำ {len(quiz_items)} ข้อกันค่ะ "
            "หลังจบแต่ละคำถามเราจะเว้นจังหวะเงียบให้ผู้ฟังลองคิดคำตอบในใจก่อนฟังเฉลยนะคะ",
        )
        for q_text, a_text in quiz_items:
            add("host_a", q_text, pause=3.5, kind="recall_question")
            add(answer_speaker, a_text, kind="recall_answer")

    # Outro
    if config.mode == PodcastMode.DUO:
        if config.style == PodcastStyle.EXAM_PREP:
            add(
                "host_a",
                f"และนี่ก็คือสรุปจุดเน้นทั้งหมดของเรื่อง {title} ค่ะ ลองทบทวนศัพท์เทคนิคและตัวเลขสำคัญที่พูดถึงเมื่อสักครู่กันอีกรอบนะคะ",
            )
            add("host_b", "ขอให้ทุกคนอ่านหนังสือและเตรียมสอบได้อย่างมั่นใจ แล้วพบกันใหม่ในตอนหน้า สวัสดีครับ")
        else:
            add(
                "host_a",
                f"สรุปได้ว่าเรื่อง {title} ช่วยให้เราเห็นทั้งปัญหา แนวทางแก้ไข และผลลัพธ์สำคัญแบบครบถ้วนภายในเวลาสั้นๆ ค่ะ",
            )
            add(
                "host_b",
                "ขอบคุณที่รับฟังจนจบนะครับ สามารถย้อนกดฟังเฉพาะท่อนที่สนใจจากสคริปต์ด้านล่างได้เลย แล้วเจอกันใหม่ตอนหน้าครับ",
            )
    else:
        add(
            "host_a",
            f"ทั้งหมดนี้คือสาระสำคัญจากเรื่อง {title} หวังว่าจะช่วยให้ทบทวนและเข้าใจเนื้อหาได้เร็วขึ้นนะคะ ขอบคุณที่รับฟังค่ะ",
        )

    turns = [
        _build_turn(idx, speaker, text, config, pause_after_sec=pause, turn_kind=kind)
        for idx, (speaker, text, pause, kind) in enumerate(raw_dialogue)
    ]
    return GeneratedScript(
        title=title,
        turns=turns,
        provider_used="local_extractive",
        fallback_triggered=fallback_triggered,
        fallback_reason=fallback_reason,
    )


async def generate_podcast_script(
    cleaned_text: str,
    config: GenerationConfig,
    source_name: str,
    settings: Settings,
    *,
    document_names: list[str] | None = None,
) -> GeneratedScript:
    """Generate a podcast script via configured LLM with automatic graceful fallback."""

    def _fallback(provider_label: str, reason: str) -> GeneratedScript:
        LLM_FALLBACKS.labels(requested_provider=provider_label).inc()
        return generate_local_extractive_script(
            cleaned_text,
            config,
            source_name,
            document_names=document_names,
            fallback_triggered=True,
            fallback_reason=reason,
        )

    if config.llm_provider == LLMProvider.GEMINI:
        api_key = (config.llm_api_key or settings.gemini_api_key or "").strip()
        if not api_key:
            return _fallback("gemini", "No Gemini API key provided; used local extractive script")
        try:
            return await _generate_via_gemini(
                cleaned_text,
                config,
                source_name,
                api_key=api_key,
                model=(config.llm_model or settings.gemini_model).strip(),
                document_names=document_names,
            )
        except Exception as exc:
            # Type only: some httpx errors quote the header that carries the API key.
            logger.warning(
                "Gemini script generation failed, falling back to local: %s", type(exc).__name__
            )
            return _fallback(
                "gemini", f"Gemini unavailable ({type(exc).__name__}); used local extractive script"
            )

    if config.llm_provider == LLMProvider.OPENAI_COMPATIBLE:
        api_key = config.openai_api_key(settings.openai_api_key)
        if not api_key:
            return _fallback(
                "openai_compatible", "No OpenAI API key provided; used local extractive script"
            )
        try:
            return await _generate_via_openai_compatible(
                cleaned_text,
                config,
                source_name,
                api_key=api_key,
                base_url=(config.llm_base_url or settings.openai_base_url).strip(),
                model=(config.llm_model or settings.openai_model).strip(),
                document_names=document_names,
            )
        except Exception as exc:
            logger.warning(
                "OpenAI-compatible script generation failed, falling back to local: %s",
                type(exc).__name__,
            )
            return _fallback(
                "openai_compatible",
                f"OpenAI-compatible endpoint unavailable ({type(exc).__name__}); used local extractive script",
            )

    return generate_local_extractive_script(
        cleaned_text, config, source_name, document_names=document_names
    )
