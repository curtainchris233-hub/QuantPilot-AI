"""Authoritative OpenAPI response schemas for /api/screener/*."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from schemas.common import FlexibleSchema


class ScreenerUniverseResponse(FlexibleSchema):
    symbols: List[str] = []
    count: int
    markets: List[Dict[str, Any]] = []
    themes: List[Dict[str, Any]] = []
    watchlist_total: Optional[int] = None
    watchlist_groups: List[Dict[str, Any]] = []
    capabilities: List[Dict[str, Any]] = []


class ScreenerItemSchema(FlexibleSchema):
    symbol: str
    name: Optional[str] = None
    market: Optional[str] = None
    asset_class: Optional[str] = None
    currency: Optional[str] = None
    price: Optional[float] = None
    change_percent: Optional[float] = None
    investment_score: float
    timing_score: float
    risk_score: float
    composite_score: float
    market_cap: Optional[float] = None
    pe_ratio: Optional[float] = None
    pb_ratio: Optional[float] = None
    valuation_applicable: Optional[bool] = None
    quality_status: Optional[str] = None
    summary_note: Optional[str] = None
    inputs_complete: Optional[bool] = None
    formal_rank_eligible: Optional[bool] = None
    analysis_status: Optional[str] = None
    analysis_status_reason_zh: Optional[str] = None
    financial_inputs_measured: Optional[int] = None
    financial_inputs_expected: Optional[int] = None
    financial_coverage_pct: Optional[float] = None
    financial_coverage_status: Optional[str] = None
    missing_financial_inputs: List[str] = []
    investment_unavailable_inputs: List[str] = []
    investment_unavailable_input_labels_zh: List[str] = []
    risk_unavailable_inputs: List[str] = []
    risk_unavailable_input_labels_zh: List[str] = []
    not_applicable_inputs: List[str] = []
    not_applicable_input_labels_zh: List[str] = []
    risk_not_applicable_inputs: List[str] = []
    risk_not_applicable_input_labels_zh: List[str] = []
    pe_ttm_status: Optional[str] = None
    pe_ttm_label_zh: Optional[str] = None
    next_earnings_days: Optional[int] = None


class ScreenerNearMissSchema(FlexibleSchema):
    symbol: str
    name: Optional[str] = None
    composite_score: Optional[float] = None
    failed_reasons: Optional[List[str]] = None


class ScreenerScanResponse(FlexibleSchema):
    status: str
    coverage_status: str
    pool: Dict[str, Any] = {}
    total_scanned: int
    evaluated_count: int
    failed_count: int
    partial_fundamentals_count: Optional[int] = None
    degraded_inputs_count: Optional[int] = None
    complete_analysis_count: Optional[int] = None
    partial_analysis_count: Optional[int] = None
    financial_complete_count: Optional[int] = None
    financial_partial_count: Optional[int] = None
    financial_na_count: Optional[int] = None
    analysis_coverage: Dict[str, Any] = {}
    matches_count: int
    excluded: Dict[str, int] = {}
    score_formula: Dict[str, Any] = {}
    filters_applied: Dict[str, Any] = {}
    errors: List[Dict[str, Any]] = []
    items: List[ScreenerItemSchema] = []
    all_items: List[ScreenerItemSchema] = []
    near_misses: List[ScreenerNearMissSchema] = []
    score_note: Optional[str] = None
    as_of: str
