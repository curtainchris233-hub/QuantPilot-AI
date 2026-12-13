from __future__ import annotations

import logging
from contextlib import contextmanager
from typing import Any

from config import settings

logger = logging.getLogger(__name__)

_scheduler: Any = None


def _get_scheduler() -> Any:
    global _scheduler
    existing = globals().get("scheduler")
    if existing is not None:
        return existing
    if _scheduler is None:
        from apscheduler.schedulers.background import BackgroundScheduler

        _scheduler = BackgroundScheduler()
    globals()["scheduler"] = _scheduler
    return _scheduler


def __getattr__(name: str) -> Any:
    if name == "scheduler":
        return _get_scheduler()
    if name == "gateway":
        from data_gateway.gateway import gateway as gw

        globals()["gateway"] = gw
        return gw
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

MARKET_SYNC_LEASE_NAME = "worker:market_sync"
MARKET_SYNC_LEASE_TTL_SECONDS = 900


@contextmanager
def _market_sync_lease():
    """Yield True when this process owns the market-sync slot.

    Prevents API replicas and the worker daemon from running the same universe
    sync at the same time. If the lease backend is unavailable we fail open to
    the historical behaviour (run the sync) instead of silently stopping refresh.
    """
    try:
        from sentinel.lease_lock import acquire_worker_lease, release_worker_lease
    except Exception as exc:  # lease module missing -> legacy behaviour
        logger.warning("Market sync lease unavailable (%s); running unguarded.", exc)
        yield True
        return

    claim = None
    try:
        claim = acquire_worker_lease(
            lease_name=MARKET_SYNC_LEASE_NAME,
            ttl_seconds=MARKET_SYNC_LEASE_TTL_SECONDS,
        )
    except Exception as exc:
        logger.warning("Market sync lease acquisition failed (%s); running unguarded.", exc)
        yield True
        return

    if not claim.get("acquired"):
        holder = claim.get("holder") or {}
        logger.info(
            "Market sync skipped: lease %s held by %s until %s",
            MARKET_SYNC_LEASE_NAME,
            holder.get("owner_id", "another-worker"),
            holder.get("expires_at", "unknown"),
        )
        yield False
        return
    try:
        yield True
    finally:
        try:
            release_worker_lease(
                lease_name=MARKET_SYNC_LEASE_NAME,
                owner_id=claim.get("owner_id") or "",
            )
        except Exception as exc:
            logger.warning("Market sync lease release failed: %s", exc)


def sync_market_data_job():
    """Single-responsibility market sync entrypoint (lease-guarded, no new scheduler)."""
    with _market_sync_lease() as acquired:
        if not acquired:
            return {"skipped": True, "reason": "market_sync_lease_held"}
        return _run_market_sync_body()


def _run_market_sync_body():
    from datetime import datetime, timezone

    logger.info("Executing scheduled market data sync job...")
    started_at = datetime.now(timezone.utc)
    universe = []
    sync_errors = 0
    try:
        # Sync top indices and configured universe
        from runtime_config import get_runtime_config
        gw = globals().get("gateway")
        if gw is None:
            from data_gateway.gateway import gateway as gw
        universe = list(get_runtime_config().get("default_universe") or settings.DEFAULT_UNIVERSE)
        for symbol in universe:
            try:
                q = gw.get_quote(symbol, force_refresh=True) or {}
                gw.get_historical_bars(symbol, period="3mo")
                if q.get("quality_status") == "UNAVAILABLE":
                    sync_errors += 1
            except Exception as e:
                sync_errors += 1
                logger.warning(f"Error syncing {symbol} in background: {e}")
        try:
            from trend.monitor import scan_watchlist_trends
            scan_watchlist_trends(trigger_alerts=True, force_refresh=False)
        except Exception as e:
            logger.warning(f"Error scanning watchlist trend deltas: {e}")
        try:
            from trading.shadow_engine import step_all_running_shadow_sessions
            step_all_running_shadow_sessions(force_refresh=False)
        except Exception as e:
            logger.warning(f"Error stepping running shadow sessions: {e}")
        try:
            from trading.execution_service import reconcile_open_orders
            reconcile_open_orders(expire_pending=True)
        except Exception as e:
            logger.warning(f"Error reconciling open orders / expiring stale intents: {e}")
        try:
            from trading.bot_runner import run_all_active_bots
            run_all_active_bots(force_refresh=False)
        except Exception as e:
            logger.warning(f"Error running active autonomous bots: {e}")
        try:
            from services.price_alerts import check_all_price_alerts
            check_all_price_alerts(force_refresh=False)
        except Exception as e:
            logger.warning(f"Error checking price/SMA alerts: {e}")
        try:
            from services.signal_ledger import backfill_open_signals
            backfill_open_signals()
        except Exception as e:
            logger.warning(f"Error backfilling signal ledger: {e}")
        try:
            from services.realtime_monitor import record_job_run

            if universe and sync_errors >= len(universe):
                job_st = "FAILED"
            elif sync_errors > 0:
                job_st = "DEGRADED"
            else:
                job_st = "OK"
            record_job_run(
                "market_sync",
                status=job_st,
                started_at=started_at,
                scanned_count=len(universe),
                errors_count=sync_errors,
                error_detail=(f"{sync_errors}/{len(universe)} 只标的行情同步异常" if sync_errors > 0 else None),
            )
        except Exception:
            pass
        logger.info("Scheduled market data sync completed (status=%s, errors=%s).", "OK" if sync_errors == 0 else "DEGRADED", sync_errors)
    except Exception as e:
        logger.error(f"Error in background sync job: {e}")
        try:
            from services.realtime_monitor import record_job_run

            record_job_run(
                "market_sync",
                status="FAILED",
                started_at=started_at,
                scanned_count=len(universe),
                errors_count=sync_errors + 1,
                error_detail=f"{type(e).__name__}: {e}",
            )
        except Exception:
            pass

def daily_report_scheduler_tick():
    try:
        from services.report_delivery import daily_report_due_job

        daily_report_due_job()
    except Exception as e:
        logger.warning(f"Error in daily report due-check job: {e}")


def shadow_autopilot_job():
    try:
        from engine.autopilot import run_shadow_autopilot_cycle

        res = run_shadow_autopilot_cycle(lookback_bars=10, dispatch_email=True)
        logger.info(
            "Shadow autopilot cycle done: deployments=%s new_signals=%s filled_orders=%s email=%s",
            res.get("deployments_scanned", 0),
            res.get("total_new_signals", 0),
            res.get("total_filled_orders", 0),
            (res.get("email_delivery") or {}).get("status"),
        )
    except Exception as e:
        logger.warning(f"Error in shadow autopilot job: {e}")


def universe_scan_job(*, now=None):
    """Run one durable full-watchlist scan per scheduled slot.

    The stable slot key makes a scheduler retry idempotent while still allowing
    the next scheduled period to pick up newly added watchlist symbols.
    ``now`` is a testability seam; production callers keep the default clock.
    """
    from datetime import datetime, timezone

    started_at = now or datetime.now(timezone.utc)
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)
    else:
        started_at = started_at.astimezone(timezone.utc)
    slot_key = f"universe-scan:{started_at.strftime('%Y%m%dT%H')}"
    try:
        from worker import run_universe_scan

        result = run_universe_scan(
            scope_type="all_watchlist",
            scope_key="all",
            idempotency_key=slot_key,
        )
        logger.info(
            "Scheduled universe scan finished: skipped=%s run_id=%s status=%s processed=%s",
            result.get("skipped", False),
            result.get("run_id"),
            result.get("status"),
            result.get("processed_count", 0),
        )
        return result
    except Exception as exc:
        logger.warning("Error in scheduled universe scan: %s", exc)
        try:
            from services.realtime_monitor import record_job_run

            record_job_run(
                "universe_scan",
                status="FAILED",
                started_at=started_at,
                scanned_count=0,
                errors_count=1,
                error_detail=f"{type(exc).__name__}: {exc}",
            )
        except Exception:
            pass
        return {"mode": "universe-scan", "skipped": False, "status": "FAILED", "error": str(exc)}


def start_scheduler():
    sched = _get_scheduler()
    if not sched.running:
        sched.add_job(
            sync_market_data_job,
            "interval",
            minutes=settings.DATA_CACHE_TTL_MINUTES,
            id="market_data_sync",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        sched.add_job(
            shadow_autopilot_job,
            "interval",
            minutes=max(30, int(settings.DATA_CACHE_TTL_MINUTES or 15) * 2),
            id="shadow_autopilot_cycle",
            replace_existing=True,
        )
        sched.add_job(
            daily_report_scheduler_tick,
            "interval",
            seconds=60,
            id="daily_report_due_check",
            replace_existing=True,
        )
        if bool(getattr(settings, "UNIVERSE_SCAN_ENABLED", True)):
            sched.add_job(
                universe_scan_job,
                "interval",
                minutes=max(30, int(getattr(settings, "UNIVERSE_SCAN_INTERVAL_MINUTES", 240) or 240)),
                id="universe_scan_cycle",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
        sched.start()
        logger.info(
            "Market data, shadow autopilot, daily report & universe scan background scheduler started."
        )


def stop_scheduler():
    sched = globals().get("scheduler") or _scheduler
    if sched is not None and sched.running:
        sched.shutdown()
        logger.info("Market data scheduler stopped.")
