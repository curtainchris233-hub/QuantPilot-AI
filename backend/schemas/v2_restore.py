"""Pydantic v2 request and response schemas for QuantPilot AI 2.0 A34 backup & restore dry-run APIs."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from schemas.common import FlexibleSchema


class V2LedgerAuditFinding(FlexibleSchema):
    level: str
    invariant: str
    code: str
    message: str
    scope: Optional[str] = None
    deployment_id: Optional[Any] = None


class V2RestoreGateResult(FlexibleSchema):
    gate: str
    title: str
    status: str
    code: Optional[str] = None
    message: str
    details: Dict[str, Any] = Field(default_factory=dict)


class V2BackupItem(FlexibleSchema):
    backup_id: str
    filename: str
    sha256: str
    size_bytes: int
    created_at_utc: str
    has_sha256_sidecar: bool = True


class V2BackupCreateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    label: str = Field(default="manual", max_length=32)


class V2BackupCreateResponse(FlexibleSchema):
    status: str = "CREATED"
    backup_id: str
    filename: str
    label: str = "manual"
    sha256: str
    size_bytes: int
    created_at_utc: str
    audit_ok: bool
    audit_fail_count: int = 0
    audit_warn_count: int = 0
    has_sha256_sidecar: bool = True
    live_execution_locked_off: bool = True


class V2BackupListResponse(FlexibleSchema):
    count: int = 0
    backups: List[V2BackupItem] = Field(default_factory=list)
    live_execution_locked_off: bool = True


class V2RestoreDryRunRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    backup_filename: Optional[str] = Field(
        default=None,
        description="Safe .db filename inside the local backups directory (path traversal forbidden).",
    )
    base64_db_bytes: Optional[str] = Field(
        default=None,
        description="Base64-encoded SQLite database bytes for sandbox restore dry-run.",
    )
    expected_sha256: Optional[str] = Field(
        default=None,
        description="Optional expected 64-char hex SHA-256 digest for Gate 1 verification.",
    )


class V2RestoreDryRunResponse(FlexibleSchema):
    ok: bool
    can_hot_swap: bool
    failure_code: Optional[str] = None
    failure_message: Optional[str] = None
    source_kind: str
    candidate_name: str
    sha256: Optional[str] = None
    expected_sha256: Optional[str] = None
    size_bytes: int = 0
    schema_version: Optional[int] = None
    detected_tables: List[str] = Field(default_factory=list)
    gates: List[V2RestoreGateResult] = Field(default_factory=list)
    failures: List[V2LedgerAuditFinding] = Field(default_factory=list)
    warnings: List[V2LedgerAuditFinding] = Field(default_factory=list)
    audit_summary: Dict[str, Any] = Field(default_factory=dict)
    checked_at_utc: str
    live_db_touched: bool = False
    live_execution_locked_off: bool = True


__all__ = [
    "V2BackupCreateRequest",
    "V2BackupCreateResponse",
    "V2BackupItem",
    "V2BackupListResponse",
    "V2LedgerAuditFinding",
    "V2RestoreDryRunRequest",
    "V2RestoreDryRunResponse",
    "V2RestoreGateResult",
]
