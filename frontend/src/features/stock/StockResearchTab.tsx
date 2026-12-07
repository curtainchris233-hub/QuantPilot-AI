"use client";

/**
 * 03 统一个股研究 · 研报页签
 *
 * 直接承载既有证据链 AI 研报工作台（`/api/research/{symbol}`）、公司公告与最新资讯，
 * 共享当前页面真实解析的标的代码（QPR-001），不再跳转到已合并的旧 `/predictions` 或 `/trend` 路由。
 */

import dynamic from "next/dynamic";
import { LoadingBlock } from "@/components/ui";
import type { StockDetail } from "./useStockDetail";

const AiResearchBriefView = dynamic(
  () => import("@/features/research/AiResearchBriefView").then((m) => m.AiResearchBriefView),
  { ssr: false, loading: () => <LoadingBlock label="正在加载 AI 证据链研报与资讯…" rows={5} /> },
);

export function StockResearchTab({ detail }: { detail: StockDetail }) {
  return (
    <div className="min-w-0 space-y-3">
      <AiResearchBriefView symbol={detail.symbol} embedded />
    </div>
  );
}
