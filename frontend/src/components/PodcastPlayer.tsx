import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Download,
  FileJson,
  FileText,
  Pause,
  Play,
  RotateCcw,
  RotateCw,
  Volume2,
  VolumeX,
} from "lucide-react";
import { useLang } from "../i18n";
import type { JobDetail } from "../types";
import { findActiveTurnIndex, formatBytes, formatTime } from "../utils";

interface PodcastPlayerProps {
  job: JobDetail;
  currentTime: number;
  seekRequest: { sec: number; nonce: number } | null;
  onTimeUpdate: (sec: number) => void;
}

const SPEED_OPTIONS = [0.75, 1.0, 1.25, 1.5, 2.0];

export function PodcastPlayer({
  job,
  currentTime,
  seekRequest,
  onTimeUpdate,
}: PodcastPlayerProps) {
  const { tr } = useLang();
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const scrubberRef = useRef<HTMLDivElement | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
  const [isScrubbing, setIsScrubbing] = useState(false);
  const [duration, setDuration] = useState(job.audio_duration_sec ?? 0);
  const [playbackRate, setPlaybackRate] = useState(1.0);
  const [muted, setMuted] = useState(false);

  useEffect(() => {
    setDuration(job.audio_duration_sec ?? 0);
    setIsPlaying(false);
  }, [job.id, job.audio_duration_sec]);

  useEffect(() => {
    const audio = audioRef.current;
    if (!audio || !seekRequest) return;
    audio.currentTime = Math.max(0, seekRequest.sec);
    onTimeUpdate(audio.currentTime);
    void audio.play().catch(() => {
      // autoplay policy fallback
    });
  }, [seekRequest, onTimeUpdate]);

  useEffect(() => {
    const audio = audioRef.current;
    if (audio) {
      audio.playbackRate = playbackRate;
    }
  }, [playbackRate]);

  const waveBars = useMemo(() => {
    const seed = job.id.split("").reduce((acc, ch) => acc + ch.charCodeAt(0), 17);
    return Array.from({ length: 64 }, (_, i) => {
      const wave =
        Math.sin((i + seed) * 0.42) * 0.32 +
        Math.cos((i * 1.3 + seed) * 0.21) * 0.28 +
        0.48;
      return Math.max(18, Math.min(96, Math.round(wave * 100)));
    });
  }, [job.id]);

  const togglePlay = () => {
    const audio = audioRef.current;
    if (!audio) return;
    if (audio.paused) {
      void audio.play();
    } else {
      audio.pause();
    }
  };

  const skip = (delta: number) => {
    const audio = audioRef.current;
    if (!audio) return;
    const maxDuration = duration || audio.duration || 0;
    const next = Math.max(0, Math.min(maxDuration, audio.currentTime + delta));
    audio.currentTime = next;
    onTimeUpdate(next);
  };

  const seekByClientX = useCallback(
    (clientX: number) => {
      const audio = audioRef.current;
      const track = scrubberRef.current;
      if (!audio || !track || duration <= 0) return;
      const rect = track.getBoundingClientRect();
      const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width));
      const target = ratio * duration;
      audio.currentTime = target;
      onTimeUpdate(target);
    },
    [duration, onTimeUpdate],
  );

  const cycleSpeed = () => {
    const idx = SPEED_OPTIONS.indexOf(playbackRate);
    setPlaybackRate(SPEED_OPTIONS[(idx + 1) % SPEED_OPTIONS.length]);
  };

  const toggleMute = () => {
    const audio = audioRef.current;
    if (!audio) return;
    audio.muted = !muted;
    setMuted(!muted);
  };

  const progressPct = duration > 0 ? Math.min(100, (currentTime / duration) * 100) : 0;
  const modeLabel =
    job.config.mode === "solo" ? tr("เล่าคนเดียว", "Solo") : tr("คุย 2 พิธีกร", "2 Hosts");
  const activeTurnIdx = findActiveTurnIndex(job.script_turns, currentTime);
  const activeTurn = activeTurnIdx >= 0 ? job.script_turns[activeTurnIdx] : null;

  return (
    <div className="overflow-hidden rounded-2xl bg-[var(--bg-deck)] text-[#F6F4EF] shadow-[0_20px_48px_-24px_rgba(25,24,22,0.55)]">
      {job.audio_url && (
        <audio
          ref={audioRef}
          src={job.audio_url}
          preload="metadata"
          onPlay={() => setIsPlaying(true)}
          onPause={() => setIsPlaying(false)}
          onEnded={() => setIsPlaying(false)}
          onLoadedMetadata={(e) => {
            const d = e.currentTarget.duration;
            if (Number.isFinite(d) && d > 0) setDuration(d);
          }}
          onTimeUpdate={(e) => {
            if (!isScrubbing) onTimeUpdate(e.currentTarget.currentTime);
          }}
        />
      )}

      <div className="p-5 sm:p-7">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span className="inline-flex items-center gap-1.5 rounded-full bg-[#E85D35]/20 px-3 py-1 font-medium text-[#FFA084]">
                {isPlaying ? (
                  <span className="inline-flex h-3 items-end gap-[2px]" aria-hidden="true">
                    <span className="h-full w-[2px] origin-bottom rounded-full bg-[#FF7A56] animate-eq-1" />
                    <span className="h-full w-[2px] origin-bottom rounded-full bg-[#FFB49C] animate-eq-2" />
                    <span className="h-full w-[2px] origin-bottom rounded-full bg-[#FF7A56] animate-eq-3" />
                  </span>
                ) : (
                  <span className="h-1.5 w-1.5 rounded-full bg-[#FF7A56]" aria-hidden="true" />
                )}
                {modeLabel}
              </span>
              <span className="font-mono text-xs tabular-nums text-[#C4BDB3]">
                {formatTime(duration)} · {formatBytes(job.audio_size_bytes)}
              </span>
              {job.metrics && (
                <span className="rounded-full bg-white/10 px-2.5 py-0.5 font-mono text-[11px] tabular-nums text-[#A8E6CF]">
                  {job.metrics.tts_engine_used.toUpperCase()} · RTF{" "}
                  {job.metrics.real_time_factor.toFixed(2)}x
                </span>
              )}
            </div>

            <h2 className="mt-3 text-xl font-bold leading-snug tracking-[-0.015em] text-white sm:text-2xl">
              {job.title}
            </h2>
            <p className="mt-1 truncate text-sm text-[#BDB6AC]">
              {tr("ต้นฉบับ", "Source")}: {job.source_name}
              {job.metrics
                ? tr(` · ${job.metrics.total_turns} ช่วง`, ` · ${job.metrics.total_turns} turns`)
                : ""}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <a
              href={`/api/jobs/${job.id}/audio?download=true`}
              download={`podcast-${job.id}.mp3`}
              className="inline-flex min-h-[40px] items-center gap-1.5 rounded-full bg-[#F6F4EF] px-4 py-2 text-xs font-semibold text-[var(--bg-deck)] transition hover:bg-white"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              {tr("ดาวน์โหลด MP3", "Download MP3")}
            </a>
            <a
              href={`/api/jobs/${job.id}/script?format=md`}
              download={`script-${job.id}.md`}
              className="inline-flex min-h-[40px] items-center gap-1 rounded-full bg-white/10 px-3.5 py-2 text-xs font-medium text-[#EFECE5] transition hover:bg-white/18"
            >
              <FileText className="h-3.5 w-3.5" aria-hidden="true" />
              MD
            </a>
            <a
              href={`/api/jobs/${job.id}/script?format=json`}
              download={`script-${job.id}.json`}
              className="inline-flex min-h-[40px] items-center gap-1 rounded-full bg-white/10 px-3.5 py-2 text-xs font-medium text-[#EFECE5] transition hover:bg-white/18"
            >
              <FileJson className="h-3.5 w-3.5" aria-hidden="true" />
              JSON
            </a>
          </div>
        </div>

        {/* Waveform Scrubber */}
        <div className="mt-6">
          <div
            ref={scrubberRef}
            role="slider"
            aria-label={tr("ตำแหน่งเสียงพอดแคสต์", "Podcast playback position")}
            aria-valuemin={0}
            aria-valuemax={Math.round(duration)}
            aria-valuenow={Math.round(currentTime)}
            aria-valuetext={`${formatTime(currentTime)} / ${formatTime(duration)}`}
            tabIndex={0}
            className="group relative flex h-14 w-full cursor-pointer select-none touch-none items-end gap-[3px] rounded-lg py-1.5"
            onKeyDown={(e) => {
              if (e.key === "ArrowLeft") {
                e.preventDefault();
                skip(-5);
              } else if (e.key === "ArrowRight") {
                e.preventDefault();
                skip(5);
              } else if (e.key === " ") {
                e.preventDefault();
                togglePlay();
              }
            }}
            onPointerDown={(e) => {
              e.currentTarget.setPointerCapture(e.pointerId);
              setIsScrubbing(true);
              seekByClientX(e.clientX);
            }}
            onPointerMove={(e) => {
              if (isScrubbing) seekByClientX(e.clientX);
            }}
            onPointerUp={(e) => {
              if (isScrubbing) {
                setIsScrubbing(false);
                if (e.currentTarget.hasPointerCapture(e.pointerId)) {
                  e.currentTarget.releasePointerCapture(e.pointerId);
                }
              }
            }}
            onPointerCancel={() => setIsScrubbing(false)}
          >
            {waveBars.map((h, idx) => {
              const barPct = ((idx + 0.5) / waveBars.length) * 100;
              const active = barPct <= progressPct;
              return (
                <span
                  key={idx}
                  className={`flex-1 rounded-full transition-colors duration-100 ${
                    active ? "bg-[var(--accent-bright)]" : "bg-white/20 group-hover:bg-white/34"
                  }`}
                  style={{ height: `${h}%` }}
                />
              );
            })}
          </div>
          <div className="mt-1.5 flex items-center justify-between gap-2 font-mono text-xs tabular-nums text-[#C4BDB3]">
            <span>{formatTime(currentTime)}</span>
            {activeTurn ? (
              <span className="truncate font-sans text-xs text-[#DFDAD2]">
                {tr(
                  `ช่วงที่ ${activeTurnIdx + 1}/${job.script_turns.length}`,
                  `Turn ${activeTurnIdx + 1}/${job.script_turns.length}`,
                )}{" "}
                · <strong className="font-semibold text-white">{activeTurn.speaker_name}</strong>
              </span>
            ) : (
              <span className="font-sans text-xs text-[#9E978D]">
                {tr("ลากบนคลื่นเสียงหรือคลิกสคริปต์เพื่อข้าม", "Drag waveform or click script to seek")}
              </span>
            )}
            <span>{formatTime(duration)}</span>
          </div>
        </div>

        {/* Transport Controls */}
        <div className="mt-5 flex items-center justify-between border-t border-white/10 pt-4">
          <button
            type="button"
            onClick={cycleSpeed}
            className="min-h-[40px] rounded-full bg-[var(--bg-deck-elevated)] px-3.5 py-1.5 font-mono text-xs font-semibold tabular-nums text-[#F6F4EF] transition hover:bg-white/15"
            aria-label={tr(`ความเร็ว ${playbackRate}x`, `Playback speed ${playbackRate}x`)}
          >
            {playbackRate.toFixed(2).replace(/\.00$/, "")}x
          </button>

          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => skip(-10)}
              className="inline-flex h-11 w-11 items-center justify-center rounded-full bg-[var(--bg-deck-elevated)] text-[#EFECE5] transition hover:bg-white/18 hover:text-white"
              aria-label={tr("ย้อนกลับ 10 วินาที", "Back 10 seconds")}
            >
              <RotateCcw className="h-4 w-4" aria-hidden="true" />
            </button>

            <button
              type="button"
              onClick={togglePlay}
              className="flex h-14 w-14 items-center justify-center rounded-full bg-[var(--accent-bright)] text-white transition hover:bg-[#F26A43]"
              aria-label={isPlaying ? tr("หยุดชั่วคราว", "Pause") : tr("เล่นเสียง", "Play")}
            >
              {isPlaying ? (
                <Pause className="h-6 w-6 fill-current" aria-hidden="true" />
              ) : (
                <Play className="ml-0.5 h-6 w-6 fill-current" aria-hidden="true" />
              )}
            </button>

            <button
              type="button"
              onClick={() => skip(10)}
              className="inline-flex h-11 w-11 items-center justify-center rounded-full bg-[var(--bg-deck-elevated)] text-[#EFECE5] transition hover:bg-white/18 hover:text-white"
              aria-label={tr("ข้ามไปข้างหน้า 10 วินาที", "Forward 10 seconds")}
            >
              <RotateCw className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>

          <button
            type="button"
            onClick={toggleMute}
            className="inline-flex h-11 w-11 items-center justify-center rounded-full bg-[var(--bg-deck-elevated)] text-[#EFECE5] transition hover:bg-white/18 hover:text-white"
            aria-label={muted ? tr("เปิดเสียง", "Unmute") : tr("ปิดเสียง", "Mute")}
          >
            {muted ? (
              <VolumeX className="h-4 w-4 text-rose-400" aria-hidden="true" />
            ) : (
              <Volume2 className="h-4 w-4" aria-hidden="true" />
            )}
          </button>
        </div>
      </div>
    </div>
  );
}
