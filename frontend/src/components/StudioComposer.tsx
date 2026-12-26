import { useRef, useState } from "react";
import {
  AudioLines,
  BrainCircuit,
  ChevronDown,
  ChevronUp,
  FileText,
  FileUp,
  KeyRound,
  Play,
  SlidersHorizontal,
  Upload,
  X,
} from "lucide-react";
import { useLang } from "../i18n";
import type {
  GenerationConfig,
  LLMProvider,
  PodcastLength,
  PodcastMode,
  PodcastStyle,
  SampleDocument,
  TTSEngine,
  TTSEngineStatus,
  VoiceOption,
} from "../types";
import { formatBytes } from "../utils";

interface StudioComposerProps {
  inputMode: "text" | "pdf";
  onInputModeChange: (mode: "text" | "pdf") => void;
  sourceText: string;
  onSourceTextChange: (text: string) => void;
  pdfFiles: File[];
  onAddPdfFiles: (files: FileList | File[]) => void;
  onRemovePdfFile: (index: number) => void;
  samples: SampleDocument[];
  onLoadSample: (sample: SampleDocument) => void;
  onQuickDemoRun: () => void;
  config: GenerationConfig;
  onConfigChange: (updater: (prev: GenerationConfig) => GenerationConfig) => void;
  ttsEngines: TTSEngineStatus[];
  activeVoices: Pick<VoiceOption, "id" | "label">[];
  onSelectTtsEngine: (engineId: TTSEngine) => void;
  submitting: boolean;
  isRunning: boolean;
  formError: string | null;
  onSubmit: () => void;
}

export function StudioComposer({
  inputMode,
  onInputModeChange,
  sourceText,
  onSourceTextChange,
  pdfFiles,
  onAddPdfFiles,
  onRemovePdfFile,
  samples,
  onLoadSample,
  onQuickDemoRun,
  config,
  onConfigChange,
  ttsEngines,
  activeVoices,
  onSelectTtsEngine,
  submitting,
  isRunning,
  formError,
  onSubmit,
}: StudioComposerProps) {
  const { tr } = useLang();
  const [isDragging, setIsDragging] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const selectedEngine = config.tts_engine ?? "edge";
  const voiceStudioReady = ttsEngines.find((e) => e.id === "voicestudio")?.available;

  const modeOptions: [PodcastMode, string][] = [
    ["duo", tr("2 พิธีกร", "2 Hosts")],
    ["solo", tr("คนเดียว", "Solo")],
  ];

  const styleOptions: [PodcastStyle, string][] = [
    ["conversational", tr("สบายๆ", "Casual")],
    ["academic", tr("วิชาการ", "Academic")],
    ["exam_prep", tr("ติวสอบ", "Exam Prep")],
  ];

  const lengthOptions: [PodcastLength, string][] = [
    ["quick", tr("สั้น", "Short")],
    ["standard", tr("กลาง", "Medium")],
    ["deep", tr("ลึก", "Deep")],
  ];

  const llmLabels: Record<LLMProvider, string> = {
    local_extractive: tr("สรุปในเครื่อง", "Local"),
    gemini: "Gemini",
    openai_compatible: "OpenAI/Ollama",
  };

  return (
    <section className="mx-auto max-w-[700px] space-y-5">
      {/* Calm Single-Line Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-2xl font-bold tracking-[-0.02em] text-[var(--ink-primary)]">
          {tr("สร้างพอดแคสต์จากเอกสาร", "Create a Podcast")}
        </h2>
        {samples.length > 0 && (
          <button
            type="button"
            disabled={submitting || isRunning}
            onClick={onQuickDemoRun}
            className="inline-flex min-h-[38px] items-center gap-1.5 rounded-full border border-[var(--border-strong)] bg-[var(--bg-surface)] px-4 py-1.5 text-sm font-medium text-[var(--ink-primary)] transition hover:border-[var(--ink-primary)] disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5 fill-current text-[var(--accent)]" aria-hidden="true" />
            {tr("ลองฟังตัวอย่าง", "Try a Sample")}
          </button>
        )}
      </div>

      {/* Main Composer Sheet */}
      <div className="rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-5 sm:p-7">
        {/* Source Switch + Optional Title */}
        <div className="flex flex-wrap items-center gap-3">
          <div
            role="tablist"
            aria-label={tr("รูปแบบเนื้อหาต้นฉบับ", "Source input type")}
            className="inline-flex shrink-0 rounded-xl bg-[var(--bg-muted)] p-1 text-sm font-medium"
          >
            {(
              [
                ["text", tr("วางข้อความ", "Paste Text")],
                ["pdf", tr("อัปโหลด PDF", "Upload PDF")],
              ] as const
            ).map(([val, label]) => (
              <button
                key={val}
                type="button"
                role="tab"
                aria-selected={inputMode === val}
                onClick={() => onInputModeChange(val)}
                className={`min-h-[36px] rounded-lg px-3.5 py-1.5 transition ${
                  inputMode === val
                    ? "bg-[var(--bg-surface)] font-semibold text-[var(--ink-primary)]"
                    : "text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          <input
            aria-label={tr("ชื่อตอนพอดแคสต์", "Episode title")}
            type="text"
            value={config.title ?? ""}
            onChange={(e) => onConfigChange((c) => ({ ...c, title: e.target.value }))}
            placeholder={tr("ชื่อตอน (ไม่บังคับ)", "Episode title (optional)")}
            className="min-w-[200px] flex-1 rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3.5 py-2 text-sm text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)] focus:border-[var(--ink-primary)] focus:bg-[var(--bg-surface)]"
          />
        </div>

        {/* Source Input */}
        {inputMode === "pdf" ? (
          <div className="mt-4 space-y-3">
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setIsDragging(true);
              }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setIsDragging(false);
                if (e.dataTransfer.files?.length) onAddPdfFiles(e.dataTransfer.files);
              }}
            >
              <input
                ref={fileInputRef}
                type="file"
                multiple
                accept=".pdf,application/pdf"
                className="hidden"
                onChange={(e) => {
                  if (e.target.files?.length) onAddPdfFiles(e.target.files);
                  e.target.value = "";
                }}
              />
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className={`flex w-full flex-col items-center justify-center rounded-xl border-2 border-dashed px-5 py-10 text-center transition ${
                  isDragging
                    ? "border-[var(--accent)] bg-[var(--accent-soft)]"
                    : pdfFiles.length > 0
                      ? "border-[var(--host-a)]/55 bg-[var(--host-a-soft)]"
                      : "border-[var(--border-strong)] bg-[var(--bg-subtle)] hover:border-[var(--ink-primary)]"
                }`}
              >
                {pdfFiles.length > 0 ? (
                  <>
                    <FileUp className="h-7 w-7 text-[var(--host-a)]" aria-hidden="true" />
                    <span className="mt-2 text-sm font-semibold text-[var(--host-a)]">
                      {tr(
                        `เลือกแล้ว ${pdfFiles.length} ไฟล์${pdfFiles.length > 1 ? " (เปรียบเทียบหลายไฟล์)" : ""}`,
                        `${pdfFiles.length} file${pdfFiles.length > 1 ? "s selected (Multi-Paper comparison)" : " selected"}`,
                      )}
                    </span>
                    <span className="mt-0.5 text-xs text-[var(--ink-muted)]">
                      {tr("เพิ่มได้สูงสุด 5 ไฟล์ · รองรับ OCR", "Up to 5 PDFs · OCR supported")}
                    </span>
                  </>
                ) : (
                  <>
                    <Upload className="h-7 w-7 text-[var(--ink-muted)]" aria-hidden="true" />
                    <span className="mt-2 text-sm font-semibold text-[var(--ink-primary)]">
                      {tr("คลิกเลือก หรือลากไฟล์ PDF มาวางที่นี่", "Click or drop PDF files here")}
                    </span>
                    <span className="mt-0.5 text-xs text-[var(--ink-muted)]">
                      {tr("รองรับ 1–5 ไฟล์ (สูงสุด 20 MB/ไฟล์)", "1–5 files · max 20 MB each")}
                    </span>
                  </>
                )}
              </button>
            </div>

            {pdfFiles.length > 0 && (
              <div className="flex flex-wrap gap-2">
                {pdfFiles.map((f, idx) => (
                  <span
                    key={`${f.name}-${idx}`}
                    className="inline-flex items-center gap-1.5 rounded-full border border-[#CBE5DC] bg-[var(--host-a-soft)] px-3 py-1 text-xs font-medium text-[var(--host-a)]"
                  >
                    <FileText className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
                    <span className="max-w-[200px] truncate">{f.name}</span>
                    <span className="tabular-nums opacity-75">({formatBytes(f.size)})</span>
                    <button
                      type="button"
                      onClick={() => onRemovePdfFile(idx)}
                      className="ml-0.5 rounded-full p-0.5 text-[var(--ink-secondary)] hover:bg-white hover:text-rose-700"
                      aria-label={tr(`ลบไฟล์ ${f.name}`, `Remove ${f.name}`)}
                    >
                      <X className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </span>
                ))}
              </div>
            )}
          </div>
        ) : (
          <div className="mt-4 space-y-2.5">
            <textarea
              aria-label={tr("เนื้อหาต้นฉบับ", "Source text")}
              value={sourceText}
              onChange={(e) => onSourceTextChange(e.target.value)}
              rows={7}
              placeholder={tr(
                "วางบทคัดย่อเปเปอร์ สไลด์ หรือโน้ตที่ต้องการแปลง...",
                "Paste a paper abstract, lecture notes, or study text...",
              )}
              className="w-full rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] p-4 text-[15px] leading-[1.75] text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)] focus:border-[var(--ink-primary)] focus:bg-[var(--bg-surface)]"
            />

            <div className="flex flex-wrap items-center justify-between gap-2">
              {samples.length > 0 ? (
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="text-xs text-[var(--ink-muted)]">
                    {tr("ตัวอย่าง:", "Samples:")}
                  </span>
                  {samples.map((sample) => (
                    <button
                      key={sample.id}
                      type="button"
                      onClick={() => onLoadSample(sample)}
                      className="rounded-full border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3 py-1 text-xs font-medium text-[var(--ink-secondary)] transition hover:border-[var(--ink-primary)] hover:text-[var(--ink-primary)]"
                    >
                      {sample.category}
                    </button>
                  ))}
                </div>
              ) : (
                <span />
              )}

              <div className="flex items-center gap-3 text-xs text-[var(--ink-muted)]">
                {sourceText.length > 0 && (
                  <button
                    type="button"
                    onClick={() => onSourceTextChange("")}
                    className="hover:text-rose-700"
                  >
                    {tr("ล้าง", "Clear")}
                  </button>
                )}
                <span className="tabular-nums">
                  {sourceText.length.toLocaleString()} {tr("ตัวอักษร", "chars")}
                </span>
              </div>
            </div>
          </div>
        )}

        {/* Essential Controls */}
        <div className="mt-6 space-y-4 border-t border-[var(--border-hairline)] pt-5">
          <div className="grid gap-3 sm:grid-cols-3">
            <SegmentedPills
              label={tr("รูปแบบ", "Format")}
              value={config.mode}
              options={modeOptions}
              onChange={(mode) => onConfigChange((c) => ({ ...c, mode }))}
            />
            <SegmentedPills
              label={tr("โทนเสียง", "Tone")}
              value={config.style}
              options={styleOptions}
              onChange={(style) => onConfigChange((c) => ({ ...c, style }))}
            />
            <SegmentedPills
              label={tr("ความยาว", "Length")}
              value={config.length}
              options={lengthOptions}
              onChange={(length) => onConfigChange((c) => ({ ...c, length }))}
            />
          </div>

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label
                htmlFor="tts-engine-select"
                className="mb-1.5 block text-xs font-medium text-[var(--ink-muted)]"
              >
                {tr("ระบบเสียง", "Voice Engine")}
              </label>
              <select
                id="tts-engine-select"
                aria-label="TTS Engine"
                value={selectedEngine}
                onChange={(e) => onSelectTtsEngine(e.target.value as TTSEngine)}
                className="h-[42px] w-full rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3 text-sm text-[var(--ink-primary)] focus:border-[var(--ink-primary)] focus:bg-[var(--bg-surface)]"
              >
                <option value="edge">{tr("Edge Neural (แนะนำ · ฟรี)", "Edge Neural (Free · Default)")}</option>
                <option value="voicestudio">
                  VoxCPM2 Local GPU {voiceStudioReady ? tr("· พร้อม", "· Ready") : tr("· ออฟไลน์", "· Offline")}
                </option>
                <option value="mock">{tr("Mock (ทดสอบออฟไลน์)", "Mock (Offline test)")}</option>
              </select>
            </div>

            <div>
              <span className="mb-1.5 block text-xs font-medium text-[var(--ink-muted)]">
                {tr("ทบทวนความจำ", "Study Quiz")}
              </span>
              <label
                className={`flex h-[42px] cursor-pointer items-center justify-between rounded-xl border px-3.5 text-sm transition ${
                  config.active_recall
                    ? "border-[var(--recall)]/40 bg-[var(--recall-soft)] text-[var(--recall)]"
                    : "border-[var(--border-hairline)] bg-[var(--bg-subtle)] text-[var(--ink-primary)] hover:border-[var(--border-strong)]"
                }`}
              >
                <span className="flex items-center gap-2 font-medium">
                  <BrainCircuit className="h-4 w-4 shrink-0" aria-hidden="true" />
                  Active Recall Mode
                </span>
                <input
                  type="checkbox"
                  checked={config.active_recall}
                  onChange={(e) =>
                    onConfigChange((c) => ({ ...c, active_recall: e.target.checked }))
                  }
                  className="h-4 w-4 accent-[var(--recall)]"
                />
              </label>
            </div>
          </div>

          {/* Progressive Disclosure: Advanced */}
          <div className="rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)]">
            <button
              type="button"
              aria-expanded={showAdvanced}
              onClick={() => setShowAdvanced((v) => !v)}
              className="flex min-h-[42px] w-full items-center justify-between px-3.5 py-2 text-sm text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
            >
              <span className="flex items-center gap-2 font-medium">
                <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
                {tr("ตั้งค่าเพิ่มเติม", "Advanced Settings")}
              </span>
              <span className="flex items-center gap-2 text-xs text-[var(--ink-muted)]">
                <span className="tabular-nums">
                  {llmLabels[config.llm_provider]} · {config.speaking_rate.toFixed(1)}x
                </span>
                {showAdvanced ? (
                  <ChevronUp className="h-4 w-4" aria-hidden="true" />
                ) : (
                  <ChevronDown className="h-4 w-4" aria-hidden="true" />
                )}
              </span>
            </button>

            {showAdvanced && (
              <div className="space-y-4 border-t border-[var(--border-hairline)] px-4 py-4">
                <div>
                  <label
                    htmlFor="llm-provider-select"
                    className="mb-1.5 block text-xs font-medium text-[var(--ink-muted)]"
                  >
                    {tr("ระบบเขียนสคริปต์", "Script Engine")}
                  </label>
                  <select
                    id="llm-provider-select"
                    value={config.llm_provider}
                    onChange={(e) =>
                      onConfigChange((c) => ({
                        ...c,
                        llm_provider: e.target.value as LLMProvider,
                      }))
                    }
                    className="w-full rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 py-2 text-sm text-[var(--ink-primary)]"
                  >
                    <option value="local_extractive">
                      {tr("สรุปอัตโนมัติในเครื่อง (ไม่ต้องใช้ API Key)", "Local Extractive (No API key)")}
                    </option>
                    <option value="gemini">Google Gemini API (BYOK)</option>
                    <option value="openai_compatible">OpenAI / Ollama / Groq (BYOK)</option>
                  </select>

                  {config.llm_provider !== "local_extractive" && (
                    <div className="mt-2.5 space-y-2 rounded-xl border border-[#ECCFC4] bg-[var(--accent-soft)] p-3">
                      <div className="flex items-center gap-1.5 text-xs font-medium text-[#9A3412]">
                        <KeyRound className="h-3.5 w-3.5" aria-hidden="true" />
                        <span>
                          {tr(
                            "ใช้เฉพาะคำขอนี้ ไม่เก็บลงฐานข้อมูล",
                            "Used for this request only — never stored.",
                          )}
                        </span>
                      </div>
                      <input
                        type="password"
                        aria-label="LLM API Key"
                        value={config.llm_api_key ?? ""}
                        onChange={(e) =>
                          onConfigChange((c) => ({ ...c, llm_api_key: e.target.value }))
                        }
                        placeholder={config.llm_provider === "gemini" ? "AIza..." : "sk-..."}
                        className="w-full rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-3 py-2 font-mono text-xs text-[var(--ink-primary)]"
                      />
                      <div className="grid grid-cols-2 gap-2">
                        <input
                          type="text"
                          aria-label="Model name"
                          value={config.llm_model ?? ""}
                          onChange={(e) =>
                            onConfigChange((c) => ({
                              ...c,
                              llm_model: e.target.value || undefined,
                            }))
                          }
                          placeholder={
                            config.llm_provider === "gemini" ? "gemini-2.5-flash" : "gpt-4o-mini"
                          }
                          className="rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-2.5 py-2 font-mono text-xs"
                        />
                        {config.llm_provider === "openai_compatible" && (
                          <input
                            type="text"
                            aria-label="Base URL"
                            value={config.llm_base_url ?? ""}
                            onChange={(e) =>
                              onConfigChange((c) => ({
                                ...c,
                                llm_base_url: e.target.value || undefined,
                              }))
                            }
                            placeholder="http://localhost:11434/v1"
                            className="rounded-lg border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-2.5 py-2 font-mono text-xs"
                          />
                        )}
                      </div>
                    </div>
                  )}
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label
                      htmlFor="host-a-voice"
                      className="mb-1 block text-xs font-medium text-[var(--ink-muted)]"
                    >
                      {tr(`เสียง ${config.host_a_name}`, `Host A (${config.host_a_name})`)}
                    </label>
                    <select
                      id="host-a-voice"
                      value={config.host_a_voice}
                      onChange={(e) =>
                        onConfigChange((c) => ({ ...c, host_a_voice: e.target.value }))
                      }
                      className="w-full rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-2.5 py-2 text-xs text-[var(--ink-primary)]"
                    >
                      {activeVoices.map((v) => (
                        <option key={v.id} value={v.id}>
                          {v.label}
                        </option>
                      ))}
                    </select>
                  </div>
                  {config.mode === "duo" && (
                    <div>
                      <label
                        htmlFor="host-b-voice"
                        className="mb-1 block text-xs font-medium text-[var(--ink-muted)]"
                      >
                        {tr(`เสียง ${config.host_b_name}`, `Host B (${config.host_b_name})`)}
                      </label>
                      <select
                        id="host-b-voice"
                        value={config.host_b_voice}
                        onChange={(e) =>
                          onConfigChange((c) => ({ ...c, host_b_voice: e.target.value }))
                        }
                        className="w-full rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-2.5 py-2 text-xs text-[var(--ink-primary)]"
                      >
                        {activeVoices.map((v) => (
                          <option key={v.id} value={v.id}>
                            {v.label}
                          </option>
                        ))}
                      </select>
                    </div>
                  )}
                </div>

                <div>
                  <div className="flex justify-between text-xs text-[var(--ink-muted)]">
                    <label htmlFor="speaking-rate-range">{tr("ความเร็วพูด", "Speaking Rate")}</label>
                    <span className="font-medium tabular-nums text-[var(--ink-primary)]">
                      {config.speaking_rate.toFixed(2)}x
                    </span>
                  </div>
                  <input
                    id="speaking-rate-range"
                    type="range"
                    min={0.8}
                    max={1.25}
                    step={0.05}
                    value={config.speaking_rate}
                    onChange={(e) =>
                      onConfigChange((c) => ({ ...c, speaking_rate: Number(e.target.value) }))
                    }
                    className="mt-1.5 w-full accent-[var(--accent)]"
                  />
                </div>

                <div className="flex flex-wrap gap-x-5 gap-y-2 text-xs text-[var(--ink-secondary)]">
                  {(
                    [
                      ["add_intro_outro", tr("เสียงเปิด-ปิดตอน", "Intro / Outro chime")],
                      ["strip_citations", tr("ตัดอ้างอิง [1, 2]", "Strip citations [1, 2]")],
                      ["enable_ocr_fallback", tr("OCR ภาพสแกน", "OCR scanned PDFs")],
                    ] as const
                  ).map(([field, label]) => (
                    <label key={field} className="inline-flex cursor-pointer items-center gap-1.5">
                      <input
                        type="checkbox"
                        checked={config[field]}
                        onChange={(e) =>
                          onConfigChange((c) => ({ ...c, [field]: e.target.checked }))
                        }
                        className="accent-[var(--accent)]"
                      />
                      {label}
                    </label>
                  ))}
                </div>
              </div>
            )}
          </div>

          {formError && (
            <div
              role="alert"
              className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800"
            >
              {formError}
            </div>
          )}

          <button
            type="button"
            disabled={submitting || isRunning}
            onClick={onSubmit}
            className="flex min-h-[48px] w-full items-center justify-center gap-2 rounded-xl bg-[var(--accent)] px-5 py-3 text-[15px] font-semibold text-white transition hover:bg-[var(--accent-hover)] disabled:cursor-not-allowed disabled:opacity-50"
          >
            <AudioLines className="h-4 w-4" aria-hidden="true" />
            {submitting
              ? tr("กำลังส่งงาน...", "Submitting...")
              : isRunning
                ? tr("กำลังสร้างพอดแคสต์...", "Generating podcast...")
                : tr("สร้างพอดแคสต์ภาษาไทย", "Generate Thai Podcast")}
          </button>
        </div>
      </div>
    </section>
  );
}

function SegmentedPills<T extends string>({
  label,
  value,
  options,
  onChange,
}: {
  label: string;
  value: T;
  options: [T, string][];
  onChange: (next: T) => void;
}) {
  return (
    <div>
      <span className="mb-1.5 block text-xs font-medium text-[var(--ink-muted)]">{label}</span>
      <div className="flex rounded-xl bg-[var(--bg-muted)] p-1 text-xs font-medium">
        {options.map(([val, text]) => (
          <button
            key={val}
            type="button"
            aria-pressed={value === val}
            onClick={() => onChange(val)}
            className={`min-h-[34px] flex-1 rounded-lg px-2 py-1.5 transition ${
              value === val
                ? "bg-[var(--bg-surface)] font-semibold text-[var(--ink-primary)]"
                : "text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
            }`}
          >
            {text}
          </button>
        ))}
      </div>
    </div>
  );
}
