"""Podcast script generator supporting Gemini, OpenAI-compatible APIs, and Smart Local Extractive fallback."""

from __future__ import annotations

import json
import logging
import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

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

_LENGTH_TARGET_TURNS: dict[PodcastLength, tuple[int, int]] = {
    PodcastLength.QUICK: (4, 5),
    PodcastLength.STANDARD: (7, 9),
    PodcastLength.DEEP: (11, 14),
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
) -> ScriptTurn:
    is_a = speaker_id == "host_a"
    speaker_name = config.host_a_name if is_a else config.host_b_name
    voice = config.host_a_voice if is_a else config.host_b_voice
    cleaned_raw = re.sub(r"\s+", " ", raw_text).strip()
    processed = chunk_text_smart(
        cleaned_raw,
        max_chunk_chars=config.max_chunk_chars,
        strip_citations=config.strip_citations,
    )
    chunk_texts = [c.normalized_text for c in processed.chunks if c.normalized_text]
    tts_text = " ".join(chunk_texts) if chunk_texts else normalize_for_thai_tts(cleaned_raw)
    return ScriptTurn(
        index=index,
        speaker_id="host_a" if is_a else "host_b",
        speaker_name=speaker_name,
        voice=voice,
        raw_text=cleaned_raw,
        tts_text=tts_text,
        chunks=chunk_texts or [tts_text],
    )


def _extract_json_payload(raw_text: str) -> dict[str, Any]:
    """Safely parse JSON even if wrapped in markdown code fences."""
    text = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if fence:
        text = fence.group(1)
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("LLM JSON response is not an object")
    return data


def _build_llm_prompt(source_text: str, config: GenerationConfig, source_name: str) -> str:
    min_turns, max_turns = _LENGTH_TARGET_TURNS[config.length]
    style_desc = _STYLE_GUIDANCE[config.style]

    if config.mode == PodcastMode.DUO:
        role_desc = (
            f"รูปแบบ: พอดแคสต์คุย 2 คน ระหว่าง host_a ชื่อ '{config.host_a_name}' (ผู้ดำเนินรายการหลัก) "
            f"และ host_b ชื่อ '{config.host_b_name}' (ผู้ร่วมรายการที่ช่วยถามจุดสำคัญ ยกตัวอย่าง และสรุปประเด็น) "
            f"สลับกันพูดอย่างเป็นธรรมชาติ {min_turns} ถึง {max_turns} ช่วง (turns)"
        )
    else:
        role_desc = (
            f"รูปแบบ: พอดแคสต์บรรยายคนเดียวโดย host_a ชื่อ '{config.host_a_name}' "
            f"แบ่งเป็น {min_turns} ถึง {max_turns} ช่วงสั้นๆ (ทุก turn ใช้ speaker='host_a') "
            f"เริ่มจากเกริ่นนำ ประเด็นหลักทีละข้อ และปิดท้ายสรุป"
        )

    excerpt = source_text[:24_000]
    return (
        "คุณคือนักเขียนสคริปต์พอดแคสต์ภาษาไทยสำหรับนักศึกษาและนักวิจัย "
        "จงแปลงเนื้อหาเอกสารด้านล่างให้เป็นสคริปต์เสียงพอดแคสต์ภาษาไทยที่ฟังลื่นไหล\n\n"
        f"{role_desc}\n"
        f"สไตล์: {style_desc}\n"
        "ข้อกำหนดสำคัญ:\n"
        "1. ห้ามใช้สัญลักษณ์มาร์กดาวน์ เช่น **, #, -, หรือบูลเล็ตในบทพูด\n"
        "2. แต่ละ turn ควรมีความยาวประมาณ 2-4 ประโยค (140-360 ตัวอักษร) เพื่อจังหวะการฟังที่พอดี\n"
        "3. รักษาตัวเลข สถิติ และศัพท์เทคนิคสำคัญจากต้นฉบับให้ถูกต้อง อย่าแต่งข้อเท็จจริงเพิ่ม\n"
        "4. ตอบกลับเป็น JSON เท่านั้น ตามโครงสร้างนี้:\n"
        '{"title": "ชื่อตอนภาษาไทยกระชับ", "turns": [{"speaker": "host_a", "text": "..."}]}\n\n'
        f"ชื่อเอกสารอ้างอิง: {source_name}\n"
        f"เนื้อหาต้นฉบับ:\n{excerpt}"
    )


async def _generate_via_gemini(
    source_text: str,
    config: GenerationConfig,
    source_name: str,
    api_key: str,
    model: str,
) -> GeneratedScript:
    prompt = _build_llm_prompt(source_text, config, source_name)
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.65,
            "responseMimeType": "application/json",
        },
    }
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(url, params={"key": api_key}, json=payload)
        resp.raise_for_status()
        body = resp.json()

    candidates = body.get("candidates") or []
    if not candidates:
        raise ValueError("Gemini returned empty candidates")
    raw_content = candidates[0]["content"]["parts"][0]["text"]
    parsed = _extract_json_payload(raw_content)
    return _parse_llm_turns(parsed, config, source_name, provider_used=f"gemini:{model}")


async def _generate_via_openai_compatible(
    source_text: str,
    config: GenerationConfig,
    source_name: str,
    api_key: str,
    base_url: str,
    model: str,
) -> GeneratedScript:
    prompt = _build_llm_prompt(source_text, config, source_name)
    endpoint = base_url.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {
        "model": model,
        "temperature": 0.65,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "You output strict JSON podcast scripts in natural Thai."},
            {"role": "user", "content": prompt},
        ],
    }
    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(endpoint, headers=headers, json=payload)
        resp.raise_for_status()
        body = resp.json()

    raw_content = body["choices"][0]["message"]["content"]
    parsed = _extract_json_payload(raw_content)
    return _parse_llm_turns(
        parsed, config, source_name, provider_used=f"openai_compatible:{model}"
    )


def _parse_llm_turns(
    parsed: dict[str, Any],
    config: GenerationConfig,
    source_name: str,
    provider_used: str,
) -> GeneratedScript:
    raw_turns = parsed.get("turns")
    if not isinstance(raw_turns, list) or not raw_turns:
        raise ValueError("LLM response missing non-empty 'turns' array")

    turns: list[ScriptTurn] = []
    for item in raw_turns:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        raw_speaker = str(item.get("speaker") or "host_a").strip().lower()
        if config.mode == PodcastMode.SOLO:
            speaker_id = "host_a"
        else:
            speaker_id = "host_b" if raw_speaker in {"host_b", "b", "cohost"} else "host_a"
        turns.append(_build_turn(len(turns), speaker_id, text, config))

    if not turns:
        raise ValueError("LLM produced zero valid turns")

    title = (config.title or str(parsed.get("title") or "") or source_name).strip()[:150]
    return GeneratedScript(title=title, turns=turns, provider_used=provider_used)


def _tokenize_for_scoring(text: str) -> list[str]:
    """Lightweight Thai/English token extractor for TF-IDF-style extractive sentence scoring."""
    english = re.findall(r"[A-Za-z][A-Za-z0-9_-]{1,}", text.lower())
    # Thai bigrams/chunks over contiguous Thai runs
    thai_runs = re.findall(r"[\u0e00-\u0e7f]{3,}", text)
    thai_grams: list[str] = []
    for run in thai_runs:
        if len(run) <= 6:
            thai_grams.append(run)
        else:
            for i in range(0, len(run) - 3, 2):
                thai_grams.append(run[i : i + 4])
    return english + thai_grams


def _split_into_candidate_segments(cleaned_text: str) -> list[str]:
    """Split cleaned text into meaningful paragraph/sentence segments for extractive summarization."""
    paragraphs = [p.strip() for p in cleaned_text.split("\n\n") if len(p.strip()) >= 20]
    segments: list[str] = []
    for para in paragraphs:
        if len(para) <= 360:
            segments.append(para)
        else:
            # Split long paragraph gently by sentence-ending punctuation or double spacing
            parts = re.split(r"(?<=[.?!])\s+|\s{2,}", para)
            buf = ""
            for part in parts:
                part = part.strip()
                if not part:
                    continue
                if len(buf) + len(part) + 1 <= 320:
                    buf = f"{buf} {part}".strip()
                else:
                    if buf:
                        segments.append(buf)
                    buf = part
            if buf:
                segments.append(buf)
    return segments or ([cleaned_text[:360]] if cleaned_text.strip() else [])


def _rank_key_segments(segments: list[str], target_count: int) -> list[str]:
    """Select the most informative segments while preserving original narrative order."""
    if len(segments) <= target_count:
        return segments

    doc_tokens = [_tokenize_for_scoring(seg) for seg in segments]
    df: Counter[str] = Counter()
    for tokens in doc_tokens:
        for tok in set(tokens):
            df[tok] += 1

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
        # Boost segments with quantitative metrics/results and intro/conclusion positions
        has_metrics = 0.25 if re.search(r"\d+(?:\.\d+)?(?:%|x|ms|GB|MB)|>=|<=|=", seg) else 0.0
        position_bonus = 0.2 if idx in (0, len(segments) - 1) else 0.0
        scored.append((idx, tfidf + has_metrics + position_bonus))

    top_indices = sorted(
        idx for idx, _ in sorted(scored, key=lambda x: x[1], reverse=True)[:target_count]
    )
    return [segments[i] for i in top_indices]


def generate_local_extractive_script(
    cleaned_text: str,
    config: GenerationConfig,
    source_name: str,
    *,
    fallback_triggered: bool = False,
    fallback_reason: str | None = None,
) -> GeneratedScript:
    """Zero-API-key Thai podcast script generator using extractive ranking + conversational framing."""
    segments = _split_into_candidate_segments(cleaned_text)
    if config.length == PodcastLength.QUICK:
        max_points = 2
    elif config.length == PodcastLength.DEEP:
        max_points = 5
    else:
        max_points = 3

    key_segments = _rank_key_segments(segments, target_count=max_points)

    # Infer crisp topic title
    inferred_title = config.title
    if not inferred_title:
        first_line = segments[0].split(":")[0] if segments else source_name
        if 8 <= len(first_line) <= 90:
            inferred_title = first_line
        else:
            inferred_title = source_name
    title = inferred_title.strip()[:140]

    raw_dialogue: list[tuple[str, str]] = []

    if config.mode == PodcastMode.DUO:
        # Opening banter
        if config.style == PodcastStyle.EXAM_PREP:
            raw_dialogue.append(
                (
                    "host_a",
                    f"สวัสดีครับ กลับมาเจอกันในพอดแคสต์ติวสรุปก่อนสอบ กับ{config.host_a_name} "
                    f"วันนี้เราจะมาเจาะประเด็นสำคัญจากเรื่อง {title} แบบเน้นจุดที่ต้องจำกันเลยครับ",
                )
            )
            raw_dialogue.append(
                (
                    "host_b",
                    f"สวัสดีครับ{config.host_a_name} และผู้ฟังทุกคน ผม{config.host_b_name}พร้อมช่วยสรุปให้ฟังง่ายๆ "
                    f"เนื้อหานี้มีทั้งหมด {len(key_segments)} ประเด็นหลักที่ออกสอบและเอาไปใช้ต่อได้บ่อย เริ่มที่จุดแรกกันเลยดีกว่าครับ",
                )
            )
        elif config.style == PodcastStyle.ACADEMIC:
            raw_dialogue.append(
                (
                    "host_a",
                    f"สวัสดีค่ะ ต้อนรับสู่สรุปบทความและเนื้อหาวิชาการ ดิฉัน{config.host_a_name} "
                    f"ร่วมกับ{config.host_b_name} วันนี้เรานำประเด็นสำคัญจากเอกสาร {title} มาสรุปให้ฟังอย่างกระชับค่ะ",
                )
            )
            raw_dialogue.append(
                (
                    "host_b",
                    f"ครับผม เราได้คัดกรอง {len(key_segments)} ประเด็นแกนหลักพร้อมตัวเลขและแนวคิดสำคัญจากต้นฉบับมาเรียบร้อยแล้ว "
                    f"มาเริ่มดูภาพรวมและจุดตั้งต้นของเรื่องนี้กันเลยครับ",
                )
            )
        else:
            raw_dialogue.append(
                (
                    "host_a",
                    f"สวัสดีค่ะทุกคน ยินดีต้อนรับสู่พอดแคสต์สรุปความรู้ฟังเพลินๆ กับ{config.host_a_name} "
                    f"วันนี้เราหยิบเรื่อง {title} มาย่อยให้เข้าใจง่าย ฟังระหว่างเดินทางหรือออกกำลังกายได้เลยค่ะ",
                )
            )
            raw_dialogue.append(
                (
                    "host_b",
                    f"หวัดดีครับทุกคน {config.host_b_name}เองครับ เอกสารชุดนี้มีรายละเอียดเยอะพอสมควร "
                    f"เดี๋ยวเราสองคนช่วยกันแกะทีละประเด็นสำคัญให้เห็นภาพชัดๆ กันครับ",
                )
            )

        lead_ins_a = [
            "ประเด็นแรกที่น่าสนใจมากเลยคือ ",
            "ต่อมาเป็นจุดที่สำคัญไม่แพ้กัน นั่นก็คือ ",
            "มาดูอีกหนึ่งไฮไลต์สำคัญในเอกสารนี้กันค่ะ ",
            "นอกจากนี้ยังมีรายละเอียดที่ควรรู้เพิ่มเติมคือ ",
            "และอีกประเด็นสุดท้ายที่อยากชวนโฟกัสคือ ",
        ]
        lead_ins_b = [
            "ตรงนี้น่าคิดมากครับ จุดที่เอกสารเน้นย้ำก็คือ ",
            "ใช่เลยครับ ถ้าเจาะลึกลงไปอีกนิด จะเห็นว่า ",
            "อีกมุมหนึ่งที่ช่วยให้เข้าใจภาพรวมชัดเจนขึ้นก็คือ ",
            "และที่สำคัญมากๆ สำหรับการนำไปใช้งานจริงคือ ",
            "สรุปใจความสำคัญของส่วนนี้ได้ชัดเลยว่า ",
        ]

        for idx, seg in enumerate(key_segments):
            if idx % 2 == 0:
                prefix = lead_ins_a[idx % len(lead_ins_a)]
                raw_dialogue.append(("host_a", f"{prefix}{seg}"))
                if idx + 1 < len(key_segments):
                    raw_dialogue.append(
                        (
                            "host_b",
                            "ฟังแล้วเห็นภาพชัดขึ้นเยอะเลยครับ แล้วในส่วนถัดไปของเอกสารมีแนวคิดหรือผลลัพธ์อะไรที่น่าสนใจต่อจากนี้บ้างครับ",
                        )
                    )
            else:
                prefix = lead_ins_b[idx % len(lead_ins_b)]
                raw_dialogue.append(("host_b", f"{prefix}{seg}"))
                if idx + 1 < len(key_segments):
                    raw_dialogue.append(
                        (
                            "host_a",
                            "เป็นจุดที่เชื่อมโยงกันได้ดีมากเลยค่ะ งั้นเราไปดูประเด็นสำคัญถัดไปกันต่อเลย",
                        )
                    )

        # Outro
        if config.style == PodcastStyle.EXAM_PREP:
            raw_dialogue.append(
                (
                    "host_a",
                    f"และนี่ก็คือสรุปจุดเน้นทั้งหมดของเรื่อง {title} ค่ะ ลองทบทวนศัพท์เทคนิคและตัวเลขสำคัญที่พูดถึงเมื่อสักครู่กันอีกรอบนะคะ",
                )
            )
            raw_dialogue.append(
                (
                    "host_b",
                    "ขอให้ทุกคนอ่านหนังสือและเตรียมสอบได้อย่างมั่นใจ แล้วพบกันใหม่ในตอนหน้า สวัสดีครับ",
                )
            )
        else:
            raw_dialogue.append(
                (
                    "host_a",
                    f"สรุปได้ว่าเรื่อง {title} ช่วยให้เราเห็นทั้งปัญหา แนวทางแก้ไข และผลลัพธ์สำคัญแบบครบถ้วนภายในเวลาสั้นๆ ค่ะ",
                )
            )
            raw_dialogue.append(
                (
                    "host_b",
                    "ขอบคุณที่รับฟังจนจบนะครับ สามารถย้อนกดฟังเฉพาะท่อนที่สนใจจากสคริปต์ด้านล่างได้เลย แล้วเจอกันใหม่ตอนหน้าครับ",
                )
            )
    else:
        # Solo Explainer mode
        raw_dialogue.append(
            (
                "host_a",
                f"สวัสดีค่ะ ดิฉัน{config.host_a_name} วันนี้จะมาสรุปเนื้อหาสำคัญจากเรื่อง {title} "
                f"แบบกระชับเข้าใจง่าย รวมทั้งหมด {len(key_segments)} ประเด็นหลักค่ะ",
            )
        )
        solo_prefixes = [
            "เริ่มจากประเด็นที่หนึ่ง ",
            "ประเด็นที่สองที่สำคัญมากคือ ",
            "ต่อมาในประเด็นที่สาม ",
            "ประเด็นที่สี่ที่น่าจับตามองคือ ",
            "และประเด็นสุดท้าย ",
        ]
        for idx, seg in enumerate(key_segments):
            prefix = solo_prefixes[idx % len(solo_prefixes)]
            raw_dialogue.append(("host_a", f"{prefix}{seg}"))

        raw_dialogue.append(
            (
                "host_a",
                f"ทั้งหมดนี้คือสาระสำคัญจากเรื่อง {title} หวังว่าจะช่วยให้ทบทวนและเข้าใจเนื้อหาได้เร็วขึ้นนะคะ ขอบคุณที่รับฟังค่ะ",
            )
        )

    turns = [
        _build_turn(idx, speaker_id, text, config)
        for idx, (speaker_id, text) in enumerate(raw_dialogue)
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
) -> GeneratedScript:
    """Generate a podcast script via configured LLM with automatic graceful fallback."""
    if config.llm_provider == LLMProvider.GEMINI:
        api_key = (config.llm_api_key or settings.gemini_api_key or "").strip()
        model = (config.llm_model or settings.gemini_model).strip()
        if api_key:
            try:
                return await _generate_via_gemini(
                    cleaned_text, config, source_name, api_key=api_key, model=model
                )
            except Exception as exc:
                logger.warning("Gemini script generation failed, falling back to local: %s", exc)
                LLM_FALLBACKS.labels(requested_provider="gemini").inc()
                return generate_local_extractive_script(
                    cleaned_text,
                    config,
                    source_name,
                    fallback_triggered=True,
                    fallback_reason=f"Gemini unavailable ({type(exc).__name__}); used local extractive script",
                )
        LLM_FALLBACKS.labels(requested_provider="gemini").inc()
        return generate_local_extractive_script(
            cleaned_text,
            config,
            source_name,
            fallback_triggered=True,
            fallback_reason="No Gemini API key provided; used local extractive script",
        )

    if config.llm_provider == LLMProvider.OPENAI_COMPATIBLE:
        api_key = (config.llm_api_key or settings.openai_api_key or "").strip()
        base_url = (config.llm_base_url or settings.openai_base_url).strip()
        model = (config.llm_model or settings.openai_model).strip()
        if api_key:
            try:
                return await _generate_via_openai_compatible(
                    cleaned_text,
                    config,
                    source_name,
                    api_key=api_key,
                    base_url=base_url,
                    model=model,
                )
            except Exception as exc:
                logger.warning(
                    "OpenAI-compatible script generation failed, falling back to local: %s", exc
                )
                LLM_FALLBACKS.labels(requested_provider="openai_compatible").inc()
                return generate_local_extractive_script(
                    cleaned_text,
                    config,
                    source_name,
                    fallback_triggered=True,
                    fallback_reason=(
                        f"OpenAI-compatible endpoint unavailable ({type(exc).__name__}); "
                        "used local extractive script"
                    ),
                )
        LLM_FALLBACKS.labels(requested_provider="openai_compatible").inc()
        return generate_local_extractive_script(
            cleaned_text,
            config,
            source_name,
            fallback_triggered=True,
            fallback_reason="No OpenAI API key provided; used local extractive script",
        )

    return generate_local_extractive_script(cleaned_text, config, source_name)
