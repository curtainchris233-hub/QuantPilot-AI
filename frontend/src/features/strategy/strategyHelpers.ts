import type { BacktestRequest, Strategy } from "@/lib/api";
import { normalizeSymbolInput } from "@/lib/format";
import type { PillTone } from "@/components/ui";

export const DENSE_TABLE = "[&_th]:py-1";
export const METRIC_GRID =
  "grid grid-cols-2 gap-px border-y border-line bg-line lg:grid-cols-4 [&>div]:bg-panel";

export type LabTab =
  | "copilot"
  | "studio"
  | "factors"
  | "portfolio"
  | "governance"
  | "single"
  | "cash_parking"
  | "robustness"
  | "walk_forward"
  | "batch";

export type LoadState<T> =
  | { state: "idle" }
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "error"; error: string; code?: string };

export const INPUT_CLS =
  "num w-full min-w-0 max-w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 text-label text-ink outline-none transition-colors duration-fast focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

export const SELECT_CLS =
  "num w-full min-w-[140px] max-w-full rounded-control border border-lineStrong bg-panelSolid px-2.5 py-1.5 pr-7 text-label text-ink outline-none transition-colors duration-fast focus:border-accent focus-visible:ring-2 focus-visible:ring-focus/30";

export const PERIODS = [
  { value: "6mo", label: "6 个月" },
  { value: "1y", label: "1 年" },
  { value: "2y", label: "2 年" },
  { value: "3y", label: "3 年" },
  { value: "5y", label: "5 年" },
  { value: "10y", label: "10 年" },
];

export type StrategyForm = {
  symbol: string;
  strategy_id: string;
  period: string;
  initial_capital: string;
  commission: string;
  slippage_pct: string;
  stop_loss_pct: string;
  take_profit_pct: string;
  cooldown_bars: string;
  trailing_stop_pct: string;
  partial_tp_pct: string;
  closed_bars_only: boolean;
};

export const DEFAULT_FORM: StrategyForm = {
  symbol: "AAPL",
  strategy_id: "chanlun_structure",
  period: "2y",
  initial_capital: "100000",
  commission: "1",
  slippage_pct: "0.05",
  stop_loss_pct: "7",
  take_profit_pct: "20",
  cooldown_bars: "3",
  trailing_stop_pct: "6",
  partial_tp_pct: "10",
  closed_bars_only: true,
};

export function inferMarketCode(rawSymbol: string): "US" | "CN" | "HK" | "CRYPTO" {
  const s = normalizeSymbolInput(rawSymbol).toUpperCase();
  if (s.endsWith(".HK")) return "HK";
  if (/\.(SH|SS|SZ|BJ)$/.test(s)) return "CN";
  if (s.includes("-USDT") || s.includes("-USD") || s.includes("-USDC")) return "CRYPTO";
  return "US";
}

export function isStrategyApplicableToMarket(strategy: Strategy, market: string): boolean {
  if (!strategy.applicable_markets || strategy.applicable_markets.length === 0) return true;
  return strategy.applicable_markets.map((m) => m.toUpperCase()).includes(market.toUpperCase());
}

export function classifyStrategyGroup(s: Strategy): string {
  const fam = (s.family || s.id).toLowerCase();
  if (fam.includes("crypto") || fam.includes("pead") || fam.includes("earning")) {
    return "事件驱动与加密现货";
  }
  if (fam.includes("rotation") || fam.includes("multifactor") || fam.includes("etf")) {
    return "多因子选股与资产轮动";
  }
  if (
    fam.includes("chanlun") ||
    fam.includes("reversion") ||
    fam.includes("rsi") ||
    fam.includes("bollinger")
  ) {
    return "缠论结构与均值回归";
  }
  return "趋势跟踪与突破动量";
}

export function verdictTone(verdict: string): PillTone {
  if (verdict === "EXPECTANCY_PASS") return "positive";
  if (verdict === "OVERFIT_WARN") return "caution";
  if (verdict === "NEGATIVE_EXPECTANCY") return "negative";
  return "neutral";
}

export function parseLabTab(raw: string): LabTab | null {
  const s = (raw || "").trim().toLowerCase();
  if (s === "advanced") return "factors";
  if (
    s === "copilot" ||
    s === "studio" ||
    s === "factors" ||
    s === "portfolio" ||
    s === "single" ||
    s === "cash_parking" ||
    s === "robustness" ||
    s === "walk_forward" ||
    s === "batch" ||
    s === "governance"
  ) {
    return s;
  }
  return null;
}

export function num(raw: string): number | undefined {
  const t = raw.trim();
  if (!t) return undefined;
  const v = Number(t);
  return Number.isFinite(v) ? v : undefined;
}

/**
 * Stable identity for the exact deterministic backtest request.
 *
 * The chart is allowed to remain visible after the user edits the form, but every
 * comparison/label must continue to describe the result's submitted snapshot. This
 * signature deliberately ignores UI-only values and normalizes parameter-key order.
 */
export function backtestRequestSignature(request: BacktestRequest): string {
  const params = Object.fromEntries(
    Object.entries(request.params || {})
      .filter(([, value]) => value !== undefined)
      .sort(([left], [right]) => left.localeCompare(right)),
  );
  return JSON.stringify({
    symbol: normalizeSymbolInput(request.symbol),
    strategy_id: request.strategy_id.trim(),
    params,
    initial_capital: request.initial_capital ?? null,
    period: request.period ?? null,
    commission: request.commission ?? null,
    slippage_pct: request.slippage_pct ?? null,
    stop_loss_pct: request.stop_loss_pct ?? null,
    take_profit_pct: request.take_profit_pct ?? null,
    cooldown_bars: request.cooldown_bars ?? null,
    trailing_stop_pct: request.trailing_stop_pct ?? null,
    partial_tp_pct: request.partial_tp_pct ?? null,
    partial_tp_ratio: request.partial_tp_ratio ?? null,
    closed_bars_only: request.closed_bars_only ?? null,
  });
}
