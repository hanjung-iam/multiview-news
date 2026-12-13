"""評估 5：多方比較。

方法：
  1. 選 6 則多家媒體報導的新聞（政治、國際、科技、財經、社會），執行多方比較
     （已比較過的直接讀取資料庫中的結果）
  2. 由 Claude 評審以「同樣的報導內容」逐項檢查：
     - 共同事實：是否真的有兩家以上「不同媒體」的報導支持
     - 單一媒體提到：內容是否正確、是否真的只有那家提到
     - 報導角度差異／說法不一致：各家說法的歸屬是否正確
     - 中立性：有沒有判斷真假、替媒體貼政治標籤
     - 事件歸類：納入比較的文章是否真的是同一事件
  評審結果存到 eval/data/compare_judgments.json（重跑不再花錢；--rejudge 重新評審）

用法：python -m eval.compare_eval     （新比較每則約 US$0.1，評審每則約 US$0.1）
"""

import argparse
import asyncio
import json
import statistics
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.ai.compare import _article_block, compare_coverage, get_cached
from app.ai.fulltext import fetch_fulltext
from app.api.schemas import ARTICLE_COLUMNS, ARTICLE_FROM
from app.db import close_pool, get_pool, init_pool
from eval.common import COST, DATA_DIR, ask_structured, md_table, pct, save_json, save_markdown

ARTICLES = [  # 由 scripts/compare.py --find 挑選，涵蓋不同類型的新聞
    "c6ef3496-ebca-4f6c-8eaf-d53bc565abf2",  # 黃仁勳赴國會聽證（科技／國際）
    "c79ad93a-b24c-4135-8ff5-8da06cda30c8",  # 以色列新總理（國際政治）
    "6e8f5482-b5c1-4e02-b2bd-1029f7bcbd2b",  # 名人護照資料外洩（資安）
    "b813f16a-b60d-4140-8535-167917070b38",  # Anthropic AI 風險研究（科技）
    "5279e56d-e753-4cce-a54b-2f52597e2fcd",  # 馬斯克示警 AI 債務（財經）
    "b0764dad-aea1-46ae-93d7-ad2db69e3cba",  # 核電修法爭議（台灣政治）
]
JUDGMENTS = DATA_DIR / "compare_judgments.json"

Verdict = Literal["correct", "partial", "wrong"]


class ItemCheck(BaseModel):
    item: str = Field(description="項目代號，例如 C1、U2、D1、X1")
    verdict: Verdict = Field(description="correct＝完全正確；partial＝大致正確但有小瑕疵；wrong＝錯誤")
    reason: str


class CompareJudgment(BaseModel):
    items: list[ItemCheck] = Field(description="逐一檢查每個項目")
    off_topic_included: list[int] = Field(description="納入比較、但其實不是同一事件的文章編號；沒有則為空陣列")
    neutral: bool = Field(description="是否完全沒有判斷真假、沒有替媒體標示政治立場或傾向")
    neutrality_issues: list[str] = Field(description="違反中立的句子；沒有則為空陣列")
    usefulness: int = Field(ge=1, le=5, description="這份比較能否幫助讀者快速了解各家報導的異同")
    comment: str


JUDGE_SYSTEM = """你是嚴格的評審，檢查一份「多家媒體報導比較」是否忠實於原始報導。

你會拿到：編號的原始報導，以及比較結果的各個項目：
- C＝共同事實：必須有至少兩家「不同媒體」的報導支持，且標示的來源正確；只有一家支持或來源標錯就是 wrong
- U＝只有單一媒體提到：內容必須由該報導支持；若其實很多家都有提到，判 partial
- D＝報導角度差異、X＝說法不一致：每家的說法必須符合該篇報導；歸屬錯誤就是 wrong；
  X 若其實不是矛盾（只是詳略不同），判 partial

只根據提供的報導內容判斷，不要用你自己的知識。英文翻譯成中文的合理譯名與意譯不算錯。"""


def items_text(result: dict) -> tuple[str, dict[str, str]]:
    """把比較結果展開成帶代號的項目，回傳 (文字, 代號→類別)。"""
    lines, kinds = [], {}
    for prefix, key, kind in (("C", "common_facts", "共同事實"), ("U", "unique_points", "單一媒體")):
        for i, s in enumerate(result[key], start=1):
            code = f"{prefix}{i}"
            kinds[code] = kind
            lines.append(f"{code}（{kind}，來源 {s['sources']}）：{s['text']}")
    for prefix, key, kind in (("D", "differences", "角度差異"), ("X", "conflicts", "說法不一致")):
        for i, d in enumerate(result[key], start=1):
            code = f"{prefix}{i}"
            kinds[code] = kind
            pos = "；".join(f"來源 {p['source']}：{p['text']}" for p in d["positions"])
            lines.append(f"{code}（{kind}：{d['aspect']}）{pos}")
    return "\n".join(lines), kinds


async def article_texts(ids: list[str]) -> str:
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            f"select {ARTICLE_COLUMNS} from {ARTICLE_FROM} where a.id = any($1::uuid[])", ids)
    by_id = {str(r["id"]): r for r in rows}
    ordered = [by_id[i] for i in ids if i in by_id]
    async def fetch_retry(url: str) -> str | None:
        # 全文抓取偶爾暫時失敗；評審若少了全文，會把正確的內容誤判為「沒有根據」
        return await fetch_fulltext(url) or await fetch_fulltext(url)

    fulltexts = await asyncio.gather(*(fetch_retry(r["url"]) for r in ordered))
    missing = [r["source_name"] for r, t in zip(ordered, fulltexts) if t is None]
    if missing:
        print(f"    （評審時無法取得全文：{'、'.join(missing)}）")
    return "\n\n".join(_article_block(n, r, t) for n, (r, t) in enumerate(zip(ordered, fulltexts), start=1))


async def main(rejudge: bool) -> None:
    await init_pool()
    judgments = {} if rejudge or not JUDGMENTS.exists() else json.loads(JUDGMENTS.read_text(encoding="utf-8"))
    rows = []
    try:
        for aid in ARTICLES:
            data = await get_cached(UUID(aid))
            if data is None:
                print(f"  比較中：{aid}")
                data = await compare_coverage(UUID(aid))
            text, kinds = items_text(data["result"])
            if aid not in judgments:
                sources = await article_texts([a["id"] for a in data["articles"]])
                excluded = data["result"]["excluded"]
                prompt = (f"【原始報導】\n{sources}\n\n【比較結果】\n事件：{data['result']['event']}\n"
                          f"被排除的文章：{excluded or '無'}\n{text}\n提醒：{data['result']['note'] or '（無）'}")
                j = await ask_structured(JUDGE_SYSTEM, prompt, CompareJudgment, effort="medium",
                                         max_tokens=16000)
                judgments[aid] = j.model_dump()
                JUDGMENTS.write_text(json.dumps(judgments, ensure_ascii=False, indent=2), encoding="utf-8")
                print(f"  評審完成：{data['result']['event'][:30]}")
            rows.append({"article_id": aid, "comparison": data, "kinds": kinds, "judgment": judgments[aid]})
    finally:
        await close_pool()
    save_json("compare_eval.json", rows)

    def tally(kind: str | None) -> tuple[int, int, int]:
        v = [c["verdict"] for r in rows for c in r["judgment"]["items"]
             if kind is None or r["kinds"].get(c["item"]) == kind]
        return v.count("correct"), v.count("partial"), v.count("wrong")

    md = ["# 評估 5：多方比較", "",
          f"{len(rows)} 則多家媒體報導的新聞，由 Claude 評審對照原始報導逐項檢查。", "", "## 各類項目正確率", ""]
    table = []
    for kind in ("共同事實", "角度差異", "說法不一致", "單一媒體", None):
        c, p, w = tally(kind)
        n = c + p + w
        if n:
            table.append([kind or "**全部**", n, pct(c / n), p, w])
    md.append(md_table(["項目類型", "項目數", "完全正確", "大致正確", "錯誤"], table))

    md += ["", "## 其他指標", ""]
    md.append(md_table(["指標", "結果"], [
        ["保持中立", f"{sum(r['judgment']['neutral'] for r in rows)}／{len(rows)} 則"],
        ["實用性（1–5）", f"{statistics.mean(r['judgment']['usefulness'] for r in rows):.2f}"],
        ["每則比較的媒體數", f"平均 {statistics.mean(len({a['source'] for a in r['comparison']['articles']}) for r in rows):.1f} 家"],
        ["誤納入不同事件的文章", f"{sum(len(r['judgment']['off_topic_included']) for r in rows)} 篇"],
        ["Claude 主動排除的不同事件文章", f"{sum(len(r['comparison']['result']['excluded']) for r in rows)} 篇"],
    ]))
    md += ["", "## 各則結果", ""]
    md.append(md_table(["事件", "媒體", "共同／差異／不一致／單一", "正確／大致／錯誤", "實用性", "評語"], [
        [r["comparison"]["result"]["event"][:28],
         "、".join(dict.fromkeys(a["source"] for a in r["comparison"]["articles"])),
         "／".join(str(len(r["comparison"]["result"][k]))
                  for k in ("common_facts", "differences", "conflicts", "unique_points")),
         "／".join(str(sum(c["verdict"] == v for c in r["judgment"]["items"]))
                  for v in ("correct", "partial", "wrong")),
         r["judgment"]["usefulness"], r["judgment"]["comment"][:60]]
        for r in rows
    ]))
    wrong = [(r, c) for r in rows for c in r["judgment"]["items"] if c["verdict"] == "wrong"]
    if wrong:
        md += ["", "## 評審判定錯誤的項目", ""]
        md.append(md_table(["事件", "項目", "理由"],
                           [[r["comparison"]["result"]["event"][:20], c["item"], c["reason"]] for r, c in wrong]))
    issues = [(r, i) for r in rows for i in r["judgment"]["neutrality_issues"]]
    if issues:
        md += ["", "## 中立性問題", ""]
        md.append(md_table(["事件", "句子"], [[r["comparison"]["result"]["event"][:20], i] for r, i in issues]))
    if COST.input:
        md += ["", f"本次執行的 Claude 評審費用：{COST}（不含產生比較本身的費用）"]
    save_markdown("5_compare_eval.md", "\n".join(md) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--rejudge", action="store_true")
    asyncio.run(main(p.parse_args().rejudge))
