"""QuantPilot AI 2.0 — Test Suite for Real 12-Stage Scientific Verification API
(`POST /api/v2/strategies/verify-12stage`, `GET /api/v2/strategies/verify-12stage/latest`)
and Live DB Hydration into `GET /api/v2/strategies/comparison-registry`.
"""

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
from storage.local_market_store import LocalMarketStore
from strategy_lab import registry as strategy_registry
from strategy_lab import verifier as strategy_verifier


def _make_synthetic_us_bars(symbol: str, *, n: int = 360, seed_offset: int = 0) -> List[Dict[str, Any]]:
    """Build deterministic realistic trending/oscillating OHLCV bars for fast offline 12-stage tests."""
    bars: List[Dict[str, Any]] = []
    cur_date = date(2024, 1, 2)
    px = 100.0 + seed_offset * 12.0
    i = 0
    while len(bars) < n:
        if cur_date.weekday() < 5:
            # Smooth upward drift + cyclical swing so momentum / VWAP / trend entries trigger cleanly
            cyc = 0.011 * math.sin((i + seed_offset * 5) / 14.0) + 0.005 * math.cos((i + seed_offset * 3) / 7.0)
            drift = 0.0014 + (0.0003 if (i % 50) < 35 else -0.0005)
            o_px = px
            c_px = max(5.0, o_px * (1.0 + drift + cyc))
            h_px = max(o_px, c_px) * 1.009
            l_px = min(o_px, c_px) * 0.991
            vol = 4_500_000.0 + ((i + seed_offset) % 11) * 450_000.0
            ds = cur_date.isoformat()
            bars.append(
                {
                    "date": ds,
                    "open": round(o_px, 4),
                    "high": round(h_px, 4),
                    "low": round(l_px, 4),
                    "close": round(c_px, 4),
                    "volume": vol,
                    "adj_close": round(c_px, 4),
                    "closed": True,
                    "bar_start_utc": f"{ds}T14:30:00Z",
                    "bar_end_utc": f"{ds}T21:00:00Z",
                    "available_at_utc": f"{ds}T21:00:00Z",
                }
            )
            px = c_px
            i += 1
        cur_date += timedelta(days=1)
    return bars


@pytest.fixture()
def isolated_v2_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Provide an isolated SQLite DB + LocalMarketStore hydrated with 5 synthetic US symbols."""
    db_path = tmp_path / "test_12stage.db"
    test_engine = create_engine(f"sqlite:///{db_path}", connect_args={"check_same_thread": False})
    TestSession = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)

    monkeypatch.setattr(database, "engine", test_engine)
    monkeypatch.setattr(database, "SessionLocal", TestSession)
    monkeypatch.setattr(strategy_registry, "SessionLocal", TestSession)
    monkeypatch.setattr(strategy_verifier, "SessionLocal", TestSession)
    monkeypatch.setenv("QUANTPILOT_USER_DATA_DIR", str(tmp_path))

    database.Base.metadata.create_all(bind=test_engine)
    database.ensure_strategy_tables()
    database.ensure_shadow_tables()

    store = LocalMarketStore()
    monkeypatch.setattr(v2_strategy, "local_market_store", store)

    symbols = ["SPY", "QQQ", "NVDA", "AAPL", "MSFT"]
    for idx, sym in enumerate(symbols):
        bars = _make_synthetic_us_bars(sym, n=360, seed_offset=idx)
        store.commit_snapshot(
            symbol=sym,
            raw_bars=bars,
            interval="1d",
            source_id="USER_IMPORTED",
            adjustment="raw",
        )

    app = FastAPI()
    app.include_router(v2_strategy.router)
    client = TestClient(app)
    yield client, symbols
    test_engine.dispose()


def test_verify_12stage_universe_preview_does_not_persist_or_contaminate(isolated_v2_env):
    client, symbols = isolated_v2_env

    resp = client.post(
        "/api/v2/strategies/verify-12stage",
        json={
            "strategy_id": "F1_VWAP_CMF_PROXY",
            "mode": "universe",
            "symbols": symbols,
            "interval": "1d",
            "persist": False,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()

    assert data["mode"] == "universe"
    assert data["persisted"] is False
    assert data["report_id"] is None
    assert data["strategy_id"] == "F1_VWAP_CMF_PROXY"
    assert data["db_strategy_id"] == "price_volume_resonance"
    assert data["execution_model_version"] == EXECUTION_MODEL_VERSION
    assert len(data["dataset_sha256"]) == 64
    assert len(data["indicator_manifest_hash"]) == 64
    assert data["symbols_evaluated"] == sorted(symbols)
    assert len(data["stages"]) == 12
    assert len(data["symbol_breakdown"]) == len(symbols)

    # S1 data quality & S2 zero-lookahead must strictly pass on clean causal strategy
    assert data["stages"][0]["status"] == "PASS"
    assert data["stages"][1]["status"] == "PASS"
    assert data["stages"][1]["metrics"]["lookahead_flips"] == 0

    # S11 forward shadow & S12 live admission remain strictly PENDING (never bypassed)
    assert data["stages"][10]["status"] == "PENDING"
    assert data["stages"][11]["status"] == "PENDING"
    assert data["stages"][11]["metrics"]["live_execution_locked_off"] is True

    # S9 Monte Carlo populates numeric P95 max drawdown when trades exist
    assert data["total_trades_n"] > 0
    assert data["mc_p95_max_dd_pct"] is not None

    # Preview must NOT create a persisted latest report
    latest = client.get("/api/v2/strategies/verify-12stage/latest?strategy_id=F1_VWAP_CMF_PROXY")
    assert latest.status_code == 200
    assert latest.json()["found"] is False
    assert latest.json()["report"] is None


def test_verify_12stage_persist_hydrates_registry_and_enforces_one_shot_holdout_lock(isolated_v2_env):
    client, symbols = isolated_v2_env

    # 1. Official sealed holdout persist run
    r1 = client.post(
        "/api/v2/strategies/verify-12stage",
        json={
            "strategy_id": "A1_TSMOM_EMA_ADX",
            "mode": "universe",
            "symbols": symbols,
            "interval": "1d",
            "persist": True,
        },
    )
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["persisted"] is True
    assert isinstance(d1["report_id"], int) and d1["report_id"] > 0
    assert d1["stages"][3]["metrics"]["holdout_contaminated"] is False
    assert d1["stages"][3]["metrics"]["holdout_eval_count"] == 1

    # 2. Latest endpoint returns the exact persisted report
    latest = client.get("/api/v2/strategies/verify-12stage/latest?strategy_id=A1_TSMOM_EMA_ADX")
    assert latest.status_code == 200, latest.text
    ld = latest.json()
    assert ld["found"] is True
    assert ld["report"]["report_id"] == d1["report_id"]
    assert len(ld["report"]["stages"]) == 12

    # 3. Comparison registry upgrades A1 to LIVE_12STAGE_DB while keeping validated_count == 0
    reg = client.get("/api/v2/strategies/comparison-registry")
    assert reg.status_code == 200, reg.text
    reg_data = reg.json()
    assert reg_data["validated_count"] == 0
    assert reg_data["validated_label"] == "0/6 Validated"
    a1 = next(s for s in reg_data["strategies"] if s["strategy_id"] == "A1_TSMOM_EMA_ADX")
    assert a1["evidence_source"] == "LIVE_12STAGE_DB"
    assert a1["latest_12stage_passed_count"] == d1["passed_stages_count"]
    assert a1["oos"]["validated"] is False
    assert a1["forward_paper"]["retention_verdict"] != "RETAIN"

    # 4. Second sealed persist run on the SAME version & universe MUST trip one-shot holdout lock!
    r2 = client.post(
        "/api/v2/strategies/verify-12stage",
        json={
            "strategy_id": "A1_TSMOM_EMA_ADX",
            "mode": "universe",
            "symbols": symbols,
            "interval": "1d",
            "persist": True,
        },
    )
    assert r2.status_code == 200, r2.text
    d2 = r2.json()
    assert d2["overall_status"] == "HOLDOUT_CONTAMINATED"
    assert d2["recommendation"] == "RETIRE"
    assert d2["stages"][3]["status"] == "FAIL"
    assert d2["stages"][3]["metrics"]["holdout_contaminated"] is True
    assert "STAGE_4_HOLDOUT_CONTAMINATED" in d2["failure_reasons"]


def test_verify_12stage_single_symbol_and_validation_errors(isolated_v2_env):
    client, _ = isolated_v2_env

    # Single-symbol mode works end-to-end via canonical run_12_stage_validation
    r_one = client.post(
        "/api/v2/strategies/verify-12stage",
        json={
            "strategy_id": "F1_VWAP_CMF_PROXY",
            "mode": "single_symbol",
            "symbol": "SPY",
            "interval": "1d",
        },
    )
    assert r_one.status_code == 200, r_one.text
    d_one = r_one.json()
    assert d_one["mode"] == "single_symbol"
    assert d_one["symbol_or_universe"] == "SPY"
    assert len(d_one["stages"]) == 12
    assert d_one["stages"][0]["status"] == "PASS"
    assert d_one["stages"][1]["status"] == "PASS"

    # Unknown strategy returns HTTP 422
    r_bad = client.post(
        "/api/v2/strategies/verify-12stage",
        json={"strategy_id": "NON_EXISTENT_STRAT", "mode": "universe"},
    )
    assert r_bad.status_code == 422
    assert r_bad.json()["detail"]["code"] == "UNKNOWN_CANONICAL_STRATEGY"

    # Too few symbols in universe mode returns HTTP 422
    r_few = client.post(
        "/api/v2/strategies/verify-12stage",
        json={"strategy_id": "F1_VWAP_CMF_PROXY", "mode": "universe", "symbols": ["SPY", "QQQ"]},
    )
    assert r_few.status_code == 422
    assert r_few.json()["detail"]["code"] == "INSUFFICIENT_UNIVERSE_PARQUET_DATA"
