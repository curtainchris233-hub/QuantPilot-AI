"""QP-015: one service clock for DST, lunch breaks, holidays and 24/7 crypto."""

from __future__ import annotations

from datetime import datetime, timezone

from services.market_calendar import get_all_live_market_sessions, get_live_market_session


def _at(y: int, m: int, d: int, hh: int, mm: int = 0) -> datetime:
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc)


def test_us_session_clock_handles_winter_and_summer_dst():
    winter_open = get_live_market_session("US", _at(2026, 1, 15, 14, 30))
    summer_open = get_live_market_session("US", _at(2026, 7, 15, 13, 30))
    assert winter_open["status"] == "OPEN"
    assert summer_open["status"] == "OPEN"
    assert winter_open["session_open_utc"] != summer_open["session_open_utc"]
    assert winter_open["timezone"] == summer_open["timezone"] == "America/New_York"

    winter_after = get_live_market_session("US", _at(2026, 1, 15, 21, 0))
    summer_after = get_live_market_session("US", _at(2026, 7, 15, 20, 0))
    assert winter_after["status"] == summer_after["status"] == "AFTER_HOURS"


def test_hk_and_cn_lunch_break_is_explicit_and_same_clock():
    for market in ("HK", "CN"):
        at_11 = get_live_market_session(market, _at(2026, 7, 15, 3, 0))
        at_noon = get_live_market_session(market, _at(2026, 7, 15, 4, 0))
        assert at_11["status"] == "OPEN"
        assert at_noon["status"] == "LUNCH_BREAK"
        assert at_noon["next_transition_kind"] == "RESUME"


def test_weekend_and_crypto_are_reported_without_guessing():
    saturday = _at(2026, 7, 18, 4, 0)
    assert get_live_market_session("US", saturday)["status"] == "CLOSED"
    assert get_live_market_session("CN", saturday)["status"] == "CLOSED"
    crypto = get_live_market_session("CRYPTO", saturday)
    assert crypto["status"] == "OPEN"
    assert crypto["calendar_mode"] == "24x7"


def test_all_market_snapshot_uses_identical_per_market_clock():
    fixed = _at(2026, 11, 19, 3, 0)
    snapshot = {row["market_code"]: row for row in get_all_live_market_sessions(fixed)}
    for market in ("US", "CN", "HK", "CRYPTO"):
        assert snapshot[market]["status"] == get_live_market_session(market, fixed)["status"]
        assert snapshot[market]["calendar_mode"]
