import { useEffect, useState } from "react";
import { ShieldCheck, Sparkles, SplitSquareHorizontal } from "lucide-react";
import { previewPreprocess } from "../api";
import type { PreprocessResult, TextChunk } from "../types";

interface PreprocessInspectorProps {
  /** When provided, displays static chunks from an existing job; otherwise acts as live playground. */
  jobChunks?: TextChunk[];
  jobSummary?: Record<string, number>;
  initialText?: string;
}

const DEFAULT_DEMO_SNIPPET =
  "จากการทดสอบโมเดล Student v2.1 (ขนาด 45M พารามิเตอร์) กับชุดข้อมูล 1,250 ประโยค [1, 2] " +
  "พบว่าเร็วขึ้น 5.3x ลด VRAM ลง 40%–70% ใช้เวลา 120ms บนการ์ด 16GB โดยรักษาค่า SIM >= 0.89 " +
  "และความซับซ้อน O(n log n) ต้นทุนลดจาก ฿1,500 เหลือ $12.50 ต่อเดือน (ดูเพิ่มเติมที่ พ.ศ. 2569 เดือน ม.ค. ฯลฯ)";

export function PreprocessInspector({
  jobChunks,
  jobSummary,
  initialText,
}: PreprocessInspectorProps) {
  const isJobMode = Boolean(jobChunks);
  const [text, setText] = useState(initialText || DEFAULT_DEMO_SNIPPET);
  const [maxChunkChars, setMaxChunkChars] = useState(140);
  const [stripCitations, setStripCitations] = useState(true);
  const [result, setResult] = useState<PreprocessResult | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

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
        setError(err instanceof Error ? err.message : "Preview failed");
      } finally {
        setLoading(false);
      }
    }, 280);
    return () => window.clearTimeout(timer);
  }, [isJobMode, text, maxChunkChars, stripCitations]);

  const chunks = isJobMode ? jobChunks ?? [] : result?.chunks ?? [];
  const stats = isJobMode ? jobSummary : result?.stats;

  return (
    <div className="space-y-4">
      {!isJobMode && (
        <div className="rounded-2xl border border-zinc-800 bg-[#14161D] p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="flex items-center gap-2 text-base font-semibold text-zinc-100">
                <SplitSquareHorizontal className="h-4 w-4 text-amber-400" />
                Thai TTS Preprocessor & Protected-Span Inspector
              </h2>
              <p className="mt-0.5 text-xs text-zinc-400">
                ทดลองวางข้อความภาษาไทยปนอังกฤษ ตัวเลข วงเล็บ สูตร หรือหน่วย เพื่อดูการแปลงคำอ่านและการแบ่ง Chunk แบบไม่ตัดผ่า
              </p>
            </div>
            {loading && (
              <span className="font-mono text-xs text-amber-400">กำลังประมวลผล...</span>
            )}
          </div>

          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            rows={4}
            placeholder="พิมพ์หรือวางข้อความภาษาไทยปนอังกฤษ..."
            className="mt-3 w-full rounded-xl border border-zinc-700/80 bg-[#0D0F14] p-3 text-sm leading-relaxed text-zinc-100 focus:border-amber-400 focus:outline-none"
          />

          <div className="mt-3 flex flex-wrap items-center justify-between gap-4">
            <label className="flex items-center gap-3 text-xs text-zinc-300">
              <span>ขนาด Chunk สูงสุด:</span>
              <input
                type="range"
                min={80}
                max={280}
                step={10}
                value={maxChunkChars}
                onChange={(e) => setMaxChunkChars(Number(e.target.value))}
                className="accent-amber-400"
              />
              <span className="rounded bg-zinc-800 px-2 py-0.5 font-mono text-amber-300">
                {maxChunkChars} chars
              </span>
            </label>

            <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-zinc-300">
              <input
                type="checkbox"
                checked={stripCitations}
                onChange={(e) => setStripCitations(e.target.checked)}
                className="accent-amber-400"
              />
              ตัดเลขอ้างอิงวิชาการ <code className="font-mono text-zinc-400">[1, 2]</code>
            </label>
          </div>
          {error && <p className="mt-2 text-xs text-rose-400">{error}</p>}
        </div>
      )}

      {/* Stats Summary */}
      {stats && (
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
          <StatTile label="จำนวน Chunks" value={String(stats.chunk_count ?? chunks.length)} />
          <StatTile
            label="Protected Spans"
            value={String(stats.protected_spans_count ?? 0)}
            accent="emerald"
          />
          <StatTile
            label="เฉลี่ยต่อ Chunk"
            value={`${stats.avg_chunk_chars ?? 0} chars`}
          />
          <StatTile
            label="ความยาวสูงสุด"
            value={`${stats.max_chunk_chars ?? 0} chars`}
            accent="amber"
          />
        </div>
      )}

      {/* Chunk Cards */}
      <div className="max-h-[460px] space-y-2.5 overflow-y-auto pr-1">
        {chunks.map((chunk) => (
          <div
            key={chunk.index}
            className="rounded-xl border border-zinc-800/90 bg-[#13151B] p-3.5"
          >
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <span className="font-mono text-xs font-semibold text-amber-300">
                Chunk #{chunk.index + 1}
              </span>
              <span className="font-mono text-[11px] text-zinc-400">
                {chunk.char_count} chars
              </span>
            </div>

            <div className="grid gap-2.5 md:grid-cols-2">
              <div className="rounded-lg border border-zinc-800 bg-zinc-950/60 p-2.5">
                <div className="mb-1 font-mono text-[10px] uppercase tracking-wider text-zinc-500">
                  Raw Clean Segment
                </div>
                <p className="text-xs leading-relaxed text-zinc-300">{chunk.raw_text}</p>
              </div>
              <div className="rounded-lg border border-amber-500/20 bg-amber-500/[0.04] p-2.5">
                <div className="mb-1 flex items-center gap-1 font-mono text-[10px] uppercase tracking-wider text-amber-400">
                  <Sparkles className="h-3 w-3" /> TTS-Ready Thai
                </div>
                <p className="text-xs leading-relaxed text-amber-100">{chunk.normalized_text}</p>
              </div>
            </div>

            {chunk.protected_spans.length > 0 && (
              <div className="mt-2.5 flex flex-wrap items-center gap-1.5">
                <span className="inline-flex items-center gap-1 text-[10px] text-emerald-400">
                  <ShieldCheck className="h-3 w-3" /> Protected:
                </span>
                {chunk.protected_spans.map((span, i) => (
                  <span
                    key={`${span}-${i}`}
                    className="rounded-md border border-emerald-500/25 bg-emerald-500/10 px-1.5 py-0.5 font-mono text-[10px] text-emerald-200"
                  >
                    {span}
                  </span>
                ))}
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

function StatTile({
  label,
  value,
  accent,
}: {
  label: string;
  value: string;
  accent?: "amber" | "emerald";
}) {
  const color =
    accent === "emerald"
      ? "text-emerald-300"
      : accent === "amber"
        ? "text-amber-300"
        : "text-zinc-100";
  return (
    <div className="rounded-xl border border-zinc-800 bg-[#14161D] px-3.5 py-2.5">
      <div className="text-[11px] text-zinc-400">{label}</div>
      <div className={`mt-0.5 font-mono text-base font-semibold ${color}`}>{value}</div>
    </div>
  );
}
