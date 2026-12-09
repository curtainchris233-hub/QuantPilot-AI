"""Q05 negative tests: Resend delivery receipts must be signed, replay-safe and ordered.

Root cause fixed here: the endpoint trusted a shared internal secret and read `svix-id`
without verifying the provider signature, so anyone who could reach the URL could rewrite
delivery state; a database failure still answered `ok: true`.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from config import settings
from database import SessionLocal, init_db
from main import app
from models.monitor import NotificationDelivery, ProviderWebhookEvent

SIGNING_SECRET = "whsec_" + base64.b64encode(b"quantpilot-test-signing-key").decode()


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    init_db()
    monkeypatch.setattr(settings, "RESEND_WEBHOOK_SECRET", SIGNING_SECRET)
    monkeypatch.setattr(settings, "RESEND_WEBHOOK_TOLERANCE_SECONDS", 300)
    db = SessionLocal()
    try:
        db.query(ProviderWebhookEvent).delete()
        db.query(NotificationDelivery).filter(NotificationDelivery.provider == "resend").delete()
        db.commit()
    finally:
        db.close()
    yield


def _signature(body: bytes, msg_id: str, timestamp: str) -> str:
    key = base64.b64decode(SIGNING_SECRET.split("_", 1)[1])
    signed = b".".join([msg_id.encode(), timestamp.encode(), body])
    digest = hmac.new(key, signed, hashlib.sha256).digest()
    return "v1," + base64.b64encode(digest).decode()


def _headers(body: bytes, msg_id: str, *, timestamp: str | None = None, signature: str | None = None) -> dict:
    ts = timestamp or str(int(time.time()))
    return {
        "svix-id": msg_id,
        "svix-timestamp": ts,
        "svix-signature": signature if signature is not None else _signature(body, msg_id, ts),
        "content-type": "application/json",
    }


def _post(client: TestClient, payload: dict, *, msg_id: str = "msg_1", **header_kwargs):
    body = json.dumps(payload).encode()
    return client.post("/api/webhooks/resend", content=body, headers=_headers(body, msg_id, **header_kwargs))


def _delivery_row(message_id: str = "re_msg_1", status: str = "PROVIDER_ACCEPTED") -> int:
    db = SessionLocal()
    try:
        row = NotificationDelivery(
            event_category="DAILY_REPORT",
            level="SYSTEM",
            symbol="NVDA",
            title="test delivery",
            channel="email",
            provider="resend",
            status=status,
            provider_message_id=message_id,
            handed_ts=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return int(row.id)
    finally:
        db.close()


def _status_of(row_id: int) -> str:
    db = SessionLocal()
    try:
        row = db.query(NotificationDelivery).filter(NotificationDelivery.id == row_id).first()
        return str(row.status)
    finally:
        db.close()


def test_unconfigured_secret_fails_closed(monkeypatch):
    monkeypatch.setattr(settings, "RESEND_WEBHOOK_SECRET", "")
    client = TestClient(app)
    resp = _post(client, {"type": "email.delivered", "data": {"email_id": "re_msg_1"}})
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "WEBHOOK_SECRET_UNCONFIGURED"


def test_missing_signature_headers_are_rejected():
    client = TestClient(app)
    row_id = _delivery_row()
    resp = client.post(
        "/api/webhooks/resend",
        content=json.dumps({"type": "email.delivered", "data": {"email_id": "re_msg_1"}}),
        headers={"content-type": "application/json"},
    )
    assert resp.status_code == 401
    assert resp.json()["detail"]["code"] == "SIGNATURE_MISSING"
    assert _status_of(row_id) == "PROVIDER_ACCEPTED"


def test_wrong_signature_is_rejected_and_changes_nothing():
    client = TestClient(app)
    row_id = _delivery_row()
    body = json.dumps({"type": "email.delivered", "data": {"email_id": "re_msg_1"}}).encode()
    headers = _headers(body, "msg_bad", signature="v1," + base64.b64encode(b"x" * 32).decode())
    resp = client.post("/api/webhooks/resend", content=body, headers=headers)
    assert resp.status_code == 401
    assert resp.json()["detail"]["code"] == "SIGNATURE_INVALID"
    assert _status_of(row_id) == "PROVIDER_ACCEPTED"


def test_tampered_body_is_rejected():
    client = TestClient(app)
    row_id = _delivery_row()
    original = json.dumps({"type": "email.delivered", "data": {"email_id": "re_msg_1"}}).encode()
    headers = _headers(original, "msg_tamper")
    tampered = json.dumps({"type": "email.bounced", "data": {"email_id": "re_msg_1"}}).encode()
    resp = client.post("/api/webhooks/resend", content=tampered, headers=headers)
    assert resp.status_code == 401
    assert _status_of(row_id) == "PROVIDER_ACCEPTED"


def test_expired_timestamp_is_rejected():
    client = TestClient(app)
    row_id = _delivery_row()
    old_ts = str(int(time.time()) - 3600)
    resp = _post(
        client,
        {"type": "email.delivered", "data": {"email_id": "re_msg_1"}},
        msg_id="msg_expired",
        timestamp=old_ts,
    )
    assert resp.status_code == 401
    assert resp.json()["detail"]["code"] == "SIGNATURE_EXPIRED"
    assert _status_of(row_id) == "PROVIDER_ACCEPTED"


def test_valid_signed_delivery_advances_the_ledger():
    client = TestClient(app)
    row_id = _delivery_row()
    resp = _post(client, {"type": "email.delivered", "data": {"email_id": "re_msg_1"}}, msg_id="msg_ok_1")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["mapped_status"] == "DELIVERED"
    assert body["updated_rows"] == 1
    assert _status_of(row_id) == "DELIVERED"


def test_replayed_event_is_acknowledged_but_not_reapplied():
    client = TestClient(app)
    row_id = _delivery_row()
    first = _post(client, {"type": "email.delivered", "data": {"email_id": "re_msg_1"}}, msg_id="msg_replay")
    assert first.status_code == 200
    assert first.json()["duplicate"] is False

    db = SessionLocal()
    try:
        db.query(NotificationDelivery).filter(NotificationDelivery.id == row_id).update({"status": "PROVIDER_ACCEPTED"})
        db.commit()
    finally:
        db.close()

    second = _post(client, {"type": "email.delivered", "data": {"email_id": "re_msg_1"}}, msg_id="msg_replay")
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert second.json()["updated_rows"] == 0
    # Replay must not re-apply the transition.
    assert _status_of(row_id) == "PROVIDER_ACCEPTED"


def test_out_of_order_event_never_moves_state_backwards():
    client = TestClient(app)
    row_id = _delivery_row(status="DELIVERED")
    resp = _post(client, {"type": "email.sent", "data": {"email_id": "re_msg_1"}}, msg_id="msg_late_sent")
    assert resp.status_code == 200
    body = resp.json()
    assert body["skipped_regression"] == 1
    assert body["updated_rows"] == 0
    assert _status_of(row_id) == "DELIVERED"


def test_delivery_delayed_is_not_reported_as_bounced():
    client = TestClient(app)
    row_id = _delivery_row()
    resp = _post(
        client,
        {"type": "email.delivery_delayed", "data": {"email_id": "re_msg_1"}},
        msg_id="msg_delayed",
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ignored_reason"] == "DELIVERY_DELAYED_IS_NOT_A_FAILURE"
    assert _status_of(row_id) == "PROVIDER_ACCEPTED"


def test_database_failure_returns_retryable_error(monkeypatch):
    client = TestClient(app)
    _delivery_row()

    class _BrokenDB:
        def query(self, *args, **kwargs):
            raise RuntimeError("database is down")

        def add(self, *args, **kwargs):
            raise RuntimeError("database is down")

        def rollback(self):
            return None

        def commit(self):
            return None

        def close(self):
            return None

    import api.settings_connections as settings_api

    monkeypatch.setattr(settings_api.database, "SessionLocal", lambda: _BrokenDB())
    resp = _post(client, {"type": "email.delivered", "data": {"email_id": "re_msg_1"}}, msg_id="msg_db_down")
    assert resp.status_code == 503
    assert resp.json()["detail"]["code"] == "WEBHOOK_DB_RETRY"


def test_delivered_receipt_can_correct_a_failed_row():
    """FAILED must not be ranked above DELIVERED: a real delivery outranks a send failure."""
    client = TestClient(app)
    row_id = _delivery_row(status="FAILED")
    resp = _post(client, {"type": "email.delivered", "data": {"email_id": "re_msg_1"}}, msg_id="msg_failed_then_delivered")
    assert resp.status_code == 200
    body = resp.json()
    assert body["updated_rows"] == 1
    assert body["skipped_regression"] == 0
    assert _status_of(row_id) == "DELIVERED"
