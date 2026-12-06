from datetime import datetime, timedelta, timezone

from app.ingest.normalize import (
    TW_TZ, clean_text, content_hash, normalize_url, parse_published,
)


def test_normalize_url_strips_tracking_params():
    assert normalize_url(
        "https://www.bbc.com/zhongwen/articles/abc/trad?at_medium=RSS&at_campaign=rss"
    ) == "https://www.bbc.com/zhongwen/articles/abc/trad"
    assert normalize_url("https://x.com/a?id=5&utm_source=fb#top") == "https://x.com/a?id=5"
    assert normalize_url("HTTPS://WWW.Example.com/Path") == "https://www.example.com/Path"


def test_clean_text_removes_html():
    assert clean_text("<p>Hello&nbsp;<b>world</b><br /></p>") == "Hello world"
    assert clean_text("&amp;lt;tag&amp;gt;") == ""  # 雙重轉義的標籤也會被清除
    assert clean_text(None) == ""
    assert len(clean_text("字" * 2000)) == 1000


def test_parse_published_formats():
    # ETtoday：逗號後無空白、多個空白
    dt = parse_published({"published": "Sun,06 Dec 2026 10:07:00  +0800"}, TW_TZ)
    assert dt == datetime(2026, 12, 6, 2, 7, tzinfo=timezone.utc)
    # iThome：無時區 → 視為台灣時間
    dt = parse_published({"published": "2026-12-05  11:12:01"}, TW_TZ)
    assert dt == datetime(2026, 12, 5, 3, 12, 1, tzinfo=timezone.utc)
    # ISO 8601 含 Z
    dt = parse_published({"published": "2026-12-05T15:26:00Z"}, TW_TZ)
    assert dt == datetime(2026, 12, 5, 15, 26, tzinfo=timezone.utc)


def test_parse_published_rejects_bad_dates():
    assert parse_published({"published": "Thu, 01 Jan 1970 08:00:00 +0800"}, TW_TZ) is None
    assert parse_published({}, TW_TZ) is None
    future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    assert parse_published({"published": future}, TW_TZ) <= datetime.now(timezone.utc)


def test_content_hash_ignores_case_and_spacing():
    assert content_hash("Hello  World", "desc") == content_hash("hello world", "DESC")
    assert content_hash("a", "b") != content_hash("a", "c")
