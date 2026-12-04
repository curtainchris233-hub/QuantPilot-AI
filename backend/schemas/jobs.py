"""Authoritative OpenAPI 3.1 schemas for asynchronous local research jobs (/api/jobs, D05 / F12)."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field
from schemas.common import FlexibleSchema

JobTypeLiteral = Literal[
    "backtest",
    "parameter_sweep",
    "screener_scan",
    "ml_evaluate",
    "portfolio_backtest",
    "strategy_evolution",
]
JobStatusLiteral = Literal["QUEUED", "RUNNING", "SUCCEEDED", "FAILED", "CANCELLED"]


class JobCreateRequest(BaseModel):
    job_type: JobTypeLiteral
    payload: Dict[str, Any] = Field(default_factory=dict)
    idempotency_key: Optional[str] = None


class JobSubmittedResponse(FlexibleSchema):
    job_id: str
    job_type: JobTypeLiteral
    status: JobStatusLiteral
    stage: str
    progress_done: int
    progress_total: int
    frozen_input_sha256: str
    created_at_utc: str
    idempotency_key: Optional[str] = None


class JobRecordResponse(FlexibleSchema):
    job_id: str
    job_type: JobTypeLiteral
    status: JobStatusLiteral
    stage: str
    progress_done: int
    progress_total: int
    frozen_input_sha256: str
    created_at_utc: str
    idempotency_key: Optional[str] = None
    validation_verdict: Optional[str] = None
    started_at_utc: Optional[str] = None
    finished_at_utc: Optional[str] = None
    cancelled_at_utc: Optional[str] = None
    result: Optional[Dict[str, Any]] = None
    result_sha256: Optional[str] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None


class JobListResponse(FlexibleSchema):
    items: List[JobRecordResponse] = []
    total: int = 0
    count: int = 0


class JobCancelResponse(FlexibleSchema):
    job_id: str
    status: Literal["CANCELLED"]
    cancelled_at_utc: str


UniverseScanStatusLiteral = Literal[
    "QUEUED",
    "RUNNING",
    "SUCCEEDED",
    "PARTIAL",
    "FAILED",
    "CANCELLED",
]


class UniverseScanCreateRequest(BaseModel):
    scope_type: str = "all_watchlist"
    scope_key: str = "all"
    idempotency_key: Optional[str] = None
    explicit_limit: Optional[int] = Field(default=None, ge=1)
    batch_size: int = Field(default=40, ge=1, le=100)
    max_workers: int = Field(default=4, ge=1, le=8)
    start: bool = True


class UniverseScanItemResponse(FlexibleSchema):
    position: int
    source_symbol: str
    canonical_symbol: Optional[str] = None
    display_name: Optional[str] = None
    source_market: Optional[str] = None
    market: Optional[str] = None
    venue: Optional[str] = None
    instrument_type: Optional[str] = None
    currency: Optional[str] = None
    timezone: Optional[str] = None
    group_name: Optional[str] = None
    pinned: bool = False
    status: str
    attempts: int = 0
    identity_status: Optional[str] = None
    identity_reason: Optional[str] = None
    quote_status: Optional[str] = None
    quote_source: Optional[str] = None
    quote_time: Optional[str] = None
    quote_quality: Optional[str] = None
    history_status: Optional[str] = None
    history_source: Optional[str] = None
    history_bar_count: Optional[int] = None
    history_expected_bars: Optional[int] = None
    history_sufficient: Optional[bool] = None
    simulation_eligible: Optional[bool] = None
    latency_ms: Optional[float] = None
    error_code: Optional[str] = None
    error_detail: Optional[str] = None
    detail: Dict[str, Any] = {}
    updated_at: Optional[str] = None


class UniverseScanRunResponse(FlexibleSchema):
    run_id: str
    idempotency_key: Optional[str] = None
    scope_type: str
    scope_key: str
    status: UniverseScanStatusLiteral
    stage: str
    total_count: int
    processed_count: int
    success_count: int
    partial_count: int
    failed_count: int
    unsupported_count: int
    permission_missing_count: int
    unresolved_count: int
    pending_count: int
    explicit_limit: Optional[int] = None
    truncated: bool = False
    batch_size: int
    max_workers: int
    source_digest: Optional[str] = None
    summary: Dict[str, Any] = {}
    definition: Optional[Dict[str, Any]] = None
    last_error: Optional[str] = None
    created_at: Optional[str] = None
    started_at: Optional[str] = None
    heartbeat_at: Optional[str] = None
    finished_at: Optional[str] = None
    cancel_requested_at: Optional[str] = None
    reused: Optional[bool] = None
    items: List[UniverseScanItemResponse] = []
    items_total: Optional[int] = None


class UniverseScanRunListResponse(FlexibleSchema):
    items: List[UniverseScanRunResponse] = []
    total: int = 0
