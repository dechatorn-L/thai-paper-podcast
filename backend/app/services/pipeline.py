"""Audio half of the pipeline (TTS -> FFmpeg -> Storage), and what it shares with the text half in text_stage.py."""

from __future__ import annotations

import asyncio
import logging
import shutil
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from app.config import Settings
from app.database import JobStore
from app.metrics import ACTIVE_JOBS, AUDIO_RTF, JOBS_COMPLETED, STAGE_LATENCY_SECONDS
from app.models import (
    GenerationConfig,
    JobStatus,
    PipelineMetrics,
    ScriptTurn,
    StageTiming,
)
from app.services.audio_stitcher import stitch_podcast_audio
from app.services.thai_text_engine import chunk_text_smart
from app.services.tts_engine import synthesize_chunk
from app.storage import create_storage

logger = logging.getLogger(__name__)

FINISHED = (JobStatus.COMPLETED, JobStatus.FAILED)
SYNTH_START_PCT = 45


def record_stage(stages: list[StageTiming], stage: str, started: float) -> None:
    elapsed = time.perf_counter() - started
    STAGE_LATENCY_SECONDS.labels(stage=stage).observe(elapsed)
    stages.append(StageTiming(stage=stage, duration_ms=round(elapsed * 1000, 1)))


@asynccontextmanager
async def pipeline_guard(
    job_id: str, store: JobStore, settings: Settings, fail_message: str, *, may_retry: bool = False
) -> AsyncIterator[None]:
    """Record a failed job. With may_retry the job waits for another try instead, and the caller sees the error."""
    ACTIVE_JOBS.inc()
    try:
        yield
    except Exception as exc:
        logger.exception("%s (job_id=%s)", fail_message, job_id)
        if may_retry:
            await store.update_progress(
                job_id,
                status=JobStatus.SYNTHESIZING,
                progress=SYNTH_START_PCT,
                stage_message="สังเคราะห์เสียงไม่สำเร็จ กำลังรอลองใหม่...",
            )
            raise
        JOBS_COMPLETED.labels(status="failed").inc()
        await store.update_progress(
            job_id,
            status=JobStatus.FAILED,
            progress=100,
            stage_message=fail_message,
            error=str(exc),
        )
    finally:
        ACTIVE_JOBS.dec()
        job_dir = settings.jobs_dir / job_id
        for temp_dir in ("tts_chunks", "work"):
            shutil.rmtree(job_dir / temp_dir, ignore_errors=True)
        if settings.worker_has_own_disk:  # the audio is on S3 by now, and nobody else can read this disk
            shutil.rmtree(job_dir, ignore_errors=True)


async def _synthesize_and_stitch(
    *,
    job_id: str,
    title: str,
    turns: list[ScriptTurn],
    config: GenerationConfig,
    text_metrics: PipelineMetrics,
    store: JobStore,
    settings: Settings,
    started_at: float,
) -> None:
    requested_tts_engine = config.tts_engine or settings.tts_engine
    stages = list(text_metrics.stages)
    job_dir = settings.jobs_dir / job_id
    chunks_dir = job_dir / "tts_chunks"
    chunks_dir.mkdir(parents=True, exist_ok=True)

    synth_items: list[tuple[str, ScriptTurn, Path]] = []
    turn_chunk_files: list[list[Path]] = []
    for t_idx, turn in enumerate(turns):
        files_for_turn: list[Path] = []
        for c_idx, chunk_text in enumerate(turn.chunks or [turn.tts_text]):
            if not chunk_text.strip():
                continue
            out_file = chunks_dir / f"turn_{t_idx:03d}_chunk_{c_idx:03d}.mp3"
            files_for_turn.append(out_file)
            synth_items.append((chunk_text, turn, out_file))
        turn_chunk_files.append(files_for_turn)

    total_chunks = len(synth_items)
    if total_chunks == 0:
        raise ValueError("สคริปต์ไม่มีข้อความสำหรับสังเคราะห์เสียง")

    t_synth = time.perf_counter()
    await store.update_progress(
        job_id,
        status=JobStatus.SYNTHESIZING,
        progress=SYNTH_START_PCT,
        stage_message=f"กำลังสังเคราะห์เสียงด้วย {requested_tts_engine.upper()} (0/{total_chunks} ชิ้นส่วน)...",
        script_turns=turns,
    )

    # Local GPU VoiceStudio runs sequentially (semaphore=1) to avoid CUDA OOM on consumer GPUs
    concurrency = 1 if requested_tts_engine == "voicestudio" else max(1, settings.tts_concurrency)
    semaphore = asyncio.Semaphore(concurrency)
    completed_count = 0
    progress_lock = asyncio.Lock()
    engines_used: set[str] = set()
    tts_fallback_triggered = False

    async def _worker(text: str, turn: ScriptTurn, out_file: Path) -> None:
        nonlocal completed_count, tts_fallback_triggered
        outcome = await synthesize_chunk(
            text=text,
            voice=turn.voice,
            speaking_rate=config.speaking_rate,
            output_path=out_file,
            engine=requested_tts_engine,
            settings=settings,
            semaphore=semaphore,
            host_edge_voice=(
                settings.default_host_b_voice
                if turn.speaker_id == "host_b"
                else settings.default_host_a_voice
            ),
        )
        async with progress_lock:
            engines_used.add(outcome.engine_used)
            tts_fallback_triggered = tts_fallback_triggered or outcome.fallback_triggered
            completed_count += 1
            pct = SYNTH_START_PCT + int((completed_count / total_chunks) * 38)
            await store.update_progress(
                job_id,
                status=JobStatus.SYNTHESIZING,
                progress=pct,
                stage_message=(
                    f"กำลังสังเคราะห์เสียง {outcome.engine_used.upper()} "
                    f"({completed_count}/{total_chunks} ชิ้นส่วน)..."
                ),
            )

    tasks = [asyncio.create_task(_worker(*item)) for item in synth_items]
    try:
        await asyncio.gather(*tasks)
    finally:
        # gather() leaves the other chunks running after one fails; they would set a failed job back
        # to "synthesizing" and recreate the working folder.
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    record_stage(stages, "synthesizing", t_synth)

    t_stitch = time.perf_counter()
    await store.update_progress(
        job_id,
        status=JobStatus.STITCHING,
        progress=88,
        stage_message="กำลังรวมเสียง ปรับความดังระดับพอดแคสต์ (-16 LUFS) ด้วย FFmpeg...",
    )

    stitch_res = await stitch_podcast_audio(
        turns=turns,
        turn_chunk_files=turn_chunk_files,
        work_dir=job_dir / "work",
        output_mp3=job_dir / "podcast.mp3",
        add_intro_outro=config.add_intro_outro,
    )
    record_stage(stages, "stitching", t_stitch)

    if await store.get_job_progress(job_id) is None:
        logger.info("Job %s was deleted while it ran; not storing its audio", job_id)
        return
    stored_ref = await create_storage(settings).store_audio(job_id, stitch_res.output_path)

    # Work only: time spent waiting for an audio worker says nothing about how fast the pipeline is.
    total_sec = round(text_metrics.total_duration_sec + time.perf_counter() - started_at, 2)
    rtf = round(total_sec / max(0.1, stitch_res.duration_sec), 3)
    AUDIO_RTF.observe(rtf)

    effective_tts = (
        ",".join(sorted(engines_used)) if engines_used else requested_tts_engine
    )
    metrics = text_metrics.model_copy(
        update={
            "total_duration_sec": total_sec,
            "audio_duration_sec": stitch_res.duration_sec,
            "real_time_factor": rtf,
            "total_chunks": total_chunks,
            "total_turns": len(stitch_res.timed_turns),
            "tts_engine_used": effective_tts,
            "tts_fallback_triggered": tts_fallback_triggered,
            "stages": stages,
        }
    )

    await store.update_progress(
        job_id,
        status=JobStatus.COMPLETED,
        progress=100,
        stage_message="สร้างพอดแคสต์เสร็จสมบูรณ์ พร้อมรับฟังและดาวน์โหลด!",
        title=title,
        script_turns=stitch_res.timed_turns,
        audio_path=stored_ref,
        audio_duration_sec=stitch_res.duration_sec,
        audio_size_bytes=stitch_res.size_bytes,
        metrics=metrics,
    )
    JOBS_COMPLETED.labels(status="completed").inc()


async def run_audio_stage(
    *, job_id: str, store: JobStore, settings: Settings, may_retry: bool = False
) -> None:
    """Turn the script that run_text_stage saved into the finished episode."""
    started_at = time.perf_counter()
    job = await store.get_job(job_id)
    if job is None or job.status in FINISHED:
        return  # deleted while it waited, or an earlier try got this far before its worker stopped

    async with pipeline_guard(
        job_id, store, settings, "เกิดข้อผิดพลาดระหว่างสร้างพอดแคสต์", may_retry=may_retry
    ):
        await _synthesize_and_stitch(
            job_id=job_id,
            title=job.title,
            turns=job.script_turns,
            config=GenerationConfig.model_validate(job.config),
            text_metrics=job.metrics,
            store=store,
            settings=settings,
            started_at=started_at,
        )


async def run_resynthesize_pipeline(
    *,
    job_id: str,
    title: str,
    turns: list[ScriptTurn],
    config: GenerationConfig,
    store: JobStore,
    settings: Settings,
    may_retry: bool = False,
) -> None:
    """Re-normalize edited turns and re-synthesize audio cleanly."""
    started_at = time.perf_counter()
    progress = await store.get_job_progress(job_id)
    if progress is None or progress["status"] in FINISHED:
        return  # as in run_audio_stage
    stages: list[StageTiming] = []

    async with pipeline_guard(
        job_id, store, settings, "เกิดข้อผิดพลาดระหว่างสังเคราะห์เสียงใหม่", may_retry=may_retry
    ):
        merged_pronunciations = {
            **(await store.get_pronunciation_dict()),
            **config.custom_pronunciations,
        }

        t_clean = time.perf_counter()
        normalized_turns: list[ScriptTurn] = []
        for idx, turn in enumerate(turns):
            processed = chunk_text_smart(
                turn.raw_text,
                max_chunk_chars=config.max_chunk_chars,
                strip_citations=config.strip_citations,
                custom_pronunciations=merged_pronunciations,
            )
            chunks = [c.normalized_text for c in processed.chunks if c.normalized_text]
            tts_text = " ".join(chunks) if chunks else turn.raw_text
            normalized_turns.append(
                turn.model_copy(
                    update={
                        "index": idx,
                        "tts_text": tts_text,
                        "chunks": chunks or [tts_text],
                        "start_sec": None,
                        "end_sec": None,
                        "duration_sec": None,
                    }
                )
            )
        stages.append(StageTiming(stage="cleaning", duration_ms=round((time.perf_counter() - t_clean) * 1000, 1)))

        await _synthesize_and_stitch(
            job_id=job_id,
            title=title,
            turns=normalized_turns,
            config=config,
            text_metrics=PipelineMetrics(
                llm_used="edited_script",
                source_chars=sum(len(t.raw_text) for t in normalized_turns),
                stages=stages,
            ),
            store=store,
            settings=settings,
            started_at=started_at,
        )
