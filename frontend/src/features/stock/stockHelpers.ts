/**
 * 07 个股详情 · 口径与格式化工具（单源）
 *
 * 本文件只做「同一事实的同一写法」，不参与取数：
 * - 市场代码 / 交易所时区：与顶栏市场切换、02 K线趋势、03 投研分析共用 `inferMarketLabel` 的判定顺序
 * - 交易状态：直接取 `MarketSessionClock`（后端交易日历优先），不另造一套时钟
 * - 数字：缺失一律返回「不可用」，绝不用 0 或现价占位
 */

import type { MarketSessionClock } from "@/lib/marketSession";
import type { PillTone } from "@/components/ui";
import { fmtPct } from "@/lib/numbers";
import { scoreBandOf, scoreBandOfRisk } from "@/lib/scoreBands";

export type StockMarketCode = "US" | "HK" | "CN" | "CRYPTO";

const CRYPTO_RE = /-USDT$|-USD$|-USDC$|\/USDT$/i;

/** 与 `inferMarketLabel` 完全一致的判定顺序：后缀优先，其次 6 位 A 股代码。 */
export function marketCodeOf(symbol?: string | null): StockMarketCode {
  const s = (symbol || "").trim().toUpperCase();
  if (!s) return "US";
  if (CRYPTO_RE.test(s)) return "CRYPTO";
  if (s.endsWith(".HK")) return "HK";
  if (/\.(SH|SS|SZ|BJ)$/.test(s) || /^\d{6}$/.test(s)) return "CN";
  return "US";
}

export const EXCHANGE_TZ: Record<StockMarketCode, string> = {
  US: "America/New_York",
  HK: "Asia/Hong_Kong",
  CN: "Asia/Shanghai",
  CRYPTO: "UTC",
};

/** 交易所时区中文标注，和顶栏「（美东）」写法保持一致。 */
export const TZ_LABEL_ZH: Record<StockMarketCode, string> = {
  US: "美东",
  HK: "香港",
  CN: "北京时间",
  CRYPTO: "UTC",
};

export const MARKET_NAME_ZH: Record<StockMarketCode, string> = {
  US: "美股",
  HK: "港股",
  CN: "A 股",
  CRYPTO: "加密",
};

/** 后端行情极可能不是实时：把质量标记写成一句人话。 */
/** 与全站 `QualityBadge` 同一套措辞：实时 / 延迟 / 收盘快照 / 缓存 / 不可用。 */
export const QUALITY_LABEL_ZH: Record<string, string> = {
  REALTIME: "实时",
  DELAYED: "延迟",
  EOD: "收盘快照",
  STALE: "缓存",
  DEFERRED: "延迟",
  UNAVAILABLE: "不可用",
};

export function qualityLabel(raw?: string | null): string {
  if (!raw) return "质量未标注";
  return QUALITY_LABEL_ZH[raw] || "质量未标注";
}

export function qualityTone(raw?: string | null): PillTone {
  if (raw === "REALTIME") return "positive";
  if (raw === "DELAYED" || raw === "STALE") return "caution";
  if (raw === "UNAVAILABLE") return "negative";
  return "neutral";
}

/** 按交易所时区显示时间：`2026-12-03 16:00:00（美东）`。无法解析时返回空串。 */
export function formatInExchangeTz(
  iso: string | null | undefined,
  code: StockMarketCode,
  withSeconds = true,
): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  try {
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone: EXCHANGE_TZ[code],
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      ...(withSeconds ? { second: "2-digit" } : {}),
      hourCycle: "h23",
    }).formatToParts(d);
    const by = Object.fromEntries(parts.map((p) => [p.type, p.value]));
    const clock = withSeconds
      ? `${by.hour}:${by.minute}:${by.second}`
      : `${by.hour}:${by.minute}`;
    return `${by.year}-${by.month}-${by.day} ${clock}`;
  } catch {
    return "";
  }
}

export function formatInExchangeTzWithLabel(iso: string | null | undefined, code: StockMarketCode): string {
  const base = formatInExchangeTz(iso, code);
  if (!base) return "";
  return `${base}（${TZ_LABEL_ZH[code]}）`;
}

/** 顶部摘要用的紧凑写法：`12-03 16:00（美东）`；完整年月日在 title 里。 */
export function formatInExchangeTzCompact(iso: string | null | undefined, code: StockMarketCode): string {
  const full = formatInExchangeTz(iso, code);
  if (!full) return "";
  const [datePart, timePart = ""] = full.split(" ");
  const [, month, day] = datePart.split("-");
  const clock = timePart.split(":").slice(0, 2).join(":");
  return `${month}-${day} ${clock}（${TZ_LABEL_ZH[code]}）`;
}

/**
 * 真实交易状态：取后端交易日历/本地交易所时钟的 phase。
 * 盘前统一说「未开盘」，其余沿用时钟口径（交易中 / 午间休市 / 盘后 / 已休市 / 周末休市 / 7×24h 连续）。
 */
export function sessionStatus(clock?: MarketSessionClock | null): {
  label: string;
  tone: PillTone;
  detail: string;
} {
  if (!clock) {
    return { label: "状态未知", tone: "neutral", detail: "交易所日历尚未返回，暂不能判断是否开市" };
  }
  if (clock.phase === "PRE_MARKET") {
    return { label: "未开盘", tone: "accent", detail: clock.countdownText };
  }
  return {
    label: clock.phaseLabel,
    tone: clock.isOpen ? "positive" : clock.tone === "accent" ? "accent" : "neutral",
    detail: clock.countdownText,
  };
}

/* --------------------------------- 数字 --------------------------------- */

/** 真实有限数字才算可用；0 或负值不冒充「有值」。 */
export function usableNumber(value: unknown): number | null {
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  if (value <= 0) return null;
  return value;
}

export function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

const CURRENCY_UNIT_ZH: Record<string, string> = {
  USD: "美元",
  HKD: "港元",
  CNY: "元",
  RMB: "元",
  EUR: "欧元",
  JPY: "日元",
  USDT: "USDT",
  USDC: "USDC",
};

export function currencyUnitZh(currency?: string | null): string {
  const c = (currency || "USD").trim().toUpperCase();
  return CURRENCY_UNIT_ZH[c] || c;
}

/** 财务金额按「亿」口径显示：`3,618.08 亿美元`。缺失返回「不可用」。 */
export function fmtYi(
  value: number | null | undefined,
  currency?: string | null,
  digits = 2,
): string {
  if (!isFiniteNumber(value)) return "不可用";
  const yi = value / 1e8;
  return `${yi.toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })} 亿${currencyUnitZh(currency)}`;
}

/** 比率字段（0.7492）→ 百分比文本（74.9%）；缺失返回「不可用」。 */
export function fmtRatioPct(value: number | null | undefined, digits = 1): string {
  if (!isFiniteNumber(value)) return "不可用";
  return `${(value * 100).toFixed(digits)}%`;
}

/** 同比字段（0.032 → +3.2%）；缺失返回「不可用」，0 不算缺失（真的持平）。 */
export function fmtGrowthPct(value: number | null | undefined, digits = 1): string {
  if (!isFiniteNumber(value)) return "不可用";
  const pct = value * 100;
  const sign = pct > 0 ? "+" : "";
  return `${sign}${pct.toFixed(digits)}%`;
}

export function growthTone(value: number | null | undefined): "up" | "down" | null {
  if (!isFiniteNumber(value) || value === 0) return null;
  return value > 0 ? "up" : "down";
}

export function fmtPrice(value: number | null | undefined, digits = 2): string {
  if (!isFiniteNumber(value)) return "不可用";
  return value.toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function fmtPctOrUnavailable(value: number | null | undefined, digits = 2): string {
  if (!isFiniteNumber(value)) return "不可用";
  return fmtPct(value, digits);
}

/** 成交量（股/枚）→ 「2.63 亿股」。缺失返回「不可用」。 */
export function fmtVolume(value: number | null | undefined, code: StockMarketCode): string {
  const n = value;
  if (!isFiniteNumber(n) || n <= 0) return "不可用";
  const unit = code === "CRYPTO" ? "" : "股";
  if (n >= 1e8) return `${(n / 1e8).toFixed(2)} 亿${unit}`;
  if (n >= 1e4) return `${(n / 1e4).toFixed(2)} 万${unit}`;
  return `${n.toLocaleString("en-US")} ${unit}`.trim();
}

/** 成交额 → 「12.34 亿元 / 万美元」。缺失或负值严格返回「不可用」，不用成交量乘现价估算。 */
export function fmtTurnoverAmount(
  value: number | null | undefined,
  currency?: string | null,
): string {
  if (!isFiniteNumber(value) || value < 0) return "不可用";
  const unit = currencyUnitZh(currency);
  if (value >= 1e8) return `${(value / 1e8).toFixed(2)} 亿${unit}`;
  if (value >= 1e4) return `${(value / 1e4).toFixed(2)} 万${unit}`;
  return `${value.toLocaleString("en-US", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })} ${unit}`;
}

/** 换手率（百分比数值，如 1.28 → 「1.28%」）。缺失或负值严格返回「不可用」。 */
export function fmtTurnoverRate(value: number | null | undefined, digits = 2): string {
  if (!isFiniteNumber(value) || value < 0) return "不可用";
  return `${value.toFixed(digits)}%`;
}

/* ------------------------------ 信号口径 ------------------------------- */

export const SIGNAL_ACTION_LABEL: Record<string, string> = {
  ENTRY: "买入",
  INCREASE: "加仓",
  REDUCE: "减仓",
  EXIT: "卖出",
  RISK_STOP: "风控止损",
  HOLD: "持有",
};

export function signalActionLabel(action?: string | null): string {
  if (!action) return "动作未知";
  return SIGNAL_ACTION_LABEL[action] || "动作未知";
}

export function signalActionTone(action?: string | null): PillTone {
  switch (action) {
    case "ENTRY":
    case "INCREASE":
      return "positive";
    case "REDUCE":
    case "EXIT":
    case "RISK_STOP":
      return "negative";
    default:
      return "neutral";
  }
}

export function signalClassLabel(classification?: string | null): { label: string; tone: PillTone } {
  if (classification === "FORMAL") return { label: "正式信号", tone: "accent" };
  if (classification === "RESEARCH_OBSERVE") return { label: "研究观察", tone: "caution" };
  return { label: "分类未知", tone: "neutral" };
}

export function shortDateTime(iso?: string | null): string {
  if (!iso) return "时间不可用";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "时间不可用";
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/* ------------------------------ 评分口径 ------------------------------- */

/** 分数是否可用：后端停算时 `UNAVAILABLE`，此时不显示任何数字。 */
export function scoreValueOrNull(value: number | null | undefined, unavailable: boolean): number | null {
  if (unavailable) return null;
  return isFiniteNumber(value) ? value : null;
}

/**
 * 评分档位配色：投资价值/交易时机越高越好；风险相反（低才安全）。
 * 用语义 token，不引入第二套配色。
 */
export function scoreBand(
  value: number | null,
  invert = false,
): { tone: PillTone; boxClass: string; textClass: string } {
  const band = invert ? scoreBandOfRisk(value) : scoreBandOf(value);
  switch (band) {
    case "strong":
      return { tone: "positive", boxClass: "bg-positiveSoft/70", textClass: "text-positive" };
    case "healthy":
      return { tone: "accent", boxClass: "bg-accentSoft/70", textClass: "text-accentStrong" };
    case "neutral":
      return { tone: "neutral", boxClass: "bg-panelAlt", textClass: "text-muted" };
    case "weak":
      return { tone: "caution", boxClass: "bg-cautionSoft/70", textClass: "text-caution" };
    default:
      return { tone: "neutral", boxClass: "bg-panelAlt", textClass: "text-muted" };
  }
}

/** 把「缺失字段」翻成一句人话，避免界面出现裸字段名。 */
export function missingInputZh(raw: string): string {
  const map: Record<string, string> = {
    "财报事件风险（未获取到未来财报日期，按中性 50 分处理）": "未来财报日期缺失，事件风险按中性处理",
    event_risk: "事件风险（财报日期缺失）",
    cash_flow: "现金流质量",
    valuation: "估值合理性",
    growth: "成长性",
    profitability: "盈利能力",
    quality: "基本面质量",
    health: "财务健康",
    trend: "趋势",
    ma_alignment: "均线排列",
    rsi_macd: "RSI / MACD",
    volume_surge: "成交量变化",
    breakout: "突破与回踩",
    momentum: "动量与相对强弱",
    volatility: "波动率风险",
    max_drawdown: "最大回撤风险",
    valuation_risk: "估值风险",
    systemic_risk: "大盘系统性风险",
    relative_strength: "相对强弱",
  };
  return map[raw] || raw;
}
