import copy
import json
import logging
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping

from fastapi import APIRouter, Body, HTTPException, Request, Response

from adapters.detector import AdaptersDetector
from config import get_effective_runtime_mode, is_local_research_scheduler_enabled, mask_secret, settings
from data_gateway.gateway import gateway
import database
from database import SessionLocal, ensure_settings_tables
from models.setting import (
    AppSetting,
    CLOUD_AUTHORITATIVE,
    LOCAL_AUTHORITATIVE,
    SETTING_SCOPE_MAP,
    SYNCABLE,
    normalize_canonical_setting_key,
    resolve_setting_scope,
)
from observability.telemetry import (
    build_diagnostics_bundle,
    get_or_init_request_correlation,
)
from runtime_config import (
    ConfigValidationError,
    load_runtime_config,
    update_runtime_config,
)
from schemas.settings import (
    AdaptersStatusResponse,
    AppConfigEnvelopeResponse,
    AppConfigUpdateResponse,
    DiagnosticsExportResponse,
    LlmConnectionTestResponse,
    LlmSettingsPublicResponse,
    LlmSettingsUpdateResponse,
    ReachabilityProbeResponse,
    ReportSettingsPublicResponse,
    ReportSettingsUpdateResponse,
    SettingMutationResponse,
    SettingsListResponse,
    SystemHealthResponse,
    WebhookPushTestResponse,
    WebhookSettingsPublicResponse,
    WebhookSettingsUpdateResponse,
)
from security.local_auth import QuantPilotHttpError
from security.service_auth import gateway_auth_enabled
from services.access_policy import resolve_access_capabilities

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/settings", tags=["System Settings"])

_HEALTH_SNAPSHOT_MAX_AGE_SECONDS = 180.0
_HEALTH_SNAPSHOT_CACHE_LOCK = threading.RLock()
_LAST_PUBLIC_HEALTH_SNAPSHOT: Dict[str, Any] | None = None
_LAST_PUBLIC_HEALTH_SNAPSHOT_MONOTONIC: float | None = None
_LAST_PUBLIC_HEALTH_SNAPSHOT_IDENTITY: tuple[str, str, str, str] | None = None


def enforce_setting_write_scope(key: str) -> str:
    """Enforce authority scope on setting mutations; reject CLOUD_AUTHORITATIVE writes in local_research."""
    scope = resolve_setting_scope(key)
    if get_effective_runtime_mode() == "local_research" and scope == CLOUD_AUTHORITATIVE:
        raise QuantPilotHttpError(
            status_code=403,
            code="CLOUD_SCOPE_REQUIRED",
            detail="CLOUD_SCOPE_REQUIRED",
        )
    return scope


def _sanitize_setting_value_for_response(key: str, raw_value: Any) -> Any:
    """Mask secret fields inside persisted setting JSON before returning in /api/settings."""
    if isinstance(raw_value, dict):
        out: Dict[str, Any] = {}
        for k, v in raw_value.items():
            kl = str(k).lower()
            if any(
                tok in kl
                for tok in (
                    "key",
                    "secret",
                    "token",
                    "url",
                    "password",
                    "passwd",
                    "passphrase",
                    "credential",
                )
            ) and isinstance(v, str) and v:
                if kl in ("base_url", "public_base_url", "bark_server_url"):
                    out[k] = v
                else:
                    out[k] = mask_secret(v)
            else:
                out[k] = _sanitize_setting_value_for_response(k, v)
        return out
    if isinstance(raw_value, list):
        return [_sanitize_setting_value_for_response(key, item) for item in raw_value]
    return raw_value


def _probe_redis() -> Dict[str, Any]:
    cache_stats = gateway.cache.stats()

    # State 1: USE_REDIS=False -> strictly in-memory LRU
    if not settings.USE_REDIS:
        return {
            "redis_configured": False,
            "redis_connected": None,
            "redis_error": None,
            "cache_type": "进程内缓存（LRU）",
            "cache_stats": cache_stats,
        }

    # USE_REDIS=True -> perform live ping probe
    if cache_stats.get("redis_configured"):
        probe = gateway.cache.probe_redis()
        cache_stats = gateway.cache.stats()
        if probe["redis_connected"] and cache_stats.get("backend_mode") == "redis":
            return {
                "redis_configured": True,
                "redis_connected": True,
                "redis_error": None,
                "cache_type": "Redis（已接入，降级兜底内存 LRU）",
                "cache_stats": cache_stats,
            }
        return {
            "redis_configured": True,
            "redis_connected": False,
            "redis_error": probe.get("redis_error") or "RedisUnavailable",
            "cache_type": "进程内缓存（Redis 不可达，已降级 LRU）",
            "cache_stats": cache_stats,
        }

    # Runtime mismatch guard: settings.USE_REDIS toggled True after gateway.cache initialized with USE_REDIS=False
    client = None
    try:
        import redis as redis_lib

        client = redis_lib.from_url(
            settings.REDIS_URL,
            socket_connect_timeout=1.0,
            socket_timeout=1.0,
        )
        client.ping()
        return {
            "redis_configured": True,
            "redis_connected": True,
            "redis_error": None,
            "cache_type": "进程内缓存（Redis 已连通，网关当前使用 LRU）",
            "cache_stats": cache_stats,
        }
    except Exception as exc:
        return {
            "redis_configured": True,
            "redis_connected": False,
            "redis_error": type(exc).__name__,
            "cache_type": "进程内缓存（Redis 不可达，已降级 LRU）",
            "cache_stats": cache_stats,
        }
    finally:
        if client is not None and hasattr(client, "close"):
            try:
                client.close()
            except Exception:
                pass


@router.get(
    "",
    response_model=SettingsListResponse,
    response_model_exclude_unset=True,
)
def list_scoped_settings():
    """List persisted settings and canonical setting scope classifications (LOCAL_AUTHORITATIVE / CLOUD_AUTHORITATIVE / SYNCABLE)."""
    ensure_settings_tables()
    runtime_mode = get_effective_runtime_mode()
    items: List[Dict[str, Any]] = []
    seen_keys = set()

    db = SessionLocal()
    try:
        rows = db.query(AppSetting).order_by(AppSetting.key.asc()).all()
        for row in rows:
            canonical_k = normalize_canonical_setting_key(row.key)
            seen_keys.add(canonical_k)
            seen_keys.add(row.key)
            try:
                parsed = json.loads(row.value_json) if row.value_json else None
            except Exception:
                parsed = None
            scope = resolve_setting_scope(row.key)
            items.append(
                {
                    "key": row.key,
                    "scope": scope,
                    "persisted": True,
                    "value": _sanitize_setting_value_for_response(row.key, parsed),
                    "updated_at": row.updated_at.isoformat() if row.updated_at else None,
                }
            )
    finally:
        db.close()

    for canonical_key, canonical_scope in sorted(SETTING_SCOPE_MAP.items()):
        if canonical_key not in seen_keys:
            items.append(
                {
                    "key": canonical_key,
                    "scope": canonical_scope,
                    "persisted": False,
                    "value": None,
                    "updated_at": None,
                }
            )

    return {
        "runtime_mode": runtime_mode,
        "scopes": dict(SETTING_SCOPE_MAP),
        "items": items,
    }


@router.get(
    "/adapters",
    response_model=AdaptersStatusResponse,
    response_model_exclude_unset=True,
)
def get_adapters_status():
    """
    Detects local integration status for Vibe-Research, Vibe-Trading, and UZI-Skill.
    `checked_at` is the moment of this check; there is no background polling.
    """
    detected = AdaptersDetector.detect_all()
    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "adapters": detected,
    }


def _resolve_viewer_auth_summary(request: Request, is_private: bool) -> Dict[str, Any]:
    runtime_mode = get_effective_runtime_mode()
    if runtime_mode == "local_research":
        summary = {
            "runtime_mode": "local_research",
            "gateway_auth_enabled": False,
            "local_auth_enabled": True,
            "viewer_role": "local_owner",
            "access_tier": "LOCAL_RESEARCH",
        }
        summary["capabilities"] = resolve_access_capabilities(summary)
        return summary
    auth_on = gateway_auth_enabled()
    viewer_role = "admin" if is_private else "public"
    access_tier = "LOCAL_DEV" if not auth_on else ("ADMIN" if is_private else "PUBLIC_READ_ONLY")
    summary = {
        "runtime_mode": runtime_mode,
        "gateway_auth_enabled": auth_on,
        "local_auth_enabled": False,
        "viewer_role": viewer_role,
        "access_tier": access_tier,
    }
    summary["capabilities"] = resolve_access_capabilities(summary)
    return summary


def _build_public_safe_subsystems(
    db_ok: bool,
    redis_info: Dict[str, Any],
    is_private: bool,
    auth_summary: Dict[str, Any],
) -> Dict[str, Any]:
    """Build 5 independent subsystem status summaries without leaking private credentials or addresses (P0-03)."""
    auth_on = bool(auth_summary["gateway_auth_enabled"])
    access_tier = str(auth_summary["access_tier"])
    viewer_role = str(auth_summary["viewer_role"])
    runtime_mode = str(auth_summary["runtime_mode"])

    # 1. Market data & provider resilience
    res_snap = gateway.resilience.snapshot() or {}
    providers_map = res_snap.get("providers") if isinstance(res_snap, dict) else {}
    cooldown_cnt = 0
    if isinstance(providers_map, dict):
        cooldown_cnt = sum(1 for v in providers_map.values() if isinstance(v, dict) and v.get("in_cooldown"))
    healthy_sources = 0
    degraded_sources = cooldown_cnt
    latest_source_sync = None
    if db_ok:
        try:
            from models.market import DataSourceHealth

            with SessionLocal() as db:
                rows = db.query(DataSourceHealth).all()
                for r in rows:
                    st = str(getattr(r, "status", "") or "").upper()
                    if st in ("HEALTHY", "OK", "ONLINE"):
                        healthy_sources += 1
                    elif st in ("DEGRADED", "ERROR", "DOWN"):
                        degraded_sources += 1
                    lu = getattr(r, "last_success_at", None) or getattr(r, "updated_at", None)
                    if lu is not None:
                        iso = lu.isoformat()
                        if latest_source_sync is None or iso > latest_source_sync:
                            latest_source_sync = iso
        except Exception:
            pass

    mkt_status = (
        "DOWN"
        if not db_ok
        else ("DEGRADED" if degraded_sources > 0 or cooldown_cnt > 0 else "HEALTHY")
    )
    market_sub = {
        "status": mkt_status,
        "label_zh": (
            "行情与数据网关正常"
            if mkt_status == "HEALTHY"
            else (
                f"部分行情源降级（正常 {healthy_sources}，降级 {degraded_sources}，冷却 {cooldown_cnt}）"
                if mkt_status == "DEGRADED"
                else "数据库不可达"
            )
        ),
        "healthy_sources": healthy_sources,
        "degraded_sources": degraded_sources,
        "cooldown_providers": cooldown_cnt,
        "cache_mode": redis_info["cache_type"],
        "latest_sync_at": latest_source_sync,
    }

    # 2. Scheduler & independent background worker
    in_proc_running = False
    try:
        from data_gateway.scheduler import scheduler

        in_proc_running = bool(getattr(scheduler, "running", False))
    except Exception:
        pass

    last_monitor_at = None
    last_report_at = None
    last_monitor_status = "NEVER_RUN"
    if db_ok:
        try:
            from models.monitor import BackgroundJobRun

            with SessionLocal() as db:
                m_row = (
                    db.query(BackgroundJobRun)
                    .filter_by(job_name="monitor_cycle")
                    .order_by(BackgroundJobRun.id.desc())
                    .first()
                )
                if m_row:
                    last_monitor_status = m_row.status or "OK"
                    if m_row.finished_at:
                        last_monitor_at = m_row.finished_at.isoformat()
                r_row = (
                    db.query(BackgroundJobRun)
                    .filter_by(job_name="daily_report")
                    .order_by(BackgroundJobRun.id.desc())
                    .first()
                )
                if r_row and r_row.finished_at:
                    last_report_at = r_row.finished_at.isoformat()
        except Exception:
            pass

    local_scheduling = runtime_mode == "local_research" and is_local_research_scheduler_enabled()
    if local_scheduling:
        if not in_proc_running or last_monitor_status in {"FAILED", "DEGRADED"}:
            sched_status, sched_label = "DEGRADED", "本地调度或最近一次巡检异常"
        else:
            sched_status, sched_label = "HEALTHY", "本地研究任务已启用"
    elif runtime_mode == "local_research":
        sched_status = "LOCAL_DISABLED"
        sched_label = "本地研究工作站（本地定时任务已关闭）"
    else:
        sched_active = in_proc_running or bool(settings.MONITOR_ENABLED) or last_monitor_at is not None
        sched_status = "DEGRADED" if last_monitor_status == "FAILED" else ("HEALTHY" if sched_active else "IDLE")
        sched_label = (
            "调度与后台巡检就绪"
            if sched_status == "HEALTHY"
            else ("最近一次巡检异常" if sched_status == "DEGRADED" else "外部定时触发待命")
        )
    sched_sub = {
        "status": sched_status,
        "label_zh": sched_label,
        "in_process_scheduler": in_proc_running if local_scheduling or runtime_mode != "local_research" else False,
        "monitor_enabled": bool(settings.MONITOR_ENABLED) if local_scheduling or runtime_mode != "local_research" else False,
        "last_monitor_at": last_monitor_at,
        "last_daily_report_at": last_report_at,
    }

    # 3. Email & multi-channel push readiness (no addresses leaked)
    configured_channels = 0
    report_enabled = bool(getattr(settings, "DAILY_REPORT_ENABLED", True))
    send_time = str(getattr(settings, "DAILY_REPORT_TIME", "08:00") or "08:00")
    report_tz = str(getattr(settings, "DAILY_REPORT_TIMEZONE", "Asia/Shanghai") or "Asia/Shanghai")
    try:
        from sentinel.notify import unified_channels_status

        ch_stat = unified_channels_status()
        configured_channels = sum(
            1 for v in (ch_stat or {}).values() if isinstance(v, dict) and v.get("configured")
        )
    except Exception:
        pass
    if db_ok:
        try:
            from services.report_delivery import get_report_settings

            rcfg = get_report_settings()
            report_enabled = bool(rcfg.get("enabled", report_enabled))
            send_time = str(rcfg.get("send_time") or send_time)
            report_tz = str(rcfg.get("timezone") or report_tz)
        except Exception:
            pass

    push_status = "READY" if configured_channels > 0 else ("LOCAL_ARCHIVE" if local_scheduling else "UNCONFIGURED")
    email_sub = {
        "status": push_status,
        "label_zh": (
            f"已就绪 {configured_channels} 路通知通道"
            if configured_channels > 0
            else "本地归档模式（未配置外发通道）"
        ),
        "configured_channels_count": configured_channels,
        "daily_report_enabled": report_enabled,
        "send_time": send_time,
        "timezone": report_tz,
    }

    # 4. Broker & risk execution gate (no account balances or keys leaked)
    exec_mode = "READ_ONLY_PAPER"
    kill_active = False
    if db_ok:
        try:
            from models.trading import RiskPolicy

            with SessionLocal() as db:
                pol = db.query(RiskPolicy).order_by(RiskPolicy.id.asc()).first()
                if pol is not None:
                    exec_mode = str(pol.execution_mode or "READ_ONLY_PAPER")
                    kill_active = bool(pol.kill_switch_active)
        except Exception:
            pass

    broker_sub = {
        "status": "LOCAL_ISOLATED" if runtime_mode == "local_research" else ("HALTED" if kill_active else "READY"),
        "label_zh": (
            "桌面端实盘已隔离（本机不执行真实委托）"
            if runtime_mode == "local_research"
            else ("全局急停锁定中（Kill-Switch）" if kill_active else f"风控闸门在线（{exec_mode}）")
        ),
        "execution_mode": "LOCAL_RESEARCH_ONLY" if runtime_mode == "local_research" else exec_mode,
        "kill_switch_active": kill_active,
    }

    # 5. Viewer auth & role tier
    auth_sub = {
        "status": access_tier,
        "label_zh": (
            "本地研究所有者（已隔离云端管理权限）"
            if access_tier == "LOCAL_RESEARCH"
            else (
                "管理员已授权"
                if access_tier == "ADMIN"
                else ("公开只读访客模式" if access_tier == "PUBLIC_READ_ONLY" else "本地单机完整模式")
            )
        ),
        "gateway_auth_enabled": auth_on,
        "viewer_role": viewer_role,
        "capabilities": auth_summary.get("capabilities") or resolve_access_capabilities(auth_summary),
    }

    return {
        "market_data": market_sub,
        "scheduler_worker": sched_sub,
        "email_push": email_sub,
        "broker_trading": broker_sub,
        "auth_role": auth_sub,
    }


def _build_subsystems_v2(
    *,
    db_ok: bool,
    db_error: Any,
    persistence_backend: str,
    redis_info: Dict[str, Any],
    is_private: bool,
    auth_summary: Dict[str, Any],
    legacy_subsystems: Dict[str, Any],
) -> Dict[str, Dict[str, Any]]:
    """Build the authoritative 9-subsystem health matrix (`subsystems_v2`, Contract 5 / F21).

    Exact 9 keys:
      auth, local_engine, data_feeds, cloud_api, background_scan,
      daily_report_scheduler, notification_channels, broker_execution, database
    """
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    now_naive = now_dt.replace(tzinfo=None)
    runtime_mode = str(auth_summary.get("runtime_mode") or get_effective_runtime_mode())
    local_scheduling = runtime_mode == "local_research" and is_local_research_scheduler_enabled()
    local_scheduler_running = bool((legacy_subsystems.get("scheduler_worker") or {}).get("in_process_scheduler"))
    access_tier = str(auth_summary.get("access_tier") or "LOCAL_DEV")
    viewer_role = str(auth_summary.get("viewer_role") or "public")
    access_capabilities = auth_summary.get("capabilities") or resolve_access_capabilities(auth_summary)

    # 1. auth — permission restriction is NEVER reported as offline
    if access_tier == "PUBLIC_READ_ONLY":
        auth_entry = {
            "key": "auth",
            "status": "restricted",
            "label_zh": "公开只读访客模式（未登录管理员，非系统离线）",
            "last_success_at": now_iso,
            "freshness_seconds": 0.0,
            "data_freshness": "fresh",
            "error": None,
            "next_action_zh": "如需修改配置、生成日报或管理交易，请登录管理员账号。",
            "blocks_operations": False,
            "details": {
                "viewer_role": viewer_role,
                "access_tier": access_tier,
                "gateway_auth_enabled": bool(auth_summary.get("gateway_auth_enabled")),
                "can_mutate": False,
                "capabilities": access_capabilities,
            },
        }
    elif access_tier == "LOCAL_RESEARCH":
        auth_entry = {
            "key": "auth",
            "status": "healthy",
            "label_zh": "本地研究会话已鉴权（local_owner，已隔离云端管理权）",
            "last_success_at": now_iso,
            "freshness_seconds": 0.0,
            "data_freshness": "fresh",
            "error": None,
            "next_action_zh": None,
            "blocks_operations": False,
            "details": {
                "viewer_role": "local_owner",
                "access_tier": "LOCAL_RESEARCH",
                "local_auth_enabled": True,
                "cloud_admin_isolated": True,
                "capabilities": access_capabilities,
            },
        }
    else:
        auth_entry = {
            "key": "auth",
            "status": "healthy",
            "label_zh": "管理员授权有效" if access_tier == "ADMIN" else "本地开发模式已就绪",
            "last_success_at": now_iso,
            "freshness_seconds": 0.0,
            "data_freshness": "fresh",
            "error": None,
            "next_action_zh": None,
            "blocks_operations": False,
            "details": {
                "viewer_role": viewer_role,
                "access_tier": access_tier,
                "gateway_auth_enabled": bool(auth_summary.get("gateway_auth_enabled")),
                "capabilities": access_capabilities,
            },
        }

    # 2. local_engine — DuckDB / Parquet / Polars / local job engine readiness
    duckdb_ok = False
    polars_ok = False
    try:
        import duckdb  # noqa: F401

        duckdb_ok = True
    except Exception:
        duckdb_ok = False
    try:
        import polars  # noqa: F401

        polars_ok = True
    except Exception:
        polars_ok = False
    local_eng_status = "healthy" if db_ok else "degraded"
    local_engine_entry = {
        "key": "local_engine",
        "status": local_eng_status,
        "label_zh": "本地量化计算与存储引擎就绪" if local_eng_status == "healthy" else "本地计算引擎依赖数据库异常",
        "last_success_at": now_iso if db_ok else None,
        "freshness_seconds": 0.0 if db_ok else None,
        "data_freshness": "fresh" if db_ok else "unknown",
        "error": None if db_ok else str(db_error or "DB_UNAVAILABLE"),
        "next_action_zh": None if db_ok else "请检查本地 SQLite/DuckDB 数据目录权限与磁盘空间。",
        "blocks_operations": not db_ok,
        "details": {
            "runtime_mode": runtime_mode,
            "duckdb_available": duckdb_ok,
            "polars_available": polars_ok,
            "cache_mode": redis_info.get("cache_type"),
        },
    }

    # 3. data_feeds — upstream market data providers & cooldown resilience
    mkt_legacy = legacy_subsystems.get("market_data") or {}
    cooldown_cnt = int(mkt_legacy.get("cooldown_providers") or 0)
    healthy_src = int(mkt_legacy.get("healthy_sources") or 0)
    degraded_src = int(mkt_legacy.get("degraded_sources") or 0)
    latest_sync = mkt_legacy.get("latest_sync_at")
    if not db_ok:
        df_status = "offline"
        df_fresh = "unknown"
        df_label = "数据库不可达，行情缓存离线"
        df_next = "请恢复数据库连接后重试行情拉取。"
        df_blocks = True
    elif cooldown_cnt > 0 or degraded_src > 0:
        df_status = "degraded"
        df_fresh = "stale" if healthy_src == 0 else "partial"
        df_label = f"部分行情源冷却降级（冷却 {cooldown_cnt}，异常 {degraded_src}）"
        df_next = "已自动切换备用行情源或回退本地缓存；待冷却期满后自动恢复。"
        df_blocks = False
    else:
        df_status = "healthy"
        df_fresh = "fresh" if latest_sync else "no_sample"
        df_label = (
            f"主行情源在线正常（可用 {healthy_src} 路，自动多源容灾就绪）"
            if healthy_src > 0
            else "行情与数据网关正常"
        )
        df_next = None
        df_blocks = False
    data_feeds_entry = {
        "key": "data_feeds",
        "status": df_status,
        "label_zh": df_label,
        "last_success_at": latest_sync,
        "freshness_seconds": None,
        "data_freshness": df_fresh,
        "error": (
            "UPSTREAM_PARTIAL_DEGRADATION"
            if degraded_src > 0
            else ("UPSTREAM_COOLDOWN" if cooldown_cnt > 0 else (str(db_error) if not db_ok else None))
        ),
        "next_action_zh": df_next,
        "blocks_operations": df_blocks,
        "details": {
            "healthy_sources": healthy_src,
            "degraded_sources": degraded_src,
            "cooldown_providers": cooldown_cnt,
            "redis_configured": bool(redis_info.get("redis_configured")),
            "redis_connected": redis_info.get("redis_connected"),
        },
    }

    # 4. cloud_api — cloud service availability vs local offline research mode
    if runtime_mode == "local_research":
        public_base = (settings.PUBLIC_BASE_URL or "").strip()
        cloud_api_entry = {
            "key": "cloud_api",
            "status": "disabled" if local_scheduling else "offline",
            "label_zh": "本地研究工作站模式（未强制依赖云端 API）",
            "last_success_at": None,
            "freshness_seconds": None,
            "data_freshness": "not_applicable",
            "error": None,
            "next_action_zh": "本地离线研究不受影响；如需同步草稿至云端，请配置云端连接与登录凭证。",
            "blocks_operations": False,
            "details": {
                "runtime_mode": runtime_mode,
                "cloud_sync_configured": bool(public_base),
            },
        }
    else:
        c_status = "healthy" if db_ok else "degraded"
        cloud_api_entry = {
            "key": "cloud_api",
            "status": c_status,
            "label_zh": "云端 API 服务在线" if c_status == "healthy" else "云端 API 在线但数据库异常",
            "last_success_at": now_iso if db_ok else None,
            "freshness_seconds": 0.0 if db_ok else None,
            "data_freshness": "fresh" if db_ok else "unknown",
            "error": None if db_ok else str(db_error or "DB_UNAVAILABLE"),
            "next_action_zh": None if db_ok else "请检查云端数据库连接池与网络连通性。",
            "blocks_operations": not db_ok,
            "details": {
                "runtime_mode": runtime_mode,
                "environment": settings.ENVIRONMENT,
            },
        }

    # Gather durable BackgroundJobRun & delivery snapshots once
    mon_latest = None
    mon_last_ok = None
    rep_latest = None
    rep_last_ok = None
    latest_report_deliv_stage = None
    latest_report_deliv_at = None
    latest_deliv_stage = None
    latest_deliv_at = None
    latest_deliv_channel = None
    latest_deliv_source = None
    latest_deliv_dt = None
    if db_ok:
        try:
            from models.monitor import BackgroundJobRun
            from services.realtime_monitor import ensure_durable_job_run_schema

            ensure_durable_job_run_schema()
            with database.SessionLocal() as db:
                mon_latest = (
                    db.query(BackgroundJobRun)
                    .filter_by(job_name="monitor_cycle")
                    .order_by(BackgroundJobRun.id.desc())
                    .first()
                )
                mon_last_ok = (
                    db.query(BackgroundJobRun)
                    .filter(BackgroundJobRun.job_name == "monitor_cycle", BackgroundJobRun.status == "OK")
                    .order_by(BackgroundJobRun.id.desc())
                    .first()
                )
                rep_latest = (
                    db.query(BackgroundJobRun)
                    .filter_by(job_name="daily_report")
                    .order_by(BackgroundJobRun.id.desc())
                    .first()
                )
                rep_last_ok = (
                    db.query(BackgroundJobRun)
                    .filter(BackgroundJobRun.job_name == "daily_report", BackgroundJobRun.status == "OK")
                    .order_by(BackgroundJobRun.id.desc())
                    .first()
                )
        except Exception:
            pass
        try:
            from models.signal import DailyReportDelivery

            with database.SessionLocal() as db:
                d_row = db.query(DailyReportDelivery).order_by(DailyReportDelivery.id.desc()).first()
                if d_row is not None:
                    dt_ref = d_row.sent_at or d_row.updated_at or d_row.created_at
                    from sentinel.email_providers import classify_delivery_stage

                    latest_report_deliv_stage = classify_delivery_stage(
                        d_row.status,
                        d_row.error_detail,
                        provider_message_id=d_row.provider_message_id,
                    )["delivery_stage"]
                    latest_report_deliv_at = dt_ref.isoformat() if dt_ref else None
                    if dt_ref is not None:
                        latest_deliv_stage = latest_report_deliv_stage
                        latest_deliv_at = latest_report_deliv_at
                        latest_deliv_channel = str(getattr(d_row, "channel", "") or "") or None
                        latest_deliv_source = "daily_report"
                        latest_deliv_dt = dt_ref
        except Exception:
            pass
        try:
            from models.monitor import NotificationDelivery
            from sentinel.email_providers import classify_delivery_stage

            with database.SessionLocal() as db:
                n_row = db.query(NotificationDelivery).order_by(NotificationDelivery.id.desc()).first()
                if n_row is not None:
                    dt_ref = n_row.sent_at or n_row.updated_at or n_row.created_at
                    stage = classify_delivery_stage(
                        n_row.status,
                        n_row.error_detail,
                        provider_message_id=n_row.provider_message_id,
                    )["delivery_stage"]
                    if dt_ref is not None and (
                        latest_deliv_dt is None or dt_ref >= latest_deliv_dt
                    ):
                        latest_deliv_stage = stage
                        latest_deliv_at = dt_ref.isoformat() if dt_ref else None
                        latest_deliv_channel = str(getattr(n_row, "channel", "") or "") or None
                        latest_deliv_source = "notification"
                        latest_deliv_dt = dt_ref
        except Exception:
            pass

    # 5. background_scan — 60s independent monitor & worker heartbeat
    mon_interval_s = max(15, int(getattr(settings, "MONITOR_INTERVAL_SECONDS", 60) or 60))
    if runtime_mode == "local_research" and (not local_scheduling or not settings.MONITOR_ENABLED):
        bg_entry = {
            "key": "background_scan",
            "status": "disabled",
            "label_zh": "本地研究工作站已禁用云端 60s 后台扫描",
            "last_success_at": None,
            "freshness_seconds": None,
            "data_freshness": "not_applicable",
            "error": None,
            "next_action_zh": "如需后台巡检，请使用本机启动入口并允许本地调度；独立部署时只运行一套服务端任务。",
            "blocks_operations": False,
            "details": {"monitor_enabled": False, "interval_seconds": mon_interval_s},
        }
    else:
        mon_age: Any = None
        mon_ref = (mon_latest.finished_at or getattr(mon_latest, "heartbeat_at", None)) if mon_latest else None
        if mon_ref is not None:
            mon_age = max(0.0, round((now_naive - mon_ref).total_seconds(), 1))
        stale_limit = max(mon_interval_s * 2.5, 300.0)
        if not db_ok:
            bg_status, bg_fresh, bg_label = "offline", "unknown", "数据库离线，无法读取后台巡检状态"
            bg_err = str(db_error or "DB_UNAVAILABLE")
            bg_next = "请先恢复数据库连接。"
        elif local_scheduling and not local_scheduler_running:
            bg_status, bg_fresh, bg_label = "offline", "stale", "本地后台巡检未运行"
            bg_err = "LOCAL_SCHEDULER_STOPPED"
            bg_next = "请检查本地应用运行记录。"
        elif mon_latest is None:
            bg_status, bg_fresh, bg_label = "idle", "no_sample", "后台 60s 巡检尚未产生执行记录"
            bg_err = None
            bg_next = "等待本地巡检首次执行。" if local_scheduling else "如在生产环境运行，请确认独立 worker.py --mode monitor 进程已启动。"
        elif mon_latest.status == "FAILED":
            bg_status, bg_fresh, bg_label = "degraded", "stale", "最近一次后台巡检失败"
            bg_err = mon_latest.error_detail
            bg_next = "请检查行情源或导出诊断包排查最近一次巡检错误。"
        elif mon_latest.status == "DEGRADED":
            bg_status, bg_fresh, bg_label = "degraded", "stale", "最近一次后台巡检部分降级"
            bg_err = mon_latest.error_detail
            bg_next = "部分标的行情缺失，已跳过异常标的正式信号。"
        elif mon_age is not None and mon_age > stale_limit:
            bg_status, bg_fresh, bg_label = "stale", "stale", "后台巡检心跳已超过预期周期"
            bg_err = "HEARTBEAT_STALE"
            bg_next = "请检查本地应用是否持续运行。" if local_scheduling else "请检查云端监控 Worker 进程与租约心跳状态。"
        else:
            bg_status, bg_fresh, bg_label = "healthy", "fresh", "本地后台巡检正常" if local_scheduling else "60s 独立后台巡检正常"
            bg_err = None
            bg_next = None

        bg_entry = {
            "key": "background_scan",
            "status": bg_status,
            "label_zh": bg_label,
            "last_success_at": mon_last_ok.finished_at.isoformat() if (mon_last_ok and mon_last_ok.finished_at) else None,
            "freshness_seconds": mon_age,
            "data_freshness": bg_fresh,
            "error": bg_err,
            "next_action_zh": bg_next,
            "blocks_operations": False,
            "details": {
                "monitor_enabled": bool(settings.MONITOR_ENABLED),
                "interval_seconds": mon_interval_s,
                "latest_status": mon_latest.status if mon_latest else "NEVER_RUN",
                "lease_owner": getattr(mon_latest, "lease_owner", None) if (mon_latest and is_private) else None,
                "heartbeat_at": (
                    mon_latest.heartbeat_at.isoformat()
                    if (mon_latest and getattr(mon_latest, "heartbeat_at", None))
                    else None
                ),
            },
        }

    # 6. daily_report_scheduler — explicitly separates heartbeat vs successful report generation/delivery
    report_enabled = bool(getattr(settings, "DAILY_REPORT_ENABLED", True))
    send_time = str(getattr(settings, "DAILY_REPORT_TIME", "08:00") or "08:00")
    report_tz = str(getattr(settings, "DAILY_REPORT_TIMEZONE", "Asia/Shanghai") or "Asia/Shanghai")
    if db_ok:
        try:
            from services.report_delivery import get_report_settings

            rcfg = get_report_settings()
            report_enabled = bool(rcfg.get("enabled", report_enabled))
            send_time = str(rcfg.get("send_time") or send_time)
            report_tz = str(rcfg.get("timezone") or report_tz)
        except Exception:
            pass

    if runtime_mode == "local_research" and not local_scheduling:
        rep_entry = {
            "key": "daily_report_scheduler",
            "status": "disabled",
            "label_zh": "本地研究模式已禁用云端 08:00 日报调度",
            "last_success_at": None,
            "freshness_seconds": None,
            "data_freshness": "not_applicable",
            "error": None,
            "next_action_zh": "如需每日 08:00 BJT 日报，请使用本机启动入口并允许本地调度；独立部署时只运行一套服务端任务。",
            "blocks_operations": False,
            "details": {"enabled": False, "send_time": send_time, "timezone": report_tz},
        }
    else:
        rep_age: Any = None
        if rep_latest and rep_latest.finished_at:
            rep_age = max(0.0, round((now_naive - rep_latest.finished_at).total_seconds(), 1))
        if not db_ok:
            r_status, r_fresh, r_label, r_err = "offline", "unknown", "数据库离线，日报调度不可用", str(db_error)
            r_next = "请先恢复数据库连接。"
        elif not report_enabled:
            r_status, r_fresh, r_label, r_err = "disabled", "not_applicable", (
                "本地定时日报已关闭" if local_scheduling else "定时日报外发已在设置中关闭"
            ), None
            r_next = None if local_scheduling else "如需恢复每日 08:00 自动外发，请在设置中开启日报调度。"
        elif local_scheduling and not local_scheduler_running:
            r_status, r_fresh, r_label, r_err = "offline", "stale", "本地日报调度未运行", "LOCAL_SCHEDULER_STOPPED"
            r_next = "请检查本地应用运行记录。"
        elif rep_latest and rep_latest.status == "FAILED":
            r_status, r_fresh, r_label, r_err = "degraded", "stale", "最近一次日报调度执行失败", rep_latest.error_detail
            r_next = "请检查本地数据与报告生成记录。" if local_scheduling else "请查看投递记录并手动触发重试（保持稳定幂等键）。"
        elif rep_latest and rep_latest.status in ("OK", "DEGRADED"):
            report_delivery_failed = (
                not local_scheduling and latest_report_deliv_stage in _DELIVERY_FAILURE_STAGES
            )
            r_status = (
                "healthy"
                if rep_latest.status == "OK" and not report_delivery_failed
                else "degraded"
            )
            r_fresh = "fresh" if (rep_age is not None and rep_age <= 129_600) else "stale"
            if report_delivery_failed:
                r_label = "日报已生成，但最近一次投递失败"
                r_err = (
                    "NOTIFICATION_DELIVERY_TIMEOUT"
                    if latest_report_deliv_stage == "TIMEOUT"
                    else "NOTIFICATION_DELIVERY_FAILED"
                )
                r_next = "请查看日报投递记录并修复通知通道后重试。"
            else:
                r_label = (
                    ("本地日报已生成并归档" if local_scheduling else "08:00 BJT 日报调度正常")
                    if r_status == "healthy"
                    else "日报调度已运行但存在数据降级"
                )
                r_err = rep_latest.error_detail if r_status != "healthy" else None
                r_next = None if r_status == "healthy" else "请核对当日数据覆盖缺口。"
        else:
            r_status, r_fresh, r_label, r_err = "idle", "no_sample", f"等待下一调度窗口（{send_time} {report_tz}）", None
            r_next = None

        rep_entry = {
            "key": "daily_report_scheduler",
            "status": r_status,
            "label_zh": r_label,
            "last_success_at": rep_last_ok.finished_at.isoformat() if (rep_last_ok and rep_last_ok.finished_at) else None,
            "freshness_seconds": rep_age,
            "data_freshness": r_fresh,
            "error": r_err,
            "next_action_zh": r_next,
            "blocks_operations": False,
            "details": {
                "enabled": report_enabled,
                "send_time": send_time,
                "timezone": report_tz,
                "latest_job_status": rep_latest.status if rep_latest else "NEVER_RUN",
                "latest_delivery_stage": latest_report_deliv_stage,
                "latest_delivery_at": latest_report_deliv_at,
            },
        }

    # 7. notification_channels — email & push channels (zero credentials/addresses exposed)
    email_legacy = legacy_subsystems.get("email_push") or {}
    configured_ch = int(email_legacy.get("configured_channels_count") or 0)
    if configured_ch <= 0:
        nc_status = "unconfigured"
        nc_label = "未配置外发通知通道（仅站内归档）"
        nc_fresh = "not_applicable"
        nc_error = None
        nc_next = "请在服务端环境变量配置 Resend/SMTP 或推送通道凭据。"
    elif latest_deliv_stage in _DELIVERY_FAILURE_STAGES:
        nc_status = "degraded"
        nc_label = "通知通道已配置，但最近一次投递失败"
        nc_fresh = "stale"
        nc_error = (
            "NOTIFICATION_DELIVERY_TIMEOUT"
            if latest_deliv_stage == "TIMEOUT"
            else "NOTIFICATION_DELIVERY_FAILED"
        )
        nc_next = "请查看最近一次通知投递错误并验证提供方凭据后重试。"
    elif latest_deliv_stage in _DELIVERY_CONFIRMED_STAGES:
        nc_status = "healthy"
        nc_label = f"已就绪 {configured_ch} 路通知通道，最近一次投递已确认送达"
        nc_fresh = "fresh"
        nc_error = None
        nc_next = None
    elif latest_deliv_stage in _DELIVERY_PROVIDER_ACCEPTED_STAGES:
        nc_status = "ready"
        nc_label = f"已配置 {configured_ch} 路通知通道，服务商已受理但尚未确认送达"
        nc_fresh = "no_sample"
        nc_error = None
        nc_next = "等待服务商最终送达回执；未收到回执前不会标记为已送达。"
    else:
        nc_status = "ready"
        nc_label = f"已配置 {configured_ch} 路通知通道，尚无成功投递回执"
        nc_fresh = "no_sample"
        nc_error = None
        nc_next = "等待下一次通知投递并核对投递回执。"
    nc_entry = {
        "key": "notification_channels",
        "status": nc_status,
        "label_zh": nc_label,
        "last_success_at": latest_deliv_at if latest_deliv_stage in _DELIVERY_CONFIRMED_STAGES else None,
        "freshness_seconds": None,
        "data_freshness": nc_fresh,
        "error": nc_error,
        "next_action_zh": nc_next,
        "blocks_operations": False,
        "details": {
            "configured_channels_count": configured_ch,
            "latest_delivery_stage": latest_deliv_stage,
            "latest_delivery_at": latest_deliv_at,
            "latest_delivery_channel": latest_deliv_channel,
            "latest_delivery_source": latest_deliv_source,
        },
    }

    # 8. broker_execution — OMS risk gate, Kill-Switch, UNKNOWN_OUTCOME freeze & single-executor status
    broker_legacy = legacy_subsystems.get("broker_trading") or {}
    kill_active = bool(broker_legacy.get("kill_switch_active"))
    exec_mode = str(broker_legacy.get("execution_mode") or "READ_ONLY_PAPER")
    unknown_cnt = 0
    cancel_pending_cnt = 0
    if db_ok and runtime_mode != "local_research":
        try:
            from models.trading import ExecutionOrder

            with database.SessionLocal() as db:
                unknown_cnt = db.query(ExecutionOrder).filter_by(status="UNKNOWN_OUTCOME").count()
                cancel_pending_cnt = db.query(ExecutionOrder).filter_by(status="CANCEL_PENDING").count()
        except Exception:
            pass

    if runtime_mode == "local_research":
        brk_entry = {
            "key": "broker_execution",
            "status": "restricted",
            "label_zh": "桌面端本地研究模式不执行真实资金委托",
            "last_success_at": None,
            "freshness_seconds": None,
            "data_freshness": "not_applicable",
            "error": None,
            "next_action_zh": "桌面端仅用于研究分析；本机不执行真实资金委托，独立服务端如启用实盘仍须通过独立风控与显式授权。",
            # Local research is intentionally isolated from execution; that
            # expected restriction is not a degradation of the research app.
            "blocks_operations": False,
            "details": {
                "execution_mode": "LOCAL_RESEARCH_ONLY",
                "kill_switch_active": False,
                "capabilities": access_capabilities,
            },
        }
    elif not db_ok:
        brk_entry = {
            "key": "broker_execution",
            "status": "offline",
            "label_zh": "数据库不可达，交易执行闸门锁定",
            "last_success_at": None,
            "freshness_seconds": None,
            "data_freshness": "unknown",
            "error": str(db_error or "DB_UNAVAILABLE"),
            "next_action_zh": "数据库恢复前拒绝一切新委托。",
            "blocks_operations": True,
            "details": {
                "execution_mode": exec_mode,
                "kill_switch_active": kill_active,
                "capabilities": access_capabilities,
            },
        }
    elif kill_active:
        brk_entry = {
            "key": "broker_execution",
            "status": "halted",
            "label_zh": "全局 Kill-Switch 急停锁定中（禁止新增风险敞口）",
            "last_success_at": now_iso,
            "freshness_seconds": 0.0,
            "data_freshness": "fresh",
            "error": "KILL_SWITCH_ACTIVE",
            "next_action_zh": "请核对挂单与持仓状态后，经人工确认解除 Kill-Switch。",
            "blocks_operations": True,
            "details": {
                "execution_mode": exec_mode,
                "kill_switch_active": True,
                "unknown_outcome_orders": unknown_cnt,
                "cancel_pending_orders": cancel_pending_cnt,
                "capabilities": access_capabilities,
            },
        }
    elif unknown_cnt > 0:
        brk_entry = {
            "key": "broker_execution",
            "status": "degraded",
            "label_zh": f"存在 {unknown_cnt} 笔 UNKNOWN_OUTCOME 超时冻结委托，待对账查证",
            "last_success_at": now_iso,
            "freshness_seconds": 0.0,
            "data_freshness": "stale",
            "error": "UNKNOWN_OUTCOME_FREEZE",
            "next_action_zh": "请先执行账户对账（reconcile）按 client_order_id 核实券商状态后再恢复下单。",
            "blocks_operations": True,
            "details": {
                "execution_mode": exec_mode,
                "kill_switch_active": False,
                "unknown_outcome_orders": unknown_cnt,
                "cancel_pending_orders": cancel_pending_cnt,
                "capabilities": access_capabilities,
            },
        }
    else:
        brk_entry = {
            "key": "broker_execution",
            "status": "healthy",
            "label_zh": f"OMS 风控闸门在线（{exec_mode}）",
            "last_success_at": now_iso,
            "freshness_seconds": 0.0,
            "data_freshness": "fresh",
            "error": None,
            "next_action_zh": None,
            "blocks_operations": False,
            "details": {
                "execution_mode": exec_mode,
                "kill_switch_active": False,
                "unknown_outcome_orders": 0,
                "cancel_pending_orders": cancel_pending_cnt,
                "capabilities": access_capabilities,
            },
        }

    # 9. database — persistence engine connectivity
    db_entry = {
        "key": "database",
        "status": "healthy" if db_ok else "offline",
        "label_zh": f"持久化数据库连通正常（{persistence_backend}）" if db_ok else "持久化数据库连接异常",
        "last_success_at": now_iso if db_ok else None,
        "freshness_seconds": 0.0 if db_ok else None,
        "data_freshness": "fresh" if db_ok else "unknown",
        "error": None if db_ok else str(db_error or "DB_UNAVAILABLE"),
        "next_action_zh": None if db_ok else "请检查 DATABASE_URL 配置与数据库实例状态。",
        "blocks_operations": not db_ok,
        "details": {"persistence_backend": persistence_backend},
    }

    return {
        "auth": auth_entry,
        "local_engine": local_engine_entry,
        "data_feeds": data_feeds_entry,
        "cloud_api": cloud_api_entry,
        "background_scan": bg_entry,
        "daily_report_scheduler": rep_entry,
        "notification_channels": nc_entry,
        "broker_execution": brk_entry,
        "database": db_entry,
    }


def _derive_overall_health_status(
    *,
    db_ok: bool,
    subsystems_v2: Mapping[str, Mapping[str, Any]],
) -> str:
    """Aggregate user-visible health without hiding stale or degraded subsystems."""
    if not db_ok:
        return "DEGRADED"
    degraded_states = {
        "DEGRADED",
        "STALE",
        "OFFLINE",
        "UNHEALTHY",
        "FAILED",
        "ERROR",
        "UNAVAILABLE",
    }
    unknown_seen = False
    for subsystem in subsystems_v2.values():
        if bool(subsystem.get("blocks_operations")):
            return "DEGRADED"
        status = str(subsystem.get("status") or "").upper()
        if status in degraded_states:
            return "DEGRADED"
        if status in _UNKNOWN_HEALTH_STATES:
            unknown_seen = True
    if unknown_seen:
        return "UNKNOWN"
    return "HEALTHY"


_HEALTH_SUBSYSTEM_LABELS: Dict[str, str] = {
    "auth": "访问身份",
    "local_engine": "本地计算引擎",
    "data_feeds": "行情数据源",
    "cloud_api": "云端 API",
    "background_scan": "后台任务",
    "daily_report_scheduler": "日报调度",
    "notification_channels": "通知通道",
    "broker_execution": "交易风控",
    "database": "数据库",
}

_DEGRADED_HEALTH_STATES = {
    "DEGRADED",
    "STALE",
    "OFFLINE",
    "UNHEALTHY",
    "FAILED",
    "ERROR",
    "UNAVAILABLE",
}
_UNKNOWN_HEALTH_STATES = {"UNKNOWN", "UNVERIFIED", "NOT_MEASURED"}
_DELIVERY_FAILURE_STAGES = {"FAILED", "TIMEOUT", "BOUNCED"}
_DELIVERY_CONFIRMED_STAGES = {"DELIVERED"}
_DELIVERY_PROVIDER_ACCEPTED_STAGES = {"PROVIDER_ACCEPTED", "ACCEPTED", "SENT"}


def _health_snapshot_cache_identity(runtime_mode: str | None = None) -> tuple[str, str, str, str]:
    """Isolate cached observations across runtime modes, databases, and cache backends."""
    return (
        str(runtime_mode or get_effective_runtime_mode()),
        str(settings.ENVIRONMENT),
        str(settings.DATABASE_URL),
        str(settings.REDIS_URL),
    )


def _reset_health_snapshot_cache() -> None:
    """Clear the process-local observation cache (used by deterministic tests)."""
    global _LAST_PUBLIC_HEALTH_SNAPSHOT
    global _LAST_PUBLIC_HEALTH_SNAPSHOT_MONOTONIC
    global _LAST_PUBLIC_HEALTH_SNAPSHOT_IDENTITY
    with _HEALTH_SNAPSHOT_CACHE_LOCK:
        _LAST_PUBLIC_HEALTH_SNAPSHOT = None
        _LAST_PUBLIC_HEALTH_SNAPSHOT_MONOTONIC = None
        _LAST_PUBLIC_HEALTH_SNAPSHOT_IDENTITY = None


def _build_public_auth_summary(runtime_mode: str | None = None) -> Dict[str, Any]:
    summary: Dict[str, Any] = {
        "runtime_mode": str(runtime_mode or get_effective_runtime_mode()),
        "gateway_auth_enabled": gateway_auth_enabled(),
        "local_auth_enabled": False,
        "viewer_role": "public",
        "access_tier": "PUBLIC_READ_ONLY",
    }
    summary["capabilities"] = resolve_access_capabilities(summary)
    return summary


_PUBLIC_HEALTH_DROP_KEY_TOKENS = {
    "authorization",
    "apikey",
    "cookie",
    "credential",
    "credentials",
    "dsn",
    "file",
    "filename",
    "filesystem",
    "lease",
    "leaseowner",
    "password",
    "passwd",
    "path",
    "password",
    "pwd",
    "query",
    "raw",
    "secret",
    "sql",
    "stack",
    "token",
    "trace",
    "traceback",
    "url",
}
_PUBLIC_HEALTH_ERROR_KEY_TOKENS = {"error", "errors", "exception", "failure", "reason"}
_PUBLIC_HEALTH_STABLE_CODE_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,63}$")
_PUBLIC_HEALTH_COMPACT_SECRET_KEYS = {
    "accesskey",
    "apikey",
    "clientsecret",
    "privatekey",
    "secretkey",
    "signingkey",
    "password",
}
_PUBLIC_HEALTH_SECRET_KEY_QUALIFIERS = {
    "access",
    "api",
    "client",
    "private",
    "secret",
    "signing",
}


def _public_health_key_tokens(key: Any) -> set[str]:
    spaced = re.sub(
        r"(?<=[a-z0-9])(?=[A-Z])",
        "_",
        str(key),
    )
    return {
        token
        for token in re.split(r"[^a-z0-9]+", spaced.lower())
        if token
    }


def _public_health_key_is_sensitive(key: Any) -> bool:
    text = str(key)
    tokens = _public_health_key_tokens(text)
    compact = re.sub(r"[^a-z0-9]+", "", text.lower())
    return bool(
        tokens & _PUBLIC_HEALTH_DROP_KEY_TOKENS
        or compact in _PUBLIC_HEALTH_COMPACT_SECRET_KEYS
        or (
            "key" in tokens
            and bool(tokens & _PUBLIC_HEALTH_SECRET_KEY_QUALIFIERS)
        )
    )


def _public_health_error_code(value: Any, path: tuple[str, ...]) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if text.upper() in {"UNVERIFIED", "UNKNOWN"}:
        return text.upper()
    if _PUBLIC_HEALTH_STABLE_CODE_RE.fullmatch(text):
        return text
    tokens = set()
    for component in path:
        tokens.update(_public_health_key_tokens(component))
    if "database" in tokens:
        return "DATABASE_UNAVAILABLE"
    if tokens & {"cache", "redis"}:
        return "CACHE_UNAVAILABLE"
    if "report" in tokens or "daily_report" in tokens:
        return "DAILY_REPORT_UNAVAILABLE"
    if tokens & {"notification", "email", "push", "channels"}:
        return "NOTIFICATION_DELIVERY_UNAVAILABLE"
    if tokens & {"background", "monitor", "scheduler", "worker"}:
        return "BACKGROUND_JOB_UNAVAILABLE"
    if tokens & {"market", "data", "feed", "feeds", "upstream", "provider"}:
        return "UPSTREAM_UNAVAILABLE"
    return "HEALTH_DETAIL_REDACTED"


def _sanitize_public_health_text(value: str) -> str:
    text = value
    text = re.sub(
        r"(?i)\b(?:postgres(?:ql)?(?:\+[a-z0-9]+)?|mysql|mariadb|"
        r"sqlite(?:\+[a-z0-9]+)?|redis|rediss|mongodb(?:\+srv)?|"
        r"amqp|https?)://[^\s\"'，。；;]+",
        "[REDACTED_DSN]",
        text,
    )
    text = re.sub(
        r"(?i)\bBearer\s+[\w.~+/=-]+",
        "Bearer [REDACTED]",
        text,
    )
    text = re.sub(
        r"(?i)[A-Z0-9_]*(?:TOKEN|SECRET|API[_-]?KEY|AUTHORIZATION|"
        r"COOKIE|PASSWORD|PASSWD|PWD)[A-Z0-9_]*\s*[:=]\s*[^\s,;]+",
        "[REDACTED_SECRET]",
        text,
    )
    text = re.sub(
        r"(?is)\b(?:SELECT|INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|WITH)\b"
        r"[^\n;]{0,400}",
        "[REDACTED_SQL]",
        text,
    )
    text = re.sub(
        r"(?<![\w])/(?:Users|home|var|tmp|opt|srv|etc|private|mnt)/"
        r"[^\s\"'，。；;)]+",
        "[REDACTED_PATH]",
        text,
    )
    text = re.sub(
        r"\b[A-Za-z]:\\(?:[^\\\s\"']+\\)*[^\\\s\"']*",
        "[REDACTED_PATH]",
        text,
    )
    text = re.sub(
        r"\b[\w.-]+\.(?:db|sqlite|sqlite3|parquet|duckdb|log)\b",
        "[REDACTED_FILE]",
        text,
    )
    return text


def _sanitize_public_health_branch(
    value: Any,
    *,
    path: tuple[str, ...] = (),
) -> Any:
    """Recursively replace raw health errors and secrets with stable public codes."""
    if isinstance(value, dict):
        sanitized: Dict[str, Any] = {}
        for raw_key, raw_value in value.items():
            key = str(raw_key)
            tokens = _public_health_key_tokens(key)
            if tokens & _PUBLIC_HEALTH_ERROR_KEY_TOKENS:
                sanitized[key] = _public_health_error_code(
                    raw_value,
                    path + (key,),
                )
            elif _public_health_key_is_sensitive(key):
                continue
            else:
                sanitized[key] = _sanitize_public_health_branch(
                    raw_value,
                    path=path + (key,),
                )
        return sanitized
    if isinstance(value, list):
        return [
            _sanitize_public_health_branch(item, path=path)
            for item in value
        ]
    if isinstance(value, str):
        return _sanitize_public_health_text(value)
    return value


def _build_public_health_projection(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    """Redact an authenticated live snapshot before it is retained for public reads."""
    public_snapshot = copy.deepcopy(snapshot)
    runtime_mode = str(public_snapshot.get("runtime_mode") or get_effective_runtime_mode())
    auth_summary = _build_public_auth_summary(runtime_mode)
    capabilities = auth_summary["capabilities"]
    observed_at = public_snapshot.get("checked_at")

    public_snapshot["auth_context"] = auth_summary
    public_snapshot["database_url_masked"] = str(
        public_snapshot.get("persistence_backend") or "redacted"
    )
    for error_key in ("database_error", "redis_error"):
        if error_key in public_snapshot:
            public_snapshot[error_key] = _public_health_error_code(
                public_snapshot.get(error_key),
                ("health", error_key),
            )
    if isinstance(public_snapshot.get("cache_type"), str):
        public_snapshot["cache_type"] = _sanitize_public_health_text(
            public_snapshot["cache_type"]
        )

    resilience = public_snapshot.get("resilience")
    providers = resilience.get("providers") if isinstance(resilience, dict) else None
    public_snapshot["resilience"] = {
        "provider_count": len(providers) if isinstance(providers, dict) else 0,
        "cooldown_count": (
            sum(
                1
                for item in providers.values()
                if isinstance(item, dict) and item.get("in_cooldown")
            )
            if isinstance(providers, dict)
            else 0
        ),
    }

    legacy_subsystems = public_snapshot.get("subsystems")
    if isinstance(legacy_subsystems, dict):
        legacy_subsystems["auth_role"] = {
            "status": "PUBLIC_READ_ONLY",
            "label_zh": "公开只读访客模式",
            "gateway_auth_enabled": bool(auth_summary["gateway_auth_enabled"]),
            "viewer_role": "public",
            "capabilities": capabilities,
        }

    subsystems_v2 = public_snapshot.get("subsystems_v2")
    if isinstance(subsystems_v2, dict):
        subsystems_v2["auth"] = {
            "key": "auth",
            "status": "restricted",
            "label_zh": "公开只读访客模式（未登录管理员，非系统离线）",
            "last_success_at": None,
            "freshness_seconds": None,
            "data_freshness": "not_applicable",
            "error": None,
            "next_action_zh": "如需查看完整实时诊断，请登录管理员账号。",
            "blocks_operations": False,
            "details": {
                "viewer_role": "public",
                "access_tier": "PUBLIC_READ_ONLY",
                "gateway_auth_enabled": bool(auth_summary["gateway_auth_enabled"]),
                "can_mutate": False,
                "capabilities": capabilities,
            },
        }
        broker_execution = subsystems_v2.get("broker_execution")
        if isinstance(broker_execution, dict):
            details = broker_execution.get("details")
            if isinstance(details, dict):
                details["capabilities"] = capabilities
        background_scan = subsystems_v2.get("background_scan")
        if isinstance(background_scan, dict):
            details = background_scan.get("details")
            if isinstance(details, dict):
                details.pop("lease_owner", None)

    for section in (
        "subsystems_v2",
        "subsystems",
        "legacy",
        "resilience",
        "cache",
        "cache_stats",
    ):
        if section in public_snapshot:
            public_snapshot[section] = _sanitize_public_health_branch(
                public_snapshot[section],
                path=(section,),
            )

    public_snapshot["cached_observed_at"] = observed_at
    return public_snapshot


def _remember_public_health_snapshot(snapshot: Dict[str, Any]) -> None:
    global _LAST_PUBLIC_HEALTH_SNAPSHOT
    global _LAST_PUBLIC_HEALTH_SNAPSHOT_MONOTONIC
    global _LAST_PUBLIC_HEALTH_SNAPSHOT_IDENTITY

    public_projection = _build_public_health_projection(snapshot)
    observed_monotonic = time.monotonic()
    runtime_mode = str(public_projection.get("runtime_mode") or get_effective_runtime_mode())
    with _HEALTH_SNAPSHOT_CACHE_LOCK:
        _LAST_PUBLIC_HEALTH_SNAPSHOT = public_projection
        _LAST_PUBLIC_HEALTH_SNAPSHOT_MONOTONIC = observed_monotonic
        _LAST_PUBLIC_HEALTH_SNAPSHOT_IDENTITY = _health_snapshot_cache_identity(runtime_mode)


def _read_cached_public_health_snapshot() -> tuple[Dict[str, Any] | None, float | None]:
    with _HEALTH_SNAPSHOT_CACHE_LOCK:
        snapshot = _LAST_PUBLIC_HEALTH_SNAPSHOT
        observed_monotonic = _LAST_PUBLIC_HEALTH_SNAPSHOT_MONOTONIC
        identity = _LAST_PUBLIC_HEALTH_SNAPSHOT_IDENTITY
    if snapshot is None or observed_monotonic is None:
        return None, None
    if identity != _health_snapshot_cache_identity():
        return None, None
    return copy.deepcopy(snapshot), max(0.0, round(time.monotonic() - observed_monotonic, 2))


def _apply_cached_health_freshness(
    snapshot: Dict[str, Any],
    snapshot_age_seconds: float,
) -> Dict[str, Any]:
    now_iso = datetime.now(timezone.utc).isoformat()
    snapshot["probe_mode"] = "cached"
    snapshot["health_source"] = "last_authenticated_probe"
    snapshot["snapshot_age_seconds"] = snapshot_age_seconds
    snapshot["served_at"] = now_iso
    if snapshot_age_seconds > _HEALTH_SNAPSHOT_MAX_AGE_SECONDS:
        snapshot["verification_state"] = "STALE"
        if str(snapshot.get("status") or "").upper() not in _DEGRADED_HEALTH_STATES:
            snapshot["status"] = "STALE"
    else:
        snapshot["verification_state"] = "CACHED"
    return snapshot


def _build_unverified_health_snapshot() -> Dict[str, Any]:
    """Return an explicit UNKNOWN state without opening Redis or database connections."""
    now_iso = datetime.now(timezone.utc).isoformat()
    auth_summary = _build_public_auth_summary()
    capabilities = auth_summary["capabilities"]
    persistence_backend = (
        "postgresql" if "postgres" in settings.DATABASE_URL.lower() else "sqlite_local"
    )

    subsystems_v2: Dict[str, Dict[str, Any]] = {}
    for key, label in _HEALTH_SUBSYSTEM_LABELS.items():
        if key == "auth":
            subsystems_v2[key] = {
                "key": key,
                "status": "restricted",
                "label_zh": "公开只读访客模式（未登录管理员，非系统离线）",
                "last_success_at": None,
                "freshness_seconds": None,
                "data_freshness": "not_applicable",
                "error": None,
                "next_action_zh": "如需查看实时系统状态，请登录管理员账号。",
                "blocks_operations": False,
                "details": {
                    "viewer_role": "public",
                    "access_tier": "PUBLIC_READ_ONLY",
                    "gateway_auth_enabled": bool(auth_summary["gateway_auth_enabled"]),
                    "can_mutate": False,
                    "capabilities": capabilities,
                },
            }
        else:
            subsystems_v2[key] = {
                "key": key,
                "status": "unknown",
                "label_zh": f"{label}尚未完成实时检测",
                "last_success_at": None,
                "freshness_seconds": None,
                "data_freshness": "unknown",
                "error": "UNVERIFIED",
                "next_action_zh": "需由管理员或内部实时探针完成健康检测后再读取缓存。",
                "blocks_operations": False,
                "details": {
                    "observation_state": "UNVERIFIED",
                    "probe_mode": "unavailable",
                },
            }

    legacy_subsystems: Dict[str, Dict[str, Any]] = {}
    for key, label in (
        ("market_data", "行情与数据网关"),
        ("scheduler_worker", "后台调度"),
        ("email_push", "通知通道"),
        ("broker_trading", "交易风控"),
    ):
        legacy_subsystems[key] = {
            "status": "UNKNOWN",
            "label_zh": f"{label}尚未完成实时检测",
            "last_success_at": None,
            "error": "UNVERIFIED",
        }
    legacy_subsystems["auth_role"] = {
        "status": "PUBLIC_READ_ONLY",
        "label_zh": "公开只读访客模式",
        "gateway_auth_enabled": bool(auth_summary["gateway_auth_enabled"]),
        "viewer_role": "public",
        "capabilities": capabilities,
    }

    return {
        "app_name": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.ENVIRONMENT,
        "runtime_mode": auth_summary["runtime_mode"],
        "database_connected": None,
        "database_error": None,
        "database_url_masked": persistence_backend,
        "persistence_backend": persistence_backend,
        "cache_type": "未执行实时检测（无可用管理员健康快照）",
        "redis_configured": False,
        "redis_connected": None,
        "redis_error": "UNVERIFIED",
        "cache_stats": {"backend_mode": "unverified"},
        "resilience": {
            "provider_count": None,
            "cooldown_count": None,
            "probe_mode": "unavailable",
        },
        "auth_context": auth_summary,
        "subsystems": legacy_subsystems,
        "subsystems_v2": subsystems_v2,
        "probe_latency_ms": 0.0,
        "status": "UNKNOWN",
        "checked_at": now_iso,
        "probe_mode": "unavailable",
        "verification_state": "UNVERIFIED",
        "health_source": "none",
        "snapshot_age_seconds": None,
        "served_at": now_iso,
    }


def _collect_health_snapshot(request: Request) -> Dict[str, Any]:
    """Single-source-of-truth health assessment shared by /health and /diagnostics/export."""
    t0 = time.perf_counter()
    is_private = bool(getattr(request.state, "can_access_private_data", False))
    auth_summary = _resolve_viewer_auth_summary(request, is_private)
    runtime_mode = str(auth_summary["runtime_mode"])

    db_ok = True
    db_error = None
    try:
        with database.engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
    except Exception as e:
        db_ok = False
        db_error = type(e).__name__

    redis_info = _probe_redis()
    persistence_backend = "postgresql" if "postgres" in settings.DATABASE_URL.lower() else "sqlite_local"
    if is_private and runtime_mode != "local_research":
        db_masked = settings.DATABASE_URL.split("@")[-1] if "@" in settings.DATABASE_URL else "sqlite_local"
        resilience_payload = gateway.resilience.snapshot()
    elif runtime_mode == "local_research":
        db_masked = "sqlite_local"
        resilience_payload = gateway.resilience.snapshot()
    else:
        db_masked = persistence_backend
        snap = gateway.resilience.snapshot() or {}
        prov = snap.get("providers") if isinstance(snap, dict) else {}
        resilience_payload = {
            "provider_count": len(prov) if isinstance(prov, dict) else 0,
            "cooldown_count": sum(1 for v in prov.values() if isinstance(v, dict) and v.get("in_cooldown")) if isinstance(prov, dict) else 0,
        }

    subsystems = _build_public_safe_subsystems(
        db_ok=db_ok,
        redis_info=redis_info,
        is_private=is_private,
        auth_summary=auth_summary,
    )
    subsystems_v2 = _build_subsystems_v2(
        db_ok=db_ok,
        db_error=db_error,
        persistence_backend=persistence_backend,
        redis_info=redis_info,
        is_private=is_private,
        auth_summary=auth_summary,
        legacy_subsystems=subsystems,
    )
    probe_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    checked_at = datetime.now(timezone.utc).isoformat()
    snapshot = {
        "app_name": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.ENVIRONMENT,
        "runtime_mode": runtime_mode,
        "database_connected": db_ok,
        "database_error": db_error,
        "database_url_masked": db_masked,
        "persistence_backend": persistence_backend,
        "cache_type": redis_info["cache_type"],
        "redis_configured": redis_info["redis_configured"],
        "redis_connected": redis_info["redis_connected"],
        "redis_error": redis_info["redis_error"],
        "cache_stats": redis_info["cache_stats"],
        "resilience": resilience_payload,
        "auth_context": auth_summary,
        "subsystems": subsystems,
        "subsystems_v2": subsystems_v2,
        "probe_latency_ms": probe_ms,
        "status": _derive_overall_health_status(db_ok=db_ok, subsystems_v2=subsystems_v2),
        "checked_at": checked_at,
        "probe_mode": "live",
        "verification_state": "VERIFIED",
        "health_source": "live_probe",
        "snapshot_age_seconds": 0.0,
        "served_at": checked_at,
    }
    _remember_public_health_snapshot(snapshot)
    return snapshot


def _collect_safe_worker_and_oms_summaries(db_ok: bool) -> tuple[Dict[str, Any], Dict[str, Any]]:
    """Collect aggregate non-secret worker & OMS counts for diagnostics export (zero credentials/PII)."""
    worker_summary: Dict[str, Any] = {"jobs": {}, "active_leases_count": 0}
    oms_summary: Dict[str, Any] = {"order_status_counts": {}, "execution_fills_count": 0}
    if not db_ok:
        return worker_summary, oms_summary

    try:
        from models.monitor import BackgroundJobRun
        from services.realtime_monitor import ensure_durable_job_run_schema

        ensure_durable_job_run_schema()
        with database.SessionLocal() as db:
            for jn in ("monitor_cycle", "daily_report", "market_sync", "weekly_digest", "train_ml"):
                row = (
                    db.query(BackgroundJobRun)
                    .filter_by(job_name=jn)
                    .order_by(BackgroundJobRun.id.desc())
                    .first()
                )
                if row is not None:
                    worker_summary["jobs"][jn] = {
                        "status": row.status,
                        "stage": getattr(row, "stage", None),
                        "attempts": int(getattr(row, "attempts", 1) or 1),
                        "heartbeat_at": row.heartbeat_at.isoformat() if getattr(row, "heartbeat_at", None) else None,
                        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
                        "duration_ms": row.duration_ms,
                    }
    except Exception:
        pass

    try:
        from models.trading import ExecutionFill, ExecutionOrder

        with database.SessionLocal() as db:
            counts: Dict[str, int] = {}
            for st in (
                "PENDING_CONFIRM",
                "SUBMITTED",
                "PARTIALLY_FILLED",
                "FILLED",
                "UNKNOWN_OUTCOME",
                "CANCEL_PENDING",
                "CANCEL_FAILED",
                "CANCELLED",
                "RISK_REJECTED",
                "FAILED",
            ):
                c = db.query(ExecutionOrder).filter_by(status=st).count()
                if c > 0:
                    counts[st] = c
            oms_summary["order_status_counts"] = counts
            try:
                oms_summary["execution_fills_count"] = db.query(ExecutionFill).count()
            except Exception:
                oms_summary["execution_fills_count"] = 0
    except Exception:
        pass

    return worker_summary, oms_summary


@router.get(
    "/health",
    response_model=SystemHealthResponse,
    response_model_exclude_unset=True,
)
def get_system_health(request: Request, response: Response):
    """
    Public-safe unified health check of database, cache, legacy 5 subsystems, and 9-key `subsystems_v2` (P0-03 / F21).
    Redacts internal DB hostnames when accessed by unauthenticated public visitors.
    """
    req_id, trace_id = get_or_init_request_correlation(request)
    response.headers["X-Request-Id"] = req_id
    response.headers["X-Trace-Id"] = trace_id
    if bool(getattr(request.state, "can_access_private_data", False)):
        return _collect_health_snapshot(request)

    cached_snapshot, snapshot_age_seconds = _read_cached_public_health_snapshot()
    if cached_snapshot is None or snapshot_age_seconds is None:
        return _build_unverified_health_snapshot()
    return _apply_cached_health_freshness(cached_snapshot, snapshot_age_seconds)


@router.get(
    "/diagnostics/export",
    response_model=DiagnosticsExportResponse,
    response_model_exclude_unset=True,
)
def export_redacted_diagnostics(request: Request, response: Response):
    """Export a secret-redacted diagnostics & 7-domain OTel telemetry bundle (zero secrets/tokens/cookies/tracebacks)."""
    req_id, trace_id = get_or_init_request_correlation(request)
    response.headers["X-Request-Id"] = req_id
    response.headers["X-Trace-Id"] = trace_id
    health_snap = _collect_health_snapshot(request)
    worker_sum, oms_sum = _collect_safe_worker_and_oms_summaries(bool(health_snap.get("database_connected")))
    return build_diagnostics_bundle(
        health_snapshot=health_snap,
        request=request,
        worker_summary=worker_sum,
        oms_summary=oms_sum,
    )


@router.get(
    "/reachability",
    response_model=ReachabilityProbeResponse,
    response_model_exclude_unset=True,
)
def get_reachability_probe(request: Request):
    """Lightweight multi-stage reachability & latency diagnostic probe (P0-01 / T01)."""
    t0 = time.perf_counter()
    db_ms = None
    db_ok = True
    t_db = time.perf_counter()
    try:
        with database.engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
        db_ms = round((time.perf_counter() - t_db) * 1000.0, 2)
    except Exception:
        db_ok = False
        db_ms = round((time.perf_counter() - t_db) * 1000.0, 2)

    t_cache = time.perf_counter()
    cache_stats = gateway.cache.stats()
    cache_ms = round((time.perf_counter() - t_cache) * 1000.0, 2)
    total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    is_private = bool(getattr(request.state, "can_access_private_data", False))
    auth_summary = _resolve_viewer_auth_summary(request, is_private)

    now_iso = datetime.now(timezone.utc).isoformat()
    return {
        "status": "REACHABLE" if db_ok else "DEGRADED_DB",
        "version": settings.APP_VERSION,
        "runtime_mode": auth_summary["runtime_mode"],
        "access_tier": auth_summary["access_tier"],
        "gateway_auth_enabled": auth_summary["gateway_auth_enabled"],
        "viewer_role": auth_summary["viewer_role"],
        "stages": {
            "api_process": {"ok": True},
            "database": {"ok": db_ok, "latency_ms": db_ms},
            "cache": {"ok": True, "latency_ms": cache_ms},
        },
        "stages_ms": {
            "db_ping_ms": db_ms,
            "cache_probe_ms": cache_ms,
            "total_backend_ms": total_ms,
        },
        "total_latency_ms": total_ms,
        "capabilities": {
            **auth_summary["capabilities"],
            "public_research": True,
            "public_screener": True,
            "public_backtest": True,
            "sse_quote_stream": True,
            "cache_backend": cache_stats.get("backend_mode", "memory_lru"),
        },
        "checked_at": now_iso,
        "server_time_utc": now_iso,
    }


@router.get(
    "/config",
    response_model=AppConfigEnvelopeResponse,
    response_model_exclude_unset=True,
)
def get_app_config():
    """
    Current persisted runtime configuration overrides.
    """
    cfg, persisted = load_runtime_config()
    return {
        "persisted": persisted,
        "config": cfg,
        "scope": SYNCABLE,
        "setting_scopes": dict(SETTING_SCOPE_MAP),
    }


@router.post(
    "/config",
    response_model=AppConfigUpdateResponse,
    response_model_exclude_unset=True,
)
def update_app_config(payload: Dict[str, Any] = Body(...)):
    """
    Validate, persist, and immediately apply weights or decision thresholds.
    Unknown keys are rejected instead of silently ignored.
    """
    if isinstance(payload, dict):
        for k in payload.keys():
            enforce_setting_write_scope(k)
    enforce_setting_write_scope("runtime_config")

    try:
        status_str, cfg, unknown, persisted = update_runtime_config(payload)
    except ConfigValidationError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": exc.code, "message": exc.message},
        )
    except Exception as exc:
        logger.error("Failed to persist config update: %s", exc)
        raise HTTPException(
            status_code=500,
            detail={"code": "CONFIG_SAVE_FAILED", "message": f"配置写入数据库失败：{type(exc).__name__}"},
        )

    # Ensure persisted runtime_config row carries SYNCABLE scope metadata
    try:
        ensure_settings_tables()
        with SessionLocal() as db:
            row = db.query(AppSetting).filter_by(key="runtime_config").first()
            if row is not None and row.scope != SYNCABLE:
                row.scope = SYNCABLE
                db.commit()
    except Exception:
        pass

    if status_str == "NO_CHANGE":
        return {
            "status": "NO_CHANGE",
            "persisted": persisted,
            "config": cfg,
            "rejected_keys": unknown or None,
            "scope": SYNCABLE,
            "message": "存在未识别的配置项或无有效变更，未做任何修改。",
        }

    return {
        "status": "UPDATED",
        "persisted": persisted,
        "config": cfg,
        "rejected_keys": unknown or None,
        "scope": SYNCABLE,
        "message": "配置已写入数据库并立即在评分与信号评估中生效。",
    }


@router.get(
    "/llm",
    response_model=LlmSettingsPublicResponse,
    response_model_exclude_unset=True,
)
def get_llm_settings():
    """Return masked server-side LLM configuration metadata (never exposes raw API keys — INV-07)."""
    from config import get_llm_settings_public

    out = get_llm_settings_public()
    out["scope"] = LOCAL_AUTHORITATIVE
    return out


@router.post(
    "/llm",
    response_model=LlmSettingsUpdateResponse,
    response_model_exclude_unset=True,
)
def update_llm_settings(payload: Dict[str, Any] = Body(...)):
    """Validate and persist server-side LLM configuration (raw key is stored server-side only)."""
    from config import save_llm_settings

    scope = enforce_setting_write_scope("llm_runtime_config")
    try:
        public_cfg = save_llm_settings(payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_LLM_CONFIG", "message": str(exc)},
        )
    except Exception as exc:
        logger.error("Failed to save LLM settings: %s", type(exc).__name__)
        raise HTTPException(
            status_code=500,
            detail={"code": "LLM_SAVE_FAILED", "message": f"LLM 配置写入失败：{type(exc).__name__}"},
        )

    public_cfg["scope"] = scope
    return {
        "status": "UPDATED",
        "llm": public_cfg,
        "scope": scope,
        "message": (
            "大模型配置已安全保存至服务端，研报与事件影响分析将自动启用 AI 解读。"
            if public_cfg.get("configured")
            else "配置已更新；当前未检测到有效 API Key，系统将使用免费的规则化证据简报模式。"
        ),
    }


@router.post(
    "/llm/test",
    response_model=LlmConnectionTestResponse,
    response_model_exclude_unset=True,
)
def test_llm_connection(payload: Dict[str, Any] = Body(default={})):
    """Execute a minimal live connectivity test against the configured (or draft) LLM endpoint."""
    import httpx
    from config import resolve_llm_config
    from research.service import sanitize_llm_error
    from security.url_guard import UnsafeOutboundUrlError, validate_outbound_url

    cfg = resolve_llm_config()
    provider = str(payload.get("provider") or cfg.get("active_provider") or "deepseek").strip().lower()
    saved_base_url = str(cfg.get("base_url") or "").strip().rstrip("/")
    draft_base_url = str(payload.get("base_url") or "").strip().rstrip("/")
    base_url = draft_base_url or saved_base_url
    model = str(payload.get("model") or cfg.get("active_model") or "").strip()
    draft_key = str(payload.get("api_key") or "").strip()
    # SEC-04: Never transmit stored server-side API key to a caller-modified base_url.
    base_url_changed = bool(draft_base_url and draft_base_url.lower() != saved_base_url.lower())
    api_key = draft_key if base_url_changed else (draft_key or str(cfg.get("api_key") or "").strip())
    timeout = float(cfg.get("timeout_seconds") or 15.0)

    if base_url_changed and not draft_key:
        return {
            "ok": False,
            "provider": provider,
            "model": model,
            "latency_ms": 0.0,
            "message": "更换接口地址测试时必须同时填入对应密钥（为防止密钥泄露，不会自动发送服务端已存密钥）。",
        }
    if not api_key:
        return {
            "ok": False,
            "provider": provider,
            "model": model,
            "latency_ms": 0.0,
            "message": "尚未配置 API Key，请先填写或通过环境变量设置后再测试。",
        }
    try:
        base_url = validate_outbound_url(base_url, label="大模型接口地址").rstrip("/")
    except UnsafeOutboundUrlError as exc:
        return {
            "ok": False,
            "provider": provider,
            "model": model,
            "latency_ms": 0.0,
            "message": str(exc),
        }

    t0 = time.perf_counter()
    try:
        if provider == "anthropic":
            resp = httpx.post(
                f"{base_url}/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "max_tokens": 8,
                    "messages": [{"role": "user", "content": "ping"}],
                },
                timeout=min(timeout, 15.0),
            )
        else:
            resp = httpx.post(
                f"{base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "max_tokens": 8,
                    "temperature": 0,
                    "messages": [{"role": "user", "content": "ping"}],
                },
                timeout=min(timeout, 15.0),
            )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        if resp.status_code == 200:
            return {
                "ok": True,
                "provider": provider,
                "model": model,
                "latency_ms": elapsed_ms,
                "message": f"连通成功（{provider} / {model}，耗时 {elapsed_ms} ms）。",
            }
        err_text = sanitize_llm_error(f"HTTP {resp.status_code}", api_key)
        return {
            "ok": False,
            "provider": provider,
            "model": model,
            "latency_ms": elapsed_ms,
            "message": f"接口返回异常：{err_text}",
        }
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        err_text = sanitize_llm_error(f"{type(exc).__name__}: {exc}", api_key)
        return {
            "ok": False,
            "provider": provider,
            "model": model,
            "latency_ms": elapsed_ms,
            "message": f"连接失败：{err_text}",
        }


@router.get(
    "/webhook",
    response_model=WebhookSettingsPublicResponse,
    response_model_exclude_unset=True,
)
def get_webhook_settings():
    """Return masked server-side Webhook configuration for trend delta alerts (INV-07)."""
    from trend.monitor import get_webhook_settings_public

    out = get_webhook_settings_public()
    out["scope"] = CLOUD_AUTHORITATIVE
    return out


@router.post(
    "/webhook",
    response_model=WebhookSettingsUpdateResponse,
    response_model_exclude_unset=True,
)
def update_webhook_settings(payload: Dict[str, Any] = Body(...)):
    """Persist server-side Webhook push configuration (Feishu/DingTalk/Bark/Telegram/JSON)."""
    from trend.monitor import save_webhook_settings

    scope = enforce_setting_write_scope("trend_webhook_config")
    try:
        public_cfg = save_webhook_settings(payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_WEBHOOK_CONFIG", "message": str(exc)},
        )
    public_cfg["scope"] = scope
    return {
        "status": "UPDATED",
        "webhook": public_cfg,
        "scope": scope,
        "message": (
            "Webhook 推送已保存并开启：仅当自选股出现新的缠论买卖点、中枢突破或共振翻转时才会推送。"
            if public_cfg.get("enabled")
            else "Webhook 配置已更新（当前未开启外部推送，仅保留站内未读提醒）。"
        ),
    }


@router.post(
    "/webhook/test",
    response_model=WebhookPushTestResponse,
    response_model_exclude_unset=True,
)
def test_webhook_push(payload: Dict[str, Any] = Body(default={})):
    """Send a test notification to verify Webhook reachability."""
    from trend.monitor import dispatch_webhook_message

    enforce_setting_write_scope("trend_webhook_config")
    override: Dict[str, Any] = {}
    if payload.get("provider"):
        override["provider"] = payload["provider"]
    if payload.get("url"):
        override["url"] = payload["url"]
    if payload.get("telegram_chat_id") is not None:
        override["telegram_chat_id"] = payload["telegram_chat_id"]

    return dispatch_webhook_message(
        title="Webhook 连通性测试",
        summary="这是一条来自 QuantPilot AI K线趋势工作台的测试推送（实际运行仅在出现新结构变化时触发）。",
        symbol="TEST",
        change_type="TEST_PING",
        override_cfg=override or None,
    )


@router.get(
    "/report",
    response_model=ReportSettingsPublicResponse,
    response_model_exclude_unset=True,
)
def get_daily_report_settings():
    """Return non-secret daily research report schedule, markets, recipients & email provider status."""
    from services.report_delivery import get_report_settings_public

    out = get_report_settings_public()
    out["scope"] = CLOUD_AUTHORITATIVE
    return out


@router.put(
    "/report",
    response_model=ReportSettingsUpdateResponse,
    response_model_exclude_unset=True,
)
def update_daily_report_settings(payload: Dict[str, Any] = Body(...)):
    """Persist daily report schedule, markets, recipients & channels (secrets remain env-only)."""
    from services.report_delivery import save_report_settings

    scope = enforce_setting_write_scope("daily_report_config")
    try:
        public_cfg = save_report_settings(payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_REPORT_SETTINGS", "message": str(exc)},
        )
    public_cfg["scope"] = scope
    return {
        "status": "UPDATED",
        "report": public_cfg,
        "scope": scope,
        "message": "每日投研日报投递设置已保存。",
    }


@router.put(
    "/{key}",
    response_model=SettingMutationResponse,
    response_model_exclude_unset=True,
)
def upsert_scoped_setting(key: str, payload: Dict[str, Any] = Body(...)):
    """Upsert a scoped setting record (LOCAL_AUTHORITATIVE or SYNCABLE allowed in local_research; CLOUD_AUTHORITATIVE requires cloud)."""
    clean_key = str(key or "").strip()
    if not clean_key or len(clean_key) > 64:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_SETTING_KEY", "message": "配置项键名无效。"},
        )
    scope = enforce_setting_write_scope(clean_key)
    canonical_key = normalize_canonical_setting_key(clean_key)
    value = payload.get("value") if isinstance(payload, dict) and "value" in payload else payload

    ensure_settings_tables()
    now_dt = datetime.now(timezone.utc)
    serialized = json.dumps(value, ensure_ascii=False)
    db = SessionLocal()
    try:
        row = db.query(AppSetting).filter_by(key=canonical_key).first()
        if row is None:
            row = AppSetting(key=canonical_key, value_json=serialized, scope=scope, updated_at=now_dt)
            db.add(row)
        else:
            row.value_json = serialized
            row.scope = scope
            row.updated_at = now_dt
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    return {
        "status": "UPDATED",
        "key": canonical_key,
        "scope": scope,
        "value": _sanitize_setting_value_for_response(canonical_key, value),
        "updated_at": now_dt.isoformat(),
    }
