"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import { LoadingBlock } from "@/components/ui";

/**
 * Legacy `/predictions` entry — redirects cleanly into unified `/stock/[symbol]?tab=quant|report`.
 *
 * 「5 年概率与情景」(`tab=ml_5y`) 的 Ml5YearWorkbenchPanel 目前没有挂载点，
 * 旧实现把它重定向成 `?tab=report&section=prob5y`，而 /stock 既不认 section 也不是 5Y 视图，
 * 用户会以为进了概率情景页、其实落在 AI 研报页。现在明确落到真实存在的「五维量化体检」。
 */
export default function LegacyPredictionsRedirectPage() {
  const router = useRouter();

  useEffect(() => {
    const sp = new URLSearchParams(typeof window !== "undefined" ? window.location.search : "");
    const rawSym = (sp.get("symbol") || "").trim().toUpperCase();
    const view = (sp.get("view") || "").trim().toLowerCase();
    const tabParam = (sp.get("tab") || "").trim().toLowerCase();

    if (tabParam === "ml_5y") {
      const symMl = rawSym || "NVDA";
      router.replace(`/stock/${encodeURIComponent(symMl)}?tab=quant`);
      return;
    }
    const sym = rawSym || "NVDA";
    const targetTab = view === "report" ? "report" : "quant";
    router.replace(`/stock/${encodeURIComponent(sym)}?tab=${targetTab}`);
  }, [router]);

  return (
    <div className="mx-auto max-w-3xl py-12">
      <LoadingBlock label="正在跳转至统一个股研究视图…" rows={3} />
    </div>
  );
}
