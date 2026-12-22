/**
 * QuantPilot AI 2.0 — Strongly Typed Local-First `/api/v2/*` Client
 *
 * - In Electron (`app://quantpilot.local`), automatically discovers the loopback
 *   `api_origin` from `window.quantpilotDesktop.getRuntimeInfo()`.
 * - In browser dev (`vite`), uses relative `/api/v2/*` proxied to `127.0.0.1:8000`.
 * - Caches last successful JSON response in `localStorage` per endpoint so offline
 *   mode or transient sidecar unavailability degrades cleanly (`{ data, fromCache: true }`)
 *   instead of crashing into white screens.
 */

import type { components } from "./generated/openapi";

export type V2DatasetHealth = components["schemas"]["V2DatasetHealth"];
export type V2DataHealthResponse = components["schemas"]["V2DataHealthResponse"];
export type V2DataHealthSummaryResponse = components["schemas"]["V2DataHealthSummaryResponse"];

// ============================================================================
// Response & Request Types (aligned with backend/schemas/v2.py & v2_strategy.py)
// ============================================================================

export interface V2MarketRegime {
  code: string;
  trend: string;
  volatility: string;
  label_zh: string;
  benchmark_symbol?: string | null;
  as_of_date?: string | null;
  bars_used: number;
  evidence: Record<string, unknown>;
}

export interface V2MacroPulseItem {
  key: string;
  symbol: string;
  label: string;
  label_zh: string;
  value: number | null;
  change_pct: number | null;
  sparkline: number[];
  source: string;
  status: string;
  as_of_date?: string | null;
  is_live: boolean;
}

export interface V2TodayDeltaItem {
  id: string;
  priority: string;
  category: string;
  symbol?: string | null;
  title: string;
  summary: string;
  target_workspace: string;
  read: boolean;
  as_of_date?: string | null;
}

export interface V2LedgerBookBucket {
  book_type: string;
  account_count: number;
  total_equity: number | null;
  available_cash: number | null;
  holdings_value: number | null;
  unrealized_pnl: number | null;
  currency: string;
  status: string;
  live_execution_locked_off: boolean;
}

export interface V2LedgerSummary {
  live_execution_locked_off: boolean;
  cross_book_sum_forbidden: boolean;
  local_paper: V2LedgerBookBucket;
  manual_imported: V2LedgerBookBucket;
  broker_readonly: V2LedgerBookBucket;
}

export interface V2StrategyHealthSummary {
  validated_count: number;
  total_families: number;
  eliminated_count: number;
  revoked_count: number;
  active_local_jobs: number;
  running_jobs: number;
  queued_offline_jobs: number;
}

export interface V2TodayBriefResponse {
  as_of_utc: string;
  offline_ready: boolean;
  market_regime: V2MarketRegime;
  macro_pulse: V2MacroPulseItem[];
  deltas: V2TodayDeltaItem[];
  ledger_summary: V2LedgerSummary;
  strategy_health: V2StrategyHealthSummary;
}

export interface V2SearchSymbolHit {
  symbol: string;
  name: string;
  name_zh: string;
  market: string;
  sector: string;
  themes: string[];
  price: number | null;
  change_pct: number | null;
  as_of_date?: string | null;
  in_local_store: boolean;
  route: string;
}

export interface V2SearchThemeHit {
  slug: string;
  theme_id: string;
  name_zh: string;
  name_en: string;
  description_zh: string;
  symbols: string[];
  is_discovery_only: boolean;
  discovery_only_notice_zh: string;
  route: string;
}

export interface V2SearchStrategyHit {
  family_id: string;
  code: string;
  name_zh: string;
  name_en: string;
  representative_model: string;
  holding_horizon: string;
  description_zh: string;
  route: string;
}

export interface V2SearchHypothesisHit {
  hypothesis_id: string;
  symbol?: string | null;
  book_type: string;
  title: string;
  status: string;
  created_at_utc?: string | null;
  source_table: string;
  route: string;
}

export interface V2SearchCommandHit {
  command_id: string;
  title: string;
  shortcut: string;
  route: string;
  category: string;
}

export interface V2SearchResponse {
  query: string;
  elapsed_ms: number;
  offline_ready: boolean;
  total_hits: number;
  symbols: V2SearchSymbolHit[];
  themes: V2SearchThemeHit[];
  strategies: V2SearchStrategyHit[];
  hypotheses: V2SearchHypothesisHit[];
  commands: V2SearchCommandHit[];
}

export interface V2MarketDiscoveryFilters {
  market: string;
  theme?: string | null;
  q: string;
}

export interface V2SectorLeaderItem {
  symbol: string;
  change_pct: number | null;
  price: number | null;
}

export interface V2MarketSectorItem {
  sector: string;
  sector_zh: string;
  instrument_count: number;
  priced_count: number;
  avg_change_pct: number | null;
  advancers: number;
  decliners: number;
  unchanged: number;
  leaders: V2SectorLeaderItem[];
  symbols: string[];
}

export interface V2FrontierThemeItem {
  slug: string;
  theme_id: string;
  name_zh: string;
  name_en: string;
  description_zh: string;
  is_discovery_only: boolean;
  discovery_only_notice_zh: string;
  symbols: string[];
  symbol_count: number;
  local_cached_count: number;
  avg_change_pct: number | null;
}

export interface V2DiscoveryStrategySignal {
  family_id: string;
  family_name_zh: string;
  direction: string;
  classification: string;
  rule_summary: string;
  bar_date?: string | null;
}

export interface V2DiscoveryInstrumentItem {
  symbol: string;
  name: string;
  name_zh: string;
  market: string;
  sector: string;
  sector_zh: string;
  themes: string[];
  price: number | null;
  change_pct: number | null;
  volume_ratio: number | null;
  rsi14: number | null;
  atr_pct: number | null;
  regime: V2MarketRegime;
  strategy_signals: V2DiscoveryStrategySignal[];
  sparkline: number[];
  bars_count: number;
  as_of_date?: string | null;
  data_status: string;
}

export interface V2MarketDiscoveryResponse {
  as_of_utc: string;
  offline_ready: boolean;
  filters: V2MarketDiscoveryFilters;
  sectors: V2MarketSectorItem[];
  frontier_themes: V2FrontierThemeItem[];
  instruments: V2DiscoveryInstrumentItem[];
  total_instruments: number;
}

export interface V2ParquetPartitionItem {
  market: string;
  timeframe: string;
  files: number;
  rows: number;
  bytes: number;
  symbols: string[];
  symbol_count: number;
  date_range: Record<string, string | null>;
  missing_day_gaps: Array<Record<string, unknown>>;
  missing_day_gap_count: number;
  missing_days_total: number;
}

export interface V2ParquetStorageSummary {
  engine: string;
  scanned_at_utc?: string | null;
  total_files: number;
  total_rows: number;
  total_bytes: number;
  total_symbols: number;
  archive_files: number;
  archive_bytes: number;
  missing_day_gap_count: number;
  partitions: V2ParquetPartitionItem[];
}

export interface V2SqliteStorageSummary {
  dialect: string;
  db_bytes: number;
  wal_bytes: number;
  shm_bytes: number;
  total_bytes: number;
  journal_mode: string;
  wal_enabled: boolean;
  table_count: number;
  manifest_count: number;
  integrity_status: string;
}

export interface V2ProviderCapabilityCard {
  provider_id: string;
  display_name: string;
  tape_scope: string;
  latency_class?: string | null;
  options_coverage: string;
  orderflow_fidelity: string;
  status: string;
  active_in_tier0?: boolean | null;
  monthly_cost?: string | null;
  cost_note?: string | null;
  protocol_interface?: string | null;
  copyright_class?: string | null;
  ai_training_allowed?: boolean | null;
  redistribution_allowed?: boolean | null;
  exchange_entitlement_required?: boolean | null;
}

export interface V2DataManagerOverviewResponse {
  as_of_utc: string;
  offline_ready: boolean;
  computing: boolean;
  last_success_at: string | null;
  last_error: string | null;
  parquet_storage: V2ParquetStorageSummary | null;
  sqlite_storage: V2SqliteStorageSummary | null;
  tier0_active: V2ProviderCapabilityCard[];
  tier1_prewired: V2ProviderCapabilityCard[];
  provider_contracts: {
    tier0_active: V2ProviderCapabilityCard[];
    tier1_prewired: V2ProviderCapabilityCard[];
    total_providers: number;
  };
}

export interface DataBackfillRequest {
  symbols?: string[];
  market?: string | null;
  timeframe?: string;
  lookback_days?: number;
  offline_mode?: boolean;
  mode?: "incremental" | "gap_repair" | "scan_inventory" | string;
  idempotency_key?: string | null;
}

export interface V2JobPayloadSummary {
  symbols?: string[] | null;
  timeframe?: string | null;
  market?: string | null;
  mode?: string | null;
  offline_mode?: boolean;
}

export interface V2JobRecord {
  job_id: string;
  job_type: string;
  status: string;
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
  result?: unknown;
  result_sha256?: string | null;
  error_code?: string | null;
  error_message?: string | null;
  payload_summary?: V2JobPayloadSummary | null;
}

export interface V2DataBackfillJobResponse extends V2JobRecord {
  reused: boolean;
  offline_mode: boolean;
  network_deferred: boolean;
  symbols: string[];
  timeframe: string;
}

export interface V2JobListResponse {
  items: V2JobRecord[];
  total: number;
  count: number;
  active_count: number;
  queued_count: number;
  queued_offline_count: number;
  running_count: number;
  succeeded_count: number;
  failed_count: number;
  cancelled_count: number;
}

export interface V2JobCancelResponse {
  job_id: string;
  status: string;
  previous_status?: string | null;
  cancelled_at_utc: string;
}

// Strategy Registry / Compare / Validate / Backtest / Mortality
export interface SamplePillar {
  universe: string;
  symbol_count: number;
  timeframe: string;
  date_range: string;
  total_trades_n: number;
  oos_trades_n: number;
  parquet_snapshot_sha256: string;
  pit_grade: "PIT_VERIFIED" | "PARTIAL_SURVIVORSHIP_WARN" | "NON_PIT_EXPLORATORY" | string;
}

export interface CostPillar {
  commission_model: string;
  execution_model_version: string;
  round_trip_cost_1x_pct: number;
  gross_return_pct: number | null;
  net_return_pct: number | null;
  cost_drag_pct: number | null;
  stress_1x_r: number | null;
  stress_2x_r: number | null;
  stress_3x_r: number | null;
  breakeven_cost_mult: number | null;
}

export interface OosPillar {
  is_sharpe: number | null;
  oos_sharpe: number | null;
  oos_decay_pct: number | null;
  oos_decay_ratio: number | null;
  wf_folds_passed: number;
  wf_folds_total: number;
  mc_p95_max_dd_pct: number | null;
  n_trials: number;
  validated: boolean;
}

export interface RegimeCell {
  n: number;
  oos_sharpe: number | null;
  expectancy_r: number | null;
  status: "VALID" | "THROTTLE" | "INSUFFICIENT_EVIDENCE" | string;
}

export interface CompactRegimeCell {
  key: string;
  label_zh: string;
  oos_sharpe: number | null;
  expectancy_r: number | null;
  status: "VALID" | "THROTTLE" | "INSUFFICIENT_EVIDENCE" | string;
}

export interface RegimeAdaptabilityPillar {
  matrix: Record<string, RegimeCell>;
  compact_cells: CompactRegimeCell[];
  best_regime?: string | null;
  failure_regime?: string | null;
}

export interface ForwardPaperPillar {
  forward_days: number;
  forward_trades_n: number;
  forward_net_expectancy_r: number | null;
  live_vs_bt_slippage_drift_bps: number | null;
  retention_verdict: string;
  verdict_reason: string;
}

export interface StrategyComparisonRecord {
  strategy_id: string;
  snapshot_hash: string;
  title: string;
  family: string;
  family_code: string;
  is_core_family: boolean;
  data_tier: string;
  lifecycle_stage: string;
  validation_badge: string;
  evidence_source?: "LIVE_12STAGE_DB" | "BASELINE_ESTIMATE";
  latest_12stage_passed_count?: number | null;
  latest_core_10_passed?: boolean;
  latest_dsr_pct?: number | null;
  latest_pbo?: number | null;
  db_mapped_strategy_ids: string[];
  data_honesty_disclosure: string;
  sample: SamplePillar;
  cost: CostPillar;
  oos: OosPillar;
  regime_adaptability: RegimeAdaptabilityPillar;
  forward_paper: ForwardPaperPillar;
}

export interface ComparisonRegistryResponse {
  schema_version: string;
  core_family_count: number;
  total_strategies: number;
  validated_count: number;
  validated_label: string;
  revoked_count: number;
  execution_model_version: string;
  indicator_manifest_hash: string;
  frozen_thresholds: Record<string, unknown>;
  strategies: StrategyComparisonRecord[];
}

export interface CompareStrategiesResponse {
  strategy_ids: string[];
  strategies: StrategyComparisonRecord[];
  metric_comparisons: Array<{
    pillar: string;
    metric: string;
    label: string;
    higher_is_better: boolean | null;
    values: unknown[];
    winner_index: number | null;
    winner_strategy_id: string | null;
  }>;
  regime_side_by_side: Array<{
    regime: string;
    cells: RegimeCell[];
    winner_index: number | null;
    winner_strategy_id: string | null;
  }>;
  trade_off_notes: string[];
}

export interface V2SpecAuditIssue {
  code: string;
  severity: string;
  field: string;
  message: string;
  expression?: string | null;
}

export interface V2ValidateSpecResponse {
  valid: boolean;
  snapshot_hash?: string | null;
  effective_lifecycle_stage: string;
  formal_eligible: boolean;
  nl_ai_locked_to_draft: boolean;
  compiled_ir?: Record<string, unknown> | null;
  violations: V2SpecAuditIssue[];
  warnings: V2SpecAuditIssue[];
}

export interface V2BacktestRequest {
  symbol: string;
  strategy_id?: string | null;
  spec?: Record<string, unknown> | null;
  interval?: string;
  adjustment?: string;
  source_id?: string | null;
  start?: string | null;
  end?: string | null;
  cutoff_ts?: string | null;
  initial_capital?: number;
  stop_loss_atr_mult?: number | null;
  take_profit_r_mult?: number | null;
  max_holding_bars?: number | null;
  max_bar_volume_pct?: number;
  include_user_imported?: boolean;
}

export interface V2BacktestStressLevel {
  cost_multiplier: number;
  return_pct: number;
  sharpe_ratio: number | null;
  avg_r_multiple: number | null;
  total_fees: number;
  total_slippage: number;
}

export interface V2BacktestResponse {
  schema_version: string;
  strategy_id: string;
  snapshot_hash?: string | null;
  symbol: string;
  market: string;
  interval: string;
  execution_timing: string;
  closed_bars_only: boolean;
  bars_evaluated: number;
  date_range: string;
  parquet_snapshot_sha256: string;
  execution_model_version: string;
  indicator_manifest_hash: string;
  deterministic_hash: string;
  metrics: {
    gross_return_pct: number;
    net_return_pct: number;
    cost_drag_pct: number;
    sharpe_ratio: number | null;
    max_drawdown_pct: number;
    closed_trade_count: number;
    win_rate_pct: number | null;
    avg_r_multiple: number | null;
    total_fees: number;
    total_slippage: number;
  };
  stress_test: {
    "1x": V2BacktestStressLevel;
    "2x": V2BacktestStressLevel;
    "3x": V2BacktestStressLevel;
    breakeven_cost_mult: number | null;
    passes_2x_gate: boolean;
  };
  horizon_summary: Array<{
    horizon_bars: number;
    sample_count: number;
    sample_sufficient: boolean;
    avg_gross_return_pct: number | null;
    avg_net_return_pct: number | null;
    median_net_return_pct: number | null;
    win_rate_pct: number | null;
  }>;
  equity_curve: Array<{
    date: string;
    equity: number;
    benchmark: number;
    drawdown_pct: number;
    position_qty: number;
  }>;
  trades: Array<{
    entry_date: string;
    exit_date: string;
    entry_price: number;
    exit_price: number;
    qty: number;
    net_pnl: number;
    r_multiple: number | null;
    fee: number;
    slippage_cost: number;
    exit_reason: string;
    holding_bars: number;
  }>;
  diagnostics: Record<string, unknown>;
}

export interface MortalityLogResponse {
  schema_version: string;
  total_obituaries: number;
  revoked_count: number;
  retired_count: number;
  eliminated_count: number;
  total_n_trials_preserved: number;
  obituaries: Array<{
    obituary_id: string;
    snapshot_id: string;
    strategy_id: string;
    version_tag: string;
    family: string;
    status: string;
    retention_verdict: string;
    death_cause_codes: string[];
    n_trials_preserved: number;
    oos_expected_vs_forward_actual: Record<string, unknown>;
    attribution_summary_zh: string;
    actionable_lesson_for_kb: string;
    formal_signals_blocked: boolean;
    risk_stop_remains_active: boolean;
    recorded_at_utc: string;
  }>;
}

// Security Research, Hypotheses & AI Privacy
export interface V2ResearchBar {
  date?: string;
  timestamp?: string;
  bar_start_utc?: string;
  bar_end_utc?: string;
  available_at_utc?: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume?: number | null;
  [key: string]: unknown;
}

export interface V2ResearchIndicators {
  indicator_source: string;
  indicator_version: string;
  smoothing_method: string;
  latest: Record<string, number | null>;
  warmup_null_counts: Record<string, number>;
  series: Record<string, Array<number | null>>;
}

export interface V2ResonanceCell {
  timeframe: string;
  available: boolean;
  status: string;
  reason?: string | null;
  bar_count: number;
  bias?: string | null;
  latest_close?: number | null;
  ema20?: number | null;
  rsi14?: number | null;
  atr14?: number | null;
  last_available_at_utc?: string | null;
}

export interface V2ResearchStrategyMatch {
  strategy_id: string;
  name: string;
  matched: boolean;
  signal: number;
  smoothing_method: string;
  conditions_met: string[];
  conditions_missed: string[];
  regime_label?: string | null;
  oos_sample_count: number;
  oos_win_rate_pct: number | null;
  sample_sufficient: boolean;
  evaluated_as_of_utc?: string | null;
}

export interface V2EvidenceRef {
  evidence_id: string;
  category: string;
  source_tier: string;
  source_id: string;
  instrument_id: string;
  symbol: string;
  venue_scope: string;
  available_at_utc?: string | null;
  pit_verified: boolean;
  copyright_class: string;
  ai_training_allowed: boolean;
  metric_key: string;
  value?: unknown;
  unit: string;
  derivation: string;
  local_snapshot_sha256?: string | null;
}

export interface V2OllamaGuardStatus {
  allowed_in_current_mode: boolean;
  runtime_mode: string;
  required_runtime_mode: string;
  allowed_origin: string;
  allowed_paths: string[];
  allow_redirects: boolean;
  fingerprint_endpoint: string;
  fingerprint_verified: boolean;
  last_verified_at_utc?: string | null;
  verified_models: string[];
  zero_egress_badge_active: boolean;
}

export interface V2AiPrivacyStatusResponse {
  ollama_guard: V2OllamaGuardStatus;
  fred_cloud_blocked: boolean;
  macro_compliance_policy: {
    required_copyright_class: string;
    require_ai_training_allowed: boolean;
    fred_blocked_for_cloud_llm: boolean;
    fred_blocked_for_ml: boolean;
  };
  l2_private_execution_default: string;
  egress_audit_ring_capacity: number;
  egress_audit_count: number;
  egress_audit_log: Array<{
    audit_id: string;
    timestamp_utc: string;
    provider: string;
    endpoint: string;
    redaction_count: number;
    redacted_categories: string[];
    scrubbed_preview: string;
  }>;
}

export interface V2SecurityResearchResponse {
  symbol: string;
  market?: string | null;
  currency?: string | null;
  tf: string;
  split: boolean;
  available: boolean;
  unavailable_reason?: string | null;
  replay_mode: boolean;
  replay_cutoff_utc?: string | null;
  paper_order_locked: boolean;
  paper_order_lock_reason?: string | null;
  live_execution_locked_off: boolean;
  bar_count: number;
  bars: V2ResearchBar[];
  indicators: V2ResearchIndicators;
  secondary_tf?: string | null;
  secondary_available?: boolean | null;
  secondary_bars_4h: V2ResearchBar[];
  secondary_indicators?: V2ResearchIndicators | null;
  regime: {
    trend: string;
    volatility: string;
    label: string;
    atr_pct: number | null;
    atr_pct_percentile: number | null;
    bar_count: number;
    as_of_utc?: string | null;
  };
  resonance_matrix: Record<string, V2ResonanceCell>;
  strategy_matches: V2ResearchStrategyMatch[];
  sec_fundamentals: {
    available: boolean;
    pit_verified: boolean;
    pit_status: string;
    source_id?: string | null;
    available_at_utc?: string | null;
    metrics?: Record<string, unknown> | null;
  };
  ai_research: {
    fail_closed: boolean;
    status: string;
    external_search_disabled: boolean;
    non_pit_blocked: boolean;
    fred_cloud_blocked?: boolean | null;
    disclosure_zh?: string | null;
    disclosure_en?: string | null;
    ollama_guard?: V2OllamaGuardStatus | null;
  };
  evidence_refs: V2EvidenceRef[];
  data_quality: {
    active_tier_label: string;
    source_id: string;
    tape_scope: string;
    latency_class: string;
    orderflow_fidelity: string;
    options_coverage: string;
    volume_profile_disclosure: string;
    prewired_tier1_note: string;
    prewired_tier1_slots: V2ProviderCapabilityCard[];
  };
}

export interface V2HypothesisRecord {
  id: string;
  symbol: string;
  direction: string;
  thesis_text: string;
  invalidation_rules: Array<Record<string, unknown>>;
  invalidation_rules_json: string;
  horizon_days: number;
  status: string;
  book_type: string;
  linked_snapshot_id?: string | null;
  linked_opportunity_id?: string | null;
  linked_plan_id?: string | null;
  linked_trade_ids: string[];
  anchor_price: number | null;
  frozen_judgment_hash: string;
  created_at_utc: string;
  check_runs: Array<{
    id: string;
    hypothesis_id: string;
    checked_at_utc?: string | null;
    outcome: string;
    details: Record<string, unknown>;
  }>;
  postmortem?: {
    id: string;
    hypothesis_id: string;
    note_text: string;
    attribution_tag: string;
    updated_at_utc?: string | null;
  } | null;
}

export interface V2HypothesisListResponse {
  count: number;
  allowed_invalidation_rule_types: string[];
  items: V2HypothesisRecord[];
}

export interface CreateHypothesisRequest {
  symbol: string;
  thesis_text: string;
  direction?: "BULL" | "BEAR" | "NEUTRAL" | string;
  book_type?: string;
  horizon_days?: number;
  anchor_price?: number;
  invalidation_rules: Array<Record<string, unknown>>;
  linked_snapshot_id?: string | null;
  linked_opportunity_id?: string | null;
  linked_plan_id?: string | null;
  linked_trade_ids?: string[];
}

export interface SavePostmortemRequest {
  note_text: string;
  attribution_tag?: string;
}

export interface V2HypothesisPostmortemResponse {
  status: string;
  hypothesis_id: string;
  frozen_judgment_hash: string;
  frozen_judgment_preserved: boolean;
  postmortem: {
    id: string;
    hypothesis_id: string;
    note_text: string;
    attribution_tag: string;
    updated_at_utc?: string | null;
  };
}

// 4-Book Portfolio, CSV Import, Allocator & Trade Journal
export interface V2PortfolioBookSummary {
  book_type: string;
  label_zh: string;
  live_execution_locked_off: boolean;
  read_only: boolean;
  accounts_count?: number | null;
  sessions_count?: number | null;
  positions_count: number;
  cash: number;
  cash_by_currency: Record<string, number>;
  holdings_value: number;
  equity: number;
}

export interface V2PortfolioBooksResponse {
  cross_book_aggregation_forbidden: boolean;
  live_execution_locked_off: boolean;
  books: Record<string, V2PortfolioBookSummary>;
}

export interface V2PortfolioBookDetailResponse {
  book_type: string;
  label_zh: string;
  live_execution_locked_off: boolean;
  read_only: boolean;
  accounts: Array<{
    id: number;
    name: string;
    broker: string;
    environment?: string | null;
    access_mode?: string | null;
    status?: string | null;
  }>;
  sessions_count: number;
  cash: number;
  cash_by_currency: Record<string, number>;
  holdings_value: number;
  equity: number;
  positions: Array<{
    account_id?: number | null;
    session_id?: number | null;
    symbol: string;
    quantity: number;
    avg_entry_price: number;
    mark_price: number;
    market_value: number;
    currency: string;
    sector?: string | null;
    strategy_id: string;
    attribution_state: string;
    weight: number;
  }>;
  concentration_threshold: number;
  concentration_warnings: Array<{
    code: string;
    sector: string;
    weight: number;
    threshold: number;
    severity: string;
    message: string;
  }>;
  attribution_state: string;
  attribution_breakdown: Record<string, number>;
}

export interface V2ManualCsvImportResponse {
  book_type: string;
  account_id: number;
  live_execution_locked_off: boolean;
  imported_count: number;
  deduped_count: number;
  total_processed: number;
  errors: Array<{ row: number; message: string }>;
  reconciliation: Record<string, unknown>;
}

export interface AllocatePortfolioRequest {
  method?: "equal_weight" | "inverse_vol" | "risk_parity" | "hrp" | "min_variance" | "cvar_min" | string;
  symbols?: string[];
  returns?: Record<string, number[]> | number[][];
  current_weights?: Record<string, number>;
  min_weight?: number;
  max_weight?: number;
  target_vol?: number | null;
  max_turnover?: number | null;
  notional?: number;
  cost_multiplier?: number;
  prices?: Record<string, number>;
  cvar_beta?: number;
}

export interface V2PortfolioAllocateResponse {
  status: string;
  method: string;
  engine: string;
  weights: Record<string, number>;
  deltas: Record<string, number>;
  current_weights: Record<string, number>;
  cash_weight: number;
  total_allocation?: number | null;
  expected_annual_vol?: number | null;
  expected_cvar_95?: number | null;
  one_way_turnover?: number | null;
  gross_turnover?: number | null;
  buy_turnover?: number | null;
  sell_turnover?: number | null;
  estimated_cost_drag: number;
  estimated_cost_drag_bps: number;
  cost_model: string;
  cost_breakdown: Record<string, Record<string, unknown>>;
  infeasibility_reason?: string | null;
  diagnostics: Record<string, unknown>;
  live_execution_locked_off: boolean;
}

export interface V2TradeJournalNote {
  id: number;
  order_id: number;
  reason_note?: string | null;
  deviation_note?: string | null;
  next_rule_to_test?: string | null;
  tags: string[];
  updated_at_utc?: string | null;
}

export interface V2TradeJournalEntry {
  entry_id: number;
  order_id: number;
  book_type: string;
  symbol: string;
  side: string;
  quantity: number;
  reference_price: number;
  filled_avg_price: number | null;
  fee: number;
  currency: string;
  status: string;
  attribution_tag: string;
  frozen_judgment_hash: string;
  entry_bar_timestamp_utc?: string | null;
  replay_jump_url: string;
  post_trade_note?: V2TradeJournalNote | null;
}

export interface V2PortfolioJournalResponse {
  count: number;
  live_execution_locked_off: boolean;
  entries: V2TradeJournalEntry[];
}

export interface UpdateJournalNoteRequest {
  reason_note?: string | null;
  deviation_note?: string | null;
  next_rule_to_test?: string | null;
  tags?: string[];
}

export interface V2TradeJournalNoteUpdateResponse {
  status: string;
  entry_id: number;
  frozen_judgment_hash: string;
  frozen_judgment_preserved: boolean;
  live_execution_locked_off: boolean;
  post_trade_note?: V2TradeJournalNote | null;
}

// ============================================================================
// A34 WAL-Safe Backup & 5-Invariant Sandbox Restore Dry-Run (v2_restore.py)
// ============================================================================

export interface V2LedgerAuditFinding {
  level: string;
  invariant: string;
  code: string;
  message: string;
  scope?: string | null;
  deployment_id?: unknown | null;
}

export interface V2RestoreGateResult {
  gate: string;
  title: string;
  status: "PASS" | "FAIL" | "SKIPPED" | string;
  code?: string | null;
  message: string;
  details: Record<string, unknown>;
}

export interface V2BackupItem {
  backup_id: string;
  filename: string;
  sha256: string;
  size_bytes: number;
  created_at_utc: string;
  has_sha256_sidecar: boolean;
}

export interface V2BackupCreateRequest {
  label?: string;
}

export interface V2BackupCreateResponse {
  status: string;
  backup_id: string;
  filename: string;
  label: string;
  sha256: string;
  size_bytes: number;
  created_at_utc: string;
  audit_ok: boolean;
  audit_fail_count: number;
  audit_warn_count: number;
  has_sha256_sidecar: boolean;
  live_execution_locked_off: boolean;
}

export interface V2BackupListResponse {
  count: number;
  backups: V2BackupItem[];
  live_execution_locked_off: boolean;
}

export interface V2RestoreDryRunRequest {
  backup_filename?: string | null;
  base64_db_bytes?: string | null;
  expected_sha256?: string | null;
}

export interface V2RestoreDryRunResponse {
  ok: boolean;
  can_hot_swap: boolean;
  failure_code?: string | null;
  failure_message?: string | null;
  source_kind: string;
  candidate_name: string;
  sha256?: string | null;
  expected_sha256?: string | null;
  size_bytes: number;
  schema_version?: number | null;
  detected_tables: string[];
  gates: V2RestoreGateResult[];
  failures: V2LedgerAuditFinding[];
  warnings: V2LedgerAuditFinding[];
  audit_summary: Record<string, unknown>;
  checked_at_utc: string;
  live_db_touched: boolean;
  live_execution_locked_off: boolean;
}

export interface V2RestoreDryRunRejectedDetail {
  code: string;
  message: string;
  report?: V2RestoreDryRunResponse;
}

// ============================================================================
// Polars Causal Factor Lab & Mortality Cascade (v2_quant.py)
// ============================================================================

export interface V2FactorLabRequest {
  symbols?: string[] | null;
  factors?: string[] | null;
  timeframe?: string;
  adjustment?: string;
  primary_horizon?: number;
  horizons?: number[];
  in_sample_ratio?: number;
  mad_sigma?: number;
  survivorship_coverage_ratio?: number | null;
  include_user_imported?: boolean;
  compile_top_draft?: boolean;
}

export interface V2FactorHorizonPoint {
  horizon: number;
  rank_ic: number | null;
  icir: number | null;
  hac_tstat: number | null;
  p_value: number | null;
  n_dates: number;
}

export interface V2FactorQuantileBucket {
  quantile: string;
  mean_forward_return_pct: number | null;
  observation_count: number;
}

export interface V2FactorNetCurvePoint {
  date: string;
  gross_nav: number;
  net_1x_nav: number;
  net_2x_nav: number;
  holdings_count: number;
}

export interface V2FactorLongOnlyCostSummary {
  execution_model_version: string;
  rebalance_horizon: number;
  gross_return_pct: number | null;
  net_1x_return_pct: number | null;
  net_2x_return_pct: number | null;
  cost_drag_1x_pct: number | null;
  cost_drag_2x_pct: number | null;
  avg_turnover_pct: number | null;
  passes_2x_cost_gate: boolean;
  curve: V2FactorNetCurvePoint[];
}

export interface V2FactorOlsNeutralizationSummary {
  fit_split: string;
  is_date_cutoff?: string | null;
  is_observations: number;
  oos_observations: number;
  r2_in_sample: number | null;
  sectors_used: string[];
  size_proxy_beta: number | null;
}

export interface V2FactorEvaluationItem {
  factor_name: string;
  description: string;
  uses_quant_core_indicators: boolean;
  primary_horizon: number;
  rank_ic: number | null;
  icir: number | null;
  hac_tstat: number | null;
  p_value: number | null;
  fdr_q_value: number | null;
  fdr_significant: boolean;
  n_dates: number;
  quantile_monotonicity: number | null;
  quantiles: V2FactorQuantileBucket[];
  decay_curve: V2FactorHorizonPoint[];
  vif: number | null;
  collinearity_blocked: boolean;
  ols_neutralization: V2FactorOlsNeutralizationSummary;
  long_only_net_curve: V2FactorLongOnlyCostSummary;
}

export interface V2FactorDraftSpecSummary {
  factor_name: string;
  lifecycle_stage: string;
  formal_eligible: boolean;
  snapshot_hash?: string | null;
  audit_ok: boolean;
  spec_dict: Record<string, unknown>;
  spec_yaml: string;
}

export interface V2FactorLabResponse {
  schema_version: string;
  engine: string;
  timeframe: string;
  execution_timing: string;
  execution_model_version: string;
  symbols_requested: string[];
  symbols_evaluated: string[];
  missing_symbols: string[];
  panel_rows: number;
  date_range?: string | null;
  mad_sigma: number;
  in_sample_ratio: number;
  survivorship_coverage_ratio: number;
  survivorship_warning: boolean;
  validity_tag: string;
  lookahead_flips: number;
  collinearity_blocked_factors: string[];
  correlation_matrix: Record<string, Record<string, number | null>>;
  factors: V2FactorEvaluationItem[];
  compiled_strategy_draft?: V2FactorDraftSpecSummary | null;
  as_of_utc: string;
}

export interface V2MortalityCascadeRequest {
  strategy_id: string;
  snapshot_id: string;
  reason_codes: string[];
  obituary_summary: string;
  n_trials_before: number;
}

export interface V2MortalityCascadeResponse {
  schema_version: string;
  obituary_id: string;
  strategy_id: string;
  snapshot_id: string;
  lifecycle_stage: string;
  retention_verdict: string;
  reason_codes: string[];
  obituary_summary: string;
  n_trials_before: number;
  n_trials_after: number;
  n_trials_preserved: boolean;
  expired_opportunities_count: number;
  expired_event_ids: string[];
  preserved_risk_stops_count: number;
  formal_signals_blocked: boolean;
  risk_stop_remains_active: boolean;
  scorecard_preserved_readonly: boolean;
  recorded_at_utc: string;
}

// NL-to-L1-DSL Drafter, 2D Parameter Plateau Heatmap & A09 Opportunity Center
export interface V2NlDraftRequest {
  prompt: string;
  symbol?: string | null;
  timeframe?: string | null;
  market?: string | null;
}

export interface V2NlDraftResponse {
  schema_version: string;
  valid: boolean;
  engine: "dsl_ast" | string;
  source_origin: "NL_AI" | string;
  lifecycle_stage: "RESEARCH_DRAFT" | string;
  formal_eligible: boolean;
  nl_ai_locked_to_draft: boolean;
  detected_template: string;
  parsed_parameters: Record<string, unknown>;
  snapshot_hash?: string | null;
  spec_dict?: Record<string, unknown> | null;
  spec_yaml: string;
  compiled_ir?: Record<string, unknown> | null;
  violations: V2SpecAuditIssue[];
  warnings: V2SpecAuditIssue[];
  diagnostics_zh: string[];
}

export interface V2PlateauRequest {
  symbol: string;
  strategy_id: string;
  interval?: string;
  adjustment?: string;
  in_sample_ratio?: number;
  x_param?: string | null;
  y_param?: string | null;
  x_values?: number[] | null;
  y_values?: number[] | null;
  initial_capital?: number;
  cost_multiplier?: number;
  max_bar_volume_pct?: number;
  include_user_imported?: boolean;
}

export interface V2WalkForwardSplitMetrics {
  split: "IS" | "OOS" | string;
  bars_count: number;
  date_range: string;
  net_return_pct: number;
  sharpe_ratio: number | null;
  max_drawdown_pct: number;
  closed_trade_count: number;
  win_rate_pct: number | null;
}

export interface V2PlateauCell {
  row_index: number;
  col_index: number;
  x_param: string;
  x_value: number;
  y_param: string;
  y_value: number;
  is_return_pct: number;
  is_sharpe: number | null;
  oos_return_pct: number;
  oos_sharpe: number | null;
  full_return_pct: number;
  oos_max_drawdown_pct: number;
  oos_trade_count: number;
  oos_positive: boolean;
  is_default_cell: boolean;
}

export interface V2PlateauResponse {
  schema_version: string;
  strategy_id: string;
  symbol: string;
  market: string;
  interval: string;
  execution_timing: string;
  execution_model_version: string;
  indicator_manifest_hash: string;
  bars_evaluated: number;
  in_sample_ratio: number;
  in_sample: V2WalkForwardSplitMetrics;
  out_of_sample: V2WalkForwardSplitMetrics;
  oos_decay_pct: number | null;
  x_param: string;
  x_label_zh: string;
  x_values: number[];
  y_param: string;
  y_label_zh: string;
  y_values: number[];
  grid_rows: number;
  grid_cols: number;
  total_cells: number;
  n_trials_increment: number;
  oos_positive_cells: number;
  plateau_pass_ratio: number;
  plateau_pass_pct: number;
  plateau_verdict: "ROBUST_PLATEAU" | "FRAGILE_PEAK" | "NEGATIVE_OOS" | string;
  matrix: V2PlateauCell[][];
  cells: V2PlateauCell[];
  as_of_utc: string;
}

export type A09OpportunityStage = "TRIGGERED" | "NEAR" | "WATCH" | "PLAN" | "EXECUTED" | "EXPIRED";

export interface V2A09OpportunityItem {
  opportunity_id: string;
  source: "A09_EVENT" | "LIVE_CAUSAL_SCAN" | string;
  symbol: string;
  market: string;
  strategy_id: string;
  strategy_title: string;
  timeframe: string;
  stage: A09OpportunityStage | string;
  channel: string;
  lifecycle_stage: string;
  bar_close_utc: string;
  close_price: number | null;
  atr_14: number | null;
  threshold_price: number | null;
  proximity_state: string;
  atr_distance: number | null;
  signed_gap: number | null;
  unit_basis: string;
  proximity_label_zh: string;
  rule_summary_zh: string;
  entry_price: number | null;
  stop_loss_price: number | null;
  take_profit_price: number | null;
  risk_reward_ratio: number | null;
  expiry_reason?: string | null;
}

export interface V2ScorecardTrackHorizon {
  horizon_label: string;
  sample_count: number;
  sample_sufficient: boolean;
  win_rate_pct: number | null;
  avg_net_return_pct: number | null;
}

export interface V2DualTrackScorecardTrack {
  track_id: "v2_multi_h" | "v1_legacy_12bar" | string;
  label_zh: string;
  read_only: boolean;
  sample_count: number;
  sample_sufficient: boolean;
  min_sample_threshold: number;
  win_rate_pct: number | null;
  avg_net_return_pct: number | null;
  disclosure_zh: string;
  horizons: V2ScorecardTrackHorizon[];
}

export interface V2DualTrackScorecardSummary {
  min_sample_threshold: number;
  v2_multi_h: V2DualTrackScorecardTrack;
  v1_legacy_12bar: V2DualTrackScorecardTrack;
}

export interface V2A09OpportunityListResponse {
  schema_version: string;
  as_of_utc: string;
  timeframe: string;
  total_count: number;
  stage_counts: Record<string, number>;
  scanned_symbols: string[];
  opportunities: V2A09OpportunityItem[];
  scorecard: V2DualTrackScorecardSummary;
}

// 12-Stage Scientific Verification (`/api/v2/strategies/verify-12stage`)
export type V2TwelveStageStatus = "PASS" | "FAIL" | "WARN" | "PENDING";

export interface V2TwelveStageVerifyRequest {
  strategy_id: string;
  mode: "universe" | "single_symbol";
  symbol?: string;
  symbols?: string[] | null;
  interval?: string;
  adjustment?: string;
  initial_capital?: number;
  persist: boolean;
  include_user_imported?: boolean;
}

export interface V2TwelveStageItem {
  stage_num: number;
  key: string;
  name_zh: string;
  status: V2TwelveStageStatus;
  summary_zh: string;
  metrics: Record<string, unknown>;
}

export interface V2TwelveStageSymbolSummary {
  symbol: string;
  bars_count: number;
  dev_return_pct?: number | null;
  oos_return_pct?: number | null;
  oos_2x_return_pct?: number | null;
  oos_trades: number;
}

export interface V2TwelveStageVerifyResponse {
  schema_version: string;
  mode: "universe" | "single_symbol";
  persisted: boolean;
  report_id: number | null;
  strategy_id: string;
  db_strategy_id: string;
  strategy_title: string;
  symbol_or_universe: string;
  symbols_evaluated: string[];
  market: string;
  timeframe: string;
  overall_status: string;
  recommendation: string;
  recommendation_zh: string;
  core_10_passed: boolean;
  passed_stages_count: number;
  total_stages: number;
  cumulative_trials_used: number;
  net_return_pct: number | null;
  is_sharpe: number | null;
  oos_return_pct: number | null;
  oos_sharpe: number | null;
  dsr_pct: number | null;
  pbo: number | null;
  stress_1x_return_pct: number | null;
  stress_2x_return_pct: number | null;
  stress_3x_return_pct: number | null;
  wf_folds_passed: number;
  wf_folds_total: number;
  total_trades_n: number;
  oos_trades_n: number;
  mc_p95_max_dd_pct: number | null;
  execution_model_version: string;
  indicator_manifest_hash: string;
  dataset_sha256: string;
  frozen_thresholds: Record<string, unknown>;
  failure_reasons: string[];
  stages: V2TwelveStageItem[];
  symbol_breakdown: V2TwelveStageSymbolSummary[];
  as_of_utc: string;
}

export interface V2TwelveStageLatestResponse {
  schema_version: string;
  found: boolean;
  strategy_id: string;
  report: V2TwelveStageVerifyResponse | null;
}

// ============================================================================
// Optional 2c / 2.5 GB VPS Plugin Status & Quota Admission (v2_vps.py)
// ============================================================================

export type VpsHeartbeatState =
  | "UNCONFIGURED"
  | "HEALTHY"
  | "STALE"
  | "DEGRADED_MEMORY_PRESSURE"
  | "SYNC_CONFLICT"
  | "AUTH_FAILED"
  | "OFFLINE";

export interface V2VpsQuotaLimits {
  max_symbols: number;
  max_trials: number;
  max_estimated_peak_rss_mb: number;
  min_available_ram_mb: number;
  worker_memory_max_mb: number;
  api_memory_max_mb: number;
  total_ram_mb: number;
  disallowed_job_types: string[];
}

export interface V2VpsStatusResponse {
  state: VpsHeartbeatState | string;
  configured: boolean;
  can_dispatch: boolean;
  dispatch_paused: boolean;
  label_zh: string;
  message: string;
  ui_noise_suppressed: boolean;
  endpoint_configured: boolean;
  available_ram_mb?: number | null;
  rss_mb?: number | null;
  ram_total_mb: number;
  heartbeat_age_seconds?: number | null;
  last_heartbeat_utc?: string | null;
  active_job_id?: string | null;
  queue_depth: number;
  live_execution_locked_off: boolean;
  bidirectional_sqlite_sync_allowed: boolean;
  checked_at_utc: string;
  quota_limits: V2VpsQuotaLimits;
}

export interface V2VpsWorkloadAdmitRequest {
  job_type: string;
  symbol_count: number;
  lookback_years?: number;
  trial_count?: number;
  available_ram_mb?: number | null;
}

export interface V2VpsAdmissionResponse {
  admitted: boolean;
  target: string;
  job_type: string;
  symbol_count: number;
  lookback_years: number;
  trial_count: number;
  estimated_peak_rss_mb: number;
  available_ram_mb?: number | null;
  vps_state: VpsHeartbeatState | string;
  dispatch_paused: boolean;
  live_execution_locked_off: boolean;
  quota_limits: V2VpsQuotaLimits;
}

export interface V2VpsQuotaExceededDetail {
  code: string;
  message: string;
  suggested_target?: string;
  guidance?: string;
  job_type?: string;
  symbol_count?: number;
  lookback_years?: number;
  trial_count?: number;
  estimated_peak_rss_mb?: number;
  available_ram_mb?: number | null;
  vps_state?: string | null;
  reasons?: string[];
  limits?: V2VpsQuotaLimits;
}

// ============================================================================
// Client Transport, Origin Discovery & Offline localStorage Cache Layer
// ============================================================================

export interface ApiResult<T> {
  readonly data: T;
  readonly fromCache: boolean;
  readonly cachedAtUtc?: string;
  readonly staleReason?: string;
}

export class ApiV2Error extends Error {
  readonly status: number;
  readonly code?: string;
  readonly detail?: unknown;

  constructor(message: string, status: number, code?: string, detail?: unknown) {
    super(message);
    this.name = "ApiV2Error";
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

const CACHE_PREFIX = "qp_v2_api_cache:";
let cachedApiOriginPromise: Promise<string> | null = null;
let offlinePreference = false;

export function setOfflineRequestMode(enabled: boolean): void {
  offlinePreference = Boolean(enabled);
}

export function getOfflineRequestMode(): boolean {
  return offlinePreference;
}

export function resetApiOriginCache(): void {
  cachedApiOriginPromise = null;
}

/**
 * Resolves the FastAPI base origin:
 * - In Electron (`app://quantpilot.local`): reads `api_origin` from `window.quantpilotDesktop.getRuntimeInfo()`.
 * - In browser (`http://127.0.0.1:5173`): uses `""` (relative `/api/v2/*` via Vite dev proxy).
 */
export async function resolveApiOrigin(): Promise<string> {
  if (typeof window === "undefined") return "";
  if (cachedApiOriginPromise) return cachedApiOriginPromise;

  cachedApiOriginPromise = (async () => {
    try {
      const bridge = window.quantpilotDesktop;
      if (bridge && typeof bridge.getRuntimeInfo === "function") {
        const info = await bridge.getRuntimeInfo();
        const origin = typeof info?.api_origin === "string" ? info.api_origin.trim().replace(/\/+$/, "") : "";
        if (origin && /^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/i.test(origin)) {
          return origin;
        }
      }
    } catch {
      // Fallback to relative origin
    }
    return "";
  })();

  return cachedApiOriginPromise;
}

interface StoredCacheEnvelope<T> {
  cachedAtUtc: string;
  data: T;
}

function readCachedResponse<T>(cacheKey: string): StoredCacheEnvelope<T> | null {
  if (typeof window === "undefined" || !window.localStorage) return null;
  try {
    const raw = window.localStorage.getItem(`${CACHE_PREFIX}${cacheKey}`);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as StoredCacheEnvelope<T>;
    if (parsed && typeof parsed === "object" && "data" in parsed) {
      return parsed;
    }
  } catch {
    // Ignore corrupt cache entries
  }
  return null;
}

function writeCachedResponse<T>(cacheKey: string, data: T): void {
  if (typeof window === "undefined" || !window.localStorage) return;
  try {
    const envelope: StoredCacheEnvelope<T> = {
      cachedAtUtc: new Date().toISOString(),
      data,
    };
    window.localStorage.setItem(`${CACHE_PREFIX}${cacheKey}`, JSON.stringify(envelope));
  } catch {
    // Storage quota exceeded — ignore gracefully
  }
}

function buildQueryString(params: Record<string, string | number | boolean | null | undefined>): string {
  const qs = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "") continue;
    qs.set(k, String(v));
  }
  const encoded = qs.toString();
  return encoded ? `?${encoded}` : "";
}

async function requestV2<T>(
  path: string,
  options?: {
    method?: "GET" | "POST" | "PATCH" | "PUT" | "DELETE";
    body?: unknown;
    signal?: AbortSignal;
    cacheable?: boolean;
    cacheKey?: string;
    shouldPersist?: (data: T) => boolean;
  },
): Promise<ApiResult<T>> {
  const method = options?.method ?? "GET";
  const cacheable = options?.cacheable ?? method === "GET";
  const cacheKey = options?.cacheKey ?? path;
  const origin = await resolveApiOrigin();
  const url = `${origin}${path}`;

  try {
    const headers: Record<string, string> = {
      Accept: "application/json",
    };
    let serializedBody: string | undefined;
    if (options?.body !== undefined) {
      headers["Content-Type"] = "application/json";
      serializedBody = JSON.stringify(options.body);
    }

    const resp = await fetch(url, {
      method,
      headers,
      body: serializedBody,
      signal: options?.signal,
    });

    const text = await resp.text();
    let parsed: unknown = null;
    if (text) {
      try {
        parsed = JSON.parse(text);
      } catch {
        parsed = text;
      }
    }

    if (!resp.ok) {
      // Transient 5xx / gateway error on GET: degrade to local cache if present
      if (cacheable && resp.status >= 500) {
        const cached = readCachedResponse<T>(cacheKey);
        if (cached) {
          return {
            data: cached.data,
            fromCache: true,
            cachedAtUtc: cached.cachedAtUtc,
            staleReason: `HTTP ${resp.status}`,
          };
        }
      }
      const detailObj =
        parsed && typeof parsed === "object" && "detail" in parsed
          ? (parsed as { detail: unknown }).detail
          : parsed;
      const code =
        detailObj && typeof detailObj === "object" && "code" in detailObj
          ? String((detailObj as { code: unknown }).code)
          : undefined;
      const msg =
        detailObj && typeof detailObj === "object" && "message" in detailObj
          ? String((detailObj as { message: unknown }).message)
          : typeof detailObj === "string"
            ? detailObj
            : `请求失败 (${resp.status})`;
      throw new ApiV2Error(msg, resp.status, code, detailObj);
    }

    const data = parsed as T;
    if (cacheable && options?.shouldPersist?.(data) !== false) {
      writeCachedResponse(cacheKey, data);
    }
    return { data, fromCache: false };
  } catch (err) {
    if (err instanceof ApiV2Error) {
      throw err;
    }
    if (cacheable) {
      const cached = readCachedResponse<T>(cacheKey);
      if (cached) {
        return {
          data: cached.data,
          fromCache: true,
          cachedAtUtc: cached.cachedAtUtc,
          staleReason: offlinePreference ? "OFFLINE_MODE" : "BACKEND_UNREACHABLE",
        };
      }
    }
    const reason = err instanceof Error ? err.message : "网络或本地服务暂不可达";
    throw new ApiV2Error(reason, 0, offlinePreference ? "OFFLINE_NO_CACHE" : "NETWORK_UNREACHABLE");
  }
}

// ============================================================================
// Typed v2 Endpoint Helpers
// ============================================================================

export function fetchTodayBrief(signal?: AbortSignal): Promise<ApiResult<V2TodayBriefResponse>> {
  return requestV2<V2TodayBriefResponse>("/api/v2/today/brief", { signal });
}

export function searchLocal(
  q: string,
  limit = 20,
  signal?: AbortSignal,
): Promise<ApiResult<V2SearchResponse>> {
  const qs = buildQueryString({ q, limit });
  return requestV2<V2SearchResponse>(`/api/v2/search${qs}`, { signal });
}

export function fetchMarketDiscovery(
  params?: { market?: string; theme?: string | null; q?: string },
  signal?: AbortSignal,
): Promise<ApiResult<V2MarketDiscoveryResponse>> {
  const qs = buildQueryString({
    market: params?.market,
    theme: params?.theme,
    q: params?.q,
  });
  return requestV2<V2MarketDiscoveryResponse>(`/api/v2/market/discovery${qs}`, { signal });
}

function completedHealth(data: V2DataHealthSummaryResponse): boolean {
  return !!data?.last_success_at && !data.computing && !data.last_error && !data.stale;
}

export function fetchDataHealth(
  params?: { refresh?: boolean },
  signal?: AbortSignal,
): Promise<ApiResult<V2DataHealthResponse>> {
  const path = "/api/v2/data-health";
  return requestV2<V2DataHealthResponse>(params?.refresh ? path + "?refresh=true" : path, {
    signal,
    cacheKey: path,
    shouldPersist: (data) => completedHealth(data) && Array.isArray(data.datasets),
  });
}

export function fetchDataHealthSummary(signal?: AbortSignal): Promise<ApiResult<V2DataHealthSummaryResponse>> {
  return requestV2<V2DataHealthSummaryResponse>("/api/v2/data-health/summary", {
    signal,
    shouldPersist: completedHealth,
  });
}

export function fetchDataManagerOverview(
  signal?: AbortSignal,
): Promise<ApiResult<V2DataManagerOverviewResponse>> {
  return requestV2<V2DataManagerOverviewResponse>("/api/v2/data-manager/overview", {
    signal,
    shouldPersist: (data) => !data.computing && !data.last_error && !!data.parquet_storage && !!data.sqlite_storage,
  });
}

export function enqueueBackfill(
  body: DataBackfillRequest,
): Promise<ApiResult<V2DataBackfillJobResponse>> {
  return requestV2<V2DataBackfillJobResponse>("/api/v2/data-manager/backfill", {
    method: "POST",
    body: {
      offline_mode: offlinePreference,
      ...body,
    },
    cacheable: false,
  });
}

export function fetchJobs(
  params?: { status?: string; job_type?: string; limit?: number },
  signal?: AbortSignal,
): Promise<ApiResult<V2JobListResponse>> {
  const qs = buildQueryString({
    status: params?.status,
    job_type: params?.job_type,
    limit: params?.limit ?? 50,
  });
  return requestV2<V2JobListResponse>(`/api/v2/jobs${qs}`, { signal });
}

export function cancelJob(id: string): Promise<ApiResult<V2JobCancelResponse>> {
  return requestV2<V2JobCancelResponse>(`/api/v2/jobs/${encodeURIComponent(id)}/cancel`, {
    method: "POST",
    cacheable: false,
  });
}

export function fetchStrategyRegistry(
  signal?: AbortSignal,
): Promise<ApiResult<ComparisonRegistryResponse>> {
  return requestV2<ComparisonRegistryResponse>("/api/v2/strategies/comparison-registry", { signal });
}

export function compareStrategies(
  ids: string[],
): Promise<ApiResult<CompareStrategiesResponse>> {
  return requestV2<CompareStrategiesResponse>("/api/v2/strategies/compare", {
    method: "POST",
    body: { strategy_ids: ids },
    cacheable: false,
  });
}

export function validateStrategySpec(
  spec: string | Record<string, unknown>,
): Promise<ApiResult<V2ValidateSpecResponse>> {
  const payload = typeof spec === "string" ? { raw: spec } : { spec };
  return requestV2<V2ValidateSpecResponse>("/api/v2/strategies/validate-spec", {
    method: "POST",
    body: payload,
    cacheable: false,
  });
}

export function runStrategyBacktest(
  body: V2BacktestRequest,
): Promise<ApiResult<V2BacktestResponse>> {
  return requestV2<V2BacktestResponse>("/api/v2/strategies/backtest", {
    method: "POST",
    body,
    cacheable: false,
  });
}

export function fetchStrategyMortality(
  signal?: AbortSignal,
): Promise<ApiResult<MortalityLogResponse>> {
  return requestV2<MortalityLogResponse>("/api/v2/strategies/mortality", { signal });
}

export function fetchSecurityResearch(
  symbol: string,
  params?: { tf?: string; split?: boolean; replay_cutoff_utc?: string | null },
  signal?: AbortSignal,
): Promise<ApiResult<V2SecurityResearchResponse>> {
  const qs = buildQueryString({
    tf: params?.tf ?? "1d",
    split: params?.split ? "true" : undefined,
    replay_cutoff_utc: params?.replay_cutoff_utc ?? undefined,
  });
  return requestV2<V2SecurityResearchResponse>(
    `/api/v2/research/${encodeURIComponent(symbol.trim().toUpperCase())}${qs}`,
    { signal },
  );
}

export function fetchHypotheses(
  symbol?: string,
  signal?: AbortSignal,
): Promise<ApiResult<V2HypothesisListResponse>> {
  const qs = buildQueryString({ symbol: symbol ? symbol.trim().toUpperCase() : undefined });
  return requestV2<V2HypothesisListResponse>(`/api/v2/hypotheses${qs}`, { signal });
}

export function createHypothesis(
  body: CreateHypothesisRequest,
): Promise<ApiResult<V2HypothesisRecord>> {
  return requestV2<V2HypothesisRecord>("/api/v2/hypotheses", {
    method: "POST",
    body,
    cacheable: false,
  });
}

export function saveHypothesisPostmortem(
  id: string,
  body: SavePostmortemRequest,
): Promise<ApiResult<V2HypothesisPostmortemResponse>> {
  return requestV2<V2HypothesisPostmortemResponse>(
    `/api/v2/hypotheses/${encodeURIComponent(id)}/postmortem`,
    {
      method: "POST",
      body,
      cacheable: false,
    },
  );
}

export function fetchAiPrivacyStatus(
  signal?: AbortSignal,
): Promise<ApiResult<V2AiPrivacyStatusResponse>> {
  return requestV2<V2AiPrivacyStatusResponse>("/api/v2/ai/privacy-status", { signal });
}

export function fetchPortfolioBooks(
  signal?: AbortSignal,
): Promise<ApiResult<V2PortfolioBooksResponse>> {
  return requestV2<V2PortfolioBooksResponse>("/api/v2/portfolio/books", { signal });
}

export function fetchPortfolioBookDetail(
  bookType: string,
  signal?: AbortSignal,
): Promise<ApiResult<V2PortfolioBookDetailResponse>> {
  return requestV2<V2PortfolioBookDetailResponse>(
    `/api/v2/portfolio/books/${encodeURIComponent(bookType)}`,
    { signal },
  );
}

export function importManualCsv(
  csvText: string,
  options?: { currency?: string; account_name?: string; initial_cash?: number },
): Promise<ApiResult<V2ManualCsvImportResponse>> {
  return requestV2<V2ManualCsvImportResponse>("/api/v2/portfolio/books/manual/import-csv", {
    method: "POST",
    body: {
      csv_text: csvText,
      ...options,
    },
    cacheable: false,
  });
}

export function allocatePortfolio(
  body: AllocatePortfolioRequest,
): Promise<ApiResult<V2PortfolioAllocateResponse>> {
  return requestV2<V2PortfolioAllocateResponse>("/api/v2/portfolio/allocate", {
    method: "POST",
    body,
    cacheable: false,
  });
}

export function fetchPortfolioJournal(
  params?: { book_type?: string; symbol?: string; limit?: number },
  signal?: AbortSignal,
): Promise<ApiResult<V2PortfolioJournalResponse>> {
  const qs = buildQueryString({
    book_type: params?.book_type,
    symbol: params?.symbol,
    limit: params?.limit ?? 100,
  });
  return requestV2<V2PortfolioJournalResponse>(`/api/v2/portfolio/journal${qs}`, { signal });
}

export function updateJournalNote(
  id: number | string,
  note: UpdateJournalNoteRequest | string,
): Promise<ApiResult<V2TradeJournalNoteUpdateResponse>> {
  const body = typeof note === "string" ? { reason_note: note } : note;
  return requestV2<V2TradeJournalNoteUpdateResponse>(
    `/api/v2/portfolio/journal/${encodeURIComponent(String(id))}/note`,
    {
      method: "PATCH",
      body,
      cacheable: false,
    },
  );
}

// ============================================================================
// A34 Backup & Restore Dry-Run, Factor Lab, Mortality Cascade & VPS Clients
// ============================================================================

export function fetchPortfolioBackups(
  signal?: AbortSignal,
): Promise<ApiResult<V2BackupListResponse>> {
  return requestV2<V2BackupListResponse>("/api/v2/portfolio/backups", { signal });
}

export function createPortfolioBackup(
  label?: string,
): Promise<ApiResult<V2BackupCreateResponse>> {
  const payload: V2BackupCreateRequest = {
    label: label && label.trim() ? label.trim() : "manual",
  };
  return requestV2<V2BackupCreateResponse>("/api/v2/portfolio/backup/create", {
    method: "POST",
    body: payload,
    cacheable: false,
  });
}

/**
 * Runs the 4-gate A34 sandbox restore dry-run without touching the live DB.
 * On HTTP 422 (e.g. `LEDGER_CONSERVATION_FAILED`, `SHA256_MISMATCH`), throws
 * `ApiV2Error` with `status === 422`, `code === detail.code`, and full
 * structured `detail` (`{ code, message, report }`) intact for UI diagnostics.
 */
export function runRestoreDryRun(
  req: V2RestoreDryRunRequest,
): Promise<ApiResult<V2RestoreDryRunResponse>> {
  return requestV2<V2RestoreDryRunResponse>("/api/v2/portfolio/backup/restore-dry-run", {
    method: "POST",
    body: req,
    cacheable: false,
  });
}

/**
 * Extracts structured HTTP 422 `{ code, message, report }` details from an
 * `ApiV2Error` thrown by `runRestoreDryRun`.
 */
export function extractRestoreDryRunRejection(
  err: unknown,
): V2RestoreDryRunRejectedDetail | null {
  if (!(err instanceof ApiV2Error) || !err.detail || typeof err.detail !== "object") {
    return null;
  }
  const d = err.detail as Record<string, unknown>;
  const code = typeof d.code === "string" ? d.code : err.code || "RESTORE_DRY_RUN_FAILED";
  const message = typeof d.message === "string" ? d.message : err.message;
  const rawReport = d.report;
  const report =
    rawReport && typeof rawReport === "object"
      ? (rawReport as V2RestoreDryRunResponse)
      : undefined;
  return { code, message, report };
}

export function evaluateFactorLab(
  req: V2FactorLabRequest = {},
): Promise<ApiResult<V2FactorLabResponse>> {
  return requestV2<V2FactorLabResponse>("/api/v2/strategies/factor-lab/evaluate", {
    method: "POST",
    body: req,
    cacheable: false,
  });
}

export function retireStrategyMortality(
  req: V2MortalityCascadeRequest,
): Promise<ApiResult<V2MortalityCascadeResponse>> {
  return requestV2<V2MortalityCascadeResponse>("/api/v2/strategies/mortality/retire", {
    method: "POST",
    body: req,
    cacheable: false,
  });
}

export function draftStrategyFromNl(
  req: V2NlDraftRequest,
): Promise<ApiResult<V2NlDraftResponse>> {
  return requestV2<V2NlDraftResponse>("/api/v2/strategies/nl-draft", {
    method: "POST",
    body: req,
    cacheable: false,
  });
}

export function runStrategyPlateau(
  req: V2PlateauRequest,
): Promise<ApiResult<V2PlateauResponse>> {
  return requestV2<V2PlateauResponse>("/api/v2/strategies/plateau", {
    method: "POST",
    body: req,
    cacheable: false,
  });
}

export function runTwelveStageVerification(
  req: V2TwelveStageVerifyRequest,
): Promise<ApiResult<V2TwelveStageVerifyResponse>> {
  return requestV2<V2TwelveStageVerifyResponse>("/api/v2/strategies/verify-12stage", {
    method: "POST",
    body: req,
    cacheable: false,
  });
}

export function fetchLatestTwelveStageReport(
  strategyId: string,
  signal?: AbortSignal,
): Promise<ApiResult<V2TwelveStageLatestResponse>> {
  const qs = buildQueryString({ strategy_id: strategyId.trim() });
  return requestV2<V2TwelveStageLatestResponse>(
    `/api/v2/strategies/verify-12stage/latest${qs}`,
    { signal },
  );
}

export function fetchA09Opportunities(
  params?: { stage?: string | null; timeframe?: string; symbols?: string; limit?: number },
  signal?: AbortSignal,
): Promise<ApiResult<V2A09OpportunityListResponse>> {
  const qs = buildQueryString({
    stage: params?.stage && params.stage !== "ALL" ? params.stage : undefined,
    timeframe: params?.timeframe ?? "1d",
    symbols: params?.symbols,
    limit: params?.limit ?? 60,
  });
  return requestV2<V2A09OpportunityListResponse>(`/api/v2/strategies/signals/a09${qs}`, { signal });
}

export function fetchVpsStatus(
  signal?: AbortSignal,
): Promise<ApiResult<V2VpsStatusResponse>> {
  return requestV2<V2VpsStatusResponse>("/api/v2/vps/status", { signal });
}

/**
 * Checks whether a remote workload fits the optional 2c / 2.5 GB VPS quota.
 * On HTTP 422 (`WORKLOAD_EXCEEDS_VPS_QUOTA`), throws `ApiV2Error` preserving
 * `status === 422`, `code`, and full structured quota detail in `err.detail`.
 */
export function admitVpsWorkload(
  req: V2VpsWorkloadAdmitRequest,
): Promise<ApiResult<V2VpsAdmissionResponse>> {
  return requestV2<V2VpsAdmissionResponse>("/api/v2/vps/workload/admit", {
    method: "POST",
    body: req,
    cacheable: false,
  });
}

/**
 * Extracts structured HTTP 422 `WORKLOAD_EXCEEDS_VPS_QUOTA` detail from an
 * `ApiV2Error` thrown by `admitVpsWorkload`.
 */
export function extractVpsQuotaRejection(err: unknown): V2VpsQuotaExceededDetail | null {
  if (!(err instanceof ApiV2Error) || !err.detail || typeof err.detail !== "object") {
    return null;
  }
  const d = err.detail as Record<string, unknown>;
  const code = typeof d.code === "string" ? d.code : err.code || "WORKLOAD_EXCEEDS_VPS_QUOTA";
  const message = typeof d.message === "string" ? d.message : err.message;
  return {
    code,
    message,
    suggested_target: typeof d.suggested_target === "string" ? d.suggested_target : undefined,
    guidance: typeof d.guidance === "string" ? d.guidance : undefined,
    job_type: typeof d.job_type === "string" ? d.job_type : undefined,
    symbol_count: typeof d.symbol_count === "number" ? d.symbol_count : undefined,
    lookback_years: typeof d.lookback_years === "number" ? d.lookback_years : undefined,
    trial_count: typeof d.trial_count === "number" ? d.trial_count : undefined,
    estimated_peak_rss_mb:
      typeof d.estimated_peak_rss_mb === "number" ? d.estimated_peak_rss_mb : undefined,
    available_ram_mb:
      typeof d.available_ram_mb === "number" || d.available_ram_mb === null
        ? (d.available_ram_mb as number | null)
        : undefined,
    vps_state:
      typeof d.vps_state === "string" || d.vps_state === null
        ? (d.vps_state as string | null)
        : undefined,
    reasons: Array.isArray(d.reasons)
      ? d.reasons.filter((item): item is string => typeof item === "string")
      : undefined,
    limits:
      d.limits && typeof d.limits === "object" ? (d.limits as V2VpsQuotaLimits) : undefined,
  };
}
