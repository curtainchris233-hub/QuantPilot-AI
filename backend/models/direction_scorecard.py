"""SQLAlchemy ORM model for Frozen 12-Bar Direction Scorecard Ledger (Q02 / F16 / A24)."""

from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text
from database import Base


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class DirectionScorecardEntry(Base):
    """Append-only frozen directional judgment and 12-complete-bar post-publish evaluation ledger.

    Frozen fields (symbol, market, timeframe, direction, anchor_price, stop_price, target_price,
    rule_version, snapshot_sha256, published_at_utc, replay_cutoff_utc, eval_horizon_bars) are
    immutable once persisted. Evaluation only populates outcome columns after 12 completed bars.
    """

    __tablename__ = "direction_scorecard_entries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    judgment_id = Column(String(64), unique=True, index=True, nullable=False)
    symbol = Column(String(32), index=True, nullable=False)
    market = Column(String(24), index=True, nullable=False)
    timeframe = Column(String(16), index=True, nullable=False)
    direction = Column(String(16), index=True, nullable=False)

    # Immutable frozen publish-time anchor & governance metadata
    anchor_price = Column(Float, nullable=False)
    stop_price = Column(Float, nullable=True)
    target_price = Column(Float, nullable=True)
    entry_zone_low = Column(Float, nullable=True)
    entry_zone_high = Column(Float, nullable=True)
    trigger_price = Column(Float, nullable=True)
    source_kind = Column(String(32), nullable=False, default="FORWARD_PAPER", server_default="FORWARD_PAPER")
    rule_version = Column(String(64), nullable=False)
    snapshot_sha256 = Column(String(64), nullable=False)
    invalidation_condition = Column(String(255), nullable=True)
    evidence_json = Column(Text, nullable=True)
    published_at_utc = Column(String(40), index=True, nullable=False)
    replay_cutoff_utc = Column(String(40), nullable=False)
    eval_horizon_bars = Column(Integer, nullable=False, default=12)

    # Post-publish evaluation state (never mutates frozen publish-time fields)
    eval_status = Column(String(24), index=True, nullable=False, default="PENDING")
    completed_bars_count = Column(Integer, nullable=False, default=0)
    matured_bar_date = Column(String(40), nullable=True)
    eval_close_price = Column(Float, nullable=True)
    return_pct = Column(Float, nullable=True)
    signed_return_pct = Column(Float, nullable=True)
    mfe = Column(Float, nullable=True)
    mae = Column(Float, nullable=True)
    first_touch = Column(String(32), nullable=True)
    ambiguous_touch = Column(Boolean, nullable=False, default=False)
    hit = Column(Boolean, nullable=True)
    naive_up_hit = Column(Boolean, nullable=True)
    eval_detail_json = Column(Text, nullable=True)
    evaluated_at_utc = Column(String(40), nullable=True)

    created_at_utc = Column(String(40), nullable=False)
    created_at = Column(DateTime, nullable=False, default=_utc_now_naive)
