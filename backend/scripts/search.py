"""語意搜尋測試。

用法（在 backend/ 目錄下）：
    python scripts/search.py "AI 晶片出口管制"
    python scripts/search.py "Taiwan politics" --k 5 --lang zh
"""

import argparse
import asyncio
import logging
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import asyncpg
from pgvector.asyncpg import register_vector

from app.config import get_settings
from app.embedding import embed_query, get_model


async def main(args: argparse.Namespace) -> None:
    get_model()  # 先載入模型，計時才只算查詢本身
    t = time.monotonic()
    vec = await embed_query(args.query)
    embed_ms = (time.monotonic() - t) * 1000

    conn = await asyncpg.connect(get_settings().database_url, statement_cache_size=0)
    await register_vector(conn)
    try:
        t = time.monotonic()
        rows = await conn.fetch(
            """
            select m.title, m.similarity, m.published_at, m.language, s.name as source
            from public.match_articles($1, $2, null, $3, null) m
            join public.sources s on s.id = m.source_id
            order by m.similarity desc
            """,
            vec, args.k, args.lang,
        )
        db_ms = (time.monotonic() - t) * 1000
    finally:
        await conn.close()

    print(f"\n查詢：{args.query}（向量 {embed_ms:.0f} ms／資料庫 {db_ms:.0f} ms）\n")
    for i, r in enumerate(rows, 1):
        print(f"{i:>2}. [{r['similarity']:.3f}] {r['source']}（{r['language']}）"
              f" {r['published_at']:%m/%d} {r['title'][:60]}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.WARNING)
    parser = argparse.ArgumentParser()
    parser.add_argument("query")
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--lang", choices=["zh", "en"], default=None)
    asyncio.run(main(parser.parse_args()))
