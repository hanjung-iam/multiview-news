// 網站顯示的分類。資料庫與 AI 分類仍是 10 類；社會、科學、體育在網站上併入「生活」，
// 之後想拆開只要改這裡（slugs），不需要重新分類。
export const CATEGORIES = [
  { slug: "international", name: "國際", slugs: ["international"] },
  { slug: "business", name: "財經", slugs: ["business"] },
  { slug: "technology", name: "科技", slugs: ["technology"] },
  { slug: "politics", name: "政治", slugs: ["politics"] },
  { slug: "health", name: "健康", slugs: ["health"] },
  { slug: "entertainment", name: "娛樂", slugs: ["entertainment"] },
  { slug: "lifestyle", name: "生活", slugs: ["lifestyle", "society", "science", "sports"] },
] as const;

/** 網址上的分類（例如 lifestyle）→ 後端查詢用的分類清單（逗號分隔） */
export function categoryQuery(slug: string | undefined): string | undefined {
  return CATEGORIES.find((c) => c.slug === slug)?.slugs.join(",");
}

export const CATEGORY_NAME: Record<string, string> = Object.fromEntries(
  CATEGORIES.flatMap((c) => c.slugs.map((s) => [s, c.name])),
);

export const ENTITY_TYPE_NAME: Record<string, string> = {
  person: "人物",
  organization: "組織",
  location: "地點",
  event: "事件",
  other: "其他",
};

// 以台灣時間顯示絕對時間（不使用「幾小時前」，避免伺服器與瀏覽器時間不同造成畫面不一致）
const dateFormatter = new Intl.DateTimeFormat("zh-TW", {
  timeZone: "Asia/Taipei",
  month: "numeric",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

export function formatDate(iso: string): string {
  return dateFormatter.format(new Date(iso));
}
