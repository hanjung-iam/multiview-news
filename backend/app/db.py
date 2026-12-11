"""PostgreSQL 連線池（asyncpg + pgvector）。"""

import asyncpg
from pgvector.asyncpg import register_vector

from app.config import get_settings

_pool: asyncpg.Pool | None = None


async def _init_connection(conn: asyncpg.Connection) -> None:
    await register_vector(conn)


async def init_pool() -> None:
    global _pool
    _pool = await asyncpg.create_pool(
        get_settings().database_url,
        min_size=1,
        max_size=5,
        init=_init_connection,
        statement_cache_size=0,  # 相容 Supabase pooler
        max_inactive_connection_lifetime=30,  # 閒置連線可能被網路中斷，定期汰換
    )


async def close_pool() -> None:
    if _pool is not None:
        await _pool.close()


def get_pool() -> asyncpg.Pool:
    if _pool is None:
        raise RuntimeError("Database pool not initialised")
    return _pool
