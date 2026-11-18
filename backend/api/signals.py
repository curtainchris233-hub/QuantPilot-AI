from fastapi import APIRouter, HTTPException, Body
from typing import Dict, Any, List, Optional
from decision.matrix import DecisionMatrixEngine
from decision.plan_generator import TradePlanGenerator
from decision.daily_brief import DailyBriefGenerator
from scoring.fusion import ScoreFusionEngine
from data_gateway.gateway import gateway
from config import settings
from database import SessionLocal
from models.trade import SimulatedOrder, PortfolioHolding
from datetime import datetime

router = APIRouter(prefix="/api/signals", tags=["Signals & Trade Plans"])

@router.get("/active")
def get_active_signals():
    """
    Returns active signals categorized into L1 Risk Exits, L2 Trade Setups, and L3 Watchlist.
    """
    l1 = []
    l2 = []
    l3 = []

    for sym in settings.DEFAULT_UNIVERSE:
        try:
            scores = ScoreFusionEngine.evaluate_symbol(sym, save_to_db=False)
            decision = DecisionMatrixEngine.evaluate(sym, scores)
            payload = {
                "symbol": sym,
                "name": scores.get("name", sym),
                "price": scores.get("price", 0.0),
                "change_percent": scores.get("change_percent", 0.0),
                "scores": {
                    "investment": scores["investment_score"],
                    "timing": scores["timing_score"],
                    "risk": scores["risk_score"],
                    "composite": scores["composite_score"]
                },
                "decision": decision
            }

            if decision["level"] == "L1":
                l1.append(payload)
            elif decision["level"] == "L2":
                # Auto-generate trade plan draft for L2
                plan = TradePlanGenerator.generate_plan(sym, scores["price"], scores)
                payload["trade_plan"] = plan
                l2.append(payload)
            else:
                l3.append(payload)
        except Exception:
            continue

    return {
        "l1_risk_exits": l1,
        "l2_trade_opportunities": l2,
        "l3_watchlist": l3,
        "updated_at": datetime.utcnow().isoformat()
    }

@router.get("/daily-brief")
def get_daily_brief(force_regenerate: bool = False):
    """
    Get 08:00 AM BJT Daily Research Brief report.
    """
    from database import SessionLocal
    from models.signal import DailyBrief
    import json

    db = SessionLocal()
    try:
        if not force_regenerate:
            record = db.query(DailyBrief).order_by(DailyBrief.id.desc()).first()
            if record:
                return {
                    "date": record.date_str,
                    "market_overview": json.loads(record.market_overview_json) if record.market_overview_json else {},
                    "l1_count": record.l1_count,
                    "l2_count": record.l2_count,
                    "l3_count": record.l3_count,
                    "markdown": record.full_markdown
                }
        
        # Generate fresh brief
        brief = DailyBriefGenerator.generate()
        return brief
    finally:
        db.close()

@router.post("/generate-plan/{symbol}")
def generate_trade_plan(symbol: str, equity: float = 100000.0, risk_budget_pct: float = 1.5):
    """
    Generates a disciplined trade plan for any symbol with stop loss, targets, and position sizing.
    """
    symbol = symbol.upper().strip()
    scores = ScoreFusionEngine.evaluate_symbol(symbol, save_to_db=False)
    quote = gateway.get_quote(symbol)
    price = quote.get("price", 100.0)

    plan = TradePlanGenerator.generate_plan(
        symbol, price, scores, portfolio_equity=equity, risk_budget_pct=risk_budget_pct
    )
    return plan

@router.post("/confirm-order")
def confirm_order(order_payload: Dict[str, Any] = Body(...)):
    """
    Simulates order execution and updates portfolio holdings.
    """
    symbol = order_payload.get("symbol", "").upper().strip()
    side = order_payload.get("side", "BUY")
    shares = float(order_payload.get("shares", 10))
    price = float(order_payload.get("price", 100.0))

    if not symbol or shares <= 0 or price <= 0:
        raise HTTPException(status_code=400, detail="Invalid order parameters")

    db = SessionLocal()
    try:
        # 1. Record simulated order
        order = SimulatedOrder(
            symbol=symbol,
            side=side,
            order_type="LIMIT",
            quantity=shares,
            price=price,
            filled_price=price,
            status="FILLED",
            commission=1.0,
            slippage=price * 0.0005 * shares
        )
        db.add(order)

        # 2. Update portfolio holding
        holding = db.query(PortfolioHolding).filter_by(symbol=symbol).first()
        if side == "BUY":
            if not holding:
                holding = PortfolioHolding(
                    symbol=symbol,
                    quantity=shares,
                    avg_cost=price,
                    current_price=price,
                    market_value=shares * price,
                    unrealized_pnl=0.0,
                    pnl_percent=0.0
                )
                db.add(holding)
            else:
                total_qty = holding.quantity + shares
                total_cost = (holding.quantity * holding.avg_cost) + (shares * price)
                holding.quantity = total_qty
                holding.avg_cost = total_cost / total_qty
                holding.current_price = price
                holding.market_value = total_qty * price
                holding.unrealized_pnl = holding.market_value - total_cost
                holding.pnl_percent = (holding.unrealized_pnl / total_cost) * 100.0
        elif side == "SELL" and holding:
            holding.quantity = max(0.0, holding.quantity - shares)
            holding.market_value = holding.quantity * price
            if holding.quantity == 0:
                db.delete(holding)

        db.commit()
        return {"status": "SUCCESS", "message": f"{side} {shares} shares of {symbol} at ${price:.2f} executed."}
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        db.close()

@router.get("/portfolio")
def get_portfolio():
    """
    Get current simulated portfolio holdings and performance summary.
    """
    db = SessionLocal()
    try:
        holdings = db.query(PortfolioHolding).all()
        result = []
        total_value = 0.0
        total_pnl = 0.0
        
        for h in holdings:
            # Refresh price
            q = gateway.get_quote(h.symbol)
            cur_p = q.get("price", h.avg_cost)
            mkt_val = h.quantity * cur_p
            pnl = (cur_p - h.avg_cost) * h.quantity
            pnl_pct = (pnl / (h.quantity * h.avg_cost)) * 100.0 if h.avg_cost > 0 else 0.0

            result.append({
                "symbol": h.symbol,
                "shares": h.quantity,
                "avg_cost": round(h.avg_cost, 2),
                "current_price": round(cur_p, 2),
                "market_value": round(mkt_val, 2),
                "unrealized_pnl": round(pnl, 2),
                "pnl_percent": round(pnl_pct, 2)
            })
            total_value += mkt_val
            total_pnl += pnl

        cash = 100000.0 - (total_value - total_pnl)
        total_nav = max(100000.0, cash + total_value)

        return {
            "cash": round(max(0.0, cash), 2),
            "holdings_value": round(total_value, 2),
            "total_nav": round(total_nav, 2),
            "total_unrealized_pnl": round(total_pnl, 2),
            "holdings": result
        }
    finally:
        db.close()
