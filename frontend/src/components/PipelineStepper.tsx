import { CheckCircle2, Circle, Loader2, RotateCcw, XCircle } from "lucide-react";
import { useLang } from "../i18n";
import type { JobDetail, JobStatus } from "../types";

interface PipelineStepperProps {
  job: JobDetail;
  onRetryNew?: () => void;
}

const ORDER: Record<JobStatus, number> = {
  queued: -1,
  extracting: 0,
  cleaning: 1,
  scripting: 2,
  synthesizing: 3,
  stitching: 4,
  completed: 5,
  failed: 5,
};

export function PipelineStepper({ job, onRetryNew }: PipelineStepperProps) {
  const { tr } = useLang();
  const currentIdx = ORDER[job.status];
  const isFailed = job.status === "failed";
  const pct = Math.max(4, Math.min(100, job.progress));

  const steps: { key: JobStatus; label: string; detail: string }[] = [
    { key: "extracting", label: tr("ดึงข้อความ", "Extract"), detail: tr("อ่าน PDF / OCR", "PDF / OCR") },
    { key: "cleaning", label: tr("เตรียมคำอ่าน", "Normalize"), detail: tr("ซ่อมสระและตัวเลข", "Thai NLP") },
    { key: "scripting", label: tr("เขียนสคริปต์", "Script"), detail: tr("จัดบทพูด", "Dialogue / Quiz") },
    { key: "synthesizing", label: tr("สังเคราะห์เสียง", "Synthesize"), detail: "Neural TTS" },
    { key: "stitching", label: tr("มาสเตอร์เสียง", "Master"), detail: "FFmpeg -16 LUFS" },
  ];

  return (
    <div className="rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-6 sm:p-7">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold tracking-[-0.015em] text-[var(--ink-primary)]">
            {job.title}
          </h2>
          <p className="mt-1 text-sm text-[var(--ink-secondary)]">
            {isFailed
              ? tr("เกิดข้อผิดพลาดระหว่างสร้างพอดแคสต์", "Podcast generation failed")
              : job.stage_message || tr("กำลังเตรียมคิวประมวลผล...", "Queued for processing...")}
          </p>
        </div>
        <span
          className={`rounded-full px-3.5 py-1 font-mono text-sm font-semibold tabular-nums ${
            isFailed
              ? "bg-rose-50 text-rose-700"
              : "bg-[var(--accent-soft)] text-[var(--accent)]"
          }`}
        >
          {isFailed ? tr("ไม่สำเร็จ", "Failed") : `${job.progress}%`}
        </span>
      </div>

      <div
        role="progressbar"
        aria-label={tr("ความคืบหน้าการสร้างพอดแคสต์", "Podcast generation progress")}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={job.progress}
        className="mt-5 h-2 w-full overflow-hidden rounded-full bg-[var(--bg-muted)]"
      >
        <div
          className={`h-full rounded-full transition-all duration-300 ${
            isFailed ? "bg-rose-600" : "bg-[var(--accent)]"
          }`}
          style={{ width: `${pct}%` }}
        />
      </div>

      {job.error && (
        <div
          role="alert"
          className="mt-4 flex flex-wrap items-start justify-between gap-3 rounded-xl border border-rose-200 bg-rose-50 p-4"
        >
          <p className="font-mono text-xs leading-relaxed text-rose-800">{job.error}</p>
          {onRetryNew && (
            <button
              type="button"
              onClick={onRetryNew}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-full bg-rose-700 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-rose-800"
            >
              <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
              {tr("กลับไปลองใหม่", "Try Again")}
            </button>
          )}
        </div>
      )}

      <ol className="mt-6 grid gap-2.5 sm:grid-cols-5">
        {steps.map((step, idx) => {
          const isDone = !isFailed && currentIdx > idx;
          const isActive = !isFailed && currentIdx === idx;
          const isErrorHere = isFailed && currentIdx === idx;
          return (
            <li
              key={step.key}
              className={`rounded-xl border p-3.5 transition ${
                isErrorHere
                  ? "border-rose-300 bg-rose-50"
                  : isActive
                    ? "border-[var(--accent)] bg-[var(--accent-soft)]"
                    : isDone
                      ? "border-[#CBE5DC] bg-[var(--host-a-soft)]"
                      : "border-[var(--border-hairline)] bg-[var(--bg-subtle)]"
              }`}
            >
              <div className="mb-1.5 flex items-center gap-2">
                {isErrorHere ? (
                  <XCircle className="h-4 w-4 shrink-0 text-rose-600" aria-hidden="true" />
                ) : isDone ? (
                  <CheckCircle2
                    className="h-4 w-4 shrink-0 text-[var(--host-a)]"
                    aria-hidden="true"
                  />
                ) : isActive ? (
                  <Loader2
                    className="h-4 w-4 shrink-0 animate-spin text-[var(--accent)]"
                    aria-hidden="true"
                  />
                ) : (
                  <Circle
                    className="h-4 w-4 shrink-0 text-[var(--border-strong)]"
                    aria-hidden="true"
                  />
                )}
                <span className="text-sm font-semibold text-[var(--ink-primary)]">
                  {step.label}
                </span>
              </div>
              <div className="text-xs text-[var(--ink-muted)]">{step.detail}</div>
            </li>
          );
        })}
      </ol>
    </div>
  );
}
