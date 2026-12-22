"""Open order and account reconciliation against venue fills."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from models.trading import AccountSnapshot, BrokerAccount, ExecutionOrder
from observability.telemetry import emit_structured_event, metrics_registry
from trading.brokers.base import retry_readonly
from trading.vault import sanitize_broker_error, vault

from . import _service, common
from .common import SessionLocal, _parse_json, ensure_trading_tables
from .execution import expire_stale_pending_orders
from .fills import _apply_order_fill_delta_to_strategy_position, record_execution_fills
from .snapshots import _persist_snapshot
from .venue import _normalize_okx_cl_ord_id, _query_venue_fills, _query_venue_order


def _extract_venue_fill_info(vo: Dict[str, Any]) -> tuple[Optional[float], Optional[float]]:
    """Extract cumulative filled_qty and average fill price from a venue open-order dict."""
    filled: Optional[float] = None
    for k in ("filled_qty", "accFillSz", "executedQty", "filledSize", "cumQty"):
        val = vo.get(k)
        if val not in (None, ""):
            try:
                fv = float(val)
                if fv >= 0:
                    filled = fv
                    break
            except (TypeError, ValueError):
                continue
    avg_px: Optional[float] = None
    for k in ("filled_avg_price", "avgPx", "avgPrice", "executedPrice"):
        val = vo.get(k)
        if val not in (None, ""):
            try:
                pv = float(val)
                if pv > 0:
                    avg_px = pv
                    break
            except (TypeError, ValueError):
                continue
    return filled, avg_px


def reconcile_open_orders(
    *,
    account_id: Optional[int] = None,
    expire_pending: bool = True,
) -> Dict[str, Any]:
    """Authoritatively reconcile local open / UNKNOWN_OUTCOME / CANCEL_PENDING orders against venue state (T01 / F22)."""
    ensure_trading_tables()
    exp_res = expire_stale_pending_orders() if expire_pending else {"expired_count": 0, "expired_order_ids": []}

    db = SessionLocal()
    checked_count = 0
    reconciled_filled = 0
    reconciled_partial = 0
    reconciled_cancelled = 0
    reconciled_unknown = 0
    fills_inserted = 0
    fills_deduped = 0
    still_open = 0
    accounts_synced = 0
    details: List[Dict[str, Any]] = []
    errors: List[str] = []

    try:
        reconcilable_statuses = [
            "SUBMITTED",
            "PARTIALLY_FILLED",
            "UNKNOWN_OUTCOME",
            "CANCEL_PENDING",
            "CANCEL_FAILED",
            "CONFIRMING",
        ]
        q = db.query(ExecutionOrder).filter(ExecutionOrder.status.in_(reconcilable_statuses))
        if account_id is not None:
            q = q.filter(ExecutionOrder.account_id == int(account_id))
        submitted_rows = q.order_by(ExecutionOrder.account_id.asc(), ExecutionOrder.id.asc()).all()

        by_acct: Dict[int, List[ExecutionOrder]] = {}
        for row in submitted_rows:
            by_acct.setdefault(row.account_id, []).append(row)

        for aid, ord_list in by_acct.items():
            acct = db.query(BrokerAccount).filter_by(id=aid).first()
            if acct is None:
                continue
            creds = vault.decrypt_dict(acct.credentials_encrypted) if acct.credentials_encrypted else {}
            try:
                prev_snap = (
                    db.query(AccountSnapshot)
                    .filter_by(account_id=aid)
                    .order_by(AccountSnapshot.synced_at.desc(), AccountSnapshot.id.desc())
                    .first()
                )
                prev_pos_qty: Dict[str, float] = {}
                if prev_snap:
                    for p in _parse_json(prev_snap.positions_json, []):
                        psym = str(p.get("symbol") or "").upper()
                        if psym:
                            prev_pos_qty[psym] = prev_pos_qty.get(psym, 0.0) + float(p.get("quantity") or 0.0)
                    for b in _parse_json(prev_snap.balances_json, []):
                        ccy = str(b.get("currency") or "").upper()
                        if ccy and ccy not in ("USD", "USDT", "USDC", "HKD", "CNY"):
                            qty_b = float(b.get("total") or b.get("available") or 0.0)
                            if qty_b > 0:
                                prev_pos_qty.setdefault(f"{ccy}-USDT", qty_b)
                                prev_pos_qty.setdefault(f"{ccy}-USDC", qty_b)

                adapter = _service(common)._build_adapter(acct)
                venue_open = retry_readonly(lambda: adapter.fetch_open_orders())
                balances = retry_readonly(lambda: adapter.fetch_balances())
                positions = retry_readonly(lambda: adapter.fetch_positions())
                _persist_snapshot(db, acct, balances, positions)
                accounts_synced += 1

                new_pos_qty: Dict[str, float] = {}
                for p in positions:
                    psym = str(p.symbol).upper()
                    new_pos_qty[psym] = new_pos_qty.get(psym, 0.0) + float(p.quantity or 0.0)
                for b in balances:
                    ccy = str(b.currency).upper()
                    if ccy and ccy not in ("USD", "USDT", "USDC", "HKD", "CNY"):
                        qty_b = max(float(b.total or 0.0), float(b.available or 0.0))
                        if qty_b > 0:
                            new_pos_qty.setdefault(f"{ccy}-USDT", qty_b)
                            new_pos_qty.setdefault(f"{ccy}-USDC", qty_b)

                open_by_id: Dict[str, Dict[str, Any]] = {}
                for vo in venue_open or []:
                    if not isinstance(vo, dict):
                        continue
                    for k in ("broker_order_id", "order_id", "ordId", "orderId", "client_order_id", "clOrdId", "clientOrderId"):
                        v = vo.get(k)
                        if v:
                            sv = str(v)
                            open_by_id[sv] = vo
                            norm_sv = _normalize_okx_cl_ord_id(sv)
                            if norm_sv:
                                open_by_id.setdefault(norm_sv, vo)

                for ord_row in ord_list:
                    checked_count += 1
                    prev_status = str(ord_row.status or "")
                    matched_vo = None
                    if ord_row.broker_order_id and str(ord_row.broker_order_id) in open_by_id:
                        matched_vo = open_by_id[str(ord_row.broker_order_id)]
                    elif ord_row.client_order_id and str(ord_row.client_order_id) in open_by_id:
                        matched_vo = open_by_id[str(ord_row.client_order_id)]
                    else:
                        norm_cl = _normalize_okx_cl_ord_id(ord_row.client_order_id)
                        if norm_cl and norm_cl in open_by_id:
                            matched_vo = open_by_id[norm_cl]

                    expected_qty = max(0.0, float(ord_row.quantity or 0.0))
                    prev_filled = max(0.0, float(ord_row.filled_qty or 0.0))

                    # 1) Authoritative venue single-order & fill-ledger reconciliation (queries by ordId or clOrdId)
                    venue_ord = _query_venue_order(adapter, ord_row)
                    if isinstance(venue_ord, dict) and not venue_ord.get("_not_found"):
                        v_ord_id = str(venue_ord.get("broker_order_id") or "").strip()
                        if v_ord_id and not ord_row.broker_order_id:
                            ord_row.broker_order_id = v_ord_id

                        venue_fills = _query_venue_fills(adapter, ord_row)
                        if venue_fills:
                            fill_res = record_execution_fills(db, ord_row, venue_fills)
                            fills_inserted += int(fill_res.get("inserted") or 0)
                            fills_deduped += int(fill_res.get("deduped") or 0)

                        vo_filled = venue_ord.get("filled_qty")
                        vo_avg_px = venue_ord.get("filled_avg_price")
                        curr_filled = max(0.0, float(ord_row.filled_qty or 0.0))
                        if vo_filled is not None and float(vo_filled) > curr_filled + 1e-9:
                            eff_filled = min(expected_qty, float(vo_filled)) if expected_qty > 0 else float(vo_filled)
                            ord_row.filled_qty = round(eff_filled, 8)
                            if vo_avg_px and float(vo_avg_px) > 0:
                                ord_row.filled_avg_price = float(vo_avg_px)
                            elif ord_row.filled_avg_price is None or ord_row.filled_avg_price <= 0:
                                ord_row.filled_avg_price = float(ord_row.limit_price or ord_row.reference_price)
                            _apply_order_fill_delta_to_strategy_position(db, ord_row)

                        eff_filled = max(0.0, float(ord_row.filled_qty or 0.0))
                        v_state = str(venue_ord.get("state") or "").strip().lower()

                        if v_state in ("filled", "done", "closed_filled") or (
                            expected_qty > 0 and eff_filled >= expected_qty - 1e-9
                        ):
                            ord_row.status = "FILLED"
                            if expected_qty > 0 and eff_filled < expected_qty - 1e-9:
                                ord_row.filled_qty = expected_qty
                                _apply_order_fill_delta_to_strategy_position(db, ord_row)
                            if ord_row.filled_avg_price is None or ord_row.filled_avg_price <= 0:
                                ord_row.filled_avg_price = float(ord_row.limit_price or ord_row.reference_price)
                            ord_row.reject_reason = None
                            reconciled_filled += 1
                            note = "交易所按订单标识查证确认为全部成交"
                        elif v_state in ("cancelling", "canceling", "pending_cancel"):
                            ord_row.status = "CANCEL_PENDING"
                            still_open += 1
                            note = "交易所撤单处理中（CANCEL_PENDING）"
                        elif v_state in ("canceled", "cancelled", "mmp_canceled"):
                            ord_row.status = "CANCELLED"
                            if eff_filled > 1e-9:
                                ord_row.reject_reason = (
                                    f"交易所查证：部分成交 {eff_filled:.4g}/{expected_qty:.4g} 后剩余挂单已撤销。"
                                )
                            else:
                                ord_row.reject_reason = "交易所查证：该委托已撤销。"
                            reconciled_cancelled += 1
                            note = ord_row.reject_reason
                        elif v_state in ("rejected", "failed"):
                            ord_row.status = "FAILED"
                            ord_row.reject_reason = "交易所查证：该委托已被拒绝。"
                            note = ord_row.reject_reason
                        elif v_state in ("expired",):
                            ord_row.status = "EXPIRED"
                            ord_row.reject_reason = "交易所查证：该委托已过期。"
                            note = ord_row.reject_reason
                        elif v_state in ("partially_filled",) or (1e-9 < eff_filled < expected_qty - 1e-9):
                            ord_row.status = "PARTIALLY_FILLED"
                            ord_row.reject_reason = None
                            reconciled_partial += 1
                            still_open += 1
                            note = f"交易所查证：部分成交 {eff_filled:.4g}/{expected_qty:.4g}，剩余继续挂单"
                        else:
                            ord_row.status = "SUBMITTED"
                            ord_row.reject_reason = None
                            still_open += 1
                            note = "交易所按 client_order_id/ordId 查证确认挂单存活（SUBMITTED）"

                        if prev_status in ("UNKNOWN_OUTCOME", "CONFIRMING"):
                            reconciled_unknown += 1
                            metrics_registry.increment(
                                "trading",
                                "oms_unknown_outcome_resolved_total",
                                1.0,
                                labels={"broker": acct.broker, "resolved_status": ord_row.status},
                            )
                            emit_structured_event(
                                "trading",
                                "oms_unknown_outcome_resolved",
                                fields={
                                    "order_id": ord_row.id,
                                    "account_id": acct.id,
                                    "symbol": ord_row.symbol,
                                    "client_order_id": ord_row.client_order_id,
                                    "broker_order_id": ord_row.broker_order_id,
                                    "resolved_status": ord_row.status,
                                },
                            )

                        details.append(
                            {
                                "order_id": ord_row.id,
                                "symbol": ord_row.symbol,
                                "status": ord_row.status,
                                "filled_qty": float(ord_row.filled_qty or 0.0),
                                "note": note,
                            }
                        )
                        continue

                    # 2) Authoritative venue confirmation that order does not exist (e.g., OKX 51603)
                    if isinstance(venue_ord, dict) and venue_ord.get("_not_found") and matched_vo is None:
                        if prev_status in ("UNKNOWN_OUTCOME", "CONFIRMING"):
                            ord_row.status = "FAILED"
                            ord_row.reject_reason = (
                                "交易所按 client_order_id 查证确认未受理该委托（51603），已解除 UNKNOWN_OUTCOME 冻结。"
                            )
                            reconciled_unknown += 1
                            metrics_registry.increment(
                                "trading",
                                "oms_unknown_outcome_resolved_total",
                                1.0,
                                labels={"broker": acct.broker, "resolved_status": "FAILED"},
                            )
                            details.append(
                                {
                                    "order_id": ord_row.id,
                                    "symbol": ord_row.symbol,
                                    "status": "FAILED",
                                    "note": ord_row.reject_reason,
                                }
                            )
                            continue
                        if prev_status in ("CANCEL_PENDING", "CANCEL_FAILED"):
                            venue_fills = _query_venue_fills(adapter, ord_row)
                            if venue_fills:
                                fill_res = record_execution_fills(db, ord_row, venue_fills)
                                fills_inserted += int(fill_res.get("inserted") or 0)
                                fills_deduped += int(fill_res.get("deduped") or 0)
                            eff_filled = max(0.0, float(ord_row.filled_qty or 0.0))
                            if expected_qty > 0 and eff_filled >= expected_qty - 1e-9:
                                ord_row.status = "FILLED"
                                ord_row.reject_reason = None
                                reconciled_filled += 1
                            else:
                                ord_row.status = "CANCELLED"
                                ord_row.reject_reason = "交易所查证：挂单已撤销完成。"
                                reconciled_cancelled += 1
                            details.append(
                                {
                                    "order_id": ord_row.id,
                                    "symbol": ord_row.symbol,
                                    "status": ord_row.status,
                                    "filled_qty": float(ord_row.filled_qty or 0.0),
                                    "note": ord_row.reject_reason or "已成交",
                                }
                            )
                            continue

                    # 3) Fallback: matched in venue open-orders snapshot (preserves mock/legacy adapters)
                    if matched_vo is not None:
                        vo_broker_id = str(
                            matched_vo.get("broker_order_id")
                            or matched_vo.get("ordId")
                            or matched_vo.get("order_id")
                            or matched_vo.get("orderId")
                            or ""
                        ).strip()
                        if vo_broker_id and not ord_row.broker_order_id:
                            ord_row.broker_order_id = vo_broker_id

                        venue_fills = _query_venue_fills(adapter, ord_row)
                        if venue_fills:
                            fill_res = record_execution_fills(db, ord_row, venue_fills)
                            fills_inserted += int(fill_res.get("inserted") or 0)
                            fills_deduped += int(fill_res.get("deduped") or 0)

                        vo_filled, vo_avg_px = _extract_venue_fill_info(matched_vo)
                        curr_filled = max(0.0, float(ord_row.filled_qty or 0.0))
                        # Monotonic non-decreasing fill guard (prevents out-of-order WS/REST packet regression!)
                        eff_filled = curr_filled
                        if vo_filled is not None and vo_filled > curr_filled + 1e-9:
                            eff_filled = min(expected_qty, vo_filled)
                            if vo_avg_px and vo_avg_px > 0:
                                ord_row.filled_avg_price = vo_avg_px
                            elif ord_row.filled_avg_price is None or ord_row.filled_avg_price <= 0:
                                ord_row.filled_avg_price = float(ord_row.limit_price or ord_row.reference_price)
                            ord_row.filled_qty = eff_filled
                            _apply_order_fill_delta_to_strategy_position(db, ord_row)

                        vo_status = str(matched_vo.get("status") or matched_vo.get("state") or "").strip().lower()
                        if prev_status in ("UNKNOWN_OUTCOME", "CONFIRMING"):
                            reconciled_unknown += 1
                            ord_row.reject_reason = None

                        if vo_status in ("cancelling", "canceling", "pending_cancel"):
                            ord_row.status = "CANCEL_PENDING"
                            still_open += 1
                            details.append(
                                {
                                    "order_id": ord_row.id,
                                    "symbol": ord_row.symbol,
                                    "status": "CANCEL_PENDING",
                                    "filled_qty": eff_filled,
                                    "note": "交易所撤单处理中（CANCEL_PENDING）",
                                }
                            )
                        elif 1e-9 < eff_filled < expected_qty - 1e-9:
                            ord_row.status = "PARTIALLY_FILLED"
                            reconciled_partial += 1
                            still_open += 1
                            details.append(
                                {
                                    "order_id": ord_row.id,
                                    "symbol": ord_row.symbol,
                                    "status": "PARTIALLY_FILLED",
                                    "filled_qty": eff_filled,
                                    "remaining_qty": round(expected_qty - eff_filled, 6),
                                    "note": f"部分成交 {eff_filled:.4g}/{expected_qty:.4g}，剩余继续挂单",
                                }
                            )
                        else:
                            if prev_status in ("UNKNOWN_OUTCOME", "CONFIRMING"):
                                ord_row.status = "SUBMITTED"
                            still_open += 1
                            details.append(
                                {
                                    "order_id": ord_row.id,
                                    "symbol": ord_row.symbol,
                                    "status": ord_row.status,
                                    "note": "交易所仍在挂单队列中",
                                }
                            )
                        continue

                    # 4) Freeze-on-Unknown invariant: never silently cancel UNKNOWN_OUTCOME/CONFIRMING when venue state is unverified
                    if prev_status in ("UNKNOWN_OUTCOME", "CONFIRMING"):
                        ord_row.status = "UNKNOWN_OUTCOME"
                        still_open += 1
                        details.append(
                            {
                                "order_id": ord_row.id,
                                "symbol": ord_row.symbol,
                                "status": "UNKNOWN_OUTCOME",
                                "note": "交易所暂未返回明确订单状态，保持 UNKNOWN_OUTCOME 冻结以防重复下单。",
                            }
                        )
                        continue

                    sym = ord_row.symbol.upper()
                    delta = new_pos_qty.get(sym, 0.0) - prev_pos_qty.get(sym, 0.0)
                    dir_move = delta if ord_row.side == "BUY" else (-delta)
                    unaccounted_expected = max(0.0, expected_qty - prev_filled)

                    # Venue no longer lists it as open: infer FILLED or partial-fill+cancelled
                    if expected_qty > 0 and (dir_move >= max(unaccounted_expected * 0.85, expected_qty * 0.5) and (prev_filled + max(0.0, dir_move)) >= expected_qty * 0.85):
                        ord_row.status = "FILLED"
                        ord_row.filled_qty = expected_qty
                        if ord_row.filled_avg_price is None or ord_row.filled_avg_price <= 0:
                            ord_row.filled_avg_price = float(ord_row.limit_price or ord_row.reference_price)
                        ord_row.reject_reason = None
                        _apply_order_fill_delta_to_strategy_position(db, ord_row)
                        reconciled_filled += 1
                        details.append(
                            {
                                "order_id": ord_row.id,
                                "symbol": ord_row.symbol,
                                "status": "FILLED",
                                "note": f"交易所对账确认为全部成交（持仓变动 {delta:+.4g}）",
                            }
                        )
                    elif prev_filled > 1e-9 or (dir_move > 1e-9 and dir_move < expected_qty * 0.85):
                        final_partial = min(expected_qty, max(prev_filled, prev_filled + max(0.0, dir_move)))
                        ord_row.filled_qty = round(final_partial, 6)
                        if ord_row.filled_avg_price is None or ord_row.filled_avg_price <= 0:
                            ord_row.filled_avg_price = float(ord_row.limit_price or ord_row.reference_price)
                        _apply_order_fill_delta_to_strategy_position(db, ord_row)
                        ord_row.status = "CANCELLED"
                        ord_row.reject_reason = (
                            f"交易所对账：部分成交 {ord_row.filled_qty:.4g}/{expected_qty:.4g} 后剩余挂单已撤销或过期（已计入持仓归属与复盘）。"
                        )
                        reconciled_cancelled += 1
                        details.append(
                            {
                                "order_id": ord_row.id,
                                "symbol": ord_row.symbol,
                                "status": "CANCELLED",
                                "filled_qty": ord_row.filled_qty,
                                "note": ord_row.reject_reason,
                            }
                        )
                    else:
                        ord_row.status = "CANCELLED"
                        ord_row.reject_reason = "交易所对账：该挂单已不在未成交列表且未检测到持仓变动（已撤销或过期）。"
                        reconciled_cancelled += 1
                        details.append(
                            {
                                "order_id": ord_row.id,
                                "symbol": ord_row.symbol,
                                "status": "CANCELLED",
                                "note": ord_row.reject_reason,
                            }
                        )
                db.commit()
            except Exception as exc:
                db.rollback()
                safe = sanitize_broker_error(str(exc), creds.values())
                errors.append(f"{acct.name}: {safe}")

        metrics_registry.increment(
            "trading",
            "oms_reconcile_runs_total",
            1.0,
            labels={"status": "error" if errors else "ok"},
        )
        return {
            "reconciled_at": datetime.now(timezone.utc).isoformat(),
            "expired_pending_count": exp_res["expired_count"],
            "expired_order_ids": exp_res["expired_order_ids"],
            "checked_submitted_count": checked_count,
            "reconciled_filled_count": reconciled_filled,
            "reconciled_partial_count": reconciled_partial,
            "reconciled_cancelled_count": reconciled_cancelled,
            "reconciled_unknown_count": reconciled_unknown,
            "fills_inserted_count": fills_inserted,
            "fills_deduped_count": fills_deduped,
            "still_open_count": still_open,
            "accounts_synced": accounts_synced,
            "details": details,
            "errors": errors,
        }
    finally:
        db.close()


def reconcile_account_orders(
    account_id: int,
    *,
    expire_pending: bool = True,
) -> Dict[str, Any]:
    """Account-scoped OMS reconciliation entrypoint (`POST /api/trading/accounts/{account_id}/reconcile`)."""
    ensure_trading_tables()
    db = SessionLocal()
    try:
        acct = db.query(BrokerAccount).filter_by(id=int(account_id)).first()
        if acct is None:
            raise LookupError(f"Broker account #{account_id} not found")
    finally:
        db.close()
    res = reconcile_open_orders(account_id=int(account_id), expire_pending=expire_pending)
    res["account_id"] = int(account_id)
    return res
