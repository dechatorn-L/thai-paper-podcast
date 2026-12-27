import { useState } from "react";
import {
  Check,
  Clock,
  Copy,
  Download,
  ExternalLink,
  FileAudio,
  Play,
  Rss,
  Search,
  Trash2,
} from "lucide-react";
import { useLang } from "../i18n";
import type { JobStatus, JobSummary, RssFeedInfo } from "../types";
import { formatRelativeDate, formatTime } from "../utils";

interface LibraryPanelProps {
  jobs: JobSummary[];
  activeJobId: string | null;
  rssInfo?: RssFeedInfo | null;
  onSelectJob: (jobId: string) => void;
  onDeleteJob: (jobId: string) => void;
}

export function LibraryPanel({
  jobs,
  activeJobId,
  rssInfo,
  onSelectJob,
  onDeleteJob,
}: LibraryPanelProps) {
  const { tr } = useLang();
  const [copiedRss, setCopiedRss] = useState(false);
  const [query, setQuery] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);

  const feedUrl = rssInfo?.feed_url ?? `${window.location.origin}/api/rss.xml`;

  const handleCopyRss = async () => {
    try {
      await navigator.clipboard.writeText(feedUrl);
      setCopiedRss(true);
      window.setTimeout(() => setCopiedRss(false), 1800);
    } catch {
      // ignore clipboard restrictions
    }
  };

  const badgeMeta = (status: JobStatus): { label: string; className: string } => {
    if (status === "completed") {
      return {
        label: tr("พร้อมฟัง", "Ready"),
        className: "bg-[var(--host-a-soft)] text-[var(--host-a)]",
      };
    }
    if (status === "failed") {
      return {
        label: tr("ผิดพลาด", "Failed"),
        className: "bg-rose-50 text-rose-700",
      };
    }
    return {
      label: tr("กำลังสร้าง", "Running"),
      className: "bg-[var(--accent-soft)] text-[var(--accent)]",
    };
  };

  const normalizedQuery = query.trim().toLowerCase();
  const filteredJobs = normalizedQuery
    ? jobs.filter(
        (j) =>
          j.title.toLowerCase().includes(normalizedQuery) ||
          j.source_name.toLowerCase().includes(normalizedQuery),
      )
    : jobs;

  return (
    <div className="space-y-5">
      {/* Private Podcast RSS Feed Strip */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl bg-[var(--bg-deck)] p-5 text-[#F6F4EF] shadow-[0_16px_40px_-24px_rgba(25,24,22,0.5)]">
        <div className="flex items-start gap-3.5">
          <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-[#E85D35]/20 text-[#FFA084]">
            <Rss className="h-5 w-5" aria-hidden="true" />
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h3 className="text-base font-bold text-white">Private Podcast RSS Feed</h3>
              {rssInfo?.private_token_enabled && (
                <span className="rounded-full bg-[#16654E]/35 px-2.5 py-0.5 text-[11px] font-medium text-[#A8E6CF]">
                  {tr("ป้องกันด้วย Token", "Token Protected")}
                </span>
              )}
            </div>
            <p className="mt-0.5 text-xs text-[#C4BDB3]">
              {tr(
                "นำลิงก์ไปเพิ่มใน Apple Podcasts หรือ Pocket Casts เพื่อฟังบนมือถือ",
                "Add this link to Apple Podcasts or Pocket Casts to listen on mobile.",
              )}
            </p>
            <p className="mt-1.5 break-all font-mono text-xs text-[#EAE5DC]">{feedUrl}</p>
            {rssInfo?.private_token_enabled && (
              <p className="mt-1.5 text-xs text-[#C4BDB3]">
                {tr(
                  "แทน YOUR_TOKEN ในลิงก์ด้วยค่า RSS_FEED_TOKEN ที่ตั้งไว้บนเซิร์ฟเวอร์",
                  "Replace YOUR_TOKEN in the link with the RSS_FEED_TOKEN set on the server.",
                )}
              </p>
            )}
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void handleCopyRss()}
            className="inline-flex min-h-[40px] items-center gap-1.5 rounded-full bg-[#F6F4EF] px-4 py-2 text-xs font-semibold text-[var(--bg-deck)] transition hover:bg-white"
          >
            {copiedRss ? (
              <Check className="h-3.5 w-3.5" aria-hidden="true" />
            ) : (
              <Copy className="h-3.5 w-3.5" aria-hidden="true" />
            )}
            <span aria-live="polite">
              {copiedRss ? tr("คัดลอกแล้ว", "Copied") : tr("คัดลอกลิงก์ RSS", "Copy RSS URL")}
            </span>
          </button>
          {!rssInfo?.private_token_enabled && (
            <a
              href={feedUrl}
              target="_blank"
              rel="noreferrer"
              className="inline-flex min-h-[40px] items-center gap-1 rounded-full bg-white/10 px-3.5 py-2 text-xs font-medium text-[#F6F4EF] transition hover:bg-white/18"
            >
              XML <ExternalLink className="h-3 w-3" aria-hidden="true" />
            </a>
          )}
        </div>
      </div>

      {/* Search Bar */}
      {jobs.length > 3 && (
        <div className="relative max-w-md">
          <Search
            className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-[var(--ink-muted)]"
            aria-hidden="true"
          />
          <input
            type="search"
            aria-label={tr("ค้นหาตอนพอดแคสต์ในคลัง", "Search episodes")}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={tr("ค้นหาชื่อตอนหรือไฟล์ต้นฉบับ...", "Search episodes or source files...")}
            className="w-full rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] py-2.5 pl-10 pr-4 text-sm text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)] focus:border-[var(--ink-primary)]"
          />
        </div>
      )}

      {jobs.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-[var(--border-strong)] bg-[var(--bg-surface)] p-12 text-center">
          <FileAudio className="mx-auto h-10 w-10 text-[var(--ink-muted)]" aria-hidden="true" />
          <h3 className="mt-3 text-base font-bold text-[var(--ink-primary)]">
            {tr("ยังไม่มีพอดแคสต์ในคลัง", "No episodes yet")}
          </h3>
          <p className="mt-1 text-sm text-[var(--ink-muted)]">
            {tr(
              "สร้างตอนแรกในหน้า Podcast Studio เพื่อเริ่มสะสมคลังเสียง",
              "Create your first episode in Podcast Studio to build your library.",
            )}
          </p>
        </div>
      ) : filteredJobs.length === 0 ? (
        <div className="rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-8 text-center text-sm text-[var(--ink-secondary)]">
          {tr(`ไม่พบตอนที่ตรงกับ “${query}”`, `No episodes match “${query}”.`)}
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {filteredJobs.map((job) => {
            const isSelected = job.id === activeJobId;
            const isConfirmingDelete = confirmDeleteId === job.id;
            const badge = badgeMeta(job.status);

            return (
              <div
                key={job.id}
                className={`rounded-2xl border p-5 transition ${
                  isSelected
                    ? "border-[var(--accent)] bg-[var(--accent-soft)]"
                    : "border-[var(--border-hairline)] bg-[var(--bg-surface)] hover:border-[var(--border-strong)]"
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex flex-wrap items-center gap-1.5 text-xs">
                      <span className={`rounded-full px-2.5 py-0.5 font-semibold ${badge.className}`}>
                        {badge.label}
                      </span>
                      <span className="rounded-full bg-[var(--bg-muted)] px-2.5 py-0.5 text-[var(--ink-secondary)]">
                        {job.mode === "solo" ? tr("คนเดียว", "Solo") : tr("2 พิธีกร", "2 Hosts")}
                      </span>
                      <span className="rounded-full bg-[var(--bg-muted)] px-2.5 py-0.5 font-mono text-[11px] uppercase text-[var(--ink-muted)]">
                        {job.source_type}
                      </span>
                    </div>
                    <h3 className="mt-2.5 truncate text-base font-bold text-[var(--ink-primary)]">
                      {job.title}
                    </h3>
                    <p className="mt-0.5 truncate text-sm text-[var(--ink-muted)]">
                      {job.source_name}
                    </p>
                  </div>

                  {isConfirmingDelete ? (
                    <div className="flex shrink-0 items-center gap-1.5">
                      <button
                        type="button"
                        onClick={() => {
                          onDeleteJob(job.id);
                          setConfirmDeleteId(null);
                        }}
                        className="rounded-full bg-rose-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-800"
                      >
                        {tr("ยืนยันลบ", "Delete")}
                      </button>
                      <button
                        type="button"
                        onClick={() => setConfirmDeleteId(null)}
                        className="rounded-full border border-[var(--border-strong)] bg-[var(--bg-surface)] px-2.5 py-1.5 text-xs text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                      >
                        {tr("ยกเลิก", "Cancel")}
                      </button>
                    </div>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setConfirmDeleteId(job.id)}
                      className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full text-[var(--ink-muted)] transition hover:bg-rose-50 hover:text-rose-700"
                      title={tr("ลบตอนนี้", "Delete episode")}
                      aria-label={tr(`ลบตอน ${job.title}`, `Delete episode ${job.title}`)}
                    >
                      <Trash2 className="h-4 w-4" aria-hidden="true" />
                    </button>
                  )}
                </div>

                <div className="mt-4 flex items-center justify-between border-t border-[var(--border-hairline)] pt-3.5">
                  <div className="flex items-center gap-3 font-mono text-xs tabular-nums text-[var(--ink-muted)]">
                    <span className="inline-flex items-center gap-1">
                      <Clock className="h-3.5 w-3.5" aria-hidden="true" />
                      {formatTime(job.audio_duration_sec)}
                    </span>
                    <span className="font-sans">{formatRelativeDate(job.created_at)}</span>
                  </div>

                  <div className="flex items-center gap-2">
                    {job.audio_url && (
                      <a
                        href={`/api/jobs/${job.id}/audio?download=true`}
                        download={`podcast-${job.id}.mp3`}
                        className="inline-flex min-h-[36px] items-center gap-1 rounded-full border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3 py-1.5 text-xs font-medium text-[var(--ink-primary)] hover:border-[var(--ink-primary)]"
                      >
                        <Download className="h-3.5 w-3.5" aria-hidden="true" />
                        MP3
                      </a>
                    )}
                    <button
                      type="button"
                      onClick={() => onSelectJob(job.id)}
                      className="inline-flex min-h-[36px] items-center gap-1.5 rounded-full bg-[var(--bg-deck)] px-4 py-1.5 text-xs font-semibold text-white transition hover:bg-[var(--accent)]"
                    >
                      <Play className="h-3.5 w-3.5 fill-current" aria-hidden="true" />
                      {tr("เปิดฟัง", "Listen")}
                    </button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
