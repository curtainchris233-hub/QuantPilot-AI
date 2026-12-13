"""Authoritative OpenAPI response schemas for /api/trend/*."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import Field, field_validator
from schemas.common import FlexibleSchema


class TrendAnalysisResponse(FlexibleSchema):
    symbol: str
    canonical_symbol: str
    name: Optional[str] = None
    market: str
    currency: Optional[str] = None
    market_timezone: Optional[str] = None
    requested_interval: str
    effective_interval: str
    interval_label: Optional[str] = None
    preset: str
    ma_trend_filter: bool
    degraded_interval_note: Optional[str] = None
    generated_at: str
    data_quality: Optional[Dict[str, Any]] = None
    chanlun: Dict[str, Any] = {}
    primary_stage: Optional[Dict[str, Any]] = None
    resonance: Optional[Dict[str, Any]] = None
    plan: Optional[Dict[str, Any]] = None
    replay: Optional[Dict[str, Any]] = None


class TrendTimeframeItemSchema(FlexibleSchema):
    interval: str
    label_zh: str
    available: bool
    reason_zh: Optional[str] = None
    bars_count: int = 0
    last_closed_at: Optional[str] = None
    close: Optional[float] = None
    trend: Dict[str, Any] = {}
    momentum: Dict[str, Any] = {}
    volatility: Dict[str, Any] = {}
    structure: Dict[str, Any] = {}
    quality: str = "UNAVAILABLE"


class TrendTimeframesResponse(FlexibleSchema):
    symbol: str
    canonical_symbol: str
    name: Optional[str] = None
    market: str
    currency: Optional[str] = None
    generated_at: str
    timeframes: List[TrendTimeframeItemSchema] = []
    note_zh: Optional[str] = None


class WatchlistTrendSummaryResponse(FlexibleSchema):
    scanned_at: str
    count: int
    new_alerts_count: int = 0
    unread_alerts_count: int = 0
    new_alerts: List[Dict[str, Any]] = []
    items: List[Dict[str, Any]] = []


class TrendAlertsListResponse(FlexibleSchema):
    unread_count: int = 0
    count: int = 0
    items: List[Dict[str, Any]] = []


class TrendAlertsMarkReadResponse(FlexibleSchema):
    updated: int
    unread_count: int


class PineScriptExportResponse(FlexibleSchema):
    symbol: str
    interval: str
    preset: str
    pine_version: str
    filename: str
    verdict: str
    direction: str
    levels: Dict[str, Optional[float]] = {}
    zhongshu_count: int = 0
    webhook_template: Dict[str, Any] = {}
    script: str


ScorecardDirection = Literal["UP", "DOWN", "NEUTRAL"]
ScorecardEvalStatus = Literal[
    "PENDING",
    "MATURED",
    "INSUFFICIENT_DATA",
    "NON_TRADING",
    "INVALIDATED",
]
ScorecardTimeframe = Literal["1h", "60m", "4h", "240m", "1d", "1wk", "1w", "1mo"]
ScorecardSourceKind = Literal["BACKTEST", "HISTORICAL_BACKFILL", "FORWARD_PAPER", "MANUAL_ACTUAL"]


class ScorecardFreezeRequest(FlexibleSchema):
    symbol: str = Field(..., min_length=1, max_length=32)
    timeframe: ScorecardTimeframe = "1d"
    direction: ScorecardDirection
    anchor_price: float = Field(..., gt=0)
    stop_price: Optional[float] = Field(default=None, gt=0)
    target_price: Optional[float] = Field(default=None, gt=0)
    entry_zone_low: Optional[float] = Field(default=None, gt=0)
    entry_zone_high: Optional[float] = Field(default=None, gt=0)
    trigger_price: Optional[float] = Field(default=None, gt=0)
    source_kind: ScorecardSourceKind = "FORWARD_PAPER"
    rule_version: str = Field(default="chanlun_v45", min_length=1, max_length=64)
    snapshot_sha256: str = Field(default="", max_length=64)
    published_at_utc: Optional[str] = None
    replay_cutoff_utc: Optional[str] = None
    invalidation_condition: Optional[str] = Field(default=None, max_length=255)
    evidence: Optional[Dict[str, Any]] = None

    @field_validator("direction", mode="before")
    @classmethod
    def _normalize_direction_case(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().upper()
        return value

    @field_validator("timeframe", mode="before")
    @classmethod
    def _normalize_timeframe_case(cls, value: Any) -> Any:
        if isinstance(value, str):
            return value.strip().lower()
        return value

    @field_validator("source_kind", mode="before")
    @classmethod
    def _normalize_source_kind_case(cls, value: Any) -> Any:
        if isinstance(value, str):
            cleaned = value.strip().upper()
            return cleaned or "FORWARD_PAPER"
        return value


class ScorecardEvaluateRequest(FlexibleSchema):
    symbol: Optional[str] = None
    timeframe: Optional[ScorecardTimeframe] = None
    judgment_id: Optional[str] = None
    lower_tf_bars_by_bar: Optional[Dict[str, List[Dict[str, Any]]]] = None

    @field_validator("timeframe", mode="before")
    @classmethod
    def _normalize_eval_timeframe_case(cls, value: Any) -> Any:
        if isinstance(value, str):
            cleaned = value.strip().lower()
            return cleaned or None
        return value


class ScorecardJudgmentItem(FlexibleSchema):
    id: str
    judgment_id: str
    symbol: str
    market: str
    timeframe: str
    direction: ScorecardDirection
    anchor_price: float
    stop_price: Optional[float] = None
    target_price: Optional[float] = None
    entry_zone_low: Optional[float] = None
    entry_zone_high: Optional[float] = None
    trigger_price: Optional[float] = None
    source_kind: str = "FORWARD_PAPER"
    rule_version: str
    snapshot_sha256: str
    invalidation_condition: Optional[str] = None
    evidence: Optional[Dict[str, Any]] = None
    published_at_utc: str
    replay_cutoff_utc: str
    chart_deeplink: str
    stock_deeplink: Optional[str] = None
    eval_horizon_bars: int = 12
    eval_status: ScorecardEvalStatus = "PENDING"
    status: ScorecardEvalStatus = "PENDING"
    completed_bars_count: int = 0
    matured_bar_date: Optional[str] = None
    eval_close_price: Optional[float] = None
    return_pct: Optional[float] = None
    signed_return_pct: Optional[float] = None
    mfe: Optional[float] = None
    mae: Optional[float] = None
    first_touch: Optional[str] = None
    ambiguous_touch: bool = False
    factual_order: Optional[str] = None
    factual_order_zh: Optional[str] = None
    resolution_rule: Optional[str] = None
    hit: Optional[bool] = None
    naive_up_hit: Optional[bool] = None
    horizon_outcomes: Optional[Dict[str, Any]] = None
    trading_day_horizons: Optional[Dict[str, Any]] = None
    plan_outcome: Optional[Dict[str, Any]] = None
    eval_detail: Optional[Dict[str, Any]] = None
    evaluated_at_utc: Optional[str] = None
    created_at_utc: str


class ScorecardFreezeResponse(ScorecardJudgmentItem):
    judgment: ScorecardJudgmentItem


class ScorecardEvaluateResponse(FlexibleSchema):
    evaluated_count: int
    matured_count: int
    pending_count: int
    non_trading_count: int = 0
    insufficient_data_count: int = 0
    evaluated_at_utc: str
    items: List[ScorecardJudgmentItem] = []


class ScorecardSummary(FlexibleSchema):
    eval_horizon_bars: int = 12
    total_count: int = 0
    pending_count: int = 0
    matured_count: int = 0
    insufficient_data_count: int = 0
    non_trading_count: int = 0
    invalidated_count: int = 0
    neutral_count: int = 0
    matured_neutral_count: int = 0
    directional_matured_count: int = 0
    hit_count: int = 0
    miss_count: int = 0
    hit_rate: Optional[float] = None
    mean_signed_return_pct: Optional[float] = None
    median_signed_return_pct: Optional[float] = None
    avg_mfe_pct: Optional[float] = None
    avg_mae_pct: Optional[float] = None
    tp_first_count: int = 0
    sl_first_count: int = 0
    ambiguous_touch_count: int = 0
    naive_baseline: Dict[str, Any] = {}
    denominator_policy: str = "ALL_MATURED_DIRECTIONAL_RETAINED_NEUTRAL_SEPARATED"
    horizon_direction_stats: Dict[str, Any] = {}
    trading_day_stats: Dict[str, Any] = {}
    plan_execution_stats: Dict[str, Any] = {}
    by_timeframe: Dict[str, Any] = {}
    benchmarks: Dict[str, Any] = {}
    source_kind_breakdown: Dict[str, int] = {}


class ScorecardListResponse(FlexibleSchema):
    symbol: Optional[str] = None
    timeframe: Optional[str] = None
    eval_horizon_bars: int = 12
    count: int = 0
    hit_rate: Optional[float] = None
    neutral_count: int = 0
    summary: ScorecardSummary
    items: List[ScorecardJudgmentItem] = []
    judgments: List[ScorecardJudgmentItem] = []
