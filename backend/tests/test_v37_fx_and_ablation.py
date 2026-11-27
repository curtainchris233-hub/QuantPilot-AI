"""Comprehensive Offline Tests for `v3.7` PR-B:
`CNY`-Default Multi-Currency NAV & Zero-Residual FX Attribution + Orderflow ML Purged OOS Ablation.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any, Dict, List

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from main import app
from ml.ablation import run_orderflow_ablation_experiment
from ml.panel_builder import (
    AUGMENTED_FEATURE_COLS,
    FEATURE_COLS,
    ORDERFLOW_FEATURE_COLS,
    build_causal_feature_panel,
)
from security.service_auth import PUBLIC_READ_ROUTES
from services.fx_rates import (
    cross_rate,
    decompose_fx_position_pnl,
    serialize_fx_rates_anchor,
)
from storage.parquet_lake import normalize_bars_to_panel_df


def _synthetic_bars(n: int = 180, start_px: float = 100.0, seed: int = 7) -> List[Dict[str, Any]]:
    rng = np.random.default_rng(seed)
    out: List[Dict[str, Any]] = []
    d = date(2024, 1, 2)
    px = start_px
    for i in range(n):
        while d.weekday() >= 5:
            d += timedelta(days=1)
        ret = float(rng.normal(0.0012, 0.022)) + math.sin(i / 6.0) * 0.004
        nxt = max(5.0, px * (1.0 + ret))
        hi = max(px, nxt) * (1.0 + abs(float(rng.normal(0.006, 0.004))))
        lo = min(px, nxt) * (1.0 - abs(float(rng.normal(0.006, 0.004))))
        vol = float(1_000_000 * (1.0 + abs(float(rng.normal(0.0, 0.4)))))
        out.append(
            {
                "date": d.isoformat(),
                "open": round(px, 4),
                "high": round(hi, 4),
                "low": round(lo, 4),
                "close": round(nxt, 4),
                "volume": round(vol, 2),
            }
        )
        px = nxt
        d += timedelta(days=1)
    return out


def test_fx_cross_rate_symmetry_and_zero_residual_brinson_decomposition():
    """Verify exact cross-rate symmetry/transitivity and 0.00-residual Asset Alpha + FX P&L split."""
    entry_r = {"USD": 1.0, "CNY": 7.10, "HKD": 7.80, "USDT": 1.0}
    spot_r = {"USD": 1.0, "CNY": 7.25, "HKD": 7.78, "USDT": 1.0}

    for a in ("CNY", "USD", "HKD", "USDT"):
        for b in ("CNY", "USD", "HKD", "USDT"):
            assert cross_rate(a, b, spot_r) * cross_rate(b, a, spot_r) == pytest.approx(1.0, rel=1e-9)

    # Case 1: Buy 10 NVDA ($100 -> $110) when USD/CNY moves 7.10 -> 7.25, viewed in CNY
    # Cost CNY = 7,100.00; Spot Value CNY = 7,975.00; Total PnL = +875.00
    # Asset Alpha @ Spot FX = 10 * (110 - 100) * 7.25 = +725.00
    # FX Translation on Cost = 10 * 100 * (7.25 - 7.10) = +150.00
    d_cny = decompose_fx_position_pnl(
        quantity=10.0,
        entry_price=100.0,
        current_price=110.0,
        native_currency="USD",
        base_currency="CNY",
        spot_rates_per_usd=spot_r,
        entry_rates_per_usd=entry_r,
    )
    assert d_cny["fx_basis"] == "RECORDED_ENTRY_FX"
    assert d_cny["total_pnl_base"] == pytest.approx(875.0)
    assert d_cny["asset_alpha_pnl_base"] == pytest.approx(725.0)
    assert d_cny["fx_translation_pnl_base"] == pytest.approx(150.0)
    assert round(d_cny["asset_alpha_pnl_base"] + d_cny["fx_translation_pnl_base"], 2) == d_cny["total_pnl_base"]

    # Case 2: Same NVDA position viewed in USD -> FX PnL must be exactly 0.00
    d_usd = decompose_fx_position_pnl(
        quantity=10.0,
        entry_price=100.0,
        current_price=110.0,
        native_currency="USD",
        base_currency="USD",
        spot_rates_per_usd=spot_r,
        entry_rates_per_usd=entry_r,
    )
    assert d_usd["fx_basis"] == "SAME_CURRENCY"
    assert d_usd["fx_translation_pnl_base"] == 0.0
    assert d_usd["total_pnl_base"] == pytest.approx(100.0)

    # Case 3: Legacy pre-v3.7 holding without entry_fx_rates_per_usd -> honest SPOT_ASSUMED & 0.0 FX PnL
    d_legacy = decompose_fx_position_pnl(
        quantity=10.0,
        entry_price=100.0,
        current_price=110.0,
        native_currency="USD",
        base_currency="CNY",
        spot_rates_per_usd=spot_r,
        entry_rates_per_usd=None,
    )
    assert d_legacy["fx_basis"] == "SPOT_ASSUMED"
    assert d_legacy["fx_translation_pnl_base"] == 0.0
    assert d_legacy["total_pnl_base"] == pytest.approx(725.0)


def test_portfolio_and_fx_rates_api_cny_usd_hkd_views(monkeypatch):
    """Verify /api/market/fx-rates and /api/signals/portfolio?base_currency=CNY|USD|HKD convert mixed holdings accurately."""
    from api import signals as sig_api
    from database import SessionLocal, ensure_default_account, ensure_trading_tables
    from models.trade import PortfolioHolding
    import services.fx_rates as fx_mod

    assert "/api/market/fx-rates" in PUBLIC_READ_ROUTES

    spot_snap = {
        "rates_per_usd": {"USD": 1.0, "CNY": 7.20, "HKD": 7.80, "USDT": 1.0, "USDC": 1.0},
        "fx_quality": "LIVE",
        "sources": {"USD": "IDENTITY", "CNY": "mock", "HKD": "mock", "USDT": "mock"},
        "as_of": "2026-11-27T00:00:00Z",
    }
    monkeypatch.setattr(fx_mod, "get_units_per_usd_snapshot", lambda force_refresh=False: spot_snap)

    quotes_map = {
        "NVDA": {"price": 120.0, "currency": "USD", "quality_status": "LIVE", "updated_at": "2026-11-27T00:00:00Z"},
        "0700.HK": {"price": 400.0, "currency": "HKD", "quality_status": "LIVE", "updated_at": "2026-11-27T00:00:00Z"},
        "600519.SH": {"price": 1500.0, "currency": "CNY", "quality_status": "LIVE", "updated_at": "2026-11-27T00:00:00Z"},
    }
    monkeypatch.setattr(sig_api.gateway, "get_quote", lambda s, force_refresh=False: quotes_map.get(s, {"price": 0.0}))

    ensure_trading_tables()
    ensure_default_account()
    db = SessionLocal()
    try:
        db.query(PortfolioHolding).delete()
        entry_anchor = serialize_fx_rates_anchor({"USD": 1.0, "CNY": 7.00, "HKD": 7.80, "USDT": 1.0, "USDC": 1.0})
        db.add_all(
            [
                PortfolioHolding(symbol="NVDA", currency="USD", entry_fx_json=entry_anchor, quantity=10, avg_cost=100.0),
                PortfolioHolding(symbol="0700.HK", currency="HKD", entry_fx_json=entry_anchor, quantity=100, avg_cost=390.0),
                PortfolioHolding(symbol="600519.SH", currency="CNY", entry_fx_json=None, quantity=2, avg_cost=1400.0),
            ]
        )
        db.commit()
    finally:
        db.close()

    client = TestClient(app)
    r_fx = client.get("/api/market/fx-rates?base=CNY")
    assert r_fx.status_code == 200
    assert r_fx.json()["base_currency"] == "CNY"
    assert r_fx.json()["rates_to_base"]["USD"] == pytest.approx(7.20)

    r_cny = client.get("/api/signals/portfolio?base_currency=CNY")
    assert r_cny.status_code == 200
    pf_cny = r_cny.json()
    assert pf_cny["display_currency"] == "CNY"
    # Zero-residual invariant on portfolio aggregate AND every single holding
    assert round(pf_cny["asset_alpha_pnl"] + pf_cny["fx_translation_pnl"], 2) == pf_cny["total_unrealized_pnl"]
    for h in pf_cny["holdings"]:
        assert round(h["asset_alpha_pnl"] + h["fx_translation_pnl"], 2) == h["unrealized_pnl"]
        if h["symbol"] == "600519.SH":
            assert h["fx_basis"] == "SAME_CURRENCY"
            assert h["fx_translation_pnl"] == 0.0
        elif h["symbol"] == "NVDA":
            assert h["fx_basis"] == "RECORDED_ENTRY_FX"
            assert h["fx_translation_pnl"] > 0.0  # USD appreciated 7.00 -> 7.20 vs CNY!

    # Multi-FX precomputed views for instant UI switching
    assert set(pf_cny["multi_fx_views"].keys()) == {"CNY", "USD", "HKD"}
    assert pf_cny["multi_fx_views"]["CNY"]["total_nav"] == pytest.approx(pf_cny["multi_fx_views"]["USD"]["total_nav"] * 7.20, abs=0.2)


def test_orderflow_28_features_zero_lookahead_and_ablation_endpoint(monkeypatch):
    """Verify 28-feature panel has 0.0 future leakage, runs purged OOS ablation, and /api/predictions/ablation is reachable."""
    assert len(FEATURE_COLS) == 24
    assert len(ORDERFLOW_FEATURE_COLS) == 4
    assert len(AUGMENTED_FEATURE_COLS) == 28
    assert "/api/predictions/ablation" in PUBLIC_READ_ROUTES

    bars_nvda = _synthetic_bars(150, start_px=120.0, seed=11)
    bars_spy = _synthetic_bars(150, start_px=500.0, seed=22)

    df_a = normalize_bars_to_panel_df(
        {"NVDA": bars_nvda, "SPY": bars_spy},
        sector_map={"NVDA": "AI_SEMI", "SPY": "BROAD_ETF"},
    )
    feat_a = build_causal_feature_panel(df_a, include_orderflow=True)
    nvda_a = feat_a[feat_a["symbol"] == "NVDA"].reset_index(drop=True)
    assert all(c in nvda_a.columns for c in ORDERFLOW_FEATURE_COLS)

    # Violently mutate bars after index 110 -> all rows up to date[110] MUST match to 0.0!
    cutoff_date = bars_nvda[110]["date"]
    bars_nvda_mut = [
        dict(b) if i <= 110 else {**b, "open": b["open"] * 5.0, "high": b["high"] * 6.0, "low": b["low"] * 4.0, "close": b["close"] * 5.5, "volume": b["volume"] * 40.0}
        for i, b in enumerate(bars_nvda)
    ]
    df_b = normalize_bars_to_panel_df(
        {"NVDA": bars_nvda_mut, "SPY": bars_spy},
        sector_map={"NVDA": "AI_SEMI", "SPY": "BROAD_ETF"},
    )
    feat_b = build_causal_feature_panel(df_b, include_orderflow=True)
    nvda_b = feat_b[feat_b["symbol"] == "NVDA"].reset_index(drop=True)

    sub_a = nvda_a[nvda_a["date"] <= cutoff_date][ORDERFLOW_FEATURE_COLS].to_numpy()
    sub_b = nvda_b[nvda_b["date"] <= cutoff_date][ORDERFLOW_FEATURE_COLS].to_numpy()
    assert np.max(np.abs(sub_a - sub_b)) == 0.0

    # Run purged OOS ablation offline
    ab = run_orderflow_ablation_experiment(
        symbols=["NVDA", "AAPL"],
        horizon=10,
        bars_by_symbol={
            "NVDA": bars_nvda,
            "AAPL": _synthetic_bars(150, start_px=190.0, seed=33),
            "SPY": bars_spy,
        },
        persist_snapshot=False,
    )
    assert ab["available"] is True
    assert ab["embargo_days"] == 11
    assert ab["delta_source"] == "BAR_PROXY"
    assert ab["decision"] in ("PROMOTE_28F", "KEEP_24F")
    assert len(ab["orderflow_features"]) == 4

    # Verify FastAPI route `/api/predictions/ablation` is NOT shadowed by `/{symbol}`
    import ml.ablation as ab_mod

    monkeypatch.setattr(ab_mod, "get_or_compute_orderflow_ablation", lambda force_refresh=False: ab)
    client = TestClient(app)
    resp = client.get("/api/predictions/ablation")
    assert resp.status_code == 200
    assert resp.json()["available"] is True
    assert resp.json()["baseline_24f"]["feature_count"] == 24
    assert resp.json()["augmented_28f"]["feature_count"] == 28
