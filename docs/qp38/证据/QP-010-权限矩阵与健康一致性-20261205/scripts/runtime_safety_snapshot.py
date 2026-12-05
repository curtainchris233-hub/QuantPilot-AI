#!/usr/bin/env python3
"""Capture non-secret paper/live execution safety counts from an isolated runtime."""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


TABLES = (
    "broker_accounts",
    "execution_orders",
    "execution_fills",
    "simulated_orders",
    "risk_policies",
    "background_job_runs",
)


def _rows(db: sqlite3.Connection, sql: str) -> list[dict[str, Any]]:
    cur = db.execute(sql)
    return [dict(row) for row in cur.fetchall()]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    parser.add_argument("--health-json", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--runtime-mode", required=True)
    args = parser.parse_args()

    db_path = Path(args.db)
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        counts = {
            table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in TABLES
        }
        broker_accounts = _rows(
            db,
            """
            SELECT id, name, broker, environment, access_mode, status, is_default
            FROM broker_accounts
            ORDER BY id
            """,
        )
        risk_policies = _rows(
            db,
            """
            SELECT id, execution_mode, kill_switch_active, live_unlocked_at
            FROM risk_policies
            ORDER BY id
            """,
        )
    finally:
        db.close()

    health = json.loads(Path(args.health_json).read_text(encoding="utf-8"))
    broker_health = (health.get("subsystems_v2") or {}).get("broker_execution") or {}
    capabilities = (broker_health.get("details") or {}).get("capabilities") or {}
    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "runtime_mode": args.runtime_mode,
        "database": str(db_path),
        "table_counts": counts,
        "broker_accounts": broker_accounts,
        "live_broker_account_count": sum(
            1
            for row in broker_accounts
            if str(row.get("environment") or "").upper() == "LIVE"
        ),
        "risk_policies": risk_policies,
        "all_risk_policies_read_only_paper": all(
            str(row.get("execution_mode") or "").upper() == "READ_ONLY_PAPER"
            for row in risk_policies
        ),
        "health": {
            "status": health.get("status"),
            "database_connected": health.get("database_connected"),
            "execution_mode": (broker_health.get("details") or {}).get("execution_mode"),
            "kill_switch_active": (broker_health.get("details") or {}).get("kill_switch_active"),
            "live_channel_enabled": capabilities.get("live_channel_enabled"),
            "can_execute_live": capabilities.get("can_execute_live"),
            "can_submit_live_order": capabilities.get("can_submit_live_order"),
            "live_restriction_reason": capabilities.get("live_restriction_reason"),
        },
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
