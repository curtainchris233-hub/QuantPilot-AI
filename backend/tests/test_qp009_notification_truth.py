"""QP-009: provider acceptance must never be promoted to delivery without evidence."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from config import settings
from database import SessionLocal, init_db
from models.monitor import NotificationDelivery
from sentinel.delivery_status import (
    DELIVERED,
    FAILED,
    NOT_CONFIGURED,
    PROVIDER_ACCEPTED,
    normalize_delivery_status,
)
from sentinel.dispatcher import AlertDispatcher
from sentinel.email_providers import (
    EmailSendResult,
    OutgoingEmail,
    SmtpProvider,
    classify_delivery_stage,
    send_email,
)
from sentinel.notify import (
    _send_bark,
    _send_discord,
    _send_pushplus,
    _send_saved_webhook,
    dispatch_unified_notification,
    list_notification_deliveries,
)
from services.report_delivery import (
    _reconcile_resend_before_retry,
    _resolve_email_delivery_values,
)


def _response(status_code: int, body=None, *, invalid_json: bool = False):
    resp = MagicMock(status_code=status_code)
    if invalid_json:
        resp.text = "not-json"
        resp.json.side_effect = ValueError("bad json")
    else:
        resp.json.return_value = body
    return resp


def test_resend_requires_real_id_and_persists_it_verbatim(monkeypatch):
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_qp009_truth")
    monkeypatch.setattr(settings, "ALERT_EMAIL_TO", "owner@example.com")

    with patch(
        "sentinel.dispatcher.httpx.post",
        return_value=_response(200, {"id": "re_real_qp009"}),
    ):
        ok = AlertDispatcher()._send_resend("title", "body")
    assert ok["status"] == PROVIDER_ACCEPTED
    assert ok["message_id"] == "re_real_qp009"

    with patch(
        "sentinel.dispatcher.httpx.post",
        return_value=_response(200, {}),
    ):
        bad = AlertDispatcher()._send_resend("title", "body")
    assert bad["status"] == FAILED
    assert bad["message_id"] is None
    assert "message id" in (bad["error"] or "")


def test_pushplus_validates_code_and_optional_real_id(monkeypatch):
    monkeypatch.setattr(settings, "PUSHPLUS_TOKEN", "pp_qp009_truth")

    cases = [
        (_response(200, {"code": 200, "data": "pp_real_trace"}), PROVIDER_ACCEPTED, "pp_real_trace"),
        (_response(200, {"code": 200}), PROVIDER_ACCEPTED, None),
        (_response(200, {}), FAILED, None),
        (_response(200, {"code": None}), FAILED, None),
        (_response(200, {"code": 400, "msg": "rejected"}), FAILED, None),
    ]
    for response, expected_status, expected_id in cases:
        with patch("sentinel.notify.httpx.post", return_value=response):
            result = _send_pushplus("title", "body")
        assert result["status"] == expected_status
        assert result["message_id"] == expected_id


def test_discord_204_is_accepted_but_malformed_200_fails(monkeypatch):
    monkeypatch.setattr(settings, "DISCORD_WEBHOOK_URL", "https://discord.example.invalid/qp009")

    with patch("sentinel.notify.httpx.post", return_value=_response(204, None)):
        accepted = _send_discord("title", "body")
    assert accepted["status"] == PROVIDER_ACCEPTED
    assert accepted["message_id"] is None

    with patch(
        "sentinel.notify.httpx.post",
        return_value=_response(200, None, invalid_json=True),
    ):
        failed = _send_discord("title", "body")
    assert failed["status"] == FAILED
    assert failed["message_id"] is None


def test_bark_and_generic_webhook_never_generate_timestamp_ids(monkeypatch):
    monkeypatch.setattr(settings, "BARK_DEVICE_KEY", "bark_qp009_truth")
    with patch(
        "sentinel.notify.httpx.post",
        return_value=_response(200, {"code": 200}),
    ):
        bark = _send_bark("title", "body")
    assert bark["status"] == PROVIDER_ACCEPTED
    assert bark["message_id"] is None

    monkeypatch.setattr(
        "sentinel.notify._load_saved_webhook",
        lambda: {
            "enabled": True,
            "provider": "generic_json",
            "url": "https://webhook.example.invalid/qp009",
        },
    )
    with patch("sentinel.notify.httpx.post", return_value=_response(200, {})):
        webhook = _send_saved_webhook(
            "title",
            "body",
            symbol="NVDA",
            event_category="SIGNAL_L2",
            level="L2",
        )
    assert webhook["status"] == PROVIDER_ACCEPTED
    assert webhook["message_id"] is None


def test_unconfigured_sender_returns_not_configured_without_http(monkeypatch):
    monkeypatch.setattr(settings, "PUSHPLUS_TOKEN", "")
    with patch("sentinel.notify.httpx.post") as post:
        result = _send_pushplus("title", "body")
    assert result["status"] == NOT_CONFIGURED
    assert result["message_id"] is None
    post.assert_not_called()


def test_http_2xx_without_message_id_persists_provider_accepted_null(monkeypatch):
    init_db()
    monkeypatch.setattr(settings, "DISCORD_WEBHOOK_URL", "https://discord.example.invalid/qp009-persist")
    dedupe_base = "qp009-truth:discord:204"
    db = SessionLocal()
    try:
        db.query(NotificationDelivery).filter_by(dedupe_key=f"{dedupe_base}:discord").delete()
        db.commit()
    finally:
        db.close()

    with patch("sentinel.notify.httpx.post", return_value=_response(204, None)) as post:
        result = dispatch_unified_notification(
            event_category="SIGNAL_L2",
            level="L2",
            symbol="QP09TRUTH",
            title="provider accepted without id",
            text_body="deterministic test",
            channels=["discord"],
            dedupe_base=dedupe_base,
        )
    assert result["provider_accepted_count"] == 1
    assert result["delivered_count"] == 0
    assert post.call_count == 1

    rows = list_notification_deliveries(limit=50)["items"]
    row = next(item for item in rows if item["dedupe_key"] == f"{dedupe_base}:discord")
    assert row["status"] == PROVIDER_ACCEPTED
    assert row["delivery_stage"] == PROVIDER_ACCEPTED
    assert row["provider_message_id"] is None


def test_legacy_sent_rows_remain_readable_but_are_not_rewritten():
    init_db()
    dedupe_key = "qp009-truth:legacy:discord"
    db = SessionLocal()
    try:
        db.query(NotificationDelivery).filter_by(dedupe_key=dedupe_key).delete()
        db.add(
            NotificationDelivery(
                event_category="SIGNAL_L2",
                level="L2",
                symbol="QP09LEGACY",
                title="legacy row",
                dedupe_key=dedupe_key,
                channel="discord",
                provider="discord",
                status="SENT",
                attempts=1,
                provider_message_id="legacy-provider-id",
            )
        )
        db.commit()
    finally:
        db.close()

    rows = list_notification_deliveries(limit=50)["items"]
    row = next(item for item in rows if item["dedupe_key"] == dedupe_key)
    assert row["status"] == "LEGACY_SENT_UNVERIFIED"
    assert row["delivery_stage"] == "LEGACY_SENT_UNVERIFIED"
    assert row["delivery_stage_label_zh"].startswith("历史状态未核验")


def test_malformed_2xx_persists_failed_and_keeps_null_message_id(monkeypatch):
    init_db()
    monkeypatch.setattr(settings, "DISCORD_WEBHOOK_URL", "https://discord.example.invalid/qp009-bad")
    dedupe_base = "qp009-truth:discord:bad"
    db = SessionLocal()
    try:
        db.query(NotificationDelivery).filter_by(dedupe_key=f"{dedupe_base}:discord").delete()
        db.commit()
    finally:
        db.close()

    with patch(
        "sentinel.notify.httpx.post",
        return_value=_response(200, None, invalid_json=True),
    ):
        result = dispatch_unified_notification(
            event_category="SIGNAL_L2",
            level="L2",
            symbol="QP09BADJSON",
            title="malformed provider response",
            text_body="deterministic test",
            channels=["discord"],
            dedupe_base=dedupe_base,
        )
    assert result["failed_count"] == 1
    assert result["provider_accepted_count"] == 0

    rows = list_notification_deliveries(limit=50)["items"]
    row = next(item for item in rows if item["dedupe_key"] == f"{dedupe_base}:discord")
    assert row["status"] == FAILED
    assert row["provider_message_id"] is None
    assert "discord.example.invalid" not in (row["error_detail"] or "")


def test_unconfigured_dispatch_persists_not_configured(monkeypatch):
    init_db()
    monkeypatch.setattr(settings, "DISCORD_WEBHOOK_URL", "")
    dedupe_base = "qp009-truth:discord:unconfigured"
    db = SessionLocal()
    try:
        db.query(NotificationDelivery).filter_by(dedupe_key=f"{dedupe_base}:discord").delete()
        db.commit()
    finally:
        db.close()

    with patch("sentinel.notify.httpx.post") as post:
        result = dispatch_unified_notification(
            event_category="SIGNAL_L2",
            level="L2",
            symbol="QP09UNCONFIGURED",
            title="unconfigured channel",
            text_body="deterministic test",
            channels=["discord"],
            dedupe_base=dedupe_base,
            record_unconfigured=True,
        )
    assert result["unconfigured_count"] == 1
    post.assert_not_called()

    rows = list_notification_deliveries(limit=50)["items"]
    row = next(item for item in rows if item["dedupe_key"] == f"{dedupe_base}:discord")
    assert row["status"] == NOT_CONFIGURED
    assert row["provider_message_id"] is None


def test_only_delivery_receipt_maps_to_delivered(monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "resend")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_qp009_reconcile")
    body = {
        "data": [
            {
                "id": "re_delivered_qp009",
                "idempotency_key": "qp009-truth-delivered",
                "subject": "QP009 delivered",
                "to": ["owner@example.com"],
                "last_event": "delivered",
            }
        ]
    }
    with patch(
        "services.report_delivery.httpx.get",
        return_value=_response(200, body),
    ):
        result = _reconcile_resend_before_retry(
            idempotency_key="qp009-truth-delivered",
            subject="QP009 delivered",
            recipients=["owner@example.com"],
        )
    assert result is not None
    assert result.ok is True
    assert result.status == DELIVERED
    assert result.message_id == "re_delivered_qp009"


def test_resend_email_and_smtp_report_acceptance_honestly(monkeypatch):
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "resend")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_qp009_email")
    msg = OutgoingEmail(
        subject="QP009",
        html="<p>QP009</p>",
        text="QP009",
        to=["owner@example.com"],
    )
    with patch(
        "sentinel.email_providers.httpx.post",
        return_value=_response(200, {"id": "re_qp009_email_real"}),
    ):
        resend = send_email(msg)
    assert resend.status == PROVIDER_ACCEPTED
    assert resend.message_id == "re_qp009_email_real"

    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "smtp")
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.example.invalid")
    monkeypatch.setattr(settings, "SMTP_PORT", 465)
    monkeypatch.setattr(settings, "SMTP_USER", "sender@example.com")
    monkeypatch.setattr(settings, "SMTP_PASSWORD", "_".join(("unit", "test", "credential")))
    monkeypatch.setattr(settings, "SMTP_USE_SSL", "true")
    server = MagicMock()
    server.send_message.return_value = {}
    with patch("sentinel.email_providers.smtplib.SMTP_SSL", return_value=server):
        smtp = SmtpProvider().send(msg)
    assert smtp.status == PROVIDER_ACCEPTED
    assert smtp.delivery_stage == PROVIDER_ACCEPTED
    assert smtp.message_id is None


def test_notification_sources_do_not_generate_timestamp_message_ids():
    root = Path(__file__).resolve().parents[1]
    sources = [
        root / "sentinel" / "dispatcher.py",
        root / "sentinel" / "notify.py",
        root / "services" / "report_delivery.py",
        root / "engine" / "opportunity_mailer.py",
    ]
    combined = "\n".join(path.read_text(encoding="utf-8") for path in sources)
    for fake_prefix in ("bark:", "pp:", "dc:", "wh:", "tg:ok"):
        assert fake_prefix not in combined


def test_email_ok_flag_cannot_promote_explicit_failure_or_delivered_prefix():
    failed = EmailSendResult(
        ok=True,
        status=FAILED,
        provider="resend",
        message_id="re_should_not_persist",
        error="upstream rejected",
    )
    status, message_id, error = _resolve_email_delivery_values(failed)
    assert status == FAILED
    assert message_id is None
    assert "upstream rejected" in (error or "")

    contradictory = EmailSendResult(
        ok=False,
        status=PROVIDER_ACCEPTED,
        provider="resend",
        message_id="re_not_confirmed",
    )
    status, message_id, _ = _resolve_email_delivery_values(contradictory)
    assert status == FAILED
    assert message_id is None

    accepted = EmailSendResult(
        ok=True,
        status=PROVIDER_ACCEPTED,
        provider="resend",
        message_id="re_real_receipt",
    )
    status, message_id, error = _resolve_email_delivery_values(accepted)
    assert status == PROVIDER_ACCEPTED
    assert message_id == "re_real_receipt"
    assert error is None
    assert (
        EmailSendResult(
            ok=True,
            status=PROVIDER_ACCEPTED,
            provider="resend",
            message_id="delivered:re_fake",
            delivery_stage=DELIVERED,
        ).delivery_stage
        == PROVIDER_ACCEPTED
    )

    assert normalize_delivery_status(
        "SENT",
        provider_message_id="delivered:re_fake",
    ) == "LEGACY_SENT_UNVERIFIED"
    assert classify_delivery_stage(
        "SENT",
        provider_message_id="delivered:re_fake",
    )["delivery_stage"] == "LEGACY_SENT_UNVERIFIED"
    assert classify_delivery_stage("DELIVERED")["delivery_stage"] == DELIVERED


def test_trend_webhook_requires_structural_acceptance_and_keeps_missing_id_null(monkeypatch):
    from trend.monitor import _webhook_delivery_accepted, dispatch_webhook_message

    cfg = {
        "enabled": True,
        "provider": "feishu",
        "url": "https://1.1.1.1/qp009",
    }
    monkeypatch.setattr("trend.monitor._load_webhook_row", lambda: cfg)

    with patch(
        "trend.monitor.httpx.post",
        return_value=_response(200, {"code": 0, "msg": "success"}),
    ):
        accepted_without_id = dispatch_webhook_message(
            title="QP009 webhook",
            summary="deterministic local test",
        )
    assert accepted_without_id["ok"] is True
    assert accepted_without_id["status"] == PROVIDER_ACCEPTED
    assert accepted_without_id["delivery_stage"] == PROVIDER_ACCEPTED
    assert accepted_without_id["message_id"] is None

    with patch(
        "trend.monitor.httpx.post",
        return_value=_response(
            200,
            {"code": 0, "data": {"message_id": "om_qp009_real"}},
        ),
    ):
        accepted_with_id = dispatch_webhook_message(
            title="QP009 webhook",
            summary="deterministic local test",
        )
    assert accepted_with_id["ok"] is True
    assert accepted_with_id["status"] == PROVIDER_ACCEPTED
    assert accepted_with_id["message_id"] == "om_qp009_real"

    with patch(
        "trend.monitor.httpx.post",
        return_value=_response(200, {"code": 400, "msg": "rejected"}),
    ):
        bad_response = dispatch_webhook_message(
            title="QP009 webhook",
            summary="deterministic local test",
        )
    assert bad_response["ok"] is False
    assert bad_response["status"] == FAILED
    assert bad_response["delivery_stage"] == FAILED
    assert bad_response["message_id"] is None
    assert "rejected" in (bad_response["error"] or "")

    monkeypatch.setattr("trend.monitor._load_webhook_row", lambda: {})
    with patch("trend.monitor.httpx.post") as post:
        unconfigured = dispatch_webhook_message(
            title="QP009 webhook",
            summary="deterministic local test",
        )
    assert unconfigured["ok"] is False
    assert unconfigured["status"] == NOT_CONFIGURED
    assert unconfigured["message_id"] is None
    post.assert_not_called()

    assert _webhook_delivery_accepted({"status": PROVIDER_ACCEPTED}) is True
    assert _webhook_delivery_accepted({"status": DELIVERED}) is True
    assert _webhook_delivery_accepted({"status": FAILED, "ok": True}) is False
