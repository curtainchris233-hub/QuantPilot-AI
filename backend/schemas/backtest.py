"""Authoritative OpenAPI response schemas for /api/backtest/*."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from schemas.common import FactorAvailabilityItem, FlexibleSchema


class StrategySpecItem(FlexibleSchema):
    id: str
    name: str
    description: str
    default_params: Dict[str, Any] = {}
    family: Optional[str] = None
    economic_rationale: Optional[str] = None
    applicable_markets: Optional[List[str]] = None
    supported_intervals: Optional[List[str]] = None
    risk_budget_pct: Optional[float] = None
    execution_conditions: Optional[str] = None
    invalidation_conditions: Optional[str] = None
    param_bounds: Optional[Dict[str, Any]] = None


class BacktestRunResponse(FlexibleSchema):
    success: bool
    result_id: str
    execution_stage: str = "HISTORICAL_BACKTEST"
    data_as_of: Optional[str] = None
    runtime: Dict[str, Any] = {}
    data_contract: Dict[str, Any] = {}
    workflow: Dict[str, Any] = {}
    gate: Optional[Dict[str, Any]] = None
    strategy: Dict[str, Any] = {}
    execution_rules: Optional[Dict[str, Any]] = None
    benchmark: Dict[str, Any] = {}
    benchmark_mode: Optional[str] = None
    benchmark_error: Optional[str] = None
    period: Any = None
    metrics: Dict[str, Any] = {}
    equity_curve: List[Dict[str, Any]] = []
    trades: List[Dict[str, Any]] = []
    research_verdict: Optional[Dict[str, Any]] = None
    experiment_trial: Optional[Dict[str, Any]] = None
    factor_availability: List[FactorAvailabilityItem] = []
    request: Optional[Dict[str, Any]] = None
    completed_at: Optional[str] = None


class BacktestRuntimeHealthResponse(FlexibleSchema):
    status: str
    ready: bool
    checked_at_utc: str
    cache_ttl_sec: int = 30
    dependencies: Dict[str, Any] = {}
    missing_dependencies: List[str] = []
    python_version: Optional[str] = None
    implementation: Optional[str] = None
    probe_exit_code: Optional[int] = None
    error_code: Optional[str] = None
    message_zh: str


class WalkForwardResponse(FlexibleSchema):
    success: bool
    result_id: str
    symbol: str
    strategy_id: str
    verdict: str
    verdict_label: Optional[str] = None
    folds: List[Dict[str, Any]] = []
    summary: Dict[str, Any] = {}
    period: str
    request: Dict[str, Any] = {}
    factor_availability: List[FactorAvailabilityItem] = []
    completed_at: str


class BatchValidateResponse(FlexibleSchema):
    strategy_id: str
    count: int
    succeeded_count: int
    leaderboard: List[Dict[str, Any]] = []
    portfolio_allocation: Optional[Dict[str, Any]] = None
    period: str
    completed_at: str


class CashParkingResponse(FlexibleSchema):
    success: bool
    mode: str
    symbol: Optional[str] = None
    satellite_symbols: Optional[List[str]] = None
    strategy_id: Optional[str] = None
    parking: Dict[str, Any] = {}
    attribution: Dict[str, Any] = {}
    parked_metrics: Dict[str, Any] = {}
    unparked_metrics: Dict[str, Any] = {}
    equity_curve: List[Dict[str, Any]] = []
    period: str
    completed_at: str


class ParamHeatmapResponse(FlexibleSchema):
    success: bool
    symbol: str
    strategy_id: str
    x_param: str
    x_label: Optional[str] = None
    x_values: List[Any] = []
    y_param: str
    y_label: Optional[str] = None
    y_values: List[Any] = []
    verdict: Optional[str] = None
    plateau_ratio_pct: Optional[float] = None
    recommended_cell: Optional[Dict[str, Any]] = None
    cells: Optional[List[Dict[str, Any]]] = None
    period: str
    completed_at: str


class MonteCarloResponse(FlexibleSchema):
    success: bool
    verdict: str
    verdict_label_zh: str
    trade_count: int
    n_sims: int
    summary: Dict[str, Any] = {}
    fan_curve: List[Dict[str, Any]] = []
    dd_histogram: List[Dict[str, Any]] = []
    symbol: Optional[str] = None
    strategy_id: str
    completed_at: str
