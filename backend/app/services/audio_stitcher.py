"""FFmpeg-based podcast audio stitching, pacing, intro/outro chimes, loudnorm, and timing extraction."""

from __future__ import annotations

import asyncio
import json
import math
import shutil
import struct
import wave
from dataclasses import dataclass
from pathlib import Path

from app.models import ScriptTurn

_WAV_SAMPLE_RATE = 24000
_CHUNK_TRANSCODE_CONCURRENCY = 4


@dataclass
class StitchResult:
    output_path: Path
    duration_sec: float
    size_bytes: int
    timed_turns: list[ScriptTurn]


def check_ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


async def _run_cmd(cmd: list[str], label: str) -> bytes:
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    if proc.returncode != 0:
        err_msg = stderr.decode(errors="ignore")[-600:]
        raise RuntimeError(f"{label} failed (code {proc.returncode}): {err_msg}")
    return stdout


async def probe_duration_seconds(audio_path: Path) -> float:
    """Return exact duration of an audio file in seconds using ffprobe."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("ffprobe not found on PATH")
    raw = await _run_cmd(
        [ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", str(audio_path)],
        label="ffprobe",
    )
    return float(json.loads(raw.decode("utf-8"))["format"]["duration"])


def read_wav_duration_seconds(wav_path: Path) -> float:
    """Read exact PCM WAV duration from its header without spawning ffprobe."""
    with wave.open(str(wav_path), "rb") as wf:
        return wf.getnframes() / float(wf.getframerate())


def write_silence_wav(duration_sec: float, dst_wav: Path) -> float:
    """Write a 24kHz mono 16-bit PCM silence WAV via stdlib wave (zero FFmpeg spawn overhead)."""
    n_samples = max(1, int(round(_WAV_SAMPLE_RATE * duration_sec)))
    with wave.open(str(dst_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(_WAV_SAMPLE_RATE)
        wf.writeframes(b"\x00\x00" * n_samples)
    return n_samples / float(_WAV_SAMPLE_RATE)


async def _normalize_to_wav(
    ffmpeg: str, src_path: Path, dst_wav: Path, sem: asyncio.Semaphore
) -> None:
    """Convert any chunk MP3 into uniform 24kHz mono PCM WAV for glitch-free concat."""
    async with sem:
        await _run_cmd(
            [
                ffmpeg,
                "-y",
                "-i",
                str(src_path),
                "-ar",
                str(_WAV_SAMPLE_RATE),
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                str(dst_wav),
            ],
            label="ffmpeg normalize chunk",
        )


def _write_studio_chime_wav_sync(dst_wav: Path, *, outro: bool = False) -> float:
    """Synthesize a gentle warm studio chime (24kHz mono PCM WAV) with smooth exponential envelope."""
    dur, notes = (
        (1.25, [(0.00, 392.00, 0.10, 2.4), (0.15, 329.63, 0.10, 2.3), (0.30, 261.63, 0.12, 2.0)])
        if outro
        else (
            1.35,
            [
                (0.00, 261.63, 0.13, 2.1),
                (0.16, 329.63, 0.11, 2.2),
                (0.32, 392.00, 0.10, 2.3),
                (0.46, 523.25, 0.08, 2.6),
            ],
        )
    )
    total_samples = int(_WAV_SAMPLE_RATE * dur)
    fade_in = int(_WAV_SAMPLE_RATE * 0.04)
    fade_out = int(_WAV_SAMPLE_RATE * 0.25)

    frames = bytearray(total_samples * 2)
    for i in range(total_samples):
        t = i / _WAV_SAMPLE_RATE
        val = 0.0
        for onset, freq, amp, decay in notes:
            if t >= onset:
                dt = t - onset
                val += amp * min(1.0, dt / 0.025) * math.exp(-decay * dt) * (
                    0.8 * math.sin(2.0 * math.pi * freq * dt)
                    + 0.2 * math.sin(4.0 * math.pi * freq * dt)
                )
        if i < fade_in:
            val *= i / max(1, fade_in)
        elif i > total_samples - fade_out:
            val *= max(0.0, (total_samples - i) / max(1, fade_out))
        struct.pack_into("<h", frames, i * 2, max(-32767, min(32767, int(val * 32767))))

    with wave.open(str(dst_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(_WAV_SAMPLE_RATE)
        wf.writeframes(frames)
    return total_samples / float(_WAV_SAMPLE_RATE)


async def _concat_wavs(ffmpeg: str, wav_paths: list[Path], out_wav: Path, list_file: Path) -> None:
    # Escape single quotes and always write forward-slash absolute paths for Win/Linux portability
    lines = [f"file '{p.resolve().as_posix().replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for p in wav_paths]
    list_file.write_text("\n".join(lines), encoding="utf-8")
    await _run_cmd(
        [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(list_file), "-c", "copy", str(out_wav)],
        label="ffmpeg concat wav",
    )


async def stitch_podcast_audio(
    *,
    turns: list[ScriptTurn],
    turn_chunk_files: list[list[Path]],
    work_dir: Path,
    output_mp3: Path,
    add_intro_outro: bool = True,
) -> StitchResult:
    """Stitch synthesized chunk MP3s into a mastered podcast MP3 with exact turn timestamps."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg or not shutil.which("ffprobe"):
        raise RuntimeError("FFmpeg / FFprobe not found on system PATH")
    if len(turns) != len(turn_chunk_files):
        raise ValueError("Turns count does not match synthesized chunk files count")

    wav_dir = work_dir / "wav"
    wav_dir.mkdir(parents=True, exist_ok=True)

    # Reusable stdlib silence clips (instant, zero FFmpeg spawns)
    pause_chunk_wav = wav_dir / "pause_chunk.wav"
    pause_same_wav = wav_dir / "pause_same.wav"
    pause_switch_wav = wav_dir / "pause_switch.wav"
    pause_chunk_dur = write_silence_wav(0.16, pause_chunk_wav)
    pause_same_dur = write_silence_wav(0.28, pause_same_wav)
    pause_switch_dur = write_silence_wav(0.42, pause_switch_wav)

    # Transcode all MP3 chunks to uniform 24kHz mono PCM WAV in bounded parallel + optional chimes
    sem = asyncio.Semaphore(_CHUNK_TRANSCODE_CONCURRENCY)
    turn_wav_groups: list[list[Path]] = []
    tasks: list[asyncio.Future[object] | asyncio.Coroutine[object, object, object]] = []
    for turn_idx, chunk_mp3s in enumerate(turn_chunk_files):
        group: list[Path] = []
        for c_idx, mp3_path in enumerate(chunk_mp3s):
            wav_path = wav_dir / f"t{turn_idx:03d}_c{c_idx:03d}.wav"
            group.append(wav_path)
            tasks.append(_normalize_to_wav(ffmpeg, mp3_path, wav_path, sem))
        turn_wav_groups.append(group)

    intro_wav = wav_dir / "intro.wav"
    outro_wav = wav_dir / "outro.wav"
    if add_intro_outro:
        tasks.append(asyncio.to_thread(_write_studio_chime_wav_sync, intro_wav, outro=False))
        tasks.append(asyncio.to_thread(_write_studio_chime_wav_sync, outro_wav, outro=True))

    await asyncio.gather(*tasks)

    timeline_wavs: list[Path] = []
    cursor_sec = 0.0

    if add_intro_outro:
        intro_dur = read_wav_duration_seconds(intro_wav)
        timeline_wavs.extend([intro_wav, pause_same_wav])
        cursor_sec += intro_dur + pause_same_dur

    timed_turns: list[ScriptTurn] = []
    custom_pause_cache: dict[float, tuple[Path, float]] = {}

    for turn_idx, (turn, chunk_wavs) in enumerate(zip(turns, turn_wav_groups, strict=True)):
        if not chunk_wavs:
            continue

        turn_dur = 0.0
        for idx, cw in enumerate(chunk_wavs):
            timeline_wavs.append(cw)
            turn_dur += read_wav_duration_seconds(cw)
            if idx + 1 < len(chunk_wavs):
                timeline_wavs.append(pause_chunk_wav)
                turn_dur += pause_chunk_dur

        timed_turns.append(
            turn.model_copy(
                update={
                    "start_sec": round(cursor_sec, 2),
                    "end_sec": round(cursor_sec + turn_dur, 2),
                    "duration_sec": round(turn_dur, 2),
                }
            )
        )
        cursor_sec += turn_dur

        if turn_idx + 1 < len(turns):
            if turn.pause_after_sec and turn.pause_after_sec > 0.45:
                key = round(turn.pause_after_sec, 3)
                if key not in custom_pause_cache:
                    cp_wav = wav_dir / f"pause_custom_{key:.3f}.wav"
                    custom_pause_cache[key] = (cp_wav, write_silence_wav(key, cp_wav))
                cp_wav, cp_dur = custom_pause_cache[key]
                timeline_wavs.append(cp_wav)
                cursor_sec += cp_dur
            elif turns[turn_idx + 1].speaker_id != turn.speaker_id:
                timeline_wavs.append(pause_switch_wav)
                cursor_sec += pause_switch_dur
            else:
                timeline_wavs.append(pause_same_wav)
                cursor_sec += pause_same_dur

    if add_intro_outro:
        timeline_wavs.extend([pause_same_wav, outro_wav])

    master_wav = wav_dir / "master.wav"
    await _concat_wavs(ffmpeg, timeline_wavs, master_wav, wav_dir / "list_master.txt")

    output_mp3.parent.mkdir(parents=True, exist_ok=True)
    await _run_cmd(
        [
            ffmpeg,
            "-y",
            "-i",
            str(master_wav),
            "-af",
            "loudnorm=I=-16:TP=-1.5:LRA=11",
            "-ar",
            "44100",
            "-ac",
            "2",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "192k",
            str(output_mp3),
        ],
        label="ffmpeg master mp3",
    )

    final_dur = await probe_duration_seconds(output_mp3)
    return StitchResult(
        output_path=output_mp3,
        duration_sec=round(final_dur, 2),
        size_bytes=output_mp3.stat().st_size,
        timed_turns=timed_turns,
    )
