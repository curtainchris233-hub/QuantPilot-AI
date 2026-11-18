import os
from pathlib import Path
from typing import Dict, Any
from config import settings

class AdaptersDetector:
    """
    Detects and inspects upstream engines if available locally:
    - Vibe-Research (168 endpoints, 6-stage research, calc engine)
    - Vibe-Trading (28 data sources, 15+ broker profiles, Paper Trading)
    - UZI-Skill (66 evaluators, 22 dimensions, 242 rules)
    """

    @staticmethod
    def detect_all() -> Dict[str, Any]:
        results = {
            "vibe_research": AdaptersDetector.check_vibe_research(),
            "vibe_trading": AdaptersDetector.check_vibe_trading(),
            "uzi_skill": AdaptersDetector.check_uzi_skill(),
        }
        return results

    @staticmethod
    def check_vibe_research() -> Dict[str, Any]:
        path = Path(settings.ADAPTERS_VR_PATH)
        is_available = path.exists() and (path / "README.md").exists()
        features = []
        if is_available:
            if (path / "calc").exists():
                features.append("deterministic_calc_library")
            if (path / "backtest").exists():
                features.append("strict_gate_backtesting")
            if (path / "datasources").exists():
                features.append("168_data_endpoints")
        return {
            "available": is_available,
            "path": str(path),
            "status": "MOUNTED" if is_available else "STANDALONE_FALLBACK",
            "features": features
        }

    @staticmethod
    def check_vibe_trading() -> Dict[str, Any]:
        path = Path(settings.ADAPTERS_VT_PATH)
        is_available = path.exists() and (path / "pyproject.toml").exists()
        features = []
        if is_available:
            if (path / "agent" / "src" / "trading").exists():
                features.append("15_broker_connectors")
            if (path / "tools").exists():
                features.append("risk_xray_tools")
            if (path / "guides").exists():
                features.append("paper_trading_engine")
        return {
            "available": is_available,
            "path": str(path),
            "status": "MOUNTED" if is_available else "STANDALONE_FALLBACK",
            "features": features
        }

    @staticmethod
    def check_uzi_skill() -> Dict[str, Any]:
        path = Path(settings.ADAPTERS_UZI_PATH)
        is_available = path.exists() and (path / "SKILL.md").exists()
        features = []
        if is_available:
            if (path / "agents").exists():
                features.append("66_evaluator_panel")
            if (path / "commands").exists():
                features.append("22_institutional_methods")
            if (path / "rotate.py").exists():
                features.append("industry_capital_rotation")
        return {
            "available": is_available,
            "path": str(path),
            "status": "MOUNTED" if is_available else "STANDALONE_FALLBACK",
            "features": features
        }
