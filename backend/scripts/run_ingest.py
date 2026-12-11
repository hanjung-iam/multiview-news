"""執行一次新聞抓取，並為新文章產生向量。

用法（在 backend/ 目錄下）：
    python scripts/run_ingest.py                 # 抓取 + 產生向量
    python scripts/run_ingest.py --skip-embed    # 只抓取
    python scripts/run_ingest.py --embed-only    # 只補產生向量
    python scripts/run_ingest.py --trigger cron  # GitHub Actions 使用
"""

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import close_pool, get_pool, init_pool
from app.ingest.embed import embed_pending
from app.ingest.pipeline import run_ingest


async def main(args: argparse.Namespace) -> None:
    await init_pool()
    try:
        result: dict = {}
        if not args.embed_only:
            result = await run_ingest(get_pool(), trigger=args.trigger, max_age_days=args.max_age_days)
        if not args.skip_embed:
            result["embedded"] = await embed_pending(get_pool())
        print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        await close_pool()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")  # logging 輸出到 stderr
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-age-days", type=int, default=7)
    parser.add_argument("--trigger", choices=["manual", "cron", "login"], default="manual")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--skip-embed", action="store_true")
    group.add_argument("--embed-only", action="store_true")
    asyncio.run(main(parser.parse_args()))
