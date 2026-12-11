"""RSS 資料清理：網址正規化、去 HTML、日期解析、內容 hash。"""

import hashlib
import html
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TW_TZ = timezone(timedelta(hours=8))

# 追蹤用參數：同一篇文章不同參數會被視為不同網址，入庫前移除
_TRACKING_PARAMS = {
    "at_medium", "at_campaign", "maca", "traffic_source", "fbclid", "gclid",
    "ocid", "cmpid", "from", "ref", "ref_src", "ns_mchannel", "ns_source",
}

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_IMG_RE = re.compile(r"""<img[^>]+src=["'](https?://[^"']+)["']""", re.IGNORECASE)


def normalize_url(url: str) -> str:
    parts = urlsplit(url.strip())
    query = [
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if k.lower() not in _TRACKING_PARAMS and not k.lower().startswith("utm_")
    ]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path, urlencode(query), ""))


def clean_text(raw: str | None, max_len: int = 1000) -> str:
    if not raw:
        return ""
    text = html.unescape(html.unescape(raw))  # 有些 feed 會雙重轉義
    text = _WS_RE.sub(" ", _TAG_RE.sub(" ", text)).strip()
    return text[:max_len]


def parse_published(entry: dict, default_tz: timezone) -> datetime | None:
    """解析發布時間。無時區的字串視為來源所在地時間；不合理的日期回傳 None。"""
    raw = (entry.get("published") or entry.get("updated") or "").strip()
    dt: datetime | None = None
    if raw:
        fixed = _WS_RE.sub(" ", re.sub(r",(?=\S)", ", ", raw))  # "Sun,06 Dec" → "Sun, 06 Dec"
        try:
            dt = parsedate_to_datetime(fixed)  # RFC 822
        except (TypeError, ValueError):
            try:
                dt = datetime.fromisoformat(fixed.replace("Z", "+00:00"))  # ISO 8601
            except ValueError:
                dt = None
        if dt is not None and dt.tzinfo is None:
            dt = dt.replace(tzinfo=default_tz)
    if dt is None:
        parsed = entry.get("published_parsed") or entry.get("updated_parsed")
        if parsed:
            dt = datetime(*parsed[:6], tzinfo=timezone.utc)
    if dt is None or dt.year < 2000:
        return None
    now = datetime.now(timezone.utc)
    return min(dt, now)  # 未來時間一律視為現在


def extract_image(entry: dict) -> str | None:
    for key in ("media_content", "media_thumbnail"):
        for media in entry.get(key) or []:
            if media.get("url"):
                return media["url"]
    for link in entry.get("links") or []:
        if link.get("rel") == "enclosure" and str(link.get("type", "")).startswith("image/"):
            return link.get("href")
    match = _IMG_RE.search(entry.get("summary") or "")  # 部分 feed 把圖片放在導言 HTML 裡
    return html.unescape(match.group(1)) if match else None


def content_hash(title: str, description: str) -> str:
    basis = f"{_WS_RE.sub(' ', title).strip().lower()}\n{description[:300].lower()}"
    return hashlib.sha256(basis.encode("utf-8")).hexdigest()
