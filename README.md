# 個人化 AI 新聞整合平台

結合 RSS 新聞蒐集、Claude 摘要、bge-m3 語意檢索與 AI Agent 的個人化新聞平台。

| 層 | 技術 |
|---|---|
| Frontend | Next.js（`frontend/`，D7 建立） |
| Backend | FastAPI（`backend/`） |
| Database | Supabase PostgreSQL + pgvector（`supabase/migrations/`） |
| LLM | Claude（Anthropic Python SDK） |
| Embedding | BAAI/bge-m3（1024 維，中英跨語言） |
| 排程 | GitHub Actions cron + 登入時補抓 |

## 本機開發設定

### 1. Supabase
1. 到 <https://supabase.com> 建立專案（Region 建議選 Tokyo / Singapore）。
2. Dashboard → **SQL Editor** → 貼上 `supabase/migrations/20261201000000_init.sql` 全部內容並執行。
3. 專案頁面上方的 **Connect** 按鈕 → Connection String → Method 選 **Session pooler**，複製連線字串，
   把 `[YOUR-PASSWORD]` 換成建立專案時設定的資料庫密碼 → 填入 `backend/.env` 的 `DATABASE_URL`。
   （忘記密碼可在 Database → Settings 重設）
4. Project URL（`https://xxxx.supabase.co`）→ 填入 `SUPABASE_URL`。
5. API Keys：後端**不需要**任何 key（直接連資料庫）；前端（D7）只會用 **publishable key**。
   **secret key 不要放進前端或提交到 git。**

### 2. Backend
```bash
cd backend
python -m venv .venv
.venv\Scripts\activate          # Windows
pip install -r requirements.txt
copy .env.example .env          # 填入 Supabase 與 Anthropic 金鑰
python scripts/check_feeds.py   # 檢查 RSS 來源
uvicorn app.main:app --reload   # http://localhost:8000/docs
```

### 3. Frontend
需要 Node.js 22 LTS 以上（D7 建立）。

## 新聞來源
見 `backend/sources.yaml`。已排除對自動化存取回 403 的網站（尊重網站設定）。
