"""Unified real-time monitoring, signal lifecycle, notification outbox & job-run tables (v4.0)."""

from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import UniqueConstraint, Column, DateTime, Float, Integer, String, Text

from database import Base


def _utc_naive_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class SignalEvent(Base):
    """Unified L1/L2/L3 trading opportunity & risk signal lifecycle table.

    Supports episode-based deduplication so:
    - Identical active events are never re-sent;
    - New opportunities, invalidations, risk escalations, and post-recovery re-triggers
      open a fresh episode and are never suppressed.
    """

    __tablename__ = "signal_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_key = Column(String(160), unique=True, index=True, nullable=False)
    series_key = Column(String(128), index=True, nullable=False)  # <SYMBOL>:<STRATEGY>:<DIRECTION>
    episode_id = Column(Integer, default=1, nullable=False)

    symbol = Column(String(32), index=True, nullable=False)
    market = Column(String(16), index=True, nullable=False)  # CN | HK | US | CRYPTO
    category = Column(String(32), index=True, nullable=False)  # STRATEGY_SIGNAL | TREND_STRUCTURE | PRICE_ALERT | VOLUME_VOLATILITY | HOLDING_RISK | NEWS_CATALYST | RISK_SYSTEM
    signal_tier = Column(String(24), index=True, default="RESEARCH_CANDIDATE", nullable=False)  # FORMAL | RESEARCH_CANDIDATE | PROTECTIVE_RISK
    strategy_id = Column(String(64), index=True, nullable=True)
    strategy_version_tag = Column(String(128), nullable=True)
    strategy_name = Column(String(64), nullable=False)
    direction = Column(String(16), nullable=False)  # LONG | SHORT | EXIT | RISK
    level = Column(String(8), index=True, nullable=False)  # L1 | L2 | L3
    state = Column(String(24), index=True, default="CONFIRMED", nullable=False)  # DETECTED | CONFIRMED | NOTIFIED | ESCALATED | INVALIDATED | EXPIRED | RESOLVED

    title = Column(String(200), nullable=False)
    trigger_price = Column(Float, nullable=True)
    currency = Column(String(12), default="USD", nullable=False)
    trigger_basis = Column(Text, nullable=False)

    entry_low = Column(Float, nullable=True)
    entry_high = Column(Float, nullable=True)
    stop_loss = Column(Float, nullable=True)
    target_1 = Column(Float, nullable=True)
    target_2 = Column(Float, nullable=True)
    risk_reward_ratio = Column(Float, nullable=True)
    risk_budget_pct = Column(Float, nullable=True)
    invalidation_condition = Column(Text, nullable=True)
    valid_until = Column(String(40), nullable=True)

    data_source = Column(String(64), nullable=True)
    data_quality = Column(String(24), nullable=True)  # REALTIME | DELAYED | EOD | STALE | UNAVAILABLE
    data_delay_seconds = Column(Float, nullable=True)
    historical_stats_json = Column(Text, nullable=True)
    risk_note = Column(Text, nullable=True)
    detail_url = Column(String(255), nullable=True)
    payload_json = Column(Text, nullable=True)

    # End-to-end latency instrumentation (target: confirm -> handoff <= 60s)
    market_event_ts = Column(DateTime, nullable=True)
    confirmed_ts = Column(DateTime, default=_utc_naive_now, nullable=False)
    handed_to_notifier_ts = Column(DateTime, nullable=True)
    notified_ts = Column(DateTime, nullable=True)
    confirm_to_handoff_ms = Column(Float, nullable=True)
    confirm_to_sent_ms = Column(Float, nullable=True)
    event_to_sent_ms = Column(Float, nullable=True)

    invalidated_at = Column(DateTime, nullable=True)
    invalidation_reason = Column(Text, nullable=True)
    created_at = Column(DateTime, default=_utc_naive_now, nullable=False)
    updated_at = Column(DateTime, default=_utc_naive_now, onupdate=_utc_naive_now, nullable=False)


class ProviderWebhookEvent(Base):
    """Deduplication ledger for signed provider callbacks (Q05: replay protection).

    A controller/provider must be able to retry a webhook safely. The unique
    (provider, event_id) constraint is the replay guard: a repeated delivery is
    acknowledged but never re-applied.
    """

    __tablename__ = "provider_webhook_events"
    __table_args__ = (
        UniqueConstraint("provider", "event_id", name="uq_provider_webhook_events_provider_event"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    provider = Column(String(32), nullable=False, index=True)
    event_id = Column(String(128), nullable=False, index=True)
    event_type = Column(String(64), nullable=True)
    payload_sha256 = Column(String(64), nullable=True)
    received_at = Column(DateTime, default=_utc_naive_now, nullable=False)


class NotificationDelivery(Base):
    """Unified outbox & audit ledger for ALL outbound notifications across all channels.

    Covers L1/L2 signals, invalidations, price/SMA alerts, trend deltas, holding risks,
    kill-switch, pending-confirm orders, and background job failure alerts.
    """

    __tablename__ = "notification_deliveries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    event_id = Column(Integer, index=True, nullable=True)
    event_category = Column(String(32), index=True, nullable=False)
    level = Column(String(16), index=True, nullable=False)  # L1 | L2 | L3 | SYSTEM
    symbol = Column(String(32), index=True, nullable=False)
    title = Column(String(255), nullable=False)
    dedupe_key = Column(String(160), unique=True, index=True, nullable=True)

    channel = Column(String(24), index=True, nullable=False)  # email | pushplus | telegram | bark | discord | webhook
    provider = Column(String(24), nullable=True)  # resend | smtp | pushplus | telegram | bark | discord | feishu | dingtalk | generic_json
    target_masked = Column(String(255), nullable=True)
    status = Column(String(24), index=True, default="PENDING", nullable=False)  # PENDING | SENT | FAILED | NOT_CONFIGURED
    attempts = Column(Integer, default=0, nullable=False)
    provider_message_id = Column(String(128), nullable=True)
    error_detail = Column(String(500), nullable=True)

    confirmed_ts = Column(DateTime, nullable=True)
    handed_ts = Column(DateTime, default=_utc_naive_now, nullable=False)
    sent_at = Column(DateTime, nullable=True)
    latency_ms = Column(Float, nullable=True)
    confirm_to_handoff_ms = Column(Float, nullable=True)
    confirm_to_sent_ms = Column(Float, nullable=True)
    created_at = Column(DateTime, default=_utc_naive_now, nullable=False)
    updated_at = Column(DateTime, default=_utc_naive_now, onupdate=_utc_naive_now, nullable=False)


class BackgroundJobRun(Base):
    """Heartbeat, atomic lease & durable reliability ledger for independent background jobs (v4.5 E06)."""

    __tablename__ = "background_job_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_name = Column(String(48), index=True, nullable=False)  # monitor_cycle | daily_report | market_sync | weekly_digest | train_ml
    business_key = Column(String(128), index=True, nullable=True)  # e.g. daily_report:2026-11-28 or monitor_cycle:<slot>
    status = Column(String(24), index=True, default="RUNNING", nullable=False)  # RUNNING | OK | DEGRADED | FAILED
    stage = Column(String(32), default="RUNNING", nullable=True)  # CLAIMED | RUNNING | COMPLETED | DEGRADED | FAILED | RECOVERED_STALE | FORCE_TAKEN_OVER
    input_version = Column(String(64), nullable=True)
    attempts = Column(Integer, default=1, nullable=True)
    lease_owner = Column(String(128), index=True, nullable=True)
    heartbeat_at = Column(DateTime, nullable=True)
    lease_expires_at = Column(DateTime, index=True, nullable=True)
    next_run_at = Column(DateTime, nullable=True)
    trace_id = Column(String(64), nullable=True)
    started_at = Column(DateTime, default=_utc_naive_now, nullable=False)
    finished_at = Column(DateTime, nullable=True)
    duration_ms = Column(Float, nullable=True)
    scanned_count = Column(Integer, default=0, nullable=False)
    events_created = Column(Integer, default=0, nullable=False)
    notifications_sent = Column(Integer, default=0, nullable=False)
    errors_count = Column(Integer, default=0, nullable=False)
    summary_json = Column(Text, nullable=True)
    error_detail = Column(String(500), nullable=True)
