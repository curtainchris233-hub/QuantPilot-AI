"""QP-010: identity roles, paper administration, and real-order permission are independent."""

from __future__ import annotations

from api.settings import _derive_overall_health_status
from services import access_policy


def test_admin_role_alone_does_not_enable_real_orders(monkeypatch):
    monkeypatch.setattr(
        access_policy,
        "_safe_live_state",
        lambda **_: {
            "broker_live_account_configured": False,
            "broker_live_trade_enabled": False,
            "live_unlock_active": False,
            "kill_switch_active": False,
            "execution_mode": "READ_ONLY_PAPER",
            "live_channel_enabled": False,
            "can_submit_live_order": False,
            "reason": "BROKER_LIVE_ACCOUNT_NOT_CONFIGURED",
        },
    )

    caps = access_policy.resolve_access_capabilities(
        {
            "viewer_role": "admin",
            "access_tier": "ADMIN",
            "runtime_mode": "cloud",
        }
    )

    assert caps["authenticated"] is True
    assert caps["can_manage_cloud"] is True
    assert caps["can_manage_paper_account"] is True
    assert caps["live_channel_enabled"] is False
    assert caps["can_submit_live_order"] is False
    assert caps["can_execute_live"] is False
    assert caps["requires_second_confirmation"] is True


def test_real_order_requires_every_live_gate(monkeypatch):
    monkeypatch.setattr(
        access_policy,
        "_safe_live_state",
        lambda **_: {
            "broker_live_account_configured": True,
            "broker_live_trade_enabled": True,
            "live_unlock_active": True,
            "kill_switch_active": False,
            "execution_mode": "SEMI_AUTO",
            "live_channel_enabled": True,
            "can_submit_live_order": True,
            "reason": None,
        },
    )

    caps = access_policy.resolve_access_capabilities(
        {
            "viewer_role": "admin",
            "access_tier": "ADMIN",
            "runtime_mode": "cloud",
        }
    )
    assert caps["can_execute_live"] is True
    assert caps["live_restriction_reason"] is None
    assert caps["requires_second_confirmation"] is True


def test_public_and_local_owner_never_receive_live_capability(monkeypatch):
    monkeypatch.setattr(
        access_policy,
        "_safe_live_state",
        lambda **_: {
            "broker_live_account_configured": True,
            "broker_live_trade_enabled": True,
            "live_unlock_active": True,
            "kill_switch_active": False,
            "execution_mode": "LIVE_AUTO",
            "live_channel_enabled": True,
            "can_submit_live_order": True,
            "reason": None,
        },
    )

    public_caps = access_policy.resolve_access_capabilities(
        {
            "viewer_role": "public",
            "access_tier": "PUBLIC_READ_ONLY",
            "runtime_mode": "cloud",
        }
    )
    local_caps = access_policy.resolve_access_capabilities(
        {
            "viewer_role": "local_owner",
            "access_tier": "LOCAL_RESEARCH",
            "runtime_mode": "local_research",
        }
    )
    assert public_caps["can_manage_paper_account"] is False
    assert public_caps["can_execute_live"] is False
    assert local_caps["can_manage_paper_account"] is True
    assert local_caps["can_manage_cloud"] is False
    assert local_caps["can_execute_live"] is False


def test_overall_health_does_not_hide_stale_or_degraded_subsystems():
    subsystems = {
        "database": {"status": "healthy", "blocks_operations": False},
        "market_data": {"status": "degraded", "blocks_operations": False},
        "background_scan": {"status": "stale", "blocks_operations": False},
        "notifications": {"status": "unconfigured", "blocks_operations": False},
        "auth": {"status": "restricted", "blocks_operations": False},
    }

    assert _derive_overall_health_status(db_ok=True, subsystems_v2=subsystems) == "DEGRADED"
    assert (
        _derive_overall_health_status(
            db_ok=True,
            subsystems_v2={
                "database": {"status": "healthy", "blocks_operations": False},
                "notifications": {"status": "unconfigured", "blocks_operations": False},
                "auth": {"status": "restricted", "blocks_operations": False},
            },
        )
        == "HEALTHY"
    )
    assert (
        _derive_overall_health_status(
            db_ok=True,
            subsystems_v2={
                "database": {"status": "healthy", "blocks_operations": True},
            },
        )
        == "DEGRADED"
    )
    assert _derive_overall_health_status(db_ok=False, subsystems_v2={}) == "DEGRADED"


def test_local_research_execution_isolation_is_not_a_health_degradation():
    subsystems = {
        key: {"status": "healthy", "blocks_operations": False}
        for key in (
            "auth",
            "local_engine",
            "data_feeds",
            "cloud_api",
            "background_scan",
            "daily_report_scheduler",
            "notification_channels",
            "database",
        )
    }
    subsystems["broker_execution"] = {
        "status": "restricted",
        "blocks_operations": False,
    }
    assert _derive_overall_health_status(db_ok=True, subsystems_v2=subsystems) == "HEALTHY"
