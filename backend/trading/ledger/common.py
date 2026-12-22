"""Shared sessions, trading schema, account defaults and adapter construction."""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Tuple

import httpx
from sqlalchemy import inspect as sa_inspect, text as sa_text

import database
from database import Base, ensure_default_account
from models.trading import (
    BrokerAccount,
    ExecutionFill,
    ExecutorLease,
    ManualLedgerEvent,
    RiskPolicy,
    TradeJournalNote,
)
from trading.brokers import registry
from trading.brokers.base import BaseBrokerAdapter
from trading.vault import vault

from . import _service


logger = logging.getLogger("trading.execution_service")

# Optional test-injection hook for custom httpx.Client per broker
_ADAPTER_HTTP_CLIENT_FACTORY: Optional[Callable[[BrokerAccount], Optional[httpx.Client]]] = None
_oms_m4_schema_lock = threading.Lock()
_oms_m4_ready_engine_id: Optional[int] = None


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
    return _service(registry).create_broker_adapter(
        account.broker,
        environment=account.environment,
        credentials=creds,
        config=cfg_dict,
        http_client=http_client,
    )
