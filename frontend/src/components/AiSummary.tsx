"use client";

import { useEffect, useRef, useState } from "react";

import { analyzeArticle } from "@/app/actions";
import { ENTITY_TYPE_NAME } from "@/lib/format";
import type { ArticleDetail, Entity } from "@/lib/types";

type Analysis = Pick<ArticleDetail, "ai_status" | "ai_summary" | "ai_key_points" | "ai_keywords" | "entities">;

const ENTITY_ORDER: Entity["type"][] = ["person", "organization", "location", "event", "other"];

export function AiSummary({ articleId, initial }: { articleId: string; initial: Analysis }) {
  const [data, setData] = useState<Analysis>(initial);
  const [error, setError] = useState<string | null>(null);
  const started = useRef(false);
  const needsAnalysis = data.ai_status !== "done";

  useEffect(() => {
    // 尚未摘要的文章：打開時才請 Claude 產生（開發模式 StrictMode 會執行兩次 effect，以 ref 避免重複呼叫）
    if (!needsAnalysis || started.current) return;
    started.current = true;
    analyzeArticle(articleId)
      .then((result) => {
        setData(result);
        if (result.ai_status !== "done") setError("摘要暫時無法產生，請稍後重新整理。");
      })
      .catch(() => setError("摘要產生失敗，請稍後重新整理。"));
  }, [articleId, needsAnalysis]);

  if (needsAnalysis) {
    return (
      <section className="rounded-lg border border-border bg-accent-soft p-5">
        {error ? (
          <p className="text-sm text-muted">{error}</p>
        ) : (
          <div className="space-y-3" aria-busy="true">
            <p className="text-sm text-accent">AI 正在閱讀全文並整理重點（約 5–10 秒）…</p>
            <div className="h-4 w-11/12 animate-pulse rounded bg-surface" />
            <div className="h-4 w-4/5 animate-pulse rounded bg-surface" />
            <div className="h-4 w-2/3 animate-pulse rounded bg-surface" />
          </div>
        )}
      </section>
    );
  }

  const grouped = ENTITY_ORDER.map((type) => ({
    type,
    names: data.entities.filter((e) => e.type === type).map((e) => e.name),
  })).filter((g) => g.names.length > 0);

  return (
    <section className="space-y-4 rounded-lg border border-border bg-accent-soft p-5">
      <div>
        <h2 className="mb-1 text-sm font-semibold text-accent">AI 摘要</h2>
        <p className="leading-relaxed">{data.ai_summary}</p>
      </div>
      {data.ai_key_points && data.ai_key_points.length > 0 && (
        <div>
          <h3 className="mb-1 text-sm font-semibold text-accent">重點</h3>
          <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed">
            {data.ai_key_points.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        </div>
      )}
      {grouped.length > 0 && (
        <dl className="grid gap-2 text-sm sm:grid-cols-[4rem_1fr]">
          {grouped.map((g) => (
            <div key={g.type} className="contents">
              <dt className="text-muted">{ENTITY_TYPE_NAME[g.type]}</dt>
              <dd className="flex flex-wrap gap-1.5">
                {g.names.map((n) => (
                  <span key={n} className="rounded bg-surface px-1.5 py-0.5">
                    {n}
                  </span>
                ))}
              </dd>
            </div>
          ))}
        </dl>
      )}
      <p className="text-xs text-muted">由 Claude 根據原文整理，可能有誤，請以原文為準。</p>
    </section>
  );
}
