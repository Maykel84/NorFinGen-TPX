"""Postgres pool for the MCP server. Connects ONLY as `mcp_reader` (read-only, explicit SELECT allowlist, see schema.sql).

The pool is created lazily on the first query, so it works with any ASGI lifespan setup and a machine that was stopped by Fly auto-stop."""

import asyncio
import os
from typing import Any

import asyncpg

_pool: asyncpg.Pool | None = None
_lock = asyncio.Lock()

# mcp_reader has CONNECTION LIMIT 5 on the Postgres side; leave headroom for a health check and a rolling deploy.
POOL_MAX_SIZE = 3
QUERY_TIMEOUT_SECONDS = 8


async def _get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        async with _lock:
            if _pool is None:
                dsn = os.environ.get("MCP_READER_DATABASE_URL")
                if not dsn:
                    raise RuntimeError("MCP_READER_DATABASE_URL is not set; the MCP server cannot reach the database.")
                _pool = await asyncpg.create_pool(
                    dsn=dsn,
                    min_size=0,
                    max_size=POOL_MAX_SIZE,
                    command_timeout=QUERY_TIMEOUT_SECONDS,
                    statement_cache_size=0,  # works behind the Supabase pooler (pgbouncer transaction mode)
                    server_settings={"default_transaction_read_only": "on", "statement_timeout": "8000"},
                )
    return _pool


async def fetch(sql: str, *args: Any) -> list[asyncpg.Record]:
    return await (await _get_pool()).fetch(sql, *args)


async def fetchrow(sql: str, *args: Any) -> asyncpg.Record | None:
    return await (await _get_pool()).fetchrow(sql, *args)


async def fetchval(sql: str, *args: Any) -> Any:
    return await (await _get_pool()).fetchval(sql, *args)


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None
