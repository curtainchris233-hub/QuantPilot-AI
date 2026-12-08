"""独立指标复算脚本的测试：数学要自洽，检查器要抓得住偏差。

- 纯函数：平盘 RSI=50、纯涨 RSI=100、恒定 TR 的 ATR=TR、平盘 MACD=0；
- 对齐 + 比较：给定一致的接口值必须全 PASS；故意写错一个指标必须 FAIL。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "verify_indicators_independent", _REPO_ROOT / "scripts" / "verify_indicators_independent.py"
)
assert _SPEC and _SPEC.loader
script = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(script)


def _bars(n: int = 40, start: float = 100.0, step: float = 0.5) -> list[dict]:
    bars = []
    price = start
    for index in range(n):
        close = price + index * step
        bars.append(
            {
                "date": f"2026-01-{index + 1:02d}",
                "open": close - 0.2,
                "high": close + 1.0,
                "low": close - 1.0,
                "close": close,
            }
        )
    return bars


def test_degenerate_rsi_is_honest():
    assert script.rsi_last([100.0] * 30, 14) == pytest.approx(50.0)
    assert script.rsi_last([100.0 + i for i in range(30)], 14) == pytest.approx(100.0)
    assert script.rsi_last([100.0 - i for i in range(30)], 14) == pytest.approx(0.0)


def test_constant_true_range_gives_that_atr():
    highs = [10.0] * 30
    lows = [8.0] * 30
    closes = [9.0] * 30
    assert script.atr_last(highs, lows, closes, 14) == pytest.approx(2.0)


def test_flat_series_macd_is_zero():
    macd = script.macd_last([50.0] * 60)
    assert macd["dif"] == pytest.approx(0.0)
    assert macd["dea"] == pytest.approx(0.0)
    assert macd["hist"] == pytest.approx(0.0)


def _score_for(bars: list[dict], *, tamper: str | None = None) -> dict:
    closes = [bar["close"] for bar in bars]
    highs = [bar["high"] for bar in bars]
    lows = [bar["low"] for bar in bars]
    macd = script.macd_last(closes)
    values = {
        "last_close": closes[-1],
        "bars_count": len(bars),
        "ma20": script.sma(closes, 20),
        "ma60": script.sma(closes, 60) or script.sma(closes, len(closes)),
        "rsi_14": script.rsi_last(closes, 14),
        "atr_14": script.atr_last(highs, lows, closes, 14),
        "macd_dif": macd["dif"],
        "macd_dea": macd["dea"],
        "macd_hist": macd["hist"],
    }
    if tamper:
        values[tamper] = (values[tamper] or 0.0) + 1.0
    return {"indicators_summary": values}


def test_matching_values_pass(monkeypatch):
    bars = _bars(80)
    score = _score_for(bars)
    monkeypatch.setattr(script, "_get", lambda url: score if "evaluate" in url else bars)
    checks = script.verify_symbol("TEST")
    assert checks and all(ok for _name, ok, _msg in checks), checks


def test_tampered_value_is_flagged(monkeypatch):
    bars = _bars(80)
    score = _score_for(bars, tamper="ma20")
    monkeypatch.setattr(script, "_get", lambda url: score if "evaluate" in url else bars)
    checks = script.verify_symbol("TEST")
    failed = {name for name, ok, _msg in checks if not ok}
    assert "ma20" in failed
    assert len(failed) == 1, checks
