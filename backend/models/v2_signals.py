"""A09 storage shared by Alembic and temporary SQLAlchemy databases."""

from sqlalchemy import CheckConstraint, Column, ForeignKey, Index, Integer, REAL, Text, UniqueConstraint

from database import Base


class UnifiedSignalEvent(Base):
    """Keep the original A09 event schema, including the integer replay cursor."""

    __tablename__ = "v2_unified_signal_events"
    __table_args__ = (
        Index("idx_v2_a09_snapshot_channel_status", "snapshot_id", "channel", "opportunity_status"),
        Index("idx_v2_a09_strategy_id", "strategy_id"),
        {"sqlite_autoincrement": True, "info": {"qp21": True}},
    )

    id = Column(Integer, primary_key=True)
    event_id = Column(Text, nullable=False, unique=True)
    idempotency_key = Column(Text, nullable=False, unique=True)
    consumer_id = Column(Text, nullable=False)
    strategy_id = Column(Text, nullable=False)
    snapshot_id = Column(Text, nullable=False)
    symbol = Column(Text, nullable=False)
    timeframe = Column(Text, nullable=False)
    bar_close_utc = Column(Text, nullable=False)
    transition_type = Column(Text, nullable=False)
    channel = Column(Text, nullable=False)
    lifecycle_stage = Column(Text, nullable=False)
    opportunity_status = Column(Text, nullable=False)
    proximity_state = Column(Text)
    signed_gap = Column(REAL)
    atr_distance = Column(REAL)
    unit_basis = Column(Text)
    expiry_reason = Column(Text)
    payload_json = Column(Text, nullable=False, server_default="{}")
    created_at_utc = Column(Text, nullable=False)
    updated_at_utc = Column(Text, nullable=False)


class SignalDelivery(Base):
    __tablename__ = "v2_signal_deliveries"
    __table_args__ = (
        UniqueConstraint("event_id", "channel"),
        {"info": {"qp21": True}},
    )

    delivery_id = Column(Text, primary_key=True)
    event_id = Column(Text, ForeignKey("v2_unified_signal_events.event_id"), nullable=False)
    channel = Column(Text, nullable=False)
    status = Column(Text, nullable=False)
    delivered_at_utc = Column(Text)
    detail = Column(Text)


class SignalPosteriorOutcome(Base):
    __tablename__ = "v2_signal_posterior_outcomes"
    __table_args__ = (
        CheckConstraint("track IN ('v1_legacy_12bar','direction_multi_h_v2','plan_outcome_1_5d_v2')"),
        UniqueConstraint("event_id", "track", "horizon"),
        {"info": {"qp21": True}},
    )

    outcome_id = Column(Text, primary_key=True)
    event_id = Column(Text, ForeignKey("v2_unified_signal_events.event_id"), nullable=False)
    track = Column(Text, nullable=False)
    horizon = Column(Text, nullable=False)
    realized_return_pct = Column(REAL)
    evaluated_at_utc = Column(Text, nullable=False)


A09_TABLES = (UnifiedSignalEvent.__table__, SignalDelivery.__table__, SignalPosteriorOutcome.__table__)
