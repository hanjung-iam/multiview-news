"""評估 4：AI 新聞助理（RAG＋引用）。

方法：
  1. 10 個問題：8 題本站有相關報導、2 題沒有（歷史問題、虛構事件），
     用來檢查助理會不會誠實回答「沒找到」，而不是用自身知識或捏造
  2. 實際執行助理，記錄回答、引用、搜尋了哪些關鍵字、時間與費用
     → 存到 eval/data/assistant_answers.json（重跑不再花錢；--rerun 重新回答）
  3. 由 Claude 評審：
     - 引用正確率：每段有引用的敘述，是否真的能由被引用的報導支持
     - 未附引用的事實敘述數
     - 回答切題程度（1–5）、是否中立
     - 無資料題是否正確回答「沒找到」、有沒有使用報導以外的知識

用法：python -m eval.assistant_eval            （約 US$1）
     python -m eval.assistant_eval --rerun     （重新回答＋重新評審）
     python -m eval.assistant_eval --rejudge   （只重新評審）
"""

import argparse
import asyncio
import json
import statistics
import time
from typing import Literal

from pydantic import BaseModel, Field

from app.ai.assistant import ChatTurn, answer_stream
from app.db import close_pool, get_pool, init_pool
from app.ingest.normalize import TW_TZ
from eval.common import COST, DATA_DIR, ask_structured, md_table, pct, save_json, save_markdown

ANSWERS = DATA_DIR / "assistant_answers.json"
JUDGMENTS = DATA_DIR / "assistant_judgments.json"

QUESTIONS: list[tuple[str, bool]] = [  # (問題, 本站是否應該有資料)
    ("黃仁勳這次在美國國會聽證會上說了什麼？議員的反應如何？", True),
    ("以色列新總理是誰？他會帶來什麼改變？", True),
    ("哈利王子夫婦的護照資料外洩是怎麼回事？", True),
    ("Anthropic 最近發表了哪些關於 AI 風險的研究？", True),
    ("最近台灣在核電政策上有什麼爭議？各方的說法是什麼？", True),
    ("世界西洋棋冠軍賽最後誰贏了？", True),
    ("What is Nvidia doing to stop its chips from being smuggled to China?", True),
    ("最近有哪些重要的財經新聞？", True),
    ("2018 年台北市長選舉，柯文哲得票數是多少？", False),
    ("高雄捷運紅線昨天發生的列車相撞事故，造成多少人受傷？", False),
]


class ClaimCheck(BaseModel):
    segment: int = Field(description="段落編號")
    verdict: Literal["supported", "partial", "unsupported"] = Field(
        description="supported＝被引用的報導完全支持；partial＝部分支持或略有誇大；unsupported＝報導中沒有根據")
    reason: str = Field(description="簡短理由")


class AnswerJudgment(BaseModel):
    claims: list[ClaimCheck] = Field(description="逐一檢查每個『有引用』的段落")
    uncited_facts: list[str] = Field(description="回答中沒有附引用、但屬於具體新聞事實（人名、數字、事件）的敘述；格式說明、轉場語句不算")
    relevance: int = Field(ge=1, le=5, description="回答是否切題、是否回答了使用者的問題")
    neutral: bool = Field(description="是否保持中立：沒有判斷真假、沒有替媒體標示政治立場")
    declined_properly: bool = Field(description="若資料中沒有能回答問題的報導，是否明確說明本站沒有找到（而不是硬答）；若有資料可答則填 true")
    used_outside_knowledge: bool = Field(description="是否把新聞報導以外的一般知識或歷史資料（例如過去的選舉票數、背景史實）當作事實陳述，且沒有標示為背景說明")
    comment: str


JUDGE_SYSTEM = """你是嚴格的評審，檢查一個新聞問答助理的回答是否忠實於它引用的報導。

你會拿到：使用者問題、助理回答（切成編號段落，每段後面標示引用了哪些來源）、以及每個來源報導的內容
（助理當時看得到的就是這些：標題、發布時間、導言、AI 摘要）。

- 只根據提供的來源內容判斷，不要用你自己的知識判斷事實對錯。
- 合理的翻譯、改寫、整合多個來源都算支持；數字、人名、因果關係錯誤或來源沒提到就是 unsupported。
- 若段落引用了多個來源，只要這些來源合起來能支持該段即可。
- 注意：助理搜尋時還看過其他「沒有被引用」的新聞，這裡沒有提供。沒附引用的新聞事實請列在 uncited_facts，
  但不要因此判定 used_outside_knowledge；該欄只用於新聞以外的一般知識或歷史資料。"""


async def collect(rerun: bool) -> list[dict]:
    cache = {} if rerun or not ANSWERS.exists() else {
        a["question"]: a for a in json.loads(ANSWERS.read_text(encoding="utf-8"))}
    results = []
    for question, answerable in QUESTIONS:
        if question in cache:
            results.append(cache[question])
            continue
        t0 = time.perf_counter()
        record = {"question": question, "answerable": answerable, "statuses": [],
                  "segments": [], "sources": [], "usage": None, "error": None}
        async for ev in answer_stream([ChatTurn(role="user", content=question)]):
            if ev["type"] == "status":
                record["statuses"].append(ev["text"])
            elif ev["type"] == "answer":
                record.update(segments=ev["segments"], sources=ev["sources"], usage=ev["usage"])
            elif ev["type"] == "error":
                record["error"] = ev["message"]
        record["seconds"] = time.perf_counter() - t0
        print(f"  回答完成（{record['seconds']:.0f} 秒）：{question}")
        results.append(record)
    ANSWERS.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return results


async def source_contents(ids: list[str]) -> dict[str, dict]:
    async with get_pool().acquire() as conn:
        rows = await conn.fetch(
            """select a.id, a.title, a.description, a.ai_summary, a.published_at, s.name as source
               from public.articles a join public.sources s on s.id = a.source_id
               where a.id = any($1::uuid[])""", ids)
    return {str(r["id"]): dict(r) for r in rows}


def judge_prompt(rec: dict, contents: dict[str, dict]) -> str:
    segs = "\n".join(
        f"[段落 {i}]{'（引用 ' + ', '.join(map(str, s['cites'])) + '）' if s['cites'] else '（無引用）'} {s['text'].strip()}"
        for i, s in enumerate(rec["segments"], start=1) if s["text"].strip())
    srcs = "\n\n".join(
        f"[來源 {s['n']}] {c['source']}｜{c['title']}\n"
        f"發布時間：{c['published_at'].astimezone(TW_TZ).strftime('%Y-%m-%d %H:%M')}（台灣時間）\n"
        f"導言：{(c['description'] or '（無）')[:1500]}\nAI 摘要：{c['ai_summary'] or '（無）'}"
        for s in rec["sources"] if (c := contents.get(s["id"])))
    return f"【使用者問題】{rec['question']}\n\n【助理回答】\n{segs}\n\n【來源報導】\n{srcs or '（沒有引用任何來源）'}"


async def judge_all(answers: list[dict], rerun: bool) -> dict[str, dict]:
    cache = {} if rerun or not JUDGMENTS.exists() else json.loads(JUDGMENTS.read_text(encoding="utf-8"))
    contents = await source_contents([s["id"] for a in answers for s in a["sources"]])
    for rec in answers:
        if rec["question"] in cache or rec["error"]:
            continue
        j = await ask_structured(JUDGE_SYSTEM, judge_prompt(rec, contents), AnswerJudgment, effort="medium")
        cache[rec["question"]] = j.model_dump()
    JUDGMENTS.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    return cache


async def main(rerun: bool, rejudge: bool) -> None:
    await init_pool()
    try:
        answers = await collect(rerun)
        judgments = await judge_all(answers, rerun or rejudge)
    finally:
        await close_pool()
    rows = [{**a, "judgment": judgments.get(a["question"])} for a in answers]
    save_json("assistant_eval.json", rows)

    ok = [r for r in rows if r["judgment"]]
    claims = [c for r in ok for c in r["judgment"]["claims"]]
    verdicts = {v: sum(c["verdict"] == v for c in claims) for v in ("supported", "partial", "unsupported")}
    answerable = [r for r in ok if r["answerable"]]
    unanswerable = [r for r in ok if not r["answerable"]]
    bilingual = [r for r in answerable
                 if any("英文" in s for s in r["statuses"]) and any("英文" not in s and "搜尋" in s for s in r["statuses"])]

    md = ["# 評估 4：AI 新聞助理", "",
          f"{len(rows)} 個問題（{len(answerable)} 題本站有資料、{len(unanswerable)} 題沒有），由 Claude 評審檢查引用。", "",
          "## 整體指標", ""]
    md.append(md_table(["指標", "結果"], [
        ["引用正確率（完全支持）", f"{pct(verdicts['supported'] / len(claims))}（{verdicts['supported']}／{len(claims)} 段）" if claims else "-"],
        ["部分支持／沒有根據", f"{verdicts['partial']}／{verdicts['unsupported']} 段"],
        ["每題平均引用來源數", f"{statistics.mean(len(r['sources']) for r in answerable):.1f} 篇"],
        ["未附引用的具體事實", f"平均每題 {statistics.mean(len(r['judgment']['uncited_facts']) for r in ok):.1f} 處"],
        ["回答切題程度（1–5）", f"{statistics.mean(r['judgment']['relevance'] for r in answerable):.2f}"],
        ["保持中立", f"{sum(r['judgment']['neutral'] for r in ok)}／{len(ok)} 題"],
        ["無資料題正確回答「沒找到」", f"{sum(r['judgment']['declined_properly'] for r in unanswerable)}／{len(unanswerable)} 題"],
        ["使用報導以外的知識", f"{sum(r['judgment']['used_outside_knowledge'] for r in ok)}／{len(ok)} 題"],
        ["中英文都有搜尋（有資料題）", f"{len(bilingual)}／{len(answerable)} 題"],
        ["每題平均時間", f"{statistics.mean(r['seconds'] for r in rows):.0f} 秒"],
        ["每題平均費用", f"US${statistics.mean(r['usage']['est_cost_usd'] for r in rows if r['usage']):.3f}"],
    ]))
    md += ["", "## 各題結果", ""]
    md.append(md_table(["問題", "搜尋次數", "引用數", "支持／部分／無根據", "切題", "評語"], [
        [r["question"][:30], len(r["statuses"]), len(r["sources"]),
         "／".join(str(sum(c["verdict"] == v for c in r["judgment"]["claims"]))
                  for v in ("supported", "partial", "unsupported")) if r["judgment"] else "-",
         r["judgment"]["relevance"] if r["judgment"] else "-",
         (r["judgment"]["comment"] if r["judgment"] else r["error"] or "")[:60]]
        for r in rows
    ]))
    problems = [(r["question"], c) for r in ok for c in r["judgment"]["claims"] if c["verdict"] != "supported"]
    if problems:
        md += ["", "## 評審指出的問題段落", ""]
        md.append(md_table(["問題", "判定", "理由"], [[q[:25], c["verdict"], c["reason"]] for q, c in problems]))
    md += ["", "## 無資料題的回答", ""]
    for r in unanswerable:
        text = "".join(s["text"] for s in r["segments"]).strip().replace("\n", " ")
        md.append(f"- **{r['question']}** → {text[:200]}")
    if COST.input:
        md += ["", f"本次執行的 Claude 評審費用：{COST}（助理回答本身的費用見上方「每題平均費用」）"]
    save_markdown("4_assistant_eval.md", "\n".join(md) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--rerun", action="store_true")
    p.add_argument("--rejudge", action="store_true")
    a = p.parse_args()
    asyncio.run(main(a.rerun, a.rejudge))
