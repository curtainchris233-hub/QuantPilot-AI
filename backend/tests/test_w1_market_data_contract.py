"""W1: the bar contract auditor must catch every corruption it claims to catch.

Each test injects one real-world defect and asserts the specific code. This is the
"test the detector" layer: a checker that silently stops working would let broken data
into ratings while every downstream test still passed.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from data_gateway.bar_contract import audit_bars, summarize_matrix


def _daily(count: int = 30, *, start: datetime | None = None) -> list[dict]:
    start = start or datetime(2026, 10, 1, 0, 0, 0)
    bars = []
    for i in range(count):
        day = start + timedelta(days=i)
        base = 100.0 + i
        bars.append(
            {
                "date": day.strftime("%Y-%m-%d"),
                "open": base,
                "high": base + 2,
                "low": base - 2,
                "close": base + 1,
                "volume": 1_000_000,
            }
        )
    return bars


def _intraday(count: int = 20, *, interval_minutes: int = 240) -> list[dict]:
    start = datetime(2026, 12, 1, 9, 30, 0)
    bars = []
    cursor = start
    for i in range(count):
        base = 100.0 + i * 0.5
        bars.append(
            {
                "date": cursor.strftime("%Y-%m-%d %H:%M"),
                "open": base,
                "high": base + 1,
                "low": base - 1,
                "close": base + 0.5,
                "volume": 500_000,
                "is_closed": True,
            }
        )
        cursor = cursor + timedelta(minutes=interval_minutes)
    return bars


def _codes(result) -> set[str]:
    return {issue["code"] for issue in result["issues"]}


def test_healthy_daily_series_passes_with_only_a_flag_warning():
    result = audit_bars(_daily(), interval="1d", symbol="NVDA", market="us_equity")
    assert result["ok"] is True
    assert "MISSING_CLOSED_FLAG" in _codes(result)
    assert result["stats"]["bars"] == 30


def test_healthy_intraday_series_with_flags_passes():
    result = audit_bars(_intraday(), interval="4h", symbol="NVDA", market="us_equity")
    assert result["ok"] is True
    assert not _codes(result)


def test_empty_series_is_an_error_not_an_empty_result():
    result = audit_bars([], interval="1d")
    assert result["ok"] is False
    assert _codes(result) == {"EMPTY"}


def test_inverted_high_low_is_rejected():
    bars = _daily()
    bars[3]["high"], bars[3]["low"] = bars[3]["low"], bars[3]["high"]
    result = audit_bars(bars, interval="1d")
    assert result["ok"] is False
    assert "OHLC_INVALID" in _codes(result)


def test_duplicate_timestamp_is_rejected():
    bars = _daily()
    bars[5]["date"] = bars[4]["date"]
    result = audit_bars(bars, interval="1d")
    assert result["ok"] is False
    assert "DUPLICATE_TIMESTAMP" in _codes(result)


def test_out_of_order_series_is_rejected():
    bars = _daily()
    bars[2], bars[6] = bars[6], bars[2]
    result = audit_bars(bars, interval="1d")
    assert result["ok"] is False
    assert "UNSORTED" in _codes(result)


def test_daily_bars_labelled_four_hour_are_rejected():
    """The 'fake intraday' failure mode: a daily series must not pass as 4h."""
    result = audit_bars(_daily(), interval="4h")
    assert result["ok"] is False
    assert "INTERVAL_MISMATCH" in _codes(result)


def test_missing_closed_flag_on_intraday_is_an_error():
    bars = _intraday()
    for bar in bars:
        bar.pop("is_closed")
    result = audit_bars(bars, interval="4h")
    assert result["ok"] is False
    assert "MISSING_CLOSED_FLAG" in _codes(result)


def test_unclosed_daily_bar_is_an_error():
    bars = _daily()
    bars[-1]["is_closed"] = False
    result = audit_bars(bars, interval="1d")
    assert result["ok"] is False
    assert "UNCLOSED_BARS_PRESENT" in _codes(result)


def test_negative_volume_is_rejected():
    bars = _daily()
    bars[4]["volume"] = -1
    result = audit_bars(bars, interval="1d")
    assert result["ok"] is False
    assert "NEGATIVE_VOLUME" in _codes(result)


def test_non_positive_price_is_rejected():
    bars = _daily()
    bars[4]["close"] = 0.0
    bars[4]["low"] = -1.0
    result = audit_bars(bars, interval="1d")
    assert result["ok"] is False
    assert "NON_POSITIVE_PRICE" in _codes(result)


def test_missing_field_is_rejected():
    bars = _daily()
    bars[4].pop("high")
    result = audit_bars(bars, interval="1d")
    assert result["ok"] is False
    assert "MISSING_FIELD" in _codes(result)


def test_coverage_gap_is_a_warning_not_a_failure():
    bars = _daily()
    del bars[10:20]  # 10-day hole
    result = audit_bars(bars, interval="1d")
    assert "COVERAGE_GAP" in _codes(result)
    assert result["ok"] is True, "缺口要如实披露，但不该把数据判为不可用"


def test_summary_counts_errors_and_warnings():
    good = audit_bars(_daily(), interval="1d")
    bad = audit_bars(_daily(), interval="4h")
    summary = summarize_matrix([good, bad])
    assert summary["series"] == 2
    assert summary["passed"] == 1
    assert summary["failed"] == 1
    assert summary["errors"]


def test_four_hour_series_with_overnight_gaps_is_not_flagged():
    """Regression: a real 4h series has a 240-minute gap plus a long overnight gap.

    Judging by the median spacing would wrongly accuse the series of being daily bars.
    """
    bars = []
    cursor = datetime(2026, 12, 1, 9, 30, 0)
    for day in range(10):
        day_start = cursor + timedelta(days=day)
        for slot in range(2):
            ts = day_start + timedelta(hours=4 * slot)
            base = 100.0 + day + slot
            bars.append(
                {
                    "date": ts.strftime("%Y-%m-%d %H:%M"),
                    "open": base,
                    "high": base + 1,
                    "low": base - 1,
                    "close": base + 0.5,
                    "volume": 1000,
                    "is_closed": True,
                }
            )
    result = audit_bars(bars, interval="4h")
    assert "INTERVAL_MISMATCH" not in _codes(result)
    assert result["ok"] is True


def test_single_bar_cannot_claim_a_usable_period():
    result = audit_bars(_intraday(count=1), interval="4h")
    assert result["ok"] is False
    assert "INSUFFICIENT_HISTORY" in _codes(result)


def _hk_hourly_days(days: int = 10) -> list[dict]:
    """Hong Kong 60m bars: 09:30-12:00 + 13:00-16:00, i.e. a lunch break in the middle."""
    bars = []
    for day in range(days):
        base = datetime(2026, 11, 2, 9, 30, 0) + timedelta(days=day)
        for hour, minute in ((9, 30), (10, 30), (11, 30), (13, 30), (14, 30), (15, 30)):
            ts = base.replace(hour=hour, minute=minute)
            price = 100.0 + day + hour / 10.0
            bars.append(
                {
                    "date": ts.strftime("%Y-%m-%d %H:%M"),
                    "open": price,
                    "high": price + 1,
                    "low": price - 1,
                    "close": price + 0.5,
                    "volume": 1000,
                    "is_closed": True,
                }
            )
    return bars


def test_lunch_break_market_cannot_fake_a_4h_history():
    """W1/D1: 午休市场产生不了足够的 4h 桶时，必须报不可用，而不是交出一根 K 线。"""
    from data_gateway.bar_validation import (
        MIN_USABLE_4H_BARS,
        aggregate_60m_bars_to_4h_result,
        four_hour_unavailable_reason,
        has_usable_4h_history,
    )

    result = aggregate_60m_bars_to_4h_result(
        _hk_hourly_days(10), "Asia/Hong_Kong", market="hk_equity", require_closed=True
    )
    assert not has_usable_4h_history(result)
    assert len(result.bars) < MIN_USABLE_4H_BARS
    reason = four_hour_unavailable_reason(result)
    assert "4h" in reason and "不可用" in reason


def test_daily_bars_get_explicit_closed_flags(monkeypatch):
    """D2: daily bars must carry is_closed so no consumer has to guess during the session."""
    from data_gateway.gateway import gateway

    bars = [
        {"date": "2026-12-08", "open": 1, "high": 2, "low": 1, "close": 1.5, "volume": 10},
        {"date": "2099-01-01", "open": 1, "high": 2, "low": 1, "close": 1.5, "volume": 10},
    ]
    stamped = gateway._stamp_daily_closed_flags("NVDA", "1d", bars)
    assert stamped[0]["is_closed"] is True
    assert stamped[0]["closed"] is True
    assert stamped[1]["is_closed"] is False, "未来/未收盘的日线必须显式标记为未收盘"


def test_daily_get_bars_uses_historical_contract_and_preserves_closed_only(monkeypatch):
    """The unified accessor must not return None for non-intraday bars."""
    from data_gateway.gateway import gateway

    bars = [
        {
            "date": "2024-12-06",
            "open": 100.0,
            "high": 102.0,
            "low": 99.0,
            "close": 101.0,
            "volume": 1_000_000,
        }
    ]
    captured: dict[str, object] = {}

    def fake_historical(symbol: str, **kwargs):
        captured.update({"symbol": symbol, **kwargs})
        return [dict(bar) for bar in bars]

    monkeypatch.setattr(gateway, "get_historical_bars", fake_historical)

    result = gateway.get_bars(
        "NVDA",
        period="6mo",
        interval="1d",
        force_refresh=True,
        closed_only=True,
    )

    assert captured == {
        "symbol": "NVDA",
        "period": "6mo",
        "interval": "1d",
        "force_refresh": True,
        "closed_only": True,
    }
    assert result[0]["close"] == 101.0
    assert result[0]["is_closed"] is True
    assert result[0]["closed"] is True


def test_intraday_get_bars_drops_explicitly_open_bars_when_closed_only(monkeypatch):
    from data_gateway.gateway import gateway

    bars = [
        {
            "date": "2026-12-09T09:30:00+08:00",
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.5,
            "volume": 1000.0,
            "closed": True,
        },
        {
            "date": "2026-12-09T09:45:00+08:00",
            "open": 100.5,
            "high": 101.2,
            "low": 100.1,
            "close": 101.0,
            "volume": 500.0,
            "closed": False,
        },
    ]
    monkeypatch.setattr(gateway, "get_trend_bars", lambda *a, **k: (bars, {}))
    monkeypatch.setattr(
        gateway,
        "_audit_outgoing_bars",
        lambda _symbol, _interval, items: [dict(item) for item in items],
    )

    result = gateway.get_bars(
        "NVDA",
        period="3mo",
        interval="15m",
        closed_only=True,
    )

    assert [item["date"] for item in result] == ["2026-12-09T09:30:00+08:00"]


def test_open_daily_bar_is_excluded_from_ratings_input():
    """A partially formed daily bar must never reach the rating engine as a close."""
    from scoring.fusion import filter_closed_bars

    bars = [
        {"date": "2026-12-08", "close": 100.0, "is_closed": True},
        {"date": "2026-12-09", "close": 101.0, "is_closed": False},
    ]
    kept, dropped = filter_closed_bars(bars, "us_equity")
    assert [b["date"] for b in kept] == ["2026-12-08"]
    assert dropped == 1


def test_gateway_refuses_hard_invalid_series_but_allows_thin_history():
    """W1 §04: one contract for chart, scoring and backtest."""
    import pytest

    from data_gateway.gateway import gateway

    good = _daily(40)
    assert gateway._audit_outgoing_bars("NVDA", "1d", good) == good

    thin = _daily(5)
    assert gateway._audit_outgoing_bars("NEWIPO", "1d", thin) == thin, "新上市标的仍要能画图"

    broken = _daily(40)
    broken[7]["high"], broken[7]["low"] = broken[7]["low"], broken[7]["high"]
    with pytest.raises(ValueError) as excinfo:
        gateway._audit_outgoing_bars("NVDA", "1d", broken)
    assert "OHLC_INVALID" in str(excinfo.value)

    duplicated = _daily(40)
    duplicated[9]["date"] = duplicated[8]["date"]
    with pytest.raises(ValueError) as dup:
        gateway._audit_outgoing_bars("NVDA", "1d", duplicated)
    assert "DUPLICATE_TIMESTAMP" in str(dup.value)


def test_monthly_interval_is_not_treated_as_one_minute():
    """Regression: "1M" (monthly) and "1m" (minute) differ only by case."""
    from data_gateway.gateway import _contract_interval

    assert _contract_interval("1M") == "1mo"
    assert _contract_interval("1MO") == "1mo"
    assert _contract_interval("1m") == "1m"
    assert _contract_interval("1W") == "1wk"
