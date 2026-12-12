-- 多方比較結果快取：同一篇文章比較過就直接顯示，不必每次重新呼叫 Claude。
-- compared_ids 記錄當時比較了哪些文章（之後有新報導時可「重新比較」）。
create table if not exists public.article_comparisons (
  article_id    uuid primary key references public.articles(id) on delete cascade,
  compared_ids  uuid[] not null,
  result        jsonb not null,
  model         text not null,
  input_tokens  integer,
  output_tokens integer,
  created_at    timestamptz not null default now()
);

alter table public.article_comparisons enable row level security;

drop policy if exists "public read" on public.article_comparisons;
create policy "public read"
  on public.article_comparisons for select using (true);
