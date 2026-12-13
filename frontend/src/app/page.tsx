import Link from "next/link";
import { Suspense } from "react";

import { ArticleCard, ArticleListSkeleton } from "@/components/ArticleCard";
import { apiGet } from "@/lib/api";
import { categoryQuery } from "@/lib/format";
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

/** 語言選項：選中時加粗並加底線 */
function TextOption({ href, active, children }: { href: string; active: boolean; children: React.ReactNode }) {
  return (
    <Link
      href={href}
      aria-current={active ? "true" : undefined}
      className={`border-b-2 px-0.5 pb-0.5 ${
        active ? "border-foreground font-bold text-foreground" : "border-transparent text-muted hover:text-foreground"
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
    category: categoryQuery(filters.category),
    language: filters.lang,
    summarized: filters.ai === "1" ? true : undefined,
    offset: (page - 1) * PAGE_SIZE,
    limit: PAGE_SIZE,
  });
  const lastPage = Math.max(1, Math.ceil(data.total / PAGE_SIZE));

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm">
        <span className="text-muted">語言</span>
        {[
          { value: undefined, label: "全部" },
          { value: "zh", label: "中文" },
          { value: "en", label: "英文" },
        ].map((o) => (
          <TextOption key={o.label} href={hrefWith(filters, { lang: o.value })} active={filters.lang === o.value}>
            {o.label}
          </TextOption>
        ))}
        <Link
          href={hrefWith(filters, { ai: filters.ai === "1" ? undefined : "1" })}
          aria-pressed={filters.ai === "1"}
          className={`ml-3 whitespace-nowrap rounded-full border border-foreground px-3.5 py-1 text-[13px] ${
            filters.ai === "1" ? "bg-foreground text-surface" : "text-foreground hover:bg-background"
          }`}
        >
          只看有 AI 摘要
        </Link>
        <span className="ml-auto text-muted">共 {data.total.toLocaleString()} 則</span>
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
