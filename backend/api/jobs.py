"""FastAPI router for asynchronous local research jobs (/api/jobs, D05 / F12 / A18)."""

from __future__ import annotations

from typing import Any, Dict, Optional
from fastapi import APIRouter, Body, Query, status

from jobs.runner import local_job_manager
from schemas.jobs import (
    JobCancelResponse,
    JobCreateRequest,
    JobListResponse,
    JobRecordResponse,
    JobSubmittedResponse,
    UniverseScanCreateRequest,
    UniverseScanRunListResponse,
    UniverseScanRunResponse,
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


@router.post(
    "/universe-scans",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=UniverseScanRunResponse,
    response_model_exclude_unset=True,
)
def create_universe_scan(payload: UniverseScanCreateRequest = Body(default_factory=UniverseScanCreateRequest)):
    """Create a durable full-watchlist/group scan and optionally start it."""
    from services.universe_scan import create_scan_run, start_scan

    run = create_scan_run(
        scope_type=payload.scope_type,
        scope_key=payload.scope_key,
        idempotency_key=payload.idempotency_key,
        explicit_limit=payload.explicit_limit,
        batch_size=payload.batch_size,
        max_workers=payload.max_workers,
    )
    if payload.start and not run.get("reused"):
        run = start_scan(run["run_id"])
    return run


@router.get("/universe-scans", response_model=UniverseScanRunListResponse, response_model_exclude_unset=True)
def list_universe_scans(limit: int = Query(default=20, ge=1, le=100)):
    from services.universe_scan import list_scan_runs

    return list_scan_runs(limit=limit)


@router.get("/universe-scans/{run_id}", response_model=UniverseScanRunResponse, response_model_exclude_unset=True)
def get_universe_scan(
    run_id: str,
    include_items: bool = Query(default=True),
    item_limit: int = Query(default=200, ge=1, le=1000),
    item_offset: int = Query(default=0, ge=0),
):
    from services.universe_scan import get_scan_run

    try:
        return get_scan_run(
            run_id,
            include_items=include_items,
            item_limit=item_limit,
            item_offset=item_offset,
        )
    except LookupError as exc:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail={"code": "SCAN_RUN_NOT_FOUND", "message": str(exc)}) from exc


@router.post(
    "/universe-scans/{run_id}/cancel",
    response_model=UniverseScanRunResponse,
    response_model_exclude_unset=True,
)
def cancel_universe_scan(run_id: str):
    from services.universe_scan import cancel_scan

    try:
        return cancel_scan(run_id)
    except LookupError as exc:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail={"code": "SCAN_RUN_NOT_FOUND", "message": str(exc)}) from exc


@router.post(
    "/universe-scans/{run_id}/retry",
    response_model=UniverseScanRunResponse,
    response_model_exclude_unset=True,
)
def retry_universe_scan(run_id: str):
    from services.universe_scan import retry_scan_failures

    try:
        return retry_scan_failures(run_id)
    except LookupError as exc:
        from fastapi import HTTPException

        raise HTTPException(status_code=404, detail={"code": "SCAN_RUN_NOT_FOUND", "message": str(exc)}) from exc
    except ValueError as exc:
        from fastapi import HTTPException

        raise HTTPException(status_code=409, detail={"code": "SCAN_RETRY_UNAVAILABLE", "message": str(exc)}) from exc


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
