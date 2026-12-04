"""QP-008: the persistent worker must schedule full-universe scans on real periods."""

from __future__ import annotations

from data_gateway import scheduler as data_scheduler


def test_universe_scan_job_uses_stable_slot_idempotency_key(monkeypatch):
    calls = []

    def fake_run_universe_scan(**kwargs):
        calls.append(kwargs)
        return {"mode": "universe-scan", "skipped": False, "run_id": "scan_test", "status": "SUCCEEDED"}

    monkeypatch.setattr("worker.run_universe_scan", fake_run_universe_scan)
    result = data_scheduler.universe_scan_job()

    assert result["status"] == "SUCCEEDED"
    assert len(calls) == 1
    assert calls[0]["scope_type"] == "all_watchlist"
    assert calls[0]["idempotency_key"].startswith("universe-scan:")
    assert len(calls[0]["idempotency_key"]) <= 160


def test_scheduler_registers_universe_scan_and_respects_disable(monkeypatch):
    data_scheduler.stop_scheduler()
    monkeypatch.setattr(data_scheduler.settings, "UNIVERSE_SCAN_ENABLED", True)
    monkeypatch.setattr(data_scheduler.settings, "UNIVERSE_SCAN_INTERVAL_MINUTES", 90)
    data_scheduler.start_scheduler()
    try:
        job = data_scheduler.scheduler.get_job("universe_scan_cycle")
        assert job is not None
        assert job.max_instances == 1
    finally:
        data_scheduler.stop_scheduler()

    monkeypatch.setattr(data_scheduler.settings, "UNIVERSE_SCAN_ENABLED", False)
    data_scheduler.start_scheduler()
    try:
        assert data_scheduler.scheduler.get_job("universe_scan_cycle") is None
    finally:
        data_scheduler.stop_scheduler()
