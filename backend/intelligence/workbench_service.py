"""Personal Multi-Market Workbench Service.

Provides:
- Persisted personal multi-market watchlist (`app_settings.personal_watchlist`)
  covering US, HK, and A-Share tickers with strict symbol normalization.
- Pure local `ZoneInfo` trading-session clocks (US / HK / CN) with zero network latency.
- Cross-market global pulse (US, HK, A-Share, Macro bellwethers) preserving
  Phase 1 VIX honesty and explicit UPPERCASE `QualityStatus`.
- Real watchlist movers/anomaly radar and upcoming earnings countdown strictly
  sourced from live quotes & persisted fundamentals (never fabricated).
"""

from __future__ import annotations

import copy as copy
import hashlib as hashlib
import json as json
import logging as logging
import math as math
import threading as threading
import time as time
from concurrent.futures import ThreadPoolExecutor as ThreadPoolExecutor
from datetime import datetime as datetime, time as _dt_time, timezone as timezone
from pathlib import Path as Path
from typing import Any as Any, Dict as Dict, List as List, Optional as Optional, Tuple as Tuple
from zoneinfo import ZoneInfo as ZoneInfo

from sqlalchemy import event as event, text as text

import database as database
from data_gateway.gateway import gateway as gateway
from data_gateway.quality import QualityStatus as QualityStatus
from data_gateway.symbols import (
    InvalidSymbolError as InvalidSymbolError,
    has_disallowed_control_or_whitespace as has_disallowed_control_or_whitespace,
    resolve_symbol_identity as resolve_symbol_identity,
)
from database import (
    SessionLocal as SessionLocal,
    ensure_intelligence_tables as ensure_intelligence_tables,
    ensure_market_tables as ensure_market_tables,
)
from models.market import FundamentalSnapshotRecord as FundamentalSnapshotRecord
from models.setting import AppSetting as AppSetting
from models.trade import PortfolioHolding as PortfolioHolding

from _module_facade import link_exports as _link_exports
from services.workbench import (
    watchlist_catalog as _watchlist_catalog,
    watchlist as _watchlist,
    groups as _groups,
    import_parser as _import_parser,
    import_plan as _import_plan,
    import_runs as _import_runs,
    pulse as _pulse,
)

dt_time = _dt_time

WATCHLIST_ROW_KEY = _watchlist_catalog.WATCHLIST_ROW_KEY
MAX_WATCHLIST_ITEMS = _watchlist_catalog.MAX_WATCHLIST_ITEMS
MAX_WATCHLIST_GROUPS = _watchlist_catalog.MAX_WATCHLIST_GROUPS
MAX_GROUP_SYMBOLS = _watchlist_catalog.MAX_GROUP_SYMBOLS
MAX_PULSE_LIVE_QUOTES = _watchlist_catalog.MAX_PULSE_LIVE_QUOTES
_FALLBACK_STARTER_WATCHLIST = _watchlist_catalog._FALLBACK_STARTER_WATCHLIST
_FALLBACK_STARTER_GROUPS = _watchlist_catalog._FALLBACK_STARTER_GROUPS
_load_default_watchlist_catalog = _watchlist_catalog._load_default_watchlist_catalog
DEFAULT_STARTER_WATCHLIST = _watchlist_catalog.DEFAULT_STARTER_WATCHLIST
DEFAULT_STARTER_GROUPS = _watchlist_catalog.DEFAULT_STARTER_GROUPS
BUILTIN_DEFAULT_GROUP_IDS = _watchlist_catalog.BUILTIN_DEFAULT_GROUP_IDS
_DEFAULT_NAME_BY_SYMBOL = _watchlist_catalog._DEFAULT_NAME_BY_SYMBOL
PULSE_BENCHMARKS = _watchlist_catalog.PULSE_BENCHMARKS
CRYPTO_PULSE_BENCHMARKS = _watchlist_catalog.CRYPTO_PULSE_BENCHMARKS
_default_group_for_market = _watchlist_catalog._default_group_for_market
_WATCHLIST_PROVENANCE_FIELDS = _watchlist_catalog._WATCHLIST_PROVENANCE_FIELDS
_PENDING_IMPORT_STATUSES = _watchlist_catalog._PENDING_IMPORT_STATUSES
_SOURCE_MARKET_PROFILES = _watchlist_catalog._SOURCE_MARKET_PROFILES
_MAPPING_STATUS_PENDING_REASON = _watchlist_catalog._MAPPING_STATUS_PENDING_REASON
_SOURCE_MARKET_LABEL_ZH = _watchlist_catalog._SOURCE_MARKET_LABEL_ZH
_clean_provenance_value = _watchlist_catalog._clean_provenance_value
_copy_provenance_fields = _watchlist_catalog._copy_provenance_fields
_looks_like_pending_entry = _watchlist_catalog._looks_like_pending_entry
_pending_reason_zh = _watchlist_catalog._pending_reason_zh
_normalize_pending_watchlist_entry = _watchlist_catalog._normalize_pending_watchlist_entry
_normalize_watchlist_entry = _watchlist_catalog._normalize_watchlist_entry

_load_watchlist_state = _watchlist._load_watchlist_state
_WATCHLIST_CACHE_TTL_SECONDS = _watchlist._WATCHLIST_CACHE_TTL_SECONDS
PULSE_WATCHLIST_WINDOW_LIMIT = _watchlist.PULSE_WATCHLIST_WINDOW_LIMIT
PULSE_WATCHLIST_HARD_CAP = _watchlist.PULSE_WATCHLIST_HARD_CAP
_watchlist_cache_lock = _watchlist._watchlist_cache_lock
_watchlist_cache = _watchlist._watchlist_cache
_watchlist_cache_key = _watchlist._watchlist_cache_key
invalidate_watchlist_cache = _watchlist.invalidate_watchlist_cache
_on_watchlist_setting_mutated = _watchlist._on_watchlist_setting_mutated
_on_holding_mutated = _watchlist._on_holding_mutated
_normalize_raw_watchlist_entries = _watchlist._normalize_raw_watchlist_entries
_load_watchlist_pg_projected_slice = _watchlist._load_watchlist_pg_projected_slice
get_watchlist_page = _watchlist.get_watchlist_page
get_watchlist = _watchlist.get_watchlist
_persist_watchlist = _watchlist._persist_watchlist
replace_watchlist = _watchlist.replace_watchlist
add_watchlist_item = _watchlist.add_watchlist_item
remove_watchlist_item = _watchlist.remove_watchlist_item

WATCHLIST_GROUPS_ROW_KEY = _groups.WATCHLIST_GROUPS_ROW_KEY
_slugify_group_id = _groups._slugify_group_id
_normalize_group_record = _groups._normalize_group_record
_load_groups_state = _groups._load_groups_state
_load_custom_groups_raw = _groups._load_custom_groups_raw
_persist_custom_groups = _groups._persist_custom_groups
list_watchlist_groups = _groups.list_watchlist_groups
create_watchlist_group = _groups.create_watchlist_group
delete_watchlist_group = _groups.delete_watchlist_group
add_symbol_to_group = _groups.add_symbol_to_group
remove_symbol_from_group = _groups.remove_symbol_from_group
merge_default_watchlist_catalog = _groups.merge_default_watchlist_catalog

WATCHLIST_IMPORT_RUNS_INDEX_KEY = _import_parser.WATCHLIST_IMPORT_RUNS_INDEX_KEY
WATCHLIST_IMPORT_RUN_KEY_PREFIX = _import_parser.WATCHLIST_IMPORT_RUN_KEY_PREFIX
MAX_WATCHLIST_IMPORT_RUNS = _import_parser.MAX_WATCHLIST_IMPORT_RUNS
DEFAULT_WATCHLIST_IMPORT_BATCH_SIZE = _import_parser.DEFAULT_WATCHLIST_IMPORT_BATCH_SIZE
MIN_WATCHLIST_IMPORT_BATCH_SIZE = _import_parser.MIN_WATCHLIST_IMPORT_BATCH_SIZE
MAX_WATCHLIST_IMPORT_BATCH_SIZE = _import_parser.MAX_WATCHLIST_IMPORT_BATCH_SIZE
_SUPPORTED_SOURCE_MARKETS = _import_parser._SUPPORTED_SOURCE_MARKETS
_UNSUPPORTED_INSTRUMENT_TYPES = _import_parser._UNSUPPORTED_INSTRUMENT_TYPES
_UNSUPPORTED_MAPPING_STATUSES = _import_parser._UNSUPPORTED_MAPPING_STATUSES
IMPORT_STATUS_NEW = _import_parser.IMPORT_STATUS_NEW
IMPORT_STATUS_EXISTS = _import_parser.IMPORT_STATUS_EXISTS
IMPORT_STATUS_UNRESOLVED = _import_parser.IMPORT_STATUS_UNRESOLVED
IMPORT_STATUS_PENDING_QUOTE = _import_parser.IMPORT_STATUS_PENDING_QUOTE
IMPORT_STATUS_INVALID = _import_parser.IMPORT_STATUS_INVALID
IMPORT_STATUS_DUPLICATE = _import_parser.IMPORT_STATUS_DUPLICATE
_WATCHLIST_IMPORT_LOCK = _import_parser._WATCHLIST_IMPORT_LOCK
WatchlistImportError = _import_parser.WatchlistImportError
_new_import_counts = _import_parser._new_import_counts
_bump_import_counts = _import_parser._bump_import_counts
_clamp_import_batch_size = _import_parser._clamp_import_batch_size
_clean_import_text = _import_parser._clean_import_text
_clean_import_names = _import_parser._clean_import_names
_as_import_float = _import_parser._as_import_float
_as_import_int = _import_parser._as_import_int
_canonical_sha256 = _import_parser._canonical_sha256
_resolve_import_hashes = _import_parser._resolve_import_hashes
_source_identity_key = _import_parser._source_identity_key
_watchlist_identity_indexes = _import_parser._watchlist_identity_indexes
parse_longbridge_watchlist_csv = _import_parser.parse_longbridge_watchlist_csv
_xlsx_col_ref_to_idx = _import_parser._xlsx_col_ref_to_idx
parse_longbridge_watchlist_xlsx_bytes = _import_parser.parse_longbridge_watchlist_xlsx_bytes
_normalize_import_payload = _import_parser._normalize_import_payload
_validate_import_source = _import_parser._validate_import_source

_build_import_group_plan = _import_plan._build_import_group_plan
_build_import_plan = _import_plan._build_import_plan

_setting_row = _import_runs._setting_row
_upsert_setting_row = _import_runs._upsert_setting_row
_read_import_runs_index = _import_runs._read_import_runs_index
_prune_import_run_rows = _import_runs._prune_import_run_rows
_new_import_run_id = _import_runs._new_import_run_id
_import_run_summary = _import_runs._import_run_summary
_record_failed_import_run = _import_runs._record_failed_import_run
preview_watchlist_import = _import_runs.preview_watchlist_import
import_watchlist_from_payload = _import_runs.import_watchlist_from_payload
list_watchlist_import_runs = _import_runs.list_watchlist_import_runs
get_watchlist_import_run = _import_runs.get_watchlist_import_run

get_market_sessions = _pulse.get_market_sessions
_split_workbench_sessions = _pulse._split_workbench_sessions
warmup_workbench_quotes = _pulse.warmup_workbench_quotes
_usable_price = _pulse._usable_price
_usable_change = _pulse._usable_change
_load_holding_map = _pulse._load_holding_map
_load_earnings_radar = _pulse._load_earnings_radar
_load_pulse_pg_single_roundtrip = _pulse._load_pulse_pg_single_roundtrip
_load_pulse_db_bundle = _pulse._load_pulse_db_bundle
get_workbench_pulse = _pulse.get_workbench_pulse

logger = logging.getLogger(__name__)

_link_exports(__name__, _watchlist_catalog, _watchlist, _groups, _import_parser, _import_plan, _import_runs, _pulse)
