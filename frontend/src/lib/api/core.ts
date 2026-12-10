/**
 * Typed HTTP client for the QuantPilot AI FastAPI backend.
 *
 * By default requests target same-origin `/api/...` so Next.js rewrites proxy
 * through the same server-side gateway in local and hosted environments.
 * Set `NEXT_PUBLIC_API_URL` (e.g. `http://127.0.0.1:8000`) to override.
 */

export const API_BASE = (process.env.NEXT_PUBLIC_API_URL || "").replace(/\/$/, "");
export const DEFAULT_TIMEOUT_MS = 30_000;

export class ApiError extends Error {
  status?: number;
  code?: string;
  details?: unknown;

  constructor(
    message: string,
    opts?: { status?: number; code?: string; details?: unknown },
  ) {
    super(message);
    this.name = "ApiError";
    this.status = opts?.status;
    this.code = opts?.code;
    this.details = opts?.details;
  }
}

/* ------------------------------------------------------------------ types */

export type QualityStatus =
  | "REALTIME"
  | "DELAYED"
  | "EOD"
  | "STALE"
  | "DEFERRED"
  | "UNAVAILABLE";

export type Quote = {
  symbol: string;
  name?: string | null;
  exchange?: string;
  currency?: string;
  price: number | null;
  change?: number | null;
  change_percent?: number | null;
  open?: number | null;
  high?: number | null;
  low?: number | null;
  previous_close?: number | null;
  volume?: number | null;
  amount?: number | null;
  turnover_rate?: number | null;
  market_cap?: number | null;
  pe_ratio?: number | null;
  pb_ratio?: number | null;
  dividend_yield?: number | null;
  fifty_two_week_high?: number | null;
  fifty_two_week_low?: number | null;
  source?: string | null;
  quality_status?: QualityStatus | null;
  updated_at?: string | null;
  error?: string | null;
};

export type Bar = {
  date: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  amount?: number | null;
  turnover_rate?: number | null;
};

export type MarketOverviewResponse = {
  indices?: Record<string, Quote>;
  market_regime?: string | null;
  vix_level?: number | null;
  vix_available?: boolean;
  timestamp?: string;
};

export type ScoreProvenance = {
  method?: string;
  status?: string;
  bars_count?: number;
  as_of?: string | null;
  measured_inputs?: Record<string, unknown>;
  measured_component?: string | null;
  heuristic_components?: string[];
  unavailable_inputs?: string[];
  assumptions?: string[];
  limitations?: string;
};

export type ScoreDataQuality = {
  quote_quality?: QualityStatus | string | null;
  quote_source?: string | null;
  quote_updated_at?: string | null;
  bars_count?: number | null;
  vix_available?: boolean;
  vix_level?: number | null;
  price_available?: boolean;
  score_status?: "OK" | "PARTIAL" | "STALE_INPUT" | "UNAVAILABLE" | string;
};

export type ScoreResult = {
  symbol: string;
  name?: string;
  date?: string;
  price: number;
  change_percent?: number;
  price_as_of?: string | null;
  investment_score: number;
  timing_score: number;
  risk_score: number;
  composite_score: number;
  breakdown?: {
    investment?: Record<string, number>;
    timing?: Record<string, number>;
    risk?: Record<string, number>;
  };
  provenance?: {
    investment?: ScoreProvenance | null;
    timing?: ScoreProvenance | null;
    risk?: ScoreProvenance | null;
  };
  data_quality?: ScoreDataQuality;
  calculation_trace?: Record<string, unknown>;
};

export type TradePlan = {
  symbol: string;
  rule_disclosure_zh?: string | null;
  fallback_used?: string[] | null;
  side: "BUY" | "SELL" | string;
  horizon: string;
  status: "PENDING" | "UNAVAILABLE" | "NO_EQUITY" | "TOO_SMALL";
  method?: string;
  thesis_type?: string;
  reason?: string | null;
  entry_price: number | null;
  stop_loss: number | null;
  target_1: number | null;
  target_2: number | null;
  risk_reward_ratio: number | null;
  risk_budget_pct?: number;
  max_risk_dollars: number | null;
  suggested_shares: number | null;
  estimated_allocation: number | null;
  position_cap_dollars?: number | null;
  account_equity?: number | null;
  cash_available?: number | null;
  thesis?: string | null;
  invalidation_condition?: string | null;
  expiry_date?: string | null;
  price_as_of?: string | null;
  price_source?: string | null;
  price_quality?: QualityStatus | string | null;
  missing_fields?: string[];
  scores?: {
    investment: number;
    timing: number;
    risk: number;
    composite: number;
  };
  score_provenance?: ScoreResult["provenance"];
};

export type SignalDecision = {
  level: "L1" | "L2" | "L3";
  type: string;
  title: string;
  rationale: string;
  action_required?: string;
  urgency?: string;
  thresholds?: Record<string, number>;
  rationale_inputs?: Record<string, number>;
  evaluated_at?: string;
};

export type SignalItem = {
  symbol: string;
  name?: string;
  price: number | null;
  change_percent?: number | null;
  price_as_of?: string | null;
  data_quality?: ScoreDataQuality;
  scores: {
    investment: number;
    timing: number;
    risk: number;
    composite: number;
  };
  decision: SignalDecision;
  trade_plan?: TradePlan | null;
  /** 六维研究角色摘要（与 /api/research 同一份实现）；旧后端可能没有该字段。 */
  research_roles?: {
    summary_zh?: string;
    conflicts?: { role_a?: string; role_b?: string; summary_zh?: string }[];
    stances?: Record<string, string>;
  } | null;
};

export type ActiveSignals = {
  l1_risk_exits: SignalItem[];
  l2_trade_opportunities: SignalItem[];
  l3_watchlist: SignalItem[];
  evaluated_count: number;
  total_count: number;
  failed_count: number;
  errors: { symbol: string; message: string }[];
  account_equity: number | null;
  as_of: string;
  /** 进程内评分缓存与预热状态（旧后端可能没有该字段）。 */
  cache?: {
    hits?: number;
    misses?: number;
    partial?: boolean;
    pending_count?: number;
    pending_symbols?: string[];
    warmup?: Record<string, unknown>;
  } | null;
};

export type DailyBrief = {
  status: "CACHED" | "GENERATED" | "NOT_GENERATED" | string;
  date: string | null;
  markdown: string | null;
  message?: string | null;
  market_overview?: MarketOverviewResponse;
  l1_count?: number;
  l2_count?: number;
  l3_count?: number;
  failed_count?: number;
  failed_signals?: { symbol: string; reason: string }[];
  data_note?: string | null;
  generated_at?: string | null;
};

export type CurrencyExposureItem = {
  currency: string;
  value_base: number;
  weight_pct: number;
};

export type MultiFxSummaryView = {
  display_currency: "CNY" | "USD" | "HKD" | string;
  cash: number | null;
  starting_cash: number | null;
  holdings_value: number;
  total_nav: number | null;
  total_unrealized_pnl: number;
  asset_alpha_pnl: number;
  fx_translation_pnl: number;
  realized_return_pct?: number | null;
  currency_exposure: CurrencyExposureItem[];
};

export type PortfolioHolding = {
  symbol: string;
  currency?: string;
  display_currency?: string;
  shares: number;
  avg_cost: number;
  current_price: number;
  native_market_value?: number;
  native_unrealized_pnl?: number;
  market_value: number;
  cost_basis_base?: number;
  unrealized_pnl: number;
  asset_alpha_pnl?: number;
  fx_translation_pnl?: number;
  fx_basis?: "RECORDED_ENTRY_FX" | "SAME_CURRENCY" | "SPOT_ASSUMED" | string;
  spot_fx_rate?: number;
  entry_fx_rate?: number;
  pnl_percent: number;
  base_return_pct?: number;
  price_quality?: QualityStatus | string | null;
  price_as_of?: string | null;
};

export type PortfolioOrder = {
  order_id: number;
  symbol: string;
  currency?: string;
  side: "BUY" | "SELL" | string;
  shares: number;
  filled_price: number | null;
  notional?: number | null;
  status: string;
  cash_after?: number | null;
  executed_at?: string | null;
};

export type Portfolio = {
  account_available: boolean;
  message?: string;
  cash_source?: string;
  account_base_currency?: string;
  display_currency?: "CNY" | "USD" | "HKD" | string;
  fx_quality?: "LIVE" | "PARTIAL_LIVE" | "STATIC_FALLBACK" | string;
  fx_rates_per_usd?: Record<string, number>;
  cash: number | null;
  starting_cash: number | null;
  holdings_value: number;
  total_nav: number | null;
  total_unrealized_pnl: number;
  asset_alpha_pnl?: number;
  fx_translation_pnl?: number;
  realized_return_pct?: number | null;
  currency_exposure?: CurrencyExposureItem[];
  multi_fx_views?: Record<string, MultiFxSummaryView>;
  holdings: PortfolioHolding[];
  recent_orders: PortfolioOrder[];
  price_errors?: { symbol: string; message: string }[];
  as_of?: string;
};

export type ConfirmOrderPayload = {
  symbol: string;
  side: "BUY" | "SELL";
  shares: number;
  price: number;
  plan_id?: number | null;
  order_type?: string;
  idempotency_key?: string;
  note?: string;
};

export type OrderResult = {
  status: string;
  duplicate: boolean;
  order_id: number;
  symbol: string;
  side: "BUY" | "SELL" | string;
  shares: number;
  filled_price: number;
  notional?: number;
  commission: number;
  slippage: number;
  cash_before?: number;
  cash_after: number;
  executed_at?: string | null;
  message?: string;
};

export type Strategy = {
  id: string;
  name: string;
  description: string;
  default_params?: Record<string, unknown>;
  family?: string;
  economic_rationale?: string;
  applicable_markets?: string[];
  supported_intervals?: string[];
  risk_budget_pct?: number;
  execution_conditions?: string;
  invalidation_conditions?: string;
};

export type BacktestRequest = {
  symbol: string;
  strategy_id: string;
  params?: Record<string, unknown>;
  initial_capital?: number;
  period?: string;
  commission?: number;
  slippage_pct?: number;
  stop_loss_pct?: number | null;
  take_profit_pct?: number | null;
  cooldown_bars?: number;
  trailing_stop_pct?: number | null;
  partial_tp_pct?: number | null;
  partial_tp_ratio?: number;
  closed_bars_only?: boolean;
};

export type BacktestMetrics = {
  initial_capital: number;
  final_equity: number;
  total_return_pct: number;
  annualized_return_pct: number;
  max_drawdown_pct: number;
  drawdown_detail?: {
    depth_pct: number;
    peak_date: string | null;
    trough_date: string | null;
    recovered_date: string | null;
    recovered: boolean;
  } | null;
  annualized_volatility_pct: number;
  var_95_1d_pct?: number | null;
  cvar_95_1d_pct?: number | null;
  sharpe_ratio: number | null;
  sortino_ratio: number | null;
  calmar_ratio: number | null;
  omega_ratio?: number | null;
  tail_ratio?: number | null;
  probabilistic_sharpe_pct?: number | null;
  return_t_stat?: number | null;
  return_p_value?: number | null;
  win_rate_pct: number | null;
  profit_factor: number | null;
  payoff_ratio: number | null;
  expectancy_amount?: number | null;
  expectancy_r?: number | null;
  trade_count: number;
  total_orders: number | null;
  winning_trades: number;
  losing_trades: number;
  avg_holding_days: number | null;
  total_fees_paid: number;
  cost_drag_pct: number;
  gross_return_pct: number;
  periods_per_year?: number;
  benchmark_symbol: string | null;
  benchmark_source: string;
  benchmark_curve_used: boolean;
  benchmark_return_pct: number | null;
  alpha_pct: number | null;
  beta?: number | null;
  alpha_annualized_pct?: number | null;
  information_ratio?: number | null;
  monthly_returns_matrix?: {
    year: number;
    months: Record<string, number | null>;
    ytd_pct: number;
  }[];
  underwater_series?: {
    date: string;
    drawdown_pct: number;
  }[];
  metric_notes?: Record<string, string>;
};

export type BacktestEquityPoint = {
  date: string;
  equity: number;
  cash?: number;
  position_value?: number;
  benchmark?: number | null;
  drawdown_pct?: number;
};

export type BacktestTrade = {
  symbol?: string;
  action: "BUY" | "SELL" | "SELL_PARTIAL" | string;
  side?: string;
  exit_reason?: string;
  date: string;
  entry_date?: string | null;
  exit_date?: string | null;
  entry_price?: number;
  exit_price?: number;
  price: number;
  shares: number;
  amount?: number;
  commission: number;
  slippage: number;
  cash_after?: number;
  pnl: number | null;
  pnl_pct: number | null;
};

export type BacktestResearchVerdict = {
  code:
    | "READY_FOR_NEXT_STAGE_SIM"
    | "CONTINUE_RESEARCH"
    | "INSUFFICIENT_EVIDENCE"
    | "ELIMINATED_OR_BELOW_THRESHOLD"
    | string;
  label_zh: string;
  tone: "positive" | "neutral" | "warning" | "danger" | string;
  summary_zh: string;
  next_step_zh: string;
  can_send_to_shadow_sandbox: boolean;
  requires_12_stage_for_formal: boolean;
};

export type BacktestResult = {
  success: boolean;
  gate?: Record<string, unknown>;
  research_verdict?: BacktestResearchVerdict;
  strategy: {
    id: string;
    name: string;
    description: string;
    params: Record<string, unknown>;
  };
  benchmark: {
    symbol: string | null;
    source: "INDEX_BARS" | "BUY_AND_HOLD_SELF" | "NONE" | string;
    available: boolean;
    aligned_dates: number;
    total_dates: number;
    label: string;
  };
  benchmark_error?: string | null;
  period: {
    start: string | null;
    end: string | null;
    bars: number;
  };
  request: {
    symbol: string;
    strategy_id: string;
    params: Record<string, unknown>;
    initial_capital: number;
    period: string;
    commission: number;
    slippage_pct: number;
    stop_loss_pct: number | null;
    take_profit_pct: number | null;
    requested_at: string;
  };
  completed_at?: string;
  metrics: BacktestMetrics;
  equity_curve: BacktestEquityPoint[];
  trades: BacktestTrade[];
};

export type ScreenerFilters = {
  market?: "US" | "CN" | "HK" | "CRYPTO" | "ALL" | string;
  theme?: string;
  watchlist_group?: string;
  universe_ref?: string;
  max_symbols?: number;
  custom_symbols?: string[];
  min_investment_score?: number;
  min_timing_score?: number;
  max_risk_score?: number;
  min_composite_score?: number;
  max_pe?: number;
  complete_analysis_only?: boolean;
  sort_by?: string;
  sort_desc?: boolean;
};

export type ScreenerItem = {
  symbol: string;
  name: string;
  market?: string;
  asset_class?: string;
  currency?: string;
  valuation_applicable?: boolean;
  price: number;
  change_percent: number;
  price_as_of?: string | null;
  price_quality?: QualityStatus | string | null;
  market_cap?: number | null;
  pe_ratio?: number | null;
  pb_ratio?: number | null;
  investment_score: number;
  timing_score: number;
  risk_score: number;
  composite_score: number;
  score_status?: string;
  inputs_complete?: boolean;
  analysis_status?: "COMPLETE" | "PARTIAL" | string;
  analysis_status_reason_zh?: string;
  formal_rank_eligible?: boolean;
  financial_inputs_measured?: number | null;
  financial_inputs_expected?: number | null;
  financial_coverage_pct?: number | null;
  financial_coverage_status?: "COMPLETE" | "PARTIAL" | "UNAVAILABLE" | "NOT_APPLICABLE" | string;
  missing_financial_inputs?: string[];
  investment_unavailable_inputs?: string[];
  investment_unavailable_input_labels_zh?: string[];
  risk_unavailable_inputs?: string[];
  risk_unavailable_input_labels_zh?: string[];
  not_applicable_inputs?: string[];
  not_applicable_input_labels_zh?: string[];
  risk_not_applicable_inputs?: string[];
  risk_not_applicable_input_labels_zh?: string[];
  pe_ttm_status?: string | null;
  pe_ttm_label_zh?: string | null;
  next_earnings_days?: number | null;
  score_method?: string;
  fundamentals_status?: string | null;
  risk_inputs_status?: string | null;
  primary_driver_zh?: string;
};

export type ScreenerNearMissItem = ScreenerItem & {
  miss_reasons: string[];
  gap_score: number;
};

export type ScreenerPoolSpec = {
  id: string;
  label_zh: string;
  market?: string;
  group_id?: number;
  count?: number;
  symbols: string[];
  description_zh: string;
};

export type MarketCapabilityRow = {
  market: string;
  label_zh: string;
  searchable: boolean;
  quote: boolean;
  research: boolean;
  prediction_5y: boolean;
  screener: boolean;
  backtest: boolean;
  shadow_paper: boolean;
  valuation_applicable: boolean;
  notes_zh: string;
};

export type ScreenerUniverseResponse = {
  symbols: string[];
  count: number;
  markets?: ScreenerPoolSpec[];
  themes?: ScreenerPoolSpec[];
  watchlist_total?: number | null;
  watchlist_groups?: ScreenerPoolSpec[];
  capabilities?: MarketCapabilityRow[];
};

export type ScreenerAnalysisCoverage = {
  total_evaluated?: number;
  complete_count?: number;
  partial_count?: number;
  financial_complete_count?: number;
  financial_partial_count?: number;
  financial_unavailable_count?: number;
  financial_na_count?: number;
  risk_complete_count?: number;
  financial_applicable_inputs_total?: number;
  financial_applicable_inputs_measured?: number;
  financial_not_applicable_inputs_total?: number;
  investment_gap_counts?: Record<string, number>;
  risk_gap_counts?: Record<string, number>;
  gap_counts?: Record<string, number>;
  gap_labels_zh?: Record<string, string>;
  not_applicable_counts?: Record<string, number>;
  definition_zh?: string;
};

export type ScreenerResult = {
  status: "OK" | "PARTIAL" | string;
  coverage_status?: "COMPLETE" | "PARTIAL_INPUTS" | "PARTIAL_SCAN_ERRORS" | string;
  pool?: { id: string; label_zh: string; total_symbols: number };
  total_scanned: number;
  evaluated_count: number;
  failed_count: number;
  partial_fundamentals_count?: number;
  degraded_inputs_count?: number;
  complete_analysis_count?: number;
  partial_analysis_count?: number;
  financial_complete_count?: number;
  financial_partial_count?: number;
  financial_na_count?: number;
  analysis_coverage?: ScreenerAnalysisCoverage;
  matches_count: number;
  excluded: Record<string, number>;
  score_formula?: {
    investment_weight: number;
    timing_weight: number;
    risk_penalty: number;
    description_zh: string;
  };
  filters_applied: ScreenerFilters;
  errors: { symbol: string; message: string }[];
  items: ScreenerItem[];
  all_items?: ScreenerItem[];
  near_misses?: ScreenerNearMissItem[];
  score_note?: string | null;
  as_of: string;
};

export type AdapterStatus = {
  available: boolean;
  path: string;
  status: "MOUNTED" | "STANDALONE_FALLBACK" | string;
  features?: string[];
};

export type AppConfig = {
  default_universe: string[];
  benchmark: string;
  scoring_weights: Record<string, number>;
  decision_thresholds: Record<string, number>;
  updated_at: string | null;
};

export type SubsystemV2Key =
  | "auth"
  | "local_engine"
  | "data_feeds"
  | "cloud_api"
  | "background_scan"
  | "daily_report_scheduler"
  | "notification_channels"
  | "broker_execution"
  | "database";

export type SubsystemHealthItem = {
  status: string;
  label_zh?: string;
  message?: string;
  detail?: string;
  latency_ms?: number | null;
  updated_at?: string | null;
  [key: string]: unknown;
};

export type SystemHealth = {
  app_name: string;
  version: string;
  environment: string;
  runtime_mode?: "local_research" | "cloud" | "development" | string;
  database_connected: boolean;
  database_error?: string | null;
  database_url_masked?: string;
  build?: {
    backend_git_sha?: string | null;
    backend_version?: string | null;
    db_schema_version?: string | null;
  };
  persistence_backend?: "postgresql" | "sqlite_local" | string;
  cache_type: string;
  redis_configured?: boolean;
  redis_connected?: boolean | null;
  redis_error?: string | null;
  probe_latency_ms?: number;
  auth_context?: {
    gateway_auth_enabled: boolean;
    viewer_role: "admin" | "local_owner" | "public" | string;
    access_tier: "LOCAL_RESEARCH" | "LOCAL_DEV" | "ADMIN" | "PUBLIC_READ_ONLY" | string;
    can_execute_live?: boolean;
    capabilities?: Record<string, unknown>;
  };
  subsystems?: {
    market_data?: SubsystemHealthItem;
    scheduler_worker?: SubsystemHealthItem;
    email_push?: SubsystemHealthItem;
    broker_trading?: SubsystemHealthItem;
    auth_role?: SubsystemHealthItem;
  };
  subsystems_v2?: Partial<Record<SubsystemV2Key, SubsystemHealthItem>>;
  status: string;
  checked_at: string;
};

export type ReachabilityProbe = {
  status: "REACHABLE" | "OK" | "DEGRADED_DB" | "DEGRADED" | "OFFLINE" | (string & {});
  version: string;
  runtime_mode?: string | null;
  access_tier?: string | null;
  gateway_auth_enabled: boolean;
  viewer_role: string;
  stages: {
    api_process: { ok: boolean };
    database: { ok: boolean; latency_ms?: number | null };
    cache: { ok: boolean; latency_ms?: number | null };
  };
  stages_ms?: {
    db_ping_ms?: number | null;
    cache_probe_ms?: number | null;
    total_backend_ms: number;
  } | null;
  total_latency_ms: number;
  capabilities?: Record<string, unknown> | null;
  checked_at: string;
  server_time_utc?: string | null;
};

export type DataSourceHealth = {
  source: string;
  status: string;
  latency_ms: number | null;
  error_count: number;
  last_sync: string | null;
  details?: string | null;
};

export type ConfigUpdateResult = {
  status: "UPDATED" | "NO_CHANGE" | string;
  persisted: boolean;
  config: AppConfig;
  rejected_keys?: Record<string, string[]> | null;
  message: string;
};

export type ResearchEvidence = {
  id: string;
  category: string;
  fact: string;
  source: string;
  as_of: string;
};

export type AiInterpretation = {
  type: "ai_interpretation";
  provider: string;
  model: string;
  content: string;
  evidence_refs: string[];
  risk_override_applied?: boolean;
};

export type RiskLockInfo = {
  active: boolean;
  reasons: string[];
  override_applied: boolean;
};

export type CrashHaltInfo = {
  symbol: string;
  halt_active: boolean;
  cooldown_active: boolean;
  guillotine_flush: boolean;
  exempt_inverse_etf: boolean;
  atr_pct: number | null;
  crash_threshold_pct: number | null;
  latest_pct_change: number | null;
  intraday_flush_pct: number | null;
  reason: string | null;
};

/* -------------------------------------------------------------- transport */

export function extractErrorPayload(
  body: unknown,
  fallbackMessage: string,
): { message: string; code?: string; details?: unknown } {
  if (!body || typeof body !== "object") {
    return { message: fallbackMessage };
  }
  const obj = body as Record<string, unknown>;
  const detail = obj.detail;

  if (typeof detail === "string" && detail.trim()) {
    return { message: detail };
  }
  if (detail && typeof detail === "object" && !Array.isArray(detail)) {
    const d = detail as Record<string, unknown>;
    const msg =
      typeof d.message === "string" && d.message.trim()
        ? d.message
        : fallbackMessage;
    const code = typeof d.code === "string" ? d.code : undefined;
    return { message: msg, code, details: d };
  }
  if (Array.isArray(detail) && detail.length > 0) {
    const first = detail[0] as Record<string, unknown>;
    const msg =
      typeof first?.msg === "string" ? first.msg : fallbackMessage;
    return { message: msg, code: "VALIDATION_ERROR", details: detail };
  }
  if (typeof obj.message === "string" && obj.message.trim()) {
    return {
      message: obj.message,
      code: typeof obj.code === "string" ? obj.code : undefined,
      details: obj,
    };
  }
  return { message: fallbackMessage, details: body };
}

export async function request<T>(
  path: string,
  init?: RequestInit & { timeoutMs?: number },
): Promise<T> {
  const { timeoutMs = DEFAULT_TIMEOUT_MS, headers, signal: externalSignal, ...rest } = init || {};
  const controller = new AbortController();
  let timedOut = false;
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);

  const onExternalAbort = () => controller.abort();
  if (externalSignal) {
    if (externalSignal.aborted) {
      clearTimeout(timer);
      throw new ApiError("请求已取消。", { code: "ABORTED" });
    }
    externalSignal.addEventListener("abort", onExternalAbort, { once: true });
  }

  const url = `${API_BASE}${path}`;
  try {
    // Optional browser-local BYOK fast path: ONLY runs when the visitor explicitly saved & enabled
    // `preferLiveByok` with a personal market data key in `localStorage["qp.byok.vault.v1"]`.
    if (typeof window !== "undefined" && path.startsWith("/api/")) {
      const { hasActiveMarketByok, readByokVault, tryResolveByokAfterNotPreloaded } = await import("../byokVault");
      const vault = readByokVault();
      if (vault.preferLiveByok && hasActiveMarketByok(vault)) {
        const direct = await tryResolveByokAfterNotPreloaded<T>(path, { ...rest, signal: controller.signal }).catch(() => null);
        if (direct !== null) return direct;
      }
    }

    const res = await fetch(url, {
      ...rest,
      headers: {
        Accept: "application/json",
        ...(rest.body ? { "Content-Type": "application/json" } : {}),
        ...(headers || {}),
      },
      cache: "no-store",
      signal: controller.signal,
    });

    const contentType = res.headers.get("content-type") || "";
    let body: unknown = null;
    if (contentType.includes("application/json")) {
      try {
        body = await res.json();
      } catch {
        body = null;
      }
    } else {
      const text = await res.text().catch(() => "");
      body = text ? { detail: text } : null;
    }

    if (!res.ok) {
      const parsed = extractErrorPayload(
        body,
        `请求失败（HTTP ${res.status}）`,
      );
      // Seamless browser BYOK / zero-key Binance Crypto fallback ONLY on explicit edge 404 SHOWCASE_SYMBOL_NOT_PRELOADED
      if (
        typeof window !== "undefined" &&
        res.status === 404 &&
        parsed.code === "SHOWCASE_SYMBOL_NOT_PRELOADED"
      ) {
        const { tryResolveByokAfterNotPreloaded } = await import("../byokVault");
        const byokData = await tryResolveByokAfterNotPreloaded<T>(path, {
          ...rest,
          signal: controller.signal,
        }).catch(() => null);
        if (byokData !== null) {
          return byokData;
        }
      }
      throw new ApiError(parsed.message, {
        status: res.status,
        code: parsed.code || `HTTP_${res.status}`,
        details: parsed.details,
      });
    }

    if (typeof window !== "undefined" && path.startsWith("/api/")) {
      const { hasActiveLlmByok, maybeEnrichResponseWithByokLlm } = await import("../byokVault");
      if (hasActiveLlmByok()) {
        return await maybeEnrichResponseWithByokLlm<T>(path, body as T, controller.signal);
      }
    }

    return body as T;
  } catch (err) {
    if (err instanceof ApiError) throw err;
    if (err instanceof Error && err.name === "AbortError") {
      if (externalSignal?.aborted && !timedOut) {
        throw new ApiError("请求已取消。", { code: "ABORTED" });
      }
      throw new ApiError("请求超时，后端未在规定时间内响应。", {
        code: "TIMEOUT",
      });
    }
    throw new ApiError("无法连接到后端服务，请确认 API 服务已启动。", {
      code: "NETWORK_ERROR",
      details: err,
    });
  } finally {
    clearTimeout(timer);
    if (externalSignal) {
      externalSignal.removeEventListener("abort", onExternalAbort);
    }
  }
}

