"""Daily research report settings, history, real delivery, failed-resend & due-scheduler (v3.9).

Guarantees:
- Never marks an unconfigured or failed send as accepted or delivered.
- Uses unique ``DAILY_REPORT:<BJT_DATE>:<channel>`` dedupe keys for scheduled sends so the
  VPS daemon and GitHub Actions fallback never double-send.
- Stale ``PENDING`` slots (>= 10 min) are automatically reclaimed.
- Retries transient 5xx/network errors with short backoff; never retries 4xx/auth failures.
- Credentials live strictly in server-side env vars; only masked metadata is exposed.
"""

from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from sqlalchemy.exc import IntegrityError

import database
from config import settings
from database import Base
from decision.daily_report import ensure_daily_report_tables, generate_daily_report
from decision.report_email import build_email_subject, render_daily_report_html, render_daily_report_text
from models.setting import AppSetting
from models.signal import DailyBrief, DailyReportDelivery
from observability.telemetry import emit_structured_event, metrics_registry
from sentinel.dispatcher import AlertDispatcher
from sentinel.delivery_status import (
    DELIVERED,
    FAILED,
    NOT_CONFIGURED,
    PROVIDER_ACCEPTED,
    is_accepted_delivery,
    normalize_delivery_status,
)
from sentinel.email_providers import (
    RESEND_ENDPOINT,
    EmailSendResult,
    OutgoingEmail,
    classify_delivery_stage,
    default_recipients,
    email_config_public,
    mask_email,
    parse_recipients,
    resolve_email_provider,
    sanitize_provider_error,
    send_email,
)
from sentinel.lease_lock import worker_lease_guard
from services.market_calendar import BJT, MARKETS, bjt_today, normalize_market

logger = logging.getLogger(__name__)

REPORT_SETTING_KEY = "daily_report_config"
SUPPORTED_REPORT_CHANNELS = ("email", "pushplus", "discord")
STALE_PENDING_SECONDS = 600
AUTO_RETRY_COOLDOWN_SECONDS = 600
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def SessionLocal():
    """Dynamic proxy to database.SessionLocal() so engine rebinds always apply."""
    return database.SessionLocal()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_naive(dt: Optional[datetime] = None) -> datetime:
    d = dt or _utc_now()
    if d.tzinfo is not None:
        return d.astimezone(timezone.utc).replace(tzinfo=None)
    return d


def _ensure_settings_table() -> None:
    try:
        Base.metadata.create_all(bind=database.engine, tables=[AppSetting.__table__])
    except Exception:
        pass


def _default_report_settings() -> Dict[str, Any]:
    raw_mkts = [x.strip() for x in (settings.DAILY_REPORT_MARKETS or "CN,HK,US,CRYPTO").split(",") if x.strip()]
    markets: List[str] = []
    for m in raw_mkts:
        try:
            nm = normalize_market(m)
            if nm not in markets:
                markets.append(nm)
        except ValueError:
            continue
    send_time = (settings.DAILY_REPORT_TIME or "08:00").strip()
    if not _TIME_RE.match(send_time):
        send_time = "08:00"
    tz_name = (settings.DAILY_REPORT_TIMEZONE or "Asia/Shanghai").strip()
    try:
        ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:
        tz_name = "Asia/Shanghai"
    return {
        "enabled": bool(settings.DAILY_REPORT_ENABLED),
        "send_time": send_time,
        "timezone": tz_name,
        "markets": markets or list(MARKETS),
        "recipients": default_recipients(),
        "channels": ["email"],
        "updated_at": None,
    }


def get_report_settings() -> Dict[str, Any]:
    """Load persisted daily report schedule/markets/recipients overlaid onto env defaults."""
    cfg = _default_report_settings()
    _ensure_settings_table()
    db = SessionLocal()
    try:
        row = db.query(AppSetting).filter_by(key=REPORT_SETTING_KEY).first()
        if row and row.value_json:
            saved = json.loads(row.value_json)
            if isinstance(saved, dict):
                if isinstance(saved.get("enabled"), bool):
                    cfg["enabled"] = saved["enabled"]
                st = str(saved.get("send_time") or "").strip()
                if _TIME_RE.match(st):
                    cfg["send_time"] = st
                tz = str(saved.get("timezone") or "").strip()
                if tz:
                    try:
                        ZoneInfo(tz)
                        cfg["timezone"] = tz
                    except ZoneInfoNotFoundError:
                        pass
                if isinstance(saved.get("markets"), list) and saved["markets"]:
                    mkts: List[str] = []
                    for m in saved["markets"]:
                        try:
                            nm = normalize_market(m)
                            if nm not in mkts:
                                mkts.append(nm)
                        except ValueError:
                            continue
                    if mkts:
                        cfg["markets"] = mkts
                if isinstance(saved.get("recipients"), list):
                    parsed_r = parse_recipients(saved["recipients"])
                    if parsed_r:
                        cfg["recipients"] = parsed_r
                if isinstance(saved.get("channels"), list) and saved["channels"]:
                    chs = [
                        str(c).strip().lower()
                        for c in saved["channels"]
                        if str(c).strip().lower() in SUPPORTED_REPORT_CHANNELS
                    ]
                    if chs:
                        cfg["channels"] = list(dict.fromkeys(chs))
                cfg["updated_at"] = saved.get("updated_at")
    except Exception as exc:
        logger.debug("Failed to load daily_report_config: %s", exc)
    finally:
        db.close()
    return cfg


def save_report_settings(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Validate and persist non-secret daily report schedule/market/recipient settings."""
    current = get_report_settings()
    updated = dict(current)

    if "enabled" in payload:
        updated["enabled"] = bool(payload["enabled"])

    if "send_time" in payload and payload["send_time"] is not None:
        st = str(payload["send_time"]).strip()
        if not _TIME_RE.match(st):
            raise ValueError("send_time 格式必须为 HH:MM（24小时制，例如 08:00）")
        updated["send_time"] = st

    if "timezone" in payload and payload["timezone"] is not None:
        tz = str(payload["timezone"]).strip()
        try:
            ZoneInfo(tz)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"不支持的时区：{tz}") from exc
        updated["timezone"] = tz

    if "markets" in payload and payload["markets"] is not None:
        raw = payload["markets"]
        if not isinstance(raw, list) or not raw:
            raise ValueError("markets 必须是非空市场列表（CN / HK / US / CRYPTO）")
        mkts: List[str] = []
        for m in raw:
            nm = normalize_market(str(m))
            if nm not in mkts:
                mkts.append(nm)
        updated["markets"] = mkts

    if "recipients" in payload and payload["recipients"] is not None:
        raw_r = payload["recipients"]
        parsed = parse_recipients(raw_r)
        if isinstance(raw_r, (list, str)) and str(raw_r).strip() and not parsed:
            raise ValueError("请输入合法的收件人邮箱地址")
        updated["recipients"] = parsed

    if "channels" in payload and payload["channels"] is not None:
        raw_c = payload["channels"]
        if not isinstance(raw_c, list) or not raw_c:
            raise ValueError("channels 必须至少包含一个推送渠道")
        chs = []
        for c in raw_c:
            cn = str(c).strip().lower()
            if cn not in SUPPORTED_REPORT_CHANNELS:
                raise ValueError(f"不支持的渠道：{c}，可选：{', '.join(SUPPORTED_REPORT_CHANNELS)}")
            if cn not in chs:
                chs.append(cn)
        updated["channels"] = chs

    updated["updated_at"] = _utc_now().isoformat()

    _ensure_settings_table()
    db = SessionLocal()
    try:
        serialized = json.dumps(updated, ensure_ascii=False)
        row = db.query(AppSetting).filter_by(key=REPORT_SETTING_KEY).first()
        if row is None:
            db.add(AppSetting(key=REPORT_SETTING_KEY, value_json=serialized))
        else:
            row.value_json = serialized
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    return get_report_settings_public()


def get_report_settings_public() -> Dict[str, Any]:
    cfg = get_report_settings()
    email_meta = email_config_public()
    env_ch = AlertDispatcher.configured_channels()
    return {
        "enabled": cfg["enabled"],
        "send_time": cfg["send_time"],
        "timezone": cfg["timezone"],
        "markets": cfg["markets"],
        "supported_markets": list(MARKETS),
        "recipients": cfg["recipients"],
        "recipients_masked": [mask_email(r) for r in cfg["recipients"]],
        "channels": cfg["channels"],
        "supported_channels": list(SUPPORTED_REPORT_CHANNELS),
        "updated_at": cfg["updated_at"],
        "email_provider": email_meta,
        "other_channels": {
            "pushplus_configured": bool(env_ch.get("pushplus")),
            "discord_configured": bool(env_ch.get("discord")),
        },
        "max_attempts": int(settings.DAILY_REPORT_MAX_ATTEMPTS or 3),
    }


def _serialize_delivery(row: DailyReportDelivery) -> Dict[str, Any]:
    stale_p = row.status == "PENDING" and _is_stale_pending(row)
    stage_meta = classify_delivery_stage(
        row.status,
        row.error_detail,
        is_stale_pending=stale_p,
        provider_message_id=row.provider_message_id,
    )
    return {
        "id": row.id,
        "report_date": row.report_date,
        "brief_id": row.brief_id,
        "kind": row.kind,
        "channel": row.channel,
        "provider": row.provider,
        "dedupe_key": row.dedupe_key,
        "recipients_masked": row.recipients_masked,
        "subject": row.subject,
        "status": row.status,
        "delivery_stage": stage_meta["delivery_stage"],
        "delivery_stage_label_zh": stage_meta["delivery_stage_label_zh"],
        "is_stale_pending": stale_p,
        "attempts": row.attempts,
        "provider_message_id": row.provider_message_id,
        "error_detail": row.error_detail,
        "latency_ms": row.latency_ms,
        "trigger": row.trigger,
        "claimed_at": row.claimed_at.isoformat() if row.claimed_at else None,
        "sent_at": row.sent_at.isoformat() if row.sent_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _is_stale_pending(row: DailyReportDelivery, now: Optional[datetime] = None) -> bool:
    ref = row.claimed_at or row.updated_at or row.created_at
    if ref is None:
        return True
    cur = _utc_naive(now)
    return (cur - ref).total_seconds() >= STALE_PENDING_SECONDS


def _load_or_build_brief(
    report_date: Optional[str],
    *,
    force_regenerate: bool = False,
    markets: Optional[Sequence[str]] = None,
    universe: Optional[Sequence[str]] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    ensure_daily_report_tables()
    now = now_utc or _utc_now()
    target_date = (report_date or bjt_today(now).isoformat()).strip()
    cfg = get_report_settings()
    use_markets = list(markets) if markets is not None else cfg["markets"]

    if not force_regenerate:
        db = SessionLocal()
        try:
            rec = db.query(DailyBrief).filter_by(date_str=target_date).first()
            if rec is not None:
                parsed_report = json.loads(rec.report_json) if rec.report_json else None
                public_url = (settings.PUBLIC_BASE_URL or "").strip()
                html_body = rec.html_body
                text_body = rec.text_body or rec.full_markdown
                if not html_body and parsed_report:
                    html_body = render_daily_report_html(parsed_report, public_base_url=public_url)
                elif not html_body:
                    # Legacy row without structured JSON: wrap markdown safely
                    html_body = (
                        '<!doctype html><html lang="zh-CN"><body style="font-family:sans-serif;max-width:640px;margin:0 auto;padding:16px;">'
                        f'<pre style="white-space:pre-wrap;font-family:inherit;line-height:1.6;">{rec.full_markdown}</pre></body></html>'
                    )
                subject = (
                    build_email_subject(parsed_report, is_test=False)
                    if parsed_report
                    else f"QuantPilot AI 每日投研日报（{rec.date_str}）"
                )
                return {
                    "id": rec.id,
                    "date": rec.date_str,
                    "date_bjt": rec.date_str,
                    "subject": subject,
                    "markdown": rec.full_markdown,
                    "html": html_body,
                    "text": text_body,
                    "report": parsed_report,
                    "calendar_mode": rec.calendar_mode,
                    "generated_at": (rec.generated_at or rec.created_at).isoformat()
                    if (rec.generated_at or rec.created_at)
                    else None,
                    "l1_count": rec.l1_count,
                    "l2_count": rec.l2_count,
                    "l3_count": rec.l3_count,
                }
        finally:
            db.close()

    return generate_daily_report(
        universe=universe,
        markets=use_markets,
        now_utc=now,
        persist=True,
    )


def _build_provider_idempotency_key(
    *,
    date_str: str,
    channel: str,
    norm_kind: str,
    dedupe_key: Optional[str],
    row_id: int,
) -> str:
    """Derive a strictly stable provider Idempotency-Key across all retries for the same business slot (HZ-07).

    NEVER appends attempt counters (`-aN`), so timeout retries and reclaimed stale slots always
    send the exact same `Idempotency-Key` header to Resend.
    """
    if dedupe_key is not None:
        return f"qp-daily-{date_str}-{channel}"
    return f"qp-daily-{norm_kind.lower()}-{date_str}-{row_id}"


def _is_uncertain_delivery_error(
    error_detail: Optional[str],
    delivery_stage: Optional[str] = None,
) -> bool:
    """True when an outbound send failed with an ambiguous transport/timeout error (provider may have accepted)."""
    if str(delivery_stage or "").upper() == "TIMEOUT":
        return True
    err_l = str(error_detail or "").lower()
    return any(
        tok in err_l
        for tok in (
            "timeout",
            "timed out",
            "readtimeout",
            "connecttimeout",
            "writetimeout",
            "pooltimeout",
            "remoteprotocolerror",
            "connection reset",
            "网络错误",
            "连接超时",
            "超时",
        )
    )


def _reconcile_resend_before_retry(
    *,
    idempotency_key: Optional[str],
    provider_message_id: Optional[str] = None,
    subject: Optional[str] = None,
    recipients: Optional[Sequence[str]] = None,
    timeout: float = 5.0,
) -> Optional[EmailSendResult]:
    """Query Resend before retrying an uncertain timeout/stale delivery to avoid duplicate sends (E06 / F20)."""
    if resolve_email_provider() != "resend":
        return None
    api_key = (settings.RESEND_API_KEY or "").strip()
    if not api_key or (not idempotency_key and not provider_message_id and not subject):
        return None
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
    }
    url = f"{RESEND_ENDPOINT}/{provider_message_id}" if provider_message_id else RESEND_ENDPOINT
    t0 = time.perf_counter()
    try:
        resp = httpx.get(url, headers=headers, timeout=timeout)
        if resp.status_code >= 300:
            return None
        body = resp.json()
    except Exception:
        return None

    latency = round((time.perf_counter() - t0) * 1000.0, 1)
    candidates: List[Dict[str, Any]] = []
    if isinstance(body, dict):
        if body.get("id"):
            candidates.append(body)
        if isinstance(body.get("data"), list):
            candidates.extend(c for c in body["data"] if isinstance(c, dict))
    elif isinstance(body, list):
        candidates.extend(c for c in body if isinstance(c, dict))

    norm_subject = (subject or "").strip()
    norm_rcpts = {str(r).strip().lower() for r in (recipients or []) if str(r).strip()}

    for rec in candidates:
        rec_id = str(rec.get("id") or "").strip()
        rec_idem = str(rec.get("idempotency_key") or "").strip()
        rec_subj = str(rec.get("subject") or "").strip()
        raw_to = rec.get("to")
        if isinstance(raw_to, str):
            rec_to = {raw_to.strip().lower()}
        elif isinstance(raw_to, list):
            rec_to = {str(x).strip().lower() for x in raw_to if str(x).strip()}
        else:
            rec_to = set()

        subject_rcpt_match = (
            bool(norm_subject)
            and rec_subj == norm_subject
            and (not norm_rcpts or bool(norm_rcpts & rec_to))
        )
        matched = (
            (bool(provider_message_id) and rec_id == str(provider_message_id).strip())
            or (bool(idempotency_key) and rec_idem == str(idempotency_key).strip())
            or subject_rcpt_match
        )
        if not matched or not rec_id:
            continue
        last_ev = str(rec.get("last_event") or "accepted").strip().lower()
        if last_ev in ("bounced", "failed", "complained", "suppressed"):
            return None
        stage = "DELIVERED" if last_ev == "delivered" else "PROVIDER_ACCEPTED"
        metrics_registry.increment(
            "daily_report",
            "daily_report_reconciled_total",
            1.0,
            labels={"channel": "email", "outcome": "provider_accepted"},
        )
        return EmailSendResult(
            ok=True,
            status=stage,
            provider="resend",
            message_id=rec_id[:128],
            status_code=200,
            latency_ms=latency,
            delivery_stage=stage,
        )
    return None


def _send_with_retries(
    msg: OutgoingEmail,
    *,
    max_attempts: int = 3,
    backoff_seconds: Sequence[float] = (1.0, 3.0),
    reconcile_before_first: bool = False,
    existing_provider_message_id: Optional[str] = None,
) -> tuple:
    attempts = 0
    last_res = None
    cap = max(1, min(int(max_attempts or 1), 5))

    if reconcile_before_first and msg.idempotency_key:
        reconciled = _reconcile_resend_before_retry(
            idempotency_key=msg.idempotency_key,
            provider_message_id=existing_provider_message_id,
            subject=msg.subject,
            recipients=msg.to,
        )
        if reconciled is not None and reconciled.ok:
            return reconciled, 0

    for i in range(cap):
        attempts += 1
        last_res = send_email(msg)
        if last_res.ok or not last_res.retryable:
            break
        if i + 1 < cap:
            if _is_uncertain_delivery_error(last_res.error, last_res.delivery_stage) and msg.idempotency_key:
                reconciled = _reconcile_resend_before_retry(
                    idempotency_key=msg.idempotency_key,
                    provider_message_id=last_res.message_id or existing_provider_message_id,
                    subject=msg.subject,
                    recipients=msg.to,
                )
                if reconciled is not None and reconciled.ok:
                    return reconciled, attempts
            delay = backoff_seconds[min(i, len(backoff_seconds) - 1)]
            if delay > 0:
                time.sleep(delay)
    return last_res, attempts


def _resolve_email_delivery_values(
    send_res: EmailSendResult,
) -> tuple[str, Optional[str], Optional[str]]:
    """Resolve persisted status without promoting a contradictory ``ok`` flag.

    A provider result is accepted only when its explicit status is accepted.
    The boolean convenience flag cannot turn FAILED/NOT_CONFIGURED into success.
    """
    send_status = normalize_delivery_status(send_res.status)
    if send_res.ok and is_accepted_delivery(send_status):
        return send_status, send_res.message_id or None, None

    persisted_status = (
        send_status if send_status in (FAILED, NOT_CONFIGURED) else FAILED
    )
    persisted_error = sanitize_provider_error(
        send_res.error or "供应商响应未确认受理"
    )
    return persisted_status, None, persisted_error


def _send_secondary_channel(channel: str, title: str, text_body: str) -> Dict[str, Any]:
    disp = AlertDispatcher(timeout=12.0)
    configured = disp.configured_channels()
    if not configured.get(channel):
        return {
            "ok": False,
            "status": NOT_CONFIGURED,
            "provider": channel,
            "message_id": None,
            "error": f"未配置 {channel} 推送凭据",
            "latency_ms": None,
            "delivery_stage": NOT_CONFIGURED,
        }
    try:
        result = disp._send_channel(channel, title, text_body)
        status = normalize_delivery_status(
            result.get("status"),
            provider_message_id=result.get("message_id"),
        )
        ok = bool(
            result.get("ok")
            and is_accepted_delivery(
                status,
                provider_message_id=result.get("message_id"),
            )
        )
        return {
            "ok": ok,
            "status": status if ok else (status if status in (FAILED, NOT_CONFIGURED) else FAILED),
            "provider": result.get("provider") or channel,
            "message_id": result.get("message_id") if ok else None,
            "error": None
            if ok
            else sanitize_provider_error(result.get("error") or "供应商响应未确认受理"),
            "latency_ms": result.get("latency_ms"),
            "delivery_stage": (
                result.get("delivery_stage")
                if ok
                else (
                    NOT_CONFIGURED
                    if status == NOT_CONFIGURED
                    else classify_delivery_stage(
                        FAILED,
                        result.get("error"),
                    )["delivery_stage"]
                )
            ),
        }
    except Exception as exc:
        return {
            "ok": False,
            "status": FAILED,
            "provider": channel,
            "message_id": None,
            "error": sanitize_provider_error(f"{type(exc).__name__}: {exc}"),
            "latency_ms": None,
            "delivery_stage": "FAILED",
        }


def deliver_daily_report(
    *,
    report_date: Optional[str] = None,
    kind: str = "SCHEDULED",
    channels: Optional[Sequence[str]] = None,
    recipients_override: Optional[Sequence[str]] = None,
    force_regenerate: bool = False,
    force_resend: bool = False,
    trigger: str = "api",
    universe: Optional[Sequence[str]] = None,
    now_utc: Optional[datetime] = None,
    retry_backoff: Sequence[float] = (1.0, 3.0),
    brief_payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Deliver a daily research report via real email / secondary channels with ledger audit."""
    ensure_daily_report_tables()
    norm_kind = (kind or "SCHEDULED").strip().upper()
    if norm_kind not in ("SCHEDULED", "MANUAL", "TEST"):
        raise ValueError(f"Invalid delivery kind: {kind!r}")

    cfg = get_report_settings()
    if brief_payload is not None and not force_regenerate:
        date_fallback = (brief_payload.get("date") or report_date or bjt_today(now_utc).isoformat()).strip()
        md_fallback = brief_payload.get("markdown") or ""
        brief = {
            "id": brief_payload.get("id"),
            "date": date_fallback,
            "date_bjt": date_fallback,
            "subject": brief_payload.get("subject") or f"QuantPilot AI 每日投研日报（{date_fallback}）",
            "markdown": md_fallback,
            "html": brief_payload.get("html") or f"<pre>{md_fallback}</pre>",
            "text": brief_payload.get("text") or md_fallback,
            "report": brief_payload.get("report"),
        }
    else:
        brief = _load_or_build_brief(
            report_date,
            force_regenerate=force_regenerate,
            markets=cfg["markets"],
            universe=universe,
            now_utc=now_utc,
        )
    date_str = brief["date"]
    brief_id = brief.get("id")
    if brief_id in (None, "") or not str(brief.get("markdown") or "").strip():
        raise ValueError("DAILY_REPORT_NOT_AVAILABLE")

    target_channels = [
        str(c).strip().lower()
        for c in (channels or cfg["channels"] or ["email"])
        if str(c).strip().lower() in SUPPORTED_REPORT_CHANNELS
    ] or ["email"]

    if recipients_override is not None:
        recipients = parse_recipients(recipients_override)
    else:
        recipients = cfg["recipients"] or default_recipients()
    masked_recips = ", ".join(mask_email(r) for r in recipients) if recipients else None

    is_test = norm_kind == "TEST"
    subject = (
        build_email_subject(brief["report"], is_test=is_test)
        if brief.get("report")
        else (f"【测试】{brief['subject']}" if is_test else brief["subject"])
    )

    results: List[Dict[str, Any]] = []
    for ch in target_channels:
        dedupe_key = f"DAILY_REPORT:{date_str}:{ch}" if norm_kind == "SCHEDULED" else None
        if norm_kind == "MANUAL" and not force_resend:
            # Reuse the scheduled slot when resending a failed/unconfigured delivery for the date
            dedupe_key = f"DAILY_REPORT:{date_str}:{ch}"

        db = SessionLocal()
        row: Optional[DailyReportDelivery] = None
        reconcile_before_first = False
        existing_provider_msg_id: Optional[str] = None
        try:
            if dedupe_key is not None:
                existing = db.query(DailyReportDelivery).filter_by(dedupe_key=dedupe_key).first()
                if existing is not None:
                    if is_accepted_delivery(
                        existing.status,
                        provider_message_id=existing.provider_message_id,
                    ) and not force_resend:
                        metrics_registry.increment(
                            "daily_report",
                            "daily_report_deduped_total",
                            1.0,
                            labels={"channel": ch, "outcome": "already_sent"},
                        )
                        results.append(
                            {
                                "channel": ch,
                                "status": "DEDUPED",
                                "deduped": True,
                                "delivery": _serialize_delivery(existing),
                            }
                        )
                        continue
                    if existing.status == "PENDING" and not _is_stale_pending(existing, now_utc):
                        metrics_registry.increment(
                            "daily_report",
                            "daily_report_deduped_total",
                            1.0,
                            labels={"channel": ch, "outcome": "in_flight"},
                        )
                        results.append(
                            {
                                "channel": ch,
                                "status": "IN_FLIGHT",
                                "deduped": True,
                                "delivery": _serialize_delivery(existing),
                            }
                        )
                        continue
                    # Reclaim FAILED / NOT_CONFIGURED / stale PENDING slot — capture uncertain prior state first
                    prev_was_stale_pending = existing.status == "PENDING"
                    prev_error = existing.error_detail
                    existing_provider_msg_id = existing.provider_message_id
                    reconcile_before_first = bool(
                        prev_was_stale_pending
                        or existing_provider_msg_id
                        or _is_uncertain_delivery_error(prev_error)
                    )
                    existing.status = "PENDING"
                    existing.brief_id = brief_id
                    existing.subject = subject[:255]
                    existing.recipients_masked = masked_recips if ch == "email" else None
                    existing.error_detail = None
                    existing.trigger = trigger
                    existing.claimed_at = _utc_naive(now_utc)
                    db.commit()
                    db.refresh(existing)
                    row = existing
                else:
                    row = DailyReportDelivery(
                        report_date=date_str,
                        brief_id=brief_id,
                        kind=norm_kind,
                        channel=ch,
                        dedupe_key=dedupe_key,
                        recipients_masked=masked_recips if ch == "email" else None,
                        subject=subject[:255],
                        status="PENDING",
                        attempts=0,
                        trigger=trigger,
                        claimed_at=_utc_naive(now_utc),
                    )
                    db.add(row)
                    try:
                        db.commit()
                        db.refresh(row)
                    except IntegrityError:
                        db.rollback()
                        existing = db.query(DailyReportDelivery).filter_by(dedupe_key=dedupe_key).first()
                        results.append(
                            {
                                "channel": ch,
                                "status": "DEDUPED",
                                "deduped": True,
                                "delivery": _serialize_delivery(existing) if existing else None,
                            }
                        )
                        continue
            else:
                row = DailyReportDelivery(
                    report_date=date_str,
                    brief_id=brief_id,
                    kind=norm_kind,
                    channel=ch,
                    dedupe_key=None,
                    recipients_masked=masked_recips if ch == "email" else None,
                    subject=subject[:255],
                    status="PENDING",
                    attempts=0,
                    trigger=trigger,
                    claimed_at=_utc_naive(now_utc),
                )
                db.add(row)
                db.commit()
                db.refresh(row)

            # Perform real outbound delivery
            if ch == "email":
                idem = _build_provider_idempotency_key(
                    date_str=date_str,
                    channel=ch,
                    norm_kind=norm_kind,
                    dedupe_key=dedupe_key,
                    row_id=int(row.id),
                )
                msg = OutgoingEmail(
                    subject=subject,
                    html=brief["html"],
                    text=brief["text"],
                    to=recipients,
                    idempotency_key=idem,
                    tags={"kind": norm_kind.lower(), "report_date": date_str},
                )
                send_res, tries = _send_with_retries(
                    msg,
                    max_attempts=1 if is_test else int(settings.DAILY_REPORT_MAX_ATTEMPTS or 3),
                    backoff_seconds=retry_backoff,
                    reconcile_before_first=reconcile_before_first and not is_test,
                    existing_provider_message_id=existing_provider_msg_id,
                )
                row.provider = send_res.provider
                row.attempts = int(row.attempts or 0) + tries
                row.latency_ms = send_res.latency_ms
                send_status, provider_message_id, delivery_error = (
                    _resolve_email_delivery_values(send_res)
                )
                row.status = send_status
                row.provider_message_id = provider_message_id
                row.error_detail = delivery_error
                if is_accepted_delivery(send_status):
                    row.sent_at = _utc_naive()
            else:
                sec_res = _send_secondary_channel(ch, subject, brief["text"])
                row.provider = sec_res["provider"]
                row.attempts = int(row.attempts or 0) + 1
                row.latency_ms = sec_res["latency_ms"]
                sec_status = normalize_delivery_status(
                    sec_res.get("status"),
                    provider_message_id=sec_res.get("message_id"),
                )
                if sec_res["ok"] and is_accepted_delivery(
                    sec_status,
                    provider_message_id=sec_res.get("message_id"),
                ):
                    row.status = sec_status
                    row.provider_message_id = sec_res.get("message_id") or None
                    row.error_detail = None
                    row.sent_at = _utc_naive()
                else:
                    row.status = (
                        sec_status
                        if sec_status in (FAILED, NOT_CONFIGURED)
                        else FAILED
                    )
                    row.provider_message_id = None
                    row.error_detail = sec_res["error"]

            db.commit()
            db.refresh(row)
            metrics_registry.increment(
                "daily_report",
                "daily_report_deliveries_total",
                1.0,
                labels={"channel": ch, "status": str(row.status).lower()},
            )
            emit_structured_event(
                "daily_report",
                "report_delivery_completed",
                level=(
                    "INFO"
                    if is_accepted_delivery(
                        row.status,
                        provider_message_id=row.provider_message_id,
                    )
                    else "WARNING"
                ),
                fields={
                    "channel": ch,
                    "status": row.status,
                    "attempts": row.attempts,
                    "kind": norm_kind,
                },
            )
            results.append(
                {
                    "channel": ch,
                    "status": row.status,
                    "deduped": False,
                    "delivery": _serialize_delivery(row),
                }
            )
        finally:
            db.close()

    provider_accepted_count = sum(
        1 for r in results if r["status"] == PROVIDER_ACCEPTED
    )
    delivered_count = sum(1 for r in results if r["status"] == DELIVERED)
    sent_count = provider_accepted_count + delivered_count
    deduped_count = sum(1 for r in results if r["status"] in ("DEDUPED", "IN_FLIGHT"))
    failed_count = sum(1 for r in results if r["status"] == FAILED)
    unconfigured_count = sum(1 for r in results if r["status"] == NOT_CONFIGURED)

    return {
        "report_date": date_str,
        "brief_id": brief_id,
        "kind": norm_kind,
        "subject": subject,
        "ok": sent_count > 0 or (deduped_count > 0 and failed_count == 0 and unconfigured_count == 0),
        "provider_accepted_count": provider_accepted_count,
        "delivered_count": delivered_count,
        # Historical compatibility: sent_count means provider-accepted/delivered.
        "sent_count": sent_count,
        "deduped_count": deduped_count,
        "failed_count": failed_count,
        "unconfigured_count": unconfigured_count,
        "results": results,
    }


def send_test_report(
    *,
    to: Optional[Sequence[str]] = None,
    report_date: Optional[str] = None,
    force_regenerate: bool = False,
    channels: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Send a clearly tagged test email without consuming the scheduled dedupe slot."""
    return deliver_daily_report(
        report_date=report_date,
        kind="TEST",
        channels=channels or ["email"],
        recipients_override=to,
        force_regenerate=force_regenerate,
        force_resend=True,
        trigger="api_test",
        retry_backoff=(0.0,),
    )


def list_daily_reports(limit: int = 30, offset: int = 0) -> Dict[str, Any]:
    ensure_daily_report_tables()
    norm_limit = max(1, min(int(limit or 30), 100))
    norm_offset = max(0, int(offset or 0))
    db = SessionLocal()
    try:
        total = db.query(DailyBrief).count()
        rows = (
            db.query(DailyBrief)
            .order_by(DailyBrief.date_str.desc())
            .offset(norm_offset)
            .limit(norm_limit)
            .all()
        )
        dates = [r.date_str for r in rows]
        deliveries = (
            db.query(DailyReportDelivery)
            .filter(DailyReportDelivery.report_date.in_(dates))
            .order_by(DailyReportDelivery.id.desc())
            .all()
            if dates
            else []
        )
        by_date: Dict[str, List[DailyReportDelivery]] = {}
        for d in deliveries:
            by_date.setdefault(d.report_date, []).append(d)

        items: List[Dict[str, Any]] = []
        for r in rows:
            dlist = by_date.get(r.date_str, [])
            non_test = [d for d in dlist if d.kind != "TEST"]
            primary = next((d for d in non_test if d.channel == "email"), None) or (non_test[0] if non_test else (dlist[0] if dlist else None))
            headline = None
            focus_count = 0
            evaluated_count: Optional[int] = None
            failed_count: Optional[int] = None
            if r.report_json:
                try:
                    rj = json.loads(r.report_json)
                    headline = (rj.get("three_minute_conclusion") or {}).get("headline")
                    cnts = rj.get("counts") or {}
                    focus_count = int(cnts.get("focus_picks", 0))
                    if "evaluated" in cnts:
                        evaluated_count = int(cnts.get("evaluated", 0))
                    if "failed" in cnts:
                        failed_count = int(cnts.get("failed", 0))
                except Exception:
                    pass
            stale_p = bool(primary and primary.status == "PENDING" and _is_stale_pending(primary))
            stage_meta = (
                classify_delivery_stage(
                    primary.status,
                    primary.error_detail,
                    is_stale_pending=stale_p,
                    provider_message_id=primary.provider_message_id,
                )
                if primary
                else classify_delivery_stage("GENERATED_ONLY")
            )
            items.append(
                {
                    "id": r.id,
                    "date": r.date_str,
                    "headline": headline,
                    "l1_count": r.l1_count,
                    "l2_count": r.l2_count,
                    "l3_count": r.l3_count,
                    "focus_picks_count": focus_count,
                    "evaluated_count": evaluated_count,
                    "failed_count": failed_count,
                    "data_outage": bool(evaluated_count == 0 and (failed_count or 0) > 0),
                    "calendar_mode": r.calendar_mode,
                    "generated_at": (r.generated_at or r.created_at).isoformat() if (r.generated_at or r.created_at) else None,
                    "delivery_status": primary.status if primary else "NOT_SENT",
                    "delivery_stage": stage_meta["delivery_stage"],
                    "delivery_stage_label_zh": stage_meta["delivery_stage_label_zh"],
                    "delivery_provider": primary.provider if primary else None,
                    "provider_message_id": primary.provider_message_id if primary else None,
                    "last_error": (
                        primary.error_detail
                        if primary
                        and not is_accepted_delivery(
                            primary.status,
                            provider_message_id=primary.provider_message_id,
                        )
                        else None
                    ),
                    "sent_at": primary.sent_at.isoformat() if (primary and primary.sent_at) else None,
                    "delivery_count": len(dlist),
                }
            )

        return {
            "total": total,
            "limit": norm_limit,
            "offset": norm_offset,
            "items": items,
        }
    finally:
        db.close()


def get_daily_report_detail(date_str: str) -> Optional[Dict[str, Any]]:
    ensure_daily_report_tables()
    db = SessionLocal()
    try:
        r = db.query(DailyBrief).filter_by(date_str=date_str.strip()).first()
        if r is None:
            return None
        deliveries = (
            db.query(DailyReportDelivery)
            .filter_by(report_date=r.date_str)
            .order_by(DailyReportDelivery.id.desc())
            .all()
        )
        parsed = None
        if r.report_json:
            try:
                parsed = json.loads(r.report_json)
            except Exception:
                parsed = None
        return {
            "id": r.id,
            "date": r.date_str,
            "l1_count": r.l1_count,
            "l2_count": r.l2_count,
            "l3_count": r.l3_count,
            "calendar_mode": r.calendar_mode,
            "generated_at": (r.generated_at or r.created_at).isoformat() if (r.generated_at or r.created_at) else None,
            "markdown": r.full_markdown,
            "html": r.html_body,
            "text": r.text_body,
            "report": parsed,
            "market_overview": json.loads(r.market_overview_json) if r.market_overview_json else {},
            "deliveries": [_serialize_delivery(d) for d in deliveries],
        }
    finally:
        db.close()


def list_recent_deliveries(limit: int = 30) -> List[Dict[str, Any]]:
    ensure_daily_report_tables()
    db = SessionLocal()
    try:
        rows = (
            db.query(DailyReportDelivery)
            .order_by(DailyReportDelivery.id.desc())
            .limit(max(1, min(int(limit or 30), 200)))
            .all()
        )
        return [_serialize_delivery(r) for r in rows]
    finally:
        db.close()


def daily_report_due_job(now_utc: Optional[datetime] = None) -> Dict[str, Any]:
    """Periodic 60s check run by the VPS daemon scheduler.

    Triggers generation + scheduled email delivery once the configured local
    time (default 08:00 Asia/Shanghai) has passed and today's scheduled email
    has no accepted/delivered record. Failed sends auto-retry after cooldown up to max_attempts.
    """
    cfg = get_report_settings()
    if not cfg.get("enabled"):
        return {"ran": False, "reason": "DISABLED"}

    now = now_utc or _utc_now()
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    tz = ZoneInfo(cfg["timezone"])
    local_now = now.astimezone(tz)
    date_str = local_now.date().isoformat()

    hh, mm = [int(x) for x in cfg["send_time"].split(":")]
    scheduled_dt = local_now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    if local_now < scheduled_dt:
        return {"ran": False, "reason": "BEFORE_SCHEDULE", "date": date_str, "send_time": cfg["send_time"]}

    ensure_daily_report_tables()
    primary_ch = (cfg.get("channels") or ["email"])[0]
    dedupe_key = f"DAILY_REPORT:{date_str}:{primary_ch}"
    max_attempts = max(1, int(settings.DAILY_REPORT_MAX_ATTEMPTS or 3))

    db = SessionLocal()
    try:
        existing = db.query(DailyReportDelivery).filter_by(dedupe_key=dedupe_key).first()
        if existing is not None:
            if is_accepted_delivery(
                existing.status,
                provider_message_id=existing.provider_message_id,
            ):
                return {"ran": False, "reason": "ALREADY_SENT", "date": date_str}
            if existing.status == "PENDING" and not _is_stale_pending(existing, now):
                return {"ran": False, "reason": "IN_FLIGHT", "date": date_str}
            if existing.status == "NOT_CONFIGURED":
                # Don't hammer every 60s when unconfigured; retry at most every cooldown window
                ref = existing.updated_at or existing.created_at
                if ref and (_utc_naive(now) - ref).total_seconds() < AUTO_RETRY_COOLDOWN_SECONDS:
                    return {"ran": False, "reason": "UNCONFIGURED_COOLDOWN", "date": date_str}
            if existing.status == "FAILED":
                if int(existing.attempts or 0) >= max_attempts:
                    return {"ran": False, "reason": "MAX_ATTEMPTS_REACHED", "date": date_str}
                ref = existing.updated_at or existing.created_at
                if ref and (_utc_naive(now) - ref).total_seconds() < AUTO_RETRY_COOLDOWN_SECONDS:
                    return {"ran": False, "reason": "RETRY_COOLDOWN", "date": date_str}
    finally:
        db.close()

    with worker_lease_guard("worker:daily-report", ttl_seconds=600) as lease:
        if not lease["acquired"]:
            return {"ran": False, "reason": "LEASE_HELD", "date": date_str}
        started_at = _utc_now()
        res = deliver_daily_report(
            report_date=date_str,
            kind="SCHEDULED",
            channels=cfg["channels"],
            force_regenerate=False,
            force_resend=False,
            trigger="scheduler",
            now_utc=now,
        )
        try:
            from services.realtime_monitor import record_job_run

            failed_d = int(res.get("failed_count", 0))
            unconfigured_d = int(res.get("unconfigured_count", 0))
            deduped_d = int(res.get("deduped_count", 0))
            if res.get("brief_id") in (None, ""):
                job_status = "FAILED"
                job_error = "DAILY_REPORT_NOT_GENERATED"
                job_errors = 1
            elif failed_d > 0:
                job_status = "FAILED"
                job_error = "DAILY_REPORT_DELIVERY_FAILED"
                job_errors = failed_d
            elif unconfigured_d > 0 or (res.get("sent_count", 0) == 0 and deduped_d == 0):
                job_status = "DEGRADED"
                job_error = "DAILY_REPORT_DELIVERY_INCOMPLETE"
                job_errors = max(1, unconfigured_d)
            else:
                job_status = "OK"
                job_error = None
                job_errors = 0
            record_job_run(
                "daily_report",
                status=job_status,
                started_at=started_at,
                notifications_sent=int(res.get("sent_count", 0)),
                errors_count=job_errors,
                summary={"date": date_str, "trigger": "scheduler"},
                error_detail=job_error,
            )
        except Exception:
            pass
        logger.info(
            "Daily report scheduler run date=%s sent=%s failed=%s unconfigured=%s",
            date_str,
            res["sent_count"],
            res["failed_count"],
            res["unconfigured_count"],
        )
        return {"ran": True, "date": date_str, "result": res}
