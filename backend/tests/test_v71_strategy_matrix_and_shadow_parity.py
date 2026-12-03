"""Automated Invariant, Zero-Lookahead, Backtest-Shadow Parity & Empirical Validation Tests (V7.1).

Covers all 10 orthogonal strategies (6 US + 2 Crypto + 2 HK/CN), shared RiskOverlay
(regime shield, SGOV cash parking, vol-target, market-differentiated ATR stops),
accelerated Shadow Replay parity audit, and empirical IS/OOS/Holdout + correlation matrix.
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta
from typing import Any, Dict, List

import pytest

import database
from api.screener import MARKET_POOLS
from engine.autopilot import (
    DEFAULT_SHADOW_FLEET,
    _spec_source_and_params,
    ensure_default_shadow_fleet,
    list_orthogonal_strategy_templates,
)
from engine.deployments.deployment_runner import (
    create_deployment,
    replay_deployment_parity,
    step_deployment,
)
from engine.portfolio_backtester import prepare_portfolio_data, run_portfolio_backtest
from engine.portfolio_validator import validate_orthogonal_strategy_matrix
from engine.risk_overlay import default_risk_overlay_for_market
from models.engine_models import (
    EngineDeployment,
    EngineFormalSignal,
    EngineStrategyVersion,
    EngineVirtualOrder,
    EngineVirtualPosition,
    EngineVirtualValuation,
)


def _gen_bars(
    *,
    n: int = 160,
    start_price: float = 100.0,
    drift: float = 0.0012,
    amp: float = 0.015,
    phase: float = 0.0,
    gap_days: tuple[int, ...] = (),
    crash_window: tuple[int, int] | None = None,
    base_vol: float = 2_000_000.0,
) -> List[Dict[str, Any]]:
    """Deterministic multi-regime daily OHLCV bar generator (zero external I/O)."""
    out: List[Dict[str, Any]] = []
    d = datetime(2025, 1, 2)
    px = float(start_price)
    idx = 0
    while len(out) < n:
        if d.weekday() < 5:
            ret = drift + amp * math.sin(idx * 0.22 + phase)
            if crash_window and crash_window[0] <= idx <= crash_window[1]:
                ret = -0.025
            gap = 0.032 if idx in gap_days else 0.001 * math.cos(idx * 0.17 + phase)
            op = max(1.0, px * (1.0 + gap))
            cl = max(1.0, op * (1.0 + ret))
            hi = max(op, cl) * (1.018 if idx in gap_days else 1.011)
            lo = min(op, cl) * (0.996 if idx in gap_days else 0.989)
            vol = base_vol * (2.6 if idx in gap_days else (1.0 + 0.35 * math.sin(idx * 0.3 + phase)))
            out.append(
                {
                    "date": d.strftime("%Y-%m-%d"),
                    "open": round(op, 4),
                    "high": round(hi, 4),
                    "low": round(lo, 4),
                    "close": round(cl, 4),
                    "volume": round(max(1000.0, vol), 2),
                }
            )
            px = cl
            idx += 1
        d += timedelta(days=1)
    return out


def _make_synthetic_market_pack(market_group: str, n: int = 150) -> tuple[Dict[str, List[Dict[str, Any]]], List[Dict[str, Any]]]:
    if market_group == "CRYPTO":
        syms = {
            "BTC-USDT": _gen_bars(n=n, start_price=65000.0, drift=0.0018, amp=0.024, phase=0.1),
            "ETH-USDT": _gen_bars(n=n, start_price=3200.0, drift=0.0015, amp=0.028, phase=0.8),
            "SOL-USDT": _gen_bars(n=n, start_price=160.0, drift=0.0024, amp=0.034, phase=1.7, gap_days=(55, 95)),
            "BNB-USDT": _gen_bars(n=n, start_price=580.0, drift=0.0011, amp=0.020, phase=2.4),
            "LINK-USDT": _gen_bars(n=n, start_price=18.0, drift=0.0019, amp=0.030, phase=3.1),
        }
        return syms, syms["BTC-USDT"]
    if market_group == "US_ETF":
        syms = {
            "QQQ": _gen_bars(n=n, start_price=480.0, drift=0.0014, amp=0.012, phase=0.2, crash_window=(75, 92)),
            "SPY": _gen_bars(n=n, start_price=560.0, drift=0.0011, amp=0.009, phase=0.5, crash_window=(75, 92)),
            "SMH": _gen_bars(n=n, start_price=240.0, drift=0.0020, amp=0.018, phase=0.9, crash_window=(75, 92)),
            "XLE": _gen_bars(n=n, start_price=92.0, drift=0.0005, amp=0.014, phase=2.2),
            "GLD": _gen_bars(n=n, start_price=235.0, drift=0.0012, amp=0.007, phase=3.5),
            "TLT": _gen_bars(n=n, start_price=95.0, drift=0.0004, amp=0.008, phase=4.1),
            "SGOV": _gen_bars(n=n, start_price=100.3, drift=0.00018, amp=0.0002, phase=0.0),
        }
        return syms, syms["SPY"]
    if market_group == "HK":
        syms = {
            "0700.HK": _gen_bars(n=n, start_price=380.0, drift=0.0014, amp=0.016, phase=0.2),
            "9988.HK": _gen_bars(n=n, start_price=92.0, drift=0.0010, amp=0.018, phase=1.1),
            "3690.HK": _gen_bars(n=n, start_price=145.0, drift=0.0018, amp=0.022, phase=2.1),
            "2800.HK": _gen_bars(n=n, start_price=20.0, drift=0.0009, amp=0.011, phase=0.4),
        }
        return syms, syms["2800.HK"]
    if market_group == "CN":
        syms = {
            "600519.SH": _gen_bars(n=n, start_price=1550.0, drift=0.0008, amp=0.012, phase=0.2),
            "300750.SZ": _gen_bars(n=n, start_price=220.0, drift=0.0015, amp=0.018, phase=1.2),
            "600036.SH": _gen_bars(n=n, start_price=36.0, drift=0.0010, amp=0.011, phase=2.3),
            "510300.SH": _gen_bars(n=n, start_price=3.9, drift=0.0007, amp=0.009, phase=0.5),
        }
        return syms, syms["510300.SH"]
    # US equities + SGOV parking + QQQ/SPY benchmark
    syms = {
        "NVDA": _gen_bars(n=n, start_price=130.0, drift=0.0022, amp=0.022, phase=0.1, gap_days=(48, 92)),
        "TSM": _gen_bars(n=n, start_price=185.0, drift=0.0018, amp=0.016, phase=0.7, gap_days=(64,)),
        "MSFT": _gen_bars(n=n, start_price=420.0, drift=0.0012, amp=0.011, phase=1.3),
        "LLY": _gen_bars(n=n, start_price=820.0, drift=0.0015, amp=0.015, phase=2.2, gap_days=(78,)),
        "JPM": _gen_bars(n=n, start_price=225.0, drift=0.0011, amp=0.012, phase=3.1),
        "RKLB": _gen_bars(n=n, start_price=24.0, drift=0.0025, amp=0.028, phase=4.0, gap_days=(52, 105)),
        "SGOV": _gen_bars(n=n, start_price=100.2, drift=0.00018, amp=0.0002, phase=0.0),
    }
    bench = _gen_bars(n=n, start_price=490.0, drift=0.0012, amp=0.010, phase=0.4)
    return syms, bench


def _cleanup_version_and_deployments(ver_id: int) -> None:
    db = database.SessionLocal()
    try:
        dep_ids = [r[0] for r in db.query(EngineDeployment.id).filter_by(version_id=ver_id).all()]
        if dep_ids:
            db.query(EngineFormalSignal).filter(EngineFormalSignal.deployment_id.in_(dep_ids)).delete(synchronize_session=False)
            db.query(EngineVirtualOrder).filter(EngineVirtualOrder.deployment_id.in_(dep_ids)).delete(synchronize_session=False)
            db.query(EngineVirtualPosition).filter(EngineVirtualPosition.deployment_id.in_(dep_ids)).delete(synchronize_session=False)
            db.query(EngineVirtualValuation).filter(EngineVirtualValuation.deployment_id.in_(dep_ids)).delete(synchronize_session=False)
            db.query(EngineDeployment).filter(EngineDeployment.id.in_(dep_ids)).delete(synchronize_session=False)
        db.query(EngineStrategyVersion).filter_by(id=ver_id).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def test_v71_watchlist_catalog_and_pools_expanded():
    from intelligence.workbench_service import DEFAULT_STARTER_GROUPS, DEFAULT_STARTER_WATCHLIST

    assert len(DEFAULT_STARTER_WATCHLIST) >= 720
    assert len(DEFAULT_STARTER_GROUPS) == 19
    wl_syms = {it["symbol"] for it in DEFAULT_STARTER_WATCHLIST}
    for req in ("TSM", "RKLB", "VRT", "GEV", "CEG", "SGOV", "SHY", "GLD", "TLT", "XLF", "JNJ", "MA", "BTC-USDT", "ETH-USDT", "SOL-USDT", "LINK-USDT", "SUI-USDT"):
        assert req in wl_syms, f"Expected {req} in default watchlist catalog"

    assert len(MARKET_POOLS["US"]["symbols"]) == 21
    assert len(MARKET_POOLS["US_BROAD"]["symbols"]) >= 55
    assert len(MARKET_POOLS["US_ETF"]["symbols"]) >= 14
    assert {"GLD", "TLT", "SGOV", "SHY", "QQQ", "SPY"}.issubset(set(MARKET_POOLS["US_ETF"]["symbols"]))
    assert len(MARKET_POOLS["CRYPTO"]["symbols"]) == 10
    assert len(DEFAULT_SHADOW_FLEET) == 10


def test_v71_all_10_orthogonal_strategies_zero_lookahead_prefix_invariance():
    """Mathematical zero-lookahead proof across ALL 10 orthogonal strategies (6 US + 2 Crypto + 2 HK/CN).

    Violently mutating future bars AFTER cutoff date `T_cut` must produce 0.00 equity drift up to `T_cut`.
    """
    n_total = 150
    cut_idx = 105

    packs = {
        "US": _make_synthetic_market_pack("US", n=n_total),
        "US_ETF": _make_synthetic_market_pack("US_ETF", n=n_total),
        "CRYPTO": _make_synthetic_market_pack("CRYPTO", n=n_total),
        "HK": _make_synthetic_market_pack("HK", n=n_total),
        "CN": _make_synthetic_market_pack("CN", n=n_total),
    }

    for spec in DEFAULT_SHADOW_FLEET:
        mg = "US_ETF" if spec["universe_ref"] == "pool:US_ETF" else spec["market_group"]
        base_map, base_bench = packs[mg]
        cut_date = base_bench[cut_idx]["date"]

        # Mutated future dataset: multiply every bar AFTER cut_idx wildly
        mut_map: Dict[str, List[Dict[str, Any]]] = {}
        for s, bars in base_map.items():
            cloned = [dict(b) for b in bars]
            for j in range(cut_idx + 1, len(cloned)):
                factor = 1.85 if (j % 2 == 0) else 0.45
                cloned[j]["open"] = round(cloned[j]["open"] * factor, 4)
                cloned[j]["high"] = round(cloned[j]["high"] * factor, 4)
                cloned[j]["low"] = round(cloned[j]["low"] * factor, 4)
                cloned[j]["close"] = round(cloned[j]["close"] * factor, 4)
                cloned[j]["volume"] = round(cloned[j]["volume"] * 5.0, 2)
            mut_map[s] = cloned
        mut_bench = [dict(b) for b in base_bench]
        for j in range(cut_idx + 1, len(mut_bench)):
            mut_bench[j]["close"] = round(mut_bench[j]["close"] * 0.40, 4)
            mut_bench[j]["open"] = mut_bench[j]["close"]
            mut_bench[j]["high"] = mut_bench[j]["close"]
            mut_bench[j]["low"] = mut_bench[j]["close"]

        kind, src_json, _h, params = _spec_source_and_params(spec)
        prep_orig = prepare_portfolio_data(base_map, benchmark_symbol=spec["benchmark_symbol"], benchmark_bars=base_bench, min_bars_per_symbol=20)
        prep_mut = prepare_portfolio_data(mut_map, benchmark_symbol=spec["benchmark_symbol"], benchmark_bars=mut_bench, min_bars_per_symbol=20)

        res_a = run_portfolio_backtest(
            kind=kind,
            source_code=src_json,
            prepared=prep_orig,
            name_zh=spec["name_zh"],
            universe_ref=spec["universe_ref"],
            params=params,
            risk_overlay=spec["risk_overlay"],
            initial_capital=float(spec["initial_capital"]),
            end_date=cut_date,
            warmup_bars=30,
            lightweight=False,
        )
        res_b = run_portfolio_backtest(
            kind=kind,
            source_code=src_json,
            prepared=prep_mut,
            name_zh=spec["name_zh"],
            universe_ref=spec["universe_ref"],
            params=params,
            risk_overlay=spec["risk_overlay"],
            initial_capital=float(spec["initial_capital"]),
            end_date=cut_date,
            warmup_bars=30,
            lightweight=False,
        )
        assert res_a["equity_curve"] == res_b["equity_curve"], (
            f"Lookahead leakage detected in strategy {spec['template_id']}!"
        )


def test_v71_backtest_vs_shadow_replay_parity_and_ledger_conservation():
    """Verify accelerated historical shadow replay matches portfolio_backtester with exact ledger conservation."""
    database.init_db()
    checked_ids = {
        "autopilot_us_core_trend_v1",
        "autopilot_us_etf_dual_mom_v1",
        "autopilot_us_pead_drift_v1",
        "autopilot_us_chanlun_resonance_v1",
        "autopilot_crypto_trend_7x24_v1",
        "autopilot_crypto_liquidity_flow_v1",
        "autopilot_cn_bluechip_shield_v1",
    }
    packs = {
        "US": _make_synthetic_market_pack("US", n=120),
        "US_ETF": _make_synthetic_market_pack("US_ETF", n=120),
        "CRYPTO": _make_synthetic_market_pack("CRYPTO", n=120),
        "CN": _make_synthetic_market_pack("CN", n=120),
    }

    for spec in DEFAULT_SHADOW_FLEET:
        if spec["template_id"] not in checked_ids:
            continue
        mg = "US_ETF" if spec["universe_ref"] == "pool:US_ETF" else spec["market_group"]
        bars_map, bench_bars = packs[mg]
        kind, src_json, code_hash, params = _spec_source_and_params(spec)

        db = database.SessionLocal()
        try:
            ver = EngineStrategyVersion(
                template_id=f"test_parity_{spec['template_id']}",
                version_tag="v-parity-test",
                name_zh=f"[Parity] {spec['name_zh']}",
                kind=kind,
                universe_ref=spec["universe_ref"],
                benchmark_symbol=spec["benchmark_symbol"],
                code_hash=code_hash,
                source_code_snapshot=src_json,
                params_json=json.dumps(params, ensure_ascii=False, sort_keys=True),
                verdict="PASS",
                verdict_summary_zh="parity test",
                lifecycle_status="PAPER",
                is_archived=False,
            )
            db.add(ver)
            db.commit()
            db.refresh(ver)
            ver_id = int(ver.id)
        finally:
            db.close()

        try:
            dep = create_deployment(
                {
                    "version_id": ver_id,
                    "mode": "VIRTUAL_PAPER",
                    "name_zh": f"Parity-{spec['template_id']}",
                    "universe_ref": spec["universe_ref"],
                    "benchmark_symbol": spec["benchmark_symbol"],
                    "initial_capital": float(spec["initial_capital"]),
                    "max_allowed_dd_pct": float(spec["max_allowed_dd_pct"]),
                }
            )
            dep_id = int(dep["id"])

            audit = replay_deployment_parity(
                dep_id,
                lookback_bars=55,
                bars_by_symbol=bars_map,
                benchmark_bars=bench_bars,
                max_nav_drift_bps=250.0,
            )
            assert audit["trading_days"] >= 40
            assert audit["ledger_max_conservation_error"] < 0.05, (
                f"{spec['template_id']} broke cash+holdings==equity conservation!"
            )
            assert audit["parity_verdict"] == "PASS", (
                f"{spec['template_id']} parity drift too wide: {audit['summary_plain_zh']}"
            )

            # Verify live deployment was NOT mutated by replay_deployment_parity
            db_chk = database.SessionLocal()
            try:
                live_dep = db_chk.query(EngineDeployment).filter_by(id=dep_id).first()
                assert live_dep is not None and live_dep.last_watermark_date is None
                # Also verify zero ephemeral __replay_audit rows left behind
                leftovers = db_chk.query(EngineDeployment).filter(
                    EngineDeployment.name_zh.like(f"__replay_audit_{dep_id}_%")
                ).count()
                assert leftovers == 0
            finally:
                db_chk.close()
        finally:
            _cleanup_version_and_deployments(ver_id)


def test_v71_risk_overlay_market_stops_and_etf_defensive_rotation():
    """Verify US (-8%) vs Crypto (-14%) differentiated stops and ETF Dual Momentum defensive rotation."""
    # 1. Market-differentiated stop-loss check
    us_cfg = default_risk_overlay_for_market("US")
    crypto_cfg = default_risk_overlay_for_market("CRYPTO")
    assert us_cfg.max_stop_loss_pct == pytest.approx(0.08)
    assert crypto_cfg.max_stop_loss_pct == pytest.approx(0.14)
    assert crypto_cfg.atr_stop_mult > us_cfg.atr_stop_mult

    # 2. ETF Dual Momentum switches to GLD/SGOV during deep equity crash
    bars_map, bench = _make_synthetic_market_pack("US_ETF", n=140)
    # Force deep prolonged bear market across equity ETFs in second half
    for eq_sym in ("QQQ", "SPY", "SMH", "XLE"):
        for j in range(60, 140):
            prev_c = bars_map[eq_sym][j - 1]["close"]
            c = round(max(10.0, prev_c * 0.992), 4)
            bars_map[eq_sym][j]["open"] = prev_c
            bars_map[eq_sym][j]["close"] = c
            bars_map[eq_sym][j]["high"] = max(prev_c, c)
            bars_map[eq_sym][j]["low"] = min(prev_c, c)

    etf_spec = next(s for s in DEFAULT_SHADOW_FLEET if s["template_id"] == "autopilot_us_etf_dual_mom_v1")
    kind, src_json, _h, params = _spec_source_and_params(etf_spec)
    prep = prepare_portfolio_data(bars_map, benchmark_symbol="SPY", benchmark_bars=bars_map["SPY"], min_bars_per_symbol=20)
    res = run_portfolio_backtest(
        kind=kind,
        source_code=src_json,
        prepared=prep,
        name_zh=etf_spec["name_zh"],
        universe_ref="pool:US_ETF",
        params=params,
        risk_overlay=etf_spec["risk_overlay"],
        warmup_bars=30,
        lightweight=False,
    )
    held_syms = {h["symbol"] for h in (res.get("current_holdings") or [])}
    assert held_syms.intersection({"GLD", "TLT", "SGOV"}), (
        f"Expected ETF Dual Momentum to rotate into defensive GLD/TLT/SGOV during bear market, got {held_syms}"
    )
    assert res["metrics"]["total_return_pct"] > res["metrics"]["benchmark_return_pct"], (
        "Defensive ETF rotation should outperform crashing equity benchmark"
    )


def test_v71_empirical_validator_honest_grading_and_correlation_matrix():
    """Verify empirical IS/OOS/Holdout + plateau + pairwise correlation matrix and honest non-inflated grading."""
    us_map, us_bench = _make_synthetic_market_pack("US", n=160)
    etf_map, etf_bench = _make_synthetic_market_pack("US_ETF", n=160)
    prep_us = prepare_portfolio_data(us_map, benchmark_symbol="QQQ", benchmark_bars=us_bench, min_bars_per_symbol=20)
    prep_etf = prepare_portfolio_data(etf_map, benchmark_symbol="SPY", benchmark_bars=etf_bench, min_bars_per_symbol=20)

    trend_spec = next(s for s in DEFAULT_SHADOW_FLEET if s["template_id"] == "autopilot_us_core_trend_v1")
    etf_spec = next(s for s in DEFAULT_SHADOW_FLEET if s["template_id"] == "autopilot_us_etf_dual_mom_v1")
    k1, s1, _, p1 = _spec_source_and_params(trend_spec)
    k2, s2, _, p2 = _spec_source_and_params(etf_spec)

    # Deliberately awful strategy (buys highest volatility & weakest momentum on crashed stock) -> must NOT get PASS
    bad_dsl = json.dumps(
        {
            "name_zh": "故意构造的劣化对照策略",
            "universe": "pool:US",
            "benchmark_symbol": "QQQ",
            "filter": "close < sma_200 and rsi_14 > 75",
            "order_by": "-rank(ret_20d) + rank(volatility_20d)",
            "top_n": 2,
            "rebalance": "daily",
            "weight_scheme": "equal",
        }
    )

    matrix = validate_orthogonal_strategy_matrix(
        [
            {
                "strategy_id": "us_trend",
                "name_zh": trend_spec["name_zh"],
                "kind": k1,
                "source_code": s1,
                "universe_ref": "pool:US",
                "prepared_key": "us",
                "params": p1,
                "risk_overlay": trend_spec["risk_overlay"],
            },
            {
                "strategy_id": "us_etf",
                "name_zh": etf_spec["name_zh"],
                "kind": k2,
                "source_code": s2,
                "universe_ref": "pool:US_ETF",
                "prepared_key": "etf",
                "params": p2,
                "risk_overlay": etf_spec["risk_overlay"],
            },
            {
                "strategy_id": "bad_control",
                "name_zh": "劣化对照策略",
                "kind": "dsl_cross_section",
                "source_code": bad_dsl,
                "universe_ref": "pool:US",
                "prepared_key": "us",
                "params": {"top_n": 2, "rebalance": "daily", "weight_scheme": "equal"},
            },
        ],
        prepared_by_key={"us": prep_us, "etf": prep_etf},
        warmup_bars=25,
    )
    assert matrix["strategy_count"] == 3
    cm = matrix["correlation_matrix"]
    assert cm["us_trend"]["us_trend"] == 1.0
    assert cm["us_trend"]["us_etf"] == cm["us_etf"]["us_trend"]
    bad_row = next(r for r in matrix["strategies"] if r["strategy_id"] == "bad_control")
    assert bad_row["verdict"] != "PASS", "Degenerate control strategy must never receive PASS"


def test_v71_idempotent_step_and_template_manifest():
    """Verify idempotent 2x shadow step for builtin_portfolio & template catalog completeness."""
    database.init_db()
    ensure_default_shadow_fleet()
    catalog = list_orthogonal_strategy_templates()
    assert catalog["count"] == 10
    assert sum(1 for it in catalog["items"] if it["market_group"] == "US") == 6
    assert sum(1 for it in catalog["items"] if it["market_group"] == "CRYPTO") == 2
    assert sum(1 for it in catalog["items"] if it["market_group"] in ("HK", "CN")) == 2
    assert all(it["verdict"] in ("PASS", "WARN", "REJECT") for it in catalog["items"])

    # Step an isolated builtin_portfolio deployment twice -> second step must be 100% idempotent
    etf_spec = next(s for s in DEFAULT_SHADOW_FLEET if s["template_id"] == "autopilot_us_etf_dual_mom_v1")
    bars_map, bench = _make_synthetic_market_pack("US_ETF", n=90)
    db = database.SessionLocal()
    try:
        ver = (
            db.query(EngineStrategyVersion)
            .filter_by(template_id=etf_spec["template_id"], is_archived=False)
            .first()
        )
        assert ver is not None and ver.kind == "builtin_portfolio"
        ver_id = int(ver.id)
    finally:
        db.close()

    dep = create_deployment(
        {
            "version_id": ver_id,
            "mode": "VIRTUAL_PAPER",
            "name_zh": "Idempotency-Check-ETF",
            "universe_ref": "pool:US_ETF",
            "benchmark_symbol": "SPY",
            "initial_capital": 100000.0,
        }
    )
    dep_id = int(dep["id"])
    try:
        r1 = step_deployment(dep_id, bars_by_symbol=bars_map, benchmark_bars=bench, lookback_bars=15)
        assert r1["processed_bars"] >= 1
        r2 = step_deployment(dep_id, bars_by_symbol=bars_map, benchmark_bars=bench, lookback_bars=15)
        assert r2["already_up_to_date"] is True
        assert r2["new_signals_count"] == 0
        assert r2["filled_virtual_orders"] == 0
    finally:
        db_c = database.SessionLocal()
        try:
            db_c.query(EngineFormalSignal).filter_by(deployment_id=dep_id).delete(synchronize_session=False)
            db_c.query(EngineVirtualOrder).filter_by(deployment_id=dep_id).delete(synchronize_session=False)
            db_c.query(EngineVirtualPosition).filter_by(deployment_id=dep_id).delete(synchronize_session=False)
            db_c.query(EngineVirtualValuation).filter_by(deployment_id=dep_id).delete(synchronize_session=False)
            db_c.query(EngineDeployment).filter_by(id=dep_id).delete(synchronize_session=False)
            db_c.commit()
        finally:
            db_c.close()


def test_v71_five_pillars_causality_and_asymmetry_metrics():
    """Verify 5-pillar causal primitives, breakeven ratchet convexity, and payoff asymmetry metrics."""
    import math
    import pandas as pd
    from engine.indicators_builtin import extract_causal_feature_panel, extract_snapshot_features
    from engine.risk_overlay import RiskOverlayConfig, evaluate_daily_position_stops

    bars_map, bench = _make_synthetic_market_pack("US", n=120)
    df = pd.DataFrame(bars_map["NVDA"])
    panel = extract_causal_feature_panel(df)
    pillar_cols = (
        "orderflow_absorption_20d",
        "dist_vwap_20",
        "liquidity_improvement_20d",
        "efficiency_ratio_20d",
        "vol_compression_ratio",
        "upside_downside_vol_ratio",
        "setup_quality_score",
    )
    for col in pillar_cols:
        assert col in panel.columns

    for idx in (25, 65, 119):
        snap = extract_snapshot_features(df.iloc[: idx + 1].reset_index(drop=True))
        row = panel.iloc[idx]
        for col in pillar_cols:
            vs = snap[col]
            vp = float(row[col])
            if math.isnan(vs):
                assert math.isnan(vp)
            else:
                assert abs(vs - vp) < 1e-10, f"5-pillar feature {col} drifted at idx={idx}: {vs} vs {vp}"

    # Verify breakeven ratchet protects winners from turning into full losses
    dates = [f"2025-05-{d:02d}" for d in range(1, 6)]
    s_df = pd.DataFrame(
        {
            "open": [100.0, 106.0, 113.0, 108.0, 100.2],
            "high": [102.0, 110.0, 114.0, 109.0, 101.0],
            "low": [99.0, 105.0, 111.0, 104.0, 99.8],
            "close": [100.0, 108.0, 112.5, 105.0, 100.2],  # peaked +12.5% (>=10%), pulled back to +0.2% (<= +0.4% lock)
            "volume": [1e6] * 5,
        },
        index=dates,
    )
    cfg = RiskOverlayConfig(
        daily_atr_stop_enabled=True,
        atr_stop_mult=2.5,
        max_stop_loss_pct=0.08,
        breakeven_activate_pct=0.10,
        breakeven_lock_pct=0.004,
        trailing_activate_pct=0.20,
    )
    stops = evaluate_daily_position_stops(
        {"AAPL": {"quantity": 10.0, "avg_entry_price": 100.0, "last_buy_date": dates[0]}},
        {"AAPL": pd.DataFrame({"atr_14": [2.0] * 5}, index=dates)},
        {"AAPL": s_df},
        {"AAPL": {dates[-1]: {"close": 100.2}}},
        {},
        dates[-1],
        cfg,
    )
    assert "AAPL" in stops
    assert "保本棘轮" in stops["AAPL"][1]

    # Verify all 10 templates carry structured 5-pillar metadata & backtest returns asymmetry metrics
    catalog = list_orthogonal_strategy_templates()
    for item in catalog["items"]:
        fp = item.get("five_pillars") or {}
        for req_k in (
            "price_formation_zh",
            "liquidity_change_zh",
            "market_regime_zh",
            "opportunity_quality_zh",
            "payoff_asymmetry_zh",
        ):
            assert fp.get(req_k), f"{item['template_id']} missing five_pillars.{req_k}"

    prep = prepare_portfolio_data(bars_map, benchmark_symbol="QQQ", benchmark_bars=bench, min_bars_per_symbol=20)
    us_spec = DEFAULT_SHADOW_FLEET[0]
    k, src, _h, prm = _spec_source_and_params(us_spec)
    bt = run_portfolio_backtest(
        kind=k,
        source_code=src,
        prepared=prep,
        name_zh=us_spec["name_zh"],
        universe_ref="pool:US",
        params=prm,
        risk_overlay=us_spec["risk_overlay"],
        warmup_bars=25,
    )
    m = bt["metrics"]
    for asym_k in ("payoff_asymmetry_ratio", "gain_to_pain_ratio", "tail_asymmetry_ratio", "active_exposure_pct"):
        assert asym_k in m

