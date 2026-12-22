import csv
import io
import logging
import math
import random
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence
from zoneinfo import ZoneInfo

import requests

from data_gateway.faults import FAULT_RATE_LIMITED, classify_provider_fault, sanitize_failure_detail
from data_gateway.quality import QualityStatus, assess_bar_series_quality, assess_data_quality
from data_gateway.bar_validation import (
    BarSeriesValidationError,
    aggregate_60m_bars_to_4h_result,
    validate_bar_series,
)
from data_gateway.symbols import (
    crypto_binance_symbol,
    crypto_okx_inst_id,
    default_exchange_for,
    resolve_symbol_identity,
)

HTTP_HEADERS: Dict[str, str] = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json,text/plain,*/*",
}

logger = logging.getLogger(__name__)

_yf_module: Any = None


def _get_yf() -> Any:
    """Lazily import yfinance on first use while honoring `providers.yf` monkeypatches."""
    global _yf_module
    override = globals().get("yf")
    if override is not None:
        return override
    if _yf_module is None:
        import yfinance as _yf_imported

        _yf_module = _yf_imported
    return _yf_module


def __getattr__(name: str) -> Any:
    if name == "yf":
        mod = _get_yf()
        globals()["yf"] = mod
        return mod
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

MARKET_BAR_PROVIDERS: Dict[str, List[str]] = {
    "us_equity": ["yahoo_v8", "yfinance", "cboe_cdn", "nasdaq_api", "polygon", "alpha_vantage", "tencent", "stooq"],
    "hk_equity": ["yahoo_v8", "tencent", "yfinance"],
    "a_share": ["tencent", "yahoo_v8", "yfinance"],
    "crypto": ["okx_public", "binance_public", "yahoo_v8", "yfinance"],
}

MARKET_QUOTE_PROVIDERS: Dict[str, List[str]] = {
    "us_equity": [
        "yahoo_v8",
        "yfinance",
        "cboe_cdn",
        "nasdaq_api",
        "finnhub",
        "polygon",
        "fmp",
        "federal_reserve",
        "tencent_rt",
    ],
    "hk_equity": ["yahoo_v8", "tencent_rt", "yfinance"],
    "a_share": ["tencent_rt", "yahoo_v8", "yfinance"],
    "crypto": ["okx_public", "binance_public", "yahoo_v8", "yfinance"],
}

_TENCENT_US_SUFFIXES = (".OQ", ".N", ".AM")


@dataclass
class BarFetchResult:
    bars: List[Dict[str, Any]]
    source: str
    adjustment_mode: str  # "adjusted" | "qfq" | "unadjusted"
    meta: Dict[str, Any] = field(default_factory=dict)


def _strict_provider_bars(
    bars: List[Dict[str, Any]],
    *,
    ident: Dict[str, str],
    interval: str,
    require_closed: bool,
) -> tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Filter provider bars through the strict validator and keep audit evidence."""
    validation = validate_bar_series(
        bars,
        interval=interval,
        market=ident.get("market"),
        timezone_name=ident.get("timezone") or "UTC",
        require_closed=require_closed,
    )
    meta = {"bar_validation": validation.metadata()}
    if not validation.valid_bars:
        raise BarSeriesValidationError(validation)
    return validation.valid_bars, meta


def safe_float(val: Any) -> Optional[float]:
    """Convert value to a finite float, rejecting None, bool, NaN, and Inf."""
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def safe_str(val: Any) -> Optional[str]:
    if not isinstance(val, str):
        return None
    cleaned = val.strip()
    return cleaned if cleaned else None


def _intraday_minute_stamp(raw: str) -> Optional[str]:
    """Return 'YYYY-MM-DD HH:MM' for a timestamp that carries a clock time, else None."""
    text = raw.strip().replace("T", " ")
    if len(text) < 16:
        return None
    date_part = text[:10]
    clock_part = text[11:]
    hh = clock_part[:2]
    mm = clock_part[3:5]
    if len(clock_part) < 5 or clock_part[2] != ":" or not (hh.isdigit() and mm.isdigit()):
        return None
    hour = int(hh)
    minute = int(mm)
    if hour > 23 or minute > 59:
        return None
    return f"{date_part} {hour:02d}:{minute:02d}"


def sanitize_ohlcv_bar(
    date_str: Any,
    open_val: Any,
    high_val: Any,
    low_val: Any,
    close_val: Any,
    volume_val: Any,
    volume_multiplier: float = 1.0,
    *,
    price_decimals: int = 8,
    volume_decimals: int = 8,
    min_price: float = 5e-5,
    intraday: bool = False,
) -> Optional[Dict[str, Any]]:
    """Validate and sanitize a single OHLCV bar across all providers while preserving float64 precision.

    ``intraday=False`` (default) keeps the legacy daily contract: the timestamp is
    truncated to ``YYYY-MM-DD``.  ``intraday=True`` preserves the clock time as
    ``YYYY-MM-DD HH:MM`` (seconds dropped) so minute/hour bars keep the timestamp
    that :func:`data_gateway.bar_validation.validate_bar_series` requires; without
    it every 60m bar from Tencent/CN/HK feeds is rejected as MISSING_BAR_TIME.
    """
    if not isinstance(date_str, str):
        return None
    raw_clean = date_str.strip()
    d_clean = raw_clean[:10]
    if len(d_clean) != 10 or d_clean[4] != "-" or d_clean[7] != "-":
        return None
    try:
        date.fromisoformat(d_clean)
    except ValueError:
        return None
    if intraday:
        intraday_stamp = _intraday_minute_stamp(raw_clean)
        if intraday_stamp is None:
            return None
        d_clean = intraday_stamp

    o = safe_float(open_val)
    h = safe_float(high_val)
    l = safe_float(low_val)
    c = safe_float(close_val)
    if o is None or h is None or l is None or c is None:
        return None
    if o < min_price or h < min_price or l < min_price or c < min_price:
        return None
    if h < l:
        return None
    if h < max(o, c) or l > min(o, c):
        return None

    o_r = round(o, price_decimals)
    h_r = round(h, price_decimals)
    l_r = round(l, price_decimals)
    c_r = round(c, price_decimals)
    if o_r <= 0 or h_r <= 0 or l_r <= 0 or c_r <= 0:
        return None
    if h_r < max(o_r, c_r) or l_r > min(o_r, c_r):
        return None

    v = safe_float(volume_val)
    mult = safe_float(volume_multiplier)
    if v is None or v < 0 or mult is None or mult < 0:
        return None
    v_scaled = v * mult
    if not math.isfinite(v_scaled) or v_scaled < 0:
        return None
    v_r = round(v_scaled, volume_decimals)
    if not math.isfinite(v_r) or v_r < 0.0:
        return None

    return {
        "date": d_clean,
        "open": o_r,
        "high": h_r,
        "low": l_r,
        "close": c_r,
        "volume": v_r,
    }


def _ts_to_market_date(ts: Any, tz_name: str) -> str:
    """Convert a Unix epoch timestamp into YYYY-MM-DD in the instrument's market timezone (MD-3)."""
    if isinstance(ts, bool):
        raise TypeError("Boolean is not a valid Unix timestamp")
    return datetime.fromtimestamp(int(ts), tz=ZoneInfo(tz_name)).strftime("%Y-%m-%d")


def _index_to_market_date(idx: Any, tz_name: str) -> str:
    """Convert a pandas/datetime index into YYYY-MM-DD in the instrument's market timezone (MD-3)."""
    if getattr(idx, "tzinfo", None) is not None:
        return idx.astimezone(ZoneInfo(tz_name)).strftime("%Y-%m-%d")
    if hasattr(idx, "strftime"):
        return idx.strftime("%Y-%m-%d")
    return str(idx)[:10]


def tencent_symbol_candidates(tencent_symbol: str, market: str) -> List[str]:
    """Return ordered Tencent codes to probe (fixes US suffix probing including dotted tickers like usBRK.B)."""
    tc = (tencent_symbol or "").strip()
    if not tc:
        return []
    if market == "us_equity" and not tc.endswith(_TENCENT_US_SUFFIXES):
        return [f"{tc}.OQ", f"{tc}.N", f"{tc}.AM", tc]
    return [tc]


def decode_tencent_response(resp: Any) -> str:
    """Decode Tencent HTTP response bytes as GBK to prevent mojibake (MD-4), with `.text` mock fallback."""
    content = getattr(resp, "content", None)
    if isinstance(content, (bytes, bytearray)) and len(content) > 0:
        return bytes(content).decode("gbk", errors="replace")
    text = getattr(resp, "text", None)
    return text if isinstance(text, str) else ""


def _parse_tencent_timestamp(raw_ts: str, tz_name: str) -> Optional[str]:
    """Parse Tencent qt.gtimg.cn parts[30] timestamp in market timezone and return UTC ISO-8601, or None."""
    s = (raw_ts or "").strip()
    if not s:
        return None
    tz = ZoneInfo(tz_name)
    for fmt in ("%Y%m%d%H%M%S", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S"):
        try:
            dt = datetime.strptime(s[:19], fmt).replace(tzinfo=tz)
            return dt.astimezone(timezone.utc).isoformat()
        except ValueError:
            continue
    return None


def _parse_yahoo_v8_bars_from_result(
    result_obj: Dict[str, Any],
    tz_name: str,
    *,
    prefer_raw: bool = False,
) -> tuple[List[Dict[str, Any]], str]:
    """Extract MD-1 adjustment-consistent, MD-3 localized, MD-5 sanitized bars from Yahoo v8 chart result."""
    if not isinstance(result_obj, dict):
        return [], "unadjusted"
    timestamps = result_obj.get("timestamp")
    indicators = result_obj.get("indicators")
    if not isinstance(timestamps, list) or not isinstance(indicators, dict):
        return [], "unadjusted"
    quote_list = indicators.get("quote")
    if not isinstance(quote_list, list) or not timestamps or not quote_list:
        return [], "unadjusted"

    quote_obj = quote_list[0]
    if not isinstance(quote_obj, dict):
        return [], "unadjusted"
    opens = quote_obj.get("open")
    highs = quote_obj.get("high")
    lows = quote_obj.get("low")
    closes = quote_obj.get("close")
    volumes = quote_obj.get("volume")
    if not (
        isinstance(opens, list)
        and isinstance(highs, list)
        and isinstance(lows, list)
        and isinstance(closes, list)
    ):
        return [], "unadjusted"
    if not isinstance(volumes, list):
        volumes = []

    adj_container = indicators.get("adjclose")
    adjcloses: List[Any] = []
    if isinstance(adj_container, list) and adj_container and isinstance(adj_container[0], dict):
        raw_adj = adj_container[0].get("adjclose")
        if isinstance(raw_adj, list):
            adjcloses = raw_adj

    candidates: List[tuple[str, float, float, float, float, Any, Optional[float]]] = []
    for i, ts in enumerate(timestamps):
        if ts is None or isinstance(ts, bool):
            continue
        try:
            d_str = _ts_to_market_date(ts, tz_name)
        except (ValueError, TypeError, OSError, OverflowError):
            continue
        o = safe_float(opens[i] if i < len(opens) else None)
        h = safe_float(highs[i] if i < len(highs) else None)
        l = safe_float(lows[i] if i < len(lows) else None)
        c = safe_float(closes[i] if i < len(closes) else None)
        v = volumes[i] if i < len(volumes) else 0.0
        adj_c = safe_float(adjcloses[i] if i < len(adjcloses) else None)
        if o is None or h is None or l is None or c is None:
            continue
        if o <= 0 or h <= 0 or l <= 0 or c <= 0 or h < l:
            continue
        candidates.append((d_str, o, h, l, c, v, adj_c))

    if not candidates:
        return [], "unadjusted"

    # MD-1: apply adjclose/close ratio atomically across ALL bars only if consistently present.
    valid_adj_flags = [(row[6] is not None and row[6] > 0) for row in candidates]
    valid_adj_count = sum(1 for flag in valid_adj_flags if flag)
    use_adjusted = False
    if not prefer_raw:
        if valid_adj_count == len(candidates):
            use_adjusted = True
        elif (
            len(candidates) >= 2
            and valid_adj_count == len(candidates) - 1
            and not valid_adj_flags[-1]
        ):
            prev_c = candidates[-2][4]
            prev_adj = candidates[-2][6]
            if prev_adj is not None and prev_c > 0:
                prev_ratio = prev_adj / prev_c
                if 0.98 <= prev_ratio <= 1.02:
                    use_adjusted = True

    adjustment_mode = "adjusted" if use_adjusted else "unadjusted"
    bars_raw: List[Dict[str, Any]] = []
    for d_str, o, h, l, c, v, adj_c in candidates:
        if use_adjusted:
            if adj_c is not None and adj_c > 0:
                ratio = adj_c / c
                o_s, h_s, l_s, c_s = o * ratio, h * ratio, l * ratio, adj_c
            else:
                o_s, h_s, l_s, c_s = o, h, l, c
        else:
            o_s, h_s, l_s, c_s = o, h, l, c

        bar = sanitize_ohlcv_bar(d_str, o_s, h_s, l_s, c_s, v)
        if bar is not None:
            bars_raw.append(bar)

    return bars_raw, adjustment_mode


def fetch_yahoo_v8_bars(
    ident: Dict[str, str],
    range_str: str = "2y",
    interval: str = "1d",
    timeout: float = 8.0,
    *,
    prefer_raw: bool = False,
) -> BarFetchResult:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ident['yahoo']}"
    resp = requests.get(
        url,
        params={"interval": interval, "range": range_str, "includeAdjustedClose": "true"},
        headers=HTTP_HEADERS,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Yahoo v8 HTTP {resp.status_code}")

    payload = resp.json()
    if not isinstance(payload, dict):
        raise RuntimeError(f"Yahoo v8 returned non-object JSON payload: {type(payload).__name__}")
    chart = payload.get("chart")
    if not isinstance(chart, dict):
        raise RuntimeError("Yahoo v8 payload missing chart object")
    results = chart.get("result")
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        err = chart.get("error") or "empty chart result"
        raise RuntimeError(f"Yahoo v8 returned no chart data: {err}")

    result_obj = results[0]
    bars, adjustment_mode = _parse_yahoo_v8_bars_from_result(
        result_obj, ident["timezone"], prefer_raw=prefer_raw
    )
    bars, validation_meta = _strict_provider_bars(
        bars,
        ident=ident,
        interval="1d",
        require_closed=False,
    )

    meta = result_obj.get("meta")
    if isinstance(meta, dict):
        meta = {**meta, **validation_meta}
    else:
        meta = validation_meta
    return BarFetchResult(
        bars=bars,
        source="yahoo_v8",
        adjustment_mode=adjustment_mode,
        meta=meta,
    )


def _require_yfinance_history(hist: Any, symbol: str, interval: str) -> None:
    required = ["Open", "High", "Low", "Close", "Volume"]
    if (
        hist is None or hist.empty or not set(required).issubset(hist.columns)
        or not hist[required].notna().all(axis=1).any()
    ):
        raise RuntimeError(f"yfinance returned empty {interval} history for {symbol}")


def fetch_yfinance_bars(
    ident: Dict[str, str],
    period: str = "2y",
    *,
    prefer_raw: bool = False,
) -> BarFetchResult:
    yf = _get_yf()

    ticker = yf.Ticker(ident["yahoo"])
    hist = ticker.history(period=period, interval="1d", auto_adjust=not prefer_raw)
    _require_yfinance_history(hist, ident["yahoo"], "1d")

    bars_raw: List[Dict[str, Any]] = []
    for idx, row in hist.iterrows():
        d_str = _index_to_market_date(idx, ident["timezone"])
        bar = sanitize_ohlcv_bar(
            d_str,
            row.get("Open"),
            row.get("High"),
            row.get("Low"),
            row.get("Close"),
            row.get("Volume"),
        )
        if bar is not None:
            bars_raw.append(bar)

    bars, validation_meta = _strict_provider_bars(
        bars_raw,
        ident=ident,
        interval="1d",
        require_closed=False,
    )

    return BarFetchResult(
        bars=bars,
        source="yfinance",
        adjustment_mode="unadjusted" if prefer_raw else "adjusted",
        meta=validation_meta,
    )


def cn_tencent_volume_multiplier(ident: Dict[str, str], code: str = "") -> float:
    """Return Tencent volume multiplier to convert reported volume to shares.

    Per a-stock-data v3.10.1 (#57): Tencent returns STAR Market equities
    (688xxx / 689xxx) in shares (multiplier 1.0), whereas all other A-shares
    (including 588xxx STAR ETFs) are returned in lots of 100 shares.
    """
    if ident.get("market") != "a_share":
        return 1.0
    raw = (code or ident.get("tencent") or ident.get("canonical") or "").strip().lower()
    if raw.startswith(("sh", "sz", "bj")):
        digits = raw[2:]
    else:
        digits = raw.split(".", 1)[0]
    if digits.startswith(("688", "689")):
        return 1.0
    return 100.0


def fetch_tencent_bars(
    ident: Dict[str, str],
    count: int = 520,
    timeout: float = 8.0,
) -> BarFetchResult:
    candidates = tencent_symbol_candidates(ident.get("tencent", ""), ident["market"])
    if not candidates:
        raise RuntimeError(f"Tencent symbol unsupported for {ident['canonical']}")

    adj = "qfq" if ident["market"] in ("a_share", "hk_equity") else ""
    last_err = "no data"

    for code in candidates:
        vol_mult = cn_tencent_volume_multiplier(ident, code)
        try:
            resp = requests.get(
                "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
                params={"param": f"{code},day,,,{int(count)},{adj}"},
                headers=HTTP_HEADERS,
                timeout=timeout,
            )
            if resp.status_code != 200:
                last_err = f"HTTP {resp.status_code} ({code})"
                continue
            payload = resp.json()
        except Exception as exc:
            last_err = f"{type(exc).__name__} ({code})"
            continue

        data_map = payload.get("data") if isinstance(payload, dict) else None
        node = data_map.get(code) if isinstance(data_map, dict) else None
        if not isinstance(node, dict):
            last_err = f"empty node ({code})"
            continue

        if node.get("qfqday"):
            raw_rows = node["qfqday"]
            adj_mode = "qfq"
        else:
            raw_rows = node.get("day") or []
            adj_mode = "unadjusted"

        if not isinstance(raw_rows, list) or not raw_rows:
            last_err = f"empty kline rows ({code})"
            continue

        bars_raw: List[Dict[str, Any]] = []
        for r in raw_rows:
            if not isinstance(r, (list, tuple)) or len(r) < 6:
                continue
            # Tencent layout: [date, open, close, high, low, volume]
            bar = sanitize_ohlcv_bar(
                str(r[0])[:10],
                r[1],
                r[3],
                r[4],
                r[2],
                r[5],
                volume_multiplier=vol_mult,
            )
            if bar is not None:
                bars_raw.append(bar)

        if bars_raw:
            try:
                bars, validation_meta = _strict_provider_bars(
                    bars_raw,
                    ident=ident,
                    interval="1d",
                    require_closed=False,
                )
            except BarSeriesValidationError as exc:
                last_err = f"no valid bars after strict validation ({code}): {exc}"
                continue
            return BarFetchResult(
                bars=bars,
                source="tencent",
                adjustment_mode=adj_mode,
                meta=validation_meta,
            )
        last_err = f"zero valid bars ({code})"

    raise RuntimeError(f"Tencent K-line failed for {ident['canonical']}: {last_err}")


def fetch_stooq_bars(ident: Dict[str, str], timeout: float = 8.0) -> BarFetchResult:
    stooq_sym = (ident.get("stooq") or "").strip()
    if not stooq_sym:
        raise RuntimeError(f"Stooq symbol unsupported for {ident['canonical']}")

    resp = requests.get(
        "https://stooq.com/q/d/l/",
        params={"s": stooq_sym, "i": "d"},
        headers=HTTP_HEADERS,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Stooq HTTP {resp.status_code}")

    text = resp.text if isinstance(getattr(resp, "text", None), str) else ""
    if not text or "No data" in text:
        raise RuntimeError(f"Stooq returned no data for {stooq_sym}")

    reader = csv.DictReader(io.StringIO(text))
    bars_raw: List[Dict[str, Any]] = []
    for row in reader:
        bar = sanitize_ohlcv_bar(
            (row.get("Date") or "")[:10],
            row.get("Open"),
            row.get("High"),
            row.get("Low"),
            row.get("Close"),
            row.get("Volume"),
        )
        if bar is not None:
            bars_raw.append(bar)

    bars, validation_meta = _strict_provider_bars(
        bars_raw,
        ident=ident,
        interval="1d",
        require_closed=False,
    )

    return BarFetchResult(
        bars=bars[-1500:],
        source="stooq",
        adjustment_mode="adjusted",
        meta=validation_meta,
    )


def fetch_yahoo_v8_quote(ident: Dict[str, str], timeout: float = 3.5) -> Dict[str, Any]:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ident['yahoo']}"
    resp = requests.get(
        url,
        params={"interval": "1d", "range": "5d", "includeAdjustedClose": "true"},
        headers=HTTP_HEADERS,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Yahoo v8 quote HTTP {resp.status_code}")

    payload = resp.json()
    if not isinstance(payload, dict):
        raise RuntimeError(f"Yahoo v8 quote returned non-object JSON payload: {type(payload).__name__}")
    chart = payload.get("chart")
    if not isinstance(chart, dict):
        raise RuntimeError("Yahoo v8 quote payload missing chart object")
    results = chart.get("result")
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        raise RuntimeError(f"Yahoo v8 quote empty result for {ident['yahoo']}")

    result_obj = results[0]
    raw_meta = result_obj.get("meta")
    meta = raw_meta if isinstance(raw_meta, dict) else {}
    price = safe_float(meta.get("regularMarketPrice"))
    derived_from_bars = False
    bars_for_fallback: List[Dict[str, Any]] = []
    parsed_ts: Optional[str] = None
    has_upstream_ts = False

    bars_for_fallback, _ = _parse_yahoo_v8_bars_from_result(result_obj, ident["timezone"])

    if price is not None and price > 0:
        rmt = safe_float(meta.get("regularMarketTime"))
        quote_local_date: Optional[str] = None
        if rmt is not None and rmt > 0:
            try:
                dt_rmt = datetime.fromtimestamp(int(rmt), tz=timezone.utc)
                parsed_ts = dt_rmt.isoformat()
                quote_local_date = dt_rmt.astimezone(ZoneInfo(ident["timezone"])).date().isoformat()
            except (ValueError, TypeError, OSError, OverflowError):
                parsed_ts = None
        has_upstream_ts = parsed_ts is not None
        updated_at = parsed_ts if has_upstream_ts else datetime.now(timezone.utc).isoformat()

        prev_close = safe_float(meta.get("previousClose"))
        if (prev_close is None or prev_close <= 0) and bars_for_fallback:
            target_date = quote_local_date or str(bars_for_fallback[-1].get("date") or "")[:10]
            prior_bars = [b for b in bars_for_fallback if str(b.get("date") or "")[:10] < target_date]
            if prior_bars:
                prev_close = safe_float(prior_bars[-1].get("close"))
            elif len(bars_for_fallback) >= 2:
                prev_close = safe_float(bars_for_fallback[-2].get("close"))
        if prev_close is None or prev_close <= 0:
            prev_close = safe_float(meta.get("chartPreviousClose"))
        if prev_close is None or prev_close <= 0:
            prev_close = price

        open_p = safe_float(meta.get("regularMarketOpen"))
        if (open_p is None or open_p <= 0) and bars_for_fallback:
            target_date = quote_local_date or str(bars_for_fallback[-1].get("date") or "")[:10]
            same_day_bars = [b for b in bars_for_fallback if str(b.get("date") or "")[:10] == target_date]
            if same_day_bars:
                open_p = safe_float(same_day_bars[-1].get("open"))
        if open_p is None or open_p <= 0:
            open_p = price
        high_p = safe_float(meta.get("regularMarketDayHigh"))
        high_p = max(high_p, open_p, price) if (high_p is not None and high_p > 0) else max(open_p, price)
        low_p = safe_float(meta.get("regularMarketDayLow"))
        low_p = min(low_p, open_p, price) if (low_p is not None and low_p > 0) else min(open_p, price)
        vol = safe_float(meta.get("regularMarketVolume"))
        volume = max(0.0, vol) if vol is not None else 0.0
    else:
        if not bars_for_fallback:
            raise RuntimeError(f"Yahoo v8 returned no valid price or bars for {ident['yahoo']}")
        derived_from_bars = True
        last_bar = bars_for_fallback[-1]
        prev_bar = bars_for_fallback[-2] if len(bars_for_fallback) >= 2 else last_bar
        price = float(last_bar["close"])
        prev_close = float(prev_bar["close"])
        open_p = float(last_bar["open"])
        high_p = float(last_bar["high"])
        low_p = float(last_bar["low"])
        volume = float(last_bar["volume"])
        updated_at = datetime.now(timezone.utc).isoformat()

    change = price - prev_close
    change_pct = (change / prev_close * 100.0) if prev_close > 0 else 0.0

    quality_status = (
        assess_bar_series_quality(bars_for_fallback, ident["timezone"], from_db_cache=False)
        if derived_from_bars
        else assess_data_quality(
            {"price": price, "updated_at": parsed_ts if has_upstream_ts else None},
            market_type=ident["market"],
        )
    )

    return {
        "symbol": ident["input"],
        "name": safe_str(meta.get("shortName")) or safe_str(meta.get("longName")) or ident["canonical"],
        "exchange": safe_str(meta.get("exchangeName")) or default_exchange_for(ident),
        "currency": safe_str(meta.get("currency")) or ident["currency"],
        "price": round(price, 4),
        "change": round(change, 4),
        "change_percent": round(change_pct, 2),
        "open": round(open_p, 4),
        "high": round(high_p, 4),
        "low": round(low_p, 4),
        "previous_close": round(prev_close, 4),
        "volume": round(volume, 2),
        "market_cap": safe_float(meta.get("marketCap")),
        "pe_ratio": None,
        "pb_ratio": None,
        "dividend_yield": None,
        "fifty_two_week_high": safe_float(meta.get("fiftyTwoWeekHigh")),
        "fifty_two_week_low": safe_float(meta.get("fiftyTwoWeekLow")),
        "source": "yahoo_v8",
        "quality_status": quality_status,
        "updated_at": updated_at,
    }


def _fast_get(fast: Any, *attr_names: str) -> Optional[float]:
    for name in attr_names:
        try:
            if isinstance(fast, dict) and name in fast:
                val = safe_float(fast[name])
            else:
                val = safe_float(getattr(fast, name, None))
            if val is not None:
                return val
        except Exception:
            continue
    return None


def fetch_yfinance_quote(ident: Dict[str, str]) -> Dict[str, Any]:
    yf = _get_yf()

    ticker = yf.Ticker(ident["yahoo"])
    fast = getattr(ticker, "fast_info", None)

    price: Optional[float] = None
    prev_close: Optional[float] = None
    open_p: Optional[float] = None
    high_p: Optional[float] = None
    low_p: Optional[float] = None
    volume: float = 0.0
    derived_from_history = False
    history_bars: List[Dict[str, Any]] = []

    if fast is not None:
        price = _fast_get(fast, "last_price", "lastPrice")
        prev_close = _fast_get(fast, "previous_close", "previousClose")
        open_p = _fast_get(fast, "open")
        high_p = _fast_get(fast, "day_high", "dayHigh")
        low_p = _fast_get(fast, "day_low", "dayLow")
        vol_val = _fast_get(fast, "last_volume", "lastVolume")
        if vol_val is not None and vol_val >= 0:
            volume = vol_val

    if price is None or price <= 0:
        hist = ticker.history(period="2d", auto_adjust=True)
        if hist is not None and not hist.empty:
            history_raw: List[Dict[str, Any]] = []
            for idx, row in hist.iterrows():
                b = sanitize_ohlcv_bar(
                    _index_to_market_date(idx, ident["timezone"]),
                    row.get("Open"),
                    row.get("High"),
                    row.get("Low"),
                    row.get("Close"),
                    row.get("Volume"),
                )
                if b is not None:
                    history_raw.append(b)
            history_validation = validate_bar_series(
                history_raw,
                interval="1d",
                market=ident.get("market"),
                timezone_name=ident.get("timezone") or "UTC",
                require_closed=False,
            )
            if history_validation.rejections:
                raise BarSeriesValidationError(history_validation)
            history_bars = history_validation.valid_bars
            if history_bars:
                derived_from_history = True
                last_b = history_bars[-1]
                prev_b = history_bars[-2] if len(history_bars) >= 2 else last_b
                price = float(last_b["close"])
                open_p = float(last_b["open"])
                high_p = float(last_b["high"])
                low_p = float(last_b["low"])
                volume = float(last_b["volume"])
                prev_close = float(prev_b["close"])

    if price is None or price <= 0:
        raise RuntimeError(f"yfinance returned no valid price for {ident['yahoo']}")

    if prev_close is None or prev_close <= 0:
        prev_close = price
    if open_p is None or open_p <= 0:
        open_p = price
    high_clean = max(high_p, open_p, price) if (high_p is not None and high_p > 0) else max(open_p, price)
    low_clean = min(low_p, open_p, price) if (low_p is not None and low_p > 0) else min(open_p, price)

    try:
        info = ticker.info or {}
        if not isinstance(info, dict):
            info = {}
    except Exception:
        info = {}

    trailing_pe = safe_float(info.get("trailingPE"))
    forward_pe = safe_float(info.get("forwardPE"))
    pe_ratio = trailing_pe if trailing_pe is not None else forward_pe

    change = price - prev_close
    change_pct = (change / prev_close * 100.0) if prev_close > 0 else 0.0
    updated_at = datetime.now(timezone.utc).isoformat()
    quality_status = (
        assess_bar_series_quality(history_bars, ident["timezone"], from_db_cache=False)
        if derived_from_history
        else assess_data_quality({"price": price, "updated_at": updated_at}, market_type=ident["market"])
    )

    return {
        "symbol": ident["input"],
        "name": safe_str(info.get("shortName")) or safe_str(info.get("longName")) or ident["canonical"],
        "exchange": safe_str(info.get("exchange")) or default_exchange_for(ident),
        "currency": safe_str(info.get("currency")) or ident["currency"],
        "price": round(price, 4),
        "change": round(change, 4),
        "change_percent": round(change_pct, 2),
        "open": round(open_p, 4),
        "high": round(high_clean, 4),
        "low": round(low_clean, 4),
        "previous_close": round(prev_close, 4),
        "volume": round(max(0.0, volume), 2),
        "market_cap": safe_float(info.get("marketCap")),
        "pe_ratio": pe_ratio,
        "pb_ratio": safe_float(info.get("priceToBook")),
        "dividend_yield": normalize_yf_dividend_yield(info, fallback_price=price),
        "fifty_two_week_high": safe_float(info.get("fiftyTwoWeekHigh")),
        "fifty_two_week_low": safe_float(info.get("fiftyTwoWeekLow")),
        "source": "yfinance",
        "quality_status": quality_status,
        "updated_at": updated_at,
    }


def normalize_yf_dividend_yield(info: Dict[str, Any], fallback_price: Optional[float] = None) -> Optional[float]:
    """Normalize yfinance dividendYield to a decimal ratio (e.g. 0.0067 for 0.67%).

    yfinance >= 0.2.54 / 1.x returns ``dividendYield`` in percentage points (0.67 = 0.67%),
    whereas legacy mocks and Nasdaq provider return decimal ratios (0.0067 = 0.67%).
    Preserves real ``0.0`` and ``None`` strictly.
    """
    raw_dy = safe_float(info.get("dividendYield"))
    if raw_dy is None:
        return None
    if raw_dy == 0.0:
        return 0.0
    if raw_dy < 0.0:
        return None

    trailing_dy = safe_float(info.get("trailingAnnualDividendYield"))
    div_rate = safe_float(info.get("dividendRate"))
    if div_rate is None:
        div_rate = safe_float(info.get("trailingAnnualDividendRate"))
    px = (
        safe_float(info.get("currentPrice"))
        or safe_float(info.get("regularMarketPrice"))
        or safe_float(info.get("previousClose"))
        or fallback_price
    )
    if div_rate is not None and div_rate > 0 and px is not None and px > 0:
        implied = div_rate / px
        cand_pct = raw_dy / 100.0
        if abs(cand_pct - implied) < abs(raw_dy - implied) * 0.25:
            return round(cand_pct, 6)
        return round(raw_dy, 6)

    if trailing_dy is not None and 0 < trailing_dy < 0.25 and raw_dy > trailing_dy * 20.0:
        return round(raw_dy / 100.0, 6)

    if raw_dy > 0.20:
        return round(raw_dy / 100.0, 6)

    return round(raw_dy, 6)


def fetch_tencent_rt_quote(ident: Dict[str, str], timeout: float = 3.0) -> Dict[str, Any]:
    candidates = tencent_symbol_candidates(ident.get("tencent", ""), ident["market"])
    if not candidates:
        raise RuntimeError(f"Tencent RT symbol unsupported for {ident['canonical']}")

    last_err = "empty payload"

    for code in candidates:
        vol_mult = cn_tencent_volume_multiplier(ident, code)
        try:
            resp = requests.get(
                f"https://qt.gtimg.cn/q={code}",
                headers=HTTP_HEADERS,
                timeout=timeout,
            )
            if resp.status_code != 200:
                last_err = f"HTTP {resp.status_code} ({code})"
                continue
            text = decode_tencent_response(resp)
        except Exception as exc:
            last_err = f"{type(exc).__name__} ({code})"
            continue

        if "~" not in text:
            last_err = f"malformed payload ({code})"
            continue

        parts = text.split("~")
        if len(parts) <= 35:
            last_err = f"truncated payload len={len(parts)} ({code})"
            continue

        price = safe_float(parts[3])
        prev_close = safe_float(parts[4])
        if price is None or price <= 0 or prev_close is None or prev_close <= 0:
            last_err = f"invalid price/prev_close ({code})"
            continue

        open_p = safe_float(parts[5])
        if open_p is None or open_p <= 0:
            open_p = price

        high_raw = safe_float(parts[33])
        low_raw = safe_float(parts[34])
        high_p = max(high_raw, open_p, price) if (high_raw is not None and high_raw > 0) else max(open_p, price)
        low_p = min(low_raw, open_p, price) if (low_raw is not None and low_raw > 0) else min(open_p, price)

        raw_vol = safe_float(parts[6])
        if raw_vol is not None and raw_vol >= 0:
            v_scaled = raw_vol * vol_mult
            volume = v_scaled if math.isfinite(v_scaled) else 0.0
        else:
            volume = 0.0

        raw_pe = safe_float(parts[39]) if len(parts) > 39 else None
        pe_ratio = raw_pe if (raw_pe is not None and raw_pe != 0.0) else None
        raw_mcap = safe_float(parts[45]) if len(parts) > 45 else None
        market_cap = round(raw_mcap * 1e8, 2) if (raw_mcap is not None and raw_mcap > 0) else None

        # Market-specific PB index (global-stock-data v2.3.0 / a-stock-data v3.10.5):
        # A-share PB is parts[46]; US PB is parts[51]; HK PB is parts[58] (46 is English name).
        if ident["market"] == "us_equity":
            pb_idx = 51
        elif ident["market"] == "hk_equity":
            pb_idx = 58
        else:
            pb_idx = 46
        raw_pb = safe_float(parts[pb_idx]) if len(parts) > pb_idx else None
        pb_ratio = raw_pb if (raw_pb is not None and raw_pb > 0.0) else None

        # A-share amount (parts[37] in 10k CNY) & turnover_rate (parts[38] in %);
        # HK amount is parts[37] in HKD.
        amount: Optional[float] = None
        turnover_rate: Optional[float] = None
        if ident["market"] == "a_share":
            raw_amt_wan = safe_float(parts[37]) if len(parts) > 37 else None
            if raw_amt_wan is not None and raw_amt_wan >= 0.0:
                amount = round(raw_amt_wan * 10000.0, 2)
            elif len(parts) > 35 and "/" in parts[35]:
                slash_parts = parts[35].split("/")
                if len(slash_parts) >= 3:
                    raw_amt_cny = safe_float(slash_parts[2])
                    if raw_amt_cny is not None and raw_amt_cny >= 0.0:
                        amount = round(raw_amt_cny, 2)
            raw_tr = safe_float(parts[38]) if len(parts) > 38 else None
            if raw_tr is not None and raw_tr >= 0.0:
                turnover_rate = round(raw_tr, 4)
        elif ident["market"] == "hk_equity":
            raw_hk_amt = safe_float(parts[37]) if len(parts) > 37 else None
            if raw_hk_amt is not None and raw_hk_amt >= 0.0:
                amount = round(raw_hk_amt, 2)

        fifty_two_week_high: Optional[float] = None
        fifty_two_week_low: Optional[float] = None
        if ident["market"] in ("us_equity", "hk_equity"):
            raw_52h = safe_float(parts[48]) if len(parts) > 48 else None
            raw_52l = safe_float(parts[49]) if len(parts) > 49 else None
            if raw_52h is not None and raw_52h > 0.0:
                fifty_two_week_high = round(raw_52h, 4)
            if raw_52l is not None and raw_52l > 0.0:
                fifty_two_week_low = round(raw_52l, 4)

        name = safe_str(parts[1]) or ident["canonical"]
        parsed_ts = _parse_tencent_timestamp(parts[30] if len(parts) > 30 else "", ident["timezone"])
        has_upstream_ts = parsed_ts is not None
        updated_at = parsed_ts if has_upstream_ts else datetime.now(timezone.utc).isoformat()

        change = price - prev_close
        change_pct = (change / prev_close * 100.0) if prev_close > 0 else 0.0
        quality_status = assess_data_quality(
            {"price": price, "updated_at": parsed_ts if has_upstream_ts else None},
            market_type=ident["market"],
        )
        # Suspended A-shares or migrated BSE old-code (43/83/87) zombie quotes report
        # zero volume, zero amount, and price == prev_close; mark STALE instead of REALTIME.
        if (
            ident["market"] == "a_share"
            and volume == 0.0
            and (amount is None or amount == 0.0)
            and abs(price - prev_close) < 1e-9
        ):
            quality_status = QualityStatus.STALE

        return {
            "symbol": ident["input"],
            "name": name,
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
            "amount": amount,
            "turnover_rate": turnover_rate,
            "market_cap": market_cap,
            "pe_ratio": pe_ratio,
            "pb_ratio": pb_ratio,
            "dividend_yield": None,
            "fifty_two_week_high": fifty_two_week_high,
            "fifty_two_week_low": fifty_two_week_low,
            "source": "tencent_rt",
            "quality_status": quality_status,
            "updated_at": updated_at,
        }

    raise RuntimeError(f"Tencent RT quote failed for {ident['canonical']}: {last_err}")


def fetch_yfinance_info(ident: Dict[str, str]) -> Dict[str, Any]:
    yf = _get_yf()

    ticker = yf.Ticker(ident["yahoo"])
    info = ticker.info
    if not isinstance(info, dict) or not info:
        raise RuntimeError(f"yfinance returned empty info for {ident['yahoo']}")
    return info


def fetch_tencent_valuation(ident: Dict[str, str], timeout: float = 5.0) -> Dict[str, Any]:
    candidates = tencent_symbol_candidates(ident.get("tencent", ""), ident["market"])
    if not candidates:
        raise RuntimeError(f"Tencent valuation unsupported for {ident['canonical']}")

    last_err = "empty payload"
    for code in candidates:
        try:
            resp = requests.get(
                f"https://qt.gtimg.cn/q={code}",
                headers=HTTP_HEADERS,
                timeout=timeout,
            )
            if resp.status_code != 200:
                last_err = f"HTTP {resp.status_code} ({code})"
                continue
            text = decode_tencent_response(resp)
        except Exception as exc:
            last_err = f"{type(exc).__name__} ({code})"
            continue

        if "~" not in text:
            last_err = f"malformed payload ({code})"
            continue

        parts = text.split("~")
        if len(parts) <= 46:
            last_err = f"truncated valuation payload len={len(parts)} ({code})"
            continue

        name = safe_str(parts[1])
        raw_pe = safe_float(parts[39])
        pe_ttm = raw_pe if (raw_pe is not None and raw_pe != 0.0) else None
        raw_mcap = safe_float(parts[45])
        market_cap = round(raw_mcap * 1e8, 2) if (raw_mcap is not None and raw_mcap > 0) else None
        raw_pb = safe_float(parts[46])
        pb = raw_pb if (raw_pb is not None and raw_pb > 0.0) else None

        if pe_ttm is None and pb is None and market_cap is None:
            last_err = f"no valuation metrics ({code})"
            continue

        return {
            "name": name,
            "pe_ttm": pe_ttm,
            "pb": pb,
            "market_cap": market_cap,
        }

    raise RuntimeError(f"Tencent valuation failed for {ident['canonical']}: {last_err}")


def sanitize_intraday_bar(
    ts_val: Any,
    tz_name: str,
    open_val: Any,
    high_val: Any,
    low_val: Any,
    close_val: Any,
    volume_val: Any,
    *,
    price_decimals: int = 8,
    volume_decimals: int = 8,
) -> Optional[Dict[str, Any]]:
    """Validate and sanitize an intraday (e.g. 60m / 4h) OHLCV bar with Unix timestamp."""
    if ts_val is None or isinstance(ts_val, bool):
        return None
    try:
        ts_int = int(float(ts_val))
        if ts_int <= 0:
            return None
        local_dt = datetime.fromtimestamp(ts_int, tz=ZoneInfo(tz_name))
        label = local_dt.strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError, OverflowError):
        return None

    o = safe_float(open_val)
    h = safe_float(high_val)
    l = safe_float(low_val)
    c = safe_float(close_val)
    if o is None or h is None or l is None or c is None:
        return None
    if o <= 0 or h <= 0 or l <= 0 or c <= 0 or h < l:
        return None
    if h < max(o, c) or l > min(o, c):
        return None

    o_r = round(o, price_decimals)
    h_r = round(h, price_decimals)
    l_r = round(l, price_decimals)
    c_r = round(c, price_decimals)
    if o_r <= 0 or h_r <= 0 or l_r <= 0 or c_r <= 0:
        return None
    if h_r < max(o_r, c_r) or l_r > min(o_r, c_r):
        return None

    v = safe_float(volume_val)
    if v is None or v < 0 or not math.isfinite(v):
        return None
    v_r = round(v, volume_decimals)
    if not math.isfinite(v_r) or v_r < 0:
        return None

    return {
        "time": ts_int,
        "label": label,
        "date": label,
        "open": o_r,
        "high": h_r,
        "low": l_r,
        "close": c_r,
        "volume": v_r,
    }


def aggregate_60m_bars_to_4h(
    bars_60m: List[Dict[str, Any]],
    tz_name: str,
    *,
    market: Optional[str] = None,
    now_utc: Optional[datetime] = None,
    require_closed: bool = True,
) -> List[Dict[str, Any]]:
    """Strict compatibility wrapper around the shared session-aware aggregator."""
    result = aggregate_60m_bars_to_4h_result(
        bars_60m,
        tz_name,
        market=market,
        now_utc=now_utc,
        require_closed=require_closed,
    )
    if not result.bars:
        from data_gateway.bar_validation import UnsupportedAggregationError

        raise UnsupportedAggregationError(
            result.error_code or "UNSUPPORTED_4H_AGGREGATION",
            result.error_message or "Unable to aggregate 60m bars into 4h bars",
            result,
        )
    return result.bars


def _parse_yahoo_v8_intraday_payload(
    payload: Any,
    tz_name: str,
    span_sec: int,
) -> tuple[List[Dict[str, Any]], Dict[str, Any]]:
    chart = payload.get("chart") if isinstance(payload, dict) else None
    results = chart.get("result") if isinstance(chart, dict) else None
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        err = chart.get("error") if isinstance(chart, dict) else "empty chart result"
        raise RuntimeError(f"Yahoo v8 intraday returned no data: {err}")

    result_obj = results[0]
    timestamps = result_obj.get("timestamp")
    indicators = result_obj.get("indicators")
    quote_list = indicators.get("quote") if isinstance(indicators, dict) else None
    if not isinstance(timestamps, list) or not isinstance(quote_list, list) or not quote_list:
        raise RuntimeError("Yahoo v8 intraday missing timestamps or quote array")

    q_obj = quote_list[0] if isinstance(quote_list[0], dict) else {}
    opens = q_obj.get("open") or []
    highs = q_obj.get("high") or []
    lows = q_obj.get("low") or []
    closes = q_obj.get("close") or []
    volumes = q_obj.get("volume") or []
    closed_arr = q_obj.get("closed") if isinstance(q_obj.get("closed"), list) else None
    is_closed_arr = q_obj.get("is_closed") if isinstance(q_obj.get("is_closed"), list) else None
    now_sec = int(datetime.now(timezone.utc).timestamp())

    bars: List[Dict[str, Any]] = []
    for i, ts in enumerate(timestamps):
        bar = sanitize_intraday_bar(
            ts,
            tz_name,
            opens[i] if i < len(opens) else None,
            highs[i] if i < len(highs) else None,
            lows[i] if i < len(lows) else None,
            closes[i] if i < len(closes) else None,
            volumes[i] if i < len(volumes) else 0.0,
        )
        if bar is not None:
            if closed_arr is not None and i < len(closed_arr) and closed_arr[i] is not None:
                c_flag = bool(closed_arr[i])
            elif is_closed_arr is not None and i < len(is_closed_arr) and is_closed_arr[i] is not None:
                c_flag = bool(is_closed_arr[i])
            else:
                c_flag = (int(bar["time"]) + span_sec) <= now_sec
            bar["closed"] = c_flag
            bar["is_closed"] = c_flag
            bars.append(bar)

    bars.sort(key=lambda item: int(item["time"]))
    if not bars:
        raise RuntimeError("Yahoo v8 intraday produced zero valid bars")
    meta = result_obj.get("meta")
    return bars, (meta if isinstance(meta, dict) else {})


_INTRADAY_SPAN_SECONDS: Dict[str, int] = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "60m": 3600,
    "1h": 3600,
    "4h": 14400,
    "240m": 14400,
}


def fetch_yahoo_v8_intraday_bars(
    ident: Dict[str, str],
    range_str: str = "3mo",
    interval: str = "60m",
    timeout: float = 8.0,
) -> BarFetchResult:
    """Fetch true 60m bars and aggregate four-hour bars locally when requested."""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ident['yahoo']}"
    iv_low = str(interval).strip().lower()
    want_4h = iv_low in ("4h", "240m")
    upstream_interval = "60m" if want_4h else interval
    span_sec = 3600 if want_4h else _INTRADAY_SPAN_SECONDS.get(iv_low, 3600)

    resp = requests.get(
        url,
        params={"interval": upstream_interval, "range": range_str, "includePrePost": "false"},
        headers=HTTP_HEADERS,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Yahoo v8 intraday HTTP {resp.status_code}")
    bars, meta = _parse_yahoo_v8_intraday_payload(
        resp.json(),
        ident["timezone"],
        span_sec,
    )
    bars, validation_meta = _strict_provider_bars(
        bars,
        ident=ident,
        interval="60m" if want_4h else iv_low,
        require_closed=True,
    )
    meta = {**meta, **validation_meta}
    if not want_4h:
        return BarFetchResult(
            bars=bars,
            source="yahoo_v8",
            adjustment_mode="unadjusted",
            meta=meta,
        )

    aggregation = aggregate_60m_bars_to_4h_result(
        bars,
        ident["timezone"],
        market=ident["market"],
        require_closed=True,
    )
    if not aggregation.bars:
        from data_gateway.bar_validation import UnsupportedAggregationError

        raise UnsupportedAggregationError(
            aggregation.error_code or "UNSUPPORTED_4H_AGGREGATION",
            aggregation.error_message or "Yahoo 60m bars cannot form complete 4h bars",
            aggregation,
        )
    return BarFetchResult(
        bars=aggregation.bars,
        source="yahoo_v8",
        adjustment_mode="unadjusted",
        meta={
            **meta,
            "aggregation": aggregation.metadata(),
            "aggregated_from": "60m",
        },
    )


def fetch_yfinance_intraday_bars(
    ident: Dict[str, str],
    period: str = "3mo",
    interval: str = "60m",
) -> BarFetchResult:
    """Fetch 60m bars via yfinance and aggregate genuine four-hour bars locally."""
    yf = _get_yf()

    ticker = yf.Ticker(ident["yahoo"])
    iv_low = str(interval).strip().lower()
    want_4h = iv_low in ("4h", "240m")
    span_sec = _INTRADAY_SPAN_SECONDS.get(iv_low, 3600)
    upstream_interval = "60m" if want_4h else interval
    if want_4h:
        span_sec = 3600

    hist = ticker.history(period=period, interval=upstream_interval, auto_adjust=True)

    _require_yfinance_history(hist, ident["yahoo"], upstream_interval)

    now_sec = int(datetime.now(timezone.utc).timestamp())
    raw_bars: List[Dict[str, Any]] = []
    for idx, row in hist.iterrows():
        if getattr(idx, "tzinfo", None) is not None:
            ts_val = int(idx.timestamp())
        elif hasattr(idx, "timestamp"):
            ts_val = int(idx.replace(tzinfo=ZoneInfo(ident["timezone"])).timestamp())
        else:
            continue
        bar = sanitize_intraday_bar(
            ts_val,
            ident["timezone"],
            row.get("Open"),
            row.get("High"),
            row.get("Low"),
            row.get("Close"),
            row.get("Volume"),
        )
        if bar is not None:
            raw_cl = row.get("closed") if "closed" in row else row.get("is_closed")
            if raw_cl is not None and not (isinstance(raw_cl, float) and math.isnan(raw_cl)):
                c_flag = bool(raw_cl)
            else:
                c_flag = (bar["time"] + span_sec) <= now_sec
            bar["closed"] = c_flag
            bar["is_closed"] = c_flag
            raw_bars.append(bar)

    bars, validation_meta = _strict_provider_bars(
        raw_bars,
        ident=ident,
        interval="60m" if want_4h else iv_low,
        require_closed=True,
    )
    if not want_4h:
        return BarFetchResult(
            bars=bars,
            source="yfinance",
            adjustment_mode="adjusted",
            meta=validation_meta,
        )
    aggregation = aggregate_60m_bars_to_4h_result(
        bars,
        ident["timezone"],
        market=ident["market"],
        require_closed=True,
    )
    if not aggregation.bars:
        from data_gateway.bar_validation import UnsupportedAggregationError

        raise UnsupportedAggregationError(
            aggregation.error_code or "UNSUPPORTED_4H_AGGREGATION",
            aggregation.error_message or "yfinance 60m bars cannot form complete 4h bars",
            aggregation,
        )
    return BarFetchResult(
        bars=aggregation.bars,
        source="yfinance",
        adjustment_mode="adjusted",
        meta={
            **validation_meta,
            "aggregation": aggregation.metadata(),
            "aggregated_from": "60m",
        },
    )


def resample_60m_to_rth_4h(
    bars_60m: List[Dict[str, Any]],
    ident: Dict[str, str],
    *,
    now_utc: Optional[datetime] = None,
) -> tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Resample closed 60m bars into strict 4h buckets tagged with session_type metadata."""
    clock = now_utc or datetime.now(timezone.utc)
    if clock.tzinfo is None:
        clock = clock.replace(tzinfo=timezone.utc)
    market = ident.get("market")
    aggregation = aggregate_60m_bars_to_4h_result(
        bars_60m,
        ident["timezone"],
        market=market,
        now_utc=clock,
        require_closed=True,
    )
    if not aggregation.bars:
        from data_gateway.bar_validation import UnsupportedAggregationError

        raise UnsupportedAggregationError(
            aggregation.error_code or "UNSUPPORTED_4H_AGGREGATION",
            aggregation.error_message or "60m bars cannot form complete closed 4h bars",
            aggregation,
        )

    session_counts: Dict[str, int] = {}
    tagged_bars: List[Dict[str, Any]] = []
    for raw_bar in aggregation.bars:
        bar = dict(raw_bar)
        start_dt = datetime.fromtimestamp(int(bar["time"]), tz=timezone.utc)
        bar_mins = int(bar.get("bar_minutes") or 240)
        end_dt = start_dt + timedelta(minutes=bar_mins)
        start_iso = start_dt.isoformat().replace("+00:00", "Z")
        end_iso = end_dt.isoformat().replace("+00:00", "Z")
        bar["bar_start_utc"] = start_iso
        bar["bar_end_utc"] = end_iso
        bar["available_at_utc"] = end_iso

        if market == "us_equity":
            b_start_min = int(bar.get("bucket_start_minute") or 0)
            if b_start_min == 0 and bar_mins == 240:
                s_type = "RTH_AM_4H"
            elif b_start_min == 240 and bar_mins == 150:
                s_type = "RTH_PM_2H30M"
            else:
                s_type = "RTH_EARLY_CLOSE"
        elif market == "crypto":
            s_type = "CONTINUOUS_24X7"
        else:
            s_type = "RTH"
        bar["session_type"] = s_type
        session_counts[s_type] = session_counts.get(s_type, 0) + 1
        tagged_bars.append(bar)

    return tagged_bars, {
        "aggregation": aggregation.metadata(),
        "aggregated_from": "60m",
        "session_type_counts": session_counts,
    }


def fetch_yfinance_raw_bars(
    ident: Dict[str, str],
    *,
    period: str = "5y",
    interval: str = "1d",
    now_utc: Optional[datetime] = None,
) -> BarFetchResult:
    """Fetch strictly unadjusted (RAW) closed bars via yfinance (`auto_adjust=False`, `prepost=False`)."""
    clock = now_utc or datetime.now(timezone.utc)
    if clock.tzinfo is None:
        clock = clock.replace(tzinfo=timezone.utc)
    iv_low = str(interval or "1d").strip().lower()
    want_4h = iv_low in ("4h", "240m")
    is_daily = iv_low == "1d"
    if not is_daily and iv_low not in ("60m", "1h", "4h", "240m"):
        raise ValueError(f"Unsupported raw yfinance interval: {interval!r}")

    upstream_interval = "1d" if is_daily else "60m"
    yf = _get_yf()

    ticker = yf.Ticker(ident["yahoo"])
    hist = ticker.history(
        period=period,
        interval=upstream_interval,
        auto_adjust=False,
        prepost=False,
        raise_errors=True,
    )
    _require_yfinance_history(hist, ident["yahoo"], upstream_interval)

    if is_daily:
        bars_raw: List[Dict[str, Any]] = []
        for idx, row in hist.iterrows():
            d_str = _index_to_market_date(idx, ident["timezone"])
            bar = sanitize_ohlcv_bar(
                d_str,
                row.get("Open"),
                row.get("High"),
                row.get("Low"),
                row.get("Close"),
                row.get("Volume"),
            )
            if bar is None:
                continue
            adj_val = safe_float(row.get("Adj Close"))
            if adj_val is not None and adj_val > 0.0:
                bar["adj_close"] = round(adj_val, 8)
            bar["closed"] = True
            bar["is_closed"] = True
            bars_raw.append(bar)

        validation = validate_bar_series(
            bars_raw,
            interval="1d",
            market=ident.get("market"),
            timezone_name=ident.get("timezone") or "UTC",
            now_utc=clock,
            require_closed=True,
        )
        if not validation.valid_bars:
            raise BarSeriesValidationError(validation)
        return BarFetchResult(
            bars=validation.valid_bars,
            source="yfinance",
            adjustment_mode="raw",
            meta={"bar_validation": validation.metadata()},
        )

    now_sec = int(clock.timestamp())
    raw_60m: List[Dict[str, Any]] = []
    for idx, row in hist.iterrows():
        if getattr(idx, "tzinfo", None) is not None:
            ts_val = int(idx.timestamp())
        elif hasattr(idx, "timestamp"):
            ts_val = int(idx.replace(tzinfo=ZoneInfo(ident["timezone"])).timestamp())
        else:
            continue
        bar = sanitize_intraday_bar(
            ts_val,
            ident["timezone"],
            row.get("Open"),
            row.get("High"),
            row.get("Low"),
            row.get("Close"),
            row.get("Volume"),
        )
        if bar is None:
            continue
        c_flag = (bar["time"] + 3600) <= now_sec
        bar["closed"] = c_flag
        bar["is_closed"] = c_flag
        raw_60m.append(bar)

    validation = validate_bar_series(
        raw_60m,
        interval="60m",
        market=ident.get("market"),
        timezone_name=ident.get("timezone") or "UTC",
        now_utc=clock,
        require_closed=True,
    )
    if not validation.valid_bars:
        raise BarSeriesValidationError(validation)

    if not want_4h:
        return BarFetchResult(
            bars=validation.valid_bars,
            source="yfinance",
            adjustment_mode="raw",
            meta={"bar_validation": validation.metadata()},
        )

    bars_4h, agg_meta = resample_60m_to_rth_4h(
        validation.valid_bars,
        ident,
        now_utc=clock,
    )
    return BarFetchResult(
        bars=bars_4h,
        source="yfinance",
        adjustment_mode="raw",
        meta={"bar_validation": validation.metadata(), **agg_meta},
    )


def fetch_yfinance_raw_batch(
    symbols: Sequence[str], *, period: str, interval: str, now_utc: Optional[datetime] = None,
) -> dict[str, BarFetchResult | str]:
    """Fetch one timeframe per batch. Values are validated bars or a terminal failure diagnostic."""
    clock = now_utc or datetime.now(timezone.utc)
    pending = list(dict.fromkeys(symbols))
    results: dict[str, BarFetchResult | str] = {}
    for attempt in range(3):
        failed = []
        rate_limited = False
        for symbol in pending:
            try:
                result = fetch_yfinance_raw_bars(
                    resolve_symbol_identity(symbol), period=period, interval=interval, now_utc=clock,
                )
                if not result.bars:
                    raise RuntimeError(f"yfinance returned empty {interval} bars for {symbol}")
                results[symbol] = result
            except Exception as exc:
                fault = classify_provider_fault(exc)
                rate_limited |= fault == FAULT_RATE_LIMITED
                detail = sanitize_failure_detail(exc) or type(exc).__name__
                results[symbol] = f"{fault}: {detail}"
                failed.append(symbol)
        if not failed or attempt == 2:
            break
        # Share one jittered delay across the retry round, never one timer per ticker.
        delay = (2.0 if rate_limited else 0.5) * (2 ** attempt)
        time.sleep(random.uniform(delay, 1.5 * delay))
        pending = failed
    return results


# ------------------------------------------------------------------
# Public Unauthenticated Crypto Spot Data (OKX & Binance)
# ------------------------------------------------------------------


def fetch_okx_public_quote(
    ident: Dict[str, str],
    timeout: float = 6.0,
) -> Dict[str, Any]:
    """Fetch live 24h crypto spot ticker from OKX public REST API."""
    inst_id = crypto_okx_inst_id(ident["canonical"])
    resp = requests.get(
        "https://www.okx.com/api/v5/market/ticker",
        params={"instId": inst_id},
        headers=HTTP_HEADERS,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"OKX public ticker HTTP {resp.status_code}")
    payload = resp.json()
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list) or not data:
        raise RuntimeError(f"OKX public ticker empty for {inst_id}")
    row = data[0]
    price = safe_float(row.get("last"))
    open24 = safe_float(row.get("open24h")) or safe_float(row.get("sodUtc0"))
    if price is None or price <= 0:
        raise RuntimeError(f"OKX public ticker invalid price for {inst_id}")
    prev_close = open24 if (open24 is not None and open24 > 0) else price
    change = round(price - prev_close, 6)
    change_pct = round(((price - prev_close) / prev_close) * 100.0, 2) if prev_close > 0 else 0.0
    ts_ms = safe_float(row.get("ts"))
    updated_dt = (
        datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc)
        if ts_ms and ts_ms > 0
        else datetime.now(timezone.utc)
    )
    return {
        "symbol": ident["input"],
        "canonical_symbol": ident["canonical"],
        "name": f"{ident['canonical']} Spot",
        "exchange": "OKX",
        "market": "crypto",
        "currency": ident["currency"],
        "price": round(price, 6),
        "change": change,
        "change_percent": change_pct,
        "volume": int(safe_float(row.get("vol24h")) or 0),
        "open": safe_float(row.get("open24h")),
        "high": safe_float(row.get("high24h")),
        "low": safe_float(row.get("low24h")),
        "prev_close": prev_close,
        "previous_close": prev_close,
        "source": "okx_public",
        "quality_status": QualityStatus.REALTIME,
        "updated_at": updated_dt.isoformat(),
    }


def fetch_binance_public_quote(
    ident: Dict[str, str],
    timeout: float = 6.0,
) -> Dict[str, Any]:
    """Fetch live 24h crypto spot ticker from Binance public REST API."""
    pair = crypto_binance_symbol(ident["canonical"])
    resp = requests.get(
        "https://api.binance.com/api/v3/ticker/24hr",
        params={"symbol": pair},
        headers=HTTP_HEADERS,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Binance public ticker HTTP {resp.status_code}")
    row = resp.json()
    if not isinstance(row, dict):
        raise RuntimeError(f"Binance public ticker malformed for {pair}")
    price = safe_float(row.get("lastPrice"))
    if price is None or price <= 0:
        raise RuntimeError(f"Binance public ticker invalid price for {pair}")
    prev_close = safe_float(row.get("prevClosePrice")) or safe_float(row.get("openPrice")) or price
    change = safe_float(row.get("priceChange"))
    if change is None:
        change = round(price - prev_close, 6)
    change_pct = safe_float(row.get("priceChangePercent"))
    if change_pct is None:
        change_pct = round(((price - prev_close) / prev_close) * 100.0, 2) if prev_close > 0 else 0.0
    ts_ms = safe_float(row.get("closeTime"))
    updated_dt = (
        datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc)
        if ts_ms and ts_ms > 0
        else datetime.now(timezone.utc)
    )
    return {
        "symbol": ident["input"],
        "canonical_symbol": ident["canonical"],
        "name": f"{ident['canonical']} Spot",
        "exchange": "BINANCE",
        "market": "crypto",
        "currency": ident["currency"],
        "price": round(price, 6),
        "change": round(change, 6),
        "change_percent": round(change_pct, 2),
        "volume": int(safe_float(row.get("volume")) or 0),
        "open": safe_float(row.get("openPrice")),
        "high": safe_float(row.get("highPrice")),
        "low": safe_float(row.get("lowPrice")),
        "prev_close": prev_close,
        "previous_close": prev_close,
        "source": "binance_public",
        "quality_status": QualityStatus.REALTIME,
        "updated_at": updated_dt.isoformat(),
    }


def fetch_okx_public_bars(
    ident: Dict[str, str],
    interval: str = "1d",
    limit: int = 300,
    timeout: float = 8.0,
) -> BarFetchResult:
    """Fetch OKX candles, aggregating 4h strictly from genuine 60m bars."""
    inst_id = crypto_okx_inst_id(ident["canonical"])
    iv_low = str(interval or "1d").strip().lower()
    want_4h = iv_low in ("4h", "240m")
    fetch_iv = "60m" if want_4h else iv_low
    okx_intra = {
        "1m": ("1m", 60),
        "5m": ("5m", 300),
        "15m": ("15m", 900),
        "30m": ("30m", 1800),
        "60m": ("1H", 3600),
        "1h": ("1H", 3600),
    }
    if fetch_iv in okx_intra:
        bar_param, bar_span_sec = okx_intra[fetch_iv]
        is_intraday = True
    else:
        bar_param = "1Dutc"
        is_intraday = False
        bar_span_sec = 86400

    requested_limit = max(4, int(limit))
    if want_4h:
        requested_limit *= 4
    req_limit = max(30, min(requested_limit, 300))
    resp = requests.get(
        "https://www.okx.com/api/v5/market/candles",
        params={"instId": inst_id, "bar": bar_param, "limit": str(req_limit)},
        headers=HTTP_HEADERS,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"OKX public candles HTTP {resp.status_code}")
    payload = resp.json()
    rows = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"OKX public candles empty for {inst_id}")

    now_sec = int(datetime.now(timezone.utc).timestamp())
    raw_bars: List[Dict[str, Any]] = []
    for item in rows:
        if not isinstance(item, list) or len(item) < 6:
            continue
        ts_ms = safe_float(item[0])
        if ts_ms is None or ts_ms <= 0:
            continue
        ts_sec = int(ts_ms // 1000)
        is_closed = (str(item[8]) == "1") if len(item) > 8 else ((ts_sec + bar_span_sec) <= now_sec)
        if is_intraday:
            bar = sanitize_intraday_bar(ts_sec, "UTC", item[1], item[2], item[3], item[4], item[5])
            if bar is not None:
                bar["is_closed"] = bool(is_closed)
                bar["closed"] = bool(is_closed)
                raw_bars.append(bar)
        else:
            d_str = datetime.fromtimestamp(ts_sec, tz=timezone.utc).strftime("%Y-%m-%d")
            bar = sanitize_ohlcv_bar(d_str, item[1], item[2], item[3], item[4], item[5], min_price=1e-9)
            if bar is not None:
                bar["is_closed"] = bool(is_closed)
                bar["closed"] = bool(is_closed)
                raw_bars.append(bar)

    bars, validation_meta = _strict_provider_bars(
        raw_bars,
        ident=ident,
        interval="60m" if want_4h else ("1d" if not is_intraday else fetch_iv),
        require_closed=False,
    )
    if not want_4h:
        return BarFetchResult(
            bars=bars,
            source="okx_public",
            adjustment_mode="unadjusted",
            meta=validation_meta,
        )
    aggregation = aggregate_60m_bars_to_4h_result(
        bars,
        "UTC",
        market="crypto",
        require_closed=True,
    )
    if not aggregation.bars:
        from data_gateway.bar_validation import UnsupportedAggregationError

        raise UnsupportedAggregationError(
            aggregation.error_code or "UNSUPPORTED_4H_AGGREGATION",
            aggregation.error_message or "OKX 60m bars cannot form complete 4h bars",
            aggregation,
        )
    return BarFetchResult(
        bars=aggregation.bars,
        source="okx_public",
        adjustment_mode="unadjusted",
        meta={
            **validation_meta,
            "aggregation": aggregation.metadata(),
            "aggregated_from": "60m",
        },
    )


def fetch_binance_public_bars(
    ident: Dict[str, str],
    interval: str = "1d",
    limit: int = 365,
    timeout: float = 8.0,
) -> BarFetchResult:
    """Fetch Binance klines, aggregating 4h strictly from genuine 60m bars."""
    pair = crypto_binance_symbol(ident["canonical"])
    iv_low = str(interval or "1d").strip().lower()
    want_4h = iv_low in ("4h", "240m")
    fetch_iv = "60m" if want_4h else iv_low
    bin_intra = {
        "1m": ("1m", 60_000.0),
        "5m": ("5m", 300_000.0),
        "15m": ("15m", 900_000.0),
        "30m": ("30m", 1_800_000.0),
        "60m": ("1h", 3_600_000.0),
        "1h": ("1h", 3_600_000.0),
    }
    if fetch_iv in bin_intra:
        iv_param, bar_span_ms = bin_intra[fetch_iv]
        is_intraday = True
    else:
        iv_param = "1d"
        is_intraday = False
        bar_span_ms = 86_400_000.0

    requested_limit = max(4, int(limit))
    if want_4h:
        requested_limit *= 4
    req_limit = max(30, min(requested_limit, 1000))
    resp = requests.get(
        "https://api.binance.com/api/v3/klines",
        params={"symbol": pair, "interval": iv_param, "limit": str(req_limit)},
        headers=HTTP_HEADERS,
        timeout=timeout,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"Binance public klines HTTP {resp.status_code}")
    rows = resp.json()
    if not isinstance(rows, list) or not rows:
        raise RuntimeError(f"Binance public klines empty for {pair}")

    now_ms = datetime.now(timezone.utc).timestamp() * 1000.0
    raw_bars: List[Dict[str, Any]] = []
    for item in rows:
        if not isinstance(item, list) or len(item) < 6:
            continue
        ts_ms = safe_float(item[0])
        if ts_ms is None or ts_ms <= 0:
            continue
        close_ms = safe_float(item[6]) if len(item) > 6 else None
        is_closed = (close_ms <= now_ms) if (close_ms is not None and close_ms > 0) else ((ts_ms + bar_span_ms) <= now_ms)
        ts_sec = int(ts_ms // 1000)
        if is_intraday:
            bar = sanitize_intraday_bar(ts_sec, "UTC", item[1], item[2], item[3], item[4], item[5])
            if bar is not None:
                bar["is_closed"] = bool(is_closed)
                bar["closed"] = bool(is_closed)
                raw_bars.append(bar)
        else:
            d_str = datetime.fromtimestamp(ts_sec, tz=timezone.utc).strftime("%Y-%m-%d")
            bar = sanitize_ohlcv_bar(d_str, item[1], item[2], item[3], item[4], item[5], min_price=1e-9)
            if bar is not None:
                bar["is_closed"] = bool(is_closed)
                bar["closed"] = bool(is_closed)
                raw_bars.append(bar)

    bars, validation_meta = _strict_provider_bars(
        raw_bars,
        ident=ident,
        interval="60m" if want_4h else ("1d" if not is_intraday else fetch_iv),
        require_closed=False,
    )
    if not want_4h:
        return BarFetchResult(
            bars=bars,
            source="binance_public",
            adjustment_mode="unadjusted",
            meta=validation_meta,
        )
    aggregation = aggregate_60m_bars_to_4h_result(
        bars,
        "UTC",
        market="crypto",
        require_closed=True,
    )
    if not aggregation.bars:
        from data_gateway.bar_validation import UnsupportedAggregationError

        raise UnsupportedAggregationError(
            aggregation.error_code or "UNSUPPORTED_4H_AGGREGATION",
            aggregation.error_message or "Binance 60m bars cannot form complete 4h bars",
            aggregation,
        )
    return BarFetchResult(
        bars=aggregation.bars,
        source="binance_public",
        adjustment_mode="unadjusted",
        meta={
            **validation_meta,
            "aggregation": aggregation.metadata(),
            "aggregated_from": "60m",
        },
    )

