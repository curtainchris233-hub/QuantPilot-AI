"""Tests for `v3.8` PR-B: TradingView Pine v6 Two-Way Webhook Bridge & 3-Gate Audit."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from config import settings
from data_gateway.gateway import gateway
from database import Base, SessionLocal, engine, init_db
from main import app
from models.setting import AppSetting
from models.signal_ledger import SignalLedgerEntry
from models.trade import SimulatedOrder
from models.trading import ExecutionOrder
from services.pine_export import export_symbol_pine_script, generate_pine_v6_script
from services.tv_webhook import TradingViewWebhookEvent, normalize_tradingview_symbol
from trading.execution_service import set_kill_switch, unlock_live_auto


def _fresh_bars(base_px: float = 120.0, count: int = 45):
    today_utc = datetime.now(timezone.utc).date()
    bars = []
    px = base_px
    for i in range(count):
        wave = 1.6 if (i // 5) % 2 == 0 else -0.8
        px = round(max(10.0, px + wave * 0.45), 2)
        d = today_utc - timedelta(days=count - i)
        d_str = d.isoformat()
        bars.append(
            {
                "date": d_str,
                "time": int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp()),
                "label": d_str,
                "open": round(px - 0.6, 2),
                "high": round(px + 1.5, 2),
                "low": round(px - 1.4, 2),
                "close": px,
                "volume": 6_000_000,
            }
        )
    return bars


@pytest.fixture(autouse=True)
def _clean_webhook_state(monkeypatch):
    init_db()
    monkeypatch.setattr(settings, "TRADINGVIEW_WEBHOOK_SECRET", "")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "")
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")

    db = SessionLocal()
    try:
        db.query(TradingViewWebhookEvent).delete()
        db.query(AppSetting).filter(AppSetting.key == "tv_webhook_bridge_config").delete()
        db.query(SignalLedgerEntry).filter(SignalLedgerEntry.source == "TRADINGVIEW_PINE").delete()
        db.query(ExecutionOrder).filter(ExecutionOrder.source == "TRADINGVIEW_WEBHOOK").delete()
        db.commit()
    finally:
        db.close()

    set_kill_switch(active=False, reason="test_reset", cancel_open_orders=False)
    yield


def test_pine_v6_two_way_webhook_export_and_ticker_normalization(monkeypatch):
    bars = _fresh_bars(130.0)
    monkeypatch.setattr(gateway, "get_historical_bars", lambda *a, **kw: bars)
    monkeypatch.setattr(
        gateway,
        "get_trend_bars",
        lambda *a, **kw: (bars, {"source": "mock", "quality_status": "LIVE"}),
    )

    script = generate_pine_v6_script(
        symbol="NVDA",
        interval="1d",
        direction="LONG",
        verdict="GO",
        entry_price=135.0,
        stop_loss=128.0,
        target_1=150.0,
        target_2=160.0,
    )
    assert "enableWebhook" in script
    assert "buildWebhookPayload(" in script
    assert "alert.freq_once_per_bar_close" in script
    assert 'alertcondition(entryCross, title="QuantPilot Entry Trigger"' in script

    exported = export_symbol_pine_script("NVDA", interval="1d")
    wt = exported["webhook_template"]
    assert wt["endpoint_path"] == "/api/qp/signals/webhook/tradingview"
    assert wt["execution_guard"] == "HUMAN_CONFIRM_REQUIRED"
    assert wt["sample_payload"]["symbol"] == "NVDA"
    assert wt["sample_payload"]["webhook_secret"] == "<YOUR_WEBHOOK_SECRET>"

    # Cross-market TradingView ticker normalization
    assert normalize_tradingview_symbol("NASDAQ:NVDA")["canonical"] == "NVDA"
    assert normalize_tradingview_symbol("NYSE:BRK.B")["canonical"] == "BRK.B"
    assert normalize_tradingview_symbol("HKEX:700")["canonical"] == "0700.HK"
    assert normalize_tradingview_symbol("SEHK:09988")["canonical"] == "9988.HK"
    assert normalize_tradingview_symbol("SSE:600519")["canonical"] == "600519.SH"
    assert normalize_tradingview_symbol("SZSE:300750")["canonical"] == "300750.SZ"
    assert normalize_tradingview_symbol("BINANCE:BTCUSDT")["canonical"] == "BTC-USDT"
    assert normalize_tradingview_symbol("OKX:ETHUSDC.P")["canonical"] == "ETH-USDC"


def test_webhook_auth_idempotency_3_gates_and_zero_auto_execution(monkeypatch):
    bars = _fresh_bars(125.0)
    last_px = bars[-1]["close"]
    def _mock_quote(sym, **kw):
        s = str(sym).upper()
        if s == "^VIX":
            return {"symbol": "^VIX", "price": 16.2, "source": "mock", "quality_status": "LIVE"}
        if s == "^VIX3M":
            return {"symbol": "^VIX3M", "price": 18.4, "source": "mock", "quality_status": "LIVE"}
        return {"symbol": sym, "price": last_px, "source": "mock", "quality_status": "LIVE"}

    import intelligence.news_service as news_svc
    import services.macro_calendar as macro_cal
    import services.market_regime as mkt_regime

    monkeypatch.setattr(gateway, "get_historical_bars", lambda *a, **kw: bars)
    monkeypatch.setattr(gateway, "get_quote", _mock_quote)
    monkeypatch.setattr(
        gateway,
        "get_fundamentals",
        lambda sym, **kw: {"symbol": sym, "next_earnings_days": 25},
    )
    monkeypatch.setattr(
        mkt_regime,
        "get_vix_regime_snapshot",
        lambda **kw: {"vix_spot": 16.2, "vix_3m": 18.4, "vix_term_ratio": 0.88, "hard_brake": False, "caution": False},
    )
    monkeypatch.setattr(
        mkt_regime,
        "get_cross_market_liquidity",
        lambda **kw: {"stress_level": "NORMAL", "reduce_half": False},
    )
    monkeypatch.setattr(
        macro_cal,
        "get_macro_calendar_snapshot",
        lambda **kw: {"imminent_high_impact": False, "events": []},
    )
    monkeypatch.setattr(
        news_svc,
        "get_market_news",
        lambda **kw: {"items": [], "quality_status": "LIVE"},
    )

    client = TestClient(app)

    # 1) Unconfigured secret -> 503 fail-closed
    r_unconf = client.post(
        "/api/signals/webhook/tradingview",
        json={"webhook_secret": "anything", "symbol": "NASDAQ:NVDA", "price": last_px},
    )
    assert r_unconf.status_code == 503
    assert r_unconf.json()["detail"]["code"] == "WEBHOOK_SECRET_UNCONFIGURED"

    # 2) Admin generates Fernet-encrypted secret -> raw secret returned ONCE, masked on GET
    r_gen = client.post("/api/signals/webhook/secret", json={"auto_generate": True})
    assert r_gen.status_code == 200
    gen_data = r_gen.json()
    raw_secret = gen_data["generated_secret_once"]
    assert raw_secret.startswith("qp_tv_")
    assert gen_data["configured"] is True
    assert gen_data["secret_source"] == "saved"
    assert raw_secret not in gen_data["secret_masked"]

    r_list0 = client.get("/api/signals/webhook/events")
    assert r_list0.status_code == 200
    assert raw_secret not in r_list0.text

    # 3) Wrong secret -> 401 fail-closed
    r_bad = client.post(
        "/api/signals/webhook/tradingview",
        json={"webhook_secret": "wrong-secret-token", "symbol": "NASDAQ:NVDA", "price": last_px},
    )
    assert r_bad.status_code == 401
    assert r_bad.json()["detail"]["code"] == "WEBHOOK_SECRET_INVALID"

    # 4) Even if policy is unlocked to LIVE_AUTO, external webhooks MUST NEVER auto-fill!
    unlock_live_auto("ENABLE LIVE AUTO")

    db = SessionLocal()
    sim_orders_before = db.query(SimulatedOrder).count()
    db.close()

    valid_payload = {
        "webhook_secret": raw_secret,
        "symbol": "NASDAQ:NVDA",
        "interval": "240",
        "signal_type": "PINE_ENTRY_BREAKOUT",
        "direction": "LONG",
        "price": last_px,
        "stop_loss": round(last_px - 6.0, 2),
        "target_1": round(last_px + 15.0, 2),
        "target_2": round(last_px + 24.0, 2),
        "p_win": 0.64,
        "note": "private desk note",
        "thesis": "private thesis text",
        "invalidation": "private invalidation text",
        "bar_time": 1764201600000,
    }
    r_ok = client.post("/api/signals/webhook/tradingview", json=valid_payload)
    assert r_ok.status_code == 200
    body_ok = r_ok.json()
    assert body_ok["duplicate"] is False
    assert body_ok["auto_executed"] is False
    assert body_ok["human_confirm_required"] is True
    ev = body_ok["event"]
    assert ev["symbol"] == "NVDA"
    assert ev["interval"] == "4h"
    assert ev["verdict"] in ("GO", "GO_SMALLER")
    assert ev["status"] == "PENDING_CONFIRM"
    assert ev["ledger_entry_id"] is not None
    assert ev["trade_plan"]["max_risk_dollars"] is not None
    assert ev["note"] == "private desk note"

    # Verify strict zero auto-fill in both SimulatedOrder & ExecutionOrder
    db = SessionLocal()
    try:
        assert db.query(SimulatedOrder).count() == sim_orders_before
        if ev["execution_order_id"] is not None:
            ord_row = db.query(ExecutionOrder).filter_by(id=ev["execution_order_id"]).first()
            assert ord_row is not None
            assert ord_row.status == "PENDING_CONFIRM"
            assert float(ord_row.filled_qty or 0.0) == 0.0
    finally:
        db.close()

    # 5) Duplicate webhook with identical bar_time -> idempotent return, no duplicate rows
    r_dup = client.post("/api/signals/webhook/tradingview", json=valid_payload)
    assert r_dup.status_code == 200
    assert r_dup.json()["duplicate"] is True
    assert r_dup.json()["event"]["id"] == ev["id"]

    # 6) 18-Law Gate NO_GO block (terrible R:R + low p_win -> negative EV)
    bad_rr_payload = {
        "webhook_secret": raw_secret,
        "symbol": "HKEX:700",
        "interval": "1D",
        "signal_type": "PINE_ENTRY_BREAKOUT",
        "direction": "LONG",
        "price": 400.0,
        "stop_loss": 360.0,  # risk = 40
        "target_1": 404.0,  # reward = 4 (0.1 R:R -> negative EV!)
        "p_win": 0.42,
        "bar_time": 1764205200000,
    }
    r_nogo = client.post("/api/signals/webhook/tradingview", json=bad_rr_payload)
    assert r_nogo.status_code == 200
    ev_nogo = r_nogo.json()["event"]
    assert ev_nogo["symbol"] == "0700.HK"
    assert ev_nogo["verdict"] == "NO_GO"
    assert ev_nogo["status"] == "BLOCKED_BY_GATE"
    assert ev_nogo["ledger_entry_id"] is None
    assert len(ev_nogo["blocking_reasons"]) >= 1

    # 7) Kill-Switch active -> RiskGuard blocks immediately with NO_GO
    set_kill_switch(active=True, reason="极端波动人工熔断测试")
    r_kill = client.post(
        "/api/signals/webhook/test",
        json={"symbol": "BINANCE:BTCUSDT", "price": 90000.0},
    )
    assert r_kill.status_code == 200
    ev_kill = r_kill.json()["event"]
    assert ev_kill["symbol"] == "BTC-USDT"
    assert ev_kill["verdict"] == "NO_GO"
    assert any("RiskGuard" in reason for reason in ev_kill["blocking_reasons"])
    set_kill_switch(active=False, reason="reset")

    # 8) Hosted gateway RBAC check
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "gateway-v38-secret")
    pub_headers = {
        "X-QuantPilot-Service-Secret": "gateway-v38-secret",
        "X-QuantPilot-User-Role": "public",
    }
    adm_headers = {
        "X-QuantPilot-Service-Secret": "gateway-v38-secret",
        "X-QuantPilot-User-Role": "admin",
    }

    r_pub_events = client.get("/api/signals/webhook/events", headers=pub_headers)
    assert r_pub_events.status_code == 200
    public_payload = r_pub_events.json()
    assert public_payload["bridge"]["secret_masked"] == ""
    assert public_payload["bridge"]["updated_at"] is None
    assert public_payload["bridge"]["secret_source"] == "redacted"
    sensitive_keys = {
        "account_equity",
        "cash_available",
        "max_risk_dollars",
        "suggested_shares",
        "quantized_quantity",
        "estimated_allocation",
        "position_cap_dollars",
    }

    def _all_keys(value):
        if isinstance(value, dict):
            found = set(value)
            for child in value.values():
                found.update(_all_keys(child))
            return found
        if isinstance(value, list):
            found = set()
            for child in value:
                found.update(_all_keys(child))
            return found
        return set()

    for item in public_payload["items"]:
        assert item["execution_order_id"] is None
        assert item["ledger_entry_id"] is None
        assert item["blocking_reasons"] == []
        assert item["note"] is None
        assert not (_all_keys(item) & sensitive_keys)
        assert "summary" not in (item.get("risk_guard") or {})
        if item.get("trade_plan"):
            assert item["trade_plan"]["symbol"] == item["symbol"]
            assert "thesis" not in item["trade_plan"]
            assert "invalidation_condition" not in item["trade_plan"]
    assert "private desk note" not in r_pub_events.text
    assert "private thesis text" not in r_pub_events.text
    assert "private invalidation text" not in r_pub_events.text

    # External TradingView POST forwarded by BFF (public role + HMAC webhook_secret) succeeds
    r_ext_via_bff = client.post(
        "/api/signals/webhook/tradingview",
        headers=pub_headers,
        json={
            "webhook_secret": raw_secret,
            "symbol": "SSE:600519",
            "price": 1520.0,
            "stop_loss": 1450.0,
            "target_1": 1680.0,
            "p_win": 0.65,
            "bar_time": 1764288000000,
        },
    )
    assert r_ext_via_bff.status_code == 200
    assert r_ext_via_bff.json()["event"]["symbol"] == "600519.SH"

    # Admin-only endpoints reject public role with 403
    assert client.post("/api/signals/webhook/secret", json={"auto_generate": True}, headers=pub_headers).status_code == 403
    assert client.post("/api/signals/webhook/test", json={"symbol": "NASDAQ:NVDA"}, headers=pub_headers).status_code == 403
    assert client.post("/api/signals/webhook/test", json={"symbol": "NASDAQ:NVDA", "price": last_px}, headers=adm_headers).status_code == 200
