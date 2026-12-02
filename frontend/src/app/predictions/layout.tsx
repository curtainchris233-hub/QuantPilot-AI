import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "量化分析与 AI 推演 · 实战体检 · 一键影子盘 · 5Y 校准概率",
  description: "融合六维实战量化体检、2 年 NEXT_OPEN 信号胜率回测、一键策略落地自动影子虚拟盘，以及 5Y 样本外校准概率与 15 日时空情景区间。",
};

export default function PredictionsLayout({ children }: { children: React.ReactNode }) {
  return children;
}
