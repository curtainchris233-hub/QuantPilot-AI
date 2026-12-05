"""Milestone M2 Dedicated Verification Suite: Partitioned float64 Parquet, DuckDB Pushdown,
CSV/Parquet Import-Export, Async /api/jobs Runner, Polars E04 & Accelerated Backtest E05 Parity."""

from __future__ import annotations

import csv
from datetime import date, datetime, timedelta, timezone
import io
from pathlib import Path
import time
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
import numpy as np
import pyarrow as pa
import pyarrow.parquet as pq
import pytest


def _make_weekday_bars(
    count: int,
    *,
    start_price: float = 120.0,
    seed: int = 42,
    end_day: date = date(2026, 11, 20),
) -> List[Dict[str, Any]]:
    rng = np.random.default_rng(seed)
    days: List[str] = []
    cur = end_day
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur.isoformat())
        cur -= timedelta(days=1)
    days.reverse()

    rets = rng.normal(0.0008, 0.016, size=count)
    closes = start_price * np.exp(np.cumsum(rets))
    opens = closes * (1.0 + rng.normal(0.0, 0.003, size=count))
    highs = np.maximum(opens, closes) * (1.0 + np.abs(rng.normal(0.006, 0.003, size=count)))
    lows = np.minimum(opens, closes) * (1.0 - np.abs(rng.normal(0.006, 0.003, size=count)))
    vols = rng.integers(800_000, 12_000_000, size=count).astype(float)
    return [
        {
            "date": days[i],
            "open": round(float(opens[i]), 6),
            "high": round(float(highs[i]), 6),
            "low": round(float(lows[i]), 6),
            "close": round(float(closes[i]), 6),
            "volume": float(vols[i]),
        }
        for i in range(count)
    ]


def _make_hourly_bars(
    timestamps: List[int],
    *,
    base_price: float = 140.0,
    volume_unit: str = "share",
    volume_semantics: str = "traded_shares",
) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for i, ts in enumerate(timestamps):
        c = round(base_price + i * 0.35 + ((-1) ** i) * 0.4, 6)
        o = round(c - 0.25, 6)
        h = round(max(o, c) + 0.8, 6)
        l = round(min(o, c) - 0.8, 6)
        lbl = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M")
        out.append(
            {
                "time": ts,
                "label": lbl,
                "date": lbl,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": 250_000.0 + i * 1000.0,
                "raw_volume": 250_000.0 + i * 1000.0,
                "volume_unit": volume_unit,
                "volume_unit_raw": volume_unit,
                "volume_multiplier": 1.0,
                "volume_semantics": volume_semantics,
                "closed": True,
                "is_closed": True,
            }
        )
    return out


def _make_us_session_60m_bars(*, days: int = 24, base_price: float = 140.0) -> List[Dict[str, Any]]:
    tz = ZoneInfo("America/New_York")
    weekdays: List[date] = []
    cursor = date(2026, 10, 30)
    while len(weekdays) < days:
        if cursor.weekday() < 5:
            weekdays.append(cursor)
        cursor -= timedelta(days=1)
    timestamps = [
        int(datetime(day.year, day.month, day.day, hour, 30, tzinfo=tz).timestamp())
        for day in reversed(weekdays)
        for hour in range(9, 16)
    ]
    return _make_hourly_bars(timestamps, base_price=base_price)


def _make_crypto_60m_bars(*, days: int = 8, base_price: float = 98000.0) -> List[Dict[str, Any]]:
    start = datetime(2026, 10, 20, 0, 0, tzinfo=timezone.utc)
    timestamps = [int((start + timedelta(hours=i)).timestamp()) for i in range(days * 24)]
    return _make_hourly_bars(
        timestamps,
        base_price=base_price,
        volume_unit="base_unit",
        volume_semantics="base_asset_quantity",
    )


def _bars_to_csv_bytes(bars: List[Dict[str, Any]], extra_cols: List[str] | None = None) -> bytes:
    cols = ["date", "open", "high", "low", "close", "volume", *(extra_cols or [])]
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=cols)
    writer.writeheader()
    for b in bars:
        writer.writerow({k: b.get(k, "") for k in cols})
    return buf.getvalue().encode("utf-8")


@pytest.fixture()
def isolated_local_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Isolated CJK + space local_research workspace with mocked offline market providers."""
    user_dir = tmp_path / "量化研究 M2 Workspace"
    user_dir.mkdir(parents=True, exist_ok=True)
    token = "qp_m2_unit_test_secret_token_9876543210"

    monkeypatch.setenv("RUNTIME_MODE", "local_research")
    monkeypatch.setenv("ENABLE_SCHEDULER", "false")
    monkeypatch.setenv("QUANTPILOT_USER_DATA_DIR", str(user_dir))
    monkeypatch.setenv("LOCAL_SESSION_TOKEN", token)
    monkeypatch.delenv("DATABASE_URL", raising=False)

    from config import get_sqlite_db_path, sqlite_url_for_path
    import database
    from data_gateway.gateway import gateway
    from data_gateway.providers import BarFetchResult
    from main import app

    database.rebind_database_engine(sqlite_url_for_path(get_sqlite_db_path(ensure_dirs=True)))
    database.init_db()
    gateway.cache.clear_memory()

    bars_store: Dict[str, List[Dict[str, Any]]] = {
        "NVDA": _make_weekday_bars(320, start_price=135.123456, seed=10),
        "SPY": _make_weekday_bars(320, start_price=550.0, seed=11),
        "0700.HK": _make_weekday_bars(160, start_price=380.25, seed=12),
        "600519.SH": _make_weekday_bars(160, start_price=1520.5, seed=13),
        "BTC-USDT": _make_weekday_bars(160, start_price=98123.456789, seed=14),
    }
    bars_store["BTC-USDT"][-1].update(
        {
            "open": 98700.0,
            "high": 98900.123456,
            "low": 98600.0,
            "close": 98765.432109,
        }
    )

    intra_60m = {
        "us_equity": _make_us_session_60m_bars(base_price=140.0),
        "crypto": _make_crypto_60m_bars(base_price=98000.0),
    }

    def _fake_yahoo_daily(ident, range_str="2y", interval="1d", *, prefer_raw=False):
        sym = ident["canonical"]
        src_bars = [dict(b) for b in bars_store.get(sym, bars_store["NVDA"])]
        if not prefer_raw:
            for b in src_bars:
                b["open"] = round(b["open"] * 0.995, 8)
                b["high"] = round(b["high"] * 0.995, 8)
                b["low"] = round(b["low"] * 0.995, 8)
                b["close"] = round(b["close"] * 0.995, 8)
        return BarFetchResult(
            bars=src_bars,
            source="yahoo_v8",
            adjustment_mode="unadjusted" if prefer_raw else "adjusted",
        )

    def _fake_intraday(ident, range_str="3mo", interval="60m", **_kw):
        raw = [dict(b) for b in intra_60m[ident["market"]]]
        return BarFetchResult(bars=raw, source="yahoo_v8", adjustment_mode="unadjusted")

    def _fake_okx_bars(ident, interval="1d", limit=300):
        iv = str(interval).lower()
        if iv in ("4h", "240m", "60m", "1h"):
            return BarFetchResult(
                bars=[dict(b) for b in intra_60m["crypto"]],
                source="okx_public",
                adjustment_mode="unadjusted",
            )
        return BarFetchResult(bars=[dict(b) for b in bars_store["BTC-USDT"]], source="okx_public", adjustment_mode="unadjusted")

    monkeypatch.setattr(gateway, "_fetch_yahoo_v8_bars", _fake_yahoo_daily)
    monkeypatch.setattr(gateway, "_fetch_tencent_bars", lambda ident, count=520: _fake_yahoo_daily(ident, prefer_raw=False))
    monkeypatch.setattr(gateway, "_fetch_okx_public_bars", _fake_okx_bars)
    monkeypatch.setattr(gateway, "_fetch_yahoo_v8_intraday_bars", _fake_intraday)
    monkeypatch.setattr(
        gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "name": f"{sym} Corp",
            "price": float(bars_store.get(sym, bars_store["NVDA"])[-1]["close"]),
            "change": 1.2,
            "change_percent": 0.85,
            "currency": "USDT" if "USDT" in sym else ("HKD" if sym.endswith(".HK") else ("CNY" if sym.endswith(".SH") else "USD")),
            "market": "crypto" if "USDT" in sym else ("hk_equity" if sym.endswith(".HK") else ("a_share" if sym.endswith(".SH") else "us_equity")),
            "quality_status": "EOD",
            "source": "yahoo_v8",
            "updated_at": "2026-11-20T21:00:00Z",
        },
    )

    headers = {
        "X-QuantPilot-Local-Token": token,
        "Origin": "http://127.0.0.1:3000",
    }
    with TestClient(app, headers=headers) as client:
        yield {
            "client": client,
            "user_dir": user_dir,
            "bars_store": bars_store,
            "gateway": gateway,
        }


def test_m2_bar_identity_18_fields_composite_cache_keys_and_4h_240m_intraday(isolated_local_env):
    from data_gateway.cache import build_composite_market_cache_key
    from storage.local_market_store import CANONICAL_18_BAR_IDENTITY_COLUMNS

    client: TestClient = isolated_local_env["client"]
    user_dir: Path = isolated_local_env["user_dir"]

    # 1) Multi-market 18-field BarIdentity + float64 BTC precision
    expected_markets = [
        ("NVDA", "US:NMS:NVDA", "America/New_York", "USD", "equity"),
        ("0700.HK", "HK:HKEX:0700.HK", "Asia/Hong_Kong", "HKD", "equity"),
        ("600519.SH", "CN:SSE:600519.SH", "Asia/Shanghai", "CNY", "equity"),
        ("BTC-USDT", "CRYPTO:OKX:BTC-USDT", "UTC", "USDT", "crypto"),
    ]
    for sym, exp_inst, exp_tz, exp_ccy, exp_asset in expected_markets:
        r = client.get(f"/api/market/snapshots/{sym}?interval=1d&adjustment=raw")
        assert r.status_code == 200, r.text
        snap = r.json()
        assert snap["instrument_id"] == exp_inst
        assert snap["exchange_timezone"] == exp_tz
        assert snap["quote_currency"] == exp_ccy
        assert snap["asset_type"] == exp_asset
        b0 = snap["bars"][0]
        for f in CANONICAL_18_BAR_IDENTITY_COLUMNS:
            assert f in b0, f"Missing {f} in {b0}"
        if sym == "BTC-USDT":
            assert snap["bars"][-1]["close"] == pytest.approx(98765.432109, abs=1e-6)

    # Verify pa.float64() schema on disk
    pq_files = [p for p in (user_dir / "market_parquet").rglob("*.parquet") if "_snapshots" not in str(p)]
    assert len(pq_files) >= 4
    schema = pq.read_schema(pq_files[0])
    for col in ("open", "high", "low", "close", "volume"):
        assert schema.field(col).type == pa.float64()

    # 2) Intraday 1h/60m and 4h/240m bars + Trend 4h/240m Chanlun decomposition
    for sym in ("NVDA", "BTC-USDT"):
        for iv in ("1h", "60m", "4h", "240m"):
            rb = client.get(f"/api/market/bars/{sym}?period=1mo&interval={iv}")
            assert rb.status_code == 200, rb.text
            blist = rb.json()
            assert isinstance(blist, list) and len(blist) >= 10

    for iv_tr in ("4h", "240m"):
        rt = client.get(f"/api/trend/analyze/NVDA?interval={iv_tr}")
        assert rt.status_code == 200, rt.text
        tdata = rt.json()
        assert tdata["effective_interval"] == "4h"
        assert "strokes" in tdata["chanlun"] and "zhongshu" in tdata["chanlun"]

    # 3) Composite cache key prefix compatibility & scope isolation
    k_local = build_composite_market_cache_key(
        "bars",
        canonical_symbol="NVDA",
        market="US",
        instrument_id="US:NMS:NVDA",
        interval="1d",
        source_id="yahoo_v8",
        adjustment="raw",
        currency="USD",
        range_or_version="1y",
        permission_scope="LOCAL_RESEARCH",
    )
    k_cloud = build_composite_market_cache_key(
        "bars",
        canonical_symbol="NVDA",
        market="US",
        instrument_id="US:NMS:NVDA",
        interval="1d",
        source_id="yahoo_v8",
        adjustment="qfq",
        currency="USD",
        range_or_version="1y",
        permission_scope="CLOUD",
    )
    assert k_local.startswith("bars:NVDA:")
    assert k_local != k_cloud


def test_m2_partitioned_parquet_duckdb_pushdown_ec13_revisions_and_orphan_tmp_cleanup(
    isolated_local_env, monkeypatch: pytest.MonkeyPatch
):
    from data_gateway.providers import BarFetchResult
    from storage.local_market_store import cleanup_orphan_parquet_temps

    client: TestClient = isolated_local_env["client"]
    user_dir: Path = isolated_local_env["user_dir"]
    bars_store = isolated_local_env["bars_store"]
    gw = isolated_local_env["gateway"]

    # Create orphan .parquet.tmp artifact and confirm cleanup deletes it cleanly
    pq_root = user_dir / "market_parquet"
    pq_root.mkdir(parents=True, exist_ok=True)
    orphan_tmp = pq_root / "year=2026.parquet.tmp.99999"
    orphan_tmp.write_bytes(b"corrupt_partial_parquet")
    assert cleanup_orphan_parquet_temps(pq_root) >= 1
    assert not orphan_tmp.exists()

    # Initial v1 snapshot
    r1 = client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["cache_hit"] is False
    v1_ver = d1["dataset_version"]
    v1_sha = d1["snapshot_sha256"]
    v1_fetched = d1["fetched_at_utc"]

    # Warm hit preserves exact fetched_at_utc & sha256
    r1_warm = client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert r1_warm.status_code == 200
    dw = r1_warm.json()
    assert dw["cache_hit"] is True
    assert dw["fetched_at_utc"] == v1_fetched
    assert dw["snapshot_sha256"] == v1_sha

    # DuckDB date-range pushdown + out-of-range 0 rows + SQLi rejection
    s_day = d1["bars"][40]["session_date"]
    e_day = d1["bars"][90]["session_date"]
    r_slice = client.get(f"/api/market/snapshots/NVDA?interval=1d&adjustment=raw&start={s_day}&end={e_day}")
    assert r_slice.status_code == 200
    assert r_slice.json()["row_count"] == 51

    r_empty = client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw&start=1992-01-01&end=1992-06-01")
    assert r_empty.status_code == 200
    assert r_empty.json()["row_count"] == 0

    r_sqli = client.get("/api/market/snapshots/NVDA?interval=1d&start=2026-01-01';DROP TABLE stocks;--")
    assert r_sqli.status_code == 400
    assert r_sqli.json()["code"] == "INVALID_PARAMETER"

    # EC13: Simulate 2-for-1 historical split revision on refresh=true -> creates v2 while v1 stays queryable!
    revised_nvda = [
        {
            **b,
            "open": round(b["open"] * 0.5, 6),
            "high": round(b["high"] * 0.5, 6),
            "low": round(b["low"] * 0.5, 6),
            "close": round(b["close"] * 0.5, 6),
        }
        for b in bars_store["NVDA"]
    ]
    monkeypatch.setattr(
        gw,
        "_fetch_yahoo_v8_bars",
        lambda ident, range_str="2y", interval="1d", *, prefer_raw=False: BarFetchResult(
            bars=revised_nvda, source="yahoo_v8", adjustment_mode="unadjusted"
        ),
    )
    r2 = client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw&refresh=true")
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["dataset_version"] != v1_ver
    assert d2["snapshot_sha256"] != v1_sha
    assert d2["bars"][-1]["close"] == pytest.approx(revised_nvda[-1]["close"], abs=1e-6)

    # Querying pinned v1 dataset_version still returns unsplit v1 snapshot!
    r_pinned = client.get(f"/api/market/snapshots/NVDA?interval=1d&adjustment=raw&dataset_version={v1_ver}")
    assert r_pinned.status_code == 200
    dp = r_pinned.json()
    assert dp["dataset_version"] == v1_ver
    assert dp["snapshot_sha256"] == v1_sha
    assert dp["bars"][-1]["close"] == pytest.approx(d1["bars"][-1]["close"], abs=1e-6)


def test_m2_dataset_import_export_validation_and_user_imported_formal_isolation(isolated_local_env):
    client: TestClient = isolated_local_env["client"]
    bars_120 = _make_weekday_bars(120, start_price=210.123456, seed=77)

    # 1) Valid CSV import + Parquet export roundtrip
    imp = client.post(
        "/api/market/datasets/import",
        data={"symbol": "NVDA", "interval": "1d", "adjustment": "raw", "format": "csv"},
        files={"file": ("nvda_custom.csv", _bars_to_csv_bytes(bars_120), "text/csv")},
    )
    assert imp.status_code == 200, imp.text
    imp_body = imp.json()
    assert imp_body["source_id"] == "USER_IMPORTED"
    assert imp_body["allow_formal_signals"] is False
    assert imp_body["row_count"] == 120

    exp_pq = client.get("/api/market/datasets/export?symbol=NVDA&interval=1d&source_id=USER_IMPORTED&format=parquet")
    assert exp_pq.status_code == 200
    tbl = pq.read_table(io.BytesIO(exp_pq.content))
    assert tbl.num_rows == 120
    assert tbl.schema.field("close").type == pa.float64()
    assert tbl.column("close").to_pylist()[-1] == pytest.approx(bars_120[-1]["close"], abs=1e-6)

    # 2) Schema & anti-concatenation rejections (422 INVALID_DATASET_SCHEMA & BAR_IDENTITY_MISMATCH)
    bad_ohlc = [dict(bars_120[0], high=90.0, low=150.0, open=100.0, close=110.0)]
    r_bad = client.post(
        "/api/market/datasets/import",
        data={"symbol": "NVDA", "format": "csv"},
        files={"file": ("bad.csv", _bars_to_csv_bytes(bad_ohlc), "text/csv")},
    )
    assert r_bad.status_code == 422
    assert r_bad.json()["code"] == "INVALID_DATASET_SCHEMA"

    r_tz = client.post(
        "/api/market/datasets/import",
        data={"symbol": "NVDA", "exchange_timezone": "Mars/Olympus_Mons", "format": "csv"},
        files={"file": ("tz.csv", _bars_to_csv_bytes(bars_120[:5]), "text/csv")},
    )
    assert r_tz.status_code == 422
    assert r_tz.json()["code"] == "INVALID_DATASET_SCHEMA"

    mixed_adj = [
        {**bars_120[0], "adjustment": "raw"},
        {**bars_120[1], "adjustment": "qfq"},
    ]
    r_mix = client.post(
        "/api/market/datasets/import",
        data={"symbol": "NVDA", "adjustment": "raw", "format": "csv"},
        files={"file": ("mix.csv", _bars_to_csv_bytes(mixed_adj, ["adjustment"]), "text/csv")},
    )
    assert r_mix.status_code == 422
    assert r_mix.json()["code"] == "BAR_IDENTITY_MISMATCH"

    r_ccy = client.post(
        "/api/market/datasets/import",
        data={"symbol": "0700.HK", "quote_currency": "USD", "format": "csv"},
        files={"file": ("hk.csv", _bars_to_csv_bytes(bars_120[:10]), "text/csv")},
    )
    assert r_ccy.status_code == 422
    assert r_ccy.json()["code"] == "BAR_IDENTITY_MISMATCH"

    # 3) Local research backtest with source_id="USER_IMPORTED" succeeds while default snapshot ignores USER_IMPORTED
    bt = client.post(
        "/api/backtest/run",
        json={"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y", "source_id": "USER_IMPORTED"},
    )
    assert bt.status_code == 200, bt.text
    assert bt.json()["success"] is True

    default_snap = client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert default_snap.status_code == 200
    assert default_snap.json()["source_id"] != "USER_IMPORTED"


def test_m2_async_jobs_lifecycle_idempotency_cancellation_ec08_and_crash_recovery(isolated_local_env):
    import database
    from jobs.runner import recover_interrupted_local_jobs
    from models.local_job import LocalResearchJob

    client: TestClient = isolated_local_env["client"]

    # 1) Submit backtest job with idempotency_key + verify 202 deduplication & 409 conflict
    sub1 = client.post(
        "/api/jobs",
        json={
            "job_type": "backtest",
            "idempotency_key": "idem-bt-001",
            "payload": {"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y"},
        },
    )
    assert sub1.status_code == 202, sub1.text
    job_id = sub1.json()["job_id"]
    assert len(sub1.json()["frozen_input_sha256"]) == 64

    sub_dup = client.post(
        "/api/jobs",
        json={
            "job_type": "backtest",
            "idempotency_key": "idem-bt-001",
            "payload": {"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y"},
        },
    )
    assert sub_dup.status_code == 202
    assert sub_dup.json()["job_id"] == job_id

    sub_conflict = client.post(
        "/api/jobs",
        json={
            "job_type": "backtest",
            "idempotency_key": "idem-bt-001",
            "payload": {"symbol": "0700.HK", "strategy_id": "ma_trend_cross", "period": "1y"},
        },
    )
    assert sub_conflict.status_code == 409
    assert sub_conflict.json()["code"] == "IDEMPOTENCY_KEY_CONFLICT"

    # Poll backtest job to SUCCEEDED
    final_job = None
    for _ in range(80):
        poll = client.get(f"/api/jobs/{job_id}").json()
        if poll["status"] in ("SUCCEEDED", "FAILED", "CANCELLED"):
            final_job = poll
            break
        time.sleep(0.05)
    assert final_job is not None and final_job["status"] == "SUCCEEDED", final_job
    assert final_job["validation_verdict"] in {
        "INSUFFICIENT_EVIDENCE",
        "ELIMINATED_OR_BELOW_THRESHOLD",
        "READY_FOR_NEXT_STAGE_SIM",
        "CONTINUE_RESEARCH",
    }
    assert len(final_job["result_sha256"]) == 64
    assert final_job["result"]["metrics"]["total_return_pct"] is not None

    # 2) Submit 5x5 parameter_sweep and cancel mid-flight -> CANCELLED with NULL result
    sw_sub = client.post(
        "/api/jobs",
        json={
            "job_type": "parameter_sweep",
            "payload": {
                "symbol": "NVDA",
                "strategy_id": "ma_trend_cross",
                "x_values": [5, 8, 10, 12, 15],
                "y_values": [25, 30, 35, 45, 60],
            },
        },
    )
    assert sw_sub.status_code == 202
    sw_id = sw_sub.json()["job_id"]
    assert sw_sub.json()["progress_total"] == 25

    c_resp = client.post(f"/api/jobs/{sw_id}/cancel")
    assert c_resp.status_code == 200, c_resp.text
    assert c_resp.json()["status"] == "CANCELLED"
    time.sleep(0.1)
    sw_after = client.get(f"/api/jobs/{sw_id}").json()
    assert sw_after["status"] == "CANCELLED"
    assert sw_after["result"] is None
    assert sw_after["result_sha256"] is None

    # 3) Crash recovery marks stale RUNNING row from dead worker_run_id as FAILED (INTERRUPTED_BY_RESTART)
    db = database.SessionLocal()
    try:
        db.add(
            LocalResearchJob(
                job_id="job_orphan_crash_01",
                job_type="backtest",
                status="RUNNING",
                stage="SIMULATING_EXECUTION",
                progress_done=1,
                progress_total=3,
                payload_json='{"symbol":"NVDA"}',
                frozen_input_sha256="a" * 64,
                worker_run_id="dead_pid_0000",
                created_at_utc="2026-11-28T00:00:00Z",
                started_at_utc="2026-11-28T00:00:01Z",
            )
        )
        db.commit()
    finally:
        db.close()

    recovered_n = recover_interrupted_local_jobs()
    assert recovered_n >= 1
    orphan_state = client.get("/api/jobs/job_orphan_crash_01").json()
    assert orphan_state["status"] == "FAILED"
    assert orphan_state["error_code"] == "INTERRUPTED_BY_RESTART"
    assert orphan_state["result"] is None


def test_m2_e04_polars_12_factor_parity_and_e05_bit_exact_backtest_parity():
    from backtest.engine import BacktestEngine
    from backtest.robustness import run_2d_param_heatmap
    from backtest.validator import run_parameter_grid_accelerated
    from strategy_lab.factors import FACTOR_CATALOG, evaluate_cross_sectional_panel_factors

    rng = np.random.default_rng(2026)
    dates = _make_weekday_bars(115, seed=99)
    date_strs = [b["date"] for b in dates]

    panel: Dict[str, List[Dict[str, Any]]] = {}
    for idx in range(24):
        bars = _make_weekday_bars(115, start_price=40.0 + idx * 3.0, seed=100 + idx)
        for k, b in enumerate(bars):
            b["date"] = date_strs[k]
        if idx == 0:
            bars[35]["close"] = float("nan")
        elif idx == 1:
            for b in bars:
                b["open"] = b["high"] = b["low"] = b["close"] = 88.0
                b["volume"] = 0.0
        elif idx == 2:
            for k, b in enumerate(bars):
                b["earnings_surprise"] = 0.06 if k == 42 else 0.0
                b["taker_buy_ratio"] = 0.58
                b["funding_rate"] = 0.00015
        panel[f"P{idx:03d}"] = bars
    panel["IPO12"] = panel["P003"][:12]

    res_polars = evaluate_cross_sectional_panel_factors(panel, horizon=5, engine="polars")
    res_pandas = evaluate_cross_sectional_panel_factors(panel, horizon=5, engine="pandas")
    assert res_polars["success"] is True and res_pandas["success"] is True
    assert res_polars["symbols"] == res_pandas["symbols"]
    assert "IPO12" not in res_polars["symbols"]

    pl_by_id = {f["factor_id"]: f for f in res_polars["factors"]}
    pd_by_id = {f["factor_id"]: f for f in res_pandas["factors"]}
    for fid in FACTOR_CATALOG:
        fp, fd = pl_by_id[fid], pd_by_id[fid]
        assert fp["cs_days"] == fd["cs_days"], fid
        for key in ("mean_cs_rank_ic", "cs_icir", "positive_ic_days_pct"):
            if fd.get(key) is None:
                assert fp.get(key) is None
            else:
                assert abs(float(fp[key]) - float(fd[key])) <= 1e-9, (fid, key, fp, fd)

    # E05: 100% bit-for-bit trade, fee, equity & metric equality across US, CN (T+1 + limit + suspension), HK, CRYPTO
    cn_bars = _make_weekday_bars(180, start_price=25.0, seed=301)
    cn_bars[60]["volume"] = 0.0  # Suspension lockout bar
    prev_c = cn_bars[89]["close"]
    lim_up = round(prev_c * 1.10, 2)
    cn_bars[90]["open"] = cn_bars[90]["high"] = cn_bars[90]["low"] = cn_bars[90]["close"] = lim_up

    market_cases = [
        ("NVDA", _make_weekday_bars(220, start_price=120.0, seed=401)),
        ("600519.SH", cn_bars),
        ("0700.HK", _make_weekday_bars(200, start_price=350.0, seed=402)),
        ("BTC-USDT", _make_weekday_bars(200, start_price=65000.0, seed=403)),
    ]
    for sym, m_bars in market_cases:
        bt_acc = BacktestEngine.run_backtest(
            sym,
            m_bars,
            strategy_id="ma_trend_cross",
            partial_tp_pct=0.06,
            trailing_stop_pct=0.05,
            engine_mode="accelerated",
        )
        bt_base = BacktestEngine.run_backtest(
            sym,
            m_bars,
            strategy_id="ma_trend_cross",
            partial_tp_pct=0.06,
            trailing_stop_pct=0.05,
            engine_mode="baseline",
        )
        assert bt_acc == bt_base, f"E05 parity mismatch on {sym}"

    hm_bars = market_cases[0][1]
    hm_acc = run_2d_param_heatmap(
        symbol="NVDA",
        bars=hm_bars,
        strategy_id="ma_trend_cross",
        x_values=[5, 10, 15],
        y_values=[25, 40, 55],
        engine_mode="accelerated",
    )
    hm_base = run_2d_param_heatmap(
        symbol="NVDA",
        bars=hm_bars,
        strategy_id="ma_trend_cross",
        x_values=[5, 10, 15],
        y_values=[25, 40, 55],
        engine_mode="baseline",
    )
    assert hm_acc == hm_base

    # Bounded multiprocessing (max_workers=2) exact parity
    cands = [({"fast_period": fp, "slow_period": sp}, {"stop_loss_pct": 0.06, "take_profit_pct": 0.15}) for fp in (5, 10, 15) for sp in (25, 40)]
    mp_res = run_parameter_grid_accelerated(
        symbol="NVDA", bars=hm_bars, strategy_id="ma_trend_cross", param_candidates=cands, max_workers=2
    )
    seq_res = run_parameter_grid_accelerated(
        symbol="NVDA", bars=hm_bars, strategy_id="ma_trend_cross", param_candidates=cands, max_workers=1
    )
    assert mp_res == seq_res
