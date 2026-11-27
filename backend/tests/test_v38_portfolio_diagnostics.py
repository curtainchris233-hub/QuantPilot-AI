"""Tests for v3.8 PR-A: Cross-Symbol Portfolio Risk Radar, Scenario Stress & Hedge Diagnostics."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, List

import numpy as np
from fastapi.testclient import TestClient

from config import settings
from main import app
from trading.portfolio_diagnostics import compute_portfolio_diagnostics


def _make_synthetic_bars() -> Dict[str, List[Dict[str, float]]]:
    rng = np.random.default_rng(42)
    n = 85
    start = date(2026, 5, 1)
    dates: List[str] = []
    cur = start
    while len(dates) < n:
        if cur.weekday() < 5:
            dates.append(cur.isoformat())
        cur += timedelta(days=1)

    mkt = rng.normal(0.0008, 0.011, size=n)
    semi_factor = mkt * 1.45 + rng.normal(0.0, 0.014, size=n)
    nvda_r = semi_factor + rng.normal(0.0, 0.0035, size=n)
    amd_r = semi_factor * 0.96 + rng.normal(0.0, 0.0038, size=n)
    hk_r = mkt * 0.45 + rng.normal(0.0003, 0.012, size=n)
    gld_r = -mkt * 0.18 + rng.normal(0.0004, 0.006, size=n)
    bil_r = np.full(n, 0.00018) + rng.normal(0.0, 0.0002, size=n)
    sh_r = -mkt * 0.99 + rng.normal(0.0, 0.0008, size=n)

    def _to_bars(rets: np.ndarray, p0: float) -> List[Dict[str, float]]:
        px = p0
        rows = []
        for idx, d_str in enumerate(dates):
            if idx > 0:
                px = max(1.0, px * (1.0 + float(rets[idx])))
            rows.append(
                {
                    "date": d_str,
                    "open": round(px * 0.996, 4),
                    "high": round(px * 1.008, 4),
                    "low": round(px * 0.992, 4),
                    "close": round(px, 4),
                    "volume": 1_000_000,
                }
            )
        return rows

    return {
        "SPY": _to_bars(mkt, 520.0),
        "NVDA": _to_bars(nvda_r, 130.0),
        "AMD": _to_bars(amd_r, 155.0),
        "0700.HK": _to_bars(hk_r, 380.0),
        "GLD": _to_bars(gld_r, 230.0),
        "BIL": _to_bars(bil_r, 91.5),
        "TLT": _to_bars(-mkt * 0.25 + rng.normal(0.0, 0.008, size=n), 92.0),
        "SH": _to_bars(sh_r, 42.0),
    }


def test_ledoit_wolf_correlation_psd_crowding_and_zero_residual_fx_stress():
    bars = _make_synthetic_bars()
    fx_snap = {
        "rates_per_usd": {"USD": 1.0, "CNY": 7.25, "HKD": 7.78, "USDT": 1.0, "USDC": 1.0},
        "fx_quality": "LIVE",
        "sources": {"CNY": "test", "HKD": "test", "USD": "IDENTITY"},
        "as_of": "2026-11-27T00:00:00Z",
    }

    res = compute_portfolio_diagnostics(
        base_currency="CNY",
        custom_items=[
            {"symbol": "NVDA", "weight_pct": 45},
            {"symbol": "AMD", "weight_pct": 30},
            {"symbol": "0700.HK", "weight_pct": 15},
            {"symbol": "SPY", "weight_pct": 10},
        ],
        bars_override=bars,
        fx_snapshot_override=fx_snap,
    )

    assert res["available"] is True
    assert res["display_currency"] == "CNY"
    assert res["source_mode"] == "CUSTOM_BASKET"
    assert res["summary"]["symbols_count"] == 4

    # 1. Symmetric unit-diagonal PSD correlation matrix
    grid = np.array(res["correlation_grid"], dtype=float)
    assert grid.shape == (4, 4)
    assert np.allclose(np.diag(grid), 1.0, atol=1e-6)
    assert np.allclose(grid, grid.T, atol=1e-6)
    eigvals = np.linalg.eigvalsh(grid)
    assert float(np.min(eigvals)) >= -1e-7

    # 2. Crowding pair detection catches NVDA x AMD high correlation
    crowding = res["crowding_pairs"]
    assert len(crowding) >= 1
    top_pair = crowding[0]
    assert {top_pair["symbol_a"], top_pair["symbol_b"]} == {"NVDA", "AMD"}
    assert top_pair["severity"] == "HIGH_CROWDING"
    assert top_pair["correlation"] >= 0.85
    assert res["summary"]["verdict"] == "CROWDED_CLUSTER"

    # 3. Exact zero-residual Asset + FX decomposition across all 4 scenarios & all 3 currencies
    assert len(res["stress_scenarios"]) == 4
    for sc in res["stress_scenarios"]:
        for ccy in ("CNY", "USD", "HKD"):
            view = sc["multi_fx"][ccy]
            reconstructed = round(view["asset_shock_pnl"] + view["fx_shock_pnl"], 2)
            assert reconstructed == view["total_shock_pnl"], (
                f"Residual mismatch in {sc['id']} ({ccy}): {reconstructed} != {view['total_shock_pnl']}"
            )
            eq_ccy = res["multi_fx_totals"][ccy]["total_equity"]
            assert round(eq_ccy + view["total_shock_pnl"], 2) == view["post_stress_nav"]

    # 4. skfolio HRP & Min-CVaR weights sum to ~100% and overweight NVDA (45%) gets TRIM recommendation
    hrp_sum = sum(p["hrp_target_weight_pct"] for p in res["positions"])
    cvar_sum = sum(p["min_cvar_target_weight_pct"] for p in res["positions"])
    assert 99.8 <= hrp_sum <= 100.2
    assert 99.8 <= cvar_sum <= 100.2
    nvda_row = next(p for p in res["positions"] if p["symbol"] == "NVDA")
    assert nvda_row["action"] == "TRIM"

    # 5. Hedge candidates: SPY is in basket, so SH carries explicit mirror-ETF mutex warning
    sh_cand = next(h for h in res["hedge_candidates"] if h["symbol"] == "SH")
    assert sh_cand["mirror_mutex_warning"] is not None
    assert "SPY" in sh_cand["mirror_mutex_warning"]


def test_portfolio_diagnostics_api_watchlist_fallback_and_public_isolation(monkeypatch):
    bars = _make_synthetic_bars()
    # Provide deterministic offline bars for default preview symbols too
    for sym in ("AAPL", "MSFT", "600519.SH", "BTC-USDT"):
        bars[sym] = bars["0700.HK"]

    from data_gateway.gateway import gateway

    monkeypatch.setattr(
        gateway,
        "get_historical_bars",
        lambda sym, period="6mo", interval="1d", **kw: bars.get(sym.upper(), bars["SPY"]),
    )

    client = TestClient(app)

    # 1. GET /api/trading/portfolio/diagnostics falls back cleanly to WATCHLIST_PREVIEW on fresh empty paper account
    r_get = client.get("/api/trading/portfolio/diagnostics?base_currency=CNY")
    assert r_get.status_code == 200
    body = r_get.json()
    assert body["available"] is True
    assert body["display_currency"] == "CNY"
    assert body["source_mode"] in ("WATCHLIST_PREVIEW", "HOLDINGS")
    assert "CNY" in body["multi_fx_totals"]

    # 2. POST custom basket works and rejects < 2 items
    r_bad = client.post("/api/trading/portfolio/diagnostics", json={"items": [{"symbol": "NVDA", "weight_pct": 100}]})
    assert r_bad.status_code == 400

    r_post = client.post(
        "/api/trading/portfolio/diagnostics",
        json={
            "base_currency": "HKD",
            "items": [
                {"symbol": "NVDA", "weight_pct": 60},
                {"symbol": "GLD", "weight_pct": 40},
            ],
        },
    )
    assert r_post.status_code == 200
    p_body = r_post.json()
    assert p_body["available"] is True
    assert p_body["source_mode"] == "CUSTOM_BASKET"
    assert p_body["display_currency"] == "HKD"

    # 3. Gateway public visitor cannot read private holdings (forced public_only=True -> WATCHLIST_PREVIEW)
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "test-secret-v38")
    r_pub = client.get(
        "/api/trading/portfolio/diagnostics?base_currency=USD",
        headers={
            "X-QuantPilot-Service-Secret": "test-secret-v38",
            "X-QuantPilot-User-Role": "public",
        },
    )
    assert r_pub.status_code == 200
    assert r_pub.json()["source_mode"] == "WATCHLIST_PREVIEW"
