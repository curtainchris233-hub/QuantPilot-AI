#!/usr/bin/env python3
"""Remove test/fixture market data that leaked into the LOCAL development store.

The audit found two classes of junk in the local (git-ignored) data directory:

1. `historical_bars` rows written by tests with a `source` such as `test_4h`
   (fake NVDA OHLC 101/103/100/102 on 2026-12-01).
2. A parquet snapshot labelled `interval=1mo` that actually holds four daily bars
   of NVDA at prices that never existed (95.8–97.6 vs the real 156.4–138.8).

Tests now run against an isolated copy of the database (backend/tests/conftest.py),
so this script is a one-off cleanup for machines that already have the junk.

Safety:
- dry-run by default; nothing is deleted without `--apply`
- only rows whose `source` starts with test/fixture/pytest are considered
- only snapshots whose file name contains a test marker OR whose 1mo file has fewer
  bars than physically possible are reported; deletion requires `--apply` and a match
- the repo's git-ignored files are never touched outside backend/data

Usage:
    python3 scripts/clean_local_test_artifacts.py           # report
    python3 scripts/clean_local_test_artifacts.py --apply   # delete
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "backend" / "data"
DB_PATH = DATA_DIR / "quantpilot.db"
PARQUET_DIR = DATA_DIR / "r2_local" / "market_parquet"

TEST_SOURCE_SQL = "source LIKE 'test%' OR source LIKE 'fixture%' OR source LIKE 'pytest%'"


def find_test_rows(db_path: Path) -> list[tuple]:
    if not db_path.exists():
        return []
    con = sqlite3.connect(db_path)
    try:
        cur = con.cursor()
        try:
            rows = cur.execute(
                f"SELECT symbol, date, interval, source FROM historical_bars WHERE {TEST_SOURCE_SQL}"
            ).fetchall()
        except sqlite3.OperationalError:
            return []
        return rows
    finally:
        con.close()


def delete_test_rows(db_path: Path) -> int:
    con = sqlite3.connect(db_path)
    try:
        cur = con.cursor()
        cur.execute(f"DELETE FROM historical_bars WHERE {TEST_SOURCE_SQL}")
        con.commit()
        return cur.rowcount
    finally:
        con.close()


def suspicion_reason(path: Path) -> str | None:
    name = path.name.lower()
    for marker in ("test", "fixture", "pytest"):
        if marker in name:
            return f"文件名包含 {marker}"
    if "interval=1mo" in str(path) or "__1mo__" in name:
        try:
            import pandas as pd  # noqa: F401  (optional dependency check)
        except Exception:
            return None
        try:
            import polars as pl

            frame = pl.read_parquet(path)
        except Exception:
            return None
        if frame.height < 12:
            return f"标称 1mo 但只有 {frame.height} 行，不可能是月线"
    return None


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="actually delete (default: report only)")
    args = parser.parse_args()

    rows = find_test_rows(DB_PATH)
    print(f"[db] {DB_PATH}: {len(rows)} test-source row(s)")
    for row in rows[:20]:
        print("     ", row)

    suspects: list[tuple[Path, str]] = []
    if PARQUET_DIR.exists():
        for path in sorted(PARQUET_DIR.rglob("*.parquet")):
            reason = suspicion_reason(path)
            if reason:
                suspects.append((path, reason))
    print(f"[parquet] {len(suspects)} suspicious snapshot(s)")
    for path, reason in suspects[:20]:
        print(f"      {path.relative_to(REPO_ROOT)}  ({reason})")

    if not args.apply:
        if rows or suspects:
            print("\nDry run only. Re-run with --apply to delete the items above.")
        return 0

    deleted_rows = delete_test_rows(DB_PATH) if rows else 0
    for path, _reason in suspects:
        path.unlink(missing_ok=True)
    print(f"\nDeleted {deleted_rows} DB row(s) and {len(suspects)} parquet file(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
