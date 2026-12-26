from __future__ import annotations

from prometheus_client import Counter, Gauge, Histogram

JOBS_CREATED = Counter(
    "podcast_jobs_created_total",
    "Total podcast generation jobs submitted",
    ["source_type", "mode", "llm_provider"],
)

JOBS_COMPLETED = Counter(
    "podcast_jobs_completed_total",
    "Total podcast generation jobs finished",
    ["status"],
)

LLM_FALLBACKS = Counter(
    "podcast_llm_fallbacks_total",
    "Total times LLM scripting fell back to local extractive mode",
    ["requested_provider"],
)

TTS_FALLBACKS = Counter(
    "podcast_tts_fallbacks_total",
    "Total times local TTS fell back to Edge-TTS",
    ["requested_engine"],
)

TTS_CHUNKS_SYNTHESIZED = Counter(
    "podcast_tts_chunks_total",
    "Total TTS chunks synthesized",
    ["engine"],
)

OCR_PAGES_PROCESSED = Counter(
    "podcast_ocr_pages_total",
    "Total scanned PDF pages extracted via OCR fallback",
    ["provider"],
)

STAGE_LATENCY_SECONDS = Histogram(
    "podcast_stage_duration_seconds",
    "Latency per pipeline stage in seconds",
    ["stage"],
    buckets=(0.05, 0.2, 0.5, 1.0, 2.5, 5.0, 10.0, 25.0, 60.0, 120.0),
)

AUDIO_RTF = Histogram(
    "podcast_audio_rtf",
    "Real-Time Factor (processing_time / audio_duration)",
    buckets=(0.05, 0.1, 0.25, 0.5, 0.75, 1.0, 1.5, 2.5, 5.0),
)

ACTIVE_JOBS = Gauge(
    "podcast_active_jobs",
    "Number of currently running podcast generation jobs",
)
