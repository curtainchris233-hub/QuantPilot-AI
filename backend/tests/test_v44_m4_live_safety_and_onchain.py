"""Milestone M4 (`v4.4.0`) Test Suite: Per-Strategy Live Approvals, OMS Partial Fills, StrategyPosition Isolation & On-Chain Spot DEX Pre-Trade Risk.

Covers:
1. Non-bypassable per-strategy `StrategyApproval` lifecycle (blocks unvalidated strategies, blocks
   `APPROVED_LIVE` without per-account `StrategyApproval` even when global `LIVE_AUTO` is unlocked,
   enforces symbol whitelist / max_capital / max_risk_per_trade_pct / account binding / expiry, and
   auto-revokes + halts live bots on `revoke_strategy_approval` & `retire_strategy_version`).
2. OMS `PARTIALLY_FILLED` monotonic state machine, out-of-order fill regression guard, FIFO Trade
   Journal partial-fill accounting, `StrategyPosition` attribution isolation across multiple strategies
   sharing one symbol, `PAUSED` bot non-mutation guard, idempotent HTTP 200 `confirm_pending_order`
   replay (`duplicate_confirm: True`), and `Kill-Switch` scope honesty (`auto_liquidates_positions: False`).
3. On-Chain `(chain, contract_address)` composite registry (isolating multi-chain `USDC` and blocking
   spoofed contracts) + 6-pillar spot-only (`leverage == 1.0`) DEX pre-trade risk check returning
   `UNSIGNED_INTENT_ONLY` (`private_key_touched: False`, `auto_broadcast: False`).
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from database import (
    SessionLocal,
    ensure_bot_tables,
    ensure_default_account,
    ensure_onchain_tables,
    ensure_shadow_tables,
    ensure_strategy_tables,
    ensure_trading_tables,
)
from main import app
from models.bot import BotRunLog, TradingBot
from models.onchain import OnchainAsset
from models.strategy_registry import StrategyApproval, StrategyValidationReport, StrategyVersion
from models.trade import PortfolioHolding, SimulatedOrder
from models.trading import AccountSnapshot, BrokerAccount, ExecutionOrder, RiskPolicy, StrategyPosition
from onchain.dex_risk import evaluate_dex_spot_pretrade_risk
from onchain.registry import list_onchain_assets, register_or_update_onchain_asset
from strategy_lab.registry import (
    create_strategy_approval,
    get_or_create_strategy_version,
    retire_strategy_version,
    revoke_strategy_approval,
)
from trading.bot_runner import create_trading_bot, run_bot_once
from trading.brokers.base import BrokerBalance, BrokerPosition
from trading.execution_service import (
    confirm_pending_order,
    list_strategy_positions,
    reconcile_open_orders,
    set_kill_switch,
    submit_order_intent,
    unlock_live_auto,
    update_risk_policy,
)
from trading.journal import get_trade_journal
from trading.risk_guard import LIVE_UNLOCK_PHRASE


@pytest.fixture(autouse=True)
def _isolated_m4_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Isolate vault key and reset trading/bot/approval tables per test."""
    monkeypatch.setenv("QUANTPILOT_VAULT_KEY_PATH", str(tmp_path / "m4_vault.key"))
    monkeypatch.delenv("QUANTPILOT_MASTER_KEY", raising=False)
    monkeypatch.setenv("INTERNAL_SERVICE_SECRET", "")
    # These tests target approval, order isolation, and fill-state behavior rather than
    # liquidity discovery. Supply authoritative server-side ADV so the separate
    # fail-closed liquidity tests remain the only place that exercises a data outage.
    monkeypatch.setattr("trading.execution_service._estimate_20d_adv", lambda symbol: 10_000_000.0)
    ensure_trading_tables()
    ensure_bot_tables()
    ensure_strategy_tables()
    ensure_shadow_tables()
    ensure_onchain_tables()

    db = SessionLocal()
    try:
        db.query(BotRunLog).delete()
        db.query(TradingBot).delete()
        db.query(StrategyApproval).delete()
        db.query(StrategyPosition).delete()
        db.query(ExecutionOrder).delete()
        db.query(AccountSnapshot).delete()
        db.query(BrokerAccount).delete()
        db.query(RiskPolicy).delete()
        db.query(SimulatedOrder).delete()
        db.query(PortfolioHolding).delete()
        acct = ensure_default_account(db)
        acct.cash = 200_000.0
        acct.starting_cash = 200_000.0
        db.commit()
    finally:
        db.close()
    yield


def _create_live_account(db, *, name: str = "IBKR Live Test") -> BrokerAccount:
    acct = BrokerAccount(
        name=name,
        broker="ibkr",
        environment="LIVE",
        access_mode="TRADE_ENABLED",
        status="ACTIVE",
        credentials_encrypted="",
    )
    db.add(acct)
    db.commit()
    db.refresh(acct)
    snap = AccountSnapshot(
        account_id=acct.id,
        base_currency="USD",
        total_equity=100_000.0,
        available_cash=100_000.0,
        holdings_value=0.0,
        unrealized_pnl=0.0,
        balances_json=json.dumps([{"currency": "USD", "total": 100_000.0, "available": 100_000.0}]),
        positions_json="[]",
    )
    db.add(snap)
    db.commit()
    return acct


def _promote_version_to_approved_live(version_id: int) -> None:
    db = SessionLocal()
    try:
        ver = db.query(StrategyVersion).filter_by(id=version_id).first()
        assert ver is not None
        # A status string alone cannot qualify the fixture for the account-scope tests.
        stages = [{"stage_num": i, "status": "PASS", "metrics": {}} for i in range(1, 13)]
        stages[0]["metrics"]["validation_inputs"] = {
            "code_hash": ver.code_hash, "params_hash": ver.params_hash, "symbol": ver.target_symbol,
            "bars_sha256": "a" * 64, "execution": {
                "initial_capital": 100000, "commission_per_trade": 1, "slippage_pct": 0.0005,
                "stop_loss_pct": 0.06, "take_profit_pct": 0.15, "cooldown_bars": 0,
            },
        }
        report = StrategyValidationReport(
            strategy_version_id=ver.id, strategy_id=ver.strategy_id, symbol=ver.target_symbol,
            timeframe=ver.timeframe, market=ver.target_market, stages_json=json.dumps(stages),
            frozen_thresholds_json=ver.frozen_thresholds_json, core_10_passed=True,
            overall_status="APPROVED_LIVE", passed_stages_count=12,
        )
        db.add(report)
        db.flush()
        ver.latest_validation_id = report.id
        ver.lifecycle_state = "APPROVED_LIVE"
        ver.approved_by = "chief_risk_officer"
        ver.approval_note = "12阶验证与30天影子交易全部达标"
        ver.approved_at = datetime.utcnow()
        db.commit()
    finally:
        db.close()


def test_m4_per_strategy_live_approval_blocks_unapproved_and_enforces_scope_and_revocation(monkeypatch):
    # Keep the approval and capital checks independent of connectivity and the market clock.
    monkeypatch.setattr("trading.execution_service.gateway.get_quote", lambda symbol, **kw: {
        "symbol": symbol, "price": 120.0 if symbol == "NVDA" else 200.0, "quality_status": "REALTIME",
    })
    ver = get_or_create_strategy_version(
        "ma_trend_cross",
        params={"fast": 10, "slow": 30},
        timeframe="1d",
        target_symbol="NVDA",
    )
    db = SessionLocal()
    try:
        ver_row = db.query(StrategyVersion).filter_by(id=ver["id"]).first()
        if ver_row is not None:
            ver_row.lifecycle_state = "CANDIDATE"
            db.commit()
        live_acct_1 = _create_live_account(db, name="Live Account Primary")
        live_acct_2 = _create_live_account(db, name="Live Account Secondary")
        live1_id, live2_id = live_acct_1.id, live_acct_2.id
    finally:
        db.close()

    # 1. Cannot issue StrategyApproval while strategy is still CANDIDATE
    with pytest.raises(ValueError, match="APPROVED_LIVE"):
        create_strategy_approval(
            {
                "strategy_version_id": ver["id"],
                "account_id": live1_id,
                "approved_by": "cro_alice",
                "allowed_symbols": ["NVDA"],
                "max_capital": 5000.0,
                "max_risk_per_trade_pct": 1.0,
                "valid_days": 30,
            }
        )

    # 2. Promote strategy version to APPROVED_LIVE and unlock global SEMI_AUTO/LIVE_AUTO,
    #    yet WITHOUT a StrategyApproval for live1_id, both order intent and live bot creation MUST FAIL!
    _promote_version_to_approved_live(ver["id"])
    unlock_live_auto(LIVE_UNLOCK_PHRASE)
    update_risk_policy({"execution_mode": "SEMI_AUTO", "require_stop_loss": True})

    with pytest.raises(ValueError, match="StrategyApproval"):
        create_trading_bot(
            {
                "name": "Unauthorized Live Bot",
                "account_id": live1_id,
                "strategy_id": "ma_trend_cross",
                "strategy_version_id": ver["id"],
                "symbols": ["NVDA"],
                "interval": "1d",
                "risk_per_trade_pct": 1.0,
                "status": "RUNNING",
            }
        )

    res_blocked_ord = submit_order_intent(
        {
            "account_id": live1_id,
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 10,
            "limit_price": 120.0,
            "stop_loss_price": 115.0,
            "strategy_id": "ma_trend_cross",
            "strategy_version_id": ver["id"],
            "enforce_trade_laws": False,
        }
    )
    assert res_blocked_ord["order"]["status"] == "RISK_REJECTED"
    assert "StrategyApproval" in (res_blocked_ord["order"]["reject_reason"] or "")

    # 3. Issue a scoped StrategyApproval for live1_id (NVDA only, max $5,000, max risk 1.0%)
    appr = create_strategy_approval(
        {
            "strategy_version_id": ver["id"],
            "account_id": live1_id,
            "approved_by": "cro_alice",
            "allowed_symbols": ["NVDA"],
            "max_capital": 5000.0,
            "max_risk_per_trade_pct": 1.0,
            "valid_days": 30,
            "approval_note": "M4 test scoped approval",
        }
    )
    assert appr["is_active"] is True
    assert appr["allowed_symbols"] == ["NVDA"]

    # 3a. Wrong symbol (AAPL) -> rejected
    res_wrong_sym = submit_order_intent(
        {
            "account_id": live1_id,
            "symbol": "AAPL",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 10,
            "limit_price": 200.0,
            "stop_loss_price": 192.0,
            "strategy_id": "ma_trend_cross",
            "strategy_version_id": ver["id"],
            "enforce_trade_laws": False,
        }
    )
    assert res_wrong_sym["order"]["status"] == "RISK_REJECTED"
    assert "AAPL" in (res_wrong_sym["order"]["reject_reason"] or "")

    # 3b. Over max_capital ($6,000 > $5,000) -> rejected
    res_over_cap = submit_order_intent(
        {
            "account_id": live1_id,
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 50,
            "limit_price": 120.0,
            "stop_loss_price": 118.5,
            "strategy_id": "ma_trend_cross",
            "strategy_version_id": ver["id"],
            "enforce_trade_laws": False,
        }
    )
    assert res_over_cap["order"]["status"] == "RISK_REJECTED"
    assert "5,000.00" in (res_over_cap["order"]["reject_reason"] or "")

    # 3c. Wrong account (live2_id has no approval) -> rejected
    with pytest.raises(ValueError, match="StrategyApproval"):
        create_trading_bot(
            {
                "account_id": live2_id,
                "strategy_id": "ma_trend_cross",
                "strategy_version_id": ver["id"],
                "symbols": ["NVDA"],
                "risk_per_trade_pct": 0.8,
            }
        )

    # 3d. Over risk_per_trade_pct (1.5% > 1.0%) -> rejected
    with pytest.raises(ValueError, match="1.00%"):
        create_trading_bot(
            {
                "account_id": live1_id,
                "strategy_id": "ma_trend_cross",
                "strategy_version_id": ver["id"],
                "symbols": ["NVDA"],
                "risk_per_trade_pct": 1.5,
            }
        )

    # 3e. Within all approved bounds -> Live bot binds approval_id and defaults enforce_trade_laws=True!
    live_bot = create_trading_bot(
        {
            "name": "Scoped Approved Live Bot",
            "account_id": live1_id,
            "strategy_id": "ma_trend_cross",
            "strategy_version_id": ver["id"],
            "symbols": ["NVDA"],
            "risk_per_trade_pct": 0.8,
            "status": "RUNNING",
        }
    )
    assert live_bot["approval_id"] == appr["id"]
    assert live_bot["enforce_trade_laws"] is True

    # Valid SEMI_AUTO order queues into PENDING_CONFIRM
    res_ok = submit_order_intent(
        {
            "account_id": live1_id,
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 20,
            "limit_price": 120.0,
            "stop_loss_price": 116.0,
            "strategy_id": "ma_trend_cross",
            "strategy_version_id": ver["id"],
            "enforce_trade_laws": False,
        }
    )
    assert res_ok["order"]["status"] == "PENDING_CONFIRM"

    # 4. Revoking StrategyApproval immediately halts RUNNING live bot AND blocks confirm_pending_order!
    rev = revoke_strategy_approval(appr["id"], revoked_by="cro_alice", reason="盘中波动超预期暂停授权")
    assert rev["is_active"] is False
    assert rev["halted_bots"] == 1

    db = SessionLocal()
    try:
        bot_row = db.query(TradingBot).filter_by(id=live_bot["id"]).first()
        assert bot_row is not None and bot_row.status == "HALTED_BY_RISK"
    finally:
        db.close()

    conf_after_rev = confirm_pending_order(res_ok["order"]["id"])
    assert conf_after_rev["order"]["status"] == "RISK_REJECTED"
    assert conf_after_rev["risk_evaluation"]["allowed"] is False
    assert "StrategyApproval" in (conf_after_rev["order"]["reject_reason"] or "")

    # 5. Re-issue approval and verify retire_strategy_version auto-revokes active approvals
    appr2 = create_strategy_approval(
        {
            "strategy_version_id": ver["id"],
            "account_id": live1_id,
            "approved_by": "cro_alice",
            "allowed_symbols": ["NVDA"],
            "max_capital": 4000.0,
            "max_risk_per_trade_pct": 0.8,
            "valid_days": 15,
        }
    )
    assert appr2["is_active"] is True
    ret = retire_strategy_version(ver["id"], reason="样本外漂移淘汰")
    assert ret["lifecycle_state"] == "RETIRED"
    db = SessionLocal()
    try:
        appr2_row = db.query(StrategyApproval).filter_by(id=appr2["id"]).first()
        assert appr2_row is not None and appr2_row.revoked_at is not None
    finally:
        db.close()


def test_m4_strategy_position_isolation_idempotent_confirm_paused_bot_and_partial_fills(monkeypatch):
    # Ensure paper trading account exists & allow SEMI_AUTO / READ_ONLY_PAPER testing
    client = TestClient(app)
    accts = client.get("/api/trading/accounts").json()["accounts"]
    paper_acct = next(a for a in accts if a["broker"] == "local_paper")
    paper_id = paper_acct["id"]

    update_risk_policy(
        {
            "execution_mode": "READ_ONLY_PAPER",
            "require_stop_loss": True,
            "max_risk_per_trade_pct": 3.0,
            "max_position_pct": 45.0,
        }
    )

    price_book = {"NVDA": 100.0, "AAPL": 180.0}
    monkeypatch.setattr(
        "trading.execution_service.gateway.get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": price_book.get(sym.upper(), 100.0),
            "quality_status": "REALTIME",
            "status": "OK",
        },
    )

    # 1. Two independent strategies buy NVDA on the SAME paper account
    r1 = submit_order_intent(
        {
            "account_id": paper_id,
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 10,
            "limit_price": 100.0,
            "stop_loss_price": 95.0,
            "strategy_id": "ma_trend_cross",
            "enforce_trade_laws": False,
        }
    )
    assert r1["order"]["status"] == "FILLED"

    r2 = submit_order_intent(
        {
            "account_id": paper_id,
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 6,
            "limit_price": 110.0,
            "stop_loss_price": 95.0,
            "strategy_id": "rsi_reversion",
            "enforce_trade_laws": False,
        }
    )
    assert r2["order"]["status"] == "FILLED"

    # Sell 4 shares attributed to ma_trend_cross -> reduces ONLY ma_trend_cross (10 -> 6), rsi_reversion stays 6!
    price_book["NVDA"] = 115.0
    r3 = submit_order_intent(
        {
            "account_id": paper_id,
            "symbol": "NVDA",
            "side": "SELL",
            "order_type": "LIMIT",
            "quantity": 4,
            "limit_price": 115.0,
            "strategy_id": "ma_trend_cross",
            "enforce_trade_laws": False,
        }
    )
    assert r3["order"]["status"] == "FILLED"

    sp_map = {
        row["strategy_id"]: row
        for row in list_strategy_positions(account_id=paper_id)["items"]
        if row["symbol"] == "NVDA"
    }
    assert sp_map["ma_trend_cross"]["quantity"] == pytest.approx(6.0)
    assert 55.0 < sp_map["ma_trend_cross"]["realized_pnl"] <= 60.0
    assert sp_map["rsi_reversion"]["quantity"] == pytest.approx(6.0)

    # 2. PAUSED bot non-mutation guard when dry_run=False
    paused_bot = create_trading_bot(
        {
            "name": "Paused Guard Bot",
            "account_id": paper_id,
            "strategy_id": "ma_trend_cross",
            "symbols": ["NVDA"],
            "status": "PAUSED",
        }
    )
    with pytest.raises(ValueError, match="PAUSED"):
        run_bot_once(paused_bot["id"], dry_run=False)

    # 3. Idempotent HTTP 200 confirm_pending_order replay (T08 double-click protection)
    update_risk_policy({"execution_mode": "SEMI_AUTO"})
    pending_res = submit_order_intent(
        {
            "account_id": paper_id,
            "symbol": "AAPL",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 5,
            "limit_price": 180.0,
            "stop_loss_price": 172.0,
            "strategy_id": "ma_trend_cross",
            "enforce_trade_laws": False,
        }
    )
    ord_id = pending_res["order"]["id"]
    assert pending_res["order"]["status"] == "PENDING_CONFIRM"

    c1 = client.post(f"/api/trading/orders/{ord_id}/confirm")
    c2 = client.post(f"/api/trading/orders/{ord_id}/confirm")
    assert c1.status_code == 200
    assert c2.status_code == 200
    assert c1.json()["order"]["status"] == "FILLED"
    assert c2.json()["duplicate_confirm"] is True
    assert c2.json()["idempotent_replay"] is True

    # 4. OMS PARTIALLY_FILLED monotonic state machine + out-of-order guard + FIFO journal + Kill-Switch scope
    db = SessionLocal()
    try:
        sim_acct = BrokerAccount(
            name="OKX Demo Partial",
            broker="okx",
            environment="PAPER",
            access_mode="TRADE_ENABLED",
            status="ACTIVE",
            credentials_encrypted="",
        )
        db.add(sim_acct)
        db.commit()
        db.refresh(sim_acct)
        sim_acct_id = sim_acct.id
        sub_ord = ExecutionOrder(
            client_order_id="QP-PARTIAL-TEST-001",
            broker_order_id="OKX-ORD-9001",
            account_id=sim_acct_id,
            broker="okx",
            environment="PAPER",
            symbol="ETH-USDT",
            market="crypto",
            currency="USDT",
            side="BUY",
            order_type="LIMIT",
            quantity=10.0,
            filled_qty=0.0,
            limit_price=2500.0,
            reference_price=2500.0,
            stop_loss_price=2400.0,
            status="SUBMITTED",
            source="strategy:ma_trend_cross",
        )
        db.add(sub_ord)
        db.commit()
        db.refresh(sub_ord)
        sub_ord_id = sub_ord.id
    finally:
        db.close()

    venue_packet_state: Dict[str, Any] = {
        "open_orders": [
            {"ordId": "OKX-ORD-9001", "accFillSz": "4.0", "avgPx": "2495.0", "state": "partially_filled"}
        ],
        "positions": [
            BrokerPosition(
                symbol="ETH-USDT",
                market="crypto",
                currency="USDT",
                quantity=4.0,
                avg_cost=2495.0,
                market_price=2510.0,
                market_value=10040.0,
                unrealized_pnl=60.0,
                pnl_percent=0.60,
            )
        ],
    }

    class _MockPartialAdapter:
        def fetch_open_orders(self):
            return venue_packet_state["open_orders"]

        def fetch_balances(self):
            return [BrokerBalance(currency="USDT", total=50000.0, available=40020.0)]

        def fetch_positions(self):
            return venue_packet_state["positions"]

        def cancel_order(self, *args, **kwargs):
            return True

    import trading.execution_service as exec_mod

    monkeypatch.setattr(exec_mod, "_build_adapter", lambda acct: _MockPartialAdapter())

    rec1 = reconcile_open_orders(account_id=sim_acct_id, expire_pending=False)
    assert rec1["reconciled_partial_count"] == 1

    # Out-of-order stale packet claiming only 2.0 filled MUST NOT regress filled_qty below 4.0!
    venue_packet_state["open_orders"] = [
        {"ordId": "OKX-ORD-9001", "accFillSz": "2.0", "avgPx": "2490.0", "state": "partially_filled"}
    ]
    reconcile_open_orders(account_id=sim_acct_id, expire_pending=False)

    db = SessionLocal()
    try:
        refreshed = db.query(ExecutionOrder).filter_by(id=sub_ord_id).first()
        assert refreshed is not None
        assert refreshed.status == "PARTIALLY_FILLED"
        assert refreshed.filled_qty == pytest.approx(4.0)
        assert refreshed.filled_avg_price == pytest.approx(2495.0)
    finally:
        db.close()

    # StrategyPosition received +4.0 ETH-USDT delta from partial fill
    eth_sp = [
        r for r in list_strategy_positions(account_id=sim_acct_id)["items"] if r["symbol"] == "ETH-USDT"
    ]
    assert len(eth_sp) == 1 and eth_sp[0]["quantity"] == pytest.approx(4.0)

    # Record a filled SELL of 4.0 ETH-USDT @ 2550 -> TradeJournal pairs against PARTIALLY_FILLED entry!
    db = SessionLocal()
    try:
        sell_ord = ExecutionOrder(
            client_order_id="QP-PARTIAL-EXIT-002",
            broker_order_id="OKX-ORD-9002",
            account_id=sim_acct_id,
            broker="okx",
            environment="PAPER",
            symbol="ETH-USDT",
            market="crypto",
            currency="USDT",
            side="SELL",
            order_type="LIMIT",
            quantity=4.0,
            filled_qty=4.0,
            filled_avg_price=2550.0,
            limit_price=2550.0,
            reference_price=2550.0,
            status="FILLED",
            source="strategy:ma_trend_cross",
        )
        db.add(sell_ord)
        db.commit()
    finally:
        db.close()

    jnl = get_trade_journal(account_id=sim_acct_id)
    eth_rts = [rt for rt in jnl["roundtrips"] if rt["symbol"] == "ETH-USDT"]
    assert len(eth_rts) == 1
    assert eth_rts[0]["quantity"] == pytest.approx(4.0)
    assert eth_rts[0]["realized_pnl"] == pytest.approx((2550.0 - 2495.0) * 4.0)

    # Kill-Switch cancels PARTIALLY_FILLED orders and explicitly reports liquidates_existing_positions=False
    ks = set_kill_switch(active=True, reason="测试急停取消部分成交单且不清仓存量持仓")
    assert ks["cancelled_orders"] >= 1
    assert ks["scope"]["cancels_open_and_partial_orders"] is True
    assert ks["scope"]["liquidates_existing_positions"] is False
    # Paper NVDA holdings remain intact (not auto-liquidated!)
    sp_after_ks = {
        row["strategy_id"]: row["quantity"]
        for row in list_strategy_positions(account_id=paper_id)["items"]
        if row["symbol"] == "NVDA"
    }
    assert sp_after_ks["ma_trend_cross"] == pytest.approx(6.0)
    assert sp_after_ks["rsi_reversion"] == pytest.approx(6.0)


def test_m4_onchain_composite_registry_and_6pillar_spot_dex_pretrade_gate():
    client = TestClient(app)

    # 1. Public GET /api/trading/onchain/assets seeds multi-chain USDC keyed by (chain, contract_address)
    res_assets = client.get("/api/trading/onchain/assets", params={"symbol": "USDC"})
    assert res_assets.status_code == 200
    usdc_items = res_assets.json()["items"]
    chains_found = {it["chain"]: it["contract_address"] for it in usdc_items}
    assert {"ethereum", "arbitrum", "base"}.issubset(chains_found.keys())
    assert len(set(chains_found.values())) >= 3

    # 2. Ticker-only lookup without chain/contract_address is strictly rejected (HTTP 400)
    res_no_addr = client.post(
        "/api/trading/onchain/pretrade-check",
        json={"symbol": "USDC", "trade_notional_usd": 1000.0},
    )
    assert res_no_addr.status_code == 400

    # 3. Spoofed / unregistered same-symbol contract on ethereum is blocked (Pillar 1)
    fake_usdc = evaluate_dex_spot_pretrade_risk(
        {
            "chain": "ethereum",
            "contract_address": "0xdeadbeefdeadbeefdeadbeefdeadbeefdeadbeef",
            "side": "BUY",
            "trade_notional_usd": 1000.0,
        }
    )
    assert fake_usdc["allowed"] is False
    assert "UNREGISTERED_CONTRACT" in fake_usdc["block_reasons"]
    assert fake_usdc["unsigned_intent"] is None

    # 4. Leverage > 1.0 or perpetual/margin is strictly forbidden on DEX (Pillar 1)
    lev_blocked = evaluate_dex_spot_pretrade_risk(
        {
            "chain": "ethereum",
            "contract_address": "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2",
            "side": "BUY",
            "trade_notional_usd": 2000.0,
            "leverage": 2.0,
        }
    )
    assert lev_blocked["allowed"] is False
    assert "LEVERAGE_FORBIDDEN_ON_DEX" in lev_blocked["block_reasons"]

    # 5. Unlimited ERC-20 allowance (MAX_UINT256) or unwhitelisted router is blocked (Pillar 6)
    unlim_blocked = evaluate_dex_spot_pretrade_risk(
        {
            "chain": "ethereum",
            "contract_address": "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2",
            "side": "BUY",
            "trade_notional_usd": 2000.0,
            "leverage": 1.0,
            "unlimited_allowance": True,
        }
    )
    assert unlim_blocked["allowed"] is False
    assert "UNLIMITED_OR_EXCESS_ALLOWANCE_FORBIDDEN" in unlim_blocked["block_reasons"]

    bad_router = evaluate_dex_spot_pretrade_risk(
        {
            "chain": "ethereum",
            "contract_address": "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2",
            "side": "BUY",
            "trade_notional_usd": 2000.0,
            "router_address": "0x1234567890123456789012345678901234567890",
        }
    )
    assert bad_router["allowed"] is False
    assert "UNAPPROVED_DEX_ROUTER" in bad_router["block_reasons"]

    # 6. Shallow pool / excessive gas / honeypot token checks (Pillars 2, 4, 5)
    register_or_update_onchain_asset(
        {
            "chain": "base",
            "contract_address": "0x9999999999999999999999999999999999999999",
            "symbol": "TRAP",
            "name": "Honeypot Trap Token",
            "decimals": 18,
            "contract_verified": True,
            "audit_status": "COMMUNITY_VERIFIED",
            "is_whitelisted": True,
            "is_honeypot": True,
            "buy_tax_bps": 150.0,
            "sell_tax_bps": 2500.0,
            "pool_tvl_usd": 80_000.0,
            "depth_2pct_usd": 10_000.0,
        }
    )
    trap_check = evaluate_dex_spot_pretrade_risk(
        {
            "chain": "base",
            "contract_address": "0x9999999999999999999999999999999999999999",
            "side": "BUY",
            "trade_notional_usd": 1000.0,
        }
    )
    assert trap_check["allowed"] is False
    assert "POOL_TVL_TOO_LOW" in trap_check["block_reasons"]
    assert "HONEYPOT_DETECTED" in trap_check["block_reasons"]

    # Small $100 swap on Ethereum mainnet where $6.50 gas = 6.5% > 2.0% cap
    gas_blocked = evaluate_dex_spot_pretrade_risk(
        {
            "chain": "ethereum",
            "contract_address": "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2",
            "side": "BUY",
            "trade_notional_usd": 100.0,
        }
    )
    assert gas_blocked["allowed"] is False
    assert "GAS_RATIO_TOO_HIGH" in gas_blocked["block_reasons"]

    # 7. Valid spot swap passes all 6 pillars and emits UNSIGNED_INTENT_ONLY (zero private key handling)
    res_valid = client.post(
        "/api/trading/onchain/pretrade-check",
        json={
            "chain": "ethereum",
            "contract_address": "0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2",
            "side": "BUY",
            "trade_notional_usd": 2500.0,
            "max_slippage_bps": 50.0,
            "leverage": 1.0,
            "unlimited_allowance": False,
        },
    )
    assert res_valid.status_code == 200
    body = res_valid.json()
    assert body["allowed"] is True
    assert body["signing_mode"] == "UNSIGNED_INTENT_ONLY"
    assert body["private_key_touched"] is False
    assert body["auto_broadcast"] is False
    assert len(body["checks"]) == 6
    assert all(c["passed"] for c in body["checks"])
    intent = body["unsigned_intent"]
    assert intent is not None
    assert intent["leverage"] == 1.0
    assert intent["unlimited_approval"] is False
    assert intent["exact_approval_notional_usd"] == pytest.approx(2500.0)
    assert intent["execution_policy"] == "HUMAN_WALLET_SIGNATURE_REQUIRED"
