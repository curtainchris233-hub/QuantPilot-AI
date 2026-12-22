#!/usr/bin/env python3
"""
SQLite WAL pre-migration backup, fault-injected rollback, and checksum-verified restore drill (A34 / F04 / F23).

Usage:
    python3 scripts/verify_migration_backup.py --work-dir /tmp/qp_migration_drill
"""

from __future__ import annotations

import argparse
from contextlib import closing
import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def run_migration_backup_drill(work_dir: Path) -> dict:
    work_dir = work_dir.resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    db_path = work_dir / "quantpilot_drill.db"
    backup_dir = work_dir / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)

    # Point backend engine to isolated drill SQLite DB
    os.environ["DATABASE_URL"] = f"sqlite:///{db_path.as_posix()}"
    import database

    eng = database.rebind_database_engine(f"sqlite:///{db_path.as_posix()}")
    database.init_db()

    # Seed durable business rows and leave uncheckpointed WAL frames
    with closing(sqlite3.connect(str(db_path), timeout=30.0)) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS drill_ledger (id INTEGER PRIMARY KEY, label TEXT NOT NULL, amount REAL NOT NULL)"
        )
        conn.execute("DELETE FROM drill_ledger")
        conn.executemany(
            "INSERT INTO drill_ledger (id, label, amount) VALUES (?, ?, ?)",
            [
                (1, "pre_migration_watchlist_NVDA", 100.25),
                (2, "pre_migration_scorecard_600519.SH", 1500.50),
                (3, "pre_migration_job_BTC-USDT", 98000.123456),
            ],
        )
        conn.commit()

        # Back up while the writer is still open, then close it before Windows replaces the DB.
        backup_path = Path(database.backup_sqlite_before_migration(db_path, backup_dir=backup_dir))
    sha_sidecar = Path(f"{backup_path}.sha256")
    if not backup_path.is_file() or not sha_sidecar.is_file():
        raise RuntimeError(f"Expected backup and .sha256 sidecar at {backup_path}")
    backup_sha = _sha256_file(backup_path)

    # 2. Simulate an interrupted / failing DDL migration after corrupting a row
    def _failing_migration(target_engine) -> None:
        with target_engine.begin() as conn:
            conn.exec_driver_sql("DELETE FROM drill_ledger WHERE id = 2")
        raise RuntimeError("Simulated mid-migration DDL failure")

    rolled_back = False
    try:
        database.run_sqlite_migration_with_backup(
            target_engine=eng,
            migration_fn=_failing_migration,
            backup_dir=backup_dir,
        )
    except RuntimeError:
        rolled_back = True

    if not rolled_back:
        raise RuntimeError("Expected failing migration to raise after automatic backup restore")

    # 3. Verify all pre-migration rows are intact and PRAGMA integrity_check == ok
    with closing(sqlite3.connect(str(db_path), timeout=30.0)) as conn:
        integrity = conn.execute("PRAGMA integrity_check").fetchone()
        rows = conn.execute("SELECT id, label, amount FROM drill_ledger ORDER BY id").fetchall()

    if not integrity or str(integrity[0]).lower() != "ok":
        raise RuntimeError(f"Restored DB failed PRAGMA integrity_check: {integrity}")
    if len(rows) != 3 or rows[1][1] != "pre_migration_scorecard_600519.SH":
        raise RuntimeError(f"Restored DB rows did not match pre-migration snapshot: {rows}")

    # 4. Also verify explicit restore_sqlite_backup rejects tampered backup checksums
    tampered_copy = backup_dir / "tampered_backup.db"
    tampered_copy.write_bytes(backup_path.read_bytes() + b"\x00corrupt")
    Path(f"{tampered_copy}.sha256").write_text(f"{backup_sha}  {tampered_copy.name}\n", encoding="utf-8")
    tamper_rejected = False
    try:
        database.restore_sqlite_backup(tampered_copy, db_path, require_checksum=True)
    except ValueError:
        tamper_rejected = True
    if not tamper_rejected:
        raise RuntimeError("restore_sqlite_backup failed to reject checksum-mismatched backup")

    return {
        "status": "PASSED",
        "work_dir": str(work_dir),
        "db_path": str(db_path),
        "backup_path": str(backup_path),
        "backup_sha256": backup_sha,
        "restored_row_count": len(rows),
        "integrity_check": "ok",
        "tamper_rejected": tamper_rejected,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run SQLite WAL pre-migration backup, failure rollback, and checksum restore drill."
    )
    parser.add_argument(
        "--work-dir",
        required=True,
        help="Isolated directory in which to create drill DB and backups",
    )
    args = parser.parse_args(argv)
    result = run_migration_backup_drill(Path(args.work_dir))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
