"""在終端機測試多方比較。

用法：
  python scripts/compare.py --find            # 列出最多家媒體報導的新聞（不花錢）
  python scripts/compare.py --id <文章ID>      # 比較這篇（呼叫 Claude）
  python scripts/compare.py --id <文章ID> --refresh
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

from app.ai.compare import compare_coverage, get_cached  # noqa: E402
from app.api.schemas import ARTICLE_COLUMNS, ARTICLE_FROM  # noqa: E402
from app.db import close_pool, get_pool, init_pool  # noqa: E402
from app.search import find_related  # noqa: E402


async def find_candidates(days: int = 3, top: int = 10) -> None:
    async with get_pool().acquire() as conn:
        ids = await conn.fetch(
            "select id, title from public.articles where published_at > now() - make_interval(days => $1) "
            "and ai_status = 'done' order by published_at desc limit 200", days,
        )
        scored = []
        for r in ids:
            related = await find_related(conn, r["id"], columns=ARTICLE_COLUMNS,
                                         from_sql=ARTICLE_FROM, k=12) or []
            sources = {x["source_name"] for x in related}
            scored.append((len(sources), r["id"], r["title"], sorted(sources)))
    for n, aid, title, sources in sorted(scored, reverse=True)[:top]:
        print(f"{n} 家  {aid}  {title[:40]}\n      {'、'.join(sources)}")


async def main(args) -> None:
    await init_pool()
    try:
        if args.find:
            await find_candidates()
            return
        aid = UUID(args.id)
        data = None if args.refresh else await get_cached(aid)
        if data is None:
            print("呼叫 Claude 比較中（約 20–60 秒）…")
            data = await compare_coverage(aid)
        print(json.dumps(data, ensure_ascii=False, indent=2))
    finally:
        await close_pool()


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--find", action="store_true")
    p.add_argument("--id")
    p.add_argument("--refresh", action="store_true")
    a = p.parse_args()
    if not a.find and not a.id:
        p.error("請指定 --find 或 --id")
    asyncio.run(main(a))
