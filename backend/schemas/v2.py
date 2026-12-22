"""Authoritative OpenAPI 3.1 response schemas for QuantPilot AI 2.0 (`/api/v2/*`).

All response models inherit from `schemas.common.FlexibleSchema` (`extra="allow"`,
`from_attributes=True`, `populate_by_name=True`, recursive NumPy scalar coercion)
so every endpoint publishes concrete typed JSON Schema properties while never
stripping forward-compatible dynamic keys at runtime.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Literal, Optional

from pydantic import Field

from schemas.common import FlexibleSchema


# =============================================================================
# 1. Workbench, Search, Market Discovery, Data Manager & Local Jobs (`/api/v2`)
# =============================================================================


class V2MarketRegime(FlexibleSchema):
    code: str
    trend: str
    volatility: str
    label_zh: str
    benchmark_symbol: Optional[str] = None
    as_of_date: Optional[str] = None
    bars_used: int = 0
    evidence: Dict[str, Any] = Field(default_factory=dict)


class V2MacroPulseItem(FlexibleSchema):
    key: str
    symbol: str
    label: str
    label_zh: str
    value: Optional[float] = None
    change_pct: Optional[float] = None
    sparkline: List[float] = Field(default_factory=list)
    source: str
    status: str
    as_of_date: Optional[str] = None
    is_live: bool = False


class V2TodayDeltaItem(FlexibleSchema):
    id: str
    priority: str
    category: str
    symbol: Optional[str] = None
    title: str
    summary: str
    target_workspace: str
    read: bool = False
    as_of_date: Optional[str] = None


class V2LedgerBookBucket(FlexibleSchema):
    book_type: str
    account_count: int = 0
    total_equity: Optional[float] = None
    available_cash: Optional[float] = None
    holdings_value: Optional[float] = None
    unrealized_pnl: Optional[float] = None
    currency: str = "USD"
    status: str = "EMPTY"
    live_execution_locked_off: bool = True


class V2LedgerSummary(FlexibleSchema):
    live_execution_locked_off: bool = True
    cross_book_sum_forbidden: bool = True
    local_paper: V2LedgerBookBucket
    manual_imported: V2LedgerBookBucket
    broker_readonly: V2LedgerBookBucket


class V2StrategyHealthSummary(FlexibleSchema):
    validated_count: int = 0
    total_families: int = 6
    eliminated_count: int = 0
    revoked_count: int = 0
    active_local_jobs: int = 0
    running_jobs: int = 0
    queued_offline_jobs: int = 0


class V2TodayBriefResponse(FlexibleSchema):
    as_of_utc: str
    offline_ready: bool = True
    market_regime: V2MarketRegime
    macro_pulse: List[V2MacroPulseItem] = Field(default_factory=list)
    deltas: List[V2TodayDeltaItem] = Field(default_factory=list)
    ledger_summary: V2LedgerSummary
    strategy_health: V2StrategyHealthSummary


class V2SearchSymbolHit(FlexibleSchema):
    symbol: str
    name: str
    name_zh: str
    market: str
    sector: str
    themes: List[str] = Field(default_factory=list)
    price: Optional[float] = None
    change_pct: Optional[float] = None
    as_of_date: Optional[str] = None
    in_local_store: bool = False
    route: str


class V2SearchThemeHit(FlexibleSchema):
    slug: str
    theme_id: str
    name_zh: str
    name_en: str
    description_zh: str
    symbols: List[str] = Field(default_factory=list)
    is_discovery_only: bool = True
    discovery_only_notice_zh: str
    route: str


class V2SearchStrategyHit(FlexibleSchema):
    family_id: str
    code: str
    name_zh: str
    name_en: str
    representative_model: str
    holding_horizon: str
    description_zh: str
    route: str


class V2SearchHypothesisHit(FlexibleSchema):
    hypothesis_id: str
    symbol: Optional[str] = None
    book_type: str = "RESEARCH_ONLY"
    title: str
    status: str
    created_at_utc: Optional[str] = None
    source_table: str
    route: str


class V2SearchCommandHit(FlexibleSchema):
    command_id: str
    title: str
    shortcut: str
    route: str
    category: str


class V2SearchResponse(FlexibleSchema):
    query: str
    elapsed_ms: float
    offline_ready: bool = True
    total_hits: int = 0
    symbols: List[V2SearchSymbolHit] = Field(default_factory=list)
    themes: List[V2SearchThemeHit] = Field(default_factory=list)
    strategies: List[V2SearchStrategyHit] = Field(default_factory=list)
    hypotheses: List[V2SearchHypothesisHit] = Field(default_factory=list)
    commands: List[V2SearchCommandHit] = Field(default_factory=list)


class V2MarketDiscoveryFilters(FlexibleSchema):
    market: str = "ALL"
    theme: Optional[str] = None
    q: str = ""


class V2SectorLeaderItem(FlexibleSchema):
    symbol: str
    change_pct: Optional[float] = None
    price: Optional[float] = None


class V2MarketSectorItem(FlexibleSchema):
    sector: str
    sector_zh: str
    instrument_count: int = 0
    priced_count: int = 0
    avg_change_pct: Optional[float] = None
    advancers: int = 0
    decliners: int = 0
    unchanged: int = 0
    leaders: List[V2SectorLeaderItem] = Field(default_factory=list)
    symbols: List[str] = Field(default_factory=list)


class V2FrontierThemeItem(FlexibleSchema):
    slug: str
    theme_id: str
    name_zh: str
    name_en: str
    description_zh: str
    is_discovery_only: bool = True
    discovery_only_notice_zh: str
    symbols: List[str] = Field(default_factory=list)
    symbol_count: int = 0
    local_cached_count: int = 0
    avg_change_pct: Optional[float] = None


class V2DiscoveryStrategySignal(FlexibleSchema):
    family_id: str
    family_name_zh: str
    direction: str
    classification: str
    rule_summary: str
    bar_date: Optional[str] = None


class V2DiscoveryInstrumentItem(FlexibleSchema):
    symbol: str
    name: str
    name_zh: str
    market: str
    sector: str
    sector_zh: str
    themes: List[str] = Field(default_factory=list)
    price: Optional[float] = None
    change_pct: Optional[float] = None
    volume_ratio: Optional[float] = None
    rsi14: Optional[float] = None
    atr_pct: Optional[float] = None
    regime: V2MarketRegime
    strategy_signals: List[V2DiscoveryStrategySignal] = Field(default_factory=list)
    sparkline: List[float] = Field(default_factory=list)
    bars_count: int = 0
    as_of_date: Optional[str] = None
    data_status: str


class V2MarketDiscoveryResponse(FlexibleSchema):
    as_of_utc: str
    offline_ready: bool = True
    filters: V2MarketDiscoveryFilters
    sectors: List[V2MarketSectorItem] = Field(default_factory=list)
    frontier_themes: List[V2FrontierThemeItem] = Field(default_factory=list)
    instruments: List[V2DiscoveryInstrumentItem] = Field(default_factory=list)
    total_instruments: int = 0


class V2ParquetPartitionItem(FlexibleSchema):
    market: str
    timeframe: str
    files: int = 0
    rows: int = 0
    bytes: int = 0
    symbols: List[str] = Field(default_factory=list)
    symbol_count: int = 0
    date_range: Dict[str, Optional[str]] = Field(default_factory=dict)
    missing_day_gaps: List[Dict[str, Any]] = Field(default_factory=list)
    missing_day_gap_count: int = 0
    missing_days_total: int = 0


class V2ParquetStorageSummary(FlexibleSchema):
    engine: str = "polars"
    scanned_at_utc: Optional[str] = None
    total_files: int = 0
    total_rows: int = 0
    total_bytes: int = 0
    total_symbols: int = 0
    archive_files: int = 0
    archive_bytes: int = 0
    missing_day_gap_count: int = 0
    partitions: List[V2ParquetPartitionItem] = Field(default_factory=list)


class V2SqliteStorageSummary(FlexibleSchema):
    dialect: str
    db_bytes: int = 0
    wal_bytes: int = 0
    shm_bytes: int = 0
    total_bytes: int = 0
    journal_mode: str = "unknown"
    wal_enabled: bool = False
    table_count: int = 0
    manifest_count: int = 0
    integrity_status: str = "UNKNOWN"


class V2ProviderCapabilityCard(FlexibleSchema):
    provider_id: str
    display_name: str
    tape_scope: str
    latency_class: Optional[str] = None
    options_coverage: str
    orderflow_fidelity: str
    status: str
    active_in_tier0: Optional[bool] = None
    monthly_cost: Optional[str] = None
    cost_note: Optional[str] = None
    protocol_interface: Optional[str] = None
    copyright_class: Optional[str] = None
    ai_training_allowed: Optional[bool] = None
    redistribution_allowed: Optional[bool] = None
    exchange_entitlement_required: Optional[bool] = None


class V2ProviderContractsBundle(FlexibleSchema):
    tier0_active: List[V2ProviderCapabilityCard] = Field(default_factory=list)
    tier1_prewired: List[V2ProviderCapabilityCard] = Field(default_factory=list)
    total_providers: int = 0


class V2DataManagerOverviewResponse(FlexibleSchema):
    as_of_utc: str
    offline_ready: bool = True
    computing: bool
    last_success_at: Optional[str]
    last_error: Optional[str]
    parquet_storage: Optional[V2ParquetStorageSummary]
    sqlite_storage: Optional[V2SqliteStorageSummary]
    tier0_active: List[V2ProviderCapabilityCard] = Field(default_factory=list)
    tier1_prewired: List[V2ProviderCapabilityCard] = Field(default_factory=list)
    provider_contracts: V2ProviderContractsBundle


class V2DatasetHealth(FlexibleSchema):
    dataset_id: str
    label_zh: str
    semantics: Literal["trade_date", "report_period"]
    status: Literal["ok", "stale", "missing", "computing", "error"]
    as_of: date | None
    expected_as_of: date | None
    lag_units: int | None = Field(ge=0, description="Trading sessions or reporting quarters behind the benchmark.")
    symbol_count: int | None = Field(ge=0)
    row_count: int | None = Field(ge=0)
    reason_zh: str


class V2DataHealthJobSummary(FlexibleSchema):
    job_type: str
    status: str
    created_at_utc: str
    progress_done: int
    progress_total: int


class V2DataHealthSummaryResponse(FlexibleSchema):
    overall_status: Literal["ok", "degraded", "missing", "computing"]
    summary_zh: str
    survivorship_coverage_ratio: float | None = Field(ge=0, le=1)
    survivorship_warning: bool
    validity_tag: Literal["EXPLORATORY_SURVIVORSHIP_BIASED", "PIT_SURVIVORSHIP_VERIFIED"]
    computing: bool
    stale: bool = Field(description="Snapshot freshness, independent of individual dataset lags.")
    last_success_at: str | None
    last_error: str | None
    recent_job_summary: V2DataHealthJobSummary | None


class V2DataHealthResponse(V2DataHealthSummaryResponse):
    datasets: List[V2DatasetHealth]


class V2JobPayloadSummary(FlexibleSchema):
    symbols: Optional[List[str]] = None
    timeframe: Optional[str] = None
    market: Optional[str] = None
    mode: Optional[str] = None
    offline_mode: bool = False


class V2JobRecord(FlexibleSchema):
    job_id: str
    job_type: str
    status: str
    stage: str
    progress_done: int = 0
    progress_total: int = 0
    frozen_input_sha256: str
    created_at_utc: str
    idempotency_key: Optional[str] = None
    validation_verdict: Optional[str] = None
    started_at_utc: Optional[str] = None
    finished_at_utc: Optional[str] = None
    cancelled_at_utc: Optional[str] = None
    result: Optional[Any] = None
    result_sha256: Optional[str] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    payload_summary: Optional[V2JobPayloadSummary] = None


class V2DataBackfillJobResponse(V2JobRecord):
    reused: bool = False
    offline_mode: bool = False
    network_deferred: bool = False
    symbols: List[str] = Field(default_factory=list)
    timeframe: str = "1d"


class V2JobListResponse(FlexibleSchema):
    items: List[V2JobRecord] = Field(default_factory=list)
    total: int = 0
    count: int = 0
    active_count: int = 0
    queued_count: int = 0
    queued_offline_count: int = 0
    running_count: int = 0
    succeeded_count: int = 0
    failed_count: int = 0
    cancelled_count: int = 0


class V2JobCancelResponse(FlexibleSchema):
    job_id: str
    status: str
    previous_status: Optional[str] = None
    cancelled_at_utc: str


# =============================================================================
# 2. Strategy Spec Validator & Causal Backtest (`/api/v2/strategies`)
# =============================================================================


class V2SpecAuditIssue(FlexibleSchema):
    code: str
    severity: str = "ERROR"
    field: str
    message: str
    expression: Optional[str] = None


class V2CompiledStrategyIR(FlexibleSchema):
    id: str
    version: str
    title: str
    family: str
    market: str
    timeframe: str
    direction: str
    engine: str
    source_origin: str
    effective_lifecycle_stage: str
    formal_eligible: bool
    execution_timing: str
    cost_profile: str
    stress_multiplier: float
    indicator_aliases: List[str] = Field(default_factory=list)
    inferred_units: Dict[str, str] = Field(default_factory=dict)
    hard_gates: List[str] = Field(default_factory=list)
    entry_expressions: List[str] = Field(default_factory=list)
    exit_expressions: List[str] = Field(default_factory=list)
    entry_ast_node_count: int = 0
    exit_ast_node_count: int = 0
    optimizable_param_count: int = 0
    indicator_manifest_hash: str
    execution_model_version: str


class V2ValidateSpecResponse(FlexibleSchema):
    valid: bool
    snapshot_hash: Optional[str] = None
    effective_lifecycle_stage: str
    formal_eligible: bool
    nl_ai_locked_to_draft: bool = False
    compiled_ir: Optional[V2CompiledStrategyIR] = None
    violations: List[V2SpecAuditIssue] = Field(default_factory=list)
    warnings: List[V2SpecAuditIssue] = Field(default_factory=list)


class V2BacktestMetrics(FlexibleSchema):
    gross_return_pct: float
    net_return_pct: float
    cost_drag_pct: float
    sharpe_ratio: Optional[float] = None
    max_drawdown_pct: float
    closed_trade_count: int
    win_rate_pct: Optional[float] = None
    avg_r_multiple: Optional[float] = None
    total_fees: float
    total_slippage: float


class V2BacktestStressLevel(FlexibleSchema):
    cost_multiplier: float
    return_pct: float
    sharpe_ratio: Optional[float] = None
    avg_r_multiple: Optional[float] = None
    total_fees: float
    total_slippage: float


class V2BacktestStressTest(FlexibleSchema):
    stress_1x: V2BacktestStressLevel = Field(alias="1x")
    stress_2x: V2BacktestStressLevel = Field(alias="2x")
    stress_3x: V2BacktestStressLevel = Field(alias="3x")
    breakeven_cost_mult: Optional[float] = None
    passes_2x_gate: bool = False


class V2BacktestHorizonRow(FlexibleSchema):
    horizon_bars: int
    sample_count: int
    sample_sufficient: bool
    avg_gross_return_pct: Optional[float] = None
    avg_net_return_pct: Optional[float] = None
    median_net_return_pct: Optional[float] = None
    win_rate_pct: Optional[float] = None


class V2BacktestEquityPoint(FlexibleSchema):
    date: str
    equity: float
    benchmark: float
    drawdown_pct: float
    position_qty: float


class V2BacktestTradeRecord(FlexibleSchema):
    entry_date: str
    exit_date: str
    entry_price: float
    exit_price: float
    qty: float
    net_pnl: float
    r_multiple: Optional[float] = None
    fee: float
    slippage_cost: float
    exit_reason: str
    holding_bars: int


class V2BacktestResponse(FlexibleSchema):
    schema_version: str = "quantpilot.backtest_result/v2"
    strategy_id: str
    snapshot_hash: Optional[str] = None
    symbol: str
    market: str
    interval: str
    execution_timing: str = "NEXT_OPEN"
    closed_bars_only: bool = True
    bars_evaluated: int
    date_range: str
    parquet_snapshot_sha256: str
    execution_model_version: str
    indicator_manifest_hash: str
    deterministic_hash: str
    metrics: V2BacktestMetrics
    stress_test: V2BacktestStressTest
    horizon_summary: List[V2BacktestHorizonRow] = Field(default_factory=list)
    equity_curve: List[V2BacktestEquityPoint] = Field(default_factory=list)
    trades: List[V2BacktestTradeRecord] = Field(default_factory=list)
    diagnostics: Dict[str, Any] = Field(default_factory=dict)


# =============================================================================
# 3. Security Research Terminal, Hypothesis Ledger & AI Privacy (`/api/v2`)
# =============================================================================


class V2OllamaGuardStatus(FlexibleSchema):
    allowed_in_current_mode: bool
    runtime_mode: str
    required_runtime_mode: str
    allowed_origin: str
    allowed_paths: List[str] = Field(default_factory=list)
    allow_redirects: bool = False
    fingerprint_endpoint: str
    fingerprint_verified: bool = False
    last_verified_at_utc: Optional[str] = None
    verified_models: List[str] = Field(default_factory=list)
    zero_egress_badge_active: bool = False


class V2MacroCompliancePolicy(FlexibleSchema):
    required_copyright_class: str
    require_ai_training_allowed: bool
    fred_blocked_for_cloud_llm: bool
    fred_blocked_for_ml: bool


class V2EgressAuditEntry(FlexibleSchema):
    audit_id: str
    timestamp_utc: str
    provider: str
    endpoint: str
    redaction_count: int = 0
    redacted_categories: List[str] = Field(default_factory=list)
    scrubbed_preview: str


class V2AiPrivacyStatusResponse(FlexibleSchema):
    ollama_guard: V2OllamaGuardStatus
    fred_cloud_blocked: bool = True
    macro_compliance_policy: V2MacroCompliancePolicy
    l2_private_execution_default: str = "DENY"
    egress_audit_ring_capacity: int = 10
    egress_audit_count: int = 0
    egress_audit_log: List[V2EgressAuditEntry] = Field(default_factory=list)


class V2ResearchIndicators(FlexibleSchema):
    indicator_source: str = "quant_core.indicators"
    indicator_version: str
    smoothing_method: str = "wilder"
    latest: Dict[str, Optional[float]] = Field(default_factory=dict)
    warmup_null_counts: Dict[str, int] = Field(default_factory=dict)
    series: Dict[str, List[Optional[float]]] = Field(default_factory=dict)


class V2ResearchRegime(FlexibleSchema):
    trend: str
    volatility: str
    label: str
    atr_pct: Optional[float] = None
    atr_pct_percentile: Optional[float] = None
    bar_count: int = 0
    as_of_utc: Optional[str] = None


class V2ResonanceCell(FlexibleSchema):
    timeframe: str
    available: bool = False
    status: str
    reason: Optional[str] = None
    bar_count: int = 0
    bias: Optional[str] = None
    latest_close: Optional[float] = None
    ema20: Optional[float] = None
    rsi14: Optional[float] = None
    atr14: Optional[float] = None
    last_available_at_utc: Optional[str] = None


class V2ResearchStrategyMatch(FlexibleSchema):
    strategy_id: str
    name: str
    matched: bool
    signal: int
    smoothing_method: str
    conditions_met: List[str] = Field(default_factory=list)
    conditions_missed: List[str] = Field(default_factory=list)
    regime_label: Optional[str] = None
    oos_sample_count: int = 0
    oos_win_rate_pct: Optional[float] = None
    sample_sufficient: bool = False
    evaluated_as_of_utc: Optional[str] = None


class V2SecFundamentalsSummary(FlexibleSchema):
    available: bool = False
    pit_verified: bool = False
    pit_status: str
    source_id: Optional[str] = None
    available_at_utc: Optional[str] = None
    metrics: Optional[Dict[str, Any]] = None


class V2ResearchAiStatus(FlexibleSchema):
    fail_closed: bool = False
    status: str
    external_search_disabled: bool = False
    non_pit_blocked: bool = False
    fred_cloud_blocked: Optional[bool] = None
    disclosure_zh: Optional[str] = None
    disclosure_en: Optional[str] = None
    ollama_guard: Optional[V2OllamaGuardStatus] = None


class V2EvidenceRef(FlexibleSchema):
    evidence_id: str
    category: str
    source_tier: str
    source_id: str
    instrument_id: str
    symbol: str
    venue_scope: str
    available_at_utc: Optional[str] = None
    pit_verified: bool = False
    copyright_class: str
    ai_training_allowed: bool = False
    metric_key: str
    value: Optional[Any] = None
    unit: str
    derivation: str
    local_snapshot_sha256: Optional[str] = None


class V2PrewiredTier1Slot(FlexibleSchema):
    provider_id: str
    display_name: str
    tape_scope: str
    options_coverage: str
    orderflow_fidelity: str
    status: str
    protocol_interface: str
    cost_note: str


class V2ResearchDataQuality(FlexibleSchema):
    active_tier_label: str
    source_id: str
    tape_scope: str
    latency_class: str
    orderflow_fidelity: str
    options_coverage: str
    volume_profile_disclosure: str
    prewired_tier1_note: str
    prewired_tier1_slots: List[V2PrewiredTier1Slot] = Field(default_factory=list)


class V2SecurityResearchResponse(FlexibleSchema):
    symbol: str
    market: Optional[str] = None
    currency: Optional[str] = None
    tf: str
    split: bool = False
    available: bool = False
    unavailable_reason: Optional[str] = None
    replay_mode: bool = False
    replay_cutoff_utc: Optional[str] = None
    paper_order_locked: bool = False
    paper_order_lock_reason: Optional[str] = None
    live_execution_locked_off: bool = True
    bar_count: int = 0
    bars: List[Dict[str, Any]] = Field(default_factory=list)
    indicators: V2ResearchIndicators
    secondary_tf: Optional[str] = None
    secondary_available: Optional[bool] = None
    secondary_bars_4h: List[Dict[str, Any]] = Field(default_factory=list)
    secondary_indicators: Optional[V2ResearchIndicators] = None
    regime: V2ResearchRegime
    resonance_matrix: Dict[str, V2ResonanceCell] = Field(default_factory=dict)
    strategy_matches: List[V2ResearchStrategyMatch] = Field(default_factory=list)
    sec_fundamentals: V2SecFundamentalsSummary
    ai_research: V2ResearchAiStatus
    evidence_refs: List[V2EvidenceRef] = Field(default_factory=list)
    data_quality: V2ResearchDataQuality


class V2HypothesisCheckRun(FlexibleSchema):
    id: str
    hypothesis_id: str
    checked_at_utc: Optional[str] = None
    outcome: str
    details: Dict[str, Any] = Field(default_factory=dict)


class V2HypothesisPostmortem(FlexibleSchema):
    id: str
    hypothesis_id: str
    note_text: str
    attribution_tag: str
    updated_at_utc: Optional[str] = None


class V2HypothesisRecord(FlexibleSchema):
    id: str
    symbol: str
    direction: str
    thesis_text: str
    invalidation_rules: List[Dict[str, Any]] = Field(default_factory=list)
    invalidation_rules_json: str
    horizon_days: int
    status: str
    book_type: str
    linked_snapshot_id: Optional[str] = None
    linked_opportunity_id: Optional[str] = None
    linked_plan_id: Optional[str] = None
    linked_trade_ids: List[str] = Field(default_factory=list)
    anchor_price: Optional[float] = None
    frozen_judgment_hash: str
    created_at_utc: str
    check_runs: List[V2HypothesisCheckRun] = Field(default_factory=list)
    postmortem: Optional[V2HypothesisPostmortem] = None


class V2HypothesisListResponse(FlexibleSchema):
    count: int = 0
    allowed_invalidation_rule_types: List[str] = Field(default_factory=list)
    items: List[V2HypothesisRecord] = Field(default_factory=list)


class V2HypothesisPostmortemResponse(FlexibleSchema):
    status: str
    hypothesis_id: str
    frozen_judgment_hash: str
    frozen_judgment_preserved: bool
    postmortem: V2HypothesisPostmortem


# =============================================================================
# 4. 4-Book Portfolio, CSV Import, Optimizer Allocation & Journal (`/api/v2/portfolio`)
# =============================================================================


class V2PortfolioBookSummary(FlexibleSchema):
    book_type: str
    label_zh: str
    live_execution_locked_off: bool = True
    read_only: bool = False
    accounts_count: Optional[int] = None
    sessions_count: Optional[int] = None
    positions_count: int = 0
    cash: float = 0.0
    cash_by_currency: Dict[str, float] = Field(default_factory=dict)
    holdings_value: float = 0.0
    equity: float = 0.0


class V2PortfolioBooksResponse(FlexibleSchema):
    cross_book_aggregation_forbidden: bool = True
    live_execution_locked_off: bool = True
    books: Dict[str, V2PortfolioBookSummary] = Field(default_factory=dict)


class V2PortfolioAccountMeta(FlexibleSchema):
    id: int
    name: str
    broker: str
    environment: Optional[str] = None
    access_mode: Optional[str] = None
    status: Optional[str] = None


class V2PortfolioPositionItem(FlexibleSchema):
    account_id: Optional[int] = None
    session_id: Optional[int] = None
    symbol: str
    quantity: float
    avg_entry_price: float
    mark_price: float
    market_value: float
    currency: str
    sector: Optional[str] = None
    strategy_id: str
    attribution_state: str
    weight: float = 0.0


class V2ConcentrationWarning(FlexibleSchema):
    code: str
    sector: str
    weight: float
    threshold: float
    severity: str
    message: str


class V2PortfolioBookDetailResponse(FlexibleSchema):
    book_type: str
    label_zh: str
    live_execution_locked_off: bool = True
    read_only: bool = False
    accounts: List[V2PortfolioAccountMeta] = Field(default_factory=list)
    sessions_count: int = 0
    cash: float = 0.0
    cash_by_currency: Dict[str, float] = Field(default_factory=dict)
    holdings_value: float = 0.0
    equity: float = 0.0
    positions: List[V2PortfolioPositionItem] = Field(default_factory=list)
    concentration_threshold: float = 0.45
    concentration_warnings: List[V2ConcentrationWarning] = Field(default_factory=list)
    attribution_state: str
    attribution_breakdown: Dict[str, int] = Field(default_factory=dict)


class V2CsvImportRowError(FlexibleSchema):
    row: int
    message: str


class V2ManualCsvImportResponse(FlexibleSchema):
    book_type: str = "manual_imported"
    account_id: int
    live_execution_locked_off: bool = True
    imported_count: int = 0
    deduped_count: int = 0
    total_processed: int = 0
    errors: List[V2CsvImportRowError] = Field(default_factory=list)
    reconciliation: Dict[str, Any] = Field(default_factory=dict)


class V2PortfolioAllocateResponse(FlexibleSchema):
    status: str
    method: str
    engine: str
    weights: Dict[str, float] = Field(default_factory=dict)
    deltas: Dict[str, float] = Field(default_factory=dict)
    current_weights: Dict[str, float] = Field(default_factory=dict)
    cash_weight: float = 0.0
    total_allocation: Optional[float] = None
    expected_annual_vol: Optional[float] = None
    expected_cvar_95: Optional[float] = None
    one_way_turnover: Optional[float] = None
    gross_turnover: Optional[float] = None
    buy_turnover: Optional[float] = None
    sell_turnover: Optional[float] = None
    estimated_cost_drag: float = 0.0
    estimated_cost_drag_bps: float = 0.0
    cost_model: str = "backtest.execution_model"
    cost_breakdown: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    infeasibility_reason: Optional[str] = None
    diagnostics: Dict[str, Any] = Field(default_factory=dict)
    live_execution_locked_off: bool = True


class V2TradeJournalNote(FlexibleSchema):
    id: int
    order_id: int
    reason_note: Optional[str] = None
    deviation_note: Optional[str] = None
    next_rule_to_test: Optional[str] = None
    tags: List[str] = Field(default_factory=list)
    updated_at_utc: Optional[str] = None


class V2TradeJournalEntry(FlexibleSchema):
    entry_id: int
    order_id: int
    book_type: str
    symbol: str
    side: str
    quantity: float
    reference_price: float
    filled_avg_price: Optional[float] = None
    fee: float = 0.0
    currency: str = "USD"
    status: str
    attribution_tag: str
    frozen_judgment_hash: str
    entry_bar_timestamp_utc: Optional[str] = None
    replay_jump_url: str
    post_trade_note: Optional[V2TradeJournalNote] = None


class V2PortfolioJournalResponse(FlexibleSchema):
    count: int = 0
    live_execution_locked_off: bool = True
    entries: List[V2TradeJournalEntry] = Field(default_factory=list)


class V2TradeJournalNoteUpdateResponse(FlexibleSchema):
    status: str
    entry_id: int
    frozen_judgment_hash: str
    frozen_judgment_preserved: bool
    live_execution_locked_off: bool = True
    post_trade_note: Optional[V2TradeJournalNote] = None


__all__ = [
    "V2AiPrivacyStatusResponse",
    "V2BacktestEquityPoint",
    "V2BacktestHorizonRow",
    "V2BacktestMetrics",
    "V2BacktestResponse",
    "V2BacktestStressLevel",
    "V2BacktestStressTest",
    "V2BacktestTradeRecord",
    "V2CompiledStrategyIR",
    "V2ConcentrationWarning",
    "V2CsvImportRowError",
    "V2DataBackfillJobResponse",
    "V2DataHealthJobSummary",
    "V2DataHealthResponse",
    "V2DataHealthSummaryResponse",
    "V2DataManagerOverviewResponse",
    "V2DatasetHealth",
    "V2DiscoveryInstrumentItem",
    "V2DiscoveryStrategySignal",
    "V2EgressAuditEntry",
    "V2EvidenceRef",
    "V2FrontierThemeItem",
    "V2HypothesisCheckRun",
    "V2HypothesisListResponse",
    "V2HypothesisPostmortem",
    "V2HypothesisPostmortemResponse",
    "V2HypothesisRecord",
    "V2JobCancelResponse",
    "V2JobListResponse",
    "V2JobPayloadSummary",
    "V2JobRecord",
    "V2LedgerBookBucket",
    "V2LedgerSummary",
    "V2MacroCompliancePolicy",
    "V2MacroPulseItem",
    "V2ManualCsvImportResponse",
    "V2MarketDiscoveryFilters",
    "V2MarketDiscoveryResponse",
    "V2MarketRegime",
    "V2MarketSectorItem",
    "V2OllamaGuardStatus",
    "V2ParquetPartitionItem",
    "V2ParquetStorageSummary",
    "V2PortfolioAccountMeta",
    "V2PortfolioAllocateResponse",
    "V2PortfolioBookDetailResponse",
    "V2PortfolioBookSummary",
    "V2PortfolioBooksResponse",
    "V2PortfolioJournalResponse",
    "V2PortfolioPositionItem",
    "V2PrewiredTier1Slot",
    "V2ProviderCapabilityCard",
    "V2ProviderContractsBundle",
    "V2ResearchAiStatus",
    "V2ResearchDataQuality",
    "V2ResearchIndicators",
    "V2ResearchRegime",
    "V2ResearchStrategyMatch",
    "V2ResonanceCell",
    "V2SearchCommandHit",
    "V2SearchHypothesisHit",
    "V2SearchResponse",
    "V2SearchStrategyHit",
    "V2SearchSymbolHit",
    "V2SearchThemeHit",
    "V2SecFundamentalsSummary",
    "V2SectorLeaderItem",
    "V2SecurityResearchResponse",
    "V2SpecAuditIssue",
    "V2SqliteStorageSummary",
    "V2StrategyHealthSummary",
    "V2TodayBriefResponse",
    "V2TodayDeltaItem",
    "V2TradeJournalEntry",
    "V2TradeJournalNote",
    "V2TradeJournalNoteUpdateResponse",
    "V2ValidateSpecResponse",
]
