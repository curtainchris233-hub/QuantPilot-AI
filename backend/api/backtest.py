from fastapi import APIRouter, HTTPException, Body, Request
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone
from backtest.engine import BacktestEngine
from backtest.strategies import get_available_strategies
from backtest.validator import run_batch_strategy_scan, run_walk_forward_validation
from data_gateway.gateway import gateway
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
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
    Executes a backtest with gate check, slippage, commission, optional cooldown/trailing-stop/partial-TP,
    and institutional metrics (Sharpe, Sortino, Calmar, 95% VaR, CVaR, Drawdown recovery).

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
    cooldown_bars = int(payload.get("cooldown_bars") or 0)
    trailing_stop = float(payload.get("trailing_stop_pct")) if payload.get("trailing_stop_pct") else None
    partial_tp = float(payload.get("partial_tp_pct")) if payload.get("partial_tp_pct") else None
    partial_tp_ratio = float(payload.get("partial_tp_ratio") or 0.5)
    closed_bars_only = bool(payload.get("closed_bars_only", False))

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
        "cooldown_bars": cooldown_bars,
        "trailing_stop_pct": trailing_stop,
        "partial_tp_pct": partial_tp,
        "partial_tp_ratio": partial_tp_ratio,
        "closed_bars_only": closed_bars_only,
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
        cooldown_bars=cooldown_bars,
        trailing_stop_pct=trailing_stop,
        partial_tp_pct=partial_tp,
        partial_tp_ratio=partial_tp_ratio,
        closed_bars_only=closed_bars_only,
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


@router.post("/walk-forward")
def api_walk_forward(payload: Dict[str, Any] = Body(...)):
    """Run rolling Walk-Forward In-Sample -> Out-of-Sample validation to detect overfitting."""
    symbol = str(payload.get("symbol", "")).upper().strip()
    if not symbol:
        raise HTTPException(status_code=400, detail={"code": "MISSING_SYMBOL", "message": "请选择验证标的。"})

    strategy_id = str(payload.get("strategy_id") or "chanlun_structure")
    period = str(payload.get("period") or "2y")
    n_splits = int(payload.get("n_splits") or 3)
    stop_loss = float(payload.get("stop_loss_pct")) if payload.get("stop_loss_pct") else 0.06
    take_profit = float(payload.get("take_profit_pct")) if payload.get("take_profit_pct") else 0.15
    cooldown_bars = int(payload.get("cooldown_bars") or 0)
    trailing_stop = float(payload.get("trailing_stop_pct")) if payload.get("trailing_stop_pct") else None
    partial_tp = float(payload.get("partial_tp_pct")) if payload.get("partial_tp_pct") else None

    bars = gateway.get_historical_bars(symbol, period=period)
    if not bars:
        raise HTTPException(
            status_code=400,
            detail={"code": "NO_BARS", "message": f"未取得 {symbol} 的历史行情，无法执行样本外检验。"},
        )

    res = run_walk_forward_validation(
        symbol=symbol,
        bars=bars,
        strategy_id=strategy_id,
        strategy_params=payload.get("params") or {},
        initial_capital=float(payload.get("initial_capital") or 100000.0),
        commission_per_trade=float(payload.get("commission") or 1.0),
        slippage_pct=float(payload.get("slippage_pct") or 0.0005),
        stop_loss_pct=stop_loss,
        take_profit_pct=take_profit,
        cooldown_bars=cooldown_bars,
        trailing_stop_pct=trailing_stop,
        partial_tp_pct=partial_tp,
        n_splits=n_splits,
    )
    res["period"] = period
    res["completed_at"] = datetime.now(timezone.utc).isoformat()
    return res


@router.post("/batch-validate")
def api_batch_validate(request: Request, payload: Dict[str, Any] = Body(...)):
    """Batch-run a strategy across multiple symbols and compute Ledoit-Wolf Risk-Parity portfolio weights."""
    raw_symbols = payload.get("symbols")
    symbols: List[str] = []
    if isinstance(raw_symbols, str):
        symbols = [x.strip().upper() for x in raw_symbols.replace("，", ",").split(",") if x.strip()]
    elif isinstance(raw_symbols, list):
        symbols = [str(x).strip().upper() for x in raw_symbols if str(x).strip()]

    if not symbols:
        if request.state.can_access_private_data:
            from intelligence.workbench_service import get_watchlist

            symbols = [item["canonical_symbol"] for item in get_watchlist()["items"]][:8]
        else:
            symbols = settings.DEFAULT_UNIVERSE[:8]

    cleaned_symbols: List[str] = []
    for sym in symbols[:10]:
        try:
            cleaned_symbols.append(resolve_symbol_identity(sym)["canonical"])
        except InvalidSymbolError:
            continue

    cleaned_symbols = list(dict.fromkeys(cleaned_symbols))
    if not cleaned_symbols:
        raise HTTPException(status_code=400, detail={"code": "NO_SYMBOLS", "message": "未提供有效标的代码列表。"})

    strategy_id = str(payload.get("strategy_id") or "chanlun_structure")
    period = str(payload.get("period") or "1y")
    stop_loss = float(payload.get("stop_loss_pct")) if payload.get("stop_loss_pct") else 0.06
    take_profit = float(payload.get("take_profit_pct")) if payload.get("take_profit_pct") else 0.15
    cooldown_bars = int(payload.get("cooldown_bars") or 0)
    trailing_stop = float(payload.get("trailing_stop_pct")) if payload.get("trailing_stop_pct") else None
    partial_tp = float(payload.get("partial_tp_pct")) if payload.get("partial_tp_pct") else None

    symbol_bars: Dict[str, List[Dict[str, Any]]] = {}
    for sym in cleaned_symbols:
        try:
            symbol_bars[sym] = gateway.get_historical_bars(sym, period=period) or []
        except Exception:
            symbol_bars[sym] = []

    res = run_batch_strategy_scan(
        symbol_bars=symbol_bars,
        strategy_id=strategy_id,
        strategy_params=payload.get("params") or {},
        initial_capital=float(payload.get("initial_capital") or 100000.0),
        commission_per_trade=float(payload.get("commission") or 1.0),
        slippage_pct=float(payload.get("slippage_pct") or 0.0005),
        stop_loss_pct=stop_loss,
        take_profit_pct=take_profit,
        cooldown_bars=cooldown_bars,
        trailing_stop_pct=trailing_stop,
        partial_tp_pct=partial_tp,
    )
    res["period"] = period
    res["completed_at"] = datetime.now(timezone.utc).isoformat()
    return res
