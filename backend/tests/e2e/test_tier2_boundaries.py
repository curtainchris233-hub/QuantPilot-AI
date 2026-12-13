"""Tier 2 E2E Tests — Boundary, Corner & Negative Cases (80 tests: 16 modules × 5).

Derived strictly from `TEST_INFRA.md §5`, `PROJECT.md § Interface Contracts`,
`INV-01..INV-08`, and `H1..H11`.
"""

from __future__ import annotations

import concurrent.futures
import importlib.util
import json
import logging
import math
import re
import time
import warnings
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
import redis

pytestmark = pytest.mark.tier2


# ===========================================================================
# F3 — Cross-Market Symbol Normalization Boundaries (5 tests)
# ===========================================================================
def test_t2_f3_01_empty_and_whitespace_raise_invalid_symbol():
    from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity

    assert issubclass(InvalidSymbolError, ValueError)
    for bad in ("", "   ", "\t\n"):
        with pytest.raises(InvalidSymbolError):
            resolve_symbol_identity(bad)


def test_t2_f3_02_injection_and_traversal_raise_invalid_symbol(client, provider_harness):
    from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity

    for bad in ("AAPL; DROP TABLE", "../../etc/passwd", "NVDA\x00", "<script>"):
        with pytest.raises(InvalidSymbolError):
            resolve_symbol_identity(bad)

    provider_harness.reset_call_log()
    res = client.get("/api/research/AAPL;DROP")
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == "INVALID_SYMBOL"
    assert len(provider_harness.call_log) == 0


def test_t2_f3_03_overlength_and_numeric_garbage_raise():
    from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity

    for bad in ("TOOLONGSYMBOL1234567", "123456789", "!@#$"):
        with pytest.raises(InvalidSymbolError):
            resolve_symbol_identity(bad)


def test_t2_f3_04_case_whitespace_and_suffix_synonyms():
    from data_gateway.symbols import resolve_symbol_identity

    assert resolve_symbol_identity("  brk.b  ")["canonical"] == "BRK.B"
    assert resolve_symbol_identity("600519.ss")["canonical"] == "600519.SH"
    assert resolve_symbol_identity("000001.sz")["canonical"] == "000001.SZ"
    assert resolve_symbol_identity("0005.hk")["canonical"] == "0005.HK"


def test_t2_f3_05_http_boundary_enforcement_malformed_symbols(client, provider_harness):
    provider_harness.reset_call_log()
    endpoints = [
        ("/api/market/quote/AAPL;DROP", (400, 422)),
        ("/api/market/bars/INVALID!!", (400, 422)),
        ("/api/scoring/evaluate/INVALID!!", (400, 422)),
        ("/api/research/INVALID!!", (400,)),
    ]
    for url, allowed_codes in endpoints:
        res = client.get(url)
        assert res.status_code in allowed_codes, f"{url} returned {res.status_code}: {res.text}"
        assert res.status_code != 500
        detail = res.json().get("detail")
        if url.startswith("/api/research/"):
            assert isinstance(detail, dict) and detail.get("code") == "INVALID_SYMBOL"
        elif isinstance(detail, dict):
            assert detail.get("code") != "NO_PRICE_DATA", f"{url} skipped symbol validation: {detail}"
    assert len(provider_harness.call_log) == 0


# ===========================================================================
# F4 — Multi-Source Fallback Chain Boundaries (5 tests)
# ===========================================================================
def test_t2_f4_01_total_outage_with_warm_db_returns_stale(client, provider_harness, e2e_helpers):
    from data_gateway.gateway import gateway

    # Warm DB with real live fetch first
    q1 = client.get("/api/market/quote/NVDA")
    b1 = client.get("/api/market/bars/NVDA?period=6mo")
    assert q1.status_code == 200 and b1.status_code == 200
    warm_price = q1.json()["price"]
    assert warm_price > 0

    # Inject total outage & clear in-memory cache so gateway must fall back to persisted DB
    e2e_helpers.clear_runtime_caches()
    provider_harness.fail_all_live_providers(symbol="NVDA", error=503)

    q2 = client.get("/api/market/quote/NVDA?refresh=true")
    assert q2.status_code == 200
    q2_data = q2.json()
    assert q2_data["quality_status"] == "STALE"
    assert q2_data["price"] == pytest.approx(warm_price, abs=0.05)

    bars, prov = gateway.get_bars_with_provenance("NVDA", period="6mo", force_refresh=True)
    assert len(bars) >= 60
    assert prov["quality_status"] == "STALE"


def test_t2_f4_02_total_outage_cold_db_zero_fabrication(client, provider_harness):
    provider_harness.fail_all_live_providers(symbol="UNKNOWNXYZ", error=503)

    q_res = client.get("/api/market/quote/UNKNOWNXYZ")
    assert q_res.status_code == 404

    b_res = client.get("/api/market/bars/UNKNOWNXYZ")
    assert b_res.status_code == 404

    batch = client.get("/api/market/quotes?symbols=UNKNOWNXYZ")
    assert batch.status_code == 200
    items = batch.json()
    assert isinstance(items, list) and len(items) == 1
    item = items[0]
    assert item["quality_status"] == "UNAVAILABLE"
    assert (item.get("price") or 0) <= 0
    assert item.get("error")


def test_t2_f4_03_yahoo_v8_adjclose_split_consistency(client, provider_harness, e2e_helpers):
    raw_bars = e2e_helpers.generate_ohlcv_bars(count=120, start_price=200.0, volatility=0.008, seed=4031)
    # 2:1 split: adjclose = 0.5 * raw close -> all OHLC must scale proportionally (~100)
    provider_harness.register_symbol("SPLT", bars=raw_bars, adj_factor=0.5)

    res = client.get("/api/market/bars/SPLT?period=6mo")
    assert res.status_code == 200
    bars = res.json()
    assert len(bars) >= 60
    for b in bars:
        assert b["open"] > 0 and b["close"] > 0
        assert b["low"] <= min(b["open"], b["close"]) + 1e-6
        assert b["high"] >= max(b["open"], b["close"]) - 1e-6
    # Verify adjusted scaling applied consistently (around ~100, NOT open=200/close=100)
    assert 60.0 <= bars[0]["close"] <= 140.0
    assert 60.0 <= bars[0]["open"] <= 140.0


def test_t2_f4_04_corrupt_and_non_finite_provider_rows_sanitized_or_fallback(client, provider_harness, e2e_helpers):
    # Use dynamic recent trading dates so calendar-window `period=1y` never slices valid rows out
    d1, d2, d3, d4, d5, d6, valid_date = e2e_helpers.generate_trading_dates(7)
    yahoo_ts = [
        int(datetime.strptime(d, "%Y-%m-%d").replace(hour=15, tzinfo=timezone.utc).timestamp())
        for d in (d1, d2, d3)
    ]

    # Case 1: Yahoo returns ALL corrupt rows -> must fail Yahoo and fall back cleanly to next provider
    corrupt_yahoo = {
        "chart": {
            "result": [
                {
                    "meta": {"symbol": "CRPT", "currency": "USD", "exchangeTimezoneName": "America/New_York"},
                    "timestamp": yahoo_ts,
                    "indicators": {
                        "quote": [
                            {
                                "open": [0.0, -10.0, None],
                                "high": [5.0, 2.0, 10.0],
                                "low": [10.0, 5.0, 12.0],
                                "close": [0.0, -5.0, None],
                                "volume": [100, -1, 0],
                            }
                        ]
                    },
                }
            ],
            "error": None,
        }
    }
    # MD-5: include positive Close > 0 rows with invalid OHLC (High < Low, Open <= 0, Low <= 0)
    # alongside Close=0, Close=-5, Close=NaN on active fallback provider (Tencent; Stooq retired under ADR-05)
    # — ONLY `valid_date` may survive!
    corrupt_tencent_rows = [
        [d1, "100", "0", "90", "110", "1000"],
        [d2, "-5", "-5", "10", "1", "1000"],
        [d3, "NaN", "NaN", "NaN", "NaN", "1000"],
        [d4, "100", "102", "90", "110", "1000"],
        [d5, "-5", "102", "105", "98", "1000"],
        [d6, "100", "102", "105", "-2", "1000"],
        [valid_date, "100", "103", "105", "98", "500000"],
    ]
    corrupt_tencent = {
        "code": 0,
        "msg": "",
        "data": {"usCRPT": {"qfqday": corrupt_tencent_rows, "day": corrupt_tencent_rows}},
    }
    provider_harness.register_symbol(
        "CRPT",
        raw_yahoo_override=corrupt_yahoo,
        raw_tencent_kline_override=corrupt_tencent,
    )
    provider_harness.fail_provider("yfinance", error=RuntimeError("yf down"), symbol="CRPT")

    res = client.get("/api/market/bars/CRPT?period=1y")
    assert res.status_code == 200
    bars = res.json()
    assert len(bars) == 1
    assert bars[0]["date"] == valid_date
    assert bars[0]["close"] == pytest.approx(103.0, abs=0.01)


def test_t2_f4_05_market_timezone_bar_date_conversion(client, provider_harness, e2e_helpers):
    # Pick a recent Tue–Fri date so 01:30 UTC falls on (anchor - 1) in America/New_York and (anchor) in Asia/Shanghai
    anchor = e2e_helpers.latest_weekday()
    while anchor.weekday() == 0:
        anchor -= timedelta(days=3)
    boundary_dt = datetime(anchor.year, anchor.month, anchor.day, 1, 30, 0, tzinfo=timezone.utc)
    boundary_ts = int(boundary_dt.timestamp())
    expected_us_date = boundary_dt.astimezone(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
    expected_cn_date = boundary_dt.astimezone(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d")
    assert expected_us_date != expected_cn_date

    single_bar = [{"date": expected_us_date, "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "volume": 100000.0}]

    provider_harness.register_symbol(
        "TZUS",
        bars=single_bar,
        currency="USD",
        timezone_name="America/New_York",
        market="us_equity",
        custom_timestamps=[boundary_ts],
    )
    provider_harness.register_symbol(
        "600999.SH",
        bars=single_bar,
        currency="CNY",
        timezone_name="Asia/Shanghai",
        market="a_share",
        custom_timestamps=[boundary_ts],
    )
    provider_harness.fail_provider("tencent", error=503, symbol="600999.SH")

    us_bars = client.get("/api/market/bars/TZUS?period=1y").json()
    cn_bars = client.get("/api/market/bars/600999.SH?period=1y").json()
    assert us_bars[-1]["date"] == expected_us_date
    assert cn_bars[-1]["date"] == expected_cn_date


# ===========================================================================
# F5 — Incremental OHLCV Persistence & Period Slicing Boundaries (5 tests)
# ===========================================================================
def test_t2_f5_01_duplicate_dates_within_single_response_deduplicated(client, provider_harness, isolated_db, e2e_helpers):
    from models.market import HistoricalBar

    d1, d2 = e2e_helpers.generate_trading_dates(2)
    dt1 = datetime.strptime(d1, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    dt2 = datetime.strptime(d2, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    ts_day1_a = int(dt1.replace(hour=15).timestamp())
    ts_day1_b = int(dt1.replace(hour=20).timestamp())
    ts_day2 = int(dt2.replace(hour=15).timestamp())
    dup_yahoo = {
        "chart": {
            "result": [
                {
                    "meta": {"symbol": "DUPD", "currency": "USD", "exchangeTimezoneName": "America/New_York"},
                    "timestamp": [ts_day1_a, ts_day1_b, ts_day2],
                    "indicators": {
                        "quote": [
                            {
                                "open": [100.0, 101.0, 103.0],
                                "high": [102.0, 104.0, 106.0],
                                "low": [99.0, 100.0, 102.0],
                                "close": [101.0, 103.0, 105.0],
                                "volume": [1000, 2000, 3000],
                            }
                        ]
                    },
                }
            ],
            "error": None,
        }
    }
    provider_harness.register_symbol("DUPD", raw_yahoo_override=dup_yahoo)

    res = client.get("/api/market/bars/DUPD?period=1y")
    assert res.status_code == 200
    bars = res.json()
    assert len(bars) == 2
    assert len({b["date"] for b in bars}) == 2

    db = isolated_db["SessionLocal"]()
    try:
        rows = db.query(HistoricalBar).filter(HistoricalBar.symbol == "DUPD").all()
        assert len(rows) == 2
    finally:
        db.close()


def test_t2_f5_02_interval_case_and_alias_handling(client):
    lens = {}
    for iv in ("1d", "1D", "1wk", "1W", "1mo", "1M"):
        res = client.get(f"/api/market/bars/NVDA?period=1y&interval={iv}")
        assert res.status_code == 200, f"interval={iv} failed: {res.status_code}"
        bars = res.json()
        assert isinstance(bars, list) and len(bars) >= 6
        dates = [b["date"] for b in bars]
        assert dates == sorted(dates)
        lens[iv] = len(bars)

    assert lens["1d"] == lens["1D"]
    assert lens["1wk"] == lens["1W"]
    assert lens["1mo"] == lens["1M"]
    assert lens["1mo"] < lens["1wk"] < lens["1d"]


def test_t2_f5_03_extreme_period_boundaries(client, provider_harness, e2e_helpers):
    short_40 = e2e_helpers.generate_ohlcv_bars(count=40, start_price=75.0, seed=5032)
    provider_harness.register_symbol("SHRT40", bars=short_40)
    r_5y = client.get("/api/market/bars/SHRT40?period=5y")
    assert r_5y.status_code == 200
    assert len(r_5y.json()) == 40

    long_500 = e2e_helpers.generate_ohlcv_bars(count=500, start_price=75.0, seed=5033)
    provider_harness.register_symbol("LONG500", bars=long_500)
    assert client.get("/api/market/bars/LONG500?period=2y").status_code == 200
    r_1mo = client.get("/api/market/bars/LONG500?period=1mo")
    assert r_1mo.status_code == 200
    assert 15 <= len(r_1mo.json()) <= 30

    # MD-2(a) 5y expansion: DB holds 300 bars, provider has 700 bars -> period=5y must expand DB to >500 bars
    full_700 = e2e_helpers.generate_ohlcv_bars(count=700, start_price=60.0, seed=5036)
    provider_harness.register_symbol("EXP5Y", bars=full_700[-300:])
    r_prime = client.get("/api/market/bars/EXP5Y?period=1y")
    assert r_prime.status_code == 200
    assert len(r_prime.json()) <= 300

    provider_harness.register_symbol("EXP5Y", bars=full_700)
    e2e_helpers.clear_runtime_caches()
    r_exp = client.get("/api/market/bars/EXP5Y?period=5y")
    assert r_exp.status_code == 200
    assert len(r_exp.json()) > 500


def test_t2_f5_04_corrupted_bar_sanitization_before_persistence(client, provider_harness, isolated_db, e2e_helpers):
    from models.market import HistoricalBar

    d1, d2 = e2e_helpers.generate_trading_dates(2)
    ts1 = int(datetime.strptime(d1, "%Y-%m-%d").replace(hour=15, tzinfo=timezone.utc).timestamp())
    ts2 = int(datetime.strptime(d2, "%Y-%m-%d").replace(hour=15, tzinfo=timezone.utc).timestamp())
    mixed_yahoo = {
        "chart": {
            "result": [
                {
                    "meta": {"symbol": "SANB", "currency": "USD", "exchangeTimezoneName": "America/New_York"},
                    "timestamp": [ts1, ts2],
                    "indicators": {
                        "quote": [
                            {
                                "open": [100.0, 102.0],
                                # Bar 1 has high < close and negative volume; Bar 2 is clean
                                "high": [99.0, 106.0],
                                "low": [103.0, 101.0],
                                "close": [104.0, 105.0],
                                "volume": [-100.0, 50000.0],
                            }
                        ]
                    },
                }
            ],
            "error": None,
        }
    }
    provider_harness.register_symbol("SANB", raw_yahoo_override=mixed_yahoo)

    res = client.get("/api/market/bars/SANB?period=1y")
    assert res.status_code == 200
    db = isolated_db["SessionLocal"]()
    try:
        rows = db.query(HistoricalBar).filter(HistoricalBar.symbol == "SANB").all()
        assert len(rows) >= 1
        for r in rows:
            assert r.open > 0 and r.close > 0
            assert r.low <= min(r.open, r.close) + 1e-6
            assert r.high >= max(r.open, r.close) - 1e-6
            assert r.volume >= 0
    finally:
        db.close()


def test_t2_f5_05_zero_valid_bars_cold_db_returns_404(client, provider_harness):
    provider_harness.register_symbol("EMPTYBAR", bars=[])
    provider_harness.fail_provider("yahoo_v8", error="empty", symbol="EMPTYBAR")
    provider_harness.fail_provider("yfinance", error=RuntimeError("empty"), symbol="EMPTYBAR")
    provider_harness.fail_provider("tencent", error=500, symbol="EMPTYBAR")
    provider_harness.fail_provider("stooq", error=404, symbol="EMPTYBAR")

    res = client.get("/api/market/bars/EMPTYBAR?period=1y")
    assert res.status_code == 404


# ===========================================================================
# F6 — Dual-Mode Cache & Health Probe Boundaries (5 tests)
# ===========================================================================
def test_t2_f6_01_ttl_expiration_boundary(monkeypatch, e2e_helpers):
    cache = e2e_helpers.make_dual_mode_cache(monkeypatch, use_redis=False)
    cache.set("ttl:key", {"val": 123}, ttl_seconds=1)
    assert cache.get("ttl:key") == {"val": 123}
    misses_before = cache.stats()["misses"]

    time.sleep(1.05)
    assert cache.get("ttl:key") is None
    assert cache.stats()["misses"] >= misses_before + 1


def test_t2_f6_02_lru_capacity_eviction_boundary(monkeypatch, e2e_helpers):
    cache = e2e_helpers.make_dual_mode_cache(monkeypatch, use_redis=False, max_memory_items=3)
    cache.set("k1", 1, ttl_seconds=60)
    cache.set("k2", 2, ttl_seconds=60)
    cache.set("k3", 3, ttl_seconds=60)
    # Touch k1 so k2 becomes least-recently-used
    assert cache.get("k1") == 1
    cache.set("k4", 4, ttl_seconds=60)

    assert cache.get("k2") is None
    assert cache.get("k1") == 1
    assert cache.get("k3") == 3
    assert cache.get("k4") == 4
    stats = cache.stats()
    assert stats["memory_entries"] <= 3
    assert stats["evictions"] >= 1


def test_t2_f6_03_redis_failure_degradation_and_cooldown(client, monkeypatch, fake_redis_state, e2e_helpers):
    fake_redis_state.set_error(redis.exceptions.ConnectionError("redis unreachable"))
    cache = e2e_helpers.reconfigure_gateway_cache(
        monkeypatch,
        use_redis=True,
        redis_url="redis://localhost:6379/0",
        reconnect_cooldown_seconds=30.0,
    )
    ops_after_init = fake_redis_state.total_ops()

    for i in range(6):
        cache.set(f"k:{i}", {"i": i}, ttl_seconds=60)
        assert cache.get(f"k:{i}") == {"i": i}

    # Cooldown must prevent hammering Redis on every single get/set call
    ops_during_loop = fake_redis_state.total_ops() - ops_after_init
    assert ops_during_loop <= 2
    assert cache.stats()["backend_mode"] == "memory_lru"

    res = client.get("/api/settings/health")
    assert res.status_code == 200
    body = res.json()
    assert body["redis_configured"] is True
    assert body["redis_connected"] is False
    assert body["redis_error"] is not None
    assert "进程内缓存" in body["cache_type"]


def test_t2_f6_04_concurrent_thread_safety_stress(monkeypatch, fake_redis_state, e2e_helpers):
    cache = e2e_helpers.make_dual_mode_cache(
        monkeypatch, use_redis=True, redis_url="redis://localhost:6379/0", max_memory_items=64
    )

    def _worker(tid: int) -> int:
        for step in range(25):
            if tid == 7 and step == 10:
                fake_redis_state.set_error(redis.exceptions.ConnectionError("mid-flight drop"))
            key = f"grp:{tid % 4}:item:{step}"
            cache.set(key, {"tid": tid, "step": step}, ttl_seconds=30)
            _ = cache.get(key)
            if step % 10 == 0:
                cache.invalidate_prefix(f"grp:{tid % 4}:")
            _ = cache.stats()
        return tid

    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        futures = [pool.submit(_worker, i) for i in range(16)]
        results = [f.result(timeout=15) for f in futures]

    assert sorted(results) == list(range(16))
    stats = cache.stats()
    assert stats["memory_entries"] <= 64
    assert stats["hits"] >= 0 and stats["misses"] >= 0


def test_t2_f6_05_db_outage_honesty_in_health(client, monkeypatch):
    import api.settings as settings_api
    import database as db_mod

    def _broken_connect(*args, **kwargs):
        raise RuntimeError("simulated DB failure")

    monkeypatch.setattr(db_mod.engine, "connect", _broken_connect)
    if hasattr(settings_api, "engine"):
        monkeypatch.setattr(settings_api.engine, "connect", _broken_connect)

    res = client.get("/api/settings/health")
    assert res.status_code == 200
    data = res.json()
    assert data["database_connected"] is False
    assert data["database_error"]
    assert data["status"] == "DEGRADED"


# ===========================================================================
# F7 — Real Financial Fundamentals Boundaries (5 tests)
# ===========================================================================
def test_t2_f7_01_explicit_is_not_none_real_zero_preservation(provider_harness, e2e_helpers):
    from data_gateway.gateway import gateway

    provider_harness.register_symbol(
        "ZERO",
        yf_info=e2e_helpers.make_zero_metrics_yf_info("ZERO"),
        pe_ratio=20.0,
    )
    snap = gateway.get_fundamentals("ZERO", force_refresh=True)
    assert snap["dividend_yield"] is not None and snap["dividend_yield"] == 0.0
    assert snap["debt_to_equity"] is not None and snap["debt_to_equity"] == 0.0
    assert snap["revenue_growth_yoy"] is not None and snap["revenue_growth_yoy"] == 0.0
    assert snap["gross_margin"] is not None and snap["gross_margin"] == 0.0


def test_t2_f7_02_missing_metrics_strictly_none_no_sentinels(provider_harness):
    from data_gateway.gateway import gateway

    minimal_info = {
        "symbol": "MISSF",
        "shortName": "Missing Fields Corp",
        "regularMarketPrice": 60.0,
        "marketCap": 10_000_000_000,
    }
    provider_harness.register_symbol(
        "MISSF",
        yf_info=minimal_info,
        pe_ratio=None,
        pb_ratio=None,
        market_cap=10_000_000_000.0,
    )
    snap = gateway.get_fundamentals("MISSF", force_refresh=True)
    for field in ("roe", "gross_margin", "free_cash_flow", "pe_ttm", "beta", "next_earnings_days"):
        assert snap[field] is None, f"Expected None for missing {field}, got {snap[field]!r}"


def test_t2_f7_03_peg_edge_cases_negative_pe_or_tiny_growth(provider_harness):
    from data_gateway.gateway import gateway

    cases = [
        ("PEGN", {"symbol": "PEGN", "shortName": "NegPE", "regularMarketPrice": 20.0, "trailingPE": -10.0, "earningsGrowth": 0.30}),
        ("PEGT", {"symbol": "PEGT", "shortName": "TinyG", "regularMarketPrice": 20.0, "trailingPE": 25.0, "earningsGrowth": 0.005, "revenueGrowth": 0.005}),
        ("PEGX", {"symbol": "PEGX", "shortName": "NoG", "regularMarketPrice": 20.0, "trailingPE": 25.0}),
        # MD-6(b): real 0.0 earningsGrowth must NOT fall through to revenueGrowth via falsy `or`
        ("PEGZ", {"symbol": "PEGZ", "shortName": "ZeroEarnG", "regularMarketPrice": 20.0, "trailingPE": 25.0, "earningsGrowth": 0.0, "revenueGrowth": 0.25}),
    ]
    for sym, info in cases:
        provider_harness.register_symbol(sym, yf_info=info, pe_ratio=info["trailingPE"])
        snap = gateway.get_fundamentals(sym, force_refresh=True)
        assert snap["peg_ratio"] is None, f"Expected peg_ratio=None for {sym}, got {snap['peg_ratio']}"


def test_t2_f7_04_fundamentals_outage_warm_db_returns_stale(provider_harness, e2e_helpers):
    from data_gateway.gateway import gateway

    first = gateway.get_fundamentals("NVDA", force_refresh=True)
    assert first["pe_ttm"] == pytest.approx(28.0, abs=0.1)

    e2e_helpers.clear_runtime_caches()
    provider_harness.fail_provider("yfinance_info", error=RuntimeError("yf down"), symbol="NVDA")
    provider_harness.fail_provider("yfinance", error=RuntimeError("yf down"), symbol="NVDA")
    provider_harness.fail_provider("tencent", error=503, symbol="NVDA")

    stale = gateway.get_fundamentals("NVDA", force_refresh=True)
    assert stale["pe_ttm"] == pytest.approx(28.0, abs=0.1)
    assert stale["provenance"]["quality_status"] == "STALE"


def test_t2_f7_05_fundamentals_outage_cold_db_does_not_crash_scoring(client, provider_harness, e2e_helpers):
    from data_gateway.gateway import gateway

    bars = e2e_helpers.generate_ohlcv_bars(count=120, start_price=90.0, seed=7051)
    provider_harness.register_symbol("NOFUND", bars=bars, pe_ratio=None, pb_ratio=None, market_cap=None, yf_info={})
    provider_harness.fail_provider("yfinance_info", error=RuntimeError("fundamentals unavailable"), symbol="NOFUND")
    provider_harness.fail_provider("tencent", error=503, symbol="NOFUND")

    fund = gateway.get_fundamentals("NOFUND", force_refresh=True)
    if fund is not None:
        assert isinstance(fund, dict)
        for num_field in (
            "pe_ttm", "roe", "gross_margin", "operating_margin", "revenue_growth_yoy",
            "earnings_growth_yoy", "debt_to_equity", "current_ratio", "fcf_to_revenue",
            "beta", "next_earnings_days",
        ):
            assert fund.get(num_field) is None, f"Expected None for {num_field} on cold outage, got {fund.get(num_field)!r}"
        if isinstance(fund.get("provenance"), dict):
            assert fund["provenance"].get("quality_status") == "UNAVAILABLE"

    res = client.get("/api/scoring/evaluate/NOFUND")
    assert res.status_code == 200
    data = res.json()
    assert data["provenance"]["investment"]["method"] == "measured_v2"
    assert data["investment_score"] == 50.0
    assert 0.0 <= data["composite_score"] <= 100.0


# ===========================================================================
# F8 — Telemetry, `tzdata` & Account Init Boundaries (5 tests)
# ===========================================================================
def test_t2_f8_01_empty_db_market_status_returns_empty_array(client):
    res = client.get("/api/market/status")
    assert res.status_code == 200
    assert res.json() == []


def test_t2_f8_02_repeated_failures_increment_error_count_and_truncate_details(client, provider_harness, e2e_helpers):
    huge_msg = "X" * 2000
    provider_harness.fail_provider("yahoo_v8", error=RuntimeError(huge_msg), symbol="NVDA")

    counts = []
    for _ in range(3):
        e2e_helpers.clear_runtime_caches()
        client.get("/api/market/quote/NVDA?refresh=true")
        rows = {r["source"]: r for r in client.get("/api/market/status").json()}
        assert "yahoo_v8" in rows
        counts.append(rows["yahoo_v8"]["error_count"])

    assert counts[0] >= 1
    assert counts[0] < counts[1] < counts[2]
    details = rows["yahoo_v8"]["details"] or ""
    assert len(details) <= 1024


def test_t2_f8_03_provider_recovery_flips_degraded_to_healthy(client, provider_harness, e2e_helpers):
    provider_harness.fail_provider("yahoo_v8", error=500, symbol="NVDA")
    client.get("/api/market/quote/NVDA?refresh=true")
    rows_fail = {r["source"]: r for r in client.get("/api/market/status").json()}
    assert rows_fail["yahoo_v8"]["status"] == "DEGRADED"

    provider_harness.clear_failures()
    e2e_helpers.clear_runtime_caches()
    q_ok = client.get("/api/market/quote/NVDA?refresh=true")
    assert q_ok.status_code == 200
    rows_ok = {r["source"]: r for r in client.get("/api/market/status").json()}
    assert rows_ok["yahoo_v8"]["status"] == "HEALTHY"
    assert rows_ok["yahoo_v8"]["last_sync"] is not None


def test_t2_f8_04_idempotent_ensure_default_account_preserves_cash(isolated_db):
    from database import ensure_default_account
    from models.trade import SimulatedAccount

    db = isolated_db["SessionLocal"]()
    try:
        acc = db.query(SimulatedAccount).first()
        assert acc is not None
        acc.cash = 88888.0
        db.commit()
    finally:
        db.close()

    for _ in range(3):
        ensured = ensure_default_account()
        assert ensured is not None
        assert ensured.cash == pytest.approx(88888.0, abs=0.01)

    db = isolated_db["SessionLocal"]()
    try:
        all_rows = db.query(SimulatedAccount).all()
        assert len(all_rows) == 1
        assert all_rows[0].cash == pytest.approx(88888.0, abs=0.01)
    finally:
        db.close()


def test_t2_f8_05_order_confirmation_idempotency_and_insufficient_cash(client):
    """V-08: legacy /api/signals/confirm-order is permanently retired (HTTP 410 Gone)."""
    payload = {
        "symbol": "NVDA",
        "side": "BUY",
        "shares": 10,
        "price": 150.0,
        "idempotency_key": "e2e-idem-key-001",
    }
    first = client.post("/api/signals/confirm-order", json=payload)
    assert first.status_code == 410
    assert first.json()["detail"]["code"] == "ENDPOINT_RETIRED"

    second = client.post("/api/signals/confirm-order", json=payload)
    assert second.status_code == 410
    assert second.json()["detail"]["code"] == "ENDPOINT_RETIRED"

    # Oversized payload also rejected unconditionally with HTTP 410 Gone
    too_big = client.post(
        "/api/signals/confirm-order",
        json={"symbol": "NVDA", "side": "BUY", "shares": 100000, "price": 500.0},
    )
    assert too_big.status_code == 410
    assert too_big.json()["detail"]["code"] == "ENDPOINT_RETIRED"


# ===========================================================================
# F9 — Unified Upstream Adapters Boundaries (5 tests)
# ===========================================================================
def test_t2_f9_01_missing_adapter_paths_degrade_to_standalone(client, monkeypatch, tmp_path):
    from config import settings

    monkeypatch.setattr(settings, "ADAPTERS_VR_PATH", str(tmp_path / "missing_vr"))
    monkeypatch.setattr(settings, "ADAPTERS_VT_PATH", str(tmp_path / "missing_vt"))
    monkeypatch.setattr(settings, "ADAPTERS_UZI_PATH", str(tmp_path / "missing_uzi"))

    res = client.get("/api/settings/adapters")
    assert res.status_code == 200
    adapters = res.json()["adapters"]
    for key in ("vibe_research", "vibe_trading", "uzi_skill"):
        assert adapters[key]["available"] is False
        assert adapters[key]["status"] == "STANDALONE_FALLBACK"


def test_t2_f9_02_corrupt_files_in_adapter_dirs_degrade_cleanly(client, monkeypatch, tmp_path):
    from config import settings

    vr_dir = tmp_path / "corrupt_vr"
    vt_dir = tmp_path / "corrupt_vt"
    uzi_dir = tmp_path / "corrupt_uzi"
    for d in (vr_dir, vt_dir, uzi_dir):
        d.mkdir(parents=True, exist_ok=True)
    # Write invalid binary garbage into potential upstream files
    (vr_dir / "README.md").write_bytes(b"\xff\xfe\x00corrupt")
    (vr_dir / "rules.yaml").write_text(":::invalid: [yaml", encoding="utf-8")
    (vt_dir / "pyproject.toml").write_text("not = [valid toml", encoding="utf-8")
    (uzi_dir / "SKILL.md").write_bytes(b"\x80\x81\x82")

    monkeypatch.setattr(settings, "ADAPTERS_VR_PATH", str(vr_dir))
    monkeypatch.setattr(settings, "ADAPTERS_VT_PATH", str(vt_dir))
    monkeypatch.setattr(settings, "ADAPTERS_UZI_PATH", str(uzi_dir))

    ad_res = client.get("/api/settings/adapters")
    assert ad_res.status_code == 200
    adapters = ad_res.json()["adapters"]
    assert isinstance(adapters, dict)
    assert set(adapters.keys()) == {"vibe_research", "vibe_trading", "uzi_skill"}
    for info in adapters.values():
        assert info["status"] in {"MOUNTED", "STANDALONE_FALLBACK"}

    sc_res = client.get("/api/scoring/evaluate/NVDA")
    assert sc_res.status_code == 200
    sc_data = sc_res.json()
    assert sc_data["provenance"]["investment"]["method"] == "measured_v2"
    for score_k in ("investment_score", "timing_score", "risk_score", "composite_score"):
        assert math.isfinite(sc_data[score_k]) and 0.0 <= sc_data[score_k] <= 100.0


def test_t2_f9_03_mounted_sibling_dirs_report_mounted(client, monkeypatch, tmp_path):
    from config import settings

    vr = tmp_path / "Vibe-Research"
    vt = tmp_path / "Vibe-Trading"
    uzi = tmp_path / "UZI-Skill"
    (vr / "calc").mkdir(parents=True)
    (vr / "README.md").write_text("# Vibe-Research\n", encoding="utf-8")
    (vt / "tools").mkdir(parents=True)
    (vt / "pyproject.toml").write_text('[project]\nname = "vibe-trading"\n', encoding="utf-8")
    (uzi / "agents").mkdir(parents=True)
    (uzi / "SKILL.md").write_text("# UZI-Skill\n", encoding="utf-8")

    monkeypatch.setattr(settings, "ADAPTERS_VR_PATH", str(vr))
    monkeypatch.setattr(settings, "ADAPTERS_VT_PATH", str(vt))
    monkeypatch.setattr(settings, "ADAPTERS_UZI_PATH", str(uzi))

    res = client.get("/api/settings/adapters")
    assert res.status_code == 200
    adapters = res.json()["adapters"]
    for key in ("vibe_research", "vibe_trading", "uzi_skill"):
        assert adapters[key]["available"] is True
        assert adapters[key]["status"] == "MOUNTED"


def test_t2_f9_04_thread_safe_concurrent_adapter_probes():
    from adapters.detector import AdaptersDetector
    from adapters.vibe_research_adapter import VibeResearchAdapter

    vr = VibeResearchAdapter()

    def _probe(i: int) -> dict:
        det = AdaptersDetector.detect_all()
        dig = vr.calculate_valuation_digestion(pe_ttm=30.0 + i, growth_rate=0.20)
        return {"det": det, "dig": dig}

    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        outputs = [f.result(timeout=15) for f in [pool.submit(_probe, i) for i in range(20)]]

    assert len(outputs) == 20
    assert all(o["dig"]["digestion_years"] is not None for o in outputs)


def test_t2_f9_05_vibe_trading_adapter_no_vaporware_chains(client, e2e_helpers):
    from adapters.vibe_trading_adapter import VibeTradingAdapter

    ad_res = client.get("/api/settings/adapters")
    assert ad_res.status_code == 200
    vt_api = ad_res.json()["adapters"]["vibe_trading"]

    adapter = VibeTradingAdapter()
    inspected = e2e_helpers.inspect_vibe_trading_adapter(adapter)
    assert inspected, "VibeTradingAdapter must expose fallback chains / status metadata"
    text = json.dumps({"api": vt_api, "adapter": inspected}, ensure_ascii=False).lower()
    assert any(real_src in text for real_src in ("yahoo_v8", "tencent", "yfinance", "stooq"))
    for unimplemented in ("finnhub", "polygon", "akshare", "tushare"):
        assert unimplemented not in text, f"Unimplemented source {unimplemented!r} advertised!"


# ===========================================================================
# F10 — Deterministic Technical Indicators Boundaries (5 tests)
# ===========================================================================
def test_t2_f10_01_flat_price_rsi_guard_and_zero_vol_dd(client, provider_harness, e2e_helpers):
    flat_90 = e2e_helpers.generate_ohlcv_bars(count=90, start_price=100.0, flat=True, seed=10101)
    provider_harness.register_symbol("FLAT90", bars=flat_90)

    compute_fn = e2e_helpers.discover_indicator_compute_fn()
    snap = e2e_helpers.invoke_indicator_fn(compute_fn, flat_90)

    rsi_key, rsi = e2e_helpers.pick_indicator(snap, "rsi_14", "rsi")
    assert rsi_key is not None, f"Missing RSI key in indicator snapshot: {list(snap.keys())}"
    assert rsi != 100.0
    if rsi is not None:
        assert math.isfinite(rsi) and abs(rsi - 50.0) <= 1.0

    vol_key, vol = e2e_helpers.pick_indicator(snap, "annual_volatility_60d", "annual_volatility", "volatility_60d", "ann_volatility_60d")
    dd_key, dd = e2e_helpers.pick_indicator(snap, "max_drawdown_252d", "max_drawdown", "drawdown_252d")
    dist_key, dist = e2e_helpers.pick_indicator(snap, "dist_from_52w_high", "distance_from_52w_high", "pct_from_52w_high", "dist_52w_high")
    atr_key, atr = e2e_helpers.pick_indicator(snap, "atr_14", "atr")

    assert vol_key is not None and vol == 0.0
    assert dd_key is not None and dd == 0.0
    assert dist_key is not None and dist == 0.0
    assert atr_key is not None and atr == 0.0

    res = client.get("/api/scoring/evaluate/FLAT90")
    assert res.status_code == 200
    data = res.json()
    assert math.isfinite(data["timing_score"])
    # Catch SC-1 falsy 0.0 turning zero volatility/drawdown into fabricated high-risk defaults
    assert data["breakdown"]["risk"]["volatility"] <= 20.0
    assert data["breakdown"]["risk"]["max_drawdown"] <= 20.0


def test_t2_f10_02_insufficient_bars_neutral_50_no_synthetic_defaults(e2e_helpers):
    from scoring.timing import TimingScorer

    for count in (0, 1, 5, 19):
        bars = e2e_helpers.generate_ohlcv_bars(count=count, start_price=100.0, seed=10200 + count)
        out = TimingScorer.evaluate("SHORT", bars)
        assert out["score"] == 50.0
        assert out["provenance"]["status"] in {"INSUFFICIENT_DATA", "PARTIAL"}
        assert isinstance(out["breakdown"], dict) and len(out["breakdown"]) >= 4
        assert all(v == 50.0 for v in out["breakdown"].values())

    # MD-11: scoring.indicators on 5 bars must either raise ValueError OR return None for uncomputable indicators
    short_5 = e2e_helpers.generate_ohlcv_bars(count=5, start_price=100.0, seed=10205)
    compute_fn = e2e_helpers.discover_indicator_compute_fn()
    try:
        snap5 = e2e_helpers.invoke_indicator_fn(compute_fn, short_5)
    except ValueError:
        snap5 = None
    if snap5 is not None:
        for aliases in (
            ("rsi_14", "rsi"),
            ("macd_hist", "macd_histogram", "macd_hist_norm", "macd_norm"),
            ("atr_14", "atr"),
            ("annual_volatility_60d", "annual_volatility", "volatility_60d"),
        ):
            _, val = e2e_helpers.pick_indicator(snap5, *aliases)
            assert val is None, f"Uncomputable indicator {aliases} on 5 bars must be None (no synthetic default), got {val!r}"


def test_t2_f10_03_extreme_penny_vs_mega_price_bars_finite(client, provider_harness, e2e_helpers):
    penny = e2e_helpers.generate_ohlcv_bars(count=120, start_price=0.05, volatility=0.015, seed=10301)
    mega = e2e_helpers.generate_ohlcv_bars(count=120, start_price=500_000.0, volatility=0.015, seed=10302)
    provider_harness.register_symbol("PENNY", bars=penny)
    provider_harness.register_symbol("MEGA", bars=mega)

    for sym in ("PENNY", "MEGA"):
        res = client.get(f"/api/scoring/evaluate/{sym}")
        assert res.status_code == 200
        data = res.json()
        for k in ("investment_score", "timing_score", "risk_score", "composite_score"):
            assert math.isfinite(data[k]) and 0.0 <= data[k] <= 100.0


def test_t2_f10_04_zero_volume_bars_graceful_none(client, provider_harness, e2e_helpers):
    normal_90 = e2e_helpers.generate_ohlcv_bars(count=90, start_price=100.0, seed=10400)
    zvol = e2e_helpers.generate_ohlcv_bars(count=90, start_price=100.0, zero_volume=True, seed=10401)
    provider_harness.register_symbol("ZVOL", bars=zvol)

    compute_fn = e2e_helpers.discover_indicator_compute_fn()
    snap_norm = e2e_helpers.invoke_indicator_fn(compute_fn, normal_90)
    vol_key, vol_norm = e2e_helpers.pick_indicator(snap_norm, "volume_ratio_20d", "volume_ratio")
    assert vol_key is not None and isinstance(vol_norm, (int, float)) and math.isfinite(vol_norm) and vol_norm > 0

    snap_zvol = e2e_helpers.invoke_indicator_fn(compute_fn, zvol)
    assert snap_zvol.get(vol_key) is None

    res = client.get("/api/scoring/evaluate/ZVOL")
    assert res.status_code == 200
    assert math.isfinite(res.json()["timing_score"])


def test_t2_f10_05_missing_or_short_benchmark_rs_graceful_none(client, provider_harness, e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=120, start_price=100.0, seed=10501)
    valid_bench = e2e_helpers.generate_ohlcv_bars(count=260, start_price=500.0, seed=10503)
    short_bench = e2e_helpers.generate_ohlcv_bars(count=5, start_price=500.0, seed=10502)

    compute_fn = e2e_helpers.discover_indicator_compute_fn()
    snap_valid = e2e_helpers.invoke_indicator_fn(compute_fn, bars, benchmark_bars=valid_bench)
    rs_key, rs_val = e2e_helpers.pick_indicator(snap_valid, "relative_strength_60d", "rs_60d", "relative_strength")
    assert rs_key is not None and isinstance(rs_val, (int, float)) and math.isfinite(rs_val)

    snap_none = e2e_helpers.invoke_indicator_fn(compute_fn, bars, benchmark_bars=None)
    snap_short = e2e_helpers.invoke_indicator_fn(compute_fn, bars, benchmark_bars=short_bench)
    assert snap_none.get(rs_key) is None
    assert snap_short.get(rs_key) is None

    provider_harness.fail_all_live_providers(symbol="SPY", error=503)
    res = client.get("/api/scoring/evaluate/NVDA")
    assert res.status_code == 200
    assert math.isfinite(res.json()["timing_score"])


# ===========================================================================
# F11 — `measured_v2` Investment Scorer Boundaries (5 tests)
# ===========================================================================
def test_t2_f11_01_partial_fundamentals_neutral_50_degradation(client, provider_harness, e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=120, start_price=100.0, seed=11101)
    provider_harness.register_symbol(
        "PART1",
        bars=bars,
        pe_ratio=22.0,
        pb_ratio=None,
        market_cap=60_000_000_000.0,
        yf_info=e2e_helpers.make_partial_yf_info("PART1", price=bars[-1]["close"], pe_ttm=22.0, roe=0.18),
    )

    res = client.get("/api/scoring/evaluate/PART1")
    assert res.status_code == 200
    data = res.json()
    bd = data["breakdown"]["investment"]
    prov = data["provenance"]["investment"]
    assert prov["method"] == "measured_v2"
    assert prov["measured_inputs"]["pe_ttm"] == pytest.approx(22.0, abs=0.1)
    assert prov["measured_inputs"]["roe"] == pytest.approx(0.18, abs=0.01)

    for missing_factor in ("quality", "growth", "health", "cash_flow"):
        assert bd[missing_factor] == 50.0, f"{missing_factor} must degrade to neutral 50.0, got {bd[missing_factor]}"
        assert prov["factor_status"][missing_factor] == "unavailable"
    assert len(prov["unavailable_inputs"]) >= 4


def test_t2_f11_02_single_sibling_partial_factor(client, provider_harness, e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=120, start_price=100.0, seed=11201)
    info = {
        "symbol": "SIBL",
        "shortName": "Sibling Partial Corp",
        "regularMarketPrice": bars[-1]["close"],
        "marketCap": 50_000_000_000,
        "grossMargins": 0.65,        # present; operatingMargins omitted
        "revenueGrowth": 0.30,       # present; earningsGrowth omitted
        "trailingPE": 24.0,
    }
    provider_harness.register_symbol("SIBL", bars=bars, pe_ratio=24.0, yf_info=info)

    data = client.get("/api/scoring/evaluate/SIBL").json()
    bd = data["breakdown"]["investment"]
    prov = data["provenance"]["investment"]
    assert prov["method"] == "measured_v2"
    # Available strong siblings must lift scores above neutral 50.0 (not collapse to 50.0)
    assert bd["quality"] > 60.0
    assert bd["growth"] > 60.0
    assert prov["factor_status"]["quality"] in {"partial", "measured"}
    assert prov["factor_status"]["growth"] in {"partial", "measured"}
    unavail_joined = " ".join(prov["unavailable_inputs"]).lower()
    assert "operating_margin" in unavail_joined or "营业利润率" in unavail_joined
    assert "earnings_growth" in unavail_joined or "盈利增长" in unavail_joined or "净利润" in unavail_joined

    # Reverse-sibling case (SC-2(b)/(c)): earningsGrowth without revenueGrowth, operatingMargins without grossMargins,
    # and debtToEquity without currentRatio must all score from the real sibling and disclose missing siblings
    info2 = {
        "symbol": "SIBL2",
        "shortName": "Reverse Sibling Partial Corp",
        "regularMarketPrice": bars[-1]["close"],
        "marketCap": 50_000_000_000,
        "operatingMargins": 0.35,    # present; grossMargins omitted
        "earningsGrowth": 0.35,      # present; revenueGrowth omitted
        "debtToEquity": 40.0,        # present; currentRatio omitted
        "trailingPE": 24.0,
    }
    provider_harness.register_symbol("SIBL2", bars=bars, pe_ratio=24.0, yf_info=info2)

    data2 = client.get("/api/scoring/evaluate/SIBL2").json()
    bd2 = data2["breakdown"]["investment"]
    prov2 = data2["provenance"]["investment"]
    assert prov2["method"] == "measured_v2"
    assert bd2["quality"] > 60.0
    assert bd2["growth"] > 60.0
    assert bd2["health"] > 65.0
    assert prov2["factor_status"]["quality"] in {"partial", "measured"}
    assert prov2["factor_status"]["growth"] in {"partial", "measured"}
    assert prov2["factor_status"]["health"] in {"partial", "measured"}
    unavail2 = " ".join(prov2["unavailable_inputs"]).lower()
    assert "gross_margin" in unavail2 or "毛利率" in unavail2
    assert "revenue_growth" in unavail2 or "营收增长" in unavail2
    assert "current_ratio" in unavail2 or "流动比率" in unavail2


def test_t2_f11_03_all_fundamentals_missing_neutral_50(client, provider_harness, e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=120, start_price=100.0, seed=11301)
    provider_harness.register_symbol(
        "ALLNONE", bars=bars, pe_ratio=None, pb_ratio=None, market_cap=None, yf_info={}
    )
    provider_harness.fail_provider("yfinance_info", error=RuntimeError("no info"), symbol="ALLNONE")
    provider_harness.fail_provider("tencent", error=503, symbol="ALLNONE")

    data = client.get("/api/scoring/evaluate/ALLNONE").json()
    bd = data["breakdown"]["investment"]
    prov = data["provenance"]["investment"]
    assert prov["method"] == "measured_v2"
    for k in ("quality", "profitability", "growth", "health", "valuation", "cash_flow"):
        assert bd[k] == 50.0, f"Expected neutral 50.0 for {k}, got {bd[k]}"
    assert data["investment_score"] == 50.0
    assert prov["heuristic_components"] == []
    assert len(prov["unavailable_inputs"]) >= 6
    assert len(prov["assumptions"]) >= 1


def test_t2_f11_04_negative_earnings_pe_growth_penalized_cleanly(client, provider_harness, e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=120, start_price=18.0, seed=11401)
    provider_harness.register_symbol(
        "LOSS",
        bars=bars,
        pe_ratio=-15.0,
        yf_info=e2e_helpers.make_negative_earnings_yf_info("LOSS", price=bars[-1]["close"]),
    )

    res = client.get("/api/scoring/evaluate/LOSS")
    assert res.status_code == 200
    data = res.json()
    bd = data["breakdown"]["investment"]
    prov = data["provenance"]["investment"]
    trace = data["calculation_trace"]["investment_trace"]

    assert prov["pe_ttm_status"] == "not_applicable_loss"
    assert prov["pe_ttm_applicable"] is False
    assert prov["pe_ttm_comparable"] is None
    assert "pe_ttm" not in prov["measured_inputs"]
    assert any("pe_ttm" in item for item in prov["not_applicable_inputs"])
    assert prov["factor_status"]["valuation"] == "not_applicable"
    assert trace["factor_status"]["valuation"] == "not_applicable"
    assert bd["valuation"] == 50.0
    assert trace["components"]["valuation"] == 50.0
    assert trace["weights"]["valuation"] == 0.0

    active_factors = [
        key for key, status in trace["factor_status"].items() if status != "not_applicable"
    ]
    expected_base = sum(
        trace["components"][key] * trace["weights"][key] for key in active_factors
    ) / sum(trace["weights"][key] for key in active_factors)
    assert trace["base_score"] == pytest.approx(expected_base, abs=0.01)
    assert data["investment_score"] == pytest.approx(
        max(0.0, min(100.0, trace["base_score"] + trace["uzi_modifier"])),
        abs=0.1,
    )

    assert bd["growth"] < 35.0
    assert trace["factor_status"]["growth"] == "measured"
    assert prov["measured_inputs"]["revenue_growth_yoy"] == pytest.approx(-0.20)
    assert prov["measured_inputs"]["earnings_growth_yoy"] == pytest.approx(-0.30)
    assert 0.0 <= data["investment_score"] <= 100.0


def test_t2_f11_05_real_zero_metrics_treated_as_measured(client, provider_harness, e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=120, start_price=55.0, seed=11501)
    provider_harness.register_symbol(
        "ZERO",
        bars=bars,
        pe_ratio=20.0,
        yf_info=e2e_helpers.make_zero_metrics_yf_info("ZERO", price=bars[-1]["close"]),
    )

    data = client.get("/api/scoring/evaluate/ZERO").json()
    prov = data["provenance"]["investment"]
    mi = prov["measured_inputs"]
    assert mi.get("revenue_growth_yoy") == 0.0
    assert mi.get("earnings_growth_yoy") == 0.0
    assert mi.get("gross_margin") == 0.0
    assert mi.get("debt_to_equity") == 0.0
    unavail_text = " ".join(prov["unavailable_inputs"]).lower()
    for real_zero_key in ("revenue_growth_yoy", "earnings_growth_yoy", "gross_margin", "debt_to_equity"):
        assert real_zero_key not in unavail_text


# ===========================================================================
# F12a — Timing/Risk & VIX/Earnings Honesty Boundaries (5 tests)
# ===========================================================================
def test_t2_f12a_01_missing_or_invalid_vix_neutral_50(e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=120, start_price=100.0, seed=12101)
    quote = {"pe_ratio": 25.0, "price": bars[-1]["close"]}
    for invalid_vix in (None, 0.0, -5.0, float("nan")):
        out = e2e_helpers.call_risk_scorer("NVDA", quote, bars, market_vix=invalid_vix)
        assert out["breakdown"]["systemic_risk"] == 50.0
        assert out["provenance"]["measured_inputs"].get("vix") is None
        assert any("vix" in s.lower() for s in out["provenance"]["unavailable_inputs"])


def test_t2_f12a_02_missing_vix_in_market_overview(client, provider_harness, e2e_helpers):
    # Test BOTH provider outage (None) AND zero price (0.0) per SC-3(d) & PROJECT.md:128
    for bad_vix in (None, 0.0):
        provider_harness.set_vix(bad_vix)
        e2e_helpers.clear_runtime_caches()
        res = client.get("/api/market/overview")
        assert res.status_code == 200
        body = res.json()
        assert body["vix_level"] is None
        assert body["market_regime"] is None
        assert body["vix_available"] is False


def test_t2_f12a_03_missing_next_earnings_days_neutral_50(e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=120, start_price=100.0, seed=12301)
    quote = {"pe_ratio": 25.0, "price": bars[-1]["close"]}
    out = e2e_helpers.call_risk_scorer("NVDA", quote, bars, market_vix=18.0, fundamentals={"next_earnings_days": None})
    assert out["breakdown"]["event_risk"] == 50.0
    assert any("earnings" in s.lower() or "财报" in s for s in out["provenance"]["unavailable_inputs"])

    # SC-3(a)/(c): missing PE -> valuation_risk == 50.0 (not 45.0), missing beta -> None (never fabricated 1.0)
    quote_no_pe = {"pe_ratio": None, "price": bars[-1]["close"]}
    out_missing = e2e_helpers.call_risk_scorer(
        "NVDA",
        quote_no_pe,
        bars,
        market_vix=18.0,
        fundamentals={"pe_ttm": None, "beta": None, "next_earnings_days": None},
    )
    assert out_missing["breakdown"]["event_risk"] == 50.0
    assert out_missing["breakdown"]["valuation_risk"] == 50.0
    assert out_missing["provenance"]["measured_inputs"].get("beta") is None
    unavail_text = " ".join(out_missing["provenance"]["unavailable_inputs"]).lower()
    assert "earnings" in unavail_text or "财报" in unavail_text
    assert "pe" in unavail_text or "估值" in unavail_text


def test_t2_f12a_04_real_zero_next_earnings_days_high_event_risk(e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=120, start_price=100.0, seed=12401)
    quote = {"pe_ratio": 25.0, "price": bars[-1]["close"]}
    out = e2e_helpers.call_risk_scorer("NVDA", quote, bars, market_vix=18.0, next_earnings_days=0)
    assert out["breakdown"]["event_risk"] >= 80.0
    assert out["provenance"]["measured_inputs"].get("next_earnings_days") == 0
    assert not any("earnings" in s.lower() or "财报" in s for s in out["provenance"]["unavailable_inputs"])


def test_t2_f12a_05_unavailable_symbol_scoring_returns_422(client, provider_harness):
    provider_harness.fail_all_live_providers(symbol="NODATA", error=503)
    res = client.get("/api/scoring/evaluate/NODATA")
    assert res.status_code == 422
    assert res.json()["detail"]["code"] == "NO_PRICE_DATA"


# ===========================================================================
# F12b — UZI Consensus & VR Valuation Digestion Boundaries (5 tests)
# ===========================================================================
def test_t2_f12b_01_digestion_invalid_pe_returns_unavailable():
    from adapters.vibe_research_adapter import VibeResearchAdapter

    vr = VibeResearchAdapter()
    for bad_pe in (None, 0.0, -12.0):
        out = vr.calculate_valuation_digestion(pe_ttm=bad_pe, growth_rate=0.25, anchor_pe=25.0)
        assert out["digestion_years"] is None
        assert out["peg"] is None
        assert out["status"] == "UNAVAILABLE"


def test_t2_f12b_02_digestion_high_pe_nonpositive_growth_returns_none():
    from adapters.vibe_research_adapter import VibeResearchAdapter

    vr = VibeResearchAdapter()
    for bad_g in (None, 0.0, -0.10):
        out = vr.calculate_valuation_digestion(pe_ttm=50.0, growth_rate=bad_g, anchor_pe=25.0)
        assert out["digestion_years"] is None
        assert out["peg"] is None


def test_t2_f12b_03_digestion_exact_anchor_pe_and_tiny_growth():
    from adapters.vibe_research_adapter import VibeResearchAdapter

    vr = VibeResearchAdapter()
    out = vr.calculate_valuation_digestion(pe_ttm=25.0, growth_rate=0.005, anchor_pe=25.0)
    assert out["digestion_years"] is not None
    assert out["digestion_years"] == 0.0
    assert out["peg"] is None


def test_t2_f12b_04_uzi_consensus_extreme_clamping():
    from adapters.uzi_skill_adapter import UziSkillAdapter

    uzi = UziSkillAdapter()
    ultra_bull = {
        "roe": 5.0, "gross_margin": 0.99, "operating_margin": 0.95,
        "revenue_growth_yoy": 10.0, "earnings_growth_yoy": 15.0,
        "pe_ttm": 5.0, "peg_ratio": 0.05, "debt_to_equity": 0.0,
        "current_ratio": 20.0, "fcf_to_revenue": 0.90,
    }
    ultra_bull_tech = {
        "rsi_14": 58.0, "macd_hist": 5.0, "macd_bullish": True,
        "return_20d": 2.0, "return_60d": 5.0, "relative_strength_60d": 3.0,
        "volume_ratio_20d": 1.35, "ma20_above_ma60": True,
        "close": 500.0, "ma20": 300.0, "ma60": 150.0,
    }
    b_out = uzi.evaluate_consensus(ultra_bull, ultra_bull_tech)
    assert 0.0 < b_out["investment_modifier"] <= 5.0
    assert 0.0 < b_out["timing_modifier"] <= 3.0

    ultra_bear = {
        "roe": -5.0, "gross_margin": -0.5, "operating_margin": -1.0,
        "revenue_growth_yoy": -0.95, "earnings_growth_yoy": -2.0,
        "pe_ttm": 500.0, "peg_ratio": 50.0, "debt_to_equity": 2000.0,
        "current_ratio": 0.05, "fcf_to_revenue": -1.0,
    }
    ultra_bear_tech = {
        "rsi_14": 95.0, "macd_hist": -5.0, "macd_bullish": False,
        "return_20d": -0.8, "return_60d": -0.9, "relative_strength_60d": -1.5,
        "volume_ratio_20d": 0.65, "ma20_above_ma60": False,
        "close": 10.0, "ma20": 40.0, "ma60": 80.0,
    }
    s_out = uzi.evaluate_consensus(ultra_bear, ultra_bear_tech)
    assert -5.0 <= s_out["investment_modifier"] < 0.0
    assert -3.0 <= s_out["timing_modifier"] < 0.0


def test_t2_f12b_05_uzi_consensus_none_and_all_none_inputs():
    from adapters.uzi_skill_adapter import UziSkillAdapter

    uzi = UziSkillAdapter()
    for fund_in in (None, {"roe": None, "gross_margin": None, "pe_ttm": None, "revenue_growth_yoy": None}):
        out = uzi.evaluate_consensus(fund_in, None)
        assert out["investment_modifier"] == 0.0
        assert out["timing_modifier"] == 0.0
        votes = out["school_votes"]
        assert isinstance(votes, list) and len(votes) >= 1
        assert all(v.get("status") == "unavailable" for v in votes)


# ===========================================================================
# F13 — Dynamic Provenance, Runtime Config & API Parity Boundaries (5 tests)
# ===========================================================================
def test_t2_f13_01_config_unknown_keys_returned_in_rejected_keys(client):
    res = client.post(
        "/api/settings/config",
        json={"scoring_weights": {"unknown_foo": 0.5}},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "NO_CHANGE"
    assert body["rejected_keys"]["scoring_weights"] == ["unknown_foo"]


def test_t2_f13_02_config_invalid_values_400_and_no_mutation(client):
    baseline = client.get("/api/settings/config").json()["config"]

    invalid_payloads = [
        {"scoring_weights": {"investment_weight": -0.1}},
        {"scoring_weights": {"investment_weight": 0.0, "timing_weight": 0.0}},
        {"scoring_weights": {"risk_penalty": 1.5}},
        {"decision_thresholds": {"l2_min_investment": 120.0}},
        {"scoring_weights": {"investment_weight": "not-a-number"}},
    ]
    for payload in invalid_payloads:
        res = client.post("/api/settings/config", json=payload)
        assert res.status_code == 400, f"Expected 400 for {payload}, got {res.status_code}"
        detail = res.json()["detail"]
        assert detail["code"] in {"OUT_OF_RANGE", "INVALID_WEIGHT_SUM", "INVALID_VALUE"}

    after = client.get("/api/settings/config").json()["config"]
    assert after["scoring_weights"] == baseline["scoring_weights"]
    assert after["decision_thresholds"] == baseline["decision_thresholds"]


def test_t2_f13_03_custom_evaluate_unavailable_symbol_returns_422(client, provider_harness):
    provider_harness.fail_all_live_providers(symbol="NODATAXYZ", error=503)
    res = client.post(
        "/api/scoring/custom-evaluate",
        json={"symbol": "NODATAXYZ", "weights": {"composite": {"investment_weight": 0.7, "timing_weight": 0.3}}},
    )
    assert res.status_code == 422
    assert res.json()["detail"]["code"] in {"NO_PRICE_DATA", "UNAVAILABLE"}


def test_t2_f13_04_screener_partial_failure_honesty(client, provider_harness):
    provider_harness.fail_all_live_providers(symbol="COIN", error=503)
    provider_harness.fail_all_live_providers(symbol="SMCI", error=503)

    res = client.post("/api/screener/scan", json={})
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "PARTIAL"
    assert body["failed_count"] >= 2
    assert len(body["errors"]) >= 2
    assert body["excluded"]["no_price"] >= 2


def test_t2_f13_05_generate_plan_too_small_sentinel_honesty(client, provider_harness):
    res = client.post("/api/signals/generate-plan/NVDA?risk_budget_pct=0.0001")
    assert res.status_code == 200
    plan = res.json()
    assert plan["status"] == "TOO_SMALL"
    assert plan["suggested_shares"] is None
    assert plan["estimated_allocation"] is None
    # max_risk_dollars = 100,000 * 0.0001% = $0.10 -> real positive computed float, NEVER None!
    assert plan["max_risk_dollars"] is not None and plan["max_risk_dollars"] > 0

    # Unavailable price must return HTTP 422 NO_PRICE (never fabricate a trade plan)
    provider_harness.fail_all_live_providers(symbol="UNAVAILXYZ", error=503)
    unavail = client.post("/api/signals/generate-plan/UNAVAILXYZ")
    assert unavail.status_code == 422
    assert unavail.json()["detail"]["code"] in {"NO_PRICE", "NO_PRICE_DATA"}


# ===========================================================================
# F14 — Evidence-Chain AI Research Boundaries (5 tests)
# ===========================================================================
def test_t2_f14_01_research_invalid_symbol_400(client):
    res = client.get("/api/research/BAD;SYM")
    assert res.status_code == 400
    assert res.json()["detail"]["code"] == "INVALID_SYMBOL"


def test_t2_f14_02_research_unavailable_symbol_422(client, provider_harness):
    provider_harness.fail_all_live_providers(symbol="UNAVAILXYZ", error=503)
    res = client.get("/api/research/UNAVAILXYZ")
    assert res.status_code == 422
    assert res.json()["detail"]["code"] == "NO_PRICE_DATA"


def test_t2_f14_03_research_sparse_bars_and_none_fundamentals(client, provider_harness, e2e_helpers):
    sparse_10 = e2e_helpers.generate_ohlcv_bars(count=10, start_price=80.0, seed=14301)
    provider_harness.register_symbol(
        "SPARSE", bars=sparse_10, pe_ratio=None, pb_ratio=None, market_cap=None, yf_info={}
    )
    provider_harness.fail_provider("yfinance_info", error=RuntimeError("no fundamentals"), symbol="SPARSE")
    provider_harness.fail_provider("tencent", error=503, symbol="SPARSE")

    res = client.get("/api/research/SPARSE")
    assert res.status_code == 200
    raw_text = res.text
    assert "-数据暂缺" not in raw_text
    data = res.json()
    assert len(data["ten_dimensions"]) == 10
    assert len(data["evidences"]) >= 4
    assert isinstance(data["unavailable_metrics"], list) and len(data["unavailable_metrics"]) >= 1
    valid_ids = {e["id"] for e in data["evidences"]}
    for ev in data["evidences"]:
        assert "None" not in ev["fact"] and "NaN" not in ev["fact"] and "-数据暂缺" not in ev["fact"]
    for d in data["ten_dimensions"]:
        assert "None" not in d["content"] and "NaN" not in d["content"] and "-数据暂缺" not in d["content"]
        assert isinstance(d["evidence_refs"], list) and len(d["evidence_refs"]) >= 1
        assert set(d["evidence_refs"]).issubset(valid_ids)


def test_t2_f14_04_research_llm_500_and_timeout_graceful_fallback(client, monkeypatch, provider_harness, e2e_helpers):
    e2e_helpers.configure_llm_env(monkeypatch, api_key="sk-e2e-fallback-test-0002")

    for mode in ("http_500", "timeout"):
        provider_harness.llm_mode = mode
        res = client.get("/api/research/NVDA?refresh=true")
        assert res.status_code == 200, f"LLM mode={mode} caused HTTP {res.status_code}"
        data = res.json()
        assert data["generation_mode"] == "deterministic_evidence_brief"
        assert data["llm_status"] == "error_fallback"
        assert data["ai_interpretation"] is None
        assert isinstance(data["llm_error"], str) and data["llm_error"].strip()


def test_t2_f14_05_secret_non_leakage_across_endpoints(client, monkeypatch, provider_harness, e2e_helpers, caplog):
    caplog.set_level(logging.DEBUG)
    canary = "sk-super-secret-e2e-canary-987654321"
    e2e_helpers.configure_llm_env(monkeypatch, api_key=canary)
    provider_harness.reset_call_log()

    for mode, expected_status in (("ok", "ok"), ("http_500_echo_secret", "error_fallback")):
        provider_harness.llm_mode = mode
        r_res = client.get("/api/research/NVDA?refresh=true")
        assert r_res.status_code == 200
        assert canary not in r_res.text
        assert r_res.json()["llm_status"] == expected_status

    assert len(provider_harness.llm_calls) >= 2
    assert canary not in caplog.text

    h_res = client.get("/api/settings/health")
    c_res = client.get("/api/settings/config")
    assert h_res.status_code == 200 and c_res.status_code == 200
    assert canary not in h_res.text
    assert canary not in c_res.text


# ===========================================================================
# F15 — Legacy Cleanup & Import Hygiene Boundaries (5 tests)
# ===========================================================================
def test_t2_f15_01_find_spec_app_is_none():
    assert importlib.util.find_spec("app") is None


def test_t2_f15_02_find_spec_engine_bridges_is_none():
    assert importlib.util.find_spec("adapters.engine_bridges") is None


def test_t2_f15_03_zero_psycopg_v3_or_raw_sql_tables(e2e_helpers):
    import_offenders = e2e_helpers.scan_backend_ast_imports(
        e2e_helpers.BACKEND_DIR,
        ("psycopg",),
        include_unit_tests=True,
    )
    sql_offenders = e2e_helpers.scan_production_ast_strings(
        e2e_helpers.BACKEND_DIR,
        re.compile(r"\b(?:ohlcv_bars|system_settings)\b|app/db\.py"),
    )
    assert import_offenders == [], f"Dormant psycopg v3 AST imports found: {import_offenders}"
    assert sql_offenders == [], f"Dormant raw SQL table references found: {sql_offenders}"


def test_t2_f15_04_adapters_package_zero_orphaned_shims(e2e_helpers):
    import_offenders = e2e_helpers.scan_backend_ast_imports(
        e2e_helpers.BACKEND_DIR,
        ("app", "adapters.engine_bridges", "engine_bridges"),
        subdir="adapters",
        include_unit_tests=False,
    )
    code_offenders = e2e_helpers.scan_production_ast_strings(
        e2e_helpers.BACKEND_DIR,
        re.compile(r"\bengine_bridges\b|app/db\.py"),
        subdir="adapters",
    )
    assert import_offenders == [], f"Orphaned shim imports in adapters/: {import_offenders}"
    assert code_offenders == [], f"Orphaned shim references in adapters/: {code_offenders}"

    from adapters import AdaptersDetector, UziSkillAdapter, VibeResearchAdapter, VibeTradingAdapter
    assert all(c is not None for c in (AdaptersDetector, UziSkillAdapter, VibeResearchAdapter, VibeTradingAdapter))


def test_t2_f15_05_http_smoke_with_legacy_absent(client, e2e_helpers):
    assert not (e2e_helpers.BACKEND_DIR / "app").exists()
    assert not (e2e_helpers.BACKEND_DIR / "adapters" / "engine_bridges.py").exists()

    assert client.get("/api/settings/adapters").status_code == 200
    assert client.get("/api/scoring/evaluate/NVDA").status_code == 200
    assert client.get("/api/research/NVDA").status_code == 200


# ===========================================================================
# F16 — Packaging, `.env.example` & Active Papercut Boundaries (5 tests)
# ===========================================================================
def test_t2_f16_01_env_examples_no_windows_paths_qp_vars_or_apiv1(e2e_helpers):
    for env_path in (e2e_helpers.REPO_ROOT / ".env.example", e2e_helpers.BACKEND_DIR / ".env.example"):
        content = env_path.read_text(encoding="utf-8")
        assert not re.search(r"[A-Za-z]:\\", content), f"Windows drive path in {env_path}"
        assert not re.search(r"(?m)^\s*QP_", content), f"Dormant QP_ env key in {env_path}"
        assert "/api/v1" not in content, f"Stale /api/v1 URL in {env_path}"


def test_t2_f16_02_config_settings_clean_defaults_unset_env(monkeypatch):
    from config import Settings

    for var in ("DATABASE_URL", "USE_REDIS", "REDIS_URL", "DEEPSEEK_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "LLM_API_KEY"):
        monkeypatch.delenv(var, raising=False)

    fresh = Settings(_env_file=None)
    assert fresh.DATABASE_URL.startswith("sqlite:///")
    assert fresh.USE_REDIS is False
    assert fresh.DEEPSEEK_API_KEY == ""
    assert fresh.OPENAI_API_KEY == ""
    assert fresh.ANTHROPIC_API_KEY == ""


def test_t2_f16_03_mask_secret_edge_cases():
    from config import mask_secret

    assert mask_secret(None) in ("", "***")
    assert mask_secret("") in ("", "***")
    for secret in ("abc", "12345678", "sk-live-secret-abcdef123456"):
        masked = mask_secret(secret)
        assert isinstance(masked, str)
        assert masked != secret
        assert secret not in masked
        assert "*" in masked
    assert "live-secret-abcdef" not in mask_secret("sk-live-secret-abcdef123456")


def test_t2_f16_04_backtest_benchmark_failure_honest_fallback(client, provider_harness):
    provider_harness.fail_all_live_providers(symbol="SPY", error=503)
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        res = client.post(
            "/api/backtest/run",
            json={"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y"},
        )
    assert res.status_code == 200
    body = res.json()
    assert body["benchmark"]["source"] == "BUY_AND_HOLD_SELF"
    assert body["benchmark"]["available"] is False
    assert body["benchmark_error"]
    assert not [w for w in caught if "pandas4" in w.category.__name__.lower()]


def test_t2_f16_05_backtest_insufficient_history_422_gate_failed(client, provider_harness, e2e_helpers):
    short_10 = e2e_helpers.generate_ohlcv_bars(count=10, start_price=100.0, seed=16501)
    provider_harness.register_symbol("SHORT10", bars=short_10)

    res = client.post(
        "/api/backtest/run",
        json={"symbol": "SHORT10", "strategy_id": "ma_trend_cross", "period": "1y"},
    )
    assert res.status_code == 422
    assert res.json()["detail"]["code"] == "GATE_FAILED"


# ===========================================================================
# F17 — Frontend Compatibility & Contract Parity Boundaries (5 tests)
# ===========================================================================
def test_t2_f17_01_strict_uppercase_quality_status_everywhere(client, provider_harness, e2e_helpers):
    provider_harness.fail_all_live_providers(symbol="UNKNOWNXYZ", error=503)

    statuses = []
    q = client.get("/api/market/quote/NVDA").json()
    statuses.append(q.get("quality_status"))

    for item in client.get("/api/market/quotes?symbols=NVDA,UNKNOWNXYZ").json():
        statuses.append(item.get("quality_status"))

    ov = client.get("/api/market/overview").json()
    for idx_q in (ov.get("indices") or {}).values():
        statuses.append(idx_q.get("quality_status"))

    sc = client.get("/api/scoring/evaluate/NVDA").json()
    statuses.append((sc.get("data_quality") or {}).get("quote_quality"))

    non_null = [s for s in statuses if s is not None]
    assert len(non_null) >= 6
    for s in non_null:
        assert s in e2e_helpers.VALID_QUALITY_STATUSES, f"Non-UPPERCASE/invalid QualityStatus: {s!r}"


def test_t2_f17_02_adapters_strictly_dict_never_list(client):
    res = client.get("/api/settings/adapters")
    assert res.status_code == 200
    adapters = res.json()["adapters"]
    assert isinstance(adapters, dict) and not isinstance(adapters, list)
    assert set(adapters.keys()) == {"vibe_research", "vibe_trading", "uzi_skill"}
    for info in adapters.values():
        assert info["status"] in {"MOUNTED", "STANDALONE_FALLBACK"}


def test_t2_f17_03_market_status_strictly_bare_array_valid_statuses(client, provider_harness):
    provider_harness.fail_provider("yahoo_v8", error=500, symbol="NVDA")
    client.get("/api/market/quote/NVDA?refresh=true")

    res = client.get("/api/market/status")
    assert res.status_code == 200
    rows = res.json()
    assert isinstance(rows, list) and len(rows) >= 2
    for row in rows:
        assert row["status"] in {"OK", "HEALTHY", "DEGRADED"}


def test_t2_f17_04_human_in_the_loop_l2_review_candidate_contract(client):
    # Set permissive L2 thresholds so strong NVDA qualifies as L2 REVIEW_CANDIDATE
    client.post(
        "/api/settings/config",
        json={
            "decision_thresholds": {
                "l2_min_investment": 50.0,
                "l2_min_timing": 40.0,
                "l2_max_risk": 90.0,
                "l1_max_risk_trigger": 95.0,
            }
        },
    )
    res = client.get("/api/signals/active")
    assert res.status_code == 200
    data = res.json()
    assert "failed_count" in data and "errors" in data
    assert len(data["l2_trade_opportunities"]) >= 1
    for opp in data["l2_trade_opportunities"]:
        assert opp["decision"]["level"] == "L2"
        assert opp["decision"]["type"] == "REVIEW_CANDIDATE"
        assert "trade_plan" in opp


def test_t2_f17_05_structured_error_payload_compatibility(client, provider_harness, e2e_helpers):
    provider_harness.fail_all_live_providers(symbol="UNKNERR", error=503)
    provider_harness.register_symbol("SHRTBT", bars=e2e_helpers.generate_ohlcv_bars(count=8, seed=17501))

    responses = [
        client.get("/api/market/quote/UNKNERR"),
        client.get("/api/scoring/evaluate/UNKNERR"),
        client.post("/api/settings/config", json={"scoring_weights": {"risk_penalty": 9.9}}),
        client.get("/api/research/BAD;SYM"),
        client.post("/api/backtest/run", json={"symbol": "SHRTBT", "strategy_id": "ma_trend_cross"}),
    ]
    expected_codes = (404, 422, 400, 400, 422)
    for res, exp in zip(responses, expected_codes):
        assert res.status_code == exp, f"Expected {exp}, got {res.status_code}: {res.text}"
        detail = res.json().get("detail")
        assert isinstance(detail, str) or (
            isinstance(detail, dict) and "code" in detail and "message" in detail
        )
