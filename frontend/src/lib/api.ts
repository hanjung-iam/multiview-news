// 呼叫 FastAPI 後端（只在伺服器端使用：Server Components 與 Server Functions）

export const API_BASE = process.env.API_BASE_URL ?? "http://localhost:8000";

export class ApiNotFoundError extends Error {}

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

type Params = Record<string, string | number | boolean | undefined | null>;

async function request<T>(method: "GET" | "POST", path: string, params?: Params): Promise<T> {
  const url = new URL(path, API_BASE);
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value !== undefined && value !== null && value !== "") {
      url.searchParams.set(key, String(value));
    }
  }
  let res: Response;
  try {
    res = await fetch(url, { method });
  } catch {
    throw new Error(`無法連線到後端 API（${API_BASE}），請確認後端已啟動`);
  }
  if (res.status === 404) throw new ApiNotFoundError(path);
  if (!res.ok) {
    // 後端以 {"detail": "..."} 回傳可直接給使用者看的錯誤訊息
    let detail = "";
    try {
      const body = await res.json();
      if (typeof body.detail === "string") detail = body.detail;
    } catch {}
    throw new ApiError(res.status, detail || `後端 API 錯誤 ${res.status}：${path}`);
  }
  return (await res.json()) as T;
}

export const apiGet = <T>(path: string, params?: Params) => request<T>("GET", path, params);
export const apiPost = <T>(path: string, params?: Params) => request<T>("POST", path, params);
