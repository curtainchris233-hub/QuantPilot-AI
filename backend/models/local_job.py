"""SQLAlchemy ORM model for asynchronous local research jobs (D05 / F12 / F04)."""

from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import Column, DateTime, Integer, String, Text
from database import Base


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class LocalResearchJob(Base):
    """Durable state machine record for asynchronous local research jobs (/api/jobs)."""

    __tablename__ = "local_research_jobs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    job_id = Column(String(64), unique=True, index=True, nullable=False)
    job_type = Column(String(32), index=True, nullable=False)
    status = Column(String(24), index=True, nullable=False, default="QUEUED")
    stage = Column(String(64), nullable=False, default="QUEUED")
    progress_done = Column(Integer, nullable=False, default=0)
    progress_total = Column(Integer, nullable=False, default=1)
    validation_verdict = Column(String(64), nullable=True)
    idempotency_key = Column(String(128), unique=True, index=True, nullable=True)
    payload_json = Column(Text, nullable=False)
    frozen_input_sha256 = Column(String(64), index=True, nullable=False)
    result_json = Column(Text, nullable=True)
    result_sha256 = Column(String(64), nullable=True)
    error_code = Column(String(64), nullable=True)
    error_message = Column(String(500), nullable=True)
    worker_run_id = Column(String(64), index=True, nullable=True)
    created_at_utc = Column(String(40), nullable=False)
    started_at_utc = Column(String(40), nullable=True)
    finished_at_utc = Column(String(40), nullable=True)
    cancelled_at_utc = Column(String(40), nullable=True)
    updated_at = Column(
        DateTime,
        nullable=False,
        default=_utc_now_naive,
        onupdate=_utc_now_naive,
    )
