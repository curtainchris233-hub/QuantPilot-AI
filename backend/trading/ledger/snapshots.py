"""Account valuation, persistence and local paper snapshot freshness."""

from __future__ import annotations

import json
from typing import List

from models.trading import AccountSnapshot, BrokerAccount
from trading.brokers.base import BrokerBalance, BrokerPosition

from .common import _utcnow_naive


def _compute_snapshot_totals(
    balances: List[BrokerBalance],
    positions: List[BrokerPosition],
) -> tuple[str, float, float, float, float]:
    """Compute honest account equity totals without fabricating cross-currency FX rates."""
    base_ccy = "USD"
    if balances:
        # Prefer USD / USDT / HKD / CNY if present
        preferred = ("USD", "USDT", "USDC", "HKD", "CNY")
        found = next((b.currency for b in balances if b.currency in preferred), None)
        base_ccy = found or balances[0].currency

    # Sum holdings value & unrealized pnl (converting cross-currency positions into base_ccy when mixed)
    norm_base = "USD" if base_ccy in ("USD", "USDT", "USDC") else base_ccy
    has_mixed_ccy = any(
        ("USD" if (p.currency or "USD").upper() in ("USD", "USDT", "USDC") else (p.currency or "USD").upper())
        != norm_base
        for p in positions
    )
    if has_mixed_ccy:
        from services.fx_rates import cross_rate, get_units_per_usd_snapshot

        rates = get_units_per_usd_snapshot()["rates_per_usd"]
        holdings_val = sum(
            float(p.market_value) * cross_rate(p.currency or base_ccy, norm_base, rates)
            for p in positions
        )
        unrealized_pnl = sum(
            float(p.unrealized_pnl) * cross_rate(p.currency or base_ccy, norm_base, rates)
            for p in positions
        )
    else:
        holdings_val = sum(float(p.market_value) for p in positions)
        unrealized_pnl = sum(float(p.unrealized_pnl) for p in positions)

    # Cash & total equity calculation
    usd_eq_sum = sum(float(b.usd_equivalent) for b in balances if b.usd_equivalent is not None)
    stable_cash = sum(float(b.available) for b in balances if b.currency in ("USD", "USDT", "USDC", base_ccy))

    if any(b.usd_equivalent is not None for b in balances) and base_ccy in ("USD", "USDT", "USDC"):
        # Note: For crypto exchanges (OKX), balance `eqUsd` already includes spot token equity,
        # while for local_paper/equities `balances` holds cash separately from `positions`.
        has_non_stable_bal = any(b.currency not in ("USD", "USDT", "USDC", "HKD", "CNY") for b in balances)
        if has_non_stable_bal:
            total_equity = max(usd_eq_sum, stable_cash + holdings_val)
        else:
            total_equity = usd_eq_sum + holdings_val
    else:
        primary_cash = sum(float(b.total) for b in balances if b.currency == base_ccy)
        total_equity = primary_cash + holdings_val

    return (
        base_ccy,
        round(total_equity, 4),
        round(stable_cash, 4),
        round(holdings_val, 4),
        round(unrealized_pnl, 4),
    )


def _persist_snapshot(
    db,
    account: BrokerAccount,
    balances: List[BrokerBalance],
    positions: List[BrokerPosition],
) -> AccountSnapshot:
    base_ccy, total_eq, avail_cash, holdings_val, upnl = _compute_snapshot_totals(balances, positions)
    now = _utcnow_naive()
    snap = AccountSnapshot(
        account_id=account.id,
        base_currency=base_ccy,
        total_equity=total_eq,
        available_cash=avail_cash,
        holdings_value=holdings_val,
        unrealized_pnl=upnl,
        balances_json=json.dumps([b.to_dict() for b in balances], ensure_ascii=False),
        positions_json=json.dumps([p.to_dict() for p in positions], ensure_ascii=False),
        synced_at=now,
    )
    db.add(snap)
    account.last_sync_at = now
    account.last_error = None
    account.status = "ACTIVE"
    db.commit()
    db.refresh(snap)
    return snap


def _local_paper_snapshot_is_stale(db, acct, snap) -> bool:
    """本地模拟盘的快照是否落后于账本（账户现金或持仓有过更新）。

    `confirm-order` 写的是 `simulated_account` / `portfolio_holdings`，而交易页读的是
    `account_snapshots` 的最近一条。没有这个判断，用户刚成交完切到交易页会看到旧权益。
    """
    if acct.broker != "local_paper" or snap is None:
        return snap is None
    from sqlalchemy import func

    from models.trade import PortfolioHolding, SimulatedAccount

    latest = None
    acct_row = db.query(SimulatedAccount).order_by(SimulatedAccount.id.asc()).first()
    if acct_row is not None and acct_row.updated_at is not None:
        latest = acct_row.updated_at
    holding_latest = db.query(func.max(PortfolioHolding.updated_at)).scalar()
    if holding_latest is not None and (latest is None or holding_latest > latest):
        latest = holding_latest
    if latest is None or snap.synced_at is None:
        return False
    return latest > snap.synced_at
