import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "策略中心 · 四步检验、因子与组合回测",
  description: "四步策略研究工作流：真实成本回测、样本外与双倍成本抗压、独立虚拟盘观察与正式信号版本管理。",
};

export default function StrategyLayout({ children }: { children: React.ReactNode }) {
  return children;
}
