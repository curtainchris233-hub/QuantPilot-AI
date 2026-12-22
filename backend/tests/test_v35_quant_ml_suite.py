"""Forensic & End-to-End Offline Verification Suite for QuantPilot AI v3.5.

Covers:
1. Forensic Zero-Look-Ahead Permutation Test (mutating future bars `×10` / `×0.1` yields `0.0` delta).
2. `NEXT_OPEN` Triple-Barrier Dual-Touch Stop-First & Purged Walk-Forward Embargo Isolation.
3. 15D Spacetime Cycle Projection: `BTC-USDT` 7×24 Natural-Day Axis vs Equity Weekday Axis & `<50ms` Re-Anchoring.
4. Daily Static S/R Chip Anchors: Intraday `0.0` Drift, Provenance Tags, 5-State Polarity Flip & VIX Suppression.
5. Pure-US-Equity 4D Market Thermometer: `0.0` Cross-Asset Contamination & `<= 50.0` Hard Risk Cap.
6. OSS Quant Stack (`ParquetLake` + `Polars 2.2`, QuantPilot indicators and metrics, `skfolio` HRP & Min-CVaR).
7. FastAPI `/api/predictions/*`, `/api/market/sr-anchors/*`, `/api/market/temperature` & Hosted Gateway RBAC.
"""

from __future__ import annotations

import copy
import math
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backtest.metrics import BacktestMetricsCalculator
from backtest.validator import compute_ledoit_wolf_allocations
from config import settings
from main import app
from ml.panel_builder import FEATURE_COLS, build_causal_feature_panel
from ml.predictor_5y import _purged_chronological_split, train_and_build_radar_from_bars
from ml.spacetime_15d import compute_15d_spacetime_projection, reanchor_projection_to_spot
from ml.triple_barrier import apply_triple_barrier_labeling
from scoring.indicators import compute_technical_indicators
from services.market_temperature import (
    clear_market_temperature_cache,
    compute_market_temperature_from_inputs,
    set_temperature_series_fetcher,
)
from services.sr_anchor import (
    clear_sr_anchor_cache,
    compute_locked_daily_anchors,
    evaluate_sr_flip_state,
    get_or_lock_daily_sr_anchors,
)
from storage.parquet_lake import ParquetLake, normalize_bars_to_panel_df
from storage.r2_client import R2StorageClient


def _make_deterministic_bars(
    n: int = 180,
    *,
    start_price: float = 100.0,
    drift: float = 0.0012,
    amp: float = 0.035,
    include_weekends: bool = False,
    seed: int = 7,
) -> List[Dict[str, Any]]:
    rng = np.random.default_rng(seed)
    cur_date = date(2024, 1, 2)
    px = start_price
    bars: List[Dict[str, Any]] = []
    idx = 0
    while len(bars) < n:
        cur_date = cur_date + timedelta(days=1)
        if not include_weekends and cur_date.weekday() >= 5:
            continue
        cyc = amp * math.sin(2.0 * math.pi * idx / 11.0)
        step_ret = drift + 0.008 * math.cos(2.0 * math.pi * idx / 17.0) + float(rng.normal(0.0, 0.009))
        open_px = px * (1.0 + float(rng.normal(0.0, 0.002)))
        close_px = max(2.0, start_price * math.exp(drift * idx + cyc) * (1.0 + 0.15 * step_ret))
        high_px = max(open_px, close_px) * (1.0 + abs(float(rng.normal(0.009, 0.004))))
        low_px = min(open_px, close_px) * (1.0 - abs(float(rng.normal(0.009, 0.004))))
        vol = float(1_500_000 * (1.0 + 0.35 * abs(math.sin(idx / 5.0))))
        bars.append(
            {
                "date": cur_date.isoformat(),
                "open": round(open_px, 4),
                "high": round(high_px, 4),
                "low": round(low_px, 4),
                "close": round(close_px, 4),
                "volume": round(vol, 1),
            }
        )
        px = close_px
        idx += 1
    return bars


# ---------------------------------------------------------------------------
# 1. Forensic Zero-Look-Ahead Permutation Test
# ---------------------------------------------------------------------------


def test_forensic_zero_lookahead_permutation_invariance():
    bars_full = _make_deterministic_bars(165, start_price=120.0, seed=42)
    spy_full = _make_deterministic_bars(165, start_price=480.0, drift=0.0007, seed=11)
    vix_full = _make_deterministic_bars(165, start_price=16.5, drift=0.0, amp=0.08, seed=19)

    cutoff_idx = 125
    cutoff_date = bars_full[cutoff_idx]["date"]

    # Baseline A: strictly truncated at cutoff_date
    panel_trunc = normalize_bars_to_panel_df(
        {
            "NVDA": bars_full[: cutoff_idx + 1],
            "SPY": spy_full[: cutoff_idx + 1],
            "^VIX": vix_full[: cutoff_idx + 1],
        }
    )
    feat_trunc = build_causal_feature_panel(panel_trunc)
    row_a = feat_trunc[(feat_trunc["symbol"] == "NVDA") & (feat_trunc["date"] == cutoff_date)].iloc[0]

    proj_a = compute_15d_spacetime_projection(bars_full[: cutoff_idx + 1], symbol="NVDA", horizon_days=15)
    anchors_a = compute_locked_daily_anchors(bars_full[:cutoff_idx], symbol="NVDA", trading_date=cutoff_date)

    # Mutated Future B: violently corrupt all future bars `t+1 .. end` (`×10` spike & `×0.1` crash)
    bars_mutated = copy.deepcopy(bars_full)
    spy_mutated = copy.deepcopy(spy_full)
    vix_mutated = copy.deepcopy(vix_full)
    for k in range(cutoff_idx + 1, len(bars_mutated)):
        mult = 10.0 if (k % 2 == 0) else 0.1
        for d in (bars_mutated[k], spy_mutated[k], vix_mutated[k]):
            d["open"] = round(d["open"] * mult, 4)
            d["high"] = round(d["high"] * mult * 1.2, 4)
            d["low"] = round(max(0.01, d["low"] * mult * 0.8), 4)
            d["close"] = round(max(0.02, d["close"] * mult), 4)
            d["volume"] = d["volume"] * 50.0

    panel_mut = normalize_bars_to_panel_df({"NVDA": bars_mutated, "SPY": spy_mutated, "^VIX": vix_mutated})
    feat_mut = build_causal_feature_panel(panel_mut)
    row_b = feat_mut[(feat_mut["symbol"] == "NVDA") & (feat_mut["date"] == cutoff_date)].iloc[0]

    for col in FEATURE_COLS:
        assert float(row_a[col]) == pytest.approx(float(row_b[col]), abs=0.0), f"Look-ahead leak in {col}"

    # Static S/R anchors passed the ENTIRE mutated array (including trading_date & future) must have 0.0 delta
    anchors_b = compute_locked_daily_anchors(bars_mutated, symbol="NVDA", trading_date=cutoff_date)
    assert anchors_a["s1"] == anchors_b["s1"]
    assert anchors_a["s2"] == anchors_b["s2"]
    assert anchors_a["r1"] == anchors_b["r1"]
    assert anchors_a["r2"] == anchors_b["r2"]

    # 15D Spacetime projection at cutoff slice matches bit-for-bit
    proj_b = compute_15d_spacetime_projection(bars_mutated[: cutoff_idx + 1], symbol="NVDA", horizon_days=15)
    assert proj_a["points"] == proj_b["points"]


# ---------------------------------------------------------------------------
# 2. Triple-Barrier Stop-First & Purged Walk-Forward Embargo
# ---------------------------------------------------------------------------


def test_triple_barrier_dual_touch_stop_first_and_purged_embargo():
    bars = _make_deterministic_bars(95, start_price=100.0, seed=3)
    # Force bar at index 42 (within horizon of t=40, entry at t=41 open=100) to touch BOTH upper and lower barriers
    bars[41]["open"] = 100.0
    bars[41]["high"] = 100.5
    bars[41]["low"] = 99.6
    bars[41]["close"] = 100.0
    # Huge whip-saw bar on t=42 hitting +15% high AND -15% low on the same day
    bars[42]["open"] = 100.0
    bars[42]["high"] = 118.0
    bars[42]["low"] = 82.0
    bars[42]["close"] = 105.0

    panel = normalize_bars_to_panel_df({"NVDA": bars})
    feat = build_causal_feature_panel(panel)
    labeled = apply_triple_barrier_labeling(feat, horizon=10)

    target_date = bars[40]["date"]
    r40 = labeled[labeled["date"] == target_date].iloc[0]
    assert bool(r40["label_settled"]) is True
    # Conservative stop-first rule: dual touch on same bar MUST reject long win (`y_long == 0`)
    assert int(r40["y_long"]) == 0

    # Trailing 10 rows cannot have settled 10-day forward labels
    tail_rows = labeled.tail(10)
    assert not bool(tail_rows["label_settled"].any())

    # Purged split must leave >= horizon trading dates embargo between IS end and OOS start
    settled = labeled[labeled["label_settled"]].copy()
    train_df, oos_df = _purged_chronological_split(settled, horizon=10)
    all_dates = sorted(settled["date"].unique().tolist())
    is_end_idx = all_dates.index(train_df["date"].max())
    oos_start_idx = all_dates.index(oos_df["date"].min())
    assert (oos_start_idx - is_end_idx) >= 11


# ---------------------------------------------------------------------------
# 3. 15D Spacetime Calendar Modes (BTC 7x24 vs Equity) & <50ms Re-Anchoring
# ---------------------------------------------------------------------------


def test_spacetime_15d_calendar_modes_regime_brake_and_fast_reanchor():
    eq_bars = _make_deterministic_bars(130, include_weekends=False, seed=21)
    btc_bars = _make_deterministic_bars(130, start_price=65000.0, include_weekends=True, seed=22)

    eq_proj = compute_15d_spacetime_projection(eq_bars, symbol="NVDA", horizon_days=15)
    hk_proj = compute_15d_spacetime_projection(eq_bars, symbol="0700.HK", horizon_days=15)
    btc_proj = compute_15d_spacetime_projection(btc_bars, symbol="BTC-USDT", horizon_days=15)

    assert eq_proj["available"] and hk_proj["available"] and btc_proj["available"]
    assert eq_proj["calendar_mode"] == "TRADING_DAYS"
    assert hk_proj["calendar_mode"] == "TRADING_DAYS"
    assert btc_proj["calendar_mode"] == "CONTINUOUS_24X7"

    # Equities must never project onto Saturday (5) or Sunday (6)
    for pt in eq_proj["points"]:
        assert date.fromisoformat(pt["date"]).weekday() < 5
    # 15 consecutive natural days MUST include at least 4 weekend days
    btc_weekdays = [date.fromisoformat(pt["date"]).weekday() for pt in btc_proj["points"]]
    assert sum(1 for w in btc_weekdays if w >= 5) >= 4

    # Regime brake zeroes out harmonic bounce weight
    braked = compute_15d_spacetime_projection(eq_bars, symbol="NVDA", horizon_days=15, regime_brake=True)
    assert braked["regime_brake_applied"] is True
    assert braked["fft_weight"] == 0.0

    # Intraday live re-anchoring must be proportional and execute in << 50ms
    old_anchor = eq_proj["anchor_price"]
    new_spot = round(old_anchor * 1.05, 4)
    t0 = time.perf_counter()
    re_proj = reanchor_projection_to_spot(eq_proj, new_spot)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert elapsed_ms < 50.0
    assert re_proj["reanchored_live"] is True
    assert re_proj["anchor_price"] == pytest.approx(new_spot, rel=1e-5)
    assert re_proj["points"][0]["p50_price"] == pytest.approx(
        new_spot * (1.0 + eq_proj["points"][0]["p50_ret_pct"] / 100.0), rel=1e-4
    )


# ---------------------------------------------------------------------------
# 4. Static Daily S/R Anchors: Intraday Zero-Drift & 5-State Flip
# ---------------------------------------------------------------------------


def test_daily_sr_anchor_zero_intraday_drift_and_5_state_flip(tmp_path: Path):
    clear_sr_anchor_cache()
    temp_r2 = R2StorageClient(local_root=tmp_path / "r2_anchors")
    bars = _make_deterministic_bars(80, start_price=100.0, seed=9)
    trading_date = "2024-06-20"

    snap_open = get_or_lock_daily_sr_anchors(
        "NVDA",
        bars=bars,
        spot_price=bars[-1]["close"],
        trading_date=trading_date,
        storage=temp_r2,
    )
    assert snap_open["available"] is True
    s1, s2, r1, r2 = snap_open["s1"], snap_open["s2"], snap_open["r1"], snap_open["r2"]
    assert 0 < s2 < s1 < snap_open["reference_close"] < r1 < r2

    # Provenance tags are valid
    for code in ("R2", "R1", "S1", "S2"):
        assert snap_open["levels"][code]["source"] in {"REAL_CHIPS", "GAP_PULLBACK", "ATR_ESTIMATE"}

    # Simulate wild intraday spot moves & new intraday bar appended -> S1/S2/R1/R2 MUST NOT DRIFT
    intraday_bars = [*bars, {"date": trading_date, "open": 100.0, "high": 140.0, "low": 60.0, "close": 75.0, "volume": 9e6}]

    st_intact = get_or_lock_daily_sr_anchors(
        "NVDA", bars=intraday_bars, spot_price=0.5 * (s1 + r1), trading_date=trading_date, storage=temp_r2
    )
    assert (st_intact["s1"], st_intact["s2"], st_intact["r1"], st_intact["r2"]) == (s1, s2, r1, r2)
    assert st_intact["flip_state"] == "INTACT"

    st_s1 = evaluate_sr_flip_state(snap_open, spot_price=0.5 * (s1 + s2))
    assert st_s1["flip_state"] == "S1_BREACHED"
    assert st_s1["flipped_resistance"] == s1

    st_s2 = evaluate_sr_flip_state(snap_open, spot_price=s2 * 0.96)
    assert st_s2["flip_state"] == "ALL_SUPPORT_BREACHED"
    assert st_s2["flipped_resistance"] == s2

    st_r1 = evaluate_sr_flip_state(snap_open, spot_price=0.5 * (r1 + r2))
    assert st_r1["flip_state"] == "R1_BROKEN"
    assert st_r1["flipped_support"] == r1

    st_r2 = evaluate_sr_flip_state(snap_open, spot_price=r2 * 1.04)
    assert st_r2["flip_state"] == "ALL_RESISTANCE_BROKEN"
    assert st_r2["flipped_support"] == r2

    # VIX backwardation suppresses bottom green watch near S1
    st_suppressed = evaluate_sr_flip_state(
        snap_open,
        spot_price=s1 * 1.002,
        vix_hard_brake=True,
    )
    assert st_suppressed["bottom_signal_suppressed"] is True
    assert st_suppressed["support_rebound_watch"] is False


# ---------------------------------------------------------------------------
# 5. Pure-US-Equity 4D Thermometer: Zero Cross-Asset Contamination & Brake Cap
# ---------------------------------------------------------------------------


def _close_tuples(bars: Sequence[Dict[str, Any]]) -> List[Tuple[str, float]]:
    return [(b["date"], float(b["close"])) for b in bars]


def test_pure_equity_thermometer_zero_cross_asset_contamination_and_brake_cap():
    spy = _close_tuples(_make_deterministic_bars(65, start_price=500.0, drift=0.001, seed=1))
    qqq = _close_tuples(_make_deterministic_bars(65, start_price=430.0, drift=0.0012, seed=2))
    nvda = _close_tuples(_make_deterministic_bars(65, start_price=120.0, drift=0.002, seed=3))
    nq_f = _close_tuples(_make_deterministic_bars(65, start_price=18500.0, drift=0.0011, seed=4))
    es_f = _close_tuples(_make_deterministic_bars(65, start_price=5150.0, drift=0.0009, seed=5))

    base_inputs = {
        "SPY": spy,
        "QQQ": qqq,
        "NVDA": nvda,
        "NQ=F": nq_f,
        "ES=F": es_f,
    }
    calm_vix = {"state": "CALM_CONTANGO", "hard_brake": False, "vix_spot": 15.2}
    base_res = compute_market_temperature_from_inputs(base_inputs, vix_regime=calm_vix, session_code="REGULAR")
    assert base_res["available"] is True
    assert base_res["tradable_universe_contaminated"] is False

    # Inject extreme cross-asset shocks: BTC -38%, SQQQ +45%, GLD +18%, TLT +12%, VIXY +60%, 0700.HK -25%
    dates = [d for d, _ in spy]
    polluted_inputs = {
        **base_inputs,
        "BTC-USD": [(d, 70000.0 if i < len(dates) - 1 else 43400.0) for i, d in enumerate(dates)],
        "BTC-USDT": [(d, 70000.0 if i < len(dates) - 1 else 42000.0) for i, d in enumerate(dates)],
        "SQQQ": [(d, 10.0 if i < len(dates) - 1 else 14.5) for i, d in enumerate(dates)],
        "GLD": [(d, 200.0 if i < len(dates) - 1 else 236.0) for i, d in enumerate(dates)],
        "TLT": [(d, 90.0 if i < len(dates) - 1 else 100.8) for i, d in enumerate(dates)],
        "VIXY": [(d, 15.0 if i < len(dates) - 1 else 24.0) for i, d in enumerate(dates)],
        "0700.HK": [(d, 380.0 if i < len(dates) - 1 else 285.0) for i, d in enumerate(dates)],
    }
    polluted_res = compute_market_temperature_from_inputs(
        polluted_inputs, vix_regime=calm_vix, session_code="REGULAR"
    )
    assert polluted_res["scores"] == base_res["scores"]
    assert {"BTC-USD", "SQQQ", "GLD", "TLT", "VIXY", "0700.HK"}.issubset(
        set(polluted_res["excluded_non_equity_symbols"])
    )

    # Under deep selloff + VIX backwardation hard brake, bottom scores MUST be capped <= 50.0
    crash_series = [(d, 500.0 * (0.982 ** max(0, i - 45))) for i, d in enumerate(dates)]
    brake_res = compute_market_temperature_from_inputs(
        {"SPY": crash_series, "QQQ": crash_series, "NVDA": crash_series, "NQ=F": crash_series, "ES=F": crash_series},
        vix_regime={"state": "BACKWARDATION_BRAKE", "hard_brake": True, "vix_spot": 34.5},
        session_code="REGULAR",
    )
    assert brake_res["scores"]["macro_bottom_score"] <= 50.0
    assert brake_res["scores"]["intraday_bottom_score"] <= 50.0


# ---------------------------------------------------------------------------
# 6. OSS Quant Stack (`ParquetLake` + `Polars 2.2`, QuantPilot indicators and metrics, `skfolio`)
# ---------------------------------------------------------------------------


def test_oss_quant_stack_parquet_polars_local_metrics_and_skfolio(tmp_path: Path):
    # A. ParquetLake + Polars 2.2 lazy Parquet pushdown (ADR-06: DuckDB retired)
    import ast
    import polars as pl
    import pandas as pd
    from quant_core import indicators

    backend_root = Path(__file__).resolve().parents[1]
    assert "duckdb" not in (backend_root / "requirements.txt").read_text(encoding="utf-8").lower()
    assert "duckdb" not in (backend_root / "pyproject.toml").read_text(encoding="utf-8").lower()
    lake_tree = ast.parse((backend_root / "storage" / "parquet_lake.py").read_text(encoding="utf-8"))
    lake_imports = {
        alias.name.split(".")[0]
        for node in ast.walk(lake_tree)
        if isinstance(node, ast.Import)
        for alias in node.names
    } | {
        node.module.split(".")[0]
        for node in ast.walk(lake_tree)
        if isinstance(node, ast.ImportFrom) and node.module
    }
    assert "polars" in lake_imports
    assert "duckdb" not in lake_imports

    r2_local = R2StorageClient(local_root=tmp_path / "r2_lake")
    lake = ParquetLake(storage=r2_local)
    nvda_bars = _make_deterministic_bars(90, start_price=110.0, seed=31)
    aapl_bars = _make_deterministic_bars(90, start_price=185.0, seed=32)
    msft_bars = _make_deterministic_bars(90, start_price=410.0, seed=33)

    panel_df = normalize_bars_to_panel_df({"NVDA": nvda_bars, "AAPL": aapl_bars, "MSFT": msft_bars})
    meta = lake.write_panel(panel_df, merge_existing=False)
    assert meta["available"] is True
    assert meta["rows"] == 270

    queried = lake.query_panel(symbols=["NVDA"], start_date=nvda_bars[20]["date"], columns=["date", "symbol", "close"])
    assert list(queried.columns) == ["date", "symbol", "close"]
    assert set(queried["symbol"].unique()) == {"NVDA"}
    assert len(queried) == 70
    assert str(queried["date"].min()) >= nvda_bars[20]["date"]

    # Confirm Polars lazy Parquet predicate & projection pushdown parity directly
    panel_files = list((tmp_path / "r2_lake").rglob("*.parquet"))
    assert len(panel_files) == 1
    pl_pushed = (
        pl.scan_parquet(panel_files[0])
        .filter((pl.col("symbol") == "NVDA") & (pl.col("date") >= nvda_bars[20]["date"]))
        .select(["date", "symbol", "close"])
        .sort(["symbol", "date"])
        .collect()
    )
    assert pl_pushed.height == 70
    assert pl_pushed.columns == ["date", "symbol", "close"]

    # B. QuantPilot indicators + short-history honesty
    ind_full = compute_technical_indicators(nvda_bars)
    assert ind_full["adx_14"] is not None
    assert ind_full["bb_width_pct"] is not None
    assert ind_full["stoch_k"] is not None
    frame = pd.DataFrame(nvda_bars)
    assert ind_full["stoch_k"] == round(float(indicators.stochastic_k(frame, length=14).iloc[-1]), 2)
    assert ind_full["adx_14"] == round(float(indicators.adx(frame, 14)["adx"].iloc[-1]), 2)
    assert ind_full["obv_slope_20d"] is not None

    ind_short = compute_technical_indicators(nvda_bars[:5])
    assert ind_short["adx_14"] is None
    assert ind_short["ma20"] is None

    # C. Local backtest + `SciPy` tear-sheet metrics
    eq_series = [
        {
            "date": nvda_bars[i]["date"],
            "equity": 100000.0 * (nvda_bars[i]["close"] / nvda_bars[0]["close"]),
            "benchmark": 100000.0 * (aapl_bars[i]["close"] / aapl_bars[0]["close"]),
        }
        for i in range(len(nvda_bars))
    ]
    metrics = BacktestMetricsCalculator.calculate(
        equity_series=eq_series,
        trades=[],
        initial_capital=100000.0,
        benchmark_source="INDEX_BARS",
        benchmark_symbol="SPY",
    )
    assert metrics["beta"] is not None
    assert metrics["information_ratio"] is not None
    assert metrics["probabilistic_sharpe_pct"] is not None
    assert metrics["omega_ratio"] is not None
    daily_rf = 1.04 ** (1 / 252) - 1
    excess = [b["equity"] / a["equity"] - 1 - daily_rf for a, b in zip(eq_series, eq_series[1:])]
    gains = sum(r for r in excess if r > 0)
    losses = -sum(r for r in excess if r < 0)
    assert metrics["omega_ratio"] == round(gains / losses, 2)
    assert len(metrics["monthly_returns_matrix"]) >= 1
    populated_months = [v for v in metrics["monthly_returns_matrix"][0]["months"].values() if v is not None]
    assert len(populated_months) >= 4

    # D. `skfolio` Risk Parity, HRP, Min-Variance & Min-CVaR
    alloc = compute_ledoit_wolf_allocations({"NVDA": nvda_bars, "AAPL": aapl_bars, "MSFT": msft_bars})
    assert alloc is not None
    assert alloc["engine"] == "skfolio"
    for bucket_name in ("risk_parity", "hrp", "min_variance", "min_cvar"):
        bucket = alloc[bucket_name]
        weights = list(bucket["weights"].values())
        assert all(w >= 0.0 for w in weights)
        assert sum(weights) == pytest.approx(100.0, abs=0.15)


# ---------------------------------------------------------------------------
# 7. End-to-End FastAPI Endpoints & Hosted Gateway RBAC
# ---------------------------------------------------------------------------


def test_v35_api_endpoints_and_hosted_gateway_rbac(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    clear_sr_anchor_cache()
    clear_market_temperature_cache()

    nvda_bars = _make_deterministic_bars(150, start_price=125.0, seed=51)
    spy_bars = _make_deterministic_bars(150, start_price=510.0, seed=52)
    vix_bars = _make_deterministic_bars(150, start_price=16.0, drift=0.0, seed=53)

    # Pre-build a deterministic 5Y radar snapshot in isolated R2 storage
    temp_r2 = R2StorageClient(local_root=tmp_path / "r2_api")
    temp_lake = ParquetLake(storage=temp_r2)
    snap = train_and_build_radar_from_bars(
        {"NVDA": nvda_bars, "SPY": spy_bars, "^VIX": vix_bars},
        horizon=10,
        lake=temp_lake,
        storage=temp_r2,
        persist=True,
    )
    assert snap["available"] is True

    import ml.predictor_5y as pred_mod
    import services.sr_anchor as sr_mod
    from data_gateway.gateway import gateway

    monkeypatch.setattr(pred_mod, "r2_client", temp_r2)
    monkeypatch.setattr(pred_mod, "parquet_lake", temp_lake)
    monkeypatch.setattr(sr_mod, "r2_client", temp_r2)
    monkeypatch.setattr(gateway, "get_historical_bars", lambda sym, period="6mo", interval="1d": nvda_bars)
    monkeypatch.setattr(
        gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "price": round(nvda_bars[-1]["close"] * 1.02, 2),
            "change_percent": 2.0,
            "high": round(nvda_bars[-1]["close"] * 1.03, 2),
            "quality_status": "REALTIME",
        },
    )

    set_temperature_series_fetcher(
        lambda syms: {
            s: _close_tuples(spy_bars)
            for s in syms
        }
    )

    try:
        # 1) Local zero-config development mode
        monkeypatch.setattr(settings, "ENVIRONMENT", "development")
        monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "")
        client = TestClient(app)

        r_radar = client.get("/api/predictions/radar")
        assert r_radar.status_code == 200
        assert r_radar.json()["available"] is True

        r_sym = client.get("/api/predictions/NVDA")
        assert r_sym.status_code == 200
        assert r_sym.json()["spacetime_15d"]["reanchored_live"] is True

        r_sr = client.get("/api/market/sr-anchors/NVDA")
        assert r_sr.status_code == 200
        assert r_sr.json()["available"] is True

        r_temp = client.get("/api/market/temperature")
        assert r_temp.status_code == 200
        assert r_temp.json()["available"] is True

        # 2) Hosted production mode: public BFF can read v3.5 routes, only admin can POST /api/predictions/train
        monkeypatch.setattr(settings, "ENVIRONMENT", "production")
        monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "unit-test-gateway-token")
        pub_headers = {
            "X-QuantPilot-Service-Secret": "unit-test-gateway-token",
            "X-QuantPilot-User-Role": "public",
        }
        admin_headers = {
            "X-QuantPilot-Service-Secret": "unit-test-gateway-token",
            "X-QuantPilot-User-Role": "admin",
        }

        assert client.get("/api/predictions/radar", headers=pub_headers).status_code == 200
        assert client.get("/api/predictions/NVDA", headers=pub_headers).status_code == 200
        assert client.get("/api/market/sr-anchors/NVDA", headers=pub_headers).status_code == 200
        assert client.get("/api/market/temperature", headers=pub_headers).status_code == 200
        assert client.post("/api/predictions/train", headers=pub_headers, json={"symbols": ["NVDA"], "period": "2y"}).status_code == 403
        assert client.post("/api/predictions/train", headers=admin_headers, json={"symbols": ["NVDA"], "period": "2y"}).status_code == 200
    finally:
        set_temperature_series_fetcher(None)
        clear_sr_anchor_cache()
        clear_market_temperature_cache()
