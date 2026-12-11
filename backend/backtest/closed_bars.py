"""回测闭合 K 线口径的唯一实现（S1-B / S1-E 修复轮）。

同一份行情，网页同步 `/api/backtest/run`、后台任务 `/api/jobs`、参数网格、组合/停泊、
策略验证、云端复算、影子盘与自动交易必须算出同一批 K 线。此前各入口各写一套过滤
（有的按标记、有的“丢最后一根”），导致同一 payload 的 `total_return_pct` 在 22.50 与
24.45 之间摇摆。

本模块只做一件事：**判断哪根 K 线已经收盘**。日历谓词复用
`data_gateway.gateway._is_bar_closed_for_market`（与评级 `scoring.fusion.filter_closed_bars`
同一个真源），不再有第二套判定。

口径：

- 显式 `closed` / `is_closed` 标记优先：`False` 剔除、`True` 保留。
- 日线（`1d`）：无标记时按**该交易日**的交易所收盘时间判定；已收盘才保留，并补写
  `closed=True / is_closed=True`，下游不再二次猜测。
- 周线 / 月线（`1wk` / `1mo`）：bar 的 `date` 是 gateway 重采样后**组内最后一根日线**的
  日期（未走完的周/月也如此），因此不能用“当日收盘”判定。本模块改按**周期最后工作日**
  的收盘时间判定：周线取该 ISO 周的周五，月线取该月最后一个工作日；该日收盘前，本周/本月
  的 bar 一律视为未收盘（节假日会保守地多等一个交易日，不会提前放行）。
- 分钟/小时/4h：日期字符串无法判断时段是否结束。这里保留 gateway 的既有语义——只剔除
  显式 `closed=False` 的 K 线。**已知风险（S1-E-F9）**：若某个 intraday provider 不给
  `closed` 标记，本函数无法判断形成中的 bar，会保留它；已知 OKX/Binance/Yahoo 的 intraday
  数据都带标记，且当前所有策略只支持 `1d/4h/60m` 回测，故暂按“保留并在文档登记风险”处理，
  未实现 intraday 的时间段推断。

调用约定：`closed_bars_only=False` 的调用方**不要**调用本函数（盘中研究需要未收盘 K 线时
显式传 False），本函数只在“只要已收盘”时使用一次，不要在多层重复调用。
"""

from __future__ import annotations

import calendar
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from data_gateway.gateway import _is_bar_closed_for_market

logger = logging.getLogger(__name__)

_WEEKLY_INTERVALS = frozenset({"1wk", "wk", "week"})
_MONTHLY_INTERVALS = frozenset({"1mo", "mo", "month"})
_DAILY_INTERVALS = frozenset({"1d", "d", "day"})

#: 可按“交易日/周期结束日 + 交易所收盘时间”判断闭合的周期。
DAILY_PLUS_INTERVALS = _DAILY_INTERVALS | _WEEKLY_INTERVALS | _MONTHLY_INTERVALS

#: 分钟/小时/4h 不做时段推断（见模块文档的已知风险），仅认 provider 标记。
INTRADAY_CALENDAR_JUDGEMENT_SUPPORTED = False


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
    if iv not in _WEEKLY_INTERVALS and iv not in _MONTHLY_INTERVALS:
        return bar_date_str
    try:
        parsed = date.fromisoformat(str(bar_date_str)[:10])
    except Exception:  # unparseable label: let the gateway predicate decide (keeps the bar)
        return bar_date_str
    return period_end_weekday(parsed, iv).isoformat()


def select_closed_bars(
    bars: Optional[List[Dict[str, Any]]],
    *,
    symbol: Optional[str] = None,
    market: Optional[str] = None,
    interval: str = "1d",
    now_utc: Optional[datetime] = None,
) -> List[Dict[str, Any]]:
    """Return only bars whose trading session (or weekly/monthly period) has completed.

    Unmarked daily bars are resolved by the exchange calendar and stamped with
    ``closed=True / is_closed=True`` so downstream code never re-guesses.
    """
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
