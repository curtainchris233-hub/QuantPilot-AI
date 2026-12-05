/** QuantPilot AI API client — trading domain module (split from lib/api.ts). */

import {
  QualityStatus,
  request,
} from "./core";
import type { FactorAvailabilityItem } from "./core";
import type { TradeLawsEvaluationResponse } from "./analytics";

/* ------------------------------------------- AI Trading & Broker Hub API */

export type BrokerCatalogItem = {
  broker: "local_paper" | "okx" | "binance" | "longbridge" | "ibkr" | string;
  name: string;
  category: "SIMULATOR" | "CRYPTO" | "EQUITY" | string;
  supported_markets: string[];
  environments: string[];
  credential_fields: { key: string; label: string; required?: boolean }[];
  config_fields: { key: string; label: string; placeholder?: string }[];
  security_note: string;
};

export type BrokerBalanceItem = {
  currency: string;
  total: number;
  available: number;
  frozen: number;
  usd_equivalent: number | null;
};

export type BrokerPositionItem = {
  symbol: string;
  market: string;
  currency: string;
  quantity: number;
  avg_cost: number;
  market_price: number;
  market_value: number;
  unrealized_pnl: number;
  pnl_percent: number;
  account_id?: number;
  account_name?: string;
  broker?: string;
  environment?: string;
};

export type AccountSnapshotData = {
  id: number;
  account_id: number;
  base_currency: string;
  total_equity: number;
  available_cash: number;
  holdings_value: number;
  unrealized_pnl: number;
  balances: BrokerBalanceItem[];
  positions: BrokerPositionItem[];
  synced_at: string;
};

export type BrokerAccountItem = {
  id: number;
  name: string;
  broker: string;
  environment: "PAPER" | "TESTNET" | "LIVE" | string;
  access_mode: "READ_ONLY" | "TRADE_ENABLED" | string;
  status: "ACTIVE" | "ERROR" | "DISABLED" | string;
  is_default: boolean;
  credentials_masked: Record<string, string>;
  has_credentials: boolean;
  config: Record<string, string>;
  last_sync_at: string | null;
  last_error: string | null;
  latest_snapshot: AccountSnapshotData | null;
  created_at: string;
  updated_at: string;
};

export type BrokerHealthResult = {
  ok: boolean;
  broker: string;
  environment: string;
  latency_ms: number;
  message: string;
  account_summary?: Record<string, unknown> | null;
};

export type RiskPolicyData = {
  execution_mode: "READ_ONLY_PAPER" | "SEMI_AUTO" | "LIVE_AUTO" | string;
  kill_switch_active: boolean;
  kill_switch_reason: string | null;
  kill_switch_triggered_at: string | null;
  max_risk_per_trade_pct: number;
  max_position_pct: number;
  max_gross_exposure_pct: number;
  max_daily_loss_pct: number;
  halve_drawdown_pct: number;
  max_total_drawdown_pct: number;
  max_adv_pct: number;
  max_daily_orders: number;
  pending_order_ttl_minutes: number;
  require_stop_loss: boolean;
  symbol_whitelist: string[];
  live_unlocked: boolean;
  live_unlocked_at: string | null;
  hard_limit_bounds: Record<string, [number, number]>;
  updated_at: string | null;
};

export type RiskCheckItemData = {
  rule: string;
  label: string;
  passed: boolean;
  detail: string;
  severity: "HARD" | "INFO" | string;
};

export type RiskEvaluationData = {
  allowed: boolean;
  is_closing_order: boolean;
  requires_human_confirmation: boolean;
  auto_trigger_kill_switch: boolean;
  kill_switch_reason: string | null;
  size_multiplier?: number;
  clamps?: {
    limit: string;
    before: number;
    after: number;
    detail?: string;
  }[];
  summary: string;
  checks: RiskCheckItemData[];
};

export type ExecutionOrderItem = {
  id: number;
  client_order_id: string;
  broker_order_id: string | null;
  account_id: number;
  broker: string;
  environment: string;
  strategy_id: string | null;
  source: string;
  symbol: string;
  market: string;
  side: "BUY" | "SELL" | string;
  order_type: "LIMIT" | "MARKET" | string;
  quantity: number;
  limit_price: number | null;
  reference_price: number;
  stop_loss_price: number | null;
  take_profit_price: number | null;
  filled_qty: number;
  filled_avg_price: number | null;
  fee: number;
  currency: string;
  status:
    | "PENDING_CONFIRM"
    | "RISK_REJECTED"
    | "VETO_BLOCKED"
    | "SUBMITTED"
    | "FILLED"
    | "CANCELLED"
    | "FAILED"
    | string;
  reject_reason: string | null;
  risk_check: RiskEvaluationData | null;
  veto: Record<string, unknown> | null;
  note: string | null;
  created_at: string;
  updated_at: string;
};

export type AggregatedPortfolioResponse = {
  as_of: string;
  accounts_count: number;
  totals_by_currency: Record<
    string,
    {
      total_equity: number;
      available_cash: number;
      holdings_value: number;
      unrealized_pnl: number;
    }
  >;
  positions: BrokerPositionItem[];
  accounts: BrokerAccountItem[];
  pending_confirm_count: number;
  risk_policy: RiskPolicyData | null;
};

export function fetchBrokerAccounts(): Promise<{
  count: number;
  accounts: BrokerAccountItem[];
  catalog: BrokerCatalogItem[];
}> {
  return request("/api/trading/accounts");
}

export function createBrokerAccount(payload: {
  name: string;
  broker: string;
  environment: string;
  access_mode: string;
  credentials?: Record<string, string>;
  config?: Record<string, string>;
}): Promise<{ status: string; account: BrokerAccountItem }> {
  return request("/api/trading/accounts", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updateBrokerAccount(
  accountId: number,
  payload: {
    name?: string;
    environment?: string;
    access_mode?: string;
    credentials?: Record<string, string>;
    config?: Record<string, string>;
  },
): Promise<{ status: string; account: BrokerAccountItem }> {
  return request(`/api/trading/accounts/${accountId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteBrokerAccount(accountId: number): Promise<{ deleted: boolean; account_id: number }> {
  return request(`/api/trading/accounts/${accountId}`, { method: "DELETE" });
}

export function testBrokerAccount(accountId: number): Promise<BrokerHealthResult> {
  return request(`/api/trading/accounts/${accountId}/test`, {
    method: "POST",
    timeoutMs: 15_000,
  });
}

export function syncBrokerAccount(accountId: number): Promise<{
  ok: boolean;
  account: BrokerAccountItem;
  snapshot: AccountSnapshotData;
}> {
  return request(`/api/trading/accounts/${accountId}/sync`, {
    method: "POST",
    timeoutMs: 20_000,
  });
}

export function fetchTradingPortfolioOverview(): Promise<AggregatedPortfolioResponse> {
  return request("/api/trading/portfolio/overview");
}

export function fetchRiskPolicy(): Promise<RiskPolicyData> {
  return request("/api/trading/risk-policy");
}

export function updateRiskPolicy(payload: {
  execution_mode?: string;
  max_risk_per_trade_pct?: number;
  max_position_pct?: number;
  max_gross_exposure_pct?: number;
  max_daily_loss_pct?: number;
  halve_drawdown_pct?: number;
  max_total_drawdown_pct?: number;
  max_adv_pct?: number;
  max_daily_orders?: number;
  pending_order_ttl_minutes?: number;
  require_stop_loss?: boolean;
  symbol_whitelist?: string[] | string;
}): Promise<{ status: string; policy: RiskPolicyData }> {
  return request("/api/trading/risk-policy", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function unlockLiveAutoTrading(
  confirmationPhrase: string,
): Promise<{ status: string; policy: RiskPolicyData }> {
  return request("/api/trading/unlock-live", {
    method: "POST",
    body: JSON.stringify({ confirmation_phrase: confirmationPhrase }),
  });
}

export function toggleKillSwitch(payload: {
  active: boolean;
  reason?: string;
  cancel_open_orders?: boolean;
}): Promise<{
  policy: RiskPolicyData;
  cancelled_orders: number;
  halted_bots?: number;
  scope?: {
    blocks_new_orders: boolean;
    cancels_open_orders: boolean;
    halts_running_bots: boolean;
    auto_liquidates_positions: boolean;
    summary_zh: string;
  };
}> {
  return request("/api/trading/kill-switch", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchExecutionOrders(params?: {
  account_id?: number;
  status?: string;
  limit?: number;
}): Promise<{
  count: number;
  pending_confirm_count: number;
  orders: ExecutionOrderItem[];
}> {
  const qs = new URLSearchParams();
  if (params?.account_id !== undefined) qs.set("account_id", String(params.account_id));
  if (params?.status) qs.set("status", params.status);
  if (params?.limit) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request(`/api/trading/orders${suffix}`);
}

export function submitOrderIntent(payload: {
  account_id?: number;
  symbol: string;
  side: "BUY" | "SELL";
  order_type?: "LIMIT" | "MARKET";
  quantity: number;
  limit_price?: number | null;
  reference_price?: number | null;
  stop_loss_price?: number | null;
  take_profit_price?: number | null;
  currency?: string;
  client_order_id?: string;
  source?: string;
  strategy_id?: string;
  strategy_version_id?: number | null;
  approval_id?: number | null;
  note?: string;
  laws_result?: Record<string, unknown> | null;
  enforce_trade_laws?: boolean;
}): Promise<{
  duplicate: boolean;
  order: ExecutionOrderItem;
  risk_evaluation: RiskEvaluationData | null;
  laws_evaluation?: TradeLawsEvaluationResponse | null;
}> {
  return request("/api/trading/orders/intent", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function confirmExecutionOrder(orderId: number): Promise<{
  duplicate_confirm?: boolean;
  order: ExecutionOrderItem;
  risk_evaluation: RiskEvaluationData | null;
}> {
  return request(`/api/trading/orders/${orderId}/confirm`, { method: "POST" });
}

export function cancelExecutionOrder(orderId: number): Promise<{ order: ExecutionOrderItem }> {
  return request(`/api/trading/orders/${orderId}/cancel`, { method: "POST" });
}

/* ------------------------------------------- Phase B: Validation & Shadow API */

export type WalkForwardFold = {
  fold: number;
  is_range: string;
  oos_range: string;
  is_bars: number;
  oos_bars: number;
  is_return_pct: number;
  oos_return_pct: number;
  is_sharpe: number | null;
  oos_sharpe: number | null;
  oos_max_dd_pct: number;
  oos_win_rate_pct: number | null;
  oos_profit_factor: number | null;
  oos_trades: number;
  oos_var_95_1d_pct: number | null;
};

export type WalkForwardResponse = {
  success: boolean;
  result_id: string;
  symbol: string;
  strategy_id: string;
  period?: string;
  verdict:
    | "EXPECTANCY_PASS"
    | "OVERFIT_WARN"
    | "NEGATIVE_EXPECTANCY"
    | "INSUFFICIENT_TRADES"
    | "INSUFFICIENT_HISTORY"
    | string;
  verdict_label: string;
  folds: WalkForwardFold[];
  request: {
    symbol: string;
    strategy_id: string;
    period: string;
    interval: string;
    params: Record<string, unknown>;
    n_splits: number;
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
    data_as_of: string | null;
    bar_count: number;
    engine_version: string;
  };
  summary: {
    folds_count: number;
    requested_splits: number;
    actual_folds: number;
    positive_oos_folds: number;
    avg_is_return_pct: number;
    avg_oos_return_pct: number;
    avg_oos_sharpe: number | null;
    worst_oos_drawdown_pct: number;
    total_oos_trades: number;
    oos_retention_ratio: number | null;
  } | null;
  factor_availability?: FactorAvailabilityItem[];
  completed_at?: string;
};

export type BatchLeaderboardRow = {
  symbol: string;
  success: boolean;
  error?: string;
  bars?: number;
  total_return_pct?: number;
  annualized_return_pct?: number;
  max_drawdown_pct?: number;
  sharpe_ratio?: number | null;
  sortino_ratio?: number | null;
  var_95_1d_pct?: number | null;
  cvar_95_1d_pct?: number | null;
  win_rate_pct?: number | null;
  profit_factor?: number | null;
  expectancy_r?: number | null;
  trade_count?: number;
};

export type PortfolioWeightBucket = {
  weights: Record<string, number>;
  risk_shares: Record<string, number>;
  annualized_volatility_pct: number;
  cvar_95_1d_pct?: number | null;
};

export type LedoitWolfAllocation = {
  symbols: string[];
  aligned_observations: number;
  date_range: string;
  engine?: string;
  ledoit_wolf_shrinkage: number;
  risk_parity: PortfolioWeightBucket;
  hrp?: PortfolioWeightBucket;
  min_variance: PortfolioWeightBucket;
  min_cvar?: PortfolioWeightBucket;
  correlation_matrix: Record<string, Record<string, number>>;
  note: string;
};

export type BatchValidateResponse = {
  strategy_id: string;
  period?: string;
  count: number;
  succeeded_count: number;
  leaderboard: BatchLeaderboardRow[];
  portfolio_allocation: LedoitWolfAllocation | null;
};

export type ShadowTradeItem = {
  id: number;
  session_id: number;
  symbol: string;
  action: "BUY" | "SELL_PARTIAL" | "SELL_EXIT" | "SELL_STOP" | "SELL_MORTALITY" | string;
  bar_label: string;
  price: number;
  quantity: number;
  fee: number;
  notional: number;
  pnl: number | null;
  pnl_pct: number | null;
  equity_after: number;
  reason: string | null;
  created_at: string;
};

export type ShadowObituary = {
  died_at: string;
  cause_of_death: string;
  symbol: string;
  strategy_id: string;
  interval: string;
  initial_capital: number;
  final_equity: number;
  total_return_pct: number;
  max_drawdown_pct: number;
  mortality_limit_pct: number;
  trade_count: number;
  win_rate_pct: number | null;
  profit_factor: number | null;
  worst_trade: ShadowTradeItem | null;
  lessons: string[];
};

export type ShadowSessionItem = {
  id: number;
  name: string;
  symbol: string;
  market: string;
  currency: string;
  strategy_id: string;
  strategy_version_id?: number | null;
  track?: "FORMAL_VALIDATION" | "SANDBOX_EXPLORATORY" | string;
  track_label_zh?: string;
  strategy_params: Record<string, unknown>;
  interval: string;
  initial_capital: number;
  cash: number;
  position_qty: number;
  avg_entry_price: number;
  stop_loss_pct: number;
  take_profit_pct: number;
  trailing_stop_pct: number | null;
  partial_tp_pct: number | null;
  cooldown_bars: number;
  cooldown_remaining: number;
  closed_bars_only: boolean;
  peak_equity: number;
  current_equity: number;
  max_drawdown_pct: number;
  max_allowed_dd_pct: number;
  min_graduation_trades: number;
  status: "RUNNING" | "PAUSED" | "KILLED_BY_MORTALITY" | "GRADUATED" | string;
  obituary: ShadowObituary | null;
  last_bar_label: string | null;
  last_signal: number;
  last_note: string | null;
  last_checked_at: string | null;
  created_at: string;
  updated_at: string;
  stats: {
    trade_count: number;
    winning_trades: number;
    losing_trades: number;
    win_rate_pct: number | null;
    profit_factor: number | null;
    total_return_pct: number;
    graduation_ready: boolean;
  };
  trades?: ShadowTradeItem[];
};

export type ShadowSessionsListResponse = {
  count: number;
  running_count: number;
  killed_count: number;
  graduation_ready_count: number;
  sessions: ShadowSessionItem[];
};

export function runWalkForwardValidation(payload: {
  symbol: string;
  strategy_id: string;
  period?: string;
  n_splits?: number;
  initial_capital?: number;
  commission?: number;
  slippage_pct?: number;
  stop_loss_pct?: number | null;
  take_profit_pct?: number | null;
  cooldown_bars?: number;
  trailing_stop_pct?: number | null;
  partial_tp_pct?: number | null;
}): Promise<WalkForwardResponse> {
  return request("/api/backtest/walk-forward", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 90_000,
  });
}

export function fetchWalkForwardResult(resultId: string): Promise<WalkForwardResponse> {
  const id = encodeURIComponent(resultId.trim());
  return request(`/api/backtest/walk-forward/results/${id}`);
}

export function runBatchStrategyScan(payload: {
  symbols?: string[] | string;
  strategy_id: string;
  period?: string;
  initial_capital?: number;
  commission?: number;
  slippage_pct?: number;
  stop_loss_pct?: number | null;
  take_profit_pct?: number | null;
  cooldown_bars?: number;
  trailing_stop_pct?: number | null;
  partial_tp_pct?: number | null;
}): Promise<BatchValidateResponse> {
  return request("/api/backtest/batch-validate", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 120_000,
  });
}

export function fetchShadowSessions(): Promise<ShadowSessionsListResponse> {
  return request("/api/trading/shadow/sessions");
}

export function createShadowSession(payload: {
  name?: string;
  symbol: string;
  strategy_id: string;
  strategy_version_id?: number | null;
  track?: "FORMAL_VALIDATION" | "SANDBOX_EXPLORATORY";
  interval?: string;
  initial_capital?: number;
  stop_loss_pct?: number;
  take_profit_pct?: number;
  trailing_stop_pct?: number | null;
  partial_tp_pct?: number | null;
  cooldown_bars?: number;
  closed_bars_only?: boolean;
  max_allowed_dd_pct?: number;
  min_graduation_trades?: number;
}): Promise<{ status: string; session: ShadowSessionItem }> {
  return request("/api/trading/shadow/sessions", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchShadowSessionDetail(sessionId: number): Promise<ShadowSessionItem> {
  return request(`/api/trading/shadow/sessions/${sessionId}`);
}

export function stepShadowSession(
  sessionId: number,
  forceRefresh = false,
): Promise<{
  stepped: boolean;
  killed_by_mortality?: boolean;
  event_note?: string;
  reason?: string;
  session: ShadowSessionItem;
}> {
  const qs = forceRefresh ? "?force_refresh=true" : "";
  return request(`/api/trading/shadow/sessions/${sessionId}/step${qs}`, {
    method: "POST",
    timeoutMs: 45_000,
  });
}

export function stepAllShadowSessions(
  forceRefresh = false,
): Promise<{ processed: number; results: { session_id: number; ok: boolean; killed?: boolean }[] }> {
  const qs = forceRefresh ? "?force_refresh=true" : "";
  return request(`/api/trading/shadow/sessions/step-all${qs}`, {
    method: "POST",
    timeoutMs: 90_000,
  });
}

export function updateShadowSessionStatus(
  sessionId: number,
  status: "RUNNING" | "PAUSED" | "GRADUATED",
): Promise<{ status: string; session: ShadowSessionItem }> {
  return request(`/api/trading/shadow/sessions/${sessionId}`, {
    method: "PATCH",
    body: JSON.stringify({ status }),
  });
}

export function deleteShadowSession(sessionId: number): Promise<{ deleted: boolean; session_id: number }> {
  return request(`/api/trading/shadow/sessions/${sessionId}`, { method: "DELETE" });
}

/* ------------------------------------------- Phase C: AI Veto, Bots, Journal & Stress-Test */

export type TradeVetoRule = {
  rule: string;
  severity: "CRITICAL" | "HIGH" | string;
  decision: "ALLOW" | "REDUCE_HALF" | "VETO_BLOCK" | string;
  label: string;
  keyword?: string;
  evidence_ref?: string;
  detail: string;
};

export type TradeVetoResult = {
  symbol: string;
  market?: string;
  side: "BUY" | "SELL" | string;
  strategy_id: string;
  decision: "ALLOW" | "REDUCE_HALF" | "VETO_BLOCK" | string;
  risk_score: number;
  reason: string;
  deterministic_decision: string;
  triggered_rules: TradeVetoRule[];
  devils_advocate: string[];
  news_checked_count: number;
  next_earnings_days: number | null;
  llm_status: string;
  llm_veto_degraded: boolean;
  llm_error: string | null;
  llm_review: {
    decision: string;
    risk_score: number;
    reason: string;
    devils_advocate: string[];
    evidence_refs: string[];
    provider: string;
    model: string;
  } | null;
  force_human_confirm: boolean;
  fail_safe_mode?: string;
  evaluated_at: string;
};

export type BotStrategyOption = {
  id: string;
  name: string;
  description: string;
};

export type BotRunDetailItem = {
  symbol: string;
  bar_label?: string;
  signal?: number;
  side?: string;
  quantity?: number;
  price?: number;
  stop_loss_price?: number;
  take_profit_price?: number;
  close_reason?: string;
  order_id?: number;
  order_status?: string;
  duplicate?: boolean;
  risk_allowed?: boolean;
  requires_human_confirm?: boolean;
  veto?: TradeVetoResult | null;
  status: string;
  message: string;
};

export type BotRunLogItem = {
  id: number;
  bot_id: number;
  dry_run: boolean;
  status: "COMPLETED" | "HALTED" | "SKIPPED" | "ERROR" | string;
  symbols_scanned: number;
  signals_detected: number;
  veto_blocked: number;
  orders_submitted: number;
  summary: string | null;
  details: BotRunDetailItem[];
  created_at: string;
};

export type TradingBotItem = {
  id: number;
  name: string;
  account_id: number;
  account_name: string;
  broker: string | null;
  environment: string | null;
  access_mode: string | null;
  strategy_id: string;
  strategy_version_id?: number | null;
  approval_id?: number | null;
  enforce_trade_laws?: boolean;
  strategy_name: string;
  symbols: string[];
  interval: string;
  risk_per_trade_pct: number;
  stop_loss_pct: number;
  take_profit_pct: number;
  cooldown_bars: number;
  closed_bars_only: boolean;
  enable_ai_veto: boolean;
  veto_fail_safe_mode: "DETERMINISTIC_ONLY" | "FORCE_SEMI_AUTO" | string;
  status: "PAUSED" | "RUNNING" | "HALTED_BY_RISK" | string;
  halt_reason: string | null;
  total_runs: number;
  total_signals: number;
  total_orders: number;
  total_veto_blocks: number;
  last_run_at: string | null;
  last_run_summary: string | null;
  created_at: string;
  updated_at: string;
  recent_logs?: BotRunLogItem[];
};

export type TradingBotsListResponse = {
  count: number;
  running_count: number;
  halted_count: number;
  total_veto_blocks: number;
  total_signals: number;
  strategies: BotStrategyOption[];
  bots: TradingBotItem[];
};

export type TradeJournalSummary = {
  display_currency?: string;
  fx_quality?: string;
  total_orders: number;
  filled_orders: number;
  closed_roundtrips: number;
  open_lots_count: number;
  winning_trades: number;
  losing_trades: number;
  win_rate_pct: number | null;
  profit_factor: number | null;
  expectancy_pnl: number | null;
  total_realized_pnl: number;
  total_asset_alpha_pnl?: number;
  total_fx_translation_pnl?: number;
  total_fees: number;
  avg_slippage_bps: number | null;
  veto_blocked_count: number;
  risk_rejected_count: number;
};

export type TradeJournalGroupRow = {
  strategy_id?: string;
  symbol?: string;
  trades: number;
  wins: number;
  losses: number;
  win_rate_pct: number | null;
  total_pnl: number;
  avg_pnl_pct: number | null;
  profit_factor: number | null;
  avg_slippage_bps: number | null;
  t_stat?: number | null;
  allocation_multiplier?: number;
  allocation_note?: string;
};

export type TradeJournalAttributionRow = {
  attribution: string;
  label: string;
  count: number;
  total_pnl: number;
};

export type TradeJournalPnlPoint = {
  timestamp: string | null;
  symbol: string;
  strategy_id: string;
  trade_pnl: number;
  cumulative_pnl: number;
};

export type TradeJournalRoundtrip = {
  entry_order_id: number;
  exit_order_id: number;
  account_id: number;
  account_name: string;
  symbol: string;
  currency: string;
  display_currency?: string;
  strategy_id: string;
  bot_id: number | null;
  quantity: number;
  entry_price: number;
  exit_price: number;
  stop_loss_price: number | null;
  take_profit_price: number | null;
  native_realized_pnl?: number;
  realized_pnl: number;
  asset_alpha_pnl?: number;
  fx_translation_pnl?: number;
  fx_basis?: string;
  pnl_pct: number;
  fees: number;
  entry_slippage_bps: number | null;
  exit_slippage_bps: number | null;
  avg_slippage_bps: number | null;
  hold_hours: number;
  attribution: string;
  attribution_label: string;
  entry_at: string | null;
  exit_at: string | null;
  entry_snapshot: Record<string, unknown> | null;
  veto: TradeVetoResult | null;
};

export type TradeJournalExecutionItem = {
  order_id: number;
  client_order_id: string;
  account_id: number;
  account_name: string;
  symbol: string;
  side: string;
  strategy_id: string;
  bot_id: number | null;
  source: string;
  status: string;
  quantity: number;
  reference_price: number;
  filled_avg_price: number | null;
  slippage_bps: number | null;
  fee: number;
  currency: string;
  close_reason: string | null;
  reject_reason: string | null;
  veto: TradeVetoResult | null;
  entry_snapshot: Record<string, unknown> | null;
  created_at: string | null;
};

export type TradeJournalResponse = {
  generated_at: string;
  display_currency?: string;
  fx_quality?: string;
  summary: TradeJournalSummary;
  by_strategy: TradeJournalGroupRow[];
  by_symbol: TradeJournalGroupRow[];
  by_attribution: TradeJournalAttributionRow[];
  pnl_curve: TradeJournalPnlPoint[];
  roundtrips: TradeJournalRoundtrip[];
  recent_executions: TradeJournalExecutionItem[];
};

export type TradeJournalReviewResponse = {
  generated_at: string;
  summary: TradeJournalSummary;
  findings: string[];
  recommendations: string[];
  llm_status: string;
  llm_error: string | null;
  ai_coach: {
    type: string;
    provider: string;
    model: string;
    content: string;
  } | null;
};

export type ResearchStressTestResponse = {
  symbol: string;
  canonical_symbol: string;
  name: string;
  market: string;
  generated_at: string;
  vulnerability_score: number;
  verdict: "LOW_VULNERABILITY" | "MODERATE_VULNERABILITY" | "HIGH_VULNERABILITY" | string;
  verdict_label: string;
  bull_case: {
    title: string;
    point: string;
    evidence_refs: string[];
  }[];
  devils_advocate: {
    category: string;
    severity: "CRITICAL" | "HIGH" | "MEDIUM" | string;
    challenge: string;
    evidence_refs: string[];
  }[];
  pre_mortem_scenarios: {
    title: string;
    failure_path: string;
    early_warning_trigger: string;
    falsification_threshold: string;
    probability_tier: string;
  }[];
  veto_snapshot: TradeVetoResult;
  llm_status: string;
  llm_error: string | null;
  ai_adversarial_debate: {
    type: string;
    provider: string;
    model: string;
    content: string;
    evidence_refs: string[];
  } | null;
};

export function evaluateTradeVeto(payload: {
  symbol: string;
  side?: "BUY" | "SELL";
  strategy_id?: string;
  entry_price?: number | null;
  stop_loss_price?: number | null;
  take_profit_price?: number | null;
  fail_safe_mode?: string;
  enable_llm?: boolean;
}): Promise<TradeVetoResult> {
  return request("/api/trading/veto/evaluate", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 30_000,
  });
}

export function fetchTradingBots(): Promise<TradingBotsListResponse> {
  return request("/api/trading/bots");
}

export function createTradingBot(payload: {
  name?: string;
  account_id?: number;
  strategy_id: string;
  strategy_version_id?: number | null;
  approval_id?: number | null;
  enforce_trade_laws?: boolean;
  symbols: string[] | string;
  interval?: string;
  risk_per_trade_pct?: number;
  stop_loss_pct?: number;
  take_profit_pct?: number;
  cooldown_bars?: number;
  closed_bars_only?: boolean;
  enable_ai_veto?: boolean;
  veto_fail_safe_mode?: string;
  status?: "PAUSED" | "RUNNING";
}): Promise<{ status: string; bot: TradingBotItem }> {
  return request("/api/trading/bots", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchTradingBotDetail(botId: number): Promise<TradingBotItem> {
  return request(`/api/trading/bots/${botId}`);
}

export function updateTradingBot(
  botId: number,
  payload: {
    name?: string;
    status?: "PAUSED" | "RUNNING";
    symbols?: string[] | string;
    enable_ai_veto?: boolean;
    veto_fail_safe_mode?: string;
    risk_per_trade_pct?: number;
    approval_id?: number | null;
    enforce_trade_laws?: boolean;
  },
): Promise<{ status: string; bot: TradingBotItem }> {
  return request(`/api/trading/bots/${botId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deleteTradingBot(botId: number): Promise<{ deleted: boolean; bot_id: number }> {
  return request(`/api/trading/bots/${botId}`, { method: "DELETE" });
}

export function runTradingBot(
  botId: number,
  opts?: { dry_run?: boolean; force_refresh?: boolean },
): Promise<{ bot: TradingBotItem; run_log: BotRunLogItem }> {
  const qs = new URLSearchParams();
  if (opts?.dry_run) qs.set("dry_run", "true");
  if (opts?.force_refresh) qs.set("force_refresh", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request(`/api/trading/bots/${botId}/run${suffix}`, {
    method: "POST",
    timeoutMs: 60_000,
  });
}

export function runAllTradingBots(
  forceRefresh = false,
): Promise<{ processed: number; results: { bot_id: number; ok: boolean; status?: string; orders_submitted?: number; veto_blocked?: number }[] }> {
  const qs = forceRefresh ? "?force_refresh=true" : "";
  return request(`/api/trading/bots/run-all${qs}`, {
    method: "POST",
    timeoutMs: 90_000,
  });
}

export function fetchTradeJournal(params?: {
  account_id?: number;
  strategy_id?: string;
  symbol?: string;
  base_currency?: "CNY" | "USD" | "HKD" | string;
  limit?: number;
}): Promise<TradeJournalResponse> {
  const qs = new URLSearchParams();
  if (params?.account_id !== undefined) qs.set("account_id", String(params.account_id));
  if (params?.strategy_id) qs.set("strategy_id", params.strategy_id);
  if (params?.symbol) qs.set("symbol", params.symbol.trim().toUpperCase());
  if (params?.base_currency) qs.set("base_currency", params.base_currency.trim().toUpperCase());
  if (params?.limit) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request(`/api/trading/journal${suffix}`);
}

export function generateTradeJournalReview(payload?: {
  account_id?: number;
  strategy_id?: string;
}): Promise<TradeJournalReviewResponse> {
  return request("/api/trading/journal/review", {
    method: "POST",
    body: JSON.stringify(payload || {}),
    timeoutMs: 45_000,
  });
}

export function runResearchStressTest(
  symbol: string,
  refresh = false,
): Promise<ResearchStressTestResponse> {
  const sym = encodeURIComponent(symbol.trim().toUpperCase());
  const qs = refresh ? "?refresh=true" : "";
  return request(`/api/research/${sym}/stress-test${qs}`, {
    method: "POST",
    timeoutMs: 60_000,
  });
}

/* ------------------------------------------- PR #8: Hardening, Reconciliation & Protections */

export type ReconcileOrdersResponse = {
  reconciled_at: string;
  expired_pending_count: number;
  expired_order_ids: number[];
  checked_submitted_count: number;
  reconciled_filled_count: number;
  reconciled_cancelled_count: number;
  still_open_count: number;
  accounts_synced: number;
  details: { order_id: number; symbol: string; status: string; note: string }[];
  errors: string[];
};

export type ProtectionLockItem = {
  plugin: string;
  label: string;
  scope: "GLOBAL" | "SYMBOL" | string;
  symbol: string | null;
  account_id: number;
  locked: boolean;
  locked_until: string | null;
  reason: string;
};

export type ProtectionsStatusResponse = {
  checked_at: string;
  active_count: number;
  global_locks: ProtectionLockItem[];
  symbol_locks: ProtectionLockItem[];
  rules: { plugin: string; label: string; description: string }[];
};

export function reconcileExecutionOrders(opts?: {
  account_id?: number;
  expire_pending?: boolean;
}): Promise<ReconcileOrdersResponse> {
  const qs = new URLSearchParams();
  if (opts?.account_id !== undefined) qs.set("account_id", String(opts.account_id));
  if (opts?.expire_pending !== undefined) qs.set("expire_pending", String(opts.expire_pending));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request(`/api/trading/orders/reconcile${suffix}`, {
    method: "POST",
    timeoutMs: 45_000,
  });
}

export function fetchProtectionsStatus(accountId?: number): Promise<ProtectionsStatusResponse> {
  const qs = accountId !== undefined ? `?account_id=${accountId}` : "";
  return request(`/api/trading/protections/status${qs}`);
}

export type SectorHeatmapItem = {
  symbol: string;
  name: string;
  en_name: string;
  price: number | null;
  change_percent: number | null;
  quality_status: QualityStatus;
  source: string | null;
  as_of: string | null;
  available: boolean;
};

export type SectorHeatmapResponse = {
  period: "1d" | "5d" | "1m" | string;
  basis: string;
  as_of: string;
  items: SectorHeatmapItem[];
};

export function fetchSectorHeatmap(
  period: "1d" | "5d" | "1m" = "1d",
  refresh = false,
  opts?: { signal?: AbortSignal },
): Promise<SectorHeatmapResponse> {
  const qs = new URLSearchParams({ period });
  if (refresh) qs.set("refresh", "true");
  return request(`/api/market/sectors?${qs.toString()}`, {
    timeoutMs: 25_000,
    signal: opts?.signal,
  });
}

