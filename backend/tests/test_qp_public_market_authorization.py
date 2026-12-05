"""QP P1-1 / P1-7: public coverage privacy and market-source authorization."""

from __future__ import annotations

import importlib
import json
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Dict

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from config import settings
from data_gateway import source_guard
from data_gateway.access_policy import (
    AccessOperation,
    AuthorizationStatus,
    GLOBAL_STOCK_DATA_POLICY,
    SourceAccessDenied,
    evaluate_source_access,
)
from data_gateway.cache import build_composite_market_cache_key
from data_gateway.gateway import DualModeCache, MarketDataGateway
from data_gateway.source_guard import (
    evaluate_provider_access,
    stored_source_allowed,
)
from data_gateway.symbols import resolve_bar_instrument_meta, resolve_symbol_identity
from intelligence import securities_directory as directory
from intelligence.securities_directory import (
    _load_history_evidence,
    _load_quote_evidence,
    _public_evidence_source_allowed,
    build_catalog_entries,
    get_coverage,
)
from main import app
from models.market import FundamentalSnapshotRecord, HistoricalBar, StockQuote
from models.market_manifest import ParquetSnapshotManifest
from storage import local_market_store as store_module


_SERVICE_SECRET = "{{SECRET_qp38cov}}"
gateway_module = importlib.import_module("data_gateway.gateway")
_PRIVATE_SENTINELS = (
    "USER_IMPORTED",
    "PRIVATE_QUOTE_QUALITY_SENTINEL",
    "PRIVATE_MANIFEST_QUALITY_SENTINEL",
    "98765.4321",
    "99999.1234",
    "1999-01-01",
    "1999-01-02",
    "2031-12-31",
    "2031-04-05",
    "2031-02-03",
    "private-dataset-sentinel",
    "private-instrument-sentinel",
    "private.parquet",
    "777",
)


def _force_production_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        source_guard,
        "_runtime_context",
        lambda *, operation=None, environment=None: (
            "production",
            str(operation or AccessOperation.PRODUCTION_NETWORK.value),
        ),
    )


def _force_research_runtime(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        source_guard,
        "_runtime_context",
        lambda *, operation=None, environment=None: (
            "research",
            str(operation or AccessOperation.RESEARCH_NETWORK.value),
        ),
    )


def _catalog_loader(public_only: bool) -> Dict[str, Any]:
    entries = build_catalog_entries(
        [
            {
                "symbol": "AAPL",
                "canonical_symbol": "AAPL",
                "source_code": "AAPL",
                "source_market": "US",
                "name": "Apple",
            }
        ],
        [],
        catalog_source="public_fixture",
    )
    return {
        "entries": entries,
        "scope": "public" if public_only else "owner",
        "catalog_source": "public_fixture",
        "catalog_persisted": False,
        "catalog_updated_at": None,
        "catalog_count": len(entries),
        "catalog_available": True,
        "catalog_error": None,
    }


def _seed_private_market_db(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
    *,
    include_public: bool = False,
):
    engine = create_engine(f"sqlite:///{tmp_path / 'market-authorization.db'}")
    StockQuote.__table__.create(engine)
    HistoricalBar.__table__.create(engine)
    ParquetSnapshotManifest.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)

    db = session_factory()
    try:
        db.add(
            StockQuote(
                symbol="AAPL",
                name="Apple",
                exchange="NMS",
                currency="USD",
                price=98765.4321,
                change=1.0,
                change_percent=0.01,
                quality_status="REALTIME",
                source="USER_IMPORTED",
                updated_at=datetime(2031, 2, 3, 4, 5, 6),
            )
        )
        for index, bar_date in enumerate(("1999-01-01", "1999-01-02", "2031-12-31")):
            db.add(
                HistoricalBar(
                    symbol="AAPL",
                    date=bar_date,
                    open=1.0 + index,
                    high=2.0 + index,
                    low=0.5,
                    close=99999.1234,
                    volume=1000.0 + index,
                    source="USER_IMPORTED",
                    updated_at=datetime(2031, 3, 4, 5, 6, 7),
                )
            )
        if include_public:
            db.add(
                StockQuote(
                    symbol="MSFT",
                    name="Microsoft",
                    exchange="NMS",
                    currency="USD",
                    price=222.22,
                    quality_status="REALTIME",
                    source="PUBLIC_DISPLAY_TEST",
                    updated_at=datetime(2030, 1, 2, 3, 4, 5),
                )
            )
            for index, bar_date in enumerate(("2020-01-01", "2020-01-02", "2020-01-03")):
                db.add(
                    HistoricalBar(
                        symbol="MSFT",
                        date=bar_date,
                        open=10.0 + index,
                        high=11.0 + index,
                        low=9.0,
                        close=10.5 + index,
                        volume=500.0,
                        source="PUBLIC_DISPLAY_TEST",
                        updated_at=datetime(2030, 1, 2, 3, 4, 5),
                    )
                )
        db.add(
            ParquetSnapshotManifest(
                snapshot_id="private-snapshot-sentinel",
                dataset_version="private-dataset-sentinel",
                instrument_id="private-instrument-sentinel",
                market="US",
                symbol="AAPL",
                venue="NASDAQ",
                asset_type="equity",
                interval="1d",
                source_id="USER_IMPORTED",
                adjustment="raw",
                quote_currency="USD",
                exchange_timezone="America/New_York",
                snapshot_sha256="a" * 64,
                row_count=777,
                bar_start_utc="1998-07-04T00:00:00Z",
                bar_end_utc="2031-12-31T23:59:59Z",
                available_at_utc="2031-04-05T06:07:08Z",
                fetched_at_utc="2031-04-05T06:07:08Z",
                quality="PRIVATE_MANIFEST_QUALITY_SENTINEL",
                allow_formal_signals=False,
                is_latest=True,
                partition_files_json="[]",
                immutable_snapshot_relpath="private.parquet",
            )
        )
        db.commit()
    finally:
        db.close()

    (tmp_path / "private.parquet").write_bytes(b"private-market-sentinel")
    monkeypatch.setattr(directory, "SessionLocal", session_factory)
    monkeypatch.setattr(directory, "ensure_market_tables", lambda: None)
    monkeypatch.setattr(directory, "ensure_intelligence_tables", lambda: None)
    monkeypatch.setattr(directory, "load_catalog", _catalog_loader)
    monkeypatch.setattr(
        directory.local_market_store,
        "resolve_parquet_root",
        lambda: tmp_path,
    )
    return session_factory


def _assert_private_sentinels_absent(payload: Any) -> None:
    serialized = json.dumps(payload, ensure_ascii=False, default=str)
    for sentinel in _PRIVATE_SENTINELS:
        assert sentinel not in serialized


def _forbid_provider_network(monkeypatch: pytest.MonkeyPatch):
    calls = []

    def _no_network(*args, **kwargs):
        calls.append((args, kwargs))
        raise AssertionError("provider network function was called")

    names = (
        "fetch_yahoo_v8_bars",
        "fetch_yfinance_bars",
        "fetch_cboe_bars",
        "fetch_nasdaq_bars",
        "fetch_tencent_bars",
        "fetch_stooq_bars",
        "fetch_okx_public_bars",
        "fetch_binance_public_bars",
        "fetch_polygon_bars",
        "fetch_alpha_vantage_bars",
        "fetch_yahoo_v8_intraday_bars",
        "fetch_yfinance_intraday_bars",
        "fetch_yahoo_v8_quote",
        "fetch_yfinance_quote",
        "fetch_cboe_quote",
        "fetch_nasdaq_quote",
        "fetch_finnhub_quote",
        "fetch_fed_us10y_quote",
        "fetch_tencent_rt_quote",
        "fetch_okx_public_quote",
        "fetch_binance_public_quote",
        "fetch_polygon_quote",
        "fetch_fmp_quote",
        "fetch_fmp_fundamentals",
        "fetch_alpha_vantage_fundamentals",
        "fetch_yfinance_info",
        "fetch_tencent_valuation",
        "fetch_sec_edgar_fundamentals",
        "fetch_nasdaq_fundamentals",
        "fetch_fed_treasury_yields",
        "fetch_nyfed_sofr",
        "fetch_fred_macro_indicators",
    )
    for name in names:
        assert hasattr(gateway_module, name), name
        monkeypatch.setattr(gateway_module, name, _no_network)
    return calls


@pytest.mark.parametrize(
    ("provider", "market", "capability_kind", "expected_authorization"),
    [
        ("yahoo_v8", "US", "bars", "PROHIBITED"),
        ("tencent", "HK", "quotes", "NOT_VERIFIED"),
        ("stooq", "US", "bars", "NOT_VERIFIED"),
        ("nasdaq_fundamentals", "US", "fundamentals", "NOT_VERIFIED"),
    ],
)
def test_production_gate_denies_unverified_or_prohibited_providers(
    provider: str,
    market: str,
    capability_kind: str,
    expected_authorization: str,
):
    decision = evaluate_provider_access(
        provider,
        market=market,
        capability_kind=capability_kind,
        environment="production",
    )

    assert decision.allowed is False
    assert decision.code == "PRODUCTION_NETWORK_NOT_AUTHORIZED"
    assert decision.data_authorization == expected_authorization


def test_pytest_runtime_cannot_override_configured_production_mode(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "RUNTIME_MODE", "cloud")

    decision = evaluate_provider_access(
        "yahoo_v8",
        market="US",
        capability_kind="bars",
    )

    assert decision.allowed is False
    assert decision.environment == "production"
    assert decision.code == "PRODUCTION_NETWORK_NOT_AUTHORIZED"


@pytest.mark.parametrize(
    ("provider", "market", "capability_kind", "source_id", "capability"),
    [
        ("tencent_rt", "us_equity", "quotes", "global_stock_data", "us_quote"),
        ("tencent_rt", "hk_equity", "quotes", "global_stock_data", "hk_quote"),
        ("tencent", "a_share", "bars", "a_stock_data", "a_bars"),
        ("tencent", "a_share", "quotes", "a_stock_data", "a_quote"),
        (
            "tencent_valuation",
            "a_share",
            "fundamentals",
            "a_stock_data",
            "a_quote",
        ),
        ("fred_api", "MACRO", "quotes", "global_stock_data", "us_macro"),
        (
            "tencent",
            "hk_equity",
            "bars",
            "global_stock_data",
            "us_hk_tencent_bars",
        ),
        (
            "tencent",
            "us_equity",
            "bars",
            "global_stock_data",
            "us_hk_tencent_bars",
        ),
    ],
)
def test_provider_mapping_uses_instrument_market_aliases(
    provider: str,
    market: str,
    capability_kind: str,
    source_id: str,
    capability: str,
):
    decision = evaluate_provider_access(
        provider,
        market=market,
        capability_kind=capability_kind,
        environment="research",
        operation=AccessOperation.RESEARCH_NETWORK.value,
    )

    assert decision.allowed is True
    assert decision.source_id == source_id
    assert decision.capability == capability


def test_yahoo_is_prohibited_even_for_research_but_tencent_research_remains_usable():
    yahoo = evaluate_provider_access(
        "yahoo_v8",
        market="us_equity",
        capability_kind="bars",
        environment="research",
        operation=AccessOperation.RESEARCH_NETWORK.value,
    )
    tencent = evaluate_provider_access(
        "tencent",
        market="a_share",
        capability_kind="bars",
        environment="research",
        operation=AccessOperation.RESEARCH_NETWORK.value,
    )

    assert yahoo.allowed is False
    assert yahoo.data_authorization == "PROHIBITED"
    assert tencent.allowed is True
    assert tencent.code == "ALLOWED_RESEARCH_NETWORK"


def test_public_display_and_unknown_stored_sources_fail_closed():
    assert not evaluate_provider_access(
        "stooq",
        market="US",
        capability_kind="bars",
        operation=AccessOperation.PUBLIC_DISPLAY.value,
        environment="production",
    ).allowed
    assert not evaluate_provider_access(
        "yahoo_v8",
        market="US",
        capability_kind="bars",
        operation=AccessOperation.PUBLIC_DISPLAY.value,
        environment="production",
    ).allowed
    assert not stored_source_allowed(
        "USER_IMPORTED",
        market="US",
        capability_kind="quotes",
        operation=AccessOperation.PUBLIC_DISPLAY.value,
        environment="production",
    )
    assert not stored_source_allowed(
        "mystery_provider",
        market="US",
        capability_kind="quotes",
        environment="test",
    )
    assert not stored_source_allowed(
        "",
        market="US",
        capability_kind="quotes",
        environment="test",
    )


def test_explicit_verified_public_policy_can_still_allow_production_and_display():
    base_capability = GLOBAL_STOCK_DATA_POLICY.capability("us_quote")
    assert base_capability is not None
    verified_capability = replace(
        base_capability,
        data_authorization=AuthorizationStatus.VERIFIED_PUBLIC,
        production_network_allowed=True,
        public_display_allowed=True,
        fallback_allowed=True,
    )
    verified_policy = replace(
        GLOBAL_STOCK_DATA_POLICY,
        source_id="verified_fixture",
        capabilities=(verified_capability,),
    )
    registry = {"verified_fixture": verified_policy}

    production = evaluate_source_access(
        "verified_fixture",
        "us_quote",
        operation=AccessOperation.PRODUCTION_NETWORK.value,
        environment="production",
        policies=registry,
    )
    display = evaluate_source_access(
        "verified_fixture",
        "us_quote",
        operation=AccessOperation.PUBLIC_DISPLAY.value,
        environment="production",
        policies=registry,
    )

    assert production.allowed is True
    assert display.allowed is True


def test_live_provider_wrapper_blocks_before_network_and_logs_source(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
):
    _force_production_runtime(monkeypatch)
    calls = _forbid_provider_network(monkeypatch)
    gateway = MarketDataGateway(cache=DualModeCache(use_redis=False))
    ident = resolve_symbol_identity("AAPL")

    with pytest.raises(SourceAccessDenied) as exc:
        gateway._fetch_yahoo_v8_bars(ident)

    assert exc.value.decision.code == "PRODUCTION_NETWORK_NOT_AUTHORIZED"
    assert calls == []
    assert "provider=yahoo_v8" in caplog.text


def test_every_live_gateway_fetch_wrapper_has_authorization_guard():
    orchestration_methods = {"_fetch_live_bars_chain", "_fetch_quote_uncached"}
    wrapper_names = [
        name
        for name in dir(MarketDataGateway)
        if name.startswith("_fetch_") and name not in orchestration_methods
    ]
    unguarded = [
        name
        for name in wrapper_names
        if not hasattr(getattr(MarketDataGateway, name), "__wrapped__")
    ]

    assert wrapper_names
    assert unguarded == []


def test_prohibited_quote_and_bar_cache_entries_are_not_served_in_production(
    monkeypatch: pytest.MonkeyPatch,
):
    _force_production_runtime(monkeypatch)
    calls = _forbid_provider_network(monkeypatch)
    gateway = MarketDataGateway(cache=DualModeCache(use_redis=False))
    gateway.cache.clear_memory()
    gateway.cache.set(
        "quote:AAPL",
        {
            "symbol": "AAPL",
            "canonical_symbol": "AAPL",
            "price": 54321.9876,
            "quality_status": "REALTIME",
            "source": "yahoo_v8",
            "updated_at": "2032-01-02T03:04:05Z",
        },
        ttl_seconds=600,
    )
    ident = resolve_symbol_identity("AAPL")
    meta = resolve_bar_instrument_meta("AAPL")
    bars_cache_key = build_composite_market_cache_key(
        "bars",
        canonical_symbol=ident["canonical"],
        market=meta["market_code"],
        instrument_id=meta["instrument_id"],
        interval="1d",
        source_id="auto",
        adjustment="default",
        currency=ident["currency"],
        range_or_version="1mo",
    )
    gateway.cache.set(
        bars_cache_key,
        {
            "bars": [
                {
                    "date": "2026-12-01",
                    "open": 1.0,
                    "high": 2.0,
                    "low": 0.5,
                    "close": 1.5,
                    "volume": 100.0,
                }
            ],
            "provenance": {"source": "yahoo_v8", "quality_status": "EOD"},
        },
        ttl_seconds=600,
    )
    monkeypatch.setattr(gateway, "_get_quote_from_db", lambda *args, **kwargs: None)
    monkeypatch.setattr(gateway, "_load_bars_from_db", lambda *args, **kwargs: ([], {}))
    monkeypatch.setattr(
        store_module.local_market_store,
        "query_snapshot",
        lambda *args, **kwargs: None,
    )

    quote = gateway.get_quote("AAPL", force_refresh=False)
    bars, provenance = gateway.get_bars_with_provenance(
        "AAPL",
        period="1mo",
        interval="1d",
        force_refresh=False,
    )

    assert calls == []
    assert quote["quality_status"] == "UNAVAILABLE"
    assert quote["source"] == "none"
    assert quote["price"] == 0.0
    assert bars == []
    assert provenance["quality_status"] == "UNAVAILABLE"
    assert provenance["source"] == "none"
    serialized = json.dumps({"quote": quote, "bars": bars, "provenance": provenance})
    assert "54321.9876" not in serialized
    assert "yahoo_v8" in quote["fallback_chain_tried"]


def test_prohibited_fundamentals_cache_is_not_served_in_production(
    monkeypatch: pytest.MonkeyPatch,
):
    _force_production_runtime(monkeypatch)
    calls = _forbid_provider_network(monkeypatch)
    gateway = MarketDataGateway(cache=DualModeCache(use_redis=False))
    gateway.cache.clear_memory()
    gateway.cache.set(
        "fundamentals:AAPL",
        {
            "symbol": "AAPL",
            "canonical_symbol": "AAPL",
            "pe_ttm": 43210.9876,
            "provenance": {
                "source": "yfinance",
                "quality_status": "DELAYED",
                "fetched_at": "2032-01-02T03:04:05Z",
            },
        },
        ttl_seconds=600,
    )
    monkeypatch.setattr(
        gateway,
        "_get_fundamentals_from_db",
        lambda *args, **kwargs: None,
    )

    snapshot = gateway.get_fundamentals("AAPL", force_refresh=False)

    assert calls == []
    assert snapshot["pe_ttm"] is None
    assert snapshot["provenance"]["quality_status"] == "UNAVAILABLE"
    assert snapshot["provenance"]["source"] == "none"
    assert "43210.9876" not in json.dumps(snapshot)


def test_fundamentals_db_fallback_is_gated_by_source_policy(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
):
    engine = create_engine(f"sqlite:///{tmp_path / 'fundamentals-authorization.db'}")
    FundamentalSnapshotRecord.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = session_factory()
    try:
        db.add(
            FundamentalSnapshotRecord(
                symbol="600519.SH",
                canonical_symbol="600519.SH",
                name="贵州茅台",
                market="a_share",
                currency="CNY",
                pe_ttm=321.0,
                source="tencent",
                quality_status="DELAYED",
            )
        )
        db.add(
            FundamentalSnapshotRecord(
                symbol="AAPL",
                canonical_symbol="AAPL",
                name="Apple",
                market="us_equity",
                currency="USD",
                pe_ttm=654.0,
                source="yfinance",
                quality_status="DELAYED",
            )
        )
        db.commit()
    finally:
        db.close()

    monkeypatch.setattr(gateway_module, "SessionLocal", session_factory)
    monkeypatch.setattr(gateway_module, "ensure_market_tables", lambda: None)
    gateway = MarketDataGateway(cache=DualModeCache(use_redis=False))
    cn_ident = resolve_symbol_identity("600519.SH")
    us_ident = resolve_symbol_identity("AAPL")

    _force_production_runtime(monkeypatch)
    assert gateway._get_fundamentals_from_db(cn_ident, []) is None
    assert gateway._get_fundamentals_from_db(us_ident, []) is None

    _force_research_runtime(monkeypatch)
    cn_snapshot = gateway._get_fundamentals_from_db(cn_ident, [])
    assert cn_snapshot is not None
    assert cn_snapshot["pe_ttm"] == 321.0
    assert cn_snapshot["provenance"]["source"] == "tencent"
    assert gateway._get_fundamentals_from_db(us_ident, []) is None


def test_quote_chain_returns_explicit_unavailable_when_all_sources_denied(
    monkeypatch: pytest.MonkeyPatch,
):
    _force_production_runtime(monkeypatch)
    calls = _forbid_provider_network(monkeypatch)
    gateway = MarketDataGateway(cache=DualModeCache(use_redis=False))
    gateway.cache.clear_memory()
    monkeypatch.setattr(gateway, "_get_quote_from_db", lambda *args, **kwargs: None)
    monkeypatch.setattr(gateway, "_load_bars_from_db", lambda *args, **kwargs: ([], {}))

    quote = gateway.get_quote("AAPL", force_refresh=True)

    assert calls == []
    assert quote["price"] == 0.0
    assert quote["quality_status"] == "UNAVAILABLE"
    assert quote["status"] == "UNAVAILABLE"
    assert quote["source"] == "none"
    assert "yahoo_v8" in quote["fallback_chain_tried"]
    assert "yfinance" in quote["fallback_chain_tried"]


def test_bar_chain_returns_explicit_unavailable_when_all_sources_denied(
    monkeypatch: pytest.MonkeyPatch,
):
    _force_production_runtime(monkeypatch)
    calls = _forbid_provider_network(monkeypatch)
    gateway = MarketDataGateway(cache=DualModeCache(use_redis=False))
    gateway.cache.clear_memory()
    monkeypatch.setattr(gateway, "_load_bars_from_db", lambda *args, **kwargs: ([], {}))
    monkeypatch.setattr(
        store_module.local_market_store,
        "query_snapshot",
        lambda *args, **kwargs: None,
    )

    bars, provenance = gateway.get_bars_with_provenance(
        "AAPL",
        period="1mo",
        interval="1d",
        force_refresh=True,
    )

    assert calls == []
    assert bars == []
    assert provenance["quality_status"] == "UNAVAILABLE"
    assert provenance["status"] == "UNAVAILABLE"
    assert provenance["source"] == "none"
    assert "yahoo_v8" in provenance["fallback_chain_tried"]


def test_intraday_snapshot_fallback_is_not_served_when_source_prohibited(
    monkeypatch: pytest.MonkeyPatch,
):
    _force_production_runtime(monkeypatch)
    calls = _forbid_provider_network(monkeypatch)
    gateway = MarketDataGateway(cache=DualModeCache(use_redis=False))
    gateway.cache.clear_memory()
    monkeypatch.setattr(
        store_module.local_market_store,
        "query_snapshot",
        lambda *args, **kwargs: {
            "source_id": "yahoo_v8",
            "bars": [
                {
                    "bar_start_utc": "2032-01-02T03:04:05Z",
                    "open": 1.0,
                    "high": 2.0,
                    "low": 0.5,
                    "close": 54321.9876,
                    "volume": 100.0,
                }
            ],
        },
    )

    bars, provenance = gateway.get_trend_bars(
        "AAPL",
        interval="60m",
        period="1mo",
        force_refresh=True,
    )

    assert calls == []
    assert bars == []
    assert provenance["quality_status"] == "UNAVAILABLE"
    assert provenance["source"] == "none"
    assert "54321.9876" not in json.dumps({"bars": bars, "provenance": provenance})


def test_admin_user_imported_frozen_snapshot_is_not_blocked(
    monkeypatch: pytest.MonkeyPatch,
):
    _force_production_runtime(monkeypatch)
    calls = []

    def _query_snapshot(*args, **kwargs):
        calls.append(kwargs)
        return {
            "source_id": "USER_IMPORTED",
            "bars": [
                {
                    "date": "2026-12-01",
                    "open": 1.0,
                    "high": 2.0,
                    "low": 0.5,
                    "close": 1.5,
                    "volume": 100.0,
                }
            ],
        }

    monkeypatch.setattr(
        store_module.local_market_store,
        "query_snapshot",
        _query_snapshot,
    )
    gateway = MarketDataGateway(cache=DualModeCache(use_redis=False))

    snapshot = gateway.get_or_fetch_market_snapshot(
        "NVDA",
        source_id="USER_IMPORTED",
        allow_user_imported=True,
    )

    assert snapshot is not None
    assert snapshot["source_id"] == "USER_IMPORTED"
    assert calls
    assert calls[0]["include_user_imported"] is True


def test_public_snapshot_does_not_serve_prohibited_stale_fallback(
    monkeypatch: pytest.MonkeyPatch,
):
    _force_production_runtime(monkeypatch)
    calls = _forbid_provider_network(monkeypatch)
    fallback = {
        "source_id": "yahoo_v8",
        "dataset_version": "prohibited-stale-version",
        "bars": [
            {
                "date": "2026-12-01",
                "open": 1.0,
                "high": 2.0,
                "low": 0.5,
                "close": 1.5,
                "volume": 100.0,
            }
        ],
    }
    monkeypatch.setattr(
        store_module.local_market_store,
        "query_snapshot",
        lambda *args, **kwargs: dict(fallback),
    )
    gateway = MarketDataGateway(cache=DualModeCache(use_redis=False))

    snapshot = gateway.get_or_fetch_market_snapshot(
        "AAPL",
        refresh=True,
        allow_user_imported=False,
    )

    assert calls == []
    assert snapshot is None


@pytest.mark.parametrize(
    ("symbol", "source_id", "selector"),
    [
        ("AAPL", "yahoo_v8", {"refresh": False}),
        ("AAPL", "yahoo_v8", {"refresh": True}),
        ("AAPL", "yahoo_v8", {"dataset_version": "admin-local-stale-version"}),
        ("0700.HK", "tencent", {"refresh": True}),
    ],
)
def test_owner_private_flag_does_not_bypass_stored_source_authorization(
    monkeypatch: pytest.MonkeyPatch,
    symbol: str,
    source_id: str,
    selector: Dict[str, Any],
):
    _force_production_runtime(monkeypatch)
    calls = _forbid_provider_network(monkeypatch)
    fallback = {
        "source_id": source_id,
        "dataset_version": "admin-local-stale-version",
        "bars": [
            {
                "date": "2026-12-01",
                "open": 1.0,
                "high": 2.0,
                "low": 0.5,
                "close": 1.5,
                "volume": 100.0,
            }
        ],
    }
    monkeypatch.setattr(
        store_module.local_market_store,
        "query_snapshot",
        lambda *args, **kwargs: dict(fallback),
    )
    gateway = MarketDataGateway(cache=DualModeCache(use_redis=False))

    snapshot = gateway.get_or_fetch_market_snapshot(
        symbol,
        allow_user_imported=True,
        **selector,
    )

    assert calls == []
    assert snapshot is None


def test_split_lookup_is_not_sent_to_yahoo_in_production(
    monkeypatch: pytest.MonkeyPatch,
):
    from data_gateway import split_guard

    _force_production_runtime(monkeypatch)

    def _must_not_request(*args, **kwargs):
        raise AssertionError("Yahoo split lookup made a network request")

    monkeypatch.setattr(split_guard, "_SPLIT_LOOKUP_OVERRIDE", None)
    monkeypatch.setattr(split_guard.requests, "get", _must_not_request)

    assert split_guard.fetch_latest_yahoo_split_factor("AAPL") is None


def test_public_loader_allows_only_public_gate_and_never_private_rows(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
):
    _seed_private_market_db(monkeypatch, tmp_path, include_public=True)
    monkeypatch.setattr(
        directory,
        "stored_source_allowed",
        lambda *args, **kwargs: True,
    )

    quotes = _load_quote_evidence(
        ["AAPL", "MSFT"],
        now=datetime(2026, 12, 5, tzinfo=timezone.utc),
        public_only=True,
        markets={"AAPL": "US", "MSFT": "US"},
    )
    history = _load_history_evidence(
        ["AAPL", "MSFT"],
        now=datetime(2026, 12, 5, tzinfo=timezone.utc),
        public_only=True,
        markets={"AAPL": "US", "MSFT": "US"},
    )

    assert _public_evidence_source_allowed(
        "USER_IMPORTED",
        market="US",
        capability_kind="quotes",
    ) is False
    assert set(quotes["items"]) == {"MSFT"}
    assert quotes["items"]["MSFT"]["source"] == "PUBLIC_DISPLAY_TEST"
    assert quotes["items"]["MSFT"]["price"] == 222.22
    assert set(history["items"]) == {"MSFT"}
    assert history["items"]["MSFT"]["source"] == "PUBLIC_DISPLAY_TEST"
    assert history["items"]["MSFT"]["bar_count"] == 3
    _assert_private_sentinels_absent({"quotes": quotes, "history": history})


def test_anonymous_coverage_excludes_private_quote_history_and_manifest(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
):
    _seed_private_market_db(monkeypatch, tmp_path)

    payload = get_coverage(public_only=True, include_items=True, limit=100)

    assert payload["scope"] == "public"
    assert payload["catalog_count"] == 1
    item = payload["items"][0]
    assert item["canonical_symbol"] == "AAPL"
    assert item["evidence"]["quote"]["available"] is False
    assert item["evidence"]["history"]["available"] is False
    assert item["evidence"]["history"]["bar_count"] == 0
    _assert_private_sentinels_absent(payload)


def test_admin_coverage_keeps_private_evidence(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
):
    _seed_private_market_db(monkeypatch, tmp_path)

    payload = get_coverage(public_only=False, include_items=True, limit=100)

    assert payload["scope"] == "owner"
    item = payload["items"][0]
    quote = item["evidence"]["quote"]
    history = item["evidence"]["history"]
    assert quote["available"] is True
    assert quote["source"] == "USER_IMPORTED"
    assert quote["price"] == 98765.4321
    assert quote["updated_at"].startswith("2031-02-03")
    assert history["available"] is True
    assert history["source_id"] == "USER_IMPORTED"
    assert history["bar_count"] == 777
    assert history["last_date"] == "2031-12-31"
    assert history["observed_at"].startswith("2031-04-05")


def test_anonymous_coverage_http_hides_private_evidence_and_admin_keeps_it(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path,
):
    _seed_private_market_db(monkeypatch, tmp_path)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "INTERNAL_SERVICE_SECRET", _SERVICE_SECRET)
    client = TestClient(app)

    public_response = client.get(
        "/api/securities/coverage?include_items=true",
        headers={"X-QuantPilot-Service-Secret": _SERVICE_SECRET},
    )
    assert public_response.status_code == 200
    public_payload = public_response.json()
    assert public_payload["scope"] == "public"
    assert public_payload["items"][0]["evidence"]["quote"]["available"] is False
    assert public_payload["items"][0]["evidence"]["history"]["available"] is False
    _assert_private_sentinels_absent(public_payload)

    admin_response = client.get(
        "/api/securities/coverage?include_items=true",
        headers={
            "X-QuantPilot-Service-Secret": _SERVICE_SECRET,
            "X-QuantPilot-User-Role": "admin",
        },
    )
    assert admin_response.status_code == 200
    admin_payload = admin_response.json()
    assert admin_payload["scope"] == "owner"
    admin_item = admin_payload["items"][0]
    assert admin_item["evidence"]["quote"]["source"] == "USER_IMPORTED"
    assert admin_item["evidence"]["history"]["bar_count"] == 777
