"""Unified Multi-Broker Portfolio Sync, Risk Policy Management & Order Execution Service."""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

import httpx

from data_gateway.gateway import gateway
from data_gateway.symbols import resolve_symbol_identity
from database import SessionLocal, ensure_default_account, ensure_trading_tables
from models.trading import AccountSnapshot, BrokerAccount, ExecutionOrder, RiskPolicy, StrategyPosition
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
    """Ensure built-in Local Paper account and singleton RiskPolicy row exist."""
    policy = db.query(RiskPolicy).order_by(RiskPolicy.id.asc()).first()
    if policy is None:
        policy = RiskPolicy()
        db.add(policy)
        db.flush()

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

    db.commit()
    db.refresh(local_acct)
    db.refresh(policy)
    return local_acct, policy


def _build_adapter(account: BrokerAccount) -> BaseBrokerAdapter:
    creds = vault.decrypt_dict(account.credentials_encrypted) if account.credentials_encrypted else {}
    cfg = _parse_json(account.config_json, {})
    http_client = _ADAPTER_HTTP_CLIENT_FACTORY(account) if _ADAPTER_HTTP_CLIENT_FACTORY else None
    return create_broker_adapter(
        account.broker,
        environment=account.environment,
        credentials=creds,
        config=cfg if isinstance(cfg, dict) else {},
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
    return {
        "id": account.id,
        "name": account.name,
        "broker": account.broker,
        "environment": account.environment,
        "access_mode": account.access_mode,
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
    """Atomically attribute incremental filled_qty delta to StrategyPosition(account_id, strategy_id, symbol)."""
    total_filled = max(0.0, float(order_row.filled_qty or 0.0))
    already_acc = max(0.0, float(getattr(order_row, "accounted_filled_qty", 0.0) or 0.0))
    # Out-of-order fill regression guard: never move accounted or cumulative filled backwards!
    if total_filled <= already_acc + 1e-9:
        return 0.0

    delta_qty = total_filled - already_acc
    strat_key = (order_row.strategy_id or "").strip() or "manual"
    fill_px = float(order_row.filled_avg_price or order_row.limit_price or order_row.reference_price or 0.0)

    pos = (
        db.query(StrategyPosition)
        .filter_by(account_id=order_row.account_id, strategy_id=strat_key, symbol=order_row.symbol.upper())
        .first()
    )
    if pos is None:
        pos = StrategyPosition(
            account_id=order_row.account_id,
            strategy_id=strat_key,
            strategy_version_id=getattr(order_row, "strategy_version_id", None),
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
    if order_row.side.upper() == "BUY":
        new_qty = old_qty + delta_qty
        pos.avg_entry_price = round(((old_qty * old_avg) + (delta_qty * fill_px)) / max(new_qty, 1e-9), 6)
        pos.quantity = round(new_qty, 6)
    else:
        matched = min(old_qty, delta_qty)
        if matched > 1e-9 and fill_px > 0 and old_avg > 0:
            fee_share = float(order_row.fee or 0.0) * (delta_qty / max(total_filled, 1e-9))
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
        rows = q.order_by(StrategyPosition.account_id.asc(), StrategyPosition.strategy_id.asc(), StrategyPosition.symbol.asc()).all()
        items = [
            {
                "id": r.id,
                "account_id": r.account_id,
                "strategy_id": r.strategy_id,
                "strategy_version_id": r.strategy_version_id,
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


def list_broker_accounts() -> Dict[str, Any]:
    ensure_trading_tables()
    db = SessionLocal()
    try:
        _ensure_defaults(db)
        accounts = db.query(BrokerAccount).order_by(BrokerAccount.is_default.desc(), BrokerAccount.id.asc()).all()
        items = []
        for acct in accounts:
            snap = (
                db.query(AccountSnapshot)
                .filter_by(account_id=acct.id)
                .order_by(AccountSnapshot.synced_at.desc(), AccountSnapshot.id.desc())
                .first()
            )
            if snap is None and acct.broker == "local_paper":
                adapter = _build_adapter(acct)
                snap = _persist_snapshot(db, acct, adapter.fetch_balances(), adapter.fetch_positions())
            items.append(_serialize_account(acct, snap))
        return {"count": len(items), "accounts": items, "catalog": BROKER_CATALOG}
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
        db.query(AccountSnapshot).filter_by(account_id=acct.id).delete()
        db.delete(acct)
        db.commit()
        return {"deleted": True, "account_id": account_id}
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
        accounts = db.query(BrokerAccount).order_by(BrokerAccount.is_default.desc(), BrokerAccount.id.asc()).all()
        totals_by_currency: Dict[str, Dict[str, float]] = {}
        all_positions: List[Dict[str, Any]] = []
        account_cards: List[Dict[str, Any]] = []

        for acct in accounts:
            snap = (
                db.query(AccountSnapshot)
                .filter_by(account_id=acct.id)
                .order_by(AccountSnapshot.synced_at.desc(), AccountSnapshot.id.desc())
                .first()
            )
            if snap is None and acct.broker == "local_paper":
                adapter = _build_adapter(acct)
                snap = _persist_snapshot(db, acct, adapter.fetch_balances(), adapter.fetch_positions())
            account_cards.append(_serialize_account(acct, snap))

            if snap is None:
                continue
            ccy = snap.base_currency or "USD"
            bucket = totals_by_currency.setdefault(
                ccy,
                {"total_equity": 0.0, "available_cash": 0.0, "holdings_value": 0.0, "unrealized_pnl": 0.0},
            )
            bucket["total_equity"] = round(bucket["total_equity"] + float(snap.total_equity), 4)
            bucket["available_cash"] = round(bucket["available_cash"] + float(snap.available_cash), 4)
            bucket["holdings_value"] = round(bucket["holdings_value"] + float(snap.holdings_value), 4)
            bucket["unrealized_pnl"] = round(bucket["unrealized_pnl"] + float(snap.unrealized_pnl), 4)

            for pos in _parse_json(snap.positions_json, []):
                all_positions.append(
                    {
                        **pos,
                        "account_id": acct.id,
                        "account_name": acct.name,
                        "broker": acct.broker,
                        "environment": acct.environment,
                    }
                )

        pending_confirm_count = db.query(ExecutionOrder).filter_by(status="PENDING_CONFIRM").count()
        policy = db.query(RiskPolicy).order_by(RiskPolicy.id.asc()).first()

        return {
            "as_of": datetime.now(timezone.utc).isoformat(),
            "accounts_count": len(account_cards),
            "totals_by_currency": totals_by_currency,
            "positions": all_positions,
            "accounts": account_cards,
            "pending_confirm_count": pending_confirm_count,
            "risk_policy": _serialize_policy(policy) if policy else None,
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
) -> Dict[str, Any]:
    ensure_trading_tables()
    db = SessionLocal()
    cancelled_count = 0
    try:
        _, policy = _ensure_defaults(db)
        policy.kill_switch_active = bool(active)
        if active:
            policy.kill_switch_reason = (reason or "用户手动触发一键急停（Kill-Switch）")[:250]
            policy.kill_switch_triggered_at = _utcnow_naive()
            policy.live_unlocked_at = None
            # Also downgrade LIVE_AUTO -> SEMI_AUTO immediately for safety
            if policy.execution_mode == "LIVE_AUTO":
                policy.execution_mode = "SEMI_AUTO"
            if cancel_open_orders:
                pending = (
                    db.query(ExecutionOrder)
                    .filter(ExecutionOrder.status.in_(["PENDING_CONFIRM", "SUBMITTED", "PARTIALLY_FILLED"]))
                    .all()
                )
                for ord_row in pending:
                    if ord_row.status in ("SUBMITTED", "PARTIALLY_FILLED") and ord_row.broker_order_id:
                        acct = db.query(BrokerAccount).filter_by(id=ord_row.account_id).first()
                        if acct is not None:
                            try:
                                adapter = _build_adapter(acct)
                                adapter.cancel_order(ord_row.broker_order_id, symbol=ord_row.symbol)
                            except Exception as exc:
                                logger.warning("Kill-switch remote cancel failed for %s: %s", ord_row.id, exc)
                    _apply_order_fill_delta_to_strategy_position(db, ord_row)
                    ord_row.status = "CANCELLED"
                    ord_row.reject_reason = f"Kill-Switch 急停自动撤单：{policy.kill_switch_reason}"
                    cancelled_count += 1
        else:
            policy.kill_switch_reason = None
            policy.kill_switch_triggered_at = None

        db.commit()
        db.refresh(policy)

        halted_bots = 0
        if active:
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

        return {
            "policy": _serialize_policy(policy),
            "cancelled_orders": cancelled_count,
            "halted_bots": halted_bots,
            "scope": {
                "blocks_new_entries": bool(active),
                "cancels_open_and_partial_orders": bool(active and cancel_open_orders),
                "halts_running_bots": bool(active),
                "relocks_live_auto": bool(active),
                "liquidates_existing_positions": False,
                "scope_note_zh": (
                    "急停立即冻结一切新开仓、撤销未成交与部分成交挂单、暂停全部运行中机器人并重锁 LIVE_AUTO；"
                    "为避免恐慌性市价冲击，不会在未经人工确认下强平已有现货持仓。"
                ),
            },
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _load_account_risk_context(
    db,
    account: BrokerAccount,
    symbol: str,
) -> Dict[str, Any]:
    """Gather current equity, existing symbol exposure, day-start equity, peak equity & today's orders."""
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
    if snap is not None:
        snap_base = "USD" if (snap.base_currency or "USD").upper() in ("USD", "USDT", "USDC") else (snap.base_currency or "USD").upper()
        fx_rates_cache = None
        for p in _parse_json(snap.positions_json, []):
            p_sym = str(p.get("symbol") or "").strip().upper()
            p_qty = float(p.get("quantity") or 0.0)
            if p_sym and p_qty > 1e-9 and p_sym not in held_symbols:
                held_symbols.append(p_sym)
            if p_sym == symbol.upper():
                existing_qty += p_qty
                raw_mv = float(p.get("market_value") or 0.0)
                p_ccy_raw = str(p.get("currency") or snap_base).upper()
                p_ccy = "USD" if p_ccy_raw in ("USD", "USDT", "USDC") else p_ccy_raw
                if p_ccy != snap_base and raw_mv != 0.0:
                    from services.fx_rates import cross_rate, get_units_per_usd_snapshot

                    if fx_rates_cache is None:
                        fx_rates_cache = get_units_per_usd_snapshot()["rates_per_usd"]
                    raw_mv = raw_mv * cross_rate(p_ccy, snap_base, fx_rates_cache)
                existing_val += raw_mv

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
    }


def submit_order_intent(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Validate, risk-check, and route a trade order intent according to the 3-tier safety policy."""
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

    ref_price_raw = payload.get("reference_price")
    ref_price = float(ref_price_raw) if ref_price_raw not in (None, "") else (limit_price or 0.0)
    if ref_price <= 0:
        try:
            q = gateway.get_quote(canonical)
            if q and (q.get("price") or 0) > 0:
                ref_price = float(q["price"])
        except Exception:
            pass

    sl_raw = payload.get("stop_loss_price")
    stop_loss = float(sl_raw) if sl_raw not in (None, "") else None
    tp_raw = payload.get("take_profit_price")
    take_profit = float(tp_raw) if tp_raw not in (None, "") else None

    client_order_id = str(payload.get("client_order_id") or f"QP-{uuid.uuid4().hex[:14].upper()}").strip()[:96]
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

    entry_snapshot = payload.get("entry_snapshot") if isinstance(payload.get("entry_snapshot"), dict) else None
    force_human_confirm = bool(payload.get("force_human_confirm", False)) or bool(
        veto_result and veto_result.get("force_human_confirm")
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

    db = SessionLocal()
    try:
        default_acct, policy = _ensure_defaults(db)

        # Idempotency check
        existing = db.query(ExecutionOrder).filter_by(client_order_id=client_order_id).first()
        if existing is not None:
            return {
                "duplicate": True,
                "order": _serialize_order(existing),
                "risk_evaluation": _parse_json(existing.risk_check_json, None),
                "laws_evaluation": _parse_json(getattr(existing, "laws_json", None), None),
            }

        account_id = payload.get("account_id")
        if account_id is not None:
            acct = db.query(BrokerAccount).filter_by(id=int(account_id)).first()
            if acct is None:
                raise LookupError("指定的交易账户不存在。")
        else:
            acct = default_acct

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
        adv_raw = payload.get("avg_daily_volume")
        avg_daily_volume = float(adv_raw) if adv_raw not in (None, "") else None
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
            same_day_bought_qty=ctx["same_day_bought_qty"],
            day_start_equity=ctx["day_start_equity"],
            peak_equity=ctx["peak_equity"],
            today_order_count=ctx["today_order_count"],
            already_confirmed=False,
            held_symbols=ctx["held_symbols"],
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
        _apply_order_fill_delta_to_strategy_position(db, order_row)
        db.commit()
        db.refresh(order_row)

        # Refresh local_paper snapshot immediately so RiskGuard sees updated positions/cash
        if acct.broker == "local_paper":
            _persist_snapshot(db, acct, adapter.fetch_balances(), adapter.fetch_positions())
    except BrokerAdapterError as exc:
        safe_err = sanitize_broker_error(str(exc), creds.values())
        order_row.status = "FAILED"
        order_row.reject_reason = safe_err[:300]
        db.commit()
        db.refresh(order_row)

    return {
        "duplicate": False,
        "order": _serialize_order(order_row),
        "risk_evaluation": risk_dict,
    }


def confirm_pending_order(order_id: int) -> Dict[str, Any]:
    """Human confirmation of a `PENDING_CONFIRM` order with idempotent replay, TTL, protections & M4 approval recheck."""
    ensure_trading_tables()
    db = SessionLocal()
    try:
        _, policy = _ensure_defaults(db)
        order_row = db.query(ExecutionOrder).filter_by(id=order_id).first()
        if order_row is None:
            raise LookupError("委托单不存在。")

        # P0-08 / T08 Idempotent double-confirm replay: never double-submit or error on already-dispatched orders!
        if order_row.status in ("SUBMITTED", "PARTIALLY_FILLED", "FILLED"):
            return {
                "duplicate": True,
                "duplicate_confirm": True,
                "idempotent_replay": True,
                "order": _serialize_order(order_row),
                "risk_evaluation": _parse_json(order_row.risk_check_json, None),
            }
        if order_row.status != "PENDING_CONFIRM":
            raise ValueError(f"当前订单状态为 {order_row.status}，无法确认执行。")

        ttl_mins = int(getattr(policy, "pending_order_ttl_minutes", 60) or 60)
        if order_row.created_at is not None and (_utcnow_naive() - order_row.created_at) > timedelta(minutes=ttl_mins):
            order_row.status = "EXPIRED"
            order_row.reject_reason = f"待人工确认委托已超过有效期（{ttl_mins} 分钟），系统已自动作废。"
            db.commit()
            db.refresh(order_row)
            raise ValueError(order_row.reject_reason)

        acct = db.query(BrokerAccount).filter_by(id=order_row.account_id).first()
        if acct is None:
            raise LookupError("订单所属账户不存在。")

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

        req = OrderRequest(
            client_order_id=order_row.client_order_id,
            symbol=order_row.symbol,
            market=order_row.market,
            side=order_row.side,
            order_type=order_row.order_type,
            quantity=float(order_row.quantity),
            reference_price=float(order_row.reference_price),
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
            same_day_bought_qty=ctx["same_day_bought_qty"],
            day_start_equity=ctx["day_start_equity"],
            peak_equity=ctx["peak_equity"],
            today_order_count=ctx["today_order_count"],
            already_confirmed=True,
            held_symbols=ctx["held_symbols"],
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
    ensure_trading_tables()
    db = SessionLocal()
    try:
        order_row = db.query(ExecutionOrder).filter_by(id=order_id).first()
        if order_row is None:
            raise LookupError("委托单不存在。")
        if order_row.status in ("FILLED", "CANCELLED", "RISK_REJECTED", "EXPIRED"):
            raise ValueError(f"订单当前状态为 {order_row.status}，不可撤销。")

        if order_row.status in ("SUBMITTED", "PARTIALLY_FILLED") and order_row.broker_order_id:
            acct = db.query(BrokerAccount).filter_by(id=order_row.account_id).first()
            if acct is not None:
                adapter = _build_adapter(acct)
                adapter.cancel_order(order_row.broker_order_id, symbol=order_row.symbol)

        _apply_order_fill_delta_to_strategy_position(db, order_row)
        order_row.status = "CANCELLED"
        order_row.reject_reason = (
            f"用户主动撤单（已成交 {float(order_row.filled_qty):.4g}，剩余已撤）"
            if float(order_row.filled_qty or 0.0) > 1e-9
            else "用户主动撤销"
        )
        db.commit()
        db.refresh(order_row)
        return {"order": _serialize_order(order_row)}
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
    """Authoritatively reconcile local `SUBMITTED` & `PARTIALLY_FILLED` orders against venue state (vn.py / Nautilus OMS pattern)."""
    ensure_trading_tables()
    exp_res = expire_stale_pending_orders() if expire_pending else {"expired_count": 0, "expired_order_ids": []}

    db = SessionLocal()
    checked_count = 0
    reconciled_filled = 0
    reconciled_partial = 0
    reconciled_cancelled = 0
    still_open = 0
    accounts_synced = 0
    details: List[Dict[str, Any]] = []
    errors: List[str] = []

    try:
        q = db.query(ExecutionOrder).filter(ExecutionOrder.status.in_(["SUBMITTED", "PARTIALLY_FILLED"]))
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
                            open_by_id[str(v)] = vo

                for ord_row in ord_list:
                    checked_count += 1
                    matched_vo = None
                    if ord_row.broker_order_id and str(ord_row.broker_order_id) in open_by_id:
                        matched_vo = open_by_id[str(ord_row.broker_order_id)]
                    elif ord_row.client_order_id and str(ord_row.client_order_id) in open_by_id:
                        matched_vo = open_by_id[str(ord_row.client_order_id)]

                    expected_qty = max(0.0, float(ord_row.quantity or 0.0))
                    prev_filled = max(0.0, float(ord_row.filled_qty or 0.0))

                    if matched_vo is not None:
                        vo_filled, vo_avg_px = _extract_venue_fill_info(matched_vo)
                        # Monotonic non-decreasing fill guard (prevents out-of-order WS/REST packet regression!)
                        eff_filled = prev_filled
                        if vo_filled is not None and vo_filled > prev_filled + 1e-9:
                            eff_filled = min(expected_qty, vo_filled)
                            if vo_avg_px and vo_avg_px > 0:
                                ord_row.filled_avg_price = vo_avg_px
                            elif ord_row.filled_avg_price is None or ord_row.filled_avg_price <= 0:
                                ord_row.filled_avg_price = float(ord_row.limit_price or ord_row.reference_price)
                            ord_row.filled_qty = eff_filled
                            _apply_order_fill_delta_to_strategy_position(db, ord_row)

                        if 1e-9 < eff_filled < expected_qty - 1e-9:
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

        return {
            "reconciled_at": datetime.now(timezone.utc).isoformat(),
            "expired_pending_count": exp_res["expired_count"],
            "expired_order_ids": exp_res["expired_order_ids"],
            "checked_submitted_count": checked_count,
            "reconciled_filled_count": reconciled_filled,
            "reconciled_partial_count": reconciled_partial,
            "reconciled_cancelled_count": reconciled_cancelled,
            "still_open_count": still_open,
            "accounts_synced": accounts_synced,
            "details": details,
            "errors": errors,
        }
    finally:
        db.close()
