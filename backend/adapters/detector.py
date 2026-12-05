from pathlib import Path
from typing import Any, Dict

from adapters.uzi_skill_adapter import UziSkillAdapter
from adapters.vibe_research_adapter import VibeResearchAdapter
from adapters.vibe_trading_adapter import VibeTradingAdapter
from config import settings


class AdaptersDetector:
    """
    Detects and inspects upstream engines if available locally:
    - Vibe-Research (deterministic valuation/calc rules & optional upstream mount)
    - Vibe-Trading (honest fallback chains & broker capability matrix)
    - UZI-Skill (deterministic multi-school consensus & optional upstream mount)
    """

    @staticmethod
    def detect_all() -> Dict[str, Any]:
        return {
            "vibe_research": AdaptersDetector.check_vibe_research(),
            "vibe_trading": AdaptersDetector.check_vibe_trading(),
            "uzi_skill": AdaptersDetector.check_uzi_skill(),
        }

    @staticmethod
    def check_vibe_research() -> Dict[str, Any]:
        adapter = VibeResearchAdapter(root_path=Path(settings.ADAPTERS_VR_PATH))
        info = adapter.status()
        return {
            "available": info["available"],
            "path": info["path"],
            "status": info["status"],
            "mode": info["mode"],
            "version": info["version"],
            "features": info["features"],
            "capabilities": info["capabilities"],
        }

    @staticmethod
    def check_vibe_trading() -> Dict[str, Any]:
        adapter = VibeTradingAdapter(root_path=Path(settings.ADAPTERS_VT_PATH))
        info = adapter.status()
        return {
            "available": info["available"],
            "path": info["path"],
            "status": info["status"],
            "mode": info["mode"],
            "version": info["version"],
            "features": info["features"],
            "capabilities": info["capabilities"],
            "fallback_chains": info["fallback_chains"],
            "fallback_chains_semantics": info["fallback_chains_semantics"],
            "fallback_chain_status": info["fallback_chain_status"],
            "available_fallback_chains": info["available_fallback_chains"],
            "authorization_notice_zh": info["authorization_notice_zh"],
            "broker_connectors_count": info["broker_connectors_count"],
            "broker_connectors_semantics": info["broker_connectors_semantics"],
            "broker_connector_matrix": info["broker_connector_matrix"],
            "unimplemented_broker_connectors": info["unimplemented_broker_connectors"],
            "unimplemented_broker_connectors_count": info["unimplemented_broker_connectors_count"],
            "broker_connectors_notice_zh": info["broker_connectors_notice_zh"],
        }

    @staticmethod
    def check_uzi_skill() -> Dict[str, Any]:
        adapter = UziSkillAdapter(root_path=Path(settings.ADAPTERS_UZI_PATH))
        info = adapter.status()
        return {
            "available": info["available"],
            "path": info["path"],
            "status": info["status"],
            "mode": info["mode"],
            "version": info["version"],
            "features": info["features"],
            "capabilities": info["capabilities"],
            "investor_personas_loaded": info["investor_personas_loaded"],
        }
