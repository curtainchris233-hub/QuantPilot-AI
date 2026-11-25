import logging
from typing import Dict, Any, List, Optional
import pandas as pd
import numpy as np
from backtest.gate import BacktestGate, GateCheckResult
from backtest.strategies import get_available_strategies, BaseStrategy
from backtest.metrics import BacktestMetricsCalculator

logger = logging.getLogger(__name__)


def _is_crypto_symbol(symbol: str) -> bool:
    s = (symbol or "").strip().upper()
    return s.endswith(("-USDT", "-USDC", "-USD")) and len(s) >= 7


class BacktestEngine:
    """
    Simulates trading orders, equity curves, transaction fees, slippage, cooldowns,
    trailing stops, and partial take-profit (T1 lock + breakeven trail to T2).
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
        cooldown_bars: int = 0,
        trailing_stop_pct: Optional[float] = None,
        partial_tp_pct: Optional[float] = None,
        partial_tp_ratio: float = 0.5,
        closed_bars_only: bool = False,
    ) -> Dict[str, Any]:
        eval_bars = list(bars[:-1]) if (closed_bars_only and len(bars) > 1) else list(bars)

        # 1. Gate Check
        gate_res = BacktestGate.validate(symbol, eval_bars, initial_capital, strategy_id)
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

        df = pd.DataFrame(eval_bars)
        df["date"] = pd.to_datetime(df["date"])
        df = df.sort_values("date").reset_index(drop=True)

        signals = strategy.generate_signals(df)

        is_crypto = _is_crypto_symbol(symbol)
        periods_per_year = 365 if is_crypto else 252
        cooldown_n = max(0, int(cooldown_bars or 0))
        partial_ratio = min(0.8, max(0.1, float(partial_tp_ratio or 0.5)))

        # 3. Bar-by-bar execution loop
        cash = float(initial_capital)
        shares = 0.0
        entry_price = 0.0
        entry_date = None
        peak_since_entry = 0.0
        partial_taken = False
        breakeven_stop_active = False
        cooldown_left = 0
        trades: List[Dict[str, Any]] = []
        equity_series: List[Dict[str, Any]] = []

        initial_price = float(df.iloc[0]["close"])

        # --- Benchmark preparation -------------------------------------------------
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
            high_p = float(row["high"])
            sig = int(signals.iloc[i]) if i < len(signals) else 0
            exit_reason: Optional[str] = None

            if cooldown_left > 0 and shares <= 0:
                cooldown_left -= 1

            # Position risk management: trailing peak, partial T1 take-profit, stops & T2
            if shares > 0:
                peak_since_entry = max(peak_since_entry, high_p, close_p)
                current_unrealized_pct = (close_p - entry_price) / entry_price
                dd_from_peak = (peak_since_entry - close_p) / max(peak_since_entry, 1e-9)

                # Partial T1 take-profit: lock partial profit & elevate stop to breakeven
                if (
                    partial_tp_pct
                    and not partial_taken
                    and current_unrealized_pct >= partial_tp_pct
                    and (not take_profit_pct or partial_tp_pct < take_profit_pct)
                ):
                    sell_qty = round(shares * partial_ratio, 6) if is_crypto else float(int(shares * partial_ratio))
                    if sell_qty > 0 and (shares - sell_qty) > (1e-6 if is_crypto else 0.99):
                        fill_price = close_p * (1.0 - slippage_pct)
                        revenue = sell_qty * fill_price
                        fee = commission_per_trade
                        pnl = revenue - (sell_qty * entry_price) - (fee * 2)
                        pnl_pct = (pnl / max(sell_qty * entry_price, 1e-9)) * 100.0
                        cash += revenue - fee
                        shares = round(shares - sell_qty, 8) if is_crypto else float(int(shares - sell_qty))
                        partial_taken = True
                        breakeven_stop_active = True
                        trades.append(
                            {
                                "symbol": symbol,
                                "action": "SELL_PARTIAL",
                                "side": "BUY_SELL",
                                "exit_reason": "PARTIAL_TP_T1",
                                "date": cur_date,
                                "entry_date": entry_date,
                                "exit_date": cur_date,
                                "entry_price": round(entry_price, 4),
                                "exit_price": round(fill_price, 4),
                                "price": round(fill_price, 4),
                                "shares": sell_qty if is_crypto else int(sell_qty),
                                "amount": round(revenue, 2),
                                "pnl": round(pnl, 2),
                                "pnl_pct": round(pnl_pct, 2),
                                "commission": round(fee, 2),
                                "slippage": round(fill_price * slippage_pct * sell_qty, 2),
                                "cash_after": round(cash, 2),
                            }
                        )

                if breakeven_stop_active and close_p <= entry_price:
                    sig = -1
                    exit_reason = "BREAKEVEN_STOP"
                elif stop_loss_pct and current_unrealized_pct <= -stop_loss_pct:
                    sig = -1
                    exit_reason = "STOP_LOSS"
                elif trailing_stop_pct and dd_from_peak >= trailing_stop_pct:
                    sig = -1
                    exit_reason = "TRAILING_STOP"
                elif take_profit_pct and current_unrealized_pct >= take_profit_pct:
                    sig = -1
                    exit_reason = "TAKE_PROFIT"
                elif sig == -1:
                    exit_reason = "SIGNAL_EXIT"

            # BUY signal (respecting post-exit cooldown)
            if sig == 1 and shares == 0 and cash > 0 and cooldown_left == 0:
                fill_price = close_p * (1.0 + slippage_pct)
                target_alloc = cash * 0.95
                qty = round(target_alloc / fill_price, 6) if is_crypto else float(int(target_alloc / fill_price))
                if qty > 0:
                    trade_cost = qty * fill_price
                    fee = commission_per_trade
                    if cash >= trade_cost + fee:
                        cash -= (trade_cost + fee)
                        shares = float(qty)
                        entry_price = fill_price
                        entry_date = cur_date
                        peak_since_entry = fill_price
                        partial_taken = False
                        breakeven_stop_active = False
                        trades.append(
                            {
                                "symbol": symbol,
                                "action": "BUY",
                                "date": cur_date,
                                "price": round(fill_price, 4),
                                "shares": round(shares, 6) if is_crypto else int(shares),
                                "amount": round(trade_cost, 2),
                                "commission": round(fee, 2),
                                "slippage": round(close_p * slippage_pct * qty, 2),
                                "cash_after": round(cash, 2),
                                "pnl": None,
                                "pnl_pct": None,
                            }
                        )

            # SELL full exit signal
            elif sig == -1 and shares > 0:
                fill_price = close_p * (1.0 - slippage_pct)
                revenue = shares * fill_price
                fee = commission_per_trade
                pnl = revenue - (shares * entry_price) - (fee * 2)
                pnl_pct = (pnl / max(shares * entry_price, 1e-9)) * 100.0

                cash += (revenue - fee)
                trades.append(
                    {
                        "symbol": symbol,
                        "action": "SELL",
                        "side": "BUY_SELL",
                        "exit_reason": exit_reason or "SIGNAL_EXIT",
                        "date": cur_date,
                        "entry_date": entry_date,
                        "exit_date": cur_date,
                        "entry_price": round(entry_price, 4),
                        "exit_price": round(fill_price, 4),
                        "price": round(fill_price, 4),
                        "shares": round(shares, 6) if is_crypto else int(shares),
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
                peak_since_entry = 0.0
                partial_taken = False
                breakeven_stop_active = False
                cooldown_left = cooldown_n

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
                point["benchmark"] = round(initial_capital * (close_p / initial_price), 2)

            equity_series.append(point)

        # 4. Compute metrics
        metrics = BacktestMetricsCalculator.calculate(
            equity_series,
            trades,
            initial_capital,
            benchmark_source=benchmark_source,
            benchmark_symbol=benchmark_label,
            periods_per_year=periods_per_year,
        )

        # 5. Drawdown curve
        equities = np.array([e["equity"] for e in equity_series])
        peaks = np.maximum.accumulate(equities)
        dds = (equities - peaks) / np.maximum(peaks, 1e-9) * 100.0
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
            "execution_rules": {
                "cooldown_bars": cooldown_n,
                "trailing_stop_pct": trailing_stop_pct,
                "partial_tp_pct": partial_tp_pct,
                "partial_tp_ratio": partial_ratio if partial_tp_pct else None,
                "closed_bars_only": closed_bars_only,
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
