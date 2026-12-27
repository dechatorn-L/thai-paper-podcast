import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowLeft,
  Headphones,
  SplitSquareHorizontal,
} from "lucide-react";
import { useLang } from "../i18n";
import { MetricsPanel } from "./MetricsPanel";
import { PipelineStepper } from "./PipelineStepper";
import { PodcastPlayer } from "./PodcastPlayer";
import { PreprocessInspector } from "./PreprocessInspector";
import { TranscriptView } from "./TranscriptView";
import type { JobDetail, ScriptTurn } from "../types";

type ResultTab = "transcript" | "chunks" | "metrics";

interface ListeningStageProps {
  activeJob: JobDetail;
  resynthesizing: boolean;
  onStartNewEpisode: () => void;
  onResynthesize: (editedTurns: ScriptTurn[]) => void;
}

/**
 * Isolated playback & editorial reading stage.
 * Owns high-frequency `currentTime` state locally so audio ticks never re-render App or StudioComposer.
 */
export function ListeningStage({
  activeJob,
  resynthesizing,
  onStartNewEpisode,
  onResynthesize,
}: ListeningStageProps) {
  const { tr } = useLang();
  const [resultTab, setResultTab] = useState<ResultTab>("transcript");
  const [currentTime, setCurrentTime] = useState(0);
  const [seekRequest, setSeekRequest] = useState<{ sec: number; nonce: number } | null>(null);

  useEffect(() => {
    setCurrentTime(0);
    setSeekRequest(null);
    setResultTab("transcript");
  }, [activeJob.id]);

  const unreadPages = activeJob.metrics?.unread_pages_count ?? 0;

  const handleSeekTo = useCallback((sec: number) => {
    setSeekRequest({ sec, nonce: Date.now() + Math.random() });
  }, []);

  return (
    <section className="mx-auto max-w-[960px] space-y-5">
      {/* Studio Context Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <button
          type="button"
          onClick={onStartNewEpisode}
          className="inline-flex min-h-[40px] items-center gap-2 rounded-full border border-[var(--border-strong)] bg-[var(--bg-surface)] px-4 py-2 text-sm font-medium text-[var(--ink-primary)] transition hover:border-[var(--ink-primary)]"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          {tr("สร้างตอนใหม่", "New Episode")}
        </button>

        <span className="font-mono text-xs tabular-nums text-[var(--ink-muted)]">
          #{activeJob.id.slice(0, 8)}
        </span>
      </div>

      {activeJob.status !== "completed" && (
        <PipelineStepper job={activeJob} onRetryNew={onStartNewEpisode} />
      )}

      {activeJob.status === "completed" && (
        <>
          <PodcastPlayer
            job={activeJob}
            currentTime={currentTime}
            seekRequest={seekRequest}
            onTimeUpdate={setCurrentTime}
          />

          {unreadPages > 0 && (
            <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-sm text-amber-950">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" aria-hidden="true" />
              <p>
                {tr(
                  `${unreadPages} จาก ${activeJob.metrics?.source_pages} หน้าเป็นภาพที่ระบบยังไม่ได้อ่าน เนื้อหาในหน้าเหล่านั้นจึงไม่อยู่ในตอนนี้`,
                  `${unreadPages} of ${activeJob.metrics?.source_pages} pages are images that were not read, so this episode does not cover them.`,
                )}{" "}
                {activeJob.metrics?.ocr_pages_count
                  ? tr(
                      "ลองแยก PDF เป็นไฟล์ที่สั้นลง แล้วอัปโหลดพร้อมกัน",
                      "Try splitting the PDF into shorter files and uploading them together.",
                    )
                  : tr(
                      "ลองเปิด OCR และใส่ API key ในตั้งค่าเพิ่มเติม แล้วสร้างใหม่",
                      "Try turning on OCR and adding an API key under advanced settings, then generate again.",
                    )}
              </p>
            </div>
          )}

          <div className="rounded-2xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] p-5 sm:p-7">
            <div
              role="tablist"
              aria-label={tr("มุมมองรายละเอียดตอนพอดแคสต์", "Episode detail views")}
              className="mb-5 flex flex-wrap items-center gap-2 border-b border-[var(--border-hairline)] pb-4"
            >
              {(
                [
                  [
                    "transcript",
                    <Headphones className="h-4 w-4" aria-hidden="true" />,
                    tr(
                      `สคริปต์ซิงก์เวลา (${activeJob.script_turns.length})`,
                      `Synced Script (${activeJob.script_turns.length})`,
                    ),
                  ],
                  [
                    "chunks",
                    <SplitSquareHorizontal className="h-4 w-4" aria-hidden="true" />,
                    tr(
                      `การแบ่งประโยค (${activeJob.preprocess_chunks.length})`,
                      `Thai Chunks (${activeJob.preprocess_chunks.length})`,
                    ),
                  ],
                  [
                    "metrics",
                    <Activity className="h-4 w-4" aria-hidden="true" />,
                    tr("สถิติการผลิต", "Telemetry"),
                  ],
                ] as const
              ).map(([key, icon, label]) => {
                const selected = resultTab === key;
                return (
                  <button
                    key={key}
                    type="button"
                    role="tab"
                    aria-selected={selected}
                    onClick={() => setResultTab(key)}
                    className={`inline-flex min-h-[40px] items-center gap-2 rounded-full px-4 py-2 text-sm font-medium transition ${
                      selected
                        ? "bg-[var(--bg-deck)] text-white"
                        : "bg-[var(--bg-muted)] text-[var(--ink-secondary)] hover:bg-[#E5DFD5] hover:text-[var(--ink-primary)]"
                    }`}
                  >
                    {icon}
                    {label}
                  </button>
                );
              })}
            </div>

            {resultTab === "transcript" && (
              <TranscriptView
                turns={activeJob.script_turns}
                currentTime={currentTime}
                isResynthesizing={resynthesizing}
                onSeekTo={handleSeekTo}
                onResynthesize={onResynthesize}
              />
            )}

            {resultTab === "chunks" && (
              <PreprocessInspector
                jobChunks={activeJob.preprocess_chunks}
                jobSummary={activeJob.preprocess_summary}
              />
            )}

            {resultTab === "metrics" && <MetricsPanel metrics={activeJob.metrics} />}
          </div>
        </>
      )}
    </section>
  );
}
