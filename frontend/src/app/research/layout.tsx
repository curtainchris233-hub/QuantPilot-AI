import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "AI 研报 · 三分钟结论与可追溯证据链",
  description: "一句话核心研究判断、机会依据、风险清单、证伪条件与 E1–E6 可定位原始证据链。",
};

export default function ResearchLayout({ children }: { children: React.ReactNode }) {
  return children;
}
