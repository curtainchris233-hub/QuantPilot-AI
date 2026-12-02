"""OKX V5 REST API Broker Adapter (Spot Live + Official Simulated Demo Trading).

Uses pure `httpx` + standard library HMAC-SHA256 / Base64 signing (zero heavy SDK dependencies).
Automatically sends `x-simulated-trading: 1` whenever `environment` is `PAPER` or `TESTNET`.
Never leaks `api_key`, `api_secret`, or `passphrase` in errors or logs (`INV-07`).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from data_gateway.symbols import crypto_okx_inst_id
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

OKX_BASE_URL = "https://www.okx.com"


class OkxBrokerAdapter(BaseBrokerAdapter):
    broker_id = "okx"
    display_name = "OKX（欧易）"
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
        custom_url = str((config or {}).get("base_url") or "").strip().rstrip("/")
        if custom_url:
            from security.url_guard import validate_outbound_url

            custom_url = validate_outbound_url(custom_url, label="交易所接口地址").rstrip("/")
        self.base_url = custom_url or OKX_BASE_URL
        self._injected_client = http_client

    @property
    def is_simulated(self) -> bool:
        return self.environment in ("PAPER", "TESTNET", "DEMO")

    def _secrets(self) -> tuple[str, str, str]:
        api_key = (self.credentials.get("api_key") or "").strip()
        api_secret = (self.credentials.get("api_secret") or "").strip()
        passphrase = (self.credentials.get("passphrase") or "").strip()
        return api_key, api_secret, passphrase

    def _sign_headers(self, method: str, request_path: str, body_str: str = "") -> Dict[str, str]:
        api_key, api_secret, passphrase = self._secrets()
        if not api_key or not api_secret or not passphrase:
            raise BrokerAdapterError(
                "OKX 凭证不完整：需要提供 API Key、API Secret 与 Passphrase。",
                code="MISSING_CREDENTIALS",
            )
        ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"
        prehash = f"{ts}{method.upper()}{request_path}{body_str}"
        digest = hmac.new(api_secret.encode("utf-8"), prehash.encode("utf-8"), hashlib.sha256).digest()
        sign = base64.b64encode(digest).decode("ascii")
        headers = {
            "OK-ACCESS-KEY": api_key,
            "OK-ACCESS-SIGN": sign,
            "OK-ACCESS-TIMESTAMP": ts,
            "OK-ACCESS-PASSPHRASE": passphrase,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if self.is_simulated:
            headers["x-simulated-trading"] = "1"
        return headers

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, str]] = None,
        body: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        secrets = self._secrets()
        query = ""
        if params:
            pairs = [f"{k}={v}" for k, v in params.items() if v is not None and v != ""]
            if pairs:
                query = "?" + "&".join(pairs)
        request_path = f"{path}{query}"
        body_str = json.dumps(body, separators=(",", ":")) if body is not None else ""
        headers = self._sign_headers(method, request_path, body_str)
        url = f"{self.base_url}{request_path}"

        close_after = self._injected_client is None
        client = self._injected_client or httpx.Client(timeout=10.0)
        try:
            resp = client.request(
                method=method.upper(),
                url=url,
                headers=headers,
                content=body_str.encode("utf-8") if body_str else None,
            )
            if resp.status_code >= 400:
                safe = sanitize_broker_error(f"OKX HTTP {resp.status_code}: {resp.text[:160]}", secrets)
                raise BrokerAdapterError(safe, code=f"OKX_HTTP_{resp.status_code}")
            payload = resp.json()
            if not isinstance(payload, dict):
                raise BrokerAdapterError("OKX 返回数据格式异常。", code="OKX_MALFORMED")
            if str(payload.get("code", "")) != "0":
                msg = sanitize_broker_error(str(payload.get("msg") or "未知错误"), secrets)
                raise BrokerAdapterError(f"OKX 接口拒绝（code={payload.get('code')}）：{msg}", code="OKX_API_ERROR")
            return payload
        except BrokerAdapterError:
            raise
        except Exception as exc:
            safe = sanitize_broker_error(f"OKX 请求异常（{type(exc).__name__}）：{exc}", secrets)
            raise BrokerAdapterError(safe, code="OKX_NETWORK_ERROR") from exc
        finally:
            if close_after:
                client.close()

    def test_connection(self) -> BrokerHealth:
        t0 = time.perf_counter()
        try:
            payload = self._request("GET", "/api/v5/account/balance")
            elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
            rows = payload.get("data") or []
            total_eq = float(rows[0].get("totalEq") or 0.0) if rows else 0.0
            mode_label = "模拟盘 (Demo)" if self.is_simulated else "实盘 (Live)"
            return BrokerHealth(
                ok=True,
                broker=self.broker_id,
                environment=self.environment,
                latency_ms=elapsed,
                message=f"OKX {mode_label} 连通成功（账户总权益估值 ≈ USD {total_eq:,.2f}）。",
                account_summary={"total_eq_usd": round(total_eq, 2), "simulated": self.is_simulated},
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
        payload = self._request("GET", "/api/v5/account/balance")
        rows = payload.get("data") or []
        if not rows:
            return []
        details = rows[0].get("details") or []
        balances: List[BrokerBalance] = []
        for d in details:
            ccy = str(d.get("ccy") or "").upper()
            if not ccy:
                continue
            eq = float(d.get("eq") or 0.0)
            avail = float(d.get("availBal") or d.get("cashBal") or 0.0)
            frozen = float(d.get("frozenBal") or 0.0)
            eq_usd_raw = d.get("eqUsd")
            eq_usd = float(eq_usd_raw) if eq_usd_raw not in (None, "") else None
            if eq <= 0 and avail <= 0:
                continue
            balances.append(
                BrokerBalance(
                    currency=ccy,
                    total=round(eq, 8),
                    available=round(avail, 8),
                    frozen=round(frozen, 8),
                    usd_equivalent=round(eq_usd, 4) if eq_usd is not None else None,
                )
            )
        return balances

    def fetch_positions(self) -> List[BrokerPosition]:
        # Phase A is Spot-only: non-stablecoin spot balances act as spot holdings.
        balances = self.fetch_balances()
        stable = {"USDT", "USDC", "USD", "BUSD", "FDUSD"}
        positions: List[BrokerPosition] = []
        for bal in balances:
            if bal.currency in stable or bal.total <= 0:
                continue
            pair = f"{bal.currency}-USDT"
            mv = float(bal.usd_equivalent or 0.0)
            mkt_px = round(mv / bal.total, 6) if (mv > 0 and bal.total > 0) else 0.0
            positions.append(
                BrokerPosition(
                    symbol=pair,
                    market="crypto",
                    currency="USDT",
                    quantity=round(bal.total, 8),
                    avg_cost=mkt_px,
                    market_price=mkt_px,
                    market_value=round(mv, 4),
                    unrealized_pnl=0.0,
                    pnl_percent=0.0,
                )
            )
        return positions

    def fetch_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        params: Dict[str, str] = {"instType": "SPOT"}
        if symbol:
            params["instId"] = crypto_okx_inst_id(symbol)
        payload = self._request("GET", "/api/v5/trade/orders-pending", params=params)
        rows = payload.get("data") or []
        return [
            {
                "broker_order_id": str(r.get("ordId") or ""),
                "client_order_id": str(r.get("clOrdId") or ""),
                "symbol": str(r.get("instId") or ""),
                "side": str(r.get("side") or "").upper(),
                "order_type": str(r.get("ordType") or "").upper(),
                "price": float(r.get("px") or 0.0) if r.get("px") else None,
                "quantity": float(r.get("sz") or 0.0),
                "filled_qty": float(r.get("accFillSz") or 0.0),
                "status": str(r.get("state") or "live").upper(),
            }
            for r in rows
        ]

    def place_order(self, req: OrderRequest) -> OrderAck:
        inst_id = crypto_okx_inst_id(req.symbol)
        ord_type = "market" if req.order_type.upper() == "MARKET" else "limit"
        cl_id = "".join(ch for ch in req.client_order_id if ch.isalnum())[:32]
        body: Dict[str, Any] = {
            "instId": inst_id,
            "tdMode": "cash",
            "side": req.side.lower(),
            "ordType": ord_type,
            "sz": f"{req.quantity:.8f}".rstrip("0").rstrip("."),
            "clOrdId": cl_id,
        }
        if ord_type == "limit":
            px = req.limit_price or req.reference_price
            body["px"] = f"{px:.6f}".rstrip("0").rstrip(".")
        else:
            body["tgtCcy"] = "base_ccy"

        # Attach native stop-loss / take-profit bracket when provided on BUY spot order
        if req.side.upper() == "BUY" and (req.stop_loss_price or req.take_profit_price):
            algo: Dict[str, Any] = {}
            if req.stop_loss_price and req.stop_loss_price > 0:
                algo["slTriggerPx"] = f"{req.stop_loss_price:.6f}".rstrip("0").rstrip(".")
                algo["slOrdPx"] = "-1"
            if req.take_profit_price and req.take_profit_price > 0:
                algo["tpTriggerPx"] = f"{req.take_profit_price:.6f}".rstrip("0").rstrip(".")
                algo["tpOrdPx"] = "-1"
            if algo:
                body["attachAlgoOrds"] = [algo]

        payload = self._request("POST", "/api/v5/trade/order", body=body)
        rows = payload.get("data") or []
        first = rows[0] if rows else {}
        s_code = str(first.get("sCode") or "0")
        if s_code != "0":
            raise BrokerAdapterError(
                f"OKX 下单被拒（sCode={s_code}）：{first.get('sMsg') or '未知原因'}",
                code="OKX_ORDER_REJECTED",
            )
        ord_id = str(first.get("ordId") or cl_id)
        return OrderAck(
            broker_order_id=ord_id,
            status="SUBMITTED",
            filled_qty=0.0,
            filled_avg_price=req.limit_price or req.reference_price,
            message=f"OKX 现货委托已受理（ordId={ord_id}）。",
            raw={"instId": inst_id, "simulated": self.is_simulated},
        )

    def cancel_order(self, broker_order_id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        if not symbol:
            raise BrokerAdapterError("OKX 撤单需要提供交易对代码（instId）。", code="MISSING_SYMBOL")
        inst_id = crypto_okx_inst_id(symbol)
        payload = self._request(
            "POST",
            "/api/v5/trade/cancel-order",
            body={"instId": inst_id, "ordId": str(broker_order_id)},
        )
        rows = payload.get("data") or []
        first = rows[0] if rows else {}
        if str(first.get("sCode") or "0") != "0":
            raise BrokerAdapterError(
                f"OKX 撤单失败：{first.get('sMsg') or '未知原因'}",
                code="OKX_CANCEL_FAILED",
            )
        return {"cancelled": True, "broker_order_id": broker_order_id, "instId": inst_id}
