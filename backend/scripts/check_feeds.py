"""檢查 sources.yaml 中每個 RSS feed 是否可用。

用法（在 backend/ 目錄下）：
    python scripts/check_feeds.py
"""

import asyncio
import sys
from pathlib import Path

import feedparser
import httpx
import yaml

SOURCES_FILE = Path(__file__).resolve().parent.parent / "sources.yaml"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; NewsAggregatorBot/0.1)"}


async def check(client: httpx.AsyncClient, src: dict) -> tuple[dict, str, int, str]:
    try:
        resp = await client.get(src["feed_url"])
        resp.raise_for_status()
    except Exception as exc:  # noqa: BLE001 - 回報任何錯誤
        return src, "FAIL", 0, f"{type(exc).__name__}: {exc}"[:80]
    feed = feedparser.parse(resp.content)
    n = len(feed.entries)
    if n == 0:
        return src, "EMPTY", 0, "沒有任何文章（可能不是 RSS 或已停用）"
    first = feed.entries[0]
    has_desc = bool(first.get("summary"))
    has_date = bool(first.get("published_parsed") or first.get("updated_parsed"))
    note = f"首篇：{first.get('title', '')[:30]}"
    if not has_date:
        note += "（無發布時間）"
    if not has_desc:
        note += "（無導言）"
    return src, "OK", n, note


async def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")  # Windows 主控台預設 cp950
    sources = yaml.safe_load(SOURCES_FILE.read_text(encoding="utf-8"))["sources"]
    async with httpx.AsyncClient(headers=HEADERS, timeout=20, follow_redirects=True) as client:
        results = await asyncio.gather(*(check(client, s) for s in sources))
    failed = 0
    for src, status, n, note in results:
        if status != "OK":
            failed += 1
        print(f"[{status:5}] {src['name']:<14} {n:>3} 篇  {src['feed_url']}\n         {note}")
    print(f"\n可用 {len(results) - failed} / {len(results)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
