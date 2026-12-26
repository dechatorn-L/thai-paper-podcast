import { useEffect, useState } from "react";
import {
  ArrowRight,
  BookMarked,
  ChevronDown,
  ChevronUp,
  Plus,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Trash2,
  Volume2,
} from "lucide-react";
import {
  createPronunciation,
  deletePronunciation,
  fetchPronunciations,
  previewPreprocess,
} from "../api";
import { useLang } from "../i18n";
import type { PreprocessResult, PronunciationRule, TextChunk } from "../types";

interface PreprocessInspectorProps {
  /** When provided, displays static chunks from an existing job; otherwise acts as live playground. */
  jobChunks?: TextChunk[];
  jobSummary?: Record<string, number>;
  initialText?: string;
}

const DEFAULT_DEMO_SNIPPET =
  "โมเดล VoxCPM2 เวอร์ชัน 2.1 เร็วขึ้น 5.3x ลดต้นทุนจาก ฿1,500 เหลือ $12.50 [1, 2]";

const QUICK_STARTER_RULES: { term: string; reading: string }[] = [
  { term: "VoxCPM2", reading: "ว็อกซ์ซีพีเอ็มทู" },
  { term: "PyMuPDF", reading: "ไพมิวพีดีเอฟ" },
  { term: "LLM", reading: "แอลแอลเอ็ม" },
];

export function PreprocessInspector({
  jobChunks,
  jobSummary,
  initialText,
}: PreprocessInspectorProps) {
  const { tr } = useLang();
  const isJobMode = Boolean(jobChunks);
  const [text, setText] = useState(initialText || DEFAULT_DEMO_SNIPPET);
  const [maxChunkChars, setMaxChunkChars] = useState(140);
  const [stripCitations, setStripCitations] = useState(true);
  const [showTechnicalDetails, setShowTechnicalDetails] = useState(false);
  const [result, setResult] = useState<PreprocessResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [rules, setRules] = useState<PronunciationRule[]>([]);
  const [termInput, setTermInput] = useState("");
  const [readingInput, setReadingInput] = useState("");
  const [dictVersion, setDictVersion] = useState(0);

  useEffect(() => {
    if (isJobMode) return;
    void fetchPronunciations()
      .then(setRules)
      .catch(() => undefined);
  }, [isJobMode]);

  useEffect(() => {
    if (isJobMode) return;
    if (!text.trim()) {
      setResult(null);
      return;
    }
    const timer = window.setTimeout(async () => {
      setLoading(true);
      setError(null);
      try {
        const res = await previewPreprocess(text, maxChunkChars, stripCitations);
        setResult(res);
      } catch (err) {
        setError(
          err instanceof Error
            ? err.message
            : tr("ทดสอบการแปลงข้อความไม่สำเร็จ", "Could not preview pronunciation"),
        );
      } finally {
        setLoading(false);
      }
    }, 260);
    return () => window.clearTimeout(timer);
  }, [isJobMode, text, maxChunkChars, stripCitations, dictVersion]);

  const saveRule = async (term: string, reading: string) => {
    const t = term.trim();
    const r = reading.trim();
    if (!t || !r) return;
    try {
      const saved = await createPronunciation(t, r);
      setRules((prev) => [saved, ...prev.filter((item) => item.id !== saved.id)]);
      setDictVersion((v) => v + 1);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : tr("บันทึกคำอ่านไม่สำเร็จ", "Could not save pronunciation rule"),
      );
    }
  };

  const handleAddRule = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!termInput.trim() || !readingInput.trim()) return;
    await saveRule(termInput, readingInput);
    setTermInput("");
    setReadingInput("");
  };

  const handleDeleteRule = async (id: string) => {
    try {
      await deletePronunciation(id);
      setRules((prev) => prev.filter((item) => item.id !== id));
      setDictVersion((v) => v + 1);
    } catch {
      // ignore
    }
  };

  const chunks = isJobMode ? jobChunks ?? [] : result?.chunks ?? [];
  const stats = isJobMode ? jobSummary : result?.stats;
  const allProtectedSpans = Array.from(
    new Set(chunks.flatMap((c) => c.protected_spans)),
  );

  // Job inspection mode (inside ListeningStage -> Thai Chunks tab)
  if (isJobMode) {
    return (
      <div className="space-y-4">
        {stats && <ChunkStatsStrip stats={stats} chunkCount={chunks.length} />}
        <ChunkCardsList chunks={chunks} />
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-[760px] space-y-6">
      {/* CARD 1: Custom Pronunciation Dictionary — primary simple action */}
      <section className="rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-5 sm:p-6">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h3 className="flex items-center gap-2 text-base font-bold text-[var(--ink-primary)]">
              <BookMarked className="h-4 w-4 text-[var(--host-a)]" aria-hidden="true" />
              {tr("พจนานุกรมคำอ่านเฉพาะทาง", "Custom Pronunciation Dictionary")}
            </h3>
            <p className="mt-1 text-sm text-[var(--ink-muted)]">
              {tr(
                "สอนให้ AI อ่านชื่อโมเดล ตัวย่อ หรือศัพท์เฉพาะตามที่คุณต้องการ (ใช้กับทุกตอนอัตโนมัติ)",
                "Teach the AI how to pronounce specific acronyms, model names, or jargon across all episodes.",
              )}
            </p>
          </div>
          {rules.length > 0 && (
            <span className="shrink-0 rounded-full bg-[var(--host-a-soft)] px-2.5 py-0.5 text-xs font-semibold tabular-nums text-[var(--host-a)]">
              {tr(`${rules.length} คำ`, `${rules.length} saved`)}
            </span>
          )}
        </div>

        <form onSubmit={(e) => void handleAddRule(e)} className="mt-4 flex flex-col gap-2 sm:flex-row sm:items-center">
          <input
            type="text"
            aria-label={tr("คำในเอกสาร", "Original term")}
            value={termInput}
            onChange={(e) => setTermInput(e.target.value)}
            placeholder={tr("คำในเอกสาร เช่น VoxCPM2", "Original term, e.g. VoxCPM2")}
            className="flex-1 rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3.5 py-2.5 text-sm text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)] focus:border-[var(--ink-primary)] focus:bg-[var(--bg-surface)]"
          />
          <ArrowRight
            className="hidden h-4 w-4 shrink-0 text-[var(--ink-muted)] sm:block"
            aria-hidden="true"
          />
          <input
            type="text"
            aria-label={tr("ให้อ่านออกเสียงว่า", "Pronounce as")}
            value={readingInput}
            onChange={(e) => setReadingInput(e.target.value)}
            placeholder={tr("ให้อ่านว่า เช่น ว็อกซ์ซีพีเอ็มทู", "Read as, e.g. ว็อกซ์ซีพีเอ็มทู")}
            className="flex-1 rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3.5 py-2.5 text-sm text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)] focus:border-[var(--ink-primary)] focus:bg-[var(--bg-surface)]"
          />
          <button
            type="submit"
            disabled={!termInput.trim() || !readingInput.trim()}
            className="inline-flex min-h-[42px] shrink-0 items-center justify-center gap-1.5 rounded-xl bg-[var(--bg-deck)] px-4 py-2 text-sm font-semibold text-white transition hover:bg-[var(--host-a)] disabled:cursor-not-allowed disabled:opacity-40"
          >
            <Plus className="h-4 w-4" aria-hidden="true" />
            {tr("เพิ่มคำ", "Add")}
          </button>
        </form>

        {/* Saved rules OR clickable 1-click starter examples */}
        {rules.length > 0 ? (
          <div className="mt-4 flex flex-wrap gap-2">
            {rules.map((rule) => (
              <div
                key={rule.id}
                className="inline-flex items-center gap-2 rounded-full border border-[#CBE5DC] bg-[var(--host-a-soft)] px-3 py-1.5 text-sm"
              >
                <span className="font-mono text-xs font-semibold text-[var(--ink-primary)]">
                  {rule.term}
                </span>
                <span className="text-[var(--ink-muted)]" aria-hidden="true">
                  →
                </span>
                <span className="text-[var(--host-a)]">{rule.reading}</span>
                <button
                  type="button"
                  onClick={() => void handleDeleteRule(rule.id)}
                  className="rounded-full p-0.5 text-[var(--ink-muted)] hover:text-rose-700"
                  aria-label={tr(`ลบคำอ่าน ${rule.term}`, `Delete rule ${rule.term}`)}
                >
                  <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                </button>
              </div>
            ))}
          </div>
        ) : (
          <div className="mt-4 flex flex-wrap items-center gap-2">
            <span className="text-xs text-[var(--ink-muted)]">
              {tr("คลิกเพื่อลองเพิ่มตัวอย่าง:", "Try adding an example:")}
            </span>
            {QUICK_STARTER_RULES.map((starter) => (
              <button
                key={starter.term}
                type="button"
                onClick={() => void saveRule(starter.term, starter.reading)}
                className="inline-flex items-center gap-1 rounded-full border border-[var(--border-hairline)] bg-[var(--bg-subtle)] px-3 py-1 text-xs text-[var(--ink-secondary)] transition hover:border-[var(--host-a)] hover:text-[var(--host-a)]"
              >
                <Plus className="h-3 w-3" aria-hidden="true" />
                <span className="font-mono">{starter.term}</span> → {starter.reading}
              </button>
            ))}
          </div>
        )}
      </section>

      {/* CARD 2: Simple Before -> After Pronunciation Preview */}
      <section className="rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-5 sm:p-6">
        <div className="flex items-center justify-between gap-2">
          <div>
            <h3 className="flex items-center gap-2 text-base font-bold text-[var(--ink-primary)]">
              <Volume2 className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
              {tr("ลองทดสอบว่า AI จะอ่านประโยคนี้ยังไง", "Test How the AI Will Read Your Text")}
            </h3>
            <p className="mt-1 text-sm text-[var(--ink-muted)]">
              {tr(
                "พิมพ์ข้อความที่มีตัวเลข สูตร วงเล็บ หรือคำในพจนานุกรมด้านบนเพื่อดูคำอ่านทันที",
                "Type text with numbers, symbols, or dictionary terms to preview the spoken Thai output.",
              )}
            </p>
          </div>
          {loading && (
            <span className="text-xs font-medium text-[var(--accent)]">
              {tr("กำลังแปลง...", "Updating...")}
            </span>
          )}
        </div>

        <textarea
          aria-label={tr("ข้อความสำหรับทดสอบคำอ่าน", "Text to preview pronunciation")}
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={3}
          placeholder={tr("พิมพ์หรือวางประโยคที่อยากทดสอบ...", "Type or paste a sentence to test...")}
          className="mt-4 w-full rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] p-3.5 text-[15px] leading-[1.75] text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)] focus:border-[var(--ink-primary)] focus:bg-[var(--bg-surface)]"
        />

        {error && (
          <p role="alert" className="mt-2.5 text-sm text-rose-700">
            {error}
          </p>
        )}

        {/* Clear Single Spoken Output Box */}
        {result && (
          <div className="mt-4 rounded-xl border border-[#F0D5CA] bg-[var(--accent-soft)] p-4">
            <div className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold text-[var(--accent)]">
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              {tr("คำที่ AI จะอ่านออกเสียง", "Spoken output sent to TTS")}
            </div>
            <p className="text-[15.5px] leading-[1.85] text-[var(--ink-primary)]">
              {result.normalized_text}
            </p>

            {allProtectedSpans.length > 0 && (
              <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-[#EED2C6] pt-3">
                <span className="inline-flex items-center gap-1 text-xs font-medium text-[var(--host-a)]">
                  <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  {tr("คำที่ระบบปกป้องไม่ให้ตัดผ่า:", "Protected from splitting:")}
                </span>
                {allProtectedSpans.map((span, i) => (
                  <span
                    key={`${span}-${i}`}
                    className="rounded-full bg-[var(--bg-surface)] px-2.5 py-0.5 font-mono text-xs text-[var(--host-a)]"
                  >
                    {span}
                  </span>
                ))}
              </div>
            )}
          </div>
        )}

        {/* Collapsible Technical Details (Chunking, Slider, Stats) */}
        <div className="mt-4 rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)]">
          <button
            type="button"
            aria-expanded={showTechnicalDetails}
            onClick={() => setShowTechnicalDetails((v) => !v)}
            className="flex min-h-[42px] w-full items-center justify-between px-4 py-2 text-xs font-medium text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
          >
            <span className="flex items-center gap-2">
              <SlidersHorizontal className="h-3.5 w-3.5" aria-hidden="true" />
              {tr("ดูรายละเอียดการแบ่งประโยคและตั้งค่า (ขั้นสูง)", "Advanced chunking & pipeline details")}
            </span>
            <span className="flex items-center gap-2 text-[var(--ink-muted)]">
              {stats && (
                <span className="tabular-nums">
                  {tr(`${chunks.length} ช่วง`, `${chunks.length} chunks`)}
                </span>
              )}
              {showTechnicalDetails ? (
                <ChevronUp className="h-4 w-4" aria-hidden="true" />
              ) : (
                <ChevronDown className="h-4 w-4" aria-hidden="true" />
              )}
            </span>
          </button>

          {showTechnicalDetails && (
            <div className="space-y-4 border-t border-[var(--border-hairline)] p-4">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <label className="flex items-center gap-3 text-xs text-[var(--ink-secondary)]">
                  <span>{tr("ขนาดช่วงสูงสุด", "Max chunk size")}</span>
                  <input
                    type="range"
                    min={80}
                    max={280}
                    step={10}
                    value={maxChunkChars}
                    onChange={(e) => setMaxChunkChars(Number(e.target.value))}
                    className="accent-[var(--accent)]"
                  />
                  <span className="rounded-full bg-[var(--bg-surface)] px-2.5 py-0.5 font-mono font-semibold tabular-nums text-[var(--ink-primary)]">
                    {maxChunkChars}
                  </span>
                </label>

                <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-[var(--ink-secondary)]">
                  <input
                    type="checkbox"
                    checked={stripCitations}
                    onChange={(e) => setStripCitations(e.target.checked)}
                    className="h-4 w-4 accent-[var(--accent)]"
                  />
                  {tr("ตัดเลขอ้างอิง [1, 2]", "Strip citations [1, 2]")}
                </label>
              </div>

              {stats && <ChunkStatsStrip stats={stats} chunkCount={chunks.length} />}
              <ChunkCardsList chunks={chunks} />
            </div>
          )}
        </div>
      </section>
    </div>
  );
}

function ChunkStatsStrip({
  stats,
  chunkCount,
}: {
  stats: Record<string, number>;
  chunkCount: number;
}) {
  const { tr } = useLang();
  return (
    <div className="grid grid-cols-2 divide-y divide-[var(--border-hairline)] overflow-hidden rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] sm:grid-cols-4 sm:divide-x sm:divide-y-0">
      <StatCell label={tr("จำนวนช่วง", "Chunks")} value={String(stats.chunk_count ?? chunkCount)} />
      <StatCell
        label={tr("ช่วงที่ปกป้อง", "Protected spans")}
        value={String(stats.protected_spans_count ?? 0)}
        accent="emerald"
      />
      <StatCell
        label={tr("ความยาวเฉลี่ย", "Avg length")}
        value={`${stats.avg_chunk_chars ?? 0}`}
      />
      <StatCell
        label={tr("ความยาวสูงสุด", "Max length")}
        value={`${stats.max_chunk_chars ?? 0}`}
        accent="vermilion"
      />
    </div>
  );
}

function ChunkCardsList({ chunks }: { chunks: TextChunk[] }) {
  const { tr } = useLang();
  if (chunks.length === 0) return null;
  return (
    <div className="max-h-[420px] space-y-2.5 overflow-y-auto pr-1">
      {chunks.map((chunk) => (
        <div
          key={chunk.index}
          className="rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-4"
        >
          <div className="mb-2 flex items-center justify-between text-xs">
            <span className="font-semibold tabular-nums text-[var(--accent)]">
              {tr(`ช่วงที่ ${chunk.index + 1}`, `Chunk #${chunk.index + 1}`)}
            </span>
            <span className="tabular-nums text-[var(--ink-muted)]">
              {tr(`${chunk.char_count} ตัวอักษร`, `${chunk.char_count} chars`)}
            </span>
          </div>
          <div className="grid gap-2.5 md:grid-cols-2">
            <div className="rounded-lg bg-[var(--bg-subtle)] p-3">
              <div className="mb-1 text-[11px] font-medium text-[var(--ink-muted)]">
                {tr("ข้อความต้นฉบับ", "Cleaned source")}
              </div>
              <p className="text-sm leading-relaxed text-[var(--ink-secondary)]">{chunk.raw_text}</p>
            </div>
            <div className="rounded-lg bg-[var(--accent-soft)] p-3">
              <div className="mb-1 text-[11px] font-medium text-[var(--accent)]">
                {tr("คำอ่าน TTS", "TTS-ready")}
              </div>
              <p className="text-sm leading-relaxed text-[var(--ink-primary)]">
                {chunk.normalized_text}
              </p>
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

function StatCell({
  label,
  value,
  accent,
}: {
  label: string;
  value: string;
  accent?: "vermilion" | "emerald";
}) {
  const color =
    accent === "emerald"
      ? "text-[var(--host-a)]"
      : accent === "vermilion"
        ? "text-[var(--accent)]"
        : "text-[var(--ink-primary)]";
  return (
    <div className="px-3.5 py-2.5">
      <div className="text-[11px] font-medium text-[var(--ink-muted)]">{label}</div>
      <div className={`mt-0.5 font-mono text-base font-semibold tabular-nums ${color}`}>
        {value}
      </div>
    </div>
  );
}
