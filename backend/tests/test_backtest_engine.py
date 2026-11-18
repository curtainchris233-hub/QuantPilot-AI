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

def test_backtest_engine_run():
    # 60 synthetic bars
    bars = []
    base = 100.0
    for i in range(70):
        p = base + i * 0.8
        bars.append({
            "date": f"2026-01-{(i%28)+1:02d}",
            "open": p - 0.2,
            "high": p + 1.0,
            "low": p - 0.5,
            "close": p,
            "volume": 1000000
        })
    res = BacktestEngine.run_backtest("SYNTH", bars, strategy_id="ma_trend_cross", initial_capital=50000.0)
    assert res["success"]
    assert "metrics" in res
    assert "equity_curve" in res
    assert len(res["equity_curve"]) == 70
