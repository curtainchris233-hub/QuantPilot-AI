"""Health truthfulness for autonomous daily brief delivery."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import database
from engine import autonomous_hub
from models.setting import AppSetting


def test_daily_brief_generation_success_with_delivery_failure_is_degraded(
    monkeypatch,
):
    engine = create_engine("sqlite://")
    AppSetting.__table__.create(engine)
    session_factory = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )
    monkeypatch.setattr(database, "SessionLocal", session_factory)
    monkeypatch.setattr(
        autonomous_hub,
        "get_shadow_autopilot_status",
        lambda **_kwargs: {},
    )
    monkeypatch.setattr(
        autonomous_hub,
        "build_shadow_arena_report",
        lambda **_kwargs: {},
    )
    monkeypatch.setattr(
        autonomous_hub,
        "scan_quant_analysis_radar",
        lambda **_kwargs: {"items": []},
    )
    monkeypatch.setattr(
        autonomous_hub,
        "list_arena_audit_events",
        lambda **_kwargs: {"items": []},
    )
    monkeypatch.setattr(
        autonomous_hub,
        "resolve_alert_recipients",
        lambda _override=None: ["owner@example.com"],
    )
    monkeypatch.setattr(
        autonomous_hub,
        "send_email",
        lambda _message: SimpleNamespace(
            ok=False,
            status="FAILED",
            provider="resend",
            message_id=None,
            error="provider rejected the message",
        ),
    )
    recorded_runs = []
    monkeypatch.setattr(
        autonomous_hub,
        "_record_job_run",
        lambda **kwargs: recorded_runs.append(kwargs),
    )

    payload = autonomous_hub.build_public_shadow_daily_brief(
        force_refresh=True,
        send_email_now=True,
        force_email=True,
    )

    assert payload["available"] is True
    assert payload["markdown"].strip()
    assert payload["email_delivery"]["attempted"] is True
    assert payload["email_delivery"]["ok"] is False
    assert len(recorded_runs) == 1
    run = recorded_runs[0]
    assert run["job_name"] == "daily_report"
    assert run["status"] == "DEGRADED"
    assert run["errors_count"] == 1
    assert run["notifications_sent"] == 0
    assert run["error_detail"] == "NOTIFICATION_FAILED"
    assert run["summary"]["email_delivery_status"] == "FAILED"


def test_autonomous_hub_does_not_claim_email_was_sent():
    source = (
        Path(__file__).resolve().parents[1]
        / "engine"
        / "autonomous_hub.py"
    ).read_text(encoding="utf-8")

    assert "邮件已发送过" not in source
    assert "已获服务商受理" in source
