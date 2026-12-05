/** QuantPilot AI API client — analytics domain module (split from lib/api.ts). */

import {
  API_BASE,
  ApiError,
  BacktestMetrics,
  Bar,
  CrashHaltInfo,
  Portfolio,
  QualityStatus,
  RiskLockInfo,
  Strategy,
  SubsystemHealthItem,
  SubsystemV2Key,
  TradePlan,
  extractErrorPayload,
  request,
} from "./core";
import {
  ChanlunPreset,
  ChanlunTime,
} from "./trend";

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
  authorization_status: "VERIFIED_PUBLIC" | "LICENSED" | "USER_AUTHORIZED" | "NOT_VERIFIED" | "PROHIBITED" | "UNREGISTERED" | string;
  authorization_label_zh: string;
  authorization_note_zh: string;
  public_display_allowed: boolean;
  research_network_allowed: boolean;
  production_network_allowed: boolean;
  fallback_allowed: boolean;
  markets: string[];
  capabilities: string[];
  origin: string;
  description: string;
  runtime_status: "HEALTHY" | "READY" | "NOT_OBSERVED" | "DEGRADED" | "COOLDOWN" | "OPTIONAL_UNCONFIGURED" | string;
  runtime_status_semantics?: "last_observed_connectivity" | string;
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
  authorization_notice_zh?: string;
  authorization_counts?: Record<string, number>;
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
      cvar_95_1d_amount: number | null;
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
    var_95_1d_pct?: number | null;
    cvar_95_1d_pct: number | null;
    tail_risk_status?: "AVAILABLE" | "INSUFFICIENT_SAMPLE" | "NO_SAMPLE" | string;
    sample_count?: number;
    annualization_periods?: number;
    avg_pairwise_corr: number;
    ledoit_wolf_shrinkage: number;
    verdict: "CROWDED_CLUSTER" | "CONCENTRATED" | "BALANCED" | string;
    verdict_label_zh: string;
  };
  risk_contract?: {
    contract_version: string;
    scope: string;
    scope_label_zh: string;
    interval_label: string;
    sample: {
      status: string;
      status_label_zh: string;
      start_date: string | null;
      end_date: string | null;
      valuation_observations: number;
      return_observations: number;
    };
    metrics: Record<string, Record<string, unknown>>;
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
  return_pct: number | null;
  unrealized_total_pnl: number | null;
  asset_alpha_pnl: number | null;
  fx_translation_pnl: number | null;
  holdings_count: number | null;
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
    realized_7d_pnl?: number | null;
    cumulative_realized_pnl?: number | null;
    cumulative_alpha_pnl?: number | null;
    cumulative_fx_pnl?: number | null;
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
    closed_roundtrips_total: number | null;
    closed_roundtrips_7d: number | null;
    win_rate_pct: number | null;
    profit_factor: number | null;
    avg_slippage_bps: number | null;
    veto_blocked_count: number | null;
    risk_rejected_count: number | null;
    best_trade?: {
      symbol: string;
      pnl_pct: number | null;
      realized_pnl_cny: number | null;
      attribution: string | null;
    } | null;
    worst_trade?: {
      symbol: string;
      pnl_pct: number | null;
      realized_pnl_cny: number | null;
      attribution: string | null;
    } | null;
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
    provider_accepted_count?: number;
    delivered_count?: number;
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
  status:
    | "PENDING"
    | "SENT"
    | "PROVIDER_ACCEPTED"
    | "DELIVERED"
    | "FAILED"
    | "NOT_CONFIGURED"
    | string;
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
  deduped?: boolean;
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
  delivery_status:
    | "SENT"
    | "PROVIDER_ACCEPTED"
    | "DELIVERED"
    | "FAILED"
    | "PENDING"
    | "NOT_CONFIGURED"
    | "NOT_SENT"
    | string;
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
  provider_accepted_count?: number;
  delivered_count?: number;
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
  status:
    | "PENDING"
    | "SENT"
    | "PROVIDER_ACCEPTED"
    | "DELIVERED"
    | "FAILED"
    | "NOT_CONFIGURED"
    | string;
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
  provider_accepted_count: number;
  delivered_count: number;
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

