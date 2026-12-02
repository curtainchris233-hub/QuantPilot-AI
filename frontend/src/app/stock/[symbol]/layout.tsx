import type { Metadata } from "next";

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL || "https://quantpilot-ai-rust.vercel.app";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ symbol: string }>;
}): Promise<Metadata> {
  const { symbol: rawSymbol } = await params;
  const symbol = decodeURIComponent(rawSymbol || "").trim().toUpperCase() || "NVDA";
  const canonicalPath = `/stock/${encodeURIComponent(symbol)}`;

  return {
    title: `${symbol} 行情、K 线与综合体检`,
    description: `查看 ${symbol} 实时/收盘行情、多周期 K 线支撑压力位、三维综合评分、资金流透视与交易计划，全部基于真实数据可核验计算。`,
    alternates: {
      canonical: canonicalPath,
    },
    openGraph: {
      type: "article",
      url: `${SITE_URL}${canonicalPath}`,
      title: `${symbol} 综合行情与深度分析 · QuantPilot AI`,
      description: `跨市场真实行情与多维量化体检：${symbol} 的 K 线走势、财务快照与风险评估。`,
    },
  };
}

export default function StockSymbolLayout({ children }: { children: React.ReactNode }) {
  return children;
}
