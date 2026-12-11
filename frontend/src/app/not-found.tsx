import Link from "next/link";

export default function NotFound() {
  return (
    <div className="space-y-4 rounded-lg border border-border bg-surface p-8 text-center">
      <h2 className="text-lg font-semibold">找不到這個頁面或新聞</h2>
      <Link href="/" className="text-sm text-accent hover:underline">
        回到首頁
      </Link>
    </div>
  );
}
