import logging
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import httpx
import pytest

import worker
from config import settings
from database import SessionLocal, init_db
from models.alert import AlertLedger
from sentinel.dispatcher import AlertDispatcher
from sentinel.ledger import build_dedupe_key


@pytest.fixture()
def clean_alert_ledger():
    init_db()
    db = SessionLocal()
    db.query(AlertLedger).delete()
    db.commit()
    db.close()

    yield

    db = SessionLocal()
    db.query(AlertLedger).delete()
    db.commit()
    db.close()


def test_dedupe_key_format():
    assert build_dedupe_key("2026-11-25", "nvda", "l1_risk_exit", "Discord") == "2026-11-25:NVDA:L1_RISK_EXIT:discord"


def test_sentinel_idempotent_dedupe_and_channels(monkeypatch, clean_alert_ledger):
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_example_placeholder")
    monkeypatch.setattr(settings, "ALERT_EMAIL_FROM", "alerts@example.com")
    monkeypatch.setattr(settings, "ALERT_EMAIL_TO", "owner@example.com")
    monkeypatch.setattr(settings, "PUSHPLUS_TOKEN", "pp_example_placeholder")
    monkeypatch.setattr(settings, "DISCORD_WEBHOOK_URL", "https://discord.com/api/webhooks/0000/example-placeholder-hook")

    dispatcher = AlertDispatcher()
    resend_ok = MagicMock(status_code=200)
    resend_ok.json.return_value = {"id": "re_sentinel_dedupe_001"}
    pushplus_ok = MagicMock(status_code=200)
    pushplus_ok.json.return_value = {"code": 200}
    discord_ok = MagicMock(status_code=204)

    def fake_post(url, **_kwargs):
        if "api.resend.com" in str(url):
            return resend_ok
        if "pushplus.plus" in str(url):
            return pushplus_ok
        return discord_ok

    with patch("sentinel.dispatcher.httpx.post", side_effect=fake_post) as post_fn:
        first = dispatcher.dispatch_alert(
            symbol="NVDA",
            alert_type="L1_RISK_EXIT",
            title="NVDA Risk Exit",
            body="Risk score 82 > 75",
            market_date="2026-11-25",
        )
        second = dispatcher.dispatch_alert(
            symbol="NVDA",
            alert_type="L1_RISK_EXIT",
            title="NVDA Risk Exit",
            body="Risk score 82 > 75",
            market_date="2026-11-25",
        )

    assert first["sent_count"] == 3
    assert first["deduped_count"] == 0
    assert post_fn.call_count == 3

    assert second["sent_count"] == 0
    assert second["deduped_count"] == 3
    assert post_fn.call_count == 3  # no duplicate HTTP requests

    # Different market date dispatches again
    with patch("sentinel.dispatcher.httpx.post", side_effect=fake_post) as post_fn2:
        next_day = dispatcher.dispatch_alert(
            symbol="NVDA",
            alert_type="L1_RISK_EXIT",
            title="NVDA Risk Exit",
            body="Risk score 82 > 75",
            market_date="2026-11-26",
        )
    assert next_day["sent_count"] == 3
    assert post_fn2.call_count == 3


def test_sentinel_never_logs_secrets_or_webhook_urls(monkeypatch, caplog, clean_alert_ledger):
    secret_hook = "https://discord.com/api/webhooks/0000/example-placeholder-secret"
    monkeypatch.setattr(settings, "RESEND_API_KEY", "")
    monkeypatch.setattr(settings, "PUSHPLUS_TOKEN", "")
    monkeypatch.setattr(settings, "DISCORD_WEBHOOK_URL", secret_hook)

    dispatcher = AlertDispatcher()
    req = httpx.Request("POST", secret_hook)
    err = httpx.ConnectError(f"Failed connecting to {secret_hook}", request=req)

    with caplog.at_level(logging.INFO):
        with patch("sentinel.dispatcher.httpx.post", side_effect=err):
            res = dispatcher.dispatch_alert(
                symbol="AAPL",
                alert_type="L2_REVIEW_CANDIDATE",
                title="AAPL Setup",
                body="Check trade plan",
                market_date="2026-11-25",
                channels=["discord", "resend"],
            )

    assert res["failed_count"] == 1
    assert res["skipped_count"] == 1
    assert "example-placeholder-secret" not in caplog.text
    assert secret_hook not in caplog.text

    db = SessionLocal()
    rec = db.query(AlertLedger).filter_by(symbol="AAPL", channel="discord").first()
    db.close()
    assert rec is not None
    assert rec.status == "FAILED"
    assert "example-placeholder-secret" not in (rec.error_message or "")

    # Failed alert slot is retryable once upstream recovers
    ok_resp = MagicMock()
    ok_resp.status_code = 204
    with patch("sentinel.dispatcher.httpx.post", return_value=ok_resp):
        retry = dispatcher.dispatch_alert(
            symbol="AAPL",
            alert_type="L2_REVIEW_CANDIDATE",
            title="AAPL Setup",
            body="Check trade plan",
            market_date="2026-11-25",
            channels=["discord"],
        )
    assert retry["sent_count"] == 1


def test_worker_cli_sync_and_brief_modes(tmp_path):
    mock_quote = {
        "symbol": "NVDA",
        "price": 130.0,
        "change_percent": 1.0,
        "quality_status": "REALTIME",
        "source": "mock",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    mock_bars = [{"date": "2026-11-25", "open": 129.0, "high": 131.0, "low": 128.0, "close": 130.0, "volume": 1000}]

    with patch("worker._combined_universe", return_value=["NVDA"]), patch(
        "worker.gateway.get_market_overview",
        return_value={"market_regime": "NORMAL", "vix_level": 18.5, "indices": {}},
    ), patch("worker.gateway.get_quote", return_value=mock_quote), patch(
        "worker.gateway.get_historical_bars", return_value=mock_bars
    ), patch("worker.DailyBriefGenerator.generate", return_value={
        "date": "2026-11-25",
        "l1_count": 0,
        "l2_count": 1,
        "l3_count": 0,
        "markdown": "# Brief",
    }), patch("worker.r2_client.put_json", return_value={"storage": "local"}), patch(
        "worker.r2_client.put_bytes", return_value={"storage": "local"}
    ), patch("worker.dispatcher.scan_and_dispatch_signals", return_value={"triggered_count": 0}):
        assert worker.main(["--mode", "sync"]) == 0
        assert worker.main(["--mode", "brief"]) == 0
