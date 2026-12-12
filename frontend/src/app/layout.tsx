import type { Metadata } from "next";
import { Geist } from "next/font/google";
import Link from "next/link";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });

export const metadata: Metadata = {
  title: { default: "多視角新聞", template: "%s｜多視角新聞" },
  description: "整合中英文新聞來源，以 AI 摘要重點，並比較各家媒體的報導角度。",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    // suppressHydrationWarning：瀏覽器擴充功能（Grammarly、翻譯、深色模式等）常在 <html>／<body>
    // 加上自己的屬性，造成 hydration 警告；只忽略這個元素本身的屬性差異，不影響子元素檢查
    <html lang="zh-Hant-TW" className={`${geistSans.variable} h-full antialiased`} suppressHydrationWarning>
      <body className="min-h-full flex flex-col" suppressHydrationWarning>
        <header className="border-b border-border bg-surface">
          <div className="mx-auto flex max-w-5xl flex-wrap items-center gap-4 px-4 py-3">
            <Link href="/" className="mr-auto">
              <span className="text-xl font-bold tracking-tight">多視角新聞</span>
              <span className="ml-2 hidden text-sm text-muted sm:inline">AI 整理・多方比較</span>
            </Link>
            <nav className="flex gap-4 text-sm">
              <Link href="/" className="hover:text-accent">新聞</Link>
              <Link href="/assistant" className="hover:text-accent">AI 助理</Link>
            </nav>
            <form action="/search" className="flex w-full gap-2 sm:w-auto">
              <input
                name="q"
                type="search"
                required
                placeholder="搜尋新聞（中英文皆可）"
                suppressHydrationWarning // Edge 表單自動填入會加上 fdprocessedid 屬性
                className="w-full rounded-md border border-border bg-background px-3 py-1.5 text-sm outline-none focus:border-accent sm:w-64"
              />
              <button
                type="submit"
                suppressHydrationWarning
                className="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-surface hover:opacity-90"
              >
                搜尋
              </button>
            </form>
          </div>
        </header>
        <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-6">{children}</main>
        <footer className="border-t border-border py-6 text-center text-xs text-muted">
          新聞內容版權屬各媒體所有；本站僅提供標題、導言與 AI 摘要，請點擊連結閱讀原文。
        </footer>
      </body>
    </html>
  );
}
