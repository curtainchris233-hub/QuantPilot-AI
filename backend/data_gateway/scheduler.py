import logging
from apscheduler.schedulers.background import BackgroundScheduler
from config import settings
from data_gateway.gateway import gateway

logger = logging.getLogger(__name__)

scheduler = BackgroundScheduler()

def sync_market_data_job():
    logger.info("Executing scheduled market data sync job...")
    try:
        # Sync top indices and configured universe
        from runtime_config import get_runtime_config
        universe = get_runtime_config().get("default_universe") or settings.DEFAULT_UNIVERSE
        for symbol in universe:
            try:
                gateway.get_quote(symbol, force_refresh=True)
                gateway.get_historical_bars(symbol, period="3mo")
            except Exception as e:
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
            from datetime import datetime, timezone
            from services.realtime_monitor import record_job_run

            record_job_run(
                "market_sync",
                status="OK",
                started_at=datetime.now(timezone.utc),
                scanned_count=len(universe),
            )
        except Exception:  # noqa: BLE001
            pass
        logger.info("Scheduled market data sync completed successfully.")
    except Exception as e:
        logger.error(f"Error in background sync job: {e}")

def daily_report_scheduler_tick():
    try:
        from services.report_delivery import daily_report_due_job

        daily_report_due_job()
    except Exception as e:
        logger.warning(f"Error in daily report due-check job: {e}")


def start_scheduler():
    if not scheduler.running:
        scheduler.add_job(
            sync_market_data_job,
            "interval",
            minutes=settings.DATA_CACHE_TTL_MINUTES,
            id="market_data_sync",
            replace_existing=True,
        )
        scheduler.add_job(
            daily_report_scheduler_tick,
            "interval",
            seconds=60,
            id="daily_report_due_check",
            replace_existing=True,
        )
        scheduler.start()
        logger.info("Market data & daily report background scheduler started.")

def stop_scheduler():
    if scheduler.running:
        scheduler.shutdown()
        logger.info("Market data scheduler stopped.")
