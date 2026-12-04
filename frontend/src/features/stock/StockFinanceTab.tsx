"use client";

/** 07 个股详情 · 财务数据页签：财务快照全字段 + 关键基本面 + 评分口径与投资价值分项。 */

import type { StockDetail } from "./useStockDetail";
import { StockFinanceSnapshotCard, StockFundamentalsCard, StockQuarterlyRevenueCard } from "./StockFundamentalsCards";
import { StockScoreBreakdownCard, StockScoreProvenanceCard } from "./StockScoreDetail";

export function StockFinanceTab({ detail }: { detail: StockDetail }) {
  return (
    <div className="min-w-0 space-y-3">
      <div className="grid min-w-0 grid-cols-1 gap-3 md:grid-cols-2">
        <StockFundamentalsCard fundamentals={detail.fundamentals.data} />
        <StockQuarterlyRevenueCard
          fundamentals={detail.fundamentals.data}
          unavailableReason={detail.fundamentals.reason}
        />
      </div>
      <StockFinanceSnapshotCard fundamentals={detail.fundamentals.data} />
      <div className="grid min-w-0 grid-cols-1 gap-3 xl:grid-cols-2 xl:items-start">
        <StockScoreProvenanceCard score={detail.score.data} />
        <StockScoreBreakdownCard
          score={detail.score.data}
          dimensions={["investment"]}
          title="投资价值分项明细"
          description="投资价值分的因子构成；缺失项按后端口径处理，不补造数值。"
        />
      </div>
    </div>
  );
}
