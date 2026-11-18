from fastapi import APIRouter, Body
from typing import Dict, Any
from adapters.detector import AdaptersDetector
from config import settings
from database import engine

router = APIRouter(prefix="/api/settings", tags=["System Settings"])

# In-memory config state overrides
CONFIG_STORE = {
    "default_universe": settings.DEFAULT_UNIVERSE,
    "benchmark": settings.DEFAULT_BENCHMARK,
    "scoring_weights": {
        "investment_weight": 0.50,
        "timing_weight": 0.50,
        "risk_penalty": 0.40
    },
    "decision_thresholds": {
        "l2_min_investment": 75.0,
        "l2_min_timing": 68.0,
        "l2_max_risk": 45.0,
        "l1_max_risk_trigger": 75.0
    }
}

@router.get("/adapters")
def get_adapters_status():
    """
    Detects local integration status for Vibe-Research, Vibe-Trading, and UZI-Skill.
    """
    return AdaptersDetector.detect_all()

@router.get("/health")
def get_system_health():
    """
    Health check of database, adapters, and server parameters.
    """
    db_ok = True
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
    except Exception:
        db_ok = False

    return {
        "app_name": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.ENVIRONMENT,
        "database_connected": db_ok,
        "database_url_masked": settings.DATABASE_URL.split("@")[-1] if "@" in settings.DATABASE_URL else "sqlite_local",
        "cache_type": "Redis" if settings.USE_REDIS else "In-Memory LRU Cache",
        "status": "HEALTHY" if db_ok else "DEGRADED"
    }

@router.get("/config")
def get_app_config():
    """
    Get current configuration, weights, and thresholds.
    """
    return CONFIG_STORE

@router.post("/config")
def update_app_config(payload: Dict[str, Any] = Body(...)):
    """
    Update weights or thresholds.
    """
    if "scoring_weights" in payload:
        CONFIG_STORE["scoring_weights"].update(payload["scoring_weights"])
    if "decision_thresholds" in payload:
        CONFIG_STORE["decision_thresholds"].update(payload["decision_thresholds"])
    return {"status": "UPDATED", "config": CONFIG_STORE}
