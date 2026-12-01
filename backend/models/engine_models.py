"""SQLAlchemy models for QuantPilot AI v5.0 Unified Strategy & Signal Engine."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text

from database import Base


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class EngineStrategySource(Base):
    """User-authored or cloned strategy / indicator source code (DSL, Strategy V2, or Indicator V2)."""

    __tablename__ = "engine_strategy_sources"

    id = Column(Integer, primary_key=True, index=True)
    name_zh = Column(String(120), nullable=False)
    kind = Column(String(32), nullable=False, index=True)  # dsl_cross_section | strategy_v2 | indicator_v2
    category = Column(String(48), nullable=False, default="custom")
    summary_plain_zh = Column(Text, nullable=True)
    template_id = Column(String(120), nullable=True)
    universe_ref = Column(String(160), nullable=False, default="watchlist:all")
    benchmark_symbol = Column(String(32), nullable=False, default="QQQ")
    source_code = Column(Text, nullable=False)
    code_hash = Column(String(64), nullable=False, index=True)
    params_json = Column(Text, nullable=False, default="{}")
    manifest_json = Column(Text, nullable=True)
    lifecycle_status = Column(String(32), nullable=False, default="DRAFT")  # DRAFT | VALIDATED | ACTIVE | ARCHIVED
    is_archived = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=_utcnow_naive)
    updated_at = Column(DateTime, nullable=False, default=_utcnow_naive, onupdate=_utcnow_naive)


class EngineSignalConfig(Base):
    """Single source of truth for effective signal thresholds ("Define Once, Consume Three Ways")."""

    __tablename__ = "engine_signal_configs"

    id = Column(Integer, primary_key=True, index=True)
    signal_id = Column(String(64), nullable=False, unique=True, index=True)
    params_json = Column(Text, nullable=False, default="{}")
    source = Column(String(32), nullable=False, default="manual_override")  # manual_override | optimized_override
    note_zh = Column(Text, nullable=True)
    oos_win_rate_pct = Column(Float, nullable=True)
    oos_profit_factor = Column(Float, nullable=True)
    updated_at = Column(DateTime, nullable=False, default=_utcnow_naive, onupdate=_utcnow_naive)


class EngineSignalSubscription(Base):
    """Signal-only monitoring task bound to a Watchlist group / symbol list and indicator/signal/pattern."""

    __tablename__ = "engine_signal_subscriptions"

    id = Column(Integer, primary_key=True, index=True)
    name_zh = Column(String(120), nullable=False)
    source_kind = Column(String(32), nullable=False)  # builtin_signal | pattern_combo | indicator_v2 | strategy_source
    source_ref = Column(String(160), nullable=False)  # signal_id, comma-separated pattern keys, indicator id, or source id
    universe_ref = Column(String(160), nullable=False, default="group:00｜核心投资池")
    custom_symbols_json = Column(Text, nullable=True)
    timeframe = Column(String(16), nullable=False, default="1d")
    params_json = Column(Text, nullable=False, default="{}")
    channels_json = Column(Text, nullable=False, default='["browser"]')
    status = Column(String(24), nullable=False, default="RUNNING", index=True)  # RUNNING | PAUSED
    total_runs = Column(Integer, nullable=False, default=0)
    total_triggers = Column(Integer, nullable=False, default=0)
    last_evaluated_at = Column(DateTime, nullable=True)
    last_summary_zh = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow_naive)
    updated_at = Column(DateTime, nullable=False, default=_utcnow_naive, onupdate=_utcnow_naive)


class EngineSignalTriggerLog(Base):
    """Audit log of signals emitted by subscriptions or scheduled scans (strictly signal-only)."""

    __tablename__ = "engine_signal_trigger_logs"

    id = Column(Integer, primary_key=True, index=True)
    subscription_id = Column(Integer, nullable=True, index=True)
    source_kind = Column(String(32), nullable=False)
    source_ref = Column(String(160), nullable=False)
    symbol = Column(String(32), nullable=False, index=True)
    symbol_name = Column(String(120), nullable=True)
    direction = Column(String(16), nullable=False, default="BUY")  # BUY | SELL | WATCH | EXIT_RISK
    trigger_price = Column(Float, nullable=True)
    bar_label = Column(String(32), nullable=True)
    title_zh = Column(String(200), nullable=False)
    reason_zh = Column(Text, nullable=True)
    invalidation_hint_zh = Column(Text, nullable=True)
    metadata_json = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow_naive, index=True)


class EngineStrategyVersion(Base):
    """Immutable frozen snapshot of a validated strategy (code + params + IS/OOS/Holdout audit).

    Modifying the parent `EngineStrategySource` never mutates an already frozen version,
    ensuring Phase 4 virtual signal accounts and deployments always reference an auditable
    point-in-time artifact.
    """

    __tablename__ = "engine_strategy_versions"

    id = Column(Integer, primary_key=True, index=True)
    source_id = Column(Integer, nullable=True, index=True)
    template_id = Column(String(120), nullable=True, index=True)
    version_tag = Column(String(64), nullable=False)
    name_zh = Column(String(140), nullable=False)
    kind = Column(String(32), nullable=False, index=True)  # dsl_cross_section | strategy_v2
    universe_ref = Column(String(160), nullable=False, default="group:00｜核心投资池")
    benchmark_symbol = Column(String(32), nullable=False, default="QQQ")
    code_hash = Column(String(64), nullable=False, index=True)
    source_code_snapshot = Column(Text, nullable=False)
    params_json = Column(Text, nullable=False, default="{}")
    metrics_is_json = Column(Text, nullable=True)
    metrics_oos_json = Column(Text, nullable=True)
    metrics_holdout_json = Column(Text, nullable=True)
    metrics_full_json = Column(Text, nullable=True)
    verdict = Column(String(24), nullable=False, default="WARN", index=True)  # PASS | WARN | REJECT
    verdict_summary_zh = Column(Text, nullable=True)
    lifecycle_status = Column(
        String(32), nullable=False, default="VALIDATED", index=True
    )  # VALIDATED | SIGNAL_TRACKING | PAPER | LIVE | RETIRED
    note_zh = Column(Text, nullable=True)
    is_archived = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=_utcnow_naive, index=True)
    updated_at = Column(DateTime, nullable=False, default=_utcnow_naive, onupdate=_utcnow_naive)

