"""評估腳本共用工具：路徑、Claude 評審呼叫、費用統計、Markdown 表格。

執行方式（在 backend/ 目錄）：python -m eval.<腳本名稱>
- eval/data/     評估資料集（第一次產生後存檔，之後重跑使用同一份，結果可重現）
- eval/results/  評估結果（JSON 明細＋Markdown 摘要，可直接貼進報告）
"""

import json
import sys
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel

from app.ai.client import FALLBACK_BETA, get_client
from app.config import get_settings

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

EVAL_DIR = Path(__file__).resolve().parent
DATA_DIR = EVAL_DIR / "data"
RESULTS_DIR = EVAL_DIR / "results"
DATA_DIR.mkdir(exist_ok=True)
RESULTS_DIR.mkdir(exist_ok=True)

PRICE_IN, PRICE_OUT = 4.0, 20.0  # Claude Opus 5.5，USD / 百萬 tokens

T = TypeVar("T", bound=BaseModel)


class Cost:
    """累計本次評估呼叫 Claude 的 token 與費用。"""

    def __init__(self) -> None:
        self.input = self.output = 0

    def add(self, usage: Any) -> None:
        self.input += usage.input_tokens
        self.output += usage.output_tokens

    @property
    def usd(self) -> float:
        return (self.input * PRICE_IN + self.output * PRICE_OUT) / 1_000_000

    def __str__(self) -> str:
        return f"tokens in={self.input:,} out={self.output:,}，約 US${self.usd:.2f}"


COST = Cost()


async def ask_structured(system: str, prompt: str, schema: type[T], *,
                         effort: str = "low", max_tokens: int = 8000) -> T:
    """以結構化輸出呼叫 Claude（出題、評審共用）。"""
    response = await get_client().beta.messages.parse(
        model=get_settings().claude_model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": prompt}],
        output_format=schema,
        output_config={"effort": effort},
        betas=[FALLBACK_BETA],
        fallbacks="default",
    )
    COST.add(response.usage)
    if response.stop_reason == "refusal":
        raise RuntimeError(f"Claude 拒絕處理：{response.stop_details}")
    if response.parsed_output is None:
        raise RuntimeError(f"輸出不完整（stop_reason={response.stop_reason}）")
    return response.parsed_output


def save_json(name: str, data: Any) -> Path:
    path = RESULTS_DIR / name
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    return path


def save_markdown(name: str, text: str) -> Path:
    path = RESULTS_DIR / name
    path.write_text(text, encoding="utf-8")
    print(text)
    print(f"\n已寫入 {path}")
    return path


def md_table(headers: list[str], rows: list[list[Any]]) -> str:
    lines = ["| " + " | ".join(headers) + " |", "|" + "---|" * len(headers)]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


def pct(x: float) -> str:
    return f"{x * 100:.1f}%"
