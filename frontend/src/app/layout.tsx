import type { Metadata } from "next";
import { Geist, Playfair_Display } from "next/font/google";
import Link from "next/link";
import { Suspense } from "react";

import {
  CategoryTabs,
  CategoryTabsFallback,
  SearchPanel,
  SearchProvider,
  SearchToggle,
  SearchToggleFallback,
} from "@/components/HeaderNav";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
// 網站名稱（刊頭）字體
const playfair = Playfair_Display({
  variable: "--font-playfair",
  subsets: ["latin"],
  weight: "700",
});

export const metadata: Metadata = {
  title: { default: "Polyphony", template: "%s｜Polyphony" },
  description:
    "Polyphony：整合中英文新聞來源，以 AI 摘要重點，並比較各家媒體的報導角度。聽見不同的聲音。",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    // suppressHydrationWarning：瀏覽器擴充功能（Grammarly、翻譯、深色模式等）常在 <html>／<body>
    // 加上自己的屬性，造成 hydration 警告；只忽略這個元素本身的屬性差異，不影響子元素檢查
    <html
      lang="zh-Hant-TW"
      className={`${geistSans.variable} ${playfair.variable} h-full antialiased`}
      suppressHydrationWarning
    >
      <body className="min-h-full flex flex-col" suppressHydrationWarning>
        <SearchProvider>
          <header className="border-b border-border bg-surface">
            <div className="mx-auto grid max-w-5xl grid-cols-[6rem_1fr_6rem] items-center px-4 pt-5 pb-4">
              <Suspense fallback={<SearchToggleFallback />}>
                <SearchToggle />
              </Suspense>
              <Link
                href="/"
                className="text-center leading-none"
                aria-label="Polyphony 首頁"
              >
                <span className="font-brand block text-4xl text-foreground sm:text-5xl">
                  Polyphony
                </span>
                <span className="mt-2 block pl-[0.35em] text-xs tracking-[0.35em] text-muted sm:text-sm">
                  聽見不同的聲音
                </span>
              </Link>
              <Link
                href="/assistant"
                className="group flex flex-col items-center justify-self-end gap-1 text-[11px] text-muted hover:text-foreground"
              >
                {/* 線條圖示為黑色透明底，深色模式反轉成白色 */}
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src="/ai-assistant.png"
                  alt=""
                  width={40}
                  height={40}
                  className="h-9 w-9 transition-transform group-hover:-translate-y-0.5 dark:invert sm:h-10 sm:w-10"
                />
                AI Assistant
              </Link>
            </div>
            <Suspense fallback={<CategoryTabsFallback />}>
              <CategoryTabs />
            </Suspense>
            <Suspense>
              <SearchPanel />
            </Suspense>
          </header>
        </SearchProvider>
        <main className="mx-auto w-full max-w-5xl flex-1 px-4 py-6">
          {children}
        </main>
        <footer className="border-t border-border py-6 text-center text-xs text-muted">
          新聞內容版權屬各媒體所有；本站僅提供標題、導言與 AI
          摘要，請點擊連結閱讀原文。
        </footer>
      </body>
    </html>
  );
}
