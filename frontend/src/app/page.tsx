import Link from "next/link";
import { Suspense } from "react";

import { ArticleCard, ArticleListSkeleton } from "@/components/ArticleCard";
import { apiGet } from "@/lib/api";
import { CATEGORIES } from "@/lib/format";
import type { ArticleList } from "@/lib/types";

const PAGE_SIZE = 20;

type Filters = { category?: string; lang?: string; ai?: string; page?: string };

function pick(value: string | string[] | undefined): string | undefined {
  return Array.isArray(value) ? value[0] : value;
}

function hrefWith(filters: Filters, change: Partial<Filters>): string {
  const merged: Filters = { ...filters, page: undefined, ...change };
  const qs = new URLSearchParams(
    Object.entries(merged).filter((e): e is [string, string] => Boolean(e[1])),
  ).toString();
  return qs ? `/?${qs}` : "/";
}

function Chip({ href, active, children }: { href: string; active: boolean; children: React.ReactNode }) {
  return (
    <Link
      href={href}
      className={`whitespace-nowrap rounded-full border px-3 py-1 text-sm ${
        active
          ? "border-accent bg-accent text-surface"
          : "border-border bg-surface text-foreground hover:border-accent"
      }`}
    >
      {children}
    </Link>
  );
}

export default function HomePage(props: PageProps<"/">) {
  return (
    <Suspense fallback={<ArticleListSkeleton />}>
      <HomeContent searchParams={props.searchParams} />
    </Suspense>
  );
}

async function HomeContent({ searchParams }: Pick<PageProps<"/">, "searchParams">) {
  const sp = await searchParams;
  const filters: Filters = {
    category: pick(sp.category),
    lang: pick(sp.lang),
    ai: pick(sp.ai),
    page: pick(sp.page),
  };
  const page = Math.max(1, Number(filters.page) || 1);

  const data = await apiGet<ArticleList>("/api/articles", {
    category: filters.category,
    language: filters.lang,
    summarized: filters.ai === "1" ? true : undefined,
    offset: (page - 1) * PAGE_SIZE,
    limit: PAGE_SIZE,
  });
  const lastPage = Math.max(1, Math.ceil(data.total / PAGE_SIZE));

  return (
    <div className="space-y-5">
      <nav className="-mx-4 flex gap-2 overflow-x-auto px-4 pb-1" aria-label="分類">
        <Chip href={hrefWith(filters, { category: undefined })} active={!filters.category}>
          全部
        </Chip>
        {CATEGORIES.map((c) => (
          <Chip key={c.slug} href={hrefWith(filters, { category: c.slug })} active={filters.category === c.slug}>
            {c.name}
          </Chip>
        ))}
      </nav>

      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="text-muted">語言</span>
        {[
          { value: undefined, label: "全部" },
          { value: "zh", label: "中文" },
          { value: "en", label: "英文" },
        ].map((o) => (
          <Chip key={o.label} href={hrefWith(filters, { lang: o.value })} active={filters.lang === o.value}>
            {o.label}
          </Chip>
        ))}
        <span className="mx-1 text-border">|</span>
        <Chip href={hrefWith(filters, { ai: filters.ai === "1" ? undefined : "1" })} active={filters.ai === "1"}>
          只看有 AI 摘要
        </Chip>
        <span className="ml-auto text-muted">共 {data.total} 則</span>
      </div>

      {data.items.length === 0 ? (
        <p className="rounded-lg border border-border bg-surface p-8 text-center text-muted">
          這個條件下目前沒有新聞。
        </p>
      ) : (
        <div className="space-y-3">
          {data.items.map((a) => (
            <ArticleCard key={a.id} article={a} />
          ))}
        </div>
      )}

      {lastPage > 1 && (
        <div className="flex items-center justify-center gap-4 text-sm">
          {page > 1 ? (
            <Link href={hrefWith(filters, { page: String(page - 1) })} className="text-accent hover:underline">
              ← 上一頁
            </Link>
          ) : (
            <span className="text-muted">← 上一頁</span>
          )}
          <span className="text-muted">
            第 {page} / {lastPage} 頁
          </span>
          {page < lastPage ? (
            <Link href={hrefWith(filters, { page: String(page + 1) })} className="text-accent hover:underline">
              下一頁 →
            </Link>
          ) : (
            <span className="text-muted">下一頁 →</span>
          )}
        </div>
      )}
    </div>
  );
}
