import Link from "next/link";

import { CATEGORY_NAME, formatDate } from "@/lib/format";
import type { ArticleCard as Article } from "@/lib/types";

export function SourceLine({ article }: { article: Article }) {
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted">
      <span className="font-medium text-foreground">{article.source.name}</span>
      {article.language === "en" && (
        <span className="rounded border border-border px-1 leading-4">EN</span>
      )}
      <span>{formatDate(article.published_at)}</span>
      {article.category && (
        <span className="rounded bg-accent-soft px-1.5 leading-5 text-accent">
          {CATEGORY_NAME[article.category] ?? article.category}
        </span>
      )}
      {article.similarity != null && (
        <span title="與查詢或原文的語意相似度">相似度 {article.similarity.toFixed(2)}</span>
      )}
    </div>
  );
}

export function ArticleCard({ article }: { article: Article }) {
  const summary = article.ai_summary ?? article.description;
  return (
    <article className="flex gap-4 rounded-lg border border-border bg-surface p-4 transition hover:border-accent">
      <div className="min-w-0 flex-1 space-y-2">
        <SourceLine article={article} />
        <h2 className="text-base font-semibold leading-snug">
          <Link href={`/article/${article.id}`} className="hover:text-accent">
            {article.title}
          </Link>
        </h2>
        {summary && (
          <p className="line-clamp-3 text-sm leading-relaxed text-muted">
            {article.ai_summary && (
              <span className="mr-1 rounded bg-accent-soft px-1 text-xs text-accent">AI 摘要</span>
            )}
            {summary}
          </p>
        )}
      </div>
      {article.image_url && (
        // 圖片來自各媒體網域，不經 next/image 最佳化
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={article.image_url}
          alt=""
          loading="lazy"
          className="hidden h-24 w-32 shrink-0 rounded-md object-cover sm:block"
        />
      )}
    </article>
  );
}

export function ArticleListSkeleton({ count = 6 }: { count?: number }) {
  return (
    <div className="space-y-3" aria-busy="true" aria-label="載入中">
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="h-28 animate-pulse rounded-lg border border-border bg-surface" />
      ))}
    </div>
  );
}
