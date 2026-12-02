import type { Metadata } from "next";
import "@/styles/globals.css";
import { WorkbenchShell } from "@/components/WorkbenchShell";

export const metadata: Metadata = {
  metadataBase: new URL(process.env.NEXT_PUBLIC_SITE_URL || "https://quantpilot-ai-kappa.vercel.app"),
  title: {
    default: "QuantPilot AI · 跨市场可追溯投研与量化策略验证工作台",
    template: "%s · QuantPilot AI",
  },
  description:
    "每个研究结论都能追溯到证据，每个量化策略先经样本外与成本压力验证再进入硬风控流程。覆盖美股、A股、港股与加密资产。",
  openGraph: {
    type: "website",
    locale: "zh_CN",
    siteName: "QuantPilot AI",
    title: "QuantPilot AI · 跨市场可追溯投研与量化策略验证工作台",
    description:
      "证据链研报、多周期缠论结构、校准概率预测、12阶策略验真与硬风控模拟执行工作台。",
  },
  twitter: {
    card: "summary_large_image",
    title: "QuantPilot AI · 跨市场可追溯投研与量化策略验证工作台",
    description:
      "每个研究结论都能追溯到证据，每个策略先验证再进入风控流程。",
  },
};

const FLASH_FREE_PREFS_SCRIPT = `(function(){try{var root=document.documentElement;var t=localStorage.getItem("qp.theme");var d=t==="dark"?"dark":"light";root.dataset.theme=d;root.classList.toggle("dark",d==="dark");var c=localStorage.getItem("qp.glacierClarity");if(c==="crisp"){root.setAttribute("data-clarity","crisp");}else{root.removeAttribute("data-clarity");}var p=localStorage.getItem("qp.privacyMask");root.dataset.privacy=(p==="1"||p==="true")?"masked":"visible";var mc=localStorage.getItem("qp.marketColors");root.dataset.marketColors=mc==="us"?"us":"cn";}catch(e){}})();`;

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="zh-CN" suppressHydrationWarning>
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
