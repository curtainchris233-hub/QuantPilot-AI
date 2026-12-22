"""Post completed executions, never place orders or simulate fills here.

Prices, fees and slippage come from the upstream execution record. Opening cash
is counted once, in accounts.initial_cash. Cash events are subsequent deltas.
"""

from datetime import datetime, timezone
from decimal import Decimal
from math import isfinite
from typing import Iterable
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import Engine, literal_column, select
from sqlalchemy.engine import Connection

from backtest.execution_model import resolve_market_execution_spec
from models.v2_ledger import Account, LedgerCashEvent, LedgerFill, LedgerOrder, PositionLot
from services.market_calendar import BJT, next_session

_accounts = Account.__table__
_orders = LedgerOrder.__table__
_fills = LedgerFill.__table__
_lots = PositionLot.__table__


class CrossBookAggregationError(HTTPException):
    def __init__(self) -> None:
        super().__init__(status_code=400, detail={
            "code": "CROSS_BOOK_AGGREGATION_FORBIDDEN",
            "message": "不同类型账本的现金、持仓和净值不能合并计算。",
        })


def aggregate_cash_balance(engine: Engine, account_ids: Iterable[str]) -> Decimal:
    ids = set(account_ids)
    with engine.connect() as conn:
        rows = conn.execute(select(_accounts).where(Account.account_id.in_(ids))).all()
    if len({row.book_type for row in rows}) > 1:
        raise CrossBookAggregationError()
    if not ids or len(rows) != len(ids):
        raise ValueError("请指定有效账户")
    if len({row.base_currency for row in rows}) != 1:
        raise ValueError("不能直接合计不同币种的现金")
    return sum((Decimal(str(row.cash_balance)) for row in rows), Decimal(0))


def select_forward_shadow_fills(
    engine: Engine, *, strategy_snapshot_id: str | None = None, account_id: str | None = None,
) -> list[dict]:
    """Only strict, forward shadow evidence can feed Stage 11 or strategy mortality."""
    stmt = (
        select(_fills, LedgerOrder.strategy_snapshot_id)
        .select_from(_fills.join(_orders).join(_accounts, LedgerFill.account_id == Account.account_id))
        .where(
            Account.book_type == "SHADOW_VIRTUAL",
            LedgerFill.book_type == Account.book_type,
            LedgerFill.execution_origin == "FORWARD",
            LedgerFill.attribution_status == "ATTRIBUTED_STRICT",
            LedgerOrder.strategy_snapshot_id.is_not(None),
        )
        .order_by(LedgerFill.filled_at_utc, LedgerFill.fill_id)
    )
    if strategy_snapshot_id is not None:
        stmt = stmt.where(LedgerOrder.strategy_snapshot_id == strategy_snapshot_id)
    if account_id is not None:
        stmt = stmt.where(LedgerFill.account_id == account_id)
    with engine.connect() as conn:
        return [dict(row) for row in conn.execute(stmt).mappings()]


def _utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        raise ValueError("成交和收盘时间必须包含时区")
    return dt.astimezone(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat(timespec="microseconds").replace("+00:00", "Z")


def _consume_lots(conn: Connection, account_id: str, symbol: str, quantity: Decimal, dt: datetime) -> None:
    day = dt.astimezone(BJT).date().isoformat()
    lots = conn.execute(
        select(_lots).where(
            PositionLot.account_id == account_id, PositionLot.symbol == symbol,
            PositionLot.quantity_open > 0,
            PositionLot.t_plus_one_unlock_date.is_(None) | (PositionLot.t_plus_one_unlock_date <= day),
        ).order_by(PositionLot.acquired_at_utc, literal_column("rowid"))
    ).all()
    for lot in lots:
        available = Decimal(str(lot.quantity_open))
        used = min(quantity, available)
        conn.execute(_lots.update().where(PositionLot.lot_id == lot.lot_id)
                     .values(quantity_open=float(available - used)))
        quantity -= used
        if not quantity:
            return
    raise ValueError("可卖持仓不足或尚未到解锁日")


def record_fill(
    engine: Engine, *, account_id: str, symbol: str, side: str, quantity: float,
    fill_price: float, fee: float, filled_at_utc: str, execution_origin: str,
    attribution_status: str = "UNATTRIBUTED", strategy_snapshot_id: str | None = None,
    external_fill_id: str | None = None, order_type: str = "MARKET",
    bar_close_utc: str | None = None, slippage_bps: float | None = None,
    required_book_type: str | None = None,
) -> str:
    """Post one completed order atomically. An identical account-scoped replay returns its fill ID."""
    symbol, side = symbol.strip().upper(), side.strip().upper()
    if not symbol or side not in ("BUY", "SELL"):
        raise ValueError("缺少证券代码或买卖方向有误")
    if (not all(map(isfinite, (quantity, fill_price, fee))) or quantity <= 0 or fill_price <= 0
            or fee < 0 or (slippage_bps is not None and not isfinite(slippage_bps))):
        raise ValueError("成交数量、价格或费用无效")
    dt = _utc(filled_at_utc)
    filled = _iso(dt)
    bar_close = _iso(_utc(bar_close_utc)) if bar_close_utc is not None else None
    if bar_close and bar_close > filled:
        raise ValueError("成交时间早于信号收盘时间")
    spec = resolve_market_execution_spec(symbol)
    qty, price, cost = (Decimal(str(x)) for x in (quantity, fill_price, fee))
    settlement = qty * price * (-1 if side == "BUY" else 1)
    unlock = None
    if spec.t_plus_one and side == "BUY":
        unlock = next_session(spec.market, dt.astimezone(BJT).date())
        if unlock is None:
            raise ValueError("无法确定下一交易日，不能登记本次买入的解锁日期")

    if engine.dialect.name != "sqlite":
        raise ValueError("2.1 账本仅支持本地 SQLite")
    with engine.begin() as conn:
        # Serialize the read of available cash/lots with the subsequent writes.
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        account = conn.execute(select(_accounts).where(Account.account_id == account_id)).one()
        if required_book_type is not None and account.book_type != required_book_type:
            raise ValueError("账户类型与指定账本不符")
        if account.live_execution_locked_off != 1 or spec.currency != account.base_currency:
            raise ValueError("账户实盘锁异常或成交币种与账户不符")
        common = dict(account_id=account_id, book_type=account.book_type, symbol=symbol,
                      side=side, quantity=quantity, execution_origin=execution_origin,
                      attribution_status=attribution_status)
        fill = dict(**common, external_fill_id=external_fill_id, filled_at_utc=filled,
                    fill_price=fill_price, fee=fee, slippage_bps=slippage_bps)
        order = dict(strategy_snapshot_id=strategy_snapshot_id, order_type=order_type, bar_close_utc=bar_close)
        if external_fill_id is not None:
            prior = conn.execute(
                select(_fills, LedgerOrder.strategy_snapshot_id, LedgerOrder.order_type, LedgerOrder.bar_close_utc)
                .select_from(_fills.join(_orders))
                .where(LedgerFill.account_id == account_id, LedgerFill.external_fill_id == external_fill_id)
            ).mappings().first()
            if prior:
                if any(prior[k] != v for k, v in (fill | order).items()):
                    raise ValueError("外部成交编号已存在且内容不一致")
                return prior["fill_id"]

        latest = conn.scalar(select(LedgerFill.filled_at_utc).where(
            LedgerFill.account_id == account_id, LedgerFill.symbol == symbol,
        ).order_by(LedgerFill.filled_at_utc.desc()).limit(1))
        if latest and _utc(latest) > dt:
            raise ValueError("同一证券的成交须按时间顺序入账")
        balance = Decimal(str(account.cash_balance)) + settlement - cost
        if balance < 0 or not isfinite(float(balance)):
            raise ValueError("账户现金不足或金额无效")

        order_id, fill_id = uuid4().hex, uuid4().hex
        conn.execute(_orders.insert().values(**common, **order, order_id=order_id, status="FILLED",
                                             created_at_utc=filled))
        conn.execute(_fills.insert().values(**fill, fill_id=fill_id, order_id=order_id))
        for kind, amount in (("TRADE_SETTLEMENT", settlement), ("FEE", -cost)):
            if amount:
                conn.execute(LedgerCashEvent.__table__.insert().values(
                    event_id=uuid4().hex, account_id=account_id, fill_id=fill_id,
                    event_type=kind, amount=float(amount), currency=account.base_currency, occurred_at_utc=filled,
                ))
        if side == "BUY":
            conn.execute(_lots.insert().values(
                lot_id=uuid4().hex, account_id=account_id, symbol=symbol, market=spec.market,
                quantity_open=quantity, cost_basis_per_unit=float(price + cost / qty),
                acquired_at_utc=filled, t_plus_one_unlock_date=unlock.isoformat() if unlock else None,
            ))
        else:
            _consume_lots(conn, account_id, symbol, qty, dt)
        conn.execute(_accounts.update().where(Account.account_id == account_id)
                     .values(cash_balance=float(balance), updated_at_utc=filled))
        return fill_id
