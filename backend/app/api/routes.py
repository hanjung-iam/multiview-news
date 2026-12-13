"""公開 API：分類、來源、新聞列表、文章詳情、相關報導、多方比較、搜尋。"""

from typing import Annotated
from uuid import UUID

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, Request

from app.ai.analyze import process_articles
from app.ai.compare import NotEnoughSources, compare_coverage, get_cached
from app.api.schemas import (
    ARTICLE_COLUMNS, ARTICLE_FROM, ArticleCard, ArticleDetail, ArticleList, CategoryOut,
    SearchResult, SourceOut, to_card, to_detail,
)
from app.api.ratelimit import RateLimiter
from app.config import get_settings
from app.db import get_pool
from app.search import VISIBLE, SearchMode, find_related, search

router = APIRouter(prefix="/api")

CATEGORIES = ("politics", "international", "business", "technology", "society",
              "health", "science", "entertainment", "sports", "lifestyle")


async def get_conn():
    async with get_pool().acquire() as conn:
        yield conn


Conn = Annotated[asyncpg.Connection, Depends(get_conn)]
CategoryQ = Annotated[str | None, Query(pattern="^(" + "|".join(CATEGORIES) + ")$")]
LanguageQ = Annotated[str | None, Query(pattern="^(zh|en)$")]
_CAT = "(" + "|".join(CATEGORIES) + ")"
# 新聞列表可一次指定多個分類（逗號分隔），例如前端的「生活」＝ lifestyle,society,science,sports
CategoriesQ = Annotated[str | None, Query(pattern=f"^{_CAT}(,{_CAT})*$")]


async def _cards_by_ids(conn: asyncpg.Connection, ids: list[UUID],
                        sims: dict[UUID, float | None]) -> list[ArticleCard]:
    """依 ids 順序回傳文章卡片。"""
    if not ids:
        return []
    rows = await conn.fetch(
        f"select {ARTICLE_COLUMNS} from {ARTICLE_FROM} where a.id = any($1::uuid[])", ids
    )
    by_id = {r["id"]: r for r in rows}
    return [to_card(by_id[i], sims.get(i)) for i in ids if i in by_id]


@router.get("/categories", response_model=list[CategoryOut])
async def list_categories(conn: Conn):
    rows = await conn.fetch("select slug, name_zh from public.categories order by sort_order")
    return [CategoryOut(**dict(r)) for r in rows]


@router.get("/sources", response_model=list[SourceOut])
async def list_sources(conn: Conn):
    # 同一媒體有多個 feed（例如中央社各分類），合併為一筆
    rows = await conn.fetch(
        """
        select distinct on (name) id, name, language, region, homepage
        from public.sources where is_active order by name, id
        """
    )
    return [SourceOut(**dict(r)) for r in rows]


@router.get("/articles", response_model=ArticleList)
async def list_articles(
    conn: Conn,
    category: CategoriesQ = None,
    language: LanguageQ = None,
    source: Annotated[str | None, Query(description="媒體名稱，例如 中央社")] = None,
    summarized: Annotated[bool, Query(description="只顯示已有 AI 摘要的新聞")] = False,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
):
    clauses, params = [VISIBLE], []
    categories = category.split(",") if category else None
    for value, sql in ((categories, "a.category = any(${}::text[])"), (language, "a.language = ${}"),
                       (source, "s.name = ${}")):
        if value:
            params.append(value)
            clauses.append(sql.format(len(params)))
    if summarized:
        clauses.append("a.ai_status = 'done'")
    where = "where " + " and ".join(clauses)
    total = await conn.fetchval(f"select count(*) from {ARTICLE_FROM} {where}", *params)
    rows = await conn.fetch(
        f"""
        select {ARTICLE_COLUMNS} from {ARTICLE_FROM} {where}
        order by a.published_at desc
        offset ${len(params) + 1} limit ${len(params) + 2}
        """,
        *params, offset, limit,
    )
    return ArticleList(items=[to_card(r) for r in rows], total=total, offset=offset, limit=limit)


async def _detail(conn: asyncpg.Connection, article_id: UUID) -> ArticleDetail:
    row = await conn.fetchrow(
        f"select {ARTICLE_COLUMNS} from {ARTICLE_FROM} where a.id = $1 and {VISIBLE}", article_id
    )
    if row is None:
        raise HTTPException(404, "找不到這篇新聞")
    entities = await conn.fetch(
        "select name, type from public.article_entities where article_id = $1 order by type, name",
        article_id,
    )
    return to_detail(row, entities)


@router.get("/articles/{article_id}", response_model=ArticleDetail)
async def get_article(article_id: UUID, conn: Conn):
    return await _detail(conn, article_id)


@router.post("/articles/{article_id}/analyze", response_model=ArticleDetail)
async def analyze_article(article_id: UUID, conn: Conn):
    """尚未有 AI 摘要時才呼叫 Claude（約 3–8 秒）；已完成或處理中則直接回傳目前狀態。"""
    status = await conn.fetchval(
        "select ai_status::text from public.articles where id = $1", article_id
    )
    if status is None:
        raise HTTPException(404, "找不到這篇新聞")
    if status in ("pending", "failed", "skipped"):
        await process_articles(get_pool(), [article_id])
    return await _detail(conn, article_id)


@router.get("/articles/{article_id}/related", response_model=list[ArticleCard])
async def related_articles(
    article_id: UUID,
    conn: Conn,
    k: Annotated[int, Query(ge=1, le=20)] = 8,
    window_days: Annotated[int, Query(ge=1, le=30)] = 5,
    min_similarity: Annotated[float, Query(ge=0, le=1)] = 0.55,
    max_per_source: Annotated[int, Query(ge=1, le=5)] = 2,
):
    """其他媒體對同一事件的報導（向量相似＋發布時間相近），每家媒體最多 max_per_source 篇。"""
    rows = await find_related(
        conn, article_id, columns=ARTICLE_COLUMNS, from_sql=ARTICLE_FROM, k=k,
        window_days=window_days, min_similarity=min_similarity, max_per_source=max_per_source,
    )
    if rows is None:
        raise HTTPException(404, "找不到這篇新聞")
    return [to_card(r, r["similarity"]) for r in rows]


# 多方比較每次約 US$0.05–0.1；比較過的結果會存起來，只有第一次或「重新比較」才呼叫 Claude
compare_limiter = RateLimiter(5, message="比較請求太頻繁，請稍等一分鐘再試")


@router.get("/articles/{article_id}/compare")
async def get_comparison(article_id: UUID):
    """讀取已存的比較結果；尚未比較過回傳 404。"""
    cached = await get_cached(article_id)
    if cached is None:
        raise HTTPException(404, "尚未比較")
    return cached


@router.post("/articles/{article_id}/compare")
async def create_comparison(article_id: UUID, request: Request, refresh: bool = False):
    """請 Claude 比較各家媒體的報導（約 20–60 秒）。已有結果且未要求 refresh 時直接回傳。"""
    if not refresh and (cached := await get_cached(article_id)) is not None:
        return cached
    if not get_settings().anthropic_api_key:
        raise HTTPException(503, "後端未設定 ANTHROPIC_API_KEY")
    compare_limiter.check(request)
    try:
        return await compare_coverage(article_id)
    except LookupError:
        raise HTTPException(404, "找不到這篇新聞") from None
    except NotEnoughSources as e:
        raise HTTPException(422, str(e)) from None
    except RuntimeError as e:
        raise HTTPException(502, f"AI 比較失敗：{e}") from None


@router.get("/search", response_model=SearchResult)
async def search_articles(
    conn: Conn,
    q: Annotated[str, Query(min_length=1, max_length=200)],
    mode: SearchMode = "hybrid",
    k: Annotated[int, Query(ge=1, le=50)] = 20,
    category: CategoryQ = None,
    language: LanguageQ = None,
    since_days: Annotated[int | None, Query(ge=1, le=90)] = None,
):
    hits = await search(conn, q.strip(), mode=mode, k=k, category=category,
                        language=language, since_days=since_days)
    items = await _cards_by_ids(conn, [h.id for h in hits], {h.id: h.similarity for h in hits})
    return SearchResult(query=q, mode=mode, items=items)
