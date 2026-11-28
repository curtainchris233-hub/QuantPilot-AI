"""Authoritative OpenAPI response schemas for /api/alerts/*."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from schemas.common import FlexibleSchema


class PriceAlertItem(FlexibleSchema):
    id: int
    symbol: str
    market: Optional[str] = None
    target_type: str
    condition: str
    target_price: Optional[float] = None
    sma_period: Optional[int] = None
    note: Optional[str] = None
    active: bool = True
    notify_webhook: Optional[bool] = None
    last_side: Optional[str] = None
    triggered_at: Optional[str] = None
    triggered_price: Optional[float] = None
    triggered_reference: Optional[float] = None
    expires_at: Optional[str] = None
    current_price: Optional[float] = None
    current_sma: Optional[float] = None
    distance_pct: Optional[float] = None
    created_at: Optional[str] = None


class PriceAlertsListResponse(FlexibleSchema):
    items: List[PriceAlertItem] = []
    count: int
    active_count: int = 0
    triggered_count: int = 0


class PriceAlertMutationResponse(FlexibleSchema):
    status: str
    alert: PriceAlertItem


class PriceAlertDeleteResponse(FlexibleSchema):
    status: str
    id: int


class PriceAlertsCheckResponse(FlexibleSchema):
    checked: int
    expired: int = 0
    triggered_count: int = 0
    triggered: List[PriceAlertItem] = []
    webhook_dispatches: List[Dict[str, Any]] = []
    checked_at: str
