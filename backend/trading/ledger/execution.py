"""Venue submission, cancellation and execution order lifecycle."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import httpx

from models.trading import BrokerAccount, ExecutionOrder
from observability.telemetry import emit_structured_event, metrics_registry
from security.local_auth import enforce_local_paper_order_scope
from trading.brokers.base import BrokerAdapterError, OrderRequest
from trading.vault import sanitize_broker_error, vault

from . import _service, common
from .common import SessionLocal, _utcnow_naive, ensure_trading_tables
from .fills import _apply_order_fill_delta_to_strategy_position, record_execution_fills
from .leases import executor_lease_guard
from .serialization import _serialize_order
from .snapshots import _persist_snapshot
from .venue import _is_unknown_outcome_exception, _query_venue_fills, _query_venue_order


def _execute_order_row(
    db,
    order_row: ExecutionOrder,
    acct: BrokerAccount,
    req: OrderRequest,
    risk_dict: Dict[str, Any],
) -> Dict[str, Any]:
    creds = vault.decrypt_dict(acct.credentials_encrypted) if acct.credentials_encrypted else {}
    lease_key = f"oms:account:{acct.id}"
    with executor_lease_guard(lease_key, ttl_seconds=30, wait_seconds=0.25) as exec_lease:
        if not exec_lease.get("acquired"):
            holder = exec_lease.get("holder") or {}
            lease_msg = (
                f"EXECUTOR_LEASE_CONFLICT: 账户 {acct.name} 执行权租约正被其他执行器"
                f"（{holder.get('owner_id', 'another-executor')}）持有，已拒绝并发下单。"
            )[:300]
            order_row.status = "RISK_REJECTED"
            order_row.reject_reason = lease_msg
            db.commit()
            db.refresh(order_row)
            metrics_registry.increment(
                "trading",
                "oms_lease_conflicts_total",
                1.0,
                labels={"broker": acct.broker, "environment": acct.environment},
            )
            return {
                "duplicate": False,
                "lease_conflict": True,
                "order": _serialize_order(order_row),
                "risk_evaluation": {"allowed": False, "code": "EXECUTOR_LEASE_CONFLICT", "summary": lease_msg},
            }

        try:
            adapter = _service(common)._build_adapter(acct)
            ack = adapter.place_order(req)
            ack_filled = max(0.0, float(ack.filled_qty or 0.0))
            expected_qty = max(0.0, float(order_row.quantity or 0.0))
            order_row.broker_order_id = ack.broker_order_id
            if ack.status == "SUBMITTED" and 1e-9 < ack_filled < expected_qty - 1e-9:
                order_row.status = "PARTIALLY_FILLED"
            elif ack_filled >= expected_qty - 1e-9 and expected_qty > 0 and ack.status in ("SUBMITTED", "PARTIALLY_FILLED", "FILLED"):
                order_row.status = "FILLED"
            else:
                order_row.status = ack.status
            order_row.filled_qty = max(float(order_row.filled_qty or 0.0), ack_filled)
            order_row.filled_avg_price = ack.filled_avg_price
            order_row.fee = float(ack.fee or 0.0)
            order_row.reject_reason = None

            # Record explicit venue fill ID or local_paper immediate fill in ExecutionFill ledger
            ack_raw = ack.raw if isinstance(ack.raw, dict) else {}
            explicit_fill_id = ack_raw.get("tradeId") or ack_raw.get("fillId") or ack_raw.get("venue_fill_id")
            if ack_filled > 1e-9 and (explicit_fill_id or acct.broker == "local_paper"):
                vf_id = str(
                    explicit_fill_id
                    or f"local_paper:{order_row.client_order_id}:{ack.broker_order_id or 'fill'}"
                )
                record_execution_fills(
                    db,
                    order_row,
                    [
                        {
                            "venue_fill_id": vf_id,
                            "broker_order_id": ack.broker_order_id,
                            "client_order_id": order_row.client_order_id,
                            "fill_qty": ack_filled,
                            "fill_price": float(ack.filled_avg_price or order_row.limit_price or order_row.reference_price),
                            "fee": float(ack.fee or 0.0),
                            "fee_currency": order_row.currency,
                        }
                    ],
                )
            else:
                _apply_order_fill_delta_to_strategy_position(db, order_row)

            db.commit()
            db.refresh(order_row)
            metrics_registry.increment(
                "trading",
                "oms_orders_total",
                1.0,
                labels={"broker": acct.broker, "environment": acct.environment, "status": str(order_row.status).lower()},
            )

            # Refresh local_paper snapshot immediately so RiskGuard sees updated positions/cash
            if acct.broker == "local_paper":
                _persist_snapshot(db, acct, adapter.fetch_balances(), adapter.fetch_positions())
        except (BrokerAdapterError, httpx.HTTPError, TimeoutError, OSError) as exc:
            safe_err = sanitize_broker_error(str(exc), creds.values())
            if _is_unknown_outcome_exception(exc):
                # HZ-08 Freeze-on-Unknown: NEVER mark transport timeout as FAILED or retry blindly!
                order_row.status = "UNKNOWN_OUTCOME"
                order_row.reject_reason = f"UNKNOWN_OUTCOME_TIMEOUT: {safe_err}"[:300]
                db.commit()
                db.refresh(order_row)
                metrics_registry.increment(
                    "trading",
                    "oms_unknown_outcome_total",
                    1.0,
                    labels={"broker": acct.broker, "environment": acct.environment},
                )
                emit_structured_event(
                    "trading",
                    "order_unknown_outcome_frozen",
                    level="WARNING",
                    fields={
                        "broker": acct.broker,
                        "environment": acct.environment,
                        "status": "UNKNOWN_OUTCOME",
                    },
                )
                return {
                    "duplicate": False,
                    "unknown_outcome_frozen": True,
                    "order": _serialize_order(order_row),
                    "risk_evaluation": risk_dict,
                }
            error_code = str(getattr(exc, "code", "") or type(exc).__name__)[:64]
            order_row.status = "FAILED"
            order_row.reject_reason = f"{error_code}: {safe_err}"[:300]
            db.commit()
            db.refresh(order_row)
            metrics_registry.increment(
                "trading",
                "oms_orders_total",
                1.0,
                labels={"broker": acct.broker, "environment": acct.environment, "status": "failed"},
            )
            return {
                "duplicate": False,
                "order": _serialize_order(order_row),
                "risk_evaluation": risk_dict,
                "execution_error": {"code": error_code, "message": safe_err},
            }

    return {
        "duplicate": False,
        "order": _serialize_order(order_row),
        "risk_evaluation": risk_dict,
    }


def cancel_execution_order(order_id: int) -> Dict[str, Any]:
    """Cancel an order with full fill-race awareness (`CANCEL_PENDING` / `CANCEL_FAILED` / `FILLED` preservation)."""
    ensure_trading_tables()
    db = SessionLocal()
    try:
        order_row = db.query(ExecutionOrder).filter_by(id=order_id).first()
        if order_row is None:
            raise LookupError("委托单不存在。")
        acct_for_scope = db.query(BrokerAccount).filter_by(id=order_row.account_id).first()
        enforce_local_paper_order_scope(order_row, acct_for_scope)
        if order_row.status in ("FILLED", "CANCELLED", "RISK_REJECTED", "EXPIRED"):
            raise ValueError(f"订单当前状态为 {order_row.status}，不可撤销。")
        if order_row.status == "UNKNOWN_OUTCOME":
            raise ValueError("订单当前处于 UNKNOWN_OUTCOME 超时冻结态，请先执行账户对账核实券商状态后再决定撤单。")

        if order_row.status in ("SUBMITTED", "PARTIALLY_FILLED", "CANCEL_PENDING", "CANCEL_FAILED") and order_row.broker_order_id:
            acct = db.query(BrokerAccount).filter_by(id=order_row.account_id).first()
            if acct is not None:
                creds = vault.decrypt_dict(acct.credentials_encrypted) if acct.credentials_encrypted else {}
                adapter = _service(common)._build_adapter(acct)
                try:
                    cancel_res = adapter.cancel_order(order_row.broker_order_id, symbol=order_row.symbol)
                except (BrokerAdapterError, httpx.HTTPError, TimeoutError, OSError) as exc:
                    safe_err = sanitize_broker_error(str(exc), creds.values())
                    if _is_unknown_outcome_exception(exc):
                        order_row.status = "CANCEL_PENDING"
                        order_row.reject_reason = f"撤单请求超时，挂起等待对账确认：{safe_err}"[:300]
                        db.commit()
                        db.refresh(order_row)
                        return {"order": _serialize_order(order_row), "cancel_outcome": "CANCEL_PENDING"}

                    # Cancel rejected by venue (e.g. already filled during cancel-vs-fill race!):
                    # Query venue state & fills before concluding status so fills are NEVER overwritten!
                    venue_ord = _query_venue_order(adapter, order_row)
                    venue_fills = _query_venue_fills(adapter, order_row)
                    if venue_fills:
                        record_execution_fills(db, order_row, venue_fills)

                    v_state = str((venue_ord or {}).get("state") or "").lower()
                    v_filled = float((venue_ord or {}).get("filled_qty") or 0.0)
                    v_avg_px = (venue_ord or {}).get("filled_avg_price")
                    expected_qty = max(0.0, float(order_row.quantity or 0.0))

                    if v_filled > float(order_row.filled_qty or 0.0) + 1e-9:
                        order_row.filled_qty = min(expected_qty, v_filled) if expected_qty > 0 else v_filled
                        if v_avg_px and float(v_avg_px) > 0:
                            order_row.filled_avg_price = float(v_avg_px)
                        _apply_order_fill_delta_to_strategy_position(db, order_row)

                    if (
                        v_state == "filled"
                        or (expected_qty > 0 and float(order_row.filled_qty or 0.0) >= expected_qty - 1e-9)
                        or "already filled" in str(exc).lower()
                    ):
                        if expected_qty > 0 and float(order_row.filled_qty or 0.0) < expected_qty - 1e-9:
                            order_row.filled_qty = expected_qty
                            if order_row.filled_avg_price is None or order_row.filled_avg_price <= 0:
                                order_row.filled_avg_price = float(order_row.limit_price or order_row.reference_price)
                            _apply_order_fill_delta_to_strategy_position(db, order_row)
                        order_row.status = "FILLED"
                        order_row.reject_reason = None
                        db.commit()
                        db.refresh(order_row)
                        return {"order": _serialize_order(order_row), "cancel_outcome": "ALREADY_FILLED"}

                    if v_state in ("cancelling", "canceling", "cancel_pending", "pending_cancel"):
                        order_row.status = "CANCEL_PENDING"
                        order_row.reject_reason = "交易所正在撤单处理中（CANCEL_PENDING），待对账确认。"
                        db.commit()
                        db.refresh(order_row)
                        return {"order": _serialize_order(order_row), "cancel_outcome": "CANCEL_PENDING"}

                    if v_state in ("canceled", "cancelled"):
                        _apply_order_fill_delta_to_strategy_position(db, order_row)
                        order_row.status = "CANCELLED"
                        order_row.reject_reason = "交易所已确认撤单完成"
                        db.commit()
                        db.refresh(order_row)
                        return {"order": _serialize_order(order_row), "cancel_outcome": "CANCELLED"}

                    order_row.status = "CANCEL_FAILED"
                    order_row.reject_reason = f"撤单被拒（需对账核实）：{safe_err}"[:300]
                    db.commit()
                    db.refresh(order_row)
                    return {"order": _serialize_order(order_row), "cancel_outcome": "CANCEL_FAILED"}

                # Cancel call succeeded — inspect explicit cancel_res state AND venue state for cancelling/fill race
                res_state = str(cancel_res.get("state") or "").lower() if isinstance(cancel_res, dict) else ""
                if res_state in ("cancelling", "canceling", "cancel_pending", "pending_cancel") or (
                    isinstance(cancel_res, dict) and cancel_res.get("cancel_pending") is True
                ):
                    order_row.status = "CANCEL_PENDING"
                    order_row.reject_reason = "交易所已受理撤单请求，等待最终撤单/成交结果对账（CANCEL_PENDING）。"
                    db.commit()
                    db.refresh(order_row)
                    return {"order": _serialize_order(order_row), "cancel_outcome": "CANCEL_PENDING"}

                if getattr(adapter, "broker_id", "") == "okx" or hasattr(adapter, "fetch_order"):
                    venue_ord = _query_venue_order(adapter, order_row)
                    venue_fills = _query_venue_fills(adapter, order_row)
                    if venue_fills:
                        record_execution_fills(db, order_row, venue_fills)
                    if isinstance(venue_ord, dict) and not venue_ord.get("_not_found"):
                        v_state = str(venue_ord.get("state") or "").lower()
                        expected_qty = max(0.0, float(order_row.quantity or 0.0))
                        v_filled = float(venue_ord.get("filled_qty") or 0.0)
                        if v_filled > float(order_row.filled_qty or 0.0) + 1e-9:
                            order_row.filled_qty = min(expected_qty, v_filled) if expected_qty > 0 else v_filled
                            if venue_ord.get("filled_avg_price"):
                                order_row.filled_avg_price = float(venue_ord["filled_avg_price"])
                            _apply_order_fill_delta_to_strategy_position(db, order_row)
                        if v_state in ("cancelling", "canceling", "cancel_pending", "pending_cancel"):
                            order_row.status = "CANCEL_PENDING"
                            order_row.reject_reason = "交易所已受理撤单请求，当前处于 CANCEL_PENDING，待对账确认。"
                            db.commit()
                            db.refresh(order_row)
                            return {"order": _serialize_order(order_row), "cancel_outcome": "CANCEL_PENDING"}
                        if v_state == "filled" or (
                            expected_qty > 0 and float(order_row.filled_qty or 0.0) >= expected_qty - 1e-9
                        ):
                            if expected_qty > 0 and float(order_row.filled_qty or 0.0) < expected_qty - 1e-9:
                                order_row.filled_qty = expected_qty
                            if venue_ord.get("filled_avg_price"):
                                order_row.filled_avg_price = float(venue_ord["filled_avg_price"])
                            _apply_order_fill_delta_to_strategy_position(db, order_row)
                            order_row.status = "FILLED"
                            order_row.reject_reason = None
                            db.commit()
                            db.refresh(order_row)
                            return {"order": _serialize_order(order_row), "cancel_outcome": "ALREADY_FILLED"}

        _apply_order_fill_delta_to_strategy_position(db, order_row)
        order_row.status = "CANCELLED"
        order_row.reject_reason = (
            f"用户主动撤单（已成交 {float(order_row.filled_qty):.4g}，剩余已撤）"
            if float(order_row.filled_qty or 0.0) > 1e-9
            else "用户主动撤销"
        )
        db.commit()
        db.refresh(order_row)
        return {"order": _serialize_order(order_row), "cancel_outcome": "CANCELLED"}
    finally:
        db.close()


def list_execution_orders(
    *,
    account_id: Optional[int] = None,
    status: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    ensure_trading_tables()
    db = SessionLocal()
    try:
        _service(common)._ensure_defaults(db)
        q = db.query(ExecutionOrder)
        if account_id is not None:
            q = q.filter(ExecutionOrder.account_id == int(account_id))
        if status:
            q = q.filter(ExecutionOrder.status == status.strip().upper())
        rows = q.order_by(ExecutionOrder.created_at.desc(), ExecutionOrder.id.desc()).limit(max(1, min(limit, 200))).all()
        pending_count = db.query(ExecutionOrder).filter_by(status="PENDING_CONFIRM").count()
        return {
            "count": len(rows),
            "pending_confirm_count": pending_count,
            "orders": [_serialize_order(r) for r in rows],
        }
    finally:
        db.close()


def expire_stale_pending_orders(
    *,
    ttl_minutes: Optional[int] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Expire stale SEMI_AUTO `PENDING_CONFIRM` intents past configured TTL so stale signals cannot execute."""
    ensure_trading_tables()
    ref_now = now or _utcnow_naive()
    db = SessionLocal()
    try:
        _, policy = _service(common)._ensure_defaults(db)
        eff_ttl = int(ttl_minutes if ttl_minutes is not None else (getattr(policy, "pending_order_ttl_minutes", 60) or 60))
        cutoff = ref_now - timedelta(minutes=eff_ttl)
        stale_rows = (
            db.query(ExecutionOrder)
            .filter(
                ExecutionOrder.status == "PENDING_CONFIRM",
                ExecutionOrder.created_at < cutoff,
            )
            .all()
        )
        expired_ids: List[int] = []
        for row in stale_rows:
            row.status = "EXPIRED"
            row.reject_reason = f"待人工确认委托超过 {eff_ttl} 分钟有效期（TTL），系统已自动作废。"
            expired_ids.append(row.id)
        db.commit()
        return {
            "ttl_minutes": eff_ttl,
            "expired_count": len(expired_ids),
            "expired_order_ids": expired_ids,
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
