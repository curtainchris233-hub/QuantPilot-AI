"""Market data gateway and the shared process-wide instance."""

# Explicit re-exports keep existing imports and runtime overrides on this module.
import logging as logging
import math as math
import os as os
import threading
import time as time
from concurrent.futures import ThreadPoolExecutor as ThreadPoolExecutor
from datetime import date as date, datetime as datetime, timedelta as timedelta, timezone as timezone
from typing import Any, Dict, List, Optional, Sequence as Sequence, Set, Tuple as Tuple
from zoneinfo import ZoneInfo as ZoneInfo

from dateutil.relativedelta import relativedelta as relativedelta
from sqlalchemy import func as func, or_ as or_

from config import settings as settings
from data_gateway.bar_validation import (
    BarSeriesValidationError as BarSeriesValidationError,
    aggregate_60m_bars_to_4h_result as aggregate_60m_bars_to_4h_result,
    validate_bar_series as validate_bar_series,
)
from data_gateway.cache import (
    TTL_BENCHMARK_QUOTE as TTL_BENCHMARK_QUOTE,
    TTL_FUNDAMENTALS as TTL_FUNDAMENTALS,
    TTL_KLINE as TTL_KLINE,
    TTL_QUOTE as TTL_QUOTE,
    DualModeCache,
    build_composite_market_cache_key as build_composite_market_cache_key,
)
from data_gateway.commercial_providers import (
    supports_alpha_vantage as supports_alpha_vantage,
    supports_fmp as supports_fmp,
    supports_polygon as supports_polygon,
)
from data_gateway.contracts import normalize_data_time as normalize_data_time
from data_gateway.faults import is_rate_limited as is_rate_limited
from data_gateway.freshness import (
    assess_bar_freshness as assess_bar_freshness,
    infer_interval_from_bars as infer_interval_from_bars,
)
from data_gateway.openbb_providers import (
    get_provider_catalog as get_provider_catalog,
    supports_cboe as supports_cboe,
    supports_federal_reserve as supports_federal_reserve,
    supports_finnhub as supports_finnhub,
    supports_nasdaq as supports_nasdaq,
    supports_sec_edgar as supports_sec_edgar,
)
from data_gateway.providers import (
    MARKET_BAR_PROVIDERS as MARKET_BAR_PROVIDERS,
    MARKET_QUOTE_PROVIDERS as MARKET_QUOTE_PROVIDERS,
    BarFetchResult as BarFetchResult,
    cn_tencent_volume_multiplier as cn_tencent_volume_multiplier,
    normalize_yf_dividend_yield as normalize_yf_dividend_yield,
    safe_float as safe_float,
    safe_str as safe_str,
)
from data_gateway.quality import (
    QualityStatus as QualityStatus,
    assess_bar_series_quality as assess_bar_series_quality,
    normalize_quality_status as normalize_quality_status,
)
from data_gateway.resilience import ProviderResilienceController
from data_gateway.symbols import (
    default_exchange_for as default_exchange_for,
    resolve_bar_instrument_meta as resolve_bar_instrument_meta,
    resolve_symbol_identity as resolve_symbol_identity,
)
from database import engine as engine
from models.market import (
    DataSourceHealth as DataSourceHealth,
    FundamentalSnapshotRecord as FundamentalSnapshotRecord,
    HistoricalBar as HistoricalBar,
    StockQuote as StockQuote,
)

from .gateway_parts.bars import BarsMixin as _BarsMixin
from .gateway_parts.common import (
    _BG_PERSIST_EXECUTOR as _BG_PERSIST_EXECUTOR,
    _HEALTH_DB_WRITE_THROTTLE_SEC as _HEALTH_DB_WRITE_THROTTLE_SEC,
    _QUOTE_BATCH_EXECUTOR as _QUOTE_BATCH_EXECUTOR,
    BENCHMARK_QUOTE_SYMBOLS as BENCHMARK_QUOTE_SYMBOLS,
    FINANCIAL_STATEMENT_6_FIELDS as FINANCIAL_STATEMENT_6_FIELDS,
    FUNDAMENTAL_22_FIELDS as FUNDAMENTAL_22_FIELDS,
    HISTORY_START_GRACE_DAYS as HISTORY_START_GRACE_DAYS,
    QUOTE_BATCH_DEFAULT_TIMEOUT_SEC as QUOTE_BATCH_DEFAULT_TIMEOUT_SEC,
    QUOTE_BATCH_MAX_WORKERS as QUOTE_BATCH_MAX_WORKERS,
    RETIRED_AUTO_PROVIDERS as RETIRED_AUTO_PROVIDERS,
    UPSERT_CHUNK_SIZE as UPSERT_CHUNK_SIZE,
    _health_write_lock as _health_write_lock,
    logger as logger,
)
from .gateway_parts.contracts import (
    _attach_provenance_contract as _attach_provenance_contract,
    _attach_quote_contract as _attach_quote_contract,
    _contract_status_for_quality as _contract_status_for_quality,
    _data_time_from_bars as _data_time_from_bars,
    _downgrade_stale_quality as _downgrade_stale_quality,
    _strict_gateway_bars as _strict_gateway_bars,
    detect_tencent_volume_unit_anomaly as detect_tencent_volume_unit_anomaly,
    normalize_tencent_a_share_bars as normalize_tencent_a_share_bars,
    tag_fred_macro_compliance as tag_fred_macro_compliance,
)
from .gateway_parts.fundamentals import FundamentalsMixin as _FundamentalsMixin
from .gateway_parts.health import HealthMixin as _HealthMixin, ProviderHealthRegistry
from .gateway_parts.overview import OverviewMixin as _OverviewMixin, np as np
from .gateway_parts.periods import (
    INTERVAL_MAP as INTERVAL_MAP,
    INTRADAY_INTERVALS as INTRADAY_INTERVALS,
    PERIOD_SPECS as PERIOD_SPECS,
    _bars_cover_period_window as _bars_cover_period_window,
    _compute_target_start as _compute_target_start,
    _contract_interval as _contract_interval,
    _is_bar_closed_for_market as _is_bar_closed_for_market,
    _last_expected_trading_day as _last_expected_trading_day,
    _merge_unique as _merge_unique,
    _normalize_interval as _normalize_interval,
    _normalize_period as _normalize_period,
    _parse_iso_bar_date as _parse_iso_bar_date,
    _period_start_grace_days as _period_start_grace_days,
    _plan_bar_sync as _plan_bar_sync,
    _resample_bars as _resample_bars,
    _slice_bars_to_period as _slice_bars_to_period,
    pd as pd,
)
from .gateway_parts.persistence import (
    PersistenceMixin as _PersistenceMixin,
    _get_dialect_insert as _get_dialect_insert,
    sqlite_dialect as sqlite_dialect,
)
from .gateway_parts.quotes import QuotesMixin as _QuotesMixin, futures_wait as futures_wait
from .gateway_parts.routing import ProviderRoutingMixin as _ProviderRoutingMixin
from .gateway_parts.snapshots import MarketSnapshotsMixin as _MarketSnapshotsMixin
from .gateway_parts.sources import (
    SessionLocal as SessionLocal,
    ensure_market_tables as ensure_market_tables,
    fetch_alpha_vantage_bars as fetch_alpha_vantage_bars,
    fetch_alpha_vantage_fundamentals as fetch_alpha_vantage_fundamentals,
    fetch_binance_public_bars as fetch_binance_public_bars,
    fetch_binance_public_quote as fetch_binance_public_quote,
    fetch_cboe_bars as fetch_cboe_bars,
    fetch_cboe_quote as fetch_cboe_quote,
    fetch_cn_tencent_kline as fetch_cn_tencent_kline,
    fetch_eastmoney_us_hk_fundamentals as fetch_eastmoney_us_hk_fundamentals,
    fetch_eastmoney_us_hk_quote as fetch_eastmoney_us_hk_quote,
    fetch_fed_treasury_yields as fetch_fed_treasury_yields,
    fetch_fed_us10y_quote as fetch_fed_us10y_quote,
    fetch_finnhub_quote as fetch_finnhub_quote,
    fetch_fmp_fundamentals as fetch_fmp_fundamentals,
    fetch_fmp_quote as fetch_fmp_quote,
    fetch_fred_macro_indicators as fetch_fred_macro_indicators,
    fetch_nasdaq_bars as fetch_nasdaq_bars,
    fetch_nasdaq_fundamentals as fetch_nasdaq_fundamentals,
    fetch_nasdaq_quote as fetch_nasdaq_quote,
    fetch_nyfed_sofr as fetch_nyfed_sofr,
    fetch_okx_public_bars as fetch_okx_public_bars,
    fetch_okx_public_quote as fetch_okx_public_quote,
    fetch_polygon_bars as fetch_polygon_bars,
    fetch_polygon_quote as fetch_polygon_quote,
    fetch_sec_edgar_fundamentals as fetch_sec_edgar_fundamentals,
    fetch_sina_cn_financials as fetch_sina_cn_financials,
    fetch_sina_hk_quote as fetch_sina_hk_quote,
    fetch_sina_us_daily_bars as fetch_sina_us_daily_bars,
    fetch_sina_us_quote as fetch_sina_us_quote,
    fetch_tencent_bars as fetch_tencent_bars,
    fetch_tencent_hk_bars as fetch_tencent_hk_bars,
    fetch_tencent_rt_quote as fetch_tencent_rt_quote,
    fetch_tencent_valuation as fetch_tencent_valuation,
    fetch_yahoo_v8_bars as fetch_yahoo_v8_bars,
    fetch_yahoo_v8_intraday_bars as fetch_yahoo_v8_intraday_bars,
    fetch_yahoo_v8_quote as fetch_yahoo_v8_quote,
    fetch_yfinance_bars as fetch_yfinance_bars,
    fetch_yfinance_info as fetch_yfinance_info,
    fetch_yfinance_intraday_bars as fetch_yfinance_intraday_bars,
    fetch_yfinance_quote as fetch_yfinance_quote,
)
from .gateway_parts.sync import SyncMixin as _SyncMixin
from .gateway_parts.trend import TrendMixin as _TrendMixin


class MarketDataGateway(
    _HealthMixin,
    _ProviderRoutingMixin,
    _QuotesMixin,
    _BarsMixin,
    _TrendMixin,
    _MarketSnapshotsMixin,
    _FundamentalsMixin,
    _OverviewMixin,
    _PersistenceMixin,
    _SyncMixin,
):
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


gateway = MarketDataGateway()
