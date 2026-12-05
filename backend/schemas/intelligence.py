"""Authoritative OpenAPI response schemas for /api/workbench/* and /api/intelligence/*."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Union
from schemas.common import FlexibleSchema


class WorkbenchPulseResponse(FlexibleSchema):
    as_of: Optional[str] = None
    cache_hit: Optional[bool] = None
    sessions: Optional[Union[List[Dict[str, Any]], Dict[str, Any]]] = None
    all_sessions: Optional[List[Dict[str, Any]]] = None
    vix_available: Optional[bool] = None
    vix_level: Optional[float] = None
    market_regime: Optional[str] = None
    markets: Any = None
    crypto_pulse: Optional[List[Dict[str, Any]]] = None
    macro: Optional[Dict[str, Any]] = None
    watchlist: Optional[Union[Dict[str, Any], List[Dict[str, Any]]]] = None
    movers: Optional[Union[Dict[str, Any], List[Dict[str, Any]]]] = None
    earnings_radar: Optional[Union[Dict[str, Any], List[Dict[str, Any]]]] = None


class WatchlistResponse(FlexibleSchema):
    items: List[Dict[str, Any]] = []
    count: int
    persisted: bool
    updated_at: Optional[str] = None


class WatchlistItemMutationResponse(FlexibleSchema):
    status: str
    item: Dict[str, Any]
    watchlist: WatchlistResponse


class WatchlistRemoveItemResponse(FlexibleSchema):
    status: str
    watchlist: WatchlistResponse


class WatchlistGroupsResponse(FlexibleSchema):
    groups: List[Dict[str, Any]] = []
    count: int
    persisted: bool
    updated_at: Optional[str] = None


class WatchlistGroupMutationResponse(FlexibleSchema):
    status: str
    group: Optional[Dict[str, Any]] = None
    groups: List[Dict[str, Any]] = []
    count: int
    persisted: Optional[bool] = None
    updated_at: Optional[str] = None


class WatchlistCatalogImportResponse(FlexibleSchema):
    status: str
    catalog_size: Optional[int] = None
    catalog_groups: Optional[int] = None
    added_symbols: int
    added_groups: int
    watchlist: WatchlistResponse
    groups: WatchlistGroupsResponse


class WatchlistImportPreviewResponse(FlexibleSchema):
    status: str
    dry_run: bool
    persisted: bool
    generated_at: str
    source_filename: Optional[str] = None
    source_sha256: str
    source_content_sha256: Optional[str] = None
    declared_source_sha256: Optional[str] = None
    hash_mode: Optional[str] = None
    source_metadata: Dict[str, Any] = {}
    batch_size: int
    batch_count: int
    batches: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {}
    will_add: int
    items: List[Dict[str, Any]] = []
    watchlist: Dict[str, Any] = {}
    groups: Dict[str, Any] = {}
    limits: Dict[str, Any] = {}
    warnings: List[str] = []
    issues: List[Dict[str, Any]] = []


class WatchlistImportRunResponse(FlexibleSchema):
    status: str
    run_id: str
    applied: bool
    persisted: bool
    data_changed: Optional[bool] = None
    actor: Optional[str] = None
    started_at: str
    finished_at: str
    duration_ms: float
    source_sha256: str
    source_content_sha256: Optional[str] = None
    declared_source_sha256: Optional[str] = None
    hash_mode: Optional[str] = None
    source_filename: Optional[str] = None
    source_metadata: Dict[str, Any] = {}
    batch_size: int
    batch_count: int
    batches: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {}
    will_add: int
    watchlist: Dict[str, Any] = {}
    groups: Dict[str, Any] = {}
    warnings: List[str] = []
    issues: List[Dict[str, Any]] = []
    record_key: Optional[str] = None
    runs_index_key: Optional[str] = None


class WatchlistImportRunsResponse(FlexibleSchema):
    runs: List[Dict[str, Any]] = []
    count: int
    limit: int
    total_recorded: int
    max_recorded: int
    updated_at: Optional[str] = None


class WatchlistImportRunDetailResponse(FlexibleSchema):
    run_id: str
    record: Dict[str, Any]
    persisted: bool


class MarketNewsResponse(FlexibleSchema):
    as_of: str
    scope: str
    symbol: Optional[str] = None
    quality_status: str
    sources_used: List[str] = []
    source_errors: List[Union[str, Dict[str, Any]]] = []
    cache_hit: bool
    count: int
    sentiment_summary: Dict[str, Any] = {}
    items: List[Dict[str, Any]] = []
    authorization_status: Optional[str] = None
    public_display_allowed: Optional[bool] = None
    source_authorization: Dict[str, Any] = {}
    authorization_notice_zh: Optional[str] = None


class EventAnalysisResponse(FlexibleSchema):
    event: Optional[Dict[str, Any]] = None
    event_fact: Optional[Dict[str, Any]] = None
    evidences: Optional[List[Dict[str, Any]]] = None
    deterministic_analysis: Optional[Dict[str, Any]] = None
    affected_assets: Optional[List[Dict[str, Any]]] = None
    ai_interpretation: Optional[Dict[str, Any]] = None
    generation_mode: Optional[str] = None
    cache_hit: Optional[bool] = None
    llm_configured: Optional[bool] = None
    llm_provider: Optional[str] = None
    llm_model: Optional[str] = None
    llm_status: Optional[str] = None
    llm_error: Optional[str] = None
    unavailable_metrics: Optional[List[str]] = None
    disclaimer: Optional[str] = None
    generated_at: Optional[str] = None


class DataSourceCatalogResponse(FlexibleSchema):
    as_of: str
    view_scope: Optional[str] = None
    private_sources_included: Optional[bool] = None
    summary_zh: str
    honesty_pledge_zh: str
    tiers: List[Dict[str, Any]] = []
    access_scopes: List[Dict[str, Any]] = []
    counts: Dict[str, Any] = {}
    sources: List[Dict[str, Any]] = []
    live_provider_health: Dict[str, Any] = {}


class ThemeMasterListResponse(FlexibleSchema):
    version: str
    count: int
    themes: List[Dict[str, Any]] = []
    overlap_warnings: List[Dict[str, Any]] = []


class ThemeRotationResponse(FlexibleSchema):
    as_of: str
    theme_version: str
    horizon: str
    horizon_label_zh: str
    benchmark_symbol: str
    benchmark_return_pct: Optional[float] = None
    plain_takeaway_zh: str
    honesty_note_zh: str
    themes: List[Dict[str, Any]] = []
    sectors: List[Dict[str, Any]] = []
    overlap_warnings: List[Dict[str, Any]] = []


class AnomalyRadarResponse(FlexibleSchema):
    as_of: str
    scanned_count: int
    evaluated_count: int
    notable_count: int
    research_state: str
    is_formal_signal: bool
    plain_summary_zh: str
    honesty_note_zh: str
    items: List[Dict[str, Any]] = []


class CompanyEventsResponse(FlexibleSchema):
    as_of: str
    symbol: str
    market: str
    cik: Optional[str] = None
    quality_status: str
    source_tier: str
    source_authorization_status: Optional[str] = None
    public_display_allowed: Optional[bool] = None
    plain_summary_zh: str
    themes: List[Dict[str, Any]] = []
    official_links: List[Dict[str, Any]] = []
    filings: List[Dict[str, Any]] = []
    insider_transactions: List[Dict[str, Any]] = []
    insider_reading_guide_zh: str
    analyst_consensus: Dict[str, Any] = {}


class IndustryKpiResponse(FlexibleSchema):
    as_of: str
    version: str
    count: int
    plain_summary_zh: str
    items: List[Dict[str, Any]] = []


class ShortOtcResponse(FlexibleSchema):
    as_of: str
    symbol: str
    market: str
    applicable: bool
    quality_status: str
    plain_summary_zh: str
    short_interest: Dict[str, Any] = {}
    short_sale_volume: Dict[str, Any] = {}
    weekly_ats: Dict[str, Any] = {}
    anti_misleading_warning_zh: str


class IntelligenceCandidateFactorsResponse(FlexibleSchema):
    count: int
    lifecycle_stage: str
    mutates_formal_scoring: bool
    plain_summary_zh: str
    factors: List[Dict[str, Any]] = []


