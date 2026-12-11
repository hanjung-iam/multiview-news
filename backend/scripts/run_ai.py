"""用 Claude 分析文章（分類、摘要、重點、實體）。

用法（在 backend/ 目錄下）：
    python scripts/run_ai.py --limit 20       # 近 3 天未處理的文章，各來源輪流挑
    python scripts/run_ai.py --id <uuid> ...  # 指定文章
"""

import argparse
import asyncio
import json
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.ai.analyze import process_articles, process_pending
from app.config import get_settings
from app.db import close_pool, get_pool, init_pool


async def main(args: argparse.Namespace) -> None:
    if not args.id and args.limit <= 0:
        print("AI 摘要已停用（limit = 0），略過")
        return
    if not get_settings().anthropic_api_key:
        print("未設定 ANTHROPIC_API_KEY，略過 AI 摘要")
        return
    await init_pool()
    try:
        t = time.monotonic()
        if args.id:
            stats = await process_articles(get_pool(), args.id)
        else:
            stats = await process_pending(get_pool(), limit=args.limit, since_days=args.since_days)
        stats["seconds"] = round(time.monotonic() - t, 1)
        print(json.dumps(stats, ensure_ascii=False, indent=2))
    finally:
        await close_pool()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    for noisy in ("httpx", "trafilatura", "anthropic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--since-days", type=int, default=3)
    parser.add_argument("--id", nargs="*", help="指定文章 id")
    asyncio.run(main(parser.parse_args()))
