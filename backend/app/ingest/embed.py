"""為尚未有向量的文章產生 embedding。"""

import asyncio
import logging
import time

import asyncpg

from app.embedding import article_text, embed_texts

log = logging.getLogger(__name__)


async def _write_vectors(pool: asyncpg.Pool, pairs: list, attempts: int = 3) -> None:
    """寫入向量；運算期間連線可能已被網路中斷，失敗時換新連線重試。"""
    for attempt in range(1, attempts + 1):
        try:
            async with pool.acquire() as conn:
                await conn.executemany(
                    "update public.articles set embedding = $2 where id = $1", pairs
                )
            return
        except (asyncpg.exceptions.ConnectionDoesNotExistError,
                asyncpg.exceptions.InterfaceError, OSError) as exc:
            if attempt == attempts:
                raise
            log.warning("寫入向量失敗（第 %d 次），重試：%s", attempt, exc)
            await asyncio.sleep(2 * attempt)


async def embed_pending(pool: asyncpg.Pool, chunk_size: int = 64, limit: int | None = None) -> int:
    """依發布時間由新到舊處理，回傳完成的篇數。"""
    done = 0
    started = time.monotonic()
    while limit is None or done < limit:
        take = chunk_size if limit is None else min(chunk_size, limit - done)
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                select id, title, description, ai_summary from public.articles
                where embedding is null
                order by published_at desc
                limit $1
                """,
                take,
            )
        if not rows:
            break
        texts = [article_text(r["title"], r["description"], r["ai_summary"]) for r in rows]
        vectors = await asyncio.to_thread(embed_texts, texts)
        await _write_vectors(pool, [(r["id"], v) for r, v in zip(rows, vectors)])
        done += len(rows)
        log.info("已產生向量 %d 篇（%.0f 秒）", done, time.monotonic() - started)
    return done
