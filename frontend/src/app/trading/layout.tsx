import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "自动交易与硬风控中心",
  description: "模拟盘、组合相关性压测、分策略实盘授权与多级硬风控执行中心。",
  robots: { index: false, follow: false },
};

export default function TradingLayout({ children }: { children: React.ReactNode }) {
  return children;
}
