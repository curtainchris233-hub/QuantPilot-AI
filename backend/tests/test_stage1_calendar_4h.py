"""Stage 1 regression tests: US 4h calendar sessions, early close, holiday, DST & A01/A02.

Directly verifies Manual §1.1, §4.3, and §11.2 (A01 & A02) using the exact fixture values.
"""

from __future__ import annotations

from datetime import datetime, timezone
import os
from zoneinfo import ZoneInfo

import pytest

from data_gateway.bar_contract import audit_bars
from data_gateway.bar_validation import aggregate_60m_bars_to_4h_result, validate_bar_series
from data_gateway.closed_bars import select_closed_bars, session_alignment_issues
from data_gateway.freshness import expected_latest_closed_bar, normalize_interval

NY = ZoneInfo("America/New_York")

START_TIMES = ["09:30", "10:30", "11:30", "12:30", "13:30", "14:30", "15:30"]
OHLCV_ROWS = [
    [100, 102, 99, 101, 100],
    [101, 103, 100, 102, 200],
    [102, 104, 101, 103, 300],
    [103, 105, 102, 104, 400],
    [104, 106, 103, 105, 500],
    [105, 107, 104, 106, 600],
    [106, 108, 105, 107, 700],
]


def _fixture_day_bars(day: str, count: int, *, drop_indices: set[int] | None = None) -> list[dict]:
    drop = drop_indices or set()
    bars = []
    for idx in range(count):
        if idx in drop:
            continue
        hh, mm = map(int, START_TIMES[idx].split(":"))
        o, h, l, c, v = OHLCV_ROWS[idx]
        dt = datetime(
            int(day[:4]), int(day[5:7]), int(day[8:10]), hh, mm, tzinfo=NY
        )
        bars.append(
            {
                "time": int(dt.timestamp()),
                "date": dt.strftime("%Y-%m-%d %H:%M"),
                "label": dt.strftime("%Y-%m-%d %H:%M"),
                "open": float(o),
                "high": float(h),
                "low": float(l),
                "close": float(c),
                "volume": float(v),
                "closed": True,
                "is_closed": True,
            }
        )
    return bars


def test_a01_normal_holiday_and_early_close_sessions_exact_ohlcv():
    """Manual §11.2 A01: 2026-11-25 regular (240+150m), 11-26 holiday (0), 11-27 early close (210m)."""
    now_after = datetime(2026, 11, 28, 0, 0, tzinfo=timezone.utc)

    # 1. 2026-11-25 normal US trading day -> 2 bars: [240m, 150m]
    reg_res = aggregate_60m_bars_to_4h_result(
        _fixture_day_bars("2026-11-25", 7),
        "America/New_York",
        market="us_equity",
        now_utc=now_after,
        require_closed=True,
    )
    assert reg_res.status == "OK", reg_res.metadata()
    assert [b["bar_minutes"] for b in reg_res.bars] == [240, 150]
    assert [
        [b["open"], b["high"], b["low"], b["close"], b["volume"]] for b in reg_res.bars
    ] == [
        [100.0, 105.0, 99.0, 104.0, 1000.0],
        [104.0, 108.0, 103.0, 107.0, 1800.0],
    ]
    assert reg_res.bars[0]["coverage_incomplete"] is False
    assert reg_res.bars[1]["session_clipped"] is True
    assert reg_res.bars[1]["coverage_incomplete"] is False

    # 2. 2026-11-26 Thanksgiving holiday -> 0 bars (even if stray bars injected, never fabricate)
    hol_empty = aggregate_60m_bars_to_4h_result(
        [], "America/New_York", market="us_equity", now_utc=now_after, require_closed=True
    )
    assert hol_empty.bars == []
    hol_stray = aggregate_60m_bars_to_4h_result(
        _fixture_day_bars("2026-11-26", 4),
        "America/New_York",
        market="us_equity",
        now_utc=now_after,
        require_closed=True,
    )
    assert hol_stray.bars == []
    assert any(item["code"] == "NON_TRADING_DAY" for item in hol_stray.skipped)

    # 3. 2026-11-27 Black Friday early close (09:30–13:00 = 210m) -> 1 complete clipped bar
    ec_res = aggregate_60m_bars_to_4h_result(
        _fixture_day_bars("2026-11-27", 4),
        "America/New_York",
        market="us_equity",
        now_utc=now_after,
        require_closed=True,
    )
    assert ec_res.status == "OK", ec_res.metadata()
    assert len(ec_res.bars) == 1
    bar_ec = ec_res.bars[0]
    assert [bar_ec["open"], bar_ec["high"], bar_ec["low"], bar_ec["close"], bar_ec["volume"]] == [
        100.0,
        105.0,
        99.0,
        104.0,
        1000.0,
    ]
    assert bar_ec["bar_minutes"] == 210
    assert bar_ec["last_bar_minutes"] == 30
    assert bar_ec["session_minutes_expected"] == 210
    assert bar_ec["session_minutes_covered"] == 210
    assert bar_ec["session_clipped"] is True
    assert bar_ec["coverage_incomplete"] is False
    assert bar_ec["bars_count"] == 4

    # Early close missing final 12:30 (30m) bar must NOT report complete
    ec_missing = aggregate_60m_bars_to_4h_result(
        _fixture_day_bars("2026-11-27", 3),
        "America/New_York",
        market="us_equity",
        now_utc=now_after,
        require_closed=True,
    )
    assert ec_missing.bars == []
    assert ec_missing.status != "OK"

    # 4. Missing index 1 (10:30) on normal day -> must NOT emit complete first segment
    gap_res = aggregate_60m_bars_to_4h_result(
        _fixture_day_bars("2026-11-25", 7, drop_indices={1}),
        "America/New_York",
        market="us_equity",
        now_utc=now_after,
        require_closed=True,
    )
    assert gap_res.bars == []
    assert any(item["code"] == "MISSING_TRADING_MINUTES" for item in gap_res.skipped)

    # 5. Missing afternoon hour (14:30) keeps earlier complete first segment & marks PARTIAL
    aft_gap = aggregate_60m_bars_to_4h_result(
        _fixture_day_bars("2026-11-25", 7, drop_indices={5}),
        "America/New_York",
        market="us_equity",
        now_utc=now_after,
        require_closed=True,
    )
    assert len(aft_gap.bars) == 1
    assert aft_gap.bars[0]["bar_minutes"] == 240
    assert aft_gap.bars[0]["coverage_incomplete"] is True
    assert aft_gap.status == "PARTIAL"


def test_a02_intraday_1329_vs_1331_et_visibility_and_daily_not_closed():
    """Manual §11.2 A02: 13:29 ET sees no 1st 4h bar; 13:31 ET sees 1st 4h bar but NOT today's daily close."""
    # Strip explicit closed flags on 12:30 so clock governs closure
    bars_4 = _fixture_day_bars("2026-11-25", 4)
    for b in bars_4:
        b.pop("closed", None)
        b.pop("is_closed", None)

    t_1329 = datetime(2026, 11, 25, 13, 29, tzinfo=NY).astimezone(timezone.utc)
    t_1331 = datetime(2026, 11, 25, 13, 31, tzinfo=NY).astimezone(timezone.utc)

    res_1329 = aggregate_60m_bars_to_4h_result(
        bars_4, "America/New_York", market="us_equity", now_utc=t_1329, require_closed=True
    )
    assert res_1329.bars == []
    assert any(item["code"] == "BAR_NOT_CLOSED" for item in res_1329.skipped)

    res_1331 = aggregate_60m_bars_to_4h_result(
        bars_4, "America/New_York", market="us_equity", now_utc=t_1331, require_closed=True
    )
    assert len(res_1331.bars) == 1
    assert res_1331.bars[0]["bar_minutes"] == 240
    assert res_1331.bars[0]["label"] == "2026-11-25 09:30"

    # Daily bar for 2026-11-25 is STILL open at 13:31 ET (closes 16:00 ET)
    daily_bars = [
        {"date": "2026-11-24", "open": 99.0, "high": 101.0, "low": 98.0, "close": 100.0, "volume": 1000.0},
        {"date": "2026-11-25", "open": 100.0, "high": 105.0, "low": 99.0, "close": 104.0, "volume": 1000.0},
    ]
    closed_daily_1331 = select_closed_bars(
        daily_bars, market="us_equity", interval="1d", now_utc=t_1331
    )
    assert [b["date"] for b in closed_daily_1331] == ["2026-11-24"]

    # Replay back at 13:29 ET reproduces the exact first scan result
    replay_1329 = aggregate_60m_bars_to_4h_result(
        bars_4, "America/New_York", market="us_equity", now_utc=t_1329, require_closed=True
    )
    assert replay_1329.bars == res_1329.bars


def test_dst_transition_march_2026_independent_of_host_tz(monkeypatch):
    """Manual §4.3: 2026-03-06 (EST -> 14:30 UTC) vs 2026-03-09 (EDT -> 13:30 UTC)."""
    bars = _fixture_day_bars("2026-03-06", 7) + _fixture_day_bars("2026-03-09", 7)
    now_after = datetime(2026, 3, 10, 0, 0, tzinfo=timezone.utc)

    monkeypatch.setenv("TZ", "Asia/Tokyo")
    res_tokyo = aggregate_60m_bars_to_4h_result(
        bars, "America/New_York", market="us_equity", now_utc=now_after, require_closed=True
    )
    monkeypatch.setenv("TZ", "UTC")
    res_utc = aggregate_60m_bars_to_4h_result(
        bars, "America/New_York", market="us_equity", now_utc=now_after, require_closed=True
    )

    assert res_tokyo.status == "OK" and res_utc.status == "OK"
    assert len(res_tokyo.bars) == 4
    assert [b["time"] for b in res_tokyo.bars] == [b["time"] for b in res_utc.bars]
    # 2026-03-06 09:30 EST == 14:30 UTC; 2026-03-09 09:30 EDT == 13:30 UTC
    assert datetime.fromtimestamp(res_utc.bars[0]["time"], tz=timezone.utc).strftime("%Y-%m-%d %H:%M") == "2026-03-06 14:30"
    assert datetime.fromtimestamp(res_utc.bars[2]["time"], tz=timezone.utc).strftime("%Y-%m-%d %H:%M") == "2026-03-09 13:30"


def test_end_labeled_us_regular_and_early_close_do_not_blindly_subtract_one_hour():
    """Manual §4.3: end-labeled 16:00 (30m) and early-close 13:00 (30m) map to 15:30 and 12:30."""
    def _end_bar(day: str, hh: int, mm: int, idx: int) -> dict:
        o, h, l, c, v = OHLCV_ROWS[idx]
        dt = datetime(int(day[:4]), int(day[5:7]), int(day[8:10]), hh, mm, tzinfo=NY)
        return {
            "time": int(dt.timestamp()),
            "date": dt.strftime("%Y-%m-%d %H:%M"),
            "open": float(o),
            "high": float(h),
            "low": float(l),
            "close": float(c),
            "volume": float(v),
            "closed": True,
        }

    reg_end = [
        _end_bar("2026-11-25", 10, 30, 0),
        _end_bar("2026-11-25", 11, 30, 1),
        _end_bar("2026-11-25", 12, 30, 2),
        _end_bar("2026-11-25", 13, 30, 3),
        _end_bar("2026-11-25", 14, 30, 4),
        _end_bar("2026-11-25", 15, 30, 5),
        _end_bar("2026-11-25", 16, 0, 6),
    ]
    res_reg = aggregate_60m_bars_to_4h_result(
        reg_end,
        "America/New_York",
        market="us_equity",
        now_utc=datetime(2026, 11, 26, 0, 0, tzinfo=timezone.utc),
        require_closed=True,
        timestamp_convention="end",
    )
    assert res_reg.status == "OK", res_reg.metadata()
    assert [b["bar_minutes"] for b in res_reg.bars] == [240, 150]
    assert [b["label"] for b in res_reg.bars] == ["2026-11-25 09:30", "2026-11-25 13:30"]

    ec_end = [
        _end_bar("2026-11-27", 10, 30, 0),
        _end_bar("2026-11-27", 11, 30, 1),
        _end_bar("2026-11-27", 12, 30, 2),
        _end_bar("2026-11-27", 13, 0, 3),
    ]
    res_ec = aggregate_60m_bars_to_4h_result(
        ec_end,
        "America/New_York",
        market="us_equity",
        now_utc=datetime(2026, 11, 28, 0, 0, tzinfo=timezone.utc),
        require_closed=True,
        timestamp_convention="end",
    )
    assert res_ec.status == "OK", res_ec.metadata()
    assert len(res_ec.bars) == 1
    assert res_ec.bars[0]["bar_minutes"] == 210
    assert res_ec.bars[0]["label"] == "2026-11-27 09:30"


def test_market_none_4h_aggregation_and_early_close_daily_and_freshness_and_bar_contract():
    # 1. market=None branch (previously crashed with KeyError: 1)
    start = datetime(2026, 11, 2, 0, 0, tzinfo=timezone.utc)
    raw = [
        {
            "time": int(start.timestamp()) + i * 3600,
            "open": 100.0 + i,
            "high": 102.0 + i,
            "low": 99.0 + i,
            "close": 101.0 + i,
            "volume": 10.0,
            "closed": True,
        }
        for i in range(4)
    ]
    res_none = aggregate_60m_bars_to_4h_result(
        raw, "UTC", market=None, now_utc=datetime(2026, 11, 2, 6, 0, tzinfo=timezone.utc)
    )
    assert res_none.status == "OK"
    assert len(res_none.bars) == 1

    # 2. Early-close daily bar is closed at 13:05 ET on 2026-11-27
    ec_after = datetime(2026, 11, 27, 13, 5, tzinfo=NY).astimezone(timezone.utc)
    val = validate_bar_series(
        [{"date": "2026-11-27", "open": 100, "high": 105, "low": 99, "close": 104, "volume": 1000}],
        interval="1d",
        market="us_equity",
        timezone_name="America/New_York",
        now_utc=ec_after,
        require_closed=True,
    )
    assert val.ok is True

    # 3. Early-close post-13:00 bar flagged as POST_CLOSE_BAR by session_alignment_issues
    issues = session_alignment_issues(
        [{"date": "2026-11-27 13:30", "open": 100, "high": 101, "low": 99, "close": 100.5, "volume": 500}],
        market="us_equity",
        interval="1h",
    )
    assert any(i["code"] == "POST_CLOSE_BAR" for i in issues)

    # 4. Freshness expects 2026-11-27T09:30 clipped 4h bar after 13:05 ET close
    exp = expected_latest_closed_bar("us_equity", "4h", now_utc=ec_after)
    assert str(exp["expected_latest"]).startswith("2026-11-27T09:30")
    assert normalize_interval("1M") == "1mo"
    assert normalize_interval("1m") == "1m"

    # 5. bar_contract rejects daily bars labeled as 240m or 60m
    daily_25 = [
        {"date": f"2026-10-{i+1:02d}", "open": 100, "high": 102, "low": 99, "close": 101, "volume": 1000}
        for i in range(25)
    ]
    for alias in ("240m", "4h", "60m"):
        audit = audit_bars(daily_25, interval=alias)
        codes = {issue["code"] for issue in audit["issues"]}
        assert audit["ok"] is False
        assert "INTERVAL_MISMATCH" in codes
        assert "MISSING_CLOSED_FLAG" in codes
