from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Callable
from zoneinfo import ZoneInfo

from apscheduler.schedulers.background import BackgroundScheduler

from config import is_local_research_scheduler_enabled, settings
from database import SessionLocal
from sentinel.lease_lock import worker_lease_guard


def _utc_clock(now: datetime | None) -> datetime:
    current = now or datetime.now(timezone.utc)
    return current if current.tzinfo else current.replace(tzinfo=timezone.utc)


def _configured_report_channels(schedule: dict) -> list[str]:
    """Return only channels that have both a saved route and usable credentials."""
    from sentinel.dispatcher import AlertDispatcher
    from sentinel.email_providers import email_config_public, resolve_alert_recipients

    selected = set(schedule.get("channels") or [])
    configured = AlertDispatcher.configured_channels()
    channels: list[str] = []
    if "email" in selected:
        email = email_config_public()
        if email.get("configured") and resolve_alert_recipients():
            channels.append("email")
    if "pushplus" in selected and configured.get("pushplus"):
        channels.append("pushplus")
    if "discord" in selected and configured.get("discord"):
        channels.append("discord")
    return channels


def _configured_notification_channels() -> list[str]:
    from sentinel.notify import unified_channels_status

    return [
        name
        for name, status in unified_channels_status().items()
        if bool(status.get("configured"))
    ]


def local_daily_report_job(*, now: datetime | None = None) -> dict:
    from decision.daily_brief import DailyBriefGenerator
    from models.signal import DailyBrief
    from services.market_calendar import bjt_today
    from services.realtime_monitor import record_job_run
    from services.report_delivery import daily_report_due_job, get_report_settings

    current = _utc_clock(now)
    schedule = get_report_settings()
    if not schedule["enabled"]:
        return {"ran": False, "reason": "DISABLED"}
    if current.astimezone(ZoneInfo(schedule["timezone"])).strftime("%H:%M") < schedule["send_time"]:
        return {"ran": False, "reason": "BEFORE_SCHEDULE"}

    report_date = bjt_today(current).isoformat()
    configured_channels = _configured_report_channels(schedule)
    if configured_channels:
        # Reuse the production delivery state machine for retry cooldowns, provider
        # idempotency, stale-claim recovery and never reporting acceptance as delivery.
        due = daily_report_due_job(now_utc=current)
        if not due.get("ran"):
            return due
        delivery = due.get("result") or {}
        if int(delivery.get("failed_count", 0)) > 0:
            status = "FAILED"
        elif int(delivery.get("unconfigured_count", 0)) > 0:
            status = "DEGRADED"
        else:
            status = "OK"
        return {
            "ran": True,
            "status": status,
            "date": due.get("date", report_date),
            "delivery": "EXTERNAL_CHANNELS",
            "channels": configured_channels,
            "provider_accepted": int(delivery.get("sent_count", 0)),
            "failed_deliveries": int(delivery.get("failed_count", 0)),
            "unconfigured_deliveries": int(delivery.get("unconfigured_count", 0)),
            "deduped_deliveries": int(delivery.get("deduped_count", 0)),
        }

    with worker_lease_guard("worker:daily-report", ttl_seconds=900) as lease:
        if not lease["acquired"]:
            return {"ran": False, "reason": "LEASE_HELD"}
        with SessionLocal() as db:
            existing = db.query(DailyBrief).filter_by(date_str=report_date).first()
            if existing and existing.full_markdown.strip():
                return {"ran": False, "reason": "ALREADY_GENERATED", "brief_id": existing.id}

        summary = {"date": report_date, "delivery": "LOCAL_ARCHIVE_ONLY", "channels": []}
        try:
            brief = DailyBriefGenerator.generate(markets=schedule["markets"], now_utc=current)
            with SessionLocal() as db:
                row = db.query(DailyBrief).filter_by(date_str=report_date, id=brief.get("id")).first()
                if row is None or not row.full_markdown.strip():
                    raise ValueError("DAILY_REPORT_NOT_PERSISTED")
                counts = json.loads(row.report_json or "{}").get("counts") or {}
                summary.update(brief_id=row.id, evaluated=counts.get("evaluated", 0), failed=counts.get("failed", 0))
        except Exception:
            record_job_run(
                "daily_report", status="FAILED", started_at=current, summary=summary,
                errors_count=1, error_detail="DAILY_REPORT_NOT_PERSISTED",
            )
            raise

        data_error = (
            "DAILY_REPORT_HAS_NO_EVALUATED_SYMBOLS" if not summary["evaluated"] else (
                "DAILY_REPORT_DATA_INCOMPLETE" if summary["failed"] else None
            )
        )
        status = "DEGRADED" if data_error else "OK"
        record_job_run(
            "daily_report", status=status, started_at=current, summary=summary,
            scanned_count=summary["evaluated"] + summary["failed"], errors_count=summary["failed"],
            notifications_sent=0, error_detail=data_error,
        )
        return {"ran": True, "status": status, **summary}


def local_weekly_digest_job(*, now: datetime | None = None) -> dict:
    from decision.weekly_digest import WeeklyDigestGenerator, compute_iso_period
    from models.signal import WeeklyDigest
    from services.realtime_monitor import record_job_run

    current = _utc_clock(now)
    local_time = current.astimezone(ZoneInfo("Asia/Shanghai"))
    if local_time.weekday() < 5 or (local_time.weekday() == 5 and local_time.hour < 9):
        return {"ran": False, "reason": "BEFORE_SCHEDULE"}

    period_key, _, _ = compute_iso_period(local_time)
    with worker_lease_guard("worker:weekly-digest", ttl_seconds=900) as lease:
        if not lease["acquired"]:
            return {"ran": False, "reason": "LEASE_HELD"}
        with SessionLocal() as db:
            existing = db.query(WeeklyDigest).filter_by(period_key=period_key).first()
            if existing and existing.full_markdown.strip():
                return {"ran": False, "reason": "ALREADY_GENERATED", "digest_id": existing.id}

        summary = {"period_key": period_key, "delivery": "LOCAL_ARCHIVE_ONLY"}
        try:
            WeeklyDigestGenerator.generate(ref_dt=local_time, force_regenerate=True)
            with SessionLocal() as db:
                row = db.query(WeeklyDigest).filter_by(period_key=period_key).first()
                if row is None or not row.full_markdown.strip():
                    raise ValueError("WEEKLY_DIGEST_NOT_PERSISTED")
                summary["digest_id"] = row.id
        except Exception:
            record_job_run(
                "weekly_digest", status="FAILED", started_at=current, summary=summary,
                errors_count=1, error_detail="WEEKLY_DIGEST_NOT_PERSISTED",
            )
            raise

        record_job_run("weekly_digest", status="OK", started_at=current, summary=summary)
        return {"ran": True, "status": "OK", **summary}


def local_monitor_job() -> dict:
    from services.realtime_monitor import run_monitor_cycle

    channels = _configured_notification_channels()
    with worker_lease_guard("worker:monitor", ttl_seconds=900) as lease:
        if not lease["acquired"]:
            return {"ran": False, "reason": "LEASE_HELD"}
        return run_monitor_cycle(
            force_refresh_quotes=False,
            dispatch_notifications=bool(channels),
            include_price_alerts=True,
            include_trends=False,
            evaluate_strategy_drift=False,
            channels=channels or None,
        )


def register_local_research_jobs(scheduler: BackgroundScheduler, universe_scan_job: Callable[..., dict]) -> None:
    if not is_local_research_scheduler_enabled():
        return

    jobs = [("local_daily_report", local_daily_report_job, 300), ("local_weekly_digest", local_weekly_digest_job, 300)]
    if settings.MONITOR_ENABLED:
        jobs.append(("local_monitor", local_monitor_job, max(15, settings.MONITOR_INTERVAL_SECONDS)))
    for name, job, interval in jobs:
        scheduler.add_job(
            job, "interval", seconds=interval, id=name, replace_existing=True, coalesce=True, max_instances=1,
        )
    if settings.UNIVERSE_SCAN_ENABLED:
        interval = max(30, settings.UNIVERSE_SCAN_INTERVAL_MINUTES)
        scheduler.add_job(
            universe_scan_job, "interval", minutes=interval, id="local_universe_scan", replace_existing=True,
            coalesce=True, max_instances=1, kwargs={"slot_minutes": interval},
            next_run_time=datetime.now(timezone.utc) + timedelta(minutes=5),
        )
