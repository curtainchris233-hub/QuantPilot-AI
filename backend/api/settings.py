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


@router.get("/health")
def get_system_health():
    """
    Health check of database, adapters, and server parameters.
    """
    db_ok = True
    db_error = None
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
    except Exception as e:  # noqa: BLE001
        db_ok = False
        db_error = type(e).__name__

    redis_info = _probe_redis()

    return {
        "app_name": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.ENVIRONMENT,
        "database_connected": db_ok,
        "database_error": db_error,
        "database_url_masked": settings.DATABASE_URL.split("@")[-1] if "@" in settings.DATABASE_URL else "sqlite_local",
        "cache_type": redis_info["cache_type"],
        "redis_configured": redis_info["redis_configured"],
        "redis_connected": redis_info["redis_connected"],
        "redis_error": redis_info["redis_error"],
        "cache_stats": redis_info["cache_stats"],
        "resilience": gateway.resilience.snapshot(),
        "status": "HEALTHY" if db_ok else "DEGRADED",
        "checked_at": datetime.now(timezone.utc).isoformat(),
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
