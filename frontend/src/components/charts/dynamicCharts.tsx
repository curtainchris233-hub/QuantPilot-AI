"use client";

import dynamic from "next/dynamic";
import { Card, LoadingBlock } from "@/components/ui";

function ChartSkeleton({ label, heightClass = "min-h-[360px]" }: { label: string; heightClass?: string }) {
  return (
    <Card className={heightClass}>
      <LoadingBlock label={label} rows={5} />
    </Card>
  );
}

/**
 * Code-split chart & heavy visualization wrappers (`ssr: false`).
 * Keeps `lightweight-charts` and `recharts` out of route First Load JS bundles
 * while preserving fixed-height Glacier skeletons to guarantee zero layout shift (CLS = 0).
 */

export const DynamicChanlunChart = dynamic(
  () => import("@/components/ChanlunChart").then((m) => m.ChanlunChart),
  {
    ssr: false,
    loading: () => <ChartSkeleton label="正在加载交互 K 线与缠论结构图表…" heightClass="min-h-[520px]" />,
  },
);

export const DynamicCandlestickChart = dynamic(
  () => import("@/components/CandlestickChart").then((m) => m.CandlestickChart),
  {
    ssr: false,
    loading: () => <ChartSkeleton label="正在加载交互 K 线图…" heightClass="min-h-[400px]" />,
  },
);

export const DynamicOrderflowLensCard = dynamic(
  () => import("@/components/OrderflowLensCard").then((m) => m.OrderflowLensCard),
  {
    ssr: false,
    loading: () => <ChartSkeleton label="正在加载资金流透镜与量价剖面…" heightClass="min-h-[460px]" />,
  },
);

export const DynamicBacktestEquityChart = dynamic(
  () => import("@/components/BacktestEquityChart").then((m) => m.BacktestEquityChart),
  {
    ssr: false,
    loading: () => <ChartSkeleton label="正在加载策略净值与回撤曲线…" heightClass="min-h-[340px]" />,
  },
);

export const DynamicSpacetimeProjectionChart = dynamic(
  () => import("@/components/SpacetimeProjectionChart").then((m) => m.SpacetimeProjectionChart),
  {
    ssr: false,
    loading: () => <ChartSkeleton label="正在加载未来 15 日历史相似情景走廊…" heightClass="min-h-[320px]" />,
  },
);

export const DynamicScoreBreakdownChart = dynamic(
  () => import("@/components/ScoreBreakdownChart").then((m) => m.ScoreBreakdownChart),
  {
    ssr: false,
    loading: () => <ChartSkeleton label="正在加载多维评分构成图…" heightClass="min-h-[240px]" />,
  },
);

export const DynamicPortfolioPerformanceCard = dynamic(
  () => import("@/components/PortfolioPerformanceCard").then((m) => m.PortfolioPerformanceCard),
  {
    ssr: false,
    loading: () => <ChartSkeleton label="正在加载组合收益与净值曲线…" heightClass="min-h-[320px]" />,
  },
);
