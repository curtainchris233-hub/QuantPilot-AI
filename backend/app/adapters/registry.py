"""Central registry reporting health & mount status of all upstream adapters."""
from __future__ import annotations

from typing import Any, Dict, List

from app.adapters.uzi_skill_adapter import uzi_skill_adapter
from app.adapters.vibe_research_adapter import vibe_research_adapter
from app.adapters.vibe_trading_adapter import vibe_trading_adapter


def get_adapters_status() -> List[Dict[str, Any]]:
    return [
        vibe_research_adapter.status(),
        vibe_trading_adapter.status(),
        uzi_skill_adapter.status(),
    ]
