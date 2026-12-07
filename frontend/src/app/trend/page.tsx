"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { LoadingBlock } from "@/components/ui";

/**
 * Legacy `/trend` entry — redirects cleanly into unified `/stock/[symbol]?tab=chart`
 * while preserving symbol, interval, period, and replay query parameters (B01 / E03).
 */
export default function LegacyTrendRedirectPage() {
  const router = useRouter();

  useEffect(() => {
    const sp = new URLSearchParams(typeof window !== "undefined" ? window.location.search : "");
    const rawSym = (sp.get("symbol") || "NVDA").trim().toUpperCase();
    const nextSp = new URLSearchParams();
    nextSp.set("tab", "chart");
    sp.forEach((v, k) => {
      if (k !== "symbol" && k !== "tab") nextSp.set(k, v);
    });
    router.replace(`/stock/${encodeURIComponent(rawSym)}?${nextSp.toString()}`);
  }, [router]);

  return (
    <div className="mx-auto max-w-3xl py-12">
      <LoadingBlock label="正在跳转至统一个股研究 · 走势视图…" rows={3} />
    </div>
  );
}
