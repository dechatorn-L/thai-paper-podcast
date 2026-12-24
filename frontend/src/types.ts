export type JobStatus =
  | "queued"
  | "extracting"
  | "cleaning"
  | "scripting"
  | "synthesizing"
  | "stitching"
  | "completed"
  | "failed";

export type PodcastMode = "duo" | "solo";
export type PodcastStyle = "conversational" | "academic" | "exam_prep";
export type PodcastLength = "quick" | "standard" | "deep";
export type LLMProvider = "local_extractive" | "gemini" | "openai_compatible";

export interface TextChunk {
  index: number;
  raw_text: string;
  normalized_text: string;
  char_count: number;
  protected_spans: string[];
}

export interface PreprocessResult {
  cleaned_text: string;
  normalized_text: string;
  chunks: TextChunk[];
  stats: {
    raw_chars: number;
    cleaned_chars: number;
    normalized_chars: number;
    paragraph_count: number;
    chunk_count: number;
    protected_spans_count: number;
    avg_chunk_chars: number;
    max_chunk_chars: number;
  };
}

export interface ScriptTurn {
  index: number;
  speaker_id: "host_a" | "host_b";
  speaker_name: string;
  voice: string;
  raw_text: string;
  tts_text: string;
  chunks: string[];
  start_sec: number | null;
  end_sec: number | null;
  duration_sec: number | null;
}

export interface StageTiming {
  stage: string;
  duration_ms: number;
}

export interface PipelineMetrics {
  total_duration_sec: number;
  audio_duration_sec: number;
  real_time_factor: number;
  total_chunks: number;
  total_turns: number;
  llm_used: string;
  llm_fallback_triggered: boolean;
  tts_engine_used: string;
  source_pages: number;
  source_chars: number;
  stages: StageTiming[];
}

export interface GenerationConfig {
  title?: string;
  mode: PodcastMode;
  style: PodcastStyle;
  length: PodcastLength;
  host_a_name: string;
  host_b_name: string;
  host_a_voice: string;
  host_b_voice: string;
  speaking_rate: number;
  max_chunk_chars: number;
  add_intro_outro: boolean;
  strip_citations: boolean;
  llm_provider: LLMProvider;
  llm_api_key?: string;
  llm_model?: string;
  llm_base_url?: string;
}

export interface JobDetail {
  id: string;
  title: string;
  source_name: string;
  source_type: "pdf" | "text" | "resynth";
  status: JobStatus;
  progress: number;
  stage_message: string;
  error: string | null;
  config: Record<string, unknown>;
  source_excerpt: string;
  preprocess_summary: Record<string, number>;
  preprocess_chunks: TextChunk[];
  script_turns: ScriptTurn[];
  audio_url: string | null;
  audio_duration_sec: number | null;
  audio_size_bytes: number | null;
  metrics: PipelineMetrics | null;
  created_at: string;
  updated_at: string;
}

export interface JobSummary {
  id: string;
  title: string;
  source_name: string;
  source_type: "pdf" | "text" | "resynth";
  status: JobStatus;
  progress: number;
  stage_message: string;
  mode: string;
  audio_url: string | null;
  audio_duration_sec: number | null;
  created_at: string;
  updated_at: string;
}

export interface VoiceOption {
  id: string;
  label: string;
  gender: "female" | "male";
  locale: string;
  description: string;
}

export interface SampleDocument {
  id: string;
  title: string;
  category: string;
  description: string;
  text: string;
}

export interface HealthInfo {
  status: string;
  version: string;
  ffmpeg: boolean;
  queue_backend: string;
  tts_engine: string;
}

export interface JobProgressEvent {
  job_id: string;
  status: JobStatus;
  progress: number;
  stage_message: string;
  error: string | null;
}
