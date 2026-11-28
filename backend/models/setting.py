from typing import Dict

from datetime import datetime, timezone
from sqlalchemy import Column, DateTime, String, Text, event
from database import Base

LOCAL_AUTHORITATIVE = "LOCAL_AUTHORITATIVE"
CLOUD_AUTHORITATIVE = "CLOUD_AUTHORITATIVE"
SYNCABLE = "SYNCABLE"

VALID_SETTING_SCOPES = frozenset({LOCAL_AUTHORITATIVE, CLOUD_AUTHORITATIVE, SYNCABLE})

# Canonical authority scope classification per Manual v1.1 §3.3 & PROJECT.md § Contract 1
SETTING_SCOPE_MAP: Dict[str, str] = {
    # Local workstation only — never pushed as formal cloud authority
    "llm_runtime_config": LOCAL_AUTHORITATIVE,
    "window_layout": LOCAL_AUTHORITATIVE,
    "workspace_layout": LOCAL_AUTHORITATIVE,
    "local_cache_policy": LOCAL_AUTHORITATIVE,
    "chart_preferences": LOCAL_AUTHORITATIVE,
    "onboarding_state": LOCAL_AUTHORITATIVE,
    # Syncable user preferences / watchlists / drafts (versioned sync)
    "personal_watchlist": SYNCABLE,
    "personal_watchlist_groups": SYNCABLE,
    "watchlist_groups": SYNCABLE,
    "runtime_config": SYNCABLE,
    "user_preferences": SYNCABLE,
    "theme_preferences": SYNCABLE,
    "screener_saved_filters": SYNCABLE,
    # Cloud-authoritative production dispatch, formal signal rules, broker & approval controls
    "daily_report_config": CLOUD_AUTHORITATIVE,
    "trend_webhook_config": CLOUD_AUTHORITATIVE,
    "tv_webhook_bridge_config": CLOUD_AUTHORITATIVE,
    "monitor_config": CLOUD_AUTHORITATIVE,
    "notification_channels": CLOUD_AUTHORITATIVE,
    "risk_policy": CLOUD_AUTHORITATIVE,
    "kill_switch": CLOUD_AUTHORITATIVE,
    "broker_credentials": CLOUD_AUTHORITATIVE,
    "strategy_approval": CLOUD_AUTHORITATIVE,
    "formal_signal_rules": CLOUD_AUTHORITATIVE,
}


def normalize_canonical_setting_key(key: str) -> str:
    """Normalize known canonical setting keys to lowercase while preserving custom keys."""
    clean = str(key or "").strip()
    lower = clean.lower()
    if lower in SETTING_SCOPE_MAP:
        return lower
    return clean


def resolve_setting_scope(key: str) -> str:
    """Resolve canonical authority scope for a setting key (case-insensitive)."""
    clean = str(key or "").strip()
    if not clean:
        return LOCAL_AUTHORITATIVE
    lower = clean.lower()
    if lower in SETTING_SCOPE_MAP:
        return SETTING_SCOPE_MAP[lower]
    if lower.startswith(("cloud.", "cloud_", "prod.", "prod_", "broker.", "broker_", "formal.", "formal_")):
        return CLOUD_AUTHORITATIVE
    if lower.startswith(("sync.", "sync_", "pref.", "pref_", "watchlist.", "watchlist_")):
        return SYNCABLE
    return LOCAL_AUTHORITATIVE


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AppSetting(Base):
    """Key-value store for persisted application configuration with authority scope."""

    __tablename__ = "app_settings"

    key = Column(String(64), primary_key=True)
    value_json = Column(Text, nullable=False)
    scope = Column(String(32), nullable=False, default=LOCAL_AUTHORITATIVE)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)


@event.listens_for(AppSetting, "before_insert")
@event.listens_for(AppSetting, "before_update")
def _populate_app_setting_scope(_mapper, _connection, target: AppSetting) -> None:
    if getattr(target, "key", None):
        target.scope = resolve_setting_scope(target.key)

