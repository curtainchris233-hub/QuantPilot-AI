"""Registry & metadata catalog for all supported broker/exchange adapters."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Type

import httpx

from trading.brokers.base import BaseBrokerAdapter, BrokerAdapterError
from trading.brokers.binance import BinanceBrokerAdapter
from trading.brokers.ibkr import IbkrBrokerAdapter
from trading.brokers.local_paper import LocalPaperAdapter
from trading.brokers.longbridge import LongbridgeBrokerAdapter
from trading.brokers.okx import OkxBrokerAdapter

ADAPTER_CLASSES: Dict[str, Type[BaseBrokerAdapter]] = {
    "local_paper": LocalPaperAdapter,
    "okx": OkxBrokerAdapter,
    "binance": BinanceBrokerAdapter,
    "longbridge": LongbridgeBrokerAdapter,
    "ibkr": IbkrBrokerAdapter,
}

BROKER_CATALOG: List[Dict[str, Any]] = [
    {
        "broker": "local_paper",
        "name": "QuantPilot 本地模拟盘",
        "category": "SIMULATOR",
        "supported_markets": ["us_equity", "hk_equity", "a_share", "crypto"],
        "environments": ["PAPER"],
        "credential_fields": [],
        "config_fields": [],
        "security_note": "内置本地模拟账户，零真实资金风险，可用于全市场策略与硬风控演练。",
    },
    {
        "broker": "okx",
        "name": "OKX（欧易）",
        "category": "CRYPTO",
        "supported_markets": ["crypto"],
        "environments": ["TESTNET", "LIVE"],
        "credential_fields": [
            {"key": "api_key", "label": "API Key", "required": True},
            {"key": "api_secret", "label": "Secret Key", "required": True},
            {"key": "passphrase", "label": "Passphrase", "required": True},
        ],
        "config_fields": [],
        "security_note": "建议先在 OKX 开启「模拟交易」API（选择 TESTNET，自动附带 x-simulated-trading: 1）；实盘 Key 请关闭提币权限并绑定 IP 白名单。",
    },
    {
        "broker": "binance",
        "name": "币安（Binance）",
        "category": "CRYPTO",
        "supported_markets": ["crypto"],
        "environments": ["TESTNET", "LIVE"],
        "credential_fields": [
            {"key": "api_key", "label": "API Key", "required": True},
            {"key": "api_secret", "label": "Secret Key", "required": True},
        ],
        "config_fields": [],
        "security_note": "TESTNET 自动对接官方 Spot Testnet（testnet.binance.vision）；实盘 Key 切勿开启提币权限，一期仅支持现货。",
    },
    {
        "broker": "longbridge",
        "name": "长桥证券（Longbridge）",
        "category": "EQUITY",
        "supported_markets": ["us_equity", "hk_equity", "a_share"],
        "environments": ["PAPER", "LIVE"],
        "credential_fields": [
            {"key": "app_key", "label": "App Key", "required": True},
            {"key": "app_secret", "label": "App Secret", "required": True},
            {"key": "access_token", "label": "Access Token", "required": True},
        ],
        "config_fields": [
            {"key": "base_url", "label": "OpenAPI 地址（可选）", "placeholder": "https://openapi.longportapp.com"},
        ],
        "security_note": "在长桥开发者中心申请只读/交易权限 Token，推荐先以「仅只读同步」模式接入核对港美股持仓。",
    },
    {
        "broker": "ibkr",
        "name": "盈透证券（IBKR）",
        "category": "EQUITY",
        "supported_markets": ["us_equity", "hk_equity"],
        "environments": ["PAPER", "LIVE"],
        "credential_fields": [],
        "config_fields": [
            {"key": "gateway_url", "label": "Client Portal Gateway 地址", "placeholder": "https://localhost:5000/v1/api"},
            {"key": "account_code", "label": "账户编号（可选，自动识别）", "placeholder": "DU1234567"},
        ],
        "security_note": "IBKR 需先在本地运行官方 Client Portal Gateway 并登录认证（Paper 模拟账户以 DU 开头）。",
    },
]


def create_broker_adapter(
    broker: str,
    *,
    environment: str = "PAPER",
    credentials: Optional[Dict[str, str]] = None,
    config: Optional[Dict[str, Any]] = None,
    http_client: Optional[httpx.Client] = None,
) -> BaseBrokerAdapter:
    key = (broker or "").strip().lower()
    cls = ADAPTER_CLASSES.get(key)
    if cls is None:
        raise BrokerAdapterError(f"不支持的券商/交易所类型：{broker}", code="UNSUPPORTED_BROKER")
    if key == "local_paper":
        return cls(environment="PAPER", credentials=credentials, config=config)
    return cls(  # type: ignore[call-arg]
        environment=environment,
        credentials=credentials,
        config=config,
        http_client=http_client,
    )
