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
import os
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
            mtime_utc = datetime.fromtimestamp(files[-1].stat().st_mtime, timezone.utc).isoformat()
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
                            "live_mtime_utc": mtime_utc,
                            "legacy_v1_content_hash": version.startswith("v1-"),
                        }
                    )

        # S2-E F1-2 monitoring: content-addressed v1 archives still appearing outside manifest.
        archive_dir = root / "_snapshots"
        v1_archive_files: List[Dict[str, Any]] = []
        if archive_dir.is_dir():
            for path in sorted(archive_dir.glob("*v1-*.parquet")):
                if path.name.split("__")[-1].replace(".parquet", "") in known_versions:
                    continue
                v1_archive_files.append(
                    {
                        "path": path.relative_to(root).as_posix(),
                        "mtime_utc": datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat(),
                        "size_bytes": path.stat().st_size,
                    }
                )
        legacy_v1_orphans = [o for o in orphan_live if o.get("legacy_v1_content_hash")]
        newest_v1 = max(v1_archive_files, key=lambda x: x["mtime_utc"], default=None)
        newest_age_minutes = None
        if newest_v1:
            try:
                newest_age_minutes = round(
                    (datetime.now(timezone.utc) - datetime.fromisoformat(newest_v1["mtime_utc"])).total_seconds() / 60.0,
                    1,
                )
            except ValueError:  # pragma: no cover - defensive
                newest_age_minutes = None
        return {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "root": str(root),
            "snapshots": snapshots,
            "duplicate_latest": duplicate_latest,
            "orphan_live_partitions": orphan_live,
            "legacy_v1_live_orphans": legacy_v1_orphans,
            "v1_archive_files": {
                "count": len(v1_archive_files),
                "newest_mtime_utc": newest_v1["mtime_utc"] if newest_v1 else None,
                "newest_path": newest_v1["path"] if newest_v1 else None,
                "newest_age_minutes": newest_age_minutes,
                "writer_active_hint": bool(newest_age_minutes is not None and newest_age_minutes <= 60.0),
                "samples_newest": sorted(v1_archive_files, key=lambda x: x["mtime_utc"])[-3:],
            },
            "needs_quarantine_count": sum(1 for s in snapshots if s["needs_quarantine"]),
            "orphan_live_partition_count": len(orphan_live),
            "legacy_v1_live_orphan_count": len(legacy_v1_orphans),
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


def register_orphan_live_partitions(
    store: Optional[Any] = None,
    report: Optional[Dict[str, Any]] = None,
    *,
    apply: bool = False,
    allow_shared_root: bool = False,
) -> Dict[str, Any]:
    """Register legacy/orphan live partitions as quarantined manifests (no deletion).

    Strict rule (S2-E F1-2): only partitions whose identity has **no manifest at all** are
    registered (as `quality=UNAVAILABLE`, `allow_formal_signals=False`). If a manifest already
    exists for the same identity (e.g. NVDA 1h archive v9 vs bad live v1), the live partition
    is *rejected* (read path keeps serving the archive) and only reported here.
    """
    if store is None:
        from storage.local_market_store import local_market_store

        store = local_market_store
    if report is None:
        report = reconcile_snapshots(store)
    root = store.resolve_parquet_root()
    from storage.local_market_store import (
        _safe_partition_token,
        compute_bars_snapshot_sha256,
        is_shared_parquet_root,
    )

    if apply and is_shared_parquet_root(root) and not allow_shared_root:
        raise RuntimeError(
            "SHARED_PARQUET_ROOT_FORBIDDEN: --register-orphans --apply on the shared local lake "
            "requires --allow-shared-root; tests/tools must use an isolated parquet root."
        )

    planned: List[Dict[str, Any]] = []
    skipped: List[Dict[str, Any]] = []
    db = store._open_session()
    try:
        for item in report.get("orphan_live_partitions") or []:
            part_dir = root / item["partition"]
            files = sorted(part_dir.glob("year=*.parquet"))
            if not files:
                skipped.append({"partition": item["partition"], "reason": "PARTITION_FILES_MISSING"})
                continue
            rows = store._duckdb_select(files)
            if not rows:
                skipped.append({"partition": item["partition"], "reason": "EMPTY_PARTITION"})
                continue
            first = rows[0]
            instrument_id = str(first.get("instrument_id") or "")
            interval = str(first.get("interval") or "")
            source_id = str(first.get("source_id") or "")
            adjustment = str(first.get("adjustment") or "")
            existing = (
                db.query(ParquetSnapshotManifest)
                .filter(
                    ParquetSnapshotManifest.instrument_id == instrument_id,
                    ParquetSnapshotManifest.interval == interval,
                    ParquetSnapshotManifest.source_id == source_id,
                    ParquetSnapshotManifest.adjustment == adjustment,
                )
                .first()
            )
            if existing is not None:
                skipped.append(
                    {
                        "partition": item["partition"],
                        "reason": "MANIFEST_EXISTS",
                        "manifest_version": existing.dataset_version,
                        "live_version": item["dataset_version"],
                    }
                )
                continue

            version = str(item["dataset_version"])
            snapshot_id = "__".join(
                [
                    _safe_partition_token(instrument_id),
                    interval,
                    _safe_partition_token(source_id),
                    _safe_partition_token(adjustment),
                    version,
                ]
            )
            immutable_rel = f"_snapshots/{snapshot_id}.parquet"
            record = {
                "partition": item["partition"],
                "dataset_version": version,
                "snapshot_id": snapshot_id,
                "immutable_snapshot_relpath": immutable_rel,
                "row_count": len(rows),
                "symbol": first.get("symbol") or "",
                "interval": interval,
                "source_id": source_id,
                "adjustment": adjustment,
                "quality": "UNAVAILABLE",
                "allow_formal_signals": False,
            }
            if apply:
                store.write_immutable_snapshot_copy(immutable_rel, rows)
                manifest = ParquetSnapshotManifest(
                    snapshot_id=snapshot_id,
                    dataset_version=version,
                    instrument_id=instrument_id,
                    market=str(first.get("market") or ""),
                    symbol=str(first.get("symbol") or ""),
                    venue=str(first.get("venue") or ""),
                    asset_type=str(first.get("asset_type") or ""),
                    interval=interval,
                    source_id=source_id,
                    adjustment=adjustment,
                    quote_currency=str(first.get("quote_currency") or ""),
                    exchange_timezone=str(first.get("exchange_timezone") or ""),
                    snapshot_sha256=compute_bars_snapshot_sha256(rows),
                    row_count=len(rows),
                    bar_start_utc=str(rows[0].get("bar_start_utc") or ""),
                    bar_end_utc=str(rows[-1].get("bar_end_utc") or ""),
                    available_at_utc=str(rows[-1].get("available_at_utc") or ""),
                    fetched_at_utc=str(max(str(r.get("fetched_at_utc") or "") for r in rows)),
                    quality="UNAVAILABLE",
                    allow_formal_signals=False,
                    is_latest=True,
                    partition_files_json=json.dumps([f.relative_to(root).as_posix() for f in files]),
                    immutable_snapshot_relpath=immutable_rel,
                )
                db.add(manifest)
                db.commit()
                record["registered"] = True
            else:
                record["registered"] = False
            planned.append(record)
    finally:
        db.close()
    return {
        "apply": bool(apply),
        "planned_count": len(planned),
        "registered_count": sum(1 for p in planned if p.get("registered")),
        "planned": planned,
        "skipped": skipped,
        "note_zh": (
            "只登记无 manifest 的 live 分区为隔离快照（quality=UNAVAILABLE、allow_formal_signals=False），"
            "不删除任何文件；已有 manifest 的 live 分区仍按读取对账回退归档。"
        ),
    }


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="S2-C/S2-E market snapshot manifest reconciliation")
    parser.add_argument("--apply", action="store_true", help="demote formal eligibility (no deletion)")
    parser.add_argument(
        "--register-orphans",
        action="store_true",
        help="plan registration of orphan live partitions (quarantined); combine with --apply to write",
    )
    parser.add_argument(
        "--allow-shared-root",
        action="store_true",
        help="allow --register-orphans --apply on the shared local lake (tests must not)",
    )
    parser.add_argument("--json-out", default=None, help="write the report to this JSON path")
    args = parser.parse_args(argv)
    report = reconcile_snapshots()
    if args.apply:
        report["quarantine_applied"] = apply_quarantine(report)
    if args.register_orphans:
        report["orphan_registration"] = register_orphan_live_partitions(
            report=report, apply=args.apply, allow_shared_root=args.allow_shared_root
        )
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
