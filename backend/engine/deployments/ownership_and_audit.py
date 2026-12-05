"""Per-Strategy Position Ownership Hard Guard & Slippage Deviation Audit (V5.3 / Phase 4).

1. `check_strategy_sell_ownership`: Enforced inside `trading/execution_service.py::submit_order_intent`
   before a strategy-attributed `SELL` order can proceed. Prevents any automated strategy from
   liquidating manual core holdings (`strategy_id="manual"`) or another strategy's shares.
2. `build_deviation_and_ownership_audit`: Aggregates virtual-account (`EngineVirtualOrder`) and
   broker/paper OMS (`ExecutionOrder`) adverse slippage in basis points (bps), plus the live
   manual-vs-strategy position ownership breakdown.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import database
from engine.deployments.deployment_runner import (
    build_public_deployment_query,
    public_deployment_ids_query,
)
from models.engine_models import (
    EngineDeployment,
    EngineVirtualOrder,
)
from models.trading import ExecutionOrder, StrategyPosition


def compute_adverse_slippage_bps(side: str, ref_price: float, fill_price: float) -> Optional[float]:
    """Return signed adverse slippage in bps (+bps = worse than reference; -bps = price improvement)."""
    if ref_price is None or fill_price is None or ref_price <= 0 or fill_price <= 0:
        return None
    s = str(side or "").strip().upper()
    if s == "BUY":
        return round(((float(fill_price) - float(ref_price)) / float(ref_price)) * 10000.0, 2)
    if s == "SELL":
        return round(((float(ref_price) - float(fill_price)) / float(ref_price)) * 10000.0, 2)
    return None


def check_strategy_sell_ownership(
    db,
    *,
    account_id: int,
    strategy_id: Optional[str],
    strategy_version_id: Optional[int],
    symbol: str,
    sell_qty: float,
) -> Optional[Dict[str, Any]]:
    """Verify a strategy SELL does not exceed its own attributed `StrategyPosition` shares.

    Returns `None` when allowed, or a structured rejection dict (`code="STRATEGY_POSITION_OWNERSHIP_EXCEEDED"`)
    when blocked. Manual orders (`strategy_id` is None or `"manual"`) are never blocked here so
    a human operator can always reduce account exposure.
    """
    strat_key = str(strategy_id or "").strip()
    version_key = int(strategy_version_id or 0)
    if not strat_key or strat_key.lower() == "manual":
        return None

    sym_upper = str(symbol or "").strip().upper()
    req_qty = max(0.0, float(sell_qty or 0.0))
    if req_qty <= 1e-9:
        return None

    rows = (
        db.query(StrategyPosition)
        .filter(
            StrategyPosition.account_id == int(account_id),
            StrategyPosition.symbol == sym_upper,
        )
        .all()
    )
    # If no StrategyPosition rows exist at all for (account_id, symbol), attribution ledger was not
    # seeded (e.g. external account snapshot sync only); defer to RiskGuard account-level holding check.
    if not rows:
        return None

    own_row = next(
        (
            r
            for r in rows
            if r.strategy_id == strat_key
            and int(r.strategy_version_id or 0) == version_key
        ),
        None,
    )
    own_qty = max(0.0, float(own_row.quantity or 0.0)) if own_row is not None else 0.0
    manual_qty = sum(max(0.0, float(r.quantity or 0.0)) for r in rows if r.strategy_id == "manual")
    other_strat_qty = sum(
        max(0.0, float(r.quantity or 0.0))
        for r in rows
        if r.strategy_id != "manual" and (own_row is None or r.id != own_row.id)
    )

    if req_qty > own_qty + 1e-6:
        identity = f"{strat_key}@v{version_key}" if version_key else f"{strat_key}@unversioned"
        summary = (
            f"分策略持仓归属硬拦截：策略实例「{identity}」在 {sym_upper} 仅持有归属可卖份额 {own_qty:g}，但请求卖出 {req_qty:g}；"
            f"账户内其余份额（手动底仓 {manual_qty:g} / 其他策略 {other_strat_qty:g}）受隔离保护，严禁误平。"
        )
        return {
            "allowed": False,
            "code": "STRATEGY_POSITION_OWNERSHIP_EXCEEDED",
            "summary": summary[:300],
            "strategy_id": strat_key,
            "strategy_version_id": version_key or None,
            "symbol": sym_upper,
            "requested_sell_qty": round(req_qty, 6),
            "strategy_owned_qty": round(own_qty, 6),
            "manual_protected_qty": round(manual_qty, 6),
            "other_strategies_qty": round(other_strat_qty, 6),
        }
    return None


def build_deviation_and_ownership_audit(
    *,
    account_id: Optional[int] = None,
    deployment_id: Optional[int] = None,
    public_only: bool = False,
) -> Dict[str, Any]:
    """Build unified execution slippage deviation (bps) & position ownership isolation report."""
    database.ensure_engine_tables()
    database.ensure_trading_tables()
    db = database.SessionLocal()
    try:
        # 1. Virtual Account Order Slippage & Rejection Stats
        vq = db.query(EngineVirtualOrder)
        if deployment_id is not None:
            vq = vq.filter(EngineVirtualOrder.deployment_id == int(deployment_id))
        if public_only:
            public_dep_ids = public_deployment_ids_query(db).filter(
                EngineDeployment.is_archived.is_(False),
            )
            vq = vq.filter(EngineVirtualOrder.deployment_id.in_(public_dep_ids))
        v_orders = vq.order_by(EngineVirtualOrder.id.desc()).limit(250).all()

        v_filled = [o for o in v_orders if o.status == "FILLED" and o.slippage_bps is not None]
        v_rejected = [o for o in v_orders if o.status.startswith("REJECTED_")]
        v_slip_vals = [float(o.slippage_bps) for o in v_filled if o.slippage_bps is not None]
        v_gap_vals = [float(o.gap_plus_slip_bps) for o in v_filled if o.gap_plus_slip_bps is not None]

        virtual_summary = {
            "total_orders": len(v_orders),
            "filled_count": len(v_filled),
            "rejected_count": len(v_rejected),
            "avg_open_slippage_bps": round(sum(v_slip_vals) / len(v_slip_vals), 2) if v_slip_vals else None,
            "max_open_slippage_bps": round(max(v_slip_vals), 2) if v_slip_vals else None,
            "avg_signal_to_fill_bps": round(sum(v_gap_vals) / len(v_gap_vals), 2) if v_gap_vals else None,
            "rejection_breakdown": {
                st: sum(1 for o in v_rejected if o.status == st)
                for st in sorted({o.status for o in v_rejected})
            },
        }

        # 2. Paper / Broker OMS Execution Slippage by Strategy
        oq = db.query(ExecutionOrder).filter(
            ExecutionOrder.status.in_(("FILLED", "PARTIALLY_FILLED"))
        )
        if public_only:
            oq = oq.filter(ExecutionOrder.id == -1)
        if account_id is not None:
            oq = oq.filter(ExecutionOrder.account_id == int(account_id))
        oms_orders = oq.order_by(ExecutionOrder.id.desc()).limit(300).all()

        by_strat: Dict[str, List[float]] = {}
        recent_oms_fills: List[Dict[str, Any]] = []
        for o in oms_orders:
            ref_px = float(o.reference_price or o.limit_price or 0.0)
            fill_px = float(o.filled_avg_price or 0.0)
            bps = compute_adverse_slippage_bps(o.side, ref_px, fill_px)
            if bps is None:
                continue
            sk = (o.strategy_id or "").strip() or "manual"
            by_strat.setdefault(sk, []).append(bps)
            if len(recent_oms_fills) < 30:
                recent_oms_fills.append(
                    {
                        "order_id": o.id,
                        "account_id": o.account_id,
                        "strategy_id": sk,
                        "symbol": o.symbol,
                        "side": o.side,
                        "filled_qty": round(float(o.filled_qty or 0.0), 6),
                        "reference_price": round(ref_px, 4),
                        "filled_avg_price": round(fill_px, 4),
                        "adverse_slippage_bps": bps,
                        "environment": o.environment,
                    }
                )

        oms_strategy_stats = [
            {
                "strategy_id": sk,
                "fills_count": len(vals),
                "avg_adverse_slippage_bps": round(sum(vals) / len(vals), 2),
                "worst_adverse_slippage_bps": round(max(vals), 2),
                "drift_warning": (sum(vals) / len(vals)) > 25.0,
            }
            for sk, vals in sorted(by_strat.items(), key=lambda kv: kv[0])
        ]

        # 3. Per-Strategy vs Manual Position Ownership Breakdown
        pq = db.query(StrategyPosition).filter(StrategyPosition.quantity > 1e-9)
        if public_only:
            pq = pq.filter(StrategyPosition.id == -1)
        if account_id is not None:
            pq = pq.filter(StrategyPosition.account_id == int(account_id))
        pos_rows = pq.order_by(
            StrategyPosition.account_id.asc(),
            StrategyPosition.symbol.asc(),
            StrategyPosition.strategy_id.asc(),
            StrategyPosition.strategy_version_id.asc(),
        ).all()

        ownership_rows = [
            {
                "account_id": r.account_id,
                "symbol": r.symbol,
                "strategy_id": r.strategy_id,
                "strategy_version_id": int(r.strategy_version_id or 0) or None,
                "is_manual_protected": r.strategy_id == "manual",
                "quantity": round(float(r.quantity), 6),
                "avg_entry_price": round(float(r.avg_entry_price or 0.0), 4),
                "realized_pnl": round(float(r.realized_pnl or 0.0), 2),
            }
            for r in pos_rows
        ]

        # 4. Active Guardian Alerts
        guardian_q = db.query(EngineDeployment).filter(
            EngineDeployment.is_archived.is_(False),
            EngineDeployment.guardian_state.in_(("WATCH", "PAUSED_BY_GUARDIAN")),
        )
        if public_only:
            guardian_q = build_public_deployment_query(db).filter(
                EngineDeployment.is_archived.is_(False),
                EngineDeployment.guardian_state.in_(("WATCH", "PAUSED_BY_GUARDIAN")),
            )
        guardian_rows = guardian_q.order_by(EngineDeployment.updated_at.desc()).all()
        guardian_alerts = [
            {
                "deployment_id": g.id,
                "name_zh": g.name_zh,
                "guardian_state": g.guardian_state,
                "max_drawdown_pct": round(float(g.max_drawdown_pct or 0.0), 2),
                "max_allowed_dd_pct": round(float(g.max_allowed_dd_pct or 20.0), 2),
                "reason_zh": g.guardian_reason_zh,
            }
            for g in guardian_rows
        ]

        return {
            "virtual_execution_audit": virtual_summary,
            "oms_strategy_slippage": oms_strategy_stats,
            "recent_oms_fills": recent_oms_fills,
            "position_ownership": ownership_rows,
            "guardian_alerts": guardian_alerts,
        }
    finally:
        db.close()
