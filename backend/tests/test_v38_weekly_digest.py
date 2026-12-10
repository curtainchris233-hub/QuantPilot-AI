"""Tests for `v3.8` PR-C: Automated Weekly Executive Attribution Digest & Multi-Channel Push."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from config import settings
from data_gateway.gateway import gateway
from database import SessionLocal, init_db
from decision.weekly_digest import WeeklyDigestGenerator, compute_iso_period
from main import app
from models.alert import AlertLedger
from models.signal import WeeklyDigest
from models.trade import PortfolioHolding
from sentinel.dispatcher import dispatcher
from sentinel.lease_lock import acquire_worker_lease, release_worker_lease
from worker import main as worker_main, run_weekly_digest


@pytest.fixture(autouse=True)
def _clean_weekly_digest_state(monkeypatch):
    init_db()
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "")
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "DISCORD_WEBHOOK_URL", "")
    monkeypatch.setattr(settings, "PUSHPLUS_TOKEN", "")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "")

    import services.macro_calendar as macro_cal
    import services.market_regime as mkt_regime
    import services.market_temperature as mkt_temp

    monkeypatch.setattr(
        gateway,
        "get_quote",
        lambda sym, **kw: {"symbol": sym, "price": 140.0, "source": "mock", "quality_status": "LIVE"},
    )
    monkeypatch.setattr(
        mkt_regime,
        "get_vix_regime_snapshot",
        lambda **kw: {"vix_spot": 15.8, "vix_term_ratio": 0.89, "hard_brake": False, "regime_label_zh": "常态顺水"},
    )
    monkeypatch.setattr(
        mkt_temp,
        "get_market_temperature_snapshot",
        lambda **kw: {"thermometer": {"temperature_score": 56.4, "zone_label_zh": "温和扩张"}},
    )
    monkeypatch.setattr(
        macro_cal,
        "get_macro_calendar_snapshot",
        lambda **kw: {
            "imminent_high_impact": False,
            "events": [{"name_zh": "美国核心 PCE 物价指数", "scheduled_utc": "2026-12-04 13:30 UTC", "impact": "HIGH"}],
        },
    )

    db = SessionLocal()
    try:
        db.query(WeeklyDigest).delete()
        db.query(AlertLedger).filter(AlertLedger.alert_type == "WEEKLY_DIGEST").delete()
        db.commit()
    finally:
        db.close()
    yield


def test_weekly_digest_5_sections_zero_residual_fx_and_iso_cache():
    ref = datetime(2026, 11, 27, 8, 0, tzinfo=timezone.utc)
    pkey, w_start, w_end = compute_iso_period(ref)
    assert pkey == "2026-W48"
    assert w_start == "2026-11-23"
    assert w_end == "2026-11-29"

    # Seed a cross-FX holding to verify zero-residual Asset Alpha + FX decomposition
    db = SessionLocal()
    try:
        db.query(PortfolioHolding).delete()
        db.add(
            PortfolioHolding(
                symbol="NVDA",
                currency="USD",
                entry_fx_json='{"CNY":7.10,"HKD":7.78,"USD":1.0,"USDT":1.0}',
                quantity=20,
                avg_cost=120.0,
                current_price=140.0,
                market_value=2800.0,
                unrealized_pnl=400.0,
                pnl_percent=16.67,
            )
        )
        db.commit()
    finally:
        db.close()

    d1 = WeeklyDigestGenerator.generate(base_currency="CNY", force_regenerate=False, ref_dt=ref)
    assert d1["status"] == "GENERATED"
    assert d1["period_key"] == "2026-W48"
    assert d1["display_currency"] == "CNY"

    # Zero-residual check across all 3 display currencies
    for ccy in ("CNY", "USD", "HKD"):
        v = d1["multi_fx_views"][ccy]
        assert round(v["asset_alpha_pnl"] + v["fx_translation_pnl"], 2) == v["unrealized_total_pnl"]

    md = d1["markdown"]
    assert "## 1. 多币种账户净值与 Alpha / 汇兑零残差归因" in md
    assert "## 2. FIFO 闭环交易与执行滑点体检" in md
    assert "## 3. 信号战绩记账本、Brier 概率校准与外部接入审计" in md
    assert "## 4. 自动策略舰队与单标的影子会话（双口径）" in md
    assert "## 5. 下周前瞻风险日历与仓位纪律定调" in md

    # Second read hits ISO-week cache and switches active_portfolio currency to USD in 0ms
    d2 = WeeklyDigestGenerator.generate(base_currency="USD", force_regenerate=False, ref_dt=ref)
    assert d2["status"] == "CACHED"
    assert d2["display_currency"] == "USD"
    assert d2["active_portfolio"]["currency"] == "USD"


def test_weekly_digest_separates_fleet_and_single_symbol_shadow_scopes(monkeypatch):
    import engine.autopilot as autopilot
    import trading.shadow_engine as shadow_engine

    monkeypatch.setattr(
        autopilot,
        "get_shadow_autopilot_status",
        lambda **kwargs: {
            "fleet_count": 10,
            "running_count": 10,
            "paused_count": 0,
            "total_equity_cny": 6_744_656.45,
            "total_return_pct": -1.39,
            "total_virtual_trades": 129,
            "worst_drawdown_pct": 4.56,
            "portfolio_max_drawdown_pct": 1.46,
            "latest_watermark_date": "2026-12-09",
        },
    )
    monkeypatch.setattr(
        shadow_engine,
        "list_shadow_sessions",
        lambda: {
            "count": 0,
            "running_count": 0,
            "killed_count": 0,
            "graduation_ready_count": 0,
            "sessions": [],
        },
    )

    result = WeeklyDigestGenerator.generate(
        base_currency="CNY",
        force_regenerate=True,
        ref_dt=datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc),
    )
    shadow = result["shadow"]
    assert shadow["scope_version"] == "dual_scope_v1"
    assert shadow["fleet"]["status"] == "AVAILABLE"
    assert shadow["fleet"]["running_count"] == 10
    assert shadow["fleet"]["fleet_count"] == 10
    assert shadow["single_symbol"]["running_count"] == 0
    assert "自动多标的策略舰队" in result["markdown"]
    assert "单标的影子会话归档（独立口径）" in result["markdown"]
    assert "当前暂无单标的影子会话；这不影响上方自动多标的策略舰队运行" in result["markdown"]


def test_weekly_digest_push_idempotency_worker_lease_and_rbac(monkeypatch):
    sent_calls = []
    monkeypatch.setattr(settings, "DISCORD_WEBHOOK_URL", "https://discord.example.invalid/webhook/test")
    monkeypatch.setattr(dispatcher, "_send_discord", lambda title, body: sent_calls.append((title, len(body))))

    client = TestClient(app)

    # 1) First push dispatches to Discord; second push in same ISO week is idempotently deduped
    r_push1 = client.post("/api/signals/weekly-digest/push", json={"channels": ["discord"], "dedupe": True})
    assert r_push1.status_code == 200
    p1 = r_push1.json()
    assert p1["dispatch"]["sent_count"] == 1
    assert p1["dispatch"]["deduped_count"] == 0
    assert len(sent_calls) == 1

    r_push2 = client.post("/api/signals/weekly-digest/push", json={"channels": ["discord"], "dedupe": True})
    assert r_push2.status_code == 200
    p2 = r_push2.json()
    assert p2["dispatch"]["sent_count"] == 0
    assert p2["dispatch"]["deduped_count"] == 1
    assert len(sent_calls) == 1

    # 2) Worker lease guard skips concurrent weekly-digest execution when lease is held
    held = acquire_worker_lease("worker:weekly-digest", owner_id="other-node-1", ttl_seconds=120)
    assert held["acquired"] is True
    try:
        skipped = run_weekly_digest(include_alerts=False, archive_r2=False, force_lease=False)
        assert skipped["skipped"] is True
        assert skipped["reason"] == "LEASE_HELD"
    finally:
        release_worker_lease("worker:weekly-digest", "other-node-1")

    # Worker CLI `--mode weekly-digest --no-alerts --no-r2` runs cleanly once lease is free
    rc = worker_main(["--mode", "weekly-digest", "--no-alerts", "--no-r2"])
    assert rc == 0

    # 3) Hosted gateway RBAC & monetary privacy redaction
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "gateway-v38-prc")
    pub_headers = {
        "X-QuantPilot-Service-Secret": "gateway-v38-prc",
        "X-QuantPilot-User-Role": "public",
    }
    adm_headers = {
        "X-QuantPilot-Service-Secret": "gateway-v38-prc",
        "X-QuantPilot-User-Role": "admin",
    }

    r_pub = client.get("/api/signals/weekly-digest?base_currency=CNY", headers=pub_headers)
    assert r_pub.status_code == 200
    pub_body = r_pub.json()
    assert pub_body["active_portfolio"]["total_nav"] is None
    assert "¥••••••" in pub_body["markdown"]

    assert (
        client.get("/api/signals/weekly-digest?force_regenerate=true", headers=pub_headers).status_code == 403
    )
    assert client.post("/api/signals/weekly-digest/push", headers=pub_headers).status_code == 403
    assert (
        client.get("/api/signals/weekly-digest?force_regenerate=true", headers=adm_headers).status_code == 200
    )
