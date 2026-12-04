"""QP-005/008/036: durable item-level full-universe scan behavior."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

import database
from models.universe_scan import UniverseScanItem, UniverseScanRun
from services import universe_scan


_PRIVATE_EXPORT_ENV = os.environ.get("QP_PRIVATE_724_EXPORT", "").strip()
PRIVATE_EXPORT = Path(_PRIVATE_EXPORT_ENV) if _PRIVATE_EXPORT_ENV else Path("__missing_private_724_export__")


def _cleanup(run_ids):
    with database.SessionLocal() as db:
        for run_id in run_ids:
            db.query(UniverseScanItem).filter_by(run_id=run_id).delete()
            db.query(UniverseScanRun).filter_by(run_id=run_id).delete()
        db.commit()


def test_scan_is_idempotent_itemized_and_resumable(monkeypatch):
    targets = [
        universe_scan.ScanTarget(i, f"TEST{i}", f"Test {i}", "US", "test", False)
        for i in range(1, 5)
    ]
    monkeypatch.setattr(
        universe_scan,
        "resolve_watchlist_targets",
        lambda **_: (targets, len(targets)),
    )
    run = universe_scan.create_scan_run(
        idempotency_key="pytest:universe-scan:itemized",
        max_workers=2,
    )
    run_id = run["run_id"]
    try:
        duplicate = universe_scan.create_scan_run(idempotency_key="pytest:universe-scan:itemized")
        assert duplicate["reused"] is True
        assert duplicate["run_id"] == run_id

        def first_pass(item):
            if item["source_symbol"] == "TEST1":
                return {"status": "SUCCESS", "history_sufficient": True}
            if item["source_symbol"] == "TEST2":
                return {"status": "PARTIAL", "history_sufficient": False}
            if item["source_symbol"] == "TEST3":
                return {"status": "FAILED", "error_code": "PROVIDER_FAILURE"}
            raise TimeoutError("provider timeout")

        result = universe_scan.run_scan(run_id, fetcher=first_pass)
        assert result["status"] == "PARTIAL"
        assert result["total_count"] == 4
        assert result["processed_count"] == 4
        assert result["success_count"] == 1
        assert result["partial_count"] == 1
        assert result["failed_count"] == 2
        assert result["summary"]["accounting_balanced"] is True
        assert [item["position"] for item in result["items"]] == [1, 2, 3, 4]
        assert result["items"][3]["error_code"] == "PROVIDER_TIMEOUT"

        def second_pass(_item):
            return {"status": "SUCCESS", "history_sufficient": True}

        retried = universe_scan.run_scan(run_id, fetcher=second_pass, retry_failed=True)
        assert retried["status"] == "SUCCEEDED"
        assert retried["success_count"] == 4
        assert retried["failed_count"] == 0
        assert retried["summary"]["accounting_balanced"] is True
    finally:
        _cleanup([run_id])


def test_scan_definition_separates_source_identities_from_local_extras(monkeypatch):
    items = [
        {
            "symbol": "SRC1",
            "source_code": "SRC1.US",
            "source_market": "US",
            "source_rank": 1,
            "group": "g1",
        },
        {
            "symbol": "SRC2",
            "source_code": "SRC2.US",
            "source_market": "US",
            "source_rank": 2,
            "group": "g1",
        },
        {
            "symbol": "LOCAL",
            "source_code": "LOCAL",
            "source_market": "US",
            "group": "g1",
        },
    ]
    monkeypatch.setattr(
        "intelligence.workbench_service.get_watchlist",
        lambda: {"items": items},
    )
    targets, source_total = universe_scan.resolve_watchlist_targets()
    assert source_total == 3
    assert len(targets) == 3
    assert [target.source_rank for target in targets] == [1, 2, None]


@pytest.mark.skipif(not PRIVATE_EXPORT.exists(), reason="private 724 source is not available on this machine")
def test_private_724_scope_is_not_silently_truncated(monkeypatch):
    payload = json.loads(PRIVATE_EXPORT.read_text(encoding="utf-8"))
    source_items = payload["items"]
    targets = [
        universe_scan.ScanTarget(
            position=index,
            source_symbol=item["source_code"],
            display_name=item.get("source_name") or "",
            source_market=item.get("source_market") or "",
            group_name=(item.get("custom_groups") or [""])[0],
            pinned=bool(item.get("pinned")),
            source_rank=int(item.get("source_rank") or 0) or None,
        )
        for index, item in enumerate(source_items, start=1)
    ]
    monkeypatch.setattr(
        universe_scan,
        "resolve_watchlist_targets",
        lambda **_: (targets, len(targets)),
    )
    run = universe_scan.create_scan_run(idempotency_key="pytest:private-724-scope")
    run_id = run["run_id"]
    try:
        assert run["total_count"] == 724
        assert run["definition"]["source_identity_count"] == 724
        assert run["definition"]["additional_local_count"] == 0
        assert run["truncated"] is False
        assert run["pending_count"] == 724
        definition = run["definition"]
        assert definition["position_41"] == source_items[40]["source_code"]
        assert definition["position_61"] == source_items[60]["source_code"]
        assert definition["last_symbol"] == source_items[-1]["source_code"]
        with database.SessionLocal() as db:
            assert db.query(UniverseScanItem).filter_by(run_id=run_id).count() == 724
    finally:
        _cleanup([run_id])
