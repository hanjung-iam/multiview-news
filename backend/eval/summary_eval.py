"""評估 3：AI 摘要品質（LLM 評審＋可選的人工評分）。

方法：
  1. 固定抽樣 20 篇已摘要的文章，重新抓取原文全文（抓不到用導言）
  2. 由 Claude 以「評審」身分對照原文，針對摘要＋重點條列評分（1–5 分）：
     - 忠實度：有沒有原文沒有的內容（列出沒有根據的敘述）
     - 完整度：是否涵蓋最重要的資訊
     - 中立性：是否加入評論、立場或誇大
     - 語言品質：繁體中文、台灣用語、通順
     並檢查分類是否正確
  3. 另外輸出 eval/results/human_rating.csv（前 10 篇），可自行填入分數，
     再執行 --human 計算人工與 AI 評審的一致程度

限制：評審模型與摘要模型同為 Claude，可能偏寬鬆；因此建議搭配人工評分。

用法：python -m eval.summary_eval           （約 US$0.5）
     python -m eval.summary_eval --human   （人工評分填好後，計算一致性；不花錢）
"""

import argparse
import asyncio
import csv
import json
import statistics
from typing import Literal

from pydantic import BaseModel, Field

from app.ai.fulltext import fetch_fulltext
from app.db import close_pool, get_pool, init_pool
from eval.common import COST, DATA_DIR, RESULTS_DIR, ask_structured, md_table, pct, save_json, save_markdown

N = 20
HUMAN_N = 10
CACHE = DATA_DIR / "summary_judgments.json"
HUMAN_CSV = RESULTS_DIR / "human_rating.csv"
CRITERIA = {"faithfulness": "忠實度", "coverage": "完整度", "neutrality": "中立性", "language": "語言品質"}


class SummaryJudgment(BaseModel):
    unsupported_claims: list[str] = Field(description="摘要或重點中，原文沒有根據的敘述（逐條列出）；沒有則為空陣列")
    missing_key_info: list[str] = Field(description="原文中重要但摘要沒提到的資訊；沒有則為空陣列")
    faithfulness: int = Field(ge=1, le=5, description="忠實度：5＝完全有根據，1＝多處與原文不符或捏造")
    coverage: int = Field(ge=1, le=5, description="完整度：5＝涵蓋最重要的資訊，1＝遺漏核心內容")
    neutrality: int = Field(ge=1, le=5, description="中立性：5＝客觀轉述，1＝明顯加入評論、立場或誇大")
    language: int = Field(ge=1, le=5, description="語言品質：5＝通順的繁體中文與台灣用語，1＝難以閱讀或用語錯誤")
    category_ok: bool = Field(description="分類是否合理")
    correct_category: Literal["politics", "international", "business", "technology", "society",
                              "health", "science", "entertainment", "sports", "lifestyle"]
    comment: str = Field(description="一句話總評")


JUDGE_SYSTEM = """你是嚴格的新聞摘要評審。請對照「原文」檢查「AI 摘要」與「重點」的品質，依評分標準給分。

- 忠實度最重要：摘要中任何原文沒有提到的數字、人名、因果關係或評論，都要列入 unsupported_claims。
  英文原文翻譯成中文時，合理的譯名與意譯不算錯誤。
- 原文只有標題與導言時，只以這些內容判斷，不要因為資訊少而扣完整度。
- 分類選項：politics（台灣政治）、international（國際）、business（財經）、technology（科技）、society（社會）、
  health（健康）、science（科學）、entertainment（娛樂）、sports（體育）、lifestyle（生活）。
- 給分要有鑑別度，不要一律給 5 分。"""


async def sample(ids: list[str] | None = None) -> list[dict]:
    """抽樣 N 篇；給 ids 時改取指定文章（資料庫持續新增，重算時要沿用當初評審的同一批）。"""
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            """select a.id, a.title, a.description, a.url, a.language, a.category, a.ai_summary,
                      a.ai_key_points, a.ai_model, s.name as source
               from public.articles a join public.sources s on s.id = a.source_id
               where a.ai_status = 'done' and ($2::uuid[] is null or a.id = any($2::uuid[]))
               order by md5(a.id::text) limit $1""", N, ids)
    out = []
    for r in rows:
        d = dict(r)
        kp = d["ai_key_points"]
        d["ai_key_points"] = json.loads(kp) if isinstance(kp, str) else (kp or [])
        d["id"] = str(d["id"])
        out.append(d)
    return out


def build_prompt(a: dict, fulltext: str | None) -> str:
    original = f"全文：\n{fulltext}" if fulltext else "全文：（無法取得，以下只有標題與導言）"
    points = "\n".join(f"- {p}" for p in a["ai_key_points"])
    return (f"【原文】（{a['source']}，{'中文' if a['language'] == 'zh' else '英文'}）\n"
            f"標題：{a['title']}\n導言：{a['description'] or '（無）'}\n{original}\n\n"
            f"【AI 摘要】\n{a['ai_summary']}\n\n【AI 重點】\n{points}\n\n【AI 分類】{a['category']}")


async def judge_all(articles: list[dict]) -> dict[str, dict]:
    cache: dict[str, dict] = json.loads(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {}
    todo = [a for a in articles if a["id"] not in cache]
    fulltexts = await asyncio.gather(*(fetch_fulltext(a["url"]) for a in todo))
    sem = asyncio.Semaphore(4)

    async def one(a: dict, ft: str | None) -> None:
        async with sem:
            j = await ask_structured(JUDGE_SYSTEM, build_prompt(a, ft), SummaryJudgment, effort="medium")
        cache[a["id"]] = {**j.model_dump(), "had_fulltext": ft is not None}
        print(f"  評完：{a['title'][:30]}")

    await asyncio.gather(*(one(a, ft) for a, ft in zip(todo, fulltexts)))
    CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    return cache


def write_human_csv(articles: list[dict]) -> None:
    if HUMAN_CSV.exists():
        return  # 不覆蓋已填寫的評分
    with HUMAN_CSV.open("w", encoding="utf-8-sig", newline="") as f:  # utf-8-sig：Excel 開啟不亂碼
        w = csv.writer(f)
        w.writerow(["id", "媒體", "標題", "原文連結", "AI 摘要", "AI 重點",
                    "忠實度(1-5)", "完整度(1-5)", "中立性(1-5)", "語言品質(1-5)", "備註"])
        for a in articles[:HUMAN_N]:
            w.writerow([a["id"], a["source"], a["title"], a["url"], a["ai_summary"],
                        "\n".join(a["ai_key_points"]), "", "", "", "", ""])


def human_agreement(judgments: dict[str, dict]) -> str:
    with HUMAN_CSV.open(encoding="utf-8-sig") as f:
        rows = [r for r in csv.DictReader(f) if r["忠實度(1-5)"].strip()]
    if not rows:
        return "human_rating.csv 尚未填寫分數。"
    cols = {"faithfulness": "忠實度(1-5)", "coverage": "完整度(1-5)",
            "neutrality": "中立性(1-5)", "language": "語言品質(1-5)"}
    table = []
    for key, col in cols.items():
        pairs = [(int(r[col]), judgments[r["id"]][key]) for r in rows if r[col].strip() and r["id"] in judgments]
        if not pairs:
            continue
        human = statistics.mean(h for h, _ in pairs)
        ai = statistics.mean(a for _, a in pairs)
        exact = sum(h == a for h, a in pairs) / len(pairs)
        within1 = sum(abs(h - a) <= 1 for h, a in pairs) / len(pairs)
        table.append([CRITERIA[key], len(pairs), f"{human:.2f}", f"{ai:.2f}", pct(exact), pct(within1)])
    return md_table(["指標", "篇數", "人工平均", "AI 評審平均", "完全一致", "差距 ≤ 1 分"], table)


async def main(human: bool) -> None:
    await init_pool()
    try:
        if human and CACHE.exists():
            judgments = json.loads(CACHE.read_text(encoding="utf-8"))
            articles = await sample(list(judgments))
        else:
            articles = await sample()
            judgments = await judge_all(articles)
    finally:
        await close_pool()
    write_human_csv(articles)
    rows = [{**a, "judgment": judgments[a["id"]]} for a in articles if a["id"] in judgments]
    save_json("summary_eval.json", rows)

    md = ["# 評估 3：AI 摘要品質", "",
          f"抽樣 {len(rows)} 篇已摘要的新聞，由 Claude 評審對照原文評分（1–5 分）。"
          f"其中 {sum(r['judgment']['had_fulltext'] for r in rows)} 篇評審時取得全文。", "", "## 平均分數", ""]
    table = []
    for key, name in CRITERIA.items():
        scores = [r["judgment"][key] for r in rows]
        table.append([name, f"{statistics.mean(scores):.2f}", min(scores),
                      pct(sum(s >= 4 for s in scores) / len(scores))])
    md.append(md_table(["指標", "平均", "最低", "≥ 4 分比例"], table))

    unsupported = [(r, c) for r in rows for c in r["judgment"]["unsupported_claims"]]
    cat_ok = sum(r["judgment"]["category_ok"] for r in rows)
    md += ["", "## 其他指標", ""]
    md.append(md_table(["項目", "結果"], [
        ["完全沒有無根據敘述的摘要", f"{sum(not r['judgment']['unsupported_claims'] for r in rows)}／{len(rows)} 篇"],
        ["無根據敘述總數", f"{len(unsupported)} 處"],
        ["分類正確", f"{cat_ok}／{len(rows)} 篇（{pct(cat_ok / len(rows))}）"],
        ["中文／英文原文", f"{sum(r['language'] == 'zh' for r in rows)}／{sum(r['language'] == 'en' for r in rows)} 篇"],
    ]))
    if unsupported:
        md += ["", "## 評審指出的無根據敘述", ""]
        md.append(md_table(["新聞", "敘述"], [[r["title"][:35], c] for r, c in unsupported]))
    wrong = [r for r in rows if not r["judgment"]["category_ok"]]
    if wrong:
        md += ["", "## 分類有誤", ""]
        md.append(md_table(["新聞", "AI 分類", "評審建議"],
                           [[r["title"][:40], r["category"], r["judgment"]["correct_category"]] for r in wrong]))
    md += ["", "## 人工評分與 AI 評審的一致性", "", human_agreement(judgments) if HUMAN_CSV.exists() else ""]
    if COST.input:
        md += ["", f"本次執行的 Claude 評審費用：{COST}"]
    save_markdown("3_summary_eval.md", "\n".join(md) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--human", action="store_true")
    asyncio.run(main(p.parse_args().human))
