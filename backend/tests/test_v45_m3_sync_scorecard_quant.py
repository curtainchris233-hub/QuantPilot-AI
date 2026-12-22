"""Comprehensive Milestone M3 Unit & Contract Test Suite:
- S01-S03 / F17: Retired sync endpoints enforce gateway permissions and reject all submissions.
- Q02 / F16: Frozen 12-Bar Direction Scorecard Ledger (immutable freeze, strict 12-bar maturity, holiday/weekend exclusion, conservative dual-touch, honest denominator, 1h/4h/1d windows, chart deeplink)
- Q01 / Q04 / F18: Conservative Execution Model (SELL max_bar_volume_pct partial fills, dual-touch stop-first + ambiguous_bars_count + gap fills, cross-end path parity verifier)
- Q03 / F19: Standardized ML ModelCard (ECE/Brier calibration, null baseline, deterministic 95% bootstrap CI, missingness, hard weak-edge formal signal block)
"""

from __future__ import annotations

from datetime import date, timedelta
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Dict, List

from fastapi.testclient import TestClient
import numpy as np
import pytest

from backtest.engine import BacktestEngine
from backtest.execution_model import (
    EXECUTION_MODEL_VERSION,
    ExecutionDiagnosticsTracker,
    compute_leg_execution,
    resolve_intrabar_stop_and_target,
    resolve_market_execution_spec,
    round_sell_quantity,
)
from config import settings
import database
from jobs.runner import compute_canonical_result_sha256
from main import app as main_app
from ml.predictor_5y import (
    build_standardized_model_card,
    compute_bootstrap_metric_ci_95,
    compute_expected_calibration_error,
    evaluate_model_quality_gate,
    get_cached_radar_snapshot,
    get_symbol_prediction_and_projection,
    is_ml_prediction_formal_signal_eligible,
    train_and_build_radar_from_bars,
)
from models.direction_scorecard import DirectionScorecardEntry
from schemas.ml import ModelCard
from storage.parquet_lake import ParquetLake
from storage.r2_client import R2StorageClient
from tests.backtest_parity import compare_backtest_paths
from trend.direction_scorecard import ensure_scorecard_tables


def _make_weekday_bars(
    count: int = 80,
    *,
    start_price: float = 100.0,
    daily_return: float = 0.004,
    volatility: float = 0.002,
    base_volume: float = 2_000_000.0,
    flat: bool = False,
    seed: int = 45,
    end_day: date = date(2026, 11, 20),
) -> List[Dict[str, Any]]:
    dates: List[str] = []
    cur = end_day
    while len(dates) < count:
        if cur.weekday() < 5:
            dates.append(cur.isoformat())
        cur -= timedelta(days=1)
    dates.reverse()

    rng = np.random.default_rng(seed)
    px = float(start_price)
    bars: List[Dict[str, Any]] = []
    for d_str in dates:
        if flat:
            o = h = l = c = round(float(start_price), 4)
        else:
            step = daily_return + float(rng.normal(0.0, volatility))
            o = round(px, 4)
            c = round(max(1.0, px * (1.0 + step)), 4)
            h = round(max(o, c) * (1.0 + abs(float(rng.normal(0.0, 0.004))) + 0.002), 4)
            l = round(min(o, c) * (1.0 - abs(float(rng.normal(0.0, 0.004))) - 0.002), 4)
            px = c
        bars.append(
            {
                "date": d_str,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": float(base_volume),
                "closed": True,
                "is_closed": True,
            }
        )
    return bars


def _make_coinflip_bars(count: int = 420, *, start_price: float = 100.0, seed: int = 777) -> List[Dict[str, Any]]:
    dates: List[str] = []
    cur = date(2026, 11, 20)
    while len(dates) < count:
        if cur.weekday() < 5:
            dates.append(cur.isoformat())
        cur -= timedelta(days=1)
    dates.reverse()
    rng = np.random.default_rng(seed)
    px = float(start_price)
    out: List[Dict[str, Any]] = []
    for d_str in dates:
        step = 0.012 if rng.random() >= 0.5 else -0.0118
        o = round(px, 4)
        c = round(max(2.0, px * (1.0 + step)), 4)
        out.append(
            {
                "date": d_str,
                "open": o,
                "high": round(max(o, c) * 1.006, 4),
                "low": round(min(o, c) * 0.994, 4),
                "close": c,
                "volume": 10_000_000.0,
                "closed": True,
            }
        )
        px = c
    return out


def _make_15_field_manifest(
    *,
    experiment_id: str = "exp-m3-001",
    instrument_id: str = "US:NMS:NVDA",
    snapshot_id: str = "snap-nvda-1d-v1",
    result_sha256: str = "",
) -> Dict[str, Any]:
    snap_sha = hashlib.sha256(snapshot_id.encode("utf-8")).hexdigest()
    param_sha = hashlib.sha256(b'{"fast_period":10,"slow_period":30}').hexdigest()
    res_sha = result_sha256 or hashlib.sha256(f"{experiment_id}:{snap_sha}".encode("utf-8")).hexdigest()
    return {
        "schema_version": "1.1",
        "experiment_id": experiment_id,
        "strategy_version_id": "ma_trend_cross:v1",
        "engine_commit": "efb445d",
        "instrument_id": instrument_id,
        "timeframe": "1d",
        "snapshot_id": snapshot_id,
        "snapshot_sha256": snap_sha,
        "calendar_version": "exchange_calendars_2026.1",
        "execution_model_version": EXECUTION_MODEL_VERSION,
        "parameters_sha256": param_sha,
        "trial_batch_id": f"batch-{experiment_id}",
        "result_sha256": res_sha,
        "status": "LOCAL_RESEARCH",
        "created_at_utc": "2026-11-28T07:00:00Z",
    }


@pytest.fixture(autouse=True)
def _clean_m3_tables():
    ensure_scorecard_tables()
    db = database.SessionLocal()
    try:
        db.query(DirectionScorecardEntry).delete()
        db.commit()
    finally:
        db.close()
    yield


# ===========================================================================
# 1. Local-cloud sync retirement
# ===========================================================================
def test_sync_handshake_rejects_both_compatible_and_outdated_clients():
    client = TestClient(main_app)
    for version in ("4.5.0", "0.1.0"):
        response = client.post("/api/sync/handshake", json={"client_version": version, "schema_version": "1.1"})
        assert response.status_code == 410
        assert response.json()["code"] == "ENDPOINT_RETIRED"
        assert "allowed_sync_objects" not in response.json()


def test_sync_retirement_preserves_auth_and_blocks_all_pushes(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "RUNTIME_MODE", "cloud")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "m3-placeholder-cloud-secret")
    client = TestClient(main_app)

    admin_hdrs = {
        "X-QuantPilot-Service-Secret": "m3-placeholder-cloud-secret",
        "X-QuantPilot-User-Role": "admin",
    }
    public_hdrs = {
        "X-QuantPilot-Service-Secret": "m3-placeholder-cloud-secret",
        "X-QuantPilot-User-Role": "public",
    }

    # Unauthenticated & public visitor access to private sync MUST be blocked
    assert client.get("/api/sync/pull?cursor=").status_code == 401
    assert client.get("/api/sync/pull?cursor=", headers=public_hdrs).status_code == 403

    for path in ("pull?cursor=0", "experiments", "experiments/submission-1"):
        resp = client.get(f"/api/sync/{path}", headers=admin_hdrs)
        assert resp.status_code == 410
        assert resp.json()["code"] == "ENDPOINT_RETIRED"
    for formal_type in ("strategy_version", "risk_policy", "strategy_approval", "execution_order", "research_draft", "watchlist"):
        forb = client.post(
            "/api/sync/push",
            json={
                "operation_id": f"op-forb-{formal_type}",
                "object_type": formal_type,
                "object_id": "obj-1",
                "base_version": 0,
                "payload": {"tampered": True},
            },
            headers=admin_hdrs,
        )
        assert forb.status_code == 410
        assert forb.json()["code"] == "ENDPOINT_RETIRED"
        assert "tampered" not in forb.text


def test_sync_rejects_incomplete_unlicensed_tampered_and_valid_local_results(
    monkeypatch: pytest.MonkeyPatch,
):
    from api.backtest import build_backtest_research_verdict
    from data_gateway.gateway import gateway

    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "")

    bars_nvda = _make_weekday_bars(count=260, start_price=100.0, daily_return=0.0018, volatility=0.012, seed=501)
    bars_spy = _make_weekday_bars(count=260, start_price=480.0, daily_return=0.0008, volatility=0.007, seed=502)

    def unexpected_fetch(*args, **kwargs):
        pytest.fail("Retired submissions must not fetch market data")

    monkeypatch.setattr(gateway, "get_historical_bars", unexpected_fetch)
    client = TestClient(main_app)

    r_inc = client.post(
        "/api/sync/experiments/submit",
        json={
            "manifest": {"schema_version": "1.1", "experiment_id": "exp-incomplete"},
            "strategy_spec": {"symbol": "NVDA", "strategy_id": "ma_trend_cross"},
        },
    )
    priv_manifest = _make_15_field_manifest(
        experiment_id="exp-priv-csv",
        snapshot_id="USER_IMPORTED:local-csv-only",
    )
    r_priv = client.post(
        "/api/sync/experiments/submit",
        json={
            "manifest": priv_manifest,
            "strategy_spec": {"symbol": "NVDA", "strategy_id": "ma_trend_cross", "source_id": "USER_IMPORTED"},
        },
    )
    drift_manifest = _make_15_field_manifest(experiment_id="exp-tampered", result_sha256="f" * 64)
    r_drift = client.post(
        "/api/sync/experiments/submit",
        json={
            "manifest": drift_manifest,
            "strategy_spec": {
                "symbol": "NVDA",
                "strategy_id": "ma_trend_cross",
                "params": {"fast_period": 10, "slow_period": 30},
                "period": "1y",
                "interval": "1d",
            },
            "client_claimed_metrics": {"sharpe_ratio": 9.99, "total_return_pct": 850.0, "approved_live": True},
        },
    )
    # Even a valid, locally reproducible result must never be promoted.
    local_bt = BacktestEngine.run_backtest(
        symbol="NVDA",
        bars=bars_nvda,
        interval="1d",
        strategy_id="ma_trend_cross",
        strategy_params={"fast_period": 10, "slow_period": 30},
        initial_capital=100000.0,
        stop_loss_pct=None,
        take_profit_pct=None,
        benchmark_bars=bars_spy,
        benchmark_symbol="SPY",
        n_trials=1,
    )
    local_bt["benchmark_mode"] = "MARKET_INDEX"
    local_bt["research_verdict"] = build_backtest_research_verdict(local_bt["metrics"])
    expected_sha = compute_canonical_result_sha256("backtest", local_bt)

    match_manifest = _make_15_field_manifest(experiment_id="exp-match", result_sha256=expected_sha)
    r_match = client.post(
        "/api/sync/experiments/submit",
        json={
            "manifest": match_manifest,
            "strategy_spec": {
                "symbol": "NVDA",
                "strategy_id": "ma_trend_cross",
                "params": {"fast_period": 10, "slow_period": 30},
                "period": "1y",
                "interval": "1d",
            },
        },
    )
    for response in (r_inc, r_priv, r_drift, r_match):
        assert response.status_code == 410
        assert response.json()["code"] == "ENDPOINT_RETIRED"
        assert "approved_live" not in response.text
        assert "submission_id" not in response.text
        assert "USER_IMPORTED" not in response.text


# ===========================================================================
# 2. Frozen 12-Bar Direction Scorecard (Q02 / F16)
# ===========================================================================
def test_scorecard_freeze_enum_guard_pre_12_pending_maturity_denominator_dual_touch_and_immutability(
    monkeypatch: pytest.MonkeyPatch,
):
    from data_gateway.gateway import gateway

    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "")
    client = TestClient(main_app)

    # 1. Invalid direction enum rejected with 422
    bad_dir = client.post(
        "/api/trend/scorecard/freeze",
        json={
            "symbol": "NVDA",
            "timeframe": "1d",
            "direction": "DIAGONAL_UNKNOWN",
            "anchor_price": 135.0,
            "stop_price": 129.0,
            "target_price": 148.0,
            "rule_version": "v45",
            "snapshot_sha256": "a" * 64,
        },
    )
    assert bad_dir.status_code == 422

    # 2. Pre-12-bar evaluation stays PENDING (11 post-publish bars < 12)
    bars_nvda = _make_weekday_bars(count=60, start_price=120.0, daily_return=0.005, volatility=0.001, seed=161)
    monkeypatch.setattr(
        gateway,
        "get_historical_bars",
        lambda sym, **kw: bars_nvda if sym.upper() == "NVDA" else [],
    )
    pub_11 = bars_nvda[-12]  # Exactly 11 post-publish bars
    frz_p = client.post(
        "/api/trend/scorecard/freeze",
        json={
            "symbol": "NVDA",
            "timeframe": "1d",
            "direction": "UP",
            "anchor_price": float(pub_11["close"]),
            "stop_price": round(float(pub_11["close"]) * 0.94, 4),
            "target_price": round(float(pub_11["close"]) * 1.03, 4),
            "rule_version": "chanlun_v45",
            "snapshot_sha256": "1" * 64,
            "published_at_utc": f"{pub_11['date']}T20:00:00Z",
        },
    )
    assert frz_p.status_code == 201, frz_p.text
    j_pend = frz_p.json()
    assert j_pend["eval_horizon_bars"] == 12
    assert j_pend["eval_status"] == "PENDING"
    assert j_pend["replay_cutoff_utc"] == f"{pub_11['date']}T20:00:00Z"
    assert "replay_cutoff_utc=" in j_pend["chart_deeplink"]

    ev_p = client.post("/api/trend/scorecard/evaluate", json={"symbol": "NVDA", "timeframe": "1d"})
    assert ev_p.status_code == 200
    sc_p = client.get("/api/trend/scorecard?symbol=NVDA&timeframe=1d").json()
    assert sc_p["items"][0]["eval_status"] == "PENDING"
    assert sc_p["items"][0]["completed_bars_count"] == 11

    # 3. Append-only immutability: DELETE returns 405 and anchor price stays intact
    j_id = j_pend["judgment_id"]
    assert client.delete(f"/api/trend/scorecard/{j_id}").status_code == 405
    got = client.get(f"/api/trend/scorecard/{j_id}")
    assert got.status_code == 200
    assert float(got.json()["anchor_price"]) == pytest.approx(float(pub_11["close"]))

    # 4. Neutral separation & miss retention in denominator: 1 UP hit, 2 DOWN misses, 1 NEUTRAL -> hit_rate = 1/3
    bars_aapl = _make_weekday_bars(count=80, start_price=100.0, daily_return=0.005, volatility=0.001, seed=163)
    monkeypatch.setattr(
        gateway,
        "get_historical_bars",
        lambda sym, **kw: bars_aapl if sym.upper() == "AAPL" else bars_nvda,
    )
    pub_early = bars_aapl[20]
    px = float(pub_early["close"])
    for idx, (direction, stop_px, tgt_px) in enumerate(
        [
            ("UP", px * 0.92, px * 1.03),
            ("DOWN", px * 1.02, px * 0.90),
            ("DOWN", px * 1.03, px * 0.88),
            ("NEUTRAL", px * 0.90, px * 1.10),
        ]
    ):
        r = client.post(
            "/api/trend/scorecard/freeze",
            json={
                "symbol": "AAPL",
                "timeframe": "1d",
                "direction": direction,
                "anchor_price": px,
                "stop_price": round(stop_px, 4),
                "target_price": round(tgt_px, 4),
                "rule_version": f"chanlun_v45_{idx}",
                "snapshot_sha256": f"{idx}" * 64,
                "published_at_utc": f"{pub_early['date']}T20:0{idx}:00Z",
            },
        )
        assert r.status_code == 201, r.text

    ev_a = client.post("/api/trend/scorecard/evaluate", json={"symbol": "AAPL", "timeframe": "1d"})
    assert ev_a.status_code == 200
    assert ev_a.json()["matured_count"] == 4
    sc_a = client.get("/api/trend/scorecard?symbol=AAPL&timeframe=1d").json()
    assert float(sc_a["summary"]["hit_rate"]) == pytest.approx(1.0 / 3.0, abs=0.02)
    assert int(sc_a["summary"]["neutral_count"]) == 1
    assert int(sc_a["summary"]["miss_count"]) == 2
    assert int(sc_a["summary"]["hit_count"]) == 1

    # 5. Same-bar TP & SL dual-touch uses conservative rule (NEVER optimistic TP)
    bars_msft = _make_weekday_bars(count=60, start_price=100.0, flat=True, seed=164)
    bars_msft[23].update({"open": 100.0, "high": 112.0, "low": 91.0, "close": 104.0})
    monkeypatch.setattr(
        gateway,
        "get_historical_bars",
        lambda sym, **kw: bars_msft if sym.upper() == "MSFT" else [],
    )
    frz_m = client.post(
        "/api/trend/scorecard/freeze",
        json={
            "symbol": "MSFT",
            "timeframe": "1d",
            "direction": "UP",
            "anchor_price": 100.0,
            "stop_price": 94.0,
            "target_price": 108.0,
            "rule_version": "chanlun_v45",
            "snapshot_sha256": "4" * 64,
            "published_at_utc": f"{bars_msft[20]['date']}T20:00:00Z",
        },
    )
    assert frz_m.status_code == 201
    assert client.post("/api/trend/scorecard/evaluate", json={"symbol": "MSFT", "timeframe": "1d"}).status_code == 200
    sc_m = client.get("/api/trend/scorecard?symbol=MSFT&timeframe=1d").json()
    rec_m = sc_m["items"][0]
    assert rec_m["eval_status"] == "MATURED"
    assert rec_m["first_touch"] == "AMBIGUOUS_CONSERVATIVE"
    assert rec_m["ambiguous_touch"] is True
    assert rec_m["hit"] is False


def test_scorecard_intraday_1h_4h_and_weekend_skip(monkeypatch: pytest.MonkeyPatch):
    from data_gateway.gateway import gateway

    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "")
    client = TestClient(main_app)

    intraday_4h = [
        {
            "date": f"2026-10-{1 + (k // 2):02d}T{10 + (k % 2) * 4:02d}:00:00Z",
            "open": 100.0 + k * 0.5,
            "high": 101.0 + k * 0.5,
            "low": 99.5 + k * 0.5,
            "close": 100.4 + k * 0.5,
            "volume": 500_000.0,
            "closed": True,
        }
        for k in range(24)
        if date(2026, 10, 1 + (k // 2)).weekday() < 5
    ]
    monkeypatch.setattr(
        gateway,
        "get_trend_bars",
        lambda sym, interval="4h", **kw: (intraday_4h, {"source": "mock"}),
    )

    for tf, direction in (("1h", "DOWN"), ("4h", "UP")):
        r = client.post(
            "/api/trend/scorecard/freeze",
            json={
                "symbol": "NVDA",
                "timeframe": tf,
                "direction": direction,
                "anchor_price": 100.0,
                "stop_price": 106.0 if direction == "DOWN" else 95.0,
                "target_price": 92.0 if direction == "DOWN" else 108.0,
                "rule_version": "chanlun_v45",
                "snapshot_sha256": "c" * 64,
                "published_at_utc": "2026-10-01T10:00:00Z",
            },
        )
        assert r.status_code == 201, r.text
        ev = client.post("/api/trend/scorecard/evaluate", json={"symbol": "NVDA", "timeframe": tf})
        assert ev.status_code == 200


# ===========================================================================
# 3. Conservative Execution Model & Cross-End Path Parity (Q01 / Q04 / F18)
# ===========================================================================
def test_execution_model_sell_volume_cap_dual_touch_gap_fill_and_diagnostics():
    spec_us = resolve_market_execution_spec("NVDA", max_bar_volume_pct=0.02)
    assert round_sell_quantity(12.9, spec_us) == 12.0

    # Thin exit volume (300 shares * 2% = 6 shares max fill)
    sell_leg = compute_leg_execution(
        side="SELL",
        desired_qty=500.0,
        raw_exec_price=110.0,
        bar_volume=300.0,
        spec=spec_us,
        realistic_costs=True,
    )
    assert sell_leg["qty"] == 6.0
    assert sell_leg["unfilled_qty"] == 494.0
    assert sell_leg["partial_fill"] is True
    assert sell_leg["liquidity_capped"] is True
    assert sell_leg["fill_price"] < 110.0

    # Liquid exit volume -> full fill, no partial cap
    liq_leg = compute_leg_execution(
        side="SELL",
        desired_qty=500.0,
        raw_exec_price=110.0,
        bar_volume=5_000_000.0,
        spec=spec_us,
        realistic_costs=True,
    )
    assert liq_leg["qty"] == 500.0
    assert liq_leg["unfilled_qty"] == 0.0
    assert liq_leg["partial_fill"] is False
    assert liq_leg["liquidity_capped"] is False

    # Dual-touch SL + TP in single bar -> conservative STOP_FIRST & ambiguous_bar=True
    dual = resolve_intrabar_stop_and_target(
        open_price=100.0,
        high_price=125.0,
        low_price=80.0,
        stop_price=95.0,
        target_price=112.0,
        side="LONG",
    )
    assert dual["outcome"] == "STOP_FIRST"
    assert dual["ambiguous_bar"] is True
    assert dual["resolution_rule"] == "CONSERVATIVE_STOP_FIRST"
    assert dual["raw_fill_price"] == pytest.approx(95.0)

    # Gap-down open below stop -> realistic gap fill at open (82.0), never stop (95.0)
    gap = resolve_intrabar_stop_and_target(
        open_price=82.0,
        high_price=83.0,
        low_price=80.0,
        stop_price=95.0,
        target_price=112.0,
        side="LONG",
    )
    assert gap["outcome"] == "STOP_FIRST"
    assert gap["gap_fill"] is True
    assert gap["raw_fill_price"] == pytest.approx(82.0)
    assert gap["resolution_rule"] == "GAP_THROUGH_STOP"

    tracker = ExecutionDiagnosticsTracker()
    tracker.record_leg("SELL", sell_leg)
    tracker.record_intrabar_resolution(dual)
    tracker.record_intrabar_resolution(gap)
    diag = tracker.to_dict()
    assert diag["execution_model_version"] == EXECUTION_MODEL_VERSION
    assert diag["ambiguous_bars_count"] == 1
    assert diag["partial_fills_count"] == 1
    assert diag["sell_partial_fills_count"] == 1
    assert diag["sell_liquidity_capped"] is True
    assert diag["gap_stop_fills_count"] == 1


def test_local_path_parity_verifier_matches_identical_and_detects_drift():
    bars = _make_weekday_bars(count=220, start_price=100.0, daily_return=0.0015, volatility=0.015, seed=91)
    r_local = BacktestEngine.run_backtest(
        symbol="NVDA",
        bars=bars,
        strategy_id="ma_trend_cross",
        strategy_params={"fast_period": 5, "slow_period": 20},
        initial_capital=100_000.0,
    )
    r_replay = BacktestEngine.run_backtest(
        symbol="NVDA",
        bars=bars,
        strategy_id="ma_trend_cross",
        strategy_params={"fast_period": 5, "slow_period": 20},
        initial_capital=100_000.0,
    )
    parity_ok = compare_backtest_paths(r_local, r_replay)
    assert parity_ok["matched"] is True
    assert parity_ok["exact_hash_match"] is True
    assert parity_ok["mismatch_count"] == 0

    # Perturb one trade price -> parity verifier MUST catch it
    tampered = json.loads(json.dumps(r_replay))
    if tampered["trades"]:
        tampered["trades"][0]["price"] = round(float(tampered["trades"][0]["price"]) + 1.25, 4)
    else:
        tampered["equity_curve"][0]["equity"] += 50.0
    parity_bad = compare_backtest_paths(r_local, tampered)
    assert parity_bad["matched"] is False
    assert parity_bad["mismatch_count"] >= 1


# ===========================================================================
# 4. Standardized ML ModelCard & Hard Weak-Edge Signal Block (Q03 / F19)
# ===========================================================================
def test_ml_standardized_model_card_ece_bootstrap_ci_and_weak_edge_hard_block(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    # Direct unit test of ECE & deterministic bootstrap CI
    y_t = np.array([0, 1] * 60, dtype=int)
    y_p = np.full(120, 0.5, dtype=float)
    assert compute_expected_calibration_error(y_t, y_p) == pytest.approx(0.0, abs=1e-6)
    ci = compute_bootstrap_metric_ci_95(y_t, y_p, n_bootstrap=100, seed=42)
    assert ci["roc_auc_ci_95"] is not None and len(ci["roc_auc_ci_95"]) == 2
    assert ci["brier_ci_95"] is not None and len(ci["brier_ci_95"]) == 2

    # Train on i.i.d. coinflip bars -> weak/failed quality gate & formal_signal_eligible=False
    r2_tmp = R2StorageClient(local_root=tmp_path / "r2_m3")
    lake_tmp = ParquetLake(storage=r2_tmp)
    symbol_bars = {
        "WEAK1": _make_coinflip_bars(count=460, start_price=100.0, seed=191),
        "WEAK2": _make_coinflip_bars(count=460, start_price=95.0, seed=192),
        "WEAK3": _make_coinflip_bars(count=460, start_price=105.0, seed=193),
        "SPY": _make_weekday_bars(count=460, start_price=480.0, daily_return=0.002, volatility=0.005, seed=194),
    }
    snap = train_and_build_radar_from_bars(
        symbol_bars,
        horizon=10,
        lake=lake_tmp,
        storage=r2_tmp,
        persist=True,
        target_symbols=["WEAK1", "WEAK2", "WEAK3"],
    )
    assert snap["available"] is True
    assert snap["formal_signal_eligible"] is False
    assert is_ml_prediction_formal_signal_eligible(snap) is False

    q_gate = snap["quality_gate"]
    assert q_gate["status"] in ("WEAK_EDGE", "FAILED_VALIDATION", "INSUFFICIENT_OOS")
    assert q_gate["passed"] is False
    assert q_gate["allow_point_extrapolation"] is False

    # Validate standardized ModelCard against Pydantic ModelCard schema & all required dimensions
    card_raw = snap["model_card"]
    parsed_card = ModelCard.model_validate(card_raw)
    assert parsed_card.train_window.sample_count > 0
    assert parsed_card.oos_window.sample_count > 0
    assert parsed_card.sample_count.total_settled == (
        parsed_card.train_window.sample_count + parsed_card.oos_window.sample_count
    )
    assert parsed_card.calibration.long_brier_score is not None
    assert parsed_card.calibration.long_ece is not None
    assert parsed_card.null_baseline.null_roc_auc == 0.5
    assert parsed_card.null_baseline.null_brier_long is not None
    assert parsed_card.confidence_interval_95.long_roc_auc_ci_95 is not None
    assert parsed_card.formal_signal_eligible is False

    # Cached radar & single-symbol endpoint both surface model_card and formal_signal_eligible=False
    radar = get_cached_radar_snapshot(reanchor_live=False, storage=r2_tmp)
    assert radar["formal_signal_eligible"] is False
    assert isinstance(radar["model_card"], dict)

    pred = get_symbol_prediction_and_projection("WEAK1", reanchor_live=False, storage=r2_tmp)
    assert pred["available"] is True
    assert pred["formal_signal_eligible"] is False
    assert pred["quality_gate"]["passed"] is False
    assert ModelCard.model_validate(pred["model_card"]).formal_signal_eligible is False

    # Quality gate preserves v4.4 VERIFIED semantics when strong OOS metrics passed directly
    strong = evaluate_model_quality_gate(
        {"long_roc_auc": 0.585, "short_roc_auc": 0.572, "long_brier_score": 0.205, "oos_samples": 450}
    )
    assert strong["passed"] is True
    assert strong["status"] == "VERIFIED"
    assert strong["allow_point_extrapolation"] is True
    assert strong["observed_brier"] == pytest.approx(0.205)
    assert strong["formal_signal_eligible"] is False
    assert is_ml_prediction_formal_signal_eligible({"quality_gate": strong}) is False


def test_rebind_database_engine_cold_boot_keeps_scorecard_without_retired_tables(tmp_path: Path):
    old_url = settings.DATABASE_URL
    fresh_db = tmp_path / "m3_cold_boot.sqlite3"
    try:
        database.rebind_database_engine(f"sqlite:///{fresh_db.as_posix()}")
        database.init_db()
        ensure_scorecard_tables()
        from sqlalchemy import inspect as sa_inspect

        tables = set(sa_inspect(database.engine).get_table_names())
        assert "direction_scorecard_entries" in tables
        assert tables.isdisjoint({
            "sync_object_states",
            "sync_change_log",
            "sync_operation_log",
            "sync_experiment_submissions",
            "onchain_assets",
        })
    finally:
        database.rebind_database_engine(old_url)
