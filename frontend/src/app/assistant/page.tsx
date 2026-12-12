import type { Metadata } from "next";

import { Chat } from "@/components/Chat";

export const metadata: Metadata = { title: "AI 新聞助理" };

export default function AssistantPage() {
  return (
    <div className="mx-auto max-w-3xl">
      <h1 className="mb-1 text-2xl font-bold">AI 新聞助理</h1>
      <p className="mb-5 text-sm text-muted">
        由 Claude 搜尋本站的中英文新聞後回答；每個重點都標有來源編號，點擊即可查看該篇報導。
      </p>
      <Chat />
    </div>
  );
}
