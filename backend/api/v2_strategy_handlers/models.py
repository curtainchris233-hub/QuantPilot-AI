"""Strategy comparison, backtest and mortality request and response models."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from strategy_spec.schema_v2 import StrategySpecV2


RetentionVerdict = Literal["RETAIN", "WATCH", "DEMOTE", "RETIRED"]
RegimeKey = Literal[
    "UP_LOW_VOL",
    "UP_NORMAL",
    "UP_HIGH_VOL",
    "RANGE_LOW_VOL",
    "RANGE_HIGH_VOL",
    "DOWN_TREND",
]

CANONICAL_REGIME_KEYS: Tuple[RegimeKey, ...] = (
    "UP_LOW_VOL",
    "UP_NORMAL",
    "UP_HIGH_VOL",
    "RANGE_LOW_VOL",
    "RANGE_HIGH_VOL",
    "DOWN_TREND",
)

MIN_SAMPLE_FOR_RATE = 10
LEGACY_ZERO_TRADE_SENTINEL = -990.0


# =============================================================================
# Response & Request Pydantic Models
# =============================================================================


class SamplePillar(BaseModel):
    universe: str
    symbol_count: int
    timeframe: str
    date_range: str
    total_trades_n: int
    oos_trades_n: int
    parquet_snapshot_sha256: str
    pit_grade: Literal["PIT_VERIFIED", "PARTIAL_SURVIVORSHIP_WARN", "NON_PIT_EXPLORATORY"]


class CostPillar(BaseModel):
    commission_model: str
    execution_model_version: str
    round_trip_cost_1x_pct: float
    gross_return_pct: Optional[float] = None
    net_return_pct: Optional[float] = None
    cost_drag_pct: Optional[float] = None
    stress_1x_r: Optional[float] = None
    stress_2x_r: Optional[float] = None
    stress_3x_r: Optional[float] = None
    breakeven_cost_mult: Optional[float] = None


class OosPillar(BaseModel):
    is_sharpe: Optional[float] = None
    oos_sharpe: Optional[float] = None
    oos_decay_pct: Optional[float] = None
    oos_decay_ratio: Optional[float] = None
    wf_folds_passed: int
    wf_folds_total: int
    mc_p95_max_dd_pct: Optional[float] = None
    n_trials: int
    validated: bool


class RegimeCell(BaseModel):
    n: int
    oos_sharpe: Optional[float] = None
    expectancy_r: Optional[float] = None
    status: Literal["VALID", "THROTTLE", "INSUFFICIENT_EVIDENCE"]


class CompactRegimeCell(BaseModel):
    key: str
    label_zh: str
    oos_sharpe: Optional[float] = None
    expectancy_r: Optional[float] = None
    status: Literal["VALID", "THROTTLE", "INSUFFICIENT_EVIDENCE"]


class RegimeAdaptabilityPillar(BaseModel):
    matrix: Dict[str, RegimeCell]
    compact_cells: List[CompactRegimeCell]
    best_regime: Optional[str] = None
    failure_regime: Optional[str] = None


class ForwardPaperPillar(BaseModel):
    forward_days: int
    forward_trades_n: int
    forward_net_expectancy_r: Optional[float] = None
    live_vs_bt_slippage_drift_bps: Optional[float] = None
    retention_verdict: RetentionVerdict
    verdict_reason: str


class StrategyComparisonRecord(BaseModel):
    strategy_id: str
    snapshot_hash: str
    title: str
    family: str
    family_code: str
    is_core_family: bool
    data_tier: str
    lifecycle_stage: str
    validation_badge: str
    evidence_source: Literal["LIVE_12STAGE_DB", "BASELINE_ESTIMATE"] = "BASELINE_ESTIMATE"
    latest_12stage_passed_count: Optional[int] = None
    latest_core_10_passed: bool = False
    latest_dsr_pct: Optional[float] = None
    latest_pbo: Optional[float] = None
    db_mapped_strategy_ids: List[str]
    data_honesty_disclosure: str
    sample: SamplePillar
    cost: CostPillar
    oos: OosPillar
    regime_adaptability: RegimeAdaptabilityPillar
    forward_paper: ForwardPaperPillar


class ComparisonRegistryResponse(BaseModel):
    schema_version: str = "quantpilot.comparison_registry/v2"
    core_family_count: int = 6
    total_strategies: int
    validated_count: int
    validated_label: str
    revoked_count: int
    execution_model_version: str
    indicator_manifest_hash: str
    frozen_thresholds: Dict[str, Any]
    strategies: List[StrategyComparisonRecord]


class CompareStrategiesRequest(BaseModel):
    strategy_ids: List[str] = Field(..., min_length=2, max_length=3)


class MetricComparisonRow(BaseModel):
    pillar: Literal["sample", "cost", "oos", "regime_adaptability", "forward_paper"]
    metric: str
    label: str
    higher_is_better: Optional[bool] = None
    values: List[Any]
    winner_index: Optional[int] = None
    winner_strategy_id: Optional[str] = None


class RegimeComparisonRow(BaseModel):
    regime: str
    cells: List[RegimeCell]
    winner_index: Optional[int] = None
    winner_strategy_id: Optional[str] = None


class CompareStrategiesResponse(BaseModel):
    strategy_ids: List[str]
    strategies: List[StrategyComparisonRecord]
    metric_comparisons: List[MetricComparisonRow]
    regime_side_by_side: List[RegimeComparisonRow]
    trade_off_notes: List[str]


class V2BacktestRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=32)
    strategy_id: Optional[str] = Field(default="A1_TSMOM_EMA_ADX")
    spec: Optional[StrategySpecV2] = Field(default=None)
    interval: str = Field(default="1d")
    adjustment: str = Field(default="raw")
    source_id: Optional[str] = Field(default=None)
    start: Optional[str] = Field(default=None)
    end: Optional[str] = Field(default=None)
    cutoff_ts: Optional[str] = Field(default=None)
    initial_capital: float = Field(default=100_000.0, gt=0.0)
    stop_loss_atr_mult: Optional[float] = Field(default=None, gt=0.0, le=10.0)
    take_profit_r_mult: Optional[float] = Field(default=None, gt=0.0, le=20.0)
    max_holding_bars: Optional[int] = Field(default=None, ge=1, le=252)
    max_bar_volume_pct: float = Field(default=0.05, gt=0.001, le=0.5)
    include_user_imported: bool = Field(default=True)


class StrategyObituaryRecord(BaseModel):
    obituary_id: str
    snapshot_id: str
    strategy_id: str
    version_tag: str
    family: str
    status: Literal["REVOKED_NON_REPRODUCIBLE", "RETIRED_OBITUARY", "ELIMINATED_CANDIDATE"]
    retention_verdict: Literal["RETIRED"] = "RETIRED"
    death_cause_codes: List[str]
    n_trials_preserved: int
    oos_expected_vs_forward_actual: Dict[str, Any]
    attribution_summary_zh: str
    actionable_lesson_for_kb: str
    formal_signals_blocked: bool = True
    risk_stop_remains_active: bool = True
    recorded_at_utc: str


class MortalityLogResponse(BaseModel):
    schema_version: str = "quantpilot.mortality_log/v2"
    total_obituaries: int
    revoked_count: int
    retired_count: int
    eliminated_count: int
    total_n_trials_preserved: int
    obituaries: List[StrategyObituaryRecord]
