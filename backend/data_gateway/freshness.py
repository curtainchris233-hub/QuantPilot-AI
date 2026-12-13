"""Bar freshness contract: compare the latest bar we hold with the latest bar that should exist.

The gateway must never present an old bar as if it were current. This module answers one
question deterministically, with no network access:

    given (market, interval, now_utc) -> which bar is the latest closed bar?

and then compares it with the newest bar in a series to return is_stale / expected_latest /
actual_latest. Equity markets use the exchange calendar (services.market_calendar) so weekends,
holidays and early closes are handled; crypto uses fixed UTC buckets. Every decision is returned
with its reason so callers can explain it in plain Chinese.
"""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

from services.market_calendar import (
    MARKET_TZ,
    is_trading_day,
    market_for_symbol_market,
    previous_session,
    session_close_utc,
)

INTERVAL_MINUTES: Dict[str, int] = {
    "1m": 1,
    "5m": 5,
    "15m": 15,
    "30m": 30,
    "60m": 60,
    "1h": 60,
    "4h": 240,
    "240m": 240,
}
_DAILY_INTERVALS = frozenset({"1d", "1wk", "1w", "1mo"})

# Regular local sessions (lunch excluded). Only the open is taken from here; the close
# always comes from the exchange calendar so early closes stay correct.
_LOCAL_SESSIONS: Dict[str, Tuple[Tuple[time, time], ...]] = {
    "US": ((time(9, 30), time(16, 0)),),
    "HK": ((time(9, 30), time(12, 0)), (time(13, 0), time(16, 0))),
    "CN": ((time(9, 30), time(11, 30)), (time(13, 0), time(15, 0))),
}


def normalize_interval(interval: Optional[str]) -> str:
    """Return a canonical interval key (1d/1wk/1mo or a minute key), preserving `1M` vs `1m`."""
    raw_orig = str(interval or "").strip()
    if not raw_orig:
        return "1d"
    if raw_orig in ("1M", "1MO", "1Mo", "1mo"):
        return "1mo"
    raw = raw_orig.lower()
    if raw in ("1d", "1day", "day", "d"):
        return "1d"
    if raw in ("1wk", "1w", "week", "weekly"):
        return "1wk"
    if raw in ("1mo", "1month", "month", "monthly"):
        return "1mo"
    if raw in INTERVAL_MINUTES:
        return "4h" if raw == "240m" else ("60m" if raw == "1h" else raw)
    return raw


def infer_interval_from_bars(bars: Sequence[Dict[str, Any]]) -> str:
    """Best-effort interval inference from bar timestamps when the caller has none."""
    samples = [b for b in (bars or []) if isinstance(b, dict)]
    if not samples:
        return "1d"
    timed: List[datetime] = []
    for bar in samples[-60:]:
        parsed = _bar_local_dt(bar, ZoneInfo("UTC"))
        if parsed is not None and parsed.time() != time(0, 0):
            timed.append(parsed)
    if len(timed) < 2:
        return "1d"
    deltas = [
        abs((timed[i] - timed[i - 1]).total_seconds()) / 60.0
        for i in range(1, len(timed))
        if 0 < abs((timed[i] - timed[i - 1]).total_seconds()) <= 4 * 3600
    ]
    if not deltas:
        return "60m"
    deltas.sort()
    median = deltas[len(deltas) // 2]
    for label, minutes in (("1m", 1), ("5m", 5), ("15m", 15), ("30m", 30), ("60m", 60), ("4h", 240)):
        if abs(median - minutes) <= max(0.5, minutes * 0.2):
            return label
    return "60m"


def _bar_local_dt(bar: Dict[str, Any], tz: ZoneInfo) -> Optional[datetime]:
    if not isinstance(bar, dict):
        return None
    raw_time = bar.get("time")
    if isinstance(raw_time, (int, float)) and not isinstance(raw_time, bool) and raw_time > 0:
        try:
            return datetime.fromtimestamp(float(raw_time), tz=timezone.utc).astimezone(tz)
        except (OverflowError, OSError, ValueError):
            return None
    for key in ("datetime", "label", "date"):
        value = bar.get(key)
        if not isinstance(value, str) or not value.strip():
            continue
        text = value.strip().replace("Z", "+00:00")
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            continue
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=tz)
        return parsed.astimezone(tz)
    return None

def _sessions_clipped(mkt: str, close_local: datetime) -> List[Tuple[time, time]]:
    """Regular sessions clipped to the real close (handles early closes)."""
    nominal = _LOCAL_SESSIONS.get(mkt) or ((time(9, 30), time(16, 0)),)
    clipped: List[Tuple[time, time]] = []
    for open_time, close_time in nominal:
        if close_local.time() <= open_time:
            continue
        end = close_time if close_local.time() >= close_time else close_local.time()
        clipped.append((open_time, end))
    return clipped


def _trading_minutes(sessions: Sequence[Tuple[time, time]]) -> int:
    total = 0
    for open_time, close_time in sessions:
        total += (close_time.hour * 60 + close_time.minute) - (open_time.hour * 60 + open_time.minute)
    return max(0, total)


def _minute_to_local(d: date, sessions: Sequence[Tuple[time, time]], offset: int, tz: ZoneInfo) -> datetime:
    remaining = max(0, int(offset))
    for open_time, close_time in sessions:
        span = (close_time.hour * 60 + close_time.minute) - (open_time.hour * 60 + open_time.minute)
        if remaining < span:
            return datetime.combine(d, open_time, tzinfo=tz) + timedelta(minutes=remaining)
        remaining -= span
    last = sessions[-1]
    return datetime.combine(d, last[1], tzinfo=tz)


def _elapsed_trading_minutes(sessions: Sequence[Tuple[time, time]], now_local: datetime) -> int:
    clock = now_local.time().replace(microsecond=0)
    elapsed = 0
    for open_time, close_time in sessions:
        if clock <= open_time:
            return elapsed
        if clock >= close_time:
            elapsed += (close_time.hour * 60 + close_time.minute) - (open_time.hour * 60 + open_time.minute)
            continue
        clock_minutes = clock.hour * 60 + clock.minute
        elapsed += clock_minutes - (open_time.hour * 60 + open_time.minute)
        return elapsed
    return elapsed


def _last_completed_offset(total_minutes: int, step: int) -> int:
    if total_minutes <= 0 or step <= 0:
        return 0
    return max(0, ((total_minutes - 1) // step) * step)


def _session_last_bar(
    mkt: str,
    session_date: date,
    step_minutes: int,
    *,
    now_local: Optional[datetime] = None,
) -> Optional[datetime]:
    """Latest bar start (local) that has already closed inside one session date."""
    close_utc = session_close_utc(mkt, session_date)
    if close_utc is None:
        return None
    tz = ZoneInfo(MARKET_TZ[mkt])
    close_local = close_utc.astimezone(tz)
    sessions = _sessions_clipped(mkt, close_local)
    if not sessions:
        return None
    total = _trading_minutes(sessions)
    if total <= 0:
        return None
    if now_local is not None and now_local.date() == session_date:
        elapsed = _elapsed_trading_minutes(sessions, now_local)
        if elapsed >= total:
            # Session has already closed (including early-close days shorter than step_minutes,
            # e.g. US 210m early close vs 240m 4h bucket): the clipped final bucket is closed!
            offset = _last_completed_offset(total, step_minutes)
            return _minute_to_local(session_date, sessions, offset, tz)
        if elapsed < step_minutes:
            return None
        offset = ((elapsed - 1) // step_minutes) * step_minutes
        return _minute_to_local(session_date, sessions, offset, tz)
    offset = _last_completed_offset(total, step_minutes)
    return _minute_to_local(session_date, sessions, offset, tz)


def _calendar_mode(mkt: str, d: date) -> str:
    try:
        _ok, mode = is_trading_day(mkt, d)
        return mode
    except Exception:
        return "unknown"


def _market_code(market: str) -> str:
    raw = str(market or "").strip()
    if raw.lower() in ("us_equity", "hk_equity", "a_share", "crypto"):
        return market_for_symbol_market(raw.lower())
    code = raw.upper()
    return code if code in ("US", "HK", "CN", "CRYPTO") else "US"


def expected_latest_closed_bar(
    market: str,
    interval: str,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Return the expected latest closed bar descriptor for a market/interval."""
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)
    norm_iv = normalize_interval(interval)
    mkt = _market_code(market)

    if mkt == "CRYPTO":
        step = INTERVAL_MINUTES.get(norm_iv)
        if step is None:
            latest = (now - timedelta(days=1)).date()
            return {
                "market": mkt,
                "interval": norm_iv,
                "expected_latest": latest.isoformat(),
                "expected_latest_utc": None,
                "calendar_mode": "24x7",
                "is_session_date": True,
            }
        epoch = int(now.timestamp())
        bucket_start = (epoch // (step * 60)) * (step * 60)
        expected = datetime.fromtimestamp(bucket_start - step * 60, tz=timezone.utc)
        return {
            "market": mkt,
            "interval": norm_iv,
            "expected_latest": expected.isoformat(),
            "expected_latest_utc": expected.isoformat(),
            "calendar_mode": "24x7",
            "is_session_date": False,
        }

    tz = ZoneInfo(MARKET_TZ[mkt])
    now_local = now.astimezone(tz)
    step = INTERVAL_MINUTES.get(norm_iv)

    if norm_iv in _DAILY_INTERVALS or step is None:
        candidate = now_local.date()
        ok, _mode = is_trading_day(mkt, candidate)
        if not ok:
            prev = previous_session(mkt, candidate, inclusive=False)
            if prev is None:
                return {"market": mkt, "interval": norm_iv, "expected_latest": None,
                        "expected_latest_utc": None, "calendar_mode": "unknown"}
            candidate = prev
        else:
            close_utc = session_close_utc(mkt, candidate)
            if close_utc is not None and now < close_utc:
                prev = previous_session(mkt, candidate, inclusive=False)
                if prev is not None:
                    candidate = prev
        return {
            "market": mkt,
            "interval": norm_iv,
            "expected_latest": candidate.isoformat(),
            "expected_latest_utc": session_close_utc(mkt, candidate),
            "calendar_mode": _calendar_mode(mkt, candidate),
            "is_session_date": True,
        }

    today = now_local.date()
    ok_today, _mode = is_trading_day(mkt, today)
    candidate: Optional[date] = today if ok_today else previous_session(mkt, today, inclusive=False)
    for _ in range(8):
        if candidate is None:
            break
        latest = _session_last_bar(
            mkt,
            candidate,
            step,
            now_local=now_local if candidate == today else None,
        )
        if latest is not None:
            return {
                "market": mkt,
                "interval": norm_iv,
                "expected_latest": latest.isoformat(),
                "expected_latest_utc": latest.astimezone(timezone.utc).isoformat(),
                "calendar_mode": _calendar_mode(mkt, candidate),
                "is_session_date": False,
            }
        candidate = previous_session(mkt, candidate, inclusive=False)
    return {
        "market": mkt,
        "interval": norm_iv,
        "expected_latest": None,
        "expected_latest_utc": None,
        "calendar_mode": "unknown",
        "is_session_date": False,
    }

def _count_sessions_between(mkt: str, actual_date: date, expected_date: date, cap: int = 90) -> int:
    """Number of trading sessions between two market-local dates (exclusive/inclusive)."""
    missing = 0
    cur = actual_date + timedelta(days=1)
    while cur <= expected_date and missing < cap:
        try:
            ok, _mode = is_trading_day(mkt, cur)
        except Exception:
            ok = cur.weekday() < 5
        if ok:
            missing += 1
        cur += timedelta(days=1)
    return max(1, missing)


def _iso_or_none(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    return str(value)


_REASON_ZH: Dict[str, str] = {
    "EMPTY_SERIES": "没有任何已收盘 K 线。",
    "EXPECTATION_UNKNOWN": "无法确定应有的最新已收盘 K 线。",
    "UNPARSEABLE_BAR_TIME": "最后一根 K 线的时间无法解析。",
    "MISSING_SESSIONS": "缺少最近若干交易日的数据，展示的是旧收盘价。",
    "MISSING_RECENT_BARS": "缺少最近若干根已收盘 K 线。",
}


def assess_bar_freshness(
    bars: Sequence[Dict[str, Any]],
    *,
    market: str = "us_equity",
    interval: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Compare a bar series with the expected latest closed bar."""
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)
    series = [b for b in (bars or []) if isinstance(b, dict)]
    norm_iv = normalize_interval(interval) if interval else infer_interval_from_bars(series)
    expectation = expected_latest_closed_bar(market, norm_iv, now_utc=now)
    expected_raw = expectation.get("expected_latest")

    mkt = expectation.get("market") or "US"
    tz = ZoneInfo("UTC") if mkt == "CRYPTO" else ZoneInfo(MARKET_TZ.get(mkt, "America/New_York"))
    actual_dt: Optional[datetime] = None
    for bar in reversed(series):
        actual_dt = _bar_local_dt(bar, tz)
        if actual_dt is not None:
            break
    is_daily = norm_iv in _DAILY_INTERVALS
    actual_raw: Optional[str] = None
    if actual_dt is not None:
        actual_raw = actual_dt.date().isoformat() if is_daily else actual_dt.isoformat()

    is_stale = False
    missed_bars: Optional[int] = None
    lag_seconds: Optional[float] = None
    reason = ""
    if not series:
        is_stale = True
        reason = "EMPTY_SERIES"
    elif expected_raw is None:
        reason = "EXPECTATION_UNKNOWN"
    elif actual_dt is None:
        is_stale = True
        reason = "UNPARSEABLE_BAR_TIME"
    elif is_daily:
        expected_date = date.fromisoformat(str(expected_raw)[:10])
        is_stale = actual_dt.date() < expected_date
        if is_stale:
            missed_bars = _count_sessions_between(mkt, actual_dt.date(), expected_date)
            reason = "MISSING_SESSIONS"
            lag_seconds = (now - actual_dt).total_seconds()
    else:
        expected_dt = datetime.fromisoformat(str(expected_raw))
        if expected_dt.tzinfo is None:
            expected_dt = expected_dt.replace(tzinfo=tz)
        lag_seconds = (expected_dt - actual_dt).total_seconds()
        is_stale = lag_seconds > 60.0
        step = INTERVAL_MINUTES.get(norm_iv) or 60
        missed_bars = int(math.ceil(lag_seconds / (step * 60))) if is_stale else 0
        if is_stale:
            reason = "MISSING_RECENT_BARS"
    return {
        "market": mkt,
        "interval": norm_iv,
        "is_stale": bool(is_stale),
        "expected_latest": _iso_or_none(expected_raw),
        "actual_latest": actual_raw,
        "expected_latest_utc": _iso_or_none(expectation.get("expected_latest_utc")),
        "lag_seconds": round(lag_seconds, 3) if lag_seconds is not None else None,
        "missed_bars": missed_bars,
        "calendar_mode": expectation.get("calendar_mode"),
        "reason": reason,
        "reason_zh": _REASON_ZH.get(reason, ""),
        "checked_at_utc": now.isoformat(),
    }