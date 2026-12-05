"""QP-003/QP-004/QP-006: market identity gates and quote freshness boundaries."""

from __future__ import annotations

import socket
from datetime import datetime, timezone
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from data_gateway.gateway import MarketDataGateway, gateway
from data_gateway.symbols import InvalidSymbolError
from intelligence import securities_directory
from intelligence.securities_directory import build_catalog_entries, get_coverage
from main import app
from models.market import StockQuote
from services import universe_scan
from services.market_calendar import (
    QUOTE_FRESHNESS_EXPIRED,
    QUOTE_FRESHNESS_FRESH,
    QUOTE_FRESHNESS_STALE,
    assess_quote_freshness,
)


@pytest.fixture(autouse=True)
def _forbid_real_network(monkeypatch: pytest.MonkeyPatch) -> None:
    def deny(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("these offline tests must not open network connections")

    monkeypatch.setattr(socket, "create_connection", deny)
    monkeypatch.setattr(socket.socket, "connect", deny)


@pytest.fixture()
def market_provider_calls(monkeypatch: pytest.MonkeyPatch) -> Dict[str, List[str]]:
    calls: Dict[str, List[str]] = {"quotes": [], "bars": [], "fundamentals": []}

    def fake_quote(symbol: str, force_refresh: bool = False) -> Dict[str, Any]:
        calls["quotes"].append(symbol)
        return {
            "symbol": symbol,
            "canonical_symbol": symbol,
            "price": 188.5,
            "quality_status": "REALTIME",
            "source": "offline_fixture",
            "updated_at": "2026-12-04T20:59:00+00:00",
        }

    def fake_bars(
        symbol: str,
        period: str = "1y",
        interval: str = "1d",
        **kwargs: Any,
    ) -> List[Dict[str, Any]]:
        calls["bars"].append(symbol)
        return [
            {
                "date": "2026-12-03",
                "open": 180.0,
                "high": 185.0,
                "low": 179.0,
                "close": 184.0,
                "volume": 1000.0,
            },
            {
                "date": "2026-12-04",
                "open": 184.0,
                "high": 190.0,
                "low": 183.0,
                "close": 188.5,
                "volume": 1200.0,
            },
        ]

    def fake_fundamentals(
        symbol: str,
        force_refresh: bool = False,
        as_of_utc: str | None = None,
    ) -> Dict[str, Any]:
        calls["fundamentals"].append(symbol)
        return {
            "symbol": symbol,
            "canonical_symbol": symbol,
            "provenance": {
                "source": "offline_fixture",
                "quality_status": "DELAYED",
                "fallback_chain_tried": ["offline_fixture"],
            },
        }

    monkeypatch.setattr(gateway, "get_quote", fake_quote)
    monkeypatch.setattr(gateway, "get_historical_bars", fake_bars)
    monkeypatch.setattr(gateway, "get_fundamentals", fake_fundamentals)
    return calls


@pytest.mark.parametrize(
    ("path", "expected_code"),
    [
        ("/api/market/quote/VOD.L", "UNSUPPORTED"),
        ("/api/market/bars/VOD.L", "UNSUPPORTED"),
        ("/api/market/fundamentals/VOD.L", "UNSUPPORTED"),
        ("/api/market/quote/AAPL260116C00200000", "PERMISSION_MISSING"),
        ("/api/market/bars/AAPL260116C00200000", "PERMISSION_MISSING"),
        ("/api/market/fundamentals/AAPL260116C00200000", "PERMISSION_MISSING"),
        ("/api/market/quote/NQ=F", "UNSUPPORTED"),
        ("/api/market/bars/NQ=F", "UNSUPPORTED"),
        ("/api/market/fundamentals/NQ=F", "UNSUPPORTED"),
        ("/api/market/quote/.VIX.US", "UNSUPPORTED"),
        ("/api/market/bars/.VIX.US", "UNSUPPORTED"),
        ("/api/market/options/VOD.L", "UNSUPPORTED"),
        ("/api/market/options/AAPL260116C00200000", "PERMISSION_MISSING"),
        ("/api/market/options/NQ=F", "UNSUPPORTED"),
    ],
)
def test_unsupported_market_routes_reject_before_any_provider_call(
    market_provider_calls: Dict[str, List[str]],
    path: str,
    expected_code: str,
):
    response = TestClient(app).get(path)

    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["code"] == expected_code
    assert detail["reason_zh"]
    assert detail["support_status"] != "supported"
    assert detail["instrument_type"] in {"equity", "option", "futures", "index", "unknown"}
    assert market_provider_calls == {"quotes": [], "bars": [], "fundamentals": []}


def test_batch_quotes_validates_every_symbol_before_provider_dispatch(
    market_provider_calls: Dict[str, List[str]],
):
    response = TestClient(app).get("/api/market/quotes?symbols=SPY,VOD.L")

    assert response.status_code == 422, response.text
    assert response.json()["detail"]["code"] == "UNSUPPORTED"
    assert market_provider_calls == {"quotes": [], "bars": [], "fundamentals": []}


def test_etf_and_index_routes_use_canonical_identities(
    market_provider_calls: Dict[str, List[str]],
):
    client = TestClient(app)

    quote_etf = client.get("/api/market/quote/SPY.US")
    assert quote_etf.status_code == 200, quote_etf.text
    assert quote_etf.json()["symbol"] == "SPY"

    quote_index = client.get("/api/market/quote/%5EIXIC")
    assert quote_index.status_code == 200, quote_index.text
    assert quote_index.json()["symbol"] == "^IXIC"

    bars_etf = client.get("/api/market/bars/SPY.US?period=1mo&interval=1d")
    assert bars_etf.status_code == 200, bars_etf.text
    assert [row["date"] for row in bars_etf.json()] == ["2026-12-03", "2026-12-04"]

    batch = client.get("/api/market/quotes?symbols=%5EIXIC,SPY.US")
    assert batch.status_code == 200, batch.text
    assert [row["symbol"] for row in batch.json()] == ["^IXIC", "SPY"]

    assert market_provider_calls["quotes"] == ["SPY", "^IXIC", "^IXIC", "SPY"]
    assert market_provider_calls["bars"] == ["SPY"]
    assert market_provider_calls["fundamentals"] == []


@pytest.mark.parametrize(
    ("method_name", "symbol", "kwargs"),
    [
        ("get_quote", "VOD.L", {}),
        ("get_quote", "NQ=F", {}),
        ("get_bars_with_provenance", "VOD.L", {"period": "1mo", "interval": "1d"}),
        ("get_historical_bars", "NQ=F", {"period": "1mo", "interval": "1d"}),
        ("get_trend_bars", "VOD.L", {"interval": "1d", "period": "1mo"}),
        (
            "get_or_fetch_market_snapshot",
            "NQ=F",
            {"interval": "1d", "adjustment": "raw"},
        ),
        ("get_fundamentals", "VOD.L", {}),
    ],
)
def test_gateway_public_fetch_methods_reject_unsupported_identity_before_io(
    method_name: str,
    symbol: str,
    kwargs: Dict[str, Any],
):
    isolated_gateway = MarketDataGateway()
    with pytest.raises(InvalidSymbolError):
        getattr(isolated_gateway, method_name)(symbol, **kwargs)


@pytest.mark.parametrize(
    ("now", "quote_time", "expected_status", "expected_session", "max_age"),
    [
        (
            datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc),
            "2026-12-04T14:59:00+00:00",
            QUOTE_FRESHNESS_FRESH,
            "OPEN",
            900,
        ),
        (
            datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc),
            "2026-12-04T14:44:59+00:00",
            QUOTE_FRESHNESS_STALE,
            "OPEN",
            900,
        ),
        (
            datetime(2026, 12, 4, 21, 30, tzinfo=timezone.utc),
            "2026-12-04T20:59:00+00:00",
            QUOTE_FRESHNESS_FRESH,
            "AFTER_HOURS",
            86400,
        ),
        (
            datetime(2026, 12, 4, 21, 30, tzinfo=timezone.utc),
            "2026-12-03T22:00:00+00:00",
            QUOTE_FRESHNESS_STALE,
            "AFTER_HOURS",
            86400,
        ),
        (
            datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc),
            "2026-12-03T14:59:59+00:00",
            QUOTE_FRESHNESS_EXPIRED,
            "OPEN",
            86400,
        ),
    ],
)
def test_quote_freshness_boundaries_are_session_aware(
    now: datetime,
    quote_time: str,
    expected_status: str,
    expected_session: str,
    max_age: int,
):
    result = assess_quote_freshness(
        "US",
        quote_time,
        now_utc=now,
        quality_status="EOD",
    )

    assert result["status"] == expected_status
    assert result["session_status"] == expected_session
    assert result["max_age_seconds"] == max_age
    assert result["last_valid_at"] == quote_time
    assert result["reason_zh"]
    assert result["fresh"] is (expected_status == QUOTE_FRESHNESS_FRESH)


@pytest.mark.parametrize(
    "quality_status",
    ["INVALID", "INVALID_PAYLOAD", "ERROR", "UNKNOWN", "STALE", "UNAVAILABLE", ""],
)
def test_quote_freshness_rejects_non_positive_quality_states(quality_status: str):
    now = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)

    result = assess_quote_freshness(
        "US",
        "2026-12-04T14:59:00+00:00",
        now_utc=now,
        quality_status=quality_status,
    )

    assert result["fresh"] is False
    assert result["status"] == QUOTE_FRESHNESS_STALE
    assert result["quality_status"] == (quality_status or "UNKNOWN")
    assert result["reason_zh"]


def test_quote_freshness_allows_small_future_clock_skew_but_rejects_large_skew():
    now = datetime(2026, 12, 4, 15, 0, tzinfo=timezone.utc)

    accepted = assess_quote_freshness(
        "US",
        "2026-12-04T15:01:00+00:00",
        now_utc=now,
        quality_status="REALTIME",
    )
    rejected = assess_quote_freshness(
        "US",
        "2026-12-04T15:06:00+00:00",
        now_utc=now,
        quality_status="REALTIME",
    )

    assert accepted["fresh"] is True
    assert accepted["status"] == QUOTE_FRESHNESS_FRESH
    assert accepted["future_seconds"] == 60.0
    assert rejected["fresh"] is False
    assert rejected["status"] == QUOTE_FRESHNESS_STALE
    assert rejected["future_seconds"] == 360.0
    assert "时钟容差" in rejected["reason_zh"]


def test_coverage_excludes_expired_quotes_from_b_and_d_with_reasons(
    monkeypatch: pytest.MonkeyPatch,
):
    fixed_now = datetime(2026, 12, 4, 21, 30, tzinfo=timezone.utc)
    expired_at = "2026-12-03T19:59:00+00:00"
    fresh_at = "2026-12-04T20:59:00+00:00"
    entries = build_catalog_entries(
        [
            {"source_code": "AAPL", "source_market": "US", "name": "Apple"},
            {"source_code": "MSFT", "source_market": "US", "name": "Microsoft"},
            {"source_code": "SPY", "source_market": "US", "name": "SPDR S&P 500 ETF"},
        ],
        [],
        catalog_source="offline_coverage_fixture",
        catalog_updated_at=fixed_now.isoformat(),
    )
    catalog = {
        "entries": entries,
        "scope": "owner",
        "catalog_source": "offline_coverage_fixture",
        "catalog_persisted": True,
        "catalog_updated_at": fixed_now.isoformat(),
        "catalog_count": len(entries),
        "catalog_available": True,
        "catalog_error": None,
    }
    quotes = {
        "AAPL": {
            "available": True,
            "canonical_symbol": "AAPL",
            "price": 188.5,
            "quality_status": "EOD",
            "source": "offline_fixture",
            "updated_at": expired_at,
        },
        "MSFT": {
            "available": True,
            "canonical_symbol": "MSFT",
            "price": 410.0,
            "quality_status": "EOD",
            "source": "offline_fixture",
            "updated_at": fresh_at,
        },
        "SPY": {
            "available": True,
            "canonical_symbol": "SPY",
            "price": 600.0,
            "quality_status": "EOD",
            "source": "offline_fixture",
            "updated_at": fresh_at,
        },
    }
    histories = {
        symbol: {
            "available": True,
            "canonical_symbol": symbol,
            "bar_count": 300,
            "first_date": "2025-01-01",
            "last_date": "2026-12-04",
            "source": "offline_fixture",
            "source_id": "offline_fixture",
            "storage_source": "historical_bars",
            "observed_at": fixed_now.isoformat(),
        }
        for symbol in ("AAPL", "MSFT", "SPY")
    }

    monkeypatch.setattr(securities_directory, "_utc_now", lambda: fixed_now)
    monkeypatch.setattr(securities_directory, "load_catalog", lambda public_only: catalog)
    monkeypatch.setattr(
        securities_directory,
        "_load_quote_evidence",
        lambda symbols, *, now: {
            "items": quotes,
            "source": {
                "source_id": "stock_quotes",
                "available": True,
                "checked_at": now.isoformat(),
                "error": None,
            },
        },
    )
    monkeypatch.setattr(
        securities_directory,
        "_load_history_evidence",
        lambda symbols, *, now: {
            "items": histories,
            "sources": [
                {
                    "source_id": "historical_bars",
                    "available": True,
                    "checked_at": now.isoformat(),
                    "error": None,
                }
            ],
        },
    )

    coverage = get_coverage(public_only=False, include_items=True, limit=100)

    assert coverage["quote_requests_issued"] == 0
    assert coverage["bar_requests_issued"] == 0
    assert coverage["levels"]["B"]["numerator"] == 2
    assert coverage["levels"]["B"]["denominator"] == 3
    assert coverage["levels"]["D"]["numerator"] == 2
    assert coverage["levels"]["D"]["denominator"] == 3
    assert coverage["levels"]["B"]["exclusion_counts"] == {"QUOTE_EXPIRED": 1}
    assert coverage["levels"]["D"]["exclusion_counts"] == {
        "PREREQUISITE_QUOTE_NOT_FRESH": 1
    }

    by_symbol = {item["canonical_symbol"]: item for item in coverage["items"]}
    expired = by_symbol["AAPL"]
    assert expired["levels"]["B"] is False
    assert expired["levels"]["D"] is False
    assert expired["highest_level"] == "C"
    assert expired["exclusions"]["B"]["code"] == "QUOTE_EXPIRED"
    assert expired["exclusions"]["D"]["code"] == "PREREQUISITE_QUOTE_NOT_FRESH"
    assert expired["exclusions"]["B"]["last_valid_at"] == expired_at
    assert expired["exclusions"]["D"]["last_valid_at"] == expired_at
    assert "超过" in expired["exclusions"]["B"]["reason_zh"]
    assert expired["evidence"]["quote"]["freshness_status"] == QUOTE_FRESHNESS_EXPIRED
    assert by_symbol["MSFT"]["highest_level"] == "D"
    assert by_symbol["SPY"]["instrument_type"] == "etf"
    assert by_symbol["SPY"]["highest_level"] == "D"


def test_quote_evidence_loader_skips_non_whitelisted_quality_statuses(
    monkeypatch: pytest.MonkeyPatch,
):
    fixed_now = datetime(2026, 12, 4, 21, 30, tzinfo=timezone.utc)
    engine = create_engine("sqlite://")
    StockQuote.__table__.create(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    db = session_factory()
    try:
        for symbol, quality in (
            ("AAPL", "REALTIME"),
            ("MSFT", "INVALID"),
            ("GOOG", "ERROR"),
            ("NVDA", "UNKNOWN"),
        ):
            db.add(
                StockQuote(
                    symbol=symbol,
                    name=symbol,
                    exchange="NMS",
                    currency="USD",
                    price=100.0,
                    quality_status=quality,
                    source="offline_fixture",
                    updated_at=fixed_now,
                )
            )
        db.commit()
    finally:
        db.close()

    monkeypatch.setattr(securities_directory, "SessionLocal", session_factory)
    monkeypatch.setattr(securities_directory, "ensure_market_tables", lambda: None)

    result = securities_directory._load_quote_evidence(
        ["AAPL", "MSFT", "GOOG", "NVDA"],
        now=fixed_now,
    )

    assert set(result["items"]) == {"AAPL"}
    assert result["items"]["AAPL"]["quality_status"] == "REALTIME"
    assert result["source"]["available"] is True


@pytest.mark.parametrize("quality_status", ["INVALID", "INVALID_PAYLOAD", "ERROR", "UNKNOWN"])
def test_coverage_never_counts_error_quality_quotes_as_fresh(
    monkeypatch: pytest.MonkeyPatch,
    quality_status: str,
):
    fixed_now = datetime(2026, 12, 4, 21, 30, tzinfo=timezone.utc)
    entries = build_catalog_entries(
        [{"source_code": "AAPL", "source_market": "US", "name": "Apple"}],
        [],
        catalog_source="offline_coverage_fixture",
        catalog_updated_at=fixed_now.isoformat(),
    )
    catalog = {
        "entries": entries,
        "scope": "owner",
        "catalog_source": "offline_coverage_fixture",
        "catalog_persisted": True,
        "catalog_updated_at": fixed_now.isoformat(),
        "catalog_count": len(entries),
        "catalog_available": True,
        "catalog_error": None,
    }
    quotes = {
        "AAPL": {
            "available": True,
            "canonical_symbol": "AAPL",
            "price": 188.5,
            "quality_status": quality_status,
            "source": "offline_fixture",
            "updated_at": "2026-12-04T20:59:00+00:00",
        }
    }
    histories = {
        "AAPL": {
            "available": True,
            "canonical_symbol": "AAPL",
            "bar_count": 300,
            "first_date": "2025-01-01",
            "last_date": "2026-12-04",
            "source": "offline_fixture",
            "source_id": "offline_fixture",
            "storage_source": "historical_bars",
            "observed_at": fixed_now.isoformat(),
        }
    }

    monkeypatch.setattr(securities_directory, "_utc_now", lambda: fixed_now)
    monkeypatch.setattr(securities_directory, "load_catalog", lambda public_only: catalog)
    monkeypatch.setattr(
        securities_directory,
        "_load_quote_evidence",
        lambda symbols, *, now: {
            "items": quotes,
            "source": {
                "source_id": "stock_quotes",
                "available": True,
                "checked_at": now.isoformat(),
                "error": None,
            },
        },
    )
    monkeypatch.setattr(
        securities_directory,
        "_load_history_evidence",
        lambda symbols, *, now: {
            "items": histories,
            "sources": [
                {
                    "source_id": "historical_bars",
                    "available": True,
                    "checked_at": now.isoformat(),
                    "error": None,
                }
            ],
        },
    )

    coverage = get_coverage(public_only=False, include_items=True, limit=100)
    item = coverage["items"][0]

    assert coverage["levels"]["B"]["numerator"] == 0
    assert coverage["levels"]["D"]["numerator"] == 0
    assert item["levels"]["B"] is False
    assert item["levels"]["D"] is False
    assert item["exclusions"]["B"]["code"] == "QUOTE_STALE"
    assert item["exclusions"]["D"]["code"] == "PREREQUISITE_QUOTE_NOT_FRESH"
    assert item["evidence"]["quote"]["freshness_status"] == QUOTE_FRESHNESS_STALE
    assert quality_status in item["evidence"]["quote"]["freshness_reason_zh"]


def test_universe_scan_expired_quote_cannot_become_simulation_eligible(
    monkeypatch: pytest.MonkeyPatch,
):
    fixed_now = datetime(2026, 12, 4, 21, 30, tzinfo=timezone.utc)
    expired_at = "2026-12-03T19:59:00+00:00"

    def fixed_freshness(market: str, updated_at: Any, **kwargs: Any) -> Dict[str, Any]:
        return assess_quote_freshness(
            market,
            updated_at,
            now_utc=fixed_now,
            **kwargs,
        )

    monkeypatch.setattr(universe_scan, "assess_quote_freshness", fixed_freshness)
    monkeypatch.setattr(
        gateway,
        "get_quote",
        lambda symbol, force_refresh=True: {
            "symbol": symbol,
            "price": 188.5,
            "quality_status": "EOD",
            "source": "offline_fixture",
            "updated_at": expired_at,
        },
    )
    monkeypatch.setattr(
        gateway,
        "get_bars_with_provenance",
        lambda symbol, period="2y", interval="1d": (
            [
                {
                    "date": "2026-12-04",
                    "open": 180.0,
                    "high": 190.0,
                    "low": 179.0,
                    "close": 188.5,
                    "volume": 1000.0,
                }
            ]
            * 300,
            {
                "quality_status": "OK",
                "source": "offline_fixture",
                "symbol": symbol,
            },
        ),
    )

    result = universe_scan.fetch_market_snapshot(
        {"source_symbol": "AAPL", "source_market": "US"}
    )

    assert result["history_sufficient"] is True
    assert result["simulation_eligible"] is False
    assert result["quote_freshness_status"] == QUOTE_FRESHNESS_EXPIRED
    assert result["quote_status"] == QUOTE_FRESHNESS_EXPIRED
    assert result["quote_error_code"] == "QUOTE_EXPIRED"
    assert result["error_code"] == "QUOTE_EXPIRED"
    assert result["quote_last_valid_at"] == expired_at
    assert "超过" in result["error_detail"]
    assert result["status"] == "PARTIAL"
