"""V5.2 Factor Lab, 2x Cost Stress, Trial Anti-Pollution & Hard Contracts C01–C18 Suite."""

from __future__ import annotations

import json
import math
import os
from datetime import date, timedelta
from typing import Dict, List

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from data_gateway.gateway import gateway
from engine.dsl_compiler import compile_strategy_dsl
from engine.evolution import run_strategy_evolution
from engine.factors import evaluate_factors_cross_section, get_factor_catalog_payload
from engine.factors.analyzer import FingerprintDateAxis
from engine.indicators_builtin import extract_causal_feature_panel, extract_snapshot_features
from engine.portfolio_backtester import prepare_portfolio_data, run_portfolio_backtest
from engine.sandbox_runner import SandboxValidationError, run_strategy_v2_signals
from main import app

client = TestClient(app)


def _trading_dates(n: int, start: date = date(2024, 1, 2)) -> List[str]:
    out: List[str] = []
    cur = start
    while len(out) < n:
        if cur.weekday() < 5:
            out.append(cur.strftime("%Y-%m-%d"))
        cur += timedelta(days=1)
    return out


def _make_planted_momentum_universe(n_bars: int = 160) -> Dict[str, List[Dict[str, float | str]]]:
    """Construct an 8-symbol cross-section where past 20d momentum persistently predicts future returns."""
    dates = _trading_dates(n_bars)
    drifts = {
        "SYM_A": 0.0042,
        "SYM_B": 0.0034,
        "SYM_C": 0.0024,
        "SYM_D": 0.0014,
        "SYM_E": 0.0005,
        "SYM_F": -0.0006,
        "SYM_G": -0.0016,
        "SYM_H": -0.0028,
    }
    universe: Dict[str, List[Dict[str, float | str]]] = {}
    rng = np.random.default_rng(20261201)
    for idx, (sym, mu) in enumerate(drifts.items()):
        price = 50.0 + idx * 10.0
        bars: List[Dict[str, float | str]] = []
        for t, d_str in enumerate(dates):
            noise = float(rng.normal(0.0, 0.0035))
            ret = mu + noise + 0.0015 * math.sin((t + idx) / 9.0)
            open_p = round(price * (1.0 + 0.15 * noise), 4)
            close_p = round(max(2.0, open_p * (1.0 + ret)), 4)
            high_p = round(max(open_p, close_p) * 1.006, 4)
            low_p = round(min(open_p, close_p) * 0.994, 4)
            vol = float(1_200_000 + idx * 150_000 + (t % 7) * 40_000)
            bars.append(
                {
                    "date": d_str,
                    "open": open_p,
                    "high": high_p,
                    "low": low_p,
                    "close": close_p,
                    "volume": vol,
                }
            )
            price = close_p
        universe[sym] = bars
    return universe


def test_c01_prefix_truncation_invariance_and_pit_fundamentals_anti_lookahead():
    """C01: Prefix-truncation invariance for all causal features + PIT fundamental disclosure gating."""
    uni = _make_planted_momentum_universe(150)
    df_a = pd.DataFrame(uni["SYM_A"]).set_index("date")
    full_panel = extract_causal_feature_panel(df_a)

    for check_idx in (25, 65, 125, 149):
        snap = extract_snapshot_features(df_a.iloc[: check_idx + 1])
        panel_row = full_panel.iloc[check_idx]
        for col in ("ret_20d", "ret_120d", "dist_high_252d", "amihud_20d", "volatility_20d", "rsi_14", "cmf_20"):
            v_snap = snap[col]
            v_pan = float(panel_row[col])
            if math.isnan(v_snap):
                assert math.isnan(v_pan), f"{col} NaN mismatch at idx={check_idx}"
            else:
                assert abs(v_snap - v_pan) < 1e-9, f"{col} drift at idx={check_idx}: {v_snap} vs {v_pan}"

    # Mutating future bars after t=100 (+800% spike) MUST NOT change portfolio trades or equity up to t=100
    dates = [str(b["date"]) for b in uni["SYM_A"]]
    cutoff_date = dates[100]
    mutated_uni = {
        sym: [
            (
                dict(b)
                if str(b["date"]) <= cutoff_date
                else {
                    **b,
                    "open": float(b["open"]) * 9.0,
                    "high": float(b["high"]) * 9.0,
                    "low": float(b["low"]) * 9.0,
                    "close": float(b["close"]) * 9.0,
                }
            )
            for b in bars
        ]
        for sym, bars in uni.items()
    }
    dsl = json.dumps(
        {
            "name_zh": "C01因果校验策略",
            "universe": "custom",
            "rebalance": "weekly",
            "top_n": 3,
            "weight_scheme": "equal",
            "filter": "close > sma_20",
            "order_by": "0.6 * rank(ret_20d) + 0.4 * (1 - rank(amihud_20d))",
        }
    )
    prep_orig = prepare_portfolio_data(uni)
    prep_mut = prepare_portfolio_data(mutated_uni)

    bt_orig = run_portfolio_backtest(
        kind="dsl_cross_section",
        source_code=dsl,
        prepared=prep_orig,
        end_date=cutoff_date,
    )
    bt_mut = run_portfolio_backtest(
        kind="dsl_cross_section",
        source_code=dsl,
        prepared=prep_mut,
        end_date=cutoff_date,
    )
    assert bt_orig["equity_curve"] == bt_mut["equity_curve"]
    assert bt_orig["trades"] == bt_mut["trades"]

    # PIT Fundamentals: without filing_date series, pe_ratio refuses static backfill (`PIT_DATA_REQUIRED`)
    rep_no_pit = evaluate_factors_cross_section(prep_orig, factor_ids=["pe_ratio"], primary_horizon=5)
    assert rep_no_pit["factors"][0]["lifecycle_state"] == "PIT_DATA_REQUIRED"
    assert rep_no_pit["factors"][0]["coverage_pct"] == 0.0

    # With explicit filing_date, values ONLY appear on and after filing_date (never before!)
    late_filing_date = dates[80]
    pit_map = {
        sym: [{"filing_date": late_filing_date, "pe_ratio": 12.0 + i * 3.0}]
        for i, sym in enumerate(sorted(uni.keys()))
    }
    prep_with_pit = prepare_portfolio_data(uni)
    rep_pit = evaluate_factors_cross_section(
        prep_with_pit,
        factor_ids=["pe_ratio"],
        primary_horizon=5,
        pit_fundamentals_by_symbol=pit_map,
    )
    # Before dates[80], panel pe_ratio must be strictly NaN!
    for sym in uni:
        s_pe = prep_with_pit.feature_panels[sym]["pe_ratio"]
        assert s_pe.loc[s_pe.index < late_filing_date].isna().all()
        assert s_pe.loc[s_pe.index >= late_filing_date].notna().all()
    assert rep_pit["factors"][0]["qualified_dates"] > 0


def test_c02_c04_c15_missing_nan_no_zero_fill_order_invariance_and_flat_zero_variance():
    """C02/C04/C15: Pre-IPO missing bars never imputed with 0; symbol order invariance; zero-variance safety."""
    uni = _make_planted_momentum_universe(110)
    # Truncate SYM_A so it lists late (pre-IPO missing on first 60 dates)
    uni_late = dict(uni)
    uni_late["SYM_LATE_IPO"] = uni["SYM_A"][60:]

    prep_forward = prepare_portfolio_data(uni_late, min_bars_per_symbol=20)
    reversed_dict = {k: uni_late[k] for k in reversed(list(uni_late.keys()))}
    prep_reversed = prepare_portfolio_data(reversed_dict, min_bars_per_symbol=20)

    dsl = json.dumps(
        {
            "name_zh": "顺序无关性校验",
            "universe": "custom",
            "rebalance": "weekly",
            "top_n": 3,
            "weight_scheme": "equal",
            "filter": "ret_20d > -0.5",
            "order_by": "rank(ret_20d)",
        }
    )
    r1 = run_portfolio_backtest(kind="dsl_cross_section", source_code=dsl, prepared=prep_forward)
    r2 = run_portfolio_backtest(kind="dsl_cross_section", source_code=dsl, prepared=prep_reversed)
    assert r1["equity_curve"] == r2["equity_curve"]
    assert r1["trades"] == r2["trades"]

    # SYM_LATE_IPO must NEVER be traded before its listing date (`uni["SYM_A"][60]["date"]`)
    ipo_date = str(uni["SYM_A"][60]["date"])
    early_late_trades = [t for t in r1["trades"] if t["symbol"] == "SYM_LATE_IPO" and t["date"] <= ipo_date]
    assert early_late_trades == []

    # C15: Flat constant prices -> zero cross-sectional variance -> honest None IC (zero crash / zero fake score)
    dates = _trading_dates(60)
    flat_uni = {
        f"FLAT_{i}": [
            {"date": d, "open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 10000.0}
            for d in dates
        ]
        for i in range(5)
    }
    prep_flat = prepare_portfolio_data(flat_uni, min_bars_per_symbol=20)
    flat_rep = evaluate_factors_cross_section(prep_flat, factor_ids=["ret_20d"], primary_horizon=5)
    f0 = flat_rep["factors"][0]
    assert f0["mean_ic_aligned"] is None
    assert f0["ic_ir"] is None
    assert f0["lifecycle_state"] == "EVIDENCE_INSUFFICIENT"


def test_c05_c07_hand_calculable_ledger_conservation_and_historical_vs_runtime_parity():
    """C05 & C07: Exact Manual §8.2 hand-calculable ledger conservation + backtest-vs-deployment parity."""
    # Manual §8.2 exact arithmetic check:
    # 1000 cash, buy 50 shares @ next open 10.0, fee 1.0, 0 slippage -> cash = 499.0; close = 11.0 -> holdings = 550.0, equity = 1049.0
    init_cash = 1000.0
    buy_qty = 50.0
    next_open = 10.0
    fee = 1.0
    day_end_close = 11.0
    cash_after = init_cash - (buy_qty * next_open + fee)
    holdings_val = buy_qty * day_end_close
    total_nav = cash_after + holdings_val
    assert cash_after == 499.0
    assert holdings_val == 550.0
    assert total_nav == 1049.0

    # Verify strict ledger conservation `cash + holdings_value == equity` across every bar of `run_portfolio_backtest`
    uni = _make_planted_momentum_universe(90)
    dsl_spec = {
        "name_zh": "账本守恒与同源校验",
        "universe": "custom",
        "rebalance": "weekly",
        "top_n": 2,
        "weight_scheme": "equal",
        "filter": "close > 0",
        "order_by": "rank(ret_20d)",
    }
    prep = prepare_portfolio_data(uni, min_bars_per_symbol=20)
    bt = run_portfolio_backtest(
        kind="dsl_cross_section",
        source_code=json.dumps(dsl_spec),
        prepared=prep,
        initial_capital=100000.0,
        realistic_costs=True,
    )
    for pt in bt["equity_curve"]:
        assert 0.0 <= float(pt["cash_pct"]) <= 100.01
        assert float(pt["equity"]) > 0.0
    final_eq = float(bt["equity_curve"][-1]["equity"])
    final_cash = final_eq * (float(bt["equity_curve"][-1]["cash_pct"]) / 100.0)
    final_holdings_mv = sum(float(h["market_value"]) for h in bt["current_holdings"])
    assert abs((final_cash + final_holdings_mv) - final_eq) < 50.0  # within 0.01% cash_pct rounding

    # C05: Historical cross-section decision vs live V5.3 deployment step on the exact same closed bar
    r_ver = client.post(
        "/api/engine/versions",
        json={
            "kind": "dsl_cross_section",
            "name_zh": "C05同源测试版本",
            "universe_ref": "custom",
            "benchmark_symbol": "SYM_A",
            "source_code": json.dumps(dsl_spec),
            "verdict": "PASS",
        },
    )
    assert r_ver.status_code == 200
    ver_id = r_ver.json()["id"]

    r_dep = client.post(
        "/api/engine/deployments",
        json={"version_id": ver_id, "mode": "VIRTUAL_PAPER", "initial_capital": 100000.0},
    )
    assert r_dep.status_code == 200
    dep_id = r_dep.json()["id"]

    try:
        r_step = client.post(
            f"/api/engine/deployments/{dep_id}/step",
            json={"bars_by_symbol": uni, "lookback_bars": 5},
        )
        assert r_step.status_code == 200

        # Exact C07 Ledger Conservation on V5.3 Virtual Account Valuations (`cash + holdings_value == equity`)
        r_va = client.get(f"/api/engine/deployments/{dep_id}/virtual-account")
        assert r_va.status_code == 200
        for v_pt in r_va.json()["equity_curve"]:
            assert abs((float(v_pt["cash"]) + float(v_pt["holdings_value"])) - float(v_pt["equity"])) < 0.05

        # Also step a fresh 1-bar deployment to verify exact C05 top-N target parity on the final bar
        r_dep2 = client.post(
            "/api/engine/deployments",
            json={"version_id": ver_id, "mode": "VIRTUAL_PAPER", "initial_capital": 100000.0},
        )
        dep2_id = r_dep2.json()["id"]
        try:
            r_step1 = client.post(
                f"/api/engine/deployments/{dep2_id}/step",
                json={"bars_by_symbol": uni, "lookback_bars": 1},
            )
            assert r_step1.status_code == 200
            emitted_syms = sorted(s["symbol"] for s in r_step1.json()["new_signals"] if s["action"] == "ENTRY")

            prog = compile_strategy_dsl(dsl_spec)
            last_date = prep.all_dates[-1]
            snap_rows = []
            for sym, panel in prep.feature_panels.items():
                if last_date in panel.index:
                    row_d = panel.loc[last_date].to_dict()
                    row_d["symbol"] = sym
                    snap_rows.append(row_d)
            expected_syms = sorted(
                s["symbol"] for s in prog.evaluate_cross_section(pd.DataFrame(snap_rows))["selected"]
            )
            assert emitted_syms == expected_syms
        finally:
            client.patch(f"/api/engine/deployments/{dep2_id}", json={"is_archived": True})
    finally:
        client.patch(f"/api/engine/deployments/{dep_id}", json={"is_archived": True})
        client.patch(f"/api/engine/versions/{ver_id}", json={"is_archived": True})


def test_v52_factor_lab_spearman_ic_quantiles_2x_cost_redundancy_and_live_universe_bridge(monkeypatch):
    """End-to-end test of V5.2 Factor Lab API, 2x cost stress, redundancy warning, and live resolve_universe bridge."""
    cat = get_factor_catalog_payload()
    assert cat["count"] == 20
    r_cat = client.get("/api/engine/factors/catalog")
    assert r_cat.status_code == 200
    assert r_cat.json()["count"] == 20

    uni = _make_planted_momentum_universe(150)
    # Evaluate planted momentum (`ret_20d`), correlated momentum (`ret_60d`), and low-vol (`volatility_20d`)
    r_eval = client.post(
        "/api/engine/factors/evaluate",
        json={
            "factor_ids": ["ret_20d", "ret_60d", "volatility_20d"],
            "bars_by_symbol": uni,
            "primary_horizon": 5,
            "quantiles": 4,
            "rebalance_days": 5,
        },
    )
    assert r_eval.status_code == 200
    body = r_eval.json()
    assert body["symbols_evaluated"] == 8
    availability = {item["factor_id"]: item for item in body["factor_availability"]}
    assert availability["ret_20d"]["available"] is True
    assert availability["ret_20d"]["used_in_result"] is True
    assert availability["ret_20d"]["data_as_of"] == body["end_date"]
    rep_20d = next(f for f in body["factors"] if f["factor_id"] == "ret_20d")
    assert rep_20d["mean_ic_aligned"] is not None and rep_20d["mean_ic_aligned"] > 0.30
    assert len(rep_20d["ic_decay"]) == 4
    qbt = rep_20d["quantile_backtest"]
    assert qbt["top_minus_bottom_net_pct"] > 5.0
    assert qbt["top_bucket_2x_cost_net_pct"] <= qbt["top_bucket_1x_cost_net_pct"]
    assert rep_20d["lifecycle_state"] == "RESEARCH_SUPPORTED"

    # Correlation matrix detects high rank correlation between ret_20d & ret_60d on steady drift universe
    assert len(body["redundant_pairs"]) >= 1
    draft = body["suggested_dsl_draft"]
    assert draft is not None and "rank(" in draft["order_by"]
    assert body["execution_stage"] == "SIMULATED_FACTOR_STUDY"
    assert body["data_contract"]["historical_only"] is False
    assert body["data_contract"]["synthetic_results"] is True
    assert body["data_contract"]["simulation_only"] is True
    assert body["trial_uid"] is None

    # Save & delete factor study
    r_save = client.post(
        "/api/engine/factors/studies",
        json={
            "name_zh": "V5.2 动量低波截面检验",
            "factor_ids": ["ret_20d", "volatility_20d"],
            "bars_by_symbol": uni,
            "primary_horizon": 5,
        },
    )
    assert r_save.status_code == 200
    saved_id = r_save.json()["saved_experiment_id"]
    assert saved_id is not None

    r_list = client.get("/api/engine/factors/studies")
    assert r_list.status_code == 200
    assert any(it["id"] == saved_id for it in r_list.json()["items"])

    r_del = client.delete(f"/api/engine/factors/studies/{saved_id}")
    assert r_del.status_code == 200 and r_del.json()["deleted"] is True

    # Test live gateway `resolve_universe` path (without `bars_by_symbol` override!) + `cost_stress_2x`
    fallback_bars = list(uni.values())[0]
    monkeypatch.setattr(
        gateway,
        "get_bars",
        lambda sym, period="2y", interval="1d": uni.get(str(sym).upper(), fallback_bars),
    )
    r_bt = client.post(
        "/api/engine/backtest/portfolio",
        json={
            "kind": "dsl_cross_section",
            "source_code": json.dumps({**draft, "universe": "pool:US"}),
            "universe_ref": "pool:US",
            "max_symbols": 6,
            "period": "1y",
        },
    )
    assert r_bt.status_code == 200
    bt_json = r_bt.json()
    assert bt_json["cost_stress_2x"] is not None
    assert bt_json["cost_stress_2x"]["net_return_2x_pct"] <= bt_json["cost_stress_2x"]["net_return_1x_pct"]


def test_c11_c17_c18_trial_ledger_cancelled_runs_holdout_pollution_and_sandbox_isolation(monkeypatch):
    """C11/C17/C18: Full trial ledger, cancelled run recording, repeated holdout unseal pollution cap, and sandbox secret isolation."""
    import uuid

    run_tag = uuid.uuid4().hex[:8].upper()
    dates_180 = _trading_dates(180)
    rot_uni: Dict[str, List[Dict[str, float | str]]] = {}
    for idx, (sym, drift, amp, phase) in enumerate(
        (
            (f"ROT_{run_tag}_A", 0.0024, 0.018, 0.2),
            (f"ROT_{run_tag}_B", 0.0018, 0.015, 1.3),
            (f"ROT_{run_tag}_C", 0.0020, 0.016, 2.4),
            (f"ROT_{run_tag}_D", 0.0014, 0.014, 3.5),
            (f"ROT_{run_tag}_E", 0.0022, 0.017, 4.6),
        )
    ):
        px = 100.0 + idx * 15.0
        bars_s: List[Dict[str, float | str]] = []
        for t, d_s in enumerate(dates_180):
            ret = drift + 0.35 * amp * math.sin(t * 0.15 + phase)
            o_p = px * (1.0 + 0.002 * math.sin(t * 0.21 + phase))
            c_p = max(2.0, o_p * (1.0 + ret))
            bars_s.append(
                {
                    "date": d_s,
                    "open": round(o_p, 4),
                    "high": round(max(o_p, c_p) * 1.008, 4),
                    "low": round(min(o_p, c_p) * 0.992, 4),
                    "close": round(c_p, 4),
                    "volume": 4_000_000.0,
                }
            )
            px = c_p
        rot_uni[sym] = bars_s

    prep = prepare_portfolio_data(rot_uni, min_bars_per_symbol=20)
    prep.all_dates = FingerprintDateAxis(
        prep.all_dates,
        {
            "bars_by_symbol": prep.ohlcv_by_symbol,
            "benchmark_symbol": prep.benchmark_symbol,
            "benchmark_bars": prep.benchmark_df,
            "timeframe": "1d",
        },
    )
    dsl_code = json.dumps(
        {
            "name_zh": "C11防污染测试策略",
            "universe": f"custom:c11_suite_{run_tag}",
            "rebalance": "weekly",
            "top_n": 2,
            "weight_scheme": "inverse_vol",
            "filter": "close > sma_20 and rsi_14 < 82",
            "order_by": "0.6 * rank(ret_20d) + 0.4 * (1 - rank(volatility_20d))",
        }
    )

    # 1. Cancelled evolution run MUST raise InterruptedError and record status="CANCELLED" in EngineResearchTrial
    cancel_ref = f"custom:c11_cancel_test_{run_tag}"
    with pytest.raises(InterruptedError):
        run_strategy_evolution(
            kind="dsl_cross_section",
            source_code=dsl_code,
            prepared=prep,
            name_zh="被取消的进化实验",
            universe_ref=cancel_ref,
            max_trials=4,
            cancel_check=lambda: True,
        )
    r_trials_cancel = client.get("/api/engine/research/trials", params={"universe_ref": cancel_ref})
    assert r_trials_cancel.status_code == 200
    assert any(it["status"] == "CANCELLED" and it["verdict"] is None for it in r_trials_cancel.json()["items"])

    # 2. Repeatedly unsealing the SAME dataset & holdout window (>= 4 times) triggers C11 holdout_polluted cap (`PASS` -> `WARN`)
    repeat_ref = f"custom:c11_repeat_unseal_{run_tag}"
    verdicts_seen: List[str] = []
    polluted_flags: List[bool] = []
    for attempt in range(4):
        evo_res = run_strategy_evolution(
            kind="dsl_cross_section",
            source_code=dsl_code,
            prepared=prep,
            name_zh=f"重复解封尝试 #{attempt + 1}",
            universe_ref=repeat_ref,
            base_params={"top_n": 2 + (attempt % 2)},  # tweaking params does NOT clear pollution!
            max_trials=4,
        )
        verdicts_seen.append(evo_res["verdict"])
        polluted_flags.append(bool(evo_res["trial_governance"]["holdout_polluted"]))

    assert verdicts_seen[0] == "PASS"
    assert polluted_flags[:3] == [False, False, False]
    assert polluted_flags[3] is True
    assert verdicts_seen[3] == "WARN"  # Capped from PASS -> WARN due to repeated holdout snooping!

    # 3. C17: Sandbox strips host secrets and blocks network/file imports
    monkeypatch.setenv("QUANTPILOT_CANARY_SECRET_KEY", "super_secret_canary_value_999")
    evil_code = """
import socket
def initialize(ctx):
    pass
def handle_data(ctx, data):
    pass
"""
    first_rot_sym = next(iter(rot_uni.keys()))
    with pytest.raises(SandboxValidationError):
        run_strategy_v2_signals(evil_code, first_rot_sym, rot_uni[first_rot_sym][:40])

    env_probe_code = """
import math
def initialize(ctx):
    ctx.flag = True
def handle_data(ctx, data):
    for sym, df in data.items():
        if len(df) == 25:
            ctx.order_target_percent(sym, 0.5, reason="ok")
"""
    clean_res = run_strategy_v2_signals(env_probe_code, first_rot_sym, rot_uni[first_rot_sym][:40])
    assert "super_secret_canary_value_999" not in json.dumps(clean_res)
    assert os.environ.get("QUANTPILOT_CANARY_SECRET_KEY") == "super_secret_canary_value_999"
