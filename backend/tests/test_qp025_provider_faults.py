from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from data_gateway.faults import (
    FAULT_AUTH_REQUIRED,
    FAULT_EMPTY_RESPONSE,
    FAULT_INVALID_PAYLOAD,
    FAULT_NETWORK,
    FAULT_PERMISSION_DENIED,
    FAULT_RATE_LIMITED,
    FAULT_TIMEOUT,
    FAULT_UPSTREAM_5XX,
    FAULT_UNKNOWN,
    classify_provider_fault,
    describe_provider_health,
    sanitize_failure_detail,
)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("HTTP 429 too many requests", FAULT_RATE_LIMITED),
        ("403 Forbidden", FAULT_PERMISSION_DENIED),
        ("401 unauthorized API key missing", FAULT_AUTH_REQUIRED),
        ("ReadTimeout: timed out", FAULT_TIMEOUT),
        ("upstream returned empty bars", FAULT_EMPTY_RESPONSE),
        ("HTTP 503 upstream error", FAULT_UPSTREAM_5XX),
        ("Connection refused / DNS unreachable", FAULT_NETWORK),
        ("invalid JSON payload", FAULT_INVALID_PAYLOAD),
        ("something unexpected", FAULT_UNKNOWN),
    ],
)
def test_qp025_classifies_current_provider_fault(message, expected):
    assert classify_provider_fault(message) == expected


def test_qp025_healthy_status_has_no_fault_and_marks_error_count_cumulative():
    now = datetime(2026, 12, 5, tzinfo=timezone.utc)
    out = describe_provider_health(
        source="yahoo_v8",
        status="HEALTHY",
        details="Operational",
        error_count=27,
        last_sync=(now - timedelta(seconds=12)).isoformat(),
        now=now,
    )
    assert out["current_state"] == "available"
    assert out["is_current_failure"] is False
    assert out["fault_class"] is None
    assert out["error_count"] == 27
    assert out["error_count_is_cumulative"] is True
    assert "不代表当前错误率" in out["cumulative_error_count_note_zh"]
    assert out["last_success_age_seconds"] == 12.0


def test_qp025_failure_keeps_last_success_separate_and_redacts_secret():
    now = datetime(2026, 12, 5, tzinfo=timezone.utc)
    out = describe_provider_health(
        source="nasdaq_api",
        status="DEGRADED",
        details="HTTP 503 " + "api_" + "key=redaction-canary",
        error_count=270,
        last_sync=(now - timedelta(seconds=3)).isoformat(),
        live_state={
            "last_success_at": (now - timedelta(minutes=8)).isoformat(),
            "last_failure_at": (now - timedelta(seconds=3)).isoformat(),
            "cooldown_remaining_s": 42.0,
        },
        now=now,
    )
    assert out["is_current_failure"] is True
    assert out["fault_class"] == FAULT_UPSTREAM_5XX
    assert out["retryable"] is True
    assert out["last_success_age_seconds"] == 480.0
    assert out["cooldown_remaining_s"] == 42.0
    assert "redaction-canary" not in (out["details"] or "")


def test_qp025_sanitizer_is_bounded_and_redacts_common_credentials():
    text = sanitize_failure_detail(
        "Authorization: Bearer abc.def.ghi api_key=0123456789 " + "x" * 900,
        limit=128,
    )
    assert len(text) == 128
    assert "abc.def.ghi" not in text
    assert "0123456789" not in text


def test_qp025_market_status_projects_current_failure_not_historical_count(monkeypatch):
    import api.market as market_api

    class DummyQuery:
        def order_by(self, *_args, **_kwargs):
            return self

        def all(self):
            return [
                SimpleNamespace(
                    source_name="yahoo_v8",
                    status="HEALTHY",
                    latency_ms=21.0,
                    error_count=270,
                    last_sync_at=datetime(2026, 12, 5, 1, 0, 0),
                    details="Operational",
                ),
                SimpleNamespace(
                    source_name="nasdaq_api",
                    status="DEGRADED",
                    latency_ms=4810.0,
                    error_count=270,
                    last_sync_at=datetime(2026, 12, 5, 2, 0, 0),
                    details="HTTP 429 too many requests",
                ),
            ]

    class DummySession:
        def query(self, *_args, **_kwargs):
            return DummyQuery()

        def close(self):
            pass

    monkeypatch.setattr(market_api, "ensure_market_tables", lambda: None)
    monkeypatch.setattr(market_api, "SessionLocal", lambda: DummySession())
    monkeypatch.setattr(
        market_api.gateway.resilience,
        "snapshot",
        lambda: {
            "providers": {
                "nasdaq_api": {
                    "last_success_at": "2026-12-05T01:30:00+00:00",
                    "last_failure_at": "2026-12-05T02:00:00+00:00",
                    "cooldown_remaining_s": 30.0,
                }
            }
        },
    )

    rows = {row["source"]: row for row in market_api.get_data_health()}
    assert rows["yahoo_v8"]["error_count"] == 270
    assert rows["yahoo_v8"]["is_current_failure"] is False
    assert rows["yahoo_v8"]["fault_class"] is None
    assert rows["nasdaq_api"]["error_count"] == 270
    assert rows["nasdaq_api"]["is_current_failure"] is True
    assert rows["nasdaq_api"]["fault_class"] == FAULT_RATE_LIMITED
    assert rows["nasdaq_api"]["retryable"] is True
    assert rows["nasdaq_api"]["last_success"] == "2026-12-05T01:30:00+00:00"
