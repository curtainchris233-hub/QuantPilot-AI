"""QuantPilot AI 2.0 Workbench, Local Search, Market Discovery, Data Manager & Local Task Service.

100% offline-first service reading exclusively from:
  - Local partitioned float64 Parquet snapshots (`storage.local_market_store.LocalMarketStore`)
  - Local SQLite WAL tables (`database.SessionLocal` / `database.engine`)
  - Canonical indicator math (`quant_core.indicators`)
  - Tiered data quality capability contracts (`data_gateway.contracts`)
  - Local research job queue (`models.local_job.LocalResearchJob` & `jobs.runner`)

Design invariants:
  - Zero external network egress.
  - Zero subjective 3D/6D blended scores (objective causal Trend x Volatility Regime + rule matches only).
  - Warmup and missing data strictly represented as `None` (JSON `null`) or `UNAVAILABLE`, never fabricated.
  - All 9 canonical frontier themes strictly tagged `is_discovery_only=True`.
  - Strict per-book ledger isolation (`live_execution_locked_off=True`, `cross_book_sum_forbidden=True`).
"""

from __future__ import annotations

from datetime import datetime as datetime, timezone as timezone
import hashlib as hashlib
import json as json
import logging as logging
import math as math
from pathlib import Path as Path
import re as re
import threading as threading
import time as time
from typing import (
    Any as Any,
    Callable as Callable,
    Dict as Dict,
    List as List,
    Mapping as Mapping,
    Optional as Optional,
    Sequence as Sequence,
    Tuple as Tuple,
)
import uuid as uuid

from sqlalchemy import text as text
from sqlalchemy.orm import Session as Session

from data_gateway.contracts import get_provider_capability_catalog as get_provider_capability_catalog
from data_gateway.health import DataHealth as DataHealth
from data_gateway.symbols import (
    InvalidSymbolError as InvalidSymbolError,
    resolve_bar_instrument_meta as resolve_bar_instrument_meta,
    resolve_symbol_identity as resolve_symbol_identity,
)
from jobs.runner import (
    PROCESS_RUN_ID as PROCESS_RUN_ID,
    compute_frozen_input_sha256 as compute_frozen_input_sha256,
    local_job_manager as local_job_manager,
)
from models.local_job import LocalResearchJob as LocalResearchJob
from models.market_manifest import ParquetSnapshotManifest as ParquetSnapshotManifest
from services.status_cache import TtlStatusCache as TtlStatusCache
from storage.local_market_store import (
    LocalMarketStore as LocalMarketStore,
    local_market_store as local_market_store,
    normalize_snapshot_interval as normalize_snapshot_interval,
)

from _module_facade import link_exports as _link_exports
from services.workbench import (
    catalog as _catalog,
    search_index as _search_index,
    market_analysis as _market_analysis,
    local as _local,
    brief as _brief,
    discovery as _discovery,
    data_manager as _data_manager,
)

pd = _market_analysis.pd
qind = _market_analysis.qind
sa_inspect = _local.sa_inspect

DEFAULT_CORE_WATCH_UNIVERSE = _catalog.DEFAULT_CORE_WATCH_UNIVERSE
DISCOVERY_ONLY_NOTICE_ZH = _catalog.DISCOVERY_ONLY_NOTICE_ZH
CANONICAL_FRONTIER_THEMES = _catalog.CANONICAL_FRONTIER_THEMES
CANONICAL_THEME_BY_SLUG = _catalog.CANONICAL_THEME_BY_SLUG
CANONICAL_STRATEGY_FAMILIES = _catalog.CANONICAL_STRATEGY_FAMILIES
DESKTOP_NAVIGATION_COMMANDS = _catalog.DESKTOP_NAVIGATION_COMMANDS
INSTRUMENT_METADATA = _catalog.INSTRUMENT_METADATA
SYMBOL_TO_THEMES = _catalog.SYMBOL_TO_THEMES
_theme = _catalog._theme
_slug = _catalog._slug
_sym = _catalog._sym
_MARKET_FILTER_ALIASES = _catalog._MARKET_FILTER_ALIASES
_REGIME_LABELS_ZH = _catalog._REGIME_LABELS_ZH
_PRIORITY_ORDER = _catalog._PRIORITY_ORDER
_CANCELLABLE_STATUSES = _catalog._CANCELLABLE_STATUSES
_TERMINAL_STATUSES = _catalog._TERMINAL_STATUSES
_SCAN_COLUMNS = _catalog._SCAN_COLUMNS

FTS5_TABLE_NAME = _search_index.FTS5_TABLE_NAME
FTS5_CREATE_TABLE_SQL = _search_index.FTS5_CREATE_TABLE_SQL
_CJK_CHAR_RE = _search_index._CJK_CHAR_RE
_FTS5_TOKEN_RE = _search_index._FTS5_TOKEN_RE
_FTS5_STATE_LOCK = _search_index._FTS5_STATE_LOCK
_FTS5_SYNC_STATE = _search_index._FTS5_SYNC_STATE
_contains_cjk = _search_index._contains_cjk
_build_fts5_match_expr = _search_index._build_fts5_match_expr
_exec_sqlite = _search_index._exec_sqlite
_exec_sqlite_many = _search_index._exec_sqlite_many
_sqlite_fts5_supported = _search_index._sqlite_fts5_supported
_sqlite_table_exists = _search_index._sqlite_table_exists
_fts5_conn_cache_key = _search_index._fts5_conn_cache_key
_extract_fts5_rows = _search_index._extract_fts5_rows
_compute_fts5_docs_fingerprint = _search_index._compute_fts5_docs_fingerprint
_ensure_and_sync_fts5_index = _search_index._ensure_and_sync_fts5_index
_query_fts5_matches = _search_index._query_fts5_matches
get_fts5_status = _search_index.get_fts5_status

_utc_iso_now = _market_analysis._utc_iso_now
_finite_float = _market_analysis._finite_float
_last_finite = _market_analysis._last_finite
_normalize_market_filter = _market_analysis._normalize_market_filter
_infer_instrument_info = _market_analysis._infer_instrument_info
_classify_regime_from_frame = _market_analysis._classify_regime_from_frame
_analyze_closed_bars = _market_analysis._analyze_closed_bars

V2WorkbenchService = _local.V2WorkbenchService
_default_service = _local._default_service
get_v2_workbench_service = _local.get_v2_workbench_service

logger = logging.getLogger(__name__)

__all__ = [
    "CANONICAL_FRONTIER_THEMES",
    "CANONICAL_STRATEGY_FAMILIES",
    "DEFAULT_CORE_WATCH_UNIVERSE",
    "DESKTOP_NAVIGATION_COMMANDS",
    "V2WorkbenchService",
    "get_v2_workbench_service",
]

_link_exports(__name__, _catalog, _search_index, _market_analysis, _local, _brief, _discovery, _data_manager)
