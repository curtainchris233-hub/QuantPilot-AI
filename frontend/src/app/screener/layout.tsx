import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "选股雷达 · 跨市场多因子与主题池扫描",
  description: "覆盖美股、A股、港股与加密资产的投资价值、交易时机与风险独立评价及主题池筛选。",
};

export default function ScreenerLayout({ children }: { children: React.ReactNode }) {
  return children;
}
