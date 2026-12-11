"""暫時抓取文章全文供 LLM 摘要使用（不寫入資料庫）。"""

import asyncio
import logging

import httpx
import trafilatura

from app.ingest.feeds import USER_AGENT

log = logging.getLogger(__name__)

MAX_CHARS = 6000  # 約 3–4k tokens，足夠摘要且控制成本


async def fetch_fulltext(url: str) -> str | None:
    try:
        async with httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT}, timeout=15, follow_redirects=True
        ) as client:
            resp = await client.get(url)
            resp.raise_for_status()
    except Exception as exc:  # noqa: BLE001 - 被擋或逾時就改用 RSS 導言
        log.info("全文抓取失敗 %s：%s", url, type(exc).__name__)
        return None
    text = await asyncio.to_thread(
        trafilatura.extract, resp.text, include_comments=False, include_tables=False,
        favor_precision=True,
    )
    if not text or len(text) < 200:
        return None
    return text[:MAX_CHARS]
