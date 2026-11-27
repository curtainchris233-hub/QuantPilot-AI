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
from typing import Any, Dict, List, Optional

from runtime_config import get_runtime_config
from config import settings
from data_gateway.gateway import gateway
from data_gateway.scheduler import start_scheduler, stop_scheduler
from database import init_db
from decision.daily_brief import DailyBriefGenerator
from sentinel.dispatcher import dispatcher
from sentinel.lease_lock import renew_worker_lease, worker_lease_guard
from storage.r2_client import r2_client

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("QuantPilotWorker")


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
    init_db()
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

        symbols = _combined_universe()
        synced: List[Dict[str, Any]] = []
        failed: List[Dict[str, str]] = []

        overview = gateway.get_market_overview()

        for sym in symbols:
            try:
                q = gateway.get_quote(sym, force_refresh=True)
                bars = gateway.get_historical_bars(sym, period="3mo")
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
                        }
                    )
            except Exception as e:
                logger.warning("Sync failed for %s: %s", sym, type(e).__name__)
                failed.append({"symbol": sym, "reason": type(e).__name__})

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

        return {
            "mode": "sync",
            "skipped": False,
            "synced_count": len(synced),
            "failed_count": len(failed),
            "r2": r2_meta,
            "alerts": alert_summary,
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
            from services.report_delivery import deliver_daily_report

            try:
                delivery_summary = deliver_daily_report(
                    report_date=date_str,
                    kind="SCHEDULED",
                    force_regenerate=False,
                    force_resend=False,
                    trigger="worker_brief",
                    brief_payload=brief,
                )
            except Exception as e:  # noqa: BLE001
                logger.warning("Daily report delivery failed in brief mode: %s", type(e).__name__)
            alert_summary = dispatcher.scan_and_dispatch_signals(market_date=date_str)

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
    init_db()
    from services.market_calendar import bjt_today
    from services.report_delivery import deliver_daily_report, get_report_settings

    today_str = bjt_today().isoformat()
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

        cfg = get_report_settings()
        brief = DailyBriefGenerator.generate(markets=cfg["markets"])
        date_str = brief.get("date") or today_str

        r2_meta = None
        if archive_r2 and brief.get("markdown"):
            try:
                r2_meta = r2_client.put_bytes(
                    f"briefs/daily_brief_{date_str}.md",
                    brief["markdown"].encode("utf-8"),
                    content_type="text/markdown; charset=utf-8",
                )
            except Exception as e:  # noqa: BLE001
                logger.warning("R2 daily report archive skipped: %s", type(e).__name__)

        delivery = None
        if include_alerts:
            delivery = deliver_daily_report(
                report_date=date_str,
                kind="SCHEDULED",
                channels=cfg["channels"],
                force_regenerate=False,
                force_resend=False,
                trigger=trigger,
                brief_payload=brief,
            )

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

        from ml.predictor_5y import DEFAULT_RADAR_UNIVERSE, train_and_snapshot_5y_radar

        universe = list(dict.fromkeys([*_combined_universe(), *DEFAULT_RADAR_UNIVERSE]))
        snap = train_and_snapshot_5y_radar(symbols=universe, period=period, horizon=horizon)
        return {
            "mode": "train-ml",
            "skipped": False,
            "available": bool(snap.get("available")),
            "model_version": snap.get("model_version"),
            "symbols_scored": len(snap.get("items") or []),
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
        try:
            while running:
                time.sleep(poll_interval_seconds)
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

        return {
            "mode": "weekly-digest",
            "skipped": False,
            "period_key": period_key,
            "week_start": digest["week_start"],
            "week_end": digest["week_end"],
            "r2": r2_meta,
            "push": push_res,
        }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="QuantPilot AI Standalone Worker CLI")
    parser.add_argument(
        "--mode",
        choices=["sync", "brief", "daily-report", "weekly-digest", "train-ml", "daemon"],
        required=True,
        help="Worker execution mode: sync, brief, daily-report, weekly-digest, train-ml, or daemon",
    )
    parser.add_argument(
        "--no-alerts",
        action="store_true",
        help="Skip Sentinel alert / email dispatch after sync/brief/daily-report/weekly-digest",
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

    run_daemon(force_lease=args.force_lease)
    return 0


if __name__ == "__main__":
    sys.exit(main())

