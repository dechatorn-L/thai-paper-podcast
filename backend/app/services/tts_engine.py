"""Pluggable TTS synthesis engines: Microsoft Edge Neural, Local VoiceStudio (VoxCPM2 GPU), and Mock."""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path

import edge_tts
import httpx

from app.config import Settings
from app.metrics import TTS_CHUNKS_SYNTHESIZED, TTS_FALLBACKS
from app.models import TTSEngineStatus, VoiceOption
from app.services.samples import VOICE_OPTIONS

logger = logging.getLogger(__name__)

_EDGE_VOICE_ID_RE = re.compile(r"[a-z]{2,}-[A-Z]{2,}-.+Neural")

# Automatic failover chain when a Microsoft Edge voice endpoint suffers a temporary outage (e.g. WS 1006)
_EDGE_VOICE_FALLBACKS: dict[str, list[str]] = {
    "th-TH-PremwadeeNeural": [
        "en-US-AvaMultilingualNeural",
        "en-US-EmmaMultilingualNeural",
        "th-TH-NiwatNeural",
    ],
    "th-TH-NiwatNeural": [
        "en-US-AndrewMultilingualNeural",
        "en-US-BrianMultilingualNeural",
        "en-US-AvaMultilingualNeural",
    ],
    "en-US-AvaMultilingualNeural": ["en-US-EmmaMultilingualNeural", "th-TH-NiwatNeural"],
    "en-US-AndrewMultilingualNeural": ["th-TH-NiwatNeural", "en-US-BrianMultilingualNeural"],
}
_UNHEALTHY_EDGE_VOICES: dict[str, float] = {}
_UNHEALTHY_TTL_SEC = 300.0

# Short TTL cache to avoid repeated localhost:3900 probes on page boot and /health checks
_VS_PROBE_CACHE: dict[tuple[str, str, str, str], tuple[float, bool, list[VoiceOption]]] = {}
_VS_PROBE_TTL_SEC = 5.0


@dataclass
class SynthesisOutcome:
    engine_used: str
    fallback_triggered: bool = False


def format_edge_rate(speaking_rate: float) -> str:
    """Convert numeric rate (e.g. 1.15, 0.85, 1.0) into Edge-TTS percentage string."""
    pct = round((speaking_rate - 1.0) * 100)
    return f"+{pct}%" if pct >= 0 else f"{pct}%"


def resolve_voicestudio_voice(voice: str, settings: Settings) -> str:
    """Map default Edge voice IDs to configured VoiceStudio saved voice profiles."""
    if voice in (settings.default_host_a_voice, "th-TH-PremwadeeNeural"):
        return settings.voicestudio_host_a_voice
    if voice in (settings.default_host_b_voice, "th-TH-NiwatNeural"):
        return settings.voicestudio_host_b_voice
    return voice or settings.voicestudio_host_a_voice


def _is_valid_audio_bytes(data: bytes) -> bool:
    return len(data) >= 256 and not data[:16].lstrip().startswith((b"{", b"[", b"<"))


async def _convert_audio_to_mp3(src_path: Path, dst_mp3: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg binary is required to transcode VoiceStudio WAV to MP3")
    proc = await asyncio.create_subprocess_exec(
        ffmpeg, "-y", "-i", str(src_path), "-c:a", "libmp3lame", "-b:a", "192k", str(dst_mp3),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg VoiceStudio transcode failed: {stderr.decode(errors='ignore')[-400:]}")


async def _finalize_wav_output(tmp_wav: Path, output_path: Path) -> None:
    try:
        if output_path.suffix.lower() == ".wav":
            tmp_wav.replace(output_path)
        else:
            await _convert_audio_to_mp3(tmp_wav, output_path)
    finally:
        if tmp_wav.exists() and tmp_wav != output_path:
            tmp_wav.unlink(missing_ok=True)


async def _synthesize_voicestudio_http(
    text: str, voice: str, speaking_rate: float, output_path: Path, settings: Settings
) -> None:
    """Call local VoiceStudio OpenAI-compatible REST API (`POST /v1/audio/speech`, VoxCPM2)."""
    url = settings.voicestudio_url.rstrip("/") + "/v1/audio/speech"
    payload = {
        "model": settings.voicestudio_engine or "voxcpm2",
        "voice": voice,
        "input": text,
        "response_format": "wav",
        "speed": round(speaking_rate, 2),
    }
    async with httpx.AsyncClient(timeout=settings.voicestudio_timeout_sec) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        audio_bytes = resp.content

    if not _is_valid_audio_bytes(audio_bytes):
        raise RuntimeError("VoiceStudio REST API returned invalid or empty audio payload")

    tmp_wav = output_path.with_suffix(".vs.wav")
    tmp_wav.write_bytes(audio_bytes)
    await _finalize_wav_output(tmp_wav, output_path)


async def _synthesize_voicestudio_cli(
    text: str, voice: str, speaking_rate: float, output_path: Path, settings: Settings
) -> None:
    """Invoke local VoiceStudio CLI (`voicestudio speak`) using installed VoxCPM2 engine."""
    cli = shutil.which("voicestudio")
    if not cli:
        raise RuntimeError("voicestudio CLI binary not found on PATH")

    tmp_wav = output_path.with_suffix(".vs_cli.wav")
    cmd = [
        cli, "--url", settings.voicestudio_url, "speak",
        "--voice", voice,
        "--engine", settings.voicestudio_engine or "voxcpm2",
        "--language", "th",
        "--speed", f"{speaking_rate:.2f}",
        "--overwrite", "-o", str(tmp_wav), text,
    ]
    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    _, stderr = await asyncio.wait_for(proc.communicate(), timeout=settings.voicestudio_timeout_sec)
    if proc.returncode != 0 or not tmp_wav.exists() or tmp_wav.stat().st_size < 256:
        tmp_wav.unlink(missing_ok=True)
        raise RuntimeError(
            f"voicestudio CLI failed (code {proc.returncode}): {stderr.decode(errors='ignore')[-400:]}"
        )
    await _finalize_wav_output(tmp_wav, output_path)


async def _synthesize_voicestudio(
    text: str, voice: str, speaking_rate: float, output_path: Path, settings: Settings
) -> None:
    resolved_voice = resolve_voicestudio_voice(voice, settings)
    try:
        await _synthesize_voicestudio_http(text, resolved_voice, speaking_rate, output_path, settings)
    except Exception as http_exc:
        logger.warning("VoiceStudio HTTP synthesis failed (%s), checking CLI fallback", http_exc)
        if settings.voicestudio_cli_fallback and shutil.which("voicestudio"):
            await _synthesize_voicestudio_cli(
                text, resolved_voice, speaking_rate, output_path, settings
            )
            return
        raise


async def _synthesize_edge(
    text: str, voice: str, speaking_rate: float, output_path: Path, *, retries: int = 2
) -> bool:
    """Synthesize via Edge-TTS with automatic failover to healthy Thai/Multilingual voices on WS outage."""
    primary_voice = voice
    rate_str = format_edge_rate(speaking_rate)

    now = time.monotonic()
    candidates = [
        primary_voice,
        *_EDGE_VOICE_FALLBACKS.get(primary_voice, ["en-US-AvaMultilingualNeural", "th-TH-NiwatNeural"]),
    ]
    deduped = list(dict.fromkeys(candidates))
    healthy = [v for v in deduped if _UNHEALTHY_EDGE_VOICES.get(v, 0.0) <= now]
    ordered_voices = healthy + [v for v in deduped if v not in healthy]

    last_exc: Exception | None = None
    tmp_path = output_path.with_suffix(".edge.tmp.mp3")

    for voice_idx, candidate_voice in enumerate(ordered_voices):
        max_attempts = retries if voice_idx == 0 else 1
        for attempt in range(1, max_attempts + 1):
            try:
                await edge_tts.Communicate(
                    text=text, voice=candidate_voice, rate=rate_str
                ).save(str(tmp_path))
                if tmp_path.exists() and tmp_path.stat().st_size > 256:
                    tmp_path.replace(output_path)
                    used_fallback = candidate_voice != primary_voice
                    if used_fallback:
                        TTS_FALLBACKS.labels(requested_engine="edge_voice").inc()
                    return used_fallback
                raise RuntimeError("Edge-TTS produced an empty audio file")
            except Exception as exc:
                last_exc = exc
                tmp_path.unlink(missing_ok=True)
                logger.warning(
                    "Edge-TTS attempt %d/%d failed for voice=%s: %s",
                    attempt, max_attempts, candidate_voice, exc,
                )
                if "1006" in str(exc) or "ConnectionClosedBeforeAudio" in type(exc).__name__:
                    _UNHEALTHY_EDGE_VOICES[candidate_voice] = time.monotonic() + _UNHEALTHY_TTL_SEC
                    break
                if attempt < max_attempts:
                    await asyncio.sleep(0.5 * attempt)

    raise RuntimeError(f"Edge-TTS synthesis failed across voices {ordered_voices}: {last_exc}")


async def _synthesize_mock(
    text: str, voice: str, speaking_rate: float, output_path: Path
) -> None:
    """Deterministic offline synthetic audio generator via FFmpeg for CI and offline testing."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("ffmpeg binary is required for mock TTS synthesis")

    freq = 392 if ("Premwadee" in voice or "Taokon" in voice) else 293
    duration = max(0.35, min(2.2, (len(text) / 55.0) / max(0.5, speaking_rate)))
    proc = await asyncio.create_subprocess_exec(
        ffmpeg, "-y", "-f", "lavfi",
        "-i", f"sine=frequency={freq}:sample_rate=24000:duration={duration:.3f}",
        "-af", f"volume=0.14,afade=t=in:st=0:d=0.05,afade=t=out:st={max(0.05, duration - 0.06):.3f}:d=0.06",
        "-c:a", "libmp3lame", "-b:a", "128k", str(output_path),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg mock TTS failed: {stderr.decode(errors='ignore')[-400:]}")


async def discover_voicestudio_status(
    settings: Settings, *, bypass_cache: bool = False
) -> tuple[bool, list[VoiceOption]]:
    """Non-blocking cached probe of local VoiceStudio REST backend & installed voices."""
    base_url = settings.voicestudio_url.rstrip("/")
    cache_key = (
        base_url,
        settings.voicestudio_engine,
        settings.voicestudio_host_a_voice,
        settings.voicestudio_host_b_voice,
    )
    now = time.monotonic()
    if not bypass_cache and (cached := _VS_PROBE_CACHE.get(cache_key)):
        expires_at, avail, voices = cached
        if now < expires_at:
            return avail, list(voices)

    discovered_voices: list[VoiceOption] = []
    server_up = False
    try:
        async with httpx.AsyncClient(timeout=0.8) as client:
            if (await client.get(f"{base_url}/health")).status_code == 200:
                server_up = True
                v_resp = await client.get(f"{base_url}/v1/audio/voices")
                if v_resp.status_code == 200:
                    payload = v_resp.json()
                    raw_list = payload.get("voices", payload) if isinstance(payload, dict) else payload
                    if isinstance(raw_list, list):
                        dicts = [item for item in raw_list if isinstance(item, dict)]
                        profiles = [item for item in dicts if item.get("type", "profile") == "profile"]
                        for item in (profiles or dicts)[:20]:
                            vid = str(item.get("id") or item.get("voice_id") or item.get("name") or "").strip()
                            vname = str(item.get("name") or vid).strip()
                            if vid:
                                discovered_voices.append(
                                    VoiceOption(
                                        id=vname or vid,
                                        label=f"{vname} (VoiceStudio · {settings.voicestudio_engine})",
                                        gender="neutral",
                                        locale=str(item.get("language") or "th").strip(),
                                        description=f"Local GPU voice profile (ID: {vid}) via openbmb/VoxCPM2",
                                        engine="voicestudio",
                                    )
                                )
    except Exception:
        server_up = False

    if not discovered_voices:
        discovered_voices = [
            VoiceOption(
                id=settings.voicestudio_host_a_voice,
                label=f"{settings.voicestudio_host_a_voice} (VoiceStudio · VoxCPM2)",
                gender="neutral",
                locale="th-TH",
                description="Saved local Thai voice profile in VoiceStudio (48kHz Apache-2.0 VoxCPM2)",
                engine="voicestudio",
            ),
            VoiceOption(
                id=settings.voicestudio_host_b_voice,
                label=f"{settings.voicestudio_host_b_voice} (VoiceStudio · VoxCPM2)",
                gender="neutral",
                locale="en-TH",
                description="Secondary local VoiceStudio profile for 2-Host co-hosting",
                engine="voicestudio",
            ),
        ]

    available = server_up or shutil.which("voicestudio") is not None
    _VS_PROBE_CACHE[cache_key] = (now + _VS_PROBE_TTL_SEC, available, list(discovered_voices))
    return available, discovered_voices


async def list_tts_engines(settings: Settings) -> list[TTSEngineStatus]:
    vs_ready, vs_voices = await discover_voicestudio_status(settings)
    return [
        TTSEngineStatus(
            id="edge",
            label="Microsoft Edge Neural TTS (Cloud · Free)",
            available=True,
            model="th-TH-PremwadeeNeural / th-TH-NiwatNeural",
            description="เสียง Neural ภาษาไทยคุณภาพดี รันได้ทันทีโดยไม่ต้องใช้ GPU (Default)",
            voices=VOICE_OPTIONS,
        ),
        TTSEngineStatus(
            id="voicestudio",
            label="VoiceStudio Local GPU TTS (openbmb/VoxCPM2)",
            available=vs_ready,
            model=f"{settings.voicestudio_engine} (Apache-2.0 · 48kHz CUDA)",
            description=(
                "โมเดล TTS โอเพนซอร์สบน GPU เครื่องคุณเองจาก VoiceStudio (cutcut) "
                "รองรับโคลนเสียงไทย-อังกฤษ 48kHz ออฟไลน์ 100% (สลับกลับ Edge อัตโนมัติหากปิดแอปอยู่)"
            ),
            endpoint=settings.voicestudio_url,
            voices=vs_voices,
        ),
        TTSEngineStatus(
            id="mock",
            label="Offline FFmpeg Synthetic Tone (CI / Test)",
            available=shutil.which("ffmpeg") is not None,
            model="ffmpeg-lavfi-sine",
            description="โหมดสังเคราะห์เสียงจำลองแบบออฟไลน์ 100% สำหรับทดสอบ CI และ Load Testing",
            voices=VOICE_OPTIONS,
        ),
    ]


async def synthesize_chunk(
    *,
    text: str,
    voice: str,
    speaking_rate: float,
    output_path: Path,
    engine: str = "edge",
    settings: Settings | None = None,
    semaphore: asyncio.Semaphore | None = None,
    host_edge_voice: str = "th-TH-PremwadeeNeural",
) -> SynthesisOutcome:
    """Synthesize a single normalized text chunk into an MP3 file with graceful fallback.

    Edge does not know VoiceStudio profile names, so those chunks use `host_edge_voice` there.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    clean_text = text.strip()
    if not clean_text:
        raise ValueError("Cannot synthesize empty text chunk")

    edge_voice = voice if _EDGE_VOICE_ID_RE.fullmatch(voice) else host_edge_voice

    async def _run() -> SynthesisOutcome:
        if engine == "mock":
            await _synthesize_mock(clean_text, voice, speaking_rate, output_path)
            TTS_CHUNKS_SYNTHESIZED.labels(engine="mock").inc()
            return SynthesisOutcome(engine_used="mock")

        if engine == "voicestudio":
            cfg = settings or Settings()
            try:
                await _synthesize_voicestudio(clean_text, voice, speaking_rate, output_path, cfg)
                TTS_CHUNKS_SYNTHESIZED.labels(engine="voicestudio").inc()
                return SynthesisOutcome(engine_used="voicestudio")
            except Exception as exc:
                logger.warning(
                    "VoiceStudio TTS unavailable (%s); falling back gracefully to Edge-TTS", exc
                )
                TTS_FALLBACKS.labels(requested_engine="voicestudio").inc()
                fallback_engine = "mock" if cfg.tts_engine == "mock" else "edge"
                if fallback_engine == "mock":
                    await _synthesize_mock(clean_text, voice, speaking_rate, output_path)
                else:
                    await _synthesize_edge(clean_text, edge_voice, speaking_rate, output_path)
                TTS_CHUNKS_SYNTHESIZED.labels(engine=fallback_engine).inc()
                return SynthesisOutcome(engine_used=fallback_engine, fallback_triggered=True)

        voice_fallback = await _synthesize_edge(clean_text, edge_voice, speaking_rate, output_path)
        TTS_CHUNKS_SYNTHESIZED.labels(engine="edge").inc()
        return SynthesisOutcome(engine_used="edge", fallback_triggered=voice_fallback)

    if semaphore is not None:
        async with semaphore:
            return await _run()
    return await _run()
