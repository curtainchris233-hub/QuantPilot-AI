import type { Metadata } from "next";
import "@/styles/globals.css";
import { FooterNote, NavBar } from "@/components/Navbar";

export const metadata: Metadata = {
  title: "QuantPilot AI · 每日投研工作台",
  description: "集行情、筛选、个股研究、策略回测、风险提醒与模拟交易于一体的个人投研工作台",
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
        <NavBar />
        <main id="main" className="mx-auto w-full max-w-7xl flex-1 px-4 py-5 md:px-6 md:py-7">
          {children}
        </main>
        <FooterNote />
      </body>
    </html>
  );
}
