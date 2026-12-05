"""V7.0 End-to-End Tests: 50/30/20 Fleet, Regime Cash-Shield & ATR Stops, Fernet Resend Vault & Zero Lock-Walls."""

from __future__ import annotations

import json
import math
from datetime import datetime, timedelta
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import database
from config import settings
from engine.autonomous_hub import (
    BRIEF_CACHE_KEY,
    BRIEF_PUBLIC_CACHE_KEY,
    BRIEF_SENT_DATE_KEY,
)
from engine.autopilot import DEFAULT_SHADOW_FLEET, ensure_default_shadow_fleet, get_shadow_autopilot_status
from engine.deployments.deployment_runner import create_deployment, step_deployment
from engine.dsl_compiler import compile_strategy_dsl
from engine.email_vault import EMAIL_VAULT_SETTING_KEY
from engine.opportunity_mailer import _TEST_EMAIL_AUDIT_KEY
from engine.param_parser import compute_code_hash
from main import app
from models.engine_models import (
    EngineDeployment,
    EngineFormalSignal,
    EngineStrategyVersion,
    EngineVirtualOrder,
    EngineVirtualPosition,
    EngineVirtualValuation,
)
from models.monitor import BackgroundJobRun
from models.setting import AppSetting
from intelligence.workbench_service import add_watchlist_item, remove_watchlist_item


@pytest.fixture(autouse=True)
def _clean_v70_vault_and_brief_settings():
    """Keep shared SQLite clean before and after every test so V5.5/V6.x tests stay isolated."""
    database.init_db()
    keys = (
        EMAIL_VAULT_SETTING_KEY,
        BRIEF_CACHE_KEY,
        BRIEF_PUBLIC_CACHE_KEY,
        BRIEF_SENT_DATE_KEY,
        _TEST_EMAIL_AUDIT_KEY,
    )
    db = database.SessionLocal()
    try:
        db.query(AppSetting).filter(AppSetting.key.in_(keys)).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()
    yield
    db2 = database.SessionLocal()
    try:
        db2.query(AppSetting).filter(AppSetting.key.in_(keys)).delete(synchronize_session=False)
        db2.commit()
    finally:
        db2.close()


def _make_series(
    n: int,
    *,
    base: float = 100.0,
    daily_returns: List[float] | None = None,
    drift: float = 0.002,
) -> List[Dict[str, Any]]:
    start = datetime(2026, 1, 5)
    out: List[Dict[str, Any]] = []
    px = base
    d = start
    idx = 0
    while len(out) < n:
        if d.weekday() < 5:
            if daily_returns is not None and idx < len(daily_returns):
                ret = daily_returns[idx]
            else:
                ret = drift + 0.002 * math.sin(idx / 4.0)
            op = px
            cl = max(1.0, op * (1.0 + ret))
            hi = max(op, cl) * 1.008
            lo = min(op, cl) * 0.992
            out.append(
                {
                    "date": d.strftime("%Y-%m-%d"),
                    "open": round(op, 4),
                    "high": round(hi, 4),
                    "low": round(lo, 4),
                    "close": round(cl, 4),
                    "volume": 3_000_000.0,
                }
            )
            px = cl
            idx += 1
        d += timedelta(days=1)
    return out


def _create_test_dsl_version(dsl_dict: Dict[str, Any], tag: str = "v70-test") -> int:
    raw = json.dumps(dsl_dict, ensure_ascii=False, sort_keys=True)
    compile_strategy_dsl(raw)
    ch = compute_code_hash(raw)
    db = database.SessionLocal()
    try:
        ver = EngineStrategyVersion(
            source_id=None,
            template_id=f"test_v70_{ch[:10]}",
            name_zh="V70 单元测试策略",
            kind="dsl_cross_section",
            version_tag=tag,
            code_hash=ch,
            source_code_snapshot=raw,
            params_json="{}",
            universe_ref="pool:US",
            benchmark_symbol="QQQ",
            verdict="PASS",
            verdict_summary_zh="单元测试通过",
            lifecycle_status="PAPER",
            is_archived=False,
        )
        db.add(ver)
        db.commit()
        db.refresh(ver)
        return int(ver.id)
    finally:
        db.close()


def _cleanup_deployment(dep_id: int) -> None:
    db = database.SessionLocal()
    try:
        db.query(EngineFormalSignal).filter_by(deployment_id=dep_id).delete(synchronize_session=False)
        db.query(EngineVirtualOrder).filter_by(deployment_id=dep_id).delete(synchronize_session=False)
        db.query(EngineVirtualPosition).filter_by(deployment_id=dep_id).delete(synchronize_session=False)
        db.query(EngineVirtualValuation).filter_by(deployment_id=dep_id).delete(synchronize_session=False)
        db.query(EngineDeployment).filter_by(id=dep_id).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def test_v70_50_30_20_fleet_allocation_and_cny_usd_valuation():
    assert len(DEFAULT_SHADOW_FLEET) == 10
    universes = {spec["universe_ref"] for spec in DEFAULT_SHADOW_FLEET}
    assert {"pool:US", "pool:US_BROAD", "pool:US_ETF", "pool:HK", "pool:CN", "pool:CRYPTO"} == universes

    ensure_default_shadow_fleet()
    status = get_shadow_autopilot_status(ensure_fleet=False)
    assert status["fleet_count"] >= 10
    assert status["total_initial_capital"] >= 900_000.0
    assert status["total_equity_cny"] > status["total_equity"] * 6.0
    assert status["usd_cny_rate"] > 5.0

    currencies = {d.get("account_currency") for d in status["deployments"]}
    assert {"USD", "HKD", "CNY"}.issubset(currencies)


def test_v70_regime_cash_shield_scales_down_exposure_in_bear_market():
    ver_id = _create_test_dsl_version(
        {
            "name_zh": "弱市现金护盾测试",
            "universe": "pool:US",
            "benchmark_symbol": "QQQ",
            "rebalance": "daily",
            "top_n": 1,
            "weight_scheme": "equal",
            "filter": "close > 1",
            "order_by": "rank(ret_5d)",
        }
    )
    dep = create_deployment(
        {
            "version_id": ver_id,
            "name_zh": "V70 弱市保护伞测试盘",
            "mode": "VIRTUAL_PAPER",
            "universe_ref": "pool:US",
            "benchmark_symbol": "QQQ",
            "initial_capital": 100_000.0,
        }
    )
    dep_id = int(dep["id"])
    try:
        # Stock NVDA trends gently up, while benchmark QQQ is in a clear downtrend (< SMA50/SMA200 & 20d < -3%)
        qqq_rets = [0.001] * 210 + [-0.006] * 30
        bars = {
            "NVDA": _make_series(240, base=100.0, drift=0.002),
            "QQQ": _make_series(240, base=500.0, daily_returns=qqq_rets),
        }
        res = step_deployment(dep_id, bars_by_symbol=bars, lookback_bars=3, enforce_freshness=False)
        sigs = res["new_signals"]
        assert len(sigs) >= 1
        # Normally top_n=1 equal weight targets ~95% weight; under Bear Regime Cash-Shield (0.40x), target <= 40%!
        entry_sig = sigs[0]
        assert entry_sig["target_weight_pct"] <= 40.5
        assert "大盘弱势保护伞" in entry_sig["reason_zh"]
    finally:
        _cleanup_deployment(dep_id)


def test_v70_daily_atr_hard_stop_and_trailing_profit_lock():
    # Monthly rebalance ensures mid-month exits can ONLY come from daily ATR Stop / Trailing Profit Lock!
    ver_id = _create_test_dsl_version(
        {
            "name_zh": "单票ATR止损止盈测试",
            "universe": "pool:US",
            "benchmark_symbol": "QQQ",
            "rebalance": "monthly",
            "top_n": 1,
            "weight_scheme": "equal",
            "filter": "close > 1",
            "order_by": "rank(close)",
        }
    )

    # Case A: Daily Hard Stop (`RISK_STOP` on -12% crash bar)
    dep_stop = create_deployment(
        {
            "version_id": ver_id,
            "name_zh": "V70 单票硬止损测试盘",
            "mode": "VIRTUAL_PAPER",
            "universe_ref": "pool:US",
            "benchmark_symbol": "QQQ",
            "initial_capital": 100_000.0,
        }
    )
    dep_stop_id = int(dep_stop["id"])
    try:
        nvda_stop_rets = [0.001] * 85 + [-0.14, -0.01, 0.0]
        res_stop = step_deployment(
            dep_stop_id,
            bars_by_symbol={"NVDA": _make_series(88, base=100.0, daily_returns=nvda_stop_rets)},
            benchmark_bars=_make_series(88, base=450.0, drift=0.002),
            lookback_bars=30,
            enforce_freshness=False,
        )
        actions_stop = [s["action"] for s in res_stop["new_signals"]]
        assert "ENTRY" in actions_stop
        assert "RISK_STOP" in actions_stop
    finally:
        _cleanup_deployment(dep_stop_id)

    # Case B: Daily Trailing Profit Lock (`EXIT` after >= +18% rally followed by -7% pullback from peak)
    dep_trail = create_deployment(
        {
            "version_id": ver_id,
            "name_zh": "V70 移动止盈锁利测试盘",
            "mode": "VIRTUAL_PAPER",
            "universe_ref": "pool:US",
            "benchmark_symbol": "QQQ",
            "initial_capital": 100_000.0,
        }
    )
    dep_trail_id = int(dep_trail["id"])
    try:
        # Steady +0.1%/day for 75 bars, then 6 strong +3.2% bars (> +20% open gain), then -9% pullback bar
        nvda_trail_rets = [0.001] * 75 + [0.032] * 6 + [-0.09, 0.0]
        res_trail = step_deployment(
            dep_trail_id,
            bars_by_symbol={"NVDA": _make_series(83, base=100.0, daily_returns=nvda_trail_rets)},
            benchmark_bars=_make_series(83, base=450.0, drift=0.002),
            lookback_bars=28,
            enforce_freshness=False,
        )
        exit_sigs = [s for s in res_trail["new_signals"] if s["action"] == "EXIT"]
        assert len(exit_sigs) >= 1
        assert "触发移动止盈锁利" in exit_sigs[0]["reason_zh"]
    finally:
        _cleanup_deployment(dep_trail_id)


def test_v70_resend_fernet_vault_env_priority_masking_and_anti_tamper(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "RUNTIME_MODE", "cloud")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "v70-gateway-secret-key")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "")
    monkeypatch.setattr(settings, "ALERT_EMAIL_TO", "")
    monkeypatch.setattr(settings, "DAILY_REPORT_RECIPIENTS", "")
    monkeypatch.setattr(settings, "SMTP_HOST", "")

    client = TestClient(app)
    pub_hdr = {
        "X-QuantPilot-Service-Secret": "v70-gateway-secret-key",
        "X-QuantPilot-User-Role": "public",
    }
    admin_hdr = {
        "X-QuantPilot-Service-Secret": "v70-gateway-secret-key",
        "X-QuantPilot-User-Role": "admin",
    }

    # 0. Anonymous public visitor CANNOT write email vault in cloud mode (SEC-02)
    r_pub_write = client.post(
        "/api/engine/autopilot/email-vault",
        headers=pub_hdr,
        json={
            "api_key": "re_example_placeholder",
            "alert_email_to": "captain@example.com",
            "send_test_now": False,
        },
    )
    assert r_pub_write.status_code == 403, r_pub_write.text

    # 1. Admin save encrypts into DB and NEVER echoes raw key
    r_save = client.post(
        "/api/engine/autopilot/email-vault",
        headers=admin_hdr,
        json={
            "api_key": "re_example_placeholder",
            "alert_email_to": "captain@example.com",
            "send_test_now": False,
        },
    )
    assert r_save.status_code == 200, r_save.text
    body = r_save.json()
    assert body["configured"] is True
    assert body["ready_to_send"] is True
    assert body["key_source"] == "DB_ENCRYPTED"
    assert body["requires_email_verification_to_modify"] is True
    assert body["recipients_masked"] == ["ca***n@example.com"]
    assert "re_example_placeholder" not in r_save.text
    assert "captain@example.com" not in r_save.text

    # Verify DB stores Fernet ciphertext, never plaintext
    db = database.SessionLocal()
    try:
        row = db.query(AppSetting).filter_by(key=EMAIL_VAULT_SETTING_KEY).first()
        assert row is not None
        assert "fernet:v1:" in (row.value_json or "")
        assert "re_example_placeholder" not in (row.value_json or "")
        assert "captain@example.com" not in (row.value_json or "")
    finally:
        db.close()

    # 2. Anti-tamper guard: non-admin overwrite attempt (even with email match) is strictly blocked with 403!
    r_hijack = client.post(
        "/api/engine/autopilot/email-vault",
        headers=pub_hdr,
        json={"verify_current_email": "captain@example.com", "alert_email_to": "hijacker@example.com"},
    )
    assert r_hijack.status_code == 403

    # 3. Admin update succeeds and triggers test email to verified configured recipient!
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"id": "re_msg_v70_vault"}
    with patch("sentinel.email_providers.httpx.post", return_value=mock_resp):
        r_upd = client.post(
            "/api/engine/autopilot/email-vault",
            headers=admin_hdr,
            json={
                "alert_email_to": "newcaptain@example.com",
                "send_test_now": True,
            },
        )
    assert r_upd.status_code == 200, r_upd.text
    assert r_upd.json()["recipients_masked"] == ["ne***n@example.com"]
    assert r_upd.json()["test_email_result"]["ok"] is True, r_upd.json()["test_email_result"]

    # 4. Env var RESEND_API_KEY strictly overrides DB vault as #1 priority.
    # Anonymous callers get aggregate readiness only; recipient identity and config provenance stay admin-only.
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_env_priority_placeholder")
    r_status_public = client.get("/api/engine/autopilot/email-vault", headers=pub_hdr)
    assert r_status_public.status_code == 200
    public_status = r_status_public.json()
    assert public_status["configured"] is True
    assert public_status["key_source"] == "REDACTED"
    assert public_status["recipients_masked"] == []
    assert public_status["recipient_count"] == 0
    assert public_status["custom_sender_configured"] is False
    assert public_status["updated_at"] is None
    assert "example.com" not in r_status_public.text

    r_status_admin = client.get("/api/engine/autopilot/email-vault", headers=admin_hdr)
    assert r_status_admin.status_code == 200
    assert r_status_admin.json()["key_source"] == "ENV"
    assert r_status_admin.json()["env_key_locked"] is True
    assert r_status_admin.json()["recipients_masked"] == ["ne***n@example.com"]


def test_v70_zero_lockwalls_public_brief_monitor_cron_and_isolated_event_analyze(monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "RUNTIME_MODE", "cloud")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "v70-gateway-secret-key")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "")
    monkeypatch.setattr(settings, "LLM_API_KEY", "")

    # Seed a private owner watchlist symbol ("ZZPRIV", not in 708 built-in catalog) to prove public isolation
    add_watchlist_item("ZZPRIV", note="Private Owner Stock")

    try:
        client = TestClient(app)
        pub_hdr = {
            "X-QuantPilot-Service-Secret": "v70-gateway-secret-key",
            "X-QuantPilot-User-Role": "public",
        }
        admin_hdr = {
            "X-QuantPilot-Service-Secret": "v70-gateway-secret-key",
            "X-QuantPilot-User-Role": "admin",
        }
        cron_hdr = {
            "X-QuantPilot-Service-Secret": "v70-gateway-secret-key",
            "X-QuantPilot-User-Role": "cron",
        }

        synth_bars = {
            "NVDA": _make_series(90, base=120.0, drift=0.003),
            "AVGO": _make_series(90, base=150.0, drift=0.0025),
            "MSFT": _make_series(90, base=410.0, drift=0.002),
            "QQQ": _make_series(90, base=480.0, drift=0.0015),
            "SPY": _make_series(90, base=560.0, drift=0.0012),
        }

        # 0. Public visitor CANNOT invoke cron-tick or inject bars_by_symbol (SEC-01/SEC-02)
        r_pub_tick = client.post(
            "/api/engine/autopilot/cron-tick",
            headers=pub_hdr,
            json={"mode": "morning_brief", "dispatch_email": False},
        )
        assert r_pub_tick.status_code == 403

        # 1. Admin cron-tick (`morning_brief`) with synthetic bars advances fleet & writes durable BackgroundJobRun
        with patch(
            "engine.autonomous_hub.scan_quant_analysis_radar",
            return_value={"items": []},
        ):
            r_tick = client.post(
                "/api/engine/autopilot/cron-tick",
                headers=admin_hdr,
                json={
                    "mode": "morning_brief",
                    "dispatch_email": False,
                    "bars_by_symbol": synth_bars,
                },
            )
        assert r_tick.status_code == 200, r_tick.text
        tick_body = r_tick.json()
        assert tick_body["ok"] is True
        assert tick_body["morning_brief"]["available"] is True

        # Dedicated `cron` role can execute `if_stale` without injecting synthetic bars and returns `skipped_fresh=True`
        r_stale = client.post(
            "/api/engine/autopilot/cron-tick",
            headers=cron_hdr,
            json={"mode": "if_stale", "max_age_minutes": 360},
        )
        assert r_stale.status_code == 200
        assert r_stale.json()["skipped_fresh"] is True

        db = database.SessionLocal()
        try:
            job_cnt = db.query(BackgroundJobRun).filter(BackgroundJobRun.job_name == "monitor_cycle").count()
            assert job_cnt >= 1
        finally:
            db.close()

        # 2. Public Shadow Daily Brief & Monitor Feed work with zero admin lock walls (HTTP 200)
        with patch(
            "engine.autonomous_hub.scan_quant_analysis_radar",
            return_value={"items": []},
        ):
            r_brief = client.get("/api/engine/autopilot/daily-brief", headers=pub_hdr)
        assert r_brief.status_code == 200, r_brief.text
        assert r_brief.json()["available"] is True
        assert len(r_brief.json()["markdown"]) > 40

        with patch("intelligence.anomaly_radar.scan_anomaly_radar", return_value={"items": []}):
            r_mon = client.get("/api/engine/autopilot/monitor-feed", headers=pub_hdr)
        assert r_mon.status_code == 200, r_mon.text
        assert r_mon.json()["available"] is True
        assert set(r_mon.json()["active_counts"].keys()) == {"L1", "L2", "L3"}

        # 3. Public News Event Impact Analysis works (HTTP 200) AND isolates private owner watchlist!
        with patch("intelligence.event_analyzer.gateway.get_quote", return_value={"price": 140.0, "change_percent": 2.1}):
            r_ev = client.post(
                "/api/intelligence/analyze-event",
                headers=pub_hdr,
                json={
                    "news_id": "v70_pub_news_1",
                    "title": "NVDA announces next-gen AI data center GPU architecture",
                    "summary": "Strong hyperscaler demand across cloud providers.",
                    "market": "us_equity",
                    "symbols": ["NVDA", "ZZPRIV"],
                },
            )
        assert r_ev.status_code == 200, r_ev.text
        ev_assets = {a["symbol"]: a for a in (r_ev.json().get("affected_assets") or [])}
        assert ev_assets["ZZPRIV"]["in_watchlist"] is False
        assert ev_assets["ZZPRIV"]["in_portfolio"] is False

        # 4. Real-money broker & live unlock remain strictly 403!
        assert client.get("/api/trading/accounts", headers=pub_hdr).status_code == 403
        assert client.post("/api/trading/unlock-live", headers=pub_hdr, json={}).status_code == 403
    finally:
        remove_watchlist_item("ZZPRIV")
