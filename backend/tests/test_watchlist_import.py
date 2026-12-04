"""QP-001 / QP-002 bulk personal watchlist & thematic group import tests.

Synthetic fixtures only: this module never reads, embeds or asserts against the private
personal export document. It exercises the importer contract:

- dry-run preview counts / per-item statuses and zero writes
- atomic, idempotent apply (second import net-adds 0)
- unresolved / unsupported source items retained as `待处理` with explicit reasons
- multi-group membership, system-group reconciliation only, pinned order
- old watchlist rows / old custom groups preserved with user-authored fields untouched
- transaction failure rolls the whole import (watchlist + groups) back and logs FAILED
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session as OrmSession

import intelligence.workbench_service as wb
from database import SessionLocal, ensure_intelligence_tables
from data_gateway.gateway import gateway
from intelligence.workbench_service import (
    WATCHLIST_GROUPS_ROW_KEY,
    WATCHLIST_IMPORT_RUNS_INDEX_KEY,
    WATCHLIST_IMPORT_RUN_KEY_PREFIX,
    WATCHLIST_ROW_KEY,
    WatchlistImportError,
    get_watchlist,
    get_watchlist_import_run,
    import_watchlist_from_payload,
    list_watchlist_groups,
    list_watchlist_import_runs,
    preview_watchlist_import,
)
from main import app
from models.setting import AppSetting
from security.service_auth import PUBLIC_COMPUTE_ROUTES, PUBLIC_READ_ROUTES

client = TestClient(app)

IMPORT_ROUTES = (
    "/api/workbench/watchlist/import",
    "/api/workbench/watchlist/import/preview",
    "/api/workbench/watchlist/import/runs",
    "/api/workbench/watchlist/import/runs/{run_id}",
)

OPTION_CODE = "TEST270319C350000.US"
JP_CODE = "9999.JP"
AU_CODE = "ZZZ.AU"

OLD_WATCHLIST: List[Dict[str, Any]] = [
    {
        "symbol": "0883.HK",
        "name": "旧港股",
        "group": "我的旧分组",
        "note": "手写备注：只做研究",
        "pinned": False,
        "added_at": "2025-01-01T00:00:00+00:00",
    },
    {
        "symbol": "QOLD",
        "name": "旧美股",
        "group": "我的旧分组",
        "note": "",
        "pinned": True,
        "added_at": "2025-01-02T00:00:00+00:00",
    },
]

OLD_GROUPS: List[Dict[str, Any]] = [
    {
        "id": "old-a",
        "name": "旧组甲",
        "description": "手写分组说明",
        "symbols": ["0883.HK", "QOLD"],
        "count": 2,
        "updated_at": "2025-01-01T00:00:00+00:00",
    },
    {
        "id": "old-b",
        "name": "旧组乙",
        "description": "",
        "symbols": [],
        "count": 0,
        "updated_at": "2025-01-01T00:00:00+00:00",
    },
]


def _source_payload() -> Dict[str, Any]:
    """Build a fresh synthetic export document shaped like a personal watchlist export."""
    items: List[Dict[str, Any]] = [
        {
            "source_rank": 1,
            "source_code": "QAAA.US",
            "source_name": "Alpha Holdings",
            "source_market": "US",
            "canonical_candidate": "QAAA",
            "instrument_type_hint": "unknown_equity_or_fund",
            "mapping_status": "pending_provider_validation",
            "followed_price_original_currency": 12.5,
            "followed_at_beijing": "2026-01-02T10:00:00",
            "pinned": True,
            "custom_groups": ["测试核心池"],
            "system_groups": ["all", "us"],
            "coverage_exact_candidate": {"history": True, "quotes": True, "seed": True, "watchlist": False},
        },
        {
            "source_rank": 2,
            "source_code": "QBBB.US",
            "source_name": "Beta Fund",
            "source_market": "US",
            "canonical_candidate": "QBBB",
            "instrument_type_hint": "unknown_equity_or_fund",
            "mapping_status": "pending_provider_validation",
            "followed_price_original_currency": 88.0,
            "followed_at_beijing": "2026-01-03T10:00:00",
            "pinned": True,
            "custom_groups": ["测试宽基", "测试多组"],
            "system_groups": ["all", "us"],
            "coverage_exact_candidate": {"history": False, "quotes": False, "seed": False, "watchlist": False},
        },
        {
            "source_rank": 3,
            "source_code": "883.HK",
            "source_name": "Gamma HK",
            "source_market": "HK",
            "canonical_candidate": "0883.HK",
            "instrument_type_hint": "unknown_equity_or_fund",
            "mapping_status": "pending_provider_validation",
            "followed_price_original_currency": 24.2,
            "followed_at_beijing": "2026-01-04T10:00:00",
            "pinned": False,
            "custom_groups": ["测试港股"],
            "system_groups": ["all", "hk"],
            "coverage_exact_candidate": {"history": True, "quotes": True, "seed": True, "watchlist": False},
        },
        {
            "source_rank": 4,
            "source_code": OPTION_CODE,
            "source_name": "Test Call",
            "source_market": "US",
            "canonical_candidate": OPTION_CODE,
            "instrument_type_hint": "option_contract",
            "mapping_status": "needs_option_support",
            "followed_price_original_currency": 6.5,
            "followed_at_beijing": "2026-01-05T10:00:00",
            "pinned": False,
            "custom_groups": ["测试期权"],
            "system_groups": ["all", "us", "options"],
            "coverage_exact_candidate": {"history": False, "quotes": False, "seed": False, "watchlist": False},
        },
        {
            "source_rank": 5,
            "source_code": JP_CODE,
            "source_name": "Test Japan Corp",
            "source_market": "JP",
            "canonical_candidate": None,
            "instrument_type_hint": "unknown_equity_or_fund",
            "mapping_status": "needs_market_support",
            "followed_price_original_currency": None,
            "followed_at_beijing": "2026-01-06T10:00:00",
            "pinned": False,
            "custom_groups": ["测试多组", "测试港股"],
            "system_groups": ["all", "jp"],
            "coverage_exact_candidate": {"history": False, "quotes": False, "seed": False, "watchlist": False},
        },
        {
            "source_rank": 6,
            "source_code": AU_CODE,
            "source_name": "Test Australia Ltd",
            "source_market": "AU",
            "canonical_candidate": None,
            "instrument_type_hint": "unknown_equity_or_fund",
            "mapping_status": "needs_market_support",
            "followed_price_original_currency": 0,
            "followed_at_beijing": "2026-01-07T10:00:00",
            "pinned": False,
            "custom_groups": [],
            "system_groups": ["all", "au"],
            "coverage_exact_candidate": {"history": False, "quotes": False, "seed": False, "watchlist": False},
        },
        {
            # Duplicate identity inside the same document: must be counted, never silently added.
            "source_rank": 7,
            "source_code": "QAAA.US",
            "source_name": "Alpha Holdings (duplicate row)",
            "source_market": "US",
            "canonical_candidate": "QAAA",
            "instrument_type_hint": "unknown_equity_or_fund",
            "mapping_status": "pending_provider_validation",
            "followed_price_original_currency": 12.5,
            "followed_at_beijing": "2026-01-08T10:00:00",
            "pinned": False,
            "custom_groups": [],
            "system_groups": ["all"],
            "coverage_exact_candidate": {"history": True, "quotes": True, "seed": True, "watchlist": False},
        },
        {
            # Structurally invalid row: retained in the run log with an explicit reason.
            "source_rank": 8,
            "source_code": "",
            "source_name": "Broken Row",
            "source_market": "US",
            "canonical_candidate": None,
            "instrument_type_hint": "unknown_equity_or_fund",
            "mapping_status": "needs_identity_resolution",
            "followed_price_original_currency": 0,
            "followed_at_beijing": "",
            "pinned": False,
            "custom_groups": [],
            "system_groups": [],
            "coverage_exact_candidate": {"history": False, "quotes": False, "seed": False, "watchlist": False},
        },
    ]
    groups: List[Dict[str, Any]] = [
        {
            "source_group_id": "9001",
            "name": "测试核心池",
            "type": "custom",
            "expected_count": 1,
            "members": [{"source_code": "QAAA.US", "rank": 1}],
        },
        {
            "source_group_id": "9002",
            "name": "测试宽基",
            "type": "custom",
            "expected_count": 1,
            "members": [{"source_code": "QBBB.US", "rank": 1}],
        },
        {
            "source_group_id": "9003",
            "name": "测试多组",
            "type": "custom",
            "expected_count": 3,
            "members": [
                {"source_code": "QBBB.US", "rank": 1},
                {"source_code": "883.HK", "rank": 2},
                {"source_code": JP_CODE, "rank": 3},
            ],
        },
        {
            "source_group_id": "9004",
            "name": "测试港股",
            "type": "custom",
            "expected_count": 2,
            "members": [
                {"source_code": "883.HK", "rank": 1},
                {"source_code": JP_CODE, "rank": 2},
            ],
        },
        {
            "source_group_id": "9005",
            "name": "测试期权",
            "type": "custom",
            "expected_count": 1,
            "members": [{"source_code": OPTION_CODE, "rank": 1}],
        },
        {
            "source_group_id": "9100",
            "name": "all",
            "type": "system",
            "expected_count": 6,
            "members": [
                {"source_code": "QAAA.US", "rank": 1},
                {"source_code": "QBBB.US", "rank": 2},
                {"source_code": "883.HK", "rank": 3},
                {"source_code": OPTION_CODE, "rank": 4},
                {"source_code": JP_CODE, "rank": 5},
                {"source_code": AU_CODE, "rank": 6},
            ],
        },
        {
            "source_group_id": "9101",
            "name": "us",
            "type": "system",
            "expected_count": 3,
            "members": [
                {"source_code": "QAAA.US", "rank": 1},
                {"source_code": "QBBB.US", "rank": 2},
                {"source_code": OPTION_CODE, "rank": 3},
            ],
        },
        {
            "source_group_id": "9102",
            "name": "options",
            "type": "system",
            "expected_count": 1,
            "members": [{"source_code": OPTION_CODE, "rank": 1}],
        },
    ]
    return {
        "metadata": {
            "source_filename": "synthetic_watchlist_export.json",
            "source_sha256": "b" * 64,
            "export_date_beijing": "2026-01-10",
            "audit_date_beijing": "2026-01-11",
            "unique_source_items": len(items),
            "custom_groups": 5,
            "system_groups": 3,
            "group_membership_records": 18,
            "pinned": 2,
        },
        "items": items,
        "groups": groups,
    }


def _delete_import_rows(db: Any) -> None:
    db.query(AppSetting).filter(AppSetting.key.like(f"{WATCHLIST_IMPORT_RUN_KEY_PREFIX}%")).delete(
        synchronize_session=False
    )
    db.query(AppSetting).filter_by(key=WATCHLIST_IMPORT_RUNS_INDEX_KEY).delete()
    db.query(AppSetting).filter_by(key=WATCHLIST_ROW_KEY).delete()
    db.query(AppSetting).filter_by(key=WATCHLIST_GROUPS_ROW_KEY).delete()


@pytest.fixture(autouse=True)
def _clean_import_state():
    ensure_intelligence_tables()
    gateway.cache.invalidate_prefix("workbench_pulse:")
    db = SessionLocal()
    try:
        _delete_import_rows(db)
        db.commit()
    finally:
        db.close()
    yield
    gateway.cache.invalidate_prefix("workbench_pulse:")
    db = SessionLocal()
    try:
        _delete_import_rows(db)
        db.commit()
    finally:
        db.close()


def _seed_old_state() -> None:
    wb._persist_watchlist([dict(item) for item in OLD_WATCHLIST])
    wb._persist_custom_groups([dict(group, symbols=list(group["symbols"])) for group in OLD_GROUPS])


def _raw_state_snapshot() -> Dict[str, Any]:
    db = SessionLocal()
    try:
        rows = (
            db.query(AppSetting)
            .filter(
                AppSetting.key.in_(
                    (
                        WATCHLIST_ROW_KEY,
                        WATCHLIST_GROUPS_ROW_KEY,
                        WATCHLIST_IMPORT_RUNS_INDEX_KEY,
                    )
                )
            )
            .all()
        )
        run_rows = db.query(AppSetting).filter(AppSetting.key.like(f"{WATCHLIST_IMPORT_RUN_KEY_PREFIX}%")).all()
        return {
            "settings": {str(row.key): str(row.value_json) for row in rows},
            "run_rows": {str(row.key): str(row.value_json) for row in run_rows},
        }
    finally:
        db.close()


def _status_by_rank(preview_or_run: Dict[str, Any]) -> Dict[int, str]:
    return {int(record["source_rank"]): str(record["status"]) for record in preview_or_run["items"]}


def _group_by_name(groups: List[Dict[str, Any]], name: str) -> Dict[str, Any]:
    for group in groups:
        if group.get("name") == name:
            return group
    raise AssertionError(f"missing group {name!r}")


def test_preview_is_read_only_and_reports_per_item_status() -> None:
    _seed_old_state()
    before = _raw_state_snapshot()

    preview = preview_watchlist_import(_source_payload(), batch_size=3)

    assert preview["status"] == "PREVIEW"
    assert preview["dry_run"] is True
    assert preview["persisted"] is False
    assert preview["counts"] == {
        "total": 8,
        "new": 1,
        "exists": 1,
        "unresolved": 3,
        "pending_quote_permission": 1,
        "invalid": 1,
        "duplicate": 1,
    }
    assert preview["will_add"] == 5
    statuses = _status_by_rank(preview)
    assert statuses[1] == "NEW"
    assert statuses[2] == "PENDING_QUOTE_PERMISSION"
    assert statuses[3] == "EXISTS"
    assert statuses[4] == "UNRESOLVED"
    assert statuses[5] == "UNRESOLVED"
    assert statuses[6] == "UNRESOLVED"
    assert statuses[7] == "DUPLICATE"
    assert statuses[8] == "INVALID"
    assert all(record["reason_zh"] for record in preview["items"])
    assert preview["watchlist"]["resulting_count"] == 7
    assert preview["watchlist"]["added"] == 5
    assert preview["batch_count"] == 3
    assert [batch["count"] for batch in preview["batches"]] == [3, 3, 2]
    assert sum(batch["count"] for batch in preview["batches"]) == 8

    groups = preview["groups"]
    assert groups["custom_groups_total"] == 5
    assert groups["custom_groups_created"] == 5
    assert groups["custom_members_tracked"] == 8
    assert groups["system_groups_total"] == 3
    assert groups["system_members_tracked"] == 10
    assert groups["membership_records_tracked"] == 18
    assert groups["derived_all_members"] == 6

    # Dry-run must not write anything (no watchlist/groups rows, no run audit rows).
    assert _raw_state_snapshot() == before
    assert list_watchlist_import_runs()["count"] == 0


def test_import_is_idempotent_and_writes_auditable_run_records() -> None:
    _seed_old_state()

    first = import_watchlist_from_payload(_source_payload(), batch_size=3)
    assert first["status"] == "APPLIED"
    assert first["applied"] is True
    assert first["data_changed"] is True
    assert first["counts"]["new"] == 1
    assert first["counts"]["exists"] == 1
    assert first["counts"]["unresolved"] == 3
    assert first["counts"]["pending_quote_permission"] == 1
    assert first["counts"]["invalid"] == 1
    assert first["counts"]["duplicate"] == 1
    assert first["will_add"] == 5
    assert first["watchlist"]["resulting_count"] == 7
    assert len(first["batches"]) == 3
    assert first["batch_size"] == 3
    assert len(first["source_sha256"]) == 64
    assert first["declared_source_sha256"] == "b" * 64
    assert first["run_id"]
    assert first["duration_ms"] >= 0

    detail = get_watchlist_import_run(first["run_id"])
    record = detail["record"]
    assert record["status"] == "APPLIED"
    assert record["source_sha256"] == first["source_sha256"]
    assert record["source_filename"] == "synthetic_watchlist_export.json"
    assert len(record["items"]) == 8
    assert record["batches"] == first["batches"]

    after_first = get_watchlist()
    assert after_first["count"] == 7
    first_symbols = [item["symbol"] for item in after_first["items"]]

    second = import_watchlist_from_payload(_source_payload(), batch_size=3)
    assert second["status"] == "NOOP"
    assert second["data_changed"] is False
    assert second["will_add"] == 0
    assert second["counts"]["new"] == 0
    assert second["counts"]["unresolved"] == 0
    assert second["counts"]["pending_quote_permission"] == 0
    assert second["counts"]["exists"] == 6
    assert second["counts"]["duplicate"] == 1
    assert second["counts"]["invalid"] == 1
    assert second["watchlist"]["resulting_count"] == 7
    assert second["source_sha256"] == first["source_sha256"]

    after_second = get_watchlist()
    assert after_second["count"] == 7
    assert [item["symbol"] for item in after_second["items"]] == first_symbols
    assert len(list_watchlist_groups()["groups"]) == 7

    runs = list_watchlist_import_runs()
    assert runs["count"] == 2
    assert [run["status"] for run in runs["runs"]] == ["NOOP", "APPLIED"]
    assert runs["runs"][0]["run_id"] == second["run_id"]
    assert runs["runs"][1]["run_id"] == first["run_id"]


def test_unresolved_source_items_are_retained_as_pending_entries(monkeypatch) -> None:
    _seed_old_state()
    result = import_watchlist_from_payload(_source_payload())
    items = {item["symbol"]: item for item in get_watchlist()["items"]}
    pending = [item for item in items.values() if item.get("pending")]

    assert len(pending) == 3
    assert {item["symbol"] for item in pending} == {OPTION_CODE, JP_CODE, AU_CODE}

    option = items[OPTION_CODE]
    assert option["source_code"] == OPTION_CODE
    assert option["source_market"] == "US"
    assert option["instrument_type"] == "option_contract"
    assert option["mapping_status"] == "needs_option_support"
    assert option["import_status"] == "UNRESOLVED"
    assert option["followed_price_original_currency"] == 6.5
    assert option["followed_price_is_historical"] is True
    assert "期权" in option["pending_reason"]
    # Historical followed price must never be exposed as a live/current price field.
    assert "price" not in option
    assert "change_percent" not in option

    japan = items[JP_CODE]
    assert japan["market"] == "japan_equity"
    assert japan["currency"] == "JPY"
    assert "暂不支持" in japan["pending_reason"]

    australia = items[AU_CODE]
    assert australia["market"] == "australia_equity"
    assert australia["followed_price_original_currency"] == 0.0

    detail = get_watchlist_import_run(result["run_id"])["record"]
    unresolved = [row for row in detail["items"] if row["status"] == "UNRESOLVED"]
    assert len(unresolved) == 3
    assert all(row["reason_zh"] for row in unresolved)
    assert {row["source_code"] for row in unresolved} == {OPTION_CODE, JP_CODE, AU_CODE}

    # The pulse must show pending entries without fetching quotes or inventing prices.
    from intelligence.workbench_service import get_workbench_pulse

    def _fake_quote(symbol: str, force_refresh: bool = False):
        return {
            "symbol": symbol,
            "canonical_symbol": symbol,
            "name": symbol,
            "price": None,
            "change_percent": None,
            "currency": "USD",
            "quality_status": "UNAVAILABLE",
            "source": "test",
            "updated_at": None,
        }

    monkeypatch.setattr(wb.gateway, "get_quote", _fake_quote)
    pulse_items = {
        row["symbol"]: row for row in get_workbench_pulse(refresh=True)["watchlist"]["items"]
    }
    assert pulse_items[OPTION_CODE]["price"] is None
    assert pulse_items[OPTION_CODE]["quote_deferred"] is True
    assert pulse_items[OPTION_CODE]["source"] == "pending_resolution"


def test_pending_entries_can_be_removed_from_watchlist_and_groups() -> None:
    _seed_old_state()
    import_watchlist_from_payload(_source_payload())

    pending_delete = client.delete(f"/api/workbench/watchlist/items/{OPTION_CODE}")
    assert pending_delete.status_code == 200
    assert pending_delete.json()["status"] == "REMOVED"
    assert OPTION_CODE not in [item["symbol"] for item in get_watchlist()["items"]]

    normal_delete = client.delete("/api/workbench/watchlist/items/0883.HK")
    assert normal_delete.status_code == 200
    assert normal_delete.json()["status"] == "REMOVED"

    unknown_delete = client.delete("/api/workbench/watchlist/items/123")
    assert unknown_delete.status_code == 400
    assert unknown_delete.json()["detail"]["code"] == "INVALID_SYMBOL"

    groups = list_watchlist_groups()["groups"]
    option_group = _group_by_name(groups, "测试期权")
    group_delete = client.delete(f"/api/workbench/watchlist/groups/{option_group['id']}/items/{OPTION_CODE}")
    assert group_delete.status_code == 200
    assert group_delete.json()["status"] == "REMOVED"
    assert OPTION_CODE not in group_delete.json()["group"]["symbols"]
    assert "pending_symbols" not in group_delete.json()["group"]


def test_multi_group_membership_and_system_group_reconciliation_only() -> None:
    _seed_old_state()
    result = import_watchlist_from_payload(_source_payload())
    groups = list_watchlist_groups()["groups"]

    assert len(groups) == 7  # 2 preserved old groups + 5 imported custom groups
    assert _group_by_name(groups, "旧组甲")["symbols"] == ["0883.HK", "QOLD"]
    assert _group_by_name(groups, "旧组乙")["symbols"] == []

    multi = _group_by_name(groups, "测试多组")
    assert multi["symbols"] == ["QBBB", "0883.HK", JP_CODE]
    assert multi["count"] == 3
    hk = _group_by_name(groups, "测试港股")
    assert hk["symbols"] == ["0883.HK", JP_CODE]
    # A symbol may live in several groups at once.
    assert "QBBB" in _group_by_name(groups, "测试宽基")["symbols"]
    assert JP_CODE in multi["symbols"] and JP_CODE in hk["symbols"]

    option_group = _group_by_name(groups, "测试期权")
    assert option_group["symbols"] == [OPTION_CODE]
    assert option_group["pending_symbols"] == [OPTION_CODE]
    assert option_group["source_group_id"] == "9005"
    assert option_group["source_expected_count"] == 1

    summary = result["groups"]
    assert summary["custom_groups_created"] == 5
    assert summary["custom_members_tracked"] == 8
    assert summary["custom_memberships_added"] == 8
    assert summary["system_groups_total"] == 3
    assert summary["system_members_tracked"] == 10
    assert summary["membership_records_tracked"] == 18
    assert summary["source_membership_records"] == 18

    # System groups are reconciled in the audit log only; they never enter runtime groups.
    names = {group["name"] for group in groups}
    assert "all" not in names and "us" not in names and "options" not in names
    record = get_watchlist_import_run(result["run_id"])["record"]
    system_rows = record["system_groups"]
    assert {row["name"] for row in system_rows} == {"all", "us", "options"}
    assert all(row["runtime_effect"] == "reconciliation_only" for row in system_rows)
    assert all(row["matches_expected"] is True for row in system_rows)


def test_pinned_order_preserved_and_old_items_not_overwritten() -> None:
    _seed_old_state()
    result = import_watchlist_from_payload(_source_payload())
    items = get_watchlist()["items"]
    symbols = [item["symbol"] for item in items]

    # Old rows keep their relative order and user-authored fields.
    assert symbols[:2] == ["0883.HK", "QOLD"]
    old_hk = items[0]
    assert old_hk["name"] == "旧港股"
    assert old_hk["group"] == "我的旧分组"
    assert old_hk["note"] == "手写备注：只做研究"
    assert old_hk["pinned"] is False
    assert old_hk["added_at"].startswith("2025-01-01")
    # Imported provenance is attached without replacing manual fields.
    assert old_hk["source_code"] == "883.HK"
    assert old_hk["mapping_status"] == "pending_provider_validation"

    # Source-pinned rows (ranks 1 and 2) come first inside the imported block, in source order.
    assert symbols == ["0883.HK", "QOLD", "QAAA", "QBBB", OPTION_CODE, JP_CODE, AU_CODE]
    pinned_symbols = [item["symbol"] for item in items if item.get("pinned")]
    assert pinned_symbols == ["QOLD", "QAAA", "QBBB"]
    assert result["watchlist"]["pinned_order"] == ["QAAA", "QBBB"]
    assert result["watchlist"]["pinned_count"] == 2

    second = import_watchlist_from_payload(_source_payload())
    assert second["status"] == "NOOP"
    assert [item["symbol"] for item in get_watchlist()["items"]] == symbols


def test_source_pins_are_restored_on_existing_rows_without_touching_manual_fields() -> None:
    # QAAA is rank 1 in the source and pinned there, but the local row is not pinned yet.
    wb._persist_watchlist(
        [
            {
                "symbol": "QAAA",
                "name": "用户本地名称",
                "group": "我的旧分组",
                "note": "手写备注",
                "pinned": False,
                "added_at": "2025-02-01T00:00:00+00:00",
            }
        ]
    )
    result = import_watchlist_from_payload(_source_payload())
    item = next(row for row in get_watchlist()["items"] if row["symbol"] == "QAAA")

    assert item["pinned"] is True
    assert result["watchlist"]["pinned_order"] == ["QAAA", "QBBB"]
    # Only the pin is restored from the user's own source; hand-written fields stay intact.
    assert item["name"] == "用户本地名称"
    assert item["group"] == "我的旧分组"
    assert item["note"] == "手写备注"
    assert item["added_at"].startswith("2025-02-01")


def test_import_transaction_failure_rolls_back_watchlist_groups_and_logs_failed_run(monkeypatch) -> None:
    _seed_old_state()
    before_items = get_watchlist()["items"]
    before_groups = list_watchlist_groups()["groups"]

    original_commit = OrmSession.commit
    commit_calls = {"count": 0}

    def flaky_commit(self, *args, **kwargs):  # type: ignore[no-untyped-def]
        commit_calls["count"] += 1
        if commit_calls["count"] == 1:
            raise RuntimeError("simulated import transaction failure")
        return original_commit(self, *args, **kwargs)

    monkeypatch.setattr(OrmSession, "commit", flaky_commit)
    try:
        with pytest.raises(WatchlistImportError) as excinfo:
            import_watchlist_from_payload(_source_payload())
        assert excinfo.value.code == "IMPORT_TRANSACTION_FAILED"
    finally:
        monkeypatch.undo()

    assert commit_calls["count"] >= 2  # data transaction rolled back, FAILED audit row committed separately
    assert get_watchlist()["items"] == before_items
    assert list_watchlist_groups()["groups"] == before_groups

    runs = list_watchlist_import_runs()
    assert runs["count"] == 1
    failed = runs["runs"][0]
    assert failed["status"] == "FAILED"
    assert failed["applied"] is False
    assert "simulated import transaction failure" in failed["error"]["message"]
    detail = get_watchlist_import_run(str(failed["run_id"]))["record"]
    assert detail["items"] == []
    assert detail["error"]["code"] == "IMPORT_TRANSACTION_FAILED"


def test_import_routes_preview_apply_and_query_runs() -> None:
    # New mutation routes are admin-only by default (absent from public read/compute allowlists).
    for path in IMPORT_ROUTES:
        assert path not in PUBLIC_READ_ROUTES
        assert path not in PUBLIC_COMPUTE_ROUTES

    _seed_old_state()

    preview_res = client.post("/api/workbench/watchlist/import/preview", json=_source_payload())
    assert preview_res.status_code == 200
    preview_body = preview_res.json()
    assert preview_body["dry_run"] is True
    assert preview_body["counts"]["total"] == 8
    assert preview_body["will_add"] == 5

    apply_res = client.post("/api/workbench/watchlist/import", json=_source_payload(), params={"batch_size": 3})
    assert apply_res.status_code == 200
    apply_body = apply_res.json()
    assert apply_body["status"] == "APPLIED"
    assert apply_body["will_add"] == 5
    assert apply_body["watchlist"]["resulting_count"] == 7
    assert apply_body["source_sha256"] == hashlib.sha256(apply_res.request.content).hexdigest()
    assert len(apply_body["batches"]) == 3

    runs_res = client.get("/api/workbench/watchlist/import/runs")
    assert runs_res.status_code == 200
    assert runs_res.json()["count"] == 1
    run_id = apply_body["run_id"]
    assert runs_res.json()["runs"][0]["run_id"] == run_id

    detail_res = client.get(f"/api/workbench/watchlist/import/runs/{run_id}")
    assert detail_res.status_code == 200
    assert len(detail_res.json()["record"]["items"]) == 8

    missing_res = client.get("/api/workbench/watchlist/import/runs/unknown-run-id")
    assert missing_res.status_code == 404
    assert missing_res.json()["detail"]["code"] == "IMPORT_RUN_NOT_FOUND"

    again = client.post("/api/workbench/watchlist/import", json=_source_payload())
    assert again.status_code == 200
    assert again.json()["status"] == "NOOP"
    assert again.json()["will_add"] == 0
    assert again.json()["watchlist"]["resulting_count"] == 7


def test_import_rejects_source_count_mismatch_and_watchlist_limit() -> None:
    _seed_old_state()
    mismatched = _source_payload()
    mismatched["metadata"]["unique_source_items"] = 999
    with pytest.raises(WatchlistImportError) as excinfo:
        import_watchlist_from_payload(mismatched)
    assert excinfo.value.code == "IMPORT_SOURCE_COUNT_MISMATCH"
    assert get_watchlist()["count"] == 2
    assert list_watchlist_import_runs()["count"] == 0

    # A payload that would exceed MAX_WATCHLIST_ITEMS must abort instead of silently truncating.
    oversized = _source_payload()
    filler = [
        {
            "source_rank": 100 + index,
            "source_code": f"QF{index:03d}",
            "source_name": f"Filler {index}",
            "source_market": "US",
            "canonical_candidate": f"QF{index:03d}",
            "instrument_type_hint": "unknown_equity_or_fund",
            "mapping_status": "pending_provider_validation",
            "coverage_exact_candidate": {"history": False, "quotes": True, "seed": False, "watchlist": False},
        }
        for index in range(1000)
    ]
    oversized["items"] = [*oversized["items"], *filler]
    oversized["metadata"]["unique_source_items"] = len(oversized["items"])
    with pytest.raises(WatchlistImportError) as excinfo:
        import_watchlist_from_payload(oversized)
    assert excinfo.value.code == "IMPORT_WATCHLIST_LIMIT"
    assert get_watchlist()["count"] == 2
    assert list_watchlist_import_runs()["count"] == 1  # failed attempt is audited, not hidden
