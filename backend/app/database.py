"""Async SQLite job persistence store + in-process event broadcaster for SSE."""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

from app.models import (
    JobDetail,
    JobStatus,
    JobSummary,
    PipelineMetrics,
    ScriptTurn,
    TextChunk,
)

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_type TEXT NOT NULL,
    status TEXT NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0,
    stage_message TEXT NOT NULL DEFAULT '',
    error TEXT,
    config_json TEXT NOT NULL DEFAULT '{}',
    source_excerpt TEXT NOT NULL DEFAULT '',
    preprocess_summary_json TEXT NOT NULL DEFAULT '{}',
    preprocess_chunks_json TEXT NOT NULL DEFAULT '[]',
    script_turns_json TEXT NOT NULL DEFAULT '[]',
    audio_path TEXT,
    audio_duration_sec REAL,
    audio_size_bytes INTEGER,
    metrics_json TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jobs_created_at ON jobs(created_at DESC);
"""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class JobStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)

    async def init(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("PRAGMA journal_mode=WAL;")
            await db.executescript(_SCHEMA_SQL)
            await db.commit()

    async def ping(self) -> bool:
        try:
            async with aiosqlite.connect(self.db_path) as db:
                async with db.execute("SELECT 1") as cur:
                    row = await cur.fetchone()
                    return row is not None and row[0] == 1
        except Exception:
            return False

    def subscribe(self, job_id: str) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=32)
        self._subscribers[job_id].add(q)
        return q

    def unsubscribe(self, job_id: str, q: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._subscribers.get(job_id)
        if subs:
            subs.discard(q)
            if not subs:
                self._subscribers.pop(job_id, None)

    def _broadcast(self, job_id: str, payload: dict[str, Any]) -> None:
        for q in list(self._subscribers.get(job_id, ())):
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                try:
                    q.get_nowait()
                    q.put_nowait(payload)
                except asyncio.QueueEmpty:
                    pass

    async def create_job(
        self,
        *,
        job_id: str,
        title: str,
        source_name: str,
        source_type: str,
        config_dict: dict[str, Any],
        source_excerpt: str = "",
    ) -> JobDetail:
        now = _now_iso()
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(
                """
                INSERT INTO jobs (
                    id, title, source_name, source_type, status, progress,
                    stage_message, config_json, source_excerpt, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    title,
                    source_name,
                    source_type,
                    JobStatus.QUEUED.value,
                    0,
                    "รอคิวประมวลผล...",
                    json.dumps(config_dict, ensure_ascii=False),
                    source_excerpt[:600],
                    now,
                    now,
                ),
            )
            await db.commit()

        job = await self.get_job(job_id)
        assert job is not None
        return job

    async def update_progress(
        self,
        job_id: str,
        *,
        status: JobStatus,
        progress: int,
        stage_message: str,
        title: str | None = None,
        source_excerpt: str | None = None,
        preprocess_summary: dict[str, Any] | None = None,
        preprocess_chunks: list[TextChunk] | None = None,
        script_turns: list[ScriptTurn] | None = None,
        audio_path: str | None = None,
        audio_duration_sec: float | None = None,
        audio_size_bytes: int | None = None,
        metrics: PipelineMetrics | None = None,
        error: str | None = None,
    ) -> None:
        fields: list[str] = ["status = ?", "progress = ?", "stage_message = ?", "updated_at = ?"]
        values: list[Any] = [status.value, max(0, min(100, progress)), stage_message, _now_iso()]

        if title is not None:
            fields.append("title = ?")
            values.append(title)
        if source_excerpt is not None:
            fields.append("source_excerpt = ?")
            values.append(source_excerpt[:600])
        if preprocess_summary is not None:
            fields.append("preprocess_summary_json = ?")
            values.append(json.dumps(preprocess_summary, ensure_ascii=False))
        if preprocess_chunks is not None:
            fields.append("preprocess_chunks_json = ?")
            values.append(
                json.dumps([c.model_dump() for c in preprocess_chunks], ensure_ascii=False)
            )
        if script_turns is not None:
            fields.append("script_turns_json = ?")
            values.append(json.dumps([t.model_dump() for t in script_turns], ensure_ascii=False))
        if audio_path is not None:
            fields.append("audio_path = ?")
            values.append(audio_path)
        if audio_duration_sec is not None:
            fields.append("audio_duration_sec = ?")
            values.append(audio_duration_sec)
        if audio_size_bytes is not None:
            fields.append("audio_size_bytes = ?")
            values.append(audio_size_bytes)
        if metrics is not None:
            fields.append("metrics_json = ?")
            values.append(metrics.model_dump_json())
        if error is not None:
            fields.append("error = ?")
            values.append(error)

        values.append(job_id)
        sql = f"UPDATE jobs SET {', '.join(fields)} WHERE id = ?"
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute(sql, values)
            await db.commit()

        self._broadcast(
            job_id,
            {
                "job_id": job_id,
                "status": status.value,
                "progress": max(0, min(100, progress)),
                "stage_message": stage_message,
                "error": error,
            },
        )

    def _row_to_detail(self, row: aiosqlite.Row) -> JobDetail:
        config_dict = json.loads(row["config_json"] or "{}")
        preprocess_summary = json.loads(row["preprocess_summary_json"] or "{}")
        preprocess_chunks = [
            TextChunk.model_validate(item)
            for item in json.loads(row["preprocess_chunks_json"] or "[]")
        ]
        script_turns = [
            ScriptTurn.model_validate(item)
            for item in json.loads(row["script_turns_json"] or "[]")
        ]
        metrics = (
            PipelineMetrics.model_validate_json(row["metrics_json"])
            if row["metrics_json"]
            else None
        )
        audio_url = f"/api/jobs/{row['id']}/audio" if row["audio_path"] else None

        return JobDetail(
            id=row["id"],
            title=row["title"],
            source_name=row["source_name"],
            source_type=row["source_type"],
            status=JobStatus(row["status"]),
            progress=row["progress"],
            stage_message=row["stage_message"],
            error=row["error"],
            config=config_dict,
            source_excerpt=row["source_excerpt"] or "",
            preprocess_summary=preprocess_summary,
            preprocess_chunks=preprocess_chunks,
            script_turns=script_turns,
            audio_url=audio_url,
            audio_duration_sec=row["audio_duration_sec"],
            audio_size_bytes=row["audio_size_bytes"],
            metrics=metrics,
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )

    async def get_job(self, job_id: str) -> JobDetail | None:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)) as cur:
                row = await cur.fetchone()
                return self._row_to_detail(row) if row else None

    async def get_audio_path(self, job_id: str) -> Path | None:
        async with aiosqlite.connect(self.db_path) as db:
            async with db.execute("SELECT audio_path FROM jobs WHERE id = ?", (job_id,)) as cur:
                row = await cur.fetchone()
                if not row or not row[0]:
                    return None
                return Path(row[0])

    async def list_jobs(self, limit: int = 30) -> list[JobSummary]:
        async with aiosqlite.connect(self.db_path) as db:
            db.row_factory = aiosqlite.Row
            async with db.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
            ) as cur:
                rows = await cur.fetchall()

        summaries: list[JobSummary] = []
        for row in rows:
            cfg = json.loads(row["config_json"] or "{}")
            summaries.append(
                JobSummary(
                    id=row["id"],
                    title=row["title"],
                    source_name=row["source_name"],
                    source_type=row["source_type"],
                    status=JobStatus(row["status"]),
                    progress=row["progress"],
                    stage_message=row["stage_message"],
                    mode=str(cfg.get("mode", "duo")),
                    audio_url=f"/api/jobs/{row['id']}/audio" if row["audio_path"] else None,
                    audio_duration_sec=row["audio_duration_sec"],
                    created_at=datetime.fromisoformat(row["created_at"]),
                    updated_at=datetime.fromisoformat(row["updated_at"]),
                )
            )
        return summaries

    async def delete_job(self, job_id: str) -> bool:
        async with aiosqlite.connect(self.db_path) as db:
            cur = await db.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            await db.commit()
            return cur.rowcount > 0
