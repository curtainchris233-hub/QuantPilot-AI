"""Personalized Price & SMA-Crossing Alerts REST API."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, HTTPException, Query

from data_gateway.symbols import InvalidSymbolError
from schemas.alerts import (
    PriceAlertDeleteResponse,
    PriceAlertMutationResponse,
    PriceAlertsCheckResponse,
    PriceAlertsListResponse,
)
from services.price_alerts import (
    check_all_price_alerts,
    create_price_alert,
    delete_price_alert,
    list_price_alerts,
    update_price_alert,
)

router = APIRouter(prefix="/api/alerts", tags=["Price & SMA Alerts"])


@router.get(
    "",
    response_model=PriceAlertsListResponse,
    response_model_exclude_unset=True,
)
def api_list_alerts(
    symbol: Optional[str] = Query(None, description="Optional symbol filter"),
    active_only: bool = Query(False, description="Only return active alerts"),
):
    try:
        return list_price_alerts(symbol=symbol, active_only=active_only)
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": str(exc)})


@router.post(
    "",
    response_model=PriceAlertMutationResponse,
    response_model_exclude_unset=True,
)
def api_create_alert(payload: Dict[str, Any] = Body(...)):
    symbol = str(payload.get("symbol") or "").strip()
    if not symbol:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_SYMBOL", "message": "请提供有效的股票代码，例如 NVDA、0700.HK 或 600519.SH。"},
        )
    try:
        alert = create_price_alert(
            symbol=symbol,
            target_type=str(payload.get("target_type") or "PRICE"),
            condition=str(payload.get("condition") or "ABOVE"),
            target_price=payload.get("target_price"),
            sma_period=payload.get("sma_period"),
            note=payload.get("note"),
            notify_webhook=bool(payload.get("notify_webhook", True)),
            expires_in_days=payload.get("expires_in_days"),
        )
        return {"status": "CREATED", "alert": alert}
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": str(exc)})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_ALERT", "message": str(exc)})


@router.patch(
    "/{alert_id}",
    response_model=PriceAlertMutationResponse,
    response_model_exclude_unset=True,
)
def api_update_alert(alert_id: int, payload: Dict[str, Any] = Body(...)):
    try:
        updated = update_price_alert(
            alert_id,
            active=payload.get("active") if "active" in payload else None,
            target_price=payload.get("target_price") if "target_price" in payload else None,
            note=payload.get("note") if "note" in payload else None,
            notify_webhook=payload.get("notify_webhook") if "notify_webhook" in payload else None,
            reset_trigger=bool(payload.get("reset_trigger", False)),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_ALERT", "message": str(exc)})
    if updated is None:
        raise HTTPException(status_code=404, detail={"code": "ALERT_NOT_FOUND", "message": "未找到该预警规则。"})
    return {"status": "UPDATED", "alert": updated}


@router.delete(
    "/{alert_id}",
    response_model=PriceAlertDeleteResponse,
    response_model_exclude_unset=True,
)
def api_delete_alert(alert_id: int):
    deleted = delete_price_alert(alert_id)
    if not deleted:
        raise HTTPException(status_code=404, detail={"code": "ALERT_NOT_FOUND", "message": "未找到该预警规则。"})
    return {"status": "DELETED", "id": alert_id}


@router.post(
    "/check",
    response_model=PriceAlertsCheckResponse,
    response_model_exclude_unset=True,
)
def api_check_alerts(
    refresh: bool = Query(False, description="Force refresh live quotes before checking"),
    symbol: Optional[str] = Query(None, description="Optional single symbol check"),
):
    try:
        return check_all_price_alerts(force_refresh=refresh, symbol=symbol)
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": str(exc)})
