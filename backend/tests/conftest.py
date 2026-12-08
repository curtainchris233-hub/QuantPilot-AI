"""Global pytest safety harness for QuantPilot backend tests.

Prevents local ``backend/.env`` credentials (Resend / SMTP / PushPlus / Discord) from
ever leaking into automated tests or sending real outbound messages. Individual tests
can still opt in to mock-tested configurations using ``monkeypatch.setattr(settings, ...)``.
"""

from __future__ import annotations

import os
import shutil
import tempfile
from pathlib import Path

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


def _isolate_database_for_tests() -> None:
    """Never let the test suite write into the repository's real SQLite database.

    The audit found test-generated rows in the production database (fake 4h bars with
    `source="test_4h"`, orphan execution fills). Copy the current DB into a per-session
    temp directory so tests that rely on pre-existing rows still see them, then point
    `DATABASE_URL` at the copy.
    """
    if os.environ.get("QUANTPILOT_TEST_DB_ISOLATED") == "1":
        return
    repo_db = Path(__file__).resolve().parents[1] / "data" / "quantpilot.db"
    tmpdir = Path(tempfile.mkdtemp(prefix="qp_pytest_db_"))
    target = tmpdir / "quantpilot.db"
    try:
        if repo_db.exists():
            shutil.copy2(repo_db, target)
    except OSError:
        pass
    os.environ["DATABASE_URL"] = f"sqlite:///{target.as_posix()}"
    os.environ["QUANTPILOT_TEST_DB_ISOLATED"] = "1"


def pytest_configure(config: pytest.Config) -> None:
    _isolate_database_for_tests()
    for key in _OUTBOUND_SECRET_VARS:
        os.environ[key] = ""
    os.environ["EMAIL_PROVIDER"] = "auto"
    os.environ["DAILY_REPORT_ENABLED"] = "false"


@pytest.fixture(autouse=True)
def _clear_process_level_caches() -> None:
    """每个用例都从干净的进程内缓存开始。

    研究简报缓存（120 秒）与评分预热缓存是**进程级**的：上一个用例注册的行情、
    配置的 LLM 密钥、失败的数据源，会以"缓存命中"的形式泄漏到下一个用例，
    造成"同样代码在单跑与全量跑结果不同"。缓存本身由专门的用例验证（同一用例内
    连续调用），这里只保证用例之间互不影响。
    """
    try:
        from research.service import clear_research_cache

        clear_research_cache()
    except Exception:
        pass
    try:
        from services.score_cache import clear as clear_score_cache

        clear_score_cache()
    except Exception:
        pass


@pytest.fixture(autouse=True)
def _isolate_outbound_notification_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    try:
        from config import settings
    except Exception:
        return
    for key in _OUTBOUND_SECRET_VARS:
        monkeypatch.setenv(key, "")
        if hasattr(settings, key):
            monkeypatch.setattr(settings, key, "")
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "auto", raising=False)
    monkeypatch.setattr(settings, "DAILY_REPORT_ENABLED", False, raising=False)
