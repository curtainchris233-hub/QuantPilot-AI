"""QuantPilot 2.0 Phase 0 Quant Integrity Suite (V-01, V-03, V-06, V-07, V-08).

Covers:
1. V-08: `POST /api/signals/confirm-order` unconditionally returns HTTP 410 Gone (`ENDPOINT_RETIRED`)
   and performs zero writes to `SimulatedAccount` / `PortfolioHolding` / `SimulatedOrder`.
2. V-08: `cash_parking.py` and `robustness.py` route execution costs through unified
   `backend/backtest/execution_model.py` (no hardcoded `$1 + 5bps` bypass).
3. V-03: Stage 11 `is_forward_origin` / `filter_forward_shadow_orders` /
   `evaluate_stage11_shadow_orders` strictly exclude `BACKFILL` and `REPLAY` orders.
4. V-01: `evaluate_validation_integrity` downgrades `VALIDATED` records with mismatched
   `code_hash` or `indicator_manifest_hash` (e.g., legacy `rsi_reversion@v2`) to
   `REVOKED_NON_REPRODUCIBLE`.
"""

from __future__ import annotations

import ast
import math
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

import database
from backtest.cash_parking import run_cash_parking_backtest
from backtest.execution_model import EXECUTION_MODEL_VERSION, resolve_market_execution_spec
from backtest.robustness import run_2d_param_heatmap, run_monte_carlo_stress
from main import app
from models.trade import PortfolioHolding, SimulatedAccount, SimulatedOrder
from strategy_lab.verifier import (
    REVOKED_NON_REPRODUCIBLE_STATUS,
    compute_indicator_manifest_hash,
    evaluate_stage11_shadow_orders,
    evaluate_validation_integrity,
    filter_forward_shadow_orders,
    is_forward_origin,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_bars(closes: List[float], start: date = date(2024, 1, 2)) -> List[Dict[str, Any]]:
    bars: List[Dict[str, Any]] = []
    d = start
    prev = closes[0]
    for close in closes:
        while d.weekday() >= 5:
            d += timedelta(days=1)
        open_px = prev + (close - prev) * 0.25
        bars.append(
            {
                "date": d.isoformat(),
                "open": round(open_px, 4),
                "high": round(max(open_px, close) * 1.008, 4),
                "low": round(min(open_px, close) * 0.992, 4),
                "close": round(close, 4),
                "volume": 2_000_000.0,
            }
        )
        prev = close
        d += timedelta(days=1)
    return bars


# ---------------------------------------------------------------------------
# 1. V-08: Legacy POST /api/signals/confirm-order permanently returns 410 Gone
# ---------------------------------------------------------------------------


def test_v08_confirm_order_returns_410_gone_with_zero_ledger_writes():
    database.init_db()
    client = TestClient(app)

    db = database.SessionLocal()
    try:
        acc = db.query(SimulatedAccount).first()
        if acc is None:
            acc = SimulatedAccount(cash=100_000.0, base_currency="USD")
            db.add(acc)
        acc.cash = 100_000.0
        db.query(PortfolioHolding).delete()
        db.query(SimulatedOrder).delete()
        db.commit()
    finally:
        db.close()

    resp = client.post(
        "/api/signals/confirm-order",
        json={
            "symbol": "NVDA",
            "side": "BUY",
            "shares": 10,
            "price": 150.0,
            "idempotency_key": "v2-phase0-retired-check",
        },
    )
    assert resp.status_code == 410, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "ENDPOINT_RETIRED"
    assert "execution_model.py" in detail["message"]

    db = database.SessionLocal()
    try:
        assert db.query(SimulatedAccount).first().cash == pytest.approx(100_000.0)
        assert db.query(PortfolioHolding).count() == 0
        assert db.query(SimulatedOrder).count() == 0
    finally:
        db.close()

    # AST hygiene: `backend/api/signals.py` must not define legacy `$1 + 5bps` constants
    signals_src = (REPO_ROOT / "backend" / "api" / "signals.py").read_text(encoding="utf-8")
    tree = ast.parse(signals_src)
    assigned_names = {
        target.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    assert "COMMISSION_PER_ORDER" not in assigned_names
    assert "SLIPPAGE_PCT" not in assigned_names


# ---------------------------------------------------------------------------
# 2. V-08: cash_parking.py & robustness.py route through execution_model.py
# ---------------------------------------------------------------------------


def test_v08_cash_parking_routes_through_execution_model_market_rules():
    """HK parking ETF (`2800.HK`) incurs materially higher friction than US ETF (`QQQ`) via `execution_model.py`."""
    n = 260
    sat_closes = [100.0 + math.sin(i / 4.0) * 1.2 for i in range(230)] + [102.0 + i * 0.8 for i in range(30)]
    sat_bars = _make_bars(sat_closes)
    bull_etf = _make_bars([350.0 * (1.0018 ** i) for i in range(n)])

    res_us = run_cash_parking_backtest(
        mode="single",
        symbol="NVDA",
        bars=sat_bars,
        parking_symbol="QQQ",
        parking_bars=bull_etf,
        strategy_id="breakout_momentum",
        sma_window=200,
    )
    res_hk = run_cash_parking_backtest(
        mode="single",
        symbol="NVDA",
        bars=sat_bars,
        parking_symbol="2800.HK",
        parking_bars=bull_etf,
        strategy_id="breakout_momentum",
        sma_window=200,
    )

    assert res_us["success"] is True and res_hk["success"] is True
    assert res_us["parking"]["execution_model"] == EXECUTION_MODEL_VERSION
    assert res_hk["parking"]["execution_model"] == EXECUTION_MODEL_VERSION
    assert res_us["parking"]["parking_switches"] > 0
    assert res_hk["parking"]["parking_switches"] == res_us["parking"]["parking_switches"]
    # HK stamp duty (0.1085% each side) + higher base slippage (8bps) + HKD 15 min comm > US QQQ!
    assert res_hk["parking"]["switching_cost_total"] > res_us["parking"]["switching_cost_total"]

    # Rotation mode also stamps and uses `execution_model.py` (2x cost_multiplier strictly raises switching cost)
    sat_a = _make_daily_rot = _make_bars([100.0 * (1.004 ** i) if i < 70 else 132.0 * (0.997 ** (i - 70)) for i in range(140)])
    sat_b = _make_bars([100.0 * (0.998 ** i) if i < 70 else 87.0 * (1.005 ** (i - 70)) for i in range(140)])
    qqq = _make_bars([400.0 * (1.0015 ** i) for i in range(140)])

    rot_1x = run_cash_parking_backtest(
        mode="rotation",
        satellite_bars_map={"NVDA": sat_a, "AAPL": sat_b},
        parking_symbol="QQQ",
        parking_bars=qqq,
        sma_window=100,
        cost_multiplier=1.0,
    )
    rot_2x = run_cash_parking_backtest(
        mode="rotation",
        satellite_bars_map={"NVDA": sat_a, "AAPL": sat_b},
        parking_symbol="QQQ",
        parking_bars=qqq,
        sma_window=100,
        cost_multiplier=2.0,
    )
    assert rot_1x["parking"]["execution_model"] == EXECUTION_MODEL_VERSION
    assert rot_2x["parking"]["switching_cost_total"] > rot_1x["parking"]["switching_cost_total"]


def test_v08_robustness_routes_defaults_through_execution_model():
    """`run_2d_param_heatmap` and `run_monte_carlo_stress` derive market cost defaults from `execution_model.py`."""
    bars = _make_bars([100.0 * (1.002 ** i) + math.sin(i / 4.0) * 3.0 for i in range(160)])

    hm_hk = run_2d_param_heatmap(
        symbol="0700.HK",
        bars=bars,
        strategy_id="ma_trend_cross",
        x_param="fast_period",
        x_values=[5, 10],
        y_param="slow_period",
        y_values=[25, 35],
        closed_bars_only=False,
    )
    hk_spec = resolve_market_execution_spec("0700.HK")
    assert hm_hk["execution_model"] == EXECUTION_MODEL_VERSION
    assert hm_hk["execution_cost_spec"]["market"] == "HK"
    assert hm_hk["execution_cost_spec"]["commission_per_trade"] == pytest.approx(hk_spec.min_commission)
    assert hm_hk["execution_cost_spec"]["slippage_pct"] == pytest.approx(hk_spec.base_slippage_pct)

    sample_trades = [{"symbol": "0700.HK", "pnl_pct": v} for v in [5.0, -2.5, 6.2, -1.8, 4.1, 3.3]]
    mc_hk = run_monte_carlo_stress(trades=sample_trades, n_sims=100, seed=7)
    assert mc_hk["success"] is True
    assert mc_hk["stress_params"]["execution_model"] == EXECUTION_MODEL_VERSION
    assert mc_hk["stress_params"]["market"] == "HK"
    # Derived from `hk_spec.base_slippage_pct * 2 * 10000` (16.0 bps), not hardcoded 10.0 bps
    assert mc_hk["stress_params"]["slippage_shock_bps"] == pytest.approx(hk_spec.base_slippage_pct * 2.0 * 10000.0)


# ---------------------------------------------------------------------------
# 3. V-03: Stage 11 strictly excludes BACKFILL & REPLAY execution origins
# ---------------------------------------------------------------------------


def test_v03_stage11_excludes_backfill_and_replay_orders():
    assert is_forward_origin("FORWARD") is True
    assert is_forward_origin("forward") is True
    assert is_forward_origin("  FORWARD  ") is True
    assert is_forward_origin("BACKFILL") is False
    assert is_forward_origin("REPLAY") is False
    assert is_forward_origin(None) is False
    assert is_forward_origin("") is False
    assert is_forward_origin("MANUAL") is False

    mixed_orders = [
        *[
            {"id": i, "action": "SELL_EXIT", "pnl": 120.0, "execution_origin": "BACKFILL"}
            for i in range(1, 15)
        ],
        *[
            {"id": 100 + i, "action": "SELL_EXIT", "pnl": 85.0, "execution_origin": "REPLAY"}
            for i in range(1, 6)
        ],
        *[
            {"id": 200 + i, "action": "SELL_EXIT", "pnl": 95.0, "execution_origin": "FORWARD"}
            for i in range(1, 4)
        ],
    ]
    forward, excluded = filter_forward_shadow_orders(mixed_orders)
    assert len(forward) == 3
    assert len(excluded) == 19

    # Even with 22 total closed trades over 20 days, only 3 are FORWARD (<10) -> Stage 11 MUST NOT pass!
    stage11_blocked = evaluate_stage11_shadow_orders(
        mixed_orders, elapsed_days=20.0, min_days=14, min_trades=10
    )
    assert stage11_blocked["passed"] is False
    assert stage11_blocked["closed_forward_trades"] == 3
    assert stage11_blocked["backfill_excluded_count"] == 14
    assert stage11_blocked["replay_excluded_count"] == 5
    assert stage11_blocked["backfill_contaminated"] is True

    # Pure FORWARD orders meeting >=14 days and >=10 closed trades qualify cleanly
    pure_forward = [
        {"id": i, "action": "SELL_EXIT", "pnl": 75.0, "execution_origin": "FORWARD"}
        for i in range(1, 12)
    ]
    stage11_ok = evaluate_stage11_shadow_orders(
        pure_forward, elapsed_days=15.0, min_days=14, min_trades=10
    )
    assert stage11_ok["passed"] is True
    assert stage11_ok["status"] == "PASS"
    assert stage11_ok["closed_forward_trades"] == 11
    assert stage11_ok["excluded_orders_count"] == 0


# ---------------------------------------------------------------------------
# 4. V-01: Code-hash & indicator-hash mismatch revokes VALIDATED records
# ---------------------------------------------------------------------------


def test_v01_mismatched_code_or_indicator_hash_revokes_validated_record():
    current_ind_hash = compute_indicator_manifest_hash()
    assert len(current_ind_hash) == 64

    # Legacy `rsi_reversion@v2` record produced before Wilder RSI fix -> code_hash & indicator_hash mismatch
    legacy_rsi_v2 = {
        "version_tag": "rsi_reversion@v2-80fb5b17276b",
        "lifecycle_state": "VALIDATED",
        "code_hash": "80fb5b17276b0000000000000000000000000000000000000000000000000000",
        "indicator_manifest_hash": "1111111111111111111111111111111111111111111111111111111111111111",
    }
    revoked = evaluate_validation_integrity(
        legacy_rsi_v2,
        current_code_hash="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        current_indicator_hash=current_ind_hash,
    )
    assert revoked["reproducible"] is False
    assert revoked["revoked"] is True
    assert revoked["status"] == REVOKED_NON_REPRODUCIBLE_STATUS
    assert revoked["effective_status"] == "REVOKED_NON_REPRODUCIBLE"
    assert "CODE_HASH_MISMATCH" in revoked["mismatch_reasons"]
    assert "INDICATOR_MANIFEST_HASH_MISMATCH" in revoked["mismatch_reasons"]

    # Matching code_hash but mismatched indicator_manifest_hash -> STILL revoked!
    ind_drift_rec = {
        "lifecycle_state": "VALIDATED",
        "code_hash": "a" * 64,
        "indicator_manifest_hash": "b" * 64,
    }
    revoked_ind = evaluate_validation_integrity(
        ind_drift_rec,
        current_code_hash="a" * 64,
        current_indicator_hash=current_ind_hash,
    )
    assert revoked_ind["revoked"] is True
    assert revoked_ind["effective_status"] == "REVOKED_NON_REPRODUCIBLE"
    assert revoked_ind["mismatch_reasons"] == ["INDICATOR_MANIFEST_HASH_MISMATCH"]

    # Matching BOTH code_hash and indicator_manifest_hash -> stays VALIDATED & reproducible!
    fresh_rec = {
        "lifecycle_state": "VALIDATED",
        "code_hash": "c" * 64,
        "indicator_manifest_hash": current_ind_hash,
    }
    verified = evaluate_validation_integrity(
        fresh_rec,
        current_code_hash="c" * 64,
        current_indicator_hash=current_ind_hash,
    )
    assert verified["reproducible"] is True
    assert verified["revoked"] is False
    assert verified["effective_status"] == "VALIDATED"
    assert verified["mismatch_reasons"] == []
