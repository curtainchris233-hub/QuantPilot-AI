"""Standalone QuantPilot Worker CLI.

Usage:
    python worker.py --mode sync
    python worker.py --mode brief
    python worker.py --mode daemon
"""

import argparse
import logging
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

_BACKEND_DIR = str(Path(__file__).resolve().parent)
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from runtime_config import get_runtime_config
from config import get_effective_runtime_mode, settings
from data_gateway.gateway import gateway
from data_gateway.scheduler import start_scheduler, stop_scheduler
from database import init_db
from decision.daily_brief import DailyBriefGenerator
from observability.telemetry import emit_structured_event
from sentinel.dispatcher import dispatcher
from sentinel.lease_lock import renew_worker_lease, worker_lease_guard
from services.realtime_monitor import (
    claim_durable_job_run,
    complete_durable_job_run,
    durable_job_run_guard,
    ensure_durable_job_run_schema,
    heartbeat_durable_job_run,
    record_job_run,
    recover_stale_job_runs,
)
from storage.r2_client import r2_client

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("QuantPilotWorker")


def _evaluate_daily_report_job(
    brief: Dict[str, Any],
    delivery: Optional[Dict[str, Any]],
    *,
    include_alerts: bool,
) -> tuple[str, str, int]:
    """Derive job status from a persisted report and its delivery ledger, not function return alone."""
    report_id = brief.get("id")
    markdown = str(brief.get("markdown") or "").strip()
    if report_id in (None, "") or not markdown:
        return "FAILED", "DAILY_REPORT_NOT_GENERATED", 1
    if not include_alerts:
        return "OK", None, 0
    delivery = delivery or {}
    failed = int(delivery.get("failed_count") or 0)
    unconfigured = int(delivery.get("unconfigured_count") or 0)
    sent = int(delivery.get("sent_count") or 0)
    deduped = int(delivery.get("deduped_count") or 0)
    skipped_reason = str(delivery.get("skipped_reason") or "")
    if failed > 0:
        return "FAILED", "DAILY_REPORT_DELIVERY_FAILED", failed
    if unconfigured > 0 or skipped_reason or (sent == 0 and deduped == 0):
        return "DEGRADED", "DAILY_REPORT_DELIVERY_INCOMPLETE", max(1, unconfigured)
    return "OK", None, 0


def _evaluate_weekly_digest_job(
    digest: Dict[str, Any],
    push_res: Optional[Dict[str, Any]],
    *,
    include_alerts: bool,
) -> tuple[str, str, int]:
    if not str(digest.get("markdown") or "").strip() or not str(digest.get("period_key") or "").strip():
        return "FAILED", "WEEKLY_DIGEST_NOT_GENERATED", 1
    if not include_alerts:
        return "OK", None, 0
    dispatch = (push_res or {}).get("dispatch") or {}
    failed = int(dispatch.get("failed_count") or 0)
    sent = int(dispatch.get("sent_count") or 0)
    deduped = int(dispatch.get("deduped_count") or 0)
    skipped = int(dispatch.get("skipped_count") or 0)
    if failed > 0:
        return "FAILED", "WEEKLY_DIGEST_DELIVERY_FAILED", failed
    if skipped > 0 or (sent == 0 and deduped == 0):
        return "DEGRADED", "WEEKLY_DIGEST_DELIVERY_UNCONFIGURED", max(1, skipped)
    return "OK", None, 0


def _prepare_worker_db() -> None:
    """Initialize DB tables, durable BackgroundJobRun lease schema, and recover any expired runs."""
    init_db()
    ensure_durable_job_run_schema()
    try:
        recover_stale_job_runs()
    except Exception as exc:
        logger.debug("Stale job recovery skipped: %s", exc)


def _combined_universe() -> List[str]:
    cfg = get_runtime_config()
    symbols = list(cfg.get("default_universe") or settings.DEFAULT_UNIVERSE)
    for sym in cfg.get("cn_universe") or settings.DEFAULT_CN_UNIVERSE:
        if sym not in symbols:
            symbols.append(sym)
    return symbols


def run_sync(
    include_alerts: bool = True,
    archive_r2: bool = True,
    force_lease: bool = False,
) -> Dict[str, Any]:
    _prepare_worker_db()
    with worker_lease_guard("worker:sync", ttl_seconds=600, force=force_lease) as lease:
        if not lease["acquired"]:
            holder = lease.get("holder") or {}
            logger.info(
                "Skipping sync: lease worker:sync already held by %s until %s",
                holder.get("owner_id", "another-worker"),
                holder.get("expires_at", "unknown"),
            )
            return {
                "mode": "sync",
                "skipped": True,
                "reason": "LEASE_HELD",
                "synced_count": 0,
                "failed_count": 0,
                "holder": holder,
            }

        started_at = datetime.now(timezone.utc)
        bkey = f"market_sync:{started_at.strftime('%Y-%m-%dT%H')}"
        with durable_job_run_guard(
            "market_sync",
            business_key=bkey,
            owner_id=lease["owner_id"],
            ttl_seconds=600,
            force=force_lease,
        ) as job_claim:
            if not job_claim.get("acquired"):
                return {
                    "mode": "sync",
                    "skipped": True,
                    "reason": "LEASE_HELD",
                    "synced_count": 0,
                    "failed_count": 0,
                    "holder": job_claim.get("holder"),
                }

            symbols = _combined_universe()
            synced: List[Dict[str, Any]] = []
            failed: List[Dict[str, str]] = []
            total_anomalies = 0

            overview = gateway.get_market_overview()
            from data_gateway.anomaly import audit_ohlcv_bars

            for sym in symbols:
                try:
                    q = gateway.get_quote(sym, force_refresh=True)
                    bars, bar_prov = gateway.get_bars_with_provenance(sym, period="3mo", interval="1d")
                    fund_ok = False
                    try:
                        f_snap = gateway.get_fundamentals(sym, force_refresh=False)
                        fund_ok = (f_snap.get("provenance") or {}).get("quality_status") != "UNAVAILABLE"
                    except Exception:
                        fund_ok = False
                    bar_audit = audit_ohlcv_bars(
                        bars,
                        symbol=bar_prov.get("canonical_symbol") or sym,
                        market=bar_prov.get("market") or q.get("market") or "us_equity",
                        interval="1d",
                        timezone_name=bar_prov.get("timezone") or q.get("market_timezone") or "America/New_York",
                        source=str(bar_prov.get("source") or "unknown"),
                        quality_status=str(bar_prov.get("quality_status") or "UNAVAILABLE"),
                        split_guard_meta=bar_prov.get("split_guard"),
                    )
                    total_anomalies += int(bar_audit.get("anomaly_count") or 0)
                    if q.get("quality_status") == "UNAVAILABLE":
                        failed.append({"symbol": sym, "reason": "QUOTE_UNAVAILABLE"})
                    else:
                        synced.append(
                            {
                                "symbol": sym,
                                "price": q.get("price"),
                                "source": q.get("source"),
                                "quality_status": q.get("quality_status"),
                                "bars_count": len(bars),
                                "anomaly_count": int(bar_audit.get("anomaly_count") or 0),
                                "fundamentals_ok": fund_ok,
                            }
                        )
                except Exception as e:
                    logger.warning("Sync failed for %s: %s", sym, type(e).__name__)
                    failed.append({"symbol": sym, "reason": type(e).__name__})

            heartbeat_durable_job_run(
                job_claim["run_id"],
                lease["owner_id"],
                ttl_seconds=600,
                stage="ARCHIVING",
                lease_name=job_claim["lease_name"],
            )

            date_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
            snapshot_payload = {
                "date": date_str,
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "market_overview": {
                    "market_regime": overview.get("market_regime"),
                    "vix_level": overview.get("vix_level"),
                },
                "synced": synced,
                "failed": failed,
                "total_anomalies": total_anomalies,
            }

            r2_meta = None
            if archive_r2:
                try:
                    r2_meta = r2_client.put_json(f"snapshots/sync_{date_str}.json", snapshot_payload)
                except Exception as e:
                    logger.warning("R2 sync snapshot skipped: %s", type(e).__name__)

            alert_summary = None
            if include_alerts:
                alert_summary = dispatcher.scan_and_dispatch_signals(market_date=date_str)

            try:
                job_st = "FAILED" if (symbols and len(synced) == 0) else ("DEGRADED" if failed else "OK")
                record_job_run(
                    "market_sync",
                    status=job_st,
                    started_at=started_at,
                    scanned_count=len(symbols),
                    errors_count=len(failed),
                    summary={
                        "synced_count": len(synced),
                        "failed_count": len(failed),
                        "total_anomalies": total_anomalies,
                    },
                    error_detail=(f"{len(failed)}/{len(symbols)} 标的同步失败" if failed else None),
                    business_key=bkey,
                    lease_owner=lease["owner_id"],
                )
            except Exception:
                pass

            return {
                "mode": "sync",
                "skipped": False,
                "synced_count": len(synced),
                "failed_count": len(failed),
                "total_anomalies": total_anomalies,
                "r2": r2_meta,
                "alerts": alert_summary,
                "job_run_id": job_claim.get("run_id"),
                "lease_owner": lease["owner_id"],
            }


def run_brief(
    include_alerts: bool = True,
    archive_r2: bool = True,
    force_lease: bool = False,
) -> Dict[str, Any]:
    init_db()
    with worker_lease_guard("worker:brief", ttl_seconds=600, force=force_lease) as lease:
        if not lease["acquired"]:
            holder = lease.get("holder") or {}
            logger.info(
                "Skipping brief: lease worker:brief already held by %s until %s",
                holder.get("owner_id", "another-worker"),
                holder.get("expires_at", "unknown"),
            )
            return {
                "mode": "brief",
                "skipped": True,
                "reason": "LEASE_HELD",
                "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                "l1_count": 0,
                "l2_count": 0,
                "l3_count": 0,
                "holder": holder,
            }

        started_at = datetime.now(timezone.utc)
        symbols = _combined_universe()
        brief = DailyBriefGenerator.generate(universe=symbols)
        date_str = brief.get("date") or datetime.now(timezone.utc).strftime("%Y-%m-%d")

        r2_meta = None
        if archive_r2 and brief.get("markdown"):
            try:
                r2_meta = r2_client.put_bytes(
                    f"briefs/daily_brief_{date_str}.md",
                    brief["markdown"].encode("utf-8"),
                    content_type="text/markdown; charset=utf-8",
                )
            except Exception as e:
                logger.warning("R2 brief archive skipped: %s", type(e).__name__)

        alert_summary = None
        delivery_summary = None
        if include_alerts:
            from services.report_delivery import deliver_daily_report, get_report_settings

            try:
                rep_cfg = get_report_settings()
                if rep_cfg.get("enabled", True):
                    delivery_summary = deliver_daily_report(
                        report_date=date_str,
                        kind="SCHEDULED",
                        force_regenerate=False,
                        force_resend=False,
                        trigger="worker_brief",
                        brief_payload=brief,
                    )
                else:
                    delivery_summary = {
                        "sent_count": 0,
                        "failed_count": 0,
                        "unconfigured_count": 0,
                        "skipped_reason": "REPORT_DELIVERY_DISABLED",
                    }
            except Exception as e:
                logger.warning("Daily report delivery failed in brief mode: %s", type(e).__name__)
            alert_summary = dispatcher.scan_and_dispatch_signals(market_date=date_str)

        try:
            from services.realtime_monitor import record_job_run

            job_status, job_error, job_errors = _evaluate_daily_report_job(
                brief,
                delivery_summary,
                include_alerts=include_alerts,
            )
            record_job_run(
                "daily_report",
                status=job_status,
                started_at=started_at,
                scanned_count=len(symbols),
                events_created=int(brief.get("l1_count", 0)) + int(brief.get("l2_count", 0)),
                notifications_sent=int((delivery_summary or {}).get("sent_count", 0)),
                errors_count=job_errors,
                summary={"date": date_str, "trigger": "worker_brief"},
                error_detail=job_error,
            )
        except Exception:
            pass

        return {
            "mode": "brief",
            "skipped": False,
            "date": date_str,
            "l1_count": brief.get("l1_count", 0),
            "l2_count": brief.get("l2_count", 0),
            "l3_count": brief.get("l3_count", 0),
            "r2": r2_meta,
            "delivery": delivery_summary,
            "alerts": alert_summary,
        }


def run_daily_report(
    include_alerts: bool = True,
    archive_r2: bool = True,
    force_lease: bool = False,
    force_regenerate: bool = True,
    trigger: str = "worker",
) -> Dict[str, Any]:
    """Generate and deliver today's Asia/Shanghai multi-market daily research report."""
    _prepare_worker_db()
    from services.market_calendar import bjt_today
    from services.report_delivery import deliver_daily_report, get_report_settings

    today_str = bjt_today().isoformat()
    bkey = f"daily_report:{today_str}"
    with worker_lease_guard("worker:daily-report", ttl_seconds=600, force=force_lease) as lease:
        if not lease["acquired"]:
            holder = lease.get("holder") or {}
            logger.info(
                "Skipping daily-report: lease worker:daily-report already held by %s until %s",
                holder.get("owner_id", "another-worker"),
                holder.get("expires_at", "unknown"),
            )
            return {
                "mode": "daily-report",
                "skipped": True,
                "reason": "LEASE_HELD",
                "date": today_str,
                "holder": holder,
            }

        started_at = datetime.now(timezone.utc)
        with durable_job_run_guard(
            "daily_report",
            business_key=bkey,
            owner_id=lease["owner_id"],
            ttl_seconds=600,
            force=force_lease,
        ) as job_claim:
            if not job_claim.get("acquired"):
                return {
                    "mode": "daily-report",
                    "skipped": True,
                    "reason": "LEASE_HELD",
                    "date": today_str,
                    "holder": job_claim.get("holder"),
                }

            cfg = get_report_settings()
            brief = DailyBriefGenerator.generate(markets=cfg["markets"])
            date_str = brief.get("date") or today_str

            heartbeat_durable_job_run(
                job_claim["run_id"],
                lease["owner_id"],
                ttl_seconds=600,
                stage="ARCHIVING",
                lease_name=job_claim["lease_name"],
            )

            r2_meta = None
            if archive_r2 and brief.get("markdown"):
                try:
                    r2_meta = r2_client.put_bytes(
                        f"briefs/daily_brief_{date_str}.md",
                        brief["markdown"].encode("utf-8"),
                        content_type="text/markdown; charset=utf-8",
                    )
                except Exception as e:
                    logger.warning("R2 daily report archive skipped: %s", type(e).__name__)

            heartbeat_durable_job_run(
                job_claim["run_id"],
                lease["owner_id"],
                ttl_seconds=600,
                stage="DELIVERING",
                lease_name=job_claim["lease_name"],
            )

            delivery = None
            if include_alerts:
                if cfg.get("enabled", True):
                    delivery = deliver_daily_report(
                        report_date=date_str,
                        kind="SCHEDULED",
                        channels=cfg["channels"],
                        force_regenerate=False,
                        force_resend=False,
                        trigger=trigger,
                        brief_payload=brief,
                    )
                else:
                    delivery = {
                        "sent_count": 0,
                        "failed_count": 0,
                        "unconfigured_count": 0,
                        "skipped_reason": "REPORT_DELIVERY_DISABLED",
                    }

            try:
                eval_cnt = int((brief.get("report") or {}).get("counts", {}).get("evaluated", 0))
                fail_cnt = int((brief.get("report") or {}).get("counts", {}).get("failed", 0))
                job_st, job_error, delivery_errors = _evaluate_daily_report_job(
                    brief,
                    delivery,
                    include_alerts=include_alerts,
                )
                if job_st == "OK" and eval_cnt == 0 and fail_cnt > 0:
                    job_st = "DEGRADED"
                    job_error = "DAILY_REPORT_HAS_NO_EVALUATED_SYMBOLS"
                record_job_run(
                    "daily_report",
                    status=job_st,
                    started_at=started_at,
                    scanned_count=eval_cnt + fail_cnt,
                    events_created=int(brief.get("l1_count", 0)) + int(brief.get("l2_count", 0)),
                    notifications_sent=int((delivery or {}).get("sent_count", 0)),
                    errors_count=delivery_errors + fail_cnt,
                    summary={"date": date_str, "evaluated": eval_cnt, "failed_quotes": fail_cnt},
                    error_detail=job_error,
                    business_key=bkey,
                    lease_owner=lease["owner_id"],
                )
            except Exception:
                pass

            return {
                "mode": "daily-report",
                "skipped": False,
                "date": date_str,
                "l1_count": brief.get("l1_count", 0),
                "l2_count": brief.get("l2_count", 0),
                "l3_count": brief.get("l3_count", 0),
                "focus_picks_count": len(brief.get("focus_picks") or []),
                "r2": r2_meta,
                "delivery": delivery,
                "job_run_id": job_claim.get("run_id"),
                "lease_owner": lease["owner_id"],
            }


def run_train_ml(
    period: str = "5y",
    horizon: int = 10,
    force_lease: bool = False,
) -> Dict[str, Any]:
    init_db()
    with worker_lease_guard("worker:train-ml", ttl_seconds=1800, force=force_lease) as lease:
        if not lease["acquired"]:
            holder = lease.get("holder") or {}
            logger.info(
                "Skipping train-ml: lease worker:train-ml already held by %s",
                holder.get("owner_id", "another-worker"),
            )
            return {
                "mode": "train-ml",
                "skipped": True,
                "reason": "LEASE_HELD",
                "available": False,
                "symbols_scored": 0,
                "data_cutoff_date": None,
                "holder": holder,
            }

        started_at = datetime.now(timezone.utc)
        from ml.predictor_5y import DEFAULT_RADAR_UNIVERSE, train_and_snapshot_5y_radar

        universe = list(dict.fromkeys([*_combined_universe(), *DEFAULT_RADAR_UNIVERSE]))
        snap = train_and_snapshot_5y_radar(symbols=universe, period=period, horizon=horizon)
        scored_cnt = len(snap.get("items") or [])
        try:
            from services.realtime_monitor import record_job_run

            record_job_run(
                "train_ml",
                status="OK" if snap.get("available") else "FAILED",
                started_at=started_at,
                scanned_count=len(universe),
                errors_count=0 if snap.get("available") else 1,
                summary={"symbols_scored": scored_cnt, "data_cutoff_date": snap.get("data_cutoff_date")},
                error_detail=(None if snap.get("available") else str(snap.get("reason") or "ML 训练未就绪")),
            )
        except Exception:
            pass
        return {
            "mode": "train-ml",
            "skipped": False,
            "available": bool(snap.get("available")),
            "model_version": snap.get("model_version"),
            "symbols_scored": scored_cnt,
            "data_cutoff_date": snap.get("data_cutoff_date"),
            "oos_scorecard": snap.get("oos_scorecard"),
            "reason": snap.get("reason"),
        }


def run_daemon(poll_interval_seconds: float = 1.0, force_lease: bool = False) -> None:
    init_db()
    with worker_lease_guard("worker:daemon", ttl_seconds=90, force=force_lease) as lease:
        if not lease["acquired"]:
            holder = lease.get("holder") or {}
            logger.warning(
                "Daemon startup skipped: lease worker:daemon already held by %s until %s",
                holder.get("owner_id", "another-worker"),
                holder.get("expires_at", "unknown"),
            )
            return

        running = True

        def _stop(_signum, _frame):
            nonlocal running
            running = False

        signal.signal(signal.SIGINT, _stop)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, _stop)

        start_scheduler()
        logger.info("QuantPilot worker daemon running (lease owner=%s)...", lease["owner_id"])
        last_renew = time.monotonic()
        last_signal_expiry_day = None
        try:
            while running:
                time.sleep(poll_interval_seconds)
                # S3-C2: daily signal-expiry task (idempotent; writes background_job_runs).
                today_utc = datetime.now(timezone.utc).date()
                if last_signal_expiry_day != today_utc:
                    try:
                        from jobs.signal_expiry import run_daily_signal_expiry

                        expiry = run_daily_signal_expiry(record_run=True)
                        logger.info(
                            "Daily signal expiry: scanned=%s expired=%s remaining=%s",
                            expiry.get("scanned"),
                            expiry.get("expired"),
                            expiry.get("remaining_active"),
                        )
                    except Exception:
                        logger.exception("Daily signal expiry failed; retry next daemon day")
                    last_signal_expiry_day = today_utc
                if time.monotonic() - last_renew >= 20.0:
                    if not renew_worker_lease("worker:daemon", lease["owner_id"], ttl_seconds=90):
                        logger.warning("Worker daemon lease lost; shutting down scheduler cleanly.")
                        break
                    last_renew = time.monotonic()
        finally:
            stop_scheduler()
            logger.info("QuantPilot worker daemon stopped.")


def run_weekly_digest(
    include_alerts: bool = True,
    archive_r2: bool = True,
    force_lease: bool = False,
) -> Dict[str, Any]:
    init_db()
    with worker_lease_guard("worker:weekly-digest", ttl_seconds=600, force=force_lease) as lease:
        if not lease["acquired"]:
            holder = lease.get("holder") or {}
            logger.info(
                "Skipping weekly-digest: lease worker:weekly-digest already held by %s until %s",
                holder.get("owner_id", "another-worker"),
                holder.get("expires_at", "unknown"),
            )
            return {
                "mode": "weekly-digest",
                "skipped": True,
                "reason": "LEASE_HELD",
                "period_key": None,
                "holder": holder,
            }

        started_at = datetime.now(timezone.utc)
        from decision.weekly_digest import WeeklyDigestGenerator, push_weekly_digest

        digest = WeeklyDigestGenerator.generate(base_currency="CNY", force_regenerate=True)
        period_key = digest["period_key"]

        r2_meta = None
        if archive_r2 and digest.get("markdown"):
            try:
                r2_meta = r2_client.put_bytes(
                    f"briefs/weekly_digest_{period_key}.md",
                    digest["markdown"].encode("utf-8"),
                    content_type="text/markdown; charset=utf-8",
                )
            except Exception as e:
                logger.warning("R2 weekly digest archive skipped: %s", type(e).__name__)

        push_res = None
        if include_alerts:
            push_res = push_weekly_digest(base_currency="CNY", dedupe=True, force_regenerate=False)

        try:
            from services.realtime_monitor import record_job_run

            job_status, job_error, job_errors = _evaluate_weekly_digest_job(
                digest,
                push_res,
                include_alerts=include_alerts,
            )

            record_job_run(
                "weekly_digest",
                status=job_status,
                started_at=started_at,
                summary={"period_key": period_key},
                errors_count=job_errors,
                error_detail=job_error,
            )
        except Exception:
            pass

        return {
            "mode": "weekly-digest",
            "skipped": False,
            "period_key": period_key,
            "week_start": digest["week_start"],
            "week_end": digest["week_end"],
            "r2": r2_meta,
            "push": push_res,
        }


def run_universe_scan(
    *,
    scope_type: str = "all_watchlist",
    scope_key: str = "all",
    idempotency_key: Optional[str] = None,
    explicit_limit: Optional[int] = None,
    force_lease: bool = False,
) -> Dict[str, Any]:
    """Execute one durable full-universe scan in a persistent worker process."""
    from services.universe_scan import create_scan_run, run_scan

    _prepare_worker_db()
    with worker_lease_guard("worker:universe-scan", ttl_seconds=1800, force=force_lease) as lease:
        if not lease["acquired"]:
            return {
                "mode": "universe-scan",
                "skipped": True,
                "reason": "LEASE_HELD",
                "holder": lease.get("holder"),
            }
        started_at = datetime.now(timezone.utc)
        run = create_scan_run(
            scope_type=scope_type,
            scope_key=scope_key,
            idempotency_key=idempotency_key,
            explicit_limit=explicit_limit,
        )
        if run.get("reused") and str(run.get("status") or "").upper() in {
            "SUCCEEDED",
            "PARTIAL",
            "FAILED",
            "CANCELLED",
        }:
            return {
                "mode": "universe-scan",
                "skipped": True,
                "reason": "IDEMPOTENT_REPLAY",
                **run,
            }
        result = run_scan(run["run_id"])
        status = str(result.get("status") or "FAILED")
        job_status = "OK" if status == "SUCCEEDED" else ("DEGRADED" if status == "PARTIAL" else "FAILED")
        scan_summary = result.get("summary") or {}
        try:
            record_job_run(
                "universe_scan",
                status=job_status,
                started_at=started_at,
                scanned_count=int(result.get("processed_count") or 0),
                errors_count=int(result.get("failed_count") or 0)
                + int(result.get("permission_missing_count") or 0)
                + int(result.get("unresolved_count") or 0)
                + int(result.get("unsupported_count") or 0),
                summary={
                    "run_id": result.get("run_id"),
                    "idempotency_key": result.get("idempotency_key"),
                    "reused": bool(run.get("reused")),
                    "source_digest": result.get("source_digest"),
                    "success_count": result.get("success_count", 0),
                    "partial_count": result.get("partial_count", 0),
                    "failed_count": result.get("failed_count", 0),
                    "permission_missing_count": result.get("permission_missing_count", 0),
                    "unresolved_count": result.get("unresolved_count", 0),
                    "unsupported_count": result.get("unsupported_count", 0),
                    "pending_count": result.get("pending_count", 0),
                    "queue_backlog_at_completion": scan_summary.get(
                        "queue_backlog_at_completion"
                    ),
                    "duration_ms": scan_summary.get("duration_ms"),
                    "coverage": scan_summary.get("coverage"),
                    "market_stats": scan_summary.get("market_stats"),
                },
                error_detail=result.get("last_error"),
                lease_owner=lease["owner_id"],
            )
        except Exception:
            pass
        return {
            "mode": "universe-scan",
            "skipped": False,
            "reused": bool(run.get("reused")),
            "lease_owner": lease["owner_id"],
            **result,
        }


def run_monitor_daemon(
    *,
    once: bool = False,
    force_lease: bool = False,
    force_all_markets: bool = False,
    include_alerts: bool = True,
) -> Dict[str, Any]:
    """Run the independent real-time opportunity & risk monitor (decoupled from cache TTL & daily report)."""
    if get_effective_runtime_mode() == "local_research":
        logger.info("Skipping monitor worker: RUNTIME_MODE=local_research disables cloud background workers.")
        return {"mode": "monitor", "skipped": True, "reason": "LOCAL_RESEARCH_WORKER_DISABLED"}
    _prepare_worker_db()
    from services.realtime_monitor import run_monitor_cycle

    interval_s = max(15, int(settings.MONITOR_INTERVAL_SECONDS or 60))
    if once:
        with worker_lease_guard("worker:monitor", ttl_seconds=120, force=force_lease) as lease:
            if not lease["acquired"]:
                return {"mode": "monitor", "skipped": True, "reason": "LEASE_HELD", "holder": lease.get("holder")}
            slot_key = f"monitor_cycle:{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}"
            with durable_job_run_guard(
                "monitor_cycle",
                business_key=slot_key,
                owner_id=lease["owner_id"],
                ttl_seconds=120,
                force=force_lease,
            ) as job_claim:
                if not job_claim.get("acquired"):
                    return {"mode": "monitor", "skipped": True, "reason": "LEASE_HELD", "holder": job_claim.get("holder")}
                res = run_monitor_cycle(
                    force_all_markets=force_all_markets,
                    dispatch_notifications=include_alerts,
                )
                # Ensure mocked run_monitor_cycle calls also persist final durable job metrics
                if not res.get("job_run_id"):
                    complete_durable_job_run(
                        job_claim["run_id"],
                        lease["owner_id"],
                        status=str(res.get("status") or "OK"),
                        stage="COMPLETED" if str(res.get("status") or "OK") == "OK" else str(res.get("status") or "OK"),
                        scanned_count=int(res.get("scanned_count") or 0),
                        events_created=int(res.get("events_count") or 0),
                        notifications_sent=int(res.get("notifications_sent") or 0),
                        errors_count=len(res.get("errors") or []) if isinstance(res.get("errors"), list) else 0,
                        lease_name=job_claim["lease_name"],
                    )
                emit_structured_event(
                    "background_scan",
                    "monitor_once_completed",
                    fields={"status": res.get("status"), "scanned_count": res.get("scanned_count", 0)},
                )
                return {
                    "mode": "monitor",
                    "skipped": False,
                    "once": True,
                    "lease_owner": lease["owner_id"],
                    "heartbeat_at": job_claim.get("heartbeat_at"),
                    **res,
                }

    with worker_lease_guard("worker:monitor", ttl_seconds=90, force=force_lease) as lease:
        if not lease["acquired"]:
            holder = lease.get("holder") or {}
            logger.warning(
                "Monitor daemon skipped: lease worker:monitor already held by %s until %s",
                holder.get("owner_id", "another-worker"),
                holder.get("expires_at", "unknown"),
            )
            return {"mode": "monitor", "skipped": True, "reason": "LEASE_HELD", "holder": holder}

        running = True

        def _stop(_signum, _frame):
            nonlocal running
            running = False

        signal.signal(signal.SIGINT, _stop)
        if hasattr(signal, "SIGTERM"):
            signal.signal(signal.SIGTERM, _stop)

        logger.info(
            "QuantPilot independent real-time monitor started (interval=%ss, lease owner=%s)...",
            interval_s,
            lease["owner_id"],
        )
        last_renew = time.monotonic()
        next_sweep = 0.0
        cycles = 0
        try:
            while running:
                now_m = time.monotonic()
                if now_m - last_renew >= 20.0:
                    if not renew_worker_lease("worker:monitor", lease["owner_id"], ttl_seconds=90):
                        logger.warning("Monitor daemon lease lost; stopping cleanly.")
                        break
                    last_renew = now_m

                if now_m >= next_sweep:
                    try:
                        slot_key = f"monitor_cycle:{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}"
                        with durable_job_run_guard(
                            "monitor_cycle",
                            business_key=slot_key,
                            owner_id=lease["owner_id"],
                            ttl_seconds=max(90, interval_s * 2),
                            force=False,
                        ) as job_claim:
                            if job_claim.get("acquired"):
                                res = run_monitor_cycle(
                                    force_all_markets=force_all_markets,
                                    dispatch_notifications=include_alerts,
                                )
                                cycles += 1
                                logger.info(
                                    "Monitor cycle #%s status=%s scanned=%s events=%s sent=%s invalidated=%s",
                                    cycles,
                                    res["status"],
                                    res["scanned_count"],
                                    res["events_count"],
                                    res["notifications_sent"],
                                    res["invalidated_count"],
                                )
                    except Exception as exc:
                        logger.error("Monitor cycle raised %s: %s", type(exc).__name__, exc)
                    next_sweep = time.monotonic() + interval_s

                time.sleep(1.0)
        finally:
            logger.info("QuantPilot real-time monitor stopped after %s cycle(s).", cycles)
        return {"mode": "monitor", "skipped": False, "cycles": cycles, "lease_owner": lease["owner_id"]}


def run_rd_discover(
    *,
    symbols: Optional[List[str]] = None,
    max_iterations: int = 4,
    force_lease: bool = False,
) -> Dict[str, Any]:
    """Run controlled RD-Agent discovery under a distributed lease lock (zero live unlock)."""
    init_db()
    with worker_lease_guard("worker:rd_discover", ttl_seconds=900, force=force_lease) as lease:
        if not lease["acquired"]:
            return {"mode": "rd-discover", "skipped": True, "reason": "LEASE_HELD", "sessions_completed": 0}
        from strategy_lab.rd_loop import run_controlled_rd_discovery

        targets = symbols or ["QQQ", "510300.SH", "BTC-USDT"]
        sessions_out: List[Dict[str, Any]] = []
        for sym in targets[:4]:
            try:
                bars = gateway.get_historical_bars(sym, period="2y")
                if not bars or len(bars) < 220:
                    continue
                res = run_controlled_rd_discovery(
                    symbol=sym,
                    bars=bars,
                    max_iterations=max_iterations,
                    holdout_budget=1,
                    use_llm=False,
                )
                sessions_out.append(res["session"])
            except Exception as exc:
                logger.warning("RD-Agent discovery skipped for %s: %s", sym, type(exc).__name__)
        return {
            "mode": "rd-discover",
            "skipped": False,
            "sessions_completed": len(sessions_out),
            "sessions": sessions_out,
        }


def run_autopilot(
    *,
    include_alerts: bool = True,
    lookback_bars: int = 15,
    force_lease: bool = False,
) -> Dict[str, Any]:
    """Run the Autonomous Shadow Virtual-Paper fleet & dispatch Resend opportunity alert emails."""
    _prepare_worker_db()
    with worker_lease_guard("worker:autopilot", ttl_seconds=600, force=force_lease) as lease:
        if not lease["acquired"]:
            holder = lease.get("holder") or {}
            logger.info(
                "Skipping autopilot: lease worker:autopilot already held by %s until %s",
                holder.get("owner_id", "another-worker"),
                holder.get("expires_at", "unknown"),
            )
            return {
                "mode": "autopilot",
                "skipped": True,
                "reason": "LEASE_HELD",
                "deployments_scanned": 0,
                "total_new_signals": 0,
                "total_filled_orders": 0,
                "holder": holder,
            }

        started_at = datetime.now(timezone.utc)
        from engine.autopilot import run_shadow_autopilot_cycle

        res = run_shadow_autopilot_cycle(
            lookback_bars=lookback_bars,
            dispatch_email=include_alerts,
            include_legacy_shadow=True,
        )
        email_deliv = res.get("email_delivery") or {}
        try:
            record_job_run(
                "shadow_autopilot",
                status="OK" if res.get("ok") else "DEGRADED",
                started_at=started_at,
                scanned_count=int(res.get("deployments_scanned") or 0),
                events_created=int(res.get("total_new_signals") or 0),
                notifications_sent=1 if email_deliv.get("ok") else 0,
                errors_count=len(res.get("errors") or []),
                summary={
                    "filled_orders": res.get("total_filled_orders", 0),
                    "email_status": email_deliv.get("status"),
                },
                lease_owner=lease["owner_id"],
            )
        except Exception:
            pass

        return {
            "mode": "autopilot",
            "skipped": False,
            "lease_owner": lease["owner_id"],
            **res,
        }


def run_publish_r2_snapshot(force_lease: bool = False) -> Dict[str, Any]:
    """Build and publish desensitized public read-only snapshots to Cloudflare R2."""
    _prepare_worker_db()
    with worker_lease_guard("worker:publish_r2_snapshot", ttl_seconds=300, force=force_lease) as lease:
        if not lease["acquired"]:
            holder = lease.get("holder") or {}
            logger.info(
                "Skipping publish-r2-snapshot: lease already held by %s until %s",
                holder.get("owner_id", "another-worker"),
                holder.get("expires_at", "unknown"),
            )
            return {
                "mode": "publish-r2-snapshot",
                "skipped": True,
                "reason": "LEASE_HELD",
                "published": [],
                "errors": [],
                "holder": holder,
            }

        from storage.edge_snapshot import publish_edge_snapshots_to_r2

        result = publish_edge_snapshots_to_r2()
        return {
            "mode": "publish-r2-snapshot",
            "skipped": False,
            "lease_owner": lease["owner_id"],
            **result,
        }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="QuantPilot AI Standalone Worker CLI")
    parser.add_argument(
        "--mode",
        choices=[
            "sync",
            "autopilot",
            "brief",
            "daily-report",
            "weekly-digest",
            "train-ml",
            "rd-discover",
            "universe-scan",
            "publish-r2-snapshot",
            "daemon",
            "monitor",
        ],
        required=True,
        help="Worker execution mode: sync, autopilot, brief, daily-report, weekly-digest, train-ml, rd-discover, universe-scan, publish-r2-snapshot, daemon, or monitor",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single monitoring cycle and exit (used with --mode monitor)",
    )
    parser.add_argument(
        "--all-markets",
        action="store_true",
        help="Scan all markets regardless of trading hours (used with --mode monitor)",
    )
    parser.add_argument(
        "--no-alerts",
        action="store_true",
        help="Skip Sentinel alert / email dispatch after sync/autopilot/brief/daily-report/weekly-digest/monitor",
    )
    parser.add_argument(
        "--no-r2",
        action="store_true",
        help="Skip R2 object archive after sync/brief/daily-report/weekly-digest",
    )
    parser.add_argument(
        "--force-lease",
        action="store_true",
        help="Force takeover of an active worker lease (operator recovery only)",
    )
    parser.add_argument("--scope-type", default="all_watchlist", help="Universe scan scope type")
    parser.add_argument("--scope-key", default="all", help="Group name when --scope-type=group")
    parser.add_argument("--idempotency-key", default=None, help="Stable key for one scheduled scan slot")
    parser.add_argument("--explicit-limit", type=int, default=None, help="Explicit visible scan cap; omitted means no cap")
    args = parser.parse_args(argv)

    if args.mode == "sync":
        res = run_sync(
            include_alerts=not args.no_alerts,
            archive_r2=not args.no_r2,
            force_lease=args.force_lease,
        )
        logger.info(
            "Sync completed: skipped=%s synced=%s failed=%s",
            res.get("skipped", False),
            res["synced_count"],
            res["failed_count"],
        )
        return 0

    if args.mode == "autopilot":
        res = run_autopilot(
            include_alerts=not args.no_alerts,
            force_lease=args.force_lease,
        )
        logger.info(
            "Shadow autopilot completed: skipped=%s deployments=%s signals=%s fills=%s email=%s",
            res.get("skipped", False),
            res.get("deployments_scanned", 0),
            res.get("total_new_signals", 0),
            res.get("total_filled_orders", 0),
            (res.get("email_delivery") or {}).get("status"),
        )
        return 0

    if args.mode == "brief":
        res = run_brief(
            include_alerts=not args.no_alerts,
            archive_r2=not args.no_r2,
            force_lease=args.force_lease,
        )
        logger.info(
            "Brief completed: skipped=%s date=%s L1=%s L2=%s L3=%s",
            res.get("skipped", False),
            res["date"],
            res["l1_count"],
            res["l2_count"],
            res["l3_count"],
        )
        return 0

    if args.mode == "daily-report":
        res = run_daily_report(
            include_alerts=not args.no_alerts,
            archive_r2=not args.no_r2,
            force_lease=args.force_lease,
        )
        deliv = res.get("delivery") or {}
        logger.info(
            "Daily report completed: skipped=%s date=%s L1=%s picks=%s sent=%s failed=%s unconfigured=%s",
            res.get("skipped", False),
            res.get("date"),
            res.get("l1_count", 0),
            res.get("focus_picks_count", 0),
            deliv.get("sent_count", 0),
            deliv.get("failed_count", 0),
            deliv.get("unconfigured_count", 0),
        )
        return 0

    if args.mode == "weekly-digest":
        res = run_weekly_digest(
            include_alerts=not args.no_alerts,
            archive_r2=not args.no_r2,
            force_lease=args.force_lease,
        )
        logger.info(
            "Weekly digest completed: skipped=%s period=%s",
            res.get("skipped", False),
            res.get("period_key"),
        )
        return 0

    if args.mode == "train-ml":
        res = run_train_ml(force_lease=args.force_lease)
        logger.info(
            "5Y ML training completed: skipped=%s available=%s scored=%s cutoff=%s",
            res.get("skipped", False),
            res["available"],
            res["symbols_scored"],
            res["data_cutoff_date"],
        )
        return 0

    if args.mode == "rd-discover":
        res = run_rd_discover(force_lease=args.force_lease)
        logger.info(
            "Controlled RD-Agent discovery completed: skipped=%s sessions=%s",
            res.get("skipped", False),
            res.get("sessions_completed", 0),
        )
        return 0

    if args.mode == "monitor":
        res = run_monitor_daemon(
            once=args.once,
            force_lease=args.force_lease,
            force_all_markets=args.all_markets,
            include_alerts=not args.no_alerts,
        )
        logger.info("Monitor exited: skipped=%s", res.get("skipped", False))
        return 0

    if args.mode == "universe-scan":
        res = run_universe_scan(
            scope_type=args.scope_type,
            scope_key=args.scope_key,
            idempotency_key=args.idempotency_key,
            explicit_limit=args.explicit_limit,
            force_lease=args.force_lease,
        )
        logger.info(
            "Universe scan completed: skipped=%s run_id=%s status=%s processed=%s success=%s failed=%s",
            res.get("skipped", False),
            res.get("run_id"),
            res.get("status"),
            res.get("processed_count", 0),
            res.get("success_count", 0),
            res.get("failed_count", 0),
        )
        return 0

    if args.mode == "publish-r2-snapshot":
        res = run_publish_r2_snapshot(force_lease=args.force_lease)
        logger.info(
            "R2 edge snapshot publish completed: skipped=%s published=%s errors=%s",
            res.get("skipped", False),
            len(res.get("published") or []),
            len(res.get("errors") or []),
        )
        return 0

    run_daemon(force_lease=args.force_lease)
    return 0


if __name__ == "__main__":
    sys.exit(main())

