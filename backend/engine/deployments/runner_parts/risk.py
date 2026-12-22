"""Deployment risk policy, same-day purchases and order checks."""

from __future__ import annotations

import math
from typing import Any, Dict, Optional, Sequence

from models.engine_models import EngineDeployment


def _deployment_risk_policy(
    db,
    *,
    symbol: Optional[str] = None,
    cash_parking_symbol: Optional[str] = None,
) -> Dict[str, Any]:
    """S3-C2: reuse the single RiskGuard policy for deployment virtual orders.

    Stop-loss is enforced by the deployment's daily ATR stop overlay, not by a per-order
    stop instruction, so `require_stop_loss` is turned off for this virtual book; all other
    hard limits (equity, market data trust, position/gross concentration, drawdown) stay on.
    """
    from models.trading import RiskPolicy
    from trading.execution_service import _serialize_policy

    row = db.query(RiskPolicy).order_by(RiskPolicy.id.asc()).first()
    if row is None:
        return {
            "execution_mode": "READ_ONLY_PAPER",
            "kill_switch_active": False,
            "max_risk_per_trade_pct": 1.5,
            "max_position_pct": 20.0,
            "max_gross_exposure_pct": 95.0,
            "max_daily_loss_pct": 4.0,
            "halve_drawdown_pct": 5.0,
            "max_total_drawdown_pct": 10.0,
            "max_adv_pct": 2.0,
            "max_daily_orders": 100,
            "pending_order_ttl_minutes": 60,
            "require_stop_loss": False,
            "symbol_whitelist": [],
        }
    policy = _serialize_policy(row)
    # Stop-loss is enforced by the deployment's daily ATR stop overlay rather than a
    # per-order stop instruction, while global RiskPolicy upper limits
    # (`max_position_pct`, `max_gross_exposure_pct`, drawdown, kill-switch) are
    # preserved verbatim and never silently loosened (QuantPilot 2.0 Phase 0 V-07).
    policy["require_stop_loss"] = False
    _ = (symbol, cash_parking_symbol)
    return policy


def _same_day_bought_qty(db, deployment_id: int, symbol: str, bar_date: str) -> float:
    """Today's filled BUY quantity for one deployment/symbol (T+1 only locks that portion)."""
    from models.engine_models import EngineVirtualOrder

    try:
        db.flush()
    except Exception:
        pass
    rows = (
        db.query(EngineVirtualOrder)
        .filter(
            EngineVirtualOrder.deployment_id == int(deployment_id),
            EngineVirtualOrder.symbol == str(symbol).upper(),
            EngineVirtualOrder.side == "BUY",
            EngineVirtualOrder.status == "FILLED",
            EngineVirtualOrder.filled_bar_date == str(bar_date),
        )
        .all()
    )
    return float(sum(float(row.filled_qty or 0.0) for row in rows))


def _deployment_risk_gate(
    db,
    dep: EngineDeployment,
    *,
    symbol: str,
    side: str,
    quantity: float,
    price: float,
    current_equity: float,
    existing_qty: float,
    existing_value: float,
    holdings_value: float,
    held_symbols: Sequence[str],
    prices_unreliable: bool = False,
    cash_parking_symbol: Optional[str] = None,
    same_day_bought_qty: float = 0.0,
) -> Dict[str, Any]:
    """Run the same RiskGuard as live/manual orders before a virtual fill (S3-C2)."""
    from trading.brokers.base import OrderRequest
    from trading.risk_guard import RiskGuard

    norm_side = str(side or "BUY").upper()
    if norm_side != "SELL" and (not math.isfinite(float(current_equity)) or float(current_equity) <= 0):
        return {
            "allowed": False,
            "reason": "账户有效净值不可用（<=0 或非有限值），RiskGuard 拒绝新开仓。",
            "size_multiplier": 1.0,
            "checks": [],
        }
    policy = _deployment_risk_policy(db, symbol=symbol, cash_parking_symbol=cash_parking_symbol)
    # RiskGuard expects venue market names, not the deployment timeframe ("1d").
    try:
        from data_gateway.symbols import resolve_symbol_identity

        market_for_risk = str(resolve_symbol_identity(str(symbol)).get("market") or "us_equity")
    except Exception:
        market_for_risk = "us_equity"
    req = OrderRequest(
        client_order_id=f"virt_{dep.id}_{str(symbol).upper()}"[:96],
        symbol=str(symbol).upper(),
        market=market_for_risk,
        side=norm_side,
        order_type="MARKET",
        quantity=max(float(quantity or 0.0), 1e-9),
        reference_price=max(float(price or 0.0), 1e-9),
        currency="USD",
        note="deployment virtual paper",
    )
    res = RiskGuard.evaluate(
        order_req=req,
        account_broker="local_paper",
        account_environment="PAPER",
        account_access_mode="TRADE_ENABLED",
        policy=policy,
        current_equity=float(current_equity),
        existing_symbol_qty=float(existing_qty or 0.0),
        existing_symbol_value=float(existing_value or 0.0),
        total_holdings_value=float(holdings_value or 0.0),
        peak_equity=float(dep.peak_equity or current_equity),
        prices_unreliable=bool(prices_unreliable),
        held_symbols=list(held_symbols or []),
        same_day_bought_qty=float(same_day_bought_qty or 0.0),
    )
    hard = [c for c in res.checks if not c.passed and str(c.severity).upper() == "HARD"]
    reason = "；".join(c.detail for c in hard) if hard else (res.summary or "")
    return {
        "allowed": bool(res.allowed),
        "reason": reason or "通过 RiskGuard",
        "size_multiplier": float(res.size_multiplier or 1.0),
        "checks": [c.to_dict() for c in res.checks],
        "auto_kill_switch": bool(res.auto_trigger_kill_switch),
    }
