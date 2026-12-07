"""Additive cloud ServiceConnection & ProviderUsageCounter tables (Phase C — C02 / C06).

Ciphertext is stored separately from non-secret config/status columns and is NEVER
returned to browsers, logs, public snapshots, or exported configuration bundles.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Integer, String, Text, UniqueConstraint

from database import Base


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ServiceConnection(Base):
    __tablename__ = "service_connections"
    __table_args__ = (
        UniqueConstraint("owner_scope", "provider", name="uq_service_connections_owner_provider"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    owner_scope = Column(String(64), nullable=False, default="cloud_owner", index=True)
    provider = Column(String(48), nullable=False, index=True)  # twelvedata|finnhub|crypto_public|llm|resend|tradingview
    status = Column(String(32), nullable=False, default="UNCONFIGURED")  # UNCONFIGURED|CONFIGURED|VERIFIED|INVALID_KEY|RATE_LIMITED|ERROR
    ciphertext = Column(Text, nullable=True)  # AES-256-GCM encrypted JSON secret payload (never echoed)
    masked_hint = Column(String(64), nullable=True)  # e.g. "****9a3f" or "已配置"
    config_json = Column(Text, nullable=False, default="{}")  # Non-secret options (model, from_email, base_url)
    last_verified_at = Column(DateTime, nullable=True)
    last_used_at = Column(DateTime, nullable=True)
    last_error = Column(String(256), nullable=True)
    updated_at = Column(DateTime, nullable=False, default=_utc_now_naive, onupdate=_utc_now_naive)


class ProviderUsageCounter(Base):
    __tablename__ = "provider_usage_counters"
    __table_args__ = (
        UniqueConstraint("provider", "window_key", name="uq_provider_usage_provider_window"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    provider = Column(String(48), nullable=False, index=True)
    window_key = Column(String(32), nullable=False, index=True)  # YYYY-MM-DD or YYYY-MM
    used_count = Column(Integer, nullable=False, default=0)
    quota_limit = Column(Integer, nullable=False, default=800)
    warn_level = Column(String(24), nullable=False, default="NORMAL")  # NORMAL|WARN_70|THROTTLE_85|CRITICAL_95|STOP_100
    updated_at = Column(DateTime, nullable=False, default=_utc_now_naive, onupdate=_utc_now_naive)
