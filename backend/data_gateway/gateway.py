import logging
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, wait as futures_wait
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from dateutil.relativedelta import relativedelta
from sqlalchemy import func, or_
from sqlalchemy.dialects import sqlite as sqlite_dialect

from data_gateway.cache import (
    DualModeCache,
    TTL_BENCHMARK_QUOTE,
    TTL_FUNDAMENTALS,
    TTL_KLINE,
    TTL_QUOTE,
    build_composite_market_cache_key,
)
from data_gateway.bar_validation import (
    BarSeriesValidationError,
    aggregate_60m_bars_to_4h_result,
    validate_bar_series,
)
from data_gateway.contracts import normalize_data_time
from data_gateway.freshness import assess_bar_freshness, infer_interval_from_bars
from data_gateway.providers import (
    BarFetchResult,
    MARKET_BAR_PROVIDERS,
    MARKET_QUOTE_PROVIDERS,
    cn_tencent_volume_multiplier,
    fetch_binance_public_bars,
    fetch_binance_public_quote,
    fetch_okx_public_bars,
    fetch_okx_public_quote,
    # Stooq automated CSV fetching retired in QuantPilot 2.0 (ADR-05):
    # 2026-12-13 live probes confirmed 0/5 symbols pass stooq.com's JS anti-bot browser gate.
    fetch_tencent_bars,
    fetch_tencent_rt_quote,
    fetch_tencent_valuation,
    fetch_yahoo_v8_bars,
    fetch_yahoo_v8_intraday_bars,
    fetch_yahoo_v8_quote,
    fetch_yfinance_bars,
    fetch_yfinance_info,
    fetch_yfinance_intraday_bars,
    fetch_yfinance_quote,
    normalize_yf_dividend_yield,
    safe_float,
    safe_str,
)
from data_gateway.openbb_providers import (
    fetch_cboe_bars,
    fetch_cboe_quote,
    fetch_fed_treasury_yields,
    fetch_fed_us10y_quote,
    fetch_finnhub_quote,
    fetch_fred_macro_indicators,
    fetch_nasdaq_bars,
    fetch_nasdaq_fundamentals,
    fetch_nasdaq_quote,
    fetch_nyfed_sofr,
    fetch_sec_edgar_fundamentals,
    get_provider_catalog,
    supports_cboe,
    supports_federal_reserve,
    supports_finnhub,
    supports_nasdaq,
    supports_sec_edgar,
)
from data_gateway.commercial_providers import (
    fetch_alpha_vantage_bars,
    fetch_alpha_vantage_fundamentals,
    fetch_fmp_fundamentals,
    fetch_fmp_quote,
    fetch_polygon_bars,
    fetch_polygon_quote,
    supports_alpha_vantage,
    supports_fmp,
    supports_polygon,
)
from data_gateway.global_sources import (
    fetch_eastmoney_us_hk_fundamentals,
    fetch_eastmoney_us_hk_quote,
    fetch_sina_hk_quote,
    fetch_sina_us_daily_bars,
    fetch_sina_us_quote,
    fetch_tencent_hk_bars,
)
from data_gateway.cn_sources import (
    fetch_cn_tencent_kline,
    fetch_sina_cn_financials,
)
from config import settings
from data_gateway.quality import (
    QualityStatus,
    assess_bar_series_quality,
    normalize_quality_status,
)
from data_gateway.resilience import ProviderResilienceController
from data_gateway.symbols import (
    default_exchange_for,
    resolve_bar_instrument_meta,
    resolve_symbol_identity,
)
from database import SessionLocal, engine, ensure_market_tables
from models.market import (
    DataSourceHealth,
    FundamentalSnapshotRecord,
    HistoricalBar,
    StockQuote,
)

logger = logging.getLogger(__name__)

UPSERT_CHUNK_SIZE = 200
HISTORY_START_GRACE_DAYS = 10
QUOTE_BATCH_MAX_WORKERS = 20
QUOTE_BATCH_DEFAULT_TIMEOUT_SEC = 2.5
BENCHMARK_QUOTE_SYMBOLS: frozenset[str] = frozenset(
    {
        "SPY",
        "QQQ",
        "DIA",
        "^VIX",
        "2800.HK",
        "3033.HK",
        "000300.SH",
        "399006.SZ",
        "^TNX",
        "GLD",
        "BTC-USDT",
        "ETH-USDT",
    }
)
_QUOTE_BATCH_EXECUTOR = ThreadPoolExecutor(max_workers=36, thread_name_prefix="qp-quote-batch")
_BG_PERSIST_EXECUTOR = ThreadPoolExecutor(max_workers=2, thread_name_prefix="qp-quote-persist")
_HEALTH_DB_WRITE_THROTTLE_SEC = 30.0

# ADR-05 / 2026-12-13 live probe: Stooq automated CSV download is permanently disabled from
# active fallback chains because stooq.com intercepts automated HTTP requests with a JavaScript
# browser-verification challenge (0/5 probes returned CSV data). Users can still import manually
# downloaded Stooq archives via the local USER_IMPORTED CSV importer.
RETIRED_AUTO_PROVIDERS: frozenset[str] = frozenset({"stooq"})


def normalize_tencent_a_share_bars(
    bars: Sequence[Dict[str, Any]],
    ident: Dict[str, str],
    *,
    raw_unit: str = "lots",
) -> List[Dict[str, Any]]:
    """Convert Tencent A-share volume from lots (手) × 100 -> shares (股) idempotently.

    Respects ``cn_tencent_volume_multiplier(ident)``:
      - Regular A-shares (SH/SZ/BJ main, ChiNext, ETFs): ``100.0`` (lots -> shares)
      - STAR Market equities (688xxx/689xxx): ``1.0`` (Tencent already reports shares)
      - Non-A-share markets (HK/US): ``1.0`` (1:1 shares)

    Bars already tagged ``volume_unit == "shares"`` are never multiplied a second time.
    """
    mult = float(cn_tencent_volume_multiplier(ident))
    unit_hint = str(raw_unit or "lots").strip().lower()
    normalized: List[Dict[str, Any]] = []
    for raw_bar in bars:
        bar = dict(raw_bar)
        existing_unit = str(bar.get("volume_unit") or "").strip().lower()
        vol = safe_float(bar.get("volume"))
        if vol is not None and vol >= 0.0:
            should_scale = (
                mult != 1.0
                and existing_unit != "shares"
                and (existing_unit == "lots" or unit_hint == "lots")
            )
            if should_scale:
                bar["volume"] = round(vol * mult, 8)
            else:
                bar["volume"] = vol
        bar["volume_unit"] = "shares"
        normalized.append(bar)
    return normalized


def detect_tencent_volume_unit_anomaly(
    tencent_volume_shares: float,
    reference_volume_shares: float,
) -> bool:
    """Return True if Tencent and reference volumes diverge by ~100x (lot/share unit mismatch)."""
    tv = safe_float(tencent_volume_shares)
    rv = safe_float(reference_volume_shares)
    if tv is None or rv is None or tv <= 0.0 or rv <= 0.0:
        return False
    ratio = tv / rv
    return ratio <= 0.02 or ratio >= 50.0


def tag_fred_macro_compliance(payload: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Enforce ADR-05 FRED copyright & non-training compliance tags on any FRED macro output."""
    if not isinstance(payload, dict):
        return payload
    out = dict(payload)
    out["copyright_class"] = "THIRD_PARTY_RESTRICTED"
    out["ai_training_allowed"] = False
    out["research_scope"] = "LOCAL_NON_TRAINING_ONLY"
    return out


def _contract_status_for_quality(quality_status: Any) -> str:
    quality = str(quality_status or "").strip().upper()
    if quality == QualityStatus.UNAVAILABLE:
        return "UNAVAILABLE"
    if quality == "STALE":
        return "STALE"
    if quality == "DELAYED":
        return "DELAYED"
    if quality in ("INVALID", "INVALID_PAYLOAD"):
        return "INVALID_PAYLOAD"
    return "OK"


def _data_time_from_bars(bars: List[Dict[str, Any]]) -> Any:
    if not bars:
        return None
    last = bars[-1]
    for key in ("time", "datetime", "date", "label"):
        value = last.get(key)
        if value is not None and value != "":
            return value
    return None


def _attach_quote_contract(
    quote: Dict[str, Any],
    *,
    market: str,
    currency: str,
    data_time: Any = None,
    status: Optional[str] = None,
) -> Dict[str, Any]:
    out = dict(quote)
    out["market"] = out.get("market") or market
    out["currency"] = out.get("currency") or currency
    if "source" not in out:
        out["source"] = "none"
    if "fetched_at" not in out:
        out["fetched_at"] = out.get("updated_at") or datetime.now(timezone.utc).isoformat()
    out["data_time"] = normalize_data_time(
        out.get("data_time") or data_time or out.get("updated_at")
    )
    if "status" not in out:
        out["status"] = status or _contract_status_for_quality(out.get("quality_status"))
    return out


def _attach_provenance_contract(
    provenance: Dict[str, Any],
    *,
    bars: List[Dict[str, Any]],
    market: str,
    currency: str,
    data_time: Any = None,
    status: Optional[str] = None,
    interval: Optional[str] = None,
) -> Dict[str, Any]:
    out = dict(provenance)
    out["market"] = out.get("market") or market
    out["currency"] = out.get("currency") or currency
    out.setdefault("source", "none")
    out.setdefault("fetched_at", datetime.now(timezone.utc).isoformat())
    out["data_time"] = normalize_data_time(
        data_time
        if data_time is not None
        else (_data_time_from_bars(bars) or out.get("data_time"))
    )
    fresh_interval = interval or out.get("interval") or (
        infer_interval_from_bars(bars) if bars else None
    )
    freshness: Optional[Dict[str, Any]] = None
    if fresh_interval:
        try:
            freshness = assess_bar_freshness(
                bars,
                market=out.get("market") or market,
                interval=fresh_interval,
            )
        except Exception:  # freshness must never break a data response
            freshness = None
    if freshness is not None:
        out["interval"] = fresh_interval
        out["is_stale"] = bool(freshness.get("is_stale"))
        out["expected_latest"] = freshness.get("expected_latest")
        out["actual_latest"] = freshness.get("actual_latest")
        out["freshness"] = freshness
    # 零成交量且 OHLC 完全相同的"结算打印"根数：让调用方知道序列里有多少根不是真实成交。
    if bars:
        out["synthetic_close_count"] = sum(
            1 for bar in bars if isinstance(bar, dict) and bar.get("synthetic_close")
        )
    if status is None:
        if not bars:
            status = "UNAVAILABLE"
        else:
            status = _contract_status_for_quality(out.get("quality_status"))
    out["status"] = status
    return out


def _downgrade_stale_quality(
    provenance: Dict[str, Any],
    bars: List[Dict[str, Any]],
    *,
    market: str,
    interval: Optional[str] = None,
) -> Dict[str, Any]:
    """Mark a cached/derived series STALE when it is older than the last closed bar.

    Only called on paths that serve previously persisted data, so a live response
    keeps its own quality label.
    """
    if not bars:
        return provenance
    try:
        verdict = assess_bar_freshness(bars, market=market, interval=interval)
    except Exception:
        return provenance
    if verdict.get("is_stale"):
        provenance["quality_status"] = QualityStatus.STALE
        provenance["status"] = "STALE"
    return provenance


def _strict_gateway_bars(
    bars: List[Dict[str, Any]],
    *,
    interval: str,
    ident: Dict[str, str],
    require_closed: bool,
) -> tuple[List[Dict[str, Any]], Dict[str, Any], str]:
    validation = validate_bar_series(
        bars,
        interval=interval,
        market=ident.get("market"),
        timezone_name=ident.get("timezone") or "UTC",
        require_closed=require_closed,
    )
    if not validation.valid_bars:
        status = "EMPTY" if validation.total_bars == 0 else "INVALID_PAYLOAD"
    elif validation.rejections:
        status = "PARTIAL"
    else:
        status = "OK"
    return validation.valid_bars, validation.metadata(), status

PERIOD_SPECS: Dict[str, Dict[str, Any]] = {
    "5d": {"days": 7, "months": 0, "years": 0, "yahoo_range": "5d", "tencent_count": 10},
    "1mo": {"days": 31, "months": 1, "years": 0, "yahoo_range": "1mo", "tencent_count": 30},
    "3mo": {"days": 92, "months": 3, "years": 0, "yahoo_range": "3mo", "tencent_count": 80},
    "6mo": {"days": 184, "months": 6, "years": 0, "yahoo_range": "6mo", "tencent_count": 150},
    "1y": {"days": 366, "months": 0, "years": 1, "yahoo_range": "1y", "tencent_count": 280},
    "2y": {"days": 731, "months": 0, "years": 2, "yahoo_range": "2y", "tencent_count": 550},
    # Yahoo v8 does not reliably accept range="3y"; fetch 5y and slice cleanly to 3y.
    "3y": {"days": 1096, "months": 0, "years": 3, "yahoo_range": "5y", "tencent_count": 820},
    "5y": {"days": 1826, "months": 0, "years": 5, "yahoo_range": "5y", "tencent_count": 1320},
    "10y": {"days": 3653, "months": 0, "years": 10, "yahoo_range": "10y", "tencent_count": 2640},
}

INTERVAL_MAP: Dict[str, str] = {
    "1d": "1d",
    "1D": "1d",
    "1wk": "1wk",
    "1w": "1wk",
    "1W": "1wk",
    "1WK": "1wk",
    "1mo": "1mo",
    "1M": "1mo",
    "1MO": "1mo",
    "1m": "1m",
    "5m": "5m",
    "5M": "5m",
    "15m": "15m",
    "15M": "15m",
    "30m": "30m",
    "30M": "30m",
    "1h": "60m",
    "1H": "60m",
    "60m": "60m",
    "60M": "60m",
    "4h": "4h",
    "4H": "4h",
    "240m": "4h",
    "240M": "4h",
}

INTRADAY_INTERVALS: Tuple[str, ...] = ("1m", "5m", "15m", "30m", "60m", "4h")

FUNDAMENTAL_22_FIELDS: Tuple[str, ...] = (
    "sector",
    "industry",
    "market_cap",
    "pe_ttm",
    "forward_pe",
    "pb",
    "ps_ttm",
    "ev_ebitda",
    "peg_ratio",
    "roe",
    "gross_margin",
    "operating_margin",
    "revenue_growth_yoy",
    "earnings_growth_yoy",
    "debt_to_equity",
    "current_ratio",
    "free_cash_flow",
    "total_revenue",
    "fcf_to_revenue",
    "dividend_yield",
    "beta",
    "next_earnings_days",
)

FINANCIAL_STATEMENT_6_FIELDS: Tuple[str, ...] = (
    "net_income",
    "operating_cash_flow",
    "total_assets",
    "total_liabilities",
    "shareholders_equity",
    "roic",
)


def _merge_unique(first: List[str], second: List[str]) -> List[str]:
    seen: Set[str] = set()
    out: List[str] = []
    for item in (*first, *second):
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _parse_iso_bar_date(raw_date: Any) -> Optional[str]:
    """Validate and return a canonical YYYY-MM-DD bar date string, or None if invalid."""
    if not isinstance(raw_date, str):
        return None
    d_str = raw_date.strip()[:10]
    if len(d_str) != 10 or d_str[4] != "-" or d_str[7] != "-":
        return None
    try:
        date.fromisoformat(d_str)
    except ValueError:
        return None
    return d_str


def _normalize_period(period: Optional[str]) -> str:
    if period is None:
        return "1y"
    if not isinstance(period, str):
        raise ValueError(
            f"Unsupported period {period!r}; supported: {sorted(PERIOD_SPECS.keys())}"
        )
    p = period.strip().lower()
    if p not in PERIOD_SPECS:
        raise ValueError(
            f"Unsupported period {period!r}; supported: {sorted(PERIOD_SPECS.keys())}"
        )
    return p


def _normalize_interval(interval: Optional[str]) -> str:
    supported_msg = "1d, 1m, 5m, 15m, 30m, 1h, 60m, 4h, 240m, 1wk, 1mo"
    if interval is None:
        return "1d"
    if not isinstance(interval, str):
        raise ValueError(f"Unsupported interval {interval!r}; supported: {supported_msg}")
    raw = interval.strip()
    if not raw:
        raise ValueError(f"Unsupported interval {interval!r}; supported: {supported_msg}")
    norm = INTERVAL_MAP.get(raw) or INTERVAL_MAP.get(raw.upper()) or INTERVAL_MAP.get(raw.lower())
    if not norm:
        raise ValueError(f"Unsupported interval {interval!r}; supported: {supported_msg}")
    return norm


def _compute_target_start(period: str, anchor_date: date) -> date:
    spec = PERIOD_SPECS[period]
    if spec["years"]:
        return anchor_date - relativedelta(years=spec["years"])
    if spec["months"]:
        return anchor_date - relativedelta(months=spec["months"])
    return anchor_date - timedelta(days=spec["days"])


def _period_start_grace_days(norm_period: str) -> int:
    spec = PERIOD_SPECS[norm_period]
    return min(HISTORY_START_GRACE_DAYS, max(1, spec["days"] // 4))


def _bars_cover_period_window(
    bars: List[Dict[str, Any]],
    norm_period: str,
    today_local: date,
) -> bool:
    """Return True if an ascending bar series covers norm_period start (within scaled grace) without sparsity."""
    if not bars:
        return False
    try:
        earliest_date = date.fromisoformat(bars[0]["date"])
        latest_date = date.fromisoformat(bars[-1]["date"])
    except (KeyError, TypeError, ValueError):
        return False
    target_start = _compute_target_start(norm_period, today_local)
    grace_days = _period_start_grace_days(norm_period)
    span_days = (latest_date - earliest_date).days
    # Normal trading calendars yield ~0.65-0.70 bars/calendar day; <0.40 or too few bars signals gapped history.
    is_sparse = (
        len(bars) < 2
        or (norm_period == "5d" and len(bars) < 3)
        or (span_days >= 14 and len(bars) < max(3, int(span_days * 0.40)))
    )
    return earliest_date <= target_start + timedelta(days=grace_days) and not is_sparse


def _last_expected_trading_day(today_local: date) -> date:
    wd = today_local.weekday()  # Mon=0 .. Fri=4, Sat=5, Sun=6
    if wd == 5:
        return today_local - timedelta(days=1)
    if wd == 6:
        return today_local - timedelta(days=2)
    return today_local


def _contract_interval(raw_interval: str) -> str:
    """Map a user interval to the contract's token (`60m`->`1h`, `240m`->`4h`, `1M`->`1mo`).

    `1M` (monthly) and `1m` (one minute) differ only by case, so the raw string must be
    inspected before lowercasing; otherwise monthly bars are judged as one-minute bars.
    """
    from quant_core.markets import to_contract_interval

    return to_contract_interval(raw_interval)


def _is_bar_closed_for_market(bar_date_str: str, market: Optional[str], now_utc: Optional[datetime] = None) -> bool:
    """Return True if the daily bar `bar_date_str` has completed its trading session."""
    try:
        b_date = date.fromisoformat(str(bar_date_str)[:10])
    except Exception:
        return True
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    try:
        from services.market_calendar import market_for_symbol_market, session_close_utc

        mkt_code = market_for_symbol_market(market or "us_equity")
        close_dt = session_close_utc(mkt_code, b_date)
        if close_dt is not None:
            return now >= close_dt
    except Exception:
        pass
    return b_date < now.date()


def _plan_bar_sync(
    existing_bars: List[Dict[str, Any]],
    db_meta: Optional[Dict[str, Any]],
    norm_period: str,
    today_local: date,
    force_refresh: bool,
    *,
    market: Optional[str] = None,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Exact MD-2 gap-aware incremental sync planner with MD-1 adjustment-mode & unclosed-bar refresh checking."""
    spec = PERIOD_SPECS[norm_period]

    db_modes: Set[str] = set(db_meta.get("adjustment_modes") or set()) if db_meta else set()
    has_consistent_mode = len(db_modes) == 1 and "unknown" not in db_modes
    db_mode: Optional[str] = next(iter(db_modes)) if has_consistent_mode else None

    if not existing_bars or not has_consistent_mode:
        return {
            "action": "fetch_full",
            "yahoo_range": spec["yahoo_range"],
            "tencent_count": spec["tencent_count"],
            "replace_incompatible": True,
            "db_mode": db_mode,
        }

    latest_date = date.fromisoformat(existing_bars[-1]["date"])
    covers_start = _bars_cover_period_window(existing_bars, norm_period, today_local)
    gap_days = (today_local - latest_date).days

    # Prevent freezing an unclosed intraday bar as final EOD: if latest_date == today_local and DB row was
    # written before session close, refresh incrementally once session closes (or after 15m intraday).
    intraday_partial_needs_refresh = False
    if market is not None and latest_date == today_local and db_meta and db_meta.get("updated_at"):
        try:
            from services.market_calendar import market_for_symbol_market, session_close_utc

            now_ref = now_utc or datetime.now(timezone.utc)
            if now_ref.tzinfo is None:
                now_ref = now_ref.replace(tzinfo=timezone.utc)
            upd_raw = str(db_meta["updated_at"]).replace("Z", "+00:00")
            upd_dt = datetime.fromisoformat(upd_raw)
            if upd_dt.tzinfo is None:
                upd_dt = upd_dt.replace(tzinfo=timezone.utc)
            mkt_code = market_for_symbol_market(market)
            close_dt = session_close_utc(mkt_code, latest_date)
            if close_dt is not None and upd_dt < close_dt:
                if now_ref >= close_dt or (now_ref - upd_dt).total_seconds() >= 900:
                    intraday_partial_needs_refresh = True
        except Exception:
            intraday_partial_needs_refresh = False

    if (
        not force_refresh
        and not intraday_partial_needs_refresh
        and covers_start
        and latest_date >= _last_expected_trading_day(today_local)
    ):
        return {
            "action": "skip_fresh",
            "yahoo_range": None,
            "tencent_count": 0,
            "replace_incompatible": False,
            "db_mode": db_mode,
        }

    if not covers_start:
        return {
            "action": "fetch_full",
            "yahoo_range": spec["yahoo_range"],
            "tencent_count": spec["tencent_count"],
            "replace_incompatible": False,
            "db_mode": db_mode,
        }

    # Incremental tail sync sized strictly to cover the actual gap since latest_date.
    if gap_days <= 4:
        yahoo_range, tencent_count = "5d", 10
    elif gap_days <= 25:
        yahoo_range, tencent_count = "1mo", 30
    elif gap_days <= 80:
        yahoo_range, tencent_count = "3mo", 80
    elif gap_days <= 165:
        yahoo_range, tencent_count = "6mo", 150
    elif gap_days <= 340:
        yahoo_range, tencent_count = "1y", 280
    elif gap_days <= 700:
        yahoo_range, tencent_count = "2y", 550
    elif gap_days <= 1800:
        yahoo_range, tencent_count = "5y", 1320
    else:
        yahoo_range, tencent_count = "10y", 2640

    return {
        "action": "fetch_incremental",
        "yahoo_range": yahoo_range,
        "tencent_count": tencent_count,
        "replace_incompatible": False,
        "db_mode": db_mode,
    }


def _slice_bars_to_period(
    daily_bars: List[Dict[str, Any]],
    norm_period: str,
    today_local: date,
    allow_stale_anchor: bool = True,
) -> List[Dict[str, Any]]:
    if not daily_bars:
        return []
    cutoff = _compute_target_start(norm_period, today_local).isoformat()
    sliced = [b for b in daily_bars if b["date"] >= cutoff]
    if not sliced and allow_stale_anchor:
        latest_dt = date.fromisoformat(daily_bars[-1]["date"])
        stale_cutoff = _compute_target_start(norm_period, latest_dt).isoformat()
        sliced = [b for b in daily_bars if b["date"] >= stale_cutoff]
    return sliced


def _resample_bars(daily_bars: List[Dict[str, Any]], norm_interval: str) -> List[Dict[str, Any]]:
    if norm_interval == "1d" or not daily_bars:
        return [
            {
                "date": str(b["date"])[:10],
                "open": round(float(b["open"]), 8),
                "high": round(float(b["high"]), 8),
                "low": round(float(b["low"]), 8),
                "close": round(float(b["close"]), 8),
                "volume": round(max(0.0, float(b["volume"])), 8),
            }
            for b in daily_bars
        ]

    df = pd.DataFrame(daily_bars)
    df["dt"] = pd.to_datetime(df["date"])
    df = df.set_index("dt").sort_index()
    # pandas 3.x requires "ME" (MonthEnd); "M" was removed.
    rule = "W-FRI" if norm_interval == "1wk" else "ME"
    agg = (
        df.resample(rule)
        .agg(
            {
                "date": "last",
                "open": "first",
                "high": "max",
                "low": "min",
                "close": "last",
                "volume": "sum",
            }
        )
        .dropna(subset=["open", "high", "low", "close"])
    )
    return [
        {
            "date": str(row["date"])[:10],
            "open": round(float(row["open"]), 8),
            "high": round(float(row["high"]), 8),
            "low": round(float(row["low"]), 8),
            "close": round(float(row["close"]), 8),
            "volume": round(max(0.0, float(row["volume"])), 8),
        }
        for _, row in agg.iterrows()
    ]


def _get_dialect_insert(db):
    dialect_name = db.bind.dialect.name if db.bind is not None else engine.dialect.name
    if dialect_name == "postgresql":
        from sqlalchemy.dialects import postgresql as pg_dialect

        return pg_dialect.insert
    if dialect_name == "sqlite":
        return sqlite_dialect.insert
    return None


class ProviderHealthRegistry:
    """Thread-safe in-memory provider telemetry complementing SQLAlchemy DataSourceHealth."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._stats: Dict[str, Dict[str, Any]] = {}

    def record(
        self,
        source_name: str,
        latency_ms: float,
        success: bool,
        err_msg: str = "",
        was_fallback: bool = False,
    ) -> float:
        with self._lock:
            entry = self._stats.setdefault(
                source_name,
                {
                    "success_count": 0,
                    "failure_count": 0,
                    "fallback_triggers": 0,
                    "total_latency_ms": 0.0,
                    "avg_latency_ms": 0.0,
                    "last_error": None,
                },
            )
            if success:
                entry["success_count"] += 1
            else:
                entry["failure_count"] += 1
                entry["last_error"] = (err_msg or "Provider error")[:250]
            if was_fallback:
                entry["fallback_triggers"] += 1
            entry["total_latency_ms"] += max(0.0, float(latency_ms))
            total = entry["success_count"] + entry["failure_count"]
            entry["avg_latency_ms"] = round(entry["total_latency_ms"] / total, 2) if total > 0 else 0.0
            return round((entry["success_count"] / total) * 100.0, 2) if total > 0 else 100.0

    def snapshot(self) -> Dict[str, Dict[str, Any]]:
        with self._lock:
            return {k: dict(v) for k, v in self._stats.items()}


_health_write_lock = threading.Lock()


class MarketDataGateway:
    def __init__(self, cache: Optional[DualModeCache] = None):
        self.cache: DualModeCache = cache if cache is not None else DualModeCache()
        # Only actually implemented providers are listed here (MD-8 honesty).
        self.sources: List[str] = [
            "yahoo_v8",
            "yfinance",
            "cboe_cdn",
            "nasdaq_api",
            "sec_edgar",
            "federal_reserve",
            "finnhub",
            "tencent",
            "tencent_rt",
            # "stooq" permanently retired from active automated sources (live JS anti-bot block, ADR-05)
            "okx_public",
            "binance_public",
        ]
        self.fallback_chains: Dict[str, List[str]] = {
            "us_equity": [
                "yahoo_v8",
                "yfinance",
                "cboe_cdn",
                "nasdaq_api",
                "tencent",
                # "stooq" removed: blocked by live JS anti-bot challenge (ADR-05)
                "local_db_cache",
            ],
            "hk_equity": ["yahoo_v8", "tencent", "yfinance", "local_db_cache"],
            "a_share": ["tencent", "yahoo_v8", "yfinance", "local_db_cache"],
            "crypto": ["okx_public", "binance_public", "yahoo_v8", "yfinance", "local_db_cache"],
        }
        self.health_registry = ProviderHealthRegistry()
        self.resilience = ProviderResilienceController(
            global_max_concurrency=20,
            default_max_concurrency=12,
        )
        self._stale_quotes_lock = threading.Lock()
        self._stale_quotes: Dict[str, Dict[str, Any]] = {}
        self._health_db_last_write: Dict[str, float] = {}
        self._pending_quote_writes: Set[str] = set()
        self._pending_quote_writes_lock = threading.Lock()

    # ------------------------------------------------------------------
    # Thin mockable provider wrapper seams (all live HTTP/yfinance lives in providers.py / openbb_providers.py)
    # ------------------------------------------------------------------
    def _fetch_yahoo_v8_bars(
        self,
        ident: Dict[str, str],
        range_str: str = "2y",
        interval: str = "1d",
        *,
        prefer_raw: bool = False,
    ) -> BarFetchResult:
        return fetch_yahoo_v8_bars(
            ident, range_str=range_str, interval=interval, prefer_raw=prefer_raw
        )

    def _fetch_yfinance_bars(
        self,
        ident: Dict[str, str],
        period: str = "2y",
        *,
        prefer_raw: bool = False,
    ) -> BarFetchResult:
        return fetch_yfinance_bars(ident, period=period, prefer_raw=prefer_raw)

    def _fetch_cboe_bars(self, ident: Dict[str, str]) -> BarFetchResult:
        return fetch_cboe_bars(ident)

    def _fetch_nasdaq_bars(self, ident: Dict[str, str], limit: int = 520) -> BarFetchResult:
        return fetch_nasdaq_bars(ident, limit=limit)

    def _fetch_tencent_bars(self, ident: Dict[str, str], count: int = 520) -> BarFetchResult:
        res = fetch_tencent_bars(ident, count=count)
        mult = float(cn_tencent_volume_multiplier(ident))
        # providers.fetch_tencent_bars already applies cn_tencent_volume_multiplier;
        # normalize any bar explicitly marked in raw lots without double-scaling.
        clean_bars = normalize_tencent_a_share_bars(res.bars, ident, raw_unit="shares")
        meta = dict(res.meta or {})
        meta["volume_unit"] = "shares"
        meta["tencent_a_share_lot_multiplier"] = mult
        return BarFetchResult(
            bars=clean_bars,
            source=res.source,
            adjustment_mode=res.adjustment_mode,
            meta=meta,
        )

    def _fetch_stooq_bars(self, ident: Dict[str, str]) -> BarFetchResult:
        # Deprecated / disabled (ADR-05): 2026-12-13 live probes confirmed Stooq blocks
        # automated CSV requests with a JS browser-verification challenge (0/5 succeeded).
        raise RuntimeError(
            f"Stooq automatic bar fetch is disabled (live JS anti-bot block) for {ident.get('canonical', '')}; "
            "download CSV manually and import as USER_IMPORTED instead."
        )

    def _fetch_yahoo_v8_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return fetch_yahoo_v8_quote(ident)

    def _fetch_yfinance_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return fetch_yfinance_quote(ident)

    def _fetch_cboe_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return fetch_cboe_quote(ident)

    def _fetch_nasdaq_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return fetch_nasdaq_quote(ident)

    def _fetch_finnhub_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return fetch_finnhub_quote(ident)

    def _fetch_fed_us10y_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return fetch_fed_us10y_quote(ident)

    def _fetch_tencent_rt_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return fetch_tencent_rt_quote(ident)

    def _fetch_okx_public_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return fetch_okx_public_quote(ident)

    def _fetch_binance_public_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return fetch_binance_public_quote(ident)

    def _fetch_okx_public_bars(
        self, ident: Dict[str, str], interval: str = "1d", limit: int = 300
    ) -> BarFetchResult:
        return fetch_okx_public_bars(ident, interval=interval, limit=limit)

    def _fetch_binance_public_bars(
        self, ident: Dict[str, str], interval: str = "1d", limit: int = 365
    ) -> BarFetchResult:
        return fetch_binance_public_bars(ident, interval=interval, limit=limit)

    def _fetch_yfinance_info(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return fetch_yfinance_info(ident)

    def _fetch_tencent_valuation(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return fetch_tencent_valuation(ident)

    def _fetch_sec_edgar_fundamentals(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return fetch_sec_edgar_fundamentals(ident)

    def _fetch_nasdaq_fundamentals(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return fetch_nasdaq_fundamentals(ident)

    def _fetch_fed_treasury_yields(self) -> Dict[str, Any]:
        return fetch_fed_treasury_yields()

    def _fetch_nyfed_sofr(self) -> Dict[str, Any]:
        return fetch_nyfed_sofr()

    def _fetch_fred_macro_indicators(self) -> Dict[str, Any]:
        return tag_fred_macro_compliance(fetch_fred_macro_indicators()) or {
            "available": False,
            "copyright_class": "THIRD_PARTY_RESTRICTED",
            "ai_training_allowed": False,
            "research_scope": "LOCAL_NON_TRAINING_ONLY",
        }

    def _fetch_polygon_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return fetch_polygon_quote(ident)

    def _fetch_polygon_bars(
        self, ident: Dict[str, str], *, days_back: int = 365, interval: str = "1d", adjusted: bool = True
    ) -> BarFetchResult:
        return fetch_polygon_bars(ident, days_back=days_back, interval=interval, adjusted=adjusted)

    def _fetch_fmp_quote(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return fetch_fmp_quote(ident)

    def _fetch_fmp_fundamentals(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return fetch_fmp_fundamentals(ident)

    def _fetch_alpha_vantage_bars(self, ident: Dict[str, str], *, outputsize: str = "compact") -> BarFetchResult:
        return fetch_alpha_vantage_bars(ident, outputsize=outputsize)

    def _fetch_alpha_vantage_fundamentals(self, ident: Dict[str, str]) -> Dict[str, Any]:
        return fetch_alpha_vantage_fundamentals(ident)

    def _fetch_yahoo_v8_intraday_bars(
        self, ident: Dict[str, str], range_str: str = "3mo", interval: str = "60m"
    ) -> BarFetchResult:
        return fetch_yahoo_v8_intraday_bars(ident, range_str=range_str, interval=interval)

    def _fetch_yfinance_intraday_bars(
        self, ident: Dict[str, str], period: str = "3mo", interval: str = "60m"
    ) -> BarFetchResult:
        return fetch_yfinance_intraday_bars(ident, period=period, interval=interval)

    @staticmethod
    def _is_toolkits_v2_profile() -> bool:
        raw = (os.getenv("QUANTPILOT_DATA_PROFILE") or settings.QUANTPILOT_DATA_PROFILE or "").strip().lower()
        return raw == "toolkits_v2"

    @staticmethod
    def _allow_tier_d_providers() -> bool:
        raw = os.getenv("ALLOW_TIER_D_PROVIDERS")
        if raw is not None and raw.strip():
            return raw.strip().lower() in ("1", "true", "yes", "on")
        return bool(settings.ALLOW_TIER_D_PROVIDERS)

    def _effective_bar_providers(self, market: str) -> Optional[List[str]]:
        if not self._is_toolkits_v2_profile():
            raw_chain = MARKET_BAR_PROVIDERS.get(market)
            if raw_chain is None:
                return None
            # Exclude retired automated providers (e.g. stooq blocked by live JS anti-bot gate).
            return [p for p in raw_chain if p not in RETIRED_AUTO_PROVIDERS]
        tier_d = self._allow_tier_d_providers()
        if market == "us_equity":
            # "stooq" permanently excluded (live JS anti-bot block, ADR-05).
            base = ["sina_us_daily", "cboe_cdn", "polygon", "alpha_vantage", "tencent"]
            return base + (["yahoo_v8", "yfinance", "nasdaq_api"] if tier_d else [])
        if market == "hk_equity":
            base = ["tencent_hk_toolkit", "tencent"]
            return base + (["yahoo_v8", "yfinance"] if tier_d else [])
        if market == "a_share":
            base = ["tencent_cn_toolkit", "tencent"]
            return base + (["yahoo_v8", "yfinance"] if tier_d else [])
        if market == "crypto":
            base = ["okx_public", "binance_public"]
            return base + (["yahoo_v8", "yfinance"] if tier_d else [])
        raw_chain = MARKET_BAR_PROVIDERS.get(market)
        if raw_chain is None:
            return None
        return [p for p in raw_chain if p not in RETIRED_AUTO_PROVIDERS]

    def _effective_quote_providers(self, market: str) -> Optional[List[str]]:
        if not self._is_toolkits_v2_profile():
            return MARKET_QUOTE_PROVIDERS.get(market)
        tier_d = self._allow_tier_d_providers()
        if market == "us_equity":
            base = [
                "tencent_rt",
                "sina_us_rt",
                "eastmoney_push2",
                "cboe_cdn",
                "finnhub",
                "polygon",
                "fmp",
                "federal_reserve",
            ]
            return base + (["yahoo_v8", "yfinance", "nasdaq_api"] if tier_d else [])
        if market == "hk_equity":
            base = ["tencent_rt", "sina_hk_rt", "eastmoney_push2"]
            return base + (["yahoo_v8", "yfinance"] if tier_d else [])
        if market == "a_share":
            base = ["tencent_rt"]
            return base + (["yahoo_v8", "yfinance"] if tier_d else [])
        if market == "crypto":
            base = ["okx_public", "binance_public"]
            return base + (["yahoo_v8", "yfinance"] if tier_d else [])
        return MARKET_QUOTE_PROVIDERS.get(market)

    def _dispatch_bar_provider(
        self,
        prov_name: str,
        ident: Dict[str, str],
        yahoo_range: str,
        tencent_count: int,
        *,
        prefer_raw: bool = False,
    ) -> BarFetchResult:
        if prov_name == "sina_us_daily":
            return fetch_sina_us_daily_bars(ident, count=tencent_count)
        if prov_name == "tencent_hk_toolkit":
            return fetch_tencent_hk_bars(ident, interval="1d", count=tencent_count)
        if prov_name == "tencent_cn_toolkit":
            cn_res = fetch_cn_tencent_kline(
                ident,
                interval="1d",
                count=tencent_count,
                adjust="" if prefer_raw else "qfq",
            )
            cn_meta = dict(cn_res.meta or {})
            cn_meta["volume_unit"] = "shares"
            cn_meta["tencent_a_share_lot_multiplier"] = float(cn_tencent_volume_multiplier(ident))
            return BarFetchResult(
                bars=normalize_tencent_a_share_bars(cn_res.bars, ident, raw_unit="shares"),
                source=cn_res.source,
                adjustment_mode=cn_res.adjustment_mode,
                meta=cn_meta,
            )
        if prov_name == "yahoo_v8":
            if prefer_raw:
                try:
                    return self._fetch_yahoo_v8_bars(
                        ident, range_str=yahoo_range, interval="1d", prefer_raw=True
                    )
                except TypeError:
                    return self._fetch_yahoo_v8_bars(ident, range_str=yahoo_range, interval="1d")
            return self._fetch_yahoo_v8_bars(ident, range_str=yahoo_range, interval="1d")
        if prov_name == "yfinance":
            if prefer_raw:
                try:
                    return self._fetch_yfinance_bars(ident, period=yahoo_range, prefer_raw=True)
                except TypeError:
                    return self._fetch_yfinance_bars(ident, period=yahoo_range)
            return self._fetch_yfinance_bars(ident, period=yahoo_range)
        if prov_name == "cboe_cdn":
            return self._fetch_cboe_bars(ident)
        if prov_name == "nasdaq_api":
            return self._fetch_nasdaq_bars(ident, limit=max(60, tencent_count))
        if prov_name == "polygon":
            days_back = max(30, int(tencent_count * 1.5))
            return self._fetch_polygon_bars(
                ident, days_back=days_back, interval="1d", adjusted=not prefer_raw
            )
        if prov_name == "alpha_vantage":
            out_size = "full" if tencent_count > 90 else "compact"
            return self._fetch_alpha_vantage_bars(ident, outputsize=out_size)
        if prov_name == "tencent":
            return self._fetch_tencent_bars(ident, count=tencent_count)
        if prov_name == "stooq":
            return self._fetch_stooq_bars(ident)
        if prov_name == "okx_public":
            return self._fetch_okx_public_bars(ident, interval="1d", limit=min(300, max(60, tencent_count)))
        if prov_name == "binance_public":
            return self._fetch_binance_public_bars(ident, interval="1d", limit=min(1000, max(60, tencent_count)))
        raise ValueError(f"Unknown bar provider: {prov_name}")

    def _dispatch_quote_provider(self, prov_name: str, ident: Dict[str, str]) -> Dict[str, Any]:
        if prov_name == "sina_us_rt":
            return fetch_sina_us_quote(ident)
        if prov_name == "sina_hk_rt":
            return fetch_sina_hk_quote(ident)
        if prov_name == "eastmoney_push2":
            return fetch_eastmoney_us_hk_quote(ident)
        if prov_name == "yahoo_v8":
            return self._fetch_yahoo_v8_quote(ident)
        if prov_name == "yfinance":
            return self._fetch_yfinance_quote(ident)
        if prov_name == "cboe_cdn":
            return self._fetch_cboe_quote(ident)
        if prov_name == "nasdaq_api":
            return self._fetch_nasdaq_quote(ident)
        if prov_name == "finnhub":
            return self._fetch_finnhub_quote(ident)
        if prov_name == "polygon":
            return self._fetch_polygon_quote(ident)
        if prov_name == "fmp":
            return self._fetch_fmp_quote(ident)
        if prov_name == "federal_reserve":
            return self._fetch_fed_us10y_quote(ident)
        if prov_name == "tencent_rt":
            return self._fetch_tencent_rt_quote(ident)
        if prov_name == "okx_public":
            return self._fetch_okx_public_quote(ident)
        if prov_name == "binance_public":
            return self._fetch_binance_public_quote(ident)
        raise ValueError(f"Unknown quote provider: {prov_name}")

    def _provider_supports_symbol(self, prov_name: str, ident: Dict[str, str]) -> bool:
        if prov_name in ("sina_us_rt", "sina_us_daily"):
            canon = (ident.get("canonical") or "").strip()
            return ident.get("market") == "us_equity" and bool(canon) and not canon.startswith("^") and "=" not in canon
        if prov_name in ("sina_hk_rt", "tencent_hk_toolkit"):
            return ident.get("market") == "hk_equity"
        if prov_name == "tencent_cn_toolkit":
            return ident.get("market") == "a_share"
        if prov_name == "eastmoney_push2":
            canon = (ident.get("canonical") or "").strip()
            return ident.get("market") in ("us_equity", "hk_equity") and not canon.startswith("^") and "=" not in canon
        if prov_name == "cboe_cdn":
            return supports_cboe(ident)
        if prov_name == "nasdaq_api":
            return supports_nasdaq(ident)
        if prov_name == "finnhub":
            return supports_finnhub(ident)
        if prov_name == "polygon":
            return supports_polygon(ident)
        if prov_name == "fmp":
            return supports_fmp(ident)
        if prov_name == "alpha_vantage":
            return supports_alpha_vantage(ident)
        if prov_name == "federal_reserve":
            return supports_federal_reserve(ident)
        if prov_name in ("tencent", "tencent_rt"):
            return bool(ident.get("tencent"))
        if prov_name == "stooq":
            # Retired from automated fallback chains due to live JS anti-bot block (ADR-05).
            return False
        if prov_name in ("okx_public", "binance_public"):
            return ident.get("market") == "crypto"
        if prov_name in ("yahoo_v8", "yfinance"):
            return bool(ident.get("yahoo"))
        return False

    def _quote_ttl_for_symbol(self, canonical: str) -> int:
        return TTL_BENCHMARK_QUOTE if canonical in BENCHMARK_QUOTE_SYMBOLS else TTL_QUOTE

    def _remember_stale_quote(self, canonical: str, quote_data: Dict[str, Any]) -> None:
        if not isinstance(quote_data, dict):
            return
        if quote_data.get("quality_status") == QualityStatus.UNAVAILABLE:
            return
        price = safe_float(quote_data.get("price"))
        if price is None or price <= 0:
            return
        with self._stale_quotes_lock:
            if len(self._stale_quotes) >= 1024 and canonical not in self._stale_quotes:
                self._stale_quotes.pop(next(iter(self._stale_quotes)))
            self._stale_quotes[canonical] = dict(quote_data)

    def _get_stale_quote(self, ident: Dict[str, str]) -> Optional[Dict[str, Any]]:
        canonical = ident["canonical"]
        with self._stale_quotes_lock:
            hit = self._stale_quotes.get(canonical)
            if hit is None:
                return None
            out = dict(hit)
        out["symbol"] = ident["input"]
        out["canonical_symbol"] = canonical
        out["quality_status"] = QualityStatus.STALE
        out["cache_hit"] = True
        out["timeout_fallback"] = True
        return _attach_quote_contract(
            out,
            market=ident["market"],
            currency=ident["currency"],
            data_time=out.get("updated_at"),
            status="STALE",
        )

    def _is_read_only_db_guard(self) -> bool:
        return os.environ.get("QP_DB_READ_ONLY_GUARD", "").strip().lower() in ("1", "true", "yes")

    def _should_defer_db_write(self) -> bool:
        if os.environ.get("PYTEST_CURRENT_TEST"):
            return False
        import database as _db_mod

        active_eng = getattr(_db_mod, "engine", engine)
        return getattr(active_eng.dialect, "name", "") != "sqlite"

    # ------------------------------------------------------------------
    # Telemetry (H10: UPPERCASE HEALTHY/DEGRADED, fixes first-failure error_count=None bug)
    # ------------------------------------------------------------------
    def _write_health_to_db(
        self,
        source_name: str,
        status_val: str,
        clean_latency: float,
        success_rate: float,
        initial_err_count: int,
        now_naive: datetime,
        details_val: str,
        success: bool,
    ) -> None:
        ensure_market_tables()
        with _health_write_lock:
            db = SessionLocal()
            try:
                dialect_insert = _get_dialect_insert(db)
                if dialect_insert is not None:
                    table = DataSourceHealth.__table__
                    stmt = dialect_insert(table).values(
                        source_name=source_name,
                        status=status_val,
                        latency_ms=clean_latency,
                        success_rate=success_rate,
                        error_count=initial_err_count,
                        last_sync_at=now_naive,
                        details=details_val,
                    )
                    update_fields: Dict[str, Any] = {
                        "status": stmt.excluded.status,
                        "latency_ms": stmt.excluded.latency_ms,
                        "success_rate": stmt.excluded.success_rate,
                        "last_sync_at": stmt.excluded.last_sync_at,
                        "details": stmt.excluded.details,
                    }
                    if not success:
                        update_fields["error_count"] = (
                            func.coalesce(table.c.error_count, 0) + 1
                        )
                    stmt = stmt.on_conflict_do_update(
                        index_elements=["source_name"],
                        set_=update_fields,
                    )
                    db.execute(stmt)
                else:
                    record = db.query(DataSourceHealth).filter_by(source_name=source_name).first()
                    if not record:
                        record = DataSourceHealth(
                            source_name=source_name,
                            status=status_val,
                            latency_ms=clean_latency,
                            success_rate=success_rate,
                            error_count=initial_err_count,
                            last_sync_at=now_naive,
                            details=details_val,
                        )
                        db.add(record)
                    else:
                        record.status = status_val
                        record.latency_ms = clean_latency
                        record.success_rate = success_rate
                        record.last_sync_at = now_naive
                        record.details = details_val
                        if not success:
                            record.error_count = int(record.error_count or 0) + 1
                db.commit()
            except Exception as exc:
                logger.error("Error saving data source health for %s: %s", source_name, exc)
                db.rollback()
            finally:
                db.close()

    def _record_health(
        self,
        source_name: str,
        latency_ms: float,
        success: bool,
        err_msg: str = "",
        was_fallback: bool = False,
    ) -> None:
        success_rate = self.health_registry.record(
            source_name,
            latency_ms=latency_ms,
            success=success,
            err_msg=err_msg,
            was_fallback=was_fallback,
        )
        if self._is_read_only_db_guard():
            return
        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        clean_latency = round(max(0.0, float(latency_ms)), 2)
        status_val = "HEALTHY" if success else "DEGRADED"
        details_val = "Operational" if success else (err_msg or "Provider error")[:250]
        initial_err_count = 0 if success else 1

        if self._should_defer_db_write():
            now_mono = time.monotonic()
            last_ts = self._health_db_last_write.get(source_name, 0.0)
            if success and (now_mono - last_ts) < _HEALTH_DB_WRITE_THROTTLE_SEC:
                return
            self._health_db_last_write[source_name] = now_mono
            _BG_PERSIST_EXECUTOR.submit(
                self._write_health_to_db,
                source_name,
                status_val,
                clean_latency,
                success_rate,
                initial_err_count,
                now_naive,
                details_val,
                success,
            )
            return

        self._write_health_to_db(
            source_name,
            status_val,
            clean_latency,
            success_rate,
            initial_err_count,
            now_naive,
            details_val,
            success,
        )

    # Fast-fail budget & short negative cache for confirmed nonexistent symbols
    QUOTE_FETCH_BUDGET_SEC: float = 4.5
    TTL_UNAVAILABLE_QUOTE: int = 45

    @staticmethod
    def _is_authoritative_not_found_error(err_msg: str) -> bool:
        """Return True when a live provider cleanly confirms a symbol does not exist
        (as opposed to transient network, rate-limit, server, or missing-API-key errors)."""
        msg = (err_msg or "").strip().lower()
        if not msg:
            return False
        transient_markers = (
            "timeout",
            "timed out",
            "429",
            "too many requests",
            "rate limit",
            "500",
            "502",
            "503",
            "504",
            "bad gateway",
            "service unavailable",
            "connection",
            "connecterror",
            "readerror",
            "remoteprotocolerror",
            "ssl",
            "eof",
            "reset",
            "dns",
            "not configured",
            "missing api key",
            "api key",
            "unauthorized",
            "401",
            "403",
            "forbidden",
            "circuit",
            "cooldown",
        )
        if any(tok in msg for tok in transient_markers):
            return False
        not_found_markers = (
            "404",
            "not found",
            "no data",
            "empty",
            "non-positive price",
            "no valid price",
            "no price",
            "invalid symbol",
            "unknown symbol",
            "delisted",
            "no quote",
            "missing quote",
            "no chart",
            "unrecognized",
        )
        return any(tok in msg for tok in not_found_markers)

    # ------------------------------------------------------------------
    # Live bar fallback helper (shared by get_bars_with_provenance & get_quote)
    # ------------------------------------------------------------------
    def _fetch_live_bars_chain(
        self,
        ident: Dict[str, str],
        yahoo_range: str,
        tencent_count: int,
        skip_providers: Optional[Set[str]] = None,
        force_refresh: bool = False,
        *,
        prefer_raw: bool = False,
        deadline: Optional[float] = None,
    ) -> Tuple[Optional[BarFetchResult], List[str]]:
        providers = self._effective_bar_providers(ident["market"])
        if providers is None:
            return None, [f"unsupported_market:{ident['market']}"]
        skipped = skip_providers or set()
        tried: List[str] = []
        deferred_cooldown: List[str] = []

        def _try_provider(prov_name: str) -> Optional[BarFetchResult]:
            tried.append(prov_name)
            t0 = time.perf_counter()
            was_fallback = len(tried) > 1 or bool(skipped)
            try:
                with self.resilience.acquire_slot(prov_name):
                    if prefer_raw:
                        result = self._dispatch_bar_provider(
                            prov_name,
                            ident,
                            yahoo_range=yahoo_range,
                            tencent_count=tencent_count,
                            prefer_raw=True,
                        )
                    else:
                        result = self._dispatch_bar_provider(
                            prov_name,
                            ident,
                            yahoo_range=yahoo_range,
                            tencent_count=tencent_count,
                        )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                if result and result.bars:
                    self.resilience.record_success(prov_name)
                    self._record_health(prov_name, elapsed_ms, True, was_fallback=was_fallback)
                    return result
                raise RuntimeError(f"{prov_name} returned empty bars for {ident['canonical']}")
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                self.resilience.record_failure(prov_name, str(exc))
                self._record_health(
                    prov_name,
                    elapsed_ms,
                    False,
                    str(exc),
                    was_fallback=was_fallback,
                )
                logger.warning("Bar fetch failed via %s for %s: %s", prov_name, ident["canonical"], exc)
                return None

        for prov_name in providers:
            if deadline is not None and time.perf_counter() >= deadline:
                break
            if prov_name in skipped:
                continue
            if not self._provider_supports_symbol(prov_name, ident):
                continue
            if not force_refresh and self.resilience.is_in_cooldown(prov_name):
                deferred_cooldown.append(prov_name)
                continue
            result = _try_provider(prov_name)
            if result is not None:
                return result, tried

        # Half-open recovery probe: if all non-cooled-down providers failed, probe deferred providers once
        for prov_name in deferred_cooldown:
            if deadline is not None and time.perf_counter() >= deadline:
                break
            result = _try_provider(prov_name)
            if result is not None:
                return result, tried

        return None, tried

    # ------------------------------------------------------------------
    # Public Quote API (F4, H1, H2, MD-4, INV-01)
    # ------------------------------------------------------------------
    @staticmethod
    def _quote_from_bars(
        ident: Dict[str, str],
        bars: List[Dict[str, Any]],
        source: str,
        quality_status: str,
        tried: List[str],
        cache_hit: bool,
        latency_ms: float,
        updated_at: Optional[str] = None,
    ) -> Dict[str, Any]:
        last = bars[-1]
        prev = bars[-2] if len(bars) >= 2 else last
        price = float(last["close"])
        prev_close = float(prev["close"])
        change = price - prev_close
        change_pct = (change / prev_close * 100.0) if prev_close > 0 else 0.0
        return _attach_quote_contract({
            "symbol": ident["input"],
            "canonical_symbol": ident["canonical"],
            "name": ident["canonical"],
            "exchange": default_exchange_for(ident),
            "currency": ident["currency"],
            "market": ident["market"],
            "market_timezone": ident["timezone"],
            "price": round(price, 4),
            "change": round(change, 4),
            "change_percent": round(change_pct, 2),
            "open": round(float(last["open"]), 4),
            "high": round(float(last["high"]), 4),
            "low": round(float(last["low"]), 4),
            "previous_close": round(prev_close, 4),
            "volume": round(max(0.0, float(last["volume"])), 2),
            "amount": safe_float(last.get("amount")),
            "turnover_rate": safe_float(last.get("turnover_rate")),
            "market_cap": None,
            "pe_ratio": None,
            "pb_ratio": None,
            "dividend_yield": None,
            "fifty_two_week_high": None,
            "fifty_two_week_low": None,
            "source": source,
            "quality_status": normalize_quality_status(quality_status),
            "updated_at": updated_at or datetime.now(timezone.utc).isoformat(),
            "fallback_chain_tried": list(tried),
            "cache_hit": cache_hit,
            "latency_ms": round(latency_ms, 2),
        }, market=ident["market"], currency=ident["currency"], data_time=_data_time_from_bars(bars))

    def get_quote(self, symbol: str, force_refresh: bool = False) -> Dict[str, Any]:
        ident = resolve_symbol_identity(symbol)
        canonical = ident["canonical"]
        cache_key = f"quote:{canonical}"
        neg_cache_key = f"quote_neg:{canonical}"

        if force_refresh:
            self.cache.invalidate_prefix(neg_cache_key)
        else:
            cached = self.cache.get(cache_key)
            if isinstance(cached, dict) and cached.get("quality_status") != QualityStatus.UNAVAILABLE:
                out = dict(cached)
                out["symbol"] = ident["input"]
                out["canonical_symbol"] = canonical
                out["cache_hit"] = True
                out["latency_ms"] = 0.0
                return _attach_quote_contract(
                    out,
                    market=ident["market"],
                    currency=ident["currency"],
                )
            neg_cached = self.cache.get(neg_cache_key)
            if isinstance(neg_cached, dict) and neg_cached.get("quality_status") == QualityStatus.UNAVAILABLE:
                out = dict(neg_cached)
                out["symbol"] = ident["input"]
                out["canonical_symbol"] = canonical
                out["cache_hit"] = True
                out["latency_ms"] = 0.0
                return _attach_quote_contract(
                    out,
                    market=ident["market"],
                    currency=ident["currency"],
                    status="UNAVAILABLE",
                )

        def _compute_quote() -> Dict[str, Any]:
            return self._fetch_quote_uncached(ident, cache_key, force_refresh=force_refresh)

        quote_data, _ = self.resilience.run_coalesced(f"quote:{canonical}:{int(force_refresh)}", _compute_quote)
        out = dict(quote_data)
        out["symbol"] = ident["input"]
        out["canonical_symbol"] = canonical
        return out

    def get_quotes_batch(
        self,
        symbols: Sequence[str],
        *,
        force_refresh: bool = False,
        max_workers: int = QUOTE_BATCH_MAX_WORKERS,
        per_symbol_timeout: float = QUOTE_BATCH_DEFAULT_TIMEOUT_SEC,
    ) -> Dict[str, Dict[str, Any]]:
        """Fetch quotes for multiple symbols concurrently with a hard per-batch deadline.

        Symbols that exceed `per_symbol_timeout` degrade gracefully to stale cache or
        UNAVAILABLE without blocking the batch while the background fetch finishes warming
        the cache for subsequent requests.
        """
        ordered_syms: List[str] = []
        seen_raw: Set[str] = set()
        ident_by_sym: Dict[str, Dict[str, str]] = {}
        for raw in symbols:
            if not raw or raw in seen_raw:
                continue
            seen_raw.add(raw)
            ordered_syms.append(raw)
            try:
                ident_by_sym[raw] = resolve_symbol_identity(raw)
            except Exception:
                pass

        if not ordered_syms:
            return {}

        results: Dict[str, Dict[str, Any]] = {}
        to_fetch: List[str] = []
        has_custom_get_quote = "get_quote" in self.__dict__

        # Fast-path warm cache reads without spawning executor work
        if not force_refresh and not has_custom_get_quote:
            for sym in ordered_syms:
                ident = ident_by_sym.get(sym)
                if ident is None:
                    to_fetch.append(sym)
                    continue
                canonical = ident["canonical"]
                cached = self.cache.get(f"quote:{canonical}")
                if isinstance(cached, dict) and cached.get("quality_status") != QualityStatus.UNAVAILABLE:
                    out = dict(cached)
                    out["symbol"] = ident["input"]
                    out["canonical_symbol"] = canonical
                    out["cache_hit"] = True
                    out["latency_ms"] = 0.0
                    results[sym] = _attach_quote_contract(
                        out,
                        market=ident["market"],
                        currency=ident["currency"],
                    )
                else:
                    to_fetch.append(sym)
        else:
            to_fetch = list(ordered_syms)

        if not to_fetch:
            return results

        def _fallback_quote(sym: str, reason: str) -> Dict[str, Any]:
            ident = ident_by_sym.get(sym)
            if ident is not None:
                stale = self._get_stale_quote(ident)
                if stale is not None:
                    return stale
                cached_any = self.cache.get(f"quote:{ident['canonical']}")
                if isinstance(cached_any, dict) and (safe_float(cached_any.get("price")) or 0.0) > 0:
                    out = dict(cached_any)
                    out["symbol"] = ident["input"]
                    out["canonical_symbol"] = ident["canonical"]
                    out["quality_status"] = QualityStatus.STALE
                    out["cache_hit"] = True
                    return _attach_quote_contract(
                        out,
                        market=ident["market"],
                        currency=ident["currency"],
                        data_time=out.get("updated_at"),
                        status="STALE",
                    )
                return _attach_quote_contract(
                    {
                        "symbol": ident["input"],
                        "canonical_symbol": ident["canonical"],
                        "name": ident["canonical"],
                        "exchange": default_exchange_for(ident),
                        "currency": ident["currency"],
                        "market": ident["market"],
                        "market_timezone": ident["timezone"],
                        "price": 0.0,
                        "change": 0.0,
                        "change_percent": 0.0,
                        "open": 0.0,
                        "high": 0.0,
                        "low": 0.0,
                        "previous_close": 0.0,
                        "volume": 0.0,
                        "source": reason,
                        "quality_status": QualityStatus.UNAVAILABLE,
                        "updated_at": datetime.now(timezone.utc).isoformat(),
                        "fallback_chain_tried": [reason],
                        "cache_hit": False,
                        "latency_ms": round(per_symbol_timeout * 1000.0, 2),
                    },
                    market=ident["market"],
                    currency=ident["currency"],
                    status="UNAVAILABLE",
                )
            return {
                "symbol": sym,
                "canonical_symbol": sym,
                "price": 0.0,
                "change": 0.0,
                "change_percent": 0.0,
                "quality_status": QualityStatus.UNAVAILABLE,
                "source": reason,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }

        def _run_one(sym: str) -> Dict[str, Any]:
            if force_refresh:
                try:
                    return self.get_quote(sym, force_refresh=True)
                except TypeError:
                    return self.get_quote(sym)
            return self.get_quote(sym)

        timeout_sec = max(0.05, float(per_symbol_timeout))
        future_map = {_QUOTE_BATCH_EXECUTOR.submit(_run_one, sym): sym for sym in to_fetch}
        done, not_done = futures_wait(future_map.keys(), timeout=timeout_sec)

        for fut in done:
            sym = future_map[fut]
            try:
                results[sym] = fut.result()
            except Exception as exc:
                logger.warning("Batch quote fetch failed for %s: %s", sym, exc)
                results[sym] = _fallback_quote(sym, "error_fallback")

        for fut in not_done:
            sym = future_map[fut]
            logger.warning(
                "Batch quote fetch timed out after %.2fs for %s; returning fallback while background fetch completes",
                timeout_sec,
                sym,
            )
            results[sym] = _fallback_quote(sym, "timeout_fallback")

        return results

    def _fetch_quote_uncached(
        self,
        ident: Dict[str, str],
        cache_key: str,
        *,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        canonical = ident["canonical"]
        total_t0 = time.perf_counter()
        budget_sec = float(getattr(self, "QUOTE_FETCH_BUDGET_SEC", 4.5) or 4.5)
        deadline = total_t0 + max(0.5, budget_sec)
        tried: List[str] = []
        failed_live: Set[str] = set()
        deferred_cooldown: List[str] = []
        not_found_confirmations = 0
        yahoo_authoritative_404 = False
        quote_providers = self._effective_quote_providers(ident["market"])
        if quote_providers is None:
            quote_providers = []
            tried.append(f"unsupported_market:{ident['market']}")

        def _try_quote(prov_name: str) -> Optional[Dict[str, Any]]:
            nonlocal not_found_confirmations, yahoo_authoritative_404
            tried.append(prov_name)
            t0 = time.perf_counter()
            was_fallback = len(tried) > 1
            try:
                with self.resilience.acquire_slot(prov_name):
                    raw_quote = self._dispatch_quote_provider(prov_name, ident)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                price_val = safe_float(raw_quote.get("price")) if isinstance(raw_quote, dict) else None
                if price_val is None or price_val <= 0:
                    raise RuntimeError(f"{prov_name} returned non-positive price for {canonical}")

                self.resilience.record_success(prov_name)
                self._record_health(prov_name, elapsed_ms, True, was_fallback=was_fallback)
                total_ms = (time.perf_counter() - total_t0) * 1000.0

                raw_open = safe_float(raw_quote.get("open"))
                open_val = raw_open if (raw_open is not None and raw_open > 0) else price_val
                raw_high = safe_float(raw_quote.get("high"))
                high_val = (
                    max(raw_high, open_val, price_val)
                    if (raw_high is not None and raw_high > 0)
                    else max(open_val, price_val)
                )
                raw_low = safe_float(raw_quote.get("low"))
                low_val = (
                    min(raw_low, open_val, price_val)
                    if (raw_low is not None and raw_low > 0)
                    else min(open_val, price_val)
                )
                raw_prev = safe_float(raw_quote.get("previous_close"))
                prev_val = raw_prev if (raw_prev is not None and raw_prev > 0) else price_val
                raw_vol = safe_float(raw_quote.get("volume"))
                vol_val = max(0.0, raw_vol) if raw_vol is not None else 0.0
                raw_chg = safe_float(raw_quote.get("change"))
                raw_chg_pct = safe_float(raw_quote.get("change_percent"))

                quote_data = {
                    "symbol": ident["input"],
                    "canonical_symbol": canonical,
                    "name": safe_str(raw_quote.get("name")) or canonical,
                    "exchange": safe_str(raw_quote.get("exchange")) or default_exchange_for(ident),
                    "currency": safe_str(raw_quote.get("currency")) or ident["currency"],
                    "market": ident["market"],
                    "market_timezone": ident["timezone"],
                    "price": round(price_val, 4),
                    "change": round(raw_chg if raw_chg is not None else (price_val - prev_val), 4),
                    "change_percent": round(
                        raw_chg_pct
                        if raw_chg_pct is not None
                        else ((price_val - prev_val) / prev_val * 100.0 if prev_val > 0 else 0.0),
                        2,
                    ),
                    "open": round(open_val, 4),
                    "high": round(high_val, 4),
                    "low": round(low_val, 4),
                    "previous_close": round(prev_val, 4),
                    "volume": round(vol_val, 2),
                    "amount": safe_float(raw_quote.get("amount")),
                    "turnover_rate": safe_float(raw_quote.get("turnover_rate")),
                    "market_cap": safe_float(raw_quote.get("market_cap")),
                    "pe_ratio": safe_float(raw_quote.get("pe_ratio")),
                    "pb_ratio": safe_float(raw_quote.get("pb_ratio")),
                    "dividend_yield": safe_float(raw_quote.get("dividend_yield")),
                    "fifty_two_week_high": safe_float(raw_quote.get("fifty_two_week_high")),
                    "fifty_two_week_low": safe_float(raw_quote.get("fifty_two_week_low")),
                    "source": raw_quote.get("source") or prov_name,
                    "quality_status": normalize_quality_status(raw_quote.get("quality_status")),
                    "updated_at": raw_quote.get("updated_at") or datetime.now(timezone.utc).isoformat(),
                    "fallback_chain_tried": list(tried),
                    "cache_hit": False,
                    "latency_ms": round(total_ms, 2),
                }
                quote_data = _attach_quote_contract(
                    quote_data,
                    market=ident["market"],
                    currency=ident["currency"],
                    data_time=raw_quote.get("data_time") or raw_quote.get("timestamp"),
                    status="OK",
                )
                self._remember_stale_quote(canonical, quote_data)
                self._save_quote_to_db(quote_data)
                self.cache.set(cache_key, quote_data, ttl_seconds=self._quote_ttl_for_symbol(canonical))
                return dict(quote_data)
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                err_str = str(exc)
                is_not_found = self._is_authoritative_not_found_error(err_str)
                if is_not_found:
                    not_found_confirmations += 1
                    if prov_name == "yahoo_v8" and "404" in err_str:
                        yahoo_authoritative_404 = True
                elif yahoo_authoritative_404 and prov_name == "cboe_cdn" and "403" in err_str:
                    # CBOE CDN returns 403 for unknown US tickers; paired with Yahoo HTTP 404 this confirms nonexistent symbol
                    not_found_confirmations += 1
                    is_not_found = True
                # Authoritative symbol-not-found must NOT trip provider circuit-breaker cooldowns for valid symbols
                if not is_not_found:
                    self.resilience.record_failure(prov_name, err_str)
                self._record_health(
                    prov_name, elapsed_ms, False, err_str, was_fallback=was_fallback
                )
                failed_live.add(prov_name)
                logger.warning("Quote fetch failed via %s for %s: %s", prov_name, canonical, exc)
                return None

        # Tier 1: Market-ordered live quote providers (bounded by wall-clock budget & authoritative not-found fast-fail)
        for prov_name in quote_providers:
            if not_found_confirmations >= 2 or yahoo_authoritative_404 or time.perf_counter() >= deadline:
                break
            if yahoo_authoritative_404 and prov_name == "yfinance":
                # yfinance hits the exact same Yahoo backend and wastes 4-5s retrying 404s
                continue
            if not self._provider_supports_symbol(prov_name, ident):
                continue
            if not force_refresh and self.resilience.is_in_cooldown(prov_name):
                deferred_cooldown.append(prov_name)
                continue
            q_res = _try_quote(prov_name)
            if q_res is not None:
                return q_res

        # Half-open recovery probe if all non-cooled-down quote providers failed (skip if fast-failed or over budget)
        if not_found_confirmations < 2 and not yahoo_authoritative_404 and time.perf_counter() < deadline:
            for prov_name in deferred_cooldown:
                if not_found_confirmations >= 2 or yahoo_authoritative_404 or time.perf_counter() >= deadline:
                    break
                q_res = _try_quote(prov_name)
                if q_res is not None:
                    return q_res

        # Tier 2: Remaining live bar providers (skip when authoritative not-found confirmed or budget exhausted)
        if not_found_confirmations < 2 and not yahoo_authoritative_404 and time.perf_counter() < deadline:
            bar_result, bar_tried = self._fetch_live_bars_chain(
                ident,
                yahoo_range="1mo",
                tencent_count=40,
                skip_providers=failed_live,
                deadline=deadline,
            )
            tried = _merge_unique(tried, bar_tried)
        else:
            bar_result = None
        if bar_result is not None and bar_result.bars:
            total_ms = (time.perf_counter() - total_t0) * 1000.0
            q_status = assess_bar_series_quality(
                bar_result.bars, ident["timezone"], from_db_cache=False
            )
            quote_data = self._quote_from_bars(
                ident=ident,
                bars=bar_result.bars,
                source=bar_result.source,
                quality_status=q_status,
                tried=tried,
                cache_hit=False,
                latency_ms=total_ms,
            )
            self._remember_stale_quote(canonical, quote_data)
            self._save_quote_to_db(quote_data)
            self.cache.set(cache_key, quote_data, ttl_seconds=self._quote_ttl_for_symbol(canonical))
            return dict(quote_data)

        # Tier 3: Local DB fallback (StockQuote first, then persisted HistoricalBar)
        db_quote = self._get_quote_from_db(canonical)
        if db_quote is not None and (safe_float(db_quote.get("price")) or 0.0) > 0:
            tried = _merge_unique(tried, ["local_db_cache"])
            total_ms = (time.perf_counter() - total_t0) * 1000.0
            db_quote["symbol"] = ident["input"]
            db_quote["canonical_symbol"] = canonical
            db_quote["market"] = ident["market"]
            db_quote["market_timezone"] = ident["timezone"]
            db_quote["quality_status"] = QualityStatus.STALE
            db_quote["fallback_chain_tried"] = tried
            db_quote["cache_hit"] = True
            db_quote["latency_ms"] = round(total_ms, 2)
            return _attach_quote_contract(
                db_quote,
                market=ident["market"],
                currency=ident["currency"],
                data_time=db_quote.get("updated_at"),
                status="STALE",
            )

        db_bars, db_meta = self._load_bars_from_db(canonical)
        if db_bars:
            tried = _merge_unique(tried, ["local_db_cache"])
            total_ms = (time.perf_counter() - total_t0) * 1000.0
            return self._quote_from_bars(
                ident=ident,
                bars=db_bars,
                source=(db_meta.get("source") if db_meta else None) or "local_db_cache",
                quality_status=QualityStatus.STALE,
                tried=tried,
                cache_hit=True,
                latency_ms=total_ms,
                updated_at=db_meta.get("updated_at") if db_meta else None,
            )

        # Tier 4: Explicit UNAVAILABLE (INV-01 — never fabricated, never persisted to DB)
        total_ms = (time.perf_counter() - total_t0) * 1000.0
        unavail = _attach_quote_contract({
            "symbol": ident["input"],
            "canonical_symbol": canonical,
            "name": canonical,
            "exchange": default_exchange_for(ident),
            "currency": ident["currency"],
            "market": ident["market"],
            "market_timezone": ident["timezone"],
            "price": 0.0,
            "change": 0.0,
            "change_percent": 0.0,
            "open": None,
            "high": None,
            "low": None,
            "previous_close": None,
            "volume": 0.0,
            "amount": None,
            "turnover_rate": None,
            "market_cap": None,
            "pe_ratio": None,
            "pb_ratio": None,
            "dividend_yield": None,
            "fifty_two_week_high": None,
            "fifty_two_week_low": None,
            "quality_status": QualityStatus.UNAVAILABLE,
            "source": "none",
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "fallback_chain_tried": tried,
            "cache_hit": False,
            "latency_ms": round(total_ms, 2),
            "error": f"Real quote unavailable for {ident['input']}",
        }, market=ident["market"], currency=ident["currency"], status="UNAVAILABLE")
        if not_found_confirmations >= 2 or yahoo_authoritative_404:
            self.cache.set(
                f"quote_neg:{canonical}",
                dict(unavail),
                ttl_seconds=int(getattr(self, "TTL_UNAVAILABLE_QUOTE", 45) or 45),
            )
        return unavail

    # ------------------------------------------------------------------
    # Historical OHLCV Bars (F5, MD-1, MD-2, H3, H9, MD-10)
    # ------------------------------------------------------------------
    def get_bars_with_provenance(
        self,
        symbol: str,
        period: str = "2y",
        interval: str = "1d",
        force_refresh: bool = False,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        ident = resolve_symbol_identity(symbol)
        meta = resolve_bar_instrument_meta(symbol)
        norm_period = _normalize_period(period)
        norm_interval = _normalize_interval(interval)
        canonical = ident["canonical"]

        # Intraday minute/hourly intervals (1m/5m/15m/30m/60m/4h) route through multi-provider intraday store
        if norm_interval in INTRADAY_INTERVALS:
            trend_bars, trend_prov = self.get_trend_bars(
                symbol,
                interval=norm_interval,
                period=norm_period,
                force_refresh=force_refresh,
            )
            now_utc = datetime.now(timezone.utc)
            today_local = now_utc.astimezone(ZoneInfo(ident["timezone"])).date()
            cutoff_date = _compute_target_start(norm_period, today_local).isoformat()
            sliced_intra = [
                b for b in trend_bars if str(b.get("date") or b.get("label") or "")[:10] >= cutoff_date
            ]
            if not sliced_intra:
                sliced_intra = list(trend_bars)
            clean_intra: List[Dict[str, Any]] = []
            for b in sliced_intra:
                item: Dict[str, Any] = {
                    "date": str(b.get("date") or b.get("label") or ""),
                    "open": round(float(b["open"]), 8),
                    "high": round(float(b["high"]), 8),
                    "low": round(float(b["low"]), 8),
                    "close": round(float(b["close"]), 8),
                    "volume": round(max(0.0, float(b.get("volume", 0.0) or 0.0)), 8),
                }
                if "closed" in b or "is_closed" in b:
                    c_flag = bool(b.get("closed") if "closed" in b else b.get("is_closed", True))
                    item["closed"] = c_flag
                clean_intra.append(item)
            return clean_intra, trend_prov

        cache_key = build_composite_market_cache_key(
            "bars",
            canonical_symbol=canonical,
            market=meta["market_code"],
            instrument_id=meta["instrument_id"],
            interval=norm_interval,
            source_id="auto",
            adjustment="default",
            currency=ident["currency"],
            range_or_version=norm_period,
        )

        if force_refresh:
            self.cache.invalidate_prefix(f"bars:{canonical}:")
        else:
            cached = self.cache.get(cache_key)
            if (
                isinstance(cached, dict)
                and isinstance(cached.get("bars"), list)
                and isinstance(cached.get("provenance"), dict)
            ):
                prov = dict(cached["provenance"])
                prov["cache_hit"] = True
                return list(cached["bars"]), _attach_provenance_contract(
                    prov,
                    bars=list(cached["bars"]),
                    market=ident["market"],
                    currency=ident["currency"],
                )

        now_utc = datetime.now(timezone.utc)
        today_local = now_utc.astimezone(ZoneInfo(ident["timezone"])).date()
        existing_bars_raw, db_meta = self._load_bars_from_db(canonical)
        existing_bars, existing_validation, existing_status = _strict_gateway_bars(
            existing_bars_raw,
            interval="1d",
            ident=ident,
            require_closed=False,
        )
        plan = _plan_bar_sync(
            existing_bars,
            db_meta,
            norm_period,
            today_local,
            force_refresh,
            market=ident["market"],
            now_utc=now_utc,
        )

        # Fresh DB cache skip (zero network calls)
        if plan["action"] == "skip_fresh":
            sliced = _slice_bars_to_period(
                existing_bars, norm_period, today_local, allow_stale_anchor=True
            )
            if sliced:
                resampled = _resample_bars(sliced, norm_interval)
                provenance = {
                    "source": (db_meta.get("source") if db_meta else None) or "local_db_cache",
                    "quality_status": assess_bar_series_quality(
                        sliced, ident["timezone"], from_db_cache=False
                    ),
                    "fetched_at": (db_meta.get("updated_at") if db_meta else None)
                    or datetime.now(timezone.utc).isoformat(),
                    "fallback_chain_tried": ["local_db_cache"],
                    "cache_hit": True,
                    "canonical_symbol": canonical,
                    "market": ident["market"],
                    "timezone": ident["timezone"],
                    "currency": ident["currency"],
                    "adjustment_mode": plan["db_mode"],
                }
                provenance = _downgrade_stale_quality(
                    provenance, resampled, market=ident["market"], interval=norm_interval
                )
                self.cache.set(
                    cache_key,
                    {"bars": resampled, "provenance": provenance},
                    ttl_seconds=TTL_KLINE,
                )
                base_status = existing_status if existing_validation["rejected_count"] else "OK"
                if provenance.get("quality_status") == QualityStatus.STALE:
                    base_status = "STALE"
                return resampled, _attach_provenance_contract(
                    provenance,
                    bars=resampled,
                    market=ident["market"],
                    currency=ident["currency"],
                    status=base_status,
                    interval=norm_interval,
                )

        # Live provider chain fetch
        bar_result, tried = self._fetch_live_bars_chain(
            ident,
            yahoo_range=plan["yahoo_range"],
            tencent_count=plan["tencent_count"],
            force_refresh=force_refresh,
        )

        live_status = "OK"
        if bar_result is not None and bar_result.bars:
            valid_live_bars, live_validation, live_status = _strict_gateway_bars(
                bar_result.bars,
                interval="1d",
                ident=ident,
                require_closed=False,
            )
            if not valid_live_bars:
                tried = _merge_unique(tried, ["strict_bar_validation"])
                bar_result = None
            else:
                bar_result.bars = valid_live_bars
                bar_result.meta = {
                    **(bar_result.meta or {}),
                    "bar_validation": live_validation,
                }

        if bar_result is not None and bar_result.bars:
            db_mode = plan["db_mode"]
            fetched_mode = bar_result.adjustment_mode
            final_daily: List[Dict[str, Any]] = []
            used_adj_mode = fetched_mode
            use_live_result = True

            # MD-1: Never mix incompatible adjustment modes into DB!
            if db_mode is not None and fetched_mode != db_mode:
                if (
                    plan["action"] == "fetch_full"
                    and fetched_mode in ("adjusted", "qfq")
                    and db_mode == "unadjusted"
                ):
                    if self._is_read_only_db_guard():
                        written = 0
                    elif self._should_defer_db_write():
                        _BG_PERSIST_EXECUTOR.submit(
                            self._upsert_bars_to_db,
                            canonical_symbol=canonical,
                            bars=list(bar_result.bars),
                            source=bar_result.source,
                            adjustment_mode=fetched_mode,
                            market_tz=ident["timezone"],
                            currency=ident["currency"],
                            replace_incompatible=True,
                        )
                        written = 0
                    else:
                        written = self._upsert_bars_to_db(
                            canonical_symbol=canonical,
                            bars=bar_result.bars,
                            source=bar_result.source,
                            adjustment_mode=fetched_mode,
                            market_tz=ident["timezone"],
                            currency=ident["currency"],
                            replace_incompatible=True,
                        )
                    if written > 0:
                        reloaded, _ = self._load_bars_from_db(canonical)
                        final_daily = reloaded if reloaded else list(bar_result.bars)
                    else:
                        final_daily = list(bar_result.bars)
                else:
                    self_consistent_bars = bar_result.bars
                    if plan["action"] == "fetch_incremental" and bar_result.source != "stooq":
                        full_spec = PERIOD_SPECS[norm_period]
                        try:
                            full_res = self._dispatch_bar_provider(
                                bar_result.source,
                                ident,
                                yahoo_range=full_spec["yahoo_range"],
                                tencent_count=full_spec["tencent_count"],
                            )
                            if full_res and full_res.bars:
                                self_consistent_bars = full_res.bars
                                used_adj_mode = full_res.adjustment_mode
                        except Exception as exc:
                            logger.warning(
                                "Full self-consistent refetch via %s failed for %s: %s",
                                bar_result.source,
                                canonical,
                                exc,
                            )
                    if (
                        plan["action"] == "fetch_incremental"
                        and not _bars_cover_period_window(
                            self_consistent_bars, norm_period, today_local
                        )
                        and _bars_cover_period_window(existing_bars, norm_period, today_local)
                    ):
                        use_live_result = False
                    else:
                        final_daily = self_consistent_bars
            else:
                if self._is_read_only_db_guard():
                    written = 0
                elif self._should_defer_db_write():
                    _BG_PERSIST_EXECUTOR.submit(
                        self._upsert_bars_to_db,
                        canonical_symbol=canonical,
                        bars=list(bar_result.bars),
                        source=bar_result.source,
                        adjustment_mode=fetched_mode,
                        market_tz=ident["timezone"],
                        currency=ident["currency"],
                        replace_incompatible=bool(plan["replace_incompatible"]),
                    )
                    written = 0
                else:
                    written = self._upsert_bars_to_db(
                        canonical_symbol=canonical,
                        bars=bar_result.bars,
                        source=bar_result.source,
                        adjustment_mode=fetched_mode,
                        market_tz=ident["timezone"],
                        currency=ident["currency"],
                        replace_incompatible=bool(plan["replace_incompatible"]),
                    )
                if written > 0:
                    reloaded, _ = self._load_bars_from_db(canonical)
                    final_daily = reloaded if reloaded else list(bar_result.bars)
                elif (
                    existing_bars
                    and db_mode == fetched_mode
                    and not plan["replace_incompatible"]
                ):
                    merged: Dict[str, Dict[str, Any]] = {
                        b["date"]: b for b in existing_bars
                    }
                    for b in bar_result.bars:
                        merged[b["date"]] = b
                    final_daily = [merged[d] for d in sorted(merged.keys())]
                else:
                    final_daily = list(bar_result.bars)

            if use_live_result:
                from data_gateway.split_guard import detect_and_heal_bars

                guarded_daily, split_meta = detect_and_heal_bars(
                    canonical,
                    ident["market"],
                    final_daily,
                    yahoo_symbol=ident["yahoo"],
                    allow_network_lookup=True,
                )
                sliced = _slice_bars_to_period(
                    guarded_daily, norm_period, today_local, allow_stale_anchor=True
                )
                resampled = _resample_bars(sliced, norm_interval)
                provenance = {
                    "source": bar_result.source,
                    "quality_status": assess_bar_series_quality(
                        sliced, ident["timezone"], from_db_cache=False
                    ),
                    "fetched_at": datetime.now(timezone.utc).isoformat(),
                    "fallback_chain_tried": tried,
                    "cache_hit": False,
                    "canonical_symbol": canonical,
                    "market": ident["market"],
                    "timezone": ident["timezone"],
                    "currency": ident["currency"],
                    "adjustment_mode": used_adj_mode,
                    "split_guard": split_meta,
                }
                self.cache.set(
                    cache_key,
                    {"bars": resampled, "provenance": provenance},
                    ttl_seconds=TTL_KLINE,
                )
                return resampled, _attach_provenance_contract(
                    provenance,
                    bars=resampled,
                    market=ident["market"],
                    currency=ident["currency"],
                    status=live_status,
                )

        # All live providers failed -> DB cache fallback (STALE)
        if existing_bars:
            from data_gateway.split_guard import detect_and_heal_bars

            guarded_db, split_meta = detect_and_heal_bars(
                canonical,
                ident["market"],
                existing_bars,
                yahoo_symbol=ident["yahoo"],
                allow_network_lookup=False,
            )
            sliced = _slice_bars_to_period(
                guarded_db, norm_period, today_local, allow_stale_anchor=True
            )
            resampled = _resample_bars(sliced, norm_interval)
            tried = _merge_unique(tried, ["local_db_cache"])
            db_modes = set(db_meta.get("adjustment_modes") or set()) if db_meta else set()
            adj_mode = next(iter(db_modes)) if len(db_modes) == 1 else "unknown"
            provenance = {
                "source": (db_meta.get("source") if db_meta else None) or "local_db_cache",
                "quality_status": QualityStatus.STALE,
                "fetched_at": (db_meta.get("updated_at") if db_meta else None)
                or datetime.now(timezone.utc).isoformat(),
                "fallback_chain_tried": tried,
                "cache_hit": True,
                "canonical_symbol": canonical,
                "market": ident["market"],
                "timezone": ident["timezone"],
                "currency": ident["currency"],
                "adjustment_mode": adj_mode,
                "split_guard": split_meta,
            }
            return resampled, _attach_provenance_contract(
                provenance,
                bars=resampled,
                market=ident["market"],
                currency=ident["currency"],
                status=existing_status if existing_validation["rejected_count"] else "STALE",
            )

        # Secondary offline fallback: warm LocalMarketStore Parquet snapshot (excluding USER_IMPORTED!)
        try:
            from storage.local_market_store import local_market_store

            snap_fallback = local_market_store.query_snapshot(
                canonical,
                interval="1d",
                adjustment=None,
                include_user_imported=False,
            )
            if snap_fallback and snap_fallback.get("bars"):
                pq_daily = [
                    {
                        "date": str(b.get("session_date") or b["date"])[:10],
                        "open": float(b["open"]),
                        "high": float(b["high"]),
                        "low": float(b["low"]),
                        "close": float(b["close"]),
                        "volume": float(b["volume"]),
                    }
                    for b in snap_fallback["bars"]
                ]
                pq_valid, _pq_validation, pq_status = _strict_gateway_bars(
                    pq_daily,
                    interval="1d",
                    ident=ident,
                    require_closed=False,
                )
                if not pq_valid:
                    raise ValueError("Parquet bars failed strict validation")
                sliced_pq = _slice_bars_to_period(
                    pq_valid, norm_period, today_local, allow_stale_anchor=True
                )
                resampled_pq = _resample_bars(sliced_pq, norm_interval)
                tried = _merge_unique(tried, ["local_parquet_store"])
                provenance = {
                    "source": snap_fallback.get("source_id") or "local_parquet_store",
                    "quality_status": QualityStatus.STALE,
                    "fetched_at": snap_fallback.get("fetched_at_utc")
                    or datetime.now(timezone.utc).isoformat(),
                    "fallback_chain_tried": tried,
                    "cache_hit": True,
                    "canonical_symbol": canonical,
                    "market": ident["market"],
                    "timezone": ident["timezone"],
                    "currency": ident["currency"],
                    "adjustment_mode": snap_fallback.get("adjustment") or "raw",
                }
                return resampled_pq, _attach_provenance_contract(
                    provenance,
                    bars=resampled_pq,
                    market=ident["market"],
                    currency=ident["currency"],
                    status=pq_status,
                )
        except Exception:
            pass

        # Cold empty DB + all live providers failed -> UNAVAILABLE (INV-01)
        provenance = {
            "source": "none",
            "quality_status": QualityStatus.UNAVAILABLE,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "fallback_chain_tried": tried,
            "cache_hit": False,
            "canonical_symbol": canonical,
            "market": ident["market"],
            "timezone": ident["timezone"],
            "currency": ident["currency"],
            "adjustment_mode": None,
        }
        return [], _attach_provenance_contract(
            provenance,
            bars=[],
            market=ident["market"],
            currency=ident["currency"],
            status="UNAVAILABLE",
        )

    def get_historical_bars(
        self,
        symbol: str,
        period: str = "1y",
        interval: str = "1d",
        force_refresh: bool = False,
        closed_only: bool = False,
    ) -> List[Dict[str, Any]]:
        bars, prov = self.get_bars_with_provenance(
            symbol,
            period=period,
            interval=interval,
            force_refresh=force_refresh,
        )
        if (interval or "").strip().lower() in ("4h", "240m") and bars:
            bars = self._enforce_4h_contract(symbol, bars)
        bars = self._audit_outgoing_bars(symbol, interval or "1d", bars)
        if not closed_only or not bars:
            return bars
        mkt = prov.get("market")
        now_utc = datetime.now(timezone.utc)
        out: List[Dict[str, Any]] = []
        for b in bars:
            if "closed" in b and b["closed"] is not None:
                if bool(b["closed"]):
                    out.append(b)
            elif "is_closed" in b and b["is_closed"] is not None:
                if bool(b["is_closed"]):
                    out.append(b)
            elif _is_bar_closed_for_market(str(b.get("date") or ""), mkt, now_utc):
                out.append({**b, "is_closed": True, "closed": True})
        return out

    def get_bars(
        self,
        symbol: str,
        period: str = "1y",
        interval: str = "1d",
        force_refresh: bool = False,
        closed_only: bool = False,
    ) -> List[Dict[str, Any]]:
        """Unified OHLCV bar accessor (`1d`/`1wk`/`1mo`/`1m`/`5m`/`15m`/`30m`/`1h`/`4h`)."""
        raw_interval_text = (interval or "1d").strip()
        raw_iv = raw_interval_text.lower()
        # "1M" is monthly; lowercasing first would turn it into one-minute data.
        if raw_interval_text not in ("1M", "1MO", "1Mo") and raw_iv in (
            "1m",
            "5m",
            "15m",
            "30m",
            "60m",
            "1h",
            "4h",
            "240m",
        ):
            bars, _ = self.get_trend_bars(
                symbol,
                interval=raw_iv,
                period=period,
                force_refresh=force_refresh,
            )
            if raw_iv in ("4h", "240m"):
                # The cache path can hold a series produced before the contract existed,
                # so the 4h gate must sit on the way out, not only on aggregation.
                bars = self._enforce_4h_contract(symbol, bars)
            bars = self._audit_outgoing_bars(symbol, raw_interval_text, bars)
            if closed_only:
                # Intraday providers sometimes expose an explicit `closed` flag. Keep
                # the latest still-forming bar out of scans, alerts and backtests while
                # preserving provider series that have no close marker.
                bars = [
                    bar
                    for bar in bars
                    if not (
                        ("closed" in bar and bar.get("closed") is False)
                        or ("is_closed" in bar and bar.get("is_closed") is False)
                    )
                ]
            return bars

        bars = self.get_historical_bars(
            symbol,
            period=period,
            interval=interval,
            force_refresh=force_refresh,
            closed_only=closed_only,
        )
        return self._stamp_daily_closed_flags(symbol, interval, bars)

    #: Violations that make a series unusable as *evidence* (as opposed to merely thin).
    _HARD_BAR_VIOLATIONS = frozenset(
        {
            "OHLC_INVALID",
            "DUPLICATE_TIMESTAMP",
            "UNSORTED",
            "NON_POSITIVE_PRICE",
            "NEGATIVE_VOLUME",
            "INTERVAL_MISMATCH",
            "MISSING_FIELD",
            "TIME_UNPARSEABLE",
        }
    )

    def _audit_outgoing_bars(
        self, symbol: str, interval: str, bars: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """W1 §04: chart, scoring and backtest must share one bar contract.

        Hard violations (inverted OHLC, duplicate timestamps, a daily series labelled 4h,
        non-positive prices) are refused here instead of being multiplied by every caller.
        Soft issues (thin history, coverage gaps, inferred daily close) stay as warnings so a
        newly listed symbol still charts — but they are reported, never hidden.
        """
        if not bars:
            return bars
        from data_gateway.bar_contract import audit_bars

        audit = audit_bars(bars, interval=_contract_interval(interval), symbol=symbol)
        hard = [
            issue
            for issue in audit["issues"]
            if issue["severity"] == "error" and issue["code"] in self._HARD_BAR_VIOLATIONS
        ]
        if hard:
            raise ValueError(
                f"{symbol} {interval} 行情不满足契约：" + "; ".join(f"[{i['code']}] {i['detail']}" for i in hard)[:400]
            )
        return bars

    def _enforce_4h_contract(self, symbol: str, bars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Every 4h series leaving the gateway must satisfy the bar contract."""
        from data_gateway.bar_contract import audit_bars
        from data_gateway.bar_validation import UnsupportedAggregationError

        if not bars:
            # Empty is "no data", which callers already report as INTERVAL_UNAVAILABLE.
            return bars
        audit = audit_bars(bars, interval="4h", symbol=symbol)
        if not audit["ok"]:
            codes = [issue["code"] for issue in audit["issues"] if issue["severity"] == "error"]
            raise UnsupportedAggregationError(
                "INVALID_4H_SERIES",
                "4h 序列不满足行情契约（" + ", ".join(codes) + "），按不可用处理，不以日线冒充。",
            )
        return bars

    def _stamp_daily_closed_flags(
        self, symbol: str, interval: str, bars: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        """D2: make `is_closed` explicit on every daily/weekly bar.

        Providers return daily bars without a closure flag, so each consumer had to guess
        (and one of them guessed wrong during the session). Stamping it here means the
        chart, the rating engine and the backtest all read the same boolean.
        """
        raw_iv = _contract_interval(interval)
        if raw_iv not in ("1d", "1wk", "1mo") or not bars:
            return bars
        try:
            market = resolve_symbol_identity(symbol)["market"]
        except Exception:
            market = None
        now_utc = datetime.now(timezone.utc)
        out: List[Dict[str, Any]] = []
        for bar in bars:
            if bar.get("is_closed") is not None or bar.get("closed") is not None:
                out.append(bar)
                continue
            closed = _is_bar_closed_for_market(str(bar.get("date") or ""), market, now_utc)
            out.append({**bar, "is_closed": closed, "closed": closed})
        return out

    def get_trend_bars(
        self,
        symbol: str,
        interval: str = "1d",
        period: Optional[str] = None,
        force_refresh: bool = False,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """Fetch multi-timeframe OHLCV bars (`1mo`, `1wk`, `1d`, `4h`, `60m`, `30m`, `15m`, `5m`, `1m`)."""
        ident = resolve_symbol_identity(symbol)
        meta = resolve_bar_instrument_meta(symbol)
        canonical = ident["canonical"]
        raw_text = (interval or "1d").strip()
        raw_iv = "1mo" if raw_text in ("1M", "1MO", "1Mo") else raw_text.lower()

        if raw_iv in ("1m", "5m", "15m", "30m", "60m", "1h", "4h", "240m"):
            if raw_iv in ("4h", "240m"):
                target_iv = "4h"
                store_iv = "4h"
            elif raw_iv in ("60m", "1h"):
                target_iv = "60m"
                store_iv = "1h"
            else:
                target_iv = raw_iv
                store_iv = raw_iv

            if target_iv == "1m":
                range_str = "5d"
            elif target_iv in ("5m", "15m", "30m"):
                req_r = (period or "1mo").strip().lower()
                range_str = req_r if req_r in ("5d", "1mo") else "1mo"
            else:
                req_r = (period or "3mo").strip().lower()
                range_str = req_r if req_r in ("5d", "1mo", "3mo", "6mo") else "3mo"

            ns = f"trend_{target_iv}"
            cache_key = build_composite_market_cache_key(
                ns,
                canonical_symbol=canonical,
                market=meta["market_code"],
                instrument_id=meta["instrument_id"],
                interval=target_iv,
                source_id="auto",
                adjustment="raw",
                currency=ident["currency"],
                range_or_version=range_str,
            )
            if not force_refresh:
                cached = self.cache.get(cache_key)
                if isinstance(cached, dict) and isinstance(cached.get("bars"), list):
                    cache_bars, cache_validation, cache_status = _strict_gateway_bars(
                        list(cached["bars"]),
                        interval=target_iv,
                        ident=ident,
                        require_closed=True,
                    )
                    if cache_bars:
                        prov = dict(cached.get("provenance") or {})
                        prov["cache_hit"] = True
                        prov["bar_validation"] = cache_validation
                        return cache_bars, _attach_provenance_contract(
                            prov,
                            bars=cache_bars,
                            market=ident["market"],
                            currency=ident["currency"],
                            status=cache_status,
                        )

            tried: List[str] = []
            intraday_candidates: List[Tuple[str, Any]] = []

            def _from_60m_if_needed(result: BarFetchResult) -> BarFetchResult:
                if target_iv != "4h":
                    return result
                aggregation = aggregate_60m_bars_to_4h_result(
                    result.bars,
                    ident["timezone"],
                    market=ident["market"],
                    require_closed=True,
                )
                from data_gateway.bar_validation import (
                    UnsupportedAggregationError,
                    four_hour_unavailable_reason,
                    has_usable_4h_history,
                )

                if not has_usable_4h_history(aggregation):
                    raise UnsupportedAggregationError(
                        aggregation.error_code or "INSUFFICIENT_4H_HISTORY",
                        four_hour_unavailable_reason(aggregation),
                        aggregation,
                    )
                from data_gateway.bar_contract import audit_bars as _audit_contract

                _contract = _audit_contract(aggregation.bars, interval="4h", symbol=canonical)
                if not _contract["ok"]:
                    _bad = [i["code"] for i in _contract["issues"] if i["severity"] == "error"]
                    from data_gateway.bar_validation import UnsupportedAggregationError

                    raise UnsupportedAggregationError(
                        "INVALID_4H_SERIES",
                        f"聚合出的 4h 序列不满足行情契约（{', '.join(_bad)}），按不可用处理，不以日线冒充："
                        + "; ".join(i["detail"] for i in _contract["issues"] if i["severity"] == "error")[:300],
                        aggregation,
                    )
                return BarFetchResult(
                    bars=aggregation.bars,
                    source=result.source,
                    adjustment_mode=result.adjustment_mode,
                    meta={
                        **(result.meta or {}),
                        "aggregation": aggregation.metadata(),
                        "aggregated_from": "60m",
                    },
                )

            def _crypto_interval() -> str:
                return "60m" if target_iv == "4h" else target_iv

            provider_interval = "60m" if target_iv == "4h" else target_iv
            try:
                from data_gateway.commercial_providers import (
                    fetch_twelvedata_bars,
                    supports_twelvedata,
                )

                if supports_twelvedata(ident):
                    intraday_candidates.append(
                        (
                            "twelvedata",
                            lambda: fetch_twelvedata_bars(
                                ident,
                                period=range_str,
                                interval=target_iv,
                            ),
                        )
                    )
            except Exception:
                pass
            if ident["market"] == "crypto":
                intraday_candidates.extend(
                    [
                        (
                            "okx_public",
                            lambda: _from_60m_if_needed(
                                self._fetch_okx_public_bars(
                                    ident,
                                    interval=_crypto_interval(),
                                    limit=300,
                                )
                            ),
                        ),
                        (
                            "binance_public",
                            lambda: _from_60m_if_needed(
                                self._fetch_binance_public_bars(
                                    ident,
                                    interval=_crypto_interval(),
                                    limit=500,
                                )
                            ),
                        ),
                    ]
                )
            if self._is_toolkits_v2_profile():
                if ident["market"] == "a_share":
                    intraday_candidates.append(
                        (
                            "tencent_cn_toolkit",
                            lambda: _from_60m_if_needed(
                                fetch_cn_tencent_kline(
                                    ident,
                                    interval=provider_interval,
                                    count=320,
                                    adjust="",
                                )
                            ),
                        )
                    )
                elif ident["market"] == "hk_equity":
                    intraday_candidates.append(
                        (
                            "tencent_hk_toolkit",
                            lambda: _from_60m_if_needed(
                                fetch_tencent_hk_bars(
                                    ident,
                                    interval=provider_interval,
                                    count=320,
                                )
                            ),
                        )
                    )
            if ident.get("yahoo") and (not self._is_toolkits_v2_profile() or self._allow_tier_d_providers()):
                intraday_candidates.extend(
                    [
                        (
                            "yahoo_v8",
                            lambda: _from_60m_if_needed(
                                self._fetch_yahoo_v8_intraday_bars(
                                    ident,
                                    range_str=range_str,
                                    interval=provider_interval,
                                )
                            ),
                        ),
                        (
                            "yfinance",
                            lambda: _from_60m_if_needed(
                                self._fetch_yfinance_intraday_bars(
                                    ident,
                                    period=range_str,
                                    interval=provider_interval,
                                )
                            ),
                        ),
                    ]
                )
            if supports_polygon(ident):
                days_map = {"5d": 7, "1mo": 31, "3mo": 92, "6mo": 184}
                intraday_candidates.append(
                    (
                        "polygon",
                        lambda: _from_60m_if_needed(
                            self._fetch_polygon_bars(
                                ident,
                                days_back=days_map.get(range_str, 31),
                                interval="60m" if target_iv == "4h" else target_iv,
                                adjusted=True,
                            )
                        ),
                    )
                )

            # Native 60m feeds are the only source that can prove a complete equity
            # session: Yahoo's hourly grid leaves the 13:00 A-share / lunch HK slots
            # empty, so a 4h bucket built from it is refused as UNSUPPORTED.  Keep the
            # Tencent 60m feed as an always-on fallback (free public S2 source) so
            # A-share / HK 1h+4h do not silently disappear outside toolkits_v2.
            _candidate_names = {name for name, _fn in intraday_candidates}
            if ident["market"] == "a_share" and "tencent_cn_toolkit" not in _candidate_names:
                intraday_candidates.append(
                    (
                        "tencent_cn_toolkit",
                        lambda: _from_60m_if_needed(
                            fetch_cn_tencent_kline(
                                ident,
                                interval=provider_interval,
                                count=320,
                                adjust="",
                            )
                        ),
                    )
                )
            elif ident["market"] == "hk_equity" and "tencent_hk_toolkit" not in _candidate_names:
                intraday_candidates.append(
                    (
                        "tencent_hk_toolkit",
                        lambda: _from_60m_if_needed(
                            fetch_tencent_hk_bars(
                                ident,
                                interval=provider_interval,
                                count=320,
                            )
                        ),
                    )
                )

            for prov_name, fn in intraday_candidates:
                tried.append(prov_name)
                t0 = time.perf_counter()
                try:
                    res = fn()
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    if res.bars:
                        strict_bars, validation_meta, validation_status = _strict_gateway_bars(
                            res.bars,
                            interval=target_iv,
                            ident=ident,
                            require_closed=True,
                        )
                        if not strict_bars:
                            raise BarSeriesValidationError(
                                validate_bar_series(
                                    res.bars,
                                    interval=target_iv,
                                    market=ident["market"],
                                    timezone_name=ident["timezone"],
                                    require_closed=True,
                                )
                            )
                        res.bars = strict_bars
                        res.meta = {
                            **(res.meta or {}),
                            "bar_validation": validation_meta,
                        }
                        self._record_health(prov_name, elapsed_ms, True)
                        fetched_iso = datetime.now(timezone.utc).isoformat()
                        qual = (
                            QualityStatus.REALTIME
                            if prov_name in ("okx_public", "binance_public")
                            else QualityStatus.DELAYED
                        )
                        try:
                            from storage.local_market_store import local_market_store

                            local_market_store.commit_snapshot(
                                symbol=canonical,
                                raw_bars=res.bars,
                                interval=store_iv,
                                source_id=res.source,
                                adjustment="raw",
                                fetched_at_utc=fetched_iso,
                                quality=qual,
                                mode="merge",
                            )
                        except Exception as store_exc:
                            logger.debug("Intraday Parquet commit skipped for %s: %s", canonical, store_exc)

                        prov = {
                            "source": res.source,
                            "quality_status": qual,
                            "fetched_at": fetched_iso,
                            "fallback_chain_tried": tried,
                            "cache_hit": False,
                            "canonical_symbol": canonical,
                            "market": ident["market"],
                            "timezone": ident["timezone"],
                            "currency": ident["currency"],
                            "interval": target_iv,
                            "bar_validation": validation_meta,
                        }
                        if res.meta.get("aggregation"):
                            prov["aggregation"] = res.meta["aggregation"]
                        prov = _attach_provenance_contract(
                            prov,
                            bars=res.bars,
                            market=ident["market"],
                            currency=ident["currency"],
                            status=validation_status,
                        )
                        self.cache.set(cache_key, {"bars": res.bars, "provenance": prov}, ttl_seconds=180)
                        return res.bars, prov
                except Exception as exc:
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    self._record_health(prov_name, elapsed_ms, False, str(exc))
                    logger.warning("%s bar fetch failed via %s for %s: %s", target_iv, prov_name, canonical, exc)

            # Offline fallback to persisted LocalMarketStore intraday snapshot
            try:
                from storage.local_market_store import local_market_store

                snap_intra = local_market_store.query_snapshot(
                    canonical,
                    interval=store_iv,
                    adjustment=None,
                    include_user_imported=False,
                )
                if snap_intra and snap_intra.get("bars"):
                    restored: List[Dict[str, Any]] = []
                    for b in snap_intra["bars"]:
                        ts_iso = str(b.get("bar_start_utc") or "").replace("Z", "+00:00")
                        try:
                            ts_int = int(datetime.fromisoformat(ts_iso).timestamp())
                        except Exception:
                            ts_int = 0
                        lbl = str(b.get("date") or b.get("session_date") or "")
                        c_flag = bool(b.get("closed", True))
                        restored.append(
                            {
                                "time": ts_int or lbl,
                                "label": lbl,
                                "date": lbl,
                                "open": float(b["open"]),
                                "high": float(b["high"]),
                                "low": float(b["low"]),
                                "close": float(b["close"]),
                                "volume": float(b["volume"]),
                                "closed": c_flag,
                                "is_closed": c_flag,
                            }
                        )
                    restored, cache_validation, cache_status = _strict_gateway_bars(
                        restored,
                        interval=target_iv,
                        ident=ident,
                        require_closed=True,
                    )
                    if not restored:
                        raise ValueError("Persisted intraday snapshot failed strict validation")
                    tried = _merge_unique(tried, ["local_parquet_store"])
                    prov = {
                        "source": snap_intra.get("source_id") or "local_parquet_store",
                        "quality_status": QualityStatus.STALE,
                        "fetched_at": snap_intra.get("fetched_at_utc") or datetime.now(timezone.utc).isoformat(),
                        "fallback_chain_tried": tried,
                        "cache_hit": True,
                        "canonical_symbol": canonical,
                        "market": ident["market"],
                        "timezone": ident["timezone"],
                        "currency": ident["currency"],
                        "interval": target_iv,
                        "bar_validation": cache_validation,
                    }
                    return restored, _attach_provenance_contract(
                        prov,
                        bars=restored,
                        market=ident["market"],
                        currency=ident["currency"],
                        status=cache_status,
                    )
            except Exception:
                pass

            label_zh = "4 小时" if target_iv == "4h" else "60 分钟"
            reason = (
                f"A 股免费源暂不提供稳定的 {label_zh}复权数据"
                if ident["market"] == "a_share"
                else f"当前上游 {label_zh} K 线暂不可用"
            )
            unavailable_status = "UNSUPPORTED" if target_iv == "4h" else "UNAVAILABLE"
            unavailable_error = (
                "UNSUPPORTED_4H_AGGREGATION" if target_iv == "4h" else "UPSTREAM_DATA_UNAVAILABLE"
            )
            prov = {
                "source": "none",
                "quality_status": QualityStatus.UNAVAILABLE,
                "fetched_at": datetime.now(timezone.utc).isoformat(),
                "fallback_chain_tried": tried,
                "cache_hit": False,
                "canonical_symbol": canonical,
                "market": ident["market"],
                "timezone": ident["timezone"],
                "currency": ident["currency"],
                "interval": target_iv,
                "unavailable_reason": reason,
                "error_code": unavailable_error,
            }
            return [], _attach_provenance_contract(
                prov,
                bars=[],
                market=ident["market"],
                currency=ident["currency"],
                status=unavailable_status,
            )

        norm_iv = _normalize_interval(interval)
        default_period = "5y" if norm_iv == "1mo" else ("3y" if norm_iv == "1wk" else "1y")
        use_period = period or default_period
        raw_bars, prov = self.get_bars_with_provenance(
            canonical,
            period=use_period,
            interval=norm_iv,
            force_refresh=force_refresh,
        )
        normalized = [
            {
                "time": b["date"],
                "label": b["date"],
                "date": b["date"],
                "open": b["open"],
                "high": b["high"],
                "low": b["low"],
                "close": b["close"],
                "volume": b.get("volume", 0.0),
            }
            for b in raw_bars
        ]
        prov_out = dict(prov)
        prov_out["interval"] = norm_iv
        return normalized, _attach_provenance_contract(
            prov_out,
            bars=normalized,
            market=ident["market"],
            currency=ident["currency"],
        )

    @staticmethod
    def _enrich_snapshot_contract(
        snap: Optional[Dict[str, Any]],
        canonical: str,
        interval: str,
    ) -> Optional[Dict[str, Any]]:
        """Attach admission + calendar freshness to a snapshot response (S2-C).

        Never mutates data: it only reports whether the series is stale or quarantined and
        whether it may feed formal signals. The HTTP layer decides how to surface it.
        """
        if not snap:
            return snap
        from data_gateway.closed_bars import freshness_for_bars
        from data_gateway.series_admission import evaluate_series_admission

        bars = list(snap.get("bars") or [])
        if not snap.get("admission"):
            snap["admission"] = evaluate_series_admission(
                bars,
                symbol=canonical,
                interval=snap.get("interval") or interval,
                source_id=snap.get("source_id"),
                adjustment=snap.get("adjustment"),
                fetched_at=snap.get("fetched_at_utc"),
            ).to_dict()
        # S3-E B1: admission drops exactly one forming tail bar (WARN). Keep the marker and
        # never expose that bar as closed history; the rest of the series stays readable.
        if (
            snap["admission"].get("partial_last_bar_dropped")
            and not snap.get("partial_last_bar_trimmed")
            and len(bars) > 1
        ):
            dropped = bars[-1]
            bars = bars[:-1]
            snap["bars"] = bars
            snap["partial_last_bar_dropped"] = True
            snap["partial_last_bar_trimmed"] = True
            snap["partial_last_bar_trimmed_bar"] = {
                "date": dropped.get("date"),
                "bar_end_utc": dropped.get("bar_end_utc"),
            }
            snap["partial_last_bar_note_zh"] = (
                "最后一根 bar 的 bar_end 晚于抓取时间（未完成），已丢弃该单根并保留其余已收盘序列。"
            )
        # Keep API metadata in lockstep with the trimmed bars, and make repeated
        # enrichment idempotent (never delete a second historical bar).
        if snap.get("partial_last_bar_trimmed"):
            last = bars[-1] if bars else {}
            last_end = last.get("bar_end_utc") or last.get("available_at_utc") or last.get("date")
            snap["row_count"] = len(bars)
            snap["bar_count"] = len(bars)
            snap["bar_end_utc"] = last_end
            snap["data_as_of"] = last.get("available_at_utc") or last_end
            snap["data_as_of_utc"] = snap["data_as_of"]
        freshness = freshness_for_bars(bars, symbol=canonical, interval=snap.get("interval") or interval)
        snap.setdefault("available", True)
        snap["freshness"] = freshness
        snap["is_stale"] = bool(freshness.get("is_stale"))
        snap["expected_latest"] = freshness.get("expected_latest")
        snap["actual_latest"] = freshness.get("actual_latest")
        if str(freshness.get("interval") or "") == "1d":
            snap["lag_sessions"] = freshness.get("missed_bars")
        if str(snap["admission"].get("status")) == "QUARANTINED":
            snap["quality"] = "UNAVAILABLE"
            snap["allow_formal_signals"] = False
        elif not snap["admission"].get("allow_formal_signals", True):
            snap["allow_formal_signals"] = False
        return snap

    def get_or_fetch_market_snapshot(
        self,
        symbol: str,
        *,
        interval: str = "1d",
        adjustment: str = "raw",
        period: Optional[str] = None,
        start: Optional[str] = None,
        end: Optional[str] = None,
        source_id: Optional[str] = None,
        quote_currency: Optional[str] = None,
        dataset_version: Optional[str] = None,
        snapshot_id: Optional[str] = None,
        refresh: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """Snapshot-first local analytical market history reader with atomic Parquet write-through (D03 / E03 / A07)."""
        from storage.local_market_store import (
            BarIdentityMismatchError,
            local_market_store,
            normalize_adjustment_mode,
            normalize_snapshot_interval,
            validate_iso_date_or_timestamp,
        )

        ident = resolve_symbol_identity(symbol)
        meta = resolve_bar_instrument_meta(symbol)
        canonical = ident["canonical"]
        norm_iv = normalize_snapshot_interval(interval)
        norm_adj = normalize_adjustment_mode(adjustment)
        validate_iso_date_or_timestamp(start, param_name="start")
        validate_iso_date_or_timestamp(end, param_name="end")

        if quote_currency and quote_currency.strip():
            req_ccy = quote_currency.strip().upper()
            if req_ccy != meta["quote_currency"].upper():
                raise BarIdentityMismatchError(
                    f"BAR_IDENTITY_MISMATCH: quote_currency={req_ccy!r} conflicts with {canonical} ({meta['quote_currency']!r})"
                )

        # Frozen version / explicit USER_IMPORTED lookup never triggers live provider overwrite
        if source_id == "USER_IMPORTED" or dataset_version or snapshot_id:
            return self._enrich_snapshot_contract(
                local_market_store.query_snapshot(
                    canonical,
                    interval=norm_iv,
                    adjustment=norm_adj,
                    source_id=source_id,
                    dataset_version=dataset_version,
                    snapshot_id=snapshot_id,
                    quote_currency=quote_currency,
                    start=start,
                    end=end,
                    include_user_imported=True,
                ),
                canonical,
                norm_iv,
            )

        if not refresh:
            warm = local_market_store.query_snapshot(
                canonical,
                interval=norm_iv,
                adjustment=norm_adj,
                source_id=source_id,
                quote_currency=quote_currency,
                start=start,
                end=end,
                include_user_imported=False,
            )
            if warm is not None and warm.get("available") is not False:
                warm["cache_hit"] = True
                return self._enrich_snapshot_contract(warm, canonical, norm_iv)

        # Cold or refresh=True -> fetch from live providers
        fetched_bars: List[Dict[str, Any]] = []
        eff_source = source_id or "yahoo_v8"
        eff_quality = QualityStatus.EOD

        if norm_iv in ("1h", "4h"):
            target_iv = "4h" if norm_iv == "4h" else "60m"
            provider_iv = "60m" if target_iv == "4h" else target_iv
            use_range = (period or "3mo").strip().lower()
            if use_range not in ("5d", "1mo", "3mo", "6mo"):
                use_range = "3mo"
            intraday_chain: List[Tuple[str, Any]] = []
            if ident["market"] == "crypto":
                intraday_chain.extend(
                    [
                        ("okx_public", lambda: self._fetch_okx_public_bars(ident, interval=provider_iv, limit=300)),
                        ("binance_public", lambda: self._fetch_binance_public_bars(ident, interval=provider_iv, limit=500)),
                    ]
                )
            if ident.get("yahoo"):
                intraday_chain.extend(
                    [
                        ("yahoo_v8", lambda: self._fetch_yahoo_v8_intraday_bars(ident, range_str=use_range, interval=provider_iv)),
                        ("yfinance", lambda: self._fetch_yfinance_intraday_bars(ident, period=use_range, interval=provider_iv)),
                    ]
                )
            for pname, fn in intraday_chain:
                if source_id and pname != source_id:
                    continue
                t0 = time.perf_counter()
                try:
                    res = fn()
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    if res and res.bars:
                        if target_iv == "4h":
                            aggregation = aggregate_60m_bars_to_4h_result(
                                res.bars,
                                ident["timezone"],
                                market=ident["market"],
                                require_closed=True,
                            )
                            from data_gateway.bar_validation import (
                                UnsupportedAggregationError,
                                four_hour_unavailable_reason,
                                has_usable_4h_history,
                            )

                            if not has_usable_4h_history(aggregation):
                                raise UnsupportedAggregationError(
                                    aggregation.error_code or "INSUFFICIENT_4H_HISTORY",
                                    four_hour_unavailable_reason(aggregation),
                                    aggregation,
                                )
                            from data_gateway.bar_contract import audit_bars as _audit_contract2

                            _contract2 = _audit_contract2(aggregation.bars, interval="4h", symbol=canonical)
                            if not _contract2["ok"]:
                                _bad2 = [i["code"] for i in _contract2["issues"] if i["severity"] == "error"]
                                raise UnsupportedAggregationError(
                                    "INVALID_4H_SERIES",
                                    "聚合出的 4h 序列不满足行情契约（"
                                    + ", ".join(_bad2)
                                    + "），按不可用处理，不以日线冒充。",
                                    aggregation,
                                )
                            fetched_bars = list(aggregation.bars)
                        else:
                            strict_validation = validate_bar_series(
                                res.bars,
                                interval="60m",
                                market=ident["market"],
                                timezone_name=ident["timezone"],
                                require_closed=True,
                            )
                            if not strict_validation.valid_bars:
                                raise BarSeriesValidationError(strict_validation)
                            fetched_bars = strict_validation.valid_bars
                            res.meta = {
                                **(res.meta or {}),
                                "bar_validation": strict_validation.metadata(),
                            }
                        self._record_health(pname, elapsed_ms, True)
                        eff_source = res.source
                        eff_quality = (
                            QualityStatus.REALTIME
                            if pname in ("okx_public", "binance_public")
                            else QualityStatus.DELAYED
                        )
                        break
                except Exception as exc:
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    self._record_health(pname, elapsed_ms, False, str(exc))
        else:
            default_p = "5y"
            norm_p = _normalize_period(period or default_p)
            spec = PERIOD_SPECS[norm_p]
            prefer_raw = norm_adj in ("raw", "unadjusted")
            bar_res, _ = self._fetch_live_bars_chain(
                ident,
                yahoo_range=spec["yahoo_range"],
                tencent_count=spec["tencent_count"],
                force_refresh=True,
                prefer_raw=prefer_raw,
            )
            if bar_res is not None and bar_res.bars:
                from data_gateway.split_guard import detect_and_heal_bars

                guarded, _ = detect_and_heal_bars(
                    canonical,
                    ident["market"],
                    bar_res.bars,
                    yahoo_symbol=ident["yahoo"],
                    allow_network_lookup=True,
                )
                today_local = datetime.now(timezone.utc).astimezone(ZoneInfo(ident["timezone"])).date()
                sliced = (
                    _slice_bars_to_period(guarded, norm_p, today_local, allow_stale_anchor=True)
                    if period
                    else list(guarded)
                )
                fetched_bars = _resample_bars(sliced, norm_iv)
                eff_source = bar_res.source
                eff_quality = assess_bar_series_quality(sliced, ident["timezone"], from_db_cache=False)

        if fetched_bars:
            fetched_now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
            commit_meta = local_market_store.commit_snapshot(
                symbol=canonical,
                raw_bars=fetched_bars,
                interval=norm_iv,
                source_id=eff_source,
                adjustment=norm_adj,
                fetched_at_utc=fetched_now,
                quality=eff_quality,
                mode="merge",
            )
            fresh_snap = local_market_store.query_snapshot(
                canonical,
                interval=norm_iv,
                adjustment=norm_adj,
                source_id=commit_meta["source_id"],
                dataset_version=commit_meta["dataset_version"],
                start=start,
                end=end,
                include_user_imported=False,
            )
            if fresh_snap is not None:
                fresh_snap["cache_hit"] = False
                return self._enrich_snapshot_contract(fresh_snap, canonical, norm_iv)

        # Upstream failed during refresh or offline -> preserve prior snapshot & original fetched_at_utc!
        fallback = self._enrich_snapshot_contract(
            local_market_store.query_snapshot(
                canonical,
                interval=norm_iv,
                adjustment=norm_adj,
                source_id=source_id,
                quote_currency=quote_currency,
                start=start,
                end=end,
                include_user_imported=False,
            ),
            canonical,
            norm_iv,
        )
        if fallback is not None:
            fallback["cache_hit"] = True
            fallback["quality"] = QualityStatus.STALE
            return fallback

        return None

    # ------------------------------------------------------------------
    # Real Financial Fundamentals Snapshot (F7 + MD-6 + v4.5 B02 PIT)
    # ------------------------------------------------------------------
    def get_fundamentals(
        self,
        symbol: str,
        force_refresh: bool = False,
        as_of_utc: Optional[str] = None,
    ) -> Dict[str, Any]:
        from data_gateway.pit_fundamentals import (
            apply_fundamentals_pit_guard,
            attach_pit_metadata,
        )

        ident = resolve_symbol_identity(symbol)
        canonical = ident["canonical"]
        cache_key = f"fundamentals:{canonical}"

        if not force_refresh:
            cached = self.cache.get(cache_key)
            if isinstance(cached, dict):
                out = dict(cached)
                out["symbol"] = ident["input"]
                prov = dict(out.get("provenance") or {})
                prov["cache_hit"] = True
                out["provenance"] = prov
                return apply_fundamentals_pit_guard(out, as_of_utc=as_of_utc)
            if as_of_utc is not None:
                db_pit_snap = self._get_fundamentals_from_db(ident, ["local_db_pit"])
                if db_pit_snap is not None:
                    return apply_fundamentals_pit_guard(db_pit_snap, as_of_utc=as_of_utc)

        if ident["market"] == "crypto":
            # Crypto spot assets have no corporate 10-K/PE/PB/ROE/earnings statements.
            # Return explicit NOT_APPLICABLE_CRYPTO metadata while preserving market_cap/beta if available.
            crypto_mcap: Optional[float] = None
            crypto_beta: Optional[float] = None
            crypto_name = canonical
            try:
                q_crypto = self.get_quote(canonical)
                crypto_mcap = safe_float(q_crypto.get("market_cap"))
                crypto_name = safe_str(q_crypto.get("name")) or canonical
            except Exception:
                pass
            not_applicable = [
                k for k in FUNDAMENTAL_22_FIELDS if k not in ("market_cap", "beta")
            ]
            crypto_payload: Dict[str, Any] = attach_pit_metadata(
                {
                    "symbol": ident["input"],
                    "canonical_symbol": canonical,
                    "name": crypto_name,
                    "market": "crypto",
                    "asset_class": "crypto",
                    "market_timezone": ident["timezone"],
                    "currency": ident["currency"],
                    "financial_currency": ident["currency"],
                    **{k: None for k in FUNDAMENTAL_22_FIELDS},
                    "market_cap": crypto_mcap,
                    "beta": crypto_beta,
                    "not_applicable_fields": not_applicable,
                    "provenance": {
                        "source": "crypto_spot_profile",
                        "quality_status": QualityStatus.EOD if crypto_mcap is not None else QualityStatus.DELAYED,
                        "note": "加密现货资产无公司财报估值指标（PE/PB/ROE/股息/财报日均标为 N/A）",
                        "fetched_at": datetime.now(timezone.utc).isoformat(),
                        "fallback_chain_tried": ["crypto_spot_profile"],
                        "cache_hit": False,
                    },
                }
            )
            self.cache.set(cache_key, crypto_payload, ttl_seconds=TTL_FUNDAMENTALS)
            return apply_fundamentals_pit_guard(dict(crypto_payload), as_of_utc=as_of_utc)

        tried: List[str] = []
        info: Dict[str, Any] = {}
        yf_succeeded = False

        # Tier 2a: yfinance .info
        tried.append("yfinance")
        t0 = time.perf_counter()
        try:
            raw_info = self._fetch_yfinance_info(ident)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            if isinstance(raw_info, dict) and raw_info:
                info = raw_info
                yf_succeeded = True
                self._record_health("yfinance", elapsed_ms, True)
            else:
                raise RuntimeError(f"yfinance returned empty info for {canonical}")
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self._record_health("yfinance", elapsed_ms, False, str(exc))
            logger.warning("yfinance fundamentals failed for %s: %s", canonical, exc)

        # Extract raw yfinance values with strict safe_float / safe_str (no sentinel defaults!)
        yf_pe = safe_float(info.get("trailingPE"))
        yf_pb = safe_float(info.get("priceToBook"))
        yf_mcap = safe_float(info.get("marketCap"))
        rev_growth = safe_float(info.get("revenueGrowth"))
        earn_growth = safe_float(info.get("earningsGrowth"))
        fcf = safe_float(info.get("freeCashflow"))
        tot_rev = safe_float(info.get("totalRevenue"))

        yf_raw_fields: Dict[str, Any] = {
            "sector": safe_str(info.get("sector")),
            "industry": safe_str(info.get("industry")),
            "market_cap": yf_mcap,
            "pe_ttm": yf_pe,
            "forward_pe": safe_float(info.get("forwardPE")),
            "pb": yf_pb,
            "ps_ttm": safe_float(info.get("priceToSalesTrailing12Months")),
            "ev_ebitda": safe_float(info.get("enterpriseToEbitda")),
            "peg_ratio": safe_float(info.get("pegRatio"))
            if safe_float(info.get("pegRatio")) is not None
            else safe_float(info.get("trailingPegRatio")),
            "roe": safe_float(info.get("returnOnEquity")),
            "gross_margin": safe_float(info.get("grossMargins")),
            "operating_margin": safe_float(info.get("operatingMargins")),
            "revenue_growth_yoy": rev_growth,
            "earnings_growth_yoy": earn_growth,
            "debt_to_equity": safe_float(info.get("debtToEquity")),
            "current_ratio": safe_float(info.get("currentRatio")),
            "free_cash_flow": fcf,
            "total_revenue": tot_rev,
            "dividend_yield": normalize_yf_dividend_yield(info),
            "beta": safe_float(info.get("beta")),
        }

        # Tier 2b: Tencent valuation supplement whenever pe_ttm / pb / market_cap is missing (MD-6a)
        tc_fields: Dict[str, Any] = {}
        if ident.get("tencent") and (yf_pe is None or yf_pb is None or yf_mcap is None):
            tried.append("tencent_rt")
            t1 = time.perf_counter()
            try:
                tc_raw = self._fetch_tencent_valuation(ident)
                elapsed_ms = (time.perf_counter() - t1) * 1000.0
                if isinstance(tc_raw, dict):
                    tc_fields = tc_raw
                    self.resilience.record_success("tencent_rt")
                    self._record_health("tencent_rt", elapsed_ms, True, was_fallback=True)
                else:
                    raise RuntimeError(f"Tencent valuation empty for {canonical}")
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t1) * 1000.0
                self.resilience.record_failure("tencent_rt", str(exc))
                self._record_health(
                    "tencent_rt", elapsed_ms, False, str(exc), was_fallback=True
                )
                logger.warning("Tencent valuation failed for %s: %s", canonical, exc)

        # Tier 2c: SEC EDGAR XBRL audited GAAP fallback/supplement for US equities (OpenBB institutional)
        sec_fields: Dict[str, Any] = {}
        needs_sec_gaap = any(
            yf_raw_fields[k] is None
            for k in ("total_revenue", "gross_margin", "operating_margin", "roe", "free_cash_flow")
        )
        if supports_sec_edgar(ident) and needs_sec_gaap and not self.resilience.is_in_cooldown("sec_edgar"):
            tried.append("sec_edgar")
            t2 = time.perf_counter()
            try:
                with self.resilience.acquire_slot("sec_edgar"):
                    sec_raw = self._fetch_sec_edgar_fundamentals(ident)
                elapsed_ms = (time.perf_counter() - t2) * 1000.0
                if isinstance(sec_raw, dict) and any(
                    v is not None for k, v in sec_raw.items() if k != "name"
                ):
                    sec_fields = sec_raw
                    self.resilience.record_success("sec_edgar")
                    self._record_health("sec_edgar", elapsed_ms, True, was_fallback=True)
                else:
                    raise RuntimeError(f"SEC EDGAR returned no GAAP fields for {canonical}")
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t2) * 1000.0
                self.resilience.record_failure("sec_edgar", str(exc))
                self._record_health("sec_edgar", elapsed_ms, False, str(exc), was_fallback=True)
                logger.debug("SEC EDGAR fundamentals skipped/failed for %s: %s", canonical, exc)

        # Tier 2d: Nasdaq Official Summary supplement for US sector / valuation gaps
        ndq_fields: Dict[str, Any] = {}
        pe_so_far = yf_pe if yf_pe is not None else safe_float(tc_fields.get("pe_ttm"))
        mcap_so_far = yf_mcap if yf_mcap is not None else safe_float(tc_fields.get("market_cap"))
        needs_nasdaq_profile = (
            yf_raw_fields["sector"] is None
            or yf_raw_fields["industry"] is None
            or pe_so_far is None
            or mcap_so_far is None
        )
        if supports_nasdaq(ident) and needs_nasdaq_profile and not self.resilience.is_in_cooldown("nasdaq_api"):
            tried.append("nasdaq_api")
            t3 = time.perf_counter()
            try:
                with self.resilience.acquire_slot("nasdaq_api"):
                    ndq_raw = self._fetch_nasdaq_fundamentals(ident)
                elapsed_ms = (time.perf_counter() - t3) * 1000.0
                if isinstance(ndq_raw, dict) and any(v is not None for v in ndq_raw.values()):
                    ndq_fields = ndq_raw
                    self.resilience.record_success("nasdaq_api")
                    self._record_health("nasdaq_api", elapsed_ms, True, was_fallback=True)
                else:
                    raise RuntimeError(f"Nasdaq summary empty for {canonical}")
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t3) * 1000.0
                self.resilience.record_failure("nasdaq_api", str(exc))
                self._record_health("nasdaq_api", elapsed_ms, False, str(exc), was_fallback=True)
                logger.debug("Nasdaq fundamentals skipped/failed for %s: %s", canonical, exc)

        # Merge using explicit `is not None` so real 0.0 values are NEVER overwritten (MD-6b)
        def _pick_float(*vals: Any) -> Optional[float]:
            for v in vals:
                f = safe_float(v)
                if f is not None:
                    return f
            return None

        pe_ttm = _pick_float(yf_pe, tc_fields.get("pe_ttm"), ndq_fields.get("pe_ttm"))
        pb = _pick_float(yf_pb, tc_fields.get("pb"))
        market_cap = _pick_float(yf_mcap, tc_fields.get("market_cap"), ndq_fields.get("market_cap"))
        forward_pe = _pick_float(yf_raw_fields["forward_pe"], ndq_fields.get("forward_pe"))
        dividend_yield = _pick_float(yf_raw_fields["dividend_yield"], ndq_fields.get("dividend_yield"))

        roe = _pick_float(yf_raw_fields["roe"], sec_fields.get("roe"))
        gross_margin = _pick_float(yf_raw_fields["gross_margin"], sec_fields.get("gross_margin"))
        # Tier 2e: Optional commercial fundamentals (FMP / Alpha Vantage — skipped cleanly when keys unset)
        fmp_fields: Dict[str, Any] = {}
        if supports_fmp(ident) and not self.resilience.is_in_cooldown("fmp"):
            tried.append("fmp")
            t4 = time.perf_counter()
            try:
                with self.resilience.acquire_slot("fmp"):
                    fmp_raw = self._fetch_fmp_fundamentals(ident)
                elapsed_ms = (time.perf_counter() - t4) * 1000.0
                if isinstance(fmp_raw, dict) and any(v is not None for v in fmp_raw.values()):
                    fmp_fields = fmp_raw
                    self.resilience.record_success("fmp")
                    self._record_health("fmp", elapsed_ms, True, was_fallback=True)
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t4) * 1000.0
                self.resilience.record_failure("fmp", str(exc))
                self._record_health("fmp", elapsed_ms, False, str(exc), was_fallback=True)

        av_fields: Dict[str, Any] = {}
        if supports_alpha_vantage(ident) and (pe_so_far is None or yf_raw_fields["roe"] is None) and not self.resilience.is_in_cooldown("alpha_vantage"):
            tried.append("alpha_vantage")
            t5 = time.perf_counter()
            try:
                with self.resilience.acquire_slot("alpha_vantage"):
                    av_raw = self._fetch_alpha_vantage_fundamentals(ident)
                elapsed_ms = (time.perf_counter() - t5) * 1000.0
                if isinstance(av_raw, dict) and any(v is not None for k, v in av_raw.items() if k != "name"):
                    av_fields = av_raw
                    self.resilience.record_success("alpha_vantage")
                    self._record_health("alpha_vantage", elapsed_ms, True, was_fallback=True)
            except Exception as exc:
                elapsed_ms = (time.perf_counter() - t5) * 1000.0
                self.resilience.record_failure("alpha_vantage", str(exc))
                self._record_health("alpha_vantage", elapsed_ms, False, str(exc), was_fallback=True)

        # Tier 2f: Toolkits V2 fundamentals supplements (Eastmoney US/HK GMAININDICATOR + Sina CN)
        tk_fields: Dict[str, Any] = {}
        if self._is_toolkits_v2_profile():
            if ident["market"] in ("us_equity", "hk_equity") and not self.resilience.is_in_cooldown("eastmoney_gmain"):
                tried.append("eastmoney_gmain")
                t6 = time.perf_counter()
                try:
                    with self.resilience.acquire_slot("eastmoney_gmain"):
                        em_raw = fetch_eastmoney_us_hk_fundamentals(ident)
                    elapsed_ms = (time.perf_counter() - t6) * 1000.0
                    if isinstance(em_raw, dict) and any(v is not None for k, v in em_raw.items() if k != "name"):
                        tk_fields = em_raw
                        self.resilience.record_success("eastmoney_gmain")
                        self._record_health("eastmoney_gmain", elapsed_ms, True, was_fallback=True)
                except Exception as exc:
                    elapsed_ms = (time.perf_counter() - t6) * 1000.0
                    self.resilience.record_failure("eastmoney_gmain", str(exc))
                    self._record_health("eastmoney_gmain", elapsed_ms, False, str(exc), was_fallback=True)
            elif ident["market"] == "a_share" and not self.resilience.is_in_cooldown("sina_cn_financials"):
                tried.append("sina_cn_financials")
                t6 = time.perf_counter()
                try:
                    with self.resilience.acquire_slot("sina_cn_financials"):
                        sn_raw = fetch_sina_cn_financials(ident)
                    elapsed_ms = (time.perf_counter() - t6) * 1000.0
                    if isinstance(sn_raw, dict) and any(v is not None for v in sn_raw.values()):
                        tk_fields = sn_raw
                        self.resilience.record_success("sina_cn_financials")
                        self._record_health("sina_cn_financials", elapsed_ms, True, was_fallback=True)
                except Exception as exc:
                    elapsed_ms = (time.perf_counter() - t6) * 1000.0
                    self.resilience.record_failure("sina_cn_financials", str(exc))
                    self._record_health("sina_cn_financials", elapsed_ms, False, str(exc), was_fallback=True)

        operating_margin = _pick_float(
            yf_raw_fields["operating_margin"],
            sec_fields.get("operating_margin"),
            tk_fields.get("operating_margin"),
            fmp_fields.get("operating_margin"),
            av_fields.get("operating_margin"),
        )
        debt_to_equity = _pick_float(
            yf_raw_fields["debt_to_equity"],
            sec_fields.get("debt_to_equity"),
            tk_fields.get("debt_to_equity"),
            fmp_fields.get("debt_to_equity"),
        )
        current_ratio = _pick_float(
            yf_raw_fields["current_ratio"],
            sec_fields.get("current_ratio"),
            tk_fields.get("current_ratio"),
            fmp_fields.get("current_ratio"),
        )
        fcf_merged = _pick_float(fcf, sec_fields.get("free_cash_flow"))
        tot_rev_merged = _pick_float(tot_rev, sec_fields.get("total_revenue"), tk_fields.get("total_revenue"), av_fields.get("total_revenue"))
        rev_growth_merged = _pick_float(rev_growth, sec_fields.get("revenue_growth_yoy"), tk_fields.get("revenue_growth_yoy"), av_fields.get("revenue_growth_yoy"))
        earn_growth_merged = _pick_float(earn_growth, sec_fields.get("earnings_growth_yoy"), tk_fields.get("earnings_growth_yoy"), av_fields.get("earnings_growth_yoy"))
        pe_ttm = _pick_float(pe_ttm, fmp_fields.get("pe_ttm"), av_fields.get("pe_ttm"))
        pb = _pick_float(pb, fmp_fields.get("pb"), av_fields.get("pb"))
        ps_ttm_merged = _pick_float(yf_raw_fields["ps_ttm"], fmp_fields.get("ps_ttm"), av_fields.get("ps_ttm"))
        ev_ebitda_merged = _pick_float(yf_raw_fields["ev_ebitda"], fmp_fields.get("ev_ebitda"), av_fields.get("ev_ebitda"))
        roe = _pick_float(roe, tk_fields.get("roe"), fmp_fields.get("roe"), av_fields.get("roe"))
        gross_margin = _pick_float(gross_margin, tk_fields.get("gross_margin"), fmp_fields.get("gross_margin"))
        market_cap = _pick_float(market_cap, av_fields.get("market_cap"))
        dividend_yield = _pick_float(dividend_yield, fmp_fields.get("dividend_yield"), av_fields.get("dividend_yield"))

        # Extended financial statement & ROIC fields (V2.0 Phase 1)
        net_income_merged = _pick_float(info.get("netIncomeToCommon"), sec_fields.get("net_income"))
        operating_cash_flow_merged = _pick_float(info.get("operatingCashflow"), sec_fields.get("operating_cash_flow"))
        total_assets_merged = _pick_float(sec_fields.get("total_assets"))
        total_liabilities_merged = _pick_float(sec_fields.get("total_liabilities"))
        shareholders_equity_merged = _pick_float(sec_fields.get("shareholders_equity"))
        roic_merged = _pick_float(sec_fields.get("roic"), fmp_fields.get("roic"))

        sector = (
            yf_raw_fields["sector"]
            if yf_raw_fields["sector"] is not None
            else (safe_str(ndq_fields.get("sector")) or safe_str(av_fields.get("sector")))
        )
        industry = (
            yf_raw_fields["industry"]
            if yf_raw_fields["industry"] is not None
            else (safe_str(ndq_fields.get("industry")) or safe_str(av_fields.get("industry")))
        )

        fcf_to_rev = (
            round(fcf_merged / tot_rev_merged, 4)
            if (fcf_merged is not None and tot_rev_merged is not None and tot_rev_merged > 0)
            else None
        )

        # MD-6c: PEG computation preserving earnings_growth_yoy == 0.0 (never falling back on falsy 0.0!)
        peg_ratio = _pick_float(yf_raw_fields["peg_ratio"], fmp_fields.get("peg_ratio"), av_fields.get("peg_ratio"))
        if peg_ratio is None and pe_ttm is not None and pe_ttm > 0:
            growth = earn_growth_merged if earn_growth_merged is not None else rev_growth_merged
            if growth is not None and growth > 0.01:
                peg_ratio = round(pe_ttm / (growth * 100.0), 2)

        # MD-6d: next_earnings_days strictly in [0, 180], rejecting past timestamps (even -1s ago!)
        next_earnings_days: Optional[int] = None
        ets = safe_float(info.get("earningsTimestamp"))
        if ets is None or ets <= 0:
            ets = safe_float(info.get("earningsTimestampStart"))
        if ets is None or ets <= 0:
            ets = safe_float(info.get("earningsTimestampEnd"))
        if ets is not None and ets > 0:
            now_ts = time.time()
            delta_sec = ets - now_ts
            if 0.0 <= delta_sec <= 180.0 * 86400.0:
                next_earnings_days = int(delta_sec // 86400.0)

        fields: Dict[str, Any] = {
            "sector": sector,
            "industry": industry,
            "market_cap": market_cap,
            "pe_ttm": pe_ttm,
            "forward_pe": _pick_float(forward_pe, av_fields.get("forward_pe")),
            "pb": pb,
            "ps_ttm": ps_ttm_merged,
            "ev_ebitda": ev_ebitda_merged,
            "peg_ratio": peg_ratio,
            "roe": roe,
            "gross_margin": gross_margin,
            "operating_margin": operating_margin,
            "revenue_growth_yoy": rev_growth_merged,
            "earnings_growth_yoy": earn_growth_merged,
            "debt_to_equity": debt_to_equity,
            "current_ratio": current_ratio,
            "free_cash_flow": fcf_merged,
            "total_revenue": tot_rev_merged,
            "fcf_to_revenue": fcf_to_rev,
            "dividend_yield": dividend_yield,
            "beta": _pick_float(yf_raw_fields["beta"], av_fields.get("beta")),
            "next_earnings_days": next_earnings_days,
            "net_income": net_income_merged,
            "operating_cash_flow": operating_cash_flow_merged,
            "total_assets": total_assets_merged,
            "total_liabilities": total_liabilities_merged,
            "shareholders_equity": shareholders_equity_merged,
            "roic": roic_merged,
        }

        has_any_real_metric = any(
            fields[k] is not None for k in (*FUNDAMENTAL_22_FIELDS, *FINANCIAL_STATEMENT_6_FIELDS)
        )
        if has_any_real_metric:
            contributors: List[str] = []
            yf_contributed = yf_succeeded and (
                any(v is not None for v in yf_raw_fields.values())
                or next_earnings_days is not None
            )
            if yf_contributed:
                contributors.append("yfinance")
            tc_contributed = bool(
                (yf_pe is None and safe_float(tc_fields.get("pe_ttm")) is not None)
                or (yf_pb is None and safe_float(tc_fields.get("pb")) is not None)
                or (yf_mcap is None and safe_float(tc_fields.get("market_cap")) is not None)
            )
            if tc_contributed:
                contributors.append("tencent_rt")
            sec_contributed = bool(
                sec_fields
                and any(
                    yf_raw_fields.get(k) is None and safe_float(sec_fields.get(k)) is not None
                    for k in (
                        "total_revenue",
                        "gross_margin",
                        "operating_margin",
                        "roe",
                        "debt_to_equity",
                        "current_ratio",
                        "free_cash_flow",
                        "revenue_growth_yoy",
                        "earnings_growth_yoy",
                        "net_income",
                        "operating_cash_flow",
                        "total_assets",
                        "total_liabilities",
                        "shareholders_equity",
                        "roic",
                    )
                )
            )
            if sec_contributed:
                contributors.append("sec_edgar")
            ndq_contributed = bool(
                ndq_fields
                and (
                    (yf_raw_fields["sector"] is None and safe_str(ndq_fields.get("sector")) is not None)
                    or (yf_raw_fields["industry"] is None and safe_str(ndq_fields.get("industry")) is not None)
                    or (pe_so_far is None and safe_float(ndq_fields.get("pe_ttm")) is not None)
                    or (mcap_so_far is None and safe_float(ndq_fields.get("market_cap")) is not None)
                    or (yf_raw_fields["forward_pe"] is None and safe_float(ndq_fields.get("forward_pe")) is not None)
                    or (yf_raw_fields["dividend_yield"] is None and safe_float(ndq_fields.get("dividend_yield")) is not None)
                )
            )
            if ndq_contributed:
                contributors.append("nasdaq_api")
            if fmp_fields:
                contributors.append("fmp")
            if av_fields:
                contributors.append("alpha_vantage")
            source = "+".join(contributors) if contributors else "yfinance"

            name = (
                safe_str(info.get("shortName"))
                or safe_str(info.get("longName"))
                or safe_str(tc_fields.get("name"))
                or safe_str(sec_fields.get("name"))
                or canonical
            )
            # Trading currency applies to market_cap & share price; financial_currency applies to GAAP/IFRS revenue & FCF.
            currency = safe_str(info.get("currency")) or ident["currency"]
            financial_currency = safe_str(info.get("financialCurrency")) or currency
            now_iso = datetime.now(timezone.utc).isoformat()
            sec_disclosed = sec_fields.get("disclosed_at_utc") if isinstance(sec_fields, dict) else None
            payload: Dict[str, Any] = attach_pit_metadata(
                {
                    "symbol": ident["input"],
                    "canonical_symbol": canonical,
                    "name": name,
                    "market": ident["market"],
                    "asset_class": "equity",
                    "market_timezone": ident["timezone"],
                    "currency": currency,
                    "financial_currency": financial_currency,
                    **fields,
                    "provenance": {
                        "source": source,
                        "quality_status": QualityStatus.DELAYED,
                        "fetched_at": now_iso,
                        "fallback_chain_tried": tried,
                        "cache_hit": False,
                    },
                },
                disclosed_at_utc=sec_disclosed,
                available_at_utc=sec_disclosed or now_iso,
            )
            self._upsert_fundamentals_to_db(payload)
            self.cache.set(cache_key, payload, ttl_seconds=TTL_FUNDAMENTALS)
            return apply_fundamentals_pit_guard(dict(payload), as_of_utc=as_of_utc)

        # Tier 3: SQLAlchemy DB STALE fallback
        db_snapshot = self._get_fundamentals_from_db(ident, tried)
        if db_snapshot is not None:
            return apply_fundamentals_pit_guard(db_snapshot, as_of_utc=as_of_utc)

        # Tier 4: Explicit UNAVAILABLE with all 22 fields strictly None (INV-02)
        unavailable_payload = attach_pit_metadata(
            {
                "symbol": ident["input"],
                "canonical_symbol": canonical,
                "name": canonical,
                "market": ident["market"],
                "asset_class": "equity",
                "market_timezone": ident["timezone"],
                "currency": ident["currency"],
                "financial_currency": ident["currency"],
                **{k: None for k in FUNDAMENTAL_22_FIELDS},
                "provenance": {
                    "source": "none",
                    "quality_status": QualityStatus.UNAVAILABLE,
                    "fetched_at": datetime.now(timezone.utc).isoformat(),
                    "fallback_chain_tried": tried,
                    "cache_hit": False,
                },
            }
        )
        return apply_fundamentals_pit_guard(unavailable_payload, as_of_utc=as_of_utc)

    # ------------------------------------------------------------------
    # Market Overview (Phase 1 VIX honesty preserved verbatim)
    # ------------------------------------------------------------------
    def get_market_overview(self) -> Dict[str, Any]:
        indices = ["SPY", "QQQ", "DIA", "^VIX"]
        if "get_quote" in self.__dict__:
            results: Dict[str, Any] = {sym: self.get_quote(sym) for sym in indices}
        else:
            results = self.get_quotes_batch(indices, max_workers=4, per_symbol_timeout=2.0)

        # Only derive market_regime from a real, positive VIX reading.
        # When ^VIX is UNAVAILABLE (or carries the 0.0 missing-price sentinel),
        # return None instead of fabricating 18.0 or classifying 0.0 as COMPLACENT.
        vix = results.get("^VIX", {})
        vix_raw = vix.get("price")
        vix_available = (
            vix.get("quality_status") != QualityStatus.UNAVAILABLE
            and not isinstance(vix_raw, bool)
            and isinstance(vix_raw, (int, float))
            and not np.isnan(vix_raw)
            and not np.isinf(vix_raw)
            and float(vix_raw) > 0
        )

        if vix_available:
            vix_price: Optional[float] = float(vix_raw)
            if vix_price > 25.0:
                regime: Optional[str] = "HIGH_VOLATILITY"
            elif vix_price < 14.0:
                regime = "COMPLACENT"
            else:
                regime = "NORMAL"
        else:
            vix_price = None
            regime = None

        try:
            from services.market_calendar import get_all_live_market_sessions

            sessions = get_all_live_market_sessions()
        except Exception:
            sessions = []

        return {
            "indices": results,
            "sessions": sessions,
            "market_regime": regime,
            "vix_level": vix_price,
            "vix_available": vix_available,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    # ------------------------------------------------------------------
    # Authoritative Macro Rates: Fed H.15 Yield Curve + NY Fed SOFR (OpenBB)
    # ------------------------------------------------------------------
    def get_macro_rates(self, force_refresh: bool = False) -> Dict[str, Any]:
        """Fetch US Treasury Yield Curve (Fed H.15) & NY Fed SOFR with 1h caching and honest degradation."""
        cache_key = "macro:fed_yields_sofr"
        if not force_refresh:
            cached = self.cache.get(cache_key)
            if isinstance(cached, dict):
                out = dict(cached)
                out["cache_hit"] = True
                return out

        yields_data: Optional[Dict[str, Any]] = None
        sofr_data: Optional[Dict[str, Any]] = None
        errors: List[str] = []
        sources_used: List[str] = []

        t0 = time.perf_counter()
        try:
            with self.resilience.acquire_slot("federal_reserve"):
                yields_data = self._fetch_fed_treasury_yields()
            elapsed = (time.perf_counter() - t0) * 1000.0
            self.resilience.record_success("federal_reserve")
            self._record_health("federal_reserve", elapsed, True)
            sources_used.append("federal_reserve_h15")
        except Exception as exc:
            elapsed = (time.perf_counter() - t0) * 1000.0
            self.resilience.record_failure("federal_reserve", str(exc))
            self._record_health("federal_reserve", elapsed, False, str(exc))
            errors.append(f"fed_h15: {exc}")

        try:
            sofr_data = self._fetch_nyfed_sofr()
            sources_used.append("nyfed_sofr")
        except Exception as exc:
            errors.append(f"nyfed_sofr: {exc}")

        macro_indicators: Optional[Dict[str, Any]] = None
        try:
            macro_indicators = tag_fred_macro_compliance(self._fetch_fred_macro_indicators())
            if isinstance(macro_indicators, dict) and macro_indicators.get("available"):
                sources_used.append(str(macro_indicators.get("source") or "fred_public_csv"))
        except Exception as exc:
            errors.append(f"fred_macro: {exc}")

        has_data = bool(
            yields_data
            or sofr_data
            or (isinstance(macro_indicators, dict) and macro_indicators.get("available"))
        )
        yields_map = yields_data.get("yields", {}) if yields_data else {}
        prev_map = yields_data.get("prev_yields", {}) if yields_data else {}
        curve_points = []
        for tenor in ("3M", "1Y", "2Y", "5Y", "10Y", "30Y"):
            val = yields_map.get(tenor)
            prev_val = prev_map.get(tenor)
            if val is not None:
                curve_points.append(
                    {
                        "tenor": tenor,
                        "yield_pct": val,
                        "change_bps": round((val - prev_val) * 100.0, 1) if prev_val is not None else None,
                    }
                )

        spread_10_2 = yields_data.get("spread_10y_2y") if yields_data else None
        spread_10_3m = yields_data.get("spread_10y_3m") if yields_data else None
        inverted = bool(yields_data.get("inverted")) if yields_data else False

        curve_signal = "UNAVAILABLE"
        curve_label_zh = "暂不可用"
        if spread_10_2 is not None:
            if spread_10_2 < 0:
                curve_signal = "INVERTED"
                curve_label_zh = "收益率倒挂（防御警惕）"
            elif spread_10_2 < 0.25:
                curve_signal = "FLAT"
                curve_label_zh = "曲线平坦（周期过渡）"
            else:
                curve_signal = "NORMAL"
                curve_label_zh = "正向陡峭（扩张常态）"

        fred_present = bool(
            isinstance(macro_indicators, dict)
            and (
                macro_indicators.get("available")
                or any("fred" in str(src).lower() for src in sources_used)
            )
        )
        payload: Dict[str, Any] = {
            "available": has_data,
            "quality_status": QualityStatus.EOD if has_data else QualityStatus.UNAVAILABLE,
            "copyright_class": "THIRD_PARTY_RESTRICTED" if fred_present else "PUBLIC_DOMAIN",
            "ai_training_allowed": False if fred_present else True,
            "as_of_date": (yields_data.get("as_of_date") if yields_data else None)
            or (sofr_data.get("effective_date") if sofr_data else None)
            or (macro_indicators.get("cpi_as_of") if isinstance(macro_indicators, dict) else None),
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "cache_hit": False,
            "sources_used": sources_used,
            "errors": errors,
            "curve": curve_points,
            "yields": yields_map,
            "spread_10y_2y": spread_10_2,
            "spread_10y_3m": spread_10_3m,
            "inverted": inverted,
            "curve_signal": curve_signal,
            "curve_label_zh": curve_label_zh,
            "sofr": sofr_data,
            "macro_indicators": macro_indicators,
        }
        if has_data:
            self.cache.set(cache_key, payload, ttl_seconds=3600)
        return payload

    def get_provider_catalog_with_health(self) -> Dict[str, Any]:
        """Combine static OpenBB/OpenStock provider catalog with live health & resilience metrics."""
        catalog = get_provider_catalog()
        resilience_snap = self.resilience.snapshot()
        health_mem = self.health_registry.snapshot()

        db_health_map: Dict[str, Dict[str, Any]] = {}
        try:
            ensure_market_tables()
            db = SessionLocal()
            try:
                for row in db.query(DataSourceHealth).all():
                    db_health_map[row.source_name] = {
                        "status": row.status,
                        "latency_ms": row.latency_ms,
                        "success_rate": row.success_rate,
                        "error_count": row.error_count,
                        "last_sync": row.last_sync_at.isoformat() if row.last_sync_at else None,
                        "details": row.details,
                    }
            finally:
                db.close()
        except Exception:
            pass

        enriched = []
        for item in catalog:
            pid = item["id"]
            db_h = db_health_map.get(pid)
            res_p = resilience_snap["providers"].get(pid)
            mem_h = health_mem.get(pid)
            runtime_status = "READY"
            if not item["configured"]:
                runtime_status = "OPTIONAL_UNCONFIGURED"
            elif res_p and res_p.get("in_cooldown"):
                runtime_status = "COOLDOWN"
            elif db_h and db_h.get("status") == "DEGRADED":
                runtime_status = "DEGRADED"
            elif db_h and db_h.get("status") == "HEALTHY":
                runtime_status = "HEALTHY"
            enriched.append(
                {
                    **item,
                    "runtime_status": runtime_status,
                    "latency_ms": (db_h or {}).get("latency_ms") or (mem_h or {}).get("avg_latency_ms"),
                    "error_count": (db_h or {}).get("error_count", 0),
                    "last_sync": (db_h or {}).get("last_sync"),
                    "in_cooldown": bool(res_p and res_p.get("in_cooldown")),
                    "cooldown_remaining_s": (res_p or {}).get("cooldown_remaining_s", 0.0),
                    "cooldown_reason": (res_p or {}).get("cooldown_reason"),
                }
            )

        return {
            "providers": enriched,
            "fallback_chains": self.fallback_chains,
            "resilience": resilience_snap,
            "as_of": datetime.now(timezone.utc).isoformat(),
        }

    # ------------------------------------------------------------------
    # SQLAlchemy Persistence Helpers (H9, MD-10 — single active DB layer)
    # ------------------------------------------------------------------
    def _save_quote_to_db_sync(self, data: Dict[str, Any]) -> None:
        canonical = data.get("canonical_symbol") or data["symbol"]
        ensure_market_tables()
        db = SessionLocal()
        try:
            q = db.query(StockQuote).filter_by(symbol=canonical).first()
            if not q:
                q = StockQuote(symbol=canonical)
                db.add(q)
            q.name = data.get("name")
            q.exchange = data.get("exchange", "US")
            q.currency = data.get("currency", "USD")
            q.price = float(data["price"])
            q.change = float(data.get("change") or 0.0)
            q.change_percent = float(data.get("change_percent") or 0.0)
            q.open = data.get("open")
            q.high = data.get("high")
            q.low = data.get("low")
            q.previous_close = data.get("previous_close")
            q.volume = float(data.get("volume") or 0.0)
            q.amount = safe_float(data.get("amount"))
            q.turnover_rate = safe_float(data.get("turnover_rate"))
            q.market_cap = data.get("market_cap")
            q.pe_ratio = data.get("pe_ratio")
            q.pb_ratio = data.get("pb_ratio")
            q.dividend_yield = data.get("dividend_yield")
            q.quality_status = normalize_quality_status(data.get("quality_status"))
            q.source = data.get("source", "yfinance")
            eff_naive = datetime.now(timezone.utc).replace(tzinfo=None)
            raw_up = data.get("updated_at")
            if isinstance(raw_up, str) and raw_up.strip():
                try:
                    dt_up = datetime.fromisoformat(raw_up.strip().replace("Z", "+00:00"))
                    eff_naive = (
                        dt_up.astimezone(timezone.utc).replace(tzinfo=None)
                        if dt_up.tzinfo is not None
                        else dt_up
                    )
                except ValueError:
                    pass
            q.updated_at = eff_naive
            db.commit()
        except Exception as exc:
            logger.error("Failed to save quote %s: %s", canonical, exc)
            db.rollback()
        finally:
            db.close()

    def _save_quote_to_db(self, data: Dict[str, Any]) -> None:
        if self._is_read_only_db_guard():
            return
        if self._should_defer_db_write():
            canonical = str(data.get("canonical_symbol") or data.get("symbol") or "")
            if not canonical:
                return
            with self._pending_quote_writes_lock:
                if canonical in self._pending_quote_writes:
                    return
                self._pending_quote_writes.add(canonical)
            payload_copy = dict(data)

            def _bg_save() -> None:
                try:
                    self._save_quote_to_db_sync(payload_copy)
                finally:
                    with self._pending_quote_writes_lock:
                        self._pending_quote_writes.discard(canonical)

            _BG_PERSIST_EXECUTOR.submit(_bg_save)
            return
        self._save_quote_to_db_sync(data)

    def _get_quote_from_db(self, canonical_symbol: str) -> Optional[Dict[str, Any]]:
        ensure_market_tables()
        db = SessionLocal()
        try:
            q = db.query(StockQuote).filter_by(symbol=canonical_symbol).first()
            if not q:
                return None
            updated_iso = (
                q.updated_at.replace(tzinfo=timezone.utc).isoformat()
                if q.updated_at is not None
                else datetime.now(timezone.utc).isoformat()
            )
            return {
                "symbol": q.symbol,
                "canonical_symbol": q.symbol,
                "name": q.name or q.symbol,
                "exchange": q.exchange or "US",
                "currency": q.currency or "USD",
                "price": q.price,
                "change": q.change if q.change is not None else 0.0,
                "change_percent": q.change_percent if q.change_percent is not None else 0.0,
                "open": q.open,
                "high": q.high,
                "low": q.low,
                "previous_close": q.previous_close,
                "volume": q.volume if q.volume is not None else 0.0,
                "amount": q.amount,
                "turnover_rate": q.turnover_rate,
                "market_cap": q.market_cap,
                "pe_ratio": q.pe_ratio,
                "pb_ratio": q.pb_ratio,
                "dividend_yield": q.dividend_yield,
                "fifty_two_week_high": None,
                "fifty_two_week_low": None,
                "quality_status": normalize_quality_status(q.quality_status),
                "source": q.source or "local_db_cache",
                "updated_at": updated_iso,
            }
        finally:
            db.close()

    def _upsert_bars_to_db(
        self,
        canonical_symbol: str,
        bars: List[Dict[str, Any]],
        source: str = "yfinance",
        adjustment_mode: str = "adjusted",
        market_tz: Optional[str] = None,
        currency: Optional[str] = None,
        replace_incompatible: bool = False,
        interval: str = "1d",
    ) -> int:
        if not bars or self._is_read_only_db_guard():
            return 0

        norm_iv = (interval or "1d").strip().lower()
        is_intraday = norm_iv in ("1m", "5m", "15m", "30m", "60m", "1h", "4h", "240m")
        # Deduplicate in-memory by date (last wins) to prevent Postgres CardinalityViolation.
        deduped: Dict[str, Dict[str, Any]] = {}
        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        for b in bars:
            if not isinstance(b, dict):
                continue
            raw_dt = str(b.get("date") or b.get("time") or "").strip()
            d_str = raw_dt.replace(" ", "T") if (is_intraday and len(raw_dt) >= 10) else _parse_iso_bar_date(raw_dt)
            if not d_str:
                continue
            o = safe_float(b.get("open"))
            h = safe_float(b.get("high"))
            l = safe_float(b.get("low"))
            c = safe_float(b.get("close"))
            v = safe_float(b.get("volume"))
            if o is None or h is None or l is None or c is None:
                continue
            if o <= 0 or h <= 0 or l <= 0 or c <= 0 or h < l:
                continue
            o_r = round(o, 8)
            h_r = round(max(h, o, c), 8)
            l_r = round(min(l, o, c), 8)
            c_r = round(c, 8)
            if o_r <= 0 or h_r <= 0 or l_r <= 0 or c_r <= 0:
                continue
            if not canonical_symbol.endswith("-USDT") and (
                round(o, 4) <= 0 or round(h, 4) <= 0 or round(l, 4) <= 0 or round(c, 4) <= 0
            ):
                continue
            v_r = round(max(0.0, v if v is not None else 0.0), 8)
            if not math.isfinite(v_r) or v_r < 0.0:
                v_r = 0.0
            raw_amt = safe_float(b.get("amount"))
            amt_r = round(raw_amt, 4) if (raw_amt is not None and math.isfinite(raw_amt) and raw_amt >= 0.0) else None
            raw_tr = safe_float(b.get("turnover_rate"))
            tr_r = round(raw_tr, 6) if (raw_tr is not None and math.isfinite(raw_tr) and raw_tr >= 0.0) else None
            deduped[d_str] = {
                "symbol": canonical_symbol,
                "interval": norm_iv,
                "date": d_str,
                "bar_end": b.get("bar_end"),
                "is_closed": bool(b.get("is_closed", True)),
                "open": o_r,
                "high": h_r,
                "low": l_r,
                "close": c_r,
                "adj_close": c_r if adjustment_mode in ("adjusted", "qfq") else None,
                "volume": v_r,
                "amount": amt_r,
                "turnover_rate": tr_r,
                "source": source,
                "adjustment_mode": adjustment_mode,
                "market_tz": market_tz,
                "currency": currency,
                "updated_at": now_naive,
            }

        rows = [deduped[d] for d in sorted(deduped.keys())]
        if not rows:
            return 0

        ensure_market_tables()
        db = SessionLocal()
        try:
            if replace_incompatible:
                db.query(HistoricalBar).filter(
                    HistoricalBar.symbol == canonical_symbol,
                    HistoricalBar.interval == norm_iv,
                    or_(
                        HistoricalBar.adjustment_mode.is_(None),
                        HistoricalBar.adjustment_mode != adjustment_mode,
                    ),
                ).delete(synchronize_session=False)

            dialect_insert = _get_dialect_insert(db)
            if dialect_insert is not None:
                table = HistoricalBar.__table__
                for i in range(0, len(rows), UPSERT_CHUNK_SIZE):
                    chunk = rows[i : i + UPSERT_CHUNK_SIZE]
                    stmt = dialect_insert(table).values(chunk)
                    stmt = stmt.on_conflict_do_update(
                        index_elements=["symbol", "interval", "date"],
                        set_={
                            "bar_end": stmt.excluded.bar_end,
                            "is_closed": stmt.excluded.is_closed,
                            "open": stmt.excluded.open,
                            "high": stmt.excluded.high,
                            "low": stmt.excluded.low,
                            "close": stmt.excluded.close,
                            "adj_close": stmt.excluded.adj_close,
                            "volume": stmt.excluded.volume,
                            "amount": stmt.excluded.amount,
                            "turnover_rate": stmt.excluded.turnover_rate,
                            "source": stmt.excluded.source,
                            "adjustment_mode": stmt.excluded.adjustment_mode,
                            "market_tz": stmt.excluded.market_tz,
                            "currency": stmt.excluded.currency,
                            "updated_at": stmt.excluded.updated_at,
                        },
                    )
                    db.execute(stmt)
            else:
                existing_map = {
                    r.date: r
                    for r in db.query(HistoricalBar)
                    .filter_by(symbol=canonical_symbol, interval=norm_iv)
                    .all()
                }
                for row in rows:
                    rec = existing_map.get(row["date"])
                    if rec is None:
                        db.add(HistoricalBar(**row))
                    else:
                        for col, val in row.items():
                            setattr(rec, col, val)

            db.commit()
            try:
                self.cache.delete(f"db_bars:{canonical_symbol}:{norm_iv}")
            except Exception:
                pass
            return len(rows)
        except Exception as exc:
            logger.error("Error upserting historical bars for %s: %s", canonical_symbol, exc)
            db.rollback()
            return 0
        finally:
            db.close()

    def _load_bars_from_db(
        self, canonical_symbol: str, interval: str = "1d"
    ) -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]]]:
        ensure_market_tables()
        norm_iv = (interval or "1d").strip().lower()
        is_intraday = norm_iv in ("1m", "5m", "15m", "30m", "60m", "1h", "4h", "240m")

        use_remote_cache = self._should_defer_db_write()
        db_cache_key = f"db_bars:{canonical_symbol}:{norm_iv}"
        if use_remote_cache:
            cached_db = self.cache.get(db_cache_key)
            if isinstance(cached_db, tuple) and len(cached_db) == 2:
                return list(cached_db[0]), (dict(cached_db[1]) if isinstance(cached_db[1], dict) else None)

        def _query_db() -> Tuple[List[Dict[str, Any]], Optional[Dict[str, Any]]]:
            db = SessionLocal()
            try:
                rows = (
                    db.query(
                        HistoricalBar.date,
                        HistoricalBar.open,
                        HistoricalBar.high,
                        HistoricalBar.low,
                        HistoricalBar.close,
                        HistoricalBar.volume,
                        HistoricalBar.amount,
                        HistoricalBar.turnover_rate,
                        HistoricalBar.adjustment_mode,
                        HistoricalBar.source,
                        HistoricalBar.market_tz,
                        HistoricalBar.currency,
                        HistoricalBar.updated_at,
                    )
                    .filter_by(symbol=canonical_symbol, interval=norm_iv)
                    .order_by(HistoricalBar.date.asc())
                    .all()
                )
                if not rows:
                    return [], None

                bars: List[Dict[str, Any]] = []
                modes: Set[str] = set()
                latest_updated: Optional[datetime] = None
                last_source: Optional[str] = None
                last_tz: Optional[str] = None
                last_ccy: Optional[str] = None

                for (
                    r_date,
                    r_open,
                    r_high,
                    r_low,
                    r_close,
                    r_volume,
                    r_amount,
                    r_turnover_rate,
                    r_adjustment_mode,
                    r_source,
                    r_market_tz,
                    r_currency,
                    r_updated_at,
                ) in rows:
                    d_str = str(r_date).strip() if (is_intraday and r_date) else _parse_iso_bar_date(r_date)
                    if not d_str:
                        continue
                    o = safe_float(r_open)
                    h = safe_float(r_high)
                    l = safe_float(r_low)
                    c = safe_float(r_close)
                    v = safe_float(r_volume)
                    if o is None or h is None or l is None or c is None:
                        continue
                    if o <= 0 or h <= 0 or l <= 0 or c <= 0 or h < l:
                        continue
                    o_r = round(o, 8)
                    h_r = round(max(h, o, c), 8)
                    l_r = round(min(l, o, c), 8)
                    c_r = round(c, 8)
                    if o_r <= 0 or h_r <= 0 or l_r <= 0 or c_r <= 0:
                        continue
                    bar_item: Dict[str, Any] = {
                        "date": d_str,
                        "open": o_r,
                        "high": h_r,
                        "low": l_r,
                        "close": c_r,
                        "volume": round(max(0.0, v if v is not None else 0.0), 8),
                    }
                    if r_amount is not None and math.isfinite(float(r_amount)) and float(r_amount) >= 0.0:
                        bar_item["amount"] = round(float(r_amount), 4)
                    if (
                        r_turnover_rate is not None
                        and math.isfinite(float(r_turnover_rate))
                        and float(r_turnover_rate) >= 0.0
                    ):
                        bar_item["turnover_rate"] = round(float(r_turnover_rate), 6)
                    bars.append(bar_item)
                    modes.add(r_adjustment_mode if r_adjustment_mode else "unknown")
                    if r_source:
                        last_source = r_source
                    if r_market_tz:
                        last_tz = r_market_tz
                    if r_currency:
                        last_ccy = r_currency
                    if r_updated_at is not None:
                        if latest_updated is None or r_updated_at > latest_updated:
                            latest_updated = r_updated_at

                if not bars:
                    return [], None

                updated_iso = (
                    latest_updated.replace(tzinfo=timezone.utc).isoformat()
                    if latest_updated is not None
                    else datetime.now(timezone.utc).isoformat()
                )
                meta = {
                    "source": last_source or "local_db_cache",
                    "updated_at": updated_iso,
                    "market_tz": last_tz,
                    "currency": last_ccy,
                    "adjustment_modes": modes,
                }
                if use_remote_cache:
                    self.cache.set(db_cache_key, (bars, meta), ttl_seconds=60)
                return bars, meta
            finally:
                db.close()

        if use_remote_cache:
            res, _ = self.resilience.run_coalesced(f"load_db_bars:{canonical_symbol}:{norm_iv}", _query_db)
            return list(res[0]), (dict(res[1]) if isinstance(res[1], dict) else None)
        return _query_db()

    def _upsert_fundamentals_to_db(self, snapshot: Dict[str, Any]) -> None:
        canonical = snapshot["canonical_symbol"]
        prov = snapshot.get("provenance") or {}
        now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        fetched_raw = prov.get("fetched_at")
        fetched_naive = now_naive
        if isinstance(fetched_raw, str):
            try:
                dt = datetime.fromisoformat(fetched_raw.replace("Z", "+00:00"))
                fetched_naive = (
                    dt.astimezone(timezone.utc).replace(tzinfo=None)
                    if dt.tzinfo is not None
                    else dt
                )
            except ValueError:
                fetched_naive = now_naive

        from data_gateway.pit_fundamentals import attach_pit_metadata, to_naive_utc

        disclosed_naive = to_naive_utc(
            snapshot.get("disclosed_at_utc") or prov.get("disclosed_at_utc")
        )
        available_naive = to_naive_utc(
            snapshot.get("available_at_utc") or prov.get("available_at_utc")
        ) or disclosed_naive or fetched_naive

        row: Dict[str, Any] = {
            "symbol": canonical,
            "canonical_symbol": canonical,
            "name": snapshot.get("name"),
            "market": snapshot.get("market"),
            "market_timezone": snapshot.get("market_timezone"),
            "currency": snapshot.get("currency"),
            "source": prov.get("source") or "yfinance",
            "quality_status": normalize_quality_status(prov.get("quality_status")),
            "disclosed_at_utc": disclosed_naive,
            "available_at_utc": available_naive,
            "fetched_at": fetched_naive,
            "updated_at": now_naive,
        }
        for field_name in (*FUNDAMENTAL_22_FIELDS, *FINANCIAL_STATEMENT_6_FIELDS):
            row[field_name] = snapshot.get(field_name)

        ensure_market_tables()
        db = SessionLocal()
        try:
            dialect_insert = _get_dialect_insert(db)
            if dialect_insert is not None:
                table = FundamentalSnapshotRecord.__table__
                stmt = dialect_insert(table).values(row)
                update_cols = {
                    k: getattr(stmt.excluded, k) for k in row.keys() if k != "symbol"
                }
                stmt = stmt.on_conflict_do_update(index_elements=["symbol"], set_=update_cols)
                db.execute(stmt)
            else:
                rec = db.query(FundamentalSnapshotRecord).filter_by(symbol=canonical).first()
                if rec is None:
                    db.add(FundamentalSnapshotRecord(**row))
                else:
                    for k, v in row.items():
                        setattr(rec, k, v)
            db.commit()
        except Exception as exc:
            logger.error("Error persisting fundamentals for %s: %s", canonical, exc)
            db.rollback()
        finally:
            db.close()

    def _get_fundamentals_from_db(
        self, ident: Dict[str, str], tried: List[str]
    ) -> Optional[Dict[str, Any]]:
        from data_gateway.pit_fundamentals import attach_pit_metadata

        ensure_market_tables()
        db = SessionLocal()
        try:
            rec = (
                db.query(FundamentalSnapshotRecord)
                .filter_by(symbol=ident["canonical"])
                .first()
            )
            if rec is None:
                return None

            fetched_iso = (
                rec.fetched_at.replace(tzinfo=timezone.utc).isoformat()
                if rec.fetched_at is not None
                else datetime.now(timezone.utc).isoformat()
            )
            disclosed_iso = (
                rec.disclosed_at_utc.replace(tzinfo=timezone.utc).isoformat()
                if getattr(rec, "disclosed_at_utc", None) is not None
                else None
            )
            available_iso = (
                rec.available_at_utc.replace(tzinfo=timezone.utc).isoformat()
                if getattr(rec, "available_at_utc", None) is not None
                else None
            )
            mkt = rec.market or ident["market"]
            trading_ccy = ident["currency"] if mkt == "hk_equity" else (rec.currency or ident["currency"])
            fin_ccy = rec.currency or trading_ccy
            payload: Dict[str, Any] = {
                "symbol": ident["input"],
                "canonical_symbol": rec.canonical_symbol or ident["canonical"],
                "name": rec.name or ident["canonical"],
                "market": mkt,
                "asset_class": "crypto" if mkt == "crypto" else "equity",
                "market_timezone": rec.market_timezone or ident["timezone"],
                "currency": trading_ccy,
                "financial_currency": fin_ccy,
            }
            for field_name in (*FUNDAMENTAL_22_FIELDS, *FINANCIAL_STATEMENT_6_FIELDS):
                payload[field_name] = getattr(rec, field_name, None)
            dy_cached = safe_float(payload.get("dividend_yield"))
            if dy_cached is not None and dy_cached > 0.20 and "yfinance" in str(rec.source or "").lower():
                payload["dividend_yield"] = round(dy_cached / 100.0, 6)
            if mkt in ("a_share", "hk_equity"):
                pb_c = safe_float(payload.get("pb"))
                if pb_c is not None and pb_c <= 0.0:
                    payload["pb"] = None
            payload["provenance"] = {
                "source": rec.source or "local_db_cache",
                "quality_status": QualityStatus.STALE,
                "fetched_at": fetched_iso,
                "fallback_chain_tried": _merge_unique(tried, ["local_db_cache"]),
                "cache_hit": True,
            }
            return attach_pit_metadata(
                payload,
                disclosed_at_utc=disclosed_iso,
                available_at_utc=available_iso,
            )
        finally:
            db.close()

    # ------------------------------------------------------------------
    # Incremental Market Sync + Anomaly Verification (V2.0 Phase 1)
    # ------------------------------------------------------------------
    def sync_symbol_incremental(
        self,
        symbol: str,
        *,
        period: str = "3mo",
        refresh_fundamentals: bool = True,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        """Incrementally sync quote, historical OHLCV bars, and optional fundamentals with anomaly audit."""
        from data_gateway.anomaly import audit_ohlcv_bars

        try:
            ident = resolve_symbol_identity(symbol)
            canonical = ident["canonical"]
            quote = self.get_quote(canonical, force_refresh=force_refresh)
            bars, bar_prov = self.get_bars_with_provenance(
                canonical, period=period, interval="1d", force_refresh=force_refresh
            )
            fund_ok = False
            if refresh_fundamentals:
                try:
                    f_snap = self.get_fundamentals(canonical, force_refresh=force_refresh)
                    f_qual = (f_snap.get("provenance") or {}).get("quality_status")
                    fund_ok = f_qual != QualityStatus.UNAVAILABLE
                except Exception:
                    fund_ok = False

            bar_audit = audit_ohlcv_bars(
                bars,
                symbol=canonical,
                market=ident["market"],
                interval="1d",
                timezone_name=ident["timezone"],
                source=str(bar_prov.get("source") or "unknown"),
                quality_status=str(bar_prov.get("quality_status") or QualityStatus.UNAVAILABLE),
                split_guard_meta=bar_prov.get("split_guard"),
            )
            q_qual = normalize_quality_status(quote.get("quality_status"))
            ok = q_qual != QualityStatus.UNAVAILABLE and len(bars) > 0
            return {
                "symbol": symbol,
                "canonical_symbol": canonical,
                "ok": ok,
                "price": quote.get("price") if ok else None,
                "quote_source": quote.get("source"),
                "quote_quality": q_qual,
                "bars_count": len(bars),
                "bars_source": bar_prov.get("source"),
                "anomaly_count": int(bar_audit["anomaly_count"]),
                "quality_status": bar_audit["status"],
                "fundamentals_refreshed": fund_ok,
                "error": None if ok else (quote.get("error") or "QUOTE_OR_BARS_UNAVAILABLE"),
            }
        except Exception as exc:
            return {
                "symbol": symbol,
                "canonical_symbol": None,
                "ok": False,
                "price": None,
                "quote_source": None,
                "quote_quality": QualityStatus.UNAVAILABLE,
                "bars_count": 0,
                "bars_source": None,
                "anomaly_count": 0,
                "quality_status": "UNAVAILABLE",
                "fundamentals_refreshed": False,
                "error": f"{type(exc).__name__}: {exc}",
            }

    def sync_universe_incremental(
        self,
        symbols: List[str],
        *,
        period: str = "3mo",
        refresh_fundamentals: bool = True,
        force_refresh: bool = False,
        max_workers: int = 4,
    ) -> Dict[str, Any]:
        """Incrementally sync a batch of symbols with per-symbol OHLCV anomaly counts and latency stats."""
        from concurrent.futures import ThreadPoolExecutor

        started_dt = datetime.now(timezone.utc)
        t0 = time.perf_counter()
        clean_syms = list(dict.fromkeys([s.strip() for s in symbols if isinstance(s, str) and s.strip()]))[:60]

        if len(clean_syms) > 1 and max_workers > 1:
            with ThreadPoolExecutor(max_workers=min(max_workers, len(clean_syms))) as pool:
                items = list(
                    pool.map(
                        lambda s: self.sync_symbol_incremental(
                            s,
                            period=period,
                            refresh_fundamentals=refresh_fundamentals,
                            force_refresh=force_refresh,
                        ),
                        clean_syms,
                    )
                )
        else:
            items = [
                self.sync_symbol_incremental(
                    s,
                    period=period,
                    refresh_fundamentals=refresh_fundamentals,
                    force_refresh=force_refresh,
                )
                for s in clean_syms
            ]

        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        finished_dt = datetime.now(timezone.utc)
        synced_count = sum(1 for it in items if it["ok"])
        failed_count = len(items) - synced_count
        total_anomalies = sum(int(it.get("anomaly_count") or 0) for it in items)

        summary_zh = (
            f"增量同步完成：成功 {synced_count}/{len(items)} 只"
            f"（失败 {failed_count} 只，检出 K 线异常 {total_anomalies} 项，耗时 {duration_ms:.0f} ms）。"
        )
        return {
            "ok": len(items) == 0 or synced_count > 0,
            "started_at": started_dt.isoformat(),
            "finished_at": finished_dt.isoformat(),
            "duration_ms": duration_ms,
            "period": period,
            "requested_count": len(items),
            "synced_count": synced_count,
            "failed_count": failed_count,
            "total_anomalies": total_anomalies,
            "summary_plain_zh": summary_zh,
            "items": items,
        }


gateway = MarketDataGateway()

