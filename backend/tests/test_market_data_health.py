"""行情新鲜度体检：源在线 ≠ 数据是新的。

- 纯函数汇总：全新鲜 / 某市场落后 / 某市场缺失三种状态；
- 人话描述必须点名市场、标的、实际最新日与应到日；
- 数据库读取层必须真的读到基准标的（本地库有 SPY/2800.HK/000300.SH/BTC-USDT）。
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

import database
from services.market_data_health import (
    BENCHMARKS,
    BENCHMARK_SYMBOLS,
    describe_staleness,
    load_market_data_health,
    summarize_market_data_health,
)


def _bars(day: str, count: int = 5, source: str = "test") -> list[dict]:
    return [
        {
            "date": day,
            "open": 100.0 + index,
            "high": 101.0 + index,
            "low": 99.0 + index,
            "close": 100.5 + index,
            "volume": 1000.0,
            "source": source,
        }
        for index in range(count)
    ]


def _fresh_map() -> dict:
    """按各市场当地收盘时间给出"已收盘的最新一根"。

    now = 2026-12-10 12:00 UTC：美股 07:00（盘前，应到 12-09）；
    港股/A 股 20:00（已收盘，应到 12-10）；加密 UTC 应到 12-09。
    """
    day_by_symbol = {
        "SPY": "2026-12-09",
        "NVDA": "2026-12-09",
        "2800.HK": "2026-12-10",
        "0700.HK": "2026-12-10",
        "000300.SH": "2026-12-10",
        "600519.SH": "2026-12-10",
        "BTC-USDT": "2026-12-09",
    }
    return {symbol: _bars(day_by_symbol.get(symbol, "2026-12-09")) for symbol in BENCHMARK_SYMBOLS}


NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def test_all_markets_fresh():
    summary = summarize_market_data_health(_fresh_map(), now_utc=NOW)
    assert summary["ok"] is True
    assert summary["stale_markets"] == []
    assert summary["missing_markets"] == []
    for market in BENCHMARKS:
        assert summary["markets"][market]["status"] == "OK"


def test_stale_market_is_flagged_with_the_exact_lag():
    bars = _fresh_map()
    bars["SPY"] = _bars("2026-12-05")  # 落后 2 个交易日
    summary = summarize_market_data_health(bars, now_utc=NOW)
    assert summary["ok"] is False
    assert summary["stale_markets"] == ["us_equity"]
    us = summary["markets"]["us_equity"]
    assert us["status"] == "STALE"
    spy = next(item for item in us["symbols"] if item["symbol"] == "SPY")
    assert spy["is_stale"] is True
    assert spy["actual_latest"] == "2026-12-05"
    assert spy["expected_latest"] == "2026-12-09"
    assert spy["missed_bars"] and spy["missed_bars"] >= 2
    text = describe_staleness(summary)
    assert "美股" in text and "SPY" in text and "2026-12-05" in text and "2026-12-09" in text


def test_missing_market_is_not_reported_as_fresh():
    bars = _fresh_map()
    bars.pop("BTC-USDT")
    summary = summarize_market_data_health(bars, now_utc=NOW)
    assert summary["ok"] is False
    assert summary["missing_markets"] == ["crypto"]
    assert summary["markets"]["crypto"]["status"] == "MISSING"


def test_database_loader_reads_the_benchmarks():
    database.init_db()
    summary = load_market_data_health()
    assert set(summary["markets"]) == set(BENCHMARKS)
    for market, entry in summary["markets"].items():
        assert entry["symbols"], market
        for item in entry["symbols"]:
            assert item["symbol"] in BENCHMARK_SYMBOLS
            assert item["expected_latest"] is not None
    assert summary["ok"] in (True, False)


def test_health_prefetch_contains_bar_freshness():
    from api.settings import _prefetch_health_db_snapshot

    prefetched = _prefetch_health_db_snapshot("local_research")
    health = prefetched.get("market_data_health")
    assert isinstance(health, dict)
    assert "markets" in health
    assert set(health["markets"]) == set(BENCHMARKS)
