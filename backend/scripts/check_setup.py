"""檢查 .env 設定：Supabase 資料庫 schema 與 Claude API 是否可用。

用法（在 backend/ 目錄下）：
    python scripts/check_setup.py
不會印出任何金鑰或密碼。
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import anthropic
import asyncpg

from app.config import get_settings

EXPECTED_TABLES = {
    "categories", "sources", "events", "articles", "article_entities", "profiles",
    "bookmarks", "reading_history", "daily_briefs", "chat_sessions", "chat_messages",
    "ingest_runs",
}

ok = True


def report(passed: bool, label: str, detail: str = "") -> None:
    global ok
    ok &= passed
    print(f"[{'OK' if passed else 'FAIL':4}] {label}" + (f" — {detail}" if detail else ""))


async def check_database(dsn: str) -> None:
    try:
        conn = await asyncpg.connect(dsn, statement_cache_size=0, timeout=15)
    except Exception as exc:  # noqa: BLE001
        report(False, "資料庫連線", f"{type(exc).__name__}: {exc}")
        return
    report(True, "資料庫連線")
    try:
        exts = {r["extname"] for r in await conn.fetch("select extname from pg_extension")}
        for ext in ("vector", "pg_trgm"):
            report(ext in exts, f"擴充功能 {ext}")

        tables = {
            r["tablename"]
            for r in await conn.fetch("select tablename from pg_tables where schemaname = 'public'")
        }
        missing = EXPECTED_TABLES - tables
        report(not missing, f"資料表（{len(EXPECTED_TABLES & tables)}/{len(EXPECTED_TABLES)}）",
               f"缺少：{', '.join(sorted(missing))}" if missing else "")

        no_rls = await conn.fetch(
            "select relname from pg_class c join pg_namespace n on n.oid = c.relnamespace "
            "where n.nspname = 'public' and c.relkind = 'r' and not c.relrowsecurity"
        )
        report(not no_rls, "所有資料表已啟用 RLS",
               ", ".join(r["relname"] for r in no_rls) if no_rls else "")

        cats = await conn.fetchval("select count(*) from public.categories")
        report(cats == 10, "分類資料", f"{cats} 筆")

        fn = await conn.fetchval("select count(*) from pg_proc where proname = 'match_articles'")
        report(fn == 1, "語意搜尋函式 match_articles")

        trg = await conn.fetchval(
            "select count(*) from pg_trigger where tgname = 'on_auth_user_created'"
        )
        report(trg == 1, "新使用者自動建立 profile 的 trigger")

        # 實際測試 1024 維向量運算
        sim = await conn.fetchval(
            "select 1 - ((array_fill(1, array[1024])::vector) <=> (array_fill(1, array[1024])::vector))"
        )
        report(abs(sim - 1) < 1e-6, "pgvector 1024 維運算", f"相似度 {sim:.3f}")
    finally:
        await conn.close()


def check_claude(api_key: str, model: str) -> None:
    client = anthropic.Anthropic(api_key=api_key)
    try:
        resp = client.messages.create(
            model=model,
            max_tokens=256,
            output_config={"effort": "low"},
            messages=[{"role": "user", "content": "用繁體中文回覆「連線成功」四個字，不要其他內容。"}],
        )
    except anthropic.AuthenticationError:
        report(False, "Claude API", "API key 無效（401），請確認 .env 的 ANTHROPIC_API_KEY")
        return
    except anthropic.PermissionDeniedError as exc:
        report(False, "Claude API", f"權限不足（403）：{exc.message}")
        return
    except anthropic.NotFoundError:
        report(False, "Claude API", f"找不到模型 {model}（404）")
        return
    except anthropic.APIStatusError as exc:
        report(False, "Claude API", f"HTTP {exc.status_code}：{exc.message}")
        return
    except anthropic.APIConnectionError as exc:
        report(False, "Claude API", f"網路連線失敗：{exc}")
        return
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    report(resp.stop_reason == "end_turn", f"Claude API（{model}）",
           f"回覆：{text}｜tokens in/out {resp.usage.input_tokens}/{resp.usage.output_tokens}")


async def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    try:
        settings = get_settings()
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] 讀取 .env：{exc}")
        return 1
    report(True, "讀取 .env")
    await check_database(settings.database_url)
    check_claude(settings.anthropic_api_key, settings.claude_model)
    print("\n全部通過 ✅" if ok else "\n有項目未通過 ❌")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
