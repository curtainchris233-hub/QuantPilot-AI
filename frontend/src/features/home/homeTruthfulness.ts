/**
 * 首页真实性派生逻辑（纯函数，可单测）。
 *
 * 三条不能退让的规则（《QuantPilot AI 改进重构说明书 V2.0》HOME-01/02/03）：
 * 1. 每个市场各自有交易状态与行情新鲜度；任何一个市场实时，不能把整页标成「实时行情」。
 * 2. 今日机会只收「正式入场」与「研究观察」；异动/涨跌榜不得顶替正式信号。
 * 3. 风险提醒按后端 action 分开标注：风控止损、清仓、减仓不是同一件事，不得统一写成「风控止损」。
 */

import type { MarketTab } from "@/lib/markets";

export type Tone = "positive" | "negative" | "accent" | "caution" | "neutral";

/* ------------------------------------------------------------------ 行情状态 */

export type QuoteQuality = "REALTIME" | "DELAYED" | "EOD" | "STALE" | "UNAVAILABLE" | "UNKNOWN";

export type QuoteLike = {
  price?: number | null;
  quality_status?: string | null;
  updated_at?: string | null;
  source?: string | null;
};

export type SessionClockLike = {
  phaseLabel?: string | null;
  isOpen?: boolean | null;
  countdownText?: string | null;
};

export type MarketStatusInput = {
  market: MarketTab;
  label: string;
  clock?: SessionClockLike | null;
  quote?: QuoteLike | null;
};

export type MarketStatus = {
  market: MarketTab;
  label: string;
  sessionLabel: string;
  isOpen: boolean | null;
  quality: QuoteQuality;
  qualityLabel: string;
  qualityTone: Tone;
  asOfLabel: string | null;
  sourceLabel: string | null;
  /** 交易所日历说已休市，行情源却标 REALTime：不合并成一个结论，标出来让人复核。 */
  conflict: boolean;
};

const QUALITY_META: Record<QuoteQuality, { label: string; tone: Tone }> = {
  REALTIME: { label: "实时", tone: "positive" },
  DELAYED: { label: "延迟", tone: "caution" },
  EOD: { label: "收盘价", tone: "neutral" },
  STALE: { label: "缓存快照", tone: "caution" },
  UNAVAILABLE: { label: "不可用", tone: "negative" },
  UNKNOWN: { label: "状态未知", tone: "neutral" },
};

export function normalizeQuality(raw?: string | null): QuoteQuality {
  const value = String(raw ?? "").trim().toUpperCase();
  if (value === "REALTIME" || value === "DELAYED" || value === "EOD" || value === "STALE" || value === "UNAVAILABLE") {
    return value;
  }
  return "UNKNOWN";
}

function hhmm(iso?: string | null): string | null {
  if (!iso) return null;
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return null;
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

/** 行情来源的人话标签；未知来源不编造，原样露出并标注「未识别」。 */
export function sourceLabelOf(source?: string | null): string | null {
  const raw = String(source ?? "").trim();
  if (!raw) return null;
  const s = raw.toLowerCase();
  if (s.includes("tencent")) return "腾讯行情";
  if (s.includes("finnhub")) return "Finnhub";
  if (s.includes("twelve")) return "Twelve Data";
  if (s.includes("yfinance") || s.includes("yahoo")) return "Yahoo Finance";
  if (s.includes("sina")) return "新浪行情";
  if (s.includes("eastmoney")) return "东方财富";
  if (s.includes("stooq")) return "Stooq";
  if (s.includes("polygon")) return "Polygon";
  if (s.includes("okx")) return "OKX";
  if (s.includes("binance")) return "Binance";
  if (s.includes("coinbase")) return "Coinbase";
  if (s.includes("bybit")) return "Bybit";
  if (s.includes("okx_public")) return "OKX";
  if (s.includes("snapshot") || s.includes("kv") || s.includes("edge")) return "云端快照";
  if (s.includes("cache")) return "本地缓存";
  return `未识别来源（${raw}）`;
}

function sessionLabelOf(market: MarketTab, clock?: SessionClockLike | null): string {
  if (market === "crypto") return "7×24 连续";
  const label = String(clock?.phaseLabel ?? "").trim();
  if (label) return label;
  if (clock?.isOpen === true) return "交易中";
  if (clock?.isOpen === false) return "已休市";
  return "状态未知";
}

/** 报价超过这个分钟数仍被标 REALTime/DELAYED，就按过期处理，不跟着行情源一起说实时。 */
export const QUOTE_REALTIME_MAX_AGE_MINUTES = 15;

function quoteAgeMinutes(updatedAt?: string | null, now?: Date): number | null {
  if (!updatedAt) return null;
  const at = new Date(updatedAt).getTime();
  if (!Number.isFinite(at)) return null;
  const base = (now ?? new Date()).getTime();
  if (!Number.isFinite(base)) return null;
  return Math.max(0, (base - at) / 60_000);
}

export function deriveMarketStatus(input: MarketStatusInput, now?: Date): MarketStatus {
  const quote = input.quote ?? null;
  const hasUsablePrice =
    Boolean(quote) &&
    typeof quote?.price === "number" &&
    Number.isFinite(quote?.price ?? NaN) &&
    (quote?.price ?? 0) > 0;
  let quality = hasUsablePrice ? normalizeQuality(quote?.quality_status) : "UNAVAILABLE";
  const ageMinutes = quoteAgeMinutes(quote?.updated_at, now);
  if (
    hasUsablePrice &&
    (quality === "REALTIME" || quality === "DELAYED") &&
    ageMinutes !== null &&
    ageMinutes > QUOTE_REALTIME_MAX_AGE_MINUTES
  ) {
    // 行情源说实时、报价时间却是旧的：以时间为准降级，不让旧价冒充实时。
    quality = "STALE";
  }
  const meta = QUALITY_META[quality];
  const sessionLabel = sessionLabelOf(input.market, input.clock);
  const isOpen =
    typeof input.clock?.isOpen === "boolean"
      ? input.clock.isOpen
      : input.market === "crypto"
        ? true
        : null;
  const conflict =
    input.market !== "crypto" &&
    quality === "REALTIME" &&
    isOpen === false;
  return {
    market: input.market,
    label: input.label,
    sessionLabel,
    isOpen,
    quality,
    qualityLabel: conflict ? "报价时点需复核" : meta.label,
    qualityTone: conflict ? "caution" : meta.tone,
    asOfLabel: hhmm(quote?.updated_at),
    sourceLabel: sourceLabelOf(quote?.source),
    conflict,
  };
}

export function deriveMarketStatuses(
  inputs: readonly MarketStatusInput[],
  now?: Date,
): MarketStatus[] {
  return inputs.map((input) => deriveMarketStatus(input, now));
}

export function marketStatusPhrase(status: MarketStatus): string {
  if (status.quality === "UNAVAILABLE") return "行情不可用";
  if (status.conflict) return `${status.sessionLabel}（报价待核）`;
  if (status.quality === "EOD") return "已收盘";
  if (status.market === "crypto") return status.qualityLabel;
  if (status.isOpen === true) {
    return status.quality === "REALTIME" || status.quality === "DELAYED"
      ? status.sessionLabel
      : `${status.sessionLabel}·${status.qualityLabel}`;
  }
  if (status.isOpen === null && status.quality === "UNKNOWN") return "状态未知";
  return `${status.sessionLabel}·${status.qualityLabel}`;
}

/**
 * 四个市场各说各的状态，绝不再产出一个「全站实时行情」的结论。
 * 例：`美股 已收盘 · 港股 交易中 · A股 已收盘 · 加密 实时`
 */
export function summarizeMarketStatuses(statuses: readonly MarketStatus[]): {
  label: string;
  tone: Tone;
} {
  if (statuses.length === 0) {
    return { label: "行情状态未知", tone: "neutral" };
  }
  const label = statuses.map((s) => `${s.label} ${marketStatusPhrase(s)}`).join(" · ");
  const attention = statuses.some(
    (s) => s.quality === "UNAVAILABLE" || s.quality === "STALE" || s.conflict,
  );
  return { label, tone: attention ? "caution" : "neutral" };
}

/* ------------------------------------------------------------------ 信号分类 */

const ENTRY_ACTIONS = new Set(["ENTRY", "BUY", "OPEN"]);
const ACTIVE_STATUSES = new Set(["NEW", "ACTIVE"]);

export type HomeSignalLike = {
  signal_uid?: string | null;
  symbol?: string | null;
  symbol_name?: string | null;
  strategy_name_zh?: string | null;
  market?: string | null;
  timeframe?: string | null;
  classification?: string | null;
  action?: string | null;
  opportunity_status?: string | null;
  valid_until_date?: string | null;
  bar_date?: string | null;
  created_at?: string | null;
  reason_zh?: string | null;
};

function upper(value?: string | null): string {
  return String(value ?? "").trim().toUpperCase();
}

/** 是否仍是有效机会：后端 opportunity_status 为 NEW/ACTIVE，且有效期未过。 */
export function isActiveOpportunity(item: HomeSignalLike, today?: string | null): boolean {
  if (!ACTIVE_STATUSES.has(upper(item.opportunity_status))) return false;
  const validUntil = String(item.valid_until_date ?? "").trim().slice(0, 10);
  const day = String(today ?? "").trim().slice(0, 10);
  if (validUntil && day && validUntil < day) return false;
  return true;
}

export type HomeOpportunityRow = {
  key: string;
  symbol: string;
  name: string;
  interval: string;
  reason: string;
  statusLabel: string;
  statusTone: Tone;
  kind: "FORMAL" | "RESEARCH_OBSERVE";
  market: string;
  inActiveMarket: boolean;
  /** 同标的合并了几条（不同周期/版本），便于详情页展开核对。 */
  mergedCount: number;
  mergedTimeframes: string[];
};

function signalMarketOf(item: HomeSignalLike): string {
  return upper(item.market);
}

function sortTime(item: HomeSignalLike): string {
  return String(item.created_at || item.bar_date || "");
}

/**
 * 今日机会：只取「正式」与「研究观察」的入场动作，按 正式>研究观察、当前市场优先、时间倒序排序。
 * 涨跌异动、结构提醒都不是信号，不得出现在这里。
 */
export function selectHomeOpportunityRows(
  items: readonly HomeSignalLike[] | null | undefined,
  activeMarket: MarketTab,
  options: { limit?: number; today?: string | null } = {},
): HomeOpportunityRow[] {
  const limit = Math.max(1, options.limit ?? 5);
  const bySymbol = new Map<string, HomeOpportunityRow & { sortFormal: boolean; sortActive: boolean; sortTime: string }>();
  for (const item of items || []) {
    const symbol = String(item.symbol ?? "").trim().toUpperCase();
    if (!symbol) continue;
    const cls = upper(item.classification);
    if (cls !== "FORMAL" && cls !== "RESEARCH_OBSERVE") continue;
    if (!ENTRY_ACTIONS.has(upper(item.action))) continue;
    if (!isActiveOpportunity(item, options.today)) continue;

    const interval = String(item.timeframe ?? "").trim() || "周期未标注";
    const isFormal = cls === "FORMAL";
    const inActiveMarket = signalMarketOf(item) === upper(activeMarket);
    const candidate: HomeOpportunityRow & { sortFormal: boolean; sortActive: boolean; sortTime: string } = {
      key: String(item.signal_uid || `${symbol}-${interval}`),
      symbol,
      name: String(item.symbol_name || item.strategy_name_zh || symbol),
      interval,
      reason: String(item.reason_zh || "").trim() || "后端未提供理由",
      statusLabel: isFormal ? "正式入场" : "研究观察",
      statusTone: isFormal ? "positive" : "accent",
      kind: cls,
      market: signalMarketOf(item),
      inActiveMarket,
      mergedCount: 1,
      mergedTimeframes: [interval],
      sortFormal: isFormal,
      sortActive: inActiveMarket,
      sortTime: sortTime(item),
    };
    const existing = bySymbol.get(symbol);
    if (!existing) {
      bySymbol.set(symbol, candidate);
      continue;
    }
    // 同标的合并成摘要，但保留最强分类与全部周期，不悄悄丢掉冲突。
    const keep = existing.sortFormal || !candidate.sortFormal ? existing : candidate;
    const merged: typeof existing = {
      ...keep,
      mergedCount: existing.mergedCount + 1,
      mergedTimeframes: Array.from(new Set([...existing.mergedTimeframes, ...candidate.mergedTimeframes])),
      sortActive: existing.sortActive || candidate.sortActive,
      sortTime: existing.sortTime > candidate.sortTime ? existing.sortTime : candidate.sortTime,
    };
    bySymbol.set(symbol, merged);
  }
  return Array.from(bySymbol.values())
    .sort((a, b) => {
      if (a.sortFormal !== b.sortFormal) return a.sortFormal ? -1 : 1;
      if (a.sortActive !== b.sortActive) return a.sortActive ? -1 : 1;
      return b.sortTime.localeCompare(a.sortTime);
    })
    .slice(0, limit)
    .map(({ sortFormal: _f, sortActive: _a, sortTime: _t, ...row }) => row);
}

const RISK_ACTION_META: Record<
  string,
  { tag: string; tagClass: string; priority: number; tone: Tone }
> = {
  RISK_STOP: {
    tag: "风控止损",
    tagClass: "bg-negativeSoft text-negative",
    priority: 0,
    tone: "negative",
  },
  EXIT: {
    tag: "清仓退出",
    tagClass: "bg-cautionSoft text-caution",
    priority: 1,
    tone: "caution",
  },
  REDUCE: {
    tag: "减仓",
    tagClass: "bg-cautionSoft text-caution",
    priority: 2,
    tone: "caution",
  },
};

export type HomeRiskRow = {
  key: string;
  symbol: string;
  tag: string;
  tagClass: string;
  tone: Tone;
  text: string;
  time: string | null;
  href: string;
  action: string;
};

function hhmmOrNull(iso?: string | null): string | null {
  return hhmm(iso);
}

/**
 * 风险提醒里的正式信号：RISK_STOP / EXIT / REDUCE 各用各自文案。
 * 只有真实风控止损才写「风控止损」；减仓、清仓不得被说成止损。
 */
export function selectHomeRiskRows(
  items: readonly HomeSignalLike[] | null | undefined,
  options: { limit?: number; today?: string | null } = {},
): HomeRiskRow[] {
  const limit = Math.max(1, options.limit ?? 3);
  const rows: (HomeRiskRow & { priority: number; sortTime: string })[] = [];
  for (const item of items || []) {
    if (upper(item.classification) !== "FORMAL") continue;
    if (!isActiveOpportunity(item, options.today)) continue;
    const action = upper(item.action);
    const meta = RISK_ACTION_META[action];
    if (!meta) continue;
    const symbol = String(item.symbol ?? "").trim().toUpperCase();
    if (!symbol) continue;
    const fallbackText =
      action === "RISK_STOP"
        ? `${item.strategy_name_zh || "策略"}触发风控止损`
        : action === "EXIT"
          ? `${item.strategy_name_zh || "策略"}触发清仓退出`
          : `${item.strategy_name_zh || "策略"}触发减仓`;
    rows.push({
      key: String(item.signal_uid || `${symbol}-${action}`),
      symbol,
      tag: meta.tag,
      tagClass: meta.tagClass,
      tone: meta.tone,
      text: String(item.reason_zh || "").trim() || fallbackText,
      time: hhmmOrNull(item.created_at || item.bar_date),
      href: `/stock/${encodeURIComponent(symbol)}?tab=signals`,
      action,
      priority: meta.priority,
      sortTime: sortTime(item),
    });
  }
  return rows
    .sort((a, b) => (a.priority !== b.priority ? a.priority - b.priority : b.sortTime.localeCompare(a.sortTime)))
    .slice(0, limit)
    .map(({ priority: _p, sortTime: _t, ...row }) => row);
}

/* ------------------------------------------------------------------ 自选市场 */

/** 自选严格按当前市场过滤；空就是空，不允许拿别的市场补位。 */
export function filterWatchlistByMarket<T>(
  items: readonly T[] | null | undefined,
  marketOf: (item: T) => MarketTab,
  market: MarketTab,
): T[] {
  return (items || []).filter((item) => marketOf(item) === market);
}
