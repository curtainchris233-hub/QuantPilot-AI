"""Deployment constants, time conversion and scheduling."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional
from zoneinfo import ZoneInfo

from engine.universe_scope import MAX_SCOPE_LIMIT


logger = logging.getLogger("engine.deployments.deployment_runner")

VALID_DEPLOYMENT_MODES = frozenset({"RESEARCH_OBSERVE", "FORMAL_NOTIFY", "VIRTUAL_PAPER"})
VALID_DEPLOYMENT_STATUSES = frozenset({"RUNNING", "PAUSED", "DATA_BLOCKED", "STOPPED"})
VALID_GUARDIAN_STATES = frozenset({"HEALTHY", "WATCH", "PAUSED_BY_GUARDIAN", "RETIRED"})
WEIGHT_CHANGE_THRESHOLD_PCT = 2.0

# Use the same product-wide capability ceiling as scanning, alerts and backtests.
# Larger definitions are refused explicitly instead of being silently narrowed.
DEPLOYMENT_SCOPE_CEILING = MAX_SCOPE_LIMIT


_SIGNAL_MARKET_TIMEZONE: Dict[str, ZoneInfo] = {
    "US": ZoneInfo("America/New_York"),
    "HK": ZoneInfo("Asia/Hong_Kong"),
    "CN": ZoneInfo("Asia/Shanghai"),
    "CRYPTO": ZoneInfo("UTC"),
}


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).isoformat()


def _parse_json(raw: Optional[str], fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def _add_calendar_days(date_str: str, days: int) -> str:
    try:
        dt = datetime.strptime(date_str[:10], "%Y-%m-%d")
        return (dt + timedelta(days=days)).strftime("%Y-%m-%d")
    except Exception:
        return date_str


def _validity_days_for_schedule(rebalance: Optional[str]) -> int:
    sched = str(rebalance or "weekly").strip().lower()
    if sched == "daily":
        return 4
    if sched == "monthly":
        return 35
    return 10
