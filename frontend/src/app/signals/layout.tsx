import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "信号中心 · 今日买卖机会、实战早晚报与胜率账本",
  description: "自动影子盘买卖机会提醒、每日 08:00 实战早晚报、盘中异动监控与历史胜率账本。",
};

export default function SignalsLayout({ children }: { children: React.ReactNode }) {
  return children;
}
