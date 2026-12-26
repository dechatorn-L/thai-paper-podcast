import { Activity, AlertTriangle, Cpu, ExternalLink, Layers, Timer } from "lucide-react";
import { useLang } from "../i18n";
import type { PipelineMetrics } from "../types";

interface MetricsPanelProps {
  metrics: PipelineMetrics | null;
}

export function MetricsPanel({ metrics }: MetricsPanelProps) {
  const { tr } = useLang();

  if (!metrics) {
    return (
      <div className="rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] p-6 text-center text-sm text-[var(--ink-muted)]">
        {tr("ยังไม่มีข้อมูลสถิติการผลิตสำหรับงานนี้", "No telemetry available for this job.")}
      </div>
    );
  }

  const stageLabels: Record<string, string> = {
    extracting: tr("ดึงข้อความจากเอกสาร (PDF / OCR)", "Document Extraction (PDF / OCR)"),
    cleaning: tr("ทำความสะอาดและเตรียมคำอ่านไทย", "Thai NLP & Normalization"),
    scripting: tr("สร้างสคริปต์และคำถามทบทวน", "Script & Active Recall Generation"),
    synthesizing: tr("สังเคราะห์เสียงอ่าน Neural TTS", "Neural TTS Synthesis"),
    stitching: tr("ตัดต่อและมาสเตอร์เสียง (-16 LUFS)", "FFmpeg Mastering (-16 LUFS)"),
  };

  const maxStageMs = Math.max(1, ...metrics.stages.map((s) => s.duration_ms));

  return (
    <div className="space-y-4">
      {metrics.llm_fallback_triggered && (
        <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-sm text-amber-950">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" aria-hidden="true" />
          <div>
            <strong>{tr("ใช้โหมดสรุปในเครื่องอัตโนมัติ:", "Local Fallback Active:")}</strong>{" "}
            {tr(
              "ระบบสลับมาใช้ Smart Local Extractive เนื่องจากไม่ได้ใส่ API Key หรือ Cloud API ไม่ตอบสนอง",
              "Fell back to Smart Local Extractive because no API key was supplied or the cloud API failed.",
            )}
          </div>
        </div>
      )}

      {metrics.tts_fallback_triggered && (
        <div className="flex items-start gap-3 rounded-xl border border-sky-200 bg-sky-50 p-3.5 text-sm text-sky-950">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-sky-700" aria-hidden="true" />
          <div>
            <strong>{tr("สลับระบบเสียงสำรองอัตโนมัติ:", "TTS Auto-Failover:")}</strong>{" "}
            <code className="font-mono text-xs">{metrics.tts_engine_used.toUpperCase()}</code>
          </div>
        </div>
      )}

      {/* Unified KPI Strip */}
      <div className="grid grid-cols-2 divide-y divide-[var(--border-hairline)] overflow-hidden rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] sm:grid-cols-4 sm:divide-x sm:divide-y-0">
        <MetricCell
          icon={<Timer className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />}
          label={tr("เวลารวมที่ใช้", "Total Latency")}
          value={`${metrics.total_duration_sec.toFixed(2)}s`}
          sub={tr(
            `ความยาวเสียง ${metrics.audio_duration_sec.toFixed(1)}s`,
            `Audio ${metrics.audio_duration_sec.toFixed(1)}s`,
          )}
        />
        <MetricCell
          icon={<Activity className="h-4 w-4 text-[var(--host-a)]" aria-hidden="true" />}
          label="Real-Time Factor"
          value={`${metrics.real_time_factor.toFixed(3)}x`}
          sub={
            metrics.real_time_factor < 1
              ? tr("เร็วกว่าเวลาจริง", "Faster than realtime")
              : tr("ช้ากว่าเวลาจริง", "Slower than realtime")
          }
        />
        <MetricCell
          icon={<Layers className="h-4 w-4 text-[var(--host-b)]" aria-hidden="true" />}
          label={tr("ช่วงข้อความ / บทพูด", "Chunks / Turns")}
          value={`${metrics.total_chunks} / ${metrics.total_turns}`}
          sub={tr(
            `${metrics.source_documents_count ?? 1} เอกสาร · OCR ${metrics.ocr_pages_count ?? 0} หน้า`,
            `${metrics.source_documents_count ?? 1} doc(s) · OCR ${metrics.ocr_pages_count ?? 0}p`,
          )}
        />
        <MetricCell
          icon={<Cpu className="h-4 w-4 text-[var(--recall)]" aria-hidden="true" />}
          label={tr("เอ็นจินที่ใช้", "Engines")}
          value={metrics.tts_engine_used.toUpperCase()}
          sub={metrics.llm_used}
        />
      </div>

      {/* Stage Breakdown Bars */}
      <div className="rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-subtle)] p-5">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <h4 className="text-sm font-semibold text-[var(--ink-primary)]">
            {tr("ระยะเวลาประมวลผลแต่ละขั้นตอน", "Stage-by-Stage Latency")}
          </h4>
          <div className="flex items-center gap-3 text-xs">
            <a
              href="/metrics"
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 font-mono font-medium text-[var(--accent)] hover:underline"
            >
              /metrics <ExternalLink className="h-3 w-3" aria-hidden="true" />
            </a>
            <a
              href="/health"
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 font-mono text-[var(--ink-secondary)] hover:text-[var(--ink-primary)] hover:underline"
            >
              /health <ExternalLink className="h-3 w-3" aria-hidden="true" />
            </a>
          </div>
        </div>

        <div className="space-y-3.5">
          {metrics.stages.map((st) => {
            const pct = Math.max(4, (st.duration_ms / maxStageMs) * 100);
            return (
              <div key={st.stage}>
                <div className="mb-1 flex justify-between gap-2 text-sm">
                  <span className="text-[var(--ink-primary)]">
                    {stageLabels[st.stage] ?? st.stage}
                  </span>
                  <span className="shrink-0 font-mono text-xs font-medium tabular-nums text-[var(--ink-secondary)]">
                    {st.duration_ms >= 1000
                      ? `${(st.duration_ms / 1000).toFixed(2)}s`
                      : `${st.duration_ms.toFixed(0)}ms`}
                  </span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-[var(--bg-muted)]">
                  <div
                    className="h-full rounded-full bg-[var(--bg-deck)]"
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

function MetricCell({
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
    <div className="p-3.5">
      <div className="flex items-center justify-between gap-1">
        <span className="text-xs font-medium text-[var(--ink-muted)]">{label}</span>
        {icon}
      </div>
      <div className="mt-1.5 font-mono text-lg font-semibold tabular-nums text-[var(--ink-primary)]">
        {value}
      </div>
      <div className="mt-0.5 truncate text-xs text-[var(--ink-secondary)]">{sub}</div>
    </div>
  );
}
