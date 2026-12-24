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
        [
            ffprobe,
            "-v",
            "quiet",
            "-print_format",
            "json",
            "-show_format",
            str(audio_path),
        ],
        label="ffprobe",
    )
    info = json.loads(raw.decode("utf-8"))
    return float(info["format"]["duration"])


async def _normalize_to_wav(src_path: Path, dst_wav: Path) -> None:
    """Convert any chunk MP3 into uniform 24kHz mono PCM WAV for glitch-free concat."""
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg is not None
    await _run_cmd(
        [
            ffmpeg,
            "-y",
            "-i",
            str(src_path),
            "-ar",
            "24000",
            "-ac",
            "1",
            "-c:a",
            "pcm_s16le",
            str(dst_wav),
        ],
        label="ffmpeg normalize chunk",
    )


async def _generate_silence_wav(duration_sec: float, dst_wav: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg is not None
    await _run_cmd(
        [
            ffmpeg,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=channel_layout=mono:sample_rate=24000",
            "-t",
            f"{duration_sec:.3f}",
            "-c:a",
            "pcm_s16le",
            str(dst_wav),
        ],
        label="ffmpeg silence",
    )


def _write_studio_chime_wav_sync(dst_wav: Path, *, outro: bool = False) -> None:
    """Synthesize a gentle warm studio chime (24kHz mono PCM WAV) with smooth exponential envelope."""
    sample_rate = 24000
    if not outro:
        dur = 1.35
        notes = [
            (0.00, 261.63, 0.13, 2.1),  # C4
            (0.16, 329.63, 0.11, 2.2),  # E4
            (0.32, 392.00, 0.10, 2.3),  # G4
            (0.46, 523.25, 0.08, 2.6),  # C5
        ]
    else:
        dur = 1.25
        notes = [
            (0.00, 392.00, 0.10, 2.4),  # G4
            (0.15, 329.63, 0.10, 2.3),  # E4
            (0.30, 261.63, 0.12, 2.0),  # C4
        ]

    total_samples = int(sample_rate * dur)
    fade_in = int(sample_rate * 0.04)
    fade_out = int(sample_rate * 0.25)

    frames = bytearray(total_samples * 2)
    for i in range(total_samples):
        t = i / sample_rate
        val = 0.0
        for onset, freq, amp, decay in notes:
            if t >= onset:
                dt = t - onset
                attack = min(1.0, dt / 0.025)
                val += amp * attack * math.exp(-decay * dt) * (
                    0.8 * math.sin(2.0 * math.pi * freq * dt)
                    + 0.2 * math.sin(4.0 * math.pi * freq * dt)
                )
        if i < fade_in:
            val *= i / max(1, fade_in)
        elif i > total_samples - fade_out:
            val *= max(0.0, (total_samples - i) / max(1, fade_out))

        sample_int = max(-32767, min(32767, int(val * 32767)))
        struct.pack_into("<h", frames, i * 2, sample_int)

    with wave.open(str(dst_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(frames)


async def _generate_studio_chime_wav(dst_wav: Path, *, outro: bool = False) -> None:
    await asyncio.to_thread(_write_studio_chime_wav_sync, dst_wav, outro=outro)


async def _concat_wavs(wav_paths: list[Path], out_wav: Path, list_file: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg is not None
    lines = []
    for p in wav_paths:
        # Escape single quotes and use forward slashes for FFmpeg concat demuxer portability
        escaped = p.resolve().as_posix().replace("'", "'\\''")
        lines.append(f"file '{escaped}'")
    list_file.write_text("\n".join(lines), encoding="utf-8")

    await _run_cmd(
        [
            ffmpeg,
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_file),
            "-c",
            "copy",
            str(out_wav),
        ],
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
    if not check_ffmpeg_available():
        raise RuntimeError("FFmpeg / FFprobe not found on system PATH")
    if len(turns) != len(turn_chunk_files):
        raise ValueError("Turns count does not match synthesized chunk files count")

    wav_dir = work_dir / "wav"
    wav_dir.mkdir(parents=True, exist_ok=True)

    # Shared reusable pause clips
    pause_chunk_wav = wav_dir / "pause_chunk.wav"
    pause_same_speaker_wav = wav_dir / "pause_same.wav"
    pause_switch_speaker_wav = wav_dir / "pause_switch.wav"
    await asyncio.gather(
        _generate_silence_wav(0.16, pause_chunk_wav),
        _generate_silence_wav(0.28, pause_same_speaker_wav),
        _generate_silence_wav(0.42, pause_switch_speaker_wav),
    )

    timeline_wavs: list[Path] = []
    cursor_sec = 0.0

    if add_intro_outro:
        intro_wav = wav_dir / "intro.wav"
        await _generate_studio_chime_wav(intro_wav, outro=False)
        intro_dur = await probe_duration_seconds(intro_wav)
        timeline_wavs.append(intro_wav)
        timeline_wavs.append(pause_same_speaker_wav)
        cursor_sec += intro_dur + 0.28

    timed_turns: list[ScriptTurn] = []

    for turn_idx, (turn, chunk_mp3s) in enumerate(zip(turns, turn_chunk_files, strict=True)):
        if not chunk_mp3s:
            continue

        # Convert chunks to uniform WAV
        chunk_wavs: list[Path] = []
        for c_idx, mp3_path in enumerate(chunk_mp3s):
            wav_path = wav_dir / f"t{turn_idx:03d}_c{c_idx:03d}.wav"
            await _normalize_to_wav(mp3_path, wav_path)
            chunk_wavs.append(wav_path)

        # Merge chunks of this turn with subtle 160ms breathing pauses
        turn_wav = wav_dir / f"turn_{turn_idx:03d}.wav"
        if len(chunk_wavs) == 1:
            turn_wav = chunk_wavs[0]
        else:
            interleaved: list[Path] = []
            for idx, cw in enumerate(chunk_wavs):
                interleaved.append(cw)
                if idx + 1 < len(chunk_wavs):
                    interleaved.append(pause_chunk_wav)
            await _concat_wavs(interleaved, turn_wav, wav_dir / f"list_turn_{turn_idx:03d}.txt")

        turn_dur = await probe_duration_seconds(turn_wav)
        start_sec = round(cursor_sec, 2)
        end_sec = round(cursor_sec + turn_dur, 2)

        timed_turns.append(
            turn.model_copy(
                update={
                    "start_sec": start_sec,
                    "end_sec": end_sec,
                    "duration_sec": round(turn_dur, 2),
                }
            )
        )

        timeline_wavs.append(turn_wav)
        cursor_sec += turn_dur

        # Add inter-turn pause before next turn
        if turn_idx + 1 < len(turns):
            next_speaker = turns[turn_idx + 1].speaker_id
            if next_speaker != turn.speaker_id:
                timeline_wavs.append(pause_switch_speaker_wav)
                cursor_sec += 0.42
            else:
                timeline_wavs.append(pause_same_speaker_wav)
                cursor_sec += 0.28

    if add_intro_outro:
        outro_wav = wav_dir / "outro.wav"
        await _generate_studio_chime_wav(outro_wav, outro=True)
        timeline_wavs.append(pause_same_speaker_wav)
        timeline_wavs.append(outro_wav)

    master_wav = wav_dir / "master.wav"
    await _concat_wavs(timeline_wavs, master_wav, wav_dir / "list_master.txt")

    # Master to crisp 192kbps podcast MP3 with EBU R128 loudness normalization
    ffmpeg = shutil.which("ffmpeg")
    assert ffmpeg is not None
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
    size_bytes = output_mp3.stat().st_size

    return StitchResult(
        output_path=output_mp3,
        duration_sec=round(final_dur, 2),
        size_bytes=size_bytes,
        timed_turns=timed_turns,
    )
