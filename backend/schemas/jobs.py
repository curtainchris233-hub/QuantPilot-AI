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
