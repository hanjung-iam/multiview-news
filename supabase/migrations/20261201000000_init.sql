-- =====================================================================
-- 個人化 AI 新聞整合平台：初始 schema
-- 使用方式：Supabase Dashboard → SQL Editor → 貼上整份執行
--          （或使用 Supabase CLI：supabase db push）
-- 設計原則：
--   * 類 Feedly：只保存標題、RSS 導言、連結、metadata 與 AI 產出，不長期保存全文
--   * 一篇文章一個向量（bge-m3, 1024 維），RAG 以 標題+導言+AI 摘要 作為檢索單位
--   * 公開資料（新聞、事件）所有人可讀；寫入只由後端（service_role）進行
--   * 使用者資料（收藏、紀錄、簡報、對話）以 RLS 限定本人
-- =====================================================================

create extension if not exists vector;
create extension if not exists pg_trgm;

-- ---------------------------------------------------------------------
-- 分類
-- ---------------------------------------------------------------------
create table public.categories (
  slug        text primary key,
  name_zh     text not null,
  sort_order  smallint not null default 0
);

insert into public.categories (slug, name_zh, sort_order) values
  ('politics',      '政治', 1),
  ('international', '國際', 2),
  ('business',      '財經', 3),
  ('technology',    '科技', 4),
  ('society',       '社會', 5),
  ('health',        '健康', 6),
  ('science',       '科學', 7),
  ('entertainment', '娛樂', 8),
  ('sports',        '體育', 9),
  ('lifestyle',     '生活', 10);

-- ---------------------------------------------------------------------
-- 新聞來源（RSS feed）
-- ---------------------------------------------------------------------
create table public.sources (
  id               smallserial primary key,
  name             text not null,                 -- 顯示名稱，例：中央社
  feed_url         text not null unique,
  homepage         text,
  language         text not null check (language in ('zh', 'en')),
  region           text not null check (region in ('TW', 'INTL')),
  category_hint    text references public.categories(slug),  -- feed 本身的分類（若有）
  is_active        boolean not null default true,
  last_fetched_at  timestamptz,
  last_error       text,
  created_at       timestamptz not null default now()
);

-- ---------------------------------------------------------------------
-- 事件（同一議題的多家報導聚類）
-- ---------------------------------------------------------------------
create table public.events (
  id                       uuid primary key default gen_random_uuid(),
  title                    text not null,
  summary                  text,
  centroid                 vector(1024),
  article_count            integer not null default 0,
  source_count             integer not null default 0,
  first_seen_at            timestamptz not null default now(),
  last_seen_at             timestamptz not null default now(),
  -- 多方比較結果（使用者點開時才由 LLM 生成並快取）
  -- 結構：{common_facts:[], differences:[], single_source_claims:[], contradictions:[]}
  comparison               jsonb,
  comparison_generated_at  timestamptz,
  created_at               timestamptz not null default now()
);

create index events_last_seen_idx on public.events (last_seen_at desc);

-- ---------------------------------------------------------------------
-- 新聞文章
-- ---------------------------------------------------------------------
create type public.ai_status as enum ('pending', 'processing', 'done', 'failed', 'skipped');

create table public.articles (
  id               uuid primary key default gen_random_uuid(),
  source_id        smallint not null references public.sources(id) on delete cascade,
  url              text not null unique,           -- 正規化後的網址（去除 utm 等追蹤參數）
  guid             text,
  title            text not null,
  description      text,                           -- RSS 導言（非全文）
  author           text,
  image_url        text,
  language         text not null check (language in ('zh', 'en')),
  published_at     timestamptz not null,
  fetched_at       timestamptz not null default now(),
  content_hash     text not null,                  -- 標題+導言 hash，用於去除重複

  -- AI 處理結果
  category         text references public.categories(slug),
  ai_status        public.ai_status not null default 'pending',
  ai_summary       text,                           -- 繁體中文摘要
  ai_key_points    jsonb,                          -- ["重點1", "重點2", ...]
  ai_keywords      text[],
  ai_model         text,
  ai_processed_at  timestamptz,
  ai_error         text,

  -- 向量與事件
  embedding        vector(1024),
  event_id         uuid references public.events(id) on delete set null,

  created_at       timestamptz not null default now()
);

create index articles_published_idx  on public.articles (published_at desc);
create index articles_category_idx   on public.articles (category, published_at desc);
create index articles_source_idx     on public.articles (source_id, published_at desc);
create index articles_event_idx      on public.articles (event_id);
create index articles_ai_status_idx  on public.articles (ai_status) where ai_status <> 'done';
create index articles_hash_idx       on public.articles (content_hash);
create index articles_embedding_idx  on public.articles using hnsw (embedding vector_cosine_ops);
-- 關鍵字搜尋（中文無法用 PostgreSQL 內建斷詞，改用 trigram + ILIKE）
create index articles_title_trgm_idx on public.articles using gin (title gin_trgm_ops);

-- ---------------------------------------------------------------------
-- 文章實體（人物 / 組織 / 地點 / 事件）
-- ---------------------------------------------------------------------
create table public.article_entities (
  id          bigserial primary key,
  article_id  uuid not null references public.articles(id) on delete cascade,
  name        text not null,
  type        text not null check (type in ('person', 'organization', 'location', 'event', 'other')),
  unique (article_id, name, type)
);

create index article_entities_name_idx on public.article_entities (name);

-- ---------------------------------------------------------------------
-- 使用者資料（含偏好設定）
-- ---------------------------------------------------------------------
create table public.profiles (
  id                    uuid primary key references auth.users(id) on delete cascade,
  display_name          text,
  onboarded             boolean not null default false,   -- 是否已完成興趣設定
  preferred_categories  text[] not null default '{}',
  followed_keywords     text[] not null default '{}',
  preferred_languages   text[] not null default '{zh,en}',
  interest_embedding    vector(1024),                     -- 由閱讀/收藏紀錄計算的興趣向量
  interest_updated_at   timestamptz,
  created_at            timestamptz not null default now(),
  updated_at            timestamptz not null default now()
);

-- 新使用者註冊時自動建立 profile
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer set search_path = ''
as $$
begin
  insert into public.profiles (id, display_name)
  values (new.id, coalesce(new.raw_user_meta_data ->> 'display_name', split_part(new.email, '@', 1)));
  return new;
end;
$$;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

-- ---------------------------------------------------------------------
-- 收藏、閱讀紀錄
-- ---------------------------------------------------------------------
create table public.bookmarks (
  user_id     uuid not null references public.profiles(id) on delete cascade,
  article_id  uuid not null references public.articles(id) on delete cascade,
  created_at  timestamptz not null default now(),
  primary key (user_id, article_id)
);

create table public.reading_history (
  id          bigserial primary key,
  user_id     uuid not null references public.profiles(id) on delete cascade,
  article_id  uuid not null references public.articles(id) on delete cascade,
  read_at     timestamptz not null default now()
);

create index reading_history_user_idx on public.reading_history (user_id, read_at desc);

-- ---------------------------------------------------------------------
-- 每日簡報
-- ---------------------------------------------------------------------
create table public.daily_briefs (
  id           uuid primary key default gen_random_uuid(),
  user_id      uuid not null references public.profiles(id) on delete cascade,
  brief_date   date not null,
  -- 結構：{headline, sections:[{title, summary, article_ids:[]}]}
  content      jsonb not null,
  article_ids  uuid[] not null default '{}',
  model        text,
  created_at   timestamptz not null default now(),
  unique (user_id, brief_date)
);

-- ---------------------------------------------------------------------
-- AI 助理對話
-- ---------------------------------------------------------------------
create table public.chat_sessions (
  id          uuid primary key default gen_random_uuid(),
  user_id     uuid not null references public.profiles(id) on delete cascade,
  title       text,
  created_at  timestamptz not null default now(),
  updated_at  timestamptz not null default now()
);

create index chat_sessions_user_idx on public.chat_sessions (user_id, updated_at desc);

create table public.chat_messages (
  id          bigserial primary key,
  session_id  uuid not null references public.chat_sessions(id) on delete cascade,
  role        text not null check (role in ('user', 'assistant')),
  content     text not null,
  sources     jsonb,                 -- 引用的新聞：[{article_id, title, url, source}]
  created_at  timestamptz not null default now()
);

create index chat_messages_session_idx on public.chat_messages (session_id, id);

-- ---------------------------------------------------------------------
-- 抓取紀錄（排程 / 登入觸發的執行日誌，也用來判斷是否需要補抓）
-- ---------------------------------------------------------------------
create table public.ingest_runs (
  id           bigserial primary key,
  trigger      text not null check (trigger in ('cron', 'login', 'manual')),
  status       text not null default 'running' check (status in ('running', 'success', 'failed')),
  started_at   timestamptz not null default now(),
  finished_at  timestamptz,
  stats        jsonb,                -- {fetched, inserted, duplicates, embedded, ai_processed, errors}
  error        text
);

-- ---------------------------------------------------------------------
-- 語意搜尋函式（後端與 RAG 使用）
-- ---------------------------------------------------------------------
create or replace function public.match_articles(
  query_embedding  vector(1024),
  match_count      int default 10,
  filter_category  text default null,
  filter_language  text default null,
  since            timestamptz default null
)
returns table (
  id            uuid,
  title         text,
  description   text,
  ai_summary    text,
  url           text,
  source_id     smallint,
  category      text,
  language      text,
  published_at  timestamptz,
  event_id      uuid,
  similarity    float
)
language sql stable
as $$
  select a.id, a.title, a.description, a.ai_summary, a.url, a.source_id,
         a.category, a.language, a.published_at, a.event_id,
         1 - (a.embedding <=> query_embedding) as similarity
  from public.articles a
  where a.embedding is not null
    and (filter_category is null or a.category = filter_category)
    and (filter_language is null or a.language = filter_language)
    and (since is null or a.published_at >= since)
  order by a.embedding <=> query_embedding
  limit match_count;
$$;

-- =====================================================================
-- Row Level Security
-- 後端使用 service_role key / 直連資料庫，不受 RLS 限制
-- =====================================================================
alter table public.categories        enable row level security;
alter table public.sources           enable row level security;
alter table public.events            enable row level security;
alter table public.articles          enable row level security;
alter table public.article_entities  enable row level security;
alter table public.profiles          enable row level security;
alter table public.bookmarks         enable row level security;
alter table public.reading_history   enable row level security;
alter table public.daily_briefs      enable row level security;
alter table public.chat_sessions     enable row level security;
alter table public.chat_messages     enable row level security;
alter table public.ingest_runs       enable row level security;  -- 無 policy = 僅後端可存取

-- 公開資料：任何人可讀
create policy "public read" on public.categories       for select using (true);
create policy "public read" on public.sources          for select using (true);
create policy "public read" on public.events           for select using (true);
create policy "public read" on public.articles         for select using (true);
create policy "public read" on public.article_entities for select using (true);

-- profiles：本人可讀、可更新
create policy "own profile read"   on public.profiles for select to authenticated
  using ((select auth.uid()) = id);
create policy "own profile update" on public.profiles for update to authenticated
  using ((select auth.uid()) = id) with check ((select auth.uid()) = id);

-- bookmarks：本人可讀、新增、刪除
create policy "own bookmarks read"   on public.bookmarks for select to authenticated
  using ((select auth.uid()) = user_id);
create policy "own bookmarks insert" on public.bookmarks for insert to authenticated
  with check ((select auth.uid()) = user_id);
create policy "own bookmarks delete" on public.bookmarks for delete to authenticated
  using ((select auth.uid()) = user_id);

-- reading_history：本人可讀、新增
create policy "own history read"   on public.reading_history for select to authenticated
  using ((select auth.uid()) = user_id);
create policy "own history insert" on public.reading_history for insert to authenticated
  with check ((select auth.uid()) = user_id);

-- daily_briefs：本人可讀（由後端生成）
create policy "own briefs read" on public.daily_briefs for select to authenticated
  using ((select auth.uid()) = user_id);

-- 對話：本人可讀、可刪除對話（訊息由後端寫入）
create policy "own sessions read"   on public.chat_sessions for select to authenticated
  using ((select auth.uid()) = user_id);
create policy "own sessions delete" on public.chat_sessions for delete to authenticated
  using ((select auth.uid()) = user_id);
create policy "own messages read"   on public.chat_messages for select to authenticated
  using (exists (
    select 1 from public.chat_sessions s
    where s.id = session_id and s.user_id = (select auth.uid())
  ));
