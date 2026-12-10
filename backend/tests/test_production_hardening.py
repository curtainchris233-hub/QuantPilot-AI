"""PR #8 Tests: Decimal Quantizer, Graduated Drawdown Halving, Gross/ADV Limits, Venue Reconciliation, TTL Expiry, Composable Protections & Live Scorecard t-stat."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from database import SessionLocal, ensure_bot_tables, ensure_default_account, ensure_trading_tables
from main import app
from models.bot import BotRunLog, TradingBot
from models.trade import PortfolioHolding, SimulatedOrder
from models.trading import AccountSnapshot, BrokerAccount, ExecutionOrder, RiskPolicy
from trading.brokers.base import BrokerAdapterError, OrderRequest, retry_readonly
from trading.execution_service import (
    confirm_pending_order,
    create_broker_account,
    expire_stale_pending_orders,
    reconcile_open_orders,
    set_adapter_http_client_factory,
    submit_order_intent,
    update_risk_policy,
)
from trading.journal import get_trade_journal
import trading.execution_service as execution_service_module
from trading.protections import (
    evaluate_low_profit_symbol_guard,
    evaluate_protections,
    evaluate_stoploss_guard,
    get_protections_status,
)
from trading.quantizer import (
    floor_to_step,
    hkex_price_tick,
    quantize_order_price,
    quantize_order_quantity,
    round_to_tick,
    validate_market_order_rules,
)
from trading.risk_guard import RiskGuard


@pytest.fixture(autouse=True)
def _clean_hardening_tables(monkeypatch, tmp_path):
    monkeypatch.setenv("QUANTPILOT_VAULT_KEY_PATH", str(tmp_path / "hardening_vault.key"))
    monkeypatch.delenv("QUANTPILOT_MASTER_KEY", raising=False)
    monkeypatch.setattr(execution_service_module, "_estimate_20d_adv", lambda symbol: 10_000_000.0)
    ensure_trading_tables()
    ensure_bot_tables()
    db = SessionLocal()
    try:
        db.query(BotRunLog).delete()
        db.query(TradingBot).delete()
        db.query(ExecutionOrder).delete()
        db.query(AccountSnapshot).delete()
        db.query(BrokerAccount).delete()
        db.query(RiskPolicy).delete()
        db.query(SimulatedOrder).delete()
        db.query(PortfolioHolding).delete()
        acct = ensure_default_account(db)
        acct.cash = 100000.0
        acct.starting_cash = 100000.0
        db.commit()
    finally:
        db.close()
    yield
    set_adapter_http_client_factory(None)


def test_decimal_quantizer_a_share_hk_us_and_crypto():
    # Exact Decimal precision without IEEE-754 drift
    assert floor_to_step(0.30009, 0.0001) == 0.3
    assert round_to_tick(10.015, 0.01) == 10.02

    # A-share 100-share BUY board lot & T+1 sell rule
    assert quantize_order_quantity(289.9, "a_share", "BUY") == 200.0
    assert quantize_order_quantity(99.0, "a_share", "BUY") == 0.0
    ok_odd, detail_odd, _ = validate_market_order_rules(
        market="a_share", side="BUY", quantity=150, reference_price=20.0
    )
    assert not ok_odd and "100 股" in detail_odd

    ok_t1_block, detail_t1, _ = validate_market_order_rules(
        market="a_share",
        side="SELL",
        quantity=200,
        reference_price=20.0,
        existing_symbol_qty=200,
        same_day_bought_qty=200,
    )
    assert not ok_t1_block and "T+1" in detail_t1

    ok_t1_allow, _, _ = validate_market_order_rules(
        market="a_share",
        side="SELL",
        quantity=100,
        reference_price=20.0,
        existing_symbol_qty=300,
        same_day_bought_qty=200,
    )
    assert ok_t1_allow

    # HKEX tiered spread table
    assert hkex_price_tick(0.20) == 0.001
    assert hkex_price_tick(15.0) == 0.02
    assert hkex_price_tick(55.0) == 0.05
    assert hkex_price_tick(380.0) == 0.20
    assert quantize_order_price(380.13, "hk_equity") == 380.2

    # Crypto spot min_notional ($10)
    ok_small_crypto, detail_small, _ = validate_market_order_rules(
        market="crypto", side="BUY", quantity=0.0001, reference_price=50000.0  # $5 < $10
    )
    assert not ok_small_crypto and "MIN_NOTIONAL" in detail_small
    ok_valid_crypto, _, _ = validate_market_order_rules(
        market="crypto", side="BUY", quantity=0.001, reference_price=50000.0  # $50 >= $10
    )
    assert ok_valid_crypto


def test_graduated_drawdown_halving_gross_exposure_and_adv(monkeypatch):
    # Validate halve_drawdown_pct < max_total_drawdown_pct invariant
    with pytest.raises(ValueError, match="halve_drawdown_pct"):
        update_risk_policy({"halve_drawdown_pct": 10.0, "max_total_drawdown_pct": 10.0})

    policy = update_risk_policy(
        {
            "halve_drawdown_pct": 5.0,
            "max_total_drawdown_pct": 10.0,
            "max_gross_exposure_pct": 90.0,
            "max_adv_pct": 2.0,
        }
    )

    req = OrderRequest(
        client_order_id="TEST-DD-1",
        symbol="AAPL",
        market="us_equity",
        side="BUY",
        order_type="MARKET",
        quantity=10.0,
        reference_price=100.0,
        stop_loss_price=95.0,
    )

    # 1) Peak 100k, current 94k -> 6% drawdown (>= 5% halve, < 10% kill) -> allowed with 0.5x clamp!
    ev_half = RiskGuard.evaluate(
        order_req=req,
        account_broker="local_paper",
        account_environment="PAPER",
        account_access_mode="TRADE_ENABLED",
        policy=policy,
        current_equity=94000.0,
        peak_equity=100000.0,
        total_holdings_value=20000.0,
        avg_daily_volume=500000.0,
    )
    assert ev_half.allowed is True
    assert ev_half.auto_trigger_kill_switch is False
    assert ev_half.size_multiplier == 0.5
    assert any(c["limit"] == "halve_drawdown_pct" for c in ev_half.clamps)

    # 2) Gross exposure exceeds 90% cap -> rejected
    ev_gross = RiskGuard.evaluate(
        order_req=req,
        account_broker="local_paper",
        account_environment="PAPER",
        account_access_mode="TRADE_ENABLED",
        policy=policy,
        current_equity=100000.0,
        peak_equity=100000.0,
        total_holdings_value=89500.0,  # + 1000 = 90.5% > 90%
    )
    assert ev_gross.allowed is False
    assert any(c.rule == "max_gross_exposure_pct" and not c.passed for c in ev_gross.checks)

    # 3) ADV liquidity cap exceeded -> rejected (10 / 200 = 5% > 2%)
    ev_adv = RiskGuard.evaluate(
        order_req=req,
        account_broker="local_paper",
        account_environment="PAPER",
        account_access_mode="TRADE_ENABLED",
        policy=policy,
        current_equity=100000.0,
        peak_equity=100000.0,
        avg_daily_volume=200.0,
    )
    assert ev_adv.allowed is False
    assert any(c.rule == "max_adv_pct" and not c.passed for c in ev_adv.checks)

    # 4) End-to-end submit_order_intent actually halves quantity when account snapshot shows -6% drawdown
    db = SessionLocal()
    try:
        # Ensure local_paper account exists and seed peak=100k, current=94k snapshots
        submit_init = get_protections_status()
        assert submit_init["active_count"] == 0
        from trading.execution_service import _ensure_defaults

        local_acct, _ = _ensure_defaults(db)
        t0 = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=2)
        t1 = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=10)
        db.add(
            AccountSnapshot(
                account_id=local_acct.id,
                base_currency="USD",
                total_equity=100000.0,
                available_cash=100000.0,
                holdings_value=0.0,
                synced_at=t0,
            )
        )
        db.add(
            AccountSnapshot(
                account_id=local_acct.id,
                base_currency="USD",
                total_equity=94000.0,
                available_cash=94000.0,
                holdings_value=0.0,
                synced_at=t1,
            )
        )
        db.commit()
    finally:
        db.close()

    monkeypatch.setattr(
        "trading.execution_service.gateway.get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": 100.0,
            "quality_status": "REALTIME",
            "status": "OK",
        },
    )
    res_halved = submit_order_intent(
        {
            "symbol": "AAPL",
            "side": "BUY",
            "order_type": "MARKET",
            "quantity": 10,
            "reference_price": 100.0,
            "stop_loss_price": 95.0,
        }
    )
    assert res_halved["order"]["status"] == "FILLED"
    assert res_halved["order"]["quantity"] == 5.0  # automatically halved from 10 -> 5!
    assert res_halved["risk_evaluation"]["size_multiplier"] == 0.5


def test_order_intent_ignores_client_adv_and_fails_closed_without_server_liquidity(monkeypatch):
    monkeypatch.setattr(
        execution_service_module.gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": 100.0,
            "quality_status": "REALTIME",
            "status": "OK",
            "currency": "USD",
            "market": "us_equity",
        },
    )
    monkeypatch.setattr(execution_service_module, "_estimate_20d_adv", lambda symbol: 100.0)

    forged_adv = submit_order_intent(
        {
            "client_order_id": "ADV-CLIENT-FORGED",
            "symbol": "AAPL",
            "side": "BUY",
            "order_type": "MARKET",
            "quantity": 10,
            "reference_price": 100.0,
            "stop_loss_price": 95.0,
            "avg_daily_volume": 10_000_000_000,
        }
    )
    assert forged_adv["order"]["status"] == "RISK_REJECTED"
    adv_check = next(
        c for c in forged_adv["risk_evaluation"]["checks"] if c["rule"] == "max_adv_pct"
    )
    assert adv_check["passed"] is False
    assert "10.00%" in adv_check["detail"]

    monkeypatch.setattr(execution_service_module, "_estimate_20d_adv", lambda symbol: None)
    missing_adv = submit_order_intent(
        {
            "client_order_id": "ADV-SERVER-MISSING",
            "symbol": "MSFT",
            "side": "BUY",
            "order_type": "MARKET",
            "quantity": 10,
            "reference_price": 100.0,
            "stop_loss_price": 95.0,
            "avg_daily_volume": 10_000_000_000,
        }
    )
    assert missing_adv["order"]["status"] == "RISK_REJECTED"
    missing_check = next(
        c for c in missing_adv["risk_evaluation"]["checks"] if c["rule"] == "max_adv_pct"
    )
    assert missing_check["passed"] is False
    assert "无法验证流动性" in missing_check["detail"]


def test_stale_pending_expiry_and_venue_order_reconciliation():
    # 1) Create two SEMI_AUTO pending orders and backdate them past 60m TTL
    update_risk_policy({"execution_mode": "SEMI_AUTO", "pending_order_ttl_minutes": 60})
    p1 = submit_order_intent(
        {
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 10,
            "limit_price": 120.0,
            "stop_loss_price": 112.0,
        }
    )
    p2 = submit_order_intent(
        {
            "symbol": "MSFT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 5,
            "limit_price": 400.0,
            "stop_loss_price": 380.0,
        }
    )
    assert p1["order"]["status"] == "PENDING_CONFIRM"
    assert p2["order"]["status"] == "PENDING_CONFIRM"

    old_ts = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=90)
    db = SessionLocal()
    try:
        for oid in (p1["order"]["id"], p2["order"]["id"]):
            row = db.query(ExecutionOrder).filter_by(id=oid).first()
            row.created_at = old_ts
        db.commit()
    finally:
        db.close()

    # Confirming expired order #1 MUST fail and mark it EXPIRED
    with pytest.raises(ValueError, match="有效期"):
        confirm_pending_order(p1["order"]["id"])

    # Expiring stale pending orders catches #2 cleanly
    exp = expire_stale_pending_orders()
    assert exp["expired_count"] == 1
    assert p2["order"]["id"] in exp["expired_order_ids"]

    # 2) Mock OKX TESTNET reconciliation: SUBMITTED orders disappear from venue open orders
    okx_acct = create_broker_account(
        {
            "name": "OKX Demo Reconcile",
            "broker": "okx",
            "environment": "TESTNET",
            "access_mode": "TRADE_ENABLED",
            "credentials": {
                "api_key": "demo-k",
                "api_secret": "demo-s",
                "passphrase": "demo-p",
            },
        }
    )

    def _mock_okx_handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/api/v5/trade/orders-pending"):
            # Neither order is still open on venue
            return httpx.Response(200, json={"code": "0", "data": []})
        if path.endswith("/api/v5/account/balance"):
            # Spot balance now contains 0.1 BTC (filled!) and 0 ETH (cancelled!)
            return httpx.Response(
                200,
                json={
                    "code": "0",
                    "data": [
                        {
                            "totalEq": "99000",
                            "details": [
                                {"ccy": "USDT", "eq": "90000", "cashBal": "90000", "availBal": "90000", "frozenBal": "0", "eqUsd": "90000"},
                                {"ccy": "BTC", "eq": "0.1", "cashBal": "0.1", "availBal": "0.1", "frozenBal": "0", "eqUsd": "9000"},
                            ],
                        }
                    ],
                },
            )
        if path.endswith("/api/v5/account/positions"):
            return httpx.Response(200, json={"code": "0", "data": []})
        return httpx.Response(200, json={"code": "0", "data": []})

    set_adapter_http_client_factory(lambda _acct: httpx.Client(transport=httpx.MockTransport(_mock_okx_handler)))

    db = SessionLocal()
    try:
        # Prior snapshot had 0 BTC, 0 ETH
        db.add(
            AccountSnapshot(
                account_id=okx_acct["id"],
                base_currency="USDT",
                total_equity=99000.0,
                available_cash=99000.0,
                holdings_value=0.0,
                positions_json="[]",
            )
        )
        ord_filled = ExecutionOrder(
            client_order_id="REC-BTC-1",
            broker_order_id="OKX-1001",
            account_id=okx_acct["id"],
            broker="okx",
            environment="TESTNET",
            symbol="BTC-USDT",
            market="crypto",
            side="BUY",
            order_type="LIMIT",
            quantity=0.1,
            limit_price=90000.0,
            reference_price=90000.0,
            currency="USDT",
            status="SUBMITTED",
        )
        ord_cancelled = ExecutionOrder(
            client_order_id="REC-ETH-2",
            broker_order_id="OKX-1002",
            account_id=okx_acct["id"],
            broker="okx",
            environment="TESTNET",
            symbol="ETH-USDT",
            market="crypto",
            side="BUY",
            order_type="LIMIT",
            quantity=1.0,
            limit_price=3000.0,
            reference_price=3000.0,
            currency="USDT",
            status="SUBMITTED",
        )
        db.add_all([ord_filled, ord_cancelled])
        db.commit()
        id_filled, id_cancelled = ord_filled.id, ord_cancelled.id
    finally:
        db.close()

    rec = reconcile_open_orders(account_id=okx_acct["id"], expire_pending=False)
    assert rec["checked_submitted_count"] == 2
    assert rec["reconciled_filled_count"] == 1
    assert rec["reconciled_cancelled_count"] == 1

    db = SessionLocal()
    try:
        r1 = db.query(ExecutionOrder).filter_by(id=id_filled).first()
        r2 = db.query(ExecutionOrder).filter_by(id=id_cancelled).first()
        assert r1.status == "FILLED" and r1.filled_qty == 0.1
        assert r2.status == "CANCELLED"
    finally:
        db.close()


def test_composable_protections_stoploss_guard_and_low_profit_symbol_guard():
    db = SessionLocal()
    try:
        from trading.execution_service import _ensure_defaults

        local_acct, _ = _ensure_defaults(db)
        aid = local_acct.id
        now = datetime.now(timezone.utc).replace(tzinfo=None)

        # Insert 3 losing STOP_LOSS roundtrips on TSLA within last 6 hours (latest exit 1h ago => inside 6h lock)
        for i in range(3):
            t_buy = now - timedelta(hours=6 - i * 2)
            t_sell = t_buy + timedelta(hours=1)
            db.add(
                ExecutionOrder(
                    client_order_id=f"PROT-B-{i}",
                    account_id=aid,
                    broker="local_paper",
                    environment="PAPER",
                    strategy_id="chanlun_structure",
                    symbol="TSLA",
                    market="us_equity",
                    side="BUY",
                    order_type="MARKET",
                    quantity=10.0,
                    reference_price=200.0,
                    filled_qty=10.0,
                    filled_avg_price=200.0,
                    fee=1.0,
                    status="FILLED",
                    created_at=t_buy,
                )
            )
            db.add(
                ExecutionOrder(
                    client_order_id=f"PROT-S-{i}",
                    account_id=aid,
                    broker="local_paper",
                    environment="PAPER",
                    strategy_id="chanlun_structure",
                    symbol="TSLA",
                    market="us_equity",
                    side="SELL",
                    order_type="MARKET",
                    quantity=10.0,
                    reference_price=192.0,
                    filled_qty=10.0,
                    filled_avg_price=192.0,
                    fee=1.0,
                    status="FILLED",
                    close_reason="STOP_LOSS",
                    created_at=t_sell,
                )
            )
        db.commit()
    finally:
        db.close()

    sl_lock = evaluate_stoploss_guard(aid, now=now)
    assert sl_lock is not None and sl_lock["plugin"] == "StoplossGuard"

    lp_tsla = evaluate_low_profit_symbol_guard(aid, "TSLA", now=now)
    assert lp_tsla is not None and lp_tsla["plugin"] == "LowProfitSymbolGuard"
    assert lp_tsla["cumulative_pnl_pct"] < -3.0

    lp_aapl = evaluate_low_profit_symbol_guard(aid, "AAPL", now=now)
    assert lp_aapl is None

    combined = evaluate_protections(aid, "TSLA", now=now)
    assert combined["locked"] is True
    assert len(combined["active_locks"]) == 2


def test_scorecard_t_stat_allocation_multiplier_retry_readonly_and_apis():
    # 1) retry_readonly retries transient RATE_LIMIT then succeeds; never retries AUTH_ERROR
    calls = {"n": 0}

    def _flaky_read():
        calls["n"] += 1
        if calls["n"] < 3:
            raise BrokerAdapterError("429 Too Many Requests", code="RATE_LIMIT")
        return {"ok": True}

    assert retry_readonly(_flaky_read, retries=2, sleep_fn=lambda _s: None) == {"ok": True}
    assert calls["n"] == 3

    auth_calls = {"n": 0}

    def _bad_auth():
        auth_calls["n"] += 1
        raise BrokerAdapterError("Invalid key", code="AUTH_ERROR")

    with pytest.raises(BrokerAdapterError):
        retry_readonly(_bad_auth, retries=2, sleep_fn=lambda _s: None)
    assert auth_calls["n"] == 1

    # 2) Seed 6 winning trades for chanlun_structure, 6 losing trades for rsi_reversion, 2 trades for ma_trend_cross
    db = SessionLocal()
    try:
        from trading.execution_service import _ensure_defaults

        local_acct, _ = _ensure_defaults(db)
        aid = local_acct.id
        base_t = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=10)

        def _seed_rt(idx: int, strat: str, sym: str, entry_px: float, exit_px: float):
            tb = base_t + timedelta(hours=idx * 5)
            ts = tb + timedelta(hours=2)
            db.add(
                ExecutionOrder(
                    client_order_id=f"SC-B-{strat}-{idx}",
                    account_id=aid,
                    broker="local_paper",
                    environment="PAPER",
                    strategy_id=strat,
                    symbol=sym,
                    market="us_equity",
                    side="BUY",
                    order_type="MARKET",
                    quantity=10.0,
                    reference_price=entry_px,
                    filled_qty=10.0,
                    filled_avg_price=entry_px,
                    fee=0.0,
                    status="FILLED",
                    created_at=tb,
                )
            )
            db.add(
                ExecutionOrder(
                    client_order_id=f"SC-S-{strat}-{idx}",
                    account_id=aid,
                    broker="local_paper",
                    environment="PAPER",
                    strategy_id=strat,
                    symbol=sym,
                    market="us_equity",
                    side="SELL",
                    order_type="MARKET",
                    quantity=10.0,
                    reference_price=exit_px,
                    filled_qty=10.0,
                    filled_avg_price=exit_px,
                    fee=0.0,
                    status="FILLED",
                    close_reason="HIT_T1" if exit_px > entry_px else "STOP_LOSS",
                    created_at=ts,
                )
            )

        for i, ex in enumerate([105.0, 108.0, 104.0, 109.0, 106.0, 107.0]):
            _seed_rt(i, "chanlun_structure", "NVDA", 100.0, ex)
        for i, ex in enumerate([95.0, 93.0, 96.0, 94.0, 92.0, 95.0]):
            _seed_rt(20 + i, "rsi_reversion", "AMD", 100.0, ex)
        for i, ex in enumerate([104.0, 103.0]):
            _seed_rt(40 + i, "ma_trend_cross", "AAPL", 100.0, ex)
        db.commit()
    finally:
        db.close()

    j = get_trade_journal()
    by_strat = {r["strategy_id"]: r for r in j["by_strategy"]}
    assert by_strat["ma_trend_cross"]["t_stat"] is None
    assert by_strat["ma_trend_cross"]["allocation_multiplier"] == 1.0
    assert by_strat["chanlun_structure"]["t_stat"] > 0
    assert 1.0 < by_strat["chanlun_structure"]["allocation_multiplier"] <= 1.25
    assert by_strat["rsi_reversion"]["t_stat"] < 0
    assert 0.25 <= by_strat["rsi_reversion"]["allocation_multiplier"] < 1.0

    # 3) FastAPI endpoints smoke check
    client = TestClient(app)
    r_rec = client.post("/api/trading/orders/reconcile")
    assert r_rec.status_code == 200
    assert "expired_pending_count" in r_rec.json()

    r_prot = client.get("/api/trading/protections/status")
    assert r_prot.status_code == 200
    assert len(r_prot.json()["rules"]) == 2
