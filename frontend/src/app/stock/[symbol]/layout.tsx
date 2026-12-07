import type { Metadata } from "next";

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL || "https://quantpilot-web.871238480.workers.dev";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ symbol: string }>;
}): Promise<Metadata> {
  const { symbol: rawSymbol } = await params;
  const symbol = decodeURIComponent(rawSymbol || "").trim().toUpperCase();
  const canonicalPath = symbol ? `/stock/${encodeURIComponent(symbol)}` : "/screener";
  const label = symbol || "个股研究";

  return {
    title: `${label} 个股研究 · QuantPilot AI`,
    description: `查看 ${label} 真实行情、多周期（1h/4h/日/周/月）K线结构、量化分析、财务与研报信号。`,
    alternates: {
      canonical: canonicalPath,
    },
    openGraph: {
      type: "article",
      url: `${SITE_URL}${canonicalPath}`,
      title: `${label} 个股研究 · QuantPilot AI`,
      description: `跨市场真实行情与多周期个股研究：${label} 的走势结构、量化因子、财务与历史信号。`,
    },
  };
}

export default function StockSymbolLayout({ children }: { children: React.ReactNode }) {
  return children;
}
