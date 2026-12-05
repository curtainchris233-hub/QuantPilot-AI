"""Authoritative OpenAPI response schemas for /api/settings/* including authority scopes & ReachabilityProbe."""

from __future__ import annotations

from typing import Any, Dict, List, Literal, Optional, Union
from schemas.common import FlexibleSchema

SettingScopeType = Union[
    Literal["LOCAL_AUTHORITATIVE", "CLOUD_AUTHORITATIVE", "SYNCABLE"],
    str,
]
ReachabilityStatusType = Union[
    Literal["REACHABLE", "OK", "DEGRADED_DB", "DEGRADED", "OFFLINE"],
    str,
]


class AdapterInfoSchema(FlexibleSchema):
    available: Optional[bool] = None
    mode: Optional[str] = None
    path: Optional[str] = None


class AdaptersStatusResponse(FlexibleSchema):
    checked_at: str
    adapters: Dict[str, AdapterInfoSchema] = {}


class SubsystemV2ItemSchema(FlexibleSchema):
    key: str
    status: str
    label_zh: str
    last_success_at: Optional[str] = None
    freshness_seconds: Optional[float] = None
    data_freshness: Optional[str] = None
    error: Optional[str] = None
    next_action_zh: Optional[str] = None
    blocks_operations: bool = False
    details: Dict[str, Any] = {}


class SubsystemsV2MatrixSchema(FlexibleSchema):
    auth: SubsystemV2ItemSchema
    local_engine: SubsystemV2ItemSchema
    data_feeds: SubsystemV2ItemSchema
    cloud_api: SubsystemV2ItemSchema
    background_scan: SubsystemV2ItemSchema
    daily_report_scheduler: SubsystemV2ItemSchema
    notification_channels: SubsystemV2ItemSchema
    broker_execution: SubsystemV2ItemSchema
    database: SubsystemV2ItemSchema


class SystemHealthResponse(FlexibleSchema):
    app_name: str
    version: str
    environment: str
    runtime_mode: Optional[str] = None
    database_connected: Optional[bool] = None
    database_error: Optional[str] = None
    database_url_masked: str
    persistence_backend: str
    cache_type: str
    redis_configured: bool
    redis_connected: Optional[bool] = None
    redis_error: Optional[str] = None
    cache_stats: Dict[str, Any] = {}
    resilience: Dict[str, Any] = {}
    auth_context: Dict[str, Any] = {}
    subsystems: Dict[str, Any] = {}
    subsystems_v2: Optional[SubsystemsV2MatrixSchema] = None
    probe_latency_ms: float
    status: str
    checked_at: str
    probe_mode: Optional[str] = None
    verification_state: Optional[str] = None
    health_source: Optional[str] = None
    snapshot_age_seconds: Optional[float] = None
    served_at: Optional[str] = None
    cached_observed_at: Optional[str] = None


class DiagnosticsExportResponse(FlexibleSchema):
    schema_version: str = "1.0"
    exported_at_utc: str
    app_name: str
    version: str
    app_version: Optional[str] = None
    environment: str
    runtime_mode: str
    status: str
    redaction_applied: bool = True
    correlation: Dict[str, Any] = {}
    otel: Dict[str, Any] = {}
    auth_context: Dict[str, Any] = {}
    subsystems_v2: Optional[SubsystemsV2MatrixSchema] = None
    subsystems: Dict[str, Any] = {}
    database: Dict[str, Any] = {}
    cache: Dict[str, Any] = {}
    metrics: Dict[str, Any] = {}
    telemetry: Dict[str, Any] = {}
    worker_summary: Dict[str, Any] = {}
    oms_summary: Dict[str, Any] = {}
    recent_events: List[Dict[str, Any]] = []


class ReachabilityStageOkSchema(FlexibleSchema):
    ok: bool


class ReachabilityStageTimedSchema(FlexibleSchema):
    ok: bool
    latency_ms: Optional[float] = None


class ReachabilityStagesSchema(FlexibleSchema):
    api_process: ReachabilityStageOkSchema
    database: ReachabilityStageTimedSchema
    cache: ReachabilityStageTimedSchema


class ReachabilityStagesMsSchema(FlexibleSchema):
    db_ping_ms: Optional[float] = None
    cache_probe_ms: Optional[float] = None
    total_backend_ms: float


class ReachabilityProbeResponse(FlexibleSchema):
    status: ReachabilityStatusType
    version: str
    runtime_mode: Optional[str] = None
    access_tier: Optional[str] = None
    gateway_auth_enabled: bool
    viewer_role: str
    stages: ReachabilityStagesSchema
    stages_ms: Optional[ReachabilityStagesMsSchema] = None
    total_latency_ms: float
    capabilities: Optional[Dict[str, Any]] = None
    checked_at: str
    server_time_utc: Optional[str] = None


class AppConfigEnvelopeResponse(FlexibleSchema):
    persisted: bool
    config: Dict[str, Any] = {}
    scope: Optional[SettingScopeType] = None
    setting_scopes: Optional[Dict[str, SettingScopeType]] = None


class AppConfigUpdateResponse(FlexibleSchema):
    status: str
    persisted: bool
    config: Dict[str, Any] = {}
    rejected_keys: Optional[Any] = None
    scope: Optional[SettingScopeType] = None
    message: str


class LlmSettingsPublicResponse(FlexibleSchema):
    configured: bool
    provider: str
    base_url: str
    model: str
    timeout_seconds: float
    key_source: Optional[str] = None
    api_key_masked: str
    supported_providers: List[str] = []
    provider_defaults: Dict[str, Any] = {}
    updated_at: Optional[str] = None
    scope: Optional[SettingScopeType] = None


class LlmSettingsUpdateResponse(FlexibleSchema):
    status: str
    llm: LlmSettingsPublicResponse
    scope: Optional[SettingScopeType] = None
    message: str


class LlmConnectionTestResponse(FlexibleSchema):
    ok: bool
    provider: str
    model: str
    latency_ms: float
    message: str


class WebhookSettingsPublicResponse(FlexibleSchema):
    enabled: bool
    configured: bool
    provider: str
    url_masked: str
    telegram_chat_id: Optional[str] = None
    supported_providers: List[str] = []
    updated_at: Optional[str] = None
    scope: Optional[SettingScopeType] = None


class WebhookSettingsUpdateResponse(FlexibleSchema):
    status: str
    webhook: WebhookSettingsPublicResponse
    scope: Optional[SettingScopeType] = None
    message: str


class WebhookPushTestResponse(FlexibleSchema):
    ok: bool
    provider: Optional[str] = None
    message: Optional[str] = None


class ReportSettingsPublicResponse(FlexibleSchema):
    enabled: bool
    send_time: str
    timezone: str
    markets: List[str] = []
    supported_markets: List[str] = []
    recipients: Optional[List[str]] = None
    recipients_masked: List[str] = []
    channels: List[str] = []
    supported_channels: List[str] = []
    updated_at: Optional[str] = None
    email_provider: Dict[str, Any] = {}
    other_channels: Dict[str, Any] = {}
    max_attempts: int = 3
    scope: Optional[SettingScopeType] = None


class ReportSettingsUpdateResponse(FlexibleSchema):
    status: str
    report: ReportSettingsPublicResponse
    scope: Optional[SettingScopeType] = None
    message: str


class SettingItemSchema(FlexibleSchema):
    key: str
    scope: SettingScopeType
    persisted: bool
    value: Any = None
    updated_at: Optional[str] = None


class SettingsListResponse(FlexibleSchema):
    runtime_mode: str
    scopes: Dict[str, SettingScopeType] = {}
    items: List[SettingItemSchema] = []


class SettingMutationResponse(FlexibleSchema):
    status: str
    key: str
    scope: SettingScopeType
    value: Any = None
    updated_at: Optional[str] = None
