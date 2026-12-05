import pytest
from datetime import date, timedelta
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
    start = date(2025, 1, 2)
    for i in range(70):
        p = base + i * 0.8
        bars.append({
            "date": (start + timedelta(days=i)).isoformat(),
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


@pytest.mark.parametrize(
    ("mutator", "expected_code"),
    [
        (lambda bars: bars[10].update(high=99.0, low=98.0), "OHLC_HIGH_INVALID"),
        (lambda bars: bars[10].update(low=111.0), "OHLC_LOW_INVALID"),
        (lambda bars: bars[10].update(volume=-1.0), "NEGATIVE_VOLUME"),
        (lambda bars: bars[10].update(close=float("nan")), "INVALID_OHLCV_NUMBER"),
        (lambda bars: bars.__setitem__(11, dict(bars[10])), "DUPLICATE_TIMESTAMP"),
    ],
)
def test_backtest_gate_rejects_invalid_bar_and_keeps_reason(mutator, expected_code):
    bars = []
    start = date(2025, 1, 2)
    for i in range(60):
        p = 100.0 + i
        bars.append(
            {
                "date": (start + timedelta(days=i)).isoformat(),
                "open": p,
                "high": p + 1.0,
                "low": p - 1.0,
                "close": p + 0.5,
                "volume": 1_000.0,
            }
        )
    mutator(bars)

    result = BacktestGate.validate("AAPL", bars, 100_000.0, "ma_trend_cross")

    assert result.passed is False
    assert expected_code in result.reason
    assert expected_code in result.plan_summary["rejection_codes"]
