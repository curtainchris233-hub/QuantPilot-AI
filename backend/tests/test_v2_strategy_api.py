"""QuantPilot AI 2.0 — Test Suite for StrategySpec v2, 5-Pillar Comparable Strategy Library,
Deterministic Causal Backtest (`LocalMarketStore` + `quant_core.indicators` + `execution_model.py`),
and Strategy Mortality Log.
"""

from __future__ import annotations

import ast
import math
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api import v2_strategy
from backtest.execution_model import EXECUTION_MODEL_VERSION
from models.market_manifest import ParquetSnapshotManifest
from storage.local_market_store import LocalMarketStore
from strategy_lab.verifier import REVOKED_NON_REPRODUCIBLE_STATUS
from strategy_spec.schema_v2 import (
    StrategySpecV2,
    compile_and_audit_spec,
    parse_strategy_spec_text,
)

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_client() -> TestClient:
    app = FastAPI()
    app.include_router(v2_strategy.router)
    return TestClient(app)


def _valid_spec_dict(**overrides: Any) -> Dict[str, Any]:
    base: Dict[str, Any] = {
        "api_version": "quantpilot.strategy/v2",
        "id": "us_trend_ema_rsi_v2",
        "version": "2.0.0",
        "title": "US Trend EMA + Wilder RSI Swing",
        "family": "TREND_FOLLOWING",
        "market": "US",
        "timeframe": "1d",
        "direction": "LONG_ONLY",
        "source_origin": "USER_DSL",
        "lifecycle_stage": "RESEARCH_DRAFT",
        "engine": "dsl_ast",
        "idea_card": {
            "hypothesis": "Trend pullbacks above EMA50 with Wilder RSI recovery yield positive skew.",
            "expected_regimes": ["UP_LOW_VOL", "UP_NORMAL"],
            "known_failure_modes": ["RANGE_HIGH_VOL", "DOWN_TREND"],
            "invalidation_criteria": "Close below EMA50 or 2x cost drag turns net expectancy negative.",
        },
        "indicator_bindings": [
            {"alias": "ema_20", "fn": "ema", "unit": "PRICE", "smoothing_method": "ema", "params": {"length": 20}},
            {"alias": "ema_50", "fn": "ema", "unit": "PRICE", "smoothing_method": "ema", "params": {"length": 50}},
            {"alias": "rsi_14", "fn": "rsi", "unit": "RATIO_0_100", "smoothing_method": "wilder", "params": {"length": 14}},
            {"alias": "atr_14", "fn": "atr", "unit": "ATR", "smoothing_method": "wilder", "params": {"length": 14}},
            {"alias": "vr_5_20", "fn": "volume_ratio", "unit": "VOL_RATIO", "smoothing_method": "sma", "params": {"short_win": 5, "long_win": 20}},
            {"alias": "z_20", "fn": "rolling_zscore", "unit": "ZSCORE", "smoothing_method": "none", "params": {"length": 20}},
        ],
        "hard_gates": ["close > ema_50"],
        "entry_dsl": "close > ema_20 and rsi_14 >= 45 and rsi_14 <= 72 and vr_5_20 >= 1.05 and (close - ema_20) <= 2.0 * atr_14",
        "exit_dsl": "close < ema_20 or rsi_14 > 78",
        "risk": {
            "stop_loss_atr_mult": 2.0,
            "take_profit_r_mult": 3.0,
            "max_holding_bars": 15,
        },
        "execution_timing": "NEXT_OPEN",
        "cost_profile": "MARKET_REALISTIC",
        "stress_multiplier": 1.0,
        "consumer_capabilities": {
            "backtest": True,
            "market_scan": True,
            "chart_marker_mode": "DIRECT_BAR_SIGNALS",
            "alerts_a09": True,
            "paper_shadow": True,
            "scorecard_tracks": ["direction_multi_h_v2", "plan_outcome_1_5d_v2"],
        },
    }
    base.update(overrides)
    return base


def _make_isolated_store(tmp_path: Path) -> LocalMarketStore:
    tmp_path.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "manifest_v2_strat.db"
    eng = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    ParquetSnapshotManifest.__table__.create(bind=eng, checkfirst=True)
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    store = LocalMarketStore(explicit_root=tmp_path / "market_parquet")
    store._open_session = staticmethod(lambda: session_factory())
    return store


def _generate_wave_bars(
    n_bars: int = 180,
    start: date = date(2024, 1, 2),
    base_price: float = 100.0,
) -> List[Dict[str, Any]]:
    """Generate realistic synthetic multi-cycle trending + pullback OHLCV bars for causal backtesting."""
    bars: List[Dict[str, Any]] = []
    d = start
    prev_close = base_price
    for i in range(n_bars):
        while d.weekday() >= 5:
            d += timedelta(days=1)
        # Smooth upward drift + cyclical swing waves so EMA/ADX/RSI/VWAP trigger multiple real round trips.
        trend = base_price * (1.0 + 0.0018 * i)
        wave = 7.5 * math.sin(i / 7.0) + 3.2 * math.cos(i / 13.0)
        close_px = max(10.0, round(trend + wave, 4))
        open_px = max(10.0, round(prev_close + (close_px - prev_close) * 0.35, 4))
        high_px = round(max(open_px, close_px) * 1.012, 4)
        low_px = round(min(open_px, close_px) * 0.988, 4)
        vol = round(1_800_000.0 * (1.0 + 0.45 * abs(math.sin(i / 5.0))), 2)
        bars.append(
            {
                "date": d.isoformat(),
                "open": open_px,
                "high": high_px,
                "low": low_px,
                "close": close_px,
                "volume": vol,
                "closed": True,
            }
        )
        prev_close = close_px
        d += timedelta(days=1)
    return bars


# =============================================================================
# 1. StrategySpec v2 Static Compiler & Auditor Tests
# =============================================================================


def test_valid_spec_json_and_yaml_produce_identical_deterministic_snapshot_hash():
    spec_dict = _valid_spec_dict()
    spec_json = StrategySpecV2.model_validate(spec_dict)
    res1 = compile_and_audit_spec(spec_json)
    res2 = compile_and_audit_spec(spec_json)

    assert res1.ok is True
    assert res1.snapshot_hash is not None
    assert len(res1.snapshot_hash) == 64
    assert res1.snapshot_hash == res2.snapshot_hash
    assert res1.compiled_ir is not None
    assert res1.compiled_ir.execution_timing == "NEXT_OPEN"
    assert res1.compiled_ir.execution_model_version == EXECUTION_MODEL_VERSION
    assert res1.formal_eligible is False

    # Equivalent YAML text must compile to the exact same SHA-256 snapshot hash.
    yaml_text = yaml.safe_dump(spec_dict, sort_keys=False, allow_unicode=True)
    spec_from_yaml = parse_strategy_spec_text(yaml_text)
    res_yaml = compile_and_audit_spec(spec_from_yaml)
    assert res_yaml.ok is True
    assert res_yaml.snapshot_hash == res1.snapshot_hash

    # Endpoint check: JSON dict & YAML envelope & raw YAML header all return 200 with same hash.
    client = _make_client()
    r_json = client.post("/api/v2/strategies/validate-spec", json=spec_dict)
    assert r_json.status_code == 200, r_json.text
    assert r_json.json()["valid"] is True
    assert r_json.json()["snapshot_hash"] == res1.snapshot_hash

    r_yaml_env = client.post("/api/v2/strategies/validate-spec", json={"yaml": yaml_text})
    assert r_yaml_env.status_code == 200, r_yaml_env.text
    assert r_yaml_env.json()["snapshot_hash"] == res1.snapshot_hash

    r_yaml_raw = client.post(
        "/api/v2/strategies/validate-spec",
        content=yaml_text,
        headers={"Content-Type": "application/x-yaml"},
    )
    assert r_yaml_raw.status_code == 200, r_yaml_raw.text
    assert r_yaml_raw.json()["snapshot_hash"] == res1.snapshot_hash


def test_spec_auditor_rejects_hardcoded_slippage_and_commission_overrides():
    client = _make_client()

    # Top-level slippage_bps override
    bad_slip = _valid_spec_dict(slippage_bps=5.0)
    r1 = client.post("/api/v2/strategies/validate-spec", json=bad_slip)
    assert r1.status_code == 422
    assert "HARDCODED_EXECUTION_COST_FORBIDDEN" in r1.json()["detail"]["violation_codes"]

    # Nested commission override inside risk
    bad_comm = _valid_spec_dict()
    bad_comm["risk"]["commission"] = 1.0
    r2 = client.post("/api/v2/strategies/validate-spec", json=bad_comm)
    assert r2.status_code == 422
    assert "HARDCODED_EXECUTION_COST_FORBIDDEN" in r2.json()["detail"]["violation_codes"]

    # Nested commission_rate inside params
    bad_params = _valid_spec_dict(params={"commission_rate": 0.0005})
    r3 = client.post("/api/v2/strategies/validate-spec", json=bad_params)
    assert r3.status_code == 422
    assert "HARDCODED_EXECUTION_COST_FORBIDDEN" in r3.json()["detail"]["violation_codes"]


@pytest.mark.parametrize(
    "bad_expr",
    [
        "shift(close, -1) > close",
        "close.shift(-1) > close",
        "future_close > close",
        "lead(close, 1) > close",
        "bfill(close) > ema_20",
        "shift(close, 1, center=True) > ema_20",
    ],
)
def test_spec_auditor_rejects_lookahead_expressions(bad_expr: str):
    client = _make_client()
    payload = _valid_spec_dict(entry_dsl=bad_expr)
    resp = client.post("/api/v2/strategies/validate-spec", json=payload)
    assert resp.status_code == 422, f"Expected 422 for lookahead expr {bad_expr!r}"
    detail = resp.json()["detail"]
    assert "LOOKAHEAD_EXPRESSION_FORBIDDEN" in detail["violation_codes"]


def test_spec_auditor_enforces_dimensional_unit_consistency():
    client = _make_client()

    # 1. RATIO_0_100 compared against <1.0 decimal (`rsi_14 < 0.7`) -> rejected!
    bad_scale = _valid_spec_dict(entry_dsl="rsi_14 < 0.7")
    r_scale = client.post("/api/v2/strategies/validate-spec", json=bad_scale)
    assert r_scale.status_code == 422
    assert "DIMENSIONAL_SCALE_MISMATCH" in r_scale.json()["detail"]["violation_codes"]

    # 2. Cross-unit comparison: `close` (PRICE) vs `rsi_14` (RATIO_0_100) -> rejected!
    bad_cross = _valid_spec_dict(entry_dsl="close > rsi_14")
    r_cross = client.post("/api/v2/strategies/validate-spec", json=bad_cross)
    assert r_cross.status_code == 422
    assert "DIMENSIONAL_UNIT_MISMATCH" in r_cross.json()["detail"]["violation_codes"]

    # 3. Cross-unit comparison: `close` (PRICE) vs `z_20` (ZSCORE) -> rejected!
    bad_z = _valid_spec_dict(entry_dsl="close > z_20")
    r_z = client.post("/api/v2/strategies/validate-spec", json=bad_z)
    assert r_z.status_code == 422
    assert "DIMENSIONAL_UNIT_MISMATCH" in r_z.json()["detail"]["violation_codes"]

    # 4. Indicator binding declaring wrong unit for quant_core function (`rsi` as `PRICE`) -> rejected!
    bad_binding = _valid_spec_dict(
        indicator_bindings=[
            {"alias": "rsi_14", "fn": "rsi", "unit": "PRICE", "smoothing_method": "wilder", "params": {"length": 14}},
        ],
        hard_gates=[],
        entry_dsl="rsi_14 < 30",
        exit_dsl="rsi_14 > 70",
    )
    r_bind = client.post("/api/v2/strategies/validate-spec", json=bad_binding)
    assert r_bind.status_code == 422
    assert "INDICATOR_UNIT_MISMATCH" in r_bind.json()["detail"]["violation_codes"]


def test_spec_auditor_locks_nl_ai_to_research_draft_and_next_open():
    client = _make_client()

    # Valid NL_AI spec in RESEARCH_DRAFT compiles cleanly with draft lock active
    nl_draft = _valid_spec_dict(source_origin="NL_AI", lifecycle_stage="RESEARCH_DRAFT")
    r_ok = client.post("/api/v2/strategies/validate-spec", json=nl_draft)
    assert r_ok.status_code == 200, r_ok.text
    body = r_ok.json()
    assert body["effective_lifecycle_stage"] == "RESEARCH_DRAFT"
    assert body["nl_ai_locked_to_draft"] is True
    assert body["formal_eligible"] is False

    # NL_AI attempting FORMAL must be rejected AND effective stage still locked to RESEARCH_DRAFT
    nl_formal = _valid_spec_dict(source_origin="NL_AI", lifecycle_stage="FORMAL")
    r_bad = client.post("/api/v2/strategies/validate-spec", json=nl_formal)
    assert r_bad.status_code == 422
    detail = r_bad.json()["detail"]
    assert "NL_AI_LIFECYCLE_LOCKED" in detail["violation_codes"]
    assert detail["effective_lifecycle_stage"] == "RESEARCH_DRAFT"
    assert detail["formal_eligible"] is False

    # NL_AI attempting python_v2_sandbox must be rejected
    nl_py = _valid_spec_dict(source_origin="NL_AI", lifecycle_stage="RESEARCH_DRAFT", engine="python_v2_sandbox")
    r_py = client.post("/api/v2/strategies/validate-spec", json=nl_py)
    assert r_py.status_code == 422
    assert "NL_AI_REQUIRES_DSL_AST" in r_py.json()["detail"]["violation_codes"]

    # Non-NEXT_OPEN execution_timing must be rejected
    same_close = _valid_spec_dict(execution_timing="SAME_CLOSE")
    r_timing = client.post("/api/v2/strategies/validate-spec", json=same_close)
    assert r_timing.status_code == 422
    assert "EXECUTION_TIMING_LOCKED" in r_timing.json()["detail"]["violation_codes"]


# =============================================================================
# 2. 5-Pillar Comparable Strategy Registry & Side-by-Side Compare Tests
# =============================================================================


def test_comparison_registry_returns_six_core_families_plus_h1_with_honest_zero_validated():
    client = _make_client()
    resp = client.get("/api/v2/strategies/comparison-registry")
    assert resp.status_code == 200, resp.text
    data = resp.json()

    expected_ids = {
        "A1_TSMOM_EMA_ADX",
        "B1_SWING_3_5D_ATR",
        "D1_TTM_SQUEEZE_ORB",
        "C1_RSI_ZSCORE_MR",
        "E1_CAUSAL_STRUCTURE",
        "F1_VWAP_CMF_PROXY",
        "H1_FREE_PEAD",
    }
    returned_ids = {item["strategy_id"] for item in data["strategies"]}
    assert returned_ids == expected_ids
    assert data["core_family_count"] == 6
    assert data["total_strategies"] == 7

    # Honesty lock: Phase 0 baseline must NOT inflate validated_count (legacy rsi_reversion@v2 is revoked!)
    assert data["validated_count"] == 0
    assert data["validated_label"] == "0/6 Validated"
    assert data["revoked_count"] >= 1
    assert data["execution_model_version"] == EXECUTION_MODEL_VERSION

    expected_regimes = {
        "UP_LOW_VOL",
        "UP_NORMAL",
        "UP_HIGH_VOL",
        "RANGE_LOW_VOL",
        "RANGE_HIGH_VOL",
        "DOWN_TREND",
    }
    expected_compact_labels = ["多稳", "多波", "震荡", "下行"]

    for rec in data["strategies"]:
        # Pillar 1: sample
        sample = rec["sample"]
        assert sample["universe"]
        assert sample["symbol_count"] > 0
        assert sample["timeframe"] == "1d"
        assert ".." in sample["date_range"]
        assert sample["total_trades_n"] > 0
        assert sample["oos_trades_n"] > 0
        assert len(sample["parquet_snapshot_sha256"]) == 64
        assert sample["pit_grade"] in ("PIT_VERIFIED", "PARTIAL_SURVIVORSHIP_WARN", "NON_PIT_EXPLORATORY")

        # Pillar 2: cost (computed via execution_model.py)
        cost = rec["cost"]
        assert cost["execution_model_version"] == EXECUTION_MODEL_VERSION
        assert cost["round_trip_cost_1x_pct"] > 0.0
        assert cost["cost_drag_pct"] >= 0.0
        assert cost["gross_return_pct"] >= cost["net_return_pct"]
        assert cost["stress_1x_r"] >= cost["stress_2x_r"] >= cost["stress_3x_r"]
        assert cost["breakeven_cost_mult"] is not None and cost["breakeven_cost_mult"] > 0.0

        # Pillar 3: oos
        oos = rec["oos"]
        assert oos["validated"] is False
        assert oos["n_trials"] >= 1
        assert oos["wf_folds_total"] >= oos["wf_folds_passed"] >= 0
        assert oos["oos_decay_pct"] is not None

        # Pillar 4: regime_adaptability
        reg = rec["regime_adaptability"]
        assert set(reg["matrix"].keys()) == expected_regimes
        assert [c["label_zh"] for c in reg["compact_cells"]] == expected_compact_labels
        for cell in reg["matrix"].values():
            if cell["n"] < 10:
                assert cell["status"] == "INSUFFICIENT_EVIDENCE"
                assert cell["oos_sharpe"] is None

        # Pillar 5: forward_paper
        fwd = rec["forward_paper"]
        assert fwd["retention_verdict"] != "RETAIN"
        assert fwd["retention_verdict"] in ("WATCH", "DEMOTE", "RETIRED")
        assert fwd["verdict_reason"]

    # Verify H1_FREE_PEAD explicitly exposes SEC acceptanceDateTime & seasonal RW SUE honesty
    h1 = next(item for item in data["strategies"] if item["strategy_id"] == "H1_FREE_PEAD")
    assert h1["is_core_family"] is False
    assert h1["sample"]["pit_grade"] == "PIT_VERIFIED"
    assert "acceptanceDateTime" in h1["data_honesty_disclosure"]
    assert "SUE_RW" in h1["data_honesty_disclosure"]

    # Query filter check: include_h1=false returns exactly the 6 core families
    r_core = client.get("/api/v2/strategies/comparison-registry?include_h1=false")
    assert r_core.status_code == 200
    assert r_core.json()["total_strategies"] == 6


def test_compare_endpoint_aligns_two_and_three_strategies_and_rejects_invalid_counts():
    client = _make_client()

    # Valid 2-strategy comparison
    r2 = client.post(
        "/api/v2/strategies/compare",
        json={"strategy_ids": ["A1_TSMOM_EMA_ADX", "C1_RSI_ZSCORE_MR"]},
    )
    assert r2.status_code == 200, r2.text
    b2 = r2.json()
    assert b2["strategy_ids"] == ["A1_TSMOM_EMA_ADX", "C1_RSI_ZSCORE_MR"]
    assert len(b2["strategies"]) == 2
    assert len(b2["metric_comparisons"]) >= 10
    assert len(b2["regime_side_by_side"]) == 6
    assert len(b2["trade_off_notes"]) >= 2
    for row in b2["metric_comparisons"]:
        assert len(row["values"]) == 2
        if row["winner_index"] is not None:
            assert row["winner_index"] in (0, 1)
            assert row["winner_strategy_id"] == b2["strategy_ids"][row["winner_index"]]

    # Valid 3-strategy comparison including H1_FREE_PEAD
    r3 = client.post(
        "/api/v2/strategies/compare",
        json={"strategy_ids": ["A1_TSMOM_EMA_ADX", "B1_SWING_3_5D_ATR", "H1_FREE_PEAD"]},
    )
    assert r3.status_code == 200, r3.text
    assert len(r3.json()["strategies"]) == 3

    # Rejects <2, >3, duplicate, and unknown IDs
    assert client.post("/api/v2/strategies/compare", json={"strategy_ids": ["A1_TSMOM_EMA_ADX"]}).status_code == 422
    assert (
        client.post(
            "/api/v2/strategies/compare",
            json={
                "strategy_ids": [
                    "A1_TSMOM_EMA_ADX",
                    "B1_SWING_3_5D_ATR",
                    "C1_RSI_ZSCORE_MR",
                    "D1_TTM_SQUEEZE_ORB",
                ]
            },
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v2/strategies/compare",
            json={"strategy_ids": ["A1_TSMOM_EMA_ADX", "A1_TSMOM_EMA_ADX"]},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v2/strategies/compare",
            json={"strategy_ids": ["A1_TSMOM_EMA_ADX", "NON_EXISTENT_STRAT"]},
        ).status_code
        == 422
    )


# =============================================================================
# 3. Deterministic Causal Backtest via LocalMarketStore + ExecutionModel Tests
# =============================================================================


def test_causal_backtest_runs_on_local_market_store_with_stress_horizons_and_zero_lookahead(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    isolated_store = _make_isolated_store(tmp_path)
    bars = _generate_wave_bars(n_bars=180)
    isolated_store.commit_snapshot(
        symbol="AAPL",
        raw_bars=bars,
        interval="1d",
        source_id="USER_IMPORTED",
        adjustment="raw",
    )
    monkeypatch.setattr(v2_strategy, "local_market_store", isolated_store)

    client = _make_client()

    # 1. Run canonical A1_TSMOM_EMA_ADX backtest twice -> deterministic hash & normalized curve starting at 100.0
    req_body = {
        "symbol": "AAPL",
        "strategy_id": "A1_TSMOM_EMA_ADX",
        "interval": "1d",
        "initial_capital": 100_000.0,
    }
    r1 = client.post("/api/v2/strategies/backtest", json=req_body)
    r2 = client.post("/api/v2/strategies/backtest", json=req_body)
    assert r1.status_code == 200, r1.text
    assert r2.status_code == 200, r2.text

    res1 = r1.json()
    res2 = r2.json()
    assert res1["deterministic_hash"] == res2["deterministic_hash"]
    assert res1["execution_timing"] == "NEXT_OPEN"
    assert res1["closed_bars_only"] is True
    assert res1["execution_model_version"] == EXECUTION_MODEL_VERSION
    assert res1["bars_evaluated"] == 180
    assert len(res1["equity_curve"]) == 180
    assert res1["equity_curve"][0]["equity"] == pytest.approx(100.0)
    assert res1["equity_curve"][0]["benchmark"] == pytest.approx(100.0)

    # Must execute real round trips via execution_model.py with monotonic 1x/2x/3x stress friction
    assert res1["metrics"]["closed_trade_count"] >= 1
    assert res1["metrics"]["total_fees"] > 0.0
    assert res1["metrics"]["total_slippage"] > 0.0
    assert res1["metrics"]["cost_drag_pct"] >= 0.0
    st = res1["stress_test"]
    assert st["1x"]["return_pct"] >= st["2x"]["return_pct"] >= st["3x"]["return_pct"]
    assert st["1x"]["total_fees"] <= st["2x"]["total_fees"] <= st["3x"]["total_fees"]

    # Horizon summary covers 1/3/5 bars and strictly hides win_rate_pct when sample_count < 10
    horizons = res1["horizon_summary"]
    assert [h["horizon_bars"] for h in horizons] == [1, 3, 5]
    for h in horizons:
        if h["sample_count"] < 10:
            assert h["win_rate_pct"] is None
            assert h["sample_sufficient"] is False
        else:
            assert h["win_rate_pct"] is not None
            assert h["sample_sufficient"] is True

    # 2. Strict zero-lookahead prefix invariance test:
    #    Truncating at bar 120 vs heavily crashing bars [120:] must produce IDENTICAL equity[:120]!
    prefix_store = _make_isolated_store(tmp_path / "prefix")
    prefix_store.commit_snapshot(
        symbol="AAPL",
        raw_bars=bars[:120],
        interval="1d",
        source_id="USER_IMPORTED",
        adjustment="raw",
    )
    mutated_bars = [dict(b) for b in bars]
    for j in range(120, len(mutated_bars)):
        mutated_bars[j]["open"] = round(mutated_bars[j]["open"] * 0.45, 4)
        mutated_bars[j]["high"] = round(mutated_bars[j]["high"] * 0.45, 4)
        mutated_bars[j]["low"] = round(mutated_bars[j]["low"] * 0.45, 4)
        mutated_bars[j]["close"] = round(mutated_bars[j]["close"] * 0.45, 4)

    mutated_store = _make_isolated_store(tmp_path / "mutated")
    mutated_store.commit_snapshot(
        symbol="AAPL",
        raw_bars=mutated_bars,
        interval="1d",
        source_id="USER_IMPORTED",
        adjustment="raw",
    )

    monkeypatch.setattr(v2_strategy, "local_market_store", prefix_store)
    r_prefix = client.post("/api/v2/strategies/backtest", json=req_body)
    assert r_prefix.status_code == 200, r_prefix.text

    monkeypatch.setattr(v2_strategy, "local_market_store", mutated_store)
    r_mutated = client.post("/api/v2/strategies/backtest", json=req_body)
    assert r_mutated.status_code == 200, r_mutated.text

    eq_prefix = [pt["equity"] for pt in r_prefix.json()["equity_curve"]]
    eq_mutated_first_120 = [pt["equity"] for pt in r_mutated.json()["equity_curve"][:120]]
    assert eq_prefix == pytest.approx(eq_mutated_first_120, abs=1e-9)

    # 3. Custom StrategySpecV2 L1 DSL execution + audit rejection on bad spec
    monkeypatch.setattr(v2_strategy, "local_market_store", isolated_store)
    r_custom = client.post(
        "/api/v2/strategies/backtest",
        json={"symbol": "AAPL", "spec": _valid_spec_dict(), "interval": "1d"},
    )
    assert r_custom.status_code == 200, r_custom.text
    assert r_custom.json()["equity_curve"][0]["equity"] == pytest.approx(100.0)
    assert r_custom.json()["strategy_id"] == "us_trend_ema_rsi_v2"

    r_bad_spec = client.post(
        "/api/v2/strategies/backtest",
        json={"symbol": "AAPL", "spec": _valid_spec_dict(entry_dsl="rsi_14 < 0.7")},
    )
    assert r_bad_spec.status_code == 422
    assert "DIMENSIONAL_SCALE_MISMATCH" in r_bad_spec.json()["detail"]["violation_codes"]

    # 4. Missing valid symbol returns 404; malformed symbol returns 422
    r_missing = client.post("/api/v2/strategies/backtest", json={"symbol": "ZZZZ"})
    assert r_missing.status_code == 404
    assert r_missing.json()["detail"]["code"] == "LOCAL_BARS_NOT_FOUND"

    r_invalid_sym = client.post("/api/v2/strategies/backtest", json={"symbol": "BAD_SYM!"})
    assert r_invalid_sym.status_code == 422
    assert r_invalid_sym.json()["detail"]["code"] == "INVALID_SYMBOL"


# =============================================================================
# 4. Strategy Mortality Log & Static Engineering Hygiene Tests
# =============================================================================


def test_mortality_log_preserves_revoked_rsi_reversion_v2_and_cumulative_trials():
    client = _make_client()
    resp = client.get("/api/v2/strategies/mortality")
    assert resp.status_code == 200, resp.text
    data = resp.json()

    assert data["total_obituaries"] >= 1
    assert data["revoked_count"] >= 1
    assert data["total_n_trials_preserved"] >= 26

    revoked_rsi = [
        o
        for o in data["obituaries"]
        if o["strategy_id"] == "rsi_reversion" and o["status"] == REVOKED_NON_REPRODUCIBLE_STATUS
    ]
    assert len(revoked_rsi) >= 1
    obit = revoked_rsi[0]
    assert obit["retention_verdict"] == "RETIRED"
    assert obit["formal_signals_blocked"] is True
    assert obit["risk_stop_remains_active"] is True
    assert obit["n_trials_preserved"] >= 26
    assert REVOKED_NON_REPRODUCIBLE_STATUS in obit["death_cause_codes"]


def test_backtest_excludes_unclosed_bar_and_supports_all_canonical_strategies(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    isolated_store = _make_isolated_store(tmp_path)
    bars = _generate_wave_bars(n_bars=120)
    # Append one forming unclosed bar on the next weekday.
    last_d = date.fromisoformat(bars[-1]["date"]) + timedelta(days=1)
    while last_d.weekday() >= 5:
        last_d += timedelta(days=1)
    forming = dict(bars[-1])
    forming["date"] = last_d.isoformat()
    forming["closed"] = False
    bars_with_forming = bars + [forming]

    isolated_store.commit_snapshot(
        symbol="MSFT",
        raw_bars=bars_with_forming,
        interval="1d",
        source_id="USER_IMPORTED",
        adjustment="raw",
    )
    monkeypatch.setattr(v2_strategy, "local_market_store", isolated_store)

    client = _make_client()
    for sid in (
        "A1_TSMOM_EMA_ADX",
        "B1_SWING_3_5D_ATR",
        "D1_TTM_SQUEEZE_ORB",
        "C1_RSI_ZSCORE_MR",
        "E1_CAUSAL_STRUCTURE",
        "F1_VWAP_CMF_PROXY",
        "H1_FREE_PEAD",
    ):
        resp = client.post(
            "/api/v2/strategies/backtest",
            json={"symbol": "MSFT", "strategy_id": sid, "interval": "1d"},
        )
        assert resp.status_code == 200, f"{sid} failed: {resp.text}"
        body = resp.json()
        assert body["bars_evaluated"] == 120
        assert body["closed_bars_only"] is True
        assert body["equity_curve"][0]["equity"] == pytest.approx(100.0)


def test_causal_backtest_falls_back_from_1h_and_4h_to_1d_and_preserves_404_when_empty(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
):
    isolated_store = _make_isolated_store(tmp_path)
    daily_seed = _generate_wave_bars(n_bars=46, start=date(2026, 9, 8), base_price=550.0)

    # 1. Build 1h-only dataset for SPY (45 closed trading days + 1 unclosed intraday bar on day 46).
    spy_1h_bars: List[Dict[str, Any]] = []
    for day_idx, db in enumerate(daily_seed):
        d_str = db["date"]
        o_day = float(db["open"])
        h_day = float(db["high"])
        l_day = float(db["low"])
        c_day = float(db["close"])
        v_slot = round(float(db["volume"]) / 4.0, 2)
        mid1 = round(o_day + (c_day - o_day) * 0.35, 4)
        mid2 = round(o_day + (c_day - o_day) * 0.7, 4)
        slots = [
            ("14:30:00Z", "15:30:00Z", o_day, max(o_day, mid1), min(o_day, mid1), mid1),
            ("15:30:00Z", "16:30:00Z", mid1, h_day, min(mid1, mid2), mid2),
            ("16:30:00Z", "17:30:00Z", mid2, max(mid2, c_day), l_day, mid2),
            ("17:30:00Z", "18:30:00Z", mid2, max(mid2, c_day), min(mid2, c_day), c_day),
        ]
        is_closed_day = day_idx < 45
        for start_t, end_t, so, sh, sl, sc in slots:
            spy_1h_bars.append(
                {
                    "date": f"{d_str}T{start_t}",
                    "bar_start_utc": f"{d_str}T{start_t}",
                    "bar_end_utc": f"{d_str}T{end_t}",
                    "available_at_utc": f"{d_str}T{end_t}",
                    "open": so,
                    "high": sh,
                    "low": sl,
                    "close": sc,
                    "volume": v_slot,
                    "closed": is_closed_day,
                }
            )

    isolated_store.commit_snapshot(
        symbol="SPY",
        raw_bars=spy_1h_bars,
        interval="1h",
        source_id="USER_IMPORTED",
        adjustment="raw",
    )

    # Verify causal daily OHLCV aggregation invariants directly (open=first, high=max, low=min, close=last, vol=sum).
    resampled = v2_strategy._resample_intraday_bars_to_daily(
        spy_1h_bars,
        symbol="SPY",
        source_interval="1h",
    )
    assert len(resampled) == 45
    assert [b["date"] for b in resampled] == [b["date"] for b in daily_seed[:45]]
    assert resampled[0]["open"] == pytest.approx(daily_seed[0]["open"])
    assert resampled[0]["high"] == pytest.approx(daily_seed[0]["high"])
    assert resampled[0]["low"] == pytest.approx(daily_seed[0]["low"])
    assert resampled[0]["close"] == pytest.approx(daily_seed[0]["close"])
    assert resampled[0]["volume"] == pytest.approx(daily_seed[0]["volume"], rel=1e-4)
    assert all(b["interval"] == "1d" for b in resampled)

    # 2. Build 4h-only dataset for AVGO (40 closed trading days, NO 1d and NO 1h).
    avgo_4h_bars: List[Dict[str, Any]] = []
    for db in daily_seed[:40]:
        d_str = db["date"]
        o_day = float(db["open"])
        h_day = float(db["high"])
        l_day = float(db["low"])
        c_day = float(db["close"])
        mid = round((o_day + c_day) / 2.0, 4)
        avgo_4h_bars.append(
            {
                "date": f"{d_str}T14:30:00Z",
                "bar_start_utc": f"{d_str}T14:30:00Z",
                "bar_end_utc": f"{d_str}T18:30:00Z",
                "available_at_utc": f"{d_str}T18:30:00Z",
                "open": o_day,
                "high": h_day,
                "low": min(o_day, mid),
                "close": mid,
                "volume": 900_000.0,
                "closed": True,
            }
        )
        avgo_4h_bars.append(
            {
                "date": f"{d_str}T18:30:00Z",
                "bar_start_utc": f"{d_str}T18:30:00Z",
                "bar_end_utc": f"{d_str}T21:00:00Z",
                "available_at_utc": f"{d_str}T21:00:00Z",
                "open": mid,
                "high": max(mid, c_day),
                "low": l_day,
                "close": c_day,
                "volume": 1_100_000.0,
                "closed": True,
            }
        )

    isolated_store.commit_snapshot(
        symbol="AVGO",
        raw_bars=avgo_4h_bars,
        interval="4h",
        source_id="USER_IMPORTED",
        adjustment="raw",
    )

    monkeypatch.setattr(v2_strategy, "local_market_store", isolated_store)
    client = _make_client()

    # SPY on 1d succeeds via 1h -> 1d causal aggregation (and on 4h via 1h -> 4h)
    r_spy_1d = client.post(
        "/api/v2/strategies/backtest",
        json={"symbol": "SPY", "strategy_id": "A1_TSMOM_EMA_ADX", "interval": "1d"},
    )
    assert r_spy_1d.status_code == 200, r_spy_1d.text
    spy_body = r_spy_1d.json()
    assert spy_body["interval"] == "1d"
    assert spy_body["closed_bars_only"] is True
    assert spy_body["bars_evaluated"] == 45
    assert spy_body["date_range"] == f"{daily_seed[0]['date']}..{daily_seed[44]['date']}"
    assert spy_body["equity_curve"][0]["equity"] == pytest.approx(100.0)

    r_spy_4h = client.post(
        "/api/v2/strategies/backtest",
        json={"symbol": "SPY", "strategy_id": "A1_TSMOM_EMA_ADX", "interval": "4h"},
    )
    assert r_spy_4h.status_code == 200, r_spy_4h.text
    assert r_spy_4h.json()["interval"] == "4h"
    assert r_spy_4h.json()["bars_evaluated"] == 45

    # AVGO on 1d succeeds via 4h -> 1d fallback when 1h is absent
    r_avgo_1d = client.post(
        "/api/v2/strategies/backtest",
        json={"symbol": "AVGO", "strategy_id": "A1_TSMOM_EMA_ADX", "interval": "1d"},
    )
    assert r_avgo_1d.status_code == 200, r_avgo_1d.text
    assert r_avgo_1d.json()["bars_evaluated"] == 40
    assert r_avgo_1d.json()["interval"] == "1d"

    # Symbol with zero bars in 1d, 4h, and 1h still returns 404 cleanly
    r_none = client.post(
        "/api/v2/strategies/backtest",
        json={"symbol": "ZZZZ", "strategy_id": "A1_TSMOM_EMA_ADX", "interval": "1d"},
    )
    assert r_none.status_code == 404
    assert r_none.json()["detail"]["code"] == "LOCAL_BARS_NOT_FOUND"


def test_owned_modules_have_zero_noqa_and_zero_hardcoded_cost_constants():
    owned_paths = [
        REPO_ROOT / "backend" / "strategy_spec" / "__init__.py",
        REPO_ROOT / "backend" / "strategy_spec" / "schema_v2.py",
        REPO_ROOT / "backend" / "api" / "v2_strategy.py",
        REPO_ROOT / "backend" / "tests" / "test_v2_strategy_api.py",
    ]
    noqa_token = "#" + " noqa"
    mac_user_prefix = "/" + "Users" + "/"
    for path in owned_paths:
        src = path.read_text(encoding="utf-8")
        assert noqa_token not in src, f"Forbidden lint suppression found in {path}"
        assert mac_user_prefix not in src, f"Forbidden personal path found in {path}"

    # Verify v2_strategy.py never defines private slippage/commission constants
    v2_src = (REPO_ROOT / "backend" / "api" / "v2_strategy.py").read_text(encoding="utf-8")
    tree = ast.parse(v2_src)
    assigned_names = {
        target.id.lower()
        for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    for forbidden in ("slippage_bps", "default_slippage_bps", "commission_per_trade", "flat_commission"):
        assert forbidden not in assigned_names, f"v2_strategy.py must delegate costs to execution_model.py (found {forbidden})"
