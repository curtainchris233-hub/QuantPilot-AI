"""QP-034: market data, volume units, adjustment boundaries and 4h quality."""

from __future__ import annotations

import csv
import importlib.util
import sqlite3
import sys
from datetime import date, datetime, timedelta, timezone
import io
from pathlib import Path
from zoneinfo import ZoneInfo

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backtest.gate import BacktestGate
from data_gateway.bar_validation import (
    aggregate_60m_bars_to_4h_result,
    validate_bar_series,
)
from data_gateway.providers import fetch_tencent_bars, fetch_tencent_rt_quote
from data_gateway.symbols import resolve_symbol_identity
from data_gateway.volume_units import tencent_volume_unit
from engine.portfolio_backtester import prepare_portfolio_data
from models.market_manifest import ParquetSnapshotManifest
from services.market_calendar import get_live_market_session
from storage.local_market_store import LocalMarketStore

ROOT = Path(__file__).resolve().parents[2]
QUALITY_SPEC = importlib.util.spec_from_file_location(
    "qp034_quality_audit",
    ROOT / "scripts" / "qp034_quality_audit.py",
)
assert QUALITY_SPEC and QUALITY_SPEC.loader
quality_audit = importlib.util.module_from_spec(QUALITY_SPEC)
sys.modules[QUALITY_SPEC.name] = quality_audit
QUALITY_SPEC.loader.exec_module(quality_audit)


def _daily_bars(count: int = 60, start: date = date(2025, 1, 2)) -> list[dict]:
    rows: list[dict] = []
    for index in range(count):
        price = 100.0 + index
        rows.append(
            {
                "date": (start + timedelta(days=index)).isoformat(),
                "open": price,
                "high": price + 1.0,
                "low": price - 1.0,
                "close": price + 0.5,
                "volume": 1_000.0 + index,
            }
        )
    return rows


def _hourly_bar(local_dt: datetime, index: int = 0) -> dict:
    price = 100.0 + index
    raw_volume = 10.0 + index
    return {
        "time": int(local_dt.timestamp()),
        "label": local_dt.strftime("%Y-%m-%d %H:%M"),
        "date": local_dt.strftime("%Y-%m-%d %H:%M"),
        "open": price,
        "high": price + 1.5,
        "low": price - 0.5,
        "close": price + 1.0,
        "volume": raw_volume * 100.0,
        "raw_volume": raw_volume,
        "volume_unit": "share",
        "volume_unit_raw": "lot",
        "volume_multiplier": 100.0,
        "volume_semantics": "traded_shares",
        "closed": True,
    }


def _attach_time_contract(
    bar: dict,
    *,
    start: datetime,
    end: datetime,
    available: datetime | None = None,
) -> dict:
    available = available or end
    bar["bar_start_utc"] = start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    bar["bar_end_utc"] = end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    bar["available_at_utc"] = available.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return bar


class _FakeResponse:
    def __init__(self, *, payload=None, text: str = "", status_code: int = 200) -> None:
        self._payload = payload
        self.text = text
        self.status_code = status_code

    def json(self):
        return self._payload


def _tencent_quote_text(code: str, *, price: float, open_price: float, high: float, low: float, raw_volume: str) -> str:
    parts = [""] * 88
    parts[0] = "1"
    parts[1] = "Fixture"
    parts[2] = code[-6:]
    parts[3] = str(price)
    parts[4] = str(price)
    parts[5] = str(open_price)
    parts[6] = raw_volume
    parts[30] = "20261204161453"
    parts[33] = str(high)
    parts[34] = str(low)
    parts[39] = "20.0"
    parts[45] = "1000.0"
    parts[46] = "2.0"
    return f'v_{code}="' + "~".join(parts) + '"'


@pytest.mark.parametrize(
    ("symbol", "raw_unit", "normalized_unit", "multiplier"),
    [
        ("600519.SH", "lot", "share", 100.0),
        ("510300.SH", "lot", "share", 100.0),
        ("688981.SH", "share", "share", 1.0),
        ("000001.SH", "lot", "share", 100.0),
        ("0700.HK", "share", "share", 1.0),
        ("BTC-USDT", "base_unit", "base_unit", 1.0),
    ],
)
def test_volume_unit_contract(symbol, raw_unit, normalized_unit, multiplier):
    unit = tencent_volume_unit(resolve_symbol_identity(symbol))
    assert unit.raw_unit == raw_unit
    assert unit.normalized_unit == normalized_unit
    assert unit.multiplier == multiplier


@pytest.mark.parametrize(
    ("symbol", "raw_volume", "expected_volume", "expected_unit"),
    [
        ("600519.SH", "100.0", 10_000.0, "share"),
        ("510300.SH", "200.0", 20_000.0, "share"),
        ("688981.SH", "30_000.0", 30_000.0, "share"),
        ("000001.SH", "427_722_257.0", 42_772_225_700.0, "share"),
        ("0700.HK", "40_000.0", 40_000.0, "share"),
    ],
)
def test_tencent_kline_volume_normalization(monkeypatch, symbol, raw_volume, expected_volume, expected_unit):
    import data_gateway.providers as providers_mod

    ident = resolve_symbol_identity(symbol)
    code = ident["tencent"]
    payload = {
        "data": {
            code: {
                "qfqday": [
                    ["2025-01-02", "10.0", "10.5", "10.8", "9.8", raw_volume],
                ]
            }
        }
    }
    monkeypatch.setattr(
        providers_mod.requests,
        "get",
        lambda *args, **kwargs: _FakeResponse(payload=payload),
    )

    result = fetch_tencent_bars(ident, count=1)

    assert result.bars[0]["volume"] == expected_volume
    assert result.bars[0]["raw_volume"] == float(raw_volume)
    assert result.bars[0]["volume_unit"] == expected_unit
    assert result.meta["volume_unit"]["normalized_volume"] == expected_volume


def test_tencent_60m_volume_is_normalized_before_4h_aggregation():
    from data_gateway.upstream_adapters import parse_a_60m_bars_payload

    payload = {
        "data": {
            "sh600519": {
                "m60": [
                    ["202612040930", "10.0", "10.2", "10.3", "9.9", "1000"],
                    ["202612041030", "10.2", "10.4", "10.5", "10.1", "1100"],
                    ["202612041130", "10.4", "10.3", "10.6", "10.2", "1200"],
                    ["202612041400", "10.3", "10.5", "10.7", "10.2", "1300"],
                ]
            }
        }
    }

    parsed = parse_a_60m_bars_payload(
        payload,
        ident=resolve_symbol_identity("600519.SH"),
        now_utc=datetime(2026, 12, 4, 8, 0, tzinfo=timezone.utc),
    )

    assert len(parsed["bars"]) == 4
    assert [bar["volume"] for bar in parsed["bars"]] == [
        100_000.0,
        110_000.0,
        120_000.0,
        130_000.0,
    ]
    assert parsed["bars"][0]["raw_volume"] == 1_000.0
    assert parsed["bars"][0]["volume_unit"] == "share"
    assert parsed["bars"][0]["volume_unit_raw"] == "lot"
    assert parsed["bars"][0]["volume_multiplier"] == 100.0


def test_okx_60m_candles_carry_volume_units_into_4h(monkeypatch):
    import data_gateway.providers as providers_mod

    start = datetime(2026, 12, 3, tzinfo=timezone.utc)
    rows = []
    for index in range(4):
        ts_ms = int((start + timedelta(hours=index)).timestamp() * 1000)
        price = 100.0 + index
        rows.append(
            [
                str(ts_ms),
                str(price),
                str(price + 1.0),
                str(price - 0.5),
                str(price + 0.5),
                str(10.0 + index),
                "0",
                "0",
                "1",
            ]
        )
    monkeypatch.setattr(
        providers_mod.requests,
        "get",
        lambda *args, **kwargs: _FakeResponse(payload={"data": rows}),
    )

    result = providers_mod.fetch_okx_public_bars(
        resolve_symbol_identity("BTC-USDT"),
        interval="4h",
        limit=4,
    )

    assert len(result.bars) == 1
    aggregate = result.bars[0]
    assert aggregate["raw_volume"] == pytest.approx(46.0)
    assert aggregate["volume"] == pytest.approx(46.0)
    assert aggregate["volume_unit"] == "base_unit"
    assert aggregate["volume_unit_raw"] == "base_unit"
    assert aggregate["volume_multiplier"] == 1.0
    assert aggregate["volume_semantics"] == "base_asset_quantity"
    assert aggregate["bar_end_utc"] == "2026-12-03T04:00:00Z"


def test_binance_60m_klines_carry_volume_units_into_4h(monkeypatch):
    import data_gateway.providers as providers_mod

    start = datetime(2026, 12, 3, tzinfo=timezone.utc)
    rows = []
    for index in range(4):
        open_ms = int((start + timedelta(hours=index)).timestamp() * 1000)
        close_ms = open_ms + 3_600_000 - 1
        price = 100.0 + index
        rows.append(
            [
                open_ms,
                str(price),
                str(price + 1.0),
                str(price - 0.5),
                str(price + 0.5),
                str(10.0 + index),
                close_ms,
            ]
        )
    monkeypatch.setattr(
        providers_mod.requests,
        "get",
        lambda *args, **kwargs: _FakeResponse(payload=rows),
    )

    result = providers_mod.fetch_binance_public_bars(
        resolve_symbol_identity("BTC-USDT"),
        interval="4h",
        limit=4,
    )

    assert len(result.bars) == 1
    aggregate = result.bars[0]
    assert aggregate["raw_volume"] == pytest.approx(46.0)
    assert aggregate["volume"] == pytest.approx(46.0)
    assert aggregate["volume_unit"] == "base_unit"
    assert aggregate["volume_unit_raw"] == "base_unit"
    assert aggregate["volume_multiplier"] == 1.0
    assert aggregate["volume_semantics"] == "base_asset_quantity"
    assert aggregate["bar_end_utc"] == "2026-12-03T04:00:00Z"


def test_tencent_star_quote_is_not_multiplied_by_100(monkeypatch):
    import data_gateway.providers as providers_mod

    ident = resolve_symbol_identity("688981.SH")
    text = _tencent_quote_text(
        ident["tencent"],
        price=129.25,
        open_price=132.5,
        high=132.51,
        low=127.01,
        raw_volume="58_225_089".replace("_", ""),
    )
    monkeypatch.setattr(
        providers_mod.requests,
        "get",
        lambda *args, **kwargs: _FakeResponse(text=text),
    )

    quote = fetch_tencent_rt_quote(ident)

    assert quote["volume"] == 58_225_089.0
    assert quote["raw_volume"] == 58_225_089.0
    assert quote["volume_unit_raw"] == "share"
    assert quote["volume_multiplier"] == 1.0


def test_backtest_rejects_every_invalid_ohlcv_class_with_reason():
    cases = {
        "OHLC_HIGH_INVALID": {"high": 99.0, "low": 98.0},
        "OHLC_LOW_INVALID": {"low": 112.7},
        "NEGATIVE_VOLUME": {"volume": -1.0},
        "INVALID_OHLCV_NUMBER": {"close": float("nan")},
    }
    for expected_code, patch in cases.items():
        bars = _daily_bars()
        bars[12].update(patch)
        result = BacktestGate.validate("AAPL", bars, 100_000.0, "ma_trend_cross")
        assert result.passed is False
        assert expected_code in result.reason
        assert expected_code in result.plan_summary["rejection_codes"]

    duplicate = _daily_bars()
    duplicate[13] = dict(duplicate[12])
    result = BacktestGate.validate("AAPL", duplicate, 100_000.0, "ma_trend_cross")
    assert result.passed is False
    assert "DUPLICATE_TIMESTAMP" in result.reason


def test_local_store_and_portfolio_normalizer_never_repair_invalid_bars(tmp_path: Path):
    store = LocalMarketStore(explicit_root=tmp_path)
    good = _daily_bars(2)[0]
    impossible_high = {**good, "date": "2025-01-03", "high": 99.0}
    negative_volume = {**good, "date": "2025-01-06", "volume": -1.0}
    _, enriched = store.enrich_bars(
        [good, impossible_high, negative_volume],
        symbol="AAPL",
        interval="1d",
        source_id="yahoo_v8",
        adjustment="raw",
    )
    assert [row["date"] for row in enriched] == ["2025-01-02"]
    assert enriched[0]["high"] == good["high"]

    benchmark = _daily_bars()
    portfolio_rows = _daily_bars()
    portfolio_rows[20]["high"] = 1.0
    portfolio_rows[20]["low"] = 0.5
    prepared = prepare_portfolio_data(
        {"AAPL": portfolio_rows},
        benchmark_symbol="QQQ",
        benchmark_bars=benchmark,
        min_bars_per_symbol=20,
    )
    assert "AAPL" in prepared.skipped_symbols
    assert prepared.skipped_reasons["AAPL"]["code"] == "INVALID_BAR_SERIES_REJECTED"
    assert "OHLC_HIGH_INVALID" in prepared.skipped_reasons["AAPL"]["bar_validation"]["rejection_codes"]


def test_four_hour_market_policies_and_mixed_daily_rejection():
    us_tz = ZoneInfo("America/New_York")
    us_start = datetime(2026, 12, 3, 9, 30, tzinfo=us_tz)
    us_bars = [_hourly_bar(us_start + timedelta(hours=i), i) for i in range(7)]
    us = aggregate_60m_bars_to_4h_result(
        us_bars,
        "America/New_York",
        market="us_equity",
        now_utc=datetime(2026, 12, 3, 16, 0, tzinfo=us_tz),
    )
    assert us.status == "OK" and len(us.bars) == 2
    assert us.bars[0]["bars_count"] == 4
    assert us.bars[0]["source_span_minutes"] == 240
    assert us.bars[1]["bars_count"] == 3
    assert us.bars[1]["source_span_minutes"] == 150
    assert us.bars[1]["partial_source_bars"] == 1
    at_close_plus_15 = aggregate_60m_bars_to_4h_result(
        us_bars,
        "America/New_York",
        market="us_equity",
        now_utc=datetime(2026, 12, 3, 16, 15, tzinfo=us_tz),
    )
    assert at_close_plus_15.status == "OK"
    assert len(at_close_plus_15.bars) == 2
    before_close = aggregate_60m_bars_to_4h_result(
        us_bars,
        "America/New_York",
        market="us_equity",
        now_utc=datetime(2026, 12, 3, 15, 59, tzinfo=us_tz),
    )
    assert before_close.status == "PARTIAL"
    assert len(before_close.bars) == 1

    sh_tz = ZoneInfo("Asia/Shanghai")
    a_close_labeled = [
        _hourly_bar(datetime(2026, 12, 3, 10, 30, tzinfo=sh_tz), 0),
        _hourly_bar(datetime(2026, 12, 3, 11, 30, tzinfo=sh_tz), 1),
        _hourly_bar(datetime(2026, 12, 3, 14, 0, tzinfo=sh_tz), 2),
        _hourly_bar(datetime(2026, 12, 3, 15, 0, tzinfo=sh_tz), 3),
    ]
    a_share = aggregate_60m_bars_to_4h_result(
        a_close_labeled,
        "Asia/Shanghai",
        market="a_share",
        now_utc=datetime(2026, 12, 3, 16, 15, tzinfo=sh_tz),
    )
    assert a_share.status == "OK" and a_share.bars[0]["bars_count"] == 4
    assert a_share.bars[0]["bar_start_utc"] == "2026-12-03T01:30:00Z"
    assert a_share.bars[0]["bar_end_utc"] == "2026-12-03T07:00:00Z"
    assert a_share.bars[0]["available_at_utc"] == "2026-12-03T07:00:00Z"

    a_start_labeled = [
        _hourly_bar(datetime(2026, 12, 3, 9, 30, tzinfo=sh_tz), 0),
        _hourly_bar(datetime(2026, 12, 3, 10, 30, tzinfo=sh_tz), 1),
        _hourly_bar(datetime(2026, 12, 3, 13, 0, tzinfo=sh_tz), 2),
        _hourly_bar(datetime(2026, 12, 3, 14, 0, tzinfo=sh_tz), 3),
    ]
    before_a_share_close = aggregate_60m_bars_to_4h_result(
        a_start_labeled,
        "Asia/Shanghai",
        market="a_share",
        now_utc=datetime(2026, 12, 3, 14, 59, 59, tzinfo=sh_tz),
    )
    assert before_a_share_close.bars == []
    assert any(item["code"] == "BAR_NOT_CLOSED" for item in before_a_share_close.skipped)

    explicitly_open = [dict(bar) for bar in a_close_labeled]
    for bar in explicitly_open:
        bar.pop("closed", None)
        bar["is_closed"] = False
    omitted_open = aggregate_60m_bars_to_4h_result(
        explicitly_open,
        "Asia/Shanghai",
        market="a_share",
        now_utc=datetime(2026, 12, 3, 16, 15, tzinfo=sh_tz),
        require_closed=True,
    )
    assert omitted_open.bars == []
    assert any(item["code"] == "BAR_NOT_CLOSED" for item in omitted_open.skipped)

    hk_tz = ZoneInfo("Asia/Hong_Kong")
    hk = aggregate_60m_bars_to_4h_result(
        [
            _hourly_bar(datetime(2026, 12, 3, 9, 30, tzinfo=hk_tz), 0),
            _hourly_bar(datetime(2026, 12, 3, 10, 30, tzinfo=hk_tz), 1),
            _hourly_bar(datetime(2026, 12, 3, 11, 30, tzinfo=hk_tz), 2),
            _hourly_bar(datetime(2026, 12, 3, 13, 30, tzinfo=hk_tz), 3),
        ],
        "Asia/Hong_Kong",
        market="hk_equity",
        now_utc=datetime(2026, 12, 3, 17, 0, tzinfo=hk_tz),
    )
    assert hk.status == "OK"
    assert len(hk.bars) == 1

    crypto_start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    crypto = aggregate_60m_bars_to_4h_result(
        [_hourly_bar(crypto_start + timedelta(hours=i), i) for i in range(4)],
        "UTC",
        market="crypto",
        now_utc=datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc),
    )
    assert crypto.status == "OK" and len(crypto.bars) == 1

    insufficient = aggregate_60m_bars_to_4h_result(
        [_hourly_bar(crypto_start + timedelta(hours=i), i) for i in range(3)],
        "UTC",
        market="crypto",
        now_utc=datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc),
    )
    assert insufficient.status == "UNSUPPORTED"
    assert insufficient.error_code == "UNSUPPORTED_4H_AGGREGATION"

    daily = [{"date": "2026-01-01", "open": 100, "high": 102, "low": 99, "close": 101, "volume": 10}]
    mixed = aggregate_60m_bars_to_4h_result(
        daily + [_hourly_bar(crypto_start + timedelta(hours=i), i) for i in range(4)],
        "UTC",
        market="crypto",
        now_utc=datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc),
    )
    assert mixed.status == "UNSUPPORTED"
    assert mixed.error_code == "MIXED_DAILY_AND_INTRADAY_BARS"
    assert mixed.bars == []


def test_local_store_preserves_true_a_share_4h_close_and_availability(monkeypatch, tmp_path: Path):
    store = _isolated_store(monkeypatch, tmp_path)
    sh_tz = ZoneInfo("Asia/Shanghai")
    bars = [
        _hourly_bar(datetime(2026, 12, 3, 9, 30, tzinfo=sh_tz), 0),
        _hourly_bar(datetime(2026, 12, 3, 10, 30, tzinfo=sh_tz), 1),
        _hourly_bar(datetime(2026, 12, 3, 13, 0, tzinfo=sh_tz), 2),
        _hourly_bar(datetime(2026, 12, 3, 14, 0, tzinfo=sh_tz), 3),
    ]
    aggregate = aggregate_60m_bars_to_4h_result(
        bars,
        "Asia/Shanghai",
        market="a_share",
        now_utc=datetime(2026, 12, 3, 15, 0, tzinfo=sh_tz),
    ).bars[0]

    _, enriched = store.enrich_bars(
        [aggregate],
        symbol="600519.SH",
        interval="4h",
        source_id="USER_IMPORTED",
        adjustment="raw",
    )

    assert enriched[0]["bar_start_utc"] == "2026-12-03T01:30:00Z"
    assert enriched[0]["bar_end_utc"] == "2026-12-03T07:00:00Z"
    assert enriched[0]["available_at_utc"] == "2026-12-03T07:00:00Z"
    assert enriched[0]["closed"] is True


def test_validate_4h_uses_explicit_end_for_us_final_partial_bucket():
    ny_tz = ZoneInfo("America/New_York")
    start = datetime(2026, 12, 3, 15, 30, tzinfo=ny_tz)
    end = datetime(2026, 12, 3, 16, 0, tzinfo=ny_tz)
    bar = _attach_time_contract(_hourly_bar(start), start=start, end=end)

    result = validate_bar_series(
        [bar],
        interval="4h",
        market="us_equity",
        timezone_name="America/New_York",
        now_utc=end,
        require_closed=True,
    )

    assert result.ok
    assert result.valid_bars[0]["bar_end_utc"] == "2026-12-03T21:00:00Z"


def test_yahoo_us_final_partial_bar_gets_true_1600_end():
    from data_gateway.providers import _parse_yahoo_v8_intraday_payload

    ny_tz = ZoneInfo("America/New_York")
    start = datetime(2026, 12, 3, 15, 30, tzinfo=ny_tz)
    payload = {
        "chart": {
            "result": [{
                "timestamp": [int(start.timestamp())],
                "indicators": {
                    "quote": [{
                        "open": [100.0],
                        "high": [101.0],
                        "low": [99.0],
                        "close": [100.5],
                        "volume": [1000.0],
                    }],
                },
            }],
        },
    }

    bars, _ = _parse_yahoo_v8_intraday_payload(
        payload,
        "America/New_York",
        3600,
        "us_equity",
    )

    assert bars[0]["bar_start_utc"] == "2026-12-03T20:30:00Z"
    assert bars[0]["bar_end_utc"] == "2026-12-03T21:00:00Z"
    assert bars[0]["available_at_utc"] == "2026-12-03T21:00:00Z"


def test_a_share_1500_close_label_is_available_at_1500_not_1600():
    from data_gateway.upstream_adapters import parse_a_60m_bars_payload

    payload = {
        "data": {
            "sh600519": {
                "m60": [
                    ["202612041030", "10.0", "10.2", "10.3", "9.9", "1000"],
                    ["202612041130", "10.2", "10.4", "10.5", "10.1", "1100"],
                    ["202612041400", "10.4", "10.3", "10.6", "10.2", "1200"],
                    ["202612041500", "10.3", "10.5", "10.7", "10.2", "1300"],
                ]
            }
        }
    }

    parsed = parse_a_60m_bars_payload(
        payload,
        ident=resolve_symbol_identity("600519.SH"),
        now_utc=datetime(2026, 12, 4, 7, 0, tzinfo=timezone.utc),
    )

    assert len(parsed["bars"]) == 4
    assert parsed["bars"][-1]["bar_start_utc"] == "2026-12-04T06:00:00Z"
    assert parsed["bars"][-1]["bar_end_utc"] == "2026-12-04T07:00:00Z"
    assert parsed["bars"][-1]["available_at_utc"] == "2026-12-04T07:00:00Z"


def test_aggregation_waits_for_latest_source_available_at():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    bars = []
    for index in range(4):
        bar_start = start + timedelta(hours=index)
        bar_end = bar_start + timedelta(hours=1)
        available = bar_end + (timedelta(minutes=10) if index == 3 else timedelta(0))
        bars.append(
            _attach_time_contract(
                _hourly_bar(bar_start, index),
                start=bar_start,
                end=bar_end,
                available=available,
            )
        )

    not_available = aggregate_60m_bars_to_4h_result(
        bars,
        "UTC",
        market="crypto",
        now_utc=start + timedelta(hours=4, minutes=5),
        require_closed=True,
    )
    available = aggregate_60m_bars_to_4h_result(
        bars,
        "UTC",
        market="crypto",
        now_utc=start + timedelta(hours=4, minutes=10),
        require_closed=True,
    )

    assert not_available.bars == []
    assert any(item["code"] == "BAR_NOT_AVAILABLE" for item in not_available.skipped)
    assert len(available.bars) == 1
    assert available.bars[0]["available_at_utc"] == "2026-01-01T04:10:00Z"


def test_local_store_cutoff_uses_available_at_not_bar_end(monkeypatch, tmp_path: Path):
    store = _isolated_store(monkeypatch, tmp_path)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = start + timedelta(hours=4)
    bar = _attach_time_contract(
        _hourly_bar(start),
        start=start,
        end=end,
        available=end + timedelta(minutes=15),
    )
    store.commit_snapshot(
        symbol="BTC-USDT",
        raw_bars=[bar],
        interval="4h",
        source_id="USER_IMPORTED",
        adjustment="raw",
    )

    before_available = store.query_snapshot(
        "BTC-USDT",
        interval="4h",
        source_id="USER_IMPORTED",
        cutoff_ts="2026-01-01T04:10:00Z",
        include_user_imported=True,
    )
    at_available = store.query_snapshot(
        "BTC-USDT",
        interval="4h",
        source_id="USER_IMPORTED",
        cutoff_ts="2026-01-01T04:15:00Z",
        include_user_imported=True,
    )

    assert before_available is not None and before_available["bars"] == []
    assert at_available is not None and len(at_available["bars"]) == 1


def test_local_store_available_at_correction_changes_snapshot_digest(monkeypatch, tmp_path: Path):
    store = _isolated_store(monkeypatch, tmp_path)
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = start + timedelta(hours=4)
    base = _attach_time_contract(
        _hourly_bar(start),
        start=start,
        end=end,
        available=end,
    )
    first = store.commit_snapshot(
        symbol="BTC-USDT",
        raw_bars=[base],
        interval="4h",
        source_id="USER_IMPORTED",
        adjustment="raw",
    )
    corrected = _attach_time_contract(
        dict(base),
        start=start,
        end=end,
        available=end + timedelta(minutes=15),
    )
    second = store.commit_snapshot(
        symbol="BTC-USDT",
        raw_bars=[corrected],
        interval="4h",
        source_id="USER_IMPORTED",
        adjustment="raw",
    )

    assert first["snapshot_sha256"] != second["snapshot_sha256"]
    snapshot = store.query_snapshot(
        "BTC-USDT",
        interval="4h",
        source_id="USER_IMPORTED",
        include_user_imported=True,
    )
    assert snapshot is not None
    assert snapshot["available_at_utc"] == "2026-01-01T04:15:00Z"


def test_local_store_rejects_4h_without_explicit_end(monkeypatch, tmp_path: Path):
    store = _isolated_store(monkeypatch, tmp_path)
    bar = _hourly_bar(datetime(2026, 1, 1, tzinfo=timezone.utc))

    _, enriched = store.enrich_bars(
        [bar],
        symbol="BTC-USDT",
        interval="4h",
        source_id="USER_IMPORTED",
        adjustment="raw",
    )

    assert enriched == []


@pytest.mark.parametrize(
    "mutate",
    [
        lambda bar: bar.pop("available_at_utc"),
        lambda bar: bar.update(bar_end_utc=bar["bar_start_utc"]),
        lambda bar: bar.update(available_at_utc="2026-01-01T03:59:59Z"),
        lambda bar: bar.update(bar_start_utc="2026-01-01T00:01:00Z"),
    ],
)
def test_bar_time_contract_rejects_partial_or_inconsistent_bounds(mutate):
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    end = start + timedelta(hours=4)
    bar = _attach_time_contract(_hourly_bar(start), start=start, end=end)
    mutate(bar)

    result = validate_bar_series(
        [bar],
        interval="4h",
        timezone_name="UTC",
        now_utc=end,
        require_closed=True,
    )

    assert result.valid_bars == []
    assert result.rejection_codes


def _volume_aware_hourly_bars(count: int = 4) -> list[dict]:
    crypto_start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    bars = [_hourly_bar(crypto_start + timedelta(hours=index), index) for index in range(count)]
    for index, bar in enumerate(bars):
        raw_volume = 100.0 + index
        bar["raw_volume"] = raw_volume
        bar["volume"] = raw_volume * 100.0
        bar["volume_unit"] = "share"
        bar["volume_unit_raw"] = "lot"
        bar["volume_multiplier"] = 100.0
        bar["volume_semantics"] = "traded_shares"
    return bars


def test_four_hour_aggregation_preserves_consistent_volume_units():
    bars = _volume_aware_hourly_bars()
    result = aggregate_60m_bars_to_4h_result(
        bars,
        "UTC",
        market="crypto",
        now_utc=datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc),
    )

    assert result.status == "OK"
    assert len(result.bars) == 1
    aggregate = result.bars[0]
    assert aggregate["raw_volume"] == pytest.approx(sum(bar["raw_volume"] for bar in bars))
    assert aggregate["volume"] == pytest.approx(sum(bar["volume"] for bar in bars))
    assert aggregate["volume_unit"] == "share"
    assert aggregate["volume_unit_raw"] == "lot"
    assert aggregate["volume_multiplier"] == 100.0
    assert aggregate["volume_semantics"] == "traded_shares"


@pytest.mark.parametrize(
    ("mutate", "expected_code"),
    [
        (lambda bars: bars[2].update(volume_unit="lot"), "VOLUME_UNIT_MISMATCH"),
        (lambda bars: bars[1].update(volume_unit_raw="share"), "VOLUME_UNIT_MISMATCH"),
        (lambda bars: bars[3].update(volume_multiplier=1.0), "VOLUME_UNIT_MISMATCH"),
        (lambda bars: bars[0].pop("volume_unit"), "VOLUME_UNIT_MISMATCH"),
        (lambda bars: bars[2].pop("raw_volume"), "VOLUME_UNIT_MISMATCH"),
    ],
)
def test_four_hour_aggregation_never_mixes_volume_units(mutate, expected_code):
    bars = _volume_aware_hourly_bars()
    mutate(bars)

    result = aggregate_60m_bars_to_4h_result(
        bars,
        "UTC",
        market="crypto",
        now_utc=datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc),
    )

    assert result.bars == []
    assert result.error_code == expected_code
    assert any(item["code"] == expected_code for item in result.skipped)


def test_four_hour_aggregation_rejects_volume_metadata_without_raw_value():
    bars = _volume_aware_hourly_bars()
    for bar in bars:
        bar.pop("raw_volume")

    result = aggregate_60m_bars_to_4h_result(
        bars,
        "UTC",
        market="crypto",
        now_utc=datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc),
    )

    assert result.bars == []
    assert result.error_code == "VOLUME_UNIT_MISMATCH"
    assert any(
        item["code"] == "VOLUME_UNIT_MISMATCH"
        for item in result.skipped
    )


def test_four_hour_aggregation_rejects_invalid_unit_conversion_semantics():
    bars = _volume_aware_hourly_bars()
    for bar in bars:
        bar["volume_unit_raw"] = "share"
        bar["volume_unit"] = "share"
        bar["volume_multiplier"] = 100.0

    result = aggregate_60m_bars_to_4h_result(
        bars,
        "UTC",
        market="crypto",
        now_utc=datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc),
    )

    assert result.bars == []
    assert result.error_code == "VOLUME_UNIT_MISMATCH"
    assert any(
        item["code"] == "VOLUME_UNIT_MISMATCH"
        for item in result.skipped
    )


def test_four_hour_aggregation_rejects_unlabelled_volume_ratio_change():
    bars = _volume_aware_hourly_bars()
    for bar in bars:
        for key in ("volume_unit", "volume_unit_raw", "volume_multiplier", "volume_semantics"):
            bar.pop(key, None)
    bars[2]["raw_volume"] = 500.0
    bars[2]["volume"] = 500.0

    result = aggregate_60m_bars_to_4h_result(
        bars,
        "UTC",
        market="crypto",
        now_utc=datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc),
    )

    assert result.bars == []
    assert result.error_code == "VOLUME_UNIT_METADATA_MISSING"
    assert any(
        item["code"] == "VOLUME_UNIT_METADATA_MISSING"
        for item in result.skipped
    )


def test_four_hour_aggregation_rejects_all_volume_metadata_missing():
    bars = _hourly_bar(
        datetime(2026, 1, 1, tzinfo=timezone.utc),
        0,
    )
    bars = [
        {**bars, "time": int(datetime(2026, 1, 1, hour, tzinfo=timezone.utc).timestamp())}
        for hour in range(4)
    ]
    for bar in bars:
        for key in (
            "raw_volume",
            "volume_unit",
            "volume_unit_raw",
            "volume_multiplier",
            "volume_semantics",
        ):
            bar.pop(key, None)

    result = aggregate_60m_bars_to_4h_result(
        bars,
        "UTC",
        market="crypto",
        now_utc=datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc),
    )

    assert result.bars == []
    assert result.error_code == "VOLUME_UNIT_METADATA_MISSING"
    assert any(
        item["code"] == "VOLUME_UNIT_METADATA_MISSING"
        for item in result.skipped
    )


def test_four_hour_aggregation_rejects_declared_multiplier_mismatch():
    bars = _volume_aware_hourly_bars()
    bars[2]["volume"] = bars[2]["raw_volume"]

    result = aggregate_60m_bars_to_4h_result(
        bars,
        "UTC",
        market="crypto",
        now_utc=datetime(2026, 1, 1, 5, 0, tzinfo=timezone.utc),
    )

    assert result.bars == []
    assert result.error_code == "VOLUME_UNIT_MISMATCH"


def test_daily_matrix_does_not_ignore_future_bar_rejection(
    tmp_path: Path,
    monkeypatch,
):
    db_path = tmp_path / "quality.db"
    symbols = [f"SYN{index:02d}" for index in range(40)]
    connection = sqlite3.connect(db_path)
    connection.execute(
        """
        CREATE TABLE historical_bars (
            symbol TEXT NOT NULL,
            date TEXT NOT NULL,
            open REAL NOT NULL,
            high REAL NOT NULL,
            low REAL NOT NULL,
            close REAL NOT NULL,
            volume REAL NOT NULL,
            source TEXT NOT NULL,
            adjustment_mode TEXT NOT NULL,
            market_tz TEXT NOT NULL,
            currency TEXT NOT NULL
        )
        """
    )
    for symbol in symbols:
        for day_index in range(20):
            row_date = (
                "2099-01-01"
                if symbol == symbols[0] and day_index == 19
                else (date(2025, 1, 1) + timedelta(days=day_index)).isoformat()
            )
            open_price = 100.0 + day_index
            connection.execute(
                """
                INSERT INTO historical_bars VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    symbol,
                    row_date,
                    open_price,
                    open_price + 1.0,
                    open_price - 1.0,
                    open_price + 0.5,
                    1_000.0 + day_index,
                    "yahoo_v8",
                    "raw",
                    "America/New_York",
                    "USD",
                ),
            )
    connection.commit()
    connection.close()
    monkeypatch.setattr(
        quality_audit,
        "SELECTED_SYMBOLS",
        {"us_equity": symbols},
    )

    daily = quality_audit.build_daily_matrix(db_path)

    assert daily["summary"]["target_days"] == 800
    assert daily["summary"]["ohlcv_shape_fail_rows"] == 1
    assert "FUTURE_BAR" in daily["summary"]["strict_validation_rejection_codes"]
    assert daily["summary"]["ohlcv_matrix_pass"] is False


def _isolated_store(monkeypatch, tmp_path: Path) -> LocalMarketStore:
    engine = create_engine("sqlite://")
    ParquetSnapshotManifest.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    store = LocalMarketStore(explicit_root=tmp_path)
    monkeypatch.setattr(store, "_open_session", session_factory)
    return store


def test_local_store_roundtrips_raw_volume_and_unit_provenance(monkeypatch, tmp_path: Path):
    store = _isolated_store(monkeypatch, tmp_path)
    bars = _daily_bars(4)
    for index, bar in enumerate(bars):
        raw_volume = 10.0 + index
        bar.update(
            raw_volume=raw_volume,
            volume=raw_volume * 100.0,
            volume_unit="share",
            volume_unit_raw="lot",
            volume_multiplier=100.0,
            volume_semantics="traded_shares",
        )

    first_manifest = store.commit_snapshot(
        symbol="600519.SH",
        raw_bars=bars,
        interval="1d",
        source_id="tencent",
        adjustment="raw",
    )
    snapshot = store.query_snapshot(
        "600519.SH",
        interval="1d",
        source_id="tencent",
        include_user_imported=True,
    )

    assert snapshot is not None
    assert snapshot["dataset_version"] == first_manifest["dataset_version"]
    first = snapshot["bars"][0]
    assert first["raw_volume"] == 10.0
    assert first["volume_unit"] == "share"
    assert first["volume_unit_raw"] == "lot"
    assert first["volume_multiplier"] == 100.0
    assert first["volume_semantics"] == "traded_shares"

    csv_payload, _, _ = store.export_dataset_bytes(
        symbol="600519.SH",
        interval="1d",
        source_id="tencent",
        adjustment="raw",
        fmt="csv",
    )
    csv_rows = list(csv.DictReader(io.StringIO(csv_payload.decode("utf-8"))))
    assert float(csv_rows[0]["raw_volume"]) == 10.0
    assert csv_rows[0]["volume_unit"] == "share"
    assert csv_rows[0]["volume_unit_raw"] == "lot"

    parquet_payload, _, _ = store.export_dataset_bytes(
        symbol="600519.SH",
        interval="1d",
        source_id="tencent",
        adjustment="raw",
        fmt="parquet",
    )
    exported = pq.read_table(io.BytesIO(parquet_payload))
    assert exported.column("raw_volume").to_pylist()[0] == 10.0
    assert exported.column("volume_unit").to_pylist()[0] == "share"

    revised_bars = [dict(bar) for bar in bars]
    revised_bars[0]["raw_volume"] = 999.0
    revised_bars[0]["volume"] = 99900.0
    second_manifest = store.commit_snapshot(
        symbol="600519.SH",
        raw_bars=revised_bars,
        interval="1d",
        source_id="tencent",
        adjustment="raw",
    )
    assert second_manifest["dataset_version"] != first_manifest["dataset_version"]
    assert second_manifest["snapshot_sha256"] != first_manifest["snapshot_sha256"]


def test_local_store_reads_legacy_parquet_without_volume_metadata(monkeypatch, tmp_path: Path):
    store = _isolated_store(monkeypatch, tmp_path)
    _, enriched = store.enrich_bars(
        _daily_bars(1),
        symbol="AAPL",
        interval="1d",
        source_id="legacy_feed",
        adjustment="raw",
    )
    legacy_rows = [
        {
            key: value
            for key, value in row.items()
            if key
            not in {
                "raw_volume",
                "volume_unit",
                "volume_unit_raw",
                "volume_multiplier",
                "volume_semantics",
            }
        }
        for row in enriched
    ]
    legacy_rows[0].pop("adj_close", None)
    legacy_path = tmp_path / "legacy.parquet"
    pq.write_table(pa.Table.from_pylist(legacy_rows), legacy_path)

    session = store._open_session()
    try:
        session.add(
            ParquetSnapshotManifest(
                snapshot_id="legacy-snapshot",
                dataset_version="v1-legacy",
                instrument_id=enriched[0]["instrument_id"],
                market=enriched[0]["market"],
                symbol=enriched[0]["symbol"],
                venue=enriched[0]["venue"],
                asset_type=enriched[0]["asset_type"],
                interval="1d",
                source_id="legacy_feed",
                adjustment="raw",
                quote_currency=enriched[0]["quote_currency"],
                exchange_timezone=enriched[0]["exchange_timezone"],
                snapshot_sha256="0" * 64,
                row_count=1,
                bar_start_utc=enriched[0]["bar_start_utc"],
                bar_end_utc=enriched[0]["bar_end_utc"],
                available_at_utc=enriched[0]["available_at_utc"],
                fetched_at_utc=enriched[0]["fetched_at_utc"],
                quality="EOD",
                allow_formal_signals=True,
                is_latest=True,
                partition_files_json="[]",
                immutable_snapshot_relpath="legacy.parquet",
            )
        )
        session.commit()
    finally:
        session.close()

    snapshot = store.query_snapshot(
        "AAPL",
        interval="1d",
        source_id="legacy_feed",
        include_user_imported=True,
    )
    assert snapshot is not None
    assert len(snapshot["bars"]) == 1
    assert snapshot["bars"][0]["close"] == enriched[0]["close"]
    assert "raw_volume" not in snapshot["bars"][0]


@pytest.mark.parametrize(
    ("market", "at_utc", "expected"),
    [
        ("US", datetime(2026, 1, 15, 13, 0, tzinfo=timezone.utc), "PRE_MARKET"),
        ("US", datetime(2026, 1, 15, 14, 30, tzinfo=timezone.utc), "OPEN"),
        ("US", datetime(2026, 7, 15, 13, 30, tzinfo=timezone.utc), "OPEN"),
        ("US", datetime(2026, 1, 15, 21, 0, tzinfo=timezone.utc), "AFTER_HOURS"),
        ("CN", datetime(2026, 7, 15, 2, 0, tzinfo=timezone.utc), "OPEN"),
        ("CN", datetime(2026, 7, 15, 4, 0, tzinfo=timezone.utc), "LUNCH_BREAK"),
        ("CN", datetime(2026, 7, 15, 6, 0, tzinfo=timezone.utc), "OPEN"),
        ("HK", datetime(2026, 7, 15, 4, 0, tzinfo=timezone.utc), "LUNCH_BREAK"),
        ("US", datetime(2026, 7, 18, 4, 0, tzinfo=timezone.utc), "CLOSED"),
        ("CRYPTO", datetime(2026, 7, 18, 4, 0, tzinfo=timezone.utc), "OPEN"),
    ],
)
def test_ten_market_clock_scenarios(market, at_utc, expected):
    assert get_live_market_session(market, at_utc)["status"] == expected


def test_validation_matrix_supports_30_symbols_x_20_days():
    bars_by_symbol = {
        f"SYM{index:02d}": _daily_bars(20, start=date(2025, 2, 3))
        for index in range(30)
    }
    accepted = 0
    for symbol, bars in bars_by_symbol.items():
        result = validate_bar_series(
            bars,
            interval="1d",
            market="us_equity",
            timezone_name="America/New_York",
            now_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        assert result.ok
        accepted += len(result.valid_bars)
    assert accepted == 600


def test_etf_share_conversion_category_requires_explicit_kind():
    cases = quality_audit.build_adjustment_cases(
        {
            "adjustments": [
                {
                    "label": "ordinary split",
                    "symbol": "510210.SH",
                    "event_date": "2025-01-02",
                    "previous_trading_date": "2024-12-31",
                    "kind": "split",
                    "raw": {
                        "previous_close": 100.0,
                        "event_open": 50.0,
                        "event_close": 51.0,
                        "event_volume": 1000.0,
                    },
                    "qfq": {
                        "previous_close": 50.0,
                        "event_open": 50.0,
                        "event_close": 51.0,
                    },
                    "hfq": {
                        "previous_close": 200.0,
                        "event_open": 200.0,
                        "event_close": 204.0,
                    },
                    "expected_reference": {"factor": 2.0},
                    "source_authorization": "AUTHORIZED",
                }
            ]
        }
    )

    assert cases["cases"][0]["status"] == "PASS"
    assert cases["category_results"]["split"] is True
    assert cases["category_results"]["etf_share_conversion"] is False
