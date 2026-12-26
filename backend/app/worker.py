"""Standalone ARQ Redis Worker for distributed container deployments (`arq app.worker.WorkerSettings`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from arq.connections import RedisSettings

from app.config import get_settings
from app.database import JobStore
from app.models import GenerationConfig, ScriptTurn
from app.services.pipeline import run_podcast_pipeline, run_resynthesize_pipeline


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    store = JobStore(settings.db_path)
    await store.init()
    ctx["settings"] = settings
    ctx["store"] = store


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
    await run_podcast_pipeline(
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
    await run_resynthesize_pipeline(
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


class WorkerSettings:
    functions = [arq_run_podcast, arq_run_resynthesize]
    on_startup = startup
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_jobs = 3
    job_timeout = 600
