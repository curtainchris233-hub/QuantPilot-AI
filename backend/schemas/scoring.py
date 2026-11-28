"""Authoritative OpenAPI response schemas for /api/scoring/*."""

from __future__ import annotations

from typing import Any, Dict, Optional
from schemas.common import FlexibleSchema


class ScoreResultResponse(FlexibleSchema):
    symbol: str
    canonical_symbol: Optional[str] = None
    name: Optional[str] = None
    market: Optional[str] = None
    currency: Optional[str] = None
    market_timezone: Optional[str] = None
    date: Optional[str] = None
    price: Optional[float] = None
    change_percent: Optional[float] = None
    price_as_of: Optional[str] = None
    investment_score: float
    timing_score: float
    risk_score: float
    composite_score: float
    breakdown: Optional[Dict[str, Any]] = None
    provenance: Optional[Dict[str, Any]] = None
    consensus: Optional[Dict[str, Any]] = None
    valuation_digestion: Optional[Dict[str, Any]] = None
    fundamentals_summary: Optional[Dict[str, Any]] = None
    indicators_summary: Optional[Dict[str, Any]] = None
    adapters: Optional[Dict[str, Any]] = None
    data_quality: Optional[Dict[str, Any]] = None
    calculation_trace: Optional[Dict[str, Any]] = None


class ScoreHistoryItem(FlexibleSchema):
    id: int
    symbol: str
    date: Optional[str] = None
    investment_score: Optional[float] = None
    timing_score: Optional[float] = None
    risk_score: Optional[float] = None
    composite_score: Optional[float] = None
    created_at: Optional[str] = None
