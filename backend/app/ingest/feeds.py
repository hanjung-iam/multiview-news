"""新聞來源同步與 RSS 抓取。"""

from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from urllib.parse import urljoin

import asyncpg
import feedparser
import httpx
import yaml

from app.ingest.normalize import (
    TW_TZ, clean_text, content_hash, extract_image, normalize_url, parse_published,
)

SOURCES_FILE = Path(__file__).resolve().parents[2] / "sources.yaml"
USER_AGENT = "Mozilla/5.0 (compatible; NewsAggregatorBot/0.1)"


@dataclass
class Source:
    id: int
    name: str
    feed_url: str
    language: str
    region: str
    category_hint: str | None
    convert_s2t: bool
    homepage: str | None = None
    link_prefix: str | None = None

    def absolute_url(self, link: str) -> str:
        """部分 feed 提供相對連結，依來源設定補成完整網址。"""
        if link.startswith(("http://", "https://")):
            return link
        if self.link_prefix:
            return self.link_prefix.rstrip("/") + "/" + link.lstrip("/")
        return urljoin(self.homepage or self.feed_url, link)


@dataclass
class ParsedArticle:
    source: Source
    url: str
    guid: str | None
    title: str
    description: str
    author: str | None
    image_url: str | None
    published_at: datetime | None
    content_hash: str


@lru_cache
def _s2t():
    import opencc  # 延遲載入，只有簡體來源需要
    return opencc.OpenCC("s2twp")


async def sync_sources(conn: asyncpg.Connection) -> list[Source]:
    """把 sources.yaml 同步到資料庫；yaml 移除的來源會被停用。"""
    entries = yaml.safe_load(SOURCES_FILE.read_text(encoding="utf-8"))["sources"]
    sources: list[Source] = []
    async with conn.transaction():
        for e in entries:
            source_id = await conn.fetchval(
                """
                insert into public.sources (name, feed_url, homepage, language, region, category_hint, is_active)
                values ($1, $2, $3, $4, $5, $6, true)
                on conflict (feed_url) do update set
                  name = excluded.name, homepage = excluded.homepage, language = excluded.language,
                  region = excluded.region, category_hint = excluded.category_hint, is_active = true
                returning id
                """,
                e["name"], e["feed_url"], e.get("homepage"), e["language"], e["region"],
                e.get("category_hint"),
            )
            sources.append(Source(
                id=source_id, name=e["name"], feed_url=e["feed_url"], language=e["language"],
                region=e["region"], category_hint=e.get("category_hint"),
                convert_s2t=bool(e.get("convert_s2t")),
                homepage=e.get("homepage"), link_prefix=e.get("link_prefix"),
            ))
        await conn.execute(
            "update public.sources set is_active = false where not (feed_url = any($1::text[]))",
            [s.feed_url for s in sources],
        )
    return sources


async def fetch_feed(client: httpx.AsyncClient, source: Source) -> list[ParsedArticle]:
    resp = await client.get(source.feed_url)
    resp.raise_for_status()
    feed = feedparser.parse(resp.content)
    if not feed.entries and feed.bozo:
        raise ValueError(f"無法解析 RSS：{feed.bozo_exception}")

    default_tz = TW_TZ if source.region == "TW" else timezone.utc
    articles: list[ParsedArticle] = []
    for entry in feed.entries:
        link = (entry.get("link") or "").strip()
        title = clean_text(entry.get("title"), max_len=500)
        if not link or not title:
            continue  # 無連結或無標題的項目（例如失效的 feed）
        description = clean_text(entry.get("summary"))
        if source.convert_s2t:
            title, description = _s2t().convert(title), _s2t().convert(description)
        articles.append(ParsedArticle(
            source=source,
            url=normalize_url(source.absolute_url(link)),
            guid=entry.get("id"),
            title=title,
            description=description,
            author=clean_text(entry.get("author"), max_len=200) or None,
            image_url=extract_image(entry),
            published_at=parse_published(entry, default_tz),
            content_hash=content_hash(title, description),
        ))
    return articles
