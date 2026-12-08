"""Phase 0/1：行情数据质量闸门与回测入口的 fail-closed 行为。"""

from __future__ import annotations

import datetime as dt
import math

import pytest

from backtest.engine import BacktestEngine
from quant_core.quality import validate_bars


def _bars(n: int = 120, start: float = 100.0) -> list[dict]:
    out = []
    d = dt.date(2025, 1, 2)
    px = start
    while len(out) < n:
        if d.weekday() < 5:
            o = px * 1.001
            c = px * 1.004
            out.append(
                {
                    "date": d.isoformat(),
                    "open": round(o, 4),
                    "high": round(max(o, c) * 1.005, 4),
                    "low": round(min(o, c) * 0.995, 4),
                    "close": round(c, 4),
                    "volume": 5_000_000.0,
                }
            )
            px = c
        d += dt.timedelta(days=1)
    return out


def test_clean_bars_pass_without_warnings():
    report = validate_bars(_bars())
    assert report.usable and not report.errors
    assert report.stats["duplicate_timestamps"] == 0
    assert report.stats["out_of_order"] == 0


def test_duplicate_and_unsorted_timestamps_are_errors():
    bars = _bars(30)
    bars.append(dict(bars[5]))
    dup = validate_bars(bars)
    assert not dup.usable
    assert any(e.code == "DUPLICATE_TIMESTAMP" for e in dup.errors)

    reversed_bars = list(reversed(_bars(30)))
    unsorted = validate_bars(reversed_bars)
    assert not unsorted.usable
    assert any(e.code == "OUT_OF_ORDER" for e in unsorted.errors)


def test_invalid_prices_are_errors_and_ohlc_contradiction_is_warning():
    bars = _bars(20)
    bars[3]["close"] = float("nan")
    bars[4]["open"] = -1.0
    bars[5]["high"] = bars[5]["low"] * 0.5  # high < low
    report = validate_bars(bars)
    assert not report.usable
    codes = {e.code for e in report.errors}
    assert "NON_FINITE_PRICE" in codes
    assert "NON_POSITIVE_PRICE" in codes
    assert any(w.code == "OHLC_INCONSISTENT" for w in report.warnings)


def test_unclosed_bar_rejected_only_when_required():
    bars = _bars(10)
    bars[-1]["closed"] = False
    assert validate_bars(bars).usable
    strict = validate_bars(bars, require_closed=True)
    assert not strict.usable
    assert any(e.code == "UNCLOSED_BAR" for e in strict.errors)


def test_stale_data_is_flagged_with_injected_clock():
    bars = _bars(10)
    now = dt.datetime(2025, 6, 1, tzinfo=dt.timezone.utc)
    report = validate_bars(bars, max_staleness_days=30, now=now)
    assert report.usable
    assert any(w.code == "STALE_DATA" for w in report.warnings)
    assert report.stats["stale_days"] and report.stats["stale_days"] > 30


def test_zero_volume_ratio_warning():
    bars = _bars(20)
    for b in bars[:8]:
        b["volume"] = 0.0
    report = validate_bars(bars)
    assert report.usable
    assert any(w.code == "HIGH_ZERO_VOLUME" for w in report.warnings)


def test_backtest_rejects_dirty_bars_fail_closed():
    dirty = _bars(80)
    dirty.append(dict(dirty[10]))  # duplicate timestamp
    res = BacktestEngine.run_backtest("NVDA", dirty, strategy_id="ma_trend_cross")
    assert res["success"] is False
    assert res["metrics"] is None
    assert res["gate_error"]["passed"] is False
    assert "数据" in res["gate_error"]["reason"]
    assert res["gate_error"]["data_quality"]["errors"]


def test_backtest_reports_data_quality_on_success():
    res = BacktestEngine.run_backtest("NVDA", _bars(120), strategy_id="ma_trend_cross")
    assert res["success"] is True, res.get("gate_error")
    assert "data_quality" in res
    assert res["data_quality"]["ok"] is True
    assert res["data_quality"]["stats"]["bars"] > 0
