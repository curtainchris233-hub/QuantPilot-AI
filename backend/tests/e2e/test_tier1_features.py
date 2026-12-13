"""Tier 1 E2E Tests — Isolated Happy-Path Feature Coverage (80 tests: 16 modules × 5).

Derived strictly from `TEST_INFRA.md §4` and `PROJECT.md § Interface Contracts`.
All M2–M5 modules are lazily imported inside test bodies so `pytest --collect-only`
succeeds with zero errors before M2–M5 land while unimplemented behavior fails genuinely.
"""

from __future__ import annotations

import importlib
import json
import math
import re
import tomllib
import warnings
from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest

pytestmark = pytest.mark.tier1


# ===========================================================================
# F3 — Cross-Market Symbol Normalization (5 tests)
# ===========================================================================
def test_t1_f3_01_us_plain_and_dotted_tickers():
    from data_gateway.symbols import resolve_symbol_identity

    nvda = resolve_symbol_identity("nvda")
    assert nvda["canonical"] == "NVDA"
    assert nvda["yahoo"] == "NVDA"
    assert nvda["market"] == "us_equity"
    assert nvda["timezone"] == "America/New_York"
    assert nvda["currency"] == "USD"

    aapl = resolve_symbol_identity("AAPL.US")
    assert aapl["canonical"] == "AAPL"
    assert aapl["market"] == "us_equity"
    assert aapl["currency"] == "USD"

    brk = resolve_symbol_identity("BRK.B")
    assert brk["canonical"] == "BRK.B"
    assert brk["yahoo"] == "BRK-B"
    assert brk["market"] == "us_equity"
    assert brk["timezone"] == "America/New_York"
    assert brk["currency"] == "USD"


def test_t1_f3_02_us_index_symbols():
    from data_gateway.symbols import resolve_symbol_identity

    for sym in ("^VIX", "^GSPC"):
        ident = resolve_symbol_identity(sym)
        assert ident["canonical"] == sym
        assert ident["yahoo"] == sym
        assert ident["market"] == "us_equity"
        assert ident["timezone"] == "America/New_York"
        assert ident["currency"] == "USD"
        assert ident["tencent"] == ""
        assert ident["stooq"] == ""


def test_t1_f3_03_hk_tickers():
    from data_gateway.symbols import resolve_symbol_identity

    for raw in ("700.hk", "0700.HK", "00700.HK"):
        ident = resolve_symbol_identity(raw)
        assert ident["canonical"] == "0700.HK"
        assert ident["yahoo"] == "0700.HK"
        assert ident["tencent"] == "hk00700"
        assert ident["market"] == "hk_equity"
        assert ident["timezone"] == "Asia/Hong_Kong"
        assert ident["currency"] == "HKD"

    baba = resolve_symbol_identity("9988.HK")
    assert baba["canonical"] == "9988.HK"
    assert baba["tencent"] == "hk09988"
    assert baba["market"] == "hk_equity"
    assert baba["currency"] == "HKD"


def test_t1_f3_04_a_share_sh_sz_tickers():
    from data_gateway.symbols import resolve_symbol_identity

    for raw in ("600519", "600519.SH", "600519.SS"):
        ident = resolve_symbol_identity(raw)
        assert ident["canonical"] == "600519.SH"
        assert ident["yahoo"] == "600519.SS"
        assert ident["tencent"] == "sh600519"
        assert ident["market"] == "a_share"
        assert ident["timezone"] == "Asia/Shanghai"
        assert ident["currency"] == "CNY"

    wly = resolve_symbol_identity("000858.SZ")
    assert wly["canonical"] == "000858.SZ"
    assert wly["yahoo"] == "000858.SZ"
    assert wly["tencent"] == "sz000858"
    assert wly["market"] == "a_share"
    assert wly["timezone"] == "Asia/Shanghai"
    assert wly["currency"] == "CNY"

    catl = resolve_symbol_identity("300750.SZ")
    assert catl["canonical"] == "300750.SZ"
    assert catl["tencent"] == "sz300750"
    assert catl["market"] == "a_share"


def test_t1_f3_05_bse_ticker():
    from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity

    ident = resolve_symbol_identity("430047.BJ")
    assert ident["canonical"] == "430047.BJ"
    assert ident["tencent"] == "bj430047"
    assert ident["market"] == "a_share"
    assert ident["timezone"] == "Asia/Shanghai"
    assert ident["currency"] == "CNY"

    # MD-7: bare 6-digit BSE codes must either resolve to .BJ OR raise InvalidSymbolError — NEVER .SZ or .SH
    for bare_bse in ("430047", "920001"):
        try:
            bare_ident = resolve_symbol_identity(bare_bse)
        except InvalidSymbolError:
            continue
        assert bare_ident["canonical"] == f"{bare_bse}.BJ", (
            f"Bare BSE {bare_bse} misclassified as {bare_ident['canonical']!r}"
        )
        assert bare_ident["tencent"] == f"bj{bare_bse}"
        assert bare_ident["market"] == "a_share"
        assert bare_ident["timezone"] == "Asia/Shanghai"
        assert bare_ident["currency"] == "CNY"


# ===========================================================================
# F4 — Multi-Source Fallback Chain (5 tests)
# ===========================================================================
def test_t1_f4_01_us_primary_yahoo_v8(client, e2e_helpers):
    q_res = client.get("/api/market/quote/NVDA")
    assert q_res.status_code == 200
    quote = q_res.json()
    assert quote["symbol"] == "NVDA"
    assert quote["source"] == "yahoo_v8"
    assert quote["quality_status"] in {"REALTIME", "DELAYED", "EOD"}
    assert quote["currency"] == "USD"
    assert quote["market_timezone"] == "America/New_York"
    assert quote["price"] > 0
    assert isinstance(quote["fallback_chain_tried"], list)
    assert quote["fallback_chain_tried"][0] == "yahoo_v8"

    b_res = client.get("/api/market/bars/NVDA?period=6mo")
    assert b_res.status_code == 200
    bars = b_res.json()
    assert isinstance(bars, list) and len(bars) >= 60
    assert all(b["close"] > 0 for b in bars)


def test_t1_f4_02_us_fallback_cascade_to_tencent(client, provider_harness):
    from data_gateway.gateway import gateway

    provider_harness.fail_provider("yahoo_v8", error=500, symbol="NVDA")
    provider_harness.fail_provider("yfinance", error=RuntimeError("yf down"), symbol="NVDA")

    bars, prov = gateway.get_bars_with_provenance("NVDA", period="6mo", force_refresh=True)
    assert len(bars) >= 60
    assert prov["source"].startswith("tencent")
    assert prov["quality_status"] in {"REALTIME", "DELAYED", "EOD"}
    tried = prov["fallback_chain_tried"]
    assert "yahoo_v8" in tried and "yfinance" in tried
    assert any(p.startswith("tencent") for p in tried)
    idx_yv8 = tried.index("yahoo_v8")
    idx_yf = tried.index("yfinance")
    idx_tc = next(i for i, p in enumerate(tried) if p.startswith("tencent"))
    assert idx_yv8 < idx_yf < idx_tc

    q_res = client.get("/api/market/quote/NVDA?refresh=true")
    assert q_res.status_code == 200
    quote = q_res.json()
    assert quote["price"] > 0
    assert quote["source"].startswith("tencent")


def test_t1_f4_03_us_fallback_to_stooq_csv(client, provider_harness):
    from data_gateway.gateway import RETIRED_AUTO_PROVIDERS, gateway
    from data_gateway.providers import fetch_stooq_bars
    from data_gateway.quality import QualityStatus
    from data_gateway.symbols import resolve_symbol_identity

    # QuantPilot 2.0 ADR-05: Stooq automated CSV fetching is permanently retired from
    # active gateway fallback chains (live stooq.com JS anti-bot challenge). When all
    # active US live providers fail, the gateway must skip retired stooq and fail honestly.
    assert "stooq" in RETIRED_AUTO_PROVIDERS
    provider_harness.fail_provider("yahoo_v8", error=503, symbol="NVDA")
    provider_harness.fail_provider("yfinance", error=RuntimeError("yf unavailable"), symbol="NVDA")
    provider_harness.fail_provider("tencent", error=502, symbol="NVDA")

    bars, prov = gateway.get_bars_with_provenance("NVDA", period="6mo", force_refresh=True)
    assert bars == []
    assert "stooq" not in prov["fallback_chain_tried"]
    assert prov["quality_status"] == QualityStatus.UNAVAILABLE

    res = client.get("/api/market/bars/NVDA?period=6mo")
    assert res.status_code == 404
    assert res.json()["detail"]["code"] == "BARS_UNAVAILABLE"

    # Direct Stooq CSV parser remains intact for explicit offline/manual CSV validation.
    stooq_res = fetch_stooq_bars(resolve_symbol_identity("NVDA"))
    assert stooq_res.source == "stooq"
    assert len(stooq_res.bars) >= 60
    assert all(math.isfinite(b["close"]) and b["close"] > 0 for b in stooq_res.bars)
    assert all(
        b["low"] <= min(b["open"], b["close"]) <= max(b["open"], b["close"]) <= b["high"]
        for b in stooq_res.bars
    )


def test_t1_f4_04_a_share_prefers_tencent_first(client, provider_harness):
    provider_harness.reset_call_log()
    res = client.get("/api/market/quote/600519.SH")
    assert res.status_code == 200
    quote = res.json()
    assert quote["canonical_symbol"] == "600519.SH"
    assert quote["source"].startswith("tencent")
    assert quote["name"] == "贵州茅台"
    assert quote["currency"] == "CNY"
    assert quote["market"] == "a_share"
    assert quote["market_timezone"] == "Asia/Shanghai"
    # CN-lot conversion: 15,000 lots -> 1,500,000 shares (must NOT stay 15,000 or be 10x/1000x off)
    assert quote["volume"] == pytest.approx(1_500_000, rel=0.05)
    # Must prefer Tencent without hitting Yahoo v8 when Tencent succeeds
    assert provider_harness.count_calls(provider="yahoo_v8", symbol="600519.SH") == 0


def test_t1_f4_05_hk_fallback_yahoo_to_tencent(client, provider_harness):
    provider_harness.fail_provider("yahoo_v8", error=500, symbol="0700.HK")

    q_res = client.get("/api/market/quote/0700.HK")
    assert q_res.status_code == 200
    quote = q_res.json()
    assert quote["canonical_symbol"] == "0700.HK"
    assert quote["currency"] == "HKD"
    assert quote["market"] == "hk_equity"
    assert quote["market_timezone"] == "Asia/Hong_Kong"
    assert quote["source"].startswith("tencent")
    assert quote["quality_status"] in {"REALTIME", "DELAYED", "EOD"}
    assert quote["price"] > 0

    b_res = client.get("/api/market/bars/0700.HK?period=6mo")
    assert b_res.status_code == 200
    bars = b_res.json()
    assert isinstance(bars, list) and len(bars) >= 60


# ===========================================================================
# F5 — Incremental Daily OHLCV Persistence & Period Slicing (5 tests)
# ===========================================================================
def test_t1_f5_01_initial_bar_persistence_and_bare_array(client, isolated_db):
    from models.market import HistoricalBar

    res = client.get("/api/market/bars/NVDA?period=1y")
    assert res.status_code == 200
    bars = res.json()
    assert isinstance(bars, list)
    assert len(bars) >= 180
    dates = [b["date"] for b in bars]
    assert dates == sorted(dates)
    assert len(dates) == len(set(dates))
    for bar in bars:
        assert {"date", "open", "high", "low", "close", "volume"}.issubset(bar.keys())
        assert bar["close"] > 0 and bar["open"] > 0

    db = isolated_db["SessionLocal"]()
    try:
        persisted = db.query(HistoricalBar).filter(HistoricalBar.symbol == "NVDA").all()
        assert len(persisted) >= len(bars)
    finally:
        db.close()


def test_t1_f5_02_repeated_upsert_zero_duplicates(client, provider_harness, isolated_db, e2e_helpers):
    from models.market import HistoricalBar

    first_bars = e2e_helpers.generate_ohlcv_bars(count=120, start_price=100.0, seed=5021)
    provider_harness.register_symbol("UPSR", bars=first_bars)

    r1 = client.get("/api/market/bars/UPSR?period=1y")
    assert r1.status_code == 200
    assert len(r1.json()) == 120

    # Mutate latest close and re-sync overlapping date range
    updated_bars = [dict(b) for b in first_bars]
    updated_close = round(updated_bars[-1]["close"] + 12.5, 4)
    updated_bars[-1]["close"] = updated_close
    updated_bars[-1]["high"] = max(updated_bars[-1]["high"], updated_close)
    provider_harness.register_symbol("UPSR", bars=updated_bars)
    e2e_helpers.clear_runtime_caches()

    from data_gateway.gateway import gateway
    gateway.get_bars_with_provenance("UPSR", period="1y", force_refresh=True)

    db = isolated_db["SessionLocal"]()
    try:
        rows = db.query(HistoricalBar).filter(HistoricalBar.symbol == "UPSR").all()
        db_dates = [r.date for r in rows]
        assert len(db_dates) == len(set(db_dates)) == 120
        latest = max(rows, key=lambda r: r.date)
        assert latest.close == pytest.approx(updated_close, abs=0.01)
    finally:
        db.close()


def test_t1_f5_03_incremental_tail_merge(client, provider_harness, e2e_helpers):
    full_303 = e2e_helpers.generate_ohlcv_bars(count=303, start_price=80.0, seed=5031)
    prefix_300 = full_303[:300]
    tail_target_close = 777.25
    full_303[-1]["close"] = tail_target_close
    full_303[-1]["high"] = max(full_303[-1]["high"], tail_target_close)
    full_303[-1]["low"] = min(full_303[-1]["low"], tail_target_close)

    # Phase 1: persist 300 bars ending at T-3
    provider_harness.register_symbol("INCR", bars=prefix_300)
    r1 = client.get("/api/market/bars/INCR?period=2y")
    assert r1.status_code == 200
    assert len(r1.json()) == 300

    # Phase 2: provider now has tail [T-2..T] appended; sync & verify merged history
    provider_harness.register_symbol("INCR", bars=full_303)
    e2e_helpers.clear_runtime_caches()
    r2 = client.get("/api/market/bars/INCR?period=2y")
    assert r2.status_code == 200
    merged = r2.json()
    assert len(merged) == 303
    assert merged[0]["date"] == prefix_300[0]["date"]
    assert merged[-1]["date"] == full_303[-1]["date"]
    assert merged[-1]["close"] == pytest.approx(tail_target_close, abs=0.01)
    dates = [b["date"] for b in merged]
    assert dates == sorted(dates) and len(dates) == len(set(dates))

    # Phase 3 (MD-2 gap backfill): DB ends 50 trading days ago -> fresh sync must backfill entire 50-day gap
    full_gap = e2e_helpers.generate_ohlcv_bars(count=300, start_price=95.0, seed=5035)
    provider_harness.register_symbol("GAPB", bars=full_gap[:250])
    g1 = client.get("/api/market/bars/GAPB?period=2y")
    assert g1.status_code == 200
    assert len(g1.json()) == 250

    provider_harness.register_symbol("GAPB", bars=full_gap)
    e2e_helpers.clear_runtime_caches()
    g2 = client.get("/api/market/bars/GAPB?period=2y")
    assert g2.status_code == 200
    gap_merged = g2.json()
    assert len(gap_merged) == 300
    assert [b["date"] for b in gap_merged] == [b["date"] for b in full_gap]


def test_t1_f5_04_exact_period_slicing(client, provider_harness, e2e_helpers):
    bars_600 = e2e_helpers.generate_ohlcv_bars(count=600, start_price=50.0, seed=5041)
    provider_harness.register_symbol("SLCE", bars=bars_600)

    # Prime DB with full 600-bar history
    r_5y = client.get("/api/market/bars/SLCE?period=5y")
    assert r_5y.status_code == 200
    assert len(r_5y.json()) == 600

    r_1mo = client.get("/api/market/bars/SLCE?period=1mo")
    r_3mo = client.get("/api/market/bars/SLCE?period=3mo")
    r_1y = client.get("/api/market/bars/SLCE?period=1y")
    assert r_1mo.status_code == 200
    assert r_3mo.status_code == 200
    assert r_1y.status_code == 200

    n_1mo, n_3mo, n_1y = len(r_1mo.json()), len(r_3mo.json()), len(r_1y.json())
    assert 15 <= n_1mo <= 35
    assert n_1mo < n_3mo < n_1y < 600


def test_t1_f5_05_weekly_resampling_and_provenance(client, e2e_helpers):
    from data_gateway.gateway import gateway

    daily_res = client.get("/api/market/bars/NVDA?period=1y&interval=1d")
    weekly_res = client.get("/api/market/bars/NVDA?period=1y&interval=1wk")
    assert daily_res.status_code == 200
    assert weekly_res.status_code == 200
    daily = daily_res.json()
    weekly = weekly_res.json()

    assert 35 <= len(weekly) < len(daily) / 3
    for w in weekly:
        assert w["high"] >= max(w["open"], w["close"]) - 1e-6
        assert w["low"] <= min(w["open"], w["close"]) + 1e-6
        assert w["volume"] > 0

    bars, prov = gateway.get_bars_with_provenance("NVDA", period="1y", interval="1d")
    assert len(bars) >= 180
    required_keys = {
        "source",
        "quality_status",
        "fetched_at",
        "fallback_chain_tried",
        "cache_hit",
        "canonical_symbol",
        "market",
        "timezone",
        "currency",
        "adjustment_mode",
    }
    assert required_keys.issubset(prov.keys())
    assert prov["quality_status"] in e2e_helpers.VALID_QUALITY_STATUSES
    assert prov["canonical_symbol"] == "NVDA"
    assert prov["market"] == "us_equity"
    assert prov["currency"] == "USD"


# ===========================================================================
# F6 — Dual-Mode Cache (Redis + LRU) & Honest Health Probe (5 tests)
# ===========================================================================
def test_t1_f6_01_dual_mode_cache_memory_lru(monkeypatch, e2e_helpers):
    cache = e2e_helpers.make_dual_mode_cache(monkeypatch, use_redis=False)
    assert cache.get("quote:NVDA") is None
    cache.set("quote:NVDA", {"price": 142.5}, ttl_seconds=45)
    assert cache.get("quote:NVDA") == {"price": 142.5}

    stats = cache.stats()
    assert stats["backend_mode"] == "memory_lru"
    assert stats["redis_configured"] is False
    assert stats["hits"] >= 1
    assert stats["misses"] >= 1
    assert stats["memory_entries"] >= 1
    assert "ttls" in stats and isinstance(stats["ttls"], dict)
    assert {45, 900, 21600, 300}.issubset(set(stats["ttls"].values()))


def test_t1_f6_02_dual_mode_cache_invalidate_prefix(monkeypatch, e2e_helpers):
    cache = e2e_helpers.make_dual_mode_cache(monkeypatch, use_redis=False)
    cache.set("quote:NVDA:rt", {"p": 140.0}, ttl_seconds=60)
    cache.set("quote:NVDA:eod", {"p": 139.0}, ttl_seconds=60)
    cache.set("quote:AAPL:rt", {"p": 220.0}, ttl_seconds=60)

    cache.invalidate_prefix("quote:NVDA")
    assert cache.get("quote:NVDA:rt") is None
    assert cache.get("quote:NVDA:eod") is None
    assert cache.get("quote:AAPL:rt") == {"p": 220.0}


def test_t1_f6_03_dual_mode_cache_active_redis(monkeypatch, fake_redis_state, e2e_helpers):
    cache = e2e_helpers.make_dual_mode_cache(monkeypatch, use_redis=True, redis_url="redis://localhost:6379/0")
    cache.set("quote:NVDA", {"price": 145.0}, ttl_seconds=45)
    got = cache.get("quote:NVDA")
    assert got == {"price": 145.0}
    assert fake_redis_state.set_count >= 1
    assert fake_redis_state.get_count >= 1

    stats = cache.stats()
    assert stats["backend_mode"] == "redis"
    assert stats["redis_configured"] is True
    assert stats["redis_connected"] is True
    assert stats["redis_error"] is None


def test_t1_f6_04_health_probe_default_memory_mode(client):
    res = client.get("/api/settings/health")
    assert res.status_code == 200
    data = res.json()
    assert data["database_connected"] is True
    assert data["redis_configured"] is False
    assert data["redis_connected"] is None
    assert "进程内缓存" in data["cache_type"]
    assert data["status"] == "HEALTHY"
    assert isinstance(data["checked_at"], str) and "T" in data["checked_at"]


def test_t1_f6_05_health_probe_live_redis_mode(client, monkeypatch, fake_redis_state, e2e_helpers):
    e2e_helpers.reconfigure_gateway_cache(monkeypatch, use_redis=True, redis_url="redis://localhost:6379/0")
    res = client.get("/api/settings/health")
    assert res.status_code == 200
    data = res.json()
    assert data["database_connected"] is True
    assert data["redis_configured"] is True
    assert data["redis_connected"] is True
    assert data["redis_error"] is None
    assert "Redis" in data["cache_type"]
    assert fake_redis_state.ping_count >= 1


# ===========================================================================
# F7 — Real Financial Fundamentals Snapshot (5 tests)
# ===========================================================================
def test_t1_f7_01_fundamentals_22_fields_and_provenance(e2e_helpers):
    from data_gateway.gateway import gateway

    snap = gateway.get_fundamentals("NVDA")
    assert isinstance(snap, dict)
    expected_22 = {
        "sector", "industry", "market_cap", "pe_ttm", "forward_pe", "pb",
        "ps_ttm", "ev_ebitda", "peg_ratio", "roe", "gross_margin",
        "operating_margin", "revenue_growth_yoy", "earnings_growth_yoy",
        "debt_to_equity", "current_ratio", "free_cash_flow", "total_revenue",
        "fcf_to_revenue", "dividend_yield", "beta", "next_earnings_days",
    }
    assert expected_22.issubset(snap.keys())
    assert snap["canonical_symbol"] == "NVDA"
    assert snap["currency"] == "USD"
    prov = snap["provenance"]
    assert prov["quality_status"] in e2e_helpers.VALID_QUALITY_STATUSES
    assert prov["source"]
    assert prov["fetched_at"]


def test_t1_f7_02_derived_fcf_to_revenue_and_peg(provider_harness):
    from data_gateway.gateway import gateway

    info = {
        "symbol": "DERV",
        "shortName": "Derived Metrics Corp",
        "regularMarketPrice": 120.0,
        "marketCap": 200_000_000_000,
        "trailingPE": 30.0,
        "earningsGrowth": 0.25,
        "revenueGrowth": 0.20,
        "freeCashflow": 20_000_000_000,
        "totalRevenue": 100_000_000_000,
        # Intentionally omit pegRatio so gateway derives it
    }
    provider_harness.register_symbol("DERV", yf_info=info, pe_ratio=30.0)
    snap = gateway.get_fundamentals("DERV", force_refresh=True)
    assert snap["fcf_to_revenue"] == pytest.approx(0.20, abs=1e-3)
    assert snap["peg_ratio"] == pytest.approx(1.20, abs=0.05)


def test_t1_f7_03_fundamentals_db_persistence_and_cache_hit(provider_harness, isolated_db, e2e_helpers):
    from sqlalchemy import inspect as sa_inspect, text

    from data_gateway.gateway import gateway

    provider_harness.reset_call_log()
    first = gateway.get_fundamentals("NVDA", force_refresh=True)
    assert first["pe_ttm"] == pytest.approx(28.0, abs=0.1)
    calls_after_first = provider_harness.count_calls(provider="yfinance_info", symbol="NVDA")
    assert calls_after_first >= 1

    # Verify persistence strictly against contracted SQL table name `fundamentals_snapshots`
    assert sa_inspect(isolated_db["engine"]).has_table("fundamentals_snapshots")
    with isolated_db["engine"].connect() as conn:
        row_count = conn.execute(
            text("SELECT COUNT(*) FROM fundamentals_snapshots WHERE symbol = :sym"),
            {"sym": "NVDA"},
        ).scalar_one()
    assert row_count >= 1

    second = gateway.get_fundamentals("NVDA", force_refresh=False)
    assert second["pe_ttm"] == pytest.approx(28.0, abs=0.1)
    assert second["provenance"]["cache_hit"] is True
    assert provider_harness.count_calls(provider="yfinance_info", symbol="NVDA") == calls_after_first


def test_t1_f7_04_tencent_valuation_supplement(provider_harness):
    from data_gateway.gateway import gateway

    # yfinance omits trailingPE and priceToBook while Tencent quote provides them
    sparse_info = {
        "symbol": "TCSUP",
        "shortName": "Tencent Supplemented Corp",
        "regularMarketPrice": 80.0,
        "returnOnEquity": 0.22,
    }
    provider_harness.register_symbol(
        "TCSUP",
        name="Tencent Supplemented Corp",
        pe_ratio=21.5,
        pb_ratio=3.4,
        market_cap=120_000_000_000.0,
        yf_info=sparse_info,
    )
    snap = gateway.get_fundamentals("TCSUP", force_refresh=True)
    assert snap["pe_ttm"] == pytest.approx(21.5, abs=0.1)
    assert snap["pb"] == pytest.approx(3.4, abs=0.1)
    assert snap["roe"] == pytest.approx(0.22, abs=0.01)


def test_t1_f7_05_fundamentals_earnings_beta_and_cross_market_currency():
    from data_gateway.gateway import gateway

    us_snap = gateway.get_fundamentals("NVDA", force_refresh=True)
    assert us_snap["currency"] == "USD"
    assert us_snap["beta"] == pytest.approx(1.25, abs=0.01)
    assert isinstance(us_snap["next_earnings_days"], (int, float))
    assert us_snap["next_earnings_days"] > 0

    hk_snap = gateway.get_fundamentals("0700.HK", force_refresh=True)
    assert hk_snap["canonical_symbol"] == "0700.HK"
    assert hk_snap["currency"] == "HKD"

    cn_snap = gateway.get_fundamentals("600519.SH", force_refresh=True)
    assert cn_snap["canonical_symbol"] == "600519.SH"
    assert cn_snap["currency"] == "CNY"


# ===========================================================================
# F8 — Multi-Provider Telemetry, `tzdata` & Account Init Fix (5 tests)
# ===========================================================================
def test_t1_f8_01_healthy_provider_recorded_in_status(client):
    q = client.get("/api/market/quote/NVDA")
    assert q.status_code == 200

    st = client.get("/api/market/status")
    assert st.status_code == 200
    rows = st.json()
    assert isinstance(rows, list) and len(rows) >= 1
    healthy = [r for r in rows if r["status"] == "HEALTHY"]
    assert len(healthy) >= 1
    rec = healthy[0]
    assert rec["latency_ms"] is not None and rec["latency_ms"] >= 0
    assert rec["error_count"] == 0
    assert rec["last_sync"] is not None


def test_t1_f8_02_fallback_records_every_attempted_provider(client, provider_harness):
    provider_harness.fail_provider("yahoo_v8", error=500, symbol="NVDA")
    provider_harness.fail_provider("yfinance", error=RuntimeError("yf down"), symbol="NVDA")

    q = client.get("/api/market/quote/NVDA?refresh=true")
    assert q.status_code == 200

    st = client.get("/api/market/status")
    assert st.status_code == 200
    by_source = {r["source"]: r for r in st.json()}
    assert "yahoo_v8" in by_source and by_source["yahoo_v8"]["status"] == "DEGRADED"
    assert by_source["yahoo_v8"]["error_count"] >= 1
    assert by_source["yahoo_v8"]["details"]
    assert "yfinance" in by_source and by_source["yfinance"]["status"] == "DEGRADED"
    assert any(k.startswith("tencent") and v["status"] == "HEALTHY" for k, v in by_source.items())


def test_t1_f8_03_iana_timezones_via_tzdata():
    for tz_name in ("America/New_York", "Asia/Hong_Kong", "Asia/Shanghai"):
        tz = ZoneInfo(tz_name)
        assert tz.key == tz_name


def test_t1_f8_04_ensure_default_account_returns_account_on_empty_db(isolated_db):
    from database import ensure_default_account
    from models.trade import SimulatedAccount

    db = isolated_db["SessionLocal"]()
    try:
        db.query(SimulatedAccount).delete()
        db.commit()
    finally:
        db.close()

    account = ensure_default_account()
    assert account is not None
    assert account.starting_cash > 0
    assert account.cash == account.starting_cash


def test_t1_f8_05_portfolio_endpoint_fresh_db_returns_200(client):
    res = client.get("/api/signals/portfolio")
    assert res.status_code == 200
    data = res.json()
    assert data["account_available"] is True
    assert data["starting_cash"] is not None and data["starting_cash"] > 0
    assert data["cash"] is not None and math.isfinite(data["cash"])
    assert data["holdings"] == []


# ===========================================================================
# F9 — Unified Upstream Adapters & `/api/settings/adapters` (5 tests)
# ===========================================================================
def test_t1_f9_01_adapters_endpoint_dict_contract(client):
    res = client.get("/api/settings/adapters")
    assert res.status_code == 200
    data = res.json()
    assert isinstance(data["checked_at"], str) and "T" in data["checked_at"]
    adapters = data["adapters"]
    assert isinstance(adapters, dict)
    for key in ("vibe_research", "vibe_trading", "uzi_skill"):
        assert key in adapters
        entry = adapters[key]
        assert isinstance(entry["available"], bool)
        assert isinstance(entry["path"], str)
        assert entry["status"] in {"MOUNTED", "STANDALONE_FALLBACK"}
        assert isinstance(entry["features"], list)


def test_t1_f9_02_adapters_additive_runtime_metadata(client):
    res = client.get("/api/settings/adapters")
    assert res.status_code == 200
    adapters = res.json()["adapters"]
    for key in ("vibe_research", "vibe_trading", "uzi_skill"):
        entry = adapters[key]
        assert "mode" in entry and isinstance(entry["mode"], str) and entry["mode"]
        assert "version" in entry and isinstance(entry["version"], str) and entry["version"]
        assert "capabilities" in entry and isinstance(entry["capabilities"], list) and len(entry["capabilities"]) >= 1


def test_t1_f9_03_uzi_skill_adapter_standalone_consensus():
    from adapters.uzi_skill_adapter import UziSkillAdapter

    adapter = UziSkillAdapter()
    bullish_fund = {
        "roe": 0.45,
        "gross_margin": 0.70,
        "operating_margin": 0.45,
        "revenue_growth_yoy": 0.40,
        "earnings_growth_yoy": 0.50,
        "pe_ttm": 22.0,
        "peg_ratio": 0.9,
        "debt_to_equity": 30.0,
        "current_ratio": 3.0,
        "fcf_to_revenue": 0.35,
    }
    bullish_tech = {
        "rsi_14": 58.0,
        "macd_hist": 0.015,
        "macd_bullish": True,
        "return_20d": 0.12,
        "return_60d": 0.25,
        "relative_strength_60d": 0.15,
        "volume_ratio_20d": 1.35,
        "ma20_above_ma60": True,
        "close": 150.0,
        "ma20": 142.0,
        "ma60": 130.0,
    }
    res = adapter.evaluate_consensus(bullish_fund, bullish_tech)
    assert isinstance(res, dict)
    assert isinstance(res["school_votes"], list) and len(res["school_votes"]) >= 3
    assert -5.0 <= res["investment_modifier"] <= 5.0
    assert -3.0 <= res["timing_modifier"] <= 3.0
    assert isinstance(res["source"], str) and res["source"]


def test_t1_f9_04_vibe_research_adapter_standalone_digestion():
    from adapters.vibe_research_adapter import VibeResearchAdapter

    adapter = VibeResearchAdapter()
    out = adapter.calculate_valuation_digestion(pe_ttm=40.0, growth_rate=0.20, anchor_pe=25.0)
    assert isinstance(out, dict)
    expected = round(math.log(40.0 / 25.0) / math.log(1.20), 2)
    assert out["digestion_years"] == pytest.approx(expected, abs=0.01)
    assert out["peg"] == pytest.approx(2.0, abs=0.01)


def test_t1_f9_05_vibe_trading_adapter_honest_chains_and_brokers(client, e2e_helpers):
    from adapters.vibe_trading_adapter import VibeTradingAdapter

    ad_res = client.get("/api/settings/adapters")
    assert ad_res.status_code == 200
    vt_entry = ad_res.json()["adapters"]["vibe_trading"]
    assert vt_entry["status"] in {"MOUNTED", "STANDALONE_FALLBACK"}

    adapter = VibeTradingAdapter()
    inspected = e2e_helpers.inspect_vibe_trading_adapter(adapter)
    assert inspected, "VibeTradingAdapter must expose fallback chain / status / broker metadata"
    serialized = json.dumps({"api": vt_entry, "adapter": inspected}, ensure_ascii=False).lower()
    # Must reflect genuinely implemented providers and broker metadata (zero vaporware MD-8)
    assert any(src in serialized for src in ("yahoo_v8", "tencent", "yfinance", "stooq"))
    assert "brokers" in inspected or any(tok in serialized for tok in ("broker", "paper", "ibkr", "futu", "simulated"))
    for vaporware in ("finnhub", "polygon", "akshare", "tushare"):
        assert vaporware not in serialized


# ===========================================================================
# F10 — Deterministic Technical Indicators (5 tests)
# ===========================================================================
def test_t1_f10_01_uptrend_vs_downtrend_timing_discrimination(client, provider_harness, e2e_helpers):
    up_bars = e2e_helpers.generate_ohlcv_bars(count=260, start_price=100.0, daily_return=0.0025, volatility=0.006, breakout_tail=True, seed=1001)
    dn_bars = e2e_helpers.generate_ohlcv_bars(count=260, start_price=200.0, daily_return=-0.0025, volatility=0.006, seed=1001)
    provider_harness.register_symbol("UPTR", bars=up_bars)
    provider_harness.register_symbol("DOWN", bars=dn_bars)

    up_res = client.get("/api/scoring/evaluate/UPTR")
    dn_res = client.get("/api/scoring/evaluate/DOWN")
    assert up_res.status_code == 200 and dn_res.status_code == 200
    assert up_res.json()["timing_score"] > dn_res.json()["timing_score"] + 10.0


def test_t1_f10_02_price_normalized_macd_scale_invariance(client, provider_harness, e2e_helpers):
    # $2 vs $2000 crosses unnormalized -0.05 MACD threshold (SC-5) and proves real MACD measurement
    base_bars = e2e_helpers.generate_ohlcv_bars(count=260, start_price=2.0, daily_return=0.0015, volatility=0.009, seed=1002)
    scaled_bars = e2e_helpers.scale_bars(base_bars, 1000.0)
    info = e2e_helpers.make_strong_yf_info(symbol="SCAL", price=base_bars[-1]["close"])
    provider_harness.register_symbol("SCALA", bars=base_bars, yf_info=dict(info))
    info_b = dict(info)
    info_b["regularMarketPrice"] = scaled_bars[-1]["close"]
    provider_harness.register_symbol("SCALB", bars=scaled_bars, yf_info=info_b)

    res_a = client.get("/api/scoring/evaluate/SCALA").json()
    res_b = client.get("/api/scoring/evaluate/SCALB").json()
    # Reject RSI-only scorer: a real MACD metric must be recorded in timing measured_inputs
    mi_a = res_a["provenance"]["timing"]["measured_inputs"]
    assert any("macd" in k.lower() for k in mi_a), f"Expected measured MACD input, got {list(mi_a.keys())}"
    assert res_a["timing_score"] == pytest.approx(res_b["timing_score"], abs=0.05)
    bt_a = res_a["breakdown"]["timing"]
    bt_b = res_b["breakdown"]["timing"]
    macd_key = next((k for k in bt_a if "macd" in k.lower()), None)
    assert macd_key is not None, f"Expected MACD key in timing breakdown, got {list(bt_a.keys())}"
    assert bt_a[macd_key] == pytest.approx(bt_b[macd_key], abs=0.01)


def test_t1_f10_03_volatility_and_drawdown_risk_discrimination(client, provider_harness, e2e_helpers):
    hi_bars = e2e_helpers.generate_ohlcv_bars(count=260, start_price=100.0, daily_return=0.0, volatility=0.035, drawdown_depth=0.45, seed=1003)
    lo_bars = e2e_helpers.generate_ohlcv_bars(count=260, start_price=100.0, daily_return=0.0005, volatility=0.003, drawdown_depth=0.0, seed=1003)
    provider_harness.register_symbol("HIVOL", bars=hi_bars)
    provider_harness.register_symbol("LOVOL", bars=lo_bars)

    hi_res = client.get("/api/scoring/evaluate/HIVOL").json()
    lo_res = client.get("/api/scoring/evaluate/LOVOL").json()
    assert hi_res["risk_score"] > lo_res["risk_score"] + 15.0
    assert hi_res["breakdown"]["risk"]["volatility"] > lo_res["breakdown"]["risk"]["volatility"] + 15.0
    assert hi_res["breakdown"]["risk"]["max_drawdown"] > lo_res["breakdown"]["risk"]["max_drawdown"] + 15.0


def test_t1_f10_04_60d_relative_strength_vs_benchmark(client, provider_harness, e2e_helpers):
    stock_bars = e2e_helpers.generate_ohlcv_bars(count=260, start_price=100.0, daily_return=0.001, volatility=0.005, seed=1004)
    provider_harness.register_symbol("RSST", bars=stock_bars)

    # Weak benchmark (-10%+ over recent 60D)
    weak_spy = e2e_helpers.generate_ohlcv_bars(count=260, start_price=500.0, daily_return=-0.0025, volatility=0.005, seed=1005)
    provider_harness.register_symbol("SPY", bars=weak_spy)
    r_weak_bench = client.get("/api/scoring/evaluate/RSST").json()

    # Strong benchmark (+25%+ over recent 60D)
    strong_spy = e2e_helpers.generate_ohlcv_bars(count=260, start_price=500.0, daily_return=0.0045, volatility=0.005, seed=1005)
    provider_harness.register_symbol("SPY", bars=strong_spy)
    e2e_helpers.clear_runtime_caches()
    # Force DB bar overwrite for SPY
    from data_gateway.gateway import gateway
    gateway.get_bars_with_provenance("SPY", period="2y", force_refresh=True)
    r_strong_bench = client.get("/api/scoring/evaluate/RSST").json()

    assert r_weak_bench["timing_score"] > r_strong_bench["timing_score"]


def test_t1_f10_05_indicators_module_deterministic_and_finite(e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=260, start_price=100.0, daily_return=0.0012, volatility=0.01, seed=1006)
    bench = e2e_helpers.generate_ohlcv_bars(count=260, start_price=400.0, daily_return=0.0005, volatility=0.007, seed=1007)

    compute_fn = e2e_helpers.discover_indicator_compute_fn()
    out1 = e2e_helpers.invoke_indicator_fn(compute_fn, bars, benchmark_bars=bench)
    out2 = e2e_helpers.invoke_indicator_fn(compute_fn, bars, benchmark_bars=bench)

    assert out1 == out2
    assert isinstance(out1, dict) and len(out1) >= 8
    numeric_vals = [v for v in out1.values() if isinstance(v, (int, float)) and not isinstance(v, bool)]
    assert len(numeric_vals) >= 6
    assert all(math.isfinite(v) for v in numeric_vals)


# ===========================================================================
# F11 — `measured_v2` Investment Scorer (5 tests)
# ===========================================================================
def test_t1_f11_01_strong_fundamentals_measured_v2(client, provider_harness, e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=260, start_price=120.0, seed=1101)
    provider_harness.register_symbol("STRG", bars=bars, yf_info=e2e_helpers.make_strong_yf_info("STRG", price=bars[-1]["close"]))

    res = client.get("/api/scoring/evaluate/STRG")
    assert res.status_code == 200
    data = res.json()
    inv_prov = data["provenance"]["investment"]
    assert inv_prov["method"] == "measured_v2"
    assert data["investment_score"] > 75.0
    assert inv_prov["heuristic_components"] == []
    assert inv_prov["unavailable_inputs"] == []


def test_t1_f11_02_weak_fundamentals_sensitivity(client, provider_harness, e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=260, start_price=25.0, seed=1102)
    provider_harness.register_symbol("WEAK", bars=bars, yf_info=e2e_helpers.make_weak_yf_info("WEAK", price=bars[-1]["close"]), pe_ratio=95.0)
    provider_harness.register_symbol("STRG2", bars=bars, yf_info=e2e_helpers.make_strong_yf_info("STRG2", price=bars[-1]["close"]), pe_ratio=28.0)

    weak_data = client.get("/api/scoring/evaluate/WEAK").json()
    strong_data = client.get("/api/scoring/evaluate/STRG2").json()
    assert weak_data["provenance"]["investment"]["method"] == "measured_v2"
    assert weak_data["investment_score"] < 45.0
    assert strong_data["investment_score"] - weak_data["investment_score"] >= 30.0


def test_t1_f11_03_active_breakdown_keys_preserved(client):
    res = client.get("/api/scoring/evaluate/NVDA")
    assert res.status_code == 200
    inv_bd = res.json()["breakdown"]["investment"]
    expected_keys = {"quality", "profitability", "growth", "health", "valuation", "cash_flow"}
    assert set(inv_bd.keys()) == expected_keys
    for k, v in inv_bd.items():
        assert isinstance(v, (int, float)) and math.isfinite(v), f"Invalid breakdown value for {k}: {v}"
        assert 0.0 <= float(v) <= 100.0


def test_t1_f11_04_provenance_measured_inputs_and_factor_status(client, provider_harness, e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=260, start_price=120.0, seed=1104)
    provider_harness.register_symbol("FULLF", bars=bars, yf_info=e2e_helpers.make_strong_yf_info("FULLF", price=bars[-1]["close"]))

    data = client.get("/api/scoring/evaluate/FULLF").json()
    inv_prov = data["provenance"]["investment"]
    assert inv_prov["method"] == "measured_v2"
    mi = inv_prov["measured_inputs"]
    assert mi["gross_margin"] == pytest.approx(0.72, abs=1e-3)
    assert mi["roe"] == pytest.approx(0.90, abs=1e-3)
    assert mi["revenue_growth_yoy"] == pytest.approx(0.55, abs=1e-3)
    assert mi["fcf_to_revenue"] == pytest.approx(0.45, abs=1e-3)
    assert mi["pe_ttm"] == pytest.approx(28.0, abs=0.1)

    fs = inv_prov["factor_status"]
    for factor in ("quality", "profitability", "growth", "health", "valuation", "cash_flow"):
        assert fs[factor] == "measured"


def test_t1_f11_05_score_persists_to_history(client):
    eval_res = client.get("/api/scoring/evaluate/NVDA")
    assert eval_res.status_code == 200
    ev = eval_res.json()

    hist_res = client.get("/api/scoring/history/NVDA")
    assert hist_res.status_code == 200
    hist = hist_res.json()
    assert isinstance(hist, list) and len(hist) >= 1
    latest = hist[0]
    assert latest["symbol"] == "NVDA"
    assert latest["investment_score"] == pytest.approx(ev["investment_score"], abs=0.05)
    assert latest["timing_score"] == pytest.approx(ev["timing_score"], abs=0.05)
    assert latest["risk_score"] == pytest.approx(ev["risk_score"], abs=0.05)
    assert latest["composite_score"] == pytest.approx(ev["composite_score"], abs=0.05)


# ===========================================================================
# F12a — Upgraded Timing/Risk Scoring & VIX/Earnings Honesty (5 tests)
# ===========================================================================
def test_t1_f12a_01_market_overview_vix_regimes(client, provider_harness, e2e_helpers):
    for vix_val, expected_regime in ((12.5, "COMPLACENT"), (32.0, "HIGH_VOLATILITY"), (20.0, "NORMAL")):
        provider_harness.set_vix(vix_val)
        e2e_helpers.clear_runtime_caches()
        res = client.get("/api/market/overview")
        assert res.status_code == 200
        body = res.json()
        assert body["vix_available"] is True
        assert body["vix_level"] == pytest.approx(vix_val, abs=0.05)
        assert body["market_regime"] == expected_regime


def test_t1_f12a_02_risk_scorer_real_vix_sensitivity(e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=120, start_price=100.0, seed=1202)
    quote = {"pe_ratio": 25.0, "price": bars[-1]["close"]}

    low_vix = e2e_helpers.call_risk_scorer("NVDA", quote, bars, market_vix=13.0)
    high_vix = e2e_helpers.call_risk_scorer("NVDA", quote, bars, market_vix=35.0)

    assert high_vix["breakdown"]["systemic_risk"] > low_vix["breakdown"]["systemic_risk"] + 20.0
    assert low_vix["provenance"]["measured_inputs"]["vix"] == pytest.approx(13.0, abs=0.01)
    assert high_vix["provenance"]["measured_inputs"]["vix"] == pytest.approx(35.0, abs=0.01)
    assert not any("vix" in s.lower() for s in low_vix["provenance"]["unavailable_inputs"])


def test_t1_f12a_03_risk_scorer_real_earnings_proximity(e2e_helpers):
    bars = e2e_helpers.generate_ohlcv_bars(count=120, start_price=100.0, seed=1203)
    quote = {"pe_ratio": 25.0, "price": bars[-1]["close"]}

    imminent = e2e_helpers.call_risk_scorer("NVDA", quote, bars, market_vix=18.0, next_earnings_days=3)
    distant = e2e_helpers.call_risk_scorer("NVDA", quote, bars, market_vix=18.0, next_earnings_days=45)

    assert imminent["breakdown"]["event_risk"] >= 75.0
    assert distant["breakdown"]["event_risk"] <= 35.0
    assert imminent["provenance"]["measured_inputs"].get("next_earnings_days") == 3
    assert distant["provenance"]["measured_inputs"].get("next_earnings_days") == 45
    assert not any("earnings" in s.lower() or "财报" in s for s in imminent["provenance"]["unavailable_inputs"])


def test_t1_f12a_04_timing_scorer_real_indicators_and_provenance(client):
    res = client.get("/api/scoring/evaluate/NVDA")
    assert res.status_code == 200
    data = res.json()
    tim_bd = data["breakdown"]["timing"]
    assert isinstance(tim_bd, dict) and len(tim_bd) >= 4
    for v in tim_bd.values():
        assert isinstance(v, (int, float)) and 0.0 <= float(v) <= 100.0
    tim_prov = data["provenance"]["timing"]
    mi = tim_prov["measured_inputs"]
    assert isinstance(mi, dict) and len(mi) >= 3
    # Verify real MACD/RSI provenance rather than heuristic approximation
    assert "未单独计算" not in str(tim_prov.get("limitations", ""))


def test_t1_f12a_05_fusion_composite_formula_and_trace(client, e2e_helpers):
    res = client.get("/api/scoring/evaluate/NVDA")
    assert res.status_code == 200
    data = res.json()
    cw = data["calculation_trace"]["composite_weights"]
    expected = e2e_helpers.compute_expected_composite(
        inv=data["investment_score"],
        tim=data["timing_score"],
        rsk=data["risk_score"],
        inv_w=cw["investment_weight"],
        tim_w=cw["timing_weight"],
        risk_pen=cw["risk_penalty"],
    )
    assert data["composite_score"] == pytest.approx(expected, abs=0.11)


# ===========================================================================
# F12b — UZI-Skill Consensus & Vibe-Research Valuation Digestion (5 tests)
# ===========================================================================
def test_t1_f12b_01_valuation_digestion_log_formula():
    from adapters.vibe_research_adapter import VibeResearchAdapter

    out = VibeResearchAdapter().calculate_valuation_digestion(pe_ttm=50.0, growth_rate=0.25, anchor_pe=25.0)
    expected_years = round(math.log(50.0 / 25.0) / math.log(1.25), 2)
    assert out["digestion_years"] == pytest.approx(expected_years, abs=1e-6)
    assert out["digestion_years"] == 3.11
    assert out["peg"] == 2.0


def test_t1_f12b_02_valuation_digestion_real_zero():
    from adapters.vibe_research_adapter import VibeResearchAdapter

    out = VibeResearchAdapter().calculate_valuation_digestion(pe_ttm=20.0, growth_rate=0.15, anchor_pe=25.0)
    assert out["digestion_years"] is not None
    assert out["digestion_years"] == 0.0
    assert out["peg"] == 1.33


def test_t1_f12b_03_uzi_consensus_bullish_modifiers():
    from adapters.uzi_skill_adapter import UziSkillAdapter

    bull_fund = {
        "roe": 0.50, "gross_margin": 0.72, "operating_margin": 0.55,
        "revenue_growth_yoy": 0.50, "earnings_growth_yoy": 0.60,
        "pe_ttm": 18.0, "peg_ratio": 0.7, "debt_to_equity": 20.0,
        "current_ratio": 3.5, "fcf_to_revenue": 0.40,
    }
    bull_tech = {
        "rsi_14": 58.0, "macd_hist": 0.02, "macd_bullish": True,
        "return_20d": 0.14, "return_60d": 0.28, "relative_strength_60d": 0.18,
        "volume_ratio_20d": 1.35, "ma20_above_ma60": True,
        "close": 160.0, "ma20": 150.0, "ma60": 135.0,
    }
    out = UziSkillAdapter().evaluate_consensus(bull_fund, bull_tech)
    assert 0.0 < out["investment_modifier"] <= 5.0
    assert 0.0 < out["timing_modifier"] <= 3.0
    assert isinstance(out["school_votes"], list) and len(out["school_votes"]) >= 3
    assert isinstance(out["source"], str) and out["source"]


def test_t1_f12b_04_uzi_consensus_bearish_modifiers():
    from adapters.uzi_skill_adapter import UziSkillAdapter

    bear_fund = {
        "roe": -0.05, "gross_margin": 0.08, "operating_margin": -0.10,
        "revenue_growth_yoy": -0.20, "earnings_growth_yoy": -0.35,
        "pe_ttm": 120.0, "peg_ratio": 6.0, "debt_to_equity": 400.0,
        "current_ratio": 0.5, "fcf_to_revenue": -0.12,
    }
    bear_tech = {
        "rsi_14": 84.0, "macd_hist": -0.03, "macd_bullish": False,
        "return_20d": -0.18, "return_60d": -0.35, "relative_strength_60d": -0.25,
        "volume_ratio_20d": 0.65, "ma20_above_ma60": False,
        "close": 60.0, "ma20": 72.0, "ma60": 85.0,
    }
    out = UziSkillAdapter().evaluate_consensus(bear_fund, bear_tech)
    assert -5.0 <= out["investment_modifier"] < 0.0
    assert -3.0 <= out["timing_modifier"] < 0.0


def test_t1_f12b_05_evaluate_endpoint_surfaces_consensus_and_digestion(client, e2e_helpers):
    res = client.get("/api/scoring/evaluate/NVDA")
    assert res.status_code == 200
    data = res.json()
    for field in ("investment_score", "timing_score", "risk_score", "composite_score"):
        assert 0.0 <= data[field] <= 100.0

    consensus = e2e_helpers.extract_consensus(data)
    assert consensus is not None
    assert -5.0 <= consensus["investment_modifier"] <= 5.0
    assert -3.0 <= consensus["timing_modifier"] <= 3.0
    assert isinstance(consensus["school_votes"], list) and len(consensus["school_votes"]) >= 3

    digestion = e2e_helpers.extract_valuation_digestion(data)
    assert digestion is not None
    assert "digestion_years" in digestion


# ===========================================================================
# F13 — Dynamic Provenance, Runtime Config Persistence & API Parity (5 tests)
# ===========================================================================
def test_t1_f13_01_settings_config_update_and_readback(client):
    upd = client.post(
        "/api/settings/config",
        json={
            "scoring_weights": {"investment_weight": 0.8, "timing_weight": 0.2, "risk_penalty": 0.0},
            "decision_thresholds": {"l2_min_investment": 65.0},
        },
    )
    assert upd.status_code == 200
    body = upd.json()
    assert body["status"] == "UPDATED"
    assert body["persisted"] is True
    assert body["config"]["scoring_weights"]["investment_weight"] == 0.8
    assert body["config"]["scoring_weights"]["timing_weight"] == 0.2
    assert body["config"]["scoring_weights"]["risk_penalty"] == 0.0
    assert body["config"]["decision_thresholds"]["l2_min_investment"] == 65.0

    readback = client.get("/api/settings/config").json()
    assert readback["persisted"] is True
    assert readback["config"]["scoring_weights"]["investment_weight"] == 0.8
    assert readback["config"]["decision_thresholds"]["l2_min_investment"] == 65.0


def test_t1_f13_02_runtime_config_survives_reload(client):
    from runtime_config import load_runtime_config

    r = client.post(
        "/api/settings/config",
        json={
            "scoring_weights": {"investment_weight": 0.75, "timing_weight": 0.25, "risk_penalty": 0.2},
            "decision_thresholds": {"l2_min_timing": 62.0},
        },
    )
    assert r.status_code == 200

    cfg, persisted = load_runtime_config()
    assert persisted is True
    assert cfg["scoring_weights"]["investment_weight"] == 0.75
    assert cfg["scoring_weights"]["timing_weight"] == 0.25
    assert cfg["scoring_weights"]["risk_penalty"] == 0.2
    assert cfg["decision_thresholds"]["l2_min_timing"] == 62.0


def test_t1_f13_03_screener_dynamic_measured_v2_provenance(client):
    res = client.post("/api/screener/scan", json={})
    assert res.status_code == 200
    data = res.json()
    assert data["matches_count"] >= 1
    assert len(data["items"]) >= 1
    for item in data["items"]:
        assert item["score_method"] == "measured_v2"
    note = data.get("score_note") or ""
    assert "heuristic_v1" not in note
    assert any(tok in note for tok in ("measured_v2", "实测", "真实财报", "财报数据"))


def test_t1_f13_04_daily_brief_dynamic_measured_v2_provenance(client):
    res = client.get("/api/signals/daily-brief?force_regenerate=true")
    assert res.status_code == 200
    data = res.json()
    assert data["status"] == "GENERATED"
    assert isinstance(data["markdown"], str) and len(data["markdown"]) > 100
    combined_note = f"{data.get('data_note', '')} {data['markdown']}"
    assert "heuristic_v1" not in combined_note
    assert "非财报实测值" not in (data.get("data_note") or "")
    assert any(tok in combined_note for tok in ("measured_v2", "实测", "真实财报", "财报数据"))


def test_t1_f13_05_custom_evaluate_no_db_pollution(client, e2e_helpers):
    before = client.get("/api/scoring/history/AAPL").json()
    assert len(before) == 0

    res = client.post(
        "/api/scoring/custom-evaluate",
        json={
            "symbol": "AAPL",
            "weights": {
                "composite": {"investment_weight": 0.85, "timing_weight": 0.15, "risk_penalty": 0.10}
            },
        },
    )
    assert res.status_code == 200
    data = res.json()
    cw = data["calculation_trace"]["composite_weights"]
    assert cw["investment_weight"] == pytest.approx(0.85, abs=0.01)
    assert cw["timing_weight"] == pytest.approx(0.15, abs=0.01)
    assert cw["risk_penalty"] == pytest.approx(0.10, abs=0.01)
    expected = e2e_helpers.compute_expected_composite(
        data["investment_score"], data["timing_score"], data["risk_score"], 0.85, 0.15, 0.10
    )
    assert data["composite_score"] == pytest.approx(expected, abs=0.11)

    after = client.get("/api/scoring/history/AAPL").json()
    assert len(after) == 0


# ===========================================================================
# F14 — Evidence-Chain AI Research (`GET /api/research/{symbol}`) (5 tests)
# ===========================================================================
def test_t1_f14_01_research_deterministic_no_key(client):
    res = client.get("/api/research/NVDA")
    assert res.status_code == 200
    data = res.json()
    assert data["symbol"] == "NVDA"
    assert data["canonical_symbol"] == "NVDA"
    assert data["market"] == "us_equity"
    assert data["currency"] == "USD"
    assert data["market_timezone"] == "America/New_York"
    assert isinstance(data["generated_at"], str) and "T" in data["generated_at"]
    assert data["llm_configured"] is False
    assert data["generation_mode"] == "deterministic_evidence_brief"
    assert data["llm_status"] == "not_configured"
    assert data["ai_interpretation"] is None


def test_t1_f14_02_research_evidence_chain_integrity(client):
    res = client.get("/api/research/NVDA")
    assert res.status_code == 200
    evidences = res.json()["evidences"]
    assert isinstance(evidences, list) and len(evidences) >= 4
    expected_ids = [f"E{i}" for i in range(1, len(evidences) + 1)]
    assert [e["id"] for e in evidences] == expected_ids
    for ev in evidences:
        assert isinstance(ev["category"], str) and ev["category"].strip()
        assert isinstance(ev["fact"], str) and ev["fact"].strip()
        assert isinstance(ev["source"], str) and ev["source"].strip()
        assert ev.get("as_of") is not None

    # Domain coverage: evidence chain must span quote/technicals, fundamentals/valuation, 3D scores, and risk/VIX
    ev_blob = " ".join(f"{e['category']} {e['fact']}" for e in evidences).lower()
    assert any(k in ev_blob for k in ("price", "quote", "close", "rsi", "ma", "价格", "报价", "行情", "技术"))
    assert any(k in ev_blob for k in ("pe", "roe", "margin", "revenue", "valuation", "fundamental", "估值", "毛利", "营收", "财报", "基本面"))
    assert any(k in ev_blob for k in ("score", "investment", "timing", "composite", "评分", "投资", "择时", "综合"))
    assert any(k in ev_blob for k in ("risk", "vix", "drawdown", "volatility", "风险", "回撤", "波动"))


def test_t1_f14_03_research_ten_dimensions_and_strict_separation(client):
    res = client.get("/api/research/NVDA")
    assert res.status_code == 200
    data = res.json()
    valid_ids = {e["id"] for e in data["evidences"]}
    dims = data["ten_dimensions"]
    assert isinstance(dims, list) and len(dims) == 10
    assert [d["index"] for d in dims] == list(range(1, 11))

    for d in dims:
        assert d["type"] in {"fact", "inference", "falsification"}
        assert isinstance(d["title"], str) and d["title"].strip()
        assert isinstance(d["content"], str) and d["content"].strip()
        assert isinstance(d["evidence_refs"], list) and len(d["evidence_refs"]) >= 1
        assert set(d["evidence_refs"]).issubset(valid_ids)

    fact_dims = [d for d in dims if d["type"] == "fact"]
    inf_dims = [d for d in dims if d["type"] == "inference"]
    fals_dims = [d for d in dims if d["type"] == "falsification"]
    assert len(data["facts"]) >= len(fact_dims) >= 1
    assert all(item.get("type") == "fact" for item in data["facts"])
    assert len(data["inferences"]) >= len(inf_dims) >= 1
    assert all(item.get("type") == "inference" for item in data["inferences"])
    assert len(fals_dims) >= 1, "10-dimension report must contain at least one falsification dimension"
    assert isinstance(data["falsification_conditions"], list) and len(data["falsification_conditions"]) >= 1
    assert all(isinstance(c, str) and c.strip() for c in data["falsification_conditions"])


def test_t1_f14_04_research_mocked_llm_synthesis(client, monkeypatch, provider_harness, e2e_helpers):
    api_key = "sk-e2e-happy-test-key-0001"
    e2e_helpers.configure_llm_env(
        monkeypatch,
        api_key=api_key,
        provider="deepseek",
        base_url="https://api.deepseek.com/v1",
        model="deepseek-chat",
    )
    provider_harness.llm_mode = "ok"
    provider_harness.llm_response_text = "基于 [E1] 与 [E2] 的实测指标，该股核心盈利质量较高，但需监控 [E4] 风险边界。"

    res = client.get("/api/research/NVDA?refresh=true")
    assert res.status_code == 200
    data = res.json()
    assert data["llm_configured"] is True
    assert data["generation_mode"] == "llm_synthesized"
    assert data["llm_status"] == "ok"
    assert data["llm_error"] is None

    valid_ids = {e["id"] for e in data["evidences"]}
    ai = data["ai_interpretation"]
    assert isinstance(ai, dict)
    assert ai["type"] == "ai_interpretation"
    assert ai["provider"]
    assert ai["model"]
    assert "[E1]" in ai["content"]
    assert isinstance(ai["evidence_refs"], list) and len(ai["evidence_refs"]) >= 1
    assert set(ai["evidence_refs"]).issubset(valid_ids)

    # Strict separation: AI prose must NOT bleed into deterministic facts/inferences/ten_dimensions
    assert len(data["facts"]) >= 1
    assert all(item.get("type") == "fact" for item in data["facts"])
    ai_text = ai["content"].strip()
    assert ai_text not in json.dumps(data["facts"], ensure_ascii=False)
    assert ai_text not in json.dumps(data["inferences"], ensure_ascii=False)
    assert ai_text not in json.dumps(data["ten_dimensions"], ensure_ascii=False)

    # Verify outgoing LLM HTTP request carries grounding prompt ([E1]) and server-side auth header
    assert len(provider_harness.llm_calls) >= 1
    llm_call = provider_harness.llm_calls[0]
    hdrs_lower = {k.lower(): v for k, v in llm_call["headers"].items()}
    auth_val = hdrs_lower.get("authorization", "") or hdrs_lower.get("x-api-key", "")
    assert api_key in auth_val
    assert "[E1]" in json.dumps(llm_call["body"], ensure_ascii=False)


def test_t1_f14_05_research_cross_market_hk_and_cn(client):
    hk = client.get("/api/research/0700.HK")
    assert hk.status_code == 200
    hk_data = hk.json()
    assert hk_data["canonical_symbol"] == "0700.HK"
    assert hk_data["currency"] == "HKD"
    assert hk_data["market"] == "hk_equity"
    assert hk_data["market_timezone"] == "Asia/Hong_Kong"
    assert len(hk_data["evidences"]) >= 4 and len(hk_data["ten_dimensions"]) == 10

    cn = client.get("/api/research/600519.SH")
    assert cn.status_code == 200
    cn_data = cn.json()
    assert cn_data["canonical_symbol"] == "600519.SH"
    assert cn_data["currency"] == "CNY"
    assert cn_data["market"] == "a_share"
    assert cn_data["market_timezone"] == "Asia/Shanghai"
    assert len(cn_data["evidences"]) >= 4 and len(cn_data["ten_dimensions"]) == 10


# ===========================================================================
# F15 — Legacy Cleanup & Import Hygiene (5 tests)
# ===========================================================================
def test_t1_f15_01_dormant_backend_app_removed(e2e_helpers):
    assert not (e2e_helpers.BACKEND_DIR / "app").exists()


def test_t1_f15_02_dead_engine_bridges_removed(e2e_helpers):
    assert not (e2e_helpers.BACKEND_DIR / "adapters" / "engine_bridges.py").exists()


def test_t1_f15_03_core_active_packages_import_cleanly():
    packages = [
        "main", "config", "database", "runtime_config",
        "data_gateway", "adapters", "scoring", "decision",
        "backtest", "research", "api", "models",
    ]
    for pkg in packages:
        mod = importlib.import_module(pkg)
        assert mod is not None


def test_t1_f15_04_adapters_init_exports_real_adapters():
    from adapters import AdaptersDetector, UziSkillAdapter, VibeResearchAdapter, VibeTradingAdapter

    for cls in (AdaptersDetector, UziSkillAdapter, VibeResearchAdapter, VibeTradingAdapter):
        assert "engine_bridges" not in cls.__module__
    assert UziSkillAdapter.__module__ == "adapters.uzi_skill_adapter"
    assert VibeResearchAdapter.__module__ == "adapters.vibe_research_adapter"
    assert VibeTradingAdapter.__module__ == "adapters.vibe_trading_adapter"


def test_t1_f15_05_zero_dangling_app_or_bridge_references(e2e_helpers):
    import_offenders = e2e_helpers.scan_backend_ast_imports(
        e2e_helpers.BACKEND_DIR,
        ("app", "adapters.engine_bridges", "engine_bridges"),
        include_unit_tests=True,
    )
    code_offenders = e2e_helpers.scan_production_ast_strings(
        e2e_helpers.BACKEND_DIR,
        re.compile(r"\bengine_bridges\b|app/db\.py"),
    )
    assert import_offenders == [], f"Dangling dormant AST imports found: {import_offenders}"
    assert code_offenders == [], f"Dangling dormant production code references found: {code_offenders}"


# ===========================================================================
# F16 — Packaging, `.env.example` & Active Papercut Sync (5 tests)
# ===========================================================================
def test_t1_f16_01_requirements_txt_declares_core_runtime_deps(e2e_helpers):
    req_text = (e2e_helpers.BACKEND_DIR / "requirements.txt").read_text(encoding="utf-8").lower()
    for dep in ("tzdata", "psycopg2-binary", "httpx"):
        assert re.search(rf"(?m)^\s*{re.escape(dep)}\b", req_text), f"Missing {dep} in requirements.txt"


def test_t1_f16_02_pyproject_toml_pytest_and_no_psycopg_v3(e2e_helpers):
    raw = (e2e_helpers.BACKEND_DIR / "pyproject.toml").read_text(encoding="utf-8")
    parsed = tomllib.loads(raw)
    pytest_opts = parsed.get("tool", {}).get("pytest", {}).get("ini_options", {})
    assert pytest_opts.get("testpaths") == ["tests"]
    assert pytest_opts.get("pythonpath") == ["."]
    raw_lower = raw.lower()
    assert "sqlalchemy" in raw_lower
    assert "psycopg2-binary" in raw_lower
    assert "psycopg[" not in raw
    assert "psycopg==" not in raw


def test_t1_f16_03_env_examples_declare_unified_vars(e2e_helpers):
    for env_path in (e2e_helpers.REPO_ROOT / ".env.example", e2e_helpers.BACKEND_DIR / ".env.example"):
        assert env_path.exists(), f"Missing {env_path}"
        content = env_path.read_text(encoding="utf-8")
        for key in ("DATABASE_URL", "REDIS_URL", "USE_REDIS"):
            assert re.search(rf"(?m)^\s*#?\s*{key}=", content), f"{key} missing in {env_path}"
        assert any(
            re.search(rf"(?m)^\s*#?\s*{k}=", content)
            for k in ("DEEPSEEK_API_KEY", "OPENAI_API_KEY", "LLM_API_KEY")
        )


def test_t1_f16_04_backtest_zero_pandas4warning_and_honest_benchmark(client, provider_harness):
    provider_harness.fail_all_live_providers(symbol="SPY", error=503)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        res = client.post(
            "/api/backtest/run",
            json={"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y", "initial_capital": 100000.0},
        )
    assert res.status_code == 200
    body = res.json()
    assert body["success"] is True
    assert body["benchmark"]["source"] == "BUY_AND_HOLD_SELF"
    assert body["benchmark"]["available"] is False

    pandas4_warnings = [
        w for w in caught
        if "pandas4" in w.category.__name__.lower() or "pandas4" in str(w.message).lower()
    ]
    assert pandas4_warnings == [], f"Unexpected Pandas4Warning(s): {[str(w.message) for w in pandas4_warnings]}"


def test_t1_f16_05_runtime_config_universe_and_benchmark_wired(client, isolated_db):
    from models.setting import AppSetting
    from runtime_config import CONFIG_ROW_KEY, load_runtime_config

    cfg, _ = load_runtime_config()
    cfg["default_universe"] = ["AAPL", "MSFT"]
    cfg["benchmark"] = "QQQ"

    db = isolated_db["SessionLocal"]()
    try:
        row = db.query(AppSetting).filter_by(key=CONFIG_ROW_KEY).first()
        if row is None:
            row = AppSetting(key=CONFIG_ROW_KEY, value_json=json.dumps(cfg))
            db.add(row)
        else:
            row.value_json = json.dumps(cfg)
        db.commit()
    finally:
        db.close()

    q_res = client.get("/api/market/quotes")
    assert q_res.status_code == 200
    returned_syms = [q["symbol"] for q in q_res.json()]
    assert returned_syms == ["AAPL", "MSFT"]

    bt_res = client.post(
        "/api/backtest/run",
        json={"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y"},
    )
    assert bt_res.status_code == 200
    assert bt_res.json()["benchmark"]["symbol"] == "QQQ"
    assert bt_res.json()["benchmark"]["available"] is True


# ===========================================================================
# F17 — Frontend Compatibility & API Contract Parity (5 tests)
# ===========================================================================
def test_t1_f17_01_quote_preserves_all_active_frontend_keys(client, e2e_helpers):
    res = client.get("/api/market/quote/NVDA")
    assert res.status_code == 200
    quote = res.json()
    active_keys = {
        "symbol", "name", "exchange", "currency", "price", "change", "change_percent",
        "open", "high", "low", "previous_close", "volume", "market_cap", "pe_ratio",
        "pb_ratio", "dividend_yield", "fifty_two_week_high", "fifty_two_week_low",
        "source", "quality_status", "updated_at",
    }
    additive_keys = {
        "canonical_symbol", "market", "market_timezone", "fallback_chain_tried",
        "cache_hit", "latency_ms",
    }
    assert active_keys.issubset(quote.keys())
    assert additive_keys.issubset(quote.keys())
    assert quote["quality_status"] in e2e_helpers.VALID_QUALITY_STATUSES


def test_t1_f17_02_bars_preserves_bare_ascending_array(client):
    res = client.get("/api/market/bars/NVDA?period=6mo&interval=1d")
    assert res.status_code == 200
    bars = res.json()
    assert isinstance(bars, list) and len(bars) >= 60
    date_re = re.compile(r"^\d{4}-\d{2}-\d{2}$")
    dates = []
    for bar in bars:
        assert set(bar.keys()) >= {"date", "open", "high", "low", "close", "volume"}
        assert date_re.match(bar["date"])
        assert all(math.isfinite(bar[k]) and bar[k] > 0 for k in ("open", "high", "low", "close"))
        assert math.isfinite(bar["volume"]) and bar["volume"] >= 0
        dates.append(bar["date"])
    assert dates == sorted(dates)


def test_t1_f17_03_scoring_preserves_flat_score_result_shape(client):
    res = client.get("/api/scoring/evaluate/NVDA")
    assert res.status_code == 200
    data = res.json()
    required_top = {
        "symbol", "name", "date", "price", "change_percent", "price_as_of",
        "investment_score", "timing_score", "risk_score", "composite_score",
        "breakdown", "provenance", "data_quality", "calculation_trace",
    }
    assert required_top.issubset(data.keys())
    for dim in ("investment", "timing", "risk"):
        assert isinstance(data["breakdown"][dim], dict) and len(data["breakdown"][dim]) >= 1
        assert all(isinstance(v, (int, float)) for v in data["breakdown"][dim].values())
        assert isinstance(data["provenance"][dim], dict)


def test_t1_f17_04_frontend_api_ts_preserves_19_exports_plus_fetch_research(e2e_helpers):
    # QuantPilot 2.0 (ADR-01): Vite 6 / React 19 SPA replaced retired 1.x api.ts with typed apiV2.ts.
    api_v2_path = e2e_helpers.REPO_ROOT / "frontend" / "src" / "lib" / "apiV2.ts"
    assert api_v2_path.is_file(), f"Missing QuantPilot 2.0 frontend API client: {api_v2_path}"
    api_ts = api_v2_path.read_text(encoding="utf-8")

    required_v2_exports = [
        "fetchTodayBrief",
        "searchLocal",
        "fetchMarketDiscovery",
        "fetchDataManagerOverview",
        "enqueueBackfill",
        "fetchJobs",
        "cancelJob",
        "fetchStrategyRegistry",
        "compareStrategies",
        "validateStrategySpec",
        "runStrategyBacktest",
        "fetchStrategyMortality",
        "fetchSecurityResearch",
        "fetchHypotheses",
        "createHypothesis",
        "saveHypothesisPostmortem",
        "fetchAiPrivacyStatus",
        "fetchPortfolioBooks",
        "fetchPortfolioBookDetail",
        "importManualCsv",
        "allocatePortfolio",
        "fetchPortfolioJournal",
        "updateJournalNote",
        "fetchPortfolioBackups",
        "createPortfolioBackup",
        "runRestoreDryRun",
        "evaluateFactorLab",
        "retireStrategyMortality",
        "draftStrategyFromNl",
        "runStrategyPlateau",
        "fetchA09Opportunities",
        "fetchVpsStatus",
        "admitVpsWorkload",
    ]
    for fn in required_v2_exports:
        assert re.search(rf"\bexport\s+(?:(?:async\s+)?function|const)\s+{fn}\b", api_ts), (
            f"Missing export {fn} in apiV2.ts"
        )
    for route_prefix in ("/api/v2/today/brief", "/api/v2/research/", "/api/v2/strategies/", "/api/v2/portfolio/"):
        assert route_prefix in api_ts, f"Missing route prefix {route_prefix} in apiV2.ts"


def test_t1_f17_05_frontend_honesty_labels_eod_and_measured_v2(e2e_helpers):
    def _strip_ts_comments(src: str) -> str:
        return re.sub(r"/\*[\s\S]*?\*/|(?<!:)//[^\n]*", "", src)

    # QuantPilot 2.0 (ADR-01 / ADR-09): Vite 6 pages & components own explicit data-honesty labels.
    pages_dir = e2e_helpers.REPO_ROOT / "frontend" / "src" / "pages"
    components_dir = e2e_helpers.REPO_ROOT / "frontend" / "src" / "components"

    research_code = _strip_ts_comments((pages_dir / "ResearchPage.tsx").read_text(encoding="utf-8"))
    settings_code = _strip_ts_comments((pages_dir / "SettingsPage.tsx").read_text(encoding="utf-8"))
    strategy_code = _strip_ts_comments((pages_dir / "StrategyPage.tsx").read_text(encoding="utf-8"))
    task_sheet_code = _strip_ts_comments((components_dir / "TaskAndDataSheet.tsx").read_text(encoding="utf-8"))

    eod_key_re = re.compile(r"""(?:['"]EOD['"]|\bEOD)\s*:""")
    assert eod_key_re.search(research_code), "ResearchPage.tsx must explicitly map EOD latency honesty label"
    assert eod_key_re.search(settings_code), "SettingsPage.tsx must explicitly map EOD latency honesty label"
    assert re.search(r"""(?:['"]DELAYED_15M['"]|\bDELAYED_15M)\s*:""", research_code), (
        "ResearchPage.tsx must explicitly map DELAYED_15M honesty label"
    )
    assert re.search(r"""['"]UNAVAILABLE['"]""", research_code), (
        "ResearchPage.tsx must explicitly handle UNAVAILABLE state without faking values"
    )
    assert re.search(r"""['"]INSUFFICIENT_WARMUP['"]""", research_code), (
        "ResearchPage.tsx must explicitly handle INSUFFICIENT_WARMUP state without faking 0/50"
    )
    assert re.search(r"""['"]STALE['"]""", settings_code), (
        "SettingsPage.tsx must explicitly classify STALE status"
    )
    assert re.search(r"""EXPLORATORY_SURVIVORSHIP_BIASED""", strategy_code), (
        "StrategyPage.tsx must explicitly surface EXPLORATORY_SURVIVORSHIP_BIASED survivorship honesty gate"
    )
    assert re.search(r"""['"]QUEUED_OFFLINE_WAITING_NETWORK['"]""", task_sheet_code), (
        "TaskAndDataSheet.tsx must explicitly surface QUEUED_OFFLINE_WAITING_NETWORK offline honesty state"
    )
