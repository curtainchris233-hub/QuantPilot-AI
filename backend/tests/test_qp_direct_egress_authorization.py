"""QP-038 follow-up: direct data egress must use the shared authorization policy."""

from __future__ import annotations

import time

import pytest

import intelligence.news_service as news_service
import orderflow.sources as orderflow_sources
import services.macro_calendar as macro_calendar
import services.market_regime as market_regime
import services.market_temperature as market_temperature
import services.options_wall as options_wall
from data_gateway.access_policy import AccessDecision, SourceAccessDenied
from data_gateway.gateway import gateway
from data_gateway.source_guard import (
    evaluate_provider_access,
    provider_authorization_summary,
)


def _denied(
    provider: str,
    *,
    status: str,
    source_id: str = "legacy_public_feeds",
) -> AccessDecision:
    return AccessDecision(
        False,
        "PRODUCTION_NETWORK_NOT_AUTHORIZED",
        "测试：生产或公共访问未获授权。",
        source_id,
        "test",
        "production_network",
        "production",
        data_authorization=status,
    )


def test_new_direct_egress_providers_are_registered_and_fail_closed():
    yahoo = provider_authorization_summary("yahoo_rss")
    forexfactory = provider_authorization_summary("forexfactory")
    google = provider_authorization_summary("google_news_rss")
    binance = provider_authorization_summary("binance")

    assert yahoo["authorization_status"] == "PROHIBITED"
    assert yahoo["public_display_allowed"] is False
    assert yahoo["research_network_allowed"] is False
    assert forexfactory["authorization_status"] == "NOT_VERIFIED"
    assert forexfactory["public_display_allowed"] is False
    assert google["authorization_status"] == "NOT_VERIFIED"
    assert google["public_display_allowed"] is False
    assert binance["authorization_status"] == "NOT_VERIFIED"
    assert binance["public_display_allowed"] is False

    for provider, market in (
        ("forexfactory", "MACRO"),
        ("google_news_rss", "MACRO"),
        ("binance_public", "CRYPTO"),
    ):
        production = evaluate_provider_access(
            provider,
            market=market,
            capability_kind="bars",
            environment="production",
        )
        research = evaluate_provider_access(
            provider,
            market=market,
            capability_kind="bars",
            environment="research",
        )
        assert production.allowed is False
        assert research.allowed is True


def test_options_wall_checks_authorization_before_cache_and_network(monkeypatch):
    options_wall.clear_options_cache()
    with options_wall._OPTIONS_LOCK:
        options_wall._OPTIONS_CACHE["NVDA"] = (
            time.monotonic(),
            {
                "symbol": "NVDA",
                "available": True,
                "sentiment": "BULLISH",
                "old_cache_sentinel": True,
            },
        )
    monkeypatch.setattr(
        options_wall,
        "_options_access_decision",
        lambda: _denied(
            "yahoo_v8",
            status="PROHIBITED",
            source_id="global_stock_data",
        ),
    )
    result = options_wall.get_options_wall("NVDA")

    assert result["available"] is False
    assert result["cache_hit"] is False
    assert result["authorization_status"] == "PROHIBITED"
    assert result["request_allowed"] is False
    assert "未获授权" in result["reason_zh"]
    assert "old_cache_sentinel" not in result

    with pytest.raises(SourceAccessDenied):
        options_wall._fetch_live_yfinance_chain("NVDA")


def test_market_regime_blocks_yahoo_and_never_returns_stale_cache(monkeypatch):
    market_regime.clear_regime_cache()
    with market_regime._REGIME_CACHE_LOCK:
        market_regime._REGIME_CACHE["vix_regime:auto"] = (
            time.monotonic(),
            3600.0,
            {"available": True, "old_cache_sentinel": True},
        )

    def _deny(provider: str) -> AccessDecision:
        status = "PROHIBITED" if provider == market_regime._YAHOO_PROVIDER else "NOT_VERIFIED"
        return _denied(
            provider,
            status=status,
            source_id="global_stock_data" if provider == market_regime._YAHOO_PROVIDER else "legacy_public_feeds",
        )

    monkeypatch.setattr(market_regime, "_access_decision", _deny)
    monkeypatch.setattr(
        market_regime.requests,
        "get",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("network fetch must not run")),
    )

    vix = market_regime.get_vix_regime_snapshot()
    liquidity = market_regime.get_cross_market_liquidity()

    assert vix["available"] is False
    assert vix["cache_hit"] is False
    assert vix["public_display_allowed"] is False
    assert "old_cache_sentinel" not in vix
    assert liquidity["available"] is False
    assert liquidity["cache_hit"] is False
    assert liquidity["public_display_allowed"] is False

    with pytest.raises(SourceAccessDenied):
        market_regime._fetch_yahoo_chart_closes("^VIX")
    with pytest.raises(SourceAccessDenied):
        market_regime._fetch_cboe_vix_fallback()


def test_market_temperature_blocks_yahoo_before_returning_cache(monkeypatch):
    market_temperature.clear_market_temperature_cache()
    market_temperature._TEMP_CACHE = (
        time.monotonic(),
        3600.0,
        {"available": True, "old_cache_sentinel": True},
        "old-policy-signature",
    )
    monkeypatch.setattr(
        market_temperature,
        "_temperature_access_decision",
        lambda: _denied(
            "yahoo_v8",
            status="PROHIBITED",
            source_id="global_stock_data",
        ),
    )

    result = market_temperature.get_market_temperature_snapshot()

    assert result["available"] is False
    assert result["cache_hit"] is False
    assert result["public_display_allowed"] is False
    assert result["authorization_status"] == "PROHIBITED"
    assert "old_cache_sentinel" not in result


def test_macro_calendar_checks_authorization_before_cache_and_network(monkeypatch):
    macro_calendar.clear_macro_calendar_cache()
    macro_calendar._CAL_CACHE = (
        time.monotonic(),
        3600.0,
        [{"event_code": "CPI", "old_cache_sentinel": True}],
        False,
        "old-policy-signature",
    )
    monkeypatch.setattr(
        macro_calendar,
        "_macro_access_decision",
        lambda: _denied("forexfactory_calendar", status="NOT_VERIFIED"),
    )
    monkeypatch.setattr(
        macro_calendar.requests,
        "get",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("network fetch must not run")),
    )

    result = macro_calendar.get_macro_calendar_snapshot()

    assert result["available"] is False
    assert result["cache_hit"] is False
    assert result["public_display_allowed"] is False
    assert result["authorization_status"] == "NOT_VERIFIED"
    assert result["events"] == []
    assert "old_cache_sentinel" not in str(result)

    with pytest.raises(SourceAccessDenied):
        macro_calendar._fetch_forexfactory_raw()


def test_binance_true_orderflow_checks_authorization_before_cache(monkeypatch):
    orderflow_sources._BINANCE_TRUE_CACHE.clear()
    with orderflow_sources._CACHE_LOCK:
        orderflow_sources._BINANCE_TRUE_CACHE["BTCUSDT:1d:160"] = (
            time.monotonic(),
            [{"old_cache_sentinel": True}],
        )
    monkeypatch.setattr(
        orderflow_sources,
        "_binance_access_decision",
        lambda: _denied("binance_public", status="NOT_VERIFIED"),
    )
    monkeypatch.setattr(
        orderflow_sources.requests,
        "get",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("network fetch must not run")),
    )

    with pytest.raises(SourceAccessDenied):
        orderflow_sources.fetch_binance_true_orderflow_bars("BTC-USDT")


def test_public_news_never_fetches_or_serves_blocked_sources(monkeypatch):
    gateway.cache.invalidate_prefix("market_news:")

    def _must_not_fetch(*args, **kwargs):
        raise AssertionError("public news must not fetch an unauthorized provider")

    monkeypatch.setattr(news_service, "_fetch_yfinance_news_for_symbol", _must_not_fetch)
    monkeypatch.setattr(news_service, "_fetch_yahoo_rss_news", _must_not_fetch)
    monkeypatch.setattr(news_service, "_fetch_cn_hk_rss_news", _must_not_fetch)

    result = news_service.get_market_news(
        scope="all",
        limit=5,
        refresh=True,
        public_only=True,
    )

    assert result["quality_status"] == "UNAVAILABLE"
    assert result["count"] == 0
    assert result["sources_used"] == []
    assert result["cache_hit"] is False
    assert result["public_display_allowed"] is False
    assert result["source_authorization"]["yfinance_news"]["public_display_allowed"] is False
    assert result["source_authorization"]["yahoo_rss"]["public_display_allowed"] is False


def test_news_network_fetchers_check_policy_before_egress(monkeypatch):
    monkeypatch.setattr(
        news_service,
        "_network_decision",
        lambda provider: _denied(provider, status="PROHIBITED"),
    )
    monkeypatch.setattr(
        news_service.httpx,
        "get",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("network fetch must not run")),
    )

    with pytest.raises(SourceAccessDenied):
        news_service._fetch_yfinance_news_for_symbol({"yahoo": "NVDA", "canonical": "NVDA", "market": "us_equity"})
    with pytest.raises(SourceAccessDenied):
        news_service._fetch_yahoo_rss_news(["NVDA"], {"NVDA"})
    with pytest.raises(SourceAccessDenied):
        news_service._fetch_cn_hk_rss_news({"NVDA"})
