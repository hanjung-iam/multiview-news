"""多方比較：請 Claude 比較不同媒體對同一事件的報導。

步驟：
  1. 用 find_related 找出相關報導（與網站「其他媒體怎麼報導」相同），挑出不同媒體的文章，最多 MAX_ARTICLES 篇
  2. 嘗試抓全文（抓不到就用導言＋AI 摘要）
  3. Claude 以結構化輸出整理：共同事實／報導角度差異／說法不一致／單一媒體提到
  4. 結果存入 article_comparisons 表，之後直接讀取（可要求重新比較）

原則：只呈現「誰說了什麼」，不判斷哪家正確，也不標示媒體立場。
"""

import asyncio
import json
import logging
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field

from app.ai.client import FALLBACK_BETA, get_client
from app.ai.fulltext import fetch_fulltext
from app.api.schemas import ARTICLE_COLUMNS, ARTICLE_FROM
from app.config import get_settings
from app.db import get_pool
from app.ingest.normalize import TW_TZ
from app.search import find_related

log = logging.getLogger(__name__)

MAX_ARTICLES = 6          # 含原文章，最多比較幾篇（控制成本）
FULLTEXT_CHARS = 3000     # 每篇全文最多帶幾個字
EFFORT = "medium"         # 比較需要較多推理；想省錢可改 low（見開發筆記 A11）


class NotEnoughSources(Exception):
    """相關報導不足（少於兩家媒體），無法比較。"""


# ---------- 結構化輸出 ----------

class Statement(BaseModel):
    text: str = Field(description="一句繁體中文陳述")
    sources: list[int] = Field(description="提到這點的文章編號（例如 [1, 3]）")


class Position(BaseModel):
    source: int = Field(description="文章編號")
    text: str = Field(description="這篇報導在此面向的說法或重點，一兩句繁體中文")


class Difference(BaseModel):
    aspect: str = Field(description="比較的面向，例如「報導重點」「引述對象」「傷亡人數」")
    positions: list[Position] = Field(description="各篇報導在這個面向的說法，至少兩篇")


class CoverageComparison(BaseModel):
    event: str = Field(description="用一句繁體中文描述這些報導共同關注的事件")
    excluded: list[int] = Field(description="與該事件無關、不納入比較的文章編號；全部相關則為空陣列")
    common_facts: list[Statement] = Field(description="兩篇以上報導都提到的事實，3–6 點")
    differences: list[Difference] = Field(description="報導角度、強調重點、引述對象等的差異，0–4 個面向")
    conflicts: list[Difference] = Field(description="事實說法互相不一致之處（數字、時間、因果等）；沒有則為空陣列")
    unique_points: list[Statement] = Field(description="只有一篇報導提到的重要資訊，0–6 點")
    note: str = Field(description="給讀者的一句提醒，例如資訊來源的限制；沒有則為空字串")


SYSTEM_PROMPT = """你是新聞比較助理，為台灣讀者比較不同媒體對同一事件的報導。

規則：
- 只根據提供的報導內容比較，不加入文章以外的資訊或推測。
- 不判斷哪家媒體正確、不評論真假，也不替媒體標示政治立場或傾向。
- 「差異」描述各家的報導重點、引述對象、用詞框架有何不同，用中性的語氣陳述（例如「A 著重…，B 則著重…」）。
- 「說法不一致」只列事實層面互相矛盾之處（如數字、時間、因果），並列各家說法，不下結論。
- 同一家媒體的兩篇報導不算「多家媒體共同報導」。
- 文章編號必須使用提供的編號；與主要事件無關的文章列入 excluded，不要在其他欄位引用。
- 英文報導請翻譯成繁體中文；人名、機構若有台灣通行譯名就使用譯名。
- 若某些文章只有導言或摘要（沒有全文），比較時要保守，必要時在 note 說明。"""


# ---------- 準備資料 ----------

def _fmt_time(dt: datetime) -> str:
    return dt.astimezone(TW_TZ).strftime("%Y-%m-%d %H:%M")


async def _select_articles(article_id: UUID) -> list:
    """原文章＋相關報導，優先挑不同媒體，最多 MAX_ARTICLES 篇。"""
    async with get_pool().acquire() as conn:
        base = await conn.fetchrow(
            f"select {ARTICLE_COLUMNS} from {ARTICLE_FROM} where a.id = $1", article_id
        )
        if base is None:
            raise LookupError("找不到這篇新聞")
        related = await find_related(conn, article_id, columns=ARTICLE_COLUMNS,
                                     from_sql=ARTICLE_FROM, k=12) or []
    seen_sources = {base["source_name"]}
    first, second = [], []  # 每家媒體的第一篇優先，第二篇補位
    for r in related:
        (second if r["source_name"] in seen_sources else first).append(r)
        seen_sources.add(r["source_name"])
    chosen = [base, *first, *second][:MAX_ARTICLES]
    if len({r["source_name"] for r in chosen}) < 2:
        raise NotEnoughSources("目前只有一家媒體報導這則新聞，無法比較")
    return chosen


def _article_block(n: int, row, fulltext: str | None) -> str:
    parts = [
        f"【文章 {n}】",
        f"媒體：{row['source_name']}（{'中文' if row['language'] == 'zh' else '英文'}）",
        f"發布時間：{_fmt_time(row['published_at'])}",
        f"標題：{row['title']}",
        f"導言：{row['description'] or '（無）'}",
    ]
    if fulltext:
        parts.append(f"全文（節錄）：\n{fulltext[:FULLTEXT_CHARS]}")
    elif row["ai_summary"]:
        parts.append(f"AI 摘要（無法取得全文）：{row['ai_summary']}")
    else:
        parts.append("全文：（無法取得，僅有標題與導言）")
    return "\n".join(parts)


def _clean(result: CoverageComparison, count: int) -> dict[str, Any]:
    """移除不存在或已排除的文章編號，避免前端顯示錯誤的來源。"""
    excluded = {n for n in result.excluded if 1 <= n <= count}
    valid = set(range(1, count + 1)) - excluded

    def keep_statements(items: list[Statement]) -> list[dict]:
        out = []
        for s in items:
            srcs = sorted({n for n in s.sources if n in valid})
            if srcs:
                out.append({"text": s.text, "sources": srcs})
        return out

    def keep_differences(items: list[Difference]) -> list[dict]:
        out = []
        for d in items:
            pos = [{"source": p.source, "text": p.text} for p in d.positions if p.source in valid]
            if len(pos) >= 2:
                out.append({"aspect": d.aspect, "positions": pos})
        return out

    return {
        "event": result.event,
        "excluded": sorted(excluded),
        "common_facts": keep_statements(result.common_facts),
        "differences": keep_differences(result.differences),
        "conflicts": keep_differences(result.conflicts),
        "unique_points": keep_statements(result.unique_points),
        "note": result.note,
    }


# ---------- 對外函式 ----------

async def get_cached(article_id: UUID) -> dict[str, Any] | None:
    async with get_pool().acquire() as conn:
        row = await conn.fetchrow(
            "select * from public.article_comparisons where article_id = $1", article_id
        )
        if row is None:
            return None
        articles = await conn.fetch(
            f"select {ARTICLE_COLUMNS} from {ARTICLE_FROM} where a.id = any($1::uuid[])",
            row["compared_ids"],
        )
    by_id = {a["id"]: a for a in articles}
    result = row["result"]
    if isinstance(result, str):
        result = json.loads(result)
    return {
        "article_id": str(article_id),
        "created_at": row["created_at"].isoformat(),
        "model": row["model"],
        "articles": [
            {"n": i, "id": str(a["id"]), "title": a["title"], "source": a["source_name"],
             "url": a["url"], "language": a["language"],
             "published_at": a["published_at"].isoformat()}
            for i, aid in enumerate(row["compared_ids"], start=1)
            if (a := by_id.get(aid)) is not None
        ],
        "result": result,
        "usage": {"input_tokens": row["input_tokens"], "output_tokens": row["output_tokens"]},
    }


async def compare_coverage(article_id: UUID) -> dict[str, Any]:
    """產生（或重新產生）比較結果並存入資料庫。約 20–60 秒。"""
    chosen = await _select_articles(article_id)
    fulltexts = await asyncio.gather(*(fetch_fulltext(r["url"]) for r in chosen))
    prompt = "\n\n".join(_article_block(i, r, t) for i, (r, t) in
                         enumerate(zip(chosen, fulltexts), start=1))
    prompt += "\n\n請比較以上報導。"

    response = await get_client().beta.messages.parse(
        model=get_settings().claude_model,
        max_tokens=16000,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": prompt}],
        output_format=CoverageComparison,
        output_config={"effort": EFFORT},
        betas=[FALLBACK_BETA],
        fallbacks="default",
    )
    if response.stop_reason == "refusal":
        raise RuntimeError(f"Claude 拒絕處理：{response.stop_details}")
    if response.stop_reason == "max_tokens" or response.parsed_output is None:
        raise RuntimeError(f"輸出不完整（stop_reason={response.stop_reason}）")

    result = _clean(response.parsed_output, len(chosen))
    usage = response.usage
    log.info("比較完成 %s：%d 篇、全文 %d 篇、tokens in=%d out=%d", article_id, len(chosen),
             sum(t is not None for t in fulltexts), usage.input_tokens, usage.output_tokens)
    async with get_pool().acquire() as conn:
        await conn.execute(
            """
            insert into public.article_comparisons
              (article_id, compared_ids, result, model, input_tokens, output_tokens)
            values ($1, $2, $3, $4, $5, $6)
            on conflict (article_id) do update set
              compared_ids = excluded.compared_ids, result = excluded.result,
              model = excluded.model, input_tokens = excluded.input_tokens,
              output_tokens = excluded.output_tokens, created_at = now()
            """,
            article_id, [r["id"] for r in chosen], json.dumps(result, ensure_ascii=False),
            get_settings().claude_model, usage.input_tokens, usage.output_tokens,
        )
    cached = await get_cached(article_id)
    assert cached is not None
    return cached
