"""Strict Pydantic v2 data contracts for QuantPilot AI.

Every financial payload carries explicit DataProvenance (source, fetched_at,
market_timezone, currency, quality_status, fallback_used, cache_hit).
"""
from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator


QualityStatus = Literal["ok", "delayed", "degraded_cached", "partial", "unavailable"]
SignalLevel = Literal["L1", "L2", "L3"]
SignalStatus = Literal["pending", "confirmed", "executed", "reviewed", "dismissed"]


class DataProvenance(BaseModel):
    source: str = Field(..., description="Primary or fallback data provider that served the record")
    fetched_at: str = Field(..., description="ISO-8601 UTC timestamp when data was retrieved")
    market_timezone: str = Field(..., description="Canonical IANA timezone of the exchange")
    currency: str = Field(..., description="Native trading/reporting currency")
    quality_status: QualityStatus = Field(default="ok")
    fallback_chain_tried: List[str] = Field(default_factory=list)
    cache_hit: bool = False
    latency_ms: int = 0
    notes: Optional[str] = None


class QuoteSnapshot(BaseModel):
    symbol: str
    canonical_symbol: str
    name: str
    market: str
    price: float
    prev_close: float
    change: float
    change_pct: float
    open: Optional[float] = None
    high: Optional[float] = None
    low: Optional[float] = None
    volume: Optional[float] = None
    market_cap: Optional[float] = None
    provenance: DataProvenance


class OhlcvBar(BaseModel):
    date: str
    open: float
    high: float
    low: float
    close: float
    volume: float


class KlineSeriesResponse(BaseModel):
    symbol: str
    canonical_symbol: str
    market: str
    interval: Literal["1D", "1W", "1M"]
    bars: List[OhlcvBar]
    indicators: Dict[str, List[Optional[float]]] = Field(default_factory=dict)
    provenance: DataProvenance


class FundamentalSnapshot(BaseModel):
    symbol: str
    canonical_symbol: str
    name: str
    market: str
    sector: Optional[str] = None
    industry: Optional[str] = None
    market_cap: Optional[float] = None
    pe_ttm: Optional[float] = None
    forward_pe: Optional[float] = None
    pb: Optional[float] = None
    ps_ttm: Optional[float] = None
    ev_ebitda: Optional[float] = None
    peg_ratio: Optional[float] = None
    roe: Optional[float] = None
    gross_margin: Optional[float] = None
    operating_margin: Optional[float] = None
    revenue_growth_yoy: Optional[float] = None
    earnings_growth_yoy: Optional[float] = None
    debt_to_equity: Optional[float] = None
    current_ratio: Optional[float] = None
    free_cash_flow: Optional[float] = None
    total_revenue: Optional[float] = None
    fcf_to_revenue: Optional[float] = None
    dividend_yield: Optional[float] = None
    beta: Optional[float] = None
    next_earnings_days: Optional[int] = None
    provenance: DataProvenance


class SubFactorScore(BaseModel):
    key: str
    label: str
    score: float = Field(..., ge=0.0, le=100.0)
    weight: float = Field(..., ge=0.0, le=1.0)
    weighted_contribution: float
    raw_value: Optional[Any] = None
    unit: str = ""
    formula: str
    data_source: str
    evidence: str


class ScoreModifier(BaseModel):
    name: str
    delta: float
    source: str
    rationale: str


class DimensionScoreDetail(BaseModel):
    dimension: Literal["investment", "timing", "risk"]
    label: str
    total_score: float = Field(..., ge=0.0, le=100.0)
    base_score: float = Field(..., ge=0.0, le=100.0)
    modifiers: List[ScoreModifier] = Field(default_factory=list)
    factors: List[SubFactorScore]
    updated_at: str


class ScoreWeightsConfig(BaseModel):
    investment: Dict[str, float] = Field(
        default_factory=lambda: {
            "fundamental_quality": 0.20,
            "profitability": 0.20,
            "growth": 0.20,
            "financial_health": 0.15,
            "valuation": 0.15,
            "cash_flow": 0.10,
        }
    )
    timing: Dict[str, float] = Field(
        default_factory=lambda: {
            "multi_period_trend": 0.25,
            "ma_alignment": 0.20,
            "rsi_macd": 0.15,
            "volume_change": 0.15,
            "breakout_pullback": 0.15,
            "momentum_rs": 0.10,
        }
    )
    risk: Dict[str, float] = Field(
        default_factory=lambda: {
            "historical_volatility": 0.20,
            "max_drawdown": 0.20,
            "valuation_risk": 0.15,
            "earnings_event_risk": 0.15,
            "sector_concentration": 0.15,
            "market_systemic_risk": 0.15,
        }
    )

    @model_validator(mode="after")
    def validate_weight_sums(self) -> "ScoreWeightsConfig":
        for dim_name in ("investment", "timing", "risk"):
            mapping: Dict[str, float] = getattr(self, dim_name)
            if not mapping:
                raise ValueError(f"{dim_name} weights cannot be empty")
            for k, v in mapping.items():
                if v < 0:
                    raise ValueError(f"{dim_name}.{k} weight must be >= 0")
            total = sum(mapping.values())
            if abs(total - 1.0) > 0.01:
                raise ValueError(f"{dim_name} weights must sum to 1.0 (got {total:.4f})")
        return self


class DecisionMatrixConfig(BaseModel):
    buy_investment_min: float = Field(default=80.0, ge=0.0, le=100.0)
    buy_timing_min: float = Field(default=70.0, ge=0.0, le=100.0)
    buy_risk_max: float = Field(default=40.0, ge=0.0, le=100.0)
    caution_risk_max: float = Field(default=60.0, ge=0.0, le=100.0)
    exit_investment_max: float = Field(default=60.0, ge=0.0, le=100.0)
    exit_risk_min: float = Field(default=70.0, ge=0.0, le=100.0)
    extreme_risk_min: float = Field(default=85.0, ge=0.0, le=100.0)
    potential_investment_min: float = Field(default=60.0, ge=0.0, le=100.0)
    min_reward_risk_ratio: float = Field(default=2.0, ge=1.0, le=10.0)
    account_risk_budget_pct: float = Field(default=0.01, gt=0.0, le=0.10)
    max_single_position_pct: float = Field(default=0.15, gt=0.0, le=1.0)


class TradePlan(BaseModel):
    symbol: str
    horizon: Literal["short_term", "medium_term", "long_term"]
    entry_condition: str
    current_price: float
    suggested_entry_price: float
    stop_loss_price: float
    stop_loss_method: str
    take_profit_targets: List[Dict[str, Any]]
    reward_risk_ratio: float
    meets_rr_gate: bool
    risk_budget_pct: float
    suggested_position_pct: float
    max_position_pct: float
    valid_until: str
    invalidation_conditions: List[str]
    evidence_refs: List[str]
    currency: str


class StockScoreResponse(BaseModel):
    symbol: str
    canonical_symbol: str
    name: str
    market: str
    price: float
    currency: str
    investment: DimensionScoreDetail
    timing: DimensionScoreDetail
    risk: DimensionScoreDetail
    composite_rank_score: float
    signal_level: SignalLevel
    decision_label: str
    decision_action: str
    matched_rule: str
    trade_plan: Optional[TradePlan] = None
    provenance: DataProvenance


class BacktestRequest(BaseModel):
    strategy_id: str
    symbols: List[str] = Field(..., min_length=1, max_length=20)
    start_date: str
    end_date: str
    style: Literal["long", "swing", "intraday"] = "swing"
    initial_capital: float = Field(default=100000.0, gt=0.0)
    benchmark: str = "SPY"
    commission_rate: float = Field(default=0.0005, ge=0.0, le=0.05)
    slippage_rate: float = Field(default=0.0005, ge=0.0, le=0.05)
    max_positions: int = Field(default=5, ge=1, le=20)
    max_single_weight: float = Field(default=0.35, gt=0.0, le=1.0)
    stop_loss_pct: Optional[float] = Field(default=0.10, ge=0.01, le=0.50)
    take_profit_pct: Optional[float] = Field(default=0.25, ge=0.02, le=2.0)
    rebalance_days: int = Field(default=5, ge=1, le=60)
    allow_short: bool = False
    strategy_params: Dict[str, Any] = Field(default_factory=dict)


class WatchlistItemCreate(BaseModel):
    symbol: str
    notes: str = ""


class SignalStatusUpdate(BaseModel):
    status: SignalStatus
    actor: str = "operator"
    comment: str = ""


class SettingsUpdateRequest(BaseModel):
    score_weights: Optional[ScoreWeightsConfig] = None
    decision_matrix: Optional[DecisionMatrixConfig] = None
    llm_provider: Optional[str] = None
    llm_base_url: Optional[str] = None
    llm_model: Optional[str] = None
    llm_api_key: Optional[str] = None
    scheduler_interval_minutes: Optional[int] = Field(default=None, ge=5, le=1440)
