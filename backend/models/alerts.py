"""Personalized Price & SMA-Crossing Alert ORM Model."""

from datetime import datetime
from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String
from database import Base


class PriceAlert(Base):
    """Persisted user-defined price threshold or moving-average crossing alert."""

    __tablename__ = "price_alerts"

    id = Column(Integer, primary_key=True, index=True)
    symbol = Column(String(32), index=True, nullable=False)
    market = Column(String(24), default="us_equity", nullable=False)
    target_type = Column(String(16), default="PRICE", nullable=False)  # PRICE | SMA
    condition = Column(String(16), default="ABOVE", nullable=False)  # ABOVE | BELOW
    target_price = Column(Float, nullable=True)
    sma_period = Column(Integer, nullable=True)  # 20 | 50 | 100 | 200
    last_side = Column(String(16), nullable=True)  # ABOVE | BELOW (baseline for crossing detection)
    active = Column(Boolean, default=True, nullable=False, index=True)
    triggered = Column(Boolean, default=False, nullable=False, index=True)
    triggered_at = Column(DateTime, nullable=True)
    triggered_price = Column(Float, nullable=True)
    triggered_reference = Column(Float, nullable=True)
    note = Column(String(200), nullable=True)
    notify_webhook = Column(Boolean, default=True, nullable=False)
    expires_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
