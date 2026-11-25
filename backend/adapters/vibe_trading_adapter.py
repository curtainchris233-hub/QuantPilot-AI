"""Vibe-Trading Engine Adapter (Standalone Core + Optional Upstream Mount).

Integrates:
1. Honest multi-market data source fallback chains matching genuinely
   implemented providers in `data_gateway.providers` (zero vaporware — MD-8).
2. Broker connector capability matrix with paper-first / mandate governance.
"""

from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import settings

_PROBE_LOCK = threading.RLock()

# Strictly reflects providers genuinely implemented in `data_gateway/providers.py`
# and `data_gateway/gateway.py` (MD-8: zero unimplemented vaporware providers).
FALLBACK_CHAINS: Dict[str, List[str]] = {
    "us_equity": ["yahoo_v8", "yfinance", "tencent", "stooq", "local_db"],
    "hk_equity": ["yahoo_v8", "tencent", "yfinance", "local_db"],
    "a_share": ["tencent", "yahoo_v8", "yfinance", "local_db"],
}

BROKER_CONNECTOR_MATRIX: List[Dict[str, Any]] = [
    {
        "id": "paper_builtin",
        "name": "QuantPilot Paper Engine",
        "markets": ["US", "HK", "CN"],
        "paper": True,
        "live": False,
        "requires_mandate": False,
        "status": "ACTIVE",
    },
    {
        "id": "ibkr",
        "name": "Interactive Brokers (IBKR)",
        "markets": ["US", "HK", "Global"],
        "paper": True,
        "live": True,
        "requires_mandate": True,
        "status": "ADAPTER_READY",
    },
    {
        "id": "alpaca",
        "name": "Alpaca Markets",
        "markets": ["US"],
        "paper": True,
        "live": True,
        "requires_mandate": True,
        "status": "ADAPTER_READY",
    },
    {
        "id": "longbridge",
        "name": "Longbridge (长桥证券)",
        "markets": ["US", "HK"],
        "paper": True,
        "live": True,
        "requires_mandate": True,
        "status": "ADAPTER_READY",
    },
    {
        "id": "futu",
        "name": "Futu OpenD (富途牛牛)",
        "markets": ["US", "HK", "CN"],
        "paper": True,
        "live": True,
        "requires_mandate": True,
        "status": "ADAPTER_READY",
    },
    {
        "id": "tiger",
        "name": "Tiger Brokers (老虎证券)",
        "markets": ["US", "HK"],
        "paper": True,
        "live": True,
        "requires_mandate": True,
        "status": "ADAPTER_READY",
    },
]


class VibeTradingAdapter:
    """Bridge to Vibe-Trading fallback routing & broker capability matrix."""

    def __init__(self, root_path: Optional[Path] = None) -> None:
        self.root_path: Path = (
            Path(root_path) if root_path is not None else Path(settings.ADAPTERS_VT_PATH)
        )
        self.mounted: bool = False
        self.version: str = "standalone-core"
        self.features: List[str] = []
        self._probe()

    def _probe(self) -> None:
        with _PROBE_LOCK:
            self.mounted = False
            self.version = "standalone-core"
            self.features = []

            if not self.root_path or not self.root_path.exists():
                return

            pyproject = self.root_path / "pyproject.toml"
            if not pyproject.exists():
                return

            self.mounted = True
            if (self.root_path / "agent" / "src" / "trading").exists():
                self.features.append("broker_connectors")
            if (self.root_path / "tools").exists():
                self.features.append("risk_xray_tools")
            if (self.root_path / "guides").exists():
                self.features.append("paper_trading_engine")

            try:
                txt = pyproject.read_text(encoding="utf-8")
                m = re.search(r'^version\s*=\s*"([^"]+)"', txt, re.M)
                if m:
                    self.version = m.group(1)
            except Exception:
                self.version = "0.1.x"

    def get_fallback_chain(self, market: str) -> List[str]:
        return list(FALLBACK_CHAINS.get(market, FALLBACK_CHAINS["us_equity"]))

    def get_fallback_chains(self) -> Dict[str, List[str]]:
        return {k: list(v) for k, v in FALLBACK_CHAINS.items()}

    def get_brokers(self) -> List[Dict[str, Any]]:
        return [dict(b) for b in BROKER_CONNECTOR_MATRIX]

    def status(self) -> Dict[str, Any]:
        return {
            "adapter": "vibe_trading",
            "available": self.mounted,
            "mounted": self.mounted,
            "status": "MOUNTED" if self.mounted else "STANDALONE_FALLBACK",
            "mode": "upstream_mounted" if self.mounted else "standalone_builtin",
            "version": self.version,
            "path": str(self.root_path),
            "features": list(self.features),
            "fallback_chains": self.get_fallback_chains(),
            "broker_connectors_count": len(BROKER_CONNECTOR_MATRIX),
            "capabilities": [
                "multi_source_fallback_routing",
                "paper_trading_signal_ledger",
                "mandate_gated_broker_matrix",
                "portfolio_risk_xray_metrics",
            ],
        }


vibe_trading_adapter = VibeTradingAdapter()
