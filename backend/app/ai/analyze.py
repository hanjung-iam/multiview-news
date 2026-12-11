"""文章 AI 分析：分類、摘要、重點、關鍵字、實體（一次 Claude 呼叫）。"""

import asyncio
import json
import logging
from typing import Literal

import asyncpg
from pydantic import BaseModel, Field

from app.ai.client import FALLBACK_BETA, get_client
from app.ai.fulltext import fetch_fulltext
from app.config import get_settings
from app.embedding import article_text, embed_texts

log = logging.getLogger(__name__)

Category = Literal[
    "politics", "international", "business", "technology", "society",
    "health", "science", "entertainment", "sports", "lifestyle",
]
EntityType = Literal["person", "organization", "location", "event", "other"]


class Entity(BaseModel):
    name: str = Field(description="實體名稱。有通行繁體中文譯名者用譯名，否則保留原文")
    type: EntityType


class ArticleAnalysis(BaseModel):
    category: Category
    summary: str = Field(description="繁體中文摘要，2–3 句、120 字以內")
    key_points: list[str] = Field(description="3–5 個繁體中文重點，每點一句")
    keywords: list[str] = Field(description="3–6 個繁體中文關鍵字")
    entities: list[Entity] = Field(description="文中重要的人物、組織、地點、事件，最多 10 個")


SYSTEM_PROMPT = """你是新聞整理助理，為台灣讀者把中英文新聞整理成繁體中文（台灣用語）。

規則：
- 只根據提供的文章內容整理，不加入文章沒有的資訊、推測或評論。
- 保持中立：轉述各方說法時標明是誰說的（例如「白宮表示」），不替任何一方下結論。
- 英文新聞請翻譯成繁體中文；人名、機構若有台灣通行譯名就使用譯名（例如 Nvidia → 輝達）。
- 若只有標題與導言、資訊不足，摘要就簡短陳述已知事實，不要自行補充。
- 分類從 politics（政治）、international（國際）、business（財經）、technology（科技）、society（社會）、
  health（健康）、science（科學）、entertainment（娛樂）、sports（體育）、lifestyle（生活）擇一。
  台灣以外國家的政治、外交、戰爭歸 international。"""


def _build_prompt(row: asyncpg.Record, fulltext: str | None) -> str:
    parts = [
        f"來源：{row['source_name']}",
        f"標題：{row['title']}",
        f"導言：{row['description'] or '（無）'}",
    ]
    if row["category"]:
        parts.append(f"來源頻道的分類（僅供參考）：{row['category']}")
    parts.append(f"全文：\n{fulltext}" if fulltext else "全文：（無法取得，請僅依標題與導言整理）")
    return "\n".join(parts)


usage_totals = {"input_tokens": 0, "output_tokens": 0}


async def analyze_article(row: asyncpg.Record) -> tuple[ArticleAnalysis, bool]:
    """回傳 (分析結果, 是否有用到全文)。"""
    fulltext = await fetch_fulltext(row["url"])
    response = await get_client().beta.messages.parse(
        model=get_settings().claude_model,
        max_tokens=4000,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": _build_prompt(row, fulltext)}],
        output_format=ArticleAnalysis,
        output_config={"effort": "low"},  # 摘要屬於簡單任務，低 effort 即可
        betas=[FALLBACK_BETA],
        fallbacks="default",
    )
    usage_totals["input_tokens"] += response.usage.input_tokens
    usage_totals["output_tokens"] += response.usage.output_tokens
    if response.stop_reason == "refusal":
        raise RuntimeError(f"Claude 拒絕處理：{response.stop_details}")
    if response.stop_reason == "max_tokens" or response.parsed_output is None:
        raise RuntimeError(f"輸出不完整（stop_reason={response.stop_reason}）")
    return response.parsed_output, fulltext is not None


_SELECT = """
    select a.id, a.url, a.title, a.description, a.category, s.name as source_name
    from public.articles a join public.sources s on s.id = a.source_id
"""


async def _process_one(pool: asyncpg.Pool, row: asyncpg.Record) -> bool:
    async with pool.acquire() as conn:
        await conn.execute(
            "update public.articles set ai_status = 'processing' where id = $1", row["id"]
        )
    try:
        result, used_fulltext = await analyze_article(row)
    except Exception as exc:  # noqa: BLE001 - 記錄失敗，之後可重試
        log.warning("AI 處理失敗 %s：%s", row["id"], exc)
        async with pool.acquire() as conn:
            await conn.execute(
                "update public.articles set ai_status = 'failed', ai_error = $2 where id = $1",
                row["id"], f"{type(exc).__name__}: {exc}"[:1000],
            )
        return False

    entities = {(e.name.strip(), e.type) for e in result.entities if e.name.strip()}
    async with pool.acquire() as conn, conn.transaction():
        await conn.execute(
            """
            update public.articles set
              category = $2, ai_summary = $3, ai_key_points = $4, ai_keywords = $5,
              ai_model = $6, ai_status = 'done', ai_processed_at = now(), ai_error = null
            where id = $1
            """,
            row["id"], result.category, result.summary,
            json.dumps(result.key_points, ensure_ascii=False), result.keywords,
            get_settings().claude_model + ("" if used_fulltext else " (excerpt-only)"),
        )
        await conn.execute("delete from public.article_entities where article_id = $1", row["id"])
        await conn.executemany(
            "insert into public.article_entities (article_id, name, type) values ($1, $2, $3)",
            [(row["id"], name, etype) for name, etype in entities],
        )
    await _reembed(pool, row, result.summary)
    return True


async def _reembed(pool: asyncpg.Pool, row: asyncpg.Record, summary: str) -> None:
    """以 標題＋導言＋繁中摘要 重新產生向量（見 app/embedding.py article_text）。失敗不影響摘要結果。"""
    try:
        text = article_text(row["title"], row["description"], summary)
        vector = (await asyncio.to_thread(embed_texts, [text]))[0]
        async with pool.acquire() as conn:
            await conn.execute(
                "update public.articles set embedding = $2 where id = $1", row["id"], vector
            )
    except Exception as exc:  # noqa: BLE001
        log.warning("重新產生向量失敗 %s：%s", row["id"], exc)


async def process_articles(pool: asyncpg.Pool, ids: list) -> dict:
    """處理指定文章（例如使用者點開的文章）。"""
    async with pool.acquire() as conn:
        rows = await conn.fetch(_SELECT + " where a.id = any($1::uuid[])", ids)
    return await _run(pool, rows)


async def process_pending(pool: asyncpg.Pool, limit: int = 20, since_days: int = 3) -> dict:
    """批次處理：近幾天尚未處理的文章，各來源輪流挑最新的，避免集中在單一媒體。"""
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            _SELECT + """
            where a.id in (
              select id from (
                select id, published_at,
                       row_number() over (partition by source_id order by published_at desc) as rn
                from public.articles
                where ai_status in ('pending', 'failed')
                  and published_at > now() - make_interval(days => $2)
              ) ranked
              order by rn, published_at desc
              limit $1
            )
            """,
            limit, since_days,
        )
    return await _run(pool, rows)


async def _run(pool: asyncpg.Pool, rows: list, concurrency: int = 4) -> dict:
    sem = asyncio.Semaphore(concurrency)

    async def one(row):
        async with sem:
            return await _process_one(pool, row)

    before = dict(usage_totals)
    results = await asyncio.gather(*(one(r) for r in rows))
    tokens_in = usage_totals["input_tokens"] - before["input_tokens"]
    tokens_out = usage_totals["output_tokens"] - before["output_tokens"]
    return {
        "requested": len(rows), "done": sum(results), "failed": len(results) - sum(results),
        "input_tokens": tokens_in, "output_tokens": tokens_out,
        # Claude Opus 5.5 定價：輸入 $4、輸出 $20 / 每百萬 tokens
        "est_cost_usd": round(tokens_in * 4e-6 + tokens_out * 20e-6, 3),
    }
