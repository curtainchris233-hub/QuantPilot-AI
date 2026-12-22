"""Phase A Tests: Encrypted Vault (INV-07), Multi-Broker Adapters, Crypto Symbols & Hard RiskGuard."""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from data_gateway.symbols import (
    crypto_binance_symbol,
    crypto_okx_inst_id,
    default_exchange_for,
    resolve_symbol_identity,
)
from database import SessionLocal, ensure_default_account, ensure_trading_tables
from main import app
from models.trade import PortfolioHolding, SimulatedAccount, SimulatedOrder
from models.trading import AccountSnapshot, BrokerAccount, ExecutionOrder, RiskPolicy
from trading.brokers.base import OrderRequest
from trading.brokers.binance import BinanceBrokerAdapter
from trading.brokers.ibkr import IbkrBrokerAdapter
from trading.brokers.longbridge import LongbridgeBrokerAdapter, to_longbridge_symbol
from trading.brokers.okx import OkxBrokerAdapter
from trading.execution_service import set_adapter_http_client_factory
from trading.risk_guard import LIVE_UNLOCK_PHRASE, RiskGuard
from trading.vault import CredentialVault


@pytest.fixture(autouse=True)
def _clean_trading_tables(monkeypatch, tmp_path):
    """Isolate vault key and trading tables per test without polluting persisted DB."""
    monkeypatch.setenv("QUANTPILOT_VAULT_KEY_PATH", str(tmp_path / "test_vault.key"))
    monkeypatch.delenv("QUANTPILOT_MASTER_KEY", raising=False)
    ensure_trading_tables()
    db = SessionLocal()
    try:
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


def test_vault_fernet_encryption_permissions_and_wrong_key(tmp_path):
    key_file = tmp_path / "vault.key"
    v = CredentialVault(key_path=key_file)
    secret_payload = {
        "api_key": "okx-live-key-canary-998877",
        "api_secret": "okx-super-secret-canary-445566",
        "passphrase": "pass-canary-1234",
    }
    cipher = v.encrypt_dict(secret_payload)
    assert cipher.startswith("fernet:v1:")
    assert "okx-live-key-canary" not in cipher
    assert "okx-super-secret-canary" not in cipher
    assert "pass-canary-1234" not in cipher

    # Inspect real access rights: Windows stat() only emulates write protection.
    assert key_file.exists()
    if os.name == "nt":
        import subprocess

        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
             "[IO.File]::GetAccessControl($env:QP_TEST_KEY_FILE).GetSecurityDescriptorSddlForm("
             "[Security.AccessControl.AccessControlSections]::Access)"],
            env={**os.environ, "QP_TEST_KEY_FILE": str(key_file)},
            capture_output=True, text=True, encoding="ascii", errors="replace", check=False,
        )
        assert result.returncode == 0, result.stderr
        assert result.stdout.strip() == "D:P(A;;0x12019f;;;OW)"
    else:
        mode = stat.S_IMODE(os.stat(key_file).st_mode)
        assert mode == 0o600

    assert v.decrypt_dict(cipher) == secret_payload

    # Different master key cannot decrypt
    wrong_vault = CredentialVault(master_key="completely-different-passphrase")
    with pytest.raises(ValueError):
        wrong_vault.decrypt_dict(cipher)


def test_crypto_symbol_normalization_preserves_equity_rules():
    btc = resolve_symbol_identity("btc-usdt")
    assert btc == {
        "input": "BTC-USDT",
        "canonical": "BTC-USDT",
        "yahoo": "BTC-USD",
        "tencent": "",
        "stooq": "",
        "market": "crypto",
        "timezone": "UTC",
        "currency": "USDT",
    }
    assert default_exchange_for(btc) == "CRYPTO"
    assert crypto_okx_inst_id("BTC-USDT") == "BTC-USDT"
    assert crypto_binance_symbol("BTC-USDT") == "BTCUSDT"

    sol = resolve_symbol_identity("SOL-USDC")
    assert sol["market"] == "crypto"
    assert sol["currency"] == "USDC"
    assert sol["yahoo"] == "SOL-USD"

    # Equities remain completely untouched
    brk = resolve_symbol_identity("BRK-B")
    assert brk["market"] == "us_equity"
    nvda = resolve_symbol_identity("NVDA")
    assert nvda["market"] == "us_equity"
    assert to_longbridge_symbol("NVDA") == "NVDA.US"
    assert to_longbridge_symbol("0700.HK") == "700.HK"


def test_okx_binance_longbridge_ibkr_adapters_with_mock_transports():
    # --- 1. OKX Demo Trading Adapter ---
    okx_seen_headers = {}
    okx_seen_order_body = {}

    def okx_handler(request: httpx.Request) -> httpx.Response:
        okx_seen_headers.update(dict(request.headers))
        if request.url.path == "/api/v5/account/balance":
            return httpx.Response(
                200,
                json={
                    "code": "0",
                    "data": [
                        {
                            "totalEq": "25000.50",
                            "details": [
                                {"ccy": "USDT", "eq": "15000", "availBal": "15000", "frozenBal": "0", "eqUsd": "15000"},
                                {"ccy": "BTC", "eq": "0.1", "availBal": "0.1", "frozenBal": "0", "eqUsd": "10000.5"},
                            ],
                        }
                    ],
                },
            )
        if request.url.path == "/api/v5/trade/order":
            okx_seen_order_body.update(json.loads(request.content.decode("utf-8")))
            return httpx.Response(200, json={"code": "0", "data": [{"ordId": "OKX-9001", "sCode": "0", "sMsg": ""}]})
        if request.url.path == "/api/v5/trade/cancel-order":
            return httpx.Response(200, json={"code": "0", "data": [{"ordId": "OKX-9001", "sCode": "0"}]})
        return httpx.Response(404, json={"code": "404", "msg": "not found"})

    okx = OkxBrokerAdapter(
        environment="TESTNET",
        credentials={"api_key": "okx-key-1", "api_secret": "okx-sec-1", "passphrase": "okx-pass-1"},
        http_client=httpx.Client(transport=httpx.MockTransport(okx_handler)),
    )
    health = okx.test_connection()
    assert health.ok is True
    assert okx_seen_headers.get("x-simulated-trading") == "1"
    assert "ok-access-sign" in okx_seen_headers
    assert len(okx.fetch_balances()) == 2
    pos = okx.fetch_positions()
    assert len(pos) == 1 and pos[0].symbol == "BTC-USDT"
    ack = okx.place_order(
        OrderRequest(
            client_order_id="QP-OKX-001",
            symbol="BTC-USDT",
            market="crypto",
            side="BUY",
            order_type="LIMIT",
            quantity=0.05,
            reference_price=95000.0,
            limit_price=94500.0,
            stop_loss_price=91000.0,
            take_profit_price=102000.0,
            currency="USDT",
        )
    )
    assert ack.broker_order_id == "OKX-9001"
    assert okx_seen_order_body["tdMode"] == "cash"
    assert okx_seen_order_body["attachAlgoOrds"][0]["slTriggerPx"] == "91000"
    assert okx.cancel_order("OKX-9001", symbol="BTC-USDT")["cancelled"] is True

    # --- 2. Binance Spot Testnet Adapter ---
    binance_seen_urls = []

    def binance_handler(request: httpx.Request) -> httpx.Response:
        binance_seen_urls.append(str(request.url))
        assert request.headers.get("x-mbx-apikey") == "bn-key-1"
        assert "signature=" in str(request.url)
        if request.url.path == "/api/v3/account":
            return httpx.Response(
                200,
                json={
                    "canTrade": True,
                    "balances": [
                        {"asset": "USDT", "free": "12000.0", "locked": "0.0"},
                        {"asset": "ETH", "free": "1.5", "locked": "0.0"},
                    ],
                },
            )
        if request.url.path == "/api/v3/order" and request.method == "POST":
            return httpx.Response(
                200,
                json={"orderId": 778899, "status": "FILLED", "executedQty": "0.5", "cummulativeQuoteQty": "1500.0"},
            )
        return httpx.Response(200, json={"orderId": 778899, "status": "CANCELED"})

    bn = BinanceBrokerAdapter(
        environment="TESTNET",
        credentials={"api_key": "bn-key-1", "api_secret": "bn-sec-1"},
        http_client=httpx.Client(transport=httpx.MockTransport(binance_handler)),
    )
    assert bn.base_url == "https://testnet.binance.vision"
    assert bn.test_connection().ok is True
    assert any("testnet.binance.vision" in u for u in binance_seen_urls)
    bn_ack = bn.place_order(
        OrderRequest(
            client_order_id="QP-BN-001",
            symbol="ETH-USDT",
            market="crypto",
            side="BUY",
            order_type="MARKET",
            quantity=0.5,
            reference_price=3000.0,
            currency="USDT",
        )
    )
    assert bn_ack.status == "FILLED"
    assert bn_ack.filled_avg_price == 3000.0

    # --- 3. Longbridge OpenAPI Adapter ---
    def lb_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-api-key") == "lb-app-key"
        assert "HMAC-SHA256" in (request.headers.get("x-api-signature") or "")
        if request.url.path == "/v1/asset/account":
            return httpx.Response(
                200,
                json={"code": 0, "data": {"list": [{"currency": "USD", "net_assets": "50000", "total_cash": "30000"}]}},
            )
        if request.url.path == "/v1/asset/stock":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "list": [
                            {
                                "stock_info": [
                                    {
                                        "symbol": "NVDA.US",
                                        "currency": "USD",
                                        "quantity": "100",
                                        "cost_price": "120.0",
                                        "market_price": "140.0",
                                    }
                                ]
                            }
                        ]
                    },
                },
            )
        if request.url.path == "/v1/trade/order" and request.method == "POST":
            return httpx.Response(200, json={"code": 0, "data": {"order_id": "LB-5511"}})
        return httpx.Response(200, json={"code": 0, "data": {}})

    lb = LongbridgeBrokerAdapter(
        environment="PAPER",
        credentials={"app_key": "lb-app-key", "app_secret": "lb-app-secret", "access_token": "lb-token"},
        http_client=httpx.Client(transport=httpx.MockTransport(lb_handler)),
    )
    assert lb.test_connection().ok is True
    lb_pos = lb.fetch_positions()
    assert len(lb_pos) == 1 and lb_pos[0].symbol == "NVDA" and lb_pos[0].unrealized_pnl == 2000.0
    lb_ack = lb.place_order(
        OrderRequest(
            client_order_id="QP-LB-001",
            symbol="NVDA",
            market="us_equity",
            side="BUY",
            order_type="LIMIT",
            quantity=10,
            reference_price=140.0,
            limit_price=139.0,
        )
    )
    assert lb_ack.broker_order_id == "LB-5511"

    # --- 4. IBKR Client Portal Adapter (offline diagnostics + online mock) ---
    def ibkr_offline_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Connection refused")

    ibkr_off = IbkrBrokerAdapter(
        environment="PAPER",
        http_client=httpx.Client(transport=httpx.MockTransport(ibkr_offline_handler)),
    )
    off_health = ibkr_off.test_connection()
    assert off_health.ok is False
    assert "Client Portal Gateway" in off_health.message

    def ibkr_online_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/iserver/auth/status"):
            return httpx.Response(200, json={"authenticated": True, "connected": True})
        if request.url.path.endswith("/portfolio/accounts"):
            return httpx.Response(200, json=[{"accountId": "DU123456"}])
        if request.url.path.endswith("/portfolio/DU123456/summary"):
            return httpx.Response(
                200,
                json={"netliquidation": {"amount": 80000.0, "currency": "USD"}, "availablefunds": {"amount": 40000.0, "currency": "USD"}},
            )
        if request.url.path.endswith("/portfolio/DU123456/positions/0"):
            return httpx.Response(
                200,
                json=[{"contractDesc": "AAPL", "position": 50, "avgCost": 180.0, "mktPrice": 200.0, "mktValue": 10000.0, "unrealizedPnl": 1000.0, "currency": "USD"}],
            )
        if request.url.path.endswith("/iserver/secdef/search"):
            return httpx.Response(200, json=[{"conid": 265598, "symbol": "AAPL"}])
        if request.url.path.endswith("/iserver/account/DU123456/orders"):
            return httpx.Response(200, json=[{"id": "reply-77", "message": ["Confirm precautionary price cap"]}])
        if request.url.path.endswith("/iserver/reply/reply-77"):
            return httpx.Response(200, json=[{"order_id": "IB-3344", "order_status": "Submitted"}])
        return httpx.Response(404, json={})

    ibkr_on = IbkrBrokerAdapter(
        environment="PAPER",
        http_client=httpx.Client(transport=httpx.MockTransport(ibkr_online_handler)),
    )
    assert ibkr_on.test_connection().ok is True
    ibkr_ack = ibkr_on.place_order(
        OrderRequest(
            client_order_id="QP-IB-001",
            symbol="AAPL",
            market="us_equity",
            side="BUY",
            order_type="LIMIT",
            quantity=10,
            reference_price=200.0,
            limit_price=199.0,
        )
    )
    assert ibkr_ack.broker_order_id == "IB-3344"


def test_risk_guard_full_enforcement_matrix():
    base_policy = {
        "execution_mode": "READ_ONLY_PAPER",
        "kill_switch_active": False,
        "kill_switch_reason": None,
        "max_risk_per_trade_pct": 1.5,
        "max_position_pct": 20.0,
        "max_daily_loss_pct": 4.0,
        "max_total_drawdown_pct": 10.0,
        "max_daily_orders": 15,
        "require_stop_loss": True,
        "symbol_whitelist": [],
        "live_unlocked_at": None,
    }
    valid_buy = OrderRequest(
        client_order_id="RG-1",
        symbol="NVDA",
        market="us_equity",
        side="BUY",
        order_type="LIMIT",
        quantity=100,
        reference_price=100.0,
        limit_price=100.0,
        stop_loss_price=90.0,  # risk = $1,000 = 1.0% <= 1.5%, notional = $10,000 = 10% <= 20%
        take_profit_price=120.0,
    )

    # 1. Valid PAPER order passes cleanly
    ok = RiskGuard.evaluate(
        order_req=valid_buy,
        account_broker="local_paper",
        account_environment="PAPER",
        account_access_mode="TRADE_ENABLED",
        policy=base_policy,
        current_equity=100000.0,
    )
    assert ok.allowed is True

    # 2. READ_ONLY account always blocked
    ro = RiskGuard.evaluate(
        order_req=valid_buy,
        account_broker="okx",
        account_environment="TESTNET",
        account_access_mode="READ_ONLY",
        policy=base_policy,
        current_equity=100000.0,
    )
    assert ro.allowed is False and any(c.rule == "account_permission" and not c.passed for c in ro.checks)

    # 3. READ_ONLY_PAPER hard-blocks LIVE accounts even when TRADE_ENABLED
    live_blk = RiskGuard.evaluate(
        order_req=valid_buy,
        account_broker="okx",
        account_environment="LIVE",
        account_access_mode="TRADE_ENABLED",
        policy=base_policy,
        current_equity=100000.0,
    )
    assert live_blk.allowed is False and any(c.rule == "execution_mode_gate" and not c.passed for c in live_blk.checks)

    # 4. Missing stop-loss rejected when require_stop_loss=True
    no_sl = OrderRequest(
        client_order_id="RG-2",
        symbol="NVDA",
        market="us_equity",
        side="BUY",
        order_type="LIMIT",
        quantity=50,
        reference_price=100.0,
        limit_price=100.0,
        stop_loss_price=None,
    )
    res_no_sl = RiskGuard.evaluate(
        order_req=no_sl,
        account_broker="local_paper",
        account_environment="PAPER",
        account_access_mode="TRADE_ENABLED",
        policy=base_policy,
        current_equity=100000.0,
    )
    assert res_no_sl.allowed is False and any(c.rule == "stop_loss_required" and not c.passed for c in res_no_sl.checks)

    # 5. Excessive single-trade risk & position cap rejected
    oversized = OrderRequest(
        client_order_id="RG-3",
        symbol="NVDA",
        market="us_equity",
        side="BUY",
        order_type="LIMIT",
        quantity=300,  # $30,000 = 30% > 20%, risk = $3,000 = 3% > 1.5%
        reference_price=100.0,
        limit_price=100.0,
        stop_loss_price=90.0,
    )
    res_over = RiskGuard.evaluate(
        order_req=oversized,
        account_broker="local_paper",
        account_environment="PAPER",
        account_access_mode="TRADE_ENABLED",
        policy=base_policy,
        current_equity=100000.0,
    )
    assert res_over.allowed is False
    failed_rules = {c.rule for c in res_over.checks if not c.passed}
    assert "max_risk_per_trade" in failed_rules and "max_position_pct" in failed_rules

    # 6. Total drawdown breach auto-triggers Kill-Switch
    res_dd = RiskGuard.evaluate(
        order_req=valid_buy,
        account_broker="local_paper",
        account_environment="PAPER",
        account_access_mode="TRADE_ENABLED",
        policy=base_policy,
        current_equity=88000.0,
        day_start_equity=92500.0,  # -4.86% daily loss > 4%
        peak_equity=100000.0,  # 12% drawdown > 10%
    )
    assert res_dd.allowed is False
    assert res_dd.auto_trigger_kill_switch is True

    # 7. Active Kill-Switch blocks new BUY opening order, but ALLOWS risk-reducing SELL closing order
    ks_policy = {**base_policy, "kill_switch_active": True, "kill_switch_reason": "人工急停"}
    ks_buy = RiskGuard.evaluate(
        order_req=valid_buy,
        account_broker="local_paper",
        account_environment="PAPER",
        account_access_mode="TRADE_ENABLED",
        policy=ks_policy,
        current_equity=100000.0,
    )
    assert ks_buy.allowed is False

    close_sell = OrderRequest(
        client_order_id="RG-CLOSE",
        symbol="NVDA",
        market="us_equity",
        side="SELL",
        order_type="MARKET",
        quantity=50,
        reference_price=100.0,
    )
    ks_sell = RiskGuard.evaluate(
        order_req=close_sell,
        account_broker="local_paper",
        account_environment="PAPER",
        account_access_mode="TRADE_ENABLED",
        policy=ks_policy,
        current_equity=100000.0,
        existing_symbol_qty=100.0,
        existing_symbol_value=10000.0,
    )
    assert ks_sell.allowed is True and ks_sell.is_closing_order is True


def test_trading_api_end_to_end_secret_isolation_semi_auto_confirm_and_kill_switch(monkeypatch):
    client = TestClient(app)

    # 1. Default local_paper account auto-seeded
    r_list = client.get("/api/trading/accounts")
    assert r_list.status_code == 200
    body = r_list.json()
    assert body["count"] >= 1
    local_acct = next(a for a in body["accounts"] if a["broker"] == "local_paper")

    # 2. Create OKX account with canary secrets -> verify ZERO leakage (INV-07)
    secret_key = "okx-api-key-canary-77889900"
    secret_sec = "okx-secret-canary-11223344"
    secret_pass = "okx-pass-canary-5566"
    r_create = client.post(
        "/api/trading/accounts",
        json={
            "name": "OKX 测试网演练",
            "broker": "okx",
            "environment": "TESTNET",
            "access_mode": "READ_ONLY",
            "credentials": {
                "api_key": secret_key,
                "api_secret": secret_sec,
                "passphrase": secret_pass,
            },
        },
    )
    assert r_create.status_code == 200
    raw_create = json.dumps(r_create.json())
    assert secret_key not in raw_create
    assert secret_sec not in raw_create
    assert secret_pass not in raw_create
    okx_id = r_create.json()["account"]["id"]

    # Inject error transport that echoes secret -> test endpoint MUST sanitize!
    def leak_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text=f"Invalid key {secret_key} / {secret_sec} / {secret_pass}")

    set_adapter_http_client_factory(lambda acct: httpx.Client(transport=httpx.MockTransport(leak_handler)))
    r_test = client.post(f"/api/trading/accounts/{okx_id}/test")
    assert r_test.status_code == 200
    assert r_test.json()["ok"] is False
    raw_test = json.dumps(r_test.json())
    assert secret_key not in raw_test
    assert secret_sec not in raw_test
    assert secret_pass not in raw_test
    set_adapter_http_client_factory(None)

    # 3. Switch to SEMI_AUTO -> submit valid intent -> PENDING_CONFIRM -> confirm -> FILLED
    r_pol = client.post("/api/trading/risk-policy", json={"execution_mode": "SEMI_AUTO"})
    assert r_pol.status_code == 200
    assert r_pol.json()["policy"]["execution_mode"] == "SEMI_AUTO"

    monkeypatch.setattr(
        "trading.execution_service.gateway.get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": 90000.0,
            "quality_status": "REALTIME",
            "status": "OK",
        },
    )
    intent_payload = {
        "account_id": local_acct["id"],
        "symbol": "BTC-USDT",
        "side": "BUY",
        "order_type": "LIMIT",
        "quantity": 0.1,
        "limit_price": 90000.0,
        "reference_price": 90000.0,
        "stop_loss_price": 85000.0,  # risk = $500 = 0.5%, notional = $9,000 = 9%
        "take_profit_price": 100000.0,
        "client_order_id": "E2E-SEMI-001",
        "source": "TREND_PLAN",
    }
    r_intent = client.post("/api/trading/orders/intent", json=intent_payload)
    assert r_intent.status_code == 200
    ord_data = r_intent.json()["order"]
    assert ord_data["status"] == "PENDING_CONFIRM"

    # Idempotency check
    r_dup = client.post("/api/trading/orders/intent", json=intent_payload)
    assert r_dup.status_code == 200 and r_dup.json()["duplicate"] is True

    # Confirm order -> executes on local_paper
    r_confirm = client.post(f"/api/trading/orders/{ord_data['id']}/confirm")
    assert r_confirm.status_code == 200
    assert r_confirm.json()["order"]["status"] == "FILLED"

    # Portfolio overview reflects BTC-USDT holding
    r_port = client.get("/api/trading/portfolio/overview")
    assert r_port.status_code == 200
    positions = r_port.json()["positions"]
    assert any(p["symbol"] == "BTC-USDT" and p["quantity"] == pytest.approx(0.1) for p in positions)

    # 4. LIVE_AUTO requires exact unlock phrase
    assert client.post("/api/trading/unlock-live", json={"confirmation_phrase": "wrong"}).status_code == 400
    r_unlock = client.post("/api/trading/unlock-live", json={"confirmation_phrase": LIVE_UNLOCK_PHRASE})
    assert r_unlock.status_code == 200
    assert r_unlock.json()["policy"]["execution_mode"] == "LIVE_AUTO"
    assert r_unlock.json()["policy"]["live_unlocked"] is True

    # 5. Kill-Switch locks system, downgrades LIVE_AUTO -> SEMI_AUTO, and blocks new BUY
    r_ks = client.post("/api/trading/kill-switch", json={"active": True, "reason": "演练急停"})
    assert r_ks.status_code == 200
    assert r_ks.json()["policy"]["kill_switch_active"] is True
    assert r_ks.json()["policy"]["execution_mode"] == "SEMI_AUTO"

    r_blocked = client.post(
        "/api/trading/orders/intent",
        json={**intent_payload, "client_order_id": "E2E-KS-BLOCKED"},
    )
    assert r_blocked.status_code == 200
    assert r_blocked.json()["order"]["status"] == "RISK_REJECTED"
