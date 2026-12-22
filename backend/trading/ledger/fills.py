"""Execution fills, referential integrity and strategy positions."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.exc import IntegrityError

from models.trading import BrokerAccount, ExecutionFill, ExecutionOrder, StrategyPosition
from observability.telemetry import metrics_registry

from .common import SessionLocal, _iso_utc, _utcnow_naive, ensure_trading_tables


def record_execution_fills(
    db,
    order_row: ExecutionOrder,
    fills: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Insert venue fills into `execution_fills` deduplicated strictly by unique `venue_fill_id`."""
    inserted = 0
    deduped = 0
    for f in fills or []:
        vf_id = str(f.get("venue_fill_id") or f.get("tradeId") or f.get("fillId") or "").strip()[:128]
        if not vf_id:
            continue
        try:
            f_qty = float(f.get("fill_qty") or f.get("fillSz") or 0.0)
            f_px = float(f.get("fill_price") or f.get("fillPx") or order_row.filled_avg_price or order_row.limit_price or order_row.reference_price or 0.0)
            f_fee = abs(float(f.get("fee") or 0.0))
        except (TypeError, ValueError):
            continue
        if f_qty <= 0:
            continue

        existing_fill = (
            db.query(ExecutionFill)
            .filter_by(account_id=order_row.account_id, venue_fill_id=vf_id)
            .first()
        )
        if existing_fill is not None:
            deduped += 1
            metrics_registry.increment(
                "trading",
                "oms_fills_deduped_total",
                1.0,
                labels={"broker": order_row.broker, "environment": order_row.environment},
            )
            continue

        filled_dt = _utcnow_naive()
        raw_ts = f.get("ts")
        if raw_ts is not None:
            try:
                ts_num = float(raw_ts)
                if ts_num > 1e11:
                    ts_num /= 1000.0
                filled_dt = datetime.fromtimestamp(ts_num, tz=timezone.utc).replace(tzinfo=None)
            except Exception:
                pass

        fill_row = ExecutionFill(
            order_id=order_row.id,
            account_id=order_row.account_id,
            broker=order_row.broker,
            client_order_id=order_row.client_order_id,
            broker_order_id=str(f.get("broker_order_id") or order_row.broker_order_id or "") or None,
            venue_fill_id=vf_id,
            symbol=order_row.symbol.upper(),
            side=order_row.side.upper(),
            fill_qty=round(f_qty, 8),
            fill_price=round(f_px, 8),
            fee=round(f_fee, 8),
            fee_currency=str(f.get("fee_currency") or order_row.currency or "USD")[:16],
            filled_at=filled_dt,
            raw_json=json.dumps(f.get("raw") or f, ensure_ascii=False)[:1000],
        )
        try:
            with db.begin_nested():
                db.add(fill_row)
                db.flush()
            inserted += 1
        except IntegrityError:
            deduped += 1
            metrics_registry.increment(
                "trading",
                "oms_fills_deduped_total",
                1.0,
                labels={"broker": order_row.broker, "environment": order_row.environment},
            )

    all_fills = (
        db.query(ExecutionFill)
        .filter_by(order_id=order_row.id, client_order_id=order_row.client_order_id)
        .all()
    )
    if all_fills:
        expected_qty = max(0.0, float(order_row.quantity or 0.0))
        sum_qty = sum(float(r.fill_qty or 0.0) for r in all_fills)
        sum_notional = sum(float(r.fill_qty or 0.0) * float(r.fill_price or 0.0) for r in all_fills)
        sum_fee = sum(float(r.fee or 0.0) for r in all_fills)
        capped_qty = min(expected_qty, round(sum_qty, 8)) if expected_qty > 0 else round(sum_qty, 8)
        order_row.filled_qty = max(float(order_row.filled_qty or 0.0), capped_qty)
        if sum_qty > 1e-12 and sum_notional > 0:
            order_row.filled_avg_price = round(sum_notional / sum_qty, 6)
        order_row.fee = max(float(order_row.fee or 0.0), round(sum_fee, 8))
        _apply_order_fill_delta_to_strategy_position(db, order_row)

    return {
        "inserted": inserted,
        "deduped": deduped,
        "total_fills_count": len(all_fills),
        "total_filled_qty": float(order_row.filled_qty or 0.0),
    }


def _fill_to_dict(row: ExecutionFill) -> Dict[str, Any]:
    return {
        "id": row.id,
        "order_id": row.order_id,
        "account_id": row.account_id,
        "broker": row.broker,
        "client_order_id": row.client_order_id,
        "broker_order_id": row.broker_order_id,
        "venue_fill_id": row.venue_fill_id,
        "symbol": row.symbol,
        "side": row.side,
        "fill_qty": float(row.fill_qty),
        "fill_price": float(row.fill_price),
        "fee": float(row.fee or 0.0),
        "fee_currency": row.fee_currency,
        "filled_at": _iso_utc(row.filled_at),
        "created_at": _iso_utc(row.created_at),
        "orphan_reason": row.orphan_reason,
    }


def reconcile_execution_fills(*, apply: bool = True) -> Dict[str, Any]:
    """S3-C1: repair fill→order references or explicitly isolate orphan fills.

    - valid: fill.order_id resolves to an ExecutionOrder with the same account/symbol;
    - repaired: order found by client_order_id/broker_order_id, fill.order_id fixed;
    - orphan: no resolvable order -> `orphan_reason='ORDER_MISSING'` (never counted as a valid fill).

    Historical rows are never deleted. `apply=False` performs a dry-run.
    """
    ensure_trading_tables()
    db = SessionLocal()
    try:
        orders = db.query(ExecutionOrder).all()
        by_id = {int(o.id): o for o in orders}
        by_client = {str(o.client_order_id): o for o in orders if o.client_order_id}
        by_broker = {str(o.broker_order_id): o for o in orders if o.broker_order_id}
        fills = db.query(ExecutionFill).all()
        stats = {"total": len(fills), "valid": 0, "repaired": 0, "orphans": 0, "cleared": 0}
        orphan_ids: List[int] = []
        for fill in fills:
            order = by_id.get(int(fill.order_id))
            if order is None and fill.client_order_id:
                order = by_client.get(str(fill.client_order_id))
            if order is None and fill.broker_order_id:
                order = by_broker.get(str(fill.broker_order_id))
            same_book = (
                order is not None
                and int(order.account_id) == int(fill.account_id)
                and str(order.symbol or "").upper() == str(fill.symbol or "").upper()
            )
            if same_book:
                if int(fill.order_id) != int(order.id):
                    fill.order_id = int(order.id)
                    stats["repaired"] += 1
                if fill.orphan_reason is not None:
                    fill.orphan_reason = None
                    stats["cleared"] += 1
                stats["valid"] += 1
            else:
                fill.orphan_reason = fill.orphan_reason or "ORDER_MISSING"
                stats["orphans"] += 1
                orphan_ids.append(int(fill.id))
        if apply:
            db.commit()
        else:
            db.rollback()
        return {
            **stats,
            "applied": bool(apply),
            "orphan_ids": orphan_ids,
            "note_zh": "孤儿成交只做显式隔离（orphan_reason），不删除历史；查询/报表默认排除。",
        }
    finally:
        db.close()


def verify_execution_referential_integrity() -> Dict[str, Any]:
    """Read-only integrity check for fill→order→account and position→account references."""
    ensure_trading_tables()
    db = SessionLocal()
    try:
        issues: List[Dict[str, Any]] = []
        valid_orders = {int(o.id) for o in db.query(ExecutionOrder.id).all()}
        account_ids = {int(a.id) for a in db.query(BrokerAccount.id).all()}
        isolated_orphans = 0
        for fill in db.query(ExecutionFill).all():
            if int(fill.order_id) not in valid_orders:
                if fill.orphan_reason:
                    # Explicitly isolated historical fill: not a live integrity violation.
                    isolated_orphans += 1
                else:
                    issues.append({"kind": "FILL_ORDER_MISSING", "fill_id": int(fill.id), "order_id": int(fill.order_id)})
            if int(fill.account_id) not in account_ids:
                issues.append({"kind": "FILL_ACCOUNT_MISSING", "fill_id": int(fill.id), "account_id": int(fill.account_id)})
        for order in db.query(ExecutionOrder).all():
            if int(order.account_id) not in account_ids:
                issues.append({"kind": "ORDER_ACCOUNT_MISSING", "order_id": int(order.id), "account_id": int(order.account_id)})
        for pos in db.query(StrategyPosition).all():
            if int(pos.account_id) not in account_ids:
                issues.append({"kind": "POSITION_ACCOUNT_MISSING", "position_id": int(pos.id), "account_id": int(pos.account_id)})
        orphan_marked = db.query(ExecutionFill).filter(ExecutionFill.orphan_reason.is_not(None)).count()
        return {
            "ok": not issues,
            "issue_count": len(issues),
            "issues": issues[:50],
            "orphan_marked_count": int(orphan_marked),
            "isolated_orphan_count": int(isolated_orphans),
            "counts": {
                "orders": len(valid_orders),
                "fills": db.query(ExecutionFill).count(),
                "accounts": len(account_ids),
                "positions": db.query(StrategyPosition).count(),
            },
        }
    finally:
        db.close()


def list_execution_fills(
    *,
    account_id: Optional[int] = None,
    order_id: Optional[int] = None,
    limit: int = 100,
    include_orphans: bool = False,
) -> Dict[str, Any]:
    """List deduplicated `ExecutionFill` records; orphan fills are excluded by default (S3-C1)."""
    ensure_trading_tables()
    db = SessionLocal()
    try:
        q = db.query(ExecutionFill)
        if account_id is not None:
            q = q.filter(ExecutionFill.account_id == int(account_id))
        if order_id is not None:
            q = q.filter(ExecutionFill.order_id == int(order_id))
        if not include_orphans:
            q = q.filter(ExecutionFill.orphan_reason.is_(None))
        rows = q.order_by(ExecutionFill.id.desc()).limit(max(1, min(int(limit or 100), 500))).all()
        items = [_fill_to_dict(r) for r in rows]
        orphan_q = db.query(ExecutionFill).filter(ExecutionFill.orphan_reason.is_not(None))
        orphan_count = int(orphan_q.count())
        orphans = [_fill_to_dict(r) for r in orphan_q.order_by(ExecutionFill.id.desc()).limit(50).all()] if include_orphans else []
        return {
            "count": len(items),
            "items": items,
            "valid_count": int(db.query(ExecutionFill).filter(ExecutionFill.orphan_reason.is_(None)).count()),
            "orphan_count": orphan_count,
            "orphans": orphans,
            "include_orphans": bool(include_orphans),
        }
    finally:
        db.close()


def _apply_order_fill_delta_to_strategy_position(db, order_row: ExecutionOrder) -> float:
    """Attribute a fill delta to (account, strategy, immutable version, symbol)."""
    total_filled = max(0.0, float(order_row.filled_qty or 0.0))
    already_acc = max(0.0, float(getattr(order_row, "accounted_filled_qty", 0.0) or 0.0))
    # Out-of-order fill regression guard: never move accounted or cumulative filled backwards!
    if total_filled <= already_acc + 1e-9:
        return 0.0

    delta_qty = total_filled - already_acc
    strat_key = (order_row.strategy_id or "").strip() or "manual"
    version_key = int(getattr(order_row, "strategy_version_id", 0) or 0)
    fill_px = float(order_row.filled_avg_price or order_row.limit_price or order_row.reference_price or 0.0)

    pos = (
        db.query(StrategyPosition)
        .filter_by(
            account_id=order_row.account_id,
            strategy_id=strat_key,
            strategy_version_id=version_key,
            symbol=order_row.symbol.upper(),
        )
        .first()
    )
    if pos is None:
        pos = StrategyPosition(
            account_id=order_row.account_id,
            strategy_id=strat_key,
            strategy_version_id=version_key,
            symbol=order_row.symbol.upper(),
            currency=order_row.currency or "USD",
            quantity=0.0,
            avg_entry_price=0.0,
            realized_pnl=0.0,
        )
        db.add(pos)
        db.flush()

    old_qty = max(0.0, float(pos.quantity or 0.0))
    old_avg = max(0.0, float(pos.avg_entry_price or 0.0))
    # Fee attributable to this fill delta. Both sides now share one cost basis:
    # BUY folds its commission into avg_entry_price, SELL deducts its own commission
    # from realized PnL. Net round-trip PnL therefore equals cash change, matching
    # backend/trading/journal.py:219-223 and the engine virtual ledger.
    fee_share = float(order_row.fee or 0.0) * (delta_qty / max(total_filled, 1e-9))
    if order_row.side.upper() == "BUY":
        new_qty = old_qty + delta_qty
        pos.avg_entry_price = round(
            ((old_qty * old_avg) + (delta_qty * fill_px) + fee_share) / max(new_qty, 1e-9), 6
        )
        pos.quantity = round(new_qty, 6)
    else:
        matched = min(old_qty, delta_qty)
        if matched > 1e-9 and fill_px > 0 and old_avg > 0:
            pos.realized_pnl = round(float(pos.realized_pnl or 0.0) + (fill_px - old_avg) * matched - fee_share, 4)
        rem = max(0.0, old_qty - delta_qty)
        pos.quantity = round(rem, 6)
        if rem <= 1e-9:
            pos.avg_entry_price = 0.0

    order_row.accounted_filled_qty = round(total_filled, 6)
    return round(delta_qty, 6)


def list_strategy_positions(account_id: Optional[int] = None) -> Dict[str, Any]:
    ensure_trading_tables()
    db = SessionLocal()
    try:
        q = db.query(StrategyPosition)
        if account_id is not None:
            q = q.filter(StrategyPosition.account_id == int(account_id))
        rows = q.order_by(
            StrategyPosition.account_id.asc(),
            StrategyPosition.strategy_id.asc(),
            StrategyPosition.strategy_version_id.asc(),
            StrategyPosition.symbol.asc(),
        ).all()
        items = [
            {
                "id": r.id,
                "account_id": r.account_id,
                "strategy_id": r.strategy_id,
                "strategy_version_id": int(r.strategy_version_id or 0) or None,
                "symbol": r.symbol,
                "currency": r.currency,
                "quantity": round(float(r.quantity or 0.0), 6),
                "avg_entry_price": round(float(r.avg_entry_price or 0.0), 4),
                "realized_pnl": round(float(r.realized_pnl or 0.0), 2),
                "updated_at": _iso_utc(r.updated_at),
            }
            for r in rows
        ]
        return {"count": len(items), "items": items}
    finally:
        db.close()
