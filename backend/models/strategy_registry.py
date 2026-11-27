"""Immutable Strategy Version Registry, Append-Only Experiment Trial Ledger,
12-Stage Credible Validation Reports & Live/Shadow Drift Events (`v4.1.0`).
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, Integer, String, Text

from database import Base


def _utc_naive_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class StrategyVersion(Base):
    """Immutable versioned strategy specification (`code_hash + params_hash + frozen_thresholds`).

    Lifecycle states:
      RESEARCH -> VALIDATED -> SHADOW_RUNNING -> SHADOW_PASSED -> APPROVED_LIVE
      (or -> PAUSED_DRIFT / RETIRED at any stage when invalidated or underperforming).
    """

    __tablename__ = "strategy_versions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    strategy_id = Column(String(64), index=True, nullable=False)
    strategy_name = Column(String(120), nullable=False)
    version = Column(Integer, default=1, nullable=False)
    version_tag = Column(String(128), unique=True, index=True, nullable=False)
    code_hash = Column(String(64), nullable=False)
    params_hash = Column(String(64), nullable=False)
    params_json = Column(Text, default="{}", nullable=False)

    # Mandatory institutional strategy specification fields
    family = Column(String(64), default="trend_following", nullable=False)
    economic_rationale = Column(Text, default="", nullable=False)
    applicable_markets_json = Column(Text, default='["CN","US","CRYPTO","HK"]', nullable=False)
    timeframe = Column(String(16), default="1d", nullable=False)
    param_bounds_json = Column(Text, default="{}", nullable=False)
    risk_budget_pct = Column(Float, default=1.0, nullable=False)
    execution_conditions = Column(Text, default="", nullable=False)
    invalidation_conditions = Column(Text, default="", nullable=False)

    # Frozen validation standard (locked before Sealed Holdout Stage 4 runs)
    frozen_thresholds_json = Column(Text, default="{}", nullable=False)
    thresholds_frozen = Column(Boolean, default=True, nullable=False)

    lifecycle_state = Column(String(32), index=True, default="RESEARCH", nullable=False)
    target_symbol = Column(String(32), index=True, nullable=True)
    target_market = Column(String(16), index=True, nullable=True)
    expected_metrics_json = Column(Text, nullable=True)
    latest_validation_id = Column(Integer, nullable=True)
    linked_shadow_session_id = Column(Integer, nullable=True)
    holdout_eval_count = Column(Integer, default=0, nullable=False)

    approved_by = Column(String(64), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    approval_note = Column(String(320), nullable=True)
    retired_reason = Column(String(320), nullable=True)

    created_at = Column(DateTime, default=_utc_naive_now, nullable=False)
    updated_at = Column(DateTime, default=_utc_naive_now, onupdate=_utc_naive_now, nullable=False)


class StrategyExperiment(Base):
    """Append-only research experiment & parameter-search trial ledger.

    Every backtest, walk-forward, parameter grid sweep, batch scan, and 12-stage audit
    is recorded permanently (including failed, unprofitable, and eliminated runs) so
    Deflated Sharpe Ratio (`DSR`) uses the true cumulative multiple-testing count `N`.
    Physical deletion is prohibited by design.
    """

    __tablename__ = "strategy_experiments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    experiment_uid = Column(String(96), unique=True, index=True, nullable=False)
    strategy_id = Column(String(64), index=True, nullable=False)
    strategy_version_id = Column(Integer, index=True, nullable=True)
    experiment_type = Column(String(32), index=True, nullable=False)
    symbol = Column(String(32), index=True, nullable=False)
    market = Column(String(16), index=True, nullable=False)
    timeframe = Column(String(16), default="1d", nullable=False)
    params_json = Column(Text, default="{}", nullable=False)

    trial_count_added = Column(Integer, default=1, nullable=False)
    cumulative_trials = Column(Integer, default=1, nullable=False)

    net_return_pct = Column(Float, nullable=True)
    oos_return_pct = Column(Float, nullable=True)
    sharpe_ratio = Column(Float, nullable=True)
    oos_sharpe_ratio = Column(Float, nullable=True)
    dsr_pct = Column(Float, nullable=True)
    pbo = Column(Float, nullable=True)
    max_drawdown_pct = Column(Float, nullable=True)
    trade_count = Column(Integer, default=0, nullable=False)

    status = Column(String(24), index=True, default="EXPLORATORY", nullable=False)  # PASS | FAIL | ELIMINATED | EXPLORATORY
    failure_reasons_json = Column(Text, default="[]", nullable=False)
    summary_json = Column(Text, nullable=True)
    created_at = Column(DateTime, default=_utc_naive_now, index=True, nullable=False)


class StrategyValidationReport(Base):
    """Persisted 12-Stage Credible Strategy Validation Pipeline scorecard."""

    __tablename__ = "strategy_validations"

    id = Column(Integer, primary_key=True, autoincrement=True)
    strategy_version_id = Column(Integer, index=True, nullable=False)
    strategy_id = Column(String(64), index=True, nullable=False)
    symbol = Column(String(32), index=True, nullable=False)
    market = Column(String(16), index=True, nullable=False)
    timeframe = Column(String(16), default="1d", nullable=False)

    frozen_thresholds_json = Column(Text, default="{}", nullable=False)
    stages_json = Column(Text, default="[]", nullable=False)

    overall_status = Column(String(32), index=True, nullable=False)  # VALIDATED | SHADOW_PASSED | APPROVED_LIVE | REJECTED | HOLDOUT_CONTAMINATED
    passed_stages_count = Column(Integer, default=0, nullable=False)
    core_10_passed = Column(Boolean, default=False, nullable=False)
    cumulative_trials_used = Column(Integer, default=1, nullable=False)

    net_return_pct = Column(Float, nullable=True)
    oos_return_pct = Column(Float, nullable=True)
    oos_sharpe = Column(Float, nullable=True)
    dsr_pct = Column(Float, nullable=True)
    pbo = Column(Float, nullable=True)
    stress_2x_return_pct = Column(Float, nullable=True)

    regime_summary_json = Column(Text, nullable=True)
    bootstrap_summary_json = Column(Text, nullable=True)

    recommendation = Column(String(32), default="CONTINUE_RESEARCH", nullable=False)
    recommendation_zh = Column(String(360), nullable=True)
    created_at = Column(DateTime, default=_utc_naive_now, index=True, nullable=False)


class StrategyDriftEvent(Base):
    """Forward performance vs historical OOS expectation drift & auto-invalidation audit record."""

    __tablename__ = "strategy_drift_events"

    id = Column(Integer, primary_key=True, autoincrement=True)
    strategy_id = Column(String(64), index=True, nullable=False)
    strategy_version_id = Column(Integer, index=True, nullable=True)
    source_type = Column(String(24), nullable=False)  # SHADOW | SIGNAL_LEDGER | BOT
    symbol = Column(String(32), index=True, nullable=False)

    expected_return_pct = Column(Float, nullable=True)
    actual_return_pct = Column(Float, nullable=True)
    return_drift_pct = Column(Float, nullable=True)
    expected_max_dd_pct = Column(Float, nullable=True)
    actual_max_dd_pct = Column(Float, nullable=True)

    severity = Column(String(32), index=True, default="OK", nullable=False)  # OK | WARN | CRITICAL_AUTO_PAUSED
    action_taken = Column(String(64), default="NONE", nullable=False)
    detail_zh = Column(String(420), nullable=False)
    created_at = Column(DateTime, default=_utc_naive_now, index=True, nullable=False)
