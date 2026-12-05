"""Persisted, owner-scoped strategy-lab result artifacts."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Integer, String, Text, UniqueConstraint

from database import Base


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class BacktestResultArtifact(Base):
    """Immutable result payload for refresh-safe, server-authoritative task resume."""

    __tablename__ = "backtest_result_artifacts"
    __table_args__ = (
        UniqueConstraint("artifact_uid", name="uq_backtest_result_artifact_uid"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    artifact_uid = Column(String(48), nullable=False, index=True)
    result_kind = Column(String(24), nullable=False, index=True)
    owner_id = Column(String(128), nullable=False, index=True)
    request_sha256 = Column(String(64), nullable=False)
    request_json = Column(Text, nullable=False)
    result_json = Column(Text, nullable=False)
    data_as_of = Column(String(64), nullable=True)
    created_at = Column(DateTime, default=_utcnow_naive, nullable=False, index=True)
