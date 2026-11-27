from sqlalchemy import Column, Integer, String, Float, DateTime, Text
from datetime import datetime
from database import Base

class TradeSignal(Base):
    __tablename__ = "trade_signals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(32), index=True, nullable=False)
    signal_level = Column(String(16), nullable=False)  # L1, L2, L3
    signal_type = Column(String(32), nullable=False)   # BUY_OPPORTUNITY, RISK_EXIT, WATCHLIST_ALERT
    title = Column(String(128), nullable=False)
    rationale = Column(Text, nullable=False)
    
    # Score snapshot
    investment_score = Column(Float, nullable=True)
    timing_score = Column(Float, nullable=True)
    risk_score = Column(Float, nullable=True)
    
    status = Column(String(32), default="ACTIVE")  # ACTIVE, CONFIRMED, DISMISSED, EXECUTED
    created_at = Column(DateTime, default=datetime.utcnow)

class TradePlan(Base):
    __tablename__ = "trade_plans"

    id = Column(Integer, primary_key=True, autoincrement=True)
    signal_id = Column(Integer, nullable=True)
    symbol = Column(String(32), index=True, nullable=False)
    side = Column(String(16), default="BUY")  # BUY, SELL
    horizon = Column(String(32), default="SWING")  # SHORT_TERM, SWING, LONG_TERM
    
    entry_price = Column(Float, nullable=False)
    stop_loss = Column(Float, nullable=False)
    target_1 = Column(Float, nullable=False)
    target_2 = Column(Float, nullable=True)
    
    risk_reward_ratio = Column(Float, nullable=False)  # Must be >= 2.0
    risk_budget_pct = Column(Float, default=1.5)       # e.g. 1.5% of total portfolio
    max_position_size = Column(Float, nullable=True)   # Cash allocation cap
    suggested_shares = Column(Integer, default=0)
    
    thesis = Column(Text, nullable=False)
    invalidation_condition = Column(Text, nullable=False)
    expiry_date = Column(String(32), nullable=True)
    status = Column(String(32), default="PENDING")  # PENDING, EXECUTED, CANCELLED, EXPIRED
    created_at = Column(DateTime, default=datetime.utcnow)

class DailyBrief(Base):
    __tablename__ = "daily_briefs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    date_str = Column(String(32), unique=True, index=True, nullable=False)  # YYYY-MM-DD
    market_overview_json = Column(Text, nullable=True)
    l1_count = Column(Integer, default=0)
    l2_count = Column(Integer, default=0)
    l3_count = Column(Integer, default=0)
    full_markdown = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)


class WeeklyDigest(Base):
    __tablename__ = "weekly_digests"

    id = Column(Integer, primary_key=True, autoincrement=True)
    period_key = Column(String(24), unique=True, index=True, nullable=False)  # e.g. 2026-W48
    week_start = Column(String(16), nullable=False)  # YYYY-MM-DD (Monday)
    week_end = Column(String(16), nullable=False)    # YYYY-MM-DD (Sunday)
    summary_json = Column(Text, nullable=False)
    full_markdown = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
