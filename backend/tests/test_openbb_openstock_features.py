"""Comprehensive offline tests for OpenBB institutional data sources and OpenStock-inspired features.

Covers:
1. ProviderResilienceController (in-flight coalescing, 429 cooldown circuit breaker, ApiKeyPool).
2. OpenBB institutional zero-key providers: CBOE CDN, Nasdaq Official API, SEC EDGAR XBRL,
   Federal Reserve H.15 Treasury Yield Curve & NY Fed SOFR, plus optional Finnhub key pool.
3. MarketDataGateway integration: fallback chains, SEC+Nasdaq fundamental supplements,
   /api/market/macro, /api/market/providers/catalog, /api/settings/health resilience telemetry.
4. Personalized Price & SMA-Crossing Alerts (/api/alerts) with strict anti-false-trigger crossing
   semantics and Webhook dispatch integration.
5. Multi-Group Named Watchlists (/api/workbench/watchlist/groups).
6. News Relevance (1..10) & Deterministic Sentiment Alignment scoring.
"""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient

import data_gateway.openbb_providers as openbb_mod
from data_gateway.cache import DualModeCache
from data_gateway.gateway import MarketDataGateway, gateway
from data_gateway.quality import QualityStatus
from data_gateway.resilience import ApiKeyPool, ProviderResilienceController
from data_gateway.symbols import resolve_symbol_identity
from database import SessionLocal, ensure_alert_tables, ensure_intelligence_tables
from intelligence.news_service import _summarize_feed_sentiment, score_news_item
from main import app
from models.alerts import PriceAlert
from models.setting import AppSetting
from services.price_alerts import (
    check_all_price_alerts,
    compute_sma,
    create_price_alert,
    delete_price_alert,
    has_crossed,
    side_of,
)


class _FakeResp:
    def __init__(self, status_code: int, json_data: Any = None, text: str = "") -> None:
        self.status_code = status_code
        self._json = json_data
        self.text = text

    def json(self) -> Any:
        return self._json


@pytest.fixture
def api_client() -> TestClient:
    return TestClient(app)


# =========================================================================
# 1. 4-Layer Provider Resilience Controller & Multi-Key Pool
# =========================================================================
def test_resilience_inflight_coalescing_deduplicates_concurrent_fetches():
    ctrl = ProviderResilienceController()
    exec_count = 0
    gate = threading.Event()
    lock = threading.Lock()

    def _slow_fetch() -> Dict[str, Any]:
        nonlocal exec_count
        with lock:
            exec_count += 1
        gate.wait(timeout=1.0)
        return {"symbol": "NVDA", "price": 142.5}

    with ThreadPoolExecutor(max_workers=5) as ex:
        futs = [ex.submit(ctrl.run_coalesced, "quote:NVDA:0", _slow_fetch) for _ in range(5)]
        time.sleep(0.05)
        gate.set()
        results = [f.result(timeout=5.0) for f in futs]

    assert exec_count == 1
    assert all(r[0]["price"] == 142.5 for r in results)
    assert sum(1 for _, coalesced in results if coalesced) == 4
    assert ctrl.snapshot()["coalesced_hits"] == 4


def test_resilience_inflight_coalescing_times_out_instead_of_returning_none():
    ctrl = ProviderResilienceController()
    started = threading.Event()
    release = threading.Event()

    def _slow_fetch() -> Dict[str, Any]:
        started.set()
        release.wait(timeout=2.0)
        return {"symbol": "NVDA", "price": 142.5}

    with ThreadPoolExecutor(max_workers=2) as ex:
        owner = ex.submit(ctrl.run_coalesced, "quote:NVDA:timeout", _slow_fetch)
        assert started.wait(timeout=1.0)
        follower = ex.submit(
            ctrl.run_coalesced,
            "quote:NVDA:timeout",
            lambda: {"symbol": "NVDA", "price": 1.0},
            wait_timeout=0.05,
        )
        with pytest.raises(TimeoutError, match="Coalesced call timed out"):
            follower.result(timeout=1.0)
        release.set()
        assert owner.result(timeout=2.0)[0]["price"] == 142.5


def test_resilience_circuit_breaker_on_429_and_consecutive_failures():
    ctrl = ProviderResilienceController(cooldown_seconds=30.0, rate_limit_cooldown_seconds=45.0, failure_threshold=3)
    assert ctrl.is_in_cooldown("cboe_cdn") is False

    # HTTP 429 triggers immediate cooldown
    ctrl.record_failure("cboe_cdn", "HTTP 429 Too Many Requests")
    assert ctrl.is_in_cooldown("cboe_cdn") is True
    assert ctrl.cooldown_remaining("cboe_cdn") > 0
    assert ctrl.snapshot()["providers"]["cboe_cdn"]["in_cooldown"] is True

    # General failures trigger cooldown only at threshold
    ctrl.record_failure("nasdaq_api", "timeout")
    ctrl.record_failure("nasdaq_api", "timeout")
    assert ctrl.is_in_cooldown("nasdaq_api") is False
    ctrl.record_failure("nasdaq_api", "timeout")
    assert ctrl.is_in_cooldown("nasdaq_api") is True

    ctrl.record_success("nasdaq_api")
    assert ctrl.is_in_cooldown("nasdaq_api") is False


def test_api_key_pool_round_robin_and_429_rotation():
    pool = ApiKeyPool(["k1", "k2", "k3"], cooldown_seconds=60.0)
    assert pool.has_keys() is True
    assert [pool.acquire(), pool.acquire(), pool.acquire()] == ["k1", "k2", "k3"]

    pool.mark_rate_limited("k1")
    next_keys = [pool.acquire(), pool.acquire()]
    assert "k1" not in next_keys
    assert set(next_keys) == {"k2", "k3"}
    assert pool.stats()["rotations"] == 1

    pool.mark_rate_limited("k2")
    pool.mark_rate_limited("k3")
    assert pool.acquire() is None


# =========================================================================
# 2. OpenBB Zero-Key Institutional Providers & Optional Finnhub Pool
# =========================================================================
def test_cboe_quote_and_bars_parsers(monkeypatch):
    def _fake_get(url, **kwargs):
        if "/quotes/_VIX.json" in url:
            return _FakeResp(
                200,
                {
                    "timestamp": "2026-11-24 16:00:00",
                    "data": {
                        "name": "CBOE Volatility Index",
                        "current_price": 16.42,
                        "prev_day_close": 15.80,
                        "open": 16.00,
                        "high": 17.10,
                        "low": 15.60,
                        "volume": 0,
                        "last_trade_time": "2026-11-24 15:59:00",
                    },
                },
            )
        if "/charts/historical/AAPL.json" in url:
            return _FakeResp(
                200,
                {
                    "data": [
                        {"date": "2026-11-20", "open": 225.0, "high": 228.5, "low": 224.2, "close": 227.8, "stock_volume": 41000000},
                        {"date": "2026-11-21", "open": 228.0, "high": 230.0, "low": 227.5, "close": 229.4, "stock_volume": 38500000},
                    ]
                },
            )
        return _FakeResp(404)

    monkeypatch.setattr(openbb_mod.requests, "get", _fake_get)
    vix_ident = resolve_symbol_identity("^VIX")
    q = openbb_mod.fetch_cboe_quote(vix_ident)
    assert q["source"] == "cboe_cdn"
    assert q["price"] == 16.42
    assert q["quality_status"] == QualityStatus.DELAYED

    aapl_ident = resolve_symbol_identity("AAPL")
    res = openbb_mod.fetch_cboe_bars(aapl_ident)
    assert res.source == "cboe_cdn"
    assert len(res.bars) == 2
    assert res.bars[-1]["close"] == 229.4
    assert res.bars[-1]["volume"] == 38500000.0


def test_nasdaq_quote_bars_fundamentals_and_earnings(monkeypatch):
    def _fake_get(url, params=None, **kwargs):
        if "/quote/NVDA/info" in url:
            return _FakeResp(
                200,
                {
                    "data": {
                        "companyName": "NVIDIA Corporation",
                        "exchange": "NASDAQ-GS",
                        "primaryData": {
                            "lastSalePrice": "$145.60",
                            "netChange": "+3.20",
                            "percentageChange": "+2.25%",
                            "volume": "48,120,000",
                        },
                    }
                },
            )
        if "/quote/NVDA/historical" in url:
            return _FakeResp(
                200,
                {
                    "data": {
                        "tradesTable": {
                            "rows": [
                                {"date": "11/21/2026", "open": "$143.00", "high": "$146.20", "low": "$142.10", "close": "$145.60", "volume": "48,120,000"},
                                {"date": "11/20/2026", "open": "$140.00", "high": "$143.00", "low": "$139.50", "close": "$142.40", "volume": "42,000,000"},
                            ]
                        }
                    }
                },
            )
        if "/quote/NVDA/summary" in url:
            return _FakeResp(
                200,
                {
                    "data": {
                        "summaryData": {
                            "Sector": {"value": "Technology"},
                            "Industry": {"value": "Semiconductors"},
                            "MarketCap": {"value": "3,500,000,000,000"},
                            "PERatio": {"value": "48.2"},
                            "ForwardPE1Yr": {"value": "36.5"},
                            "Yield": {"value": "0.03%"},
                        }
                    }
                },
            )
        if "/calendar/earnings" in url:
            return _FakeResp(
                200,
                {
                    "data": {
                        "rows": [
                            {"symbol": "NVDA", "name": "NVIDIA Corp", "epsForecast": "$0.84", "marketCap": "$3,500B", "time": "time-after-hours"}
                        ]
                    }
                },
            )
        return _FakeResp(404)

    monkeypatch.setattr(openbb_mod.requests, "get", _fake_get)
    ident = resolve_symbol_identity("NVDA")

    q = openbb_mod.fetch_nasdaq_quote(ident)
    assert q["price"] == 145.6
    assert q["previous_close"] == pytest.approx(142.4, abs=1e-3)
    assert q["source"] == "nasdaq_api"

    bars = openbb_mod.fetch_nasdaq_bars(ident)
    assert [b["date"] for b in bars.bars] == ["2026-11-20", "2026-11-21"]

    fund = openbb_mod.fetch_nasdaq_fundamentals(ident)
    assert fund["sector"] == "Technology"
    assert fund["pe_ttm"] == 48.2
    assert fund["dividend_yield"] == pytest.approx(0.0003, abs=1e-6)

    cal = openbb_mod.fetch_nasdaq_earnings_calendar()
    assert len(cal) == 1 and cal[0]["symbol"] == "NVDA" and cal[0]["eps_forecast"] == 0.84


def test_sec_edgar_companyfacts_parser_and_gateway_composite_supplement():
    sample_xbrl = {
        "entityName": "TEST SEMICONDUCTOR INC",
        "facts": {
            "us-gaap": {
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {
                        "USD": [
                            {"form": "10-K", "fp": "FY", "end": "2024-12-31", "filed": "2025-02-20", "val": 80_000_000_000},
                            {"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-20", "val": 100_000_000_000},
                        ]
                    }
                },
                "GrossProfit": {"units": {"USD": [{"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-20", "val": 70_000_000_000}]}},
                "OperatingIncomeLoss": {"units": {"USD": [{"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-20", "val": 50_000_000_000}]}},
                "NetIncomeLoss": {
                    "units": {
                        "USD": [
                            {"form": "10-K", "fp": "FY", "end": "2024-12-31", "filed": "2025-02-20", "val": 30_000_000_000},
                            {"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-20", "val": 42_000_000_000},
                        ]
                    }
                },
                "StockholdersEquity": {"units": {"USD": [{"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-20", "val": 100_000_000_000}]}},
                "AssetsCurrent": {"units": {"USD": [{"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-20", "val": 60_000_000_000}]}},
                "LiabilitiesCurrent": {"units": {"USD": [{"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-20", "val": 20_000_000_000}]}},
                "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": [{"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-20", "val": 45_000_000_000}]}},
                "PaymentsToAcquirePropertyPlantAndEquipment": {"units": {"USD": [{"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-20", "val": 5_000_000_000}]}},
            }
        },
    }
    parsed = openbb_mod.parse_sec_companyfacts(sample_xbrl)
    assert parsed["total_revenue"] == 100_000_000_000
    assert parsed["gross_margin"] == pytest.approx(0.70, abs=1e-4)
    assert parsed["operating_margin"] == pytest.approx(0.50, abs=1e-4)
    assert parsed["roe"] == pytest.approx(0.42, abs=1e-4)
    assert parsed["current_ratio"] == pytest.approx(3.0, abs=1e-4)
    assert parsed["free_cash_flow"] == 40_000_000_000.0
    assert parsed["revenue_growth_yoy"] == pytest.approx(0.25, abs=1e-4)
    assert parsed["earnings_growth_yoy"] == pytest.approx(0.40, abs=1e-4)

    # Wire into gateway: yfinance fails -> SEC EDGAR + Nasdaq compose complete snapshot!
    gw = MarketDataGateway(cache=DualModeCache(use_redis=False))
    gw._fetch_yfinance_info = lambda ident: (_ for _ in ()).throw(RuntimeError("yf down"))
    gw._fetch_tencent_valuation = lambda ident: (_ for _ in ()).throw(RuntimeError("tc down"))
    gw._fetch_sec_edgar_fundamentals = lambda ident: parsed
    gw._fetch_nasdaq_fundamentals = lambda ident: {
        "sector": "Technology",
        "industry": "Semiconductors",
        "market_cap": 1_500_000_000_000.0,
        "pe_ttm": 32.0,
        "forward_pe": 26.5,
        "dividend_yield": 0.0,  # real 0.0 preserved
    }
    snap = gw.get_fundamentals("ZZSEC", force_refresh=True)
    assert snap["provenance"]["source"] == "sec_edgar+nasdaq_api"
    assert snap["sector"] == "Technology"
    assert snap["gross_margin"] == pytest.approx(0.70, abs=1e-4)
    assert snap["fcf_to_revenue"] == pytest.approx(0.40, abs=1e-4)
    assert snap["dividend_yield"] == 0.0


def test_federal_reserve_h15_sofr_and_macro_endpoint(monkeypatch, api_client):
    sample_csv = (
        '"Series Description","Market yield on U.S. Treasury securities at 1-month constant maturity","Market yield on U.S. Treasury securities at 3-month constant maturity","Market yield on U.S. Treasury securities at 2-year constant maturity","Market yield on U.S. Treasury securities at 5-year constant maturity","Market yield on U.S. Treasury securities at 10-year constant maturity","Market yield on U.S. Treasury securities at 30-year constant maturity"\n'
        '"Unit:","Percent","Percent","Percent","Percent","Percent","Percent"\n'
        '"Time Period","1-month","3-month","2-year","5-year","10-year","30-year"\n'
        '2026-11-20,4.55,4.48,4.15,4.22,4.38,4.59\n'
        '2026-11-23,ND,ND,ND,ND,ND,ND\n'
        '2026-11-24,4.52,4.45,4.10,4.20,4.42,4.63\n'
    )
    parsed = openbb_mod.parse_fed_h15_csv(sample_csv)
    assert parsed["as_of_date"] == "2026-11-24"
    assert parsed["yields"]["10Y"] == 4.42
    assert parsed["yields"]["2Y"] == 4.10
    assert parsed["spread_10y_2y"] == pytest.approx(0.32, abs=1e-3)
    assert parsed["inverted"] is False

    monkeypatch.setattr(gateway, "_fetch_fed_treasury_yields", lambda: parsed)
    monkeypatch.setattr(
        gateway,
        "_fetch_nyfed_sofr",
        lambda: {"rate": 4.58, "change_bps": -2.0, "effective_date": "2026-11-24", "volume_billions": 2150.0, "source": "nyfed_sofr"},
    )
    gateway.cache.invalidate_prefix("macro:")

    resp = api_client.get("/api/market/macro?refresh=true")
    assert resp.status_code == 200
    body = resp.json()
    assert body["available"] is True
    assert body["quality_status"] == QualityStatus.EOD
    assert body["spread_10y_2y"] == pytest.approx(0.32, abs=1e-3)
    assert body["sofr"]["rate"] == 4.58
    assert body["curve_signal"] == "NORMAL"

    cat_resp = api_client.get("/api/market/providers/catalog")
    assert cat_resp.status_code == 200
    cat = cat_resp.json()
    ids = {p["id"] for p in cat["providers"]}
    assert {"cboe_cdn", "nasdaq_api", "sec_edgar", "federal_reserve", "finnhub"}.issubset(ids)
    assert "resilience" in cat
    assert cat["authorization_notice_zh"]
    by_id = {p["id"]: p for p in cat["providers"]}
    assert by_id["yahoo_v8"]["authorization_status"] == "PROHIBITED"
    assert by_id["yahoo_v8"]["public_display_allowed"] is False
    assert by_id["sec_edgar"]["authorization_status"] == "NOT_VERIFIED"
    assert by_id["sec_edgar"]["public_display_allowed"] is False
    assert by_id["tencent_rt"]["authorization_status"] == "NOT_VERIFIED"
    assert by_id["tencent_rt"]["public_display_allowed"] is False
    assert by_id["yahoo_v8"]["runtime_status_semantics"] == "last_observed_connectivity"
    assert all("公开展示已授权" not in p["description"] for p in cat["providers"])


def test_finnhub_key_rotation_on_429(monkeypatch):
    pool = ApiKeyPool(["fh-key-1", "fh-key-2"], cooldown_seconds=60.0)
    monkeypatch.setattr(openbb_mod, "get_finnhub_pool", lambda: pool)
    seen_tokens = []

    def _fake_get(url, params=None, **kwargs):
        tok = (params or {}).get("token")
        seen_tokens.append(tok)
        if tok == "fh-key-1":
            return _FakeResp(429)
        return _FakeResp(200, {"c": 192.5, "pc": 190.0, "o": 191.0, "h": 193.0, "l": 190.5, "d": 2.5, "dp": 1.32, "t": int(time.time())})

    monkeypatch.setattr(openbb_mod.requests, "get", _fake_get)
    q = openbb_mod.fetch_finnhub_quote(resolve_symbol_identity("MSFT"))
    assert seen_tokens == ["fh-key-1", "fh-key-2"]
    assert q["price"] == 192.5
    assert q["source"] == "finnhub"
    assert pool.stats()["rotations"] == 1


# =========================================================================
# 3. Personalized Price & SMA-Crossing Alerts (/api/alerts)
# =========================================================================
def test_sma_and_strict_crossing_math():
    assert compute_sma([10, 20, 30, 40], 4) == 25.0
    assert compute_sma([10, 20], 5) is None
    assert side_of(100.0, 95.0) == "ABOVE"
    assert side_of(94.9, 95.0) == "BELOW"

    # Never triggers on first observation (None baseline) or staying on same side
    assert has_crossed(None, "ABOVE", "ABOVE") is False
    assert has_crossed("ABOVE", "ABOVE", "ABOVE") is False
    assert has_crossed("BELOW", "BELOW", "BELOW") is False
    # True crossings
    assert has_crossed("BELOW", "ABOVE", "ABOVE") is True
    assert has_crossed("ABOVE", "BELOW", "BELOW") is True
    assert has_crossed("BELOW", "ABOVE", "BELOW") is False


def test_price_and_sma_alerts_lifecycle_and_webhook(monkeypatch, api_client):
    ensure_alert_tables()
    created_ids = []
    webhook_calls = []

    monkeypatch.setattr(
        "trend.monitor.dispatch_webhook_message",
        lambda **kw: webhook_calls.append(kw) or {"ok": True, "provider": "feishu"},
    )

    # Mock initial price 100.0 and 20-day bars averaging 105.0 (so price starts BELOW MA20)
    price_state = {"price": 100.0}
    bars_below = [{"date": f"2026-10-{i+1:02d}", "open": 105.0, "high": 106.0, "low": 104.0, "close": 105.0, "volume": 1000.0} for i in range(25)]

    monkeypatch.setattr(
        gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "price": price_state["price"],
            "quality_status": QualityStatus.REALTIME,
            "source": "mock",
        },
    )
    monkeypatch.setattr(gateway, "get_historical_bars", lambda sym, **kw: bars_below)

    try:
        # 1) Create PRICE alert ABOVE 110 & SMA20 crossing ABOVE
        r1 = api_client.post(
            "/api/alerts",
            json={"symbol": "NVDA", "target_type": "PRICE", "condition": "ABOVE", "target_price": 110.0, "note": "突破阻力位"},
        )
        assert r1.status_code == 200
        a1 = r1.json()["alert"]
        created_ids.append(a1["id"])
        assert a1["last_side"] == "BELOW"
        assert a1["already_met"] is False

        r2 = api_client.post(
            "/api/alerts",
            json={"symbol": "NVDA", "target_type": "SMA", "condition": "ABOVE", "sma_period": 20, "note": "站上 20 日线"},
        )
        assert r2.status_code == 200
        a2 = r2.json()["alert"]
        created_ids.append(a2["id"])
        assert a2["last_side"] == "BELOW"

        # 2) Check at 102.0 -> neither triggers
        price_state["price"] = 102.0
        chk1 = api_client.post("/api/alerts/check?symbol=NVDA")
        assert chk1.status_code == 200
        assert chk1.json()["triggered_count"] == 0

        # 3) Price moves to 106.5 -> crosses ABOVE MA20 (105.0), but still below 110.0
        price_state["price"] = 106.5
        chk2 = api_client.post("/api/alerts/check?symbol=NVDA")
        assert chk2.status_code == 200
        assert chk2.json()["triggered_count"] == 1
        assert chk2.json()["triggered"][0]["id"] == a2["id"]
        assert len(webhook_calls) == 1
        assert webhook_calls[0]["change_type"] == "SMA20_CROSS_ABOVE"

        # 4) Price moves to 112.0 -> PRICE alert triggers; SMA alert already triggered so does not re-fire
        price_state["price"] = 112.0
        chk3 = api_client.post("/api/alerts/check?symbol=NVDA")
        assert chk3.status_code == 200
        assert chk3.json()["triggered_count"] == 1
        assert chk3.json()["triggered"][0]["id"] == a1["id"]
        assert len(webhook_calls) == 2

        # 5) Re-arm alert via PATCH reset_trigger
        patch_res = api_client.patch(f"/api/alerts/{a1['id']}", json={"reset_trigger": True})
        assert patch_res.status_code == 200
        assert patch_res.json()["alert"]["active"] is True
        assert patch_res.json()["alert"]["triggered"] is False
    finally:
        for aid in created_ids:
            delete_price_alert(aid)


# =========================================================================
# 4. Multi-Group Named Watchlists (/api/workbench/watchlist/groups)
# =========================================================================
def test_named_watchlist_groups_crud(api_client):
    ensure_intelligence_tables()
    db = SessionLocal()
    prev_row = db.query(AppSetting).filter_by(key="personal_watchlist_groups").first()
    prev_val = prev_row.value_json if prev_row else None
    db.close()

    try:
        res_list = api_client.get("/api/workbench/watchlist/groups")
        assert res_list.status_code == 200
        assert len(res_list.json()["groups"]) >= 1

        res_create = api_client.post(
            "/api/workbench/watchlist/groups",
            json={"name": "测试算力池", "description": "单元测试分组", "symbols": ["nvda", "700.hk"]},
        )
        assert res_create.status_code == 200
        grp = res_create.json()["group"]
        assert grp["symbols"] == ["NVDA", "0700.HK"]
        gid = grp["id"]

        # Duplicate name rejected
        dup = api_client.post("/api/workbench/watchlist/groups", json={"name": "测试算力池"})
        assert dup.status_code == 400

        # Add & remove symbol
        add_r = api_client.post(f"/api/workbench/watchlist/groups/{gid}/items", json={"symbol": "msft"})
        assert add_r.status_code == 200
        assert "MSFT" in add_r.json()["group"]["symbols"]

        rem_r = api_client.delete(f"/api/workbench/watchlist/groups/{gid}/items/0700.HK")
        assert rem_r.status_code == 200
        assert "0700.HK" not in rem_r.json()["group"]["symbols"]

        # Delete group
        del_r = api_client.delete(f"/api/workbench/watchlist/groups/{gid}")
        assert del_r.status_code == 200
        assert del_r.json()["status"] == "DELETED"
    finally:
        db = SessionLocal()
        try:
            row = db.query(AppSetting).filter_by(key="personal_watchlist_groups").first()
            if prev_val is None and row is not None:
                db.delete(row)
            elif prev_val is not None and row is not None:
                row.value_json = prev_val
            db.commit()
        finally:
            db.close()


# =========================================================================
# 5. Deterministic News Relevance & Sentiment Alignment Scoring
# =========================================================================
def test_news_relevance_and_sentiment_alignment_scoring():
    now = datetime.now(timezone.utc)
    bull_item = {
        "title": "NVDA beats Q4 earnings estimates and raises guidance on strong AI demand",
        "summary": "Record revenue growth and buyback announced.",
        "category": "财报业绩",
        "symbols": ["NVDA"],
        "published_at": now - timedelta(hours=1),
    }
    bear_item = {
        "title": "监管调查升级，某芯片巨头面临反垄断处罚与业绩下调风险",
        "summary": "股价承压大跌。",
        "category": "风险监管",
        "symbols": ["AAPL"],
        "published_at": now - timedelta(hours=2),
    }
    neutral_item = {
        "title": "Market wraps quiet Tuesday session ahead of holiday",
        "summary": "",
        "category": "市场动态",
        "symbols": [],
        "published_at": now - timedelta(days=2),
    }

    s_bull = score_news_item(bull_item, {"NVDA"}, {"NVDA"}, target_symbol="NVDA")
    assert s_bull["sentiment"] == "BULLISH"
    assert s_bull["sentiment_label_zh"] == "偏多催化"
    assert s_bull["relevance_score"] >= 9

    s_bear = score_news_item(bear_item, {"AAPL"}, set())
    assert s_bear["sentiment"] == "BEARISH"
    assert s_bear["sentiment_label_zh"] == "偏空风险"
    assert s_bear["relevance_score"] >= 7

    s_neut = score_news_item(neutral_item, {"NVDA"}, set())
    assert s_neut["sentiment"] == "NEUTRAL"
    assert s_neut["relevance_score"] <= 4

    summary = _summarize_feed_sentiment([s_bull, s_bull, s_bull, s_neut])
    assert summary["alignment"] == "BULLISH"
    assert summary["bullish_count"] == 3
    assert summary["scoring_method"] == "deterministic_rules"
