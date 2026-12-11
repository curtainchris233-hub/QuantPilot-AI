"""S2-C 维护任务：按交易所日历发现并重取落后的日线（不用实时报价掩盖历史缺口）。

只读判断 + 显式重取（调用方决定是否联网）。供调度器/健康检查/发布预检调用：

    from data_gateway.maintenance import refresh_stale_daily_series
    report = refresh_stale_daily_series(["NVDA", "SPY"], force_refresh=True)

返回每个标的的：expected/actual/lag_sessions/is_stale/was_refreshed/after_last_date。
重取失败不会静默：错误类型与消息会进入 `error` 字段，`is_stale` 保持真实值。
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

from data_gateway.closed_bars import freshness_for_bars

logger = logging.getLogger(__name__)


def refresh_stale_daily_series(
    symbols: Iterable[str],
    *,
    period: str = "1mo",
    force_refresh: bool = True,
    now_utc: Optional[datetime] = None,
    gateway: Optional[Any] = None,
) -> List[Dict[str, Any]]:
    """Check daily freshness through the exchange calendar and optionally refetch once."""
    gw = gateway
    if gw is None:  # pragma: no cover - normal path
        from data_gateway.gateway import gateway as gw  # type: ignore[assignment]

    now = now_utc or datetime.now(timezone.utc)
    report: List[Dict[str, Any]] = []
    for raw_symbol in symbols:
        symbol = str(raw_symbol or "").strip().upper()
        if not symbol:
            continue
        item: Dict[str, Any] = {
            "symbol": symbol,
            "checked_at_utc": now.isoformat(),
            "is_stale": True,
            "expected_latest": None,
            "actual_latest": None,
            "lag_sessions": None,
            "refetch_attempted": False,
            "refetched": False,
            "after_actual_latest": None,
            "error": None,
        }
        try:
            bars = gw.get_historical_bars(symbol, period=period) or []
            freshness = freshness_for_bars(bars, symbol=symbol, interval="1d", now_utc=now)
            item.update(
                {
                    "is_stale": bool(freshness.get("is_stale")),
                    "expected_latest": freshness.get("expected_latest"),
                    "actual_latest": freshness.get("actual_latest"),
                    "lag_sessions": freshness.get("missed_bars"),
                    "reason": freshness.get("reason"),
                    "reason_zh": freshness.get("reason_zh"),
                }
            )
            if item["is_stale"] and force_refresh:
                item["refetch_attempted"] = True
                refreshed = gw.get_historical_bars(symbol, period=period, force_refresh=True) or []
                after = freshness_for_bars(refreshed, symbol=symbol, interval="1d", now_utc=now)
                item["refetched"] = True
                item["after_actual_latest"] = after.get("actual_latest")
                item["after_is_stale"] = bool(after.get("is_stale"))
                if not after.get("is_stale"):
                    item["is_stale"] = False
        except Exception as exc:  # keep the honest stale flag, surface the error
            item["error"] = f"{type(exc).__name__}: {exc}"[:300]
            logger.warning("refresh_stale_daily_series failed for %s: %s", symbol, item["error"])
        report.append(item)
    return report
