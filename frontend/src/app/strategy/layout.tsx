import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "策略中心 · 回测与六阶晋级验真",
  description: "零未来函数单标回测、独立样本外检验、参数稳健性、蒙特卡洛压力测试与 12 阶策略验真。",
};

export default function StrategyLayout({ children }: { children: React.ReactNode }) {
  return children;
}
