"""AI 新聞助理：Claude 透過工具查詢新聞資料庫（RAG），回答附來源引用。

流程（手動 agentic loop）：
  1. 把對話送給 Claude，附上三個工具：search_news／latest_news／get_article
  2. Claude 決定要查什麼（通常中英文各查一次）→ 我們在本機執行工具（查 Supabase）
  3. 工具結果以 search_result 區塊回傳，Claude 回答時會自動產生 citations（引用到哪篇文章）
  4. 重複直到 Claude 不再呼叫工具，或達到 MAX_ROUNDS

串流事件（NDJSON，每行一個 JSON）：
  {"type": "status", "text": "..."}            正在做什麼（搜尋關鍵字等）
  {"type": "delta",  "text": "..."}            回答文字（即時）
  {"type": "answer", "segments": [...], "sources": [...], "usage": {...}}
                                               最終回答：文字片段＋引用編號，取代前面的 delta
  {"type": "error",  "message": "..."}
"""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

import anthropic
from pydantic import BaseModel, Field

from app.ai.client import FALLBACK_BETA, get_client
from app.api.schemas import ARTICLE_COLUMNS, ARTICLE_FROM
from app.config import get_settings
from app.db import get_pool
from app.ingest.normalize import TW_TZ
from app.search import INFORMATIVE, VISIBLE, search

log = logging.getLogger(__name__)

MAX_ROUNDS = 5          # 一個問題最多幾輪工具呼叫（控制成本與延遲）
MAX_TOKENS = 16000
EFFORT = "low"          # 對話類任務用 low 即可；回答品質不足時可調成 medium（見開發筆記 A7）
PRICE_IN, PRICE_OUT, PRICE_CACHE_READ, PRICE_CACHE_WRITE = 4.0, 20.0, 0.4, 5.0  # USD / MTok

CATEGORIES = ["politics", "international", "business", "technology", "society",
              "health", "science", "entertainment", "sports", "lifestyle"]

SYSTEM_PROMPT = """你是「Polyphony」新聞網站的 AI 新聞助理，替台灣讀者回答與新聞有關的問題。

查資料：
- 一律先用工具查本站新聞資料庫，再根據查到的內容回答。
- 本站有中文與英文媒體。查詢時通常中文、英文關鍵字各搜尋一次（英文用英文關鍵字並設 language="en"），才能涵蓋國際媒體的報導。
- 第一次結果不理想時，換個關鍵字或放寬條件再查；問「最近／今天有什麼新聞」時用 latest_news。
- 需要某篇文章更完整的重點時才用 get_article。

回答：
- 只陳述查到的新聞內容，並引用來源。資料庫沒有相關報導時直接說「本站目前沒有找到相關報導」，不要用自己的知識補充新聞事實；若需要解釋背景概念，明確標示那是一般背景說明。
- 不判斷新聞真假，也不替媒體標示政治立場。不同媒體說法不一致時，並列各家說法並註明是哪家媒體。
- 提到時間時用具體日期（報導的發布日期），不要說「昨天」「上週」。
- 使用繁體中文（台灣用語），簡潔清楚，適度使用條列；不需要在最後列出參考資料清單（網頁會自動顯示來源）。"""


# ---------- 工具定義 ----------

TOOLS: list[dict[str, Any]] = [
    {
        "name": "search_news",
        "description": (
            "以關鍵字或問題搜尋本站新聞資料庫（語意＋關鍵字混合搜尋），回傳最相關的新聞摘要。"
            "中文查詢也能找到部分英文新聞，但要完整涵蓋英文媒體，請另外用英文關鍵字並設 language='en'。"
        ),
        "eager_input_streaming": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "搜尋關鍵字或問題，例如「台積電 美國設廠」或 \"TSMC Arizona\""},
                "language": {"type": "string", "enum": ["zh", "en"], "description": "只搜尋中文或英文新聞；不填則兩者都搜"},
                "category": {"type": "string", "enum": CATEGORIES, "description": "限定分類（可省略）"},
                "since_days": {"type": "integer", "minimum": 1, "maximum": 90, "description": "只搜尋最近幾天的新聞（可省略）"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10, "description": "回傳筆數，預設 6"},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    {
        "name": "latest_news",
        "description": "列出最新發布的新聞（依時間排序），適合回答「今天／最近有什麼新聞」這類問題。",
        "eager_input_streaming": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "category": {"type": "string", "enum": CATEGORIES, "description": "限定分類（可省略）"},
                "language": {"type": "string", "enum": ["zh", "en"], "description": "限定語言（可省略）"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 15, "description": "回傳筆數，預設 10"},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "get_article",
        "description": "依文章 ID 取得單篇新聞的完整資訊（導言、AI 摘要、重點條列、關鍵字）。文章 ID 來自 search_news 或 latest_news 的結果。",
        "eager_input_streaming": True,
        "input_schema": {
            "type": "object",
            "properties": {"article_id": {"type": "string", "description": "文章 ID（UUID）"}},
            "required": ["article_id"],
            "additionalProperties": False,
        },
    },
]


# 工具輸入驗證（eager_input_streaming 時伺服器不驗證，必須自己驗）
class SearchNewsInput(BaseModel, extra="forbid"):
    query: str = Field(min_length=1, max_length=200)
    language: Literal["zh", "en"] | None = None
    category: Literal[tuple(CATEGORIES)] | None = None  # type: ignore[valid-type]
    since_days: int | None = Field(default=None, ge=1, le=90)
    limit: int = Field(default=6, ge=1, le=10)


class LatestNewsInput(BaseModel, extra="forbid"):
    category: Literal[tuple(CATEGORIES)] | None = None  # type: ignore[valid-type]
    language: Literal["zh", "en"] | None = None
    limit: int = Field(default=10, ge=1, le=15)


class GetArticleInput(BaseModel, extra="forbid"):
    article_id: UUID


# ---------- 工具執行 ----------

class SourceRef(BaseModel):
    """回答中被引用的文章（前端用來顯示來源清單）。"""
    n: int = 0
    id: UUID
    title: str
    source: str
    url: str
    published_at: datetime


def _fmt_time(dt: datetime) -> str:
    return dt.astimezone(TW_TZ).strftime("%Y-%m-%d %H:%M")


def _search_result(row, *, detail: bool = False) -> dict[str, Any]:
    """把一篇文章轉成 search_result 區塊（Claude 可直接引用）。"""
    meta = (f"文章ID：{row['id']}\n媒體：{row['source_name']}\n"
            f"發布時間：{_fmt_time(row['published_at'])}（台灣時間）\n語言：{row['language']}")
    body: list[str] = []
    if row["ai_summary"]:
        body.append(f"AI 摘要：{row['ai_summary']}")
    if row["description"] and (detail or not row["ai_summary"]):
        body.append(f"導言：{row['description'][:1500 if detail else 400]}")
    if detail and row["ai_key_points"]:
        points = row["ai_key_points"]
        if isinstance(points, str):
            points = json.loads(points)
        body.append("重點：\n" + "\n".join(f"- {p}" for p in points))
    if not body:
        body.append("（僅有標題，沒有導言或摘要）")
    return {
        "type": "search_result",
        "source": row["url"],
        "title": f"{row['source_name']}｜{row['title']}",
        "content": [{"type": "text", "text": meta}, {"type": "text", "text": "\n".join(body)}],
        "citations": {"enabled": True},
    }


async def _fetch_rows(ids: list[UUID]):
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            f"select {ARTICLE_COLUMNS} from {ARTICLE_FROM} where a.id = any($1::uuid[]) and {VISIBLE}", ids
        )
    by_id = {r["id"]: r for r in rows}
    return [by_id[i] for i in ids if i in by_id]


async def _run_tool(name: str, raw: Any, seen: dict[str, SourceRef]) -> tuple[list | str, bool]:
    """執行工具，回傳 (tool_result content, is_error)。seen 記錄出現過的文章（以 URL 對應引用）。"""
    try:
        if name == "search_news":
            args = SearchNewsInput.model_validate(raw)
            async with get_pool().acquire() as conn:
                hits = await search(conn, args.query.strip(), k=args.limit, category=args.category,
                                    language=args.language, since_days=args.since_days)
            rows = await _fetch_rows([h.id for h in hits])
        elif name == "latest_news":
            args = LatestNewsInput.model_validate(raw)
            clauses, params = [INFORMATIVE, VISIBLE], [args.limit]
            for col, value in (("a.category", args.category), ("a.language", args.language)):
                if value:
                    params.append(value)
                    clauses.append(f"{col} = ${len(params)}")
            async with get_pool().acquire() as conn:
                rows = await conn.fetch(
                    f"select {ARTICLE_COLUMNS} from {ARTICLE_FROM} where {' and '.join(clauses)} "
                    "order by a.published_at desc limit $1",
                    *params,
                )
        elif name == "get_article":
            args = GetArticleInput.model_validate(raw)
            rows = await _fetch_rows([args.article_id])
            if not rows:
                return "找不到這個文章 ID。", True
        else:
            return f"未知的工具：{name}", True
    except ValueError as e:  # pydantic ValidationError 是 ValueError 的子類別
        return f"工具參數不正確：{e}", True

    if not rows:
        return "沒有找到符合條件的新聞。可以換個關鍵字、改用另一種語言，或放寬條件再試。", False
    for r in rows:
        seen.setdefault(r["url"], SourceRef(
            id=r["id"], title=r["title"], source=r["source_name"], url=r["url"],
            published_at=r["published_at"],
        ))
    return [_search_result(r, detail=(name == "get_article")) for r in rows], False


def _status_text(name: str, raw: Any) -> str:
    raw = raw if isinstance(raw, dict) else {}
    if name == "search_news":
        lang = {"zh": "中文", "en": "英文"}.get(raw.get("language", ""), "")
        return f"搜尋{lang}新聞：「{raw.get('query', '')}」"
    if name == "latest_news":
        return "查看最新新聞"
    if name == "get_article":
        return "閱讀文章內容"
    return f"使用工具 {name}"


# ---------- 回答組裝 ----------

def _build_answer(content: list, seen: dict[str, SourceRef]) -> tuple[list[dict], list[SourceRef]]:
    """把最終回答的 text 區塊轉成 [{text, cites:[n...]}]，並依首次引用順序替來源編號。"""
    numbered: dict[str, SourceRef] = {}
    segments: list[dict] = []
    for block in content:
        if block.type != "text":
            continue
        cites: list[int] = []
        for c in block.citations or []:
            url = getattr(c, "source", None)
            ref = seen.get(url) if url else None
            if ref is None:
                continue
            if url not in numbered:
                numbered[url] = ref.model_copy(update={"n": len(numbered) + 1})
            if numbered[url].n not in cites:
                cites.append(numbered[url].n)
        segments.append({"text": block.text, "cites": cites})
    return segments, list(numbered.values())


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=8000)


def _usage_dict(totals: dict[str, int]) -> dict[str, Any]:
    cost = (totals["input"] * PRICE_IN + totals["output"] * PRICE_OUT
            + totals["cache_read"] * PRICE_CACHE_READ
            + totals["cache_write"] * PRICE_CACHE_WRITE) / 1_000_000
    return {**totals, "est_cost_usd": round(cost, 4)}


async def answer_stream(history: list[ChatTurn]) -> AsyncIterator[dict[str, Any]]:
    """執行一次問答，逐步產生串流事件。history 最後一則必須是使用者的問題。"""
    client = get_client()
    today = datetime.now(TW_TZ).strftime("%Y-%m-%d")
    # 日期放在 system 最後：同一天內前綴不變，可以命中 prompt cache
    system = f"{SYSTEM_PROMPT}\n\n今天是 {today}（台灣時間）。"
    messages: list[dict[str, Any]] = [{"role": t.role, "content": t.content} for t in history]
    seen: dict[str, SourceRef] = {}
    totals = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
    json_retries = 0
    rounds = 0

    while True:
        rounds += 1
        # 最後一輪不再提供工具，強迫 Claude 根據已查到的內容作答
        allow_tools = rounds <= MAX_ROUNDS
        try:
            async with client.beta.messages.stream(
                model=get_settings().claude_model,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=messages,
                tools=TOOLS,
                tool_choice={"type": "auto"} if allow_tools else {"type": "none"},
                output_config={"effort": EFFORT},
                cache_control={"type": "ephemeral"},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            ) as stream:
                async for event in stream:
                    if event.type == "text":
                        yield {"type": "delta", "text": event.text}
                response = await stream.get_final_message()
            json_retries = 0
        except ValueError:
            # 工具參數 JSON 完全無法解析（eager streaming 下可能發生）：重送這一輪（最多 2 次）
            json_retries += 1
            if json_retries > 2:
                yield {"type": "error", "message": "AI 回應格式錯誤，請再試一次。"}
                return
            continue
        except anthropic.RateLimitError:
            yield {"type": "error", "message": "AI 服務目前繁忙，請稍後再試。"}
            return
        except anthropic.APIConnectionError:
            yield {"type": "error", "message": "無法連線到 AI 服務，請檢查網路後再試。"}
            return
        except anthropic.APIStatusError as e:
            log.exception("assistant API error")
            yield {"type": "error", "message": f"AI 服務錯誤（{e.status_code}），請稍後再試。"}
            return

        u = response.usage
        totals["input"] += u.input_tokens
        totals["output"] += u.output_tokens
        totals["cache_read"] += u.cache_read_input_tokens or 0
        totals["cache_write"] += u.cache_creation_input_tokens or 0

        if response.stop_reason == "refusal":
            yield {"type": "error", "message": "這個問題無法回答，請換個方式提問。"}
            return
        if response.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": response.content})
            continue

        tool_uses = [b for b in response.content if b.type == "tool_use"]
        if not tool_uses:
            segments, sources = _build_answer(response.content, seen)
            if response.stop_reason == "max_tokens":
                segments.append({"text": "\n\n（回答過長已截斷）", "cites": []})
            usage = _usage_dict(totals)
            log.info("assistant answered: rounds=%d sources=%d usage=%s", rounds, len(sources), usage)
            yield {"type": "answer", "segments": segments,
                   "sources": [s.model_dump(mode="json") for s in sources], "usage": usage}
            return
        if response.stop_reason == "max_tokens":
            yield {"type": "error", "message": "AI 回應過長被截斷，請再試一次。"}
            return

        for b in tool_uses:
            yield {"type": "status", "text": _status_text(b.name, b.input)}
        outputs = await asyncio.gather(*(_run_tool(b.name, b.input, seen) for b in tool_uses))
        messages.append({"role": "assistant", "content": response.content})
        messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": b.id, "content": content, "is_error": is_error}
            for b, (content, is_error) in zip(tool_uses, outputs)
        ]})
