import type { Metadata } from "next";
import { Inter } from "next/font/google";
import "@/styles/globals.css";
import { WorkbenchShell } from "@/components/WorkbenchShell";

const inter = Inter({
  subsets: ["latin"],
  weight: ["400", "500", "600", "700"],
  variable: "--font-inter",
  display: "swap",
});

export const metadata: Metadata = {
  title: "QuantPilot AI · 跨市场 AI 智能投研与量化交易工作台",
  description:
    "集美港A股与加密跨市场脉搏、缠论K线趋势工作台、证据链AI研报、零未来函数策略回测与生产级硬风控自动交易于一体的AI金融终端",
};

const FLASH_FREE_PREFS_SCRIPT = `(function(){try{var t=localStorage.getItem("qp.theme");var d=t==="dark"?"dark":"light";document.documentElement.dataset.theme=d;if(d==="dark")document.documentElement.classList.add("dark");var p=localStorage.getItem("qp.privacyMask");document.documentElement.dataset.privacy=(p==="1"||p==="true")?"masked":"visible";}catch(e){}})();`;

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh-CN" className={inter.variable} suppressHydrationWarning>
      <head>
        <script dangerouslySetInnerHTML={{ __html: FLASH_FREE_PREFS_SCRIPT }} />
      </head>
      <body className="flex min-h-screen flex-col font-sans text-ink">
        <a href="#main" className="skip-link">
          跳到主要内容
        </a>
        <WorkbenchShell>{children}</WorkbenchShell>
      </body>
    </html>
  );
}
