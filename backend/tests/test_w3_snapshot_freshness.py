"""W3: a stale public snapshot must be reported as stale, never as live data."""

from __future__ import annotations

import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_snapshot_freshness.py"


def _module():
    spec = importlib.util.spec_from_file_location("check_snapshot_freshness", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_fresh_snapshot_passes():
    mod = _module()
    now = datetime(2026, 12, 9, 6, 0, tzinfo=timezone.utc)
    payload = {"snapshot_generated_at": (now - timedelta(hours=3)).isoformat()}
    assert mod.evaluate_snapshot({}, payload, max_age_hours=36, now=now)["status"] == "FRESH"


def test_stale_snapshot_fails_even_though_http_is_200():
    mod = _module()
    now = datetime(2026, 12, 9, 6, 0, tzinfo=timezone.utc)
    payload = {"snapshot_generated_at": (now - timedelta(hours=40)).isoformat()}
    decision = mod.evaluate_snapshot({}, payload, max_age_hours=36, now=now)
    assert decision["status"] == "STALE"
    assert decision["age_hours"] >= 40


def test_missing_timestamp_is_not_treated_as_fresh():
    mod = _module()
    assert mod.evaluate_snapshot({}, {}, max_age_hours=36)["status"] == "NO_TIMESTAMP"
