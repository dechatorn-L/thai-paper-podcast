import { useEffect, useRef, useState } from "react";
import {
  ArrowDownToLine,
  BrainCircuit,
  CheckCircle2,
  Edit3,
  Eye,
  EyeOff,
  RefreshCw,
  Save,
  Volume2,
  X,
} from "lucide-react";
import { useLang } from "../i18n";
import type { ScriptTurn } from "../types";
import { findActiveTurnIndex, formatTime } from "../utils";

interface TranscriptViewProps {
  turns: ScriptTurn[];
  currentTime: number;
  isResynthesizing: boolean;
  onSeekTo: (sec: number) => void;
  onResynthesize: (editedTurns: ScriptTurn[]) => void;
}

export function TranscriptView({
  turns,
  currentTime,
  isResynthesizing,
  onSeekTo,
  onResynthesize,
}: TranscriptViewProps) {
  const { tr } = useLang();
  const [showNormalized, setShowNormalized] = useState(false);
  const [autoFollow, setAutoFollow] = useState(true);
  const [isEditing, setIsEditing] = useState(false);
  const [draftTurns, setDraftTurns] = useState<ScriptTurn[]>(turns);
  const turnRefs = useRef<Map<number, HTMLElement>>(new Map());

  // Editing ends when the new episode arrives, so a failed request does not lose the edits.
  useEffect(() => {
    setDraftTurns(turns);
    setIsEditing(false);
  }, [turns]);

  const activeIdx = findActiveTurnIndex(turns, currentTime);

  useEffect(() => {
    if (!autoFollow || isEditing || activeIdx < 0) return;
    const node = turnRefs.current.get(activeIdx);
    if (!node || typeof node.scrollIntoView !== "function") return;
    const prefersReduced =
      typeof window !== "undefined" &&
      window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    node.scrollIntoView({
      block: "nearest",
      behavior: prefersReduced ? "auto" : "smooth",
    });
  }, [activeIdx, autoFollow, isEditing]);

  const handleTurnTextChange = (idx: number, nextRaw: string) => {
    setDraftTurns((prev) =>
      prev.map((t, i) => (i === idx ? { ...t, raw_text: nextRaw } : t)),
    );
  };

  return (
    <div className="space-y-4">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--border-hairline)] pb-3.5">
        <p className="text-sm text-[var(--ink-secondary)]">
          {isEditing
            ? tr("แก้ไขบทพูดด้านล่างแล้วกดสังเคราะห์เสียงใหม่", "Edit any turn below, then re-synthesize.")
            : tr("คลิกช่วงบทพูดเพื่อข้ามไปฟังทันที", "Click any turn to jump straight to that moment.")}
        </p>
        <div className="flex flex-wrap items-center gap-2">
          {!isEditing && (
            <>
              <button
                type="button"
                aria-pressed={autoFollow}
                onClick={() => setAutoFollow((v) => !v)}
                className={`inline-flex min-h-[36px] items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-xs font-medium transition ${
                  autoFollow
                    ? "border-[var(--host-a)]/40 bg-[var(--host-a-soft)] text-[var(--host-a)]"
                    : "border-[var(--border-hairline)] bg-[var(--bg-surface)] text-[var(--ink-secondary)] hover:border-[var(--border-strong)]"
                }`}
              >
                <ArrowDownToLine className="h-3.5 w-3.5" aria-hidden="true" />
                {tr("ตามเสียงอัตโนมัติ", "Auto-follow")}
              </button>

              <button
                type="button"
                aria-pressed={showNormalized}
                onClick={() => setShowNormalized((v) => !v)}
                className={`inline-flex min-h-[36px] items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-xs font-medium transition ${
                  showNormalized
                    ? "border-[var(--bg-deck)] bg-[var(--bg-deck)] text-white"
                    : "border-[var(--border-hairline)] bg-[var(--bg-surface)] text-[var(--ink-secondary)] hover:border-[var(--border-strong)]"
                }`}
              >
                {showNormalized ? (
                  <EyeOff className="h-3.5 w-3.5" aria-hidden="true" />
                ) : (
                  <Eye className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                {showNormalized ? tr("ซ่อนคำอ่าน TTS", "Hide TTS text") : tr("ดูคำอ่าน TTS", "Show TTS text")}
              </button>
            </>
          )}

          {!isEditing ? (
            <button
              type="button"
              onClick={() => setIsEditing(true)}
              className="inline-flex min-h-[36px] items-center gap-1.5 rounded-full border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3.5 py-1.5 text-xs font-semibold text-[var(--ink-primary)] transition hover:border-[var(--ink-primary)]"
            >
              <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
              {tr("แก้ไขสคริปต์", "Edit Script")}
            </button>
          ) : (
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setDraftTurns(turns);
                  setIsEditing(false);
                }}
                className="inline-flex min-h-[36px] items-center gap-1 rounded-full border border-[var(--border-strong)] bg-[var(--bg-surface)] px-3.5 py-1.5 text-xs font-medium text-[var(--ink-secondary)] hover:bg-[var(--bg-muted)]"
              >
                <X className="h-3.5 w-3.5" aria-hidden="true" />
                {tr("ยกเลิก", "Cancel")}
              </button>
              <button
                type="button"
                disabled={isResynthesizing}
                onClick={() => onResynthesize(draftTurns)}
                className="inline-flex min-h-[36px] items-center gap-1.5 rounded-full bg-[var(--accent)] px-4 py-1.5 text-xs font-semibold text-white transition hover:bg-[var(--accent-hover)] disabled:opacity-50"
              >
                {isResynthesizing ? (
                  <RefreshCw className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />
                ) : (
                  <Save className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                {tr("สังเคราะห์เสียงใหม่", "Re-synthesize")}
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Editorial Reading Script */}
      <div className="max-h-[600px] space-y-2.5 overflow-y-auto pr-1">
        {(isEditing ? draftTurns : turns).map((turn, idx) => {
          const isHostA = turn.speaker_id === "host_a";
          const isActive = !isEditing && idx === activeIdx;
          const isRecallQ = turn.turn_kind === "recall_question";
          const isRecallA = turn.turn_kind === "recall_answer";

          const cardTone = isActive
            ? "border-[var(--accent)]/45 bg-[var(--accent-soft)]"
            : isRecallQ
              ? "border-[var(--recall)]/30 bg-[var(--recall-soft)]"
              : isRecallA
                ? "border-[var(--host-a)]/30 bg-[var(--host-a-soft)]"
                : "border-[var(--border-hairline)] bg-[var(--bg-subtle)] hover:border-[var(--border-strong)] hover:bg-[var(--bg-surface)]";

          const speakerPill = isHostA
            ? "bg-[var(--host-a-soft)] text-[var(--host-a)]"
            : "bg-[var(--host-b-soft)] text-[var(--host-b)]";

          const speakerDot = isHostA ? "bg-[var(--host-a)]" : "bg-[var(--host-b)]";

          const headerRow = (
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <span
                  className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-semibold ${speakerPill}`}
                >
                  <span className={`h-1.5 w-1.5 rounded-full ${speakerDot}`} aria-hidden="true" />
                  {turn.speaker_name}
                </span>
                <span className="font-mono text-[11px] text-[var(--ink-muted)]">
                  {turn.voice.replace("th-TH-", "").replace("Neural", "")}
                </span>
                {isRecallQ && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-[var(--recall)]/12 px-2.5 py-0.5 text-xs font-medium text-[var(--recall)]">
                    <BrainCircuit className="h-3.5 w-3.5" aria-hidden="true" />
                    {tr("คำถามทบทวน", "Quiz Question")}
                    {turn.pause_after_sec
                      ? tr(` · เว้นคิด ${turn.pause_after_sec} วิ`, ` · ${turn.pause_after_sec}s pause`)
                      : ""}
                  </span>
                )}
                {isRecallA && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-[var(--host-a)]/12 px-2.5 py-0.5 text-xs font-medium text-[var(--host-a)]">
                    <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                    {tr("เฉลย", "Answer")}
                  </span>
                )}
                {isActive && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-[var(--accent)] px-2.5 py-0.5 text-[11px] font-semibold text-white">
                    <Volume2 className="h-3 w-3" aria-hidden="true" />
                    {tr("กำลังเล่น", "Playing")}
                  </span>
                )}
              </div>
              {turn.start_sec != null && (
                <span className="rounded-md bg-[var(--bg-muted)] px-2 py-0.5 font-mono text-xs tabular-nums text-[var(--ink-secondary)]">
                  {formatTime(turn.start_sec)} – {formatTime(turn.end_sec)}
                </span>
              )}
            </div>
          );

          if (isEditing) {
            return (
              <div
                key={`${turn.index}-${idx}`}
                className={`rounded-2xl border px-5 py-4 ${cardTone}`}
              >
                {headerRow}
                <textarea
                  aria-label={tr(`แก้ไขบทพูดช่วงที่ ${idx + 1}`, `Edit turn ${idx + 1}`)}
                  value={turn.raw_text}
                  onChange={(e) => handleTurnTextChange(idx, e.target.value)}
                  rows={3}
                  className="mt-1 w-full rounded-xl border border-[var(--border-strong)] bg-[var(--bg-surface)] p-3 text-[15px] leading-[1.8] text-[var(--ink-primary)] focus:border-[var(--ink-primary)]"
                />
              </div>
            );
          }

          return (
            <button
              key={`${turn.index}-${idx}`}
              ref={(el) => {
                if (el) turnRefs.current.set(idx, el);
                else turnRefs.current.delete(idx);
              }}
              type="button"
              onClick={() => {
                if (turn.start_sec != null) onSeekTo(turn.start_sec);
              }}
              className={`block w-full rounded-2xl border px-5 py-4 text-left transition ${cardTone}`}
            >
              {headerRow}
              <p className="max-w-[68ch] text-[15.5px] leading-[1.85] text-[var(--ink-primary)]">
                {turn.raw_text}
              </p>

              {showNormalized && (
                <div className="mt-3 rounded-xl border border-[var(--border-hairline)] bg-[var(--bg-surface)] px-4 py-3">
                  <div className="mb-1 text-xs font-medium text-[var(--ink-muted)]">
                    {tr(`คำอ่าน TTS (${turn.chunks.length} ช่วง)`, `TTS text (${turn.chunks.length} chunks)`)}
                  </div>
                  <p className="text-sm leading-[1.75] text-[var(--ink-secondary)]">
                    {turn.tts_text}
                  </p>
                </div>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
}
