from sqlalchemy import Column, Integer, String, Float, DateTime, Text, Boolean, Date
from datetime import datetime
from database import Base

class StockQuote(Base):
    __tablename__ = "stock_quotes"

    symbol = Column(String(32), primary_key=True, index=True)
    name = Column(String(128), nullable=True)
    exchange = Column(String(32), default="US")
    currency = Column(String(16), default="USD")
    price = Column(Float, nullable=False)
    change = Column(Float, default=0.0)
    change_percent = Column(Float, default=0.0)
    open = Column(Float, nullable=True)
    high = Column(Float, nullable=True)
    low = Column(Float, nullable=True)
    previous_close = Column(Float, nullable=True)
    volume = Column(Float, default=0.0)
    market_cap = Column(Float, nullable=True)
    pe_ratio = Column(Float, nullable=True)
    pb_ratio = Column(Float, nullable=True)
    dividend_yield = Column(Float, nullable=True)
    quality_status = Column(String(32), default="REALTIME")  # REALTIME, DELAYED, EOD, STALE
    source = Column(String(64), default="yfinance")
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

class HistoricalBar(Base):
    __tablename__ = "historical_bars"

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(32), index=True, nullable=False)
    date = Column(String(32), index=True, nullable=False)  # YYYY-MM-DD
    open = Column(Float, nullable=False)
    high = Column(Float, nullable=False)
    low = Column(Float, nullable=False)
    close = Column(Float, nullable=False)
    adj_close = Column(Float, nullable=True)
    volume = Column(Float, nullable=False)
    source = Column(String(64), default="yfinance")

class DataSourceHealth(Base):
    __tablename__ = "data_source_health"

    source_name = Column(String(64), primary_key=True)
    status = Column(String(32), default="HEALTHY")  # HEALTHY, DEGRADED, DOWN
    latency_ms = Column(Float, default=0.0)
    success_rate = Column(Float, default=100.0)
    error_count = Column(Integer, default=0)
    last_sync_at = Column(DateTime, default=datetime.utcnow)
    details = Column(String(256), nullable=True)
