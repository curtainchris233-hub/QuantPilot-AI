import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "自动影子盘 · 多策略虚拟跟单与风控中心",
  description: "默认使用虚拟资金自动模拟下单、跟踪策略排行与组合风控压测，真实资金券商通道默认关闭锁定。",
  robots: { index: false, follow: false },
};

export default function TradingLayout({ children }: { children: React.ReactNode }) {
  return children;
}
