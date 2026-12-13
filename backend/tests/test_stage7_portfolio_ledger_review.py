"""Stage 7 Comprehensive Tests: Manual CSV Import (A06), Account Book Separation,
Corporate Actions, Unified Paper Cost Model, 4-Method Portfolio Allocation Comparison,
Trade Review Upgrade (PnL Calendar / MAE-MFE / Immutable Frozen Judgments), and
Tightened Independent Ledger Verification.
"""

from __future__ import annotations

import importlib.util
import inspect
import json
import math
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Dict, List

import numpy as np
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import database
from backtest.execution_model import compute_leg_execution, resolve_market_execution_spec
from database import SessionLocal
from main import app
from models.engine_models import EngineDeployment, EngineVirtualOrder, EngineVirtualPosition
from models.trading import BrokerAccount, ExecutionFill, ExecutionOrder, ManualLedgerEvent
from trading import execution_service
from trading.brokers.base import OrderRequest
from trading.brokers.local_paper import LocalPaperAdapter
from trading.journal import get_trade_journal, save_trade_journal_note
from trading.portfolio_diagnostics import compute_portfolio_diagnostics

_LEDGER_SPEC = importlib.util.spec_from_file_location(
    "verify_ledger_independent", REPO_ROOT / "scripts" / "verify_ledger_independent.py"
)
assert _LEDGER_SPEC and _LEDGER_SPEC.loader
verify_ledger = importlib.util.module_from_spec(_LEDGER_SPEC)
_LEDGER_SPEC.loader.exec_module(verify_ledger)


@pytest.fixture()
def isolated_stage7_db(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Run every test in a fresh isolated SQLite DB under tmp_path."""
    old_url = str(database.engine.url)
    monkeypatch.setenv("QUANTPILOT_USER_DATA_DIR", str(tmp_path / "ud"))
    monkeypatch.setenv("QUANTPILOT_VAULT_KEY_PATH", str(tmp_path / "stage7_vault.key"))
    monkeypatch.setenv("ENABLE_SCHEDULER", "false")
    monkeypatch.setenv("TRADING_LIVE_ENABLED", "false")
    monkeypatch.delenv("QUANTPILOT_MASTER_KEY", raising=False)
    monkeypatch.delenv("RUNTIME_MODE", raising=False)
    monkeypatch.delenv("LOCAL_SESSION_TOKEN", raising=False)
    monkeypatch.setattr(database, "resolve_user_data_dir", lambda: None)

    db_url = f"sqlite:///{tmp_path / 'stage7.sqlite3'}"
    database.rebind_database_engine(db_url)
    database.init_db()
    execution_service.ensure_trading_tables()
    client = TestClient(app)
    try:
        yield client, tmp_path
    finally:
        client.close()
        execution_service.set_adapter_http_client_factory(None)
        database.rebind_database_engine(old_url)


@pytest.fixture()
def local_research_stage7_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """TestClient running strictly in `local_research` mode with loopback token auth."""
    old_url = str(database.engine.url)
    token = "stage7_local_tok_" + "a" * 32
    monkeypatch.setenv("RUNTIME_MODE", "local_research")
    monkeypatch.setenv("LOCAL_SESSION_TOKEN", token)
    monkeypatch.setenv("QUANTPILOT_USER_DATA_DIR", str(tmp_path / "local_ud"))
    monkeypatch.setenv("QUANTPILOT_VAULT_KEY_PATH", str(tmp_path / "local_vault.key"))
    monkeypatch.setenv("ENABLE_SCHEDULER", "false")
    monkeypatch.setenv("TRADING_LIVE_ENABLED", "false")
    monkeypatch.setattr(database, "resolve_user_data_dir", lambda: None)

    db_url = f"sqlite:///{tmp_path / 'stage7_local.sqlite3'}"
    database.rebind_database_engine(db_url)
    database.init_db()
    execution_service.ensure_trading_tables()
    client = TestClient(app, headers={"X-QuantPilot-Local-Token": token})
    try:
        yield client, tmp_path
    finally:
        client.close()
        database.rebind_database_engine(old_url)


def _synthetic_bars(
    n_days: int = 90,
    *,
    drift: float = 0.0005,
    vol: float = 0.015,
    seed: int = 7,
    start_px: float = 100.0,
) -> List[Dict[str, float | str]]:
    rng = np.random.default_rng(seed)
    px = float(start_px)
    d = date(2026, 1, 2)
    rows: List[Dict[str, float | str]] = []
    for _ in range(n_days):
        while d.weekday() >= 5:
            d += timedelta(days=1)
        ret = float(rng.normal(drift, vol))
        open_p = px
        close_p = max(1.0, px * (1.0 + ret))
        high_p = max(open_p, close_p) * (1.0 + abs(vol) * 0.6)
        low_p = min(open_p, close_p) * max(0.5, 1.0 - abs(vol) * 0.6)
        rows.append(
            {
                "date": d.isoformat(),
                "open": round(open_p, 4),
                "high": round(high_p, 4),
                "low": round(low_p, 4),
                "close": round(close_p, 4),
                "volume": 1_500_000.0,
                "is_closed": True,
            }
        )
        px = close_p
        d += timedelta(days=1)
    return rows


# ===========================================================================
# 1. A06 Manual CSV Import, Per-Account Deduplication, Corporate Actions & Books
# ===========================================================================


def test_a06_manual_csv_import_exact_math_idempotency_and_book_separation(local_research_stage7_client):
    client, _ = local_research_stage7_client

    # Verify local_research STILL strictly blocks live brokers / external account mutations
    blocked_live_acct = client.post(
        "/api/trading/accounts",
        json={"name": "OKX Live", "broker": "okx", "environment": "LIVE", "access_mode": "TRADE_ENABLED"},
    )
    assert blocked_live_acct.status_code == 403
    assert blocked_live_acct.json()["code"] == "LOCAL_ADMIN_FORBIDDEN"

    # 1. Create a local `manual_imported` book in `local_research` mode
    create_resp = client.post(
        "/api/trading/accounts/manual",
        json={"name": "A06 手工账本", "initial_cash": 1000.0, "currency": "USD"},
    )
    assert create_resp.status_code == 200, create_resp.text
    acct_a = create_resp.json()["account"]
    acct_a_id = int(acct_a["id"])
    assert acct_a["broker"] == "manual_imported"
    assert acct_a["access_mode"] == "MANUAL_LEDGER"
    assert acct_a["book_type"] == "manual_imported"

    # 2. A06 Step 1: BUY 5 @ 100 fee 1 -> cash == 499
    csv_buy = (
        "external_fill_id,event_type,symbol,side,quantity,price,fee,currency,executed_at,split_ratio,note\n"
        "A06-F1,TRADE,AAPL,BUY,5,100,1,USD,2026-01-02T14:30:00Z,,A06 initial buy\n"
    )
    r_buy = client.post(
        f"/api/trading/accounts/{acct_a_id}/import-csv",
        json={"csv_text": csv_buy, "mark_prices": {"AAPL": 100.0}},
    )
    assert r_buy.status_code == 200, r_buy.text
    buy_body = r_buy.json()
    assert buy_body["imported_fills"] == 1
    assert buy_body["deduped"] == 0
    assert buy_body["reconciliation"]["cash"]["USD"] == pytest.approx(499.0, abs=1e-6)
    assert buy_body["reconciliation"]["positions"][0]["quantity"] == pytest.approx(5.0, abs=1e-6)

    # 3. A06 Step 2: SELL 2 @ 103 fee 1 -> cash == 704, qty == 3; mark @ 102 -> mv == 306, equity == 1010
    csv_full = (
        csv_buy
        + "A06-F2,TRADE,AAPL,SELL,2,103,1,USD,2026-01-05T15:00:00Z,,A06 partial sell\n"
    )
    r_sell = client.post(
        f"/api/trading/accounts/{acct_a_id}/import-csv",
        json={"csv_text": csv_full, "mark_prices": {"AAPL": 102.0}},
    )
    assert r_sell.status_code == 200, r_sell.text
    sell_body = r_sell.json()
    assert sell_body["imported_fills"] == 1
    assert sell_body["deduped"] == 1  # A06-F1 deduplicated!
    rec = sell_body["reconciliation"]
    assert rec["reconciled"] is True
    assert rec["cash"]["USD"] == pytest.approx(704.0, abs=1e-6)
    assert len(rec["positions"]) == 1
    pos = rec["positions"][0]
    assert pos["symbol"] == "AAPL"
    assert pos["quantity"] == pytest.approx(3.0, abs=1e-6)
    assert pos["market_value"] == pytest.approx(306.0, abs=1e-6)
    assert rec["equity"] == pytest.approx(1010.0, abs=1e-6)
    assert rec["realized_pnl"]["USD"] == pytest.approx(4.6, abs=1e-6)
    assert rec["unrealized_pnl"]["USD"] == pytest.approx(5.4, abs=1e-6)
    assert rec["unvalued_positions"] == []
    assert pos["strategy_id"] == "unattributed"
    assert pos["strategy_label_zh"] == "未归因"

    # 4. A06 Idempotency: Re-importing exact same CSV adds 0 rows & leaves cash/qty/equity 100% unchanged
    r_dup = client.post(
        f"/api/trading/accounts/{acct_a_id}/import-csv",
        json={"csv_text": csv_full, "mark_prices": {"AAPL": 102.0}},
    )
    assert r_dup.status_code == 200, r_dup.text
    dup_body = r_dup.json()
    assert dup_body["imported_fills"] == 0
    assert dup_body["imported_events"] == 0
    assert dup_body["deduped"] == 2
    assert dup_body["reconciliation"]["cash"]["USD"] == pytest.approx(704.0, abs=1e-6)
    assert dup_body["reconciliation"]["positions"][0]["quantity"] == pytest.approx(3.0, abs=1e-6)
    assert dup_body["reconciliation"]["equity"] == pytest.approx(1010.0, abs=1e-6)

    # 5. Per-account fill dedupe isolation: SECOND account can hold IDENTICAL external_fill_id!
    create_b = client.post(
        "/api/trading/accounts/manual",
        json={"name": "A06 第二手工账本", "initial_cash": 1000.0, "currency": "USD"},
    )
    assert create_b.status_code == 200, create_b.text
    acct_b_id = int(create_b.json()["account"]["id"])

    r_b = client.post(
        f"/api/trading/accounts/{acct_b_id}/import-csv",
        json={"csv_text": csv_full, "mark_prices": {"AAPL": 102.0}},
    )
    assert r_b.status_code == 200, r_b.text
    assert r_b.json()["imported_fills"] == 2
    assert r_b.json()["deduped"] == 0
    assert r_b.json()["reconciliation"]["equity"] == pytest.approx(1010.0, abs=1e-6)

    db = SessionLocal()
    try:
        assert db.query(ExecutionFill).filter_by(venue_fill_id="A06-F1").count() == 2
    finally:
        db.close()

    # 6. Account book separation in /api/trading/portfolio/overview
    ov_resp = client.get("/api/trading/portfolio/overview")
    assert ov_resp.status_code == 200, ov_resp.text
    ov = ov_resp.json()
    books = ov["books"]
    assert set(books.keys()) >= {"local_paper", "manual_imported", "read_only_external", "virtual_deployments"}
    assert books["local_paper"]["accounts_count"] == 1
    assert books["manual_imported"]["accounts_count"] == 2
    # Local paper USD total (100,000) MUST NOT be polluted by manual_imported (2 * 1,010)
    assert books["local_paper"]["totals_by_currency"]["USD"]["total_equity"] == pytest.approx(100_000.0, abs=0.01)
    assert books["manual_imported"]["totals_by_currency"]["USD"]["total_equity"] == pytest.approx(2_020.0, abs=0.01)
    assert ov["totals_by_currency"]["USD"]["total_equity"] == pytest.approx(100_000.0, abs=0.01)

    # 7. Missing mark price NEVER valued as 0 — reported in unvalued_positions
    r_unpriced = client.get(
        f"/api/trading/accounts/{acct_a_id}/reconcile",
        params={"fetch_market_prices": "false"},
    )
    assert r_unpriced.status_code == 200, r_unpriced.text
    unp = r_unpriced.json()
    assert unp["equity"] is None
    assert unp["equity_complete"] is False
    assert len(unp["unvalued_positions"]) == 1
    assert unp["unvalued_positions"][0]["symbol"] == "AAPL"
    assert unp["unvalued_positions"][0]["market_value"] is None


def test_manual_corporate_actions_split_dividend_and_twr_excluding_deposit(isolated_stage7_db):
    client, _ = isolated_stage7_db

    acct = client.post(
        "/api/trading/accounts/manual",
        json={"name": "公司行动账本", "initial_cash": 1000.0, "currency": "USD"},
    ).json()["account"]
    aid = int(acct["id"])

    # Buy 5 @ 100 fee 1 -> Sell 2 @ 103 fee 1 -> 2-for-1 SPLIT -> Dividend $12
    csv_ca = (
        "external_fill_id,event_type,symbol,side,quantity,price,fee,currency,executed_at,split_ratio,note\n"
        "CA-F1,TRADE,AAPL,BUY,5,100,1,USD,2026-01-02T14:30:00Z,,buy\n"
        "CA-F2,TRADE,AAPL,SELL,2,103,1,USD,2026-01-05T14:30:00Z,,sell\n"
        "CA-SPL1,SPLIT,AAPL,,,,,,2026-01-06T09:00:00Z,2.0,2-for-1 split\n"
        "CA-DIV1,DIVIDEND,AAPL,,,12.0,,USD,2026-01-07T09:00:00Z,,cash dividend\n"
    )
    res = client.post(
        f"/api/trading/accounts/{aid}/import-csv",
        json={"csv_text": csv_ca, "mark_prices": {"AAPL": 51.0}},  # 51 = 102 / 2 post-split
    )
    assert res.status_code == 200, res.text
    rec = res.json()["reconciliation"]
    assert rec["reconciled"] is True
    pos = rec["positions"][0]
    # 2-for-1 split doubled qty 3 -> 6 and halved avg cost 100.2 -> 50.1 with ZERO fake realized profit!
    assert pos["quantity"] == pytest.approx(6.0, abs=1e-6)
    assert pos["avg_cost"] == pytest.approx(50.1, abs=1e-6)
    assert rec["realized_pnl"]["USD"] == pytest.approx(4.6, abs=1e-6)
    assert pos["market_value"] == pytest.approx(306.0, abs=1e-6)
    # Cash = 704 + 12 dividend = 716; Equity = 716 + 306 = 1022; TWR = +2.2%
    assert rec["cash"]["USD"] == pytest.approx(716.0, abs=1e-6)
    assert rec["dividends_total"]["USD"] == pytest.approx(12.0, abs=1e-6)
    assert rec["equity"] == pytest.approx(1022.0, abs=1e-6)
    assert rec["twr_return_pct"] == pytest.approx(2.2, abs=1e-3)

    # Separate account to verify DEPOSIT is strictly excluded from TWR
    acct_dep = client.post(
        "/api/trading/accounts/manual",
        json={"name": "出入金 TWR 验证", "initial_cash": 1000.0, "currency": "USD"},
    ).json()["account"]
    dep_id = int(acct_dep["id"])
    csv_dep = (
        "external_fill_id,event_type,symbol,side,quantity,price,fee,currency,executed_at,split_ratio,note\n"
        "DEP-1,DEPOSIT,,,,5000.0,,USD,2026-01-03T10:00:00Z,,external wire deposit\n"
    )
    dep_res = client.post(
        f"/api/trading/accounts/{dep_id}/import-csv",
        json={"csv_text": csv_dep, "fetch_market_prices": False},
    )
    assert dep_res.status_code == 200, dep_res.text
    dep_rec = dep_res.json()["reconciliation"]
    assert dep_rec["cash"]["USD"] == pytest.approx(6000.0, abs=1e-6)
    assert dep_rec["equity"] == pytest.approx(6000.0, abs=1e-6)
    assert dep_rec["external_cashflows"]["USD"] == pytest.approx(5000.0, abs=1e-6)
    # Deposit MUST NOT produce a fake +500% return!
    assert dep_rec["twr_return_pct"] == pytest.approx(0.0, abs=1e-6)


# ===========================================================================
# 2. LocalPaperAdapter Unified Execution Model (No Hardcoded BPS)
# ===========================================================================


def test_local_paper_uses_unified_execution_model_without_hardcoded_bps(isolated_stage7_db):
    # Static check: no hardcoded COMMISSION_RATE / SLIPPAGE_RATE constants left on LocalPaperAdapter
    assert not hasattr(LocalPaperAdapter, "COMMISSION_RATE")
    assert not hasattr(LocalPaperAdapter, "SLIPPAGE_RATE")
    src = inspect.getsource(LocalPaperAdapter)
    assert "resolve_market_execution_spec" in src
    assert "compute_leg_execution" in src

    adapter = LocalPaperAdapter()
    # US Market BUY
    us_req = OrderRequest(
        client_order_id="STAGE7-US-MKT-1",
        symbol="AAPL",
        market="us_equity",
        side="BUY",
        order_type="MARKET",
        quantity=100.0,
        reference_price=200.0,
        currency="USD",
    )
    us_ack = adapter.place_order(us_req)
    us_spec = resolve_market_execution_spec("AAPL")
    us_expected = compute_leg_execution(
        side="BUY",
        desired_qty=100.0,
        raw_exec_price=200.0,
        bar_volume=0.0,
        spec=us_spec,
        realistic_costs=True,
        custom_slippage_pct=0.0,
        enforce_volume_cap=False,
    )
    assert us_ack.filled_avg_price == pytest.approx(round(us_expected["fill_price"], 6), abs=1e-6)
    assert us_ack.fee == pytest.approx(round(us_expected["fee"], 4), abs=1e-4)

    # Crypto Market BUY (10 bps taker fee, 0 min commission)
    cr_req = OrderRequest(
        client_order_id="STAGE7-CR-MKT-1",
        symbol="BTC-USDT",
        market="crypto",
        side="BUY",
        order_type="MARKET",
        quantity=0.1,
        reference_price=50_000.0,
        currency="USDT",
    )
    cr_ack = adapter.place_order(cr_req)
    cr_spec = resolve_market_execution_spec("BTC-USDT")
    cr_expected = compute_leg_execution(
        side="BUY",
        desired_qty=0.1,
        raw_exec_price=50_000.0,
        bar_volume=0.0,
        spec=cr_spec,
        realistic_costs=True,
        custom_slippage_pct=0.0,
        enforce_volume_cap=False,
    )
    assert cr_ack.filled_avg_price == pytest.approx(round(cr_expected["fill_price"], 6), abs=1e-6)
    assert cr_ack.fee == pytest.approx(round(cr_expected["fee"], 4), abs=1e-4)


# ===========================================================================
# 3. Portfolio Allocation Comparison (Equal-Weight, Risk-Parity, Vol-Target, CRB)
# ===========================================================================


def test_portfolio_allocation_comparison_and_infeasible_constraint_disclosure():
    bars_override = {
        "TLT": _synthetic_bars(90, drift=0.0001, vol=0.005, seed=11, start_px=95.0),
        "AAPL": _synthetic_bars(90, drift=0.0005, vol=0.014, seed=22, start_px=190.0),
        "NVDA": _synthetic_bars(90, drift=0.0009, vol=0.032, seed=33, start_px=130.0),
        "MSFT": _synthetic_bars(90, drift=0.0004, vol=0.013, seed=44, start_px=420.0),
        "SPY": _synthetic_bars(90, drift=0.0003, vol=0.010, seed=55, start_px=520.0),
    }
    custom_items = [
        {"symbol": "TLT", "weight_pct": 25},
        {"symbol": "AAPL", "weight_pct": 25},
        {"symbol": "NVDA", "weight_pct": 25},
        {"symbol": "MSFT", "weight_pct": 25},
    ]

    diag = compute_portfolio_diagnostics(
        base_currency="USD",
        custom_items=custom_items,
        public_only=True,
        bars_override=bars_override,
        fx_snapshot_override={"fx_quality": "LIVE", "rates_per_usd": {"USD": 1.0, "CNY": 7.2, "HKD": 7.8}},
        target_vol_pct=10.0,
        constraints={"min_weight_pct": 5.0, "max_weight_pct": 45.0, "max_turnover_pct": 40.0},
    )
    assert diag["available"] is True
    alloc = diag["allocation_comparison"]
    assert alloc["research_only"] is True
    assert set(alloc["eligible_symbols"]) == {"TLT", "AAPL", "NVDA", "MSFT"}
    assert alloc["estimation_window_days"] >= 80
    assert alloc["rebalance_frequency"] == "MONTHLY"

    methods = alloc["methods"]
    assert set(methods.keys()) == {
        "equal_weight",
        "risk_parity",
        "vol_target",
        "constrained_risk_budget",
    }
    for m in methods.values():
        assert m["research_only"] is True
        assert m["feasible"] is True
        assert m["estimated_turnover_pct"] is not None
        assert m["estimated_cost_bps"] is not None

    # Equal-weight = 25% each
    assert all(pytest.approx(25.0, abs=0.05) == w for w in methods["equal_weight"]["weights_pct"].values())

    # Risk-parity allocates strictly MORE to low-vol TLT than high-vol NVDA
    rp_w = methods["risk_parity"]["weights_pct"]
    assert rp_w["TLT"] > rp_w["NVDA"] + 10.0

    # Vol-target respects target vol cap (<= 10.05% ann vol) via cash buffer if risky vol > 10%
    vt = methods["vol_target"]
    assert vt["expected_annualized_vol_pct"] <= 10.05
    if methods["risk_parity"]["expected_annualized_vol_pct"] > 10.0:
        assert vt["cash_weight_pct"] > 0.0

    # Constrained risk budget satisfies min/max bounds & turnover cap
    crb = methods["constrained_risk_budget"]
    assert all(4.99 <= w <= 45.01 for w in crb["weights_pct"].values())
    assert crb["estimated_turnover_pct"] <= 40.05

    # Explicit infeasibility disclosure (NEVER silently drops constraints!)
    infeasible_box = compute_portfolio_diagnostics(
        base_currency="USD",
        custom_items=custom_items,
        public_only=True,
        bars_override=bars_override,
        fx_snapshot_override={"fx_quality": "LIVE", "rates_per_usd": {"USD": 1.0, "CNY": 7.2, "HKD": 7.8}},
        constraints={"min_weight_pct": 2.0, "max_weight_pct": 20.0, "max_turnover_pct": 50.0},
    )
    infeas_crb = infeasible_box["allocation_comparison"]["methods"]["constrained_risk_budget"]
    assert infeas_crb["feasible"] is False
    assert infeas_crb["weights_pct"] is None
    assert infeas_crb["infeasibility_reason"] and "不可行" in infeas_crb["infeasibility_reason"]

    # Turnover cap infeasibility (current weights 70/10/10/10 vs max_weight 35% requires >=35% turnover > 5% cap)
    infeasible_to = compute_portfolio_diagnostics(
        base_currency="USD",
        custom_items=[
            {"symbol": "TLT", "weight_pct": 70},
            {"symbol": "AAPL", "weight_pct": 10},
            {"symbol": "NVDA", "weight_pct": 10},
            {"symbol": "MSFT", "weight_pct": 10},
        ],
        public_only=True,
        bars_override=bars_override,
        fx_snapshot_override={"fx_quality": "LIVE", "rates_per_usd": {"USD": 1.0, "CNY": 7.2, "HKD": 7.8}},
        constraints={"min_weight_pct": 5.0, "max_weight_pct": 35.0, "max_turnover_pct": 5.0},
    )
    to_crb = infeasible_to["allocation_comparison"]["methods"]["constrained_risk_budget"]
    assert to_crb["feasible"] is False
    assert to_crb["weights_pct"] is None
    assert "换手" in (to_crb["infeasibility_reason"] or "")


# ===========================================================================
# 4. Trade Review Upgrade: PnL Calendar, MAE/MFE, Note Immutability & Deep Links
# ===========================================================================


def test_trade_journal_calendar_mae_mfe_notes_and_chart_deep_link(isolated_stage7_db):
    client, _ = isolated_stage7_db

    # Create manual account and import A06 roundtrip (unattributed manual fill)
    acct = client.post(
        "/api/trading/accounts/manual",
        json={"name": "复盘手工账本", "initial_cash": 1000.0, "currency": "USD"},
    ).json()["account"]
    aid = int(acct["id"])

    csv_text = (
        "external_fill_id,event_type,symbol,side,quantity,price,fee,currency,executed_at,split_ratio,note\n"
        "J-F1,TRADE,AAPL,BUY,5,100,1,USD,2026-01-02T14:30:00Z,,manual entry\n"
        "J-F2,TRADE,AAPL,SELL,2,103,1,USD,2026-01-05T14:30:00Z,,manual exit\n"
    )
    client.post(f"/api/trading/accounts/{aid}/import-csv", json={"csv_text": csv_text, "mark_prices": {"AAPL": 102.0}})

    # Also seed a strategy order with frozen entry_snapshot (scorecard_id + signal_id) and veto_json
    db = SessionLocal()
    try:
        local_paper_acct = db.query(BrokerAccount).filter_by(broker="local_paper").first()
        assert local_paper_acct is not None
        frozen_snap = json.dumps({"signal_id": 88, "scorecard_id": "SC-2026-01", "stage": "UPTREND"})
        frozen_veto = json.dumps({"decision": "APPROVE", "risk_score": 18, "reason": "结构健康"})
        buy_ord = ExecutionOrder(
            client_order_id="J-STRAT-BUY-1",
            account_id=local_paper_acct.id,
            broker="local_paper",
            environment="PAPER",
            strategy_id="ma_trend_cross",
            source="BOT",
            symbol="MSFT",
            market="us_equity",
            side="BUY",
            order_type="LIMIT",
            quantity=10.0,
            limit_price=400.0,
            reference_price=400.0,
            filled_qty=10.0,
            accounted_filled_qty=10.0,
            filled_avg_price=400.0,
            fee=1.0,
            currency="USD",
            status="FILLED",
            entry_snapshot_json=frozen_snap,
            veto_json=frozen_veto,
            note="frozen original entry note",
            created_at=datetime(2026, 1, 2, 15, 0, 0),
        )
        sell_ord = ExecutionOrder(
            client_order_id="J-STRAT-SELL-1",
            account_id=local_paper_acct.id,
            broker="local_paper",
            environment="PAPER",
            strategy_id="ma_trend_cross",
            source="BOT",
            symbol="MSFT",
            market="us_equity",
            side="SELL",
            order_type="LIMIT",
            quantity=10.0,
            limit_price=420.0,
            reference_price=420.0,
            filled_qty=10.0,
            accounted_filled_qty=10.0,
            filled_avg_price=420.0,
            fee=1.0,
            currency="USD",
            status="FILLED",
            close_reason="HIT_T1",
            note="frozen original exit note",
            created_at=datetime(2026, 1, 6, 15, 0, 0),
        )
        db.add_all([buy_ord, sell_ord])
        db.flush()
        exit_ord_id = int(sell_ord.id)
        entry_ord_id = int(buy_ord.id)

        # Also seed a virtual deployment roundtrip
        dep = EngineDeployment(
            name_zh="虚拟复盘测试策略",
            version_id=777,
            mode="VIRTUAL_PAPER",
            universe_ref="custom",
            benchmark_symbol="QQQ",
            timeframe="1d",
            initial_capital=100000.0,
            cash=100098.0,
            current_equity=100098.0,
            peak_equity=100098.0,
            status="RUNNING",
            guardian_state="HEALTHY",
        )
        db.add(dep)
        db.flush()
        db.add_all(
            [
                EngineVirtualOrder(
                    order_uid="VO-J-BUY-1",
                    deployment_id=dep.id,
                    signal_id=501,
                    symbol="NVDA",
                    market="US",
                    side="BUY",
                    signal_bar_date="2026-01-02",
                    filled_bar_date="2026-01-03",
                    desired_qty=10.0,
                    filled_qty=10.0,
                    reference_close_price=100.0,
                    raw_open_price=100.0,
                    fill_price=100.0,
                    notional=1000.0,
                    fee=1.0,
                    status="FILLED",
                ),
                EngineVirtualOrder(
                    order_uid="VO-J-SELL-1",
                    deployment_id=dep.id,
                    signal_id=502,
                    symbol="NVDA",
                    market="US",
                    side="SELL",
                    signal_bar_date="2026-01-06",
                    filled_bar_date="2026-01-07",
                    desired_qty=10.0,
                    filled_qty=10.0,
                    reference_close_price=110.0,
                    raw_open_price=110.0,
                    fill_price=110.0,
                    notional=1100.0,
                    fee=1.0,
                    status="FILLED",
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    # Edit review note via PATCH API — MUST NOT mutate frozen original ExecutionOrder fields!
    patch_resp = client.patch(
        f"/api/trading/journal/notes/{exit_ord_id}",
        json={
            "reason_note": "严格按 T1 计划止盈离场",
            "deviation_note": "无执行偏差",
            "next_rule_to_test": "尝试保留 30% 尾仓追踪 20 日均线",
            "tags": ["纪律执行", "T1止盈"],
        },
    )
    assert patch_resp.status_code == 200, patch_resp.text
    assert patch_resp.json()["frozen_judgment_preserved"] is True

    db = SessionLocal()
    try:
        orig_buy = db.query(ExecutionOrder).filter_by(id=entry_ord_id).one()
        orig_sell = db.query(ExecutionOrder).filter_by(id=exit_ord_id).one()
        assert orig_buy.entry_snapshot_json == frozen_snap
        assert orig_buy.veto_json == frozen_veto
        assert orig_buy.note == "frozen original entry note"
        assert orig_sell.note == "frozen original exit note"
    finally:
        db.close()

    # Deterministic bars for AAPL (entry 100 -> low 95 = -5% MAE, high 108 = +8% MFE), missing bars for MSFT -> None!
    bars_override = {
        "AAPL": [
            {"date": "2026-01-02", "open": 100.0, "high": 102.0, "low": 98.0, "close": 101.0},
            {"date": "2026-01-03", "open": 101.0, "high": 104.0, "low": 95.0, "close": 97.0},
            {"date": "2026-01-05", "open": 98.0, "high": 108.0, "low": 98.0, "close": 103.0},
        ],
        "MSFT": [],  # Missing bars -> MUST return mae_pct=None, mfe_pct=None (never 0!)
        "NVDA": [],
    }
    journal = get_trade_journal(include_virtual=True, bars_override=bars_override)

    # PnL calendar populated for 2026-01-05 (AAPL), 2026-01-06 (MSFT), 2026-01-07 (NVDA virtual)
    cal = {row["date"]: row for row in journal["daily_pnl_calendar"]}
    assert "2026-01-05" in cal and "2026-01-06" in cal and "2026-01-07" in cal
    assert cal["2026-01-05"]["trade_count"] == 1
    assert cal["2026-01-05"]["win_count"] == 1

    rts = {rt["symbol"]: rt for rt in journal["roundtrips"]}
    assert set(rts.keys()) == {"AAPL", "MSFT", "NVDA"}

    # AAPL manual roundtrip: MAE=-5.0%, MFE=+8.0%, 未归因, /stock/AAPL chart deep link
    aapl_rt = rts["AAPL"]
    assert aapl_rt["mae_pct"] == pytest.approx(-5.0, abs=1e-6)
    assert aapl_rt["mfe_pct"] == pytest.approx(8.0, abs=1e-6)
    assert aapl_rt["attribution_label_zh"] == "未归因"
    assert aapl_rt["strategy_id"] == "unattributed"
    assert aapl_rt["book_source"] == "manual_imported"
    assert aapl_rt["chart_deep_link"].startswith("/stock/AAPL?tab=chart&replay_cutoff_utc=")
    assert "/trend?" not in aapl_rt["chart_deep_link"]

    # MSFT strategy roundtrip: missing bars -> None MAE/MFE, preserved scorecard/signal/review note
    msft_rt = rts["MSFT"]
    assert msft_rt["mae_pct"] is None
    assert msft_rt["mfe_pct"] is None
    assert msft_rt["scorecard_id"] == "SC-2026-01"
    assert msft_rt["signal_id"] == 88
    assert msft_rt["review_note"]["reason_note"] == "严格按 T1 计划止盈离场"
    assert msft_rt["tags"] == ["纪律执行", "T1止盈"]
    assert msft_rt["chart_deep_link"].startswith("/stock/MSFT?tab=chart&replay_cutoff_utc=")

    # NVDA virtual deployment roundtrip clearly labeled
    nvda_rt = rts["NVDA"]
    assert nvda_rt["book_source"] == "virtual_deployment"
    assert nvda_rt["signal_id"] == 502


# ===========================================================================
# 5. Tightened Independent Ledger Verifier (Catches $1 Discrepancy & Empty DB)
# ===========================================================================


def test_independent_ledger_verifier_catches_one_dollar_fee_tamper_and_verifies_manual_book(
    isolated_stage7_db, tmp_path: Path
):
    client, _ = isolated_stage7_db

    # 1. Seed a valid EngineDeployment + a valid manual_imported A06 book
    db = SessionLocal()
    try:
        dep = EngineDeployment(
            name_zh="独立复算-精确校验",
            version_id=888001,
            mode="VIRTUAL_PAPER",
            universe_ref="custom",
            benchmark_symbol="QQQ",
            timeframe="1d",
            initial_capital=100_000.0,
            cash=98_999.0,  # 100000 - (100 * 10 + 1 fee)
            current_equity=99_999.0,  # 98999 cash + 1000 position
            peak_equity=100_000.0,
            status="RUNNING",
            guardian_state="HEALTHY",
        )
        db.add(dep)
        db.flush()
        dep_id = int(dep.id)
        db.add(
            EngineVirtualOrder(
                order_uid="STAGE7-VORD-1",
                deployment_id=dep_id,
                symbol="AAPL",
                market="US",
                side="BUY",
                signal_bar_date="2026-01-02",
                filled_bar_date="2026-01-03",
                desired_qty=100.0,
                filled_qty=100.0,
                reference_close_price=10.0,
                raw_open_price=10.0,
                fill_price=10.0,
                notional=1000.0,
                fee=1.0,
                status="FILLED",
            )
        )
        db.add(
            EngineVirtualPosition(
                deployment_id=dep_id,
                symbol="AAPL",
                market="US",
                currency="USD",
                quantity=100.0,
                avg_entry_price=10.01,
                last_price=10.0,
                market_value=1000.0,
                realized_pnl=0.0,
            )
        )
        db.commit()
    finally:
        db.close()

    acct = client.post(
        "/api/trading/accounts/manual",
        json={"name": "独立复算手工账本", "initial_cash": 1000.0, "currency": "USD"},
    ).json()["account"]
    aid = int(acct["id"])
    csv_a06 = (
        "external_fill_id,event_type,symbol,side,quantity,price,fee,currency,executed_at,split_ratio,note\n"
        "V-F1,TRADE,AAPL,BUY,5,100,1,USD,2026-01-02T14:30:00Z,,buy\n"
        "V-F2,TRADE,AAPL,SELL,2,103,1,USD,2026-01-05T14:30:00Z,,sell\n"
    )
    client.post(f"/api/trading/accounts/{aid}/import-csv", json={"csv_text": csv_a06, "mark_prices": {"AAPL": 102.0}})

    # Clean DB passes BOTH deployment and manual_imported checks
    ok_res = verify_ledger.verify()
    assert ok_res["ok"] is True, ok_res["checks"]
    assert ok_res["deployments"] == 1
    assert ok_res["manual_accounts"] == 1

    # 2. Tamper deployment cash by ONLY $1.00 (old tolerance max(1.0, 10.0) = $10 would silently pass!)
    db = SessionLocal()
    try:
        dep_row = db.query(EngineDeployment).filter_by(id=dep_id).one()
        dep_row.cash = 99_000.0  # +$1.00 phantom fee discrepancy!
        dep_row.current_equity = 100_000.0  # equity = cash + mv still matches so ONLY cash replay catches it!
        db.commit()
    finally:
        db.close()

    tampered = verify_ledger.verify(deployment_id=dep_id)
    assert tampered["ok"] is False
    codes = {c["code"] for c in tampered["checks"] if c["level"] == "FAIL"}
    assert "CASH_RECONCILIATION_FAILED" in codes

    # 3. Empty SQLite DB with 0 ledger tables MUST FAIL (never fake PASS!)
    empty_url = f"sqlite:///{tmp_path / 'truly_empty.sqlite3'}"
    prev_url = str(database.engine.url)
    try:
        database.rebind_database_engine(empty_url)
        empty_res = verify_ledger.verify()
        assert empty_res["ok"] is False
        empty_codes = {c["code"] for c in empty_res["checks"] if c["level"] == "FAIL"}
        assert "NO_LEDGER_TABLES" in empty_codes
    finally:
        database.rebind_database_engine(prev_url)
