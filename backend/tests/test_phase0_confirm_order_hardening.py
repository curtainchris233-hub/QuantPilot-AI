"""Phase 0 回归：旧模拟下单接口不得再用"客户端说多少就成交多少"的方式记账。

修复前：`POST /api/signals/confirm-order` 直接采用请求体 price 作为成交价，
没有任何服务端报价校验，也没有单笔名义额/单标仓位上限。

修复后契约：
1. 存在新鲜服务端报价时，成交价取服务端报价；客户端报价偏离 >2% 直接 409。
2. 没有新鲜报价时允许成交，但必须在响应里明确"成交价未经服务端校验"（不伪装成真实成交）。
3. 单笔名义额不得超过账户权益 25%；单标仓位上限以 `risk_policies.max_position_pct` 为准
   （默认 20%），与交易页“风险策略”显示的数字同源。
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import database
from main import app
from models.market import StockQuote
from models.trade import PortfolioHolding, SimulatedAccount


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


def test_fresh_server_quote_wins_and_deviation_is_rejected(client):
    _reset_account()
    _set_quote("NVDA", 150.0, age_minutes=1.0)

    bad = client.post(
        "/api/signals/confirm-order",
        json={"symbol": "NVDA", "side": "BUY", "shares": 10, "price": 200.0},
    )
    assert bad.status_code == 409, bad.text
    assert bad.json()["detail"]["code"] == "PRICE_DEVIATION"
    assert bad.json()["detail"]["server_price"] == pytest.approx(150.0)

    ok = client.post(
        "/api/signals/confirm-order",
        json={"symbol": "NVDA", "side": "BUY", "shares": 10, "price": 150.0, "idempotency_key": "p0-quote-ok"},
    )
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["filled_price"] == pytest.approx(150.0)
    assert body["price_provenance"].startswith("SERVER:")
    assert "服务端报价" in body["message"]


def test_stale_quote_falls_back_but_is_marked_unverified(client):
    _reset_account()
    _set_quote("AMD", 120.0, age_minutes=120.0)  # 超过 30 分钟新鲜度上限

    r = client.post(
        "/api/signals/confirm-order",
        json={"symbol": "AMD", "side": "BUY", "shares": 10, "price": 120.0, "idempotency_key": "p0-stale-quote"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["price_provenance"] == "CLIENT_UNVERIFIED"
    assert "未经服务端校验" in body["message"]


def test_order_notional_and_position_caps(client):
    _reset_account(100_000.0)
    _set_quote("TSLA", 100.0, age_minutes=1.0)

    # 单笔 30,000 > 25% * 100,000
    too_big = client.post(
        "/api/signals/confirm-order",
        json={"symbol": "TSLA", "side": "BUY", "shares": 300, "price": 100.0},
    )
    assert too_big.status_code == 400, too_big.text
    assert too_big.json()["detail"]["code"] == "ORDER_NOTIONAL_LIMIT"

    # 单票上限取自 risk_policies（默认 20%）：第一笔 14% 通过，第二笔累计 28% 必须拒绝
    codes = []
    for i in range(3):
        r = client.post(
            "/api/signals/confirm-order",
            json={
                "symbol": "TSLA",
                "side": "BUY",
                "shares": 140,
                "price": 100.0,
                "idempotency_key": f"p0-cap-{i}",
            },
        )
        codes.append((r.status_code, r.json().get("detail", {}).get("code") if r.status_code != 200 else None))
    assert codes[0] == (200, None), codes
    assert codes[1] == (400, "POSITION_WEIGHT_LIMIT"), codes


def test_position_cap_follows_risk_policy_not_a_hardcoded_50_pct(client):
    """交易页写着单票上限 20%，下单接口就不能偷偷允许到 50%。"""
    _reset_account(100_000.0)
    _set_quote("MSFT", 100.0, age_minutes=1.0)

    resp = client.post(
        "/api/signals/confirm-order",
        json={"symbol": "MSFT", "side": "BUY", "shares": 250, "price": 100.0, "idempotency_key": "p0-pos-cap"},
    )
    assert resp.status_code == 400, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "POSITION_WEIGHT_LIMIT"
    assert detail["limit_pct"] == pytest.approx(20.0)
    assert detail["projected_weight_pct"] == pytest.approx(25.0)


def _set_risk_policy(**kwargs) -> None:
    from models.trading import RiskPolicy

    db = database.SessionLocal()
    try:
        row = db.query(RiskPolicy).first()
        if row is None:
            row = RiskPolicy()
            db.add(row)
        for key, value in kwargs.items():
            setattr(row, key, value)
        db.commit()
    finally:
        db.close()


def test_kill_switch_blocks_buys_but_allows_exits(client):
    _reset_account(100_000.0)
    _set_quote("NVDA", 100.0, age_minutes=1.0)
    first = client.post(
        "/api/signals/confirm-order",
        json={"symbol": "NVDA", "side": "BUY", "shares": 10, "price": 100.0, "idempotency_key": "ks-buy"},
    )
    assert first.status_code == 200, first.text

    _set_risk_policy(kill_switch_active=True, kill_switch_reason="测试总开关")
    try:
        blocked = client.post(
            "/api/signals/confirm-order",
            json={"symbol": "NVDA", "side": "BUY", "shares": 5, "price": 100.0, "idempotency_key": "ks-buy-2"},
        )
        assert blocked.status_code == 409, blocked.text
        assert blocked.json()["detail"]["code"] == "KILL_SWITCH_ACTIVE"

        sell = client.post(
            "/api/signals/confirm-order",
            json={"symbol": "NVDA", "side": "SELL", "shares": 5, "price": 100.0, "idempotency_key": "ks-sell"},
        )
        assert sell.status_code == 200, sell.text
    finally:
        _set_risk_policy(kill_switch_active=False, kill_switch_reason=None)


def test_daily_order_limit_blocks_the_next_order(client):
    from datetime import datetime

    from models.trade import SimulatedOrder

    _reset_account(100_000.0)
    _set_quote("MU", 100.0, age_minutes=1.0)
    db = database.SessionLocal()
    try:
        today_start = datetime.utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        used = db.query(SimulatedOrder).filter(SimulatedOrder.executed_at >= today_start).count()
    finally:
        db.close()
    _set_risk_policy(max_daily_orders=used + 1)
    try:
        ok = client.post(
            "/api/signals/confirm-order",
            json={"symbol": "MU", "side": "BUY", "shares": 1, "price": 100.0, "idempotency_key": "daily-1"},
        )
        assert ok.status_code == 200, ok.text
        blocked = client.post(
            "/api/signals/confirm-order",
            json={"symbol": "MU", "side": "BUY", "shares": 1, "price": 100.0, "idempotency_key": "daily-2"},
        )
        assert blocked.status_code == 429, blocked.text
        assert blocked.json()["detail"]["code"] == "DAILY_ORDER_LIMIT"
    finally:
        _set_risk_policy(max_daily_orders=15)


def test_gross_exposure_cap_blocks_overinvestment(client):
    _reset_account(100_000.0)
    _set_quote("AVGO", 100.0, age_minutes=1.0)
    _set_risk_policy(max_gross_exposure_pct=20.0)
    try:
        blocked = client.post(
            "/api/signals/confirm-order",
            json={"symbol": "AVGO", "side": "BUY", "shares": 250, "price": 100.0, "idempotency_key": "gross-1"},
        )
        assert blocked.status_code == 400, blocked.text
        detail = blocked.json()["detail"]
        assert detail["code"] == "GROSS_EXPOSURE_LIMIT"
        assert detail["limit_pct"] == pytest.approx(20.0)
        assert detail["projected_gross_pct"] == pytest.approx(25.0)
    finally:
        _set_risk_policy(max_gross_exposure_pct=95.0)
