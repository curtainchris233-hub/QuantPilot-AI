from fastapi import APIRouter, HTTPException, Body
from typing import Dict, Any, Optional
from datetime import datetime, timezone
from backtest.engine import BacktestEngine
from backtest.strategies import get_available_strategies
from data_gateway.gateway import gateway
from config import settings

router = APIRouter(prefix="/api/backtest", tags=["Strategy & Backtest"])

MAX_PERIOD = "5y"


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
            "default_params": v["default_params"],
        }
        for k, v in strats.items()
    ]


@router.post("/run")
def run_backtest(payload: Dict[str, Any] = Body(...)):
    """
    Executes a backtest with gate check, slippage, commission, and multi-metric report.

    The response always echoes the exact parameters used (`request`) so the UI can
    bind a result to its parameter snapshot instead of to the current form state.
    """
    symbol = str(payload.get("symbol", "")).upper().strip()
    if not symbol:
        raise HTTPException(status_code=400, detail={"code": "MISSING_SYMBOL", "message": "请选择回测标的。"})

    strategy_id = payload.get("strategy_id", "3d_multi_factor")
    params = payload.get("params", {}) or {}
    initial_capital = float(payload.get("initial_capital", 100000.0))
    period = payload.get("period", "1y")
    commission = float(payload.get("commission", 1.0))
    slippage = float(payload.get("slippage_pct", 0.0005))
    stop_loss = float(payload.get("stop_loss_pct")) if payload.get("stop_loss_pct") else None
    take_profit = float(payload.get("take_profit_pct")) if payload.get("take_profit_pct") else None

    if initial_capital <= 0:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_CAPITAL", "message": "初始资金必须大于 0。"},
        )

    request_snapshot = {
        "symbol": symbol,
        "strategy_id": strategy_id,
        "params": params,
        "initial_capital": initial_capital,
        "period": period,
        "commission": commission,
        "slippage_pct": slippage,
        "stop_loss_pct": stop_loss,
        "take_profit_pct": take_profit,
        "requested_at": datetime.now(timezone.utc).isoformat(),
    }

    # Fetch historical bars
    bars = gateway.get_historical_bars(symbol, period=period)
    if not bars:
        raise HTTPException(
            status_code=400,
            detail={"code": "NO_BARS", "message": f"未取得 {symbol} 的历史行情，无法回测。"},
        )

    # Benchmark: only real index bars are used for a real benchmark label.
    from runtime_config import get_runtime_config
    benchmark_symbol = str(get_runtime_config().get("benchmark") or settings.DEFAULT_BENCHMARK).upper()
    benchmark_bars = []
    benchmark_error = None
    if symbol != benchmark_symbol:
        try:
            benchmark_bars = gateway.get_historical_bars(benchmark_symbol, period=period)
        except Exception as e:  # pragma: no cover - upstream failure
            benchmark_error = str(e)
            benchmark_bars = []
    if not benchmark_bars:
        benchmark_error = benchmark_error or "指数基准行情不可用"

    result = BacktestEngine.run_backtest(
        symbol=symbol,
        bars=bars,
        strategy_id=strategy_id,
        strategy_params=params,
        initial_capital=initial_capital,
        commission_per_trade=commission,
        slippage_pct=slippage,
        stop_loss_pct=stop_loss,
        take_profit_pct=take_profit,
        benchmark_bars=benchmark_bars,
        benchmark_symbol=benchmark_symbol if benchmark_bars else None,
    )

    if not result["success"]:
        gate = result.get("gate_error", {}) or {}
        raise HTTPException(
            status_code=422,
            detail={
                "code": "GATE_FAILED",
                "message": gate.get("reason", "回测前置校验未通过"),
                "gate": gate,
            },
        )

    result["request"] = request_snapshot
    result["benchmark_error"] = benchmark_error
    result["completed_at"] = datetime.now(timezone.utc).isoformat()
    return result
