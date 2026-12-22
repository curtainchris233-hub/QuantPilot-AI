"""Order price validation, liquidity estimates and account risk context."""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from data_gateway.gateway import gateway
from models.trading import AccountSnapshot, BrokerAccount, ExecutionOrder
from security.local_auth import QuantPilotHttpError

from . import _service, common
from .common import _parse_json, _utcnow_naive
from .snapshots import _persist_snapshot


def _estimate_20d_adv(symbol: str) -> Optional[float]:
    """Best-effort 20-bar closed-only average daily volume lookup for RiskGuard ADV cap."""
    try:
        bars = gateway.get_historical_bars(symbol, period="3mo", interval="1d", closed_only=True) or []
        vols = [float(b.get("volume") or 0.0) for b in bars[-20:] if float(b.get("volume") or 0.0) > 0]
        if len(vols) >= 5:
            return round(sum(vols) / len(vols), 4)
    except Exception:
        pass
    return None


def _resolve_mark_price(canonical: str) -> tuple[float, str, bool]:
    """Resolve a trustworthy *current* mark price for risk valuation.

    Preference: realtime quote -> last closed daily bar. A cached fill price is never
    returned here, because that is exactly what let a -50% move keep reporting the old
    equity. Returns `(0.0, "UNAVAILABLE", True)` when nothing trustworthy exists, and
    callers must then fail closed on new exposure.
    """
    try:
        quote = gateway.get_quote(canonical)
    except Exception:
        quote = None
    if isinstance(quote, dict):
        quality = str(quote.get("quality_status") or "").strip().upper()
        contract_status = str(quote.get("status") or "").strip().upper()
        try:
            price = float(quote.get("price") or 0.0)
        except (TypeError, ValueError):
            price = 0.0
        if (
            price > 0.0
            and quality not in ("STALE", "UNAVAILABLE")
            and contract_status not in ("STALE", "UNAVAILABLE")
        ):
            return price, f"QUOTE_{quality or 'LIVE'}", False
    try:
        bars = gateway.get_historical_bars(canonical, period="5d", interval="1d", closed_only=True) or []
    except Exception:
        bars = []
    for bar in reversed(bars):
        try:
            close = float(bar.get("close") or 0.0)
        except (TypeError, ValueError):
            continue
        if close > 0.0:
            return close, "CLOSED_BAR", False
    return 0.0, "UNAVAILABLE", True


def _load_account_risk_context(
    db,
    account: BrokerAccount,
    symbol: str,
) -> Dict[str, Any]:
    """Gather current equity, existing symbol exposure, day-start equity, peak equity & today's orders.

    P0-1 fix: holdings are re-marked to the freshest trustworthy market price on every
    call instead of reusing the snapshot's fill-time mark. If any holding cannot be
    priced, `equity_unreliable` becomes True and RiskGuard fails closed on new exposure.
    """
    snap = (
        db.query(AccountSnapshot)
        .filter_by(account_id=account.id)
        .order_by(AccountSnapshot.synced_at.desc(), AccountSnapshot.id.desc())
        .first()
    )
    if snap is None and account.broker == "local_paper":
        adapter = _service(common)._build_adapter(account)
        snap = _persist_snapshot(db, account, adapter.fetch_balances(), adapter.fetch_positions())

    current_equity = float(snap.total_equity) if snap is not None else 0.0
    total_holdings_value = float(snap.holdings_value) if snap is not None else 0.0
    existing_qty = 0.0
    existing_val = 0.0
    held_symbols: List[str] = []
    repriced_holdings_value = 0.0
    unpriced_symbols: List[str] = []
    mark_prices: Dict[str, Dict[str, Any]] = {}
    if snap is not None:
        snap_base = "USD" if (snap.base_currency or "USD").upper() in ("USD", "USDT", "USDC") else (snap.base_currency or "USD").upper()
        fx_rates_cache = None
        for p in _parse_json(snap.positions_json, []):
            p_sym = str(p.get("symbol") or "").strip().upper()
            p_qty = float(p.get("quantity") or 0.0)
            if p_sym and p_qty > 1e-9 and p_sym not in held_symbols:
                held_symbols.append(p_sym)
            if not p_sym or p_qty <= 1e-9:
                continue

            raw_mv = float(p.get("market_value") or 0.0)
            mark = mark_prices.get(p_sym)
            if mark is None:
                price_val, price_src, price_stale = _resolve_mark_price(p_sym)
                mark = {"price": price_val, "source": price_src, "stale": price_stale}
                mark_prices[p_sym] = mark
            if float(mark["price"]) > 0.0 and not bool(mark["stale"]):
                fresh_mv = p_qty * float(mark["price"])
                mark_stale = False
            else:
                # Keep the last recorded value only so the number stays explainable,
                # but record that it is NOT trustworthy.
                fresh_mv = raw_mv
                mark_stale = True
            if mark_stale and p_sym not in unpriced_symbols:
                unpriced_symbols.append(p_sym)

            p_ccy_raw = str(p.get("currency") or snap_base).upper()
            p_ccy = "USD" if p_ccy_raw in ("USD", "USDT", "USDC") else p_ccy_raw
            if p_ccy != snap_base and fresh_mv != 0.0:
                from services.fx_rates import cross_rate, get_units_per_usd_snapshot

                if fx_rates_cache is None:
                    fx_rates_cache = get_units_per_usd_snapshot()["rates_per_usd"]
                fresh_mv = fresh_mv * cross_rate(p_ccy, snap_base, fx_rates_cache)
            repriced_holdings_value += fresh_mv

            if p_sym == symbol.upper():
                existing_qty += p_qty
                existing_val += fresh_mv

    if snap is not None:
        # Only the holdings component is re-marked; the cash/other component of the
        # snapshot equity is preserved so this stays a valuation fix, not a cash rewrite.
        current_equity = max(
            0.0,
            float(current_equity) - float(total_holdings_value) + float(repriced_holdings_value),
        )
        total_holdings_value = float(repriced_holdings_value)

    now = _utcnow_naive()
    day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    first_today_snap = (
        db.query(AccountSnapshot)
        .filter(AccountSnapshot.account_id == account.id, AccountSnapshot.synced_at >= day_start)
        .order_by(AccountSnapshot.synced_at.asc(), AccountSnapshot.id.asc())
        .first()
    )
    day_start_equity = float(first_today_snap.total_equity) if first_today_snap else current_equity

    all_snaps = (
        db.query(AccountSnapshot.total_equity)
        .filter(AccountSnapshot.account_id == account.id)
        .all()
    )
    peak_equity = max([current_equity, *[float(r[0] or 0.0) for r in all_snaps]])

    today_orders = (
        db.query(ExecutionOrder)
        .filter(
            ExecutionOrder.account_id == account.id,
            ExecutionOrder.created_at >= day_start,
            ExecutionOrder.status.in_(["SUBMITTED", "FILLED", "PENDING_CONFIRM"]),
        )
        .count()
    )

    same_day_buys = (
        db.query(ExecutionOrder.filled_qty, ExecutionOrder.quantity)
        .filter(
            ExecutionOrder.account_id == account.id,
            ExecutionOrder.symbol == symbol.upper(),
            ExecutionOrder.side == "BUY",
            ExecutionOrder.status == "FILLED",
            ExecutionOrder.created_at >= day_start,
        )
        .all()
    )
    same_day_bought_qty = sum(float(r[0] or r[1] or 0.0) for r in same_day_buys)

    return {
        "current_equity": current_equity,
        "total_holdings_value": total_holdings_value,
        "existing_qty": existing_qty,
        "existing_val": existing_val,
        "held_symbols": held_symbols,
        "same_day_bought_qty": same_day_bought_qty,
        "day_start_equity": day_start_equity,
        "peak_equity": peak_equity,
        "today_order_count": today_orders,
        # P0-1: provenance of the marks used to derive `current_equity`. Truthy
        # `equity_unreliable` means at least one holding had no trustworthy price and
        # the equity number must not be used to authorise new exposure.
        "equity_unreliable": bool(unpriced_symbols),
        "unpriced_symbols": list(unpriced_symbols),
        "holdings_mark_value": round(float(repriced_holdings_value), 4),
        "mark_prices": mark_prices,
    }


REFERENCE_PRICE_MAX_DEVIATION_RATIO = 0.05


def _resolve_authoritative_market_price(canonical: str) -> float:
    """Fetch authoritative server-side market price for order pricing & validation.

    NEVER falls back to client-supplied reference_price or limit_price.
    Rejects missing, zero, UNAVAILABLE, or STALE quotes explicitly.
    """
    try:
        quote = gateway.get_quote(canonical)
    except Exception as exc:
        raise QuantPilotHttpError(
            status_code=503,
            code="MARKET_QUOTE_UNAVAILABLE",
            detail=f"标的 {canonical} 服务端行情获取失败或超时（{type(exc).__name__}），未创建或成交任何委托。",
        ) from exc

    if not isinstance(quote, dict):
        raise QuantPilotHttpError(
            status_code=503,
            code="MARKET_QUOTE_UNAVAILABLE",
            detail=f"标的 {canonical} 服务端行情暂不可用，无法核验市价参考，未创建或成交任何委托。",
        )

    quality = str(quote.get("quality_status") or "").strip().upper()
    contract_status = str(quote.get("status") or "").strip().upper()
    if quality == "STALE" or contract_status == "STALE":
        raise QuantPilotHttpError(
            status_code=503,
            code="MARKET_QUOTE_STALE",
            detail=f"标的 {canonical} 服务端行情已失效（STALE），已拒绝撮合并未记录成交，请刷新行情后重试。",
        )
    if quality == "UNAVAILABLE" or contract_status == "UNAVAILABLE":
        raise QuantPilotHttpError(
            status_code=503,
            code="MARKET_QUOTE_UNAVAILABLE",
            detail=f"标的 {canonical} 服务端行情不可用（UNAVAILABLE），无法核验市价参考，未创建或成交任何委托。",
        )

    try:
        price = float(quote.get("price") or 0.0)
    except (TypeError, ValueError):
        price = 0.0
    if price <= 0.0:
        raise QuantPilotHttpError(
            status_code=503,
            code="MARKET_QUOTE_UNAVAILABLE",
            detail=f"标的 {canonical} 服务端返回无效价格，无法核验市价参考，未创建或成交任何委托。",
        )
    return price
