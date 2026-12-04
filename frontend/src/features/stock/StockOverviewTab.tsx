"use client";

/**
 * 07 个股详情 · 概览页签（对应 approved/reference/07-stock-detail.png 整页）
 *
 * 左约 63%：K线行情 → 关键基本面 + 季度营业收入 → 公司最新动态
 * 右约 37%：综合评分 → 近期策略信号 → 财报与风险（下一次财报 + 相关风险提示）
 *
 * 六个必需区域（pages.json id=07）分别标在各自根节点上：标的行情（顶部卡）、K线行情、关键基本面、
 * 综合评分、近期策略信号、财报与风险。
 */

import type { StockDetail } from "./useStockDetail";
import type { StockTab } from "./StockHeader";
import { StockChartCard } from "./StockChartCard";
import { StockFundamentalsCard, StockQuarterlyRevenueCard } from "./StockFundamentalsCards";
import { StockNewsCard } from "./StockNewsCard";
import { StockScoreCard } from "./StockScoreCard";
import { StockSignalsCard } from "./StockSignalsCard";
import { StockEarningsRiskRegion } from "./StockRiskCards";

export function StockOverviewTab({
  detail,
  onTabChange,
}: {
  detail: StockDetail;
  onTabChange: (next: StockTab) => void;
}) {
  const signals = detail.signals.data;

  return (
    <div className="grid min-w-0 grid-cols-1 gap-3 xl:grid-cols-[63fr_37fr] xl:items-start">
      <div className="min-w-0 space-y-3">
        <StockChartCard detail={detail} />
        <div className="grid min-w-0 grid-cols-1 gap-3 md:grid-cols-2">
          <StockFundamentalsCard fundamentals={detail.fundamentals.data} />
          <StockQuarterlyRevenueCard
            fundamentals={detail.fundamentals.data}
            unavailableReason={detail.fundamentals.reason}
          />
        </div>
        <StockNewsCard
          symbol={detail.symbol}
          news={detail.news.data}
          loading={detail.news.loading}
          error={detail.news.error}
          onMore={() => onTabChange("research")}
        />
      </div>

      <div className="min-w-0 space-y-3">
        <StockScoreCard
          score={detail.score.data}
          loading={detail.score.loading}
          error={detail.score.error}
          unavailable={detail.score.unavailable}
          onOpenDetail={() => onTabChange("finance")}
        />
        <StockSignalsCard
          symbol={detail.symbol}
          items={signals?.items ?? []}
          loading={detail.signals.loading}
          error={detail.signals.error}
          formalCount={signals?.formalCount ?? 0}
          researchCount={signals?.researchCount ?? 0}
        />
        <StockEarningsRiskRegion
          score={detail.score.data}
          fundamentals={detail.fundamentals.data}
          guards={detail.guards}
          currency={detail.currency}
        />
      </div>
    </div>
  );
}
