"""Authoritative OpenAPI response schemas for /api/workbench/* and /api/intelligence/*."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Union
from schemas.common import FlexibleSchema


class WorkbenchPulseResponse(FlexibleSchema):
    as_of: Optional[str] = None
    sessions: Optional[Union[List[Dict[str, Any]], Dict[str, Any]]] = None
    markets: Any = None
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

