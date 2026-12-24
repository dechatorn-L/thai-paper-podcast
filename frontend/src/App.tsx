import { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  AudioLines,
  BookOpen,
  ChevronDown,
  ChevronUp,
  FileUp,
  Headphones,
  KeyRound,
  Library,
  Mic,
  Radio,
  SlidersHorizontal,
  Sparkles,
  SplitSquareHorizontal,
  Upload,
  Users,
} from "lucide-react";
import {
  createPdfJob,
  createTextJob,
  deleteJob,
  fetchHealth,
  fetchJob,
  fetchJobs,
  fetchSamples,
  fetchVoices,
  resynthesizeJob,
  subscribeJobEvents,
} from "./api";
import { LibraryPanel } from "./components/LibraryPanel";
import { MetricsPanel } from "./components/MetricsPanel";
import { PipelineStepper } from "./components/PipelineStepper";
import { PodcastPlayer } from "./components/PodcastPlayer";
import { PreprocessInspector } from "./components/PreprocessInspector";
import { TranscriptView } from "./components/TranscriptView";
import type {
  GenerationConfig,
  HealthInfo,
  JobDetail,
  JobSummary,
  LLMProvider,
  PodcastLength,
  PodcastMode,
  PodcastStyle,
  SampleDocument,
  ScriptTurn,
  VoiceOption,
} from "./types";

type MainTab = "studio" | "inspector" | "library";
type ResultTab = "transcript" | "chunks" | "metrics";

const DEFAULT_CONFIG: GenerationConfig = {
  mode: "duo",
  style: "conversational",
  length: "standard",
  host_a_name: "พี่มิน",
  host_b_name: "น้องต้น",
  host_a_voice: "th-TH-PremwadeeNeural",
  host_b_voice: "th-TH-NiwatNeural",
  speaking_rate: 1.0,
  max_chunk_chars: 180,
  add_intro_outro: true,
  strip_citations: true,
  llm_provider: "local_extractive",
};

export default function App() {
  const [mainTab, setMainTab] = useState<MainTab>("studio");
  const [resultTab, setResultTab] = useState<ResultTab>("transcript");

  // Catalog & server status
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [voices, setVoices] = useState<VoiceOption[]>([]);
  const [samples, setSamples] = useState<SampleDocument[]>([]);
  const [jobs, setJobs] = useState<JobSummary[]>([]);

  // Source input state
  const [inputMode, setInputMode] = useState<"text" | "pdf">("text");
  const [sourceText, setSourceText] = useState("");
  const [sourceName, setSourceName] = useState("My Study Notes");
  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [isDragging, setIsDragging] = useState(false);

  // Generation settings
  const [config, setConfig] = useState<GenerationConfig>(DEFAULT_CONFIG);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  // Active job & synchronized audio state
  const [activeJob, setActiveJob] = useState<JobDetail | null>(null);
  const [currentTime, setCurrentTime] = useState(0);
  const [seekRequest, setSeekRequest] = useState<{ sec: number; nonce: number } | null>(null);
  const [resynthesizing, setResynthesizing] = useState(false);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const unsubRef = useRef<(() => void) | null>(null);

  const refreshJobs = useCallback(async () => {
    try {
      const list = await fetchJobs(25);
      setJobs(list);
    } catch {
      // ignore transient error
    }
  }, []);

  useEffect(() => {
    void Promise.allSettled([fetchHealth(), fetchVoices(), fetchSamples(), fetchJobs(25)]).then(
      ([h, v, s, j]) => {
        if (h.status === "fulfilled") setHealth(h.value);
        if (v.status === "fulfilled") setVoices(v.value);
        if (s.status === "fulfilled") setSamples(s.value);
        if (j.status === "fulfilled") setJobs(j.value);
      },
    );
  }, []);

  const attachJobMonitor = useCallback(
    (jobId: string) => {
      unsubRef.current?.();
      let pollTimer: number | null = null;

      const syncFull = async () => {
        try {
          const detail = await fetchJob(jobId);
          setActiveJob(detail);
          if (detail.status === "completed" || detail.status === "failed") {
            if (pollTimer) window.clearInterval(pollTimer);
            void refreshJobs();
          }
        } catch {
          // ignore
        }
      };

      const startFallbackPolling = () => {
        if (pollTimer) return;
        pollTimer = window.setInterval(() => {
          void syncFull();
        }, 900);
      };

      let closeSse: (() => void) | null = null;
      if (typeof EventSource !== "undefined") {
        closeSse = subscribeJobEvents(
          jobId,
          (evt) => {
            setActiveJob((prev) =>
              prev && prev.id === evt.job_id
                ? {
                    ...prev,
                    status: evt.status,
                    progress: evt.progress,
                    stage_message: evt.stage_message,
                    error: evt.error,
                  }
                : prev,
            );
            if (evt.status === "completed" || evt.status === "failed") {
              void syncFull();
            }
          },
          () => {
            startFallbackPolling();
          },
        );
      } else {
        startFallbackPolling();
      }

      unsubRef.current = () => {
        closeSse?.();
        if (pollTimer) window.clearInterval(pollTimer);
      };
    },
    [refreshJobs],
  );

  useEffect(() => {
    return () => {
      unsubRef.current?.();
    };
  }, []);

  const handleLoadSample = (sample: SampleDocument) => {
    setInputMode("text");
    setSourceText(sample.text);
    setSourceName(sample.title);
    setConfig((prev) => ({ ...prev, title: sample.title }));
    setFormError(null);
  };

  const handleSubmit = async (overrideText?: string, overrideName?: string) => {
    setFormError(null);
    setSubmitting(true);
    setCurrentTime(0);
    setSeekRequest(null);

    try {
      let created: JobDetail;
      if (inputMode === "pdf" && !overrideText) {
        if (!pdfFile) {
          throw new Error("กรุณาเลือกไฟล์ PDF ที่ต้องการแปลงเป็นพอดแคสต์");
        }
        created = await createPdfJob(pdfFile, config);
      } else {
        const textToSend = (overrideText ?? sourceText).trim();
        if (textToSend.length < 20) {
          throw new Error("กรุณาวางข้อความอย่างน้อย 20 ตัวอักษร หรือกดโหลดตัวอย่างด้านบน");
        }
        created = await createTextJob(textToSend, overrideName ?? sourceName, config);
      }

      setActiveJob(created);
      setResultTab("transcript");
      setMainTab("studio");
      void refreshJobs();
      attachJobMonitor(created.id);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "ไม่สามารถสร้างงานพอดแคสต์ได้");
    } finally {
      setSubmitting(false);
    }
  };

  const handleQuickDemoRun = () => {
    const sample = samples[0];
    if (!sample) return;
    handleLoadSample(sample);
    void handleSubmit(sample.text, sample.title);
  };

  const handleSelectLibraryJob = async (jobId: string) => {
    try {
      const detail = await fetchJob(jobId);
      setActiveJob(detail);
      setCurrentTime(0);
      setSeekRequest(null);
      setResultTab("transcript");
      setMainTab("studio");
      if (detail.status !== "completed" && detail.status !== "failed") {
        attachJobMonitor(detail.id);
      }
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "โหลดข้อมูลตอนไม่สำเร็จ");
    }
  };

  const handleDeleteLibraryJob = async (jobId: string) => {
    try {
      await deleteJob(jobId);
      if (activeJob?.id === jobId) {
        setActiveJob(null);
      }
      void refreshJobs();
    } catch {
      // ignore
    }
  };

  const handleResynthesize = async (editedTurns: ScriptTurn[]) => {
    if (!activeJob) return;
    setResynthesizing(true);
    try {
      const created = await resynthesizeJob(
        activeJob.id,
        `${activeJob.title} (Edited)`,
        editedTurns,
        config.speaking_rate,
        config.add_intro_outro,
      );
      setActiveJob(created);
      setCurrentTime(0);
      void refreshJobs();
      attachJobMonitor(created.id);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "สังเคราะห์เสียงใหม่ไม่สำเร็จ");
    } finally {
      setResynthesizing(false);
    }
  };

  const handleSeekTo = useCallback((sec: number) => {
    setSeekRequest({ sec, nonce: Date.now() + Math.random() });
  }, []);

  const isRunning =
    activeJob !== null &&
    activeJob.status !== "completed" &&
    activeJob.status !== "failed";

  return (
    <div className="min-h-screen pb-14 text-zinc-100">
      {/* Studio Top Navigation Bar */}
      <header className="sticky top-0 z-30 border-b border-zinc-800/80 bg-[#0C0D10]/90 backdrop-blur-md">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-amber-400 to-orange-500 text-zinc-950 shadow-lg shadow-amber-500/20">
              <Radio className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-base font-bold tracking-tight text-zinc-50">
                  PodThai Studio
                </h1>
                <span className="rounded-md border border-amber-500/30 bg-amber-500/10 px-1.5 py-0.5 font-mono text-[10px] font-medium text-amber-300">
                  v{health?.version ?? "0.1.0"}
                </span>
              </div>
              <p className="text-[11px] text-zinc-400">
                Thai Study &amp; Paper-to-Podcast Generator
              </p>
            </div>
          </div>

          {/* Primary Navigation */}
          <nav className="flex items-center gap-1 rounded-xl border border-zinc-800 bg-[#14161D] p-1">
            <NavTabButton
              active={mainTab === "studio"}
              onClick={() => setMainTab("studio")}
              icon={<Headphones className="h-3.5 w-3.5" />}
              label="Podcast Studio"
            />
            <NavTabButton
              active={mainTab === "inspector"}
              onClick={() => setMainTab("inspector")}
              icon={<SplitSquareHorizontal className="h-3.5 w-3.5" />}
              label="Thai NLP Inspector"
            />
            <NavTabButton
              active={mainTab === "library"}
              onClick={() => setMainTab("library")}
              icon={<Library className="h-3.5 w-3.5" />}
              label="คลังพอดแคสต์"
              badge={jobs.length > 0 ? jobs.length : undefined}
            />
          </nav>

          {/* Backend Health Indicator */}
          <div className="hidden items-center gap-2 rounded-full border border-zinc-800 bg-[#14161D] px-3 py-1.5 font-mono text-[11px] lg:flex">
            <span
              className={`h-2 w-2 rounded-full ${
                health?.status === "ok" && health.ffmpeg
                  ? "bg-emerald-400 shadow-[0_0_8px_rgba(52,211,153,0.7)]"
                  : "bg-amber-400"
              }`}
            />
            <span className="text-zinc-300">
              {health
                ? `FFmpeg ${health.ffmpeg ? "OK" : "Missing"} · ${health.queue_backend.toUpperCase()} · ${health.tts_engine.toUpperCase()}`
                : "กำลังเชื่อมต่อ API..."}
            </span>
          </div>
        </div>
      </header>

      <main className="mx-auto max-w-7xl px-4 pt-6 sm:px-6">
        {mainTab === "inspector" && (
          <PreprocessInspector initialText={sourceText || undefined} />
        )}

        {mainTab === "library" && (
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-lg font-semibold text-zinc-100">คลังพอดแคสต์ที่สร้างไว้</h2>
                <p className="text-xs text-zinc-400">
                  จัดเก็บประวัติและไฟล์เสียง .mp3 พร้อมสคริปต์ซิงก์เวลา สามารถเปิดฟังซ้ำหรือดาวน์โหลดได้ตลอด
                </p>
              </div>
              <button
                type="button"
                onClick={() => setMainTab("studio")}
                className="rounded-xl bg-amber-500 px-3.5 py-2 text-xs font-semibold text-zinc-950 hover:bg-amber-400"
              >
                + สร้างตอนใหม่
              </button>
            </div>
            <LibraryPanel
              jobs={jobs}
              activeJobId={activeJob?.id ?? null}
              onSelectJob={(id) => void handleSelectLibraryJob(id)}
              onDeleteJob={(id) => void handleDeleteLibraryJob(id)}
            />
          </div>
        )}

        {mainTab === "studio" && (
          <div className="grid gap-6 lg:grid-cols-12">
            {/* LEFT COLUMN: Source & Generation Controls (5 cols) */}
            <section className="space-y-4 lg:col-span-5">
              {/* Source Input Card */}
              <div className="rounded-2xl border border-zinc-800 bg-[#14161D] p-5">
                <div className="flex items-center justify-between gap-2">
                  <h2 className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
                    <BookOpen className="h-4 w-4 text-amber-400" />
                    1. เอกสารต้นฉบับ (PDF หรือ ข้อความ)
                  </h2>

                  <div className="flex rounded-lg border border-zinc-800 bg-[#0D0F14] p-0.5 text-xs">
                    <button
                      type="button"
                      onClick={() => setInputMode("text")}
                      className={`rounded-md px-2.5 py-1 transition ${
                        inputMode === "text"
                          ? "bg-amber-500 font-semibold text-zinc-950"
                          : "text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      วางข้อความ
                    </button>
                    <button
                      type="button"
                      onClick={() => setInputMode("pdf")}
                      className={`rounded-md px-2.5 py-1 transition ${
                        inputMode === "pdf"
                          ? "bg-amber-500 font-semibold text-zinc-950"
                          : "text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      อัปโหลด PDF
                    </button>
                  </div>
                </div>

                {inputMode === "pdf" ? (
                  <div className="mt-4">
                    <div
                      onDragOver={(e) => {
                        e.preventDefault();
                        setIsDragging(true);
                      }}
                      onDragLeave={() => setIsDragging(false)}
                      onDrop={(e) => {
                        e.preventDefault();
                        setIsDragging(false);
                        const dropped = e.dataTransfer.files?.[0];
                        if (dropped) setPdfFile(dropped);
                      }}
                      onClick={() => fileInputRef.current?.click()}
                      className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed p-7 text-center transition ${
                        isDragging
                          ? "border-amber-400 bg-amber-500/10"
                          : pdfFile
                            ? "border-emerald-500/50 bg-emerald-500/5"
                            : "border-zinc-700 bg-[#0D0F14] hover:border-zinc-600"
                      }`}
                    >
                      <input
                        ref={fileInputRef}
                        type="file"
                        accept=".pdf,application/pdf"
                        className="hidden"
                        onChange={(e) => setPdfFile(e.target.files?.[0] ?? null)}
                      />
                      {pdfFile ? (
                        <>
                          <FileUp className="h-8 w-8 text-emerald-400" />
                          <p className="mt-2 text-sm font-medium text-emerald-200">
                            {pdfFile.name}
                          </p>
                          <p className="mt-0.5 font-mono text-xs text-zinc-400">
                            {(pdfFile.size / (1024 * 1024)).toFixed(2)} MB · คลิกเพื่อเปลี่ยนไฟล์
                          </p>
                        </>
                      ) : (
                        <>
                          <Upload className="h-8 w-8 text-zinc-500" />
                          <p className="mt-2 text-sm font-medium text-zinc-200">
                            ลากไฟล์ PDF สไลด์เรียนหรือเปเปอร์มาวางที่นี่
                          </p>
                          <p className="mt-0.5 text-xs text-zinc-500">
                            รองรับ PDF ภาษาไทย/อังกฤษ สูงสุด 20 MB (ตัด Header/เลขหน้าซ้ำอัตโนมัติ)
                          </p>
                        </>
                      )}
                    </div>
                  </div>
                ) : (
                  <div className="mt-3 space-y-2.5">
                    {samples.length > 0 && (
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="text-[11px] text-zinc-400">โหลดตัวอย่าง:</span>
                        {samples.map((sample) => (
                          <button
                            key={sample.id}
                            type="button"
                            onClick={() => handleLoadSample(sample)}
                            className="rounded-lg border border-zinc-700/80 bg-zinc-800/60 px-2 py-1 text-[11px] text-amber-200 transition hover:border-amber-400/50 hover:bg-amber-500/10"
                          >
                            {sample.category}
                          </button>
                        ))}
                      </div>
                    )}

                    <textarea
                      value={sourceText}
                      onChange={(e) => setSourceText(e.target.value)}
                      rows={6}
                      placeholder="วางบทคัดย่อเปเปอร์ สไลด์เรียน หรือโน้ตภาษาไทยปนอังกฤษที่มีตัวเลข สูตร และวงเล็บได้เลย..."
                      className="w-full rounded-xl border border-zinc-700/80 bg-[#0D0F14] p-3 text-sm leading-relaxed text-zinc-100 placeholder:text-zinc-500 focus:border-amber-400 focus:outline-none"
                    />
                    <div className="flex items-center justify-between text-[11px] text-zinc-500">
                      <input
                        type="text"
                        value={sourceName}
                        onChange={(e) => setSourceName(e.target.value)}
                        placeholder="ชื่อเรื่อง / แหล่งที่มา"
                        className="w-2/3 rounded-lg border border-zinc-800 bg-[#0D0F14] px-2.5 py-1 text-xs text-zinc-300 focus:border-amber-400/70 focus:outline-none"
                      />
                      <span className="font-mono">{sourceText.length.toLocaleString()} chars</span>
                    </div>
                  </div>
                )}
              </div>

              {/* Podcast Format & Style Controls */}
              <div className="rounded-2xl border border-zinc-800 bg-[#14161D] p-5 space-y-4">
                <h2 className="flex items-center gap-2 text-sm font-semibold text-zinc-100">
                  <SlidersHorizontal className="h-4 w-4 text-amber-400" />
                  2. รูปแบบพอดแคสต์และเสียงภาษาไทย
                </h2>

                {/* Mode: Duo vs Solo */}
                <div className="grid grid-cols-2 gap-2">
                  {(
                    [
                      {
                        id: "duo" as PodcastMode,
                        title: "คุย 2 คน (2-Host)",
                        desc: "พี่มิน & น้องต้น สลับถาม-ตอบ",
                        icon: <Users className="h-4 w-4" />,
                      },
                      {
                        id: "solo" as PodcastMode,
                        title: "เล่าคนเดียว (Solo)",
                        desc: "บรรยายสรุปกระชับทีละประเด็น",
                        icon: <Mic className="h-4 w-4" />,
                      },
                    ] as const
                  ).map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => setConfig((c) => ({ ...c, mode: item.id }))}
                      className={`rounded-xl border p-3 text-left transition ${
                        config.mode === item.id
                          ? "border-amber-400/70 bg-amber-500/10 text-amber-100"
                          : "border-zinc-800 bg-[#0D0F14] text-zinc-300 hover:border-zinc-700"
                      }`}
                    >
                      <div className="flex items-center gap-2 text-xs font-semibold">
                        <span className={config.mode === item.id ? "text-amber-400" : "text-zinc-500"}>
                          {item.icon}
                        </span>
                        {item.title}
                      </div>
                      <p className="mt-1 text-[11px] text-zinc-400">{item.desc}</p>
                    </button>
                  ))}
                </div>

                {/* Style & Length */}
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="mb-1.5 block text-[11px] font-medium text-zinc-400">
                      สไตล์การเล่า
                    </label>
                    <select
                      value={config.style}
                      onChange={(e) =>
                        setConfig((c) => ({ ...c, style: e.target.value as PodcastStyle }))
                      }
                      className="w-full rounded-xl border border-zinc-700/80 bg-[#0D0F14] px-3 py-2 text-xs text-zinc-100 focus:border-amber-400 focus:outline-none"
                    >
                      <option value="conversational">สนทนาฟังเพลิน (Conversational)</option>
                      <option value="academic">วิชาการกระชับ (Academic)</option>
                      <option value="exam_prep">ติวสรุปจุดออกสอบ (Exam Prep)</option>
                    </select>
                  </div>

                  <div>
                    <label className="mb-1.5 block text-[11px] font-medium text-zinc-400">
                      ความยาวตอน
                    </label>
                    <select
                      value={config.length}
                      onChange={(e) =>
                        setConfig((c) => ({ ...c, length: e.target.value as PodcastLength }))
                      }
                      className="w-full rounded-xl border border-zinc-700/80 bg-[#0D0F14] px-3 py-2 text-xs text-zinc-100 focus:border-amber-400 focus:outline-none"
                    >
                      <option value="quick">สั้นกระชับ (~1 นาที)</option>
                      <option value="standard">มาตรฐาน (~2-3 นาที)</option>
                      <option value="deep">เจาะลึก (~4-5 นาที)</option>
                    </select>
                  </div>
                </div>

                {/* LLM Script Engine Selector */}
                <div>
                  <label className="mb-1.5 flex items-center gap-1.5 text-[11px] font-medium text-zinc-400">
                    <Sparkles className="h-3.5 w-3.5 text-amber-400" />
                    ตัวสร้างสคริปต์ (Script Engine)
                  </label>
                  <select
                    value={config.llm_provider}
                    onChange={(e) =>
                      setConfig((c) => ({ ...c, llm_provider: e.target.value as LLMProvider }))
                    }
                    className="w-full rounded-xl border border-zinc-700/80 bg-[#0D0F14] px-3 py-2 text-xs text-zinc-100 focus:border-amber-400 focus:outline-none"
                  >
                    <option value="local_extractive">
                      Smart Local Extractive (ฟรี · ใช้ได้ทันทีไม่ต้องมี API Key)
                    </option>
                    <option value="gemini">Google Gemini API (BYOK · สคริปต์คุยเป็นธรรมชาติสูงสุด)</option>
                    <option value="openai_compatible">
                      OpenAI / Ollama / Groq Compatible (BYOK)
                    </option>
                  </select>

                  {config.llm_provider !== "local_extractive" && (
                    <div className="mt-2.5 space-y-2 rounded-xl border border-amber-500/20 bg-amber-500/[0.04] p-3">
                      <div className="flex items-center gap-1.5 text-[11px] text-amber-200">
                        <KeyRound className="h-3.5 w-3.5" />
                        <span>BYOK API Key (ส่งใช้ชั่วคราวต่อคำขอ ไม่บันทึกลงฐานข้อมูล)</span>
                      </div>
                      <input
                        type="password"
                        value={config.llm_api_key ?? ""}
                        onChange={(e) =>
                          setConfig((c) => ({ ...c, llm_api_key: e.target.value }))
                        }
                        placeholder={
                          config.llm_provider === "gemini"
                            ? "AIza... (หรือเว้นว่างหากตั้งค่าใน .env แล้ว)"
                            : "sk-... หรือ API key ของ provider"
                        }
                        className="w-full rounded-lg border border-zinc-700 bg-[#0D0F14] px-2.5 py-1.5 font-mono text-xs text-zinc-100 focus:border-amber-400 focus:outline-none"
                      />
                      <div className="grid grid-cols-2 gap-2">
                        <input
                          type="text"
                          value={config.llm_model ?? ""}
                          onChange={(e) =>
                            setConfig((c) => ({ ...c, llm_model: e.target.value || undefined }))
                          }
                          placeholder={
                            config.llm_provider === "gemini" ? "gemini-2.5-flash" : "gpt-4o-mini"
                          }
                          className="rounded-lg border border-zinc-700 bg-[#0D0F14] px-2.5 py-1.5 font-mono text-xs text-zinc-200 focus:border-amber-400 focus:outline-none"
                        />
                        {config.llm_provider === "openai_compatible" && (
                          <input
                            type="text"
                            value={config.llm_base_url ?? ""}
                            onChange={(e) =>
                              setConfig((c) => ({
                                ...c,
                                llm_base_url: e.target.value || undefined,
                              }))
                            }
                            placeholder="https://api.openai.com/v1"
                            className="rounded-lg border border-zinc-700 bg-[#0D0F14] px-2.5 py-1.5 font-mono text-xs text-zinc-200 focus:border-amber-400 focus:outline-none"
                          />
                        )}
                      </div>
                    </div>
                  )}
                </div>

                {/* Collapsible Voice & Preprocessing Options */}
                <div className="border-t border-zinc-800/90 pt-3">
                  <button
                    type="button"
                    onClick={() => setShowAdvanced((v) => !v)}
                    className="flex w-full items-center justify-between text-xs text-zinc-400 hover:text-zinc-200"
                  >
                    <span>ตั้งค่าเสียงพิธีกร ความเร็วพูด และขนาด Chunk</span>
                    {showAdvanced ? (
                      <ChevronUp className="h-4 w-4" />
                    ) : (
                      <ChevronDown className="h-4 w-4" />
                    )}
                  </button>

                  {showAdvanced && (
                    <div className="mt-3 space-y-3">
                      <div className="grid grid-cols-2 gap-2">
                        <div>
                          <label className="mb-1 block text-[11px] text-zinc-400">เสียง Host A</label>
                          <select
                            value={config.host_a_voice}
                            onChange={(e) =>
                              setConfig((c) => ({ ...c, host_a_voice: e.target.value }))
                            }
                            className="w-full rounded-lg border border-zinc-700 bg-[#0D0F14] px-2.5 py-1.5 text-xs text-zinc-200"
                          >
                            {(voices.length > 0
                              ? voices
                              : [
                                  { id: "th-TH-PremwadeeNeural", label: "เปรมวดี (หญิง)" },
                                  { id: "th-TH-NiwatNeural", label: "นิวัฒน์ (ชาย)" },
                                ]
                            ).map((v) => (
                              <option key={v.id} value={v.id}>
                                {v.label}
                              </option>
                            ))}
                          </select>
                        </div>

                        {config.mode === "duo" && (
                          <div>
                            <label className="mb-1 block text-[11px] text-zinc-400">
                              เสียง Host B
                            </label>
                            <select
                              value={config.host_b_voice}
                              onChange={(e) =>
                                setConfig((c) => ({ ...c, host_b_voice: e.target.value }))
                              }
                              className="w-full rounded-lg border border-zinc-700 bg-[#0D0F14] px-2.5 py-1.5 text-xs text-zinc-200"
                            >
                              {(voices.length > 0
                                ? voices
                                : [
                                    { id: "th-TH-NiwatNeural", label: "นิวัฒน์ (ชาย)" },
                                    { id: "th-TH-PremwadeeNeural", label: "เปรมวดี (หญิง)" },
                                  ]
                              ).map((v) => (
                                <option key={v.id} value={v.id}>
                                  {v.label}
                                </option>
                              ))}
                            </select>
                          </div>
                        )}
                      </div>

                      <div>
                        <div className="flex justify-between text-[11px] text-zinc-400">
                          <span>ความเร็วเสียงพูด (TTS Rate)</span>
                          <span className="font-mono text-amber-300">
                            {config.speaking_rate.toFixed(2)}x
                          </span>
                        </div>
                        <input
                          type="range"
                          min={0.8}
                          max={1.25}
                          step={0.05}
                          value={config.speaking_rate}
                          onChange={(e) =>
                            setConfig((c) => ({ ...c, speaking_rate: Number(e.target.value) }))
                          }
                          className="mt-1 w-full accent-amber-400"
                        />
                      </div>

                      <div className="flex flex-wrap gap-4 text-xs text-zinc-300">
                        <label className="inline-flex cursor-pointer items-center gap-2">
                          <input
                            type="checkbox"
                            checked={config.add_intro_outro}
                            onChange={(e) =>
                              setConfig((c) => ({ ...c, add_intro_outro: e.target.checked }))
                            }
                            className="accent-amber-400"
                          />
                          เพิ่มเสียง Intro / Outro Studio Chime
                        </label>
                        <label className="inline-flex cursor-pointer items-center gap-2">
                          <input
                            type="checkbox"
                            checked={config.strip_citations}
                            onChange={(e) =>
                              setConfig((c) => ({ ...c, strip_citations: e.target.checked }))
                            }
                            className="accent-amber-400"
                          />
                          ตัดเลขอ้างอิง [1, 2]
                        </label>
                      </div>
                    </div>
                  )}
                </div>

                {formError && (
                  <div className="rounded-xl border border-rose-500/35 bg-rose-500/10 px-3 py-2 text-xs text-rose-200">
                    {formError}
                  </div>
                )}

                <button
                  type="button"
                  disabled={submitting || isRunning}
                  onClick={() => void handleSubmit()}
                  className="flex w-full items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-amber-500 to-orange-500 px-4 py-3 text-sm font-bold text-zinc-950 shadow-lg shadow-amber-500/20 transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  <AudioLines className="h-4 w-4" />
                  {submitting
                    ? "กำลังส่งงานเข้าคิว..."
                    : isRunning
                      ? "กำลังผลิตพอดแคสต์..."
                      : "สร้างพอดแคสต์ภาษาไทย (.MP3)"}
                </button>
              </div>
            </section>

            {/* RIGHT COLUMN: Live Pipeline, Studio Player, Synced Transcript (7 cols) */}
            <section className="space-y-4 lg:col-span-7">
              {!activeJob && (
                <div className="rounded-2xl border border-zinc-800/90 bg-gradient-to-br from-[#161922] via-[#13151C] to-[#101218] p-7">
                  <div className="inline-flex items-center gap-2 rounded-full border border-amber-400/30 bg-amber-500/10 px-3 py-1 text-xs font-medium text-amber-300">
                    <Sparkles className="h-3.5 w-3.5" />
                    End-to-End Thai Audio Pipeline
                  </div>
                  <h2 className="mt-4 text-2xl font-bold tracking-tight text-zinc-50">
                    เปลี่ยนเปเปอร์วิจัยและชีทเรียน PDF
                    <br />
                    เป็นพอดแคสต์ภาษาไทยฟังได้ทันที
                  </h2>
                  <p className="mt-2.5 max-w-xl text-sm leading-relaxed text-zinc-400">
                    แก้ปัญหา TTS อ่านข้อความไทยปนอังกฤษ ตัวเลข สูตร หรือวงเล็บเพี้ยนด้วย{" "}
                    <span className="text-zinc-200">Protected-Span Thai Chunker</span>{" "}
                    ผสานเสียง Neural ไทยสองพิธีกรและปรับความดังมาตรฐานพอดแคสต์ด้วย{" "}
                    <span className="text-zinc-200">FFmpeg (-16 LUFS)</span>
                  </p>

                  <div className="mt-6 grid gap-3 sm:grid-cols-3">
                    <FeaturePill
                      title="ไม่ตัดผ่าตัวเลข & วงเล็บ"
                      desc="ปกป้อง 98.5%, 5.3x, O(n log n), ฿1,500 และ (วงเล็บ) ให้อ่านลื่น"
                    />
                    <FeaturePill
                      title="Synced Transcript"
                      desc="ไฮไลต์ประโยคตามเวลาจริง คลิกข้ามไปฟังท่อนที่สนใจและแก้สคริปต์ได้"
                    />
                    <FeaturePill
                      title="Production DevOps"
                      desc="FastAPI + Redis/ARQ + SSE + Prometheus /metrics + Docker Compose"
                    />
                  </div>

                  {samples.length > 0 && (
                    <div className="mt-6 flex flex-wrap items-center gap-3">
                      <button
                        type="button"
                        onClick={handleQuickDemoRun}
                        className="inline-flex items-center gap-2 rounded-xl bg-amber-500 px-4 py-2.5 text-xs font-bold text-zinc-950 transition hover:bg-amber-400"
                      >
                        <AudioLines className="h-4 w-4" />
                        ลองสร้างพอดแคสต์จากตัวอย่างเปเปอร์ AI ทันที
                      </button>
                      <button
                        type="button"
                        onClick={() => setMainTab("inspector")}
                        className="inline-flex items-center gap-1.5 rounded-xl border border-zinc-700 bg-zinc-800/60 px-3.5 py-2.5 text-xs text-zinc-200 transition hover:border-zinc-600"
                      >
                        <SplitSquareHorizontal className="h-3.5 w-3.5 text-amber-400" />
                        ทดลองตัวแบ่งคำไทย
                      </button>
                    </div>
                  )}
                </div>
              )}

              {activeJob && activeJob.status !== "completed" && (
                <PipelineStepper job={activeJob} />
              )}

              {activeJob && activeJob.status === "completed" && (
                <>
                  <PodcastPlayer
                    job={activeJob}
                    currentTime={currentTime}
                    seekRequest={seekRequest}
                    onTimeUpdate={setCurrentTime}
                  />

                  {/* Sub-tabs for Transcript / Thai Chunks / Telemetry */}
                  <div className="rounded-2xl border border-zinc-800 bg-[#14161D] p-5">
                    <div className="mb-4 flex flex-wrap items-center gap-1.5 border-b border-zinc-800 pb-3">
                      <SubTabButton
                        active={resultTab === "transcript"}
                        onClick={() => setResultTab("transcript")}
                        icon={<Headphones className="h-3.5 w-3.5" />}
                        label={`สคริปต์ซิงก์เวลา (${activeJob.script_turns.length})`}
                      />
                      <SubTabButton
                        active={resultTab === "chunks"}
                        onClick={() => setResultTab("chunks")}
                        icon={<SplitSquareHorizontal className="h-3.5 w-3.5" />}
                        label={`Thai Chunks (${activeJob.preprocess_chunks.length})`}
                      />
                      <SubTabButton
                        active={resultTab === "metrics"}
                        onClick={() => setResultTab("metrics")}
                        icon={<Activity className="h-3.5 w-3.5" />}
                        label="Pipeline Telemetry"
                      />
                    </div>

                    {resultTab === "transcript" && (
                      <TranscriptView
                        turns={activeJob.script_turns}
                        currentTime={currentTime}
                        isResynthesizing={resynthesizing}
                        onSeekTo={handleSeekTo}
                        onResynthesize={(edited) => void handleResynthesize(edited)}
                      />
                    )}

                    {resultTab === "chunks" && (
                      <PreprocessInspector
                        jobChunks={activeJob.preprocess_chunks}
                        jobSummary={activeJob.preprocess_summary}
                      />
                    )}

                    {resultTab === "metrics" && <MetricsPanel metrics={activeJob.metrics} />}
                  </div>
                </>
              )}
            </section>
          </div>
        )}
      </main>
    </div>
  );
}

function NavTabButton({
  active,
  onClick,
  icon,
  label,
  badge,
}: {
  active: boolean;
  onClick: () => void;
  icon: React.ReactNode;
  label: string;
  badge?: number;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
        active
          ? "bg-amber-500 text-zinc-950 font-semibold"
          : "text-zinc-400 hover:bg-zinc-800/70 hover:text-zinc-100"
      }`}
    >
      {icon}
      <span>{label}</span>
      {badge != null && (
        <span
          className={`rounded-full px-1.5 py-0.2 font-mono text-[10px] ${
            active ? "bg-zinc-950/20 text-zinc-950" : "bg-zinc-800 text-zinc-300"
          }`}
        >
          {badge}
        </span>
      )}
    </button>
  );
}

function SubTabButton({
  active,
  onClick,
  icon,
  label,
}: {
  active: boolean;
  onClick: () => void;
  icon: React.ReactNode;
  label: string;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
        active
          ? "border border-amber-400/40 bg-amber-500/15 text-amber-200"
          : "border border-transparent text-zinc-400 hover:bg-zinc-800/70 hover:text-zinc-200"
      }`}
    >
      {icon}
      {label}
    </button>
  );
}

function FeaturePill({ title, desc }: { title: string; desc: string }) {
  return (
    <div className="rounded-xl border border-zinc-800/90 bg-[#0D0F14]/80 p-3.5">
      <h3 className="text-xs font-semibold text-amber-300">{title}</h3>
      <p className="mt-1 text-[11px] leading-relaxed text-zinc-400">{desc}</p>
    </div>
  );
}
