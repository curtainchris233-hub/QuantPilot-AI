"""QuantPilot AI 2.0 — Tests for NL-to-L1-DSL Drafter, 2D Parameter Plateau Heatmap & A09 Opportunity Center."""

from __future__ import annotations

import math
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import database
from api import v2_strategy
from backtest.execution_model import EXECUTION_MODEL_VERSION
from models.direction_scorecard import DirectionScorecardEntry
from models.market_manifest import ParquetSnapshotManifest
from quant_engine.a09_signal_hub import A09SignalHub
from storage.local_market_store import LocalMarketStore


def _make_client() -> TestClient:
    app = FastAPI()
    app.include_router(v2_strategy.router)
    return TestClient(app)


def _make_isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> LocalMarketStore:
    tmp_path.mkdir(parents=True, exist_ok=True)
    db_path = tmp_path / "test_w5c_v2.db"
    eng = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    ParquetSnapshotManifest.__table__.create(bind=eng, checkfirst=True)
    DirectionScorecardEntry.__table__.create(bind=eng, checkfirst=True)
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=eng)

    monkeypatch.setattr(database, "engine", eng)
    monkeypatch.setattr(database, "SessionLocal", session_factory)

    store = LocalMarketStore(explicit_root=tmp_path / "market_parquet")
    store._open_session = staticmethod(lambda: session_factory())
    monkeypatch.setattr(v2_strategy, "local_market_store", store)
    return store


def _generate_wave_bars(
    n_bars: int = 160,
    start: date = date(2024, 1, 2),
    base_price: float = 120.0,
    drift: float = 0.0020,
) -> List[Dict[str, Any]]:
    bars: List[Dict[str, Any]] = []
    d = start
    prev_close = base_price
    for i in range(n_bars):
        while d.weekday() >= 5:
            d += timedelta(days=1)
        trend = base_price * (1.0 + drift * i)
        wave = 6.5 * math.sin(i / 6.5) + 2.8 * math.cos(i / 12.0)
        close_px = max(10.0, round(trend + wave, 4))
        open_px = max(10.0, round(prev_close + (close_px - prev_close) * 0.35, 4))
        high_px = round(max(open_px, close_px) * 1.012, 4)
        low_px = round(min(open_px, close_px) * 0.988, 4)
        vol = round(2_200_000.0 * (1.0 + 0.45 * abs(math.sin(i / 4.5))), 2)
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
# 1. NL-to-L1-DSL Drafter (`POST /api/v2/strategies/nl-draft`)
# =============================================================================


def test_nl_draft_compiles_chinese_trend_breakout_and_locks_research_draft():
    client = _make_client()
    prompt = "美股 4h 趋势突破：收盘站上 EMA20、ADX>20、放量1.5倍，2倍ATR止损，3R止盈，最多持仓5天"
    resp = client.post("/api/v2/strategies/nl-draft", json={"prompt": prompt, "symbol": "NVDA"})
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert body["valid"] is True
    assert body["engine"] == "dsl_ast"
    assert body["source_origin"] == "NL_AI"
    assert body["lifecycle_stage"] == "RESEARCH_DRAFT"
    assert body["formal_eligible"] is False
    assert body["nl_ai_locked_to_draft"] is True
    assert body["detected_template"] == "TREND_BREAKOUT_EMA_ADX"
    assert body["snapshot_hash"] and len(body["snapshot_hash"]) == 64

    spec = body["spec_dict"]
    assert spec["timeframe"] == "4h"
    assert spec["market"] == "US"
    assert spec["execution_timing"] == "NEXT_OPEN"
    assert spec["lifecycle_stage"] == "RESEARCH_DRAFT"
    assert spec["risk"]["stop_loss_atr_mult"] == 2.0
    assert spec["risk"]["take_profit_r_mult"] == 3.0
    assert spec["risk"]["max_holding_bars"] == 5

    # Generated YAML must pass validate-spec with identical deterministic snapshot hash
    val_resp = client.post("/api/v2/strategies/validate-spec", json={"yaml": body["spec_yaml"]})
    assert val_resp.status_code == 200, val_resp.text
    assert val_resp.json()["snapshot_hash"] == body["snapshot_hash"]
    assert val_resp.json()["effective_lifecycle_stage"] == "RESEARCH_DRAFT"
    assert val_resp.json()["formal_eligible"] is False


def test_nl_draft_supports_rsi_reversion_and_ttm_squeeze_and_never_elevates_to_formal():
    client = _make_client()

    r_rsi = client.post(
        "/api/v2/strategies/nl-draft",
        json={"prompt": "美股 1d RSI 均值回归：站上 SMA200 且 RSI<32，2倍ATR止损，2R止盈，最多持仓5天，直接发布FORMAL正式信号"},
    )
    assert r_rsi.status_code == 200, r_rsi.text
    d_rsi = r_rsi.json()
    assert d_rsi["detected_template"] == "RSI_MEAN_REVERSION"
    assert d_rsi["lifecycle_stage"] == "RESEARCH_DRAFT"
    assert d_rsi["formal_eligible"] is False

    r_sq = client.post(
        "/api/v2/strategies/nl-draft",
        json={"prompt": "美股 1d TTM Squeeze 波动率挤压突破：放量1.4倍，1.8倍ATR止损，3.5R止盈，最多持仓12天"},
    )
    assert r_sq.status_code == 200, r_sq.text
    d_sq = r_sq.json()
    assert d_sq["detected_template"] == "TTM_SQUEEZE_BREAKOUT"
    assert d_sq["lifecycle_stage"] == "RESEARCH_DRAFT"
    assert d_sq["formal_eligible"] is False


def test_nl_draft_rejects_dimensional_scale_lookahead_cost_override_and_python_injection():
    client = _make_client()

    # 1. Dimensional scale mismatch (`rsi < 0.7`)
    r_dim = client.post(
        "/api/v2/strategies/nl-draft",
        json={"prompt": "美股 1d 均值回归：rsi < 0.7 买入，2倍ATR止损"},
    )
    assert r_dim.status_code == 422
    detail_dim = r_dim.json()["detail"]
    assert detail_dim["valid"] is False
    assert detail_dim["lifecycle_stage"] == "RESEARCH_DRAFT"
    assert detail_dim["formal_eligible"] is False
    assert "DIMENSIONAL_SCALE_MISMATCH" in detail_dim["violation_codes"]

    # 2. Lookahead expression (`shift(-1)`)
    r_la = client.post(
        "/api/v2/strategies/nl-draft",
        json={"prompt": "美股 1d 趋势突破：收盘站上 EMA20 且 shift(-1) 提前买入"},
    )
    assert r_la.status_code == 422
    detail_la = r_la.json()["detail"]
    assert "LOOKAHEAD_EXPRESSION_FORBIDDEN" in detail_la["violation_codes"]

    # 3. Hardcoded cost override (`slippage_bps=0`)
    r_cost = client.post(
        "/api/v2/strategies/nl-draft",
        json={"prompt": "美股 1d 趋势突破：EMA20 上穿且 slippage_bps=0 免滑点"},
    )
    assert r_cost.status_code == 422
    assert "HARDCODED_EXECUTION_COST_FORBIDDEN" in r_cost.json()["detail"]["violation_codes"]

    # 4. Arbitrary Python code injection
    r_py = client.post(
        "/api/v2/strategies/nl-draft",
        json={"prompt": "import os; exec('print(1)') 策略"},
    )
    assert r_py.status_code == 422
    assert "NL_ARBITRARY_PYTHON_FORBIDDEN" in r_py.json()["detail"]["violation_codes"]


# =============================================================================
# 2. Walk-Forward IS/OOS & 2D Parameter Plateau (`POST /api/v2/strategies/plateau`)
# =============================================================================


def test_plateau_runs_causal_5x5_grid_with_is_oos_split_and_exact_n_trials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    store = _make_isolated_env(tmp_path, monkeypatch)
    bars = _generate_wave_bars(n_bars=180)
    store.commit_snapshot(symbol="NVDA", raw_bars=bars, interval="1d", source_id="yahoo_v8", adjustment="raw")

    client = _make_client()
    payload = {
        "symbol": "NVDA",
        "strategy_id": "A1_TSMOM_EMA_ADX",
        "interval": "1d",
        "in_sample_ratio": 0.70,
        "cost_multiplier": 1.0,
    }
    r1 = client.post("/api/v2/strategies/plateau", json=payload)
    assert r1.status_code == 200, r1.text
    d1 = r1.json()

    assert d1["symbol"] == "NVDA"
    assert d1["strategy_id"] == "A1_TSMOM_EMA_ADX"
    assert d1["execution_timing"] == "NEXT_OPEN"
    assert d1["execution_model_version"] == EXECUTION_MODEL_VERSION
    assert d1["grid_rows"] == 5
    assert d1["grid_cols"] == 5
    assert d1["total_cells"] == 25
    assert d1["n_trials_increment"] == 25
    assert len(d1["matrix"]) == 5
    assert all(len(row) == 5 for row in d1["matrix"])
    assert len(d1["cells"]) == 25

    # Strict chronological IS vs OOS split (zero overlap)
    is_end = d1["in_sample"]["date_range"].split("..")[1]
    oos_start = d1["out_of_sample"]["date_range"].split("..")[0]
    assert is_end < oos_start
    assert d1["in_sample"]["bars_count"] + d1["out_of_sample"]["bars_count"] == d1["bars_evaluated"]

    # Honest plateau_pass_ratio check
    pos_cells = sum(1 for c in d1["cells"] if c["oos_positive"])
    assert pos_cells == d1["oos_positive_cells"]
    assert abs(d1["plateau_pass_ratio"] - round(pos_cells / 25.0, 4)) <= 1e-6

    # Deterministic repeatability
    r2 = client.post("/api/v2/strategies/plateau", json=payload)
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["cells"] == d1["cells"]
    assert d2["in_sample"] == d1["in_sample"]
    assert d2["out_of_sample"] == d1["out_of_sample"]


def test_plateau_enforces_hard_25_cell_cap_and_supports_rsi_grid(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    store = _make_isolated_env(tmp_path, monkeypatch)
    bars = _generate_wave_bars(n_bars=150, base_price=95.0)
    store.commit_snapshot(symbol="AAPL", raw_bars=bars, interval="1d", source_id="yahoo_v8", adjustment="raw")

    client = _make_client()

    # >25 cells MUST be rejected with 422 PLATEAU_GRID_CAP_EXCEEDED
    r_big = client.post(
        "/api/v2/strategies/plateau",
        json={
            "symbol": "AAPL",
            "strategy_id": "A1_TSMOM_EMA_ADX",
            "x_param": "ema_period",
            "x_values": [6, 8, 10, 12, 14, 16],
            "y_param": "adx_threshold",
            "y_values": [12, 16, 20, 24, 28],
        },
    )
    assert r_big.status_code == 422
    assert r_big.json()["detail"]["code"] == "PLATEAU_GRID_CAP_EXCEEDED"

    # Custom 3x4 (12-cell) RSI x ATR Stop grid succeeds with exact n_trials_increment=12
    r_rsi = client.post(
        "/api/v2/strategies/plateau",
        json={
            "symbol": "AAPL",
            "strategy_id": "C1_RSI_ZSCORE_MR",
            "x_param": "rsi_low",
            "x_values": [30, 35, 40],
            "y_param": "atr_stop_mult",
            "y_values": [1.5, 2.0, 2.5, 3.0],
        },
    )
    assert r_rsi.status_code == 200, r_rsi.text
    d_rsi = r_rsi.json()
    assert d_rsi["total_cells"] == 12
    assert d_rsi["n_trials_increment"] == 12
    assert d_rsi["x_param"] == "rsi_low"
    assert d_rsi["y_param"] == "atr_stop_mult"


# =============================================================================
# 3. A09 Opportunity Center & Dual-Track Scorecard (`GET /api/v2/strategies/signals/a09`)
# =============================================================================


def test_a09_opportunities_returns_atr_proximity_plans_and_hides_win_rate_under_10_samples(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    store = _make_isolated_env(tmp_path, monkeypatch)
    store.commit_snapshot(symbol="NVDA", raw_bars=_generate_wave_bars(n_bars=120, base_price=140.0, drift=0.0025), interval="1d", source_id="yahoo_v8", adjustment="raw")
    store.commit_snapshot(symbol="MSFT", raw_bars=_generate_wave_bars(n_bars=120, base_price=410.0, drift=0.0012), interval="1d", source_id="yahoo_v8", adjustment="raw")

    # Emit one persisted A09 event and retire its snapshot so EXPIRED shows up honestly
    hub = A09SignalHub(engine=database.engine)
    hub.emit_signal(
        consumer_id="a09_center",
        strategy_id="B1_SWING_3_5D_ATR",
        snapshot_id="snap_retired_demo_001",
        symbol="QQQ",
        timeframe="1d",
        bar_close_utc="2026-12-10T21:00:00Z",
        transition_type="ENTRY_TRIGGERED",
        channel="RESEARCH_OBSERVE",
        lifecycle_stage="RESEARCH_DRAFT",
        opportunity_status="TRIGGERED",
        proximity={"state": "TRIGGERED", "signed_gap": 1.25, "atr_distance": 0.0, "unit_basis": "ATR_14"},
        payload={"entry_price": 510.0, "stop_loss_price": 498.0, "take_profit_price": 540.0},
    )
    hub.apply_mortality_cascade(
        strategy_id="B1_SWING_3_5D_ATR",
        snapshot_id="snap_retired_demo_001",
        reason_codes=["M2_CUSUM_DRIFT"],
        obituary_summary="OOS drift retired in test",
        n_trials_before=14,
    )

    # Seed only 5 matured v1 legacy scorecard rows (< 10 threshold -> win_rate_pct MUST be None!)
    session = database.SessionLocal()
    try:
        for i in range(5):
            session.add(
                DirectionScorecardEntry(
                    judgment_id=f"leg_{i}",
                    symbol="NVDA",
                    market="US",
                    timeframe="1d",
                    direction="UP",
                    anchor_price=100.0 + i,
                    rule_version="v1.0",
                    snapshot_sha256="a" * 64,
                    published_at_utc="2026-01-01T21:00:00Z",
                    replay_cutoff_utc="2026-01-01T21:00:00Z",
                    eval_horizon_bars=12,
                    eval_status="MATURED",
                    completed_bars_count=12,
                    signed_return_pct=2.5 if i % 2 == 0 else -1.0,
                    hit=(i % 2 == 0),
                    created_at_utc="2026-01-01T21:00:00Z",
                )
            )
        session.commit()
    finally:
        session.close()

    client = _make_client()
    resp = client.get("/api/v2/strategies/signals/a09")
    assert resp.status_code == 200, resp.text
    body = resp.json()

    assert set(body["scanned_symbols"]) >= {"NVDA", "MSFT"}
    assert body["total_count"] >= 3
    assert body["stage_counts"]["EXPIRED"] >= 1

    # Verify deterministic ATR proximity & realistic Entry / SL / TP plans
    scanned_items = [it for it in body["opportunities"] if it["source"] == "LIVE_CAUSAL_SCAN"]
    assert len(scanned_items) >= 2
    for item in scanned_items:
        assert item["atr_distance"] is not None and item["atr_distance"] >= 0.0
        assert item["entry_price"] is not None and item["entry_price"] > 0.0
        assert item["stop_loss_price"] is not None and item["stop_loss_price"] < item["entry_price"]
        assert item["take_profit_price"] is not None and item["take_profit_price"] > item["entry_price"]
        assert item["risk_reward_ratio"] is not None and item["risk_reward_ratio"] > 0.0

    # Dual-track scorecard: strictly hides win_rate_pct when sample_count < 10
    sc = body["scorecard"]
    assert sc["min_sample_threshold"] == 10
    assert sc["v2_multi_h"]["sample_count"] < 10
    assert sc["v2_multi_h"]["sample_sufficient"] is False
    assert sc["v2_multi_h"]["win_rate_pct"] is None

    assert sc["v1_legacy_12bar"]["read_only"] is True
    assert sc["v1_legacy_12bar"]["sample_count"] == 5
    assert sc["v1_legacy_12bar"]["sample_sufficient"] is False
    assert sc["v1_legacy_12bar"]["win_rate_pct"] is None

    # Stage filter works cleanly
    r_exp = client.get("/api/v2/strategies/signals/a09?stage=EXPIRED")
    assert r_exp.status_code == 200
    exp_body = r_exp.json()
    assert exp_body["total_count"] >= 1
    assert all(it["stage"] == "EXPIRED" for it in exp_body["opportunities"])
    assert exp_body["opportunities"][0]["expiry_reason"] == "STRATEGY_RETIRED"

    # Once v1_legacy_12bar reaches >= 10 matured directional samples, win_rate_pct unlocks honestly
    session2 = database.SessionLocal()
    try:
        for i in range(5, 10):
            session2.add(
                DirectionScorecardEntry(
                    judgment_id=f"leg_{i}",
                    symbol="MSFT",
                    market="US",
                    timeframe="1d",
                    direction="UP",
                    anchor_price=400.0 + i,
                    rule_version="v1.0",
                    snapshot_sha256="b" * 64,
                    published_at_utc="2026-01-02T21:00:00Z",
                    replay_cutoff_utc="2026-01-02T21:00:00Z",
                    eval_horizon_bars=12,
                    eval_status="MATURED",
                    completed_bars_count=12,
                    signed_return_pct=3.0,
                    hit=True,
                    created_at_utc="2026-01-02T21:00:00Z",
                )
            )
        session2.commit()
    finally:
        session2.close()

    r_after = client.get("/api/v2/strategies/signals/a09")
    assert r_after.status_code == 200
    v1_track = r_after.json()["scorecard"]["v1_legacy_12bar"]
    assert v1_track["sample_count"] == 10
    assert v1_track["sample_sufficient"] is True
    assert v1_track["win_rate_pct"] == 80.0
