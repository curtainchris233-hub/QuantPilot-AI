from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, DateTime, Text
from database import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AlertLedger(Base):
    """Idempotent alert dispatch ledger preventing duplicate notifications per market day."""

    __tablename__ = "alert_ledger"

    id = Column(Integer, primary_key=True, autoincrement=True)
    dedupe_key = Column(String(128), unique=True, index=True, nullable=False)
    market_date = Column(String(32), index=True, nullable=False)
    symbol = Column(String(32), index=True, nullable=False)
    alert_type = Column(String(64), nullable=False)
    channel = Column(String(32), nullable=False)
    status = Column(String(32), default="PENDING", nullable=False)  # PENDING | PROVIDER_ACCEPTED | DELIVERED | FAILED | legacy SENT
    title = Column(String(256), nullable=True)
    payload_summary = Column(Text, nullable=True)
    error_message = Column(String(256), nullable=True)
    sent_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, nullable=True)
