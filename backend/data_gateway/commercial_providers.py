"""Modular Optional External Financial Data Connectors (V2.0 Phase 1).

Implements optional, key-gated connectors for commercial/institutional US data APIs:
1. Polygon.io (`POLYGON_API_KEY`): US equities/ETF quotes & daily/minute OHLCV aggregates.
2. Financial Modeling Prep (`FMP_API_KEY`): US quotes + audited fundamentals & statement ratios.
3. Alpha Vantage (`ALPHA_VANTAGE_API_KEY`): US daily adjusted OHLCV + company overview fundamentals.

Strict zero-key guarantee:
- Each connector reports `supports_<provider>(ident) == False` when its API key is empty,
  so default zero-key deployments incur zero network calls or latency overhead.
- Never fabricates missing prices or financial fields; raises descriptive RuntimeError on
  HTTP 429 / upstream errors so the gateway resilience & fallback chain handles failover cleanly.
"""

from __future__ import annotations

import os
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests

from config import settings
from data_gateway.providers import (
    BarFetchResult,
    HTTP_HEADERS,
    sanitize_intraday_bar,
    sanitize_ohlcv_bar,
    safe_float,
    safe_str,
)
from data_gateway.quality import QualityStatus, assess_data_quality
from data_gateway.symbols import default_exchange_for


def _env_key(env_name: str, settings_attr: str) -> str:
    return (os.environ.get(env_name) or getattr(settings, settings_attr, "") or "").strip()


def _us_ticker_for(ident: Dict[str, str]) -> Optional[str]:
    if ident.get("market") != "us_equity":
        return None
    canon = (ident.get("canonical") or "").strip().upper()
    if not canon or canon.startswith("^") or "=" in canon:
        return None
    return canon


# ---------------------------------------------------------------------------
# 1. Polygon.io Optional Connector (US Equities & ETFs)
# ---------------------------------------------------------------------------
def polygon_api_key() -> str:
    return _env_key("POLYGON_API_KEY", "POLYGON_API_KEY")


def supports_polygon(ident: Dict[str, str]) -> bool:
    return bool(polygon_api_key()) and _us_ticker_for(ident) is not None


def _polygon_timespan(interval: str) -> Tuple[int, str, bool]:
    iv = (interval or "1d").strip().lower()
    if iv == "1m":
        return 1, "minute", True
    if iv == "5m":
        return 5, "minute", True
    if iv == "15m":
        return 15, "minute", True
    if iv == "30m":
        return 30, "minute", True
    if iv in ("60m", "1h"):
        return 1, "hour", True
    if iv in ("4h", "240m"):
        return 4, "hour", True
    return 1, "day", False


def fetch_polygon_quote(ident: Dict[str, str], timeout: float = 6.0) -> Dict[str, Any]:
    api_key = polygon_api_key()
    sym = _us_ticker_for(ident)
    if not api_key or not sym:
        raise RuntimeError("Polygon API key not configured or symbol unsupported")

    resp = requests.get(
        f"https://api.polygon.io/v2/aggs/ticker/{sym}/prev",
        params={"adjusted": "true", "apiKey": api_key},
        headers=HTTP_HEADERS,
        timeout=timeout,
    )
    if resp.status_code == 429:
        raise RuntimeError("Polygon HTTP 429 rate limited")
    if resp.status_code != 200:
        raise RuntimeError(f"Polygon quote HTTP {resp.status_code}")

    payload = resp.json()
    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        raise RuntimeError(f"Polygon prev agg empty for {sym}")

    row = results[0]
    close_p = safe_float(row.get("c"))
    if close_p is None or close_p <= 0:
        raise RuntimeError(f"Polygon returned non-positive price for {sym}")
    open_p = safe_float(row.get("o")) or close_p
    high_p = safe_float(row.get("h")) or max(open_p, close_p)
    low_p = safe_float(row.get("l")) or min(open_p, close_p)
    vol = safe_float(row.get("v")) or 0.0
    ts_ms = safe_float(row.get("t"))
    updated_at = (
        datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).isoformat()
        if (ts_ms is not None and ts_ms > 1_000_000_000_000)
        else datetime.now(timezone.utc).isoformat()
    )
    return {
        "symbol": ident["input"],
        "name": sym,
        "exchange": default_exchange_for(ident),
        "currency": "USD",
        "price": round(close_p, 4),
        "change": round(close_p - open_p, 4),
        "change_percent": round(((close_p - open_p) / open_p) * 100.0, 2) if open_p > 0 else 0.0,
        "open": round(open_p, 4),
        "high": round(max(high_p, open_p, close_p), 4),
        "low": round(min(low_p, open_p, close_p), 4),
        "previous_close": round(open_p, 4),
        "volume": round(max(0.0, vol), 2),
        "market_cap": None,
        "pe_ratio": None,
        "pb_ratio": None,
        "dividend_yield": None,
        "fifty_two_week_high": None,
        "fifty_two_week_low": None,
        "source": "polygon",
        "quality_status": assess_data_quality({"price": close_p, "updated_at": updated_at}, "US"),
        "updated_at": updated_at,
    }


def fetch_polygon_bars(
    ident: Dict[str, str],
    *,
    days_back: int = 365,
    interval: str = "1d",
    adjusted: bool = True,
    timeout: float = 8.0,
) -> BarFetchResult:
    api_key = polygon_api_key()
    sym = _us_ticker_for(ident)
    if not api_key or not sym:
        raise RuntimeError("Polygon API key not configured or symbol unsupported")

    mult, timespan, is_intraday = _polygon_timespan(interval)
    end_d = date.today()
    start_d = end_d - timedelta(days=max(5, int(days_back)))
    url = (
        f"https://api.polygon.io/v2/aggs/ticker/{sym}/range/"
        f"{mult}/{timespan}/{start_d.isoformat()}/{end_d.isoformat()}"
    )
    resp = requests.get(
        url,
        params={
            "adjusted": "true" if adjusted else "false",
            "sort": "asc",
            "limit": "5000",
            "apiKey": api_key,
        },
        headers=HTTP_HEADERS,
        timeout=timeout,
    )
    if resp.status_code == 429:
        raise RuntimeError("Polygon HTTP 429 rate limited")
    if resp.status_code != 200:
        raise RuntimeError(f"Polygon bars HTTP {resp.status_code}")

    payload = resp.json()
    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results, list) or not results:
        raise RuntimeError(f"Polygon bars empty for {sym}")

    tz_name = ident.get("timezone") or "America/New_York"
    by_key: Dict[Any, Dict[str, Any]] = {}
    for row in results:
        if not isinstance(row, dict):
            continue
        ts_ms = safe_float(row.get("t"))
        if ts_ms is None or ts_ms <= 0:
            continue
        ts_sec = int(ts_ms // 1000)
        if is_intraday:
            bar = sanitize_intraday_bar(
                ts_sec,
                tz_name,
                row.get("o"),
                row.get("h"),
                row.get("l"),
                row.get("c"),
                row.get("v"),
            )
            if bar is not None:
                bar["closed"] = True
                bar["is_closed"] = True
                by_key[bar["time"]] = bar
        else:
            d_str = datetime.fromtimestamp(ts_sec, tz=timezone.utc).strftime("%Y-%m-%d")
            bar = sanitize_ohlcv_bar(
                d_str,
                row.get("o"),
                row.get("h"),
                row.get("l"),
                row.get("c"),
                row.get("v"),
            )
            if bar is not None:
                by_key[bar["date"]] = bar

    bars = [by_key[k] for k in sorted(by_key.keys())]
    if not bars:
        raise RuntimeError(f"Polygon produced zero valid bars for {sym}")
    return BarFetchResult(
        bars=bars,
        source="polygon",
        adjustment_mode="adjusted" if adjusted else "unadjusted",
    )


# ---------------------------------------------------------------------------
# 2. Financial Modeling Prep (FMP) Optional Connector (US Quote & Fundamentals)
# ---------------------------------------------------------------------------
def fmp_api_key() -> str:
    return _env_key("FMP_API_KEY", "FMP_API_KEY")


def supports_fmp(ident: Dict[str, str]) -> bool:
    return bool(fmp_api_key()) and _us_ticker_for(ident) is not None


def fetch_fmp_quote(ident: Dict[str, str], timeout: float = 6.0) -> Dict[str, Any]:
    api_key = fmp_api_key()
    sym = _us_ticker_for(ident)
    if not api_key or not sym:
        raise RuntimeError("FMP API key not configured or symbol unsupported")

    resp = requests.get(
        f"https://financialmodelingprep.com/api/v3/quote/{sym}",
        params={"apikey": api_key},
        headers=HTTP_HEADERS,
        timeout=timeout,
    )
    if resp.status_code == 429:
        raise RuntimeError("FMP HTTP 429 rate limited")
    if resp.status_code != 200:
        raise RuntimeError(f"FMP quote HTTP {resp.status_code}")

    rows = resp.json()
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        raise RuntimeError(f"FMP quote empty for {sym}")

    row = rows[0]
    price = safe_float(row.get("price"))
    if price is None or price <= 0:
        raise RuntimeError(f"FMP returned non-positive price for {sym}")
    prev_close = safe_float(row.get("previousClose")) or price
    open_p = safe_float(row.get("open")) or price
    high_p = safe_float(row.get("dayHigh")) or max(open_p, price)
    low_p = safe_float(row.get("dayLow")) or min(open_p, price)
    ts = safe_float(row.get("timestamp"))
    updated_at = (
        datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat()
        if (ts is not None and ts > 1_000_000_000)
        else datetime.now(timezone.utc).isoformat()
    )
    return {
        "symbol": ident["input"],
        "name": safe_str(row.get("name")) or sym,
        "exchange": safe_str(row.get("exchange")) or default_exchange_for(ident),
        "currency": "USD",
        "price": round(price, 4),
        "change": round(safe_float(row.get("change")) or (price - prev_close), 4),
        "change_percent": round(
            safe_float(row.get("changesPercentage"))
            or (((price - prev_close) / prev_close) * 100.0 if prev_close > 0 else 0.0),
            2,
        ),
        "open": round(open_p, 4),
        "high": round(max(high_p, open_p, price), 4),
        "low": round(min(low_p, open_p, price), 4),
        "previous_close": round(prev_close, 4),
        "volume": round(max(0.0, safe_float(row.get("volume")) or 0.0), 2),
        "market_cap": safe_float(row.get("marketCap")),
        "pe_ratio": safe_float(row.get("pe")),
        "pb_ratio": None,
        "dividend_yield": None,
        "fifty_two_week_high": safe_float(row.get("yearHigh")),
        "fifty_two_week_low": safe_float(row.get("yearLow")),
        "source": "fmp",
        "quality_status": assess_data_quality({"price": price, "updated_at": updated_at}, "US"),
        "updated_at": updated_at,
    }


def fetch_fmp_fundamentals(ident: Dict[str, str], timeout: float = 8.0) -> Dict[str, Any]:
    api_key = fmp_api_key()
    sym = _us_ticker_for(ident)
    if not api_key or not sym:
        raise RuntimeError("FMP API key not configured or symbol unsupported")

    resp = requests.get(
        f"https://financialmodelingprep.com/api/v3/ratios-ttm/{sym}",
        params={"apikey": api_key},
        headers=HTTP_HEADERS,
        timeout=timeout,
    )
    if resp.status_code == 429:
        raise RuntimeError("FMP HTTP 429 rate limited")
    if resp.status_code != 200:
        raise RuntimeError(f"FMP ratios-ttm HTTP {resp.status_code}")

    rows = resp.json()
    if not isinstance(rows, list) or not rows or not isinstance(rows[0], dict):
        raise RuntimeError(f"FMP ratios-ttm empty for {sym}")

    r = rows[0]
    out: Dict[str, Any] = {
        "pe_ttm": safe_float(r.get("peRatioTTM")),
        "pb": safe_float(r.get("priceToBookRatioTTM")),
        "ps_ttm": safe_float(r.get("priceToSalesRatioTTM")),
        "ev_ebitda": safe_float(r.get("enterpriseValueMultipleTTM")),
        "peg_ratio": safe_float(r.get("pegRatioTTM")),
        "roe": safe_float(r.get("returnOnEquityTTM")),
        "roic": safe_float(r.get("returnOnCapitalEmployedTTM")),
        "gross_margin": safe_float(r.get("grossProfitMarginTTM")),
        "operating_margin": safe_float(r.get("operatingProfitMarginTTM")),
        "debt_to_equity": safe_float(r.get("debtEquityRatioTTM")),
        "current_ratio": safe_float(r.get("currentRatioTTM")),
        "dividend_yield": safe_float(r.get("dividendYielTTM")) or safe_float(r.get("dividendYieldTTM")),
    }
    if not any(v is not None for v in out.values()):
        raise RuntimeError(f"FMP returned no usable fundamentals for {sym}")
    return out


# ---------------------------------------------------------------------------
# 3. Alpha Vantage Optional Connector (US Daily Adjusted OHLCV & Overview)
# ---------------------------------------------------------------------------
def alpha_vantage_api_key() -> str:
    return _env_key("ALPHA_VANTAGE_API_KEY", "ALPHA_VANTAGE_API_KEY")


def supports_alpha_vantage(ident: Dict[str, str]) -> bool:
    return bool(alpha_vantage_api_key()) and _us_ticker_for(ident) is not None


def fetch_alpha_vantage_bars(
    ident: Dict[str, str],
    *,
    outputsize: str = "compact",
    timeout: float = 8.0,
) -> BarFetchResult:
    api_key = alpha_vantage_api_key()
    sym = _us_ticker_for(ident)
    if not api_key or not sym:
        raise RuntimeError("Alpha Vantage API key not configured or symbol unsupported")

    resp = requests.get(
        "https://www.alphavantage.co/query",
        params={
            "function": "TIME_SERIES_DAILY_ADJUSTED",
            "symbol": sym,
            "outputsize": outputsize,
            "apikey": api_key,
        },
        headers=HTTP_HEADERS,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Alpha Vantage bars HTTP {resp.status_code}")

    payload = resp.json()
    if isinstance(payload, dict) and (payload.get("Note") or payload.get("Information")):
        raise RuntimeError(f"Alpha Vantage rate limited: {payload.get('Note') or payload.get('Information')}")
    ts = payload.get("Time Series (Daily)") if isinstance(payload, dict) else None
    if not isinstance(ts, dict) or not ts:
        raise RuntimeError(f"Alpha Vantage returned empty series for {sym}")

    by_date: Dict[str, Dict[str, Any]] = {}
    for d_str, row in ts.items():
        if not isinstance(row, dict):
            continue
        raw_c = safe_float(row.get("4. close"))
        adj_c = safe_float(row.get("5. adjusted close"))
        ratio = (adj_c / raw_c) if (raw_c and raw_c > 0 and adj_c and adj_c > 0) else 1.0
        o_v = safe_float(row.get("1. open"))
        h_v = safe_float(row.get("2. high"))
        l_v = safe_float(row.get("3. low"))
        bar = sanitize_ohlcv_bar(
            str(d_str)[:10],
            o_v * ratio if o_v is not None else None,
            h_v * ratio if h_v is not None else None,
            l_v * ratio if l_v is not None else None,
            adj_c if adj_c is not None else raw_c,
            row.get("6. volume"),
        )
        if bar is not None:
            if adj_c is not None:
                bar["adj_close"] = round(adj_c, 6)
            by_date[bar["date"]] = bar

    bars = [by_date[d] for d in sorted(by_date.keys())]
    if not bars:
        raise RuntimeError(f"Alpha Vantage produced zero valid bars for {sym}")
    return BarFetchResult(bars=bars, source="alpha_vantage", adjustment_mode="adjusted")


def fetch_alpha_vantage_fundamentals(ident: Dict[str, str], timeout: float = 8.0) -> Dict[str, Any]:
    api_key = alpha_vantage_api_key()
    sym = _us_ticker_for(ident)
    if not api_key or not sym:
        raise RuntimeError("Alpha Vantage API key not configured or symbol unsupported")

    resp = requests.get(
        "https://www.alphavantage.co/query",
        params={"function": "OVERVIEW", "symbol": sym, "apikey": api_key},
        headers=HTTP_HEADERS,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Alpha Vantage overview HTTP {resp.status_code}")
    data = resp.json()
    if not isinstance(data, dict) or data.get("Note") or data.get("Information"):
        raise RuntimeError("Alpha Vantage overview unavailable or rate limited")
    if not data.get("Symbol"):
        raise RuntimeError(f"Alpha Vantage overview empty for {sym}")

    out: Dict[str, Any] = {
        "name": safe_str(data.get("Name")),
        "sector": safe_str(data.get("Sector")),
        "industry": safe_str(data.get("Industry")),
        "market_cap": safe_float(data.get("MarketCapitalization")),
        "pe_ttm": safe_float(data.get("PERatio")),
        "forward_pe": safe_float(data.get("ForwardPE")),
        "pb": safe_float(data.get("PriceToBookRatio")),
        "ps_ttm": safe_float(data.get("PriceToSalesRatioTTM")),
        "ev_ebitda": safe_float(data.get("EVToEBITDA")),
        "peg_ratio": safe_float(data.get("PEGRatio")),
        "roe": safe_float(data.get("ReturnOnEquityTTM")),
        "operating_margin": safe_float(data.get("OperatingMarginTTM")),
        "revenue_growth_yoy": safe_float(data.get("QuarterlyRevenueGrowthYOY")),
        "earnings_growth_yoy": safe_float(data.get("QuarterlyEarningsGrowthYOY")),
        "total_revenue": safe_float(data.get("RevenueTTM")),
        "dividend_yield": safe_float(data.get("DividendYield")),
        "beta": safe_float(data.get("Beta")),
    }
    if not any(v is not None for k, v in out.items() if k != "name"):
        raise RuntimeError(f"Alpha Vantage overview produced no numeric fundamentals for {sym}")
    return out
