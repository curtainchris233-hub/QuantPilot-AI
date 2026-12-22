"""Period coverage, exchange sessions, incremental planning and resampling."""

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

import pandas as pd
from dateutil.relativedelta import relativedelta

from .common import HISTORY_START_GRACE_DAYS


PERIOD_SPECS: Dict[str, Dict[str, Any]] = {
    "5d": {"days": 7, "months": 0, "years": 0, "yahoo_range": "5d", "tencent_count": 10},
    "1mo": {"days": 31, "months": 1, "years": 0, "yahoo_range": "1mo", "tencent_count": 30},
    "3mo": {"days": 92, "months": 3, "years": 0, "yahoo_range": "3mo", "tencent_count": 80},
    "6mo": {"days": 184, "months": 6, "years": 0, "yahoo_range": "6mo", "tencent_count": 150},
    "1y": {"days": 366, "months": 0, "years": 1, "yahoo_range": "1y", "tencent_count": 280},
    "2y": {"days": 731, "months": 0, "years": 2, "yahoo_range": "2y", "tencent_count": 550},
    # Yahoo v8 does not reliably accept range="3y"; fetch 5y and slice cleanly to 3y.
    "3y": {"days": 1096, "months": 0, "years": 3, "yahoo_range": "5y", "tencent_count": 820},
    "5y": {"days": 1826, "months": 0, "years": 5, "yahoo_range": "5y", "tencent_count": 1320},
    "10y": {"days": 3653, "months": 0, "years": 10, "yahoo_range": "10y", "tencent_count": 2640},
}

INTERVAL_MAP: Dict[str, str] = {
    "1d": "1d",
    "1D": "1d",
    "1wk": "1wk",
    "1w": "1wk",
    "1W": "1wk",
    "1WK": "1wk",
    "1mo": "1mo",
    "1M": "1mo",
    "1MO": "1mo",
    "1m": "1m",
    "5m": "5m",
    "5M": "5m",
    "15m": "15m",
    "15M": "15m",
    "30m": "30m",
    "30M": "30m",
    "1h": "60m",
    "1H": "60m",
    "60m": "60m",
    "60M": "60m",
    "4h": "4h",
    "4H": "4h",
    "240m": "4h",
    "240M": "4h",
}

INTRADAY_INTERVALS: Tuple[str, ...] = ("1m", "5m", "15m", "30m", "60m", "4h")


def _merge_unique(first: List[str], second: List[str]) -> List[str]:
    seen: Set[str] = set()
    out: List[str] = []
    for item in (*first, *second):
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _parse_iso_bar_date(raw_date: Any) -> Optional[str]:
    """Validate and return a canonical YYYY-MM-DD bar date string, or None if invalid."""
    if not isinstance(raw_date, str):
        return None
    d_str = raw_date.strip()[:10]
    if len(d_str) != 10 or d_str[4] != "-" or d_str[7] != "-":
        return None
    try:
        date.fromisoformat(d_str)
    except ValueError:
        return None
    return d_str


def _normalize_period(period: Optional[str]) -> str:
    if period is None:
        return "1y"
    if not isinstance(period, str):
        raise ValueError(
            f"Unsupported period {period!r}; supported: {sorted(PERIOD_SPECS.keys())}"
        )
    p = period.strip().lower()
    if p not in PERIOD_SPECS:
        raise ValueError(
            f"Unsupported period {period!r}; supported: {sorted(PERIOD_SPECS.keys())}"
        )
    return p


def _normalize_interval(interval: Optional[str]) -> str:
    supported_msg = "1d, 1m, 5m, 15m, 30m, 1h, 60m, 4h, 240m, 1wk, 1mo"
    if interval is None:
        return "1d"
    if not isinstance(interval, str):
        raise ValueError(f"Unsupported interval {interval!r}; supported: {supported_msg}")
    raw = interval.strip()
    if not raw:
        raise ValueError(f"Unsupported interval {interval!r}; supported: {supported_msg}")
    norm = INTERVAL_MAP.get(raw) or INTERVAL_MAP.get(raw.upper()) or INTERVAL_MAP.get(raw.lower())
    if not norm:
        raise ValueError(f"Unsupported interval {interval!r}; supported: {supported_msg}")
    return norm


def _compute_target_start(period: str, anchor_date: date) -> date:
    spec = PERIOD_SPECS[period]
    if spec["years"]:
        return anchor_date - relativedelta(years=spec["years"])
    if spec["months"]:
        return anchor_date - relativedelta(months=spec["months"])
    return anchor_date - timedelta(days=spec["days"])


def _period_start_grace_days(norm_period: str) -> int:
    spec = PERIOD_SPECS[norm_period]
    return min(HISTORY_START_GRACE_DAYS, max(1, spec["days"] // 4))


def _bars_cover_period_window(
    bars: List[Dict[str, Any]],
    norm_period: str,
    today_local: date,
) -> bool:
    """Return True if an ascending bar series covers norm_period start (within scaled grace) without sparsity."""
    if not bars:
        return False
    try:
        earliest_date = date.fromisoformat(bars[0]["date"])
        latest_date = date.fromisoformat(bars[-1]["date"])
    except (KeyError, TypeError, ValueError):
        return False
    target_start = _compute_target_start(norm_period, today_local)
    grace_days = _period_start_grace_days(norm_period)
    span_days = (latest_date - earliest_date).days
    # Normal trading calendars yield ~0.65-0.70 bars/calendar day; <0.40 or too few bars signals gapped history.
    is_sparse = (
        len(bars) < 2
        or (norm_period == "5d" and len(bars) < 3)
        or (span_days >= 14 and len(bars) < max(3, int(span_days * 0.40)))
    )
    return earliest_date <= target_start + timedelta(days=grace_days) and not is_sparse


def _last_expected_trading_day(today_local: date) -> date:
    wd = today_local.weekday()  # Mon=0 .. Fri=4, Sat=5, Sun=6
    if wd == 5:
        return today_local - timedelta(days=1)
    if wd == 6:
        return today_local - timedelta(days=2)
    return today_local


def _contract_interval(raw_interval: str) -> str:
    """Map a user interval to the contract's token (`60m`->`1h`, `240m`->`4h`, `1M`->`1mo`).

    `1M` (monthly) and `1m` (one minute) differ only by case, so the raw string must be
    inspected before lowercasing; otherwise monthly bars are judged as one-minute bars.
    """
    from quant_core.markets import to_contract_interval

    return to_contract_interval(raw_interval)


def _is_bar_closed_for_market(bar_date_str: str, market: Optional[str], now_utc: Optional[datetime] = None) -> bool:
    """Return True if the daily bar `bar_date_str` has completed its trading session."""
    try:
        b_date = date.fromisoformat(str(bar_date_str)[:10])
    except Exception:
        return True
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    try:
        from services.market_calendar import market_for_symbol_market, session_close_utc

        mkt_code = market_for_symbol_market(market or "us_equity")
        close_dt = session_close_utc(mkt_code, b_date)
        if close_dt is not None:
            return now >= close_dt
    except Exception:
        pass
    return b_date < now.date()


def _plan_bar_sync(
    existing_bars: List[Dict[str, Any]],
    db_meta: Optional[Dict[str, Any]],
    norm_period: str,
    today_local: date,
    force_refresh: bool,
    *,
    market: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Exact MD-2 gap-aware incremental sync planner with MD-1 adjustment-mode & unclosed-bar refresh checking."""
    spec = PERIOD_SPECS[norm_period]

    db_modes: Set[str] = set(db_meta.get("adjustment_modes") or set()) if db_meta else set()
    has_consistent_mode = len(db_modes) == 1 and "unknown" not in db_modes
    db_mode: Optional[str] = next(iter(db_modes)) if has_consistent_mode else None

    if not existing_bars or not has_consistent_mode:
        return {
            "action": "fetch_full",
            "yahoo_range": spec["yahoo_range"],
            "tencent_count": spec["tencent_count"],
            "replace_incompatible": True,
            "db_mode": db_mode,
        }

    latest_date = date.fromisoformat(existing_bars[-1]["date"])
    covers_start = _bars_cover_period_window(existing_bars, norm_period, today_local)
    gap_days = (today_local - latest_date).days

    # Prevent freezing an unclosed intraday bar as final EOD: if latest_date == today_local and DB row was
    # written before session close, refresh incrementally once session closes (or after 15m intraday).
    intraday_partial_needs_refresh = False
    if market is not None and latest_date == today_local and db_meta and db_meta.get("updated_at"):
        try:
            from services.market_calendar import market_for_symbol_market, session_close_utc

            now_ref = now_utc or datetime.now(timezone.utc)
            if now_ref.tzinfo is None:
                now_ref = now_ref.replace(tzinfo=timezone.utc)
            upd_raw = str(db_meta["updated_at"]).replace("Z", "+00:00")
            upd_dt = datetime.fromisoformat(upd_raw)
            if upd_dt.tzinfo is None:
                upd_dt = upd_dt.replace(tzinfo=timezone.utc)
            mkt_code = market_for_symbol_market(market)
            close_dt = session_close_utc(mkt_code, latest_date)
            if close_dt is not None and upd_dt < close_dt:
                if now_ref >= close_dt or (now_ref - upd_dt).total_seconds() >= 900:
                    intraday_partial_needs_refresh = True
        except Exception:
            intraday_partial_needs_refresh = False

    if (
        not force_refresh
        and not intraday_partial_needs_refresh
        and covers_start
        and latest_date >= _last_expected_trading_day(today_local)
    ):
        return {
            "action": "skip_fresh",
            "yahoo_range": None,
            "tencent_count": 0,
            "replace_incompatible": False,
            "db_mode": db_mode,
        }

    if not covers_start:
        return {
            "action": "fetch_full",
            "yahoo_range": spec["yahoo_range"],
            "tencent_count": spec["tencent_count"],
            "replace_incompatible": False,
            "db_mode": db_mode,
        }

    # Incremental tail sync sized strictly to cover the actual gap since latest_date.
    if gap_days <= 4:
        yahoo_range, tencent_count = "5d", 10
    elif gap_days <= 25:
        yahoo_range, tencent_count = "1mo", 30
    elif gap_days <= 80:
        yahoo_range, tencent_count = "3mo", 80
    elif gap_days <= 165:
        yahoo_range, tencent_count = "6mo", 150
    elif gap_days <= 340:
        yahoo_range, tencent_count = "1y", 280
    elif gap_days <= 700:
        yahoo_range, tencent_count = "2y", 550
    elif gap_days <= 1800:
        yahoo_range, tencent_count = "5y", 1320
    else:
        yahoo_range, tencent_count = "10y", 2640

    return {
        "action": "fetch_incremental",
        "yahoo_range": yahoo_range,
        "tencent_count": tencent_count,
        "replace_incompatible": False,
        "db_mode": db_mode,
    }


def _slice_bars_to_period(
    daily_bars: List[Dict[str, Any]],
    norm_period: str,
    today_local: date,
    allow_stale_anchor: bool = True,
) -> List[Dict[str, Any]]:
    if not daily_bars:
        return []
    cutoff = _compute_target_start(norm_period, today_local).isoformat()
    sliced = [b for b in daily_bars if b["date"] >= cutoff]
    if not sliced and allow_stale_anchor:
        latest_dt = date.fromisoformat(daily_bars[-1]["date"])
        stale_cutoff = _compute_target_start(norm_period, latest_dt).isoformat()
        sliced = [b for b in daily_bars if b["date"] >= stale_cutoff]
    return sliced


def _resample_bars(daily_bars: List[Dict[str, Any]], norm_interval: str) -> List[Dict[str, Any]]:
    if norm_interval == "1d" or not daily_bars:
        return [
            {
                "date": str(b["date"])[:10],
                "open": round(float(b["open"]), 8),
                "high": round(float(b["high"]), 8),
                "low": round(float(b["low"]), 8),
                "close": round(float(b["close"]), 8),
                "volume": round(max(0.0, float(b["volume"])), 8),
            }
            for b in daily_bars
        ]

    df = pd.DataFrame(daily_bars)
    df["dt"] = pd.to_datetime(df["date"])
    df = df.set_index("dt").sort_index()
    # pandas 3.x requires "ME" (MonthEnd); "M" was removed.
    rule = "W-FRI" if norm_interval == "1wk" else "ME"
    agg = (
        df.resample(rule)
        .agg(
            {
                "date": "last",
                "open": "first",
                "high": "max",
                "low": "min",
                "close": "last",
                "volume": "sum",
            }
        )
        .dropna(subset=["open", "high", "low", "close"])
    )
    return [
        {
            "date": str(row["date"])[:10],
            "open": round(float(row["open"]), 8),
            "high": round(float(row["high"]), 8),
            "low": round(float(row["low"]), 8),
            "close": round(float(row["close"]), 8),
            "volume": round(max(0.0, float(row["volume"])), 8),
        }
        for _, row in agg.iterrows()
    ]
