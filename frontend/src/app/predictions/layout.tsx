import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "量化分析 · 六维体检、信号胜率与走势情景",
  description: "融合六维个股量化体检、近 2 年次日开盘价信号胜率验证、一键投入自动影子盘，以及历史概率模型与 15 日走势情景参考。",
};

export default function PredictionsLayout({ children }: { children: React.ReactNode }) {
  return children;
}
