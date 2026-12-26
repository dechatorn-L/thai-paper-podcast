"""Standalone ARQ Redis Worker for distributed container deployments (`arq app.worker.WorkerSettings`)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from pathlib import Path
from typing import Any

from arq.connections import RedisSettings

from app.config import get_settings
from app.database import JobStore
from app.metrics import JOBS_COMPLETED
from app.models import GenerationConfig, JobStatus, ScriptTurn
from app.services.pipeline import run_podcast_pipeline, run_resynthesize_pipeline

logger = logging.getLogger(__name__)

JOB_TIMEOUT_SEC = 600


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    store = JobStore(settings.db_path)
    await store.init()
    ctx["settings"] = settings
    ctx["store"] = store


async def _run_with_deadline(
    ctx: dict[str, Any], job_id: str, pipeline: Coroutine[Any, Any, None]
) -> None:
    """Record a timed-out job as failed; ARQ's own timeout only cancels it, like a worker restart."""
    try:
        async with asyncio.timeout(JOB_TIMEOUT_SEC):
            await pipeline
    except TimeoutError:
        logger.error("Job %s exceeded %s s", job_id, JOB_TIMEOUT_SEC)
        JOBS_COMPLETED.labels(status="failed").inc()
        await ctx["store"].update_progress(
            job_id,
            status=JobStatus.FAILED,
            progress=100,
            stage_message="ใช้เวลาประมวลผลนานเกินกำหนด",
            error=f"งานใช้เวลาเกิน {JOB_TIMEOUT_SEC} วินาทีจึงถูกหยุด ลองลดความยาวตอนหรือใช้เสียง Edge",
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
    config = GenerationConfig.model_validate(config_dict)
    pipeline = run_podcast_pipeline(
        job_id=job_id,
        source_type=source_type,
        source_name=source_name,
        config=config,
        store=ctx["store"],
        settings=ctx["settings"],
        raw_text=raw_text,
        pdf_path=Path(pdf_path) if pdf_path else None,
        pdf_paths=[(name, Path(p)) for name, p in pdf_paths] if pdf_paths else None,
    )
    await _run_with_deadline(ctx, job_id, pipeline)


async def arq_run_resynthesize(
    ctx: dict[str, Any],
    *,
    job_id: str,
    title: str,
    turns_dicts: list[dict[str, Any]],
    speaking_rate: float,
    add_intro_outro: bool,
    tts_engine: str | None = None,
    custom_pronunciations: dict[str, str] | None = None,
) -> None:
    turns = [ScriptTurn.model_validate(item) for item in turns_dicts]
    pipeline = run_resynthesize_pipeline(
        job_id=job_id,
        title=title,
        turns=turns,
        speaking_rate=speaking_rate,
        add_intro_outro=add_intro_outro,
        tts_engine=tts_engine,
        custom_pronunciations=custom_pronunciations,
        store=ctx["store"],
        settings=ctx["settings"],
    )
    await _run_with_deadline(ctx, job_id, pipeline)


class WorkerSettings:
    functions = [arq_run_podcast, arq_run_resynthesize]
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_jobs = 3
    job_timeout = JOB_TIMEOUT_SEC + 30  # backstop, must stay above the deadline that records the failure
