from fastapi import APIRouter, HTTPException, Body
from typing import Dict, Any, Optional
from backtest.engine import BacktestEngine
from backtest.strategies import get_available_strategies
from data_gateway.gateway import gateway

router = APIRouter(prefix="/api/backtest", tags=["Strategy & Backtest"])

@router.get("/strategies")
def list_strategies():
    """
    List all registered backtest strategies and parameter specifications.
    """
    strats = get_available_strategies()
    return [
        {
            "id": k,
            "name": v["name"],
            "description": v["description"],
            "default_params": v["default_params"]
        }
        for k, v in strats.items()
    ]

@router.post("/run")
def run_backtest(payload: Dict[str, Any] = Body(...)):
    """
    Executes a backtest with gate check, slippage, commission, and multi-metric report.
    """
    symbol = payload.get("symbol", "NVDA").upper().strip()
    strategy_id = payload.get("strategy_id", "3d_multi_factor")
    params = payload.get("params", {})
    initial_capital = float(payload.get("initial_capital", 100000.0))
    period = payload.get("period", "1y")
    commission = float(payload.get("commission", 1.0))
    slippage = float(payload.get("slippage_pct", 0.0005))
    stop_loss = float(payload.get("stop_loss_pct", 0.06)) if payload.get("stop_loss_pct") else None
    take_profit = float(payload.get("take_profit_pct", 0.15)) if payload.get("take_profit_pct") else None

    # Fetch historical bars
    bars = gateway.get_historical_bars(symbol, period=period)
    if not bars:
        raise HTTPException(status_code=400, detail=f"No price bars found for symbol {symbol}")

    result = BacktestEngine.run_backtest(
        symbol=symbol,
        bars=bars,
        strategy_id=strategy_id,
        strategy_params=params,
        initial_capital=initial_capital,
        commission_per_trade=commission,
        slippage_pct=slippage,
        stop_loss_pct=stop_loss,
        take_profit_pct=take_profit
    )

    if not result["success"]:
        raise HTTPException(status_code=422, detail=result.get("gate_error", {}).get("reason", "Gate check failed"))

    return result
