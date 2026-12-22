"""SQLite 2.1 ledger. UNATTRIBUTED is always explicit, never a nullable state.

The strategy reference lives on the order. Fills and cash events are append-only,
including SQLite's REPLACE path, which can otherwise bypass DELETE triggers.
"""

from sqlalchemy import (
    CheckConstraint, Column, DDL, ForeignKey, ForeignKeyConstraint, Index,
    Integer, REAL, Text, UniqueConstraint, event, text,
)

from database import Base

_BOOK = "book_type IN ('SHADOW_VIRTUAL','LOCAL_PAPER','MANUAL_IMPORTED','BROKER_READONLY')"
_ORIGIN = "execution_origin IN ('BACKFILL','REPLAY','FORWARD')"
_ATTRIBUTION = "attribution_status IN ('ATTRIBUTED_STRICT','ATTRIBUTED_DEVIATED','UNATTRIBUTED')"
_SIDE = "side IN ('BUY','SELL')"
_OPTIONS = {"sqlite_strict": True, "info": {"qp21": True}}


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        CheckConstraint(_BOOK),
        CheckConstraint("initial_cash >= 0 AND cash_balance >= 0"),
        CheckConstraint("equity_complete IN (0, 1)"),
        CheckConstraint("live_execution_locked_off = 1"),
        UniqueConstraint("account_id", "book_type"),
        Index("idx_accounts_book", "book_type", "base_currency"),
        _OPTIONS,
    )

    account_id = Column(Text, primary_key=True)
    book_type = Column(Text, nullable=False)
    base_currency = Column(Text, nullable=False)
    initial_cash = Column(REAL, nullable=False)
    cash_balance = Column(REAL, nullable=False)
    equity_complete = Column(Integer, nullable=False, server_default="1")
    live_execution_locked_off = Column(Integer, nullable=False, server_default=text("1"))
    created_at_utc = Column(Text, nullable=False)
    updated_at_utc = Column(Text, nullable=False)


class LedgerOrder(Base):
    __tablename__ = "ledger_orders"
    __table_args__ = (
        ForeignKeyConstraint(["account_id", "book_type"], ["accounts.account_id", "accounts.book_type"]),
        UniqueConstraint("order_id", "account_id", "book_type", "symbol", "side",
                         "execution_origin", "attribution_status"),
        CheckConstraint(_BOOK),
        CheckConstraint(_ORIGIN),
        CheckConstraint(_ATTRIBUTION),
        CheckConstraint(_SIDE),
        CheckConstraint("quantity > 0"),
        CheckConstraint("attribution_status = 'UNATTRIBUTED' OR "
                        "(strategy_snapshot_id IS NOT NULL AND length(trim(strategy_snapshot_id)) > 0)"),
        Index("idx_ledger_orders_account_time", "account_id", "created_at_utc"),
        Index("idx_ledger_orders_strategy", "strategy_snapshot_id", "execution_origin"),
        _OPTIONS,
    )

    order_id = Column(Text, primary_key=True)
    account_id = Column(Text, nullable=False)
    book_type = Column(Text, nullable=False)
    symbol = Column(Text, nullable=False)
    side = Column(Text, nullable=False)
    quantity = Column(REAL, nullable=False)
    order_type = Column(Text, nullable=False)
    execution_origin = Column(Text, nullable=False)
    strategy_snapshot_id = Column(Text)
    attribution_status = Column(Text, nullable=False, server_default="UNATTRIBUTED")
    status = Column(Text, nullable=False)
    bar_close_utc = Column(Text)
    created_at_utc = Column(Text, nullable=False)


class LedgerFill(Base):
    __tablename__ = "ledger_fills"
    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "account_id", "book_type", "symbol", "side", "execution_origin", "attribution_status"],
            ["ledger_orders.order_id", "ledger_orders.account_id", "ledger_orders.book_type",
             "ledger_orders.symbol", "ledger_orders.side", "ledger_orders.execution_origin",
             "ledger_orders.attribution_status"],
        ),
        UniqueConstraint("fill_id", "account_id"),
        CheckConstraint(_BOOK),
        CheckConstraint(_ORIGIN),
        CheckConstraint(_ATTRIBUTION),
        CheckConstraint(_SIDE),
        CheckConstraint("quantity > 0 AND fill_price > 0 AND fee >= 0"),
        Index("idx_ledger_fills_ext_dedupe", "account_id", "external_fill_id",
              unique=True, sqlite_where=text("external_fill_id IS NOT NULL")),
        Index("idx_ledger_fills_order", "order_id"),
        Index("idx_ledger_fills_account_time", "account_id", "filled_at_utc"),
        _OPTIONS,
    )

    fill_id = Column(Text, primary_key=True)
    order_id = Column(Text, nullable=False)
    account_id = Column(Text, ForeignKey("accounts.account_id"), nullable=False)
    book_type = Column(Text, nullable=False)
    external_fill_id = Column(Text)
    symbol = Column(Text, nullable=False)
    side = Column(Text, nullable=False)
    quantity = Column(REAL, nullable=False)
    fill_price = Column(REAL, nullable=False)
    fee = Column(REAL, nullable=False)
    slippage_bps = Column(REAL)
    execution_origin = Column(Text, nullable=False)
    attribution_status = Column(Text, nullable=False, server_default="UNATTRIBUTED")
    filled_at_utc = Column(Text, nullable=False)


class LedgerCashEvent(Base):
    __tablename__ = "ledger_cash_events"
    __table_args__ = (
        ForeignKeyConstraint(["fill_id", "account_id"], ["ledger_fills.fill_id", "ledger_fills.account_id"]),
        CheckConstraint("event_type IN ('INITIAL_DEPOSIT','DEPOSIT','WITHDRAW','TRADE_SETTLEMENT',"
                        "'FEE','DIVIDEND','FX_ADJUST')"),
        CheckConstraint("event_type != 'TRADE_SETTLEMENT' OR fill_id IS NOT NULL"),
        Index("idx_cash_events_account_time", "account_id", "occurred_at_utc"),
        Index("idx_cash_events_fill", "fill_id"),
        _OPTIONS,
    )

    event_id = Column(Text, primary_key=True)
    account_id = Column(Text, ForeignKey("accounts.account_id"), nullable=False)
    fill_id = Column(Text)
    event_type = Column(Text, nullable=False)
    amount = Column(REAL, nullable=False)
    currency = Column(Text, nullable=False)
    occurred_at_utc = Column(Text, nullable=False)
    note = Column(Text)


class PositionLot(Base):
    __tablename__ = "position_lots"
    __table_args__ = (
        CheckConstraint("quantity_open >= 0 AND cost_basis_per_unit >= 0 AND split_factor > 0"),
        Index("idx_lots_account_symbol_time", "account_id", "symbol", "acquired_at_utc"),
        _OPTIONS,
    )

    lot_id = Column(Text, primary_key=True)
    account_id = Column(Text, ForeignKey("accounts.account_id"), nullable=False)
    symbol = Column(Text, nullable=False)
    market = Column(Text, nullable=False)
    quantity_open = Column(REAL, nullable=False)
    cost_basis_per_unit = Column(REAL, nullable=False)
    acquired_at_utc = Column(Text, nullable=False)
    t_plus_one_unlock_date = Column(Text)
    split_factor = Column(REAL, nullable=False, server_default="1")


class EquitySnapshot(Base):
    __tablename__ = "equity_snapshots"
    __table_args__ = (
        CheckConstraint("equity_complete IN (0, 1)"),
        CheckConstraint("json_valid(unvalued_positions_json) AND json_type(unvalued_positions_json) = 'array'"),
        Index("idx_equity_account_time", "account_id", "as_of_utc", unique=True),
        _OPTIONS,
    )

    snapshot_id = Column(Text, primary_key=True)
    account_id = Column(Text, ForeignKey("accounts.account_id"), nullable=False)
    as_of_utc = Column(Text, nullable=False)
    cash_balance = Column(REAL, nullable=False)
    market_value = Column(REAL, nullable=False)
    total_equity = Column(REAL, nullable=False)
    equity_complete = Column(Integer, nullable=False)
    unvalued_positions_json = Column(Text, nullable=False, server_default="[]")


LEDGER_TABLES = tuple(cls.__table__ for cls in (
    Account, LedgerOrder, LedgerFill, LedgerCashEvent, PositionLot, EquitySnapshot,
))
LEDGER_TRIGGERS: dict[str, list[str]] = {}


def _guard(model, action: str, reason: str, condition: str = "", *, timing: str = "BEFORE") -> None:
    table = model.__table__
    when = f" WHEN {condition}" if condition else ""
    sql = (
        f"CREATE TRIGGER IF NOT EXISTS trg_{table.name}_{action.lower()} "
        f"{timing} {action} ON {table.name}{when} BEGIN SELECT RAISE(ABORT, '{reason}'); END"
    )
    LEDGER_TRIGGERS.setdefault(table.name, []).append(sql)
    event.listen(table, "after_create", DDL(sql).execute_if(dialect="sqlite"))


# AFTER lets SQLite report the actual CHECK violation first. The trigger also
# holds if an external connection has disabled CHECK enforcement.
for _action in ("INSERT", "UPDATE"):
    _guard(Account, _action, "LIVE_EXECUTION_LOCKED_OFF", "NEW.live_execution_locked_off IS NOT 1", timing="AFTER")

_guard(LedgerOrder, "UPDATE", "LEDGER_ORDER_PROVENANCE_IMMUTABLE",
       "NEW.attribution_status IS NOT OLD.attribution_status OR "
       "NEW.strategy_snapshot_id IS NOT OLD.strategy_snapshot_id OR "
       "NEW.execution_origin IS NOT OLD.execution_origin")
_guard(LedgerOrder, "INSERT", "LEDGER_ORDER_PROVENANCE_IMMUTABLE",
       "EXISTS (SELECT 1 FROM ledger_orders WHERE order_id = NEW.order_id)")
for _model, _reason in ((LedgerFill, "LEDGER_FILL_IMMUTABLE"), (LedgerCashEvent, "LEDGER_CASH_IMMUTABLE")):
    for _action in ("UPDATE", "DELETE"):
        _guard(_model, _action, _reason)
_guard(LedgerFill, "INSERT", "LEDGER_FILL_IMMUTABLE",
       "EXISTS (SELECT 1 FROM ledger_fills WHERE fill_id = NEW.fill_id OR "
       "(account_id = NEW.account_id AND external_fill_id = NEW.external_fill_id))")
_guard(LedgerCashEvent, "INSERT", "LEDGER_CASH_IMMUTABLE",
       "EXISTS (SELECT 1 FROM ledger_cash_events WHERE event_id = NEW.event_id)")
