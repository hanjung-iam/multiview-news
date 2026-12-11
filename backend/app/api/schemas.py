"""API 回應格式。"""

import json
from datetime import datetime
from uuid import UUID

import asyncpg
from pydantic import BaseModel


class SourceOut(BaseModel):
    id: int
    name: str
    language: str
    region: str
    homepage: str | None = None


class CategoryOut(BaseModel):
    slug: str
    name_zh: str


class EntityOut(BaseModel):
    name: str
    type: str


class ArticleCard(BaseModel):
    id: UUID
    title: str
    description: str | None
    ai_summary: str | None
    url: str
    image_url: str | None
    language: str
    category: str | None
    published_at: datetime
    ai_status: str
    source: SourceOut
    similarity: float | None = None  # 搜尋／相關報導才有


class ArticleDetail(ArticleCard):
    author: str | None
    ai_key_points: list[str] | None
    ai_keywords: list[str] | None
    entities: list[EntityOut]


class ArticleList(BaseModel):
    items: list[ArticleCard]
    total: int
    offset: int
    limit: int


class SearchResult(BaseModel):
    query: str
    mode: str
    items: list[ArticleCard]


# 共用 SELECT：文章 + 來源
ARTICLE_COLUMNS = """
    a.id, a.title, a.description, a.ai_summary, a.url, a.image_url, a.language,
    a.category, a.published_at, a.ai_status::text as ai_status, a.author,
    a.ai_key_points, a.ai_keywords,
    s.id as source_id, s.name as source_name, s.language as source_language,
    s.region as source_region, s.homepage as source_homepage
"""
ARTICLE_FROM = "public.articles a join public.sources s on s.id = a.source_id"


def _source(row: asyncpg.Record) -> SourceOut:
    return SourceOut(
        id=row["source_id"], name=row["source_name"], language=row["source_language"],
        region=row["source_region"], homepage=row["source_homepage"],
    )


def to_card(row: asyncpg.Record, similarity: float | None = None) -> ArticleCard:
    desc = row["description"]
    return ArticleCard(
        id=row["id"], title=row["title"],
        description=(desc[:200] + "…") if desc and len(desc) > 200 else desc,
        ai_summary=row["ai_summary"], url=row["url"], image_url=row["image_url"],
        language=row["language"], category=row["category"], published_at=row["published_at"],
        ai_status=row["ai_status"], source=_source(row), similarity=similarity,
    )


def to_detail(row: asyncpg.Record, entities: list[asyncpg.Record]) -> ArticleDetail:
    key_points = row["ai_key_points"]
    if isinstance(key_points, str):  # jsonb 以字串回傳
        key_points = json.loads(key_points)
    card = to_card(row).model_dump()
    card["description"] = row["description"]  # 詳情頁顯示完整導言
    return ArticleDetail(
        **card, author=row["author"], ai_key_points=key_points,
        ai_keywords=row["ai_keywords"],
        entities=[EntityOut(name=e["name"], type=e["type"]) for e in entities],
    )
