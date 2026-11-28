import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "信号中心 · 三级风险/机会提醒与投研日报",
  description: "L1 风险退出、L2 待人工复核计划、L3 观察跟踪、Brier 概率校准与每日投研日报归档。",
};

export default function SignalsLayout({ children }: { children: React.ReactNode }) {
  return children;
}
