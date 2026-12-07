"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { LoadingBlock } from "@/components/ui";

/**
 * Legacy `/research` entry — redirects cleanly into unified `/stock/[symbol]?tab=report` (B01 / E03).
 */
export default function LegacyResearchRedirectPage() {
  const router = useRouter();

  useEffect(() => {
    const sp = new URLSearchParams(typeof window !== "undefined" ? window.location.search : "");
    const rawSym = (sp.get("symbol") || "NVDA").trim().toUpperCase();
    const nextSp = new URLSearchParams();
    nextSp.set("tab", "report");
    sp.forEach((v, k) => {
      if (k !== "symbol" && k !== "view" && k !== "tab") nextSp.set(k, v);
    });
    router.replace(`/stock/${encodeURIComponent(rawSym)}?${nextSp.toString()}`);
  }, [router]);

  return (
    <div className="mx-auto max-w-3xl py-12">
      <LoadingBlock label="正在跳转至统一个股研究 · 研报视图…" rows={3} />
    </div>
  );
}
