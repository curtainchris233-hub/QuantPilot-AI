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

from data_gateway.closed_bars import (  # noqa: E402
    annotate_closed_flags,
    freshness_for_bars,
    select_closed_bars,
    session_alignment_issues,
)
from data_gateway.series_admission import evaluate_series_admission  # noqa: E402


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
    assert verdict.status == "QUARANTINED"
    assert "CLOSED_BEFORE_BAR_END" in verdict.reason_codes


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
def _rewrite_live_version(store, symbol: str, interval: str, new_version: str) -> None:
    root = store.resolve_parquet_root()
    files = sorted(root.glob(f"market=*/instrument=*/interval={interval}/source=*/adjustment=*/year=*.parquet"))
    assert files, f"no live partition for {symbol} {interval}"
    for path in files:
        df = pd.read_parquet(path)
        df["dataset_version"] = new_version
        df.to_parquet(path, index=False)


def test_query_snapshot_falls_back_to_archive_on_version_regression(isolated_store):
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

    # Simulate an external writer resetting the live partition to a v1 version.
    _rewrite_live_version(store, "NVDA", "1d", "v1-deadbeefdead")
    snap = store.query_snapshot("NVDA", interval="1d", adjustment="raw", source_id="yahoo_test")
    assert snap is not None
    assert snap["served_from_archive"] is True
    assert snap["manifest_consistency"]["status"] == "MISMATCH"
    assert snap["manifest_consistency"]["code"] in ("VERSION_REGRESSION", "LIVE_PARTITION_MISMATCH")
    assert snap["row_count"] == second["row_count"]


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
    "sync/service.py",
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
