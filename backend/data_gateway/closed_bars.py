"""闭合 K 线、交易时段与新鲜度的统一口径（S1-B → S2-C）。

这是全站唯一的“哪根 K 线算已收盘”实现：回测、组合、研究、图表、概览、诊断与交易辅助
都从这里取，不再各写一套。数据准入（`data_gateway.series_admission`）也复用本模块的
交易时段判定。

口径：

- 显式 `closed` / `is_closed` 标记优先：`False` 剔除、`True` 保留。
- 日线（`1d`）：无标记时按**该交易日**的交易所收盘时间判定；已收盘才保留，并补写
  `closed=True / is_closed=True`，下游不再二次猜测。
- 周线 / 月线（`1wk` / `1mo`）：bar 的 `date` 是 gateway 重采样后**组内最后一根日线**的
  日期（未走完的周/月也如此），因此不能用“当日收盘”判定。本模块按**周期最后工作日**的
  收盘时间判定：周线取该 ISO 周的周五，月线取该月最后一个工作日；该日收盘前，本周/本月
  的 bar 一律视为未收盘（节假日会保守地多等一个交易日，不会提前放行）。
- 分钟/小时/4h：日期字符串无法判断时段是否结束。这里保留 gateway 的既有语义——只剔除
  显式 `closed=False` 的 K 线；交易时段错位（盘后/午休/零量）由 `session_alignment_issues`
  单独判定并交给数据准入隔离，不会静默进入正式信号。
- 新鲜度：`freshness_for_bars` 直接复用 `data_gateway.freshness.assess_bar_freshness`
  （按交易所日历判断“最后应存在的已收盘 bar”），不另写日历规则。

调用约定：`closed_bars_only=False` 的调用方**不要**调用 `select_closed_bars`（盘中研究需要
未收盘 K 线时显式传 False）；本函数只在“只要已收盘”时使用一次，不要在多层重复调用。
"""

from __future__ import annotations

import calendar
import logging
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from data_gateway.freshness import assess_bar_freshness
from data_gateway.gateway import _is_bar_closed_for_market
from services.market_calendar import (
    MARKET_TZ,
    _session_bounds_utc,
    is_trading_day,
    market_for_symbol_market,
)

logger = logging.getLogger(__name__)

_WEEKLY_INTERVALS = frozenset({"1wk", "wk", "week"})
_MONTHLY_INTERVALS = frozenset({"1mo", "mo", "month"})
_DAILY_INTERVALS = frozenset({"1d", "d", "day"})
_INTRADAY_INTERVALS = frozenset({"1m", "5m", "15m", "30m", "60m", "1h", "4h", "240m"})

#: 可按“交易日/周期结束日 + 交易所收盘时间”判断闭合的周期。
DAILY_PLUS_INTERVALS = _DAILY_INTERVALS | _WEEKLY_INTERVALS | _MONTHLY_INTERVALS

#: 分钟/小时/4h 不做时段推断（显式登记风险，见模块文档）。
INTRADAY_CALENDAR_JUDGEMENT_SUPPORTED = False

#: 各市场常规交易时段（本地时间，午休拆成两段）。加密 24×7，不在此表。
REGULAR_SESSIONS: Dict[str, Tuple[Tuple[time, time], ...]] = {
    "US": ((time(9, 30), time(16, 0)),),
    "HK": ((time(9, 30), time(12, 0)), (time(13, 0), time(16, 0))),
    "CN": ((time(9, 30), time(11, 30)), (time(13, 0), time(15, 0))),
}


def _bar_closed_flag(bar: Dict[str, Any]) -> Optional[bool]:
    """Return the explicit closure flag of a bar, or None when the provider did not mark it."""
    if "closed" in bar and bar["closed"] is not None:
        return bool(bar["closed"])
    if "is_closed" in bar and bar["is_closed"] is not None:
        return bool(bar["is_closed"])
    return None


def _resolve_market(symbol: Optional[str], market: Optional[str]) -> Optional[str]:
    if market:
        return market
    if not symbol:
        return None
    try:
        from data_gateway.symbols import resolve_symbol_identity

        return resolve_symbol_identity(symbol)["market"]
    except Exception:  # pragma: no cover - unknown/custom symbol -> gateway default market
        return None


def _last_weekday(day: date) -> date:
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day


def period_end_weekday(day: date, interval: str) -> date:
    """Last weekday of the bar's period (Friday for weekly, month-end weekday for monthly)."""
    iv = str(interval or "1d").strip().lower()
    if iv in _WEEKLY_INTERVALS:
        return _last_weekday(day + timedelta(days=(4 - day.weekday())))
    if iv in _MONTHLY_INTERVALS:
        last_day = date(day.year, day.month, calendar.monthrange(day.year, day.month)[1])
        return _last_weekday(last_day)
    return day


def _closure_reference_date(bar_date_str: str, interval: str) -> str:
    """Date whose exchange close decides whether this bar is complete."""
    iv = str(interval or "1d").strip().lower()
    if iv not in _WEEKLY_INTERVALS and iv not in _MONTHLY_INTERVALS:  # pragma: no cover
        return bar_date_str
    try:
        parsed = date.fromisoformat(str(bar_date_str)[:10])
    except Exception:  # unparseable label: let the gateway predicate decide (keeps the bar)
        return bar_date_str
    return period_end_weekday(parsed, iv).isoformat()


def select_closed_bars(
    bars: Optional[Sequence[Dict[str, Any]]],
    *,
    symbol: Optional[str] = None,
    market: Optional[str] = None,
    interval: str = "1d",
    now_utc: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Return only bars whose trading session (or weekly/monthly period) has completed."""
    raw = [dict(b) for b in (bars or ()) if isinstance(b, dict)]
    if not raw:
        return []
    iv = str(interval or "1d").strip().lower()
    if iv not in DAILY_PLUS_INTERVALS:
        # Intraday sessions cannot be judged from a date string alone; mirror the
        # gateway contract: only provider-marked unclosed bars are removed.
        return [b for b in raw if _bar_closed_flag(b) is not False]

    resolved_market = _resolve_market(symbol, market)
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)

    kept: List[Dict[str, Any]] = []
    for bar in raw:
        flag = _bar_closed_flag(bar)
        if flag is not None:
            if flag:
                kept.append(bar)
            continue
        bar_date = str(bar.get("date") or bar.get("label") or bar.get("time") or "")
        reference_date = _closure_reference_date(bar_date, iv)
        if _is_bar_closed_for_market(reference_date, resolved_market, now):
            kept.append({**bar, "closed": True, "is_closed": True})
    return kept


def annotate_closed_flags(
    bars: Optional[Sequence[Dict[str, Any]]],
    *,
    symbol: Optional[str] = None,
    market: Optional[str] = None,
    interval: str = "1d",
    now_utc: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Stamp every bar with an explicit ``closed`` boolean without dropping any bar.

    Used by display/chart paths that must keep the forming bar visible but disclose it.
    """
    raw = [dict(b) for b in (bars or ()) if isinstance(b, dict)]
    if not raw:
        return []
    resolved_market = _resolve_market(symbol, market)
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    iv = str(interval or "1d").strip().lower()
    out: List[Dict[str, Any]] = []
    for bar in raw:
        flag = _bar_closed_flag(bar)
        if flag is None:
            if iv in DAILY_PLUS_INTERVALS:
                reference = _closure_reference_date(
                    str(bar.get("date") or bar.get("label") or bar.get("time") or ""), iv
                )
                flag = bool(_is_bar_closed_for_market(reference, resolved_market, now))
            else:
                # Intraday provider bars carry their own flag; unknown means "not provably closed".
                flag = False
        out.append({**bar, "closed": bool(flag), "is_closed": bool(flag)})
    return out


def _bar_local_start(bar: Dict[str, Any], tz: ZoneInfo) -> Optional[datetime]:
    raw = bar.get("bar_start_utc") or bar.get("datetime") or bar.get("time")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool) and raw > 0:
        try:
            return datetime.fromtimestamp(float(raw), tz=timezone.utc).astimezone(tz)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(raw or bar.get("date") or bar.get("label") or "").strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        label = str(bar.get("date") or bar.get("label") or "").strip()
        try:
            parsed = datetime.fromisoformat(label.replace("Z", "+00:00"))
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed.astimezone(tz)


def _interval_minutes(interval: str) -> int:
    iv = str(interval or "1d").strip().lower()
    return {
        "1m": 1,
        "5m": 5,
        "15m": 15,
        "30m": 30,
        "60m": 60,
        "1h": 60,
        "4h": 240,
        "240m": 240,
    }.get(iv, 60)


def session_alignment_issues(
    bars: Optional[Sequence[Dict[str, Any]]],
    *,
    symbol: Optional[str] = None,
    market: Optional[str] = None,
    interval: str = "1h",
) -> List[Dict[str, Any]]:
    """Return bar-level session problems for intraday equity series.

    Codes: ``POST_CLOSE_BAR`` / ``PRE_OPEN_BAR`` / ``LUNCH_BAR`` / ``SPANS_LUNCH`` /
    ``ZERO_VOLUME_BAR`` / ``FLAT_PRICE_BAR``.  Crypto is exempt from session windows.
    """
    raw = [dict(b) for b in (bars or ()) if isinstance(b, dict)]
    iv = str(interval or "1h").strip().lower()
    if not raw or iv not in _INTRADAY_INTERVALS:
        return []
    mkt = market_for_symbol_market(str(_resolve_market(symbol, market) or "us_equity"))
    if mkt == "CRYPTO":
        return []
    default_sessions = REGULAR_SESSIONS.get(mkt)
    if not default_sessions:
        return []
    tz_name = next(
        (str(b.get("exchange_timezone")) for b in raw if b.get("exchange_timezone")),
        MARKET_TZ.get(mkt, "UTC"),
    )
    try:
        tz = ZoneInfo(tz_name)
    except ZoneInfoNotFoundError:  # pragma: no cover - defensive
        tz = ZoneInfo(MARKET_TZ.get(mkt, "UTC"))
    ex_tz = ZoneInfo(MARKET_TZ.get(mkt, "UTC"))
    step = timedelta(minutes=_interval_minutes(iv))
    day_sessions_cache: Dict[date, Tuple[Tuple[time, time], ...]] = {}
    issues: List[Dict[str, Any]] = []
    for bar in raw:
        start = _bar_local_start(bar, tz)
        if start is None:
            continue
        start_ex = start.astimezone(ex_tz)
        bar_day = start_ex.date()
        if bar_day not in day_sessions_cache:
            ok_day, cal_mode = is_trading_day(mkt, bar_day)
            if not ok_day:
                day_sessions_cache[bar_day] = ()
            else:
                o_u, bs_u, be_u, c_u, _ec, _bm = _session_bounds_utc(
                    mkt, bar_day, trading_day_result=(ok_day, cal_mode)
                )
                if o_u is not None and c_u is not None:
                    o_l = o_u.astimezone(ex_tz).time().replace(second=0, microsecond=0)
                    c_l = c_u.astimezone(ex_tz).time().replace(second=0, microsecond=0)
                    if bs_u is not None and be_u is not None and o_u < bs_u < be_u < c_u:
                        day_sessions_cache[bar_day] = (
                            (o_l, bs_u.astimezone(ex_tz).time().replace(second=0, microsecond=0)),
                            (be_u.astimezone(ex_tz).time().replace(second=0, microsecond=0), c_l),
                        )
                    else:
                        day_sessions_cache[bar_day] = ((o_l, c_l),)
                else:
                    day_sessions_cache[bar_day] = default_sessions
        sessions = day_sessions_cache[bar_day]
        label = str(bar.get("date") or bar.get("label") or bar.get("bar_start_utc") or "")
        local_t = start_ex.timetz().replace(tzinfo=None)
        end_t = (start_ex + step).timetz().replace(tzinfo=None)
        if not sessions:
            issues.append(
                {"label": label, "code": "NON_TRADING_DAY_BAR", "start_local": start_ex.strftime("%Y-%m-%d %H:%M")}
            )
            continue
        lunch_gap = (sessions[0][1], sessions[1][0]) if len(sessions) == 2 else None
        session = next((s for s in sessions if s[0] <= local_t < s[1]), None)
        if session is not None:
            if lunch_gap is not None and session[1] == lunch_gap[0] and end_t > lunch_gap[0]:
                issues.append(
                    {"label": label, "code": "SPANS_LUNCH", "start_local": start_ex.strftime("%Y-%m-%d %H:%M")}
                )
        else:
            in_lunch = lunch_gap is not None and lunch_gap[0] <= local_t < lunch_gap[1]
            code = "LUNCH_BAR" if in_lunch else ("POST_CLOSE_BAR" if local_t >= sessions[-1][1] else "PRE_OPEN_BAR")
            issues.append(
                {"label": label, "code": code, "start_local": start_ex.strftime("%Y-%m-%d %H:%M")}
            )
        vol = bar.get("volume")
        try:
            if vol is not None and float(vol) == 0.0 and mkt in ("US", "HK", "CN"):
                issues.append(
                    {"label": label, "code": "ZERO_VOLUME_BAR", "start_local": start.strftime("%Y-%m-%d %H:%M")}
                )
        except (TypeError, ValueError):
            pass
        o, h, l, c = (bar.get(k) for k in ("open", "high", "low", "close"))
        try:
            if all(x is not None for x in (o, h, l, c)) and float(o) == float(h) == float(l) == float(c):
                issues.append(
                    {"label": label, "code": "FLAT_PRICE_BAR", "start_local": start.strftime("%Y-%m-%d %H:%M")}
                )
        except (TypeError, ValueError):
            pass
    return issues


def freshness_for_bars(
    bars: Optional[Sequence[Dict[str, Any]]],
    *,
    symbol: Optional[str] = None,
    market: Optional[str] = None,
    interval: str = "1d",
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Calendar-based freshness (expected last closed bar vs actual last bar)."""
    resolved = _resolve_market(symbol, market)
    return assess_bar_freshness(
        list(bars or []),
        market=resolved or "us_equity",
        interval=interval,
        now_utc=now_utc,
    )
