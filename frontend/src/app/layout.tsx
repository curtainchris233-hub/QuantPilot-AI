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
        {/* NavBar renders the desktop icon rail (md+, fixed) or the mobile top bar (< md) */}
        <NavBar />
        {/*
          The rail is `fixed`, so it is out of flow and never squeezes this column;
          `md:pl-16` reserves its 64px instead. Centering happens on the *inner* wrapper
          (inside the already-padded <main>), never on <main> itself: `mx-auto` on <main>
          would center it in the full body width and then the rail offset would push the
          content block visually right of centre.
        */}
        <div className="flex min-w-0 flex-1 flex-col md:pl-16">
          <main id="main" className="w-full flex-1 px-4 py-4 md:px-5 md:py-5">
            <div className="mx-auto w-full max-w-[1600px]">{children}</div>
          </main>
          <FooterNote />
        </div>
      </body>
    </html>
  );
}
