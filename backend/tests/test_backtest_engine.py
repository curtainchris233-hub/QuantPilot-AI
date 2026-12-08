import datetime as dt

import pytest
from backtest.gate import BacktestGate
from backtest.engine import BacktestEngine


def test_backtest_gate_rejects_empty_bars():
    res = BacktestGate.validate("TEST", [], 100000.0, "ma_trend_cross")
    assert not res.passed
    assert "未拉取到" in res.reason


def test_backtest_gate_rejects_insufficient_bars():
    short_bars = [{"open": 10, "high": 11, "low": 9, "close": 10, "volume": 100} for _ in range(10)]
    res = BacktestGate.validate("TEST", short_bars, 100000.0, "ma_trend_cross")
    assert not res.passed
    assert "样本量不足" in res.reason


def _synthetic_bars(n: int = 70) -> list[dict]:
    """70 bars on real business days: unique, chronological, valid OHLC.

    The data quality gate rejects duplicate/unsorted timestamps, so fixtures must be
    valid market data rather than repeated calendar days.
    """
    bars: list[dict] = []
    base = 100.0
    day = dt.date(2026, 1, 5)
    for i in range(n):
        while day.weekday() >= 5:
            day += dt.timedelta(days=1)
        p = base + i * 0.8
        bars.append(
            {
                "date": day.isoformat(),
                "open": p - 0.2,
                "high": p + 1.0,
                "low": p - 0.5,
                "close": p,
                "volume": 1_000_000,
            }
        )
        day += dt.timedelta(days=1)
    return bars


def test_backtest_engine_run():
    bars = _synthetic_bars(70)
    res = BacktestEngine.run_backtest("SYNTH", bars, strategy_id="ma_trend_cross", initial_capital=50000.0)
    assert res["success"], res.get("gate_error")
    assert "metrics" in res
    assert "equity_curve" in res
    assert len(res["equity_curve"]) == 70
