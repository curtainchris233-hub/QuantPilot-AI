"""QP-028: storage probe is exact, read-only, measurable, and actionable."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "storage_probe.py"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fixture_db(path: Path) -> None:
    conn = sqlite3.connect(path)
    try:
        conn.executescript(
            """
            CREATE TABLE historical_bars (
                id INTEGER PRIMARY KEY,
                symbol TEXT NOT NULL,
                date TEXT NOT NULL,
                close REAL NOT NULL
            );
            CREATE INDEX ix_historical_bars_symbol ON historical_bars(symbol);
            CREATE TABLE engine_deployments (id INTEGER PRIMARY KEY);
            CREATE TABLE engine_virtual_valuations (
                id INTEGER PRIMARY KEY,
                deployment_id INTEGER NOT NULL,
                bar_date TEXT NOT NULL,
                equity REAL NOT NULL
            );
            CREATE INDEX ix_engine_virtual_valuations_deployment_id
                ON engine_virtual_valuations(deployment_id);
            CREATE TABLE engine_virtual_orders (
                id INTEGER PRIMARY KEY,
                deployment_id INTEGER NOT NULL
            );
            CREATE TABLE engine_formal_signals (
                id INTEGER PRIMARY KEY,
                deployment_id INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE INDEX ix_engine_formal_signals_created_at ON engine_formal_signals(created_at);
            CREATE TABLE notification_deliveries (
                id INTEGER PRIMARY KEY,
                status TEXT NOT NULL
            );
            CREATE INDEX ix_notification_deliveries_status ON notification_deliveries(status);
            CREATE TABLE daily_briefs (id INTEGER PRIMARY KEY);
            CREATE TABLE daily_report_deliveries (
                id INTEGER PRIMARY KEY,
                brief_id INTEGER,
                report_date TEXT NOT NULL
            );
            CREATE INDEX ix_daily_report_deliveries_report_date
                ON daily_report_deliveries(report_date);
            INSERT INTO engine_deployments(id) VALUES (1);
            """
        )
        conn.executemany(
            "INSERT INTO historical_bars(symbol, date, close) VALUES (?, ?, ?)",
            [
                ("NVDA", f"2025-{idx // 28 + 1:02d}-{idx % 28 + 1:02d}", 100.0 + idx / 100.0)
                for idx in range(3000)
            ],
        )
        conn.executemany(
            "INSERT INTO engine_virtual_valuations(deployment_id, bar_date, equity) VALUES (1, ?, ?)",
            [(f"2026-01-{idx:02d}", 100000.0 + idx) for idx in range(1, 21)],
        )
        conn.executemany(
            "INSERT INTO notification_deliveries(status) VALUES (?)",
            [("SENT",), ("SENT",), ("FAILED",)],
        )
        conn.executemany(
            "INSERT INTO daily_briefs(id) VALUES (?)",
            [(1,), (2,)],
        )
        conn.executemany(
            "INSERT INTO daily_report_deliveries(brief_id, report_date) VALUES (?, ?)",
            [(1, "2026-01-01"), (2, "2026-01-02")],
        )
        conn.commit()
    finally:
        conn.close()


def _run_probe(tmp_path: Path, *extra: str) -> tuple[dict, str]:
    db = tmp_path / "probe.db"
    if not db.exists():
        _fixture_db(db)
    output_json = tmp_path / "result.json"
    output_md = tmp_path / "result.md"
    completed = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--db",
            str(db),
            "--output-json",
            str(output_json),
            "--output-md",
            str(output_md),
            "--iterations",
            "5",
            "--capacity-warn-gib",
            "0.000001",
            "--capacity-critical-gib",
            "0.000002",
            *extra,
        ],
        cwd=str(ROOT),
        text=True,
        capture_output=True,
        timeout=60,
    )
    assert completed.returncode == 0, completed.stderr
    return json.loads(output_json.read_text(encoding="utf-8")), _sha256(db)


def test_storage_probe_exact_counts_latency_index_and_read_only(tmp_path: Path):
    result, _ = _run_probe(tmp_path)
    db = tmp_path / "probe.db"
    before = _sha256(db)
    result, after = _run_probe(tmp_path)
    assert before == after
    assert result["database"]["query_only"] is True
    assert result["integrity"]["unchanged_during_probe"] is True
    assert result["safety"] == {
        "read_only_uri": True,
        "query_only": True,
        "migration_performed": False,
        "deleted_rows": 0,
        "downsampling_used": False,
    }
    counts = {row["name"]: row["row_count"] for row in result["tables"]}
    assert counts["historical_bars"] == 3000
    assert counts["engine_virtual_valuations"] == 20
    assert counts["notification_deliveries"] == 3
    assert counts["daily_report_deliveries"] == 2
    assert result["table_count"] == len(counts)
    assert result["query_probes"]
    for probe in result["query_probes"]:
        assert probe["indexed"]["p95_ms"] >= probe["indexed"]["p50_ms"] >= 0
        assert probe["unindexed"]["p95_ms"] >= probe["unindexed"]["p50_ms"] >= 0
    historical = next(item for item in result["query_probes"] if item["name"] == "historical_bars_symbol_date")
    assert historical["index_used"] is True
    assert historical["unindexed_used_table_scan"] is True
    assert historical["index_effect_status"] in {"CONFIRMED", "PLAN_CONFIRMED_TIMING_NOISY"}
    assert all(check["status"] != "FAIL" for check in result["ledger_checks"])


def test_storage_probe_capacity_warning_and_zero_growth_baseline(tmp_path: Path):
    db = tmp_path / "probe.db"
    _fixture_db(db)
    first, _ = _run_probe(tmp_path)
    assert first["capacity"]["status"] == "CRITICAL"
    assert "冻结大导入" in first["capacity"]["action_zh"]

    second, _ = _run_probe(tmp_path, "--compare-json", str(tmp_path / "result.json"))
    assert second["growth_vs_baseline"] is not None
    assert second["growth_vs_baseline"]["size_delta_bytes"] == 0
    assert second["growth_vs_baseline"]["table_row_deltas"] == {}
