from datetime import datetime, timezone
from sqlalchemy import Column, DateTime, String, Text
from database import Base


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class AppSetting(Base):
    """Key-value store for persisted application configuration."""

    __tablename__ = "app_settings"

    key = Column(String(64), primary_key=True)
    value_json = Column(Text, nullable=False)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)
