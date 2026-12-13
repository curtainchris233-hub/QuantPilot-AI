"""Authoritative OpenAPI response schemas for /api/strategy-lab/*."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from schemas.common import FlexibleSchema


class StrategyLabOverviewResponse(FlexibleSchema):
    generated_at: str
    counts: Dict[str, int] = {}
    frozen_default_thresholds: Dict[str, Any] = {}
    leaderboard: List[Dict[str, Any]] = []
    triage: Dict[str, Any] = {}
    recent_drift_events: List[Dict[str, Any]] = []


class StrategyVersionsListResponse(FlexibleSchema):
    count: int
    items: List[Dict[str, Any]] = []


class StrategyVersionEnvelopeResponse(FlexibleSchema):
    version: Dict[str, Any]


class ValidationReportResponse(FlexibleSchema):
    id: Optional[int] = None
    strategy_version_id: Optional[int] = None
    strategy_id: str
    symbol: str
    market: str
    overall_status: str
    core_10_passed: bool
    passed_stages_count: int
    stages: List[Dict[str, Any]] = []
    failure_reasons: Optional[List[str]] = None
    recommendation: Optional[str] = None
    recommendation_zh: Optional[str] = None


class ValidationReportsListResponse(FlexibleSchema):
    count: int
    items: List[ValidationReportResponse] = []


class ExperimentTrialsListResponse(FlexibleSchema):
    total_records: int
    total_trials_searched: int
    failed_or_eliminated_count: int = 0
    append_only: bool = True
    items: List[Dict[str, Any]] = []


class PromoteShadowResponse(FlexibleSchema):
    version: Dict[str, Any]
    shadow_session: Dict[str, Any]


class StrategyDriftCheckResponse(FlexibleSchema):
    checked_at: str
    events_count: int = 0
    auto_paused_versions: List[Any] = []
    events: List[Dict[str, Any]] = []


class FactorCatalogListResponse(FlexibleSchema):
    count: int
    items: List[Dict[str, Any]] = []


class FactorEvaluationResponse(FlexibleSchema):
    success: Optional[bool] = None
    reason: Optional[str] = None
    symbol: Optional[str] = None
    market: Optional[str] = None
    symbols: Optional[List[str]] = None
    symbols_count: Optional[int] = None
    bars_evaluated: Optional[int] = None
    horizon_bars: Optional[int] = None
    cost_bps: Optional[float] = None
    causality_audit: Optional[Dict[str, Any]] = None
    effective_count: Optional[int] = None
    factors: List[Dict[str, Any]] = []


class StrategyFamiliesListResponse(FlexibleSchema):
    count: int
    items: List[Dict[str, Any]] = []


class FamilyArenaRunResponse(FlexibleSchema):
    primary_symbol: str
    primary_market: str
    interval: str
    frozen_thresholds: Dict[str, Any] = {}
    families_total: int
    validated_count: int = 0
    eliminated_count: int = 0
    not_applicable_count: int = 0
    honesty_statement_zh: Optional[str] = None
    leaderboard: List[Dict[str, Any]] = []


class StrategyHorizonCompareResponse(FlexibleSchema):
    symbol: Optional[str] = None
    strategy_id: Optional[str] = None
    interval: Optional[str] = None
    horizons: List[Dict[str, Any]] = []
    bars_evaluated: Optional[int] = None


class StrategyTimeframeCompareResponse(FlexibleSchema):
    symbol: Optional[str] = None
    strategy_id: Optional[str] = None
    timeframes: List[Dict[str, Any]] = []
    honesty_statement_zh: Optional[str] = None


class RdSandboxSpecResponse(FlexibleSchema):
    sandbox: Dict[str, Any] = {}
    frozen_thresholds: Dict[str, Any] = {}
    governance_rules_zh: List[str] = []


class RdOverviewResponse(FlexibleSchema):
    append_only: bool = True
    frozen_thresholds: Dict[str, Any] = {}
    sandbox_spec: Dict[str, Any] = {}
    counts: Dict[str, int] = {}
    sessions: List[Dict[str, Any]] = []
    hypotheses: List[Dict[str, Any]] = []


class RdDiscoveryRunResponse(FlexibleSchema):
    session: Optional[Dict[str, Any]] = None
    hypothesis: Optional[Dict[str, Any]] = None
    hypotheses: Optional[List[Dict[str, Any]]] = None
    cumulative_rd_trials: Optional[int] = None
    governance_guarantees: Optional[Dict[str, Any]] = None
