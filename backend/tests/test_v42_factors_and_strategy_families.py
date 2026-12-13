"""Milestone M2 (`v4.2.0`) Test Suite: Clean-Room Causal Factor Engine & 8 Strategy Families.

Covers:
1. Qlib-style `ts_*` / `cs_*` operators, flat-series safety, and `audit_factor_causality` (`0` leakage across all 12 factors).
2. Executable `NEXT_OPEN` `IC` / `RankIC` / `ICIR` / Newey-West `HAC t-stat` / Cost-Adjusted Spread & Cross-Sectional Panel IC.
3. All 8 Priority Quantitative Strategy Families (`13` strategies), `Chanlun` `strict`/`practical`/`loose` presets,
   PIT `PEAD` (`earnings_surprise` & catalyst gap), and Spot-First `CryptoFundingLiquidity` (`funding_rate` overheat guard),
   plus 2D Parameter Plateau grids for every new strategy.
4. Stage 1 `applicable_markets` cross-market guard (`STAGE_1_MARKET_NOT_APPLICABLE`).
5. End-to-end `run_8_family_benchmark_arena` + `/api/strategy-lab/{factors,factors/evaluate,families,arena/run}` + RBAC gate.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import Any, Dict, List

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from backtest.robustness import run_2d_param_heatmap
from backtest.strategies import (
    ChanlunStructureStrategy,
    CryptoFundingLiquidityStrategy,
    PostEarningsAnnouncementDriftStrategy,
    get_available_strategies,
    list_strategy_families,
)
from database import init_db
from main import app
from strategy_lab.factors import (
    FACTOR_CATALOG,
    audit_factor_causality,
    compute_factor_frame,
    cs_rank,
    cs_zscore,
    evaluate_cross_sectional_panel_factors,
    evaluate_factor_ic_suite,
    list_factor_catalog,
    ts_argmax,
    ts_argmin,
    ts_corr,
    ts_decay_linear,
    ts_delay,
    ts_delta,
    ts_max,
    ts_mean,
    ts_min,
    ts_rank,
    ts_std,
    ts_zscore,
)
from strategy_lab.family_arena import run_8_family_benchmark_arena
from strategy_lab.verifier import run_12_stage_validation, run_lookahead_and_stability_audit


def _make_synthetic_bars(
    n: int = 560,
    *,
    seed: int = 42,
    drift: float = 0.0012,
    cycle_period: float = 52.0,
    cycle_amp: float = 0.011,
    include_pit_cols: bool = False,
) -> List[Dict[str, Any]]:
    rng = np.random.default_rng(seed)
    price = 100.0
    start_dt = datetime(2023, 1, 2)
    bars: List[Dict[str, Any]] = []
    for i in range(n):
        dt = start_dt + timedelta(days=i)
        cyc = cycle_amp * math.sin(2.0 * math.pi * i / cycle_period)
        shock = float(rng.normal(0.0, 0.006))
        ret = drift + cyc + shock
        open_p = price * (1.0 + 0.25 * shock)
        close_p = max(5.0, price * (1.0 + ret))
        high_p = max(open_p, close_p) * (1.0 + abs(float(rng.normal(0.004, 0.002))))
        low_p = min(open_p, close_p) * (1.0 - abs(float(rng.normal(0.004, 0.002))))
        vol = 1_500_000.0 * (1.0 + 0.5 * abs(cyc) * 40.0 + abs(shock) * 20.0)
        row: Dict[str, Any] = {
            "date": dt.strftime("%Y-%m-%d"),
            "time": dt.strftime("%Y-%m-%d"),
            "open": round(open_p, 4),
            "high": round(high_p, 4),
            "low": round(low_p, 4),
            "close": round(close_p, 4),
            "volume": round(vol, 2),
            "is_closed": True,
        }
        if include_pit_cols:
            row["earnings_surprise"] = 0.08 if (i % 63 == 25 and cyc > 0) else (-0.06 if (i % 63 == 55 and cyc < 0) else 0.0)
            row["funding_rate"] = round(0.0001 + 0.0008 * math.sin(2.0 * math.pi * i / 30.0), 6)
            row["taker_buy_ratio"] = round(0.50 + 0.14 * math.sin(2.0 * math.pi * i / cycle_period), 4)
        bars.append(row)
        price = close_p
    return bars


def test_causal_factor_operators_flat_series_safety_and_zero_leakage():
    bars = _make_synthetic_bars(240, include_pit_cols=True)
    catalog = list_factor_catalog()
    assert len(catalog) == 12
    assert set(f["factor_id"] for f in catalog) == set(FACTOR_CATALOG.keys())

    # 1) Prefix-truncation invariance proof across ALL 12 clean-room factors
    audit = audit_factor_causality(bars, sample_points=6, tol=1e-9)
    assert audit["passed"] is True, f"Causal factor leak detected: {audit}"
    assert audit["leaks_count"] == 0
    assert audit["checked_factors_count"] == 12

    # 2) Flat-series zero-variance safety (no +/-inf or crashes)
    flat_bars = [
        {
            "date": f"2025-01-{(i % 28) + 1:02d}",
            "open": 50.0,
            "high": 50.0,
            "low": 50.0,
            "close": 50.0,
            "volume": 1000.0,
            "is_closed": True,
        }
        for i in range(90)
    ]
    flat_df = compute_factor_frame(flat_bars)
    assert flat_df.shape == (90, 12)
    assert not np.isinf(flat_df.to_numpy(dtype=np.float64)).any()

    # 3) Unit check Qlib-style ts_* & cs_* primitives
    s = pd.Series([1.0, 2.0, 4.0, 3.0, 5.0, 6.0, 2.0, 8.0])
    assert ts_delay(s, 2).iloc[3] == 2.0
    assert ts_delta(s, 1).iloc[2] == 2.0
    assert round(float(ts_mean(s, 3).iloc[2]), 8) == round((1.0 + 2.0 + 4.0) / 3.0, 8)
    assert ts_min(s, 3).iloc[6] == 2.0
    assert ts_max(s, 3).iloc[7] == 8.0
    assert ts_argmax(s, 3).iloc[7] == 1.0
    assert ts_argmin(s, 3).iloc[6] == 1.0
    assert 0.0 <= float(ts_rank(s, 4).iloc[7]) <= 1.0
    assert ts_std(pd.Series([5.0] * 10), 4).iloc[-1] == 0.0
    assert ts_corr(pd.Series([5.0] * 10), s.iloc[:8].reindex(range(10), fill_value=1.0), 4).iloc[-1] == 0.0
    assert np.isfinite(ts_decay_linear(s, 3).iloc[-1])
    assert np.isfinite(ts_zscore(s, 4).iloc[-1])

    panel = pd.DataFrame({"A": [10.0, 20.0], "B": [20.0, 20.0], "C": [30.0, 20.0]})
    ranked = cs_rank(panel)
    zpanel = cs_zscore(panel)
    assert list(ranked.iloc[0].round(2)) == [0.33, 0.67, 1.0]
    assert list(zpanel.iloc[1]) == [0.0, 0.0, 0.0]  # flat cross-section -> 0.0


def test_factor_ic_suite_and_cross_sectional_panel_evaluation():
    bars_nvda = _make_synthetic_bars(280, seed=11, drift=0.0018, cycle_period=48.0, include_pit_cols=True)
    res = evaluate_factor_ic_suite("NVDA", bars_nvda, horizon=5, cost_bps=10.0)
    assert res["success"] is True
    assert res["symbol"] == "NVDA"
    assert res["market"] == "US"
    assert res["causality_audit"]["passed"] is True
    assert len(res["factors"]) == 12

    by_id = {f["factor_id"]: f for f in res["factors"]}
    # Crypto-only factor must be cleanly flagged NOT_APPLICABLE on US equity
    assert by_id["alpha_crypto_funding_flow"]["applicable_to_market"] is False
    assert by_id["alpha_crypto_funding_flow"]["verdict"] == "NOT_APPLICABLE"
    # TSMOM should have valid numeric RankIC, ICIR, HAC t-stat, and turnover autocorrelation
    tsmom_row = by_id["alpha_tsmom_vol_scaled"]
    assert tsmom_row["rank_ic"] is not None
    assert tsmom_row["icir"] is not None
    assert tsmom_row["hac_t_stat"] is not None
    assert tsmom_row["top_bottom_net_ann_pct"] is not None
    assert res["research_only"] and "借券" in "".join(res["disclosures_zh"])
    applicable = sum(r["applicable_to_market"] for r in res["factors"])
    assert tsmom_row["spread_p_bonferroni"] == min(1.0, tsmom_row["p_value"] * applicable)
    assert by_id["alpha_crypto_funding_flow"]["spread_p_bonferroni"] is None

    # Cross-sectional panel RankIC across 4 symbols
    panel_map = {
        "NVDA": _make_synthetic_bars(220, seed=1, drift=0.0022),
        "AAPL": _make_synthetic_bars(220, seed=2, drift=0.0011),
        "MSFT": _make_synthetic_bars(220, seed=3, drift=0.0005),
        "INTC": _make_synthetic_bars(220, seed=4, drift=-0.0008),
    }
    cs_res = evaluate_cross_sectional_panel_factors(panel_map, horizon=5)
    assert cs_res["success"] is True
    assert cs_res["symbols_count"] == 4
    assert cs_res["research_only"] and "幸存者偏差" in "".join(cs_res["disclosures_zh"])
    assert len(cs_res["factors"]) == 12


def test_all_8_strategy_families_causality_presets_pit_columns_and_2d_plateaus():
    families = list_strategy_families()
    assert len(families) == 8
    expected_family_ids = {
        "TREND_MOMENTUM",
        "MULTI_FACTOR_ROTATION",
        "ETF_ASSET_ALLOCATION",
        "VOLATILITY_VOLUME_BREAKOUT",
        "MEAN_REVERSION_MULTI_TF",
        "CHANLUN_STRUCTURE",
        "PEAD_EVENT_DRIFT",
        "CRYPTO_FUNDING_LIQUIDITY",
    }
    assert {f["family_id"] for f in families} == expected_family_ids

    catalog = get_available_strategies()
    assert len(catalog) == 16
    for core_sid in (
        "ma_trend_cross",
        "short_term_momentum",
        "squeeze_volatility_breakout",
        "rsi_reversion",
        "structure_sweep_reclaim",
        "price_volume_resonance",
    ):
        assert core_sid in catalog

    bars = _make_synthetic_bars(200, seed=77, include_pit_cols=True)
    for sid, spec in catalog.items():
        # Verify complete unified StrategySpec contract
        for required_key in (
            "family",
            "economic_rationale",
            "applicable_markets",
            "supported_intervals",
            "risk_budget_pct",
            "execution_conditions",
            "invalidation_conditions",
            "param_bounds",
            "default_params",
        ):
            assert required_key in spec, f"{sid} missing StrategySpec field {required_key}"

        mkt = spec["applicable_markets"][0]
        inst = spec["class"](**dict(spec["default_params"]))
        audit = run_lookahead_and_stability_audit(inst, bars[:170], market=mkt, interval="1d")
        assert audit["lookahead_flips"] == 0, f"{sid} leaked future data: {audit}"
        assert audit["passed"] is True, f"{sid} failed warmup/causality audit: {audit}"

    # Verify Chanlun strict & loose presets also pass 0-flip causality
    for preset in ("strict", "loose"):
        cl_inst = ChanlunStructureStrategy(lookback_window=140, signal_fresh_bars=3, preset=preset)
        cl_audit = run_lookahead_and_stability_audit(cl_inst, bars[:160], market="CN", interval="1d")
        assert cl_audit["lookahead_flips"] == 0
        assert cl_audit["passed"] is True

    # Verify CryptoFundingLiquidity exits / blocks buys when perpetual funding_rate spikes
    overheated_bars = _make_synthetic_bars(120, seed=99, include_pit_cols=True)
    for idx in range(90, 120):
        overheated_bars[idx]["funding_rate"] = 0.015  # Extreme crowded perp long funding
    cf_inst = CryptoFundingLiquidityStrategy(flow_window=16, entry_z=0.5, funding_cap_z=1.5)
    sig_cf = cf_inst.generate_signals(pd.DataFrame(overheated_bars))
    # Once funding spikes abruptly, strategy must emit protective exit (-1) and block new buys
    assert (sig_cf.iloc[91:105] == -1).any()
    assert not (sig_cf.iloc[92:105] == 1).any()

    # Verify PIT PEAD fires buy on positive earnings_surprise and exits after hold_bars
    pead_bars = _make_synthetic_bars(90, seed=55, include_pit_cols=False)
    for b in pead_bars:
        b["earnings_surprise"] = 0.0
    pead_bars[40]["earnings_surprise"] = 0.12
    pead_bars[40]["close"] = pead_bars[40]["high"]  # Strong close retention
    pead_inst = PostEarningsAnnouncementDriftStrategy(hold_bars=7)
    sig_pead = pead_inst.generate_signals(pd.DataFrame(pead_bars))
    assert int(sig_pead.iloc[40]) == 1
    assert int(sig_pead.iloc[47]) == -1

    # Verify 2D Parameter Plateau grid works cleanly for all newly added strategies
    for new_sid in (
        "tsmom_vol_target",
        "multi_factor_alpha_rotation",
        "etf_dual_momentum_regime",
        "squeeze_volatility_breakout",
        "pead_earnings_drift",
        "crypto_funding_liquidity",
        "chanlun_resonance",
    ):
        sym = "BTC-USDT" if new_sid == "crypto_funding_liquidity" else "QQQ"
        plat = run_2d_param_heatmap(symbol=sym, bars=bars, strategy_id=new_sid)
        assert plat["valid_trials_count"] >= 4, f"2D plateau failed for {new_sid}: {plat}"


def test_stage1_market_applicability_guard_and_8_family_arena_api(monkeypatch):
    init_db()
    eq_bars = _make_synthetic_bars(540, seed=21, drift=0.0014, include_pit_cols=True)
    crypto_bars = _make_synthetic_bars(540, seed=34, drift=0.0016, include_pit_cols=True)

    # 1) Stage 1 blocks applying CryptoFundingLiquidity to A-share 600519.SH
    rep_mismatch = run_12_stage_validation(
        symbol="600519.SH",
        bars=eq_bars[:300],
        strategy_id="crypto_funding_liquidity",
    )
    assert rep_mismatch["overall_status"] == "REJECTED"
    assert "STAGE_1_MARKET_NOT_APPLICABLE" in rep_mismatch["failure_reasons"]

    # 2) Stage 1 blocks applying Equity PEAD to Crypto BTC-USDT
    rep_pead_crypto = run_12_stage_validation(
        symbol="BTC-USDT",
        bars=crypto_bars[:300],
        strategy_id="pead_earnings_drift",
    )
    assert rep_pead_crypto["overall_status"] == "REJECTED"
    assert "STAGE_1_MARKET_NOT_APPLICABLE" in rep_pead_crypto["failure_reasons"]

    # 3) Direct 8-Family Benchmark Arena run without cross-market fallback isolates CRYPTO_FUNDING_LIQUIDITY
    arena_single_mkt = run_8_family_benchmark_arena(
        symbol="QQQ",
        bars=eq_bars[:260],
        crypto_bars=None,
    )
    assert arena_single_mkt["families_total"] == 8
    assert arena_single_mkt["not_applicable_count"] == 1
    assert arena_single_mkt["validated_count"] + arena_single_mkt["eliminated_count"] + arena_single_mkt["not_applicable_count"] == 8

    # 4) FastAPI endpoints + RBAC enforcement + full cross-market 8-Family Arena run
    from api import strategy_lab as sl_api

    monkeypatch.setattr(
        sl_api.gateway,
        "get_historical_bars",
        lambda sym, period="2y", **kw: crypto_bars if "BTC" in sym else eq_bars,
    )

    client = TestClient(app)
    r_fac = client.get("/api/strategy-lab/factors")
    assert r_fac.status_code == 200
    assert r_fac.json()["count"] == 12

    r_fams = client.get("/api/strategy-lab/families")
    assert r_fams.status_code == 200
    assert r_fams.json()["count"] == 8

    r_eval = client.post("/api/strategy-lab/factors/evaluate", json={"symbol": "NVDA", "horizon": 5, "cost_bps": 10})
    assert r_eval.status_code == 200
    assert r_eval.json()["success"] is True
    assert r_eval.json()["causality_audit"]["passed"] is True

    # Verify RBAC blocks unauthenticated (401) & non-admin viewer (403) on /arena/run when INTERNAL_SERVICE_SECRET is set
    import security.service_auth as sa_mod

    monkeypatch.setattr(sa_mod.settings, "INTERNAL_SERVICE_SECRET", "test-v42-secret")
    r_unauth = client.post("/api/strategy-lab/arena/run", json={"symbol": "QQQ"})
    assert r_unauth.status_code == 401
    r_viewer = client.post(
        "/api/strategy-lab/arena/run",
        json={"symbol": "QQQ"},
        headers={"X-QuantPilot-Service-Secret": "test-v42-secret", "X-QuantPilot-User-Role": "viewer"},
    )
    assert r_viewer.status_code == 403

    r_authed = client.post(
        "/api/strategy-lab/arena/run",
        json={"symbol": "QQQ", "include_cross_market": True},
        headers={"X-QuantPilot-Service-Secret": "test-v42-secret", "X-QuantPilot-User-Role": "admin"},
    )
    assert r_authed.status_code == 200
    arena = r_authed.json()
    assert arena["families_total"] == 8
    assert len(arena["leaderboard"]) == 8
    crypto_entry = next(e for e in arena["leaderboard"] if e["family_id"] == "CRYPTO_FUNDING_LIQUIDITY")
    assert crypto_entry["market_tested"] == "CRYPTO"
