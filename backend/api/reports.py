"""Admin-only API endpoints for Daily Research Report history, generation & real email delivery (v3.9)."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, HTTPException, Query

from decision.daily_report import generate_daily_report
from schemas.reports import (
    DailyReportDeliveriesResponse,
    DailyReportDetailResponse,
    DailyReportGenerateResponse,
    DailyReportSendResponse,
    DailyReportsListResponse,
)
from services.report_delivery import (
    deliver_daily_report,
    get_daily_report_detail,
    get_report_settings,
    list_daily_reports,
    list_recent_deliveries,
    send_test_report,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/reports", tags=["Daily Research Reports"])


@router.get(
    "/daily",
    response_model=DailyReportsListResponse,
    response_model_exclude_unset=True,
)
def api_list_daily_reports(
    limit: int = Query(default=30, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    """Return paginated history of generated daily research reports with delivery status."""
    return list_daily_reports(limit=limit, offset=offset)


@router.get(
    "/daily/deliveries",
    response_model=DailyReportDeliveriesResponse,
    response_model_exclude_unset=True,
)
def api_list_daily_deliveries(limit: int = Query(default=30, ge=1, le=200)):
    """Return recent daily report delivery records (email & secondary channels)."""
    return {"items": list_recent_deliveries(limit=limit)}


@router.get(
    "/daily/{date_str}",
    response_model=DailyReportDetailResponse,
    response_model_exclude_unset=True,
)
def api_get_daily_report(date_str: str):
    """Return full daily report detail (structured JSON, Markdown, mobile HTML & deliveries)."""
    detail = get_daily_report_detail(date_str)
    if detail is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "REPORT_NOT_FOUND", "message": f"未找到 {date_str} 的投研日报记录。"},
        )
    return detail


@router.post(
    "/daily/generate",
    response_model=DailyReportGenerateResponse,
    response_model_exclude_unset=True,
)
def api_generate_daily_report(payload: Optional[Dict[str, Any]] = Body(default=None)):
    """Generate (or regenerate) today's Asia/Shanghai multi-market research report."""
    body = dict(payload or {})
    cfg = get_report_settings()
    markets = body.get("markets") if isinstance(body.get("markets"), list) else cfg["markets"]
    universe = body.get("universe") if isinstance(body.get("universe"), list) else None
    try:
        res = generate_daily_report(universe=universe, markets=markets, persist=True)
    except Exception as exc:  # noqa: BLE001
        logger.error("Daily report generation failed: %s", exc)
        raise HTTPException(
            status_code=503,
            detail={"code": "REPORT_GENERATION_FAILED", "message": f"日报生成失败：{type(exc).__name__}"},
        )
    return {
        "status": "GENERATED",
        "delivery_stage": "GENERATED_ONLY",
        "delivery_stage_label_zh": "仅站内生成（未外发）",
        **res,
    }


@router.post(
    "/daily/{date_str}/send",
    response_model=DailyReportSendResponse,
    response_model_exclude_unset=True,
)
def api_send_daily_report(
    date_str: str,
    payload: Optional[Dict[str, Any]] = Body(default=None),
):
    """Send or resend a daily report via configured real email / push channels."""
    body = dict(payload or {})
    channels: Optional[List[str]] = body.get("channels") if isinstance(body.get("channels"), list) else None
    to_override = body.get("to")
    force_resend = bool(body.get("force_resend", False))
    force_regenerate = bool(body.get("force_regenerate", False))
    try:
        return deliver_daily_report(
            report_date=date_str,
            kind="MANUAL",
            channels=channels,
            recipients_override=to_override,
            force_regenerate=force_regenerate,
            force_resend=force_resend,
            trigger="api_manual",
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_SEND_REQUEST", "message": str(exc)},
        )


@router.post(
    "/daily/test-send",
    response_model=DailyReportSendResponse,
    response_model_exclude_unset=True,
)
def api_test_send_daily_report(payload: Optional[Dict[str, Any]] = Body(default=None)):
    """Send a clearly marked test email to verify real email delivery end-to-end."""
    body = dict(payload or {})
    to_override = body.get("to")
    report_date = body.get("date")
    force_regenerate = bool(body.get("force_regenerate", False))
    channels = body.get("channels") if isinstance(body.get("channels"), list) else ["email"]
    try:
        return send_test_report(
            to=to_override,
            report_date=report_date,
            force_regenerate=force_regenerate,
            channels=channels,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_TEST_SEND", "message": str(exc)},
        )
