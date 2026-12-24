import { useEffect, useRef, useState } from "react";
import {
  Download,
  FileJson,
  FileText,
  Gauge,
  Pause,
  Play,
  RotateCcw,
  RotateCw,
  Volume2,
  VolumeX,
} from "lucide-react";
import type { JobDetail } from "../types";
import { formatBytes, formatTime } from "../utils";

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
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const [isPlaying, setIsPlaying] = useState(false);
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
    const next = Math.max(0, Math.min(duration || audio.duration || 0, audio.currentTime + delta));
    audio.currentTime = next;
    onTimeUpdate(next);
  };

  const cycleSpeed = () => {
    const idx = SPEED_OPTIONS.indexOf(playbackRate);
    const next = SPEED_OPTIONS[(idx + 1) % SPEED_OPTIONS.length];
    setPlaybackRate(next);
  };

  const toggleMute = () => {
    const audio = audioRef.current;
    if (!audio) return;
    audio.muted = !muted;
    setMuted(!muted);
  };

  const progressPct = duration > 0 ? Math.min(100, (currentTime / duration) * 100) : 0;
  const modeLabel = job.config.mode === "solo" ? "Solo Explainer" : "2-Host Podcast";

  return (
    <div className="rounded-2xl border border-amber-500/20 bg-gradient-to-br from-[#171921] via-[#14161D] to-[#111318] p-5 shadow-2xl shadow-black/40">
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
          onTimeUpdate={(e) => onTimeUpdate(e.currentTarget.currentTime)}
        />
      )}

      {/* Episode Header & Telemetry Chips */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1">
          <div className="mb-1.5 flex flex-wrap items-center gap-2 text-xs">
            <span className="inline-flex items-center gap-1.5 rounded-full border border-amber-400/30 bg-amber-500/10 px-2.5 py-0.5 font-medium text-amber-300">
              {isPlaying && (
                <span className="inline-flex h-3 items-end gap-[2px]">
                  <span className="h-full w-[2px] origin-bottom rounded-full bg-amber-400 animate-eq-1" />
                  <span className="h-full w-[2px] origin-bottom rounded-full bg-amber-300 animate-eq-2" />
                  <span className="h-full w-[2px] origin-bottom rounded-full bg-amber-400 animate-eq-3" />
                </span>
              )}
              {modeLabel}
            </span>
            <span className="rounded-full border border-zinc-700/70 bg-zinc-800/60 px-2.5 py-0.5 font-mono text-zinc-300">
              {formatTime(duration)} · {formatBytes(job.audio_size_bytes)}
            </span>
            {job.metrics && (
              <span className="rounded-full border border-emerald-500/25 bg-emerald-500/10 px-2.5 py-0.5 font-mono text-emerald-300">
                RTF {job.metrics.real_time_factor.toFixed(2)}x
              </span>
            )}
          </div>
          <h2 className="truncate text-lg font-semibold tracking-tight text-zinc-100">
            {job.title}
          </h2>
          <p className="mt-0.5 truncate text-xs text-zinc-400">
            ต้นฉบับ: {job.source_name}
            {job.metrics ? ` · ${job.metrics.total_turns} ช่วงบทพูด · ${job.metrics.total_chunks} TTS chunks` : ""}
          </p>
        </div>

        {/* Downloads */}
        <div className="flex flex-wrap items-center gap-1.5">
          <a
            href={`/api/jobs/${job.id}/audio?download=true`}
            download={`podcast-${job.id}.mp3`}
            className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500 px-3 py-1.5 text-xs font-semibold text-zinc-950 transition hover:bg-amber-400"
          >
            <Download className="h-3.5 w-3.5" />
            MP3
          </a>
          <a
            href={`/api/jobs/${job.id}/script?format=md`}
            download={`script-${job.id}.md`}
            className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-800/70 px-2.5 py-1.5 text-xs text-zinc-200 transition hover:border-zinc-600 hover:bg-zinc-800"
            title="ดาวน์โหลดสคริปต์ Markdown"
          >
            <FileText className="h-3.5 w-3.5" />
            MD
          </a>
          <a
            href={`/api/jobs/${job.id}/script?format=json`}
            download={`script-${job.id}.json`}
            className="inline-flex items-center gap-1 rounded-lg border border-zinc-700 bg-zinc-800/70 px-2.5 py-1.5 text-xs text-zinc-200 transition hover:border-zinc-600 hover:bg-zinc-800"
            title="ดาวน์โหลดสคริปต์ JSON พร้อม Timestamps"
          >
            <FileJson className="h-3.5 w-3.5" />
            JSON
          </a>
        </div>
      </div>

      {/* Interactive Timeline with Turn Boundary Ticks */}
      <div className="mt-5">
        <div
          className="group relative h-3 w-full cursor-pointer rounded-full bg-zinc-800/90"
          onClick={(e) => {
            const audio = audioRef.current;
            if (!audio || duration <= 0) return;
            const rect = e.currentTarget.getBoundingClientRect();
            const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
            const target = ratio * duration;
            audio.currentTime = target;
            onTimeUpdate(target);
          }}
        >
          {/* Turn boundary markers */}
          {duration > 0 &&
            job.script_turns.map((turn) =>
              turn.start_sec != null ? (
                <span
                  key={turn.index}
                  className="pointer-events-none absolute top-0 bottom-0 w-[1.5px] bg-zinc-600/70"
                  style={{ left: `${(turn.start_sec / duration) * 100}%` }}
                />
              ) : null,
            )}
          <div
            className="h-full rounded-full bg-gradient-to-r from-amber-500 via-amber-400 to-orange-400 transition-[width] duration-100"
            style={{ width: `${progressPct}%` }}
          />
          <div
            className="pointer-events-none absolute top-1/2 h-4 w-4 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-zinc-950 bg-amber-300 shadow transition group-hover:scale-110"
            style={{ left: `${progressPct}%` }}
          />
        </div>
        <div className="mt-1.5 flex justify-between font-mono text-[11px] text-zinc-400">
          <span>{formatTime(currentTime)}</span>
          <span>{formatTime(duration)}</span>
        </div>
      </div>

      {/* Transport Controls */}
      <div className="mt-3 flex items-center justify-between gap-2">
        <button
          type="button"
          onClick={cycleSpeed}
          className="inline-flex items-center gap-1 rounded-lg border border-zinc-700/80 bg-zinc-800/60 px-2.5 py-1.5 font-mono text-xs text-zinc-200 transition hover:border-amber-500/50 hover:text-amber-200"
          title="เปลี่ยนความเร็วการเล่น"
        >
          <Gauge className="h-3.5 w-3.5 text-amber-400" />
          {playbackRate.toFixed(2).replace(/\.00$/, "")}x
        </button>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => skip(-10)}
            className="rounded-xl border border-zinc-800 bg-zinc-900/80 p-2 text-zinc-300 transition hover:border-zinc-700 hover:text-white"
            aria-label="ย้อนกลับ 10 วินาที"
            title="ย้อนกลับ 10 วินาที"
          >
            <RotateCcw className="h-4 w-4" />
          </button>

          <button
            type="button"
            onClick={togglePlay}
            className="flex h-11 w-11 items-center justify-center rounded-full bg-amber-400 text-zinc-950 shadow-lg shadow-amber-500/20 transition hover:scale-105 hover:bg-amber-300"
            aria-label={isPlaying ? "หยุดชั่วคราว" : "เล่นเสียงพอดแคสต์"}
          >
            {isPlaying ? (
              <Pause className="h-5 w-5 fill-current" />
            ) : (
              <Play className="ml-0.5 h-5 w-5 fill-current" />
            )}
          </button>

          <button
            type="button"
            onClick={() => skip(10)}
            className="rounded-xl border border-zinc-800 bg-zinc-900/80 p-2 text-zinc-300 transition hover:border-zinc-700 hover:text-white"
            aria-label="ข้ามไปข้างหน้า 10 วินาที"
            title="ข้ามไปข้างหน้า 10 วินาที"
          >
            <RotateCw className="h-4 w-4" />
          </button>
        </div>

        <button
          type="button"
          onClick={toggleMute}
          className="rounded-lg border border-zinc-700/80 bg-zinc-800/60 p-2 text-zinc-300 transition hover:text-white"
          aria-label={muted ? "เปิดเสียง" : "ปิดเสียง"}
        >
          {muted ? <VolumeX className="h-4 w-4 text-rose-400" /> : <Volume2 className="h-4 w-4" />}
        </button>
      </div>
    </div>
  );
}
