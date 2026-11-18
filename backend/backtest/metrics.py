from typing import List, Dict, Any, Optional
import numpy as np


class BacktestMetricsCalculator:
    """
    Computes rigorous quantitative metrics: Sharpe, Sortino, MaxDD, Win Rate,
    Profit Factor, Alpha vs Benchmark, and Gross vs Net Cost Drag.

    Benchmark rules:
      * benchmark return is computed from the benchmark curve when it is
        available; the hard-coded 12.5% baseline has been removed.
      * if no benchmark curve is available, `benchmark_return_pct` and
        `alpha_pct` are None, and `benchmark_source` says why.
    """

    @classmethod
    def calculate(
        cls,
        equity_series: List[Dict[str, Any]],
        trades: List[Dict[str, Any]],
        initial_capital: float,
        benchmark_returns: Optional[List[float]] = None,
        risk_free_rate: float = 0.04,
        benchmark_source: str = "NONE",
        benchmark_symbol: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not equity_series or len(equity_series) < 2:
            return cls._empty_metrics(initial_capital, benchmark_source, benchmark_symbol)

        equities = np.array([e["equity"] for e in equity_series])

        final_equity = float(equities[-1])
        total_return_pct = ((final_equity - initial_capital) / initial_capital) * 100.0

        # Daily returns
        daily_returns = np.diff(equities) / equities[:-1]
        num_days = len(daily_returns)
        years = max(num_days / 252.0, 0.05)

        cagr_pct = (
            (((final_equity / initial_capital) ** (1.0 / years)) - 1.0) * 100.0
            if final_equity > 0
            else -100.0
        )

        # Maximum Drawdown
        peaks = np.maximum.accumulate(equities)
        drawdowns = (peaks - equities) / peaks
        max_dd_pct = float(np.max(drawdowns)) * 100.0

        # Annualized Volatility
        daily_std = float(np.std(daily_returns))
        annual_vol_pct = daily_std * np.sqrt(252) * 100.0

        # Sharpe Ratio (Rf = 4%). Undefined when returns do not vary.
        daily_rf = (1.0 + risk_free_rate) ** (1.0 / 252.0) - 1.0
        excess_returns = daily_returns - daily_rf
        mean_excess = float(np.mean(excess_returns))
        sharpe = float((mean_excess / daily_std) * np.sqrt(252)) if daily_std > 1e-9 else None

        # Sortino Ratio (Downside deviation only). Undefined without downside days.
        downside_returns = daily_returns[daily_returns < 0]
        downside_std = float(np.std(downside_returns)) if len(downside_returns) > 1 else 0.0
        sortino = float((mean_excess / downside_std) * np.sqrt(252)) if downside_std > 1e-9 else None

        # Calmar Ratio
        calmar = round(cagr_pct / max_dd_pct, 2) if max_dd_pct > 1e-9 else None

        # Trade analytics — only closed (SELL) legs are counted as completed trades.
        closed = [t for t in trades if t.get("pnl") is not None]
        trade_count = len(closed)
        winning_trades = [t for t in closed if t.get("pnl", 0) > 0]
        losing_trades = [t for t in closed if t.get("pnl", 0) < 0]

        win_rate = (len(winning_trades) / trade_count * 100.0) if trade_count > 0 else None

        gross_profit = sum(t.get("pnl", 0) for t in winning_trades)
        gross_loss = abs(sum(t.get("pnl", 0) for t in losing_trades))
        if gross_loss > 1e-9:
            profit_factor = round(gross_profit / gross_loss, 2)
        elif gross_profit > 0:
            profit_factor = None  # undefined: no losing trades
        else:
            profit_factor = None

        avg_win = float(np.mean([t["pnl"] for t in winning_trades])) if winning_trades else None
        avg_loss = float(np.mean([t["pnl"] for t in losing_trades])) if losing_trades else None
        payoff_ratio = round(avg_win / abs(avg_loss), 2) if avg_win and avg_loss else None

        # Average holding period in bars/days (exit - entry)
        holding_days = []
        for t in closed:
            try:
                entry = np.datetime64(t["entry_date"])
                exit_ = np.datetime64(t["exit_date"])
                holding_days.append(int((exit_ - entry) / np.timedelta64(1, "D")))
            except Exception:
                continue
        avg_holding_days = round(float(np.mean(holding_days)), 1) if holding_days else None

        total_commission = sum(t.get("commission", 0) for t in trades)
        total_slippage = sum(t.get("slippage", 0) for t in trades)
        total_cost = total_commission + total_slippage
        cost_drag_pct = round(total_cost / initial_capital * 100.0, 2)

        gross_return_pct = round(total_return_pct + cost_drag_pct, 2)

        # --- Benchmark ------------------------------------------------------------
        benchmark_return_pct = None
        alpha_pct = None
        benchmark_curve_used = False

        if benchmark_returns:
            benchmark_return_pct = round(float(benchmark_returns[-1]), 2)
            benchmark_curve_used = True
        else:
            series = [e.get("benchmark") for e in equity_series if e.get("benchmark") is not None]
            if len(series) >= 2:
                first_bench = float(series[0])
                last_bench = float(series[-1])
                if first_bench > 0:
                    benchmark_return_pct = round((last_bench / first_bench - 1.0) * 100.0, 2)
                    benchmark_curve_used = True

        if benchmark_return_pct is not None:
            alpha_pct = round(total_return_pct - benchmark_return_pct, 2)

        return {
            "initial_capital": initial_capital,
            "final_equity": round(final_equity, 2),
            "total_return_pct": round(total_return_pct, 2),
            "annualized_return_pct": round(cagr_pct, 2),
            "max_drawdown_pct": round(max_dd_pct, 2),
            "annualized_volatility_pct": round(annual_vol_pct, 2),
            "sharpe_ratio": round(sharpe, 2) if sharpe is not None else None,
            "sortino_ratio": round(sortino, 2) if sortino is not None else None,
            "calmar_ratio": calmar,
            "win_rate_pct": round(win_rate, 2) if win_rate is not None else None,
            "profit_factor": profit_factor,
            "payoff_ratio": payoff_ratio,
            "trade_count": trade_count,
            "total_orders": len(trades),
            "winning_trades": len(winning_trades),
            "losing_trades": len(losing_trades),
            "avg_holding_days": avg_holding_days,
            "total_fees_paid": round(total_cost, 2),
            "cost_drag_pct": cost_drag_pct,
            "gross_return_pct": gross_return_pct,
            "benchmark_symbol": benchmark_symbol,
            "benchmark_source": benchmark_source,
            "benchmark_curve_used": benchmark_curve_used,
            "benchmark_return_pct": benchmark_return_pct,
            "alpha_pct": alpha_pct,
            "metric_notes": {
                "sharpe_ratio": "无风险利率 4%，按日收益年化；收益无波动时为 null",
                "profit_factor": "无亏损交易时无法定义，返回 null",
                "avg_holding_days": "按自然日计算（含周末）",
            },
        }

    @classmethod
    def _empty_metrics(cls, initial_capital: float, benchmark_source: str = "NONE", benchmark_symbol=None) -> Dict[str, Any]:
        return {
            "initial_capital": initial_capital,
            "final_equity": initial_capital,
            "total_return_pct": 0.0,
            "annualized_return_pct": 0.0,
            "max_drawdown_pct": 0.0,
            "annualized_volatility_pct": 0.0,
            "sharpe_ratio": None,
            "sortino_ratio": None,
            "calmar_ratio": None,
            "win_rate_pct": None,
            "profit_factor": None,
            "payoff_ratio": None,
            "trade_count": 0,
            "total_orders": 0,
            "winning_trades": 0,
            "losing_trades": 0,
            "avg_holding_days": None,
            "total_fees_paid": 0.0,
            "cost_drag_pct": 0.0,
            "gross_return_pct": 0.0,
            "benchmark_symbol": benchmark_symbol,
            "benchmark_source": benchmark_source,
            "benchmark_curve_used": False,
            "benchmark_return_pct": None,
            "alpha_pct": None,
        }
