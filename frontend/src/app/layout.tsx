import type { Metadata } from "next";
import { headers } from "next/headers";
import "@/styles/globals.css";
import { WorkbenchShell } from "@/components/WorkbenchShell";

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL || "https://quantpilot-ai-rust.vercel.app";

export const metadata: Metadata = {
  metadataBase: new URL(SITE_URL),
  title: {
    default: "QuantPilot AI · 跨市场可追溯投研与量化策略验证工作台",
    template: "%s · QuantPilot AI",
  },
  description:
    "每个研究结论都能追溯到真实行情与财报证据，每个量化策略先经样本外与成本压力验证再进入模拟交易（影子盘）与硬风控流程。覆盖美股、港股、A 股与加密现货。",
  alternates: {
    canonical: "/",
  },
  openGraph: {
    type: "website",
    locale: "zh_CN",
    url: SITE_URL,
    siteName: "QuantPilot AI",
    title: "QuantPilot AI · 跨市场可追溯投研与量化策略验证工作台",
    description:
      "证据链研报、多周期 K 线走势结构、五维量化体检、真实规则回测与硬风控模拟交易（影子盘）工作台。",
  },
  twitter: {
    card: "summary_large_image",
    title: "QuantPilot AI · 跨市场可追溯投研与量化策略验证工作台",
    description:
      "每个研究结论都能追溯到证据，每个策略先验证再进入风控流程。",
  },
};

const STRUCTURED_DATA_JSON_LD = JSON.stringify({
  "@context": "https://schema.org",
  "@graph": [
    {
      "@type": "WebSite",
      name: "QuantPilot AI",
      url: SITE_URL,
      inLanguage: "zh-CN",
      description:
        "面向个人投资研究者与策略开发者的多市场（美股/港股/A 股/加密现货）AI 投研与量化策略验证工作台。",
    },
    {
      "@type": "SoftwareApplication",
      name: "QuantPilot AI",
      applicationCategory: "FinanceApplication",
      operatingSystem: "Web",
      url: SITE_URL,
      offers: {
        "@type": "Offer",
        price: "0",
        priceCurrency: "USD",
      },
      description:
        "覆盖看盘、选股雷达、K 线趋势、五维量化体检、AI 证据链研报、历史回测与自动模拟交易（影子盘）验证的开源量化研究工作台。",
    },
  ],
});

const FLASH_FREE_PREFS_SCRIPT = `(function(){try{var root=document.documentElement;var t=localStorage.getItem("qp.theme");var d=t==="dark"?"dark":"light";root.dataset.theme=d;root.classList.toggle("dark",d==="dark");var c=localStorage.getItem("qp.glacierClarity");if(c==="crisp"){root.setAttribute("data-clarity","crisp");}else{root.removeAttribute("data-clarity");}var p=localStorage.getItem("qp.privacyMask");root.dataset.privacy=(p==="1"||p==="true")?"masked":"visible";var mc=localStorage.getItem("qp.marketColors");root.dataset.marketColors=mc==="cn"?"cn":"us";}catch(e){}})();`;

export default async function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  const hdrs = await headers();
  const nonce = hdrs.get("x-nonce") || undefined;

  return (
    <html lang="zh-CN" suppressHydrationWarning>
      <head>
        <script
          nonce={nonce}
          suppressHydrationWarning
          dangerouslySetInnerHTML={{ __html: FLASH_FREE_PREFS_SCRIPT }}
        />
        <script
          nonce={nonce}
          type="application/ld+json"
          suppressHydrationWarning
          dangerouslySetInnerHTML={{ __html: STRUCTURED_DATA_JSON_LD }}
        />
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
