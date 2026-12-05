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

QUOTE_FRESHNESS_FRESH = "FRESH"
QUOTE_FRESHNESS_STALE = "STALE"
QUOTE_FRESHNESS_EXPIRED = "EXPIRED"

# Only positively identified, usable quote states may enter coverage or paper
# simulation. Unknown/error labels must fail closed instead of inheriting
# freshness from a recent timestamp.
QUOTE_FRESHNESS_ALLOWED_QUALITY_STATUSES = frozenset(
    {"REALTIME", "DELAYED", "EOD"}
)
QUOTE_FUTURE_TOLERANCE_SECONDS = 300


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
    except Exception as exc:
        logger.warning("exchange_calendars unavailable for %s: %s", code, type(exc).__name__)
        return None


def _extra_holidays(market: str) -> set:
    """Optional operator overrides: runtime_config ``market_holidays`` {"CN": ["2027-01-01", ...]}."""
    try:
        from runtime_config import get_runtime_config

        raw = (get_runtime_config() or {}).get("market_holidays") or {}
        vals = raw.get(market) or []
        return {str(v)[:10] for v in vals if v}
    except Exception:
        return set()


def _calendar_covers(cal, d: date) -> bool:
    try:
        first = cal.first_session.date()
        last = cal.last_session.date()
        return first <= d <= last
    except Exception:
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
        except Exception:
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
        except Exception:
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


def assess_quote_freshness(
    market: str,
    updated_at: Any,
    *,
    now_utc: Optional[datetime] = None,
    quality_status: Optional[str] = None,
    max_intraday_age_seconds: Optional[int] = None,
) -> Dict[str, Any]:
    """Explain whether a quote may be used as a current B/D coverage input.

    During an unclosed equity session the quote must be no older than the
    existing monitor freshness limit (``MONITOR_MAX_STALE_SECONDS``, 15 minutes
    by default). After the regular close it must belong to the latest completed
    session. In every market a quote older than ``FRESH_SESSION_WINDOW`` (24h)
    is ``EXPIRED`` and cannot be used for B/D coverage or paper simulation.
    """
    mkt = normalize_market(market)
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)
    session = get_live_market_session(mkt, now_utc=now)
    phase = str(session.get("status") or "CLOSED").upper()
    current_session_not_closed = mkt == "CRYPTO" or phase in {
        "OPEN",
        "PRE_MARKET",
        "LUNCH_BREAK",
    }
    if max_intraday_age_seconds is None:
        try:
            from config import settings

            max_intraday_age_seconds = max(
                60,
                int(settings.MONITOR_MAX_STALE_SECONDS or 900),
            )
        except Exception:
            max_intraday_age_seconds = 900
    max_intraday_age = max(60, int(max_intraday_age_seconds))
    max_total_age = int(FRESH_SESSION_WINDOW.total_seconds())

    parsed = _parse_ts(updated_at)
    source_quality = str(quality_status or "").strip().upper()
    base: Dict[str, Any] = {
        "market": mkt,
        "evaluated_at": now.isoformat(),
        "updated_at": parsed.isoformat() if parsed is not None else None,
        "last_valid_at": parsed.isoformat() if parsed is not None else None,
        "age_seconds": None,
        "fresh": False,
        "status": QUOTE_FRESHNESS_STALE,
        "session_status": phase,
        "session_not_closed": current_session_not_closed,
        "last_completed_session": session.get("last_completed_session"),
        "max_age_seconds": max_intraday_age if current_session_not_closed else max_total_age,
        "reason_zh": "",
        "calendar_mode": session.get("calendar_mode"),
        "quality_status": source_quality or "UNKNOWN",
        "future_seconds": 0.0,
    }
    if parsed is None:
        base["reason_zh"] = "报价缺少可解析的时间戳，无法证明为最新有效报价。"
        return base

    parsed_utc = parsed.astimezone(timezone.utc)
    if source_quality not in QUOTE_FRESHNESS_ALLOWED_QUALITY_STATUSES:
        base["reason_zh"] = (
            "上游将报价标记为 STALE，不能作为当前有效报价。"
            if source_quality == "STALE"
            else f"报价质量状态 {source_quality or 'UNKNOWN'} 不在可接受白名单内。"
        )
        return base

    future_seconds = (parsed_utc - now).total_seconds()
    base["future_seconds"] = round(max(0.0, future_seconds), 1)
    if future_seconds > QUOTE_FUTURE_TOLERANCE_SECONDS:
        base["reason_zh"] = (
            f"报价时间比当前时间超前 {int(future_seconds)} 秒，"
            f"超过 {QUOTE_FUTURE_TOLERANCE_SECONDS} 秒时钟容差。"
        )
        return base

    age_seconds = max(0.0, (now - parsed_utc).total_seconds())
    base["age_seconds"] = round(age_seconds, 1)
    base["updated_at"] = parsed_utc.isoformat()
    base["last_valid_at"] = parsed_utc.isoformat()

    if age_seconds > max_total_age:
        base["status"] = QUOTE_FRESHNESS_EXPIRED
        base["max_age_seconds"] = max_total_age
        base["reason_zh"] = (
            f"报价已过去 {int(age_seconds)} 秒，超过 {max_total_age // 3600} 小时最大时龄。"
        )
        return base

    if current_session_not_closed:
        if age_seconds <= max_intraday_age:
            base["status"] = QUOTE_FRESHNESS_FRESH
            base["fresh"] = True
            base["reason_zh"] = (
                f"当前会话未收盘，报价距今 {int(age_seconds)} 秒，"
                f"处于 {max_intraday_age} 秒盘中新鲜度上限内。"
            )
        else:
            base["reason_zh"] = (
                f"当前会话未收盘，报价距今 {int(age_seconds)} 秒，"
                f"超过 {max_intraday_age} 秒盘中新鲜度上限。"
            )
        return base

    last_completed = str(session.get("last_completed_session") or "")
    tz = ZoneInfo(MARKET_TZ[mkt])
    quote_session_date = parsed_utc.astimezone(tz).date().isoformat()
    last_close = _parse_ts(session.get("session_close_utc"))
    if last_close is None and last_completed:
        try:
            last_close = session_close_utc(mkt, date.fromisoformat(last_completed))
        except ValueError:
            last_close = None
    latest_session_is_fresh = bool(
        last_close is not None
        and (now - last_close.astimezone(timezone.utc)) <= FRESH_SESSION_WINDOW
    )
    if (
        last_completed
        and quote_session_date >= last_completed
        and latest_session_is_fresh
    ):
        base["status"] = QUOTE_FRESHNESS_FRESH
        base["fresh"] = True
        base["max_age_seconds"] = max_total_age
        base["reason_zh"] = (
            f"当前会话已收盘，报价属于最近已收盘交易日 {last_completed}。"
        )
    else:
        base["status"] = QUOTE_FRESHNESS_STALE
        base["max_age_seconds"] = max_total_age
        base["reason_zh"] = (
            f"当前会话已收盘，但报价早于最近已收盘交易日 "
            f"{last_completed or '未知'}，不能计入当前覆盖。"
        )
    return base


def _parse_ts(raw: Any) -> Optional[datetime]:
    if raw is None:
        return None
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    try:
        s = str(raw).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(s)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None


_WORKBENCH_MARKET_KEY: Dict[str, str] = {
    "US": "us_equity",
    "HK": "hk_equity",
    "CN": "a_share",
    "CRYPTO": "crypto",
}
_WORKBENCH_LABEL_ZH: Dict[str, str] = {
    "US": "美股",
    "HK": "港股",
    "CN": "A 股",
    "CRYPTO": "加密资产",
}


def _session_bounds_utc(
    mkt: str,
    d: date,
) -> Tuple[Optional[datetime], Optional[datetime], Optional[datetime], Optional[datetime], bool, str]:
    """Return ``(open_utc, break_start_utc, break_end_utc, close_utc, is_early_close, mode)`` for session ``d``."""
    ok, mode = is_trading_day(mkt, d)
    if not ok or mkt == "CRYPTO":
        return None, None, None, None, False, mode

    tz = ZoneInfo(MARKET_TZ[mkt])
    open_utc: Optional[datetime] = None
    close_utc: Optional[datetime] = None
    break_start_utc: Optional[datetime] = None
    break_end_utc: Optional[datetime] = None

    cal = _get_exchange_calendar(MARKET_EXCHANGE_CODE[mkt])
    if cal is not None and _calendar_covers(cal, d):
        try:
            ds = d.isoformat()
            if cal.is_session(ds):
                open_utc = cal.session_open(ds).to_pydatetime().astimezone(timezone.utc)
                close_utc = cal.session_close(ds).to_pydatetime().astimezone(timezone.utc)
                try:
                    bs = cal.session_break_start(ds)
                    be = cal.session_break_end(ds)
                    if bs is not None and be is not None and str(bs) != "NaT" and str(be) != "NaT":
                        break_start_utc = bs.to_pydatetime().astimezone(timezone.utc)
                        break_end_utc = be.to_pydatetime().astimezone(timezone.utc)
                except Exception:
                    pass
        except Exception:
            open_utc = None
            close_utc = None

    if open_utc is None or close_utc is None:
        default_open = dtime(9, 30)
        default_close = _FALLBACK_CLOSE[mkt]
        open_utc = datetime.combine(d, default_open, tzinfo=tz).astimezone(timezone.utc)
        close_utc = datetime.combine(d, default_close, tzinfo=tz).astimezone(timezone.utc)
        mode = CALENDAR_MODE_FALLBACK

    close_local = close_utc.astimezone(tz)
    reg_close = _FALLBACK_CLOSE[mkt]
    is_early_close = (close_local.hour, close_local.minute) < (reg_close.hour, reg_close.minute)

    # Ensure standard midday lunch breaks for CN (11:30-13:00) and full-day HK (12:00-13:00)
    if mkt == "CN" and break_start_utc is None:
        bs_loc = datetime.combine(d, dtime(11, 30), tzinfo=tz).astimezone(timezone.utc)
        be_loc = datetime.combine(d, dtime(13, 0), tzinfo=tz).astimezone(timezone.utc)
        if open_utc < bs_loc < be_loc < close_utc:
            break_start_utc, break_end_utc = bs_loc, be_loc
    elif mkt == "HK" and break_start_utc is None and not is_early_close:
        bs_loc = datetime.combine(d, dtime(12, 0), tzinfo=tz).astimezone(timezone.utc)
        be_loc = datetime.combine(d, dtime(13, 0), tzinfo=tz).astimezone(timezone.utc)
        if open_utc < bs_loc < be_loc < close_utc:
            break_start_utc, break_end_utc = bs_loc, be_loc

    return open_utc, break_start_utc, break_end_utc, close_utc, is_early_close, mode


def _fmt_countdown_zh(seconds_left: float, prefix: str) -> str:
    mins = max(1, int((seconds_left + 59) // 60))
    if mins >= 60 * 24:
        days = mins // (60 * 24)
        rem_h = (mins % (60 * 24)) // 60
        return f"{prefix} {days}天{rem_h}h" if rem_h else f"{prefix} {days}天"
    if mins >= 60:
        h, m = divmod(mins, 60)
        return f"{prefix} {h}h {m:02d}m" if m else f"{prefix} {h}h"
    return f"{prefix} {mins}m"


def get_live_market_session(market: str, now_utc: Optional[datetime] = None) -> Dict[str, Any]:
    """Authoritative live trading session clock honoring holidays, early closes, DST, lunch breaks & 24/7 crypto."""
    mkt = normalize_market(market)
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)

    if mkt == "CRYPTO":
        return {
            "market": "crypto",
            "market_code": "CRYPTO",
            "label": "加密资产",
            "timezone": "UTC",
            "local_time": now.strftime("%H:%M"),
            "local_date": now.date().isoformat(),
            "status": "OPEN",
            "status_label": "7×24 连续交易",
            "countdown_label": "全年无休实时监控",
            "is_open": True,
            "is_holiday": False,
            "is_early_close": False,
            "regular_close_local": None,
            "session_open_utc": None,
            "break_start_utc": None,
            "break_end_utc": None,
            "session_close_utc": None,
            "next_transition_utc": None,
            "next_transition_kind": None,
            "last_completed_session": now.date().isoformat(),
            "calendar_mode": CALENDAR_MODE_24X7,
        }

    tz = ZoneInfo(MARKET_TZ[mkt])
    local = now.astimezone(tz)
    local_today = local.date()
    t_local = local.time()
    today_ok, cal_mode = is_trading_day(mkt, local_today)

    open_utc, bs_utc, be_utc, close_utc, is_early_close, bound_mode = _session_bounds_utc(mkt, local_today)
    if bound_mode == CALENDAR_MODE_FALLBACK:
        cal_mode = CALENDAR_MODE_FALLBACK

    close_local_str = close_utc.astimezone(tz).strftime("%H:%M") if close_utc else None
    is_holiday = bool(not today_ok and local_today.weekday() < 5)

    next_transition_utc: Optional[datetime] = None
    next_transition_kind: Optional[str] = None
    countdown_label = ""
    is_open = False

    if not today_ok or open_utc is None or close_utc is None:
        status = "CLOSED"
        status_label = "法定节假日休市" if is_holiday else "周末休市"
        nxt_d = next_session(mkt, local_today, inclusive=False)
        if nxt_d is not None:
            nxt_open, *_ = _session_bounds_utc(mkt, nxt_d)
            if nxt_open is not None:
                next_transition_utc = nxt_open
                next_transition_kind = "OPEN"
                countdown_label = _fmt_countdown_zh((nxt_open - now).total_seconds(), "距下轮开盘")
    else:
        # Today IS a scheduled trading day
        pre_start_local = dtime(4, 0) if mkt == "US" else (dtime(9, 0) if mkt == "HK" else dtime(9, 15))
        pre_start_utc = datetime.combine(local_today, pre_start_local, tzinfo=tz).astimezone(timezone.utc)

        if now < pre_start_utc:
            status = "CLOSED"
            status_label = "未开盘"
            next_transition_utc = open_utc
            next_transition_kind = "OPEN"
            countdown_label = _fmt_countdown_zh((open_utc - now).total_seconds(), "距开盘")
        elif pre_start_utc <= now < open_utc:
            status = "PRE_MARKET"
            status_label = "盘前交易" if mkt == "US" else ("开市前竞价" if mkt == "HK" else "集合竞价")
            next_transition_utc = open_utc
            next_transition_kind = "OPEN"
            countdown_label = _fmt_countdown_zh((open_utc - now).total_seconds(), "距常规开盘")
        elif bs_utc is not None and be_utc is not None and bs_utc <= now < be_utc:
            status = "LUNCH_BREAK"
            resume_str = be_utc.astimezone(tz).strftime("%H:%M")
            status_label = f"午间休市（{resume_str} 复盘）"
            next_transition_utc = be_utc
            next_transition_kind = "RESUME"
            countdown_label = _fmt_countdown_zh((be_utc - now).total_seconds(), "距午后开盘")
        elif open_utc <= now < close_utc:
            status = "OPEN"
            is_open = True
            if is_early_close and close_local_str:
                status_label = f"盘中交易（今日提前 {close_local_str} 收盘）"
            else:
                status_label = "盘中交易"
            if bs_utc is not None and now < bs_utc:
                next_transition_utc = bs_utc
                next_transition_kind = "LUNCH_BREAK"
                countdown_label = _fmt_countdown_zh((bs_utc - now).total_seconds(), "距午休")
            else:
                next_transition_utc = close_utc
                next_transition_kind = "CLOSE"
                countdown_label = _fmt_countdown_zh((close_utc - now).total_seconds(), "距收盘")
        else:
            # now >= close_utc on a trading day
            post_end_utc = close_utc + timedelta(hours=4) if mkt == "US" else close_utc
            if mkt == "US" and now < post_end_utc:
                status = "AFTER_HOURS"
                if is_early_close and close_local_str:
                    status_label = f"提前收盘 · 盘后时段（常规盘 {close_local_str} 已收盘）"
                else:
                    status_label = "盘后交易"
                next_transition_utc = post_end_utc
                next_transition_kind = "POST_CLOSE"
                countdown_label = _fmt_countdown_zh((post_end_utc - now).total_seconds(), "距盘后结束")
            else:
                status = "CLOSED"
                if is_early_close and close_local_str:
                    status_label = f"提前收盘已休市（{close_local_str}）"
                else:
                    status_label = "已收盘"
                nxt_d = next_session(mkt, local_today, inclusive=False)
                if nxt_d is not None:
                    nxt_open, *_ = _session_bounds_utc(mkt, nxt_d)
                    if nxt_open is not None:
                        next_transition_utc = nxt_open
                        next_transition_kind = "OPEN"
                        countdown_label = _fmt_countdown_zh((nxt_open - now).total_seconds(), "距下轮开盘")

    last_comp = local_today if (today_ok and close_utc is not None and now >= close_utc) else previous_session(mkt, local_today, inclusive=False)

    return {
        "market": _WORKBENCH_MARKET_KEY[mkt],
        "market_code": mkt,
        "label": _WORKBENCH_LABEL_ZH[mkt],
        "timezone": MARKET_TZ[mkt],
        "local_time": local.strftime("%H:%M"),
        "local_date": local_today.isoformat(),
        "status": status,
        "status_label": status_label,
        "countdown_label": countdown_label,
        "is_open": is_open,
        "is_holiday": is_holiday,
        "is_early_close": is_early_close,
        "regular_close_local": close_local_str,
        "session_open_utc": open_utc.isoformat() if open_utc else None,
        "break_start_utc": bs_utc.isoformat() if bs_utc else None,
        "break_end_utc": be_utc.isoformat() if be_utc else None,
        "session_close_utc": close_utc.isoformat() if close_utc else None,
        "next_transition_utc": next_transition_utc.isoformat() if next_transition_utc else None,
        "next_transition_kind": next_transition_kind,
        "last_completed_session": last_comp.isoformat() if last_comp else None,
        "calendar_mode": cal_mode,
    }


def get_all_live_market_sessions(now_utc: Optional[datetime] = None) -> List[Dict[str, Any]]:
    """Return authoritative live session states for US, CN, HK, and 24/7 Crypto."""
    return [get_live_market_session(m, now_utc=now_utc) for m in ("US", "CN", "HK", "CRYPTO")]

