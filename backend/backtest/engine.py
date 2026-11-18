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
        take_profit_pct: Optional[float] = 0.15  # 15% take profit
    ) -> Dict[str, Any]:
        
        # 1. Gate Check
        gate_res = BacktestGate.validate(symbol, bars, initial_capital, strategy_id)
        if not gate_res.passed:
            return {
                "success": False,
                "gate_error": gate_res.to_dict(),
                "metrics": None,
                "equity_curve": [],
                "trades": []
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
        
        # Benchmark baseline (buy & hold SPY approximation / stock buy & hold)
        initial_price = float(df.iloc[0]["close"])

        for i in range(len(df)):
            row = df.iloc[i]
            cur_date = row["date"].strftime("%Y-%m-%d")
            close_p = float(row["close"])
            high_p = float(row["high"])
            low_p = float(row["low"])
            sig = signals.iloc[i] if i < len(signals) else 0

            # Position value and stop loss / take profit checks
            if shares > 0:
                current_unrealized_pct = (close_p - entry_price) / entry_price
                
                # Check stop loss hit
                if stop_loss_pct and current_unrealized_pct <= -stop_loss_pct:
                    sig = -1  # force sell on stop loss
                # Check take profit hit
                elif take_profit_pct and current_unrealized_pct >= take_profit_pct:
                    sig = -1  # force sell on take profit

            # Execute Signals
            # BUY signal
            if sig == 1 and shares == 0 and cash > 0:
                fill_price = close_p * (1.0 + slippage_pct)
                # Allocate 95% of available cash
                target_alloc = cash * 0.95
                qty = int(target_alloc / fill_price)
                if qty > 0:
                    trade_cost = qty * fill_price
                    fee = commission_per_trade
                    cash -= (trade_cost + fee)
                    shares = float(qty)
                    entry_price = fill_price
                    entry_date = cur_date

            # SELL signal
            elif sig == -1 and shares > 0:
                fill_price = close_p * (1.0 - slippage_pct)
                revenue = shares * fill_price
                fee = commission_per_trade
                pnl = revenue - (shares * entry_price) - (fee * 2)
                pnl_pct = (pnl / (shares * entry_price)) * 100.0
                
                cash += (revenue - fee)
                trades.append({
                    "symbol": symbol,
                    "side": "BUY_SELL",
                    "entry_date": entry_date,
                    "exit_date": cur_date,
                    "entry_price": round(entry_price, 2),
                    "exit_price": round(fill_price, 2),
                    "shares": int(shares),
                    "pnl": round(pnl, 2),
                    "pnl_pct": round(pnl_pct, 2),
                    "commission": round(commission_per_trade * 2, 2),
                    "slippage": round((entry_price * slippage_pct + fill_price * slippage_pct) * shares, 2)
                })
                shares = 0.0
                entry_price = 0.0

            # Track end-of-bar portfolio equity
            port_val = cash + (shares * close_p)
            bench_val = initial_capital * (close_p / initial_price)
            equity_series.append({
                "date": cur_date,
                "equity": round(port_val, 2),
                "benchmark": round(bench_val, 2)
            })

        # 4. Compute metrics
        metrics = BacktestMetricsCalculator.calculate(
            equity_series, trades, initial_capital
        )

        # 5. Compute drawdown curve for chart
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
                "params": params
            },
            "metrics": metrics,
            "equity_curve": equity_series,
            "trades": trades
        }
