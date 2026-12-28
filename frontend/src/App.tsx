import { useCallback, useEffect, useState } from "react";
import {
  AudioWaveform,
  ExternalLink,
  Headphones,
  Library,
  Plus,
  SplitSquareHorizontal,
  X,
} from "lucide-react";
import {
  createMultiPdfJob,
  createPdfJob,
  createTextJob,
  deleteJob,
  fetchHealth,
  fetchJob,
  fetchJobs,
  fetchRssInfo,
  fetchSamples,
  fetchTtsEngines,
  resynthesizeJob,
} from "./api";
import { LibraryPanel } from "./components/LibraryPanel";
import { ListeningStage } from "./components/ListeningStage";
import { PreprocessInspector } from "./components/PreprocessInspector";
import { StudioComposer } from "./components/StudioComposer";
import { useJobMonitor } from "./hooks/useJobMonitor";
import { LangProvider, useLang } from "./i18n";
import type {
  GenerationConfig,
  HealthInfo,
  JobDetail,
  JobStatus,
  JobSummary,
  RssFeedInfo,
  SampleDocument,
  ScriptTurn,
  TTSEngine,
  TTSEngineStatus,
} from "./types";
import { formatTime } from "./utils";

type MainTab = "studio" | "inspector" | "library";

const DEFAULT_CONFIG: GenerationConfig = {
  mode: "duo",
  style: "conversational",
  length: "standard",
  host_a_name: "พี่มิน",
  host_b_name: "น้องต้น",
  host_a_voice: "en-US-AvaMultilingualNeural",
  host_b_voice: "th-TH-NiwatNeural",
  tts_engine: "edge",
  speaking_rate: 1.0,
  max_chunk_chars: 180,
  add_intro_outro: true,
  strip_citations: true,
  active_recall: false,
  enable_ocr_fallback: true,
  llm_provider: "local_extractive",
};

const FALLBACK_VOICES = [
  { id: "en-US-AvaMultilingualNeural", label: "เอวา (หญิง)" },
  { id: "th-TH-NiwatNeural", label: "นิวัฒน์ (ชาย)" },
];

function statusDotClass(status: JobStatus): string {
  if (status === "completed") return "bg-[var(--host-a)]";
  if (status === "failed") return "bg-rose-600";
  return "bg-[var(--accent)] animate-pulse";
}

function LangToggle() {
  const { lang, setLang } = useLang();
  return (
    <div
      role="group"
      aria-label="Language"
      className="inline-flex rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-canvas)] p-0.5 text-xs font-semibold"
    >
      {(["th", "en"] as const).map((code) => (
        <button
          key={code}
          type="button"
          aria-pressed={lang === code}
          onClick={() => setLang(code)}
          className={`rounded-md px-2 py-1 uppercase transition ${
            lang === code
              ? "bg-[var(--bg-deck)] text-white"
              : "text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
          }`}
        >
          {code}
        </button>
      ))}
    </div>
  );
}

function StudioAppShell() {
  const { tr } = useLang();
  const [mainTab, setMainTab] = useState<MainTab>("studio");

  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [ttsEngines, setTtsEngines] = useState<TTSEngineStatus[]>([]);
  const [samples, setSamples] = useState<SampleDocument[]>([]);
  const [jobs, setJobs] = useState<JobSummary[]>([]);
  const [rssInfo, setRssInfo] = useState<RssFeedInfo | null>(null);

  const [inputMode, setInputMode] = useState<"text" | "pdf">("text");
  const [sourceText, setSourceText] = useState("");
  const [pdfFiles, setPdfFiles] = useState<File[]>([]);
  const [config, setConfig] = useState<GenerationConfig>(DEFAULT_CONFIG);
  const [submitting, setSubmitting] = useState(false);
  const [formSubmitted, setFormSubmitted] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);

  const [activeJob, setActiveJob] = useState<JobDetail | null>(null);
  const [resynthesizing, setResynthesizing] = useState(false);

  // Used until the user types a title. A comparison gets its name from the server.
  const autoTitle =
    inputMode === "text"
      ? samples.find((s) => s.text === sourceText)?.title
      : pdfFiles.length === 1
        ? pdfFiles[0].name.replace(/\.pdf$/i, "")
        : undefined;

  const refreshJobs = useCallback(async () => {
    try {
      const [list, rss] = await Promise.all([fetchJobs(25), fetchRssInfo().catch(() => null)]);
      setJobs(list);
      if (rss) setRssInfo(rss);
    } catch {
      // ignore transient error
    }
  }, []);

  const attachJobMonitor = useJobMonitor(setActiveJob, () => void refreshJobs());

  useEffect(() => {
    void Promise.allSettled([
      fetchHealth(),
      fetchTtsEngines(),
      fetchSamples(),
      fetchJobs(25),
      fetchRssInfo(),
    ]).then(([h, eng, s, j, r]) => {
      if (h.status === "fulfilled") setHealth(h.value);
      if (eng.status === "fulfilled") setTtsEngines(eng.value);
      if (s.status === "fulfilled") setSamples(s.value);
      if (j.status === "fulfilled") setJobs(j.value);
      if (r.status === "fulfilled") setRssInfo(r.value);
    });
  }, []);

  const handleAddPdfFiles = (incoming: FileList | File[]) => {
    const arr = Array.from(incoming).filter((f) => f.name.toLowerCase().endsWith(".pdf"));
    if (arr.length === 0) {
      setFormError(tr("รองรับเฉพาะไฟล์ .pdf เท่านั้น", "Only .pdf files are supported."));
      return;
    }
    setPdfFiles((prev) => {
      const merged = [...prev];
      for (const f of arr) {
        if (!merged.some((e) => e.name === f.name && e.size === f.size)) merged.push(f);
      }
      return merged.slice(0, 5);
    });
    setConfig((prev) => (prev.title?.trim() ? prev : { ...prev, title: undefined }));
    setFormError(null);
  };

  const handleSelectTtsEngine = (engineId: TTSEngine) => {
    const engineVoices = ttsEngines.find((e) => e.id === engineId)?.voices ?? [];
    setConfig((prev) => ({
      ...prev,
      tts_engine: engineId,
      host_a_voice: engineVoices[0]?.id ?? prev.host_a_voice,
      host_b_voice: engineVoices[1]?.id ?? engineVoices[0]?.id ?? prev.host_b_voice,
    }));
  };

  const handleLoadSample = (sample: SampleDocument) => {
    setInputMode("text");
    setSourceText(sample.text);
    setConfig((prev) => ({ ...prev, title: undefined }));
    setFormError(null);
  };

  const closeActiveJob = () => {
    // A draft stays, and so does the form of a failed episode, for another try.
    if (formSubmitted && activeJob?.status !== "failed") {
      setPdfFiles([]);
      setConfig((prev) => ({ ...prev, title: undefined }));
    }
    setFormSubmitted(false);
    setActiveJob(null);
  };

  const openTab = (tab: MainTab) => {
    setFormError(null);
    setMainTab(tab);
  };

  const handleStartNewEpisode = () => {
    closeActiveJob();
    openTab("studio");
  };

  const showError = (what: string, err: unknown) =>
    setFormError(err instanceof Error ? `${what}: ${err.message}` : what);

  const handleSubmit = async (overrideText?: string, overrideName?: string) => {
    setFormError(null);
    setSubmitting(true);
    try {
      const title = (overrideName ?? config.title ?? autoTitle)?.trim() || undefined;
      const effectiveConfig: GenerationConfig = { ...config, title };
      let created: JobDetail;
      if (inputMode === "pdf" && !overrideText) {
        if (pdfFiles.length === 0) {
          throw new Error(
            tr("กรุณาเลือกไฟล์ PDF อย่างน้อย 1 ไฟล์", "Please choose at least one PDF file."),
          );
        }
        created =
          pdfFiles.length === 1
            ? await createPdfJob(pdfFiles[0], effectiveConfig)
            : await createMultiPdfJob(pdfFiles, effectiveConfig);
      } else {
        const textToSend = (overrideText ?? sourceText).trim();
        if (textToSend.length < 20) {
          throw new Error(
            tr(
              "กรุณาวางข้อความอย่างน้อย 20 ตัวอักษร หรือเลือกตัวอย่างด้านล่าง",
              "Please enter at least 20 characters or pick a sample below.",
            ),
          );
        }
        created = await createTextJob(textToSend, title ?? "My Study Notes", effectiveConfig);
      }
      setFormSubmitted(true);
      setActiveJob(created);
      setMainTab("studio");
      void refreshJobs();
      attachJobMonitor(created.id);
    } catch (err) {
      setFormError(
        err instanceof Error
          ? err.message
          : tr("ไม่สามารถสร้างพอดแคสต์ได้", "Could not create podcast job."),
      );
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
    setFormError(null);
    try {
      const detail = await fetchJob(jobId);
      setActiveJob(detail);
      setMainTab("studio");
      if (detail.status !== "completed" && detail.status !== "failed") {
        attachJobMonitor(detail.id);
      }
    } catch (err) {
      showError(tr("เปิดตอนนี้ไม่สำเร็จ", "Could not open the episode"), err);
    }
  };

  const handleDeleteLibraryJob = async (jobId: string) => {
    setFormError(null);
    try {
      await deleteJob(jobId);
      if (activeJob?.id === jobId) closeActiveJob();
    } catch (err) {
      showError(tr("ลบตอนนี้ไม่สำเร็จ", "Could not delete the episode"), err);
    }
    void refreshJobs();
  };

  const handleResynthesize = async (editedTurns: ScriptTurn[]) => {
    if (!activeJob) return;
    setFormError(null);
    setResynthesizing(true);
    try {
      const created = await resynthesizeJob(
        activeJob.id,
        `${activeJob.title} (Edited)`,
        editedTurns,
      );
      setActiveJob(created);
      void refreshJobs();
      attachJobMonitor(created.id);
    } catch (err) {
      showError(tr("สังเคราะห์เสียงใหม่ไม่สำเร็จ", "Could not re-synthesize the audio"), err);
    } finally {
      setResynthesizing(false);
    }
  };

  const statusLabel = (status: JobStatus, durationSec: number | null) => {
    if (status === "completed") return formatTime(durationSec);
    if (status === "failed") return tr("ผิดพลาด", "Failed");
    return tr("กำลังสร้าง...", "Running...");
  };

  const isRunning =
    activeJob !== null && activeJob.status !== "completed" && activeJob.status !== "failed";
  const selectedEngine = config.tts_engine ?? "edge";
  const matchedVoices = ttsEngines.find((e) => e.id === selectedEngine)?.voices;
  const activeVoices = matchedVoices?.length ? matchedVoices : FALLBACK_VOICES;

  const navItems: {
    id: MainTab;
    label: string;
    mobileLabel: string;
    icon: React.ReactNode;
    badge?: number;
  }[] = [
    {
      id: "studio",
      label: "Podcast Studio",
      mobileLabel: "Studio",
      icon: <Headphones className="h-4 w-4" aria-hidden="true" />,
    },
    {
      id: "inspector",
      label: tr("Thai NLP & พจนานุกรม", "Pronunciation & NLP"),
      mobileLabel: tr("คำอ่าน", "Pronounce"),
      icon: <SplitSquareHorizontal className="h-4 w-4" aria-hidden="true" />,
    },
    {
      id: "library",
      label: tr("คลัง & RSS Feed", "Library & RSS"),
      mobileLabel: tr(`คลัง (${jobs.length})`, `Library (${jobs.length})`),
      icon: <Library className="h-4 w-4" aria-hidden="true" />,
      badge: jobs.length || undefined,
    },
  ];

  return (
    <div className="min-h-screen bg-[var(--bg-canvas)] text-[var(--ink-primary)] lg:flex">
      {/* LEFT SIDEBAR RAIL (Desktop) */}
      <aside className="hidden w-[252px] shrink-0 flex-col justify-between border-r border-[var(--border-hairline)] bg-[var(--bg-sidebar)] px-3.5 py-5 lg:flex">
        <div className="space-y-5">
          {/* Brand */}
          <div className="flex items-center gap-2.5 px-2">
            <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-[var(--bg-deck)] text-[var(--accent-bright)]">
              <AudioWaveform className="h-4 w-4" aria-hidden="true" />
            </span>
            <h1 className="text-[17px] font-bold tracking-[-0.015em] text-[var(--ink-primary)]">
              PodThai Studio
            </h1>
          </div>

          {/* Primary Create Button */}
          <button
            type="button"
            onClick={handleStartNewEpisode}
            className={`flex w-full items-center justify-center gap-2 rounded-xl px-3.5 py-2.5 text-sm font-semibold transition ${
              mainTab === "studio" && !activeJob
                ? "bg-[var(--accent)] text-white"
                : "border border-[var(--border-strong)] bg-[var(--bg-surface)] text-[var(--ink-primary)] hover:border-[var(--ink-primary)]"
            }`}
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            {tr("สร้างตอนใหม่", "New Episode")}
          </button>

          {/* Navigation */}
          <nav aria-label={tr("เมนูหลัก", "Main navigation")} className="space-y-1">
            {navItems.map((item) => {
              const active = mainTab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  aria-current={active ? "page" : undefined}
                  onClick={() => openTab(item.id)}
                  className={`flex w-full items-center justify-between rounded-xl px-3 py-2.5 text-sm font-medium transition ${
                    active
                      ? "bg-[var(--bg-deck)] text-white"
                      : "text-[var(--ink-secondary)] hover:bg-[#E5DFD5] hover:text-[var(--ink-primary)]"
                  }`}
                >
                  <span className="flex items-center gap-2.5">
                    {item.icon}
                    <span>{item.label}</span>
                  </span>
                  {item.badge != null && (
                    <span
                      className={`rounded-full px-2 py-0.5 text-xs tabular-nums ${
                        active
                          ? "bg-white/20 text-white"
                          : "bg-[#E2DBD0] text-[var(--ink-secondary)]"
                      }`}
                    >
                      {item.badge}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>

          {/* Recent Episodes */}
          {jobs.length > 0 && (
            <div className="border-t border-[var(--border-hairline)] pt-4">
              <div className="mb-2 flex items-center justify-between px-2">
                <span className="text-xs font-medium text-[var(--ink-muted)]">
                  {tr("ตอนล่าสุด", "Recent")}
                </span>
                <button
                  type="button"
                  onClick={() => openTab("library")}
                  className="text-xs text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                >
                  {tr("ทั้งหมด", "All")}
                </button>
              </div>
              <div className="max-h-[300px] space-y-0.5 overflow-y-auto pr-0.5">
                {jobs.slice(0, 6).map((job) => {
                  const selected = activeJob?.id === job.id && mainTab === "studio";
                  return (
                    <button
                      key={job.id}
                      type="button"
                      onClick={() => void handleSelectLibraryJob(job.id)}
                      className={`flex w-full items-center gap-2 rounded-lg px-2.5 py-2 text-left transition ${
                        selected
                          ? "bg-[var(--bg-surface)] text-[var(--ink-primary)]"
                          : "text-[var(--ink-secondary)] hover:bg-[#E7E1D7]"
                      }`}
                    >
                      <span
                        className={`h-1.5 w-1.5 shrink-0 rounded-full ${statusDotClass(job.status)}`}
                        aria-hidden="true"
                      />
                      <span className="min-w-0 flex-1 truncate text-[13px] font-medium">
                        {job.title}
                      </span>
                      <span className="shrink-0 font-mono text-[11px] tabular-nums text-[var(--ink-muted)]">
                        {statusLabel(job.status, job.audio_duration_sec)}
                      </span>
                    </button>
                  );
                })}
              </div>
            </div>
          )}
        </div>

        {/* Footer: Status + Language Switcher */}
        <div className="flex items-center justify-between gap-2 border-t border-[var(--border-hairline)] pt-4">
          <div className="flex min-w-0 items-center gap-2 text-xs text-[var(--ink-muted)]">
            <span
              className={`h-2 w-2 shrink-0 rounded-full ${
                health?.status === "ok" && health.ffmpeg ? "bg-[var(--host-a)]" : "bg-amber-600"
              }`}
              aria-hidden="true"
            />
            <span className="truncate">
              {health
                ? `${tr("พร้อม", "Ready")} · ${(health.tts_engine ?? "edge").toUpperCase()}`
                : tr("เชื่อมต่อ...", "Connecting...")}
            </span>
          </div>
          <LangToggle />
        </div>
      </aside>

      {/* MAIN CONTENT */}
      <div className="flex min-w-0 flex-1 flex-col">
        {/* Mobile Header */}
        <header className="sticky top-0 z-20 border-b border-[var(--border-hairline)] bg-[var(--bg-canvas)]/95 px-4 py-2.5 backdrop-blur lg:hidden">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-[var(--bg-deck)] text-[var(--accent-bright)]">
                <AudioWaveform className="h-3.5 w-3.5" aria-hidden="true" />
              </span>
              <span className="text-base font-bold text-[var(--ink-primary)]">PodThai Studio</span>
            </div>
            <div className="flex items-center gap-2">
              <LangToggle />
              {activeJob && mainTab === "studio" && (
                <button
                  type="button"
                  onClick={handleStartNewEpisode}
                  className="inline-flex min-h-[36px] items-center gap-1 rounded-full bg-[var(--accent)] px-3 py-1.5 text-xs font-semibold text-white"
                >
                  <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                  {tr("ตอนใหม่", "New")}
                </button>
              )}
            </div>
          </div>
          <nav
            aria-label={tr("เมนูหลักมือถือ", "Mobile navigation")}
            className="mt-2.5 grid grid-cols-3 gap-1 rounded-xl bg-[var(--bg-sidebar)] p-1"
          >
            {navItems.map((item) => {
              const active = mainTab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  aria-current={active ? "page" : undefined}
                  onClick={() => openTab(item.id)}
                  className={`min-h-[44px] rounded-lg px-2 py-2 text-xs font-semibold transition ${
                    active
                      ? "bg-[var(--bg-deck)] text-white"
                      : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                  }`}
                >
                  {item.mobileLabel}
                </button>
              );
            })}
          </nav>
        </header>

        <main className="mx-auto w-full max-w-[1040px] flex-1 px-4 py-7 sm:px-6 lg:px-10 lg:py-10">
          {mainTab === "inspector" && (
            <div className="space-y-6">
              <div className="mx-auto max-w-[760px]">
                <h2 className="text-2xl font-bold tracking-[-0.02em] text-[var(--ink-primary)]">
                  {tr("คำอ่านเฉพาะทาง & ทดสอบเสียงไทย", "Pronunciation Dictionary & Preview")}
                </h2>
              </div>
              <PreprocessInspector initialText={sourceText || undefined} />
            </div>
          )}

          {mainTab === "library" && (
            <div className="space-y-6">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 className="text-2xl font-bold tracking-[-0.02em] text-[var(--ink-primary)]">
                  {tr("คลังพอดแคสต์ & RSS Feed", "Episode Library & RSS Feed")}
                </h2>
                <button
                  type="button"
                  onClick={handleStartNewEpisode}
                  className="inline-flex min-h-[42px] items-center gap-1.5 rounded-full bg-[var(--accent)] px-4 py-2 text-sm font-semibold text-white transition hover:bg-[var(--accent-hover)]"
                >
                  <Plus className="h-4 w-4" aria-hidden="true" />
                  {tr("สร้างตอนใหม่", "New Episode")}
                </button>
              </div>
              <LibraryPanel
                jobs={jobs}
                activeJobId={activeJob?.id ?? null}
                rssInfo={rssInfo}
                onSelectJob={(id) => void handleSelectLibraryJob(id)}
                onDeleteJob={(id) => void handleDeleteLibraryJob(id)}
              />
            </div>
          )}

          {mainTab === "studio" && !activeJob && (
            <StudioComposer
              inputMode={inputMode}
              onInputModeChange={setInputMode}
              sourceText={sourceText}
              onSourceTextChange={setSourceText}
              pdfFiles={pdfFiles}
              onAddPdfFiles={handleAddPdfFiles}
              onRemovePdfFile={(idx) => setPdfFiles((prev) => prev.filter((_, i) => i !== idx))}
              samples={samples}
              onLoadSample={handleLoadSample}
              onQuickDemoRun={handleQuickDemoRun}
              config={config}
              autoTitle={autoTitle}
              onConfigChange={setConfig}
              activeVoices={activeVoices}
              onSelectTtsEngine={handleSelectTtsEngine}
              submitting={submitting}
              isRunning={isRunning}
              formError={formError}
              onSubmit={() => void handleSubmit()}
            />
          )}

          {mainTab === "studio" && activeJob && (
            <ListeningStage
              activeJob={activeJob}
              resynthesizing={resynthesizing}
              onStartNewEpisode={handleStartNewEpisode}
              onResynthesize={(edited) => void handleResynthesize(edited)}
            />
          )}

          {/* The composer shows its own errors next to the submit button */}
          {formError && (mainTab !== "studio" || activeJob) && (
            <div
              role="alert"
              className="sticky bottom-4 z-10 mx-auto mt-5 flex max-w-[960px] items-start justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
            >
              <p className="min-w-0 break-words">{formError}</p>
              <button
                type="button"
                onClick={() => setFormError(null)}
                aria-label={tr("ปิดข้อความนี้", "Dismiss this message")}
                className="-my-1 -mr-2 rounded-full p-1.5 hover:bg-rose-100"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>
          )}
        </main>

        {/* AGPL-3.0 section 13: whoever uses the app over a network must be offered its source */}
        <footer className="px-4 pb-4 text-center text-xs text-[var(--ink-muted)]">
          <a
            href="https://github.com/dechatorn-L/thai-paper-podcast"
            target="_blank"
            rel="noreferrer"
            className="inline-flex min-h-[44px] items-center gap-1 px-2 hover:text-[var(--ink-primary)] hover:underline"
          >
            {tr("ซอร์สโค้ดของเว็บนี้ (AGPL-3.0)", "Source code for this site (AGPL-3.0)")}
            <ExternalLink className="h-3 w-3" aria-hidden="true" />
          </a>
        </footer>
      </div>
    </div>
  );
}

export default function App() {
  return (
    <LangProvider>
      <StudioAppShell />
    </LangProvider>
  );
}
