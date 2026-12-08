"""旧模拟盘的汇率换算：现金是基础货币，持仓是标的计价货币，不能直接相加/相减。

覆盖两条：
1. 账户权益：HKD 持仓必须按当前汇率折算成 USD，再与 USD 现金相加；
2. 买入扣款：HKD 名义额必须先换算成 USD 再从现金扣除（不能按 1:1 扣）。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import database
from api import signals as signals_api
from main import app
from models.trade import PortfolioHolding, SimulatedAccount, SimulatedOrder

RATES = {"USD": 1.0, "HKD": 7.8, "CNY": 7.1, "USDT": 1.0}


@pytest.fixture()
def client(monkeypatch) -> TestClient:
    database.init_db()
    from services import fx_rates

    monkeypatch.setattr(
        fx_rates, "get_units_per_usd_snapshot", lambda: {"rates_per_usd": dict(RATES), "source": "test"}
    )
    yield TestClient(app)


def _reset_account(cash: float = 100_000.0) -> None:
    db = database.SessionLocal()
    try:
        account = db.query(SimulatedAccount).first()
        if account is None:
            account = SimulatedAccount(base_currency="USD", starting_cash=cash, cash=cash)
            db.add(account)
        account.base_currency = "USD"
        account.cash = cash
        db.query(PortfolioHolding).delete()
        db.query(SimulatedOrder).delete()
        db.commit()
    finally:
        db.close()


def test_account_equity_converts_hkd_holding_to_usd(client):
    _reset_account(100_000.0)
    db = database.SessionLocal()
    try:
        db.add(
            PortfolioHolding(
                symbol="0700.HK",
                currency="HKD",
                quantity=100.0,
                avg_cost=300.0,
                current_price=350.0,
                market_value=35_000.0,
            )
        )
        db.commit()
        account = db.query(SimulatedAccount).first()
        equity = signals_api._account_equity(account, db)
    finally:
        db.close()
    expected = 100_000.0 + 35_000.0 / 7.8
    assert equity == pytest.approx(expected, abs=0.01)
    # 不能是 135000（把 HKD 当 USD）
    assert equity < 110_000.0


def test_buy_hkd_deducts_base_currency_cash(client, monkeypatch):
    _reset_account(100_000.0)
    monkeypatch.setattr(
        signals_api,
        "_fresh_server_quote",
        lambda symbol: {"price": 350.0, "source": "test", "age_minutes": 0.0},
    )

    response = client.post(
        "/api/signals/confirm-order",
        json={
            "symbol": "0700.HK",
            "side": "BUY",
            "shares": 100,
            "price": 350.0,
            "idempotency_key": "fx-accounting-test-1",
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    notional_native = 100 * 350.0
    slippage_native = notional_native * 0.0005
    commission = 1.0
    required_base = (notional_native + slippage_native) / 7.8 + commission
    assert body["cash_after"] == pytest.approx(100_000.0 - required_base, abs=0.02)
    assert body["cash_currency"] == "USD"
    assert body["notional_base"] == pytest.approx(notional_native / 7.8, abs=0.02)
    assert body["fx_rate_to_base"] == pytest.approx(1.0 / 7.8, abs=1e-8)
    # 文案必须写清是港币，不能给港股标美元符号
    assert "HKD" in body["message"]
    assert "$" not in body["message"]

    db = database.SessionLocal()
    try:
        holding = db.query(PortfolioHolding).filter_by(symbol="0700.HK").one()
        assert holding.currency == "HKD"
        assert holding.quantity == pytest.approx(100.0)
        assert holding.market_value == pytest.approx(notional_native)
        account = db.query(SimulatedAccount).first()
        assert account.cash == pytest.approx(100_000.0 - required_base, abs=0.02)
    finally:
        db.close()
    _reset_account(100_000.0)
