"""FastAPI router for Versioned Local-Cloud Sync Protocol (/api/sync, S01-S03 / F17)."""

from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, Query, Request

from schemas.sync import (
    ExperimentSubmissionListResponse,
    ExperimentSubmitRequest,
    ExperimentSubmitResponse,
    SyncHandshakeRequest,
    SyncHandshakeResponse,
    SyncPullResponse,
    SyncPushRequest,
    SyncPushResponse,
)
from sync.service import (
    compute_handshake,
    get_experiment_submission,
    list_experiment_submissions,
    pull_sync_deltas,
    push_sync_object,
    submit_experiment_for_reverification,
)

router = APIRouter(prefix="/api/sync", tags=["Local-Cloud Sync"])


@router.post(
    "/handshake",
    response_model=SyncHandshakeResponse,
    response_model_exclude_unset=True,
)
def sync_handshake(request: Request, body: SyncHandshakeRequest):
    """Negotiate schema 1.1 compatibility, allowed sync scopes, readonly cloud objects, and degraded features."""
    return compute_handshake(
        client_version=body.client_version,
        schema_version=body.schema_version,
        runtime_mode=body.runtime_mode,
        viewer_role=getattr(request.state, "viewer_role", None),
    )


@router.get(
    "/pull",
    response_model=SyncPullResponse,
    response_model_exclude_unset=True,
)
def sync_pull(
    cursor: Optional[str] = Query(default="", description="Monotonic sequence cursor from previous pull"),
    types: Optional[str] = Query(default=None, description="Comma-separated object types to filter"),
    limit: int = Query(default=100, ge=1, le=500, description="Max delta records per page"),
):
    """Pull ordered incremental sync deltas after the given monotonic cursor."""
    return pull_sync_deltas(cursor=cursor, types=types, limit=limit)


@router.post(
    "/push",
    response_model=SyncPushResponse,
    response_model_exclude_unset=True,
)
def sync_push(body: SyncPushRequest):
    """Push a versioned syncable object with operation_id idempotency, 409 diff conflict, and 403 formal guard."""
    return push_sync_object(
        operation_id=body.operation_id,
        object_type=body.object_type,
        object_id=body.object_id,
        base_version=body.base_version,
        payload=body.payload,
    )


@router.post(
    "/experiments/submit",
    response_model=ExperimentSubmitResponse,
    response_model_exclude_unset=True,
)
def sync_submit_experiment(body: ExperimentSubmitRequest):
    """Submit a 15-field ExperimentManifest for independent cloud re-verification (client claims ignored)."""
    return submit_experiment_for_reverification(
        manifest=body.manifest,
        strategy_spec=body.strategy_spec,
        client_claimed_metrics=body.client_claimed_metrics,
    )


@router.get(
    "/experiments",
    response_model=ExperimentSubmissionListResponse,
    response_model_exclude_unset=True,
)
def sync_list_experiments(
    limit: int = Query(default=50, ge=1, le=200, description="Max experiment submissions returned"),
):
    """List recent ExperimentManifest submissions and independent cloud re-verification results."""
    return list_experiment_submissions(limit=limit)


@router.get(
    "/experiments/{submission_id}",
    response_model=ExperimentSubmitResponse,
    response_model_exclude_unset=True,
)
def sync_get_experiment(submission_id: str):
    """Fetch an individual experiment submission and its cloud parity report."""
    return get_experiment_submission(submission_id)
