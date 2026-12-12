"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";

import { formatDate } from "@/lib/format";

type SourceRef = {
  n: number;
  id: string;
  title: string;
  source: string;
  url: string;
  published_at: string;
};
type Segment = { text: string; cites: number[] };

type Message =
  | { role: "user"; content: string }
  | {
      role: "assistant";
      content: string; // 純文字（下一輪送回後端當對話紀錄）
      segments?: Segment[];
      sources?: SourceRef[];
      status?: string;
      error?: string;
      pending?: boolean;
    };

type StreamEvent =
  | { type: "status"; text: string }
  | { type: "delta"; text: string }
  | { type: "answer"; segments: Segment[]; sources: SourceRef[] }
  | { type: "error"; message: string };

const EXAMPLES = [
  "今天有哪些重要的國際新聞？",
  "最近關於美國關稅的新聞，各家媒體怎麼報導？",
  "台積電最近有什麼消息？",
  "AI 產業最近有哪些重要發展？",
];

// 把引用編號插成 Markdown 連結 [n](#cite-n)，再由自訂的 <a> 顯示成上標
function toMarkdown(segments: Segment[]): string {
  return segments
    .map((s) => s.text + s.cites.map((n) => ` [${n}](#cite-${n})`).join(""))
    .join("");
}

function AnswerBody({ msg }: { msg: Extract<Message, { role: "assistant" }> }) {
  const byN = new Map((msg.sources ?? []).map((s) => [s.n, s]));
  const markdown = msg.segments ? toMarkdown(msg.segments) : msg.content;
  return (
    <div className="prose-chat leading-relaxed">
      <Markdown
        components={{
          a({ href, children }) {
            const cite = href?.match(/^#cite-(\d+)$/);
            if (cite) {
              const src = byN.get(Number(cite[1]));
              return (
                <Link
                  href={src ? `/article/${src.id}` : "#"}
                  title={src ? `${src.source}｜${src.title}` : undefined}
                  className="mx-0.5 align-super text-[0.7em] font-semibold text-accent no-underline hover:underline"
                >
                  [{cite[1]}]
                </Link>
              );
            }
            return (
              <a href={href} target="_blank" rel="noreferrer" className="text-accent underline">
                {children}
              </a>
            );
          },
        }}
      >
        {markdown}
      </Markdown>
    </div>
  );
}

function Sources({ sources }: { sources: SourceRef[] }) {
  return (
    <div className="mt-4 border-t border-border pt-3">
      <h3 className="mb-2 text-xs font-semibold text-muted">引用來源</h3>
      <ol className="space-y-1.5 text-sm">
        {sources.map((s) => (
          <li key={s.n} className="flex gap-2">
            <span className="shrink-0 font-semibold text-accent">[{s.n}]</span>
            <span>
              <Link href={`/article/${s.id}`} className="hover:text-accent hover:underline">
                {s.title}
              </Link>
              <span className="ml-2 text-xs text-muted">
                {s.source}・{formatDate(s.published_at)}
              </span>
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}

export function Chat() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  useEffect(() => () => abortRef.current?.abort(), []);

  // 更新最後一則（助理）訊息
  const patchLast = (patch: (m: Extract<Message, { role: "assistant" }>) => Partial<Message>) =>
    setMessages((prev) => {
      const last = prev[prev.length - 1];
      if (!last || last.role !== "assistant") return prev;
      return [...prev.slice(0, -1), { ...last, ...patch(last) } as Message];
    });

  async function ask(question: string) {
    const q = question.trim();
    if (!q || busy) return;
    // 只把成功的問答送回後端當對話紀錄
    const history = messages
      .filter((m) => m.role === "user" || (!m.error && !m.pending && m.content))
      .map((m) => ({ role: m.role, content: m.content }));
    setMessages((prev) => [
      ...prev,
      { role: "user", content: q },
      { role: "assistant", content: "", pending: true, status: "思考中…" },
    ]);
    setInput("");
    setBusy(true);
    const controller = new AbortController();
    abortRef.current = controller;

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages: [...history, { role: "user", content: q }] }),
        signal: controller.signal,
      });
      if (!res.ok || !res.body) {
        let detail = `錯誤 ${res.status}`;
        try {
          const body = await res.json();
          if (typeof body.detail === "string") detail = body.detail;
          // FastAPI 驗證錯誤：detail 是陣列，取第一則訊息
          else if (Array.isArray(body.detail) && body.detail[0]?.msg)
            detail = String(body.detail[0].msg).replace(/^Value error, /, "");
        } catch {}
        throw new Error(detail);
      }

      const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffer = "";
      let finished = false;
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += value;
        const lines = buffer.split("\n");
        buffer = lines.pop() ?? "";
        for (const line of lines) {
          if (!line.trim()) continue;
          const ev = JSON.parse(line) as StreamEvent;
          if (ev.type === "status") patchLast(() => ({ status: ev.text }));
          else if (ev.type === "delta") patchLast((m) => ({ content: m.content + ev.text, status: undefined }));
          else if (ev.type === "answer") {
            finished = true;
            patchLast(() => ({
              content: ev.segments.map((s) => s.text).join(""),
              segments: ev.segments,
              sources: ev.sources,
              pending: false,
              status: undefined,
            }));
          } else if (ev.type === "error") {
            finished = true;
            patchLast(() => ({ error: ev.message, pending: false, status: undefined }));
          }
        }
      }
      if (!finished) throw new Error("連線中斷，回答不完整");
    } catch (e) {
      if (controller.signal.aborted) return;
      patchLast(() => ({
        error: e instanceof Error ? e.message : "發生錯誤，請再試一次",
        pending: false,
        status: undefined,
      }));
    } finally {
      setBusy(false);
      abortRef.current = null;
    }
  }

  return (
    <div className="flex flex-col gap-4">
      {messages.length === 0 && (
        <div className="rounded-lg border border-border bg-surface p-5">
          <p className="mb-3 text-sm text-muted">
            問我任何新聞相關的問題，我會搜尋本站收錄的中英文報導來回答，並附上引用來源。
          </p>
          <div className="flex flex-wrap gap-2">
            {EXAMPLES.map((ex) => (
              <button
                key={ex}
                type="button"
                onClick={() => ask(ex)}
                className="rounded-full border border-border px-3 py-1.5 text-sm hover:border-accent hover:text-accent"
              >
                {ex}
              </button>
            ))}
          </div>
        </div>
      )}

      {messages.map((m, i) =>
        m.role === "user" ? (
          <div key={i} className="ml-auto max-w-[85%] rounded-lg bg-accent px-4 py-2.5 text-surface">
            {m.content}
          </div>
        ) : (
          <div key={i} className="max-w-full rounded-lg border border-border bg-surface px-5 py-4">
            {m.content && <AnswerBody msg={m} />}
            {m.status && (
              <p className="animate-pulse text-sm text-muted" aria-live="polite">
                {m.status}
              </p>
            )}
            {m.error && <p className="text-sm text-red-600 dark:text-red-400">{m.error}</p>}
            {m.sources && m.sources.length > 0 && <Sources sources={m.sources} />}
          </div>
        ),
      )}
      <div ref={bottomRef} />

      <form
        onSubmit={(e) => {
          e.preventDefault();
          ask(input);
        }}
        className="sticky bottom-0 flex gap-2 border-t border-border bg-background py-3"
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          maxLength={1000}
          placeholder={busy ? "AI 正在回答…" : "輸入問題，例如：最近有什麼科技新聞？"}
          disabled={busy}
          suppressHydrationWarning
          className="flex-1 rounded-md border border-border bg-surface px-3 py-2 outline-none focus:border-accent disabled:opacity-60"
        />
        <button
          type="submit"
          disabled={busy || !input.trim()}
          suppressHydrationWarning
          className="rounded-md bg-accent px-4 py-2 font-medium text-surface hover:opacity-90 disabled:opacity-50"
        >
          送出
        </button>
        {messages.length > 0 && !busy && (
          <button
            type="button"
            onClick={() => setMessages([])}
            className="rounded-md border border-border px-3 py-2 text-sm text-muted hover:text-foreground"
          >
            新對話
          </button>
        )}
      </form>
      <p className="-mt-2 text-center text-xs text-muted">
        AI 回答僅根據本站收錄的報導整理，可能有誤；請點擊來源查看原文。
      </p>
    </div>
  );
}
