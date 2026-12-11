"use server";

import { apiPost } from "@/lib/api";
import type { ArticleDetail } from "@/lib/types";

// 使用者打開尚未摘要的文章時呼叫：由 Next.js 伺服器轉呼叫後端，瀏覽器不需要知道後端網址
// 注意：部署上線前需加上登入或頻率限制（docs/開發筆記.md P1）
export async function analyzeArticle(id: string): Promise<ArticleDetail> {
  if (!/^[0-9a-f-]{36}$/i.test(id)) throw new Error("無效的文章 id");
  return apiPost<ArticleDetail>(`/api/articles/${id}/analyze`);
}
