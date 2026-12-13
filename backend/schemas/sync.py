"""Authoritative OpenAPI 3.1 request and response schemas for /api/sync/* (S01-S03 / F17)."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional
from pydantic import Field
from config import settings
from schemas.common import FlexibleSchema


class SyncHandshakeRequest(FlexibleSchema):
    client_version: str = Field(default=settings.APP_VERSION, min_length=1, max_length=64)
    schema_version: str = Field(default="1.1", min_length=1, max_length=32)
    runtime_mode: Optional[str] = Field(default=None, max_length=32)
    client_id: Optional[str] = Field(default=None, max_length=128)


class SyncHandshakeResponse(FlexibleSchema):
    compatible: bool
    min_client_version: str
    server_version: str
    schema_version: str
    client_version: str
    session_scope: str
    allowed_sync_objects: List[str]
    readonly_cloud_objects: List[str]
    degraded_features: List[str] = []


class SyncDeltaItem(FlexibleSchema):
    seq: int
    operation_id: str
    object_type: str
    object_id: str
    version: int
    payload: Dict[str, Any]
    payload_sha256: str
    updated_at_utc: str


class SyncPullResponse(FlexibleSchema):
    next_cursor: str
    server_time_utc: str
    items: List[SyncDeltaItem] = []
    has_more: bool = False
    count: int = 0


class SyncPushRequest(FlexibleSchema):
    operation_id: str = Field(..., min_length=1, max_length=128)
    object_type: str = Field(..., min_length=1, max_length=64)
    object_id: str = Field(..., min_length=1, max_length=128)
    base_version: int = Field(..., ge=0)
    payload: Dict[str, Any] = Field(default_factory=dict)


class SyncPushResponse(FlexibleSchema):
    status: str = "APPLIED"
    operation_id: str
    object_type: str
    object_id: str
    version: int
    cloud_version: int
    cursor: str
    idempotent_replay: bool = False
    payload: Dict[str, Any]
    payload_sha256: str
    updated_at_utc: str


class SyncVersionConflictDetail(FlexibleSchema):
    code: Literal["SYNC_VERSION_CONFLICT"] = "SYNC_VERSION_CONFLICT"
    object_type: str
    object_id: str
    local_draft: Dict[str, Any]
    cloud_draft: Optional[Dict[str, Any]] = None
    cloud_version: int
    base_version: int


class ExperimentManifest(FlexibleSchema):
    """Canonical 15-field reproducible ExperimentManifest (Manual v1.1 §7.2 & Contract 4)."""

    schema_version: Any
    experiment_id: str = Field(..., min_length=1, max_length=128)
    strategy_version_id: str = Field(..., min_length=1, max_length=128)
    engine_commit: str = Field(..., min_length=1, max_length=64)
    instrument_id: str = Field(..., min_length=1, max_length=128)
    timeframe: str = Field(..., min_length=1, max_length=24)
    snapshot_id: str = Field(..., min_length=1, max_length=128)
    snapshot_sha256: str = Field(..., min_length=1, max_length=128)
    calendar_version: str = Field(..., min_length=1, max_length=64)
    execution_model_version: str = Field(..., min_length=1, max_length=64)
    parameters_sha256: str = Field(..., min_length=1, max_length=128)
    trial_batch_id: str = Field(..., min_length=1, max_length=128)
    result_sha256: str = Field(..., min_length=1, max_length=128)
    status: str = Field(..., min_length=1, max_length=64)
    created_at_utc: str = Field(..., min_length=1, max_length=64)


class ExperimentSubmitRequest(FlexibleSchema):
    manifest: Dict[str, Any]
    strategy_spec: Dict[str, Any] = Field(default_factory=dict)
    client_claimed_metrics: Optional[Dict[str, Any]] = None


class ExperimentSubmitResponse(FlexibleSchema):
    submission_id: str
    experiment_id: str
    verification_status: Literal[
        "REVERIFIED_MATCH",
        "REVERIFIED_DRIFT",
        "REJECTED_UNREPRODUCIBLE",
    ]
    manifest_sha256: str
    client_result_sha256: str
    cloud_result_sha256: Optional[str] = None
    approved_live: bool = False
    client_claims_ignored: bool = True
    parity_report: Dict[str, Any] = Field(default_factory=dict)
    created_at_utc: str


class ExperimentSubmissionListResponse(FlexibleSchema):
    items: List[ExperimentSubmitResponse] = []
    count: int = 0
