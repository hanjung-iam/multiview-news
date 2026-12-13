"""評估 2：搜尋準確度（known-item retrieval）。

方法：
  1. 固定抽樣 40 篇文章（中文 20、英文 20；英文中「已摘要」與「未摘要」各半，用來檢驗
     「以中文摘要重新產生向量」對跨語言搜尋的幫助）
  2. 請 Claude 依每篇文章寫兩個搜尋查詢：同語言、跨語言（模擬使用者在搜尋框輸入的關鍵字）
     → 存到 eval/data/search_queries.json，之後重跑使用同一份資料（不再花錢）
  3. 每個查詢分別用 關鍵字／語意／混合 三種模式搜尋前 10 名，看原文章排第幾
  4. 指標：Recall@1、Recall@5、Recall@10、MRR@10（原文章名次倒數的平均）

限制：只把「出題的那篇」當成正確答案；其他媒體對同一事件的報導其實也相關，
所以分數是保守的下限。

用法：python -m eval.search_eval            （第一次會呼叫 Claude 出題，約 US$0.2）
     python -m eval.search_eval --regen    （重新出題）
另外：混合搜尋前 5 名沒找到目標時，請 Claude 判斷前 5 名是否有「同一事件的其他媒體報導」（事件層級指標）。
"""

import argparse
import asyncio
import json
from collections import defaultdict

from pydantic import BaseModel, Field

from app.db import close_pool, get_pool, init_pool
from app.search import search
from eval.common import COST, DATA_DIR, ask_structured, md_table, pct, save_json, save_markdown

DATASET = DATA_DIR / "search_queries.json"
JUDGMENTS = DATA_DIR / "search_event_judgments.json"  # 「是否同一事件」的判斷（存檔，重跑不再花錢）
MODES = ("keyword", "semantic", "hybrid")
K = 10
BATCH = 10


class Queries(BaseModel):
    article: int = Field(description="文章編號")
    same_language: str = Field(description="與文章同語言的搜尋關鍵字")
    cross_language: str = Field(description="另一種語言（中文文章就寫英文，英文文章就寫繁體中文）的搜尋關鍵字")


class QueryBatch(BaseModel):
    items: list[Queries]


QUERY_SYSTEM = """你在協助評估一個新聞搜尋引擎。請替每篇新聞寫出「想找這篇新聞的讀者」會在搜尋框輸入的查詢。

規則：
- 每篇寫兩個查詢：同語言一個、另一種語言一個（中文用繁體中文）。
- 查詢是 2–4 個關鍵字，以空白分隔，例如「台積電 美國 設廠」、"Nvidia China chips"。
- 關鍵字要能指向這則新聞的具體事件（人物、機構、事件），但不要整句照抄標題。
- 不要使用文章中沒有的資訊。"""


class SameEvent(BaseModel):
    query: int = Field(description="題目編號")
    same_event: list[int] = Field(description="與目標新聞報導同一事件的候選編號；都不是則為空陣列")


class SameEventBatch(BaseModel):
    items: list[SameEvent]


JUDGE_SYSTEM = """你在協助評估新聞搜尋結果。每題有一篇「目標新聞」與幾篇「候選新聞」。
請判斷哪些候選新聞與目標新聞報導的是「同一個具體事件」（同一場會議、同一項宣布、同一起事故等），
語言不同也算。只是主題相近（例如都談 AI 產業）不算。"""


async def sample_articles() -> list[dict]:
    """固定抽樣（依 id 的 md5 排序，重跑結果相同）。"""
    sql = """
        select a.id, a.title, a.description, a.ai_summary, a.language,
               (a.ai_status = 'done') as summarized
        from public.articles a
        where a.description is not null and a.embedding is not null and a.language = $1
          and ($2::boolean is null or (a.ai_status = 'done') = $2)
        order by md5(a.id::text) limit $3
    """
    async with get_pool().acquire() as conn:
        zh = await conn.fetch(sql, "zh", None, 20)
        en_done = await conn.fetch(sql, "en", True, 10)
        en_raw = await conn.fetch(sql, "en", False, 10)
    return [dict(r) for r in [*zh, *en_done, *en_raw]]


async def build_dataset() -> list[dict]:
    articles = await sample_articles()
    dataset: list[dict] = []
    for start in range(0, len(articles), BATCH):
        batch = articles[start:start + BATCH]
        prompt = "\n\n".join(
            f"【文章 {i}】（{'中文' if a['language'] == 'zh' else '英文'}）\n標題：{a['title']}\n導言：{a['description'][:300]}"
            for i, a in enumerate(batch, start=1)
        )
        result = await ask_structured(QUERY_SYSTEM, prompt, QueryBatch)
        by_n = {q.article: q for q in result.items}
        for i, a in enumerate(batch, start=1):
            q = by_n.get(i)
            if q is None:
                continue
            other = "en" if a["language"] == "zh" else "zh"
            for query, qlang in ((q.same_language, a["language"]), (q.cross_language, other)):
                dataset.append({
                    "article_id": str(a["id"]), "title": a["title"],
                    "article_lang": a["language"], "summarized": a["summarized"],
                    "query": query.strip(), "query_lang": qlang,
                })
    DATASET.write_text(json.dumps(dataset, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已產生 {len(dataset)} 個查詢 → {DATASET}（{COST}）")
    return dataset


def metrics(ranks: list[int | None]) -> dict[str, float]:
    n = len(ranks)
    return {
        "n": n,
        "R@1": sum(r is not None and r <= 1 for r in ranks) / n,
        "R@5": sum(r is not None and r <= 5 for r in ranks) / n,
        "R@10": sum(r is not None and r <= 10 for r in ranks) / n,
        "MRR": sum(1 / r for r in ranks if r is not None) / n,
    }


async def run(dataset: list[dict]) -> list[dict]:
    rows = []
    async with get_pool().acquire() as conn:
        for item in dataset:
            row = dict(item)
            for mode in MODES:
                hits = await search(conn, item["query"], mode=mode, k=K)
                ids = [str(h.id) for h in hits]
                row[mode] = ids.index(item["article_id"]) + 1 if item["article_id"] in ids else None
            rows.append(row)
    return rows


async def judge_same_event(rows: list[dict]) -> None:
    """混合搜尋沒把目標排進前 5 名時，請 Claude 判斷前 5 名中是否有同一事件的其他報導。
    結果寫入 row["hybrid_event"]：同一事件的報導出現在第幾名（目標本身在前 5 名則同 hybrid）。"""
    cache: dict[str, list[int]] = (json.loads(JUDGMENTS.read_text(encoding="utf-8"))
                                   if JUDGMENTS.exists() else {})
    todo = []
    async with get_pool().acquire() as conn:
        for r in rows:
            if r["hybrid"] is not None and r["hybrid"] <= 5:
                r["hybrid_event"] = r["hybrid"]
                continue
            hits = await search(conn, r["query"], mode="hybrid", k=5)
            cands = await conn.fetch(
                "select id, title, description from public.articles where id = any($1::uuid[])",
                [h.id for h in hits])
            by_id = {c["id"]: c for c in cands}
            r["_cands"] = [by_id[h.id] for h in hits if h.id in by_id]
            r["_target"] = await conn.fetchrow(
                "select title, description from public.articles where id = $1::uuid", r["article_id"])
            if r["query"] not in cache:
                todo.append(r)
    for start in range(0, len(todo), 5):
        batch = todo[start:start + 5]
        prompt = "\n\n".join(
            f"【題目 {i}】\n目標新聞：{r['_target']['title']}｜{(r['_target']['description'] or '')[:200]}\n"
            + "\n".join(f"  候選 {j}：{c['title']}｜{(c['description'] or '')[:150]}"
                        for j, c in enumerate(r["_cands"], start=1))
            for i, r in enumerate(batch, start=1)
        )
        result = await ask_structured(JUDGE_SYSTEM, prompt, SameEventBatch)
        by_q = {x.query: x.same_event for x in result.items}
        for i, r in enumerate(batch, start=1):
            cache[r["query"]] = by_q.get(i, [])
    JUDGMENTS.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    for r in rows:
        if "_cands" in r:
            same = [j for j in cache.get(r["query"], []) if 1 <= j <= len(r["_cands"])]
            r["hybrid_event"] = min(same) if same else None
            del r["_cands"], r["_target"]


def group_label(r: dict) -> str:
    name = {"zh": "中", "en": "英"}
    return f"{name[r['query_lang']]}文查詢 → {name[r['article_lang']]}文新聞"


async def main(regen: bool) -> None:
    await init_pool()
    try:
        dataset = (json.loads(DATASET.read_text(encoding="utf-8"))
                   if DATASET.exists() and not regen else await build_dataset())
        rows = await run(dataset)
        await judge_same_event(rows)
    finally:
        await close_pool()
    save_json("search_eval.json", rows)

    md = ["# 評估 2：搜尋準確度（known-item retrieval）", "",
          f"{len({r['article_id'] for r in rows})} 篇文章、{len(rows)} 個查詢（每篇同語言＋跨語言各一）。"
          f"指標以「出題的那篇文章」為唯一正解，為保守估計。", "", "## 整體（三種搜尋模式）", ""]
    md.append(md_table(["模式", "Recall@1", "Recall@5", "Recall@10", "MRR@10"], [
        [mode, *(pct(m[k]) if k != "MRR" else f"{m[k]:.3f}"
                 for m in [metrics([r[mode] for r in rows])] for k in ("R@1", "R@5", "R@10", "MRR"))]
        for mode in MODES
    ]))

    strict, event = metrics([r["hybrid"] for r in rows]), metrics([r["hybrid_event"] for r in rows])
    md += ["", "## 事件層級（混合搜尋）", "",
           "同一事件常有多家媒體報導；若前 5 名中出現「同一事件的其他媒體報導」也算找到（由 Claude 判斷是否同一事件）。", ""]
    md.append(md_table(["計算方式", "Recall@5"], [
        ["嚴格：只算出題的那篇", pct(strict["R@5"])],
        ["事件層級：同一事件的任一報導", pct(event["R@5"])],
    ]))

    md += ["", "## 依查詢語言（Recall@5）", ""]
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[group_label(r)].append(r)
    md.append(md_table(["情境", "查詢數", *MODES, "hybrid（事件層級）"], [
        [g, len(rs), *(pct(metrics([r[m] for r in rs])["R@5"]) for m in MODES),
         pct(metrics([r["hybrid_event"] for r in rs])["R@5"])]
        for g, rs in sorted(groups.items())
    ]))

    md += ["", "## 英文新聞：有無中文 AI 摘要的影響（混合搜尋 Recall@5）", ""]
    en_rows = [r for r in rows if r["article_lang"] == "en"]
    table = []
    for summarized in (True, False):
        for qlang in ("zh", "en"):
            rs = [r for r in en_rows if r["summarized"] == summarized and r["query_lang"] == qlang]
            if rs:
                table.append(["已摘要" if summarized else "未摘要",
                              "中文查詢（跨語言）" if qlang == "zh" else "英文查詢（同語言）",
                              len(rs), pct(metrics([r["hybrid"] for r in rs])["R@5"]),
                              f"{metrics([r['hybrid'] for r in rs])['MRR']:.3f}",
                              pct(metrics([r["hybrid_event"] for r in rs])["R@5"])])
    md.append(md_table(["英文新聞", "查詢", "查詢數", "Recall@5（嚴格）", "MRR@10", "Recall@5（事件層級）"], table))

    misses = [r for r in rows if r["hybrid"] is None or r["hybrid"] > 5]
    if misses:
        md += ["", f"## 混合搜尋前 5 名沒有目標新聞的查詢（{len(misses)} 個）", ""]
        md.append(md_table(["查詢", "目標新聞", "目標名次", "同一事件報導名次"], [
            [r["query"], r["title"][:45], r["hybrid"] or "10 名外", r["hybrid_event"] or "-"]
            for r in misses]))
    if COST.input:
        md += ["", f"本次執行的 Claude 費用（出題／判斷同一事件；已存檔的部分不重複計費）：{COST}"]
    save_markdown("2_search_eval.md", "\n".join(md) + "\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--regen", action="store_true")
    asyncio.run(main(p.parse_args().regen))
