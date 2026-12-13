"""QP-023 backend truth checks for paper execution, ledgers, permissions, and partial failures."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import database
from config import settings
from database import SessionLocal, ensure_default_account
from engine import autopilot
from main import app
from models.engine_models import EngineDeployment, EngineStrategyVersion
from models.trade import PortfolioHolding, SimulatedOrder
from models.trading import (
    AccountSnapshot,
    BrokerAccount,
    ExecutionFill,
    ExecutionOrder,
)
from trading import execution_service
from trading.brokers.base import BrokerAdapterError


def _order_payload(**overrides):
    payload = {
        "symbol": "AAPL",
        "side": "BUY",
        "order_type": "LIMIT",
        "quantity": 10,
        "limit_price": 100.0,
        "reference_price": 100.0,
        "stop_loss_price": 90.0,
        "take_profit_price": 120.0,
    }
    payload.update(overrides)
    return payload


@pytest.fixture()
def qp023_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Run every test against a brand-new temporary SQLite database."""
    old_url = str(database.engine.url)
    monkeypatch.setenv("QUANTPILOT_VAULT_KEY_PATH", str(tmp_path / "qp023_vault.key"))
    monkeypatch.delenv("QUANTPILOT_MASTER_KEY", raising=False)
    monkeypatch.setattr(database, "resolve_user_data_dir", lambda: None)
    database.rebind_database_engine(f"sqlite:///{tmp_path / 'qp023.sqlite3'}")
    database.init_db()
    monkeypatch.setattr(
        execution_service.gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": 100.0,
            "quality_status": "REALTIME",
            "status": "OK",
        },
    )
    client = TestClient(app)
    try:
        yield client
    finally:
        client.close()
        execution_service.set_adapter_http_client_factory(None)
        database.rebind_database_engine(old_url)


def _seed_local_account(client: TestClient) -> int:
    response = client.get("/api/trading/accounts")
    assert response.status_code == 200
    account = next(item for item in response.json()["accounts"] if item["broker"] == "local_paper")
    return int(account["id"])


def test_normal_fill_cash_and_fill_ledgers_reconcile_without_live_adapter(
    qp023_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    real_factory = execution_service.create_broker_adapter
    adapter_calls: list[str] = []

    def _only_paper_factory(*args, **kwargs):
        adapter = real_factory(*args, **kwargs)
        adapter_calls.append(adapter.broker_id)
        assert adapter.broker_id == "local_paper"
        return adapter

    monkeypatch.setattr(execution_service, "create_broker_adapter", _only_paper_factory)
    _seed_local_account(qp023_client)

    response = qp023_client.post(
        "/api/trading/orders/intent",
        json=_order_payload(client_order_id="QP023-BUY-1", strategy_id="ma_trend_cross", strategy_version_id=701),
    )
    assert response.status_code == 200, response.text
    order = response.json()["order"]
    assert order["status"] == "FILLED"
    assert order["filled_qty"] == pytest.approx(10.0)
    assert order["broker"] == "local_paper"
    assert order["environment"] == "PAPER"
    assert adapter_calls and set(adapter_calls) == {"local_paper"}

    monkeypatch.setattr(
        execution_service.gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": 110.0,
            "quality_status": "REALTIME",
            "status": "OK",
        },
    )
    sell_response = qp023_client.post(
        "/api/trading/orders/intent",
        json=_order_payload(
            client_order_id="QP023-SELL-1",
            side="SELL",
            quantity=4,
            limit_price=110.0,
            reference_price=110.0,
            stop_loss_price=None,
            take_profit_price=None,
        ),
    )
    assert sell_response.status_code == 200, sell_response.text
    assert sell_response.json()["order"]["status"] == "FILLED"

    db = SessionLocal()
    try:
        simulated = db.query(SimulatedOrder).order_by(SimulatedOrder.id.asc()).all()
        assert len(simulated) == 2
        expected_cash = 100000.0
        for fill in simulated:
            assert fill.status == "FILLED"
            expected_cash += (-fill.notional - fill.commission) if fill.side == "BUY" else (
                fill.notional - fill.commission
            )
            assert fill.cash_after == pytest.approx(expected_cash, abs=1e-4)
        # Limit orders include slippage without ever breaching user limit price:
        # BUY LIMIT @ 100.0 (market 100.0) caps at 100.0; SELL LIMIT @ 110.0 (market 110.0) floors at 110.0.
        assert simulated[0].filled_price == pytest.approx(100.0, abs=1e-9)
        assert simulated[1].filled_price == pytest.approx(110.0, abs=1e-9)
        # Unified execution_model US: buy min commission $1.00; sell $1.00 + 440 * 0.0000278 SEC fee = $1.0122
        expected_sell_fee = round(1.0 + 440.0 * 0.0000278, 4)
        assert simulated[0].commission == pytest.approx(1.0)
        assert simulated[1].commission == pytest.approx(expected_sell_fee, abs=1e-4)

        exec_rows = db.query(ExecutionFill).all()
        assert len(exec_rows) == 2
        assert all(row.venue_fill_id.startswith("local_paper:") for row in exec_rows)
        assert sum(row.fill_qty for row in exec_rows) == pytest.approx(14.0)
        assert sum(row.fee for row in exec_rows) == pytest.approx(1.0 + expected_sell_fee, abs=1e-4)

        persisted_orders = db.query(ExecutionOrder).order_by(ExecutionOrder.id.asc()).all()
        assert len(persisted_orders) == 2
        assert all(row.status == "FILLED" for row in persisted_orders)
        assert [row.accounted_filled_qty for row in persisted_orders] == pytest.approx([10.0, 4.0])
        assert [row.fee for row in persisted_orders] == pytest.approx([1.0, expected_sell_fee], abs=1e-4)
        assert persisted_orders[0].filled_avg_price == pytest.approx(simulated[0].filled_price)
        assert persisted_orders[1].filled_avg_price == pytest.approx(simulated[1].filled_price)

        account = ensure_default_account(db)
        assert account is not None
        local_broker_id = session_default_broker_id(db)
        assert account.cash == pytest.approx(simulated[-1].cash_after, abs=1e-6)
        assert account.cash == pytest.approx(expected_cash, abs=1e-4)
        holding = db.query(PortfolioHolding).filter_by(symbol="AAPL").one()
        assert holding.quantity == pytest.approx(6.0)
        latest_snapshot = (
            db.query(AccountSnapshot)
            .filter_by(account_id=local_broker_id)
            .order_by(AccountSnapshot.synced_at.desc(), AccountSnapshot.id.desc())
            .first()
        )
        assert latest_snapshot is not None
        assert latest_snapshot.available_cash == pytest.approx(account.cash, abs=1e-4)
        assert latest_snapshot.total_equity == pytest.approx(account.cash + holding.market_value, abs=1e-4)
        assert db.query(BrokerAccount).filter(BrokerAccount.environment == "LIVE").count() == 0
        assert db.query(ExecutionOrder).filter(ExecutionOrder.broker != "local_paper").count() == 0
    finally:
        db.close()

    overview = qp023_client.get("/api/trading/portfolio/overview")
    assert overview.status_code == 200
    body = overview.json()
    assert body["partial"] is False
    assert body["errors"] == []
    assert body["available_accounts_count"] == 1
    assert any(
        item["symbol"] == "AAPL"
        and item["quantity"] == pytest.approx(6.0)
        and item["account_id"] == local_broker_id
        for item in body["positions"]
    )


def test_price_unavailable_is_rejected_before_order_creation(
    qp023_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    _seed_local_account(qp023_client)
    monkeypatch.setattr(execution_service.gateway, "get_quote", lambda _symbol: None)

    payload = _order_payload(client_order_id="QP023-NO-PRICE")
    payload.pop("limit_price")
    payload.pop("reference_price")
    response = qp023_client.post("/api/trading/orders/intent", json=payload)

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_ORDER"
    assert "价格不可用" in response.json()["detail"]["message"]
    db = SessionLocal()
    try:
        assert db.query(ExecutionOrder).count() == 0
        assert db.query(SimulatedOrder).count() == 0
    finally:
        db.close()


def test_insufficient_cash_is_failed_with_real_broker_error_and_no_fill(qp023_client: TestClient):
    _seed_local_account(qp023_client)
    db = SessionLocal()
    try:
        account = ensure_default_account(db)
        assert account is not None
        account.cash = 50.0
        db.add(
            AccountSnapshot(
                account_id=session_default_broker_id(db),
                base_currency="USD",
                total_equity=100000.0,
                available_cash=50.0,
                holdings_value=0.0,
                unrealized_pnl=0.0,
                balances_json="[]",
                positions_json="[]",
                synced_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
        )
        db.commit()
    finally:
        db.close()

    response = qp023_client.post(
        "/api/trading/orders/intent",
        json=_order_payload(client_order_id="QP023-NO-CASH", quantity=10),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["order"]["status"] == "FAILED"
    assert body["execution_error"]["code"] == "INSUFFICIENT_CASH"
    assert body["order"]["reject_reason"].startswith("INSUFFICIENT_CASH:")

    db = SessionLocal()
    try:
        assert db.query(SimulatedOrder).count() == 0
        assert db.query(ExecutionFill).count() == 0
        account = ensure_default_account(db)
        assert account is not None and account.cash == pytest.approx(50.0)
    finally:
        db.close()


def test_risk_limit_rejection_is_audited_and_does_not_fill(qp023_client: TestClient):
    _seed_local_account(qp023_client)
    policy = qp023_client.post("/api/trading/risk-policy", json={"max_position_pct": 1.0})
    assert policy.status_code == 200

    response = qp023_client.post(
        "/api/trading/orders/intent",
        json=_order_payload(client_order_id="QP023-RISK-LIMIT", quantity=50),
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["order"]["status"] == "RISK_REJECTED"
    assert body["risk_evaluation"]["allowed"] is False
    assert body["order"]["reject_reason"]

    db = SessionLocal()
    try:
        assert db.query(SimulatedOrder).count() == 0
        assert db.query(ExecutionFill).count() == 0
    finally:
        db.close()


def test_cancel_pending_and_filled_state_machine_preserves_truth(
    qp023_client: TestClient,
):
    _seed_local_account(qp023_client)
    assert qp023_client.post("/api/trading/risk-policy", json={"execution_mode": "SEMI_AUTO"}).status_code == 200

    pending = qp023_client.post(
        "/api/trading/orders/intent",
        json=_order_payload(client_order_id="QP023-CANCEL-PENDING", quantity=5),
    )
    assert pending.status_code == 200, pending.text
    pending_order = pending.json()["order"]
    assert pending_order["status"] == "PENDING_CONFIRM"

    cancelled = qp023_client.post(f"/api/trading/orders/{pending_order['id']}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["order"]["status"] == "CANCELLED"
    assert cancelled.json()["cancel_outcome"] == "CANCELLED"
    assert qp023_client.post(f"/api/trading/orders/{pending_order['id']}/confirm").status_code == 400

    assert qp023_client.post("/api/trading/risk-policy", json={"execution_mode": "READ_ONLY_PAPER"}).status_code == 200
    filled = qp023_client.post(
        "/api/trading/orders/intent",
        json=_order_payload(client_order_id="QP023-CANCEL-FILLED", quantity=1),
    )
    assert filled.status_code == 200, filled.text
    filled_order = filled.json()["order"]
    assert filled_order["status"] == "FILLED"

    cancel_filled = qp023_client.post(f"/api/trading/orders/{filled_order['id']}/cancel")
    assert cancel_filled.status_code == 400
    assert cancel_filled.json()["detail"]["code"] == "CANCEL_FAILED"

    listed = qp023_client.get("/api/trading/orders", params={"status": "FILLED"})
    assert listed.status_code == 200
    matching = [item for item in listed.json()["orders"] if item["id"] == filled_order["id"]]
    assert len(matching) == 1 and matching[0]["status"] == "FILLED"

    db = SessionLocal()
    try:
        assert db.query(SimulatedOrder).count() == 1
        assert db.query(ExecutionFill).count() == 1
    finally:
        db.close()


def test_duplicate_client_order_id_is_idempotent_and_does_not_double_fill(
    qp023_client: TestClient,
):
    _seed_local_account(qp023_client)
    payload = _order_payload(client_order_id="QP023-DUPLICATE", quantity=2)

    first = qp023_client.post("/api/trading/orders/intent", json=payload)
    second = qp023_client.post("/api/trading/orders/intent", json=payload)
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["order"]["id"] == second.json()["order"]["id"]
    assert second.json()["duplicate"] is True
    assert second.json()["order"]["status"] == "FILLED"

    db = SessionLocal()
    try:
        assert db.query(ExecutionOrder).filter_by(client_order_id="QP023-DUPLICATE").count() == 1
        assert db.query(SimulatedOrder).filter_by(idempotency_key="QP023-DUPLICATE").count() == 1
        assert db.query(ExecutionFill).count() == 1
    finally:
        db.close()


def test_sixteen_deployments_remain_sixteen_distinct_instances(
    qp023_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(
        autopilot,
        "_fast_fx_rates_to_usd_and_cny",
        lambda: {
            "USD_TO_USD": 1.0,
            "CNY_TO_USD": 1.0 / 7.2,
            "HKD_TO_USD": 0.128205,
            "USD_CNY": 7.2,
            "fx_source": "qp023_fixed_test_anchor",
            "fx_updated_at": "2026-12-05T00:00:00+00:00",
        },
    )
    db = SessionLocal()
    try:
        for index in range(16):
            version = EngineStrategyVersion(
                template_id=f"qp023_same_name_{index}",
                version_tag=f"v{index + 1}",
                name_zh="同名策略",
                kind="dsl_cross_section",
                universe_ref="pool:US",
                benchmark_symbol="QQQ",
                code_hash=f"qp023-hash-{index}",
                source_code_snapshot="{}",
                params_json="{}",
                verdict="PASS",
            )
            db.add(version)
            db.flush()
            db.add(
                EngineDeployment(
                    name_zh="同名策略",
                    version_id=version.id,
                    mode="VIRTUAL_PAPER",
                    universe_ref="pool:US",
                    benchmark_symbol="QQQ",
                    initial_capital=100000.0,
                    cash=100000.0,
                    current_equity=100000.0,
                    peak_equity=100000.0,
                    status="RUNNING",
                )
            )
        db.commit()
    finally:
        db.close()

    status = autopilot.get_shadow_autopilot_status(ensure_fleet=False)
    deployments = status["deployments"]
    assert status["fleet_count"] == 16
    assert len(deployments) == 16
    assert len({item["id"] for item in deployments}) == 16
    assert len({item["version_id"] for item in deployments}) == 16
    assert {item["name_zh"] for item in deployments} == {"同名策略"}


def test_aggregate_portfolio_keeps_successful_accounts_when_one_account_fails(
    qp023_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    _seed_local_account(qp023_client)
    db = SessionLocal()
    try:
        failing = BrokerAccount(
            name="故障模拟盘",
            broker="local_paper",
            environment="PAPER",
            access_mode="TRADE_ENABLED",
            credentials_encrypted=None,
            config_json="{}",
            status="ACTIVE",
            is_default=False,
        )
        db.add(failing)
        db.commit()
        db.refresh(failing)
        failing_id = int(failing.id)
    finally:
        db.close()

    real_build_adapter = execution_service._build_adapter

    def _partial_failure_adapter(account):
        if int(account.id) == failing_id:
            raise BrokerAdapterError("模拟账户快照读取失败", code="SNAPSHOT_UNAVAILABLE")
        return real_build_adapter(account)

    monkeypatch.setattr(execution_service, "_build_adapter", _partial_failure_adapter)
    accounts_response = qp023_client.get("/api/trading/accounts")
    assert accounts_response.status_code == 200, accounts_response.text
    accounts_body = accounts_response.json()
    assert accounts_body["count"] == 2
    assert accounts_body["available_count"] == 1
    assert accounts_body["unavailable_count"] == 1
    assert accounts_body["partial"] is True
    assert accounts_body["errors"][0]["code"] == "SNAPSHOT_UNAVAILABLE"

    response = qp023_client.get("/api/trading/portfolio/overview")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["accounts_count"] == 2
    assert body["available_accounts_count"] == 1
    assert body["unavailable_accounts_count"] == 1
    assert body["partial"] is True
    assert len(body["errors"]) == 1
    assert body["errors"][0]["account_id"] == failing_id
    assert body["errors"][0]["code"] == "SNAPSHOT_UNAVAILABLE"
    cards = {item["id"]: item for item in body["accounts"]}
    assert cards[failing_id]["data_status"] == "UNAVAILABLE"
    assert cards[failing_id]["error"]["code"] == "SNAPSHOT_UNAVAILABLE"
    assert any(item["data_status"] == "AVAILABLE" and item.get("latest_snapshot") for item in cards.values())
    assert body["totals_by_currency"]


def test_admin_can_read_and_public_is_forbidden(
    qp023_client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
):
    secret = "qp023-test-internal-secret"
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "RUNTIME_MODE", "cloud")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", secret)
    admin = {
        "X-QuantPilot-Service-Secret": secret,
        "X-QuantPilot-User-Role": "admin",
    }
    public = {
        "X-QuantPilot-Service-Secret": secret,
        "X-QuantPilot-User-Role": "public",
    }

    assert qp023_client.get("/api/trading/accounts", headers=admin).status_code == 200
    assert qp023_client.get("/api/trading/orders", headers=admin).status_code == 200
    assert qp023_client.get("/api/trading/accounts", headers=public).status_code == 403
    assert qp023_client.get("/api/trading/orders", headers=public).status_code == 403
    assert qp023_client.get("/api/trading/accounts").status_code == 401
    assert qp023_client.post(
        "/api/trading/orders/intent",
        json=_order_payload(client_order_id="QP023-PUBLIC-BLOCKED"),
        headers=public,
    ).status_code == 403


def session_default_broker_id(db) -> int:
    account = db.query(BrokerAccount).filter_by(broker="local_paper").order_by(BrokerAccount.id.asc()).first()
    assert account is not None
    return int(account.id)
