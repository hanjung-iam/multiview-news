"""PostgreSQL 連線池（asyncpg + pgvector）。"""

import asyncpg
from pgvector.asyncpg import register_vector

from app.config import get_settings

_pool: asyncpg.Pool | None = None


# HNSW 預設只取最近的 40 筆再套用篩選條件（如語言、分類），可能篩完一筆不剩。
# pgvector 0.8+ 的 iterative scan 會持續搜尋直到結果足夠（順序可能略有誤差，呼叫端需重新排序）。
_SESSION_SETTINGS = "SET hnsw.iterative_scan = relaxed_order;"


class _Connection(asyncpg.Connection):
    """連線池歸還連線時會執行 RESET ALL，清掉 session 設定；在同一個 reset 查詢中重新設定。"""

    def get_reset_query(self) -> str:
        return super().get_reset_query() + _SESSION_SETTINGS


async def _init_connection(conn: asyncpg.Connection) -> None:
    await register_vector(conn)
    await conn.execute(_SESSION_SETTINGS)


async def init_pool() -> None:
    global _pool
    _pool = await asyncpg.create_pool(
        get_settings().database_url,
        min_size=1,
        max_size=5,
        init=_init_connection,
        connection_class=_Connection,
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
