/**
 * QuantPilot AI — Typed FastAPI Client Barrel.
 *
 * Core market/scoring/research endpoints stay directly exported here while domain APIs
 * live in modular files under `frontend/src/lib/api/*` for maintainability & tree-shaking.
 */

import {
  ActiveSignals,
  AdapterStatus,
  AiInterpretation,
  ApiError,
  AppConfig,
  BacktestRequest,
  BacktestResult,
  Bar,
  ConfigUpdateResult,
  ConfirmOrderPayload,
  CrashHaltInfo,
  DEFAULT_TIMEOUT_MS,
  DailyBrief,
  DataSourceHealth,
  MarketOverviewResponse,
  OrderResult,
  Portfolio,
  Quote,
  ReachabilityProbe,
  ResearchEvidence,
  RiskLockInfo,
  ScoreDataQuality,
  ScoreResult,
  ScreenerFilters,
  ScreenerResult,
  ScreenerUniverseResponse,
  SignalDecision,
  Strategy,
  SystemHealth,
  TradePlan,
  request
} from "./api/core";

export * from "./api/core";
export * from "./api/workbench";
export * from "./api/trend";
export * from "./api/trading";
export * from "./api/analytics";
export * from "./api/intelligence";
export * from "./api/engine";
export * from "./api/search";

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

export interface MarketDataQualityAudit {
  symbol: string;
  canonical_symbol: string;
  market: string;
  market_timezone: string;
  checked_at: string;
  overall_status: "HEALTHY" | "WARN" | "DEGRADED" | "UNAVAILABLE" | string;
  quality_score: number;
  summary_plain_zh: string;
  quote: {
    price?: number | null;
    source?: string | null;
    quality_status?: string | null;
    updated_at?: string | null;
  };
  bars: {
    bar_count: number;
    status: string;
    score: number;
    anomaly_count: number;
    checks?: Record<string, unknown>;
    anomalies?: Array<{ code: string; severity: string; date?: string | null; detail_zh: string }>;
  };
  fundamentals: {
    available: boolean;
    quality_status: string;
    source: string;
    applicable_fields: number;
    populated_fields: number;
    coverage_pct: number;
    missing_fields: string[];
  };
}

export interface MarketIncrementalSyncResponse {
  ok: boolean;
  started_at: string;
  finished_at: string;
  duration_ms: number;
  period: string;
  requested_count: number;
  synced_count: number;
  failed_count: number;
  total_anomalies: number;
  summary_plain_zh: string;
  items: Array<{
    symbol: string;
    canonical_symbol?: string | null;
    ok: boolean;
    price?: number | null;
    quote_source?: string | null;
    quote_quality?: string | null;
    bars_count: number;
    bars_source?: string | null;
    anomaly_count: number;
    quality_status?: string | null;
    fundamentals_refreshed: boolean;
    error?: string | null;
  }>;
}

export function fetchSymbolDataQuality(
  symbol: string,
  period = "1y",
  interval = "1d",
  opts?: { signal?: AbortSignal },
): Promise<MarketDataQualityAudit> {
  const sym = encodeURIComponent(symbol.trim().toUpperCase());
  const params = new URLSearchParams({ period, interval });
  return request<MarketDataQualityAudit>(`/api/market/data-quality/${sym}?${params.toString()}`, {
    signal: opts?.signal,
  });
}

export function triggerMarketIncrementalSync(payload?: {
  symbols?: string[];
  pool?: string;
  period?: string;
  refresh_fundamentals?: boolean;
  force_refresh?: boolean;
}): Promise<MarketIncrementalSyncResponse> {
  return request<MarketIncrementalSyncResponse>("/api/market/sync", {
    method: "POST",
    body: JSON.stringify(payload ?? {}),
    timeoutMs: 90_000,
  });
}

export function fetchScore(
  symbol: string,
  opts?: { signal?: AbortSignal },
): Promise<ScoreResult> {
  const sym = encodeURIComponent(symbol.trim().toUpperCase());
  return request<ScoreResult>(`/api/scoring/evaluate/${sym}`, { signal: opts?.signal });
}

export function fetchActiveSignals(nonblocking = false): Promise<ActiveSignals> {
  const qs = nonblocking ? "?nonblocking=true" : "";
  return request<ActiveSignals>(`/api/signals/active${qs}`, { timeoutMs: 60_000 });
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

function isCompleteHealthPayload(value: unknown): value is SystemHealth {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const payload = value as Record<string, unknown>;
  const subsystems = payload.subsystems_v2;
  return (
    typeof payload.app_name === "string" &&
    typeof payload.version === "string" &&
    typeof payload.environment === "string" &&
    typeof payload.status === "string" &&
    payload.status.trim().length > 0 &&
    typeof payload.checked_at === "string" &&
    typeof payload.database_connected === "boolean" &&
    Boolean(subsystems) &&
    typeof subsystems === "object" &&
    !Array.isArray(subsystems)
  );
}

export async function fetchHealth(): Promise<SystemHealth> {
  const payload = await request<unknown>("/api/settings/health");
  if (!isCompleteHealthPayload(payload)) {
    throw new ApiError(
      "健康检查失败：后端返回了空或不完整的健康状态，无法确认服务与数据库是否正常。",
      { code: "INVALID_HEALTH_PAYLOAD" },
    );
  }
  return payload;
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

export type ResearchDimension = {
  index: number;
  title: string;
  type: "fact" | "inference" | "falsification";
  content: string;
  evidence_refs: string[];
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
  pe_ttm_raw?: number | null;
  pe_ttm_status?: string | null;
  pe_ttm_label_zh?: string | null;
  pe_ttm_applicable?: boolean | null;
  pe_ttm_comparable?: number | null;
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
  net_income?: number | null;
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
  }).then((data) => {
    if (!data || typeof data !== "object" || typeof data.canonical_symbol !== "string") {
      throw new ApiError("研报接口返回空响应或缺少标的信息，无法确认研报可用。", {
        code: "EMPTY_RESPONSE",
      });
    }
    return data;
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



export type Po3Level = {
  kind: string;
  label_zh?: string;
  price: number;
  role?: "support" | "resistance" | "pivot" | string;
  liquidity_side?: string | null;
  touches?: number | null;
  last_touch?: string | null;
  formed_at?: string | null;
  swept_at?: string | null;
  sweep_direction?: string | null;
  strength?: number | null;
};

export type Po3LevelsResponse = {
  symbol: string;
  market?: string | null;
  currency?: string | null;
  available: boolean;
  reason?: string | null;
  as_of?: string | null;
  bars_used?: number | null;
  reference_close?: number | null;
  atr_14?: number | null;
  tolerance?: number | null;
  range_20d?: { low?: number | null; high?: number | null } | null;
  levels: Po3Level[];
  recent_sweeps?: Po3Level[];
  context_zh?: string | null;
  lens_zh?: string | null;
  disclaimer_zh?: string | null;
  provenance?: Record<string, unknown> | null;
};

/**
 * PO3 结构性支撑/阻力（真实 K 线高低点 + 等高/等低 + 扫单事实）。
 * 只用于图表参考位，不参与评级、评分或仓位。
 */
export function fetchPo3Levels(symbol: string): Promise<Po3LevelsResponse> {
  const sym = encodeURIComponent(symbol.trim().toUpperCase());
  return request<Po3LevelsResponse>(`/api/market/po3-levels/${sym}`, { timeoutMs: 30_000 });
}

