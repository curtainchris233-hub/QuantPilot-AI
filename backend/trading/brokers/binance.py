"""Binance Spot REST API Broker Adapter (Live + Official Spot Testnet).

Automatically routes `TESTNET` / `PAPER` to `https://testnet.binance.vision`
and `LIVE` to `https://api.binance.com`. Uses pure `httpx` + stdlib HMAC-SHA256.
"""

from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import httpx

from data_gateway.symbols import crypto_binance_symbol
from trading.brokers.base import (
    BaseBrokerAdapter,
    BrokerAdapterError,
    BrokerBalance,
    BrokerHealth,
    BrokerPosition,
    OrderAck,
    OrderRequest,
)
from trading.vault import sanitize_broker_error

BINANCE_LIVE_URL = "https://api.binance.com"
BINANCE_TESTNET_URL = "https://testnet.binance.vision"


class BinanceBrokerAdapter(BaseBrokerAdapter):
    broker_id = "binance"
    display_name = "币安（Binance）"
    supported_markets = ("crypto",)

    def __init__(
        self,
        *,
        environment: str = "TESTNET",
        credentials: Optional[Dict[str, str]] = None,
        config: Optional[Dict[str, Any]] = None,
        http_client: Optional[httpx.Client] = None,
    ):
        super().__init__(environment=environment, credentials=credentials, config=config)
        default_url = BINANCE_TESTNET_URL if self.is_testnet else BINANCE_LIVE_URL
        custom_url = str((config or {}).get("base_url") or "").strip().rstrip("/")
        if custom_url:
            from security.url_guard import validate_outbound_url

            custom_url = validate_outbound_url(custom_url, label="交易所接口地址").rstrip("/")
        self.base_url = custom_url or default_url
        self._injected_client = http_client

    @property
    def is_testnet(self) -> bool:
        return self.environment in ("PAPER", "TESTNET", "DEMO")

    def _secrets(self) -> tuple[str, str]:
        return (
            (self.credentials.get("api_key") or "").strip(),
            (self.credentials.get("api_secret") or "").strip(),
        )

    def _signed_request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> Any:
        api_key, api_secret = self._secrets()
        if not api_key or not api_secret:
            raise BrokerAdapterError(
                "币安凭证不完整：需要提供 API Key 与 API Secret。",
                code="MISSING_CREDENTIALS",
            )
        query_dict: Dict[str, Any] = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        query_dict["timestamp"] = int(time.time() * 1000)
        query_dict["recvWindow"] = 5000
        query_str = urlencode(query_dict)
        sig = hmac.new(api_secret.encode("utf-8"), query_str.encode("utf-8"), hashlib.sha256).hexdigest()
        full_url = f"{self.base_url}{path}?{query_str}&signature={sig}"
        headers = {"X-MBX-APIKEY": api_key, "Accept": "application/json"}

        close_after = self._injected_client is None
        client = self._injected_client or httpx.Client(timeout=10.0)
        try:
            resp = client.request(method=method.upper(), url=full_url, headers=headers)
            if resp.status_code >= 400:
                safe = sanitize_broker_error(
                    f"Binance HTTP {resp.status_code}: {resp.text[:160]}",
                    (api_key, api_secret),
                )
                raise BrokerAdapterError(safe, code=f"BINANCE_HTTP_{resp.status_code}")
            return resp.json()
        except BrokerAdapterError:
            raise
        except Exception as exc:
            safe = sanitize_broker_error(
                f"币安请求异常（{type(exc).__name__}）：{exc}",
                (api_key, api_secret),
            )
            raise BrokerAdapterError(safe, code="BINANCE_NETWORK_ERROR") from exc
        finally:
            if close_after:
                client.close()

    def test_connection(self) -> BrokerHealth:
        t0 = time.perf_counter()
        try:
            data = self._signed_request("GET", "/api/v3/account")
            elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
            can_trade = bool(data.get("canTrade", False))
            non_zero = [
                b for b in (data.get("balances") or [])
                if float(b.get("free") or 0) + float(b.get("locked") or 0) > 0
            ]
            env_label = "Spot Testnet" if self.is_testnet else "Spot Live"
            return BrokerHealth(
                ok=True,
                broker=self.broker_id,
                environment=self.environment,
                latency_ms=elapsed,
                message=f"币安 {env_label} 连通成功（可交易={can_trade}，非零币种 {len(non_zero)} 个）。",
                account_summary={"can_trade": can_trade, "assets_count": len(non_zero)},
            )
        except BrokerAdapterError as exc:
            elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
            return BrokerHealth(
                ok=False,
                broker=self.broker_id,
                environment=self.environment,
                latency_ms=elapsed,
                message=str(exc),
            )

    def fetch_balances(self) -> List[BrokerBalance]:
        data = self._signed_request("GET", "/api/v3/account")
        out: List[BrokerBalance] = []
        for row in data.get("balances") or []:
            asset = str(row.get("asset") or "").upper()
            free = float(row.get("free") or 0.0)
            locked = float(row.get("locked") or 0.0)
            total = free + locked
            if not asset or total <= 0:
                continue
            usd_eq = total if asset in ("USDT", "USDC", "USD", "FDUSD", "BUSD") else None
            out.append(
                BrokerBalance(
                    currency=asset,
                    total=round(total, 8),
                    available=round(free, 8),
                    frozen=round(locked, 8),
                    usd_equivalent=round(usd_eq, 4) if usd_eq is not None else None,
                )
            )
        return out

    def fetch_positions(self) -> List[BrokerPosition]:
        balances = self.fetch_balances()
        stable = {"USDT", "USDC", "USD", "FDUSD", "BUSD"}
        positions: List[BrokerPosition] = []
        for bal in balances:
            if bal.currency in stable or bal.total <= 0:
                continue
            positions.append(
                BrokerPosition(
                    symbol=f"{bal.currency}-USDT",
                    market="crypto",
                    currency="USDT",
                    quantity=round(bal.total, 8),
                    avg_cost=0.0,
                    market_price=0.0,
                    market_value=0.0,
                    unrealized_pnl=0.0,
                    pnl_percent=0.0,
                )
            )
        return positions

    def fetch_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        params = {"symbol": crypto_binance_symbol(symbol)} if symbol else {}
        rows = self._signed_request("GET", "/api/v3/openOrders", params=params)
        if not isinstance(rows, list):
            return []
        return [
            {
                "broker_order_id": str(r.get("orderId") or ""),
                "client_order_id": str(r.get("clientOrderId") or ""),
                "symbol": str(r.get("symbol") or ""),
                "side": str(r.get("side") or "").upper(),
                "order_type": str(r.get("type") or "").upper(),
                "price": float(r.get("price") or 0.0) if r.get("price") else None,
                "quantity": float(r.get("origQty") or 0.0),
                "filled_qty": float(r.get("executedQty") or 0.0),
                "status": str(r.get("status") or "NEW").upper(),
            }
            for r in rows
        ]

    def place_order(self, req: OrderRequest) -> OrderAck:
        pair = crypto_binance_symbol(req.symbol)
        ord_type = "MARKET" if req.order_type.upper() == "MARKET" else "LIMIT"
        cl_id = "".join(ch for ch in req.client_order_id if ch.isalnum() or ch in ("-", "_"))[:36]
        params: Dict[str, Any] = {
            "symbol": pair,
            "side": req.side.upper(),
            "type": ord_type,
            "quantity": f"{req.quantity:.8f}".rstrip("0").rstrip("."),
            "newClientOrderId": cl_id,
        }
        if ord_type == "LIMIT":
            px = req.limit_price or req.reference_price
            params["timeInForce"] = "GTC"
            params["price"] = f"{px:.6f}".rstrip("0").rstrip(".")

        resp = self._signed_request("POST", "/api/v3/order", params=params)
        ord_id = str(resp.get("orderId") or cl_id)
        raw_status = str(resp.get("status") or "NEW").upper()
        exec_qty = float(resp.get("executedQty") or 0.0)
        cum_quote = float(resp.get("cummulativeQuoteQty") or 0.0)
        avg_px = round(cum_quote / exec_qty, 6) if exec_qty > 0 and cum_quote > 0 else (req.limit_price or req.reference_price)
        norm_status = "FILLED" if raw_status == "FILLED" else "SUBMITTED"
        return OrderAck(
            broker_order_id=ord_id,
            status=norm_status,
            filled_qty=exec_qty,
            filled_avg_price=avg_px,
            message=f"币安现货委托已回报（status={raw_status}, orderId={ord_id}）。",
            raw={"symbol": pair, "testnet": self.is_testnet, "raw_status": raw_status},
        )

    def cancel_order(self, broker_order_id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        if not symbol:
            raise BrokerAdapterError("币安撤单需要提供交易对代码。", code="MISSING_SYMBOL")
        pair = crypto_binance_symbol(symbol)
        resp = self._signed_request(
            "DELETE",
            "/api/v3/order",
            params={"symbol": pair, "orderId": str(broker_order_id)},
        )
        return {
            "cancelled": True,
            "broker_order_id": str(resp.get("orderId") or broker_order_id),
            "status": str(resp.get("status") or "CANCELED"),
        }
