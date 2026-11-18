import type { Metadata } from "next";
import "@/styles/globals.css";
import Navbar from "@/components/Navbar";

export const metadata: Metadata = {
  title: "QuantPilot AI · 智能投研与量化投资平台",
  description: "集成 AI 投研、多因子评分、策略回测、风险管理与交易闭环的专业级系统",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh-CN" className="dark">
      <body className="min-h-screen bg-background text-slate-100 flex flex-col font-sans">
        <Navbar />
        <main className="flex-1 max-w-7xl w-full mx-auto p-4 md:p-6">
          {children}
        </main>
        <footer className="border-t border-borderDark/60 bg-surface/50 py-4 text-center text-xs text-slate-500 font-mono">
          QuantPilot AI v2.1 · 决策闭环: 市场数据 → 三维评分 → 策略回测 → 风险管理 → 交易执行 → 自动复盘
        </footer>
      </body>
    </html>
  );
}
