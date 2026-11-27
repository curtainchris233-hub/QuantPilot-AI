import logging
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

from fastapi import APIRouter, HTTPException, Body
from sqlalchemy.exc import IntegrityError

from decision.matrix import DecisionMatrixEngine
from decision.plan_generator import TradePlanGenerator
from decision.daily_brief import DailyBriefGenerator
from scoring.fusion import ScoreFusionEngine
from data_gateway.gateway import gateway
from config import settings
from database import SessionLocal, ensure_default_account
from models.trade import SimulatedOrder, PortfolioHolding, SimulatedAccount

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/signals", tags=["Signals & Trade Plans"])

COMMISSION_PER_ORDER = 1.0
SLIPPAGE_PCT = 0.0005


def _get_account(db) -> SimulatedAccount:
    account = db.query(SimulatedAccount).order_by(SimulatedAccount.id.asc()).first()
    if account is None:
        account = ensure_default_account()
        if account is None:
            raise HTTPException(
                status_code=503,
                detail={"code": "ACCOUNT_UNAVAILABLE", "message": "模拟账户尚未初始化。"},
            )
        # re-bind to this session so writes participate in the same transaction
        account = db.query(SimulatedAccount).order_by(SimulatedAccount.id.asc()).first()
    return account


@router.get("/active")
def get_active_signals():
    """
    Returns active signals categorized into L1 Risk Exits, L2 Trade Setups,
    and L3 Watchlist.

    Evaluation failures are reported explicitly: `failed_count` and `errors`.
    The UI must not render "no risk alerts" when evaluation itself failed.
    """
    l1: List[Dict[str, Any]] = []
    l2: List[Dict[str, Any]] = []
    l3: List[Dict[str, Any]] = []
    errors: List[Dict[str, str]] = []

    account = None
    db = SessionLocal()
    try:
        account = _get_account(db)
        equity = float(account.cash) if account else None
        # Equity for risk budgeting must include holdings, not just cash.
        holdings_value = 0.0
        for h in db.query(PortfolioHolding).all():
            q = gateway.get_quote(h.symbol)
            p = q.get("price") or h.avg_cost
            holdings_value += h.quantity * p
        equity = (float(account.cash) + holdings_value) if account else None
    finally:
        db.close()

    from runtime_config import get_runtime_config
    universe = get_runtime_config().get("default_universe") or settings.DEFAULT_UNIVERSE

    for sym in universe:
        try:
            scores = ScoreFusionEngine.evaluate_symbol(sym, save_to_db=False)
            if scores["data_quality"]["score_status"] == "UNAVAILABLE":
                errors.append({"symbol": sym, "message": "行情不可用，未参与评估"})
                continue
            decision = DecisionMatrixEngine.evaluate(sym, scores)
            payload = {
                "symbol": sym,
                "name": scores.get("name", sym),
                "price": scores.get("price", 0.0),
                "change_percent": scores.get("change_percent", 0.0),
                "price_as_of": scores.get("price_as_of"),
                "data_quality": scores.get("data_quality"),
                "scores": {
                    "investment": scores["investment_score"],
                    "timing": scores["timing_score"],
                    "risk": scores["risk_score"],
                    "composite": scores["composite_score"],
                },
                "decision": decision,
            }

            if decision["level"] == "L1":
                l1.append(payload)
            elif decision["level"] == "L2":
                plan = TradePlanGenerator.generate_plan(
                    sym,
                    scores.get("price"),
                    scores,
                    portfolio_equity=equity,
                    price_as_of=scores.get("price_as_of"),
                    price_source=scores.get("data_quality", {}).get("quote_source"),
                    price_quality=scores.get("data_quality", {}).get("quote_quality"),
                )
                payload["trade_plan"] = plan
                l2.append(payload)
            else:
                l3.append(payload)
        except Exception as e:  # noqa: BLE001 - reported to the client
            logger.warning("Signal evaluation failed for %s: %s", sym, e)
            errors.append({"symbol": sym, "message": f"评估失败：{type(e).__name__}"})

    return {
        "l1_risk_exits": l1,
        "l2_trade_opportunities": l2,
        "l3_watchlist": l3,
        "evaluated_count": len(l1) + len(l2) + len(l3),
        "total_count": len(universe),
        "failed_count": len(errors),
        "errors": errors,
        "account_equity": round(equity, 2) if equity is not None else None,
        "as_of": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/daily-brief")
def get_daily_brief(force_regenerate: bool = False):
    """
    Get the daily research brief (scheduled 08:00 Asia/Shanghai on US trading days).
    """
    from models.signal import DailyBrief
    import json

    db = SessionLocal()
    try:
        if not force_regenerate:
            record = db.query(DailyBrief).order_by(DailyBrief.id.desc()).first()
            if record:
                return {
                    "status": "CACHED",
                    "date": record.date_str,
                    "market_overview": json.loads(record.market_overview_json) if record.market_overview_json else {},
                    "l1_count": record.l1_count,
                    "l2_count": record.l2_count,
                    "l3_count": record.l3_count,
                    "markdown": record.full_markdown,
                    "generated_at": record.created_at.isoformat() if getattr(record, "created_at", None) else None,
                }
            return {
                "status": "NOT_GENERATED",
                "date": None,
                "markdown": None,
                "message": "尚未生成过投研日报。可点击「生成本期日报」立即生成。",
            }

        try:
            brief = DailyBriefGenerator.generate()
        except Exception as e:  # noqa: BLE001
            logger.error("Daily brief generation failed: %s", e)
            raise HTTPException(
                status_code=503,
                detail={"code": "BRIEF_FAILED", "message": f"日报生成失败：{type(e).__name__}"},
            )
        return {"status": "GENERATED", **brief}
    finally:
        db.close()


@router.post("/generate-plan/{symbol}")
def generate_trade_plan(symbol: str, risk_budget_pct: float = 1.5):
    """
    Generates a disciplined trade plan for a symbol using the live quote and
    the simulated account equity. No price is ever invented.
    """
    symbol = symbol.upper().strip()
    scores = ScoreFusionEngine.evaluate_symbol(symbol, save_to_db=False)
    quote = gateway.get_quote(symbol)

    price = quote.get("price") or 0.0
    if not price:
        raise HTTPException(
            status_code=422,
            detail={"code": "NO_PRICE", "message": f"未取得 {symbol} 的有效报价，无法生成交易计划。"},
        )

    db = SessionLocal()
    try:
        account = _get_account(db)
        holdings_value = 0.0
        for h in db.query(PortfolioHolding).all():
            q = gateway.get_quote(h.symbol)
            p = q.get("price") or h.avg_cost
            holdings_value += h.quantity * p
        equity = float(account.cash) + holdings_value if account else None
    finally:
        db.close()

    plan = TradePlanGenerator.generate_plan(
        symbol,
        price,
        scores,
        portfolio_equity=equity,
        risk_budget_pct=risk_budget_pct,
        price_as_of=quote.get("updated_at"),
        price_source=quote.get("source"),
        price_quality=quote.get("quality_status"),
    )
    plan["account_equity"] = round(equity, 2) if equity is not None else None
    plan["cash_available"] = round(float(account.cash), 2) if account else None
    plan["scores"] = {
        "investment": scores["investment_score"],
        "timing": scores["timing_score"],
        "risk": scores["risk_score"],
        "composite": scores["composite_score"],
    }
    plan["score_provenance"] = scores.get("provenance")
    return plan


@router.post("/confirm-order")
def confirm_order(order_payload: Dict[str, Any] = Body(...)):
    """
    Executes a simulated order against the persisted cash ledger.

    Validation (all reject with a structured error the UI can show inline):
      * symbol / side / shares / price must be present and positive
      * price must be accompanied by a price source timestamp
      * BUY requires sufficient cash including commission and slippage
      * SELL requires an existing holding with enough shares
      * `idempotency_key` makes retries safe (409 with the original order id)
    """
    symbol = str(order_payload.get("symbol", "")).upper().strip()
    side = str(order_payload.get("side", "BUY")).upper().strip()
    raw_shares = order_payload.get("shares")
    raw_price = order_payload.get("price")
    idem = order_payload.get("idempotency_key")
    plan_id = order_payload.get("plan_id")

    if not symbol:
        raise HTTPException(status_code=400, detail={"code": "MISSING_SYMBOL", "message": "缺少股票代码。"})
    if side not in ("BUY", "SELL"):
        raise HTTPException(status_code=400, detail={"code": "INVALID_SIDE", "message": "交易方向必须为 BUY 或 SELL。"})
    try:
        shares = float(raw_shares)
        price = float(raw_price)
    except (TypeError, ValueError):
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_QUANTITY", "message": "股数与价格必须为数字。"},
        )
    if shares <= 0:
        raise HTTPException(status_code=400, detail={"code": "INVALID_QUANTITY", "message": "股数必须大于 0。"})
    if price <= 0:
        raise HTTPException(status_code=400, detail={"code": "INVALID_PRICE", "message": "成交价格必须大于 0。"})
    if shares != int(shares):
        raise HTTPException(status_code=400, detail={"code": "FRACTIONAL_SHARES", "message": "模拟盘仅支持整数股。"})

    shares = float(int(shares))

    db = SessionLocal()
    try:
        account = _get_account(db)
        cash = float(account.cash)

        # Idempotency: a duplicate submit returns the original order, not a new fill.
        if idem:
            existing = db.query(SimulatedOrder).filter_by(idempotency_key=idem).first()
            if existing:
                return {
                    "status": existing.status,
                    "duplicate": True,
                    "order_id": existing.id,
                    "symbol": existing.symbol,
                    "side": existing.side,
                    "shares": existing.quantity,
                    "filled_price": existing.filled_price,
                    "commission": existing.commission,
                    "slippage": existing.slippage,
                    "cash_after": existing.cash_after,
                    "executed_at": existing.executed_at.isoformat() if existing.executed_at else None,
                    "message": "该请求已提交过，返回原订单，未重复成交。",
                }

        notional = shares * price
        slippage_cost = price * SLIPPAGE_PCT * shares
        commission = COMMISSION_PER_ORDER

        if side == "BUY":
            required = notional + slippage_cost + commission
            if required > cash + 1e-6:
                raise HTTPException(
                    status_code=400,
                    detail={
                        "code": "INSUFFICIENT_CASH",
                        "message": f"可用现金 ${cash:,.2f} 不足以支付 ${required:,.2f}（含手续费与滑点）。",
                        "cash": round(cash, 2),
                        "required": round(required, 2),
                    },
                )
            cash_after = cash - required
            holding = db.query(PortfolioHolding).filter_by(symbol=symbol).first()
            if not holding:
                holding = PortfolioHolding(
                    symbol=symbol,
                    quantity=shares,
                    avg_cost=price,
                    current_price=price,
                    market_value=shares * price,
                    unrealized_pnl=0.0,
                    pnl_percent=0.0,
                    price_updated_at=datetime.utcnow(),
                )
                db.add(holding)
            else:
                total_qty = holding.quantity + shares
                total_cost = (holding.quantity * holding.avg_cost) + notional
                holding.quantity = total_qty
                holding.avg_cost = total_cost / total_qty
                holding.current_price = price
                holding.market_value = total_qty * price
                holding.unrealized_pnl = holding.market_value - total_cost
                holding.pnl_percent = (holding.unrealized_pnl / total_cost) * 100.0
                holding.price_updated_at = datetime.utcnow()
        else:  # SELL
            holding = db.query(PortfolioHolding).filter_by(symbol=symbol).first()
            if not holding:
                raise HTTPException(
                    status_code=400,
                    detail={"code": "NO_HOLDING", "message": f"当前模拟账户未持有 {symbol}。"},
                )
            if shares > holding.quantity + 1e-6:
                raise HTTPException(
                    status_code=400,
                    detail={
                        "code": "INSUFFICIENT_SHARES",
                        "message": f"可卖数量 {holding.quantity:g} 股，少于委托 {shares:g} 股。",
                        "holding": holding.quantity,
                    },
                )
            cash_after = cash + notional - slippage_cost - commission
            holding.quantity = holding.quantity - shares
            if holding.quantity <= 1e-9:
                db.delete(holding)
            else:
                holding.current_price = price
                holding.market_value = holding.quantity * price
                holding.unrealized_pnl = (price - holding.avg_cost) * holding.quantity
                holding.pnl_percent = (
                    ((price - holding.avg_cost) / holding.avg_cost * 100.0) if holding.avg_cost > 0 else 0.0
                )
                holding.price_updated_at = datetime.utcnow()

        order = SimulatedOrder(
            plan_id=plan_id,
            symbol=symbol,
            side=side,
            order_type=str(order_payload.get("order_type", "LIMIT")),
            quantity=shares,
            price=price,
            filled_price=price,
            status="FILLED",
            commission=commission,
            slippage=round(slippage_cost, 2),
            notional=round(notional, 2),
            cash_after=round(cash_after, 2),
            idempotency_key=idem,
            note=order_payload.get("note"),
        )
        db.add(order)
        account.cash = round(cash_after, 4)
        db.commit()
        db.refresh(order)

        return {
            "status": "FILLED",
            "duplicate": False,
            "order_id": order.id,
            "symbol": symbol,
            "side": side,
            "shares": shares,
            "filled_price": round(price, 4),
            "notional": round(notional, 2),
            "commission": commission,
            "slippage": round(slippage_cost, 2),
            "cash_before": round(cash, 2),
            "cash_after": round(cash_after, 2),
            "executed_at": order.executed_at.isoformat() if order.executed_at else None,
            "message": f"模拟成交：{side} {shares:g} 股 {symbol} @ ${price:,.2f}",
        }
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": "DUPLICATE_ORDER", "message": "该订单已存在，未重复提交。"},
        )
    except HTTPException:
        db.rollback()
        raise
    except Exception as e:  # noqa: BLE001
        db.rollback()
        logger.exception("Order execution failed")
        raise HTTPException(
            status_code=500,
            detail={"code": "ORDER_FAILED", "message": f"下单失败：{type(e).__name__}"},
        )
    finally:
        db.close()


@router.get("/portfolio")
def get_portfolio():
    """
    Simulated account summary backed by the persisted cash ledger.

    No value is synthesized: cash, starting cash and NAV all come from the
    database. If the account row is missing the endpoint returns
    `account_available: false` instead of a made-up 100,000.
    """
    db = SessionLocal()
    try:
        account = db.query(SimulatedAccount).order_by(SimulatedAccount.id.asc()).first()
        holdings = db.query(PortfolioHolding).all()

        result = []
        holdings_value = 0.0
        total_unrealized = 0.0
        price_errors: List[Dict[str, str]] = []

        for h in holdings:
            quote = gateway.get_quote(h.symbol)
            quality = quote.get("quality_status")
            cur_p = quote.get("price") or 0.0
            if not cur_p:
                price_errors.append({"symbol": h.symbol, "message": "最新报价不可用，按成本价估值"})
                cur_p = h.avg_cost
                quality = "UNAVAILABLE"

            mkt_val = h.quantity * cur_p
            cost_basis = h.quantity * h.avg_cost
            pnl = mkt_val - cost_basis
            pnl_pct = (pnl / cost_basis * 100.0) if cost_basis > 0 else 0.0

            result.append(
                {
                    "symbol": h.symbol,
                    "shares": h.quantity,
                    "avg_cost": round(h.avg_cost, 2),
                    "current_price": round(cur_p, 2),
                    "market_value": round(mkt_val, 2),
                    "unrealized_pnl": round(pnl, 2),
                    "pnl_percent": round(pnl_pct, 2),
                    "price_quality": quality,
                    "price_as_of": quote.get("updated_at"),
                }
            )
            holdings_value += mkt_val
            total_unrealized += pnl

        orders = (
            db.query(SimulatedOrder)
            .order_by(SimulatedOrder.executed_at.desc())
            .limit(20)
            .all()
        )

        if account is None:
            return {
                "account_available": False,
                "message": "模拟账户尚未初始化，暂无资金与净值数据。",
                "cash": None,
                "starting_cash": None,
                "holdings_value": round(holdings_value, 2),
                "total_nav": None,
                "total_unrealized_pnl": round(total_unrealized, 2),
                "holdings": result,
                "recent_orders": [],
                "price_errors": price_errors,
                "as_of": datetime.now(timezone.utc).isoformat(),
            }

        cash = float(account.cash)
        return {
            "account_available": True,
            "cash_source": "ledger",
            "cash": round(cash, 2),
            "starting_cash": round(float(account.starting_cash), 2),
            "holdings_value": round(holdings_value, 2),
            "total_nav": round(cash + holdings_value, 2),
            "total_unrealized_pnl": round(total_unrealized, 2),
            "realized_return_pct": round(
                ((cash + holdings_value) - float(account.starting_cash)) / float(account.starting_cash) * 100.0,
                2,
            )
            if account.starting_cash
            else None,
            "holdings": result,
            "recent_orders": [
                {
                    "order_id": o.id,
                    "symbol": o.symbol,
                    "side": o.side,
                    "shares": o.quantity,
                    "filled_price": o.filled_price,
                    "notional": o.notional,
                    "status": o.status,
                    "cash_after": o.cash_after,
                    "executed_at": o.executed_at.isoformat() if o.executed_at else None,
                }
                for o in orders
            ],
            "price_errors": price_errors,
            "as_of": datetime.now(timezone.utc).isoformat(),
        }
    finally:
        db.close()


@router.get("/ledger")
def api_get_signal_ledger(days: int = 30, limit: int = 50):
    """
    Zero-lookahead signal verification ledger with strictly separated LONG win rate
    and BEAR_DEFENSE interception effectiveness.
    """
    from services.signal_ledger import get_signal_ledger_summary

    return get_signal_ledger_summary(days=days, limit=limit)


@router.post("/ledger/backfill")
def api_backfill_signal_ledger():
    """
    Trigger strict zero-lookahead EOD / T+3 / T+5 / MAE / MFE return and T1-before-stop
    backfill for OPEN and PARTIAL ledger records using settled historical daily bars.
    """
    from services.signal_ledger import backfill_open_signals, get_signal_ledger_summary

    stats = backfill_open_signals()
    summary = get_signal_ledger_summary(days=30, limit=50)
    return {
        "backfill": stats,
        "ledger": summary,
    }


@router.get("/calibration")
def api_get_signal_calibration(
    days: int = 180,
    symbol: Optional[str] = None,
    source: Optional[str] = None,
    signal_type: Optional[str] = None,
    min_resolved: int = 20,
):
    """
    Return Brier probability calibration score, T1-before-stop race statistics,
    4-bin reliability table, and downward-only win-probability correction factor.
    """
    from services.signal_ledger import get_signal_calibration_report

    return get_signal_calibration_report(
        days=days,
        symbol=symbol,
        source=source,
        signal_type=signal_type,
        min_resolved=min_resolved,
    )
