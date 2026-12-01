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


class EngineIndicatorPreviewResponse(FlexibleSchema):
    symbol: str
    interval: str
    code_hash: str
    name_zh: str
    description_zh: str
    params: Dict[str, Any] = {}
    param_specs: List[Dict[str, Any]] = []
    bar_count: int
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


class EngineSignalOptimizeResponse(FlexibleSchema):
    signal_id: str
    name_zh: str
    universe_ref: str
    universe_label_zh: str
    symbols_evaluated: int
    primary_horizon: int
    is_fraction: float
    trials_evaluated: int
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
    last_summary_zh: Optional[str] = None


class EngineSubscriptionTestResponse(FlexibleSchema):
    subscription: Dict[str, Any] = {}
    universe_ref: str
    universe_label_zh: str
    symbols_scanned: int
    triggered_count: int
    triggers: List[Dict[str, Any]] = []
    summary_plain_zh: str


class EngineDeleteResponse(FlexibleSchema):
    deleted: bool
    id: int


class EnginePortfolioBacktestResponse(FlexibleSchema):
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


class EngineEvolutionRunResponse(FlexibleSchema):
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
    code_hash: str
    source_code_snapshot: str
    params: Dict[str, Any] = {}
    metrics_is: Optional[Dict[str, Any]] = None
    metrics_oos: Optional[Dict[str, Any]] = None
    metrics_holdout: Optional[Dict[str, Any]] = None
    metrics_full: Optional[Dict[str, Any]] = None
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

