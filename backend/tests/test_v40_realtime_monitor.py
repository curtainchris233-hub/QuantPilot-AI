"""Comprehensive tests for v4.0 Phase 2: Independent Real-Time Monitor, Episode Lifecycle & Unified Notifications."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from config import settings
from database import SessionLocal, init_db
from main import app
from models.monitor import BackgroundJobRun, NotificationDelivery, SignalEvent
from models.trade import PortfolioHolding
from sentinel.notify import (
    build_category_prefix,
    dispatch_unified_notification,
    format_signal_event_payload,
    list_notification_deliveries,
)
from services.realtime_monitor import (
    get_system_reliability_status,
    invalidate_active_events,
    run_monitor_cycle,
    upsert_signal_event,
)
from trend.monitor import _classify_deltas


def _reset_monitor_tables():
    init_db()
    db = SessionLocal()
    try:
        db.query(NotificationDelivery).delete()
        db.query(SignalEvent).delete()
        db.query(BackgroundJobRun).delete()
        db.commit()
    finally:
        db.close()


def _mock_score(symbol: str, inv: float, tim: float, risk: float, price: float = 140.0, chg: float = 1.5, ccy: str = "USD"):
    return {
        "symbol": symbol,
        "price": price,
        "change_percent": chg,
        "currency": ccy,
        "price_as_of": datetime.now(timezone.utc).isoformat(),
        "investment_score": inv,
        "timing_score": tim,
        "risk_score": risk,
        "composite_score": round(0.5 * inv + 0.5 * tim - 0.4 * risk, 1),
        "data_quality": {"score_status": "REALTIME", "quote_source": "okx_public", "quote_quality": "REALTIME"},
        "provenance": {"investment": {"method": "measured_v2", "unavailable_inputs": []}},
    }


def _mock_quote(symbol: str, price: float = 140.0, chg: float = 1.5, quality: str = "REALTIME", age_seconds: int = 5):
    ts = (datetime.now(timezone.utc) - timedelta(seconds=age_seconds)).isoformat()
    return {
        "symbol": symbol,
        "price": price,
        "change_percent": chg,
        "quality_status": quality,
        "source": "mock_realtime",
        "updated_at": ts,
    }


# ---------------------------------------------------------------------------
# 1. Episode Dedupe, Escalation, Invalidation & Same-Day Re-Trigger
# ---------------------------------------------------------------------------


def test_episode_lifecycle_dedupe_invalidation_retrigger_and_escalation(monkeypatch):
    _reset_monitor_tables()
    monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", "123456:tg_secret_token")
    monkeypatch.setattr(settings, "TELEGRAM_CHAT_ID", "99887766")
    monkeypatch.setattr(settings, "BARK_DEVICE_KEY", "bark_secret_device_key")

    tg_ok = MagicMock(status_code=200, headers={"content-type": "application/json"})
    tg_ok.json.return_value = {"ok": True, "result": {"message_id": 42}}
    bark_ok = MagicMock(status_code=200, headers={"content-type": "application/json"})
    bark_ok.json.return_value = {"code": 200, "message": "success"}

    def fake_post(url, json=None, timeout=None, headers=None):
        if "telegram" in url:
            return tg_ok
        if "day.app" in url:
            return bark_ok
        return tg_ok

    base_cand = {
        "symbol": "NVDA",
        "market": "US",
        "category": "STRATEGY_SIGNAL",
        "strategy_name": "ScoreFusion_L2",
        "direction": "LONG",
        "level": "L2",
        "title": "NVDA 满足 L2 交易机会",
        "trigger_price": 140.0,
        "currency": "USD",
        "trigger_basis": "价值 85 / 时机 78 / 风险 30",
        "entry_low": 139.3,
        "entry_high": 140.7,
        "stop_loss": 132.3,
        "target_1": 155.4,
        "target_2": 166.95,
        "risk_reward_ratio": 2.0,
        "risk_budget_pct": 1.5,
        "invalidation_condition": "日线收盘跌破 $132.30 失效",
        "valid_until": "2026-12-25",
        "data_source": "yahoo_v8",
        "data_quality": "REALTIME",
        "data_delay_seconds": 4.2,
        "historical_stats": {"win_rate_pct": 62.5, "settled": 16, "brier_score": 0.19},
        "risk_note": "人工复核仓位后执行",
        "market_event_ts": datetime.now(timezone.utc) - timedelta(seconds=4),
    }

    with patch("sentinel.notify.httpx.post", side_effect=fake_post) as m_post:
        # 1) First trigger -> CREATED, notifies Telegram + Bark, latency <= 60s recorded!
        r1 = upsert_signal_event(base_cand, channels=["telegram", "bark"])
        assert r1["action"] == "CREATED"
        assert r1["event"]["episode_id"] == 1
        assert r1["event"]["state"] == "NOTIFIED"
        assert r1["event"]["confirm_to_handoff_ms"] is not None
        assert r1["event"]["confirm_to_handoff_ms"] <= 60_000
        assert r1["notification"]["sent_count"] == 2
        assert m_post.call_count == 2

        # 2) Same active event -> DEDUPED (zero additional sends!)
        r2 = upsert_signal_event(base_cand, channels=["telegram", "bark"])
        assert r2["action"] == "DEDUPED"
        assert m_post.call_count == 2

        # 3) Price breaks stop_loss -> INVALIDATED + invalidation notice sent!
        inv = invalidate_active_events(
            evaluated_symbols={"NVDA"},
            active_series_this_cycle=set(),
            latest_prices={"NVDA": 130.0},
            channels=["telegram", "bark"],
        )
        assert len(inv) == 1
        assert inv[0]["state"] == "INVALIDATED"
        assert "132.30" in inv[0]["invalidation_reason"]
        assert m_post.call_count == 4

        # 4) Same-day RE-TRIGGER after invalidation -> episode 2, NEVER wrongly suppressed!
        r3 = upsert_signal_event(base_cand, channels=["telegram", "bark"])
        assert r3["action"] == "RETRIGGERED"
        assert r3["event"]["episode_id"] == 2
        assert r3["notification"]["sent_count"] == 2
        assert m_post.call_count == 6

        # 5) Risk ESCALATION on same series (L2 -> L1) -> episode 3, NEVER suppressed!
        esc_cand = {**base_cand, "level": "L1", "title": "NVDA 风险升级至 L1"}
        r4 = upsert_signal_event(esc_cand, channels=["telegram", "bark"])
        assert r4["action"] == "ESCALATED"
        assert r4["event"]["episode_id"] == 3
        assert r4["notification"]["sent_count"] == 2
        assert m_post.call_count == 8

    # Verify unified NotificationDelivery ledger recorded all 8 deliveries with accurate latency
    deliv = list_notification_deliveries(limit=20)
    assert deliv["total"] == 8
    assert all(d["status"] == "PROVIDER_ACCEPTED" for d in deliv["items"])
    assert all(
        d["provider_message_id"] == "42"
        for d in deliv["items"]
        if d["channel"] == "telegram"
    )
    assert all(
        d["provider_message_id"] is None
        for d in deliv["items"]
        if d["channel"] == "bark"
    )
    assert all(d["confirm_to_handoff_ms"] <= 60_000 for d in deliv["items"])


# ---------------------------------------------------------------------------
# 2. Formal Alert Payload Completeness & Dynamic Category Prefixes
# ---------------------------------------------------------------------------


def test_formal_payload_contains_all_required_fields_and_no_mislabeled_prefix():
    ev = {
        "symbol": "600519.SH",
        "market": "CN",
        "direction": "LONG",
        "level": "L2",
        "strategy_name": "ScoreFusion_L2",
        "title": "600519.SH 满足 L2 条件",
        "trigger_price": 1520.0,
        "currency": "CNY",
        "trigger_basis": "价值 82 / 时机 75 / 风险 28",
        "entry_low": 1512.4,
        "entry_high": 1527.6,
        "stop_loss": 1436.4,
        "target_1": 1687.2,
        "target_2": 1812.6,
        "risk_reward_ratio": 2.0,
        "risk_budget_pct": 1.5,
        "invalidation_condition": "日线收盘跌破 ¥1,436.40 作废",
        "valid_until": "2026-12-25",
        "data_source": "tencent_rt",
        "data_quality": "DELAYED",
        "data_delay_seconds": 12.0,
        "historical_stats": {"win_rate_pct": 58.0, "settled": 12, "brier_score": 0.21},
        "risk_note": "A股遵循 T+1 与涨跌停限制",
        "detail_url": "https://qp.example.com/stock/600519.SH",
        "confirmed_ts": datetime(2026, 11, 27, 2, 0, tzinfo=timezone.utc),
    }
    formatted = format_signal_event_payload(ev)
    for token in (
        "600519.SH", "CN", "LONG", "¥1,520.00", "ScoreFusion_L2",
        "¥1,512.40", "¥1,436.40", "¥1,687.20", "1:2.00", "1.5%",
        "2026-12-25", "tencent_rt", "DELAYED", "12 秒", "58.0%", "Brier 0.21",
        "https://qp.example.com/stock/600519.SH", "失效",
    ):
        assert token in formatted["text"], f"Missing {token!r} in text payload"
        assert token in formatted["html"], f"Missing {token!r} in html payload"

    # Accurate category prefixes (zero hardcoded 趋势异动 on kill-switch / price alert)
    assert "紧急熔断" in build_category_prefix("KILL_SWITCH", "L1")
    assert "趋势异动" not in build_category_prefix("KILL_SWITCH", "L1")
    assert "价格/均线" in build_category_prefix("PRICE_ALERT", "L2")
    assert "失效" in build_category_prefix("INVALIDATED", "L2")


# ---------------------------------------------------------------------------
# 3. Real-Time Monitor Cycle: STALE Suppression, Holdings Risk, Anomaly & Self-Alert
# ---------------------------------------------------------------------------


def test_monitor_cycle_blocks_stale_l2_flags_holding_risk_and_anomalies(monkeypatch):
    _reset_monitor_tables()
    monkeypatch.setattr(settings, "PUSHPLUS_TOKEN", "pp_secret_token_test")

    # Seed one real holding with -8% drawdown
    db = SessionLocal()
    try:
        db.query(PortfolioHolding).filter_by(symbol="AAPL").delete()
        db.add(PortfolioHolding(symbol="AAPL", currency="USD", quantity=50.0, avg_cost=220.0, current_price=200.0))
        db.commit()
    finally:
        db.close()

    def fake_quote(sym, force_refresh=True):
        if sym == "NVDA":
            return _mock_quote("NVDA", 145.0, 1.8, quality="STALE", age_seconds=3600)
        if sym == "AAPL":
            return _mock_quote("AAPL", 200.0, -6.2, quality="REALTIME", age_seconds=3)
        if sym == "BTC-USDT":
            return _mock_quote("BTC-USDT", 64000.0, 2.5, quality="REALTIME", age_seconds=2)
        return _mock_quote(sym, 100.0, 0.5, quality="REALTIME", age_seconds=5)

    def fake_eval(sym, save_to_db=False):
        if sym == "NVDA":
            return _mock_score("NVDA", 88, 82, 25, price=145.0)  # L2 scores, but STALE quote!
        if sym == "AAPL":
            return _mock_score("AAPL", 60, 45, 50, price=200.0, chg=-6.2)
        return _mock_score("BTC-USDT", 84, 78, 30, price=64000.0, chg=2.5, ccy="USDT")

    pp_ok = MagicMock(status_code=200, headers={"content-type": "application/json"})
    pp_ok.json.return_value = {"code": 200, "data": "ok_1"}

    with patch("services.realtime_monitor.gateway.get_quote", side_effect=fake_quote), \
         patch("services.realtime_monitor.ScoreFusionEngine.evaluate_symbol", side_effect=fake_eval), \
         patch("sentinel.notify.httpx.post", return_value=pp_ok):
        res = run_monitor_cycle(
            universe=["NVDA", "AAPL", "BTC-USDT"],
            force_all_markets=True,
            include_price_alerts=False,
            channels=["pushplus"],
        )

    assert res["status"] == "OK"
    assert "NVDA" in res["stale_symbols"]
    # NVDA STALE quote MUST NOT generate a formal L2 signal!
    ev_syms = {(e["event"]["symbol"], e["event"]["strategy_name"], e["event"]["level"]) for e in res["events"]}
    assert ("NVDA", "ScoreFusion_L2", "L2") not in ev_syms
    # BTC-USDT REALTIME L2 MUST fire!
    assert ("BTC-USDT", "ScoreFusion_L2", "L2") in ev_syms
    # AAPL held position with -9.09% loss & -6.2% drop MUST fire L1 holding risk & L1 volatility!
    assert ("AAPL", "Holding_Risk_Guard", "L1") in ev_syms
    assert ("AAPL", "Volume_Volatility_Spike", "L1") in ev_syms
    assert res["notifications_sent"] >= 3


def test_monitor_degraded_cycle_emits_system_health_alert(monkeypatch):
    _reset_monitor_tables()
    monkeypatch.setattr(settings, "DISCORD_WEBHOOK_URL", "https://discord.example/api/webhooks/secret")

    dc_ok = MagicMock(status_code=204, headers={})
    unavail = {"symbol": "X", "price": None, "quality_status": "UNAVAILABLE", "source": "none"}

    with patch("services.realtime_monitor.gateway.get_quote", return_value=unavail), \
         patch("sentinel.notify.httpx.post", return_value=dc_ok):
        res = run_monitor_cycle(
            universe=["NVDA", "AAPL", "MSFT"],
            force_all_markets=True,
            include_price_alerts=False,
            channels=["discord"],
        )

    assert res["status"] == "DEGRADED"
    status = get_system_reliability_status()
    mon_job = next(j for j in status["jobs"] if j["job_name"] == "monitor_cycle")
    assert mon_job["latest_status"] == "DEGRADED"
    deliv = list_notification_deliveries(category="SYSTEM_HEALTH")
    assert deliv["total"] == 1
    assert deliv["items"][0]["status"] == "PROVIDER_ACCEPTED"
    assert deliv["items"][0]["provider_message_id"] is None
    assert "secret" not in (deliv["items"][0]["error_detail"] or "")


# ---------------------------------------------------------------------------
# 4. Multi-Delta Chanlun Fix + Secret Redaction + API RBAC + Worker CLI
# ---------------------------------------------------------------------------


def test_chanlun_classify_deltas_preserves_simultaneous_sell_and_zd_breakdown():
    prev = {
        "symbol": "NVDA",
        "latest_signal_key": "1B@2026-11-10",
        "zhongshu_relation": "INSIDE_ZS",
        "daily_stage_label": "中枢震荡",
        "verdict": "NEUTRAL",
        "verdict_label": "中性震荡",
        "levels_summary": "1D 中性",
        "plan_action": "WAIT",
        "plan_action_label": "观望",
        "pending_near_keys": [],
    }
    curr = {
        "symbol": "NVDA",
        "latest_signal_key": "1S@2026-11-27",
        "latest_signal": {"code": "1S", "side": "SELL", "name": "一卖", "label": "2026-11-27", "reason": "顶背驰"},
        "zhongshu_relation": "BELOW_ZD",
        "daily_stage_label": "跌破中枢下沿",
        "last_close": 122.0,
        "verdict": "STRONG_BEAR",
        "verdict_label": "空头共振",
        "stance": "BEARISH",
        "levels_summary": "1D 空头",
        "plan_action": "SHORT_SETUP",
        "plan_action_label": "防守减仓",
        "pending_near": [],
    }
    deltas = _classify_deltas(prev, curr)
    types = {d["change_type"] for d in deltas}
    assert "NEW_SELL_POINT" in types
    assert "ZHONGSHU_BREAKDOWN" in types
    assert all(d["level"] == "L1" for d in deltas)


def test_unified_notifier_unconfigured_honesty_and_secret_redaction(monkeypatch):
    _reset_monitor_tables()
    res = dispatch_unified_notification(
        event_category="TEST",
        level="L2",
        symbol="NVDA",
        title="未配置测试",
        text_body="body",
        channels=["telegram", "bark"],
        record_unconfigured=True,
    )
    assert res["sent_count"] == 0
    assert res["unconfigured_count"] == 2
    assert all(r["status"] == "NOT_CONFIGURED" for r in res["results"])

    # Secret redaction when Telegram returns an error containing token
    monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", "999:tg_super_secret_tok")
    monkeypatch.setattr(settings, "TELEGRAM_CHAT_ID", "12345")
    err_resp = MagicMock(status_code=401, headers={"content-type": "application/json"})
    err_resp.json.return_value = {"ok": False, "description": "Unauthorized 999:tg_super_secret_tok"}
    with patch("sentinel.notify.httpx.post", return_value=err_resp):
        r_err = dispatch_unified_notification(
            event_category="TEST", level="L2", symbol="NVDA", title="Err", text_body="b", channels=["telegram"]
        )
    assert r_err["failed_count"] == 1
    assert "tg_super_secret_tok" not in (r_err["results"][0]["delivery"]["error_detail"] or "")


def test_monitor_api_rbac_and_worker_monitor_once(monkeypatch):
    _reset_monitor_tables()
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "v40-sec-key")
    client = TestClient(app)
    user_hdr = {"X-QuantPilot-Service-Secret": "v40-sec-key", "X-QuantPilot-User-Role": "user"}
    admin_hdr = {"X-QuantPilot-Service-Secret": "v40-sec-key", "X-QuantPilot-User-Role": "admin"}

    assert client.get("/api/monitor/events", headers=user_hdr).status_code == 403
    assert client.get("/api/monitor/deliveries", headers=user_hdr).status_code == 403
    assert client.get("/api/monitor/status", headers=user_hdr).status_code == 403
    assert client.post("/api/monitor/scan", headers=user_hdr, json={}).status_code == 403
    assert client.post("/api/monitor/notify/test", headers=user_hdr, json={}).status_code == 403

    r_status = client.get("/api/monitor/status", headers=admin_hdr)
    assert r_status.status_code == 200
    data = r_status.json()
    assert data["interval_decoupled_from_cache"] is True
    assert data["latency_sla"]["target_handoff_ms"] == 60_000
    assert "telegram" in data["channels"] and "bark" in data["channels"]

    # Worker CLI --mode monitor --once
    import worker

    with patch(
        "services.realtime_monitor.run_monitor_cycle",
        return_value={"status": "OK", "scanned_count": 3, "events_count": 0, "notifications_sent": 0, "invalidated_count": 0},
    ):
        assert worker.main(["--mode", "monitor", "--once", "--force-lease"]) == 0
