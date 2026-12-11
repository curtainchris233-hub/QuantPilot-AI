"""S2-C manifest/live reconciliation: report first, quarantine on demand, never delete.

Why: S2-A found NVDA 1h whose live partition (`v1-ee6940583415`, 22 rows) had **no
manifest row** while `is_latest` still pointed at `v9` (454 rows). S2-B found 4h snapshots
that violate the bar contract but still carried `is_latest=1` / `allow_formal_signals=1`.

This module scans manifests + live partitions, re-runs the admission contract on the
immutable snapshot, and (only with ``--apply``) demotes formal-signal eligibility. It
never unlinks files and never deletes manifest rows; the rollback SQL is printed.

Usage (read-only report):
    backend/.venv/bin/python -m storage.manifest_reconcile
Quarantine offenders (no deletion):
    backend/.venv/bin/python -m storage.manifest_reconcile --apply
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from data_gateway.series_admission import evaluate_series_admission
from models.market_manifest import ParquetSnapshotManifest


def _manifest_meta(store: Any, manifest: ParquetSnapshotManifest) -> Dict[str, Any]:
    return store._manifest_to_meta_dict(manifest)


def reconcile_snapshots(store: Optional[Any] = None) -> Dict[str, Any]:
    """Read-only report over every manifest identity and every live partition."""
    if store is None:
        from storage.local_market_store import local_market_store

        store = local_market_store
    root = store.resolve_parquet_root()
    db = store._open_session()
    try:
        manifests: List[ParquetSnapshotManifest] = (
            db.query(ParquetSnapshotManifest).order_by(ParquetSnapshotManifest.id.asc()).all()
        )
        known_versions = {str(m.dataset_version) for m in manifests}
        identities: Dict[tuple, List[ParquetSnapshotManifest]] = {}
        for m in manifests:
            identities.setdefault((m.instrument_id, m.interval, m.source_id, m.adjustment), []).append(m)

        snapshots: List[Dict[str, Any]] = []
        duplicate_latest: List[Dict[str, Any]] = []
        for key, rows in sorted(identities.items(), key=lambda kv: str(kv[0])):
            latest_rows = [m for m in rows if m.is_latest]
            if len(latest_rows) > 1:
                duplicate_latest.append(
                    {
                        "instrument_id": key[0],
                        "interval": key[1],
                        "source_id": key[2],
                        "adjustment": key[3],
                        "snapshot_ids": [m.snapshot_id for m in latest_rows],
                    }
                )
            m = latest_rows[-1] if latest_rows else rows[-1]
            bars = store._load_manifest_all_rows(root, m)
            verdict = evaluate_series_admission(
                bars,
                symbol=m.symbol,
                interval=m.interval,
                source_id=m.source_id,
                adjustment=m.adjustment,
                fetched_at=str(m.fetched_at_utc or ""),
            )
            meta = _manifest_meta(store, m)
            consistency = store._manifest_live_consistency(root, meta)
            snapshots.append(
                {
                    "snapshot_id": m.snapshot_id,
                    "instrument_id": m.instrument_id,
                    "symbol": m.symbol,
                    "interval": m.interval,
                    "source_id": m.source_id,
                    "adjustment": m.adjustment,
                    "dataset_version": m.dataset_version,
                    "row_count": int(m.row_count or 0),
                    "loaded_rows": len(bars),
                    "quality": m.quality,
                    "is_latest": bool(m.is_latest),
                    "allow_formal_signals": bool(m.allow_formal_signals),
                    "verdict": verdict.status,
                    "reason_codes": list(verdict.reason_codes),
                    "excluded_bar_count": len(verdict.excluded_bars),
                    "manifest_consistency": consistency,
                    "needs_quarantine": bool(
                        verdict.status != "OK" and bool(m.allow_formal_signals)
                    ),
                }
            )

        # Live partitions whose dataset_version has no manifest at all (NVDA 1h case).
        orphan_live: List[Dict[str, Any]] = []
        for part_dir in sorted(root.glob("market=*/instrument=*/interval=*/source=*/adjustment=*")):
            files = sorted(part_dir.glob("year=*.parquet"))
            if not files:
                continue
            try:
                rows = store._duckdb_select(files, columns=["dataset_version", "date"])
            except Exception:  # pragma: no cover - unreadable partition reported as skipped
                continue
            versions = sorted({str(r.get("dataset_version") or "") for r in rows if r.get("dataset_version")})
            for version in versions:
                if version and version not in known_versions:
                    dates = sorted(str(r.get("date") or "") for r in rows)
                    orphan_live.append(
                        {
                            "partition": part_dir.relative_to(root).as_posix(),
                            "dataset_version": version,
                            "rows": len(rows),
                            "first_date": dates[0][:19] if dates else None,
                            "last_date": dates[-1][:19] if dates else None,
                        }
                    )
        return {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "root": str(root),
            "snapshots": snapshots,
            "duplicate_latest": duplicate_latest,
            "orphan_live_partitions": orphan_live,
            "needs_quarantine_count": sum(1 for s in snapshots if s["needs_quarantine"]),
            "orphan_live_partition_count": len(orphan_live),
        }
    finally:
        db.close()


def apply_quarantine(report: Dict[str, Any], *, store: Optional[Any] = None) -> Dict[str, Any]:
    """Demote formal eligibility of offenders; no files/rows are deleted."""
    if store is None:
        from storage.local_market_store import local_market_store

        store = local_market_store
    db = store._open_session()
    applied: List[Dict[str, Any]] = []
    rollback_sql: List[str] = []
    try:
        for item in report.get("snapshots") or []:
            if not item.get("needs_quarantine"):
                continue
            record = (
                db.query(ParquetSnapshotManifest)
                .filter(ParquetSnapshotManifest.snapshot_id == item["snapshot_id"])
                .first()
            )
            if record is None:
                continue
            previous_quality = record.quality
            record.allow_formal_signals = False
            if str(item.get("verdict")) == "QUARANTINED":
                record.quality = "UNAVAILABLE"
            applied.append(
                {
                    "snapshot_id": item["snapshot_id"],
                    "symbol": item.get("symbol"),
                    "interval": item.get("interval"),
                    "verdict": item.get("verdict"),
                    "previous_quality": previous_quality,
                }
            )
            rollback_sql.append(
                "UPDATE parquet_snapshot_manifests SET allow_formal_signals=1, quality='"
                + str(previous_quality)
                + "' WHERE snapshot_id='"
                + str(item["snapshot_id"])
                + "';"
            )
        db.commit()
    finally:
        db.close()
    return {
        "applied_count": len(applied),
        "applied": applied,
        "rollback_sql": rollback_sql,
        "note_zh": "只降级正式信号标记，不删除任何文件或 manifest 行；如需回滚执行 rollback_sql。",
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="S2-C market snapshot manifest reconciliation")
    parser.add_argument("--apply", action="store_true", help="demote formal eligibility (no deletion)")
    parser.add_argument("--json-out", default=None, help="write the report to this JSON path")
    args = parser.parse_args(argv)
    report = reconcile_snapshots()
    if args.apply:
        report["quarantine_applied"] = apply_quarantine(report)
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "snapshots"}, ensure_ascii=False, indent=1))
    for item in report["snapshots"]:
        if item["verdict"] != "OK" or item["manifest_consistency"]["status"] != "OK":
            print(
                f"  {item['symbol']:<12} {item['interval']:<3} {item['source_id'][:12]:<12} "
                f"verdict={item['verdict']:<12} consistency={item['manifest_consistency']['status']:<8} "
                f"allow_formal={item['allow_formal_signals']}"
            )
    return 0


if __name__ == "__main__":  # pragma: no cover - CLI entry
    raise SystemExit(main())
