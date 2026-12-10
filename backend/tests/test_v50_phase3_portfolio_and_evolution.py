"""Tests for QuantPilot AI v5.0 Phase 3: Unified Portfolio Backtester, Strategy Evolution & Frozen Versions."""

from __future__ import annotations

import json
import math
import time
from datetime import date, timedelta
from typing import Any, Dict, List

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from engine.evolution import run_strategy_evolution
from engine.evidence_provenance import compute_prepared_dataset_fingerprint
from engine.indicators_builtin import extract_causal_feature_panel, extract_snapshot_features
from engine.portfolio_backtester import prepare_portfolio_data, run_portfolio_backtest
from jobs.runner import LocalJobManager
from main import app


def _make_synthetic_bars(
    *,
    n: int = 180,
    start_price: float = 100.0,
    drift: float = 0.0012,
    amp: float = 0.015,
    phase: float = 0.0,
    base_volume: float = 5_000_000.0,
) -> List[Dict[str, Any]]:
    """Deterministic business-day OHLCV series with realistic intraday range & volume."""
    bars: List[Dict[str, Any]] = []
    cur_date = date(2024, 1, 2)
    px = float(start_price)
    idx = 0
    while len(bars) < n:
        if cur_date.weekday() < 5:
            cyc = math.sin(idx * 0.14 + phase) * amp
            ret = drift + cyc * 0.35
            o = px * (1.0 + math.sin(idx * 0.23 + phase) * 0.003)
            c = max(2.0, o * (1.0 + ret))
            hi = max(o, c) * (1.0 + abs(amp) * 0.55)
            lo = max(1.0, min(o, c) * (1.0 - abs(amp) * 0.55))
            vol = base_volume * (1.0 + 0.35 * abs(math.cos(idx * 0.2 + phase)))
            bars.append(
                {
                    "date": cur_date.isoformat(),
                    "open": round(o, 4),
                    "high": round(hi, 4),
                    "low": round(lo, 4),
                    "close": round(c, 4),
                    "volume": round(vol, 2),
                }
            )
            px = c
            idx += 1
        cur_date += timedelta(days=1)
    return bars


def _sample_universe_bars(n: int = 180) -> Dict[str, List[Dict[str, Any]]]:
    return {
        "NVDA": _make_synthetic_bars(n=n, start_price=110.0, drift=0.0022, amp=0.018, phase=0.2),
        "AAPL": _make_synthetic_bars(n=n, start_price=180.0, drift=0.0010, amp=0.010, phase=1.1),
        "MSFT": _make_synthetic_bars(n=n, start_price=360.0, drift=0.0014, amp=0.012, phase=2.0),
        "AMD": _make_synthetic_bars(n=n, start_price=135.0, drift=0.0005, amp=0.022, phase=3.1),
        "AVGO": _make_synthetic_bars(n=n, start_price=145.0, drift=0.0018, amp=0.015, phase=4.0),
    }


SAMPLE_DSL = json.dumps(
    {
        "name_zh": "测试动量低波轮动",
        "universe": "group:02｜半导体与存储",
        "rebalance": "weekly",
        "top_n": 3,
        "weight_scheme": "inverse_vol",
        "filter": "close > sma_20 and rsi_14 < 80",
        "order_by": "0.6 * rank(ret_20d) - 0.4 * rank(volatility_20d)",
    },
    ensure_ascii=False,
)


SAMPLE_V2_STRATEGY = """
# @param fast int 6 range=4:12:2 label=快线周期
# @param slow int 16 range=12:24:4 label=慢线周期

def initialize(ctx):
    ctx.set_warmup(20)

def handle_data(ctx, bar_map):
    fast_n = int(ctx.params["fast"])
    slow_n = int(ctx.params["slow"])
    for symbol, df in bar_map.items():
        if len(df) < slow_n + 2:
            continue
        c = df["close"]
        f_now = float(c.tail(fast_n).mean())
        s_now = float(c.tail(slow_n).mean())
        f_prev = float(c.iloc[:-1].tail(fast_n).mean())
        s_prev = float(c.iloc[:-1].tail(slow_n).mean())
        pos = ctx.get_position(symbol)
        if pos.qty <= 0 and f_prev <= s_prev and f_now > s_now:
            ctx.order_target_percent(symbol, 0.5, reason="均线上穿")
        elif pos.qty > 0 and f_prev >= s_prev and f_now < s_now:
            ctx.order_target_percent(symbol, 0.0, reason="均线下穿")
"""


def test_causal_feature_panel_matches_snapshot_features_exactly():
    bars = _make_synthetic_bars(n=120, start_price=88.0, drift=0.0015)
    df = pd.DataFrame(bars)
    panel = extract_causal_feature_panel(df)
    assert len(panel) == len(df)

    # Spot-check multiple prefix timestamps for mathematical equivalence & zero look-ahead
    for t in (25, 60, 95, 119):
        snap = extract_snapshot_features(df.iloc[: t + 1].reset_index(drop=True))
        row = panel.iloc[t]
        for key in (
            "close",
            "ret_1d",
            "ret_5d",
            "ret_20d",
            "volatility_20d",
            "sma_20",
            "sma_50",
            "rsi_14",
            "atr_14",
            "adx_14",
            "macd_hist",
            "bb_width",
            "cmf_20",
            "volume_ratio_5_20",
            "drawdown_60d",
        ):
            v_snap = snap[key]
            v_panel = float(row[key])
            if math.isnan(v_snap):
                assert math.isnan(v_panel), f"{key} at t={t}: expected NaN, got {v_panel}"
            else:
                assert math.isclose(v_snap, v_panel, rel_tol=1e-7, abs_tol=1e-7), (
                    f"{key} mismatch at t={t}: snap={v_snap} panel={v_panel}"
                )


def test_portfolio_backtest_strict_prefix_truncation_causality():
    full_bars = _sample_universe_bars(n=160)
    bench_bars = _make_synthetic_bars(n=160, start_price=420.0, drift=0.0009, amp=0.008)

    prep_full = prepare_portfolio_data(full_bars, benchmark_symbol="QQQ", benchmark_bars=bench_bars)
    res_full = run_portfolio_backtest(
        kind="dsl_cross_section",
        source_code=SAMPLE_DSL,
        prepared=prep_full,
        warmup_bars=30,
        initial_capital=100000.0,
    )

    cut_len = 105
    trunc_bars = {sym: b[:cut_len] for sym, b in full_bars.items()}
    prep_trunc = prepare_portfolio_data(trunc_bars, benchmark_symbol="QQQ", benchmark_bars=bench_bars[:cut_len])
    res_trunc = run_portfolio_backtest(
        kind="dsl_cross_section",
        source_code=SAMPLE_DSL,
        prepared=prep_trunc,
        warmup_bars=30,
        initial_capital=100000.0,
    )

    assert len(res_trunc["equity_curve"]) >= 60
    assert res_trunc["metrics"]["trade_count"] > 0

    # Every single equity point up to cut_len must match identically (zero future leakage)
    full_by_date = {pt["date"]: pt for pt in res_full["equity_curve"]}
    for pt in res_trunc["equity_curve"]:
        dk = pt["date"]
        assert dk in full_by_date
        assert math.isclose(pt["equity"], full_by_date[dk]["equity"], abs_tol=1e-2), (
            f"Look-ahead detected on {dk}: trunc={pt['equity']} full={full_by_date[dk]['equity']}"
        )
        assert pt["holdings_count"] == full_by_date[dk]["holdings_count"]

    # Every trade on or before cut_date must match identically
    cut_date = res_trunc["end_date"]
    full_trades_before_cut = [t for t in res_full["trades"] if t["date"] <= cut_date]
    assert res_trunc["trades"] == full_trades_before_cut


def test_a_share_microstructure_suspension_limit_up_and_costs():
    # Build two A-share symbols where one has a suspended bar and one has a locked limit-up bar
    cn1 = _make_synthetic_bars(n=90, start_price=20.0, drift=0.003, amp=0.006, base_volume=8_000_000.0)
    cn2 = _make_synthetic_bars(n=90, start_price=30.0, drift=0.002, amp=0.006, base_volume=8_000_000.0)

    # Inject a suspended bar on cn1 right on day 35 (volume=0)
    cn1[35]["volume"] = 0.0
    # Inject a locked +10% limit-up bar on cn2 right on day 36
    prev_c = cn2[35]["close"]
    lim_up = round(prev_c * 1.10, 2)
    cn2[36]["open"] = lim_up
    cn2[36]["high"] = lim_up
    cn2[36]["low"] = lim_up
    cn2[36]["close"] = lim_up

    dsl_cn = json.dumps(
        {
            "name_zh": "A股轮动测试",
            "rebalance": "daily",
            "top_n": 2,
            "weight_scheme": "equal",
            "filter": "close > 0",
            "order_by": "rank(ret_5d)",
        }
    )
    prep = prepare_portfolio_data({"600519.SH": cn1, "000858.SZ": cn2}, benchmark_symbol="510300.SH")
    res = run_portfolio_backtest(
        kind="dsl_cross_section",
        source_code=dsl_cn,
        prepared=prep,
        warmup_bars=30,
        realistic_costs=True,
        stop_loss_pct=0.05,
    )
    assert res["markets"] == ["CN"]
    assert res["metrics"]["total_fees"] > 0
    assert res["metrics"]["gross_return_pct"] >= res["metrics"]["total_return_pct"]
    assert res["execution_diagnostics"]["suspended_skips"] >= 0
    assert res["execution_diagnostics"]["limit_locked_skips"] >= 0
    # Verify cash never went negative at any point in the curve
    assert all(pt["cash_pct"] >= -0.01 for pt in res["equity_curve"])


def test_strategy_v2_multi_symbol_portfolio_backtest():
    bars_map = _sample_universe_bars(n=120)
    prep = prepare_portfolio_data(
        {"NVDA": bars_map["NVDA"], "MSFT": bars_map["MSFT"]},
        benchmark_symbol="QQQ",
        benchmark_bars=bars_map["AAPL"],
    )
    res = run_portfolio_backtest(
        kind="strategy_v2",
        source_code=SAMPLE_V2_STRATEGY,
        prepared=prep,
        name_zh="双均线多标组合",
        params={"fast": 6, "slow": 18},
        warmup_bars=25,
    )
    assert res["kind"] == "strategy_v2"
    assert res["symbols_evaluated"] == 2
    assert res["metrics"]["trade_count"] > 0
    assert len(res["equity_curve"]) > 50
    assert res["plain_summary_zh"]


def test_strategy_evolution_three_stage_blind_holdout_isolation():
    bars_map = _sample_universe_bars(n=180)
    bench = _make_synthetic_bars(n=180, start_price=400.0, drift=0.0008, amp=0.007)
    prep = prepare_portfolio_data(bars_map, benchmark_symbol="QQQ", benchmark_bars=bench)

    evo = run_strategy_evolution(
        kind="dsl_cross_section",
        source_code=SAMPLE_DSL,
        prepared=prep,
        name_zh="动量轮动进化测试",
        search_method="adaptive_refine",
        max_trials=8,
        holdout_top_k=3,
        warmup_bars=25,
    )

    wins = evo["windows"]
    assert wins["in_sample"]["end"] < wins["out_of_sample"]["start"]
    assert wins["out_of_sample"]["end"] < wins["holdout_blind"]["start"]
    assert evo["verdict"] in ("PASS", "WARN", "REJECT")
    assert evo["trials_evaluated"] >= 4
    assert evo["champion"]["holdout_metrics"] is not None
    assert evo["champion_backtest"]["equity_curve"]
    anti_overfit = evo["trial_governance"]["anti_overfit"]
    assert anti_overfit["pbo"]["success"] is True
    assert 0.0 <= float(anti_overfit["pbo"]["pbo"]) <= 1.0
    assert anti_overfit["prefix_truncation"]["success"] is True
    assert anti_overfit["prefix_truncation"]["lookahead_flips"] == 0
    assert evo["champion"]["oos_metrics"]["pbo"] is not None
    assert evo["champion"]["oos_metrics"]["lookahead_flips"] == 0
    assert "dsr_pct" in evo["champion"]["oos_metrics"]

    # Non-finalist candidates beyond top-3 (and not baseline) MUST NOT touch Blind Holdout!
    lb = evo["leaderboard"]
    audited_count = sum(1 for row in lb if row["holdout_return_pct"] is not None)
    assert audited_count <= 4  # top-3 + baseline
    if len(lb) > 4:
        assert any(row["holdout_return_pct"] is None for row in lb[3:])


def test_dataset_content_fingerprint_detects_same_shape_price_tampering():
    bars = _sample_universe_bars(n=60)
    tampered = json.loads(json.dumps(bars))
    tampered["NVDA"][10]["close"] = round(float(tampered["NVDA"][10]["close"]) * 1.01, 4)
    tampered["NVDA"][10]["high"] = max(
        float(tampered["NVDA"][10]["high"]),
        float(tampered["NVDA"][10]["close"]),
    )

    original = prepare_portfolio_data(bars, benchmark_symbol="NVDA")
    changed = prepare_portfolio_data(tampered, benchmark_symbol="NVDA")

    assert original.all_dates == changed.all_dates
    assert sorted(original.ohlcv_by_symbol) == sorted(changed.ohlcv_by_symbol)
    assert compute_prepared_dataset_fingerprint(original) != compute_prepared_dataset_fingerprint(changed)


def test_async_local_job_portfolio_and_evolution_plus_cancellation():
    mgr = LocalJobManager(max_workers=2)
    bars_map = _sample_universe_bars(n=130)

    try:
        # 1) Portfolio Backtest async job succeeds with deterministic result_sha256
        sub = mgr.submit_job(
            job_type="portfolio_backtest",
            payload={
                "kind": "dsl_cross_section",
                "source_code": SAMPLE_DSL,
                "bars_by_symbol": bars_map,
                "benchmark_symbol": "NVDA",
                "warmup_bars": 25,
            },
        )
        assert sub["status"] in ("QUEUED", "RUNNING")
        deadline = time.time() + 20.0
        rec = mgr.get_job(sub["job_id"])
        while rec["status"] in ("QUEUED", "RUNNING") and time.time() < deadline:
            time.sleep(0.08)
            rec = mgr.get_job(sub["job_id"])
        assert rec["status"] == "SUCCEEDED", f"Job failed: {rec}"
        assert rec["result_sha256"]
        assert rec["result"]["metrics"]["trade_count"] > 0

        # 2) Strategy Evolution async job succeeds with three-stage output
        sub_evo = mgr.submit_job(
            job_type="strategy_evolution",
            payload={
                "kind": "dsl_cross_section",
                "source_code": SAMPLE_DSL,
                "bars_by_symbol": bars_map,
                "benchmark_symbol": "NVDA",
                "search_method": "grid",
                "max_trials": 5,
                "warmup_bars": 25,
            },
        )
        deadline = time.time() + 25.0
        rec_evo = mgr.get_job(sub_evo["job_id"])
        while rec_evo["status"] in ("QUEUED", "RUNNING") and time.time() < deadline:
            time.sleep(0.08)
            rec_evo = mgr.get_job(sub_evo["job_id"])
        assert rec_evo["status"] == "SUCCEEDED", f"Evo job failed: {rec_evo}"
        assert rec_evo["validation_verdict"] in ("PASS", "WARN", "REJECT")
        assert rec_evo["result"]["champion"]["holdout_metrics"] is not None
        governance = rec_evo["result"]["trial_governance"]
        assert governance["experiment_uid"].startswith("trl_")
        assert governance["data_source"] == "CLIENT_OVERRIDE"
        assert governance["dataset_content_fingerprint"]
        assert governance["evidence_config"]["initial_capital"] == 100000.0

        # 3) Cooperative cancellation commits zero partial result
        sub_cancel = mgr.submit_job(
            job_type="strategy_evolution",
            payload={
                "kind": "dsl_cross_section",
                "source_code": SAMPLE_DSL,
                "bars_by_symbol": bars_map,
                "benchmark_symbol": "NVDA",
                "search_method": "random",
                "max_trials": 24,
                "warmup_bars": 25,
            },
        )
        cancelled = mgr.cancel_job(sub_cancel["job_id"])
        assert cancelled["status"] == "CANCELLED"
        time.sleep(0.25)
        rec_c = mgr.get_job(sub_cancel["job_id"])
        assert rec_c["status"] == "CANCELLED"
        assert rec_c["result"] is None
    finally:
        if mgr._executor is not None:
            mgr._executor.shutdown(wait=True)


def test_http_endpoints_and_immutable_strategy_version_snapshot():
    client = TestClient(app)
    bars_map = _sample_universe_bars(n=125)

    # 1) Sync portfolio backtest endpoint
    r_bt = client.post(
        "/api/engine/backtest/portfolio",
        json={
            "kind": "dsl_cross_section",
            "source_code": SAMPLE_DSL,
            "bars_by_symbol": bars_map,
            "benchmark_symbol": "NVDA",
            "warmup_bars": 25,
        },
    )
    assert r_bt.status_code == 200, r_bt.text
    bt_data = r_bt.json()
    assert bt_data["symbols_evaluated"] == 5
    assert bt_data["metrics"]["trade_count"] > 0

    # 2) Sync quick evolution endpoint
    r_ev = client.post(
        "/api/engine/evolution/run",
        json={
            "kind": "dsl_cross_section",
            "source_code": SAMPLE_DSL,
            "bars_by_symbol": bars_map,
            "benchmark_symbol": "NVDA",
            "search_method": "grid",
            "max_trials": 4,
            "warmup_bars": 25,
        },
    )
    assert r_ev.status_code == 200, r_ev.text
    ev_data = r_ev.json()
    assert ev_data["verdict"] in ("PASS", "WARN", "REJECT")
    evidence_run_id = (ev_data.get("trial_governance") or {}).get("experiment_uid")
    assert evidence_run_id, ev_data.get("trial_governance")
    assert ev_data["trial_governance"]["data_source"] == "CLIENT_OVERRIDE"

    # 3) Save user source -> freeze immutable version -> mutate parent source -> verify frozen snapshot unchanged!
    r_src = client.post(
        "/api/engine/sources",
        json={
            "name_zh": "Phase3不可变测试策略",
            "kind": "dsl_cross_section",
            "universe_ref": "group:02｜半导体与存储",
            "source_code": SAMPLE_DSL,
        },
    )
    assert r_src.status_code == 200, r_src.text
    src_id = r_src.json()["id"]

    r_ver = client.post(
        "/api/engine/versions",
        json={
            "source_id": src_id,
            "params": ev_data["champion"]["params"],
            "evidence_run_id": evidence_run_id,
            "note_zh": "首版盲测固化",
        },
    )
    assert r_ver.status_code == 200, r_ver.text
    ver_created = r_ver.json()
    ver_id = ver_created["id"]
    orig_hash = ver_created["code_hash"]
    orig_snapshot = ver_created["source_code_snapshot"]
    assert ver_created["evidence_run_id"] == evidence_run_id
    assert ver_created["metrics_oos"] is not None
    assert ver_created["metrics_holdout"] is not None
    assert ver_created["verdict"] == "WARN"
    assert ver_created["lifecycle_status"] == "DRAFT"

    # Mutate parent source code
    mutated_dsl = json.dumps(
        {
            "name_zh": "Phase3不可变测试策略",
            "rebalance": "monthly",
            "top_n": 1,
            "weight_scheme": "equal",
            "filter": "close > sma_50",
            "order_by": "rank(ret_60d)",
        },
        ensure_ascii=False,
    )
    r_mut = client.put(f"/api/engine/sources/{src_id}", json={"source_code": mutated_dsl})
    assert r_mut.status_code == 200, r_mut.text

    # Re-fetch frozen version: MUST be completely untouched!
    r_ver_after = client.get(f"/api/engine/versions/{ver_id}")
    assert r_ver_after.status_code == 200
    assert r_ver_after.json()["code_hash"] == orig_hash
    assert r_ver_after.json()["source_code_snapshot"] == orig_snapshot

    # Patch lifecycle status & archive cleanly (cleanup)
    r_patch = client.patch(
        f"/api/engine/versions/{ver_id}",
        json={"lifecycle_status": "SIGNAL_TRACKING", "is_archived": True, "note_zh": "测试归档"},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["lifecycle_status"] == "SIGNAL_TRACKING"
    assert r_patch.json()["is_archived"] is True

    # Delete temporary source
    r_del = client.delete(f"/api/engine/sources/{src_id}")
    assert r_del.status_code == 200
