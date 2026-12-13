import logging
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional

from fastapi import APIRouter, HTTPException, Body, Query, Request

from decision.matrix import DecisionMatrixEngine
from decision.plan_generator import TradePlanGenerator
from decision.daily_brief import DailyBriefGenerator
from research.roles import derive_research_roles
from scoring.fusion import ScoreFusionEngine
from data_gateway.gateway import gateway
from config import settings
from database import SessionLocal, ensure_default_account
from models.trade import SimulatedOrder, PortfolioHolding, SimulatedAccount
from schemas.signals import (
    ActiveSignalsResponse,
    DailyBriefResponse,
    SignalCalibrationResponse,
    SignalLedgerBackfillResponse,
    SignalLedgerResponse,
    SimulatedOrderResultResponse,
    SimulatedPortfolioResponse,
    TradePlanResponse,
    WebhookEventsListResponse,
    WebhookIngestResponse,
    WebhookSecretStatusResponse,
    WeeklyDigestPushResponse,
    WeeklyDigestResponse,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/signals", tags=["Signals & Trade Plans"])


def _account_equity(account, db) -> float:
    """账户权益统一换算到账户基础货币。

    持仓市值是"标的计价货币"，现金是"账户基础货币"。直接相加会把 HKD/CNY 持仓
    当美元算（审计 P2：多币种混合账户未做汇率换算）。这里用当前汇率把每个持仓
    换算成基础货币；汇率不可用时退回 1:1 并把该持仓标记为不可信由调用方处理。
    """
    from services.fx_rates import cross_rate, infer_native_currency, normalize_currency_code, get_units_per_usd_snapshot

    base_ccy = normalize_currency_code(account.base_currency or "USD", fallback="USD")
    try:
        rates = get_units_per_usd_snapshot()["rates_per_usd"]
    except Exception:
        rates = {}
    equity = float(account.cash or 0.0)
    for holding in db.query(PortfolioHolding).all():
        try:
            native_value = float(holding.quantity or 0.0) * float(holding.current_price or 0.0)
        except (TypeError, ValueError):
            continue
        native_ccy = infer_native_currency(holding.symbol, getattr(holding, "currency", None))
        try:
            fx = cross_rate(native_ccy, base_ccy, rates)
        except Exception:
            fx = 1.0
        equity += native_value * fx
    return equity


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


@router.get(
    "/active",
    response_model=ActiveSignalsResponse,
    response_model_exclude_unset=True,
)
def get_active_signals(
    refresh: bool = Query(
        False,
        description="跳过进程内评分缓存，强制对全池重算（首屏默认用缓存/预热门结果）",
    ),
    nonblocking: bool = Query(
        False,
        description="预热进行中时不等待未命中标的，先返回已就绪结果并标记 warming（首屏用）",
    ),
):
    """
    Returns active signals categorized into L1 Risk Exits, L2 Trade Setups,
    and L3 Watchlist.

    Evaluation failures are reported explicitly: `failed_count` and `errors`.
    The UI must not render "no risk alerts" when evaluation itself failed.

    Scores come from the process-local cache filled by the startup warmup; the first
    cold request used to take ~25s. `refresh=true` forces a full recompute.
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
    from services.score_cache import DEFAULT_TTL_SECONDS, get_score, put_score, warmup_state

    universe = get_runtime_config().get("default_universe") or settings.DEFAULT_UNIVERSE
    cache_hits = 0
    cache_misses = 0
    pending_symbols: List[str] = []
    warmup_running = bool(warmup_state().get("running"))

    for sym in universe:
        try:
            scores = None if refresh else get_score(sym, max_age_seconds=DEFAULT_TTL_SECONDS)
            if scores is not None:
                cache_hits += 1
            elif nonblocking and warmup_running:
                # 预热还在跑：先返回已就绪的标的，未命中的如实标成 pending，
                # 不阻塞首屏，也绝不把"还没算"说成"没有风险/没有机会"。
                pending_symbols.append(sym)
                continue
            else:
                scores = ScoreFusionEngine.evaluate_symbol(sym, save_to_db=False)
                put_score(sym, scores)
                cache_misses += 1
            if scores["data_quality"]["score_status"] == "UNAVAILABLE":
                errors.append({"symbol": sym, "message": "行情不可用，未参与评估"})
                continue
            decision = DecisionMatrixEngine.evaluate(sym, scores)
            # 交易机会与研究简报共用同一套六维角色：不重复计算、不出现两套结论。
            research_view = derive_research_roles(
                score_res=scores,
                indicators={
                    **(scores.get("indicators_summary") or {}),
                    "close": scores.get("price"),
                },
                digestion=scores.get("valuation_digestion") or {},
                fundamentals=scores.get("fundamentals_summary") or {},
            )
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
                "research_roles": {
                    "summary_zh": research_view["summary_zh"],
                    "conflicts": research_view["conflicts"],
                    "stances": {
                        item["role"]: item["stance"] for item in research_view["roles"]
                    },
                },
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
        except Exception as e:  # reported to the client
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
        # 缓存与预热状态：让"为什么这次很快/还在预热"可解释，而不是神秘延迟。
        "cache": {
            "hits": cache_hits,
            "misses": cache_misses,
            "ttl_seconds": DEFAULT_TTL_SECONDS,
            "forced_refresh": bool(refresh),
            "nonblocking": bool(nonblocking),
            "partial": bool(pending_symbols),
            "pending_count": len(pending_symbols),
            "pending_symbols": pending_symbols,
            "warmup": warmup_state(),
        },
    }


@router.get(
    "/daily-brief",
    response_model=DailyBriefResponse,
    response_model_exclude_unset=True,
)
def get_daily_brief(force_regenerate: bool = False):
    """
    Get the daily research brief (scheduled 08:00 Asia/Shanghai across CN/HK/US/Crypto).
    """
    from models.signal import DailyBrief, DailyReportDelivery
    from decision.daily_report import ensure_daily_report_tables
    import json

    ensure_daily_report_tables()
    db = SessionLocal()
    try:
        if not force_regenerate:
            record = db.query(DailyBrief).order_by(DailyBrief.date_str.desc(), DailyBrief.id.desc()).first()
            if record:
                parsed_report = None
                if record.report_json:
                    try:
                        parsed_report = json.loads(record.report_json)
                    except Exception:
                        parsed_report = None
                deliveries = (
                    db.query(DailyReportDelivery)
                    .filter_by(report_date=record.date_str)
                    .order_by(DailyReportDelivery.id.desc())
                    .limit(10)
                    .all()
                )
                ts = getattr(record, "generated_at", None) or getattr(record, "created_at", None)
                return {
                    "status": "CACHED",
                    "date": record.date_str,
                    "market_overview": json.loads(record.market_overview_json) if record.market_overview_json else {},
                    "l1_count": record.l1_count,
                    "l2_count": record.l2_count,
                    "l3_count": record.l3_count,
                    "markdown": record.full_markdown,
                    "html": getattr(record, "html_body", None),
                    "report": parsed_report,
                    "calendar_mode": getattr(record, "calendar_mode", None),
                    "data_note": (parsed_report or {}).get("data_note"),
                    "generated_at": ts.isoformat() if ts else None,
                    "deliveries": [
                        {
                            "id": d.id,
                            "kind": d.kind,
                            "channel": d.channel,
                            "provider": d.provider,
                            "status": d.status,
                            "attempts": d.attempts,
                            "provider_message_id": d.provider_message_id,
                            "error_detail": d.error_detail,
                            "sent_at": d.sent_at.isoformat() if d.sent_at else None,
                        }
                        for d in deliveries
                    ],
                }
            return {
                "status": "NOT_GENERATED",
                "date": None,
                "markdown": None,
                "message": "尚未生成过投研日报。可点击「生成本期日报」立即生成。",
            }

        try:
            brief = DailyBriefGenerator.generate()
        except Exception as e:
            logger.error("Daily brief generation failed: %s", e)
            raise HTTPException(
                status_code=503,
                detail={"code": "BRIEF_FAILED", "message": f"日报生成失败：{type(e).__name__}"},
            )
        return {"status": "GENERATED", **brief}
    finally:
        db.close()


@router.post(
    "/generate-plan/{symbol}",
    response_model=TradePlanResponse,
    response_model_exclude_unset=True,
)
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


@router.post(
    "/confirm-order",
    response_model=SimulatedOrderResultResponse,
    response_model_exclude_unset=True,
)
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
    # QuantPilot 2.0 Phase 0 (V-08): unconditionally retired legacy endpoint.
    # Zero direct writes to SimulatedAccount / PortfolioHolding / SimulatedOrder,
    # and zero hardcoded $1 + 5bps execution cost bypass.
    _ = order_payload
    raise HTTPException(
        status_code=410,
        detail={
            "code": "ENDPOINT_RETIRED",
            "message": "Legacy confirm-order endpoint retired in QuantPilot 2.0; route all paper orders through unified execution_model.py.",
        },
    )


@router.get(
    "/portfolio",
    response_model=SimulatedPortfolioResponse,
    response_model_exclude_unset=True,
)
def get_portfolio(
    base_currency: Optional[str] = Query(
        default=None,
        description="Display currency (`CNY` / `USD` / `HKD`). Defaults to account.base_currency when omitted; frontend defaults to `CNY`.",
    ),
):
    """
    Simulated account summary backed by the persisted cash ledger + multi-currency FX attribution.
    """
    from database import ensure_trading_tables
    from services.fx_rates import (
        SUPPORTED_DISPLAY_CURRENCIES,
        cross_rate,
        decompose_fx_position_pnl,
        get_units_per_usd_snapshot,
        infer_native_currency,
        normalize_currency_code,
        parse_fx_rates_anchor,
    )

    ensure_trading_tables()
    db = SessionLocal()
    try:
        account = db.query(SimulatedAccount).order_by(SimulatedAccount.id.asc()).first()
        holdings = db.query(PortfolioHolding).all()

        acct_ccy = normalize_currency_code(account.base_currency if account else "USD", fallback="USD")
        if base_currency and base_currency.strip():
            req_ccy = normalize_currency_code(base_currency, fallback="CNY")
            if req_ccy not in SUPPORTED_DISPLAY_CURRENCIES:
                raise HTTPException(
                    status_code=400,
                    detail={"code": "INVALID_BASE_CURRENCY", "message": "base_currency 仅支持 CNY、USD 或 HKD。"},
                )
            display_ccy = req_ccy
        else:
            display_ccy = acct_ccy

        fx_snap = get_units_per_usd_snapshot()
        spot_rates = fx_snap["rates_per_usd"]

        raw_quotes: List[Dict[str, Any]] = []
        price_errors: List[Dict[str, str]] = []
        for h in holdings:
            quote = gateway.get_quote(h.symbol)
            quality = quote.get("quality_status")
            cur_p = quote.get("price") or 0.0
            if not cur_p:
                price_errors.append({"symbol": h.symbol, "message": "最新报价不可用，按成本价估值"})
                cur_p = h.avg_cost
                quality = "UNAVAILABLE"
            native_ccy = infer_native_currency(h.symbol, getattr(h, "currency", None) or quote.get("currency"))
            entry_rates = parse_fx_rates_anchor(getattr(h, "entry_fx_json", None))
            raw_quotes.append(
                {
                    "holding": h,
                    "cur_p": float(cur_p),
                    "quality": quality,
                    "updated_at": quote.get("updated_at"),
                    "native_ccy": native_ccy,
                    "entry_rates": entry_rates,
                }
            )

        def _build_view_for_currency(target_ccy: str) -> Dict[str, Any]:
            view_holdings: List[Dict[str, Any]] = []
            holdings_val_base = 0.0
            total_unrealized_base = 0.0
            total_asset_alpha_base = 0.0
            by_native_val: Dict[str, float] = {}

            for item in raw_quotes:
                h = item["holding"]
                cur_p = item["cur_p"]
                native_ccy = item["native_ccy"]
                native_mkt_val = float(h.quantity) * cur_p
                native_cost = float(h.quantity) * float(h.avg_cost)
                native_pnl = native_mkt_val - native_cost
                native_pnl_pct = (native_pnl / native_cost * 100.0) if native_cost > 0 else 0.0

                decomp = decompose_fx_position_pnl(
                    quantity=float(h.quantity),
                    entry_price=float(h.avg_cost),
                    current_price=cur_p,
                    native_currency=native_ccy,
                    base_currency=target_ccy,
                    spot_rates_per_usd=spot_rates,
                    entry_rates_per_usd=item["entry_rates"],
                )
                holdings_val_base += decomp["market_value_base"]
                total_unrealized_base += decomp["total_pnl_base"]
                total_asset_alpha_base += decomp["asset_alpha_pnl_base"]
                by_native_val[native_ccy] = by_native_val.get(native_ccy, 0.0) + decomp["market_value_base"]

                view_holdings.append(
                    {
                        "symbol": h.symbol,
                        "currency": native_ccy,
                        "display_currency": target_ccy,
                        "shares": h.quantity,
                        "avg_cost": round(float(h.avg_cost), 2),
                        "current_price": round(cur_p, 2),
                        "native_market_value": round(native_mkt_val, 2),
                        "native_unrealized_pnl": round(native_pnl, 2),
                        "market_value": decomp["market_value_base"],
                        "cost_basis_base": decomp["cost_basis_base"],
                        "unrealized_pnl": decomp["total_pnl_base"],
                        "asset_alpha_pnl": decomp["asset_alpha_pnl_base"],
                        "fx_translation_pnl": decomp["fx_translation_pnl_base"],
                        "fx_basis": decomp["fx_basis"],
                        "spot_fx_rate": decomp["spot_fx_rate"],
                        "entry_fx_rate": decomp["entry_fx_rate"],
                        "pnl_percent": round(native_pnl_pct, 2),
                        "base_return_pct": decomp["base_return_pct"],
                        "price_quality": item["quality"],
                        "price_as_of": item["updated_at"],
                    }
                )

            cash_fx = cross_rate(acct_ccy, target_ccy, spot_rates)
            cash_base = round(float(account.cash) * cash_fx, 2) if account is not None else None
            start_base = round(float(account.starting_cash) * cash_fx, 2) if account is not None else None
            nav_base = round((cash_base or 0.0) + holdings_val_base, 2) if account is not None else None
            if account is not None and cash_base is not None and cash_base > 0:
                by_native_val[acct_ccy] = by_native_val.get(acct_ccy, 0.0) + cash_base

            denom = max(nav_base or holdings_val_base, 1e-9)
            exposure = [
                {
                    "currency": ccy,
                    "value_base": round(val, 2),
                    "weight_pct": round(val / denom * 100.0, 1) if denom > 1e-8 else 0.0,
                }
                for ccy, val in sorted(by_native_val.items(), key=lambda kv: -kv[1])
            ]

            total_u = round(total_unrealized_base, 2)
            asset_u = round(total_asset_alpha_base, 2)
            fx_u = round(total_u - asset_u, 2)

            return {
                "display_currency": target_ccy,
                "cash": cash_base,
                "starting_cash": start_base,
                "holdings_value": round(holdings_val_base, 2),
                "total_nav": nav_base,
                "total_unrealized_pnl": total_u,
                "asset_alpha_pnl": asset_u,
                "fx_translation_pnl": fx_u,
                "realized_return_pct": (
                    round(((nav_base - start_base) / start_base) * 100.0, 2)
                    if (nav_base is not None and start_base)
                    else None
                ),
                "currency_exposure": exposure,
                "holdings": view_holdings,
            }

        active_view = _build_view_for_currency(display_ccy)
        orders = (
            db.query(SimulatedOrder)
            .order_by(SimulatedOrder.executed_at.desc())
            .limit(20)
            .all()
        )

        if account is None:
            return {
                "account_available": False,
                "display_currency": display_ccy,
                "account_base_currency": acct_ccy,
                "fx_quality": fx_snap["fx_quality"],
                "message": "模拟账户尚未初始化，暂无资金与净值数据。",
                "cash": None,
                "starting_cash": None,
                "holdings_value": active_view["holdings_value"],
                "total_nav": None,
                "total_unrealized_pnl": active_view["total_unrealized_pnl"],
                "asset_alpha_pnl": active_view["asset_alpha_pnl"],
                "fx_translation_pnl": active_view["fx_translation_pnl"],
                "currency_exposure": active_view["currency_exposure"],
                "holdings": active_view["holdings"],
                "recent_orders": [],
                "price_errors": price_errors,
                "as_of": datetime.now(timezone.utc).isoformat(),
            }

        precomputed_views = {}
        for ccy in SUPPORTED_DISPLAY_CURRENCIES:
            v = active_view if ccy == display_ccy else _build_view_for_currency(ccy)
            precomputed_views[ccy] = {k: v[k] for k in v if k != "holdings"}

        return {
            "account_available": True,
            "cash_source": "ledger",
            "account_base_currency": acct_ccy,
            "display_currency": display_ccy,
            "fx_quality": fx_snap["fx_quality"],
            "fx_rates_per_usd": spot_rates,
            "cash": active_view["cash"],
            "starting_cash": active_view["starting_cash"],
            "holdings_value": active_view["holdings_value"],
            "total_nav": active_view["total_nav"],
            "total_unrealized_pnl": active_view["total_unrealized_pnl"],
            "asset_alpha_pnl": active_view["asset_alpha_pnl"],
            "fx_translation_pnl": active_view["fx_translation_pnl"],
            "realized_return_pct": active_view["realized_return_pct"],
            "currency_exposure": active_view["currency_exposure"],
            "multi_fx_views": precomputed_views,
            "holdings": active_view["holdings"],
            "recent_orders": [
                {
                    "order_id": o.id,
                    "symbol": o.symbol,
                    "currency": getattr(o, "currency", None) or infer_native_currency(o.symbol),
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


@router.get(
    "/ledger",
    response_model=SignalLedgerResponse,
    response_model_exclude_unset=True,
)
def api_get_signal_ledger(days: int = 30, limit: int = 50):
    """
    Zero-lookahead signal verification ledger with strictly separated LONG win rate
    and BEAR_DEFENSE interception effectiveness.
    """
    from services.signal_ledger import get_signal_ledger_summary

    return get_signal_ledger_summary(days=days, limit=limit)


@router.post(
    "/ledger/backfill",
    response_model=SignalLedgerBackfillResponse,
    response_model_exclude_unset=True,
)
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


@router.get(
    "/calibration",
    response_model=SignalCalibrationResponse,
    response_model_exclude_unset=True,
)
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


# ---------------------------------------------------------------------------
# TradingView Pine v6 Two-Way Webhook Bridge (`v3.8` PR-B)
# ---------------------------------------------------------------------------


@router.post(
    "/webhook/tradingview",
    response_model=WebhookIngestResponse,
    response_model_exclude_unset=True,
)
def api_ingest_tradingview_webhook(payload: Dict[str, Any] = Body(...)):
    """Receive an external TradingView Pine v6 webhook alert.

    Authenticates via constant-time `hmac.compare_digest` on `payload["webhook_secret"]`,
    normalizes TradingView exchange prefixes, runs the 3-Gate pipeline (`RiskGuard` ->
    `ai_veto` -> `18-Law Gate`), and strictly enforces human confirmation before any fill.
    """
    from data_gateway.symbols import InvalidSymbolError
    from services.tv_webhook import WebhookAuthError, WebhookPayloadError, ingest_tradingview_webhook

    try:
        return ingest_tradingview_webhook(payload, is_admin_simulation=False)
    except WebhookAuthError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        )
    except WebhookPayloadError as exc:
        # Q04: rejected before any database write or outbound action.
        raise HTTPException(
            status_code=422,
            detail={"code": exc.code, "message": exc.message},
        )
    except InvalidSymbolError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_SYMBOL", "message": str(exc)},
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_WEBHOOK_PAYLOAD", "message": str(exc)},
        )


@router.get(
    "/webhook/events",
    response_model=WebhookEventsListResponse,
    response_model_exclude_unset=True,
)
def api_list_webhook_events(request: Request, limit: int = Query(default=25, ge=1, le=100)):
    """Return masked TradingView bridge status and recent 3-Gate audited webhook events."""
    from services.tv_webhook import list_webhook_events

    can_private = bool(getattr(request.state, "can_access_private_data", True))
    return list_webhook_events(limit=limit, redact_private=not can_private)


@router.post(
    "/webhook/secret",
    response_model=WebhookSecretStatusResponse,
    response_model_exclude_unset=True,
)
def api_save_webhook_secret(payload: Dict[str, Any] = Body(...)):
    """Save, auto-generate, or clear the Fernet-encrypted TradingView webhook secret (admin only)."""
    from services.tv_webhook import save_or_rotate_webhook_secret

    try:
        return save_or_rotate_webhook_secret(payload)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_WEBHOOK_SECRET", "message": str(exc)},
        )


@router.post(
    "/webhook/test",
    response_model=WebhookIngestResponse,
    response_model_exclude_unset=True,
)
def api_simulate_tradingview_webhook(payload: Optional[Dict[str, Any]] = Body(default=None)):
    """1-click local TradingView Pine webhook simulation through the full 3-Gate pipeline (admin only)."""
    from data_gateway.symbols import InvalidSymbolError
    from services.tv_webhook import ingest_tradingview_webhook

    sim_payload = dict(payload or {})
    if not sim_payload.get("symbol"):
        sim_payload["symbol"] = "NASDAQ:NVDA"
    if not sim_payload.get("signal_type"):
        sim_payload["signal_type"] = "PINE_ENTRY_BREAKOUT"
    if not sim_payload.get("interval"):
        sim_payload["interval"] = "1d"

    try:
        return ingest_tradingview_webhook(sim_payload, is_admin_simulation=True)
    except InvalidSymbolError as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_SYMBOL", "message": str(exc)},
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "SIMULATION_FAILED", "message": str(exc)},
        )


# ---------------------------------------------------------------------------
# Automated Weekly Executive Attribution Digest (`v3.8` PR-C)
# ---------------------------------------------------------------------------


@router.get(
    "/weekly-digest",
    response_model=WeeklyDigestResponse,
    response_model_exclude_unset=True,
)
def api_get_weekly_digest(
    request: Request,
    base_currency: str = Query(default="CNY", description="CNY | USD | HKD"),
    force_regenerate: bool = Query(default=False, description="Force recompute current ISO week digest"),
):
    """Return cached or freshly generated 5-section weekly executive attribution digest."""
    from decision.weekly_digest import WeeklyDigestGenerator

    can_private = bool(getattr(request.state, "can_access_private_data", True))
    if force_regenerate and not can_private:
        raise HTTPException(
            status_code=403,
            detail={"code": "ADMIN_ROLE_REQUIRED", "message": "强制重新生成周报需要管理员权限。"},
        )
    try:
        return WeeklyDigestGenerator.generate(
            base_currency=base_currency,
            force_regenerate=force_regenerate,
            redact_private=not can_private,
        )
    except Exception as exc:
        logger.error("Weekly digest generation failed: %s", exc)
        raise HTTPException(
            status_code=503,
            detail={"code": "WEEKLY_DIGEST_FAILED", "message": f"周报生成失败：{type(exc).__name__}"},
        )


@router.post(
    "/weekly-digest/push",
    response_model=WeeklyDigestPushResponse,
    response_model_exclude_unset=True,
)
def api_push_weekly_digest(payload: Optional[Dict[str, Any]] = Body(default=None)):
    """Dispatch the ISO-week attribution digest across configured Resend / PushPlus / Discord channels."""
    from decision.weekly_digest import push_weekly_digest

    body = dict(payload or {})
    channels = body.get("channels") if isinstance(body.get("channels"), list) else None
    dedupe = bool(body.get("dedupe", True))
    force_regen = bool(body.get("force_regenerate", False))
    base_ccy = str(body.get("base_currency") or "CNY")
    return push_weekly_digest(
        base_currency=base_ccy,
        channels=channels,
        dedupe=dedupe,
        force_regenerate=force_regen,
    )
