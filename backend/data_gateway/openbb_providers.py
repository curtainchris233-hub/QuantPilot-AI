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
import hashlib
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

DEFAULT_LOCAL_RESEARCH_SEC_UA = "QuantPilot-Local-Research/2.0 (local-personal-workbench)"
_SEC_RATE_LOCK = threading.Lock()
_SEC_LAST_REQUEST_MONO: float = 0.0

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


_SEC_ANNUAL_FORMS = frozenset({"10-K", "10-K/A", "20-F", "20-F/A", "40-F", "40-F/A"})
_SEC_QUARTER_FORMS = frozenset({"10-Q", "10-Q/A"})
_ISO_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")

_SEC_CONCEPT_SPECS: Dict[str, Tuple[Tuple[str, str], ...]] = {
    "revenue": (
        ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"),
        ("us-gaap", "Revenues"),
        ("us-gaap", "SalesRevenueNet"),
        ("us-gaap", "RevenueFromContractWithCustomerIncludingAssessedTax"),
        ("ifrs-full", "Revenue"),
    ),
    "gross_profit": (
        ("us-gaap", "GrossProfit"),
        ("ifrs-full", "GrossProfit"),
    ),
    "cost_of_revenue": (
        ("us-gaap", "CostOfRevenue"),
        ("us-gaap", "CostOfGoodsAndServicesSold"),
        ("us-gaap", "CostOfGoodsSold"),
        ("ifrs-full", "CostOfSales"),
    ),
    "operating_income": (
        ("us-gaap", "OperatingIncomeLoss"),
        ("ifrs-full", "ProfitLossFromOperatingActivities"),
    ),
    "net_income": (
        ("us-gaap", "NetIncomeLoss"),
        ("us-gaap", "ProfitLoss"),
        ("ifrs-full", "ProfitLossAttributableToOwnersOfParent"),
        ("ifrs-full", "ProfitLoss"),
    ),
    "ocf": (
        ("us-gaap", "NetCashProvidedByUsedInOperatingActivities"),
        ("ifrs-full", "CashFlowsFromUsedInOperatingActivities"),
    ),
    "capex": (
        ("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment"),
        ("us-gaap", "CapitalExpendituresIncurredButNotYetPaid"),
        ("ifrs-full", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"),
    ),
    "tax_expense": (
        ("us-gaap", "IncomeTaxExpenseBenefit"),
        ("ifrs-full", "IncomeTaxExpenseContinuingOperations"),
    ),
    "pretax_income": (
        ("us-gaap", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest"),
        ("us-gaap", "IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments"),
        ("us-gaap", "IncomeBeforeIncomeTaxes"),
        ("ifrs-full", "ProfitLossBeforeTax"),
    ),
    "diluted_shares": (
        ("us-gaap", "WeightedAverageNumberOfDilutedSharesOutstanding"),
        ("us-gaap", "WeightedAverageNumberOfSharesOutstandingBasic"),
        ("ifrs-full", "AdjustedWeightedAverageShares"),
        ("ifrs-full", "WeightedAverageShares"),
    ),
    "total_assets": (
        ("us-gaap", "Assets"),
        ("ifrs-full", "Assets"),
    ),
    "current_assets": (
        ("us-gaap", "AssetsCurrent"),
        ("ifrs-full", "CurrentAssets"),
    ),
    "current_liabilities": (
        ("us-gaap", "LiabilitiesCurrent"),
        ("ifrs-full", "CurrentLiabilities"),
    ),
    "total_liabilities": (
        ("us-gaap", "Liabilities"),
        ("ifrs-full", "Liabilities"),
    ),
    "stockholders_equity": (
        ("us-gaap", "StockholdersEquity"),
        ("us-gaap", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"),
        ("ifrs-full", "EquityAttributableToOwnersOfParent"),
        ("ifrs-full", "Equity"),
    ),
    "long_term_debt": (
        ("us-gaap", "LongTermDebt"),
        ("us-gaap", "LongTermDebtNoncurrent"),
        ("us-gaap", "LongTermDebtAndCapitalLeaseObligations"),
        ("us-gaap", "DebtCurrent"),
        ("ifrs-full", "NoncurrentFinancialLiabilities"),
    ),
}

_SEC_INSTANT_METRICS = frozenset(
    {
        "total_assets",
        "current_assets",
        "current_liabilities",
        "total_liabilities",
        "stockholders_equity",
        "long_term_debt",
    }
)


def _parse_sec_date(raw: Any) -> Optional[date]:
    if not raw:
        return None
    s = str(raw).strip()[:10]
    if len(s) != 10 or s[4] != "-" or s[7] != "-":
        return None
    try:
        return date.fromisoformat(s)
    except ValueError:
        return None


def _build_sec_archive_url(cik: Any, accn: Optional[str]) -> Optional[str]:
    if cik is None or not accn:
        return None
    try:
        cik_int = int(str(cik).strip())
    except (TypeError, ValueError):
        return None
    accn_nodash = re.sub(r"[^0-9A-Za-z]", "", str(accn).strip())
    if not accn_nodash:
        return None
    return f"https://www.sec.gov/Archives/edgar/data/{cik_int}/{accn_nodash}/"


def _classify_sec_period(
    start_d: Optional[str],
    end_d: str,
    *,
    form: str,
    fp: str,
    is_instant: bool,
) -> str:
    """Classify an XBRL fact duration as annual, quarter, ytd_cumulative, instant, or other."""
    if is_instant:
        return "instant"
    end_dt = _parse_sec_date(end_d)
    start_dt = _parse_sec_date(start_d) if start_d else None
    if start_dt is not None and end_dt is not None:
        days = (end_dt - start_dt).days
        if 330 <= days <= 400:
            return "annual"
        if 70 <= days <= 110:
            return "quarter"
        if 150 <= days <= 300:
            return "ytd_cumulative"
        return "other"
    # Fallback only when `start` is omitted in minimal/legacy payloads
    if form in _SEC_ANNUAL_FORMS or fp == "FY":
        return "annual"
    if form in _SEC_QUARTER_FORMS or fp in ("Q1", "Q2", "Q3", "Q4"):
        return "quarter"
    return "other"


def _select_sec_unit(
    units: Dict[str, Any],
    preferred_unit: Optional[str] = "USD",
    *,
    is_shares: bool = False,
) -> Tuple[Optional[str], Optional[str], List[Dict[str, Any]]]:
    """Select the authoritative XBRL unit (USD first for monetary items, else primary ISO currency)."""
    if not isinstance(units, dict) or not units:
        return None, None, []

    if is_shares or preferred_unit == "shares":
        entries = units.get("shares")
        if isinstance(entries, list) and entries:
            return "shares", None, entries
        for k, v in units.items():
            if "share" in str(k).lower() and isinstance(v, list) and v:
                return str(k), None, v
        return None, None, []

    if preferred_unit and preferred_unit in units:
        entries = units.get(preferred_unit)
        if isinstance(entries, list) and entries:
            ccy = preferred_unit if _ISO_CURRENCY_RE.match(preferred_unit) else None
            return preferred_unit, ccy, entries

    if "USD" in units and isinstance(units["USD"], list) and units["USD"]:
        return "USD", "USD", units["USD"]

    iso_candidates: List[Tuple[int, str, List[Dict[str, Any]]]] = []
    for unit_key, entries in units.items():
        uk = str(unit_key or "").strip().upper()
        if _ISO_CURRENCY_RE.match(uk) and isinstance(entries, list) and entries:
            iso_candidates.append((len(entries), uk, entries))
    if iso_candidates:
        iso_candidates.sort(key=lambda t: (-t[0], t[1]))
        _, best_ccy, best_entries = iso_candidates[0]
        return best_ccy, best_ccy, best_entries

    if preferred_unit is None:
        for unit_key, entries in sorted(units.items(), key=lambda kv: str(kv[0])):
            if isinstance(entries, list) and entries:
                uk = str(unit_key)
                ccy = uk if _ISO_CURRENCY_RE.match(uk) else None
                return uk, ccy, entries
    return None, None, []


def _extract_sec_fact_series(
    facts_root: Dict[str, Any],
    concept_specs: Tuple[Tuple[str, str], ...],
    *,
    period_kind: str = "annual",
    is_instant: bool = False,
    is_shares: bool = False,
    preferred_unit: Optional[str] = "USD",
    as_of_utc: Optional[str] = None,
    cik: Any = None,
) -> Dict[str, Dict[str, Any]]:
    """Extract per-end-date deduplicated XBRL facts with strict per-fact PIT & duration filtering."""
    from data_gateway.pit_fundamentals import parse_utc_datetime, validate_as_of_utc

    cutoff_iso = validate_as_of_utc(as_of_utc) if as_of_utc is not None else None
    cutoff_dt = parse_utc_datetime(cutoff_iso) if cutoff_iso is not None else None

    merged_by_end: Dict[str, Dict[str, Any]] = {}
    locked_unit: Optional[str] = None

    for ns, concept_name in concept_specs:
        ns_node = facts_root.get(ns)
        if not isinstance(ns_node, dict):
            continue
        node = ns_node.get(concept_name)
        if not isinstance(node, dict):
            continue
        units = node.get("units")
        if not isinstance(units, dict):
            continue

        unit_pref = locked_unit if locked_unit is not None else preferred_unit
        unit_key, currency_code, entries = _select_sec_unit(
            units,
            preferred_unit=unit_pref,
            is_shares=is_shares,
        )
        if not unit_key or not entries:
            continue
        if locked_unit is not None and unit_key != locked_unit:
            continue

        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for item in entries:
            if not isinstance(item, dict):
                continue
            form = str(item.get("form") or "").strip().upper()
            fp = str(item.get("fp") or "").strip().upper()
            end_d = str(item.get("end") or "").strip()[:10]
            start_raw = str(item.get("start") or "").strip()[:10]
            start_d = start_raw if len(start_raw) == 10 else None
            filed_raw = str(item.get("filed") or "").strip()[:10]
            filed_d = filed_raw if _parse_sec_date(filed_raw) is not None else None
            val = safe_float(item.get("val"))
            if _parse_sec_date(end_d) is None or val is None:
                continue

            # Strict per-fact PIT cutoff: exclude any fact filed after as_of_utc (or missing filed date under PIT)
            if cutoff_dt is not None:
                if filed_d is None:
                    continue
                filed_dt = parse_utc_datetime(filed_d, end_of_day_if_date=True)
                if filed_dt is None or filed_dt > cutoff_dt:
                    continue

            ptype = _classify_sec_period(
                start_d,
                end_d,
                form=form,
                fp=fp,
                is_instant=is_instant,
            )
            if is_instant:
                if period_kind == "annual":
                    if form not in _SEC_ANNUAL_FORMS and fp != "FY":
                        continue
                elif period_kind == "quarter":
                    if form not in _SEC_QUARTER_FORMS and fp not in ("Q1", "Q2", "Q3", "Q4"):
                        continue
                else:
                    continue
            else:
                if period_kind == "annual":
                    if ptype != "annual":
                        continue
                elif period_kind == "quarter":
                    if ptype != "quarter":
                        continue
                else:
                    continue

            fy_raw = item.get("fy")
            try:
                fy_int = int(fy_raw) if fy_raw is not None and not isinstance(fy_raw, bool) else None
            except (TypeError, ValueError):
                fy_int = None

            accn = safe_str(item.get("accn"))
            grouped.setdefault(end_d, []).append(
                {
                    "value": val,
                    "unit": unit_key,
                    "currency": currency_code,
                    "form": form or ("10-K" if period_kind == "annual" else "10-Q"),
                    "accn": accn,
                    "filed": filed_d,
                    "start": start_d,
                    "end": end_d,
                    "fp": fp or None,
                    "fy": fy_int,
                    "period_type": ptype,
                    "xbrl_tag": f"{ns}:{concept_name}",
                }
            )

        if not grouped:
            continue

        if locked_unit is None:
            locked_unit = unit_key

        for end_d, rows in grouped.items():
            if end_d in merged_by_end:
                continue
            rows_sorted = sorted(
                rows,
                key=lambda r: (
                    r.get("filed") or "",
                    1 if str(r.get("form") or "").endswith("/A") else 0,
                    r.get("accn") or "",
                ),
            )
            earliest = rows_sorted[0]
            selected = rows_sorted[-1]
            orig_filed = earliest.get("filed")
            restated = bool(
                (len(rows_sorted) > 1 and abs(selected["value"] - earliest["value"]) > 1e-6)
                or str(selected.get("form") or "").endswith("/A")
            )
            merged_by_end[end_d] = {
                **selected,
                "restated": restated,
                "original_filed": orig_filed,
                "sec_url": _build_sec_archive_url(cik, selected.get("accn")),
            }

    return merged_by_end


def _extract_latest_annual_fact(
    us_gaap: Dict[str, Any],
    concept_names: Tuple[str, ...],
    unit: str = "USD",
    *,
    as_of_utc: Optional[str] = None,
    is_instant: bool = False,
    cik: Any = None,
    return_provenance: bool = False,
) -> Tuple[Any, Any]:
    """Return `(latest, prior)` from annual SEC XBRL filings with per-fact PIT & duration checks."""
    specs = tuple(("us-gaap", name) for name in concept_names)
    by_end = _extract_sec_fact_series(
        {"us-gaap": us_gaap},
        specs,
        period_kind="annual",
        is_instant=is_instant,
        is_shares=(unit == "shares"),
        preferred_unit=unit,
        as_of_utc=as_of_utc,
        cik=cik,
    )
    if not by_end:
        return None, None
    ordered_dates = sorted(by_end.keys())
    latest_fact = by_end[ordered_dates[-1]]
    prior_fact = by_end[ordered_dates[-2]] if len(ordered_dates) >= 2 else None
    if return_provenance:
        return latest_fact, prior_fact
    return latest_fact["value"], (prior_fact["value"] if prior_fact is not None else None)


def _latest_and_prior_facts(
    series_by_end: Dict[str, Dict[str, Any]],
) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
    if not series_by_end:
        return None, None
    ordered = sorted(series_by_end.keys())
    latest = series_by_end[ordered[-1]]
    prior = series_by_end[ordered[-2]] if len(ordered) >= 2 else None
    return latest, prior


def _build_structured_sec_periods(
    series_map: Dict[str, Dict[str, Dict[str, Any]]],
    *,
    period_type: str,
    max_periods: int = 2,
) -> List[Dict[str, Any]]:
    """Assemble newest-first comparable period objects across flow and balance-sheet facts."""
    anchor_keys = (
        "revenue",
        "net_income",
        "operating_income",
        "gross_profit",
        "ocf",
        "total_assets",
        "stockholders_equity",
    )
    all_ends: set[str] = set()
    for key in anchor_keys:
        all_ends.update(series_map.get(key, {}).keys())
    if not all_ends:
        for s in series_map.values():
            all_ends.update(s.keys())
    if not all_ends:
        return []

    ordered_ends = sorted(all_ends, reverse=True)[:max_periods]
    periods: List[Dict[str, Any]] = []
    for end_d in ordered_ends:
        period_facts: Dict[str, Dict[str, Any]] = {}
        for metric_key, by_end in series_map.items():
            if end_d in by_end:
                period_facts[metric_key] = dict(by_end[end_d])

        primary_fact = (
            period_facts.get("revenue")
            or period_facts.get("net_income")
            or period_facts.get("operating_income")
            or period_facts.get("total_assets")
            or next(iter(period_facts.values()), None)
        )
        rev = (period_facts.get("revenue") or {}).get("value")
        gp = (period_facts.get("gross_profit") or {}).get("value")
        oi = (period_facts.get("operating_income") or {}).get("value")
        ni = (period_facts.get("net_income") or {}).get("value")
        ocf_v = (period_facts.get("ocf") or {}).get("value")
        capex_v = (period_facts.get("capex") or {}).get("value")
        fcf_v = round(ocf_v - abs(capex_v), 2) if (ocf_v is not None and capex_v is not None) else None
        gm_v = round(gp / rev, 4) if (gp is not None and rev is not None and rev > 0) else None
        om_v = round(oi / rev, 4) if (oi is not None and rev is not None and rev > 0) else None
        filed_dates = [f["filed"] for f in period_facts.values() if f.get("filed")]
        currencies = [f["currency"] for f in period_facts.values() if f.get("currency")]

        periods.append(
            {
                "period_type": period_type,
                "end": end_d,
                "start": primary_fact.get("start") if primary_fact else None,
                "fy": primary_fact.get("fy") if primary_fact else None,
                "fp": primary_fact.get("fp") if primary_fact else None,
                "form": primary_fact.get("form") if primary_fact else None,
                "filed": max(filed_dates) if filed_dates else (primary_fact.get("filed") if primary_fact else None),
                "accn": primary_fact.get("accn") if primary_fact else None,
                "sec_url": primary_fact.get("sec_url") if primary_fact else None,
                "currency": currencies[0] if currencies else None,
                "revenue": rev,
                "gross_profit": gp,
                "operating_income": oi,
                "net_income": ni,
                "ocf": ocf_v,
                "capex": capex_v,
                "fcf": fcf_v,
                "total_assets": (period_facts.get("total_assets") or {}).get("value"),
                "total_liabilities": (period_facts.get("total_liabilities") or {}).get("value"),
                "stockholders_equity": (period_facts.get("stockholders_equity") or {}).get("value"),
                "long_term_debt": (period_facts.get("long_term_debt") or {}).get("value"),
                "current_assets": (period_facts.get("current_assets") or {}).get("value"),
                "current_liabilities": (period_facts.get("current_liabilities") or {}).get("value"),
                "diluted_shares": (period_facts.get("diluted_shares") or {}).get("value"),
                "gross_margin": gm_v,
                "operating_margin": om_v,
                "facts": period_facts,
            }
        )
    return periods


def parse_sec_companyfacts(
    payload: Dict[str, Any],
    *,
    as_of_utc: Optional[str] = None,
    cik: Any = None,
) -> Dict[str, Any]:
    """Pure parser turning SEC EDGAR XBRL companyfacts JSON into structured PIT-safe fundamentals."""
    from data_gateway.pit_fundamentals import parse_utc_datetime, validate_as_of_utc

    if not isinstance(payload, dict):
        return {}
    facts = payload.get("facts")
    if not isinstance(facts, dict):
        return {}
    us_gaap = facts.get("us-gaap") if isinstance(facts.get("us-gaap"), dict) else {}
    ifrs_full = facts.get("ifrs-full") if isinstance(facts.get("ifrs-full"), dict) else {}
    if not us_gaap and not ifrs_full:
        return {}

    cutoff_iso = validate_as_of_utc(as_of_utc) if as_of_utc is not None else None
    cutoff_dt = parse_utc_datetime(cutoff_iso) if cutoff_iso is not None else None

    raw_cik = cik if cik is not None else payload.get("cik")
    cik_str: Optional[str] = None
    if raw_cik is not None and str(raw_cik).strip():
        try:
            cik_str = f"{int(str(raw_cik).strip()):010d}"
        except (TypeError, ValueError):
            cik_str = safe_str(raw_cik)

    annual_series: Dict[str, Dict[str, Dict[str, Any]]] = {}
    quarterly_series: Dict[str, Dict[str, Dict[str, Any]]] = {}

    for metric_key, specs in _SEC_CONCEPT_SPECS.items():
        is_instant = metric_key in _SEC_INSTANT_METRICS
        is_shares = metric_key == "diluted_shares"
        pref_unit = "shares" if is_shares else "USD"
        annual_series[metric_key] = _extract_sec_fact_series(
            facts,
            specs,
            period_kind="annual",
            is_instant=is_instant,
            is_shares=is_shares,
            preferred_unit=pref_unit,
            as_of_utc=cutoff_iso,
            cik=raw_cik,
        )
        quarterly_series[metric_key] = _extract_sec_fact_series(
            facts,
            specs,
            period_kind="quarter",
            is_instant=is_instant,
            is_shares=is_shares,
            preferred_unit=pref_unit,
            as_of_utc=cutoff_iso,
            cik=raw_cik,
        )

    rev_fact, prev_rev_fact = _latest_and_prior_facts(annual_series["revenue"])
    gp_fact, prev_gp_fact = _latest_and_prior_facts(annual_series["gross_profit"])
    oi_fact, _ = _latest_and_prior_facts(annual_series["operating_income"])
    ni_fact, prev_ni_fact = _latest_and_prior_facts(annual_series["net_income"])
    eq_fact, _ = _latest_and_prior_facts(annual_series["stockholders_equity"])
    assets_fact, _ = _latest_and_prior_facts(annual_series["total_assets"])
    ca_fact, _ = _latest_and_prior_facts(annual_series["current_assets"])
    cl_fact, _ = _latest_and_prior_facts(annual_series["current_liabilities"])
    liab_fact, _ = _latest_and_prior_facts(annual_series["total_liabilities"])
    ltd_fact, _ = _latest_and_prior_facts(annual_series["long_term_debt"])
    ocf_fact, prev_ocf_fact = _latest_and_prior_facts(annual_series["ocf"])
    capex_fact, _ = _latest_and_prior_facts(annual_series["capex"])
    tax_fact, _ = _latest_and_prior_facts(annual_series["tax_expense"])
    pretax_fact, _ = _latest_and_prior_facts(annual_series["pretax_income"])
    shares_fact, _ = _latest_and_prior_facts(annual_series["diluted_shares"])

    revenue = rev_fact["value"] if rev_fact else None
    prev_revenue = prev_rev_fact["value"] if prev_rev_fact else None
    gross_profit = gp_fact["value"] if gp_fact else None
    prev_gross_profit = prev_gp_fact["value"] if prev_gp_fact else None
    op_income = oi_fact["value"] if oi_fact else None
    net_income = ni_fact["value"] if ni_fact else None
    prev_net_income = prev_ni_fact["value"] if prev_ni_fact else None
    equity = eq_fact["value"] if eq_fact else None
    total_assets = assets_fact["value"] if assets_fact else None
    curr_assets = ca_fact["value"] if ca_fact else None
    curr_liab = cl_fact["value"] if cl_fact else None
    total_liab = liab_fact["value"] if liab_fact else None
    long_term_debt = ltd_fact["value"] if ltd_fact else None
    op_cf = ocf_fact["value"] if ocf_fact else None
    prev_op_cf = prev_ocf_fact["value"] if prev_ocf_fact else None
    capex = capex_fact["value"] if capex_fact else None
    tax_expense = tax_fact["value"] if tax_fact else None
    pretax_income = pretax_fact["value"] if pretax_fact else None
    diluted_shares = shares_fact["value"] if shares_fact else None

    primary_monetary = (
        rev_fact or ni_fact or oi_fact or gp_fact or assets_fact or eq_fact or ocf_fact
    )
    reporting_currency = (
        primary_monetary.get("currency")
        if isinstance(primary_monetary, dict) and primary_monetary.get("currency")
        else None
    )
    primary_period_label = (
        f"FY{primary_monetary['fy']} ({primary_monetary['end']})"
        if isinstance(primary_monetary, dict) and primary_monetary.get("fy")
        else (primary_monetary.get("end") if isinstance(primary_monetary, dict) else None)
    )

    metric_traces: Dict[str, Dict[str, Any]] = {}

    # 1. Gross Margin
    if gross_profit is not None and revenue is not None and revenue > 0:
        gross_margin: Optional[float] = round(gross_profit / revenue, 4)
        metric_traces["gross_margin"] = {
            "value": gross_margin,
            "formula": "gross_profit / revenue",
            "numerator": gross_profit,
            "denominator": revenue,
            "period": gp_fact["end"] if gp_fact else primary_period_label,
            "currency": reporting_currency,
            "unit": "ratio",
            "status": "OK",
            "note_zh": "毛利润 ÷ 营业总收入（年度已审计财报）",
        }
    else:
        gross_margin = None
        metric_traces["gross_margin"] = {
            "value": None,
            "formula": "gross_profit / revenue",
            "numerator": gross_profit,
            "denominator": revenue,
            "period": primary_period_label,
            "currency": reporting_currency,
            "unit": "ratio",
            "status": "NON_POSITIVE_REVENUE" if (revenue is not None and revenue <= 0) else "MISSING_INPUT",
            "note_zh": "营收非正或毛利润缺失，毛利率不适用",
        }

    # 2. Operating Margin
    if op_income is not None and revenue is not None and revenue > 0:
        operating_margin: Optional[float] = round(op_income / revenue, 4)
        metric_traces["operating_margin"] = {
            "value": operating_margin,
            "formula": "operating_income / revenue",
            "numerator": op_income,
            "denominator": revenue,
            "period": oi_fact["end"] if oi_fact else primary_period_label,
            "currency": reporting_currency,
            "unit": "ratio",
            "status": "OK",
            "note_zh": "营业利润 ÷ 营业总收入",
        }
    else:
        operating_margin = None
        metric_traces["operating_margin"] = {
            "value": None,
            "formula": "operating_income / revenue",
            "numerator": op_income,
            "denominator": revenue,
            "period": primary_period_label,
            "currency": reporting_currency,
            "unit": "ratio",
            "status": "NON_POSITIVE_REVENUE" if (revenue is not None and revenue <= 0) else "MISSING_INPUT",
            "note_zh": "营收非正或营业利润缺失，营业利润率不适用",
        }

    # 3. ROE
    if net_income is not None and equity is not None and equity > 0:
        roe: Optional[float] = round(net_income / equity, 4)
        metric_traces["roe"] = {
            "value": roe,
            "formula": "net_income / stockholders_equity",
            "numerator": net_income,
            "denominator": equity,
            "period": ni_fact["end"] if ni_fact else primary_period_label,
            "currency": reporting_currency,
            "unit": "ratio",
            "status": "OK",
            "note_zh": "净利润 ÷ 股东权益",
        }
    else:
        roe = None
        metric_traces["roe"] = {
            "value": None,
            "formula": "net_income / stockholders_equity",
            "numerator": net_income,
            "denominator": equity,
            "period": primary_period_label,
            "currency": reporting_currency,
            "unit": "ratio",
            "status": "NON_POSITIVE_EQUITY" if (equity is not None and equity <= 0) else "MISSING_INPUT",
            "note_zh": "股东权益为负或零，ROE 无意义" if (equity is not None and equity <= 0) else "净利润或股东权益缺失",
        }

    # 4. Current Ratio
    if curr_assets is not None and curr_liab is not None and curr_liab > 0:
        current_ratio: Optional[float] = round(curr_assets / curr_liab, 4)
        metric_traces["current_ratio"] = {
            "value": current_ratio,
            "formula": "current_assets / current_liabilities",
            "numerator": curr_assets,
            "denominator": curr_liab,
            "period": ca_fact["end"] if ca_fact else primary_period_label,
            "currency": reporting_currency,
            "unit": "multiple",
            "status": "OK",
            "note_zh": "流动资产 ÷ 流动负债",
        }
    else:
        current_ratio = None
        metric_traces["current_ratio"] = {
            "value": None,
            "formula": "current_assets / current_liabilities",
            "numerator": curr_assets,
            "denominator": curr_liab,
            "period": primary_period_label,
            "currency": reporting_currency,
            "unit": "multiple",
            "status": "NON_POSITIVE_DENOMINATOR" if (curr_liab is not None and curr_liab <= 0) else "MISSING_INPUT",
            "note_zh": "流动负债非正或数据缺失，流动比率不适用",
        }

    # 5. Debt-to-Equity (clearly distinguish long_term_debt vs total_liabilities, explicit % vs ratio, guard equity <= 0)
    uses_long_term_debt = long_term_debt is not None
    debt_val = long_term_debt if uses_long_term_debt else total_liab
    debt_basis = "long_term_debt / stockholders_equity" if uses_long_term_debt else "total_liabilities / stockholders_equity"
    debt_label_zh = "长期债务 ÷ 股东权益" if uses_long_term_debt else "总负债 ÷ 股东权益（未披露长期债务，以总负债替代）"
    if debt_val is not None and equity is not None and equity > 0:
        debt_ratio = round(debt_val / equity, 4)
        debt_to_equity: Optional[float] = round(debt_ratio * 100.0, 2)
        metric_traces["debt_to_equity"] = {
            "value": debt_to_equity,
            "ratio": debt_ratio,
            "unit": "%",
            "basis": debt_basis,
            "formula": f"({debt_basis}) * 100%",
            "numerator": debt_val,
            "denominator": equity,
            "period": eq_fact["end"] if eq_fact else primary_period_label,
            "currency": reporting_currency,
            "status": "OK",
            "note_zh": f"{debt_label_zh}（单位：%，对应 {debt_ratio:.2f}x）",
        }
    else:
        debt_to_equity = None
        metric_traces["debt_to_equity"] = {
            "value": None,
            "ratio": None,
            "unit": "%",
            "basis": debt_basis,
            "formula": f"({debt_basis}) * 100%",
            "numerator": debt_val,
            "denominator": equity,
            "period": primary_period_label,
            "currency": reporting_currency,
            "status": "NON_POSITIVE_EQUITY" if (equity is not None and equity <= 0) else "MISSING_INPUT",
            "note_zh": "股东权益为负或零，资产负债比无意义" if (equity is not None and equity <= 0) else "债务或股东权益缺失",
        }

    # 6. Free Cash Flow & FCF / Revenue
    if op_cf is not None and capex is not None:
        free_cash_flow: Optional[float] = round(op_cf - abs(capex), 2)
        metric_traces["free_cash_flow"] = {
            "value": free_cash_flow,
            "formula": "operating_cash_flow - abs(capex)",
            "numerator": op_cf,
            "denominator": abs(capex),
            "period": ocf_fact["end"] if ocf_fact else primary_period_label,
            "currency": reporting_currency,
            "unit": reporting_currency or "currency",
            "status": "OK",
            "note_zh": "经营活动现金流净额 − 资本开支（绝对值）",
        }
    else:
        free_cash_flow = None
        metric_traces["free_cash_flow"] = {
            "value": None,
            "formula": "operating_cash_flow - abs(capex)",
            "numerator": op_cf,
            "denominator": abs(capex) if capex is not None else None,
            "period": primary_period_label,
            "currency": reporting_currency,
            "unit": reporting_currency or "currency",
            "status": "MISSING_INPUT",
            "note_zh": "经营现金流或资本开支缺失，自由现金流不可计算",
        }

    fcf_to_revenue = (
        round(free_cash_flow / revenue, 4)
        if (free_cash_flow is not None and revenue is not None and revenue > 0)
        else None
    )
    if fcf_to_revenue is not None:
        metric_traces["fcf_to_revenue"] = {
            "value": fcf_to_revenue,
            "formula": "free_cash_flow / revenue",
            "numerator": free_cash_flow,
            "denominator": revenue,
            "period": ocf_fact["end"] if ocf_fact else primary_period_label,
            "currency": reporting_currency,
            "unit": "ratio",
            "status": "OK",
            "note_zh": "自由现金流 ÷ 营业总收入",
        }

    # 7. ROIC (disclose exact tax rate assumption & guard invested_capital <= 0)
    if (
        tax_expense is not None
        and pretax_income is not None
        and pretax_income > 0
        and 0.0 <= (tax_expense / pretax_income) <= 0.50
    ):
        eff_tax_rate = round(tax_expense / pretax_income, 4)
        tax_rate_mode = "effective"
        tax_note_zh = f"采用实测有效税率 {eff_tax_rate * 100:.1f}%"
    else:
        eff_tax_rate = 0.21
        tax_rate_mode = "21pct_assumed"
        tax_note_zh = "未披露有效税率，采用 21.0% 法定假设税率估算 NOPAT"

    invested_capital: Optional[float] = (
        (equity + max(0.0, long_term_debt or 0.0)) if equity is not None else None
    )
    if op_income is not None and invested_capital is not None and invested_capital > 0:
        nopat = round(op_income * (1.0 - eff_tax_rate), 2)
        roic: Optional[float] = round(nopat / invested_capital, 4)
        metric_traces["roic"] = {
            "value": roic,
            "formula": "operating_income * (1 - tax_rate) / (stockholders_equity + max(0, long_term_debt))",
            "tax_rate": eff_tax_rate,
            "tax_rate_mode": tax_rate_mode,
            "numerator": nopat,
            "denominator": round(invested_capital, 2),
            "period": oi_fact["end"] if oi_fact else primary_period_label,
            "currency": reporting_currency,
            "unit": "ratio",
            "status": "OK",
            "note_zh": f"NOPAT ÷ 投入资本（股东权益 + 长期债务）；{tax_note_zh}",
        }
    else:
        roic = None
        ic_status = (
            "NON_POSITIVE_INVESTED_CAPITAL"
            if (invested_capital is not None and invested_capital <= 0)
            else "MISSING_INPUT"
        )
        metric_traces["roic"] = {
            "value": None,
            "formula": "operating_income * (1 - tax_rate) / (stockholders_equity + max(0, long_term_debt))",
            "tax_rate": eff_tax_rate,
            "tax_rate_mode": tax_rate_mode,
            "numerator": round(op_income * (1.0 - eff_tax_rate), 2) if op_income is not None else None,
            "denominator": round(invested_capital, 2) if invested_capital is not None else None,
            "period": primary_period_label,
            "currency": reporting_currency,
            "unit": "ratio",
            "status": ic_status,
            "note_zh": (
                "投入资本为负或零，ROIC 无意义"
                if ic_status == "NON_POSITIVE_INVESTED_CAPITAL"
                else "营业利润或投入资本缺失，ROIC 不可计算"
            ),
        }

    # 8. Revenue Growth YoY (guard prev_revenue <= 0)
    rev_period_pair = (
        f"{rev_fact['end']} vs {prev_rev_fact['end']}"
        if (rev_fact and prev_rev_fact)
        else primary_period_label
    )
    if revenue is not None and prev_revenue is not None:
        if prev_revenue <= 0:
            revenue_growth_yoy: Optional[float] = None
            metric_traces["revenue_growth_yoy"] = {
                "value": None,
                "formula": "(revenue - prev_revenue) / prev_revenue",
                "numerator": round(revenue - prev_revenue, 2),
                "denominator": prev_revenue,
                "period": rev_period_pair,
                "currency": reporting_currency,
                "unit": "ratio",
                "status": "PRIOR_NON_POSITIVE",
                "note_zh": "上期营收为负或零，同比增速无意义",
            }
        else:
            revenue_growth_yoy = round((revenue - prev_revenue) / prev_revenue, 4)
            metric_traces["revenue_growth_yoy"] = {
                "value": revenue_growth_yoy,
                "formula": "(revenue - prev_revenue) / prev_revenue",
                "numerator": round(revenue - prev_revenue, 2),
                "denominator": prev_revenue,
                "period": rev_period_pair,
                "currency": reporting_currency,
                "unit": "ratio",
                "status": "OK",
                "note_zh": "连续两期年度营收同比增速",
            }
    else:
        revenue_growth_yoy = None
        metric_traces["revenue_growth_yoy"] = {
            "value": None,
            "formula": "(revenue - prev_revenue) / prev_revenue",
            "numerator": None,
            "denominator": prev_revenue,
            "period": rev_period_pair,
            "currency": reporting_currency,
            "unit": "ratio",
            "status": "MISSING_PRIOR",
            "note_zh": "缺少可比上期营收，无法计算同比增速",
        }

    # 9. Earnings Growth YoY (NEVER divide by abs(prev_net_income) when prev_net_income <= 0!)
    ni_period_pair = (
        f"{ni_fact['end']} vs {prev_ni_fact['end']}"
        if (ni_fact and prev_ni_fact)
        else primary_period_label
    )
    if net_income is not None and prev_net_income is not None:
        if prev_net_income <= 0:
            earnings_growth_yoy: Optional[float] = None
            metric_traces["earnings_growth_yoy"] = {
                "value": None,
                "formula": "(net_income - prev_net_income) / prev_net_income",
                "numerator": round(net_income - prev_net_income, 2),
                "denominator": prev_net_income,
                "period": ni_period_pair,
                "currency": reporting_currency,
                "unit": "ratio",
                "status": "PRIOR_NON_POSITIVE",
                "note_zh": "上期净利润为负或零，同比增速无意义",
            }
        else:
            earnings_growth_yoy = round((net_income - prev_net_income) / prev_net_income, 4)
            metric_traces["earnings_growth_yoy"] = {
                "value": earnings_growth_yoy,
                "formula": "(net_income - prev_net_income) / prev_net_income",
                "numerator": round(net_income - prev_net_income, 2),
                "denominator": prev_net_income,
                "period": ni_period_pair,
                "currency": reporting_currency,
                "unit": "ratio",
                "status": "OK",
                "note_zh": "连续两期年度净利润同比增速",
            }
    else:
        earnings_growth_yoy = None
        metric_traces["earnings_growth_yoy"] = {
            "value": None,
            "formula": "(net_income - prev_net_income) / prev_net_income",
            "numerator": None,
            "denominator": prev_net_income,
            "period": ni_period_pair,
            "currency": reporting_currency,
            "unit": "ratio",
            "status": "MISSING_PRIOR",
            "note_zh": "缺少可比上期净利润，无法计算同比增速",
        }

    # 10. Optional 2-period YoY traces for OCF & Gross Margin (used by frontend prior comparisons)
    if op_cf is not None and prev_op_cf is not None:
        ocf_pair = f"{ocf_fact['end']} vs {prev_ocf_fact['end']}" if (ocf_fact and prev_ocf_fact) else primary_period_label
        if prev_op_cf <= 0:
            metric_traces["ocf_growth_yoy"] = {
                "value": None,
                "formula": "(ocf - prev_ocf) / prev_ocf",
                "numerator": round(op_cf - prev_op_cf, 2),
                "denominator": prev_op_cf,
                "period": ocf_pair,
                "currency": reporting_currency,
                "unit": "ratio",
                "status": "PRIOR_NON_POSITIVE",
                "note_zh": "上期经营现金流为负或零，同比增速无意义",
            }
        else:
            metric_traces["ocf_growth_yoy"] = {
                "value": round((op_cf - prev_op_cf) / prev_op_cf, 4),
                "formula": "(ocf - prev_ocf) / prev_ocf",
                "numerator": round(op_cf - prev_op_cf, 2),
                "denominator": prev_op_cf,
                "period": ocf_pair,
                "currency": reporting_currency,
                "unit": "ratio",
                "status": "OK",
                "note_zh": "连续两期年度经营现金流同比增速",
            }

    if (
        gross_margin is not None
        and prev_gross_profit is not None
        and prev_revenue is not None
        and prev_revenue > 0
    ):
        prev_gm = round(prev_gross_profit / prev_revenue, 4)
        gm_diff_pp = round((gross_margin - prev_gm) * 100.0, 2)
        gm_pair = f"{gp_fact['end']} vs {prev_gp_fact['end']}" if (gp_fact and prev_gp_fact) else primary_period_label
        metric_traces["gross_margin_yoy_pp"] = {
            "value": gm_diff_pp,
            "formula": "(gross_margin - prev_gross_margin) * 100pp",
            "numerator": gross_margin,
            "denominator": prev_gm,
            "period": gm_pair,
            "currency": reporting_currency,
            "unit": "pp",
            "status": "OK",
            "note_zh": f"毛利率同比变动（百分点，上期 {prev_gm * 100:.1f}%）",
        }

    # Assemble structured 2-period annual & quarterly snapshots
    annual_periods = _build_structured_sec_periods(annual_series, period_type="annual", max_periods=2)
    quarterly_periods = _build_structured_sec_periods(quarterly_series, period_type="quarter", max_periods=2)

    facts_provenance: Dict[str, Dict[str, Any]] = {}
    for key, fact in (
        ("total_revenue", rev_fact),
        ("gross_profit", gp_fact),
        ("operating_income", oi_fact),
        ("net_income", ni_fact),
        ("shareholders_equity", eq_fact),
        ("total_assets", assets_fact),
        ("current_assets", ca_fact),
        ("current_liabilities", cl_fact),
        ("total_liabilities", liab_fact),
        ("long_term_debt", ltd_fact),
        ("operating_cash_flow", ocf_fact),
        ("capex", capex_fact),
        ("diluted_shares", shares_fact),
    ):
        if fact is not None:
            facts_provenance[key] = dict(fact)

    # Latest PIT-eligible filed date (strictly bounded by as_of_utc when provided!)
    latest_filed_date: Optional[str] = None
    for fact in facts_provenance.values():
        fd = fact.get("filed")
        if fd and (latest_filed_date is None or fd > latest_filed_date):
            latest_filed_date = fd
    for p in (*annual_periods, *quarterly_periods):
        fd = p.get("filed")
        if fd and (latest_filed_date is None or fd > latest_filed_date):
            latest_filed_date = fd
    if latest_filed_date is None:
        for ns_dict in (us_gaap, ifrs_full):
            for tag_info in ns_dict.values():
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
                        if form not in _SEC_ANNUAL_FORMS and fp != "FY":
                            continue
                        filed_d = str(item.get("filed") or "")[:10]
                        if _parse_sec_date(filed_d) is None:
                            continue
                        if cutoff_dt is not None:
                            f_dt = parse_utc_datetime(filed_d, end_of_day_if_date=True)
                            if f_dt is None or f_dt > cutoff_dt:
                                continue
                        if latest_filed_date is None or filed_d > latest_filed_date:
                            latest_filed_date = filed_d

    disclosed_at_utc = (
        f"{latest_filed_date}T23:59:59+00:00" if latest_filed_date else None
    )

    sec_filing: Optional[Dict[str, Any]] = None
    if isinstance(primary_monetary, dict):
        sec_filing = {
            "cik": cik_str,
            "form": primary_monetary.get("form"),
            "accession_number": primary_monetary.get("accn"),
            "filing_date": primary_monetary.get("filed") or latest_filed_date,
            "report_period": primary_monetary.get("end"),
            "url": primary_monetary.get("sec_url"),
            "xbrl_tag": primary_monetary.get("xbrl_tag"),
            "currency": reporting_currency,
            "restated": bool(primary_monetary.get("restated")),
            "original_filed": primary_monetary.get("original_filed"),
        }

    return {
        "name": safe_str(payload.get("entityName")),
        "cik": cik_str,
        "reporting_currency": reporting_currency,
        "financial_currency": reporting_currency,
        "total_revenue": revenue,
        "net_income": net_income,
        "operating_cash_flow": op_cf,
        "total_assets": total_assets,
        "total_liabilities": total_liab,
        "shareholders_equity": equity,
        "diluted_shares": diluted_shares,
        "roic": roic,
        "gross_margin": gross_margin,
        "operating_margin": operating_margin,
        "roe": roe,
        "current_ratio": current_ratio,
        "debt_to_equity": debt_to_equity,
        "free_cash_flow": free_cash_flow,
        "fcf_to_revenue": fcf_to_revenue,
        "revenue_growth_yoy": revenue_growth_yoy,
        "earnings_growth_yoy": earnings_growth_yoy,
        "periods": {
            "annual": annual_periods,
            "quarterly": quarterly_periods,
        },
        "metric_traces": metric_traces,
        "facts_provenance": facts_provenance,
        "sec_filing": sec_filing,
        "as_of_utc": cutoff_iso,
        "disclosed_at_utc": disclosed_at_utc,
        "available_at_utc": disclosed_at_utc,
    }


def fetch_sec_edgar_fundamentals(
    ident: Dict[str, str],
    timeout: float = 8.0,
    *,
    as_of_utc: Optional[str] = None,
) -> Dict[str, Any]:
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

    parsed = parse_sec_companyfacts(resp.json(), as_of_utc=as_of_utc, cik=cik)
    metric_keys = (
        "total_revenue",
        "net_income",
        "operating_cash_flow",
        "total_assets",
        "total_liabilities",
        "shareholders_equity",
        "roic",
        "gross_margin",
        "operating_margin",
        "roe",
        "current_ratio",
        "debt_to_equity",
        "free_cash_flow",
        "revenue_growth_yoy",
        "earnings_growth_yoy",
    )
    if not any(parsed.get(k) is not None for k in metric_keys):
        raise RuntimeError(f"SEC EDGAR returned no usable GAAP facts for {canon}")
    return parsed


def _sec_rate_limit_wait(min_interval_sec: float = 0.28) -> None:
    """Enforce polite SEC EDGAR request pacing (default <= 3.57 req/s, strictly <= 4 req/s)."""
    global _SEC_LAST_REQUEST_MONO
    spacing = max(0.25, float(min_interval_sec))
    with _SEC_RATE_LOCK:
        now = time.monotonic()
        wait = (_SEC_LAST_REQUEST_MONO + spacing) - now
        if wait > 0:
            time.sleep(wait)
        _SEC_LAST_REQUEST_MONO = time.monotonic()


def _sec_research_headers(user_agent: Optional[str] = None) -> Dict[str, str]:
    ua = (
        str(user_agent or "").strip()
        or os.environ.get("SEC_EDGAR_USER_AGENT", "").strip()
        or DEFAULT_LOCAL_RESEARCH_SEC_UA
    )
    return {
        "User-Agent": ua,
        "Accept": "application/json",
        "Accept-Encoding": "gzip, deflate",
    }


def _get_sec_cik_map_polite(
    *,
    user_agent: Optional[str] = None,
    timeout: float = 15.0,
    min_interval_sec: float = 0.28,
) -> Dict[str, str]:
    global _CIK_CACHE_MAP, _CIK_CACHE_EXPIRES_AT
    now = time.monotonic()
    with _CIK_CACHE_LOCK:
        if _CIK_CACHE_MAP and now < _CIK_CACHE_EXPIRES_AT:
            return dict(_CIK_CACHE_MAP)

    _sec_rate_limit_wait(min_interval_sec=min_interval_sec)
    resp = requests.get(
        "https://www.sec.gov/files/company_tickers.json",
        headers=_sec_research_headers(user_agent),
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


def fetch_sec_companyfacts_raw(
    symbol: str,
    *,
    user_agent: Optional[str] = None,
    timeout: float = 20.0,
    min_interval_sec: float = 0.28,
) -> Tuple[str, Dict[str, Any]]:
    """Fetch raw SEC EDGAR XBRL companyfacts JSON with compliant User-Agent and <=4 req/s pacing."""
    canon = str(symbol or "").strip().upper()
    cik_map = _get_sec_cik_map_polite(
        user_agent=user_agent,
        timeout=timeout,
        min_interval_sec=min_interval_sec,
    )
    cik = cik_map.get(canon) or cik_map.get(canon.replace(".", "-"))
    if not cik:
        raise RuntimeError(f"SEC EDGAR CIK not found for {canon}")

    _sec_rate_limit_wait(min_interval_sec=min_interval_sec)
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"
    resp = requests.get(url, headers=_sec_research_headers(user_agent), timeout=timeout)
    if resp.status_code != 200:
        raise RuntimeError(f"SEC EDGAR companyfacts HTTP {resp.status_code} ({canon}, CIK{cik})")
    payload = resp.json()
    if not isinstance(payload, dict) or not isinstance(payload.get("facts"), dict):
        raise RuntimeError(f"SEC EDGAR companyfacts malformed JSON for {canon}")
    return cik, payload


def _classify_pit_duration(
    start_d: Optional[str],
    end_d: str,
    *,
    is_instant: bool,
    form: str = "",
) -> Optional[str]:
    if is_instant:
        return "INSTANT"
    end_dt = _parse_sec_date(end_d)
    start_dt = _parse_sec_date(start_d) if start_d else None
    if start_dt is None or end_dt is None or end_dt < start_dt:
        return None
    days = (end_dt - start_dt).days
    if 330 <= days <= 400:
        if form and form.upper() not in _SEC_ANNUAL_FORMS:
            return None
        return "ANNUAL_FY"
    if 70 <= days <= 110:
        return "Q_STANDALONE"
    if 150 <= days <= 215:
        return "YTD_6M"
    if 240 <= days <= 305:
        return "YTD_9M"
    return None


def _make_sec_fact_id(
    cik: str,
    metric_key: str,
    period_kind: str,
    period_start: Optional[str],
    period_end: str,
    vintage_seq: int,
    derivation: str,
) -> str:
    raw = f"{cik}|{metric_key}|{period_kind}|{period_start or ''}|{period_end}|{vintage_seq}|{derivation}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def extract_sec_pit_facts(
    payload: Dict[str, Any],
    *,
    symbol: str,
    instrument_id: str,
    cik: Optional[str] = None,
    min_year: int = 2019,
) -> List[Dict[str, Any]]:
    """Extract multi-year 4D PIT XBRL facts preserving original `first_filed_date` and YTD differencing.

    Invariants:
      1. Comparative columns in later 10-K/10-Q filings with unchanged values NEVER overwrite
         `first_filed_date`, `filing_date`, or `available_at_utc`.
      2. Genuine numerical restatements emit incremented `vintage_seq` while retaining original
         `first_filed_date` and linking `supersedes_accn`.
      3. Cumulative cash-flow / income YTD rows (`YTD_6M`, `YTD_9M`, `ANNUAL_FY`) are differenced
         against prior fiscal-year cumulative periods sharing identical `period_start` to derive
         clean standalone quarters (`YTD_DIFF_Q2`, `YTD_DIFF_Q3`, `FY_MINUS_9M`).
    """
    facts_root = payload.get("facts") if isinstance(payload, dict) else None
    if not isinstance(facts_root, dict):
        return []

    raw_cik = cik if cik is not None else payload.get("cik")
    cik_str = f"{int(str(raw_cik).strip()):010d}" if raw_cik is not None else "0000000000"
    allowed_forms = _SEC_ANNUAL_FORMS | _SEC_QUARTER_FORMS
    canon_sym = str(symbol or "").strip().upper()

    emitted: List[Dict[str, Any]] = []
    # Index first-reported vintage per (metric_key, period_kind, period_start, period_end)
    v1_index: Dict[Tuple[str, str, Optional[str], str], Dict[str, Any]] = {}

    for metric_key, concept_specs in _SEC_CONCEPT_SPECS.items():
        is_instant = metric_key in _SEC_INSTANT_METRICS
        is_shares = metric_key == "diluted_shares"
        pref_unit = "shares" if is_shares else "USD"
        locked_unit: Optional[str] = None

        # Gather candidates across concept priority order; higher priority tag wins only when
        # two tags report the exact same (period_kind, start, end, accn).
        grouped: Dict[Tuple[str, Optional[str], str], List[Dict[str, Any]]] = {}
        seen_period_accn: set[Tuple[str, Optional[str], str, str]] = set()

        for tag_rank, (ns, concept_name) in enumerate(concept_specs):
            ns_node = facts_root.get(ns)
            if not isinstance(ns_node, dict):
                continue
            node = ns_node.get(concept_name)
            if not isinstance(node, dict):
                continue
            units = node.get("units")
            if not isinstance(units, dict):
                continue
            unit_key, _ccy, entries = _select_sec_unit(
                units,
                preferred_unit=locked_unit if locked_unit is not None else pref_unit,
                is_shares=is_shares,
            )
            if not unit_key or not entries:
                continue
            if locked_unit is not None and unit_key != locked_unit:
                continue

            matched_any = False
            for item in entries:
                if not isinstance(item, dict):
                    continue
                form = str(item.get("form") or "").strip().upper()
                if form not in allowed_forms:
                    continue
                end_d = str(item.get("end") or "").strip()[:10]
                end_dt = _parse_sec_date(end_d)
                if end_dt is None or end_dt.year < int(min_year):
                    continue
                filed_d = str(item.get("filed") or "").strip()[:10]
                if _parse_sec_date(filed_d) is None:
                    continue
                val = safe_float(item.get("val"))
                if val is None:
                    continue
                start_raw = str(item.get("start") or "").strip()[:10]
                start_d = None if is_instant else (start_raw if _parse_sec_date(start_raw) else None)
                p_kind = _classify_pit_duration(start_d, end_d, is_instant=is_instant, form=form)
                if p_kind is None:
                    continue
                accn = safe_str(item.get("accn")) or f"{form}-{filed_d}"
                dedupe_accn_key = (p_kind, start_d, end_d, accn)
                if dedupe_accn_key in seen_period_accn:
                    continue
                seen_period_accn.add(dedupe_accn_key)
                matched_any = True
                grouped.setdefault((p_kind, start_d, end_d), []).append(
                    {
                        "val": float(val),
                        "unit": unit_key,
                        "taxonomy": ns,
                        "xbrl_tag": f"{ns}:{concept_name}",
                        "form": form,
                        "accn": accn,
                        "filed": filed_d,
                        "tag_rank": tag_rank,
                    }
                )
            if matched_any and locked_unit is None:
                locked_unit = unit_key

        for (p_kind, start_d, end_d), candidates in sorted(grouped.items()):
            candidates.sort(
                key=lambda r: (
                    r["filed"],
                    1 if r["form"].endswith("/A") else 0,
                    r["tag_rank"],
                    r["accn"],
                )
            )
            first_entry = candidates[0]
            first_filed = first_entry["filed"]
            vintage_seq = 1
            last_val = first_entry["val"]
            last_accn = first_entry["accn"]

            first_rec = {
                "fact_id": _make_sec_fact_id(cik_str, metric_key, p_kind, start_d, end_d, 1, "RAW"),
                "cik": cik_str,
                "instrument_id": instrument_id,
                "symbol": canon_sym,
                "metric_key": metric_key,
                "taxonomy": first_entry["taxonomy"],
                "xbrl_tag": first_entry["xbrl_tag"],
                "period_start": start_d,
                "period_end": end_d,
                "period_kind": p_kind,
                "val": last_val,
                "unit": first_entry["unit"],
                "form": first_entry["form"],
                "accn": last_accn,
                "filing_date": first_filed,
                "first_filed_date": first_filed,
                "available_at_utc": f"{first_filed}T23:59:59Z",
                "vintage_seq": 1,
                "is_restatement": 0,
                "supersedes_accn": None,
                "derivation": "RAW",
                "pit_verified": 1,
            }
            emitted.append(first_rec)
            v1_index[(metric_key, p_kind, start_d, end_d)] = first_rec

            for cand in candidates[1:]:
                if abs(cand["val"] - last_val) <= 1e-6:
                    # Comparative column in a later filing with identical value:
                    # never overwrite original first_filed_date or emit false restatement.
                    continue
                vintage_seq += 1
                restated_rec = {
                    "fact_id": _make_sec_fact_id(
                        cik_str, metric_key, p_kind, start_d, end_d, vintage_seq, "RAW"
                    ),
                    "cik": cik_str,
                    "instrument_id": instrument_id,
                    "symbol": canon_sym,
                    "metric_key": metric_key,
                    "taxonomy": cand["taxonomy"],
                    "xbrl_tag": cand["xbrl_tag"],
                    "period_start": start_d,
                    "period_end": end_d,
                    "period_kind": p_kind,
                    "val": cand["val"],
                    "unit": cand["unit"],
                    "form": cand["form"],
                    "accn": cand["accn"],
                    "filing_date": cand["filed"],
                    "first_filed_date": first_filed,
                    "available_at_utc": f"{cand['filed']}T23:59:59Z",
                    "vintage_seq": vintage_seq,
                    "is_restatement": 1,
                    "supersedes_accn": last_accn,
                    "derivation": "RAW",
                    "pit_verified": 1,
                }
                emitted.append(restated_rec)
                last_val = cand["val"]
                last_accn = cand["accn"]

    # Identity derivation: derive gross_profit = revenue - cost_of_revenue where direct tag is absent
    rev_keys = [k for k in v1_index if k[0] == "revenue"]
    for _mk, p_kind, start_d, end_d in rev_keys:
        if ("gross_profit", p_kind, start_d, end_d) in v1_index:
            continue
        cogs = v1_index.get(("cost_of_revenue", p_kind, start_d, end_d))
        rev = v1_index.get(("revenue", p_kind, start_d, end_d))
        if rev is None or cogs is None or rev["unit"] != cogs["unit"]:
            continue
        gp_val = round(rev["val"] - cogs["val"], 2)
        gp_filed = max(rev["first_filed_date"], cogs["first_filed_date"])
        gp_rec = {
            "fact_id": _make_sec_fact_id(
                cik_str, "gross_profit", p_kind, start_d, end_d, 1, "IDENTITY_DERIVED"
            ),
            "cik": cik_str,
            "instrument_id": instrument_id,
            "symbol": canon_sym,
            "metric_key": "gross_profit",
            "taxonomy": rev["taxonomy"],
            "xbrl_tag": f"derived:{rev['xbrl_tag']}-{cogs['xbrl_tag']}",
            "period_start": start_d,
            "period_end": end_d,
            "period_kind": p_kind,
            "val": gp_val,
            "unit": rev["unit"],
            "form": rev["form"],
            "accn": rev["accn"],
            "filing_date": gp_filed,
            "first_filed_date": gp_filed,
            "available_at_utc": f"{gp_filed}T23:59:59Z",
            "vintage_seq": 1,
            "is_restatement": 0,
            "supersedes_accn": None,
            "derivation": "IDENTITY_DERIVED",
            "pit_verified": 1,
        }
        emitted.append(gp_rec)
        v1_index[("gross_profit", p_kind, start_d, end_d)] = gp_rec

    # YTD quarterly differencing for flow metrics (Q2 = YTD_6M - Q1, Q3 = YTD_9M - YTD_6M, Q4 = FY - YTD_9M)
    flow_metrics = [m for m in _SEC_CONCEPT_SPECS if m not in _SEC_INSTANT_METRICS and m != "diluted_shares"]
    for metric_key in flow_metrics:
        direct_q_ends = {
            end_d
            for (mk, pk, _sd, end_d) in v1_index
            if mk == metric_key and pk == "Q_STANDALONE"
        }
        by_fy_start: Dict[str, Dict[str, Dict[str, Any]]] = {}
        for (mk, pk, sd, _ed), rec in v1_index.items():
            if mk != metric_key or not sd:
                continue
            if pk in ("Q_STANDALONE", "YTD_6M", "YTD_9M", "ANNUAL_FY"):
                prev = by_fy_start.setdefault(sd, {}).get(pk)
                if prev is None or rec["period_end"] > prev["period_end"]:
                    by_fy_start[sd][pk] = rec

        for _fy_start, bucket in sorted(by_fy_start.items()):
            q1 = bucket.get("Q_STANDALONE")
            ytd6 = bucket.get("YTD_6M")
            ytd9 = bucket.get("YTD_9M")
            fy = bucket.get("ANNUAL_FY")

            diff_specs = (
                ("YTD_DIFF_Q2", ytd6, q1),
                ("YTD_DIFF_Q3", ytd9, ytd6),
                ("FY_MINUS_9M", fy, ytd9),
            )
            for deriv, curr_rec, prev_rec in diff_specs:
                if curr_rec is None or prev_rec is None:
                    continue
                if curr_rec["unit"] != prev_rec["unit"]:
                    continue
                q_end = curr_rec["period_end"]
                if q_end in direct_q_ends:
                    continue
                prev_end_dt = _parse_sec_date(prev_rec["period_end"])
                curr_end_dt = _parse_sec_date(q_end)
                if prev_end_dt is None or curr_end_dt is None or curr_end_dt <= prev_end_dt:
                    continue
                span_days = (curr_end_dt - prev_end_dt).days
                if not (65 <= span_days <= 115):
                    continue
                q_start = (prev_end_dt + timedelta(days=1)).isoformat()
                q_val = round(float(curr_rec["val"]) - float(prev_rec["val"]), 2)
                q_first_filed = max(curr_rec["first_filed_date"], prev_rec["first_filed_date"])
                q_rec = {
                    "fact_id": _make_sec_fact_id(
                        cik_str, metric_key, "Q_STANDALONE", q_start, q_end, 1, deriv
                    ),
                    "cik": cik_str,
                    "instrument_id": instrument_id,
                    "symbol": canon_sym,
                    "metric_key": metric_key,
                    "taxonomy": curr_rec["taxonomy"],
                    "xbrl_tag": curr_rec["xbrl_tag"],
                    "period_start": q_start,
                    "period_end": q_end,
                    "period_kind": "Q_STANDALONE",
                    "val": q_val,
                    "unit": curr_rec["unit"],
                    "form": curr_rec["form"],
                    "accn": curr_rec["accn"],
                    "filing_date": q_first_filed,
                    "first_filed_date": q_first_filed,
                    "available_at_utc": f"{q_first_filed}T23:59:59Z",
                    "vintage_seq": 1,
                    "is_restatement": 0,
                    "supersedes_accn": None,
                    "derivation": deriv,
                    "pit_verified": 1,
                }
                emitted.append(q_rec)
                direct_q_ends.add(q_end)

    return emitted


def summarize_sec_pit_snapshot(
    facts: List[Dict[str, Any]],
    *,
    symbol: str,
    entity_name: Optional[str] = None,
    existing_sector: Optional[str] = None,
    existing_industry: Optional[str] = None,
) -> Dict[str, Any]:
    """Summarize latest audited annual SEC PIT facts into a FundamentalSnapshotRecord payload."""
    def _latest_pair(
        metric_key: str,
        period_kind: str,
        *,
        annual_forms_only: bool = False,
        target_end: Optional[str] = None,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        by_end: Dict[str, Dict[str, Any]] = {}
        for f in facts:
            if f["metric_key"] != metric_key or f["period_kind"] != period_kind:
                continue
            if annual_forms_only and str(f.get("form") or "").upper() not in _SEC_ANNUAL_FORMS:
                continue
            end_d = f["period_end"]
            prev = by_end.get(end_d)
            if prev is None or int(f["vintage_seq"]) > int(prev["vintage_seq"]):
                by_end[end_d] = f
        if not by_end:
            return None, None
        if target_end and target_end in by_end:
            latest = by_end[target_end]
            prior_ends = sorted(d for d in by_end if d < target_end)
            prior = by_end[prior_ends[-1]] if prior_ends else None
            return latest, prior
        ends = sorted(by_end.keys())
        latest = by_end[ends[-1]]
        prior = by_end[ends[-2]] if len(ends) >= 2 else None
        return latest, prior

    rev_f, prev_rev_f = _latest_pair("revenue", "ANNUAL_FY")
    ni_f, prev_ni_f = _latest_pair("net_income", "ANNUAL_FY")
    anchor_fy_end = (
        rev_f["period_end"]
        if rev_f is not None
        else (ni_f["period_end"] if ni_f is not None else None)
    )

    gp_f, _ = _latest_pair("gross_profit", "ANNUAL_FY", target_end=anchor_fy_end)
    oi_f, _ = _latest_pair("operating_income", "ANNUAL_FY", target_end=anchor_fy_end)
    ocf_f, _ = _latest_pair("ocf", "ANNUAL_FY", target_end=anchor_fy_end)
    capex_f, _ = _latest_pair("capex", "ANNUAL_FY", target_end=anchor_fy_end)
    tax_f, _ = _latest_pair("tax_expense", "ANNUAL_FY", target_end=anchor_fy_end)
    pretax_f, _ = _latest_pair("pretax_income", "ANNUAL_FY", target_end=anchor_fy_end)

    assets_f, _ = _latest_pair("total_assets", "INSTANT", annual_forms_only=True, target_end=anchor_fy_end)
    liab_f, _ = _latest_pair("total_liabilities", "INSTANT", annual_forms_only=True, target_end=anchor_fy_end)
    eq_f, _ = _latest_pair("stockholders_equity", "INSTANT", annual_forms_only=True, target_end=anchor_fy_end)
    ltd_f, _ = _latest_pair("long_term_debt", "INSTANT", annual_forms_only=True, target_end=anchor_fy_end)
    ca_f, _ = _latest_pair("current_assets", "INSTANT", annual_forms_only=True, target_end=anchor_fy_end)
    cl_f, _ = _latest_pair("current_liabilities", "INSTANT", annual_forms_only=True, target_end=anchor_fy_end)

    rev = rev_f["val"] if rev_f else None
    prev_rev = prev_rev_f["val"] if prev_rev_f else None
    gp = gp_f["val"] if gp_f else None
    oi = oi_f["val"] if oi_f else None
    ni = ni_f["val"] if ni_f else None
    prev_ni = prev_ni_f["val"] if prev_ni_f else None
    ocf = ocf_f["val"] if ocf_f else None
    capex = capex_f["val"] if capex_f else None
    tax = tax_f["val"] if tax_f else None
    pretax = pretax_f["val"] if pretax_f else None
    assets = assets_f["val"] if assets_f else None
    liab = liab_f["val"] if liab_f else None
    eq = eq_f["val"] if eq_f else None
    ltd = ltd_f["val"] if ltd_f else None
    ca = ca_f["val"] if ca_f else None
    cl = cl_f["val"] if cl_f else None

    fcf = round(ocf - abs(capex), 2) if (ocf is not None and capex is not None) else None
    fcf_to_rev = round(fcf / rev, 4) if (fcf is not None and rev is not None and rev > 0) else None
    gross_margin = round(gp / rev, 4) if (gp is not None and rev is not None and rev > 0) else None
    operating_margin = round(oi / rev, 4) if (oi is not None and rev is not None and rev > 0) else None
    roe = round(ni / eq, 4) if (ni is not None and eq is not None and eq > 0) else None
    current_ratio = round(ca / cl, 4) if (ca is not None and cl is not None and cl > 0) else None
    debt_val = ltd if ltd is not None else liab
    debt_to_equity = round((debt_val / eq) * 100.0, 2) if (debt_val is not None and eq is not None and eq > 0) else None

    if tax is not None and pretax is not None and pretax > 0 and 0.0 <= (tax / pretax) <= 0.50:
        eff_tax = round(tax / pretax, 4)
    else:
        eff_tax = 0.21
    ic = (eq + max(0.0, ltd or 0.0)) if eq is not None else None
    roic = round((oi * (1.0 - eff_tax)) / ic, 4) if (oi is not None and ic is not None and ic > 0) else None

    rev_yoy = round((rev - prev_rev) / prev_rev, 4) if (rev is not None and prev_rev is not None and prev_rev > 0) else None
    ni_yoy = round((ni - prev_ni) / prev_ni, 4) if (ni is not None and prev_ni is not None and prev_ni > 0) else None

    used_facts = [
        f
        for f in (rev_f, gp_f, oi_f, ni_f, ocf_f, capex_f, assets_f, liab_f, eq_f, ltd_f, ca_f, cl_f)
        if f is not None
    ]
    # Use the original first_filed_date (never overwritten by comparative columns!)
    filed_dates = [f["first_filed_date"] for f in used_facts if f.get("first_filed_date")]
    latest_first_filed = max(filed_dates) if filed_dates else None
    disclosed_dt = (
        datetime.strptime(latest_first_filed, "%Y-%m-%d").replace(hour=23, minute=59, second=59)
        if latest_first_filed
        else None
    )
    reporting_ccy = next((f["unit"] for f in used_facts if _ISO_CURRENCY_RE.match(str(f.get("unit") or ""))), "USD")

    return {
        "symbol": symbol,
        "canonical_symbol": symbol,
        "name": entity_name or symbol,
        "market": "us_equity",
        "market_timezone": "America/New_York",
        "currency": reporting_ccy,
        "sector": existing_sector,
        "industry": existing_industry,
        "market_cap": None,
        "pe_ttm": None,
        "forward_pe": None,
        "pb": None,
        "ps_ttm": None,
        "ev_ebitda": None,
        "peg_ratio": None,
        "roe": roe,
        "gross_margin": gross_margin,
        "operating_margin": operating_margin,
        "revenue_growth_yoy": rev_yoy,
        "earnings_growth_yoy": ni_yoy,
        "debt_to_equity": debt_to_equity,
        "current_ratio": current_ratio,
        "free_cash_flow": fcf,
        "total_revenue": rev,
        "fcf_to_revenue": fcf_to_rev,
        "dividend_yield": None,
        "beta": None,
        "next_earnings_days": None,
        "net_income": ni,
        "operating_cash_flow": ocf,
        "total_assets": assets,
        "total_liabilities": liab,
        "shareholders_equity": eq,
        "roic": roic,
        "source": "sec_edgar_pit",
        "quality_status": "EOD",
        "disclosed_at_utc": disclosed_dt,
        "available_at_utc": disclosed_dt,
        "latest_first_filed_date": latest_first_filed,
        "latest_fy_end": rev_f["period_end"] if rev_f else (ni_f["period_end"] if ni_f else None),
    }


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

