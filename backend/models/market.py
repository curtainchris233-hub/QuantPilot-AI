from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, UniqueConstraint
from database import Base


def _utc_now_naive() -> datetime:
    """Return naive UTC datetime matching existing SQLite/PostgreSQL DateTime columns."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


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
    amount = Column(Float, nullable=True)
    turnover_rate = Column(Float, nullable=True)
    market_cap = Column(Float, nullable=True)
    pe_ratio = Column(Float, nullable=True)
    pb_ratio = Column(Float, nullable=True)
    dividend_yield = Column(Float, nullable=True)
    quality_status = Column(String(32), default="REALTIME")  # REALTIME, DELAYED, EOD, STALE, UNAVAILABLE
    source = Column(String(64), default="yfinance")
    updated_at = Column(DateTime, default=_utc_now_naive, onupdate=_utc_now_naive)


class HistoricalBar(Base):
    __tablename__ = "historical_bars"
    __table_args__ = (
        UniqueConstraint("symbol", "interval", "date", name="uq_historical_bars_symbol_interval_date"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(32), index=True, nullable=False)        # canonical symbol
    interval = Column(String(16), index=True, nullable=False, default="1d")  # 1d | 4h | 1h | 1wk | 1mo
    date = Column(String(32), index=True, nullable=False)          # YYYY-MM-DD (daily) or ISO bar_start (intraday)
    bar_end = Column(String(32), nullable=True)                    # ISO bar close timestamp
    is_closed = Column(Boolean, nullable=False, default=True)      # only closed bars drive signals/backtests
    open = Column(Float, nullable=False)
    high = Column(Float, nullable=False)
    low = Column(Float, nullable=False)
    close = Column(Float, nullable=False)
    adj_close = Column(Float, nullable=True)
    volume = Column(Float, nullable=False)
    amount = Column(Float, nullable=True)
    turnover_rate = Column(Float, nullable=True)
    source = Column(String(64), default="yfinance")
    adjustment_mode = Column(String(32), nullable=True, default="adjusted")  # adjusted | qfq | unadjusted
    market_tz = Column(String(64), nullable=True)
    currency = Column(String(16), nullable=True)
    updated_at = Column(DateTime, default=_utc_now_naive, onupdate=_utc_now_naive)


class FundamentalSnapshotRecord(Base):
    __tablename__ = "fundamentals_snapshots"

    symbol = Column(String(32), primary_key=True, index=True)      # canonical symbol PK
    canonical_symbol = Column(String(32), index=True, nullable=False)
    name = Column(String(128), nullable=True)
    market = Column(String(32), nullable=True)                     # us_equity | hk_equity | a_share
    market_timezone = Column(String(64), nullable=True)
    currency = Column(String(16), nullable=True)

    # 22 nullable real financial fields (strictly None when unavailable; never sentinel 0.0)
    sector = Column(String(128), nullable=True)
    industry = Column(String(128), nullable=True)
    market_cap = Column(Float, nullable=True)
    pe_ttm = Column(Float, nullable=True)
    forward_pe = Column(Float, nullable=True)
    pb = Column(Float, nullable=True)
    ps_ttm = Column(Float, nullable=True)
    ev_ebitda = Column(Float, nullable=True)
    peg_ratio = Column(Float, nullable=True)
    roe = Column(Float, nullable=True)
    gross_margin = Column(Float, nullable=True)
    operating_margin = Column(Float, nullable=True)
    revenue_growth_yoy = Column(Float, nullable=True)
    earnings_growth_yoy = Column(Float, nullable=True)
    debt_to_equity = Column(Float, nullable=True)
    current_ratio = Column(Float, nullable=True)
    free_cash_flow = Column(Float, nullable=True)
    total_revenue = Column(Float, nullable=True)
    fcf_to_revenue = Column(Float, nullable=True)
    dividend_yield = Column(Float, nullable=True)
    beta = Column(Float, nullable=True)
    next_earnings_days = Column(Integer, nullable=True)

    # Extended audited financial statements & ROIC (V2.0 Phase 1 — nullable, never sentinel 0.0)
    net_income = Column(Float, nullable=True)
    operating_cash_flow = Column(Float, nullable=True)
    total_assets = Column(Float, nullable=True)
    total_liabilities = Column(Float, nullable=True)
    shareholders_equity = Column(Float, nullable=True)
    roic = Column(Float, nullable=True)

    # Provenance & Point-in-Time (PIT) disclosure metadata (B02 / A12)
    source = Column(String(64), nullable=False, default="yfinance")
    quality_status = Column(String(32), nullable=False, default="DELAYED")  # UPPERCASE QualityStatus
    disclosed_at_utc = Column(DateTime, nullable=True)
    available_at_utc = Column(DateTime, nullable=True)
    sec_report_period = Column(String(10), nullable=True)  # SEC period end, never the filing date
    fetched_at = Column(DateTime, nullable=False, default=_utc_now_naive)
    updated_at = Column(DateTime, nullable=False, default=_utc_now_naive, onupdate=_utc_now_naive)



class DataSourceHealth(Base):
    __tablename__ = "data_source_health"

    source_name = Column(String(64), primary_key=True)
    status = Column(String(32), default="HEALTHY")  # HEALTHY, DEGRADED, DOWN
    latency_ms = Column(Float, default=0.0)
    success_rate = Column(Float, default=100.0)
    error_count = Column(Integer, default=0)
    last_sync_at = Column(DateTime, default=_utc_now_naive)
    details = Column(String(256), nullable=True)

