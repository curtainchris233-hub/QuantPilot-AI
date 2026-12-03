"""V2.0 Phase 1 — Market Data Center, Anomaly Audit, Minute Bars, FRED Macro, Commercial Connectors & Incremental Sync Tests."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.screener import MARKET_POOLS, SCREENER_UNIVERSE, US_CANDIDATE_UNIVERSE
from data_gateway.anomaly import (
    audit_fundamentals_snapshot,
    audit_ohlcv_bars,
    audit_symbol_data_quality,
)
from data_gateway.commercial_providers import (
    fetch_alpha_vantage_bars,
    fetch_fmp_fundamentals,
    fetch_polygon_bars,
    fetch_polygon_quote,
    supports_alpha_vantage,
    supports_fmp,
    supports_polygon,
)
from data_gateway.gateway import MarketDataGateway, _normalize_interval
from data_gateway.openbb_providers import (
    _parse_fred_csv_series,
    fetch_fred_macro_indicators,
    get_provider_catalog,
    parse_sec_companyfacts,
)
from data_gateway.providers import BarFetchResult
from data_gateway.quality import QualityStatus
from data_gateway.symbols import resolve_symbol_identity
from main import app


def _make_clean_daily_bars(n: int = 20, end_date: date | None = None) -> List[Dict[str, Any]]:
    end = end_date or date.today()
    weekdays: List[date] = []
    curr = end
    while len(weekdays) < n:
        if curr.weekday() < 5:
            weekdays.append(curr)
        curr -= timedelta(days=1)
    weekdays.reverse()

    bars: List[Dict[str, Any]] = []
    px = 100.0
    for d in weekdays:
        o = round(px, 2)
        c = round(px * 1.005, 2)
        h = round(max(o, c) * 1.01, 2)
        l = round(min(o, c) * 0.99, 2)
        bars.append(
            {
                "date": d.isoformat(),
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": 1_500_000.0,
            }
        )
        px = c
    return bars


def test_phase1_minute_level_interval_normalization_and_routing():
    assert _normalize_interval("1m") == "1m"
    assert _normalize_interval("5m") == "5m"
    assert _normalize_interval("15m") == "15m"
    assert _normalize_interval("30m") == "30m"
    assert _normalize_interval("60m") == "60m"
    assert _normalize_interval("1h") == "60m"
    assert _normalize_interval("4h") == "4h"

    gw = MarketDataGateway()
    now_ts = int(datetime.now(timezone.utc).timestamp())
    mock_intra_bars = [
        {
            "time": now_ts - 900 * (5 - i),
            "date": datetime.fromtimestamp(now_ts - 900 * (5 - i), tz=timezone.utc).strftime("%Y-%m-%d %H:%M"),
            "label": datetime.fromtimestamp(now_ts - 900 * (5 - i), tz=timezone.utc).strftime("%Y-%m-%d %H:%M"),
            "open": 150.0 + i,
            "high": 151.0 + i,
            "low": 149.5 + i,
            "close": 150.5 + i,
            "volume": 25000.0,
            "closed": True,
            "is_closed": True,
        }
        for i in range(5)
    ]

    with patch.object(
        gw,
        "_fetch_yahoo_v8_intraday_bars",
        return_value=BarFetchResult(bars=mock_intra_bars, source="yahoo_v8", adjustment_mode="unadjusted"),
    ):
        bars, prov = gw.get_bars_with_provenance("AAPL", period="5d", interval="15m", force_refresh=True)
        assert len(bars) == 5
        assert prov["source"] == "yahoo_v8"
        assert prov["canonical_symbol"] == "AAPL"
        assert bars[0]["open"] == 150.0


def test_phase1_ohlcv_anomaly_detector_catches_structural_order_outlier_and_gap():
    clean_bars = _make_clean_daily_bars(15, end_date=date.today())
    clean_report = audit_ohlcv_bars(
        clean_bars,
        symbol="NVDA",
        market="us_equity",
        interval="1d",
        timezone_name="America/New_York",
        source="yahoo_v8",
        quality_status=QualityStatus.EOD,
    )
    assert clean_report["status"] == "HEALTHY"
    assert clean_report["anomaly_count"] == 0
    assert clean_report["score"] == 100

    # Inject OHLC inversion, duplicate timestamp, extreme jump, and >6-day gap
    bad_bars = [
        {"date": "2026-11-02", "open": 100.0, "high": 95.0, "low": 102.0, "close": 101.0, "volume": -10.0},
        {"date": "2026-11-02", "open": 101.0, "high": 102.0, "low": 100.0, "close": 101.5, "volume": 1000.0},
        {"date": "2026-11-18", "open": 150.0, "high": 155.0, "low": 148.0, "close": 152.0, "volume": 2000.0},
    ]
    bad_report = audit_ohlcv_bars(
        bad_bars,
        symbol="TEST",
        market="us_equity",
        interval="1d",
        timezone_name="America/New_York",
        source="yahoo_v8",
        quality_status=QualityStatus.EOD,
        now_utc=datetime(2026, 11, 19, 12, 0, tzinfo=timezone.utc),
    )
    codes = {a["code"] for a in bad_report["anomalies"]}
    assert "OHLC_STRUCTURE_INVALID" in codes
    assert "DUPLICATE_TIMESTAMP" in codes
    assert "PRICE_JUMP_OUTLIER" in codes
    assert "TRADING_DAY_GAP" in codes
    assert bad_report["status"] == "DEGRADED"
    assert bad_report["score"] < 60


def test_phase1_sec_edgar_extracts_extended_financial_statements_and_roic():
    sample_facts = {
        "entityName": "Sample Corp",
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            {"form": "10-K", "fp": "FY", "end": "2024-12-31", "filed": "2025-02-10", "val": 100_000_000_000.0},
                            {"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-12", "val": 120_000_000_000.0},
                        ]
                    }
                },
                "GrossProfit": {"units": {"USD": [{"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-12", "val": 60_000_000_000.0}]}},
                "OperatingIncomeLoss": {"units": {"USD": [{"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-12", "val": 40_000_000_000.0}]}},
                "NetIncomeLoss": {
                    "units": {
                        "USD": [
                            {"form": "10-K", "fp": "FY", "end": "2024-12-31", "filed": "2025-02-10", "val": 25_000_000_000.0},
                            {"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-12", "val": 32_000_000_000.0},
                        ]
                    }
                },
                "Assets": {"units": {"USD": [{"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-12", "val": 250_000_000_000.0}]}},
                "Liabilities": {"units": {"USD": [{"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-12", "val": 110_000_000_000.0}]}},
                "StockholdersEquity": {"units": {"USD": [{"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-12", "val": 140_000_000_000.0}]}},
                "LongTermDebt": {"units": {"USD": [{"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-12", "val": 60_000_000_000.0}]}},
                "NetCashProvidedByUsedInOperatingActivities": {"units": {"USD": [{"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-12", "val": 45_000_000_000.0}]}},
                "PaymentsToAcquirePropertyPlantAndEquipment": {"units": {"USD": [{"form": "10-K", "fp": "FY", "end": "2025-12-31", "filed": "2026-02-12", "val": 10_000_000_000.0}]}},
            }
        },
    }
    parsed = parse_sec_companyfacts(sample_facts)
    assert parsed["net_income"] == 32_000_000_000.0
    assert parsed["operating_cash_flow"] == 45_000_000_000.0
    assert parsed["total_assets"] == 250_000_000_000.0
    assert parsed["total_liabilities"] == 110_000_000_000.0
    assert parsed["shareholders_equity"] == 140_000_000_000.0
    # NOPAT = 40B * 0.79 = 31.6B; Invested Capital = 140B + 60B = 200B -> ROIC = 0.158
    assert parsed["roic"] == pytest.approx(0.158, abs=1e-4)

    fund_audit = audit_fundamentals_snapshot(
        {
            **parsed,
            "market_cap": 1_000_000_000_000.0,
            "provenance": {"source": "sec_edgar", "quality_status": QualityStatus.DELAYED},
        }
    )
    assert fund_audit["populated_fields"] >= 10
    assert fund_audit["coverage_pct"] >= 50.0


def test_phase1_fred_macro_csv_parser_and_indicators():
    cpi_rows = ["DATE,CPIAUCSL"] + [
        f"2025-{m:02d}-01,{300.0 + m * 0.5:.2f}" for m in range(1, 13)
    ] + ["2026-01-01,310.00"]
    parsed_cpi = _parse_fred_csv_series("\n".join(cpi_rows))
    assert len(parsed_cpi) == 13
    assert parsed_cpi[-1] == ("2026-01-01", 310.0)

    series_map = {
        "CPIAUCSL": (parsed_cpi, "fred_public_csv"),
        "UNRATE": ([("2026-01-01", 4.1)], "fred_public_csv"),
        "PAYEMS": ([("2025-12-01", 159000.0), ("2026-01-01", 159185.0)], "fred_public_csv"),
        "FEDFUNDS": ([("2026-01-01", 4.33)], "fred_public_csv"),
    }
    with patch("data_gateway.openbb_providers._fetch_fred_series", side_effect=lambda sid, timeout=5.0: series_map[sid]):
        macro = fetch_fred_macro_indicators()
        assert macro["available"] is True
        assert macro["cpi_yoy_pct"] == pytest.approx(((310.0 - 300.5) / 300.5) * 100.0, abs=0.05)
        assert macro["unemployment_rate_pct"] == 4.1
        assert macro["nonfarm_payrolls_mom_k"] == 185.0
        assert macro["fed_funds_rate_pct"] == 4.33
        assert macro["source"] == "fred_public_csv"


def test_phase1_commercial_connectors_zero_key_guard_and_mocked_parsing(monkeypatch):
    ident = resolve_symbol_identity("NVDA")
    monkeypatch.delenv("POLYGON_API_KEY", raising=False)
    monkeypatch.delenv("FMP_API_KEY", raising=False)
    monkeypatch.delenv("ALPHA_VANTAGE_API_KEY", raising=False)

    assert supports_polygon(ident) is False
    assert supports_fmp(ident) is False
    assert supports_alpha_vantage(ident) is False

    # Verify catalog includes the 3 modular commercial connectors honestly marked unconfigured
    catalog_ids = {item["id"]: item["configured"] for item in get_provider_catalog()}
    assert "polygon" in catalog_ids and catalog_ids["polygon"] is False
    assert "fmp" in catalog_ids and catalog_ids["fmp"] is False
    assert "alpha_vantage" in catalog_ids and catalog_ids["alpha_vantage"] is False

    # Enable keys and verify parsing with mocked HTTP responses (zero live network calls)
    monkeypatch.setenv("POLYGON_API_KEY", "test_poly_key")
    monkeypatch.setenv("FMP_API_KEY", "test_fmp_key")
    monkeypatch.setenv("ALPHA_VANTAGE_API_KEY", "test_av_key")
    assert supports_polygon(ident) is True
    assert supports_fmp(ident) is True
    assert supports_alpha_vantage(ident) is True

    poly_resp = MagicMock(status_code=200)
    poly_resp.json.return_value = {
        "results": [{"t": 1764547200000, "o": 140.0, "h": 145.0, "l": 139.0, "c": 144.0, "v": 42000000}]
    }
    with patch("data_gateway.commercial_providers.requests.get", return_value=poly_resp):
        q = fetch_polygon_quote(ident)
        assert q["source"] == "polygon"
        assert q["price"] == 144.0
        bars_res = fetch_polygon_bars(ident, days_back=30, interval="1d")
        assert bars_res.source == "polygon"
        assert len(bars_res.bars) == 1

    fmp_resp = MagicMock(status_code=200)
    fmp_resp.json.return_value = [
        {"peRatioTTM": 35.2, "priceToBookRatioTTM": 28.4, "returnOnCapitalEmployedTTM": 0.41}
    ]
    with patch("data_gateway.commercial_providers.requests.get", return_value=fmp_resp):
        fmp_f = fetch_fmp_fundamentals(ident)
        assert fmp_f["pe_ttm"] == 35.2
        assert fmp_f["roic"] == 0.41

    av_resp = MagicMock(status_code=200)
    av_resp.json.return_value = {
        "Time Series (Daily)": {
            "2026-11-28": {
                "1. open": "140.0",
                "2. high": "146.0",
                "3. low": "139.0",
                "4. close": "145.0",
                "5. adjusted close": "145.0",
                "6. volume": "35000000",
            }
        }
    }
    with patch("data_gateway.commercial_providers.requests.get", return_value=av_resp):
        av_res = fetch_alpha_vantage_bars(ident)
        assert av_res.source == "alpha_vantage"
        assert len(av_res.bars) == 1


def test_phase1_us_candidate_pool_and_api_endpoints():
    # Backward compatibility of SCREENER_UNIVERSE (21) + new US_CANDIDATE (100+ S&P 500/NASDAQ 100)
    assert len(SCREENER_UNIVERSE) == 21
    assert len(US_CANDIDATE_UNIVERSE) >= 100
    assert "US_CANDIDATE" in MARKET_POOLS
    assert "AAPL" in US_CANDIDATE_UNIVERSE and "JPM" in US_CANDIDATE_UNIVERSE and "LLY" in US_CANDIDATE_UNIVERSE

    clean_bars = _make_clean_daily_bars(15, end_date=date.today())
    mock_quote = {
        "symbol": "AAPL",
        "canonical_symbol": "AAPL",
        "market": "us_equity",
        "market_timezone": "America/New_York",
        "price": 235.5,
        "source": "yahoo_v8",
        "quality_status": QualityStatus.EOD,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    mock_prov = {
        "canonical_symbol": "AAPL",
        "market": "us_equity",
        "timezone": "America/New_York",
        "source": "yahoo_v8",
        "quality_status": QualityStatus.EOD,
    }
    mock_fund = {
        "symbol": "AAPL",
        "market_cap": 3_500_000_000_000.0,
        "pe_ttm": 32.0,
        "roic": 0.45,
        "net_income": 95_000_000_000.0,
        "provenance": {"source": "yfinance+sec_edgar", "quality_status": QualityStatus.DELAYED},
    }

    client = TestClient(app)
    with (
        patch("data_gateway.gateway.gateway.get_quote", return_value=mock_quote),
        patch("data_gateway.gateway.gateway.get_bars_with_provenance", return_value=(clean_bars, mock_prov)),
        patch("data_gateway.gateway.gateway.get_fundamentals", return_value=mock_fund),
    ):
        # 1. Public read-only data quality endpoint
        r_dq = client.get("/api/market/data-quality/AAPL?period=1y&interval=1d")
        assert r_dq.status_code == 200
        body = r_dq.json()
        assert body["canonical_symbol"] == "AAPL"
        assert body["bars"]["anomaly_count"] == 0
        assert body["overall_status"] in ("HEALTHY", "WARN")
        assert body["quality_score"] >= 70

        # 2. Incremental sync endpoint (in local_research mode)
        r_sync = client.post(
            "/api/market/sync",
            json={"symbols": ["AAPL"], "period": "3mo", "refresh_fundamentals": True},
        )
        assert r_sync.status_code == 200
        s_body = r_sync.json()
        assert s_body["ok"] is True
        assert s_body["synced_count"] == 1
        assert s_body["total_anomalies"] == 0
        assert s_body["items"][0]["fundamentals_refreshed"] is True
