"use client";

/**
 * 07 个股详情 · 研报与资讯页签
 *
 * 复用既有 `NewsFeedPanel`（`/api/intelligence/news`）与 `CompanyIntelligencePanel`
 * （`/api/intelligence/company-events`、`industry-kpis`、`short-otc`），不另建新闻数据源。
 */

import { BookOpenText, TrendingUp } from "lucide-react";
import Link from "next/link";
import { NewsFeedPanel } from "@/components/NewsFeedPanel";
import { CompanyIntelligencePanel } from "@/components/CompanyIntelligencePanel";
import { Card, CardHeader } from "@/components/ui";
import type { StockDetail } from "./useStockDetail";

export function StockResearchTab({ detail }: { detail: StockDetail }) {
  const { symbol } = detail;
  return (
    <div className="min-w-0 space-y-3">
      <Card className="min-w-0">
        <CardHeader
          className="!px-3.5 !pb-2 !pt-3"
          title="研报与资讯"
          description="与「研报与资讯」页签外的新闻、公告同源：新闻来自公开财经来源，公告优先 SEC EDGAR 等官方入口。"
          aside={
            <div className="flex flex-wrap items-center gap-1.5">
              <Link
                href={`/predictions?view=report&symbol=${encodeURIComponent(symbol)}`}
                className="inline-flex items-center gap-1 rounded-control border border-line px-2 py-1 text-micro font-medium text-accentStrong hover:bg-panelAlt focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
              >
                <BookOpenText className="h-3.5 w-3.5" aria-hidden />
                证据链 AI 研报
              </Link>
              <Link
                href={`/trend?symbol=${encodeURIComponent(symbol)}`}
                className="inline-flex items-center gap-1 rounded-control border border-line px-2 py-1 text-micro font-medium text-accentStrong hover:bg-panelAlt focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus"
              >
                <TrendingUp className="h-3.5 w-3.5" aria-hidden />
                去 K 线趋势
              </Link>
            </div>
          }
        />
      </Card>

      <NewsFeedPanel symbol={symbol} title={`${symbol} 最新市场动态与事件影响分析`} limit={12} />
      <CompanyIntelligencePanel symbol={symbol} />
    </div>
  );
}
