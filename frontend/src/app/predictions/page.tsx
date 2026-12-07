"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { LoadingBlock } from "@/components/ui";

/**
 * Legacy `/predictions` entry — redirects cleanly into unified `/stock/[symbol]?tab=quant|report`
 * or `/strategy?tab=advanced` when no symbol is specified for 5Y research (B01 / E03).
 */
export default function LegacyPredictionsRedirectPage() {
  const router = useRouter();

  useEffect(() => {
    const sp = new URLSearchParams(typeof window !== "undefined" ? window.location.search : "");
    const rawSym = (sp.get("symbol") || "").trim().toUpperCase();
    const view = (sp.get("view") || "").trim().toLowerCase();
    const tabParam = (sp.get("tab") || "").trim().toLowerCase();

    if (tabParam === "ml_5y" && !rawSym) {
      router.replace("/strategy?tab=advanced");
      return;
    }
    const sym = rawSym || "NVDA";
    const targetTab = view === "report" || tabParam === "ml_5y" ? "report" : "quant";
    const nextSp = new URLSearchParams();
    nextSp.set("tab", targetTab);
    if (tabParam === "ml_5y") nextSp.set("section", "prob5y");
    router.replace(`/stock/${encodeURIComponent(sym)}?${nextSp.toString()}`);
  }, [router]);

  return (
    <div className="mx-auto max-w-3xl py-12">
      <LoadingBlock label="正在跳转至统一个股研究视图…" rows={3} />
    </div>
  );
}
