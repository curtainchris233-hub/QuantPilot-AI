"""SQLAlchemy ORM models for versioned local-cloud sync protocol & cloud experiment re-verification (S01-S03 / F17)."""

from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Integer, String, Text, UniqueConstraint
from database import Base


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class SyncObjectState(Base):
    """Latest committed version of a syncable user-research object (watchlist, research_draft, preferences, etc.)."""

    __tablename__ = "sync_object_states"
    __table_args__ = (
        UniqueConstraint("object_type", "object_id", name="uq_sync_object_type_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    object_type = Column(String(64), index=True, nullable=False)
    object_id = Column(String(128), index=True, nullable=False)
    version = Column(Integer, nullable=False, default=1)
    payload_json = Column(Text, nullable=False)
    payload_sha256 = Column(String(64), nullable=False)
    last_operation_id = Column(String(128), nullable=False)
    updated_at_utc = Column(String(40), nullable=False)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=_utc_now_naive,
        onupdate=_utc_now_naive,
    )


class SyncChangeLog(Base):
    """Append-only monotonic cursor delta log for incremental /api/sync/pull pagination."""

    __tablename__ = "sync_change_log"

    seq = Column(Integer, primary_key=True, autoincrement=True)
    operation_id = Column(String(128), index=True, nullable=False)
    object_type = Column(String(64), index=True, nullable=False)
    object_id = Column(String(128), index=True, nullable=False)
    version = Column(Integer, nullable=False)
    payload_json = Column(Text, nullable=False)
    payload_sha256 = Column(String(64), nullable=False)
    created_at_utc = Column(String(40), nullable=False)


class SyncOperationLog(Base):
    """Idempotency ledger keyed by client operation_id for /api/sync/push replay safety."""

    __tablename__ = "sync_operation_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    operation_id = Column(String(128), unique=True, index=True, nullable=False)
    object_type = Column(String(64), nullable=False)
    object_id = Column(String(128), nullable=False)
    base_version = Column(Integer, nullable=False)
    resulting_version = Column(Integer, nullable=False)
    cursor_seq = Column(Integer, nullable=False)
    payload_sha256 = Column(String(64), nullable=False)
    response_json = Column(Text, nullable=False)
    created_at_utc = Column(String(40), nullable=False)


class ExperimentSyncSubmission(Base):
    """Append-only audit record of local ExperimentManifest submissions & independent cloud re-verifications."""

    __tablename__ = "sync_experiment_submissions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    submission_id = Column(String(64), unique=True, index=True, nullable=False)
    experiment_id = Column(String(128), index=True, nullable=False)
    strategy_version_id = Column(String(128), nullable=False)
    instrument_id = Column(String(128), nullable=False)
    timeframe = Column(String(24), nullable=False)
    snapshot_id = Column(String(128), nullable=False)
    manifest_sha256 = Column(String(64), index=True, nullable=False)
    client_result_sha256 = Column(String(64), nullable=False)
    cloud_result_sha256 = Column(String(64), nullable=True)
    verification_status = Column(String(32), index=True, nullable=False)
    approved_live = Column(Boolean, nullable=False, default=False)
    manifest_json = Column(Text, nullable=False)
    strategy_spec_json = Column(Text, nullable=False)
    client_claimed_metrics_json = Column(Text, nullable=True)
    parity_report_json = Column(Text, nullable=False)
    created_at_utc = Column(String(40), nullable=False)
