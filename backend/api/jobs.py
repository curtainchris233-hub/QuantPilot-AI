"""FastAPI router for asynchronous local research jobs (/api/jobs, D05 / F12 / A18)."""

from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, Query, status

from jobs.runner import local_job_manager
from schemas.jobs import (
    JobCancelResponse,
    JobCreateRequest,
    JobListResponse,
    JobRecordResponse,
    JobSubmittedResponse,
)

router = APIRouter(prefix="/api/jobs", tags=["Local Research Jobs"])


@router.post(
    "",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=JobSubmittedResponse,
    response_model_exclude_unset=True,
)
def submit_local_research_job(body: JobCreateRequest):
    """Enqueue an asynchronous local research job (backtest, parameter_sweep, screener_scan, ml_evaluate)."""
    return local_job_manager.submit_job(
        job_type=body.job_type,
        payload=body.payload,
        idempotency_key=body.idempotency_key,
    )


@router.get(
    "",
    response_model=JobListResponse,
    response_model_exclude_unset=True,
)
def list_local_research_jobs(
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by job status"),
    job_type: Optional[str] = Query(None, description="Filter by job_type"),
    limit: int = Query(50, ge=1, le=200, description="Max jobs returned"),
):
    """List local research jobs ordered newest-first."""
    return local_job_manager.list_jobs(status=status_filter, job_type=job_type, limit=limit)


@router.get(
    "/{job_id}",
    response_model=JobRecordResponse,
    response_model_exclude_unset=True,
)
def get_local_research_job(job_id: str):
    """Retrieve status, honest x/y progress, validation_verdict, and result for a local research job."""
    return local_job_manager.get_job(job_id)


@router.post(
    "/{job_id}/cancel",
    response_model=JobCancelResponse,
    response_model_exclude_unset=True,
)
def cancel_local_research_job(job_id: str):
    """Cooperatively cancel an in-flight local research job without committing partial results."""
    return local_job_manager.cancel_job(job_id)
