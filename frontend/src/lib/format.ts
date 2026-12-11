export const CATEGORIES = [
  { slug: "politics", name: "政治" },
  { slug: "international", name: "國際" },
  { slug: "business", name: "財經" },
  { slug: "technology", name: "科技" },
  { slug: "society", name: "社會" },
  { slug: "health", name: "健康" },
  { slug: "science", name: "科學" },
  { slug: "entertainment", name: "娛樂" },
  { slug: "sports", name: "體育" },
  { slug: "lifestyle", name: "生活" },
] as const;

export const CATEGORY_NAME: Record<string, string> = Object.fromEntries(
  CATEGORIES.map((c) => [c.slug, c.name]),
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
