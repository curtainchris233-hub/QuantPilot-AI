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
