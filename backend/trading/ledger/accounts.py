"""Broker account lifecycle, synchronization and cache invalidation."""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List

from sqlalchemy import event as _sa_event, func

from models.trading import AccountSnapshot, BrokerAccount, RiskPolicy
from trading.brokers.base import BrokerAdapterError
from trading.brokers.registry import BROKER_CATALOG
from trading.vault import sanitize_broker_error, vault

from . import _service, common
from .common import SessionLocal, _parse_json, ensure_trading_tables
from .manual_import import create_manual_ledger_account
from .serialization import _safe_account_failure, _serialize_account, _serialize_snapshot
from .snapshots import _local_paper_snapshot_is_stale, _persist_snapshot


def _invalidate_trading_accounts_cache(*_args: Any, **_kwargs: Any) -> None:
    try:
        from data_gateway.gateway import gateway

        gateway.cache.invalidate_prefix("trading:accounts:")
        gateway.cache.invalidate_prefix("settings_health:")
    except Exception:
        pass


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
            _service(common)._ensure_defaults(db)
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
                    adapter = _service(common)._build_adapter(acct)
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
        _service(common)._ensure_defaults(db)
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
        adapter = _service(common)._build_adapter(acct)
        health = adapter.test_connection()
        acct.status = "ACTIVE" if health.ok else "ERROR"
        acct.last_error = None if health.ok else health.message[:300]
        db.commit()
        return health.to_dict()
    finally:
        db.close()


def sync_broker_account(account_id: int) -> Dict[str, Any]:
    ensure_trading_tables()
    db = SessionLocal()
    try:
        acct = db.query(BrokerAccount).filter_by(id=account_id).first()
        if acct is None:
            raise LookupError("账户不存在。")
        adapter = _service(common)._build_adapter(acct)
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
