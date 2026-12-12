"use client";

import Link from "next/link";
import { useState, useTransition } from "react";

import { compareCoverage } from "@/app/actions";
import { formatDate } from "@/lib/format";
import type { ComparedArticle, Comparison, Difference, Statement } from "@/lib/types";

// 來源標籤：顯示媒體名稱，滑過顯示標題，點擊開啟該篇文章頁
function SourceTags({ ids, byN }: { ids: number[]; byN: Map<number, ComparedArticle> }) {
  return (
    <span className="ml-1 inline-flex flex-wrap gap-1 align-middle">
      {ids.map((n) => {
        const a = byN.get(n);
        if (!a) return null;
        return (
          <Link
            key={n}
            href={`/article/${a.id}`}
            title={a.title}
            className="rounded bg-surface px-1.5 py-0.5 text-xs text-accent ring-1 ring-border hover:ring-accent"
          >
            {a.source}
          </Link>
        );
      })}
    </span>
  );
}

function Statements({ items, byN }: { items: Statement[]; byN: Map<number, ComparedArticle> }) {
  return (
    <ul className="list-disc space-y-2 pl-5">
      {items.map((s, i) => (
        <li key={i} className="leading-relaxed">
          {s.text}
          <SourceTags ids={s.sources} byN={byN} />
        </li>
      ))}
    </ul>
  );
}

function Differences({ items, byN }: { items: Difference[]; byN: Map<number, ComparedArticle> }) {
  return (
    <div className="space-y-4">
      {items.map((d, i) => (
        <div key={i}>
          <h4 className="mb-1.5 text-sm font-semibold">{d.aspect}</h4>
          <ul className="space-y-1.5 border-l-2 border-border pl-3">
            {d.positions.map((p, j) => (
              <li key={j} className="text-sm leading-relaxed">
                <span className="mr-1 font-medium text-accent">{byN.get(p.source)?.source}：</span>
                {p.text}
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

function Block({ title, hint, children }: { title: string; hint: string; children: React.ReactNode }) {
  return (
    <div>
      <h3 className="font-semibold">{title}</h3>
      <p className="mb-2 text-xs text-muted">{hint}</p>
      {children}
    </div>
  );
}

function Result({ data }: { data: Comparison }) {
  const byN = new Map(data.articles.map((a) => [a.n, a]));
  const r = data.result;
  const included = data.articles.filter((a) => !r.excluded.includes(a.n));
  return (
    <div className="space-y-5">
      <p className="font-medium leading-relaxed">{r.event}</p>
      <p className="text-xs text-muted">
        比較了 {included.length} 篇報導：{included.map((a) => a.source).join("、")}
      </p>

      {r.common_facts.length > 0 && (
        <Block title="共同事實" hint="兩家以上媒體都提到的內容">
          <Statements items={r.common_facts} byN={byN} />
        </Block>
      )}
      {r.differences.length > 0 && (
        <Block title="報導角度差異" hint="各家的報導重點、引述對象不同之處">
          <Differences items={r.differences} byN={byN} />
        </Block>
      )}
      {r.conflicts.length > 0 && (
        <Block title="說法不一致" hint="各家對同一事實的描述互相不同；本站不判斷哪一方正確，請查看原文">
          <Differences items={r.conflicts} byN={byN} />
        </Block>
      )}
      {r.unique_points.length > 0 && (
        <Block title="只有單一媒體提到" hint="可能是獨家資訊，也可能尚未經其他媒體證實">
          <Statements items={r.unique_points} byN={byN} />
        </Block>
      )}

      {r.note && <p className="rounded-md bg-surface p-3 text-xs text-muted">ℹ️ {r.note}</p>}
      <p className="text-xs text-muted">
        由 AI 根據各篇報導整理（{formatDate(data.created_at)}），可能有誤，請以原文為準。
      </p>
    </div>
  );
}

export function CoverageComparison({ articleId, initial }: { articleId: string; initial: Comparison | null }) {
  const [data, setData] = useState<Comparison | null>(initial);
  const [error, setError] = useState<string | null>(null);
  const [pending, startTransition] = useTransition();

  const run = (refresh: boolean) =>
    startTransition(async () => {
      setError(null);
      const res = await compareCoverage(articleId, refresh);
      if (res.ok) setData(res.data);
      else setError(res.error);
    });

  return (
    <section className="space-y-4 rounded-lg border border-border bg-accent-soft p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-accent">AI 多方比較</h2>
        {data && !pending && (
          <button
            type="button"
            onClick={() => run(true)}
            className="text-xs text-muted hover:text-accent hover:underline"
          >
            重新比較（納入最新報導）
          </button>
        )}
      </div>

      {pending ? (
        <div className="space-y-3" aria-busy="true">
          <p className="text-sm text-accent">AI 正在閱讀各家報導並整理異同（約 30–60 秒）…</p>
          <div className="h-4 w-11/12 animate-pulse rounded bg-surface" />
          <div className="h-4 w-4/5 animate-pulse rounded bg-surface" />
          <div className="h-4 w-2/3 animate-pulse rounded bg-surface" />
        </div>
      ) : data ? (
        <Result data={data} />
      ) : (
        <div className="space-y-2">
          <p className="text-sm leading-relaxed">
            讓 AI 閱讀下列各家媒體的報導，整理出
            <strong>共同事實</strong>、<strong>報導角度差異</strong>、<strong>說法不一致</strong>
            與<strong>只有單一媒體提到</strong>的內容。
          </p>
          <button
            type="button"
            onClick={() => run(false)}
            className="rounded-md bg-accent px-4 py-2 text-sm font-medium text-surface hover:opacity-90"
          >
            AI 比較各家報導
          </button>
        </div>
      )}
      {error && <p className="text-sm text-red-600 dark:text-red-400">{error}</p>}
    </section>
  );
}
