import type { BacktestResult, WalkForwardResponse } from "@/lib/api";
import type { StrategyForm } from "./strategyHelpers";

export type StrategyExecutionSnapshot = {
  initial_capital: number;
  commission: number;
  slippage_pct: number;
  stop_loss_pct: number | null;
  take_profit_pct: number | null;
  cooldown_bars: number;
  trailing_stop_pct: number | null;
  partial_tp_pct: number | null;
  partial_tp_ratio: number;
  closed_bars_only: boolean;
};

export type WalkForwardSnapshot = {
  period: string;
  requested_splits: number;
  actual_folds: number;
  out_of_sample_start: string | null;
  out_of_sample_end: string | null;
  verdict: string;
  completed_at: string | null;
};

export type StrategyTaskContract = {
  contract_version: "STRATEGY_TASK_V3";
  symbol: string;
  strategy_id: string;
  interval: string;
  strategy_params_json: string;
  result_id: string;
  workflow_result_id: string;
  execution_stage: string;
  backtest_period: string;
  execution: StrategyExecutionSnapshot;
  walk_forward: WalkForwardSnapshot | null;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

function parseNumber(raw: string): number | undefined {
  const text = raw.trim();
  if (!text) return undefined;
  const value = Number(text);
  return Number.isFinite(value) ? value : undefined;
}

function sameNumber(left: number, right: number): boolean {
  return Math.abs(left - right) <= 1e-9;
}

function sameNullableNumber(left: number | null, right: unknown): boolean {
  if (left === null) return right == null;
  return isFiniteNumber(right) && sameNumber(left, right);
}

function canonicalize(value: unknown): unknown {
  if (Array.isArray(value)) return value.map(canonicalize);
  if (!isRecord(value)) return value;
  return Object.fromEntries(
    Object.keys(value)
      .sort()
      .map((key) => [key, canonicalize(value[key])]),
  );
}

export function canonicalJson(value: unknown): string {
  return JSON.stringify(canonicalize(value ?? {}));
}

export function normalizeSnapshotSymbol(value: string): string {
  return value.trim().toUpperCase();
}

export function normalizeSplits(value: string): number | null {
  const parsed = Number(value);
  if (!Number.isInteger(parsed) || parsed < 2 || parsed > 4) return null;
  return parsed;
}

export function parseRange(value: unknown): { start: string; end: string } | null {
  if (typeof value !== "string") return null;
  const match = value.match(/^\s*(\d{4}-\d{2}-\d{2})\s*[~～至-]\s*(\d{4}-\d{2}-\d{2})\s*$/);
  return match ? { start: match[1], end: match[2] } : null;
}

export function executionSnapshotFromForm(form: StrategyForm): StrategyExecutionSnapshot {
  const stopLoss = parseNumber(form.stop_loss_pct);
  const takeProfit = parseNumber(form.take_profit_pct);
  const cooldown = parseNumber(form.cooldown_bars);
  const trailing = parseNumber(form.trailing_stop_pct);
  const partialTp = parseNumber(form.partial_tp_pct);
  return {
    initial_capital: parseNumber(form.initial_capital) ?? 100000,
    commission: parseNumber(form.commission) ?? 1,
    slippage_pct: (parseNumber(form.slippage_pct) ?? 0) / 100,
    stop_loss_pct: stopLoss != null ? stopLoss / 100 : null,
    take_profit_pct: takeProfit != null ? takeProfit / 100 : null,
    cooldown_bars: cooldown != null ? Math.max(0, Math.round(cooldown)) : 0,
    trailing_stop_pct: trailing != null ? trailing / 100 : null,
    partial_tp_pct: partialTp != null ? partialTp / 100 : null,
    partial_tp_ratio: 0.5,
    closed_bars_only: form.closed_bars_only,
  };
}

export function backtestMatchesStrategyForm(
  form: StrategyForm,
  result: BacktestResult | null,
): result is BacktestResult {
  if (!result?.request || result.success !== true) return false;
  if (!result.result_id || !result.workflow?.result_id) return false;
  if (result.workflow.result_id !== result.result_id) return false;
  if (result.execution_stage && result.execution_stage !== "HISTORICAL_BACKTEST") return false;
  if (!result.strategy || result.strategy.id !== result.request.strategy_id) return false;
  if (!isRecord(result.request.params)) return false;
  const expected = executionSnapshotFromForm(form);
  const request = result.request;
  return (
    normalizeSnapshotSymbol(form.symbol) === normalizeSnapshotSymbol(request.symbol) &&
    form.strategy_id === request.strategy_id &&
    form.period === request.period &&
    (request.interval == null || request.interval === "1d") &&
    sameNumber(expected.initial_capital, request.initial_capital) &&
    sameNumber(expected.commission, request.commission) &&
    sameNumber(expected.slippage_pct, request.slippage_pct) &&
    sameNullableNumber(expected.stop_loss_pct, request.stop_loss_pct) &&
    sameNullableNumber(expected.take_profit_pct, request.take_profit_pct) &&
    sameNumber(expected.cooldown_bars, request.cooldown_bars ?? 0) &&
    sameNullableNumber(expected.trailing_stop_pct, request.trailing_stop_pct) &&
    sameNullableNumber(expected.partial_tp_pct, request.partial_tp_pct) &&
    sameNumber(expected.partial_tp_ratio, request.partial_tp_ratio ?? expected.partial_tp_ratio) &&
    expected.closed_bars_only === request.closed_bars_only
  );
}

export function walkForwardMatchesStrategyForm(
  form: StrategyForm,
  result: BacktestResult | null,
  walkForward: WalkForwardResponse | null,
  wfSplits: string,
): walkForward is WalkForwardResponse {
  if (!backtestMatchesStrategyForm(form, result) || !walkForward) return false;
  const requested = normalizeSplits(wfSplits);
  const folds = Array.isArray(walkForward.folds) ? walkForward.folds : [];
  const firstRange = parseRange(folds[0]?.oos_range);
  const lastRange = parseRange(folds[folds.length - 1]?.oos_range);
  const summaryCount = walkForward.summary?.folds_count;
  const request = walkForward.request;
  const expected = executionSnapshotFromForm(form);
  if (!isRecord(request)) return false;
  return (
    walkForward.success === true &&
    normalizeSnapshotSymbol(form.symbol) === normalizeSnapshotSymbol(walkForward.symbol) &&
    form.strategy_id === walkForward.strategy_id &&
    walkForward.period === form.period &&
    result?.request.period === walkForward.period &&
    requested !== null &&
    normalizeSnapshotSymbol(request.symbol) === normalizeSnapshotSymbol(form.symbol) &&
    request.strategy_id === form.strategy_id &&
    request.period === form.period &&
    request.interval === "1d" &&
    canonicalJson(request.params) === canonicalJson(result.request.params) &&
    request.n_splits === requested &&
    walkForward.summary?.requested_splits === requested &&
    walkForward.summary?.actual_folds === folds.length &&
    request.initial_capital === expected.initial_capital &&
    request.commission === expected.commission &&
    request.slippage_pct === expected.slippage_pct &&
    request.stop_loss_pct === expected.stop_loss_pct &&
    request.take_profit_pct === expected.take_profit_pct &&
    request.cooldown_bars === expected.cooldown_bars &&
    request.trailing_stop_pct === expected.trailing_stop_pct &&
    request.partial_tp_pct === expected.partial_tp_pct &&
    request.partial_tp_ratio === expected.partial_tp_ratio &&
    request.closed_bars_only === expected.closed_bars_only &&
    (request.data_as_of ?? null) === (result.data_as_of ?? null) &&
    folds.length === requested &&
    summaryCount === folds.length &&
    firstRange !== null &&
    lastRange !== null &&
    firstRange.start <= lastRange.end
  );
}

export function buildStrategyTaskContract(
  form: StrategyForm,
  wfSplits: string,
  result: BacktestResult,
  walkForward: WalkForwardResponse | null,
): StrategyTaskContract {
  const requested = normalizeSplits(wfSplits);
  const folds = walkForward?.folds ?? [];
  const firstRange = parseRange(folds[0]?.oos_range);
  const lastRange = parseRange(folds[folds.length - 1]?.oos_range);
  return {
    contract_version: "STRATEGY_TASK_V3",
    symbol: normalizeSnapshotSymbol(form.symbol),
    strategy_id: form.strategy_id,
    interval: result.request.interval || "1d",
    strategy_params_json: canonicalJson(result.request.params),
    result_id: result.result_id || "",
    workflow_result_id: result.workflow?.result_id || "",
    execution_stage: result.execution_stage || "HISTORICAL_BACKTEST",
    backtest_period: form.period,
    execution: executionSnapshotFromForm(form),
    walk_forward: walkForward
      ? {
          period: walkForward.period ?? form.period,
          requested_splits: walkForward.request.n_splits,
          actual_folds: folds.length,
          out_of_sample_start: firstRange?.start ?? null,
          out_of_sample_end: lastRange?.end ?? null,
          verdict: walkForward.verdict,
          completed_at: walkForward.completed_at ?? null,
        }
      : null,
  };
}
