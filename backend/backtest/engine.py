import logging
from typing import Dict, Any, List, Optional
import pandas as pd
import numpy as np
from backtest.gate import BacktestGate, GateCheckResult
from backtest.strategies import get_available_strategies, BaseStrategy
from backtest.metrics import BacktestMetricsCalculator

logger = logging.getLogger(__name__)


class BacktestEngine:
    """
    Simulates trading orders, equity curves, transaction fees, and slippage.
    Enforces strict Gate checks beforehand.

    Benchmark honesty rule: the benchmark line is only labelled SPY when real
    SPY bars covering the backtest window were supplied. Otherwise the engine
    either falls back to the traded symbol's buy & hold (clearly labelled) or
    reports the benchmark as unavailable. It never labels a stock buy & hold as
    SPY.
    """

    @classmethod
    def run_backtest(
        cls,
        symbol: str,
        bars: List[Dict[str, Any]],
        strategy_id: str = "3d_multi_factor",
        strategy_params: Optional[Dict[str, Any]] = None,
        initial_capital: float = 100000.0,
        commission_per_trade: float = 1.0,
        slippage_pct: float = 0.0005,  # 0.05%
        stop_loss_pct: Optional[float] = 0.06,  # 6% stop loss
        take_profit_pct: Optional[float] = 0.15,  # 15% take profit
        benchmark_bars: Optional[List[Dict[str, Any]]] = None,
        benchmark_symbol: Optional[str] = None,
    ) -> Dict[str, Any]:

        # 1. Gate Check
        gate_res = BacktestGate.validate(symbol, bars, initial_capital, strategy_id)
        if not gate_res.passed:
            return {
                "success": False,
                "gate_error": gate_res.to_dict(),
                "metrics": None,
                "equity_curve": [],
                "trades": [],
            }

        # 2. Strategy instantiation
        available = get_available_strategies()
        strat_meta = available.get(strategy_id, available["3d_multi_factor"])
        strat_cls = strat_meta["class"]
        params = {**strat_meta["default_params"], **(strategy_params or {})}
        strategy: BaseStrategy = strat_cls(**params)

        df = pd.DataFrame(bars)
        df["date"] = pd.to_datetime(df["date"])
        df.sort_values("date", inplace=True)
        df.reset_index(drop=True, inplace=True)

        signals = strategy.generate_signals(df)

        # 3. Bar-by-bar execution loop
        cash = float(initial_capital)
        shares = 0.0
        entry_price = 0.0
        entry_date = None
        trades: List[Dict[str, Any]] = []
        equity_series: List[Dict[str, Any]] = []

        initial_price = float(df.iloc[0]["close"])

        # --- Benchmark preparation -------------------------------------------------
        # Map date -> close for the benchmark series, aligned to the backtest
        # trading dates only. No forward fill across missing dates: a missing
        # benchmark date simply leaves that bar without a benchmark value.
        bench_by_date: Dict[str, float] = {}
        if benchmark_bars:
            for b in benchmark_bars:
                try:
                    bench_by_date[str(b["date"])[:10]] = float(b["close"])
                except (KeyError, TypeError, ValueError):
                    continue

        bench_dates = [d for d in (str(x)[:10] for x in df["date"]) if d in bench_by_date]
        benchmark_available = len(bench_dates) >= max(2, int(len(df) * 0.6))
        benchmark_source = "NONE"
        benchmark_label = None

        if benchmark_available and benchmark_symbol:
            benchmark_source = "INDEX_BARS"
            benchmark_label = benchmark_symbol.upper()
            bench_initial = bench_by_date[bench_dates[0]]
        else:
            benchmark_source = "BUY_AND_HOLD_SELF"
            benchmark_label = symbol

        for i in range(len(df)):
            row = df.iloc[i]
            cur_date = row["date"].strftime("%Y-%m-%d")
            close_p = float(row["close"])
            sig = signals.iloc[i] if i < len(signals) else 0

            # Position value and stop loss / take profit checks
            if shares > 0:
                current_unrealized_pct = (close_p - entry_price) / entry_price

                if stop_loss_pct and current_unrealized_pct <= -stop_loss_pct:
                    sig = -1  # force sell on stop loss
                elif take_profit_pct and current_unrealized_pct >= take_profit_pct:
                    sig = -1  # force sell on take profit

            # BUY signal
            if sig == 1 and shares == 0 and cash > 0:
                fill_price = close_p * (1.0 + slippage_pct)
                target_alloc = cash * 0.95
                qty = int(target_alloc / fill_price)
                if qty > 0:
                    trade_cost = qty * fill_price
                    fee = commission_per_trade
                    cash -= (trade_cost + fee)
                    shares = float(qty)
                    entry_price = fill_price
                    entry_date = cur_date
                    trades.append(
                        {
                            "symbol": symbol,
                            "action": "BUY",
                            "date": cur_date,
                            "price": round(fill_price, 2),
                            "shares": int(shares),
                            "amount": round(trade_cost, 2),
                            "commission": round(fee, 2),
                            "slippage": round(close_p * slippage_pct * qty, 2),
                            "cash_after": round(cash, 2),
                            "pnl": None,
                            "pnl_pct": None,
                        }
                    )

            # SELL signal
            elif sig == -1 and shares > 0:
                fill_price = close_p * (1.0 - slippage_pct)
                revenue = shares * fill_price
                fee = commission_per_trade
                pnl = revenue - (shares * entry_price) - (fee * 2)
                pnl_pct = (pnl / (shares * entry_price)) * 100.0

                cash += (revenue - fee)
                trades.append(
                    {
                        "symbol": symbol,
                        "action": "SELL",
                        "side": "BUY_SELL",
                        "date": cur_date,
                        "entry_date": entry_date,
                        "exit_date": cur_date,
                        "entry_price": round(entry_price, 2),
                        "exit_price": round(fill_price, 2),
                        "price": round(fill_price, 2),
                        "shares": int(shares),
                        "amount": round(revenue, 2),
                        "pnl": round(pnl, 2),
                        "pnl_pct": round(pnl_pct, 2),
                        "commission": round(commission_per_trade * 2, 2),
                        "slippage": round((entry_price * slippage_pct + fill_price * slippage_pct) * shares, 2),
                        "cash_after": round(cash, 2),
                    }
                )
                shares = 0.0
                entry_price = 0.0

            # Track end-of-bar portfolio equity
            port_val = cash + (shares * close_p)
            point: Dict[str, Any] = {
                "date": cur_date,
                "equity": round(port_val, 2),
                "cash": round(cash, 2),
                "position_value": round(shares * close_p, 2),
            }

            if benchmark_source == "INDEX_BARS":
                if cur_date in bench_by_date:
                    point["benchmark"] = round(
                        initial_capital * (bench_by_date[cur_date] / bench_initial), 2
                    )
                else:
                    point["benchmark"] = None
            else:
                # Explicitly the traded symbol's own buy & hold, not SPY.
                point["benchmark"] = round(initial_capital * (close_p / initial_price), 2)

            equity_series.append(point)

        # 4. Compute metrics
        metrics = BacktestMetricsCalculator.calculate(
            equity_series, trades, initial_capital, benchmark_source=benchmark_source,
            benchmark_symbol=benchmark_label,
        )

        # 5. Drawdown curve
        equities = np.array([e["equity"] for e in equity_series])
        peaks = np.maximum.accumulate(equities)
        dds = (equities - peaks) / peaks * 100.0
        for idx, item in enumerate(equity_series):
            item["drawdown_pct"] = round(float(dds[idx]), 2)

        return {
            "success": True,
            "gate": gate_res.to_dict(),
            "strategy": {
                "id": strategy_id,
                "name": strat_meta["name"],
                "description": strat_meta["description"],
                "params": params,
            },
            "benchmark": {
                "symbol": benchmark_label,
                "source": benchmark_source,
                "available": benchmark_source == "INDEX_BARS",
                "aligned_dates": len(bench_dates),
                "total_dates": len(df),
                "label": (
                    f"{benchmark_label} 买入持有"
                    if benchmark_source == "INDEX_BARS"
                    else f"{symbol} 标的自身买入持有（未取得指数基准数据）"
                ),
            },
            "period": {
                "start": equity_series[0]["date"] if equity_series else None,
                "end": equity_series[-1]["date"] if equity_series else None,
                "bars": len(df),
            },
            "metrics": metrics,
            "equity_curve": equity_series,
            "trades": trades,
        }
