import logging
from datetime import datetime, timezone
from typing import Dict, Any

from fastapi import APIRouter, Body, HTTPException

from adapters.detector import AdaptersDetector
from config import settings
from data_gateway.gateway import gateway
from database import engine
from runtime_config import (
    ConfigValidationError,
    load_runtime_config,
    update_runtime_config,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/settings", tags=["System Settings"])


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
    except Exception as exc:  # noqa: BLE001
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
            except Exception:  # noqa: BLE001
                pass


@router.get("/adapters")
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


import time
from fastapi import Request
from security.service_auth import gateway_auth_enabled


def _build_public_safe_subsystems(db_ok: bool, redis_info: Dict[str, Any], is_private: bool) -> Dict[str, Any]:
    """Build 5 independent subsystem status summaries without leaking private credentials or addresses (P0-03)."""
    auth_on = gateway_auth_enabled()
    access_tier = "LOCAL_DEV" if not auth_on else ("ADMIN" if is_private else "PUBLIC_READ_ONLY")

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
            from database import SessionLocal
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
        except Exception:  # noqa: BLE001
            pass

    mkt_status = "DOWN" if not db_ok else ("DEGRADED" if degraded_sources > 0 and healthy_sources == 0 else "HEALTHY")
    market_sub = {
        "status": mkt_status,
        "label_zh": "行情与数据网关正常" if mkt_status == "HEALTHY" else ("部分上游源冷却降级" if mkt_status == "DEGRADED" else "数据库不可达"),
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
    except Exception:  # noqa: BLE001
        pass

    last_monitor_at = None
    last_report_at = None
    last_monitor_status = "NEVER_RUN"
    if db_ok:
        try:
            from database import SessionLocal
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
        except Exception:  # noqa: BLE001
            pass

    sched_active = in_proc_running or bool(settings.MONITOR_ENABLED) or last_monitor_at is not None
    sched_status = "DEGRADED" if last_monitor_status == "FAILED" else ("HEALTHY" if sched_active else "IDLE")
    sched_sub = {
        "status": sched_status,
        "label_zh": "调度与后台巡检就绪" if sched_status == "HEALTHY" else ("最近一次巡检异常" if sched_status == "DEGRADED" else "外部定时触发待命"),
        "in_process_scheduler": in_proc_running,
        "monitor_enabled": bool(settings.MONITOR_ENABLED),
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
    except Exception:  # noqa: BLE001
        pass
    if db_ok:
        try:
            from services.report_delivery import get_daily_report_settings

            rcfg = get_daily_report_settings()
            report_enabled = bool(rcfg.get("enabled", report_enabled))
            send_time = str(rcfg.get("send_time") or send_time)
            report_tz = str(rcfg.get("timezone") or report_tz)
        except Exception:  # noqa: BLE001
            pass

    push_status = "READY" if configured_channels > 0 else "UNCONFIGURED"
    email_sub = {
        "status": push_status,
        "label_zh": f"已就绪 {configured_channels} 路通知通道" if configured_channels > 0 else "本地归档模式（未配置外发密钥）",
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
            from database import SessionLocal
            from models.trading import RiskPolicy

            with SessionLocal() as db:
                pol = db.query(RiskPolicy).order_by(RiskPolicy.id.asc()).first()
                if pol is not None:
                    exec_mode = str(pol.execution_mode or "READ_ONLY_PAPER")
                    kill_active = bool(pol.kill_switch_active)
        except Exception:  # noqa: BLE001
            pass

    broker_sub = {
        "status": "HALTED" if kill_active else "READY",
        "label_zh": "全局急停锁定中（Kill-Switch）" if kill_active else f"风控闸门在线（{exec_mode}）",
        "execution_mode": exec_mode,
        "kill_switch_active": kill_active,
    }

    # 5. Viewer auth & role tier
    auth_sub = {
        "status": access_tier,
        "label_zh": (
            "管理员已授权" if access_tier == "ADMIN"
            else ("公开只读访客模式" if access_tier == "PUBLIC_READ_ONLY" else "本地单机完整模式")
        ),
        "gateway_auth_enabled": auth_on,
        "viewer_role": "admin" if is_private else "public",
    }

    return {
        "market_data": market_sub,
        "scheduler_worker": sched_sub,
        "email_push": email_sub,
        "broker_trading": broker_sub,
        "auth_role": auth_sub,
    }


@router.get("/health")
def get_system_health(request: Request):
    """
    Public-safe unified health check of database, cache, and 5 independent subsystems (P0-03).
    Redacts internal DB hostnames when accessed by unauthenticated public visitors.
    """
    t0 = time.perf_counter()
    is_private = bool(getattr(request.state, "can_access_private_data", True))
    db_ok = True
    db_error = None
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
    except Exception as e:  # noqa: BLE001
        db_ok = False
        db_error = type(e).__name__

    redis_info = _probe_redis()
    persistence_backend = "postgresql" if "postgres" in settings.DATABASE_URL.lower() else "sqlite_local"
    if is_private:
        db_masked = settings.DATABASE_URL.split("@")[-1] if "@" in settings.DATABASE_URL else "sqlite_local"
        resilience_payload = gateway.resilience.snapshot()
    else:
        db_masked = persistence_backend
        snap = gateway.resilience.snapshot() or {}
        prov = snap.get("providers") if isinstance(snap, dict) else {}
        resilience_payload = {
            "provider_count": len(prov) if isinstance(prov, dict) else 0,
            "cooldown_count": sum(1 for v in prov.values() if isinstance(v, dict) and v.get("in_cooldown")) if isinstance(prov, dict) else 0,
        }

    subsystems = _build_public_safe_subsystems(db_ok=db_ok, redis_info=redis_info, is_private=is_private)
    auth_on = gateway_auth_enabled()
    probe_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    return {
        "app_name": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.ENVIRONMENT,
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
        "auth_context": {
            "gateway_auth_enabled": auth_on,
            "viewer_role": "admin" if is_private else "public",
            "access_tier": "LOCAL_DEV" if not auth_on else ("ADMIN" if is_private else "PUBLIC_READ_ONLY"),
        },
        "subsystems": subsystems,
        "probe_latency_ms": probe_ms,
        "status": "HEALTHY" if db_ok else "DEGRADED",
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/reachability")
def get_reachability_probe(request: Request):
    """Lightweight multi-stage reachability & latency diagnostic probe (P0-01 / T01)."""
    t0 = time.perf_counter()
    db_ms = None
    db_ok = True
    t_db = time.perf_counter()
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
        db_ms = round((time.perf_counter() - t_db) * 1000.0, 2)
    except Exception:  # noqa: BLE001
        db_ok = False
        db_ms = round((time.perf_counter() - t_db) * 1000.0, 2)

    t_cache = time.perf_counter()
    cache_stats = gateway.cache.stats()
    cache_ms = round((time.perf_counter() - t_cache) * 1000.0, 2)
    total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    is_private = bool(getattr(request.state, "can_access_private_data", True))

    now_iso = datetime.now(timezone.utc).isoformat()
    return {
        "status": "REACHABLE" if db_ok else "DEGRADED_DB",
        "version": settings.APP_VERSION,
        "gateway_auth_enabled": gateway_auth_enabled(),
        "viewer_role": "admin" if is_private else "public",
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
            "public_research": True,
            "public_screener": True,
            "public_backtest": True,
            "sse_quote_stream": True,
            "cache_backend": cache_stats.get("backend_mode", "memory_lru"),
        },
        "checked_at": now_iso,
        "server_time_utc": now_iso,
    }


@router.get("/config")
def get_app_config():
    """
    Current persisted runtime configuration overrides.
    """
    cfg, persisted = load_runtime_config()
    return {"persisted": persisted, "config": cfg}


@router.post("/config")
def update_app_config(payload: Dict[str, Any] = Body(...)):
    """
    Validate, persist, and immediately apply weights or decision thresholds.
    Unknown keys are rejected instead of silently ignored.
    """
    try:
        status, cfg, unknown, persisted = update_runtime_config(payload)
    except ConfigValidationError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": exc.code, "message": exc.message},
        )
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to persist config update: %s", exc)
        raise HTTPException(
            status_code=500,
            detail={"code": "CONFIG_SAVE_FAILED", "message": f"配置写入数据库失败：{type(exc).__name__}"},
        )

    if status == "NO_CHANGE":
        return {
            "status": "NO_CHANGE",
            "persisted": persisted,
            "config": cfg,
            "rejected_keys": unknown or None,
            "message": "存在未识别的配置项或无有效变更，未做任何修改。",
        }

    return {
        "status": "UPDATED",
        "persisted": persisted,
        "config": cfg,
        "rejected_keys": unknown or None,
        "message": "配置已写入数据库并立即在评分与信号评估中生效。",
    }


@router.get("/llm")
def get_llm_settings():
    """Return masked server-side LLM configuration metadata (never exposes raw API keys — INV-07)."""
    from config import get_llm_settings_public

    return get_llm_settings_public()


@router.post("/llm")
def update_llm_settings(payload: Dict[str, Any] = Body(...)):
    """Validate and persist server-side LLM configuration (raw key is stored server-side only)."""
    from config import save_llm_settings

    try:
        public_cfg = save_llm_settings(payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_LLM_CONFIG", "message": str(exc)},
        )
    except Exception as exc:  # noqa: BLE001
        logger.error("Failed to save LLM settings: %s", type(exc).__name__)
        raise HTTPException(
            status_code=500,
            detail={"code": "LLM_SAVE_FAILED", "message": f"LLM 配置写入失败：{type(exc).__name__}"},
        )

    return {
        "status": "UPDATED",
        "llm": public_cfg,
        "message": (
            "大模型配置已安全保存至服务端，研报与事件影响分析将自动启用 AI 解读。"
            if public_cfg.get("configured")
            else "配置已更新；当前未检测到有效 API Key，系统将使用免费的规则化证据简报模式。"
        ),
    }


@router.post("/llm/test")
def test_llm_connection(payload: Dict[str, Any] = Body(default={})):
    """Execute a minimal live connectivity test against the configured (or draft) LLM endpoint."""
    import time
    import httpx
    from config import resolve_llm_config
    from research.service import sanitize_llm_error

    cfg = resolve_llm_config()
    provider = str(payload.get("provider") or cfg.get("active_provider") or "deepseek").strip().lower()
    base_url = str(payload.get("base_url") or cfg.get("base_url") or "").strip().rstrip("/")
    model = str(payload.get("model") or cfg.get("active_model") or "").strip()
    draft_key = str(payload.get("api_key") or "").strip()
    api_key = draft_key or str(cfg.get("api_key") or "").strip()
    timeout = float(cfg.get("timeout_seconds") or 15.0)

    if not api_key:
        return {
            "ok": False,
            "provider": provider,
            "model": model,
            "latency_ms": 0.0,
            "message": "尚未配置 API Key，请先填写或通过环境变量设置后再测试。",
        }
    if not base_url.startswith(("http://", "https://")):
        return {
            "ok": False,
            "provider": provider,
            "model": model,
            "latency_ms": 0.0,
            "message": "Base URL 格式无效，必须以 http:// 或 https:// 开头。",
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
    except Exception as exc:  # noqa: BLE001
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        err_text = sanitize_llm_error(f"{type(exc).__name__}: {exc}", api_key)
        return {
            "ok": False,
            "provider": provider,
            "model": model,
            "latency_ms": elapsed_ms,
            "message": f"连接失败：{err_text}",
        }


@router.get("/webhook")
def get_webhook_settings():
    """Return masked server-side Webhook configuration for trend delta alerts (INV-07)."""
    from trend.monitor import get_webhook_settings_public

    return get_webhook_settings_public()


@router.post("/webhook")
def update_webhook_settings(payload: Dict[str, Any] = Body(...)):
    """Persist server-side Webhook push configuration (Feishu/DingTalk/Bark/Telegram/JSON)."""
    from trend.monitor import save_webhook_settings

    try:
        public_cfg = save_webhook_settings(payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_WEBHOOK_CONFIG", "message": str(exc)},
        )
    return {
        "status": "UPDATED",
        "webhook": public_cfg,
        "message": (
            "Webhook 推送已保存并开启：仅当自选股出现新的缠论买卖点、中枢突破或共振翻转时才会推送。"
            if public_cfg.get("enabled")
            else "Webhook 配置已更新（当前未开启外部推送，仅保留站内未读提醒）。"
        ),
    }


@router.post("/webhook/test")
def test_webhook_push(payload: Dict[str, Any] = Body(default={})):
    """Send a test notification to verify Webhook reachability."""
    from trend.monitor import dispatch_webhook_message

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


@router.get("/report")
def get_daily_report_settings():
    """Return non-secret daily research report schedule, markets, recipients & email provider status."""
    from services.report_delivery import get_report_settings_public

    return get_report_settings_public()


@router.put("/report")
def update_daily_report_settings(payload: Dict[str, Any] = Body(...)):
    """Persist daily report schedule, markets, recipients & channels (secrets remain env-only)."""
    from services.report_delivery import save_report_settings

    try:
        public_cfg = save_report_settings(payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_REPORT_SETTINGS", "message": str(exc)},
        )
    return {
        "status": "UPDATED",
        "report": public_cfg,
        "message": "每日投研日报投递设置已保存。",
    }
