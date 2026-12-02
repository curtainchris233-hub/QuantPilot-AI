"""Interactive Brokers (IBKR / 盈透证券) Client Portal Web API Adapter.

Connects to a local or private-network IBKR Client Portal Gateway
(default `https://localhost:5000/v1/api`). When the gateway is not running,
returns an explicit, actionable health message without failing silently.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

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

DEFAULT_IBKR_GATEWAY_URL = "https://localhost:5000/v1/api"


class IbkrBrokerAdapter(BaseBrokerAdapter):
    broker_id = "ibkr"
    display_name = "盈透证券（IBKR）"
    supported_markets = ("us_equity", "hk_equity")

    def __init__(
        self,
        *,
        environment: str = "PAPER",
        credentials: Optional[Dict[str, str]] = None,
        config: Optional[Dict[str, Any]] = None,
        http_client: Optional[httpx.Client] = None,
    ):
        super().__init__(environment=environment, credentials=credentials, config=config)
        cfg = config or {}
        from config import get_effective_runtime_mode
        from security.url_guard import validate_outbound_url

        raw_gw = str(cfg.get("gateway_url") or DEFAULT_IBKR_GATEWAY_URL).strip().rstrip("/")
        allow_local = get_effective_runtime_mode() != "cloud"
        self.gateway_url = validate_outbound_url(
            raw_gw,
            allow_localhost=allow_local,
            label="盈透网关地址",
        ).rstrip("/")
        self.account_code = str(cfg.get("account_code") or "").strip()
        self._injected_client = http_client

    def _verify_tls(self) -> bool:
        parsed = urlparse(self.gateway_url)
        # Local IBKR Client Portal Gateway uses a self-signed certificate on loopback only.
        if parsed.hostname in ("localhost", "127.0.0.1"):
            return False
        return True

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        body: Optional[Dict[str, Any]] = None,
    ) -> Any:
        url = f"{self.gateway_url}{path}"
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        session_cookie = (self.credentials.get("access_token") or "").strip()
        if session_cookie:
            headers["Authorization"] = f"Bearer {session_cookie}"

        close_after = self._injected_client is None
        client = self._injected_client or httpx.Client(timeout=8.0, verify=self._verify_tls())
        try:
            resp = client.request(
                method=method.upper(),
                url=url,
                headers=headers,
                params=params,
                json=body,
            )
            if resp.status_code >= 400:
                safe = sanitize_broker_error(
                    f"IBKR Gateway HTTP {resp.status_code}: {resp.text[:160]}",
                    (session_cookie,),
                )
                raise BrokerAdapterError(safe, code=f"IBKR_HTTP_{resp.status_code}")
            return resp.json()
        except BrokerAdapterError:
            raise
        except httpx.ConnectError as exc:
            raise BrokerAdapterError(
                f"无法连接 IBKR Client Portal Gateway（{self.gateway_url}），请先在本地启动官方网关并完成登录认证。",
                code="IBKR_GATEWAY_OFFLINE",
            ) from exc
        except Exception as exc:
            safe = sanitize_broker_error(f"IBKR 请求异常（{type(exc).__name__}）：{exc}", (session_cookie,))
            raise BrokerAdapterError(safe, code="IBKR_NETWORK_ERROR") from exc
        finally:
            if close_after:
                client.close()

    def _resolve_account_code(self) -> str:
        if self.account_code:
            return self.account_code
        accounts = self._request("GET", "/portfolio/accounts")
        if isinstance(accounts, list) and accounts:
            first = accounts[0]
            acct = str(first.get("accountId") or first.get("id") or "").strip()
            if acct:
                self.account_code = acct
                return acct
        raise BrokerAdapterError("IBKR 网关未返回可用账户编号（account_code）。", code="IBKR_NO_ACCOUNT")

    def test_connection(self) -> BrokerHealth:
        t0 = time.perf_counter()
        try:
            status = self._request("GET", "/iserver/auth/status")
            elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
            authenticated = bool(isinstance(status, dict) and status.get("authenticated"))
            connected = bool(isinstance(status, dict) and status.get("connected"))
            if not authenticated:
                return BrokerHealth(
                    ok=False,
                    broker=self.broker_id,
                    environment=self.environment,
                    latency_ms=elapsed,
                    message="IBKR Gateway 在线，但尚未完成浏览器登录认证（authenticated=false）。",
                    account_summary={"authenticated": authenticated, "connected": connected},
                )
            acct = self._resolve_account_code()
            return BrokerHealth(
                ok=True,
                broker=self.broker_id,
                environment=self.environment,
                latency_ms=elapsed,
                message=f"IBKR Client Portal Gateway 连通成功（账户 {acct}，已认证）。",
                account_summary={"account_code": acct, "authenticated": True, "connected": connected},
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
        acct = self._resolve_account_code()
        summary = self._request("GET", f"/portfolio/{acct}/summary")
        if not isinstance(summary, dict):
            return []
        net_liq = summary.get("netliquidation") or {}
        avail = summary.get("availablefunds") or summary.get("totalcashvalue") or {}
        ccy = str(net_liq.get("currency") or avail.get("currency") or "USD").upper()
        total = float(net_liq.get("amount") or 0.0)
        avail_amt = float(avail.get("amount") or total or 0.0)
        return [
            BrokerBalance(
                currency=ccy,
                total=round(total, 4),
                available=round(avail_amt, 4),
                frozen=0.0,
                usd_equivalent=round(total, 4) if ccy == "USD" else None,
            )
        ]

    def fetch_positions(self) -> List[BrokerPosition]:
        acct = self._resolve_account_code()
        rows = self._request("GET", f"/portfolio/{acct}/positions/0")
        if not isinstance(rows, list):
            return []
        positions: List[BrokerPosition] = []
        for item in rows:
            raw_sym = str(item.get("contractDesc") or item.get("ticker") or "").upper().split()[0]
            if not raw_sym:
                continue
            qty = float(item.get("position") or 0.0)
            if qty == 0:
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
            avg_cost = float(item.get("avgCost") or item.get("avgPrice") or 0.0)
            mkt_px = float(item.get("mktPrice") or avg_cost or 0.0)
            mv = float(item.get("mktValue") or (mkt_px * qty))
            upnl = float(item.get("unrealizedPnl") or (mv - avg_cost * qty))
            cost_basis = abs(avg_cost * qty)
            pnl_pct = round((upnl / cost_basis) * 100.0, 2) if cost_basis > 0 else 0.0
            positions.append(
                BrokerPosition(
                    symbol=canonical,
                    market=market,
                    currency=ccy,
                    quantity=round(qty, 4),
                    avg_cost=round(avg_cost, 4),
                    market_price=round(mkt_px, 4),
                    market_value=round(mv, 4),
                    unrealized_pnl=round(upnl, 4),
                    pnl_percent=pnl_pct,
                )
            )
        return positions

    def fetch_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        payload = self._request("GET", "/iserver/account/orders")
        rows = payload.get("orders") if isinstance(payload, dict) else []
        out: List[Dict[str, Any]] = []
        for r in rows or []:
            sym = str(r.get("ticker") or "").upper()
            if symbol and sym != symbol.upper():
                continue
            out.append(
                {
                    "broker_order_id": str(r.get("orderId") or ""),
                    "symbol": sym,
                    "side": str(r.get("side") or "").upper(),
                    "order_type": str(r.get("orderType") or "").upper(),
                    "price": float(r.get("price") or 0.0) if r.get("price") else None,
                    "quantity": float(r.get("totalSize") or r.get("remainingQuantity") or 0.0),
                    "filled_qty": float(r.get("filledQuantity") or 0.0),
                    "status": str(r.get("status") or "Submitted").upper(),
                }
            )
        return out

    def place_order(self, req: OrderRequest) -> OrderAck:
        acct = self._resolve_account_code()
        # Resolve IBKR conid via symbol search endpoint
        matches = self._request("GET", "/iserver/secdef/search", params={"symbol": req.symbol})
        conid = None
        if isinstance(matches, list) and matches:
            conid = matches[0].get("conid")
        if not conid:
            raise BrokerAdapterError(f"IBKR 未找到 {req.symbol} 对应的合约 conid。", code="IBKR_CONID_NOT_FOUND")

        order_body: Dict[str, Any] = {
            "acctId": acct,
            "conid": int(conid),
            "cOID": req.client_order_id[:40],
            "orderType": "MKT" if req.order_type.upper() == "MARKET" else "LMT",
            "side": req.side.upper(),
            "quantity": float(req.quantity),
            "tif": "DAY",
        }
        if order_body["orderType"] == "LMT":
            order_body["price"] = float(req.limit_price or req.reference_price)

        resp = self._request("POST", f"/iserver/account/{acct}/orders", body={"orders": [order_body]})
        first = resp[0] if isinstance(resp, list) and resp else (resp if isinstance(resp, dict) else {})
        # IBKR may return a precautionary reply prompt requiring /iserver/reply/{id}
        if isinstance(first, dict) and first.get("id") and not first.get("order_id"):
            reply_resp = self._request("POST", f"/iserver/reply/{first['id']}", body={"confirmed": True})
            first = reply_resp[0] if isinstance(reply_resp, list) and reply_resp else (reply_resp if isinstance(reply_resp, dict) else first)

        ord_id = str(first.get("order_id") or first.get("orderId") or req.client_order_id)
        return OrderAck(
            broker_order_id=ord_id,
            status="SUBMITTED",
            filled_qty=0.0,
            filled_avg_price=req.limit_price or req.reference_price,
            message=f"IBKR 委托已提交（order_id={ord_id}, conid={conid}）。",
            raw={"conid": conid, "account_code": acct},
        )

    def cancel_order(self, broker_order_id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        acct = self._resolve_account_code()
        self._request("DELETE", f"/iserver/account/{acct}/order/{broker_order_id}")
        return {"cancelled": True, "broker_order_id": broker_order_id, "account_code": acct}
