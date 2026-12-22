"""Comprehensive regression suite for P0 pricing/matching, P1-A latency, P2-B local_paper scope,
P2-C healthz table count, P2-D slow-endpoint elimination, and PM #3 invalid-symbol fast-fail.
"""

from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import database
import main as app_main
import runtime_config as rt_cfg
from config import settings
from data_gateway.gateway import MarketDataGateway, QualityStatus
from models.bot import TradingBot
from models.trade import PortfolioHolding, SimulatedAccount
from models.trading import BrokerAccount, ExecutionOrder, RiskPolicy
from runtime_config import (
    get_runtime_config,
    invalidate_runtime_config_cache,
    update_runtime_config,
)
from security.local_auth import generate_local_session_token
from services import market_calendar
from trading import execution_service as exec_svc


def _setup_isolated_local_research(tmp_path, monkeypatch, db_name="p1_p2_test.db"):
    db_file = tmp_path / db_name
    database.rebind_database_engine(f"sqlite:///{db_file}")
    database.init_db()
    invalidate_runtime_config_cache()
    token = generate_local_session_token()
    monkeypatch.setenv("RUNTIME_MODE", "local_research")
    monkeypatch.setenv("LOCAL_SESSION_TOKEN", token)
    monkeypatch.setattr(settings, "LOCAL_SESSION_TOKEN", token)
    monkeypatch.setenv("QUANTPILOT_USER_DATA_DIR", str(tmp_path / "local_data"))
    monkeypatch.delenv("QUANTPILOT_SERVICE_SECRET", raising=False)
    headers = {"X-QuantPilot-Local-Token": token, "Origin": "http://127.0.0.1:3410"}
    return TestClient(app_main.app), headers


def _mock_live_quote(monkeypatch, prices: dict[str, float], quality: str = "REALTIME", status: str = "OK"):
    def _fake_get_quote(sym: str, force_refresh: bool = False):
        key = sym.strip().upper()
        px = prices.get(key)
        if px is None:
            return {
                "symbol": sym,
                "canonical_symbol": key,
                "price": 0.0,
                "quality_status": "UNAVAILABLE",
                "status": "UNAVAILABLE",
            }
        return {
            "symbol": sym,
            "canonical_symbol": key,
            "price": px,
            "quality_status": quality,
            "status": status,
            "currency": "USD",
            "market": "us_equity",
        }

    monkeypatch.setattr(exec_svc.gateway, "get_quote", _fake_get_quote)
    monkeypatch.setattr(exec_svc, "_estimate_20d_adv", lambda symbol: 10_000_000.0)


# =============================================================================
# P0: Authoritative Server-Side Pricing & Strict LocalPaper Limit Matching
# =============================================================================


def test_p0_limit_buy_below_market_and_sell_above_market_rest_and_cancel(tmp_path, monkeypatch):
    client, headers = _setup_isolated_local_research(tmp_path, monkeypatch, "p0_rest.db")
    _mock_live_quote(monkeypatch, {"NVDA": 180.0})

    # 1. Real frontend payload: BUY LIMIT at 50 (< market 180), reference_price=None -> SUBMITTED (resting!)
    r_buy_rest = client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 2,
            "limit_price": 50.0,
            "stop_loss_price": 45.0,
            "reference_price": None,
            "source": "MANUAL",
        },
        headers=headers,
    )
    assert r_buy_rest.status_code == 200, r_buy_rest.text
    buy_order = r_buy_rest.json()["order"]
    assert buy_order["status"] == "SUBMITTED"
    assert float(buy_order["filled_qty"] or 0.0) == 0.0
    assert float(buy_order["reference_price"]) == pytest.approx(180.0)

    # Verify cash was NOT deducted for resting limit order
    db = database.SessionLocal()
    try:
        acct = database.ensure_default_account(db)
        initial_cash = float(acct.cash)
        assert initial_cash == pytest.approx(100000.0)
    finally:
        db.close()

    # Cancel resting BUY LIMIT -> CANCELLED
    r_cancel_buy = client.post(f"/api/trading/orders/{buy_order['id']}/cancel", headers=headers)
    assert r_cancel_buy.status_code == 200, r_cancel_buy.text
    assert r_cancel_buy.json()["order"]["status"] == "CANCELLED"

    # 2. Buy 5 shares via MARKET at server market 180.0 so we have position to test SELL LIMIT
    r_mkt_buy = client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "MARKET",
            "quantity": 5,
            "limit_price": None,
            "stop_loss_price": 165.0,
            "reference_price": None,
        },
        headers=headers,
    )
    assert r_mkt_buy.status_code == 200, r_mkt_buy.text
    mkt_order = r_mkt_buy.json()["order"]
    assert mkt_order["status"] == "FILLED"
    # Unified execution_model US base slippage = 5 bps (0.0005)
    assert float(mkt_order["filled_avg_price"]) == pytest.approx(round(180.0 * 1.0005, 6))

    # 3. SELL LIMIT at 300 (> market 180), reference_price=None -> SUBMITTED (resting!)
    r_sell_rest = client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "NVDA",
            "side": "SELL",
            "order_type": "LIMIT",
            "quantity": 5,
            "limit_price": 300.0,
            "reference_price": None,
        },
        headers=headers,
    )
    assert r_sell_rest.status_code == 200, r_sell_rest.text
    sell_order = r_sell_rest.json()["order"]
    assert sell_order["status"] == "SUBMITTED"
    assert float(sell_order["filled_qty"] or 0.0) == 0.0

    # Cancel resting SELL LIMIT -> CANCELLED, position untouched (still 5)
    r_cancel_sell = client.post(f"/api/trading/orders/{sell_order['id']}/cancel", headers=headers)
    assert r_cancel_sell.status_code == 200, r_cancel_sell.text
    assert r_cancel_sell.json()["order"]["status"] == "CANCELLED"

    db = database.SessionLocal()
    try:
        holding = db.query(PortfolioHolding).filter_by(symbol="NVDA").first()
        assert holding is not None and float(holding.quantity) == pytest.approx(5.0)
    finally:
        db.close()


def test_p0_marketable_limits_fill_at_server_market_plus_slippage_never_breaching_limit(tmp_path, monkeypatch):
    client, headers = _setup_isolated_local_research(tmp_path, monkeypatch, "p0_fill.db")
    _mock_live_quote(monkeypatch, {"NVDA": 180.0})

    # 1. Marketable BUY LIMIT (limit 200 >= market 180) -> fills at 180 * 1.0003 = 180.054, NOT 200!
    r_buy_wide = client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 2,
            "limit_price": 200.0,
            "stop_loss_price": 170.0,
            "reference_price": None,
        },
        headers=headers,
    )
    assert r_buy_wide.status_code == 200, r_buy_wide.text
    o1 = r_buy_wide.json()["order"]
    assert o1["status"] == "FILLED"
    # Unified execution_model US base slippage = 5 bps -> 180 * 1.0005 = 180.09
    assert float(o1["filled_avg_price"]) == pytest.approx(180.09, abs=1e-6)
    assert float(o1["filled_avg_price"]) != pytest.approx(200.0)
    assert float(o1["filled_avg_price"]) <= 200.0

    # 2. Tight BUY LIMIT (limit 180.02 >= market 180, slippage would push to 180.054) -> capped at 180.02!
    r_buy_tight = client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 2,
            "limit_price": 180.02,
            "stop_loss_price": 170.0,
            "reference_price": None,
        },
        headers=headers,
    )
    assert r_buy_tight.status_code == 200, r_buy_tight.text
    o2 = r_buy_tight.json()["order"]
    assert o2["status"] == "FILLED"
    assert float(o2["filled_avg_price"]) == pytest.approx(180.02, abs=1e-6)
    assert float(o2["filled_avg_price"]) <= 180.02

    # 3. Marketable SELL LIMIT (limit 160 <= market 180) -> fills at 180 * 0.9997 = 179.946, NOT 160!
    r_sell_wide = client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "NVDA",
            "side": "SELL",
            "order_type": "LIMIT",
            "quantity": 2,
            "limit_price": 160.0,
            "reference_price": None,
        },
        headers=headers,
    )
    assert r_sell_wide.status_code == 200, r_sell_wide.text
    o3 = r_sell_wide.json()["order"]
    assert o3["status"] == "FILLED"
    # Unified execution_model US base slippage = 5 bps -> 180 * 0.9995 = 179.91
    assert float(o3["filled_avg_price"]) == pytest.approx(179.91, abs=1e-6)
    assert float(o3["filled_avg_price"]) != pytest.approx(160.0)
    assert float(o3["filled_avg_price"]) >= 160.0

    # 4. Tight SELL LIMIT (limit 179.98 <= market 180, slippage would push to 179.946) -> floored at 179.98!
    r_sell_tight = client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "NVDA",
            "side": "SELL",
            "order_type": "LIMIT",
            "quantity": 2,
            "limit_price": 179.98,
            "reference_price": None,
        },
        headers=headers,
    )
    assert r_sell_tight.status_code == 200, r_sell_tight.text
    o4 = r_sell_tight.json()["order"]
    assert o4["status"] == "FILLED"
    assert float(o4["filled_avg_price"]) == pytest.approx(179.98, abs=1e-6)
    assert float(o4["filled_avg_price"]) >= 179.98


def test_p0_forged_client_reference_price_and_stale_or_missing_quote_rejected(tmp_path, monkeypatch):
    client, headers = _setup_isolated_local_research(tmp_path, monkeypatch, "p0_reject.db")
    _mock_live_quote(monkeypatch, {"NVDA": 180.0})

    # 1. Forged MARKET BUY reference_price=1.0 vs server 180.0 -> 400 REFERENCE_PRICE_DEVIATION_EXCEEDED
    r_forged_mkt = client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "MARKET",
            "quantity": 1,
            "reference_price": 1.0,
        },
        headers=headers,
    )
    assert r_forged_mkt.status_code == 400, r_forged_mkt.text
    assert r_forged_mkt.json()["code"] == "REFERENCE_PRICE_DEVIATION_EXCEEDED"

    # 2. Forged LIMIT BUY limit_price=50 with reference_price=50 vs server 180.0 -> 400 REFERENCE_PRICE_DEVIATION_EXCEEDED
    r_forged_lim = client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 1,
            "limit_price": 50.0,
            "reference_price": 50.0,
        },
        headers=headers,
    )
    assert r_forged_lim.status_code == 400, r_forged_lim.text
    assert r_forged_lim.json()["code"] == "REFERENCE_PRICE_DEVIATION_EXCEEDED"

    # 3. STALE server quote -> 503 MARKET_QUOTE_STALE, 0 orders created
    _mock_live_quote(monkeypatch, {"NVDA": 180.0}, quality="STALE", status="STALE")
    r_stale = client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "MARKET",
            "quantity": 1,
            "reference_price": None,
        },
        headers=headers,
    )
    assert r_stale.status_code == 503, r_stale.text
    assert r_stale.json()["code"] == "MARKET_QUOTE_STALE"

    # 4. UNAVAILABLE server quote -> 503 MARKET_QUOTE_UNAVAILABLE, NEVER falls back to limit_price
    _mock_live_quote(monkeypatch, {})
    r_unavail = client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 1,
            "limit_price": 180.0,
            "reference_price": None,
        },
        headers=headers,
    )
    assert r_unavail.status_code == 503, r_unavail.text
    assert r_unavail.json()["code"] == "MARKET_QUOTE_UNAVAILABLE"

    # 5. Quote timeout exception -> 503 MARKET_QUOTE_UNAVAILABLE
    monkeypatch.setattr(exec_svc.gateway, "get_quote", lambda *a, **kw: (_ for _ in ()).throw(TimeoutError("upstream timeout")))
    r_timeout = client.post(
        "/api/trading/orders/intent",
        json={"symbol": "NVDA", "side": "BUY", "order_type": "MARKET", "quantity": 1},
        headers=headers,
    )
    assert r_timeout.status_code == 503, r_timeout.text
    assert r_timeout.json()["code"] == "MARKET_QUOTE_UNAVAILABLE"

    # Confirm ZERO orders were persisted across all 5 rejections
    db = database.SessionLocal()
    try:
        assert db.query(ExecutionOrder).count() == 0
    finally:
        db.close()


# =============================================================================
# P2-B: local_paper Scope Isolation, Kill-Switch Scoping, Idempotency & Reconciliation
# =============================================================================


def test_p2b_local_paper_scope_and_kill_switch_isolation(tmp_path, monkeypatch):
    client, headers = _setup_isolated_local_research(tmp_path, monkeypatch, "p2b_scope.db")
    _mock_live_quote(monkeypatch, {"AAPL": 200.0})

    # Seed non-local_paper accounts & a LIVE resting order + RUNNING live bot directly in DB
    db = database.SessionLocal()
    try:
        exec_svc._ensure_defaults(db)
        live_acct = BrokerAccount(
            name="OKX Live",
            broker="okx",
            environment="LIVE",
            access_mode="TRADE_ENABLED",
            status="CONNECTED",
        )
        testnet_paper_acct = BrokerAccount(
            name="Local Testnet",
            broker="local_paper",
            environment="TESTNET",
            access_mode="TRADE_ENABLED",
            status="CONNECTED",
        )
        db.add_all([live_acct, testnet_paper_acct])
        db.commit()
        db.refresh(live_acct)
        db.refresh(testnet_paper_acct)

        live_order = ExecutionOrder(
            client_order_id="LIVE-ORDER-KEEP-1",
            account_id=live_acct.id,
            broker="okx",
            environment="LIVE",
            symbol="BTC-USDT",
            market="crypto",
            side="BUY",
            order_type="LIMIT",
            quantity=0.1,
            limit_price=50000.0,
            reference_price=60000.0,
            currency="USD",
            status="SUBMITTED",
        )
        live_pending = ExecutionOrder(
            client_order_id="LIVE-PENDING-KEEP-2",
            account_id=live_acct.id,
            broker="okx",
            environment="LIVE",
            symbol="BTC-USDT",
            market="crypto",
            side="BUY",
            order_type="LIMIT",
            quantity=0.1,
            limit_price=50000.0,
            reference_price=60000.0,
            currency="USD",
            status="PENDING_CONFIRM",
        )
        live_bot = TradingBot(
            name="Live Guarded Bot",
            account_id=live_acct.id,
            strategy_id="ma_trend_cross",
            symbols_json='["BTC-USDT"]',
            status="RUNNING",
        )
        policy = db.query(RiskPolicy).first()
        policy.execution_mode = "SEMI_AUTO"
        db.add_all([live_order, live_pending, live_bot])
        db.commit()
        live_acct_id = live_acct.id
        testnet_acct_id = testnet_paper_acct.id
        live_order_id = live_order.id
        live_pending_id = live_pending.id
        live_bot_id = live_bot.id
    finally:
        db.close()

    # 1. Forbidden non-local_paper / TESTNET / LIVE targets MUST return 403 LOCAL_ADMIN_FORBIDDEN
    for url, payload in (
        (
            "/api/trading/orders/intent",
            {"account_id": live_acct_id, "symbol": "AAPL", "side": "BUY", "order_type": "MARKET", "quantity": 1},
        ),
        (
            "/api/trading/orders/intent",
            {"account_id": testnet_acct_id, "symbol": "AAPL", "side": "BUY", "order_type": "MARKET", "quantity": 1},
        ),
        (f"/api/trading/orders/{live_pending_id}/confirm", {}),
        (f"/api/trading/orders/{live_order_id}/cancel", {}),
        ("/api/trading/kill-switch", {"active": True, "scope": "live"}),
        ("/api/trading/kill-switch", {"active": True, "broker": "okx"}),
        ("/api/trading/kill-switch", {"active": True, "account_id": live_acct_id}),
        ("/api/trading/accounts/1/sync", {}),
        ("/api/trading/orders/reconcile", {}),
        ("/api/trading/onchain/assets", {"symbol": "SOL", "chain": "solana", "contract_address": "So111"}),
    ):
        resp = client.post(url, json=payload, headers=headers)
        assert resp.status_code == 403, f"Expected 403 on {url} ({payload}), got {resp.status_code}: {resp.text}"
        assert resp.json()["code"] == "LOCAL_ADMIN_FORBIDDEN"

    # 2. Create resting local_paper order, then activate local_paper kill-switch
    r_rest = client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "AAPL",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 1,
            "limit_price": 100.0,
            "stop_loss_price": 90.0,
        },
        headers=headers,
    )
    assert r_rest.status_code == 200, r_rest.text
    paper_oid = r_rest.json()["order"]["id"]
    if r_rest.json()["order"]["status"] == "PENDING_CONFIRM":
        r_cf = client.post(f"/api/trading/orders/{paper_oid}/confirm", headers=headers)
        assert r_cf.status_code == 200, r_cf.text
        assert r_cf.json()["order"]["status"] == "SUBMITTED"
    else:
        assert r_rest.json()["order"]["status"] == "SUBMITTED"

    r_ks_on = client.post(
        "/api/trading/kill-switch",
        json={"active": True, "scope": "local_paper", "reason": "paper halt", "cancel_open_orders": True},
        headers=headers,
    )
    assert r_ks_on.status_code == 200, r_ks_on.text
    assert r_ks_on.json()["scope"]["local_paper_only"] is True
    assert r_ks_on.json()["scope"]["halts_running_bots"] is False

    # Verify paper order cancelled, while LIVE order, LIVE bot, and policy.execution_mode are UNTOUCHED!
    db = database.SessionLocal()
    try:
        assert db.query(ExecutionOrder).filter_by(id=paper_oid).first().status == "CANCELLED"
        assert db.query(ExecutionOrder).filter_by(id=live_order_id).first().status == "SUBMITTED"
        assert db.query(TradingBot).filter_by(id=live_bot_id).first().status == "RUNNING"
        assert db.query(RiskPolicy).first().execution_mode == "SEMI_AUTO"
    finally:
        db.close()

    # Deactivate local_paper kill-switch -> succeeds and still leaves LIVE untouched
    r_ks_off = client.post(
        "/api/trading/kill-switch",
        json={"active": False, "scope": "local_paper", "reason": "resume paper"},
        headers=headers,
    )
    assert r_ks_off.status_code == 200, r_ks_off.text
    assert r_ks_off.json()["policy"]["kill_switch_active"] is False


def test_p2b_idempotent_retry_concurrent_vs_distinct_orders_and_reconciliation(tmp_path, monkeypatch):
    client, headers = _setup_isolated_local_research(tmp_path, monkeypatch, "p2b_idemp.db")
    _mock_live_quote(monkeypatch, {"AAPL": 200.0})

    # 1. Concurrent duplicate submissions with SAME client_order_id -> strictly 1 order & 1 fill
    same_cid = "QP-CONCURRENT-DUP-001"
    payload = {
        "client_order_id": same_cid,
        "symbol": "AAPL",
        "side": "BUY",
        "order_type": "MARKET",
        "quantity": 3,
        "stop_loss_price": 180.0,
    }

    def _fire():
        return client.post("/api/trading/orders/intent", json=payload, headers=headers)

    with ThreadPoolExecutor(max_workers=4) as pool:
        resps = [f.result() for f in [pool.submit(_fire) for _ in range(4)]]
    assert all(r.status_code == 200 for r in resps)
    order_ids = {r.json()["order"]["id"] for r in resps}
    assert len(order_ids) == 1
    assert sum(1 for r in resps if not r.json()["duplicate"]) == 1
    assert sum(1 for r in resps if r.json()["duplicate"]) == 3

    # 2. Distinct new independent order with identical (symbol, side, order_type, quantity) -> accepted as 2nd order!
    r_indep = client.post(
        "/api/trading/orders/intent",
        json={
            "client_order_id": "QP-INDEP-NEW-002",
            "symbol": "AAPL",
            "side": "BUY",
            "order_type": "MARKET",
            "quantity": 3,
            "stop_loss_price": 180.0,
        },
        headers=headers,
    )
    assert r_indep.status_code == 200, r_indep.text
    assert r_indep.json()["duplicate"] is False
    assert r_indep.json()["order"]["id"] not in order_ids
    assert r_indep.json()["order"]["status"] == "FILLED"

    # 3. Verify cash + holdings reconciliation matches exact 2 fills (total 6 shares)
    # Unified execution_model US: 5 bps slippage, max($1, 2 bps) commission
    fill_px = round(200.0 * 1.0005, 6)
    each_notional = round(fill_px * 3.0, 4)
    each_fee = round(max(each_notional * 0.0002, 1.0), 4)
    expected_cash = round(100000.0 - 2 * (each_notional + each_fee), 4)

    db = database.SessionLocal()
    try:
        assert db.query(ExecutionOrder).filter_by(symbol="AAPL", status="FILLED").count() == 2
        sim_acct = database.ensure_default_account(db)
        holding = db.query(PortfolioHolding).filter_by(symbol="AAPL").first()
        assert float(holding.quantity) == pytest.approx(6.0)
        assert float(sim_acct.cash) == pytest.approx(expected_cash, abs=0.01)
    finally:
        db.close()


# =============================================================================
# P1-A: runtime_config caching, market_calendar dedup, workbench pulse batching
# =============================================================================


def test_p1a_runtime_config_ddl_once_cached_and_invalidated(tmp_path):
    db_file = tmp_path / "p1a_cfg.db"
    database.rebind_database_engine(f"sqlite:///{db_file}")
    database.init_db()
    invalidate_runtime_config_cache()

    with patch.object(database.Base.metadata, "create_all", wraps=database.Base.metadata.create_all) as spy_ddl:
        c1 = get_runtime_config()
        c2 = get_runtime_config()
        c3 = get_runtime_config()
        assert c1 == c2 == c3
        # Already initialized on this engine or called at most once
        assert spy_ddl.call_count <= 1

    # Write invalidates cache immediately
    update_runtime_config({"decision_thresholds": {"l2_min_investment": 77.0}})
    assert get_runtime_config()["decision_thresholds"]["l2_min_investment"] == 77.0
    update_runtime_config({"decision_thresholds": {"l2_min_investment": 65.0}})
    assert get_runtime_config()["decision_thresholds"]["l2_min_investment"] == 65.0


def test_p1a_market_calendar_single_runtime_config_read():
    calls = 0
    orig = rt_cfg.get_runtime_config

    def _counted():
        nonlocal calls
        calls += 1
        return orig()

    with patch.object(rt_cfg, "get_runtime_config", side_effect=_counted):
        res = market_calendar.get_all_live_market_sessions()
        assert len(res) == 4
        assert calls == 1


# =============================================================================
# P2-C: /healthz and /api/settings/health real table count (SQLite, PG, error->null)
# =============================================================================


def test_p2c_query_database_table_count_sqlite_pg_and_error():
    class _FakeResult:
        def __init__(self, val):
            self._val = val

        def scalar(self):
            return self._val

        def fetchone(self):
            return (self._val,)

    class _FakePgConn:
        def exec_driver_sql(self, sql, *a, **kw):
            assert "information_schema.tables" in sql
            assert "BASE TABLE" in sql
            return _FakeResult(65)

    class _BrokenConn:
        def exec_driver_sql(self, *a, **kw):
            raise RuntimeError("connection dropped")

    assert database.query_database_table_count(_FakePgConn(), "postgresql") == 65
    assert database.query_database_table_count(_BrokenConn(), "postgresql") is None

    # Live SQLite check
    with database.engine.connect() as conn:
        cnt = database.query_database_table_count(conn, "sqlite")
        assert isinstance(cnt, int) and cnt >= 20


# =============================================================================
# PM #3: Invalid / Nonexistent Symbol Fast-Fail & Negative Cache (Never Fabricate)
# =============================================================================


def test_pm3_invalid_symbol_fast_fails_without_bar_chain_or_fake_price(monkeypatch):
    gw = MarketDataGateway()
    gw.cache.clear()
    tried_quotes = []
    bar_chain_called = []

    def _fake_dispatch(prov_name, ident):
        tried_quotes.append(prov_name)
        raise RuntimeError(f"{prov_name}: 404 symbol not found")

    monkeypatch.setattr(gw, "_dispatch_quote_provider", _fake_dispatch)
    monkeypatch.setattr(
        gw,
        "_fetch_live_bars_chain",
        lambda *a, **kw: (bar_chain_called.append(True), (None, ["should_not_run"]))[1],
    )
    monkeypatch.setattr(gw, "_get_quote_from_db", lambda *a, **kw: None)
    monkeypatch.setattr(gw, "_load_bars_from_db", lambda *a, **kw: ([], None))

    q1 = gw.get_quote("ZXQWK", force_refresh=False)
    assert q1["quality_status"] == QualityStatus.UNAVAILABLE
    assert q1["price"] == 0.0
    # Stopped immediately on authoritative not-found (<=2 providers) and skipped Tier-2 bar chain!
    first_count = len(tried_quotes)
    assert 1 <= first_count <= 2
    assert bar_chain_called == []

    # Second non-refresh request hits short negative cache immediately (0 extra provider calls)
    q2 = gw.get_quote("ZXQWK", force_refresh=False)
    assert q2["quality_status"] == QualityStatus.UNAVAILABLE
    assert q2["price"] == 0.0
    assert q2["cache_hit"] is True
    assert len(tried_quotes) == first_count

    # Explicit force_refresh=True bypasses negative cache and probes fresh (still fast-fails)
    q3 = gw.get_quote("ZXQWK", force_refresh=True)
    assert q3["quality_status"] == QualityStatus.UNAVAILABLE
    assert q3["price"] == 0.0
    assert len(tried_quotes) == first_count * 2
    assert bar_chain_called == []


# =============================================================================
# Neon PG WAN Pooling, Read-Only Guard & Projected Public Snapshot Regression
# =============================================================================


def test_neon_pool_policy_uses_queue_pool_for_local_research_and_null_pool_for_cloud(monkeypatch):
    import sys
    from importlib.util import find_spec
    from types import SimpleNamespace

    from sqlalchemy.pool import NullPool, QueuePool

    if find_spec("psycopg2") is None:
        # Only supply DB-API metadata. SQLAlchemy must construct both real pools offline.
        driver = SimpleNamespace(paramstyle="pyformat", __version__="2.9.0", extras=SimpleNamespace())
        monkeypatch.setitem(sys.modules, "psycopg2", driver)

    neon_url = "postgresql://user:pass@ep-example-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require"

    monkeypatch.delenv("DB_USE_NULL_POOL", raising=False)
    monkeypatch.setenv("RUNTIME_MODE", "local_research")
    eng_local, is_sq_local = database._create_configured_engine(neon_url)
    try:
        assert is_sq_local is False
        assert isinstance(eng_local.pool, QueuePool)
        assert not isinstance(eng_local.pool, NullPool)
    finally:
        eng_local.dispose()

    monkeypatch.setenv("RUNTIME_MODE", "cloud")
    eng_cloud, is_sq_cloud = database._create_configured_engine(neon_url)
    try:
        assert is_sq_cloud is False
        assert isinstance(eng_cloud.pool, NullPool)
    finally:
        eng_cloud.dispose()


def test_missing_postgresql_driver_cannot_silently_redirect_to_sqlite(monkeypatch):
    import sys

    monkeypatch.setitem(sys.modules, "psycopg2", None)
    with pytest.raises(RuntimeError, match="psycopg2-binary"):
        database._create_configured_engine("postgresql://example.invalid/test")


def test_read_only_guard_blocks_write_sql_and_skips_bar_upsert(monkeypatch, tmp_path):
    from sqlalchemy import create_engine

    db_file = tmp_path / "ro_guard_test.db"
    eng = create_engine(f"sqlite:///{db_file}", future=True)
    database._attach_pg_read_only_guard(eng)
    try:
        with eng.connect() as conn:
            assert conn.exec_driver_sql("SELECT 1").scalar() == 1
            for forbidden_sql in (
                "CREATE TABLE t (id INT)",
                "INSERT INTO t VALUES (1)",
                "UPDATE t SET id = 2",
                "DELETE FROM t",
                "DROP TABLE t",
            ):
                with pytest.raises(RuntimeError, match="QP_DB_READ_ONLY_GUARD blocked"):
                    conn.exec_driver_sql(forbidden_sql)
    finally:
        eng.dispose()

    monkeypatch.setenv("QP_DB_READ_ONLY_GUARD", "1")
    gw = MarketDataGateway()
    written = gw._upsert_bars_to_db(
        "NVDA",
        [{"date": "2026-12-01", "open": 100.0, "high": 105.0, "low": 99.0, "close": 104.0, "volume": 1000}],
    )
    assert written == 0


def test_safe_public_daily_brief_summary_uses_projected_columns(tmp_path, monkeypatch):
    from datetime import datetime, timezone
    from models.signal import DailyBrief
    from storage.edge_snapshot import _safe_public_daily_brief_summary

    _setup_isolated_local_research(tmp_path, monkeypatch, "daily_brief_proj.db")
    with database.SessionLocal() as db:
        db.add(
            DailyBrief(
                date_str="2026-12-08",
                full_markdown="# 每日投研简报\n\n" + ("A" * 5000),
                report_json='{"huge": true}',
                html_body="<html>huge</html>",
                generated_at=datetime(2026, 12, 8, 0, 0, 0, tzinfo=timezone.utc).replace(tzinfo=None),
            )
        )
        db.commit()

    summary = _safe_public_daily_brief_summary()
    assert summary["available"] is True
    assert summary["report_date"] == "2026-12-08"
    assert len(summary["summary_markdown"]) == 4000
    assert summary["delivery_status"] == "IN_APP_ONLY"


def test_watchlist_pagination_preserves_full_order_and_pulse_window_metadata(tmp_path, monkeypatch):
    from intelligence import workbench_service

    _setup_isolated_local_research(tmp_path, monkeypatch, "watchlist_pagination.db")
    symbols = [f"TEST{i:03d}.US" for i in range(65)]
    raw_items = [
        {
            "symbol": sym,
            "canonical_symbol": sym,
            "name": f"Stock {i}",
            "market": "us_equity",
            "group": "AI" if i < 20 else "Core",
            "pinned": i in (50, 60),
            "pending": True,
        }
        for i, sym in enumerate(symbols)
    ]
    workbench_service._persist_watchlist(raw_items)

    # First page + pulse window metadata
    page0 = workbench_service.get_watchlist_page(offset=0, limit=15)
    assert page0["total_count"] == 65
    assert page0["loaded_count"] == 15
    assert page0["offset"] == 0
    assert page0["limit"] == 15
    assert page0["has_more"] is True

    # Walk all subsequent pages and verify exact 65/65 order preservation
    collected = [it["canonical_symbol"] for it in page0["items"]]
    offset = 15
    while offset < page0["total_count"]:
        pg = workbench_service.get_watchlist_page(offset=offset, limit=20)
        collected.extend(it["canonical_symbol"] for it in pg["items"])
        offset += len(pg["items"])
        if not pg["has_more"]:
            break
    assert collected == symbols

    # Pulse with watchlist_limit returns window + pinned + accurate next_offset/total_count
    monkeypatch.setattr(
        workbench_service.gateway,
        "get_quotes_batch",
        lambda syms, **kw: {s: {"symbol": s, "price": 100.0, "change_percent": 1.0, "quality_status": "LIVE"} for s in syms},
    )
    pulse = workbench_service.get_workbench_pulse(refresh=True, watchlist_limit=15)
    wl_meta = pulse["watchlist"]
    assert wl_meta["total_count"] == 65
    assert wl_meta["next_offset"] == 15
    assert wl_meta["has_more"] is True
    assert wl_meta["loaded_count"] >= 15
    # Top 15 items keep exact original order
    pulse_syms = [it["canonical_symbol"] for it in wl_meta["items"]]
    assert pulse_syms[:15] == symbols[:15]
    # Pinned items past window are surfaced on first paint, while walking from next_offset reaches all 65 cleanly
    assert "TEST050.US" in pulse_syms and "TEST060.US" in pulse_syms
    seen = list(pulse_syms)
    seen_set = set(seen)
    off = wl_meta["next_offset"]
    while off < wl_meta["total_count"]:
        pg = workbench_service.get_watchlist_page(offset=off, limit=20)
        for it in pg["items"]:
            sym = it["canonical_symbol"]
            if sym not in seen_set:
                seen_set.add(sym)
                seen.append(sym)
        off += len(pg["items"])
        if not pg["has_more"]:
            break
    assert len(seen) == 65
    assert set(seen) == set(symbols)


def test_read_only_sql_guard_rejects_write_statements():
    for bad_sql in (
        "INSERT INTO app_settings VALUES ('k', '{}')",
        "UPDATE app_settings SET value_json = '{}'",
        "DELETE FROM app_settings",
        "CREATE TABLE foo (id int)",
        "DROP TABLE app_settings",
        "ALTER TABLE app_settings ADD COLUMN x text",
        "WITH x AS (SELECT 1) DELETE FROM app_settings",
    ):
        with pytest.raises(RuntimeError, match="QP_DB_READ_ONLY_GUARD"):
            database._assert_read_only_sql(bad_sql)

    # Valid read-only SELECT / WITH queries pass cleanly
    database._assert_read_only_sql("SELECT 1")
    database._assert_read_only_sql("WITH cte AS (SELECT 1) SELECT * FROM cte WHERE ref = 'pool:cn'")


def test_market_calendar_extra_holidays_avoids_blocking_db_load(monkeypatch):
    import runtime_config
    from services import market_calendar

    load_called = {"count": 0}

    def _forbid_db_load(*args, **kwargs):
        load_called["count"] += 1
        raise AssertionError("market_calendar must not trigger blocking DB load_runtime_config()")

    monkeypatch.setattr(runtime_config, "load_runtime_config", _forbid_db_load)
    monkeypatch.setattr(
        runtime_config,
        "get_cached_runtime_config",
        lambda: {"market_holidays": {"US": ["2026-12-25"]}},
    )
    holidays = market_calendar._extra_holidays_map()
    assert load_called["count"] == 0
    assert "2026-12-25" in holidays.get("US", set())


def test_ensure_daily_report_tables_skips_ddl_under_read_only_guard(tmp_path, monkeypatch):
    from decision import daily_report

    _setup_isolated_local_research(tmp_path, monkeypatch, "ro_daily_report.db")
    monkeypatch.setenv("QP_DB_READ_ONLY_GUARD", "1")
    daily_report._daily_report_tables_ready_engine_id = None

    create_calls = {"count": 0}
    orig_create_all = database.Base.metadata.create_all

    def _spy_create_all(*args, **kwargs):
        create_calls["count"] += 1
        return orig_create_all(*args, **kwargs)

    monkeypatch.setattr(database.Base.metadata, "create_all", _spy_create_all)
    daily_report.ensure_daily_report_tables()
    assert create_calls["count"] == 0
