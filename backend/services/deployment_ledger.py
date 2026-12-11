"""统一模拟账本：部署虚拟盘（engine_virtual_*）是唯一可信的组合账本（S3-C1）。

背景（docs/audit/34 S3B-F1/F2）：
- 10 个 `VIRTUAL_PAPER` 部署各自维护 cash / positions / orders / valuations，独立复算 0 FAIL；
- 但日报/周报/组合摘要此前读 legacy `SimulatedAccount`（200k 空仓），导致
  “1,332,500 CNY / 0 持仓” 与 “舰队 6,744,656 CNY / 49 持仓” 并存。

本模块只做只读聚合，不写任何表：
- `get_fleet_ledger()`：部署数、权益/现金/持仓/成交（含 CNY/USD/HKD 三币种视图）；
- `get_fleet_positions()`：按标的聚合的持仓（供日报持仓风险段使用）；
- `legacy_simulated_account_notice()`：legacy 账户的只读/下线说明。

legacy `SimulatedAccount` 保留为历史只读，不再作为报表主账本。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from models.engine_models import (
    EngineDeployment,
    EngineVirtualOrder,
    EngineVirtualPosition,
    EngineVirtualValuation,
)
from services.fx_rates import (
    SUPPORTED_DISPLAY_CURRENCIES,
    cross_rate,
    get_units_per_usd_snapshot,
    normalize_currency_code,
)

DEPLOYMENT_LEDGER_SOURCE = "DEPLOYMENT_VIRTUAL_LEDGER"
LEGACY_SIMULATED_ACCOUNT_SOURCE = "LEGACY_SIMULATED_ACCOUNT_READONLY"
LEGACY_SIMULATED_ACCOUNT_NOTICE_ZH = (
    "legacy SimulatedAccount/PortfolioHolding 为历史只读账本，不再作为日报/周报/组合摘要的当前账本；"
    "当前模拟组合统一以 10 个部署虚拟盘（engine_virtual_*）为准。"
)


def legacy_simulated_account_notice() -> Dict[str, Any]:
    return {
        "source": LEGACY_SIMULATED_ACCOUNT_SOURCE,
        "status": "READONLY_DEPRECATED",
        "writable": False,
        "used_as_primary": False,
        "note_zh": LEGACY_SIMULATED_ACCOUNT_NOTICE_ZH,
    }


def deployment_currency(dep: EngineDeployment) -> str:
    """Infer the deployment account currency from its universe reference."""
    ref = str(dep.universe_ref or "").upper()
    if "POOL:HK" in ref or ref.startswith("HK"):
        return "HKD"
    if "POOL:CN" in ref or ref.startswith("CN"):
        return "CNY"
    return "USD"


def _latest_valuations(db) -> Dict[int, EngineVirtualValuation]:
    latest: Dict[int, EngineVirtualValuation] = {}
    for row in db.query(EngineVirtualValuation).order_by(EngineVirtualValuation.id.asc()).all():
        latest[int(row.deployment_id)] = row
    return latest


def _aggregate_positions(db) -> List[Dict[str, Any]]:
    rows = (
        db.query(EngineVirtualPosition)
        .filter(EngineVirtualPosition.quantity > 0)
        .order_by(EngineVirtualPosition.symbol.asc(), EngineVirtualPosition.deployment_id.asc())
        .all()
    )
    aggregated: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        sym = str(row.symbol or "").upper()
        if not sym:
            continue
        bucket = aggregated.setdefault(
            sym,
            {
                "symbol": sym,
                "market": row.market,
                "currency": normalize_currency_code(row.currency, fallback="USD"),
                "quantity": 0.0,
                "cost_value": 0.0,
                "market_value": 0.0,
                "unrealized_pnl": 0.0,
                "last_price": float(row.last_price or 0.0),
                "deployments": [],
            },
        )
        qty = float(row.quantity or 0.0)
        bucket["quantity"] += qty
        bucket["cost_value"] += qty * float(row.avg_entry_price or 0.0)
        bucket["market_value"] += float(row.market_value or 0.0)
        bucket["unrealized_pnl"] += float(row.unrealized_pnl or 0.0)
        bucket["last_price"] = float(row.last_price or bucket["last_price"])
        bucket["deployments"].append(int(row.deployment_id))
    out: List[Dict[str, Any]] = []
    for item in aggregated.values():
        qty = float(item["quantity"])
        item["avg_entry_price"] = round(item["cost_value"] / qty, 6) if qty > 1e-12 else 0.0
        item.pop("cost_value", None)
        item["market_value"] = round(float(item["market_value"]), 4)
        item["unrealized_pnl"] = round(float(item["unrealized_pnl"]), 4)
        item["deployments"] = sorted(set(item["deployments"]))
        out.append(item)
    return out


def get_fleet_ledger(db: Optional[Any] = None) -> Dict[str, Any]:
    """Read-only aggregate of the deployment virtual ledger (the single simulated book)."""
    owns_session = db is None
    if owns_session:
        from database import SessionLocal

        db = SessionLocal()
    try:
        deployments = (
            db.query(EngineDeployment)
            .filter(EngineDeployment.is_archived.is_(False))
            .order_by(EngineDeployment.id.asc())
            .all()
        )
        latest = _latest_valuations(db)
        positions = _aggregate_positions(db)
        orders = db.query(EngineVirtualOrder).all()

        fx_snap = get_units_per_usd_snapshot()
        rates = dict(fx_snap.get("rates_per_usd") or {})

        filled = [o for o in orders if str(o.status or "").upper() == "FILLED"]
        filled_buy = [o for o in filled if str(o.side or "").upper() == "BUY"]
        filled_sell = [o for o in filled if str(o.side or "").upper() == "SELL"]
        rejected = [o for o in orders if str(o.status or "").upper().startswith("REJECTED")]
        risk_rejected = [o for o in orders if str(o.status or "").upper() == "REJECTED_RISK_GUARD"]
        cash_rejected = [o for o in orders if str(o.status or "").upper() == "REJECTED_CASH"]
        pending = [o for o in orders if str(o.status or "").upper().startswith("PENDING")]

        # S3-E H1: every order's realized PnL/fee is native to its deployment's currency.
        # Convert each order separately with the same FX snapshot before putting it in a view.
        dep_by_id = {int(d.id): d for d in deployments}
        native_realized: Dict[str, float] = {}
        native_fees: Dict[str, float] = {}
        for order in filled_sell:
            dep = dep_by_id.get(int(order.deployment_id))
            ccy = deployment_currency(dep) if dep is not None else "USD"
            native_realized[ccy] = native_realized.get(ccy, 0.0) + float(order.realized_pnl or 0.0)
        for order in filled:
            dep = dep_by_id.get(int(order.deployment_id))
            ccy = deployment_currency(dep) if dep is not None else "USD"
            native_fees[ccy] = native_fees.get(ccy, 0.0) + float(order.fee or 0.0)

        def _converted(native_by_ccy: Dict[str, float], target: str) -> float:
            return sum(amount * cross_rate(ccy, target, rates) for ccy, amount in native_by_ccy.items())

        views: Dict[str, Dict[str, Any]] = {}
        for target in SUPPORTED_DISPLAY_CURRENCIES:
            equity = cash = holdings_value = initial_capital = 0.0
            unrealized = 0.0
            position_value = 0.0
            per_currency_totals: Dict[str, Dict[str, float]] = {}
            for dep in deployments:
                ccy = deployment_currency(dep)
                rate = cross_rate(ccy, target, rates)
                val = latest.get(int(dep.id))
                dep_equity = float(val.equity) if val is not None else float(dep.current_equity or 0.0)
                dep_cash = float(val.cash) if val is not None else float(dep.cash or 0.0)
                dep_holdings = float(val.holdings_value) if val is not None else max(0.0, dep_equity - dep_cash)
                dep_initial = float(dep.initial_capital or 0.0)
                equity += dep_equity * rate
                cash += dep_cash * rate
                holdings_value += dep_holdings * rate
                initial_capital += dep_initial * rate
                bucket = per_currency_totals.setdefault(
                    ccy, {"equity": 0.0, "cash": 0.0, "holdings_value": 0.0, "initial_capital": 0.0}
                )
                bucket["equity"] += dep_equity
                bucket["cash"] += dep_cash
                bucket["holdings_value"] += dep_holdings
                bucket["initial_capital"] += dep_initial
            for ccy, amount in native_realized.items():
                per_currency_totals.setdefault(ccy, {})["realized_pnl_native"] = amount
            for ccy, amount in native_fees.items():
                per_currency_totals.setdefault(ccy, {})["fees_native"] = amount
            for pos in positions:
                rate = cross_rate(pos["currency"], target, rates)
                position_value += float(pos["market_value"]) * rate
                unrealized += float(pos["unrealized_pnl"]) * rate
            realized = _converted(native_realized, target)
            fees = _converted(native_fees, target)
            views[target] = {
                "currency": target,
                "equity": round(equity, 2),
                "cash": round(cash, 2),
                "holdings_value": round(holdings_value, 2),
                "initial_capital": round(initial_capital, 2),
                "unrealized_pnl": round(unrealized, 2),
                "realized_pnl": round(realized, 2),
                "fees": round(fees, 2),
                "return_pct": round(((equity - initial_capital) / initial_capital) * 100.0, 2)
                if initial_capital > 0
                else None,
                "positions_count": len(positions),
                "filled_orders_count": len(filled),
                "native_totals": {k: {kk: round(vv, 4) for kk, vv in v.items()} for k, v in per_currency_totals.items()},
            }

        position_rows_count = (
            db.query(EngineVirtualPosition).count()
        )
        non_zero_positions_count = (
            db.query(EngineVirtualPosition).filter(EngineVirtualPosition.quantity > 0).count()
        )
        return {
            "available": bool(deployments),
            "source": DEPLOYMENT_LEDGER_SOURCE,
            "checked_at_utc": datetime.now(timezone.utc).isoformat(),
            "deployments_count": len(deployments),
            "running_count": sum(1 for d in deployments if str(d.status or "").upper() == "RUNNING"),
            "positions": positions,
            "positions_count": len(positions),
            # 49 行持仓记录（含 0 仓历史行）；19 个非零在册持仓；11 个去重标的
            "position_rows_count": position_rows_count,
            "non_zero_positions_count": non_zero_positions_count,
            "distinct_symbols_count": len(positions),
            "orders": {
                "total": len(orders),
                "filled_total": len(filled),
                "filled_buy": len(filled_buy),
                "filled_sell": len(filled_sell),
                "rejected_total": len(rejected),
                "risk_rejected_total": len(risk_rejected),
                "cash_rejected_total": len(cash_rejected),
                "pending_total": len(pending),
                # Base aggregate is CNY (explicit); native per-currency values stay under
                # `native` and each view has its own converted realized_pnl/fees.
                "base_currency": "CNY",
                "realized_pnl": round(_converted(native_realized, "CNY"), 2),
                "fees": round(_converted(native_fees, "CNY"), 2),
                "native": {
                    "realized_pnl": round(sum(native_realized.values()), 2),
                    "fees": round(sum(native_fees.values()), 2),
                    "by_currency": {
                        **{
                            ccy: {"realized_pnl": round(amount, 4)}
                            for ccy, amount in native_realized.items()
                        },
                        **{
                            ccy: {**({"realized_pnl": round(native_realized.get(ccy, 0.0), 4)}), "fees": round(amount, 4)}
                            for ccy, amount in native_fees.items()
                        },
                    },
                },
                "slippage_bps_avg": round(
                    sum(float(o.slippage_bps) for o in filled if o.slippage_bps is not None)
                    / max(1, sum(1 for o in filled if o.slippage_bps is not None)),
                    2,
                )
                if any(o.slippage_bps is not None for o in filled)
                else None,
            },
            "views": views,
            "fx_quality": fx_snap.get("fx_quality"),
            "rates_per_usd": rates,
            "legacy_simulated_account": legacy_simulated_account_notice(),
        }
    finally:
        if owns_session:
            db.close()


def get_fleet_positions(db: Optional[Any] = None) -> List[Dict[str, Any]]:
    """Aggregated non-zero deployment positions for report/holding-risk sections."""
    ledger = get_fleet_ledger(db=db)
    return list(ledger.get("positions") or [])
