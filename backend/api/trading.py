"""FastAPI Router for Multi-Broker Accounts, Unified Portfolio Sync, Hard Risk Guard & Order Execution."""

from __future__ import annotations

import json
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, HTTPException, Query, Request

from data_gateway.symbols import InvalidSymbolError
from schemas.trading import (
    AggregatedPortfolioResponse,
    ArchiveDeleteResponse,
    BatchRunSummaryResponse,
    BrokerAccountDeleteResponse,
    BrokerAccountMutationResponse,
    BrokerAccountSyncResponse,
    BrokerAccountTestResponse,
    BrokerAccountsListResponse,
    DexPretradeCheckResponse,
    ExecutionOrdersListResponse,
    KillSwitchResponse,
    ManualLedgerImportResponse,
    ManualLedgerReconcileResponse,
    OnchainAssetMutationResponse,
    OnchainAssetsListResponse,
    OrderCancelResponse,
    OrderExecutionOutcomeResponse,
    OrdersReconcileResponse,
    PortfolioDiagnosticsResponse,
    ProtectionsStatusResponse,
    RiskPolicyMutationResponse,
    RiskPolicyResponse,
    ShadowSessionDetailResponse,
    ShadowSessionMutationResponse,
    ShadowSessionStepResponse,
    ShadowSessionsListResponse,
    StrategyApprovalMutationResponse,
    StrategyApprovalsListResponse,
    StrategyPositionsListResponse,
    TradeJournalNoteResponse,
    TradeJournalResponse,
    TradeJournalReviewResponse,
    TradeLawsEvaluationResponse,
    TradeVetoEvaluationResponse,
    TradingBotDetailResponse,
    TradingBotMutationResponse,
    TradingBotRunResponse,
    TradingBotsListResponse,
)
from trading.brokers.base import BrokerAdapterError
from trading.execution_service import (
    cancel_execution_order,
    confirm_pending_order,
    create_broker_account,
    create_manual_ledger_account,
    delete_broker_account,
    get_aggregated_portfolio,
    get_risk_policy,
    import_manual_ledger_csv,
    list_broker_accounts,
    list_execution_orders,
    reconcile_manual_ledger_account,
    set_kill_switch,
    submit_order_intent,
    sync_broker_account,
    test_broker_account,
    unlock_live_auto,
    update_broker_account,
    update_risk_policy,
)

router = APIRouter(prefix="/api/trading", tags=["AI Trading & Broker Hub"])


@router.get(
    "/accounts",
    response_model=BrokerAccountsListResponse,
    response_model_exclude_unset=True,
)
def api_list_accounts():
    return list_broker_accounts()


@router.post(
    "/accounts",
    response_model=BrokerAccountMutationResponse,
    response_model_exclude_unset=True,
)
def api_create_account(payload: Dict[str, Any] = Body(...)):
    try:
        return {"status": "CREATED", "account": create_broker_account(payload)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_ACCOUNT", "message": str(exc)}) from exc


@router.post(
    "/accounts/manual",
    response_model=BrokerAccountMutationResponse,
    response_model_exclude_unset=True,
)
def api_create_manual_account(payload: Dict[str, Any] = Body(default={})):
    try:
        return {"status": "CREATED", "account": create_manual_ledger_account(payload or {})}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_MANUAL_ACCOUNT", "message": str(exc)}) from exc


@router.post(
    "/accounts/{account_id}/import-csv",
    response_model=ManualLedgerImportResponse,
    response_model_exclude_unset=True,
)
def api_import_manual_csv(account_id: int, payload: Dict[str, Any] = Body(...)):
    try:
        return import_manual_ledger_csv(account_id, payload)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_CSV_IMPORT", "message": str(exc)}) from exc


@router.get(
    "/accounts/{account_id}/reconcile",
    response_model=ManualLedgerReconcileResponse,
    response_model_exclude_unset=True,
)
def api_reconcile_manual_account_get(
    account_id: int,
    mark_prices_json: Optional[str] = Query(default=None, description="Optional JSON map of symbol->mark price"),
    fetch_market_prices: bool = Query(default=True),
):
    mark_prices: Optional[Dict[str, Optional[float]]] = None
    if mark_prices_json:
        try:
            parsed = json.loads(mark_prices_json)
            if isinstance(parsed, dict):
                mark_prices = parsed
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail={"code": "INVALID_MARK_PRICES", "message": f"mark_prices_json 解析失败：{exc}"},
            ) from exc
    try:
        return reconcile_manual_ledger_account(
            account_id,
            mark_prices=mark_prices,
            persist_snapshot=False,
            fetch_market_prices=fetch_market_prices,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc


@router.patch(
    "/accounts/{account_id}",
    response_model=BrokerAccountMutationResponse,
    response_model_exclude_unset=True,
)
def api_update_account(account_id: int, payload: Dict[str, Any] = Body(...)):
    try:
        return {"status": "UPDATED", "account": update_broker_account(account_id, payload)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_ACCOUNT", "message": str(exc)}) from exc


@router.delete(
    "/accounts/{account_id}",
    response_model=BrokerAccountDeleteResponse,
    response_model_exclude_unset=True,
)
def api_delete_account(account_id: int):
    try:
        return delete_broker_account(account_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "CANNOT_DELETE", "message": str(exc)}) from exc


@router.post(
    "/accounts/{account_id}/test",
    response_model=BrokerAccountTestResponse,
    response_model_exclude_unset=True,
)
def api_test_account(account_id: int):
    try:
        return test_broker_account(account_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc


@router.post(
    "/accounts/{account_id}/sync",
    response_model=BrokerAccountSyncResponse,
    response_model_exclude_unset=True,
)
def api_sync_account(account_id: int):
    try:
        return sync_broker_account(account_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except BrokerAdapterError as exc:
        raise HTTPException(status_code=502, detail={"code": exc.code, "message": str(exc)}) from exc


@router.get(
    "/portfolio/overview",
    response_model=AggregatedPortfolioResponse,
    response_model_exclude_unset=True,
)
def api_portfolio_overview():
    return get_aggregated_portfolio()


@router.get(
    "/portfolio/diagnostics",
    response_model=PortfolioDiagnosticsResponse,
    response_model_exclude_unset=True,
)
def api_portfolio_diagnostics(
    request: Request,
    base_currency: str = Query(default="CNY", description="Display currency: CNY, USD, or HKD"),
    target_vol_pct: float = Query(default=12.0, ge=2.0, le=60.0),
):
    from trading.portfolio_diagnostics import compute_portfolio_diagnostics

    public_only = not bool(getattr(request.state, "can_access_private_data", True))
    return compute_portfolio_diagnostics(
        base_currency=base_currency,
        public_only=public_only,
        target_vol_pct=target_vol_pct,
    )


@router.post(
    "/portfolio/diagnostics",
    response_model=PortfolioDiagnosticsResponse,
    response_model_exclude_unset=True,
)
def api_custom_portfolio_diagnostics(payload: Dict[str, Any] = Body(...)):
    from trading.portfolio_diagnostics import compute_portfolio_diagnostics

    base_ccy = str(payload.get("base_currency") or "CNY")
    items = payload.get("items")
    if not isinstance(items, list) or len(items) < 2:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_BASKET", "message": "自定义组合诊断至少需提供 2 只标的（items）。"},
        )
    target_vol_raw = payload.get("target_vol_pct")
    target_vol_pct = float(target_vol_raw) if target_vol_raw not in (None, "") else 12.0
    constraints = payload.get("constraints") if isinstance(payload.get("constraints"), dict) else None
    try:
        return compute_portfolio_diagnostics(
            base_currency=base_ccy,
            custom_items=items,
            public_only=True,
            target_vol_pct=target_vol_pct,
            constraints=constraints,
        )
    except (InvalidSymbolError, ValueError) as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_BASKET", "message": str(exc)},
        ) from exc


@router.get(
    "/risk-policy",
    response_model=RiskPolicyResponse,
    response_model_exclude_unset=True,
)
def api_get_risk_policy():
    return get_risk_policy()


@router.post(
    "/risk-policy",
    response_model=RiskPolicyMutationResponse,
    response_model_exclude_unset=True,
)
def api_update_risk_policy(payload: Dict[str, Any] = Body(...)):
    try:
        return {"status": "UPDATED", "policy": update_risk_policy(payload)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_POLICY", "message": str(exc)}) from exc


@router.post(
    "/unlock-live",
    response_model=RiskPolicyMutationResponse,
    response_model_exclude_unset=True,
)
def api_unlock_live(payload: Dict[str, Any] = Body(...)):
    phrase = str(payload.get("confirmation_phrase") or "")
    try:
        return {"status": "UNLOCKED", "policy": unlock_live_auto(phrase)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_PHRASE", "message": str(exc)}) from exc


@router.post(
    "/kill-switch",
    response_model=KillSwitchResponse,
    response_model_exclude_unset=True,
)
def api_kill_switch(payload: Dict[str, Any] = Body(...)):
    from security.local_auth import is_local_research_mode

    active = bool(payload.get("active", True))
    reason = str(payload.get("reason") or "")
    cancel_open = bool(payload.get("cancel_open_orders", True))
    return set_kill_switch(
        active=active,
        reason=reason,
        cancel_open_orders=cancel_open,
        local_paper_only=is_local_research_mode(),
        scope_payload=payload,
    )


@router.get(
    "/orders",
    response_model=ExecutionOrdersListResponse,
    response_model_exclude_unset=True,
)
def api_list_orders(
    account_id: Optional[int] = Query(default=None),
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
):
    return list_execution_orders(account_id=account_id, status=status, limit=limit)


@router.post(
    "/orders/intent",
    response_model=OrderExecutionOutcomeResponse,
    response_model_exclude_unset=True,
)
def api_submit_order_intent(payload: Dict[str, Any] = Body(...)):
    try:
        return submit_order_intent(payload)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except (InvalidSymbolError, ValueError) as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_ORDER", "message": str(exc)}) from exc


@router.post(
    "/orders/{order_id}/confirm",
    response_model=OrderExecutionOutcomeResponse,
    response_model_exclude_unset=True,
)
def api_confirm_order(order_id: int):
    try:
        return confirm_pending_order(order_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_STATE", "message": str(exc)}) from exc


@router.post(
    "/orders/{order_id}/cancel",
    response_model=OrderCancelResponse,
    response_model_exclude_unset=True,
)
def api_cancel_order(order_id: int):
    try:
        return cancel_execution_order(order_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except (ValueError, BrokerAdapterError) as exc:
        raise HTTPException(status_code=400, detail={"code": "CANCEL_FAILED", "message": str(exc)}) from exc


# ------------------------------------------------------------------
# Zero-Capital Shadow Trading & Mortality Obituaries (Phase B)
# ------------------------------------------------------------------


@router.get(
    "/shadow/sessions",
    response_model=ShadowSessionsListResponse,
    response_model_exclude_unset=True,
)
def api_list_shadow_sessions():
    from trading.shadow_engine import list_shadow_sessions
    return list_shadow_sessions()


@router.post(
    "/shadow/sessions",
    response_model=ShadowSessionMutationResponse,
    response_model_exclude_unset=True,
)
def api_create_shadow_session(payload: Dict[str, Any] = Body(...)):
    from trading.shadow_engine import create_shadow_session, find_reusable_shadow_session
    try:
        existing = find_reusable_shadow_session(payload)
        if existing is not None:
            return {"status": "EXISTING", "session": existing}
        return {"status": "CREATED", "session": create_shadow_session(payload)}
    except (InvalidSymbolError, ValueError) as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SHADOW", "message": str(exc)}) from exc


@router.get(
    "/shadow/sessions/{session_id}",
    response_model=ShadowSessionDetailResponse,
    response_model_exclude_unset=True,
)
def api_get_shadow_session(session_id: int):
    from trading.shadow_engine import get_shadow_session_detail
    try:
        return get_shadow_session_detail(session_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc


@router.post(
    "/shadow/sessions/{session_id}/step",
    response_model=ShadowSessionStepResponse,
    response_model_exclude_unset=True,
)
def api_step_shadow_session(session_id: int, force_refresh: bool = Query(default=False)):
    from trading.shadow_engine import step_shadow_session
    try:
        return step_shadow_session(session_id, force_refresh=force_refresh)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc


@router.post(
    "/shadow/sessions/step-all",
    response_model=BatchRunSummaryResponse,
    response_model_exclude_unset=True,
)
def api_step_all_shadow_sessions(force_refresh: bool = Query(default=False)):
    from trading.shadow_engine import step_all_running_shadow_sessions
    return step_all_running_shadow_sessions(force_refresh=force_refresh)


@router.patch(
    "/shadow/sessions/{session_id}",
    response_model=ShadowSessionMutationResponse,
    response_model_exclude_unset=True,
)
def api_update_shadow_session(session_id: int, payload: Dict[str, Any] = Body(...)):
    from trading.shadow_engine import update_shadow_session_status
    try:
        return {"status": "UPDATED", "session": update_shadow_session_status(session_id, str(payload.get("status") or ""))}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_STATE", "message": str(exc)}) from exc


@router.delete(
    "/shadow/sessions/{session_id}",
    response_model=ArchiveDeleteResponse,
    response_model_exclude_unset=True,
)
def api_delete_shadow_session(session_id: int):
    from trading.shadow_engine import delete_shadow_session
    try:
        return delete_shadow_session(session_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc


# ------------------------------------------------------------------
# AI Black-Swan Veto, Autonomous Trading Bots & Trade Journal (Phase C)
# ------------------------------------------------------------------


@router.post(
    "/veto/evaluate",
    response_model=TradeVetoEvaluationResponse,
    response_model_exclude_unset=True,
)
def api_evaluate_trade_veto(payload: Dict[str, Any] = Body(...)):
    from trading.ai_veto import evaluate_trade_veto
    try:
        return evaluate_trade_veto(
            symbol=str(payload.get("symbol") or ""),
            side=str(payload.get("side") or "BUY"),
            strategy_id=str(payload.get("strategy_id") or "manual"),
            entry_price=float(payload["entry_price"]) if payload.get("entry_price") not in (None, "") else None,
            stop_loss_price=float(payload["stop_loss_price"]) if payload.get("stop_loss_price") not in (None, "") else None,
            take_profit_price=float(payload["take_profit_price"]) if payload.get("take_profit_price") not in (None, "") else None,
            fail_safe_mode=str(payload.get("fail_safe_mode") or "DETERMINISTIC_ONLY"),
            enable_llm=bool(payload.get("enable_llm", True)),
        )
    except (InvalidSymbolError, ValueError) as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_VETO_INPUT", "message": str(exc)}) from exc


@router.post(
    "/laws/evaluate",
    response_model=TradeLawsEvaluationResponse,
    response_model_exclude_unset=True,
)
def api_evaluate_trade_laws(payload: Dict[str, Any] = Body(...)):
    """Evaluate all 18 post-LLM stricter-only deterministic trading laws and Brier calibration."""
    from trading.trade_laws import evaluate_symbol_trade_laws

    try:
        return evaluate_symbol_trade_laws(payload)
    except (InvalidSymbolError, ValueError) as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_LAWS_INPUT", "message": str(exc)}) from exc


@router.get(
    "/bots",
    response_model=TradingBotsListResponse,
    response_model_exclude_unset=True,
)
def api_list_trading_bots():
    from trading.bot_runner import list_trading_bots
    return list_trading_bots()


@router.post(
    "/bots",
    response_model=TradingBotMutationResponse,
    response_model_exclude_unset=True,
)
def api_create_trading_bot(payload: Dict[str, Any] = Body(...)):
    from trading.bot_runner import create_trading_bot
    try:
        return {"status": "CREATED", "bot": create_trading_bot(payload)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except (InvalidSymbolError, ValueError) as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_BOT", "message": str(exc)}) from exc


@router.post(
    "/bots/run-all",
    response_model=BatchRunSummaryResponse,
    response_model_exclude_unset=True,
)
def api_run_all_trading_bots(force_refresh: bool = Query(default=False)):
    from trading.bot_runner import run_all_active_bots
    return run_all_active_bots(force_refresh=force_refresh)


@router.get(
    "/bots/{bot_id}",
    response_model=TradingBotDetailResponse,
    response_model_exclude_unset=True,
)
def api_get_trading_bot(bot_id: int):
    from trading.bot_runner import get_trading_bot_detail
    try:
        return get_trading_bot_detail(bot_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc


@router.patch(
    "/bots/{bot_id}",
    response_model=TradingBotMutationResponse,
    response_model_exclude_unset=True,
)
def api_update_trading_bot(bot_id: int, payload: Dict[str, Any] = Body(...)):
    from trading.bot_runner import update_trading_bot
    try:
        return {"status": "UPDATED", "bot": update_trading_bot(bot_id, payload)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except (InvalidSymbolError, ValueError) as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_BOT_UPDATE", "message": str(exc)}) from exc


@router.delete(
    "/bots/{bot_id}",
    response_model=ArchiveDeleteResponse,
    response_model_exclude_unset=True,
)
def api_delete_trading_bot(bot_id: int):
    from trading.bot_runner import delete_trading_bot
    try:
        return delete_trading_bot(bot_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc


@router.post(
    "/bots/{bot_id}/run",
    response_model=TradingBotRunResponse,
    response_model_exclude_unset=True,
)
def api_run_trading_bot(
    bot_id: int,
    dry_run: bool = Query(default=False),
    force_refresh: bool = Query(default=False),
):
    from trading.bot_runner import run_bot_once
    try:
        return run_bot_once(bot_id, dry_run=dry_run, force_refresh=force_refresh)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc


@router.get(
    "/journal",
    response_model=TradeJournalResponse,
    response_model_exclude_unset=True,
)
def api_get_trade_journal(
    account_id: Optional[int] = Query(default=None),
    strategy_id: Optional[str] = Query(default=None),
    symbol: Optional[str] = Query(default=None),
    base_currency: Optional[str] = Query(default=None, description="Display currency: CNY | USD | HKD"),
    include_virtual: bool = Query(default=False),
    book: Optional[str] = Query(default=None, description="Book filter: all | local_paper | manual_imported | read_only_external | virtual_deployments"),
    limit: int = Query(default=100, ge=1, le=200),
):
    from trading.journal import get_trade_journal
    return get_trade_journal(
        account_id=account_id,
        strategy_id=strategy_id,
        symbol=symbol,
        limit=limit,
        base_currency=base_currency,
        include_virtual=include_virtual,
        book=book,
    )


@router.patch(
    "/journal/notes/{order_id}",
    response_model=TradeJournalNoteResponse,
    response_model_exclude_unset=True,
)
def api_patch_journal_note(order_id: int, payload: Dict[str, Any] = Body(...)):
    from trading.journal import save_trade_journal_note

    try:
        return save_trade_journal_note(order_id, payload or {})
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_NOTE", "message": str(exc)}) from exc


@router.post(
    "/journal/notes",
    response_model=TradeJournalNoteResponse,
    response_model_exclude_unset=True,
)
def api_post_journal_note(payload: Dict[str, Any] = Body(...)):
    from trading.journal import save_trade_journal_note

    raw_oid = payload.get("order_id") if isinstance(payload, dict) else None
    if raw_oid in (None, ""):
        raise HTTPException(status_code=400, detail={"code": "INVALID_NOTE", "message": "缺少 order_id。"})
    try:
        return save_trade_journal_note(int(raw_oid), payload)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_NOTE", "message": str(exc)}) from exc


@router.post(
    "/journal/review",
    response_model=TradeJournalReviewResponse,
    response_model_exclude_unset=True,
)
def api_generate_journal_review(payload: Dict[str, Any] = Body(default={})):
    from trading.journal import generate_journal_review
    acct_raw = payload.get("account_id") if isinstance(payload, dict) else None
    strat_raw = payload.get("strategy_id") if isinstance(payload, dict) else None
    return generate_journal_review(
        account_id=int(acct_raw) if acct_raw not in (None, "") else None,
        strategy_id=str(strat_raw).strip() if strat_raw else None,
    )


# ------------------------------------------------------------------
# Production Hardening: Order Reconciliation & Composable Protections
# ------------------------------------------------------------------


@router.post(
    "/orders/reconcile",
    response_model=OrdersReconcileResponse,
    response_model_exclude_unset=True,
)
def api_reconcile_orders(
    account_id: Optional[int] = Query(default=None),
    expire_pending: bool = Query(default=True),
):
    from trading.execution_service import reconcile_open_orders
    return reconcile_open_orders(account_id=account_id, expire_pending=expire_pending)


@router.post(
    "/accounts/{account_id}/reconcile",
    response_model=OrdersReconcileResponse,
    response_model_exclude_unset=True,
)
def api_reconcile_account_orders(
    account_id: int,
    expire_pending: bool = Query(default=True),
):
    from trading.execution_service import reconcile_account_orders

    try:
        return reconcile_account_orders(account_id=account_id, expire_pending=expire_pending)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get(
    "/protections/status",
    response_model=ProtectionsStatusResponse,
    response_model_exclude_unset=True,
)
def api_protections_status(account_id: Optional[int] = Query(default=None)):
    from trading.protections import get_protections_status
    return get_protections_status(account_id=account_id)


# ------------------------------------------------------------------
# Milestone M4: Per-Strategy Live Approvals, Strategy Attribution & On-Chain DEX Risk
# ------------------------------------------------------------------


@router.get(
    "/strategy-positions",
    response_model=StrategyPositionsListResponse,
    response_model_exclude_unset=True,
)
def api_list_strategy_positions(account_id: Optional[int] = Query(default=None)):
    from trading.execution_service import list_strategy_positions

    return list_strategy_positions(account_id=account_id)


@router.get(
    "/approvals",
    response_model=StrategyApprovalsListResponse,
    response_model_exclude_unset=True,
)
def api_list_strategy_approvals(
    account_id: Optional[int] = Query(default=None),
    strategy_version_id: Optional[int] = Query(default=None),
    active_only: bool = Query(default=False),
):
    from strategy_lab.registry import list_strategy_approvals

    return list_strategy_approvals(
        account_id=account_id,
        strategy_version_id=strategy_version_id,
        active_only=active_only,
    )


@router.post(
    "/approvals",
    response_model=StrategyApprovalMutationResponse,
    response_model_exclude_unset=True,
)
def api_create_strategy_approval(payload: Dict[str, Any] = Body(...)):
    from strategy_lab.registry import create_strategy_approval

    try:
        return {"status": "APPROVED", "approval": create_strategy_approval(payload)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except (InvalidSymbolError, ValueError) as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_APPROVAL", "message": str(exc)}) from exc


@router.post(
    "/approvals/{approval_id}/revoke",
    response_model=StrategyApprovalMutationResponse,
    response_model_exclude_unset=True,
)
def api_revoke_strategy_approval(approval_id: int, payload: Optional[Dict[str, Any]] = Body(default=None)):
    from strategy_lab.registry import revoke_strategy_approval

    body = dict(payload or {})
    try:
        return {
            "status": "REVOKED",
            "approval": revoke_strategy_approval(
                approval_id,
                revoked_by=str(body.get("revoked_by") or "admin"),
                reason=str(body.get("reason") or "人工主动吊销分策略实盘授权"),
            ),
        }
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc


@router.get(
    "/onchain/assets",
    response_model=OnchainAssetsListResponse,
    response_model_exclude_unset=True,
)
def api_list_onchain_assets(
    chain: Optional[str] = Query(default=None),
    symbol: Optional[str] = Query(default=None),
    whitelisted_only: bool = Query(default=False),
):
    from onchain.registry import list_onchain_assets

    return list_onchain_assets(chain=chain, symbol=symbol, whitelisted_only=whitelisted_only)


@router.post(
    "/onchain/assets",
    response_model=OnchainAssetMutationResponse,
    response_model_exclude_unset=True,
)
def api_upsert_onchain_asset(payload: Dict[str, Any] = Body(...)):
    from onchain.registry import register_or_update_onchain_asset

    try:
        return {"status": "SAVED", "asset": register_or_update_onchain_asset(payload)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_ONCHAIN_ASSET", "message": str(exc)}) from exc


@router.post(
    "/onchain/pretrade-check",
    response_model=DexPretradeCheckResponse,
    response_model_exclude_unset=True,
)
def api_onchain_pretrade_check(payload: Dict[str, Any] = Body(...)):
    from onchain.dex_risk import evaluate_dex_spot_pretrade_risk

    try:
        return evaluate_dex_spot_pretrade_risk(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_DEX_CHECK", "message": str(exc)}) from exc
