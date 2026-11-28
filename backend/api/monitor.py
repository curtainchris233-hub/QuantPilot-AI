"""Admin-only API endpoints for the independent real-time monitor, unified notification ledger & system reliability (v4.0)."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException, Query

from schemas.monitor import (
    MonitorEventsListResponse,
    MonitorReliabilityStatusResponse,
    MonitorScanResponse,
    UnifiedDeliveriesListResponse,
    UnifiedNotifyDispatchResponse,
)
from sentinel.notify import (
    SUPPORTED_UNIFIED_CHANNELS,
    dispatch_unified_notification,
    list_notification_deliveries,
)
from services.realtime_monitor import (
    get_system_reliability_status,
    list_signal_events,
    run_monitor_cycle,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/monitor", tags=["Real-Time Opportunity & Risk Monitor"])


@router.get(
    "/events",
    response_model=MonitorEventsListResponse,
    response_model_exclude_unset=True,
)
def api_list_monitor_events(
    level: Optional[str] = Query(default=None, description="L1 | L2 | L3"),
    state: Optional[str] = Query(default=None, description="CONFIRMED | NOTIFIED | ESCALATED | INVALIDATED | EXPIRED"),
    market: Optional[str] = Query(default=None, description="CN | HK | US | CRYPTO"),
    symbol: Optional[str] = Query(default=None),
    signal_tier: Optional[str] = Query(default=None, description="FORMAL | RESEARCH_CANDIDATE | PROTECTIVE_RISK"),
    limit: int = Query(default=50, ge=1, le=200),
):
    """Return unified L1/L2/L3 monitored signal events with full payload & latency metrics."""
    return list_signal_events(
        level=level,
        state=state,
        market=market,
        symbol=symbol,
        signal_tier=signal_tier,
        limit=limit,
    )


@router.post(
    "/scan",
    response_model=MonitorScanResponse,
    response_model_exclude_unset=True,
)
def api_trigger_monitor_scan(payload: Optional[Dict[str, Any]] = Body(default=None)):
    """Trigger an immediate multi-market opportunity & risk monitoring sweep."""
    body = dict(payload or {})
    universe = body.get("universe") if isinstance(body.get("universe"), list) else None
    force_all = bool(body.get("force_all_markets", True))
    force_refresh = bool(body.get("force_refresh", True))
    notify = bool(body.get("dispatch_notifications", True))
    include_price_alerts = bool(body.get("include_price_alerts", True))
    include_trends = bool(body.get("include_trends", False))
    try:
        return run_monitor_cycle(
            universe=universe,
            force_all_markets=force_all,
            force_refresh_quotes=force_refresh,
            dispatch_notifications=notify,
            include_price_alerts=include_price_alerts,
            include_trends=include_trends,
        )
    except Exception as exc:  # noqa: BLE001
        logger.error("On-demand monitor scan failed: %s", exc)
        raise HTTPException(
            status_code=503,
            detail={"code": "MONITOR_SCAN_FAILED", "message": f"实时巡检失败：{type(exc).__name__}"},
        )


@router.get(
    "/deliveries",
    response_model=UnifiedDeliveriesListResponse,
    response_model_exclude_unset=True,
)
def api_list_unified_deliveries(
    limit: int = Query(default=50, ge=1, le=200),
    channel: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
):
    """Return the unified notification delivery ledger across all channels & categories."""
    return list_notification_deliveries(limit=limit, channel=channel, status=status, category=category)


@router.post(
    "/notify/test",
    response_model=UnifiedNotifyDispatchResponse,
    response_model_exclude_unset=True,
)
def api_test_unified_notification(payload: Optional[Dict[str, Any]] = Body(default=None)):
    """Send a real test notification across selected or all configured channels and log into the unified ledger."""
    body = dict(payload or {})
    raw_ch = body.get("channels")
    channels: Optional[List[str]] = None
    if isinstance(raw_ch, list) and raw_ch:
        channels = [str(c).strip().lower() for c in raw_ch if str(c).strip().lower() in SUPPORTED_UNIFIED_CHANNELS]
        if not channels:
            raise HTTPException(
                status_code=400,
                detail={"code": "INVALID_CHANNEL", "message": f"不支持的通知渠道，可选：{', '.join(SUPPORTED_UNIFIED_CHANNELS)}"},
            )
    symbol = str(body.get("symbol") or "TEST").strip().upper()
    return dispatch_unified_notification(
        event_category="TEST",
        level="L2",
        symbol=symbol,
        title="统一即时通知通道连通性测试",
        text_body=(
            f"这是一条由管理员触发的 QuantPilot AI 统一通知测试。\n"
            f"覆盖渠道：{', '.join(channels) if channels else '全部已配置通道'}\n"
            "若收到此消息，说明独立实时监控的推送通道与审计台账工作正常。"
        ),
        channels=channels,
        record_unconfigured=bool(channels),
    )


@router.get(
    "/status",
    response_model=MonitorReliabilityStatusResponse,
    response_model_exclude_unset=True,
)
def api_get_system_reliability_status():
    """Return background job heartbeats, latency SLA (P50/P95 <= 60s), channel status & recent deliveries."""
    return get_system_reliability_status()
