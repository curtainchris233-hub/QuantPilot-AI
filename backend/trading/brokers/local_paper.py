"""Local Paper Trading Adapter backed by QuantPilot's persisted SimulatedAccount ledger.

Preserves 100% compatibility with existing `/api/signals/portfolio` and `/api/signals/confirm-order`
endpoints while supporting multi-market equities + fractional crypto quantities through the
unified `BaseBrokerAdapter` contract.
"""

from __future__ import annotations

import math
import os
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from backtest.execution_model import (
    compute_leg_execution,
    resolve_market_execution_spec,
)
from data_gateway.gateway import gateway
from data_gateway.symbols import resolve_symbol_identity
import database as database_module
from database import ensure_default_account
from models.trade import PortfolioHolding, SimulatedOrder
from trading.brokers.base import (
    BaseBrokerAdapter,
    BrokerAdapterError,
    BrokerBalance,
    BrokerHealth,
    BrokerPosition,
    OrderAck,
    OrderRequest,
)


class LocalPaperAdapter(BaseBrokerAdapter):
    broker_id = "local_paper"
    display_name = "QuantPilot 本地模拟盘"
    supported_markets = ("us_equity", "hk_equity", "a_share", "crypto")

    def test_connection(self) -> BrokerHealth:
        t0 = time.perf_counter()
        db = database_module.SessionLocal()
        try:
            acct = ensure_default_account(db)
            holdings_cnt = db.query(PortfolioHolding).count()
            elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
            return BrokerHealth(
                ok=True,
                broker=self.broker_id,
                environment="PAPER",
                latency_ms=elapsed,
                message=f"本地模拟账户正常（可用资金 {acct.base_currency} {acct.cash:,.2f}，当前持仓 {holdings_cnt} 个）。",
                account_summary={
                    "base_currency": acct.base_currency,
                    "cash": round(float(acct.cash), 2),
                    "holdings_count": holdings_cnt,
                },
            )
        finally:
            db.close()

    def fetch_balances(self) -> List[BrokerBalance]:
        db = database_module.SessionLocal()
        try:
            acct = ensure_default_account(db)
            cash = round(float(acct.cash), 4)
            return [
                BrokerBalance(
                    currency=acct.base_currency or "USD",
                    total=cash,
                    available=cash,
                    frozen=0.0,
                    usd_equivalent=cash if (acct.base_currency or "USD") == "USD" else None,
                )
            ]
        finally:
            db.close()

    MARK_PRICE_BAR_PERIOD = "5d"

    @classmethod
    def _resolve_mark_price(cls, symbol: str) -> Tuple[float, str, bool]:
        """Resolve the freshest trustworthy mark price for one holding.

        Returns `(price, source, is_stale)`. A cached fill price is NEVER treated as the
        current market price: when both the realtime quote and the last closed bar are
        missing, this returns `(0.0, "UNAVAILABLE", True)` so callers fail closed.
        """
        try:
            quote = gateway.get_quote(symbol) or {}
        except Exception:
            quote = {}
        if isinstance(quote, dict):
            quality = str(quote.get("quality_status") or "").strip().upper()
            contract_status = str(quote.get("status") or "").strip().upper()
            try:
                q_price = float(quote.get("price") or 0.0)
            except (TypeError, ValueError):
                q_price = 0.0
            if (
                q_price > 0.0
                and quality not in ("STALE", "UNAVAILABLE")
                and contract_status not in ("STALE", "UNAVAILABLE")
            ):
                return q_price, f"QUOTE_{quality or 'LIVE'}", False
        try:
            bars = (
                gateway.get_historical_bars(
                    symbol,
                    period=cls.MARK_PRICE_BAR_PERIOD,
                    interval="1d",
                    closed_only=True,
                )
                or []
            )
        except Exception:
            bars = []
        for bar in reversed(bars):
            try:
                close = float(bar.get("close") or 0.0)
            except (TypeError, ValueError):
                continue
            if close > 0.0:
                return close, "CLOSED_BAR", False
        return 0.0, "UNAVAILABLE", True

    def fetch_positions(self) -> List[BrokerPosition]:
        """Return holdings marked at the freshest trustworthy price (never a stale fill price)."""
        db = database_module.SessionLocal()
        try:
            rows = db.query(PortfolioHolding).all()
            out: List[BrokerPosition] = []
            marks_dirty = False
            for h in rows:
                if h.quantity <= 0:
                    continue
                try:
                    ident = resolve_symbol_identity(h.symbol)
                    market = ident["market"]
                    ccy = ident["currency"]
                except Exception:
                    market = "us_equity"
                    ccy = "USD"

                mark_price, mark_source, stale = self._resolve_mark_price(h.symbol)
                if mark_price <= 0.0:
                    # Nothing trustworthy available: keep the last recorded number so it
                    # stays explainable, but flag it stale so risk logic fails closed.
                    mark_price = float(h.current_price or 0.0) or float(h.avg_cost or 0.0)
                    stale = True

                mv = round(mark_price * float(h.quantity), 4)
                cost_basis = float(h.avg_cost) * float(h.quantity)
                upnl = round(mv - cost_basis, 4)
                pnl_pct = round((upnl / cost_basis) * 100.0, 2) if cost_basis > 0 else 0.0
                if not stale and (
                    abs(float(h.current_price or 0.0) - mark_price) > 1e-12
                    or abs(float(h.market_value or 0.0) - mv) > 1e-9
                ):
                    # Persist the refreshed mark so a later snapshot read cannot resurrect
                    # the fill-time price as if it were current.
                    h.current_price = mark_price
                    h.market_value = mv
                    h.unrealized_pnl = upnl
                    h.pnl_percent = pnl_pct
                    h.price_updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
                    marks_dirty = True
                out.append(
                    BrokerPosition(
                        symbol=h.symbol,
                        market=market,
                        currency=ccy,
                        quantity=round(float(h.quantity), 6),
                        avg_cost=round(float(h.avg_cost), 4),
                        market_price=round(mark_price, 4),
                        market_value=mv,
                        unrealized_pnl=upnl,
                        pnl_percent=pnl_pct,
                        price_stale=stale,
                        price_source=mark_source,
                    )
                )
            if marks_dirty:
                try:
                    db.commit()
                except Exception:
                    db.rollback()
            return out
        finally:
            db.close()

    def fetch_open_orders(self, symbol: Optional[str] = None) -> List[Dict[str, Any]]:
        db = database_module.SessionLocal()
        try:
            q = db.query(SimulatedOrder).filter(
                SimulatedOrder.status.in_(["SUBMITTED", "PARTIALLY_FILLED"])
            )
            if symbol:
                q = q.filter(SimulatedOrder.symbol == symbol.strip().upper())
            rows = q.order_by(SimulatedOrder.id.desc()).all()
            return [
                {
                    "broker_order_id": f"PAPER-{r.id}",
                    "client_order_id": r.idempotency_key,
                    "symbol": r.symbol,
                    "side": r.side,
                    "order_type": r.order_type,
                    "quantity": float(r.quantity or 0.0),
                    "price": float(r.price or 0.0),
                    "filled_price": float(r.filled_price) if r.filled_price is not None else None,
                    "status": r.status,
                    "note": r.note or "",
                }
                for r in rows
            ]
        finally:
            db.close()

    @staticmethod
    def _resolve_partial_fill_qty(req: OrderRequest) -> Optional[float]:
        """Determine whether a marketable LIMIT paper order hits simulated top-of-book depth."""
        if (req.order_type or "").upper() != "LIMIT":
            return None
        note = str(req.note or "")
        env_raw = os.environ.get("PAPER_PARTIAL_FILL_THRESHOLD_QTY", "").strip()
        threshold: Optional[float] = None
        if env_raw:
            try:
                parsed = float(env_raw)
                if parsed > 0:
                    threshold = parsed
            except ValueError:
                threshold = None
        triggered = "[PARTIAL_DEPTH]" in note or (threshold is not None and float(req.quantity) > threshold)
        if not triggered:
            return None
        qty = float(req.quantity)
        if (req.market or "").lower() == "crypto":
            partial = round(qty * 0.5, 6)
        elif (req.market or "").lower() == "a_share" and qty >= 200:
            partial = float((int(qty // 2) // 100) * 100)
            if partial <= 0:
                partial = 100.0
        else:
            partial = float(math.floor(qty * 0.5))
        if partial <= 0 or partial >= qty - 1e-9:
            return None
        return partial

    def place_order(self, req: OrderRequest) -> OrderAck:
        side = req.side.upper()
        if side not in ("BUY", "SELL"):
            raise BrokerAdapterError("交易方向必须为 BUY 或 SELL。", code="INVALID_SIDE")
        if req.quantity <= 0:
            raise BrokerAdapterError("委托数量必须大于 0。", code="INVALID_QUANTITY")

        order_type = (req.order_type or "MARKET").upper()
        market_ref_price = float(req.reference_price or 0.0)
        if market_ref_price <= 0:
            raise BrokerAdapterError("缺少服务端权威市价参考，拒绝撮合。", code="MARKET_QUOTE_UNAVAILABLE")

        limit_price = float(req.limit_price) if req.limit_price is not None and req.limit_price > 0 else None
        if order_type == "LIMIT" and limit_price is None:
            raise BrokerAdapterError("限价单必须指定大于 0 的限价。", code="INVALID_PRICE")

        is_resting_limit = False
        if order_type == "LIMIT" and limit_price is not None:
            if side == "BUY" and market_ref_price > limit_price:
                is_resting_limit = True
            elif side == "SELL" and market_ref_price < limit_price:
                is_resting_limit = True

        partial_qty = None if is_resting_limit else self._resolve_partial_fill_qty(req)
        exec_qty = float(partial_qty if partial_qty is not None else req.quantity)
        exec_spec = resolve_market_execution_spec(req.symbol)

        if order_type == "LIMIT" and limit_price is not None:
            exec_base = (
                min(limit_price, market_ref_price)
                if side == "BUY"
                else max(limit_price, market_ref_price)
            )
            leg = compute_leg_execution(
                side=side,
                desired_qty=exec_qty,
                raw_exec_price=exec_base,
                bar_volume=0.0,
                spec=exec_spec,
                realistic_costs=True,
                custom_slippage_pct=0.0,
                enforce_volume_cap=False,
            )
            raw_fill = float(leg["fill_price"])
            fill_price = round(
                min(limit_price, raw_fill) if side == "BUY" else max(limit_price, raw_fill),
                6,
            )
            notional = round(fill_price * exec_qty, 4)
            if abs(fill_price - raw_fill) <= 1e-9:
                fee = round(float(leg["fee"]), 4)
            else:
                comm = max(notional * exec_spec.commission_rate, exec_spec.min_commission) if notional > 0 else 0.0
                tax_rate = exec_spec.buy_tax_rate if side == "BUY" else exec_spec.sell_tax_rate
                fee = round(comm + notional * (tax_rate + exec_spec.transfer_fee_rate), 4)
            slippage_cost = round(abs(fill_price - exec_base) * exec_qty, 4)
            order_record_price = limit_price
        else:
            exec_base = market_ref_price
            leg = compute_leg_execution(
                side=side,
                desired_qty=exec_qty,
                raw_exec_price=exec_base,
                bar_volume=0.0,
                spec=exec_spec,
                realistic_costs=True,
                custom_slippage_pct=0.0,
                enforce_volume_cap=False,
            )
            fill_price = round(float(leg["fill_price"]), 6)
            notional = round(fill_price * exec_qty, 4)
            fee = round(float(leg["fee"]), 4)
            slippage_cost = round(float(leg["slippage_cost"]), 4)
            order_record_price = market_ref_price

        db = database_module.SessionLocal()
        try:
            acct = ensure_default_account(db)
            existing = db.query(SimulatedOrder).filter_by(idempotency_key=req.client_order_id).first()
            if existing is not None:
                existing_filled = 0.0 if existing.status in ("SUBMITTED", "CANCELLED") else float(existing.quantity or 0.0)
                return OrderAck(
                    broker_order_id=f"PAPER-{existing.id}",
                    status=str(existing.status or "FILLED"),
                    filled_qty=existing_filled,
                    filled_avg_price=float(existing.filled_price or 0.0) if existing_filled > 0 else 0.0,
                    fee=float(existing.commission or 0.0),
                    message="幂等命中既有模拟委托单。",
                )

            from services.fx_rates import infer_native_currency, serialize_fx_rates_anchor

            holding = db.query(PortfolioHolding).filter_by(symbol=req.symbol).first()
            now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
            native_ccy = infer_native_currency(req.symbol, req.currency)
            fx_anchor_str = serialize_fx_rates_anchor()

            # Unmarketable LIMIT order rests on the simulated book as SUBMITTED (cancellable / kill-switchable).
            if is_resting_limit:
                est_notional = round(order_record_price * float(req.quantity), 4)
                est_comm = (
                    max(est_notional * exec_spec.commission_rate, exec_spec.min_commission)
                    if est_notional > 0
                    else 0.0
                )
                est_tax_rate = exec_spec.buy_tax_rate if side == "BUY" else exec_spec.sell_tax_rate
                est_fee = round(
                    est_comm + est_notional * (est_tax_rate + exec_spec.transfer_fee_rate),
                    4,
                )
                if side == "BUY" and float(acct.cash) < est_notional + est_fee:
                    raise BrokerAdapterError(
                        f"本地模拟账户可用资金不足（挂单需 {est_notional + est_fee:,.2f}，可用 {acct.cash:,.2f}）。",
                        code="INSUFFICIENT_CASH",
                    )
                if side == "SELL" and (holding is None or float(holding.quantity) + 1e-9 < float(req.quantity)):
                    avail = float(holding.quantity) if holding else 0.0
                    raise BrokerAdapterError(
                        f"本地模拟账户持仓不足（计划卖出 {req.quantity}，当前持有 {avail}）。",
                        code="INSUFFICIENT_POSITION",
                    )
                sim_order = SimulatedOrder(
                    symbol=req.symbol,
                    side=side,
                    order_type=order_type,
                    quantity=float(req.quantity),
                    price=order_record_price,
                    filled_price=None,
                    status="SUBMITTED",
                    commission=0.0,
                    slippage=0.0,
                    notional=0.0,
                    cash_after=float(acct.cash),
                    currency=native_ccy,
                    entry_fx_json=fx_anchor_str,
                    idempotency_key=req.client_order_id,
                    note=(req.note or "限价委托已挂单，待市价触及限价成交。")[:250],
                    executed_at=now_naive,
                )
                db.add(sim_order)
                db.commit()
                db.refresh(sim_order)
                return OrderAck(
                    broker_order_id=f"PAPER-{sim_order.id}",
                    status="SUBMITTED",
                    filled_qty=0.0,
                    filled_avg_price=0.0,
                    fee=0.0,
                    message=f"本地模拟盘限价单已挂单（限价 {order_record_price:.4f}，服务端市价 {market_ref_price:.4f}）。",
                )

            if side == "BUY":
                total_cost = notional + fee
                if float(acct.cash) < total_cost:
                    raise BrokerAdapterError(
                        f"本地模拟账户可用资金不足（需 {total_cost:,.2f}，可用 {acct.cash:,.2f}）。",
                        code="INSUFFICIENT_CASH",
                    )
                acct.cash = round(float(acct.cash) - total_cost, 4)
                # Cost basis includes the BUY commission so that a later
                # realized/unrealized PnL never silently omits entry fees.
                # This matches backend/trading/journal.py:219-223 (round-trip net).
                unit_cost_incl_fee = (notional + fee) / max(exec_qty, 1e-9)
                if holding is None:
                    holding = PortfolioHolding(
                        symbol=req.symbol,
                        currency=native_ccy,
                        entry_fx_json=fx_anchor_str,
                        quantity=exec_qty,
                        avg_cost=round(unit_cost_incl_fee, 6),
                        current_price=fill_price,
                        market_value=notional,
                        unrealized_pnl=round(notional - (notional + fee), 4),
                        pnl_percent=round((fee / max(notional + fee, 1e-9)) * -100.0, 4),
                        price_updated_at=now_naive,
                    )
                    db.add(holding)
                else:
                    new_qty = float(holding.quantity) + exec_qty
                    new_cost = (
                        (float(holding.quantity) * float(holding.avg_cost)) + notional + fee
                    ) / new_qty
                    holding.currency = holding.currency or native_ccy
                    holding.entry_fx_json = holding.entry_fx_json or fx_anchor_str
                    holding.quantity = round(new_qty, 8)
                    holding.avg_cost = round(new_cost, 6)
                    holding.current_price = fill_price
                    holding.market_value = round(new_qty * fill_price, 4)
                    holding.price_updated_at = now_naive
            else:
                if holding is None or float(holding.quantity) + 1e-9 < float(req.quantity):
                    avail = float(holding.quantity) if holding else 0.0
                    raise BrokerAdapterError(
                        f"本地模拟账户持仓不足（计划卖出 {req.quantity}，当前持有 {avail}）。",
                        code="INSUFFICIENT_POSITION",
                    )
                proceeds = notional - fee
                acct.cash = round(float(acct.cash) + proceeds, 4)
                rem_qty = round(float(holding.quantity) - exec_qty, 8)
                if rem_qty <= 1e-8:
                    db.delete(holding)
                else:
                    holding.quantity = rem_qty
                    holding.current_price = fill_price
                    holding.market_value = round(rem_qty * fill_price, 4)
                    holding.price_updated_at = now_naive

            ack_status = "PARTIALLY_FILLED" if partial_qty is not None else "FILLED"
            note_text = str(req.note or "")
            if partial_qty is not None:
                rem_unfilled = round(float(req.quantity) - exec_qty, 8)
                note_text = f"{note_text} | 部分成交 {exec_qty}/{req.quantity}，余量 {rem_unfilled} 挂单待成交".strip(" |")

            sim_order = SimulatedOrder(
                symbol=req.symbol,
                side=side,
                order_type=order_type,
                quantity=exec_qty,
                price=order_record_price,
                filled_price=fill_price,
                status=ack_status,
                commission=fee,
                slippage=slippage_cost,
                notional=notional,
                cash_after=float(acct.cash),
                currency=native_ccy,
                entry_fx_json=fx_anchor_str,
                idempotency_key=req.client_order_id,
                note=note_text[:250],
                executed_at=now_naive,
            )
            db.add(sim_order)
            db.commit()
            db.refresh(sim_order)
            return OrderAck(
                broker_order_id=f"PAPER-{sim_order.id}",
                status=ack_status,
                filled_qty=exec_qty,
                filled_avg_price=fill_price,
                fee=fee,
                message=(
                    f"本地模拟盘已部分成交 {exec_qty}/{req.quantity} {req.symbol}（均价 {fill_price:.4f}），剩余挂单等待或可撤销。"
                    if partial_qty is not None
                    else f"本地模拟盘已按 {fill_price:.4f} 成交 {exec_qty} {req.symbol}。"
                ),
            )
        except BrokerAdapterError:
            db.rollback()
            raise
        except Exception as exc:
            db.rollback()
            raise BrokerAdapterError(f"本地模拟成交失败：{type(exc).__name__}", code="PAPER_EXEC_ERROR") from exc
        finally:
            db.close()

    def cancel_order(self, broker_order_id: str, symbol: Optional[str] = None) -> Dict[str, Any]:
        raw_id = str(broker_order_id or "").strip()
        sim_id: Optional[int] = None
        if raw_id.upper().startswith("PAPER-"):
            tail = raw_id[6:]
            if tail.isdigit():
                sim_id = int(tail)
        if sim_id is not None:
            db = database_module.SessionLocal()
            try:
                row = db.query(SimulatedOrder).filter_by(id=sim_id).first()
                if row is not None and row.status in ("SUBMITTED", "PARTIALLY_FILLED"):
                    prev_status = row.status
                    if prev_status == "SUBMITTED":
                        row.status = "CANCELLED"
                        row.note = (f"{row.note or ''} | 已撤单").strip(" |")[:250]
                    else:
                        row.status = "PARTIALLY_FILLED_CANCELLED"
                        row.note = (f"{row.note or ''} | 未成交余量已撤单").strip(" |")[:250]
                    db.commit()
                    return {
                        "cancelled": True,
                        "broker_order_id": raw_id,
                        "previous_status": prev_status,
                        "message": "本地模拟盘挂单/剩余未成交部分已撤销。",
                    }
            except Exception:
                db.rollback()
            finally:
                db.close()
        return {
            "cancelled": True,
            "broker_order_id": broker_order_id,
            "message": "本地模拟盘订单已取消标记。",
        }
