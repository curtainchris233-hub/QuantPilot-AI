import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "投研分析 · 五维量化体检、AI 研报与走势情景",
  description: "融合五维个股量化体检、近 2 年次日开盘价信号胜率验证、AI 证据链研报与 5 年历史概率情景参考。",
};

export default function PredictionsLayout({ children }: { children: React.ReactNode }) {
  return children;
}
