"""Automated Weekly Executive Attribution Digest & Multi-Channel Push Service (`v3.8` PR-C).

Deterministically synthesizes five institutional post-week review pillars with zero LLM
dependency and strict financial honesty:
1. Multi-Currency Portfolio NAV & Zero-Residual Alpha/FX Attribution (`CNY ¥` default + `USD / HKD`).
2. Trailing 7D FIFO Closed-Trade Win Rate, Profit Factor & Signed Slippage Audit (`journal.py`).
3. Trailing 7D Signal Ledger (`LONG` vs `BEAR_DEFENSE` strictly separated), Brier Calibration &
   TradingView Pine Webhook 3-Gate Audit Summary.
4. Zero-Capital Shadow Trading Survivors vs Mortality Engineering Obituaries (`shadow_engine.py`).
5. Next-Week Forward Risk Radar (Tier-1 US Macro Calendar + 7D Watchlist Earnings Blackouts +
   VIX Term Structure & 4D Pure-Equity Market Thermometer).
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from config import settings
from data_gateway.gateway import gateway
from database import Base, SessionLocal, _schema_lock, engine, ensure_default_account, ensure_trading_tables
from models.market import FundamentalSnapshotRecord
from models.signal import WeeklyDigest
from models.trade import PortfolioHolding, SimulatedAccount
from runtime_config import get_runtime_config
from sentinel.dispatcher import dispatcher
from services.fx_rates import (
    SUPPORTED_DISPLAY_CURRENCIES,
    cross_rate,
    decompose_fx_position_pnl,
    get_units_per_usd_snapshot,
    infer_native_currency,
    normalize_currency_code,
    parse_fx_rates_anchor,
)

logger = logging.getLogger(__name__)

_weekly_tables_ready_engine_id: Optional[int] = None
_WEEKLY_SHADOW_SCOPE_VERSION = "dual_scope_v1"


def ensure_weekly_digest_tables(target_engine=None) -> None:
    """Idempotently ensure `weekly_digests` table exists."""
    global _weekly_tables_ready_engine_id
    eng = target_engine or engine
    if target_engine is None and _weekly_tables_ready_engine_id == id(eng):
        return
    with _schema_lock:
        if target_engine is None and _weekly_tables_ready_engine_id == id(eng):
            return
        Base.metadata.create_all(bind=eng, tables=[WeeklyDigest.__table__])
        if target_engine is None:
            _weekly_tables_ready_engine_id = id(eng)


def compute_iso_period(ref_dt: Optional[datetime] = None) -> Tuple[str, str, str]:
    """Return `(period_key, week_start_iso, week_end_iso)` for the ISO week of `ref_dt`."""
    dt = ref_dt or datetime.now(timezone.utc)
    d: date = dt.date() if isinstance(dt, datetime) else dt
    iso_year, iso_week, iso_weekday = d.isocalendar()
    monday = d - timedelta(days=iso_weekday - 1)
    sunday = monday + timedelta(days=6)
    return f"{iso_year}-W{iso_week:02d}", monday.isoformat(), sunday.isoformat()


def _ccy_sym(ccy: str) -> str:
    c = (ccy or "CNY").upper()
    if c == "CNY":
        return "¥"
    if c == "HKD":
        return "HK$"
    return "$"


def _fmt_money_md(val: Optional[float], ccy: str = "CNY", plus: bool = False) -> str:
    if val is None:
        return "—"
    sign = "+" if (plus and val > 0) else ("-" if val < 0 else "")
    return f"{sign}{_ccy_sym(ccy)}{abs(float(val)):,.2f}"


def _collect_portfolio_multi_fx() -> Dict[str, Any]:
    """Compute zero-residual Asset Alpha + FX P&L across CNY, USD, and HKD.

    S3-C1: the deployment virtual ledger (10 deployments / 49 position rows / 129 fills)
    is the primary portfolio book. Legacy SimulatedAccount/PortfolioHolding is only a
    historical read-only fallback when no deployment exists.
    """
    from services.deployment_ledger import (
        DEPLOYMENT_LEDGER_SOURCE,
        LEGACY_SIMULATED_ACCOUNT_SOURCE,
        get_fleet_ledger,
        legacy_simulated_account_notice,
    )

    fleet = get_fleet_ledger()
    if fleet.get("available"):
        rates = dict(fleet.get("rates_per_usd") or {})
        views: Dict[str, Dict[str, Any]] = {}
        for target in SUPPORTED_DISPLAY_CURRENCIES:
            fv = dict((fleet.get("views") or {}).get(target) or {})
            top_positions: List[Dict[str, Any]] = []
            for pos in fleet.get("positions") or []:
                rate = cross_rate(pos["currency"], target, rates)
                total_pnl = float(pos.get("unrealized_pnl") or 0.0) * rate
                top_positions.append(
                    {
                        "symbol": pos["symbol"],
                        "native_currency": pos.get("currency"),
                        "market_value": round(float(pos.get("market_value") or 0.0) * rate, 2),
                        "total_pnl": round(total_pnl, 2),
                        "asset_alpha_pnl": round(total_pnl, 2),
                        "fx_translation_pnl": 0.0,
                    }
                )
            top_positions.sort(key=lambda r: abs(float(r["total_pnl"])), reverse=True)
            views[target] = {
                "currency": target,
                "total_nav": fv.get("equity", 0.0),
                "cash": fv.get("cash", 0.0),
                "holdings_value": fv.get("holdings_value", 0.0),
                "starting_cash": fv.get("initial_capital", 0.0),
                "return_pct": fv.get("return_pct"),
                "unrealized_total_pnl": fv.get("unrealized_pnl", 0.0),
                "asset_alpha_pnl": fv.get("unrealized_pnl", 0.0),
                "realized_pnl": fv.get("realized_pnl", 0.0),
                "fees": fv.get("fees", 0.0),
                "fx_translation_pnl": 0.0,
                "holdings_count": int(fleet.get("positions_count") or 0),
                "top_positions": top_positions[:5],
                "account_available": True,
                "ledger_source": DEPLOYMENT_LEDGER_SOURCE,
            }
        return {
            "fx_quality": fleet.get("fx_quality"),
            "rates_per_usd": rates,
            "views": views,
            "ledger_source": DEPLOYMENT_LEDGER_SOURCE,
            "fleet": {
                "deployments_count": int(fleet.get("deployments_count") or 0),
                "position_rows_count": int(fleet.get("position_rows_count") or 0),
                "non_zero_positions_count": int(fleet.get("non_zero_positions_count") or 0),
                "distinct_symbols_count": int(fleet.get("distinct_symbols_count") or 0),
                "filled_orders_count": int((fleet.get("orders") or {}).get("filled_total") or 0),
                "realized_pnl": (fleet.get("orders") or {}).get("realized_pnl"),
                "fees": (fleet.get("orders") or {}).get("fees"),
                "base_currency": "CNY",
                "realized_pnl_native": ((fleet.get("orders") or {}).get("native") or {}).get("realized_pnl"),
                "fees_native": ((fleet.get("orders") or {}).get("native") or {}).get("fees"),
            },
            "legacy_simulated_account": legacy_simulated_account_notice(),
        }

    ensure_trading_tables()
    ensure_default_account()

    fx_snap = get_units_per_usd_snapshot()
    spot_rates = fx_snap["rates_per_usd"]

    db = SessionLocal()
    try:
        account = db.query(SimulatedAccount).order_by(SimulatedAccount.id.asc()).first()
        holdings = db.query(PortfolioHolding).all()
        acct_ccy = normalize_currency_code(account.base_currency if account else "USD", fallback="USD")
        # 账户不可用时不再用 10 万美元顶替：资金记 0、收益率记 None，并显式标注。
        account_available = account is not None
        cash_raw = float(account.cash) if account_available else 0.0
        start_raw = float(account.starting_cash) if account_available else 0.0

        holding_rows: List[Dict[str, Any]] = []
        for h in holdings:
            cur_p = 0.0
            try:
                q = gateway.get_quote(h.symbol) or {}
                cur_p = float(q.get("price") or 0.0)
            except Exception:
                cur_p = 0.0
            if cur_p <= 0:
                cur_p = float(h.current_price or h.avg_cost or 0.0)
            native_ccy = infer_native_currency(h.symbol, getattr(h, "currency", None))
            entry_rates = parse_fx_rates_anchor(getattr(h, "entry_fx_json", None))
            holding_rows.append(
                {
                    "symbol": h.symbol,
                    "quantity": float(h.quantity),
                    "avg_cost": float(h.avg_cost),
                    "current_price": cur_p,
                    "native_ccy": native_ccy,
                    "entry_rates": entry_rates,
                }
            )
    finally:
        db.close()

    views: Dict[str, Dict[str, Any]] = {}
    for target_ccy in SUPPORTED_DISPLAY_CURRENCIES:
        holdings_val = 0.0
        total_unreal = 0.0
        alpha_unreal = 0.0
        top_contributors: List[Dict[str, Any]] = []

        for item in holding_rows:
            decomp = decompose_fx_position_pnl(
                quantity=item["quantity"],
                entry_price=item["avg_cost"],
                current_price=item["current_price"],
                native_currency=item["native_ccy"],
                base_currency=target_ccy,
                spot_rates_per_usd=spot_rates,
                entry_rates_per_usd=item["entry_rates"],
            )
            holdings_val += decomp["market_value_base"]
            total_unreal += decomp["total_pnl_base"]
            alpha_unreal += decomp["asset_alpha_pnl_base"]
            top_contributors.append(
                {
                    "symbol": item["symbol"],
                    "native_currency": item["native_ccy"],
                    "market_value": decomp["market_value_base"],
                    "total_pnl": decomp["total_pnl_base"],
                    "asset_alpha_pnl": decomp["asset_alpha_pnl_base"],
                    "fx_translation_pnl": decomp["fx_translation_pnl_base"],
                }
            )

        cash_fx = cross_rate(acct_ccy, target_ccy, spot_rates)
        cash_base = round(cash_raw * cash_fx, 2)
        start_base = round(start_raw * cash_fx, 2)
        nav_base = round(cash_base + holdings_val, 2)
        tot_u = round(total_unreal, 2)
        alp_u = round(alpha_unreal, 2)
        fx_u = round(tot_u - alp_u, 2)  # Exact zero-residual decomposition
        ret_pct = round(((nav_base - start_base) / start_base) * 100.0, 2) if start_base > 0 else None

        top_contributors.sort(key=lambda r: abs(float(r["total_pnl"])), reverse=True)
        views[target_ccy] = {
            "currency": target_ccy,
            "total_nav": nav_base,
            "cash": cash_base,
            "holdings_value": round(holdings_val, 2),
            "starting_cash": start_base,
            "return_pct": ret_pct,
            "unrealized_total_pnl": tot_u,
            "asset_alpha_pnl": alp_u,
            "fx_translation_pnl": fx_u,
            "holdings_count": len(holding_rows),
            "top_positions": top_contributors[:5],
            "account_available": account_available,
        }

    return {
        "fx_quality": fx_snap["fx_quality"],
        "rates_per_usd": spot_rates,
        "views": views,
        "ledger_source": LEGACY_SIMULATED_ACCOUNT_SOURCE,
        "fleet": None,
        "legacy_simulated_account": legacy_simulated_account_notice(),
    }


def _collect_journal_7d_from_fleet(ref_dt: datetime, fleet: Dict[str, Any]) -> Dict[str, Any]:
    """S3-C1: journal statistics from the deployment virtual fills ledger (engine_virtual_orders)."""
    from models.engine_models import EngineDeployment, EngineVirtualOrder
    from services.deployment_ledger import DEPLOYMENT_LEDGER_SOURCE, deployment_currency

    rates = dict(fleet.get("rates_per_usd") or {})
    cutoff = (ref_dt - timedelta(days=7)).strftime("%Y-%m-%d")
    db = SessionLocal()
    try:
        deps = {int(d.id): d for d in db.query(EngineDeployment).all()}
        filled = (
            db.query(EngineVirtualOrder)
            .filter(EngineVirtualOrder.status == "FILLED")
            .order_by(EngineVirtualOrder.id.asc())
            .all()
        )
        risk_rejected = (
            db.query(EngineVirtualOrder)
            .filter(EngineVirtualOrder.status == "REJECTED_RISK_GUARD")
            .count()
        )
        cash_rejected = (
            db.query(EngineVirtualOrder)
            .filter(EngineVirtualOrder.status == "REJECTED_CASH")
            .count()
        )
    finally:
        db.close()

    filled_buy = [o for o in filled if str(o.side or "").upper() == "BUY"]
    sells = [o for o in filled if str(o.side or "").upper() == "SELL"]
    sells_7d = [o for o in sells if str(o.filled_bar_date or o.signal_bar_date or "") >= cutoff]
    native_realized_total = sum(float(o.realized_pnl or 0.0) for o in sells)
    native_realized_7d = sum(float(o.realized_pnl or 0.0) for o in sells_7d)
    def _order_ccy(order) -> str:
        dep = deps.get(int(order.deployment_id))
        return deployment_currency(dep) if dep is not None else "USD"

    realized_total = sum(
        float(o.realized_pnl or 0.0) * cross_rate(_order_ccy(o), "CNY", rates) for o in sells
    )
    realized_7d = sum(
        float(o.realized_pnl or 0.0) * cross_rate(_order_ccy(o), "CNY", rates) for o in sells_7d
    )
    wins = [o for o in sells if float(o.realized_pnl or 0.0) > 0]
    losses = [o for o in sells if float(o.realized_pnl or 0.0) < 0]
    gross_win = sum(float(o.realized_pnl or 0.0) for o in wins)
    gross_loss = abs(sum(float(o.realized_pnl or 0.0) for o in losses))
    slippage_vals = [float(o.slippage_bps) for o in filled if o.slippage_bps is not None]

    fx_views: Dict[str, Dict[str, float]] = {}
    for target in SUPPORTED_DISPLAY_CURRENCIES:
        realized_7d_base = 0.0
        realized_total_base = 0.0
        for order in sells_7d:
            dep = deps.get(int(order.deployment_id))
            ccy = deployment_currency(dep) if dep is not None else "USD"
            realized_7d_base += float(order.realized_pnl or 0.0) * cross_rate(ccy, target, rates)
        for order in sells:
            dep = deps.get(int(order.deployment_id))
            ccy = deployment_currency(dep) if dep is not None else "USD"
            realized_total_base += float(order.realized_pnl or 0.0) * cross_rate(ccy, target, rates)
        fx_views[target] = {
            "realized_7d_pnl": round(realized_7d_base, 2),
            "cumulative_realized_pnl": round(realized_total_base, 2),
            "cumulative_alpha_pnl": round(realized_total_base, 2),
            "cumulative_fx_pnl": 0.0,
        }

    def _trade(order):
        if order is None:
            return None
        notional = float(order.notional or 0.0)
        realized = float(order.realized_pnl or 0.0)
        return {
            "symbol": order.symbol,
            "pnl_pct": round((realized / notional) * 100.0, 2) if notional > 1e-12 else None,
            "realized_pnl_native": round(realized, 2),
            "attribution": "VIRTUAL_LEDGER_REALIZED",
        }

    best = max(sells, key=lambda o: float(o.realized_pnl or 0.0)) if sells else None
    worst = min(sells, key=lambda o: float(o.realized_pnl or 0.0)) if sells else None
    return {
        "closed_roundtrips_total": len(sells),
        "closed_roundtrips_7d": len(sells_7d),
        "win_rate_pct": round((len(wins) / len(sells)) * 100.0, 2) if sells else None,
        "win_rate_sample_sufficient": len(sells) >= 10,
        "min_win_rate_samples": 10,
        "profit_factor": round(gross_win / gross_loss, 2) if gross_loss > 1e-12 else None,
        "avg_slippage_bps": round(sum(slippage_vals) / len(slippage_vals), 2) if slippage_vals else None,
        "veto_blocked_count": 0,
        "risk_rejected_count": int(risk_rejected),
        "cash_rejected_count": int(cash_rejected),
        "best_trade": _trade(best),
        "worst_trade": _trade(worst),
        "fx_views": fx_views,
        "filled_orders_total": len(filled),
        "filled_buy_total": len(filled_buy),
        "filled_sell_total": len(sells),
        "base_currency": "CNY",
        "realized_pnl_total": round(realized_total, 2),
        "realized_pnl_7d": round(realized_7d, 2),
        "realized_pnl_total_native": round(native_realized_total, 2),
        "realized_pnl_7d_native": round(native_realized_7d, 2),
        "ledger_source": DEPLOYMENT_LEDGER_SOURCE,
    }


def _collect_journal_7d(ref_dt: datetime) -> Dict[str, Any]:
    """Collect trailing 7D and cumulative FIFO closed-trade & slippage statistics.

    S3-C1: deployment virtual fills are the primary book; legacy ExecutionOrder journal is a
    historical read-only fallback when no deployment exists.
    """
    from services.deployment_ledger import LEGACY_SIMULATED_ACCOUNT_SOURCE, get_fleet_ledger

    fleet = get_fleet_ledger()
    if fleet.get("available"):
        return _collect_journal_7d_from_fleet(ref_dt, fleet)

    from trading.journal import get_trade_journal

    cutoff_iso = (ref_dt - timedelta(days=7)).isoformat()
    multi_realized: Dict[str, Dict[str, float]] = {}

    base_j = get_trade_journal(base_currency="CNY", limit=150)
    for ccy in SUPPORTED_DISPLAY_CURRENCIES:
        j_ccy = base_j if ccy == "CNY" else get_trade_journal(base_currency=ccy, limit=150)
        s_ccy = j_ccy.get("summary") or {}
        rt_7d = [
            r for r in (j_ccy.get("roundtrips") or [])
            if str(r.get("exit_at") or r.get("closed_at") or "") >= cutoff_iso[:10]
        ]
        realized_7d = round(sum(float(r.get("realized_pnl") or 0.0) for r in rt_7d), 2)
        multi_realized[ccy] = {
            "realized_7d_pnl": realized_7d,
            "cumulative_realized_pnl": float(s_ccy.get("total_realized_pnl") or 0.0),
            "cumulative_alpha_pnl": float(s_ccy.get("total_asset_alpha_pnl") or 0.0),
            "cumulative_fx_pnl": float(s_ccy.get("total_fx_translation_pnl") or 0.0),
        }

    s = base_j.get("summary") or {}
    rts = list(base_j.get("roundtrips") or [])
    rts_7d = [
        r for r in rts
        if str(r.get("exit_at") or r.get("closed_at") or "") >= cutoff_iso[:10]
    ]
    best_rt = max(rts, key=lambda r: float(r.get("realized_pnl") or 0.0)) if rts else None
    worst_rt = min(rts, key=lambda r: float(r.get("realized_pnl") or 0.0)) if rts else None

    return {
        "closed_roundtrips_total": int(s.get("closed_roundtrips") or 0),
        "closed_roundtrips_7d": len(rts_7d),
        "win_rate_pct": s.get("win_rate_pct"),
        "win_rate_sample_sufficient": bool(s.get("win_rate_sample_sufficient")),
        "min_win_rate_samples": int(s.get("min_win_rate_samples") or 10),
        "profit_factor": s.get("profit_factor"),
        "avg_slippage_bps": s.get("avg_slippage_bps"),
        "veto_blocked_count": int(s.get("veto_blocked_count") or 0),
        "risk_rejected_count": int(s.get("risk_rejected_count") or 0),
        "best_trade": (
            {
                "symbol": best_rt.get("symbol"),
                "pnl_pct": best_rt.get("pnl_pct"),
                "realized_pnl_cny": best_rt.get("realized_pnl"),
                "attribution": best_rt.get("attribution"),
            }
            if best_rt
            else None
        ),
        "worst_trade": (
            {
                "symbol": worst_rt.get("symbol"),
                "pnl_pct": worst_rt.get("pnl_pct"),
                "realized_pnl_cny": worst_rt.get("realized_pnl"),
                "attribution": worst_rt.get("attribution"),
            }
            if worst_rt
            else None
        ),
        "fx_views": multi_realized,
        "ledger_source": LEGACY_SIMULATED_ACCOUNT_SOURCE,
    }


def _collect_signal_and_calibration_7d() -> Dict[str, Any]:
    """Collect trailing 7D Signal Ledger + 180D Brier Calibration + Pine Webhook Audit counts."""
    from services.signal_ledger import get_signal_calibration_report, get_signal_ledger_summary
    from services.tv_webhook import list_webhook_events

    ledger_7d = get_signal_ledger_summary(days=7, limit=50)
    cal_180d = get_signal_calibration_report(days=180)
    tv_audit = list_webhook_events(limit=20)

    long_s = ledger_7d.get("long_stats") or {}
    def_s = ledger_7d.get("defense_stats") or {}
    t1_race = cal_180d.get("t1_race_stats") or {}

    return {
        "total_signals_7d": int(ledger_7d.get("total_records") or 0),
        "long_total_7d": int(long_s.get("total") or 0),
        "long_settled_7d": int(long_s.get("settled") or 0),
        "long_win_rate_pct": long_s.get("win_rate_pct"),
        "long_avg_t3_pct": long_s.get("avg_t3_pct"),
        "defense_total_7d": int(def_s.get("total") or 0),
        "defense_settled_7d": int(def_s.get("settled") or 0),
        "defense_effectiveness_pct": def_s.get("effectiveness_pct"),
        "brier_score": cal_180d.get("brier_score"),
        "calibration_active": bool(cal_180d.get("calibration_active")),
        "resolved_count": int(cal_180d.get("resolved_count") or 0),
        "downward_scale_factor": cal_180d.get("downward_scale_factor"),
        "t1_wins": int(t1_race.get("wins") or 0),
        "t1_losses": int(t1_race.get("losses") or 0),
        "tv_webhook_summary": tv_audit.get("summary") or {"total": 0, "go_count": 0, "go_smaller_count": 0, "no_go_count": 0},
    }


def _collect_shadow_mortality() -> Dict[str, Any]:
    """Collect both shadow-account surfaces without conflating their counting scopes.

    The autonomous autopilot fleet and the legacy single-symbol shadow sessions are
    separate ledgers.  Returning only the latter as ``running_count`` made the
    weekly report appear to contradict the daily fleet report.
    """
    from trading.shadow_engine import list_shadow_sessions

    # S3-D P1: the fleet NAV must come from the same deployment_ledger FX snapshot as §1.
    # The autopilot helper's fallback FX (USD_CNY=7.20/HKD=7.80) is never used for a
    # user-visible account NAV; without deployments the fleet block is explicitly legacy.
    from services.deployment_ledger import DEPLOYMENT_LEDGER_SOURCE, get_fleet_ledger

    ledger = get_fleet_ledger()
    if ledger.get("available"):
        cny_view = dict((ledger.get("views") or {}).get("CNY") or {})
        dep_rows = []
        try:
            from database import SessionLocal
            from models.engine_models import EngineDeployment

            db = SessionLocal()
            try:
                dep_rows = (
                    db.query(EngineDeployment)
                    .filter(EngineDeployment.is_archived.is_(False))
                    .all()
                )
            finally:
                db.close()
        except Exception:
            dep_rows = []
        paused_count = sum(
            1
            for d in dep_rows
            if str(d.status or "").upper() == "PAUSED"
            or str(d.guardian_state or "").upper() == "PAUSED_BY_GUARDIAN"
        )
        worst_dd = max((float(d.max_drawdown_pct or 0.0) for d in dep_rows), default=0.0)
        latest_watermark = max((str(d.last_watermark_date or "") for d in dep_rows), default="") or None
        fleet = {
            "status": "AVAILABLE",
            "fleet_count": int(ledger.get("deployments_count") or 0),
            "running_count": int(ledger.get("running_count") or 0),
            "paused_count": int(paused_count),
            "total_equity_cny": cny_view.get("equity"),
            "total_return_pct": cny_view.get("return_pct"),
            "total_virtual_trades": int((ledger.get("orders") or {}).get("filled_total") or 0),
            "worst_drawdown_pct": round(worst_dd, 2),
            "portfolio_max_drawdown_pct": round(worst_dd, 2),
            "latest_watermark_date": latest_watermark,
            "ledger_source": DEPLOYMENT_LEDGER_SOURCE,
            "fx_quality": ledger.get("fx_quality"),
            "fx_rates_per_usd": ledger.get("rates_per_usd"),
        }
    else:
        # Explicit legacy fallback: never show a NAV computed with the autopilot 7.20/7.80
        # fallback rates; keep counts/trades for continuity but hide the money figure.
        fleet = {
            "status": "LEGACY_FALLBACK_UNAVAILABLE",
            "fleet_count": None,
            "running_count": None,
            "paused_count": None,
            "total_equity_cny": None,
            "total_return_pct": None,
            "total_virtual_trades": None,
            "worst_drawdown_pct": None,
            "portfolio_max_drawdown_pct": None,
            "latest_watermark_date": None,
            "ledger_source": "LEGACY_AUTOPILOT_FALLBACK_NO_NAV",
        }

    res = list_shadow_sessions()
    sessions = list(res.get("sessions") or [])
    survivors = [
        {
            "id": s["id"],
            "name": s["name"],
            "symbol": s["symbol"],
            "strategy_id": s["strategy_id"],
            "return_pct": s["stats"]["total_return_pct"],
            "max_drawdown_pct": s["max_drawdown_pct"],
            "trade_count": s["stats"]["trade_count"],
            "graduation_ready": s["stats"]["graduation_ready"],
        }
        for s in sessions
        if s.get("status") in ("RUNNING", "GRADUATED")
    ]
    obituaries = [
        {
            "id": s["id"],
            "name": s["name"],
            "symbol": s["symbol"],
            "strategy_id": s["strategy_id"],
            "max_drawdown_pct": s["max_drawdown_pct"],
            "mortality_limit_pct": s["max_allowed_dd_pct"],
            "cause": (s.get("obituary") or {}).get("cause_of_death") or "触及最大回撤淘汰红线",
        }
        for s in sessions
        if s.get("status") == "KILLED_BY_MORTALITY"
    ]
    survivors.sort(key=lambda x: float(x.get("return_pct") or 0.0), reverse=True)
    return {
        "scope_version": _WEEKLY_SHADOW_SCOPE_VERSION,
        "fleet": fleet,
        "single_symbol": {
            "total_sessions": int(res.get("count") or 0),
            "running_count": int(res.get("running_count") or 0),
            "killed_count": int(res.get("killed_count") or 0),
            "graduation_ready_count": int(res.get("graduation_ready_count") or 0),
            "top_survivors": survivors[:5],
            "recent_obituaries": obituaries[:5],
        },
        # Backward-compatible aliases remain scoped to single-symbol sessions.
        "total_sessions": int(res.get("count") or 0),
        "running_count": int(res.get("running_count") or 0),
        "killed_count": int(res.get("killed_count") or 0),
        "graduation_ready_count": int(res.get("graduation_ready_count") or 0),
        "top_survivors": survivors[:5],
        "recent_obituaries": obituaries[:5],
    }


def _collect_forward_risk_radar() -> Dict[str, Any]:
    """Collect Next-Week US Macro Calendar, cached Watchlist Earnings Blackouts, VIX & Thermometer."""
    macro_events: List[Dict[str, Any]] = []
    imminent_macro = False
    try:
        from services.macro_calendar import get_macro_calendar_snapshot

        cal = get_macro_calendar_snapshot(force_refresh=False) or {}
        imminent_macro = bool(cal.get("imminent_high_impact"))
        for ev in (cal.get("events") or cal.get("upcoming_events") or [])[:6]:
            if isinstance(ev, dict):
                macro_events.append(
                    {
                        "name": ev.get("name_zh") or ev.get("title") or ev.get("name") or "美国重磅宏观数据",
                        "scheduled_at": ev.get("scheduled_utc") or ev.get("date") or ev.get("release_time"),
                        "severity": ev.get("impact") or ev.get("severity") or "HIGH",
                    }
                )
    except Exception as exc:
        logger.debug("Weekly digest macro calendar skipped: %s", exc)

    vix_info: Dict[str, Any] = {"vix_spot": None, "vix_term_ratio": None, "state": "UNAVAILABLE", "hard_brake": False}
    try:
        from services.market_regime import get_vix_regime_snapshot

        vs = get_vix_regime_snapshot(force_refresh=False) or {}
        vix_info = {
            "vix_spot": vs.get("vix_spot"),
            "vix_term_ratio": vs.get("vix_term_ratio"),
            "state": vs.get("regime_label_zh") or vs.get("state") or ("倒挂警戒" if vs.get("hard_brake") else "常态顺水"),
            "hard_brake": bool(vs.get("hard_brake")),
        }
    except Exception as exc:
        logger.debug("Weekly digest VIX regime skipped: %s", exc)

    temp_info: Dict[str, Any] = {"score": None, "zone_label": "未采样"}
    try:
        from services.market_temperature import get_market_temperature_snapshot

        ts = get_market_temperature_snapshot(force_refresh=False) or {}
        therm = ts.get("thermometer") if isinstance(ts.get("thermometer"), dict) else ts
        temp_info = {
            "score": therm.get("temperature_score") if therm.get("temperature_score") is not None else therm.get("score"),
            "zone_label": therm.get("zone_label_zh") or therm.get("zone_label") or therm.get("regime") or "中性区间",
        }
    except Exception as exc:
        logger.debug("Weekly digest thermometer skipped: %s", exc)

    # Check cached FundamentalSnapshotRecord rows first so weekly digest stays fast and zero-blocking offline
    earnings_watch: List[Dict[str, Any]] = []
    universe = list(get_runtime_config().get("default_universe") or settings.DEFAULT_UNIVERSE)[:12]
    db = SessionLocal()
    try:
        rows = (
            db.query(FundamentalSnapshotRecord)
            .filter(FundamentalSnapshotRecord.symbol.in_([s.upper() for s in universe]))
            .all()
        )
        for r in rows:
            try:
                payload = json.loads(r.payload_json or "{}")
                edays = payload.get("next_earnings_days")
                if isinstance(edays, (int, float)) and 0 <= edays <= 7:
                    earnings_watch.append(
                        {
                            "symbol": r.symbol,
                            "days": int(edays),
                            "earnings_date": payload.get("next_earnings_date"),
                            "action": "48h 硬黑窗禁开新仓" if edays <= 2 else "半仓保护观察",
                        }
                    )
            except Exception:
                continue
    except Exception:
        pass
    finally:
        db.close()

    earnings_watch.sort(key=lambda x: x["days"])
    return {
        "imminent_macro_blackout": imminent_macro,
        "macro_events": macro_events,
        "earnings_7d": earnings_watch,
        "vix": vix_info,
        "temperature": temp_info,
    }


def _render_digest_markdown(
    *,
    period_key: str,
    week_start: str,
    week_end: str,
    portfolio_fx: Dict[str, Any],
    journal_7d: Dict[str, Any],
    signals_7d: Dict[str, Any],
    shadow: Dict[str, Any],
    forward_risk: Dict[str, Any],
) -> str:
    """Render deterministic 5-section executive attribution digest in GitHub-Flavored Markdown."""
    cny_v = portfolio_fx["views"]["CNY"]
    usd_v = portfolio_fx["views"]["USD"]
    hkd_v = portfolio_fx["views"]["HKD"]
    rates = portfolio_fx.get("rates_per_usd") or {}
    usdcny = rates.get("CNY", 7.25)
    usdhkd = rates.get("HKD", 7.78)
    j_cny = (journal_7d.get("fx_views") or {}).get("CNY") or {}

    lines: List[str] = [
        f"# QuantPilot AI · 每周投研与归因复盘周报 ({period_key})",
        "",
        f"> **统计周期**：`{week_start}` 至 `{week_end}` · **主视角本位币**：`CNY (¥)` · **汇率源状态**：`{portfolio_fx['fx_quality']}`（USD/CNY `{usdcny:.4f}` · USD/HKD `{usdhkd:.4f}`）",
        "",
        "## 1. 多币种账户净值与 Alpha / 汇兑零残差归因",
        "",
        "| 折算本位币 | 账户总净值 (NAV) | 持仓市值 | 可用现金 | 未实现总盈亏 | 标的 Alpha 贡献 | 汇率折算损益 (FX) |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    for ccy, v in (("CNY", cny_v), ("USD", usd_v), ("HKD", hkd_v)):
        lines.append(
            f"| **{ccy}** | {_fmt_money_md(v['total_nav'], ccy)} | {_fmt_money_md(v['holdings_value'], ccy)} | "
            f"{_fmt_money_md(v['cash'], ccy)} | {_fmt_money_md(v['unrealized_total_pnl'], ccy, plus=True)} | "
            f"{_fmt_money_md(v['asset_alpha_pnl'], ccy, plus=True)} | {_fmt_money_md(v['fx_translation_pnl'], ccy, plus=True)} |"
        )

    fleet_meta = portfolio_fx.get("fleet") or {}
    if fleet_meta:
        lines.extend(
            [
                "",
                f"> **账本口径**：部署虚拟盘统一账本（{fleet_meta.get('deployments_count', 0)} 个部署 / "
                f"{fleet_meta.get('position_rows_count', 0)} 条持仓记录 / "
                f"{fleet_meta.get('filled_orders_count', 0)} 笔 FILLED 成交）；"
                "legacy SimulatedAccount 仅历史只读，不参与本表净值。",
            ]
        )

    if not cny_v.get("account_available", True):
        lines.append("")
        lines.append(
            "> ⚠️ 账户资金不可用：本表净值与收益只按当前持仓市值估算，不含可用现金，"
            "也不代表真实账户权益；收益率不计算。"
        )

    lines.append("")
    if cny_v["top_positions"]:
        lines.append("- **持仓盈亏核心归因（CNY 折算前五）**：")
        for pos in cny_v["top_positions"]:
            lines.append(
                f"  - **{pos['symbol']}** (`{pos['native_currency']}`)：总浮盈亏 {_fmt_money_md(pos['total_pnl'], 'CNY', plus=True)}"
                f"（Alpha {_fmt_money_md(pos['asset_alpha_pnl'], 'CNY', plus=True)} + 汇兑 {_fmt_money_md(pos['fx_translation_pnl'], 'CNY', plus=True)}）"
            )
    else:
        lines.append("- 当前模拟账本为空仓现金防守状态，未产生跨币种持仓浮动损益。")

    # Section 2: FIFO Closed Trades & Slippage
    wr_txt = (
        f"{journal_7d['win_rate_pct']:.1f}%"
        if journal_7d["win_rate_pct"] is not None
        else f"样本不足（<{journal_7d['min_win_rate_samples']} 笔）"
    )
    pf_txt = f"{journal_7d['profit_factor']:.2f}" if journal_7d["profit_factor"] is not None else "—"
    slip_txt = f"{journal_7d['avg_slippage_bps']:+.2f} bps" if journal_7d["avg_slippage_bps"] is not None else "—"
    lines.extend(
        [
            "",
            "## 2. FIFO 闭环交易与执行滑点体检",
            f"- **本周新增闭环配对**：`{journal_7d['closed_roundtrips_7d']}` 笔（累计闭环 `{journal_7d['closed_roundtrips_total']}` 笔）",
            (
                f"- **累计 FILLED 成交**：`{journal_7d.get('filled_orders_total')}` 笔（虚拟账本；买 "
                f"`{journal_7d.get('filled_buy_total')}` / 卖 `{journal_7d.get('filled_sell_total')}`）"
                if journal_7d.get("filled_orders_total") is not None
                else "- **累计 FILLED 成交**：—（legacy 历史只读账本）"
            ),
            f"- **近 7 日已实现净盈亏（CNY）**：`{_fmt_money_md(j_cny.get('realized_7d_pnl', 0.0), 'CNY', plus=True)}` · **累计已实现净盈亏**：`{_fmt_money_md(j_cny.get('cumulative_realized_pnl', 0.0), 'CNY', plus=True)}`",
            f"- **FIFO 胜率 / 盈亏比**：`{wr_txt}` / `{pf_txt}` · **实测平均滑点**：`{slip_txt}`",
            f"- **主动风控拦截统计**：AI 黑天鹅 Veto 拦截 `{journal_7d['veto_blocked_count']}` 次 · RiskGuard 硬限额拒单 `{journal_7d['risk_rejected_count']}` 次",
        ]
    )
    if journal_7d["best_trade"]:
        bt = journal_7d["best_trade"]
        lines.append(
            f"- **最佳闭环样本**：`{bt['symbol']}`（收益率 `{bt['pnl_pct']:+.2f}%`，归因 `{bt['attribution']}`）"
        )
    if journal_7d["worst_trade"] and journal_7d["closed_roundtrips_total"] > 1:
        wt = journal_7d["worst_trade"]
        lines.append(
            f"- **最大回撤单笔复盘**：`{wt['symbol']}`（收益率 `{wt['pnl_pct']:+.2f}%`，归因 `{wt['attribution']}`）"
        )

    # Section 3: Signal Ledger & Brier Calibration
    l_wr = (
        f"{signals_7d['long_win_rate_pct']:.1f}%"
        if signals_7d["long_win_rate_pct"] is not None
        else "样本不足（<10 笔）"
    )
    d_eff = (
        f"{signals_7d['defense_effectiveness_pct']:.1f}%"
        if signals_7d["defense_effectiveness_pct"] is not None
        else "样本不足（<10 笔）"
    )
    brier_txt = f"{signals_7d['brier_score']:.4f}" if signals_7d["brier_score"] is not None else "样本积累中 (<20)"
    tv_s = signals_7d["tv_webhook_summary"]
    lines.extend(
        [
            "",
            "## 3. 信号战绩记账本、Brier 概率校准与外部接入审计",
            f"- **近 7 日触发信号总数**：`{signals_7d['total_signals_7d']}` 条（严格零未来函数，仅统计触发日之后已收盘日线）",
            f"- **多头进攻信号（LONG）**：共 `{signals_7d['long_total_7d']}` 条（已结算 `{signals_7d['long_settled_7d']}` 条），独立胜率 **`{l_wr}`**",
            f"- **防守拦截信号（BEAR_DEFENSE）**：共 `{signals_7d['defense_total_7d']}` 条（已结算 `{signals_7d['defense_settled_7d']}` 条），独立拦截有效率 **`{d_eff}`**（绝不与多头胜率混算）",
            f"- **Brier 校准得分（180D）**：`{brier_txt}` · T1 先于止损命中 `{signals_7d['t1_wins']} 胜 / {signals_7d['t1_losses']} 负` · 保守下调系数 `{signals_7d['downward_scale_factor'] or 1.0:.2f}x`",
            f"- **TradingView Pine 双向三闸联审**：累计接收 `{tv_s.get('total', 0)}` 条（`GO` `{tv_s.get('go_count', 0)}` · `GO_SMALLER` `{tv_s.get('go_smaller_count', 0)}` · `NO_GO` `{tv_s.get('no_go_count', 0)}`，100% 强制人工确认）",
        ]
    )

    # Section 4: Two explicitly separated shadow-account surfaces
    fleet = shadow.get("fleet") or {}
    single_symbol = shadow.get("single_symbol") or {}
    lines.extend(
        [
            "",
            "## 4. 自动策略舰队与单标的影子会话（双口径）",
        ]
    )
    if fleet.get("status") == "AVAILABLE":
        fleet_count = int(fleet.get("fleet_count") or 0)
        fleet_running = int(fleet.get("running_count") or 0)
        fleet_paused = int(fleet.get("paused_count") or 0)
        fleet_equity = fleet.get("total_equity_cny")
        fleet_return = fleet.get("total_return_pct")
        fleet_trades = fleet.get("total_virtual_trades")
        fleet_dd = fleet.get("portfolio_max_drawdown_pct")
        lines.append(
            f"- **自动多标的策略舰队**：运行 `{fleet_running}/{fleet_count}` 套 · "
            f"暂停 `{fleet_paused}` 套 · 虚拟净值 `{_fmt_money_md(fleet_equity, 'CNY')}` · "
            f"累计收益 `{f'{float(fleet_return):+.2f}%' if isinstance(fleet_return, (int, float)) else '—'}` · "
            f"虚拟成交 `{fleet_trades if fleet_trades is not None else '—'}` 笔 · "
            f"组合最大回撤 `{f'{float(fleet_dd):.2f}%' if isinstance(fleet_dd, (int, float)) else '—'}`"
        )
        lines.append(
            f"- **舰队数据水位**：`{fleet.get('latest_watermark_date') or '—'}`；该口径对应每日报告中的自动多标的账本。"
        )
    else:
        lines.append(
            "- **自动多标的策略舰队**：旧 fallback 口径，非统一账本；未展示净值（不以 7.20/7.80 估算价冒充账户 NAV）。"
        )

    lines.append(
        f"- **单标的影子会话归档（独立口径）**：运行 `{single_symbol.get('running_count', shadow.get('running_count', 0))}` 个 · "
        f"满足晋级门槛 `{single_symbol.get('graduation_ready_count', shadow.get('graduation_ready_count', 0))}` 个 · "
        f"触线淘汰 `{single_symbol.get('killed_count', shadow.get('killed_count', 0))}` 个"
    )
    single_survivors = single_symbol.get("top_survivors") or shadow.get("top_survivors") or []
    single_obituaries = single_symbol.get("recent_obituaries") or shadow.get("recent_obituaries") or []
    if single_survivors:
        for sv in single_survivors[:3]:
            grad_tag = "✅ 具备晋级资格" if sv["graduation_ready"] else "观察期"
            lines.append(
                f"  - 🟢 **{sv['symbol']} · {sv['strategy_id']}**：前向收益 `{sv['return_pct']:+.2f}%` · 最大回撤 `{sv['max_drawdown_pct']:.2f}%`（{grad_tag}）"
            )
    if single_obituaries:
        for ob in single_obituaries[:3]:
            lines.append(
                f"  - 🪦 **{ob['symbol']} · {ob['strategy_id']}**（已淘汰）：回撤 `{ob['max_drawdown_pct']:.2f}%` 触及红线 `{ob['mortality_limit_pct']:.1f}%` · 原因：{ob['cause']}"
            )
    if not single_survivors and not single_obituaries:
        lines.append("- 当前暂无单标的影子会话；这不影响上方自动多标的策略舰队运行。")

    # Section 5: Next-Week Forward Risk Radar
    vix = forward_risk["vix"]
    temp = forward_risk["temperature"]
    vix_spot_txt = f"{vix['vix_spot']:.2f}" if isinstance(vix.get("vix_spot"), (int, float)) else "不可用"
    temp_score_txt = f"{temp['score']:.1f}/100" if isinstance(temp.get("score"), (int, float)) else "不可用"
    lines.extend(
        [
            "",
            "## 5. 下周前瞻风险日历与仓位纪律定调",
            f"- **波动率与情绪基调**：VIX 现值 `{vix_spot_txt}`（状态：`{vix['state']}`）· 纯美股四维温度计 `{temp_score_txt}`（`{temp['zone_label']}`）",
        ]
    )
    if forward_risk["earnings_7d"]:
        lines.append("- **未来 7 日重点财报黑窗预警**：")
        for ew in forward_risk["earnings_7d"]:
            lines.append(f"  - ⚠️ **{ew['symbol']}**：距财报披露约 `{ew['days']}` 天 → **{ew['action']}**")
    else:
        lines.append("- **未来 7 日重点财报黑窗**：已缓存核心观察池暂未检测到 7 日内财报跳空窗口。")

    if forward_risk["macro_events"]:
        lines.append("- **近期美国一级宏观日历窗口（前后 15 分钟防插针静默）**：")
        for mev in forward_risk["macro_events"][:4]:
            lines.append(f"  - 📅 **{mev['name']}** · 时间：`{mev['scheduled_at'] or '待定'}`（级别：`{mev['severity']}`）")
    else:
        lines.append("- **宏观日历提示**：请留意下周美联储利率决议、CPI/PCE 通胀及非农就业发布前后的流动性波动。")

    lines.extend(
        [
            "",
            "---",
            "*QuantPilot AI 确定性归因引擎自动生成（零 LLM 幻觉、零未来函数、严格零残差多币种拆解）· 仅供量化研究与复盘审计，不构成任何投资建议。*",
        ]
    )
    return "\n".join(lines)


class WeeklyDigestGenerator:
    """Idempotent ISO-week executive attribution digest builder & cache manager."""

    @classmethod
    def generate(
        cls,
        *,
        base_currency: str = "CNY",
        force_regenerate: bool = False,
        ref_dt: Optional[datetime] = None,
        redact_private: bool = False,
    ) -> Dict[str, Any]:
        ensure_weekly_digest_tables()
        norm_ccy = normalize_currency_code(base_currency, fallback="CNY")
        if norm_ccy not in SUPPORTED_DISPLAY_CURRENCIES:
            norm_ccy = "CNY"

        now_dt = ref_dt or datetime.now(timezone.utc)
        period_key, week_start, week_end = compute_iso_period(now_dt)

        db = SessionLocal()
        try:
            existing = db.query(WeeklyDigest).filter_by(period_key=period_key).first()
            if existing is not None and not force_regenerate:
                summary = json.loads(existing.summary_json or "{}")
                shadow_scope = (summary.get("shadow") or {}).get("scope_version")
                if shadow_scope == _WEEKLY_SHADOW_SCOPE_VERSION:
                    return cls._format_response(
                        status="CACHED",
                        row=existing,
                        summary=summary,
                        display_currency=norm_ccy,
                        redact_private=redact_private,
                    )
        finally:
            db.close()

        portfolio_fx = _collect_portfolio_multi_fx()
        journal_7d = _collect_journal_7d(now_dt)
        signals_7d = _collect_signal_and_calibration_7d()
        shadow = _collect_shadow_mortality()
        forward_risk = _collect_forward_risk_radar()

        markdown = _render_digest_markdown(
            period_key=period_key,
            week_start=week_start,
            week_end=week_end,
            portfolio_fx=portfolio_fx,
            journal_7d=journal_7d,
            signals_7d=signals_7d,
            shadow=shadow,
            forward_risk=forward_risk,
        )

        summary_payload = {
            "period_key": period_key,
            "week_start": week_start,
            "week_end": week_end,
            "portfolio_fx": portfolio_fx,
            "journal": journal_7d,
            "signals": signals_7d,
            "shadow": shadow,
            "forward_risk": forward_risk,
        }
        serialized_summary = json.dumps(summary_payload, ensure_ascii=False)
        now_naive = now_dt.astimezone(timezone.utc).replace(tzinfo=None) if now_dt.tzinfo else now_dt

        db = SessionLocal()
        try:
            row = db.query(WeeklyDigest).filter_by(period_key=period_key).first()
            if row is None:
                row = WeeklyDigest(
                    period_key=period_key,
                    week_start=week_start,
                    week_end=week_end,
                    summary_json=serialized_summary,
                    full_markdown=markdown,
                    created_at=now_naive,
                    updated_at=now_naive,
                )
                db.add(row)
            else:
                row.week_start = week_start
                row.week_end = week_end
                row.summary_json = serialized_summary
                row.full_markdown = markdown
                row.updated_at = now_naive
            db.commit()
            db.refresh(row)
            return cls._format_response(
                status="GENERATED",
                row=row,
                summary=summary_payload,
                display_currency=norm_ccy,
                redact_private=redact_private,
            )
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _format_response(
        *,
        status: str,
        row: WeeklyDigest,
        summary: Dict[str, Any],
        display_currency: str,
        redact_private: bool,
    ) -> Dict[str, Any]:
        pfx = dict(summary.get("portfolio_fx") or {})
        views = dict(pfx.get("views") or {})
        active_pf = dict(views.get(display_currency) or views.get("CNY") or {})

        j_info = dict(summary.get("journal") or {})
        j_fx_views = dict(j_info.get("fx_views") or {})
        active_j_fx = dict(j_fx_views.get(display_currency) or j_fx_views.get("CNY") or {})

        out_views = views
        out_md = row.full_markdown
        if redact_private:
            import re as _re

            out_md = _re.sub(r"(¥|HK\$|\$)[\d,]+\.\d{2}", r"\1••••••", out_md or "")
            out_views = {
                ccy: {
                    **v,
                    "total_nav": None,
                    "cash": None,
                    "holdings_value": None,
                    "starting_cash": None,
                    "top_positions": [],
                }
                for ccy, v in views.items()
            }
            active_pf = dict(out_views.get(display_currency) or {})

        configured_ch = dispatcher.configured_channels()
        return {
            "status": status,
            "period_key": row.period_key,
            "week_start": row.week_start,
            "week_end": row.week_end,
            "display_currency": display_currency,
            "fx_quality": pfx.get("fx_quality", "STATIC_FALLBACK"),
            "ledger_source": pfx.get("ledger_source"),
            "fleet": pfx.get("fleet"),
            "legacy_simulated_account": pfx.get("legacy_simulated_account"),
            "active_portfolio": active_pf,
            "active_realized": active_j_fx,
            "multi_fx_views": out_views,
            "journal_fx_views": j_fx_views if not redact_private else {},
            "journal": {k: v for k, v in j_info.items() if k != "fx_views"},
            "signals": summary.get("signals") or {},
            "shadow": summary.get("shadow") or {},
            "forward_risk": summary.get("forward_risk") or {},
            "markdown": out_md,
            "channels_configured": configured_ch,
            "generated_at": (
                (row.updated_at or row.created_at).replace(tzinfo=timezone.utc).isoformat()
                if (row.updated_at or row.created_at)
                else None
            ),
        }


def push_weekly_digest(
    *,
    base_currency: str = "CNY",
    channels: Optional[List[str]] = None,
    dedupe: bool = True,
    force_regenerate: bool = False,
    ref_dt: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Generate (or load cached) ISO-week digest and dispatch idempotently across configured channels."""
    digest = WeeklyDigestGenerator.generate(
        base_currency=base_currency,
        force_regenerate=force_regenerate,
        ref_dt=ref_dt,
    )
    period_key = digest["period_key"]
    title = f"[QuantPilot AI] 每周投研与归因复盘周报 · {period_key}"
    dispatch_res = dispatcher.dispatch_alert(
        symbol="PORTFOLIO",
        alert_type="WEEKLY_DIGEST",
        title=title,
        body=digest["markdown"],
        market_date=period_key,
        channels=channels,
        dedupe=dedupe,
    )
    return {
        "period_key": period_key,
        "week_start": digest["week_start"],
        "week_end": digest["week_end"],
        "digest_status": digest["status"],
        "dispatch": dispatch_res,
    }
