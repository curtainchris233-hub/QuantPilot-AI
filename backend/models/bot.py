"""SQLAlchemy models for autonomous trading bots and per-run execution audit logs."""

from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text

from database import Base


def _utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class TradingBot(Base):
    """Autonomous signal-to-order trading bot bound to a broker account and risk/veto rules."""

    __tablename__ = "trading_bots"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(120), nullable=False)
    account_id = Column(Integer, index=True, nullable=False)
    strategy_id = Column(String(64), default="chanlun_structure", nullable=False)
    strategy_version_id = Column(Integer, index=True, nullable=True)
    approval_id = Column(Integer, index=True, nullable=True)
    strategy_params_json = Column(Text, default="{}", nullable=False)
    symbols_json = Column(Text, default='["BTC-USDT"]', nullable=False)
    interval = Column(String(16), default="1d", nullable=False)  # 1d | 60m

    # Sizing & execution guards
    risk_per_trade_pct = Column(Float, default=1.0, nullable=False)  # 0.1%..5.0%
    stop_loss_pct = Column(Float, default=0.06, nullable=False)
    take_profit_pct = Column(Float, default=0.15, nullable=False)
    cooldown_bars = Column(Integer, default=2, nullable=False)
    closed_bars_only = Column(Boolean, default=True, nullable=False)

    # AI Black-Swan & Devil's Advocate Veto + deterministic Trade Laws configuration
    enable_ai_veto = Column(Boolean, default=True, nullable=False)
    enforce_trade_laws = Column(Boolean, default=False, nullable=False)
    veto_fail_safe_mode = Column(String(32), default="DETERMINISTIC_ONLY", nullable=False)
    # DETERMINISTIC_ONLY | FORCE_SEMI_AUTO

    # Lifecycle state
    status = Column(String(24), default="PAUSED", index=True, nullable=False)
    # PAUSED | RUNNING | HALTED_BY_RISK | ARCHIVED
    halt_reason = Column(String(320), nullable=True)
    is_archived = Column(Boolean, default=False, nullable=False)
    archived_at = Column(DateTime, nullable=True)

    # Runtime counters & audit summary
    total_runs = Column(Integer, default=0, nullable=False)
    total_signals = Column(Integer, default=0, nullable=False)
    total_orders = Column(Integer, default=0, nullable=False)
    total_veto_blocks = Column(Integer, default=0, nullable=False)
    last_run_at = Column(DateTime, nullable=True)
    last_run_summary = Column(String(400), nullable=True)

    created_at = Column(DateTime, default=_utcnow, nullable=False)
    updated_at = Column(DateTime, default=_utcnow, onupdate=_utcnow, nullable=False)


class BotRunLog(Base):
    """Per-cycle execution and dry-run audit log for a TradingBot."""

    __tablename__ = "bot_run_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    bot_id = Column(Integer, index=True, nullable=False)
    dry_run = Column(Boolean, default=False, nullable=False)
    status = Column(String(24), default="COMPLETED", nullable=False)  # COMPLETED | HALTED | SKIPPED | ERROR
    symbols_scanned = Column(Integer, default=0, nullable=False)
    signals_detected = Column(Integer, default=0, nullable=False)
    veto_blocked = Column(Integer, default=0, nullable=False)
    orders_submitted = Column(Integer, default=0, nullable=False)
    summary = Column(String(400), nullable=True)
    details_json = Column(Text, default="[]", nullable=False)
    created_at = Column(DateTime, default=_utcnow, index=True, nullable=False)
