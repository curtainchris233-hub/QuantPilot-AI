"""SQLite/PostgreSQL manifest index for partitioned float64 Parquet market snapshots (D03 / E03 / EC13)."""

from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Index, Integer, String, Text
from database import Base


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ParquetSnapshotManifest(Base):
    """Tracks committed partitioned Parquet snapshots and immutable dataset_version revisions."""

    __tablename__ = "parquet_snapshot_manifests"
    __table_args__ = (
        Index(
            "ix_manifest_lookup",
            "instrument_id",
            "interval",
            "source_id",
            "adjustment",
            "is_latest",
        ),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    snapshot_id = Column(String(128), unique=True, index=True, nullable=False)
    dataset_version = Column(String(64), index=True, nullable=False)
    instrument_id = Column(String(96), index=True, nullable=False)
    market = Column(String(24), index=True, nullable=False)
    symbol = Column(String(32), index=True, nullable=False)
    venue = Column(String(32), nullable=False)
    asset_type = Column(String(32), nullable=False)
    interval = Column(String(16), index=True, nullable=False)
    source_id = Column(String(64), index=True, nullable=False)
    adjustment = Column(String(32), index=True, nullable=False)
    quote_currency = Column(String(16), nullable=False)
    exchange_timezone = Column(String(64), nullable=False)
    snapshot_sha256 = Column(String(64), index=True, nullable=False)
    row_count = Column(Integer, nullable=False, default=0)
    bar_start_utc = Column(String(40), nullable=False)
    bar_end_utc = Column(String(40), nullable=False)
    available_at_utc = Column(String(40), nullable=False)
    fetched_at_utc = Column(String(40), nullable=False)
    quality = Column(String(32), nullable=False, default="EOD")
    allow_formal_signals = Column(Boolean, nullable=False, default=True)
    is_latest = Column(Boolean, index=True, nullable=False, default=True)
    partition_files_json = Column(Text, nullable=False)
    immutable_snapshot_relpath = Column(String(512), nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utc_now_naive)
    last_accessed_at = Column(
        DateTime,
        nullable=False,
        default=_utc_now_naive,
        onupdate=_utc_now_naive,
    )
