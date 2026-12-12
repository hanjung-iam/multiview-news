"use server";

import { ApiError, apiPost } from "@/lib/api";
import type { ArticleDetail, Comparison } from "@/lib/types";

// 使用者打開尚未摘要的文章時呼叫：由 Next.js 伺服器轉呼叫後端，瀏覽器不需要知道後端網址
// 注意：部署上線前需加上登入或頻率限制（docs/開發筆記.md P1）
export async function analyzeArticle(id: string): Promise<ArticleDetail> {
  if (!/^[0-9a-f-]{36}$/i.test(id)) throw new Error("無效的文章 id");
  return apiPost<ArticleDetail>(`/api/articles/${id}/analyze`);
}

// 多方比較：請 Claude 比較各家報導（約 20–60 秒）。
// Server Function 的錯誤訊息在正式環境會被隱藏，所以把錯誤包成回傳值交給畫面顯示。
export async function compareCoverage(
  id: string,
  refresh = false,
): Promise<{ ok: true; data: Comparison } | { ok: false; error: string }> {
  if (!/^[0-9a-f-]{36}$/i.test(id)) return { ok: false, error: "無效的文章 id" };
  try {
    const data = await apiPost<Comparison>(`/api/articles/${id}/compare`, { refresh });
    return { ok: true, data };
  } catch (e) {
    if (e instanceof ApiError) return { ok: false, error: e.message };
    return { ok: false, error: "比較失敗，請稍後再試" };
  }
}
