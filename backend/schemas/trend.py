"""Authoritative OpenAPI response schemas for /api/trend/*."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from schemas.common import FlexibleSchema


class TrendAnalysisResponse(FlexibleSchema):
    symbol: str
    canonical_symbol: str
    name: Optional[str] = None
    market: str
    currency: Optional[str] = None
    market_timezone: Optional[str] = None
    requested_interval: str
    effective_interval: str
    interval_label: Optional[str] = None
    preset: str
    ma_trend_filter: bool
    degraded_interval_note: Optional[str] = None
    generated_at: str
    data_quality: Optional[Dict[str, Any]] = None
    chanlun: Dict[str, Any] = {}
    primary_stage: Optional[Dict[str, Any]] = None
    resonance: Optional[Dict[str, Any]] = None
    plan: Optional[Dict[str, Any]] = None
    replay: Optional[Dict[str, Any]] = None


class WatchlistTrendSummaryResponse(FlexibleSchema):
    scanned_at: str
    count: int
    new_alerts_count: int = 0
    unread_alerts_count: int = 0
    new_alerts: List[Dict[str, Any]] = []
    items: List[Dict[str, Any]] = []


class TrendAlertsListResponse(FlexibleSchema):
    unread_count: int = 0
    count: int = 0
    items: List[Dict[str, Any]] = []


class TrendAlertsMarkReadResponse(FlexibleSchema):
    updated: int
    unread_count: int


class PineScriptExportResponse(FlexibleSchema):
    symbol: str
    interval: str
    preset: str
    pine_version: str
    filename: str
    verdict: str
    direction: str
    levels: Dict[str, Optional[float]] = {}
    zhongshu_count: int = 0
    webhook_template: Dict[str, Any] = {}
    script: str
