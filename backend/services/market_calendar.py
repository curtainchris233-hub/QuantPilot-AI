"""Multi-market trading calendar (A-share / HK / US / Crypto) with honest degradation.

Backed by ``exchange_calendars`` (Apache-2.0) for XSHG / XHKG / XNYS sessions,
holidays and early closes. When the library is missing or the requested date
falls outside its bundled holiday table (e.g. XSHG beyond its last published
year), we degrade to a weekday rule and report ``calendar_mode="weekday_fallback"``
so callers can disclose it instead of silently trusting a guessed calendar.

Crypto spot markets trade 24/7 and always report ``calendar_mode="24x7"``.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, time as dtime, timedelta, timezone
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

BJT = ZoneInfo("Asia/Shanghai")

MARKETS: Tuple[str, ...] = ("CN", "HK", "US", "CRYPTO")
MARKET_LABEL_ZH: Dict[str, str] = {"CN": "A股", "HK": "港股", "US": "美股", "CRYPTO": "加密资产"}
MARKET_EXCHANGE_CODE: Dict[str, str] = {"CN": "XSHG", "HK": "XHKG", "US": "XNYS"}
MARKET_TZ: Dict[str, str] = {
    "CN": "Asia/Shanghai",
    "HK": "Asia/Hong_Kong",
    "US": "America/New_York",
    "CRYPTO": "UTC",
}
# Regular local close times used only by the weekday fallback.
_FALLBACK_CLOSE: Dict[str, dtime] = {"CN": dtime(15, 0), "HK": dtime(16, 0), "US": dtime(16, 0)}

CALENDAR_MODE_EXCHANGE = "exchange_calendars"
CALENDAR_MODE_FALLBACK = "weekday_fallback"
CALENDAR_MODE_24X7 = "24x7"

# A market's latest completed session counts as "fresh" for a daily report only if it
# closed within this window; otherwise the report must not repackage stale quotes.
FRESH_SESSION_WINDOW = timedelta(hours=24)


def normalize_market(raw: str) -> str:
    m = str(raw or "").strip().upper()
    aliases = {
        "A_SHARE": "CN",
        "ASHARE": "CN",
        "A": "CN",
        "CHINA": "CN",
        "HK_EQUITY": "HK",
        "HKEX": "HK",
        "US_EQUITY": "US",
        "USA": "US",
        "CRYPTO_SPOT": "CRYPTO",
        "CEX": "CRYPTO",
    }
    m = aliases.get(m, m)
    if m not in MARKETS:
        raise ValueError(f"Unsupported market: {raw!r}")
    return m


def market_for_symbol_market(symbol_market: str) -> str:
    """Map ``resolve_symbol_identity()['market']`` values onto calendar market codes."""
    return {
        "a_share": "CN",
        "hk_equity": "HK",
        "us_equity": "US",
        "crypto": "CRYPTO",
    }.get(str(symbol_market or "").lower(), "US")


@lru_cache(maxsize=8)
def _get_exchange_calendar(code: str):
    try:
        import exchange_calendars as xcals  # type: ignore

        return xcals.get_calendar(code)
    except Exception as exc:  # noqa: BLE001
        logger.warning("exchange_calendars unavailable for %s: %s", code, type(exc).__name__)
        return None


def _extra_holidays(market: str) -> set:
    """Optional operator overrides: runtime_config ``market_holidays`` {"CN": ["2027-01-01", ...]}."""
    try:
        from runtime_config import get_runtime_config

        raw = (get_runtime_config() or {}).get("market_holidays") or {}
        vals = raw.get(market) or []
        return {str(v)[:10] for v in vals if v}
    except Exception:  # noqa: BLE001
        return set()


def _calendar_covers(cal, d: date) -> bool:
    try:
        first = cal.first_session.date()
        last = cal.last_session.date()
        return first <= d <= last
    except Exception:  # noqa: BLE001
        return False


def is_trading_day(market: str, d: date) -> Tuple[bool, str]:
    """Return ``(is_session, calendar_mode)`` for a market-local calendar date."""
    mkt = normalize_market(market)
    if mkt == "CRYPTO":
        return True, CALENDAR_MODE_24X7
    if d.isoformat() in _extra_holidays(mkt):
        return False, CALENDAR_MODE_EXCHANGE
    cal = _get_exchange_calendar(MARKET_EXCHANGE_CODE[mkt])
    if cal is not None and _calendar_covers(cal, d):
        try:
            return bool(cal.is_session(d.isoformat())), CALENDAR_MODE_EXCHANGE
        except Exception:  # noqa: BLE001
            pass
    return d.weekday() < 5, CALENDAR_MODE_FALLBACK


def session_close_utc(market: str, d: date) -> Optional[datetime]:
    """UTC close timestamp for a session date (handles early closes when calendar available)."""
    mkt = normalize_market(market)
    if mkt == "CRYPTO":
        return None
    cal = _get_exchange_calendar(MARKET_EXCHANGE_CODE[mkt])
    if cal is not None and _calendar_covers(cal, d):
        try:
            if cal.is_session(d.isoformat()):
                close = cal.session_close(d.isoformat())
                return close.to_pydatetime().astimezone(timezone.utc)
        except Exception:  # noqa: BLE001
            pass
    tz = ZoneInfo(MARKET_TZ[mkt])
    return datetime.combine(d, _FALLBACK_CLOSE[mkt], tzinfo=tz).astimezone(timezone.utc)


def previous_session(market: str, d: date, inclusive: bool = True, max_lookback: int = 20) -> Optional[date]:
    cur = d if inclusive else d - timedelta(days=1)
    for _ in range(max_lookback):
        ok, _mode = is_trading_day(market, cur)
        if ok:
            return cur
        cur -= timedelta(days=1)
    return None


def next_session(market: str, d: date, inclusive: bool = False, max_lookahead: int = 20) -> Optional[date]:
    cur = d if inclusive else d + timedelta(days=1)
    for _ in range(max_lookahead):
        ok, _mode = is_trading_day(market, cur)
        if ok:
            return cur
        cur += timedelta(days=1)
    return None


def bjt_today(now_utc: Optional[datetime] = None) -> date:
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(BJT).date()


def _closure_reason_zh(market: str, d: date) -> str:
    if d.weekday() >= 5:
        return "周末休市"
    return "法定节假日休市"


def market_session_context(market: str, now_utc: Optional[datetime] = None) -> Dict[str, Any]:
    """Describe the latest completed session and whether it is fresh for a daily report.

    ``fresh=True`` means the market produced a new completed session within the last
    24 hours, so the report may show its closing quotes. Otherwise the report must say
    the market was closed and must not repackage the older session's numbers.
    """
    mkt = normalize_market(market)
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)

    if mkt == "CRYPTO":
        return {
            "market": mkt,
            "label_zh": MARKET_LABEL_ZH[mkt],
            "timezone": MARKET_TZ[mkt],
            "calendar_mode": CALENDAR_MODE_24X7,
            "fresh": True,
            "last_session": now.date().isoformat(),
            "last_close_utc": None,
            "today_local": now.date().isoformat(),
            "today_is_session": True,
            "next_session": now.date().isoformat(),
            "status_zh": "7×24 小时交易，持续监控",
            "closure_reason_zh": None,
        }

    tz = ZoneInfo(MARKET_TZ[mkt])
    local_now = now.astimezone(tz)
    local_today = local_now.date()
    today_ok, mode_today = is_trading_day(mkt, local_today)

    # Latest *completed* session: today if already past close, else the previous session.
    last_completed: Optional[date] = None
    last_close: Optional[datetime] = None
    if today_ok:
        close_today = session_close_utc(mkt, local_today)
        if close_today is not None and now >= close_today:
            last_completed, last_close = local_today, close_today
    if last_completed is None:
        last_completed = previous_session(mkt, local_today, inclusive=False)
        last_close = session_close_utc(mkt, last_completed) if last_completed else None

    modes = {mode_today}
    if last_completed is not None:
        modes.add(is_trading_day(mkt, last_completed)[1])
    calendar_mode = CALENDAR_MODE_FALLBACK if CALENDAR_MODE_FALLBACK in modes else CALENDAR_MODE_EXCHANGE

    fresh = bool(last_close is not None and (now - last_close) <= FRESH_SESSION_WINDOW)
    nxt = local_today if (today_ok and (last_completed != local_today)) else next_session(mkt, local_today)

    if fresh:
        status_zh = f"最近交易日 {last_completed.isoformat()} 已收盘，展示该交易日收盘数据"
        closure = None
    else:
        # Identify the most recent closed calendar day to explain why there is no fresh session.
        probe = local_today - timedelta(days=1)
        closure = _closure_reason_zh(mkt, probe)
        last_str = last_completed.isoformat() if last_completed else "未知"
        status_zh = f"过去 24 小时无新收盘（{closure}），最近交易日 {last_str}，不重复展示旧行情"

    return {
        "market": mkt,
        "label_zh": MARKET_LABEL_ZH[mkt],
        "timezone": MARKET_TZ[mkt],
        "calendar_mode": calendar_mode,
        "fresh": fresh,
        "last_session": last_completed.isoformat() if last_completed else None,
        "last_close_utc": last_close.isoformat() if last_close else None,
        "today_local": local_today.isoformat(),
        "today_is_session": bool(today_ok),
        "next_session": nxt.isoformat() if nxt else None,
        "status_zh": status_zh,
        "closure_reason_zh": closure,
    }


def upcoming_closures(market: str, start: date, days: int = 7) -> List[Dict[str, Any]]:
    """Weekday closures (holidays) for the next ``days`` calendar days (market-local dates)."""
    mkt = normalize_market(market)
    if mkt == "CRYPTO":
        return []
    out: List[Dict[str, Any]] = []
    for i in range(days):
        d = start + timedelta(days=i)
        if d.weekday() >= 5:
            continue
        ok, mode = is_trading_day(mkt, d)
        if not ok:
            out.append({"market": mkt, "date": d.isoformat(), "label_zh": MARKET_LABEL_ZH[mkt], "calendar_mode": mode})
    return out


def quote_is_current_for_session(quote: Dict[str, Any], session_ctx: Dict[str, Any]) -> bool:
    """True when a quote timestamp is not older than the latest completed session date."""
    if session_ctx.get("market") == "CRYPTO":
        ts = _parse_ts(quote.get("updated_at") or quote.get("as_of"))
        return ts is not None and (datetime.now(timezone.utc) - ts) <= timedelta(hours=2)
    last = session_ctx.get("last_session")
    ts = _parse_ts(quote.get("updated_at") or quote.get("as_of"))
    if not last or ts is None:
        return False
    tz = ZoneInfo(MARKET_TZ.get(session_ctx.get("market") or "US", "UTC"))
    return ts.astimezone(tz).date().isoformat() >= last


def _parse_ts(raw: Any) -> Optional[datetime]:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    try:
        s = str(raw).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:  # noqa: BLE001
        return None
