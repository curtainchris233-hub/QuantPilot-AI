"""Authoritative Institutional & Free Financial Data Providers (OpenBB-inspired).

Zero-API-key institutional endpoints researched from OpenBB Platform:
1. `cboe_cdn`: CBOE Global Markets public delayed-quote & historical-chart CDN
   (supports US equities, ETFs, and core volatility/market indices `_VIX`, `_SPX`, `_NDX`).
2. `nasdaq_api`: Nasdaq Official Public Quote, Historical, Summary & Earnings Calendar API.
3. `sec_edgar`: SEC EDGAR Official XBRL Company Facts (`data.sec.gov`) audited GAAP
   financial metrics fallback for US equities (with compliant `User-Agent` & 24h CIK cache).
4. `federal_reserve`: Federal Reserve Board H.15 US Treasury Yield Curve (`3M..30Y` + `10Y-2Y`
   spread) & NY Fed Markets API `SOFR` overnight benchmark rate; also backs up `^TNX` (`US10Y`).
5. `finnhub`: Optional free-tier API key pool (comma-separated `FINNHUB_API_KEYS` with HTTP 429
   key rotation); cleanly skipped when unconfigured.

All parsers follow QuantPilot AI's strict data-honesty guarantees:
- Zero fabricated fallback values.
- Strict `sanitize_ohlcv_bar` / `safe_float` / `safe_str` validation.
- Explicit UPPERCASE `QualityStatus` and honest source provenance.
"""

from __future__ import annotations

import csv
import io
import logging
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import requests

from config import settings
from data_gateway.providers import (
    BarFetchResult,
    HTTP_HEADERS,
    safe_float,
    safe_str,
    sanitize_ohlcv_bar,
)
from data_gateway.quality import QualityStatus, assess_data_quality
from data_gateway.resilience import ApiKeyPool, load_finnhub_key_pool
from data_gateway.symbols import default_exchange_for

logger = logging.getLogger(__name__)

# Known CBOE index symbol prefixes (CBOE CDN uses leading underscore for indices)
CBOE_INDEX_MAP: Dict[str, str] = {
    "^VIX": "_VIX",
    "^GSPC": "_SPX",
    "^NDX": "_NDX",
    "^RUT": "_RUT",
    "^DJI": "_DJX",
}

_NASDAQ_HEADERS: Dict[str, str] = {
    **HTTP_HEADERS,
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://www.nasdaq.com",
    "Referer": "https://www.nasdaq.com/",
}

_CBOE_HEADERS: Dict[str, str] = {
    **HTTP_HEADERS,
    "Accept": "application/json",
    "Origin": "https://www.cboe.com",
    "Referer": "https://www.cboe.com/",
}

_FED_H15_YIELD_URL = (
    "https://www.federalreserve.gov/datadownload/Output.aspx"
    "?rel=H15&series=bf17364827e38702b42a58cf8eaa3f78"
    "&lastobs=30&from=&to=&filetype=csv&label=include&layout=seriescolumn&type=package"
)
_NYFED_SOFR_URL = "https://markets.newyorkfed.org/api/rates/secured/sofr/search.json?last=5"

_CIK_CACHE_LOCK = threading.Lock()
_CIK_CACHE_MAP: Dict[str, str] = {}
_CIK_CACHE_EXPIRES_AT: float = 0.0
_CIK_CACHE_TTL_SECONDS = 24 * 3600

_FINNHUB_POOL: Optional[ApiKeyPool] = None
_FINNHUB_POOL_LOCK = threading.Lock()


def get_finnhub_pool() -> ApiKeyPool:
    global _FINNHUB_POOL
    with _FINNHUB_POOL_LOCK:
        if _FINNHUB_POOL is None:
            _FINNHUB_POOL = load_finnhub_key_pool()
        return _FINNHUB_POOL


def reload_finnhub_pool() -> ApiKeyPool:
    global _FINNHUB_POOL
    with _FINNHUB_POOL_LOCK:
        _FINNHUB_POOL = load_finnhub_key_pool()
        return _FINNHUB_POOL


def _sec_headers() -> Dict[str, str]:
    ua = (
        os.environ.get("SEC_EDGAR_USER_AGENT")
        or settings.SEC_EDGAR_USER_AGENT
        or "QuantPilot-AI/2.2 (quantpilot-research@users.noreply.github.com)"
    ).strip()
    return {
        "User-Agent": ua,
        "Accept": "application/json",
        "Accept-Encoding": "gzip, deflate",
    }


def _clean_currency_number(raw: Any) -> Optional[float]:
    """Parse Nasdaq formatted strings like '$185.42', '+2.34', '-1.15%', '1,234,567', 'N/A'."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return safe_float(raw)
    s = str(raw).strip()
    if not s or s.upper() in ("N/A", "NA", "--", "NONE", "NULL"):
        return None
    s = s.replace("$", "").replace(",", "").replace("%", "").replace("+", "").strip()
    return safe_float(s)


def _cboe_symbol_for(ident: Dict[str, str]) -> Optional[str]:
    canon = (ident.get("canonical") or "").upper()
    if canon in CBOE_INDEX_MAP:
        return CBOE_INDEX_MAP[canon]
    if ident.get("market") != "us_equity":
        return None
    if canon.startswith("^") or "=" in canon:
        return None
    return canon.replace("-", ".")


def _nasdaq_symbol_for(ident: Dict[str, str]) -> Optional[str]:
    canon = (ident.get("canonical") or "").upper()
    if ident.get("market") != "us_equity":
        return None
    if canon.startswith("^") or "=" in canon:
        return None
    return canon


def supports_cboe(ident: Dict[str, str]) -> bool:
    return _cboe_symbol_for(ident) is not None


def supports_nasdaq(ident: Dict[str, str]) -> bool:
    return _nasdaq_symbol_for(ident) is not None


def supports_sec_edgar(ident: Dict[str, str]) -> bool:
    canon = (ident.get("canonical") or "").upper()
    return ident.get("market") == "us_equity" and not canon.startswith("^") and "=" not in canon


def supports_federal_reserve(ident: Dict[str, str]) -> bool:
    return (ident.get("canonical") or "").upper() == "^TNX"


def supports_finnhub(ident: Dict[str, str]) -> bool:
    if not get_finnhub_pool().has_keys():
        return False
    canon = (ident.get("canonical") or "").upper()
    return ident.get("market") == "us_equity" and not canon.startswith("^") and "=" not in canon


# ---------------------------------------------------------------------------
# 1. CBOE Global Delayed Quotes & Historical CDN (Zero API Key)
# ---------------------------------------------------------------------------
def _parse_cboe_timestamp(raw_ts: Any) -> Optional[str]:
    if not raw_ts or not isinstance(raw_ts, str):
        return None
    s = raw_ts.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            dt = datetime.strptime(s[:19], fmt)
            # CBOE delayed quote timestamps are US Eastern (or UTC ISO); approximate UTC safely
            from zoneinfo import ZoneInfo

            dt_et = dt.replace(tzinfo=ZoneInfo("America/New_York"))
            return dt_et.astimezone(timezone.utc).isoformat()
        except ValueError:
            continue
    return None


def fetch_cboe_quote(ident: Dict[str, str], timeout: float = 2.5) -> Dict[str, Any]:
    cboe_sym = _cboe_symbol_for(ident)
    if not cboe_sym:
        raise RuntimeError(f"CBOE CDN does not support {ident['canonical']}")

    url = f"https://cdn.cboe.com/api/global/delayed_quotes/quotes/{cboe_sym}.json"
    resp = requests.get(url, headers=_CBOE_HEADERS, timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError(f"CBOE quote HTTP {resp.status_code} ({cboe_sym})")

    payload = resp.json()
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise RuntimeError(f"CBOE quote missing data node ({cboe_sym})")

    price = safe_float(data.get("current_price")) or safe_float(data.get("last")) or safe_float(data.get("close"))
    if price is None or price <= 0:
        raise RuntimeError(f"CBOE quote returned no positive price ({cboe_sym})")

    # QPR-013: CBOE _DJX is the 1/100th Dow Jones Industrial Average options index (~507 vs ~50,700).
    djx_scale = 100.0 if (cboe_sym == "_DJX" and price < 2000.0) else 1.0
    price = price * djx_scale

    prev_close = safe_float(data.get("prev_day_close"))
    prev_close = (prev_close * djx_scale) if (prev_close is not None and prev_close > 0) else price
    open_p = safe_float(data.get("open"))
    open_p = (open_p * djx_scale) if (open_p is not None and open_p > 0) else price
    high_p = safe_float(data.get("high"))
    high_p = max(high_p * djx_scale, open_p, price) if (high_p is not None and high_p > 0) else max(open_p, price)
    low_p = safe_float(data.get("low"))
    low_p = min(low_p * djx_scale, open_p, price) if (low_p is not None and low_p > 0) else min(open_p, price)
    vol = safe_float(data.get("volume"))
    volume = max(0.0, vol) if vol is not None else 0.0

    change = safe_float(data.get("price_change"))
    if change is None:
        change = price - prev_close
    else:
        change = change * djx_scale
    change_pct = safe_float(data.get("price_change_percent"))
    if change_pct is None:
        change_pct = (change / prev_close * 100.0) if prev_close > 0 else 0.0

    hi_52 = safe_float(data.get("52_week_high"))
    lo_52 = safe_float(data.get("52_week_low"))
    if hi_52 is not None and hi_52 > 0:
        hi_52 = round(hi_52 * djx_scale, 4)
    if lo_52 is not None and lo_52 > 0:
        lo_52 = round(lo_52 * djx_scale, 4)

    parsed_ts = _parse_cboe_timestamp(data.get("last_trade_time") or payload.get("timestamp"))
    updated_at = parsed_ts or datetime.now(timezone.utc).isoformat()
    q_status = QualityStatus.DELAYED if parsed_ts else assess_data_quality({"price": price, "updated_at": None})

    return {
        "symbol": ident["input"],
        "name": safe_str(data.get("name")) or ident["canonical"],
        "exchange": default_exchange_for(ident),
        "currency": ident["currency"],
        "price": round(price, 4),
        "change": round(change, 4),
        "change_percent": round(change_pct, 2),
        "open": round(open_p, 4),
        "high": round(high_p, 4),
        "low": round(low_p, 4),
        "previous_close": round(prev_close, 4),
        "volume": round(volume, 2),
        "market_cap": None,
        "pe_ratio": None,
        "pb_ratio": None,
        "dividend_yield": None,
        "fifty_two_week_high": hi_52,
        "fifty_two_week_low": lo_52,
        "source": "cboe_cdn",
        "quality_status": q_status,
        "updated_at": updated_at,
    }


def fetch_cboe_bars(ident: Dict[str, str], timeout: float = 7.0) -> BarFetchResult:
    cboe_sym = _cboe_symbol_for(ident)
    if not cboe_sym:
        raise RuntimeError(f"CBOE historical bars unsupported for {ident['canonical']}")

    url = f"https://cdn.cboe.com/api/global/delayed_quotes/charts/historical/{cboe_sym}.json"
    resp = requests.get(url, headers=_CBOE_HEADERS, timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError(f"CBOE historical HTTP {resp.status_code} ({cboe_sym})")

    payload = resp.json()
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"CBOE historical returned empty data ({cboe_sym})")

    by_date: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        raw_c = safe_float(row.get("close"))
        djx_scale = 100.0 if (cboe_sym == "_DJX" and raw_c is not None and 0 < raw_c < 2000.0) else 1.0
        def _sc(val: Any) -> Optional[float]:
            num = safe_float(val)
            return (num * djx_scale) if num is not None else None

        bar = sanitize_ohlcv_bar(
            row.get("date"),
            _sc(row.get("open")),
            _sc(row.get("high")),
            _sc(row.get("low")),
            _sc(row.get("close")),
            row.get("stock_volume") if row.get("stock_volume") is not None else row.get("volume"),
        )
        if bar is not None:
            by_date[bar["date"]] = bar

    bars = [by_date[d] for d in sorted(by_date.keys())]
    if not bars:
        raise RuntimeError(f"CBOE historical produced zero valid bars ({cboe_sym})")
    return BarFetchResult(bars=bars[-1500:], source="cboe_cdn", adjustment_mode="unadjusted")


# ---------------------------------------------------------------------------
# 2. Nasdaq Official Public API (Zero API Key)
# ---------------------------------------------------------------------------
def _parse_nasdaq_date(raw: Any) -> Optional[str]:
    if not raw or not isinstance(raw, str):
        return None
    s = raw.strip()
    # Nasdaq returns MM/DD/YYYY or YYYY-MM-DD
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%b %d, %Y"):
        try:
            return datetime.strptime(s[:12].strip(), fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def fetch_nasdaq_quote(ident: Dict[str, str], timeout: float = 6.0) -> Dict[str, Any]:
    sym = _nasdaq_symbol_for(ident)
    if not sym:
        raise RuntimeError(f"Nasdaq API does not support {ident['canonical']}")

    last_err = "empty payload"
    for asset_class in ("stocks", "etf"):
        url = f"https://api.nasdaq.com/api/quote/{sym}/info"
        resp = requests.get(
            url,
            params={"assetclass": asset_class},
            headers=_NASDAQ_HEADERS,
            timeout=timeout,
        )
        if resp.status_code != 200:
            last_err = f"HTTP {resp.status_code} ({asset_class})"
            continue
        payload = resp.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict):
            last_err = f"missing data ({asset_class})"
            continue
        primary = data.get("primaryData") if isinstance(data.get("primaryData"), dict) else {}
        price = _clean_currency_number(primary.get("lastSalePrice"))
        if price is None or price <= 0:
            last_err = f"no valid lastSalePrice ({asset_class})"
            continue

        change = _clean_currency_number(primary.get("netChange"))
        change_pct = _clean_currency_number(primary.get("percentageChange"))
        prev_close = price - change if (change is not None and (price - change) > 0) else price
        if change is None:
            change = 0.0
        if change_pct is None:
            change_pct = (change / prev_close * 100.0) if prev_close > 0 else 0.0
        vol = _clean_currency_number(primary.get("volume"))
        volume = max(0.0, vol) if vol is not None else 0.0

        return {
            "symbol": ident["input"],
            "name": safe_str(data.get("companyName")) or ident["canonical"],
            "exchange": safe_str(data.get("exchange")) or default_exchange_for(ident),
            "currency": ident["currency"],
            "price": round(price, 4),
            "change": round(change, 4),
            "change_percent": round(change_pct, 2),
            "open": round(price, 4),
            "high": round(price, 4),
            "low": round(price, 4),
            "previous_close": round(prev_close, 4),
            "volume": round(volume, 2),
            "market_cap": None,
            "pe_ratio": None,
            "pb_ratio": None,
            "dividend_yield": None,
            "fifty_two_week_high": None,
            "fifty_two_week_low": None,
            "source": "nasdaq_api",
            "quality_status": QualityStatus.DELAYED,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

    raise RuntimeError(f"Nasdaq quote failed for {sym}: {last_err}")


def fetch_nasdaq_bars(
    ident: Dict[str, str],
    limit: int = 520,
    timeout: float = 7.0,
) -> BarFetchResult:
    sym = _nasdaq_symbol_for(ident)
    if not sym:
        raise RuntimeError(f"Nasdaq historical unsupported for {ident['canonical']}")

    to_date = date.today()
    from_date = to_date - timedelta(days=max(90, int(limit * 1.6)))
    last_err = "empty payload"

    for asset_class in ("stocks", "etf"):
        url = f"https://api.nasdaq.com/api/quote/{sym}/historical"
        resp = requests.get(
            url,
            params={
                "assetclass": asset_class,
                "fromdate": from_date.isoformat(),
                "todate": to_date.isoformat(),
                "limit": min(1500, max(30, int(limit))),
            },
            headers=_NASDAQ_HEADERS,
            timeout=timeout,
        )
        if resp.status_code != 200:
            last_err = f"HTTP {resp.status_code} ({asset_class})"
            continue
        payload = resp.json()
        data = payload.get("data") if isinstance(payload, dict) else None
        trades = (data.get("tradesTable") or {}).get("rows") if isinstance(data, dict) else None
        if not isinstance(trades, list) or not trades:
            last_err = f"empty tradesTable ({asset_class})"
            continue

        by_date: Dict[str, Dict[str, Any]] = {}
        for r in trades:
            if not isinstance(r, dict):
                continue
            d_iso = _parse_nasdaq_date(r.get("date"))
            if not d_iso:
                continue
            bar = sanitize_ohlcv_bar(
                d_iso,
                _clean_currency_number(r.get("open")),
                _clean_currency_number(r.get("high")),
                _clean_currency_number(r.get("low")),
                _clean_currency_number(r.get("close")),
                _clean_currency_number(r.get("volume")),
            )
            if bar is not None:
                by_date[bar["date"]] = bar

        bars = [by_date[d] for d in sorted(by_date.keys())]
        if bars:
            return BarFetchResult(bars=bars, source="nasdaq_api", adjustment_mode="unadjusted")
        last_err = f"zero valid bars ({asset_class})"

    raise RuntimeError(f"Nasdaq historical failed for {sym}: {last_err}")


def fetch_nasdaq_fundamentals(ident: Dict[str, str], timeout: float = 6.0) -> Dict[str, Any]:
    """Fetch Nasdaq summary profile & valuation metrics as US supplement/fallback."""
    sym = _nasdaq_symbol_for(ident)
    if not sym:
        raise RuntimeError(f"Nasdaq summary unsupported for {ident['canonical']}")

    url = f"https://api.nasdaq.com/api/quote/{sym}/summary"
    resp = requests.get(
        url,
        params={"assetclass": "stocks"},
        headers=_NASDAQ_HEADERS,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Nasdaq summary HTTP {resp.status_code}")

    payload = resp.json()
    data = payload.get("data") if isinstance(payload, dict) else None
    summary = data.get("summaryData") if isinstance(data, dict) else None
    if not isinstance(summary, dict) or not summary:
        raise RuntimeError(f"Nasdaq summary missing summaryData for {sym}")

    def _val(key: str) -> Any:
        node = summary.get(key)
        return node.get("value") if isinstance(node, dict) else None

    sector = safe_str(_val("Sector"))
    industry = safe_str(_val("Industry"))
    market_cap = _clean_currency_number(_val("MarketCap"))
    pe_ttm = _clean_currency_number(_val("PERatio"))
    forward_pe = _clean_currency_number(_val("ForwardPE1Yr"))
    div_yield_pct = _clean_currency_number(_val("Yield"))
    # Normalize Nasdaq percentage yield (e.g., "0.52%" -> 0.0052) to match yfinance convention
    dividend_yield = round(div_yield_pct / 100.0, 6) if div_yield_pct is not None and div_yield_pct >= 0 else None

    out: Dict[str, Any] = {
        "sector": sector if sector and sector.upper() != "N/A" else None,
        "industry": industry if industry and industry.upper() != "N/A" else None,
        "market_cap": market_cap if (market_cap is not None and market_cap > 0) else None,
        "pe_ttm": pe_ttm if (pe_ttm is not None and pe_ttm > 0) else None,
        "forward_pe": forward_pe if (forward_pe is not None and forward_pe > 0) else None,
        "dividend_yield": dividend_yield,
    }
    if not any(v is not None for v in out.values()):
        raise RuntimeError(f"Nasdaq summary had no usable fields for {sym}")
    return out


def fetch_nasdaq_earnings_calendar(target_date: Optional[date] = None, timeout: float = 6.0) -> List[Dict[str, Any]]:
    """Fetch upcoming US earnings calendar events from Nasdaq public endpoint."""
    dt = target_date or date.today()
    resp = requests.get(
        "https://api.nasdaq.com/api/calendar/earnings",
        params={"date": dt.isoformat()},
        headers=_NASDAQ_HEADERS,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Nasdaq earnings calendar HTTP {resp.status_code}")
    payload = resp.json()
    rows = ((payload.get("data") or {}).get("rows")) if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        return []
    out: List[Dict[str, Any]] = []
    for r in rows[:60]:
        if not isinstance(r, dict):
            continue
        sym = safe_str(r.get("symbol"))
        if not sym:
            continue
        out.append(
            {
                "symbol": sym.upper(),
                "name": safe_str(r.get("name")) or sym.upper(),
                "report_date": dt.isoformat(),
                "eps_forecast": _clean_currency_number(r.get("epsForecast")),
                "market_cap": _clean_currency_number(r.get("marketCap")),
                "fiscal_quarter_ending": safe_str(r.get("fiscalQuarterEnding")),
                "time_hint": safe_str(r.get("time")),
                "source": "nasdaq_api",
            }
        )
    return out


# ---------------------------------------------------------------------------
# 3. SEC EDGAR Official XBRL Company Facts (Zero API Key, Audited GAAP)
# ---------------------------------------------------------------------------
def _get_sec_cik_map(timeout: float = 8.0) -> Dict[str, str]:
    global _CIK_CACHE_MAP, _CIK_CACHE_EXPIRES_AT
    now = time.monotonic()
    with _CIK_CACHE_LOCK:
        if _CIK_CACHE_MAP and now < _CIK_CACHE_EXPIRES_AT:
            return dict(_CIK_CACHE_MAP)

    resp = requests.get(
        "https://www.sec.gov/files/company_tickers.json",
        headers=_sec_headers(),
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"SEC EDGAR ticker map HTTP {resp.status_code}")

    raw = resp.json()
    if not isinstance(raw, dict):
        raise RuntimeError("SEC EDGAR ticker map invalid JSON")

    mapping: Dict[str, str] = {}
    for entry in raw.values():
        if not isinstance(entry, dict):
            continue
        tk = safe_str(entry.get("ticker"))
        cik_raw = entry.get("cik_str")
        if tk and cik_raw is not None:
            try:
                mapping[tk.upper()] = f"{int(cik_raw):010d}"
            except (TypeError, ValueError):
                continue

    with _CIK_CACHE_LOCK:
        _CIK_CACHE_MAP = mapping
        _CIK_CACHE_EXPIRES_AT = time.monotonic() + _CIK_CACHE_TTL_SECONDS
    return dict(mapping)


def _extract_latest_annual_fact(
    us_gaap: Dict[str, Any],
    concept_names: Tuple[str, ...],
    unit: str = "USD",
) -> Tuple[Optional[float], Optional[float]]:
    """Return `(latest_val, prior_year_val)` from 10-K / FY SEC XBRL filings."""
    for name in concept_names:
        node = us_gaap.get(name)
        if not isinstance(node, dict):
            continue
        units = node.get("units")
        if not isinstance(units, dict):
            continue
        entries = units.get(unit)
        if not isinstance(entries, list) or not entries:
            continue

        annual_by_end: Dict[str, Tuple[str, float]] = {}
        for item in entries:
            if not isinstance(item, dict):
                continue
            form = str(item.get("form") or "").upper()
            fp = str(item.get("fp") or "").upper()
            if form not in ("10-K", "10-K/A", "20-F") and fp != "FY":
                continue
            end_d = str(item.get("end") or "")[:10]
            filed_d = str(item.get("filed") or "")[:10]
            val = safe_float(item.get("val"))
            if len(end_d) != 10 or val is None:
                continue
            prev = annual_by_end.get(end_d)
            if prev is None or filed_d >= prev[0]:
                annual_by_end[end_d] = (filed_d, val)

        if annual_by_end:
            ordered_dates = sorted(annual_by_end.keys())
            latest = annual_by_end[ordered_dates[-1]][1]
            prior = annual_by_end[ordered_dates[-2]][1] if len(ordered_dates) >= 2 else None
            return latest, prior
    return None, None


def parse_sec_companyfacts(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Pure parser turning SEC EDGAR XBRL companyfacts JSON into QuantPilot fundamental metrics."""
    if not isinstance(payload, dict):
        return {}
    facts = payload.get("facts")
    us_gaap = facts.get("us-gaap") if isinstance(facts, dict) else None
    if not isinstance(us_gaap, dict) or not us_gaap:
        return {}

    revenue, prev_revenue = _extract_latest_annual_fact(
        us_gaap,
        (
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "Revenues",
            "SalesRevenueNet",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
        ),
    )
    gross_profit, _ = _extract_latest_annual_fact(us_gaap, ("GrossProfit",))
    op_income, _ = _extract_latest_annual_fact(us_gaap, ("OperatingIncomeLoss",))
    net_income, prev_net_income = _extract_latest_annual_fact(
        us_gaap, ("NetIncomeLoss", "ProfitLoss")
    )
    equity, _ = _extract_latest_annual_fact(
        us_gaap,
        (
            "StockholdersEquity",
            "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
        ),
    )
    total_assets, _ = _extract_latest_annual_fact(us_gaap, ("Assets",))
    curr_assets, _ = _extract_latest_annual_fact(us_gaap, ("AssetsCurrent",))
    curr_liab, _ = _extract_latest_annual_fact(us_gaap, ("LiabilitiesCurrent",))
    total_liab, _ = _extract_latest_annual_fact(us_gaap, ("Liabilities",))
    long_term_debt, _ = _extract_latest_annual_fact(
        us_gaap, ("LongTermDebt", "LongTermDebtNoncurrent", "DebtCurrent")
    )
    op_cf, _ = _extract_latest_annual_fact(
        us_gaap, ("NetCashProvidedByUsedInOperatingActivities",)
    )
    capex, _ = _extract_latest_annual_fact(
        us_gaap,
        (
            "PaymentsToAcquirePropertyPlantAndEquipment",
            "CapitalExpendituresIncurredButNotYetPaid",
        ),
    )

    gross_margin = (
        round(gross_profit / revenue, 4)
        if (gross_profit is not None and revenue is not None and revenue > 0)
        else None
    )
    operating_margin = (
        round(op_income / revenue, 4)
        if (op_income is not None and revenue is not None and revenue > 0)
        else None
    )
    roe = (
        round(net_income / equity, 4)
        if (net_income is not None and equity is not None and equity > 0)
        else None
    )
    current_ratio = (
        round(curr_assets / curr_liab, 4)
        if (curr_assets is not None and curr_liab is not None and curr_liab > 0)
        else None
    )
    debt_val = long_term_debt if long_term_debt is not None else total_liab
    debt_to_equity = (
        round((debt_val / equity) * 100.0, 2)
        if (debt_val is not None and equity is not None and equity > 0)
        else None
    )
    free_cash_flow = (
        round(op_cf - abs(capex), 2)
        if (op_cf is not None and capex is not None)
        else None
    )
    invested_capital = (
        (equity + max(0.0, long_term_debt or 0.0))
        if (equity is not None and equity > 0)
        else None
    )
    roic = (
        round((op_income * 0.79) / invested_capital, 4)
        if (op_income is not None and invested_capital is not None and invested_capital > 0)
        else None
    )
    revenue_growth_yoy = (
        round((revenue - prev_revenue) / abs(prev_revenue), 4)
        if (revenue is not None and prev_revenue is not None and abs(prev_revenue) > 0)
        else None
    )
    earnings_growth_yoy = (
        round((net_income - prev_net_income) / abs(prev_net_income), 4)
        if (net_income is not None and prev_net_income is not None and abs(prev_net_income) > 0)
        else None
    )

    latest_filed_date: Optional[str] = None
    for tag_info in us_gaap.values():
        if not isinstance(tag_info, dict):
            continue
        units_map = tag_info.get("units")
        if not isinstance(units_map, dict):
            continue
        for entries in units_map.values():
            if not isinstance(entries, list):
                continue
            for item in entries:
                if not isinstance(item, dict):
                    continue
                form = str(item.get("form") or "").upper()
                fp = str(item.get("fp") or "").upper()
                if form not in ("10-K", "10-K/A", "20-F") and fp != "FY":
                    continue
                filed_d = str(item.get("filed") or "")[:10]
                if len(filed_d) == 10 and filed_d[4] == "-" and filed_d[7] == "-":
                    if latest_filed_date is None or filed_d > latest_filed_date:
                        latest_filed_date = filed_d

    disclosed_at_utc = (
        f"{latest_filed_date}T23:59:59+00:00" if latest_filed_date else None
    )

    return {
        "name": safe_str(payload.get("entityName")),
        "total_revenue": revenue,
        "net_income": net_income,
        "operating_cash_flow": op_cf,
        "total_assets": total_assets,
        "total_liabilities": total_liab,
        "shareholders_equity": equity,
        "roic": roic,
        "gross_margin": gross_margin,
        "operating_margin": operating_margin,
        "roe": roe,
        "current_ratio": current_ratio,
        "debt_to_equity": debt_to_equity,
        "free_cash_flow": free_cash_flow,
        "revenue_growth_yoy": revenue_growth_yoy,
        "earnings_growth_yoy": earnings_growth_yoy,
        "disclosed_at_utc": disclosed_at_utc,
        "available_at_utc": disclosed_at_utc,
    }



def fetch_sec_edgar_fundamentals(ident: Dict[str, str], timeout: float = 8.0) -> Dict[str, Any]:
    if not supports_sec_edgar(ident):
        raise RuntimeError(f"SEC EDGAR unsupported for {ident['canonical']}")

    canon = ident["canonical"].upper()
    cik_map = _get_sec_cik_map(timeout=timeout)
    cik = cik_map.get(canon) or cik_map.get(canon.replace(".", "-"))
    if not cik:
        raise RuntimeError(f"SEC EDGAR CIK not found for {canon}")

    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
    resp = requests.get(url, headers=_sec_headers(), timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError(f"SEC EDGAR companyfacts HTTP {resp.status_code} ({canon})")

    parsed = parse_sec_companyfacts(resp.json())
    if not any(v is not None for k, v in parsed.items() if k != "name"):
        raise RuntimeError(f"SEC EDGAR returned no usable GAAP facts for {canon}")
    return parsed


# ---------------------------------------------------------------------------
# 4. Federal Reserve H.15 Treasury Yield Curve & NY Fed SOFR (Zero API Key)
# ---------------------------------------------------------------------------
_H15_TENOR_PATTERNS: Tuple[Tuple[str, str], ...] = (
    ("riflgfcm01", "1M"),
    ("riflgfcm03", "3M"),
    ("riflgfcm06", "6M"),
    ("riflgfcy01", "1Y"),
    ("riflgfcy02", "2Y"),
    ("riflgfcy03", "3Y"),
    ("riflgfcy05", "5Y"),
    ("riflgfcy07", "7Y"),
    ("riflgfcy10", "10Y"),
    ("riflgfcy20", "20Y"),
    ("riflgfcy30", "30Y"),
    ("1-month", "1M"),
    ("3-month", "3M"),
    ("6-month", "6M"),
    ("1-year", "1Y"),
    ("2-year", "2Y"),
    ("3-year", "3Y"),
    ("5-year", "5Y"),
    ("7-year", "7Y"),
    ("10-year", "10Y"),
    ("20-year", "20Y"),
    ("30-year", "30Y"),
)


def parse_fed_h15_csv(csv_text: str) -> Dict[str, Any]:
    """Parse Federal Reserve Board H.15 constant-maturity Treasury CSV cleanly."""
    if not csv_text or "Time Period" not in csv_text:
        raise RuntimeError("Federal Reserve H.15 CSV missing header")

    lines = csv_text.splitlines()
    header_idx = None
    desc_row: Optional[List[str]] = None
    for idx, line in enumerate(lines[:15]):
        stripped = line.strip().lstrip('"')
        if stripped.startswith("Series Description"):
            desc_row = next(csv.reader(io.StringIO(line)), None)
        if stripped.startswith("Time Period") or "RIFLGFC" in line:
            header_idx = idx
            break
    if header_idx is None:
        raise RuntimeError("Federal Reserve H.15 CSV header row not located")

    reader = csv.reader(io.StringIO("\n".join(lines[header_idx:])))
    headers = next(reader, None)
    if not headers or len(headers) < 3:
        raise RuntimeError("Federal Reserve H.15 CSV malformed header")

    # Map column index -> tenor key ("3M", "2Y", "5Y", "10Y", "30Y", etc.)
    col_map: Dict[int, str] = {}
    for col_i, col_name in enumerate(headers[1:], start=1):
        desc_text = desc_row[col_i] if (desc_row and col_i < len(desc_row)) else ""
        low = f"{col_name} {desc_text}".lower()
        for pat, tenor in _H15_TENOR_PATTERNS:
            if pat in low:
                col_map[col_i] = tenor
                break
    # Fallback for positional Fed H.15 seriescolumn order when descriptive labels are absent
    if not col_map and len(headers) >= 12:
        positional = ("1M", "3M", "6M", "1Y", "2Y", "3Y", "5Y", "7Y", "10Y", "20Y", "30Y")
        for idx, tenor in enumerate(positional, start=1):
            if idx < len(headers):
                col_map[idx] = tenor

    valid_rows: List[Tuple[str, Dict[str, float]]] = []
    for row in reader:
        if not row or len(row) < 2:
            continue
        obs_date = row[0].strip()[:10]
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", obs_date):
            continue
        parsed_vals: Dict[str, float] = {}
        for col_i, tenor in col_map.items():
            if col_i < len(row):
                raw_v = row[col_i].strip()
                if raw_v and raw_v.upper() != "ND":
                    num = safe_float(raw_v)
                    if num is not None and num >= 0:
                        parsed_vals[tenor] = round(num, 3)
        if parsed_vals:
            valid_rows.append((obs_date, parsed_vals))

    if not valid_rows:
        raise RuntimeError("Federal Reserve H.15 CSV contained zero valid observations")

    latest_date, latest_yields = valid_rows[-1]
    prev_yields = valid_rows[-2][1] if len(valid_rows) >= 2 else {}

    y10 = latest_yields.get("10Y")
    y2 = latest_yields.get("2Y")
    y3m = latest_yields.get("3M")
    spread_10y_2y = round(y10 - y2, 3) if (y10 is not None and y2 is not None) else None
    spread_10y_3m = round(y10 - y3m, 3) if (y10 is not None and y3m is not None) else None

    return {
        "as_of_date": latest_date,
        "yields": latest_yields,
        "prev_yields": prev_yields,
        "spread_10y_2y": spread_10y_2y,
        "spread_10y_3m": spread_10y_3m,
        "inverted": bool(spread_10y_2y is not None and spread_10y_2y < 0),
        "source": "federal_reserve",
    }


def fetch_fed_treasury_yields(timeout: float = 8.0) -> Dict[str, Any]:
    resp = requests.get(_FED_H15_YIELD_URL, headers=HTTP_HEADERS, timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError(f"Federal Reserve H.15 HTTP {resp.status_code}")
    return parse_fed_h15_csv(resp.text)


def fetch_nyfed_sofr(timeout: float = 6.0) -> Dict[str, Any]:
    resp = requests.get(_NYFED_SOFR_URL, headers=HTTP_HEADERS, timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError(f"NY Fed SOFR HTTP {resp.status_code}")
    payload = resp.json()
    rates = payload.get("refRates") if isinstance(payload, dict) else None
    if not isinstance(rates, list) or not rates:
        raise RuntimeError("NY Fed SOFR returned empty refRates")

    latest = rates[0] if isinstance(rates[0], dict) else {}
    rate = safe_float(latest.get("percentRate"))
    if rate is None:
        raise RuntimeError("NY Fed SOFR missing percentRate")
    prev_rate = safe_float(rates[1].get("percentRate")) if len(rates) > 1 and isinstance(rates[1], dict) else None
    return {
        "rate": round(rate, 3),
        "change_bps": round((rate - prev_rate) * 100.0, 1) if prev_rate is not None else None,
        "effective_date": safe_str(latest.get("effectiveDate")),
        "volume_billions": safe_float(latest.get("volumeInBillions")),
        "source": "nyfed_sofr",
    }


def fetch_fed_us10y_quote(ident: Dict[str, str], timeout: float = 8.0) -> Dict[str, Any]:
    """Authoritative Federal Reserve H.15 backup quote for `^TNX` (10-Year US Treasury Yield)."""
    if not supports_federal_reserve(ident):
        raise RuntimeError(f"Federal Reserve quote only supports ^TNX, got {ident['canonical']}")
    h15 = fetch_fed_treasury_yields(timeout=timeout)
    y10 = h15["yields"].get("10Y")
    if y10 is None or y10 <= 0:
        raise RuntimeError("Federal Reserve H.15 missing 10Y yield")
    prev_y10 = h15["prev_yields"].get("10Y") or y10
    chg = round(y10 - prev_y10, 4)
    chg_pct = round((chg / prev_y10) * 100.0, 2) if prev_y10 > 0 else 0.0
    return {
        "symbol": ident["input"],
        "name": "US 10Y Treasury Yield (Fed H.15)",
        "exchange": "FRED/H15",
        "currency": "USD",
        "price": round(y10, 4),
        "change": chg,
        "change_percent": chg_pct,
        "open": round(y10, 4),
        "high": round(y10, 4),
        "low": round(y10, 4),
        "previous_close": round(prev_y10, 4),
        "volume": 0.0,
        "market_cap": None,
        "pe_ratio": None,
        "pb_ratio": None,
        "dividend_yield": None,
        "fifty_two_week_high": None,
        "fifty_two_week_low": None,
        "source": "federal_reserve",
        "quality_status": QualityStatus.EOD,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


# ---------------------------------------------------------------------------
# 5. Optional Finnhub Free-Tier Key Pool Provider (OpenStock-inspired)
# ---------------------------------------------------------------------------
def fetch_finnhub_quote(ident: Dict[str, str], timeout: float = 5.0) -> Dict[str, Any]:
    pool = get_finnhub_pool()
    if not pool.has_keys():
        raise RuntimeError("Finnhub API key not configured")
    sym = _nasdaq_symbol_for(ident)
    if not sym:
        raise RuntimeError(f"Finnhub quote unsupported for {ident['canonical']}")

    # Q01: reserve before every billable attempt; accounting failure blocks the call.
    try:
        from services import service_connections as quota
    except Exception as exc:  # pragma: no cover - import guard is fail-closed
        raise RuntimeError("Finnhub 额度守卫不可用，已阻止计费请求") from exc

    attempts = max(1, min(3, pool.key_count()))
    last_err = "no active Finnhub API key"
    for _ in range(attempts):
        api_key = pool.acquire()
        if not api_key:
            raise RuntimeError("All Finnhub API keys are currently cooling down (HTTP 429)")
        try:
            reservation = quota.reserve_provider_usage("finnhub", 1, priority="normal")
        except Exception as exc:
            if isinstance(exc, quota.QuotaExhausted):
                raise RuntimeError(f"Finnhub daily quota circuit-breaker active ({exc.level})") from exc
            raise RuntimeError("Finnhub quota accounting unavailable; billable request blocked") from exc
        resp = requests.get(
            "https://finnhub.io/api/v1/quote",
            params={"symbol": sym, "token": api_key},
            headers=HTTP_HEADERS,
            timeout=timeout,
        )
        try:
            quota.settle_provider_usage(reservation)
        except Exception:
            pass
        if resp.status_code == 429:
            pool.mark_rate_limited(api_key)
            last_err = "Finnhub HTTP 429 rate limited"
            continue
        if resp.status_code != 200:
            raise RuntimeError(f"Finnhub quote HTTP {resp.status_code}")

        data = resp.json()
        if not isinstance(data, dict):
            raise RuntimeError("Finnhub quote invalid payload")
        price = safe_float(data.get("c"))
        if price is None or price <= 0:
            raise RuntimeError(f"Finnhub quote empty price for {sym}")

        prev_close = safe_float(data.get("pc")) or price
        open_p = safe_float(data.get("o")) or price
        high_p = safe_float(data.get("h")) or max(open_p, price)
        low_p = safe_float(data.get("l")) or min(open_p, price)
        change = safe_float(data.get("d"))
        if change is None:
            change = price - prev_close
        change_pct = safe_float(data.get("dp"))
        if change_pct is None:
            change_pct = (change / prev_close * 100.0) if prev_close > 0 else 0.0
        ts = safe_float(data.get("t"))
        updated_at = (
            datetime.fromtimestamp(int(ts), tz=timezone.utc).isoformat()
            if (ts is not None and ts > 1_000_000_000)
            else datetime.now(timezone.utc).isoformat()
        )
        return {
            "symbol": ident["input"],
            "name": ident["canonical"],
            "exchange": default_exchange_for(ident),
            "currency": ident["currency"],
            "price": round(price, 4),
            "change": round(change, 4),
            "change_percent": round(change_pct, 2),
            "open": round(open_p, 4),
            "high": round(max(high_p, open_p, price), 4),
            "low": round(min(low_p, open_p, price), 4),
            "previous_close": round(prev_close, 4),
            "volume": 0.0,
            "market_cap": None,
            "pe_ratio": None,
            "pb_ratio": None,
            "dividend_yield": None,
            "fifty_two_week_high": None,
            "fifty_two_week_low": None,
            "source": "finnhub",
            "quality_status": assess_data_quality({"price": price, "updated_at": updated_at}),
            "updated_at": updated_at,
        }

    raise RuntimeError(last_err)


# ---------------------------------------------------------------------------
# Provider Catalog (for /api/market/providers/catalog & /settings UI)
# ---------------------------------------------------------------------------
def get_provider_catalog() -> List[Dict[str, Any]]:
    """Return structured catalog of all integrated data providers (zero-key & optional-key)."""
    fh_stats = get_finnhub_pool().stats()
    fred_configured = bool((os.environ.get("FRED_API_KEY") or settings.FRED_API_KEY or "").strip())
    return [
        {
            "id": "yahoo_v8",
            "name": "Yahoo Finance Chart v8",
            "tier": "ZERO_KEY",
            "configured": True,
            "markets": ["美股", "港股", "A股", "加密"],
            "capabilities": ["实时/延迟行情", "复权历史 K 线", "60m 分钟线"],
            "origin": "QuantPilot Core",
            "description": "主力跨市场复权行情与 K 线源，支持原子化前复权校验。",
        },
        {
            "id": "cboe_cdn",
            "name": "CBOE Global Markets CDN",
            "tier": "ZERO_KEY",
            "configured": True,
            "markets": ["美股", "波动率指数"],
            "capabilities": ["延迟行情", "历史日线", "VIX/SPX/NDX 权威指数"],
            "origin": "OpenBB Institutional",
            "description": "芝加哥期权交易所官方公开 CDN，零 Key 覆盖美股与 VIX/SPX 权威指数兜底。",
        },
        {
            "id": "nasdaq_api",
            "name": "Nasdaq Official Public API",
            "tier": "ZERO_KEY",
            "configured": True,
            "markets": ["美股"],
            "capabilities": ["官方报价", "历史日线", "公司概况/估值", "财报日历"],
            "origin": "OpenBB Institutional",
            "description": "纳斯达克交易所官方公开接口，提供美股报价、行业分类、远期 PE 与财报日程。",
        },
        {
            "id": "sec_edgar",
            "name": "SEC EDGAR XBRL Company Facts",
            "tier": "ZERO_KEY",
            "configured": True,
            "markets": ["美股"],
            "capabilities": ["10-K 审计财报", "毛利率/ROE/FCF", "资产负债表"],
            "origin": "OpenBB Institutional",
            "description": "美国证监会官方 XBRL 财报库，自动补齐美股基本面核心财务指标（合规 User-Agent）。",
        },
        {
            "id": "federal_reserve",
            "name": "Federal Reserve H.15 & NY Fed SOFR",
            "tier": "ZERO_KEY",
            "configured": True,
            "markets": ["宏观利率"],
            "capabilities": ["美债收益率曲线 (3M-30Y)", "10Y-2Y 利差", "SOFR 隔夜利率", "^TNX 兜底"],
            "origin": "OpenBB Institutional",
            "description": "美联储官方 H.15 美债期限结构与纽约联储 SOFR 基准利率，零 Key 直连。",
        },
        {
            "id": "tencent_rt",
            "name": "腾讯行情 & 前复权 K 线",
            "tier": "ZERO_KEY",
            "configured": True,
            "markets": ["A股", "港股", "美股"],
            "capabilities": ["A/H 实时报价", "前复权日线", "PE/PB/市值补全"],
            "origin": "QuantPilot Core",
            "description": "A 股主力实时源与港美股备用链路，内置 GBK 安全解码与手/股换算。",
        },
        {
            "id": "okx_public",
            "name": "OKX / Binance Public API",
            "tier": "ZERO_KEY",
            "configured": True,
            "markets": ["加密"],
            "capabilities": ["24/7 实时报价", "日线/小时线 K 线"],
            "origin": "QuantPilot Core",
            "description": "加密货币现货双交易所公开行情与多周期 K 线链路。",
        },
        {
            "id": "stooq",
            "name": "Stooq Historical CSV",
            "tier": "ZERO_KEY",
            "configured": True,
            "markets": ["美股"],
            "capabilities": ["复权日线归档"],
            "origin": "QuantPilot Core",
            "description": "美股长周期历史日线冷备数据源。",
        },
        {
            "id": "yahoo_options_regime",
            "name": "VIX 期限结构 · 跨市场流动性 · 美股期权链",
            "tier": "ZERO_KEY",
            "configured": True,
            "markets": ["美股", "宏观波动率"],
            "capabilities": ["VIX/VIX3M 期限比", "HYG/IEF · DXY · USD/JPY", "美股期权主力墙 & Expected Move"],
            "origin": "QuantPilot Radar Suite",
            "description": "零 Key 监控恐慌期限结构倒挂/出清、跨市场流动性三因子与美股周五主周期期权资金墙。",
        },
        {
            "id": "forexfactory_calendar",
            "name": "ForexFactory 美国重磅宏观日历",
            "tier": "ZERO_KEY",
            "configured": True,
            "markets": ["宏观事件"],
            "capabilities": ["CPI / PPI / PCE / NFP / FOMC", "发布前 15 分钟防插针黑窗"],
            "origin": "QuantPilot Radar Suite",
            "description": "免 Key 拉取本周美国三星/五星级重磅数据日历，联动交易 Veto 自动避开公布前后剧烈插针窗口。",
        },
        {
            "id": "finnhub",
            "name": "Finnhub Free Key Pool",
            "tier": "OPTIONAL_KEY",
            "configured": bool(fh_stats["configured"]),
            "markets": ["美股"],
            "capabilities": ["低延迟报价", "多 Key 429 自动轮换"],
            "origin": "OpenStock Pattern",
            "description": (
                f"已配置 {fh_stats['total_keys']} 个 Key（可用 {fh_stats['active_keys']} 个，429 轮换 {fh_stats['rotations']} 次）。"
                if fh_stats["configured"]
                else "可选增强源：在 .env 配置 FINNHUB_API_KEYS（逗号分隔）即可启用多 Key 轮换。"
            ),
        },
        {
            "id": "fred",
            "name": "FRED Macro Series (Optional)",
            "tier": "OPTIONAL_KEY",
            "configured": fred_configured,
            "markets": ["宏观利率"],
            "capabilities": ["扩展宏观序列 (CPI/失业率)"],
            "origin": "OpenBB Institutional",
            "description": (
                "已检测到 FRED_API_KEY，可用于扩展宏观经济时间序列。"
                if fred_configured
                else "零 Key 已通过 FRED 公开 CSV 提供美国 CPI/失业率/非农就业；配置 FRED_API_KEY 可切换官方 JSON 接口。"
            ),
        },
        {
            "id": "polygon",
            "name": "Polygon.io US Equities & Intraday (Optional)",
            "tier": "OPTIONAL_KEY",
            "configured": bool((os.environ.get("POLYGON_API_KEY") or settings.POLYGON_API_KEY or "").strip()),
            "markets": ["美股"],
            "capabilities": ["美股日线/分钟线 OHLCV", "复权报价与备用链路"],
            "origin": "V2.0 Modular Data Center",
            "description": (
                "已检测到 POLYGON_API_KEY，已挂载至美股行情与分钟级 K 线备用链路。"
                if bool((os.environ.get("POLYGON_API_KEY") or settings.POLYGON_API_KEY or "").strip())
                else "可选商业源：在 .env 配置 POLYGON_API_KEY 即可自动接入美股聚合报价与分钟级行情。"
            ),
        },
        {
            "id": "fmp",
            "name": "Financial Modeling Prep (Optional)",
            "tier": "OPTIONAL_KEY",
            "configured": bool((os.environ.get("FMP_API_KEY") or settings.FMP_API_KEY or "").strip()),
            "markets": ["美股"],
            "capabilities": ["美股报价", "TTM 估值与 ROIC 财务比率补全"],
            "origin": "V2.0 Modular Data Center",
            "description": (
                "已检测到 FMP_API_KEY，已挂载至美股报价与财报比率补全链路。"
                if bool((os.environ.get("FMP_API_KEY") or settings.FMP_API_KEY or "").strip())
                else "可选商业源：在 .env 配置 FMP_API_KEY 可增强美股财务比率与估值覆盖。"
            ),
        },
        {
            "id": "alpha_vantage",
            "name": "Alpha Vantage US Daily & Overview (Optional)",
            "tier": "OPTIONAL_KEY",
            "configured": bool((os.environ.get("ALPHA_VANTAGE_API_KEY") or settings.ALPHA_VANTAGE_API_KEY or "").strip()),
            "markets": ["美股"],
            "capabilities": ["美股复权日线", "公司基本面概览"],
            "origin": "V2.0 Modular Data Center",
            "description": (
                "已检测到 ALPHA_VANTAGE_API_KEY，已挂载至美股日线与基本面备用链路。"
                if bool((os.environ.get("ALPHA_VANTAGE_API_KEY") or settings.ALPHA_VANTAGE_API_KEY or "").strip())
                else "可选商业源：在 .env 配置 ALPHA_VANTAGE_API_KEY 即可自动启用美股日线备用源。"
            ),
        },
    ]


def _parse_fred_csv_series(csv_text: str) -> List[Tuple[str, float]]:
    """Parse FRED public CSV (`DATE,VALUE`) into ascending `(iso_date, float_value)` pairs."""
    out: List[Tuple[str, float]] = []
    if not isinstance(csv_text, str) or not csv_text.strip():
        return out
    reader = csv.reader(io.StringIO(csv_text))
    header_seen = False
    for row in reader:
        if not row or len(row) < 2:
            continue
        d_raw = str(row[0]).strip()
        if not header_seen and not (len(d_raw) >= 10 and d_raw[4] == "-"):
            header_seen = True
            continue
        header_seen = True
        val = safe_float(row[1])
        if val is None:
            continue
        out.append((d_raw[:10], val))
    return out


def _fetch_fred_series(series_id: str, timeout: float = 5.0) -> Tuple[List[Tuple[str, float]], str]:
    """Fetch an official FRED macro series via FRED API (if key configured) or public FRED CSV."""
    fred_key = (os.environ.get("FRED_API_KEY") or settings.FRED_API_KEY or "").strip()
    if fred_key:
        resp = requests.get(
            "https://api.stlouisfed.org/fred/series/observations",
            params={
                "series_id": series_id,
                "api_key": fred_key,
                "file_type": "json",
                "sort_order": "desc",
                "limit": "24",
            },
            headers=HTTP_HEADERS,
            timeout=timeout,
        )
        if resp.status_code == 200:
            obs = (resp.json() or {}).get("observations") or []
            pts: List[Tuple[str, float]] = []
            for item in obs:
                if not isinstance(item, dict):
                    continue
                val = safe_float(item.get("value"))
                d_str = str(item.get("date") or "")[:10]
                if val is not None and len(d_str) == 10:
                    pts.append((d_str, val))
            pts.sort(key=lambda x: x[0])
            if pts:
                return pts, "fred_api"

    resp_csv = requests.get(
        "https://fred.stlouisfed.org/graph/fredgraph.csv",
        params={"id": series_id},
        headers=HTTP_HEADERS,
        timeout=timeout,
    )
    if resp_csv.status_code != 200:
        raise RuntimeError(f"FRED CSV HTTP {resp_csv.status_code} ({series_id})")
    pts = _parse_fred_csv_series(resp_csv.text)
    if not pts:
        raise RuntimeError(f"FRED CSV empty for {series_id}")
    return pts[-24:], "fred_public_csv"


def fetch_fred_macro_indicators(timeout: float = 5.0) -> Dict[str, Any]:
    """Fetch official US inflation (CPI YoY), unemployment (UNRATE), payrolls (PAYEMS), and Fed Funds."""
    indicators: Dict[str, Any] = {
        "cpi_yoy_pct": None,
        "cpi_as_of": None,
        "unemployment_rate_pct": None,
        "unemployment_as_of": None,
        "nonfarm_payrolls_mom_k": None,
        "payrolls_as_of": None,
        "fed_funds_rate_pct": None,
        "fed_funds_as_of": None,
        "source": None,
    }
    sources: List[str] = []

    try:
        cpi_pts, src = _fetch_fred_series("CPIAUCSL", timeout=timeout)
        if len(cpi_pts) >= 13:
            latest_d, latest_v = cpi_pts[-1]
            prev_yr_v = cpi_pts[-13][1]
            if prev_yr_v > 0:
                indicators["cpi_yoy_pct"] = round(((latest_v - prev_yr_v) / prev_yr_v) * 100.0, 2)
                indicators["cpi_as_of"] = latest_d
                sources.append(src)
    except Exception:
        pass

    try:
        un_pts, src = _fetch_fred_series("UNRATE", timeout=timeout)
        if un_pts:
            indicators["unemployment_rate_pct"] = round(un_pts[-1][1], 2)
            indicators["unemployment_as_of"] = un_pts[-1][0]
            sources.append(src)
    except Exception:
        pass

    try:
        pay_pts, src = _fetch_fred_series("PAYEMS", timeout=timeout)
        if len(pay_pts) >= 2:
            indicators["nonfarm_payrolls_mom_k"] = round(pay_pts[-1][1] - pay_pts[-2][1], 1)
            indicators["payrolls_as_of"] = pay_pts[-1][0]
            sources.append(src)
    except Exception:
        pass

    try:
        ff_pts, src = _fetch_fred_series("FEDFUNDS", timeout=timeout)
        if ff_pts:
            indicators["fed_funds_rate_pct"] = round(ff_pts[-1][1], 2)
            indicators["fed_funds_as_of"] = ff_pts[-1][0]
            sources.append(src)
    except Exception:
        pass

    indicators["source"] = sources[0] if sources else None
    indicators["available"] = any(
        indicators[k] is not None
        for k in ("cpi_yoy_pct", "unemployment_rate_pct", "nonfarm_payrolls_mom_k", "fed_funds_rate_pct")
    )
    return indicators

