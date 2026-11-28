"""Authoritative OpenAPI response schemas for /api/reports/*."""

from __future__ import annotations

from typing import Any, Dict, List, Optional
from schemas.common import FlexibleSchema


class DailyReportsListResponse(FlexibleSchema):
    total: int
    limit: int
    offset: int
    items: List[Dict[str, Any]] = []


class DailyReportDeliveriesResponse(FlexibleSchema):
    items: List[Dict[str, Any]] = []


class DailyReportDetailResponse(FlexibleSchema):
    id: int
    date: str
    l1_count: int = 0
    l2_count: int = 0
    l3_count: int = 0
    calendar_mode: Optional[str] = None
    generated_at: Optional[str] = None
    markdown: Optional[str] = None
    html: Optional[str] = None
    text: Optional[str] = None
    report: Optional[Dict[str, Any]] = None
    market_overview: Optional[Dict[str, Any]] = None
    deliveries: List[Dict[str, Any]] = []


class DailyReportGenerateResponse(FlexibleSchema):
    status: str
    delivery_stage: str
    delivery_stage_label_zh: str
    id: Optional[int] = None
    date: str
    date_bjt: Optional[str] = None
    generated_at: Optional[str] = None
    calendar_mode: Optional[str] = None
    subject: Optional[str] = None
    market_overview: Optional[Dict[str, Any]] = None
    l1_count: int = 0
    l2_count: int = 0
    l3_count: int = 0
    markdown: Optional[str] = None
    html: Optional[str] = None


class DailyReportSendResponse(FlexibleSchema):
    report_date: str
    brief_id: Optional[int] = None
    kind: str
    subject: Optional[str] = None
    ok: bool
    sent_count: int = 0
    deduped_count: int = 0
    failed_count: int = 0
    unconfigured_count: int = 0
    results: List[Dict[str, Any]] = []
