from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text
from database import Base


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class TrendMonitorState(Base):
    """Persisted structural state fingerprint per watched symbol for delta-only alerting."""

    __tablename__ = "trend_monitor_states"

    symbol = Column(String(32), primary_key=True, index=True)
    fingerprint = Column(String(64), nullable=False)
    verdict = Column(String(32), nullable=False, default="NEUTRAL_RANGE")
    daily_stage = Column(String(64), nullable=False, default="")
    latest_signal_key = Column(String(64), nullable=True)
    zhongshu_relation = Column(String(32), nullable=True)
    plan_action = Column(String(32), nullable=True)
    state_json = Column(Text, nullable=False, default="{}")
    updated_at = Column(DateTime, nullable=False, default=_utc_now_naive, onupdate=_utc_now_naive)


class TrendAlertEvent(Base):
    """Persisted delta alert emitted ONLY when a symbol's Chanlun / resonance structure changes."""

    __tablename__ = "trend_alert_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(32), index=True, nullable=False)
    change_type = Column(String(48), nullable=False, index=True)
    severity = Column(String(16), nullable=False, default="MEDIUM")  # HIGH | MEDIUM | INFO
    title = Column(String(256), nullable=False)
    summary = Column(Text, nullable=False)
    prev_state_label = Column(String(128), nullable=True)
    new_state_label = Column(String(128), nullable=False)
    fingerprint = Column(String(64), nullable=False)
    dedupe_key = Column(String(192), nullable=True, unique=True, index=True)
    is_read = Column(Boolean, nullable=False, default=False, index=True)
    webhook_sent = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=_utc_now_naive, index=True)
