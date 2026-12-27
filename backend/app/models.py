from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class JobStatus(StrEnum):
    QUEUED = "queued"
    EXTRACTING = "extracting"
    CLEANING = "cleaning"
    SCRIPTING = "scripting"
    SYNTHESIZING = "synthesizing"
    STITCHING = "stitching"
    COMPLETED = "completed"
    FAILED = "failed"


class PodcastMode(StrEnum):
    DUO = "duo"
    SOLO = "solo"


class PodcastStyle(StrEnum):
    CONVERSATIONAL = "conversational"
    ACADEMIC = "academic"
    EXAM_PREP = "exam_prep"


class PodcastLength(StrEnum):
    QUICK = "quick"
    STANDARD = "standard"
    DEEP = "deep"


class LLMProvider(StrEnum):
    LOCAL_EXTRACTIVE = "local_extractive"
    GEMINI = "gemini"
    OPENAI_COMPATIBLE = "openai_compatible"


TTSEngine = Literal["edge", "voicestudio", "mock"]
SourceType = Literal["pdf", "multi_pdf", "text", "resynth"]


class ProtectedSpan(BaseModel):
    kind: Literal["formula", "bracket", "number", "url_or_code", "tech_term"]
    text: str
    start: int
    end: int


class TextChunk(BaseModel):
    index: int
    raw_text: str
    normalized_text: str
    char_count: int
    protected_spans: list[str] = Field(default_factory=list)


class PreprocessResult(BaseModel):
    cleaned_text: str
    normalized_text: str
    chunks: list[TextChunk]
    stats: dict[str, Any]


class PronunciationRule(BaseModel):
    id: str
    term: str
    reading: str
    notes: str = ""
    created_at: datetime


class CreatePronunciationRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)  # before the length check

    term: str = Field(..., min_length=1, max_length=120)
    reading: str = Field(..., min_length=1, max_length=200)
    notes: str = Field(default="", max_length=200)


class ScriptTurn(BaseModel):
    index: int
    speaker_id: Literal["host_a", "host_b"]
    speaker_name: str
    voice: str
    raw_text: str
    tts_text: str
    chunks: list[str] = Field(default_factory=list)
    start_sec: float | None = None
    end_sec: float | None = None
    duration_sec: float | None = None
    pause_after_sec: float | None = Field(default=None, ge=0.0, le=10.0)
    turn_kind: Literal["dialogue", "recall_question", "recall_answer"] = "dialogue"


class GenerationConfig(BaseModel):
    title: str | None = Field(default=None, max_length=160)
    mode: PodcastMode = PodcastMode.DUO
    style: PodcastStyle = PodcastStyle.CONVERSATIONAL
    length: PodcastLength = PodcastLength.STANDARD
    host_a_name: str = Field(default="พี่มิน", max_length=40)
    host_b_name: str = Field(default="น้องต้น", max_length=40)
    host_a_voice: str = Field(default="en-US-AvaMultilingualNeural", max_length=80)
    host_b_voice: str = Field(default="th-TH-NiwatNeural", max_length=80)
    tts_engine: TTSEngine | None = None
    speaking_rate: float = Field(default=1.0, ge=0.75, le=1.35)
    max_chunk_chars: int = Field(default=180, ge=80, le=320)
    add_intro_outro: bool = True
    strip_citations: bool = True
    active_recall: bool = False
    enable_ocr_fallback: bool = True
    custom_pronunciations: dict[str, str] = Field(default_factory=dict)
    llm_provider: LLMProvider = LLMProvider.LOCAL_EXTRACTIVE
    llm_api_key: str | None = Field(default=None, exclude=True)
    llm_model: str | None = None
    llm_base_url: str | None = None

    def openai_api_key(self, server_key: str) -> str:
        """The caller's own key, or the server's key unless the caller chose where it would be sent."""
        return (self.llm_api_key or ("" if self.llm_base_url else server_key)).strip()


class CreateTextJobRequest(BaseModel):
    text: str = Field(..., min_length=20, max_length=120_000)
    source_name: str = Field(default="Pasted Study Notes", max_length=180)
    config: GenerationConfig = Field(default_factory=GenerationConfig)


class ResynthesizeRequest(BaseModel):
    """Anything left out keeps the value the original episode was made with."""

    title: str | None = Field(default=None, max_length=160)
    turns: list[ScriptTurn] = Field(..., min_length=1, max_length=80)
    speaking_rate: float | None = Field(default=None, ge=0.75, le=1.35)
    add_intro_outro: bool | None = None
    tts_engine: TTSEngine | None = None
    custom_pronunciations: dict[str, str] = Field(default_factory=dict)


class PreprocessPreviewRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=50_000)
    max_chunk_chars: int = Field(default=180, ge=60, le=350)
    strip_citations: bool = True
    custom_pronunciations: dict[str, str] = Field(default_factory=dict)


class StageTiming(BaseModel):
    stage: str
    duration_ms: float


class PipelineMetrics(BaseModel):
    total_duration_sec: float = 0.0
    audio_duration_sec: float = 0.0
    real_time_factor: float = 0.0
    total_chunks: int = 0
    total_turns: int = 0
    llm_used: str = "local_extractive"
    llm_fallback_triggered: bool = False
    tts_engine_used: str = "edge"
    tts_fallback_triggered: bool = False
    ocr_pages_count: int = 0
    unread_pages_count: int = 0  # scanned pages missing from the episode
    source_documents_count: int = 1
    source_pages: int = 0
    source_chars: int = 0
    stages: list[StageTiming] = Field(default_factory=list)


class JobDetail(BaseModel):
    id: str
    title: str
    source_name: str
    source_type: SourceType
    status: JobStatus
    progress: int = Field(default=0, ge=0, le=100)
    stage_message: str = ""
    error: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)
    source_excerpt: str = ""
    preprocess_summary: dict[str, Any] = Field(default_factory=dict)
    preprocess_chunks: list[TextChunk] = Field(default_factory=list)
    script_turns: list[ScriptTurn] = Field(default_factory=list)
    audio_url: str | None = None
    audio_duration_sec: float | None = None
    audio_size_bytes: int | None = None
    metrics: PipelineMetrics | None = None
    created_at: datetime
    updated_at: datetime


class JobSummary(BaseModel):
    id: str
    title: str
    source_name: str
    source_type: SourceType
    status: JobStatus
    progress: int
    stage_message: str
    mode: str
    audio_url: str | None = None
    audio_duration_sec: float | None = None
    created_at: datetime
    updated_at: datetime


class VoiceOption(BaseModel):
    id: str
    label: str
    gender: Literal["female", "male", "neutral"]
    locale: str
    description: str
    engine: TTSEngine = "edge"


class TTSEngineStatus(BaseModel):
    id: TTSEngine
    label: str
    available: bool
    model: str
    description: str
    endpoint: str | None = None
    voices: list[VoiceOption] = Field(default_factory=list)


class SampleDocument(BaseModel):
    id: str
    title: str
    category: str
    description: str
    text: str


class RssFeedInfo(BaseModel):
    feed_url: str
    private_token_enabled: bool
    episode_count: int
