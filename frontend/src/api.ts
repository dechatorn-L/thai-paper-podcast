import type {
  GenerationConfig,
  HealthInfo,
  JobDetail,
  JobProgressEvent,
  JobSummary,
  PreprocessResult,
  PronunciationRule,
  RssFeedInfo,
  SampleDocument,
  ScriptTurn,
  TTSEngine,
  TTSEngineStatus,
  VoiceOption,
} from "./types";

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, init);
  if (!resp.ok) {
    let message = `HTTP ${resp.status}`;
    try {
      const body = (await resp.json()) as { detail?: string };
      if (body.detail) message = body.detail;
    } catch {
      // ignore non-json error body
    }
    throw new Error(message);
  }
  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

export function fetchHealth(): Promise<HealthInfo> {
  return requestJson<HealthInfo>("/health");
}

export function fetchVoices(): Promise<VoiceOption[]> {
  return requestJson<VoiceOption[]>("/api/voices");
}

export function fetchTtsEngines(): Promise<TTSEngineStatus[]> {
  return requestJson<TTSEngineStatus[]>("/api/tts/engines");
}

export function fetchSamples(): Promise<SampleDocument[]> {
  return requestJson<SampleDocument[]>("/api/samples");
}

export function fetchJobs(limit = 25): Promise<JobSummary[]> {
  return requestJson<JobSummary[]>(`/api/jobs?limit=${limit}`);
}

export function fetchJob(jobId: string): Promise<JobDetail> {
  return requestJson<JobDetail>(`/api/jobs/${jobId}`);
}

export function deleteJob(jobId: string): Promise<void> {
  return requestJson<void>(`/api/jobs/${jobId}`, { method: "DELETE" });
}

export function fetchRssInfo(): Promise<RssFeedInfo> {
  return requestJson<RssFeedInfo>("/api/rss/info");
}

export function fetchPronunciations(): Promise<PronunciationRule[]> {
  return requestJson<PronunciationRule[]>("/api/pronunciations");
}

export function createPronunciation(
  term: string,
  reading: string,
  notes = "",
): Promise<PronunciationRule> {
  return requestJson<PronunciationRule>("/api/pronunciations", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ term, reading, notes }),
  });
}

export function deletePronunciation(ruleId: string): Promise<void> {
  return requestJson<void>(`/api/pronunciations/${ruleId}`, { method: "DELETE" });
}

export function previewPreprocess(
  text: string,
  maxChunkChars: number,
  stripCitations: boolean,
  customPronunciations: Record<string, string> = {},
): Promise<PreprocessResult> {
  return requestJson<PreprocessResult>("/api/preprocess/preview", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      text,
      max_chunk_chars: maxChunkChars,
      strip_citations: stripCitations,
      custom_pronunciations: customPronunciations,
    }),
  });
}

export function createTextJob(
  text: string,
  sourceName: string,
  config: GenerationConfig,
): Promise<JobDetail> {
  return requestJson<JobDetail>("/api/jobs/text", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      text,
      source_name: sourceName,
      config,
    }),
  });
}

export function createPdfJob(file: File, config: GenerationConfig): Promise<JobDetail> {
  const form = new FormData();
  form.append("file", file);
  form.append("config_json", JSON.stringify(config));
  return requestJson<JobDetail>("/api/jobs/pdf", {
    method: "POST",
    body: form,
  });
}

export function createMultiPdfJob(files: File[], config: GenerationConfig): Promise<JobDetail> {
  const form = new FormData();
  for (const file of files) {
    form.append("files", file);
  }
  form.append("config_json", JSON.stringify(config));
  return requestJson<JobDetail>("/api/jobs/multi-pdf", {
    method: "POST",
    body: form,
  });
}

export function resynthesizeJob(
  jobId: string,
  title: string,
  turns: ScriptTurn[],
  speakingRate: number,
  addIntroOutro: boolean,
  ttsEngine?: TTSEngine,
): Promise<JobDetail> {
  return requestJson<JobDetail>(`/api/jobs/${jobId}/resynthesize`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      title,
      turns,
      speaking_rate: speakingRate,
      add_intro_outro: addIntroOutro,
      tts_engine: ttsEngine,
    }),
  });
}

export function subscribeJobEvents(
  jobId: string,
  onEvent: (evt: JobProgressEvent) => void,
  onError?: () => void,
): () => void {
  const es = new EventSource(`/api/jobs/${jobId}/events`);
  es.onmessage = (event) => {
    try {
      const parsed = JSON.parse(event.data) as JobProgressEvent;
      onEvent(parsed);
      if (parsed.status === "completed" || parsed.status === "failed") {
        es.close();
      }
    } catch {
      // ignore malformed keepalive
    }
  };
  es.onerror = () => {
    es.close();
    onError?.();
  };
  return () => es.close();
}
