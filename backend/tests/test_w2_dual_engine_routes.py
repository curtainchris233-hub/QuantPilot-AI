"""W2/Q06: dual-engine migration ledger must stay honest.

Every public compute route served by the legacy edge engine is a place where two
implementations can disagree. The ledger records which routes already have a Python
counterpart, and the test fails if the backend loses one or if the file grows silently.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / "scripts" / "legacy_engine_routes.json"
SPEC = ROOT / "openapi" / "openapi.json"


def _ledger() -> dict:
    return json.loads(LEDGER.read_text(encoding="utf-8"))


def test_every_route_is_classified():
    data = _ledger()
    rows = data["routes"]
    assert rows, "台账不能为空"
    for row in rows:
        assert row["status"] in ("MIGRATED", "EDGE_ONLY")
        if row["status"] == "MIGRATED":
            assert row["backend_route"], row


def test_migrated_routes_still_exist_in_the_backend():
    """A route marked MIGRATED must really be served by Python, not just claimed."""
    spec_paths = set(json.loads(SPEC.read_text(encoding="utf-8"))["paths"].keys())
    missing = [
        row["backend_route"]
        for row in _ledger()["routes"]
        if row["status"] == "MIGRATED" and row["backend_route"] not in spec_paths
    ]
    assert not missing, "台账声称已迁移但后端没有该路径：" + ", ".join(missing)


def test_summary_matches_rows():
    data = _ledger()
    rows = data["routes"]
    summary = data["summary"]
    assert summary["total"] == len(rows)
    assert summary["migrated"] == sum(1 for r in rows if r["status"] == "MIGRATED")
    assert summary["edge_only"] == sum(1 for r in rows if r["status"] == "EDGE_ONLY")
    assert summary["migrated"] == summary["total"]
    assert summary["edge_only"] == 0
