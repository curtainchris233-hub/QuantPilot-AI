import type { Bar, PulseCard } from "@/lib/api";
import { fmtMoney, fmtNumber, type PillTone } from "@/components/ui";

export type LoadState<T> =
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "error"; error: string; code?: string };

export type OverviewMarketTab = "us" | "hk" | "cn" | "crypto" | "macro";
export type OppFilterTab = "all" | "l2" | "l3" | "watch";
export type RefreshRhythm = 0 | 60 | 300;

export const SPARK_POINTS = 30;

export const QUALITY_META: Record<string, { short: string; tone: PillTone; hint: string }> = {
  REALTIME: { short: "实时", tone: "positive", hint: "行情源标记为实时" },
  DELAYED: { short: "延迟", tone: "caution", hint: "行情有延迟，非盘中实时价" },
  EOD: { short: "收盘", tone: "neutral", hint: "日终已结算收盘行情" },
  STALE: { short: "缓存", tone: "caution", hint: "本地缓存行情" },
  DEFERRED: { short: "按需", tone: "neutral", hint: "切到对应分组或搜索后按需拉取最新报价" },
  UNAVAILABLE: { short: "不可用", tone: "negative", hint: "行情源暂不可用" },
};

export function qualityMeta(status?: string | null) {
  return (
    (status ? QUALITY_META[status] : undefined) || {
      short: "未标注",
      tone: "neutral" as PillTone,
      hint: "后端未返回行情质量标记",
    }
  );
}

export function normSymbol(raw?: string | null): string {
  return (raw || "").trim().toUpperCase();
}

export function closeSeries(bars: Bar[], limit = SPARK_POINTS): (number | null)[] {
  return bars
    .slice(-limit)
    .map((b) => (b && typeof b.close === "number" && Number.isFinite(b.close) ? b.close : null));
}

export function realPointCount(series: (number | null)[]): number {
  return series.reduce<number>((n, v) => (v === null ? n : n + 1), 0);
}

export function usablePrice(
  q?: { price?: number | null; quality_status?: string | null } | null,
): number | null {
  if (!q || q.quality_status === "UNAVAILABLE") return null;
  if (typeof q.price !== "number" || !Number.isFinite(q.price) || q.price <= 0) return null;
  return q.price;
}

export function formatPulsePrice(card: PulseCard): string {
  if (card.price === null || card.quality_status === "UNAVAILABLE") return "不可用";
  if (card.unit === "YIELD") return `${fmtNumber(card.price, 2)}%`;
  if (card.unit === "INDEX") return fmtNumber(card.price, 2);
  return fmtMoney(card.price, 2, card.currency);
}

export function scoreBadgeTone(score?: number | null): PillTone {
  if (score === null || score === undefined) return "neutral";
  if (score >= 75) return "positive";
  if (score >= 55) return "accent";
  if (score >= 40) return "caution";
  return "negative";
}

export function signalLevelMeta(level?: string): { text: string; tone: PillTone } {
  if (level === "L1") return { text: "L1 风险退出", tone: "negative" };
  if (level === "L2") return { text: "L2 待复核", tone: "caution" };
  return { text: "L3 观察", tone: "accent" };
}
