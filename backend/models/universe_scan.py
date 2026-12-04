"""Durable, item-level audit ledger for full personal-universe scans."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)

from database import Base


def _utc_naive_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class UniverseScanRun(Base):
    __tablename__ = "universe_scan_runs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(String(64), unique=True, index=True, nullable=False)
    idempotency_key = Column(String(160), unique=True, index=True, nullable=True)
    scope_type = Column(String(32), index=True, nullable=False)
    scope_key = Column(String(160), nullable=False)
    status = Column(String(24), index=True, default="QUEUED", nullable=False)
    stage = Column(String(48), default="QUEUED", nullable=False)
    total_count = Column(Integer, default=0, nullable=False)
    processed_count = Column(Integer, default=0, nullable=False)
    success_count = Column(Integer, default=0, nullable=False)
    partial_count = Column(Integer, default=0, nullable=False)
    failed_count = Column(Integer, default=0, nullable=False)
    unsupported_count = Column(Integer, default=0, nullable=False)
    permission_missing_count = Column(Integer, default=0, nullable=False)
    unresolved_count = Column(Integer, default=0, nullable=False)
    pending_count = Column(Integer, default=0, nullable=False)
    explicit_limit = Column(Integer, nullable=True)
    truncated = Column(Boolean, default=False, nullable=False)
    batch_size = Column(Integer, default=40, nullable=False)
    max_workers = Column(Integer, default=4, nullable=False)
    source_digest = Column(String(64), nullable=True)
    definition_json = Column(Text, nullable=True)
    summary_json = Column(Text, nullable=True)
    last_error = Column(String(500), nullable=True)
    created_at = Column(DateTime, default=_utc_naive_now, index=True, nullable=False)
    started_at = Column(DateTime, nullable=True)
    heartbeat_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    cancel_requested_at = Column(DateTime, nullable=True)


class UniverseScanItem(Base):
    __tablename__ = "universe_scan_items"
    __table_args__ = (
        UniqueConstraint("run_id", "position", name="uq_universe_scan_run_position"),
        Index("ix_universe_scan_run_status", "run_id", "status"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(String(64), index=True, nullable=False)
    position = Column(Integer, nullable=False)
    source_symbol = Column(String(64), nullable=False)
    canonical_symbol = Column(String(64), nullable=True)
    display_name = Column(String(255), nullable=True)
    source_market = Column(String(24), nullable=True)
    market = Column(String(32), nullable=True)
    venue = Column(String(32), nullable=True)
    instrument_type = Column(String(32), nullable=True)
    currency = Column(String(16), nullable=True)
    timezone = Column(String(64), nullable=True)
    group_name = Column(String(160), nullable=True)
    pinned = Column(Boolean, default=False, nullable=False)
    status = Column(String(32), index=True, default="PENDING", nullable=False)
    attempts = Column(Integer, default=0, nullable=False)
    identity_status = Column(String(32), nullable=True)
    identity_reason = Column(String(255), nullable=True)
    quote_status = Column(String(32), nullable=True)
    quote_source = Column(String(64), nullable=True)
    quote_time = Column(String(64), nullable=True)
    quote_quality = Column(String(32), nullable=True)
    history_status = Column(String(32), nullable=True)
    history_source = Column(String(64), nullable=True)
    history_bar_count = Column(Integer, nullable=True)
    history_expected_bars = Column(Integer, nullable=True)
    history_sufficient = Column(Boolean, nullable=True)
    simulation_eligible = Column(Boolean, nullable=True)
    latency_ms = Column(Float, nullable=True)
    error_code = Column(String(64), nullable=True)
    error_detail = Column(String(500), nullable=True)
    detail_json = Column(Text, nullable=True)
    updated_at = Column(DateTime, default=_utc_naive_now, onupdate=_utc_naive_now, nullable=False)
