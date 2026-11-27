"""Zero-Lookahead Signal Verification Ledger ORM Model."""

from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String
from database import Base


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class SignalLedgerEntry(Base):
    """Persisted record of a triggered alert/trend signal and its post-event forward returns."""

    __tablename__ = "signal_ledger_entries"

    id = Column(Integer, primary_key=True, index=True)
    dedupe_key = Column(String(128), unique=True, index=True, nullable=False)
    source = Column(String(24), nullable=False, index=True)  # PRICE_ALERT | SMA_ALERT | TREND_ALERT
    signal_type = Column(String(40), nullable=False)  # PRICE_ABOVE | SMA_BELOW | NEW_BUY_POINT ...
    direction = Column(String(20), nullable=False, index=True)  # LONG | BEAR_DEFENSE
    symbol = Column(String(32), nullable=False, index=True)
    market = Column(String(24), default="us_equity", nullable=False)
    title = Column(String(180), nullable=False)
    trigger_date = Column(String(16), nullable=False, index=True)  # YYYY-MM-DD
    triggered_at = Column(DateTime, nullable=False)
    entry_price = Column(Float, nullable=False)
    reference_level = Column(Float, nullable=True)

    status = Column(String(16), default="OPEN", nullable=False, index=True)  # OPEN | PARTIAL | COMPLETE
    ret_eod_pct = Column(Float, nullable=True)
    ret_t3_pct = Column(Float, nullable=True)
    ret_t5_pct = Column(Float, nullable=True)
    mae_pct = Column(Float, nullable=True)
    mfe_pct = Column(Float, nullable=True)
    outcome_hit = Column(Boolean, nullable=True)
    p_pred = Column(Float, nullable=True)
    stop_loss_price = Column(Float, nullable=True)
    target_1_price = Column(Float, nullable=True)
    t1_stop_outcome = Column(String(16), nullable=True)  # WIN | LOSS | OPEN
    t1_stop_resolved_date = Column(String(16), nullable=True)  # YYYY-MM-DD
    signal_tier = Column(String(24), default="RESEARCH_CANDIDATE", nullable=False)
    strategy_id = Column(String(64), nullable=True)
    strategy_version_tag = Column(String(128), nullable=True)
    expected_return_pct = Column(Float, nullable=True)
    is_simulation = Column(Boolean, default=False, nullable=False)
    backfilled_at = Column(DateTime, nullable=True)

    created_at = Column(DateTime, default=_utcnow_naive, nullable=False)
