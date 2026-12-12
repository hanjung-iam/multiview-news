import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";

import { AiSummary } from "@/components/AiSummary";
import { ArticleListSkeleton, SourceLine } from "@/components/ArticleCard";
import { CoverageComparison } from "@/components/CoverageComparison";
import { ApiNotFoundError, apiGet } from "@/lib/api";
import type { ArticleCard, ArticleDetail, Comparison } from "@/lib/types";

const UUID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

async function getArticle(id: string): Promise<ArticleDetail> {
  if (!UUID_RE.test(id)) notFound();
  try {
    return await apiGet<ArticleDetail>(`/api/articles/${id}`);
  } catch (e) {
    if (e instanceof ApiNotFoundError) notFound();
    throw e;
  }
}

export default function ArticlePage(props: PageProps<"/article/[id]">) {
  return (
    <Suspense fallback={<ArticleSkeleton />}>
      <ArticleContent params={props.params} />
    </Suspense>
  );
}

async function ArticleContent({
  params,
}: Pick<PageProps<"/article/[id]">, "params">) {
  const { id } = await params;
  const article = await getArticle(id);

  return (
    <div className="space-y-6">
      <Link href="/" className="text-sm text-accent hover:underline">
        ← 回到新聞列表
      </Link>

      <header className="space-y-3">
        <SourceLine article={article} />
        <h1 className="text-2xl font-bold leading-snug">{article.title}</h1>
        {article.description && (
          <p className="leading-relaxed text-muted">{article.description}</p>
        )}
        <a
          href={article.url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-block rounded-md border border-accent px-3 py-1.5 text-sm text-accent hover:bg-accent-soft"
        >
          閱讀原文（{article.source.name}）↗
        </a>
      </header>

      <AiSummary
        key={article.id}
        articleId={article.id}
        initial={{
          ai_status: article.ai_status,
          ai_summary: article.ai_summary,
          ai_key_points: article.ai_key_points,
          ai_keywords: article.ai_keywords,
          entities: article.entities,
        }}
      />

      <section className="space-y-3">
        <div>
          <h2 className="text-lg font-semibold">其他媒體怎麼報導</h2>
          <p className="text-sm text-muted">
            依內容相似度與發布時間找出的相關報導，每家媒體最多兩篇。
          </p>
        </div>
        <Suspense fallback={<ArticleListSkeleton count={3} />}>
          <RelatedCoverage id={article.id} sourceName={article.source.name} />
        </Suspense>
      </section>
    </div>
  );
}

async function getComparison(id: string): Promise<Comparison | null> {
  try {
    return await apiGet<Comparison>(`/api/articles/${id}/compare`);
  } catch (e) {
    if (e instanceof ApiNotFoundError) return null; // 尚未比較過
    throw e;
  }
}

async function RelatedCoverage({
  id,
  sourceName,
}: {
  id: string;
  sourceName: string;
}) {
  const [related, comparison] = await Promise.all([
    apiGet<ArticleCard[]>(`/api/articles/${id}/related`),
    getComparison(id),
  ]);
  // 至少要有另一家媒體的報導才能比較
  const canCompare = related.some((a) => a.source.name !== sourceName);
  if (related.length === 0) {
    return (
      <p className="rounded-lg border border-border bg-surface p-5 text-sm text-muted">
        目前沒有找到其他媒體的相關報導。
      </p>
    );
  }
  return (
    <div className="space-y-4">
      {canCompare && (
        <CoverageComparison key={id} articleId={id} initial={comparison} />
      )}
      <ul className="divide-y divide-border rounded-lg border border-border bg-surface">
        {related.map((a) => (
          <li key={a.id} className="space-y-1 p-4">
            <SourceLine article={a} />
            <Link
              href={`/article/${a.id}`}
              className="block font-medium leading-snug hover:text-accent"
            >
              {a.title}
            </Link>
            {a.ai_summary && (
              <p className="line-clamp-2 text-sm text-muted">{a.ai_summary}</p>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

function ArticleSkeleton() {
  return (
    <div className="space-y-4" aria-busy="true" aria-label="載入中">
      <div className="h-4 w-40 animate-pulse rounded bg-surface" />
      <div className="h-8 w-3/4 animate-pulse rounded bg-surface" />
      <div className="h-40 animate-pulse rounded-lg bg-surface" />
    </div>
  );
}
