"""Global pytest safety harness for QuantPilot backend tests.

Prevents local ``backend/.env`` credentials (Resend / SMTP / PushPlus / Discord) from
ever leaking into automated tests or sending real outbound messages. Individual tests
can still opt in to mock-tested configurations using ``monkeypatch.setattr(settings, ...)``.
"""

from __future__ import annotations

import os
import pytest

_OUTBOUND_SECRET_VARS = (
    "RESEND_API_KEY",
    "ALERT_EMAIL_FROM",
    "ALERT_EMAIL_TO",
    "DAILY_REPORT_RECIPIENTS",
    "SMTP_HOST",
    "SMTP_USER",
    "SMTP_PASSWORD",
    "SMTP_FROM",
    "PUSHPLUS_TOKEN",
    "DISCORD_WEBHOOK_URL",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
    "BARK_DEVICE_KEY",
)


def pytest_configure(config: pytest.Config) -> None:
    for key in _OUTBOUND_SECRET_VARS:
        os.environ[key] = ""
    os.environ["EMAIL_PROVIDER"] = "auto"
    os.environ["DAILY_REPORT_ENABLED"] = "false"


@pytest.fixture(autouse=True)
def _isolate_outbound_notification_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    try:
        from config import settings
    except Exception:  # noqa: BLE001
        return
    for key in _OUTBOUND_SECRET_VARS:
        monkeypatch.setenv(key, "")
        if hasattr(settings, key):
            monkeypatch.setattr(settings, key, "")
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "auto", raising=False)
    monkeypatch.setattr(settings, "DAILY_REPORT_ENABLED", False, raising=False)
