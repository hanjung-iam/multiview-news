"use client"; // Error boundaries must be Client Components

import { useEffect } from "react";

export default function ErrorPage({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);

  const message = error instanceof Error ? error.message : "發生未預期的錯誤";
  return (
    <div className="space-y-4 rounded-lg border border-border bg-surface p-8 text-center">
      <h2 className="text-lg font-semibold">無法載入內容</h2>
      <p className="text-sm text-muted">{message}</p>
      <button
        onClick={() => retry()}
        className="rounded-md bg-accent px-4 py-1.5 text-sm font-medium text-surface hover:opacity-90"
      >
        重新嘗試
      </button>
    </div>
  );
}
