"use client";

import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import { createContext, useContext, useState } from "react";

import { CATEGORIES } from "@/lib/format";

const TABS = [{ slug: undefined, name: "全部" }, ...CATEGORIES];

/** 分類分頁（全站共用）：在首頁時標示目前分類，並保留語言／AI 摘要篩選 */
export function CategoryTabs() {
  const pathname = usePathname();
  const params = useSearchParams();
  const onHome = pathname === "/";
  const current = params.get("category") ?? undefined;

  function href(slug: string | undefined) {
    const qs = new URLSearchParams();
    if (slug) qs.set("category", slug);
    if (onHome) {
      for (const key of ["lang", "ai"]) {
        const v = params.get(key);
        if (v) qs.set(key, v);
      }
    }
    const s = qs.toString();
    return s ? `/?${s}` : "/";
  }

  return <TabList active={onHome ? (current ?? "") : null} href={href} />;
}

/** 讀取網址參數前（Suspense fallback）顯示的分類分頁，不標示目前分類 */
export function CategoryTabsFallback() {
  return (
    <TabList
      active={null}
      href={(slug) => (slug ? `/?category=${slug}` : "/")}
    />
  );
}

function TabList({
  active,
  href,
}: {
  active: string | null;
  href: (slug?: string) => string;
}) {
  return (
    <nav
      aria-label="分類"
      className="mx-auto flex max-w-5xl justify-between gap-4 overflow-x-auto border-t border-border px-4"
    >
      {TABS.map((t) => {
        const on = active === (t.slug ?? "");
        return (
          <Link
            key={t.name}
            href={href(t.slug)}
            aria-current={on ? "page" : undefined}
            className={`whitespace-nowrap border-b-2 px-1 pt-3 pb-2.5 text-[15px] transition-colors ${
              on
                ? "border-foreground font-bold text-foreground"
                : "border-transparent text-muted hover:text-foreground"
            }`}
          >
            {t.name}
          </Link>
        );
      })}
    </nav>
  );
}

function SearchIcon() {
  return (
    <svg
      width="24"
      height="24"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      aria-hidden="true"
    >
      <circle cx="11" cy="11" r="7" />
      <path d="m20 20-4-4" />
    </svg>
  );
}

// 搜尋按鈕（左上角）與搜尋框（分類下方）位置分開，以 context 共用狀態：記錄「在哪一頁按了搜尋按鈕」，
// 換頁後自然失效，不需要另外重設。讀取網址的部分都放在 Suspense 裡的元件中。
type SearchState = {
  toggledAt: string | null;
  setToggledAt: (fn: (v: string | null) => string | null) => void;
};
const SearchContext = createContext<SearchState | null>(null);

export function SearchProvider({ children }: { children: React.ReactNode }) {
  const [toggledAt, setToggledAt] = useState<string | null>(null);
  return (
    <SearchContext.Provider value={{ toggledAt, setToggledAt }}>
      {children}
    </SearchContext.Provider>
  );
}

function useSearchToggle() {
  const ctx = useContext(SearchContext);
  if (!ctx) throw new Error("SearchToggle 必須放在 SearchProvider 裡");
  const pathname = usePathname();
  const onSearch = pathname === "/search";
  const toggled = ctx.toggledAt === pathname;
  return {
    onSearch,
    show: onSearch ? !toggled : toggled, // 搜尋頁預設展開，點擊則收起
    toggle: () => ctx.setToggledAt((v) => (v === pathname ? null : pathname)),
  };
}

export function SearchToggle() {
  const { show, toggle } = useSearchToggle();
  return (
    <button
      type="button"
      onClick={toggle}
      aria-expanded={show}
      aria-controls="site-search"
      aria-label="搜尋新聞"
      suppressHydrationWarning
      className="grid h-10 w-10 place-items-center rounded-full text-foreground hover:bg-background"
    >
      <SearchIcon />
    </button>
  );
}

export function SearchToggleFallback() {
  return (
    <span className="grid h-10 w-10 place-items-center text-foreground">
      <SearchIcon />
    </span>
  );
}

/** 展開時顯示在分類下方的搜尋框（在版面流程中，不會蓋住內容） */
export function SearchPanel() {
  const { show, onSearch } = useSearchToggle();
  const params = useSearchParams();
  if (!show) return null;
  const q = onSearch ? (params.get("q") ?? "") : "";
  return (
    <form
      id="site-search"
      action="/search"
      className="border-t border-border px-4 py-3"
    >
      <div className="mx-auto flex max-w-2xl gap-2">
        <input
          key={q}
          name="q"
          type="search"
          required
          autoFocus={!onSearch}
          defaultValue={q}
          placeholder="搜尋新聞（中英文皆可）"
          suppressHydrationWarning // Edge 表單自動填入會加上 fdprocessedid 屬性
          className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm outline-none focus:border-accent"
        />
        <button
          type="submit"
          suppressHydrationWarning
          className="shrink-0 rounded-md bg-foreground px-4 py-2 text-sm font-medium text-surface hover:opacity-90"
        >
          搜尋
        </button>
      </div>
    </form>
  );
}
