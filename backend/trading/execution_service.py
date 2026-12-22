"""Unified Multi-Broker Portfolio Sync, Risk Policy Management & Order Execution Service."""

from __future__ import annotations

# Explicit re-exports keep existing imports and runtime overrides on this module.
import csv as csv
import io as io
import json as json
import logging as logging
import math as math
import os as os
import socket as socket
import threading as threading
import time as time
import uuid as uuid
from contextlib import contextmanager as contextmanager
from datetime import datetime as datetime, timedelta as timedelta, timezone as timezone
from typing import (
    Any,
    Callable as Callable,
    Dict as Dict,
    Generator as Generator,
    List as List,
    Optional as Optional,
    Sequence as Sequence,
    Tuple as Tuple,
)

import httpx as httpx
from sqlalchemy import func as func
from sqlalchemy.exc import IntegrityError as IntegrityError

import database as database
from data_gateway.gateway import gateway as gateway
from data_gateway.symbols import (
    InvalidSymbolError as InvalidSymbolError,
    crypto_okx_inst_id as crypto_okx_inst_id,
    resolve_symbol_identity as resolve_symbol_identity,
)
from database import Base as Base, ensure_default_account as ensure_default_account
from models.trading import (
    AccountSnapshot as AccountSnapshot,
    BrokerAccount as BrokerAccount,
    ExecutionFill as ExecutionFill,
    ExecutionOrder as ExecutionOrder,
    ExecutorLease as ExecutorLease,
    ManualLedgerEvent as ManualLedgerEvent,
    RiskPolicy as RiskPolicy,
    StrategyPosition as StrategyPosition,
    TradeJournalNote as TradeJournalNote,
)
from observability.telemetry import (
    emit_structured_event as emit_structured_event,
    get_correlation_context as get_correlation_context,
    metrics_registry as metrics_registry,
    resolve_trace_id as resolve_trace_id,
)
from security.local_auth import (
    QuantPilotHttpError as QuantPilotHttpError,
    enforce_local_paper_account_scope as enforce_local_paper_account_scope,
    enforce_local_paper_kill_switch_payload as enforce_local_paper_kill_switch_payload,
    enforce_local_paper_order_scope as enforce_local_paper_order_scope,
    enforce_manual_imported_account_scope as enforce_manual_imported_account_scope,
    is_local_research_mode as is_local_research_mode,
)
from trading.brokers.base import (
    BaseBrokerAdapter as BaseBrokerAdapter,
    BrokerAdapterError as BrokerAdapterError,
    BrokerBalance as BrokerBalance,
    BrokerPosition as BrokerPosition,
    OrderRequest as OrderRequest,
    retry_readonly as retry_readonly,
)
from trading.brokers.registry import (
    BROKER_CATALOG as BROKER_CATALOG,
    create_broker_adapter as create_broker_adapter,
)
from trading.quantizer import quantize_order_quantity as quantize_order_quantity
from trading.risk_guard import (
    HARD_LIMIT_BOUNDS as HARD_LIMIT_BOUNDS,
    LIVE_UNLOCK_PHRASE as LIVE_UNLOCK_PHRASE,
    VALID_EXECUTION_MODES as VALID_EXECUTION_MODES,
    RiskGuard as RiskGuard,
    parse_whitelist as parse_whitelist,
)
from trading.vault import (
    mask_credentials_map as mask_credentials_map,
    sanitize_broker_error as sanitize_broker_error,
    vault as vault,
)

from .ledger import common as _common
from .ledger.accounts import (
    _invalidate_trading_accounts_cache as _invalidate_trading_accounts_cache,
    _sa_event as _sa_event,
    _trading_cache_model as _trading_cache_model,
    create_broker_account as create_broker_account,
    delete_broker_account as delete_broker_account,
    list_broker_accounts as list_broker_accounts,
    sync_broker_account as sync_broker_account,
    test_broker_account as test_broker_account,
    update_broker_account as update_broker_account,
)
from .ledger.common import (
    SessionLocal as SessionLocal,
    _build_adapter as _build_adapter,
    _classify_account_book as _classify_account_book,
    _ensure_defaults as _ensure_defaults,
    _iso_utc as _iso_utc,
    _oms_m4_schema_lock as _oms_m4_schema_lock,
    _parse_json as _parse_json,
    _utcnow_naive as _utcnow_naive,
    ensure_trading_tables as ensure_trading_tables,
    logger as logger,
    sa_inspect as sa_inspect,
    sa_text as sa_text,
    set_adapter_http_client_factory as set_adapter_http_client_factory,
)
from .ledger.execution import (
    _execute_order_row as _execute_order_row,
    cancel_execution_order as cancel_execution_order,
    expire_stale_pending_orders as expire_stale_pending_orders,
    list_execution_orders as list_execution_orders,
)
from .ledger.fills import (
    _apply_order_fill_delta_to_strategy_position as _apply_order_fill_delta_to_strategy_position,
    _fill_to_dict as _fill_to_dict,
    list_execution_fills as list_execution_fills,
    list_strategy_positions as list_strategy_positions,
    reconcile_execution_fills as reconcile_execution_fills,
    record_execution_fills as record_execution_fills,
    verify_execution_referential_integrity as verify_execution_referential_integrity,
)
from .ledger.leases import (
    _CLIENT_ORDER_LOCKS as _CLIENT_ORDER_LOCKS,
    _CLIENT_ORDER_LOCKS_GUARD as _CLIENT_ORDER_LOCKS_GUARD,
    _EXECUTOR_LEASE_EPOCH as _EXECUTOR_LEASE_EPOCH,
    _client_order_id_lock as _client_order_id_lock,
    _make_executor_owner_id as _make_executor_owner_id,
    acquire_executor_lease as acquire_executor_lease,
    executor_lease_guard as executor_lease_guard,
    get_executor_lease_status as get_executor_lease_status,
    release_executor_lease as release_executor_lease,
    renew_executor_lease as renew_executor_lease,
)
from .ledger.manual_import import (
    VALID_MANUAL_EVENT_TYPES as VALID_MANUAL_EVENT_TYPES,
    _insert_manual_row as _insert_manual_row,
    _normalize_csv_row as _normalize_csv_row,
    _normalize_manual_symbol as _normalize_manual_symbol,
    _parse_iso_datetime as _parse_iso_datetime,
    _parse_manual_csv_rows as _parse_manual_csv_rows,
    _parse_optional_float as _parse_optional_float,
    create_manual_ledger_account as create_manual_ledger_account,
    import_manual_ledger_csv as import_manual_ledger_csv,
    record_manual_trade_or_event as record_manual_trade_or_event,
)
from .ledger.manual_reconciliation import reconcile_manual_ledger_account as reconcile_manual_ledger_account
from .ledger.orders import (
    _submit_order_intent_impl as _submit_order_intent_impl,
    confirm_pending_order as confirm_pending_order,
    submit_order_intent as submit_order_intent,
)
from .ledger.policy import (
    get_risk_policy as get_risk_policy,
    set_kill_switch as set_kill_switch,
    unlock_live_auto as unlock_live_auto,
    update_risk_policy as update_risk_policy,
)
from .ledger.portfolio import get_aggregated_portfolio as get_aggregated_portfolio
from .ledger.pricing import (
    REFERENCE_PRICE_MAX_DEVIATION_RATIO as REFERENCE_PRICE_MAX_DEVIATION_RATIO,
    _estimate_20d_adv as _estimate_20d_adv,
    _load_account_risk_context as _load_account_risk_context,
    _resolve_authoritative_market_price as _resolve_authoritative_market_price,
    _resolve_mark_price as _resolve_mark_price,
)
from .ledger.reconciliation import (
    _extract_venue_fill_info as _extract_venue_fill_info,
    reconcile_account_orders as reconcile_account_orders,
    reconcile_open_orders as reconcile_open_orders,
)
from .ledger.serialization import (
    _safe_account_failure as _safe_account_failure,
    _serialize_account as _serialize_account,
    _serialize_order as _serialize_order,
    _serialize_policy as _serialize_policy,
    _serialize_snapshot as _serialize_snapshot,
)
from .ledger.snapshots import (
    _compute_snapshot_totals as _compute_snapshot_totals,
    _local_paper_snapshot_is_stale as _local_paper_snapshot_is_stale,
    _persist_snapshot as _persist_snapshot,
)
from .ledger.venue import (
    _find_frozen_unknown_orders as _find_frozen_unknown_orders,
    _is_unknown_outcome_exception as _is_unknown_outcome_exception,
    _normalize_okx_cl_ord_id as _normalize_okx_cl_ord_id,
    _query_venue_fills as _query_venue_fills,
    _query_venue_order as _query_venue_order,
)


def __getattr__(name: str) -> Any:
    # These values change when the database is rebound or the HTTP factory is set.
    if name in {"_ADAPTER_HTTP_CLIENT_FACTORY", "_oms_m4_ready_engine_id"}:
        return getattr(_common, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
