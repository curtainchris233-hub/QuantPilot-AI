"""Account, snapshot, policy and order representations."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from models.trading import AccountSnapshot, BrokerAccount, ExecutionOrder, RiskPolicy
from trading.risk_guard import HARD_LIMIT_BOUNDS, parse_whitelist
from trading.vault import mask_credentials_map, sanitize_broker_error, vault

from .common import _classify_account_book, _iso_utc, _parse_json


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
