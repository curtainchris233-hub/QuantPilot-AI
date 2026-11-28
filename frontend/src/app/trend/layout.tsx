import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "K 线趋势 · 缠论结构与历史回放工作台",
  description: "多周期缠论笔段中枢识别、1B/2B/3B 买卖点历史统计验证与逐 K 线无未来函数回放。",
};

export default function TrendLayout({ children }: { children: React.ReactNode }) {
  return children;
}
