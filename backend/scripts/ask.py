"""在終端機測試 AI 新聞助理。

用法：python scripts/ask.py "最近台積電有什麼新聞？"
"""

import argparse
import asyncio
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

from app.ai.assistant import ChatTurn, answer_stream  # noqa: E402
from app.db import close_pool, init_pool  # noqa: E402


async def main(question: str) -> None:
    await init_pool()
    try:
        async for ev in answer_stream([ChatTurn(role="user", content=question)]):
            if ev["type"] == "status":
                print(f"\n[{ev['text']}]", flush=True)
            elif ev["type"] == "delta":
                print(ev["text"], end="", flush=True)
            elif ev["type"] == "error":
                print(f"\n錯誤：{ev['message']}")
            elif ev["type"] == "answer":
                print("\n\n===== 最終回答（含引用）=====")
                print("".join(s["text"] + "".join(f"[{n}]" for n in s["cites"])
                              for s in ev["segments"]))
                print("\n來源：")
                for s in ev["sources"]:
                    print(f"  [{s['n']}] {s['source']}｜{s['title']}  ({s['published_at'][:10]})")
                print(f"\n用量：{ev['usage']}")
    finally:
        await close_pool()


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING)
    p = argparse.ArgumentParser()
    p.add_argument("question")
    asyncio.run(main(p.parse_args().question))
