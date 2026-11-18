"""Vibe-Trading Engine Adapter (Standalone Core + Optional Upstream Mount).

Integrates:
1. Multi-market Data Source Fallback Chains (US / A-Share / HK)
2. 15+ Broker Connector Capability Matrix & Paper-First / Mandate Governance
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import settings

FALLBACK_CHAINS: Dict[str, List[str]] = {
    "us_equity": [
        "yahoo_v8",
        "yfinance",
        "tencent",
        "stooq",
        "finnhub",
        "tiingo",
        "fmp",
        "alphavantage",
        "local_cache",
    ],
    "a_share": [
        "tencent",
        "yfinance",
        "akshare",
        "eastmoney",
        "tushare",
        "local_cache",
    ],
    "hk_equity": [
        "tencent",
        "yahoo_v8",
        "yfinance",
        "akshare",
        "local_cache",
    ],
}

BROKER_CONNECTOR_MATRIX: List[Dict[str, Any]] = [
    {"id": "paper_builtin", "name": "QuantPilot Paper Engine", "markets": ["US", "HK", "CN"], "paper": True, "live": False, "requires_mandate": False, "phase_status": "active_phase1"},
    {"id": "ibkr", "name": "Interactive Brokers (IBKR)", "markets": ["US", "HK", "Global"], "paper": True, "live": True, "requires_mandate": True, "phase_status": "phase6_adapter_ready"},
    {"id": "alpaca", "name": "Alpaca Markets", "markets": ["US", "Crypto"], "paper": True, "live": True, "requires_mandate": True, "phase_status": "phase6_adapter_ready"},
    {"id": "longbridge", "name": "Longbridge (长桥证券)", "markets": ["US", "HK"], "paper": True, "live": True, "requires_mandate": True, "phase_status": "phase6_adapter_ready"},
    {"id": "futu", "name": "Futu OpenD (富途牛牛)", "markets": ["US", "HK", "CN"], "paper": True, "live": True, "requires_mandate": True, "phase_status": "phase6_adapter_ready"},
    {"id": "tiger", "name": "Tiger Brokers (老虎证券)", "markets": ["US", "HK"], "paper": True, "live": True, "requires_mandate": True, "phase_status": "phase6_adapter_ready"},
    {"id": "binance", "name": "Binance", "markets": ["Crypto"], "paper": True, "live": True, "requires_mandate": True, "phase_status": "phase6_adapter_ready"},
    {"id": "okx", "name": "OKX", "markets": ["Crypto"], "paper": True, "live": True, "requires_mandate": True, "phase_status": "phase6_adapter_ready"},
    {"id": "mt5", "name": "MetaTrader 5", "markets": ["Forex", "CFD"], "paper": True, "live": True, "requires_mandate": True, "phase_status": "phase6_adapter_ready"},
]


class VibeTradingAdapter:
    def __init__(self, root_path: Optional[Path] = None) -> None:
        self.root_path = root_path if root_path is not None else settings.resolved_vibe_trading
        self.mounted = False
        self.version = "standalone-core"
        self._probe()

    def _probe(self) -> None:
        if not self.root_path or not self.root_path.exists():
            return
        pyproject = self.root_path / "pyproject.toml"
        market_data_py = self.root_path / "agent" / "src" / "market_data.py"
        if pyproject.exists() and market_data_py.exists():
            self.mounted = True
            try:
                txt = pyproject.read_text(encoding="utf-8")
                m = re.search(r'^version\s*=\s*"([^"]+)"', txt, re.M)
                if m:
                    self.version = m.group(1)
            except Exception:
                self.version = "0.1.x"

    def get_fallback_chain(self, market: str) -> List[str]:
        return list(FALLBACK_CHAINS.get(market, FALLBACK_CHAINS["us_equity"]))

    def get_brokers(self) -> List[Dict[str, Any]]:
        return [dict(b) for b in BROKER_CONNECTOR_MATRIX]

    def status(self) -> Dict[str, Any]:
        return {
            "adapter": "vibe_trading",
            "mounted": self.mounted,
            "mode": "upstream_mounted" if self.mounted else "standalone_builtin",
            "version": self.version,
            "path": str(self.root_path) if self.root_path else None,
            "fallback_chains": FALLBACK_CHAINS,
            "broker_connectors_count": len(BROKER_CONNECTOR_MATRIX),
            "capabilities": [
                "multi_source_fallback_routing",
                "paper_trading_signal_ledger",
                "mandate_gated_broker_matrix",
                "portfolio_risk_xray_metrics",
            ],
        }


vibe_trading_adapter = VibeTradingAdapter()
