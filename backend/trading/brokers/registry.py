"""Registry & metadata catalog for all supported broker/exchange adapters."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Type

import httpx

from trading.brokers.base import (
    BaseBrokerAdapter,
    BrokerAdapterError,
    BrokerBalance,
    BrokerHealth,
    BrokerPosition,
    OrderAck,
    OrderRequest,
)
from trading.brokers.binance import BinanceBrokerAdapter
from trading.brokers.ibkr import IbkrBrokerAdapter
from trading.brokers.local_paper import LocalPaperAdapter
from trading.brokers.longbridge import LongbridgeBrokerAdapter
from trading.brokers.okx import OkxBrokerAdapter


class ManualImportedAdapter(BaseBrokerAdapter):
    """Local manual/CSV trade ledger adapter (strictly offline, never routes external orders)."""

    broker_id = "manual_imported"
    display_name = "手工录入 / CSV 导入实盘账本"
    supported_markets = ("us_equity", "hk_equity", "a_share", "crypto")

    def test_connection(self) -> BrokerHealth:
        currency = str(self.config.get("currency") or "USD").strip().upper()
        try:
            init_cash = float(self.config.get("initial_cash") or 0.0)
        except (TypeError, ValueError):
            init_cash = 0.0
        return BrokerHealth(
            ok=True,
            broker=self.broker_id,
            environment=self.environment or "MANUAL",
            latency_ms=0.1,
            message=f"本地手工录入 / CSV 导入账本就绪（初始现金 {currency} {init_cash:,.2f}，与模拟盘分账隔离）。",
            account_summary={"currency": currency, "initial_cash": round(init_cash, 4)},
        )

    def fetch_balances(self) -> List[BrokerBalance]:
        acct_id = self.config.get("account_id")
        if acct_id is not None:
            from trading.execution_service import reconcile_manual_ledger_account

            rec = reconcile_manual_ledger_account(int(acct_id), persist_snapshot=False)
            out: List[BrokerBalance] = []
            for ccy, amt in (rec.get("cash") or {}).items():
                val = round(float(amt), 4)
                out.append(
                    BrokerBalance(
                        currency=ccy,
                        total=val,
                        available=val,
                        frozen=0.0,
                        usd_equivalent=val if ccy == "USD" else None,
                    )
                )
            if out:
                return out
        currency = str(self.config.get("currency") or "USD").strip().upper()
        try:
            init_cash = round(float(self.config.get("initial_cash") or 0.0), 4)
        except (TypeError, ValueError):
            init_cash = 0.0
        return [
            BrokerBalance(
                currency=currency,
                total=init_cash,
                available=init_cash,
                frozen=0.0,
                usd_equivalent=init_cash if currency == "USD" else None,
            )
        ]

    def fetch_positions(self) -> List[BrokerPosition]:
        acct_id = self.config.get("account_id")
        if acct_id is None:
            return []
        from trading.execution_service import reconcile_manual_ledger_account

        rec = reconcile_manual_ledger_account(int(acct_id), persist_snapshot=False)
        out: List[BrokerPosition] = []
        for pos in rec.get("positions") or []:
            qty = float(pos.get("quantity") or 0.0)
            if qty <= 1e-9:
                continue
            unvalued = pos.get("market_price") is None
            m_price = float(pos["market_price"]) if not unvalued else 0.0
            m_val = float(pos["market_value"]) if pos.get("market_value") is not None else 0.0
            upnl = float(pos["unrealized_pnl"]) if pos.get("unrealized_pnl") is not None else 0.0
            avg_cost = float(pos.get("avg_cost") or 0.0)
            cost_basis = avg_cost * qty
            pnl_pct = round((upnl / cost_basis) * 100.0, 2) if (not unvalued and cost_basis > 0) else 0.0
            out.append(
                BrokerPosition(
                    symbol=str(pos["symbol"]),
                    market=str(pos.get("market") or "us_equity"),
                    currency=str(pos.get("currency") or "USD"),
                    quantity=round(qty, 6),
                    avg_cost=round(avg_cost, 6),
                    market_price=round(m_price, 6),
                    market_value=round(m_val, 4),
                    unrealized_pnl=round(upnl, 4),
                    pnl_percent=pnl_pct,
                    price_stale=unvalued,
                    price_source=str(pos.get("price_source") or ("UNAVAILABLE" if unvalued else "MARK")),
                )
            )
        return out

    def fetch_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        return []

    def place_order(self, req: OrderRequest) -> OrderAck:
        raise BrokerAdapterError(
            "手工导入账本不连接外部撮合，请通过手工录入或 CSV 导入记录成交。",
            code="MANUAL_LEDGER_NO_EXECUTION",
        )

    def cancel_order(self, broker_order_id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        raise BrokerAdapterError(
            "手工导入账本无外部在途挂单可撤销。",
            code="MANUAL_LEDGER_NO_EXECUTION",
        )


ADAPTER_CLASSES: Dict[str, Type[BaseBrokerAdapter]] = {
    "local_paper": LocalPaperAdapter,
    "manual_imported": ManualImportedAdapter,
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
        "book_type": "local_paper",
        "access_mode": "TRADE_ENABLED",
        "supported_markets": ["us_equity", "hk_equity", "a_share", "crypto"],
        "environments": ["PAPER"],
        "credential_fields": [],
        "config_fields": [],
        "security_note": "内置本地模拟账户，零真实资金风险，可用于全市场策略与硬风控演练。",
    },
    {
        "broker": "manual_imported",
        "name": "手工录入 / CSV 导入实盘账本",
        "category": "MANUAL_LEDGER",
        "book_type": "manual_imported",
        "access_mode": "MANUAL_LEDGER",
        "supported_markets": ["us_equity", "hk_equity", "a_share", "crypto"],
        "environments": ["MANUAL"],
        "credential_fields": [],
        "config_fields": [
            {"key": "initial_cash", "label": "初始现金", "placeholder": "100000"},
            {"key": "currency", "label": "记账币种", "placeholder": "USD"},
        ],
        "security_note": "纯本地手工记账与券商 CSV 成交/分红/拆股/出入金导入账本，不连接外部交易接口、不存储 API 密钥，与本地模拟盘和虚拟盘严格分账隔离。",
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
    if key == "manual_imported":
        return cls(environment=(environment or "MANUAL"), credentials=credentials, config=config)
    return cls(  # type: ignore[call-arg]
        environment=environment,
        credentials=credentials,
        config=config,
        http_client=http_client,
    )
