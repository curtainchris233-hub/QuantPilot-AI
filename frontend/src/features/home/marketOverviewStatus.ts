import type { PillTone } from "@/components/ui";

export type MarketOverviewQuote = {
  quality_status?: string | null;
  source?: string | null;
} | null;

export type MarketOverviewBadge = {
  label: string;
  tone: PillTone;
};

export function marketOverviewBadge(
  quotes: MarketOverviewQuote[],
  loading: boolean,
  error: string | null,
): MarketOverviewBadge {
  if (loading) return { label: "行情加载中", tone: "neutral" };

  const usable = quotes.filter((quote): quote is Exclude<MarketOverviewQuote, null> => Boolean(quote));
  if (usable.length === 0) return { label: "行情不可用", tone: "caution" };

  const sources = new Set(usable.map((quote) => String(quote.source || "").toUpperCase()));
  const qualities = new Set(usable.map((quote) => String(quote.quality_status || "").toUpperCase()));
  if (
    qualities.has("SAMPLE") ||
    sources.has("SAMPLE") ||
    sources.has("FIXTURE") ||
    [...sources].some((source) => source.startsWith("FIXTURE_"))
  ) {
    return { label: "示例数据", tone: "neutral" };
  }

  if (error) return { label: "部分行情不可用", tone: "caution" };
  const hasRealtime = qualities.has("REALTIME");
  const hasNonRealtime = [...qualities].some((quality) => quality !== "REALTIME");
  if (hasRealtime && hasNonRealtime) {
    return { label: "部分实时/部分延迟", tone: "caution" };
  }
  if (hasRealtime) return { label: "含实时行情", tone: "positive" };
  if (qualities.has("DELAYED")) return { label: "延迟行情", tone: "caution" };
  if (qualities.has("EOD")) return { label: "收盘快照", tone: "neutral" };
  if (qualities.has("STALE")) return { label: "历史快照", tone: "caution" };
  return { label: "行情未标注", tone: "neutral" };
}
