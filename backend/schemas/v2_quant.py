"""QuantPilot AI 2.0 — Pydantic v2 Schemas for Polars Factor Lab, A09 Signal Hub & Mortality Cascade.

All response models inherit from `schemas.common.FlexibleSchema` for OpenAPI 3.1
strictness and automatic NumPy scalar coercion.
"""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from schemas.common import FlexibleSchema


# =============================================================================
# 1. Polars Factor Lab Schemas (`/api/v2/strategies/factor-lab/evaluate`)
# =============================================================================


class V2FactorLabRequest(BaseModel):
    """Request payload for Polars causal Factor Lab evaluation."""

    symbols: Optional[List[str]] = Field(
        default=None,
        description="Symbols to evaluate; defaults to cached US symbols in LocalMarketStore when omitted.",
    )
    factors: Optional[List[str]] = Field(
        default=None,
        description="Built-in causal factor names; defaults to full canonical factor set.",
    )
    timeframe: str = Field(
        default="1d",
        description="Target bar timeframe (`1d` or `1h`; `1d` causally aggregates `1h`/`4h` if needed).",
    )
    adjustment: str = Field(default="raw", description="Price adjustment mode (`raw`, `qfq`, `hfq`, `adjusted`).")
    primary_horizon: int = Field(default=5, ge=1, le=20, description="Primary NEXT_OPEN forward return horizon in bars.")
    horizons: List[int] = Field(
        default_factory=lambda: [1, 3, 5, 10],
        description="Forward return horizons for decay curve evaluation.",
    )
    in_sample_ratio: float = Field(
        default=0.70,
        gt=0.20,
        lt=0.95,
        description="Chronological In-Sample split ratio used strictly for OLS orthogonalization fit.",
    )
    mad_sigma: float = Field(default=5.0, gt=1.0, le=10.0, description="Per-date MAD winsorization threshold.")
    survivorship_coverage_ratio: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Optional explicit PIT survivorship coverage ratio; < 0.95 flags EXPLORATORY_SURVIVORSHIP_BIASED.",
    )
    include_user_imported: bool = Field(default=True)
    compile_top_draft: bool = Field(
        default=True,
        description="When true, compiles the highest-|Rank IC| factor into a RESEARCH_DRAFT StrategySpecV2.",
    )


class V2FactorHorizonPoint(FlexibleSchema):
    horizon: int
    rank_ic: Optional[float] = None
    icir: Optional[float] = None
    hac_tstat: Optional[float] = None
    p_value: Optional[float] = None
    n_dates: int = 0


class V2FactorQuantileBucket(FlexibleSchema):
    quantile: str
    mean_forward_return_pct: Optional[float] = None
    observation_count: int = 0


class V2FactorNetCurvePoint(FlexibleSchema):
    date: str
    gross_nav: float
    net_1x_nav: float
    net_2x_nav: float
    holdings_count: int = 0


class V2FactorLongOnlyCostSummary(FlexibleSchema):
    execution_model_version: str
    rebalance_horizon: int
    gross_return_pct: Optional[float] = None
    net_1x_return_pct: Optional[float] = None
    net_2x_return_pct: Optional[float] = None
    cost_drag_1x_pct: Optional[float] = None
    cost_drag_2x_pct: Optional[float] = None
    avg_turnover_pct: Optional[float] = None
    passes_2x_cost_gate: bool = False
    curve: List[V2FactorNetCurvePoint] = Field(default_factory=list)


class V2FactorOlsNeutralizationSummary(FlexibleSchema):
    fit_split: str = "IN_SAMPLE_ONLY"
    is_date_cutoff: Optional[str] = None
    is_observations: int = 0
    oos_observations: int = 0
    r2_in_sample: Optional[float] = None
    sectors_used: List[str] = Field(default_factory=list)
    size_proxy_beta: Optional[float] = None


class V2FactorEvaluationItem(FlexibleSchema):
    factor_name: str
    description: str
    uses_quant_core_indicators: bool = False
    primary_horizon: int
    rank_ic: Optional[float] = None
    icir: Optional[float] = None
    hac_tstat: Optional[float] = None
    p_value: Optional[float] = None
    fdr_q_value: Optional[float] = None
    fdr_significant: bool = False
    n_dates: int = 0
    quantile_monotonicity: Optional[float] = None
    quantiles: List[V2FactorQuantileBucket] = Field(default_factory=list)
    decay_curve: List[V2FactorHorizonPoint] = Field(default_factory=list)
    vif: Optional[float] = None
    collinearity_blocked: bool = False
    ols_neutralization: V2FactorOlsNeutralizationSummary
    long_only_net_curve: V2FactorLongOnlyCostSummary


class V2FactorDraftSpecSummary(FlexibleSchema):
    factor_name: str
    lifecycle_stage: str = "RESEARCH_DRAFT"
    formal_eligible: bool = False
    snapshot_hash: Optional[str] = None
    audit_ok: bool = True
    spec_dict: Dict[str, Any] = Field(default_factory=dict)
    spec_yaml: str = ""


class V2FactorLabResponse(FlexibleSchema):
    schema_version: str = "quantpilot.factor_lab/v2"
    engine: str = "polars"
    timeframe: str
    execution_timing: str = "NEXT_OPEN"
    execution_model_version: str
    symbols_requested: List[str] = Field(default_factory=list)
    symbols_evaluated: List[str] = Field(default_factory=list)
    missing_symbols: List[str] = Field(default_factory=list)
    panel_rows: int = 0
    date_range: Optional[str] = None
    mad_sigma: float = 5.0
    in_sample_ratio: float = 0.70
    survivorship_coverage_ratio: float
    survivorship_warning: bool
    validity_tag: str
    lookahead_flips: int = 0
    collinearity_blocked_factors: List[str] = Field(default_factory=list)
    correlation_matrix: Dict[str, Dict[str, Optional[float]]] = Field(default_factory=dict)
    factors: List[V2FactorEvaluationItem] = Field(default_factory=list)
    compiled_strategy_draft: Optional[V2FactorDraftSpecSummary] = None
    as_of_utc: str


# =============================================================================
# 2. Mortality Cascade Schemas (`/api/v2/strategies/mortality/retire`)
# =============================================================================


class V2MortalityCascadeRequest(BaseModel):
    """Request payload to retire a strategy snapshot and execute the mortality cascade."""

    strategy_id: str = Field(..., min_length=1, max_length=128)
    snapshot_id: str = Field(..., min_length=1, max_length=160)
    reason_codes: List[str] = Field(..., min_length=1)
    obituary_summary: str = Field(..., min_length=1, max_length=2000)
    n_trials_before: int = Field(..., ge=0)


class V2MortalityCascadeResponse(FlexibleSchema):
    schema_version: str = "quantpilot.mortality_cascade/v2"
    obituary_id: str
    strategy_id: str
    snapshot_id: str
    lifecycle_stage: str = "RETIRED_OBITUARY"
    retention_verdict: str = "RETIRED"
    reason_codes: List[str] = Field(default_factory=list)
    obituary_summary: str
    n_trials_before: int
    n_trials_after: int
    n_trials_preserved: bool = True
    expired_opportunities_count: int = 0
    expired_event_ids: List[str] = Field(default_factory=list)
    preserved_risk_stops_count: int = 0
    formal_signals_blocked: bool = True
    risk_stop_remains_active: bool = True
    scorecard_preserved_readonly: bool = True
    recorded_at_utc: str


# =============================================================================
# 3. A09 Signal Emission & Near Proximity Schemas (`/api/v2/strategies/signals/emit-a09`)
# =============================================================================


class V2NearProximityResult(FlexibleSchema):
    state: str
    signed_gap: Optional[float] = None
    atr_distance: Optional[float] = None
    unit_basis: str = "ATR_14"
    direction: str = "above"
    near_atr_band: Optional[float] = 0.5
    hard_gates_passed: bool = True
    reason: Optional[str] = None


class V2A09SignalEmitRequest(BaseModel):
    """Request payload to emit an A09 signal event with optional deterministic proximity check."""

    consumer_id: str = Field(..., min_length=1, max_length=128)
    strategy_id: str = Field(..., min_length=1, max_length=128)
    snapshot_id: str = Field(..., min_length=1, max_length=160)
    symbol: str = Field(..., min_length=1, max_length=32)
    timeframe: str = Field(default="1d", min_length=1, max_length=16)
    bar_close_utc: str = Field(..., min_length=1, max_length=64)
    transition_type: str = Field(..., min_length=1, max_length=32)
    channel: Literal["FORMAL", "RESEARCH_OBSERVE", "RISK_STOP"] = Field(default="RESEARCH_OBSERVE")
    lifecycle_stage: str = Field(default="RESEARCH_DRAFT", min_length=1, max_length=48)
    opportunity_status: Optional[str] = Field(default=None, max_length=32)
    value: Optional[float] = Field(default=None)
    threshold: Optional[float] = Field(default=None)
    atr: Optional[float] = Field(default=None)
    direction: Literal["above", "below"] = Field(default="above")
    near_atr_band: float = Field(default=0.5, ge=0.0, le=5.0)
    hard_gates_passed: bool = Field(default=True)
    payload: Dict[str, Any] = Field(default_factory=dict)


class V2A09SignalEmitResponse(FlexibleSchema):
    schema_version: str = "quantpilot.a09_signal_event/v2"
    event_id: str
    idempotency_key: str
    deduplicated: bool
    delivered: bool
    consumer_id: str
    strategy_id: str
    snapshot_id: str
    symbol: str
    timeframe: str
    bar_close_utc: str
    transition_type: str
    channel: str
    lifecycle_stage: str
    opportunity_status: str
    proximity: Optional[V2NearProximityResult] = None
    created_at_utc: str


# =============================================================================
# 4. NL-to-L1-DSL Drafter Schemas (`/api/v2/strategies/nl-draft`)
# =============================================================================


class V2NlDraftRequest(BaseModel):
    """Request payload for deterministic NL-to-L1-`dsl_ast` StrategySpec v2 drafter."""

    prompt: str = Field(..., min_length=2, max_length=2000)
    symbol: Optional[str] = Field(default=None, max_length=32)
    timeframe: Optional[str] = Field(default=None, max_length=16)
    market: Optional[str] = Field(default=None, max_length=16)


class V2NlDraftAuditIssue(FlexibleSchema):
    code: str
    severity: str = "ERROR"
    field: str
    message: str
    expression: Optional[str] = None


class V2NlDraftResponse(FlexibleSchema):
    schema_version: str = "quantpilot.nl_draft/v2"
    valid: bool
    engine: Literal["dsl_ast"] = "dsl_ast"
    source_origin: Literal["NL_AI"] = "NL_AI"
    lifecycle_stage: Literal["RESEARCH_DRAFT"] = "RESEARCH_DRAFT"
    formal_eligible: bool = False
    nl_ai_locked_to_draft: bool = True
    detected_template: str
    parsed_parameters: Dict[str, Any] = Field(default_factory=dict)
    snapshot_hash: Optional[str] = None
    spec_dict: Optional[Dict[str, Any]] = None
    spec_yaml: str = ""
    compiled_ir: Optional[Dict[str, Any]] = None
    violations: List[V2NlDraftAuditIssue] = Field(default_factory=list)
    warnings: List[V2NlDraftAuditIssue] = Field(default_factory=list)
    diagnostics_zh: List[str] = Field(default_factory=list)


# =============================================================================
# 5. Walk-Forward IS/OOS & 2D Parameter Plateau Schemas (`/api/v2/strategies/plateau`)
# =============================================================================


class V2PlateauRequest(BaseModel):
    """Request payload for bounded causal 2D parameter plateau sensitivity heatmap (<=25 cells)."""

    symbol: str = Field(default="NVDA", min_length=1, max_length=32)
    strategy_id: str = Field(default="A1_TSMOM_EMA_ADX", min_length=1, max_length=128)
    interval: str = Field(default="1d", min_length=1, max_length=16)
    adjustment: str = Field(default="raw", min_length=1, max_length=16)
    in_sample_ratio: float = Field(default=0.70, ge=0.50, le=0.85)
    x_param: Optional[str] = Field(default=None, max_length=64)
    y_param: Optional[str] = Field(default=None, max_length=64)
    x_values: Optional[List[float]] = Field(default=None)
    y_values: Optional[List[float]] = Field(default=None)
    initial_capital: float = Field(default=100_000.0, gt=0.0)
    cost_multiplier: float = Field(default=1.0, ge=1.0, le=3.0)
    max_bar_volume_pct: float = Field(default=0.05, gt=0.001, le=0.5)
    include_user_imported: bool = Field(default=True)


class V2WalkForwardSplitMetrics(FlexibleSchema):
    split: Literal["IS", "OOS"]
    bars_count: int
    date_range: str
    net_return_pct: float
    sharpe_ratio: Optional[float] = None
    max_drawdown_pct: float
    closed_trade_count: int
    win_rate_pct: Optional[float] = None


class V2PlateauCell(FlexibleSchema):
    row_index: int
    col_index: int
    x_param: str
    x_value: float
    y_param: str
    y_value: float
    is_return_pct: float
    is_sharpe: Optional[float] = None
    oos_return_pct: float
    oos_sharpe: Optional[float] = None
    full_return_pct: float
    oos_max_drawdown_pct: float
    oos_trade_count: int
    oos_positive: bool
    is_default_cell: bool = False


class V2PlateauResponse(FlexibleSchema):
    schema_version: str = "quantpilot.plateau_heatmap/v2"
    strategy_id: str
    symbol: str
    market: str
    interval: str
    execution_timing: str = "NEXT_OPEN"
    execution_model_version: str
    indicator_manifest_hash: str
    bars_evaluated: int
    in_sample_ratio: float
    in_sample: V2WalkForwardSplitMetrics
    out_of_sample: V2WalkForwardSplitMetrics
    oos_decay_pct: Optional[float] = None
    x_param: str
    x_label_zh: str
    x_values: List[float] = Field(default_factory=list)
    y_param: str
    y_label_zh: str
    y_values: List[float] = Field(default_factory=list)
    grid_rows: int
    grid_cols: int
    total_cells: int
    n_trials_increment: int
    oos_positive_cells: int
    plateau_pass_ratio: float
    plateau_pass_pct: float
    plateau_verdict: Literal["ROBUST_PLATEAU", "FRAGILE_PEAK", "NEGATIVE_OOS"]
    matrix: List[List[V2PlateauCell]] = Field(default_factory=list)
    cells: List[V2PlateauCell] = Field(default_factory=list)
    as_of_utc: str


# =============================================================================
# 6. A09 Opportunity Center & Dual-Track Scorecard (`/api/v2/strategies/signals/a09`)
# =============================================================================


class V2A09OpportunityItem(FlexibleSchema):
    opportunity_id: str
    source: Literal["A09_EVENT", "LIVE_CAUSAL_SCAN"]
    symbol: str
    market: str
    strategy_id: str
    strategy_title: str
    timeframe: str
    stage: Literal["TRIGGERED", "NEAR", "WATCH", "PLAN", "EXECUTED", "EXPIRED"]
    channel: str
    lifecycle_stage: str
    bar_close_utc: str
    close_price: Optional[float] = None
    atr_14: Optional[float] = None
    threshold_price: Optional[float] = None
    proximity_state: str
    atr_distance: Optional[float] = None
    signed_gap: Optional[float] = None
    unit_basis: str = "ATR_14"
    proximity_label_zh: str
    rule_summary_zh: str
    entry_price: Optional[float] = None
    stop_loss_price: Optional[float] = None
    take_profit_price: Optional[float] = None
    risk_reward_ratio: Optional[float] = None
    expiry_reason: Optional[str] = None


class V2ScorecardTrackHorizon(FlexibleSchema):
    horizon_label: str
    sample_count: int
    sample_sufficient: bool
    win_rate_pct: Optional[float] = None
    avg_net_return_pct: Optional[float] = None


class V2DualTrackScorecardTrack(FlexibleSchema):
    track_id: Literal["v2_multi_h", "v1_legacy_12bar"]
    label_zh: str
    read_only: bool
    sample_count: int
    sample_sufficient: bool
    min_sample_threshold: int = 10
    win_rate_pct: Optional[float] = None
    avg_net_return_pct: Optional[float] = None
    disclosure_zh: str
    horizons: List[V2ScorecardTrackHorizon] = Field(default_factory=list)


class V2DualTrackScorecardSummary(FlexibleSchema):
    min_sample_threshold: int = 10
    v2_multi_h: V2DualTrackScorecardTrack
    v1_legacy_12bar: V2DualTrackScorecardTrack


class V2A09OpportunityListResponse(FlexibleSchema):
    schema_version: str = "quantpilot.a09_opportunities/v2"
    as_of_utc: str
    timeframe: str
    total_count: int
    stage_counts: Dict[str, int] = Field(default_factory=dict)
    scanned_symbols: List[str] = Field(default_factory=list)
    opportunities: List[V2A09OpportunityItem] = Field(default_factory=list)
    scorecard: V2DualTrackScorecardSummary


# =============================================================================
# 7. 12-Stage Scientific Verification Schemas (`/api/v2/strategies/verify-12stage`)
# =============================================================================


class V2TwelveStageVerifyRequest(BaseModel):
    """Request payload for real 12-stage scientific strategy verification."""

    strategy_id: str = Field(default="F1_VWAP_CMF_PROXY", min_length=1, max_length=128)
    mode: Literal["universe", "single_symbol"] = Field(
        default="universe",
        description="`universe` runs pooled equal-weight 12-stage across cached local symbols; `single_symbol` runs single-ticker 12-stage.",
    )
    symbol: str = Field(default="SPY", min_length=1, max_length=32)
    symbols: Optional[List[str]] = Field(
        default=None,
        description="Optional explicit symbol universe; defaults to all cached US symbols in LocalMarketStore.",
    )
    interval: str = Field(default="1d", min_length=1, max_length=16)
    adjustment: str = Field(default="raw", min_length=1, max_length=16)
    initial_capital: float = Field(default=100_000.0, gt=0.0)
    persist: bool = Field(
        default=False,
        description="False = dry-run preview (preserves one-shot sealed holdout); True = official sealed audit persisted to SQLite.",
    )
    include_user_imported: bool = Field(default=True)


class V2TwelveStageItem(FlexibleSchema):
    stage_num: int
    key: str
    name_zh: str
    status: Literal["PASS", "FAIL", "WARN", "PENDING"]
    summary_zh: str
    metrics: Dict[str, Any] = Field(default_factory=dict)


class V2TwelveStageSymbolSummary(FlexibleSchema):
    symbol: str
    bars_count: int
    dev_return_pct: Optional[float] = None
    oos_return_pct: Optional[float] = None
    oos_2x_return_pct: Optional[float] = None
    oos_trades: int = 0


class V2TwelveStageVerifyResponse(FlexibleSchema):
    schema_version: str = "quantpilot.twelve_stage_verify/v2"
    mode: Literal["universe", "single_symbol"]
    persisted: bool
    report_id: Optional[int] = None
    strategy_id: str
    db_strategy_id: str
    strategy_title: str
    symbol_or_universe: str
    symbols_evaluated: List[str] = Field(default_factory=list)
    market: str = "US"
    timeframe: str = "1d"
    overall_status: str
    recommendation: str
    recommendation_zh: str
    core_10_passed: bool
    passed_stages_count: int
    total_stages: int = 12
    cumulative_trials_used: int = 1
    net_return_pct: Optional[float] = None
    is_sharpe: Optional[float] = None
    oos_return_pct: Optional[float] = None
    oos_sharpe: Optional[float] = None
    dsr_pct: Optional[float] = None
    pbo: Optional[float] = None
    stress_1x_return_pct: Optional[float] = None
    stress_2x_return_pct: Optional[float] = None
    stress_3x_return_pct: Optional[float] = None
    wf_folds_passed: int = 0
    wf_folds_total: int = 0
    total_trades_n: int = 0
    oos_trades_n: int = 0
    mc_p95_max_dd_pct: Optional[float] = None
    execution_model_version: str
    indicator_manifest_hash: str
    dataset_sha256: str
    frozen_thresholds: Dict[str, Any] = Field(default_factory=dict)
    failure_reasons: List[str] = Field(default_factory=list)
    stages: List[V2TwelveStageItem] = Field(default_factory=list)
    symbol_breakdown: List[V2TwelveStageSymbolSummary] = Field(default_factory=list)
    as_of_utc: str


class V2TwelveStageLatestResponse(FlexibleSchema):
    schema_version: str = "quantpilot.twelve_stage_latest/v2"
    found: bool
    strategy_id: str
    report: Optional[V2TwelveStageVerifyResponse] = None
