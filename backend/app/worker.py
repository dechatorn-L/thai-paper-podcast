"""Standalone ARQ Redis workers for distributed container deployments.

`arq app.worker.TextWorkerSettings` reads documents and writes scripts, then hands each job over to
`arq app.worker.AudioWorkerSettings`. `arq app.worker.WorkerSettings` does both in one process.
"""

from __future__ import annotations

import asyncio
import logging
import signal
from collections.abc import Coroutine
from functools import partial
from typing import Any

from arq import Retry
from arq.connections import RedisSettings
from arq.worker import create_worker
from prometheus_client import start_http_server

from app.config import get_settings
from app.database import create_job_store
from app.events import publish_progress
from app.metrics import JOBS_COMPLETED
from app.models import GenerationConfig, JobStatus, ScriptTurn
from app.queue import AUDIO_QUEUE, TEXT_QUEUE, reveal_key
from app.services.pipeline import FINISHED, run_audio_stage, run_resynthesize_pipeline
from app.services.text_stage import run_text_stage
from app.storage import KEY_SHARE, StorageUnavailable, create_input_storage

logger = logging.getLogger(__name__)

JOB_TIMEOUT_SEC = 600  # for one try of one stage
MAX_TRIES = 3  # of one stage, including tries cut short because the worker stopped
RETRY_WAIT_SEC = 10


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    store = create_job_store(settings)
    await store.init()
    store.publish = partial(publish_progress, ctx["redis"])
    ctx["settings"] = settings
    ctx["store"] = store
    if settings.worker_metrics_port:
        try:
            start_http_server(settings.worker_metrics_port)
        except OSError as exc:  # port taken, e.g. a second worker on this machine
            logger.warning("Worker metrics are off, port %s: %s", settings.worker_metrics_port, exc)


async def shutdown(ctx: dict[str, Any]) -> None:
    await ctx["store"].close()


async def _fail(ctx: dict[str, Any], job_id: str, stage_message: str, error: str) -> None:
    JOBS_COMPLETED.labels(status="failed").inc()
    await ctx["store"].update_progress(
        job_id, status=JobStatus.FAILED, progress=100, stage_message=stage_message, error=error
    )


async def _run_stage(ctx: dict[str, Any], job_id: str, stage: Coroutine[Any, Any, None]) -> None:
    """Run one try of a stage. Stages record final failures themselves; an error that gets here is retried."""
    job_try = ctx.get("job_try", 1)
    if job_try > MAX_TRIES:
        stage.close()
        progress = await ctx["store"].get_job_progress(job_id)
        if progress and progress["status"] not in FINISHED:
            logger.error("Job %s did not finish in %s tries", job_id, MAX_TRIES)
            await _fail(
                ctx, job_id, "ทำงานไม่สำเร็จ", f"ลองครบ {MAX_TRIES} ครั้งแล้วยังไม่สำเร็จ กรุณาสร้างตอนนี้ใหม่อีกครั้ง"
            )
        return

    deadline = asyncio.timeout(JOB_TIMEOUT_SEC)
    try:
        async with deadline:
            await stage
    except Exception as exc:
        if not deadline.expired():
            raise Retry(defer=RETRY_WAIT_SEC * job_try) from exc
        # Recorded here, because ARQ's own timeout only cancels the job, like a worker restart.
        logger.error("Job %s exceeded %s s", job_id, JOB_TIMEOUT_SEC)
        await _fail(
            ctx,
            job_id,
            "ใช้เวลาประมวลผลนานเกินกำหนด",
            f"งานใช้เวลาเกิน {JOB_TIMEOUT_SEC} วินาทีจึงถูกหยุด ลองลดความยาวตอนหรือใช้เสียง Edge",
        )


async def arq_run_podcast(
    ctx: dict[str, Any],
    *,
    job_id: str,
    source_type: str,
    source_name: str,
    config_dict: dict[str, Any],
    raw_text: str | None = None,
    pdf_path: str | None = None,
    pdf_paths: list[tuple[str, str]] | None = None,
) -> None:
    inputs = create_input_storage(ctx["settings"])
    if hidden_key := config_dict.get("llm_api_key"):
        try:
            key = reveal_key(hidden_key, await inputs.read_input(job_id, KEY_SHARE))
        except (FileNotFoundError, StorageUnavailable) as exc:
            logger.warning("Job %s runs without the user's API key: %s", job_id, exc)
            key = None
        config_dict = {**config_dict, "llm_api_key": key}
    config = GenerationConfig.model_validate(config_dict)

    async def _write_script_then_queue_audio() -> None:
        if await run_text_stage(
            job_id=job_id,
            source_type=source_type,
            source_name=source_name,
            config=config,
            store=ctx["store"],
            settings=ctx["settings"],
            raw_text=raw_text,
            pdf_path=pdf_path,
            pdf_paths=pdf_paths,
        ):
            # ARQ ignores a second job with the same ID, which this job queues if it is stopped after this line.
            await ctx["redis"].enqueue_job(
                "arq_run_audio_stage", _queue_name=AUDIO_QUEUE, _job_id=f"{job_id}:audio", job_id=job_id
            )

    await _run_stage(ctx, job_id, _write_script_then_queue_audio())
    try:
        await inputs.delete_inputs(job_id)  # not in a finally: ARQ retries a cancelled job and needs them
    except StorageUnavailable:
        logger.warning("The inputs of job %s stay in S3 until the episode is deleted", job_id)


async def arq_run_audio_stage(ctx: dict[str, Any], *, job_id: str) -> None:
    stage = run_audio_stage(
        job_id=job_id,
        store=ctx["store"],
        settings=ctx["settings"],
        may_retry=ctx.get("job_try", 1) < MAX_TRIES,
    )
    await _run_stage(ctx, job_id, stage)


async def arq_run_resynthesize(
    ctx: dict[str, Any],
    *,
    job_id: str,
    title: str,
    turns_dicts: list[dict[str, Any]],
    config_dict: dict[str, Any],
) -> None:
    turns = [ScriptTurn.model_validate(item) for item in turns_dicts]
    stage = run_resynthesize_pipeline(
        job_id=job_id,
        title=title,
        turns=turns,
        config=GenerationConfig.model_validate(config_dict),
        store=ctx["store"],
        settings=ctx["settings"],
        may_retry=ctx.get("job_try", 1) < MAX_TRIES,
    )
    await _run_stage(ctx, job_id, stage)


# Dicts, because ARQ does not see settings that a class inherits.
_SHARED_SETTINGS = {
    "on_startup": startup,
    "on_shutdown": shutdown,
    "redis_settings": RedisSettings.from_dsn(get_settings().redis_url),
    "keep_result": 0,  # ARQ would store the whole document with the result, and nothing reads it
    "job_timeout": JOB_TIMEOUT_SEC + 30,  # backstop, must stay above the deadline that records the failure
    "max_tries": MAX_TRIES + 1,  # ARQ drops a job without a word after this; the extra try records the failure
}

TextWorkerSettings = {
    **_SHARED_SETTINGS,
    "queue_name": TEXT_QUEUE,
    "functions": [arq_run_podcast],
    "max_jobs": 4,
}

AudioWorkerSettings = {
    **_SHARED_SETTINGS,
    "queue_name": AUDIO_QUEUE,
    "functions": [arq_run_audio_stage, arq_run_resynthesize],
    "max_jobs": 2,
}


async def start_both(ctx: dict[str, Any]) -> None:
    """ARQ workers read one queue each, so the text worker runs an audio worker beside itself."""

    def _on_audio_worker_end(task: asyncio.Task[None]) -> None:
        if not task.cancelled():
            logger.error("The audio worker crashed, stopping the text worker too", exc_info=task.exception())
            signal.raise_signal(signal.SIGTERM)

    await startup(ctx)
    ctx["audio_worker"] = create_worker(
        AudioWorkerSettings, ctx=dict(ctx), on_startup=None, on_shutdown=None, handle_signals=False
    )
    ctx["audio_task"] = asyncio.create_task(ctx["audio_worker"].async_run())
    ctx["audio_task"].add_done_callback(_on_audio_worker_end)


async def stop_both(ctx: dict[str, Any]) -> None:
    await ctx["audio_worker"].close()
    await shutdown(ctx)


WorkerSettings = {**TextWorkerSettings, "on_startup": start_both, "on_shutdown": stop_both}
