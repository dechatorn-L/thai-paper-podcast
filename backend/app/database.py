"""Async SQLite job & pronunciation dictionary persistence store + in-process SSE event broadcaster."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiosqlite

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


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


class JobStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)

    @asynccontextmanager
    async def _connect(self, *, row_factory: bool = False) -> AsyncIterator[aiosqlite.Connection]:
        async with aiosqlite.connect(self.db_path) as db:
            await db.execute("PRAGMA busy_timeout=5000;")
            if row_factory:
                db.row_factory = aiosqlite.Row
            yield db

    async def init(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        async with self._connect() as db:
            await db.execute("PRAGMA journal_mode=WAL;")
            await db.executescript(_SCHEMA_SQL)
            await db.commit()

    async def ping(self) -> bool:
        try:
            async with self._connect() as db:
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
        now_dt = datetime.now(UTC)
        now = now_dt.isoformat()
        excerpt = source_excerpt[:600]
        stage_message = "รอคิวประมวลผล..."
        async with self._connect() as db:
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
                    stage_message,
                    json.dumps(config_dict, ensure_ascii=False),
                    excerpt,
                    now,
                    now,
                ),
            )
            await db.commit()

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
        async with self._connect() as db:
            await db.execute(f"UPDATE jobs SET {', '.join(fields)} WHERE id = ?", values)
            await db.commit()

        self._broadcast(
            job_id,
            {
                "job_id": job_id,
                "status": status.value,
                "progress": clamped,
                "stage_message": stage_message,
                "error": error,
            },
        )

    async def fail_unfinished_jobs(self, *, stage_message: str, error: str) -> int:
        """Close every queued or running job. Only safe while nothing else is processing jobs."""
        async with self._connect() as db:
            cur = await db.execute(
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
            await db.commit()
            return cur.rowcount

    def _row_to_detail(self, row: aiosqlite.Row) -> JobDetail:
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
        async with self._connect(row_factory=True) as db:
            async with db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)) as cur:
                row = await cur.fetchone()
                return self._row_to_detail(row) if row else None

    async def get_job_progress(self, job_id: str) -> dict[str, Any] | None:
        """Lightweight 5-column query for SSE status streaming without reading JSON blobs."""
        async with self._connect(row_factory=True) as db:
            async with db.execute(
                "SELECT id, status, progress, stage_message, error FROM jobs WHERE id = ?",
                (job_id,),
            ) as cur:
                row = await cur.fetchone()
                if not row:
                    return None
                return {
                    "job_id": row["id"],
                    "status": row["status"],
                    "progress": row["progress"],
                    "stage_message": row["stage_message"],
                    "error": row["error"],
                }

    async def get_audio_ref(self, job_id: str) -> str | None:
        async with self._connect() as db:
            async with db.execute("SELECT audio_path FROM jobs WHERE id = ?", (job_id,)) as cur:
                row = await cur.fetchone()
                return str(row[0]) if row and row[0] else None

    async def get_audio_path(self, job_id: str) -> Path | None:
        ref = await self.get_audio_ref(job_id)
        return None if (not ref or ref.startswith("s3://")) else Path(ref)

    async def list_jobs(self, limit: int = 30) -> list[JobSummary]:
        async with self._connect(row_factory=True) as db:
            async with db.execute(
                f"SELECT {_SUMMARY_COLUMNS} FROM jobs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ) as cur:
                rows = await cur.fetchall()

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
        async with self._connect(row_factory=True) as db:
            async with db.execute(
                "SELECT * FROM jobs WHERE status = ? AND audio_path IS NOT NULL ORDER BY created_at DESC LIMIT ?",
                (JobStatus.COMPLETED.value, limit),
            ) as cur:
                rows = await cur.fetchall()
        return [self._row_to_detail(row) for row in rows]

    async def delete_job(self, job_id: str) -> bool:
        async with self._connect() as db:
            cur = await db.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            await db.commit()
            return cur.rowcount > 0

    # --- Custom Pronunciation Dictionary ---

    async def list_pronunciations(self) -> list[PronunciationRule]:
        async with self._connect(row_factory=True) as db:
            async with db.execute("SELECT * FROM pronunciation_rules ORDER BY created_at DESC") as cur:
                rows = await cur.fetchall()
        return [
            PronunciationRule(
                id=row["id"],
                term=row["term"],
                reading=row["reading"],
                notes=row["notes"] or "",
                created_at=datetime.fromisoformat(row["created_at"]),
            )
            for row in rows
        ]

    async def get_pronunciation_dict(self) -> dict[str, str]:
        async with self._connect() as db:
            async with db.execute("SELECT term, reading FROM pronunciation_rules") as cur:
                rows = await cur.fetchall()
        return {str(term): str(reading) for term, reading in rows}

    async def upsert_pronunciation(
        self, *, term: str, reading: str, notes: str = ""
    ) -> PronunciationRule:
        clean_term = term.strip()
        clean_reading = reading.strip()
        clean_notes = notes.strip()
        now = _now_iso()
        rule_id = uuid.uuid4().hex[:10]

        async with self._connect(row_factory=True) as db:
            async with db.execute(
                """
                INSERT INTO pronunciation_rules (id, term, reading, notes, created_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(term) DO UPDATE SET reading = excluded.reading, notes = excluded.notes
                RETURNING id, term, reading, notes, created_at
                """,
                (rule_id, clean_term, clean_reading, clean_notes, now),
            ) as cur:
                row = await cur.fetchone()
            await db.commit()
            assert row is not None
            return PronunciationRule(
                id=row["id"],
                term=row["term"],
                reading=row["reading"],
                notes=row["notes"] or "",
                created_at=datetime.fromisoformat(row["created_at"]),
            )

    async def delete_pronunciation(self, rule_id: str) -> bool:
        async with self._connect() as db:
            cur = await db.execute("DELETE FROM pronunciation_rules WHERE id = ?", (rule_id,))
            await db.commit()
            return cur.rowcount > 0
