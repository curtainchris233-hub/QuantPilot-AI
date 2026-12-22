"""Venue order and fill queries, including unknown execution outcomes."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import httpx

from data_gateway.symbols import crypto_okx_inst_id
from models.trading import ExecutionOrder
from trading.brokers.base import BrokerAdapterError


# ------------------------------------------------------------------
# Freeze-on-Unknown, Fill Deduplication & Venue Query Helpers (T01 / F22)
# ------------------------------------------------------------------


def _is_unknown_outcome_exception(exc: Exception) -> bool:
    """Classify ambiguous transport/timeout failures that MUST freeze the order as UNKNOWN_OUTCOME (HZ-08)."""
    ambiguous_types = (
        httpx.TimeoutException,
        httpx.ReadError,
        httpx.RemoteProtocolError,
        httpx.WriteError,
        TimeoutError,
        ConnectionResetError,
        BrokenPipeError,
    )
    if isinstance(exc, ambiguous_types) or isinstance(exc.__cause__, ambiguous_types):
        return True
    if isinstance(exc, BrokerAdapterError):
        code_u = str(exc.code or "").upper()
        if code_u in (
            "OKX_ORDER_REJECTED",
            "OKX_API_ERROR",
            "MISSING_CREDENTIALS",
            "MISSING_SYMBOL",
            "OKX_CANCEL_FAILED",
            "BINANCE_API_ERROR",
        ) or code_u.endswith(("_400", "_401", "_403", "_404", "_422")):
            return False
        if code_u in (
            "OKX_NETWORK_ERROR",
            "BINANCE_NETWORK_ERROR",
            "NETWORK_ERROR",
            "UPSTREAM_5XX",
            "TIMEOUT",
            "UNKNOWN_OUTCOME",
        ) or code_u.endswith(("_NETWORK_ERROR", "_502", "_503", "_504")):
            return True
    msg_l = str(exc or "").lower()
    return any(
        tok in msg_l
        for tok in (
            "timeout",
            "timed out",
            "readtimeout",
            "connecttimeout",
            "writetimeout",
            "pooltimeout",
            "remoteprotocolerror",
            "connection reset",
            "broken pipe",
            "http 502",
            "http 503",
            "http 504",
        )
    )


def _find_frozen_unknown_orders(db, account_id: int, symbol: str) -> List[ExecutionOrder]:
    """Return any unresolved UNKNOWN_OUTCOME orders freezing new submissions for (account_id, symbol)."""
    return (
        db.query(ExecutionOrder)
        .filter(
            ExecutionOrder.account_id == int(account_id),
            ExecutionOrder.symbol == str(symbol).strip().upper(),
            ExecutionOrder.status == "UNKNOWN_OUTCOME",
        )
        .order_by(ExecutionOrder.id.asc())
        .all()
    )


def _normalize_okx_cl_ord_id(client_order_id: Optional[str]) -> str:
    return "".join(ch for ch in str(client_order_id or "") if ch.isalnum())[:32]


def _query_venue_order(adapter: Any, ord_row: ExecutionOrder) -> Optional[Dict[str, Any]]:
    """Query authoritative order state from venue by broker_order_id or client_order_id."""
    if hasattr(adapter, "fetch_order"):
        try:
            res = adapter.fetch_order(
                broker_order_id=ord_row.broker_order_id,
                client_order_id=ord_row.client_order_id,
                symbol=ord_row.symbol,
            )
            if isinstance(res, dict):
                return res
        except Exception:
            return None

    if getattr(adapter, "broker_id", "") == "okx" and hasattr(adapter, "_request"):
        inst_id = crypto_okx_inst_id(ord_row.symbol)
        cl_id = _normalize_okx_cl_ord_id(ord_row.client_order_id)
        params: Dict[str, str] = {"instId": inst_id}
        if ord_row.broker_order_id:
            params["ordId"] = str(ord_row.broker_order_id)
        elif cl_id:
            params["clOrdId"] = cl_id
        else:
            return None
        try:
            payload = adapter._request("GET", "/api/v5/trade/order", params=params)
            rows = payload.get("data") or []
            if not rows:
                return {"_not_found": True}
            r = rows[0]
            return {
                "broker_order_id": str(r.get("ordId") or ""),
                "client_order_id": str(r.get("clOrdId") or ""),
                "state": str(r.get("state") or "").lower(),
                "filled_qty": float(r.get("accFillSz") or 0.0),
                "filled_avg_price": float(r.get("avgPx") or 0.0) if float(r.get("avgPx") or 0.0) > 0 else None,
                "quantity": float(r.get("sz") or 0.0),
                "raw": r,
            }
        except BrokerAdapterError as exc:
            msg = str(exc)
            if "51603" in msg or "does not exist" in msg.lower():
                return {"_not_found": True}
            return None
        except Exception:
            return None
    return None


def _query_venue_fills(adapter: Any, ord_row: ExecutionOrder) -> List[Dict[str, Any]]:
    """Query individual venue fills for an order so `ExecutionFill` can deduplicate by `venue_fill_id`."""
    if hasattr(adapter, "fetch_order_fills"):
        try:
            rows = adapter.fetch_order_fills(
                broker_order_id=ord_row.broker_order_id,
                client_order_id=ord_row.client_order_id,
                symbol=ord_row.symbol,
            )
            return [r for r in (rows or []) if isinstance(r, dict)]
        except Exception:
            return []

    if getattr(adapter, "broker_id", "") == "okx" and hasattr(adapter, "_request"):
        params: Dict[str, str] = {"instType": "SPOT"}
        if ord_row.broker_order_id:
            params["ordId"] = str(ord_row.broker_order_id)
        try:
            payload = adapter._request("GET", "/api/v5/trade/fills", params=params)
            raw_rows = payload.get("data") or []
        except Exception:
            return []

        norm_cl = _normalize_okx_cl_ord_id(ord_row.client_order_id)
        out: List[Dict[str, Any]] = []
        for r in raw_rows:
            if not isinstance(r, dict):
                continue
            r_ord_id = str(r.get("ordId") or "")
            r_cl_id = str(r.get("clOrdId") or "")
            if ord_row.broker_order_id and r_ord_id and r_ord_id != str(ord_row.broker_order_id):
                continue
            if not ord_row.broker_order_id and norm_cl and r_cl_id and r_cl_id != norm_cl:
                continue
            vf_id = str(r.get("tradeId") or r.get("fillId") or r.get("billId") or "").strip()
            if not vf_id:
                continue
            try:
                f_qty = float(r.get("fillSz") or r.get("fill_qty") or 0.0)
                f_px = float(r.get("fillPx") or r.get("fill_price") or 0.0)
                f_fee = abs(float(r.get("fee") or 0.0))
            except (TypeError, ValueError):
                continue
            if f_qty <= 0:
                continue
            out.append(
                {
                    "venue_fill_id": vf_id,
                    "broker_order_id": r_ord_id or ord_row.broker_order_id,
                    "client_order_id": r_cl_id or ord_row.client_order_id,
                    "fill_qty": f_qty,
                    "fill_price": f_px,
                    "fee": f_fee,
                    "fee_currency": str(r.get("feeCcy") or ord_row.currency or "USDT"),
                    "ts": r.get("ts"),
                    "raw": r,
                }
            )
        return out
    return []
