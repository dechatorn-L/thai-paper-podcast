"""Pluggable Text-to-Speech synthesis engines (Microsoft Edge Neural TTS + Offline Mock)."""

from __future__ import annotations

import asyncio
import logging
import shutil
from pathlib import Path

import edge_tts

from app.metrics import TTS_CHUNKS_SYNTHESIZED

logger = logging.getLogger(__name__)


def format_edge_rate(speaking_rate: float) -> str:
    """Convert numeric rate (e.g. 1.15, 0.85, 1.0) into Edge-TTS percentage string."""
    pct = round((speaking_rate - 1.0) * 100)
    return f"+{pct}%" if pct >= 0 else f"{pct}%"


async def _synthesize_edge(
    text: str,
    voice: str,
    speaking_rate: float,
    output_path: Path,
    *,
    retries: int = 3,
) -> None:
    rate_str = format_edge_rate(speaking_rate)
    last_exc: Exception | None = None

    for attempt in range(1, retries + 1):
        try:
            communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate_str)
            await communicate.save(str(output_path))
            if output_path.exists() and output_path.stat().st_size > 256:
                return
            raise RuntimeError("Edge-TTS produced an empty audio file")
        except Exception as exc:
            last_exc = exc
            logger.warning(
                "Edge-TTS attempt %d/%d failed for voice=%s: %s", attempt, retries, voice, exc
            )
            if attempt < retries:
                await asyncio.sleep(0.6 * attempt)

    raise RuntimeError(f"Edge-TTS synthesis failed after {retries} attempts: {last_exc}")


async def _synthesize_mock(
    text: str,
    voice: str,
    speaking_rate: float,
    output_path: Path,
) -> None:
    """Deterministic offline synthetic audio generator via FFmpeg for CI and offline testing."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg binary is required for mock TTS synthesis")

    # Distinct warm pitch per host voice so duo tracks are audibly distinguishable
    freq = 392 if "Premwadee" in voice else 293
    duration = max(0.35, min(2.2, (len(text) / 55.0) / max(0.5, speaking_rate)))

    cmd = [
        ffmpeg,
        "-y",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency={freq}:sample_rate=24000:duration={duration:.3f}",
        "-af",
        f"volume=0.14,afade=t=in:st=0:d=0.05,afade=t=out:st={max(0.05, duration - 0.06):.3f}:d=0.06",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "128k",
        str(output_path),
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg mock TTS failed: {stderr.decode(errors='ignore')[-400:]}")


async def synthesize_chunk(
    *,
    text: str,
    voice: str,
    speaking_rate: float,
    output_path: Path,
    engine: str = "edge",
    semaphore: asyncio.Semaphore | None = None,
) -> None:
    """Synthesize a single normalized text chunk into an MP3 file."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    clean_text = text.strip()
    if not clean_text:
        raise ValueError("Cannot synthesize empty text chunk")

    async def _run() -> None:
        if engine == "mock":
            await _synthesize_mock(clean_text, voice, speaking_rate, output_path)
            TTS_CHUNKS_SYNTHESIZED.labels(engine="mock").inc()
            return

        await _synthesize_edge(clean_text, voice, speaking_rate, output_path)
        TTS_CHUNKS_SYNTHESIZED.labels(engine="edge").inc()

    if semaphore is not None:
        async with semaphore:
            await _run()
    else:
        await _run()
