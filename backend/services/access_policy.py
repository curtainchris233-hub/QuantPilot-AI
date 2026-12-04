"""Separate identity, paper-trading administration, and real-order capability.

A user role answers "who is this viewer". It must never be used as proof that a
real broker channel is configured, unlocked, and safe enough to submit orders.
"""

from __future__ import annotations

from typing import Any, Dict

import database
from config import get_effective_runtime_mode


def _safe_live_state(
    *,
    authenticated: bool,
    can_manage_cloud: bool,
    runtime_mode: str,
) -> Dict[str, Any]:
    state: Dict[str, Any] = {
        "broker_live_account_configured": False,
        "broker_live_trade_enabled": False,
        "live_unlock_active": False,
        "kill_switch_active": False,
        "execution_mode": "UNKNOWN",
        "live_channel_enabled": False,
        "can_submit_live_order": False,
        "reason": "NOT_AUTHENTICATED" if not authenticated else "LIVE_CHANNEL_NOT_CONFIGURED",
    }
    if not authenticated or not can_manage_cloud or runtime_mode == "local_research":
        if authenticated and runtime_mode == "local_research":
            state["reason"] = "LOCAL_RESEARCH_LIVE_ISOLATED"
        return state

    try:
        from models.trading import BrokerAccount, RiskPolicy

        with database.SessionLocal() as db:
            policy = db.query(RiskPolicy).order_by(RiskPolicy.id.asc()).first()
            live_accounts = (
                db.query(BrokerAccount)
                .filter(
                    BrokerAccount.environment == "LIVE",
                    BrokerAccount.status == "ACTIVE",
                )
                .all()
            )
            execution_mode = str(getattr(policy, "execution_mode", "READ_ONLY_PAPER") or "READ_ONLY_PAPER")
            live_unlocked = bool(
                policy is not None
                and getattr(policy, "live_unlocked_at", None) is not None
                and execution_mode in ("SEMI_AUTO", "LIVE_AUTO")
            )
            kill_active = bool(getattr(policy, "kill_switch_active", False))
            broker_configured = bool(live_accounts)
            trade_enabled = any(
                str(getattr(account, "access_mode", "") or "").upper() == "TRADE_ENABLED"
                for account in live_accounts
            )
    except Exception:
        state["reason"] = "LIVE_STATE_UNVERIFIED"
        return state

    live_channel_enabled = broker_configured and trade_enabled and live_unlocked and not kill_active
    if not broker_configured:
        reason = "BROKER_LIVE_ACCOUNT_NOT_CONFIGURED"
    elif not trade_enabled:
        reason = "BROKER_LIVE_ACCOUNT_READ_ONLY"
    elif kill_active:
        reason = "KILL_SWITCH_ACTIVE"
    elif not live_unlocked:
        reason = "LIVE_EXECUTION_NOT_UNLOCKED"
    else:
        reason = None

    state.update(
        {
            "broker_live_account_configured": broker_configured,
            "broker_live_trade_enabled": trade_enabled,
            "live_unlock_active": live_unlocked,
            "kill_switch_active": kill_active,
            "execution_mode": execution_mode,
            "live_channel_enabled": live_channel_enabled,
            "can_submit_live_order": live_channel_enabled,
            "reason": reason,
        }
    )
    return state


def resolve_access_capabilities(auth_summary: Dict[str, Any]) -> Dict[str, Any]:
    """Return independently testable capabilities for a resolved viewer identity."""
    role = str(auth_summary.get("viewer_role") or "public").strip().lower()
    access_tier = str(auth_summary.get("access_tier") or "PUBLIC_READ_ONLY").strip().upper()
    runtime_mode = str(auth_summary.get("runtime_mode") or get_effective_runtime_mode()).strip().lower()

    authenticated = role in {"admin", "local_owner"} and access_tier in {
        "ADMIN",
        "LOCAL_DEV",
        "LOCAL_RESEARCH",
    }
    can_manage_cloud = authenticated and role == "admin" and runtime_mode == "cloud"
    can_manage_paper = authenticated
    live_state = _safe_live_state(
        authenticated=authenticated,
        can_manage_cloud=can_manage_cloud,
        runtime_mode=runtime_mode,
    )
    can_submit_live_order = bool(
        authenticated
        and can_manage_cloud
        and runtime_mode == "cloud"
        and live_state["live_channel_enabled"]
        and live_state["can_submit_live_order"]
    )

    return {
        "authenticated": authenticated,
        "viewer_role": role,
        "access_tier": access_tier,
        "runtime_mode": runtime_mode,
        "can_read_public_research": True,
        "can_manage_cloud": can_manage_cloud,
        "can_manage_paper_account": can_manage_paper,
        "can_view_broker_status": authenticated,
        "live_channel_enabled": bool(live_state["live_channel_enabled"]),
        "can_execute_live": can_submit_live_order,
        "can_submit_live_order": can_submit_live_order,
        "requires_second_confirmation": True,
        "live_restriction_reason": live_state["reason"],
        "live_state": {
            key: value
            for key, value in live_state.items()
            if key != "reason"
        },
    }
