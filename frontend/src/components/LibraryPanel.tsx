import { Clock, Download, FileAudio, Play, Trash2 } from "lucide-react";
import type { JobSummary } from "../types";
import { formatRelativeDate, formatTime } from "../utils";

interface LibraryPanelProps {
  jobs: JobSummary[];
  activeJobId: string | null;
  onSelectJob: (jobId: string) => void;
  onDeleteJob: (jobId: string) => void;
}

export function LibraryPanel({
  jobs,
  activeJobId,
  onSelectJob,
  onDeleteJob,
}: LibraryPanelProps) {
  if (jobs.length === 0) {
    return (
      <div className="rounded-2xl border border-dashed border-zinc-800 bg-[#14161D]/60 p-10 text-center">
        <FileAudio className="mx-auto h-10 w-10 text-zinc-600" />
        <h3 className="mt-3 text-sm font-medium text-zinc-200">ยังไม่มีพอดแคสต์ในคลัง</h3>
        <p className="mt-1 text-xs text-zinc-400">
          ลองอัปโหลดไฟล์ PDF หรือกดโหลดตัวอย่างบทความในหน้า Studio เพื่อสร้างตอนแรกได้เลย
        </p>
      </div>
    );
  }

  return (
    <div className="grid gap-3 md:grid-cols-2">
      {jobs.map((job) => {
        const isSelected = job.id === activeJobId;
        const badgeClass =
          job.status === "completed"
            ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
            : job.status === "failed"
              ? "border-rose-500/30 bg-rose-500/10 text-rose-300"
              : "border-amber-500/30 bg-amber-500/10 text-amber-300";

        return (
          <div
            key={job.id}
            className={`rounded-2xl border p-4 transition ${
              isSelected
                ? "border-amber-400/60 bg-amber-500/[0.06]"
                : "border-zinc-800 bg-[#14161D] hover:border-zinc-700"
            }`}
          >
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="flex items-center gap-1.5 text-[11px]">
                  <span className={`rounded-full border px-2 py-0.5 font-mono ${badgeClass}`}>
                    {job.status}
                  </span>
                  <span className="rounded-full bg-zinc-800 px-2 py-0.5 text-zinc-400">
                    {job.mode === "solo" ? "Solo" : "2-Host"}
                  </span>
                  <span className="rounded-full bg-zinc-800/70 px-2 py-0.5 font-mono uppercase text-zinc-500">
                    {job.source_type}
                  </span>
                </div>
                <h3 className="mt-2 truncate text-sm font-semibold text-zinc-100">{job.title}</h3>
                <p className="mt-0.5 truncate text-xs text-zinc-400">{job.source_name}</p>
              </div>

              <button
                type="button"
                onClick={() => onDeleteJob(job.id)}
                className="rounded-lg p-1.5 text-zinc-500 transition hover:bg-rose-500/10 hover:text-rose-400"
                title="ลบตอนนี้"
                aria-label="ลบตอนพอดแคสต์"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </div>

            <div className="mt-3 flex items-center justify-between border-t border-zinc-800/80 pt-3">
              <div className="flex items-center gap-3 font-mono text-[11px] text-zinc-400">
                <span className="inline-flex items-center gap-1">
                  <Clock className="h-3.5 w-3.5" />
                  {formatTime(job.audio_duration_sec)}
                </span>
                <span>{formatRelativeDate(job.created_at)}</span>
              </div>

              <div className="flex items-center gap-1.5">
                {job.audio_url && (
                  <a
                    href={`/api/jobs/${job.id}/audio?download=true`}
                    download={`podcast-${job.id}.mp3`}
                    className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-800/70 px-2.5 py-1 text-xs text-zinc-200 hover:border-zinc-600"
                  >
                    <Download className="h-3.5 w-3.5" />
                    MP3
                  </a>
                )}
                <button
                  type="button"
                  onClick={() => onSelectJob(job.id)}
                  className="inline-flex items-center gap-1 rounded-lg bg-amber-500 px-3 py-1 text-xs font-semibold text-zinc-950 transition hover:bg-amber-400"
                >
                  <Play className="h-3.5 w-3.5 fill-current" />
                  เปิดฟัง
                </button>
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
}
