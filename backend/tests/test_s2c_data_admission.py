"""S2-C 防复发：数据准入、manifest 一致性、1d 新鲜度与剩余闭合口径。

覆盖 S2-A/S2-B 实测问题：
- 600519.SH 4h 日线冒充、0700.HK 4h 只有 1 根、HK/CN 4h fetched_at 早于 bar_end；
- SPY 1h 盘后 16:00 伪影、HK 1h 跨午休、CN 1h 午休平盘/零量；
- NVDA 1h live 与 manifest 版本不一致（回退/无记录）时必须回退归档或明确不可用；
- 1d 新鲜度按交易所日历判定；落后时可被维护任务发现并重取；
- strategy_lab/factors、trend/service、api/market、交易辅助与 benchmark 取数统一走契约。
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd
import pytest

BACKEND_DIR = Path(__file__).resolve().parent.parent
import sys

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from data_gateway.closed_bars import (
    annotate_closed_flags,
    freshness_for_bars,
    select_closed_bars,
    session_alignment_issues,
)
from data_gateway.series_admission import evaluate_series_admission


# ---------------------------------------------------------------------------
# fixtures / helpers
# ---------------------------------------------------------------------------
def _business_days(end: date, count: int) -> List[date]:
    days: List[date] = []
    cur = end
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur -= timedelta(days=1)
    return list(reversed(days))


def _daily_bars(days: List[date], *, start: float = 100.0, step: float = 0.001) -> List[Dict[str, Any]]:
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


def _hour_bar(label: str, *, tz: str, volume: float = 1000.0, start_offset_minutes: int = 60) -> Dict[str, Any]:
    """Build one intraday bar whose date/bar_start_utc are both correct."""
    from zoneinfo import ZoneInfo

    local = datetime.fromisoformat(label).replace(tzinfo=ZoneInfo(tz))
    end = local + timedelta(minutes=start_offset_minutes)
    return {
        "date": label,
        "session_date": label[:10],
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


def _hourly_series(days: List[date], times_by_tz: Dict[str, List[str]], *, tz: str, extra: List[str] | None = None,
                   volumes: Dict[str, float] | None = None) -> List[Dict[str, Any]]:
    """Build a multi-day intraday series (>=20 bars) with optional extra/zero-volume slots."""
    volumes = volumes or {}
    bars: List[Dict[str, Any]] = []
    for day in days:
        for hhmm in times_by_tz["times"]:
            label = f"{day.isoformat()} {hhmm}"
            bars.append(_hour_bar(label, tz=tz, volume=volumes.get(hhmm, 1000.0)))
    for label in extra or []:
        bars.append(_hour_bar(label, tz=tz, volume=volumes.get(label[-5:], 0.0)))
    bars.sort(key=lambda b: str(b.get("bar_start_utc") or b.get("date") or ""))
    return bars


US_1H_TIMES = ["09:30", "10:30", "11:30", "12:30", "13:30", "14:30", "15:30"]
HK_1H_TIMES = ["09:30", "10:30", "11:30", "13:30", "14:30", "15:30"]
CN_1H_TIMES = ["09:30", "10:30", "11:30", "13:30", "14:30"]

@pytest.fixture()
def isolated_store(tmp_path, monkeypatch):
    """Isolate parquet root + manifest DB without touching the process-wide database engine."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    user_dir = tmp_path / "s2c market workspace"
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
    root = store.resolve_parquet_root()
    assert str(root).startswith(str(tmp_path)), f"fixture leaked shared lake: {root}"
    assert store_mod.is_shared_parquet_root(root) is False
    yield store
    engine.dispose()


# ---------------------------------------------------------------------------
# 1) 数据准入：非法序列隔离 + 原因
# ---------------------------------------------------------------------------
def test_admission_rejects_daily_masquerading_as_4h_cn():
    bars = _daily_bars(_business_days(date(2026, 12, 9), 30))
    for b in bars:
        b["date"] = b["date"] + " 09:30"
    verdict = evaluate_series_admission(bars, symbol="600519.SH", interval="4h")
    assert verdict.status == "QUARANTINED"
    assert verdict.allow_formal_signals is False
    assert "INTERVAL_MISMATCH" in verdict.reason_codes
    assert "UNSUPPORTED_4H_MARKET" in verdict.reason_codes


def test_admission_rejects_single_bar_hk_4h():
    bars = [_hour_bar("2026-12-09 09:30", tz="Asia/Hong_Kong")]
    verdict = evaluate_series_admission(bars, symbol="0700.HK", interval="4h")
    assert verdict.status == "QUARANTINED"
    assert "INSUFFICIENT_HISTORY" in verdict.reason_codes
    assert "UNSUPPORTED_4H_MARKET" in verdict.reason_codes


def test_admission_rejects_closed_before_bar_end():
    bars = _daily_bars(_business_days(date(2026, 12, 9), 30))
    bars[-1]["closed"] = True
    bars[-1]["bar_end_utc"] = "2026-12-09T21:00:00Z"
    verdict = evaluate_series_admission(
        bars,
        symbol="SPY",
        interval="1d",
        fetched_at="2026-12-09T18:00:00Z",  # before the bar ended
    )
    # S3-E B1: a single forming last bar is dropped (WARN) instead of quarantining
    # the whole closed history; the forming bar itself must never be served.
    assert verdict.status == "WARN"
    assert "PARTIAL_LAST_BAR_DROPPED" in verdict.reason_codes
    assert verdict.partial_last_bar_dropped is True
    assert verdict.bar_count == len(bars) - 1
    assert verdict.allow_formal_signals is False


def test_admission_flags_us_post_close_bar():
    days = _business_days(date(2026, 12, 8), 3)
    bars = _hourly_series(
        days, {"times": US_1H_TIMES}, tz="America/New_York",
        extra=[f"{days[-1].isoformat()} 16:00"],
    )
    verdict = evaluate_series_admission(bars, symbol="SPY", interval="1h")
    assert verdict.status == "WARN"
    assert verdict.allow_formal_signals is False
    assert "POST_CLOSE_BAR" in verdict.reason_codes
    assert verdict.excluded_bars


def test_admission_flags_hk_lunch_and_cn_zero_volume():
    hk_days = _business_days(date(2026, 12, 9), 4)
    hk = _hourly_series(
        hk_days, {"times": HK_1H_TIMES}, tz="Asia/Hong_Kong",
        extra=[f"{hk_days[-1].isoformat()} 12:30"],
    )
    verdict_hk = evaluate_series_admission(hk, symbol="0700.HK", interval="1h")
    assert verdict_hk.status == "WARN"
    assert {"LUNCH_BAR", "SPANS_LUNCH"} & set(verdict_hk.reason_codes)
    assert verdict_hk.allow_formal_signals is False

    cn_days = _business_days(date(2026, 12, 9), 5)
    cn = _hourly_series(
        cn_days, {"times": CN_1H_TIMES}, tz="Asia/Shanghai",
        volumes={"09:30": 0.0, "11:30": 0.0},
    )
    verdict_cn = evaluate_series_admission(cn, symbol="600519.SH", interval="1h")
    assert verdict_cn.status == "WARN"
    assert "LUNCH_BAR" in verdict_cn.reason_codes
    assert "ZERO_VOLUME_BAR" in verdict_cn.reason_codes
    assert verdict_cn.allow_formal_signals is False


def test_admission_accepts_clean_crypto_4h():
    bars: List[Dict[str, Any]] = []
    start = datetime(2026, 11, 26, 0, 0, tzinfo=timezone.utc)
    for i in range(60):
        ts = start + timedelta(hours=4 * i)
        bars.append(
            {
                "date": ts.strftime("%Y-%m-%d %H:%M"),
                "session_date": ts.date().isoformat(),
                "bar_start_utc": ts.isoformat().replace("+00:00", "Z"),
                "bar_end_utc": (ts + timedelta(hours=4)).isoformat().replace("+00:00", "Z"),
                "exchange_timezone": "UTC",
                "open": 100.0 + i,
                "high": 101.0 + i,
                "low": 99.0 + i,
                "close": 100.5 + i,
                "volume": 10.0 + i,
                "closed": True,
            }
        )
    verdict = evaluate_series_admission(bars, symbol="BTC-USDT", interval="4h")
    assert verdict.status == "OK"
    assert verdict.allow_formal_signals is True


def test_session_alignment_helper_is_deterministic():
    bars = [
        _hour_bar("2026-12-08 15:30", tz="America/New_York"),
        _hour_bar("2026-12-08 16:00", tz="America/New_York", volume=0.0),
    ]
    codes = {i["code"] for i in session_alignment_issues(bars, symbol="SPY", interval="1h")}
    assert "POST_CLOSE_BAR" in codes
    assert "ZERO_VOLUME_BAR" in codes
    assert session_alignment_issues(bars, symbol="BTC-USDT", interval="1h") == []


# ---------------------------------------------------------------------------
# 2) 1d 新鲜度（交易所日历）+ 维护任务重取
# ---------------------------------------------------------------------------
def test_daily_freshness_uses_exchange_calendar():
    bars = _daily_bars(_business_days(date(2026, 12, 8), 30))
    fresh = freshness_for_bars(
        bars, symbol="NVDA", interval="1d", now_utc=datetime(2026, 12, 11, 6, 3, tzinfo=timezone.utc)
    )
    assert fresh["is_stale"] is True
    assert fresh["expected_latest"] == "2026-12-10"
    assert fresh["actual_latest"] == "2026-12-08"
    assert int(fresh["missed_bars"]) == 2


def test_refresh_stale_daily_series_retries_and_reports(monkeypatch):
    from data_gateway.maintenance import refresh_stale_daily_series

    stale_bars = _daily_bars(_business_days(date(2026, 12, 8), 30))
    fresh_bars = _daily_bars(_business_days(date(2026, 12, 10), 30))
    calls: List[Dict[str, Any]] = []

    class _FakeGateway:
        def get_historical_bars(self, symbol, period="1mo", force_refresh=False, **kwargs):
            calls.append({"symbol": symbol, "force": force_refresh})
            return fresh_bars if force_refresh else stale_bars

    report = refresh_stale_daily_series(
        ["NVDA"],
        force_refresh=True,
        now_utc=datetime(2026, 12, 11, 6, 3, tzinfo=timezone.utc),
        gateway=_FakeGateway(),
    )
    assert calls == [{"symbol": "NVDA", "force": False}, {"symbol": "NVDA", "force": True}]
    assert report[0]["is_stale"] is False
    assert report[0]["refetch_attempted"] is True
    assert report[0]["refetched"] is True
    assert report[0]["after_actual_latest"] == "2026-12-10"


def test_refresh_stale_daily_series_surfaces_error(monkeypatch):
    from data_gateway.maintenance import refresh_stale_daily_series

    class _BoomGateway:
        def get_historical_bars(self, *a, **k):
            raise RuntimeError("provider down")

    report = refresh_stale_daily_series(["SPY"], gateway=_BoomGateway())
    assert report[0]["is_stale"] is True
    assert "provider down" in str(report[0]["error"])


# ---------------------------------------------------------------------------
# 3) manifest/live 一致性：版本回退/无 manifest 记录 -> 归档回退或明确不可用
# ---------------------------------------------------------------------------
def _rewrite_live_version(
    store,
    symbol: str,
    interval: str,
    new_version: str,
    *,
    mutate_last_close: bool = False,
    fetched_at: str | None = None,
) -> None:
    root = store.resolve_parquet_root()
    files = sorted(root.glob(f"market=*/instrument=*/interval={interval}/source=*/adjustment=*/year=*.parquet"))
    assert files, f"no live partition for {symbol} {interval}"
    for path in files:
        df = pd.read_parquet(path)
        df["dataset_version"] = new_version
        if fetched_at:
            df["fetched_at_utc"] = fetched_at
        if mutate_last_close and len(df):
            idx = df.index[-1]
            df.loc[idx, "close"] = float(df.loc[idx, "close"]) + 1.25
            df.loc[idx, "high"] = max(float(df.loc[idx, "high"]), float(df.loc[idx, "close"]))
        df.to_parquet(path, index=False)


def test_query_snapshot_falls_back_to_archive_on_content_regression(isolated_store):
    store = isolated_store
    bars = _daily_bars(_business_days(date(2026, 12, 8), 60))
    first = store.commit_snapshot(
        symbol="NVDA", raw_bars=bars, interval="1d", source_id="yahoo_test", adjustment="raw",
        fetched_at_utc="2026-12-09T02:00:00Z",
    )
    assert first["dataset_version"].startswith("v1-")
    bars2 = [dict(b) for b in bars]
    bars2[-1]["close"] = round(float(bars2[-1]["close"]) + 0.75, 4)
    bars2[-1]["high"] = max(float(bars2[-1]["high"]), float(bars2[-1]["close"]))
    second = store.commit_snapshot(
        symbol="NVDA", raw_bars=bars2, interval="1d", source_id="yahoo_test", adjustment="raw",
        fetched_at_utc="2026-12-10T02:00:00Z", mode="replace",
    )
    assert second["dataset_version"].startswith("v2-")

    # External writer resets the live partition to v1 AND changes content -> untrusted.
    _rewrite_live_version(store, "NVDA", "1d", "v1-deadbeefdead", mutate_last_close=True)
    snap = store.query_snapshot("NVDA", interval="1d", adjustment="raw", source_id="yahoo_test")
    assert snap is not None
    assert snap["served_from_archive"] is True
    assert snap["manifest_consistency"]["status"] == "MISMATCH"
    assert snap["manifest_consistency"]["code"] in ("VERSION_REGRESSION", "CONTENT_HASH_MISMATCH")
    assert snap["row_count"] == second["row_count"]


def test_legacy_content_hash_alias_is_served_live(isolated_store):
    """A v1-<content_hash> label with the SAME content is the same dataset, not a regression (S2-D F1)."""
    store = isolated_store
    bars = _daily_bars(_business_days(date(2026, 12, 8), 60))
    store.commit_snapshot(
        symbol="NVDA", raw_bars=bars, interval="1d", source_id="yahoo_test", adjustment="raw",
        fetched_at_utc="2026-12-09T02:00:00Z",
    )
    bars2 = [dict(b) for b in bars]
    bars2[-1]["close"] = round(float(bars2[-1]["close"]) + 0.5, 4)
    bars2[-1]["high"] = max(bars2[-1]["high"], bars2[-1]["close"])
    second = store.commit_snapshot(
        symbol="NVDA", raw_bars=bars2, interval="1d", source_id="yahoo_test", adjustment="raw",
        fetched_at_utc="2026-12-10T02:00:00Z", mode="replace",
    )
    assert str(second["dataset_version"]).startswith("v2-")
    suffix = str(second["dataset_version"]).split("-", 1)[1]
    _rewrite_live_version(store, "NVDA", "1d", f"v1-{suffix}")  # legacy counter, identical content
    snap = store.query_snapshot("NVDA", interval="1d", adjustment="raw", source_id="yahoo_test")
    assert snap is not None
    assert snap["served_from_archive"] is False
    assert snap["manifest_consistency"]["status"] == "ALIASED_CONTENT_HASH"
    assert snap["manifest_consistency"]["code"] == "CONTENT_HASH_ALIAS"
    assert snap["row_count"] == second["row_count"]


def test_commit_snapshot_keeps_live_and_manifest_versions_in_sync(isolated_store):
    store = isolated_store
    bars = _daily_bars(_business_days(date(2026, 12, 8), 40))
    commit = store.commit_snapshot(
        symbol="SPY", raw_bars=bars, interval="1d", source_id="yahoo_test", adjustment="raw",
        fetched_at_utc="2026-12-09T02:00:00Z",
    )
    root = store.resolve_parquet_root()
    df = pd.read_parquet(sorted(root.glob("market=*/instrument=*/interval=1d/source=*/adjustment=*/year=*.parquet"))[0])
    assert set(df["dataset_version"].unique()) == {commit["dataset_version"]}
    snap = store.query_snapshot("SPY", interval="1d", adjustment="raw", source_id="yahoo_test")
    assert snap["manifest_consistency"]["status"] == "OK"
    assert snap["served_from_archive"] is False


def test_refresh_after_external_write_regains_consistency(isolated_store):
    store = isolated_store
    bars = _daily_bars(_business_days(date(2026, 12, 8), 40))
    store.commit_snapshot(
        symbol="SPY", raw_bars=bars, interval="1d", source_id="yahoo_test", adjustment="raw",
        fetched_at_utc="2026-12-09T02:00:00Z",
    )
    _rewrite_live_version(store, "SPY", "1d", "v1-000000000000", mutate_last_close=True)
    broken = store.query_snapshot("SPY", interval="1d", adjustment="raw", source_id="yahoo_test")
    assert broken["served_from_archive"] is True

    # A real refresh goes through commit_snapshot(merge): manifest grows to v2 and live is rewritten.
    extra = _daily_bars([date(2026, 12, 9)], start=float(bars[-1]["close"]) * 1.01)
    refreshed = store.commit_snapshot(
        symbol="SPY", raw_bars=extra, interval="1d", source_id="yahoo_test", adjustment="raw",
        fetched_at_utc="2026-12-10T02:00:00Z", mode="merge",
    )
    assert str(refreshed["dataset_version"]).startswith("v2-")
    snap = store.query_snapshot("SPY", interval="1d", adjustment="raw", source_id="yahoo_test")
    assert snap["served_from_archive"] is False
    assert snap["manifest_consistency"]["status"] == "OK"


def test_reconcile_detects_orphan_live_partition(isolated_store):
    from storage.manifest_reconcile import reconcile_snapshots

    store = isolated_store
    bars = _daily_bars(_business_days(date(2026, 12, 8), 40))
    store.commit_snapshot(
        symbol="SPY", raw_bars=bars, interval="1d", source_id="yahoo_test", adjustment="raw",
        fetched_at_utc="2026-12-09T02:00:00Z",
    )
    _rewrite_live_version(store, "SPY", "1d", "v9-orphan00000")
    report = reconcile_snapshots(store)
    assert report["orphan_live_partition_count"] >= 1
    assert any(o["dataset_version"] == "v9-orphan00000" for o in report["orphan_live_partitions"])


def test_reconcile_quarantines_invalid_snapshot_without_deleting(isolated_store):
    from models.market_manifest import ParquetSnapshotManifest
    from storage.manifest_reconcile import apply_quarantine, reconcile_snapshots

    store = isolated_store
    cn_4h = [_hour_bar(f"2026-12-0{d} 09:30", tz="Asia/Shanghai") for d in (1, 2, 3)]
    commit = store.commit_snapshot(
        symbol="600519.SH", raw_bars=cn_4h, interval="4h", source_id="tencent_test",
        adjustment="raw", fetched_at_utc="2026-12-09T05:00:00Z",
    )
    # Admission already demoted it at write time; force the legacy bad flag back to prove --apply.
    db = store._open_session()
    try:
        row = (
            db.query(ParquetSnapshotManifest)
            .filter(ParquetSnapshotManifest.snapshot_id == commit["snapshot_id"])
            .first()
        )
        row.allow_formal_signals = True
        db.commit()
    finally:
        db.close()

    report = reconcile_snapshots(store)
    target = [s for s in report["snapshots"] if s["snapshot_id"] == commit["snapshot_id"]][0]
    assert target["verdict"] == "QUARANTINED"
    assert target["needs_quarantine"] is True

    result = apply_quarantine(report, store=store)
    assert result["applied_count"] >= 1
    assert result["rollback_sql"]
    snap = store.query_snapshot("600519.SH", interval="4h", adjustment="raw", source_id="tencent_test")
    assert snap["allow_formal_signals"] is False
    assert snap["admission"]["status"] == "QUARANTINED"


# ---------------------------------------------------------------------------
# 4) 剩余闭合口径消费方：统一 helper + 防复发
# ---------------------------------------------------------------------------
CLOSED_BAR_CONSUMERS = (
    "strategy_lab/factors.py",
    "trend/service.py",
    "api/market.py",
    "trading/portfolio_diagnostics.py",
    "trading/trade_laws.py",
    "trading/ai_veto.py",
    "backtest/engine.py",
)


def test_remaining_consumers_reference_shared_contract():
    for rel in CLOSED_BAR_CONSUMERS:
        src = (BACKEND_DIR / rel).read_text(encoding="utf-8")
        assert "select_closed_bars" in src, f"{rel} 未使用统一闭合 K 线契约"
    factors_src = (BACKEND_DIR / "strategy_lab/factors.py").read_text(encoding="utf-8")
    assert "clean_bars[:-1]" not in factors_src


def test_factors_uses_shared_contract(monkeypatch):
    import strategy_lab.factors as factors

    captured: Dict[str, Any] = {}

    def _spy(bars, **kwargs):
        rows = [dict(b) for b in bars]
        captured["symbol"] = kwargs.get("symbol")
        captured["count"] = len(rows)
        captured["last_closed"] = bool(rows[-1].get("closed"))
        return rows

    monkeypatch.setattr(factors, "select_closed_bars", _spy)
    factors.evaluate_factor_ic_suite("NVDA", _daily_bars(_business_days(date(2024, 12, 31), 120)))
    assert captured["symbol"] == "NVDA"
    assert captured["count"] == 120


def test_engine_filters_benchmark_with_same_contract(monkeypatch):
    import backtest.engine as engine

    calls: List[Dict[str, Any]] = []
    real = engine._select_closed_bars

    def _spy(bars, closed_bars_only, *, symbol=None, interval="1d", now_utc=None):
        calls.append({"symbol": symbol, "closed_bars_only": closed_bars_only})
        return real(bars, closed_bars_only, symbol=symbol, interval=interval, now_utc=now_utc)

    monkeypatch.setattr(engine, "_select_closed_bars", _spy)
    bars = _daily_bars(_business_days(date(2024, 12, 31), 120))
    benchmark = _daily_bars(_business_days(date(2024, 12, 31), 120), start=200.0)
    benchmark[-1]["closed"] = False
    res = engine.BacktestEngine.run_backtest(
        symbol="NVDA",
        bars=bars,
        strategy_id="ma_trend_cross",
        strategy_params={"fast_period": 10, "slow_period": 30},
        benchmark_bars=benchmark,
        benchmark_symbol="SPY",
        closed_bars_only=True,
    )
    assert res["success"] is True
    assert any(c["symbol"] == "SPY" for c in calls), calls
    assert all(c["closed_bars_only"] for c in calls if c["symbol"] == "SPY"), calls


# ---------------------------------------------------------------------------
# 5) 接口契约：快照返回 admission/新鲜度；图表逐根标注 closed
# ---------------------------------------------------------------------------
def test_gateway_snapshot_enrichment_exposes_admission_and_freshness(monkeypatch):
    from data_gateway.gateway import gateway

    quarantined = {
        "symbol": "600519.SH",
        "interval": "4h",
        "adjustment": "raw",
        "quality": "DELAYED",
        "allow_formal_signals": True,
        "row_count": 81,
        "bars": [_hour_bar("2026-12-09 09:30", tz="Asia/Shanghai")],
        "fetched_at_utc": "2026-12-09T05:00:00Z",
    }
    enriched = gateway._enrich_snapshot_contract(dict(quarantined), "600519.SH", "4h")
    assert enriched["admission"]["status"] == "QUARANTINED"
    assert enriched["allow_formal_signals"] is False
    assert enriched["quality"] == "UNAVAILABLE"
    assert "freshness" in enriched and "is_stale" in enriched
    assert enriched["available"] is True


def test_annotate_closed_flags_marks_forming_bar_without_dropping():
    bars = _daily_bars(_business_days(date(2026, 12, 9), 5))
    # last bar dated "today" and the market clock says its session is not over
    bars[-1]["date"] = "2026-12-10"
    bars[-1]["session_date"] = "2026-12-10"
    bars[-1].pop("closed", None)  # provider did not mark it -> calendar decides
    annotated = annotate_closed_flags(
        bars, symbol="NVDA", interval="1d", now_utc=datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc)
    )
    assert len(annotated) == len(bars)
    assert annotated[-1]["closed"] is False
    assert annotated[-2]["closed"] is True
    assert len(select_closed_bars(bars, symbol="NVDA", interval="1d",
                                  now_utc=datetime(2026, 12, 10, 15, 0, tzinfo=timezone.utc))) == len(bars) - 1


def test_snapshot_response_preserves_admission_extras():
    """FlexibleSchema extra='allow': S2-C disclosure keys survive response_model serialization."""
    from schemas.market import MarketSnapshotResponse

    base = {
        "instrument_id": "US:NMS:NVDA",
        "market": "US",
        "symbol": "NVDA",
        "venue": "NMS",
        "quote_currency": "USD",
        "asset_type": "equity",
        "interval": "1d",
        "source_id": "yahoo_test",
        "adjustment": "raw",
        "exchange_timezone": "America/New_York",
        "dataset_version": "v1-abc",
        "snapshot_sha256": "0" * 64,
        "row_count": 2,
        "fetched_at_utc": "2026-12-09T02:00:00Z",
        "quality": "UNAVAILABLE",
        "cache_hit": True,
        "bars": [],
        "admission": {"status": "QUARANTINED", "reason_codes": ["INTERVAL_MISMATCH"]},
        "freshness": {"is_stale": True, "expected_latest": "2026-12-10", "missed_bars": 2},
        "allow_formal_signals": False,
        "served_from_archive": True,
        "manifest_consistency": {"status": "MISMATCH", "code": "VERSION_REGRESSION"},
    }
    dumped = MarketSnapshotResponse(**base).model_dump()
    assert dumped["admission"]["status"] == "QUARANTINED"
    assert dumped["freshness"]["expected_latest"] == "2026-12-10"
    assert dumped["allow_formal_signals"] is False
    assert dumped["served_from_archive"] is True
    assert dumped["manifest_consistency"]["code"] == "VERSION_REGRESSION"


# ---------------------------------------------------------------------------
# 6) 快照接口层：隔离返回 422；正常响应保留 disclosure 字段
# ---------------------------------------------------------------------------
def _fake_request():
    import types

    return types.SimpleNamespace(state=types.SimpleNamespace(can_access_private_data=True))


def test_snapshot_api_rejects_quarantined_series(monkeypatch):
    from fastapi import HTTPException

    import api.market as market_api
    from data_gateway.gateway import gateway

    quarantined = {
        "symbol": "600519.SH",
        "interval": "4h",
        "row_count": 81,
        "bars": [],
        "available": True,
        "admission": {"status": "QUARANTINED", "reason_codes": ["INTERVAL_MISMATCH"]},
        "manifest_consistency": {"status": "OK"},
        "quality": "UNAVAILABLE",
        "allow_formal_signals": False,
    }
    monkeypatch.setattr(gateway, "get_or_fetch_market_snapshot", lambda *a, **k: dict(quarantined))
    with pytest.raises(HTTPException) as exc:
        market_api.get_market_snapshot(_fake_request(), "600519.SH", interval="4h")
    assert exc.value.status_code == 422
    assert getattr(exc.value, "code", None) == "SERIES_QUARANTINED"
    assert "INTERVAL_MISMATCH" in str(exc.value.detail)


def test_snapshot_api_returns_disclosure_fields(monkeypatch):
    import api.market as market_api
    from data_gateway.gateway import gateway

    payload = {
        "instrument_id": "US:NMS:NVDA",
        "market": "US",
        "symbol": "NVDA",
        "venue": "NMS",
        "quote_currency": "USD",
        "asset_type": "equity",
        "interval": "1d",
        "source_id": "yahoo_test",
        "adjustment": "raw",
        "exchange_timezone": "America/New_York",
        "dataset_version": "v9-abcdef123456",
        "snapshot_sha256": "0" * 64,
        "row_count": 454,
        "bar_start_utc": "2026-09-08T13:30:00Z",
        "bar_end_utc": "2026-12-08T21:00:00Z",
        "fetched_at_utc": "2026-12-09T02:41:58Z",
        "quality": "DELAYED",
        "cache_hit": True,
        "bars": [],
        "available": True,
        "served_from_archive": True,
        "admission": {"status": "WARN", "allow_formal_signals": False, "reason_codes": ["POST_CLOSE_BAR"]},
        "freshness": {"is_stale": True, "expected_latest": "2026-12-10", "actual_latest": "2026-12-08"},
        "manifest_consistency": {"status": "MISMATCH", "code": "VERSION_REGRESSION"},
        "allow_formal_signals": False,
    }
    monkeypatch.setattr(gateway, "get_or_fetch_market_snapshot", lambda *a, **k: dict(payload))
    out = market_api.get_market_snapshot(_fake_request(), "NVDA", interval="1d", adjustment="raw")
    assert out["row_count"] == 454
    assert out["adjustment"] == "raw"
    assert out["quality"] == "DELAYED"
    assert out["served_from_archive"] is True
    assert out["admission"]["allow_formal_signals"] is False
    assert out["freshness"]["expected_latest"] == "2026-12-10"
    assert out["manifest_consistency"]["code"] == "VERSION_REGRESSION"

# ---------------------------------------------------------------------------
# 7) S2-E F1-2/F1-3：隔离根、共享湖写保护、覆盖写入可回滚
# ---------------------------------------------------------------------------
def test_shared_lake_write_is_blocked_inside_pytest():
    from storage import local_market_store as store_mod

    shared = store_mod._REPO_SHARED_LAKE_ROOT / "market_parquet" / "market=US" / "instrument=X" / "interval=1d"
    assert store_mod.is_shared_parquet_root(shared) is True
    rows = _daily_bars(_business_days(date(2026, 12, 8), 2))
    with pytest.raises(RuntimeError, match="TEST_WRITE_TO_SHARED_LAKE_BLOCKED"):
        store_mod.LocalMarketStore._atomic_write_parquet(shared / "year=2026.parquet", rows)
    with pytest.raises(RuntimeError, match="SHARED_PARQUET_ROOT_FORBIDDEN"):
        store_mod.assert_isolated_parquet_root(shared)


def test_shared_lake_guard_allows_explicit_override(tmp_path, monkeypatch):
    """显式 override 下对“共享路径”不抛 TEST_WRITE_TO_SHARED_LAKE_BLOCKED（(t18) 弱测试修正）。"""
    from storage import local_market_store as store_mod

    target = tmp_path / "lake" / "market=US" / "instrument=X" / "year=2026.parquet"
    rows = _daily_bars(_business_days(date(2026, 12, 8), 2))
    store = store_mod.LocalMarketStore(explicit_root=tmp_path / "store")
    _meta, enriched = store.enrich_bars(rows, symbol="NVDA", interval="1d", source_id="yahoo_test", adjustment="raw")
    monkeypatch.setattr(store_mod, "is_shared_parquet_root", lambda _p: True)

    with pytest.raises(RuntimeError, match="TEST_WRITE_TO_SHARED_LAKE_BLOCKED"):
        store_mod.LocalMarketStore._atomic_write_parquet(target, enriched)

    monkeypatch.setenv("QUANTPILOT_ALLOW_SHARED_LAKE_WRITES", "1")
    store_mod.LocalMarketStore._atomic_write_parquet(target, enriched)  # 不应抛 TEST_WRITE_TO_SHARED_LAKE_BLOCKED
    assert target.is_file()


def test_commit_failure_restores_overwritten_partition(isolated_store, monkeypatch):
    store = isolated_store
    bars = _daily_bars(_business_days(date(2026, 12, 8), 40))
    store.commit_snapshot(
        symbol="NVDA", raw_bars=bars, interval="1d", source_id="yahoo_test", adjustment="raw",
        fetched_at_utc="2026-12-09T02:00:00Z",
    )
    root = store.resolve_parquet_root()
    live_file = sorted(root.glob("market=*/instrument=*/interval=1d/source=*/adjustment=*/year=*.parquet"))[0]
    before = pd.read_parquet(live_file)
    assert set(before["dataset_version"].unique()) == {"v1-" + before["dataset_version"].iloc[0].split("-", 1)[1]}

    real_write = store._atomic_write_parquet

    def _fail_on_archive(target, rows):
        if "_snapshots" in str(target):
            raise OSError("simulated archive write failure")
        return real_write(target, rows)

    monkeypatch.setattr(store, "_atomic_write_parquet", staticmethod(_fail_on_archive))
    bars2 = [dict(b) for b in bars]
    bars2[-1]["close"] = round(float(bars2[-1]["close"]) + 2.5, 4)
    bars2[-1]["high"] = max(bars2[-1]["high"], bars2[-1]["close"])
    with pytest.raises(OSError, match="simulated archive write failure"):
        store.commit_snapshot(
            symbol="NVDA", raw_bars=bars2, interval="1d", source_id="yahoo_test", adjustment="raw",
            fetched_at_utc="2026-12-10T02:00:00Z", mode="replace",
        )
    restored = pd.read_parquet(live_file)
    assert list(restored["dataset_version"].unique()) == list(before["dataset_version"].unique())
    assert float(restored["close"].iloc[-1]) == float(before["close"].iloc[-1])
    assert not list(live_file.parent.glob(".*.bak.*"))
    snap = store.query_snapshot("NVDA", interval="1d", adjustment="raw", source_id="yahoo_test")
    assert snap["dataset_version"] == list(before["dataset_version"].unique())[0]


def test_register_orphan_live_partition_is_quarantined(isolated_store):
    from models.market_manifest import ParquetSnapshotManifest
    from storage.manifest_reconcile import reconcile_snapshots, register_orphan_live_partitions

    store = isolated_store
    bars = _daily_bars(_business_days(date(2026, 12, 8), 30))
    store.commit_snapshot(
        symbol="BTC-USDT", raw_bars=bars, interval="1d", source_id="okx_test", adjustment="raw",
        fetched_at_utc="2026-12-09T02:00:00Z",
    )
    db = store._open_session()
    try:
        db.query(ParquetSnapshotManifest).delete()
        db.commit()
    finally:
        db.close()
    assert store.query_snapshot("BTC-USDT", interval="1d", adjustment="raw", source_id="okx_test") is None

    report = reconcile_snapshots(store)
    assert report["orphan_live_partition_count"] == 1
    orphan = report["orphan_live_partitions"][0]
    assert orphan["legacy_v1_content_hash"] is True

    result = register_orphan_live_partitions(store, report, apply=True)
    assert result["registered_count"] == 1
    snap = store.query_snapshot("BTC-USDT", interval="1d", adjustment="raw", source_id="okx_test")
    assert snap is not None
    assert snap["allow_formal_signals"] is False
    assert snap["quality"] == "UNAVAILABLE"
    assert snap["manifest_consistency"]["status"] == "OK"
    assert snap["row_count"] == len(bars)

def test_two_consecutive_external_live_writes_stay_isolated(isolated_store):
    """同一 live 连续两次旁路直写（fetched_at 变化、无 manifest）不得被静默服务为正式。"""
    store = isolated_store
    bars = _daily_bars(_business_days(date(2026, 12, 8), 40))
    first = store.commit_snapshot(
        symbol="NVDA", raw_bars=bars, interval="1d", source_id="yahoo_test", adjustment="raw",
        fetched_at_utc="2026-12-09T02:00:00Z",
    )
    _rewrite_live_version(
        store, "NVDA", "1d", "v1-aaaaaaaaaaaa",
        mutate_last_close=True, fetched_at="2026-12-11T08:59:41Z",
    )
    snap1 = store.query_snapshot("NVDA", interval="1d", adjustment="raw", source_id="yahoo_test")
    assert snap1["served_from_archive"] is True
    assert snap1["manifest_consistency"]["status"] == "MISMATCH"

    _rewrite_live_version(
        store, "NVDA", "1d", "v1-bbbbbbbbbbbb",
        mutate_last_close=True, fetched_at="2026-12-11T09:16:21Z",
    )
    snap2 = store.query_snapshot("NVDA", interval="1d", adjustment="raw", source_id="yahoo_test")
    assert snap2["served_from_archive"] is True
    assert snap2["manifest_consistency"]["status"] == "MISMATCH"
    assert snap2["manifest_consistency"]["live_version"] == "v1-bbbbbbbbbbbb"
    assert snap2["row_count"] == first["row_count"]
    assert snap2["dataset_version"] == first["dataset_version"]



# ---------------------------------------------------------------------------
# 8) S2-E3（t18 blocker）：多年度 mixed-version 内容篡改也必须回退归档
# ---------------------------------------------------------------------------
def _multi_year_bars() -> List[Dict[str, Any]]:
    old = _business_days(date(2025, 12, 31), 15)
    new = _business_days(date(2026, 1, 20), 10)
    return _daily_bars(sorted(set(old + new)))


def _year_file(store, year: int):
    root = store.resolve_parquet_root()
    files = sorted(root.glob(f"market=*/instrument=*/interval=1d/source=*/adjustment=*/year={year}.parquet"))
    assert files, f"no year file {year}"
    return files[0]


def _tamper_year(path, *, close_delta: float, new_version: str | None = None) -> None:
    df = pd.read_parquet(path)
    idx = df.index[-1]
    df.loc[idx, "close"] = float(df.loc[idx, "close"]) + close_delta
    df.loc[idx, "high"] = max(float(df.loc[idx, "high"]), float(df.loc[idx, "close"]))
    if new_version:
        df["dataset_version"] = new_version
    df.to_parquet(path, index=False)


def test_multi_year_normal_content_stays_ok(isolated_store):
    store = isolated_store
    commit = store.commit_snapshot(
        symbol="SPY", raw_bars=_multi_year_bars(), interval="1d", source_id="s2e_verify",
        adjustment="raw", fetched_at_utc="2026-01-21T02:00:00Z",
    )
    snap = store.query_snapshot("SPY", interval="1d", adjustment="raw", source_id="s2e_verify")
    assert snap["manifest_consistency"]["status"] == "OK"
    assert snap["served_from_archive"] is False
    assert snap["allow_formal_signals"] is True
    assert snap["row_count"] == commit["row_count"]


def test_multi_year_old_year_tamper_same_version_falls_back(isolated_store):
    store = isolated_store
    bars = _multi_year_bars()
    commit = store.commit_snapshot(
        symbol="SPY", raw_bars=bars, interval="1d", source_id="s2e_verify",
        adjustment="raw", fetched_at_utc="2026-01-21T02:00:00Z",
    )
    original_last_close = float(bars[-1]["close"])
    old_file = _year_file(store, 2025)
    _tamper_year(old_file, close_delta=40.0)  # 版本保持不变
    snap = store.query_snapshot("SPY", interval="1d", adjustment="raw", source_id="s2e_verify")
    assert snap["manifest_consistency"]["status"] == "MISMATCH"
    assert snap["manifest_consistency"]["code"] == "MIXED_VERSION_CONTENT_MISMATCH"
    assert snap["served_from_archive"] is True
    assert snap["allow_formal_signals"] is False
    assert snap["row_count"] == commit["row_count"]
    assert float(snap["bars"][-1]["close"]) == original_last_close


def test_multi_year_old_year_tamper_version_changed_falls_back(isolated_store):
    store = isolated_store
    bars = _multi_year_bars()
    commit = store.commit_snapshot(
        symbol="SPY", raw_bars=bars, interval="1d", source_id="s2e_verify",
        adjustment="raw", fetched_at_utc="2026-01-21T02:00:00Z",
    )
    original_last_close = float(bars[-1]["close"])
    _tamper_year(_year_file(store, 2025), close_delta=40.0, new_version="v1-ffffffffffff")
    snap = store.query_snapshot("SPY", interval="1d", adjustment="raw", source_id="s2e_verify")
    assert snap["manifest_consistency"]["status"] == "MISMATCH"
    assert snap["manifest_consistency"]["code"] == "MIXED_VERSION_CONTENT_MISMATCH"
    assert snap["served_from_archive"] is True
    assert snap["allow_formal_signals"] is False
    assert float(snap["bars"][-1]["close"]) == original_last_close


def test_multi_year_current_year_tamper_falls_back(isolated_store):
    store = isolated_store
    bars = _multi_year_bars()
    commit = store.commit_snapshot(
        symbol="SPY", raw_bars=bars, interval="1d", source_id="s2e_verify",
        adjustment="raw", fetched_at_utc="2026-01-21T02:00:00Z",
    )
    original_last_close = float(bars[-1]["close"])
    # 当前 year（2026）内容被改，但版本保持 manifest 版本 -> membership 快速路径仍须拦截
    _tamper_year(_year_file(store, 2026), close_delta=50.0)
    snap = store.query_snapshot("SPY", interval="1d", adjustment="raw", source_id="s2e_verify")
    assert snap["manifest_consistency"]["status"] == "MISMATCH"
    assert snap["manifest_consistency"]["code"] == "MIXED_VERSION_CONTENT_MISMATCH"
    assert snap["served_from_archive"] is True
    assert snap["allow_formal_signals"] is False
    assert float(snap["bars"][-1]["close"]) == original_last_close


def test_multi_year_version_label_only_change_is_ok_or_alias(isolated_store):
    """只改版本号、内容不变：一个 year 保留 manifest 版本 -> OK；全部改成 v1 -> 内容别名服务 live。"""
    store = isolated_store
    bars = _multi_year_bars()
    store.commit_snapshot(
        symbol="SPY", raw_bars=bars, interval="1d", source_id="s2e_verify",
        adjustment="raw", fetched_at_utc="2026-01-21T02:00:00Z",
    )
    commit = store.commit_snapshot(
        symbol="SPY", raw_bars=_daily_bars([date(2026, 1, 21)], start=float(bars[-1]["close"]) * 1.01),
        interval="1d", source_id="s2e_verify", adjustment="raw",
        fetched_at_utc="2026-01-22T02:00:00Z", mode="merge",
    )
    assert str(commit["dataset_version"]).startswith("v2-")
    # 仅旧 year 改版本号，当前 year 仍保留 manifest 版本 -> membership + 内容哈希一致 -> OK
    df_old = pd.read_parquet(_year_file(store, 2025))
    df_old["dataset_version"] = "v1-eeeeeeeeeeee"
    df_old.to_parquet(_year_file(store, 2025), index=False)
    snap = store.query_snapshot("SPY", interval="1d", adjustment="raw", source_id="s2e_verify")
    assert snap["manifest_consistency"]["status"] == "OK"
    assert snap["served_from_archive"] is False

    # 所有 year 都改成内容哈希 v1 标签、内容不变 -> 同一数据集别名，服务 live
    suffix = str(commit["dataset_version"]).split("-", 1)[1]
    for year in (2025, 2026):
        df = pd.read_parquet(_year_file(store, year))
        df["dataset_version"] = f"v1-{suffix}"
        df.to_parquet(_year_file(store, year), index=False)
    snap2 = store.query_snapshot("SPY", interval="1d", adjustment="raw", source_id="s2e_verify")
    assert snap2["manifest_consistency"]["status"] == "ALIASED_CONTENT_HASH"
    assert snap2["manifest_consistency"]["code"] == "CONTENT_HASH_ALIAS"
    assert snap2["served_from_archive"] is False
    assert snap2["allow_formal_signals"] is True


import pytest as _pytest


@_pytest.mark.parametrize("symbol", ["NVDA", "0700.HK", "600519.SH"])
def test_forming_tail_bar_dropped_warn_for_us_hk_cn(symbol):
    """Fixed-clock regression for the 16:30–18:30 UTC provider window (all three markets)."""
    from datetime import datetime, timedelta, timezone

    now = datetime(2026, 12, 11, 17, 0, tzinfo=timezone.utc)
    bars = _daily_bars(_business_days(date(2026, 10, 1), 40))
    bars[-1]["closed"] = True
    bars[-1]["bar_end_utc"] = (now + timedelta(minutes=30)).isoformat().replace("+00:00", "Z")
    verdict = evaluate_series_admission(
        bars, symbol=symbol, interval="1d", fetched_at=now.isoformat()
    )
    assert verdict.status == "WARN"
    assert verdict.partial_last_bar_dropped is True
    assert "PARTIAL_LAST_BAR_DROPPED" in verdict.reason_codes
    assert verdict.bar_count == len(bars) - 1
    assert verdict.allow_formal_signals is False
