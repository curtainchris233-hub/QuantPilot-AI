"""Q02 regression: the cloud scheduler must report the truth.

Root causes fixed here:
- the tick used a frozen seven-symbol list instead of the user's real universe;
- `events_created` was hard-coded to 0 while the report claimed a successful scan;
- empty market data was silently counted as a successful scan (no error, status SUCCESS).
"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from config import settings
from data_gateway.gateway import gateway
from database import SessionLocal, init_db
from main import app
from models.monitor import BackgroundJobRun
import services.realtime_monitor as realtime_monitor


@pytest.fixture(autouse=True)
def _clean_runs(monkeypatch):
    init_db()
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", "")
    db = SessionLocal()
    try:
        db.query(BackgroundJobRun).filter(BackgroundJobRun.job_name.like("cloud_cron_%")).delete()
        db.commit()
    finally:
        db.close()
    yield


@pytest.fixture()
def client() -> TestClient:
    return TestClient(app)


def _bars(count: int = 30) -> list[dict]:
    now = datetime.now(timezone.utc)
    return [
        {
            "date": now.date().isoformat(),
            "open": 100.0 + i,
            "high": 101.0 + i,
            "low": 99.0 + i,
            "close": 100.5 + i,
            "volume": 1_000_000,
            "is_closed": True,
            "closed": True,
        }
        for i in range(count)
    ]


def _payload(slot: str = "2026-12-09T08:00") -> dict:
    return {"mode": "market_tick", "scheduled_time": slot}


def _last_run() -> BackgroundJobRun:
    db = SessionLocal()
    try:
        return (
            db.query(BackgroundJobRun)
            .filter(BackgroundJobRun.job_name.like("cloud_cron_%"))
            .order_by(BackgroundJobRun.id.desc())
            .first()
        )
    finally:
        db.close()


def test_empty_universe_is_not_reported_as_success(client, monkeypatch):
    monkeypatch.setattr(realtime_monitor, "_build_monitor_universe", lambda *a, **kw: [])

    resp = client.post("/api/internal/cron/tick", json=_payload("2026-12-09T08:00"))
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "FAILED"
    assert body["ok"] is False
    assert body["expected_count"] == 0
    row = _last_run()
    assert row.status == "FAILED"
    assert "EMPTY_UNIVERSE" in (row.error_detail or "")


def test_all_empty_bars_is_not_reported_as_success(client, monkeypatch):
    monkeypatch.setattr(realtime_monitor, "_build_monitor_universe", lambda *a, **kw: ["NVDA", "AAPL"])
    monkeypatch.setattr(gateway, "get_bars", lambda *a, **kw: [])
    monkeypatch.setattr(
        "engine.autonomous_hub.run_autopilot_cron_tick",
        lambda **kwargs: {"ok": True, "autopilot": {"ok": True, "total_new_signals": 0, "errors": []}},
    )

    resp = client.post("/api/internal/cron/tick", json=_payload("2026-12-09T09:00"))
    body = resp.json()
    assert body["status"] == "FAILED"
    assert body["scanned_count"] == 0
    assert body["empty_count"] == 2
    row = _last_run()
    assert row.status == "FAILED"
    assert "NO_CLOSED_DATA" in (row.error_detail or "")


def test_partial_data_is_reported_as_partial(client, monkeypatch):
    def _get_bars(sym, **kwargs):
        return _bars() if str(sym) == "NVDA" else []

    monkeypatch.setattr(realtime_monitor, "_build_monitor_universe", lambda *a, **kw: ["NVDA", "AAPL"])
    monkeypatch.setattr(gateway, "get_bars", _get_bars)
    monkeypatch.setattr(
        "engine.autonomous_hub.run_autopilot_cron_tick",
        lambda **kwargs: {"ok": True, "autopilot": {"ok": True, "total_new_signals": 1, "errors": []}},
    )

    resp = client.post("/api/internal/cron/tick", json=_payload("2026-12-09T10:00"))
    body = resp.json()
    assert body["status"] == "PARTIAL_SUCCESS"
    assert body["ok"] is False
    assert body["scanned_count"] == 1
    assert body["empty_count"] == 1
    data_stage = [s for s in body["summary"]["stages"] if s["stage"] == "market_data"][0]
    assert data_stage["samples"]["empty"] == ["AAPL:1d"]


def test_universe_is_read_from_user_scope_not_a_frozen_list(client, monkeypatch):
    monkeypatch.setattr(realtime_monitor, "_build_monitor_universe", lambda *a, **kw: ["600519.SH"])
    monkeypatch.setattr(gateway, "get_bars", lambda *a, **kw: _bars())
    monkeypatch.setattr(
        "engine.autonomous_hub.run_autopilot_cron_tick",
        lambda **kwargs: {"ok": True, "autopilot": {"ok": True, "total_new_signals": 0, "errors": []}},
    )

    resp = client.post("/api/internal/cron/tick", json=_payload("2026-12-09T11:00"))
    body = resp.json()
    assert body["expected_count"] == 1
    assert body["summary"]["universe"]["symbols_sample"] == ["600519.SH"]
    assert body["status"] == "SUCCESS"


def test_real_signal_counts_are_persisted_not_hardcoded_zero(client, monkeypatch):
    monkeypatch.setattr(realtime_monitor, "_build_monitor_universe", lambda *a, **kw: ["NVDA"])
    monkeypatch.setattr(gateway, "get_bars", lambda *a, **kw: _bars())
    monkeypatch.setattr(
        "engine.autonomous_hub.run_autopilot_cron_tick",
        lambda **kwargs: {
            "ok": True,
            "autopilot": {
                "ok": True,
                "total_new_signals": 3,
                "total_filled_orders": 2,
                "deployments_scanned": 5,
                "errors": [],
            },
        },
    )

    resp = client.post("/api/internal/cron/tick", json=_payload("2026-12-09T12:00"))
    body = resp.json()
    assert body["events_created"] == 3
    assert body["status"] == "SUCCESS"
    signals = [s for s in body["summary"]["stages"] if s["stage"] == "signals"][0]
    assert signals["new_signals"] == 3
    assert signals["filled_virtual_orders"] == 2
    assert signals["deployments_scanned"] == 5
    row = _last_run()
    assert row.events_created == 3
    assert row.scanned_count == 1


def test_same_scheduled_slot_is_idempotent(client, monkeypatch):
    monkeypatch.setattr(realtime_monitor, "_build_monitor_universe", lambda *a, **kw: ["NVDA"])
    monkeypatch.setattr(gateway, "get_bars", lambda *a, **kw: _bars())
    monkeypatch.setattr(
        "engine.autonomous_hub.run_autopilot_cron_tick",
        lambda **kwargs: {"ok": True, "autopilot": {"ok": True, "total_new_signals": 0, "errors": []}},
    )

    first = client.post("/api/internal/cron/tick", json=_payload("2026-12-09T13:00")).json()
    second = client.post("/api/internal/cron/tick", json=_payload("2026-12-09T13:00")).json()
    assert second["deduplicated"] is True
    assert second["job_run_id"] == first["job_run_id"]


def test_crashed_running_row_is_not_reported_as_success(client, monkeypatch):
    """A stale RUNNING row proves nothing: the tick must not answer ok=True for it."""
    import hashlib
    from datetime import datetime as _dt

    slot = "2026-12-09T14:00"
    business_key = hashlib.sha256(f"cloud_cron:market_tick:{slot}".encode()).hexdigest()[:48]
    db = SessionLocal()
    try:
        db.add(
            BackgroundJobRun(
                job_name="cloud_cron_market_tick",
                business_key=business_key,
                status="RUNNING",
                stage="STARTED",
                started_at=_dt(2026, 12, 9, 14, 0, 0),
                attempts=1,
            )
        )
        db.commit()
    finally:
        db.close()

    resp = client.post("/api/internal/cron/tick", json={"mode": "market_tick", "scheduled_time": slot})
    body = resp.json()
    assert body["deduplicated"] is True
    assert body["status"] == "RUNNING"
    assert body["ok"] is False, "a crashed RUNNING row must never be reported as success"
