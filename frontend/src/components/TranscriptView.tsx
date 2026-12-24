import { useEffect, useState } from "react";
import { Edit3, Eye, EyeOff, RefreshCw, Save, Volume2, X } from "lucide-react";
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
  const [showNormalized, setShowNormalized] = useState(false);
  const [isEditing, setIsEditing] = useState(false);
  const [draftTurns, setDraftTurns] = useState<ScriptTurn[]>(turns);

  useEffect(() => {
    setDraftTurns(turns);
    setIsEditing(false);
  }, [turns]);

  const activeIdx = findActiveTurnIndex(turns, currentTime);

  const handleTurnTextChange = (idx: number, nextRaw: string) => {
    setDraftTurns((prev) =>
      prev.map((t, i) => (i === idx ? { ...t, raw_text: nextRaw } : t)),
    );
  };

  const handleSaveAndResynth = () => {
    onResynthesize(draftTurns);
    setIsEditing(false);
  };

  return (
    <div className="space-y-3">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <p className="text-xs text-zinc-400">
          คลิกที่บทพูดใดก็ได้เพื่อข้ามไปฟังช่วงเวลานั้นทันที · หรือแก้ไขคำพูดแล้วสั่งสังเคราะห์เสียงใหม่ได้
        </p>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setShowNormalized((v) => !v)}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs transition ${
              showNormalized
                ? "border-amber-400/50 bg-amber-500/15 text-amber-200"
                : "border-zinc-700 bg-zinc-800/60 text-zinc-300 hover:border-zinc-600"
            }`}
          >
            {showNormalized ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
            {showNormalized ? "ซ่อนคำอ่าน TTS" : "ดูคำอ่าน TTS-Normalized"}
          </button>

          {!isEditing ? (
            <button
              type="button"
              onClick={() => setIsEditing(true)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-800/60 px-2.5 py-1.5 text-xs text-zinc-200 transition hover:border-amber-400/50 hover:text-amber-200"
            >
              <Edit3 className="h-3.5 w-3.5" />
              แก้ไขสคริปต์
            </button>
          ) : (
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                onClick={() => {
                  setDraftTurns(turns);
                  setIsEditing(false);
                }}
                className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 px-2.5 py-1.5 text-xs text-zinc-300 hover:bg-zinc-800"
              >
                <X className="h-3.5 w-3.5" />
                ยกเลิก
              </button>
              <button
                type="button"
                disabled={isResynthesizing}
                onClick={handleSaveAndResynth}
                className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500 px-3 py-1.5 text-xs font-semibold text-zinc-950 transition hover:bg-amber-400 disabled:opacity-50"
              >
                {isResynthesizing ? (
                  <RefreshCw className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Save className="h-3.5 w-3.5" />
                )}
                สังเคราะห์เสียงใหม่
              </button>
            </div>
          )}
        </div>
      </div>

      {/* Turn Cards */}
      <div className="max-h-[460px] space-y-2.5 overflow-y-auto pr-1">
        {(isEditing ? draftTurns : turns).map((turn, idx) => {
          const isHostA = turn.speaker_id === "host_a";
          const isActive = !isEditing && idx === activeIdx;

          return (
            <div
              key={`${turn.index}-${idx}`}
              onClick={() => {
                if (!isEditing && turn.start_sec != null) {
                  onSeekTo(turn.start_sec);
                }
              }}
              className={`group rounded-xl border p-3.5 transition ${
                isEditing ? "cursor-default" : "cursor-pointer"
              } ${
                isActive
                  ? "border-amber-400/60 bg-amber-500/10 shadow-md shadow-amber-950/30"
                  : "border-zinc-800/90 bg-[#13151B] hover:border-zinc-700 hover:bg-[#181B23]"
              }`}
            >
              <div className="mb-1.5 flex items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span
                    className={`inline-flex h-6 items-center rounded-md px-2 text-xs font-semibold ${
                      isHostA
                        ? "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30"
                        : "bg-sky-500/15 text-sky-300 ring-1 ring-sky-500/30"
                    }`}
                  >
                    {turn.speaker_name}
                  </span>
                  <span className="font-mono text-[11px] text-zinc-500">
                    {turn.voice.replace("th-TH-", "").replace("Neural", "")}
                  </span>
                  {isActive && (
                    <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/20 px-2 py-0.5 text-[10px] font-medium text-amber-300">
                      <Volume2 className="h-3 w-3" /> กำลังพูด
                    </span>
                  )}
                </div>
                {turn.start_sec != null && (
                  <span className="font-mono text-[11px] text-zinc-400 group-hover:text-amber-300">
                    {formatTime(turn.start_sec)} – {formatTime(turn.end_sec)}
                  </span>
                )}
              </div>

              {isEditing ? (
                <textarea
                  value={turn.raw_text}
                  onChange={(e) => handleTurnTextChange(idx, e.target.value)}
                  rows={3}
                  className="mt-1 w-full rounded-lg border border-zinc-700 bg-zinc-900/90 p-2.5 text-sm leading-relaxed text-zinc-100 focus:border-amber-400 focus:outline-none"
                />
              ) : (
                <p className="text-sm leading-relaxed text-zinc-200">{turn.raw_text}</p>
              )}

              {showNormalized && !isEditing && (
                <div className="mt-2.5 rounded-lg border border-amber-500/20 bg-zinc-950/70 p-2.5">
                  <div className="mb-1 font-mono text-[10px] uppercase tracking-wider text-amber-400/90">
                    TTS-Normalized ({turn.chunks.length} chunks)
                  </div>
                  <p className="text-xs leading-relaxed text-amber-100/85">{turn.tts_text}</p>
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
