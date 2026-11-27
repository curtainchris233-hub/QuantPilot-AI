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


@router.post("/cash-parking")
def api_cash_parking_backtest(payload: Dict[str, Any] = Body(...)):
    """Run zero-lookahead Core-Satellite SMA200 Dynamic Cash-Parking (`single` or `rotation`)."""
    from backtest.cash_parking import default_parking_symbol_for_market, run_cash_parking_backtest

    mode = str(payload.get("mode") or "single").strip().lower()
    if mode not in ("single", "rotation"):
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_MODE", "message": "停泊模式必须为 single 或 rotation。"},
        )

    period = str(payload.get("period") or "2y").strip()
    initial_capital = float(payload.get("initial_capital") or 100000.0)
    if initial_capital <= 0:
        raise HTTPException(status_code=400, detail={"code": "INVALID_CAPITAL", "message": "初始资金必须大于 0。"})

    sma_window = int(payload.get("sma_window") or 200)
    rf_annual = float(payload.get("risk_free_annual_pct") or 0.0)
    commission = float(payload.get("commission") or 1.0)
    slippage = float(payload.get("slippage_pct") or 0.0005)
    stop_loss = float(payload.get("stop_loss_pct")) if payload.get("stop_loss_pct") else 0.06
    take_profit = float(payload.get("take_profit_pct")) if payload.get("take_profit_pct") else 0.15
    cooldown_bars = int(payload.get("cooldown_bars") or 0)
    trailing_stop = float(payload.get("trailing_stop_pct")) if payload.get("trailing_stop_pct") else None
    partial_tp = float(payload.get("partial_tp_pct")) if payload.get("partial_tp_pct") else None
    closed_bars_only = bool(payload.get("closed_bars_only", False))

    parking_fetch_period = "5y" if period in ("2y", "3y", "5y") else "2y"

    if mode == "rotation":
        raw_sats = payload.get("satellite_symbols") or []
        if isinstance(raw_sats, str):
            sats = [s.strip().upper() for s in raw_sats.replace("，", ",").split(",") if s.strip()]
        elif isinstance(raw_sats, list):
            sats = [str(s).strip().upper() for s in raw_sats if str(s).strip()]
        else:
            sats = []
        cleaned_sats: List[str] = []
        for sym in sats[:10]:
            try:
                cleaned_sats.append(resolve_symbol_identity(sym)["canonical"])
            except InvalidSymbolError:
                continue
        cleaned_sats = list(dict.fromkeys(cleaned_sats))
        if not cleaned_sats:
            raise HTTPException(
                status_code=400,
                detail={"code": "NO_SATELLITES", "message": "请至少提供 1 只有效的卫星轮动标的。"},
            )
        park_sym_raw = str(payload.get("parking_symbol") or "").strip().upper()
        park_sym = (
            resolve_symbol_identity(park_sym_raw)["canonical"]
            if park_sym_raw
            else default_parking_symbol_for_market(cleaned_sats[0])
        )
        sat_map: Dict[str, List[Dict[str, Any]]] = {}
        for sym in cleaned_sats:
            try:
                sat_map[sym] = gateway.get_historical_bars(sym, period=period) or []
            except Exception:
                sat_map[sym] = []
        try:
            p_bars = gateway.get_historical_bars(park_sym, period=parking_fetch_period) or []
        except Exception:
            p_bars = []

        try:
            res = run_cash_parking_backtest(
                mode="rotation",
                satellite_bars_map=sat_map,
                parking_symbol=park_sym,
                parking_bars=p_bars,
                sma_window=sma_window,
                top_k=int(payload.get("top_k") or 2),
                rebalance_days=int(payload.get("rebalance_days") or 10),
                risk_free_annual_pct=rf_annual,
                initial_capital=initial_capital,
                commission_per_trade=commission,
                slippage_pct=slippage,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"code": "INVALID_PARAM", "message": str(exc)})
    else:
        sym_raw = str(payload.get("symbol") or "").strip().upper()
        if not sym_raw:
            raise HTTPException(status_code=400, detail={"code": "MISSING_SYMBOL", "message": "请选择卫星回测标的。"})
        try:
            symbol = resolve_symbol_identity(sym_raw)["canonical"]
        except InvalidSymbolError as exc:
            raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": str(exc)})

        park_sym_raw = str(payload.get("parking_symbol") or "").strip().upper()
        try:
            park_sym = (
                resolve_symbol_identity(park_sym_raw)["canonical"]
                if park_sym_raw
                else default_parking_symbol_for_market(symbol)
            )
        except InvalidSymbolError as exc:
            raise HTTPException(status_code=400, detail={"code": "INVALID_PARKING_SYMBOL", "message": str(exc)})

        sat_bars = gateway.get_historical_bars(symbol, period=period) or []
        if not sat_bars:
            raise HTTPException(
                status_code=400,
                detail={"code": "NO_BARS", "message": f"未取得 {symbol} 的历史行情，无法执行底仓停泊回测。"},
            )
        try:
            p_bars = gateway.get_historical_bars(park_sym, period=parking_fetch_period) or []
        except Exception:
            p_bars = []

        try:
            res = run_cash_parking_backtest(
                mode="single",
                symbol=symbol,
                bars=sat_bars,
                parking_symbol=park_sym,
                parking_bars=p_bars,
                strategy_id=str(payload.get("strategy_id") or "chanlun_structure"),
                strategy_params=payload.get("params") or {},
                sma_window=sma_window,
                risk_free_annual_pct=rf_annual,
                initial_capital=initial_capital,
                commission_per_trade=commission,
                slippage_pct=slippage,
                stop_loss_pct=stop_loss,
                take_profit_pct=take_profit,
                cooldown_bars=cooldown_bars,
                trailing_stop_pct=trailing_stop,
                partial_tp_pct=partial_tp,
                closed_bars_only=closed_bars_only,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"code": "INVALID_PARAM", "message": str(exc)})

    if not res.get("success"):
        gate = res.get("gate_error") or {}
        raise HTTPException(
            status_code=422,
            detail={"code": "GATE_FAILED", "message": gate.get("reason", "底仓停泊前置校验未通过"), "gate": gate},
        )
    res["period"] = period
    res["completed_at"] = datetime.now(timezone.utc).isoformat()
    return res


@router.post("/param-heatmap")
def api_param_heatmap(payload: Dict[str, Any] = Body(...)):
    """Run bounded 2D parameter plateau scan (`<= 81` cells) with anti-overfit spike detection."""
    from backtest.robustness import run_2d_param_heatmap

    sym_raw = str(payload.get("symbol") or "").strip().upper()
    if not sym_raw:
        raise HTTPException(status_code=400, detail={"code": "MISSING_SYMBOL", "message": "请选择回测标的。"})
    try:
        symbol = resolve_symbol_identity(sym_raw)["canonical"]
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": str(exc)})

    period = str(payload.get("period") or "2y").strip()
    bars = gateway.get_historical_bars(symbol, period=period) or []
    if not bars:
        raise HTTPException(
            status_code=400,
            detail={"code": "NO_BARS", "message": f"未取得 {symbol} 的历史行情，无法生成参数高原热力图。"},
        )

    try:
        res = run_2d_param_heatmap(
            symbol=symbol,
            bars=bars,
            strategy_id=str(payload.get("strategy_id") or "ma_trend_cross"),
            base_params=payload.get("params") or {},
            x_param=payload.get("x_param"),
            x_values=payload.get("x_values"),
            y_param=payload.get("y_param"),
            y_values=payload.get("y_values"),
            initial_capital=float(payload.get("initial_capital") or 100000.0),
            commission_per_trade=float(payload.get("commission") or 1.0),
            slippage_pct=float(payload.get("slippage_pct") or 0.0005),
            stop_loss_pct=float(payload.get("stop_loss_pct")) if payload.get("stop_loss_pct") else 0.06,
            take_profit_pct=float(payload.get("take_profit_pct")) if payload.get("take_profit_pct") else 0.15,
            cooldown_bars=int(payload.get("cooldown_bars") or 0),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_GRID", "message": str(exc)})

    res["period"] = period
    res["completed_at"] = datetime.now(timezone.utc).isoformat()
    return res


@router.post("/monte-carlo")
def api_monte_carlo(payload: Dict[str, Any] = Body(...)):
    """Run vectorized Monte Carlo trade-order, slippage & missed-trade stress test (`50..2000` sims)."""
    from backtest.robustness import run_monte_carlo_stress

    initial_capital = float(payload.get("initial_capital") or 100000.0)
    trades = payload.get("trades")
    symbol = str(payload.get("symbol") or "").strip().upper()
    strategy_id = str(payload.get("strategy_id") or "chanlun_structure")

    if not isinstance(trades, list):
        if not symbol:
            raise HTTPException(
                status_code=400,
                detail={"code": "MISSING_INPUT", "message": "请传入成交列表 trades 或指定回测标的 symbol。"},
            )
        try:
            symbol = resolve_symbol_identity(symbol)["canonical"]
        except InvalidSymbolError as exc:
            raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": str(exc)})
        period = str(payload.get("period") or "2y").strip()
        bars = gateway.get_historical_bars(symbol, period=period) or []
        if not bars:
            raise HTTPException(status_code=400, detail={"code": "NO_BARS", "message": f"未取得 {symbol} 历史行情。"})
        bt = BacktestEngine.run_backtest(
            symbol=symbol,
            bars=bars,
            strategy_id=strategy_id,
            strategy_params=payload.get("params") or {},
            initial_capital=initial_capital,
            commission_per_trade=float(payload.get("commission") or 1.0),
            slippage_pct=float(payload.get("slippage_pct") or 0.0005),
            stop_loss_pct=float(payload.get("stop_loss_pct")) if payload.get("stop_loss_pct") else 0.06,
            take_profit_pct=float(payload.get("take_profit_pct")) if payload.get("take_profit_pct") else 0.15,
            cooldown_bars=int(payload.get("cooldown_bars") or 0),
        )
        if not bt.get("success"):
            gate = bt.get("gate_error") or {}
            raise HTTPException(status_code=422, detail={"code": "GATE_FAILED", "message": gate.get("reason", "回测未通过")})
        trades = bt["trades"]

    try:
        res = run_monte_carlo_stress(
            trades=trades,
            initial_capital=initial_capital,
            n_sims=int(payload.get("n_sims") or 600),
            slippage_shock_bps=float(payload.get("slippage_shock_bps") if payload.get("slippage_shock_bps") is not None else 10.0),
            skip_prob=float(payload.get("skip_prob") if payload.get("skip_prob") is not None else 0.05),
            dd_threshold_pct=float(payload.get("dd_threshold_pct") or 20.0),
            seed=int(payload.get("seed") or 42),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_MONTE_CARLO_PARAMS", "message": str(exc)})

    res["symbol"] = symbol or None
    res["strategy_id"] = strategy_id
    res["completed_at"] = datetime.now(timezone.utc).isoformat()
    return res
