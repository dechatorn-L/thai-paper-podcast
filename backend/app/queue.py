"""Dual-mode async job queue: in-process asyncio worker pool (dev) or Redis + ARQ (production)."""

from __future__ import annotations

import asyncio
import logging
import math
import secrets
import time
from dataclasses import dataclass
from typing import Any

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from app.config import Settings
from app.database import JobStore
from app.events import relay_progress
from app.models import GenerationConfig, ScriptTurn
from app.services.pipeline import run_audio_stage, run_resynthesize_pipeline
from app.services.text_stage import run_text_stage
from app.storage import KEY_SHARE, create_input_storage

logger = logging.getLogger(__name__)

TEXT_QUEUE = "podthai:text"  # the only queue that ever carries a user's API key, and only half of it
AUDIO_QUEUE = "podthai:audio"
QUOTA_WINDOW_SEC = 3600


def hide_key(key: str) -> tuple[str, bytes]:
    """Split a user's API key in two: one half goes to Redis, the other (the pad) to the job's inputs.

    Redis writes jobs to disk and keeps them after they finish. The pad is random, as long as the key
    and used once, so once the worker deletes it, whatever Redis still holds says nothing about the key.
    """
    raw = key.encode()
    pad = secrets.token_bytes(len(raw))
    return bytes(a ^ b for a, b in zip(raw, pad, strict=True)).hex(), pad


def reveal_key(hidden: str, pad: bytes) -> str:
    return bytes(a ^ b for a, b in zip(bytes.fromhex(hidden), pad, strict=True)).decode()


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
        self._relay: asyncio.Task[None] | None = None
        self._arq_pool: ArqRedis | None = None
        self._submissions: dict[str, tuple[int, float]] = {}  # client: (jobs, end of its hour)

    async def start(self) -> None:
        if self.settings.queue_backend == "redis":
            redis_settings = RedisSettings.from_dsn(self.settings.redis_url)
            self._arq_pool = await create_pool(redis_settings)
            self._relay = asyncio.create_task(relay_progress(self._arq_pool, self.store.broadcast))
            logger.info("JobQueueManager started in REDIS/ARQ mode")  # REDIS_URL can hold a password
        else:
            # The in-memory queue died with the last process, and pasted text and BYOK keys are never
            # saved, so these jobs cannot be resumed.
            # shortcut: assumes one API process per database, use QUEUE_BACKEND=redis to run several.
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
        if self._relay is not None:
            self._relay.cancel()
            await asyncio.gather(self._relay, return_exceptions=True)
            self._relay = None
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

    async def count_submission(self, client: str) -> tuple[int, int]:
        """Count one job for this client. Returns its jobs this hour and the seconds until a new hour starts."""
        if self._arq_pool is not None:
            key = f"podthai:jobs-from:{client}"
            async with self._arq_pool.pipeline(transaction=True) as pipe:
                pipe.set(key, 0, ex=QUOTA_WINDOW_SEC, nx=True).incr(key).ttl(key)
                _, jobs, seconds_left = await pipe.execute()
            return jobs, seconds_left

        now = time.monotonic()
        self._submissions = {c: seen for c, seen in self._submissions.items() if seen[1] > now}
        jobs, ends = self._submissions.get(client, (0, now + QUOTA_WINDOW_SEC))
        self._submissions[client] = (jobs + 1, ends)
        return jobs + 1, math.ceil(ends - now)

    async def _local_worker_loop(self, worker_id: int) -> None:
        logger.debug("Local worker %d ready", worker_id)
        while True:
            task = await self._local_queue.get()
            try:
                if task.kind == "podcast":
                    if await run_text_stage(store=self.store, settings=self.settings, **task.kwargs):
                        await run_audio_stage(
                            job_id=task.kwargs["job_id"], store=self.store, settings=self.settings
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
        pdf_path: str | None = None,
        pdf_paths: list[tuple[str, str]] | None = None,
    ) -> None:
        if self.settings.queue_backend == "redis" and self._arq_pool is not None:
            cfg_payload = config.model_dump()
            try:
                if config.llm_api_key:
                    cfg_payload["llm_api_key"], pad = hide_key(config.llm_api_key)
                    await create_input_storage(self.settings).store_input(job_id, KEY_SHARE, pad)
                await self._arq_pool.enqueue_job(
                    "arq_run_podcast",
                    _queue_name=TEXT_QUEUE,
                    job_id=job_id,
                    source_type=source_type,
                    source_name=source_name,
                    config_dict=cfg_payload,
                    raw_text=raw_text,
                    pdf_path=pdf_path,
                    pdf_paths=pdf_paths,
                )
            except Exception:
                await self.store.delete_job(job_id)  # no worker will ever see it, so it would wait forever
                raise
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
        config: GenerationConfig,
    ) -> None:
        if self.settings.queue_backend == "redis" and self._arq_pool is not None:
            try:
                await self._arq_pool.enqueue_job(
                    "arq_run_resynthesize",
                    _queue_name=AUDIO_QUEUE,
                    job_id=job_id,
                    title=title,
                    turns_dicts=[t.model_dump() for t in turns],
                    config_dict=config.model_dump(),
                )
            except Exception:
                await self.store.delete_job(job_id)  # as in enqueue_podcast
                raise
            return

        await self._local_queue.put(
            _LocalTask(
                kind="resynth",
                kwargs={"job_id": job_id, "title": title, "turns": turns, "config": config},
            )
        )
