"""OpenAPI response contracts for unified securities search and coverage."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from schemas.common import FlexibleSchema


class SecuritySearchItem(FlexibleSchema):
    symbol: str
    identity_key: str
    canonical_symbol: str
    source_code: Optional[str] = None
    source_codes: List[str] = []
    name: str
    names: List[str] = []
    display_name: Optional[str] = None
    market_code: str
    market: str
    market_label_zh: str
    internal_market: Optional[str] = None
    venue: Optional[str] = None
    exchange: Optional[str] = None
    currency: Optional[str] = None
    timezone: Optional[str] = None
    instrument_type: str
    support_status: str
    support_reason_zh: Optional[str] = None
    reason_zh: Optional[str] = None
    supported: bool
    directory_included: bool
    directory_groups: List[str] = []
    catalog_source: Optional[str] = None
    catalog_origins: List[str] = []
    source_market: Optional[str] = None
    source_markets: List[str] = []
    quote_route_eligible: bool
    quote_route_reason_zh: Optional[str] = None
    analysis_route_eligible: bool
    analysis_route_reason_zh: Optional[str] = None
    simulation_route_eligible: bool
    simulation_route_reason_zh: Optional[str] = None
    relevance: Optional[int] = None
    matched_fields: List[str] = []
    coverage_note_zh: Optional[str] = None


class SecuritySearchResponse(FlexibleSchema):
    query: str
    normalized_query: str
    market_filter: Optional[str] = None
    scope: str
    catalog_source: str
    catalog_persisted: bool
    catalog_updated_at: Optional[str] = None
    catalog_count: int
    catalog_available: bool
    catalog_error: Optional[str] = None
    warnings: List[str] = []
    count: int
    total: int
    total_matches: int
    limit: int
    include_unsupported: bool
    coverage_evaluated: bool
    quote_requests_issued: int
    bar_requests_issued: int
    items: List[SecuritySearchItem] = []
    as_of: str
    duration_ms: float


class CoverageLevelSummary(FlexibleSchema):
    level: str
    label_zh: str
    definition_zh: str
    numerator: int
    denominator: int
    eligible_numerator: int
    eligible_denominator: int
    coverage_pct: Optional[float] = None
    eligible_coverage_pct: Optional[float] = None
    exclusion_counts: Dict[str, int] = {}
    source_numerator: int = 0
    source_denominator: int = 0
    source_eligible_numerator: int = 0
    source_eligible_denominator: int = 0
    source_coverage_pct: Optional[float] = None
    source_eligible_coverage_pct: Optional[float] = None
    source_exclusion_counts: Dict[str, int] = {}


class CoverageMarketSection(FlexibleSchema):
    market_code: str
    market_label_zh: str
    catalog_count: int
    source_identity_count: int = 0
    additional_catalog_count: int = 0
    source_market_counts: Dict[str, int] = {}
    levels: Dict[str, CoverageLevelSummary]


class SecurityCoverageResponse(FlexibleSchema):
    as_of: str
    scope: str
    catalog_source: str
    catalog_persisted: bool
    catalog_updated_at: Optional[str] = None
    market_filter: Optional[str] = None
    catalog_count: int
    source_identity_count: int = 0
    additional_catalog_count: int = 0
    levels: Dict[str, CoverageLevelSummary]
    by_market: Dict[str, CoverageMarketSection]
    definitions_zh: Dict[str, str] = {}
    source_status: List[Dict[str, Any]] = []
    source_errors: List[Dict[str, Any]] = []
    quote_requests_issued: int
    bar_requests_issued: int
    items_included: bool
    item_count: int
    items_returned: int
    limit: int
    items: List[Dict[str, Any]] = []
    duration_ms: float
