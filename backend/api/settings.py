import logging
from datetime import datetime, timezone
from typing import Dict, Any

from fastapi import APIRouter, Body, HTTPException

from adapters.detector import AdaptersDetector
from config import settings
from database import engine

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/settings", tags=["System Settings"])

# In-memory config overrides. These are NOT persisted: they reset on restart.
# The API says so explicitly via `persisted: false` so the UI cannot claim
# "已生效并保存".
CONFIG_STORE: Dict[str, Any] = {
    "default_universe": list(settings.DEFAULT_UNIVERSE),
    "benchmark": settings.DEFAULT_BENCHMARK,
    "scoring_weights": {
        "investment_weight": 0.50,
        "timing_weight": 0.50,
        "risk_penalty": 0.40,
    },
    "decision_thresholds": {
        "l2_min_investment": 75.0,
        "l2_min_timing": 68.0,
        "l2_max_risk": 45.0,
        "l1_max_risk_trigger": 75.0,
    },
    "updated_at": None,
}

WEIGHT_KEYS = set(CONFIG_STORE["scoring_weights"].keys())
THRESHOLD_KEYS = set(CONFIG_STORE["decision_thresholds"].keys())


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

    return {
        "app_name": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.ENVIRONMENT,
        "database_connected": db_ok,
        "database_error": db_error,
        "database_url_masked": settings.DATABASE_URL.split("@")[-1] if "@" in settings.DATABASE_URL else "sqlite_local",
        "cache_type": "Redis" if settings.USE_REDIS else "进程内缓存（非持久）",
        "status": "HEALTHY" if db_ok else "DEGRADED",
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/config")
def get_app_config():
    """
    Current runtime configuration overrides.
    """
    return {"persisted": False, "config": CONFIG_STORE}


@router.post("/config")
def update_app_config(payload: Dict[str, Any] = Body(...)):
    """
    Update weights or thresholds for this running process only.
    Unknown keys are rejected instead of silently ignored.
    """
    unknown: Dict[str, list] = {}

    if "scoring_weights" in payload:
        incoming = payload["scoring_weights"] or {}
        bad = [k for k in incoming if k not in WEIGHT_KEYS]
        if bad:
            unknown["scoring_weights"] = bad
        for k, v in incoming.items():
            if k in WEIGHT_KEYS:
                try:
                    CONFIG_STORE["scoring_weights"][k] = float(v)
                except (TypeError, ValueError):
                    raise HTTPException(
                        status_code=400,
                        detail={"code": "INVALID_VALUE", "message": f"{k} 必须为数字。"},
                    )

    if "decision_thresholds" in payload:
        incoming = payload["decision_thresholds"] or {}
        bad = [k for k in incoming if k not in THRESHOLD_KEYS]
        if bad:
            unknown["decision_thresholds"] = bad
        for k, v in incoming.items():
            if k in THRESHOLD_KEYS:
                try:
                    CONFIG_STORE["decision_thresholds"][k] = float(v)
                except (TypeError, ValueError):
                    raise HTTPException(
                        status_code=400,
                        detail={"code": "INVALID_VALUE", "message": f"{k} 必须为数字。"},
                    )

    if unknown and not (set(payload) - {"scoring_weights", "decision_thresholds"}):
        return {
            "status": "NO_CHANGE",
            "persisted": False,
            "config": CONFIG_STORE,
            "rejected_keys": unknown,
            "message": "存在未识别的配置项，未做任何修改。",
        }

    CONFIG_STORE["updated_at"] = datetime.now(timezone.utc).isoformat()
    return {
        "status": "UPDATED",
        "persisted": False,
        "config": CONFIG_STORE,
        "rejected_keys": unknown or None,
        "message": "已更新本次运行的内存配置；服务重启后恢复默认值。",
    }
