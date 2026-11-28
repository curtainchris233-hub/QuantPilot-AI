import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "AI 预测 · 样本外校准概率与情景区间",
  description: "基于严格样本外校准检验的三重屏障事件概率、情景价格区间与模型质量门槛评估。",
};

export default function PredictionsLayout({ children }: { children: React.ReactNode }) {
  return children;
}
