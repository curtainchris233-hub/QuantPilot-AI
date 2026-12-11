"""Cloud Service Connections, Free-Tier Quota, Authoritative Cron Tick & Delivery Webhooks (Phase C)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

import database
from models.monitor import BackgroundJobRun, NotificationDelivery, ProviderWebhookEvent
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

MAX_CRON_UNIVERSE = 60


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
    duplicate: bool = False
    event_type: str
    provider_message_id: Optional[str] = None
    svix_id: Optional[str] = None
    mapped_status: str
    updated_rows: int
    skipped_regression: int = 0
    ignored_reason: Optional[str] = None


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
                # Q02: a crashed RUNNING row is not evidence of success.
                "ok": existing.status == "SUCCESS",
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

    summary: Dict[str, Any] = {"mode": mode, "slot": slot_iso, "stages": [], "universe": {}}
    errors_count = 0
    scanned_count = 0

    # S3-C2: daily signal-expiry mode is callable from Cloudflare/GitHub Actions/worker.
    if mode == "signal_expiry":
        from jobs.signal_expiry import run_daily_signal_expiry

        started = datetime.now(timezone.utc)
        try:
            expiry = run_daily_signal_expiry(record_run=False)
            status_final = "SUCCESS"
            scanned_count = int(expiry.get("scanned") or 0)
            events_created = int(expiry.get("expired") or 0)
            summary["stages"].append({"stage": "signal_expiry", "status": "OK", **expiry})
        except Exception as exc:
            status_final = "FAILED"
            errors_count = 1
            expiry = {"error": f"{type(exc).__name__}: {exc}"[:240]}
            summary["stages"].append({"stage": "signal_expiry", "status": "FAILED", "error": expiry["error"]})
        summary["result"] = {
            "expected_symbols": 0,
            "scanned": scanned_count,
            "empty": 0,
            "errors": errors_count,
            "events_created": events_created,
        }
        dur_ms = round((time.monotonic() - t0) * 1000.0, 1)
        db2 = database.SessionLocal()
        try:
            row = db2.query(BackgroundJobRun).filter(BackgroundJobRun.id == job_id).first()
            if row is not None:
                row.status = status_final
                row.stage = "COMPLETED" if status_final != "FAILED" else "FAILED"
                row.finished_at = datetime.now(timezone.utc).replace(tzinfo=None)
                row.duration_ms = dur_ms
                row.scanned_count = scanned_count
                row.events_created = events_created
                row.errors_count = errors_count
                row.summary_json = json.dumps(summary, ensure_ascii=False)
                row.error_detail = expiry.get("error")
                db2.commit()
        finally:
            db2.close()
        return {
            "ok": status_final == "SUCCESS",
            "deduplicated": False,
            "job_run_id": job_id,
            "business_key": business_key,
            "status": status_final,
            "mode": mode,
            "duration_ms": dur_ms,
            "expected_count": 0,
            "scanned_count": scanned_count,
            "empty_count": 0,
            "errors_count": errors_count,
            "events_created": events_created,
            "summary": summary,
        }
    empty_count = 0
    events_created = 0
    expected_count = 0
    err_text: Optional[str] = None

    intervals = ("1h", "4h") if mode == "intraday_4h" else ("1d",)

    try:
        from data_gateway.gateway import gateway
        from scoring.fusion import filter_closed_bars
        from services.realtime_monitor import _build_monitor_universe

        # Q02: the universe is read from real user scope (holdings + watchlist + configured
        # defaults) every tick. A frozen seven-symbol list is never used.
        try:
            full_universe = [str(x).strip() for x in (_build_monitor_universe() or []) if str(x).strip()]
        except Exception as exc:
            full_universe = []
            summary["universe"]["error"] = f"{type(exc).__name__}: {exc}"[:200]
        universe = full_universe[:MAX_CRON_UNIVERSE]
        expected_count = len(universe)
        summary["universe"] = {
            "source": "HOLDINGS+WATCHLIST+CONFIGURED_DEFAULTS",
            "count": expected_count,
            "truncated": len(full_universe) > expected_count,
            "symbols_sample": universe[:12],
            "intervals": list(intervals),
        }

        if expected_count == 0:
            status_final = "FAILED"
            err_text = "EMPTY_UNIVERSE: 股票池为空，本次任务不计成功。"
            summary["stages"].append({"stage": "universe", "status": "EMPTY", "count": 0})
        else:
            # Stage 1: closed-bar availability per symbol/interval (empty data is NOT success).
            data_samples: Dict[str, List[str]] = {"empty": [], "error": []}
            checked = 0
            for sym in universe:
                for interval in intervals:
                    checked += 1
                    try:
                        bars = gateway.get_bars(
                            sym, period="3mo" if interval in ("1h", "4h") else "1y", interval=interval
                        )
                        try:
                            closed, _dropped = filter_closed_bars(bars or [], None)
                        except Exception:
                            closed = [b for b in (bars or []) if b.get("is_closed") or b.get("closed")]
                        if not closed:
                            empty_count += 1
                            if len(data_samples["empty"]) < 8:
                                data_samples["empty"].append(f"{sym}:{interval}")
                        else:
                            scanned_count += 1
                    except Exception as exc:
                        errors_count += 1
                        if len(data_samples["error"]) < 8:
                            data_samples["error"].append(f"{sym}:{interval} {type(exc).__name__}")
            summary["stages"].append(
                {
                    "stage": "market_data",
                    "checked": checked,
                    "ok": scanned_count,
                    "empty": empty_count,
                    "errors": errors_count,
                    "samples": data_samples,
                }
            )

            # Stage 2: the real strategy/shadow pipeline (signals + simulated fills).
            signal_stage: Dict[str, Any] = {"stage": "signals", "ok": False}
            try:
                from engine.autonomous_hub import run_autopilot_cron_tick

                tick = run_autopilot_cron_tick(
                    mode="morning_brief" if mode == "morning_brief" else "autopilot",
                    dispatch_email=True,
                )
                cycle = (tick or {}).get("autopilot") or {}
                new_signals = int(cycle.get("total_new_signals") or 0)
                fills = int(cycle.get("total_filled_orders") or 0)
                cycle_errors = list(cycle.get("errors") or [])
                events_created = new_signals
                errors_count += len(cycle_errors)
                signal_stage.update(
                    {
                        "ok": bool(cycle.get("ok")),
                        "deployments_scanned": int(cycle.get("deployments_scanned") or 0),
                        "new_signals": new_signals,
                        "filled_virtual_orders": fills,
                        "errors": len(cycle_errors),
                        "email_delivery": (cycle.get("email_delivery") or {}).get("status")
                        or (cycle.get("email_delivery") or {}).get("delivery_stage"),
                    }
                )
                brief = (tick or {}).get("morning_brief") or {}
                if brief:
                    signal_stage["daily_brief_id"] = brief.get("id")
            except Exception as exc:
                signal_stage.update({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]})
                errors_count += 1
            summary["stages"].append(signal_stage)

            # Stage 3: persistent user subscriptions (built-in signals, patterns,
            # indicators, and saved DSL strategy sources) use the same evaluator for
            # scheduled runs as the manual diagnostic button.
            alert_stage: Dict[str, Any] = {"stage": "alert_subscriptions", "ok": False}
            try:
                from engine.signals.alert_subscriptions import run_due_subscriptions

                alert_result = run_due_subscriptions(max_subscriptions=8)
                alert_new = int(alert_result.get("total_new_triggers") or 0)
                events_created += alert_new
                alert_errors = list(alert_result.get("errors") or [])
                errors_count += len(alert_errors)
                alert_stage.update(
                    {
                        "ok": bool(alert_result.get("ok")),
                        "running": int(alert_result.get("running_count") or 0),
                        "due": int(alert_result.get("due_count") or 0),
                        "processed": int(alert_result.get("processed_count") or 0),
                        "new_triggers": alert_new,
                        "truncated": bool(alert_result.get("truncated")),
                        "errors": len(alert_errors),
                    }
                )
            except Exception as exc:
                alert_stage.update({"ok": False, "error": f"{type(exc).__name__}: {exc}"[:200]})
                errors_count += 1
            summary["stages"].append(alert_stage)

            if scanned_count == 0:
                status_final = "FAILED"
                err_text = "NO_CLOSED_DATA: 全部标的都没有可用闭合K线，本次任务不计成功。"
            elif errors_count or empty_count or not signal_stage.get("ok") or not alert_stage.get("ok"):
                status_final = "PARTIAL_SUCCESS"
            else:
                status_final = "SUCCESS"
    except Exception as exc:
        status_final = "FAILED"
        errors_count += 1
        err_text = f"{type(exc).__name__}: {exc}"[:240]

    dur_ms = round((time.monotonic() - t0) * 1000.0, 1)
    summary["result"] = {
        "expected_symbols": expected_count,
        "scanned": scanned_count,
        "empty": empty_count,
        "errors": errors_count,
        "events_created": events_created,
    }
    db2 = database.SessionLocal()
    try:
        row = db2.query(BackgroundJobRun).filter(BackgroundJobRun.id == job_id).first()
        if row is not None:
            row.status = status_final
            row.stage = "COMPLETED" if status_final != "FAILED" else "FAILED"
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
        "ok": status_final == "SUCCESS",
        "deduplicated": False,
        "job_run_id": job_id,
        "business_key": business_key,
        "status": status_final,
        "mode": mode,
        "duration_ms": dur_ms,
        "expected_count": expected_count,
        "scanned_count": scanned_count,
        "empty_count": empty_count,
        "errors_count": errors_count,
        "events_created": events_created,
        "summary": summary,
    }


# ---------------------------------------------------------------------------
# Q05: Resend delivery receipts (Svix-signed) with replay & ordering protection
# ---------------------------------------------------------------------------

_DELIVERY_STATUS_RANK = {
    "PENDING": 0,
    "NOT_CONFIGURED": 0,
    "FAILED": 1,
    "PROVIDER_ACCEPTED": 1,
    "DELIVERED": 2,
    "BOUNCED": 3,
    "COMPLAINED": 4,
}


def _delivery_status_rank(status: str) -> int:
    return _DELIVERY_STATUS_RANK.get((status or "").strip().upper(), -1)


def _resend_signing_key(secret: str) -> bytes:
    raw = (secret or "").strip()
    if raw.startswith("whsec_"):
        raw = raw.split("_", 1)[1]
    return base64.b64decode(raw)


def _verify_resend_signature(
    raw_body: bytes,
    *,
    svix_id: str,
    svix_timestamp: str,
    svix_signature: str,
    secret: str,
    tolerance_seconds: int,
) -> None:
    """Verify a Resend/Svix webhook exactly as the provider signs it.

    Signed content is `{svix-id}.{svix-timestamp}.{raw body}`; the `v1,` entries are
    base64 HMAC-SHA256 signatures keyed by the decoded `whsec_` secret.
    """
    if not svix_id or not svix_timestamp or not svix_signature:
        raise HTTPException(
            status_code=401,
            detail={"code": "SIGNATURE_MISSING", "message": "缺少 svix-id / svix-timestamp / svix-signature，拒绝处理。"},
        )
    try:
        timestamp = int(svix_timestamp)
    except (TypeError, ValueError):
        raise HTTPException(status_code=401, detail={"code": "SIGNATURE_INVALID", "message": "签名时间戳格式不正确。"})
    if abs(time.time() - timestamp) > max(60, int(tolerance_seconds)):
        raise HTTPException(
            status_code=401,
            detail={"code": "SIGNATURE_EXPIRED", "message": "签名时间戳超出允许窗口，拒绝处理（防重放）。"},
        )
    try:
        key = _resend_signing_key(secret)
    except Exception:
        raise HTTPException(
            status_code=503,
            detail={"code": "WEBHOOK_SECRET_INVALID", "message": "RESEND_WEBHOOK_SECRET 不是有效的 whsec_ 密钥。"},
        )
    signed_payload = b".".join([svix_id.encode("utf-8"), svix_timestamp.encode("utf-8"), raw_body])
    expected = base64.b64encode(hmac.new(key, signed_payload, hashlib.sha256).digest()).decode("utf-8")
    candidates = [
        part.split(",", 1)[1].strip()
        for part in (svix_signature or "").split()
        if part.startswith("v1,") and "," in part
    ]
    if not candidates or not any(hmac.compare_digest(expected, candidate) for candidate in candidates):
        raise HTTPException(
            status_code=401,
            detail={"code": "SIGNATURE_INVALID", "message": "签名校验失败，请求体或签名不匹配。"},
        )


@router.post("/api/webhooks/resend", response_model=ResendWebhookOut)
async def receive_resend_delivery_webhook(request: Request):
    """Receive Resend delivery receipts (svix-signed) and advance the delivery ledger.

    Rules: verify signature first; dedupe by svix-id; never move a delivery backwards;
    keep "delayed" distinct from "bounced"; return a retryable 5xx when the DB write fails.
    """
    from config import settings

    secret = (getattr(settings, "RESEND_WEBHOOK_SECRET", "") or "").strip()
    if not secret:
        raise HTTPException(
            status_code=503,
            detail={"code": "WEBHOOK_SECRET_UNCONFIGURED", "message": "未配置 RESEND_WEBHOOK_SECRET，无法验签，拒绝处理。"},
        )

    raw_body = await request.body()
    svix_id = (request.headers.get("svix-id") or "").strip()
    svix_timestamp = (request.headers.get("svix-timestamp") or "").strip()
    svix_signature = (request.headers.get("svix-signature") or "").strip()
    _verify_resend_signature(
        raw_body,
        svix_id=svix_id,
        svix_timestamp=svix_timestamp,
        svix_signature=svix_signature,
        secret=secret,
        tolerance_seconds=int(getattr(settings, "RESEND_WEBHOOK_TOLERANCE_SECONDS", 300) or 300),
    )

    try:
        payload = json.loads(raw_body.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("payload must be an object")
    except Exception:
        raise HTTPException(status_code=400, detail={"code": "INVALID_JSON", "message": "回执请求体不是合法 JSON 对象。"})

    event_type = str(payload.get("type") or "").strip().lower()
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    provider_msg_id = str(data.get("email_id") or data.get("id") or "").strip()

    mapped_status = {
        "email.sent": "PROVIDER_ACCEPTED",
        "email.delivered": "DELIVERED",
        "email.bounced": "BOUNCED",
        "email.complained": "COMPLAINED",
    }.get(event_type, "")
    ignored_reason = None
    if event_type == "email.delivery_delayed":
        ignored_reason = "DELIVERY_DELAYED_IS_NOT_A_FAILURE"
    elif not mapped_status:
        ignored_reason = "UNSUPPORTED_EVENT_TYPE"

    db = database.SessionLocal()
    try:
        existing = (
            db.query(ProviderWebhookEvent)
            .filter(ProviderWebhookEvent.provider == "resend", ProviderWebhookEvent.event_id == svix_id)
            .first()
        )
        if existing is not None:
            return {
                "ok": True,
                "duplicate": True,
                "event_type": event_type,
                "provider_message_id": provider_msg_id or None,
                "svix_id": svix_id,
                "mapped_status": existing.event_type or mapped_status or "UNKNOWN",
                "updated_rows": 0,
                "skipped_regression": 0,
                "ignored_reason": "REPLAYED_EVENT",
            }

        db.add(
            ProviderWebhookEvent(
                provider="resend",
                event_id=svix_id[:128],
                event_type=(mapped_status or event_type or "UNKNOWN")[:64],
                payload_sha256=hashlib.sha256(raw_body).hexdigest(),
                received_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )

        updated = 0
        skipped = 0
        if provider_msg_id and mapped_status:
            rows = (
                db.query(NotificationDelivery)
                .filter(NotificationDelivery.provider_message_id == provider_msg_id)
                .all()
            )
            for row in rows:
                current = str(row.status or "").upper()
                if _delivery_status_rank(mapped_status) <= _delivery_status_rank(current):
                    skipped += 1
                    continue
                row.status = mapped_status
                row.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
                updated += 1

        # S3-C2: the same signed receipt must advance the daily-report delivery ledger;
        # provider acceptance (SENT) is not delivery (DELIVERED).
        from sentinel.receipts import apply_resend_receipt

        daily_receipt = apply_resend_receipt(
            db,
            provider_message_id=provider_msg_id,
            mapped_status=mapped_status,
            event_type=event_type,
        )

        db.commit()
        return {
            "ok": True,
            "duplicate": False,
            "event_type": event_type,
            "provider_message_id": provider_msg_id or None,
            "svix_id": svix_id,
            "mapped_status": mapped_status or "IGNORED",
            "updated_rows": updated,
            "skipped_regression": skipped,
            "daily_report_updated_rows": daily_receipt.get("updated_rows", 0),
            "daily_report_skipped_regression": daily_receipt.get("skipped_regression", 0),
            "ignored_reason": ignored_reason,
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        logger.warning("resend webhook persistence failed: %s", exc)
        # Q05: never answer "ok" when the state was not stored; let the provider retry.
        raise HTTPException(
            status_code=503,
            detail={"code": "WEBHOOK_DB_RETRY", "message": "投递状态写入失败，请稍后重试。"},
        )
    finally:
        db.close()


@router.post(
    "/api/webhooks/tradingview",
    response_model=WebhookIngestResponse,
    response_model_exclude_unset=True,
)
def receive_tradingview_webhook_alias(payload: Dict[str, Any]):
    """Canonical alias for TradingView Pine v6 webhook alerts (mirrors /api/signals/webhook/tradingview)."""
    from api.signals import api_ingest_tradingview_webhook

    return api_ingest_tradingview_webhook(payload)
