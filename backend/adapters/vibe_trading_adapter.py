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
from data_gateway.source_guard import provider_authorization_summary
from trading.brokers.registry import ADAPTER_CLASSES, BROKER_CATALOG

_PROBE_LOCK = threading.RLock()

# Strictly reflects providers genuinely implemented in `data_gateway/providers.py`
# and `data_gateway/gateway.py` (MD-8: zero unimplemented vaporware providers).
FALLBACK_CHAINS: Dict[str, List[str]] = {
    "us_equity": ["yahoo_v8", "yfinance", "tencent", "stooq", "local_db"],
    "hk_equity": ["yahoo_v8", "tencent", "yfinance", "local_db"],
    "a_share": ["tencent", "yahoo_v8", "yfinance", "local_db"],
}

_BROKER_MARKET_LABELS: Dict[str, str] = {
    "us_equity": "US",
    "hk_equity": "HK",
    "a_share": "CN",
    "crypto": "CRYPTO",
}

# These vendors were previously advertised as ready even though no adapter is
# registered for them. Keep the distinction explicit without counting them as
# available connectors.
_UNIMPLEMENTED_BROKER_CONNECTORS: List[Dict[str, Any]] = [
    {
        "id": "alpaca",
        "name": "Alpaca Markets",
        "markets": ["US"],
    },
    {
        "id": "futu",
        "name": "Futu OpenD (富途牛牛)",
        "markets": ["US", "HK", "CN"],
    },
    {
        "id": "tiger",
        "name": "Tiger Brokers (老虎证券)",
        "markets": ["US", "HK"],
    },
]

UNIMPLEMENTED_BROKER_CONNECTORS: List[Dict[str, Any]] = [
    {
        **item,
        "paper": False,
        "live": False,
        "requires_mandate": False,
        "registered": False,
        "status": "NOT_IMPLEMENTED",
    }
    for item in _UNIMPLEMENTED_BROKER_CONNECTORS
]


def _derive_broker_connector_matrix() -> List[Dict[str, Any]]:
    """Derive the capability matrix solely from registered broker adapters."""
    catalog_by_id = {
        str(item.get("broker") or "").strip().lower(): item
        for item in BROKER_CATALOG
        if str(item.get("broker") or "").strip()
    }
    matrix: List[Dict[str, Any]] = []
    for broker_id in ADAPTER_CLASSES:
        metadata = catalog_by_id.get(broker_id, {})
        environments = [
            str(env).strip().upper()
            for env in (metadata.get("environments") or [])
            if str(env).strip()
        ]
        live = "LIVE" in environments
        matrix.append(
            {
                "id": broker_id,
                "name": str(metadata.get("name") or broker_id),
                "category": str(metadata.get("category") or "UNKNOWN"),
                "markets": [
                    _BROKER_MARKET_LABELS.get(str(market).strip().lower(), str(market).upper())
                    for market in (metadata.get("supported_markets") or [])
                ],
                "environments": environments,
                "paper": any(env in {"PAPER", "TESTNET"} for env in environments),
                "live": live,
                "requires_mandate": live,
                "registered": True,
                "status": "ACTIVE" if broker_id == "local_paper" else "ADAPTER_READY",
            }
        )
    return matrix


BROKER_CONNECTOR_MATRIX: List[Dict[str, Any]] = _derive_broker_connector_matrix()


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

    def get_fallback_chain_status(self, market: str) -> List[Dict[str, Any]]:
        chain = FALLBACK_CHAINS.get(market, FALLBACK_CHAINS["us_equity"])
        return [
            {
                "provider": provider,
                "registered_order": index + 1,
                **provider_authorization_summary(provider),
            }
            for index, provider in enumerate(chain)
        ]

    def get_available_fallback_chain(self, market: str) -> List[str]:
        return [
            item["provider"]
            for item in self.get_fallback_chain_status(market)
            if item["fallback_allowed"] and item["production_network_allowed"]
        ]

    def get_fallback_chains_status(self) -> Dict[str, List[Dict[str, Any]]]:
        return {
            market: self.get_fallback_chain_status(market)
            for market in FALLBACK_CHAINS
        }

    def get_available_fallback_chains(self) -> Dict[str, List[str]]:
        return {
            market: self.get_available_fallback_chain(market)
            for market in FALLBACK_CHAINS
        }

    def get_brokers(self) -> List[Dict[str, Any]]:
        return [dict(b) for b in BROKER_CONNECTOR_MATRIX]

    def get_unimplemented_brokers(self) -> List[Dict[str, Any]]:
        return [dict(b) for b in UNIMPLEMENTED_BROKER_CONNECTORS]

    def status(self) -> Dict[str, Any]:
        broker_matrix = self.get_brokers()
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
            "fallback_chains_semantics": "REGISTERED_ORDER_NOT_LIVE_AVAILABILITY",
            "fallback_chain_status": self.get_fallback_chains_status(),
            "available_fallback_chains": self.get_available_fallback_chains(),
            "authorization_notice_zh": (
                "fallback_chains 只是已登记提供方的偏好顺序，不代表允许请求、"
                "可公开展示或当前可用；生产可调用项只以 available_fallback_chains 为准。"
            ),
            "broker_connectors_count": len(broker_matrix),
            "broker_connectors_semantics": "REGISTERED_ADAPTERS_ONLY",
            "broker_connector_matrix": broker_matrix,
            "unimplemented_broker_connectors": self.get_unimplemented_brokers(),
            "unimplemented_broker_connectors_count": len(UNIMPLEMENTED_BROKER_CONNECTORS),
            "broker_connectors_notice_zh": (
                "仅注册表中存在真实适配器的券商计入可用连接器；"
                "未实现券商固定标记 NOT_IMPLEMENTED 且 live=false。"
            ),
            "capabilities": [
                "policy_gated_fallback_registry",
                "paper_trading_signal_ledger",
                "mandate_gated_broker_matrix",
                "portfolio_risk_xray_metrics",
            ],
        }


vibe_trading_adapter = VibeTradingAdapter()
