import type { Metadata } from "next";
import "@/styles/globals.css";
import { WorkbenchShell } from "@/components/WorkbenchShell";

export const metadata: Metadata = {
  title: "QuantPilot AI · 个人投资工作台",
  description: "集美港A跨市场动态、财经快讯影响分析、专业K线图表、证据链AI研报、策略回测与模拟交易于一体的个人投资工作台",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh-CN">
      <body className="flex min-h-screen flex-col bg-canvas font-sans text-ink">
        <a href="#main" className="skip-link">
          跳到主要内容
        </a>
        <WorkbenchShell>{children}</WorkbenchShell>
      </body>
    </html>
  );
}
