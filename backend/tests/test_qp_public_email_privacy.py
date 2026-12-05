from __future__ import annotations

from engine import autonomous_hub, autopilot


def test_public_email_status_is_aggregate_only(monkeypatch):
    monkeypatch.setattr(
        autopilot,
        "email_config_public",
        lambda: {
            "provider": "resend",
            "configured": True,
            "key_source": "ENV",
            "priority_label_zh": "Resend API 优先已就绪（环境变量锁定）",
            "sender_masked": "se***r@example.com",
            "using_default_resend_from": True,
            "sandbox_sender": True,
            "sandbox_note_zh": "sandbox@example.com",
            "default_recipients_masked": ["ca***n@example.com"],
        },
    )
    monkeypatch.setattr(
        autopilot,
        "resolve_alert_recipients",
        lambda: ["captain@example.com"],
    )

    public_status = autopilot._build_public_email_status_summary()

    assert public_status == {
        "configured": True,
        "ready_to_send": True,
        "delivery_stage": "READY",
        "status_plain_zh": "邮件外发已就绪（交易机会与风控提醒自动推送）",
    }
    rendered = str(public_status)
    assert "@" not in rendered
    assert "example.com" not in rendered
    assert "ENV" not in rendered
    assert "resend" not in rendered.lower()
    assert "sandbox" not in rendered.lower()


def test_public_monitor_feed_email_channel_is_boolean_only(monkeypatch):
    monkeypatch.setattr(
        autonomous_hub,
        "get_shadow_autopilot_status",
        lambda **_kwargs: {"recent_signals": []},
    )
    monkeypatch.setattr(
        autonomous_hub,
        "email_config_public",
        lambda: {
            "configured": True,
            "provider": "resend",
            "priority_label_zh": "Resend API 优先已就绪（环境变量锁定）",
            "default_recipients_masked": ["ca***n@example.com"],
        },
    )

    public_feed = autonomous_hub.build_public_shadow_monitor_feed(
        include_market_anomalies=False,
        public_only=True,
    )
    admin_feed = autonomous_hub.build_public_shadow_monitor_feed(
        include_market_anomalies=False,
        public_only=False,
    )

    assert public_feed["email_channel"] == {"configured": True}
    assert "example.com" not in str(public_feed)
    assert "@" not in str(public_feed)

    assert admin_feed["email_channel"]["provider"] == "resend"
    assert admin_feed["email_channel"]["recipients_masked"] == ["ca***n@example.com"]
