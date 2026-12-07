"""Cloud Service Connections, Free-Tier Quota, Authoritative Cron Tick & Delivery Webhooks (Phase C)."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

import database
from models.monitor import BackgroundJobRun, NotificationDelivery
from schemas.signals import WebhookIngestResponse
from security.service_auth import require_admin_service
from services.service_connections import (
    delete_service_connection,
    list_service_connections,
    save_service_connection,
    test_service_connection,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Cloud Service Connections & Cron"])


class ServiceConnectionSaveRequest(BaseModel):
    api_key: Optional[str] = Field(default=None, description="Write-only API key / secret encrypted at rest")
    config: Dict[str, Any] = Field(default_factory=dict, description="Non-secret provider configuration")


class ServiceConnectionTestRequest(BaseModel):
    api_key: Optional[str] = Field(default=None, description="Optional unsaved key to test without persisting")


class InternalCronTickRequest(BaseModel):
    mode: str = Field(default="market_tick", description="market_tick | intraday_4h | morning_brief")
    cron: str = Field(default="", description="Triggering cron expression")
    scheduled_time: Optional[str] = Field(default=None, description="ISO UTC scheduled wall-clock timestamp")


class ProviderUsageOut(BaseModel):
    window_key: str
    used_count: int
    quota_limit: int
    warn_level: str


class ServiceConnectionItemOut(BaseModel):
    provider: str
    name: str
    subtitle: str
    category: str
    requires_key: bool
    configured: bool
    source: str
    status: str
    masked_hint: Optional[str] = None
    config: Dict[str, Any] = Field(default_factory=dict)
    placeholder: str
    description_zh: str
    last_verified_at: Optional[str] = None
    last_used_at: Optional[str] = None
    last_error: Optional[str] = None
    usage: ProviderUsageOut


class QuotaMeterOut(BaseModel):
    label: str
    connected: bool
    used: int
    limit: int
    warn_level: str


class QuotaSummaryOut(BaseModel):
    window_key: str
    market_requests: QuotaMeterOut
    email_deliveries: QuotaMeterOut
    compute_jobs: QuotaMeterOut


class ServiceConnectionsListOut(BaseModel):
    owner_scope: str
    encryption_active: bool
    providers: List[ServiceConnectionItemOut]
    quota_summary: QuotaSummaryOut


class ServiceConnectionTestOut(BaseModel):
    provider: str
    ok: bool
    status: Optional[str] = None
    message: Optional[str] = None
    checked_at: str


class InternalCronTickOut(BaseModel):
    model_config = ConfigDict(extra="allow")
    ok: bool
    deduplicated: bool
    job_run_id: int
    business_key: str
    status: str
    mode: Optional[str] = None
    duration_ms: Optional[float] = None
    scanned_count: Optional[int] = None
    errors_count: Optional[int] = None
    summary: Optional[Dict[str, Any]] = None


class ResendWebhookOut(BaseModel):
    ok: bool
    event_type: str
    provider_message_id: Optional[str] = None
    svix_id: Optional[str] = None
    mapped_status: str
    updated_rows: int


@router.get("/api/settings/connections", response_model=ServiceConnectionsListOut)
def get_service_connections(_auth=Depends(require_admin_service)):
    """Return desensitized statuses & free-tier quota counters for all 6 cloud service providers."""
    return list_service_connections()


@router.get("/api/settings/quota", response_model=QuotaSummaryOut)
def get_service_quota(_auth=Depends(require_admin_service)):
    """Return the 3-meter free-tier quota & compute usage summary."""
    return list_service_connections()["quota_summary"]


@router.put("/api/settings/connections/{provider}", response_model=ServiceConnectionItemOut)
def put_service_connection(
    provider: str,
    payload: ServiceConnectionSaveRequest,
    _auth=Depends(require_admin_service),
):
    """Encrypt and persist a provider API key or non-secret configuration (write-only)."""
    try:
        return save_service_connection(provider, api_key=payload.api_key, config=payload.config)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_PROVIDER_CONFIG", "message": str(exc)})


@router.delete("/api/settings/connections/{provider}", response_model=ServiceConnectionItemOut)
def clear_service_connection(
    provider: str,
    _auth=Depends(require_admin_service),
):
    """Clear stored encrypted secret for a provider."""
    try:
        return delete_service_connection(provider)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_PROVIDER_CONFIG", "message": str(exc)})


@router.post("/api/settings/connections/{provider}/test", response_model=ServiceConnectionTestOut)
def run_service_connection_test(
    provider: str,
    payload: ServiceConnectionTestRequest = ServiceConnectionTestRequest(),
    _auth=Depends(require_admin_service),
):
    """Execute a real connectivity check against the provider and persist status."""
    try:
        return test_service_connection(provider, api_key_override=payload.api_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_PROVIDER_CONFIG", "message": str(exc)})


@router.post("/api/internal/cron/tick", response_model=InternalCronTickOut)
def run_internal_cron_tick(
    payload: InternalCronTickRequest,
    _auth=Depends(require_admin_service),
):
    """Authoritative zero-Mac-mini cloud cron entrypoint (idempotent via business_key: C01 / E08)."""
    t0 = time.monotonic()
    now_utc = datetime.now(timezone.utc)
    slot_iso = (payload.scheduled_time or now_utc.isoformat())[:16]
    mode = (payload.mode or "market_tick").strip().lower()
    raw_key = f"cloud_cron:{mode}:{slot_iso}"
    business_key = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:48]

    db = database.SessionLocal()
    try:
        existing = (
            db.query(BackgroundJobRun)
            .filter(BackgroundJobRun.business_key == business_key)
            .first()
        )
        if existing is not None and existing.status in ("RUNNING", "SUCCESS"):
            return {
                "ok": True,
                "deduplicated": True,
                "job_run_id": existing.id,
                "business_key": business_key,
                "status": existing.status,
                "mode": mode,
            }

        job = BackgroundJobRun(
            job_name=f"cloud_cron_{mode}",
            business_key=business_key,
            status="RUNNING",
            stage="STARTED",
            started_at=now_utc.replace(tzinfo=None),
            attempts=1,
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        job_id = job.id
    finally:
        db.close()

    summary: Dict[str, Any] = {"mode": mode, "slot": slot_iso, "steps": []}
    errors_count = 0
    scanned_count = 0
    events_created = 0

    try:
        from data_gateway.gateway import gateway

        core_syms = ["NVDA", "AAPL", "MSFT", "0700.HK", "600519.SH", "BTC-USDT", "ETH-USDT"]
        iv_target = "4h" if mode == "intraday_4h" else "1d"
        for sym in core_syms:
            try:
                bars = gateway.get_bars(sym, period="3mo" if iv_target == "4h" else "1y", interval=iv_target)
                if bars:
                    scanned_count += 1
            except Exception as exc:
                errors_count += 1
                summary["steps"].append({"symbol": sym, "interval": iv_target, "error": str(exc)[:120]})

        if mode == "morning_brief":
            try:
                from decision.daily_report import generate_daily_report

                rep = generate_daily_report(
                    universe=core_syms,
                    markets=["US", "HK", "CN", "CRYPTO"],
                    persist=True,
                )
                summary["daily_brief_id"] = rep.get("id") if isinstance(rep, dict) else None
                summary["steps"].append({"step": "daily_brief", "status": "ok"})
            except Exception as exc:
                errors_count += 1
                summary["steps"].append({"step": "daily_brief", "error": str(exc)[:180]})

        status_final = "SUCCESS" if errors_count == 0 else "PARTIAL_SUCCESS"
        err_text = None
    except Exception as exc:
        status_final = "FAILED"
        errors_count += 1
        err_text = str(exc)[:240]

    dur_ms = round((time.monotonic() - t0) * 1000.0, 1)
    db2 = database.SessionLocal()
    try:
        row = db2.query(BackgroundJobRun).filter(BackgroundJobRun.id == job_id).first()
        if row is not None:
            row.status = status_final
            row.stage = "COMPLETED"
            row.finished_at = datetime.now(timezone.utc).replace(tzinfo=None)
            row.duration_ms = dur_ms
            row.scanned_count = scanned_count
            row.events_created = events_created
            row.errors_count = errors_count
            row.summary_json = json.dumps(summary, ensure_ascii=False)
            row.error_detail = err_text
            db2.commit()
    finally:
        db2.close()

    return {
        "ok": status_final != "FAILED",
        "deduplicated": False,
        "job_run_id": job_id,
        "business_key": business_key,
        "status": status_final,
        "mode": mode,
        "duration_ms": dur_ms,
        "scanned_count": scanned_count,
        "errors_count": errors_count,
        "summary": summary,
    }


@router.post("/api/webhooks/resend", response_model=ResendWebhookOut)
async def receive_resend_delivery_webhook(
    request: Request,
    x_quantpilot_service_secret: Optional[str] = Header(default=None),
):
    """Receive Resend delivery receipt events (delivered / bounced / complained) and update ledger (C05 / E12)."""
    from config import settings

    expected_internal = (settings.INTERNAL_SERVICE_SECRET or "").strip()
    svix_id = request.headers.get("svix-id", "")
    # Fail closed: webhook MUST authenticate with INTERNAL_SERVICE_SECRET (constant-time comparison).
    if not expected_internal:
        raise HTTPException(status_code=401, detail={"code": "WEBHOOK_UNCONFIGURED"})
    provided = (x_quantpilot_service_secret or "").strip()
    if not provided or not hmac.compare_digest(provided, expected_internal):
        raise HTTPException(status_code=401, detail={"code": "INVALID_WEBHOOK_SECRET"})

    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail={"code": "INVALID_JSON"})

    event_type = str(payload.get("type") or "").strip().lower()
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    provider_msg_id = str(data.get("email_id") or data.get("id") or "").strip()

    mapped_status = (
        "DELIVERED"
        if event_type == "email.delivered"
        else "BOUNCED"
        if event_type in ("email.bounced", "email.complained", "email.delivery_delayed")
        else "PROVIDER_ACCEPTED"
        if event_type == "email.sent"
        else "UNKNOWN"
    )

    updated = 0
    if provider_msg_id and mapped_status != "UNKNOWN":
        db = database.SessionLocal()
        try:
            rows = (
                db.query(NotificationDelivery)
                .filter(NotificationDelivery.provider_message_id == provider_msg_id)
                .all()
            )
            for row in rows:
                row.status = mapped_status
                row.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
                updated += 1
            db.commit()
        except Exception:
            db.rollback()
        finally:
            db.close()

    return {
        "ok": True,
        "event_type": event_type,
        "provider_message_id": provider_msg_id or None,
        "svix_id": svix_id or None,
        "mapped_status": mapped_status,
        "updated_rows": updated,
    }


@router.post(
    "/api/webhooks/tradingview",
    response_model=WebhookIngestResponse,
    response_model_exclude_unset=True,
)
def receive_tradingview_webhook_alias(payload: Dict[str, Any]):
    """Canonical alias for TradingView Pine v6 webhook alerts (mirrors /api/signals/webhook/tradingview)."""
    from api.signals import api_ingest_tradingview_webhook

    return api_ingest_tradingview_webhook(payload)
