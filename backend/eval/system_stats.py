"""評估 1：系統數據（不呼叫 Claude、免費）。

- 資料規模：文章數、語言、來源、AI 摘要比例、全文取得率、資料庫用量
- 抓取管線：各次排程的抓取／新增／去重／失敗來源、執行時間
- API 回應時間：需要後端已啟動（http://localhost:8000），每個端點量 5 次取中位數

用法：python -m eval.system_stats
"""

import asyncio
import json
import statistics
import time
from datetime import datetime

import asyncpg
import httpx

from app.config import get_settings
from eval.common import md_table, pct, save_json, save_markdown

API = "http://localhost:8000"
FREE_TIER_MB = 500


async def db_stats(conn: asyncpg.Connection) -> dict:
    total = await conn.fetchval("select count(*) from public.articles")
    by_lang = dict(await conn.fetch("select language, count(*) from public.articles group by 1"))
    by_status = dict(await conn.fetch("select ai_status::text, count(*) from public.articles group by 1"))
    per_source = await conn.fetch(
        """select s.name, s.language, count(a.id) as n,
                  count(a.id) filter (where a.description is not null) as with_desc
           from public.sources s left join public.articles a on a.source_id = s.id
           where s.is_active group by s.name, s.language order by n desc"""
    )
    done = by_status.get("done", 0)
    excerpt_only = await conn.fetchval(
        "select count(*) from public.articles where ai_status = 'done' and ai_model like '%excerpt-only%'"
    )
    days = await conn.fetchrow(
        """select min(fetched_at) as first, max(fetched_at) as last,
                  count(*) filter (where fetched_at > now() - interval '24 hours') as last_24h
           from public.articles"""
    )
    db_bytes = await conn.fetchval("select pg_database_size(current_database())")
    articles_bytes = await conn.fetchval("select pg_total_relation_size('public.articles')")
    comparisons = await conn.fetchval("select count(*) from public.article_comparisons")
    return {
        "total": total, "by_language": by_lang, "by_status": by_status,
        "per_source": [dict(r) for r in per_source],
        "summarized": done, "fulltext_rate": (done - excerpt_only) / done if done else None,
        "first_fetch": days["first"], "last_fetch": days["last"], "last_24h": days["last_24h"],
        "db_mb": db_bytes / 1024 / 1024, "articles_mb": articles_bytes / 1024 / 1024,
        "bytes_per_article": articles_bytes / total if total else None,
        "comparisons": comparisons,
    }


async def ingest_stats(conn: asyncpg.Connection) -> list[dict]:
    rows = await conn.fetch(
        "select id, trigger, status, started_at, finished_at, stats from public.ingest_runs order by id"
    )
    out = []
    for r in rows:
        stats = json.loads(r["stats"]) if isinstance(r["stats"], str) else (r["stats"] or {})
        out.append({
            "id": r["id"], "trigger": r["trigger"], "status": r["status"],
            "started_at": r["started_at"],
            "seconds": (r["finished_at"] - r["started_at"]).total_seconds() if r["finished_at"] else None,
            "fetched": stats.get("fetched"), "inserted": stats.get("inserted"),
            "duplicates": stats.get("duplicates"), "too_old": stats.get("too_old"),
            "sources": stats.get("sources"), "sources_failed": stats.get("sources_failed"),
            "failed": list((stats.get("errors") or {}).keys()),
        })
    return out


async def api_latency(sample_id: str, compared_id: str | None) -> list[dict]:
    endpoints = [
        ("新聞列表", "GET", "/api/articles?limit=20"),
        ("文章詳情", "GET", f"/api/articles/{sample_id}"),
        ("相關報導", "GET", f"/api/articles/{sample_id}/related"),
        ("關鍵字搜尋", "GET", "/api/search?q=台積電&mode=keyword"),
        ("語意搜尋", "GET", "/api/search?q=台積電美國設廠&mode=semantic"),
        ("混合搜尋", "GET", "/api/search?q=台積電美國設廠&mode=hybrid"),
    ]
    if compared_id:
        endpoints.append(("多方比較（已存結果）", "GET", f"/api/articles/{compared_id}/compare"))
    results = []
    async with httpx.AsyncClient(base_url=API, timeout=120) as client:
        await client.get("/api/search?q=warmup&mode=semantic")  # 確保向量模型已載入
        for name, method, path in endpoints:
            times = []
            for _ in range(5):
                t0 = time.perf_counter()
                resp = await client.request(method, path)
                times.append(time.perf_counter() - t0)
                resp.raise_for_status()
            results.append({"name": name, "path": path, "median_s": statistics.median(times),
                            "max_s": max(times)})
    return results


def fmt_dt(dt: datetime | None) -> str:
    return dt.astimezone().strftime("%m-%d %H:%M") if dt else "-"


async def main() -> None:
    conn = await asyncpg.connect(get_settings().database_url, statement_cache_size=0)
    try:
        db = await db_stats(conn)
        runs = await ingest_stats(conn)
        sample_id = str(await conn.fetchval(
            "select id from public.articles where ai_status = 'done' order by published_at desc limit 1"))
        compared = await conn.fetchval("select article_id from public.article_comparisons limit 1")
    finally:
        await conn.close()
    try:
        latency = await api_latency(sample_id, str(compared) if compared else None)
    except httpx.HTTPError as e:
        print(f"（略過 API 回應時間：後端未啟動或錯誤 {e!r}）")
        latency = []

    save_json("system_stats.json", {"db": db, "ingest_runs": runs, "latency": latency})

    md = ["# 評估 1：系統數據", "",
          f"統計時間：{datetime.now().strftime('%Y-%m-%d %H:%M')}", "", "## 資料規模", ""]
    md.append(md_table(["項目", "數值"], [
        ["文章總數", f"{db['total']:,}"],
        ["中文／英文", f"{db['by_language'].get('zh', 0):,}／{db['by_language'].get('en', 0):,}"],
        ["最近 24 小時新增", f"{db['last_24h']:,}"],
        ["已有 AI 摘要", f"{db['summarized']:,}（{pct(db['summarized'] / db['total'])}）"],
        ["摘要時成功取得全文", pct(db["fulltext_rate"]) if db["fulltext_rate"] is not None else "-"],
        ["已存多方比較", db["comparisons"]],
        ["資料庫大小", f"{db['db_mb']:.1f} MB（免費版上限 {FREE_TIER_MB} MB 的 {pct(db['db_mb'] / FREE_TIER_MB)}）"],
        ["articles 表（含向量與索引）", f"{db['articles_mb']:.1f} MB，平均每篇 {db['bytes_per_article'] / 1024:.1f} KB"],
    ]))
    md += ["", "## 各來源文章數", ""]
    md.append(md_table(["來源", "語言", "文章數", "有導言比例"], [
        [s["name"], s["language"], s["n"], pct(s["with_desc"] / s["n"]) if s["n"] else "-"]
        for s in db["per_source"]
    ]))
    md += ["", "## 抓取管線（每次執行）", ""]
    md.append(md_table(["#", "觸發", "開始時間", "秒數", "抓到", "新增", "重複", "過舊", "失敗來源"], [
        [r["id"], r["trigger"], fmt_dt(r["started_at"]),
         f"{r['seconds']:.0f}" if r["seconds"] else "-", r["fetched"], r["inserted"],
         r["duplicates"], r["too_old"], len(r["failed"]) if r["failed"] is not None else "-"]
        for r in runs
    ]))
    failed_all = sorted({u for r in runs for u in r["failed"]})
    if failed_all:
        md += ["", "失敗過的來源：" + "、".join(failed_all)]
    if latency:
        md += ["", "## API 回應時間（本機，5 次中位數）", ""]
        md.append(md_table(["功能", "中位數（秒）", "最慢（秒）"],
                           [[x["name"], f"{x['median_s']:.2f}", f"{x['max_s']:.2f}"] for x in latency]))
    save_markdown("1_system_stats.md", "\n".join(md) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
