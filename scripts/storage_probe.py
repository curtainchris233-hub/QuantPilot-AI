#!/usr/bin/env python3
"""Read-only SQLite storage and query-latency probe.

The probe never opens a read-write connection, never runs ANALYZE/VACUUM, and
never copies or samples data.  It records exact table counts (no downsampling),
index usage, representative P50/P95 latency, ledger link checks, and a
configurable capacity state so a database migration is evidence-driven.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sqlite3
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import quote

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB = REPO_ROOT / "backend" / "data" / "quantpilot.db"


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _file_fingerprint(path: Path) -> Dict[str, Any]:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    stat = path.stat()
    return {
        "size_bytes": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "sha256": digest.hexdigest(),
    }


def _open_readonly(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(f"SQLite database not found: {path}")
    uri = f"file:{quote(str(path.resolve()))}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10.0)
    conn.execute("PRAGMA query_only=ON")
    conn.execute("PRAGMA busy_timeout=10000")
    conn.execute("PRAGMA temp_store=MEMORY")
    return conn


def _quote_ident(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _pctl(values: Sequence[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(float(v) for v in values)
    pos = (len(ordered) - 1) * q
    base = int(math.floor(pos))
    rest = pos - base
    nxt = ordered[min(base + 1, len(ordered) - 1)]
    return ordered[base] + rest * (nxt - ordered[base])


def _plan(conn: sqlite3.Connection, sql: str, params: Sequence[Any]) -> List[str]:
    rows = conn.execute(f"EXPLAIN QUERY PLAN {sql}", tuple(params)).fetchall()
    return [str(row[-1]) for row in rows]


def _measure(
    conn: sqlite3.Connection,
    sql: str,
    params: Sequence[Any],
    iterations: int,
) -> Dict[str, Any]:
    for _ in range(min(3, iterations)):
        conn.execute(sql, tuple(params)).fetchall()
    samples_ms: List[float] = []
    for _ in range(iterations):
        started = time.perf_counter_ns()
        conn.execute(sql, tuple(params)).fetchall()
        samples_ms.append((time.perf_counter_ns() - started) / 1_000_000.0)
    return {
        "iterations": iterations,
        "p50_ms": round(_pctl(samples_ms, 0.50), 3),
        "p95_ms": round(_pctl(samples_ms, 0.95), 3),
        "min_ms": round(min(samples_ms), 3),
        "max_ms": round(max(samples_ms), 3),
    }


def _table_names(conn: sqlite3.Connection) -> List[str]:
    rows = conn.execute(
        "SELECT name FROM sqlite_master "
        "WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
    ).fetchall()
    return [str(row[0]) for row in rows]


def _index_rows(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT name, tbl_name, sql FROM sqlite_master "
        "WHERE type='index' AND name NOT LIKE 'sqlite_%' ORDER BY tbl_name, name"
    ).fetchall()
    out: List[Dict[str, Any]] = []
    for name, table, sql in rows:
        cols = [str(row[2]) for row in conn.execute(f"PRAGMA index_info({_quote_ident(str(name))})")]
        out.append(
            {
                "name": str(name),
                "table": str(table),
                "columns": cols,
                "unique": "UNIQUE" in str(sql or "").upper(),
            }
        )
    return out


def _probe_specs(table_names: Iterable[str], index_names: Iterable[str]) -> List[Dict[str, Any]]:
    tables = set(table_names)
    indexes = set(index_names)
    specs: List[Dict[str, Any]] = []

    def add(
        name: str,
        table: str,
        index: str,
        where_sql: str,
        params: Sequence[Any],
        select_sql: str = "id",
        suffix_sql: str = "LIMIT 100",
    ) -> None:
        if table not in tables or index not in indexes:
            return
        base = f"SELECT {select_sql} FROM {table} {{hint}} WHERE {where_sql} {suffix_sql}"
        specs.append(
            {
                "name": name,
                "table": table,
                "index": index,
                "indexed_sql": base.format(hint=f"INDEXED BY {_quote_ident(index)}"),
                "unindexed_sql": base.format(hint="NOT INDEXED"),
                "params": list(params),
            }
        )

    add(
        "historical_bars_symbol_date",
        "historical_bars",
        "ix_historical_bars_symbol",
        "symbol = ? AND date BETWEEN ? AND ?",
        ("NVDA", "2024-01-01", "2026-12-31"),
        select_sql="COUNT(*)",
        suffix_sql="",
    )
    add(
        "stock_quotes_symbol",
        "stock_quotes",
        "ix_stock_quotes_symbol",
        "symbol = ?",
        ("NVDA",),
        select_sql="symbol",
        suffix_sql="LIMIT 1",
    )
    add(
        "engine_formal_signals_created_at",
        "engine_formal_signals",
        "ix_engine_formal_signals_created_at",
        "created_at >= ?",
        ("2020-01-01",),
        suffix_sql="ORDER BY created_at DESC LIMIT 100",
    )
    add(
        "notification_deliveries_status",
        "notification_deliveries",
        "ix_notification_deliveries_status",
        "status = ?",
        ("SENT",),
    )
    add(
        "daily_report_deliveries_report_date",
        "daily_report_deliveries",
        "ix_daily_report_deliveries_report_date",
        "report_date >= ?",
        ("2020-01-01",),
        suffix_sql="ORDER BY report_date DESC LIMIT 100",
    )
    add(
        "engine_virtual_valuations_deployment_date",
        "engine_virtual_valuations",
        "ix_engine_virtual_valuations_deployment_id",
        "deployment_id = ? AND bar_date BETWEEN ? AND ?",
        (1, "2024-01-01", "2026-12-31"),
        select_sql="COUNT(*)",
        suffix_sql="",
    )
    add(
        "universe_scan_items_run_status",
        "universe_scan_items",
        "ix_universe_scan_run_status",
        "run_id = ? AND status = ?",
        ("__probe_missing_run__", "SUCCESS"),
        suffix_sql="LIMIT 100",
    )
    return specs


def _run_query_probes(
    conn: sqlite3.Connection,
    table_names: Sequence[str],
    indexes: Sequence[Dict[str, Any]],
    iterations: int,
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for spec in _probe_specs(table_names, [item["name"] for item in indexes]):
        indexed_plan = _plan(conn, spec["indexed_sql"], spec["params"])
        unindexed_plan = _plan(conn, spec["unindexed_sql"], spec["params"])
        indexed_plan_text = " | ".join(indexed_plan)
        unindexed_plan_text = " | ".join(unindexed_plan)
        indexed_timing = _measure(conn, spec["indexed_sql"], spec["params"], iterations)
        unindexed_timing = _measure(conn, spec["unindexed_sql"], spec["params"], iterations)
        indexed_used = "USING INDEX" in indexed_plan_text or "USING COVERING INDEX" in indexed_plan_text
        unindexed_scan = "SCAN" in unindexed_plan_text and "USING INDEX" not in unindexed_plan_text
        timing_gain = unindexed_timing["p95_ms"] >= indexed_timing["p95_ms"] * 1.05
        if indexed_used and unindexed_scan and timing_gain:
            effect = "CONFIRMED"
        elif indexed_used and unindexed_scan:
            effect = "PLAN_CONFIRMED_TIMING_NOISY"
        else:
            effect = "NOT_CONFIRMED"
        speedup = (
            round(unindexed_timing["p95_ms"] / indexed_timing["p95_ms"], 2)
            if indexed_timing["p95_ms"] > 0
            else None
        )
        out.append(
            {
                **spec,
                "indexed_plan": indexed_plan,
                "unindexed_plan": unindexed_plan,
                "indexed": indexed_timing,
                "unindexed": unindexed_timing,
                "index_used": indexed_used,
                "unindexed_used_table_scan": unindexed_scan,
                "p95_speedup_x": speedup,
                "index_effect_status": effect,
            }
        )
    return out


def _ledger_checks(conn: sqlite3.Connection, tables: Sequence[str]) -> List[Dict[str, Any]]:
    existing = set(tables)
    checks: List[Tuple[str, str, str, str]] = [
        (
            "simulation_valuations_link",
            "engine_virtual_valuations",
            "engine_deployments",
            "SELECT COUNT(*) FROM engine_virtual_valuations v "
            "LEFT JOIN engine_deployments d ON d.id = v.deployment_id WHERE d.id IS NULL",
        ),
        (
            "simulation_orders_link",
            "engine_virtual_orders",
            "engine_deployments",
            "SELECT COUNT(*) FROM engine_virtual_orders o "
            "LEFT JOIN engine_deployments d ON d.id = o.deployment_id WHERE d.id IS NULL",
        ),
        (
            "strategy_signals_link",
            "engine_formal_signals",
            "engine_deployments",
            "SELECT COUNT(*) FROM engine_formal_signals s "
            "LEFT JOIN engine_deployments d ON d.id = s.deployment_id WHERE d.id IS NULL",
        ),
        (
            "daily_report_brief_link",
            "daily_report_deliveries",
            "daily_briefs",
            "SELECT COUNT(*) FROM daily_report_deliveries r "
            "LEFT JOIN daily_briefs b ON b.id = r.brief_id "
            "WHERE r.brief_id IS NOT NULL AND b.id IS NULL",
        ),
    ]
    out: List[Dict[str, Any]] = []
    for name, required_main, required_join, sql in checks:
        if required_main not in existing or required_join not in existing:
            out.append(
                {
                    "name": name,
                    "status": "SKIPPED",
                    "orphan_count": None,
                    "reason": f"missing table: {required_main} or {required_join}",
                }
            )
            continue
        count = int(conn.execute(sql).fetchone()[0])
        out.append(
            {
                "name": name,
                "status": "PASS" if count == 0 else "FAIL",
                "orphan_count": count,
            }
        )
    return out


def _capacity_state(
    size_bytes: int,
    warn_gib: float,
    critical_gib: float,
) -> Dict[str, Any]:
    warn_bytes = max(1, int(warn_gib * 1024**3))
    critical_bytes = max(warn_bytes, int(critical_gib * 1024**3))
    if size_bytes >= critical_bytes:
        status = "CRITICAL"
        action = "达到严重阈值：冻结大导入，先做冷数据归档演练和可回退迁移验证；不得直接删除历史账本。"
    elif size_bytes >= warn_bytes:
        status = "WARN"
        action = "达到告警阈值：先清理可重建缓存、评估冷热分层与索引，再决定是否迁移。"
    else:
        status = "OK"
        action = "低于告警阈值：继续只读监控，不因未证实瓶颈更换数据库。"
    return {
        "status": status,
        "action_zh": action,
        "database_bytes": size_bytes,
        "database_gib": round(size_bytes / 1024**3, 4),
        "warn_bytes": warn_bytes,
        "critical_bytes": critical_bytes,
        "warn_utilization_pct": round(size_bytes / warn_bytes * 100.0, 2),
        "critical_utilization_pct": round(size_bytes / critical_bytes * 100.0, 2),
    }


def _growth_compare(current: Dict[str, Any], baseline_path: Optional[Path]) -> Optional[Dict[str, Any]]:
    if baseline_path is None or not baseline_path.is_file():
        return None
    try:
        baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    previous = int((baseline.get("database") or {}).get("size_bytes") or 0)
    current_size = int(current["database"]["size_bytes"])
    previous_tables = {
        item["name"]: int(item["row_count"])
        for item in (baseline.get("tables") or [])
        if isinstance(item, dict) and item.get("name")
    }
    current_tables = {item["name"]: int(item["row_count"]) for item in current["tables"]}
    table_delta = {
        name: current_tables.get(name, 0) - previous_tables.get(name, 0)
        for name in sorted(set(previous_tables) | set(current_tables))
        if current_tables.get(name, 0) != previous_tables.get(name, 0)
    }
    return {
        "baseline_generated_at": baseline.get("generated_at"),
        "size_delta_bytes": current_size - previous,
        "table_row_deltas": table_delta,
    }


def build_probe(
    db_path: Path,
    *,
    iterations: int = 25,
    warn_gib: float = 1.0,
    critical_gib: float = 2.0,
    baseline_path: Optional[Path] = None,
) -> Dict[str, Any]:
    before = _file_fingerprint(db_path)
    conn = _open_readonly(db_path)
    try:
        query_only = int(conn.execute("PRAGMA query_only").fetchone()[0])
        data_version_before = int(conn.execute("PRAGMA data_version").fetchone()[0])
        page_count = int(conn.execute("PRAGMA page_count").fetchone()[0])
        page_size = int(conn.execute("PRAGMA page_size").fetchone()[0])
        freelist_count = int(conn.execute("PRAGMA freelist_count").fetchone()[0])
        journal_mode = str(conn.execute("PRAGMA journal_mode").fetchone()[0])
        quick_check = str(conn.execute("PRAGMA quick_check").fetchone()[0])
        tables = _table_names(conn)
        table_rows: List[Dict[str, Any]] = []
        for table in tables:
            count = int(conn.execute(f"SELECT COUNT(*) FROM {_quote_ident(table)}").fetchone()[0])
            table_rows.append({"name": table, "row_count": count})
        table_rows.sort(key=lambda item: (-item["row_count"], item["name"]))
        indexes = _index_rows(conn)
        probes = _run_query_probes(conn, tables, indexes, max(5, iterations))
        ledger = _ledger_checks(conn, tables)
        data_version_after = int(conn.execute("PRAGMA data_version").fetchone()[0])
    finally:
        conn.close()
    after = _file_fingerprint(db_path)
    wal_path = Path(str(db_path) + "-wal")
    shm_path = Path(str(db_path) + "-shm")
    growth = _growth_compare(
        {
            "database": {"size_bytes": before["size_bytes"]},
            "tables": table_rows,
        },
        baseline_path,
    )
    unchanged = before == after and data_version_before == data_version_after
    try:
        display_path = str(db_path.resolve().relative_to(REPO_ROOT))
    except ValueError:
        display_path = db_path.name
    return {
        "probe_version": "1.0",
        "generated_at": _iso_now(),
        "database": {
            "path_label": display_path,
            "size_bytes": before["size_bytes"],
            "page_count": page_count,
            "page_size": page_size,
            "freelist_count": freelist_count,
            "journal_mode": journal_mode,
            "quick_check": quick_check,
            "wal_size_bytes": wal_path.stat().st_size if wal_path.exists() else 0,
            "shm_size_bytes": shm_path.stat().st_size if shm_path.exists() else 0,
            "query_only": query_only == 1,
        },
        "integrity": {
            "main_db_fingerprint_before": before,
            "main_db_fingerprint_after": after,
            "data_version_before": data_version_before,
            "data_version_after": data_version_after,
            "unchanged_during_probe": unchanged,
        },
        "capacity": _capacity_state(before["size_bytes"], warn_gib, critical_gib),
        "growth_vs_baseline": growth,
        "table_count": len(table_rows),
        "tables": table_rows,
        "index_count": len(indexes),
        "indexes": indexes,
        "query_probes": probes,
        "ledger_checks": ledger,
        "safety": {
            "read_only_uri": True,
            "query_only": query_only == 1,
            "migration_performed": False,
            "deleted_rows": 0,
            "downsampling_used": False,
        },
    }


def render_markdown(result: Dict[str, Any]) -> str:
    db = result["database"]
    capacity = result["capacity"]
    lines = [
        "# SQLite 只读存储探测",
        "",
        f"- 生成时间（UTC）：`{result['generated_at']}`",
        f"- 数据库：`{db['path_label']}`",
        f"- 文件大小：`{db['size_bytes']:,}` bytes（`{db['page_count']}` pages × `{db['page_size']}` bytes）",
        f"- 表数：`{result['table_count']}`；索引数：`{result['index_count']}`",
        f"- `quick_check`：`{db['quick_check']}`；`query_only`：`{db['query_only']}`",
        f"- 容量状态：**{capacity['status']}**（告警线 `{capacity['warn_bytes']:,}` / 严重线 `{capacity['critical_bytes']:,}` bytes）",
        f"- 建议：{capacity['action_zh']}",
        "",
        "## 最大表（完整计数，无降采样）",
        "",
        "| 表 | 行数 |",
        "|---|---:|",
    ]
    for row in result["tables"][:20]:
        lines.append(f"| `{row['name']}` | {row['row_count']:,} |")
    lines.extend(
        [
            "",
            "## 查询 P50/P95 与索引效果",
            "",
            "| 探测 | 索引 P50/P95 ms | 全表扫描 P50/P95 ms | P95 加速 | 计划 | 状态 |",
            "|---|---:|---:|---:|---|---|",
        ]
    )
    for probe in result["query_probes"]:
        lines.append(
            f"| `{probe['name']}` | {probe['indexed']['p50_ms']:.3f} / "
            f"{probe['indexed']['p95_ms']:.3f} | {probe['unindexed']['p50_ms']:.3f} / "
            f"{probe['unindexed']['p95_ms']:.3f} | "
            f"{probe['p95_speedup_x'] if probe['p95_speedup_x'] is not None else '—'}× | "
            f"`{' / '.join(probe['indexed_plan'])}` | {probe['index_effect_status']} |"
        )
    lines.extend(["", "## 账本链接检查", "", "| 检查 | 结果 | 孤儿数 |", "|---|---|---:|"])
    for check in result["ledger_checks"]:
        lines.append(f"| `{check['name']}` | {check['status']} | {check['orphan_count']} |")
    growth = result.get("growth_vs_baseline")
    lines.extend(["", "## 增长对比", ""])
    if growth is None:
        lines.append("未提供基线 JSON；本次作为新的只读基线。")
    else:
        lines.append(f"- 文件增长：`{growth['size_delta_bytes']:,}` bytes")
        if growth["table_row_deltas"]:
            lines.append(f"- 行数变化：`{json.dumps(growth['table_row_deltas'], ensure_ascii=False)}`")
        else:
            lines.append("- 表行数变化：无")
    lines.extend(
        [
            "",
            "## 安全边界",
            "",
            f"- 主文件探测前后是否完全不变：`{result['integrity']['unchanged_during_probe']}`",
            "- 全程使用 `mode=ro` 与 `PRAGMA query_only=ON`；未执行迁移、删除、降采样或写事务。",
        ]
    )
    return "\n".join(lines) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--output-json", type=Path)
    parser.add_argument("--output-md", type=Path)
    parser.add_argument("--iterations", type=int, default=25)
    parser.add_argument("--capacity-warn-gib", type=float, default=1.0)
    parser.add_argument("--capacity-critical-gib", type=float, default=2.0)
    parser.add_argument("--compare-json", type=Path)
    args = parser.parse_args(argv)
    try:
        result = build_probe(
            args.db,
            iterations=max(5, args.iterations),
            warn_gib=max(0.000001, args.capacity_warn_gib),
            critical_gib=max(args.capacity_warn_gib, args.capacity_critical_gib),
            baseline_path=args.compare_json,
        )
    except (OSError, sqlite3.Error) as exc:
        print(f"storage_probe failed: {exc}", file=sys.stderr)
        return 2
    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.output_md:
        args.output_md.parent.mkdir(parents=True, exist_ok=True)
        args.output_md.write_text(render_markdown(result), encoding="utf-8")
    json.dump(
        {
            "generated_at": result["generated_at"],
            "database": result["database"],
            "capacity": result["capacity"],
            "integrity": result["integrity"],
            "table_count": result["table_count"],
            "query_probe_count": len(result["query_probes"]),
        },
        sys.stdout,
        ensure_ascii=False,
        indent=2,
    )
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
