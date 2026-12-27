"""Async job & pronunciation dictionary store (SQLite; PostgreSQL in database_pg.py) + in-process SSE event broadcaster."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections import defaultdict
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

from app.config import Settings
from app.models import (
    JobDetail,
    JobStatus,
    JobSummary,
    PipelineMetrics,
    PronunciationRule,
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

CREATE TABLE IF NOT EXISTS pronunciation_rules (
    id TEXT PRIMARY KEY,
    term TEXT NOT NULL UNIQUE,
    reading TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""

_SUMMARY_COLUMNS = (
    "id, title, source_name, source_type, status, progress, stage_message, "
    "config_json, audio_path, audio_duration_sec, created_at, updated_at"
)


PING_TIMEOUT_SEC = 3  # /ready must answer before a load balancer gives up on it


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class JobStore:
    """Keeps jobs in SQLite. PostgresJobStore runs the same queries through its own _fetch and _execute."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)
        # Set by the workers, whose progress is watched in another process.
        self.publish: Callable[[dict[str, Any]], Awaitable[None]] | None = None

    @asynccontextmanager
    async def _connect(self) -> AsyncIterator[aiosqlite.Connection]:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("PRAGMA busy_timeout=5000;")
            db.row_factory = aiosqlite.Row
            yield db

    async def _fetch(self, sql: str, params: Sequence[Any] = ()) -> list[Any]:
        """Run one query and return its rows, which are read by column name."""
        async with self._connect() as db:
            async with db.execute(sql, params) as cur:
                rows = list(await cur.fetchall())
            await db.commit()  # for INSERT ... RETURNING
            return rows

    async def _execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        """Run one write and return the number of rows it changed."""
        async with self._connect() as db:
            cur = await db.execute(sql, params)
            await db.commit()
            return cur.rowcount

    async def init(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        async with self._connect() as db:
            await db.execute("PRAGMA journal_mode=WAL;")
            await db.executescript(_SCHEMA_SQL)
            await db.commit()

    async def close(self) -> None:
        """SQLite has nothing to close: every query opens its own connection."""

    async def ping(self) -> bool:
        query = asyncio.create_task(self._fetch("SELECT 1"))
        # Not asyncio.timeout(): on a hung connection it would also wait for the cancelled query to clean up.
        await asyncio.wait({query}, timeout=PING_TIMEOUT_SEC)
        if not query.done():
            query.cancel()
            return False
        return query.exception() is None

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

    def broadcast(self, payload: dict[str, Any]) -> None:
        for q in list(self._subscribers.get(payload["job_id"], ())):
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
        now_dt = datetime.now(UTC)
        now = now_dt.isoformat()
        excerpt = source_excerpt[:600]
        stage_message = "รอคิวประมวลผล..."
        await self._execute(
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
                stage_message,
                json.dumps(config_dict, ensure_ascii=False),
                excerpt,
                now,
                now,
            ),
        )

        return JobDetail(
            id=job_id,
            title=title,
            source_name=source_name,
            source_type=source_type,  # type: ignore[arg-type]
            status=JobStatus.QUEUED,
            progress=0,
            stage_message=stage_message,
            config=config_dict,
            source_excerpt=excerpt,
            created_at=now_dt,
            updated_at=now_dt,
        )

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
        clamped = max(0, min(100, progress))
        fields = ["status = ?", "progress = ?", "stage_message = ?", "updated_at = ?"]
        values: list[Any] = [status.value, clamped, stage_message, _now_iso()]

        optional_updates: tuple[tuple[str, Any], ...] = (
            ("title", title),
            ("source_excerpt", source_excerpt[:600] if source_excerpt is not None else None),
            (
                "preprocess_summary_json",
                json.dumps(preprocess_summary, ensure_ascii=False)
                if preprocess_summary is not None
                else None,
            ),
            (
                "preprocess_chunks_json",
                json.dumps([c.model_dump() for c in preprocess_chunks], ensure_ascii=False)
                if preprocess_chunks is not None
                else None,
            ),
            (
                "script_turns_json",
                json.dumps([t.model_dump() for t in script_turns], ensure_ascii=False)
                if script_turns is not None
                else None,
            ),
            ("audio_path", audio_path),
            ("audio_duration_sec", audio_duration_sec),
            ("audio_size_bytes", audio_size_bytes),
            ("metrics_json", metrics.model_dump_json() if metrics is not None else None),
            ("error", error),
        )
        for col, val in optional_updates:
            if val is not None:
                fields.append(f"{col} = ?")
                values.append(val)

        values.append(job_id)
        await self._execute(f"UPDATE jobs SET {', '.join(fields)} WHERE id = ?", values)

        event = {
            "job_id": job_id,
            "status": status.value,
            "progress": clamped,
            "stage_message": stage_message,
            "error": error,
        }
        self.broadcast(event)
        if self.publish:
            await self.publish(event)

    async def fail_unfinished_jobs(self, *, stage_message: str, error: str) -> int:
        """Close every queued or running job. Only safe while nothing else is processing jobs."""
        return await self._execute(
            "UPDATE jobs SET status = ?, progress = 100, stage_message = ?, error = ?, updated_at = ? "
            "WHERE status NOT IN (?, ?)",
            (
                JobStatus.FAILED.value,
                stage_message,
                error,
                _now_iso(),
                JobStatus.COMPLETED.value,
                JobStatus.FAILED.value,
            ),
        )

    def _row_to_detail(self, row: Any) -> JobDetail:
        return JobDetail(
            id=row["id"],
            title=row["title"],
            source_name=row["source_name"],
            source_type=row["source_type"],
            status=JobStatus(row["status"]),
            progress=row["progress"],
            stage_message=row["stage_message"],
            error=row["error"],
            config=json.loads(row["config_json"] or "{}"),
            source_excerpt=row["source_excerpt"] or "",
            preprocess_summary=json.loads(row["preprocess_summary_json"] or "{}"),
            preprocess_chunks=[
                TextChunk.model_validate(item)
                for item in json.loads(row["preprocess_chunks_json"] or "[]")
            ],
            script_turns=[
                ScriptTurn.model_validate(item)
                for item in json.loads(row["script_turns_json"] or "[]")
            ],
            audio_url=f"/api/jobs/{row['id']}/audio" if row["audio_path"] else None,
            audio_duration_sec=row["audio_duration_sec"],
            audio_size_bytes=row["audio_size_bytes"],
            metrics=(
                PipelineMetrics.model_validate_json(row["metrics_json"])
                if row["metrics_json"]
                else None
            ),
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )

    async def get_job(self, job_id: str) -> JobDetail | None:
        rows = await self._fetch("SELECT * FROM jobs WHERE id = ?", (job_id,))
        return self._row_to_detail(rows[0]) if rows else None

    async def get_job_progress(self, job_id: str) -> dict[str, Any] | None:
        """Lightweight 5-column query for SSE status streaming without reading JSON blobs."""
        rows = await self._fetch(
            "SELECT id AS job_id, status, progress, stage_message, error FROM jobs WHERE id = ?",
            (job_id,),
        )
        return dict(rows[0]) if rows else None

    async def get_audio_ref(self, job_id: str) -> str | None:
        rows = await self._fetch("SELECT audio_path FROM jobs WHERE id = ?", (job_id,))
        return (rows[0]["audio_path"] or None) if rows else None

    async def get_audio_path(self, job_id: str) -> Path | None:
        ref = await self.get_audio_ref(job_id)
        return None if (not ref or ref.startswith("s3://")) else Path(ref)

    async def list_jobs(self, limit: int = 30) -> list[JobSummary]:
        rows = await self._fetch(
            f"SELECT {_SUMMARY_COLUMNS} FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
        )
        return [
            JobSummary(
                id=row["id"],
                title=row["title"],
                source_name=row["source_name"],
                source_type=row["source_type"],
                status=JobStatus(row["status"]),
                progress=row["progress"],
                stage_message=row["stage_message"],
                mode=str(json.loads(row["config_json"] or "{}").get("mode", "duo")),
                audio_url=f"/api/jobs/{row['id']}/audio" if row["audio_path"] else None,
                audio_duration_sec=row["audio_duration_sec"],
                created_at=datetime.fromisoformat(row["created_at"]),
                updated_at=datetime.fromisoformat(row["updated_at"]),
            )
            for row in rows
        ]

    async def list_completed_jobs(self, limit: int = 50) -> list[JobDetail]:
        rows = await self._fetch(
            "SELECT * FROM jobs WHERE status = ? AND audio_path IS NOT NULL ORDER BY created_at DESC LIMIT ?",
            (JobStatus.COMPLETED.value, limit),
        )
        return [self._row_to_detail(row) for row in rows]

    async def delete_job(self, job_id: str) -> bool:
        return await self._execute("DELETE FROM jobs WHERE id = ?", (job_id,)) > 0

    # --- Custom Pronunciation Dictionary ---

    def _row_to_rule(self, row: Any) -> PronunciationRule:
        return PronunciationRule(
            id=row["id"],
            term=row["term"],
            reading=row["reading"],
            notes=row["notes"] or "",
            created_at=datetime.fromisoformat(row["created_at"]),
        )

    async def list_pronunciations(self) -> list[PronunciationRule]:
        rows = await self._fetch("SELECT * FROM pronunciation_rules ORDER BY created_at DESC")
        return [self._row_to_rule(row) for row in rows]

    async def get_pronunciation_dict(self) -> dict[str, str]:
        rows = await self._fetch("SELECT term, reading FROM pronunciation_rules")
        return {row["term"]: row["reading"] for row in rows}

    async def upsert_pronunciation(
        self, *, term: str, reading: str, notes: str = ""
    ) -> PronunciationRule:
        rows = await self._fetch(
            """
            INSERT INTO pronunciation_rules (id, term, reading, notes, created_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(term) DO UPDATE SET reading = excluded.reading, notes = excluded.notes
            RETURNING id, term, reading, notes, created_at
            """,
            (uuid.uuid4().hex[:10], term.strip(), reading.strip(), notes.strip(), _now_iso()),
        )
        return self._row_to_rule(rows[0])

    async def delete_pronunciation(self, rule_id: str) -> bool:
        return await self._execute("DELETE FROM pronunciation_rules WHERE id = ?", (rule_id,)) > 0


def create_job_store(settings: Settings) -> JobStore:
    if not settings.database_url:
        return JobStore(settings.db_path)
    from app.database_pg import PostgresJobStore  # it subclasses JobStore, so not at the top

    return PostgresJobStore(settings.database_url)
