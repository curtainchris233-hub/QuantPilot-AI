"""市场标识、年化因子与无风险利率的唯一真源（quant_core v1.0.0）。

这些口径必须全平台一致：同一份 Sharpe / 年化收益 / 回撤，不能因为调用方不同
而换一套 `periods_per_year`。新增市场或周期时只改这里。
"""

from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache
import math
from typing import Any, Dict, Optional

MARKETS: tuple[str, ...] = ("CN", "HK", "US", "CRYPTO")

#: Supported canonical interval tokens across market gateway, backtest and strategy lab.
INTRADAY_INTERVALS: frozenset[str] = frozenset({"1m", "5m", "15m", "30m", "60m", "4h"})
HIGHER_TIMEFRAME_INTERVALS: frozenset[str] = frozenset({"1d", "1wk", "1mo"})
ALL_CANONICAL_INTERVALS: frozenset[str] = INTRADAY_INTERVALS | HIGHER_TIMEFRAME_INTERVALS

#: Reference calendar year used to derive actual session-segment bar counts when
#: `exchange_calendars` is available (accounts for real holidays & early closes).
CALENDAR_REFERENCE_YEAR: int = 2026


def normalize_interval_token(interval: Optional[str], *, default: str = "1d") -> str:
    """Canonicalize an interval token without losing case sensitivity (`1M` vs `1m`).

    Canonical forms:
      - Monthly: ``1mo`` (from ``1M``, ``1MO``, ``1Mo``, ``1mo``)
      - Weekly: ``1wk`` (from ``1w``, ``1W``, ``1wk``, ``1WK``)
      - Daily: ``1d`` (from ``1d``, ``1D``, empty)
      - 4-hour: ``4h`` (from ``4h``, ``4H``, ``240m``, ``240M``)
      - 1-hour: ``60m`` (from ``60m``, ``60M``, ``1h``, ``1H``)
      - Sub-hourly: ``30m``, ``15m``, ``5m``, ``1m``
    """
    raw = str(interval if interval is not None else default).strip()
    if not raw:
        return default
    # Inspect case BEFORE lowercasing so monthly `1M` never collides with 1-minute `1m`.
    if raw in ("1M", "1MO", "1Mo", "1mo"):
        return "1mo"
    low = raw.lower()
    if low in ("1w", "1wk"):
        return "1wk"
    if low in ("1d", "day", "daily"):
        return "1d"
    if low in ("4h", "240m"):
        return "4h"
    if low in ("1h", "60m"):
        return "60m"
    if low in ("30m", "15m", "5m", "1m"):
        return low
    return low


def to_contract_interval(interval: Optional[str], *, default: str = "1d") -> str:
    """Map any interval alias to the bar_contract / Parquet partition token (`60m` -> `1h`, `240m` -> `4h`, `1M` -> `1mo`)."""
    norm = normalize_interval_token(interval, default=default)
    if norm == "60m":
        return "1h"
    return norm


def normalize_market_code(market_or_symbol: str, market_hint: str | None = None) -> str:
    """把任意市场标签或代码规范成 `CN | HK | US | CRYPTO`。"""
    for candidate in (market_or_symbol, market_hint):
        raw = str(candidate or "").strip()
        if not raw:
            continue
        up = raw.upper()
        low = raw.lower()
        if low in ("crypto", "cex_crypto", "onchain") or up == "CRYPTO":
            return "CRYPTO"
        if low in ("a_share", "cn_equity", "cn") or up == "CN":
            return "CN"
        if low in ("hk_equity", "hk") or up == "HK":
            return "HK"
        if low in ("us_equity", "us") or up == "US":
            return "US"
        if up.endswith((".SH", ".SZ", ".BJ", ".SS")):
            return "CN"
        if up.endswith(".HK"):
            return "HK"
        if up.endswith(("-USDT", "-USDC", "-USD")) and len(up) >= 6:
            return "CRYPTO"
    return "US"


#: 各市场常规交易时段小时数与默认交易日数（供日历回退与日频基准使用）
SESSION_HOURS: dict[str, float] = {"US": 6.5, "HK": 5.5, "CN": 4.0, "CRYPTO": 24.0}
TRADING_DAYS: dict[str, int] = {"US": 252, "HK": 252, "CN": 242, "CRYPTO": 365}

# Regular-session segment lengths in minutes (used when exchange_calendars is unavailable).
_FALLBACK_SESSION_SEGMENTS_MIN: dict[str, tuple[int, ...]] = {
    "US": (390,),
    "HK": (150, 180),
    "CN": (120, 120),
    "CRYPTO": (1440,),
}


def daily_periods_per_year_for(market_or_symbol: str) -> int:
    """Daily trading periods per year for comparative daily-equity risk metrics."""
    mkt = normalize_market_code(market_or_symbol)
    return 365 if mkt == "CRYPTO" else TRADING_DAYS.get(mkt, 252)


def _segments_for_bar_minutes(
    session_segments_min: tuple[int, ...],
    bar_minutes: int,
    *,
    combine_across_lunch: bool = False,
) -> int:
    """Count actual session-aligned bars produced in one trading day for a given bar width."""
    if combine_across_lunch:
        total = sum(session_segments_min)
        return math.ceil(total / bar_minutes) if total > 0 else 0
    return sum(math.ceil(seg / bar_minutes) for seg in session_segments_min if seg > 0)


@lru_cache(maxsize=64)
def _calendar_intraday_periods_per_year(mkt: str, bar_minutes: int) -> tuple[int, str]:
    """Compute annual intraday bar count from real exchange calendar sessions and segment clipping.

    For example, US `4h` (240m) produces 2 session-aligned bars on regular 390m days
    (`09:30–13:30` 240m + `13:30–16:00` 150m) and 1 bar on 210m early-close days.
    """
    if mkt == "CRYPTO":
        return max(12, 365 * (1440 // bar_minutes)), "calendar_24x7"

    combine_across_lunch = bar_minutes >= 240
    try:
        from services.market_calendar import (
            CALENDAR_MODE_EXCHANGE,
            _session_bounds_utc,
            is_trading_day,
        )

        total_bars = 0
        sessions_counted = 0
        used_exchange_calendar = False
        cur = date(CALENDAR_REFERENCE_YEAR, 1, 1)
        while cur.year == CALENDAR_REFERENCE_YEAR:
            ok, mode = is_trading_day(mkt, cur)
            if ok:
                open_utc, bs_utc, be_utc, close_utc, _is_ec, b_mode = _session_bounds_utc(
                    mkt, cur, trading_day_result=(ok, mode)
                )
                if open_utc is not None and close_utc is not None:
                    if b_mode == CALENDAR_MODE_EXCHANGE:
                        used_exchange_calendar = True
                    if bs_utc is not None and be_utc is not None and open_utc < bs_utc < be_utc < close_utc:
                        segs = (
                            int(round((bs_utc - open_utc).total_seconds() / 60.0)),
                            int(round((close_utc - be_utc).total_seconds() / 60.0)),
                        )
                    else:
                        segs = (int(round((close_utc - open_utc).total_seconds() / 60.0)),)
                    total_bars += _segments_for_bar_minutes(
                        segs, bar_minutes, combine_across_lunch=combine_across_lunch
                    )
                    sessions_counted += 1
            cur += timedelta(days=1)
        if sessions_counted >= 200 and total_bars > 0 and used_exchange_calendar:
            return max(12, int(total_bars)), f"exchange_calendar_{CALENDAR_REFERENCE_YEAR}"
    except Exception:
        pass

    days = TRADING_DAYS.get(mkt, 252)
    segs = _FALLBACK_SESSION_SEGMENTS_MIN.get(mkt, (390,))
    per_day = _segments_for_bar_minutes(segs, bar_minutes, combine_across_lunch=combine_across_lunch)
    return max(12, int(days * per_day)), "fallback_session_segments"


def periods_per_year_for(market_or_symbol: str, interval: str = "1d") -> int:
    """Return the canonical annualized bar count for `(market, interval)`.

    Daily/weekly/monthly use standard calendar periods (`252`/`242`/`365`, `52`, `12`).
    Intraday intervals (`4h`/`240m`, `60m`/`1h`, `30m`, `15m`, `5m`, `1m`) use actual
    session-aligned bar counts from the exchange trading calendar (accounting for
    clipped afternoon segments and early closes). All engine, verifier, shadow and
    research callers MUST import this single function.
    """
    mkt = normalize_market_code(market_or_symbol)
    iv = normalize_interval_token(interval)
    if iv == "1wk":
        return 52
    if iv in ("1mo", "1m_bar"):
        return 12
    bar_minutes_map = {
        "4h": 240,
        "60m": 60,
        "30m": 30,
        "15m": 15,
        "5m": 5,
        "1m": 1,
    }
    if iv in bar_minutes_map:
        count, _source = _calendar_intraday_periods_per_year(mkt, bar_minutes_map[iv])
        return count
    return daily_periods_per_year_for(mkt)


def annualization_policy_for(market_or_symbol: str, interval: str = "1d") -> Dict[str, Any]:
    """Return explicit metadata explaining how `(market, interval)` is annualized."""
    mkt = normalize_market_code(market_or_symbol)
    iv = normalize_interval_token(interval)
    bar_minutes_map = {"4h": 240, "60m": 60, "30m": 30, "15m": 15, "5m": 5, "1m": 1}
    if iv in bar_minutes_map:
        bar_ppy, source = _calendar_intraday_periods_per_year(mkt, bar_minutes_map[iv])
        return {
            "market": mkt,
            "interval": iv,
            "bar_periods_per_year": bar_ppy,
            "daily_periods_per_year": daily_periods_per_year_for(mkt),
            "comparative_basis": "DAILY_EQUITY",
            "bar_basis": source,
        }
    ppy = periods_per_year_for(mkt, iv)
    return {
        "market": mkt,
        "interval": iv,
        "bar_periods_per_year": ppy,
        "daily_periods_per_year": daily_periods_per_year_for(mkt),
        "comparative_basis": "NATIVE_PERIOD" if iv in ("1wk", "1mo") else "DAILY_EQUITY",
        "bar_basis": "standard_trading_calendar",
    }


def risk_free_rate_for(market_or_symbol: str) -> float:
    """年化无风险利率（按计价货币）：CN 1.8%，HK 3.5%，US/CRYPTO 4.0%。"""
    mkt = normalize_market_code(market_or_symbol)
    if mkt == "CN":
        return 0.018
    if mkt == "HK":
        return 0.035
    return 0.04


__all__ = [
    "ALL_CANONICAL_INTERVALS",
    "CALENDAR_REFERENCE_YEAR",
    "HIGHER_TIMEFRAME_INTERVALS",
    "INTRADAY_INTERVALS",
    "MARKETS",
    "SESSION_HOURS",
    "TRADING_DAYS",
    "annualization_policy_for",
    "daily_periods_per_year_for",
    "normalize_interval_token",
    "normalize_market_code",
    "periods_per_year_for",
    "risk_free_rate_for",
    "to_contract_interval",
]
