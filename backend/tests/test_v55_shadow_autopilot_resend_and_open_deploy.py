"""V5.5 End-to-End Tests: Autonomous Shadow Virtual-Paper Autopilot, Resend API-Key Priority & Zero-Admin-Crash Deploy."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

import database
import worker
from config import settings
from engine.autopilot import (
    DEFAULT_SHADOW_FLEET,
    ensure_default_shadow_fleet,
    get_shadow_autopilot_status,
    run_shadow_autopilot_cycle,
)
from engine.opportunity_mailer import (
    dispatch_opportunity_alert_emails,
    render_opportunity_email_html,
    render_opportunity_email_text,
)
from main import app
from models.engine_models import (
    EngineDeployment,
    EngineFormalSignal,
    EngineStrategyVersion,
    EngineVirtualOrder,
    EngineVirtualPosition,
    EngineVirtualValuation,
)
from sentinel.dispatcher import AlertDispatcher
from sentinel.email_providers import (
    DEFAULT_RESEND_FROM,
    email_config_public,
    resolve_email_provider,
    resolve_resend_from,
)


def _make_bars(symbol: str, n: int = 90, *, drift: float = 0.0025, base: float = 100.0) -> List[Dict[str, Any]]:
    start = datetime(2026, 6, 1)
    out: List[Dict[str, Any]] = []
    px = base
    d = start
    idx = 0
    while len(out) < n:
        if d.weekday() < 5:
            wave = 1.0 + drift + 0.006 * math.sin(idx / 5.0)
            op = px
            cl = max(1.0, op * wave)
            hi = max(op, cl) * 1.01
            lo = min(op, cl) * 0.99
            out.append(
                {
                    "date": d.strftime("%Y-%m-%d"),
                    "open": round(op, 4),
                    "high": round(hi, 4),
                    "low": round(lo, 4),
                    "close": round(cl, 4),
                    "volume": 2_500_000.0 + (idx % 7) * 120_000.0,
                }
            )
            px = cl
            idx += 1
        d += timedelta(days=1)
    return out


def test_default_shadow_fleet_idempotent_bootstrap():
    database.init_db()
    first = ensure_default_shadow_fleet()
    assert first["ensured"] is True
    assert len(first["default_deployment_ids"]) == len(DEFAULT_SHADOW_FLEET)

    second = ensure_default_shadow_fleet()
    assert second["created_versions"] == 0
    assert second["created_deployments"] == 0
    assert second["default_deployment_ids"] == first["default_deployment_ids"]

    status = get_shadow_autopilot_status(ensure_fleet=False)
    assert status["autopilot_enabled"] is True
    assert status["default_execution_mode"] == "VIRTUAL_PAPER"
    assert status["live_trading_locked"] is True
    assert status["fleet_count"] >= len(DEFAULT_SHADOW_FLEET)
    assert status["total_initial_capital"] >= 300_000.0


def test_resend_api_key_strictly_first_priority_with_default_sender(monkeypatch):
    # Even when SMTP is also configured AND ALERT_EMAIL_FROM is left blank,
    # RESEND_API_KEY must win as #1 priority and default to onboarding@resend.dev.
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "auto")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_example_placeholder")
    monkeypatch.setattr(settings, "ALERT_EMAIL_FROM", "")
    monkeypatch.setattr(settings, "ALERT_EMAIL_TO", "trader@example.com")
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.com")
    monkeypatch.setattr(settings, "SMTP_USER", "smtp_user@example.com")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "smtp_pass_placeholder")

    assert resolve_email_provider() == "resend"
    assert resolve_resend_from() == DEFAULT_RESEND_FROM
    pub = email_config_public()
    assert pub["provider"] == "resend"
    assert pub["configured"] is True
    assert pub["resend_priority"] is True
    assert pub["using_default_resend_from"] is True
    assert pub["sandbox_sender"] is True
    assert pub["sandbox_note_zh"] is not None
    assert AlertDispatcher.configured_channels()["resend"] is True

    # Without RESEND_API_KEY and without SMTP, must honestly report unconfigured.
    monkeypatch.setattr(settings, "RESEND_API_KEY", "")
    monkeypatch.setattr(settings, "SMTP_HOST", "")
    monkeypatch.setattr(settings, "SMTP_USER", "")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "")
    assert resolve_email_provider() is None
    assert email_config_public()["configured"] is False


def test_shadow_autopilot_cycle_virtual_fills_resend_alert_and_replay_idempotency(monkeypatch):
    database.init_db()
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "auto")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_example_placeholder")
    monkeypatch.setattr(settings, "ALERT_EMAIL_FROM", "")
    monkeypatch.setattr(settings, "ALERT_EMAIL_TO", "alpha@example.com")

    # Reset the 3 default fleet deployments cleanly so this test is 100% deterministic across repeated pytest runs
    db = database.SessionLocal()
    try:
        tpl_ids = [s["template_id"] for s in DEFAULT_SHADOW_FLEET]
        vers = db.query(EngineStrategyVersion).filter(EngineStrategyVersion.template_id.in_(tpl_ids)).all()
        ver_ids = [v.id for v in vers]
        if ver_ids:
            deps = db.query(EngineDeployment).filter(EngineDeployment.version_id.in_(ver_ids)).all()
            dep_ids = [d.id for d in deps]
            if dep_ids:
                db.query(EngineFormalSignal).filter(EngineFormalSignal.deployment_id.in_(dep_ids)).delete(
                    synchronize_session=False
                )
                db.query(EngineVirtualOrder).filter(EngineVirtualOrder.deployment_id.in_(dep_ids)).delete(
                    synchronize_session=False
                )
                db.query(EngineVirtualPosition).filter(EngineVirtualPosition.deployment_id.in_(dep_ids)).delete(
                    synchronize_session=False
                )
                db.query(EngineVirtualValuation).filter(EngineVirtualValuation.deployment_id.in_(dep_ids)).delete(
                    synchronize_session=False
                )
            for d in deps:
                db.delete(d)
        db.commit()
    finally:
        db.close()

    synthetic_bars = {
        "NVDA": _make_bars("NVDA", n=95, drift=0.0040, base=120.0),
        "AVGO": _make_bars("AVGO", n=95, drift=0.0032, base=155.0),
        "MSFT": _make_bars("MSFT", n=95, drift=0.0022, base=410.0),
        "AAPL": _make_bars("AAPL", n=95, drift=0.0018, base=210.0),
        "AMZN": _make_bars("AMZN", n=95, drift=0.0028, base=185.0),
        "QQQ": _make_bars("QQQ", n=95, drift=0.0015, base=480.0),
        "SPY": _make_bars("SPY", n=95, drift=0.0012, base=560.0),
    }

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"id": "re_msg_v55_001"}

    with patch("sentinel.email_providers.httpx.post", return_value=mock_resp) as mock_post:
        first_run = run_shadow_autopilot_cycle(
            lookback_bars=15,
            dispatch_email=True,
            bars_by_symbol_override=synthetic_bars,
            include_legacy_shadow=False,
        )

    assert first_run["ok"] is True
    assert first_run["deployments_scanned"] >= 3
    assert first_run["total_new_signals"] > 0
    assert first_run["total_filled_orders"] > 0
    assert first_run["email_delivery"]["status"] == "NO_FORMAL_SIGNALS"
    assert first_run["email_delivery"]["signals_count"] == 0
    assert mock_post.call_count == 0

    # Replay on exact same bars -> ZERO duplicate orders, ZERO duplicate signals, ZERO duplicate emails!
    with patch("sentinel.email_providers.httpx.post", return_value=mock_resp) as mock_post_replay:
        replay_run = run_shadow_autopilot_cycle(
            lookback_bars=15,
            dispatch_email=True,
            bars_by_symbol_override=synthetic_bars,
            include_legacy_shadow=False,
        )

    assert replay_run["total_processed_bars"] == 0
    assert replay_run["total_new_signals"] == 0
    assert replay_run["total_filled_orders"] == 0
    assert mock_post_replay.call_count == 0


def test_opportunity_mailer_refuses_research_and_only_sends_current_formal_signal(monkeypatch):
    database.ensure_engine_tables()
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "auto")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_example_placeholder")
    monkeypatch.setattr(settings, "ALERT_EMAIL_TO", "alpha@example.com")

    today = datetime.now(timezone.utc).date()
    valid_until = (today + timedelta(days=1)).isoformat()
    expensive_version = 9_990_001
    expensive_deployment = 9_990_002

    def _signal(suffix: str, classification: str) -> EngineFormalSignal:
        return EngineFormalSignal(
            signal_uid=f"sig_delivery_guard_{suffix}",
            dedupe_key=f"dep:delivery-guard:{suffix}",
            deployment_id=expensive_deployment,
            version_id=expensive_version,
            version_tag="delivery-guard",
            strategy_name_zh="邮件分级回归策略",
            classification=classification,
            symbol=f"GUARD{suffix.upper()}",
            symbol_name=f"GUARD{suffix.upper()}",
            market="US",
            timeframe="1d",
            bar_date=today.isoformat(),
            valid_until_date=valid_until,
            action="ENTRY",
            prev_weight_pct=0.0,
            target_weight_pct=10.0,
            reference_price=100.0,
            price_kind="CLOSED_BAR_CLOSE_WAIT_NEXT_OPEN",
            invalidation_price=95.0,
            data_quality="VERIFIED",
            opportunity_status="NEW",
            execution_status="VIRTUAL_PENDING",
            delivery_status="NOT_CONFIGURED",
            outcome_status="PENDING_WINDOW",
            reason_zh="仅用于邮件等级隔离回归。",
            detail_json="{}",
        )

    db = database.SessionLocal()
    try:
        research = _signal("research", "RESEARCH_OBSERVE")
        formal = _signal("formal", "FORMAL")
        db.add_all([research, formal])
        db.commit()
        research_id = int(research.id)
        formal_id = int(formal.id)
    finally:
        db.close()

    sent = SimpleNamespace(
        ok=True,
        status="SENT",
        delivery_stage="PROVIDER_ACCEPTED",
        provider="resend",
        message_id="mail_delivery_guard",
        error=None,
    )
    try:
        research_preview = {
            "classification": "RESEARCH_OBSERVE",
            "symbol": "RESEARCH",
            "market": "US",
            "strategy_name_zh": "研究预览",
            "bar_date": today.isoformat(),
            "valid_until_date": valid_until,
            "action": "ENTRY",
            "prev_weight_pct": 0.0,
            "target_weight_pct": 10.0,
            "reference_price": 100.0,
            "invalidation_price": 95.0,
            "reason_zh": "研究观察预览。",
        }
        assert "研究观察" in render_opportunity_email_html([research_preview])
        assert "研究观察" in render_opportunity_email_text([research_preview])

        with (
            patch(
                "engine.deployments.deployment_runner.revoke_invalid_formal_signals",
                return_value=0,
            ),
            patch("engine.opportunity_mailer.send_email", return_value=sent) as mock_send,
        ):
            research_result = dispatch_opportunity_alert_emails(
                [research_id],
                override_recipients=["ops@example.com"],
            )
            assert research_result["status"] == "NO_FORMAL_SIGNALS"
            assert mock_send.call_count == 0

            mixed_result = dispatch_opportunity_alert_emails(
                [research_id, formal_id],
                override_recipients=["ops@example.com"],
            )
            assert mixed_result["status"] == "SENT"
            assert mixed_result["signals_count"] == 1
            assert mock_send.call_count == 1
            payload = mock_send.call_args.args[0]
            assert "正式信号" in payload.subject
            assert "正式信号" in payload.html
            assert "研究观察" not in payload.html

        db = database.SessionLocal()
        try:
            assert str(db.query(EngineFormalSignal).filter_by(id=research_id).one().delivery_status) == "NOT_CONFIGURED"
            assert str(db.query(EngineFormalSignal).filter_by(id=formal_id).one().delivery_status) == "SENT"
        finally:
            db.close()
    finally:
        db = database.SessionLocal()
        try:
            db.query(EngineFormalSignal).filter(
                EngineFormalSignal.id.in_([research_id, formal_id])
            ).delete(synchronize_session=False)
            db.commit()
        finally:
            db.close()


def test_cloud_public_deploy_shadow_modules_open_while_live_trading_locked(monkeypatch):
    database.init_db()
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "RUNTIME_MODE", "cloud")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "v55-test-gateway-secret")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "")
    monkeypatch.setattr(settings, "SMTP_HOST", "")

    client = TestClient(app)
    public_hdr = {
        "X-QuantPilot-Service-Secret": "v55-test-gateway-secret",
        "X-QuantPilot-User-Role": "public",
    }

    # Every zero-real-money shadow autopilot / virtual account / formal signal / trial module works (HTTP 200)!
    r_auto = client.get("/api/engine/autopilot/status", headers=public_hdr)
    assert r_auto.status_code == 200, r_auto.text
    auto_body = r_auto.json()
    assert auto_body["autopilot_enabled"] is True
    assert auto_body["live_trading_locked"] is True
    assert auto_body["fleet_count"] >= 3

    for open_path in (
        "/api/engine/deployments",
        "/api/engine/formal-signals",
        "/api/engine/versions",
        "/api/engine/factors/studies",
        "/api/engine/research/trials",
        "/api/trading/shadow/sessions",
    ):
        resp = client.get(open_path, headers=public_hdr)
        assert resp.status_code == 200, f"{open_path} expected 200, got {resp.status_code}: {resp.text}"

    # Test-email endpoint requires admin role in cloud mode (SEC-02); admin without key reports NOT_CONFIGURED
    r_test_mail_pub = client.post(
        "/api/engine/autopilot/test-email",
        headers=public_hdr,
        json={"to": "user@example.com"},
    )
    assert r_test_mail_pub.status_code == 403, r_test_mail_pub.text

    admin_hdr = {
        "X-QuantPilot-Service-Secret": "v55-test-gateway-secret",
        "X-QuantPilot-User-Role": "admin",
    }
    r_test_mail_admin = client.post(
        "/api/engine/autopilot/test-email",
        headers=admin_hdr,
        json={},
    )
    assert r_test_mail_admin.status_code == 200, r_test_mail_admin.text
    assert r_test_mail_admin.json()["ok"] is False
    assert r_test_mail_admin.json()["status"] == "NOT_CONFIGURED"

    # Real-money broker & admin-guarded routes MUST remain strictly 403!
    assert client.get("/api/trading/accounts", headers=public_hdr).status_code == 403
    assert client.post("/api/trading/unlock-live", headers=public_hdr, json={}).status_code == 403
    assert client.post("/api/trading/kill-switch", headers=public_hdr, json={}).status_code == 403
    assert client.get("/api/signals/active", headers=public_hdr).status_code == 403
    assert client.post("/api/monitor/scan", headers=public_hdr, json={}).status_code == 403


def test_worker_cli_autopilot_mode():
    with patch(
        "engine.autopilot.run_shadow_autopilot_cycle",
        return_value={
            "ok": True,
            "deployments_scanned": 3,
            "total_new_signals": 2,
            "total_filled_orders": 1,
            "errors": [],
            "email_delivery": {"ok": True, "status": "SENT"},
        },
    ):
        assert worker.main(["--mode", "autopilot", "--force-lease"]) == 0
