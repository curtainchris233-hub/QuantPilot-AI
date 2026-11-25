"""Composable Trading Protection Plugins (inspired by Freqtrade Protections).

Provides deterministic, short-horizon circuit breakers that operate BETWEEN single-symbol
cooldowns and the nuclear account-level Kill-Switch:
1. `StoplossGuard` (GLOBAL): >= 3 STOP_LOSS exits across an account within 24h locks all new
   openings for 6 hours (risk-reduction SELL orders remain permitted).
2. `LowProfitSymbolGuard` (PER-SYMBOL): >= 3 closed roundtrips on a symbol within 7 days with
   cumulative return < -3.0% quarantines that symbol for 24 hours to stop whipsaw bleed.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from database import SessionLocal, ensure_trading_tables
from models.trading import ExecutionOrder
from trading.journal import get_trade_journal

# Default institutional protection parameters
STOPLOSS_GUARD_LOOKBACK_HOURS = 24
STOPLOSS_GUARD_TRADE_LIMIT = 3
STOPLOSS_GUARD_LOCK_HOURS = 6

LOW_PROFIT_LOOKBACK_DAYS = 7
LOW_PROFIT_MIN_TRADES = 3
LOW_PROFIT_MIN_CUM_PCT = -3.0
LOW_PROFIT_LOCK_HOURS = 24


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).isoformat()


def _parse_iso_naive(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except Exception:
        return None


def evaluate_stoploss_guard(
    account_id: int,
    *,
    now: Optional[datetime] = None,
    lookback_hours: int = STOPLOSS_GUARD_LOOKBACK_HOURS,
    trade_limit: int = STOPLOSS_GUARD_TRADE_LIMIT,
    lock_hours: int = STOPLOSS_GUARD_LOCK_HOURS,
) -> Optional[Dict[str, Any]]:
    """Global protection locking new BUY entries after frequent STOP_LOSS exits in a rolling window."""
    ensure_trading_tables()
    ref_now = now or _utcnow_naive()
    cutoff = ref_now - timedelta(hours=lookback_hours)

    db = SessionLocal()
    try:
        sl_orders = (
            db.query(ExecutionOrder)
            .filter(
                ExecutionOrder.account_id == int(account_id),
                ExecutionOrder.side == "SELL",
                ExecutionOrder.status == "FILLED",
                ExecutionOrder.close_reason == "STOP_LOSS",
                ExecutionOrder.created_at >= cutoff,
            )
            .order_by(ExecutionOrder.created_at.desc(), ExecutionOrder.id.desc())
            .all()
        )
    finally:
        db.close()

    if len(sl_orders) < trade_limit:
        return None

    latest_ts = sl_orders[0].created_at
    lock_until = latest_ts + timedelta(hours=lock_hours)
    if ref_now >= lock_until:
        return None

    return {
        "plugin": "StoplossGuard",
        "label": "高频止损全局保护锁",
        "scope": "GLOBAL",
        "symbol": None,
        "account_id": int(account_id),
        "locked": True,
        "trigger_count": len(sl_orders),
        "threshold": trade_limit,
        "locked_until": _iso_utc(lock_until),
        "reason": (
            f"过去 {lookback_hours} 小时内账户已触发 {len(sl_orders)} 次止损平仓（上限 {trade_limit} 次），"
            f"全局锁定新开仓 {lock_hours} 小时（仍允许卖出平仓降险）。"
        ),
    }


def evaluate_low_profit_symbol_guard(
    account_id: int,
    symbol: str,
    *,
    now: Optional[datetime] = None,
    lookback_days: int = LOW_PROFIT_LOOKBACK_DAYS,
    min_trades: int = LOW_PROFIT_MIN_TRADES,
    min_cum_pct: float = LOW_PROFIT_MIN_CUM_PCT,
    lock_hours: int = LOW_PROFIT_LOCK_HOURS,
) -> Optional[Dict[str, Any]]:
    """Per-symbol quarantine locking a repeatedly losing symbol for 24h."""
    ref_now = now or _utcnow_naive()
    cutoff = ref_now - timedelta(days=lookback_days)
    canon = symbol.strip().upper()

    journal = get_trade_journal(account_id=int(account_id), symbol=canon, limit=100)
    recent_rts: List[Dict[str, Any]] = []
    for rt in journal.get("roundtrips") or []:
        exit_dt = _parse_iso_naive(rt.get("exit_at"))
        if exit_dt is not None and exit_dt >= cutoff:
            recent_rts.append({**rt, "_exit_dt": exit_dt})

    if len(recent_rts) < min_trades:
        return None

    cum_pct = round(sum(float(rt.get("pnl_pct") or 0.0) for rt in recent_rts), 2)
    if cum_pct >= min_cum_pct:
        return None

    latest_exit = max(rt["_exit_dt"] for rt in recent_rts)
    lock_until = latest_exit + timedelta(hours=lock_hours)
    if ref_now >= lock_until:
        return None

    return {
        "plugin": "LowProfitSymbolGuard",
        "label": "连亏标的隔离锁",
        "scope": "SYMBOL",
        "symbol": canon,
        "account_id": int(account_id),
        "locked": True,
        "trade_count": len(recent_rts),
        "cumulative_pnl_pct": cum_pct,
        "threshold_pct": min_cum_pct,
        "locked_until": _iso_utc(lock_until),
        "reason": (
            f"{canon} 近 {lookback_days} 天已平仓 {len(recent_rts)} 笔且累计收益率 {cum_pct:+.2f}% "
            f"低于阈值 {min_cum_pct:.1f}%，已自动隔离锁定 {lock_hours} 小时防止反复扫损。"
        ),
    }


def evaluate_protections(
    account_id: int,
    symbol: Optional[str] = None,
    *,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Evaluate all deterministic protection plugins for an account (and optional symbol)."""
    active_locks: List[Dict[str, Any]] = []

    global_lock = evaluate_stoploss_guard(account_id, now=now)
    if global_lock:
        active_locks.append(global_lock)

    if symbol:
        sym_lock = evaluate_low_profit_symbol_guard(account_id, symbol, now=now)
        if sym_lock:
            active_locks.append(sym_lock)

    return {
        "locked": len(active_locks) > 0,
        "account_id": int(account_id),
        "symbol": symbol.strip().upper() if symbol else None,
        "active_locks": active_locks,
        "reason": active_locks[0]["reason"] if active_locks else None,
    }


def get_protections_status(
    account_id: Optional[int] = None,
    *,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Return full live status of active global & per-symbol trading protection locks."""
    ensure_trading_tables()
    ref_now = now or _utcnow_naive()
    cutoff = ref_now - timedelta(days=LOW_PROFIT_LOOKBACK_DAYS)

    db = SessionLocal()
    try:
        from models.trading import BrokerAccount

        if account_id is not None:
            accts = db.query(BrokerAccount).filter_by(id=int(account_id)).all()
        else:
            accts = db.query(BrokerAccount).order_by(BrokerAccount.id.asc()).all()

        acct_ids = [a.id for a in accts]
        recent_pairs = (
            db.query(ExecutionOrder.account_id, ExecutionOrder.symbol)
            .filter(
                ExecutionOrder.status == "FILLED",
                ExecutionOrder.created_at >= cutoff,
            )
            .distinct()
            .all()
        )
    finally:
        db.close()

    global_locks: List[Dict[str, Any]] = []
    symbol_locks: List[Dict[str, Any]] = []

    for aid in acct_ids:
        gl = evaluate_stoploss_guard(aid, now=ref_now)
        if gl:
            global_locks.append(gl)

    aid_set = set(acct_ids)
    for aid, sym in recent_pairs:
        if aid not in aid_set:
            continue
        sl = evaluate_low_profit_symbol_guard(aid, sym, now=ref_now)
        if sl:
            symbol_locks.append(sl)

    return {
        "checked_at": _iso_utc(ref_now),
        "active_count": len(global_locks) + len(symbol_locks),
        "global_locks": global_locks,
        "symbol_locks": symbol_locks,
        "rules": [
            {
                "plugin": "StoplossGuard",
                "label": "高频止损全局保护锁",
                "description": f"滚动 {STOPLOSS_GUARD_LOOKBACK_HOURS}h 内累计触发 >= {STOPLOSS_GUARD_TRADE_LIMIT} 次止损平仓，自动锁新开仓 {STOPLOSS_GUARD_LOCK_HOURS}h。",
            },
            {
                "plugin": "LowProfitSymbolGuard",
                "label": "连亏标的隔离锁",
                "description": f"滚动 {LOW_PROFIT_LOOKBACK_DAYS} 天内单标的平仓 >= {LOW_PROFIT_MIN_TRADES} 笔且累计收益 < {LOW_PROFIT_MIN_CUM_PCT:.1f}%，自动隔离 {LOW_PROFIT_LOCK_HOURS}h。",
            },
        ],
    }
