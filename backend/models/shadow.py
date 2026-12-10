"""SQLAlchemy models for Zero-Capital Shadow Trading Sessions & Strategy Mortality Obituaries."""

from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text

from database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class ShadowSession(Base):
    """Forward paper validation session for a deterministic strategy with hard mortality ceiling."""

    __tablename__ = "shadow_sessions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(120), nullable=False)
    symbol = Column(String(32), index=True, nullable=False)
    market = Column(String(24), default="us_equity", nullable=False)
    currency = Column(String(16), default="USD", nullable=False)
    strategy_id = Column(String(64), nullable=False)
    strategy_params_json = Column(Text, default="{}", nullable=False)
    interval = Column(String(16), default="1d", nullable=False)  # 1d | 60m

    # Virtual shadow ledger
    initial_capital = Column(Float, default=100000.0, nullable=False)
    cash = Column(Float, default=100000.0, nullable=False)
    position_qty = Column(Float, default=0.0, nullable=False)
    avg_entry_price = Column(Float, default=0.0, nullable=False)
    peak_since_entry = Column(Float, default=0.0, nullable=False)
    partial_taken = Column(Boolean, default=False, nullable=False)
    breakeven_stop_active = Column(Boolean, default=False, nullable=False)
    stop_loss_pct = Column(Float, default=0.06, nullable=False)
    take_profit_pct = Column(Float, default=0.15, nullable=False)
    trailing_stop_pct = Column(Float, nullable=True)
    partial_tp_pct = Column(Float, nullable=True)
    cooldown_bars = Column(Integer, default=3, nullable=False)
    cooldown_remaining = Column(Integer, default=0, nullable=False)
    closed_bars_only = Column(Boolean, default=True, nullable=False)

    # Mortality Engineering & Graduation criteria
    peak_equity = Column(Float, default=100000.0, nullable=False)
    current_equity = Column(Float, default=100000.0, nullable=False)
    max_drawdown_pct = Column(Float, default=0.0, nullable=False)
    max_allowed_dd_pct = Column(Float, default=12.0, nullable=False)  # Non-negotiable kill ceiling
    min_graduation_trades = Column(Integer, default=10, nullable=False)

    # Lifecycle state: RUNNING | PAUSED | KILLED_BY_MORTALITY | GRADUATED | ARCHIVED
    status = Column(String(32), default="RUNNING", index=True, nullable=False)
    strategy_version_id = Column(Integer, index=True, nullable=True)
    expected_return_pct = Column(Float, nullable=True)
    expected_sharpe = Column(Float, nullable=True)
    expected_win_rate_pct = Column(Float, nullable=True)
    is_archived = Column(Boolean, default=False, nullable=False)
    archived_at = Column(DateTime, nullable=True)
    obituary_json = Column(Text, nullable=True)  # Structured post-mortem written upon mortality death
    last_bar_label = Column(String(48), nullable=True)
    last_signal = Column(Integer, default=0, nullable=False)
    last_note = Column(String(255), nullable=True)
    last_checked_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=_utcnow, nullable=False)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow, nullable=False)


class ShadowTrade(Base):
    """Individual virtual fill recorded by a ShadowSession."""

    __tablename__ = "shadow_trades"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(Integer, index=True, nullable=False)
    symbol = Column(String(32), nullable=False)
    action = Column(String(24), nullable=False)  # BUY | SELL_PARTIAL | SELL_EXIT | SELL_STOP | SELL_MORTALITY
    bar_label = Column(String(48), nullable=False)
    price = Column(Float, nullable=False)
    quantity = Column(Float, nullable=False)
    fee = Column(Float, default=0.0, nullable=False)
    notional = Column(Float, default=0.0, nullable=False)
    pnl = Column(Float, nullable=True)
    pnl_pct = Column(Float, nullable=True)
    equity_after = Column(Float, nullable=False)
    reason = Column(String(255), nullable=True)
    created_at = Column(DateTime, default=_utcnow, nullable=False)
