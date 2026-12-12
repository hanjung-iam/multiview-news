// 把瀏覽器的提問轉送給 FastAPI 後端，並原封不動地把 NDJSON 串流傳回去。
// （後端網址只放在伺服器端環境變數，瀏覽器不需要知道）

import { API_BASE } from "@/lib/api";

export async function POST(request: Request) {
  let upstream: Response;
  try {
    upstream = await fetch(new URL("/api/chat", API_BASE), {
      method: "POST",
      // 注意：經由這裡轉送時，後端看到的 IP 都是 Next 伺服器的 IP，頻率限制等於全站共用（見開發筆記 P1）
      headers: { "Content-Type": "application/json" },
      body: await request.text(),
      signal: request.signal, // 使用者離開頁面時一併中止後端請求
    });
  } catch {
    return Response.json({ detail: "無法連線到後端 API，請確認後端已啟動" }, { status: 502 });
  }

  if (!upstream.ok || !upstream.body) {
    const detail = await upstream.text();
    return new Response(detail, {
      status: upstream.status,
      headers: { "Content-Type": upstream.headers.get("Content-Type") ?? "application/json" },
    });
  }
  return new Response(upstream.body, {
    headers: { "Content-Type": "application/x-ndjson; charset=utf-8", "Cache-Control": "no-store" },
  });
}
