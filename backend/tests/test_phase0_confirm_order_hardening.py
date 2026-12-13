"""Phase 0 (V-08) 回归：旧模拟下单接口 `POST /api/signals/confirm-order` 已物理退役。

QuantPilot 2.0 契约：
1. `POST /api/signals/confirm-order` 无条件返回 HTTP 410 Gone（`detail.code == "ENDPOINT_RETIRED"`）。
2. 任何买入、卖出、幂等键、新鲜/过期报价或风控状态下，均不得直接写入
   `SimulatedAccount` / `PortfolioHolding` / `SimulatedOrder`，彻底封堵 `$1 + 5bps` 撮合旁路。
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import database
from main import app
from models.market import StockQuote
from models.trade import PortfolioHolding, SimulatedAccount, SimulatedOrder


@pytest.fixture(scope="module")
def client() -> TestClient:
    database.init_db()
    return TestClient(app)


def _reset_account(cash: float = 100_000.0) -> None:
    db = database.SessionLocal()
    try:
        account = db.query(SimulatedAccount).first()
        if account is None:
            account = SimulatedAccount(cash=cash, base_currency="USD")
            db.add(account)
        account.cash = cash
        db.query(PortfolioHolding).delete()
        db.query(SimulatedOrder).delete()
        db.commit()
    finally:
        db.close()


def _set_quote(symbol: str, price: float, age_minutes: float = 0.0) -> None:
    db = database.SessionLocal()
    try:
        row = db.query(StockQuote).filter(StockQuote.symbol == symbol).first()
        if row is None:
            row = StockQuote(symbol=symbol, name=symbol, price=price)
            db.add(row)
        row.price = price
        row.updated_at = datetime.utcnow() - timedelta(minutes=age_minutes)
        db.commit()
    finally:
        db.close()


def _assert_retired_and_ledger_untouched(resp, expected_cash: float = 100_000.0) -> None:
    assert resp.status_code == 410, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "ENDPOINT_RETIRED"
    assert "execution_model.py" in detail["message"]

    db = database.SessionLocal()
    try:
        account = db.query(SimulatedAccount).first()
        assert account is not None
        assert account.cash == pytest.approx(expected_cash)
        assert db.query(PortfolioHolding).count() == 0
        assert db.query(SimulatedOrder).count() == 0
    finally:
        db.close()


def test_confirm_order_retired_on_fresh_quote_and_deviated_price(client):
    _reset_account()
    _set_quote("NVDA", 150.0, age_minutes=1.0)

    bad = client.post(
        "/api/signals/confirm-order",
        json={"symbol": "NVDA", "side": "BUY", "shares": 10, "price": 200.0},
    )
    _assert_retired_and_ledger_untouched(bad)

    ok_payload = client.post(
        "/api/signals/confirm-order",
        json={"symbol": "NVDA", "side": "BUY", "shares": 10, "price": 150.0, "idempotency_key": "p0-quote-ok"},
    )
    _assert_retired_and_ledger_untouched(ok_payload)


def test_confirm_order_retired_on_stale_quote(client):
    _reset_account()
    _set_quote("AMD", 120.0, age_minutes=120.0)

    r = client.post(
        "/api/signals/confirm-order",
        json={"symbol": "AMD", "side": "BUY", "shares": 10, "price": 120.0, "idempotency_key": "p0-stale-quote"},
    )
    _assert_retired_and_ledger_untouched(r)


def test_confirm_order_retired_for_buy_sell_and_oversized_payloads(client):
    _reset_account(100_000.0)
    _set_quote("TSLA", 100.0, age_minutes=1.0)

    for payload in (
        {"symbol": "TSLA", "side": "BUY", "shares": 300, "price": 100.0},
        {"symbol": "TSLA", "side": "BUY", "shares": 10, "price": 100.0, "idempotency_key": "p0-cap-0"},
        {"symbol": "TSLA", "side": "SELL", "shares": 5, "price": 100.0, "idempotency_key": "p0-sell-0"},
        {"symbol": "", "side": "INVALID", "shares": -1, "price": -1},
    ):
        resp = client.post("/api/signals/confirm-order", json=payload)
        _assert_retired_and_ledger_untouched(resp, expected_cash=100_000.0)
