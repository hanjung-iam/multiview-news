"""抓取流程：同步來源 → 抓 RSS → 去除重複 → 寫入資料庫 → 記錄 ingest_runs。"""

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone

import asyncpg
import httpx

from app.ingest.feeds import USER_AGENT, ParsedArticle, Source, fetch_feed, sync_sources

log = logging.getLogger(__name__)

_LOCK_KEY = 7_202_612  # advisory lock：避免排程與登入觸發同時執行
MAX_CONCURRENCY = 6


class IngestAlreadyRunning(Exception):
    pass


async def _fetch_all(sources: list[Source]) -> list[tuple[Source, list[ParsedArticle] | Exception]]:
    sem = asyncio.Semaphore(MAX_CONCURRENCY)

    async def one(client: httpx.AsyncClient, src: Source):
        async with sem:
            try:
                return src, await fetch_feed(client, src)
            except Exception as exc:  # noqa: BLE001 - 單一來源失敗不影響其他來源
                return src, exc

    async with httpx.AsyncClient(
        headers={"User-Agent": USER_AGENT}, timeout=20, follow_redirects=True
    ) as client:
        return await asyncio.gather(*(one(client, s) for s in sources))


async def _filter_new(
    conn: asyncpg.Connection, articles: list[ParsedArticle]
) -> tuple[list[ParsedArticle], int]:
    """去除重複：同網址、或同來源同內容 hash（含本批次內與資料庫既有資料）。"""
    existing_urls = {
        r["url"] for r in await conn.fetch(
            "select url from public.articles where url = any($1::text[])",
            [a.url for a in articles],
        )
    }
    existing_hashes = {
        (r["source_id"], r["content_hash"]) for r in await conn.fetch(
            "select source_id, content_hash from public.articles where content_hash = any($1::text[])",
            [a.content_hash for a in articles],
        )
    }
    seen_urls, seen_hashes = set(existing_urls), set(existing_hashes)
    fresh: list[ParsedArticle] = []
    for a in articles:
        key = (a.source.id, a.content_hash)
        if a.url in seen_urls or key in seen_hashes:
            continue
        seen_urls.add(a.url)
        seen_hashes.add(key)
        fresh.append(a)
    return fresh, len(articles) - len(fresh)


async def run_ingest(pool: asyncpg.Pool, trigger: str = "manual", max_age_days: int = 7) -> dict:
    async with pool.acquire() as conn:
        if not await conn.fetchval("select pg_try_advisory_lock($1)", _LOCK_KEY):
            raise IngestAlreadyRunning("另一個抓取程序正在執行")
        run_id = await conn.fetchval(
            "insert into public.ingest_runs (trigger) values ($1) returning id", trigger
        )
        try:
            stats = await _run(conn, max_age_days)
            await conn.execute(
                "update public.ingest_runs set status = 'success', finished_at = now(), stats = $2 where id = $1",
                run_id, json.dumps(stats, ensure_ascii=False),
            )
            return stats
        except Exception as exc:
            await conn.execute(
                "update public.ingest_runs set status = 'failed', finished_at = now(), error = $2 where id = $1",
                run_id, f"{type(exc).__name__}: {exc}"[:2000],
            )
            raise
        finally:
            await conn.execute("select pg_advisory_unlock($1)", _LOCK_KEY)


async def _run(conn: asyncpg.Connection, max_age_days: int) -> dict:
    sources = await sync_sources(conn)
    results = await _fetch_all(sources)

    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=max_age_days)
    candidates: list[ParsedArticle] = []
    per_source: dict[str, int] = {}
    failed: dict[str, str] = {}
    too_old = 0

    for src, result in results:
        if isinstance(result, Exception):
            msg = f"{type(result).__name__}: {result}"[:500]
            failed[src.feed_url] = msg
            await conn.execute(
                "update public.sources set last_error = $2 where id = $1", src.id, msg
            )
            log.warning("抓取失敗 %s：%s", src.feed_url, msg)
            continue
        await conn.execute(
            "update public.sources set last_fetched_at = now(), last_error = null where id = $1", src.id
        )
        for a in result:
            if a.published_at is not None and a.published_at < cutoff:
                too_old += 1
                continue
            candidates.append(a)

    fresh, duplicates = await _filter_new(conn, candidates)

    rows = [
        (a.source.id, a.url, a.guid, a.title, a.description or None, a.author, a.image_url,
         a.source.language, a.published_at or now, a.content_hash, a.source.category_hint)
        for a in fresh
    ]
    if rows:
        await conn.executemany(
            """
            insert into public.articles
              (source_id, url, guid, title, description, author, image_url,
               language, published_at, content_hash, category)
            values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
            on conflict (url) do nothing
            """,
            rows,
        )
    for a in fresh:
        per_source[a.source.name] = per_source.get(a.source.name, 0) + 1

    return {
        "sources": len(sources),
        "sources_failed": len(failed),
        "fetched": len(candidates) + too_old,
        "too_old": too_old,
        "duplicates": duplicates,
        "inserted": len(rows),
        "per_source": per_source,
        "errors": failed,
    }
