import { Activity, AlertTriangle, Cpu, ExternalLink, Layers, Timer } from "lucide-react";
import type { PipelineMetrics } from "../types";

interface MetricsPanelProps {
  metrics: PipelineMetrics | null;
}

const STAGE_LABELS: Record<string, string> = {
  extracting: "01 · PDF / Text Extraction",
  cleaning: "02 · Thai Clean & Protected Chunker",
  scripting: "03 · Podcast Script Generation",
  synthesizing: "04 · Neural TTS Synthesis",
  stitching: "05 · FFmpeg -16 LUFS Mastering",
};

export function MetricsPanel({ metrics }: MetricsPanelProps) {
  if (!metrics) {
    return (
      <div className="rounded-xl border border-zinc-800 bg-[#13151B] p-6 text-center text-xs text-zinc-400">
        ยังไม่มีข้อมูล Telemetry สำหรับงานนี้
      </div>
    );
  }

  const maxStageMs = Math.max(1, ...metrics.stages.map((s) => s.duration_ms));

  return (
    <div className="space-y-4">
      {metrics.llm_fallback_triggered && (
        <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
          <div>
            <strong>Graceful Degradation Active:</strong> ไม่สามารถเรียก Cloud LLM API ได้หรือไม่ได้ใส่ API Key ระบบจึงสลับมาใช้ Smart Local Extractive Script อัตโนมัติโดยงานไม่ล่ม
          </div>
        </div>
      )}

      {/* Key KPI Cards */}
      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        <MetricCard
          icon={<Timer className="h-4 w-4 text-amber-400" />}
          label="Total Latency"
          value={`${metrics.total_duration_sec.toFixed(2)}s`}
          sub={`Audio ${metrics.audio_duration_sec.toFixed(1)}s`}
        />
        <MetricCard
          icon={<Activity className="h-4 w-4 text-emerald-400" />}
          label="Real-Time Factor"
          value={`${metrics.real_time_factor.toFixed(3)}x`}
          sub={metrics.real_time_factor < 1 ? "Faster than realtime" : "Slower than realtime"}
        />
        <MetricCard
          icon={<Layers className="h-4 w-4 text-sky-400" />}
          label="Chunks / Turns"
          value={`${metrics.total_chunks} / ${metrics.total_turns}`}
          sub={`${metrics.source_chars.toLocaleString()} source chars`}
        />
        <MetricCard
          icon={<Cpu className="h-4 w-4 text-violet-400" />}
          label="Engines"
          value={metrics.tts_engine_used.toUpperCase()}
          sub={metrics.llm_used}
        />
      </div>

      {/* Stage Breakdown Bars */}
      <div className="rounded-xl border border-zinc-800 bg-[#13151B] p-4">
        <div className="mb-3 flex items-center justify-between">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-zinc-300">
            Stage-by-Stage Latency Breakdown
          </h4>
          <div className="flex items-center gap-3 text-[11px]">
            <a
              href="/metrics"
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 font-mono text-amber-300 hover:underline"
            >
              /metrics <ExternalLink className="h-3 w-3" />
            </a>
            <a
              href="/health"
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 font-mono text-zinc-400 hover:text-zinc-200 hover:underline"
            >
              /health <ExternalLink className="h-3 w-3" />
            </a>
          </div>
        </div>

        <div className="space-y-2.5">
          {metrics.stages.map((st) => {
            const pct = Math.max(4, (st.duration_ms / maxStageMs) * 100);
            return (
              <div key={st.stage}>
                <div className="mb-1 flex justify-between text-xs">
                  <span className="text-zinc-300">{STAGE_LABELS[st.stage] ?? st.stage}</span>
                  <span className="font-mono text-zinc-400">
                    {st.duration_ms >= 1000
                      ? `${(st.duration_ms / 1000).toFixed(2)}s`
                      : `${st.duration_ms.toFixed(0)}ms`}
                  </span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-zinc-800/90">
                  <div
                    className="h-full rounded-full bg-gradient-to-r from-amber-500 to-emerald-400"
                    style={{ width: `${pct}%` }}
                  />
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

function MetricCard({
  icon,
  label,
  value,
  sub,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  sub: string;
}) {
  return (
    <div className="rounded-xl border border-zinc-800 bg-[#13151B] p-3">
      <div className="flex items-center justify-between">
        <span className="text-[11px] text-zinc-400">{label}</span>
        {icon}
      </div>
      <div className="mt-1.5 font-mono text-base font-semibold text-zinc-100">{value}</div>
      <div className="mt-0.5 truncate font-mono text-[10px] text-zinc-500">{sub}</div>
    </div>
  );
}
