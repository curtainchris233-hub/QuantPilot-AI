"""Authoritative OpenAPI response schemas for /api/signals/*."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from schemas.common import FlexibleSchema


class SignalItemSchema(FlexibleSchema):
    symbol: Optional[str] = None
    name: Optional[str] = None
    market: Optional[str] = None
    level: Optional[str] = None
    action: Optional[str] = None
    reason: Optional[str] = None
    price: Optional[float] = None
    composite_score: Optional[float] = None
    signal_tier: Optional[str] = None
    #: 六维研究角色的摘要与冲突（与 /api/research 同一份实现）。
    research_roles: Optional[Dict[str, Any]] = None


class ActiveSignalsResponse(FlexibleSchema):
    l1_risk_exits: List[SignalItemSchema] = []
    l2_trade_opportunities: List[SignalItemSchema] = []
    l3_watchlist: List[SignalItemSchema] = []
    evaluated_count: int = 0
    total_count: int = 0
    failed_count: int = 0
    errors: List[Dict[str, Any]] = []
    account_equity: Optional[float] = None
    as_of: Optional[str] = None
    #: 进程内评分缓存命中与启动预热进度（hits / misses / ttl_seconds / warmup）。
    cache: Optional[Dict[str, Any]] = None


class DailyBriefResponse(FlexibleSchema):
    status: str
    date: Optional[str] = None
    markdown: Optional[str] = None
    html: Optional[str] = None
    message: Optional[str] = None
    market_overview: Optional[Dict[str, Any]] = None
    l1_count: Optional[int] = None
    l2_count: Optional[int] = None
    l3_count: Optional[int] = None
    report: Optional[Dict[str, Any]] = None
    calendar_mode: Optional[str] = None
    data_note: Optional[str] = None
    generated_at: Optional[str] = None
    deliveries: Optional[List[Dict[str, Any]]] = None


class TradePlanResponse(FlexibleSchema):
    symbol: str
    side: Optional[str] = None
    horizon: Optional[str] = None
    status: str
    method: Optional[str] = None
    thesis_type: Optional[str] = None
    reason: Optional[str] = None
    entry_price: Optional[float] = None
    stop_loss: Optional[float] = None
    target_1: Optional[float] = None
    target_2: Optional[float] = None
    risk_reward_ratio: Optional[float] = None
    risk_budget_pct: Optional[float] = None
    max_risk_dollars: Optional[float] = None
    suggested_shares: Optional[float] = None
    estimated_allocation: Optional[float] = None
    position_cap_dollars: Optional[float] = None
    account_equity: Optional[float] = None
    cash_available: Optional[float] = None
    thesis: Optional[str] = None
    invalidation_condition: Optional[str] = None
    expiry_date: Optional[str] = None
    price_as_of: Optional[str] = None
    price_source: Optional[str] = None
    price_quality: Optional[str] = None
    missing_fields: Optional[List[str]] = None
    scores: Optional[Dict[str, float]] = None
    score_provenance: Optional[Dict[str, Any]] = None
    rule_disclosure_zh: Optional[str] = None
    fallback_used: Optional[List[str]] = None


class SimulatedOrderResultResponse(FlexibleSchema):
    status: str
    duplicate: bool = False
    order_id: int
    symbol: str
    currency: Optional[str] = None
    side: str
    shares: float
    filled_price: Optional[float] = None
    notional: Optional[float] = None
    commission: Optional[float] = None
    slippage: Optional[float] = None
    cash_before: Optional[float] = None
    cash_after: Optional[float] = None
    #: 现金与换算后名义额使用的账户基础货币（例如 USD），notional 仍是标的计价货币。
    cash_currency: Optional[str] = None
    notional_base: Optional[float] = None
    fx_rate_to_base: Optional[float] = None
    executed_at: Optional[str] = None
    message: Optional[str] = None


class SimulatedPortfolioResponse(FlexibleSchema):
    account_available: bool
    cash_source: Optional[str] = None
    account_base_currency: Optional[str] = None
    display_currency: str
    fx_quality: Optional[str] = None
    fx_rates_per_usd: Optional[Dict[str, float]] = None
    message: Optional[str] = None
    cash: Optional[float] = None
    starting_cash: Optional[float] = None
    holdings_value: float = 0.0
    total_nav: Optional[float] = None
    total_unrealized_pnl: float = 0.0
    asset_alpha_pnl: Optional[float] = None
    fx_translation_pnl: Optional[float] = None
    realized_return_pct: Optional[float] = None
    currency_exposure: List[Dict[str, Any]] = []
    multi_fx_views: Optional[Dict[str, Any]] = None
    holdings: List[Dict[str, Any]] = []
    recent_orders: List[Dict[str, Any]] = []
    price_errors: List[Dict[str, Any]] = []
    as_of: str


class SignalLedgerResponse(FlexibleSchema):
    days: int
    total_records: int
    simulations_excluded: Optional[int] = None
    formal_signals_count: Optional[int] = None
    research_candidates_count: Optional[int] = None
    avg_expectation_drift_pct: Optional[float] = None
    settled_total: int = 0
    long_stats: Dict[str, Any] = {}
    defense_stats: Dict[str, Any] = {}
    calibration: Optional[Dict[str, Any]] = None
    items: List[Dict[str, Any]] = []


class SignalLedgerBackfillResponse(FlexibleSchema):
    backfill: Dict[str, Any]
    ledger: SignalLedgerResponse


class SignalCalibrationResponse(FlexibleSchema):
    days: int
    filters: Dict[str, Any] = {}
    total_ledger_records: int = 0
    resolved_count: Optional[int] = None
    brier_score: Optional[float] = None
    bins: Optional[List[Dict[str, Any]]] = None


class WebhookIngestResponse(FlexibleSchema):
    duplicate: bool = False
    human_confirm_required: bool = True
    auto_executed: bool = False
    research_only: bool = False
    blocking_reasons: List[str] = []
    event: Dict[str, Any]


class WebhookEventsListResponse(FlexibleSchema):
    bridge: Dict[str, Any]
    summary: Dict[str, Any]
    items: List[Dict[str, Any]] = []


class WebhookSecretStatusResponse(FlexibleSchema):
    configured: Optional[bool] = None
    secret_masked: Optional[str] = None
    status: Optional[str] = None
    updated_at: Optional[str] = None


class WeeklyDigestResponse(FlexibleSchema):
    status: str
    period_key: Optional[str] = None
    week_start: Optional[str] = None
    week_end: Optional[str] = None
    base_currency: Optional[str] = None
    markdown: Optional[str] = None
    sections: Optional[Dict[str, Any]] = None
    generated_at: Optional[str] = None


class WeeklyDigestPushResponse(FlexibleSchema):
    period_key: str
    week_start: str
    week_end: str
    digest_status: str
    dispatch: Dict[str, Any]
