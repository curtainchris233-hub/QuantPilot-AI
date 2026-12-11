"""S2-D2（round 2）独立复核：t20 后的 F1 版本门、旁路写入隔离与历史保留。

不采信 t20 自述/既有断言；真实数据用例自包含（复制 manifest DB + 显式仓库 parquet 根），
反例在临时隔离 store 内构造。只读业务代码，不修改仓库数据。
"""

from __future__ import annotations

import json
import sqlite3
import sys
import types
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd
import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from storage.local_market_store import (
    LocalMarketStore,
    assert_isolated_parquet_root,
    is_shared_parquet_root,
)
from storage.manifest_reconcile import reconcile_snapshots, register_orphan_live_partitions

TARGETS_1H = ("NVDA", "SPY", "0700.HK", "600519.SH", "BTC-USDT")


# ---------------------------------------------------------------------------
# 环境门（S2-F 合并时补）：这些用例断言的是「本机数据湖的真实状态」
# （parquet_snapshot_manifests / historical_bars / r2_local parquet）。
# CI 的干净 checkout 没有数据湖，无湖时显式 skip 并给出原因，不用伪造数据换绿色；
# 有湖时下面的断言仍然严格。见 docs/audit/28 §4。
# ---------------------------------------------------------------------------
_DB_PATH = BACKEND_DIR / "data" / "quantpilot.db"
_PARQUET_ROOT = BACKEND_DIR / "data" / "r2_local" / "market_parquet"


def _local_lake_available() -> bool:
    import os
    import sqlite3

    # 仅用于验证这道门本身：模拟“无湖的 CI”，确认会 skip 而不是伪造通过。
    if os.environ.get("QUANTPILOT_TEST_SIMULATE_NO_LAKE") == "1":
        return False
    if not _DB_PATH.is_file() or not _PARQUET_ROOT.is_dir():
        return False
    try:
        con = sqlite3.connect(str(_DB_PATH))
        try:
            manifests = con.execute("select count(*) from parquet_snapshot_manifests").fetchone()[0]
            bars = con.execute("select count(*) from historical_bars").fetchone()[0]
        finally:
            con.close()
    except Exception:
        return False
    return bool(manifests) and bool(bars)


# S2 CI 门收窄（docs/audit/35）：只给真正依赖本机数据湖的用例打 per-test skip；
# 合成反例/守卫不依赖数据湖，干净 CI 继续运行（t38 G1）。
_requires_local_lake = pytest.mark.skipif(
    not _local_lake_available(),
    reason="需要本机数据湖（parquet_snapshot_manifests + historical_bars + r2_local parquet）；CI 无湖时跳过，见 docs/audit/28 §4",
)


def _business_days(end: date, count: int) -> List[date]:
    days: List[date] = []
    cur = end
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur -= timedelta(days=1)
    return list(reversed(days))


def _daily_bars(days: List[date], *, start: float = 100.0, step: float = 0.002) -> List[Dict[str, Any]]:
    out = []
    price = start
    for i, d in enumerate(days):
        prev = price
        price = round(prev * (1.0 + step), 4)
        out.append(
            {
                "date": d.isoformat(),
                "session_date": d.isoformat(),
                "open": round(prev, 4),
                "high": round(max(prev, price) * 1.003, 4),
                "low": round(min(prev, price) * 0.997, 4),
                "close": price,
                "volume": 1_000_000.0 + i,
                "closed": True,
            }
        )
    return out


def _manifest_rows(store: LocalMarketStore, symbol: str | None = None, interval: str | None = None) -> List[Dict[str, Any]]:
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
            "immutable_snapshot_relpath": r.immutable_snapshot_relpath,
            "partition_files_json": r.partition_files_json,
            "is_latest": r.is_latest,
            "allow_formal_signals": r.allow_formal_signals,
            "quality": r.quality,
        }
        for r in rows
    ]


def _latest(store: LocalMarketStore, symbol: str, interval: str) -> Dict[str, Any]:
    rows = [r for r in _manifest_rows(store, symbol, interval) if r["is_latest"]]
    assert rows
    return rows[-1]


def _fake_request():
    return types.SimpleNamespace(state=types.SimpleNamespace(can_access_private_data=True))


@pytest.fixture(scope="module")
def real_env(tmp_path_factory):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from models.market_manifest import ParquetSnapshotManifest

    tmp = tmp_path_factory.mktemp("s2e2_real_env")
    db_copy = tmp / "quantpilot.db"
    src = sqlite3.connect(str(BACKEND_DIR / "data" / "quantpilot.db"))
    dst = sqlite3.connect(str(db_copy))
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    engine = create_engine(f"sqlite:///{db_copy}")
    ParquetSnapshotManifest.__table__.create(bind=engine, checkfirst=True)
    Session = sessionmaker(bind=engine)
    store = LocalMarketStore(explicit_root=BACKEND_DIR / "data" / "r2_local" / "market_parquet")
    store._open_session = staticmethod(lambda: Session())
    try:
        yield {"store": store, "db_path": db_copy}
    finally:
        engine.dispose()


@pytest.fixture()
def isolated_store(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    user_dir = tmp_path / "s2e2 market workspace"
    user_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("RUNTIME_MODE", "local_research")
    monkeypatch.setenv("ENABLE_SCHEDULER", "false")
    monkeypatch.setenv("QUANTPILOT_USER_DATA_DIR", str(user_dir))

    from models.market_manifest import ParquetSnapshotManifest
    from storage import local_market_store as store_mod

    engine = create_engine(f"sqlite:///{tmp_path / 'manifest.db'}")
    ParquetSnapshotManifest.__table__.create(bind=engine, checkfirst=True)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(store_mod.LocalMarketStore, "_open_session", staticmethod(lambda: Session()))
    store = store_mod.LocalMarketStore()
    store._cleaned_roots.clear()
    try:
        yield store
    finally:
        engine.dispose()


def _rewrite_live(store: LocalMarketStore, interval: str, version: str, *, mutate: bool = False, fetched_at: str | None = None) -> None:
    root = store.resolve_parquet_root()
    files = sorted(root.glob(f"market=*/instrument=*/interval={interval}/source=*/adjustment=*/year=*.parquet"))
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


# ---------------------------------------------------------------------------
# 1) 真实数据：refresh 后 ≥2 条读取 live；formal 由 S2-C 准入决定
# ---------------------------------------------------------------------------
@_requires_local_lake
def test_real_refreshed_1h_at_least_two_serve_live(real_env):
    store = real_env["store"]
    live = []
    formal = []
    for symbol in ("SPY", "0700.HK", "600519.SH", "BTC-USDT"):
        snap = store.query_snapshot(symbol, interval="1h", adjustment="raw")
        assert snap is not None
        manifest = _latest(store, symbol, "1h")
        consistency = snap["manifest_consistency"]
        assert snap["served_from_archive"] is False, symbol
        assert consistency["status"] == "OK", (symbol, consistency)
        assert snap["dataset_version"] == manifest["dataset_version"]
        assert snap["row_count"] == int(manifest["row_count"])
        live.append(symbol)
        if snap["allow_formal_signals"]:
            formal.append(symbol)
    assert len(live) >= 2  # 验收要求的版本门目标
    assert formal == ["BTC-USDT"]  # formal 仍由 S2-C 准入决定，不要求凑数
    for symbol in ("SPY", "0700.HK", "600519.SH"):
        snap = store.query_snapshot(symbol, interval="1h", adjustment="raw")
        assert snap["admission"]["status"] == "WARN"
        assert snap["allow_formal_signals"] is False


@_requires_local_lake
def test_real_nvda_still_archived(real_env):
    store = real_env["store"]
    snap = store.query_snapshot("NVDA", interval="1h", adjustment="raw")
    manifest = _latest(store, "NVDA", "1h")
    assert snap["row_count"] == int(manifest["row_count"]) == 454
    assert snap["served_from_archive"] is True
    assert snap["manifest_consistency"]["code"] == "VERSION_REGRESSION"
    live = store._duckdb_select(
        [store.resolve_parquet_root() / p for p in json.loads(manifest["partition_files_json"])],
        columns=["dataset_version"],
    )
    assert {str(r["dataset_version"]) for r in live} == {snap["manifest_consistency"]["live_version"]}
    assert len(live) == 21
    assert snap["allow_formal_signals"] is False


@_requires_local_lake
def test_real_history_retention_and_isolated_registrations(real_env):
    store = real_env["store"]
    rows = _manifest_rows(store)
    # t21 基线 253；t27 对 19 条 legacy 1h orphan 做真实 refresh 后新增 manifest（只增不减）
    assert len(rows) >= 253
    reports = reconcile_snapshots(store)
    assert reports["needs_quarantine_count"] == 0
    # t21 基线 20；t27 真实 refresh 19 条后剩 1 条（NVDA 1h 故意隔离）。只减不增。
    assert reports["orphan_live_partition_count"] <= 20
    assert reports["legacy_v1_live_orphan_count"] <= 20
    # 归档不删除：v1 归档数量不应低于 t21 基线
    assert reports["v1_archive_files"]["count"] >= 31
    root = store.resolve_parquet_root()
    assert all((root / r["immutable_snapshot_relpath"]).is_file() for r in rows)
    # 5 个标的的 1h 历史仍为 76 条（t17 核验值），未删除
    assert sum(len(_manifest_rows(store, s, "1h")) for s in TARGETS_1H) == 76
    # t20 新增的 4 条隔离登记：ETH/SOL 1h/4h，均为 UNAVAILABLE/formal False
    for symbol in ("ETH-USDT", "SOL-USDT"):
        for interval in ("1h", "4h"):
            m = _latest(store, symbol, interval)
            assert m["quality"] == "UNAVAILABLE"
            assert m["allow_formal_signals"] is False
            snap = store.query_snapshot(symbol, interval=interval, adjustment="raw")
            assert snap["allow_formal_signals"] is False
            assert snap["quality"] == "UNAVAILABLE"
    plan = register_orphan_live_partitions(store=store, report=reports, apply=False)
    assert plan["planned_count"] == 0
    assert all(s["reason"] == "MANIFEST_EXISTS" for s in plan["skipped"])


# ---------------------------------------------------------------------------
# 2) 共享湖写入守卫（pytest 内必须拒绝）
# ---------------------------------------------------------------------------
def test_shared_lake_write_blocked_and_root_guard():
    repo_root = (BACKEND_DIR / "data" / "r2_local").resolve()
    assert is_shared_parquet_root(repo_root) is True
    assert is_shared_parquet_root(BACKEND_DIR / "data" / "r2_local" / "market_parquet") is True
    with pytest.raises(RuntimeError, match="SHARED_PARQUET_ROOT_FORBIDDEN"):
        assert_isolated_parquet_root(repo_root)
    target = repo_root / "should_not_exist.parquet"
    with pytest.raises(RuntimeError, match="TEST_WRITE_TO_SHARED_LAKE_BLOCKED"):
        LocalMarketStore._atomic_write_parquet(target, [])
    assert not target.exists()


def test_register_apply_on_shared_root_requires_flag(monkeypatch):
    # 合成守卫：不依赖数据湖内容，只验证共享湖上的 apply 被拒绝（干净 CI 也应运行）。
    shared_root = BACKEND_DIR / "data" / "r2_local" / "market_parquet"
    store = LocalMarketStore(explicit_root=shared_root)
    monkeypatch.setattr(store, "resolve_parquet_root", lambda: shared_root)
    with pytest.raises(RuntimeError, match="SHARED_PARQUET_ROOT_FORBIDDEN"):
        register_orphan_live_partitions(store=store, report={"orphan_live_partitions": []}, apply=True)


# ---------------------------------------------------------------------------
# 3) F1 版本门：别名 / 内容回归 / 连续旁路写
# ---------------------------------------------------------------------------
def test_alias_same_content_serves_live(isolated_store):
    store = isolated_store
    bars = _daily_bars(_business_days(date(2026, 12, 8), 60))
    store.commit_snapshot(
        symbol="NVDA", raw_bars=bars, interval="1d", source_id="s2e2_verify", adjustment="raw",
        fetched_at_utc="2026-12-09T02:00:00Z",
    )
    bars2 = [dict(b) for b in bars]
    bars2[-1]["close"] = round(float(bars2[-1]["close"]) + 0.5, 4)
    bars2[-1]["high"] = max(float(bars2[-1]["high"]), float(bars2[-1]["close"]))
    second = store.commit_snapshot(
        symbol="NVDA", raw_bars=bars2, interval="1d", source_id="s2e2_verify", adjustment="raw",
        fetched_at_utc="2026-12-10T02:00:00Z", mode="replace",
    )
    _rewrite_live(store, "1d", "v1-aaaaaaaaaaaa", fetched_at="2026-12-11T10:00:00Z")
    snap = store.query_snapshot("NVDA", interval="1d", adjustment="raw", source_id="s2e2_verify")
    assert snap["served_from_archive"] is False
    assert snap["manifest_consistency"]["status"] == "ALIASED_CONTENT_HASH"
    assert snap["manifest_consistency"]["code"] == "CONTENT_HASH_ALIAS"
    assert snap["row_count"] == second["row_count"]
    assert snap["allow_formal_signals"] is True


def test_consecutive_orphan_live_writes_never_served_as_formal(isolated_store):
    store = isolated_store
    bars = _daily_bars(_business_days(date(2026, 12, 8), 60))
    store.commit_snapshot(
        symbol="NVDA", raw_bars=bars, interval="1d", source_id="s2e2_verify", adjustment="raw",
        fetched_at_utc="2026-12-09T02:00:00Z",
    )
    bars2 = [dict(b) for b in bars]
    bars2[-1]["close"] = round(float(bars2[-1]["close"]) + 0.5, 4)
    bars2[-1]["high"] = max(float(bars2[-1]["high"]), float(bars2[-1]["close"]))
    manifest = store.commit_snapshot(
        symbol="NVDA", raw_bars=bars2, interval="1d", source_id="s2e2_verify", adjustment="raw",
        fetched_at_utc="2026-12-10T02:00:00Z", mode="replace",
    )
    # 第一次旁路：内容改变 + 版本 v1 + fetched_at T1
    _rewrite_live(store, "1d", "v1-deadbeef0001", mutate=True, fetched_at="2026-12-11T10:00:00Z")
    first = store.query_snapshot("NVDA", interval="1d", adjustment="raw", source_id="s2e2_verify")
    assert first["served_from_archive"] is True
    # 服务的是 manifest 归档，不是旁路 live；归档本身干净，故 formal 可以仍为 True
    assert first["dataset_version"] == manifest["dataset_version"]
    assert first["manifest_consistency"]["live_version"] != manifest["dataset_version"]
    assert first["row_count"] == manifest["row_count"]
    # 第二次旁路：再次改内容 + 版本 v1 + fetched_at T2
    _rewrite_live(store, "1d", "v1-deadbeef0002", mutate=True, fetched_at="2026-12-11T11:00:00Z")
    second = store.query_snapshot("NVDA", interval="1d", adjustment="raw", source_id="s2e2_verify")
    assert second["served_from_archive"] is True
    assert second["dataset_version"] == manifest["dataset_version"]  # 仍服务归档，不服务旁路
    assert second["manifest_consistency"]["status"] == "MISMATCH"
    assert second["manifest_consistency"]["code"] in ("VERSION_REGRESSION", "CONTENT_HASH_MISMATCH")
    assert second["row_count"] == manifest["row_count"]


def test_overwrite_failure_restores_previous_partition_bytes(isolated_store, monkeypatch):
    store = isolated_store
    bars = _daily_bars(_business_days(date(2026, 12, 8), 40))
    store.commit_snapshot(
        symbol="SPY", raw_bars=bars, interval="1d", source_id="s2e2_verify", adjustment="raw",
        fetched_at_utc="2026-12-09T02:00:00Z",
    )
    root = store.resolve_parquet_root()
    part = sorted(root.glob("market=*/instrument=*/interval=1d/source=*/adjustment=*/year=*.parquet"))[0]
    before = part.read_bytes()
    before_count = len(_manifest_rows(store, "SPY", "1d"))
    orig = store._duckdb_select

    def fake_select(files, columns=None, **kwargs):  # noqa: ANN001
        if columns is not None and list(columns) == ["dataset_version"]:
            raise RuntimeError("forced verify failure")
        return orig(files, columns=columns, **kwargs)

    monkeypatch.setattr(store, "_duckdb_select", fake_select)
    changed = [dict(b) for b in bars]
    changed[-1]["close"] = round(float(changed[-1]["close"]) + 0.75, 4)
    changed[-1]["high"] = max(float(changed[-1]["high"]), float(changed[-1]["close"]))
    with pytest.raises(RuntimeError, match="forced verify failure"):
        store.commit_snapshot(
            symbol="SPY", raw_bars=changed, interval="1d", source_id="s2e2_verify",
            adjustment="raw", fetched_at_utc="2026-12-10T02:00:00Z", mode="replace",
        )
    monkeypatch.setattr(store, "_duckdb_select", orig)
    assert part.read_bytes() == before  # 覆盖写失败后旧分区字节恢复
    assert len(_manifest_rows(store, "SPY", "1d")) == before_count
    assert list(part.parent.glob(".*bak*")) == []


# ---------------------------------------------------------------------------
# 4) orphan 登记：只登记完全无 manifest 的 identity
# ---------------------------------------------------------------------------
def _write_fake_live_partition(root: Path, instrument: str, symbol: str, interval: str, source: str) -> None:
    rows = []
    base = datetime(2026, 12, 1, tzinfo=timezone.utc)
    for i in range(30):
        s = base + timedelta(hours=i)
        e = s + timedelta(hours=1)
        rows.append(
            {
                "date": s.strftime("%Y-%m-%d %H:%M"),
                "session_date": s.strftime("%Y-%m-%d"),
                "bar_start_utc": s.isoformat().replace("+00:00", "Z"),
                "bar_end_utc": e.isoformat().replace("+00:00", "Z"),
                "available_at_utc": e.isoformat().replace("+00:00", "Z"),
                "fetched_at_utc": "2026-12-11T10:00:00Z",
                "instrument_id": instrument,
                "market": "US",
                "symbol": symbol,
                "venue": "NMS",
                "quote_currency": "USD",
                "asset_type": "equity",
                "interval": interval,
                "source_id": source,
                "adjustment": "raw",
                "exchange_timezone": "America/New_York",
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.5,
                "adj_close": 100.5,
                "volume": 1000.0,
                "closed": True,
                "dataset_version": "v1-abcdef123456",
                "quality": "DELAYED",
            }
        )
    part_dir = root / "market=US" / f"instrument={instrument.replace(':', '_')}" / f"interval={interval}" / f"source={source}" / "adjustment=raw"
    part_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows).to_parquet(part_dir / "year=2026.parquet", index=False)


def test_register_orphans_only_for_manifestless_identity(isolated_store):
    store = isolated_store
    _write_fake_live_partition(store.resolve_parquet_root(), "US:NMS:TESTORPH", "TESTORPH", "1h", "s2e2_orphan")
    report = reconcile_snapshots(store)
    orphans = [o for o in report["orphan_live_partitions"] if "TESTORPH" in o["partition"]]
    assert len(orphans) == 1
    plan = register_orphan_live_partitions(store=store, report=report, apply=False)
    assert plan["planned_count"] == 1
    applied = register_orphan_live_partitions(store=store, report=report, apply=True)
    assert applied["registered_count"] == 1
    rows = _manifest_rows(store, "TESTORPH", "1h")
    assert len(rows) == 1
    assert rows[0]["quality"] == "UNAVAILABLE"
    assert rows[0]["allow_formal_signals"] is False
    snap = store.query_snapshot("TESTORPH", interval="1h", adjustment="raw")
    assert snap["allow_formal_signals"] is False
    assert snap["quality"] == "UNAVAILABLE"
    # 已有 manifest 的 identity 不重复登记
    again = register_orphan_live_partitions(store=store, report=reconcile_snapshots(store), apply=False)
    assert again["planned_count"] == 0


# ---------------------------------------------------------------------------
# 5) 接口层：BTC 正式可用、NVDA 归档披露
# ---------------------------------------------------------------------------
@_requires_local_lake
def test_api_refreshed_btc_formal_and_nvda_archive(real_env, monkeypatch):
    import api.market as market_api
    from data_gateway.gateway import gateway

    store = real_env["store"]
    btc = gateway._enrich_snapshot_contract(dict(store.query_snapshot("BTC-USDT", interval="1h", adjustment="raw")), "BTC-USDT", "1h")
    nvda = gateway._enrich_snapshot_contract(dict(store.query_snapshot("NVDA", interval="1h", adjustment="raw")), "NVDA", "1h")
    payloads = {"BTC-USDT": btc, "NVDA": nvda}
    monkeypatch.setattr(gateway, "get_or_fetch_market_snapshot", lambda symbol, *a, **k: dict(payloads[symbol]))
    out_btc = market_api.get_market_snapshot(_fake_request(), "BTC-USDT", interval="1h")
    assert out_btc["allow_formal_signals"] is True
    assert out_btc["served_from_archive"] is False
    out_nvda = market_api.get_market_snapshot(_fake_request(), "NVDA", interval="1h")
    assert out_nvda["allow_formal_signals"] is False
    assert out_nvda["served_from_archive"] is True
    assert out_nvda["manifest_consistency"]["code"] == "VERSION_REGRESSION"
    assert out_nvda["row_count"] == 454
