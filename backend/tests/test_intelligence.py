"""Unit & API tests for Workbench Pulse, Personal Multi-Market Watchlist, News Feed & Event Impact Analysis."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

import intelligence.news_service as news_svc
import intelligence.event_analyzer as event_svc
from data_gateway.gateway import gateway
from data_gateway.quality import QualityStatus
from database import SessionLocal, ensure_intelligence_tables
from intelligence.workbench_service import WATCHLIST_ROW_KEY, get_market_sessions
from main import app
from models.intelligence import EventAnalysisCache, MarketNewsItem
from models.setting import AppSetting

client = TestClient(app)


@pytest.fixture(autouse=True)
def _clean_intelligence_state():
    ensure_intelligence_tables()
    gateway.cache.invalidate_prefix("workbench_pulse:")
    gateway.cache.invalidate_prefix("market_news:")
    db = SessionLocal()
    try:
        db.query(AppSetting).filter_by(key=WATCHLIST_ROW_KEY).delete()
        db.query(AppSetting).filter_by(key="llm_runtime_config").delete()
        db.query(MarketNewsItem).delete()
        db.query(EventAnalysisCache).delete()
        db.commit()
    finally:
        db.close()
    yield
    gateway.cache.invalidate_prefix("workbench_pulse:")
    gateway.cache.invalidate_prefix("market_news:")
    db = SessionLocal()
    try:
        db.query(AppSetting).filter_by(key=WATCHLIST_ROW_KEY).delete()
        db.query(AppSetting).filter_by(key="llm_runtime_config").delete()
        db.query(MarketNewsItem).delete()
        db.query(EventAnalysisCache).delete()
        db.commit()
    finally:
        db.close()


def test_market_sessions_zoneinfo_accuracy():
    # Wednesday 2026-07-08 14:30 UTC -> NY 10:30 (OPEN), HK 22:30 (CLOSED), SH 22:30 (CLOSED)
    dt = datetime(2026, 7, 8, 14, 30, tzinfo=timezone.utc)
    sessions = {s["market"]: s for s in get_market_sessions(dt)}
    assert sessions["us_equity"]["status"] == "OPEN"
    assert sessions["hk_equity"]["status"] == "CLOSED"
    assert sessions["a_share"]["status"] == "CLOSED"

    # Wednesday 2026-07-08 02:00 UTC -> SH 10:00 (OPEN), HK 10:00 (OPEN), NY 22:00 Tue (CLOSED)
    dt_asia = datetime(2026, 7, 8, 2, 0, tzinfo=timezone.utc)
    sessions_asia = {s["market"]: s for s in get_market_sessions(dt_asia)}
    assert sessions_asia["hk_equity"]["status"] == "OPEN"
    assert sessions_asia["a_share"]["status"] == "OPEN"
    assert sessions_asia["us_equity"]["status"] == "CLOSED"

    # Saturday -> all CLOSED
    dt_sat = datetime(2026, 7, 11, 14, 0, tzinfo=timezone.utc)
    assert all(s["status"] == "CLOSED" for s in get_market_sessions(dt_sat))


def test_personal_watchlist_crud_and_validation():
    # 首次读取没有个人自选：系统核心池不再自动播种成「我的自选」
    cleared = client.put("/api/workbench/watchlist", json={"items": []})
    assert cleared.status_code == 200
    res = client.get("/api/workbench/watchlist")
    assert res.status_code == 200
    assert res.json()["items"] == []

    # 用户显式添加 US + HK + A-Share 后才存在
    assert client.post("/api/workbench/watchlist/items", json={"symbol": "NVDA"}).status_code == 200
    assert client.post("/api/workbench/watchlist/items", json={"symbol": "0700.HK"}).status_code == 200
    assert client.post("/api/workbench/watchlist/items", json={"symbol": "600519.SH"}).status_code == 200
    syms = [it["canonical_symbol"] for it in client.get("/api/workbench/watchlist").json()["items"]]
    assert "NVDA" in syms and "0700.HK" in syms and "600519.SH" in syms

    # Add HK ticker via shorthand 3690.HK and A-share bare 6-digit 000858
    r_hk = client.post("/api/workbench/watchlist/items", json={"symbol": "3690.hk", "note": "美团跟踪"})
    assert r_hk.status_code == 200
    assert r_hk.json()["status"] == "ADDED"
    assert r_hk.json()["item"]["canonical_symbol"] == "3690.HK"
    assert r_hk.json()["item"]["currency"] == "HKD"

    r_cn = client.post("/api/workbench/watchlist/items", json={"symbol": "000858"})
    assert r_cn.status_code == 200
    assert r_cn.json()["item"]["canonical_symbol"] == "000858.SZ"
    assert r_cn.json()["item"]["currency"] == "CNY"

    # Invalid symbol rejected with 400
    r_bad = client.post("/api/workbench/watchlist/items", json={"symbol": "BAD$$$"})
    assert r_bad.status_code == 400
    assert r_bad.json()["detail"]["code"] == "INVALID_SYMBOL"

    # Remove 3690.HK
    r_del = client.delete("/api/workbench/watchlist/items/3690.HK")
    assert r_del.status_code == 200
    assert r_del.json()["status"] == "REMOVED"
    after_syms = [it["canonical_symbol"] for it in client.get("/api/workbench/watchlist").json()["items"]]
    assert "3690.HK" not in after_syms
    assert "000858.SZ" in after_syms


def test_workbench_pulse_cross_market_and_vix_honesty(monkeypatch):
    def fake_get_quote(symbol: str, force_refresh: bool = False):
        if symbol == "^VIX":
            return {
                "symbol": "^VIX",
                "canonical_symbol": "^VIX",
                "price": 0.0,
                "change_percent": 0.0,
                "currency": "USD",
                "quality_status": QualityStatus.UNAVAILABLE,
                "source": "none",
                "updated_at": None,
            }
        prices = {
            "SPY": (580.0, 0.85, "USD"),
            "QQQ": (500.0, 1.20, "USD"),
            "DIA": (430.0, 0.30, "USD"),
            "2800.HK": (21.5, -1.10, "HKD"),
            "3033.HK": (4.62, 2.35, "HKD"),
            "000300.SH": (3950.0, 0.72, "CNY"),
            "399006.SZ": (2180.0, 1.90, "CNY"),
            "^TNX": (4.32, 0.45, "USD"),
            "GLD": (245.5, 0.60, "USD"),
            "NVDA": (142.0, 4.80, "USD"),
        }
        p, chg, ccy = prices.get(symbol, (100.0, 0.5, "USD"))
        return {
            "symbol": symbol,
            "canonical_symbol": symbol,
            "name": f"{symbol} Name",
            "price": p,
            "change": round(p * chg / 100.0, 2),
            "change_percent": chg,
            "currency": ccy,
            "quality_status": QualityStatus.DELAYED,
            "source": "mock_gateway",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

    monkeypatch.setattr(gateway, "get_quote", fake_get_quote)
    res = client.get("/api/workbench/pulse?refresh=true")
    assert res.status_code == 200
    data = res.json()

    # VIX honesty preserved: 0.0 + UNAVAILABLE -> vix_available=False, vix_level=None, market_regime=None
    assert data["vix_available"] is False
    assert data["vix_level"] is None
    assert data["market_regime"] is None

    # All 4 regions present
    assert set(data["markets"].keys()) == {"us", "hk", "cn", "macro"}
    assert len(data["sessions"]) == 3

    # NVDA (+4.8%) detected in movers radar
    assert any(m["symbol"] == "NVDA" and m["direction"] == "UP" for m in data["movers"])


def test_news_feed_yfinance_v1_rss_stale_and_unavailable(monkeypatch):
    # Test yfinance 1.x nested content normalizer + RSS XML parser + DB STALE fallback
    from datetime import timedelta
    from email.utils import format_datetime

    now_utc = datetime.now(timezone.utc)
    yf_pub_iso = (now_utc - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%SZ")
    rss_pub_rfc = format_datetime(now_utc - timedelta(hours=3), usegmt=True)

    sample_yf_nested = {
        "id": "abc-1",
        "content": {
            "title": "NVIDIA beats earnings estimates on strong AI GPU revenue",
            "summary": "Quarterly revenue rose sharply driven by data center demand.",
            "pubDate": yf_pub_iso,
            "provider": {"displayName": "Reuters"},
            "canonicalUrl": {"url": "https://example.com/nvda-earnings"},
            "relatedTickers": ["NVDA", "AMD"],
        },
    }
    sample_rss = f"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel>
      <item>
        <title>Fed signals steady rates as Treasury yields ease</title>
        <link>https://example.com/fed-rates</link>
        <description>Macro policy update on FOMC rate path.</description>
        <pubDate>{rss_pub_rfc}</pubDate>
        <source>Bloomberg</source>
      </item>
    </channel></rss>""".encode("utf-8")

    monkeypatch.setattr(
        news_svc,
        "_fetch_yfinance_news_for_symbol",
        lambda ident, limit=8: (
            [news_svc._normalize_yfinance_news_item(sample_yf_nested, ident["canonical"], ident["market"])]
            if ident["canonical"] == "NVDA"
            else []
        ),
    )
    monkeypatch.setattr(
        news_svc,
        "_fetch_yahoo_rss_news",
        lambda syms, known: news_svc._parse_rss_xml(sample_rss, "Yahoo RSS", "macro", known_symbols=known),
    )
    monkeypatch.setattr(news_svc, "_fetch_cn_hk_rss_news", lambda known: [])

    res = client.get("/api/intelligence/news?scope=all&refresh=true")
    assert res.status_code == 200
    body = res.json()
    assert body["quality_status"] == QualityStatus.DELAYED
    assert body["count"] >= 2
    nvda_item = next(it for it in body["items"] if "NVIDIA" in it["title"])
    assert nvda_item["category"] == "财报业绩"
    assert nvda_item["in_watchlist"] is True
    assert "NVDA" in nvda_item["affected_symbols"]

    # Now fail ALL live providers -> should gracefully serve persisted DB news as STALE
    gateway.cache.invalidate_prefix("market_news:")
    monkeypatch.setattr(news_svc, "_fetch_yfinance_news_for_symbol", lambda ident, limit=8: (_ for _ in ()).throw(RuntimeError("down")))
    monkeypatch.setattr(news_svc, "_fetch_yahoo_rss_news", lambda syms, known: (_ for _ in ()).throw(RuntimeError("down")))
    monkeypatch.setattr(news_svc, "_fetch_cn_hk_rss_news", lambda known: (_ for _ in ()).throw(RuntimeError("down")))

    res_stale = client.get("/api/intelligence/news?scope=all&refresh=true")
    assert res_stale.status_code == 200
    stale_body = res_stale.json()
    assert stale_body["quality_status"] == QualityStatus.STALE
    assert stale_body["count"] >= 2
    assert len(stale_body["source_errors"]) >= 2

    # Clear DB + total failure -> UNAVAILABLE with empty list (zero fabrication!)
    db = SessionLocal()
    try:
        db.query(MarketNewsItem).delete()
        db.commit()
    finally:
        db.close()
    gateway.cache.invalidate_prefix("market_news:")
    res_unavail = client.get("/api/intelligence/news?scope=all&refresh=true")
    assert res_unavail.status_code == 200
    assert res_unavail.json()["quality_status"] == QualityStatus.UNAVAILABLE
    assert res_unavail.json()["items"] == []


def test_event_impact_analysis_deterministic_and_llm_secret_isolation(monkeypatch):
    monkeypatch.setattr(
        gateway,
        "get_quote",
        lambda sym, force_refresh=False: {
            "symbol": sym,
            "canonical_symbol": sym,
            "name": f"{sym} Corp",
            "price": 140.0,
            "change_percent": 2.4,
            "currency": "USD",
            "quality_status": QualityStatus.DELAYED,
            "source": "mock",
            "updated_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    monkeypatch.setattr(
        gateway,
        "get_market_overview",
        lambda: {
            "indices": {},
            "vix_available": True,
            "vix_level": 17.5,
            "market_regime": "NORMAL",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        },
    )
    monkeypatch.setattr(
        event_svc.ScoreFusionEngine,
        "evaluate_symbol",
        classmethod(
            lambda cls, sym, save_to_db=False: {
                "composite_score": 78.5,
                "risk_score": 32.0,
                "data_quality": {"score_status": "READY"},
                "fundamentals_summary": {"next_earnings_days": 14},
            }
        ),
    )

    # 1. No API key configured -> deterministic_event_brief, ai_interpretation=None
    monkeypatch.setattr(
        event_svc,
        "resolve_llm_config",
        lambda: {"configured": False, "api_key": "", "provider": None, "model": None, "base_url": ""},
    )
    res_det = client.post(
        "/api/intelligence/analyze-event",
        json={
            "title": "NVDA announces next-gen AI accelerator",
            "summary": "Cloud hyperscalers expand GPU cluster orders.",
            "source": "Reuters",
            "category": "行业催化",
            "symbols": ["NVDA"],
        },
    )
    assert res_det.status_code == 200
    det = res_det.json()
    assert det["generation_mode"] == "deterministic_event_brief"
    assert det["ai_interpretation"] is None
    assert det["llm_status"] == "not_configured"
    assert len(det["evidences"]) >= 2
    assert det["affected_assets"][0]["symbol"] == "NVDA"
    assert det["affected_assets"][0]["composite_score"] == 78.5

    # 2. LLM configured + upstream error containing raw secret -> sanitized, zero key leak!
    secret_key = "sk-super-secret-event-key-99887766"
    monkeypatch.setattr(
        event_svc,
        "resolve_llm_config",
        lambda: {
            "configured": True,
            "api_key": secret_key,
            "provider": "deepseek",
            "active_provider": "deepseek",
            "model": "deepseek-chat",
            "active_model": "deepseek-chat",
            "base_url": "https://api.deepseek.com/v1",
            "timeout_seconds": 10.0,
        },
    )
    monkeypatch.setattr(
        event_svc.httpx,
        "post",
        lambda *a, **kw: (_ for _ in ()).throw(RuntimeError(f"Auth failed with Bearer {secret_key}")),
    )
    res_err = client.post(
        "/api/intelligence/analyze-event",
        json={
            "title": "NVDA announces next-gen AI accelerator",
            "symbols": ["NVDA"],
            "refresh": True,
        },
    )
    assert res_err.status_code == 200
    err_body = res_err.json()
    assert err_body["generation_mode"] == "deterministic_event_brief"
    assert err_body["llm_status"] == "error_fallback"
    assert err_body["ai_interpretation"] is None
    assert secret_key not in json.dumps(err_body)
