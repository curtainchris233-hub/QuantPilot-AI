"""Phase-0 market-data remediation tests (audit 03).

Covers the four fixes:
  P0-1  intraday timestamps are preserved (A-share / HK 60m no longer rejected)
  P0-2  US 4h is session-aligned (afternoon kept, no partial bucket without a flag)
  P1-3  freshness contract (is_stale / expected_latest / actual_latest)
  P1-4  scheduler lease + GitHub cron/MODE consistency

All provider payloads below are constructed offline; no network is used.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from data_gateway.bar_validation import aggregate_60m_bars_to_4h_result
from data_gateway.cn_sources import fetch_cn_tencent_kline
from data_gateway.freshness import assess_bar_freshness, expected_latest_closed_bar
from data_gateway.global_sources import fetch_tencent_hk_bars
from data_gateway.gateway import _attach_provenance_contract, _downgrade_stale_quality
from data_gateway.providers import sanitize_ohlcv_bar
from data_gateway.symbols import resolve_symbol_identity
from data_gateway.transport import HttpResponseData, reset_transport_state

REPO_ROOT = Path(__file__).resolve().parents[2]


def _ok_response(payload: dict) -> HttpResponseData:
    return HttpResponseData(
        status_code=200,
        content=json.dumps(payload).encode("utf-8"),
        headers={"content-type": "application/json"},
        url="https://example.invalid/kline",
    )


class _FixedExecutor:
    """Offline RawExecutor returning one canned payload for every request."""

    def __init__(self, payload: dict) -> None:
        self.payload = payload
        self.calls = []

    def __call__(self, spec):
        self.calls.append(spec)
        return _ok_response(self.payload)


# ---------------------------------------------------------------------------
# P0-1  intraday timestamp preservation
# ---------------------------------------------------------------------------


def test_sanitize_ohlcv_bar_daily_contract_is_unchanged():
    bar = sanitize_ohlcv_bar("2026-12-01 10:30:00", 10, 11, 9, 10.5, 100)
    assert bar is not None and bar["date"] == "2026-12-01"
    bar2 = sanitize_ohlcv_bar("2026-12-01", 10, 11, 9, 10.5, 100, intraday=True)
    assert bar2 is None, "intraday=True must fail closed when there is no clock time"


def test_sanitize_ohlcv_bar_intraday_keeps_clock_time():
    bar = sanitize_ohlcv_bar("2026-12-01 10:30:00", 10, 11, 9, 10.5, 100, intraday=True)
    assert bar is not None
    assert bar["date"] == "2026-12-01 10:30"
    bar_t = sanitize_ohlcv_bar("2026-12-01T13:05", 10, 11, 9, 10.5, 100, intraday=True)
    assert bar_t is not None and bar_t["date"] == "2026-12-01 13:05"


def _tencent_daily_bar_stamps():
    # End-labelled 60m stamps exactly as the Tencent mkline feed prints them.
    return [
        ["202612011030", "100.0", "101.0", "101.5", "99.5", "1000", {}, "1.0"],
        ["202612011130", "101.0", "102.0", "102.5", "100.5", "1100", {}, "1.1"],
        ["202612011400", "102.0", "103.0", "103.5", "101.5", "1200", {}, "1.2"],
        ["202612011500", "103.0", "104.0", "104.5", "102.5", "1300", {}, "1.3"],
    ]


def test_cn_tencent_60m_keeps_time_and_forms_one_full_session_bucket():
    reset_transport_state()
    ident = resolve_symbol_identity("600519.SH")
    executor = _FixedExecutor({"data": {"sh600519": {"m60": _tencent_daily_bar_stamps()}}})
    result = fetch_cn_tencent_kline(
        ident, interval="60m", count=320, adjust="", executor=executor, environment="research"
    )
    assert result.bars, "Tencent 60m must produce bars once the clock time is preserved"
    assert all(len(str(b["date"])) == 16 for b in result.bars), [b["date"] for b in result.bars]
    assert result.bars[0]["date"] == "2026-12-01 10:30"

    aggregation = aggregate_60m_bars_to_4h_result(
        result.bars,
        ident["timezone"],
        market=ident["market"],
        require_closed=True,
        now_utc=datetime(2026, 12, 2, tzinfo=timezone.utc),
    )
    assert aggregation.status == "OK", aggregation.metadata()
    assert len(aggregation.bars) == 1
    bucket = aggregation.bars[0]
    # A-share regular session is exactly 240 trading minutes: one complete 4h bucket.
    assert bucket["bucket_minutes"] == 240
    assert bucket["is_partial_bucket"] is False
    raw_volume = sum(float(row[5]) for row in _tencent_daily_bar_stamps())
    assert bucket["volume"] == pytest.approx(sum(bar["volume"] for bar in result.bars))
    assert bucket["volume"] == pytest.approx(raw_volume * 100.0), "A-share volume multiplier is applied"
    assert bucket["open"] == pytest.approx(100.0)
    assert bucket["close"] == pytest.approx(104.0)
    assert bucket["high"] == pytest.approx(104.5)
    assert bucket["low"] == pytest.approx(99.5)


def test_get_trend_bars_uses_tencent_60m_fallback_for_a_share_4h(monkeypatch):
    import sys

    from data_gateway.gateway import gateway as gateway_singleton
    from data_gateway.providers import BarFetchResult
    from storage.local_market_store import local_market_store

    gateway_module = sys.modules["data_gateway.gateway"]
    gateway_cls = type(gateway_singleton)

    monkeypatch.delenv("QUANTPILOT_DATA_PROFILE", raising=False)
    monkeypatch.delenv("ALLOW_TIER_D_PROVIDERS", raising=False)
    assert gateway_cls._is_toolkits_v2_profile() is False

    tz = ZoneInfo("Asia/Shanghai")
    rows = []
    for date_text, grid in (("2026-12-01", [(9, 30), (10, 30), (13, 0), (14, 0)]),):
        base = datetime.fromisoformat(date_text).replace(tzinfo=tz)
        for index, (hour, minute) in enumerate(grid):
            start = base.replace(hour=hour, minute=minute)
            rows.append(
                {
                    "time": int(start.timestamp()),
                    "open": 10.0 + index,
                    "high": 11.0 + index,
                    "low": 9.0 + index,
                    "close": 10.5 + index,
                    "volume": 100.0,
                    "closed": True,
                    "is_closed": True,
                }
            )

    calls = {"tencent": 0}

    def _fake_tencent(ident, **kwargs):
        calls["tencent"] += 1
        return BarFetchResult(bars=rows, source="tencent_cn_toolkit", adjustment_mode="unadjusted", meta={})

    monkeypatch.setattr(gateway_module, "fetch_cn_tencent_kline", _fake_tencent)
    monkeypatch.setattr(
        gateway_cls,
        "_fetch_yahoo_v8_intraday_bars",
        lambda self, ident, range_str=None, interval=None: (_ for _ in ()).throw(RuntimeError("yahoo down")),
    )
    monkeypatch.setattr(
        gateway_cls,
        "_fetch_yfinance_intraday_bars",
        lambda self, ident, period=None, interval=None: (_ for _ in ()).throw(RuntimeError("yfinance down")),
    )
    monkeypatch.setattr(local_market_store, "commit_snapshot", lambda **kwargs: {"source_id": "x", "dataset_version": "v1"})
    monkeypatch.setattr(local_market_store, "query_snapshot", lambda *args, **kwargs: None)

    # W1: 单日 4 根 60m 只能凑出 1 个 4h 桶，按新口径属于「不可用」，
    # 不得把 1 根 K 线当历史交给评分/回测。
    bars, _provenance = gateway_singleton.get_trend_bars("600519.SH", interval="4h", force_refresh=True)
    assert calls["tencent"] == 1, "the Tencent 60m feed must still be tried as a fallback"
    assert bars == [], "不足 20 个可对齐桶时不得返回 4h 序列"


def test_hk_tencent_60m_keeps_time():
    reset_transport_state()
    ident = resolve_symbol_identity("0700.HK")
    rows = [
        ["202612011030", "300.0", "301.0", "302.0", "299.0", "10", {}, "1.0"],
        ["202612011130", "301.0", "302.0", "303.0", "300.0", "11", {}, "1.0"],
    ]
    executor = _FixedExecutor({"data": {"hk00700": {"m60": rows}}})
    result = fetch_tencent_hk_bars(
        ident, interval="60m", count=320, executor=executor, environment="research"
    )
    assert result.bars
    assert all(len(str(b["date"])) == 16 for b in result.bars)


# ---------------------------------------------------------------------------
# P0-2  US 4h must be session aligned, never a half-day bar
# ---------------------------------------------------------------------------


def _us_day_bars(day: str, grid, tz_name: str = "America/New_York", closed: bool = True):
    tz = ZoneInfo(tz_name)
    base = datetime.fromisoformat(day).replace(tzinfo=tz)
    bars = []
    for index, (hour, minute) in enumerate(grid):
        start = base.replace(hour=hour, minute=minute)
        bars.append(
            {
                "time": int(start.timestamp()),
                "open": 100.0 + index,
                "high": 101.0 + index,
                "low": 99.0 + index,
                "close": 100.5 + index,
                "volume": 10.0,
                "closed": closed,
                "is_closed": closed,
            }
        )
    return bars


US_GRID = [(9, 30), (10, 30), (11, 30), (12, 30), (13, 30), (14, 30), (15, 30)]


def test_us_4h_keeps_afternoon_and_marks_the_clipped_bucket():
    bars = _us_day_bars("2026-11-02", US_GRID)
    result = aggregate_60m_bars_to_4h_result(
        bars, "America/New_York", market="us_equity", require_closed=True
    )
    # 尾段被收盘截断是"完整会话的最后一根"，不是缺数据：系列状态必须是 OK。
    assert result.status == "OK", result.metadata()
    meta = result.metadata()
    assert meta["notes"] and "尾段桶" in meta["notes"][0]
    assert len(result.bars) == 2, "US 4h must not drop the 13:30-16:00 block"
    morning, afternoon = result.bars
    assert morning["label"] == "2026-11-02 09:30"
    assert morning["bucket_minutes"] == 240 and morning["is_partial_bucket"] is False
    assert morning["volume"] == pytest.approx(40.0)
    assert afternoon["label"] == "2026-11-02 13:30"
    assert afternoon["bucket_minutes"] == 150
    assert afternoon["is_partial_bucket"] is True
    assert afternoon["session_clipped"] is True
    assert afternoon["volume"] == pytest.approx(30.0)
    assert afternoon["session_minutes_covered"] == 390
    assert afternoon["session_minutes_expected"] >= 390
    total_volume = sum(bar["volume"] for bar in result.bars)
    assert total_volume == pytest.approx(70.0), "no trading minute may be lost"
    assert all(bar["session_date"] == "2026-11-02" for bar in result.bars)




def test_us_4h_partial_when_the_session_is_not_covered():
    # 只有 09:30-12:30（3 小时）连续数据：覆盖不满当天 390 分钟，必须 PARTIAL。
    grid = [(9, 30), (10, 30), (11, 30), (12, 30)]
    result = aggregate_60m_bars_to_4h_result(
        _us_day_bars("2026-11-02", grid), "America/New_York", market="us_equity", require_closed=True
    )
    assert len(result.bars) == 1
    # 09:30-12:30 的 4 根 60m 覆盖 240 个交易分钟：桶本身是完整的，但当天 390 分钟
    # 只覆盖了 240 分钟，系列必须 PARTIAL。
    assert result.bars[0]["bucket_minutes"] == 240
    assert result.bars[0]["coverage_incomplete"] is True
    assert result.bars[0]["session_clipped"] is False
    assert result.status == "PARTIAL", result.metadata()
    assert result.metadata()["notes"]

def test_us_4h_never_crosses_trading_days():
    bars = _us_day_bars("2026-11-02", US_GRID) + _us_day_bars("2026-11-03", US_GRID)
    result = aggregate_60m_bars_to_4h_result(
        bars, "America/New_York", market="us_equity", require_closed=True
    )
    assert len(result.bars) == 4
    dates = [bar["session_date"] for bar in result.bars]
    assert dates == ["2026-11-02", "2026-11-02", "2026-11-03", "2026-11-03"]


def test_us_4h_rejects_a_day_with_an_interior_gap():
    grid = [point for point in US_GRID if point != (11, 30)]
    result = aggregate_60m_bars_to_4h_result(
        _us_day_bars("2026-11-02", grid), "America/New_York", market="us_equity", require_closed=True
    )
    assert result.bars == []
    codes = [item["code"] for item in result.skipped]
    assert "MISSING_TRADING_MINUTES" in codes
    assert result.status == "UNSUPPORTED"


def test_us_4h_excludes_unclosed_60m_bars():
    bars = _us_day_bars("2026-11-02", US_GRID)
    bars[-1]["closed"] = False
    bars[-1]["is_closed"] = False
    result = aggregate_60m_bars_to_4h_result(
        bars, "America/New_York", market="us_equity", require_closed=True
    )
    codes = [item["code"] for item in result.skipped]
    assert "BAR_NOT_CLOSED" in codes
    assert "INCOMPLETE_4H_BUCKET" in codes
    # Only the complete, closed 09:30-13:30 (240m, 4 bars) morning bucket is emitted;
    # the still-forming afternoon bucket (missing unclosed 15:30) is NOT emitted as closed.
    assert len(result.bars) == 1
    emitted_volume = sum(bar["volume"] for bar in result.bars)
    assert emitted_volume == pytest.approx(40.0), "only complete closed buckets may be emitted"


def test_session_clipped_bucket_is_accepted_by_strict_4h_validation():
    from data_gateway.bar_validation import validate_bar_series

    bars = _us_day_bars("2026-11-02", US_GRID)
    result = aggregate_60m_bars_to_4h_result(
        bars, "America/New_York", market="us_equity", require_closed=True
    )
    afternoon = result.bars[-1]
    assert afternoon["bar_minutes"] == 150

    # 16:05 ET: the 13:30 bucket really ended at 16:00, so it is a closed bar even
    # though a naive 240-minute span would suggest it closes at 17:30.
    now = datetime(2026, 11, 2, 21, 5, tzinfo=timezone.utc)
    accepted = validate_bar_series(
        [afternoon],
        interval="4h",
        market="us_equity",
        timezone_name="America/New_York",
        now_utc=now,
        require_closed=True,
    )
    assert len(accepted.valid_bars) == 1, accepted.metadata()

    naive = dict(afternoon)
    naive.pop("bar_minutes")
    rejected = validate_bar_series(
        [naive],
        interval="4h",
        market="us_equity",
        timezone_name="America/New_York",
        now_utc=now,
        require_closed=True,
    )
    assert rejected.valid_bars == []
    assert rejected.rejection_codes == ["BAR_NOT_CLOSED"]


def test_hk_4h_is_explicitly_unsupported():
    bars = _us_day_bars("2026-11-02", [(9, 30), (10, 30), (11, 30), (13, 0), (14, 0), (15, 0)], "Asia/Hong_Kong")
    result = aggregate_60m_bars_to_4h_result(
        bars, "Asia/Hong_Kong", market="hk_equity", require_closed=True
    )
    assert result.bars == []
    assert result.status == "UNSUPPORTED"
    assert result.error_code == "UNSUPPORTED_4H_AGGREGATION"
    assert any(item["code"] == "UNSUPPORTED_4H_SESSION_ALIGNMENT" for item in result.skipped)


# ---------------------------------------------------------------------------
# P1-5  daily bars also honour require_closed
# ---------------------------------------------------------------------------


def _daily_bar(day: str, price: float = 100.0) -> dict:
    return {
        "date": day,
        "open": price,
        "high": price + 1,
        "low": price - 1,
        "close": price,
        "volume": 1_000,
    }


def test_daily_require_closed_rejects_todays_forming_bar():
    from data_gateway.bar_validation import validate_bar_series

    # 2026-12-08 15:00 UTC = 10:00 ET: the US session is still open.
    now = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
    result = validate_bar_series(
        [_daily_bar("2026-12-07"), _daily_bar("2026-12-08")],
        interval="1d",
        market="us_equity",
        timezone_name="America/New_York",
        now_utc=now,
        require_closed=True,
    )
    assert [bar["date"] for bar in result.valid_bars] == ["2026-12-07"]
    assert result.rejection_codes == ["BAR_NOT_CLOSED"]


def test_daily_require_closed_accepts_the_bar_after_the_session_close():
    from data_gateway.bar_validation import validate_bar_series

    # 2026-12-08 21:05 UTC = 16:05 ET, the session has closed.
    now = datetime(2026, 12, 8, 21, 5, tzinfo=timezone.utc)
    result = validate_bar_series(
        [_daily_bar("2026-12-07"), _daily_bar("2026-12-08")],
        interval="1d",
        market="us_equity",
        timezone_name="America/New_York",
        now_utc=now,
        require_closed=True,
    )
    assert [bar["date"] for bar in result.valid_bars] == ["2026-12-07", "2026-12-08"]
    assert result.rejections == []


def test_daily_require_closed_crypto_waits_for_the_utc_day_end():
    from data_gateway.bar_validation import validate_bar_series

    now = datetime(2026, 12, 8, 23, 30, tzinfo=timezone.utc)
    result = validate_bar_series(
        [_daily_bar("2026-12-08")],
        interval="1d",
        market="crypto",
        timezone_name="UTC",
        now_utc=now,
        require_closed=True,
    )
    assert result.valid_bars == []
    assert result.rejection_codes == ["BAR_NOT_CLOSED"]

    ten_minutes_later = datetime(2026, 12, 9, 0, 10, tzinfo=timezone.utc)
    accepted = validate_bar_series(
        [_daily_bar("2026-12-08")],
        interval="1d",
        market="crypto",
        timezone_name="UTC",
        now_utc=ten_minutes_later,
        require_closed=True,
    )
    assert len(accepted.valid_bars) == 1

# ---------------------------------------------------------------------------
# P1-3  freshness contract
# ---------------------------------------------------------------------------


def test_expected_latest_daily_uses_calendar_holidays_and_weekends():
    before_close = datetime(2026, 12, 8, 9, 41, tzinfo=timezone.utc)  # 04:41 ET
    expect = expected_latest_closed_bar("us_equity", "1d", now_utc=before_close)
    assert expect["expected_latest"] == "2026-12-07", "previous session before the close"

    after_close = datetime(2026, 12, 8, 22, 0, tzinfo=timezone.utc)  # 17:00 ET
    expect = expected_latest_closed_bar("us_equity", "1d", now_utc=after_close)
    assert expect["expected_latest"] == "2026-12-08"

    saturday = datetime(2026, 12, 12, 15, 0, tzinfo=timezone.utc)
    expect = expected_latest_closed_bar("us_equity", "1d", now_utc=saturday)
    assert expect["expected_latest"] == "2026-12-11"

    christmas = datetime(2026, 12, 25, 15, 0, tzinfo=timezone.utc)
    expect = expected_latest_closed_bar("us_equity", "1d", now_utc=christmas)
    assert expect["expected_latest"] == "2026-12-24"
    assert expect["calendar_mode"] == "exchange_calendars"


def test_expected_latest_intraday_matches_session_grid():
    # 10:00 ET: the 09:30 60m bar has not closed yet, so the expectation stays on the prior session.
    now = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)
    expect = expected_latest_closed_bar("us_equity", "60m", now_utc=now)
    assert str(expect["expected_latest"]).startswith("2026-12-07T15:30")

    # 11:30 ET: the 09:30 bar closed at 10:30.
    now = datetime(2026, 12, 8, 16, 30, tzinfo=timezone.utc)
    expect = expected_latest_closed_bar("us_equity", "60m", now_utc=now)
    assert str(expect["expected_latest"]).startswith("2026-12-08T10:30")

    # 4h after the close: the last bucket starts at 13:30.
    now = datetime(2026, 12, 8, 21, 0, tzinfo=timezone.utc)
    expect = expected_latest_closed_bar("us_equity", "4h", now_utc=now)
    assert str(expect["expected_latest"]).startswith("2026-12-08T13:30")


def test_expected_latest_crypto_uses_utc_buckets():
    now = datetime(2026, 12, 8, 9, 41, tzinfo=timezone.utc)
    expect = expected_latest_closed_bar("crypto", "4h", now_utc=now)
    assert expect["expected_latest"].startswith("2026-12-08T04:00")
    expect = expected_latest_closed_bar("crypto", "60m", now_utc=now)
    assert expect["expected_latest"].startswith("2026-12-08T08:00")


def test_assess_bar_freshness_flags_old_daily_series():
    now = datetime(2026, 12, 8, 9, 41, tzinfo=timezone.utc)
    bars = [{"date": "2026-12-04", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1}]
    verdict = assess_bar_freshness(bars, market="us_equity", interval="1d", now_utc=now)
    assert verdict["is_stale"] is True
    assert verdict["expected_latest"] == "2026-12-07"
    assert verdict["actual_latest"] == "2026-12-04"
    assert verdict["missed_bars"] == 1
    assert verdict["reason"] == "MISSING_SESSIONS"

    fresh = [{"date": "2026-12-07", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1}]
    verdict = assess_bar_freshness(fresh, market="us_equity", interval="1d", now_utc=now)
    assert verdict["is_stale"] is False
    assert verdict["reason"] == ""


def test_assess_bar_freshness_returns_is_stale_even_without_interval():
    now = datetime(2026, 12, 8, 9, 41, tzinfo=timezone.utc)
    bars = [{"date": "2026-12-04", "open": 1, "high": 1, "low": 1, "close": 1, "volume": 1}]
    verdict = assess_bar_freshness(bars, market="us_equity", now_utc=now)
    assert verdict["interval"] == "1d"
    assert verdict["is_stale"] is True


def test_gateway_provenance_exposes_freshness_and_downgrades_stale_quality():
    now = datetime.now(timezone.utc)
    old_date = (now - timedelta(days=9)).date().isoformat()
    provenance = _attach_provenance_contract(
        {"source": "test_fixture", "quality_status": "EOD", "fetched_at": now.isoformat()},
        bars=[{"date": old_date, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}],
        market="us_equity",
        currency="USD",
        data_time=old_date,
    )
    assert provenance["is_stale"] is True
    assert provenance["actual_latest"] == old_date
    assert provenance["expected_latest"] not in (None, old_date)
    assert provenance["freshness"]["reason"] == "MISSING_SESSIONS"

    # Serving old cached data must not keep a realtime/EOD looking quality label.
    downgraded = _downgrade_stale_quality(
        dict(provenance),
        [{"date": old_date, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}],
        market="us_equity",
        interval="1d",
    )
    assert downgraded["quality_status"] == "STALE"
    assert downgraded["status"] == "STALE"

    today_iso = expected_latest_closed_bar("us_equity", "1d")["expected_latest"]
    fresh = _attach_provenance_contract(
        {"source": "test_fixture", "quality_status": "EOD", "fetched_at": now.isoformat()},
        bars=[{"date": today_iso, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}],
        market="us_equity",
        currency="USD",
        data_time=today_iso,
    )
    assert fresh["is_stale"] is False
    assert fresh["status"] == "OK"
    fresh_kept = _downgrade_stale_quality(
        dict(fresh),
        [{"date": today_iso, "open": 1.0, "high": 1.0, "low": 1.0, "close": 1.0, "volume": 1.0}],
        market="us_equity",
        interval="1d",
    )
    assert fresh_kept["quality_status"] == "EOD"


# ---------------------------------------------------------------------------
# P1-4  scheduler lease + worker mode consistency (2.0 retired cloud cron)
# ---------------------------------------------------------------------------


def test_quant_worker_cron_expressions_have_a_matching_mode_branch():
    # QuantPilot AI 2.0 physically retired `.github/workflows/quant_worker.yml` and
    # `.github/workflows/cron-daily-pipeline.yml`, while preserving all CLI worker modes in
    # `backend/worker.py` and isolated compute worker modes in `desktop/scripts/sidecar_entrypoint.py`.
    wf_dir = REPO_ROOT / ".github" / "workflows"
    assert not (wf_dir / "quant_worker.yml").exists(), "Retired 1.x quant_worker.yml must remain absent in 2.0"
    assert not (wf_dir / "cron-daily-pipeline.yml").exists(), (
        "Retired 1.x cron-daily-pipeline.yml must remain absent in 2.0"
    )

    worker_src = (REPO_ROOT / "backend" / "worker.py").read_text(encoding="utf-8")
    expected_modes = (
        "sync",
        "autopilot",
        "brief",
        "daily-report",
        "weekly-digest",
        "train-ml",
        "rd-discover",
        "universe-scan",
        "publish-r2-snapshot",
        "monitor",
    )
    for mode in expected_modes:
        assert f'"{mode}"' in worker_src, f"worker.py missing --mode choice {mode!r}"
        assert f'args.mode == "{mode}"' in worker_src, f"worker.py missing dispatch branch for --mode {mode!r}"
    assert '"daemon"' in worker_src and "run_daemon(" in worker_src
    train_branch = worker_src.split('if args.mode == "train-ml":', 1)[1][:120]
    assert "run_train_ml(" in train_branch

    sidecar_src = (REPO_ROOT / "desktop" / "scripts" / "sidecar_entrypoint.py").read_text(encoding="utf-8")
    for job_mode in ("ping_sleep", "backtest", "factor_scan"):
        assert f'job_type == "{job_mode}"' in sidecar_src, f"sidecar_entrypoint.py missing --job-worker mode {job_mode!r}"


def test_market_sync_job_skips_when_lease_is_held(monkeypatch):
    from data_gateway import scheduler as sched
    import sentinel.lease_lock as lease_lock

    calls = {"body": 0, "released": 0}

    def _fake_acquire(*args, **kwargs):
        return {
            "acquired": False,
            "lease_name": "worker:market_sync",
            "owner_id": "test-worker",
            "holder": {"owner_id": "other-worker", "expires_at": "2999-01-01T00:00:00Z"},
        }

    monkeypatch.setattr(lease_lock, "acquire_worker_lease", _fake_acquire)
    monkeypatch.setattr(sched, "_run_market_sync_body", lambda: calls.__setitem__("body", calls["body"] + 1))
    monkeypatch.setattr(
        lease_lock,
        "release_worker_lease",
        lambda **kwargs: calls.__setitem__("released", calls["released"] + 1),
    )

    outcome = sched.sync_market_data_job()
    assert outcome["skipped"] is True
    assert outcome["reason"] == "market_sync_lease_held"
    assert calls["body"] == 0
    assert calls["released"] == 0


def test_market_sync_job_runs_and_releases_when_lease_is_free(monkeypatch):
    from data_gateway import scheduler as sched
    import sentinel.lease_lock as lease_lock

    calls = {"body": 0, "released": 0}
    monkeypatch.setattr(
        lease_lock,
        "acquire_worker_lease",
        lambda *args, **kwargs: {"acquired": True, "owner_id": "test-owner", "holder": None},
    )
    monkeypatch.setattr(sched, "_run_market_sync_body", lambda: calls.__setitem__("body", calls["body"] + 1) or "done")
    monkeypatch.setattr(
        lease_lock,
        "release_worker_lease",
        lambda **kwargs: calls.__setitem__("released", calls["released"] + 1),
    )

    assert sched.sync_market_data_job() == "done"
    assert calls["body"] == 1
    assert calls["released"] == 1


def test_market_sync_job_still_runs_when_lease_backend_fails(monkeypatch):
    from data_gateway import scheduler as sched
    import sentinel.lease_lock as lease_lock

    def _boom(*args, **kwargs):
        raise RuntimeError("database unavailable")

    calls = {"body": 0}
    monkeypatch.setattr(lease_lock, "acquire_worker_lease", _boom)
    monkeypatch.setattr(sched, "_run_market_sync_body", lambda: calls.__setitem__("body", calls["body"] + 1) or "ok")
    assert sched.sync_market_data_job() == "ok"
    assert calls["body"] == 1


def test_zero_volume_flat_bar_is_marked_as_synthetic_close():
    """零成交量且 OHLC 完全相同 = 数据源的收盘打印，必须打标，不能当成真实成交。"""
    from data_gateway.bar_validation import validate_bar_series

    now = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    bars = [
        {"date": "2026-12-08", "open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 0.0},
        {"date": "2026-12-09", "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "volume": 500.0},
    ]
    result = validate_bar_series(
        bars,
        interval="1d",
        market="us_equity",
        timezone_name="America/New_York",
        now_utc=now,
    )
    flags = {bar["date"]: bool(bar.get("synthetic_close")) for bar in result.valid_bars}
    assert flags == {"2026-12-08": True, "2026-12-09": False}

    provenance = _attach_provenance_contract(
        {"source": "test"}, bars=result.valid_bars, market="us_equity", currency="USD"
    )
    assert provenance["synthetic_close_count"] == 1
