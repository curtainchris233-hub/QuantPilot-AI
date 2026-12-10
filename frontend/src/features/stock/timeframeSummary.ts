/**
 * 个股页「多周期分析」展示纯函数（ST-02）。
 * 规则：不可用周期只显示原因，不补数字；可用周期才展示收盘/RSI/ATR 与闭合时间。
 */

import type { TrendTimeframeItem } from "@/lib/api";
import type { ChartTab } from "./StockChartCard";

export function chartTabForInterval(interval: string): ChartTab | null {
  const value = String(interval || "").trim().toLowerCase();
  if (value === "1d") return "day";
  if (value === "4h" || value === "240m") return "4h";
  if (value === "1h" || value === "60m") return "1h";
  if (value === "1w" || value === "1wk") return "week";
  if (value === "1mo") return "month";
  return null;
}

export function trendPillTone(state?: string | null): "positive" | "negative" | "neutral" | "accent" {
  const value = String(state || "").trim().toUpperCase();
  if (value === "BULL") return "positive";
  if (value === "BEAR") return "negative";
  if (value === "RANGE") return "neutral";
  return "neutral";
}

function numText(value: unknown, digits: number): string {
  return typeof value === "number" && Number.isFinite(value) ? value.toFixed(digits) : "—";
}

/** 主行：可用周期给「收盘 · RSI14 · ATR14%」，不可用给原因。 */
export function timeframePrimaryText(item: TrendTimeframeItem): string {
  if (!item.available) {
    return String(item.reason_zh || "").trim() || "该周期当前不可用";
  }
  const close = numText(item.close, 2);
  const rsi = numText(item.momentum?.rsi14, 1);
  const atrPct = numText(item.volatility?.atr14_pct, 2);
  return `收盘 ${close} · RSI14 ${rsi} · ATR14 ${atrPct}%`;
}

/** 次行：可用周期给闭合时间与样本数；不可用只给样本数（如果有），不编时间。 */
export function timeframeSecondaryText(item: TrendTimeframeItem): string {
  const bars = Number.isFinite(item.bars_count) ? `${item.bars_count} 根` : "样本数未知";
  if (!item.available) {
    return item.bars_count > 0 ? `已取到 ${bars}，不足以形成结论` : "未取到已闭合 K 线";
  }
  const last = String(item.last_closed_at || "").trim();
  return last ? `闭合至 ${last} · 样本 ${bars}` : `闭合时间未提供 · 样本 ${bars}`;
}

export function timeframeTrendLabel(item: TrendTimeframeItem): string {
  if (!item.available) return "不可用";
  return String(item.trend?.label_zh || "").trim() || "趋势未就绪";
}
