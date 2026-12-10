"""SQLAlchemy models for QuantPilot AI v5.0 Unified Strategy & Signal Engine."""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, Float, Index, Integer, String, Text, UniqueConstraint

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
    last_attempt_at = Column(DateTime, nullable=True)
    last_success_at = Column(DateTime, nullable=True)
    last_failure_at = Column(DateTime, nullable=True)
    last_run_status = Column(String(24), nullable=False, default="NEVER_RUN")
    last_error_zh = Column(Text, nullable=True)
    consecutive_failures = Column(Integer, nullable=False, default=0)
    #: 条件规则订阅的策略版本冻结快照。创建订阅或显式升级时写入，
    #: 之后评估只读快照，不再跟随 EngineStrategySource 的最新源码，
    #: 避免用户编辑策略后历史提醒悄悄漂移到新规则。
    source_code_snapshot = Column(Text, nullable=True)
    #: 冻结快照编译后的 DSL code_hash，用于界面判断"快照是否已落后于当前策略源"。
    source_code_hash = Column(String(64), nullable=True)
    #: 冻结时刻策略源的 updated_at，仅作审计展示，不参与评估。
    snapshot_source_updated_at = Column(DateTime, nullable=True)
    #: FROZEN | LEGACY_LIVE_SOURCE | NOT_APPLICABLE（历史行允许为 NULL，由读取方推导）
    snapshot_status = Column(String(32), nullable=True)
    #: 订阅固化的股票池范围：full = 标的池全量，limited = 按顺序取前 scope_limit 只。
    #: 与策略源码快照一样在创建/升级时冻结，评估时只读，避免同一规则在不同入口看到不同标的。
    scope_mode = Column(String(16), nullable=True)
    scope_limit = Column(Integer, nullable=True)
    last_summary_zh = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow_naive)
    updated_at = Column(DateTime, nullable=False, default=_utcnow_naive, onupdate=_utcnow_naive)


class EngineSignalTriggerLog(Base):
    """Audit log of signals emitted by subscriptions or scheduled scans (strictly signal-only)."""

    __tablename__ = "engine_signal_trigger_logs"
    __table_args__ = (
        Index(
            "uq_engine_signal_trigger_dedupe_key",
            "dedupe_key",
            unique=True,
        ),
    )

    id = Column(Integer, primary_key=True, index=True)
    subscription_id = Column(Integer, nullable=True, index=True)
    source_kind = Column(String(32), nullable=False)
    source_ref = Column(String(160), nullable=False)
    symbol = Column(String(32), nullable=False, index=True)
    symbol_name = Column(String(120), nullable=True)
    direction = Column(String(16), nullable=False, default="BUY")  # BUY | SELL | WATCH | EXIT_RISK
    trigger_price = Column(Float, nullable=True)
    bar_label = Column(String(32), nullable=True)
    # Nullable for safe migration of historical rows. All new trigger logs receive a
    # deterministic key so concurrent scheduler workers cannot insert the same event.
    dedupe_key = Column(String(64), nullable=True)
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
    #: 策略运行周期（1d / 4h / 60m ...）。准入的最低成交笔数按周期区分（日线 20 / 分钟 30），
    #: 必须随版本固化，否则冻结与复核只能用默认值，分钟策略会被按日线标准放行。
    interval = Column(String(16), nullable=False, default="1d")
    code_hash = Column(String(64), nullable=False, index=True)
    source_code_snapshot = Column(Text, nullable=False)
    params_json = Column(Text, nullable=False, default="{}")
    metrics_is_json = Column(Text, nullable=True)
    metrics_oos_json = Column(Text, nullable=True)
    metrics_holdout_json = Column(Text, nullable=True)
    metrics_full_json = Column(Text, nullable=True)
    #: 服务端研究台账中的运行编号。版本指标只能由该运行重新解析；
    #: 历史行没有该字段时自动失去正式信号准入资格。
    evidence_run_id = Column(String(64), nullable=True, index=True)
    #: 证据运行时的数据与执行配置。正式部署不得在冻结后静默替换这些输入。
    evidence_dataset_fingerprint = Column(String(64), nullable=True)
    evidence_config_fingerprint = Column(String(64), nullable=True)
    evidence_config_json = Column(Text, nullable=True)
    evidence_execution_config_fingerprint = Column(String(64), nullable=True)
    evidence_execution_config_json = Column(Text, nullable=True)
    evidence_universe_symbols_json = Column(Text, nullable=True)
    evidence_data_source = Column(String(32), nullable=True)
    evidence_data_as_of = Column(String(32), nullable=True)
    verdict = Column(String(24), nullable=False, default="WARN", index=True)  # PASS | WARN | REJECT
    verdict_summary_zh = Column(Text, nullable=True)
    lifecycle_status = Column(
        String(32), nullable=False, default="VALIDATED", index=True
    )  # VALIDATED | SIGNAL_TRACKING | PAPER | LIVE | RETIRED
    note_zh = Column(Text, nullable=True)
    is_archived = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=_utcnow_naive, index=True)
    updated_at = Column(DateTime, nullable=False, default=_utcnow_naive, onupdate=_utcnow_naive)


class EngineDeployment(Base):
    """Versioned strategy runtime deployment & independent multi-symbol virtual account (V5.3 / Phase 4).

    Binds an immutable `EngineStrategyVersion`, tracks processed closed-bar watermark (`last_watermark_date`),
    maintains isolated virtual cash/equity, and enforces Strategy Health Guardian state transitions.
    """

    __tablename__ = "engine_deployments"

    id = Column(Integer, primary_key=True, index=True)
    name_zh = Column(String(140), nullable=False)
    version_id = Column(Integer, nullable=False, index=True)
    mode = Column(
        String(32), nullable=False, default="VIRTUAL_PAPER", index=True
    )  # RESEARCH_OBSERVE | FORMAL_NOTIFY | VIRTUAL_PAPER
    universe_ref = Column(String(160), nullable=False, default="group:00｜核心投资池")
    benchmark_symbol = Column(String(32), nullable=False, default="QQQ")
    timeframe = Column(String(16), nullable=False, default="1d")
    initial_capital = Column(Float, nullable=False, default=100000.0)
    cash = Column(Float, nullable=False, default=100000.0)
    current_equity = Column(Float, nullable=False, default=100000.0)
    peak_equity = Column(Float, nullable=False, default=100000.0)
    max_drawdown_pct = Column(Float, nullable=False, default=0.0)
    max_allowed_dd_pct = Column(Float, nullable=False, default=20.0)
    realistic_costs = Column(Boolean, nullable=False, default=True)
    status = Column(
        String(24), nullable=False, default="RUNNING", index=True
    )  # RUNNING | PAUSED | DATA_BLOCKED | STOPPED
    guardian_state = Column(
        String(32), nullable=False, default="HEALTHY", index=True
    )  # HEALTHY | WATCH | PAUSED_BY_GUARDIAN | RETIRED
    guardian_reason_zh = Column(Text, nullable=True)
    last_watermark_date = Column(String(32), nullable=True, index=True)
    total_evaluations = Column(Integer, nullable=False, default=0)
    total_signals = Column(Integer, nullable=False, default=0)
    total_virtual_trades = Column(Integer, nullable=False, default=0)
    last_evaluated_at = Column(DateTime, nullable=True)
    last_summary_zh = Column(Text, nullable=True)
    consecutive_elim_days = Column(Integer, nullable=False, default=0)
    last_elim_check_date = Column(String(16), nullable=True)
    is_archived = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=_utcnow_naive, index=True)
    updated_at = Column(DateTime, nullable=False, default=_utcnow_naive, onupdate=_utcnow_naive)


class EngineFormalSignal(Base):
    """Authoritative V5.3 Strategy Signal Ledger with strict watermark deduplication and 4-layer decoupled statuses."""

    __tablename__ = "engine_formal_signals"
    __table_args__ = (
        UniqueConstraint("dedupe_key", name="uq_engine_formal_signal_dedupe_key"),
    )

    id = Column(Integer, primary_key=True, index=True)
    signal_uid = Column(String(64), nullable=False, unique=True, index=True)
    dedupe_key = Column(String(220), nullable=False, index=True)
    deployment_id = Column(Integer, nullable=False, index=True)
    version_id = Column(Integer, nullable=False, index=True)
    version_tag = Column(String(64), nullable=False)
    strategy_name_zh = Column(String(140), nullable=False)
    classification = Column(
        String(24), nullable=False, default="RESEARCH_OBSERVE", index=True
    )  # FORMAL | RESEARCH_OBSERVE
    symbol = Column(String(32), nullable=False, index=True)
    symbol_name = Column(String(120), nullable=True)
    market = Column(String(16), nullable=False, default="US", index=True)
    timeframe = Column(String(16), nullable=False, default="1d")
    bar_date = Column(String(32), nullable=False, index=True)
    valid_until_date = Column(String(32), nullable=False)
    action = Column(
        String(24), nullable=False, index=True
    )  # ENTRY | INCREASE | REDUCE | EXIT | RISK_STOP
    prev_weight_pct = Column(Float, nullable=False, default=0.0)
    target_weight_pct = Column(Float, nullable=False, default=0.0)
    reference_price = Column(Float, nullable=False)
    price_kind = Column(String(48), nullable=False, default="CLOSED_BAR_CLOSE_WAIT_NEXT_OPEN")
    invalidation_price = Column(Float, nullable=True)
    data_quality = Column(String(24), nullable=False, default="VERIFIED")
    # 4 decoupled lifecycle layers (Manual Ch. 11.2):
    opportunity_status = Column(
        String(24), nullable=False, default="ACTIVE", index=True
    )  # NEW | ACTIVE | EXPIRED | SUPERSEDED | REVOKED
    execution_status = Column(
        String(32), nullable=False, default="NOT_REQUESTED", index=True
    )  # NOT_REQUESTED | VIRTUAL_PENDING | VIRTUAL_FILLED | VIRTUAL_REJECTED | BLOCKED_BY_GUARDIAN
    delivery_status = Column(
        String(24), nullable=False, default="NOT_CONFIGURED"
    )  # NOT_CONFIGURED | SENT | SKIPPED | FAILED
    outcome_status = Column(
        String(24), nullable=False, default="PENDING_WINDOW", index=True
    )  # PENDING_WINDOW | PARTIAL | EVALUATED | MISSING_DATA
    # Posterior forward outcomes (from NEXT_OPEN entry):
    entry_eval_price = Column(Float, nullable=True)
    ret_1d_pct = Column(Float, nullable=True)
    ret_5d_pct = Column(Float, nullable=True)
    ret_20d_pct = Column(Float, nullable=True)
    mfe_20d_pct = Column(Float, nullable=True)
    mae_20d_pct = Column(Float, nullable=True)
    reason_zh = Column(Text, nullable=False)
    detail_json = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow_naive, index=True)
    updated_at = Column(DateTime, nullable=False, default=_utcnow_naive, onupdate=_utcnow_naive)


class EngineVirtualPosition(Base):
    """Per-(deployment_id, symbol) virtual holdings ledger."""

    __tablename__ = "engine_virtual_positions"
    __table_args__ = (
        UniqueConstraint("deployment_id", "symbol", name="uq_engine_virtual_pos_dep_sym"),
    )

    id = Column(Integer, primary_key=True, index=True)
    deployment_id = Column(Integer, nullable=False, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    market = Column(String(16), nullable=False, default="US")
    currency = Column(String(16), nullable=False, default="USD")
    quantity = Column(Float, nullable=False, default=0.0)
    avg_entry_price = Column(Float, nullable=False, default=0.0)
    last_price = Column(Float, nullable=False, default=0.0)
    market_value = Column(Float, nullable=False, default=0.0)
    target_weight_pct = Column(Float, nullable=False, default=0.0)
    realized_pnl = Column(Float, nullable=False, default=0.0)
    unrealized_pnl = Column(Float, nullable=False, default=0.0)
    last_buy_date = Column(String(32), nullable=True)
    updated_at = Column(DateTime, nullable=False, default=_utcnow_naive, onupdate=_utcnow_naive)


class EngineVirtualOrder(Base):
    """Virtual order & realistic NEXT_OPEN fill ledger with bps slippage deviation audit."""

    __tablename__ = "engine_virtual_orders"

    id = Column(Integer, primary_key=True, index=True)
    order_uid = Column(String(64), nullable=False, unique=True, index=True)
    deployment_id = Column(Integer, nullable=False, index=True)
    signal_id = Column(Integer, nullable=True, index=True)
    symbol = Column(String(32), nullable=False, index=True)
    market = Column(String(16), nullable=False, default="US")
    side = Column(String(16), nullable=False)  # BUY | SELL
    signal_bar_date = Column(String(32), nullable=False, index=True)
    filled_bar_date = Column(String(32), nullable=True, index=True)
    target_weight_pct = Column(Float, nullable=False, default=0.0)
    desired_qty = Column(Float, nullable=False, default=0.0)
    filled_qty = Column(Float, nullable=False, default=0.0)
    reference_close_price = Column(Float, nullable=False, default=0.0)
    raw_open_price = Column(Float, nullable=True)
    fill_price = Column(Float, nullable=True)
    notional = Column(Float, nullable=False, default=0.0)
    fee = Column(Float, nullable=False, default=0.0)
    slippage_cost = Column(Float, nullable=False, default=0.0)
    slippage_bps = Column(Float, nullable=True)
    gap_plus_slip_bps = Column(Float, nullable=True)
    realized_pnl = Column(Float, nullable=True)
    status = Column(
        String(32), nullable=False, default="PENDING_NEXT_OPEN", index=True
    )  # PENDING_NEXT_OPEN | FILLED | REJECTED_SUSPENDED | REJECTED_LIMIT_LOCKED | REJECTED_T_PLUS_ONE | REJECTED_CASH | CANCELLED
    reason_zh = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow_naive, index=True)


class EngineVirtualValuation(Base):
    """Daily mark-to-market valuation curve for a strategy deployment virtual account."""

    __tablename__ = "engine_virtual_valuations"
    __table_args__ = (
        UniqueConstraint("deployment_id", "bar_date", name="uq_engine_virtual_val_dep_date"),
    )

    id = Column(Integer, primary_key=True, index=True)
    deployment_id = Column(Integer, nullable=False, index=True)
    bar_date = Column(String(32), nullable=False, index=True)
    cash = Column(Float, nullable=False)
    holdings_value = Column(Float, nullable=False)
    equity = Column(Float, nullable=False)
    benchmark_equity = Column(Float, nullable=False)
    drawdown_pct = Column(Float, nullable=False, default=0.0)
    holdings_count = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, nullable=False, default=_utcnow_naive)


class EngineResearchTrial(Base):
    """Append-only research & optimization trial ledger (V5.2 Manual §9.3, §15.1 & C11).

    Records EVERY research attempt — including baseline runs, parameter search runs,
    2x cost stress runs, failed runs, and cancelled runs — and tracks how many times
    a sealed blind holdout window (`holdout_window_key`) has been unsealed to prevent
    silent repeated holdout data snooping.
    """

    __tablename__ = "engine_research_trials"

    id = Column(Integer, primary_key=True, index=True)
    experiment_uid = Column(String(64), nullable=False, unique=True, index=True)
    run_kind = Column(
        String(32), nullable=False, index=True
    )  # PORTFOLIO_BACKTEST | EVOLUTION_SEARCH | FACTOR_STUDY | COST_STRESS
    name_zh = Column(String(160), nullable=False)
    kind = Column(String(32), nullable=False, default="dsl_cross_section", index=True)
    code_hash = Column(String(64), nullable=True, index=True)
    universe_ref = Column(String(160), nullable=False, index=True)
    dataset_fingerprint = Column(String(64), nullable=True, index=True)
    holdout_window_key = Column(String(220), nullable=True, index=True)
    holdout_unsealed = Column(Boolean, nullable=False, default=False, index=True)
    seed = Column(Integer, nullable=False, default=42)
    trials_count = Column(Integer, nullable=False, default=1)
    cost_multiplier = Column(Float, nullable=False, default=1.0)
    status = Column(
        String(24), nullable=False, default="SUCCEEDED", index=True
    )  # SUCCEEDED | CANCELLED | FAILED
    verdict = Column(
        String(32), nullable=True, index=True
    )  # PASS | WARN | REJECT | RESEARCH_SUPPORTED | EVIDENCE_INSUFFICIENT
    holdout_polluted = Column(Boolean, nullable=False, default=False)
    summary_zh = Column(Text, nullable=True)
    metrics_json = Column(Text, nullable=True)
    created_at = Column(DateTime, nullable=False, default=_utcnow_naive, index=True)


class EngineFactorExperiment(Base):
    """Persisted cross-sectional factor & multi-factor research study (V5.2 Factor Lab)."""

    __tablename__ = "engine_factor_experiments"

    id = Column(Integer, primary_key=True, index=True)
    experiment_uid = Column(String(64), nullable=False, unique=True, index=True)
    name_zh = Column(String(160), nullable=False)
    universe_ref = Column(String(160), nullable=False, index=True)
    universe_label_zh = Column(String(160), nullable=True)
    factor_ids_json = Column(Text, nullable=False, default="[]")
    primary_horizon = Column(Integer, nullable=False, default=5)
    quantiles = Column(Integer, nullable=False, default=5)
    rebalance_days = Column(Integer, nullable=False, default=5)
    start_date = Column(String(32), nullable=True)
    end_date = Column(String(32), nullable=True)
    symbols_evaluated = Column(Integer, nullable=False, default=0)
    lifecycle_state = Column(
        String(32), nullable=False, default="WATCH", index=True
    )  # RESEARCH_SUPPORTED | WATCH | WEAK_OR_NOISY | EVIDENCE_INSUFFICIENT
    summary_plain_zh = Column(Text, nullable=True)
    report_json = Column(Text, nullable=False)
    draft_dsl_json = Column(Text, nullable=True)
    is_archived = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, nullable=False, default=_utcnow_naive, index=True)


class EngineArenaAuditEvent(Base):
    """Persistent audit ledger for unattended VIRTUAL_PAPER Shadow Arena governance (V7.2).

    Records every cooldown tick, guardrail block (per-market floor / correlation >= 0.75 / active cap),
    automatic elimination pause, and automatic promotion event — strictly isolated from real trading.
    """

    __tablename__ = "engine_arena_audit_events"

    id = Column(Integer, primary_key=True, index=True)
    event_type = Column(
        String(32), nullable=False, index=True
    )  # AUTO_ELIMINATE | AUTO_PROMOTE | COOLDOWN_TICK | GUARDRAIL_BLOCKED | MANUAL_PRUNE
    deployment_id = Column(Integer, nullable=True, index=True)
    version_id = Column(Integer, nullable=True, index=True)
    market_group = Column(String(24), nullable=False, default="US", index=True)
    strategy_name_zh = Column(String(160), nullable=False)
    reason_zh = Column(Text, nullable=False)
    metrics_json = Column(Text, nullable=True)
    trigger_source = Column(String(48), nullable=False, default="autopilot_cron")
    created_at = Column(DateTime, nullable=False, default=_utcnow_naive, index=True)




