"""Authoritative OpenAPI response schemas for /api/trading/*."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Union
from schemas.common import FlexibleSchema


class BrokerAccountsListResponse(FlexibleSchema):
    count: int
    accounts: List[Dict[str, Any]] = []
    catalog: List[Dict[str, Any]] = []


class BrokerAccountMutationResponse(FlexibleSchema):
    status: str
    account: Dict[str, Any]


class BrokerAccountDeleteResponse(FlexibleSchema):
    deleted: bool
    account_id: int


class BrokerAccountTestResponse(FlexibleSchema):
    ok: bool
    broker_type: Optional[str] = None
    environment: Optional[str] = None
    latency_ms: Optional[float] = None
    message: Optional[str] = None


class BrokerAccountSyncResponse(FlexibleSchema):
    ok: bool
    account: Dict[str, Any]
    snapshot: Optional[Dict[str, Any]] = None


class AggregatedPortfolioResponse(FlexibleSchema):
    as_of: str
    accounts_count: int
    totals_by_currency: Dict[str, Any] = {}
    positions: List[Dict[str, Any]] = []
    accounts: List[Dict[str, Any]] = []
    pending_confirm_count: int = 0
    risk_policy: Dict[str, Any] = {}


class PortfolioDiagnosticsResponse(FlexibleSchema):
    available: bool
    reason: Optional[str] = None
    as_of: str
    source_mode: str
    source_note_zh: Optional[str] = None
    display_currency: str
    fx_quality: str
    fx_rates_per_usd: Dict[str, float] = {}
    alignment_mode: Optional[str] = None
    aligned_days: Optional[int] = None
    summary: Optional[Dict[str, Any]] = None


class RiskPolicyResponse(FlexibleSchema):
    execution_mode: str
    kill_switch_active: bool
    kill_switch_reason: Optional[str] = None
    max_single_order_pct: Optional[float] = None
    max_symbol_weight_pct: Optional[float] = None
    max_daily_loss_pct: Optional[float] = None
    max_gross_exposure_pct: Optional[float] = None
    live_unlocked: Optional[bool] = None


class RiskPolicyMutationResponse(FlexibleSchema):
    status: str
    policy: RiskPolicyResponse


class KillSwitchResponse(FlexibleSchema):
    policy: RiskPolicyResponse
    cancelled_orders: int = 0
    halted_bots: int = 0
    scope: Optional[Union[Dict[str, Any], str]] = None


class ExecutionOrdersListResponse(FlexibleSchema):
    count: int
    pending_confirm_count: int = 0
    orders: List[Dict[str, Any]] = []


class OrderExecutionOutcomeResponse(FlexibleSchema):
    duplicate: Optional[bool] = None
    duplicate_confirm: Optional[bool] = None
    idempotent_replay: Optional[bool] = None
    order: Dict[str, Any]
    risk_evaluation: Optional[Dict[str, Any]] = None
    veto_evaluation: Optional[Dict[str, Any]] = None
    laws_evaluation: Optional[Dict[str, Any]] = None


class OrderCancelResponse(FlexibleSchema):
    order: Dict[str, Any]


class ShadowSessionsListResponse(FlexibleSchema):
    count: int
    running_count: int = 0
    killed_count: int = 0
    archived_count: int = 0
    graduation_ready_count: int = 0
    sessions: List[Dict[str, Any]] = []


class ShadowSessionMutationResponse(FlexibleSchema):
    status: str
    session: Dict[str, Any]


class ShadowSessionDetailResponse(FlexibleSchema):
    id: int
    symbol: str
    strategy_id: str
    status: str
    trades: Optional[List[Dict[str, Any]]] = None


class ShadowSessionStepResponse(FlexibleSchema):
    stepped: bool
    reason: Optional[str] = None
    killed_by_mortality: Optional[bool] = None
    event_note: Optional[str] = None
    session: Dict[str, Any]


class BatchRunSummaryResponse(FlexibleSchema):
    processed: int
    results: List[Dict[str, Any]] = []


class ArchiveDeleteResponse(FlexibleSchema):
    deleted: bool
    archived: Optional[bool] = None
    preserved_in_ledger: Optional[bool] = None
    session_id: Optional[int] = None
    bot_id: Optional[int] = None


class TradeVetoEvaluationResponse(FlexibleSchema):
    symbol: str
    market: Optional[str] = None
    side: str
    strategy_id: str
    decision: str
    risk_score: float
    reason: str
    deterministic_decision: str
    triggered_rules: List[Any] = []
    devils_advocate: Any = None


class TradeLawsEvaluationResponse(FlexibleSchema):
    symbol: str
    market: str
    side: str
    equity: Optional[float] = None
    metrics: Dict[str, Any] = {}
    decision: Optional[str] = None
    laws: Optional[List[Dict[str, Any]]] = None


class TradingBotsListResponse(FlexibleSchema):
    count: int
    archived_count: int = 0
    running_count: int = 0
    halted_count: int = 0
    total_veto_blocks: int = 0
    total_signals: int = 0
    strategies: List[Any] = []
    bots: List[Dict[str, Any]] = []


class TradingBotMutationResponse(FlexibleSchema):
    status: str
    bot: Dict[str, Any]


class TradingBotDetailResponse(FlexibleSchema):
    id: int
    name: Optional[str] = None
    symbol: Optional[str] = None
    strategy_id: str
    status: str
    logs: Optional[List[Dict[str, Any]]] = None


class TradingBotRunResponse(FlexibleSchema):
    bot: Dict[str, Any]
    run_log: Dict[str, Any]


class TradeJournalResponse(FlexibleSchema):
    generated_at: str
    display_currency: str
    fx_quality: str
    summary: Dict[str, Any] = {}
    by_strategy: List[Dict[str, Any]] = []
    by_symbol: List[Dict[str, Any]] = []
    by_attribution: Any = None
    pnl_curve: List[Dict[str, Any]] = []
    roundtrips: List[Dict[str, Any]] = []
    recent_executions: List[Dict[str, Any]] = []


class TradeJournalReviewResponse(FlexibleSchema):
    generated_at: str
    summary: Dict[str, Any] = {}
    findings: List[Any] = []
    recommendations: List[Any] = []
    llm_status: Optional[str] = None
    llm_error: Optional[str] = None
    ai_coach: Optional[Any] = None


class ManualLedgerImportResponse(FlexibleSchema):
    account_id: Optional[int] = None
    status: Optional[str] = None
    imported_fills: int = 0
    imported_events: int = 0
    skipped_duplicates: int = 0
    reconciliation: Dict[str, Any] = {}


class ManualLedgerReconcileResponse(FlexibleSchema):
    account_id: Optional[int] = None
    reconciled: bool = True
    cash_by_currency: Dict[str, Any] = {}
    positions: List[Dict[str, Any]] = []
    unvalued_positions: List[Dict[str, Any]] = []
    equity: Optional[float] = None
    twr_return_pct: Optional[float] = None


class TradeJournalNoteResponse(FlexibleSchema):
    status: str = "SAVED"
    frozen_judgment_preserved: bool = True
    note: Optional[Any] = None
    order_id: Optional[int] = None


class OrdersReconcileResponse(FlexibleSchema):
    reconciled_at: str
    expired_pending_count: int = 0
    expired_order_ids: List[int] = []
    checked_submitted_count: int = 0
    reconciled_filled_count: int = 0
    reconciled_partial_count: int = 0
    reconciled_cancelled_count: int = 0
    still_open_count: int = 0
    accounts_synced: Union[int, List[int]] = 0
    details: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []


class ProtectionsStatusResponse(FlexibleSchema):
    checked_at: str
    active_count: int = 0
    global_locks: List[Dict[str, Any]] = []
    symbol_locks: List[Dict[str, Any]] = []
    rules: Union[List[Dict[str, Any]], Dict[str, Any]] = []


class StrategyPositionsListResponse(FlexibleSchema):
    count: int
    items: List[Dict[str, Any]] = []


class StrategyApprovalsListResponse(FlexibleSchema):
    count: int
    active_count: int = 0
    items: List[Dict[str, Any]] = []


class StrategyApprovalMutationResponse(FlexibleSchema):
    status: str
    approval: Dict[str, Any]


class OnchainAssetsListResponse(FlexibleSchema):
    count: int
    supported_chains: List[str] = []
    identity_rule: Optional[str] = None
    items: List[Dict[str, Any]] = []


class OnchainAssetMutationResponse(FlexibleSchema):
    status: str
    asset: Dict[str, Any]


class DexPretradeCheckResponse(FlexibleSchema):
    allowed: bool
    verdict: str
    verdict_label_zh: str
    signing_mode: str
    auto_broadcast: bool
    private_key_touched: bool
    checked_at: str
    asset: Dict[str, Any] = {}
    composite_identity: Union[Dict[str, Any], str]
    metrics: Dict[str, Any] = {}
    checks: List[Dict[str, Any]] = []
    block_reasons: List[str] = []
    warnings: List[str] = []
    unsigned_intent: Optional[Dict[str, Any]] = None
