"""手動執行一次新聞抓取。

用法（在 backend/ 目錄下）：
    python scripts/run_ingest.py [--max-age-days 7]
"""

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import close_pool, get_pool, init_pool
from app.ingest.pipeline import run_ingest


async def main(max_age_days: int) -> None:
    await init_pool()
    try:
        stats = await run_ingest(get_pool(), trigger="manual", max_age_days=max_age_days)
        print(json.dumps(stats, ensure_ascii=False, indent=2))
    finally:
        await close_pool()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")  # logging 輸出到 stderr
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    parser = argparse.ArgumentParser()
    parser.add_argument("--max-age-days", type=int, default=7)
    asyncio.run(main(parser.parse_args().max_age_days))
