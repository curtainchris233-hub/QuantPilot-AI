/** QuantPilot AI API client — engine domain module (split from lib/api.ts). */

import {
  ApiError,
  Portfolio,
  Strategy,
  request,
} from "./core";

/* ------------------------------------------- Unified Strategy & Signal Engine v5 API */

export type EngineParamSpec = {
  name: string;
  param_type: "int" | "float" | "bool" | "choice";
  default: number | boolean | string;
  label_zh: string;
  description_zh?: string;
  min_val?: number | null;
  max_val?: number | null;
  step?: number | null;
  choices?: (string | number)[];
  optimizable?: boolean;
};

export type EngineLibraryItem = {
  id: string;
  kind: "strategy_v2" | "dsl_cross_section" | "indicator_v2" | string;
  format: "python" | "dsl_json" | string;
  filename?: string;
  code_hash: string;
  name_zh: string;
  summary_plain_zh: string;
  category: string;
  suitable_market?: string;
  risk_note_zh?: string;
  params: EngineParamSpec[];
  dsl_spec?: Record<string, unknown>;
  default_universe?: string;
  benchmark_symbol?: string;
  source_code: string;
};

export type EngineLibraryResponse = {
  strategies_count: number;
  indicators_count: number;
  strategies: EngineLibraryItem[];
  indicators: EngineLibraryItem[];
};

export type EngineUniverseGroup = {
  id: string;
  group_id: number;
  label_zh: string;
  count: number;
  symbols: string[];
  description_zh: string;
};

export type EngineUniversesResponse = {
  watchlist_total: number;
  watchlist_groups: EngineUniverseGroup[];
};

export type EngineSourceItem = {
  id: number;
  name_zh: string;
  kind: string;
  category: string;
  summary_plain_zh?: string | null;
  template_id?: string | null;
  universe_ref: string;
  benchmark_symbol: string;
  source_code: string;
  code_hash: string;
  params: Record<string, unknown>;
  manifest?: Record<string, unknown> | null;
  lifecycle_status: string;
  created_at?: string | null;
  updated_at?: string | null;
};

export type EngineCompileResponse = {
  valid: boolean;
  kind: string;
  code_hash?: string | null;
  manifest?: Record<string, unknown> | null;
  params: EngineParamSpec[];
  referenced_fields: string[];
  message_zh: string;
};

export type EngineDslEvaluateResponse = {
  name_zh: string;
  universe_ref: string;
  universe_label_zh: string;
  filter: string;
  order_by: string;
  top_n: number;
  rebalance: string;
  weight_scheme: string;
  total_evaluated: number;
  passed_filter_count: number;
  selected_count: number;
  selected: {
    rank: number;
    symbol: string;
    name: string;
    close: number | null;
    score: number | null;
    target_weight_pct: number;
    features: Record<string, number | null>;
  }[];
  rejected_sample: { symbol: string; name: string; close: number | null }[];
  referenced_fields: string[];
  as_of: string;
  scope_mode?: "limited" | "full" | string | null;
  scope_limit?: number | null;
  universe_scope?: EngineUniverseScope;
  coverage?: EngineDataCoverage;
  result_status?: string | null;
  result_status_zh?: string | null;
  zero_hit_reason_zh?: string | null;
};

export type EngineIndicatorPreviewResponse = {
  symbol: string;
  interval: string;
  code_hash: string;
  name_zh: string;
  description_zh: string;
  params: Record<string, unknown>;
  param_specs: EngineParamSpec[];
  bar_count: number;
  bar_dates?: string[];
  plots: { name: string; overlay: boolean; color: string; values: (number | null)[] }[];
  signals: {
    bar_index: number;
    bar_label: string;
    signal_type: string;
    price: number;
    label_zh: string;
    reason_zh: string;
  }[];
  latest_signals: {
    bar_index: number;
    bar_label: string;
    signal_type: string;
    price: number;
    label_zh: string;
    reason_zh: string;
  }[];
  summary: Record<string, unknown>;
};

export type EnginePatternItem = {
  key: string;
  label_zh: string;
  bias: "BULL" | "BEAR" | "NEUTRAL" | string;
  desc_zh: string;
};

export type EnginePatternGroup = {
  id: string;
  label_zh: string;
  description_zh: string;
  patterns: EnginePatternItem[];
};

export type EnginePatternCatalogResponse = {
  total_patterns: number;
  groups: EnginePatternGroup[];
};

export type EnginePatternScanResponse = {
  universe_ref: string;
  universe_label_zh: string;
  pattern_keys: string[];
  pattern_labels_zh: string[];
  match_mode: string;
  symbols_scanned: number;
  matched_count: number;
  items: {
    symbol: string;
    name: string;
    bar_date: string;
    close: number;
    change_pct: number;
    volume_ratio: number | null;
    matched_keys: string[];
    matched_labels_zh: string[];
    all_active_patterns: { key: string; label_zh: string; bias: string }[];
  }[];
  as_of: string;
};

export type EngineSignalConfigItem = {
  signal_id: string;
  name_zh: string;
  direction: "BUY" | "EXIT_RISK" | string;
  category_zh: string;
  summary_plain_zh: string;
  invalidation_template_zh: string;
  config_source: string;
  params: Record<string, number | boolean | string>;
  default_params: Record<string, number | boolean | string>;
  param_specs: EngineParamSpec[];
  rule_plain_zh: string;
  note_zh?: string | null;
  oos_win_rate_pct?: number | null;
  oos_profit_factor?: number | null;
  updated_at?: string | null;
};

export type EngineSignalScanHit = {
  symbol: string;
  name: string;
  signal_id: string;
  signal_name_zh: string;
  direction: string;
  category_zh: string;
  trigger_date: string;
  latest_date: string;
  price: number;
  change_pct: number;
  invalidation_ref_price: number;
  rule_plain_zh: string;
  invalidation_hint_zh: string;
  config_source: string;
};

export type EngineSignalScanResponse = {
  universe_ref: string;
  universe_label_zh: string;
  signal_ids: string[];
  symbols_scanned: number;
  hit_count: number;
  configs: Record<string, EngineSignalConfigItem>;
  hits: EngineSignalScanHit[];
  as_of: string;
};

export type EngineSignalMarkerItem = {
  signal_id: string;
  signal_name_zh: string;
  direction: "BUY" | "EXIT_RISK" | string;
  bar_index: number;
  bar_date: string;
  price: number;
  rule_plain_zh: string;
  invalidation_hint_zh: string;
  config_source: string;
};

export type EngineSignalMarkersResponse = {
  symbol: string;
  interval: string;
  signal_id: string;
  name_zh: string;
  direction: string;
  config: EngineSignalConfigItem;
  count: number;
  markers: EngineSignalMarkerItem[];
};

export type EngineSignalHorizonStat = {
  horizon_days: number;
  sample_count: number;
  win_rate_pct: number | null;
  win_rate_sample_sufficient: boolean;
  min_win_rate_samples: number;
  avg_return_pct: number | null;
  median_return_pct: number | null;
  profit_factor: number | null;
};

export type EngineSignalBacktestResponse = {
  signal_id?: string | null;
  pattern_keys: string[];
  universe_ref: string;
  universe_label_zh: string;
  direction: string;
  rule_label_zh: string;
  rule_plain_zh: string;
  config?: EngineSignalConfigItem | null;
  symbols_requested: number;
  symbols_evaluated: number;
  total_events: number;
  primary_horizon: number;
  horizons: Record<string, EngineSignalHorizonStat>;
  avg_mfe_10d_pct: number | null;
  avg_mae_10d_pct: number | null;
  grade: string;
  verdict_plain_zh: string;
  equity_curve: { date: string; equity: number; symbol: string }[];
  recent_events: {
    symbol: string;
    signal_date: string;
    entry_date: string;
    entry_price: number;
    returns: Record<string, number>;
    mfe_10d_pct: number | null;
    mae_10d_pct: number | null;
  }[];
};

export type EngineSignalOptimizeResponse = {
  signal_id: string;
  name_zh: string;
  universe_ref: string;
  universe_label_zh: string;
  symbols_evaluated: number;
  primary_horizon: number;
  is_fraction: number;
  trials_evaluated: number;
  min_oos_samples_for_improvement: number;
  baseline: {
    params: Record<string, number | boolean | string>;
    rule_plain_zh: string;
    is_stats: EngineSignalHorizonStat;
    oos_stats: EngineSignalHorizonStat;
    oos_score: number;
  };
  best_candidate?: {
    params: Record<string, number | boolean | string>;
    rule_plain_zh: string;
    is_score: number;
    oos_score: number;
    is_samples: number;
    is_win_rate_pct: number | null;
    is_win_rate_sample_sufficient: boolean;
    is_avg_return_pct: number | null;
    is_profit_factor: number | null;
    oos_samples: number;
    oos_win_rate_pct: number | null;
    oos_win_rate_sample_sufficient: boolean;
    oos_avg_return_pct: number | null;
    oos_profit_factor: number | null;
  } | null;
  improved_oos: boolean;
  applied: boolean;
  active_config: EngineSignalConfigItem;
  summary_plain_zh: string;
};

export type EngineSignalSubscriptionItem = {
  id: number;
  name_zh: string;
  source_kind: string;
  source_ref: string;
  universe_ref: string;
  custom_symbols: string[];
  timeframe: string;
  /** 订阅固化的股票池范围：limited = 按顺序取前 scope_limit 只，full = 标的池全量。 */
  scope_mode?: "limited" | "full" | string | null;
  scope_limit?: number | null;
  params: Record<string, unknown>;
  channels: string[];
  status: "RUNNING" | "PAUSED" | string;
  total_runs: number;
  total_triggers: number;
  last_evaluated_at?: string | null;
  last_attempt_at?: string | null;
  last_success_at?: string | null;
  last_failure_at?: string | null;
  last_run_status?: "NEVER_RUN" | "RUNNING" | "SUCCEEDED" | "FAILED" | string;
  last_error_zh?: string | null;
  consecutive_failures?: number;
  next_run_at?: string | null;
  last_summary_zh?: string | null;
  /** 条件规则提醒的版本冻结状态（FROZEN / LEGACY_LIVE_SOURCE / NOT_APPLICABLE）。 */
  snapshot_status?: string | null;
  snapshot_code_hash?: string | null;
  snapshot_source_updated_at?: string | null;
  strategy_source_updated_at?: string | null;
  strategy_source_code_hash?: string | null;
  strategy_source_available?: boolean;
  snapshot_outdated?: boolean | null;
};

export type EngineSignalTriggerItem = {
  id: number;
  subscription_id: number | null;
  source_kind: string;
  source_ref: string;
  symbol: string;
  symbol_name: string;
  direction: string;
  trigger_price: number | null;
  bar_label: string | null;
  title_zh: string;
  reason_zh: string | null;
  invalidation_hint_zh: string | null;
  metadata: Record<string, unknown>;
  created_at: string | null;
  timeframe?: string | null;
};

/** 一次计算真实使用的股票池范围（请求数、实际数、排除数、成分哈希）。 */
export type EngineUniverseScope = {
  scope_id: string;
  requested_ref: string;
  normalized_ref: string;
  source: string;
  scope_mode: "limited" | "full" | string;
  requested_limit: number | null;
  capability_ceiling: number;
  raw_count: number;
  normalized_count: number;
  resolved_count: number;
  excluded_by_limit: number;
  truncated: boolean;
  label_zh: string;
  scope_statement_zh: string;
  members_hash: string;
  normalized_hash: string;
  resolved_at: string;
  members?: string[];
};

/** 数据覆盖：区分缺行情、预热不足与真实零命中。 */
export type EngineDataCoverage = {
  symbols_requested?: number;
  symbols_with_bars?: number;
  symbols_missing_bars?: number;
  symbols_missing_bars_sample?: string[];
  symbols_warmup_insufficient?: number;
  symbols_warmup_insufficient_sample?: string[];
  symbols_evaluated?: number;
  result_status?: string | null;
  result_status_zh?: string | null;
  zero_hit_reason_zh?: string | null;
};

export type EngineSubscriptionsListResponse = {
  count: number;
  running_count: number;
  subscriptions: EngineSignalSubscriptionItem[];
  recent_triggers: EngineSignalTriggerItem[];
};

export function fetchEngineLibrary(kind = "all"): Promise<EngineLibraryResponse> {
  return request<EngineLibraryResponse>(`/api/engine/library?kind=${encodeURIComponent(kind)}`, {
    timeoutMs: 15_000,
  });
}

export function fetchEngineUniverses(): Promise<EngineUniversesResponse> {
  return request<EngineUniversesResponse>("/api/engine/universes", { timeoutMs: 15_000 });
}

export function fetchEngineSources(kind?: string): Promise<{ count: number; items: EngineSourceItem[] }> {
  const qs = kind ? `?kind=${encodeURIComponent(kind)}` : "";
  return request(`/api/engine/sources${qs}`, { timeoutMs: 15_000 });
}

export function createEngineSource(payload: Record<string, unknown>): Promise<EngineSourceItem> {
  return request<EngineSourceItem>("/api/engine/sources", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 25_000,
  });
}

export function updateEngineSource(sourceId: number, payload: Record<string, unknown>): Promise<EngineSourceItem> {
  return request<EngineSourceItem>(`/api/engine/sources/${sourceId}`, {
    method: "PUT",
    body: JSON.stringify(payload),
    timeoutMs: 25_000,
  });
}

export function deleteEngineSource(sourceId: number): Promise<{ deleted: boolean; id: number }> {
  return request(`/api/engine/sources/${sourceId}`, { method: "DELETE" });
}

export function compileEngineSource(payload: {
  kind: string;
  source_code?: string;
  dsl_spec?: Record<string, unknown>;
  params?: Record<string, unknown>;
}): Promise<EngineCompileResponse> {
  return request<EngineCompileResponse>("/api/engine/compile", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 25_000,
  });
}

export function evaluateEngineDsl(payload: {
  name_zh?: string;
  universe?: string;
  filter: string;
  order_by: string;
  top_n?: number;
  rebalance?: string;
  weight_scheme?: string;
  scope_mode?: "limited" | "full";
  scope_limit?: number;
  max_symbols?: number;
}): Promise<EngineDslEvaluateResponse> {
  return request<EngineDslEvaluateResponse>("/api/engine/dsl/evaluate", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 60_000,
  });
}

export function previewEngineIndicator(payload: {
  symbol: string;
  template_id?: string;
  source_code?: string;
  period?: string;
  interval?: string;
  params?: Record<string, unknown>;
  bars?: {
    date?: string;
    label?: string;
    time?: string | number;
    open: number;
    high: number;
    low: number;
    close: number;
    volume?: number;
  }[];
}): Promise<EngineIndicatorPreviewResponse> {
  return request<EngineIndicatorPreviewResponse>("/api/engine/indicators/preview", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 30_000,
  });
}

export function fetchEnginePatterns(): Promise<EnginePatternCatalogResponse> {
  return request<EnginePatternCatalogResponse>("/api/engine/patterns", { timeoutMs: 15_000 });
}

export function scanEnginePatterns(payload: {
  universe_ref?: string;
  pattern_keys: string[];
  match_mode?: "AND" | "OR";
  max_symbols?: number;
}): Promise<EnginePatternScanResponse> {
  return request<EnginePatternScanResponse>("/api/engine/patterns/scan", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 60_000,
  });
}

export function fetchEngineSignalsCatalog(): Promise<{ count: number; signals: EngineSignalConfigItem[] }> {
  return request("/api/engine/signals/catalog", { timeoutMs: 15_000 });
}

export function fetchEngineSignalMarkers(
  signalId: string,
  payload: { symbol: string; period: string; interval: string; limit?: number },
): Promise<EngineSignalMarkersResponse> {
  const qs = new URLSearchParams({
    symbol: payload.symbol,
    period: payload.period,
    interval: payload.interval,
    limit: String(payload.limit ?? 80),
  });
  return request<EngineSignalMarkersResponse>(
    `/api/engine/signals/${encodeURIComponent(signalId)}/markers?${qs.toString()}`,
    { timeoutMs: 30_000 },
  );
}

export function saveEngineSignalConfig(
  signalId: string,
  payload: {
    params: Record<string, unknown>;
    source?: string;
    note_zh?: string;
    oos_win_rate_pct?: number | null;
    oos_profit_factor?: number | null;
  },
): Promise<EngineSignalConfigItem> {
  return request<EngineSignalConfigItem>(`/api/engine/signals/${encodeURIComponent(signalId)}/config`, {
    method: "PUT",
    body: JSON.stringify(payload),
    timeoutMs: 15_000,
  });
}

export function resetEngineSignalConfig(signalId: string): Promise<EngineSignalConfigItem> {
  return request<EngineSignalConfigItem>(`/api/engine/signals/${encodeURIComponent(signalId)}/config`, {
    method: "DELETE",
    timeoutMs: 15_000,
  });
}

export function scanEngineSignals(payload: {
  universe_ref?: string;
  signal_ids?: string[];
  recent_bars?: number;
  max_symbols?: number;
}): Promise<EngineSignalScanResponse> {
  return request<EngineSignalScanResponse>("/api/engine/signals/scan", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 60_000,
  });
}

export function backtestEngineSignal(payload: {
  signal_id?: string;
  pattern_keys?: string[];
  match_mode?: "AND" | "OR";
  universe_ref?: string;
  param_overrides?: Record<string, unknown>;
  primary_horizon?: number;
  period?: string;
  max_symbols?: number;
}): Promise<EngineSignalBacktestResponse> {
  return request<EngineSignalBacktestResponse>("/api/engine/signals/backtest", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 60_000,
  });
}

export function optimizeEngineSignal(payload: {
  signal_id: string;
  universe_ref?: string;
  tune_params?: string[];
  primary_horizon?: number;
  auto_apply?: boolean;
  max_symbols?: number;
}): Promise<EngineSignalOptimizeResponse> {
  return request<EngineSignalOptimizeResponse>("/api/engine/signals/optimize", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 90_000,
  });
}

export function fetchEngineSubscriptions(): Promise<EngineSubscriptionsListResponse> {
  return request<EngineSubscriptionsListResponse>("/api/engine/subscriptions", { timeoutMs: 15_000 });
}

export function createEngineSubscription(payload: {
  name_zh?: string;
  source_kind: string;
  source_ref: string;
  universe_ref: string;
  custom_symbols?: string[];
  timeframe?: string;
  scope_mode?: "limited" | "full";
  scope_limit?: number;
  params?: Record<string, unknown>;
  channels?: string[];
}): Promise<EngineSignalSubscriptionItem> {
  return request<EngineSignalSubscriptionItem>("/api/engine/subscriptions", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 15_000,
  });
}

export function updateEngineSubscription(
  subId: number,
  payload: {
    status?: "RUNNING" | "PAUSED";
    name_zh?: string;
    universe_ref?: string;
    timeframe?: string;
    scope_mode?: "limited" | "full";
    scope_limit?: number;
    refresh_strategy_snapshot?: boolean;
  },
): Promise<EngineSignalSubscriptionItem> {
  return request<EngineSignalSubscriptionItem>(`/api/engine/subscriptions/${subId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
    timeoutMs: 15_000,
  });
}

export function deleteEngineSubscription(subId: number): Promise<{ deleted: boolean; id: number }> {
  return request(`/api/engine/subscriptions/${subId}`, { method: "DELETE" });
}

export type EngineSubscriptionTestResponse = {
  subscription: EngineSignalSubscriptionItem;
  universe_ref: string;
  universe_label_zh: string;
  universe_scope?: EngineUniverseScope;
  coverage?: EngineDataCoverage;
  symbols_scanned: number;
  triggered_count: number;
  new_trigger_count: number;
  duplicate_trigger_count: number;
  triggers: EngineSignalTriggerItem[];
  summary_plain_zh: string;
};

export function testEngineSubscription(subId: number): Promise<EngineSubscriptionTestResponse> {
  return request(`/api/engine/subscriptions/${subId}/test`, {
    method: "POST",
    timeoutMs: 60_000,
  });
}

export type EngineSubscriptionTriggersResponse = {
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
  filters: Record<string, unknown>;
  triggers: EngineSignalTriggerItem[];
};

/**
 * 按订阅 / 标的 / 日期范围查询真实触发记录。
 *
 * 图表不能依赖「全局最近 40 条」：账户一忙，较早但仍在图上的触发就会消失。
 */
export function fetchEngineSubscriptionTriggers(
  subId: number,
  params: { symbol?: string; start?: string; end?: string; limit?: number; offset?: number } = {},
): Promise<EngineSubscriptionTriggersResponse> {
  const search = new URLSearchParams();
  if (params.symbol) search.set("symbol", params.symbol);
  if (params.start) search.set("start", params.start);
  if (params.end) search.set("end", params.end);
  if (typeof params.limit === "number") search.set("limit", String(params.limit));
  if (typeof params.offset === "number") search.set("offset", String(params.offset));
  const qs = search.toString();
  return request<EngineSubscriptionTriggersResponse>(
    `/api/engine/subscriptions/${subId}/triggers${qs ? `?${qs}` : ""}`,
    { timeoutMs: 15_000 },
  );
}

/* ------------------------------------------- v5.0 Phase 3: Portfolio Backtest, Evolution & Versions */

export type EnginePortfolioMetrics = {
  initial_capital: number;
  final_equity: number;
  total_return_pct: number;
  gross_return_pct: number;
  cost_drag_pct: number;
  benchmark_symbol: string;
  benchmark_return_pct: number;
  excess_return_pct: number;
  cagr_pct: number;
  annual_volatility_pct: number;
  sharpe_ratio: number;
  sortino_ratio: number;
  calmar_ratio: number;
  max_drawdown_pct: number;
  max_drawdown_duration_days: number;
  win_rate_pct: number;
  profit_factor: number;
  trade_count: number;
  closed_trade_count: number;
  rebalance_count: number;
  avg_holdings: number;
  annual_turnover_pct: number;
  total_fees: number;
  total_slippage: number;
};

export type EnginePortfolioBacktestResponse = {
  name_zh: string;
  kind: string;
  code_hash: string;
  universe_ref: string;
  universe_label_zh?: string | null;
  symbols_evaluated: number;
  symbols_skipped: number;
  markets: string[];
  start_date: string;
  end_date: string;
  trading_days: number;
  rebalance: string;
  top_n: number;
  weight_scheme: string;
  params: Record<string, unknown>;
  realistic_costs: boolean;
  metrics: EnginePortfolioMetrics;
  execution_diagnostics: {
    execution_model_version?: string;
    suspended_skips?: number;
    limit_locked_skips?: number;
    t_plus_one_skips?: number;
    stop_loss_exits?: number;
    partial_fills_count?: number;
    gap_stop_fills_count?: number;
  };
  plain_summary_zh: string;
  disclosures_zh: string[];
  equity_curve: {
    date: string;
    equity: number;
    benchmark: number;
    drawdown_pct: number;
    cash_pct: number;
    holdings_count: number;
  }[];
  monthly_returns: { year: number; month: number; ym: string; return_pct: number }[];
  symbol_contributions: {
    symbol: string;
    trades: number;
    realized_pnl: number;
    unrealized_pnl: number;
    total_pnl: number;
    return_contrib_pct: number;
  }[];
  rebalance_history: {
    date: string;
    holdings_count: number;
    buys: string[];
    sells: string[];
    turnover_pct: number;
    cash_weight_pct: number;
    target_symbols: string[];
  }[];
  trades: {
    date: string;
    symbol: string;
    side: "BUY" | "SELL" | string;
    qty: number;
    price: number;
    notional: number;
    fee: number;
    slippage: number;
    realized_pnl: number | null;
    reason: string;
  }[];
  current_holdings: {
    symbol: string;
    qty: number;
    avg_cost: number;
    last_price: number;
    market_value: number;
    weight_pct: number;
  }[];
  cost_stress_2x?: EngineCostStress2x | null;
  trial_uid?: string | null;
  evidence_governance?: {
    experiment_uid?: string | null;
    dataset_scope_fingerprint?: string | null;
    dataset_content_fingerprint?: string | null;
    data_source?: string | null;
    data_as_of?: string | null;
    evidence_config?: Record<string, unknown>;
    execution_config?: Record<string, unknown>;
  } | null;
};

export type EngineCostStress2x = {
  base_cost_multiplier: number;
  stress_cost_multiplier: number;
  net_return_1x_pct: number;
  net_return_2x_pct: number;
  return_erosion_pct: number;
  sharpe_1x: number;
  sharpe_2x: number;
  cost_drag_1x_pct: number;
  cost_drag_2x_pct: number;
  survives_2x_cost: boolean;
  summary_plain_zh: string;
};

export type EngineTrialGovernance = {
  experiment_uid?: string | null;
  dataset_fingerprint: string;
  dataset_content_fingerprint?: string | null;
  data_source?: string | null;
  data_as_of?: string | null;
  evidence_config?: Record<string, unknown> | null;
  prior_holdout_unseals: number;
  cumulative_trials_on_dataset: number;
  holdout_polluted: boolean;
  warning_zh?: string | null;
};

export type EngineEvolutionLeaderboardRow = {
  rank: number;
  is_baseline: boolean;
  params: Record<string, unknown>;
  robustness_score: number;
  decay_ratio: number;
  is_return_pct: number;
  is_sharpe: number;
  oos_return_pct: number;
  oos_sharpe: number;
  oos_max_drawdown_pct: number;
  oos_trades: number;
  holdout_return_pct: number | null;
  holdout_sharpe: number | null;
  holdout_max_drawdown_pct: number | null;
  verdict: "PASS" | "WARN" | "REJECT" | string | null;
  verdict_summary_zh: string | null;
};

export type EngineEvolutionRunResponse = {
  name_zh: string;
  kind: string;
  code_hash: string;
  universe_ref: string;
  universe_label_zh?: string | null;
  symbols_evaluated: number;
  search_method: string;
  trials_evaluated: number;
  windows: {
    in_sample: { start: string; end: string };
    out_of_sample: { start: string; end: string };
    holdout_blind: { start: string; end: string };
  };
  verdict: "PASS" | "WARN" | "REJECT" | string;
  verdict_summary_zh: string;
  cost_stress_2x?: EngineCostStress2x | null;
  trial_governance?: EngineTrialGovernance | null;
  champion: {
    params: Record<string, unknown>;
    robustness_score: number;
    decay_ratio: number;
    is_metrics: EnginePortfolioMetrics;
    oos_metrics: EnginePortfolioMetrics;
    holdout_metrics: EnginePortfolioMetrics;
    verdict: string;
    verdict_summary_zh: string;
  };
  baseline: {
    params: Record<string, unknown>;
    robustness_score: number;
    is_metrics: EnginePortfolioMetrics;
    oos_metrics: EnginePortfolioMetrics;
    holdout_metrics: EnginePortfolioMetrics | null;
    verdict: string | null;
  };
  leaderboard: EngineEvolutionLeaderboardRow[];
  champion_backtest: EnginePortfolioBacktestResponse;
};

export type EngineStrategyVersionItem = {
  id: number;
  source_id?: number | null;
  template_id?: string | null;
  version_tag: string;
  name_zh: string;
  kind: string;
  universe_ref: string;
  benchmark_symbol: string;
  code_hash: string;
  source_code_snapshot: string;
  params: Record<string, unknown>;
  metrics_is?: EnginePortfolioMetrics | null;
  metrics_oos?: EnginePortfolioMetrics | null;
  metrics_holdout?: EnginePortfolioMetrics | null;
  metrics_full?: EnginePortfolioMetrics | null;
  evidence_run_id?: string | null;
  evidence_dataset_fingerprint?: string | null;
  evidence_config_fingerprint?: string | null;
  evidence_config?: Record<string, unknown> | null;
  evidence_execution_config_fingerprint?: string | null;
  evidence_execution_config?: Record<string, unknown> | null;
  evidence_universe_symbols?: string[];
  evidence_data_source?: string | null;
  evidence_data_as_of?: string | null;
  verdict: "PASS" | "WARN" | "REJECT" | string;
  verdict_summary_zh?: string | null;
  lifecycle_status: "VALIDATED" | "SIGNAL_TRACKING" | "PAPER" | "LIVE" | "RETIRED" | string;
  note_zh?: string | null;
  is_archived: boolean;
  created_at?: string | null;
  updated_at?: string | null;
};

export function runEnginePortfolioBacktest(
  payload: Record<string, unknown>,
): Promise<EnginePortfolioBacktestResponse> {
  return request<EnginePortfolioBacktestResponse>("/api/engine/backtest/portfolio", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 90_000,
  });
}

export function runEngineStrategyEvolution(
  payload: Record<string, unknown>,
): Promise<EngineEvolutionRunResponse> {
  return request<EngineEvolutionRunResponse>("/api/engine/evolution/run", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 120_000,
  });
}

export function fetchEngineVersions(params?: {
  include_archived?: boolean;
  kind?: string;
}): Promise<{ count: number; items: EngineStrategyVersionItem[] }> {
  const qs = new URLSearchParams();
  if (params?.include_archived) qs.set("include_archived", "true");
  if (params?.kind) qs.set("kind", params.kind);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request(`/api/engine/versions${suffix}`, { timeoutMs: 15_000 });
}

export function freezeEngineStrategyVersion(
  payload: Record<string, unknown>,
): Promise<EngineStrategyVersionItem> {
  return request<EngineStrategyVersionItem>("/api/engine/versions", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 20_000,
  });
}

export function updateEngineStrategyVersion(
  versionId: number,
  payload: { note_zh?: string; is_archived?: boolean; lifecycle_status?: string },
): Promise<EngineStrategyVersionItem> {
  return request<EngineStrategyVersionItem>(`/api/engine/versions/${versionId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
    timeoutMs: 15_000,
  });
}

/* ------------------------------------------- v5.3 / Phase 4: Deployments, Formal Signals & Virtual Accounts */

export type EngineDeploymentItem = {
  id: number;
  name_zh: string;
  version_id: number;
  version_tag: string;
  version_verdict?: string | null;
  evidence_verified: boolean;
  evidence_issue?: string | null;
  evidence_summary_zh?: string | null;
  evidence_run_id?: string | null;
  evidence_execution_config_fingerprint?: string | null;
  evidence_universe_symbols: string[];
  code_hash?: string | null;
  kind?: string | null;
  mode: "RESEARCH_OBSERVE" | "FORMAL_NOTIFY" | "VIRTUAL_PAPER" | string;
  classification: "FORMAL" | "RESEARCH_OBSERVE" | string;
  universe_ref: string;
  benchmark_symbol: string;
  timeframe: string;
  initial_capital: number;
  cash: number;
  current_equity: number;
  total_return_pct: number;
  peak_equity: number;
  max_drawdown_pct: number;
  max_allowed_dd_pct: number;
  realistic_costs: boolean;
  status: "RUNNING" | "PAUSED" | "DATA_BLOCKED" | "STOPPED" | string;
  guardian_state: "HEALTHY" | "WATCH" | "PAUSED_BY_GUARDIAN" | "RETIRED" | string;
  guardian_reason_zh?: string | null;
  last_watermark_date?: string | null;
  total_evaluations: number;
  total_signals: number;
  total_virtual_trades: number;
  last_evaluated_at?: string | null;
  last_summary_zh?: string | null;
  is_archived: boolean;
  account_currency?: string | null;
  equity_usd?: number | null;
  equity_cny?: number | null;
  created_at?: string | null;
  updated_at?: string | null;
};

export type EngineDeploymentListResponse = {
  count: number;
  running_count: number;
  guardian_alert_count: number;
  items: EngineDeploymentItem[];
};

export type EngineFormalSignalItem = {
  id: number;
  signal_uid: string;
  deployment_id: number;
  version_id: number;
  version_tag: string;
  strategy_name_zh: string;
  classification: "FORMAL" | "RESEARCH_OBSERVE" | string;
  classification_at_emit?: string | null;
  symbol: string;
  symbol_name: string;
  market: string;
  timeframe: string;
  bar_date: string;
  valid_until_date: string;
  action: "ENTRY" | "INCREASE" | "REDUCE" | "EXIT" | "RISK_STOP" | string;
  prev_weight_pct: number;
  target_weight_pct: number;
  reference_price: number;
  price_kind: string;
  invalidation_price?: number | null;
  data_quality: string;
  opportunity_status: "NEW" | "ACTIVE" | "EXPIRED" | "SUPERSEDED" | "REVOKED" | string;
  execution_status: string;
  delivery_status: string;
  outcome_status: "PENDING_WINDOW" | "PARTIAL" | "EVALUATED" | "MISSING_DATA" | string;
  entry_eval_price?: number | null;
  ret_1d_pct?: number | null;
  ret_5d_pct?: number | null;
  ret_20d_pct?: number | null;
  mfe_20d_pct?: number | null;
  mae_20d_pct?: number | null;
  reason_zh: string;
  data_source?: string | null;
  classification_reason_zh?: string | null;
  detail_5part: {
    why_triggered_zh?: string;
    reliability_zh?: string;
    how_to_observe_zh?: string;
    account_plan_zh?: string;
    posterior_outcome_zh?: string;
  };
  created_at?: string | null;
  updated_at?: string | null;
};

export type EngineFormalSignalsListResponse = {
  count: number;
  total_count?: number;
  offset?: number;
  limit?: number;
  has_more?: boolean;
  scope_total_count?: number;
  formal_active_count: number;
  research_active_count: number;
  today_new_count?: number;
  valid_now_count?: number;
  expired_count?: number;
  lifecycle_counts?: Record<string, number>;
  status_counts?: Record<string, number>;
  stale_active_reclassified_expired?: number;
  as_of?: string | null;
  timezone_policy_zh?: string | null;
  posterior_stats: {
    evaluated_5d_count?: number;
    win_rate_5d_pct?: number | null;
    avg_ret_5d_pct?: number | null;
    evaluated_20d_count?: number;
    win_rate_20d_pct?: number | null;
    avg_ret_20d_pct?: number | null;
  };
  items: EngineFormalSignalItem[];
};

export type EngineVirtualAccountResponse = {
  deployment: EngineDeploymentItem;
  positions: {
    symbol: string;
    market: string;
    currency: string;
    quantity: number;
    avg_entry_price: number;
    last_price: number;
    market_value: number;
    actual_weight_pct: number;
    target_weight_pct: number;
    realized_pnl: number;
    unrealized_pnl: number;
    last_buy_date?: string | null;
  }[];
  orders: {
    id: number;
    order_uid: string;
    signal_id?: number | null;
    symbol: string;
    market: string;
    side: "BUY" | "SELL" | string;
    signal_bar_date: string;
    filled_bar_date?: string | null;
    desired_qty: number;
    filled_qty: number;
    reference_close_price: number;
    raw_open_price?: number | null;
    fill_price?: number | null;
    notional: number;
    fee: number;
    slippage_cost: number;
    slippage_bps?: number | null;
    gap_plus_slip_bps?: number | null;
    realized_pnl?: number | null;
    status: string;
    reason_zh?: string | null;
  }[];
  equity_curve: {
    date: string;
    cash: number;
    holdings_value: number;
    equity: number;
    benchmark: number;
    drawdown_pct: number;
    holdings_count: number;
  }[];
  signals: EngineFormalSignalItem[];
  disclosures_zh: string[];
};

export type EngineDeviationOwnershipAuditResponse = {
  virtual_execution_audit: {
    total_orders?: number;
    filled_count?: number;
    rejected_count?: number;
    avg_open_slippage_bps?: number | null;
    max_open_slippage_bps?: number | null;
    avg_signal_to_fill_bps?: number | null;
    rejection_breakdown?: Record<string, number>;
  };
  oms_strategy_slippage: {
    strategy_id: string;
    fills_count: number;
    avg_adverse_slippage_bps: number;
    worst_adverse_slippage_bps: number;
    drift_warning: boolean;
  }[];
  recent_oms_fills: {
    order_id: number;
    account_id: number;
    strategy_id: string;
    symbol: string;
    side: string;
    filled_qty: number;
    reference_price: number;
    filled_avg_price: number;
    adverse_slippage_bps: number;
    environment: string;
  }[];
  position_ownership: {
    account_id: number;
    symbol: string;
    strategy_id: string;
    is_manual_protected: boolean;
    quantity: number;
    avg_entry_price: number;
    realized_pnl: number;
  }[];
  guardian_alerts: {
    deployment_id: number;
    name_zh: string;
    guardian_state: string;
    max_drawdown_pct: number;
    max_allowed_dd_pct: number;
    reason_zh?: string | null;
  }[];
};

export function fetchEngineDeployments(params?: {
  include_archived?: boolean;
  status?: string;
}): Promise<EngineDeploymentListResponse> {
  const qs = new URLSearchParams();
  if (params?.include_archived) qs.set("include_archived", "true");
  if (params?.status) qs.set("status", params.status);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request(`/api/engine/deployments${suffix}`, { timeoutMs: 15_000 });
}

export function createEngineDeployment(payload: {
  version_id: number;
  name_zh?: string;
  mode?: "RESEARCH_OBSERVE" | "FORMAL_NOTIFY" | "VIRTUAL_PAPER";
  universe_ref?: string;
  benchmark_symbol?: string;
  initial_capital?: number;
  max_allowed_dd_pct?: number;
  realistic_costs?: boolean;
}): Promise<EngineDeploymentItem> {
  return request<EngineDeploymentItem>("/api/engine/deployments", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 20_000,
  });
}

export function updateEngineDeployment(
  deploymentId: number,
  payload: {
    name_zh?: string;
    status?: string;
    guardian_state?: string;
    max_allowed_dd_pct?: number;
    is_archived?: boolean;
  },
): Promise<EngineDeploymentItem> {
  return request<EngineDeploymentItem>(`/api/engine/deployments/${deploymentId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
    timeoutMs: 15_000,
  });
}

export function stepEngineDeployment(
  deploymentId: number,
  payload?: { lookback_bars?: number; enforce_freshness?: boolean },
): Promise<{
  deployment: EngineDeploymentItem;
  processed_bars: number;
  already_up_to_date: boolean;
  skipped_paused?: boolean;
  data_blocked: boolean;
  new_signals_count: number;
  filled_virtual_orders: number;
  new_signals: EngineFormalSignalItem[];
  data_source?: string | null;
  classification?: string | null;
  evidence_verified?: boolean;
  evidence_execution_config_fingerprint?: string | null;
  universe_freshness?: {
    reference_date?: string | null;
    max_stale_days: number;
    issues: Array<{
      symbol: string;
      latest_bar_date?: string | null;
      lag_days?: number | null;
      issue: "MISSING_BARS" | "STALE_BARS" | "INVALID_BAR_DATE" | "INVALID_REFERENCE_DATE";
    }>;
  };
  summary_plain_zh: string;
}> {
  return request(`/api/engine/deployments/${deploymentId}/step`, {
    method: "POST",
    body: JSON.stringify(payload || {}),
    timeoutMs: 90_000,
  });
}

export function fetchEngineVirtualAccount(
  deploymentId: number,
): Promise<EngineVirtualAccountResponse> {
  return request<EngineVirtualAccountResponse>(
    `/api/engine/deployments/${deploymentId}/virtual-account`,
    { timeoutMs: 20_000 },
  );
}

export function fetchEngineFormalSignals(params?: {
  classification?: string;
  opportunity_status?: string;
  market?: string;
  symbol?: string;
  before_or_on_date?: string;
  deployment_id?: number;
  action?: string;
  offset?: number;
  limit?: number;
}): Promise<EngineFormalSignalsListResponse> {
  const qs = new URLSearchParams();
  if (params?.classification) qs.set("classification", params.classification);
  if (params?.opportunity_status) qs.set("opportunity_status", params.opportunity_status);
  if (params?.market) qs.set("market", params.market);
  if (params?.symbol) qs.set("symbol", params.symbol);
  if (params?.before_or_on_date) qs.set("before_or_on_date", params.before_or_on_date);
  if (params?.deployment_id !== undefined) qs.set("deployment_id", String(params.deployment_id));
  if (params?.action) qs.set("action", params.action);
  if (params?.offset !== undefined) qs.set("offset", String(params.offset));
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request(`/api/engine/formal-signals${suffix}`, { timeoutMs: 20_000 });
}

export function fetchEngineDeviationAudit(params?: {
  account_id?: number;
  deployment_id?: number;
}): Promise<EngineDeviationOwnershipAuditResponse> {
  const qs = new URLSearchParams();
  if (params?.account_id !== undefined) qs.set("account_id", String(params.account_id));
  if (params?.deployment_id !== undefined) qs.set("deployment_id", String(params.deployment_id));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request(`/api/engine/deployments/deviation-audit${suffix}`, { timeoutMs: 20_000 });
}

/* ------------------------------------------- v5.2 Factor Research Lab & Trial Anti-Pollution Ledger */

export type EngineFactorCatalogItem = {
  factor_id: string;
  name_zh: string;
  family: string;
  family_label_zh: string;
  direction: number;
  direction_label_zh: string;
  unit: string;
  warmup_bars: number;
  supported_markets: string[];
  requires_pit_fundamentals: boolean;
  formula_plain_zh: string;
  economic_rationale_zh: string;
  missing_rule_zh: string;
  dsl_rank_expr: string;
  version: string;
};

export type EngineFactorCatalogResponse = {
  version: string;
  count: number;
  families: { family: string; label_zh: string; count: number }[];
  honesty_pledge_zh: string;
  factors: EngineFactorCatalogItem[];
};

export type EngineFactorQuantileBacktest = {
  quantiles_used: number;
  rebalance_count?: number;
  assumed_one_way_cost_bps?: number;
  buckets: {
    bucket: string;
    bucket_index: number;
    label_zh: string;
    net_return_pct: number;
    gross_return_pct: number;
    cost_drag_pct: number;
    annualized_return_pct: number | null;
    sharpe_ratio: number | null;
    max_drawdown_pct: number;
    avg_rebalance_turnover_pct: number;
  }[];
  equity_curves: Record<string, string | number>[];
  monotonicity_spearman: number | null;
  top_minus_bottom_net_pct: number | null;
  top_bucket_1x_cost_net_pct?: number | null;
  top_bucket_2x_cost_net_pct: number | null;
  survives_2x_cost: boolean;
};

export type EngineFactorReportItem = {
  factor_id: string;
  name_zh: string;
  family: string;
  family_label_zh: string;
  direction: number;
  direction_label_zh: string;
  formula_plain_zh: string;
  economic_rationale_zh?: string;
  dsl_rank_expr: string;
  coverage_pct: number;
  qualified_dates: number;
  total_dates: number;
  primary_horizon: number;
  mean_ic_raw: number | null;
  mean_ic_aligned: number | null;
  std_ic: number | null;
  ic_ir: number | null;
  ic_ir_annualized: number | null;
  t_stat: number | null;
  ic_positive_rate_pct: number | null;
  ic_decay: {
    horizon_days: number;
    sample_dates: number;
    skipped_zero_variance_dates: number;
    mean_ic_raw: number | null;
    mean_ic_aligned: number | null;
    std_ic: number | null;
    ic_ir: number | null;
    ic_ir_annualized: number | null;
    t_stat_neff: number | null;
    ic_positive_rate_pct: number | null;
  }[];
  ic_series: { date: string; ic_aligned: number; cum_ic: number }[];
  quantile_backtest: EngineFactorQuantileBacktest | null;
  lifecycle_state:
    | "RESEARCH_SUPPORTED"
    | "WATCH"
    | "WEAK_OR_NOISY"
    | "EVIDENCE_INSUFFICIENT"
    | "PIT_DATA_REQUIRED"
    | string;
  verdict_label_zh: string;
  plain_verdict_zh: string;
};

export type EngineFactorEvaluateResponse = {
  universe_ref: string;
  universe_label_zh: string;
  symbols_evaluated: number;
  symbols_skipped: number;
  markets: string[];
  start_date: string;
  end_date: string;
  trading_days: number;
  primary_horizon: number;
  quantiles_requested: number;
  rebalance_days: number;
  lifecycle_state: string;
  summary_plain_zh: string;
  disclosures_zh: string[];
  factors: EngineFactorReportItem[];
  correlation_matrix: {
    factor_id: string;
    name_zh: string;
    correlations: Record<string, number | null>;
  }[];
  redundant_pairs: {
    factor_a: string;
    factor_a_zh: string;
    factor_b: string;
    factor_b_zh: string;
    spearman_corr: number;
    warning_zh: string;
  }[];
  suggested_dsl_draft?: {
    name_zh: string;
    universe: string;
    rebalance: string;
    top_n: number;
    weight_scheme: string;
    filter: string;
    order_by: string;
  } | null;
  trial_uid?: string | null;
  saved_experiment_id?: number | null;
  experiment_uid?: string | null;
};

export type EngineSavedFactorStudyItem = {
  id: number;
  experiment_uid: string;
  name_zh: string;
  universe_ref: string;
  universe_label_zh?: string | null;
  factor_ids: string[];
  primary_horizon: number;
  quantiles: number;
  rebalance_days: number;
  start_date?: string | null;
  end_date?: string | null;
  symbols_evaluated: number;
  lifecycle_state: string;
  summary_plain_zh?: string | null;
  suggested_dsl_draft?: Record<string, unknown> | null;
  created_at?: string | null;
};

export type EngineResearchTrialItem = {
  id: number;
  experiment_uid: string;
  run_kind: string;
  name_zh: string;
  kind: string;
  code_hash?: string | null;
  universe_ref: string;
  dataset_fingerprint?: string | null;
  holdout_window_key?: string | null;
  holdout_unsealed: boolean;
  seed: number;
  trials_count: number;
  cost_multiplier: number;
  status: string;
  verdict?: string | null;
  holdout_polluted: boolean;
  summary_zh?: string | null;
  metrics?: Record<string, unknown> | null;
  created_at?: string | null;
};

export type EngineResearchTrialsListResponse = {
  count: number;
  total_parameter_trials: number;
  polluted_count: number;
  failed_or_cancelled_count: number;
  items: EngineResearchTrialItem[];
};

export function fetchEngineFactorsCatalog(): Promise<EngineFactorCatalogResponse> {
  return request<EngineFactorCatalogResponse>("/api/engine/factors/catalog", { timeoutMs: 15_000 });
}

export function evaluateEngineFactors(payload: {
  factor_ids: string[];
  universe_ref?: string;
  custom_symbols?: string[];
  period?: string;
  primary_horizon?: number;
  quantiles?: number;
  rebalance_days?: number;
  max_symbols?: number;
}): Promise<EngineFactorEvaluateResponse> {
  return request<EngineFactorEvaluateResponse>("/api/engine/factors/evaluate", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 90_000,
  });
}

export function fetchSavedEngineFactorStudies(
  limit = 30,
): Promise<{ count: number; items: EngineSavedFactorStudyItem[] }> {
  return request(`/api/engine/factors/studies?limit=${limit}`, { timeoutMs: 15_000 });
}

export function saveEngineFactorStudy(payload: {
  name_zh?: string;
  factor_ids: string[];
  universe_ref?: string;
  period?: string;
  primary_horizon?: number;
  quantiles?: number;
  rebalance_days?: number;
}): Promise<EngineFactorEvaluateResponse> {
  return request<EngineFactorEvaluateResponse>("/api/engine/factors/studies", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 90_000,
  });
}

export function deleteEngineFactorStudy(studyId: number): Promise<{ deleted: boolean; id: number }> {
  return request(`/api/engine/factors/studies/${studyId}`, {
    method: "DELETE",
    timeoutMs: 15_000,
  });
}

export function fetchEngineResearchTrials(params?: {
  universe_ref?: string;
  run_kind?: string;
  limit?: number;
}): Promise<EngineResearchTrialsListResponse> {
  const qs = new URLSearchParams();
  if (params?.universe_ref) qs.set("universe_ref", params.universe_ref);
  if (params?.run_kind) qs.set("run_kind", params.run_kind);
  if (params?.limit !== undefined) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request(`/api/engine/research/trials${suffix}`, { timeoutMs: 15_000 });
}

/* ------------------------------------------- v5.5 Autonomous Shadow Autopilot & Resend Alerts */

export type EngineAutopilotEmailStatus = {
  provider?: string | null;
  configured: boolean;
  ready_to_send: boolean;
  resend_priority: boolean;
  key_source?: "ENV" | "DB_ENCRYPTED" | "NONE" | string;
  env_key_locked?: boolean;
  requires_email_verification_to_modify?: boolean;
  priority_label_zh?: string | null;
  sender_masked?: string | null;
  using_default_resend_from?: boolean;
  sandbox_sender?: boolean;
  sandbox_note_zh?: string | null;
  recipients_masked: string[];
  recipient_count: number;
  delivery_stage?: string | null;
  status_plain_zh: string;
};

export type EngineAutopilotRecentOrder = {
  id: number;
  order_uid: string;
  deployment_id: number;
  deployment_name_zh: string;
  symbol: string;
  market: string;
  side: string;
  signal_bar_date: string;
  filled_bar_date?: string | null;
  target_weight_pct: number;
  filled_qty: number;
  reference_close_price: number;
  fill_price?: number | null;
  notional: number;
  realized_pnl?: number | null;
  status: string;
  reason_zh?: string | null;
};

export type EngineAutopilotStatusResponse = {
  autopilot_enabled: boolean;
  default_execution_mode: string;
  live_trading_locked: boolean;
  live_trading_note_zh: string;
  fleet_count: number;
  running_count: number;
  paused_count: number;
  guardian_alert_count: number;
  usd_cny_rate?: number;
  fx_source?: string;
  fx_updated_at?: string | null;
  total_initial_capital: number;
  total_equity: number;
  total_pnl: number;
  total_initial_capital_cny?: number;
  total_equity_cny?: number;
  total_pnl_cny?: number;
  total_return_pct: number;
  worst_drawdown_pct: number;
  portfolio_max_drawdown_pct?: number | null;
  total_virtual_trades: number;
  active_opportunities_count: number;
  formal_active_count?: number;
  research_active_count?: number;
  rejected_orders_count?: number;
  filled_orders_count?: number;
  latest_watermark_date?: string | null;
  last_evaluated_at?: string | null;
  posterior_stats: {
    evaluated_5d_count?: number;
    win_rate_5d_pct?: number | null;
    avg_ret_5d_pct?: number | null;
    evaluated_20d_count?: number;
    win_rate_20d_pct?: number | null;
    avg_ret_20d_pct?: number | null;
  };
  email_status: EngineAutopilotEmailStatus;
  headline_plain_zh: string;
  deployments: EngineDeploymentItem[];
  recent_signals: EngineFormalSignalItem[];
  recent_orders: EngineAutopilotRecentOrder[];
};

export type EngineAutopilotRunResponse = {
  ok: boolean;
  ensured_fleet?: Record<string, unknown>;
  deployments_scanned: number;
  total_processed_bars: number;
  total_new_signals: number;
  total_filled_orders: number;
  per_deployment: Array<{
    deployment_id: number;
    name_zh?: string | null;
    processed_bars: number;
    already_up_to_date: boolean;
    data_blocked: boolean;
    new_signals_count: number;
    filled_virtual_orders: number;
    summary_plain_zh?: string | null;
  }>;
  errors: Array<{ deployment_id?: number; error?: string }>;
  email_delivery: {
    attempted?: boolean;
    ok?: boolean;
    status?: string;
    provider?: string | null;
    message_id?: string | null;
    signals_count?: number;
    recipients_masked?: string[];
    error?: string | null;
    message_plain_zh?: string;
  };
  summary_plain_zh: string;
  status: EngineAutopilotStatusResponse;
};

export type EngineAutopilotTestEmailResponse = {
  ok: boolean;
  status: string;
  delivery_stage?: string | null;
  provider?: string | null;
  message_id?: string | null;
  recipients_masked: string[];
  subject?: string | null;
  error?: string | null;
  message_plain_zh: string;
};

export function fetchShadowAutopilotStatus(): Promise<EngineAutopilotStatusResponse> {
  return request<EngineAutopilotStatusResponse>("/api/engine/autopilot/status", {
    timeoutMs: 20_000,
  }).then((data) => {
    if (!data || typeof data !== "object") {
      throw new ApiError("模拟交易总览状态返回空响应，无法确认当前状态。", {
        code: "EMPTY_RESPONSE",
      });
    }
    return data;
  });
}

export function runShadowAutopilot(payload?: {
  lookback_bars?: number;
  dispatch_email?: boolean;
  force_email_resend?: boolean;
  to?: string;
  include_legacy_shadow?: boolean;
}): Promise<EngineAutopilotRunResponse> {
  return request<EngineAutopilotRunResponse>("/api/engine/autopilot/run", {
    method: "POST",
    body: JSON.stringify(payload || {}),
    timeoutMs: 90_000,
  });
}

export function sendTestOpportunityEmail(payload?: {
  to?: string;
}): Promise<EngineAutopilotTestEmailResponse> {
  return request<EngineAutopilotTestEmailResponse>("/api/engine/autopilot/test-email", {
    method: "POST",
    body: JSON.stringify(payload || {}),
    timeoutMs: 25_000,
  });
}

// =============================================================================
// V6.0 Plain-Chinese AI Strategy Copilot & Shadow Alpha Arena
// =============================================================================

export type EngineCopilotPresetItem = {
  id: string;
  title_zh: string;
  badge_zh: string;
  prompt: string;
};

export type EngineCopilotPresetsResponse = {
  count: number;
  llm_configured: boolean;
  presets: EngineCopilotPresetItem[];
};

export type EngineCopilotSynthesizeResponse = {
  prompt: string;
  synthesis_mode: "DETERMINISTIC_QUANT_ENGINE" | "LLM_AST_VERIFIED" | string;
  archetype: string;
  archetype_label_zh: string;
  name_zh: string;
  code_hash: string;
  universe_ref: string;
  universe_label_zh: string;
  benchmark_symbol: string;
  max_allowed_dd_pct: number;
  dsl: {
    name_zh: string;
    summary_plain_zh: string;
    universe: string;
    benchmark_symbol: string;
    filter: string;
    order_by: string;
    top_n: number;
    rebalance: string;
    weight_scheme: string;
  };
  source_code: string;
  referenced_fields: string[];
  explanation: {
    strategy_thesis_zh: string;
    buy_rule_plain_zh: string;
    ranking_rule_plain_zh: string;
    risk_control_plain_zh: string;
    weak_regime_warning_zh: string;
  };
  readiness: {
    verdict: "PASS" | "WARN" | "REJECT" | string;
    readiness_code: string;
    label_zh: string;
    summary_zh: string;
  };
  backtest?: {
    symbols_evaluated?: number;
    start_date?: string;
    end_date?: string;
    metrics: Record<string, number | string | null | undefined>;
    cost_stress_2x?: {
      net_return_1x_pct?: number;
      net_return_2x_pct?: number;
      return_erosion_pct?: number;
      sharpe_1x?: number;
      sharpe_2x?: number;
      survives_2x_cost?: boolean;
      summary_plain_zh?: string;
    } | null;
    plain_summary_zh?: string;
    current_holdings?: Array<{
      symbol: string;
      qty: number;
      avg_cost: number;
      last_price: number;
      market_value: number;
      weight_pct: number;
    }>;
    equity_curve_tail?: Array<{
      date: string;
      equity: number;
      benchmark?: number | null;
    }>;
  } | null;
  backtest_error?: string | null;
  generated_at: string;
};

export type EngineCopilotDeployShadowResponse = {
  ok: boolean;
  version_id: number;
  version_tag: string;
  deployment: EngineDeploymentItem;
  initial_step?: Record<string, unknown> | null;
  summary_plain_zh: string;
};

export type ShadowArenaLeaderboardItem = EngineDeploymentItem & {
  rank: number | null;
  fitness_score: number | null;
  fitness_evidence_ready?: boolean;
  fitness_evidence_status_zh?: string;
  fitness_evidence_sample_size?: number;
  fitness_evidence_min_samples?: number;
  arena_tier: "CHAMPION_CANDIDATE" | "PROVING_GROUND" | "WATCH_WARNING" | "ELIMINATION_CANDIDATE" | string;
  arena_tier_label_zh: string;
  arena_advice_zh: string;
  drawdown_budget_used_pct: number;
  win_rate_5d_pct?: number | null;
  avg_slippage_bps?: number | null;
  open_positions_count: number;
  recommended_allocation_pct: number;
};

export type ShadowArenaConsensusPick = {
  symbol: string;
  market: string;
  strategies_count: number;
  strategy_instance_count?: number;
  deduplicated_instance_count?: number;
  strategy_names_zh: string[];
  contributions?: Array<{
    deployment_id: number;
    strategy_name_zh: string;
    strategy_family_id: string;
    strategy_family_zh: string;
    actions: string[];
    avg_weight_pct: number;
    deduplicated_into_family: boolean;
  }>;
  conviction_score: number;
  avg_target_weight_pct: number;
  latest_price: number;
  invalidation_price?: number | null;
  status_label_zh: string;
  actions: string[];
  plain_summary_zh: string;
};

export type ShadowArenaAllocationItem = {
  deployment_id: number;
  name_zh: string;
  arena_tier: string;
  arena_tier_label_zh: string;
  fitness_score: number | null;
  recommended_allocation_pct: number;
  reason_zh: string;
};

export type EngineShadowArenaResponse = {
  generated_at: string;
  total_strategies: number;
  champions_count: number;
  watch_count: number;
  elimination_candidates_count: number;
  arena_headline_zh: string;
  leaderboard: ShadowArenaLeaderboardItem[];
  consensus_picks: ShadowArenaConsensusPick[];
  defensive_cash_parking_signals?: Array<{
    symbol: string;
    market: string;
    family_count: number;
    instance_count: number;
    avg_target_weight_pct: number;
    latest_price: number;
    actions: string[];
    status_label_zh: string;
    contributions: Array<{
      deployment_id: number;
      strategy_name_zh: string;
      strategy_family_id: string;
      strategy_family_zh: string;
      actions: string[];
      avg_weight_pct: number;
      deduplicated_into_family: boolean;
    }>;
  }>;
  allocation_plan: ShadowArenaAllocationItem[];
};

export type EngineShadowArenaPruneResponse = {
  ok: boolean;
  dry_run: boolean;
  pruned_count: number;
  pruned: Array<{ deployment_id: number; name_zh: string; fitness_score: number | null }>;
  message_plain_zh: string;
  arena: EngineShadowArenaResponse;
};

export type EngineAutopilotDigestEmailResponse = {
  ok: boolean;
  status: string;
  delivery_stage?: string | null;
  provider?: string | null;
  message_id?: string | null;
  recipients_masked: string[];
  subject?: string | null;
  error?: string | null;
  message_plain_zh: string;
};

export function fetchCopilotPresets(): Promise<EngineCopilotPresetsResponse> {
  return request<EngineCopilotPresetsResponse>("/api/engine/copilot/presets", {
    timeoutMs: 15_000,
  });
}

export function synthesizeCopilotStrategy(payload: {
  prompt: string;
  universe_ref?: string;
  use_llm?: boolean;
  verify_now?: boolean;
  period?: "6mo" | "1y" | "2y" | "3y" | "5y" | "10y";
  initial_capital?: number;
}): Promise<EngineCopilotSynthesizeResponse> {
  return request<EngineCopilotSynthesizeResponse>("/api/engine/copilot/synthesize", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 90_000,
  });
}

export function deployCopilotStrategyToShadow(payload: {
  source_code: string;
  name_zh?: string;
  universe_ref?: string;
  benchmark_symbol?: string;
  initial_capital?: number;
  max_allowed_dd_pct?: number;
  verdict?: string;
  verdict_summary_zh?: string;
  metrics_full?: Record<string, unknown>;
  prompt?: string;
  run_initial_step?: boolean;
  lookback_bars?: number;
}): Promise<EngineCopilotDeployShadowResponse> {
  return request<EngineCopilotDeployShadowResponse>("/api/engine/copilot/deploy-shadow", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 90_000,
  });
}

export function fetchShadowArena(): Promise<EngineShadowArenaResponse> {
  return request<EngineShadowArenaResponse>("/api/engine/autopilot/arena", {
    timeoutMs: 20_000,
  });
}

export function autoPruneShadowArena(payload?: {
  dry_run?: boolean;
}): Promise<EngineShadowArenaPruneResponse> {
  return request<EngineShadowArenaPruneResponse>("/api/engine/autopilot/arena/auto-prune", {
    method: "POST",
    body: JSON.stringify(payload || {}),
    timeoutMs: 25_000,
  });
}

export function sendShadowArenaDigestEmail(payload?: {
  to?: string;
}): Promise<EngineAutopilotDigestEmailResponse> {
  return request<EngineAutopilotDigestEmailResponse>("/api/engine/autopilot/send-digest", {
    method: "POST",
    body: JSON.stringify(payload || {}),
    timeoutMs: 25_000,
  });
}

// ---------- V6.1 Production Quantitative Analysis & Direct Shadow-Deployment Bridge ----------

export type QuantAnalysisDimension = {
  key: string;
  label_zh: string;
  score: number;
  summary_zh: string;
};

export type QuantAnalysisPatternItem = {
  key: string;
  label_zh: string;
  group_label_zh: string;
  bias: "BULL" | "BEAR" | "NEUTRAL" | string;
  hit_today: boolean;
  desc_zh: string;
};

export type QuantAnalysisSignalBacktestItem = {
  signal_id: string;
  name_zh: string;
  direction: "BUY" | "SELL" | string;
  category_zh: string;
  hit_today: boolean;
  hit_last_5d: boolean;
  rule_plain_zh: string;
  historical_samples: number;
  win_rate_5d_pct?: number | null;
  win_rate_10d_pct?: number | null;
  avg_ret_10d_pct?: number | null;
  win_rate_20d_pct?: number | null;
  avg_ret_20d_pct?: number | null;
  historical_verdict_zh: string;
};

export type QuantAnalysisObservationPlan = {
  entry_low: number;
  entry_high: number;
  stop_loss_price: number;
  target_1_price: number;
  target_2_price: number;
  risk_reward_ratio: number;
  plan_note_zh: string;
};

export type QuantAnalysisStrategyBlueprint = {
  universe_ref: string;
  universe_label_zh: string;
  benchmark_symbol: string;
  max_allowed_dd_pct: number;
  recommended_signal_id?: string | null;
  copilot_prompt_zh: string;
  name_zh: string;
};

export type QuantAnalysisRadarItem = {
  symbol: string;
  market: string;
  as_of_date?: string | null;
  last_close: number;
  composite_score: number;
  regime_label_zh: string;
  action_verdict: "STRONG_FOCUS" | "PULLBACK_WATCH" | "RISK_DEFENSE" | "NEUTRAL_WAIT" | string;
  action_verdict_label_zh: string;
  ret_5d_pct?: number | null;
  ret_20d_pct?: number | null;
  rsi_14?: number | null;
  volume_ratio_5_20?: number | null;
  active_signals_zh: string[];
  active_patterns_zh: string[];
  stop_loss_price?: number | null;
  target_1_price?: number | null;
  risk_reward_ratio?: number | null;
};

export type EngineQuantAnalysisRadarResponse = {
  available: boolean;
  universe_ref: string;
  universe_label_zh: string;
  scanned_count: number;
  strong_focus_count: number;
  signals_triggered_count: number;
  headline_plain_zh: string;
  items: QuantAnalysisRadarItem[];
  generated_at: string;
};

export type EngineQuantSymbolAnalysisResponse = {
  available: boolean;
  symbol: string;
  market: string;
  reason_zh?: string | null;
  as_of_date?: string | null;
  bars_count: number;
  last_close?: number | null;
  composite_score?: number | null;
  regime_label_zh?: string | null;
  action_verdict?: string | null;
  action_verdict_label_zh?: string | null;
  dimensions: QuantAnalysisDimension[];
  indicators: Record<string, number | null | undefined>;
  observation_plan?: QuantAnalysisObservationPlan | null;
  bullish_points_zh: string[];
  caution_points_zh: string[];
  active_patterns: QuantAnalysisPatternItem[];
  signals_backtest: QuantAnalysisSignalBacktestItem[];
  strategy_blueprint?: QuantAnalysisStrategyBlueprint | null;
  honesty_note_zh?: string | null;
  generated_at?: string | null;
};

export type EngineQuantLaunchShadowResponse = {
  ok: boolean;
  symbol: string;
  draft: EngineCopilotSynthesizeResponse;
  version_id: number;
  version_tag: string;
  deployment: EngineDeploymentItem;
  initial_step?: Record<string, unknown> | null;
  summary_plain_zh: string;
};

export function fetchQuantAnalysisRadar(params?: {
  universe_ref?: string;
  max_symbols?: number;
  period?: "6mo" | "1y" | "2y";
  signal?: AbortSignal;
}): Promise<EngineQuantAnalysisRadarResponse> {
  const qs = new URLSearchParams();
  if (params?.universe_ref) qs.set("universe_ref", params.universe_ref);
  if (params?.max_symbols != null) qs.set("max_symbols", String(params.max_symbols));
  if (params?.period) qs.set("period", params.period);
  const query = qs.toString();
  return request<EngineQuantAnalysisRadarResponse>(
    `/api/engine/quant-analysis/radar${query ? `?${query}` : ""}`,
    {
      signal: params?.signal,
      timeoutMs: 65_000,
    },
  );
}

export function fetchSymbolQuantAnalysis(
  symbol: string,
  period: "6mo" | "1y" | "2y" = "2y",
  options?: { signal?: AbortSignal },
): Promise<EngineQuantSymbolAnalysisResponse> {
  return request<EngineQuantSymbolAnalysisResponse>(
    `/api/engine/quant-analysis/${encodeURIComponent(symbol)}?period=${encodeURIComponent(period)}`,
    {
      signal: options?.signal,
      timeoutMs: 65_000,
    },
  );
}

export function launchQuantAnalysisToShadow(
  symbol: string,
  payload?: {
    prompt?: string;
    universe_ref?: string;
    name_zh?: string;
    initial_capital?: number;
    max_allowed_dd_pct?: number;
    verify_now?: boolean;
    run_initial_step?: boolean;
    period?: "6mo" | "1y" | "2y";
  },
): Promise<EngineQuantLaunchShadowResponse> {
  return request<EngineQuantLaunchShadowResponse>(
    `/api/engine/quant-analysis/${encodeURIComponent(symbol)}/launch-shadow`,
    {
      method: "POST",
      body: JSON.stringify(payload || {}),
      timeoutMs: 90_000,
    },
  );
}

// ---------- V7.0 7x24 Autonomous Loop, Encrypted Resend Vault & Zero-Lockwall Brief/Monitor ----------

export type EngineResendVaultStatusResponse = {
  ok: boolean;
  configured: boolean;
  ready_to_send: boolean;
  key_source: "ENV" | "DB_ENCRYPTED" | "NONE" | string;
  env_key_locked: boolean;
  env_recipient_locked: boolean;
  requires_email_verification_to_modify: boolean;
  recipients_masked: string[];
  recipient_count: number;
  custom_sender_configured: boolean;
  updated_at?: string | null;
  test_email_result?: EngineAutopilotTestEmailResponse | null;
  message_plain_zh?: string | null;
};

export type EngineAutopilotCronTickResponse = {
  ok: boolean;
  mode: string;
  skipped_fresh: boolean;
  age_minutes?: number | null;
  autopilot?: Record<string, unknown> | null;
  morning_brief?: Record<string, unknown> | null;
  summary_plain_zh: string;
  status?: EngineAutopilotStatusResponse | null;
};

export type EngineShadowDailyBriefResponse = {
  available: boolean;
  cache_hit: boolean;
  date_bjt: string;
  generated_at: string;
  stance: "OFFENSIVE" | "BALANCED" | "DEFENSIVE" | string;
  stance_label_zh: string;
  action_guide_zh: string;
  fleet_summary: {
    fleet_count?: number;
    running_count?: number;
    total_equity_usd?: number;
    total_equity_cny?: number;
    total_return_pct?: number;
    worst_drawdown_pct?: number;
    total_virtual_trades?: number;
  };
  consensus_picks: ShadowArenaConsensusPick[];
  top_opportunities: QuantAnalysisRadarItem[];
  risk_exits: EngineFormalSignalItem[];
  markdown: string;
  email_html: string;
  email_delivery: {
    attempted?: boolean;
    ok?: boolean;
    status?: string;
    provider?: string | null;
    message_id?: string | null;
    recipients_masked?: string[];
    error?: string | null;
    message_plain_zh?: string;
  };
};

export type EngineShadowMonitorFeedItem = {
  event_id: string;
  symbol: string;
  market: string;
  level: "L1" | "L2" | "L3" | string;
  direction: "LONG" | "EXIT" | "RISK" | "WATCH" | string;
  category_zh: string;
  strategy_name_zh?: string | null;
  title_zh: string;
  trigger_price?: number | null;
  stop_loss?: number | null;
  target_weight_pct?: number | null;
  reason_zh: string;
  delivery_status?: string | null;
  bar_date?: string | null;
  is_formal_signal: boolean;
};

export type EngineShadowMonitorFeedResponse = {
  available: boolean;
  generated_at: string;
  active_counts: { L1: number; L2: number; L3: number };
  total_count: number;
  email_channel: {
    configured: boolean;
    provider?: string | null;
    priority_label_zh?: string | null;
    recipients_masked: string[];
  };
  headline_plain_zh: string;
  items: EngineShadowMonitorFeedItem[];
};

export function fetchResendVaultStatus(): Promise<EngineResendVaultStatusResponse> {
  return request<EngineResendVaultStatusResponse>("/api/engine/autopilot/email-vault", {
    timeoutMs: 15_000,
  });
}

export function saveResendVaultConfig(payload: {
  api_key?: string;
  alert_email_to?: string;
  alert_email_from?: string;
  verify_current_email?: string;
  send_test_now?: boolean;
}): Promise<EngineResendVaultStatusResponse> {
  return request<EngineResendVaultStatusResponse>("/api/engine/autopilot/email-vault", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 35_000,
  });
}

export function triggerAutopilotCronTick(payload?: {
  mode?: "autopilot" | "morning_brief" | "if_stale" | "both";
  dispatch_email?: boolean;
  max_age_minutes?: number;
}): Promise<EngineAutopilotCronTickResponse> {
  return request<EngineAutopilotCronTickResponse>("/api/engine/autopilot/cron-tick", {
    method: "POST",
    body: JSON.stringify(payload || { mode: "if_stale", max_age_minutes: 360 }),
    timeoutMs: 90_000,
  });
}

export function fetchShadowDailyBrief(refresh = false): Promise<EngineShadowDailyBriefResponse> {
  const qs = refresh ? "?refresh=true" : "";
  return request<EngineShadowDailyBriefResponse>(`/api/engine/autopilot/daily-brief${qs}`, {
    timeoutMs: 65_000,
  });
}

export function generateOrSendShadowDailyBrief(payload?: {
  force_refresh?: boolean;
  send_email?: boolean;
  force_email?: boolean;
  to?: string;
}): Promise<EngineShadowDailyBriefResponse> {
  return request<EngineShadowDailyBriefResponse>("/api/engine/autopilot/daily-brief", {
    method: "POST",
    body: JSON.stringify(payload || { force_refresh: true, send_email: false }),
    timeoutMs: 90_000,
  });
}

export function fetchShadowMonitorFeed(params?: {
  level?: "ALL" | "L1" | "L2" | "L3";
  include_anomalies?: boolean;
}): Promise<EngineShadowMonitorFeedResponse> {
  const qs = new URLSearchParams();
  if (params?.level && params.level !== "ALL") qs.set("level", params.level);
  if (params?.include_anomalies === false) qs.set("include_anomalies", "false");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<EngineShadowMonitorFeedResponse>(`/api/engine/autopilot/monitor-feed${suffix}`, {
    timeoutMs: 30_000,
  });
}

/* ------------------------------------------- V7.2 Five-Pillar Orthogonal Matrix & Arena Governance */

export type FivePillarSpec = {
  price_formation_zh?: string;
  liquidity_change_zh?: string;
  market_regime_zh?: string;
  opportunity_quality_zh?: string;
  payoff_asymmetry_zh?: string;
};

export type OrthogonalStrategyTemplateItem = {
  template_id: string;
  version_tag: string;
  name_zh: string;
  summary_plain_zh: string;
  kind: "dsl_cross_section" | "builtin_portfolio" | "strategy_v2" | string;
  market_group: "US" | "CRYPTO" | "HK" | "CN" | string;
  strategy_family: string;
  strategy_family_zh: string;
  five_pillars?: FivePillarSpec;
  universe_ref: string;
  benchmark_symbol: string;
  initial_capital: number;
  max_allowed_dd_pct: number;
  code_hash: string;
  source_code: string;
  params: Record<string, unknown>;
  risk_overlay: Record<string, unknown>;
  verdict: "PASS" | "WARN" | "REJECT" | string;
  verdict_summary_zh: string;
  metrics_full_1x?: Record<string, number | string | null> | null;
  metrics_oos?: Record<string, number | string | null> | null;
  metrics_holdout?: Record<string, number | string | null> | null;
  cost_stress_2x?: {
    net_return_1x_pct?: number;
    net_return_2x_pct?: number;
    return_erosion_pct?: number;
    sharpe_1x?: number;
    sharpe_2x?: number;
    survives_2x_cost?: boolean;
  } | null;
  plateau?: {
    neighbors_tested?: number;
    robust_neighbors?: number;
    plateau_ratio_pct?: number;
  } | null;
  benchmark_generated_at?: string | null;
  benchmark_data_source?: string | null;
};

export type EngineOrthogonalTemplatesResponse = {
  count: number;
  generated_at?: string | null;
  data_source?: string | null;
  avg_abs_pairwise_corr?: number | null;
  correlation_matrix: Record<string, Record<string, number | null>>;
  high_correlation_pairs: {
    strategy_a: string;
    strategy_a_name_zh?: string;
    strategy_b: string;
    strategy_b_name_zh?: string;
    correlation: number;
  }[];
  combined_equal_weight_metrics?: {
    trading_days?: number;
    total_return_pct?: number;
    sharpe_ratio?: number;
    max_drawdown_pct?: number;
  };
  items: OrthogonalStrategyTemplateItem[];
};

export type EngineValidateMatrixResponse = {
  strategy_count: number;
  pass_count: number;
  warn_count: number;
  reject_count: number;
  avg_abs_pairwise_corr?: number | null;
  high_corr_threshold: number;
  high_correlation_pairs: {
    strategy_a: string;
    strategy_a_name_zh?: string;
    strategy_b: string;
    strategy_b_name_zh?: string;
    correlation: number;
  }[];
  correlation_matrix: Record<string, Record<string, number | null>>;
  combined_equal_weight_metrics?: Record<string, number | null>;
  strategies: Record<string, unknown>[];
  source: string;
};

export type EngineReplayParityResponse = {
  deployment_id: number;
  version_id: number;
  name_zh: string;
  kind: string;
  window_start: string;
  window_end: string;
  trading_days: number;
  parity_verdict: "PASS" | "WARN" | string;
  max_nav_drift_bps: number;
  final_nav_drift_bps: number;
  allowed_drift_bps: number;
  backtest_return_pct: number;
  shadow_return_pct: number;
  backtest_max_dd_pct: number;
  shadow_max_dd_pct: number;
  ledger_max_conservation_error: number;
  backtest_trade_count: number;
  shadow_filled_orders: number;
  shadow_signals_count: number;
  shadow_risk_stop_count: number;
  backtest_overlay_stop_exits: number;
  risk_overlay: Record<string, unknown>;
  daily_comparison: {
    date: string;
    backtest_equity: number;
    shadow_equity: number;
    drift_bps: number;
  }[];
  summary_plain_zh: string;
};

export type EngineArenaAuditEventItem = {
  id: number;
  event_type: "AUTO_ELIMINATE" | "AUTO_PROMOTE" | "COOLDOWN_TICK" | "GUARDRAIL_BLOCKED" | "MANUAL_PRUNE" | string;
  event_type_label_zh: string;
  deployment_id?: number | null;
  version_id?: number | null;
  market_group: string;
  market_group_label_zh: string;
  strategy_name_zh: string;
  reason_zh: string;
  metrics: Record<string, unknown>;
  trigger_source: string;
  created_at?: string | null;
};

export type EngineArenaAuditLogResponse = {
  count: number;
  counts_by_type: Record<string, number>;
  guardrails: {
    scope?: string;
    scope_label_zh?: string;
    cooldown_days?: number;
    min_per_market_floor?: number;
    max_active_cap?: number;
    max_corr_threshold?: number;
    require_pass_verdict?: boolean;
    require_2x_cost_survival?: boolean;
  };
  items: EngineArenaAuditEventItem[];
};

export type EngineArenaGovernanceResponse = {
  ok: boolean;
  dry_run: boolean;
  check_date: string;
  trigger_source: string;
  active_virtual_paper_count: number;
  max_active_cap: number;
  cooldown_days: number;
  max_corr_threshold: number;
  eliminated_count: number;
  promoted_count: number;
  cooldown_count: number;
  guardrail_blocked_count: number;
  eliminated: Record<string, unknown>[];
  promoted: Record<string, unknown>[];
  cooldown_ticks: Record<string, unknown>[];
  guardrail_blocks: Record<string, unknown>[];
  events: EngineArenaAuditEventItem[];
  guardrails: Record<string, unknown>;
  summary_plain_zh: string;
};

export function fetchOrthogonalStrategyTemplates(): Promise<EngineOrthogonalTemplatesResponse> {
  return request<EngineOrthogonalTemplatesResponse>("/api/engine/portfolio/templates", {
    timeoutMs: 20_000,
  });
}

export function validateOrthogonalStrategyMatrix(payload?: {
  template_ids?: string[];
  high_corr_threshold?: number;
  use_cached_benchmarks?: boolean;
}): Promise<EngineValidateMatrixResponse> {
  return request<EngineValidateMatrixResponse>("/api/engine/portfolio/validate-matrix", {
    method: "POST",
    body: JSON.stringify(payload || {}),
    timeoutMs: 90_000,
  });
}

export function replayDeploymentParity(
  deploymentId: number,
  payload?: { lookback_bars?: number; max_nav_drift_bps?: number },
): Promise<EngineReplayParityResponse> {
  return request<EngineReplayParityResponse>(`/api/engine/deployments/${deploymentId}/replay-parity`, {
    method: "POST",
    body: JSON.stringify(payload || { lookback_bars: 60 }),
    timeoutMs: 90_000,
  });
}

export function fetchShadowArenaAuditLog(params?: {
  limit?: number;
  event_type?: string;
}): Promise<EngineArenaAuditLogResponse> {
  const qs = new URLSearchParams();
  if (params?.limit) qs.set("limit", String(params.limit));
  if (params?.event_type) qs.set("event_type", params.event_type);
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<EngineArenaAuditLogResponse>(`/api/engine/shadow-arena/audit-log${suffix}`, {
    timeoutMs: 15_000,
  });
}

export function runShadowArenaGovernanceCycle(payload?: {
  dry_run?: boolean;
  max_active_cap?: number;
  cooldown_days?: number;
  max_corr_threshold?: number;
}): Promise<EngineArenaGovernanceResponse> {
  return request<EngineArenaGovernanceResponse>("/api/engine/shadow-arena/governance-cycle", {
    method: "POST",
    body: JSON.stringify(payload || { dry_run: false }),
    timeoutMs: 30_000,
  });
}
