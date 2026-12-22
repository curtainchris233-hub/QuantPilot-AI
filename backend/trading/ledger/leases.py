"""Executor leases, fencing tokens and per-client order locks."""

from __future__ import annotations

import os
import socket
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Generator, Optional

from sqlalchemy import text as sa_text

import database

from .common import _utcnow_naive, ensure_trading_tables, logger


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
