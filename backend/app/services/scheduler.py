"""Incremental Data Sync & Daily Brief Scheduler (APScheduler).

Implements PRD V2.1 §3.1.3 & §6:
- Incremental sync of watchlist symbols (only fetches missing tail bars)
- Automatic retry with backoff on transient network failures
- Deduplication guard against overlapping job runs
- Persists execution telemetry and failure alerts in `scheduler_logs`
"""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Dict, List

from apscheduler.schedulers.background import BackgroundScheduler

from app.config import settings
from app.db import db, utc_now_iso
from app.services.market_data import market_gateway

logger = logging.getLogger(__name__)


class IncrementalUpdateScheduler:
    def __init__(self) -> None:
        self._scheduler = BackgroundScheduler(timezone="Asia/Shanghai")
        self._running_lock = threading.Lock()
        self._started = False

    def start(self) -> None:
        if self._started or not settings.scheduler_enabled:
            return
        interval_min = int(db.get_setting("scheduler_interval_minutes") or settings.scheduler_interval_minutes)
        self._scheduler.add_job(
            self.run_incremental_watchlist_sync,
            trigger="interval",
            minutes=max(5, interval_min),
            id="watchlist_incremental_sync",
            replace_existing=True,
            max_instances=1,
        )
        self._scheduler.start()
        self._started = True
        logger.info("QuantPilot incremental scheduler started (every %d min).", interval_min)

    def shutdown(self) -> None:
        if self._started:
            self._scheduler.shutdown(wait=False)
            self._started = False

    def reschedule(self, interval_minutes: int) -> None:
        db.set_setting("scheduler_interval_minutes", interval_minutes)
        if self._started:
            self._scheduler.reschedule_job(
                "watchlist_incremental_sync",
                trigger="interval",
                minutes=max(5, interval_minutes),
            )

    def run_incremental_watchlist_sync(self, max_retries: int = 2) -> Dict[str, Any]:
        if not self._running_lock.acquire(blocking=False):
            return {"status": "skipped_concurrent", "message": "Sync job already in progress."}

        t0 = time.perf_counter()
        symbols_ok = 0
        bars_touched = 0
        errors: List[str] = []

        try:
            rows = db.fetchall("SELECT symbol FROM watchlist ORDER BY added_at ASC")
            symbols = [r["symbol"] for r in rows]

            for sym in symbols:
                attempt = 0
                while attempt <= max_retries:
                    try:
                        bars, _ = market_gateway.get_daily_bars(sym, lookback_years=1, incremental_only=True)
                        symbols_ok += 1
                        bars_touched += min(len(bars), 30)
                        break
                    except Exception as exc:
                        attempt += 1
                        if attempt > max_retries:
                            errors.append(f"{sym}: {exc}")
                        else:
                            time.sleep(0.4 * attempt)

            duration_ms = int((time.perf_counter() - t0) * 1000)
            status = "ok" if not errors else ("partial_warning" if symbols_ok > 0 else "failed_alert")
            err_msg = "; ".join(errors)[:500]
            now = utc_now_iso()

            db.execute(
                """
                INSERT INTO scheduler_logs
                (job_name, status, symbols_updated, bars_inserted, duration_ms, error_message, executed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                ("watchlist_incremental_sync", status, symbols_ok, bars_touched, duration_ms, err_msg, now),
            )
            return {
                "job_name": "watchlist_incremental_sync",
                "status": status,
                "symbols_updated": symbols_ok,
                "bars_synced": bars_touched,
                "duration_ms": duration_ms,
                "errors": errors,
                "executed_at": now,
            }
        finally:
            self._running_lock.release()

    def status(self) -> Dict[str, Any]:
        logs = db.fetchall(
            "SELECT id, job_name, status, symbols_updated, bars_inserted, duration_ms, error_message, executed_at FROM scheduler_logs ORDER BY id DESC LIMIT 15"
        )
        interval_min = int(db.get_setting("scheduler_interval_minutes") or settings.scheduler_interval_minutes)
        next_run = None
        if self._started:
            job = self._scheduler.get_job("watchlist_incremental_sync")
            if job and job.next_run_time:
                next_run = job.next_run_time.isoformat()
        return {
            "enabled": settings.scheduler_enabled,
            "running": self._started,
            "interval_minutes": interval_min,
            "next_run_time": next_run,
            "recent_logs": logs,
        }


scheduler_service = IncrementalUpdateScheduler()
