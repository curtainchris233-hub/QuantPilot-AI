#!/usr/bin/env python3
"""One-off idempotent deduplication script for live shadow fleet dirty data (DATA-01).

Usage:
  # Preview duplicates without modifying DB:
  backend/.venv/bin/python scripts/dedupe_shadow_fleet.py --dry-run

  # Archive duplicate default shadow versions/deployments and enforce partial unique indexes:
  backend/.venv/bin/python scripts/dedupe_shadow_fleet.py --apply
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

import database  # noqa: E402
from engine.autopilot import dedupe_default_shadow_fleet  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Deduplicate duplicate unarchived shadow strategy versions & deployments (DATA-01)."
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Archive duplicate rows and create partial unique indexes (default is dry-run).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview duplicate IDs without modifying the database.",
    )
    args = parser.parse_args()
    dry_run = not args.apply or args.dry_run

    report = dedupe_default_shadow_fleet(dry_run=dry_run)
    if not dry_run:
        database._ensure_engine_partial_unique_indexes(database.engine)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
