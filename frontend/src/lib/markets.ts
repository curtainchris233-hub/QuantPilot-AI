/**
 * QuantPilot AI — Single source of truth for the four switchable markets.
 *
 * The global top-bar market switch, the workbench market overview, the watchlist
 * and the sector panels all read from this one module so a market is never
 * represented by two competing states. Index symbols/names live here as well so
 * the top bar and the home overview can never drift apart.
 */

/** Switchable market context shared by the top bar and every market-aware panel. */
export type MarketTab = "us" | "hk" | "cn" | "crypto";

/** Kept for panels that also expose a cross-asset (rates/gold) view. */
export type OverviewMarketTab = MarketTab | "macro";

export interface MarketSwitchItem {
  readonly id: MarketTab;
  readonly label: string;
  /** Backend market session code used by `/api/workbench/pulse` sessions. */
  readonly sessionMarket: string;
}

/** Left-to-right order is part of the approved design contract. */
export const MARKET_SWITCH_ITEMS: readonly MarketSwitchItem[] = [
  { id: "us", label: "美股", sessionMarket: "us_equity" },
  { id: "hk", label: "港股", sessionMarket: "hk_equity" },
  { id: "cn", label: "A股", sessionMarket: "a_share" },
  { id: "crypto", label: "加密", sessionMarket: "crypto" },
] as const;

export const MARKET_SWITCH_IDS: readonly MarketTab[] = MARKET_SWITCH_ITEMS.map((m) => m.id);

export function isMarketTab(value: string | null | undefined): value is MarketTab {
  return Boolean(value && (MARKET_SWITCH_IDS as readonly string[]).includes(value));
}

/** Maps a switchable market tab to the session-clock code used by `marketSession`. */
export function marketCodeForTab(id: MarketTab): "US" | "HK" | "CN" | "CRYPTO" {
  switch (id) {
    case "hk":
      return "HK";
    case "cn":
      return "CN";
    case "crypto":
      return "CRYPTO";
    default:
      return "US";
  }
}

export function marketLabel(id: MarketTab | "macro"): string {
  const hit = MARKET_SWITCH_ITEMS.find((m) => m.id === id);
  return hit ? hit.label : "跨资产";
}

export interface IndexSpec {
  /** Backend quote symbol. */
  readonly symbol: string;
  /** Chinese display name shown in the top bar and overview cards. */
  readonly label: string;
  /** Short ticker/board code shown next to the name. */
  readonly code: string;
  /** Market the index belongs to — used for grouping and colors. */
  readonly market: MarketTab;
}

const NASDAQ: IndexSpec = { symbol: "^IXIC", label: "纳斯达克", code: "IXIC", market: "us" };
const SP500: IndexSpec = { symbol: "^GSPC", label: "标普500", code: "SPX", market: "us" };
const DOW: IndexSpec = { symbol: "^DJI", label: "道琼斯", code: "DJI", market: "us" };
const HSI: IndexSpec = { symbol: "^HSI", label: "恒生指数", code: "HSI", market: "hk" };
const HSCEI: IndexSpec = { symbol: "^HSCE", label: "国企指数", code: "HSCEI", market: "hk" };
const HSTECH_ETF: IndexSpec = { symbol: "3033.HK", label: "恒生科技", code: "3033", market: "hk" };
const SSE: IndexSpec = { symbol: "000001.SS", label: "上证指数", code: "000001", market: "cn" };
const SZSE: IndexSpec = { symbol: "399001.SZ", label: "深证成指", code: "399001", market: "cn" };
const CSI300: IndexSpec = { symbol: "000300.SH", label: "沪深300", code: "000300", market: "cn" };
const BTC: IndexSpec = { symbol: "BTC-USDT", label: "BTC/USDT", code: "BTC", market: "crypto" };
const ETH: IndexSpec = { symbol: "ETH-USDT", label: "ETH/USDT", code: "ETH", market: "crypto" };
const SOL: IndexSpec = { symbol: "SOL-USDT", label: "SOL/USDT", code: "SOL", market: "crypto" };

/**
 * Six index cards per market: the first three are the selected market's own
 * benchmarks, the last three stay as cross-market reference (the approved
 * design shows exactly this 3 + 3 arrangement for the default 美股 state).
 */
export const MARKET_INDEX_SPECS: Record<MarketTab, readonly IndexSpec[]> = {
  us: [NASDAQ, SP500, DOW, HSI, SSE, BTC],
  hk: [HSI, HSCEI, HSTECH_ETF, NASDAQ, SSE, BTC],
  cn: [SSE, SZSE, CSI300, NASDAQ, HSI, BTC],
  crypto: [BTC, ETH, SOL, NASDAQ, HSI, SSE],
} as const;

export function marketIndexSymbols(market: MarketTab): string[] {
  return MARKET_INDEX_SPECS[market].map((s) => s.symbol);
}

/** The three headline indices rendered as text in the top bar. */
export function topbarIndexSpecs(market: MarketTab): readonly IndexSpec[] {
  return MARKET_INDEX_SPECS[market].slice(0, 3);
}

/**
 * "主要市场近20日表现" comparison set — the four benchmarks the approved design
 * plots, ordered by descending market cap convention used in the reference.
 */
export const MARKET_COMPARISON_SPECS: readonly IndexSpec[] = [NASDAQ, SP500, HSI, SSE];

/**
 * Categorical series colors for the multi-line comparison chart.
 * Single source so line colors never diverge between legend and plot.
 */
export const MARKET_SERIES_COLORS: Record<string, string> = {
  "^IXIC": "#315CF5",
  "^GSPC": "#7C5CF0",
  "^HSI": "#F0A020",
  "000001.SS": "#12A47B",
};

export function seriesColor(symbol: string, index = 0): string {
  const fallback = ["#315CF5", "#7C5CF0", "#F0A020", "#12A47B", "#0E9FB5", "#D2557B"];
  return MARKET_SERIES_COLORS[symbol] || fallback[index % fallback.length];
}

/** Price-limit regime used by the market breadth tiles. */
export interface MarketLimitRule {
  /** Percentage move treated as 涨停 / 跌停. `null` when the market has no daily price limit. */
  readonly limitPct: number | null;
  /** Label pair actually rendered on the two limit tiles. */
  readonly strongLabel: string;
  readonly weakLabel: string;
  /** Percentage move used to count 强势/弱势 members when no price limit exists. */
  readonly strongThresholdPct: number;
}

export const MARKET_LIMIT_RULES: Record<MarketTab, MarketLimitRule> = {
  us: { limitPct: null, strongLabel: "涨超5%", weakLabel: "跌超5%", strongThresholdPct: 5 },
  hk: { limitPct: null, strongLabel: "涨超5%", weakLabel: "跌超5%", strongThresholdPct: 5 },
  cn: { limitPct: 9.9, strongLabel: "涨停", weakLabel: "跌停", strongThresholdPct: 9.9 },
  crypto: { limitPct: null, strongLabel: "涨超5%", weakLabel: "跌超5%", strongThresholdPct: 5 },
};
