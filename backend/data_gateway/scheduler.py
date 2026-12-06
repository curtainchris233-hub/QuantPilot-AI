import logging
from apscheduler.schedulers.background import BackgroundScheduler
from config import (
    get_effective_runtime_mode,
    is_local_research_scheduler_enabled,
    settings,
    validate_local_research_scheduler,
)
from data_gateway.gateway import gateway

logger = logging.getLogger(__name__)

scheduler = BackgroundScheduler()

def sync_market_data_job():
    from datetime import datetime, timezone

    logger.info("Executing scheduled market data sync job...")
    started_at = datetime.now(timezone.utc)
    universe = []
    sync_errors = 0
    try:
        # Sync top indices and configured universe
        from runtime_config import get_runtime_config
        universe = list(get_runtime_config().get("default_universe") or settings.DEFAULT_UNIVERSE)
        for symbol in universe:
            try:
                q = gateway.get_quote(symbol, force_refresh=True) or {}
                gateway.get_historical_bars(symbol, period="3mo")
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


def universe_scan_job(*, now=None, slot_minutes: int | None = None):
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
    if slot_minutes is None:
        slot_key = f"universe-scan:{started_at.strftime('%Y%m%dT%H')}"
    else:
        slot_seconds = slot_minutes * 60
        slot = int(started_at.timestamp()) // slot_seconds * slot_seconds
        slot_key = f"local-universe-scan:{slot_minutes}:{slot}"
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
    if get_effective_runtime_mode() == "local_research":
        if not is_local_research_scheduler_enabled() or scheduler.running:
            return
        from data_gateway.local_schedule import register_local_research_jobs

        validate_local_research_scheduler()
        register_local_research_jobs(scheduler, universe_scan_job)
        scheduler.start()
        logger.info("Local research scheduler started with on-device reports and alerts.")
        return
    if not scheduler.running:
        scheduler.add_job(
            sync_market_data_job,
            "interval",
            minutes=settings.DATA_CACHE_TTL_MINUTES,
            id="market_data_sync",
            replace_existing=True,
        )
        scheduler.add_job(
            shadow_autopilot_job,
            "interval",
            minutes=max(30, int(settings.DATA_CACHE_TTL_MINUTES or 15) * 2),
            id="shadow_autopilot_cycle",
            replace_existing=True,
        )
        scheduler.add_job(
            daily_report_scheduler_tick,
            "interval",
            seconds=60,
            id="daily_report_due_check",
            replace_existing=True,
        )
        if bool(getattr(settings, "UNIVERSE_SCAN_ENABLED", True)):
            scheduler.add_job(
                universe_scan_job,
                "interval",
                minutes=max(30, int(getattr(settings, "UNIVERSE_SCAN_INTERVAL_MINUTES", 240) or 240)),
                id="universe_scan_cycle",
                replace_existing=True,
                max_instances=1,
                coalesce=True,
            )
        scheduler.start()
        logger.info(
            "Market data, shadow autopilot, daily report & universe scan background scheduler started."
        )

def stop_scheduler():
    if scheduler.running:
        scheduler.shutdown()
        logger.info("Market data scheduler stopped.")
