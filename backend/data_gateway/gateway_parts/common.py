"""Shared executors, quote limits and provider policy."""

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Tuple


logger = logging.getLogger("data_gateway.gateway")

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


_health_write_lock = threading.Lock()
