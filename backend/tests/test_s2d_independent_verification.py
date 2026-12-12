"""S2-D 独立验证：数据准入、manifest 对账、1d 新鲜度与闭合口径（不采信 S2-C 测试）。

独立实现要点：
- 真实数据直接读本机数据湖（`local_market_store.query_snapshot`），不依赖 S2-C 的测试断言；
- 三类反例自行构造：日线冒充 4h、未来 bar 标 closed=True、manifest 版本回退/无记录；
- 1d 新鲜度的期望值用 `exchange_calendars` 独立重算，再与 `freshness_for_bars` 对比；
- 接口层用真实快照 payload 调 `api.market` 处理函数，验证 422/披露字段；
- 不修改任何业务代码；隔离 store 只写临时目录。
"""

from __future__ import annotations

import json
import sys
import types
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

import pandas as pd
import pytest
from exchange_calendars import get_calendar
from starlette.responses import Response

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from data_gateway.closed_bars import (
    annotate_closed_flags,
    freshness_for_bars,
    select_closed_bars,
    session_alignment_issues,
)
from data_gateway.series_admission import (
    evaluate_series_admission,
    formal_eligible_bars,
)
from storage.local_market_store import LocalMarketStore
from storage.manifest_reconcile import reconcile_snapshots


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
# S2-F 复核补丁：这两个反例依赖“最后一根 bar 还没收盘”。原先用 datetime.now()，
# 周末（now.date() 回退到周五）或工作日 21:00Z 之后，周五的 16:00 NY 早已收盘，
# 反例会假红。这里固定成"周三 12:00Z（美东 07:00，当天 21:00Z 收盘前）"的确定时钟，
# 断言与产品准入逻辑都不改；真实时钟的行为由其它固定 now_utc 的用例覆盖。
_FORMING_TAIL_NOW = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)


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
                "volume": 2_000_000.0 + idx,
                "closed": True,
            }
        )
    return bars


def _hour_bars(day: date, times: List[str], tz: str, *, volume: float = 1000.0) -> List[Dict[str, Any]]:
    out = []
    zone = ZoneInfo(tz)
    for hhmm in times:
        local = datetime.fromisoformat(f"{day.isoformat()} {hhmm}").replace(tzinfo=zone)
        end = local + timedelta(hours=1)
        out.append(
            {
                "date": f"{day.isoformat()} {hhmm}",
                "session_date": day.isoformat(),
                "bar_start_utc": local.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                "bar_end_utc": end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                "available_at_utc": end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                "exchange_timezone": tz,
                "open": 100.0,
                "high": 101.0,
                "low": 99.5,
                "close": 100.5,
                "volume": volume,
                "closed": True,
            }
        )
    return out


def _db_bars(symbol: str, db_path: Path | None = None) -> List[Dict[str, Any]]:
    import sqlite3

    con = sqlite3.connect(str(db_path or (BACKEND_DIR / "data" / "quantpilot.db")))
    con.row_factory = sqlite3.Row
    try:
        rows = [dict(r) for r in con.execute(
            "select date, open, high, low, close, volume, is_closed from historical_bars where symbol=? order by date",
            (symbol,),
        )]
    finally:
        con.close()
    for r in rows:
        r["closed"] = bool(r.pop("is_closed"))
    return rows


def _manifest_row(store: LocalMarketStore, symbol: str, interval: str, adjustment: str = "raw") -> Dict[str, Any]:
    db = store._open_session()
    try:
        from models.market_manifest import ParquetSnapshotManifest

        row = (
            db.query(ParquetSnapshotManifest)
            .filter(
                ParquetSnapshotManifest.symbol == symbol,
                ParquetSnapshotManifest.interval == interval,
                ParquetSnapshotManifest.adjustment == adjustment,
                ParquetSnapshotManifest.is_latest.is_(True),
            )
            .order_by(ParquetSnapshotManifest.id.desc())
            .first()
        )
    finally:
        db.close()
    assert row is not None, f"manifest missing for {symbol} {interval}"
    return {
        "dataset_version": row.dataset_version,
        "row_count": row.row_count,
        "bar_start_utc": row.bar_start_utc,
        "bar_end_utc": row.bar_end_utc,
        "adjustment": row.adjustment,
        "quality": row.quality,
        "allow_formal_signals": row.allow_formal_signals,
        "is_latest": row.is_latest,
        "partition_files_json": row.partition_files_json,
        "immutable_snapshot_relpath": row.immutable_snapshot_relpath,
    }


def _expected_last_closed(market: str, now: datetime) -> date:
    """Independent calendar calculation (not importing data_gateway.freshness)."""
    if market == "CRYPTO":
        # a UTC day D closes at D+1 00:00Z, so the last fully closed day is yesterday
        return (now.astimezone(timezone.utc) - timedelta(days=1)).date()
    cal = get_calendar({"US": "XNYS", "HK": "XHKG", "CN": "XSHG"}[market])
    sessions = cal.sessions_in_range(
        (now.astimezone(timezone.utc) - timedelta(days=40)).date().isoformat(),
        now.astimezone(timezone.utc).date().isoformat(),
    )
    closed = []
    for s in sessions:
        close_utc = cal.session_close(s).to_pydatetime().astimezone(timezone.utc)
        if close_utc <= now:
            closed.append(s.date())
    assert closed, "no closed session found"
    return max(closed)


def _expected_missed_sessions(market: str, actual: date, expected: date) -> int:
    if actual >= expected:
        return 0
    if market == "CRYPTO":
        return (expected - actual).days
    cal = get_calendar({"US": "XNYS", "HK": "XHKG", "CN": "XSHG"}[market])
    sessions = cal.sessions_in_range(actual.isoformat(), expected.isoformat())
    return max(0, len(sessions) - 1)


def _expected_intraday_latest_date(market: str, now: datetime) -> date:
    """During an open session the latest closed intraday bar is today, not yesterday's close."""
    if market == "CRYPTO":
        return now.astimezone(timezone.utc).date()
    cal = get_calendar({"US": "XNYS", "HK": "XHKG", "CN": "XSHG"}[market])
    sessions = cal.sessions_in_range(
        (now.astimezone(timezone.utc) - timedelta(days=7)).date().isoformat(),
        now.astimezone(timezone.utc).date().isoformat(),
    )
    for session in sessions:
        open_utc = cal.session_open(session).to_pydatetime().astimezone(timezone.utc)
        close_utc = cal.session_close(session).to_pydatetime().astimezone(timezone.utc)
        if open_utc <= now < close_utc:
            return session.date()
    return _expected_last_closed(market, now)


def _fake_request():
    return types.SimpleNamespace(state=types.SimpleNamespace(can_access_private_data=True))


@pytest.fixture(scope="module")
def real_env(tmp_path_factory):
    """Self-contained real store: copy the manifest DB, point at the repo parquet lake.

    The suite-level DB/root can be redirected by other tests; this fixture makes the
    real-data checks independent of test order while still reading the real bytes.
    """
    import shutil
    import sqlite3

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from models.market_manifest import ParquetSnapshotManifest

    tmp = tmp_path_factory.mktemp("s2d_real_env")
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


# ---------------------------------------------------------------------------
# 1) 真实数据：准入矩阵（非法/警告/合法）
# ---------------------------------------------------------------------------
@_requires_local_lake
def test_s2d_real_admission_matrix(real_env):
    expected = {
        ("NVDA", "1h"): ("WARN", False),
        ("SPY", "1h"): ("WARN", False),
        ("0700.HK", "1h"): ("WARN", False),
        ("600519.SH", "1h"): ("WARN", False),
        ("0700.HK", "4h"): ("QUARANTINED", False),
        ("600519.SH", "4h"): ("QUARANTINED", False),
        ("NVDA", "4h"): ("OK", True),
        ("SPY", "4h"): ("OK", True),
        ("BTC-USDT", "1h"): ("OK", True),
        ("BTC-USDT", "4h"): ("OK", True),
    }
    store = real_env["store"]
    for (symbol, interval), (status, formal) in expected.items():
        snap = store.query_snapshot(symbol, interval=interval, adjustment="raw")
        assert snap is not None, f"{symbol} {interval} snapshot missing"
        admission = snap["admission"]
        assert admission["status"] == status, (symbol, interval, admission)
        assert bool(snap["allow_formal_signals"]) is formal, (symbol, interval, snap["allow_formal_signals"])
        # 正式资格不能与 is_latest 混为一谈：清单里的 allow_formal_signals 必须同步为 False
        manifest = _manifest_row(store, symbol, interval)
        if not formal:
            assert not bool(manifest["allow_formal_signals"]), (symbol, interval)
        if status == "QUARANTINED":
            assert snap["quality"] == "UNAVAILABLE"
        if status == "WARN":
            assert set(admission["reason_codes"]) & {
                "POST_CLOSE_BAR", "LUNCH_BAR", "SPANS_LUNCH", "ZERO_VOLUME_BAR", "FLAT_PRICE_BAR"
            }

    # 具体原因必须与真实问题对应
    spy = store.query_snapshot("SPY", interval="1h", adjustment="raw")
    assert "POST_CLOSE_BAR" in spy["admission"]["reason_codes"]
    hk = store.query_snapshot("0700.HK", interval="1h", adjustment="raw")
    assert {"LUNCH_BAR", "SPANS_LUNCH"} & set(hk["admission"]["reason_codes"])
    cn = store.query_snapshot("600519.SH", interval="1h", adjustment="raw")
    assert "LUNCH_BAR" in cn["admission"]["reason_codes"]
    cn4 = store.query_snapshot("600519.SH", interval="4h", adjustment="raw")
    assert {"INTERVAL_MISMATCH", "UNSUPPORTED_4H_MARKET"} <= set(cn4["admission"]["reason_codes"])
    hk4 = store.query_snapshot("0700.HK", interval="4h", adjustment="raw")
    assert hk4["admission"]["status"] == "QUARANTINED"
    assert "PARTIAL_LAST_BAR_DROPPED" in hk4["admission"]["reason_codes"]


@_requires_local_lake
def test_s2d_real_formal_eligible_bars_remove_warn_bars(real_env):
    snap = real_env["store"].query_snapshot("SPY", interval="1h", adjustment="raw")
    bars = snap["bars"]
    issues = session_alignment_issues(bars, symbol="SPY", interval="1h")
    assert issues, "SPY 1h should have session issues"
    bad_labels = {str(i["label"]) for i in issues}
    eligible = formal_eligible_bars(bars, symbol="SPY", interval="1h")
    assert len(eligible) < len(bars)
    assert not ({str(b.get("date")) for b in eligible} & bad_labels)
    # 被剔除的恰好是错位 bar，不是整条序列
    assert len(eligible) >= len(bars) - len(bad_labels)


# ---------------------------------------------------------------------------
# 2) NVDA 1h：读取 = manifest 归档；live 版本回退被识别
# ---------------------------------------------------------------------------
@_requires_local_lake
def test_s2d_nvda_1h_archive_matches_manifest_and_detects_live_regression(real_env):
    import pyarrow.parquet as pq

    store = real_env["store"]
    snap = store.query_snapshot("NVDA", interval="1h", adjustment="raw")
    manifest = _manifest_row(store, "NVDA", "1h")
    assert snap["row_count"] == int(manifest["row_count"]) == 454
    assert snap["served_from_archive"] is True
    assert snap["manifest_consistency"]["status"] == "MISMATCH"
    assert snap["manifest_consistency"]["code"] == "VERSION_REGRESSION"
    assert snap["manifest_consistency"]["manifest_version"] == manifest["dataset_version"]
    assert snap["manifest_consistency"]["live_version"] != manifest["dataset_version"]
    assert snap["bar_start_utc"] == manifest["bar_start_utc"]
    assert snap["bar_end_utc"] == manifest["bar_end_utc"]
    assert snap["adjustment"] == manifest["adjustment"] == "raw"
    assert snap["quality"] == manifest["quality"]

    archive = pq.read_table(store.resolve_parquet_root() / manifest["immutable_snapshot_relpath"]).to_pandas()
    assert len(archive) == snap["row_count"]
    assert str(archive["bar_start_utc"].iloc[0]) == snap["bar_start_utc"]
    assert str(archive["bar_end_utc"].iloc[-1]) == snap["bar_end_utc"]

    # live 分区确实被外部写成了 v1（版本回退/无 manifest 记录），读取不能采信它
    live_version = snap["manifest_consistency"]["live_version"]
    assert live_version.startswith("v1-")
    live_rows = store._duckdb_select(
        [store.resolve_parquet_root() / p for p in json.loads(manifest["partition_files_json"])],
        columns=["date", "dataset_version"],
    )
    assert len(live_rows) != snap["row_count"]
    assert {str(r["dataset_version"]) for r in live_rows} == {live_version}


@_requires_local_lake
def test_s2d_real_reconcile_has_no_formal_leak_and_reports_orphans(real_env):
    store = real_env["store"]
    report = reconcile_snapshots(store)
    assert report["needs_quarantine_count"] == 0
    for item in report["snapshots"]:
        if item["verdict"] != "OK":
            assert item["allow_formal_signals"] is False, item
        if item["verdict"] == "QUARANTINED":
            assert item["quality"] == "UNAVAILABLE", item
    assert report["orphan_live_partition_count"] >= 1
    orphan_versions = {o["dataset_version"] for o in report["orphan_live_partitions"]}
    nvda_live = store.query_snapshot("NVDA", interval="1h", adjustment="raw")["manifest_consistency"]["live_version"]
    assert nvda_live in orphan_versions
    # 同一 identity 的 is_latest 不允许重复（600519 4h 的两个 latest 属于不同 source）
    assert report["duplicate_latest"] == []


# ---------------------------------------------------------------------------
# 3) 1d 新鲜度：以最后已收盘交易日为准，stale 明确
# ---------------------------------------------------------------------------
@_requires_local_lake
def test_s2d_freshness_uses_last_closed_session(real_env):
    store = real_env["store"]
    db_path = real_env["db_path"]
    now = datetime.now(timezone.utc)
    markets = {"NVDA": "US", "SPY": "US", "0700.HK": "HK", "600519.SH": "CN", "BTC-USDT": "CRYPTO"}
    for symbol, market in markets.items():
        bars = _db_bars(symbol, db_path)
        fresh = freshness_for_bars(bars, symbol=symbol, interval="1d", now_utc=now)
        expected = _expected_last_closed(market, now)
        assert fresh["expected_latest"] == expected.isoformat(), (symbol, fresh)
        actual = date.fromisoformat(str(fresh["actual_latest"])[:10])
        assert fresh["is_stale"] is (actual < expected), (symbol, fresh)
        if actual < expected:
            assert fresh["missed_bars"] == _expected_missed_sessions(market, actual, expected), (symbol, fresh)

    # 刷新过的 NVDA 1d 快照必须不 stale；SQLite 缓存仍落后（两条链路边界）
    snap = store.query_snapshot("NVDA", interval="1d", adjustment="raw")
    fresh = freshness_for_bars(snap["bars"], symbol="NVDA", interval="1d", now_utc=now)
    assert fresh["expected_latest"] == fresh["actual_latest"] == _expected_last_closed("US", now).isoformat()
    assert fresh["is_stale"] is False
    db_fresh = freshness_for_bars(_db_bars("NVDA", db_path), symbol="NVDA", interval="1d", now_utc=now)
    # 数据湖可能已被后续任务刷新：断言“新鲜度如实反映 actual vs expected”，
    # 而不是把 S2-D 当时的落后状态冻结成永久预期。
    assert db_fresh["expected_latest"] == _expected_last_closed("US", now).isoformat()
    db_actual = date.fromisoformat(str(db_fresh["actual_latest"])[:10])
    if db_actual < date.fromisoformat(db_fresh["expected_latest"]):
        assert db_fresh["is_stale"] is True and db_fresh["missed_bars"] >= 1
    else:
        assert db_fresh["is_stale"] is False


@_requires_local_lake
def test_s2d_bars_endpoint_exposes_stale_and_last_closed(real_env, monkeypatch):
    import api.market as market_api
    from data_gateway.gateway import gateway

    spy_bars = _db_bars("SPY", real_env["db_path"])
    btc_bars = _db_bars("BTC-USDT", real_env["db_path"])
    monkeypatch.setattr(gateway, "get_historical_bars", lambda symbol, *a, **k: [dict(b) for b in (spy_bars if symbol == "SPY" else btc_bars)])

    resp = Response()
    out = market_api.get_bars("SPY", resp, period="1y", interval="1d")
    assert out and out[-1]["date"] == spy_bars[-1]["date"]
    spy_fresh = freshness_for_bars(spy_bars, symbol="SPY", interval="1d")
    assert resp.headers["X-Bar-Is-Stale"] == ("true" if spy_fresh["is_stale"] else "false")
    assert resp.headers["X-Bar-Last"] == spy_bars[-1]["date"]
    assert resp.headers["X-Bar-Expected-Latest"] == _expected_last_closed("US", datetime.now(timezone.utc)).isoformat()
    assert resp.headers["X-Bar-Last-Closed"] == "true"

    resp2 = Response()
    market_api.get_bars("BTC-USDT", resp2, period="1y", interval="1d")
    btc_fresh = freshness_for_bars(btc_bars, symbol="BTC-USDT", interval="1d")
    # 最新日线是否未收盘/数据是否落后，都要如实披露，不能冻结某个历史日期。
    assert resp2.headers["X-Bar-Last-Closed"] == ("true" if bool(btc_bars[-1].get("closed", True)) else "false")
    assert resp2.headers["X-Bar-Is-Stale"] == ("true" if btc_fresh["is_stale"] else "false")


# ---------------------------------------------------------------------------
# 4) 反例 A：日线冒充 4h（评估 + 写入路径）
# ---------------------------------------------------------------------------
def test_s2d_counterexample_daily_as_4h_blocked():
    days = _business_days(date(2026, 12, 9), 81)
    daily = _daily_bars(days)
    verdict = evaluate_series_admission(
        daily, symbol="600519.SH", interval="4h", fetched_at="2026-12-10T02:00:00Z"
    )
    assert verdict.status == "QUARANTINED"
    assert verdict.allow_formal_signals is False
    assert {"INTERVAL_MISMATCH", "UNSUPPORTED_4H_MARKET"} <= set(verdict.reason_codes)

    # 合法加密 4h（24×7、240 分钟间隔）不能被误杀
    clean = []
    cur = datetime(2026, 12, 1, tzinfo=timezone.utc)
    for i in range(60):
        start = cur + timedelta(hours=4 * i)
        end = start + timedelta(hours=4)
        clean.append(
            {
                "date": start.strftime("%Y-%m-%d %H:%M"),
                "session_date": start.strftime("%Y-%m-%d"),
                "bar_start_utc": start.isoformat().replace("+00:00", "Z"),
                "bar_end_utc": end.isoformat().replace("+00:00", "Z"),
                "exchange_timezone": "UTC",
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.5,
                "volume": 10.0,
                "closed": True,
            }
        )
    ok = evaluate_series_admission(clean, symbol="BTC-USDT", interval="4h", fetched_at="2026-12-11T00:00:00Z")
    assert ok.status == "OK" and ok.allow_formal_signals is True


# ---------------------------------------------------------------------------
# 5) 反例 B：未来 bar 标 closed=True（当前交易日尚未收盘）
# ---------------------------------------------------------------------------
def test_s2d_counterexample_future_closed_bar_blocked():
    now = _FORMING_TAIL_NOW
    days = _business_days(now.date(), 60)
    bars = _daily_bars(days)
    bars[-1]["closed"] = True  # 当前交易日（尚未收盘）被标为已收盘
    bars[-1]["bar_end_utc"] = datetime.combine(days[-1], datetime.min.time(), tzinfo=ZoneInfo("America/New_York")).replace(hour=16).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    verdict = evaluate_series_admission(
        bars, symbol="NVDA", interval="1d", fetched_at=now.isoformat()
    )
    # S3-E B1: the single forming tail bar is dropped -> WARN, still not formal.
    assert verdict.status == "WARN"
    assert "PARTIAL_LAST_BAR_DROPPED" in verdict.reason_codes
    assert verdict.partial_last_bar_dropped is True
    assert verdict.allow_formal_signals is False

    # 同一批数据，若最后一根在抓取时确实已结束，则不应触发该反例
    closed_days = _business_days(now.date() - timedelta(days=2), 60)
    safe_bars = _daily_bars(closed_days)
    safe_bars[-1]["bar_end_utc"] = datetime.combine(closed_days[-1], datetime.min.time(), tzinfo=ZoneInfo("America/New_York")).replace(hour=16).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    safe = evaluate_series_admission(
        safe_bars, symbol="NVDA", interval="1d", fetched_at=now.isoformat()
    )
    assert "PARTIAL_LAST_BAR_DROPPED" not in safe.reason_codes
    assert "CLOSED_BEFORE_BAR_END" not in safe.reason_codes


# ---------------------------------------------------------------------------
# 6) 反例 C：manifest 版本回退 / 无 manifest 记录（隔离 store）
# ---------------------------------------------------------------------------
@pytest.fixture()
def isolated_store(tmp_path, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    user_dir = tmp_path / "s2d verify workspace"
    user_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("RUNTIME_MODE", "local_research")
    monkeypatch.setenv("ENABLE_SCHEDULER", "false")
    monkeypatch.setenv("QUANTPILOT_USER_DATA_DIR", str(user_dir))

    from models.market_manifest import ParquetSnapshotManifest
    from storage import local_market_store as store_mod

    engine = create_engine(f"sqlite:///{tmp_path / 'verify_manifest.db'}")
    ParquetSnapshotManifest.__table__.create(bind=engine, checkfirst=True)
    Session = sessionmaker(bind=engine)
    monkeypatch.setattr(store_mod.LocalMarketStore, "_open_session", staticmethod(lambda: Session()))
    store = store_mod.LocalMarketStore()
    store._cleaned_roots.clear()
    try:
        yield store
    finally:
        engine.dispose()


def _rewrite_live_version(store, interval: str, new_version: str, *, mutate_last_close: bool = False) -> None:
    root = store.resolve_parquet_root()
    files = sorted(root.glob(f"market=*/instrument=*/interval={interval}/source=*/adjustment=*/year=*.parquet"))
    assert files, f"no live partition for interval {interval}"
    for path in files:
        df = pd.read_parquet(path)
        df["dataset_version"] = new_version
        if mutate_last_close and len(df):
            idx = df.index[-1]
            df.loc[idx, "close"] = float(df.loc[idx, "close"]) + 1.0
            df.loc[idx, "high"] = max(float(df.loc[idx, "high"]), float(df.loc[idx, "close"]))
        df.to_parquet(path, index=False)


def test_s2d_counterexample_version_regression_and_orphan(isolated_store):
    store = isolated_store
    bars = _daily_bars(_business_days(date(2026, 12, 8), 60))
    first = store.commit_snapshot(
        symbol="NVDA", raw_bars=bars, interval="1d", source_id="s2d_verify", adjustment="raw",
        fetched_at_utc="2026-12-09T02:00:00Z",
    )
    assert first["dataset_version"].startswith("v1-")
    bars2 = [dict(b) for b in bars]
    bars2[-1]["close"] = round(float(bars2[-1]["close"]) + 0.5, 4)
    bars2[-1]["high"] = max(float(bars2[-1]["high"]), float(bars2[-1]["close"]))
    second = store.commit_snapshot(
        symbol="NVDA", raw_bars=bars2, interval="1d", source_id="s2d_verify", adjustment="raw",
        fetched_at_utc="2026-12-10T02:00:00Z", mode="replace",
    )
    assert second["dataset_version"].startswith("v2-")

    # S2-E 起，版本身份按内容哈希判定：只改计数器、内容一致 -> 视为同一数据集（ALIAS），
    # 不再误判为回归；读取服务 live（与归档字节相同），不得回退。
    _rewrite_live_version(store, "1d", "v1-deadbeef0001")
    alias = store.query_snapshot("NVDA", interval="1d", adjustment="raw", source_id="s2d_verify")
    assert alias is not None
    assert alias["served_from_archive"] is False
    assert alias["manifest_consistency"]["status"] == "ALIASED_CONTENT_HASH"
    assert alias["manifest_consistency"]["code"] == "CONTENT_HASH_ALIAS"
    assert alias["row_count"] == second["row_count"]

    # 真正的“内容回归”：版本回退 + 内容被改写 -> 仍必须回退 manifest 归档
    _rewrite_live_version(store, "1d", "v1-deadbeef0002", mutate_last_close=True)
    snap = store.query_snapshot("NVDA", interval="1d", adjustment="raw", source_id="s2d_verify")
    assert snap is not None
    assert snap["served_from_archive"] is True
    assert snap["manifest_consistency"]["code"] in ("VERSION_REGRESSION", "CONTENT_HASH_MISMATCH")
    assert snap["row_count"] == second["row_count"]
    assert snap["dataset_version"] == second["dataset_version"]

    # 无 manifest 记录的 live 版本：对账必须报告（且不删除文件）
    _rewrite_live_version(store, "1d", "v9-orphan0001")
    report = reconcile_snapshots(store)
    assert any(o["dataset_version"] == "v9-orphan0001" for o in report["orphan_live_partitions"])
    assert report["needs_quarantine_count"] == 0  # 合法归档仍可正式使用
    # 完全没有该 identity 的 manifest 时，读取返回 None（拒绝）
    assert store.query_snapshot("NVDA", interval="1wk", adjustment="raw") is None


def test_s2d_write_path_quarantines_bad_series(isolated_store):
    store = isolated_store
    # A) 日线冒充 4h：写入仍落盘，但正式资格被降级
    cn_daily = _daily_bars(_business_days(date(2026, 12, 9), 40))
    commit = store.commit_snapshot(
        symbol="600519.SH", raw_bars=cn_daily, interval="4h", source_id="s2d_verify_cn",
        adjustment="raw", fetched_at_utc="2026-12-10T02:00:00Z",
    )
    assert commit["allow_formal_signals"] is False
    snap = store.query_snapshot("600519.SH", interval="4h", adjustment="raw", source_id="s2d_verify_cn")
    assert snap["admission"]["status"] == "QUARANTINED"
    assert snap["quality"] == "UNAVAILABLE"
    assert snap["allow_formal_signals"] is False

    # B) 未来/未收盘 bar 标 closed=True：写入即隔离
    now = _FORMING_TAIL_NOW
    days = _business_days(now.date(), 40)
    future = _daily_bars(days)
    future[-1]["closed"] = True
    commit2 = store.commit_snapshot(
        symbol="SPY", raw_bars=future, interval="1d", source_id="s2d_verify_spy",
        adjustment="raw", fetched_at_utc=now.isoformat(),
    )
    assert commit2["allow_formal_signals"] is False
    snap2 = store.query_snapshot("SPY", interval="1d", adjustment="raw", source_id="s2d_verify_spy")
    assert "PARTIAL_LAST_BAR_DROPPED" in snap2["admission"]["reason_codes"]
    assert snap2["admission"]["partial_last_bar_dropped"] is True
    assert snap2["allow_formal_signals"] is False
    # The forming bar must not be exposed as closed history by the query contract.
    assert snap2["admission"].get("last_bar") != str(future[-1]["date"])


# ---------------------------------------------------------------------------
# 7) 接口层：真实 payload 的 422 与披露字段
# ---------------------------------------------------------------------------
@_requires_local_lake
def test_s2d_snapshot_api_rejects_real_quarantined_series(real_env, monkeypatch):
    from fastapi import HTTPException

    import api.market as market_api
    from data_gateway.gateway import gateway

    real = real_env["store"].query_snapshot("600519.SH", interval="4h", adjustment="raw")
    monkeypatch.setattr(gateway, "get_or_fetch_market_snapshot", lambda *a, **k: dict(real))
    with pytest.raises(HTTPException) as exc:
        market_api.get_market_snapshot(_fake_request(), "600519.SH", interval="4h")
    assert exc.value.status_code == 422
    assert getattr(exc.value, "code", None) == "SERIES_QUARANTINED"
    assert "INTERVAL_MISMATCH" in str(exc.value.detail)


@_requires_local_lake
def test_s2d_snapshot_api_discloses_admission_and_freshness(real_env, monkeypatch):
    import api.market as market_api
    from data_gateway.gateway import gateway

    real = real_env["store"].query_snapshot("NVDA", interval="1h", adjustment="raw")
    enriched = gateway._enrich_snapshot_contract(dict(real), "NVDA", "1h")
    monkeypatch.setattr(gateway, "get_or_fetch_market_snapshot", lambda *a, **k: dict(enriched))
    out = market_api.get_market_snapshot(_fake_request(), "NVDA", interval="1h")
    assert out["row_count"] == 454
    assert out["adjustment"] == "raw"
    assert out["quality"] == "DELAYED"
    assert out["allow_formal_signals"] is False
    assert out["served_from_archive"] is True
    assert out["manifest_consistency"]["code"] == "VERSION_REGRESSION"
    assert out["admission"]["status"] == "WARN"
    assert out["freshness"]["is_stale"] is True
    # intraday expected_latest is a timestamp in exchange tz: assert its date + EST offset independently
    expected_date = _expected_intraday_latest_date("US", datetime.now(timezone.utc)).isoformat()
    assert str(out["freshness"]["expected_latest"]).startswith(expected_date)
    assert str(out["freshness"]["expected_latest"]).endswith("-05:00")
