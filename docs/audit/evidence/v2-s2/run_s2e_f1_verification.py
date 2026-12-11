#!/usr/bin/env python3
"""S2-D2 (F1) independent verification evidence — read-only.

Records:
- SHA-256 of the t16 bytes under test;
- real refreshed 1h matrix (version / consistency / served_from_archive / formal / admission);
- NVDA archive-vs-bad-live state and the off-path v1 artifact (no manifest);
- history retention (all manifest archives exist, old versions kept) and reconcile summary;
- counterexamples in an isolated store: same-content alias, content mismatch, multi-year partitions,
  write self-check;
- application-code writer scan and API handler results.

Only this JSON is written; no product code or repository data is modified.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import sys
import types
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
BACKEND = REPO / "backend"
sys.path.insert(0, str(BACKEND))

from storage.local_market_store import LocalMarketStore  # noqa: E402
from storage.manifest_reconcile import reconcile_snapshots  # noqa: E402

NOW = datetime.now(timezone.utc)
KEY_FILES = (
    "backend/storage/local_market_store.py",
    "backend/storage/manifest_reconcile.py",
    "backend/data_gateway/series_admission.py",
    "backend/data_gateway/closed_bars.py",
    "backend/tests/test_s2c_data_admission.py",
    "backend/tests/test_s2d_independent_verification.py",
    "backend/tests/test_s2e_f1_independent_verification.py",
    "docs/audit/26_V2.1_S2_data_fix.md",
)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_store(db_path: Path, root: Path) -> LocalMarketStore:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from models.market_manifest import ParquetSnapshotManifest

    engine = create_engine(f"sqlite:///{db_path}")
    ParquetSnapshotManifest.__table__.create(bind=engine, checkfirst=True)
    Session = sessionmaker(bind=engine)
    store = LocalMarketStore(explicit_root=root)
    store._open_session = staticmethod(lambda: Session())  # type: ignore[assignment]
    store._engine = engine  # keep alive for the caller
    return store


def business_days(end: date, count: int) -> List[date]:
    days: List[date] = []
    cur = end
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur -= timedelta(days=1)
    return list(reversed(days))


def daily_bars(days: List[date], *, start: float = 100.0) -> List[Dict[str, Any]]:
    out = []
    price = start
    for i, d in enumerate(days):
        prev = price
        price = round(prev * 1.002, 4)
        out.append(
            {
                "date": d.isoformat(),
                "session_date": d.isoformat(),
                "open": prev,
                "high": round(max(prev, price) * 1.003, 4),
                "low": round(min(prev, price) * 0.997, 4),
                "close": price,
                "volume": 1_000_000.0 + i,
                "closed": True,
            }
        )
    return out


def manifest_rows(store: LocalMarketStore, symbol: str, interval: str) -> List[Dict[str, Any]]:
    from models.market_manifest import ParquetSnapshotManifest

    db = store._open_session()
    try:
        rows = (
            db.query(ParquetSnapshotManifest)
            .filter(ParquetSnapshotManifest.symbol == symbol, ParquetSnapshotManifest.interval == interval)
            .order_by(ParquetSnapshotManifest.id.asc())
            .all()
        )
    finally:
        db.close()
    return [
        {
            "dataset_version": r.dataset_version,
            "row_count": r.row_count,
            "snapshot_sha256": r.snapshot_sha256,
            "immutable_snapshot_relpath": r.immutable_snapshot_relpath,
            "partition_files_json": r.partition_files_json,
            "is_latest": r.is_latest,
            "allow_formal_signals": r.allow_formal_signals,
            "quality": r.quality,
        }
        for r in rows
    ]


def rewrite_live_version(store: LocalMarketStore, interval: str, version: str, *, mutate: bool = False) -> None:
    import pandas as pd

    root = store.resolve_parquet_root()
    files = sorted(root.glob(f"market=*/instrument=*/interval={interval}/source=*/adjustment=*/year=*.parquet"))
    assert files, "no live partition"
    for path in files:
        df = pd.read_parquet(path)
        df["dataset_version"] = version
        if mutate and len(df):
            idx = df.index[-1]
            df.loc[idx, "close"] = float(df.loc[idx, "close"]) + 1.25
            df.loc[idx, "high"] = max(float(df.loc[idx, "high"]), float(df.loc[idx, "close"]))
        df.to_parquet(path, index=False)


def main() -> None:
    tmp = HERE / ".s2e_tmp"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    db_copy = tmp / "real.db"
    src = sqlite3.connect(str(BACKEND / "data" / "quantpilot.db"))
    dst = sqlite3.connect(str(db_copy))
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    real = make_store(db_copy, BACKEND / "data" / "r2_local" / "market_parquet")

    evidence: Dict[str, Any] = {
        "generated_at_utc": NOW.isoformat(),
        "file_sha256": {rel: sha(REPO / rel) for rel in KEY_FILES},
        "db_sha256": sha(BACKEND / "data" / "quantpilot.db"),
        "refreshed_1h": {},
        "nvda": {},
        "history": {},
        "reconcile": {},
        "counterexamples": {},
        "writer_scan": {},
        "api": {},
    }

    for symbol in ("SPY", "0700.HK", "600519.SH", "BTC-USDT", "NVDA"):
        snap = real.query_snapshot(symbol, interval="1h", adjustment="raw")
        manifest = [m for m in manifest_rows(real, symbol, "1h") if m["is_latest"]][-1]
        consistency = snap.get("manifest_consistency") or {}
        admission = snap.get("admission") or {}
        evidence["refreshed_1h"][symbol] = {
            "rows": snap.get("row_count"),
            "dataset_version": snap.get("dataset_version"),
            "manifest_version": manifest["dataset_version"],
            "manifest_rows": manifest["row_count"],
            "manifest_allow_formal": manifest["allow_formal_signals"],
            "served_from_archive": snap.get("served_from_archive"),
            "consistency_status": consistency.get("status"),
            "consistency_code": consistency.get("code"),
            "live_versions": consistency.get("live_versions"),
            "live_version": consistency.get("live_version"),
            "admission": admission.get("status"),
            "reason_codes": admission.get("reason_codes"),
            "allow_formal_signals": snap.get("allow_formal_signals"),
            "quality": snap.get("quality"),
        }

    nvda = evidence["refreshed_1h"]["NVDA"]
    live_version = nvda["live_version"]
    live_rows = real._duckdb_select(
        [real.resolve_parquet_root() / p for p in json.loads([m for m in manifest_rows(real, "NVDA", "1h") if m["is_latest"]][-1]["partition_files_json"])],
        columns=["date", "dataset_version", "fetched_at_utc"],
    )
    archive_matches = list((real.resolve_parquet_root() / "_snapshots").glob(f"*NVDA__1h__*{live_version}.parquet"))
    evidence["nvda"] = {
        "served_rows": nvda["rows"],
        "served_from_archive": nvda["served_from_archive"],
        "consistency_code": nvda["consistency_code"],
        "live_version": live_version,
        "live_rows": len(live_rows),
        "live_first": min(str(r["date"]) for r in live_rows) if live_rows else None,
        "live_last": max(str(r["date"]) for r in live_rows) if live_rows else None,
        "live_fetched_at": sorted({str(r["fetched_at_utc"]) for r in live_rows})[:3],
        "live_version_has_manifest": any(m["dataset_version"] == live_version for m in manifest_rows(real, "NVDA", "1h")),
        "live_version_archive_file": [str(p.relative_to(real.resolve_parquet_root())) for p in archive_matches],
        "allow_formal_signals": nvda["allow_formal_signals"],
    }

    # history retention + archive integrity
    all_rows: List[Dict[str, Any]] = []
    for symbol in ("NVDA", "SPY", "0700.HK", "600519.SH", "BTC-USDT"):
        all_rows.extend(manifest_rows(real, symbol, "1h"))
    root = real.resolve_parquet_root()
    evidence["history"] = {
        "manifest_rows_5_targets_1h": len(all_rows),
        "missing_archive_files": [r["dataset_version"] for r in all_rows if not (root / r["immutable_snapshot_relpath"]).is_file()],
        "version_counts": {
            symbol: len(manifest_rows(real, symbol, "1h"))
            for symbol in ("NVDA", "SPY", "0700.HK", "600519.SH", "BTC-USDT")
        },
        "latest_by_symbol": {
            symbol: [m for m in manifest_rows(real, symbol, "1h") if m["is_latest"]][-1]["dataset_version"]
            for symbol in ("NVDA", "SPY", "0700.HK", "600519.SH", "BTC-USDT")
        },
    }

    report = reconcile_snapshots(real)
    evidence["reconcile"] = {
        "snapshots": len(report["snapshots"]),
        "needs_quarantine_count": report["needs_quarantine_count"],
        "orphan_live_partition_count": report["orphan_live_partition_count"],
        "orphan_versions": sorted({o["dataset_version"] for o in report["orphan_live_partitions"]}),
        "non_ok_with_formal": [
            {"symbol": s["symbol"], "interval": s["interval"], "verdict": s["verdict"]}
            for s in report["snapshots"]
            if s["verdict"] != "OK" and s["allow_formal_signals"]
        ],
        "quarantined_quality_not_unavailable": [
            {"symbol": s["symbol"], "interval": s["interval"], "quality": s["quality"]}
            for s in report["snapshots"]
            if s["verdict"] == "QUARANTINED" and s["quality"] != "UNAVAILABLE"
        ],
    }

    # writer scan: product code writes parquet only via local_market_store, and version = max+1
    offenders = []
    for path in BACKEND.rglob("*.py"):
        if ".venv" in path.parts or "tests" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "to_parquet(" in text or "_atomic_write_parquet(" in text:
            offenders.append(path.name)
    store_src = (BACKEND / "storage" / "local_market_store.py").read_text(encoding="utf-8")
    evidence["writer_scan"] = {
        "parquet_writer_files": offenders,
        "commit_version_expression": 'dataset_version = f"v{next_ver_num}-{snap_sha[:12]}"' in store_src,
        "write_selfcheck_present": "LIVE_VERSION_MISMATCH" in store_src,
        "alias_rule_present": "ALIASED_CONTENT_HASH" in store_src,
    }

    # counterexamples in an isolated temp store
    iso_db = tmp / "iso.db"
    iso_root = tmp / "iso_parquet"
    iso_root.mkdir(parents=True, exist_ok=True)
    iso = make_store(iso_db, iso_root)
    try:
        bars = daily_bars(business_days(date(2026, 12, 8), 60))
        iso.commit_snapshot(
            symbol="NVDA", raw_bars=bars, interval="1d", source_id="s2e_verify", adjustment="raw",
            fetched_at_utc="2026-12-09T02:00:00Z",
        )
        bars2 = [dict(b) for b in bars]
        bars2[-1]["close"] = round(float(bars2[-1]["close"]) + 0.5, 4)
        bars2[-1]["high"] = max(float(bars2[-1]["high"]), float(bars2[-1]["close"]))
        second = iso.commit_snapshot(
            symbol="NVDA", raw_bars=bars2, interval="1d", source_id="s2e_verify", adjustment="raw",
            fetched_at_utc="2026-12-10T02:00:00Z", mode="replace",
        )
        rewrite_live_version(iso, "1d", "v1-aaaaaaaaaaaa")
        alias = iso.query_snapshot("NVDA", interval="1d", adjustment="raw", source_id="s2e_verify")
        evidence["counterexamples"]["alias_same_content"] = {
            "manifest_version": second["dataset_version"],
            "served_from_archive": alias["served_from_archive"],
            "consistency": alias["manifest_consistency"]["status"],
            "code": alias["manifest_consistency"]["code"],
            "rows": alias["row_count"],
            "admission": alias["admission"]["status"],
            "allow_formal_signals": alias["allow_formal_signals"],
        }
        rewrite_live_version(iso, "1d", "v1-deadbeef0002", mutate=True)
        mismatch = iso.query_snapshot("NVDA", interval="1d", adjustment="raw", source_id="s2e_verify")
        evidence["counterexamples"]["content_mismatch_rollback"] = {
            "served_from_archive": mismatch["served_from_archive"],
            "consistency": mismatch["manifest_consistency"]["status"],
            "code": mismatch["manifest_consistency"]["code"],
            "rows": mismatch["row_count"],
        }

        # multi-year partitions
        days = sorted(set(business_days(date(2026, 1, 9), 8) + [date(2025, 12, 30), date(2025, 12, 31)]))
        iso.commit_snapshot(
            symbol="SPY", raw_bars=daily_bars(days), interval="1d", source_id="s2e_verify",
            adjustment="raw", fetched_at_utc="2026-01-10T02:00:00Z",
        )
        refreshed = iso.commit_snapshot(
            symbol="SPY", raw_bars=daily_bars([date(2026, 1, 12)], start=100.0), interval="1d",
            source_id="s2e_verify", adjustment="raw", fetched_at_utc="2026-01-13T02:00:00Z", mode="merge",
        )
        multi = iso.query_snapshot("SPY", interval="1d", adjustment="raw", source_id="s2e_verify")
        evidence["counterexamples"]["multi_year_partitions"] = {
            "manifest_version": refreshed["dataset_version"],
            "consistency": multi["manifest_consistency"]["status"],
            "live_versions": multi["manifest_consistency"]["live_versions"],
            "served_from_archive": multi["served_from_archive"],
        }

        # write self-check: fake a divergent live version on read-back
        before = len(manifest_rows(iso, "SPY", "1d"))
        orig_select = iso._duckdb_select

        def fake_select(files, columns=None, **kwargs):  # noqa: ANN001
            rows = orig_select(files, columns=columns, **kwargs)
            if columns is not None and list(columns) == ["dataset_version"]:
                return [{"dataset_version": "v99-tampered"} for _ in (rows or [1])]
            return rows

        iso._duckdb_select = fake_select  # type: ignore[assignment]
        raised = None
        try:
            changed = [dict(b) for b in bars]
            changed[-1]["close"] = round(float(changed[-1]["close"]) + 0.75, 4)
            changed[-1]["high"] = max(float(changed[-1]["high"]), float(changed[-1]["close"]))
            iso.commit_snapshot(
                symbol="SPY", raw_bars=changed, interval="1d", source_id="s2e_verify",
                adjustment="raw", fetched_at_utc="2026-12-10T02:00:00Z", mode="replace",
            )
        except Exception as exc:  # noqa: BLE001
            raised = f"{type(exc).__name__}:{exc}"
        finally:
            iso._duckdb_select = orig_select  # type: ignore[assignment]
        evidence["counterexamples"]["write_selfcheck"] = {
            "raised": raised,
            "manifest_rows_before": before,
            "manifest_rows_after": len(manifest_rows(iso, "SPY", "1d")),
        }
    finally:
        if hasattr(iso, "_engine"):
            iso._engine.dispose()

    # API handler mapping with real payloads
    import api.market as market_api
    from data_gateway.gateway import gateway

    fake_req = types.SimpleNamespace(state=types.SimpleNamespace(can_access_private_data=True))
    btc = gateway._enrich_snapshot_contract(dict(real.query_snapshot("BTC-USDT", interval="1h", adjustment="raw")), "BTC-USDT", "1h")
    nvda_payload = gateway._enrich_snapshot_contract(dict(real.query_snapshot("NVDA", interval="1h", adjustment="raw")), "NVDA", "1h")
    payloads = {"BTC-USDT": btc, "NVDA": nvda_payload}
    orig = gateway.get_or_fetch_market_snapshot
    try:
        gateway.get_or_fetch_market_snapshot = lambda symbol, *a, **k: dict(payloads[symbol])  # type: ignore[assignment]
        out_btc = market_api.get_market_snapshot(fake_req, "BTC-USDT", interval="1h")
        out_nvda = market_api.get_market_snapshot(fake_req, "NVDA", interval="1h")
        evidence["api"] = {
            "BTC-USDT": {
                "allow_formal_signals": out_btc["allow_formal_signals"],
                "served_from_archive": out_btc["served_from_archive"],
                "consistency": out_btc["manifest_consistency"]["status"],
                "rows": out_btc["row_count"],
            },
            "NVDA": {
                "allow_formal_signals": out_nvda["allow_formal_signals"],
                "served_from_archive": out_nvda["served_from_archive"],
                "consistency": out_nvda["manifest_consistency"]["code"],
                "rows": out_nvda["row_count"],
            },
        }
    finally:
        gateway.get_or_fetch_market_snapshot = orig  # type: ignore[assignment]

    if hasattr(real, "_engine"):
        real._engine.dispose()
    out_path = HERE / "s2e_f1_verification_evidence.json"
    out_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    shutil.rmtree(tmp, ignore_errors=True)
    print(
        json.dumps(
            {
                "path": str(out_path),
                "refreshed": {s: (v["consistency_status"], v["served_from_archive"], v["allow_formal_signals"]) for s, v in evidence["refreshed_1h"].items()},
                "nvda": evidence["nvda"],
                "reconcile": {k: evidence["reconcile"][k] for k in ("snapshots", "needs_quarantine_count", "orphan_live_partition_count")},
                "counter": {k: v for k, v in evidence["counterexamples"].items()},
            },
            ensure_ascii=False,
            indent=1,
        )
    )


if __name__ == "__main__":
    main()
