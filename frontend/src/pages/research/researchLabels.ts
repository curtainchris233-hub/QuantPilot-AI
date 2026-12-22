import type { SegmentedOption } from "@/components/SegmentedControl";
import type { V2ResonanceCell } from "@/lib/apiV2";
import type { ResearchTimeframe } from "@/lib/ReplayBarrierContext";

export type InspectorTabId = "regime" | "financials" | "ai" | "plan";

export const TF_OPTIONS: ReadonlyArray<SegmentedOption<ResearchTimeframe>> = [
  { value: "15m", label: "15m" },
  { value: "1h", label: "1h" },
  { value: "4h", label: "4h" },
  { value: "1d", label: "1d" },
  { value: "1w", label: "1w" },
];

export const INSPECTOR_TABS: ReadonlyArray<SegmentedOption<InspectorTabId>> = [
  { value: "regime", label: "概览" },
  { value: "financials", label: "财务" },
  { value: "ai", label: "AI" },
  { value: "plan", label: "计划" },
];

export function currencySymbolFor(currency: string | null | undefined, symbol: string): string {
  const c = (currency || "").toUpperCase();
  if (c === "CNY" || c === "RMB" || symbol.endsWith(".SH") || symbol.endsWith(".SZ")) return "¥";
  if (c === "HKD" || symbol.endsWith(".HK")) return "HK$";
  return "$";
}

export function fmtPrice(val: number | null | undefined, cur: string): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return "—";
  const abs = Math.abs(val);
  const s =
    abs >= 1000
      ? val.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
      : val.toFixed(2);
  return `${cur}${s}`;
}

export function fmtPct(val: number | null | undefined): string {
  if (typeof val !== "number" || !Number.isFinite(val)) return "—";
  return `${val > 0 ? "+" : ""}${val.toFixed(2)}%`;
}

export function fmtUtcShort(iso: string | null | undefined): string {
  if (!iso) return "—";
  return `${iso.slice(0, 16).replace("T", " ")} UTC`;
}

export function regimeTrendZh(trend: string | undefined): string {
  switch ((trend || "").toUpperCase()) {
    case "UPTREND":
      return "上升趋势";
    case "DOWNTREND":
      return "下行趋势";
    case "RANGE":
      return "区间震荡";
    case "INSUFFICIENT_WARMUP":
      return "预热样本不足";
    default:
      return "本地未同步";
  }
}

export function regimeVolZh(vol: string | undefined): string {
  switch ((vol || "").toUpperCase()) {
    case "LOW_VOL":
      return "低波动";
    case "NORMAL_VOL":
      return "常态波动";
    case "HIGH_VOL":
      return "高波动";
    case "INSUFFICIENT_WARMUP":
      return "波动率预热期";
    default:
      return "波动率待计算";
  }
}

export function regimeLabelBadgeZh(label: string | undefined): string {
  const code = String(label || "").toUpperCase();
  if (!code || code === "UNAVAILABLE") return "待同步";
  if (code === "INSUFFICIENT_WARMUP") return "预热期";
  const map: Record<string, string> = {
    UPTREND_LOW_VOL: "上行 · 低波",
    UPTREND_NORMAL_VOL: "上行 · 常态波",
    UPTREND_HIGH_VOL: "上行 · 高波",
    DOWNTREND_LOW_VOL: "下行 · 低波",
    DOWNTREND_NORMAL_VOL: "下行 · 常态波",
    DOWNTREND_HIGH_VOL: "下行 · 高波",
    RANGE_LOW_VOL: "震荡 · 低波",
    RANGE_NORMAL_VOL: "震荡 · 常态波",
    RANGE_HIGH_VOL: "震荡 · 高波",
  };
  return map[code] || label || "待同步";
}

export function formatSmoothingLabel(method: string | undefined): string {
  const m = String(method || "wilder").trim().toLowerCase();
  if (m === "wilder") return "Wilder";
  if (m === "sma") return "SMA";
  if (m === "ema") return "EMA";
  return method || "Wilder";
}

export function formatConditionLine(raw: string, currencySymbol: string): string {
  let out = raw;
  // Format prior_20_high (171.5000) -> 前20日高点 ($171.50)
  out = out.replace(
    /prior_20_high\s*\(([0-9]+(?:\.[0-9]+)?)\)/gi,
    (_m, num) => `前20日高点 (${currencySymbol}${Number(num).toFixed(2)})`,
  );
  // Format any remaining 3+ decimal prices in parentheses to 2 decimals with currency
  out = out.replace(
    /\(([0-9]+\.[0-9]{3,})\)/g,
    (_m, num) => `(${currencySymbol}${Number(num).toFixed(2)})`,
  );
  // Match RSI decimal precision (1 decimal) with chart HUD legend
  out = out.replace(
    /wilder_rsi14\s*=\s*([0-9]+(?:\.[0-9]+)?)/gi,
    (_m, num) => `Wilder RSI14 = ${Number(num).toFixed(1)}`,
  );
  out = out.replace(/wilder_rsi14/gi, "Wilder RSI14");
  out = out.replace(/\boutside\b/gi, "超出");
  out = out.replace(/\bin\s*\[/gi, "位于 [");
  out = out.replace(/atr14_pct/gi, "ATR14 波动率");
  out = out.replace(/<=/g, "≤").replace(/>=/g, "≥");
  return out;
}

export function formatDataQualityEnumZh(kind: "tape" | "latency" | "orderflow", value: string | undefined): string {
  const code = String(value || "").toUpperCase();
  if (kind === "tape") {
    const map: Record<string, string> = {
      IEX: "IEX 局部盘口",
      IEX_PARTIAL: "IEX 局部盘口",
      SINGLE_EXCHANGE: "单交易所",
      PROXY: "公开代理源",
      OFFICIAL_FILING: "法定公告源",
      DELAYED_CONSOLIDATED: "延迟汇总行情",
      SIP: "全市场 SIP",
      FULL_US_SIP: "全市场 SIP",
    };
    return map[code] || value || "IEX 局部盘口";
  }
  if (kind === "latency") {
    const map: Record<string, string> = {
      EOD: "收盘日频",
      DELAYED_15M: "延迟 15 分钟",
      REALTIME_IEX: "IEX 实时",
      REALTIME_EXCHANGE: "实时逐笔",
      REALTIME_SIP_OR_EXCHANGE: "实时逐笔",
    };
    return map[code] || value || "延迟 15 分钟";
  }
  const map: Record<string, string> = {
    BAR_PROXY: "K 线代理估算",
    L1_TRADES: "L1 逐笔成交",
    SINGLE_EXCHANGE_TRADES: "L1 逐笔成交",
    L2_MBP10: "L2 十档深度",
    L3_MBO: "L3 逐笔委托",
    NONE: "无订单流",
  };
  return map[code] || value || "K 线代理估算";
}

export function formatHypDirectionZh(dir: string): string {
  const d = String(dir || "").toUpperCase();
  if (d === "BULL" || d === "LONG") return "看多";
  if (d === "BEAR" || d === "SHORT") return "看空";
  return "观察";
}

export function formatHypStatusZh(status: string): string {
  const s = String(status || "").toUpperCase();
  if (s === "ACTIVE") return "追踪中";
  if (s === "WARNING") return "预警";
  if (s === "INVALIDATED") return "已证伪";
  if (s === "REALIZED") return "已兑现";
  if (s === "CLOSED_POSTMORTEM") return "已复盘";
  return status || "归档";
}

export function resonanceBiasMeta(cell: V2ResonanceCell | undefined): { label: string; toneClass: string } {
  if (!cell || !cell.available) {
    return { label: "未同步", toneClass: "txt-muted" };
  }
  switch ((cell.bias || "").toUpperCase()) {
    case "BULLISH":
      return { label: "偏多", toneClass: "txt-up" };
    case "BEARISH":
      return { label: "偏空", toneClass: "txt-down" };
    case "WARMUP":
      return { label: "预热", toneClass: "txt-muted" };
    default:
      return { label: "中性", toneClass: "txt-secondary" };
  }
}
