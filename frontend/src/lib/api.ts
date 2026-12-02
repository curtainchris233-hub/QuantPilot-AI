/**
 * Typed HTTP client for the QuantPilot AI FastAPI backend.
 *
 * By default requests target same-origin `/api/...` so Next.js rewrites proxy
 * through the same server-side gateway in local and hosted environments.
 * Set `NEXT_PUBLIC_API_URL` (e.g. `http://127.0.0.1:8000`) to override.
 */

const API_BASE = (process.env.NEXT_PUBLIC_API_URL || "").replace(/\/$/, "");
const DEFAULT_TIMEOUT_MS = 30_000;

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
  max_pb?: number;
  sort_by?: string;
  sort_desc?: boolean;
};

export type ScreenerItem = {
  symbol: string;
  name: string;
  market?: string;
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

export type ScreenerResult = {
  status: "OK" | "PARTIAL" | string;
  coverage_status?: "COMPLETE" | "PARTIAL_INPUTS" | "PARTIAL_SCAN_ERRORS" | string;
  pool?: { id: string; label_zh: string; total_symbols: number };
  total_scanned: number;
  evaluated_count: number;
  failed_count: number;
  partial_fundamentals_count?: number;
  degraded_inputs_count?: number;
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

/* -------------------------------------------------------------- transport */

function extractErrorPayload(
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

async function request<T>(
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
      throw new ApiError(parsed.message, {
        status: res.status,
        code: parsed.code || `HTTP_${res.status}`,
        details: parsed.details,
      });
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

/* ------------------------------------------------------------------ routes */

export function fetchMarketOverview<T = MarketOverviewResponse>(
  opts?: { signal?: AbortSignal },
): Promise<T> {
  return request<T>("/api/market/overview", { signal: opts?.signal });
}

export function fetchQuote(
  symbol: string,
  refresh = false,
  opts?: { signal?: AbortSignal },
): Promise<Quote> {
  const sym = encodeURIComponent(symbol.trim().toUpperCase());
  const qs = refresh ? "?refresh=true" : "";
  return request<Quote>(`/api/market/quote/${sym}${qs}`, { signal: opts?.signal });
}

export function fetchBatchQuotes(
  symbols?: string | string[],
  opts?: { signal?: AbortSignal },
): Promise<Quote[]> {
  const list = Array.isArray(symbols) ? symbols.join(",") : symbols;
  const qs = list ? `?symbols=${encodeURIComponent(list)}` : "";
  return request<Quote[]>(`/api/market/quotes${qs}`, { signal: opts?.signal });
}

export function fetchBars(
  symbol: string,
  period = "1y",
  interval = "1d",
  opts?: { signal?: AbortSignal },
): Promise<Bar[]> {
  const sym = encodeURIComponent(symbol.trim().toUpperCase());
  const params = new URLSearchParams({ period, interval });
  return request<Bar[]>(`/api/market/bars/${sym}?${params.toString()}`, {
    signal: opts?.signal,
  });
}

export function fetchDataStatus(
  opts?: { signal?: AbortSignal },
): Promise<DataSourceHealth[]> {
  return request<DataSourceHealth[]>("/api/market/status", { signal: opts?.signal });
}

export function fetchScore(
  symbol: string,
  opts?: { signal?: AbortSignal },
): Promise<ScoreResult> {
  const sym = encodeURIComponent(symbol.trim().toUpperCase());
  return request<ScoreResult>(`/api/scoring/evaluate/${sym}`, { signal: opts?.signal });
}

export function fetchActiveSignals(): Promise<ActiveSignals> {
  return request<ActiveSignals>("/api/signals/active", { timeoutMs: 60_000 });
}

export function fetchDailyBrief(forceRegenerate = false): Promise<DailyBrief> {
  const qs = forceRegenerate ? "?force_regenerate=true" : "";
  return request<DailyBrief>(`/api/signals/daily-brief${qs}`, {
    timeoutMs: forceRegenerate ? 60_000 : DEFAULT_TIMEOUT_MS,
  });
}

export function generateTradePlan(
  symbol: string,
  riskBudgetPct = 1.5,
): Promise<TradePlan> {
  const sym = encodeURIComponent(symbol.trim().toUpperCase());
  const params = new URLSearchParams({ risk_budget_pct: String(riskBudgetPct) });
  return request<TradePlan>(
    `/api/signals/generate-plan/${sym}?${params.toString()}`,
    { method: "POST" },
  );
}

export function confirmOrder(
  payload: ConfirmOrderPayload,
): Promise<OrderResult> {
  return request<OrderResult>("/api/signals/confirm-order", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchPortfolio(baseCurrency: "CNY" | "USD" | "HKD" | string = "CNY"): Promise<Portfolio> {
  const qs = baseCurrency ? `?base_currency=${encodeURIComponent(baseCurrency.trim().toUpperCase())}` : "";
  return request<Portfolio>(`/api/signals/portfolio${qs}`);
}

export function fetchStrategies(): Promise<Strategy[]> {
  return request<Strategy[]>("/api/backtest/strategies");
}

export function runBacktest(
  payload: BacktestRequest,
): Promise<BacktestResult> {
  return request<BacktestResult>("/api/backtest/run", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 60_000,
  });
}

export function fetchScreenerUniverse(): Promise<ScreenerUniverseResponse> {
  return request<ScreenerUniverseResponse>("/api/screener/universe");
}

export function fetchScreener(
  filters: ScreenerFilters = {},
  opts?: { signal?: AbortSignal },
): Promise<ScreenerResult> {
  return request<ScreenerResult>("/api/screener/scan", {
    method: "POST",
    body: JSON.stringify(filters),
    timeoutMs: 60_000,
    signal: opts?.signal,
  });
}

export function fetchHealth(): Promise<SystemHealth> {
  return request<SystemHealth>("/api/settings/health");
}

export function fetchReachability(): Promise<ReachabilityProbe> {
  return request<ReachabilityProbe>("/api/settings/reachability", { timeoutMs: 12_000 });
}

export function fetchAdaptersStatus(): Promise<{
  checked_at: string;
  adapters: Record<string, AdapterStatus>;
}> {
  return request<{
    checked_at: string;
    adapters: Record<string, AdapterStatus>;
  }>("/api/settings/adapters");
}

export function fetchConfig(): Promise<{
  persisted: boolean | null;
  using_defaults?: boolean;
  persistence_healthy?: boolean;
  config: AppConfig;
}> {
  return request<{
    persisted: boolean | null;
    using_defaults?: boolean;
    persistence_healthy?: boolean;
    config: AppConfig;
  }>("/api/settings/config");
}

export function updateConfig(payload: {
  scoring_weights?: Record<string, number>;
  decision_thresholds?: Record<string, number>;
}): Promise<ConfigUpdateResult> {
  return request<ConfigUpdateResult>("/api/settings/config", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export type ResearchEvidence = {
  id: string;
  category: string;
  fact: string;
  source: string;
  as_of: string;
};

export type ResearchDimension = {
  index: number;
  title: string;
  type: "fact" | "inference" | "falsification";
  content: string;
  evidence_refs: string[];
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

export type ResearchExecutiveSummary = {
  one_line_conclusion: string;
  worth_continuing_status:
    | "YES_PRIORITY"
    | "YES_WATCH"
    | "PAUSE_HIGH_RISK"
    | "INSUFFICIENT_DATA"
    | string;
  worth_continuing_label_zh: string;
  worth_continuing_reason_zh: string;
  opportunity_drivers: string[];
  opportunity_evidence_sufficient: boolean;
  key_risks: string[];
  peer_valuation_context: string;
  next_watch_event: string;
  falsification_summary: string[];
};

export type ResearchBrief = {
  symbol: string;
  canonical_symbol: string;
  name: string;
  market: string;
  asset_class?: "equity" | "crypto" | string;
  currency: string;
  financial_currency?: string;
  market_timezone: string;
  generated_at: string;
  generation_mode: "deterministic_evidence_brief" | "llm_synthesized" | string;
  llm_configured: boolean;
  llm_provider: string | null;
  llm_model: string | null;
  llm_status: "not_configured" | "ok" | "error_fallback" | string;
  llm_error: string | null;
  executive_summary?: ResearchExecutiveSummary;
  evidences: ResearchEvidence[];
  ten_dimensions: ResearchDimension[];
  facts: ResearchDimension[];
  inferences: ResearchDimension[];
  falsification_conditions: string[];
  ai_interpretation: AiInterpretation | null;
  risk_lock?: RiskLockInfo;
  crash_halt?: CrashHaltInfo;
  scores?: {
    investment_score: number;
    timing_score: number;
    risk_score: number;
    composite_score: number;
    decision?: SignalDecision;
  };
  data_quality: ScoreDataQuality;
  provenance: Record<string, unknown>;
  unavailable_metrics: string[];
};

export type FundamentalSnapshot = {
  symbol: string;
  canonical_symbol: string;
  asset_class?: "equity" | "crypto" | string;
  fundamentals_applicable?: boolean;
  reason_zh?: string | null;
  currency: string;
  financial_currency?: string;
  sector: string | null;
  industry: string | null;
  market_cap: number | null;
  pe_ttm: number | null;
  forward_pe: number | null;
  pb: number | null;
  ps_ttm: number | null;
  ev_ebitda: number | null;
  peg_ratio: number | null;
  roe: number | null;
  gross_margin: number | null;
  operating_margin: number | null;
  revenue_growth_yoy: number | null;
  earnings_growth_yoy: number | null;
  debt_to_equity: number | null;
  current_ratio: number | null;
  free_cash_flow: number | null;
  total_revenue: number | null;
  fcf_to_revenue: number | null;
  dividend_yield: number | null;
  beta: number | null;
  next_earnings_days: number | null;
  provenance: Record<string, unknown>;
};

export function fetchResearch(
  symbol: string,
  refresh = false,
  opts?: { signal?: AbortSignal },
): Promise<ResearchBrief> {
  const sym = encodeURIComponent(symbol.trim().toUpperCase());
  const qs = refresh ? "?refresh=true" : "";
  return request<ResearchBrief>(`/api/research/${sym}${qs}`, {
    timeoutMs: 60_000,
    signal: opts?.signal,
  });
}

export function fetchFundamentals(
  symbol: string,
  refresh = false,
  opts?: { signal?: AbortSignal },
): Promise<FundamentalSnapshot> {
  const sym = encodeURIComponent(symbol.trim().toUpperCase());
  const qs = refresh ? "?refresh=true" : "";
  return request<FundamentalSnapshot>(`/api/market/fundamentals/${sym}${qs}`, {
    signal: opts?.signal,
  });
}

/* ------------------------------------------- workbench & intelligence API */

export type MarketSession = {
  market: "us_equity" | "hk_equity" | "a_share" | "crypto" | string;
  label: string;
  timezone: string;
  local_time: string;
  status:
    | "OPEN"
    | "OPEN_24X7"
    | "PRE_MARKET"
    | "AFTER_HOURS"
    | "LUNCH_BREAK"
    | "CLOSED"
    | "HOLIDAY_CLOSED"
    | string;
  status_label: string;
  is_early_close?: boolean;
  regular_close_hhmm?: string | null;
  session_note_zh?: string | null;
};

export type PulseCard = {
  symbol: string;
  label: string;
  name: string;
  unit: "USD" | "HKD" | "CNY" | "INDEX" | "YIELD" | string;
  currency: string;
  price: number | null;
  change: number | null;
  change_percent: number | null;
  quality_status: QualityStatus;
  source: string;
  updated_at: string | null;
};

export type WatchlistItem = {
  symbol: string;
  canonical_symbol: string;
  name?: string;
  market: "us_equity" | "hk_equity" | "a_share" | "crypto" | string;
  currency: string;
  market_timezone: string;
  group: string;
  note: string;
  pinned?: boolean;
  added_at: string;
};

export type WatchlistQuote = WatchlistItem & {
  name: string;
  price: number | null;
  change: number | null;
  change_percent: number | null;
  volume: number | null;
  pe_ratio: number | null;
  market_cap: number | null;
  quality_status: QualityStatus;
  quote_deferred?: boolean;
  source: string;
  updated_at: string | null;
  in_portfolio: boolean;
  holding_quantity: number;
};

export type MoverItem = {
  symbol: string;
  name: string;
  market: string;
  currency: string;
  price: number;
  change_percent: number;
  direction: "UP" | "DOWN";
  reason: string;
  in_portfolio: boolean;
  quality_status: QualityStatus;
};

export type EarningsRadarItem = {
  symbol: string;
  name: string;
  market: string;
  next_earnings_days: number;
  in_portfolio: boolean;
  urgency: "HIGH" | "MEDIUM" | "NORMAL" | string;
  as_of: string | null;
};

export type WorkbenchPulse = {
  as_of: string;
  cache_hit: boolean;
  sessions: MarketSession[];
  all_sessions?: MarketSession[];
  vix_available: boolean;
  vix_level: number | null;
  market_regime: string | null;
  markets: {
    us: PulseCard[];
    hk: PulseCard[];
    cn: PulseCard[];
    macro: PulseCard[];
  };
  crypto_pulse?: PulseCard[];
  watchlist: {
    items: WatchlistQuote[];
    count: number;
    persisted: boolean;
    updated_at: string | null;
  };
  movers: MoverItem[];
  earnings_radar: {
    upcoming: EarningsRadarItem[];
    undisclosed_symbols: string[];
    undisclosed_count: number;
  };
};

export type WatchlistResponse = {
  items: WatchlistItem[];
  count: number;
  persisted: boolean;
  updated_at: string | null;
};

export type NewsItem = {
  news_id: string;
  title: string;
  summary: string;
  url: string | null;
  source: string;
  market: "us_equity" | "hk_equity" | "a_share" | "macro" | string;
  category: string;
  affected_symbols: string[];
  in_watchlist: boolean;
  in_portfolio: boolean;
  published_at: string;
  relevance_score?: number;
  relation_type?: "DIRECT" | "SECTOR_PEER" | "MACRO_MARKET" | "WEAK" | string;
  relation_label_zh?: string;
  match_reason_zh?: string;
  sentiment?: "BULLISH" | "BEARISH" | "NEUTRAL" | string;
  sentiment_label_zh?: string;
};

export type NewsSentimentSummary = {
  bullish_count: number;
  bearish_count: number;
  neutral_count: number;
  alignment: "BULLISH" | "BEARISH" | "MIXED" | "NEUTRAL" | string;
  alignment_label_zh: string;
  avg_relevance: number;
  scoring_method: string;
};

export type MarketNewsResponse = {
  as_of: string;
  scope: string;
  symbol: string | null;
  quality_status: QualityStatus;
  sources_used: string[];
  source_errors: string[];
  cache_hit: boolean;
  count: number;
  sentiment_summary?: NewsSentimentSummary;
  items: NewsItem[];
};

export type EventAssetImpact = {
  symbol: string;
  name: string;
  currency: string;
  price: number | null;
  change_percent: number | null;
  quality_status: QualityStatus;
  composite_score: number | null;
  risk_score: number | null;
  next_earnings_days: number | null;
  in_watchlist: boolean;
  in_portfolio: boolean;
  holding_quantity: number;
};

export type EventAnalysis = {
  generated_at: string;
  cache_hit: boolean;
  generation_mode: "deterministic_event_brief" | "llm_synthesized" | string;
  llm_configured: boolean;
  llm_provider: string | null;
  llm_model: string | null;
  llm_status: "not_configured" | "ok" | "error_fallback" | string;
  llm_error: string | null;
  event_fact: {
    news_id: string;
    title: string;
    summary: string;
    source: string;
    url: string | null;
    published_at: string;
    market: string;
    category: string;
  };
  affected_assets: EventAssetImpact[];
  evidences: ResearchEvidence[];
  deterministic_analysis: {
    type: "inference";
    event_category: string;
    exposure_summary: string;
    impact_dimensions: string[];
    watch_triggers: string[];
    falsification_conditions: string[];
    evidence_refs: string[];
  };
  ai_interpretation: AiInterpretation | null;
  unavailable_metrics: string[];
  disclaimer: string;
};

export type LlmSettingsPublic = {
  configured: boolean;
  provider: string;
  base_url: string;
  model: string;
  timeout_seconds: number;
  key_source: "saved" | "env" | "none" | string;
  api_key_masked: string;
  supported_providers: string[];
  provider_defaults: Record<string, { base_url: string; model: string }>;
  updated_at: string | null;
};

export type LlmTestResult = {
  ok: boolean;
  provider: string;
  model: string;
  latency_ms: number;
  message: string;
};

export function fetchWorkbenchPulse(refresh = false): Promise<WorkbenchPulse> {
  const qs = refresh ? "?refresh=true" : "";
  return request<WorkbenchPulse>(`/api/workbench/pulse${qs}`, { timeoutMs: 45_000 });
}

export function fetchWatchlist(): Promise<WatchlistResponse> {
  return request<WatchlistResponse>("/api/workbench/watchlist");
}

export function addWatchlistItem(payload: {
  symbol: string;
  group?: string;
  note?: string;
}): Promise<{ status: string; item: WatchlistItem; watchlist: WatchlistResponse }> {
  return request("/api/workbench/watchlist/items", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function removeWatchlistItem(
  symbol: string,
): Promise<{ status: string; watchlist: WatchlistResponse }> {
  const sym = encodeURIComponent(symbol.trim().toUpperCase());
  return request(`/api/workbench/watchlist/items/${sym}`, { method: "DELETE" });
}

export type WatchlistCatalogImportResponse = {
  status: string;
  added_symbols: number;
  added_groups: number;
  watchlist: WatchlistResponse;
  groups: WatchlistGroupsResponse;
};

export function importWatchlistCatalog(): Promise<WatchlistCatalogImportResponse> {
  return request<WatchlistCatalogImportResponse>("/api/workbench/watchlist/import-catalog", {
    method: "POST",
    timeoutMs: 30_000,
  });
}

export function fetchMarketNews(params?: {
  scope?: "all" | "watchlist" | "us" | "hk" | "cn" | "macro";
  symbol?: string;
  limit?: number;
  refresh?: boolean;
  signal?: AbortSignal;
}): Promise<MarketNewsResponse> {
  const qs = new URLSearchParams();
  if (params?.scope) qs.set("scope", params.scope);
  if (params?.symbol) qs.set("symbol", params.symbol.trim().toUpperCase());
  if (params?.limit) qs.set("limit", String(params.limit));
  if (params?.refresh) qs.set("refresh", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<MarketNewsResponse>(`/api/intelligence/news${suffix}`, {
    timeoutMs: 30_000,
    signal: params?.signal,
  });
}

export function analyzeMarketEvent(payload: {
  news_id?: string;
  title?: string;
  summary?: string;
  source?: string;
  url?: string | null;
  published_at?: string;
  market?: string;
  category?: string;
  symbols?: string[];
  refresh?: boolean;
}): Promise<EventAnalysis> {
  return request<EventAnalysis>("/api/intelligence/analyze-event", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 60_000,
  });
}

export function fetchLlmSettings(): Promise<LlmSettingsPublic> {
  return request<LlmSettingsPublic>("/api/settings/llm");
}

export function updateLlmSettings(payload: {
  provider?: string;
  base_url?: string;
  model?: string;
  api_key?: string;
  timeout_seconds?: number;
  clear_api_key?: boolean;
}): Promise<{ status: string; llm: LlmSettingsPublic; message: string }> {
  return request("/api/settings/llm", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function testLlmConnection(payload?: {
  provider?: string;
  base_url?: string;
  model?: string;
  api_key?: string;
}): Promise<LlmTestResult> {
  return request<LlmTestResult>("/api/settings/llm/test", {
    method: "POST",
    body: JSON.stringify(payload || {}),
    timeoutMs: 25_000,
  });
}

/* ------------------------------------------- K-Line Trend Workbench API */

export type ChanlunTime = string | number;

export type ChanlunBar = {
  idx: number;
  time: ChanlunTime;
  label: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  dif: number;
  dea: number;
  macd_hist: number;
};

export type ChanlunFractal = {
  type: "TOP" | "BOTTOM";
  m_idx: number;
  raw_idx: number;
  confirm_raw_idx: number;
  time: ChanlunTime;
  label: string;
  price: number;
  fractal_high: number;
  fractal_low: number;
};

export type ChanlunStroke = {
  index: number;
  direction: "UP" | "DOWN";
  confirmed: boolean;
  start_idx: number;
  end_idx: number;
  start_time: ChanlunTime;
  end_time: ChanlunTime;
  start_label: string;
  end_label: string;
  start_price: number;
  end_price: number;
  high: number;
  low: number;
  bars_span: number;
  macd_area: number;
  abs_area: number;
  dif_peak: number;
};

export type ChanlunSegment = {
  index: number;
  direction: "UP" | "DOWN";
  confirmed: boolean;
  start_idx: number;
  end_idx: number;
  start_time: ChanlunTime;
  end_time: ChanlunTime;
  start_label: string;
  end_label: string;
  start_price: number;
  end_price: number;
  stroke_count: number;
};

export type ChanlunZhongshu = {
  index: number;
  label: string;
  zd: number;
  zg: number;
  dd: number;
  gg: number;
  mid: number;
  start_stroke_idx: number;
  end_stroke_idx: number;
  entry_stroke_idx: number | null;
  stroke_count: number;
  start_idx: number;
  end_idx: number;
  start_time: ChanlunTime;
  end_time: ChanlunTime;
  start_label: string;
  end_label: string;
  relation: "CONSOLIDATION" | "UP_TREND" | "DOWN_TREND" | string;
};

export type ChanlunPreset = "practical" | "strict" | "loose";

export type ChanlunDivergence = {
  kind: "TREND" | "CONSOLIDATION" | string;
  kind_label: string;
  side: "TOP" | "BOTTOM" | string;
  bar_idx: number;
  time: ChanlunTime;
  label: string;
  price: number;
  area_ratio: number;
  zhongshu_label: string;
};

export type ChanlunPendingSignal = {
  code: "1B" | "2B" | "3B" | "1S" | "2S" | "3S" | string;
  name: string;
  side: "BUY" | "SELL";
  trigger_price: number;
  current_price: number;
  distance_pct: number;
  abs_distance_pct: number;
  stop_ref: number;
  stop_distance_pct: number;
  stop_price_delta_pct?: number;
  stop_direction_label_zh?: string;
  status: "TRIGGERED" | "FORMING" | "OBSERVING_DIVERGENCE" | "WAITING" | string;
  status_label_zh: string;
  condition_zh: string;
  zhongshu_label?: string | null;
  is_near: boolean;
};

export type ChanlunDiagnostics = {
  preset: ChanlunPreset | string;
  min_merged_bars: number;
  ma_trend_filter: boolean;
  ma_trend_period: number;
  raw_bars_count: number;
  merged_bars_count: number;
  containment_merge_ratio_pct: number;
  fractals_count: number;
  consecutive_same_dir_fractals: number;
  confirmed_strokes_count: number;
  forming_strokes_count: number;
  segments_count: number;
  zhongshu_count: number;
  trend_divergences_count: number;
  consolidation_divergences_count: number;
  signal_counts: Record<string, number>;
  invariants: {
    strokes_alternate: boolean;
    strokes_chronological: boolean;
    zhongshu_valid: boolean;
    all_passed: boolean;
  };
};

export type ChanlunSignal = {
  code: "1B" | "2B" | "3B" | "1S" | "2S" | "3S" | string;
  name: string;
  side: "BUY" | "SELL";
  bar_idx: number;
  time: ChanlunTime;
  label: string;
  price: number;
  zhongshu_label?: string | null;
  divergence_kind?: "TREND" | "CONSOLIDATION" | string;
  divergence_label?: string;
  macd_area_ratio?: number;
  stop_ref?: number;
  stop_distance_pct?: number;
  stop_price_delta_pct?: number;
  stop_direction_label_zh?: string;
  quality_score?: number;
  quality_tier?: "HIGH" | "MEDIUM" | "LOW" | string;
  quality_breakdown?: {
    divergence_pts: number;
    zhongshu_pts: number;
    trend_pts: number;
    orderflow_bonus: number;
  };
  orderflow_resonance?: {
    confirmed: boolean;
    bonus_pts: number;
    event_kind?: string | null;
    label_zh: string;
    delta_source?: string;
  };
  filtered_by?: string[];
  reason: string;
};

export type ChanlunSignalEventStudyBucket = {
  settled_count: number;
  small_sample: boolean;
  win_rate_5b_pct: number | null;
  avg_net_ret_5b_pct: number | null;
  win_rate_10b_pct: number | null;
  avg_net_ret_10b_pct: number | null;
  win_rate_20b_pct: number | null;
  avg_net_ret_20b_pct: number | null;
  hit_2r_before_stop_pct: number | null;
  mean_mfe_pct: number | null;
  mean_mae_pct: number | null;
};

export type ChanlunSignalEventStudy = {
  entry_basis: "POST_CONFIRMATION_NEXT_OPEN" | string;
  entry_basis_label_zh: string;
  roundtrip_cost_pct: number;
  total_detected: number;
  settled_count: number;
  unsettled_count: number;
  small_sample: boolean;
  avg_confirmation_lag_bars: number | null;
  avg_entry_vs_extremum_pct: number | null;
  overall: ChanlunSignalEventStudyBucket;
  buy_signals: ChanlunSignalEventStudyBucket;
  sell_signals: ChanlunSignalEventStudyBucket;
  by_code: Record<string, ChanlunSignalEventStudyBucket>;
};

export type TimeframeStage = {
  interval: string;
  interval_label: string;
  available: boolean;
  stance: "BULLISH" | "BEARISH" | "NEUTRAL" | string;
  stage_code: string;
  stage_label: string;
  zhongshu_relation: string;
  latest_zhongshu?: {
    label: string;
    zd: number;
    zg: number;
    dd: number;
    gg: number;
  } | null;
  active_stroke_dir: "UP" | "DOWN" | null;
  latest_signal: ChanlunSignal | null;
  last_close: number | null;
  summary: string;
};

export type MultiTimeframeResonance = {
  verdict: "STRONG_BULL" | "BULL_BIAS" | "NEUTRAL_RANGE" | "BEAR_AVOID" | "STRONG_BEAR" | "UNAVAILABLE" | string;
  verdict_label: string;
  stance: "BULLISH" | "BEARISH" | "NEUTRAL" | string;
  score?: number;
  confidence: number;
  summary: string;
  degraded_note: string | null;
  levels: TimeframeStage[];
};

export type StructuralPlan = {
  symbol: string;
  currency: string;
  mode: "LONG_FIRST" | "BIDIRECTIONAL" | string;
  direction: "LONG" | "SHORT" | "FLAT" | "NONE" | string;
  action:
    | "LONG_SETUP"
    | "WAIT_TRIGGER"
    | "WAIT_PULLBACK"
    | "SHORT_SETUP"
    | "AVOID_OR_REDUCE"
    | "OBSERVE_RANGE"
    | "UNAVAILABLE"
    | string;
  action_label: string;
  entry_zone: [number, number] | null;
  trigger_price: number | null;
  trigger_condition: string;
  stop_loss: number | null;
  target_1: number | null;
  target_2: number | null;
  risk_reward_ratio: number | null;
  invalidation_condition: string | null;
  rationale: string;
};

export type ReplayOutcome = {
  has_future: boolean;
  future_bars_count: number;
  status:
    | "HIT_TARGET_1"
    | "HIT_TARGET_2"
    | "HIT_STOP_LOSS"
    | "ENTRY_NOT_TRIGGERED"
    | "OPEN_AT_END"
    | "NO_ACTIVE_TRADE_PLAN"
    | "AT_LATEST_BAR"
    | string;
  entry_triggered?: boolean;
  entry_bar_offset?: number | null;
  entry_fill_price?: number | null;
  outcome_bar_offset?: number | null;
  outcome_label?: string | null;
  mfe_pct?: number;
  mae_pct?: number;
  forward_return_pct?: number;
  max_up_pct?: number;
  max_down_pct?: number;
  summary: string;
};

export type GhostBar = {
  idx: number;
  time: ChanlunTime;
  label: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

export type TrendSignalBookmark = {
  bar_idx: number;
  time: ChanlunTime;
  label: string;
  code: string;
  name: string;
  side: "BUY" | "SELL";
  price: number;
  quality_score?: number;
};

export type TrendAnalysisResponse = {
  symbol: string;
  canonical_symbol: string;
  name: string;
  market: string;
  currency: string;
  market_timezone: string;
  requested_interval: string;
  effective_interval: string;
  interval_label: string;
  preset?: ChanlunPreset | string;
  ma_trend_filter?: boolean;
  degraded_interval_note: string | null;
  generated_at: string;
  data_quality: {
    quality_status: QualityStatus;
    source: string;
    fetched_at: string | null;
  };
  replay: {
    is_replay: boolean;
    cutoff_index: number;
    total_bars: number;
    cutoff_label: string;
    cutoff_close: number;
    cutoff_change_pct: number | null;
    remaining_future_bars: number;
    reveal_outcome: boolean;
    outcome: ReplayOutcome | null;
    ghost_future_bars: GhostBar[];
    signal_bookmarks: TrendSignalBookmark[];
  };
  chanlun: {
    preset?: ChanlunPreset | string;
    bars: ChanlunBar[];
    bars_count: number;
    merged_count: number;
    insufficient_data: boolean;
    fractals: ChanlunFractal[];
    strokes: ChanlunStroke[];
    segments: ChanlunSegment[];
    zhongshu: ChanlunZhongshu[];
    divergences?: ChanlunDivergence[];
    signals: ChanlunSignal[];
    pending?: ChanlunPendingSignal[];
    signal_stats?: ChanlunSignalEventStudy;
    diagnostics?: ChanlunDiagnostics;
  };
  primary_stage: TimeframeStage;
  resonance: MultiTimeframeResonance;
  plan: StructuralPlan;
};

export type WatchlistTrendRadarItem = {
  symbol: string;
  name: string;
  market: string;
  currency: string;
  available: boolean;
  last_close?: number | null;
  verdict: string;
  verdict_label: string;
  stance: "BULLISH" | "BEARISH" | "NEUTRAL" | string;
  confidence?: number;
  levels_summary?: string;
  levels?: {
    interval: string;
    interval_label: string;
    stance: string;
    stage_label: string;
  }[];
  daily_stage_label?: string;
  zhongshu_relation?: string;
  latest_signal?: ChanlunSignal | null;
  pending_near?: {
    code: string;
    name: string;
    side: "BUY" | "SELL";
    trigger_price: number;
    distance_pct: number;
    abs_distance_pct: number;
    stop_ref: number;
    status_label_zh: string;
    zhongshu_label?: string | null;
  }[];
  plan_action?: string;
  plan_action_label?: string;
  entry_zone?: [number, number] | null;
  stop_loss?: number | null;
  target_1?: number | null;
};

export type WatchlistTrendSummary = {
  scanned_at: string;
  count: number;
  new_alerts_count: number;
  unread_alerts_count: number;
  new_alerts: {
    id: number;
    symbol: string;
    change_type: string;
    severity: string;
    title: string;
    summary: string;
    new_state_label: string;
  }[];
  items: WatchlistTrendRadarItem[];
};

export type TrendAlertItem = {
  id: number;
  symbol: string;
  change_type: string;
  severity: "HIGH" | "MEDIUM" | "INFO" | string;
  title: string;
  summary: string;
  prev_state_label: string | null;
  new_state_label: string;
  is_read: boolean;
  webhook_sent: boolean;
  created_at: string;
};

export type TrendAlertsResponse = {
  unread_count: number;
  count: number;
  items: TrendAlertItem[];
};

export type WebhookSettingsPublic = {
  enabled: boolean;
  configured: boolean;
  provider: string;
  url_masked: string;
  telegram_chat_id: string;
  supported_providers: string[];
  updated_at: string | null;
};

export function fetchTrendAnalysis(
  symbol: string,
  params?: {
    interval?: string;
    period?: string;
    cutoff_index?: number | null;
    allow_short?: boolean;
    reveal_outcome?: boolean;
    preset?: ChanlunPreset;
    ma_filter?: boolean;
    refresh?: boolean;
    signal?: AbortSignal;
  },
): Promise<TrendAnalysisResponse> {
  const sym = encodeURIComponent(symbol.trim().toUpperCase());
  const qs = new URLSearchParams();
  if (params?.interval) qs.set("interval", params.interval);
  if (params?.period) qs.set("period", params.period);
  if (params?.cutoff_index !== undefined && params?.cutoff_index !== null) {
    qs.set("cutoff_index", String(params.cutoff_index));
  }
  if (params?.allow_short) qs.set("allow_short", "true");
  if (params?.reveal_outcome) qs.set("reveal_outcome", "true");
  if (params?.preset && params.preset !== "practical") qs.set("preset", params.preset);
  if (params?.ma_filter) qs.set("ma_filter", "true");
  if (params?.refresh) qs.set("refresh", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<TrendAnalysisResponse>(`/api/trend/analyze/${sym}${suffix}`, {
    timeoutMs: 45_000,
    signal: params?.signal,
  });
}

export function fetchWatchlistTrendSummary(refresh = false): Promise<WatchlistTrendSummary> {
  const qs = refresh ? "?refresh=true" : "";
  return request<WatchlistTrendSummary>(`/api/trend/watchlist/summary${qs}`, {
    timeoutMs: 60_000,
  });
}

export function scanWatchlistTrends(refresh = true): Promise<WatchlistTrendSummary> {
  return request<WatchlistTrendSummary>("/api/trend/watchlist/scan", {
    method: "POST",
    body: JSON.stringify({ refresh }),
    timeoutMs: 60_000,
  });
}

export function fetchTrendAlerts(unreadOnly = false, limit = 40): Promise<TrendAlertsResponse> {
  const qs = new URLSearchParams({ limit: String(limit) });
  if (unreadOnly) qs.set("unread_only", "true");
  return request<TrendAlertsResponse>(`/api/trend/alerts?${qs.toString()}`);
}

export function markTrendAlertsRead(payload: {
  alert_id?: number;
  all?: boolean;
}): Promise<{ updated: number; unread_count: number }> {
  return request("/api/trend/alerts/mark-read", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function fetchWebhookSettings(): Promise<WebhookSettingsPublic> {
  return request<WebhookSettingsPublic>("/api/settings/webhook");
}

export function updateWebhookSettings(payload: {
  enabled?: boolean;
  provider?: string;
  url?: string;
  telegram_chat_id?: string;
  clear_url?: boolean;
}): Promise<{ status: string; webhook: WebhookSettingsPublic; message: string }> {
  return request("/api/settings/webhook", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function testWebhookPush(payload?: {
  provider?: string;
  url?: string;
  telegram_chat_id?: string;
}): Promise<{ ok: boolean; provider: string; message: string }> {
  return request("/api/settings/webhook/test", {
    method: "POST",
    body: JSON.stringify(payload || {}),
    timeoutMs: 15_000,
  });
}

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
  summary: {
    folds_count: number;
    positive_oos_folds: number;
    avg_is_return_pct: number;
    avg_oos_return_pct: number;
    avg_oos_sharpe: number | null;
    worst_oos_drawdown_pct: number;
    total_oos_trades: number;
    oos_retention_ratio: number | null;
  } | null;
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

/* ------------------------------------------- PR #12: OpenBB Sources, Alerts & Named Watchlists */

export type MacroYieldPoint = {
  tenor: string;
  yield_pct: number;
  change_bps: number | null;
};

export type MacroSofrInfo = {
  rate: number;
  change_bps: number | null;
  effective_date: string | null;
  volume_billions: number | null;
  source: string;
};

export type MacroRatesResponse = {
  available: boolean;
  quality_status: QualityStatus;
  as_of_date: string | null;
  fetched_at: string;
  cache_hit: boolean;
  sources_used: string[];
  errors: string[];
  curve: MacroYieldPoint[];
  yields: Record<string, number>;
  spread_10y_2y: number | null;
  spread_10y_3m: number | null;
  inverted: boolean;
  curve_signal: "NORMAL" | "FLAT" | "INVERTED" | "UNAVAILABLE" | string;
  curve_label_zh: string;
  sofr: MacroSofrInfo | null;
};

export type ProviderResilienceEntry = {
  in_cooldown: boolean;
  cooldown_remaining_s: number;
  cooldown_reason: string | null;
  consecutive_failures: number;
  cooldown_triggers: number;
  last_success_at: string | null;
  last_failure_at: string | null;
  max_concurrency: number;
};

export type ResilienceSnapshot = {
  coalesced_hits: number;
  cooldown_skips: number;
  swr_refreshes: number;
  inflight_keys: number;
  failure_threshold: number;
  cooldown_seconds: number;
  providers: Record<string, ProviderResilienceEntry>;
};

export type ProviderCatalogItem = {
  id: string;
  name: string;
  tier: "ZERO_KEY" | "OPTIONAL_KEY" | string;
  configured: boolean;
  markets: string[];
  capabilities: string[];
  origin: string;
  description: string;
  runtime_status: "HEALTHY" | "READY" | "DEGRADED" | "COOLDOWN" | "OPTIONAL_UNCONFIGURED" | string;
  latency_ms: number | null;
  error_count: number;
  last_sync: string | null;
  in_cooldown: boolean;
  cooldown_remaining_s: number;
  cooldown_reason: string | null;
};

export type ProviderCatalogResponse = {
  providers: ProviderCatalogItem[];
  fallback_chains: Record<string, string[]>;
  resilience: ResilienceSnapshot;
  as_of: string;
};

export type PriceAlertItem = {
  id: number;
  symbol: string;
  market: string;
  target_type: "PRICE" | "SMA" | string;
  condition: "ABOVE" | "BELOW" | string;
  target_price: number | null;
  sma_period: number | null;
  last_side: "ABOVE" | "BELOW" | null;
  active: boolean;
  triggered: boolean;
  triggered_at: string | null;
  triggered_price: number | null;
  triggered_reference: number | null;
  note: string;
  notify_webhook: boolean;
  expires_at: string | null;
  created_at: string | null;
  updated_at: string | null;
  summary_zh: string;
  current_price: number | null;
  current_sma: number | null;
  distance_pct: number | null;
  already_met?: boolean;
};

export type PriceAlertsListResponse = {
  items: PriceAlertItem[];
  count: number;
  active_count: number;
  triggered_count: number;
};

export type PriceAlertCheckResponse = {
  checked: number;
  expired: number;
  triggered_count: number;
  triggered: PriceAlertItem[];
  webhook_dispatches: Record<string, unknown>[];
  checked_at: string;
};

export type WatchlistGroup = {
  id: string;
  name: string;
  description: string;
  symbols: string[];
  count: number;
  updated_at: string;
};

export type WatchlistGroupsResponse = {
  groups: WatchlistGroup[];
  count: number;
  persisted: boolean;
  updated_at: string | null;
};

export function fetchMacroRates(refresh = false): Promise<MacroRatesResponse> {
  const qs = refresh ? "?refresh=true" : "";
  return request(`/api/market/macro${qs}`, { timeoutMs: 20_000 });
}

export function fetchProviderCatalog(): Promise<ProviderCatalogResponse> {
  return request("/api/market/providers/catalog");
}

export function fetchPriceAlerts(params?: {
  symbol?: string;
  active_only?: boolean;
}): Promise<PriceAlertsListResponse> {
  const qs = new URLSearchParams();
  if (params?.symbol) qs.set("symbol", params.symbol.trim().toUpperCase());
  if (params?.active_only) qs.set("active_only", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request(`/api/alerts${suffix}`);
}

export function createPriceAlert(payload: {
  symbol: string;
  target_type: "PRICE" | "SMA";
  condition: "ABOVE" | "BELOW";
  target_price?: number;
  sma_period?: 20 | 50 | 100 | 200;
  note?: string;
  notify_webhook?: boolean;
  expires_in_days?: number;
}): Promise<{ status: string; alert: PriceAlertItem }> {
  return request("/api/alerts", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function updatePriceAlert(
  alertId: number,
  payload: {
    active?: boolean;
    target_price?: number;
    note?: string;
    notify_webhook?: boolean;
    reset_trigger?: boolean;
  },
): Promise<{ status: string; alert: PriceAlertItem }> {
  return request(`/api/alerts/${alertId}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function deletePriceAlert(alertId: number): Promise<{ status: string; id: number }> {
  return request(`/api/alerts/${alertId}`, { method: "DELETE" });
}

export function checkPriceAlerts(opts?: {
  refresh?: boolean;
  symbol?: string;
}): Promise<PriceAlertCheckResponse> {
  const qs = new URLSearchParams();
  if (opts?.refresh) qs.set("refresh", "true");
  if (opts?.symbol) qs.set("symbol", opts.symbol.trim().toUpperCase());
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request(`/api/alerts/check${suffix}`, {
    method: "POST",
    timeoutMs: 30_000,
  });
}

export function fetchWatchlistGroups(): Promise<WatchlistGroupsResponse> {
  return request("/api/workbench/watchlist/groups");
}

export function createWatchlistGroup(payload: {
  name: string;
  description?: string;
  symbols?: string[];
}): Promise<{ status: string; group: WatchlistGroup } & WatchlistGroupsResponse> {
  return request("/api/workbench/watchlist/groups", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function deleteWatchlistGroup(
  groupId: string,
): Promise<{ status: string } & WatchlistGroupsResponse> {
  return request(`/api/workbench/watchlist/groups/${encodeURIComponent(groupId)}`, {
    method: "DELETE",
  });
}

export function addSymbolToWatchlistGroup(
  groupId: string,
  symbol: string,
): Promise<{ status: string; group: WatchlistGroup } & WatchlistGroupsResponse> {
  return request(`/api/workbench/watchlist/groups/${encodeURIComponent(groupId)}/items`, {
    method: "POST",
    body: JSON.stringify({ symbol }),
  });
}

export function removeSymbolFromWatchlistGroup(
  groupId: string,
  symbol: string,
): Promise<{ status: string; group: WatchlistGroup } & WatchlistGroupsResponse> {
  return request(
    `/api/workbench/watchlist/groups/${encodeURIComponent(groupId)}/items/${encodeURIComponent(symbol)}`,
    { method: "DELETE" },
  );
}

// ---------------------------------------------------------------------------
// QuantPilot v3.3 Radar Risk Suite: Regime, Options Wall, Macro Calendar & Signal Ledger
// ---------------------------------------------------------------------------

export type VixRegimeSnapshot = {
  available: boolean;
  degraded: boolean;
  state:
    | "BACKWARDATION_BRAKE"
    | "WASHOUT_BOTTOM_WINDOW"
    | "ELEVATED_CAUTION"
    | "CALM_CONTANGO"
    | "UNAVAILABLE"
    | string;
  tone: "positive" | "negative" | "caution" | "neutral" | string;
  badge_zh: string;
  summary_zh: string;
  session_code: string;
  hard_brake: boolean;
  bottom_window_active: boolean;
  bottom_premarket_preview: boolean;
  vix_spot: number | null;
  vix_pct: number | null;
  vix3m_spot: number | null;
  vix_term_ratio: number | null;
  term_structure_state: string;
  term_structure_zh: string;
  vix_10d_peak: number | null;
  vix_drawdown_from_peak_pct: number | null;
  vxn_spot: number | null;
  vxn_vix_spread: number | null;
  tech_deleverage: boolean;
  tech_fear_zh: string;
  vvix_spot: number | null;
  as_of: string | null;
  updated_at: string;
};

export type CrossMarketLiquiditySnapshot = {
  available: boolean;
  degraded: boolean;
  stress_level: "calm" | "warn" | "danger" | "degraded" | string;
  stress_count: number;
  stress_flags: string[];
  credit_stress: boolean;
  dxy_tightening: boolean;
  carry_unwind: boolean;
  hyg_ief_ratio: number | null;
  hyg_ief_1d_pct: number | null;
  hyg_ief_5d_pct: number | null;
  dxy_spot: number | null;
  dxy_1d_pct: number | null;
  dxy_5d_pct: number | null;
  usdjpy_spot: number | null;
  usdjpy_1d_pct: number | null;
  usdjpy_5d_pct: number | null;
  badge_zh: string;
  summary_zh: string;
  updated_at: string;
};

export type DefensiveFlightSnapshot = {
  available: boolean;
  is_alert: boolean;
  flight_score: number | null;
  def_mean_pct: number | null;
  off_mean_pct: number | null;
  source_mode: string;
  session_code: string;
  summary_zh: string;
};

export type MacroCalendarEvent = {
  id: string;
  event_code: string;
  title: string;
  title_zh: string;
  country: string;
  impact: string;
  scheduled_at_utc: string;
  forecast: string | null;
  previous: string | null;
  actual: string | null;
  minutes_to_release: number;
  in_blackout: boolean;
  in_warning: boolean;
  released: boolean;
};

export type MacroCalendarSnapshot = {
  available: boolean;
  degraded: boolean;
  blackout_active: boolean;
  upcoming_warning: boolean;
  blackout_events: MacroCalendarEvent[];
  upcoming_events: MacroCalendarEvent[];
  next_event: MacroCalendarEvent | null;
  events: MacroCalendarEvent[];
  banner_zh: string;
  evaluated_at: string;
};

export type MarketRegimeResponse = {
  vix_regime: VixRegimeSnapshot;
  cross_market_liquidity: CrossMarketLiquiditySnapshot;
  defensive_flight: DefensiveFlightSnapshot;
  macro_calendar: MacroCalendarSnapshot;
  risk_lock: RiskLockInfo;
  updated_at: string;
};

export type OptionsWallLevel = {
  strike: number;
  volume: number;
  open_interest: number;
  dollar_premium: number;
  unusual_opening: boolean;
  option_type: "Call" | "Put" | string;
};

export type OptionsWallResponse = {
  symbol: string;
  market?: string;
  supported: boolean;
  available: boolean;
  degraded?: boolean;
  reason?: string;
  expiration?: string;
  days_to_expiry?: number | null;
  spot_price?: number | null;
  is_inverse_etf?: boolean;
  call_volume?: number;
  put_volume?: number;
  call_dollar_premium?: number;
  put_dollar_premium?: number;
  volume_pcr?: number;
  dollar_pcr?: number;
  effective_pcr?: number;
  sentiment?: string;
  sentiment_tone?: string;
  sentiment_zh?: string;
  call_wall?: OptionsWallLevel | null;
  put_wall?: OptionsWallLevel | null;
  atm_iv_pct?: number | null;
  expected_move_pct?: number | null;
  expected_low?: number | null;
  expected_high?: number | null;
  source?: string;
  updated_at?: string;
};

export type SplitGuardMeta = {
  split_detected?: boolean;
  split_healed?: boolean;
  split_factor?: number | null;
  healed_bars?: number;
  split_date?: string | null;
  split_suspect_unhealed?: boolean;
  suspect_ratio?: number | null;
  warning_zh?: string | null;
};

export type SymbolGuardsResponse = {
  symbol: string;
  market: string;
  crash_halt: CrashHaltInfo;
  split_guard?: SplitGuardMeta | null;
};

export type SignalLedgerItem = {
  id: number;
  dedupe_key: string;
  source: string;
  signal_type: string;
  signal_label_zh: string;
  direction: "LONG" | "BEAR_DEFENSE" | string;
  symbol: string;
  market: string;
  title: string;
  trigger_date: string;
  triggered_at: string | null;
  entry_price: number;
  reference_level: number | null;
  p_pred?: number | null;
  stop_loss_price?: number | null;
  target_1_price?: number | null;
  t1_stop_outcome?: "WIN" | "LOSS" | "OPEN" | string | null;
  t1_stop_resolved_date?: string | null;
  status: "OPEN" | "PARTIAL" | "COMPLETE" | string;
  settled: boolean;
  outcome_hit: boolean | null;
  primary_ret_pct: number | null;
  ret_source: string | null;
  ret_eod_pct: number | null;
  ret_t3_pct: number | null;
  ret_t5_pct: number | null;
  mae_pct: number | null;
  mfe_pct: number | null;
  backfilled_at: string | null;
};

export type SignalLedgerSummaryResponse = {
  days: number;
  total_records: number;
  settled_total: number;
  long_stats: {
    total: number;
    settled: number;
    wins: number;
    win_rate_pct: number | null;
    avg_eod_pct: number | null;
    avg_t3_pct: number | null;
    avg_t5_pct: number | null;
    avg_mae_pct: number | null;
    avg_mfe_pct: number | null;
  };
  defense_stats: {
    total: number;
    settled: number;
    effective_hits: number;
    effectiveness_pct: number | null;
    avg_eod_pct: number | null;
    avg_t3_pct: number | null;
    avg_mae_pct: number | null;
  };
  calibration?: SignalCalibrationSummary;
  items: SignalLedgerItem[];
};

export function fetchMarketRegime(refresh = false): Promise<MarketRegimeResponse> {
  return request(`/api/market/regime${refresh ? "?refresh=true" : ""}`, { timeoutMs: 25_000 });
}

export function fetchOptionsWall(symbol: string, refresh = false): Promise<OptionsWallResponse> {
  return request(
    `/api/market/options/${encodeURIComponent(symbol)}${refresh ? "?refresh=true" : ""}`,
    { timeoutMs: 25_000 },
  );
}

export function fetchMacroCalendar(refresh = false): Promise<MacroCalendarSnapshot> {
  return request(`/api/market/macro-calendar${refresh ? "?refresh=true" : ""}`, { timeoutMs: 15_000 });
}

export function fetchSymbolGuards(symbol: string): Promise<SymbolGuardsResponse> {
  return request(`/api/market/guards/${encodeURIComponent(symbol)}`, { timeoutMs: 15_000 });
}

export function fetchSignalLedger(days = 30, limit = 50): Promise<SignalLedgerSummaryResponse> {
  return request(`/api/signals/ledger?days=${days}&limit=${limit}`, { timeoutMs: 15_000 });
}

export function backfillSignalLedger(): Promise<{
  backfill: { checked: number; updated: number; completed: number; max_settled_date: string };
  ledger: SignalLedgerSummaryResponse;
}> {
  return request("/api/signals/ledger/backfill", { method: "POST", timeoutMs: 30_000 });
}

// ---------------------------------------------------------------------------
// QuantPilot v3.5: 5Y Calibrated LightGBM + 15D Spacetime + Static S/R + 4D Thermometer
// ---------------------------------------------------------------------------

export type CycleWindowTag = {
  step: number;
  date: string;
  price: number;
  ret_pct: number;
};

export type SpacetimePoint = {
  step: number;
  date: string;
  p25_ret_pct: number;
  p50_ret_pct: number;
  p75_ret_pct: number;
  p25_price: number;
  p50_price: number;
  p75_price: number;
};

export type SpacetimeProjection15d = {
  available: boolean;
  symbol: string;
  reason?: string;
  calendar_mode: "CONTINUOUS_24X7" | "TRADING_DAYS" | string;
  calendar_label_zh?: string;
  anchor_date?: string;
  anchor_price?: number;
  model_anchor_price?: number;
  reanchored_live?: boolean;
  horizon_days: number;
  k_neighbors?: number;
  analog_match_dates?: string[];
  mean_neighbor_distance?: number;
  dominant_cycle_days?: number[];
  fft_weight?: number;
  regime_brake_applied?: boolean;
  cycle_resistance_window?: CycleWindowTag | null;
  cycle_support_window?: CycleWindowTag | null;
  history_tail?: { date: string; close: number }[];
  points: SpacetimePoint[];
};

export type ModelQualityGate = {
  passed: boolean;
  status: "VERIFIED" | "WEAK_EDGE" | "FAILED_VALIDATION" | "INSUFFICIENT_OOS" | string;
  label_zh: string;
  reason_zh: string;
  oos_samples?: number;
  long_roc_auc?: number | null;
  long_brier_score?: number | null;
};

export type TripleBarrierSpec = {
  up_atr_mult: number;
  down_atr_mult: number;
  horizon_days: number;
};

export type PredictionSnapshotMeta = {
  source: "PRECOMPUTED_SNAPSHOT" | "ON_DEMAND_SINGLE_SYMBOL" | string;
  has_snapshot: boolean;
  generated_at: string | null;
  data_cutoff_date: string | null;
  age_hours: number | null;
  is_stale: boolean;
  status_label_zh: string;
};

export type PredictionRadarItem = {
  symbol: string;
  market: string;
  sector: string;
  as_of_date: string;
  last_close: number;
  live_price?: number;
  reanchored_live?: boolean;
  horizon_days: number;
  up_probability: number;
  down_probability: number;
  net_edge: number;
  net_edge_pp?: number;
  up_atr_mult?: number;
  down_atr_mult?: number;
  confidence_pct: number;
  direction: "BULLISH_SWING" | "BEARISH_RISK" | "CAUTIOUS_HOLD" | "NEUTRAL_RANGE" | string;
  direction_label_zh: string;
  expected_return_low_pct: number;
  expected_return_high_pct: number;
  atr_pct_14: number;
  cycle_support_window?: CycleWindowTag | null;
  cycle_resistance_window?: CycleWindowTag | null;
  calendar_mode?: string;
};

export type OosScorecard = {
  train_samples: number;
  oos_samples: number;
  embargo_days: number;
  long_roc_auc: number | null;
  long_brier_score: number | null;
  short_roc_auc: number | null;
  short_brier_score: number | null;
  top_conviction_hit_rate_pct: number | null;
  top_conviction_count: number;
  base_long_rate_pct: number;
};

export type FeatureImportanceItem = {
  feature: string;
  importance_pct: number;
};

export type ModelCardWindowObj = {
  start_date?: string | null;
  end_date?: string | null;
  sample_count?: number | null;
  embargo_days?: number | null;
};

export type ModelCardData = {
  schema_version?: string;
  model_id?: string;
  model_version?: string;
  generated_at?: string | null;
  data_cutoff_date?: string | null;
  target_definition?: string | null;
  target_horizon?: string | null;
  prediction_horizon_days?: number | null;
  train_window?: string | ModelCardWindowObj | null;
  oos_window?: string | ModelCardWindowObj | null;
  train_samples?: number;
  oos_samples?: number;
  embargo_days?: number;
  sample_count?: {
    total_settled?: number;
    train_samples?: number;
    oos_samples?: number;
    symbols_count?: number;
  } | null;
  missingness_rate?: number | null;
  missingness?: {
    feature_missing_rate?: number | null;
    label_unsettled_rate?: number | null;
    per_feature_max_missing_rate?: number | null;
  } | null;
  calibration_ece?: number | null;
  calibration_brier?: number | null;
  calibration?: {
    method?: string | null;
    long_brier_score?: number | null;
    short_brier_score?: number | null;
    long_ece?: number | null;
    short_ece?: number | null;
    calibration_quality?: string | null;
  } | null;
  oos_roc_auc?: number | null;
  null_baseline_auc?: number | null;
  null_baseline_brier?: number | null;
  null_baseline?: {
    method?: string | null;
    null_roc_auc?: number | null;
    prior_long_rate?: number | null;
    prior_short_rate?: number | null;
    null_brier_long?: number | null;
    null_brier_short?: number | null;
    brier_skill_score_long?: number | null;
    brier_skill_score_short?: number | null;
    beats_null_baseline?: boolean | null;
  } | null;
  bootstrap_ci_95?: [number, number] | { low: number; high: number } | null;
  confidence_interval_95?: {
    method?: string | null;
    n_bootstrap?: number | null;
    long_roc_auc_ci_95?: [number, number] | null;
    short_roc_auc_ci_95?: [number, number] | null;
    long_brier_ci_95?: [number, number] | null;
    short_brier_ci_95?: [number, number] | null;
  } | null;
  quality_gate_status?: string;
  quality_gate_passed?: boolean;
  formal_signal_eligible?: boolean;
  formal_signal_block_reason?: string | null;
  roc_auc_disclaimer?: string | null;
  limitations?: string[];
  [key: string]: unknown;
};

export type PredictionsRadarResponse = {
  available: boolean;
  model_version: string;
  generated_at?: string;
  data_cutoff_date?: string;
  horizon_days?: number;
  features_count?: number;
  regime_brake_active?: boolean;
  quality_gate?: ModelQualityGate;
  model_card?: ModelCardData | null;
  formal_signal_eligible?: boolean;
  triple_barrier_spec?: TripleBarrierSpec;
  snapshot_meta?: PredictionSnapshotMeta;
  parquet_lake?: {
    available?: boolean;
    rows?: number;
    symbols_count?: number;
    size_bytes?: number;
    date_min?: string | null;
    date_max?: string | null;
  } | null;
  oos_scorecard: OosScorecard | null;
  feature_importance: FeatureImportanceItem[];
  items: PredictionRadarItem[];
  reason?: string;
  disclaimer?: string;
};

export type SymbolPredictionResponse = {
  available: boolean;
  source?: "PRECOMPUTED_SNAPSHOT" | "ON_DEMAND_SINGLE_SYMBOL" | string;
  symbol: string;
  market: string;
  model_version: string;
  generated_at?: string;
  data_cutoff_date?: string | null;
  reason?: string;
  quality_gate?: ModelQualityGate;
  model_card?: ModelCardData | null;
  formal_signal_eligible?: boolean;
  triple_barrier_spec?: TripleBarrierSpec;
  snapshot_meta?: PredictionSnapshotMeta;
  prediction: PredictionRadarItem | null;
  spacetime_15d: SpacetimeProjection15d | null;
  oos_scorecard: OosScorecard | null;
  feature_importance: FeatureImportanceItem[];
  disclaimer?: string;
};

export type SrAnchorLevel = {
  level: "R2" | "R1" | "S1" | "S2" | string;
  role_zh: string;
  dynamic_role_zh?: string;
  price: number;
  distance_from_ref_pct: number;
  distance_from_spot_pct?: number;
  source: "REAL_CHIPS" | "GAP_PULLBACK" | "ATR_ESTIMATE" | string;
  source_label_zh: string;
  strength: number;
};

export type SrAnchorResponse = {
  available: boolean;
  symbol: string;
  market: string;
  trading_date: string;
  settled_as_of_date?: string;
  settled_bars_used?: number;
  reference_close?: number;
  spot_price?: number;
  atr_14?: number;
  atr_pct_14?: number;
  static_locked?: boolean;
  s1?: number;
  s2?: number;
  r1?: number;
  r2?: number;
  flip_state?:
    | "INTACT"
    | "S1_BREACHED"
    | "ALL_SUPPORT_BREACHED"
    | "R1_BROKEN"
    | "ALL_RESISTANCE_BROKEN"
    | string;
  state_label_zh?: string;
  tone?: "positive" | "negative" | "caution" | "neutral" | string;
  flipped_resistance?: number | null;
  flipped_support?: number | null;
  near_support_zone?: boolean;
  support_rebound_watch?: boolean;
  bottom_signal_suppressed?: boolean;
  suppression_reason_zh?: string | null;
  action_hint_zh?: string;
  delta_confirmation?: {
    status: "CONFIRMED" | "DIVERGENT" | "NEUTRAL" | string;
    label_zh: string;
    recent_delta_z: number;
    delta_source: string;
    delta_source_badge_zh: string;
  };
  levels?: Record<"R2" | "R1" | "S1" | "S2" | string, SrAnchorLevel>;
  reason?: string;
  locked_at?: string;
};

export type FuturesSentinelContract = {
  symbol: string;
  name_zh: string;
  available: boolean;
  spot: number | null;
  change_1d_pct: number | null;
  change_5d_pct: number | null;
  sma20_gap_pct: number | null;
  atr_proxy_pct: number | null;
  as_of: string | null;
};

export type MarketTemperatureDimension = {
  key:
    | "macro_bubble_score"
    | "intraday_bubble_score"
    | "macro_bottom_score"
    | "intraday_bottom_score"
    | string;
  title_zh: string;
  score: number;
  zone: string;
  status_zh: string;
  capped: boolean;
};

export type MarketTemperatureResponse = {
  available: boolean;
  degraded: boolean;
  session_code: string;
  basis: string;
  basis_label_zh?: string;
  tradable_universe_contaminated: boolean;
  pure_equity_count: number;
  excluded_non_equity_symbols: string[];
  vix_hard_brake_active?: boolean;
  futures_sentinel: {
    available: boolean;
    lead_state: "RISK_ON_LEAD" | "RISK_OFF_LEAD" | "NEUTRAL" | "UNAVAILABLE" | string;
    lead_badge_zh: string;
    mean_change_1d_pct?: number | null;
    contracts: FuturesSentinelContract[];
  };
  scores: {
    macro_bubble_score: number;
    intraday_bubble_score: number;
    macro_bottom_score: number;
    intraday_bottom_score: number;
  } | null;
  dimensions?: MarketTemperatureDimension[];
  breadth_snapshot?: {
    mean_change_1d_pct: number;
    mean_change_5d_pct: number;
    mean_sma20_gap_pct: number;
    mean_rsi_14: number;
    up_breadth_pct: number;
    overbought_pct: number;
    oversold_pct: number;
  };
  reason?: string;
  updated_at: string;
};

export function fetchPredictionsRadar(
  reanchorLive = true,
  opts?: { signal?: AbortSignal },
): Promise<PredictionsRadarResponse> {
  return request(
    `/api/predictions/radar?reanchor_live=${reanchorLive ? "true" : "false"}`,
    { timeoutMs: 25_000, signal: opts?.signal },
  );
}

export function fetchSymbolPrediction(
  symbol: string,
  reanchorLive = true,
  opts?: { signal?: AbortSignal },
): Promise<SymbolPredictionResponse> {
  return request(
    `/api/predictions/${encodeURIComponent(symbol)}?reanchor_live=${reanchorLive ? "true" : "false"}`,
    { timeoutMs: 35_000, signal: opts?.signal },
  );
}

export function triggerPredictionsTraining(payload?: {
  symbols?: string[];
  period?: "1y" | "2y" | "3y" | "5y";
  horizon?: number;
}): Promise<PredictionsRadarResponse> {
  return request("/api/predictions/train", {
    method: "POST",
    body: JSON.stringify(payload || { period: "5y", horizon: 10 }),
    timeoutMs: 120_000,
  });
}

export function fetchSrAnchors(symbol: string, refresh = false): Promise<SrAnchorResponse> {
  return request(
    `/api/market/sr-anchors/${encodeURIComponent(symbol)}${refresh ? "?refresh=true" : ""}`,
    { timeoutMs: 20_000 },
  );
}

export function fetchMarketTemperature(refresh = false): Promise<MarketTemperatureResponse> {
  return request(`/api/market/temperature${refresh ? "?refresh=true" : ""}`, { timeoutMs: 25_000 });
}


// ---------------------------------------------------------------------------
// QuantPilot v3.6 Track A: Trading Laws Gate, Brier Calibration & Pine v6 Export
// ---------------------------------------------------------------------------

export type SignalCalibrationBin = {
  bin_label: string;
  p_min: number;
  p_max: number;
  count: number;
  wins: number;
  mean_p_pred: number | null;
  actual_hit_rate: number | null;
  calibration_gap: number | null;
};

export type SignalCalibrationSummary = {
  total_prob_calls: number;
  resolved_count: number;
  open_count: number;
  min_resolved_for_correction: number;
  calibration_active: boolean;
  hit_rate: number | null;
  mean_p_pred: number | null;
  brier_score: number | null;
  downward_scale_factor: number;
  loss_streak: number;
  last_loss_date: string | null;
  t1_race_stats: {
    resolved: number;
    wins: number;
    losses: number;
    open: number;
    win_rate_pct: number | null;
  };
  bins: SignalCalibrationBin[];
};

export type SignalCalibrationReportResponse = SignalCalibrationSummary & {
  days: number;
  filters: {
    symbol: string | null;
    source: string | null;
    signal_type: string | null;
  };
  total_ledger_records: number;
};

export type TradeLawCheckItem = {
  law: string;
  label_zh: string;
  source: string;
  status: "pass" | "cut" | "fail";
  detail: string;
};

export type TradeLawsEvaluationResponse = {
  symbol: string;
  market: string;
  side: "BUY" | "SELL" | string;
  equity: number;
  metrics: {
    last_close: number | null;
    last_bar_date: string | null;
    atr14: number | null;
    avg_volume_20d: number | null;
    avg_dollar_volume_20d: number | null;
  };
  verdict: "GO" | "GO_SMALLER" | "NO_GO";
  veto_equivalent: "ALLOW" | "REDUCE_HALF" | "VETO_BLOCK";
  size_factor: number;
  passed_count: number;
  cut_count: number;
  failed_count: number;
  summary: string;
  stripped_fields: string[];
  numbers: {
    unit_risk?: number;
    edge_sentences?: number;
    entry_vs_last_atr?: number;
    p_source?: string;
    p_win_raw?: number;
    p_win_calibrated?: number;
    p_win_used?: number;
    avg_win_r?: number;
    cost_r?: number;
    ev_r?: number;
    fair_value?: number;
    kelly_full?: number;
    kelly_quarter_risk_pct?: number;
    base_risk_pct?: number;
    pct_of_adv?: number;
    gap_loss_pct?: number;
    recommended_quantity?: number;
  };
  results: TradeLawCheckItem[];
};

export type PineScriptExportResponse = {
  symbol: string;
  interval: string;
  pine_version: string;
  filename: string;
  verdict: string;
  direction: string;
  levels: {
    entry: number | null;
    stop_loss: number | null;
    target_1: number | null;
    target_2: number | null;
    p_win: number | null;
    ev_r: number | null;
  };
  zhongshu_count: number;
  webhook_template?: {
    endpoint_path: string;
    direct_backend_path: string;
    auth_mode: string;
    execution_guard: string;
    sample_payload: Record<string, unknown>;
  };
  script: string;
};

export function fetchSignalCalibration(params?: {
  days?: number;
  symbol?: string;
  source?: string;
  signal_type?: string;
  min_resolved?: number;
}): Promise<SignalCalibrationReportResponse> {
  const qs = new URLSearchParams();
  if (params?.days !== undefined) qs.set("days", String(params.days));
  if (params?.symbol) qs.set("symbol", params.symbol.trim().toUpperCase());
  if (params?.source) qs.set("source", params.source.trim().toUpperCase());
  if (params?.signal_type) qs.set("signal_type", params.signal_type.trim().toUpperCase());
  if (params?.min_resolved !== undefined) qs.set("min_resolved", String(params.min_resolved));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request(`/api/signals/calibration${suffix}`, { timeoutMs: 15_000 });
}

export function evaluateTradeLaws(payload: {
  symbol: string;
  side?: "BUY" | "SELL" | string;
  account_id?: number;
  quantity?: number;
  entry_price?: number | null;
  stop_loss_price?: number | null;
  target_1_price?: number | null;
  target_2_price?: number | null;
  take_profit_price?: number | null;
  p_win?: number | null;
  thesis?: string;
  edge?: string;
  other_side?: string;
  invalidation?: string;
  unpaid_risks?: string[];
  committee_direction?: string | null;
  bear_thesis?: string;
  has_bear_case?: boolean;
  oos_end?: string | null;
  backtest_recent_return?: number | null;
  backtest_older_return?: number | null;
  embargo_bars?: number | null;
  max_lookback_bars?: number | null;
  horizon_bars?: number | null;
}): Promise<TradeLawsEvaluationResponse> {
  return request("/api/trading/laws/evaluate", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 25_000,
  });
}

export function fetchSymbolPineScript(
  symbol: string,
  params?: {
    interval?: string;
    allow_short?: boolean;
    preset?: ChanlunPreset;
    entry?: number | null;
    stop_loss?: number | null;
    target_1?: number | null;
    target_2?: number | null;
    verdict?: string;
    p_win?: number | null;
    ev_r?: number | null;
    refresh?: boolean;
  },
): Promise<PineScriptExportResponse> {
  const sym = encodeURIComponent(symbol.trim().toUpperCase());
  const qs = new URLSearchParams();
  if (params?.interval) qs.set("interval", params.interval);
  if (params?.allow_short) qs.set("allow_short", "true");
  if (params?.preset && params.preset !== "practical") qs.set("preset", params.preset);
  if (params?.entry != null) qs.set("entry", String(params.entry));
  if (params?.stop_loss != null) qs.set("stop_loss", String(params.stop_loss));
  if (params?.target_1 != null) qs.set("target_1", String(params.target_1));
  if (params?.target_2 != null) qs.set("target_2", String(params.target_2));
  if (params?.verdict) qs.set("verdict", params.verdict);
  if (params?.p_win != null) qs.set("p_win", String(params.p_win));
  if (params?.ev_r != null) qs.set("ev_r", String(params.ev_r));
  if (params?.refresh) qs.set("refresh", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request(`/api/trend/${sym}/pine${suffix}`, { timeoutMs: 25_000 });
}

export type OrderflowBarPoint = {
  idx: number;
  time: ChanlunTime;
  label: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
  buy_vol: number;
  sell_vol: number;
  delta: number;
  cvd: number;
  session_key: string;
  session_reset: boolean;
  delta_z: number;
  trend_z: number;
  heat_intensity: number;
  regime: "BUY_EXTREME" | "SELL_EXTREME" | "BUY_BIAS" | "SELL_BIAS" | "NEUTRAL" | string;
  is_extreme: boolean;
};

export type OrderflowEvent = {
  category: "CVD_DIVERGENCE" | "CLIMAX" | "ABSORPTION_PRINT" | string;
  kind: string;
  side: "BULLISH" | "BEARISH" | string;
  label_zh: string;
  pivot_idx?: number;
  extreme_idx?: number;
  confirm_idx: number;
  time: ChanlunTime;
  label: string;
  price: number;
  drift_z?: number;
  peak_z?: number;
  counter_z?: number;
  detail_zh: string;
};

export type LegDeltaProfileRow = {
  bin_index: number;
  price_low: number;
  price_high: number;
  price_mid: number;
  buy_vol: number;
  sell_vol: number;
  total_vol: number;
  net_delta: number;
  imbalance_ratio: number;
  norm_width: number;
  side: "BUY" | "SELL" | "NEUTRAL" | string;
  is_neutral: boolean;
  is_poc: boolean;
  is_dpoc: boolean;
};

export type LegDeltaProfile = {
  available: boolean;
  leg_direction: "UP" | "DOWN" | "NEUTRAL" | string;
  pivot_idx: number;
  pivot_label: string | null;
  pivot_price: number | null;
  bars_in_leg: number;
  price_min: number | null;
  price_max: number | null;
  poc_price: number | null;
  dpoc_price: number | null;
  dpoc_delta: number | null;
  dpoc_side: "BUY" | "SELL" | "NEUTRAL" | string;
  leg_net_delta: number;
  leg_total_vol: number;
  absorption_hint_zh: string;
  rows: LegDeltaProfileRow[];
};

export type OrderflowAnalysisResponse = {
  symbol: string;
  canonical_symbol: string;
  market: string;
  currency: string;
  requested_interval: string;
  effective_interval: string;
  generated_at: string;
  available: boolean;
  bars_count: number;
  delta_source: "TRUE" | "LTF_PROXY" | "BAR_PROXY" | string;
  delta_source_badge_zh: string;
  fidelity_pct_range: string;
  fidelity_label_zh: string;
  provider: string;
  ltf_coverage_pct: number;
  degraded_from: string | null;
  anchor: "session" | "continuous" | string;
  summary: {
    stance: "BULLISH" | "BEARISH" | "NEUTRAL" | string;
    stance_label_zh: string;
    latest_delta: number;
    latest_delta_z: number;
    latest_trend_z?: number;
    latest_regime?: string;
    latest_cvd: number;
    recent_bull_events: number;
    recent_bear_events: number;
    headline_zh: string;
  };
  series: OrderflowBarPoint[];
  events: OrderflowEvent[];
  divergences: OrderflowEvent[];
  climax_markers: OrderflowEvent[];
  absorption_prints: OrderflowEvent[];
  leg_profile: LegDeltaProfile;
};

export function fetchOrderflowAnalysis(
  symbol: string,
  params?: {
    interval?: "1d" | "60m" | string;
    lookback?: number;
    anchor?: "session" | "continuous";
    refresh?: boolean;
  },
): Promise<OrderflowAnalysisResponse> {
  const sym = encodeURIComponent(symbol.trim().toUpperCase());
  const qs = new URLSearchParams();
  if (params?.interval) qs.set("interval", params.interval);
  if (params?.lookback) qs.set("lookback", String(params.lookback));
  if (params?.anchor) qs.set("anchor", params.anchor);
  if (params?.refresh) qs.set("refresh", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<OrderflowAnalysisResponse>(`/api/orderflow/${sym}${suffix}`, {
    timeoutMs: 35_000,
  });
}

/* ------------------------------------------- v3.7 PR-A: Cash-Parking & Strategy Robustness */

export type CashParkingPoint = {
  date: string;
  equity: number;
  unparked_equity: number;
  benchmark: number | null;
  sleeve_state: "SATELLITE" | "PARKED_ETF" | "DEFENSIVE_CASH" | string;
  drawdown_pct: number;
};

export type CashParkingResponse = {
  success: boolean;
  mode: "single" | "rotation" | string;
  symbol: string;
  satellite_symbols: string[];
  strategy_id?: string;
  top_k?: number;
  rebalance_days?: number;
  period?: string;
  completed_at?: string;
  parking: {
    symbol: string;
    available: boolean;
    requested_sma_window: number;
    sma_window_used: number;
    risk_free_annual_pct: number;
    parking_switches: number;
    switching_cost_total: number;
  };
  attribution: {
    parked_total_return_pct: number;
    unparked_return_pct: number;
    parking_alpha_contribution_pct: number;
    parked_sharpe: number | null;
    unparked_sharpe: number | null;
    parked_max_dd_pct: number;
    unparked_max_dd_pct: number;
    satellite_active_days: number;
    parked_etf_days: number;
    defensive_cash_days: number;
    satellite_exposure_pct: number;
    parked_etf_exposure_pct: number;
    defensive_cash_exposure_pct: number;
  };
  parked_metrics: BacktestMetrics;
  unparked_metrics: BacktestMetrics;
  rebalance_log?: {
    date: string;
    selected_symbols: string[];
    idle_weight: number;
    parked_in_etf: boolean;
  }[];
  equity_curve: CashParkingPoint[];
};

export type ParamHeatmapCell = {
  row: number;
  col: number;
  x_value: number;
  y_value: number;
  valid: boolean;
  classification: "ROBUST_PLATEAU" | "ACCEPTABLE" | "ISOLATED_SPIKE" | "UNPROFITABLE" | "INVALID_PAIR" | string;
  sharpe_ratio: number | null;
  total_return_pct: number | null;
  max_drawdown_pct: number | null;
  trade_count: number;
  oos_return_pct: number | null;
  neighbor_mean_sharpe: number | null;
  neighbor_std_sharpe: number | null;
  plateau_score: number | null;
};

export type ParamHeatmapResponse = {
  success: boolean;
  symbol: string;
  strategy_id: string;
  period?: string;
  x_param: string;
  x_label: string;
  x_values: number[];
  y_param: string;
  y_label: string;
  y_values: number[];
  oos_evaluated: boolean;
  counts: Record<string, number>;
  plateau_ratio_pct: number;
  verdict: "ROBUST_SURFACE" | "SPIKE_OVERFIT_RISK" | "NARROW_VIABLE" | "UNPROFITABLE_SURFACE" | string;
  verdict_label_zh: string;
  recommended_cell: ParamHeatmapCell | null;
  cells: ParamHeatmapCell[];
};

export type MonteCarloFanPoint = {
  trade_step: number;
  p5: number;
  p25: number;
  p50: number;
  p75: number;
  p95: number;
};

export type MonteCarloHistogramBin = {
  bin_label: string;
  dd_low: number;
  dd_high: number;
  count: number;
  freq_pct: number;
};

export type MonteCarloStressResponse = {
  success: boolean;
  symbol?: string | null;
  strategy_id?: string;
  verdict: "RESILIENT" | "MODERATE_TAIL_RISK" | "FRAGILE" | "INSUFFICIENT_TRADES" | string;
  verdict_label_zh: string;
  trade_count: number;
  n_sims: number;
  stress_params?: {
    slippage_shock_bps: number;
    skip_prob: number;
    dd_threshold_pct: number;
    seed: number;
  };
  summary: {
    p5_return_pct: number;
    p50_return_pct: number;
    p95_return_pct: number;
    p50_max_dd_pct: number;
    p95_max_dd_pct: number;
    p99_max_dd_pct: number;
    prob_dd_exceeds_threshold_pct: number;
    prob_loss_pct: number;
    p5_terminal_equity: number;
    p50_terminal_equity: number;
    p95_terminal_equity: number;
  } | null;
  fan_curve: MonteCarloFanPoint[];
  dd_histogram: MonteCarloHistogramBin[];
};

export function runCashParkingBacktest(payload: {
  mode?: "single" | "rotation";
  symbol?: string;
  satellite_symbols?: string[] | string;
  parking_symbol?: string;
  strategy_id?: string;
  params?: Record<string, unknown>;
  period?: string;
  sma_window?: number;
  top_k?: number;
  rebalance_days?: number;
  risk_free_annual_pct?: number;
  initial_capital?: number;
  commission?: number;
  slippage_pct?: number;
  stop_loss_pct?: number | null;
  take_profit_pct?: number | null;
  cooldown_bars?: number;
  trailing_stop_pct?: number | null;
  partial_tp_pct?: number | null;
  closed_bars_only?: boolean;
}): Promise<CashParkingResponse> {
  return request("/api/backtest/cash-parking", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 90_000,
  });
}

export function runParamHeatmap(payload: {
  symbol: string;
  strategy_id: string;
  period?: string;
  params?: Record<string, unknown>;
  x_param?: string;
  x_values?: number[];
  y_param?: string;
  y_values?: number[];
  initial_capital?: number;
  commission?: number;
  slippage_pct?: number;
  stop_loss_pct?: number | null;
  take_profit_pct?: number | null;
  cooldown_bars?: number;
}): Promise<ParamHeatmapResponse> {
  return request("/api/backtest/param-heatmap", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 90_000,
  });
}

export function runMonteCarloStress(payload: {
  trades?: unknown[];
  symbol?: string;
  strategy_id?: string;
  period?: string;
  initial_capital?: number;
  n_sims?: number;
  slippage_shock_bps?: number;
  skip_prob?: number;
  dd_threshold_pct?: number;
  seed?: number;
}): Promise<MonteCarloStressResponse> {
  return request("/api/backtest/monte-carlo", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 60_000,
  });
}

/* ------------------------------------------- v3.7 PR-B: Orderflow ML Purged OOS Ablation */

export type OrderflowAblationFeatureRow = {
  feature: string;
  label_zh: string;
  importance_share_pct: number;
  rank_of_28: number;
};

export type OrderflowAblationResponse = {
  available: boolean;
  generated_at?: string;
  horizon_days?: number;
  embargo_days: number;
  train_rows?: number;
  oos_rows?: number;
  symbols_count?: number;
  delta_source: string;
  delta_source_badge_zh?: string;
  fidelity_pct_range: string;
  decision: "PROMOTE_28F" | "KEEP_24F" | string;
  verdict_label_zh: string;
  baseline_24f?: {
    feature_count: number;
    roc_auc: number | null;
    brier_score: number | null;
    top_quantile_hit_rate: number | null;
  };
  augmented_28f?: {
    feature_count: number;
    roc_auc: number | null;
    brier_score: number | null;
    top_quantile_hit_rate: number | null;
  };
  deltas?: {
    roc_auc_delta: number;
    brier_score_delta: number;
    top_quantile_hit_rate_delta: number;
    orderflow_total_importance_pct: number;
  };
  orderflow_features?: OrderflowAblationFeatureRow[];
};

export function fetchOrderflowAblation(refresh = false): Promise<OrderflowAblationResponse> {
  const qs = refresh ? "?refresh=true" : "";
  return request<OrderflowAblationResponse>(`/api/predictions/ablation${qs}`, {
    timeoutMs: 60_000,
  });
}


/* ------------------------------------------- v3.8 PR-A: Cross-Symbol Portfolio Risk Radar & Stress */

export type PortfolioCrowdingPair = {
  symbol_a: string;
  symbol_b: string;
  correlation: number;
  combined_weight_pct: number;
  severity: "HIGH_CROWDING" | "ELEVATED_CORRELATION" | string;
  label_zh: string;
};

export type PortfolioDiagnosticPosition = {
  symbol: string;
  name: string;
  native_currency: string;
  market_bucket: string;
  current_weight_pct: number;
  risk_contribution_pct: number;
  hrp_target_weight_pct: number;
  min_cvar_target_weight_pct: number;
  delta_hrp_pct: number;
  action: "TRIM" | "ADD" | "HOLD" | string;
  action_label_zh: string;
  beta_spy: number;
  annualized_vol_pct: number;
  value_by_fx: Record<string, number>;
};

export type PortfolioStressFxView = {
  total_shock_pnl: number;
  asset_shock_pnl: number;
  fx_shock_pnl: number;
  shock_pct: number;
  post_stress_nav: number;
};

export type PortfolioStressScenario = {
  id: string;
  title_zh: string;
  subtitle_zh: string;
  worst_driver_symbol: string;
  worst_driver_shock_pct: number;
  multi_fx: Record<string, PortfolioStressFxView>;
};

export type PortfolioHedgeCandidate = {
  symbol: string;
  name: string;
  role_zh: string;
  corr_to_portfolio: number | null;
  annualized_vol_pct: number | null;
  mirror_mutex_warning: string | null;
};

export type PortfolioDiagnosticsResponse = {
  available: boolean;
  reason?: string;
  as_of: string;
  source_mode: "HOLDINGS" | "WATCHLIST_PREVIEW" | "CUSTOM_BASKET" | string;
  source_note_zh: string;
  alignment_mode?: string;
  aligned_days?: number;
  date_range?: string;
  display_currency: string;
  fx_quality: string;
  fx_rates_per_usd: Record<string, number>;
  multi_fx_totals?: Record<
    string,
    {
      total_equity: number;
      holdings_value: number;
      cvar_95_1d_amount: number;
    }
  >;
  summary?: {
    symbols_count: number;
    effective_bets: number;
    top3_concentration_pct: number;
    portfolio_beta_spy: number;
    beta_source: string;
    annualized_vol_pct: number;
    diversification_benefit_pct: number;
    cvar_95_1d_pct: number;
    avg_pairwise_corr: number;
    ledoit_wolf_shrinkage: number;
    verdict: "CROWDED_CLUSTER" | "CONCENTRATED" | "BALANCED" | string;
    verdict_label_zh: string;
  };
  symbols?: string[];
  correlation_grid?: number[][];
  correlation_matrix?: Record<string, Record<string, number>>;
  crowding_pairs?: PortfolioCrowdingPair[];
  positions?: PortfolioDiagnosticPosition[];
  stress_scenarios?: PortfolioStressScenario[];
  hedge_candidates?: PortfolioHedgeCandidate[];
};

export function fetchPortfolioDiagnostics(
  baseCurrency = "CNY",
): Promise<PortfolioDiagnosticsResponse> {
  return request<PortfolioDiagnosticsResponse>(
    `/api/trading/portfolio/diagnostics?base_currency=${encodeURIComponent(baseCurrency)}`,
    { timeoutMs: 45_000 },
  );
}

export function runCustomPortfolioDiagnostics(payload: {
  base_currency?: string;
  items: Array<{ symbol: string; weight_pct: number }>;
}): Promise<PortfolioDiagnosticsResponse> {
  return request<PortfolioDiagnosticsResponse>("/api/trading/portfolio/diagnostics", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 45_000,
  });
}

export type MastraPortfolioAdvisorResponse = {
  generated_at: string;
  model_name: string;
  source_mode: string;
  symbols: string[];
  verdict: {
    risk_posture: "BALANCED" | "ELEVATED_CROWDING" | "DEFENSIVE_TRIM_NEEDED" | string;
    executive_summary: string;
    crowding_diagnosis: string[];
    rebalance_priorities: string[];
    hedge_tradeoffs: string[];
    invalidation_conditions: string[];
  };
  token_usage: {
    input_tokens: number;
    output_tokens: number;
    estimated_usd: number | null;
    pricing_known: boolean;
  };
  disclaimer: string;
};

export async function runMastraPortfolioAdvisor(payload: {
  base_currency?: string;
  items?: Array<{ symbol: string; weight_pct: number }>;
}): Promise<MastraPortfolioAdvisorResponse> {
  const res = await fetch("/api/mastra/portfolio", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    throw new ApiError(
      data?.message || data?.detail?.message || "调用跨标的 AI 顾问失败",
      {
        status: res.status,
        code: data?.code || data?.detail?.code,
      },
    );
  }
  return data as MastraPortfolioAdvisorResponse;
}

// ---------------------------------------------------------------------------
// TradingView Pine v6 Two-Way Webhook Bridge (`v3.8` PR-B)
// ---------------------------------------------------------------------------

export type WebhookBridgeStatus = {
  configured: boolean;
  secret_source: "saved" | "env" | "none" | string;
  secret_masked: string;
  endpoint_path: string;
  direct_backend_path: string;
  human_confirm_enforced: boolean;
  updated_at?: string | null;
  generated_secret_once?: string;
};

export type TradingViewWebhookEventItem = {
  id: number;
  dedupe_key: string;
  raw_symbol: string;
  symbol: string;
  market: string;
  interval: string;
  signal_type: string;
  direction: "LONG" | "SHORT" | "BEAR_DEFENSE" | string;
  trigger_price: number;
  stop_loss_price: number | null;
  target_1_price: number | null;
  target_2_price: number | null;
  verdict: "GO" | "GO_SMALLER" | "NO_GO" | string;
  status: "PENDING_CONFIRM" | "BLOCKED_BY_GATE" | string;
  execution_policy: string;
  auto_executed: boolean;
  source_mode: "EXTERNAL_WEBHOOK" | "LOCAL_SIMULATION" | string;
  execution_order_id: number | null;
  ledger_entry_id: number | null;
  blocking_reasons: string[];
  risk_guard?: {
    allowed: boolean;
    verdict: string;
    size_multiplier: number;
    summary: string;
  } | null;
  veto?: {
    decision: string;
    verdict: string;
    risk_score?: number;
    reason?: string;
  } | null;
  laws?: {
    verdict: string;
    size_factor?: number;
    ev_r?: number | null;
    calibrated_p_win?: number | null;
    summary?: string;
    blocking_reasons?: string[];
    warnings?: string[];
  } | null;
  trade_plan?: TradePlan | null;
  note?: string | null;
  received_at?: string | null;
};

export type WebhookEventsListResponse = {
  bridge: WebhookBridgeStatus;
  summary: {
    total: number;
    go_count: number;
    go_smaller_count: number;
    no_go_count: number;
  };
  items: TradingViewWebhookEventItem[];
};

export function fetchWebhookEvents(limit = 25): Promise<WebhookEventsListResponse> {
  return request<WebhookEventsListResponse>(`/api/signals/webhook/events?limit=${limit}`, {
    timeoutMs: 20_000,
  });
}

export function saveWebhookSecret(payload: {
  webhook_secret?: string;
  auto_generate?: boolean;
  clear?: boolean;
}): Promise<WebhookBridgeStatus> {
  return request<WebhookBridgeStatus>("/api/signals/webhook/secret", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 15_000,
  });
}

export function simulateTradingViewWebhook(payload: {
  symbol: string;
  interval?: string;
  signal_type?: string;
  direction?: string;
  price?: number;
  stop_loss?: number;
  target_1?: number;
  p_win?: number;
  note?: string;
}): Promise<{
  duplicate: boolean;
  human_confirm_required: boolean;
  auto_executed: boolean;
  event: TradingViewWebhookEventItem;
}> {
  return request("/api/signals/webhook/test", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 30_000,
  });
}

// ---------------------------------------------------------------------------
// Automated Weekly Executive Attribution Digest (`v3.8` PR-C)
// ---------------------------------------------------------------------------

export type WeeklyDigestPortfolioView = {
  currency: "CNY" | "USD" | "HKD" | string;
  total_nav: number | null;
  cash: number | null;
  holdings_value: number | null;
  starting_cash: number | null;
  return_pct: number;
  unrealized_total_pnl: number;
  asset_alpha_pnl: number;
  fx_translation_pnl: number;
  holdings_count: number;
  top_positions: Array<{
    symbol: string;
    native_currency: string;
    market_value: number;
    total_pnl: number;
    asset_alpha_pnl: number;
    fx_translation_pnl: number;
  }>;
};

export type WeeklyDigestResponse = {
  status: "CACHED" | "GENERATED" | string;
  period_key: string;
  week_start: string;
  week_end: string;
  display_currency: "CNY" | "USD" | "HKD" | string;
  fx_quality: string;
  active_portfolio: WeeklyDigestPortfolioView;
  active_realized: {
    realized_7d_pnl?: number;
    cumulative_realized_pnl?: number;
    cumulative_alpha_pnl?: number;
    cumulative_fx_pnl?: number;
  };
  multi_fx_views: Record<string, WeeklyDigestPortfolioView>;
  journal_fx_views: Record<
    string,
    {
      realized_7d_pnl: number;
      cumulative_realized_pnl: number;
      cumulative_alpha_pnl: number;
      cumulative_fx_pnl: number;
    }
  >;
  journal: {
    closed_roundtrips_total: number;
    closed_roundtrips_7d: number;
    win_rate_pct: number | null;
    profit_factor: number | null;
    avg_slippage_bps: number | null;
    veto_blocked_count: number;
    risk_rejected_count: number;
  };
  signals: {
    total_signals_7d: number;
    long_total_7d: number;
    long_settled_7d: number;
    long_win_rate_pct: number | null;
    defense_total_7d: number;
    defense_settled_7d: number;
    defense_effectiveness_pct: number | null;
    brier_score: number | null;
    calibration_active: boolean;
    resolved_count: number;
    downward_scale_factor: number | null;
    t1_wins: number;
    t1_losses: number;
  };
  shadow: {
    total_sessions: number;
    running_count: number;
    killed_count: number;
    graduation_ready_count: number;
  };
  forward_risk: {
    imminent_macro_blackout: boolean;
    earnings_7d: Array<{
      symbol: string;
      days: number;
      earnings_date?: string | null;
      action: string;
    }>;
    vix?: {
      vix_spot?: number | null;
      vix_term_ratio?: number | null;
      state?: string;
      hard_brake?: boolean;
    };
    temperature?: {
      score?: number | null;
      zone_label?: string;
    };
  };
  markdown: string;
  channels_configured: Record<string, boolean>;
  generated_at?: string | null;
};

export type WeeklyDigestPushResponse = {
  period_key: string;
  week_start: string;
  week_end: string;
  digest_status: string;
  dispatch: {
    market_date: string;
    symbol: string;
    alert_type: string;
    sent_count: number;
    deduped_count: number;
    skipped_count: number;
    failed_count: number;
    results: Array<{
      channel: string;
      status: string;
      deduped: boolean;
      error?: string;
    }>;
  };
};

export function fetchWeeklyDigest(
  baseCurrency = "CNY",
  forceRegenerate = false,
): Promise<WeeklyDigestResponse> {
  const qs = new URLSearchParams({
    base_currency: baseCurrency,
    force_regenerate: forceRegenerate ? "true" : "false",
  });
  return request<WeeklyDigestResponse>(`/api/signals/weekly-digest?${qs.toString()}`, {
    timeoutMs: 35_000,
  });
}

export function pushWeeklyDigest(payload?: {
  base_currency?: string;
  channels?: string[];
  dedupe?: boolean;
  force_regenerate?: boolean;
}): Promise<WeeklyDigestPushResponse> {
  return request<WeeklyDigestPushResponse>("/api/signals/weekly-digest/push", {
    method: "POST",
    body: JSON.stringify(payload || { base_currency: "CNY", dedupe: true }),
    timeoutMs: 30_000,
  });
}

// ---------------------------------------------------------------------------
// Automated Daily Research Report & Real Email Delivery (v3.9)
// ---------------------------------------------------------------------------

export type DailyReportDeliveryItem = {
  id: number;
  report_date: string;
  brief_id: number | null;
  kind: "SCHEDULED" | "MANUAL" | "TEST" | string;
  channel: string;
  provider: string | null;
  dedupe_key: string | null;
  recipients_masked: string | null;
  subject: string | null;
  status: "PENDING" | "SENT" | "FAILED" | "NOT_CONFIGURED" | string;
  delivery_stage?:
    | "GENERATED_ONLY"
    | "PENDING"
    | "PROVIDER_ACCEPTED"
    | "DELIVERED"
    | "BOUNCED"
    | "TIMEOUT"
    | "FAILED"
    | "NOT_CONFIGURED"
    | string;
  delivery_stage_label_zh?: string;
  attempts: number;
  provider_message_id: string | null;
  error_detail: string | null;
  latency_ms: number | null;
  trigger: string | null;
  claimed_at: string | null;
  sent_at: string | null;
  created_at: string | null;
  updated_at: string | null;
};

export type DailyReportHistoryItem = {
  id: number;
  date: string;
  headline: string | null;
  l1_count: number;
  l2_count: number;
  l3_count: number;
  focus_picks_count: number;
  calendar_mode: string | null;
  generated_at: string | null;
  delivery_status: "SENT" | "FAILED" | "PENDING" | "NOT_CONFIGURED" | "NOT_SENT" | string;
  delivery_stage?: string;
  delivery_stage_label_zh?: string;
  delivery_provider: string | null;
  provider_message_id: string | null;
  last_error: string | null;
  sent_at: string | null;
  delivery_count: number;
};

export type DailyReportHistoryResponse = {
  total: number;
  limit: number;
  offset: number;
  items: DailyReportHistoryItem[];
};

export type DailyReportDetailResponse = {
  id: number;
  date: string;
  l1_count: number;
  l2_count: number;
  l3_count: number;
  calendar_mode: string | null;
  generated_at: string | null;
  markdown: string;
  html: string | null;
  text: string | null;
  report: Record<string, unknown> | null;
  deliveries: DailyReportDeliveryItem[];
};

export type DailyReportSendResponse = {
  report_date: string;
  brief_id: number | null;
  kind: string;
  subject: string;
  ok: boolean;
  sent_count: number;
  deduped_count: number;
  failed_count: number;
  unconfigured_count: number;
  results: Array<{
    channel: string;
    status: string;
    deduped: boolean;
    delivery: DailyReportDeliveryItem | null;
  }>;
};

export type ReportSettingsPublic = {
  enabled: boolean;
  send_time: string;
  timezone: string;
  markets: string[];
  supported_markets: string[];
  recipients: string[];
  recipients_masked: string[];
  channels: string[];
  supported_channels: string[];
  updated_at: string | null;
  max_attempts: number;
  email_provider: {
    provider: string | null;
    configured: boolean;
    requested_provider: string;
    resend_configured: boolean;
    smtp_configured: boolean;
    sender_masked: string | null;
    sandbox_sender: boolean;
    sandbox_note_zh: string | null;
    default_recipients_masked: string[];
  };
  other_channels: {
    pushplus_configured: boolean;
    discord_configured: boolean;
  };
};

export function fetchDailyReportHistory(limit = 20, offset = 0): Promise<DailyReportHistoryResponse> {
  return request<DailyReportHistoryResponse>(`/api/reports/daily?limit=${limit}&offset=${offset}`, {
    timeoutMs: 15_000,
  });
}

export function fetchDailyReportDetail(dateStr: string): Promise<DailyReportDetailResponse> {
  return request<DailyReportDetailResponse>(`/api/reports/daily/${encodeURIComponent(dateStr)}`, {
    timeoutMs: 15_000,
  });
}

export function generateDailyReportNow(payload?: {
  markets?: string[];
  universe?: string[];
}): Promise<{ status: string; date: string; markdown: string; html?: string | null }> {
  return request(`/api/reports/daily/generate`, {
    method: "POST",
    body: JSON.stringify(payload || {}),
    timeoutMs: 85_000,
  });
}

export function sendDailyReportEmail(
  dateStr: string,
  payload?: {
    channels?: string[];
    to?: string[];
    force_resend?: boolean;
    force_regenerate?: boolean;
  },
): Promise<DailyReportSendResponse> {
  return request<DailyReportSendResponse>(`/api/reports/daily/${encodeURIComponent(dateStr)}/send`, {
    method: "POST",
    body: JSON.stringify(payload || {}),
    timeoutMs: 40_000,
  });
}

export function testSendDailyReportEmail(payload?: {
  to?: string[];
  date?: string;
  force_regenerate?: boolean;
  channels?: string[];
}): Promise<DailyReportSendResponse> {
  return request<DailyReportSendResponse>(`/api/reports/daily/test-send`, {
    method: "POST",
    body: JSON.stringify(payload || {}),
    timeoutMs: 40_000,
  });
}

export function fetchReportSettings(): Promise<ReportSettingsPublic> {
  return request<ReportSettingsPublic>("/api/settings/report", { timeoutMs: 12_000 });
}

export function updateReportSettings(payload: {
  enabled?: boolean;
  send_time?: string;
  timezone?: string;
  markets?: string[];
  recipients?: string[];
  channels?: string[];
}): Promise<{ status: string; report: ReportSettingsPublic; message: string }> {
  return request("/api/settings/report", {
    method: "PUT",
    body: JSON.stringify(payload),
    timeoutMs: 15_000,
  });
}

// ---------------------------------------------------------------------------
// Independent Real-Time Monitor, Unified Notification Ledger & System Status (v4.0)
// ---------------------------------------------------------------------------

export type MonitorSignalEvent = {
  id: number;
  event_key: string;
  series_key: string;
  episode_id: number;
  symbol: string;
  market: string;
  category: string;
  signal_tier?: "FORMAL" | "RESEARCH_CANDIDATE" | "PROTECTIVE_RISK" | string;
  executable_formal_signal?: boolean;
  strategy_id?: string | null;
  strategy_version_tag?: string | null;
  strategy_name: string;
  direction: string;
  level: "L1" | "L2" | "L3" | string;
  state: "DETECTED" | "CONFIRMED" | "NOTIFIED" | "ESCALATED" | "INVALIDATED" | "EXPIRED" | "RESOLVED" | string;
  title: string;
  trigger_price: number | null;
  currency: string;
  trigger_basis: string;
  entry_low: number | null;
  entry_high: number | null;
  stop_loss: number | null;
  target_1: number | null;
  target_2: number | null;
  risk_reward_ratio: number | null;
  risk_budget_pct: number | null;
  invalidation_condition: string | null;
  valid_until: string | null;
  data_source: string | null;
  data_quality: string | null;
  data_delay_seconds: number | null;
  historical_stats: {
    win_rate_pct?: number | null;
    settled?: number;
    brier_score?: number | null;
    oos_sharpe?: number | null;
    oos_return_pct?: number | null;
    dsr_pct?: number | null;
    pbo?: number | null;
    tier?: string;
    note?: string;
  } | null;
  risk_note: string | null;
  detail_url: string | null;
  confirmed_ts: string | null;
  handed_to_notifier_ts: string | null;
  notified_ts: string | null;
  confirm_to_handoff_ms: number | null;
  confirm_to_sent_ms: number | null;
  event_to_sent_ms: number | null;
  invalidated_at: string | null;
  invalidation_reason: string | null;
};

export type MonitorEventsResponse = {
  total: number;
  active_counts: {
    L1: number;
    L2: number;
    L3: number;
    FORMAL?: number;
    RESEARCH_CANDIDATE?: number;
  };
  items: MonitorSignalEvent[];
};

export type UnifiedNotificationDelivery = {
  id: number;
  event_id: number | null;
  event_category: string;
  level: string;
  symbol: string;
  title: string;
  channel: string;
  provider: string | null;
  target_masked: string | null;
  status: "PENDING" | "SENT" | "FAILED" | "NOT_CONFIGURED" | string;
  delivery_stage?: string;
  delivery_stage_label_zh?: string;
  attempts: number;
  provider_message_id: string | null;
  error_detail: string | null;
  confirmed_ts: string | null;
  handed_ts: string | null;
  sent_at: string | null;
  latency_ms: number | null;
  confirm_to_handoff_ms: number | null;
  confirm_to_sent_ms: number | null;
};

export type SystemReliabilityStatus = {
  monitor_enabled: boolean;
  monitor_interval_seconds: number;
  data_cache_ttl_minutes: number;
  interval_decoupled_from_cache: boolean;
  scheduler_running?: boolean;
  active_leases?: Array<{
    lease_name: string;
    owner_id: string;
    heartbeat_at: string | null;
    expires_at: string | null;
  }>;
  active_signal_counts: { L1: number; L2: number; L3: number };
  latency_sla: {
    target_handoff_ms: number;
    sample_count: number;
    handoff_p50_ms: number | null;
    handoff_p95_ms: number | null;
    sent_p50_ms: number | null;
    sent_p95_ms: number | null;
    within_60s_pct: number | null;
  };
  jobs: Array<{
    job_name: string;
    latest_status: string;
    latest_run_at: string | null;
    last_success_at: string | null;
    expected_interval_seconds?: number;
    age_seconds?: number | null;
    next_planned_run_at?: string | null;
    is_stale?: boolean;
    stale_reason_zh?: string | null;
    duration_ms: number | null;
    scanned_count: number;
    errors_count: number;
    error_detail: string | null;
    summary?: {
      coverage_status?: "COMPLETE" | "PARTIAL_STALE" | "DATA_OUTAGE" | string;
      coverage_summary_zh?: string;
      usable_count?: number;
      unavailable_count?: number;
      stale_count?: number;
      [key: string]: unknown;
    } | null;
  }>;
  channels: Record<
    string,
    {
      configured: boolean;
      provider: string | null;
      target_masked: string | null;
    }
  >;
  recent_deliveries: UnifiedNotificationDelivery[];
  as_of: string;
};

export function fetchMonitorEvents(params?: {
  level?: string;
  state?: string;
  limit?: number;
}): Promise<MonitorEventsResponse> {
  const qs = new URLSearchParams();
  if (params?.level) qs.set("level", params.level);
  if (params?.state) qs.set("state", params.state);
  if (params?.limit) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<MonitorEventsResponse>(`/api/monitor/events${suffix}`, { timeoutMs: 15_000 });
}

export function triggerMonitorScan(payload?: {
  force_all_markets?: boolean;
  dispatch_notifications?: boolean;
}): Promise<{
  status: string;
  coverage_status?: string;
  coverage_summary_zh?: string;
  scanned_count: number;
  usable_count?: number;
  unavailable_count?: number;
  events_count: number;
  invalidated_count: number;
  notifications_sent: number;
  stale_symbols: string[];
}> {
  return request("/api/monitor/scan", {
    method: "POST",
    body: JSON.stringify(payload || { force_all_markets: true, dispatch_notifications: true }),
    timeoutMs: 85_000,
  });
}

export function fetchUnifiedDeliveries(limit = 30): Promise<{
  total: number;
  items: UnifiedNotificationDelivery[];
}> {
  return request(`/api/monitor/deliveries?limit=${limit}`, { timeoutMs: 15_000 });
}

export function testUnifiedNotification(channels?: string[]): Promise<{
  sent_count: number;
  failed_count: number;
  unconfigured_count: number;
  results: Array<{ channel: string; status: string; delivery: UnifiedNotificationDelivery | null }>;
}> {
  return request("/api/monitor/notify/test", {
    method: "POST",
    body: JSON.stringify(channels ? { channels } : {}),
    timeoutMs: 30_000,
  });
}

export function fetchSystemReliabilityStatus(): Promise<SystemReliabilityStatus> {
  return request<SystemReliabilityStatus>("/api/monitor/status", { timeoutMs: 15_000 });
}



// ---------------------------------------------------------------------------
// Credible Strategy Validation, Leaderboard & Append-Only Trial Ledger (v4.1)
// ---------------------------------------------------------------------------

export type ValidationStageItem = {
  stage_num: number;
  key: string;
  name_zh: string;
  status: "PASS" | "FAIL" | "WARN" | "PENDING" | string;
  summary_zh: string;
  metrics: Record<string, unknown>;
};

export type SixStageSummaryGroup = {
  group_num: number;
  key: string;
  name_zh: string;
  stage_nums: number[];
  status: "PASS" | "FAIL" | "WARN" | "PENDING" | string;
  summary_zh: string;
};

export type StrategyValidationReport = {
  id: number;
  strategy_version_id: number;
  strategy_id: string;
  symbol: string;
  market: string;
  timeframe: string;
  frozen_thresholds: Record<string, number>;
  stages: ValidationStageItem[];
  six_stage_summary?: SixStageSummaryGroup[];
  overall_status: "VALIDATED" | "SHADOW_PASSED" | "APPROVED_LIVE" | "REJECTED" | "HOLDOUT_CONTAMINATED" | string;
  passed_stages_count: number;
  core_10_passed: boolean;
  cumulative_trials_used: number;
  net_return_pct: number | null;
  oos_return_pct: number | null;
  oos_sharpe: number | null;
  dsr_pct: number | null;
  pbo: number | null;
  stress_2x_return_pct: number | null;
  regime_summary: Record<
    string,
    {
      bars?: number;
      return_pct?: number;
      total_return_pct?: number;
      sharpe?: number | null;
      sharpe_ratio?: number | null;
      max_drawdown_pct?: number;
    }
  > | null;
  bootstrap_summary: {
    success?: boolean;
    prob_positive_sharpe_pct?: number;
    sharpe_ci_95?: { p2_5: number; p50: number; p97_5: number };
    cagr_pct_ci_95?: { p2_5: number; p50: number; p97_5: number };
    max_dd_pct_ci_95?: { p2_5: number; p50: number; p97_5: number };
  } | null;
  recommendation: string;
  recommendation_zh: string | null;
  created_at: string;
  version?: StrategyLeaderboardRow;
};

export type StrategyDriftEventItem = {
  id: number;
  strategy_id: string;
  strategy_version_id: number | null;
  source_type: string;
  symbol: string;
  expected_return_pct: number | null;
  actual_return_pct: number | null;
  return_drift_pct: number | null;
  expected_max_dd_pct: number | null;
  actual_max_dd_pct: number | null;
  severity: "OK" | "WARN" | "CRITICAL_AUTO_PAUSED" | string;
  action_taken: string;
  detail_zh: string;
  created_at: string;
};

export type StrategyLeaderboardRow = {
  id: number;
  strategy_id: string;
  strategy_name: string;
  version: number;
  version_tag: string;
  code_hash: string;
  params_hash: string;
  params: Record<string, unknown>;
  family: string;
  economic_rationale: string;
  applicable_markets: string[];
  timeframe: string;
  risk_budget_pct: number;
  execution_conditions: string;
  invalidation_conditions: string;
  lifecycle_state:
    | "RESEARCH"
    | "VALIDATED"
    | "SHADOW_RUNNING"
    | "SHADOW_PASSED"
    | "APPROVED_LIVE"
    | "PAUSED_DRIFT"
    | "RETIRED"
    | string;
  can_emit_formal_signal: boolean;
  can_trade_live: boolean;
  target_symbol: string | null;
  target_market: string | null;
  holdout_eval_count: number;
  approved_by: string | null;
  approved_at: string | null;
  retired_reason: string | null;
  cumulative_trials: number;
  failed_experiments: number;
  credibility_score: number;
  validation_summary: {
    validation_id: number;
    symbol: string;
    overall_status: string;
    passed_stages_count: number;
    core_10_passed: boolean;
    oos_return_pct: number | null;
    oos_sharpe: number | null;
    dsr_pct: number | null;
    pbo: number | null;
    stress_2x_return_pct: number | null;
    recommendation: string;
    recommendation_zh: string | null;
    validated_at: string | null;
  } | null;
  shadow_gate: {
    passed: boolean;
    status: string;
    reason_zh: string;
    elapsed_days: number;
    closed_trades: number;
    min_days: number;
    min_trades: number;
  };
  latest_drift: StrategyDriftEventItem | null;
  triage_bucket?: string;
  triage_reason_zh?: string;
};

export type StrategyLabOverviewResponse = {
  generated_at: string;
  counts: {
    total_versions: number;
    verified_active: number;
    approved_live: number;
    continue_research: number;
    retire_recommended: number;
    total_experiments_logged: number;
    total_trials_searched: number;
    active_drift_alerts: number;
  };
  frozen_default_thresholds: Record<string, number>;
  leaderboard: StrategyLeaderboardRow[];
  triage: {
    verified_active: StrategyLeaderboardRow[];
    continue_research: StrategyLeaderboardRow[];
    retire_recommended: StrategyLeaderboardRow[];
  };
  recent_drift_events: StrategyDriftEventItem[];
};

export type StrategyExperimentItem = {
  id: number;
  experiment_uid: string;
  strategy_id: string;
  strategy_version_id: number | null;
  experiment_type: string;
  symbol: string;
  market: string;
  timeframe: string;
  trial_count_added: number;
  cumulative_trials: number;
  net_return_pct: number | null;
  oos_return_pct: number | null;
  sharpe_ratio: number | null;
  oos_sharpe_ratio: number | null;
  dsr_pct: number | null;
  pbo: number | null;
  max_drawdown_pct: number | null;
  trade_count: number;
  status: "PASS" | "FAIL" | "ELIMINATED" | "EXPLORATORY" | string;
  failure_reasons: string[];
  created_at: string;
};

export function fetchStrategyLabOverview(): Promise<StrategyLabOverviewResponse> {
  return request<StrategyLabOverviewResponse>("/api/strategy-lab/overview", { timeoutMs: 20_000 });
}

export function run12StageVerification(payload: {
  symbol: string;
  strategy_id: string;
  period?: string;
  interval?: string;
  params?: Record<string, unknown>;
  initial_capital?: number;
  commission?: number;
  slippage_pct?: number;
  stop_loss_pct?: number | null;
  take_profit_pct?: number | null;
  cooldown_bars?: number;
}): Promise<StrategyValidationReport> {
  return request<StrategyValidationReport>("/api/strategy-lab/verify", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 85_000,
  });
}

export function fetchValidationReport(reportId: number): Promise<StrategyValidationReport> {
  return request<StrategyValidationReport>(`/api/strategy-lab/validations/${reportId}`, {
    timeoutMs: 15_000,
  });
}

export function fetchExperimentTrials(limit = 40): Promise<{
  total_records: number;
  total_trials_searched: number;
  failed_or_eliminated_count: number;
  append_only: boolean;
  items: StrategyExperimentItem[];
}> {
  return request(`/api/strategy-lab/experiments?limit=${limit}`, { timeoutMs: 15_000 });
}

export function promoteVersionToShadow(
  versionId: number,
  payload?: { symbol?: string; initial_capital?: number; max_allowed_dd_pct?: number },
): Promise<{ version: StrategyLeaderboardRow; shadow_session: { id: number; name: string } }> {
  return request(`/api/strategy-lab/versions/${versionId}/promote-shadow`, {
    method: "POST",
    body: JSON.stringify(payload || {}),
    timeoutMs: 20_000,
  });
}

export function approveVersionForLive(
  versionId: number,
  payload: { approved_by: string; approval_note?: string },
): Promise<{ version: StrategyLeaderboardRow }> {
  return request(`/api/strategy-lab/versions/${versionId}/approve-live`, {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 15_000,
  });
}

export function retireStrategyVersionApi(
  versionId: number,
  reason: string,
): Promise<{ version: StrategyLeaderboardRow }> {
  return request(`/api/strategy-lab/versions/${versionId}/retire`, {
    method: "POST",
    body: JSON.stringify({ reason }),
    timeoutMs: 15_000,
  });
}

export function triggerStrategyDriftCheck(): Promise<{
  checked_at: string;
  events_count: number;
  auto_paused_versions: string[];
  events: StrategyDriftEventItem[];
}> {
  return request("/api/strategy-lab/drift/check", {
    method: "POST",
    body: JSON.stringify({ dispatch_notifications: true }),
    timeoutMs: 20_000,
  });
}

// ---------------------------------------------------------------------------
// Unified Causal Factor Engine & 8-Strategy-Family Arena (v4.2 · Milestone M2)
// ---------------------------------------------------------------------------

export interface CausalFactorEvalItem {
  factor_id: string;
  name_zh: string;
  category: string;
  formula: string;
  economic_rationale?: string;
  applicable_to_market: boolean;
  observations: number;
  ic: number | null;
  rank_ic: number | null;
  icir: number | null;
  hac_t_stat: number | null;
  p_value: number | null;
  top_bottom_net_ann_pct: number | null;
  turnover_autocorr: number | null;
  verdict: "EFFECTIVE" | "WEAK" | "INVERTED" | "NOISE" | "NOT_APPLICABLE" | "INSUFFICIENT_SAMPLE";
}

export interface CausalFactorEvalResponse {
  success: boolean;
  symbol: string;
  market: string;
  bars_evaluated?: number;
  horizon_bars?: number;
  cost_bps?: number;
  effective_count?: number;
  reason?: string;
  causality_audit?: {
    passed: boolean;
    checked_factors_count: number;
    leaks_count: number;
    reason_zh: string;
  };
  factors: CausalFactorEvalItem[];
}

export interface StrategyFamilySpec {
  family_id: string;
  name_zh: string;
  primary_strategy_id: string;
  strategy_ids: string[];
  applicable_markets: string[];
  economic_thesis: string;
  strategies: Array<{
    strategy_id: string;
    name: string;
    description: string;
    applicable_markets: string[];
    supported_intervals: string[];
    risk_budget_pct: number;
    execution_conditions: string;
    invalidation_conditions: string;
  }>;
}

export interface ArenaFamilyEntry {
  family_id: string;
  family_name_zh: string;
  strategy_id: string;
  strategy_name: string;
  economic_thesis: string;
  symbol_tested: string;
  market_tested: string;
  allowed_markets: string[];
  overall_status: string;
  core_10_passed: boolean;
  passed_stages_count: number;
  oos_return_pct: number | null;
  oos_sharpe: number | null;
  dsr_pct: number | null;
  pbo: number | null;
  stress_2x_return_pct: number | null;
  validation_id: number | null;
  failed_stages: Array<{ stage_num: number; key: string; name_zh: string; summary_zh: string }>;
  failure_reasons: string[];
  recommendation_zh: string;
}

export interface ArenaBenchmarkResponse {
  primary_symbol: string;
  primary_market: string;
  interval: string;
  families_total: number;
  validated_count: number;
  eliminated_count: number;
  not_applicable_count: number;
  honesty_statement_zh: string;
  leaderboard: ArenaFamilyEntry[];
}

export function fetchStrategyFamilies(): Promise<{ count: number; items: StrategyFamilySpec[] }> {
  return request("/api/strategy-lab/families", { timeoutMs: 12_000 });
}

export function evaluateCausalFactors(payload: {
  symbol: string;
  period?: string;
  horizon?: number;
  cost_bps?: number;
}): Promise<CausalFactorEvalResponse> {
  return request("/api/strategy-lab/factors/evaluate", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 30_000,
  });
}

export function run8FamilyArena(payload: {
  symbol: string;
  period?: string;
  include_cross_market?: boolean;
}): Promise<ArenaBenchmarkResponse> {
  return request("/api/strategy-lab/arena/run", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 90_000,
  });
}

// ---------------------------------------------------------------------------
// Controlled RD-Agent Automated Strategy Discovery (v4.3 · Milestone M3)
// ---------------------------------------------------------------------------

export interface RDResearchSessionItem {
  id: number;
  session_uid: string;
  symbol: string;
  market: string;
  timeframe: string;
  mode: "DETERMINISTIC_RULES" | "LLM_HYBRID" | string;
  market_regime_snapshot: string;
  max_iterations: number;
  holdout_budget: number;
  holdout_unlocks_used: number;
  holdout_vault_exhausted: boolean;
  candidates_generated: number;
  candidates_sandbox_rejected: number;
  candidates_passed_dev: number;
  candidates_passed_holdout: number;
  candidates_eliminated: number;
  status: string;
  summary_zh: string;
  created_at: string | null;
}

export interface RDHypothesisItem {
  id: number;
  session_id: number;
  iteration: number;
  hypothesis_uid: string;
  proposer_source: "RULE_ENGINE" | "LLM_PROPOSER" | "USER_CUSTOM" | string;
  family: string;
  title_zh: string;
  economic_rationale: string;
  invalidation_conditions: string;
  expression: string;
  entry_z: number;
  exit_z: number;
  norm_window: number;
  applicable_markets: string[];
  sandbox_passed: boolean;
  sandbox_error: string | null;
  lookahead_flips: number;
  dev_rank_ic: number | null;
  dev_wfo_sharpe: number | null;
  dev_pbo: number | null;
  dev_stress_2x_return_pct: number | null;
  dev_trade_count: number;
  dev_passed: boolean;
  holdout_unlocked: boolean;
  holdout_oos_return_pct: number | null;
  holdout_oos_sharpe: number | null;
  holdout_dsr_pct: number | null;
  holdout_pbo: number | null;
  holdout_stress_2x_return_pct: number | null;
  holdout_trade_count: number;
  holdout_passed: boolean;
  verdict:
    | "PROMOTED_TO_SHADOW_CANDIDATE"
    | "ELIMINATED_DEV"
    | "ELIMINATED_HOLDOUT"
    | "SANDBOX_REJECTED"
    | "HOLDOUT_BUDGET_BLOCKED"
    | string;
  lifecycle_cap: string;
  can_trade_live: boolean;
  feedback_zh: string;
  failure_reasons: string[];
  experiment_uid: string | null;
  created_at: string | null;
}

export interface RDAgentOverviewResponse {
  append_only: boolean;
  frozen_thresholds: Record<string, number>;
  sandbox_spec: {
    sandbox_engine: string;
    max_expression_length: number;
    window_bounds: [number, number];
    allowed_variables: string[];
    allowed_functions: Array<{ name: string; arity: number; description_zh: string }>;
    forbidden_constructs: string[];
  };
  counts: {
    total_sessions: number;
    total_hypotheses: number;
    promoted_shadow_candidates: number;
    eliminated_or_rejected: number;
    sandbox_rejected: number;
    holdout_budget_blocked: number;
    cumulative_rd_trials: number;
  };
  sessions: RDResearchSessionItem[];
  hypotheses: RDHypothesisItem[];
}

export interface RDRunResponse {
  session: RDResearchSessionItem;
  hypotheses: RDHypothesisItem[];
  cumulative_rd_trials: number;
  governance_guarantees: {
    thresholds_immutable: boolean;
    holdout_budget_enforced: boolean;
    failed_trials_archived: boolean;
    live_trading_blocked_for_ai: boolean;
  };
}

export function fetchRDAgentOverview(limitSessions = 12, limitHypotheses = 30): Promise<RDAgentOverviewResponse> {
  return request(`/api/strategy-lab/rd/overview?limit_sessions=${limitSessions}&limit_hypotheses=${limitHypotheses}`, {
    timeoutMs: 15_000,
  });
}

export function runControlledRDDiscovery(payload: {
  symbol: string;
  period?: string;
  max_iterations?: number;
  holdout_budget?: number;
  use_llm?: boolean;
}): Promise<RDRunResponse> {
  return request("/api/strategy-lab/rd/run", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 90_000,
  });
}

export function evaluateRDCustomExpression(payload: {
  symbol: string;
  period?: string;
  expression: string;
  title_zh?: string;
  economic_rationale?: string;
  entry_z?: number;
  exit_z?: number;
  unlock_holdout?: boolean;
}): Promise<RDRunResponse> {
  return request("/api/strategy-lab/rd/evaluate-expression", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 60_000,
  });
}

// ---------------------------------------------------------------------------
// Milestone M4 (v4.4.0): Per-Strategy Live Approvals, Strategy Attribution & On-Chain DEX Risk
// ---------------------------------------------------------------------------

export interface StrategyApprovalItem {
  id: number;
  approval_uid: string;
  strategy_version_id: number;
  version_tag: string | null;
  strategy_id: string;
  account_id: number;
  account_name: string | null;
  allowed_symbols: string[];
  max_capital: number;
  max_risk_per_trade_pct: number;
  status: "ACTIVE" | "REVOKED" | "EXPIRED" | string;
  is_active: boolean;
  approved_by: string;
  approval_note: string | null;
  issued_at: string | null;
  expires_at: string | null;
  revoked_at: string | null;
  revoked_by: string | null;
  revoke_reason: string | null;
  halted_bots?: number;
}

export interface StrategyPositionRow {
  id: number;
  account_id: number;
  account_name?: string | null;
  strategy_id: string;
  strategy_version_id: number | null;
  symbol: string;
  market: string;
  currency: string;
  quantity: number;
  avg_entry_price: number;
  realized_pnl: number;
  updated_at: string | null;
}

export interface OnchainAssetItem {
  id: number;
  chain: string;
  chain_id: number | null;
  contract_address: string;
  symbol: string;
  name: string;
  decimals: number;
  contract_verified: boolean;
  audit_status: "AUDITED" | "COMMUNITY_REVIEWED" | "UNVERIFIED" | "FLAGGED" | string;
  is_honeypot: boolean;
  buy_tax_bps: number;
  sell_tax_bps: number;
  has_blacklist_or_freeze: boolean;
  is_upgradeable_proxy: boolean;
  is_whitelisted: boolean;
  primary_dex: string | null;
  primary_pool_address: string | null;
  pool_fee_bps: number;
  pool_tvl_usd: number;
  depth_2pct_usd: number;
  volume_24h_usd: number;
  price_usd: number | null;
  allowed_routers: string[];
  risk_notes_zh: string | null;
  updated_at: string | null;
}

export interface DexPretradeCheckPillar {
  pillar: number;
  code: string;
  name_zh: string;
  passed: boolean;
  detail_zh: string;
}

export interface DexPretradeCheckResult {
  allowed: boolean;
  verdict: "ALLOW_UNSIGNED_INTENT" | "BLOCKED_BY_ONCHAIN_RISK" | string;
  verdict_label_zh: string;
  signing_mode: "UNSIGNED_INTENT_ONLY" | string;
  auto_broadcast: boolean;
  private_key_touched: boolean;
  checked_at: string;
  asset: OnchainAssetItem | null;
  composite_identity: {
    chain: string;
    contract_address: string;
  };
  metrics: {
    side: "BUY" | "SELL" | string;
    leverage: number;
    trade_notional_usd: number;
    estimated_token_units: number;
    pool_tvl_usd: number;
    depth_2pct_usd: number;
    pool_share_pct: number;
    price_impact_bps: number;
    max_slippage_bps: number;
    gas_estimate_usd: number;
    gas_notional_pct: number;
    total_friction_bps: number;
    exact_allowance_usd: number;
    min_amount_out_usd: number;
  };
  checks: DexPretradeCheckPillar[];
  block_reasons: string[];
  warnings: string[];
  unsigned_intent: {
    version: string;
    chain: string;
    chain_id: number | null;
    token_contract: string;
    router_contract: string;
    side: string;
    leverage: number;
    exact_approval_notional_usd: number;
    unlimited_approval: boolean;
    max_slippage_bps: number;
    min_received_usd_equiv: number;
    execution_policy: string;
  } | null;
}

export function fetchStrategyApprovals(params?: {
  account_id?: number;
  strategy_version_id?: number;
  active_only?: boolean;
}): Promise<{
  count: number;
  active_count: number;
  items: StrategyApprovalItem[];
}> {
  const qs = new URLSearchParams();
  if (params?.account_id !== undefined) qs.set("account_id", String(params.account_id));
  if (params?.strategy_version_id !== undefined) {
    qs.set("strategy_version_id", String(params.strategy_version_id));
  }
  if (params?.active_only) qs.set("active_only", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request(`/api/trading/approvals${suffix}`, { timeoutMs: 15_000 });
}

export function createStrategyApprovalApi(payload: {
  strategy_version_id: number;
  account_id: number;
  allowed_symbols: string[] | string;
  max_capital: number;
  max_risk_per_trade_pct?: number;
  approved_by: string;
  approval_note?: string;
  expires_in_days?: number;
}): Promise<{ status: string; approval: StrategyApprovalItem }> {
  return request("/api/trading/approvals", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 15_000,
  });
}

export function revokeStrategyApprovalApi(
  approvalId: number,
  payload?: { revoked_by?: string; reason?: string },
): Promise<{ status: string; approval: StrategyApprovalItem }> {
  return request(`/api/trading/approvals/${approvalId}/revoke`, {
    method: "POST",
    body: JSON.stringify(payload || {}),
    timeoutMs: 15_000,
  });
}

export function fetchStrategyPositions(accountId?: number): Promise<{
  count: number;
  items: StrategyPositionRow[];
}> {
  const qs = accountId !== undefined ? `?account_id=${accountId}` : "";
  return request(`/api/trading/strategy-positions${qs}`, { timeoutMs: 15_000 });
}

export function fetchOnchainAssets(params?: {
  chain?: string;
  symbol?: string;
  whitelisted_only?: boolean;
}): Promise<{
  count: number;
  supported_chains?: string[];
  items: OnchainAssetItem[];
}> {
  const qs = new URLSearchParams();
  if (params?.chain) qs.set("chain", params.chain);
  if (params?.symbol) qs.set("symbol", params.symbol);
  if (params?.whitelisted_only) qs.set("whitelisted_only", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request(`/api/trading/onchain/assets${suffix}`, { timeoutMs: 15_000 });
}

export function upsertOnchainAssetApi(
  payload: Record<string, unknown>,
): Promise<{ status: string; asset: OnchainAssetItem }> {
  return request("/api/trading/onchain/assets", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 15_000,
  });
}

export function evaluateDexPretradeRiskApi(payload: {
  chain: string;
  contract_address: string;
  side?: "BUY" | "SELL";
  trade_notional_usd: number;
  max_slippage_bps?: number;
  leverage?: number;
  unlimited_allowance?: boolean;
  allowance_notional_usd?: number;
  router_address?: string;
  pool_tvl_usd?: number;
  depth_2pct_usd?: number;
  gas_estimate_usd?: number;
}): Promise<DexPretradeCheckResult> {
  return request("/api/trading/onchain/pretrade-check", {
    method: "POST",
    body: JSON.stringify(payload),
    timeoutMs: 15_000,
  });
}

/* ============================================================================
 * QuantPilot AI v4.5 Typed Helpers:
 * - Local Parquet Snapshots & Dataset Import/Export (/api/market/snapshots/*, /datasets/*)
 * - Async Local Research Jobs (/api/jobs*)
 * - Versioned Local-Cloud Sync & 409 Conflict Diff (/api/sync/*)
 * - Frozen 12-Bar Direction Scorecard (/api/trend/scorecard*)
 * - Redacted Diagnostics Export (/api/settings/diagnostics/export)
 * - Desktop Electron Preload Bridge (window.quantpilotDesktop)
 * ============================================================================ */

export type BarIdentityItem = Bar & {
  adj_close?: number | null;
  instrument_id?: string | null;
  market?: string | null;
  symbol?: string | null;
  venue?: string | null;
  quote_currency?: string | null;
  asset_type?: string | null;
  interval?: string | null;
  source_id?: string | null;
  adjustment?: string | null;
  exchange_timezone?: string | null;
  session_date?: string | null;
  bar_start_utc?: string | null;
  bar_end_utc?: string | null;
  available_at_utc?: string | null;
  fetched_at_utc?: string | null;
  closed?: boolean | null;
  quality?: QualityStatus | string | null;
  dataset_version?: string | null;
};

export type MarketSnapshotResponse = {
  instrument_id: string;
  market: string;
  symbol: string;
  venue: string;
  quote_currency: string;
  asset_type: string;
  interval: string;
  source_id: string;
  adjustment: string;
  exchange_timezone: string;
  dataset_version: string;
  snapshot_sha256: string;
  row_count: number;
  bar_start_utc?: string | null;
  bar_end_utc?: string | null;
  available_at_utc?: string | null;
  fetched_at_utc: string;
  quality: QualityStatus | string;
  cache_hit: boolean;
  bars: BarIdentityItem[];
};

export function fetchMarketSnapshot(
  symbol: string,
  params?: {
    interval?: string;
    adjustment?: string;
    quote_currency?: string;
    start?: string;
    end?: string;
    dataset_version?: string;
    refresh?: boolean;
  },
  opts?: { signal?: AbortSignal },
): Promise<MarketSnapshotResponse> {
  const sym = encodeURIComponent(symbol.trim().toUpperCase());
  const qs = new URLSearchParams();
  if (params?.interval) qs.set("interval", params.interval);
  if (params?.adjustment) qs.set("adjustment", params.adjustment);
  if (params?.quote_currency) qs.set("quote_currency", params.quote_currency);
  if (params?.start) qs.set("start", params.start);
  if (params?.end) qs.set("end", params.end);
  if (params?.dataset_version) qs.set("dataset_version", params.dataset_version);
  if (params?.refresh) qs.set("refresh", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<MarketSnapshotResponse>(`/api/market/snapshots/${sym}${suffix}`, {
    signal: opts?.signal,
    timeoutMs: 30_000,
  });
}

export type DatasetImportResponse = {
  instrument_id: string;
  symbol: string;
  market: string;
  venue?: string | null;
  asset_type?: string | null;
  interval: string;
  source_id: string;
  adjustment: string;
  quote_currency: string;
  exchange_timezone: string;
  allow_formal_signals: boolean;
  row_count: number;
  dataset_version: string;
  snapshot_sha256: string;
  bar_start_utc?: string | null;
  bar_end_utc?: string | null;
  fetched_at_utc: string;
};

export async function importMarketDataset(
  payload: {
    symbol: string;
    file?: File | null;
    content?: string;
    content_base64?: string;
    format?: "csv" | "parquet";
    market?: string;
    interval?: string;
    adjustment?: string;
    quote_currency?: string;
    exchange_timezone?: string;
  },
  opts?: { signal?: AbortSignal },
): Promise<DatasetImportResponse> {
  if (payload.file) {
    const form = new FormData();
    form.set("symbol", payload.symbol.trim().toUpperCase());
    if (payload.market) form.set("market", payload.market);
    if (payload.interval) form.set("interval", payload.interval);
    if (payload.adjustment) form.set("adjustment", payload.adjustment);
    if (payload.quote_currency) form.set("quote_currency", payload.quote_currency);
    if (payload.exchange_timezone) form.set("exchange_timezone", payload.exchange_timezone);
    if (payload.format) form.set("format", payload.format);
    form.set("file", payload.file);

    const url = `${API_BASE}/api/market/datasets/import`;
    const res = await fetch(url, {
      method: "POST",
      body: form,
      cache: "no-store",
      signal: opts?.signal,
    });
    const body = await res.json().catch(() => null);
    if (!res.ok) {
      const parsed = extractErrorPayload(body, `数据集导入失败（HTTP ${res.status}）`);
      throw new ApiError(parsed.message, {
        status: res.status,
        code: parsed.code || `HTTP_${res.status}`,
        details: parsed.details,
      });
    }
    return body as DatasetImportResponse;
  }

  return request<DatasetImportResponse>("/api/market/datasets/import", {
    method: "POST",
    body: JSON.stringify({
      symbol: payload.symbol.trim().toUpperCase(),
      format: payload.format || "csv",
      market: payload.market,
      interval: payload.interval || "1d",
      adjustment: payload.adjustment || "raw",
      quote_currency: payload.quote_currency,
      exchange_timezone: payload.exchange_timezone,
      content: payload.content,
      content_base64: payload.content_base64,
    }),
    signal: opts?.signal,
    timeoutMs: 30_000,
  });
}

export async function exportMarketDataset(
  params: {
    symbol: string;
    interval?: string;
    source_id?: string;
    adjustment?: string;
    format?: "csv" | "parquet";
    start?: string;
    end?: string;
    dataset_version?: string;
  },
  opts?: { signal?: AbortSignal },
): Promise<{ blob: Blob; filename: string; contentType: string }> {
  const qs = new URLSearchParams({
    symbol: params.symbol.trim().toUpperCase(),
    interval: params.interval || "1d",
    source_id: params.source_id || "USER_IMPORTED",
    adjustment: params.adjustment || "raw",
    format: params.format || "csv",
  });
  if (params.start) qs.set("start", params.start);
  if (params.end) qs.set("end", params.end);
  if (params.dataset_version) qs.set("dataset_version", params.dataset_version);

  const url = `${API_BASE}/api/market/datasets/export?${qs.toString()}`;
  const res = await fetch(url, {
    method: "GET",
    cache: "no-store",
    signal: opts?.signal,
  });
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    const parsed = extractErrorPayload(body, `数据集导出失败（HTTP ${res.status}）`);
    throw new ApiError(parsed.message, {
      status: res.status,
      code: parsed.code || `HTTP_${res.status}`,
      details: parsed.details,
    });
  }
  const blob = await res.blob();
  const disp = res.headers.get("content-disposition") || "";
  const match = /filename="?([^"]+)"?/i.exec(disp);
  const ext = (params.format || "csv") === "parquet" ? "parquet" : "csv";
  const filename =
    match?.[1] ||
    `${params.symbol.trim().toUpperCase()}_${params.interval || "1d"}.${ext}`;
  return {
    blob,
    filename,
    contentType: res.headers.get("content-type") || "application/octet-stream",
  };
}

export type LocalJobType =
  | "backtest"
  | "parameter_sweep"
  | "screener_scan"
  | "ml_evaluate"
  | "portfolio_backtest"
  | "strategy_evolution";
export type LocalJobStatus = "QUEUED" | "RUNNING" | "SUCCEEDED" | "FAILED" | "CANCELLED";

export type LocalJobRecord = {
  job_id: string;
  job_type: LocalJobType;
  status: LocalJobStatus;
  stage: string;
  progress_done: number;
  progress_total: number;
  frozen_input_sha256: string;
  created_at_utc: string;
  idempotency_key?: string | null;
  validation_verdict?: string | null;
  started_at_utc?: string | null;
  finished_at_utc?: string | null;
  cancelled_at_utc?: string | null;
  result?: Record<string, unknown> | null;
  result_sha256?: string | null;
  error_code?: string | null;
  error_message?: string | null;
};

export type LocalJobListResponse = {
  items: LocalJobRecord[];
  total: number;
  count: number;
};

export type LocalJobCancelResponse = {
  job_id: string;
  status: "CANCELLED";
  cancelled_at_utc: string;
};

export function submitLocalJob(
  payload: {
    job_type: LocalJobType;
    payload: Record<string, unknown>;
    idempotency_key?: string;
  },
  opts?: { signal?: AbortSignal },
): Promise<LocalJobRecord> {
  return request<LocalJobRecord>("/api/jobs", {
    method: "POST",
    body: JSON.stringify(payload),
    signal: opts?.signal,
    timeoutMs: 25_000,
  });
}

export function fetchLocalJobs(
  params?: { status?: string; job_type?: string; limit?: number },
  opts?: { signal?: AbortSignal },
): Promise<LocalJobListResponse> {
  const qs = new URLSearchParams();
  if (params?.status) qs.set("status", params.status);
  if (params?.job_type) qs.set("job_type", params.job_type);
  if (params?.limit) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<LocalJobListResponse>(`/api/jobs${suffix}`, {
    signal: opts?.signal,
    timeoutMs: 15_000,
  });
}

export function fetchLocalJob(
  jobId: string,
  opts?: { signal?: AbortSignal },
): Promise<LocalJobRecord> {
  return request<LocalJobRecord>(`/api/jobs/${encodeURIComponent(jobId)}`, {
    signal: opts?.signal,
    timeoutMs: 15_000,
  });
}

export function cancelLocalJob(
  jobId: string,
  opts?: { signal?: AbortSignal },
): Promise<LocalJobCancelResponse> {
  return request<LocalJobCancelResponse>(`/api/jobs/${encodeURIComponent(jobId)}/cancel`, {
    method: "POST",
    body: JSON.stringify({}),
    signal: opts?.signal,
    timeoutMs: 15_000,
  });
}

export type SyncHandshakeResponse = {
  compatible: boolean;
  min_client_version: string;
  server_version: string;
  schema_version: string;
  client_version: string;
  session_scope: string;
  allowed_sync_objects: string[];
  readonly_cloud_objects: string[];
  degraded_features: string[];
};

export type SyncDeltaItem = {
  seq: number;
  operation_id: string;
  object_type: string;
  object_id: string;
  version: number;
  payload: Record<string, unknown>;
  payload_sha256: string;
  updated_at_utc: string;
};

export type SyncPullResponse = {
  next_cursor: string;
  server_time_utc: string;
  items: SyncDeltaItem[];
  has_more: boolean;
  count: number;
};

export type SyncPushRequest = {
  operation_id: string;
  object_type: string;
  object_id: string;
  base_version: number;
  payload: Record<string, unknown>;
};

export type SyncPushResponse = {
  status: string;
  operation_id: string;
  object_type: string;
  object_id: string;
  version: number;
  cloud_version: number;
  cursor: string;
  idempotent_replay: boolean;
  payload: Record<string, unknown>;
  payload_sha256: string;
  updated_at_utc: string;
};

export type ExperimentSubmitResponse = {
  submission_id: string;
  experiment_id: string;
  verification_status: "REVERIFIED_MATCH" | "REVERIFIED_DRIFT" | "REJECTED_UNREPRODUCIBLE";
  manifest_sha256: string;
  client_result_sha256: string;
  cloud_result_sha256?: string | null;
  approved_live: boolean;
  client_claims_ignored: boolean;
  parity_report: Record<string, unknown>;
  created_at_utc: string;
};

export function postSyncHandshake(
  payload?: {
    client_version?: string;
    schema_version?: string;
    runtime_mode?: string;
    client_id?: string;
  },
  opts?: { signal?: AbortSignal },
): Promise<SyncHandshakeResponse> {
  return request<SyncHandshakeResponse>("/api/sync/handshake", {
    method: "POST",
    body: JSON.stringify({
      client_version: payload?.client_version || "4.5.0",
      schema_version: payload?.schema_version || "1.1",
      runtime_mode: payload?.runtime_mode,
      client_id: payload?.client_id,
    }),
    signal: opts?.signal,
    timeoutMs: 15_000,
  });
}

export function fetchSyncPull(
  params?: { cursor?: string; types?: string; limit?: number },
  opts?: { signal?: AbortSignal },
): Promise<SyncPullResponse> {
  const qs = new URLSearchParams();
  qs.set("cursor", params?.cursor || "");
  if (params?.types) qs.set("types", params.types);
  if (params?.limit) qs.set("limit", String(params.limit));
  return request<SyncPullResponse>(`/api/sync/pull?${qs.toString()}`, {
    signal: opts?.signal,
    timeoutMs: 20_000,
  });
}

export function postSyncPush(
  payload: SyncPushRequest,
  opts?: { signal?: AbortSignal },
): Promise<SyncPushResponse> {
  return request<SyncPushResponse>("/api/sync/push", {
    method: "POST",
    body: JSON.stringify(payload),
    signal: opts?.signal,
    timeoutMs: 20_000,
  });
}

export function submitSyncExperiment(
  payload: {
    manifest: Record<string, unknown>;
    strategy_spec: Record<string, unknown>;
    client_claimed_metrics?: Record<string, unknown>;
  },
  opts?: { signal?: AbortSignal },
): Promise<ExperimentSubmitResponse> {
  return request<ExperimentSubmitResponse>("/api/sync/experiments/submit", {
    method: "POST",
    body: JSON.stringify(payload),
    signal: opts?.signal,
    timeoutMs: 45_000,
  });
}

export type ScorecardDirection = "UP" | "DOWN" | "NEUTRAL";
export type ScorecardEvalStatus =
  | "PENDING"
  | "MATURED"
  | "INSUFFICIENT_DATA"
  | "NON_TRADING"
  | "INVALIDATED";

export type DirectionScorecardItem = {
  id: number | string;
  symbol: string;
  timeframe: string;
  direction: ScorecardDirection | string;
  anchor_price: number;
  stop_price?: number | null;
  target_price?: number | null;
  rule_version?: string;
  snapshot_sha256?: string;
  published_at_utc: string;
  replay_cutoff_utc: string;
  eval_horizon_bars: number;
  eval_status?: ScorecardEvalStatus | string;
  status?: ScorecardEvalStatus | string;
  bars_elapsed?: number;
  hit?: boolean | null;
  first_touch?: string | null;
  mfe?: number | null;
  mae?: number | null;
  forward_return_pct?: number | null;
  evaluated_at_utc?: string | null;
};

export type DirectionScorecardSummary = {
  total_count: number;
  matured_count: number;
  pending_count: number;
  neutral_count: number;
  hit_count?: number;
  miss_count?: number;
  hit_rate: number | null;
  naive_baseline_hit_rate?: number | null;
  avg_mfe?: number | null;
  avg_mae?: number | null;
};

export type DirectionScorecardListResponse = {
  symbol?: string | null;
  timeframe?: string | null;
  eval_horizon_bars?: number;
  summary: DirectionScorecardSummary;
  items: DirectionScorecardItem[];
  judgments?: DirectionScorecardItem[];
};

export function freezeDirectionScorecard(
  payload: {
    symbol: string;
    timeframe: string;
    direction: ScorecardDirection;
    anchor_price: number;
    stop_price?: number | null;
    target_price?: number | null;
    rule_version?: string;
    snapshot_sha256?: string;
    published_at_utc?: string;
  },
  opts?: { signal?: AbortSignal },
): Promise<{ judgment?: DirectionScorecardItem; entry?: DirectionScorecardItem } & Partial<DirectionScorecardItem>> {
  return request("/api/trend/scorecard/freeze", {
    method: "POST",
    body: JSON.stringify(payload),
    signal: opts?.signal,
    timeoutMs: 20_000,
  });
}

export function evaluateDirectionScorecard(
  payload?: { symbol?: string; timeframe?: string },
  opts?: { signal?: AbortSignal },
): Promise<DirectionScorecardListResponse> {
  return request<DirectionScorecardListResponse>("/api/trend/scorecard/evaluate", {
    method: "POST",
    body: JSON.stringify(payload || {}),
    signal: opts?.signal,
    timeoutMs: 30_000,
  });
}

export function fetchDirectionScorecard(
  params?: { symbol?: string; timeframe?: string; limit?: number },
  opts?: { signal?: AbortSignal },
): Promise<DirectionScorecardListResponse> {
  const qs = new URLSearchParams();
  if (params?.symbol) qs.set("symbol", params.symbol.trim().toUpperCase());
  if (params?.timeframe) qs.set("timeframe", params.timeframe);
  if (params?.limit) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<DirectionScorecardListResponse>(`/api/trend/scorecard${suffix}`, {
    signal: opts?.signal,
    timeoutMs: 20_000,
  });
}

export type DiagnosticsBundleResponse = {
  app_version?: string;
  version?: string;
  runtime_mode?: string;
  exported_at_utc?: string;
  redacted?: boolean;
  subsystems_v2?: Partial<Record<SubsystemV2Key, SubsystemHealthItem>>;
  telemetry?: Record<string, unknown>;
  metrics?: Record<string, unknown>;
  [key: string]: unknown;
};

export function exportDiagnosticsBundle(
  opts?: { signal?: AbortSignal },
): Promise<DiagnosticsBundleResponse> {
  return request<DiagnosticsBundleResponse>("/api/settings/diagnostics/export", {
    signal: opts?.signal,
    timeoutMs: 20_000,
  });
}

export type QuantPilotDesktopBridge = {
  getRuntimeInfo: () => Promise<{
    runtime_mode?: string;
    build_channel?: string;
    auto_update_enabled?: boolean;
    app_version?: string;
    user_data_dir?: string;
    [key: string]: unknown;
  }>;
  getWindowState: () => Promise<{
    bounds?: { x: number; y: number; width: number; height: number };
    isMaximized?: boolean;
    [key: string]: unknown;
  }>;
  openSecondaryChartWindow: (symbol: string, interval?: string) => Promise<unknown>;
  exportDiagnosticsFile: (payload?: unknown) => Promise<unknown>;
  selectDatasetFile: () => Promise<unknown>;
  saveExportFile: (payload: unknown) => Promise<unknown>;
  cloudTokenStore: {
    getStatus: () => Promise<{ configured: boolean; [key: string]: unknown }>;
    setToken: (token: string) => Promise<unknown>;
    clearToken: () => Promise<unknown>;
  };
};

declare global {
  interface Window {
    quantpilotDesktop?: QuantPilotDesktopBridge;
  }
}

export function getDesktopBridge(): QuantPilotDesktopBridge | null {
  if (typeof window === "undefined") return null;
  return window.quantpilotDesktop || null;
}

/* ------------------------------------------- v4.6 Market Intelligence API */

export type DataSourceRegistryEntry = {
  source_id: string;
  name_zh: string;
  tier: "S0" | "S1" | "S2" | "S3" | string;
  tier_label_zh: string;
  entitlement: "FREE_PUBLIC" | "USER_KEY_OPTIONAL" | "LOCAL_ONLY" | "UNAVAILABLE" | string;
  configured: boolean;
  available: boolean;
  markets: string[];
  market_labels_zh: string[];
  delay_label_zh: string;
  capabilities_zh: string[];
  plain_summary_zh: string;
  limitations_zh: string;
  formal_signal_eligible: boolean;
};

export type DataSourceCatalogResponse = {
  as_of: string;
  summary_zh: string;
  honesty_pledge_zh: string;
  tiers: Array<{ code: string; label_zh: string; plain_desc_zh: string }>;
  counts: {
    total: number;
    free_active: number;
    optional_configured: number;
    unlicensed_paid: number;
  };
  sources: DataSourceRegistryEntry[];
  live_provider_health?: Record<string, unknown>;
};

export type ThemeRotationRow = {
  theme_id: string;
  name_zh: string;
  short_name_zh: string;
  version: string;
  plain_desc_zh: string;
  horizon: string;
  rank: number | null;
  equal_weight_return_pct: number | null;
  weighted_return_pct: number | null;
  relative_strength_pct: number | null;
  benchmark_symbol: string;
  benchmark_return_pct: number | null;
  breadth: {
    advancing: number;
    declining: number;
    flat: number;
    missing: number;
    valid: number;
    total: number;
    advancing_ratio_pct: number | null;
  };
  top3_contribution_pct: number | null;
  breadth_pattern: string;
  breadth_pattern_zh: string;
  coverage_ratio: number;
  eligible_for_ranking: boolean;
  quality_status: string;
  plain_summary_zh: string;
  leaders: Array<{ symbol: string; name_zh: string; return_pct: number | null }>;
  laggards: Array<{ symbol: string; name_zh: string; return_pct: number | null }>;
  constituents: Array<{
    symbol: string;
    name_zh: string;
    role_zh: string;
    market: string;
    return_pct: number | null;
    available: boolean;
  }>;
};

export type ThemeOverlapWarning = {
  theme_id: string;
  theme_name_zh: string;
  matched_symbols: string[];
  matched_count: number;
  portfolio_share_pct: number;
  severity: "HIGH" | "MODERATE" | string;
  plain_warning_zh: string;
};

export type ThemeRotationResponse = {
  as_of: string;
  theme_version: string;
  horizon: "1d" | "5d" | "20d" | "60d" | string;
  horizon_label_zh: string;
  benchmark_symbol: string;
  benchmark_return_pct: number | null;
  plain_takeaway_zh: string;
  honesty_note_zh: string;
  themes: ThemeRotationRow[];
  sectors: Array<{
    symbol: string;
    name_zh: string;
    short_name_zh: string;
    return_pct: number | null;
    relative_strength_pct: number | null;
    available: boolean;
  }>;
  overlap_warnings: ThemeOverlapWarning[];
};

export type AnomalyRadarItem = {
  event_id: string;
  symbol: string;
  event_type: string;
  research_state: string;
  is_formal_signal: boolean;
  severity: "HIGH" | "MEDIUM" | "INFO" | string;
  title_zh: string;
  plain_summary_zh: string;
  plain_disclaimer_zh: string;
  tags_zh?: string[];
  is_notable?: boolean;
  activity_score?: number;
  close?: number;
  return_1d_pct?: number;
  gap_pct?: number;
  event_time_utc: string;
  published_at_utc: string;
  evidence_items: Array<{ label_zh: string; value: string }>;
  technical_metrics: {
    rvol?: number | null;
    rvol_basis?: string;
    robust_z?: number | null;
    atr_multiple?: number | null;
    low_liquidity?: boolean;
    split_or_action_flag?: boolean;
    [key: string]: unknown;
  };
  caveats_zh: string[];
};

export type AnomalyRadarResponse = {
  as_of: string;
  scanned_count: number;
  evaluated_count: number;
  notable_count: number;
  research_state: string;
  is_formal_signal: boolean;
  plain_summary_zh: string;
  honesty_note_zh: string;
  items: AnomalyRadarItem[];
};

export type CompanyEventsResponse = {
  as_of: string;
  symbol: string;
  market: string;
  cik?: string | null;
  quality_status: string;
  source_tier: string;
  plain_summary_zh: string;
  themes: Array<{
    theme_id: string;
    name_zh: string;
    short_name_zh: string;
    role_zh: string;
    evidence_zh: string;
  }>;
  official_links: Array<{ label_zh: string; url: string; source_tier: string }>;
  filings: Array<{
    event_id: string;
    form: string;
    label_zh: string;
    plain_summary_zh: string;
    report_period?: string | null;
    filing_date?: string | null;
    url: string;
  }>;
  insider_transactions: Array<{
    transaction_code: string;
    is_open_market: boolean;
    is_discretionary: boolean;
    is_10b5_1_plan: boolean;
    direction: string;
    label_zh: string;
    plain_meaning_zh: string;
    insider_name: string;
    insider_title: string;
    shares?: number | null;
    estimated_value_usd?: number | null;
    transaction_date?: string | null;
  }>;
  insider_reading_guide_zh: string;
  analyst_consensus: {
    status: string;
    consensus_eps: number | null;
    target_price_mean: number | null;
    analyst_count: number | null;
    plain_note_zh: string;
  };
};

export type IndustryKpiItem = {
  metric_id: string;
  theme_id: string;
  theme_name_zh: string;
  name_zh: string;
  unit_zh: string;
  frequency_zh: string;
  source_name: string;
  source_tier: string;
  source_url: string;
  data_status: string;
  latest_period: string;
  trend_direction: string;
  trend_label_zh: string;
  key_facts_zh: string[];
  plain_takeaway_zh: string;
  related_symbols: string[];
  observations: Array<{ period: string; value_display: string; note_zh: string }>;
};

export type IndustryKpiResponse = {
  as_of: string;
  version: string;
  count: number;
  plain_summary_zh: string;
  items: IndustryKpiItem[];
};

export type ShortOtcResponse = {
  as_of: string;
  symbol: string;
  market: string;
  applicable: boolean;
  quality_status: string;
  plain_summary_zh: string;
  short_interest: {
    available: boolean;
    title_zh?: string;
    short_percent_of_float: number | null;
    days_to_cover: number | null;
    settlement_date: string | null;
    plain_definition_zh: string;
    reading_zh?: string;
  };
  short_sale_volume: {
    available: boolean;
    title_zh?: string;
    short_volume_ratio_pct: number | null;
    trade_date: string | null;
    is_net_short_opening: boolean;
    plain_definition_zh: string;
    reading_zh?: string;
  };
  weekly_ats: {
    available: boolean;
    title_zh?: string;
    is_realtime_dark_pool: boolean;
    official_lag_weeks: number | null;
    ats_volume_share_pct: number | null;
    week_ending: string | null;
    plain_definition_zh: string;
    reading_zh?: string;
  };
  anti_misleading_warning_zh: string;
  official_reference_url?: string;
};

export function fetchDataSourceCatalog(
  opts?: { signal?: AbortSignal },
): Promise<DataSourceCatalogResponse> {
  return request<DataSourceCatalogResponse>("/api/intelligence/data-catalog", {
    signal: opts?.signal,
    timeoutMs: 15_000,
  });
}

export function fetchThemeRotation(
  params?: { horizon?: "1d" | "5d" | "20d" | "60d"; include_sectors?: boolean; refresh?: boolean },
  opts?: { signal?: AbortSignal },
): Promise<ThemeRotationResponse> {
  const qs = new URLSearchParams();
  if (params?.horizon) qs.set("horizon", params.horizon);
  if (params?.include_sectors !== undefined) qs.set("include_sectors", String(params.include_sectors));
  if (params?.refresh) qs.set("refresh", "true");
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<ThemeRotationResponse>(`/api/intelligence/rotation${suffix}`, {
    signal: opts?.signal,
    timeoutMs: 30_000,
  });
}

export function fetchAnomalyRadar(
  params?: { symbols?: string[]; only_notable?: boolean; limit?: number },
  opts?: { signal?: AbortSignal },
): Promise<AnomalyRadarResponse> {
  const qs = new URLSearchParams();
  if (params?.symbols && params.symbols.length > 0) qs.set("symbols", params.symbols.join(","));
  if (params?.only_notable !== undefined) qs.set("only_notable", String(params.only_notable));
  if (params?.limit) qs.set("limit", String(params.limit));
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<AnomalyRadarResponse>(`/api/intelligence/anomalies${suffix}`, {
    signal: opts?.signal,
    timeoutMs: 30_000,
  });
}

export function fetchCompanyEvents(
  symbol: string,
  opts?: { limit?: number; signal?: AbortSignal },
): Promise<CompanyEventsResponse> {
  const qs = opts?.limit ? `?limit=${opts.limit}` : "";
  return request<CompanyEventsResponse>(
    `/api/intelligence/company-events/${encodeURIComponent(symbol.trim().toUpperCase())}${qs}`,
    { signal: opts?.signal, timeoutMs: 20_000 },
  );
}

export function fetchIndustryKpis(
  params?: { theme_id?: string; symbol?: string },
  opts?: { signal?: AbortSignal },
): Promise<IndustryKpiResponse> {
  const qs = new URLSearchParams();
  if (params?.theme_id) qs.set("theme_id", params.theme_id);
  if (params?.symbol) qs.set("symbol", params.symbol.trim().toUpperCase());
  const suffix = qs.toString() ? `?${qs.toString()}` : "";
  return request<IndustryKpiResponse>(`/api/intelligence/industry-kpis${suffix}`, {
    signal: opts?.signal,
    timeoutMs: 15_000,
  });
}

export function fetchShortOtc(
  symbol: string,
  opts?: { signal?: AbortSignal },
): Promise<ShortOtcResponse> {
  return request<ShortOtcResponse>(
    `/api/intelligence/short-otc/${encodeURIComponent(symbol.trim().toUpperCase())}`,
    { signal: opts?.signal, timeoutMs: 20_000 },
  );
}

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

export type EngineSignalHorizonStat = {
  horizon_days: number;
  sample_count: number;
  win_rate_pct: number | null;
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
    is_avg_return_pct: number | null;
    is_profit_factor: number | null;
    oos_samples: number;
    oos_win_rate_pct: number | null;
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
  params: Record<string, unknown>;
  channels: string[];
  status: "RUNNING" | "PAUSED" | string;
  total_runs: number;
  total_triggers: number;
  last_evaluated_at?: string | null;
  last_summary_zh?: string | null;
};

export type EngineSubscriptionsListResponse = {
  count: number;
  running_count: number;
  subscriptions: EngineSignalSubscriptionItem[];
  recent_triggers: {
    id: number;
    subscription_id: number | null;
    symbol: string;
    symbol_name: string;
    direction: string;
    trigger_price: number | null;
    bar_label: string | null;
    title_zh: string;
    reason_zh: string | null;
    invalidation_hint_zh: string | null;
    created_at: string | null;
  }[];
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
  timeframe?: string;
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
  payload: { status?: "RUNNING" | "PAUSED"; name_zh?: string },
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

export function testEngineSubscription(subId: number): Promise<{
  subscription: EngineSignalSubscriptionItem;
  universe_label_zh: string;
  symbols_scanned: number;
  triggered_count: number;
  summary_plain_zh: string;
}> {
  return request(`/api/engine/subscriptions/${subId}/test`, {
    method: "POST",
    timeoutMs: 60_000,
  });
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
  formal_active_count: number;
  research_active_count: number;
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
  skipped_paused: boolean;
  data_blocked: boolean;
  new_signals_count: number;
  filled_virtual_orders: number;
  new_signals: EngineFormalSignalItem[];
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
  limit?: number;
}): Promise<EngineFormalSignalsListResponse> {
  const qs = new URLSearchParams();
  if (params?.classification) qs.set("classification", params.classification);
  if (params?.opportunity_status) qs.set("opportunity_status", params.opportunity_status);
  if (params?.market) qs.set("market", params.market);
  if (params?.symbol) qs.set("symbol", params.symbol);
  if (params?.before_or_on_date) qs.set("before_or_on_date", params.before_or_on_date);
  if (params?.deployment_id !== undefined) qs.set("deployment_id", String(params.deployment_id));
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
  rank: number;
  fitness_score: number;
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
  strategy_names_zh: string[];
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
  fitness_score: number;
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
  allocation_plan: ShadowArenaAllocationItem[];
};

export type EngineShadowArenaPruneResponse = {
  ok: boolean;
  dry_run: boolean;
  pruned_count: number;
  pruned: Array<{ deployment_id: number; name_zh: string; fitness_score: number }>;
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
  period?: "6mo" | "1y" | "2y" | "3y";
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

