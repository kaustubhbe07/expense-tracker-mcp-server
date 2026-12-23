import asyncio
from contextlib import asynccontextmanager
from decimal import Decimal
import os
from typing import Any
import weakref

import aiosqlite
import asyncpg

from expense_tracker.config import PostgresConfig, get_db_path, is_postgres_configured

# Per-event-loop locks and asyncpg pools so concurrent requests share a pool
# safely, and multiple event loops (e.g. across test runs) stay isolated.
_loop_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncio.Lock]] = (
    weakref.WeakKeyDictionary()
)
_loop_pools: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncpg.Pool]] = (
    weakref.WeakKeyDictionary()
)
_initialized_dbs: set[str] = set()


def get_loop_lock(name: str) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    bucket = _loop_locks.setdefault(loop, {})
    lock = bucket.get(name)
    if lock is None:
        lock = asyncio.Lock()
        bucket[name] = lock
    return lock


def _active_target_key(db_path: str | None = None) -> str:
    if db_path is None and is_postgres_configured():
        return f"pg:{PostgresConfig.from_env().dsn}"
    return f"sqlite:{os.path.abspath(db_path) if db_path else get_db_path()}"


def mark_db_initialized(target_key: str) -> None:
    _initialized_dbs.add(target_key)


def is_db_initialized(target_key: str) -> bool:
    return target_key in _initialized_dbs


def clear_db_initialized(db_path: str | None = None) -> None:
    if db_path is None:
        _initialized_dbs.clear()
    else:
        _initialized_dbs.discard(f"sqlite:{os.path.abspath(db_path)}")
        _initialized_dbs.discard(db_path)


def to_pg_placeholders(sql: str) -> str:
    """Convert SQLite '?' placeholders outside single-quoted literals to '$1, $2, ...'."""
    out: list[str] = []
    idx = 0
    in_quote = False
    i = 0
    n = len(sql)
    while i < n:
        ch = sql[i]
        if ch == "'":
            out.append(ch)
            if in_quote and i + 1 < n and sql[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            in_quote = not in_quote
        elif ch == "?" and not in_quote:
            idx += 1
            out.append(f"${idx}")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def _normalize_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    return value


def normalize_row(row: Any) -> dict[str, Any]:
    return {k: _normalize_value(v) for k, v in dict(row).items()}


def rows_to_dicts(rows: Any) -> list[dict[str, Any]]:
    return [normalize_row(r) for r in rows]


async def get_pg_pool() -> asyncpg.Pool:
    cfg = PostgresConfig.from_env()
    loop = asyncio.get_running_loop()
    pools = _loop_pools.setdefault(loop, {})
    pool = pools.get(cfg.dsn)
    if pool is None:
        lock = get_loop_lock(f"pg_pool:{cfg.dsn}")
        async with lock:
            pool = pools.get(cfg.dsn)
            if pool is None:
                pool = await asyncpg.create_pool(
                    dsn=cfg.dsn,
                    min_size=cfg.min_size,
                    max_size=cfg.max_size,
                    statement_cache_size=cfg.statement_cache_size,
                )
                pools[cfg.dsn] = pool
    return pool


async def close_db_pools() -> None:
    """Close any asyncpg pools bound to the current event loop."""
    loop = asyncio.get_running_loop()
    pools = _loop_pools.pop(loop, {})
    for pool in pools.values():
        await pool.close()


class DbSession:
    """Unified async database session supporting PostgreSQL (asyncpg) and SQLite (aiosqlite)."""

    def __init__(self, conn: Any, *, is_postgres: bool) -> None:
        self._conn = conn
        self.is_postgres = is_postgres

    @property
    def for_update_clause(self) -> str:
        return " FOR UPDATE" if self.is_postgres else ""

    async def execute(self, query: str, params: tuple[Any, ...] | list[Any] = ()) -> None:
        if self.is_postgres:
            await self._conn.execute(to_pg_placeholders(query), *params)
        else:
            await self._conn.execute(query, params)

    async def fetch_one(
        self,
        query: str,
        params: tuple[Any, ...] | list[Any] = (),
    ) -> dict[str, Any] | None:
        if self.is_postgres:
            row = await self._conn.fetchrow(to_pg_placeholders(query), *params)
            return normalize_row(row) if row is not None else None
        cur = await self._conn.execute(query, params)
        row = await cur.fetchone()
        return normalize_row(row) if row is not None else None

    async def fetch_all(
        self,
        query: str,
        params: tuple[Any, ...] | list[Any] = (),
    ) -> list[dict[str, Any]]:
        if self.is_postgres:
            rows = await self._conn.fetch(to_pg_placeholders(query), *params)
            return rows_to_dicts(rows)
        cur = await self._conn.execute(query, params)
        rows = await cur.fetchall()
        return rows_to_dicts(rows)


@asynccontextmanager
async def transaction(
    db_path: str | None = None,
    *,
    immediate: bool = False,
    ensure_init: bool = True,
):
    """Open a transactional async DB session (PostgreSQL pool or SQLite WAL)."""
    from expense_tracker.db.migrations import init_db

    use_pg = db_path is None and is_postgres_configured()
    target_key = _active_target_key(db_path)
    if ensure_init and not is_db_initialized(target_key):
        await init_db(db_path)

    if use_pg:
        pool = await get_pg_pool()
        async with pool.acquire() as conn:
            async with conn.transaction():
                yield DbSession(conn, is_postgres=True)
    else:
        path = os.path.abspath(db_path) if db_path else get_db_path()
        conn = await aiosqlite.connect(path, timeout=30.0)
        conn.row_factory = aiosqlite.Row
        try:
            await conn.execute("PRAGMA busy_timeout=5000")
            await conn.execute("PRAGMA synchronous=NORMAL")
            await conn.execute("PRAGMA foreign_keys=ON")
            if immediate:
                await conn.execute("BEGIN IMMEDIATE")
            yield DbSession(conn, is_postgres=False)
            await conn.commit()
        except Exception:
            await conn.rollback()
            raise
        finally:
            await conn.close()


async def fetch_all(
    query: str,
    params: tuple[Any, ...] | list[Any] = (),
    db_path: str | None = None,
) -> list[dict[str, Any]]:
    async with transaction(db_path) as db:
        return await db.fetch_all(query, params)


async def fetch_one(
    query: str,
    params: tuple[Any, ...] | list[Any] = (),
    db_path: str | None = None,
) -> dict[str, Any] | None:
    async with transaction(db_path) as db:
        return await db.fetch_one(query, params)


async def execute(
    query: str,
    params: tuple[Any, ...] | list[Any] = (),
    db_path: str | None = None,
) -> None:
    async with transaction(db_path) as db:
        await db.execute(query, params)
