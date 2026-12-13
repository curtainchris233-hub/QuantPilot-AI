"""Unified Multi-Broker Portfolio Sync, Risk Policy Management & Order Execution Service."""

from __future__ import annotations

import csv
import io
import json
import logging
import math
import os
import socket
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Generator, List, Optional, Sequence, Tuple

import httpx
from sqlalchemy import func, inspect as sa_inspect, text as sa_text
from sqlalchemy.exc import IntegrityError

import database
from security.local_auth import (
    QuantPilotHttpError,
    enforce_local_paper_account_scope,
    enforce_local_paper_kill_switch_payload,
    enforce_local_paper_order_scope,
    enforce_manual_imported_account_scope,
    is_local_research_mode,
)
from data_gateway.gateway import gateway
from data_gateway.symbols import InvalidSymbolError, crypto_okx_inst_id, resolve_symbol_identity
from database import Base, ensure_default_account
from models.trading import (
    AccountSnapshot,
    BrokerAccount,
    ExecutionFill,
    ExecutionOrder,
    ExecutorLease,
    ManualLedgerEvent,
    RiskPolicy,
    StrategyPosition,
    TradeJournalNote,
)
from observability.telemetry import (
    emit_structured_event,
    get_correlation_context,
    metrics_registry,
    resolve_trace_id,
)
from trading.brokers.base import (
    BaseBrokerAdapter,
    BrokerAdapterError,
    BrokerBalance,
    BrokerPosition,
    OrderRequest,
    retry_readonly,
)
from trading.brokers.registry import BROKER_CATALOG, create_broker_adapter
from trading.quantizer import quantize_order_quantity
from trading.risk_guard import (
    HARD_LIMIT_BOUNDS,
    LIVE_UNLOCK_PHRASE,
    VALID_EXECUTION_MODES,
    RiskGuard,
    parse_whitelist,
)
from trading.vault import mask_credentials_map, sanitize_broker_error, vault

logger = logging.getLogger(__name__)

# Optional test-injection hook for custom httpx.Client per broker
_ADAPTER_HTTP_CLIENT_FACTORY: Optional[Callable[[BrokerAccount], Optional[httpx.Client]]] = None
_oms_m4_schema_lock = threading.Lock()
_oms_m4_ready_engine_id: Optional[int] = None
_EXECUTOR_LEASE_EPOCH = datetime(1970, 1, 1, 0, 0, 0)
_CLIENT_ORDER_LOCKS_GUARD = threading.Lock()
_CLIENT_ORDER_LOCKS: Dict[str, threading.Lock] = {}


@contextmanager
def _client_order_id_lock(client_order_id: str) -> Generator[None, None, None]:
    """Serialize concurrent retries sharing the exact same `client_order_id` without blocking distinct orders."""
    with _CLIENT_ORDER_LOCKS_GUARD:
        if len(_CLIENT_ORDER_LOCKS) > 2048:
            idle_keys = [k for k, lk in _CLIENT_ORDER_LOCKS.items() if not lk.locked()]
            for k in idle_keys[:1024]:
                _CLIENT_ORDER_LOCKS.pop(k, None)
        lk = _CLIENT_ORDER_LOCKS.get(client_order_id)
        if lk is None:
            lk = threading.Lock()
            _CLIENT_ORDER_LOCKS[client_order_id] = lk
    with lk:
        yield


def SessionLocal():
    """Dynamic proxy to database.SessionLocal() so engine rebinds always apply."""
    return database.SessionLocal()


def ensure_trading_tables(target_engine=None) -> None:
    """Ensure core trading tables plus M4 `execution_fills` and `executor_leases` tables exist."""
    global _oms_m4_ready_engine_id
    eng = target_engine or database.engine
    if target_engine is None and _oms_m4_ready_engine_id == id(eng):
        return
    with _oms_m4_schema_lock:
        if target_engine is None and _oms_m4_ready_engine_id == id(eng):
            return
        database.ensure_trading_tables(eng)
        Base.metadata.create_all(
            bind=eng,
            tables=[
                ExecutionFill.__table__,
                ExecutorLease.__table__,
                ManualLedgerEvent.__table__,
                TradeJournalNote.__table__,
            ],
        )
        # S3-C1 migration: existing DBs (real lake) predate the orphan isolation column.
        try:
            insp = sa_inspect(eng)
            if "execution_fills" in insp.get_table_names():
                cols = {c["name"] for c in insp.get_columns("execution_fills")}
                if "orphan_reason" not in cols:
                    with eng.begin() as conn:
                        conn.execute(sa_text("ALTER TABLE execution_fills ADD COLUMN orphan_reason VARCHAR(64)"))
        except Exception:  # pragma: no cover - non-fatal; queries keep working without the marker
            logger.warning("execution_fills.orphan_reason migration skipped", exc_info=True)
        if target_engine is None:
            _oms_m4_ready_engine_id = id(eng)


def set_adapter_http_client_factory(
    factory: Optional[Callable[[BrokerAccount], Optional[httpx.Client]]],
) -> None:
    """Test seam allowing deterministic offline httpx.MockTransport injection."""
    global _ADAPTER_HTTP_CLIENT_FACTORY
    _ADAPTER_HTTP_CLIENT_FACTORY = factory


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).isoformat()


def _parse_json(raw: Optional[str], fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def _make_executor_owner_id(prefix: str = "oms") -> str:
    host = socket.gethostname()[:32] or "host"
    return f"{prefix}:{host}:{os.getpid()}:{uuid.uuid4().hex[:8]}"


# ------------------------------------------------------------------
# Database Single-Executor Lease with Monotonic Fencing Token (T01 / F22)
# ------------------------------------------------------------------


def get_executor_lease_status(lease_key: str, target_engine=None) -> Optional[Dict[str, Any]]:
    eng = target_engine or database.engine
    ensure_trading_tables(eng)
    now_dt = _utcnow_naive()
    with eng.connect() as conn:
        row = conn.execute(
            sa_text(
                "SELECT lease_key, owner_id, fencing_token, acquired_at, heartbeat_at, expires_at "
                "FROM executor_leases WHERE lease_key = :key"
            ),
            {"key": lease_key},
        ).mappings().first()
    if not row:
        return None
    exp_raw = row["expires_at"]
    active = False
    if isinstance(exp_raw, datetime):
        active = exp_raw > now_dt
    elif isinstance(exp_raw, str):
        try:
            active = datetime.fromisoformat(exp_raw.replace("Z", "+00:00")).replace(tzinfo=None) > now_dt
        except Exception:
            active = False
    return {
        "lease_key": row["lease_key"],
        "owner_id": row["owner_id"],
        "fencing_token": int(row["fencing_token"] or 0),
        "acquired_at": str(row["acquired_at"]) if row["acquired_at"] else None,
        "heartbeat_at": str(row["heartbeat_at"]) if row["heartbeat_at"] else None,
        "expires_at": str(row["expires_at"]) if row["expires_at"] else None,
        "active": active,
    }


def acquire_executor_lease(
    lease_key: str,
    *,
    owner_id: Optional[str] = None,
    ttl_seconds: int = 30,
    force: bool = False,
    target_engine=None,
    now_override: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Atomically claim a single-executor DB lease and increment its monotonic fencing token."""
    eng = target_engine or database.engine
    ensure_trading_tables(eng)
    eff_owner = (owner_id or "").strip() or _make_executor_owner_id()
    ttl = max(1, int(ttl_seconds or 30))
    now_dt = (
        now_override.astimezone(timezone.utc).replace(tzinfo=None)
        if (now_override is not None and now_override.tzinfo is not None)
        else (now_override or _utcnow_naive())
    )
    exp_dt = now_dt + timedelta(seconds=ttl)
    is_pg = getattr(eng.dialect, "name", "") == "postgresql"

    seed_sql = (
        "INSERT INTO executor_leases (lease_key, owner_id, fencing_token, acquired_at, heartbeat_at, expires_at) "
        "VALUES (:key, '', 0, :epoch, :epoch, :epoch) "
        "ON CONFLICT (lease_key) DO NOTHING"
        if is_pg
        else "INSERT OR IGNORE INTO executor_leases (lease_key, owner_id, fencing_token, acquired_at, heartbeat_at, expires_at) "
        "VALUES (:key, '', 0, :epoch, :epoch, :epoch)"
    )
    update_sql = (
        "UPDATE executor_leases "
        "SET owner_id = :owner, fencing_token = fencing_token + 1, "
        "    acquired_at = :now, heartbeat_at = :now, expires_at = :exp "
        "WHERE lease_key = :key "
        "AND (:force = 1 OR expires_at <= :now OR owner_id = :owner)"
    )

    with eng.begin() as conn:
        conn.execute(sa_text(seed_sql), {"key": lease_key, "epoch": _EXECUTOR_LEASE_EPOCH})
        res = conn.execute(
            sa_text(update_sql),
            {
                "key": lease_key,
                "owner": eff_owner,
                "now": now_dt,
                "exp": exp_dt,
                "force": 1 if force else 0,
            },
        )
        acquired = (res.rowcount or 0) == 1
        token_val = 0
        if acquired:
            tok_row = conn.execute(
                sa_text("SELECT fencing_token FROM executor_leases WHERE lease_key = :key"),
                {"key": lease_key},
            ).first()
            token_val = int(tok_row[0]) if tok_row else 1

    holder = None if acquired else get_executor_lease_status(lease_key, target_engine=eng)
    return {
        "acquired": acquired,
        "lease_key": lease_key,
        "owner_id": eff_owner,
        "fencing_token": token_val if acquired else 0,
        "expires_at": exp_dt.isoformat() + "Z",
        "holder": holder,
    }


def renew_executor_lease(
    lease_key: str,
    owner_id: str,
    *,
    ttl_seconds: int = 30,
    target_engine=None,
    now_override: Optional[datetime] = None,
) -> bool:
    """Renew an active single-executor lease iff still held by `owner_id`."""
    eng = target_engine or database.engine
    ensure_trading_tables(eng)
    now_dt = (
        now_override.astimezone(timezone.utc).replace(tzinfo=None)
        if (now_override is not None and now_override.tzinfo is not None)
        else (now_override or _utcnow_naive())
    )
    exp_dt = now_dt + timedelta(seconds=max(1, int(ttl_seconds or 30)))
    with eng.begin() as conn:
        res = conn.execute(
            sa_text(
                "UPDATE executor_leases SET heartbeat_at = :now, expires_at = :exp "
                "WHERE lease_key = :key AND owner_id = :owner"
            ),
            {"key": lease_key, "owner": owner_id, "now": now_dt, "exp": exp_dt},
        )
        return (res.rowcount or 0) == 1


def release_executor_lease(lease_key: str, owner_id: str, target_engine=None) -> bool:
    """Release `lease_key` immediately iff still held by `owner_id`."""
    eng = target_engine or database.engine
    ensure_trading_tables(eng)
    with eng.begin() as conn:
        res = conn.execute(
            sa_text(
                "UPDATE executor_leases SET expires_at = :epoch "
                "WHERE lease_key = :key AND owner_id = :owner"
            ),
            {"key": lease_key, "owner": owner_id, "epoch": _EXECUTOR_LEASE_EPOCH},
        )
        return (res.rowcount or 0) == 1


@contextmanager
def executor_lease_guard(
    lease_key: str,
    *,
    owner_id: Optional[str] = None,
    ttl_seconds: int = 30,
    force: bool = False,
    wait_seconds: float = 0.0,
) -> Generator[Dict[str, Any], None, None]:
    """Acquire and automatically release a DB-backed single-executor lease."""
    deadline = time.monotonic() + max(0.0, float(wait_seconds or 0.0))
    claim = acquire_executor_lease(lease_key, owner_id=owner_id, ttl_seconds=ttl_seconds, force=force)
    while not claim["acquired"] and time.monotonic() < deadline:
        time.sleep(0.025)
        claim = acquire_executor_lease(lease_key, owner_id=owner_id, ttl_seconds=ttl_seconds, force=force)
    try:
        yield claim
    finally:
        if claim.get("acquired"):
            try:
                release_executor_lease(lease_key, claim["owner_id"])
            except Exception as exc:
                logger.warning("Failed to release executor lease %s: %s", lease_key, type(exc).__name__)


# ------------------------------------------------------------------
# Freeze-on-Unknown, Fill Deduplication & Venue Query Helpers (T01 / F22)
# ------------------------------------------------------------------


def _is_unknown_outcome_exception(exc: Exception) -> bool:
    """Classify ambiguous transport/timeout failures that MUST freeze the order as UNKNOWN_OUTCOME (HZ-08)."""
    ambiguous_types = (
        httpx.TimeoutException,
        httpx.ReadError,
        httpx.RemoteProtocolError,
        httpx.WriteError,
        TimeoutError,
        ConnectionResetError,
        BrokenPipeError,
    )
    if isinstance(exc, ambiguous_types) or isinstance(exc.__cause__, ambiguous_types):
        return True
    if isinstance(exc, BrokerAdapterError):
        code_u = str(exc.code or "").upper()
        if code_u in (
            "OKX_ORDER_REJECTED",
            "OKX_API_ERROR",
            "MISSING_CREDENTIALS",
            "MISSING_SYMBOL",
            "OKX_CANCEL_FAILED",
            "BINANCE_API_ERROR",
        ) or code_u.endswith(("_400", "_401", "_403", "_404", "_422")):
            return False
        if code_u in (
            "OKX_NETWORK_ERROR",
            "BINANCE_NETWORK_ERROR",
            "NETWORK_ERROR",
            "UPSTREAM_5XX",
            "TIMEOUT",
            "UNKNOWN_OUTCOME",
        ) or code_u.endswith(("_NETWORK_ERROR", "_502", "_503", "_504")):
            return True
    msg_l = str(exc or "").lower()
    return any(
        tok in msg_l
        for tok in (
            "timeout",
            "timed out",
            "readtimeout",
            "connecttimeout",
            "writetimeout",
            "pooltimeout",
            "remoteprotocolerror",
            "connection reset",
            "broken pipe",
            "http 502",
            "http 503",
            "http 504",
        )
    )


def _find_frozen_unknown_orders(db, account_id: int, symbol: str) -> List[ExecutionOrder]:
    """Return any unresolved UNKNOWN_OUTCOME orders freezing new submissions for (account_id, symbol)."""
    return (
        db.query(ExecutionOrder)
        .filter(
            ExecutionOrder.account_id == int(account_id),
            ExecutionOrder.symbol == str(symbol).strip().upper(),
            ExecutionOrder.status == "UNKNOWN_OUTCOME",
        )
        .order_by(ExecutionOrder.id.asc())
        .all()
    )


def _normalize_okx_cl_ord_id(client_order_id: Optional[str]) -> str:
    return "".join(ch for ch in str(client_order_id or "") if ch.isalnum())[:32]


def _query_venue_order(adapter: Any, ord_row: ExecutionOrder) -> Optional[Dict[str, Any]]:
    """Query authoritative order state from venue by broker_order_id or client_order_id."""
    if hasattr(adapter, "fetch_order"):
        try:
            res = adapter.fetch_order(
                broker_order_id=ord_row.broker_order_id,
                client_order_id=ord_row.client_order_id,
                symbol=ord_row.symbol,
            )
            if isinstance(res, dict):
                return res
        except Exception:
            return None

    if getattr(adapter, "broker_id", "") == "okx" and hasattr(adapter, "_request"):
        inst_id = crypto_okx_inst_id(ord_row.symbol)
        cl_id = _normalize_okx_cl_ord_id(ord_row.client_order_id)
        params: Dict[str, str] = {"instId": inst_id}
        if ord_row.broker_order_id:
            params["ordId"] = str(ord_row.broker_order_id)
        elif cl_id:
            params["clOrdId"] = cl_id
        else:
            return None
        try:
            payload = adapter._request("GET", "/api/v5/trade/order", params=params)
            rows = payload.get("data") or []
            if not rows:
                return {"_not_found": True}
            r = rows[0]
            return {
                "broker_order_id": str(r.get("ordId") or ""),
                "client_order_id": str(r.get("clOrdId") or ""),
                "state": str(r.get("state") or "").lower(),
                "filled_qty": float(r.get("accFillSz") or 0.0),
                "filled_avg_price": float(r.get("avgPx") or 0.0) if float(r.get("avgPx") or 0.0) > 0 else None,
                "quantity": float(r.get("sz") or 0.0),
                "raw": r,
            }
        except BrokerAdapterError as exc:
            msg = str(exc)
            if "51603" in msg or "does not exist" in msg.lower():
                return {"_not_found": True}
            return None
        except Exception:
            return None
    return None


def _query_venue_fills(adapter: Any, ord_row: ExecutionOrder) -> List[Dict[str, Any]]:
    """Query individual venue fills for an order so `ExecutionFill` can deduplicate by `venue_fill_id`."""
    if hasattr(adapter, "fetch_order_fills"):
        try:
            rows = adapter.fetch_order_fills(
                broker_order_id=ord_row.broker_order_id,
                client_order_id=ord_row.client_order_id,
                symbol=ord_row.symbol,
            )
            return [r for r in (rows or []) if isinstance(r, dict)]
        except Exception:
            return []

    if getattr(adapter, "broker_id", "") == "okx" and hasattr(adapter, "_request"):
        params: Dict[str, str] = {"instType": "SPOT"}
        if ord_row.broker_order_id:
            params["ordId"] = str(ord_row.broker_order_id)
        try:
            payload = adapter._request("GET", "/api/v5/trade/fills", params=params)
            raw_rows = payload.get("data") or []
        except Exception:
            return []

        norm_cl = _normalize_okx_cl_ord_id(ord_row.client_order_id)
        out: List[Dict[str, Any]] = []
        for r in raw_rows:
            if not isinstance(r, dict):
                continue
            r_ord_id = str(r.get("ordId") or "")
            r_cl_id = str(r.get("clOrdId") or "")
            if ord_row.broker_order_id and r_ord_id and r_ord_id != str(ord_row.broker_order_id):
                continue
            if not ord_row.broker_order_id and norm_cl and r_cl_id and r_cl_id != norm_cl:
                continue
            vf_id = str(r.get("tradeId") or r.get("fillId") or r.get("billId") or "").strip()
            if not vf_id:
                continue
            try:
                f_qty = float(r.get("fillSz") or r.get("fill_qty") or 0.0)
                f_px = float(r.get("fillPx") or r.get("fill_price") or 0.0)
                f_fee = abs(float(r.get("fee") or 0.0))
            except (TypeError, ValueError):
                continue
            if f_qty <= 0:
                continue
            out.append(
                {
                    "venue_fill_id": vf_id,
                    "broker_order_id": r_ord_id or ord_row.broker_order_id,
                    "client_order_id": r_cl_id or ord_row.client_order_id,
                    "fill_qty": f_qty,
                    "fill_price": f_px,
                    "fee": f_fee,
                    "fee_currency": str(r.get("feeCcy") or ord_row.currency or "USDT"),
                    "ts": r.get("ts"),
                    "raw": r,
                }
            )
        return out
    return []


def record_execution_fills(
    db,
    order_row: ExecutionOrder,
    fills: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Insert venue fills into `execution_fills` deduplicated strictly by unique `venue_fill_id`."""
    inserted = 0
    deduped = 0
    for f in fills or []:
        vf_id = str(f.get("venue_fill_id") or f.get("tradeId") or f.get("fillId") or "").strip()[:128]
        if not vf_id:
            continue
        try:
            f_qty = float(f.get("fill_qty") or f.get("fillSz") or 0.0)
            f_px = float(f.get("fill_price") or f.get("fillPx") or order_row.filled_avg_price or order_row.limit_price or order_row.reference_price or 0.0)
            f_fee = abs(float(f.get("fee") or 0.0))
        except (TypeError, ValueError):
            continue
        if f_qty <= 0:
            continue

        existing_fill = (
            db.query(ExecutionFill)
            .filter_by(account_id=order_row.account_id, venue_fill_id=vf_id)
            .first()
        )
        if existing_fill is not None:
            deduped += 1
            metrics_registry.increment(
                "trading",
                "oms_fills_deduped_total",
                1.0,
                labels={"broker": order_row.broker, "environment": order_row.environment},
            )
            continue

        filled_dt = _utcnow_naive()
        raw_ts = f.get("ts")
        if raw_ts is not None:
            try:
                ts_num = float(raw_ts)
                if ts_num > 1e11:
                    ts_num /= 1000.0
                filled_dt = datetime.fromtimestamp(ts_num, tz=timezone.utc).replace(tzinfo=None)
            except Exception:
                pass

        fill_row = ExecutionFill(
            order_id=order_row.id,
            account_id=order_row.account_id,
            broker=order_row.broker,
            client_order_id=order_row.client_order_id,
            broker_order_id=str(f.get("broker_order_id") or order_row.broker_order_id or "") or None,
            venue_fill_id=vf_id,
            symbol=order_row.symbol.upper(),
            side=order_row.side.upper(),
            fill_qty=round(f_qty, 8),
            fill_price=round(f_px, 8),
            fee=round(f_fee, 8),
            fee_currency=str(f.get("fee_currency") or order_row.currency or "USD")[:16],
            filled_at=filled_dt,
            raw_json=json.dumps(f.get("raw") or f, ensure_ascii=False)[:1000],
        )
        try:
            with db.begin_nested():
                db.add(fill_row)
                db.flush()
            inserted += 1
        except IntegrityError:
            deduped += 1
            metrics_registry.increment(
                "trading",
                "oms_fills_deduped_total",
                1.0,
                labels={"broker": order_row.broker, "environment": order_row.environment},
            )

    all_fills = (
        db.query(ExecutionFill)
        .filter_by(order_id=order_row.id, client_order_id=order_row.client_order_id)
        .all()
    )
    if all_fills:
        expected_qty = max(0.0, float(order_row.quantity or 0.0))
        sum_qty = sum(float(r.fill_qty or 0.0) for r in all_fills)
        sum_notional = sum(float(r.fill_qty or 0.0) * float(r.fill_price or 0.0) for r in all_fills)
        sum_fee = sum(float(r.fee or 0.0) for r in all_fills)
        capped_qty = min(expected_qty, round(sum_qty, 8)) if expected_qty > 0 else round(sum_qty, 8)
        order_row.filled_qty = max(float(order_row.filled_qty or 0.0), capped_qty)
        if sum_qty > 1e-12 and sum_notional > 0:
            order_row.filled_avg_price = round(sum_notional / sum_qty, 6)
        order_row.fee = max(float(order_row.fee or 0.0), round(sum_fee, 8))
        _apply_order_fill_delta_to_strategy_position(db, order_row)

    return {
        "inserted": inserted,
        "deduped": deduped,
        "total_fills_count": len(all_fills),
        "total_filled_qty": float(order_row.filled_qty or 0.0),
    }


def _fill_to_dict(row: ExecutionFill) -> Dict[str, Any]:
    return {
        "id": row.id,
        "order_id": row.order_id,
        "account_id": row.account_id,
        "broker": row.broker,
        "client_order_id": row.client_order_id,
        "broker_order_id": row.broker_order_id,
        "venue_fill_id": row.venue_fill_id,
        "symbol": row.symbol,
        "side": row.side,
        "fill_qty": float(row.fill_qty),
        "fill_price": float(row.fill_price),
        "fee": float(row.fee or 0.0),
        "fee_currency": row.fee_currency,
        "filled_at": _iso_utc(row.filled_at),
        "created_at": _iso_utc(row.created_at),
        "orphan_reason": row.orphan_reason,
    }


def reconcile_execution_fills(*, apply: bool = True) -> Dict[str, Any]:
    """S3-C1: repair fill→order references or explicitly isolate orphan fills.

    - valid: fill.order_id resolves to an ExecutionOrder with the same account/symbol;
    - repaired: order found by client_order_id/broker_order_id, fill.order_id fixed;
    - orphan: no resolvable order -> `orphan_reason='ORDER_MISSING'` (never counted as a valid fill).

    Historical rows are never deleted. `apply=False` performs a dry-run.
    """
    ensure_trading_tables()
    db = SessionLocal()
    try:
        orders = db.query(ExecutionOrder).all()
        by_id = {int(o.id): o for o in orders}
        by_client = {str(o.client_order_id): o for o in orders if o.client_order_id}
        by_broker = {str(o.broker_order_id): o for o in orders if o.broker_order_id}
        fills = db.query(ExecutionFill).all()
        stats = {"total": len(fills), "valid": 0, "repaired": 0, "orphans": 0, "cleared": 0}
        orphan_ids: List[int] = []
        for fill in fills:
            order = by_id.get(int(fill.order_id))
            if order is None and fill.client_order_id:
                order = by_client.get(str(fill.client_order_id))
            if order is None and fill.broker_order_id:
                order = by_broker.get(str(fill.broker_order_id))
            same_book = (
                order is not None
                and int(order.account_id) == int(fill.account_id)
                and str(order.symbol or "").upper() == str(fill.symbol or "").upper()
            )
            if same_book:
                if int(fill.order_id) != int(order.id):
                    fill.order_id = int(order.id)
                    stats["repaired"] += 1
                if fill.orphan_reason is not None:
                    fill.orphan_reason = None
                    stats["cleared"] += 1
                stats["valid"] += 1
            else:
                fill.orphan_reason = fill.orphan_reason or "ORDER_MISSING"
                stats["orphans"] += 1
                orphan_ids.append(int(fill.id))
        if apply:
            db.commit()
        else:
            db.rollback()
        return {
            **stats,
            "applied": bool(apply),
            "orphan_ids": orphan_ids,
            "note_zh": "孤儿成交只做显式隔离（orphan_reason），不删除历史；查询/报表默认排除。",
        }
    finally:
        db.close()


def verify_execution_referential_integrity() -> Dict[str, Any]:
    """Read-only integrity check for fill→order→account and position→account references."""
    ensure_trading_tables()
    db = SessionLocal()
    try:
        issues: List[Dict[str, Any]] = []
        valid_orders = {int(o.id) for o in db.query(ExecutionOrder.id).all()}
        account_ids = {int(a.id) for a in db.query(BrokerAccount.id).all()}
        isolated_orphans = 0
        for fill in db.query(ExecutionFill).all():
            if int(fill.order_id) not in valid_orders:
                if fill.orphan_reason:
                    # Explicitly isolated historical fill: not a live integrity violation.
                    isolated_orphans += 1
                else:
                    issues.append({"kind": "FILL_ORDER_MISSING", "fill_id": int(fill.id), "order_id": int(fill.order_id)})
            if int(fill.account_id) not in account_ids:
                issues.append({"kind": "FILL_ACCOUNT_MISSING", "fill_id": int(fill.id), "account_id": int(fill.account_id)})
        for order in db.query(ExecutionOrder).all():
            if int(order.account_id) not in account_ids:
                issues.append({"kind": "ORDER_ACCOUNT_MISSING", "order_id": int(order.id), "account_id": int(order.account_id)})
        for pos in db.query(StrategyPosition).all():
            if int(pos.account_id) not in account_ids:
                issues.append({"kind": "POSITION_ACCOUNT_MISSING", "position_id": int(pos.id), "account_id": int(pos.account_id)})
        orphan_marked = db.query(ExecutionFill).filter(ExecutionFill.orphan_reason.is_not(None)).count()
        return {
            "ok": not issues,
            "issue_count": len(issues),
            "issues": issues[:50],
            "orphan_marked_count": int(orphan_marked),
            "isolated_orphan_count": int(isolated_orphans),
            "counts": {
                "orders": len(valid_orders),
                "fills": db.query(ExecutionFill).count(),
                "accounts": len(account_ids),
                "positions": db.query(StrategyPosition).count(),
            },
        }
    finally:
        db.close()


def list_execution_fills(
    *,
    account_id: Optional[int] = None,
    order_id: Optional[int] = None,
    limit: int = 100,
    include_orphans: bool = False,
) -> Dict[str, Any]:
    """List deduplicated `ExecutionFill` records; orphan fills are excluded by default (S3-C1)."""
    ensure_trading_tables()
    db = SessionLocal()
    try:
        q = db.query(ExecutionFill)
        if account_id is not None:
            q = q.filter(ExecutionFill.account_id == int(account_id))
        if order_id is not None:
            q = q.filter(ExecutionFill.order_id == int(order_id))
        if not include_orphans:
            q = q.filter(ExecutionFill.orphan_reason.is_(None))
        rows = q.order_by(ExecutionFill.id.desc()).limit(max(1, min(int(limit or 100), 500))).all()
        items = [_fill_to_dict(r) for r in rows]
        orphan_q = db.query(ExecutionFill).filter(ExecutionFill.orphan_reason.is_not(None))
        orphan_count = int(orphan_q.count())
        orphans = [_fill_to_dict(r) for r in orphan_q.order_by(ExecutionFill.id.desc()).limit(50).all()] if include_orphans else []
        return {
            "count": len(items),
            "items": items,
            "valid_count": int(db.query(ExecutionFill).filter(ExecutionFill.orphan_reason.is_(None)).count()),
            "orphan_count": orphan_count,
            "orphans": orphans,
            "include_orphans": bool(include_orphans),
        }
    finally:
        db.close()


def _ensure_defaults(db) -> tuple[BrokerAccount, RiskPolicy]:
    """Ensure built-in Local Paper account and singleton RiskPolicy row exist (zero DB writes when already present)."""
    mutated = False
    policy = db.query(RiskPolicy).order_by(RiskPolicy.id.asc()).first()
    if policy is None:
        policy = RiskPolicy()
        db.add(policy)
        db.flush()
        mutated = True

    local_acct = db.query(BrokerAccount).filter_by(broker="local_paper").first()
    if local_acct is None:
        ensure_default_account(db)
        local_acct = BrokerAccount(
            name="QuantPilot 本地模拟盘",
            broker="local_paper",
            environment="PAPER",
            access_mode="TRADE_ENABLED",
            credentials_encrypted=None,
            config_json="{}",
            status="ACTIVE",
            is_default=True,
        )
        db.add(local_acct)
        db.flush()
        mutated = True

    if mutated:
        db.commit()
        db.refresh(local_acct)
        db.refresh(policy)
    return local_acct, policy


def _classify_account_book(account: BrokerAccount) -> Tuple[str, str]:
    """Classify a BrokerAccount into a strictly separated ledger book category."""
    broker = str(getattr(account, "broker", "") or "").strip().lower()
    access_mode = str(getattr(account, "access_mode", "") or "").strip().upper()
    if broker == "local_paper":
        return "local_paper", "本地模拟盘（虚拟资金）"
    if broker == "manual_imported":
        return "manual_imported", "手工录入 / CSV 导入实盘账本"
    if access_mode == "READ_ONLY":
        return "read_only_external", "外部只读券商同步账本"
    return "external_trading", "外部可交易券商账本"


def _build_adapter(account: BrokerAccount) -> BaseBrokerAdapter:
    creds = vault.decrypt_dict(account.credentials_encrypted) if account.credentials_encrypted else {}
    cfg = _parse_json(account.config_json, {})
    cfg_dict = dict(cfg) if isinstance(cfg, dict) else {}
    if account.broker == "manual_imported":
        cfg_dict["account_id"] = int(account.id)
    http_client = _ADAPTER_HTTP_CLIENT_FACTORY(account) if _ADAPTER_HTTP_CLIENT_FACTORY else None
    return create_broker_adapter(
        account.broker,
        environment=account.environment,
        credentials=creds,
        config=cfg_dict,
        http_client=http_client,
    )


def _serialize_account(account: BrokerAccount, latest_snap: Optional[AccountSnapshot] = None) -> Dict[str, Any]:
    creds_masked: Dict[str, str] = {}
    if account.credentials_encrypted:
        try:
            creds_masked = mask_credentials_map(vault.decrypt_dict(account.credentials_encrypted))
        except Exception:
            creds_masked = {"status": "encrypted_unreadable"}

    cfg = _parse_json(account.config_json, {})
    book_type, book_label_zh = _classify_account_book(account)
    return {
        "id": account.id,
        "name": account.name,
        "broker": account.broker,
        "environment": account.environment,
        "access_mode": account.access_mode,
        "book_type": book_type,
        "book_label_zh": book_label_zh,
        "is_simulated": book_type == "local_paper",
        "status": account.status,
        "is_default": bool(account.is_default),
        "credentials_masked": creds_masked,
        "has_credentials": bool(account.credentials_encrypted),
        "config": cfg if isinstance(cfg, dict) else {},
        "last_sync_at": _iso_utc(account.last_sync_at),
        "last_error": account.last_error,
        "latest_snapshot": _serialize_snapshot(latest_snap) if latest_snap else None,
        "created_at": _iso_utc(account.created_at),
        "updated_at": _iso_utc(account.updated_at),
    }


def _serialize_snapshot(snap: AccountSnapshot) -> Dict[str, Any]:
    return {
        "id": snap.id,
        "account_id": snap.account_id,
        "base_currency": snap.base_currency,
        "total_equity": round(float(snap.total_equity), 4),
        "available_cash": round(float(snap.available_cash), 4),
        "holdings_value": round(float(snap.holdings_value), 4),
        "unrealized_pnl": round(float(snap.unrealized_pnl), 4),
        "balances": _parse_json(snap.balances_json, []),
        "positions": _parse_json(snap.positions_json, []),
        "synced_at": _iso_utc(snap.synced_at),
    }


def _safe_account_failure(account: BrokerAccount, exc: Exception) -> Dict[str, Any]:
    """Return a client-safe account failure without leaking encrypted credentials."""
    secrets: List[str] = []
    if account.credentials_encrypted:
        try:
            secrets = list(vault.decrypt_dict(account.credentials_encrypted).values())
        except Exception:
            secrets = []
    message = sanitize_broker_error(str(exc) or type(exc).__name__, secrets) or type(exc).__name__
    return {
        "account_id": int(account.id),
        "broker": account.broker,
        "code": str(getattr(exc, "code", "") or type(exc).__name__)[:64],
        "message": message,
    }


def _serialize_policy(policy: RiskPolicy) -> Dict[str, Any]:
    return {
        "execution_mode": policy.execution_mode,
        "kill_switch_active": bool(policy.kill_switch_active),
        "kill_switch_reason": policy.kill_switch_reason,
        "kill_switch_triggered_at": _iso_utc(policy.kill_switch_triggered_at),
        "max_risk_per_trade_pct": float(policy.max_risk_per_trade_pct),
        "max_position_pct": float(policy.max_position_pct),
        "max_gross_exposure_pct": float(getattr(policy, "max_gross_exposure_pct", 95.0) or 95.0),
        "max_daily_loss_pct": float(policy.max_daily_loss_pct),
        "halve_drawdown_pct": float(getattr(policy, "halve_drawdown_pct", 5.0) or 5.0),
        "max_total_drawdown_pct": float(policy.max_total_drawdown_pct),
        "max_adv_pct": float(getattr(policy, "max_adv_pct", 2.0) or 2.0),
        "max_daily_orders": int(policy.max_daily_orders),
        "pending_order_ttl_minutes": int(getattr(policy, "pending_order_ttl_minutes", 60) or 60),
        "require_stop_loss": bool(policy.require_stop_loss),
        "symbol_whitelist": parse_whitelist(policy.symbol_whitelist_json),
        "live_unlocked": policy.live_unlocked_at is not None,
        "live_unlocked_at": _iso_utc(policy.live_unlocked_at),
        "hard_limit_bounds": HARD_LIMIT_BOUNDS,
        "updated_at": _iso_utc(policy.updated_at),
    }


def _serialize_order(order: ExecutionOrder) -> Dict[str, Any]:
    qty = float(order.quantity or 0.0)
    filled = float(order.filled_qty or 0.0)
    return {
        "id": order.id,
        "client_order_id": order.client_order_id,
        "broker_order_id": order.broker_order_id,
        "account_id": order.account_id,
        "broker": order.broker,
        "environment": order.environment,
        "strategy_id": order.strategy_id,
        "strategy_version_id": getattr(order, "strategy_version_id", None),
        "approval_id": getattr(order, "approval_id", None),
        "bot_id": order.bot_id,
        "source": order.source,
        "symbol": order.symbol,
        "market": order.market,
        "side": order.side,
        "order_type": order.order_type,
        "quantity": qty,
        "limit_price": float(order.limit_price) if order.limit_price is not None else None,
        "reference_price": float(order.reference_price),
        "stop_loss_price": float(order.stop_loss_price) if order.stop_loss_price is not None else None,
        "take_profit_price": float(order.take_profit_price) if order.take_profit_price is not None else None,
        "filled_qty": filled,
        "remaining_qty": round(max(0.0, qty - filled), 6),
        "accounted_filled_qty": float(getattr(order, "accounted_filled_qty", 0.0) or 0.0),
        "filled_avg_price": float(order.filled_avg_price) if order.filled_avg_price is not None else None,
        "fee": float(order.fee),
        "currency": order.currency,
        "status": order.status,
        "reject_reason": order.reject_reason,
        "close_reason": order.close_reason,
        "risk_check": _parse_json(order.risk_check_json, None),
        "veto": _parse_json(order.veto_json, None),
        "laws": _parse_json(getattr(order, "laws_json", None), None),
        "entry_snapshot": _parse_json(order.entry_snapshot_json, None),
        "note": order.note,
        "created_at": _iso_utc(order.created_at),
        "updated_at": _iso_utc(order.updated_at),
    }


def _estimate_20d_adv(symbol: str) -> Optional[float]:
    """Best-effort 20-bar closed-only average daily volume lookup for RiskGuard ADV cap."""
    try:
        bars = gateway.get_historical_bars(symbol, period="3mo", interval="1d", closed_only=True) or []
        vols = [float(b.get("volume") or 0.0) for b in bars[-20:] if float(b.get("volume") or 0.0) > 0]
        if len(vols) >= 5:
            return round(sum(vols) / len(vols), 4)
    except Exception:
        pass
    return None


def _apply_order_fill_delta_to_strategy_position(db, order_row: ExecutionOrder) -> float:
    """Attribute a fill delta to (account, strategy, immutable version, symbol)."""
    total_filled = max(0.0, float(order_row.filled_qty or 0.0))
    already_acc = max(0.0, float(getattr(order_row, "accounted_filled_qty", 0.0) or 0.0))
    # Out-of-order fill regression guard: never move accounted or cumulative filled backwards!
    if total_filled <= already_acc + 1e-9:
        return 0.0

    delta_qty = total_filled - already_acc
    strat_key = (order_row.strategy_id or "").strip() or "manual"
    version_key = int(getattr(order_row, "strategy_version_id", 0) or 0)
    fill_px = float(order_row.filled_avg_price or order_row.limit_price or order_row.reference_price or 0.0)

    pos = (
        db.query(StrategyPosition)
        .filter_by(
            account_id=order_row.account_id,
            strategy_id=strat_key,
            strategy_version_id=version_key,
            symbol=order_row.symbol.upper(),
        )
        .first()
    )
    if pos is None:
        pos = StrategyPosition(
            account_id=order_row.account_id,
            strategy_id=strat_key,
            strategy_version_id=version_key,
            symbol=order_row.symbol.upper(),
            currency=order_row.currency or "USD",
            quantity=0.0,
            avg_entry_price=0.0,
            realized_pnl=0.0,
        )
        db.add(pos)
        db.flush()

    old_qty = max(0.0, float(pos.quantity or 0.0))
    old_avg = max(0.0, float(pos.avg_entry_price or 0.0))
    # Fee attributable to this fill delta. Both sides now share one cost basis:
    # BUY folds its commission into avg_entry_price, SELL deducts its own commission
    # from realized PnL. Net round-trip PnL therefore equals cash change, matching
    # backend/trading/journal.py:219-223 and the engine virtual ledger.
    fee_share = float(order_row.fee or 0.0) * (delta_qty / max(total_filled, 1e-9))
    if order_row.side.upper() == "BUY":
        new_qty = old_qty + delta_qty
        pos.avg_entry_price = round(
            ((old_qty * old_avg) + (delta_qty * fill_px) + fee_share) / max(new_qty, 1e-9), 6
        )
        pos.quantity = round(new_qty, 6)
    else:
        matched = min(old_qty, delta_qty)
        if matched > 1e-9 and fill_px > 0 and old_avg > 0:
            pos.realized_pnl = round(float(pos.realized_pnl or 0.0) + (fill_px - old_avg) * matched - fee_share, 4)
        rem = max(0.0, old_qty - delta_qty)
        pos.quantity = round(rem, 6)
        if rem <= 1e-9:
            pos.avg_entry_price = 0.0

    order_row.accounted_filled_qty = round(total_filled, 6)
    return round(delta_qty, 6)


def list_strategy_positions(account_id: Optional[int] = None) -> Dict[str, Any]:
    ensure_trading_tables()
    db = SessionLocal()
    try:
        q = db.query(StrategyPosition)
        if account_id is not None:
            q = q.filter(StrategyPosition.account_id == int(account_id))
        rows = q.order_by(
            StrategyPosition.account_id.asc(),
            StrategyPosition.strategy_id.asc(),
            StrategyPosition.strategy_version_id.asc(),
            StrategyPosition.symbol.asc(),
        ).all()
        items = [
            {
                "id": r.id,
                "account_id": r.account_id,
                "strategy_id": r.strategy_id,
                "strategy_version_id": int(r.strategy_version_id or 0) or None,
                "symbol": r.symbol,
                "currency": r.currency,
                "quantity": round(float(r.quantity or 0.0), 6),
                "avg_entry_price": round(float(r.avg_entry_price or 0.0), 4),
                "realized_pnl": round(float(r.realized_pnl or 0.0), 2),
                "updated_at": _iso_utc(r.updated_at),
            }
            for r in rows
        ]
        return {"count": len(items), "items": items}
    finally:
        db.close()


def _compute_snapshot_totals(
    balances: List[BrokerBalance],
    positions: List[BrokerPosition],
) -> tuple[str, float, float, float, float]:
    """Compute honest account equity totals without fabricating cross-currency FX rates."""
    base_ccy = "USD"
    if balances:
        # Prefer USD / USDT / HKD / CNY if present
        preferred = ("USD", "USDT", "USDC", "HKD", "CNY")
        found = next((b.currency for b in balances if b.currency in preferred), None)
        base_ccy = found or balances[0].currency

    # Sum holdings value & unrealized pnl (converting cross-currency positions into base_ccy when mixed)
    norm_base = "USD" if base_ccy in ("USD", "USDT", "USDC") else base_ccy
    has_mixed_ccy = any(
        ("USD" if (p.currency or "USD").upper() in ("USD", "USDT", "USDC") else (p.currency or "USD").upper())
        != norm_base
        for p in positions
    )
    if has_mixed_ccy:
        from services.fx_rates import cross_rate, get_units_per_usd_snapshot

        rates = get_units_per_usd_snapshot()["rates_per_usd"]
        holdings_val = sum(
            float(p.market_value) * cross_rate(p.currency or base_ccy, norm_base, rates)
            for p in positions
        )
        unrealized_pnl = sum(
            float(p.unrealized_pnl) * cross_rate(p.currency or base_ccy, norm_base, rates)
            for p in positions
        )
    else:
        holdings_val = sum(float(p.market_value) for p in positions)
        unrealized_pnl = sum(float(p.unrealized_pnl) for p in positions)

    # Cash & total equity calculation
    usd_eq_sum = sum(float(b.usd_equivalent) for b in balances if b.usd_equivalent is not None)
    stable_cash = sum(float(b.available) for b in balances if b.currency in ("USD", "USDT", "USDC", base_ccy))

    if any(b.usd_equivalent is not None for b in balances) and base_ccy in ("USD", "USDT", "USDC"):
        # Note: For crypto exchanges (OKX), balance `eqUsd` already includes spot token equity,
        # while for local_paper/equities `balances` holds cash separately from `positions`.
        has_non_stable_bal = any(b.currency not in ("USD", "USDT", "USDC", "HKD", "CNY") for b in balances)
        if has_non_stable_bal:
            total_equity = max(usd_eq_sum, stable_cash + holdings_val)
        else:
            total_equity = usd_eq_sum + holdings_val
    else:
        primary_cash = sum(float(b.total) for b in balances if b.currency == base_ccy)
        total_equity = primary_cash + holdings_val

    return (
        base_ccy,
        round(total_equity, 4),
        round(stable_cash, 4),
        round(holdings_val, 4),
        round(unrealized_pnl, 4),
    )


def _persist_snapshot(
    db,
    account: BrokerAccount,
    balances: List[BrokerBalance],
    positions: List[BrokerPosition],
) -> AccountSnapshot:
    base_ccy, total_eq, avail_cash, holdings_val, upnl = _compute_snapshot_totals(balances, positions)
    now = _utcnow_naive()
    snap = AccountSnapshot(
        account_id=account.id,
        base_currency=base_ccy,
        total_equity=total_eq,
        available_cash=avail_cash,
        holdings_value=holdings_val,
        unrealized_pnl=upnl,
        balances_json=json.dumps([b.to_dict() for b in balances], ensure_ascii=False),
        positions_json=json.dumps([p.to_dict() for p in positions], ensure_ascii=False),
        synced_at=now,
    )
    db.add(snap)
    account.last_sync_at = now
    account.last_error = None
    account.status = "ACTIVE"
    db.commit()
    db.refresh(snap)
    return snap


# ------------------------------------------------------------------
# Public Service Functions
# ------------------------------------------------------------------


def _invalidate_trading_accounts_cache(*_args: Any, **_kwargs: Any) -> None:
    try:
        from data_gateway.gateway import gateway

        gateway.cache.invalidate_prefix("trading:accounts:")
        gateway.cache.invalidate_prefix("settings_health:")
    except Exception:
        pass


from sqlalchemy import event as _sa_event

for _trading_cache_model in (BrokerAccount, AccountSnapshot, RiskPolicy):
    _sa_event.listen(_trading_cache_model, "after_insert", _invalidate_trading_accounts_cache)
    _sa_event.listen(_trading_cache_model, "after_update", _invalidate_trading_accounts_cache)
    _sa_event.listen(_trading_cache_model, "after_delete", _invalidate_trading_accounts_cache)


def list_broker_accounts() -> Dict[str, Any]:
    ensure_trading_tables()
    import database as _db_mod

    db_dialect = getattr(_db_mod.engine.dialect, "name", "unknown")
    use_remote_cache = db_dialect != "sqlite" and not os.environ.get("PYTEST_CURRENT_TEST")
    cache_key = f"trading:accounts:{id(_db_mod.engine)}"
    if use_remote_cache:
        from data_gateway.gateway import gateway

        cached = gateway.cache.get(cache_key)
        if isinstance(cached, dict):
            return dict(cached)

    read_only_guard = _db_mod.is_db_read_only_guard_enabled()
    db = SessionLocal()
    try:
        if not read_only_guard:
            _ensure_defaults(db)
        accounts = (
            db.query(BrokerAccount)
            .filter(BrokerAccount.status != "ARCHIVED")
            .order_by(BrokerAccount.is_default.desc(), BrokerAccount.id.asc())
            .all()
        )
        acct_ids = [acct.id for acct in accounts]
        latest_snap_by_acct: Dict[int, AccountSnapshot] = {}
        if acct_ids:
            # Batch-fetch latest snapshot per account in 1 query instead of N+1 roundtrips.
            subq = (
                db.query(
                    AccountSnapshot.account_id.label("account_id"),
                    func.max(AccountSnapshot.id).label("max_id"),
                )
                .filter(AccountSnapshot.account_id.in_(acct_ids))
                .group_by(AccountSnapshot.account_id)
                .subquery()
            )
            snap_rows = (
                db.query(AccountSnapshot)
                .join(subq, AccountSnapshot.id == subq.c.max_id)
                .all()
            )
            for s in snap_rows:
                latest_snap_by_acct[int(s.account_id)] = s
        items = []
        errors: List[Dict[str, Any]] = []
        available_count = 0
        for acct in accounts:
            try:
                snap = latest_snap_by_acct.get(int(acct.id))
                if (
                    (snap is None or _local_paper_snapshot_is_stale(db, acct, snap))
                    and acct.broker == "local_paper"
                    and not read_only_guard
                ):
                    adapter = _build_adapter(acct)
                    snap = _persist_snapshot(db, acct, adapter.fetch_balances(), adapter.fetch_positions())
            except Exception as exc:
                db.rollback()
                failure = _safe_account_failure(acct, exc)
                errors.append(failure)
                card = _serialize_account(acct, None)
                card["data_status"] = "UNAVAILABLE"
                card["status"] = "ERROR"
                card["error"] = failure
                items.append(card)
                continue

            available_count += 1
            card = _serialize_account(acct, snap)
            card["data_status"] = "AVAILABLE" if snap is not None else "UNAVAILABLE"
            card["error"] = None
            items.append(card)
        payload = {
            "count": len(items),
            "available_count": available_count,
            "unavailable_count": len(items) - available_count,
            "partial": bool(errors),
            "errors": errors,
            "accounts": items,
            "catalog": BROKER_CATALOG,
        }
        if use_remote_cache:
            from data_gateway.gateway import gateway

            gateway.cache.set(cache_key, payload, ttl_seconds=10)
        return payload
    finally:
        db.close()


def create_broker_account(payload: Dict[str, Any]) -> Dict[str, Any]:
    ensure_trading_tables()
    broker = str(payload.get("broker") or "").strip().lower()
    valid_brokers = {c["broker"] for c in BROKER_CATALOG}
    if broker not in valid_brokers:
        raise ValueError(f"不支持的账户类型：{broker}")
    if broker == "local_paper":
        raise ValueError("内置本地模拟盘已存在，无需重复创建。")

    if broker == "manual_imported":
        return create_manual_ledger_account(payload)

    name = str(payload.get("name") or "").strip()
    if not name:
        cat = next(c for c in BROKER_CATALOG if c["broker"] == broker)
        name = f"{cat['name']} 账户"

    env = str(payload.get("environment") or "TESTNET").strip().upper()
    if env not in ("PAPER", "TESTNET", "LIVE"):
        raise ValueError("environment 必须为 PAPER、TESTNET 或 LIVE。")

    access_mode = str(payload.get("access_mode") or "READ_ONLY").strip().upper()
    if access_mode not in ("READ_ONLY", "TRADE_ENABLED"):
        raise ValueError("access_mode 必须为 READ_ONLY 或 TRADE_ENABLED。")

    creds_in = payload.get("credentials") or {}
    if not isinstance(creds_in, dict):
        raise ValueError("credentials 必须为对象。")
    clean_creds = {str(k): str(v).strip() for k, v in creds_in.items() if v is not None and str(v).strip()}
    encrypted = vault.encrypt_dict(clean_creds) if clean_creds else None

    cfg_in = payload.get("config") or {}
    if not isinstance(cfg_in, dict):
        cfg_in = {}
    clean_cfg = {str(k): str(v).strip() for k, v in cfg_in.items() if v is not None and str(v).strip()}

    db = SessionLocal()
    try:
        _ensure_defaults(db)
        acct = BrokerAccount(
            name=name[:96],
            broker=broker,
            environment=env,
            access_mode=access_mode,
            credentials_encrypted=encrypted,
            config_json=json.dumps(clean_cfg, ensure_ascii=False),
            status="ACTIVE",
            is_default=False,
        )
        db.add(acct)
        db.commit()
        db.refresh(acct)
        return _serialize_account(acct, None)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def update_broker_account(account_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    ensure_trading_tables()
    db = SessionLocal()
    try:
        acct = db.query(BrokerAccount).filter_by(id=account_id).first()
        if acct is None:
            raise LookupError("账户不存在。")
        if payload.get("name") is not None and str(payload["name"]).strip():
            acct.name = str(payload["name"]).strip()[:96]
        if payload.get("access_mode") is not None:
            am = str(payload["access_mode"]).strip().upper()
            if am not in ("READ_ONLY", "TRADE_ENABLED"):
                raise ValueError("access_mode 必须为 READ_ONLY 或 TRADE_ENABLED。")
            acct.access_mode = am
        if payload.get("environment") is not None and acct.broker != "local_paper":
            ev = str(payload["environment"]).strip().upper()
            if ev not in ("PAPER", "TESTNET", "LIVE"):
                raise ValueError("environment 必须为 PAPER、TESTNET 或 LIVE。")
            acct.environment = ev
        if isinstance(payload.get("credentials"), dict):
            existing_creds = vault.decrypt_dict(acct.credentials_encrypted) if acct.credentials_encrypted else {}
            merged = dict(existing_creds)
            for k, v in payload["credentials"].items():
                if v is not None and str(v).strip():
                    merged[str(k)] = str(v).strip()
            acct.credentials_encrypted = vault.encrypt_dict(merged) if merged else None
        if isinstance(payload.get("config"), dict):
            existing_cfg = _parse_json(acct.config_json, {})
            merged_cfg = dict(existing_cfg) if isinstance(existing_cfg, dict) else {}
            for k, v in payload["config"].items():
                if v is not None:
                    merged_cfg[str(k)] = str(v).strip()
            acct.config_json = json.dumps(merged_cfg, ensure_ascii=False)
        db.commit()
        db.refresh(acct)
        snap = (
            db.query(AccountSnapshot)
            .filter_by(account_id=acct.id)
            .order_by(AccountSnapshot.synced_at.desc(), AccountSnapshot.id.desc())
            .first()
        )
        return _serialize_account(acct, snap)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def delete_broker_account(account_id: int) -> Dict[str, Any]:
    ensure_trading_tables()
    db = SessionLocal()
    try:
        acct = db.query(BrokerAccount).filter_by(id=account_id).first()
        if acct is None:
            raise LookupError("账户不存在。")
        if acct.broker == "local_paper" or acct.is_default:
            raise ValueError("内置本地模拟盘不可删除。")
        # S3-C1: never delete order/fill/position history. Archive the account instead, so
        # fills keep a resolvable order and account reference (no new orphans).
        acct.status = "ARCHIVED"
        acct.is_default = False
        db.commit()
        return {
            "deleted": True,
            "account_id": account_id,
            "archived": True,
            "note_zh": "账户已归档（历史订单/成交/快照保留只读，不产生新孤儿）。",
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def test_broker_account(account_id: int) -> Dict[str, Any]:
    ensure_trading_tables()
    db = SessionLocal()
    try:
        acct = db.query(BrokerAccount).filter_by(id=account_id).first()
        if acct is None:
            raise LookupError("账户不存在。")
        adapter = _build_adapter(acct)
        health = adapter.test_connection()
        acct.status = "ACTIVE" if health.ok else "ERROR"
        acct.last_error = None if health.ok else health.message[:300]
        db.commit()
        return health.to_dict()
    finally:
        db.close()


def _local_paper_snapshot_is_stale(db, acct, snap) -> bool:
    """本地模拟盘的快照是否落后于账本（账户现金或持仓有过更新）。

    `confirm-order` 写的是 `simulated_account` / `portfolio_holdings`，而交易页读的是
    `account_snapshots` 的最近一条。没有这个判断，用户刚成交完切到交易页会看到旧权益。
    """
    if acct.broker != "local_paper" or snap is None:
        return snap is None
    from sqlalchemy import func

    from models.trade import PortfolioHolding, SimulatedAccount

    latest = None
    acct_row = db.query(SimulatedAccount).order_by(SimulatedAccount.id.asc()).first()
    if acct_row is not None and acct_row.updated_at is not None:
        latest = acct_row.updated_at
    holding_latest = db.query(func.max(PortfolioHolding.updated_at)).scalar()
    if holding_latest is not None and (latest is None or holding_latest > latest):
        latest = holding_latest
    if latest is None or snap.synced_at is None:
        return False
    return latest > snap.synced_at


def sync_broker_account(account_id: int) -> Dict[str, Any]:
    ensure_trading_tables()
    db = SessionLocal()
    try:
        acct = db.query(BrokerAccount).filter_by(id=account_id).first()
        if acct is None:
            raise LookupError("账户不存在。")
        adapter = _build_adapter(acct)
        creds = vault.decrypt_dict(acct.credentials_encrypted) if acct.credentials_encrypted else {}
        try:
            balances = adapter.fetch_balances()
            positions = adapter.fetch_positions()
            snap = _persist_snapshot(db, acct, balances, positions)
            return {
                "ok": True,
                "account": _serialize_account(acct, snap),
                "snapshot": _serialize_snapshot(snap),
            }
        except BrokerAdapterError as exc:
            safe_err = sanitize_broker_error(str(exc), creds.values())
            acct.status = "ERROR"
            acct.last_error = safe_err[:300]
            db.commit()
            raise BrokerAdapterError(safe_err, code=exc.code) from exc
    finally:
        db.close()


def get_aggregated_portfolio() -> Dict[str, Any]:
    ensure_trading_tables()
    db = SessionLocal()
    try:
        _ensure_defaults(db)
        accounts = (
            db.query(BrokerAccount)
            .filter(BrokerAccount.status != "ARCHIVED")
            .order_by(BrokerAccount.is_default.desc(), BrokerAccount.id.asc())
            .all()
        )
        totals_by_currency: Dict[str, Dict[str, float]] = {}
        all_positions: List[Dict[str, Any]] = []
        account_cards: List[Dict[str, Any]] = []
        account_errors: List[Dict[str, Any]] = []
        available_accounts_count = 0

        book_buckets: Dict[str, Dict[str, Any]] = {
            "local_paper": {
                "book_type": "local_paper",
                "label_zh": "本地模拟盘（虚拟资金）",
                "is_simulated": True,
                "accounts_count": 0,
                "accounts": [],
                "totals_by_currency": {},
                "positions": [],
            },
            "manual_imported": {
                "book_type": "manual_imported",
                "label_zh": "手工录入 / CSV 导入实盘账本",
                "is_simulated": False,
                "accounts_count": 0,
                "accounts": [],
                "totals_by_currency": {},
                "positions": [],
                "unvalued_positions": [],
            },
            "read_only_external": {
                "book_type": "read_only_external",
                "label_zh": "外部只读券商同步账本",
                "is_simulated": False,
                "accounts_count": 0,
                "accounts": [],
                "totals_by_currency": {},
                "positions": [],
            },
        }

        def _accumulate_currency_totals(
            target: Dict[str, Dict[str, float]],
            ccy_code: str,
            *,
            total_equity: float,
            available_cash: float,
            holdings_value: float,
            unrealized_pnl: float,
        ) -> None:
            b = target.setdefault(
                ccy_code,
                {"total_equity": 0.0, "available_cash": 0.0, "holdings_value": 0.0, "unrealized_pnl": 0.0},
            )
            b["total_equity"] = round(b["total_equity"] + float(total_equity), 4)
            b["available_cash"] = round(b["available_cash"] + float(available_cash), 4)
            b["holdings_value"] = round(b["holdings_value"] + float(holdings_value), 4)
            b["unrealized_pnl"] = round(b["unrealized_pnl"] + float(unrealized_pnl), 4)

        for acct in accounts:
            book_type, book_label_zh = _classify_account_book(acct)
            target_book_key = (
                book_type if book_type in book_buckets else "read_only_external"
            )
            try:
                snap = (
                    db.query(AccountSnapshot)
                    .filter_by(account_id=acct.id)
                    .order_by(AccountSnapshot.synced_at.desc(), AccountSnapshot.id.desc())
                    .first()
                )
                if acct.broker == "local_paper" and (
                    snap is None or _local_paper_snapshot_is_stale(db, acct, snap)
                ):
                    adapter = _build_adapter(acct)
                    snap = _persist_snapshot(db, acct, adapter.fetch_balances(), adapter.fetch_positions())
                elif acct.broker == "manual_imported" and snap is None:
                    rec = reconcile_manual_ledger_account(
                        int(acct.id),
                        persist_snapshot=True,
                        fetch_market_prices=False,
                    )
                    snap = (
                        db.query(AccountSnapshot)
                        .filter_by(account_id=acct.id)
                        .order_by(AccountSnapshot.synced_at.desc(), AccountSnapshot.id.desc())
                        .first()
                    )
                    if rec.get("unvalued_positions"):
                        book_buckets["manual_imported"]["unvalued_positions"].extend(
                            [{**u, "account_id": int(acct.id), "account_name": acct.name} for u in rec["unvalued_positions"]]
                        )
            except Exception as exc:
                try:
                    db.rollback()
                except Exception:
                    pass
                failure = _safe_account_failure(acct, exc)
                account_errors.append(failure)
                card = _serialize_account(acct, None)
                card["data_status"] = "UNAVAILABLE"
                card["status"] = "ERROR"
                card["error"] = failure
                account_cards.append(card)
                book_buckets[target_book_key]["accounts"].append(card)
                book_buckets[target_book_key]["accounts_count"] += 1
                continue

            card = _serialize_account(acct, snap)
            card["data_status"] = "AVAILABLE" if snap is not None else "UNAVAILABLE"
            card["error"] = None

            if snap is None:
                failure = {
                    "account_id": int(acct.id),
                    "broker": acct.broker,
                    "code": "NO_SNAPSHOT",
                    "message": "账户尚无已同步快照，未计入组合汇总。",
                }
                card["error"] = failure
                account_errors.append(failure)
                account_cards.append(card)
                book_buckets[target_book_key]["accounts"].append(card)
                book_buckets[target_book_key]["accounts_count"] += 1
                continue

            available_accounts_count += 1
            account_cards.append(card)
            book_buckets[target_book_key]["accounts"].append(card)
            book_buckets[target_book_key]["accounts_count"] += 1

            ccy = snap.base_currency or "USD"
            _accumulate_currency_totals(
                book_buckets[target_book_key]["totals_by_currency"],
                ccy,
                total_equity=float(snap.total_equity),
                available_cash=float(snap.available_cash),
                holdings_value=float(snap.holdings_value),
                unrealized_pnl=float(snap.unrealized_pnl),
            )
            # Manual imported real-money books are NEVER silently mixed into simulated local_paper headline totals.
            if book_type != "manual_imported":
                _accumulate_currency_totals(
                    totals_by_currency,
                    ccy,
                    total_equity=float(snap.total_equity),
                    available_cash=float(snap.available_cash),
                    holdings_value=float(snap.holdings_value),
                    unrealized_pnl=float(snap.unrealized_pnl),
                )

            for pos in _parse_json(snap.positions_json, []):
                enriched_pos = {
                    **pos,
                    "account_id": acct.id,
                    "account_name": acct.name,
                    "broker": acct.broker,
                    "environment": acct.environment,
                    "book_type": book_type,
                    "book_label_zh": book_label_zh,
                }
                book_buckets[target_book_key]["positions"].append(enriched_pos)
                if book_type == "manual_imported" and pos.get("valuation_status") == "UNVALUED":
                    book_buckets["manual_imported"]["unvalued_positions"].append(enriched_pos)
                all_positions.append(enriched_pos)

        pending_confirm_count = db.query(ExecutionOrder).filter_by(status="PENDING_CONFIRM").count()
        policy = db.query(RiskPolicy).order_by(RiskPolicy.id.asc()).first()
        from services.deployment_ledger import (
            DEPLOYMENT_LEDGER_SOURCE,
            LEGACY_SIMULATED_ACCOUNT_SOURCE,
            get_fleet_ledger,
        )

        fleet = get_fleet_ledger(db=db)
        legacy_broker_totals = totals_by_currency
        virtual_dep_totals: Dict[str, Dict[str, float]] = {}
        if fleet.get("available"):
            # S3-C1: portfolio headline is the deployment virtual ledger; broker/legacy totals
            # stay available as an explicitly labelled read-only historical section.
            virtual_dep_totals = {
                ccy: {
                    "total_equity": round(float(v.get("equity") or 0.0), 4),
                    "available_cash": round(float(v.get("cash") or 0.0), 4),
                    "holdings_value": round(float(v.get("holdings_value") or 0.0), 4),
                    "unrealized_pnl": round(float(v.get("unrealized_pnl") or 0.0), 4),
                }
                for ccy, v in (fleet.get("views") or {}).items()
            }
            totals_by_currency = virtual_dep_totals

        book_buckets["virtual_deployments"] = {
            "book_type": "virtual_deployments",
            "label_zh": "策略部署虚拟盘（影子车队）",
            "is_simulated": True,
            "deployments_count": int(fleet.get("deployments_count") or 0) if fleet.get("available") else 0,
            "running_count": int(fleet.get("running_count") or 0) if fleet.get("available") else 0,
            "totals_by_currency": virtual_dep_totals,
        }

        return {
            "as_of": datetime.now(timezone.utc).isoformat(),
            "books": book_buckets,
            "book_separation_note_zh": "本地模拟盘、手工导入实盘账本、外部只读账本与策略虚拟盘严格分账独立核算，绝不静默混算净值。",
            "deployment_ledger": fleet,
            "ledger_primary": DEPLOYMENT_LEDGER_SOURCE if fleet.get("available") else LEGACY_SIMULATED_ACCOUNT_SOURCE,
            "legacy_simulated_account": fleet.get("legacy_simulated_account"),
            "shadow_fleet": {
                "ledger_source": DEPLOYMENT_LEDGER_SOURCE if fleet.get("available") else LEGACY_SIMULATED_ACCOUNT_SOURCE,
                "fleet_count": int(fleet.get("deployments_count") or 0) if fleet.get("available") else 0,
                "running_count": int(fleet.get("running_count") or 0) if fleet.get("available") else 0,
                "total_equity_cny": (fleet.get("views") or {}).get("CNY", {}).get("equity") if fleet.get("available") else None,
                "filled_trades": int((fleet.get("orders") or {}).get("filled_total") or 0) if fleet.get("available") else 0,
                "fx_quality": fleet.get("fx_quality"),
                "note_zh": "与部署虚拟账本同一 FX 快照；无部署时不展示旧 fallback NAV。" if fleet.get("available") else "旧 fallback 口径，非统一账本，不展示 NAV。",
            },
            "broker_ledger": {
                "status": "LEGACY_READONLY" if fleet.get("available") else "ACTIVE_PRIMARY",
                "accounts_count": len(account_cards),
                "totals_by_currency": legacy_broker_totals,
                "note_zh": (
                    "券商模拟账户/legacy SimulatedAccount 为历史只读；组合总览已切换到部署虚拟盘统一账本。"
                    if fleet.get("available")
                    else "未发现部署虚拟盘，本次组合总览暂用本地模拟盘/外部券商账本（与手工导入实盘账本分账展示）。"
                ),
            },
            "accounts_count": len(account_cards),
            "available_accounts_count": available_accounts_count,
            "unavailable_accounts_count": len(account_cards) - available_accounts_count,
            "partial": bool(account_errors),
            "errors": account_errors,
            "totals_by_currency": totals_by_currency,
            "positions": all_positions,
            "accounts": account_cards,
            "pending_confirm_count": pending_confirm_count,
            "risk_policy": _serialize_policy(policy) if policy else None,
        }
    finally:
        db.close()


# ------------------------------------------------------------------
# Stage 7: Manual / CSV Trade Ledger, Corporate Actions & Exact Reconciliation (A06)
# ------------------------------------------------------------------

VALID_MANUAL_EVENT_TYPES = frozenset({"DEPOSIT", "WITHDRAW", "DIVIDEND", "INTEREST", "FEE", "SPLIT"})


def _parse_iso_datetime(raw: Any) -> datetime:
    if isinstance(raw, datetime):
        return raw.astimezone(timezone.utc).replace(tzinfo=None) if raw.tzinfo else raw
    s = str(raw or "").strip()
    if not s:
        return _utcnow_naive()
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt
    except Exception:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return _utcnow_naive()


def _parse_optional_float(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    s = str(raw).strip().replace(",", "")
    if not s:
        return None
    val = float(s)
    if not math.isfinite(val):
        raise ValueError(f"非有限数值：{raw}")
    return val


def create_manual_ledger_account(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Create a strictly isolated local `manual_imported` account book (allowed in local_research)."""
    ensure_trading_tables()
    name = str(payload.get("name") or "手工导入实盘账本").strip()[:96]
    if not name:
        name = "手工导入实盘账本"
    currency = str(payload.get("currency") or "USD").strip().upper()[:16] or "USD"
    init_cash_val = _parse_optional_float(payload.get("initial_cash"))
    initial_cash = 0.0 if init_cash_val is None else float(init_cash_val)
    if initial_cash < 0.0:
        raise ValueError("初始现金 initial_cash 不能为负数。")

    note = str(payload.get("note") or "").strip()[:240]
    cfg: Dict[str, Any] = {
        "initial_cash": round(initial_cash, 6),
        "currency": currency,
        "initial_cash_by_currency": {currency: round(initial_cash, 6)},
        "book_type": "manual_imported",
    }
    if note:
        cfg["note"] = note

    db = SessionLocal()
    try:
        _ensure_defaults(db)
        acct = BrokerAccount(
            name=name,
            broker="manual_imported",
            environment="MANUAL",
            access_mode="MANUAL_LEDGER",
            credentials_encrypted=None,
            config_json=json.dumps(cfg, ensure_ascii=False),
            status="ACTIVE",
            is_default=False,
        )
        db.add(acct)
        db.flush()
        snap = AccountSnapshot(
            account_id=acct.id,
            base_currency=currency,
            total_equity=round(initial_cash, 4),
            available_cash=round(initial_cash, 4),
            holdings_value=0.0,
            unrealized_pnl=0.0,
            balances_json=json.dumps(
                [
                    {
                        "currency": currency,
                        "total": round(initial_cash, 4),
                        "available": round(initial_cash, 4),
                        "frozen": 0.0,
                        "usd_equivalent": round(initial_cash, 4) if currency == "USD" else None,
                    }
                ],
                ensure_ascii=False,
            ),
            positions_json="[]",
            synced_at=_utcnow_naive(),
        )
        db.add(snap)
        acct.last_sync_at = snap.synced_at
        db.commit()
        db.refresh(acct)
        db.refresh(snap)
        return _serialize_account(acct, snap)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _normalize_manual_symbol(raw_symbol: str, default_currency: str) -> Tuple[str, str, str]:
    sym_clean = str(raw_symbol or "").strip().upper()
    if not sym_clean:
        raise ValueError("缺少标的代码 symbol。")
    try:
        ident = resolve_symbol_identity(sym_clean)
        return (
            str(ident["canonical"]),
            str(ident.get("market") or "us_equity"),
            str(ident.get("currency") or default_currency or "USD").upper(),
        )
    except InvalidSymbolError:
        return sym_clean, "us_equity", (default_currency or "USD").upper()


def _normalize_csv_row(raw: Dict[str, Any]) -> Dict[str, Any]:
    lowered = {str(k or "").strip().lower(): v for k, v in raw.items() if k is not None}

    def _pick(*keys: str) -> Any:
        for k in keys:
            if k in lowered and lowered[k] is not None and str(lowered[k]).strip() != "":
                return lowered[k]
        return None

    return {
        "external_fill_id": _pick("external_fill_id", "external_event_id", "fill_id", "trade_id", "event_id", "id"),
        "event_type": _pick("event_type", "type", "action_type"),
        "symbol": _pick("symbol", "ticker"),
        "side": _pick("side", "direction"),
        "quantity": _pick("quantity", "qty", "shares"),
        "price": _pick("price", "fill_price", "exec_price"),
        "fee": _pick("fee", "commission"),
        "amount": _pick("amount", "cash_amount"),
        "currency": _pick("currency", "ccy"),
        "executed_at": _pick("executed_at", "event_time_utc", "filled_at", "timestamp", "date"),
        "split_ratio": _pick("split_ratio", "ratio"),
        "note": _pick("note", "memo", "remark"),
        "strategy_id": _pick("strategy_id"),
    }


def _parse_manual_csv_rows(csv_text: str) -> List[Dict[str, Any]]:
    cleaned = str(csv_text or "").lstrip("\ufeff").strip()
    if not cleaned:
        return []
    reader = csv.DictReader(io.StringIO(cleaned))
    if not reader.fieldnames:
        raise ValueError("CSV 缺少表头行。")
    rows: List[Dict[str, Any]] = []
    for raw in reader:
        if not any(str(v or "").strip() for v in raw.values()):
            continue
        rows.append(_normalize_csv_row(raw))
    return rows


def _insert_manual_row(
    db,
    acct: BrokerAccount,
    row: Dict[str, Any],
    *,
    default_currency: str,
    source_tag: str = "MANUAL_CSV",
) -> Tuple[str, Optional[str]]:
    """Insert one trade fill or corporate-action/cash event with per-account idempotent deduplication.

    Returns `(outcome, detail)` where outcome in `("fill", "event", "deduped")`.
    """
    norm = _normalize_csv_row(row)
    raw_event = str(norm.get("event_type") or "").strip().upper()
    raw_side = str(norm.get("side") or "").strip().upper()
    if raw_event in ("BUY", "SELL"):
        raw_side = raw_side or raw_event
        event_type = "TRADE"
    elif not raw_event or raw_event in ("TRADE", "FILL", "EXECUTION"):
        event_type = "TRADE"
    else:
        event_type = raw_event

    ext_id = str(norm.get("external_fill_id") or "").strip()[:128]
    if not ext_id:
        ext_id = f"manual-{uuid.uuid4().hex[:16]}"
    ccy = str(norm.get("currency") or default_currency or "USD").strip().upper()[:16] or "USD"
    exec_dt = _parse_iso_datetime(norm.get("executed_at"))
    note = str(norm.get("note") or "").strip()[:255] or None

    if event_type == "TRADE":
        if raw_side not in ("BUY", "SELL"):
            raise ValueError(f"成交行 {ext_id} 的 side 必须为 BUY 或 SELL（当前：{raw_side or '空'}）。")
        canon_sym, market, sym_ccy = _normalize_manual_symbol(str(norm.get("symbol") or ""), ccy)
        eff_ccy = str(norm.get("currency") or sym_ccy or default_currency or "USD").strip().upper()[:16]
        qty = _parse_optional_float(norm.get("quantity"))
        price = _parse_optional_float(norm.get("price"))
        fee = _parse_optional_float(norm.get("fee"))
        if qty is None or qty <= 0:
            raise ValueError(f"成交行 {ext_id} 的数量 quantity 必须大于 0。")
        if price is None or price <= 0:
            raise ValueError(f"成交行 {ext_id} 的成交价 price 必须大于 0。")
        fee_val = 0.0 if fee is None else float(fee)
        if fee_val < 0:
            raise ValueError(f"成交行 {ext_id} 的手续费 fee 不能为负数。")

        existing_fill = (
            db.query(ExecutionFill)
            .filter_by(account_id=acct.id, venue_fill_id=ext_id)
            .first()
        )
        if existing_fill is not None:
            return "deduped", ext_id

        raw_strat = str(norm.get("strategy_id") or "").strip()
        # NEVER forcibly attribute unlinked manual/CSV fills to any strategy.
        eff_strat = raw_strat if raw_strat else "unattributed"
        client_oid = f"manual:{acct.id}:{ext_id}"[:96]
        ord_row = ExecutionOrder(
            client_order_id=client_oid,
            broker_order_id=ext_id[:128],
            account_id=acct.id,
            broker="manual_imported",
            environment=acct.environment,
            strategy_id=eff_strat,
            source=source_tag,
            symbol=canon_sym,
            market=market,
            side=raw_side,
            order_type="LIMIT",
            quantity=round(qty, 8),
            limit_price=round(price, 8),
            reference_price=round(price, 8),
            filled_qty=round(qty, 8),
            accounted_filled_qty=round(qty, 8),
            filled_avg_price=round(price, 8),
            fee=round(fee_val, 8),
            currency=eff_ccy,
            status="FILLED",
            close_reason="MANUAL_CLOSE" if raw_side == "SELL" else None,
            note=note,
            created_at=exec_dt,
            updated_at=exec_dt,
        )
        try:
            with db.begin_nested():
                db.add(ord_row)
                db.flush()
                fill_row = ExecutionFill(
                    order_id=ord_row.id,
                    account_id=acct.id,
                    broker="manual_imported",
                    client_order_id=client_oid,
                    broker_order_id=ext_id[:128],
                    venue_fill_id=ext_id,
                    symbol=canon_sym,
                    side=raw_side,
                    fill_qty=round(qty, 8),
                    fill_price=round(price, 8),
                    fee=round(fee_val, 8),
                    fee_currency=eff_ccy,
                    filled_at=exec_dt,
                    raw_json=json.dumps(
                        {
                            "source": source_tag,
                            "strategy_id": eff_strat,
                            "strategy_label_zh": "未归因" if eff_strat == "unattributed" else eff_strat,
                            "note": note,
                        },
                        ensure_ascii=False,
                    )[:1000],
                )
                db.add(fill_row)
                db.flush()
            return "fill", ext_id
        except IntegrityError:
            return "deduped", ext_id

    if event_type not in VALID_MANUAL_EVENT_TYPES:
        raise ValueError(
            f"不支持的账本事件类型：{event_type}（仅支持 TRADE/DEPOSIT/WITHDRAW/DIVIDEND/INTEREST/FEE/SPLIT）。"
        )

    existing_evt = (
        db.query(ManualLedgerEvent)
        .filter_by(account_id=acct.id, external_event_id=ext_id)
        .first()
    )
    if existing_evt is not None:
        return "deduped", ext_id

    sym_clean: Optional[str] = None
    if norm.get("symbol"):
        sym_clean, _, sym_ccy = _normalize_manual_symbol(str(norm.get("symbol")), ccy)
        if not norm.get("currency"):
            ccy = sym_ccy

    split_ratio_val: Optional[float] = None
    amount_val = 0.0
    if event_type == "SPLIT":
        if not sym_clean:
            raise ValueError(f"拆股事件 {ext_id} 必须指定 symbol。")
        ratio = _parse_optional_float(norm.get("split_ratio"))
        if ratio is None:
            ratio = _parse_optional_float(norm.get("quantity"))
        if ratio is None or ratio <= 0:
            raise ValueError(f"拆股事件 {ext_id} 的 split_ratio 必须大于 0。")
        split_ratio_val = float(ratio)
    else:
        explicit_amt = _parse_optional_float(norm.get("amount"))
        if explicit_amt is not None:
            amount_val = abs(float(explicit_amt))
        elif event_type == "FEE":
            fee_v = _parse_optional_float(norm.get("fee"))
            px_v = _parse_optional_float(norm.get("price"))
            amount_val = abs(float(fee_v if fee_v is not None else (px_v or 0.0)))
        else:
            q_v = _parse_optional_float(norm.get("quantity"))
            p_v = _parse_optional_float(norm.get("price"))
            if q_v is not None and p_v is not None and q_v > 0 and p_v > 0:
                amount_val = abs(float(q_v) * float(p_v))
            elif p_v is not None and p_v > 0:
                amount_val = abs(float(p_v))
            elif q_v is not None and q_v > 0:
                amount_val = abs(float(q_v))
            else:
                amount_val = 0.0
        if amount_val <= 0:
            raise ValueError(f"事件 {ext_id} ({event_type}) 的金额必须大于 0。")

    evt_row = ManualLedgerEvent(
        account_id=acct.id,
        external_event_id=ext_id,
        event_type=event_type,
        symbol=sym_clean,
        currency=ccy,
        amount=round(amount_val, 8),
        split_ratio=split_ratio_val,
        event_time_utc=exec_dt,
        note=note,
        raw_json=json.dumps({k: v for k, v in norm.items() if v is not None}, ensure_ascii=False)[:1000],
    )
    try:
        with db.begin_nested():
            db.add(evt_row)
            db.flush()
        return "event", ext_id
    except IntegrityError:
        return "deduped", ext_id


def record_manual_trade_or_event(
    account_id: int,
    payload: Dict[str, Any],
    *,
    mark_prices: Optional[Dict[str, Optional[float]]] = None,
) -> Dict[str, Any]:
    """Record a single manual trade fill or corporate-action/cashflow event into a `manual_imported` account."""
    return import_manual_ledger_csv(
        account_id,
        {
            "rows": [payload],
            "mark_prices": mark_prices if mark_prices is not None else payload.get("mark_prices"),
            "source_tag": "MANUAL_ENTRY",
        },
    )


def import_manual_ledger_csv(account_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Import manual/CSV fills & corporate actions with per-account idempotent deduplication (A06)."""
    ensure_trading_tables()
    db = SessionLocal()
    try:
        acct = db.query(BrokerAccount).filter_by(id=int(account_id)).first()
        if acct is None:
            raise LookupError(f"账户 #{account_id} 不存在。")
        enforce_manual_imported_account_scope(acct)

        cfg = _parse_json(acct.config_json, {})
        cfg_dict = dict(cfg) if isinstance(cfg, dict) else {}
        default_ccy = str(cfg_dict.get("currency") or "USD").strip().upper() or "USD"

        if payload.get("initial_cash") is not None:
            init_v = _parse_optional_float(payload.get("initial_cash"))
            if init_v is None or init_v < 0:
                raise ValueError("initial_cash 必须为非负数字。")
            cfg_dict["initial_cash"] = round(float(init_v), 6)
            init_map = dict(cfg_dict.get("initial_cash_by_currency") or {})
            init_map[default_ccy] = round(float(init_v), 6)
            cfg_dict["initial_cash_by_currency"] = init_map
            acct.config_json = json.dumps(cfg_dict, ensure_ascii=False)

        rows: List[Dict[str, Any]] = []
        if isinstance(payload.get("csv_text"), str) and payload["csv_text"].strip():
            rows.extend(_parse_manual_csv_rows(payload["csv_text"]))
        if isinstance(payload.get("rows"), list):
            for r in payload["rows"]:
                if isinstance(r, dict):
                    rows.append(r)

        source_tag = str(payload.get("source_tag") or "MANUAL_CSV").strip()[:32]
        imported_fills = 0
        imported_events = 0
        deduped = 0
        errors: List[Dict[str, Any]] = []

        for idx, row in enumerate(rows, start=1):
            try:
                outcome, _ = _insert_manual_row(
                    db,
                    acct,
                    row,
                    default_currency=default_ccy,
                    source_tag=source_tag,
                )
                if outcome == "fill":
                    imported_fills += 1
                elif outcome == "event":
                    imported_events += 1
                else:
                    deduped += 1
            except ValueError as exc:
                errors.append({"row": idx, "message": str(exc)})

        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    raw_marks = payload.get("mark_prices")
    mark_prices: Optional[Dict[str, Optional[float]]] = (
        dict(raw_marks) if isinstance(raw_marks, dict) else None
    )
    fetch_market = bool(payload.get("fetch_market_prices", mark_prices is None))
    reconciliation = reconcile_manual_ledger_account(
        int(account_id),
        mark_prices=mark_prices,
        fx_rates=payload.get("fx_rates") if isinstance(payload.get("fx_rates"), dict) else None,
        persist_snapshot=True,
        fetch_market_prices=fetch_market,
    )
    return {
        "account_id": int(account_id),
        "imported_fills": imported_fills,
        "imported_events": imported_events,
        "deduped": deduped,
        "total_processed": imported_fills + imported_events + deduped,
        "errors": errors,
        "reconciliation": reconciliation,
    }


def reconcile_manual_ledger_account(
    account_id: int,
    *,
    mark_prices: Optional[Dict[str, Optional[float]]] = None,
    fx_rates: Optional[Dict[str, float]] = None,
    persist_snapshot: bool = False,
    fetch_market_prices: bool = True,
) -> Dict[str, Any]:
    """Replay a manual/CSV account from initial cash + fills + corporate actions/cashflows (A06).

    - Tracks cash and holdings strictly per currency.
    - Never values unpriced or missing-FX positions at 0 (reports them in `unvalued_positions`).
    - Computes Time-Weighted Return (`twr_return_pct`) excluding external cashflows (`DEPOSIT`/`WITHDRAW`).
    """
    ensure_trading_tables()
    db = SessionLocal()
    try:
        acct = db.query(BrokerAccount).filter_by(id=int(account_id)).first()
        if acct is None:
            raise LookupError(f"账户 #{account_id} 不存在。")

        cfg = _parse_json(acct.config_json, {})
        cfg_dict = dict(cfg) if isinstance(cfg, dict) else {}
        base_ccy = str(cfg_dict.get("currency") or "USD").strip().upper() or "USD"
        init_map_raw = cfg_dict.get("initial_cash_by_currency")
        cash_by_ccy: Dict[str, float] = {}
        if isinstance(init_map_raw, dict) and init_map_raw:
            for k, v in init_map_raw.items():
                cash_by_ccy[str(k).strip().upper()] = float(v or 0.0)
        else:
            cash_by_ccy[base_ccy] = float(cfg_dict.get("initial_cash") or 0.0)
        initial_cash_by_ccy = dict(cash_by_ccy)

        fills = (
            db.query(ExecutionFill)
            .filter(
                ExecutionFill.account_id == int(account_id),
                ExecutionFill.orphan_reason.is_(None),
            )
            .order_by(ExecutionFill.filled_at.asc(), ExecutionFill.id.asc())
            .all()
        )
        orders_by_id = {
            int(o.id): o
            for o in db.query(ExecutionOrder).filter_by(account_id=int(account_id)).all()
        }
        events = (
            db.query(ManualLedgerEvent)
            .filter(ManualLedgerEvent.account_id == int(account_id))
            .order_by(ManualLedgerEvent.event_time_utc.asc(), ManualLedgerEvent.id.asc())
            .all()
        )

        # Unified chronological timeline:
        # priority 0 = DEPOSIT/SPLIT, 1 = TRADE, 2 = DIVIDEND/INTEREST/FEE/WITHDRAW
        timeline: List[Tuple[datetime, int, int, str, Any]] = []
        for f in fills:
            timeline.append((f.filled_at or _utcnow_naive(), 1, int(f.id), "FILL", f))
        for ev in events:
            prio = 0 if ev.event_type in ("DEPOSIT", "SPLIT") else 2
            timeline.append((ev.event_time_utc or _utcnow_naive(), prio, int(ev.id), "EVENT", ev))
        timeline.sort(key=lambda item: (item[0], item[1], item[2]))

        positions: Dict[str, Dict[str, Any]] = {}
        last_known_px: Dict[str, float] = {}
        anomalies: List[Dict[str, Any]] = []
        total_fees_by_ccy: Dict[str, float] = {}
        total_dividends_by_ccy: Dict[str, float] = {}
        external_cashflows_by_ccy: Dict[str, float] = {}

        # Track TWR sub-periods in base_ccy (exact when single-currency or FX rates available)
        twr_factor = 1.0
        twr_valid = True
        sub_start_val = float(cash_by_ccy.get(base_ccy, 0.0))

        def _rate_to_base(ccy_code: str) -> Optional[float]:
            c = str(ccy_code or base_ccy).strip().upper()
            if c == base_ccy:
                return 1.0
            if fx_rates and c in fx_rates and fx_rates[c] and float(fx_rates[c]) > 0:
                return float(fx_rates[c])
            return None

        def _estimate_nav_in_base() -> Optional[float]:
            total = 0.0
            for c_code, c_amt in cash_by_ccy.items():
                r = _rate_to_base(c_code)
                if r is None:
                    if abs(c_amt) > 1e-9:
                        return None
                    continue
                total += c_amt * r
            for sym, st in positions.items():
                if st["quantity"] <= 1e-9:
                    continue
                px = last_known_px.get(sym) or st["avg_cost"]
                r = _rate_to_base(st["currency"])
                if r is None or px <= 0:
                    return None
                total += st["quantity"] * px * r
            return total

        for _ts, _prio, _rid, kind, obj in timeline:
            if kind == "FILL":
                f: ExecutionFill = obj
                sym = str(f.symbol).strip().upper()
                ccy = str(f.fee_currency or base_ccy).strip().upper()
                ord_row = orders_by_id.get(int(f.order_id))
                strat_id = str(ord_row.strategy_id) if (ord_row and ord_row.strategy_id) else "unattributed"
                qty = float(f.fill_qty or 0.0)
                price = float(f.fill_price or 0.0)
                fee = float(f.fee or 0.0)
                side = str(f.side or "").upper()
                cash_by_ccy.setdefault(ccy, 0.0)
                total_fees_by_ccy[ccy] = total_fees_by_ccy.get(ccy, 0.0) + fee
                st = positions.setdefault(
                    sym,
                    {
                        "symbol": sym,
                        "market": (ord_row.market if ord_row else "us_equity"),
                        "currency": ccy,
                        "quantity": 0.0,
                        "cost_basis": 0.0,
                        "avg_cost": 0.0,
                        "realized_pnl": 0.0,
                        "fees": 0.0,
                        "dividends": 0.0,
                        "strategy_id": strat_id,
                        "strategy_label_zh": "未归因" if strat_id == "unattributed" else strat_id,
                    },
                )
                last_known_px[sym] = price
                st["fees"] += fee
                if side == "BUY":
                    notional = qty * price
                    cash_by_ccy[ccy] -= notional + fee
                    st["cost_basis"] += notional + fee
                    st["quantity"] += qty
                    st["avg_cost"] = st["cost_basis"] / st["quantity"] if st["quantity"] > 1e-12 else 0.0
                elif side == "SELL":
                    notional = qty * price
                    cash_by_ccy[ccy] += notional - fee
                    if qty > st["quantity"] + 1e-6:
                        anomalies.append(
                            {
                                "code": "OVERSELL",
                                "symbol": sym,
                                "fill_id": f.venue_fill_id,
                                "sold_qty": qty,
                                "held_qty": st["quantity"],
                            }
                        )
                    matched = min(st["quantity"], qty)
                    cost_removed = st["avg_cost"] * matched
                    st["realized_pnl"] += (price * matched - fee) - cost_removed
                    st["quantity"] = max(0.0, st["quantity"] - qty)
                    st["cost_basis"] = max(0.0, st["cost_basis"] - cost_removed) if st["quantity"] > 1e-9 else 0.0
                    st["avg_cost"] = (st["cost_basis"] / st["quantity"]) if st["quantity"] > 1e-9 else 0.0
                else:
                    anomalies.append({"code": "INVALID_SIDE", "fill_id": f.venue_fill_id, "side": side})
            else:
                ev: ManualLedgerEvent = obj
                etype = str(ev.event_type or "").upper()
                ccy = str(ev.currency or base_ccy).strip().upper()
                amt = abs(float(ev.amount or 0.0))
                cash_by_ccy.setdefault(ccy, 0.0)

                if etype in ("DEPOSIT", "WITHDRAW"):
                    signed_flow = amt if etype == "DEPOSIT" else -amt
                    flow_rate = _rate_to_base(ccy)
                    pre_nav = _estimate_nav_in_base()
                    if pre_nav is not None and flow_rate is not None:
                        if sub_start_val > 1e-9:
                            twr_factor *= pre_nav / sub_start_val
                        sub_start_val = pre_nav + signed_flow * flow_rate
                    else:
                        twr_valid = False
                    cash_by_ccy[ccy] += signed_flow
                    external_cashflows_by_ccy[ccy] = external_cashflows_by_ccy.get(ccy, 0.0) + signed_flow
                elif etype == "DIVIDEND":
                    cash_by_ccy[ccy] += amt
                    total_dividends_by_ccy[ccy] = total_dividends_by_ccy.get(ccy, 0.0) + amt
                    if ev.symbol and ev.symbol.upper() in positions:
                        positions[ev.symbol.upper()]["dividends"] += amt
                elif etype == "INTEREST":
                    cash_by_ccy[ccy] += amt
                elif etype == "FEE":
                    cash_by_ccy[ccy] -= amt
                    total_fees_by_ccy[ccy] = total_fees_by_ccy.get(ccy, 0.0) + amt
                elif etype == "SPLIT":
                    ratio = float(ev.split_ratio or 0.0)
                    sym = str(ev.symbol or "").strip().upper()
                    if ratio <= 0:
                        anomalies.append({"code": "INVALID_SPLIT_RATIO", "event_id": ev.external_event_id, "ratio": ratio})
                    elif sym in positions and positions[sym]["quantity"] > 1e-9:
                        st = positions[sym]
                        st["quantity"] = st["quantity"] * ratio
                        st["avg_cost"] = st["cost_basis"] / st["quantity"] if st["quantity"] > 1e-12 else 0.0
                        if sym in last_known_px and last_known_px[sym] > 0:
                            last_known_px[sym] = last_known_px[sym] / ratio

        # Resolve mark prices (NEVER treat missing price/FX as 0!)
        norm_marks: Dict[str, Optional[float]] = {}
        if mark_prices is not None:
            for k, v in mark_prices.items():
                norm_marks[str(k).strip().upper()] = float(v) if (v is not None and float(v) > 0) else None

        from trading.brokers.local_paper import LocalPaperAdapter

        serialized_positions: List[Dict[str, Any]] = []
        unvalued_positions: List[Dict[str, Any]] = []
        valued_holdings_by_ccy: Dict[str, float] = {}
        unrealized_by_ccy: Dict[str, float] = {}
        realized_by_ccy: Dict[str, float] = {}
        unvalued_ccys: set[str] = set()

        for sym, st in sorted(positions.items()):
            ccy = st["currency"]
            realized_by_ccy[ccy] = realized_by_ccy.get(ccy, 0.0) + float(st["realized_pnl"])
            qty = round(float(st["quantity"]), 8)
            if qty <= 1e-9:
                continue

            m_px: Optional[float] = None
            px_source = "UNAVAILABLE"
            if sym in norm_marks:
                m_px = norm_marks[sym]
                px_source = "USER_MARK" if m_px is not None else "MARK_MISSING"
            elif fetch_market_prices:
                resolved_px, src, is_stale = LocalPaperAdapter._resolve_mark_price(sym)
                if not is_stale and resolved_px > 0:
                    m_px = float(resolved_px)
                    px_source = src

            if m_px is None or m_px <= 0:
                unvalued_ccys.add(ccy)
                unvalued_entry = {
                    "symbol": sym,
                    "market": st["market"],
                    "currency": ccy,
                    "quantity": qty,
                    "avg_cost": round(float(st["avg_cost"]), 6),
                    "cost_basis": round(float(st["cost_basis"]), 4),
                    "market_price": None,
                    "market_value": None,
                    "unrealized_pnl": None,
                    "realized_pnl": round(float(st["realized_pnl"]), 4),
                    "fees": round(float(st["fees"]), 4),
                    "dividends": round(float(st["dividends"]), 4),
                    "strategy_id": st["strategy_id"],
                    "strategy_label_zh": st["strategy_label_zh"],
                    "valuation_status": "UNVALUED",
                    "price_source": px_source,
                    "reason": "MARK_PRICE_UNAVAILABLE",
                }
                unvalued_positions.append(unvalued_entry)
                serialized_positions.append(unvalued_entry)
                continue

            mv = round(qty * m_px, 4)
            upnl = round(mv - float(st["cost_basis"]), 4)
            pnl_pct = round((upnl / float(st["cost_basis"])) * 100.0, 2) if float(st["cost_basis"]) > 1e-9 else 0.0
            valued_holdings_by_ccy[ccy] = valued_holdings_by_ccy.get(ccy, 0.0) + mv
            unrealized_by_ccy[ccy] = unrealized_by_ccy.get(ccy, 0.0) + upnl
            serialized_positions.append(
                {
                    "symbol": sym,
                    "market": st["market"],
                    "currency": ccy,
                    "quantity": qty,
                    "avg_cost": round(float(st["avg_cost"]), 6),
                    "cost_basis": round(float(st["cost_basis"]), 4),
                    "market_price": round(m_px, 6),
                    "market_value": mv,
                    "unrealized_pnl": upnl,
                    "pnl_percent": pnl_pct,
                    "realized_pnl": round(float(st["realized_pnl"]), 4),
                    "fees": round(float(st["fees"]), 4),
                    "dividends": round(float(st["dividends"]), 4),
                    "strategy_id": st["strategy_id"],
                    "strategy_label_zh": st["strategy_label_zh"],
                    "valuation_status": "VALUED",
                    "price_source": px_source,
                }
            )

        all_ccys = sorted(
            set(cash_by_ccy.keys())
            | set(valued_holdings_by_ccy.keys())
            | set(realized_by_ccy.keys())
            | unvalued_ccys
        )
        cash_rounded = {c: round(float(cash_by_ccy.get(c, 0.0)), 4) for c in all_ccys}
        holdings_rounded = {c: round(float(valued_holdings_by_ccy.get(c, 0.0)), 4) for c in all_ccys}
        realized_rounded = {c: round(float(realized_by_ccy.get(c, 0.0)), 4) for c in all_ccys}
        unrealized_rounded: Dict[str, Optional[float]] = {
            c: (None if c in unvalued_ccys else round(float(unrealized_by_ccy.get(c, 0.0)), 4))
            for c in all_ccys
        }
        equity_by_ccy: Dict[str, Optional[float]] = {
            c: (
                None
                if c in unvalued_ccys
                else round(cash_rounded[c] + holdings_rounded[c], 4)
            )
            for c in all_ccys
        }
        valued_equity_excl_unvalued = {
            c: round(cash_rounded[c] + holdings_rounded[c], 4) for c in all_ccys
        }

        # Check multi-currency FX availability for base-currency consolidation & TWR
        base_equity: Optional[float] = None
        if not unvalued_positions:
            acc_base = 0.0
            fx_complete = True
            for c in all_ccys:
                eq_c = equity_by_ccy[c]
                if eq_c is None:
                    fx_complete = False
                    break
                r = _rate_to_base(c)
                if r is None:
                    if abs(eq_c) > 1e-9:
                        fx_complete = False
                        unvalued_positions.append(
                            {
                                "symbol": f"FX:{c}->{base_ccy}",
                                "currency": c,
                                "quantity": eq_c,
                                "reason": "FX_RATE_UNAVAILABLE",
                                "valuation_status": "UNVALUED",
                            }
                        )
                        break
                    continue
                acc_base += eq_c * r
            if fx_complete:
                base_equity = round(acc_base, 4)

        twr_return_pct: Optional[float] = None
        if twr_valid and base_equity is not None:
            if sub_start_val > 1e-9:
                twr_factor *= base_equity / sub_start_val
                twr_return_pct = round((twr_factor - 1.0) * 100.0, 4)
            elif abs(base_equity) <= 1e-9:
                twr_return_pct = 0.0

        reconciled_ok = len(anomalies) == 0

        if persist_snapshot:
            now_dt = _utcnow_naive()
            snap_cash = cash_rounded.get(base_ccy, 0.0)
            snap_holdings = holdings_rounded.get(base_ccy, 0.0)
            snap_upnl = float(unrealized_rounded.get(base_ccy) or 0.0)
            snap_equity = (
                float(equity_by_ccy[base_ccy])
                if equity_by_ccy.get(base_ccy) is not None
                else round(snap_cash + snap_holdings, 4)
            )
            balances_payload = [
                {
                    "currency": c,
                    "total": cash_rounded[c],
                    "available": cash_rounded[c],
                    "frozen": 0.0,
                    "usd_equivalent": cash_rounded[c] if c == "USD" else None,
                }
                for c in all_ccys
            ]
            snap = AccountSnapshot(
                account_id=acct.id,
                base_currency=base_ccy,
                total_equity=snap_equity,
                available_cash=snap_cash,
                holdings_value=snap_holdings,
                unrealized_pnl=snap_upnl,
                balances_json=json.dumps(balances_payload, ensure_ascii=False),
                positions_json=json.dumps(serialized_positions, ensure_ascii=False),
                synced_at=now_dt,
            )
            db.add(snap)
            acct.last_sync_at = now_dt
            acct.status = "ACTIVE"
            acct.last_error = None
            db.commit()

        return {
            "account_id": int(acct.id),
            "account_name": acct.name,
            "broker": acct.broker,
            "book_type": _classify_account_book(acct)[0],
            "base_currency": base_ccy,
            "initial_cash": initial_cash_by_ccy,
            "cash": cash_rounded,
            "holdings_value": holdings_rounded,
            "positions": serialized_positions,
            "unvalued_positions": unvalued_positions,
            "realized_pnl": realized_rounded,
            "unrealized_pnl": unrealized_rounded,
            "fees_total": {c: round(v, 4) for c, v in total_fees_by_ccy.items()},
            "dividends_total": {c: round(v, 4) for c, v in total_dividends_by_ccy.items()},
            "external_cashflows": {c: round(v, 4) for c, v in external_cashflows_by_ccy.items()},
            "equity_by_currency": equity_by_ccy,
            "valued_equity_excl_unvalued": valued_equity_excl_unvalued,
            "equity": base_equity,
            "equity_complete": len(unvalued_positions) == 0,
            "twr_return_pct": twr_return_pct,
            "fills_count": len(fills),
            "events_count": len(events),
            "anomalies": anomalies,
            "reconciled": reconciled_ok,
            "reconciled_at": datetime.now(timezone.utc).isoformat(),
        }
    finally:
        db.close()


def get_risk_policy() -> Dict[str, Any]:
    ensure_trading_tables()
    db = SessionLocal()
    try:
        _, policy = _ensure_defaults(db)
        return _serialize_policy(policy)
    finally:
        db.close()


def update_risk_policy(payload: Dict[str, Any]) -> Dict[str, Any]:
    ensure_trading_tables()
    db = SessionLocal()
    try:
        _, policy = _ensure_defaults(db)

        if "execution_mode" in payload and payload["execution_mode"] is not None:
            mode = str(payload["execution_mode"]).strip().upper()
            if mode not in VALID_EXECUTION_MODES:
                raise ValueError(f"execution_mode 必须为 {', '.join(VALID_EXECUTION_MODES)} 之一。")
            if mode == "LIVE_AUTO" and policy.live_unlocked_at is None:
                raise ValueError("切换至全自动实盘模式（LIVE_AUTO）前，必须先通过实盘确认短语完成显式解锁。")
            policy.execution_mode = mode

        for field_name, (lo, hi) in HARD_LIMIT_BOUNDS.items():
            if field_name in payload and payload[field_name] is not None:
                raw_val = payload[field_name]
                val = int(raw_val) if field_name in ("max_daily_orders", "pending_order_ttl_minutes") else float(raw_val)
                if not (lo <= val <= hi):
                    raise ValueError(f"{field_name} 超出安全硬范围 [{lo}, {hi}]。")
                setattr(policy, field_name, val)

        if float(policy.halve_drawdown_pct) >= float(policy.max_total_drawdown_pct):
            raise ValueError("回撤自动半仓线（halve_drawdown_pct）必须严格小于总回撤熔断线（max_total_drawdown_pct）。")

        if "require_stop_loss" in payload and payload["require_stop_loss"] is not None:
            policy.require_stop_loss = bool(payload["require_stop_loss"])

        if "symbol_whitelist" in payload and payload["symbol_whitelist"] is not None:
            wl = payload["symbol_whitelist"]
            if isinstance(wl, str):
                items = [x.strip().upper() for x in wl.replace("，", ",").split(",") if x.strip()]
            elif isinstance(wl, list):
                items = [str(x).strip().upper() for x in wl if str(x).strip()]
            else:
                raise ValueError("symbol_whitelist 必须为代码数组或逗号分隔字符串。")
            policy.symbol_whitelist_json = json.dumps(list(dict.fromkeys(items)), ensure_ascii=False)

        db.commit()
        db.refresh(policy)
        return _serialize_policy(policy)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def unlock_live_auto(confirmation_phrase: str) -> Dict[str, Any]:
    ensure_trading_tables()
    cleaned = (confirmation_phrase or "").strip().upper()
    if cleaned != LIVE_UNLOCK_PHRASE:
        raise ValueError(f"确认短语不匹配，请精确输入：{LIVE_UNLOCK_PHRASE}")
    db = SessionLocal()
    try:
        _, policy = _ensure_defaults(db)
        policy.live_unlocked_at = _utcnow_naive()
        policy.execution_mode = "LIVE_AUTO"
        db.commit()
        db.refresh(policy)
        return _serialize_policy(policy)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def set_kill_switch(
    *,
    active: bool,
    reason: str = "",
    cancel_open_orders: bool = True,
    local_paper_only: bool = False,
    scope_payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    ensure_trading_tables()
    effective_local_paper_only = bool(local_paper_only or is_local_research_mode())
    db = SessionLocal()
    cancelled_count = 0
    cancelled_order_ids: List[int] = []
    cancel_pending_ids: List[int] = []
    unknown_frozen_ids: List[int] = []
    try:
        if effective_local_paper_only:
            target_acct = None
            raw_acct_id = (scope_payload or {}).get("account_id") if isinstance(scope_payload, dict) else None
            if raw_acct_id is not None:
                try:
                    target_acct = db.query(BrokerAccount).filter_by(id=int(raw_acct_id)).first()
                except (TypeError, ValueError):
                    target_acct = None
            enforce_local_paper_kill_switch_payload(scope_payload, account=target_acct)

        _, policy = _ensure_defaults(db)
        policy.kill_switch_active = bool(active)
        if active:
            default_reason = (
                "用户手动触发本地模拟盘急停（local_paper Kill-Switch）"
                if effective_local_paper_only
                else "用户手动触发一键急停（Kill-Switch）"
            )
            policy.kill_switch_reason = (reason or default_reason)[:250]
            policy.kill_switch_triggered_at = _utcnow_naive()
            if not effective_local_paper_only:
                policy.live_unlocked_at = None
                # Also downgrade LIVE_AUTO -> SEMI_AUTO immediately for safety
                if policy.execution_mode == "LIVE_AUTO":
                    policy.execution_mode = "SEMI_AUTO"

            unknown_q = db.query(ExecutionOrder).filter(ExecutionOrder.status == "UNKNOWN_OUTCOME")
            if effective_local_paper_only:
                unknown_q = unknown_q.filter(
                    ExecutionOrder.broker == "local_paper",
                    ExecutionOrder.environment == "PAPER",
                )
            unknown_frozen_ids = [r.id for r in unknown_q.all()]
            if cancel_open_orders:
                pending_q = db.query(ExecutionOrder).filter(
                    ExecutionOrder.status.in_(["PENDING_CONFIRM", "SUBMITTED", "PARTIALLY_FILLED"])
                )
                if effective_local_paper_only:
                    pending_q = pending_q.filter(
                        ExecutionOrder.broker == "local_paper",
                        ExecutionOrder.environment == "PAPER",
                    )
                pending = pending_q.all()
                for ord_row in pending:
                    final_status = "CANCELLED"
                    if ord_row.status in ("SUBMITTED", "PARTIALLY_FILLED") and ord_row.broker_order_id:
                        acct = db.query(BrokerAccount).filter_by(id=ord_row.account_id).first()
                        if acct is not None:
                            if effective_local_paper_only and (
                                str(acct.broker or "").lower() != "local_paper"
                                or str(acct.environment or "").upper() != "PAPER"
                            ):
                                continue
                            try:
                                adapter = _build_adapter(acct)
                                cancel_res = adapter.cancel_order(ord_row.broker_order_id, symbol=ord_row.symbol)
                                if isinstance(cancel_res, dict) and (
                                    str(cancel_res.get("state") or "").lower() in ("cancelling", "canceling", "cancel_pending")
                                    or cancel_res.get("cancel_pending") is True
                                ):
                                    final_status = "CANCEL_PENDING"
                            except Exception as exc:
                                logger.warning("Kill-switch remote cancel failed for %s: %s", ord_row.id, exc)
                                if _is_unknown_outcome_exception(exc):
                                    final_status = "CANCEL_PENDING"
                                elif "already filled" in str(exc).lower():
                                    final_status = "FILLED"
                    _apply_order_fill_delta_to_strategy_position(db, ord_row)
                    ord_row.status = final_status
                    if final_status == "CANCELLED":
                        ord_row.reject_reason = f"Kill-Switch 急停自动撤单：{policy.kill_switch_reason}"
                        cancelled_count += 1
                        cancelled_order_ids.append(ord_row.id)
                    elif final_status == "CANCEL_PENDING":
                        ord_row.reject_reason = f"Kill-Switch 撤单挂起（CANCEL_PENDING）：{policy.kill_switch_reason}"
                        cancel_pending_ids.append(ord_row.id)
        else:
            policy.kill_switch_reason = None
            policy.kill_switch_triggered_at = None

        db.commit()
        db.refresh(policy)

        corr = get_correlation_context()
        metrics_registry.increment(
            "trading",
            "oms_kill_switch_trips_total",
            1.0,
            labels={"status": "activated" if active else "deactivated"},
        )
        emit_structured_event(
            "trading",
            "kill_switch_state_changed",
            level="WARNING" if active else "INFO",
            fields={
                "active": bool(active),
                "local_paper_only": effective_local_paper_only,
                "cancelled_orders": cancelled_count,
                "cancel_pending_orders": len(cancel_pending_ids),
                "unknown_frozen_orders": len(unknown_frozen_ids),
                "liquidates_existing_positions": False,
            },
        )

        halted_bots = 0
        if active and not effective_local_paper_only:
            try:
                from trading.bot_runner import halt_all_running_bots

                halted_bots = halt_all_running_bots(policy.kill_switch_reason or "全局 Kill-Switch 急停")
            except Exception:
                pass
            try:
                from sentinel.notify import dispatch_unified_notification

                dispatch_unified_notification(
                    event_category="KILL_SWITCH",
                    level="L1",
                    symbol="RISK",
                    title="全局 Kill-Switch 急停已触发",
                    text_body=f"原因：{policy.kill_switch_reason}；已撤销/中止 {cancelled_count} 笔挂单，暂停 {halted_bots} 个自动机器人。",
                    channels=["email", "pushplus", "telegram", "bark", "discord"],
                )
            except Exception:
                pass
            try:
                from trend.monitor import dispatch_webhook_message, get_webhook_settings_public

                wh = get_webhook_settings_public()
                if wh.get("enabled") and wh.get("configured"):
                    dispatch_webhook_message(
                        title="全局 Kill-Switch 急停已触发",
                        summary=f"原因：{policy.kill_switch_reason}；已撤销/中止 {cancelled_count} 笔挂单，暂停 {halted_bots} 个自动机器人。",
                        symbol="RISK",
                        change_type="KILL_SWITCH",
                    )
            except Exception:
                pass

        scope_note = (
            "本地研究模式下急停仅作用于本地模拟盘（local_paper）：冻结模拟盘新开仓并撤销模拟盘在途/待确认挂单，不触碰真实券商账户或云端机器人。"
            if effective_local_paper_only
            else (
                "急停立即冻结一切新开仓、撤销未成交与部分成交挂单、暂停全部运行中机器人并重锁 LIVE_AUTO；"
                "为避免恐慌性市价冲击，不会在未经人工确认下强平已有现货持仓。"
            )
        )
        return {
            "policy": _serialize_policy(policy),
            "cancelled_orders": cancelled_count,
            "halted_bots": halted_bots,
            "audit": {
                "active": bool(active),
                "local_paper_only": effective_local_paper_only,
                "reason": policy.kill_switch_reason,
                "triggered_at": _iso_utc(policy.kill_switch_triggered_at),
                "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
                "trace_id": corr.get("trace_id") or resolve_trace_id(None),
                "request_id": corr.get("request_id"),
                "cancelled_order_ids": cancelled_order_ids,
                "cancel_pending_order_ids": cancel_pending_ids,
                "unknown_frozen_order_ids": unknown_frozen_ids,
            },
            "scope": {
                "local_paper_only": effective_local_paper_only,
                "blocks_new_entries": bool(active),
                "cancels_open_and_partial_orders": bool(active and cancel_open_orders),
                "halts_running_bots": bool(active and not effective_local_paper_only),
                "relocks_live_auto": bool(active and not effective_local_paper_only),
                "liquidates_existing_positions": False,
                "summary_zh": scope_note,
                "scope_note_zh": scope_note,
            },
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _resolve_mark_price(canonical: str) -> tuple[float, str, bool]:
    """Resolve a trustworthy *current* mark price for risk valuation.

    Preference: realtime quote -> last closed daily bar. A cached fill price is never
    returned here, because that is exactly what let a -50% move keep reporting the old
    equity. Returns `(0.0, "UNAVAILABLE", True)` when nothing trustworthy exists, and
    callers must then fail closed on new exposure.
    """
    try:
        quote = gateway.get_quote(canonical)
    except Exception:
        quote = None
    if isinstance(quote, dict):
        quality = str(quote.get("quality_status") or "").strip().upper()
        contract_status = str(quote.get("status") or "").strip().upper()
        try:
            price = float(quote.get("price") or 0.0)
        except (TypeError, ValueError):
            price = 0.0
        if (
            price > 0.0
            and quality not in ("STALE", "UNAVAILABLE")
            and contract_status not in ("STALE", "UNAVAILABLE")
        ):
            return price, f"QUOTE_{quality or 'LIVE'}", False
    try:
        bars = gateway.get_historical_bars(canonical, period="5d", interval="1d", closed_only=True) or []
    except Exception:
        bars = []
    for bar in reversed(bars):
        try:
            close = float(bar.get("close") or 0.0)
        except (TypeError, ValueError):
            continue
        if close > 0.0:
            return close, "CLOSED_BAR", False
    return 0.0, "UNAVAILABLE", True


def _load_account_risk_context(
    db,
    account: BrokerAccount,
    symbol: str,
) -> Dict[str, Any]:
    """Gather current equity, existing symbol exposure, day-start equity, peak equity & today's orders.

    P0-1 fix: holdings are re-marked to the freshest trustworthy market price on every
    call instead of reusing the snapshot's fill-time mark. If any holding cannot be
    priced, `equity_unreliable` becomes True and RiskGuard fails closed on new exposure.
    """
    snap = (
        db.query(AccountSnapshot)
        .filter_by(account_id=account.id)
        .order_by(AccountSnapshot.synced_at.desc(), AccountSnapshot.id.desc())
        .first()
    )
    if snap is None and account.broker == "local_paper":
        adapter = _build_adapter(account)
        snap = _persist_snapshot(db, account, adapter.fetch_balances(), adapter.fetch_positions())

    current_equity = float(snap.total_equity) if snap is not None else 0.0
    total_holdings_value = float(snap.holdings_value) if snap is not None else 0.0
    existing_qty = 0.0
    existing_val = 0.0
    held_symbols: List[str] = []
    repriced_holdings_value = 0.0
    unpriced_symbols: List[str] = []
    mark_prices: Dict[str, Dict[str, Any]] = {}
    if snap is not None:
        snap_base = "USD" if (snap.base_currency or "USD").upper() in ("USD", "USDT", "USDC") else (snap.base_currency or "USD").upper()
        fx_rates_cache = None
        for p in _parse_json(snap.positions_json, []):
            p_sym = str(p.get("symbol") or "").strip().upper()
            p_qty = float(p.get("quantity") or 0.0)
            if p_sym and p_qty > 1e-9 and p_sym not in held_symbols:
                held_symbols.append(p_sym)
            if not p_sym or p_qty <= 1e-9:
                continue

            raw_mv = float(p.get("market_value") or 0.0)
            mark = mark_prices.get(p_sym)
            if mark is None:
                price_val, price_src, price_stale = _resolve_mark_price(p_sym)
                mark = {"price": price_val, "source": price_src, "stale": price_stale}
                mark_prices[p_sym] = mark
            if float(mark["price"]) > 0.0 and not bool(mark["stale"]):
                fresh_mv = p_qty * float(mark["price"])
                mark_stale = False
            else:
                # Keep the last recorded value only so the number stays explainable,
                # but record that it is NOT trustworthy.
                fresh_mv = raw_mv
                mark_stale = True
            if mark_stale and p_sym not in unpriced_symbols:
                unpriced_symbols.append(p_sym)

            p_ccy_raw = str(p.get("currency") or snap_base).upper()
            p_ccy = "USD" if p_ccy_raw in ("USD", "USDT", "USDC") else p_ccy_raw
            if p_ccy != snap_base and fresh_mv != 0.0:
                from services.fx_rates import cross_rate, get_units_per_usd_snapshot

                if fx_rates_cache is None:
                    fx_rates_cache = get_units_per_usd_snapshot()["rates_per_usd"]
                fresh_mv = fresh_mv * cross_rate(p_ccy, snap_base, fx_rates_cache)
            repriced_holdings_value += fresh_mv

            if p_sym == symbol.upper():
                existing_qty += p_qty
                existing_val += fresh_mv

    if snap is not None:
        # Only the holdings component is re-marked; the cash/other component of the
        # snapshot equity is preserved so this stays a valuation fix, not a cash rewrite.
        current_equity = max(
            0.0,
            float(current_equity) - float(total_holdings_value) + float(repriced_holdings_value),
        )
        total_holdings_value = float(repriced_holdings_value)

    now = _utcnow_naive()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    first_today_snap = (
        db.query(AccountSnapshot)
        .filter(AccountSnapshot.account_id == account.id, AccountSnapshot.synced_at >= day_start)
        .order_by(AccountSnapshot.synced_at.asc(), AccountSnapshot.id.asc())
        .first()
    )
    day_start_equity = float(first_today_snap.total_equity) if first_today_snap else current_equity

    all_snaps = (
        db.query(AccountSnapshot.total_equity)
        .filter(AccountSnapshot.account_id == account.id)
        .all()
    )
    peak_equity = max([current_equity, *[float(r[0] or 0.0) for r in all_snaps]])

    today_orders = (
        db.query(ExecutionOrder)
        .filter(
            ExecutionOrder.account_id == account.id,
            ExecutionOrder.created_at >= day_start,
            ExecutionOrder.status.in_(["SUBMITTED", "FILLED", "PENDING_CONFIRM"]),
        )
        .count()
    )

    same_day_buys = (
        db.query(ExecutionOrder.filled_qty, ExecutionOrder.quantity)
        .filter(
            ExecutionOrder.account_id == account.id,
            ExecutionOrder.symbol == symbol.upper(),
            ExecutionOrder.side == "BUY",
            ExecutionOrder.status == "FILLED",
            ExecutionOrder.created_at >= day_start,
        )
        .all()
    )
    same_day_bought_qty = sum(float(r[0] or r[1] or 0.0) for r in same_day_buys)

    return {
        "current_equity": current_equity,
        "total_holdings_value": total_holdings_value,
        "existing_qty": existing_qty,
        "existing_val": existing_val,
        "held_symbols": held_symbols,
        "same_day_bought_qty": same_day_bought_qty,
        "day_start_equity": day_start_equity,
        "peak_equity": peak_equity,
        "today_order_count": today_orders,
        # P0-1: provenance of the marks used to derive `current_equity`. Truthy
        # `equity_unreliable` means at least one holding had no trustworthy price and
        # the equity number must not be used to authorise new exposure.
        "equity_unreliable": bool(unpriced_symbols),
        "unpriced_symbols": list(unpriced_symbols),
        "holdings_mark_value": round(float(repriced_holdings_value), 4),
        "mark_prices": mark_prices,
    }


REFERENCE_PRICE_MAX_DEVIATION_RATIO = 0.05


def _resolve_authoritative_market_price(canonical: str) -> float:
    """Fetch authoritative server-side market price for order pricing & validation.

    NEVER falls back to client-supplied reference_price or limit_price.
    Rejects missing, zero, UNAVAILABLE, or STALE quotes explicitly.
    """
    try:
        quote = gateway.get_quote(canonical)
    except Exception as exc:
        raise QuantPilotHttpError(
            status_code=503,
            code="MARKET_QUOTE_UNAVAILABLE",
            detail=f"标的 {canonical} 服务端行情获取失败或超时（{type(exc).__name__}），未创建或成交任何委托。",
        ) from exc

    if not isinstance(quote, dict):
        raise QuantPilotHttpError(
            status_code=503,
            code="MARKET_QUOTE_UNAVAILABLE",
            detail=f"标的 {canonical} 服务端行情暂不可用，无法核验市价参考，未创建或成交任何委托。",
        )

    quality = str(quote.get("quality_status") or "").strip().upper()
    contract_status = str(quote.get("status") or "").strip().upper()
    if quality == "STALE" or contract_status == "STALE":
        raise QuantPilotHttpError(
            status_code=503,
            code="MARKET_QUOTE_STALE",
            detail=f"标的 {canonical} 服务端行情已失效（STALE），已拒绝撮合并未记录成交，请刷新行情后重试。",
        )
    if quality == "UNAVAILABLE" or contract_status == "UNAVAILABLE":
        raise QuantPilotHttpError(
            status_code=503,
            code="MARKET_QUOTE_UNAVAILABLE",
            detail=f"标的 {canonical} 服务端行情不可用（UNAVAILABLE），无法核验市价参考，未创建或成交任何委托。",
        )

    try:
        price = float(quote.get("price") or 0.0)
    except (TypeError, ValueError):
        price = 0.0
    if price <= 0.0:
        raise QuantPilotHttpError(
            status_code=503,
            code="MARKET_QUOTE_UNAVAILABLE",
            detail=f"标的 {canonical} 服务端返回无效价格，无法核验市价参考，未创建或成交任何委托。",
        )
    return price


def submit_order_intent(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Validate, risk-check, and route a trade order intent according to the 3-tier safety policy."""
    client_order_id = str(payload.get("client_order_id") or f"QP-{uuid.uuid4().hex[:14].upper()}").strip()[:96]
    with _client_order_id_lock(client_order_id):
        return _submit_order_intent_impl(payload, client_order_id)


def _submit_order_intent_impl(payload: Dict[str, Any], client_order_id: str) -> Dict[str, Any]:
    ensure_trading_tables()
    raw_sym = str(payload.get("symbol") or "").strip().upper()
    if not raw_sym:
        raise ValueError("缺少交易标的代码（symbol）。")
    ident = resolve_symbol_identity(raw_sym)
    canonical = ident["canonical"]
    market = ident["market"]
    currency = str(payload.get("currency") or ident["currency"]).upper()

    side = str(payload.get("side") or "BUY").strip().upper()
    if side not in ("BUY", "SELL"):
        raise ValueError("交易方向必须为 BUY 或 SELL。")

    order_type = str(payload.get("order_type") or "LIMIT").strip().upper()
    if order_type not in ("LIMIT", "MARKET"):
        raise ValueError("委托类型必须为 LIMIT 或 MARKET。")

    try:
        quantity = float(payload.get("quantity"))
    except (TypeError, ValueError) as exc:
        raise ValueError("quantity 必须为有效数字。") from exc

    limit_price_raw = payload.get("limit_price")
    limit_price = float(limit_price_raw) if limit_price_raw not in (None, "") else None
    if limit_price is not None and limit_price <= 0:
        raise ValueError("限价必须大于 0；当前价格不可用，未创建或发送任何委托。")
    if order_type == "LIMIT" and limit_price is None:
        raise ValueError("限价单必须指定大于 0 的限价（limit_price）；当前价格不可用，未创建或发送任何委托。")

    ref_price_raw = payload.get("reference_price")
    client_ref_price: Optional[float] = None
    if ref_price_raw not in (None, ""):
        try:
            client_ref_price = float(ref_price_raw)
        except (TypeError, ValueError) as exc:
            raise ValueError("reference_price 必须为有效数字。") from exc
        if client_ref_price <= 0:
            raise ValueError("reference_price 必须大于 0。")

    sl_raw = payload.get("stop_loss_price")
    stop_loss = float(sl_raw) if sl_raw not in (None, "") else None
    tp_raw = payload.get("take_profit_price")
    take_profit = float(tp_raw) if tp_raw not in (None, "") else None

    source = str(payload.get("source") or "MANUAL").strip().upper()[:32]
    strategy_id = str(payload.get("strategy_id") or "").strip()[:64] or None
    ver_id_raw = payload.get("strategy_version_id")
    strategy_version_id = int(ver_id_raw) if ver_id_raw not in (None, "") else None
    appr_id_raw = payload.get("approval_id")
    approval_id = int(appr_id_raw) if appr_id_raw not in (None, "") else None
    bot_id_raw = payload.get("bot_id")
    bot_id = int(bot_id_raw) if bot_id_raw not in (None, "") else None
    close_reason = str(payload.get("close_reason") or "").strip().upper()[:48] or None
    note = str(payload.get("note") or "").strip()[:250] or None

    veto_result = payload.get("veto_result") if isinstance(payload.get("veto_result"), dict) else None
    laws_result = payload.get("laws_result") if isinstance(payload.get("laws_result"), dict) else None
    entry_snapshot = payload.get("entry_snapshot") if isinstance(payload.get("entry_snapshot"), dict) else None
    force_human_confirm = bool(payload.get("force_human_confirm", False)) or bool(
        veto_result and veto_result.get("force_human_confirm")
    )

    if is_local_research_mode():
        raw_req_broker = str(payload.get("broker") or "").strip().lower()
        raw_req_env = str(payload.get("environment") or "").strip().upper()
        if (raw_req_broker and raw_req_broker != "local_paper") or (raw_req_env and raw_req_env != "PAPER"):
            raise QuantPilotHttpError(
                status_code=403,
                code="LOCAL_ADMIN_FORBIDDEN",
                detail="LOCAL_ADMIN_FORBIDDEN",
            )

    db = SessionLocal()
    try:
        default_acct, policy = _ensure_defaults(db)

        account_id = payload.get("account_id")
        if account_id is not None:
            acct = db.query(BrokerAccount).filter_by(id=int(account_id)).first()
            if acct is None:
                raise LookupError("指定的交易账户不存在。")
        else:
            acct = default_acct

        enforce_local_paper_account_scope(acct)

        # Idempotency check (after validating target account scope so forbidden accounts never leak/replay)
        existing = db.query(ExecutionOrder).filter_by(client_order_id=client_order_id).first()
        if existing is not None:
            enforce_local_paper_order_scope(existing, acct)
            return {
                "duplicate": True,
                "order": _serialize_order(existing),
                "risk_evaluation": _parse_json(existing.risk_check_json, None),
                "laws_evaluation": _parse_json(getattr(existing, "laws_json", None), None),
            }

        # Authoritative server-side market reference price (never trusts client reference_price or limit_price)
        ref_price = _resolve_authoritative_market_price(canonical)
        if client_ref_price is not None:
            deviation_ratio = abs(client_ref_price - ref_price) / ref_price
            if deviation_ratio > REFERENCE_PRICE_MAX_DEVIATION_RATIO:
                raise QuantPilotHttpError(
                    status_code=400,
                    code="REFERENCE_PRICE_DEVIATION_EXCEEDED",
                    detail=(
                        f"客户端参考价 {client_ref_price:.4f} 与服务端权威行情价 {ref_price:.4f} "
                        f"偏差 {deviation_ratio * 100:.2f}% 超过 {REFERENCE_PRICE_MAX_DEVIATION_RATIO * 100:.0f}% 阈值，已拒绝委托。"
                    ),
                )

        if laws_result is None and bool(payload.get("enforce_trade_laws")) and side == "BUY":
            from trading.trade_laws import evaluate_symbol_trade_laws

            laws_result = evaluate_symbol_trade_laws(
                {
                    **payload,
                    "symbol": canonical,
                    "side": side,
                    "entry_price": limit_price or ref_price,
                    "stop_loss_price": stop_loss,
                    "take_profit_price": take_profit,
                    "quantity": quantity,
                }
            )

        orig_quantity = quantity
        veto_mult = 0.5 if (veto_result and veto_result.get("decision") == "REDUCE_HALF" and side == "BUY") else 1.0
        laws_mult = 1.0
        if laws_result and laws_result.get("verdict") == "GO_SMALLER" and side == "BUY":
            try:
                lm = float(laws_result.get("size_factor") or 1.0)
                if 0.0 < lm < 1.0:
                    laws_mult = lm
            except (TypeError, ValueError):
                laws_mult = 0.5

        pre_mult = min(veto_mult, laws_mult)
        if pre_mult < 1.0 and side == "BUY":
            if market == "crypto":
                quantity = max(0.0001, round(orig_quantity * pre_mult, 6))
            elif orig_quantity >= 2:
                scaled_pre = quantize_order_quantity(orig_quantity * pre_mult, market, side)
                quantity = scaled_pre if scaled_pre > 0 else max(1.0, float(int(orig_quantity * pre_mult)) or 1.0)
            tags: List[str] = []
            if veto_mult < 1.0:
                tags.append("[AI Veto 半仓保护]")
            if laws_mult < 1.0:
                tags.append(f"[法则缩仓 {laws_mult:.2f}x]")
            tag_str = " ".join(tags)
            note = f"{tag_str} {note}"[:250] if note else tag_str

        # M4 Freeze-on-Unknown Guard (HZ-08 / T01 / F22): block duplicate submissions while any
        # UNKNOWN_OUTCOME order exists for (account_id, symbol) until reconciled against venue!
        frozen_unknown = _find_frozen_unknown_orders(db, acct.id, canonical)
        if frozen_unknown:
            frozen_ids = [o.id for o in frozen_unknown]
            freeze_msg = (
                f"UNKNOWN_OUTCOME_FREEZE: 账户 {acct.name} 标的 {canonical} 存在未核实的超时冻结委托"
                f"（order_ids={frozen_ids}），已禁止重复提交，请先执行账户对账（reconcile）按 client_order_id 查证。"
            )[:300]
            freeze_eval = {
                "allowed": False,
                "code": "UNKNOWN_OUTCOME_FREEZE",
                "summary": freeze_msg,
                "frozen_order_ids": frozen_ids,
            }
            frozen_blocked = ExecutionOrder(
                client_order_id=client_order_id,
                account_id=acct.id,
                broker=acct.broker,
                environment=acct.environment,
                strategy_id=strategy_id,
                strategy_version_id=strategy_version_id,
                approval_id=approval_id,
                bot_id=bot_id,
                source=source,
                symbol=canonical,
                market=market,
                side=side,
                order_type=order_type,
                quantity=quantity,
                limit_price=limit_price,
                reference_price=ref_price,
                stop_loss_price=stop_loss,
                take_profit_price=take_profit,
                currency=currency,
                status="RISK_REJECTED",
                reject_reason=freeze_msg,
                close_reason=close_reason,
                risk_check_json=json.dumps(freeze_eval, ensure_ascii=False),
                veto_json=json.dumps(veto_result, ensure_ascii=False) if veto_result else None,
                laws_json=json.dumps(laws_result, ensure_ascii=False) if laws_result else None,
                entry_snapshot_json=json.dumps(entry_snapshot, ensure_ascii=False) if entry_snapshot else None,
                note=note,
            )
            db.add(frozen_blocked)
            db.commit()
            db.refresh(frozen_blocked)
            metrics_registry.increment(
                "trading",
                "oms_unknown_outcome_freeze_blocks_total",
                1.0,
                labels={"broker": acct.broker, "environment": acct.environment},
            )
            return {
                "duplicate": False,
                "frozen_by_unknown_outcome": True,
                "order": _serialize_order(frozen_blocked),
                "risk_evaluation": freeze_eval,
                "veto_evaluation": veto_result,
                "laws_evaluation": laws_result,
            }

        # M4 Non-bypassable Per-Strategy Independent Live Approval Gate on LIVE opening strategy orders
        if (
            str(acct.environment or "").upper() == "LIVE"
            and side == "BUY"
            and (strategy_id is not None or strategy_version_id is not None or approval_id is not None or source == "BOT")
        ):
            from strategy_lab.registry import verify_strategy_live_approval

            try:
                appr_meta = verify_strategy_live_approval(
                    db,
                    account_id=int(acct.id),
                    account_environment=acct.environment,
                    strategy_id=strategy_id,
                    strategy_version_id=strategy_version_id,
                    approval_id=approval_id,
                    symbol=canonical,
                    order_notional=float(quantity) * float(limit_price or ref_price or 0.0),
                )
                if appr_meta:
                    approval_id = int(appr_meta["id"])
                    strategy_version_id = int(appr_meta["strategy_version_id"])
            except ValueError as exc:
                appr_reason = str(exc)[:300]
                appr_blocked = ExecutionOrder(
                    client_order_id=client_order_id,
                    account_id=acct.id,
                    broker=acct.broker,
                    environment=acct.environment,
                    strategy_id=strategy_id,
                    strategy_version_id=strategy_version_id,
                    approval_id=approval_id,
                    bot_id=bot_id,
                    source=source,
                    symbol=canonical,
                    market=market,
                    side=side,
                    order_type=order_type,
                    quantity=quantity,
                    limit_price=limit_price,
                    reference_price=ref_price,
                    stop_loss_price=stop_loss,
                    take_profit_price=take_profit,
                    currency=currency,
                    status="RISK_REJECTED",
                    reject_reason=appr_reason,
                    close_reason=close_reason,
                    risk_check_json=json.dumps({"allowed": False, "summary": appr_reason, "code": "STRATEGY_APPROVAL_REQUIRED"}, ensure_ascii=False),
                    veto_json=json.dumps(veto_result, ensure_ascii=False) if veto_result else None,
                    laws_json=json.dumps(laws_result, ensure_ascii=False) if laws_result else None,
                    entry_snapshot_json=json.dumps(entry_snapshot, ensure_ascii=False) if entry_snapshot else None,
                    note=note,
                )
                db.add(appr_blocked)
                db.commit()
                db.refresh(appr_blocked)
                return {
                    "duplicate": False,
                    "order": _serialize_order(appr_blocked),
                    "risk_evaluation": {"allowed": False, "summary": appr_reason, "code": "STRATEGY_APPROVAL_REQUIRED"},
                    "veto_evaluation": veto_result,
                    "laws_evaluation": laws_result,
                }

        # Record & halt immediately if AI Black-Swan Veto explicitly blocked the entry
        if veto_result and veto_result.get("decision") == "VETO_BLOCK" and side == "BUY":
            veto_reason = str(veto_result.get("reason") or "AI 黑天鹅 Veto 拦截开仓")[:300]
            blocked_row = ExecutionOrder(
                client_order_id=client_order_id,
                account_id=acct.id,
                broker=acct.broker,
                environment=acct.environment,
                strategy_id=strategy_id,
                strategy_version_id=strategy_version_id,
                approval_id=approval_id,
                bot_id=bot_id,
                source=source,
                symbol=canonical,
                market=market,
                side=side,
                order_type=order_type,
                quantity=quantity,
                limit_price=limit_price,
                reference_price=ref_price,
                stop_loss_price=stop_loss,
                take_profit_price=take_profit,
                currency=currency,
                status="VETO_BLOCKED",
                reject_reason=veto_reason,
                close_reason=close_reason,
                veto_json=json.dumps(veto_result, ensure_ascii=False),
                laws_json=json.dumps(laws_result, ensure_ascii=False) if laws_result else None,
                entry_snapshot_json=json.dumps(entry_snapshot, ensure_ascii=False) if entry_snapshot else None,
                note=note,
            )
            db.add(blocked_row)
            db.commit()
            db.refresh(blocked_row)
            return {
                "duplicate": False,
                "order": _serialize_order(blocked_row),
                "risk_evaluation": None,
                "veto_evaluation": veto_result,
                "laws_evaluation": laws_result,
            }

        # Record & halt immediately if Post-LLM Trading Laws returned NO_GO
        if laws_result and laws_result.get("verdict") == "NO_GO" and side == "BUY":
            laws_reason = str(laws_result.get("summary") or "交易台确定性法则否决开仓")[:300]
            laws_blocked_row = ExecutionOrder(
                client_order_id=client_order_id,
                account_id=acct.id,
                broker=acct.broker,
                environment=acct.environment,
                strategy_id=strategy_id,
                strategy_version_id=strategy_version_id,
                approval_id=approval_id,
                bot_id=bot_id,
                source=source,
                symbol=canonical,
                market=market,
                side=side,
                order_type=order_type,
                quantity=quantity,
                limit_price=limit_price,
                reference_price=ref_price,
                stop_loss_price=stop_loss,
                take_profit_price=take_profit,
                currency=currency,
                status="LAWS_BLOCKED",
                reject_reason=laws_reason,
                close_reason=close_reason,
                veto_json=json.dumps(veto_result, ensure_ascii=False) if veto_result else None,
                laws_json=json.dumps(laws_result, ensure_ascii=False),
                entry_snapshot_json=json.dumps(entry_snapshot, ensure_ascii=False) if entry_snapshot else None,
                note=note,
            )
            db.add(laws_blocked_row)
            db.commit()
            db.refresh(laws_blocked_row)
            return {
                "duplicate": False,
                "order": _serialize_order(laws_blocked_row),
                "risk_evaluation": None,
                "veto_evaluation": veto_result,
                "laws_evaluation": laws_result,
            }

        # V5.3 / Phase 4 Per-Strategy Position Ownership Hard Guard:
        # Prevent Strategy A from selling manual core holdings ("manual") or Strategy B's shares!
        if side == "SELL" and strategy_id and str(strategy_id).strip().lower() != "manual":
            from engine.deployments.ownership_and_audit import check_strategy_sell_ownership

            ownership_block = check_strategy_sell_ownership(
                db,
                account_id=acct.id,
                strategy_id=strategy_id,
                strategy_version_id=strategy_version_id,
                symbol=canonical,
                sell_qty=float(quantity),
            )
            if ownership_block is not None:
                own_reason = str(ownership_block["summary"])[:300]
                own_blocked_row = ExecutionOrder(
                    client_order_id=client_order_id,
                    account_id=acct.id,
                    broker=acct.broker,
                    environment=acct.environment,
                    strategy_id=strategy_id,
                    strategy_version_id=strategy_version_id,
                    approval_id=approval_id,
                    bot_id=bot_id,
                    source=source,
                    symbol=canonical,
                    market=market,
                    side=side,
                    order_type=order_type,
                    quantity=quantity,
                    limit_price=limit_price,
                    reference_price=ref_price,
                    stop_loss_price=stop_loss,
                    take_profit_price=take_profit,
                    currency=currency,
                    status="RISK_REJECTED",
                    reject_reason=own_reason,
                    close_reason=close_reason,
                    risk_check_json=json.dumps(ownership_block, ensure_ascii=False),
                    veto_json=json.dumps(veto_result, ensure_ascii=False) if veto_result else None,
                    laws_json=json.dumps(laws_result, ensure_ascii=False) if laws_result else None,
                    entry_snapshot_json=json.dumps(entry_snapshot, ensure_ascii=False) if entry_snapshot else None,
                    note=note,
                )
                db.add(own_blocked_row)
                db.commit()
                db.refresh(own_blocked_row)
                return {
                    "duplicate": False,
                    "order": _serialize_order(own_blocked_row),
                    "risk_evaluation": ownership_block,
                    "veto_evaluation": veto_result,
                    "laws_evaluation": laws_result,
                }

        req = OrderRequest(
            client_order_id=client_order_id,
            symbol=canonical,
            market=market,
            side=side,
            order_type=order_type,
            quantity=quantity,
            reference_price=ref_price,
            limit_price=limit_price,
            stop_loss_price=stop_loss,
            take_profit_price=take_profit,
            currency=currency,
            note=note or "",
        )

        ctx = _load_account_risk_context(db, acct, canonical)
        policy_dict = _serialize_policy(policy)
        is_closing_request = side == "SELL" and ctx["existing_qty"] >= max(0.0, quantity - 1e-9)
        avg_daily_volume = None if is_closing_request else _estimate_20d_adv(canonical)
        risk_eval = RiskGuard.evaluate(
            order_req=req,
            account_broker=acct.broker,
            account_environment=acct.environment,
            account_access_mode=acct.access_mode,
            policy=policy_dict,
            current_equity=ctx["current_equity"],
            existing_symbol_qty=ctx["existing_qty"],
            existing_symbol_value=ctx["existing_val"],
            total_holdings_value=ctx["total_holdings_value"],
            avg_daily_volume=avg_daily_volume,
            require_liquidity_data=True,
            same_day_bought_qty=ctx["same_day_bought_qty"],
            day_start_equity=ctx["day_start_equity"],
            peak_equity=ctx["peak_equity"],
            today_order_count=ctx["today_order_count"],
            already_confirmed=False,
            held_symbols=ctx["held_symbols"],
            prices_unreliable=bool(ctx.get("equity_unreliable")),
        )

        # Apply non-redistributing graduated drawdown halving (non-compounding with prior 0.5x cut)
        eff_total_mult = min(pre_mult, float(risk_eval.size_multiplier))
        if risk_eval.allowed and eff_total_mult < pre_mult - 1e-6 and side == "BUY":
            scaled_qty = quantize_order_quantity(orig_quantity * eff_total_mult, market, side)
            if scaled_qty > 0:
                quantity = scaled_qty
                req.quantity = scaled_qty
                tag = f"[分级回撤减半 {risk_eval.size_multiplier:g}x]"
                note = f"{tag} {note}"[:250] if note else tag
                req.note = note

        # Auto-trip global Kill-Switch if total drawdown breached
        if risk_eval.auto_trigger_kill_switch:
            policy.kill_switch_active = True
            policy.kill_switch_reason = (risk_eval.kill_switch_reason or "总回撤自动熔断")[:250]
            policy.kill_switch_triggered_at = _utcnow_naive()
            policy.live_unlocked_at = None
            if policy.execution_mode == "LIVE_AUTO":
                policy.execution_mode = "SEMI_AUTO"

        force_all_sides = bool(payload.get("force_human_confirm_all_sides")) or source == "TRADINGVIEW_WEBHOOK"
        needs_human = bool(
            risk_eval.requires_human_confirmation
            or force_all_sides
            or (force_human_confirm and side == "BUY")
        )
        row_status = (
            "RISK_REJECTED"
            if not risk_eval.allowed
            else ("PENDING_CONFIRM" if needs_human else "SUBMITTED")
        )

        from services.fx_rates import serialize_fx_rates_anchor

        order_row = ExecutionOrder(
            client_order_id=client_order_id,
            account_id=acct.id,
            broker=acct.broker,
            environment=acct.environment,
            strategy_id=strategy_id,
            strategy_version_id=strategy_version_id,
            approval_id=approval_id,
            bot_id=bot_id,
            source=source,
            symbol=canonical,
            market=market,
            side=side,
            order_type=order_type,
            quantity=quantity,
            limit_price=limit_price,
            reference_price=ref_price,
            stop_loss_price=stop_loss,
            take_profit_price=take_profit,
            currency=currency,
            status=row_status,
            reject_reason=None if risk_eval.allowed else risk_eval.summary[:300],
            close_reason=close_reason,
            risk_check_json=json.dumps(risk_eval.to_dict(), ensure_ascii=False),
            veto_json=json.dumps(veto_result, ensure_ascii=False) if veto_result else None,
            laws_json=json.dumps(laws_result, ensure_ascii=False) if laws_result else None,
            entry_snapshot_json=json.dumps(entry_snapshot, ensure_ascii=False) if entry_snapshot else None,
            fx_rates_json=serialize_fx_rates_anchor(),
            note=note,
        )
        db.add(order_row)
        db.commit()
        db.refresh(order_row)

        if not risk_eval.allowed:
            return {
                "duplicate": False,
                "order": _serialize_order(order_row),
                "risk_evaluation": risk_eval.to_dict(),
                "veto_evaluation": veto_result,
                "laws_evaluation": laws_result,
            }

        # Record GO / GO_SMALLER desk calls with p_win + stop + T1 into signal_ledger for Brier self-scoring
        if laws_result and side == "BUY" and laws_result.get("verdict") in ("GO", "GO_SMALLER"):
            try:
                from services.signal_ledger import record_signal_event

                p_cal = (laws_result.get("numbers") or {}).get("p_win_calibrated")
                if p_cal and stop_loss and take_profit:
                    record_signal_event(
                        dedupe_key=f"desk:{client_order_id}",
                        source="DESK_LAWS",
                        signal_type=f"DESK_{laws_result['verdict']}",
                        direction="LONG",
                        symbol=canonical,
                        market=market,
                        title=f"{canonical} 交易台法则放行 ({laws_result['verdict']})",
                        entry_price=float(limit_price or ref_price),
                        p_pred=float(p_cal),
                        stop_loss_price=float(stop_loss),
                        target_1_price=float(take_profit),
                    )
            except Exception:
                pass

        if needs_human:
            if source == "BOT":
                summary_txt = (
                    f"机器人 {strategy_id or ''} 触发 {side} {quantity} {canonical} @ {ref_price:.2f}，"
                    f"止损 {stop_loss or '—'} / 止盈 {take_profit or '—'}，请前往 /trading 审批执行。"
                )
                try:
                    from sentinel.notify import dispatch_unified_notification

                    dispatch_unified_notification(
                        event_category="PENDING_CONFIRM",
                        level="L2",
                        symbol=canonical,
                        title=f"待人工确认委托：{side} {canonical}",
                        text_body=summary_txt,
                        dedupe_base=f"PENDING_CONFIRM:{order_row.client_order_id}",
                        channels=["email", "pushplus", "telegram", "bark", "discord"],
                    )
                except Exception:
                    pass
                try:
                    from trend.monitor import dispatch_webhook_message, get_webhook_settings_public

                    wh = get_webhook_settings_public()
                    if wh.get("enabled") and wh.get("configured"):
                        dispatch_webhook_message(
                            title=f"待人工确认委托：{side} {canonical}",
                            summary=summary_txt,
                            symbol=canonical,
                            change_type="PENDING_CONFIRM",
                        )
                except Exception:
                    pass
            return {
                "duplicate": False,
                "order": _serialize_order(order_row),
                "risk_evaluation": risk_eval.to_dict(),
                "veto_evaluation": veto_result,
                "laws_evaluation": laws_result,
            }

        # Direct dispatch to broker adapter
        res = _execute_order_row(db, order_row, acct, req, risk_eval.to_dict())
        res["veto_evaluation"] = veto_result
        res["laws_evaluation"] = laws_result
        return res
    except IntegrityError:
        db.rollback()
        existing_race = db.query(ExecutionOrder).filter_by(client_order_id=client_order_id).first()
        if existing_race is not None:
            enforce_local_paper_order_scope(existing_race)
            return {
                "duplicate": True,
                "order": _serialize_order(existing_race),
                "risk_evaluation": _parse_json(existing_race.risk_check_json, None),
                "laws_evaluation": _parse_json(getattr(existing_race, "laws_json", None), None),
            }
        raise
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _execute_order_row(
    db,
    order_row: ExecutionOrder,
    acct: BrokerAccount,
    req: OrderRequest,
    risk_dict: Dict[str, Any],
) -> Dict[str, Any]:
    creds = vault.decrypt_dict(acct.credentials_encrypted) if acct.credentials_encrypted else {}
    lease_key = f"oms:account:{acct.id}"
    with executor_lease_guard(lease_key, ttl_seconds=30, wait_seconds=0.25) as exec_lease:
        if not exec_lease.get("acquired"):
            holder = exec_lease.get("holder") or {}
            lease_msg = (
                f"EXECUTOR_LEASE_CONFLICT: 账户 {acct.name} 执行权租约正被其他执行器"
                f"（{holder.get('owner_id', 'another-executor')}）持有，已拒绝并发下单。"
            )[:300]
            order_row.status = "RISK_REJECTED"
            order_row.reject_reason = lease_msg
            db.commit()
            db.refresh(order_row)
            metrics_registry.increment(
                "trading",
                "oms_lease_conflicts_total",
                1.0,
                labels={"broker": acct.broker, "environment": acct.environment},
            )
            return {
                "duplicate": False,
                "lease_conflict": True,
                "order": _serialize_order(order_row),
                "risk_evaluation": {"allowed": False, "code": "EXECUTOR_LEASE_CONFLICT", "summary": lease_msg},
            }

        try:
            adapter = _build_adapter(acct)
            ack = adapter.place_order(req)
            ack_filled = max(0.0, float(ack.filled_qty or 0.0))
            expected_qty = max(0.0, float(order_row.quantity or 0.0))
            order_row.broker_order_id = ack.broker_order_id
            if ack.status == "SUBMITTED" and 1e-9 < ack_filled < expected_qty - 1e-9:
                order_row.status = "PARTIALLY_FILLED"
            elif ack_filled >= expected_qty - 1e-9 and expected_qty > 0 and ack.status in ("SUBMITTED", "PARTIALLY_FILLED", "FILLED"):
                order_row.status = "FILLED"
            else:
                order_row.status = ack.status
            order_row.filled_qty = max(float(order_row.filled_qty or 0.0), ack_filled)
            order_row.filled_avg_price = ack.filled_avg_price
            order_row.fee = float(ack.fee or 0.0)
            order_row.reject_reason = None

            # Record explicit venue fill ID or local_paper immediate fill in ExecutionFill ledger
            ack_raw = ack.raw if isinstance(ack.raw, dict) else {}
            explicit_fill_id = ack_raw.get("tradeId") or ack_raw.get("fillId") or ack_raw.get("venue_fill_id")
            if ack_filled > 1e-9 and (explicit_fill_id or acct.broker == "local_paper"):
                vf_id = str(
                    explicit_fill_id
                    or f"local_paper:{order_row.client_order_id}:{ack.broker_order_id or 'fill'}"
                )
                record_execution_fills(
                    db,
                    order_row,
                    [
                        {
                            "venue_fill_id": vf_id,
                            "broker_order_id": ack.broker_order_id,
                            "client_order_id": order_row.client_order_id,
                            "fill_qty": ack_filled,
                            "fill_price": float(ack.filled_avg_price or order_row.limit_price or order_row.reference_price),
                            "fee": float(ack.fee or 0.0),
                            "fee_currency": order_row.currency,
                        }
                    ],
                )
            else:
                _apply_order_fill_delta_to_strategy_position(db, order_row)

            db.commit()
            db.refresh(order_row)
            metrics_registry.increment(
                "trading",
                "oms_orders_total",
                1.0,
                labels={"broker": acct.broker, "environment": acct.environment, "status": str(order_row.status).lower()},
            )

            # Refresh local_paper snapshot immediately so RiskGuard sees updated positions/cash
            if acct.broker == "local_paper":
                _persist_snapshot(db, acct, adapter.fetch_balances(), adapter.fetch_positions())
        except (BrokerAdapterError, httpx.HTTPError, TimeoutError, OSError) as exc:
            safe_err = sanitize_broker_error(str(exc), creds.values())
            if _is_unknown_outcome_exception(exc):
                # HZ-08 Freeze-on-Unknown: NEVER mark transport timeout as FAILED or retry blindly!
                order_row.status = "UNKNOWN_OUTCOME"
                order_row.reject_reason = f"UNKNOWN_OUTCOME_TIMEOUT: {safe_err}"[:300]
                db.commit()
                db.refresh(order_row)
                metrics_registry.increment(
                    "trading",
                    "oms_unknown_outcome_total",
                    1.0,
                    labels={"broker": acct.broker, "environment": acct.environment},
                )
                emit_structured_event(
                    "trading",
                    "order_unknown_outcome_frozen",
                    level="WARNING",
                    fields={
                        "broker": acct.broker,
                        "environment": acct.environment,
                        "status": "UNKNOWN_OUTCOME",
                    },
                )
                return {
                    "duplicate": False,
                    "unknown_outcome_frozen": True,
                    "order": _serialize_order(order_row),
                    "risk_evaluation": risk_dict,
                }
            error_code = str(getattr(exc, "code", "") or type(exc).__name__)[:64]
            order_row.status = "FAILED"
            order_row.reject_reason = f"{error_code}: {safe_err}"[:300]
            db.commit()
            db.refresh(order_row)
            metrics_registry.increment(
                "trading",
                "oms_orders_total",
                1.0,
                labels={"broker": acct.broker, "environment": acct.environment, "status": "failed"},
            )
            return {
                "duplicate": False,
                "order": _serialize_order(order_row),
                "risk_evaluation": risk_dict,
                "execution_error": {"code": error_code, "message": safe_err},
            }

    return {
        "duplicate": False,
        "order": _serialize_order(order_row),
        "risk_evaluation": risk_dict,
    }


def confirm_pending_order(order_id: int) -> Dict[str, Any]:
    """Human confirmation of a `PENDING_CONFIRM` order with atomic SQL CAS, idempotent replay, freeze check & M4 approval recheck."""
    ensure_trading_tables()
    db = SessionLocal()
    try:
        _, policy = _ensure_defaults(db)
        order_row = db.query(ExecutionOrder).filter_by(id=order_id).first()
        if order_row is None:
            raise LookupError("委托单不存在。")
        acct_for_scope = db.query(BrokerAccount).filter_by(id=order_row.account_id).first()
        enforce_local_paper_order_scope(order_row, acct_for_scope)

        # P0-08 / T08 / F22 Idempotent double-confirm replay: never double-submit or error on already-dispatched orders!
        if order_row.status in ("CONFIRMING", "SUBMITTED", "PARTIALLY_FILLED", "FILLED"):
            return {
                "duplicate": True,
                "duplicate_confirm": True,
                "idempotent_replay": True,
                "order": _serialize_order(order_row),
                "risk_evaluation": _parse_json(order_row.risk_check_json, None),
            }
        if order_row.status == "UNKNOWN_OUTCOME":
            raise ValueError("当前订单状态为 UNKNOWN_OUTCOME（已冻结），必须先执行对账查证，禁止重复确认提交。")
        if order_row.status != "PENDING_CONFIRM":
            raise ValueError(f"当前订单状态为 {order_row.status}，无法确认执行。")

        # Resolve fresh authoritative server-side market price BEFORE CAS so quote outages never wedge CONFIRMING
        live_market_ref = _resolve_authoritative_market_price(order_row.symbol)

        # Atomic Compare-And-Swap (`PENDING_CONFIRM` -> `CONFIRMING`) guarantees concurrent confirms
        # submit at most ONE broker order (T01 / F22).
        cas_res = db.execute(
            sa_text(
                "UPDATE execution_orders SET status = 'CONFIRMING', updated_at = :now "
                "WHERE id = :oid AND status = 'PENDING_CONFIRM'"
            ),
            {"oid": int(order_id), "now": _utcnow_naive()},
        )
        db.commit()
        if (cas_res.rowcount or 0) != 1:
            db.expire_all()
            fresh = db.query(ExecutionOrder).filter_by(id=order_id).first()
            if fresh is not None and fresh.status in ("CONFIRMING", "SUBMITTED", "PARTIALLY_FILLED", "FILLED"):
                return {
                    "duplicate": True,
                    "duplicate_confirm": True,
                    "idempotent_replay": True,
                    "order": _serialize_order(fresh),
                    "risk_evaluation": _parse_json(fresh.risk_check_json, None),
                }
            raise ValueError(f"当前订单状态为 {fresh.status if fresh else 'UNKNOWN'}，无法确认执行。")

        db.expire_all()
        order_row = db.query(ExecutionOrder).filter_by(id=order_id).first()
        if order_row is None:
            raise LookupError("委托单不存在。")

        ttl_mins = int(getattr(policy, "pending_order_ttl_minutes", 60) or 60)
        if order_row.created_at is not None and (_utcnow_naive() - order_row.created_at) > timedelta(minutes=ttl_mins):
            order_row.status = "EXPIRED"
            order_row.reject_reason = f"待人工确认委托已超过有效期（{ttl_mins} 分钟），系统已自动作废。"
            db.commit()
            db.refresh(order_row)
            raise ValueError(order_row.reject_reason)

        acct = db.query(BrokerAccount).filter_by(id=order_row.account_id).first()
        if acct is None:
            order_row.status = "FAILED"
            order_row.reject_reason = "订单所属账户不存在。"
            db.commit()
            raise LookupError("订单所属账户不存在。")

        # Freeze-on-Unknown recheck right before confirmation dispatch
        frozen_unknown = _find_frozen_unknown_orders(db, acct.id, order_row.symbol)
        if frozen_unknown:
            frozen_ids = [o.id for o in frozen_unknown]
            freeze_msg = (
                f"UNKNOWN_OUTCOME_FREEZE: 账户 {acct.name} 标的 {order_row.symbol} 存在未核实的超时冻结委托"
                f"（order_ids={frozen_ids}），已拦截确认提交，请先执行账户对账（reconcile）。"
            )[:300]
            order_row.status = "RISK_REJECTED"
            order_row.reject_reason = freeze_msg
            db.commit()
            db.refresh(order_row)
            return {
                "duplicate": False,
                "frozen_by_unknown_outcome": True,
                "order": _serialize_order(order_row),
                "risk_evaluation": {"allowed": False, "code": "UNKNOWN_OUTCOME_FREEZE", "summary": freeze_msg},
            }

        if str(acct.environment or "").upper() == "LIVE" and acct.status == "ERROR" and order_row.side == "BUY":
            reason_err = "实盘账户对账状态异常（ERROR），请先执行账户同步/挂单对账恢复一致后再确认开仓。"
            order_row.status = "RISK_REJECTED"
            order_row.reject_reason = reason_err
            db.commit()
            db.refresh(order_row)
            return {"order": _serialize_order(order_row), "risk_evaluation": {"allowed": False, "summary": reason_err}}

        # Recheck M4 StrategyApproval right before LIVE execution (catches approvals revoked while PENDING_CONFIRM!)
        if (
            str(acct.environment or "").upper() == "LIVE"
            and order_row.side == "BUY"
            and (
                order_row.strategy_id is not None
                or getattr(order_row, "strategy_version_id", None) is not None
                or getattr(order_row, "approval_id", None) is not None
                or order_row.source == "BOT"
            )
        ):
            from strategy_lab.registry import verify_strategy_live_approval

            try:
                verify_strategy_live_approval(
                    db,
                    account_id=int(acct.id),
                    account_environment=acct.environment,
                    strategy_id=order_row.strategy_id,
                    strategy_version_id=getattr(order_row, "strategy_version_id", None),
                    approval_id=getattr(order_row, "approval_id", None),
                    symbol=order_row.symbol,
                    order_notional=float(order_row.quantity) * float(order_row.limit_price or order_row.reference_price or 0.0),
                )
            except ValueError as exc:
                rev_msg = str(exc)[:300]
                order_row.status = "RISK_REJECTED"
                order_row.reject_reason = rev_msg
                db.commit()
                db.refresh(order_row)
                return {"order": _serialize_order(order_row), "risk_evaluation": {"allowed": False, "summary": rev_msg}}

        if order_row.side == "BUY":
            from trading.protections import evaluate_protections

            prot = evaluate_protections(acct.id, order_row.symbol)
            if prot.get("locked"):
                p_reason = str(prot.get("reason") or "触发连亏保护锁，已拦截确认开仓")[:300]
                order_row.status = "RISK_REJECTED"
                order_row.reject_reason = p_reason
                db.commit()
                db.refresh(order_row)
                return {"order": _serialize_order(order_row), "risk_evaluation": {"allowed": False, "summary": p_reason}}

        order_row.reference_price = live_market_ref
        req = OrderRequest(
            client_order_id=order_row.client_order_id,
            symbol=order_row.symbol,
            market=order_row.market,
            side=order_row.side,
            order_type=order_row.order_type,
            quantity=float(order_row.quantity),
            reference_price=live_market_ref,
            limit_price=float(order_row.limit_price) if order_row.limit_price is not None else None,
            stop_loss_price=float(order_row.stop_loss_price) if order_row.stop_loss_price is not None else None,
            take_profit_price=float(order_row.take_profit_price) if order_row.take_profit_price is not None else None,
            currency=order_row.currency,
            note=order_row.note or "",
        )
        ctx = _load_account_risk_context(db, acct, order_row.symbol)
        adv_20d = _estimate_20d_adv(order_row.symbol)
        risk_eval = RiskGuard.evaluate(
            order_req=req,
            account_broker=acct.broker,
            account_environment=acct.environment,
            account_access_mode=acct.access_mode,
            policy=_serialize_policy(policy),
            current_equity=ctx["current_equity"],
            existing_symbol_qty=ctx["existing_qty"],
            existing_symbol_value=ctx["existing_val"],
            total_holdings_value=ctx["total_holdings_value"],
            avg_daily_volume=adv_20d,
            require_liquidity_data=True,
            same_day_bought_qty=ctx["same_day_bought_qty"],
            day_start_equity=ctx["day_start_equity"],
            peak_equity=ctx["peak_equity"],
            today_order_count=ctx["today_order_count"],
            already_confirmed=True,
            held_symbols=ctx["held_symbols"],
            prices_unreliable=bool(ctx.get("equity_unreliable")),
        )
        order_row.risk_check_json = json.dumps(risk_eval.to_dict(), ensure_ascii=False)
        if not risk_eval.allowed:
            order_row.status = "RISK_REJECTED"
            order_row.reject_reason = risk_eval.summary[:300]
            db.commit()
            db.refresh(order_row)
            return {"order": _serialize_order(order_row), "risk_evaluation": risk_eval.to_dict()}

        return _execute_order_row(db, order_row, acct, req, risk_eval.to_dict())
    finally:
        db.close()


def cancel_execution_order(order_id: int) -> Dict[str, Any]:
    """Cancel an order with full fill-race awareness (`CANCEL_PENDING` / `CANCEL_FAILED` / `FILLED` preservation)."""
    ensure_trading_tables()
    db = SessionLocal()
    try:
        order_row = db.query(ExecutionOrder).filter_by(id=order_id).first()
        if order_row is None:
            raise LookupError("委托单不存在。")
        acct_for_scope = db.query(BrokerAccount).filter_by(id=order_row.account_id).first()
        enforce_local_paper_order_scope(order_row, acct_for_scope)
        if order_row.status in ("FILLED", "CANCELLED", "RISK_REJECTED", "EXPIRED"):
            raise ValueError(f"订单当前状态为 {order_row.status}，不可撤销。")
        if order_row.status == "UNKNOWN_OUTCOME":
            raise ValueError("订单当前处于 UNKNOWN_OUTCOME 超时冻结态，请先执行账户对账核实券商状态后再决定撤单。")

        if order_row.status in ("SUBMITTED", "PARTIALLY_FILLED", "CANCEL_PENDING", "CANCEL_FAILED") and order_row.broker_order_id:
            acct = db.query(BrokerAccount).filter_by(id=order_row.account_id).first()
            if acct is not None:
                creds = vault.decrypt_dict(acct.credentials_encrypted) if acct.credentials_encrypted else {}
                adapter = _build_adapter(acct)
                try:
                    cancel_res = adapter.cancel_order(order_row.broker_order_id, symbol=order_row.symbol)
                except (BrokerAdapterError, httpx.HTTPError, TimeoutError, OSError) as exc:
                    safe_err = sanitize_broker_error(str(exc), creds.values())
                    if _is_unknown_outcome_exception(exc):
                        order_row.status = "CANCEL_PENDING"
                        order_row.reject_reason = f"撤单请求超时，挂起等待对账确认：{safe_err}"[:300]
                        db.commit()
                        db.refresh(order_row)
                        return {"order": _serialize_order(order_row), "cancel_outcome": "CANCEL_PENDING"}

                    # Cancel rejected by venue (e.g. already filled during cancel-vs-fill race!):
                    # Query venue state & fills before concluding status so fills are NEVER overwritten!
                    venue_ord = _query_venue_order(adapter, order_row)
                    venue_fills = _query_venue_fills(adapter, order_row)
                    if venue_fills:
                        record_execution_fills(db, order_row, venue_fills)

                    v_state = str((venue_ord or {}).get("state") or "").lower()
                    v_filled = float((venue_ord or {}).get("filled_qty") or 0.0)
                    v_avg_px = (venue_ord or {}).get("filled_avg_price")
                    expected_qty = max(0.0, float(order_row.quantity or 0.0))

                    if v_filled > float(order_row.filled_qty or 0.0) + 1e-9:
                        order_row.filled_qty = min(expected_qty, v_filled) if expected_qty > 0 else v_filled
                        if v_avg_px and float(v_avg_px) > 0:
                            order_row.filled_avg_price = float(v_avg_px)
                        _apply_order_fill_delta_to_strategy_position(db, order_row)

                    if (
                        v_state == "filled"
                        or (expected_qty > 0 and float(order_row.filled_qty or 0.0) >= expected_qty - 1e-9)
                        or "already filled" in str(exc).lower()
                    ):
                        if expected_qty > 0 and float(order_row.filled_qty or 0.0) < expected_qty - 1e-9:
                            order_row.filled_qty = expected_qty
                            if order_row.filled_avg_price is None or order_row.filled_avg_price <= 0:
                                order_row.filled_avg_price = float(order_row.limit_price or order_row.reference_price)
                            _apply_order_fill_delta_to_strategy_position(db, order_row)
                        order_row.status = "FILLED"
                        order_row.reject_reason = None
                        db.commit()
                        db.refresh(order_row)
                        return {"order": _serialize_order(order_row), "cancel_outcome": "ALREADY_FILLED"}

                    if v_state in ("cancelling", "canceling", "cancel_pending", "pending_cancel"):
                        order_row.status = "CANCEL_PENDING"
                        order_row.reject_reason = "交易所正在撤单处理中（CANCEL_PENDING），待对账确认。"
                        db.commit()
                        db.refresh(order_row)
                        return {"order": _serialize_order(order_row), "cancel_outcome": "CANCEL_PENDING"}

                    if v_state in ("canceled", "cancelled"):
                        _apply_order_fill_delta_to_strategy_position(db, order_row)
                        order_row.status = "CANCELLED"
                        order_row.reject_reason = "交易所已确认撤单完成"
                        db.commit()
                        db.refresh(order_row)
                        return {"order": _serialize_order(order_row), "cancel_outcome": "CANCELLED"}

                    order_row.status = "CANCEL_FAILED"
                    order_row.reject_reason = f"撤单被拒（需对账核实）：{safe_err}"[:300]
                    db.commit()
                    db.refresh(order_row)
                    return {"order": _serialize_order(order_row), "cancel_outcome": "CANCEL_FAILED"}

                # Cancel call succeeded — inspect explicit cancel_res state AND venue state for cancelling/fill race
                res_state = str(cancel_res.get("state") or "").lower() if isinstance(cancel_res, dict) else ""
                if res_state in ("cancelling", "canceling", "cancel_pending", "pending_cancel") or (
                    isinstance(cancel_res, dict) and cancel_res.get("cancel_pending") is True
                ):
                    order_row.status = "CANCEL_PENDING"
                    order_row.reject_reason = "交易所已受理撤单请求，等待最终撤单/成交结果对账（CANCEL_PENDING）。"
                    db.commit()
                    db.refresh(order_row)
                    return {"order": _serialize_order(order_row), "cancel_outcome": "CANCEL_PENDING"}

                if getattr(adapter, "broker_id", "") == "okx" or hasattr(adapter, "fetch_order"):
                    venue_ord = _query_venue_order(adapter, order_row)
                    venue_fills = _query_venue_fills(adapter, order_row)
                    if venue_fills:
                        record_execution_fills(db, order_row, venue_fills)
                    if isinstance(venue_ord, dict) and not venue_ord.get("_not_found"):
                        v_state = str(venue_ord.get("state") or "").lower()
                        expected_qty = max(0.0, float(order_row.quantity or 0.0))
                        v_filled = float(venue_ord.get("filled_qty") or 0.0)
                        if v_filled > float(order_row.filled_qty or 0.0) + 1e-9:
                            order_row.filled_qty = min(expected_qty, v_filled) if expected_qty > 0 else v_filled
                            if venue_ord.get("filled_avg_price"):
                                order_row.filled_avg_price = float(venue_ord["filled_avg_price"])
                            _apply_order_fill_delta_to_strategy_position(db, order_row)
                        if v_state in ("cancelling", "canceling", "cancel_pending", "pending_cancel"):
                            order_row.status = "CANCEL_PENDING"
                            order_row.reject_reason = "交易所已受理撤单请求，当前处于 CANCEL_PENDING，待对账确认。"
                            db.commit()
                            db.refresh(order_row)
                            return {"order": _serialize_order(order_row), "cancel_outcome": "CANCEL_PENDING"}
                        if v_state == "filled" or (
                            expected_qty > 0 and float(order_row.filled_qty or 0.0) >= expected_qty - 1e-9
                        ):
                            if expected_qty > 0 and float(order_row.filled_qty or 0.0) < expected_qty - 1e-9:
                                order_row.filled_qty = expected_qty
                            if venue_ord.get("filled_avg_price"):
                                order_row.filled_avg_price = float(venue_ord["filled_avg_price"])
                            _apply_order_fill_delta_to_strategy_position(db, order_row)
                            order_row.status = "FILLED"
                            order_row.reject_reason = None
                            db.commit()
                            db.refresh(order_row)
                            return {"order": _serialize_order(order_row), "cancel_outcome": "ALREADY_FILLED"}

        _apply_order_fill_delta_to_strategy_position(db, order_row)
        order_row.status = "CANCELLED"
        order_row.reject_reason = (
            f"用户主动撤单（已成交 {float(order_row.filled_qty):.4g}，剩余已撤）"
            if float(order_row.filled_qty or 0.0) > 1e-9
            else "用户主动撤销"
        )
        db.commit()
        db.refresh(order_row)
        return {"order": _serialize_order(order_row), "cancel_outcome": "CANCELLED"}
    finally:
        db.close()


def list_execution_orders(
    *,
    account_id: Optional[int] = None,
    status: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    ensure_trading_tables()
    db = SessionLocal()
    try:
        _ensure_defaults(db)
        q = db.query(ExecutionOrder)
        if account_id is not None:
            q = q.filter(ExecutionOrder.account_id == int(account_id))
        if status:
            q = q.filter(ExecutionOrder.status == status.strip().upper())
        rows = q.order_by(ExecutionOrder.created_at.desc(), ExecutionOrder.id.desc()).limit(max(1, min(limit, 200))).all()
        pending_count = db.query(ExecutionOrder).filter_by(status="PENDING_CONFIRM").count()
        return {
            "count": len(rows),
            "pending_confirm_count": pending_count,
            "orders": [_serialize_order(r) for r in rows],
        }
    finally:
        db.close()


def expire_stale_pending_orders(
    *,
    ttl_minutes: Optional[int] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Expire stale SEMI_AUTO `PENDING_CONFIRM` intents past configured TTL so stale signals cannot execute."""
    ensure_trading_tables()
    ref_now = now or _utcnow_naive()
    db = SessionLocal()
    try:
        _, policy = _ensure_defaults(db)
        eff_ttl = int(ttl_minutes if ttl_minutes is not None else (getattr(policy, "pending_order_ttl_minutes", 60) or 60))
        cutoff = ref_now - timedelta(minutes=eff_ttl)
        stale_rows = (
            db.query(ExecutionOrder)
            .filter(
                ExecutionOrder.status == "PENDING_CONFIRM",
                ExecutionOrder.created_at < cutoff,
            )
            .all()
        )
        expired_ids: List[int] = []
        for row in stale_rows:
            row.status = "EXPIRED"
            row.reject_reason = f"待人工确认委托超过 {eff_ttl} 分钟有效期（TTL），系统已自动作废。"
            expired_ids.append(row.id)
        db.commit()
        return {
            "ttl_minutes": eff_ttl,
            "expired_count": len(expired_ids),
            "expired_order_ids": expired_ids,
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _extract_venue_fill_info(vo: Dict[str, Any]) -> tuple[Optional[float], Optional[float]]:
    """Extract cumulative filled_qty and average fill price from a venue open-order dict."""
    filled: Optional[float] = None
    for k in ("filled_qty", "accFillSz", "executedQty", "filledSize", "cumQty"):
        val = vo.get(k)
        if val not in (None, ""):
            try:
                fv = float(val)
                if fv >= 0:
                    filled = fv
                    break
            except (TypeError, ValueError):
                continue
    avg_px: Optional[float] = None
    for k in ("filled_avg_price", "avgPx", "avgPrice", "executedPrice"):
        val = vo.get(k)
        if val not in (None, ""):
            try:
                pv = float(val)
                if pv > 0:
                    avg_px = pv
                    break
            except (TypeError, ValueError):
                continue
    return filled, avg_px


def reconcile_open_orders(
    *,
    account_id: Optional[int] = None,
    expire_pending: bool = True,
) -> Dict[str, Any]:
    """Authoritatively reconcile local open / UNKNOWN_OUTCOME / CANCEL_PENDING orders against venue state (T01 / F22)."""
    ensure_trading_tables()
    exp_res = expire_stale_pending_orders() if expire_pending else {"expired_count": 0, "expired_order_ids": []}

    db = SessionLocal()
    checked_count = 0
    reconciled_filled = 0
    reconciled_partial = 0
    reconciled_cancelled = 0
    reconciled_unknown = 0
    fills_inserted = 0
    fills_deduped = 0
    still_open = 0
    accounts_synced = 0
    details: List[Dict[str, Any]] = []
    errors: List[str] = []

    try:
        reconcilable_statuses = [
            "SUBMITTED",
            "PARTIALLY_FILLED",
            "UNKNOWN_OUTCOME",
            "CANCEL_PENDING",
            "CANCEL_FAILED",
            "CONFIRMING",
        ]
        q = db.query(ExecutionOrder).filter(ExecutionOrder.status.in_(reconcilable_statuses))
        if account_id is not None:
            q = q.filter(ExecutionOrder.account_id == int(account_id))
        submitted_rows = q.order_by(ExecutionOrder.account_id.asc(), ExecutionOrder.id.asc()).all()

        by_acct: Dict[int, List[ExecutionOrder]] = {}
        for row in submitted_rows:
            by_acct.setdefault(row.account_id, []).append(row)

        for aid, ord_list in by_acct.items():
            acct = db.query(BrokerAccount).filter_by(id=aid).first()
            if acct is None:
                continue
            creds = vault.decrypt_dict(acct.credentials_encrypted) if acct.credentials_encrypted else {}
            try:
                prev_snap = (
                    db.query(AccountSnapshot)
                    .filter_by(account_id=aid)
                    .order_by(AccountSnapshot.synced_at.desc(), AccountSnapshot.id.desc())
                    .first()
                )
                prev_pos_qty: Dict[str, float] = {}
                if prev_snap:
                    for p in _parse_json(prev_snap.positions_json, []):
                        psym = str(p.get("symbol") or "").upper()
                        if psym:
                            prev_pos_qty[psym] = prev_pos_qty.get(psym, 0.0) + float(p.get("quantity") or 0.0)
                    for b in _parse_json(prev_snap.balances_json, []):
                        ccy = str(b.get("currency") or "").upper()
                        if ccy and ccy not in ("USD", "USDT", "USDC", "HKD", "CNY"):
                            qty_b = float(b.get("total") or b.get("available") or 0.0)
                            if qty_b > 0:
                                prev_pos_qty.setdefault(f"{ccy}-USDT", qty_b)
                                prev_pos_qty.setdefault(f"{ccy}-USDC", qty_b)

                adapter = _build_adapter(acct)
                venue_open = retry_readonly(lambda: adapter.fetch_open_orders())
                balances = retry_readonly(lambda: adapter.fetch_balances())
                positions = retry_readonly(lambda: adapter.fetch_positions())
                _persist_snapshot(db, acct, balances, positions)
                accounts_synced += 1

                new_pos_qty: Dict[str, float] = {}
                for p in positions:
                    psym = str(p.symbol).upper()
                    new_pos_qty[psym] = new_pos_qty.get(psym, 0.0) + float(p.quantity or 0.0)
                for b in balances:
                    ccy = str(b.currency).upper()
                    if ccy and ccy not in ("USD", "USDT", "USDC", "HKD", "CNY"):
                        qty_b = max(float(b.total or 0.0), float(b.available or 0.0))
                        if qty_b > 0:
                            new_pos_qty.setdefault(f"{ccy}-USDT", qty_b)
                            new_pos_qty.setdefault(f"{ccy}-USDC", qty_b)

                open_by_id: Dict[str, Dict[str, Any]] = {}
                for vo in venue_open or []:
                    if not isinstance(vo, dict):
                        continue
                    for k in ("broker_order_id", "order_id", "ordId", "orderId", "client_order_id", "clOrdId", "clientOrderId"):
                        v = vo.get(k)
                        if v:
                            sv = str(v)
                            open_by_id[sv] = vo
                            norm_sv = _normalize_okx_cl_ord_id(sv)
                            if norm_sv:
                                open_by_id.setdefault(norm_sv, vo)

                for ord_row in ord_list:
                    checked_count += 1
                    prev_status = str(ord_row.status or "")
                    matched_vo = None
                    if ord_row.broker_order_id and str(ord_row.broker_order_id) in open_by_id:
                        matched_vo = open_by_id[str(ord_row.broker_order_id)]
                    elif ord_row.client_order_id and str(ord_row.client_order_id) in open_by_id:
                        matched_vo = open_by_id[str(ord_row.client_order_id)]
                    else:
                        norm_cl = _normalize_okx_cl_ord_id(ord_row.client_order_id)
                        if norm_cl and norm_cl in open_by_id:
                            matched_vo = open_by_id[norm_cl]

                    expected_qty = max(0.0, float(ord_row.quantity or 0.0))
                    prev_filled = max(0.0, float(ord_row.filled_qty or 0.0))

                    # 1) Authoritative venue single-order & fill-ledger reconciliation (queries by ordId or clOrdId)
                    venue_ord = _query_venue_order(adapter, ord_row)
                    if isinstance(venue_ord, dict) and not venue_ord.get("_not_found"):
                        v_ord_id = str(venue_ord.get("broker_order_id") or "").strip()
                        if v_ord_id and not ord_row.broker_order_id:
                            ord_row.broker_order_id = v_ord_id

                        venue_fills = _query_venue_fills(adapter, ord_row)
                        if venue_fills:
                            fill_res = record_execution_fills(db, ord_row, venue_fills)
                            fills_inserted += int(fill_res.get("inserted") or 0)
                            fills_deduped += int(fill_res.get("deduped") or 0)

                        vo_filled = venue_ord.get("filled_qty")
                        vo_avg_px = venue_ord.get("filled_avg_price")
                        curr_filled = max(0.0, float(ord_row.filled_qty or 0.0))
                        if vo_filled is not None and float(vo_filled) > curr_filled + 1e-9:
                            eff_filled = min(expected_qty, float(vo_filled)) if expected_qty > 0 else float(vo_filled)
                            ord_row.filled_qty = round(eff_filled, 8)
                            if vo_avg_px and float(vo_avg_px) > 0:
                                ord_row.filled_avg_price = float(vo_avg_px)
                            elif ord_row.filled_avg_price is None or ord_row.filled_avg_price <= 0:
                                ord_row.filled_avg_price = float(ord_row.limit_price or ord_row.reference_price)
                            _apply_order_fill_delta_to_strategy_position(db, ord_row)

                        eff_filled = max(0.0, float(ord_row.filled_qty or 0.0))
                        v_state = str(venue_ord.get("state") or "").strip().lower()

                        if v_state in ("filled", "done", "closed_filled") or (
                            expected_qty > 0 and eff_filled >= expected_qty - 1e-9
                        ):
                            ord_row.status = "FILLED"
                            if expected_qty > 0 and eff_filled < expected_qty - 1e-9:
                                ord_row.filled_qty = expected_qty
                                _apply_order_fill_delta_to_strategy_position(db, ord_row)
                            if ord_row.filled_avg_price is None or ord_row.filled_avg_price <= 0:
                                ord_row.filled_avg_price = float(ord_row.limit_price or ord_row.reference_price)
                            ord_row.reject_reason = None
                            reconciled_filled += 1
                            note = "交易所按订单标识查证确认为全部成交"
                        elif v_state in ("cancelling", "canceling", "pending_cancel"):
                            ord_row.status = "CANCEL_PENDING"
                            still_open += 1
                            note = "交易所撤单处理中（CANCEL_PENDING）"
                        elif v_state in ("canceled", "cancelled", "mmp_canceled"):
                            ord_row.status = "CANCELLED"
                            if eff_filled > 1e-9:
                                ord_row.reject_reason = (
                                    f"交易所查证：部分成交 {eff_filled:.4g}/{expected_qty:.4g} 后剩余挂单已撤销。"
                                )
                            else:
                                ord_row.reject_reason = "交易所查证：该委托已撤销。"
                            reconciled_cancelled += 1
                            note = ord_row.reject_reason
                        elif v_state in ("rejected", "failed"):
                            ord_row.status = "FAILED"
                            ord_row.reject_reason = "交易所查证：该委托已被拒绝。"
                            note = ord_row.reject_reason
                        elif v_state in ("expired",):
                            ord_row.status = "EXPIRED"
                            ord_row.reject_reason = "交易所查证：该委托已过期。"
                            note = ord_row.reject_reason
                        elif v_state in ("partially_filled",) or (1e-9 < eff_filled < expected_qty - 1e-9):
                            ord_row.status = "PARTIALLY_FILLED"
                            ord_row.reject_reason = None
                            reconciled_partial += 1
                            still_open += 1
                            note = f"交易所查证：部分成交 {eff_filled:.4g}/{expected_qty:.4g}，剩余继续挂单"
                        else:
                            ord_row.status = "SUBMITTED"
                            ord_row.reject_reason = None
                            still_open += 1
                            note = "交易所按 client_order_id/ordId 查证确认挂单存活（SUBMITTED）"

                        if prev_status in ("UNKNOWN_OUTCOME", "CONFIRMING"):
                            reconciled_unknown += 1
                            metrics_registry.increment(
                                "trading",
                                "oms_unknown_outcome_resolved_total",
                                1.0,
                                labels={"broker": acct.broker, "resolved_status": ord_row.status},
                            )
                            emit_structured_event(
                                "trading",
                                "oms_unknown_outcome_resolved",
                                fields={
                                    "order_id": ord_row.id,
                                    "account_id": acct.id,
                                    "symbol": ord_row.symbol,
                                    "client_order_id": ord_row.client_order_id,
                                    "broker_order_id": ord_row.broker_order_id,
                                    "resolved_status": ord_row.status,
                                },
                            )

                        details.append(
                            {
                                "order_id": ord_row.id,
                                "symbol": ord_row.symbol,
                                "status": ord_row.status,
                                "filled_qty": float(ord_row.filled_qty or 0.0),
                                "note": note,
                            }
                        )
                        continue

                    # 2) Authoritative venue confirmation that order does not exist (e.g., OKX 51603)
                    if isinstance(venue_ord, dict) and venue_ord.get("_not_found") and matched_vo is None:
                        if prev_status in ("UNKNOWN_OUTCOME", "CONFIRMING"):
                            ord_row.status = "FAILED"
                            ord_row.reject_reason = (
                                "交易所按 client_order_id 查证确认未受理该委托（51603），已解除 UNKNOWN_OUTCOME 冻结。"
                            )
                            reconciled_unknown += 1
                            metrics_registry.increment(
                                "trading",
                                "oms_unknown_outcome_resolved_total",
                                1.0,
                                labels={"broker": acct.broker, "resolved_status": "FAILED"},
                            )
                            details.append(
                                {
                                    "order_id": ord_row.id,
                                    "symbol": ord_row.symbol,
                                    "status": "FAILED",
                                    "note": ord_row.reject_reason,
                                }
                            )
                            continue
                        if prev_status in ("CANCEL_PENDING", "CANCEL_FAILED"):
                            venue_fills = _query_venue_fills(adapter, ord_row)
                            if venue_fills:
                                fill_res = record_execution_fills(db, ord_row, venue_fills)
                                fills_inserted += int(fill_res.get("inserted") or 0)
                                fills_deduped += int(fill_res.get("deduped") or 0)
                            eff_filled = max(0.0, float(ord_row.filled_qty or 0.0))
                            if expected_qty > 0 and eff_filled >= expected_qty - 1e-9:
                                ord_row.status = "FILLED"
                                ord_row.reject_reason = None
                                reconciled_filled += 1
                            else:
                                ord_row.status = "CANCELLED"
                                ord_row.reject_reason = "交易所查证：挂单已撤销完成。"
                                reconciled_cancelled += 1
                            details.append(
                                {
                                    "order_id": ord_row.id,
                                    "symbol": ord_row.symbol,
                                    "status": ord_row.status,
                                    "filled_qty": float(ord_row.filled_qty or 0.0),
                                    "note": ord_row.reject_reason or "已成交",
                                }
                            )
                            continue

                    # 3) Fallback: matched in venue open-orders snapshot (preserves mock/legacy adapters)
                    if matched_vo is not None:
                        vo_broker_id = str(
                            matched_vo.get("broker_order_id")
                            or matched_vo.get("ordId")
                            or matched_vo.get("order_id")
                            or matched_vo.get("orderId")
                            or ""
                        ).strip()
                        if vo_broker_id and not ord_row.broker_order_id:
                            ord_row.broker_order_id = vo_broker_id

                        venue_fills = _query_venue_fills(adapter, ord_row)
                        if venue_fills:
                            fill_res = record_execution_fills(db, ord_row, venue_fills)
                            fills_inserted += int(fill_res.get("inserted") or 0)
                            fills_deduped += int(fill_res.get("deduped") or 0)

                        vo_filled, vo_avg_px = _extract_venue_fill_info(matched_vo)
                        curr_filled = max(0.0, float(ord_row.filled_qty or 0.0))
                        # Monotonic non-decreasing fill guard (prevents out-of-order WS/REST packet regression!)
                        eff_filled = curr_filled
                        if vo_filled is not None and vo_filled > curr_filled + 1e-9:
                            eff_filled = min(expected_qty, vo_filled)
                            if vo_avg_px and vo_avg_px > 0:
                                ord_row.filled_avg_price = vo_avg_px
                            elif ord_row.filled_avg_price is None or ord_row.filled_avg_price <= 0:
                                ord_row.filled_avg_price = float(ord_row.limit_price or ord_row.reference_price)
                            ord_row.filled_qty = eff_filled
                            _apply_order_fill_delta_to_strategy_position(db, ord_row)

                        vo_status = str(matched_vo.get("status") or matched_vo.get("state") or "").strip().lower()
                        if prev_status in ("UNKNOWN_OUTCOME", "CONFIRMING"):
                            reconciled_unknown += 1
                            ord_row.reject_reason = None

                        if vo_status in ("cancelling", "canceling", "pending_cancel"):
                            ord_row.status = "CANCEL_PENDING"
                            still_open += 1
                            details.append(
                                {
                                    "order_id": ord_row.id,
                                    "symbol": ord_row.symbol,
                                    "status": "CANCEL_PENDING",
                                    "filled_qty": eff_filled,
                                    "note": "交易所撤单处理中（CANCEL_PENDING）",
                                }
                            )
                        elif 1e-9 < eff_filled < expected_qty - 1e-9:
                            ord_row.status = "PARTIALLY_FILLED"
                            reconciled_partial += 1
                            still_open += 1
                            details.append(
                                {
                                    "order_id": ord_row.id,
                                    "symbol": ord_row.symbol,
                                    "status": "PARTIALLY_FILLED",
                                    "filled_qty": eff_filled,
                                    "remaining_qty": round(expected_qty - eff_filled, 6),
                                    "note": f"部分成交 {eff_filled:.4g}/{expected_qty:.4g}，剩余继续挂单",
                                }
                            )
                        else:
                            if prev_status in ("UNKNOWN_OUTCOME", "CONFIRMING"):
                                ord_row.status = "SUBMITTED"
                            still_open += 1
                            details.append(
                                {
                                    "order_id": ord_row.id,
                                    "symbol": ord_row.symbol,
                                    "status": ord_row.status,
                                    "note": "交易所仍在挂单队列中",
                                }
                            )
                        continue

                    # 4) Freeze-on-Unknown invariant: never silently cancel UNKNOWN_OUTCOME/CONFIRMING when venue state is unverified
                    if prev_status in ("UNKNOWN_OUTCOME", "CONFIRMING"):
                        ord_row.status = "UNKNOWN_OUTCOME"
                        still_open += 1
                        details.append(
                            {
                                "order_id": ord_row.id,
                                "symbol": ord_row.symbol,
                                "status": "UNKNOWN_OUTCOME",
                                "note": "交易所暂未返回明确订单状态，保持 UNKNOWN_OUTCOME 冻结以防重复下单。",
                            }
                        )
                        continue

                    sym = ord_row.symbol.upper()
                    delta = new_pos_qty.get(sym, 0.0) - prev_pos_qty.get(sym, 0.0)
                    dir_move = delta if ord_row.side == "BUY" else (-delta)
                    unaccounted_expected = max(0.0, expected_qty - prev_filled)

                    # Venue no longer lists it as open: infer FILLED or partial-fill+cancelled
                    if expected_qty > 0 and (dir_move >= max(unaccounted_expected * 0.85, expected_qty * 0.5) and (prev_filled + max(0.0, dir_move)) >= expected_qty * 0.85):
                        ord_row.status = "FILLED"
                        ord_row.filled_qty = expected_qty
                        if ord_row.filled_avg_price is None or ord_row.filled_avg_price <= 0:
                            ord_row.filled_avg_price = float(ord_row.limit_price or ord_row.reference_price)
                        ord_row.reject_reason = None
                        _apply_order_fill_delta_to_strategy_position(db, ord_row)
                        reconciled_filled += 1
                        details.append(
                            {
                                "order_id": ord_row.id,
                                "symbol": ord_row.symbol,
                                "status": "FILLED",
                                "note": f"交易所对账确认为全部成交（持仓变动 {delta:+.4g}）",
                            }
                        )
                    elif prev_filled > 1e-9 or (dir_move > 1e-9 and dir_move < expected_qty * 0.85):
                        final_partial = min(expected_qty, max(prev_filled, prev_filled + max(0.0, dir_move)))
                        ord_row.filled_qty = round(final_partial, 6)
                        if ord_row.filled_avg_price is None or ord_row.filled_avg_price <= 0:
                            ord_row.filled_avg_price = float(ord_row.limit_price or ord_row.reference_price)
                        _apply_order_fill_delta_to_strategy_position(db, ord_row)
                        ord_row.status = "CANCELLED"
                        ord_row.reject_reason = (
                            f"交易所对账：部分成交 {ord_row.filled_qty:.4g}/{expected_qty:.4g} 后剩余挂单已撤销或过期（已计入持仓归属与复盘）。"
                        )
                        reconciled_cancelled += 1
                        details.append(
                            {
                                "order_id": ord_row.id,
                                "symbol": ord_row.symbol,
                                "status": "CANCELLED",
                                "filled_qty": ord_row.filled_qty,
                                "note": ord_row.reject_reason,
                            }
                        )
                    else:
                        ord_row.status = "CANCELLED"
                        ord_row.reject_reason = "交易所对账：该挂单已不在未成交列表且未检测到持仓变动（已撤销或过期）。"
                        reconciled_cancelled += 1
                        details.append(
                            {
                                "order_id": ord_row.id,
                                "symbol": ord_row.symbol,
                                "status": "CANCELLED",
                                "note": ord_row.reject_reason,
                            }
                        )
                db.commit()
            except Exception as exc:
                db.rollback()
                safe = sanitize_broker_error(str(exc), creds.values())
                errors.append(f"{acct.name}: {safe}")

        metrics_registry.increment(
            "trading",
            "oms_reconcile_runs_total",
            1.0,
            labels={"status": "error" if errors else "ok"},
        )
        return {
            "reconciled_at": datetime.now(timezone.utc).isoformat(),
            "expired_pending_count": exp_res["expired_count"],
            "expired_order_ids": exp_res["expired_order_ids"],
            "checked_submitted_count": checked_count,
            "reconciled_filled_count": reconciled_filled,
            "reconciled_partial_count": reconciled_partial,
            "reconciled_cancelled_count": reconciled_cancelled,
            "reconciled_unknown_count": reconciled_unknown,
            "fills_inserted_count": fills_inserted,
            "fills_deduped_count": fills_deduped,
            "still_open_count": still_open,
            "accounts_synced": accounts_synced,
            "details": details,
            "errors": errors,
        }
    finally:
        db.close()


def reconcile_account_orders(
    account_id: int,
    *,
    expire_pending: bool = True,
) -> Dict[str, Any]:
    """Account-scoped OMS reconciliation entrypoint (`POST /api/trading/accounts/{account_id}/reconcile`)."""
    ensure_trading_tables()
    db = SessionLocal()
    try:
        acct = db.query(BrokerAccount).filter_by(id=int(account_id)).first()
        if acct is None:
            raise LookupError(f"Broker account #{account_id} not found")
    finally:
        db.close()
    res = reconcile_open_orders(account_id=int(account_id), expire_pending=expire_pending)
    res["account_id"] = int(account_id)
    return res

