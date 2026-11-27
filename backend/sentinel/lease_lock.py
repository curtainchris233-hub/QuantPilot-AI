"""Distributed Worker Lease Lock (SQLite WAL / PostgreSQL atomic SQL + optional Upstash Redis).

Prevents overlapping standalone cron/daemon worker instances from double-running
universe syncs, daily brief generation, or 5Y ML training across multi-replica
cloud deployments.
"""

from __future__ import annotations

import logging
import os
import socket
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Generator, Optional

import httpx
from sqlalchemy import Column, DateTime, String, text

from config import settings
from database import Base, _schema_lock, engine

logger = logging.getLogger("QuantPilotWorker.LeaseLock")

_EPOCH_NAIVE = datetime(1970, 1, 1, 0, 0, 0)


class WorkerLease(Base):
    __tablename__ = "worker_leases"

    lease_name = Column(String(64), primary_key=True, index=True)
    owner_id = Column(String(128), nullable=False, default="")
    acquired_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))
    heartbeat_at = Column(DateTime, nullable=False, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None))
    expires_at = Column(DateTime, nullable=False, default=lambda: _EPOCH_NAIVE)


_lease_table_ready_engine_id: Optional[int] = None


def ensure_worker_lease_table(target_engine=None) -> None:
    """Idempotently create the `worker_leases` table on SQLite or PostgreSQL."""
    global _lease_table_ready_engine_id
    eng = target_engine or engine
    if target_engine is None and _lease_table_ready_engine_id == id(eng):
        return
    with _schema_lock:
        if target_engine is None and _lease_table_ready_engine_id == id(eng):
            return
        Base.metadata.create_all(bind=eng, tables=[WorkerLease.__table__])
        if target_engine is None:
            _lease_table_ready_engine_id = id(eng)


def make_worker_owner_id(prefix: str = "worker") -> str:
    host = socket.gethostname()[:36] or "host"
    pid = os.getpid()
    nonce = uuid.uuid4().hex[:8]
    return f"{prefix}:{host}:{pid}:{nonce}"


def _utc_now_naive(now_override: Optional[datetime] = None) -> datetime:
    if now_override is not None:
        if now_override.tzinfo is not None:
            return now_override.astimezone(timezone.utc).replace(tzinfo=None)
        return now_override
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _upstash_configured() -> bool:
    return bool(
        (settings.UPSTASH_REDIS_REST_URL or "").strip()
        and (settings.UPSTASH_REDIS_REST_TOKEN or "").strip()
    )


def _try_upstash_acquire(lease_name: str, owner_id: str, ttl_seconds: int, force: bool) -> Optional[bool]:
    """Optional Upstash REST `SET key owner NX EX ttl` fast-path.

    Returns `True`/`False` when Upstash responds authoritatively, or `None` when
    unconfigured/unreachable so the caller falls back to the atomic SQL table.
    """
    if not _upstash_configured():
        return None
    url = settings.UPSTASH_REDIS_REST_URL.strip().rstrip("/")
    token = settings.UPSTASH_REDIS_REST_TOKEN.strip()
    redis_key = f"qp:lease:{lease_name}"
    cmd = ["SET", redis_key, owner_id, "EX", str(max(1, int(ttl_seconds)))]
    if not force:
        cmd.append("NX")
    try:
        resp = httpx.post(
            url,
            headers={"Authorization": f"Bearer {token}"},
            json=cmd,
            timeout=2.5,
        )
        if resp.status_code == 200:
            payload = resp.json()
            return payload.get("result") == "OK"
    except Exception as exc:  # noqa: BLE001
        logger.warning("Upstash lease fast-path unavailable (%s); falling back to DB lease.", type(exc).__name__)
    return None


def _try_upstash_release(lease_name: str, owner_id: str) -> None:
    if not _upstash_configured():
        return
    url = settings.UPSTASH_REDIS_REST_URL.strip().rstrip("/")
    token = settings.UPSTASH_REDIS_REST_TOKEN.strip()
    redis_key = f"qp:lease:{lease_name}"
    lua = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"
    try:
        httpx.post(
            url,
            headers={"Authorization": f"Bearer {token}"},
            json=["EVAL", lua, "1", redis_key, owner_id],
            timeout=2.0,
        )
    except Exception:  # noqa: BLE001
        pass


def get_lease_status(lease_name: str, target_engine=None) -> Optional[Dict[str, Any]]:
    eng = target_engine or engine
    ensure_worker_lease_table(eng)
    with eng.connect() as conn:
        row = conn.execute(
            text(
                "SELECT lease_name, owner_id, acquired_at, heartbeat_at, expires_at "
                "FROM worker_leases WHERE lease_name = :name"
            ),
            {"name": lease_name},
        ).mappings().first()
    if not row:
        return None
    return {
        "lease_name": row["lease_name"],
        "owner_id": row["owner_id"],
        "acquired_at": str(row["acquired_at"]) if row["acquired_at"] else None,
        "heartbeat_at": str(row["heartbeat_at"]) if row["heartbeat_at"] else None,
        "expires_at": str(row["expires_at"]) if row["expires_at"] else None,
    }


def acquire_worker_lease(
    lease_name: str,
    ttl_seconds: int = 300,
    owner_id: Optional[str] = None,
    force: bool = False,
    target_engine=None,
    now_override: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Atomically acquire or take over an expired lease on SQLite WAL or PostgreSQL."""
    eff_owner = (owner_id or "").strip() or make_worker_owner_id()
    ttl = max(1, int(ttl_seconds))

    if target_engine is None and now_override is None:
        upstash_res = _try_upstash_acquire(lease_name, eff_owner, ttl, force=force)
        if upstash_res is False:
            return {
                "acquired": False,
                "backend": "upstash_redis",
                "lease_name": lease_name,
                "owner_id": eff_owner,
                "holder": None,
            }

    eng = target_engine or engine
    ensure_worker_lease_table(eng)
    is_pg = eng.dialect.name == "postgresql"
    now_dt = _utc_now_naive(now_override)
    exp_dt = now_dt + timedelta(seconds=ttl)

    seed_sql = (
        "INSERT INTO worker_leases (lease_name, owner_id, acquired_at, heartbeat_at, expires_at) "
        "VALUES (:name, '', :epoch, :epoch, :epoch) "
        "ON CONFLICT (lease_name) DO NOTHING"
        if is_pg
        else "INSERT OR IGNORE INTO worker_leases (lease_name, owner_id, acquired_at, heartbeat_at, expires_at) "
        "VALUES (:name, '', :epoch, :epoch, :epoch)"
    )

    update_sql = (
        "UPDATE worker_leases "
        "SET owner_id = :owner, acquired_at = :now, heartbeat_at = :now, expires_at = :exp "
        "WHERE lease_name = :name "
        "AND (:force = 1 OR expires_at <= :now OR owner_id = :owner)"
    )

    with eng.begin() as conn:
        conn.execute(text(seed_sql), {"name": lease_name, "epoch": _EPOCH_NAIVE})
        res = conn.execute(
            text(update_sql),
            {
                "name": lease_name,
                "owner": eff_owner,
                "now": now_dt,
                "exp": exp_dt,
                "force": 1 if force else 0,
            },
        )
        acquired = (res.rowcount or 0) == 1

    holder = None if acquired else get_lease_status(lease_name, target_engine=eng)
    return {
        "acquired": acquired,
        "backend": "database",
        "lease_name": lease_name,
        "owner_id": eff_owner,
        "expires_at": exp_dt.isoformat() + "Z",
        "holder": holder,
    }


def renew_worker_lease(
    lease_name: str,
    owner_id: str,
    ttl_seconds: int = 300,
    target_engine=None,
    now_override: Optional[datetime] = None,
) -> bool:
    """Extend `expires_at` iff `owner_id` still holds `lease_name`."""
    eng = target_engine or engine
    ensure_worker_lease_table(eng)
    now_dt = _utc_now_naive(now_override)
    exp_dt = now_dt + timedelta(seconds=max(1, int(ttl_seconds)))
    with eng.begin() as conn:
        res = conn.execute(
            text(
                "UPDATE worker_leases "
                "SET heartbeat_at = :now, expires_at = :exp "
                "WHERE lease_name = :name AND owner_id = :owner"
            ),
            {"name": lease_name, "owner": owner_id, "now": now_dt, "exp": exp_dt},
        )
        return (res.rowcount or 0) == 1


def release_worker_lease(
    lease_name: str,
    owner_id: str,
    target_engine=None,
) -> bool:
    """Release `lease_name` immediately iff still owned by `owner_id`."""
    if target_engine is None:
        _try_upstash_release(lease_name, owner_id)
    eng = target_engine or engine
    ensure_worker_lease_table(eng)
    with eng.begin() as conn:
        res = conn.execute(
            text(
                "UPDATE worker_leases "
                "SET expires_at = :epoch "
                "WHERE lease_name = :name AND owner_id = :owner"
            ),
            {"name": lease_name, "owner": owner_id, "epoch": _EPOCH_NAIVE},
        )
        return (res.rowcount or 0) == 1


@contextmanager
def worker_lease_guard(
    lease_name: str,
    ttl_seconds: int = 300,
    owner_id: Optional[str] = None,
    force: bool = False,
    target_engine=None,
) -> Generator[Dict[str, Any], None, None]:
    """Context manager that acquires a distributed worker lease and releases on exit."""
    claim = acquire_worker_lease(
        lease_name=lease_name,
        ttl_seconds=ttl_seconds,
        owner_id=owner_id,
        force=force,
        target_engine=target_engine,
    )
    try:
        yield claim
    finally:
        if claim.get("acquired"):
            try:
                release_worker_lease(
                    lease_name=lease_name,
                    owner_id=claim["owner_id"],
                    target_engine=target_engine,
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Failed to release worker lease %s: %s", lease_name, type(exc).__name__)
