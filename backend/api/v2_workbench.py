"""QuantPilot AI 2.0 Workbench, Local Search, Market Discovery, Data Manager & Local Task Router.

Exports ``router = APIRouter(prefix="/api/v2", tags=["v2-workbench"])``.
All endpoints are 100% offline-first and strictly avoid subjective 3D/6D blended scores.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from data_gateway.symbols import InvalidSymbolError
from schemas.v2 import (
    V2DataBackfillJobResponse,
    V2DataHealthResponse,
    V2DataHealthSummaryResponse,
    V2DataManagerOverviewResponse,
    V2JobCancelResponse,
    V2JobListResponse,
    V2MarketDiscoveryResponse,
    V2SearchResponse,
    V2TodayBriefResponse,
)
from schemas.v2_vps import (
    V2FrozenBundleBuildRequest,
    V2FrozenBundleResponse,
    V2VpsAdmissionResponse,
    V2VpsStatusResponse,
    V2VpsWorkloadAdmitRequest,
)
from services.v2_workbench_service import (
    V2WorkbenchService,
    get_v2_workbench_service,
)
from storage.local_market_store import InvalidSnapshotQueryError
from vps.remote_worker import (
    VpsQuotaExceededError,
    admit_vps_workload,
    build_frozen_worker_bundle,
    get_vps_status,
)

router = APIRouter(prefix="/api/v2", tags=["v2-workbench"])


class DataBackfillRequest(BaseModel):
    """Request body for queueing a local incremental backfill or gap-repair job."""

    symbols: List[str] = Field(
        default_factory=list,
        description="Optional list of symbols; omits to auto-select missing-gap or core symbols.",
    )
    market: Optional[str] = Field(
        default=None,
        description="Optional market scope filter (US, HK, CN, CRYPTO, ALL).",
    )
    timeframe: str = Field(
        default="1d",
        description="Target bar interval (e.g. 1d, 4h, 1h, 15m).",
    )
    lookback_days: int = Field(
        default=365,
        ge=1,
        le=3650,
        description="Requested lookback window in days.",
    )
    offline_mode: bool = Field(
        default=False,
        description="When true, queues the job as QUEUED_OFFLINE_WAITING_NETWORK with zero network I/O.",
    )
    mode: str = Field(
        default="incremental",
        description="Backfill mode: incremental | gap_repair | scan_inventory.",
    )
    idempotency_key: Optional[str] = Field(
        default=None,
        max_length=128,
        description="Optional idempotency key to deduplicate identical backfill submissions.",
    )


@router.get("/today/brief", response_model=V2TodayBriefResponse)
def get_today_brief(
    svc: V2WorkbenchService = Depends(get_v2_workbench_service),
) -> Dict[str, Any]:
    """Delta-First Morning Brief built strictly from local closed Parquet bars & SQLite WAL."""
    return svc.get_today_brief()


@router.get("/search", response_model=V2SearchResponse)
def search_v2_local(
    q: str = Query("", max_length=120, description="Offline local search query"),
    limit: int = Query(20, ge=1, le=50, description="Max matches per entity group"),
    svc: V2WorkbenchService = Depends(get_v2_workbench_service),
) -> Dict[str, Any]:
    """Fast offline global search (<=15ms) across symbols, 9 frontier themes, 6 families, hypotheses & commands."""
    return svc.search_global(q=q, limit=limit)


@router.get("/market/discovery", response_model=V2MarketDiscoveryResponse)
def get_market_discovery(
    market: Optional[str] = Query(None, description="Market filter: US | HK | CN | CRYPTO | ALL"),
    theme: Optional[str] = Query(None, description="Canonical frontier theme slug filter"),
    q: Optional[str] = Query(None, max_length=120, description="Symbol/name/sector search filter"),
    svc: V2WorkbenchService = Depends(get_v2_workbench_service),
) -> Dict[str, Any]:
    """Market heatmap, all 9 canonical frontier themes (is_discovery_only=True), and objective screener."""
    return svc.get_market_discovery(market=market, theme=theme, q=q)


@router.get("/data-health", response_model=V2DataHealthResponse)
def get_data_health(
    refresh: bool = False,
    svc: V2WorkbenchService = Depends(get_v2_workbench_service),
) -> V2DataHealthResponse:
    """Local data readiness. Only an explicit refresh waits for the scan."""
    return svc.data_health.read(refresh=refresh)


@router.get("/data-health/summary", response_model=V2DataHealthSummaryResponse)
def get_data_health_summary(
    svc: V2WorkbenchService = Depends(get_v2_workbench_service),
) -> V2DataHealthSummaryResponse:
    """Nonblocking summary of the same snapshot, without dataset details."""
    return svc.data_health.summary()


@router.get("/data-manager/overview", response_model=V2DataManagerOverviewResponse)
def get_data_manager_overview(
    svc: V2WorkbenchService = Depends(get_v2_workbench_service),
) -> Dict[str, Any]:
    """First-class Local Data Manager inventory (Parquet + SQLite WAL) and Tier 0/1 data contracts."""
    return svc.get_data_manager_overview()


@router.post(
    "/data-manager/backfill",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=V2DataBackfillJobResponse,
)
def enqueue_data_backfill(
    body: DataBackfillRequest,
    svc: V2WorkbenchService = Depends(get_v2_workbench_service),
) -> Dict[str, Any]:
    """Queue a local incremental backfill/scan job with safe offline deferral support."""
    try:
        return svc.enqueue_backfill_job(
            symbols=body.symbols,
            market=body.market,
            timeframe=body.timeframe,
            lookback_days=body.lookback_days,
            offline_mode=body.offline_mode,
            mode=body.mode,
            idempotency_key=body.idempotency_key,
        )
    except InvalidSymbolError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_SYMBOL", "message": str(exc)},
        ) from exc
    except InvalidSnapshotQueryError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_TIMEFRAME", "message": str(exc)},
        ) from exc
    except ValueError as exc:
        if str(exc) == "IDEMPOTENCY_KEY_CONFLICT":
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail={"code": "IDEMPOTENCY_KEY_CONFLICT", "message": "Idempotency key reused with different payload"},
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_BACKFILL_REQUEST", "message": str(exc)},
        ) from exc


@router.get("/jobs", response_model=V2JobListResponse)
def list_v2_jobs(
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by job status"),
    job_type: Optional[str] = Query(None, description="Filter by job type"),
    limit: int = Query(50, ge=1, le=200, description="Max jobs returned"),
    svc: V2WorkbenchService = Depends(get_v2_workbench_service),
) -> Dict[str, Any]:
    """List active and recent local background jobs ordered newest-first."""
    return svc.list_jobs(status=status_filter, job_type=job_type, limit=limit)


@router.post("/jobs/{job_id}/cancel", response_model=V2JobCancelResponse)
def cancel_v2_job(
    job_id: str,
    svc: V2WorkbenchService = Depends(get_v2_workbench_service),
) -> Dict[str, Any]:
    """Cancel an active, queued, or offline-deferred local background job cleanly."""
    try:
        return svc.cancel_job(job_id)
    except LookupError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "JOB_NOT_FOUND", "message": f"Job not found: {job_id}"},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "JOB_ALREADY_TERMINAL", "message": str(exc)},
        ) from exc


@router.get("/vps/status", response_model=V2VpsStatusResponse)
def get_v2_vps_status() -> Dict[str, Any]:
    """Return honest 7-state optional 2c / 2.5 GB VPS plugin status (UNCONFIGURED by default)."""
    return get_vps_status()


@router.post("/vps/bundle/build", response_model=V2FrozenBundleResponse)
def build_v2_vps_frozen_bundle(
    body: V2FrozenBundleBuildRequest,
) -> Dict[str, Any]:
    """Build a deterministic SHA-256 FrozenWorkerBundle after enforcing 2c / 2.5 GB VPS quota limits."""
    try:
        return build_frozen_worker_bundle(
            strategy_snapshots=body.strategy_snapshots,
            symbols=body.symbols,
            timeframe=body.timeframe,
            config=body.config,
        )
    except VpsQuotaExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=exc.to_http_detail(),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_FROZEN_BUNDLE", "message": str(exc)},
        ) from exc


@router.post("/vps/workload/admit", response_model=V2VpsAdmissionResponse)
def admit_v2_vps_workload(
    body: V2VpsWorkloadAdmitRequest,
) -> Dict[str, Any]:
    """Check whether a workload fits the optional 2c / 2.5 GB VPS quota; rejects oversized jobs with HTTP 422."""
    try:
        return admit_vps_workload(
            job_type=body.job_type,
            symbol_count=body.symbol_count,
            lookback_years=body.lookback_years,
            trial_count=body.trial_count,
            available_ram_mb=body.available_ram_mb,
        )
    except VpsQuotaExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=exc.to_http_detail(),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "INVALID_WORKLOAD_REQUEST", "message": str(exc)},
        ) from exc


__all__ = [
    "DataBackfillRequest",
    "V2FrozenBundleBuildRequest",
    "V2VpsWorkloadAdmitRequest",
    "router",
]
