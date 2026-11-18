from sqlalchemy import Column, Integer, String, Float, DateTime
from datetime import datetime
from database import Base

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
    executed_at = Column(DateTime, default=datetime.utcnow)

class PortfolioHolding(Base):
    __tablename__ = "portfolio_holdings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    symbol = Column(String(32), unique=True, index=True, nullable=False)
    quantity = Column(Float, nullable=False)
    avg_cost = Column(Float, nullable=False)
    current_price = Column(Float, default=0.0)
    market_value = Column(Float, default=0.0)
    unrealized_pnl = Column(Float, default=0.0)
    pnl_percent = Column(Float, default=0.0)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
