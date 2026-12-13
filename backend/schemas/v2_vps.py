"""Pydantic v2 request & response schemas for QuantPilot AI 2.0 optional 2c / 2.5 GB VPS endpoints."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from schemas.common import FlexibleSchema
from vps.remote_worker import VpsHeartbeatState


class V2VpsQuotaLimits(FlexibleSchema):
    max_symbols: int = 100
    max_trials: int = 100
    max_estimated_peak_rss_mb: float = 1350.0
    min_available_ram_mb: float = 350.0
    worker_memory_max_mb: int = 1400
    api_memory_max_mb: int = 320
    total_ram_mb: int = 2560
    disallowed_job_types: List[str] = Field(default_factory=list)


class V2VpsStatusResponse(FlexibleSchema):
    state: VpsHeartbeatState = VpsHeartbeatState.UNCONFIGURED
    configured: bool = False
    can_dispatch: bool = False
    dispatch_paused: bool = True
    label_zh: str = "仅本机运行"
    message: str = "Optional 2c / 2.5 GB VPS plugin is not configured; all research runs locally."
    ui_noise_suppressed: bool = True
    endpoint_configured: bool = False
    available_ram_mb: Optional[float] = None
    rss_mb: Optional[float] = None
    ram_total_mb: float = 2560.0
    heartbeat_age_seconds: Optional[float] = None
    last_heartbeat_utc: Optional[str] = None
    active_job_id: Optional[str] = None
    queue_depth: int = 0
    live_execution_locked_off: bool = True
    bidirectional_sqlite_sync_allowed: bool = False
    checked_at_utc: str
    quota_limits: V2VpsQuotaLimits


class V2VpsWorkloadAdmitRequest(BaseModel):
    job_type: str = Field(..., min_length=1, max_length=64, description="Target VPS workload job type.")
    symbol_count: int = Field(..., ge=1, description="Number of symbols requested for remote execution.")
    lookback_years: int = Field(default=5, ge=1, le=50, description="Historical lookback window in years.")
    trial_count: int = Field(default=1, ge=1, description="Number of strategy trials or grid combinations.")
    available_ram_mb: Optional[float] = Field(
        default=None,
        ge=0.0,
        description="Optional reported VPS available RAM (MB); values < 350 pause dispatch.",
    )


class V2VpsAdmissionResponse(FlexibleSchema):
    admitted: bool = True
    target: str = "OPTIONAL_VPS_2C_2_5GB"
    job_type: str
    symbol_count: int
    lookback_years: int
    trial_count: int
    estimated_peak_rss_mb: float
    available_ram_mb: Optional[float] = None
    vps_state: VpsHeartbeatState = VpsHeartbeatState.HEALTHY
    dispatch_paused: bool = False
    live_execution_locked_off: bool = True
    quota_limits: V2VpsQuotaLimits


class V2FrozenBundleBuildRequest(BaseModel):
    strategy_snapshots: List[Dict[str, Any]] = Field(
        default_factory=list,
        description="Immutable strategy snapshots (L1 DSL AST or signed L2 refs); zero secrets or SQLite files.",
    )
    symbols: List[str] = Field(
        ...,
        min_length=1,
        description="Target symbols for one-way FrozenWorkerBundle push (hard limit <= 100 on 2c/2.5GB VPS).",
    )
    timeframe: str = Field(default="1d", min_length=1, max_length=16, description="Bar timeframe (e.g. 1d, 4h).")
    config: Dict[str, Any] = Field(
        default_factory=dict,
        description="Workload parameters (job_type, lookback_years, trial_count, cost_profile, etc.).",
    )


class V2FrozenBundleResponse(FlexibleSchema):
    schema_version: str = "qp.vps.bundle.v1"
    bundle_id: str
    bundle_sha256: str
    idempotency_key: str
    job_type: str
    timeframe: str
    symbols: List[str] = Field(default_factory=list)
    symbol_count: int
    strategy_snapshots: List[Dict[str, Any]] = Field(default_factory=list)
    workload_config: Dict[str, Any] = Field(default_factory=dict)
    data_compliance: Dict[str, Any] = Field(default_factory=dict)
    estimated_peak_rss_mb: float
    created_at_utc: str
    push_mode: str = "ONE_WAY_FROZEN_BUNDLE"
    contains_sqlite_files: bool = False
    contains_secrets: bool = False
    live_execution_locked_off: bool = True


__all__ = [
    "V2FrozenBundleBuildRequest",
    "V2FrozenBundleResponse",
    "V2VpsAdmissionResponse",
    "V2VpsQuotaLimits",
    "V2VpsStatusResponse",
    "V2VpsWorkloadAdmitRequest",
]
