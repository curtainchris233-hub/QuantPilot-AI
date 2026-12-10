"""Authoritative OpenAPI response schemas for /api/engine/* (`v5.0`)."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from schemas.common import FlexibleSchema


class EngineLibraryResponse(FlexibleSchema):
    strategies_count: int
    indicators_count: int
    strategies: List[Dict[str, Any]] = []
    indicators: List[Dict[str, Any]] = []


class EngineUniversesResponse(FlexibleSchema):
    watchlist_total: int = 0
    watchlist_groups: List[Dict[str, Any]] = []


class EngineLibraryItemResponse(FlexibleSchema):
    id: str
    kind: str
    format: str
    name_zh: str
    summary_plain_zh: str
    category: str
    params: List[Dict[str, Any]] = []
    source_code: str


class EngineSourceItem(FlexibleSchema):
    id: int
    name_zh: str
    kind: str
    category: str
    summary_plain_zh: Optional[str] = None
    template_id: Optional[str] = None
    universe_ref: str
    benchmark_symbol: str
    source_code: str
    code_hash: str
    params: Dict[str, Any] = {}
    manifest: Optional[Dict[str, Any]] = None
    lifecycle_status: str
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class EngineSourceListResponse(FlexibleSchema):
    count: int
    items: List[EngineSourceItem] = []


class EngineCompileResponse(FlexibleSchema):
    valid: bool
    kind: str
    code_hash: Optional[str] = None
    manifest: Optional[Dict[str, Any]] = None
    params: List[Dict[str, Any]] = []
    referenced_fields: List[str] = []
    message_zh: str


class EngineDslSpecResponse(FlexibleSchema):
    fields: List[str] = []
    functions: List[Dict[str, Any]] = []
    rebalance_options: List[Dict[str, Any]] = []
    weight_schemes: List[Dict[str, Any]] = []
    examples: List[Dict[str, Any]] = []


class EngineDslEvaluateResponse(FlexibleSchema):
    name_zh: str
    universe_ref: str
    universe_label_zh: str
    filter: str
    order_by: str
    top_n: int
    rebalance: str
    weight_scheme: str
    total_evaluated: int
    passed_filter_count: int
    selected_count: int
    selected: List[Dict[str, Any]] = []
    rejected_sample: List[Dict[str, Any]] = []
    referenced_fields: List[str] = []
    as_of: str
    # 规则声明的范围与本次真实计算覆盖，用于核对「到底算了多少只、漏了哪几只」
    scope_mode: Optional[str] = None
    scope_limit: Optional[int] = None
    universe_scope: Dict[str, Any] = {}
    coverage: Dict[str, Any] = {}
    result_status: Optional[str] = None
    result_status_zh: Optional[str] = None
    zero_hit_reason_zh: Optional[str] = None


class EngineIndicatorPreviewResponse(FlexibleSchema):
    symbol: str
    interval: str
    code_hash: str
    name_zh: str
    description_zh: str
    params: Dict[str, Any] = {}
    param_specs: List[Dict[str, Any]] = []
    bar_count: int
    bar_dates: List[str] = []
    plots: List[Dict[str, Any]] = []
    signals: List[Dict[str, Any]] = []
    latest_signals: List[Dict[str, Any]] = []
    summary: Dict[str, Any] = {}


class EnginePatternCatalogResponse(FlexibleSchema):
    total_patterns: int
    groups: List[Dict[str, Any]] = []


class EnginePatternScanResponse(FlexibleSchema):
    universe_ref: str
    universe_label_zh: str
    pattern_keys: List[str] = []
    pattern_labels_zh: List[str] = []
    match_mode: str
    symbols_scanned: int
    matched_count: int
    items: List[Dict[str, Any]] = []
    as_of: str


class EngineSignalCatalogResponse(FlexibleSchema):
    count: int
    signals: List[Dict[str, Any]] = []


class EngineSignalConfigResponse(FlexibleSchema):
    signal_id: str
    name_zh: str
    direction: str
    category_zh: str
    summary_plain_zh: str
    invalidation_template_zh: str
    config_source: str
    params: Dict[str, Any] = {}
    default_params: Dict[str, Any] = {}
    param_specs: List[Dict[str, Any]] = []
    rule_plain_zh: str
    note_zh: Optional[str] = None
    oos_win_rate_pct: Optional[float] = None
    oos_profit_factor: Optional[float] = None
    updated_at: Optional[str] = None


class EngineSignalScanResponse(FlexibleSchema):
    universe_ref: str
    universe_label_zh: str
    signal_ids: List[str] = []
    symbols_scanned: int
    hit_count: int
    configs: Dict[str, Any] = {}
    hits: List[Dict[str, Any]] = []
    as_of: str


class EngineSignalBacktestResponse(FlexibleSchema):
    signal_id: Optional[str] = None
    pattern_keys: List[str] = []
    universe_ref: str
    universe_label_zh: str
    direction: str
    rule_label_zh: str
    rule_plain_zh: str
    config: Optional[Dict[str, Any]] = None
    symbols_requested: int
    symbols_evaluated: int
    total_events: int
    primary_horizon: int
    horizons: Dict[str, Any] = {}
    avg_mfe_10d_pct: Optional[float] = None
    avg_mae_10d_pct: Optional[float] = None
    grade: str
    verdict_plain_zh: str
    equity_curve: List[Dict[str, Any]] = []
    recent_events: List[Dict[str, Any]] = []


class EngineSignalMarkersResponse(FlexibleSchema):
    symbol: str
    interval: str
    signal_id: str
    name_zh: str
    direction: str
    config: Dict[str, Any] = {}
    count: int
    markers: List[Dict[str, Any]] = []


class EngineSignalOptimizeResponse(FlexibleSchema):
    signal_id: str
    name_zh: str
    universe_ref: str
    universe_label_zh: str
    symbols_evaluated: int
    primary_horizon: int
    is_fraction: float
    trials_evaluated: int
    min_oos_samples_for_improvement: int = 10
    baseline: Dict[str, Any] = {}
    best_candidate: Optional[Dict[str, Any]] = None
    improved_oos: bool
    applied: bool
    active_config: Dict[str, Any] = {}
    summary_plain_zh: str
    top_trials: List[Dict[str, Any]] = []


class EngineSubscriptionsListResponse(FlexibleSchema):
    count: int
    running_count: int
    subscriptions: List[Dict[str, Any]] = []
    recent_triggers: List[Dict[str, Any]] = []


class EngineSubscriptionItemResponse(FlexibleSchema):
    id: int
    name_zh: str
    source_kind: str
    source_ref: str
    universe_ref: str
    custom_symbols: List[str] = []
    timeframe: str
    params: Dict[str, Any] = {}
    channels: List[str] = []
    status: str
    total_runs: int
    total_triggers: int
    last_evaluated_at: Optional[str] = None
    last_attempt_at: Optional[str] = None
    last_success_at: Optional[str] = None
    last_failure_at: Optional[str] = None
    last_run_status: str = "NEVER_RUN"
    last_error_zh: Optional[str] = None
    consecutive_failures: int = 0
    next_run_at: Optional[str] = None
    last_summary_zh: Optional[str] = None
    # 条件规则提醒的策略版本冻结状态（FROZEN / LEGACY_LIVE_SOURCE / NOT_APPLICABLE）
    snapshot_status: Optional[str] = None
    snapshot_code_hash: Optional[str] = None
    snapshot_source_updated_at: Optional[str] = None
    strategy_source_updated_at: Optional[str] = None
    strategy_source_code_hash: Optional[str] = None
    strategy_source_available: bool = False
    snapshot_outdated: Optional[bool] = None
    # 订阅固化的股票池范围（创建/升级时冻结，评估时只读）
    scope_mode: Optional[str] = None
    scope_limit: Optional[int] = None


class EngineSubscriptionTestResponse(FlexibleSchema):
    subscription: Dict[str, Any] = {}
    universe_ref: str
    universe_label_zh: str
    symbols_scanned: int
    triggered_count: int
    triggers: List[Dict[str, Any]] = []
    summary_plain_zh: str
    # 本次扫描真实使用的范围与数据覆盖，用于核对「到底算了多少只」
    universe_scope: Dict[str, Any] = {}
    coverage: Dict[str, Any] = {}


class EngineSubscriptionTriggersResponse(FlexibleSchema):
    total: int
    limit: int
    offset: int
    has_more: bool = False
    filters: Dict[str, Any] = {}
    triggers: List[Dict[str, Any]] = []


class EngineDeleteResponse(FlexibleSchema):
    deleted: bool
    id: int


class EnginePortfolioBacktestResponse(FlexibleSchema):
    result_id: str
    execution_stage: str = "HISTORICAL_BACKTEST"
    data_as_of: Optional[str] = None
    runtime: Dict[str, Any] = {}
    data_contract: Dict[str, Any] = {}
    workflow: Dict[str, Any] = {}
    name_zh: str
    kind: str
    code_hash: str
    universe_ref: str
    universe_label_zh: Optional[str] = None
    symbols_evaluated: int
    symbols_skipped: int = 0
    markets: List[str] = []
    start_date: str
    end_date: str
    trading_days: int
    rebalance: str
    top_n: int
    weight_scheme: str
    params: Dict[str, Any] = {}
    realistic_costs: bool = True
    metrics: Dict[str, Any] = {}
    execution_diagnostics: Dict[str, Any] = {}
    plain_summary_zh: str
    disclosures_zh: List[str] = []
    equity_curve: List[Dict[str, Any]] = []
    monthly_returns: List[Dict[str, Any]] = []
    symbol_contributions: List[Dict[str, Any]] = []
    rebalance_history: List[Dict[str, Any]] = []
    trades: List[Dict[str, Any]] = []
    current_holdings: List[Dict[str, Any]] = []
    cost_stress_2x: Optional[Dict[str, Any]] = None
    trial_uid: Optional[str] = None
    evidence_governance: Optional[Dict[str, Any]] = None


class EngineEvolutionRunResponse(FlexibleSchema):
    result_id: str
    execution_stage: str = "OUT_OF_SAMPLE_VALIDATION"
    data_as_of: Optional[str] = None
    runtime: Dict[str, Any] = {}
    data_contract: Dict[str, Any] = {}
    workflow: Dict[str, Any] = {}
    name_zh: str
    kind: str
    code_hash: str
    universe_ref: str
    universe_label_zh: Optional[str] = None
    symbols_evaluated: int
    search_method: str
    trials_evaluated: int
    windows: Dict[str, Any] = {}
    verdict: str
    verdict_summary_zh: str
    cost_stress_2x: Optional[Dict[str, Any]] = None
    trial_governance: Optional[Dict[str, Any]] = None
    champion: Dict[str, Any] = {}
    baseline: Dict[str, Any] = {}
    leaderboard: List[Dict[str, Any]] = []
    champion_backtest: Dict[str, Any] = {}


class EngineStrategyVersionItem(FlexibleSchema):
    id: int
    source_id: Optional[int] = None
    template_id: Optional[str] = None
    version_tag: str
    name_zh: str
    kind: str
    universe_ref: str
    benchmark_symbol: str
    interval: Optional[str] = None
    code_hash: str
    source_code_snapshot: str
    params: Dict[str, Any] = {}
    metrics_is: Optional[Dict[str, Any]] = None
    metrics_oos: Optional[Dict[str, Any]] = None
    metrics_holdout: Optional[Dict[str, Any]] = None
    metrics_full: Optional[Dict[str, Any]] = None
    evidence_run_id: Optional[str] = None
    evidence_dataset_fingerprint: Optional[str] = None
    evidence_config_fingerprint: Optional[str] = None
    evidence_config: Optional[Dict[str, Any]] = None
    evidence_execution_config_fingerprint: Optional[str] = None
    evidence_execution_config: Optional[Dict[str, Any]] = None
    evidence_universe_symbols: List[str] = []
    evidence_data_source: Optional[str] = None
    evidence_data_as_of: Optional[str] = None
    verdict: str
    verdict_summary_zh: Optional[str] = None
    lifecycle_status: str
    note_zh: Optional[str] = None
    is_archived: bool = False
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class EngineStrategyVersionListResponse(FlexibleSchema):
    count: int
    items: List[EngineStrategyVersionItem] = []


class EngineDeploymentItemResponse(FlexibleSchema):
    id: int
    name_zh: str
    version_id: int
    version_tag: str
    version_verdict: Optional[str] = None
    evidence_verified: bool = False
    evidence_issue: Optional[str] = None
    evidence_summary_zh: Optional[str] = None
    evidence_run_id: Optional[str] = None
    evidence_execution_config_fingerprint: Optional[str] = None
    evidence_universe_symbols: List[str] = []
    code_hash: Optional[str] = None
    kind: Optional[str] = None
    mode: str
    classification: str
    universe_ref: str
    benchmark_symbol: str
    timeframe: str
    initial_capital: float
    cash: float
    current_equity: float
    total_return_pct: float
    peak_equity: float
    max_drawdown_pct: float
    max_allowed_dd_pct: float
    realistic_costs: bool = True
    status: str
    guardian_state: str
    guardian_reason_zh: Optional[str] = None
    last_watermark_date: Optional[str] = None
    total_evaluations: int = 0
    total_signals: int = 0
    total_virtual_trades: int = 0
    last_evaluated_at: Optional[str] = None
    last_summary_zh: Optional[str] = None
    is_archived: bool = False
    account_currency: Optional[str] = None
    equity_usd: Optional[float] = None
    equity_cny: Optional[float] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class EngineDeploymentListResponse(FlexibleSchema):
    count: int
    running_count: int = 0
    guardian_alert_count: int = 0
    items: List[EngineDeploymentItemResponse] = []


class EngineFormalSignalItemResponse(FlexibleSchema):
    id: int
    signal_uid: str
    deployment_id: int
    version_id: int
    version_tag: str
    strategy_name_zh: str
    classification: str
    classification_at_emit: Optional[str] = None
    symbol: str
    symbol_name: str
    market: str
    timeframe: str
    bar_date: str
    valid_until_date: str
    action: str
    prev_weight_pct: float
    target_weight_pct: float
    reference_price: float
    price_kind: str
    invalidation_price: Optional[float] = None
    data_quality: str
    opportunity_status: str
    execution_status: str
    delivery_status: str
    outcome_status: str
    entry_eval_price: Optional[float] = None
    ret_1d_pct: Optional[float] = None
    ret_5d_pct: Optional[float] = None
    ret_20d_pct: Optional[float] = None
    mfe_20d_pct: Optional[float] = None
    mae_20d_pct: Optional[float] = None
    reason_zh: str
    data_source: Optional[str] = None
    classification_reason_zh: Optional[str] = None
    detail_5part: Dict[str, str] = {}
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class EngineFormalSignalsListResponse(FlexibleSchema):
    count: int
    total_count: int = 0
    offset: int = 0
    limit: int = 80
    has_more: bool = False
    scope_total_count: int = 0
    formal_active_count: int = 0
    research_active_count: int = 0
    today_new_count: int = 0
    valid_now_count: int = 0
    expired_count: int = 0
    lifecycle_counts: Dict[str, int] = {}
    status_counts: Dict[str, int] = {}
    stale_active_reclassified_expired: int = 0
    as_of: Optional[str] = None
    timezone_policy_zh: Optional[str] = None
    posterior_stats: Dict[str, Any] = {}
    items: List[EngineFormalSignalItemResponse] = []


class EngineDeploymentStepResponse(FlexibleSchema):
    deployment: EngineDeploymentItemResponse
    processed_bars: int
    already_up_to_date: bool = False
    skipped_paused: bool = False
    data_blocked: bool = False
    new_signals_count: int = 0
    filled_virtual_orders: int = 0
    new_signals: List[EngineFormalSignalItemResponse] = []
    data_source: Optional[str] = None
    classification: Optional[str] = None
    evidence_verified: bool = False
    evidence_execution_config_fingerprint: Optional[str] = None
    summary_plain_zh: str


class EngineVirtualAccountResponse(FlexibleSchema):
    deployment: EngineDeploymentItemResponse
    positions: List[Dict[str, Any]] = []
    orders: List[Dict[str, Any]] = []
    equity_curve: List[Dict[str, Any]] = []
    signals: List[EngineFormalSignalItemResponse] = []
    disclosures_zh: List[str] = []


class EngineDeviationOwnershipAuditResponse(FlexibleSchema):
    virtual_execution_audit: Dict[str, Any] = {}
    oms_strategy_slippage: List[Dict[str, Any]] = []
    recent_oms_fills: List[Dict[str, Any]] = []
    position_ownership: List[Dict[str, Any]] = []
    guardian_alerts: List[Dict[str, Any]] = []


class EngineFactorCatalogResponse(FlexibleSchema):
    version: str
    count: int
    families: List[Dict[str, Any]] = []
    honesty_pledge_zh: str
    factors: List[Dict[str, Any]] = []


class EngineFactorEvaluateResponse(FlexibleSchema):
    universe_ref: str
    universe_label_zh: str
    symbols_evaluated: int
    symbols_skipped: int = 0
    markets: List[str] = []
    start_date: str
    end_date: str
    trading_days: int
    primary_horizon: int
    quantiles_requested: int
    rebalance_days: int
    lifecycle_state: str
    summary_plain_zh: str
    disclosures_zh: List[str] = []
    factors: List[Dict[str, Any]] = []
    correlation_matrix: List[Dict[str, Any]] = []
    redundant_pairs: List[Dict[str, Any]] = []
    suggested_dsl_draft: Optional[Dict[str, Any]] = None
    trial_uid: Optional[str] = None
    saved_experiment_id: Optional[int] = None
    experiment_uid: Optional[str] = None


class EngineFactorStudyListResponse(FlexibleSchema):
    count: int
    items: List[Dict[str, Any]] = []


class EngineResearchTrialsListResponse(FlexibleSchema):
    count: int
    total_parameter_trials: int = 0
    polluted_count: int = 0
    failed_or_cancelled_count: int = 0
    items: List[Dict[str, Any]] = []


class EngineAutopilotStatusResponse(FlexibleSchema):
    autopilot_enabled: bool = True
    default_execution_mode: str = "VIRTUAL_PAPER"
    live_trading_locked: bool = True
    live_trading_note_zh: str
    fleet_count: int = 0
    running_count: int = 0
    paused_count: int = 0
    guardian_alert_count: int = 0
    usd_cny_rate: float = 7.20
    fx_source: str = "fallback_reference_anchor"
    fx_updated_at: Optional[str] = None
    total_initial_capital: float = 0.0
    total_equity: float = 0.0
    total_pnl: float = 0.0
    total_initial_capital_cny: float = 0.0
    total_equity_cny: float = 0.0
    total_pnl_cny: float = 0.0
    total_return_pct: float = 0.0
    worst_drawdown_pct: float = 0.0
    portfolio_max_drawdown_pct: Optional[float] = None
    total_virtual_trades: int = 0
    active_opportunities_count: int = 0
    formal_active_count: int = 0
    research_active_count: int = 0
    rejected_orders_count: int = 0
    filled_orders_count: int = 0
    latest_watermark_date: Optional[str] = None
    last_evaluated_at: Optional[str] = None
    posterior_stats: Dict[str, Any] = {}
    email_status: Dict[str, Any] = {}
    headline_plain_zh: str
    deployments: List[EngineDeploymentItemResponse] = []
    recent_signals: List[EngineFormalSignalItemResponse] = []
    recent_orders: List[Dict[str, Any]] = []


class EngineAutopilotRunResponse(FlexibleSchema):
    ok: bool = True
    ensured_fleet: Dict[str, Any] = {}
    deployments_scanned: int = 0
    total_processed_bars: int = 0
    total_new_signals: int = 0
    total_filled_orders: int = 0
    per_deployment: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    legacy_shadow: Optional[Dict[str, Any]] = None
    email_delivery: Dict[str, Any] = {}
    summary_plain_zh: str
    status: EngineAutopilotStatusResponse


class EngineAutopilotTestEmailResponse(FlexibleSchema):
    ok: bool = False
    status: str
    delivery_stage: Optional[str] = None
    provider: Optional[str] = None
    message_id: Optional[str] = None
    recipients_masked: List[str] = []
    subject: Optional[str] = None
    error: Optional[str] = None
    message_plain_zh: str


class EngineCopilotPresetsResponse(FlexibleSchema):
    count: int = 0
    llm_configured: bool = False
    presets: List[Dict[str, Any]] = []


class EngineCopilotSynthesizeResponse(FlexibleSchema):
    prompt: str
    synthesis_mode: str
    archetype: str
    archetype_label_zh: str
    name_zh: str
    code_hash: str
    universe_ref: str
    universe_label_zh: str
    benchmark_symbol: str
    max_allowed_dd_pct: float = 15.0
    dsl: Dict[str, Any] = {}
    source_code: str
    referenced_fields: List[str] = []
    explanation: Dict[str, Any] = {}
    readiness: Dict[str, Any] = {}
    backtest: Optional[Dict[str, Any]] = None
    backtest_error: Optional[str] = None
    generated_at: str


class EngineCopilotDeployShadowResponse(FlexibleSchema):
    ok: bool = True
    version_id: int
    version_tag: str
    deployment: EngineDeploymentItemResponse
    initial_step: Optional[Dict[str, Any]] = None
    summary_plain_zh: str


class EngineShadowArenaResponse(FlexibleSchema):
    generated_at: str
    total_strategies: int = 0
    champions_count: int = 0
    watch_count: int = 0
    elimination_candidates_count: int = 0
    arena_headline_zh: str
    leaderboard: List[Dict[str, Any]] = []
    consensus_picks: List[Dict[str, Any]] = []
    allocation_plan: List[Dict[str, Any]] = []


class EngineShadowArenaPruneResponse(FlexibleSchema):
    ok: bool = True
    dry_run: bool = False
    pruned_count: int = 0
    pruned: List[Dict[str, Any]] = []
    message_plain_zh: str
    arena: EngineShadowArenaResponse


class EngineAutopilotDigestEmailResponse(FlexibleSchema):
    ok: bool = False
    status: str
    delivery_stage: Optional[str] = None
    provider: Optional[str] = None
    message_id: Optional[str] = None
    recipients_masked: List[str] = []
    subject: Optional[str] = None
    error: Optional[str] = None
    message_plain_zh: str


class EngineQuantAnalysisRadarResponse(FlexibleSchema):
    available: bool = False
    universe_ref: str = "pool:US"
    universe_label_zh: str = ""
    scanned_count: int = 0
    strong_focus_count: int = 0
    signals_triggered_count: int = 0
    headline_plain_zh: str = ""
    items: List[Dict[str, Any]] = []
    generated_at: str


class EngineQuantSymbolAnalysisResponse(FlexibleSchema):
    available: bool = False
    symbol: str
    market: str = "US"
    reason_zh: Optional[str] = None
    as_of_date: Optional[str] = None
    bars_count: int = 0
    last_close: Optional[float] = None
    composite_score: Optional[float] = None
    regime_label_zh: Optional[str] = None
    action_verdict: Optional[str] = None
    action_verdict_label_zh: Optional[str] = None
    dimensions: List[Dict[str, Any]] = []
    indicators: Dict[str, Any] = {}
    observation_plan: Optional[Dict[str, Any]] = None
    bullish_points_zh: List[str] = []
    caution_points_zh: List[str] = []
    active_patterns: List[Dict[str, Any]] = []
    signals_backtest: List[Dict[str, Any]] = []
    strategy_blueprint: Optional[Dict[str, Any]] = None
    honesty_note_zh: Optional[str] = None
    generated_at: Optional[str] = None


class EngineQuantLaunchShadowResponse(FlexibleSchema):
    ok: bool = True
    symbol: str
    draft: EngineCopilotSynthesizeResponse
    version_id: int
    version_tag: str
    deployment: EngineDeploymentItemResponse
    initial_step: Optional[Dict[str, Any]] = None
    summary_plain_zh: str


class EngineResendVaultStatusResponse(FlexibleSchema):
    ok: bool = True
    configured: bool = False
    ready_to_send: bool = False
    key_source: str = "NONE"
    env_key_locked: bool = False
    env_recipient_locked: bool = False
    requires_email_verification_to_modify: bool = False
    recipients_masked: List[str] = []
    recipient_count: int = 0
    custom_sender_configured: bool = False
    updated_at: Optional[str] = None
    test_email_result: Optional[Dict[str, Any]] = None
    message_plain_zh: Optional[str] = None


class EngineAutopilotCronTickResponse(FlexibleSchema):
    ok: bool = True
    mode: str = "autopilot"
    skipped_fresh: bool = False
    age_minutes: Optional[float] = None
    autopilot: Optional[Dict[str, Any]] = None
    morning_brief: Optional[Dict[str, Any]] = None
    summary_plain_zh: str = ""
    status: Optional[EngineAutopilotStatusResponse] = None


class EngineShadowDailyBriefResponse(FlexibleSchema):
    available: bool = True
    cache_hit: bool = False
    date_bjt: str
    generated_at: str
    stance: str
    stance_label_zh: str
    action_guide_zh: str
    fleet_summary: Dict[str, Any] = {}
    consensus_picks: List[Dict[str, Any]] = []
    top_opportunities: List[Dict[str, Any]] = []
    risk_exits: List[Dict[str, Any]] = []
    markdown: str = ""
    email_html: str = ""
    email_delivery: Dict[str, Any] = {}


class EngineShadowMonitorFeedResponse(FlexibleSchema):
    available: bool = True
    generated_at: str
    active_counts: Dict[str, int] = {}
    total_count: int = 0
    email_channel: Dict[str, Any] = {}
    headline_plain_zh: str = ""
    items: List[Dict[str, Any]] = []


class EngineOrthogonalTemplatesResponse(FlexibleSchema):
    count: int = 0
    generated_at: Optional[str] = None
    data_source: Optional[str] = None
    avg_abs_pairwise_corr: Optional[float] = None
    correlation_matrix: Dict[str, Dict[str, Optional[float]]] = {}
    high_correlation_pairs: List[Dict[str, Any]] = []
    combined_equal_weight_metrics: Dict[str, Any] = {}
    items: List[Dict[str, Any]] = []


class EngineValidateMatrixResponse(FlexibleSchema):
    strategy_count: int = 0
    pass_count: int = 0
    warn_count: int = 0
    reject_count: int = 0
    avg_abs_pairwise_corr: Optional[float] = None
    high_corr_threshold: float = 0.75
    high_correlation_pairs: List[Dict[str, Any]] = []
    correlation_matrix: Dict[str, Dict[str, Optional[float]]] = {}
    combined_equal_weight_metrics: Dict[str, Any] = {}
    strategies: List[Dict[str, Any]] = []
    source: str = "empirical_benchmark"


class EnginePortfolioTargetPreviewResponse(FlexibleSchema):
    """组合目标仓位预览：策略权重经过唯一约束链后的可执行权重与削减证据。"""

    as_of: str
    weights: List[Dict[str, Any]] = []
    cash_weight: float = 0.0
    gross_exposure: float = 0.0
    diagnostics: Optional[Dict[str, Any]] = None
    trading_unit: Optional[Dict[str, Any]] = None
    notes: List[str] = []
    inputs: Optional[Dict[str, Any]] = None
    #: 预览、回测与模拟下单共同接入的运行时子集；剩余约束差异见 consistency。
    execution: Optional[Dict[str, Any]] = None
    consistency: Optional[Dict[str, Any]] = None


class EngineReplayParityResponse(FlexibleSchema):
    deployment_id: int
    version_id: int
    name_zh: str
    kind: str
    window_start: str
    window_end: str
    trading_days: int
    parity_verdict: str
    max_nav_drift_bps: float
    final_nav_drift_bps: float
    allowed_drift_bps: float
    backtest_return_pct: float
    shadow_return_pct: float
    backtest_max_dd_pct: float
    shadow_max_dd_pct: float
    ledger_max_conservation_error: float
    backtest_trade_count: int
    shadow_filled_orders: int
    shadow_signals_count: int
    shadow_risk_stop_count: int
    backtest_overlay_stop_exits: int
    risk_overlay: Dict[str, Any] = {}
    daily_comparison: List[Dict[str, Any]] = []
    summary_plain_zh: str = ""


class EngineArenaAuditLogResponse(FlexibleSchema):
    count: int = 0
    counts_by_type: Dict[str, int] = {}
    guardrails: Dict[str, Any] = {}
    items: List[Dict[str, Any]] = []


class EngineArenaGovernanceResponse(FlexibleSchema):
    ok: bool = True
    dry_run: bool = False
    check_date: str
    trigger_source: str = "manual_admin"
    active_virtual_paper_count: int = 0
    max_active_cap: int = 10
    cooldown_days: int = 3
    max_corr_threshold: float = 0.75
    eliminated_count: int = 0
    promoted_count: int = 0
    cooldown_count: int = 0
    guardrail_blocked_count: int = 0
    eliminated: List[Dict[str, Any]] = []
    promoted: List[Dict[str, Any]] = []
    cooldown_ticks: List[Dict[str, Any]] = []
    guardrail_blocks: List[Dict[str, Any]] = []
    events: List[Dict[str, Any]] = []
    guardrails: Dict[str, Any] = {}
    summary_plain_zh: str = ""
