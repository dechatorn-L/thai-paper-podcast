"""Dual-mode async job queue: in-process asyncio worker pool (dev) or Redis + ARQ (production)."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from app.config import Settings
from app.database import JobStore
from app.models import GenerationConfig, ScriptTurn
from app.services.pipeline import run_podcast_pipeline, run_resynthesize_pipeline

logger = logging.getLogger(__name__)


@dataclass
class _LocalTask:
    kind: str
    kwargs: dict[str, Any]


class JobQueueManager:
    def __init__(self, settings: Settings, store: JobStore) -> None:
        self.settings = settings
        self.store = store
        self._local_queue: asyncio.Queue[_LocalTask] = asyncio.Queue()
        self._workers: list[asyncio.Task[None]] = []
        self._arq_pool: ArqRedis | None = None

    async def start(self) -> None:
        if self.settings.queue_backend == "redis":
            redis_settings = RedisSettings.from_dsn(self.settings.redis_url)
            self._arq_pool = await create_pool(redis_settings)
            logger.info("JobQueueManager started in REDIS/ARQ mode (%s)", self.settings.redis_url)
        else:
            # The in-memory queue died with the last process, and pasted text and BYOK keys are never
            # saved, so these jobs cannot be resumed.
            # shortcut: assumes one API process per data_dir, use QUEUE_BACKEND=redis to run several.
            interrupted = await self.store.fail_unfinished_jobs(
                stage_message="งานหยุดเพราะเซิร์ฟเวอร์รีสตาร์ต",
                error="เซิร์ฟเวอร์รีสตาร์ตระหว่างประมวลผล กรุณาสร้างตอนนี้ใหม่อีกครั้ง",
            )
            if interrupted:
                logger.warning("Marked %d interrupted job(s) as failed", interrupted)
            for idx in range(max(1, self.settings.local_worker_concurrency)):
                task = asyncio.create_task(self._local_worker_loop(idx), name=f"local-worker-{idx}")
                self._workers.append(task)
            logger.info(
                "JobQueueManager started in LOCAL asyncio mode (workers=%d)", len(self._workers)
            )

    async def stop(self) -> None:
        if self._arq_pool is not None:
            await self._arq_pool.aclose()
            self._arq_pool = None
        for worker in self._workers:
            worker.cancel()
        if self._workers:
            await asyncio.gather(*self._workers, return_exceptions=True)
            self._workers.clear()

    async def is_ready(self) -> bool:
        if self.settings.queue_backend == "redis":
            if self._arq_pool is None:
                return False
            try:
                pong = await self._arq_pool.ping()
                return bool(pong)
            except Exception:
                return False
        return len(self._workers) > 0

    async def _local_worker_loop(self, worker_id: int) -> None:
        logger.debug("Local worker %d ready", worker_id)
        while True:
            task = await self._local_queue.get()
            try:
                if task.kind == "podcast":
                    await run_podcast_pipeline(
                        store=self.store, settings=self.settings, **task.kwargs
                    )
                elif task.kind == "resynth":
                    await run_resynthesize_pipeline(
                        store=self.store, settings=self.settings, **task.kwargs
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Unhandled error inside local worker %d", worker_id)
            finally:
                self._local_queue.task_done()

    async def enqueue_podcast(
        self,
        *,
        job_id: str,
        source_type: str,
        source_name: str,
        config: GenerationConfig,
        raw_text: str | None = None,
        pdf_path: Path | None = None,
        pdf_paths: list[tuple[str, Path]] | None = None,
    ) -> None:
        if self.settings.queue_backend == "redis" and self._arq_pool is not None:
            cfg_payload = config.model_dump()
            if config.llm_api_key:
                cfg_payload["llm_api_key"] = config.llm_api_key
            await self._arq_pool.enqueue_job(
                "arq_run_podcast",
                job_id=job_id,
                source_type=source_type,
                source_name=source_name,
                config_dict=cfg_payload,
                raw_text=raw_text,
                pdf_path=str(pdf_path) if pdf_path else None,
                pdf_paths=[(name, str(path)) for name, path in pdf_paths] if pdf_paths else None,
            )
            return

        await self._local_queue.put(
            _LocalTask(
                kind="podcast",
                kwargs={
                    "job_id": job_id,
                    "source_type": source_type,
                    "source_name": source_name,
                    "config": config,
                    "raw_text": raw_text,
                    "pdf_path": pdf_path,
                    "pdf_paths": pdf_paths,
                },
            )
        )

    async def enqueue_resynthesize(
        self,
        *,
        job_id: str,
        title: str,
        turns: list[ScriptTurn],
        speaking_rate: float,
        add_intro_outro: bool,
        tts_engine: str | None = None,
        custom_pronunciations: dict[str, str] | None = None,
    ) -> None:
        if self.settings.queue_backend == "redis" and self._arq_pool is not None:
            await self._arq_pool.enqueue_job(
                "arq_run_resynthesize",
                job_id=job_id,
                title=title,
                turns_dicts=[t.model_dump() for t in turns],
                speaking_rate=speaking_rate,
                add_intro_outro=add_intro_outro,
                tts_engine=tts_engine,
                custom_pronunciations=custom_pronunciations or {},
            )
            return

        await self._local_queue.put(
            _LocalTask(
                kind="resynth",
                kwargs={
                    "job_id": job_id,
                    "title": title,
                    "turns": turns,
                    "speaking_rate": speaking_rate,
                    "add_intro_outro": add_intro_outro,
                    "tts_engine": tts_engine,
                    "custom_pronunciations": custom_pronunciations or {},
                },
            )
        )
