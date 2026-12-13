"""搜尋：語意（bge-m3）＋關鍵字（ILIKE），以 Reciprocal Rank Fusion 合併。

RAG 與 AI 助理也會共用這裡的函式。
"""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID

import asyncpg
import numpy as np

from app.embedding import embed_query

SearchMode = Literal["hybrid", "semantic", "keyword"]

# 實測：同語言相關報導多 ≥ 0.55；跨語言（中文查英文）相關結果約 0.45–0.5（見 docs/開發筆記.md E1）
MIN_SIMILARITY = 0.45
RRF_K = 60

# 沒有導言、標題又很短（例如 Taipei Times 的 "Tech Now"）的向量幾乎不含資訊，
# 會和任何查詢都「有點像」而擠掉真正相關的結果，因此不納入語意搜尋。
INFORMATIVE = "(a.description is not null or a.ai_summary is not null or char_length(a.title) >= 25)"
# 抓不到全文（excerpt-only）且 RSS 導言不到 100 字的文章，AI 摘要只能依標題推測，
# 讀者點原文也常被媒體網站擋（403），因此不在網站與助理中顯示。
VISIBLE = ("not (coalesce(a.ai_model, '') like '%excerpt-only%'"
           " and coalesce(char_length(a.description), 0) < 100)")
CANDIDATES = 50


@dataclass
class Hit:
    id: UUID
    score: float
    similarity: float | None


def escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def rrf_merge(*ranked_lists: list[UUID], k: int = RRF_K) -> dict[UUID, float]:
    """Reciprocal Rank Fusion：各清單的名次分數 1/(k+rank) 相加。"""
    scores: dict[UUID, float] = {}
    for ranked in ranked_lists:
        for rank, item in enumerate(ranked, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return scores


def _filters(category: str | None, language: str | None, since_days: int | None,
             start: int) -> tuple[str, list]:
    clauses, params = [], []
    for value, sql in ((category, "a.category = ${}"), (language, "a.language = ${}")):
        if value:
            params.append(value)
            clauses.append(sql.format(start + len(params)))
    if since_days:
        params.append(since_days)
        clauses.append(f"a.published_at > now() - make_interval(days => ${start + len(params)})")
    return ("".join(f" and {c}" for c in clauses), params)


async def semantic_candidates(
    conn: asyncpg.Connection, vector: np.ndarray, *, limit: int = CANDIDATES,
    category: str | None = None, language: str | None = None, since_days: int | None = None,
    min_similarity: float = MIN_SIMILARITY,
) -> list[tuple[UUID, float]]:
    where, params = _filters(category, language, since_days, start=2)
    rows = await conn.fetch(
        f"""
        select a.id, 1 - (a.embedding <=> $1) as similarity
        from public.articles a
        where a.embedding is not null and {INFORMATIVE} and {VISIBLE} {where}
        order by a.embedding <=> $1
        limit $2
        """,
        vector, limit, *params,
    )
    hits = [(r["id"], r["similarity"]) for r in rows if r["similarity"] >= min_similarity]
    return sorted(hits, key=lambda h: h[1], reverse=True)  # iterative scan 的順序可能略有誤差


async def keyword_candidates(
    conn: asyncpg.Connection, query: str, *, limit: int = CANDIDATES,
    category: str | None = None, language: str | None = None, since_days: int | None = None,
) -> list[UUID]:
    """每個詞都必須出現在標題、導言或 AI 摘要中（AND）。"""
    terms = [t for t in query.split() if t][:5]
    if not terms:
        return []
    params: list = [limit]
    term_sql = []
    for t in terms:
        params.append(f"%{escape_like(t)}%")
        n = len(params)
        term_sql.append(
            f"(a.title ilike ${n} or a.description ilike ${n} or a.ai_summary ilike ${n})"
        )
    where, extra = _filters(category, language, since_days, start=len(params))
    rows = await conn.fetch(
        f"""
        select a.id from public.articles a
        where {' and '.join(term_sql)} and {VISIBLE} {where}
        order by a.published_at desc
        limit $1
        """,
        *params, *extra,
    )
    return [r["id"] for r in rows]


async def search(
    conn: asyncpg.Connection, query: str, *, mode: SearchMode = "hybrid", k: int = 20,
    category: str | None = None, language: str | None = None, since_days: int | None = None,
) -> list[Hit]:
    filters = {"category": category, "language": language, "since_days": since_days}
    semantic: list[tuple[UUID, float]] = []
    keyword: list[UUID] = []
    if mode in ("hybrid", "semantic"):
        semantic = await semantic_candidates(conn, await embed_query(query), **filters)
    if mode in ("hybrid", "keyword"):
        keyword = await keyword_candidates(conn, query, **filters)

    sims = dict(semantic)
    scores = rrf_merge([i for i, _ in semantic], keyword)
    ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)[:k]
    return [Hit(id=i, score=s, similarity=sims.get(i)) for i, s in ranked]


async def find_related(
    conn: asyncpg.Connection, article_id: UUID, *, columns: str, from_sql: str,
    k: int = 8, window_days: int = 5, min_similarity: float = 0.55, max_per_source: int = 2,
) -> list[asyncpg.Record] | None:
    """其他媒體對同一事件的報導（向量相似＋發布時間相近），每家媒體最多 max_per_source 篇。

    回傳的每筆資料包含 columns 指定的欄位與 similarity；文章不存在時回傳 None。
    """
    base = await conn.fetchrow(
        "select embedding, published_at from public.articles where id = $1", article_id
    )
    if base is None:
        return None
    if base["embedding"] is None:
        return []
    rows = await conn.fetch(
        f"""
        select {columns}, 1 - (a.embedding <=> $1) as similarity
        from {from_sql}
        where a.id <> $2 and a.embedding is not null and {INFORMATIVE} and {VISIBLE}
          and a.published_at between $3::timestamptz - make_interval(days => $4)
                                 and $3::timestamptz + make_interval(days => $4)
          and 1 - (a.embedding <=> $1) >= $5
        order by a.embedding <=> $1
        limit 60
        """,
        base["embedding"], article_id, base["published_at"], window_days, min_similarity,
    )
    per_source: dict[str, int] = {}
    items: list[asyncpg.Record] = []
    for r in sorted(rows, key=lambda r: r["similarity"], reverse=True):
        name = r["source_name"]
        if per_source.get(name, 0) >= max_per_source:
            continue
        per_source[name] = per_source.get(name, 0) + 1
        items.append(r)
        if len(items) >= k:
            break
    return items
