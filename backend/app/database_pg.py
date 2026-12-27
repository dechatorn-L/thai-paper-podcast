"""PostgreSQL job store, for running the API and the workers on different machines (DATABASE_URL)."""

from __future__ import annotations

import re
from collections.abc import Sequence
from itertools import count
from pathlib import Path
from typing import Any

import asyncpg

from app.database import JobStore

_SCHEMA_SQL = Path(__file__).with_name("schema_pg.sql").read_text(encoding="utf-8")
_TIMEOUT_SEC = 10
_SCHEMA_LOCK_ID = 7_063_684  # any number, as long as every process uses the same one

# A NUL inside JSON. After an odd backslash, as in \\u0000, it is ordinary text instead.
_JSON_NUL_RE = re.compile(r"(?<!\\)((?:\\\\)*)\\u0000")


async def _set_codecs(conn: asyncpg.Connection) -> None:
    """Exchange timestamps and JSON as text, the way the shared queries in JobStore use them."""
    await conn.set_type_codec("timestamptz", schema="pg_catalog", encoder=str, decoder=str)
    await conn.set_type_codec(
        "jsonb", schema="pg_catalog", encoder=lambda text: _JSON_NUL_RE.sub(r"\1", text), decoder=str
    )


def _to_postgres(sql: str, params: Sequence[Any]) -> tuple[str, list[Any]]:
    """Number the ? placeholders and drop NULs, which PDFs can contain and PostgreSQL refuses to store."""
    numbers = count(1)
    return (
        re.sub(r"\?", lambda _: f"${next(numbers)}", sql),
        [p.replace("\x00", "") if isinstance(p, str) else p for p in params],
    )


class PostgresJobStore(JobStore):
    def __init__(self, dsn: str) -> None:
        super().__init__(Path())  # no database file: every method that would open one is replaced below
        self._dsn = dsn  # holds the password, never log it
        self._pool: asyncpg.Pool | None = None

    async def init(self) -> None:
        self._pool = await asyncpg.create_pool(
            self._dsn,
            min_size=1,
            command_timeout=_TIMEOUT_SEC,
            init=_set_codecs,
            server_settings={"timezone": "UTC"},
        )
        async with self._acquire() as conn, conn.transaction():
            # CREATE TABLE IF NOT EXISTS still fails when two processes start on an empty database at once.
            await conn.execute("SELECT pg_advisory_xact_lock($1)", _SCHEMA_LOCK_ID)
            await conn.execute(_SCHEMA_SQL)

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()

    def _acquire(self) -> asyncpg.pool.PoolAcquireContext:
        # The timeout also covers returning the connection. Without it, one that hangs is never freed.
        return self._pool.acquire(timeout=_TIMEOUT_SEC)

    async def _fetch(self, sql: str, params: Sequence[Any] = ()) -> list[Any]:
        query, args = _to_postgres(sql, params)
        async with self._acquire() as conn:
            return await conn.fetch(query, *args)

    async def _execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        query, args = _to_postgres(sql, params)
        async with self._acquire() as conn:
            command_tag = await conn.execute(query, *args)  # e.g. "UPDATE 3"
        return int(command_tag.rsplit(" ", 1)[-1])
