"""Stage 1 regression tests: interval routing/normalization & unified annualization.

Covers Manual §1.1, §1.3, §11.1:
  - `POST /api/strategy-lab/verify` & `POST /api/strategy-lab/rd/run` fetch exact matching intervals
    for `1d`, `60m`/`1h`, `4h`/`240m`, and explicitly reject unsupported intervals (`15m`, `1m`, `1M`, `1wk`)
    with HTTP 422 instead of silently fetching daily bars and writing mislabeled reports.
  - Canonical parity: `1h == 60m` and `4h == 240m` produce identical normalized intervals,
    fetched series, StrategyVersions, and hashes.
  - `1M` (monthly) vs `1m` (1-minute) case separation across `quant_core.markets`,
    `local_market_store.normalize_snapshot_interval`, `gateway._contract_interval`, and `/api/backtest/run`.
  - Daily bars labeled as `4h` are rejected by `run_12_stage_validation` (Stage 1 `STAGE_1_INTERVAL_MISMATCH`)
    and `run_controlled_rd_discovery`.
  - Unified annualization across `quant_core.markets.periods_per_year_for`, `backtest.engine.prepare_backtest_frame`,
    `BacktestEngine.run_backtest`, `BacktestMetricsCalculator` (daily-equity comparative risk metrics +
    calendar-segment bar annualization), `verifier`, and `rd_loop`.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import numpy as np
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from api import strategy_lab as lab_api
from backtest.engine import BacktestEngine, prepare_backtest_frame
from data_gateway.gateway import _contract_interval, gateway
from database import SessionLocal, init_db
from main import app
from models.strategy_registry import StrategyValidationReport
from quant_core.markets import (
    annualization_policy_for,
    daily_periods_per_year_for,
    normalize_interval_token,
    periods_per_year_for,
    to_contract_interval,
)
from storage.local_market_store import normalize_snapshot_interval
from strategy_lab.indicators import periods_per_year_for as lab_periods_per_year_for
from strategy_lab.rd_loop import run_controlled_rd_discovery
from strategy_lab.verifier import run_12_stage_validation


def _make_daily_bars(n: int = 260, seed: int = 17) -> list[dict]:
    rng = np.random.default_rng(seed)
    day = datetime(2025, 1, 2, tzinfo=timezone.utc).date()
    price = 100.0
    out = []
    for i in range(n):
        while day.weekday() >= 5:
            day += timedelta(days=1)
        ret = float(rng.normal(0.0005, 0.012)) + 0.018 * float(np.sin(i / 6.0))
        o = price
        c = max(1.0, o * (1.0 + ret))
        h = max(o, c) * 1.006
        l = min(o, c) * 0.994
        out.append(
            {
                "date": day.isoformat(),
                "open": round(o, 4),
                "high": round(h, 4),
                "low": round(l, 4),
                "close": round(c, 4),
                "volume": 2_000_000.0,
                "is_closed": True,
                "closed": True,
            }
        )
        price = c
        day += timedelta(days=1)
    return out


def _make_4h_bars(n: int = 260, seed: int = 23) -> list[dict]:
    """Generate genuine US 4h session-aligned bars (09:30 240m & 13:30 150m per weekday)."""
    rng = np.random.default_rng(seed)
    day = datetime(2025, 4, 1, tzinfo=timezone.utc).date()
    price = 120.0
    out = []
    idx = 0
    while len(out) < n:
        while day.weekday() >= 5:
            day += timedelta(days=1)
        for hour, minute, bar_mins in ((9, 30, 240), (13, 30, 150)):
            if len(out) >= n:
                break
            ret = float(rng.normal(0.0003, 0.008)) + 0.014 * float(np.sin(idx / 5.0))
            o = price
            c = max(1.0, o * (1.0 + ret))
            h = max(o, c) * 1.004
            l = min(o, c) * 0.996
            label = f"{day.isoformat()} {hour:02d}:{minute:02d}"
            out.append(
                {
                    "date": label,
                    "label": label,
                    "open": round(o, 4),
                    "high": round(h, 4),
                    "low": round(l, 4),
                    "close": round(c, 4),
                    "volume": 900_000.0,
                    "bar_minutes": bar_mins,
                    "is_closed": True,
                    "closed": True,
                }
            )
            price = c
            idx += 1
        day += timedelta(days=1)
    return out


@pytest.mark.parametrize(
    "requested,expected_fetched,expected_canonical",
    [
        ("1d", "1d", "1d"),
        ("1D", "1d", "1d"),
        ("60m", "60m", "60m"),
        ("1h", "60m", "60m"),
        ("4h", "4h", "4h"),
        ("240m", "4h", "4h"),
    ],
)
def test_11_1_verify_fetches_matching_interval_never_daily_for_intraday(
    requested: str, expected_fetched: str, expected_canonical: str
):
    """Manual §11.1 probe converted to parameterized regression test."""
    def fake_historical(symbol, period="1y", interval="1d", **kwargs):
        return [{"requested_from_gateway": interval}]

    def fake_intraday(symbol, period="1y", interval="60m", **kwargs):
        return [{"requested_from_gateway": interval}], {}

    def observed(**kwargs):
        return {
            "fetched": kwargs["bars"][0]["requested_from_gateway"],
            "interval": kwargs["interval"],
        }

    with (
        patch.object(lab_api.gateway, "get_historical_bars", side_effect=fake_historical),
        patch.object(lab_api.gateway, "get_trend_bars", side_effect=fake_intraday),
        patch.object(lab_api, "run_12_stage_validation", side_effect=observed),
    ):
        res = lab_api.api_run_12_stage_verification(
            {"symbol": "SPY", "interval": requested, "strategy_id": "rsi_reversion"}
        )
        assert res["fetched"] == expected_fetched
        assert res["interval"] == expected_canonical


@pytest.mark.parametrize("unsupported", ["15m", "5m", "1m", "30m", "1wk", "1mo", "1M"])
def test_verify_and_rd_run_reject_unsupported_intervals_with_422(unsupported: str):
    """Unsupported intervals MUST return 422 UNSUPPORTED_INTERVAL and never write mislabeled reports."""
    init_db()
    client = TestClient(app)
    db = SessionLocal()
    try:
        before_reports = db.query(StrategyValidationReport).count()
    finally:
        db.close()

    with (
        patch.object(lab_api.gateway, "get_historical_bars", side_effect=AssertionError("must not fetch daily")),
        patch.object(lab_api.gateway, "get_trend_bars", side_effect=AssertionError("must not fetch intraday")),
    ):
        resp_v = client.post(
            "/api/strategy-lab/verify",
            json={"symbol": "SPY", "interval": unsupported, "strategy_id": "rsi_reversion"},
        )
        assert resp_v.status_code == 422
        assert resp_v.json()["detail"]["code"] == "UNSUPPORTED_INTERVAL"

        resp_rd = client.post(
            "/api/strategy-lab/rd/run",
            json={"symbol": "SPY", "interval": unsupported},
        )
        assert resp_rd.status_code == 422
        assert resp_rd.json()["detail"]["code"] == "UNSUPPORTED_INTERVAL"

    db = SessionLocal()
    try:
        assert db.query(StrategyValidationReport).count() == before_reports
    finally:
        db.close()


def test_rd_run_fetches_4h_bars_when_4h_requested():
    captured = {}

    def fake_intraday(symbol, period="6mo", interval="4h", **kwargs):
        captured["gateway_interval"] = interval
        return _make_4h_bars(260), {}

    def fake_rd(**kwargs):
        captured["rd_interval"] = kwargs["interval"]
        captured["bars_count"] = len(kwargs["bars"])
        return {"ok": True}

    with (
        patch.object(lab_api.gateway, "get_historical_bars", side_effect=AssertionError("daily must not be called")),
        patch.object(lab_api.gateway, "get_trend_bars", side_effect=fake_intraday),
        patch("strategy_lab.rd_loop.run_controlled_rd_discovery", side_effect=fake_rd),
    ):
        lab_api.api_rd_run_discovery({"symbol": "SPY", "interval": "240m"})
    assert captured["gateway_interval"] == "4h"
    assert captured["rd_interval"] == "4h"
    assert captured["bars_count"] == 260


def test_daily_only_endpoints_explicitly_reject_non_daily_interval():
    client = TestClient(app)
    for path, body in (
        ("/api/strategy-lab/arena/run", {"symbol": "SPY", "interval": "4h"}),
        ("/api/strategy-lab/factors/evaluate", {"symbol": "SPY", "interval": "4h"}),
        ("/api/backtest/cash-parking", {"symbol": "SPY", "interval": "4h"}),
    ):
        resp = client.post(path, json=body)
        assert resp.status_code == 422, f"{path} returned {resp.status_code}: {resp.text}"
        assert resp.json()["detail"]["code"] == "UNSUPPORTED_INTERVAL"


def test_http_verify_4h_and_240m_produce_identical_canonical_result():
    """Integration test via real FastAPI route + isolated DB: 4h and 240m produce identical canonical outputs."""
    init_db()
    client = TestClient(app)
    bars_4h = _make_4h_bars(260)

    def fake_trend(symbol, interval="4h", period="6mo", **kwargs):
        assert interval == "4h"
        return [dict(b) for b in bars_4h], {"interval": "4h"}

    with patch.object(gateway, "get_trend_bars", side_effect=fake_trend):
        r1 = client.post(
            "/api/strategy-lab/verify",
            json={"symbol": "SPY", "interval": "4h", "strategy_id": "rsi_reversion"},
        )
        r2 = client.post(
            "/api/strategy-lab/verify",
            json={"symbol": "SPY", "interval": "240m", "strategy_id": "rsi_reversion"},
        )

    assert r1.status_code == 200, r1.text
    assert r2.status_code == 200, r2.text
    b1, b2 = r1.json(), r2.json()
    assert b1["timeframe"] == "4h"
    assert b2["timeframe"] == "4h"
    assert b1["strategy_version_id"] == b2["strategy_version_id"]
    # Stage 1 must apply explicit 4h policy (240 bars, 25 OOS trades) rather than daily (200/20)
    s1_metrics = b1["stages"][0]["metrics"]
    assert s1_metrics["min_bars_required"] == 240
    assert s1_metrics["min_oos_trades_required"] == 25
    assert s1_metrics["periods_per_year"] == periods_per_year_for("US", "4h")
    assert s1_metrics["validation_inputs"]["bars_sha256"] == b2["stages"][0]["metrics"]["validation_inputs"]["bars_sha256"]


def test_daily_bars_claiming_4h_are_rejected_by_verifier_and_rd_loop():
    """Even direct Python callers passing daily bars labeled `4h` must be rejected."""
    init_db()
    daily_bars = _make_daily_bars(260)

    rep = run_12_stage_validation(
        symbol="SPY",
        bars=daily_bars,
        strategy_id="rsi_reversion",
        interval="4h",
    )
    assert rep["overall_status"] == "REJECTED"
    assert rep["core_10_passed"] is False
    assert "STAGE_1_INTERVAL_MISMATCH" in rep["failure_reasons"]
    assert rep["stages"][0]["status"] == "FAIL"

    with pytest.raises(ValueError, match="不匹配"):
        run_controlled_rd_discovery(symbol="SPY", bars=daily_bars, interval="4h")


def test_1M_monthly_and_1m_minute_are_never_confused():
    assert normalize_interval_token("1M") == "1mo"
    assert normalize_interval_token("1MO") == "1mo"
    assert normalize_interval_token("1m") == "1m"
    assert to_contract_interval("1M") == "1mo"
    assert to_contract_interval("1m") == "1m"
    assert to_contract_interval("60m") == "1h"
    assert to_contract_interval("240m") == "4h"
    assert _contract_interval("60m") == "1h"
    assert _contract_interval("240m") == "4h"
    assert _contract_interval("1M") == "1mo"
    assert _contract_interval("1m") == "1m"
    assert normalize_snapshot_interval("1M") == "1mo"
    assert normalize_snapshot_interval("1mo") == "1mo"
    assert normalize_snapshot_interval("1m") == "1m"
    assert normalize_snapshot_interval("15m") == "15m"
    assert periods_per_year_for("US", "1M") == 12
    assert periods_per_year_for("US", "1m") > 50_000


def test_annualization_is_unified_across_all_entrypoints_and_uses_calendar_segments():
    """Bug 3: `markets.py`, `engine.py`, `strategy_lab.indicators`, and backtest outputs MUST agree."""
    us_4h = periods_per_year_for("US", "4h")
    us_240m = periods_per_year_for("US", "240m")
    assert us_4h == us_240m
    # Must reflect real NYSE session segments (~500 bars/yr: 2/regular day + 1/early close),
    # NOT the legacy buggy 409 (floor) or 410 (round) approximations.
    assert us_4h not in (409, 410)
    assert 490 <= us_4h <= 510
    assert lab_periods_per_year_for("SPY", "4h") == us_4h

    bars_4h = _make_4h_bars(180)
    prep = prepare_backtest_frame("SPY", bars_4h, interval="4h")
    assert prep["periods_per_year"] == us_4h
    assert prep["df_all"].attrs["periods_per_year"] == us_4h

    bt = BacktestEngine.run_backtest(
        "SPY",
        bars_4h,
        strategy_id="rsi_reversion",
        interval="4h",
        closed_bars_only=False,
    )
    assert bt["success"] is True
    metrics = bt["metrics"]
    assert metrics["periods_per_year"] == us_4h
    assert metrics["bar_level_metrics"]["periods_per_year"] == us_4h
    # External comparative metrics on multi-day 4h series use daily-equity basis (252 US trading days)
    assert metrics["annualization_basis"] == "DAILY_EQUITY"
    assert metrics["comparative_risk_metrics"]["basis"] == "DAILY_EQUITY"
    assert metrics["comparative_risk_metrics"]["daily_periods_per_year"] == daily_periods_per_year_for("US") == 252
    assert metrics["sharpe_ratio"] == metrics["comparative_risk_metrics"]["sharpe_ratio"]

    policy = annualization_policy_for("US", "4h")
    assert policy["bar_periods_per_year"] == us_4h
    assert policy["daily_periods_per_year"] == 252
    assert policy["comparative_basis"] == "DAILY_EQUITY"
