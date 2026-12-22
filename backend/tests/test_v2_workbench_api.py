"""Comprehensive tests for QuantPilot AI 2.0 Workbench, Search, Market Discovery, Data Manager & Jobs APIs.

Runs 100% offline against an isolated temporary LocalMarketStore and temporary SQLite WAL database.
Verifies:
  - Every `/api/v2/...` endpoint contract & status code
  - Objective causal Trend x Volatility Regime + quant_core.indicators parity + warmup null honesty
  - Zero subjective 3D/6D blended score fields across all responses
  - All 9 canonical frontier themes tagged `is_discovery_only=True`
  - Strict per-book ledger isolation (`live_execution_locked_off=True`, `cross_book_sum_forbidden=True`)
  - Real Polars Parquet storage inventory + missing-day gap detection + SQLite WAL inspection
  - Tier 0 active & Tier 1 pre-wired contracts (`US SIP`, `OPRA`, `Nasdaq ITCH L2`, `PREWIRED_NOT_PURCHASED`, `$0/月`)
  - Backfill queueing (including `offline_mode=True` -> `QUEUED_OFFLINE_WAITING_NETWORK`), job listing & cancellation
  - Static AST hygiene (zero lint-suppression pragmas, 0 network egress imports, 0 inline indicator math)
"""

from __future__ import annotations

import ast
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Sequence, Tuple

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pandas as pd
from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import sessionmaker

from api.v2_workbench import router as v2_workbench_router
from models.engine_models import EngineFormalSignal, EngineStrategyVersion
from models.local_job import LocalResearchJob
from models.market_manifest import ParquetSnapshotManifest
from models.signal import TradePlan
from models.strategy_registry import StrategyExperiment, StrategyVersion
from models.trading import AccountSnapshot, BrokerAccount
from quant_core import indicators as qind
from services.v2_workbench_service import (
    V2WorkbenchService,
    get_v2_workbench_service,
)
from storage.local_market_store import LocalMarketStore

BACKEND_ROOT = Path(__file__).resolve().parents[1]

CANONICAL_9_THEME_SLUGS = {
    "ai_datacenter",
    "semi_equipment",
    "memory_hbm",
    "optical_interconnect",
    "liquid_cooling_power",
    "nuclear_grid",
    "robotics_embodied",
    "drones_autonomous",
    "commercial_space",
}

FORBIDDEN_SUBJECTIVE_SCORE_KEYS = {
    "composite_score",
    "overall_score",
    "investment_score",
    "timing_score",
    "risk_score",
    "score_3d",
    "score_6d",
    "total_score",
    "rating_score",
}


def _collect_all_keys(obj: Any) -> set[str]:
    keys: set[str] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            keys.add(str(k))
            keys.update(_collect_all_keys(v))
    elif isinstance(obj, list):
        for item in obj:
            keys.update(_collect_all_keys(item))
    return keys


def _weekdays_between(start_d: date, count: int, skip_dates: set[date] | None = None) -> List[date]:
    out: List[date] = []
    cur = start_d
    skips = skip_dates or set()
    while len(out) < count:
        if cur.weekday() < 5 and cur not in skips:
            out.append(cur)
        cur += timedelta(days=1)
    return out


def _make_trend_bars(
    dates: Sequence[date],
    *,
    start_price: float = 100.0,
    daily_step: float = 0.8,
    amplitude: float = 1.2,
    base_volume: float = 2_000_000.0,
    last_day_boost_pct: float = 0.0,
    last_day_vol_mult: float = 1.0,
    append_unclosed_bar: bool = False,
) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for idx, d in enumerate(dates):
        wave = ((idx % 5) - 2) * 0.25 * amplitude
        base = max(5.0, start_price + idx * daily_step + wave)
        o = round(base, 4)
        c = round(base + daily_step * 0.65, 4)
        if idx == len(dates) - 1 and last_day_boost_pct != 0.0:
            prev_c = rows[-1]["close"] if rows else o
            c = round(prev_c * (1.0 + last_day_boost_pct / 100.0), 4)
            o = round(prev_c * 1.002, 4)
        h = round(max(o, c) + amplitude, 4)
        lo = round(max(0.5, min(o, c) - amplitude * 0.8), 4)
        vol = base_volume * (last_day_vol_mult if idx == len(dates) - 1 else (1.0 + (idx % 3) * 0.05))
        rows.append(
            {
                "date": d.isoformat(),
                "open": o,
                "high": h,
                "low": lo,
                "close": c,
                "volume": float(vol),
                "closed": True,
            }
        )
    if append_unclosed_bar and rows:
        next_d = dates[-1] + timedelta(days=1)
        while next_d.weekday() >= 5:
            next_d += timedelta(days=1)
        last_c = rows[-1]["close"]
        rows.append(
            {
                "date": next_d.isoformat(),
                "open": last_c,
                "high": round(last_c * 1.15, 4),
                "low": round(last_c * 0.99, 4),
                "close": round(last_c * 1.12, 4),
                "volume": base_volume * 4.0,
                "closed": False,
            }
        )
    return rows


def _create_isolated_env(tmp_path: Path) -> Tuple[TestClient, V2WorkbenchService, LocalMarketStore, Any, Any]:
    db_path = tmp_path / "v2_workbench_test.db"
    eng = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(eng, "connect")
    def _set_wal(dbapi_connection, _connection_record):
        cur = dbapi_connection.cursor()
        try:
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA synchronous=NORMAL")
        finally:
            cur.close()

    for tbl in (
        ParquetSnapshotManifest.__table__,
        LocalResearchJob.__table__,
        BrokerAccount.__table__,
        AccountSnapshot.__table__,
        StrategyVersion.__table__,
        StrategyExperiment.__table__,
        EngineStrategyVersion.__table__,
        EngineFormalSignal.__table__,
        TradePlan.__table__,
    ):
        tbl.create(bind=eng, checkfirst=True)

    # Also create optional v2 investment_hypotheses table to verify hypothesis search & alerts
    with eng.begin() as conn:
        conn.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS investment_hypotheses (
                    hypothesis_id TEXT PRIMARY KEY,
                    instrument_id TEXT NOT NULL,
                    symbol TEXT NOT NULL,
                    book_type TEXT NOT NULL,
                    thesis_markdown TEXT NOT NULL,
                    invalidation_rules_json TEXT NOT NULL,
                    evidence_refs_json TEXT NOT NULL,
                    frozen_judgment_hash TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    expires_at_utc TEXT
                )
                """
            )
        )

    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=eng)
    store = LocalMarketStore(explicit_root=tmp_path / "market_parquet")
    store._open_session = staticmethod(lambda: session_factory())  # type: ignore[method-assign]

    svc = V2WorkbenchService(
        market_store=store,
        session_factory=session_factory,
        engine=eng,
    )
    app = FastAPI()
    app.include_router(v2_workbench_router)
    app.dependency_overrides[get_v2_workbench_service] = lambda: svc
    client = TestClient(app)
    return client, svc, store, eng, session_factory


def _seed_realistic_dataset(store: LocalMarketStore, session_factory: Any) -> Dict[str, List[Dict[str, Any]]]:
    base_dates = _weekdays_between(date(2025, 10, 1), 65)
    spy_bars = _make_trend_bars(base_dates, start_price=550.0, daily_step=0.65, amplitude=2.2)
    qqq_bars = _make_trend_bars(base_dates, start_price=480.0, daily_step=0.85, amplitude=2.6)
    nvda_bars = _make_trend_bars(
        base_dates,
        start_price=110.0,
        daily_step=0.75,
        amplitude=1.5,
        last_day_boost_pct=4.8,
        last_day_vol_mult=2.4,
        append_unclosed_bar=True,
    )
    avgo_bars = _make_trend_bars(base_dates, start_price=160.0, daily_step=0.55, amplitude=1.4)
    anet_bars = _make_trend_bars(base_dates, start_price=95.0, daily_step=0.45, amplitude=1.1)
    hk_bars = _make_trend_bars(base_dates, start_price=360.0, daily_step=0.5, amplitude=2.0)
    btc_dates = [date(2025, 11, 1) + timedelta(days=i) for i in range(65)]
    btc_bars = _make_trend_bars(btc_dates, start_price=82000.0, daily_step=180.0, amplitude=750.0)
    # Short warmup-only series (only 5 bars -> RSI14/ATR%/volume_ratio MUST be None)
    short_bars = _make_trend_bars(base_dates[-5:], start_price=210.0, daily_step=0.5, amplitude=1.0)
    # Deliberate missing-day gap series for Data Manager gap inspection
    gap_dates = [
        date(2026, 1, 5),
        date(2026, 1, 6),
        date(2026, 1, 7),
        # Skip Thu 2026-01-08 & Fri 2026-01-09 (2 missing US trading days)
        date(2026, 1, 12),
        date(2026, 1, 13),
    ]
    tsm_gap_bars = _make_trend_bars(gap_dates, start_price=185.0, daily_step=0.6, amplitude=1.2)

    commits = {
        "SPY": spy_bars,
        "QQQ": qqq_bars,
        "NVDA": nvda_bars,
        "AVGO": avgo_bars,
        "ANET": anet_bars,
        "0700.HK": hk_bars,
        "BTC-USDT": btc_bars,
        "AAPL": short_bars,
        "TSM": tsm_gap_bars,
    }
    for sym, bars in commits.items():
        store.commit_snapshot(
            symbol=sym,
            raw_bars=bars,
            interval="1d",
            source_id="yfinance",
            adjustment="raw",
            fetched_at_utc="2026-01-14T00:00:00Z",
        )

    db = session_factory()
    try:
        # Three isolated books: local_paper, manual_imported, broker_readonly
        acct_paper = BrokerAccount(
            name="Local Paper Book",
            broker="local_paper",
            environment="PAPER",
            access_mode="TRADE_ENABLED",
            status="ACTIVE",
        )
        acct_manual = BrokerAccount(
            name="Manual CSV Book",
            broker="manual_imported",
            environment="MANUAL",
            access_mode="MANUAL_LEDGER",
            status="ACTIVE",
        )
        acct_ibkr = BrokerAccount(
            name="IBKR Read-Only",
            broker="ibkr",
            environment="LIVE",
            access_mode="READ_ONLY",
            status="ACTIVE",
        )
        db.add_all([acct_paper, acct_manual, acct_ibkr])
        db.flush()

        db.add_all(
            [
                AccountSnapshot(
                    account_id=acct_paper.id,
                    base_currency="USD",
                    total_equity=125000.0,
                    available_cash=45000.0,
                    holdings_value=80000.0,
                    unrealized_pnl=6400.0,
                ),
                AccountSnapshot(
                    account_id=acct_manual.id,
                    base_currency="USD",
                    total_equity=50000.0,
                    available_cash=20000.0,
                    holdings_value=30000.0,
                    unrealized_pnl=1200.0,
                ),
                AccountSnapshot(
                    account_id=acct_ibkr.id,
                    base_currency="USD",
                    total_equity=300000.0,
                    available_cash=100000.0,
                    holdings_value=200000.0,
                    unrealized_pnl=14500.0,
                ),
            ]
        )

        # Strategy registry rows for honest health counts
        db.add_all(
            [
                StrategyVersion(
                    strategy_id="A1_TSMOM_EMA_ADX_SWING",
                    strategy_name="Trend Swing v1",
                    version=1,
                    version_tag="A1_TSMOM_v1",
                    code_hash="abc123",
                    params_hash="p123",
                    lifecycle_state="VALIDATED",
                ),
                StrategyVersion(
                    strategy_id="C1_TREND_FILTERED_RSI_ZSCORE_MR",
                    strategy_name="RSI MR v1",
                    version=1,
                    version_tag="C1_MR_v1",
                    code_hash="def456",
                    params_hash="p456",
                    lifecycle_state="PAUSED_DRIFT",
                ),
            ]
        )
        db.add(
            StrategyExperiment(
                experiment_uid="exp_elim_001",
                strategy_id="B1_SWING_3_5D_ATR_MOMENTUM",
                experiment_type="WFO",
                symbol="NVDA",
                market="US",
                status="ELIMINATED",
            )
        )
        db.add(
            EngineStrategyVersion(
                version_tag="v2_engine_pass_1",
                name_zh="趋势跟踪验证版",
                kind="strategy_v2",
                code_hash="codehash1",
                source_code_snapshot="# snapshot",
                verdict="PASS",
                lifecycle_status="VALIDATED",
            )
        )

        # Active formal signal + breached trade plan -> P1 & P0 deltas
        db.add(
            EngineFormalSignal(
                signal_uid="sig_nvda_001",
                dedupe_key="dedupe_nvda_001",
                deployment_id=1,
                version_id=1,
                version_tag="v2_engine_pass_1",
                strategy_name_zh="趋势跟踪验证版",
                classification="FORMAL",
                symbol="NVDA",
                market="US",
                timeframe="1d",
                bar_date=base_dates[-1].isoformat(),
                valid_until_date=(base_dates[-1] + timedelta(days=3)).isoformat(),
                action="ENTRY",
                reference_price=float(nvda_bars[-2]["close"]),
                opportunity_status="ACTIVE",
                reason_zh="EMA20 > EMA50 且 ADX14 突破阈值",
            )
        )
        # NVDA closed price is around ~165+; set stop_loss higher to trigger P0 stop breach
        db.add(
            TradePlan(
                symbol="AVGO",
                side="BUY",
                entry_price=220.0,
                stop_loss=210.0,
                target_1=260.0,
                risk_reward_ratio=4.0,
                thesis="AI ASIC demand expansion",
                invalidation_condition="Close below 210",
                status="PENDING",
            )
        )
        db.execute(
            text(
                """
                INSERT INTO investment_hypotheses (
                    hypothesis_id, instrument_id, symbol, book_type,
                    thesis_markdown, invalidation_rules_json, evidence_refs_json,
                    frozen_judgment_hash, status, created_at_utc, expires_at_utc
                ) VALUES (
                    'hyp_anet_800g', 'US:NYSE:ANET', 'ANET', 'RESEARCH_ONLY',
                    '800G Ethernet optical switch cycle supports gross margin expansion',
                    '[]', '[]', 'sha256_demo_hash', 'WARNING', '2026-01-10T00:00:00Z', '2026-02-10T00:00:00Z'
                )
                """
            )
        )
        db.commit()
    finally:
        db.close()

    return commits


# ---------------------------------------------------------------------------
# 1. GET /api/v2/today/brief
# ---------------------------------------------------------------------------


def test_today_brief_empty_store_is_honest_and_unavailable(tmp_path: Path) -> None:
    client, _svc, _store, _eng, _sf = _create_isolated_env(tmp_path)
    resp = client.get("/api/v2/today/brief")
    assert resp.status_code == 200
    data = resp.json()

    assert data["offline_ready"] is True
    assert data["market_regime"]["code"] == "UNAVAILABLE"
    assert data["market_regime"]["trend"] == "UNAVAILABLE"
    assert data["market_regime"]["volatility"] == "UNAVAILABLE"
    assert data["deltas"] == []

    macro_by_key = {item["key"]: item for item in data["macro_pulse"]}
    assert set(macro_by_key.keys()) == {"SPY", "QQQ", "VIX", "US10Y"}
    for item in macro_by_key.values():
        assert item["value"] is None
        assert item["change_pct"] is None
        assert item["sparkline"] == []
        assert item["status"] == "UNAVAILABLE_LOCAL"
        assert item["is_live"] is False

    ledger = data["ledger_summary"]
    assert ledger["live_execution_locked_off"] is True
    assert ledger["cross_book_sum_forbidden"] is True
    assert "combined_total_equity" not in ledger
    assert ledger["local_paper"]["status"] == "EMPTY"
    assert ledger["manual_imported"]["status"] == "EMPTY"
    assert ledger["broker_readonly"]["status"] == "EMPTY"

    health = data["strategy_health"]
    assert health["total_families"] == 6
    assert health["validated_count"] == 0
    assert health["eliminated_count"] == 0
    assert health["revoked_count"] == 0
    assert health["active_local_jobs"] == 0

    assert not (_collect_all_keys(data) & FORBIDDEN_SUBJECTIVE_SCORE_KEYS)


def test_today_brief_with_seeded_bars_and_db_records(tmp_path: Path) -> None:
    client, _svc, store, _eng, sf = _create_isolated_env(tmp_path)
    _seed_realistic_dataset(store, sf)

    resp = client.get("/api/v2/today/brief")
    assert resp.status_code == 200
    data = resp.json()

    assert data["offline_ready"] is True
    regime = data["market_regime"]
    assert regime["benchmark_symbol"] == "SPY"
    assert regime["trend"] == "UPTREND"
    assert regime["code"].startswith("UPTREND_")
    assert regime["bars_used"] == 65
    assert regime["evidence"]["ema20"] is not None
    assert regime["evidence"]["ema50"] is not None
    assert regime["evidence"]["rsi14"] is not None

    macro = {m["key"]: m for m in data["macro_pulse"]}
    assert macro["SPY"]["status"] == "OK"
    assert macro["SPY"]["value"] is not None
    assert len(macro["SPY"]["sparkline"]) == 16
    assert macro["SPY"]["is_live"] is False
    assert macro["QQQ"]["status"] == "OK"
    assert len(macro["QQQ"]["sparkline"]) == 16
    # VIX and US10Y were not cached locally -> explicit null & UNAVAILABLE_LOCAL
    assert macro["VIX"]["value"] is None
    assert macro["VIX"]["sparkline"] == []
    assert macro["VIX"]["status"] == "UNAVAILABLE_LOCAL"
    assert macro["US10Y"]["value"] is None
    assert macro["US10Y"]["status"] == "UNAVAILABLE_LOCAL"

    # Deltas are prioritized P0 before P1 and contain real events
    deltas = data["deltas"]
    assert len(deltas) >= 3
    priorities = [d["priority"] for d in deltas]
    assert priorities[0] == "P0"
    p_rank = {"P0": 0, "P1": 1, "P2": 2}
    assert [p_rank[p] for p in priorities] == sorted(p_rank[p] for p in priorities)
    categories = {d["category"] for d in deltas}
    assert "PLAN_INVALIDATION" in categories
    assert "FORMAL_SIGNAL" in categories
    assert "HYPOTHESIS_ALERT" in categories
    for d in deltas:
        assert d["read"] is False
        assert d["target_workspace"].startswith("/")

    # Strict per-book ledger isolation (125k, 50k, 300k kept strictly separate)
    ledger = data["ledger_summary"]
    assert ledger["live_execution_locked_off"] is True
    assert ledger["cross_book_sum_forbidden"] is True
    assert ledger["local_paper"]["total_equity"] == 125000.0
    assert ledger["manual_imported"]["total_equity"] == 50000.0
    assert ledger["broker_readonly"]["total_equity"] == 300000.0
    assert 475000.0 not in {
        ledger["local_paper"]["total_equity"],
        ledger["manual_imported"]["total_equity"],
        ledger["broker_readonly"]["total_equity"],
    }

    # Honest strategy health counts
    health = data["strategy_health"]
    assert health["total_families"] == 6
    assert health["validated_count"] == 2
    assert health["eliminated_count"] == 1
    assert health["revoked_count"] == 1

    assert not (_collect_all_keys(data) & FORBIDDEN_SUBJECTIVE_SCORE_KEYS)


# ---------------------------------------------------------------------------
# 2. GET /api/v2/search
# ---------------------------------------------------------------------------


def test_global_offline_search_covers_all_entities_and_latency(tmp_path: Path) -> None:
    client, _svc, store, _eng, sf = _create_isolated_env(tmp_path)
    _seed_realistic_dataset(store, sf)

    # Empty query returns all 9 canonical themes (all is_discovery_only=True) & 6 strategy families
    r_all = client.get("/api/v2/search?q=")
    assert r_all.status_code == 200
    d_all = r_all.json()
    assert d_all["offline_ready"] is True
    assert len(d_all["themes"]) == 9
    assert {t["slug"] for t in d_all["themes"]} == CANONICAL_9_THEME_SLUGS
    assert all(t["is_discovery_only"] is True for t in d_all["themes"])
    assert len(d_all["strategies"]) == 6
    assert len(d_all["commands"]) >= 8
    assert len(d_all["hypotheses"]) == 1

    # Targeted symbol search returns cached price/change from Parquet
    r_nvda = client.get("/api/v2/search?q=NVDA")
    assert r_nvda.status_code == 200
    d_nvda = r_nvda.json()
    assert d_nvda["symbols"][0]["symbol"] == "NVDA"
    assert d_nvda["symbols"][0]["in_local_store"] is True
    assert d_nvda["symbols"][0]["price"] is not None
    assert d_nvda["symbols"][0]["change_pct"] is not None
    assert any(t["slug"] == "ai_datacenter" and t["is_discovery_only"] is True for t in d_nvda["themes"])

    # Warm search latency check (<=15ms)
    r_warm = client.get("/api/v2/search?q=NVDA")
    assert r_warm.status_code == 200
    assert r_warm.json()["elapsed_ms"] <= 15.0

    # Hypothesis & command search
    r_hyp = client.get("/api/v2/search?q=800G")
    assert r_hyp.status_code == 200
    assert any(h["hypothesis_id"] == "hyp_anet_800g" for h in r_hyp.json()["hypotheses"])

    r_cmd = client.get("/api/v2/search?q=backup")
    assert r_cmd.status_code == 200
    assert any(c["command_id"] == "cmd_backup" for c in r_cmd.json()["commands"])

    assert not (_collect_all_keys(d_all) & FORBIDDEN_SUBJECTIVE_SCORE_KEYS)


# ---------------------------------------------------------------------------
# 3. GET /api/v2/market/discovery
# ---------------------------------------------------------------------------


def test_market_discovery_indicators_parity_warmup_and_filters(tmp_path: Path) -> None:
    client, _svc, store, _eng, sf = _create_isolated_env(tmp_path)
    commits = _seed_realistic_dataset(store, sf)

    resp = client.get("/api/v2/market/discovery")
    assert resp.status_code == 200
    data = resp.json()

    assert data["offline_ready"] is True
    assert len(data["frontier_themes"]) == 9
    assert {t["slug"] for t in data["frontier_themes"]} == CANONICAL_9_THEME_SLUGS
    assert all(t["is_discovery_only"] is True for t in data["frontier_themes"])
    assert len(data["sectors"]) >= 3

    by_sym = {row["symbol"]: row for row in data["instruments"]}
    assert "NVDA" in by_sym
    nvda = by_sym["NVDA"]

    # Verify unclosed bar on NVDA was excluded and Wilder RSI14/ATR% match quant_core.indicators exactly!
    closed_nvda = [b for b in commits["NVDA"] if b["closed"] is True]
    df_nvda = pd.DataFrame(closed_nvda)
    expected_price = round(float(df_nvda["close"].iloc[-1]), 4)
    expected_rsi14 = round(float(qind.rsi(df_nvda["close"], 14).iloc[-1]), 2)
    expected_atr14 = float(qind.atr(df_nvda, 14).iloc[-1])
    expected_atr_pct = round((expected_atr14 / expected_price) * 100.0, 2)

    assert nvda["bars_count"] == 65  # unclosed 66th bar strictly excluded
    assert nvda["price"] == expected_price
    assert nvda["rsi14"] == expected_rsi14
    assert nvda["atr_pct"] == expected_atr_pct
    assert nvda["volume_ratio"] is not None and nvda["volume_ratio"] > 1.5
    assert nvda["regime"]["trend"] == "UPTREND"
    assert len(nvda["sparkline"]) == 16
    assert len(nvda["strategy_signals"]) >= 1

    # Warmup honesty: AAPL only has 5 closed bars -> RSI14, ATR%, volume_ratio MUST be None!
    aapl = by_sym["AAPL"]
    assert aapl["bars_count"] == 5
    assert aapl["price"] is not None
    assert aapl["change_pct"] is not None
    assert aapl["rsi14"] is None
    assert aapl["atr_pct"] is None
    assert aapl["volume_ratio"] is None
    assert aapl["regime"]["code"] == "UNAVAILABLE"

    # Market filter: HK
    r_hk = client.get("/api/v2/market/discovery?market=HK")
    assert r_hk.status_code == 200
    hk_rows = r_hk.json()["instruments"]
    assert len(hk_rows) >= 1
    assert all(row["market"] == "HK" for row in hk_rows)
    assert any(row["symbol"] == "0700.HK" and row["price"] is not None for row in hk_rows)

    # Theme filter: optical_interconnect
    r_opt = client.get("/api/v2/market/discovery?theme=optical_interconnect")
    assert r_opt.status_code == 200
    opt_rows = r_opt.json()["instruments"]
    assert len(opt_rows) >= 5
    assert all("optical_interconnect" in row["themes"] for row in opt_rows)
    assert any(row["symbol"] == "ANET" and row["price"] is not None for row in opt_rows)

    # Zero subjective 3D/6D score keys anywhere
    assert not (_collect_all_keys(data) & FORBIDDEN_SUBJECTIVE_SCORE_KEYS)


# ---------------------------------------------------------------------------
# 4. GET /api/v2/data-manager/overview
# ---------------------------------------------------------------------------


def test_data_manager_overview_returns_while_storage_is_blocked(tmp_path, monkeypatch):
    import threading

    client, svc, store, _eng, _sf = _create_isolated_env(tmp_path)
    entered, release = threading.Event(), threading.Event()
    workers = []
    url = "/api/v2/data-manager/overview"

    def scan():
        workers.append(threading.current_thread())
        entered.set()
        assert release.wait(5)
        return {"total_rows": 321}

    monkeypatch.setattr(store, "get_storage_inventory", scan)
    try:
        first = client.get(url).json()
        assert entered.wait(3) and first["computing"] and not first["offline_ready"]
        assert first["parquet_storage"] is None and first["sqlite_storage"] is None
        assert first["last_success_at"] is None and first["tier0_active"]
        assert client.get(url).json()["computing"] and len(workers) == 1
    finally:
        release.set()
        workers[0].join(timeout=3)
    fresh = client.get(url).json()
    assert fresh["parquet_storage"]["total_rows"] == 321 and fresh["last_success_at"]
    assert fresh["sqlite_storage"]["integrity_status"] == "OK" and not fresh["computing"]
    assert len(workers) == 1

    monkeypatch.setattr(store, "get_storage_inventory", lambda: {"scan_errors": 1})
    svc.storage_cache.invalidate()
    assert svc.storage_cache.refresh_sync().last_error
    stale = client.get(url).json()
    assert stale["parquet_storage"] == fresh["parquet_storage"]
    assert stale["last_success_at"] == fresh["last_success_at"]
    assert stale["last_error"] and "RuntimeError" not in stale["last_error"]


def test_data_manager_overview_real_inventory_sqlite_wal_and_tier1_contracts(tmp_path: Path) -> None:
    client, _svc, store, _eng, sf = _create_isolated_env(tmp_path)
    _seed_realistic_dataset(store, sf)
    assert _svc.storage_cache.refresh_sync().last_error is None

    resp = client.get("/api/v2/data-manager/overview")
    assert resp.status_code == 200
    data = resp.json()

    assert data["offline_ready"] is True

    # Real Parquet storage inventory from LocalMarketStore.get_storage_inventory()
    pq_info = data["parquet_storage"]
    assert pq_info["engine"] == "polars"
    assert pq_info["total_files"] >= 9
    assert pq_info["total_symbols"] == 9
    assert pq_info["total_rows"] > 400
    assert pq_info["total_bytes"] > 0
    assert pq_info["missing_day_gap_count"] >= 1

    parts_by_mkt = {(p["market"], p["timeframe"]): p for p in pq_info["partitions"]}
    assert ("US", "1d") in parts_by_mkt
    assert ("HK", "1d") in parts_by_mkt
    assert ("CRYPTO", "1d") in parts_by_mkt

    us_part = parts_by_mkt[("US", "1d")]
    assert us_part["files"] >= 7
    assert us_part["rows"] > 300
    assert us_part["bytes"] > 0
    assert "NVDA" in us_part["symbols"]
    assert "TSM" in us_part["symbols"]
    assert us_part["date_range"]["start"] is not None
    assert us_part["date_range"]["end"] is not None
    # TSM has deliberate 2-day missing trading gap (2026-01-08..2026-01-09)
    tsm_gaps = [g for g in us_part["missing_day_gaps"] if g["symbol"] == "TSM"]
    assert len(tsm_gaps) == 1
    assert tsm_gaps[0]["start_date"] == "2026-01-08"
    assert tsm_gaps[0]["end_date"] == "2026-01-09"
    assert tsm_gaps[0]["missing_days"] == 2

    # Real SQLite file size & WAL status
    sq_info = data["sqlite_storage"]
    assert sq_info["dialect"] == "sqlite"
    assert sq_info["db_bytes"] > 0
    assert sq_info["journal_mode"] == "wal"
    assert sq_info["wal_enabled"] is True
    assert sq_info["table_count"] >= 9
    assert sq_info["manifest_count"] == 9
    assert sq_info["integrity_status"] == "OK"

    # Tier 0 active & Tier 1 pre-wired contracts (US SIP, OPRA, Nasdaq ITCH L2)
    assert len(data["tier0_active"]) >= 6
    assert all(p["active_in_tier0"] is True for p in data["tier0_active"])

    tier1_by_id = {p["provider_id"]: p for p in data["tier1_prewired"]}
    assert {"us_sip_realtime", "opra_options_ticks", "nasdaq_itch_l2_orderflow"}.issubset(
        set(tier1_by_id.keys())
    )
    for pid in ("us_sip_realtime", "opra_options_ticks", "nasdaq_itch_l2_orderflow"):
        card = tier1_by_id[pid]
        assert card["status"] == "PREWIRED_NOT_PURCHASED"
        assert card["active_in_tier0"] is False
        assert card["monthly_cost"] == "$0/月"
        assert "$0/月" in card["cost_note"]

    assert not (_collect_all_keys(data) & FORBIDDEN_SUBJECTIVE_SCORE_KEYS)


# ---------------------------------------------------------------------------
# 5. POST /api/v2/data-manager/backfill, GET /api/v2/jobs, POST /api/v2/jobs/{id}/cancel
# ---------------------------------------------------------------------------


def test_backfill_queue_offline_mode_jobs_list_and_cancel(tmp_path: Path) -> None:
    client, _svc, store, _eng, sf = _create_isolated_env(tmp_path)
    _seed_realistic_dataset(store, sf)

    # 1. Enqueue offline backfill job -> QUEUED_OFFLINE_WAITING_NETWORK
    r_off = client.post(
        "/api/v2/data-manager/backfill",
        json={
            "symbols": ["NVDA", "TSM"],
            "timeframe": "1d",
            "offline_mode": True,
            "idempotency_key": "idem-offline-001",
        },
    )
    assert r_off.status_code == 202
    j_off = r_off.json()
    assert j_off["status"] == "QUEUED_OFFLINE_WAITING_NETWORK"
    assert j_off["stage"] == "QUEUED_OFFLINE_WAITING_NETWORK"
    assert j_off["offline_mode"] is True
    assert j_off["network_deferred"] is True
    assert j_off["symbols"] == ["NVDA", "TSM"]
    assert j_off["reused"] is False

    # Idempotent replay returns exact same job_id
    r_replay = client.post(
        "/api/v2/data-manager/backfill",
        json={
            "symbols": ["NVDA", "TSM"],
            "timeframe": "1d",
            "offline_mode": True,
            "idempotency_key": "idem-offline-001",
        },
    )
    assert r_replay.status_code == 202
    assert r_replay.json()["job_id"] == j_off["job_id"]
    assert r_replay.json()["reused"] is True

    # Conflicting idempotency key payload returns 409
    r_conflict = client.post(
        "/api/v2/data-manager/backfill",
        json={
            "symbols": ["AAPL"],
            "timeframe": "1d",
            "offline_mode": True,
            "idempotency_key": "idem-offline-001",
        },
    )
    assert r_conflict.status_code == 409

    # 2. Enqueue standard backfill with empty symbols -> auto-selects gap symbol TSM!
    r_std = client.post(
        "/api/v2/data-manager/backfill",
        json={"market": "US", "timeframe": "1d", "offline_mode": False},
    )
    assert r_std.status_code == 202
    j_std = r_std.json()
    assert j_std["status"] == "QUEUED"
    assert j_std["offline_mode"] is False
    assert j_std["symbols"] == ["TSM"]

    # Invalid symbol / timeframe validation
    assert client.post("/api/v2/data-manager/backfill", json={"symbols": ["BAD$$SYM"]}).status_code == 400
    assert client.post("/api/v2/data-manager/backfill", json={"timeframe": "99y"}).status_code == 400

    # 3. GET /api/v2/jobs lists both newest-first with accurate counters
    r_list = client.get("/api/v2/jobs")
    assert r_list.status_code == 200
    d_list = r_list.json()
    assert d_list["total"] == 2
    assert d_list["active_count"] == 2
    assert d_list["queued_count"] == 1
    assert d_list["queued_offline_count"] == 1
    assert d_list["items"][0]["job_id"] == j_std["job_id"]
    assert d_list["items"][1]["job_id"] == j_off["job_id"]

    # Filter by status
    r_filt = client.get("/api/v2/jobs?status=QUEUED_OFFLINE_WAITING_NETWORK")
    assert r_filt.status_code == 200
    assert r_filt.json()["count"] == 1
    assert r_filt.json()["items"][0]["job_id"] == j_off["job_id"]

    # 4. Cancel offline-queued job cleanly
    r_cancel_off = client.post(f"/api/v2/jobs/{j_off['job_id']}/cancel")
    assert r_cancel_off.status_code == 200
    assert r_cancel_off.json()["status"] == "CANCELLED"
    assert r_cancel_off.json()["previous_status"] == "QUEUED_OFFLINE_WAITING_NETWORK"
    assert r_cancel_off.json()["cancelled_at_utc"] is not None

    # Repeat cancel is idempotent
    r_cancel_again = client.post(f"/api/v2/jobs/{j_off['job_id']}/cancel")
    assert r_cancel_again.status_code == 200
    assert r_cancel_again.json()["status"] == "CANCELLED"

    # Cancel queued job cleanly
    r_cancel_std = client.post(f"/api/v2/jobs/{j_std['job_id']}/cancel")
    assert r_cancel_std.status_code == 200
    assert r_cancel_std.json()["status"] == "CANCELLED"

    # Unknown job -> 404
    assert client.post("/api/v2/jobs/job_does_not_exist/cancel").status_code == 404

    # Terminal SUCCEEDED job -> 409
    db = sf()
    try:
        db.add(
            LocalResearchJob(
                job_id="job_done_terminal",
                job_type="data_backfill",
                status="SUCCEEDED",
                stage="COMPLETED",
                progress_done=1,
                progress_total=1,
                payload_json="{}",
                frozen_input_sha256="a" * 64,
                created_at_utc="2026-01-14T00:00:00Z",
            )
        )
        db.commit()
    finally:
        db.close()

    assert client.post("/api/v2/jobs/job_done_terminal/cancel").status_code == 409


def test_today_brief_uses_cached_vix_and_us10y_when_present(tmp_path: Path) -> None:
    client, _svc, store, _eng, sf = _create_isolated_env(tmp_path)
    _seed_realistic_dataset(store, sf)

    dates = _weekdays_between(date(2025, 11, 1), 25)
    vix_bars = _make_trend_bars(dates, start_price=16.5, daily_step=-0.05, amplitude=0.4)
    tnx_bars = _make_trend_bars(dates, start_price=4.15, daily_step=0.01, amplitude=0.03)
    store.commit_snapshot(
        symbol="^VIX",
        raw_bars=vix_bars,
        interval="1d",
        source_id="us_treasury_cboe",
        adjustment="raw",
        fetched_at_utc="2026-01-14T00:00:00Z",
    )
    store.commit_snapshot(
        symbol="^TNX",
        raw_bars=tnx_bars,
        interval="1d",
        source_id="us_treasury_cboe",
        adjustment="raw",
        fetched_at_utc="2026-01-14T00:00:00Z",
    )

    resp = client.get("/api/v2/today/brief")
    assert resp.status_code == 200
    macro = {m["key"]: m for m in resp.json()["macro_pulse"]}
    assert macro["VIX"]["status"] == "OK"
    assert macro["VIX"]["value"] is not None
    assert len(macro["VIX"]["sparkline"]) == 16
    assert macro["VIX"]["source"] == "us_treasury_cboe"
    assert macro["VIX"]["is_live"] is False
    assert macro["US10Y"]["status"] == "OK"
    assert macro["US10Y"]["value"] is not None
    assert len(macro["US10Y"]["sparkline"]) == 16


def test_market_discovery_query_filter_unknown_theme_and_openapi(tmp_path: Path) -> None:
    client, _svc, store, _eng, sf = _create_isolated_env(tmp_path)
    _seed_realistic_dataset(store, sf)

    r_q = client.get("/api/v2/market/discovery?q=NVDA")
    assert r_q.status_code == 200
    d_q = r_q.json()
    assert [row["symbol"] for row in d_q["instruments"]] == ["NVDA"]
    assert len(d_q["frontier_themes"]) == 9
    assert all(t["is_discovery_only"] is True for t in d_q["frontier_themes"])

    r_unk = client.get("/api/v2/market/discovery?theme=unknown_theme_slug")
    assert r_unk.status_code == 200
    d_unk = r_unk.json()
    assert d_unk["instruments"] == []
    assert len(d_unk["frontier_themes"]) == 9

    schema = client.app.openapi()
    expected_paths = {
        "/api/v2/today/brief",
        "/api/v2/search",
        "/api/v2/market/discovery",
        "/api/v2/data-manager/overview",
        "/api/v2/data-manager/backfill",
        "/api/v2/jobs",
        "/api/v2/jobs/{job_id}/cancel",
    }
    assert expected_paths.issubset(set(schema["paths"].keys()))


def test_cancel_running_job_and_brief_active_jobs_count(tmp_path: Path) -> None:
    client, _svc, store, _eng, sf = _create_isolated_env(tmp_path)
    _seed_realistic_dataset(store, sf)

    db = sf()
    try:
        db.add(
            LocalResearchJob(
                job_id="job_running_001",
                job_type="data_backfill",
                status="RUNNING",
                stage="SCANNING_PARQUET",
                progress_done=1,
                progress_total=5,
                payload_json='{"symbols":["NVDA"],"timeframe":"1d"}',
                frozen_input_sha256="b" * 64,
                created_at_utc="2026-01-14T00:00:00Z",
                started_at_utc="2026-01-14T00:00:01Z",
            )
        )
        db.commit()
    finally:
        db.close()

    brief = client.get("/api/v2/today/brief").json()
    assert brief["strategy_health"]["active_local_jobs"] == 1
    assert brief["strategy_health"]["running_jobs"] == 1

    r_cancel = client.post("/api/v2/jobs/job_running_001/cancel")
    assert r_cancel.status_code == 200
    assert r_cancel.json()["status"] == "CANCELLED"
    assert r_cancel.json()["previous_status"] == "RUNNING"

    brief_after = client.get("/api/v2/today/brief").json()
    assert brief_after["strategy_health"]["active_local_jobs"] == 0


# ---------------------------------------------------------------------------
# 6. Static AST Hygiene Guards (Zero noqa, Zero network egress, Zero inline math)
# ---------------------------------------------------------------------------


def test_v2_workbench_modules_pass_static_hygiene_invariants() -> None:
    forbidden_net_roots = {
        "requests",
        "httpx",
        "urllib",
        "urllib3",
        "aiohttp",
        "socket",
        "yfinance",
        "websocket",
        "websockets",
    }
    target_files = (
        BACKEND_ROOT / "services" / "v2_workbench_service.py",
        *sorted((BACKEND_ROOT / "services" / "workbench").glob("*.py")),
        BACKEND_ROOT / "api" / "v2_workbench.py",
    )
    for path in target_files:
        src = path.read_text(encoding="utf-8")
        assert "noqa" not in src.lower(), f"Found noqa in {path.name}"
        tree = ast.parse(src, filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert alias.name.split(".")[0] not in forbidden_net_roots
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] not in forbidden_net_roots
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Attribute) and node.func.attr == "ewm":
                    for kw in node.keywords:
                        assert kw.arg != "alpha"
