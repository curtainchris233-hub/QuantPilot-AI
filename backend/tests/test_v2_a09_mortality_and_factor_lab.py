"""QuantPilot AI 2.0 — Comprehensive Test Suite for A09 Signal Hub, Mortality Cascade & Polars Factor Lab.

Verifies:
  1. A09 6-tuple SHA-256 idempotency: 100x replay writes exactly 1 row (`deduplicated` 99 times).
  2. `RESEARCH_DRAFT` -> `FORMAL` hard block with HTTP 403 (`DRAFT_CANNOT_EMIT_FORMAL`).
  3. `evaluate_near_proximity` determinism and `INSUFFICIENT_DATA` on null/NaN/non-positive ATR (never fakes 0).
  4. Mortality cascade on `RETIRED_OBITUARY`: 0 new `FORMAL` (HTTP 403), unconfirmed `TRIGGERED -> EXPIRED`,
     active `RISK_STOP` remains 100% deliverable after retirement, `n_trials_after == n_trials_before`,
     and immutable obituary persisted & exposed.
  5. Polars Factor Lab: static lookahead rejection (`shift(-...)`, `lead(`, `future_`, `next_close`),
     prefix-truncation invariance (`lookahead_flips == 0`), MAD 5σ winsorization, In-Sample-only OLS
     orthogonalization, VIF > 5 collinearity blocking, BH-FDR q-values in `[0, 1]`, survivorship < 0.95
     honesty tag `EXPLORATORY_SURVIVORSHIP_BIASED`, Long-Only 1x/2x execution-model cost curves,
     `RESEARCH_DRAFT` StrategySpecV2 compilation, and live HTTP 200 on `/api/v2/strategies/factor-lab/evaluate`
     with real LocalMarketStore Parquet bars.
"""

from __future__ import annotations

import ast
import hashlib
import math
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import polars as pl
import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

import database
from api import v2_strategy
from backtest.execution_model import EXECUTION_MODEL_VERSION
from factor_lab import polars_engine
from factor_lab.polars_engine import (
    CANONICAL_FACTOR_NAMES,
    assert_causal_factor_expression,
    benjamini_hochberg_fdr,
    compile_factor_to_strategy_spec_draft,
    compute_factor_vif,
    evaluate_factor_panel,
    mad_winsorize_cross_section,
    ols_orthogonalize_in_sample_only,
    verify_prefix_invariance,
)
from models.market_manifest import ParquetSnapshotManifest
from quant_engine.a09_signal_hub import (
    A09PermissionError,
    A09SignalHub,
    compute_a09_idempotency_key,
    evaluate_near_proximity,
)
from storage.local_market_store import LocalMarketStore
from strategy_spec.schema_v2 import compile_and_audit_spec, parse_strategy_spec_text

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_client() -> TestClient:
    app = FastAPI()
    app.include_router(v2_strategy.router)
    return TestClient(app)


def _make_isolated_sqlite_engine(tmp_path: Path, name: str = "a09_test.db"):
    db_file = tmp_path / name
    return create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False}, future=True)


def _build_synthetic_panel(
    n_days: int = 75,
    symbols: List[str] | None = None,
    seed: int = 42,
) -> pl.DataFrame:
    """Create a multi-symbol, multi-sector deterministic OHLCV Polars panel."""
    rng = np.random.default_rng(seed)
    syms = symbols or [
        "NVDA",
        "AMD",
        "AVGO",
        "AAPL",
        "MSFT",
        "GOOGL",
        "META",
        "AMZN",
        "SPY",
        "QQQ",
        "RKLB",
        "TSM",
    ]
    sectors = {
        "NVDA": "Semiconductors",
        "AMD": "Semiconductors",
        "AVGO": "Semiconductors",
        "TSM": "Semiconductors",
        "AAPL": "Technology",
        "MSFT": "Software & Cloud",
        "GOOGL": "Software & Cloud",
        "META": "Software & Cloud",
        "AMZN": "Software & Cloud",
        "SPY": "Broad Market ETF",
        "QQQ": "Broad Market ETF",
        "RKLB": "Aerospace & Defense",
    }

    dates: List[str] = []
    cur = date(2025, 1, 2)
    while len(dates) < n_days:
        if cur.weekday() < 5:
            dates.append(cur.isoformat())
        cur += timedelta(days=1)

    rows: List[Dict[str, Any]] = []
    for sym_idx, sym in enumerate(syms):
        px = 80.0 + sym_idx * 15.0
        base_vol = 1_500_000.0 * (1.0 + 0.25 * (sym_idx % 4))
        drift = 0.0004 + 0.0002 * ((sym_idx % 3) - 1)
        for day_idx, dt in enumerate(dates):
            shock = float(rng.normal(drift, 0.018))
            open_px = max(5.0, px * (1.0 + float(rng.normal(0.0, 0.004))))
            close_px = max(5.0, open_px * (1.0 + shock))
            high_px = max(open_px, close_px) * (1.0 + abs(float(rng.normal(0.006, 0.004))))
            low_px = min(open_px, close_px) * max(0.5, 1.0 - abs(float(rng.normal(0.006, 0.004))))
            vol = max(10_000.0, base_vol * float(rng.lognormal(0.0, 0.25)))
            rows.append(
                {
                    "date": dt,
                    "symbol": sym,
                    "sector": sectors.get(sym, "Technology"),
                    "open": round(open_px, 4),
                    "high": round(high_px, 4),
                    "low": round(low_px, 4),
                    "close": round(close_px, 4),
                    "volume": round(vol, 2),
                }
            )
            px = close_px
    return pl.DataFrame(rows)


# =============================================================================
# 1. A09 Signal Hub: 100x Replay Idempotency & Draft -> Formal HTTP 403
# =============================================================================


def test_a09_idempotency_key_and_100x_replay_writes_single_row(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    eng = _make_isolated_sqlite_engine(tmp_path, "a09_replay.db")
    monkeypatch.setattr(database, "engine", eng)
    hub = A09SignalHub(engine=eng)

    expected_key = hashlib.sha256(
        "alerts_a09|snap_a1_001|NVDA|1d|2026-12-10T21:00:00Z|ENTRY".encode("utf-8")
    ).hexdigest()
    computed = compute_a09_idempotency_key(
        "alerts_a09", "snap_a1_001", "NVDA", "1d", "2026-12-10T21:00:00Z", "ENTRY"
    )
    assert computed == expected_key

    first_event_id = None
    dedup_count = 0
    delivered_count = 0
    for idx in range(100):
        res = hub.emit_signal(
            consumer_id="alerts_a09",
            strategy_id="A1_TSMOM_EMA_ADX",
            snapshot_id="snap_a1_001",
            symbol="NVDA",
            timeframe="1d",
            bar_close_utc="2026-12-10T21:00:00Z",
            transition_type="ENTRY",
            channel="FORMAL",
            lifecycle_stage="ACTIVE_CHAMPION",
            opportunity_status="TRIGGERED",
        )
        assert res["idempotency_key"] == expected_key
        if idx == 0:
            assert res["deduplicated"] is False
            assert res["delivered"] is True
            first_event_id = res["event_id"]
        else:
            assert res["deduplicated"] is True
            assert res["delivered"] is False
            assert res["event_id"] == first_event_id
        if res["deduplicated"]:
            dedup_count += 1
        if res["delivered"]:
            delivered_count += 1

    assert dedup_count == 99
    assert delivered_count == 1

    with eng.connect() as conn:
        row_count = conn.execute(text("SELECT COUNT(*) FROM v2_unified_signal_events")).scalar_one()
    assert row_count == 1


def test_a09_research_draft_cannot_emit_formal_http_403(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    eng = _make_isolated_sqlite_engine(tmp_path, "a09_draft_403.db")
    monkeypatch.setattr(database, "engine", eng)
    hub = A09SignalHub(engine=eng)

    with pytest.raises(A09PermissionError) as exc_info:
        hub.emit_signal(
            consumer_id="alerts_a09",
            strategy_id="draft_strat",
            snapshot_id="snap_draft_01",
            symbol="AAPL",
            timeframe="1d",
            bar_close_utc="2026-12-10T21:00:00Z",
            transition_type="ENTRY",
            channel="FORMAL",
            lifecycle_stage="RESEARCH_DRAFT",
        )
    assert exc_info.value.http_status == 403
    assert exc_info.value.error_code == "DRAFT_CANNOT_EMIT_FORMAL"

    # Verify HTTP endpoint maps A09PermissionError cleanly to HTTP 403.
    client = _make_client()
    r_forbidden = client.post(
        "/api/v2/strategies/signals/emit-a09",
        json={
            "consumer_id": "alerts_a09",
            "strategy_id": "draft_strat",
            "snapshot_id": "snap_draft_01",
            "symbol": "AAPL",
            "timeframe": "1d",
            "bar_close_utc": "2026-12-10T21:00:00Z",
            "transition_type": "ENTRY",
            "channel": "FORMAL",
            "lifecycle_stage": "RESEARCH_DRAFT",
        },
    )
    assert r_forbidden.status_code == 403
    assert r_forbidden.json()["detail"]["code"] == "DRAFT_CANNOT_EMIT_FORMAL"

    # RESEARCH_DRAFT is still allowed to emit RESEARCH_OBSERVE signals cleanly.
    r_obs = client.post(
        "/api/v2/strategies/signals/emit-a09",
        json={
            "consumer_id": "alerts_a09",
            "strategy_id": "draft_strat",
            "snapshot_id": "snap_draft_01",
            "symbol": "AAPL",
            "timeframe": "1d",
            "bar_close_utc": "2026-12-10T21:00:00Z",
            "transition_type": "ENTRY",
            "channel": "RESEARCH_OBSERVE",
            "lifecycle_stage": "RESEARCH_DRAFT",
            "value": 99.4,
            "threshold": 100.0,
            "atr": 2.0,
            "direction": "above",
            "near_atr_band": 0.5,
        },
    )
    assert r_obs.status_code == 200, r_obs.text
    obs_body = r_obs.json()
    assert obs_body["channel"] == "RESEARCH_OBSERVE"
    assert obs_body["opportunity_status"] == "NEAR"
    assert obs_body["proximity"]["state"] == "NEAR"
    assert obs_body["proximity"]["atr_distance"] == pytest.approx(0.3)

    # Confirm zero FORMAL rows were persisted.
    assert len(hub.list_signal_events(snapshot_id="snap_draft_01", channel="FORMAL")) == 0
    assert len(hub.list_signal_events(snapshot_id="snap_draft_01", channel="RESEARCH_OBSERVE")) == 1


# =============================================================================
# 2. Deterministic Near Proximity Evaluator
# =============================================================================


def test_evaluate_near_proximity_deterministic_and_honest_on_null_or_nan():
    # Above direction: TRIGGERED / NEAR / WATCH
    p_trig = evaluate_near_proximity(101.0, 100.0, 2.0, direction="above", near_atr_band=0.5)
    p_trig_2 = evaluate_near_proximity(101.0, 100.0, 2.0, direction="above", near_atr_band=0.5)
    assert p_trig == p_trig_2
    assert p_trig["state"] == "TRIGGERED"
    assert p_trig["signed_gap"] == pytest.approx(1.0)
    assert p_trig["atr_distance"] == pytest.approx(0.0)
    assert p_trig["unit_basis"] == "ATR_14"

    p_near = evaluate_near_proximity(99.2, 100.0, 2.0, direction="above", near_atr_band=0.5)
    assert p_near["state"] == "NEAR"
    assert p_near["signed_gap"] == pytest.approx(-0.8)
    assert p_near["atr_distance"] == pytest.approx(0.4)

    p_watch = evaluate_near_proximity(98.0, 100.0, 2.0, direction="above", near_atr_band=0.5)
    assert p_watch["state"] == "WATCH"
    assert p_watch["atr_distance"] == pytest.approx(1.0)

    # Hard gate failure forces WATCH even inside near_atr_band
    p_gate = evaluate_near_proximity(
        99.5, 100.0, 2.0, direction="above", near_atr_band=0.5, hard_gates_passed=False
    )
    assert p_gate["state"] == "WATCH"

    # Below direction
    p_below_trig = evaluate_near_proximity(99.5, 100.0, 2.0, direction="below", near_atr_band=0.5)
    assert p_below_trig["state"] == "TRIGGERED"
    assert p_below_trig["atr_distance"] == pytest.approx(0.0)

    p_below_near = evaluate_near_proximity(100.6, 100.0, 2.0, direction="below", near_atr_band=0.5)
    assert p_below_near["state"] == "NEAR"
    assert p_below_near["atr_distance"] == pytest.approx(0.3)

    # Null / NaN / inf / non-positive ATR -> INSUFFICIENT_DATA, NEVER fakes 0!
    invalid_cases = [
        (None, 100.0, 2.0),
        (float("nan"), 100.0, 2.0),
        (100.0, None, 2.0),
        (100.0, 100.0, None),
        (100.0, 100.0, float("nan")),
        (100.0, 100.0, float("inf")),
        (100.0, 100.0, 0.0),
        (100.0, 100.0, -1.5),
    ]
    for val, thr, atr_val in invalid_cases:
        res = evaluate_near_proximity(val, thr, atr_val, direction="above", near_atr_band=0.5)
        assert res["state"] == "INSUFFICIENT_DATA"
        assert res["signed_gap"] is None
        assert res["atr_distance"] is None


# =============================================================================
# 3. Mortality Cascade on RETIRED_OBITUARY
# =============================================================================


def test_mortality_cascade_blocks_formal_expires_triggered_preserves_risk_stop_and_n_trials(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    eng = _make_isolated_sqlite_engine(tmp_path, "a09_mortality.db")
    monkeypatch.setattr(database, "engine", eng)
    client = _make_client()
    hub = A09SignalHub(engine=eng)

    snap_id = "snap_b1_live_20261213"
    strat_id = "B1_SWING_3_5D_ATR"

    # Seed pre-retirement events:
    # (a) 1 unconfirmed FORMAL TRIGGERED opportunity
    ev_formal = hub.emit_signal(
        consumer_id="scanner_v2",
        strategy_id=strat_id,
        snapshot_id=snap_id,
        symbol="NVDA",
        timeframe="1d",
        bar_close_utc="2026-12-09T21:00:00Z",
        transition_type="ENTRY",
        channel="FORMAL",
        lifecycle_stage="ACTIVE_CHAMPION",
        opportunity_status="TRIGGERED",
    )
    # (b) 1 unconfirmed RESEARCH_OBSERVE TRIGGERED opportunity
    ev_obs = hub.emit_signal(
        consumer_id="scanner_v2",
        strategy_id=strat_id,
        snapshot_id=snap_id,
        symbol="AMD",
        timeframe="1d",
        bar_close_utc="2026-12-09T21:00:00Z",
        transition_type="ENTRY",
        channel="RESEARCH_OBSERVE",
        lifecycle_stage="ACTIVE_CHAMPION",
        opportunity_status="TRIGGERED",
    )
    # (c) 1 already CONFIRMED_PLAN opportunity (should NOT be expired)
    ev_plan = hub.emit_signal(
        consumer_id="planner_v2",
        strategy_id=strat_id,
        snapshot_id=snap_id,
        symbol="MSFT",
        timeframe="1d",
        bar_close_utc="2026-12-08T21:00:00Z",
        transition_type="ENTRY",
        channel="FORMAL",
        lifecycle_stage="ACTIVE_CHAMPION",
        opportunity_status="CONFIRMED_PLAN",
    )
    # (d) 1 existing RISK_STOP event (MUST NEVER be expired)
    ev_stop_before = hub.emit_signal(
        consumer_id="risk_guard_v2",
        strategy_id=strat_id,
        snapshot_id=snap_id,
        symbol="MSFT",
        timeframe="1d",
        bar_close_utc="2026-12-09T21:00:00Z",
        transition_type="RISK_STOP",
        channel="RISK_STOP",
        lifecycle_stage="ACTIVE_CHAMPION",
        opportunity_status="TRIGGERED",
    )

    # Trigger mortality cascade via FastAPI endpoint
    r_retire = client.post(
        "/api/v2/strategies/mortality/retire",
        json={
            "strategy_id": strat_id,
            "snapshot_id": snap_id,
            "reason_codes": ["M1_MAX_DRAWDOWN_KILL", "M2_CUSUM_DRIFT"],
            "obituary_summary": "Forward shadow breached 12% drawdown kill line with CUSUM drift confirmed.",
            "n_trials_before": 47,
        },
    )
    assert r_retire.status_code == 200, r_retire.text
    cas = r_retire.json()
    assert cas["lifecycle_stage"] == "RETIRED_OBITUARY"
    assert cas["retention_verdict"] == "RETIRED"
    assert cas["n_trials_before"] == 47
    assert cas["n_trials_after"] == 47
    assert cas["n_trials_preserved"] is True
    assert cas["expired_opportunities_count"] == 2
    assert set(cas["expired_event_ids"]) == {ev_formal["event_id"], ev_obs["event_id"]}
    assert cas["preserved_risk_stops_count"] == 1
    assert cas["formal_signals_blocked"] is True
    assert cas["risk_stop_remains_active"] is True
    assert cas["scorecard_preserved_readonly"] is True

    # Verify DB statuses directly: unconfirmed TRIGGERED -> EXPIRED; CONFIRMED_PLAN & RISK_STOP untouched!
    events_by_id = {e["event_id"]: e for e in hub.list_signal_events(snapshot_id=snap_id)}
    assert events_by_id[ev_formal["event_id"]]["opportunity_status"] == "EXPIRED"
    assert events_by_id[ev_formal["event_id"]]["expiry_reason"] == "STRATEGY_RETIRED"
    assert events_by_id[ev_obs["event_id"]]["opportunity_status"] == "EXPIRED"
    assert events_by_id[ev_plan["event_id"]]["opportunity_status"] == "CONFIRMED_PLAN"
    assert events_by_id[ev_stop_before["event_id"]]["opportunity_status"] == "TRIGGERED"

    # Attempt new FORMAL emission after retirement -> HTTP 403 RETIRED_STRATEGY_BLOCKED (0 new FORMAL rows)
    r_blocked = client.post(
        "/api/v2/strategies/signals/emit-a09",
        json={
            "consumer_id": "alerts_a09",
            "strategy_id": strat_id,
            "snapshot_id": snap_id,
            "symbol": "AVGO",
            "timeframe": "1d",
            "bar_close_utc": "2026-12-10T21:00:00Z",
            "transition_type": "ENTRY",
            "channel": "FORMAL",
            "lifecycle_stage": "ACTIVE_CHAMPION",
        },
    )
    assert r_blocked.status_code == 403
    assert r_blocked.json()["detail"]["code"] == "RETIRED_STRATEGY_BLOCKED"
    assert len(hub.list_signal_events(snapshot_id=snap_id, channel="FORMAL")) == 2  # only pre-retirement rows

    # Active position RISK_STOP MUST STILL SUCCEED even after RETIRED_OBITUARY!
    r_stop_after = client.post(
        "/api/v2/strategies/signals/emit-a09",
        json={
            "consumer_id": "risk_guard_v2",
            "strategy_id": strat_id,
            "snapshot_id": snap_id,
            "symbol": "MSFT",
            "timeframe": "1d",
            "bar_close_utc": "2026-12-10T21:00:00Z",
            "transition_type": "RISK_STOP",
            "channel": "RISK_STOP",
            "lifecycle_stage": "RETIRED_OBITUARY",
        },
    )
    assert r_stop_after.status_code == 200, r_stop_after.text
    stop_body = r_stop_after.json()
    assert stop_body["channel"] == "RISK_STOP"
    assert stop_body["delivered"] is True
    assert stop_body["lifecycle_stage"] == "RETIRED_OBITUARY"
    assert len(hub.list_signal_events(snapshot_id=snap_id, channel="RISK_STOP")) == 2

    # Immutable obituary recorded in SQLite and surfaced via GET /api/v2/strategies/mortality
    obits = hub.list_obituaries(strategy_id=strat_id, snapshot_id=snap_id)
    assert len(obits) == 1
    assert obits[0]["obituary_id"] == cas["obituary_id"]
    assert obits[0]["n_trials_after"] == 47
    assert obits[0]["scorecard_preserved_readonly"] is True

    r_log = client.get("/api/v2/strategies/mortality")
    assert r_log.status_code == 200
    log_ids = {o["obituary_id"] for o in r_log.json()["obituaries"]}
    assert cas["obituary_id"] in log_ids


# =============================================================================
# 4. Polars Factor Lab: Causality, MAD 5σ, OLS-IS, VIF, BH-FDR, Survivorship, Live API
# =============================================================================


def test_factor_lab_rejects_negative_shift_and_lead_expressions():
    bad_expressions: List[Any] = [
        "close.shift(-1)",
        "shift(close, -3)",
        "shift(close, n=-2)",
        "shift(close, -(1))",
        pl.col("close").shift(-1),
        "lead(close, 1)",
        "future_return_5d",
        "next_close",
        "df.bfill()",
        "rolling(10, center=True)",
    ]
    for bad in bad_expressions:
        with pytest.raises(ValueError):
            assert_causal_factor_expression(bad)

    for good in ("momentum_5d", "close.shift(5)", "shift(close, 1)", pl.col("close").shift(3), "wilder_rsi_14"):
        assert assert_causal_factor_expression(good) is True


def test_factor_lab_prefix_truncation_invariance_zero_lookahead_flips():
    panel = _build_synthetic_panel(n_days=70, seed=101)
    audit = verify_prefix_invariance(panel, factor_names=list(CANONICAL_FACTOR_NAMES), mad_sigma=5.0, sample_points=4)
    assert audit["passed"] is True
    assert audit["lookahead_flips"] == 0
    assert audit["checked_cutoffs"] >= 2
    assert set(audit["checked_factors"]) == set(CANONICAL_FACTOR_NAMES)


def test_factor_lab_mad_5sigma_winsorization_and_null_preservation():
    df = pl.DataFrame(
        {
            "date": ["2025-01-02"] * 8 + ["2025-01-03"] * 4,
            "symbol": [f"S{i}" for i in range(8)] + [f"S{i}" for i in range(4)],
            "raw_f": [1.0, 1.1, 0.9, 1.05, 0.95, 1.02, 500.0, None, 2.0, 2.1, 1.9, -300.0],
        }
    )
    out = mad_winsorize_cross_section(df, "raw_f", n_sigma=5.0)
    day1 = out.filter(pl.col("date") == "2025-01-02")
    vals = day1["raw_f"].to_list()
    # Outlier 500.0 must be tightly clipped well below 500.0
    assert vals[6] < 5.0
    assert vals[6] > 1.0
    # Null must remain strictly None (never 0)
    assert vals[7] is None
    # Negative outlier on day 2 clipped cleanly
    day2_vals = out.filter(pl.col("date") == "2025-01-03")["raw_f"].to_list()
    assert day2_vals[3] > -5.0


def test_factor_lab_ols_orthogonalization_fits_strictly_on_in_sample_only():
    panel = _build_synthetic_panel(n_days=60, seed=7)
    base_df = panel.with_columns(
        (pl.col("close") / pl.col("close").shift(5).over("symbol") - 1.0).alias("f_test")
    )
    out_orig, meta_orig = ols_orthogonalize_in_sample_only(base_df, "f_test", in_sample_ratio=0.70)
    cutoff = meta_orig["is_date_cutoff"]
    assert cutoff is not None
    assert meta_orig["fit_split"] == "IN_SAMPLE_ONLY"
    assert meta_orig["is_observations"] > 0
    assert meta_orig["oos_observations"] > 0

    # Violently perturb OOS factor values after `cutoff`: IS betas & IS orthogonalized outputs MUST NOT move!
    perturbed_df = base_df.with_columns(
        pl.when(pl.col("date") > cutoff)
        .then(pl.col("f_test") * 100.0 + 99.0)
        .otherwise(pl.col("f_test"))
        .alias("f_test")
    )
    out_pert, meta_pert = ols_orthogonalize_in_sample_only(perturbed_df, "f_test", in_sample_ratio=0.70)

    assert meta_pert["size_proxy_beta"] == meta_orig["size_proxy_beta"]
    assert meta_pert["r2_in_sample"] == meta_orig["r2_in_sample"]

    is_orig = out_orig.filter(pl.col("date") <= cutoff).sort(["symbol", "date"])["f_test_ortho"].to_numpy()
    is_pert = out_pert.filter(pl.col("date") <= cutoff).sort(["symbol", "date"])["f_test_ortho"].to_numpy()
    finite = np.isfinite(is_orig) & np.isfinite(is_pert)
    assert np.allclose(is_orig[finite], is_pert[finite], atol=1e-12)


def test_factor_lab_vif_blocks_collinear_pair_and_bh_fdr_in_unit_interval():
    rng = np.random.default_rng(123)
    panel = _build_synthetic_panel(n_days=55, seed=19)
    n = panel.height
    x1 = rng.normal(0.0, 1.0, size=n)
    x2 = 2.5 * x1 + rng.normal(0.0, 0.05, size=n)  # near-collinear with x1 (VIF >> 5)
    x3 = rng.normal(0.0, 1.0, size=n)  # independent (VIF ~ 1)

    panel_with_cols = panel.with_columns(
        pl.Series("fac_a", x1, dtype=pl.Float64),
        pl.Series("fac_b_collinear", x2, dtype=pl.Float64),
        pl.Series("fac_c_indep", x3, dtype=pl.Float64),
    )

    vif_map, _ = compute_factor_vif(panel_with_cols, ["fac_a", "fac_b_collinear", "fac_c_indep"])
    assert vif_map["fac_a"]["vif"] > 5.0
    assert vif_map["fac_a"]["collinearity_blocked"] is True
    assert vif_map["fac_b_collinear"]["vif"] > 5.0
    assert vif_map["fac_b_collinear"]["collinearity_blocked"] is True
    assert vif_map["fac_c_indep"]["vif"] < 5.0
    assert vif_map["fac_c_indep"]["collinearity_blocked"] is False

    # BH-FDR q-values strictly in [0, 1] and monotone
    q_map = benjamini_hochberg_fdr({"f1": 0.002, "f2": 0.03, "f3": 0.45, "f4": 0.90, "f_null": None})
    assert q_map["f_null"] is None
    for key in ("f1", "f2", "f3", "f4"):
        assert 0.0 <= float(q_map[key]) <= 1.0
    assert q_map["f1"] <= q_map["f2"] <= q_map["f3"] <= q_map["f4"]
    assert q_map["f1"] >= 0.002

    # Full panel evaluation propagates collinearity_blocked and BH-FDR q-values
    res = evaluate_factor_panel(
        panel_with_cols,
        factors=["fac_a", "fac_b_collinear", "fac_c_indep"],
        survivorship_coverage_ratio=0.82,
    )
    assert "fac_a" in res["collinearity_blocked_factors"]
    assert "fac_b_collinear" in res["collinearity_blocked_factors"]
    assert "fac_c_indep" not in res["collinearity_blocked_factors"]
    for item in res["factors"]:
        if item["fdr_q_value"] is not None:
            assert 0.0 <= item["fdr_q_value"] <= 1.0


def test_factor_lab_survivorship_gate_cost_stress_and_draft_compiler():
    panel = _build_synthetic_panel(n_days=75, seed=31)

    res_biased = evaluate_factor_panel(
        panel,
        factors=["momentum_5d", "volume_ratio", "range_compression"],
        survivorship_coverage_ratio=0.88,
    )
    assert res_biased["survivorship_coverage_ratio"] == pytest.approx(0.88)
    assert res_biased["survivorship_warning"] is True
    assert res_biased["validity_tag"] == "EXPLORATORY_SURVIVORSHIP_BIASED"
    assert res_biased["lookahead_flips"] == 0
    assert res_biased["execution_model_version"] == EXECUTION_MODEL_VERSION

    # Long-Only 1x and 2x net curves strictly respect execution_model cost ordering: net_2x <= net_1x <= gross
    for item in res_biased["factors"]:
        cost_blk = item["long_only_net_curve"]
        assert cost_blk["execution_model_version"] == EXECUTION_MODEL_VERSION
        assert cost_blk["gross_return_pct"] is not None
        assert cost_blk["net_1x_return_pct"] <= cost_blk["gross_return_pct"]
        assert cost_blk["net_2x_return_pct"] <= cost_blk["net_1x_return_pct"]

    res_verified = evaluate_factor_panel(
        panel,
        factors=["momentum_5d"],
        survivorship_coverage_ratio=0.97,
    )
    assert res_verified["survivorship_warning"] is False
    assert res_verified["validity_tag"] == "PIT_SURVIVORSHIP_VERIFIED"

    # Compile every built-in factor into a validated RESEARCH_DRAFT StrategySpecV2 YAML/dict
    for fname in CANONICAL_FACTOR_NAMES:
        draft = compile_factor_to_strategy_spec_draft(fname)
        assert draft["audit_ok"] is True
        assert draft["lifecycle_stage"] == "RESEARCH_DRAFT"
        assert draft["formal_eligible"] is False
        assert draft["snapshot_hash"] and len(draft["snapshot_hash"]) == 64
        parsed_spec = parse_strategy_spec_text(draft["spec_yaml"])
        re_audit = compile_and_audit_spec(parsed_spec)
        assert re_audit.ok is True
        assert re_audit.effective_lifecycle_stage == "RESEARCH_DRAFT"
        assert isinstance(yaml.safe_load(draft["spec_yaml"]), dict)


def test_live_fastapi_factor_lab_evaluate_with_real_parquet_bars(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    # Seed an isolated LocalMarketStore (tmp Parquet dir + isolated SQLite manifest DB)
    # so the test passes deterministically in clean CI environments without host market_parquet/.
    eng = _make_isolated_sqlite_engine(tmp_path, "factor_lab_manifest.db")
    ParquetSnapshotManifest.__table__.create(bind=eng, checkfirst=True)
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    iso_store = LocalMarketStore(explicit_root=tmp_path / "market_parquet")
    iso_store._open_session = staticmethod(lambda: session_factory())  # type: ignore[method-assign]

    seed_symbols = ["NVDA", "AMD", "AVGO", "AAPL", "MSFT", "GOOGL"]
    seed_panel = _build_synthetic_panel(n_days=75, symbols=seed_symbols, seed=2026)
    for sym in seed_symbols:
        sym_rows = (
            seed_panel.filter(pl.col("symbol") == sym)
            .select(["date", "open", "high", "low", "close", "volume"])
            .to_dicts()
        )
        iso_store.commit_snapshot(
            symbol=sym,
            raw_bars=sym_rows,
            interval="1d",
            source_id="USER_IMPORTED",
            adjustment="raw",
        )

    monkeypatch.setattr(v2_strategy, "local_market_store", iso_store)
    monkeypatch.setattr(polars_engine, "local_market_store", iso_store)

    client = _make_client()
    resp = client.post(
        "/api/v2/strategies/factor-lab/evaluate",
        json={
            "factors": [
                "momentum_5d",
                "momentum_20d",
                "volatility_20d",
                "volume_ratio",
                "mean_reversion_zscore",
                "range_compression",
                "wilder_rsi_14",
            ],
            "timeframe": "1d",
            "primary_horizon": 5,
            "horizons": [1, 3, 5, 10],
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["schema_version"] == "quantpilot.factor_lab/v2"
    assert body["engine"] == "polars"
    assert body["execution_timing"] == "NEXT_OPEN"
    assert body["execution_model_version"] == EXECUTION_MODEL_VERSION
    assert body["panel_rows"] > 0
    assert len(body["symbols_evaluated"]) >= 5
    assert body["lookahead_flips"] == 0
    assert body["survivorship_coverage_ratio"] < 0.95
    assert body["survivorship_warning"] is True
    assert body["validity_tag"] == "EXPLORATORY_SURVIVORSHIP_BIASED"
    assert len(body["factors"]) == 7

    for item in body["factors"]:
        assert len(item["decay_curve"]) == 4
        assert [pt["horizon"] for pt in item["decay_curve"]] == [1, 3, 5, 10]
        assert len(item["quantiles"]) == 5
        assert item["ols_neutralization"]["fit_split"] == "IN_SAMPLE_ONLY"
        if item["fdr_q_value"] is not None:
            assert 0.0 <= item["fdr_q_value"] <= 1.0
        cost_blk = item["long_only_net_curve"]
        assert cost_blk["execution_model_version"] == EXECUTION_MODEL_VERSION
        if cost_blk["gross_return_pct"] is not None:
            assert cost_blk["net_2x_return_pct"] <= cost_blk["net_1x_return_pct"] <= cost_blk["gross_return_pct"]

    draft = body["compiled_strategy_draft"]
    assert draft is not None
    assert draft["lifecycle_stage"] == "RESEARCH_DRAFT"
    assert draft["formal_eligible"] is False
    assert draft["audit_ok"] is True

    # Ensure lookahead factor names are rejected with HTTP 422 on the live endpoint
    r_bad = client.post(
        "/api/v2/strategies/factor-lab/evaluate",
        json={"factors": ["future_close_leak"]},
    )
    assert r_bad.status_code == 422


def test_w4b_files_have_zero_noqa_and_zero_custom_cost_constants():
    owned_paths = [
        REPO_ROOT / "backend" / "quant_engine" / "__init__.py",
        REPO_ROOT / "backend" / "quant_engine" / "a09_signal_hub.py",
        REPO_ROOT / "backend" / "factor_lab" / "__init__.py",
        REPO_ROOT / "backend" / "factor_lab" / "polars_engine.py",
        REPO_ROOT / "backend" / "schemas" / "v2_quant.py",
        REPO_ROOT / "backend" / "tests" / "test_v2_a09_mortality_and_factor_lab.py",
    ]
    noqa_token = "#" + " noqa"
    mac_user_prefix = "/" + "Users" + "/"
    for path in owned_paths:
        src = path.read_text(encoding="utf-8")
        assert noqa_token not in src, f"Forbidden noqa found in {path}"
        assert mac_user_prefix not in src, f"Forbidden personal path found in {path}"
        tree = ast.parse(src)
        assigned_names = {
            target.id.lower()
            for node in ast.walk(tree)
            if isinstance(node, ast.Assign)
            for target in node.targets
            if isinstance(target, ast.Name)
        }
        for forbidden in ("slippage_bps", "default_slippage_bps", "commission_per_trade", "flat_commission"):
            assert forbidden not in assigned_names, f"Hardcoded cost constant {forbidden} found in {path}"
