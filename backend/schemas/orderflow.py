"""Authoritative OpenAPI response schemas for /api/orderflow/*."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from schemas.common import FlexibleSchema


class OrderflowAnalysisResponse(FlexibleSchema):
    symbol: str
    canonical_symbol: str
    market: str
    currency: Optional[str] = None
    requested_interval: str
    effective_interval: str
    anchor: Optional[str] = None
    delta_source: Optional[str] = None
    delta_source_badge_zh: Optional[str] = None
    summary: Optional[Dict[str, Any]] = None
    series: Optional[List[Dict[str, Any]]] = None
    leg_profile: Optional[Dict[str, Any]] = None
    generated_at: str
