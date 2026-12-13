# Polyphony：個人化 AI 新聞整合平台

> 聽見不同的聲音。網站名稱取自「複音音樂」：多個獨立且平等的聲部同時進行，象徵同一事件中各家媒體的不同觀點。

結合 RSS 新聞蒐集、Claude 摘要、bge-m3 語意檢索與 AI Agent 的個人化新聞平台。

| 層 | 技術 |
|---|---|
| Frontend | Next.js 16（`frontend/`） |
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
python scripts/check_setup.py   # 檢查資料庫與 Claude API 連線
python scripts/run_ingest.py    # 抓取新聞並產生向量
python scripts/search.py "AI 晶片出口管制"   # 測試語意搜尋
python scripts/ask.py "最近有什麼科技新聞？"   # 測試 AI 新聞助理（會呼叫 Claude）
python scripts/compare.py --find               # 找出最多家媒體報導的新聞（多方比較用）
python -m eval.search_eval                     # 執行評估（結果見 docs/評估結果.md）
pytest                          # 執行測試
uvicorn app.main:app --reload   # http://localhost:8000/docs
```

PyTorch 建議先安裝 CPU 版（較小）：
`pip install torch --index-url https://download.pytorch.org/whl/cpu`

### 自動抓取（GitHub Actions）
`.github/workflows/ingest.yml` 每天台灣時間 07:00、13:00、19:00 執行抓取與向量產生。
需在 GitHub repo → **Settings → Secrets and variables → Actions → New repository secret**
新增 `DATABASE_URL`（內容同 `backend/.env`）。也可在 **Actions** 頁面手動執行。

### 3. Node.js（安裝在同一個虛擬環境中）
前端需要 Node.js。用 `nodeenv` 把 Node.js 裝進 `backend/.venv`，啟用虛擬環境後 `node`、`npm` 即可使用：
```bash
cd backend
.venv\Scripts\activate
pip install nodeenv
nodeenv -p --node=lts           # 下載 Node.js LTS 到 .venv（只需一次）
node --version
```

### 4. Frontend
先啟用 `backend/.venv`（才有 `npm`），並確認後端已啟動：
```bash
cd frontend
copy .env.example .env.local    # API_BASE_URL=http://localhost:8000
npm install
npm run dev                     # http://localhost:3000（AI 助理：/assistant）
```

## 新聞來源
見 `backend/sources.yaml`。已排除對自動化存取回 403 的網站（尊重網站設定）。
