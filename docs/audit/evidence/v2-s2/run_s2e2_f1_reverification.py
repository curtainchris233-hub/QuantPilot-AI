#!/usr/bin/env python3
"""S2-D2 round-2 (t21) independent evidence — read-only.

Records SHA, real refreshed 1h matrix, NVDA archive-vs-live, history/orphan retention,
t20 registration state, and isolated counterexamples (alias / consecutive side writes /
overwrite rollback / orphan registration). Writes only this JSON; no product data changes.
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

from storage.local_market_store import (  # noqa: E402
    LocalMarketStore,
    assert_isolated_parquet_root,
    is_shared_parquet_root,
)
from storage.manifest_reconcile import reconcile_snapshots, register_orphan_live_partitions  # noqa: E402

NOW = datetime.now(timezone.utc)
KEY_FILES = (
    "backend/storage/local_market_store.py",
    "backend/storage/manifest_reconcile.py",
    "backend/data_gateway/series_admission.py",
    "backend/data_gateway/closed_bars.py",
    "backend/tests/test_s2c_data_admission.py",
    "backend/tests/test_s2d_independent_verification.py",
    "backend/tests/test_s2e_f1_independent_verification.py",
    "backend/tests/test_s2e2_f1_reverification.py",
    "docs/audit/26_V2.1_S2_data_fix.md",
)


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def make_store(db_path: Path, root: Path) -> LocalMarketStore:
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from models.market_manifest import ParquetSnapshotManifest

    engine = create_engine(f"sqlite:///{db_path}")
    ParquetSnapshotManifest.__table__.create(bind=engine, checkfirst=True)
    Session = sessionmaker(bind=engine)
    store = LocalMarketStore(explicit_root=root)
    store._open_session = staticmethod(lambda: Session())  # type: ignore[assignment]
    store._engine = engine  # type: ignore[attr-defined]
    return store


def business_days(end: date, n: int) -> List[date]:
    out: List[date] = []
    cur = end
    while len(out) < n:
        if cur.weekday() < 5:
            out.append(cur)
        cur -= timedelta(days=1)
    return list(reversed(out))


def daily_bars(days: List[date]) -> List[Dict[str, Any]]:
    out = []
    price = 100.0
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


def manifests(store: LocalMarketStore, symbol: str | None = None, interval: str | None = None) -> List[Dict[str, Any]]:
    from models.market_manifest import ParquetSnapshotManifest

    db = store._open_session()
    try:
        q = db.query(ParquetSnapshotManifest)
        if symbol:
            q = q.filter(ParquetSnapshotManifest.symbol == symbol)
        if interval:
            q = q.filter(ParquetSnapshotManifest.interval == interval)
        rows = q.order_by(ParquetSnapshotManifest.id.asc()).all()
    finally:
        db.close()
    return [
        {
            "snapshot_id": r.snapshot_id,
            "symbol": r.symbol,
            "interval": r.interval,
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


def latest(store: LocalMarketStore, symbol: str, interval: str) -> Dict[str, Any]:
    rows = [m for m in manifests(store, symbol, interval) if m["is_latest"]]
    assert rows
    return rows[-1]


def rewrite_live(store: LocalMarketStore, interval: str, version: str, *, mutate: bool = False, fetched_at: str | None = None) -> None:
    import pandas as pd

    files = sorted(store.resolve_parquet_root().glob(f"market=*/instrument=*/interval={interval}/source=*/adjustment=*/year=*.parquet"))
    assert files
    for path in files:
        df = pd.read_parquet(path)
        df["dataset_version"] = version
        if fetched_at:
            df["fetched_at_utc"] = fetched_at
        if mutate and len(df):
            idx = df.index[-1]
            df.loc[idx, "close"] = float(df.loc[idx, "close"]) + 1.25
            df.loc[idx, "high"] = max(float(df.loc[idx, "high"]), float(df.loc[idx, "close"]))
        df.to_parquet(path, index=False)


def write_fake_live(root: Path, instrument: str, symbol: str, source: str) -> None:
    import pandas as pd

    rows = []
    base = datetime(2026, 12, 1, tzinfo=timezone.utc)
    for i in range(30):
        s = base + timedelta(hours=i)
        e = s + timedelta(hours=1)
        rows.append(
            {
                "date": s.strftime("%Y-%m-%d %H:%M"),
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.5,
                "adj_close": 100.5,
                "volume": 1000.0,
                "instrument_id": instrument,
                "market": "US",
                "symbol": symbol,
                "venue": "NMS",
                "quote_currency": "USD",
                "asset_type": "equity",
                "interval": "1h",
                "source_id": source,
                "adjustment": "raw",
                "exchange_timezone": "America/New_York",
                "session_date": s.strftime("%Y-%m-%d"),
                "bar_start_utc": s.isoformat().replace("+00:00", "Z"),
                "bar_end_utc": e.isoformat().replace("+00:00", "Z"),
                "available_at_utc": e.isoformat().replace("+00:00", "Z"),
                "fetched_at_utc": "2026-12-11T10:00:00Z",
                "closed": True,
                "quality": "DELAYED",
                "dataset_version": "v1-abcdef123456",
            }
        )
    part = root / "market=US" / f"instrument={instrument.replace(':', '_')}" / "interval=1h" / f"source={source}" / "adjustment=raw"
    part.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_parquet(part / "year=2026.parquet", index=False)


def main() -> None:
    tmp = HERE / ".s2e2_tmp"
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
        "registration": {},
        "counterexamples": {},
        "api": {},
    }

    for symbol in ("SPY", "0700.HK", "600519.SH", "BTC-USDT", "NVDA"):
        snap = real.query_snapshot(symbol, interval="1h", adjustment="raw")
        m = latest(real, symbol, "1h")
        mc = snap.get("manifest_consistency") or {}
        ad = snap.get("admission") or {}
        evidence["refreshed_1h"][symbol] = {
            "rows": snap.get("row_count"),
            "manifest_rows": m["row_count"],
            "dataset_version": snap.get("dataset_version"),
            "manifest_version": m["dataset_version"],
            "served_from_archive": snap.get("served_from_archive"),
            "consistency": mc.get("status"),
            "code": mc.get("code"),
            "live_versions": mc.get("live_versions"),
            "admission": ad.get("status"),
            "reason_codes": ad.get("reason_codes"),
            "allow_formal_signals": snap.get("allow_formal_signals"),
            "quality": snap.get("quality"),
        }

    nvda = evidence["refreshed_1h"]["NVDA"]
    live_rows = real._duckdb_select(
        [real.resolve_parquet_root() / p for p in json.loads(latest(real, "NVDA", "1h")["partition_files_json"])],
        columns=["date", "dataset_version", "fetched_at_utc"],
    )
    evidence["nvda"] = {
        "served_rows": nvda["rows"],
        "served_from_archive": nvda["served_from_archive"],
        "code": nvda["code"],
        "live_version": nvda["live_versions"][0] if nvda["live_versions"] else None,
        "live_rows": len(live_rows),
        "live_fetched_at": sorted({str(r["fetched_at_utc"]) for r in live_rows})[:3],
        "live_version_in_manifest": any(m["dataset_version"] == (nvda["live_versions"] or [None])[0] for m in manifests(real, "NVDA", "1h")),
        "allow_formal_signals": nvda["allow_formal_signals"],
    }

    all_rows: List[Dict[str, Any]] = []
    for symbol in ("NVDA", "SPY", "0700.HK", "600519.SH", "BTC-USDT"):
        all_rows.extend(manifests(real, symbol, "1h"))
    root = real.resolve_parquet_root()
    evidence["history"] = {
        "manifest_count_all": len(manifests(real)),
        "manifest_rows_5_targets_1h": len(all_rows),
        "missing_archive_files": [r["dataset_version"] for r in manifests(real) if not (root / r["immutable_snapshot_relpath"]).is_file()],
        "version_counts_1h": {s: len(manifests(real, s, "1h")) for s in ("NVDA", "SPY", "0700.HK", "600519.SH", "BTC-USDT")},
        "new_isolated_registrations": [
            {k: m[k] for k in ("symbol", "interval", "dataset_version", "quality", "allow_formal_signals")}
            for s in ("ETH-USDT", "SOL-USDT")
            for iv in ("1h", "4h")
            for m in [latest(real, s, iv)]
        ],
    }

    report = reconcile_snapshots(real)
    evidence["reconcile"] = {
        "snapshots": len(report["snapshots"]),
        "needs_quarantine_count": report["needs_quarantine_count"],
        "orphan_live_partition_count": report["orphan_live_partition_count"],
        "legacy_v1_live_orphan_count": report["legacy_v1_live_orphan_count"],
        "v1_archive_count": report["v1_archive_files"]["count"],
        "v1_archive_newest": report["v1_archive_files"]["newest_mtime_utc"],
        "non_ok_with_formal": [
            {"symbol": s["symbol"], "interval": s["interval"], "verdict": s["verdict"]}
            for s in report["snapshots"]
            if s["verdict"] != "OK" and s["allow_formal_signals"]
        ],
    }
    plan = register_orphan_live_partitions(store=real, report=report, apply=False)
    evidence["registration"] = {
        "planned_count": plan["planned_count"],
        "registered_count": plan["registered_count"],
        "skipped_reasons": sorted({s["reason"] for s in plan["skipped"]}),
        "shared_root_apply_blocked": False,
    }
    try:
        register_orphan_live_partitions(store=real, report={"orphan_live_partitions": []}, apply=True)
    except RuntimeError as exc:
        evidence["registration"]["shared_root_apply_blocked"] = "SHARED_PARQUET_ROOT_FORBIDDEN" in str(exc)
    evidence["registration"]["shared_root_detected"] = bool(is_shared_parquet_root(root))
    try:
        assert_isolated_parquet_root(root)
        evidence["registration"]["assert_isolated_raises_on_shared"] = False
    except RuntimeError:
        evidence["registration"]["assert_isolated_raises_on_shared"] = True

    # isolated counterexamples
    iso_db = tmp / "iso.db"
    iso_root = tmp / "iso_parquet"
    iso_root.mkdir(parents=True, exist_ok=True)
    iso = make_store(iso_db, iso_root)
    try:
        bars = daily_bars(business_days(date(2026, 12, 8), 60))
        iso.commit_snapshot(
            symbol="NVDA", raw_bars=bars, interval="1d", source_id="s2e2_verify", adjustment="raw",
            fetched_at_utc="2026-12-09T02:00:00Z",
        )
        bars2 = [dict(b) for b in bars]
        bars2[-1]["close"] = round(float(bars2[-1]["close"]) + 0.5, 4)
        bars2[-1]["high"] = max(float(bars2[-1]["high"]), float(bars2[-1]["close"]))
        second = iso.commit_snapshot(
            symbol="NVDA", raw_bars=bars2, interval="1d", source_id="s2e2_verify", adjustment="raw",
            fetched_at_utc="2026-12-10T02:00:00Z", mode="replace",
        )
        rewrite_live(iso, "1d", "v1-aaaaaaaaaaaa", fetched_at="2026-12-11T10:00:00Z")
        alias = iso.query_snapshot("NVDA", interval="1d", adjustment="raw", source_id="s2e2_verify")
        evidence["counterexamples"]["alias_same_content"] = {
            "manifest_version": second["dataset_version"],
            "served_from_archive": alias["served_from_archive"],
            "consistency": alias["manifest_consistency"]["status"],
            "code": alias["manifest_consistency"]["code"],
            "rows": alias["row_count"],
            "allow_formal_signals": alias["allow_formal_signals"],
        }
        rewrite_live(iso, "1d", "v1-deadbeef0001", mutate=True, fetched_at="2026-12-11T10:30:00Z")
        first_bad = iso.query_snapshot("NVDA", interval="1d", adjustment="raw", source_id="s2e2_verify")
        rewrite_live(iso, "1d", "v1-deadbeef0002", mutate=True, fetched_at="2026-12-11T11:00:00Z")
        second_bad = iso.query_snapshot("NVDA", interval="1d", adjustment="raw", source_id="s2e2_verify")
        evidence["counterexamples"]["consecutive_side_writes"] = {
            "first": {"archive": first_bad["served_from_archive"], "version": first_bad["dataset_version"], "code": first_bad["manifest_consistency"]["code"]},
            "second": {"archive": second_bad["served_from_archive"], "version": second_bad["dataset_version"], "code": second_bad["manifest_consistency"]["code"]},
            "manifest_version": second["dataset_version"],
        }

        # overwrite rollback
        store2 = iso
        b = daily_bars(business_days(date(2026, 12, 8), 40))
        store2.commit_snapshot(
            symbol="SPY", raw_bars=b, interval="1d", source_id="s2e2_verify", adjustment="raw",
            fetched_at_utc="2026-12-09T02:00:00Z",
        )
        part = sorted(iso_root.glob("market=*/instrument=*/interval=1d/source=*/adjustment=*/year=*.parquet"))[0]
        before_bytes = part.read_bytes()
        orig = store2._duckdb_select

        def fake(files, columns=None, **kwargs):  # noqa: ANN001
            if columns is not None and list(columns) == ["dataset_version"]:
                raise RuntimeError("forced verify failure")
            return orig(files, columns=columns, **kwargs)

        store2._duckdb_select = fake  # type: ignore[assignment]
        raised = None
        try:
            changed = [dict(x) for x in b]
            changed[-1]["close"] = round(float(changed[-1]["close"]) + 0.75, 4)
            changed[-1]["high"] = max(float(changed[-1]["high"]), float(changed[-1]["close"]))
            store2.commit_snapshot(
                symbol="SPY", raw_bars=changed, interval="1d", source_id="s2e2_verify",
                adjustment="raw", fetched_at_utc="2026-12-10T02:00:00Z", mode="replace",
            )
        except Exception as exc:  # noqa: BLE001
            raised = f"{type(exc).__name__}:{exc}"
        finally:
            store2._duckdb_select = orig  # type: ignore[assignment]
        evidence["counterexamples"]["overwrite_rollback"] = {
            "raised": raised,
            "bytes_restored": part.read_bytes() == before_bytes,
            "backup_files_left": len(list(part.parent.glob(".*bak*"))),
        }

        # orphan registration
        write_fake_live(iso_root, "US:NMS:TESTORPH", "TESTORPH", "s2e2_orphan")
        rep2 = reconcile_snapshots(iso)
        plan2 = register_orphan_live_partitions(store=iso, report=rep2, apply=True)
        evidence["counterexamples"]["orphan_registration"] = {
            "planned": plan2["planned_count"],
            "registered": plan2["registered_count"],
            "manifest": [
                {k: m[k] for k in ("symbol", "interval", "quality", "allow_formal_signals")}
                for m in manifests(iso, "TESTORPH", "1h")
            ],
        }
    finally:
        if hasattr(iso, "_engine"):
            iso._engine.dispose()  # type: ignore[attr-defined]

    # API mapping with real payloads
    import api.market as market_api
    from data_gateway.gateway import gateway

    fake_req = types.SimpleNamespace(state=types.SimpleNamespace(can_access_private_data=True))
    payloads = {
        "BTC-USDT": gateway._enrich_snapshot_contract(dict(real.query_snapshot("BTC-USDT", interval="1h", adjustment="raw")), "BTC-USDT", "1h"),
        "NVDA": gateway._enrich_snapshot_contract(dict(real.query_snapshot("NVDA", interval="1h", adjustment="raw")), "NVDA", "1h"),
    }
    orig = gateway.get_or_fetch_market_snapshot
    try:
        gateway.get_or_fetch_market_snapshot = lambda symbol, *a, **k: dict(payloads[symbol])  # type: ignore[assignment]
        btc = market_api.get_market_snapshot(fake_req, "BTC-USDT", interval="1h")
        nvda_out = market_api.get_market_snapshot(fake_req, "NVDA", interval="1h")
        evidence["api"] = {
            "BTC-USDT": {"formal": btc["allow_formal_signals"], "archive": btc["served_from_archive"], "consistency": btc["manifest_consistency"]["status"], "rows": btc["row_count"]},
            "NVDA": {"formal": nvda_out["allow_formal_signals"], "archive": nvda_out["served_from_archive"], "code": nvda_out["manifest_consistency"]["code"], "rows": nvda_out["row_count"]},
        }
    finally:
        gateway.get_or_fetch_market_snapshot = orig  # type: ignore[assignment]

    if hasattr(real, "_engine"):
        real._engine.dispose()  # type: ignore[attr-defined]
    out = HERE / "s2e2_f1_reverification_evidence.json"
    out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    shutil.rmtree(tmp, ignore_errors=True)
    print(json.dumps({
        "path": str(out),
        "refreshed_live": [s for s, v in evidence["refreshed_1h"].items() if v["served_from_archive"] is False],
        "formal": [s for s, v in evidence["refreshed_1h"].items() if v["allow_formal_signals"]],
        "nvda": evidence["nvda"],
        "history": evidence["history"],
        "reconcile": evidence["reconcile"],
        "registration": evidence["registration"],
        "counter": evidence["counterexamples"],
        "api": evidence["api"],
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
