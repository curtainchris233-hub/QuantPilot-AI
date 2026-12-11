"""S2-D2 (F1) 独立复核：v1 内容别名、版本门、NVDA 归档、历史保留、写入自检。

不采信 t16 自述与既有测试断言；真实数据用例自包含（复制 manifest DB + 显式仓库 parquet 根），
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
from starlette.responses import Response

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from data_gateway.closed_bars import session_alignment_issues
from storage.local_market_store import LocalMarketStore
from storage.manifest_reconcile import reconcile_snapshots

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


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def _business_days(end: date, count: int) -> List[date]:
    days: List[date] = []
    cur = end
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur -= timedelta(days=1)
    return list(reversed(days))


def _daily_bars(days: List[date], *, start: float = 100.0, step: float = 0.002) -> List[Dict[str, Any]]:
    bars: List[Dict[str, Any]] = []
    price = start
    for idx, day in enumerate(days):
        prev = price
        price = round(prev * (1.0 + step), 4)
        bars.append(
            {
                "date": day.isoformat(),
                "session_date": day.isoformat(),
                "open": round(prev, 4),
                "high": round(max(prev, price) * 1.003, 4),
                "low": round(min(prev, price) * 0.997, 4),
                "close": price,
                "volume": 1_000_000.0 + idx,
                "closed": True,
            }
        )
    return bars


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
            "snapshot_sha256": r.snapshot_sha256,
            "immutable_snapshot_relpath": r.immutable_snapshot_relpath,
            "partition_files_json": r.partition_files_json,
            "is_latest": r.is_latest,
            "allow_formal_signals": r.allow_formal_signals,
            "quality": r.quality,
        }
        for r in rows
    ]


def _manifest_latest(store: LocalMarketStore, symbol: str, interval: str) -> Dict[str, Any]:
    rows = [r for r in _manifest_rows(store, symbol, interval) if r["is_latest"]]
    assert rows, f"no latest manifest for {symbol} {interval}"
    return rows[-1]


def _fake_request():
    return types.SimpleNamespace(state=types.SimpleNamespace(can_access_private_data=True))


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(scope="module")
def real_env(tmp_path_factory):
    """Self-contained real store: copied manifest DB + explicit repo parquet root (read-only in tests)."""
    import sqlite3 as _sqlite3

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from models.market_manifest import ParquetSnapshotManifest

    tmp = tmp_path_factory.mktemp("s2e_real_env")
    db_copy = tmp / "quantpilot.db"
    src = _sqlite3.connect(str(BACKEND_DIR / "data" / "quantpilot.db"))
    dst = _sqlite3.connect(str(db_copy))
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

    user_dir = tmp_path / "s2e market workspace"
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


def _rewrite_live_version(store: LocalMarketStore, interval: str, new_version: str, *, mutate_last_close: bool = False) -> None:
    root = store.resolve_parquet_root()
    files = sorted(root.glob(f"market=*/instrument=*/interval={interval}/source=*/adjustment=*/year=*.parquet"))
    assert files, f"no live partition for interval {interval}"
    for path in files:
        df = pd.read_parquet(path)
        df["dataset_version"] = new_version
        if mutate_last_close and len(df):
            idx = df.index[-1]
            df.loc[idx, "close"] = float(df.loc[idx, "close"]) + 1.25
            df.loc[idx, "high"] = max(float(df.loc[idx, "high"]), float(df.loc[idx, "close"]))
        df.to_parquet(path, index=False)


# ---------------------------------------------------------------------------
# 1) 真实数据：refresh 后读取 live / formal 矩阵
# ---------------------------------------------------------------------------
@_requires_local_lake
def test_refreshed_1h_series_serve_live_and_record_formal_status(real_env):
    store = real_env["store"]
    served_live = 0
    formal_symbols = []
    for symbol in ("SPY", "0700.HK", "600519.SH", "BTC-USDT"):
        snap = store.query_snapshot(symbol, interval="1h", adjustment="raw")
        assert snap is not None, symbol
        manifest = _manifest_latest(store, symbol, "1h")
        consistency = snap["manifest_consistency"]
        assert snap["served_from_archive"] is False, symbol
        assert consistency["status"] == "OK", (symbol, consistency)
        assert snap["dataset_version"] == manifest["dataset_version"], symbol
        assert snap["row_count"] == int(manifest["row_count"]), symbol
        assert consistency["live_versions"] == [manifest["dataset_version"]], (symbol, consistency)
        served_live += 1
        if snap["allow_formal_signals"]:
            formal_symbols.append(symbol)
    assert served_live == 4  # F1 版本门不再拦截正常 refresh
    # 实测的 formal 事实：只有 BTC 1h 通过（其余被 S2-C 时段准入判 WARN）
    assert formal_symbols == ["BTC-USDT"]
    btc = store.query_snapshot("BTC-USDT", interval="1h", adjustment="raw")
    assert btc["admission"]["status"] == "OK"
    for symbol in ("SPY", "0700.HK", "600519.SH"):
        snap = store.query_snapshot(symbol, interval="1h", adjustment="raw")
        assert snap["admission"]["status"] == "WARN", symbol
        assert snap["allow_formal_signals"] is False, symbol


@_requires_local_lake
def test_nvda_1h_still_serves_archive_and_bad_live_not_used(real_env):
    store = real_env["store"]
    snap = store.query_snapshot("NVDA", interval="1h", adjustment="raw")
    manifest = _manifest_latest(store, "NVDA", "1h")
    assert snap["row_count"] == int(manifest["row_count"]) == 454
    assert snap["served_from_archive"] is True
    assert snap["allow_formal_signals"] is False
    consistency = snap["manifest_consistency"]
    assert consistency["status"] == "MISMATCH"
    assert consistency["code"] == "VERSION_REGRESSION"
    assert consistency["live_version"].startswith("v1-")
    live_rows = store._duckdb_select(
        [store.resolve_parquet_root() / p for p in json.loads(manifest["partition_files_json"])],
        columns=["date", "dataset_version"],
    )
    assert len(live_rows) == 21
    assert {str(r["dataset_version"]) for r in live_rows} == {consistency["live_version"]}


@_requires_local_lake
def test_history_not_deleted_and_orphans_reported(real_env):
    store = real_env["store"]
    rows = _manifest_rows(store)
    assert len(rows) >= 240
    root = store.resolve_parquet_root()
    missing = [r for r in rows if not (root / r["immutable_snapshot_relpath"]).is_file()]
    assert missing == []
    # 关键历史版本仍保留
    versions = {(r["symbol"], r["interval"], r["dataset_version"]) for r in rows}
    for expected in (
        ("NVDA", "1h", "v8-59b06f3b0e8a"),
        ("SPY", "1h", "v9-b38482bddbcb"),
        ("0700.HK", "1h", "v20-191a40a71ff0"),
        ("600519.SH", "1h", "v18-36c083773688"),
        ("BTC-USDT", "1h", "v16-9e43b5db59ca"),
    ):
        assert expected in versions, expected
    report = reconcile_snapshots(store)
    assert report["needs_quarantine_count"] == 0
    assert report["non_ok_with_formal"] == [] if "non_ok_with_formal" in report else all(
        s["verdict"] == "OK" or not s["allow_formal_signals"] for s in report["snapshots"]
    )
    orphan = report["orphan_live_partitions"]
    assert 1 <= len(orphan) <= 28
    assert all((root / o["partition"]).is_dir() for o in orphan)
    # 对账模块只报告/降级，不删除
    src = (BACKEND_DIR / "storage" / "manifest_reconcile.py").read_text(encoding="utf-8")
    assert ".unlink(" not in src


# ---------------------------------------------------------------------------
# 2) 反例 A：同内容、不同计数器 → 别名，服务 live（不放宽到不同内容）
# ---------------------------------------------------------------------------
def test_same_content_alias_serves_live_and_enters_formal(isolated_store):
    store = isolated_store
    bars = _daily_bars(_business_days(date(2026, 12, 8), 60))
    store.commit_snapshot(
        symbol="NVDA", raw_bars=bars, interval="1d", source_id="s2e_verify", adjustment="raw",
        fetched_at_utc="2026-12-09T02:00:00Z",
    )
    bars2 = [dict(b) for b in bars]
    bars2[-1]["close"] = round(float(bars2[-1]["close"]) + 0.5, 4)
    bars2[-1]["high"] = max(float(bars2[-1]["high"]), float(bars2[-1]["close"]))
    second = store.commit_snapshot(
        symbol="NVDA", raw_bars=bars2, interval="1d", source_id="s2e_verify",
        adjustment="raw", fetched_at_utc="2026-12-10T02:00:00Z", mode="replace",
    )
    assert str(second["dataset_version"]).startswith("v2-")
    # 内容未变，只把计数器改成 legacy v1
    _rewrite_live_version(store, "1d", "v1-aaaaaaaaaaaa")
    snap = store.query_snapshot("NVDA", interval="1d", adjustment="raw", source_id="s2e_verify")
    assert snap["served_from_archive"] is False
    assert snap["manifest_consistency"]["status"] == "ALIASED_CONTENT_HASH"
    assert snap["manifest_consistency"]["code"] == "CONTENT_HASH_ALIAS"
    assert snap["row_count"] == second["row_count"]
    assert snap["admission"]["status"] == "OK"
    assert snap["allow_formal_signals"] is True  # 干净日线经别名后仍可正式使用


# ---------------------------------------------------------------------------
# 3) 反例 B：内容不同 + 版本回退 → 仍回退归档（防护没有放宽）
# ---------------------------------------------------------------------------
def test_content_change_with_rollback_version_still_falls_back(isolated_store):
    store = isolated_store
    bars = _daily_bars(_business_days(date(2026, 12, 8), 60))
    store.commit_snapshot(
        symbol="NVDA", raw_bars=bars, interval="1d", source_id="s2e_verify", adjustment="raw",
        fetched_at_utc="2026-12-09T02:00:00Z",
    )
    bars2 = [dict(b) for b in bars]
    bars2[-1]["close"] = round(float(bars2[-1]["close"]) + 0.5, 4)
    bars2[-1]["high"] = max(float(bars2[-1]["high"]), float(bars2[-1]["close"]))
    second = store.commit_snapshot(
        symbol="NVDA", raw_bars=bars2, interval="1d", source_id="s2e_verify", adjustment="raw",
        fetched_at_utc="2026-12-10T02:00:00Z", mode="replace",
    )
    _rewrite_live_version(store, "1d", "v1-deadbeef0002", mutate_last_close=True)
    snap = store.query_snapshot("NVDA", interval="1d", adjustment="raw", source_id="s2e_verify")
    assert snap["served_from_archive"] is True
    assert snap["manifest_consistency"]["status"] == "MISMATCH"
    assert snap["manifest_consistency"]["code"] in ("VERSION_REGRESSION", "CONTENT_HASH_MISMATCH")
    assert snap["row_count"] == second["row_count"]


# ---------------------------------------------------------------------------
# 4) 多年度分区：旧年份保留旧版本不应误判回归
# ---------------------------------------------------------------------------
def test_multi_year_partitions_do_not_false_positive(isolated_store):
    store = isolated_store
    days = _business_days(date(2026, 1, 9), 8) + [date(2025, 12, 30), date(2025, 12, 31)]
    days = sorted(set(days))
    bars = _daily_bars(days)
    store.commit_snapshot(
        symbol="SPY", raw_bars=bars, interval="1d", source_id="s2e_verify", adjustment="raw",
        fetched_at_utc="2026-01-10T02:00:00Z",
    )
    refreshed = store.commit_snapshot(
        symbol="SPY", raw_bars=_daily_bars([date(2026, 1, 12)], start=float(bars[-1]["close"])),
        interval="1d", source_id="s2e_verify", adjustment="raw",
        fetched_at_utc="2026-01-13T02:00:00Z", mode="merge",
    )
    assert str(refreshed["dataset_version"]).startswith("v2-")
    snap = store.query_snapshot("SPY", interval="1d", adjustment="raw", source_id="s2e_verify")
    consistency = snap["manifest_consistency"]
    assert consistency["status"] == "OK", consistency
    assert snap["served_from_archive"] is False
    assert len(consistency["live_versions"]) >= 2  # 2025 年旧版本 + 2026 年新版本
    assert refreshed["dataset_version"] in consistency["live_versions"]


# ---------------------------------------------------------------------------
# 5) 写入自检：live 回读版本不一致时失败且不登记 manifest
# ---------------------------------------------------------------------------
def test_write_selfcheck_fails_on_divergent_live(isolated_store, monkeypatch):
    store = isolated_store
    bars = _daily_bars(_business_days(date(2026, 12, 8), 40))
    store.commit_snapshot(
        symbol="SPY", raw_bars=bars, interval="1d", source_id="s2e_verify", adjustment="raw",
        fetched_at_utc="2026-12-09T02:00:00Z",
    )
    before = len(_manifest_rows(store, "SPY", "1d"))
    orig = store._duckdb_select

    def fake_select(files, columns=None, **kwargs):  # noqa: ANN001
        rows = orig(files, columns=columns, **kwargs)
        if columns is not None and list(columns) == ["dataset_version"]:
            return [{"dataset_version": "v99-tampered"} for _ in (rows or [1])]
        return rows

    monkeypatch.setattr(store, "_duckdb_select", fake_select)
    changed = [dict(b) for b in bars]
    changed[-1]["close"] = round(float(changed[-1]["close"]) + 0.5, 4)
    changed[-1]["high"] = max(float(changed[-1]["high"]), float(changed[-1]["close"]))
    with pytest.raises(RuntimeError, match="LIVE_VERSION_MISMATCH"):
        store.commit_snapshot(
            symbol="SPY", raw_bars=changed, interval="1d", source_id="s2e_verify",
            adjustment="raw", fetched_at_utc="2026-12-10T02:00:00Z", mode="replace",
        )
    after = len(_manifest_rows(store, "SPY", "1d"))
    assert after == before  # 失败不新增 manifest


# ---------------------------------------------------------------------------
# 6) 真实 v1 写入来源：应用代码统一，但共享 parquet 根仍出现无 manifest 的 v1 归档
# ---------------------------------------------------------------------------
@_requires_local_lake
def test_v1_writer_is_not_application_code_but_offpath_artifact_exists(real_env):
    store = real_env["store"]
    # 应用写路径唯一：只有 local_market_store.py 写入 parquet，且版本号取 max+1
    offenders = []
    for path in (BACKEND_DIR).rglob("*.py"):
        if ".venv" in path.parts or "tests" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        if "to_parquet(" in text or "_atomic_write_parquet(" in text:
            offenders.append(path.name)
    assert offenders == ["local_market_store.py"], offenders
    src = (BACKEND_DIR / "storage" / "local_market_store.py").read_text(encoding="utf-8")
    assert 'dataset_version = f"v{next_ver_num}-{snap_sha[:12]}"' in src

    # 但仓库共享 parquet 根里存在 v1 归档无 manifest 记录（外部/旁路写入的痕迹）
    link = store.query_snapshot("NVDA", interval="1h", adjustment="raw")["manifest_consistency"]
    live_version = link["live_version"]
    assert live_version.startswith("v1-")
    rows = _manifest_rows(store, "NVDA", "1h")
    assert all(r["dataset_version"] != live_version for r in rows)
    archive = store.resolve_parquet_root() / "_snapshots" / f"US_NMS_NVDA__1h__x__raw__{live_version}.parquet"
    # 归档文件名包含 source 段；用 glob 匹配版本后缀
    matches = list((store.resolve_parquet_root() / "_snapshots").glob(f"*NVDA__1h__*{live_version}.parquet"))
    assert matches, "live v1 version has no archive file"


# ---------------------------------------------------------------------------
# 7) 接口层：BTC 正式可用、NVDA 仍归档披露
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
    assert out_btc["manifest_consistency"]["status"] == "OK"
    out_nvda = market_api.get_market_snapshot(_fake_request(), "NVDA", interval="1h")
    assert out_nvda["allow_formal_signals"] is False
    assert out_nvda["served_from_archive"] is True
    assert out_nvda["manifest_consistency"]["code"] == "VERSION_REGRESSION"
    assert out_nvda["row_count"] == 454
