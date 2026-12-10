"""Comprehensive Offline Tests for `v3.7` PR-A:
Core-Satellite SMA200 Cash-Parking, 2D Parameter Robustness Plateau Heatmap & Monte Carlo Stress Suite.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any, Dict, List

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backtest.cash_parking import run_cash_parking_backtest
from backtest.robustness import (
    classify_parameter_grid_cells,
    run_2d_param_heatmap,
    run_monte_carlo_stress,
)
from main import app
from security.service_auth import PUBLIC_COMPUTE_ROUTES


def _make_bars(closes: List[float], start: date = date(2024, 1, 2)) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    d = start
    prev = closes[0]
    for c in closes:
        while d.weekday() >= 5:
            d += timedelta(days=1)
        o = prev + (c - prev) * 0.3
        hi = max(o, c) * 1.008
        lo = min(o, c) * 0.992
        out.append(
            {
                "date": d.isoformat(),
                "open": round(o, 4),
                "high": round(hi, 4),
                "low": round(lo, 4),
                "close": round(c, 4),
                "volume": 1_500_000.0,
            }
        )
        prev = c
        d += timedelta(days=1)
    return out


def test_cash_parking_sma200_gain_bear_defense_and_zero_lookahead():
    """Verify causal `t - 1` SMA200 cash parking lifts idle cash in bull ETF regime,
    stays in defensive cash in bear ETF regime, and exhibits 0.0 future look-ahead leakage."""
    n = 260
    # Satellite oscillates sideways for first 230 bars (largely flat under breakout_momentum) then rallies
    sat_closes = [100.0 + math.sin(i / 4.0) * 1.2 for i in range(230)] + [102.0 + i * 0.8 for i in range(30)]
    sat_bars = _make_bars(sat_closes)

    # Bull QQQ: steady uptrend so close > SMA200 after bar 200
    qqq_bull = _make_bars([350.0 * (1.0018 ** i) for i in range(n)])
    # Bear QQQ: steady downtrend so close < SMA200 throughout
    qqq_bear = _make_bars([500.0 * (0.9982 ** i) for i in range(n)])

    res_bull = run_cash_parking_backtest(
        mode="single",
        symbol="NVDA",
        bars=sat_bars,
        parking_symbol="QQQ",
        parking_bars=qqq_bull,
        strategy_id="breakout_momentum",
        sma_window=200,
    )
    assert res_bull["success"] is True
    assert res_bull["parking"]["sma_window_used"] == 200
    assert res_bull["attribution"]["parked_etf_days"] > 15
    assert res_bull["attribution"]["parked_total_return_pct"] > res_bull["attribution"]["unparked_return_pct"]

    res_bear = run_cash_parking_backtest(
        mode="single",
        symbol="NVDA",
        bars=sat_bars,
        parking_symbol="QQQ",
        parking_bars=qqq_bear,
        strategy_id="breakout_momentum",
        sma_window=200,
    )
    assert res_bear["success"] is True
    assert res_bear["attribution"]["parked_etf_days"] == 0
    assert res_bear["attribution"]["defensive_cash_days"] > 0

    # Forensic zero-lookahead check: violently mutate BOTH satellite and QQQ strictly after cutoff = 235
    cutoff = 235
    sat_mut = [dict(b) for b in sat_bars]
    qqq_mut = [dict(b) for b in qqq_bull]
    for idx in range(cutoff + 1, n):
        for b_arr, mult in ((sat_mut, 4.5), (qqq_mut, 0.25)):
            b_arr[idx]["open"] *= mult
            b_arr[idx]["high"] *= mult
            b_arr[idx]["low"] *= mult
            b_arr[idx]["close"] *= mult

    res_mut = run_cash_parking_backtest(
        mode="single",
        symbol="NVDA",
        bars=sat_mut,
        parking_symbol="QQQ",
        parking_bars=qqq_mut,
        strategy_id="breakout_momentum",
        sma_window=200,
    )
    for idx in range(cutoff + 1):
        a = res_bull["equity_curve"][idx]
        b = res_mut["equity_curve"][idx]
        assert a["date"] == b["date"]
        assert a["equity"] == b["equity"]
        assert a["unparked_equity"] == b["unparked_equity"]
        assert a["sleeve_state"] == b["sleeve_state"]


def test_rotation_cash_parking_top_k_and_zero_lookahead():
    """Verify multi-satellite Top-K momentum rotation + SMA200 parking and zero look-ahead."""
    n = 140
    # Sat A rallies first half then stalls; Sat B stalls first half then rallies; QQQ trends up
    sat_a = _make_bars([100.0 * (1.004 ** i) if i < 70 else 132.0 * (0.997 ** (i - 70)) for i in range(n)])
    sat_b = _make_bars([100.0 * (0.998 ** i) if i < 70 else 87.0 * (1.005 ** (i - 70)) for i in range(n)])
    qqq = _make_bars([400.0 * (1.0015 ** i) for i in range(n)])

    res = run_cash_parking_backtest(
        mode="rotation",
        satellite_bars_map={"NVDA": sat_a, "AAPL": sat_b},
        parking_symbol="QQQ",
        parking_bars=qqq,
        sma_window=100,
        top_k=2,
        rebalance_days=10,
    )
    assert res["success"] is True
    assert res["mode"] == "rotation"
    assert len(res["equity_curve"]) == n
    assert res["attribution"]["parked_total_return_pct"] >= res["attribution"]["unparked_return_pct"]

    # Mutate future after bar 105 -> bars <= 105 must be identical
    cutoff = 105
    sat_a_mut = [dict(b) if i <= cutoff else {**b, "close": b["close"] * 3.0} for i, b in enumerate(sat_a)]
    qqq_mut = [dict(b) if i <= cutoff else {**b, "close": b["close"] * 0.3} for i, b in enumerate(qqq)]
    res2 = run_cash_parking_backtest(
        mode="rotation",
        satellite_bars_map={"NVDA": sat_a_mut, "AAPL": sat_b},
        parking_symbol="QQQ",
        parking_bars=qqq_mut,
        sma_window=100,
        top_k=2,
        rebalance_days=10,
    )
    for idx in range(cutoff + 1):
        assert res["equity_curve"][idx]["equity"] == res2["equity_curve"][idx]["equity"]
        assert res["equity_curve"][idx]["sleeve_state"] == res2["equity_curve"][idx]["sleeve_state"]


def test_2d_plateau_classifier_rejects_isolated_overfit_spike():
    """Verify isolated lucky spike (Sharpe 2.8 surrounded by negative cells) is flagged ISOLATED_SPIKE
    while a smooth 3x3 region (Sharpe ~1.15) is classified ROBUST_PLATEAU and recommended."""
    sharpe = np.array(
        [
            [-0.4, -0.3, -0.5, 1.05, 1.12],
            [-0.2,  2.80, -0.4, 1.18, 1.22],
            [-0.5, -0.3, -0.2, 1.10, 1.15],
            [-0.4, -0.5, -0.3, -0.1,  0.10],
            [-0.6, -0.4, -0.5, -0.2, -0.1],
        ],
        dtype=float,
    )
    rets = sharpe * 12.0
    trades = np.full((5, 5), 14, dtype=int)
    valid = np.ones((5, 5), dtype=bool)

    scores, classes, _, _ = classify_parameter_grid_cells(sharpe, rets, trades, valid)
    # Row 1, Col 1 has highest raw Sharpe (2.80) but is an isolated overfit spike!
    assert classes[1][1] == "ISOLATED_SPIKE"
    # Row 1, Col 4 sits inside a smooth profitable neighborhood -> ROBUST_PLATEAU!
    assert classes[1][4] == "ROBUST_PLATEAU"
    assert scores[1][4] > 0.8


def test_monte_carlo_monotonic_fan_slippage_impact_and_bounds():
    """Verify Monte Carlo fan percentiles are strictly monotonic, higher slippage lowers p50 return,
    and >2000 simulations raises ValueError."""
    sample_trades = [
        {"pnl_pct": v}
        for v in [6.5, -3.2, 8.1, -2.8, 4.9, 11.2, -4.1, 3.6, -1.9, 7.4, 5.2, -3.0]
    ]
    mc_low_slip = run_monte_carlo_stress(
        trades=sample_trades,
        initial_capital=100000.0,
        n_sims=500,
        slippage_shock_bps=0.0,
        skip_prob=0.0,
        seed=42,
    )
    mc_high_slip = run_monte_carlo_stress(
        trades=sample_trades,
        initial_capital=100000.0,
        n_sims=500,
        slippage_shock_bps=35.0,
        skip_prob=0.0,
        seed=42,
    )
    assert mc_low_slip["success"] is True
    assert len(mc_low_slip["fan_curve"]) == 13
    for pt in mc_low_slip["fan_curve"]:
        assert pt["p5"] <= pt["p25"] <= pt["p50"] <= pt["p75"] <= pt["p95"]

    assert mc_high_slip["summary"]["p50_return_pct"] < mc_low_slip["summary"]["p50_return_pct"]
    assert sum(b["count"] for b in mc_low_slip["dd_histogram"]) == 500

    with pytest.raises(ValueError):
        run_monte_carlo_stress(trades=sample_trades, n_sims=5000)


def test_backtest_v37_fastapi_routes_and_public_compute_allowlist(monkeypatch):
    """Verify /cash-parking, /param-heatmap, and /monte-carlo FastAPI contracts and bounds."""
    from api import backtest as bt_api

    assert "/api/backtest/cash-parking" in PUBLIC_COMPUTE_ROUTES
    assert "/api/backtest/param-heatmap" in PUBLIC_COMPUTE_ROUTES
    assert "/api/backtest/monte-carlo" in PUBLIC_COMPUTE_ROUTES

    closes = [100.0 * (1.0025 ** i) + math.sin(i / 3.5) * 4.0 for i in range(160)]
    mock_bars = _make_bars(closes)

    monkeypatch.setattr(bt_api.gateway, "get_historical_bars", lambda sym, period="2y": mock_bars)
    client = TestClient(app)

    # 1. Cash parking endpoint
    r_cp = client.post(
        "/api/backtest/cash-parking",
        json={
            "mode": "single",
            "symbol": "NVDA",
            "parking_symbol": "QQQ",
            "strategy_id": "ma_trend_cross",
            "period": "1y",
            "closed_bars_only": False,
        },
    )
    assert r_cp.status_code == 200
    cp_body = r_cp.json()
    assert cp_body["success"] is True
    assert "attribution" in cp_body and len(cp_body["equity_curve"]) == 160

    # 2. 2D Parameter heatmap endpoint + oversize grid rejection
    r_hm = client.post(
        "/api/backtest/param-heatmap",
        json={
            "symbol": "NVDA",
            "strategy_id": "ma_trend_cross",
            "x_param": "fast_period",
            "x_values": [5, 10, 15],
            "y_param": "slow_period",
            "y_values": [25, 35, 45],
        },
    )
    assert r_hm.status_code == 200
    hm_body = r_hm.json()
    assert hm_body["success"] is True
    assert len(hm_body["cells"]) == 9

    r_hm_bad = client.post(
        "/api/backtest/param-heatmap",
        json={
            "symbol": "NVDA",
            "strategy_id": "ma_trend_cross",
            "x_values": list(range(2, 14)),  # 12 > 9 cap -> 400
            "y_values": [20, 30, 40],
        },
    )
    assert r_hm_bad.status_code == 400

    # 3. Monte Carlo endpoint
    r_mc = client.post(
        "/api/backtest/monte-carlo",
        json={
            "trades": [{"pnl_pct": 5.0}, {"pnl_pct": -2.0}, {"pnl_pct": 7.5}, {"pnl_pct": 3.1}, {"pnl_pct": -1.5}],
            "n_sims": 300,
            "slippage_shock_bps": 12.0,
        },
    )
    assert r_mc.status_code == 200
    assert r_mc.json()["success"] is True
    assert r_mc.json()["n_sims"] == 300
