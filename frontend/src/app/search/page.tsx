import type { Metadata } from "next";
import { Suspense } from "react";

import { ArticleCard, ArticleListSkeleton } from "@/components/ArticleCard";
import { apiGet } from "@/lib/api";
import type { SearchResult } from "@/lib/types";

export const metadata: Metadata = { title: "搜尋" };

export default function SearchPage(props: PageProps<"/search">) {
  return (
    <Suspense fallback={<ArticleListSkeleton />}>
      <Results searchParams={props.searchParams} />
    </Suspense>
  );
}

async function Results({ searchParams }: Pick<PageProps<"/search">, "searchParams">) {
  const sp = await searchParams;
  const q = (Array.isArray(sp.q) ? sp.q[0] : sp.q)?.trim() ?? "";
  if (!q) {
    return <p className="text-muted">請在上方輸入關鍵字搜尋新聞。</p>;
  }

  const data = await apiGet<SearchResult>("/api/search", { q, k: 30 });
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-lg font-semibold">「{q}」的搜尋結果</h1>
        <p className="text-sm text-muted">
          結合語意搜尋與關鍵字比對；中文查詢也能找到已摘要的英文報導。共 {data.items.length} 則。
        </p>
      </div>
      {data.items.length === 0 ? (
        <p className="rounded-lg border border-border bg-surface p-8 text-center text-muted">
          找不到相關新聞，試試其他關鍵字。
        </p>
      ) : (
        <div className="space-y-3">
          {data.items.map((a) => (
            <ArticleCard key={a.id} article={a} />
          ))}
        </div>
      )}
    </div>
  );
}
