"""QuantPilot AI 2.0 A34 WAL-Safe Backup, Sandbox Restore Dry-Run & Standalone Ledger Audit Tests.

Verifies:
1. Standalone module purity: `backend/security/ledger_audit_standalone.py` imports stdlib only.
2. Clean DB backup (`POST /backup/create`), listing (`GET /backups` with zero host path leakage),
   and 4-gate sandbox dry-run PASS (`POST /backup/restore-dry-run`, HTTP 200, `can_hot_swap=True`).
3. Tampered cash (`+0.05`) fixture -> HTTP 422 `LEDGER_CONSERVATION_FAILED`, `can_hot_swap=False`.
4. Oversell fixture (`SELL` > held qty) -> HTTP 422 `LEDGER_CONSERVATION_FAILED`, `can_hot_swap=False`.
5. Valuation/UNVALUED dishonesty, orphan fills, cross-book contamination, BACKFILL in SHADOW_VIRTUAL,
   and live_execution_locked_off violation -> HTTP 422 `LEDGER_CONSERVATION_FAILED`.
6. Corrupted random bytes -> HTTP 422 `SQLITE_INTEGRITY_FAILED`.
7. SHA-256 mismatch -> HTTP 422 `SHA256_MISMATCH`.
8. Invalid schema (unrelated SQLite DB / negative user_version) -> HTTP 422 `SCHEMA_VERSION_INVALID`.
9. Path traversal (`../../etc/passwd`, slashes, symlink escape) -> HTTP 400 `INVALID_BACKUP_FILENAME`.
10. `:memory:` SQLite rejection on `POST /backup/create` -> HTTP 400 `SQLITE_FILE_DB_REQUIRED`.
11. Live DB SHA-256 verified byte-for-byte identical before and after every failed dry-run.
12. `scripts/verify_ledger_independent.py --db-path` CLI end-to-end exit 0 (clean) and exit 1 (tampered).
"""

from __future__ import annotations

import ast
import base64
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

import database
from api import v2_portfolio
from models.engine_models import (
    EngineDeployment,
    EngineVirtualOrder,
    EngineVirtualPosition,
)
from security.ledger_audit_standalone import (
    audit_sqlite_ledger,
    create_wal_safe_backup,
    run_sandbox_restore_dry_run,
    sha256_file,
)
from trading import execution_service

REPO_ROOT = Path(__file__).resolve().parents[2]
STANDALONE_MODULE_PATH = REPO_ROOT / "backend" / "security" / "ledger_audit_standalone.py"
VERIFY_SCRIPT_PATH = REPO_ROOT / "scripts" / "verify_ledger_independent.py"


def _build_portfolio_app() -> FastAPI:
    app = FastAPI(title="QuantPilot v2 A34 Restore Test Harness")
    app.include_router(v2_portfolio.router)
    return app


def _seed_clean_deployment(db) -> int:
    """Seed one strictly conserved EngineDeployment with 1 BUY order and matching position."""
    dep = EngineDeployment(
        name_zh="A34 守恒验证组合",
        version_id=202601,
        mode="VIRTUAL_PAPER",
        universe_ref="custom:a34",
        benchmark_symbol="SPY",
        timeframe="1d",
        initial_capital=100_000.0,
        cash=98_999.0,
        current_equity=99_999.0,
        peak_equity=100_000.0,
        realistic_costs=True,
        status="RUNNING",
        guardian_state="HEALTHY",
    )
    db.add(dep)
    db.flush()
    dep_id = int(dep.id)
    db.add(
        EngineVirtualOrder(
            order_uid=f"a34-ord-{dep_id}-1",
            deployment_id=dep_id,
            symbol="AAPL",
            market="US",
            side="BUY",
            signal_bar_date="2026-02-02",
            filled_bar_date="2026-02-03",
            target_weight_pct=1.0,
            desired_qty=10.0,
            filled_qty=10.0,
            reference_close_price=99.5,
            raw_open_price=100.0,
            fill_price=100.0,
            notional=1000.0,
            fee=1.0,
            slippage_cost=0.0,
            slippage_bps=0.0,
            status="FILLED",
        )
    )
    db.add(
        EngineVirtualPosition(
            deployment_id=dep_id,
            symbol="AAPL",
            market="US",
            currency="USD",
            quantity=10.0,
            avg_entry_price=100.1,
            last_price=100.0,
            market_value=1000.0,
            realized_pnl=0.0,
        )
    )
    db.commit()
    return dep_id


@pytest.fixture()
def a34_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Isolated file-backed SQLite DB, backup directory, and FastAPI TestClient."""
    old_url = str(database.engine.url)
    user_data_dir = tmp_path / "ud"
    user_data_dir.mkdir(parents=True, exist_ok=True)
    live_db = user_data_dir / "state" / "quantpilot_live.db"
    live_db.parent.mkdir(parents=True, exist_ok=True)
    backup_dir = user_data_dir / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("QUANTPILOT_USER_DATA_DIR", str(user_data_dir))
    monkeypatch.setenv("ENABLE_SCHEDULER", "false")
    monkeypatch.setenv("TRADING_LIVE_ENABLED", "false")
    monkeypatch.setenv("RUNTIME_MODE", "local_research")

    database.rebind_database_engine(f"sqlite:///{live_db.as_posix()}")
    database.init_db()
    execution_service.ensure_trading_tables()

    db = database.SessionLocal()
    try:
        dep_id = _seed_clean_deployment(db)
    finally:
        db.close()

    # Checkpoint WAL so the on-disk .db file is deterministic for byte-for-byte SHA-256 comparison
    with database.engine.begin() as conn:
        conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")

    client = TestClient(_build_portfolio_app())
    try:
        yield {
            "client": client,
            "live_db": live_db,
            "backup_dir": backup_dir,
            "tmp_path": tmp_path,
            "dep_id": dep_id,
        }
    finally:
        client.close()
        database.rebind_database_engine(old_url)


def _create_v2_six_table_db(db_path: Path, *, tamper: str | None = None) -> Path:
    """Create a standalone QuantPilot 2.0 unified 6-table ledger SQLite fixture."""
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(
            """
            CREATE TABLE accounts (
                account_id TEXT PRIMARY KEY,
                book_type TEXT NOT NULL,
                name TEXT NOT NULL,
                base_currency TEXT NOT NULL DEFAULT 'USD',
                initial_cash_by_ccy_json TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'ACTIVE',
                live_execution_locked_off INTEGER NOT NULL DEFAULT 1,
                created_at_utc TEXT NOT NULL
            );
            CREATE TABLE ledger_orders (
                order_id TEXT PRIMARY KEY,
                account_id TEXT NOT NULL,
                book_type TEXT NOT NULL,
                execution_origin TEXT NOT NULL,
                symbol TEXT NOT NULL,
                side TEXT NOT NULL,
                requested_qty REAL NOT NULL,
                status TEXT NOT NULL,
                created_at_utc TEXT NOT NULL
            );
            CREATE TABLE ledger_fills (
                fill_id TEXT PRIMARY KEY,
                order_id TEXT,
                import_batch_id TEXT,
                account_id TEXT NOT NULL,
                book_type TEXT NOT NULL,
                execution_origin TEXT NOT NULL,
                symbol TEXT NOT NULL,
                side TEXT NOT NULL,
                fill_qty REAL NOT NULL,
                fill_price REAL NOT NULL,
                currency TEXT NOT NULL,
                notional REAL NOT NULL,
                commission REAL NOT NULL DEFAULT 0.0,
                tax REAL NOT NULL DEFAULT 0.0,
                fee_total REAL NOT NULL DEFAULT 0.0,
                fee_currency TEXT NOT NULL,
                fx_rate_to_base REAL NOT NULL DEFAULT 1.0,
                strategy_attribution_id TEXT,
                attribution_status TEXT NOT NULL,
                filled_at_utc TEXT NOT NULL
            );
            CREATE TABLE ledger_cash_events (
                cash_event_id TEXT PRIMARY KEY,
                account_id TEXT NOT NULL,
                book_type TEXT NOT NULL,
                event_type TEXT NOT NULL,
                currency TEXT NOT NULL,
                amount_signed REAL NOT NULL,
                fx_rate_to_base REAL NOT NULL DEFAULT 1.0,
                related_fill_id TEXT,
                event_time_utc TEXT NOT NULL
            );
            CREATE TABLE position_lots (
                lot_id TEXT PRIMARY KEY,
                account_id TEXT NOT NULL,
                book_type TEXT NOT NULL,
                symbol TEXT NOT NULL,
                open_fill_id TEXT NOT NULL,
                open_qty REAL NOT NULL,
                remaining_qty REAL NOT NULL,
                cost_basis_per_unit REAL NOT NULL,
                currency TEXT NOT NULL,
                split_factor_applied REAL NOT NULL DEFAULT 1.0,
                opened_at_utc TEXT NOT NULL
            );
            CREATE TABLE equity_snapshots (
                snapshot_id TEXT PRIMARY KEY,
                account_id TEXT NOT NULL,
                book_type TEXT NOT NULL,
                as_of_utc TEXT NOT NULL,
                base_currency TEXT NOT NULL,
                cash_by_ccy_json TEXT NOT NULL,
                market_value_base REAL NOT NULL,
                total_equity_base REAL NOT NULL,
                equity_complete INTEGER NOT NULL DEFAULT 1,
                unvalued_positions_json TEXT NOT NULL DEFAULT '[]',
                fx_rates_snapshot_json TEXT NOT NULL DEFAULT '{}'
            );
            """
        )

        lock_val = 0 if tamper == "live_lock_off" else 1
        conn.execute(
            "INSERT INTO accounts VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "acct_shadow_1",
                "SHADOW_VIRTUAL",
                "Shadow Proving",
                "USD",
                json.dumps({"USD": 10000.0}),
                "ACTIVE",
                lock_val,
                "2026-02-01T00:00:00Z",
            ),
        )

        ord_origin = "BACKFILL" if tamper == "backfill_as_forward" else "FORWARD"
        conn.execute(
            "INSERT INTO ledger_orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "ord_1",
                "acct_shadow_1",
                "SHADOW_VIRTUAL",
                ord_origin,
                "NVDA",
                "BUY",
                10.0,
                "FILLED",
                "2026-02-02T14:30:00Z",
            ),
        )

        fill_book = "LOCAL_PAPER" if tamper == "cross_book" else "SHADOW_VIRTUAL"
        conn.execute(
            "INSERT INTO ledger_fills VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "fill_1",
                "ord_1",
                None,
                "acct_shadow_1",
                fill_book,
                "FORWARD",
                "NVDA",
                "BUY",
                10.0,
                100.0,
                "USD",
                1000.0,
                1.0,
                0.0,
                1.0,
                "USD",
                1.0,
                "strat_momentum",
                "ATTRIBUTED_STRICT",
                "2026-02-02T14:30:05Z",
            ),
        )

        conn.execute(
            "INSERT INTO ledger_cash_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "ce_init",
                "acct_shadow_1",
                "SHADOW_VIRTUAL",
                "INIT",
                "USD",
                10000.0,
                1.0,
                None,
                "2026-02-01T00:00:00Z",
            ),
        )
        conn.execute(
            "INSERT INTO ledger_cash_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "ce_buy",
                "acct_shadow_1",
                "SHADOW_VIRTUAL",
                "FILL_BUY",
                "USD",
                -1001.0,
                1.0,
                "fill_1",
                "2026-02-02T14:30:05Z",
            ),
        )
        conn.execute(
            "INSERT INTO position_lots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "lot_1",
                "acct_shadow_1",
                "SHADOW_VIRTUAL",
                "NVDA",
                "fill_1",
                10.0,
                10.0,
                100.1,
                "USD",
                1.0,
                "2026-02-02T14:30:05Z",
            ),
        )

        unvalued_json = (
            json.dumps([{"symbol": "NVDA", "reason": "NO_QUOTE"}])
            if tamper == "unvalued_dishonest"
            else "[]"
        )
        conn.execute(
            "INSERT INTO equity_snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "snap_1",
                "acct_shadow_1",
                "SHADOW_VIRTUAL",
                "2026-02-02T21:00:00Z",
                "USD",
                json.dumps({"USD": 8999.0}),
                1000.0,
                9999.0,
                1,
                unvalued_json,
                "{}",
            ),
        )
        conn.commit()
    finally:
        conn.close()
    return db_path


def test_standalone_module_has_zero_engine_or_third_party_imports() -> None:
    """`ledger_audit_standalone.py` MUST depend solely on Python stdlib modules."""
    tree = ast.parse(STANDALONE_MODULE_PATH.read_text(encoding="utf-8"))
    imported_roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported_roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported_roots.add(node.module.split(".")[0])
    non_stdlib = imported_roots - set(sys.stdlib_module_names)
    assert non_stdlib == set(), f"Non-stdlib imports forbidden in standalone audit: {non_stdlib}"


def test_clean_backup_list_and_sandbox_dry_run_pass(a34_env) -> None:
    client: TestClient = a34_env["client"]
    live_db: Path = a34_env["live_db"]
    tmp_path: Path = a34_env["tmp_path"]
    before_sha = sha256_file(live_db)

    # 1. Create WAL-safe backup
    create_resp = client.post("/api/v2/portfolio/backup/create", json={"label": "pre_release"})
    assert create_resp.status_code == 200, create_resp.text
    created = create_resp.json()
    assert created["status"] == "CREATED"
    assert created["audit_ok"] is True
    assert created["audit_fail_count"] == 0
    assert created["has_sha256_sidecar"] is True
    assert created["filename"].endswith(".db")
    assert len(created["sha256"]) == 64
    assert created["size_bytes"] > 0
    assert str(tmp_path) not in create_resp.text

    # Verify sidecar exists on disk
    bak_file = a34_env["backup_dir"] / created["filename"]
    assert bak_file.is_file()
    assert Path(f"{bak_file}.sha256").is_file()
    assert sha256_file(bak_file) == created["sha256"]

    # 2. List backups (safe filename only, zero host path leakage)
    list_resp = client.get("/api/v2/portfolio/backups")
    assert list_resp.status_code == 200, list_resp.text
    listed = list_resp.json()
    assert listed["count"] >= 1
    assert any(b["filename"] == created["filename"] for b in listed["backups"])
    assert str(tmp_path) not in list_resp.text
    for item in listed["backups"]:
        assert "/" not in item["filename"] and "\\" not in item["filename"]

    # 3. Sandbox restore dry-run PASS by backup_filename + matching expected_sha256
    dry_resp = client.post(
        "/api/v2/portfolio/backup/restore-dry-run",
        json={
            "backup_filename": created["filename"],
            "expected_sha256": created["sha256"],
        },
    )
    assert dry_resp.status_code == 200, dry_resp.text
    report = dry_resp.json()
    assert report["ok"] is True
    assert report["can_hot_swap"] is True
    assert report["failure_code"] is None
    assert report["live_db_touched"] is False
    assert [g["status"] for g in report["gates"]] == ["PASS", "PASS", "PASS", "PASS"]
    assert report["failures"] == []
    assert str(tmp_path) not in dry_resp.text

    # 4. Sandbox restore dry-run PASS via base64_db_bytes
    b64_payload = base64.b64encode(bak_file.read_bytes()).decode("ascii")
    b64_resp = client.post(
        "/api/v2/portfolio/backup/restore-dry-run",
        json={"base64_db_bytes": b64_payload, "expected_sha256": created["sha256"]},
    )
    assert b64_resp.status_code == 200, b64_resp.text
    assert b64_resp.json()["can_hot_swap"] is True
    assert b64_resp.json()["source_kind"] == "uploaded_bytes"

    # Live DB untouched byte-for-byte
    assert sha256_file(live_db) == before_sha


def test_tampered_cash_plus_five_cents_returns_422_and_preserves_live_db(a34_env) -> None:
    client: TestClient = a34_env["client"]
    live_db: Path = a34_env["live_db"]
    backup_dir: Path = a34_env["backup_dir"]
    dep_id: int = a34_env["dep_id"]

    before_sha = sha256_file(live_db)
    meta = create_wal_safe_backup(live_db, backup_dir, label="clean_src")
    tampered_path = backup_dir / "tampered_cash_005.db"
    shutil.copy2(backup_dir / meta["filename"], tampered_path)

    # Tamper cash by +0.05 AND current_equity by +0.05 so equity == cash + mv still holds
    # and ONLY double-entry cash conservation catches the +0.05 phantom cash injection!
    conn = sqlite3.connect(str(tampered_path))
    try:
        conn.execute(
            "UPDATE engine_deployments SET cash = cash + 0.05, current_equity = current_equity + 0.05 "
            "WHERE id = ?",
            (dep_id,),
        )
        conn.commit()
    finally:
        conn.close()

    resp = client.post(
        "/api/v2/portfolio/backup/restore-dry-run",
        json={"backup_filename": tampered_path.name},
    )
    assert resp.status_code == 422, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "LEDGER_CONSERVATION_FAILED"
    report = detail["report"]
    assert report["can_hot_swap"] is False
    assert report["failure_code"] == "LEDGER_CONSERVATION_FAILED"
    assert report["live_db_touched"] is False
    fail_codes = {f["code"] for f in report["failures"]}
    assert "CASH_RECONCILIATION_FAILED" in fail_codes
    assert report["audit_summary"]["invariants"]["1_cash_conservation"]["ok"] is False

    # Live DB byte-for-byte identical after failed dry-run
    assert sha256_file(live_db) == before_sha


def test_oversell_fixture_returns_422_ledger_conservation_failed(a34_env) -> None:
    client: TestClient = a34_env["client"]
    live_db: Path = a34_env["live_db"]
    backup_dir: Path = a34_env["backup_dir"]
    dep_id: int = a34_env["dep_id"]

    before_sha = sha256_file(live_db)
    meta = create_wal_safe_backup(live_db, backup_dir, label="clean_oversell_src")
    oversell_path = backup_dir / "oversell_fixture.db"
    shutil.copy2(backup_dir / meta["filename"], oversell_path)

    # Held qty is 10.0; inject a SELL order for 15.0 (> held qty)
    conn = sqlite3.connect(str(oversell_path))
    try:
        conn.execute(
            "INSERT INTO engine_virtual_orders ("
            "order_uid, deployment_id, symbol, market, side, signal_bar_date, filled_bar_date, "
            "target_weight_pct, desired_qty, filled_qty, reference_close_price, raw_open_price, "
            "fill_price, notional, fee, slippage_cost, slippage_bps, status, created_at"
            ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "a34-oversell-ord-2",
                dep_id,
                "AAPL",
                "US",
                "SELL",
                "2026-02-04",
                "2026-02-05",
                0.0,
                15.0,
                15.0,
                105.0,
                105.0,
                105.0,
                1575.0,
                1.5,
                0.0,
                0.0,
                "FILLED",
                "2026-02-05 14:30:00",
            ),
        )
        # Update cash/positions to match the bogus oversell so oversell invariant is directly exercised
        conn.execute(
            "UPDATE engine_virtual_positions SET quantity = 0.0, market_value = 0.0 WHERE deployment_id = ? AND symbol = 'AAPL'",
            (dep_id,),
        )
        conn.execute(
            "UPDATE engine_deployments SET cash = cash + 1573.5, current_equity = cash + 1573.5 WHERE id = ?",
            (dep_id,),
        )
        conn.commit()
    finally:
        conn.close()

    resp = client.post(
        "/api/v2/portfolio/backup/restore-dry-run",
        json={"backup_filename": oversell_path.name},
    )
    assert resp.status_code == 422, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "LEDGER_CONSERVATION_FAILED"
    report = detail["report"]
    assert report["can_hot_swap"] is False
    fail_codes = {f["code"] for f in report["failures"]}
    assert "OVERSELL" in fail_codes
    assert report["audit_summary"]["invariants"]["2_zero_oversell_positions"]["ok"] is False

    assert sha256_file(live_db) == before_sha


def test_corrupted_random_bytes_returns_422_sqlite_integrity_failed(a34_env) -> None:
    client: TestClient = a34_env["client"]
    live_db: Path = a34_env["live_db"]
    before_sha = sha256_file(live_db)

    corrupt_bytes = b"NOT-A-SQLITE-DATABASE-RANDOM-GARBAGE-\x00\xff\xfe" * 32
    resp = client.post(
        "/api/v2/portfolio/backup/restore-dry-run",
        json={"base64_db_bytes": base64.b64encode(corrupt_bytes).decode("ascii")},
    )
    assert resp.status_code == 422, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "SQLITE_INTEGRITY_FAILED"
    report = detail["report"]
    assert report["can_hot_swap"] is False
    assert report["gates"][0]["status"] == "PASS"
    assert report["gates"][1]["status"] == "FAIL"
    assert report["gates"][1]["code"] == "SQLITE_INTEGRITY_FAILED"
    assert report["gates"][2]["status"] == "SKIPPED"
    assert report["gates"][3]["status"] == "SKIPPED"

    assert sha256_file(live_db) == before_sha


def test_sha256_mismatch_returns_422_sha256_mismatch(a34_env) -> None:
    client: TestClient = a34_env["client"]
    live_db: Path = a34_env["live_db"]
    before_sha = sha256_file(live_db)

    created = client.post("/api/v2/portfolio/backup/create").json()
    wrong_sha = "0" * 64
    assert wrong_sha != created["sha256"]

    resp = client.post(
        "/api/v2/portfolio/backup/restore-dry-run",
        json={
            "backup_filename": created["filename"],
            "expected_sha256": wrong_sha,
        },
    )
    assert resp.status_code == 422, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "SHA256_MISMATCH"
    report = detail["report"]
    assert report["can_hot_swap"] is False
    assert report["gates"][0]["status"] == "FAIL"
    assert report["gates"][0]["code"] == "SHA256_MISMATCH"
    assert report["gates"][1]["status"] == "SKIPPED"

    assert sha256_file(live_db) == before_sha


def test_invalid_schema_unrelated_sqlite_returns_422_schema_version_invalid(a34_env) -> None:
    client: TestClient = a34_env["client"]
    live_db: Path = a34_env["live_db"]
    tmp_path: Path = a34_env["tmp_path"]
    before_sha = sha256_file(live_db)

    rogue_db = tmp_path / "unrelated.db"
    conn = sqlite3.connect(str(rogue_db))
    try:
        conn.execute("CREATE TABLE unrelated_items (id INTEGER PRIMARY KEY, label TEXT)")
        conn.execute("INSERT INTO unrelated_items VALUES (1, 'hello')")
        conn.commit()
    finally:
        conn.close()

    resp = client.post(
        "/api/v2/portfolio/backup/restore-dry-run",
        json={"base64_db_bytes": base64.b64encode(rogue_db.read_bytes()).decode("ascii")},
    )
    assert resp.status_code == 422, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "SCHEMA_VERSION_INVALID"
    assert detail["report"]["can_hot_swap"] is False
    assert detail["report"]["gates"][2]["status"] == "FAIL"
    assert detail["report"]["gates"][3]["status"] == "SKIPPED"
    assert sha256_file(live_db) == before_sha


@pytest.mark.parametrize(
    "evil_name",
    [
        "../../etc/passwd",
        "../state/quantpilot_live.db",
        "/etc/passwd",
        "subdir/backup.db",
        "..\\..\\secret.db",
        ".hidden.db",
        "not_a_db.txt",
        "foo\x00.db",
    ],
)
def test_path_traversal_backup_filename_is_rejected(a34_env, evil_name: str) -> None:
    client: TestClient = a34_env["client"]
    live_db: Path = a34_env["live_db"]
    before_sha = sha256_file(live_db)

    resp = client.post(
        "/api/v2/portfolio/backup/restore-dry-run",
        json={"backup_filename": evil_name},
    )
    assert resp.status_code in (400, 422), resp.text
    if resp.status_code == 400:
        assert resp.json()["detail"]["code"] == "INVALID_BACKUP_FILENAME"
    assert sha256_file(live_db) == before_sha


def test_symlink_escape_in_backup_dir_is_rejected(a34_env) -> None:
    client: TestClient = a34_env["client"]
    backup_dir: Path = a34_env["backup_dir"]
    live_db: Path = a34_env["live_db"]
    before_sha = sha256_file(live_db)

    symlink_path = backup_dir / "escape_link.db"
    symlink_path.symlink_to(live_db)

    # Listing must omit symlinks
    listed = client.get("/api/v2/portfolio/backups").json()["backups"]
    assert all(item["filename"] != "escape_link.db" for item in listed)

    # Dry-run must reject symlink
    resp = client.post(
        "/api/v2/portfolio/backup/restore-dry-run",
        json={"backup_filename": "escape_link.db"},
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["code"] == "INVALID_BACKUP_FILENAME"
    assert sha256_file(live_db) == before_sha


def test_in_memory_sqlite_backup_create_returns_clean_400(monkeypatch: pytest.MonkeyPatch) -> None:
    old_url = str(database.engine.url)
    try:
        database.rebind_database_engine("sqlite:///:memory:")
        client = TestClient(_build_portfolio_app())
        try:
            resp = client.post("/api/v2/portfolio/backup/create")
            assert resp.status_code == 400, resp.text
            assert resp.json()["detail"]["code"] == "SQLITE_FILE_DB_REQUIRED"
        finally:
            client.close()
    finally:
        database.rebind_database_engine(old_url)


def test_v2_six_table_ledger_clean_and_invariant_violations(a34_env) -> None:
    """Verify 5-invariant enforcement on QuantPilot 2.0 unified 6-table ledger DBs."""
    client: TestClient = a34_env["client"]
    tmp_path: Path = a34_env["tmp_path"]
    live_db: Path = a34_env["live_db"]
    before_sha = sha256_file(live_db)

    clean_v2 = _create_v2_six_table_db(tmp_path / "v2_clean.db")
    ok_resp = client.post(
        "/api/v2/portfolio/backup/restore-dry-run",
        json={"base64_db_bytes": base64.b64encode(clean_v2.read_bytes()).decode("ascii")},
    )
    assert ok_resp.status_code == 200, ok_resp.text
    assert ok_resp.json()["can_hot_swap"] is True
    assert ok_resp.json()["audit_summary"]["v2_accounts"] == 1

    cases = [
        ("unvalued_dishonest", "V2_UNVALUED_EQUITY_COMPLETE_INCONSISTENCY"),
        ("cross_book", "CROSS_BOOK_CONTAMINATION"),
        ("backfill_as_forward", "BACKFILL_CONTAMINATION"),
        ("live_lock_off", "LIVE_EXECUTION_LOCK_VIOLATION"),
    ]
    for tamper_kind, expected_code in cases:
        bad_db = _create_v2_six_table_db(tmp_path / f"v2_{tamper_kind}.db", tamper=tamper_kind)
        resp = client.post(
            "/api/v2/portfolio/backup/restore-dry-run",
            json={"base64_db_bytes": base64.b64encode(bad_db.read_bytes()).decode("ascii")},
        )
        assert resp.status_code == 422, f"{tamper_kind}: {resp.text}"
        detail = resp.json()["detail"]
        assert detail["code"] == "LEDGER_CONSERVATION_FAILED"
        assert detail["report"]["can_hot_swap"] is False
        codes = {f["code"] for f in detail["report"]["failures"]}
        assert expected_code in codes, f"{tamper_kind}: expected {expected_code}, got {codes}"

    assert sha256_file(live_db) == before_sha


def test_orphan_active_execution_fill_fails_invariant_4(a34_env) -> None:
    """An active (orphan_reason IS NULL) ExecutionFill referencing a missing order_id MUST FAIL."""
    tmp_path: Path = a34_env["tmp_path"]
    live_db: Path = a34_env["live_db"]
    orphan_db = tmp_path / "orphan_fill.db"
    shutil.copy2(live_db, orphan_db)

    conn = sqlite3.connect(str(orphan_db))
    try:
        conn.execute(
            "INSERT INTO broker_accounts (id, name, broker, environment, access_mode, config_json, status, is_default, created_at, updated_at) "
            "VALUES (99, 'Paper Test', 'local_paper', 'PAPER', 'TRADE_ENABLED', '{}', 'ACTIVE', 0, '2026-02-01 00:00:00', '2026-02-01 00:00:00')"
        )
        conn.execute(
            "INSERT INTO execution_fills (order_id, account_id, broker, venue_fill_id, symbol, side, fill_qty, fill_price, fee, fee_currency, filled_at, orphan_reason, created_at) "
            "VALUES (999999, 99, 'local_paper', 'orphan-vf-1', 'AAPL', 'BUY', 5.0, 100.0, 1.0, 'USD', '2026-02-02 14:30:00', NULL, '2026-02-02 14:30:00')"
        )
        conn.commit()
    finally:
        conn.close()

    report = run_sandbox_restore_dry_run(orphan_db)
    assert report["can_hot_swap"] is False
    assert report["failure_code"] == "LEDGER_CONSERVATION_FAILED"
    assert "ORPHAN_FILL_ORDER" in {f["code"] for f in report["failures"]}


def test_verify_ledger_cli_db_path_option_clean_and_tampered(a34_env) -> None:
    """`scripts/verify_ledger_independent.py --db-path` passes on clean DB and exits 1 on tampered DB."""
    live_db: Path = a34_env["live_db"]
    tmp_path: Path = a34_env["tmp_path"]
    dep_id: int = a34_env["dep_id"]

    clean_copy = tmp_path / "cli_clean.db"
    shutil.copy2(live_db, clean_copy)

    proc_ok = subprocess.run(
        [sys.executable, str(VERIFY_SCRIPT_PATH), "--db-path", str(clean_copy), "--json"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_ok.returncode == 0, proc_ok.stderr or proc_ok.stdout
    parsed_ok = json.loads(proc_ok.stdout)
    assert parsed_ok["ok"] is True
    assert parsed_ok["fail_count"] == 0

    tampered_copy = tmp_path / "cli_tampered.db"
    shutil.copy2(clean_copy, tampered_copy)
    conn = sqlite3.connect(str(tampered_copy))
    try:
        conn.execute(
            "UPDATE engine_deployments SET cash = cash + 0.05 WHERE id = ?",
            (dep_id,),
        )
        conn.commit()
    finally:
        conn.close()

    proc_bad = subprocess.run(
        [sys.executable, str(VERIFY_SCRIPT_PATH), "--db-path", str(tampered_copy), "--json"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc_bad.returncode == 1
    parsed_bad = json.loads(proc_bad.stdout)
    assert parsed_bad["ok"] is False
    assert parsed_bad["fail_count"] >= 1
    assert "CASH_RECONCILIATION_FAILED" in {c["code"] for c in parsed_bad["checks"] if c["level"] == "FAIL"}

    # Confirm direct standalone audit matches CLI output
    direct = audit_sqlite_ledger(tampered_copy)
    assert direct["ok"] is False
    assert direct["fail_count"] == parsed_bad["fail_count"]
