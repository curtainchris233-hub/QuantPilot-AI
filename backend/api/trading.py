"""FastAPI Router for Multi-Broker Accounts, Unified Portfolio Sync, Hard Risk Guard & Order Execution."""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, HTTPException, Query

from data_gateway.symbols import InvalidSymbolError
from trading.brokers.base import BrokerAdapterError
from trading.execution_service import (
    cancel_execution_order,
    confirm_pending_order,
    create_broker_account,
    delete_broker_account,
    get_aggregated_portfolio,
    get_risk_policy,
    list_broker_accounts,
    list_execution_orders,
    set_kill_switch,
    submit_order_intent,
    sync_broker_account,
    test_broker_account,
    unlock_live_auto,
    update_broker_account,
    update_risk_policy,
)

router = APIRouter(prefix="/api/trading", tags=["AI Trading & Broker Hub"])


@router.get("/accounts")
def api_list_accounts():
    return list_broker_accounts()


@router.post("/accounts")
def api_create_account(payload: Dict[str, Any] = Body(...)):
    try:
        return {"status": "CREATED", "account": create_broker_account(payload)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_ACCOUNT", "message": str(exc)}) from exc


@router.patch("/accounts/{account_id}")
def api_update_account(account_id: int, payload: Dict[str, Any] = Body(...)):
    try:
        return {"status": "UPDATED", "account": update_broker_account(account_id, payload)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_ACCOUNT", "message": str(exc)}) from exc


@router.delete("/accounts/{account_id}")
def api_delete_account(account_id: int):
    try:
        return delete_broker_account(account_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "CANNOT_DELETE", "message": str(exc)}) from exc


@router.post("/accounts/{account_id}/test")
def api_test_account(account_id: int):
    try:
        return test_broker_account(account_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc


@router.post("/accounts/{account_id}/sync")
def api_sync_account(account_id: int):
    try:
        return sync_broker_account(account_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except BrokerAdapterError as exc:
        raise HTTPException(status_code=502, detail={"code": exc.code, "message": str(exc)}) from exc


@router.get("/portfolio/overview")
def api_portfolio_overview():
    return get_aggregated_portfolio()


@router.get("/risk-policy")
def api_get_risk_policy():
    return get_risk_policy()


@router.post("/risk-policy")
def api_update_risk_policy(payload: Dict[str, Any] = Body(...)):
    try:
        return {"status": "UPDATED", "policy": update_risk_policy(payload)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_POLICY", "message": str(exc)}) from exc


@router.post("/unlock-live")
def api_unlock_live(payload: Dict[str, Any] = Body(...)):
    phrase = str(payload.get("confirmation_phrase") or "")
    try:
        return {"status": "UNLOCKED", "policy": unlock_live_auto(phrase)}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_PHRASE", "message": str(exc)}) from exc


@router.post("/kill-switch")
def api_kill_switch(payload: Dict[str, Any] = Body(...)):
    active = bool(payload.get("active", True))
    reason = str(payload.get("reason") or "")
    cancel_open = bool(payload.get("cancel_open_orders", True))
    return set_kill_switch(active=active, reason=reason, cancel_open_orders=cancel_open)


@router.get("/orders")
def api_list_orders(
    account_id: Optional[int] = Query(default=None),
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
):
    return list_execution_orders(account_id=account_id, status=status, limit=limit)


@router.post("/orders/intent")
def api_submit_order_intent(payload: Dict[str, Any] = Body(...)):
    try:
        return submit_order_intent(payload)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except (InvalidSymbolError, ValueError) as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_ORDER", "message": str(exc)}) from exc


@router.post("/orders/{order_id}/confirm")
def api_confirm_order(order_id: int):
    try:
        return confirm_pending_order(order_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_STATE", "message": str(exc)}) from exc


@router.post("/orders/{order_id}/cancel")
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


@router.get("/shadow/sessions")
def api_list_shadow_sessions():
    from trading.shadow_engine import list_shadow_sessions
    return list_shadow_sessions()


@router.post("/shadow/sessions")
def api_create_shadow_session(payload: Dict[str, Any] = Body(...)):
    from trading.shadow_engine import create_shadow_session
    try:
        return {"status": "CREATED", "session": create_shadow_session(payload)}
    except (InvalidSymbolError, ValueError) as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SHADOW", "message": str(exc)}) from exc


@router.get("/shadow/sessions/{session_id}")
def api_get_shadow_session(session_id: int):
    from trading.shadow_engine import get_shadow_session_detail
    try:
        return get_shadow_session_detail(session_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc


@router.post("/shadow/sessions/{session_id}/step")
def api_step_shadow_session(session_id: int, force_refresh: bool = Query(default=False)):
    from trading.shadow_engine import step_shadow_session
    try:
        return step_shadow_session(session_id, force_refresh=force_refresh)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc


@router.post("/shadow/sessions/step-all")
def api_step_all_shadow_sessions(force_refresh: bool = Query(default=False)):
    from trading.shadow_engine import step_all_running_shadow_sessions
    return step_all_running_shadow_sessions(force_refresh=force_refresh)


@router.patch("/shadow/sessions/{session_id}")
def api_update_shadow_session(session_id: int, payload: Dict[str, Any] = Body(...)):
    from trading.shadow_engine import update_shadow_session_status
    try:
        return {"status": "UPDATED", "session": update_shadow_session_status(session_id, str(payload.get("status") or ""))}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_STATE", "message": str(exc)}) from exc


@router.delete("/shadow/sessions/{session_id}")
def api_delete_shadow_session(session_id: int):
    from trading.shadow_engine import delete_shadow_session
    try:
        return delete_shadow_session(session_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)}) from exc

