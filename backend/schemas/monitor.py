"""Authoritative OpenAPI response schemas for /api/monitor/*."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Union
from schemas.common import FlexibleSchema


class MonitorEventsListResponse(FlexibleSchema):
    total: int
    active_counts: Dict[str, int] = {}
    items: List[Dict[str, Any]] = []


class MonitorScanResponse(FlexibleSchema):
    job_run_id: Optional[int] = None
    status: str
    total_universe_count: int = 0
    skipped_closed_count: int = 0
    scanned_count: int = 0
    evaluated_count: int = 0
    data_outage: bool = False
    coverage_status: Optional[str] = None
    coverage_summary_zh: Optional[str] = None
    stale_symbols: List[str] = []
    events_count: int = 0
    events: List[Dict[str, Any]] = []
    invalidated_count: int = 0
    invalidated: List[Dict[str, Any]] = []


class UnifiedDeliveriesListResponse(FlexibleSchema):
    total: int
    items: List[Dict[str, Any]] = []


class UnifiedNotifyDispatchResponse(FlexibleSchema):
    event_id: str
    event_category: str
    level: str
    symbol: str
    sent_count: int = 0
    deduped_count: int = 0
    failed_count: int = 0
    unconfigured_count: int = 0
    results: List[Dict[str, Any]] = []


class MonitorReliabilityStatusResponse(FlexibleSchema):
    monitor_enabled: bool
    monitor_interval_seconds: int
    data_cache_ttl_minutes: int
    interval_decoupled_from_cache: bool
    scheduler_running: bool
    active_leases: List[Dict[str, Any]] = []
    active_signal_counts: Dict[str, int] = {}
    latency_sla: Dict[str, Any] = {}
    jobs: Union[List[Dict[str, Any]], Dict[str, Any]] = []
    channels: Union[Dict[str, Any], List[Dict[str, Any]]] = {}
    recent_deliveries: List[Dict[str, Any]] = []
    as_of: str

