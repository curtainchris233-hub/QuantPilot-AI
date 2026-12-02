"""Longbridge (长桥证券) OpenAPI Broker Adapter (US / HK / CN Equities).

Implements Longbridge OpenAPI v1 REST HMAC-SHA1/SHA256 signature headers using pure `httpx`
(`X-Api-Key`, `X-Timestamp`, `Authorization`, `X-Api-Signature`), supporting balance sync,
stock position sync, today's open orders, and order placement/cancellation across US & HK markets.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlencode

import httpx

from data_gateway.symbols import resolve_symbol_identity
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

LONGBRIDGE_API_URL = "https://openapi.longportapp.com"


def to_longbridge_symbol(symbol: str) -> str:
    """Convert canonical QuantPilot ticker to Longbridge format (e.g. NVDA -> NVDA.US, 0700.HK -> 700.HK)."""
    ident = resolve_symbol_identity(symbol)
    canonical = ident["canonical"]
    market = ident["market"]
    if market == "us_equity":
        return f"{canonical}.US"
    if market == "hk_equity":
        num = int(canonical.split(".")[0])
        return f"{num}.HK"
    return canonical


class LongbridgeBrokerAdapter(BaseBrokerAdapter):
    broker_id = "longbridge"
    display_name = "长桥证券（Longbridge）"
    supported_markets = ("us_equity", "hk_equity", "a_share")

    def __init__(
        self,
        *,
        environment: str = "PAPER",
        credentials: Optional[Dict[str, str]] = None,
        config: Optional[Dict[str, Any]] = None,
        http_client: Optional[httpx.Client] = None,
    ):
        super().__init__(environment=environment, credentials=credentials, config=config)
        custom_url = str((config or {}).get("base_url") or "").strip().rstrip("/")
        if custom_url:
            from security.url_guard import validate_outbound_url

            custom_url = validate_outbound_url(custom_url, label="券商接口地址").rstrip("/")
        self.base_url = custom_url or LONGBRIDGE_API_URL
        self._injected_client = http_client

    def _secrets(self) -> tuple[str, str, str]:
        return (
            (self.credentials.get("app_key") or self.credentials.get("api_key") or "").strip(),
            (self.credentials.get("app_secret") or self.credentials.get("api_secret") or "").strip(),
            (self.credentials.get("access_token") or "").strip(),
        )

    def _signed_headers(
        self,
        method: str,
        path: str,
        query_str: str = "",
        body_str: str = "",
    ) -> Dict[str, str]:
        app_key, app_secret, access_token = self._secrets()
        if not app_key or not app_secret or not access_token:
            raise BrokerAdapterError(
                "长桥证券凭证不完整：需要提供 App Key、App Secret 与 Access Token。",
                code="MISSING_CREDENTIALS",
            )
        ts = f"{time.time():.3f}"
        canonical_headers = f"authorization:{access_token}\nx-api-key:{app_key}\nx-timestamp:{ts}\n"
        signed_headers = "authorization;x-api-key;x-timestamp"
        payload_hash = hashlib.sha1(body_str.encode("utf-8")).hexdigest() if body_str else ""
        canonical_req = f"{method.upper()}|{path}|{query_str}|{canonical_headers}|{signed_headers}|{payload_hash}"
        sign_str = f"HMAC-SHA256|{hashlib.sha1(canonical_req.encode('utf-8')).hexdigest()}"
        sig = hmac.new(app_secret.encode("utf-8"), sign_str.encode("utf-8"), hashlib.sha256).hexdigest()
        return {
            "Authorization": access_token,
            "X-Api-Key": app_key,
            "X-Timestamp": ts,
            "X-Api-Signature": f"HMAC-SHA256 SignedHeaders={signed_headers}, Signature={sig}",
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "application/json",
        }

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        body: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        secrets = self._secrets()
        query_dict = {k: v for k, v in (params or {}).items() if v is not None and v != ""}
        query_str = urlencode(sorted(query_dict.items())) if query_dict else ""
        body_str = json.dumps(body, separators=(",", ":")) if body is not None else ""
        headers = self._signed_headers(method, path, query_str=query_str, body_str=body_str)
        url = f"{self.base_url}{path}" + (f"?{query_str}" if query_str else "")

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
                safe = sanitize_broker_error(
                    f"Longbridge HTTP {resp.status_code}: {resp.text[:160]}",
                    secrets,
                )
                raise BrokerAdapterError(safe, code=f"LONGBRIDGE_HTTP_{resp.status_code}")
            payload = resp.json()
            if isinstance(payload, dict) and payload.get("code") not in (None, 0, "0"):
                msg = sanitize_broker_error(str(payload.get("message") or "接口错误"), secrets)
                raise BrokerAdapterError(f"长桥接口拒绝：{msg}", code="LONGBRIDGE_API_ERROR")
            return payload if isinstance(payload, dict) else {"data": payload}
        except BrokerAdapterError:
            raise
        except Exception as exc:
            safe = sanitize_broker_error(f"长桥请求异常（{type(exc).__name__}）：{exc}", secrets)
            raise BrokerAdapterError(safe, code="LONGBRIDGE_NETWORK_ERROR") from exc
        finally:
            if close_after:
                client.close()

    def test_connection(self) -> BrokerHealth:
        t0 = time.perf_counter()
        try:
            payload = self._request("GET", "/v1/asset/account")
            elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
            rows = (payload.get("data") or {}).get("list") or []
            currencies = [str(r.get("currency") or "") for r in rows if r.get("currency")]
            return BrokerHealth(
                ok=True,
                broker=self.broker_id,
                environment=self.environment,
                latency_ms=elapsed,
                message=f"长桥证券 OpenAPI 连通成功（账户币种：{', '.join(currencies) or 'USD/HKD'}）。",
                account_summary={"currencies": currencies, "accounts_count": len(rows)},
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
        payload = self._request("GET", "/v1/asset/account")
        rows = (payload.get("data") or {}).get("list") or []
        out: List[BrokerBalance] = []
        for r in rows:
            ccy = str(r.get("currency") or "USD").upper()
            total = float(r.get("net_assets") or r.get("total_cash") or 0.0)
            avail = float(r.get("total_cash") or r.get("buy_power") or 0.0)
            frozen = max(0.0, float(r.get("frozen_cash") or 0.0))
            out.append(
                BrokerBalance(
                    currency=ccy,
                    total=round(total, 4),
                    available=round(avail, 4),
                    frozen=round(frozen, 4),
                    usd_equivalent=round(total, 4) if ccy == "USD" else None,
                )
            )
        return out

    def fetch_positions(self) -> List[BrokerPosition]:
        payload = self._request("GET", "/v1/asset/stock")
        channels = (payload.get("data") or {}).get("list") or []
        positions: List[BrokerPosition] = []
        for ch in channels:
            for item in ch.get("stock_info") or []:
                raw_sym = str(item.get("symbol") or "").upper()
                if not raw_sym:
                    continue
                try:
                    ident = resolve_symbol_identity(raw_sym)
                    canonical = ident["canonical"]
                    market = ident["market"]
                    ccy = str(item.get("currency") or ident["currency"]).upper()
                except Exception:
                    canonical = raw_sym
                    market = "us_equity"
                    ccy = str(item.get("currency") or "USD").upper()
                qty = float(item.get("quantity") or 0.0)
                if qty <= 0:
                    continue
                cost = float(item.get("cost_price") or 0.0)
                mkt_px = float(item.get("market_price") or cost or 0.0)
                mv = round(mkt_px * qty, 4)
                cost_basis = cost * qty
                upnl = round(mv - cost_basis, 4) if cost_basis > 0 else 0.0
                pnl_pct = round((upnl / cost_basis) * 100.0, 2) if cost_basis > 0 else 0.0
                positions.append(
                    BrokerPosition(
                        symbol=canonical,
                        market=market,
                        currency=ccy,
                        quantity=round(qty, 4),
                        avg_cost=round(cost, 4),
                        market_price=round(mkt_px, 4),
                        market_value=mv,
                        unrealized_pnl=upnl,
                        pnl_percent=pnl_pct,
                    )
                )
        return positions

    def fetch_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        params = {"symbol": to_longbridge_symbol(symbol)} if symbol else {}
        payload = self._request("GET", "/v1/trade/order/today", params=params)
        rows = (payload.get("data") or {}).get("orders") or []
        return [
            {
                "broker_order_id": str(r.get("order_id") or ""),
                "symbol": str(r.get("symbol") or ""),
                "side": str(r.get("side") or "").upper(),
                "order_type": str(r.get("order_type") or "").upper(),
                "price": float(r.get("price") or 0.0) if r.get("price") else None,
                "quantity": float(r.get("quantity") or 0.0),
                "filled_qty": float(r.get("executed_quantity") or 0.0),
                "status": str(r.get("status") or "NEW").upper(),
            }
            for r in rows
        ]

    def place_order(self, req: OrderRequest) -> OrderAck:
        lb_sym = to_longbridge_symbol(req.symbol)
        ord_type = "MO" if req.order_type.upper() == "MARKET" else "LO"
        body: Dict[str, Any] = {
            "symbol": lb_sym,
            "order_type": ord_type,
            "side": "Buy" if req.side.upper() == "BUY" else "Sell",
            "submitted_quantity": str(int(req.quantity) if req.quantity == int(req.quantity) else req.quantity),
            "time_in_force": "Day",
            "remark": req.client_order_id[:64],
        }
        if ord_type == "LO":
            px = req.limit_price or req.reference_price
            body["submitted_price"] = f"{px:.4f}".rstrip("0").rstrip(".")

        payload = self._request("POST", "/v1/trade/order", body=body)
        ord_id = str((payload.get("data") or {}).get("order_id") or req.client_order_id)
        return OrderAck(
            broker_order_id=ord_id,
            status="SUBMITTED",
            filled_qty=0.0,
            filled_avg_price=req.limit_price or req.reference_price,
            message=f"长桥证券委托已提交（order_id={ord_id}, {lb_sym}）。",
            raw={"symbol": lb_sym},
        )

    def cancel_order(self, broker_order_id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        self._request("DELETE", "/v1/trade/order", body={"order_id": str(broker_order_id)})
        return {"cancelled": True, "broker_order_id": broker_order_id}
