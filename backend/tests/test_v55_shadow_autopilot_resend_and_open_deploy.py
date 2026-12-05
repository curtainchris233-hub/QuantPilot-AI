"""V5.5 End-to-End Tests: Autonomous Shadow Virtual-Paper Autopilot, Resend API-Key Priority & Zero-Admin-Crash Deploy."""

from __future__ import annotations

import math
from datetime import datetime, timedelta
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
    assert first_run["email_delivery"]["ok"] is True
    assert first_run["email_delivery"]["status"] == "PROVIDER_ACCEPTED"
    assert first_run["email_delivery"]["provider"] == "resend"
    assert mock_post.call_count == 1

    # Inspect Resend payload for default sender, idempotency key, and plain-Chinese disclosure
    call_kwargs = mock_post.call_args.kwargs
    assert call_kwargs["headers"]["Authorization"] == "Bearer re_example_placeholder"
    assert call_kwargs["headers"]["Idempotency-Key"].startswith("qp-opp-")
    assert call_kwargs["json"]["from"] == DEFAULT_RESEND_FROM
    assert call_kwargs["json"]["to"] == ["alpha@example.com"]
    assert "自动影子虚拟盘" in call_kwargs["json"]["html"]
    assert "绝不触碰真实券商资金" in call_kwargs["json"]["html"]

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
    ):
        resp = client.get(open_path, headers=public_hdr)
        assert resp.status_code == 200, f"{open_path} expected 200, got {resp.status_code}: {resp.text}"
    for private_path in (
        "/api/trading/shadow/sessions",
        "/api/trading/shadow/sessions/1",
    ):
        resp = client.get(private_path, headers=public_hdr)
        assert resp.status_code == 403, f"{private_path} expected 403, got {resp.status_code}: {resp.text}"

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
            "email_delivery": {"ok": True, "status": "PROVIDER_ACCEPTED"},
        },
    ):
        assert worker.main(["--mode", "autopilot", "--force-lease"]) == 0
