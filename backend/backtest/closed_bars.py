"""兼容垫片：闭合 K 线唯一实现已迁到 `data_gateway.closed_bars`（S2-C）。

S1-B / S1-E 时这段逻辑放在 `backtest/` 下，只有回测面统一。S2-C 把同一份实现移到
`data_gateway`，让图表/概览/研究/诊断/交易辅助与回测共用；这里只做 re-export，
保持 `from backtest.closed_bars import select_closed_bars` 的既有调用方不变。
"""

from __future__ import annotations

from data_gateway.closed_bars import (  # noqa: F401
    DAILY_PLUS_INTERVALS,
    INTRADAY_CALENDAR_JUDGEMENT_SUPPORTED,
    REGULAR_SESSIONS,
    annotate_closed_flags,
    freshness_for_bars,
    period_end_weekday,
    select_closed_bars,
    session_alignment_issues,
)

__all__ = [
    "DAILY_PLUS_INTERVALS",
    "INTRADAY_CALENDAR_JUDGEMENT_SUPPORTED",
    "REGULAR_SESSIONS",
    "annotate_closed_flags",
    "freshness_for_bars",
    "period_end_weekday",
    "select_closed_bars",
    "session_alignment_issues",
]
