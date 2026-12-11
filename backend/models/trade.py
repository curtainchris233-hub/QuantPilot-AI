from sqlalchemy import Column, Integer, String, Float, DateTime, Boolean
from datetime import datetime
from database import Base


class SimulatedAccount(Base):
    """DEPRECATED / READ-ONLY (S3-C1): legacy single-row simulated brokerage account.

    The current simulated portfolio is the deployment virtual ledger
    (`engine_deployments/engine_virtual_positions/engine_virtual_orders`,
    aggregated by `services.deployment_ledger`). This table is kept as historical
    read-only data for old journals/reports; report generators must not treat it as
    the primary account and must not write to it. Do not delete historical rows.
    """

    __tablename__ = "simulated_account"

    id = Column(Integer, primary_key=True, autoincrement=True)
    base_currency = Column(String(8), default="USD", nullable=False)
    starting_cash = Column(Float, default=100000.0, nullable=False)
    cash = Column(Float, default=100000.0, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class SimulatedOrder(Base):
    __tablename__ = "simulated_orders"

    id = Column(Integer, primary_key=True, autoincrement=True)
    plan_id = Column(Integer, nullable=True)
    symbol = Column(String(32), index=True, nullable=False)
    side = Column(String(16), nullable=False)  # BUY, SELL
    order_type = Column(String(16), default="LIMIT")  # LIMIT, MARKET, STOP
    quantity = Column(Float, nullable=False)
    price = Column(Float, nullable=False)
    filled_price = Column(Float, nullable=True)
    status = Column(String(32), default="FILLED")  # PENDING, FILLED, REJECTED, CANCELLED
    commission = Column(Float, default=0.0)
    slippage = Column(Float, default=0.0)
    notional = Column(Float, default=0.0)
    cash_after = Column(Float, nullable=True)
    currency = Column(String(16), nullable=True)
    entry_fx_json = Column(String(255), nullable=True)
    idempotency_key = Column(String(96), unique=True, nullable=True)
    note = Column(String(255), nullable=True)
    executed_at = Column(DateTime, default=datetime.utcnow)


class PortfolioHolding(Base):
    """DEPRECATED / READ-ONLY (S3-C1): legacy holding rows for the legacy SimulatedAccount.

    Current reports read `engine_virtual_positions` via `services.deployment_ledger`;
    this table is historical only and must not be used as the live portfolio book.
    """

    __tablename__ = "portfolio_holdings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(32), unique=True, index=True, nullable=False)
    currency = Column(String(16), nullable=True)
    entry_fx_json = Column(String(255), nullable=True)
    quantity = Column(Float, nullable=False)
    avg_cost = Column(Float, nullable=False)
    current_price = Column(Float, default=0.0)
    market_value = Column(Float, default=0.0)
    unrealized_pnl = Column(Float, default=0.0)
    pnl_percent = Column(Float, default=0.0)
    price_updated_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
