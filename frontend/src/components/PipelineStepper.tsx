import { CheckCircle2, CircleDashed, Loader2, XCircle } from "lucide-react";
import type { JobDetail, JobStatus } from "../types";

interface PipelineStepperProps {
  job: JobDetail;
}

const STEPS: { key: JobStatus; label: string; detail: string }[] = [
  { key: "extracting", label: "ดึงข้อความเอกสาร", detail: "PyMuPDF / Text Ingestion" },
  { key: "cleaning", label: "เตรียมคำอ่านภาษาไทย", detail: "Protected-Span & Chunker" },
  { key: "scripting", label: "สร้างสคริปต์พอดแคสต์", detail: "LLM / Smart Extractive" },
  { key: "synthesizing", label: "สังเคราะห์เสียงไทย", detail: "Neural TTS Worker" },
  { key: "stitching", label: "รวมเสียงและปรับระดับดัง", detail: "FFmpeg -16 LUFS Master" },
];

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

export function PipelineStepper({ job }: PipelineStepperProps) {
  const currentIdx = ORDER[job.status];
  const isFailed = job.status === "failed";

  return (
    <div className="rounded-2xl border border-zinc-800 bg-[#14161D] p-6">
      <div className="flex items-center justify-between gap-3">
        <div>
          <span className="font-mono text-[11px] uppercase tracking-wider text-amber-400">
            Async Audio Pipeline · Job #{job.id}
          </span>
          <h3 className="mt-1 text-base font-semibold text-zinc-100">{job.title}</h3>
        </div>
        <span className="rounded-full border border-zinc-700 bg-zinc-800/80 px-3 py-1 font-mono text-xs text-amber-300">
          {job.progress}%
        </span>
      </div>

      {/* Smooth Progress Bar */}
      <div className="mt-4 h-2 w-full overflow-hidden rounded-full bg-zinc-800">
        <div
          className={`h-full rounded-full transition-all duration-300 ${
            isFailed
              ? "bg-rose-500"
              : "bg-gradient-to-r from-amber-500 via-amber-400 to-emerald-400"
          }`}
          style={{ width: `${Math.max(4, job.progress)}%` }}
        />
      </div>

      <p className={`mt-2.5 text-sm ${isFailed ? "text-rose-300" : "text-zinc-300"}`}>
        {job.stage_message || "กำลังเตรียมงาน..."}
      </p>

      {job.error && (
        <div className="mt-3 rounded-xl border border-rose-500/30 bg-rose-500/10 p-3 font-mono text-xs text-rose-200">
          {job.error}
        </div>
      )}

      {/* 5 Stages Grid */}
      <div className="mt-5 grid gap-2.5 sm:grid-cols-5">
        {STEPS.map((step, idx) => {
          const isDone = !isFailed && currentIdx > idx;
          const isActive = !isFailed && currentIdx === idx;
          return (
            <div
              key={step.key}
              className={`rounded-xl border p-3 transition ${
                isActive
                  ? "border-amber-400/50 bg-amber-500/10"
                  : isDone
                    ? "border-emerald-500/30 bg-emerald-500/5"
                    : "border-zinc-800/90 bg-zinc-900/40"
              }`}
            >
              <div className="mb-1.5 flex items-center gap-1.5">
                {isFailed && currentIdx === idx ? (
                  <XCircle className="h-4 w-4 text-rose-400" />
                ) : isDone ? (
                  <CheckCircle2 className="h-4 w-4 text-emerald-400" />
                ) : isActive ? (
                  <Loader2 className="h-4 w-4 animate-spin text-amber-400" />
                ) : (
                  <CircleDashed className="h-4 w-4 text-zinc-600" />
                )}
                <span className="font-mono text-[10px] text-zinc-400">0{idx + 1}</span>
              </div>
              <div className="text-xs font-medium text-zinc-100">{step.label}</div>
              <div className="mt-0.5 text-[11px] text-zinc-500">{step.detail}</div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
