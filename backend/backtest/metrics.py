from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
import quantstats.stats as qs_stats
from scipy import stats as sp_stats


def _finite_or_none(val: Any, digits: int = 2) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return round(f, digits) if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _build_monthly_returns_matrix(dates: List[str], equities: np.ndarray) -> List[Dict[str, Any]]:
    """Build Year x Month return matrix (%) from equity curve dates without synthetic padding."""
    if len(dates) < 5 or len(equities) != len(dates):
        return []
    parsed = pd.to_datetime(dates, errors="coerce")
    valid_mask = ~parsed.isna()
    if int(valid_mask.sum()) < 5:
        return []

    s = pd.Series(equities[valid_mask], index=parsed[valid_mask]).sort_index()
    s = s[~s.index.duplicated(keep="last")]
    daily_ret = s.pct_change().dropna()
    if daily_ret.empty:
        return []

    monthly = daily_ret.resample("ME").apply(lambda x: float(np.prod(1.0 + x.values) - 1.0) if len(x) > 0 else np.nan)
    monthly = monthly.dropna()
    if monthly.empty:
        return []

    by_year: Dict[int, Dict[int, float]] = {}
    for dt_idx, val in monthly.items():
        yr = int(dt_idx.year)
        mo = int(dt_idx.month)
        by_year.setdefault(yr, {})[mo] = round(float(val) * 100.0, 2)

    rows: List[Dict[str, Any]] = []
    for yr in sorted(by_year.keys()):
        months_map = by_year[yr]
        ytd_factor = 1.0
        for v in months_map.values():
            ytd_factor *= 1.0 + (v / 100.0)
        rows.append(
            {
                "year": yr,
                "months": {str(m): months_map.get(m) for m in range(1, 13)},
                "ytd_pct": round((ytd_factor - 1.0) * 100.0, 2),
            }
        )
    return rows


class BacktestMetricsCalculator:
    """
    Computes rigorous quantitative metrics powered by `quantstats` (Apache-2.0) and `scipy.stats`:
      * Core: Sharpe, Sortino, Calmar, MaxDD (+ peak/trough/recovery), 1D 95% VaR & CVaR,
        Win Rate, Profit Factor, Expectancy, Gross vs Net Cost Drag.
      * Institutional Tear-Sheet (`v3.5`): Omega Ratio, Tail Ratio, Probabilistic Sharpe Ratio (PSR),
        Return t-statistic & p-value (paperswithbacktest 1.96 significance benchmark),
        Benchmark Beta / Annualized Alpha / Information Ratio (IR), Monthly Return Matrix,
        and Underwater Drawdown Curve.

    Honesty rules:
      * Annualizes by `periods_per_year` (252 for equities, 365 for 7x24 crypto).
      * VaR / CVaR require at least 60 daily returns; otherwise return None rather than noisy guesses.
      * Benchmark Beta / IR / Alpha are computed strictly when a real benchmark curve (not BUY_AND_HOLD_SELF) is present.
    """

    MIN_RETURNS_FOR_TAIL_RISK = 60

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
        periods_per_year: int = 252,
    ) -> Dict[str, Any]:
        if not equity_series or len(equity_series) < 2:
            return cls._empty_metrics(initial_capital, benchmark_source, benchmark_symbol)

        per_year = 365 if int(periods_per_year) == 365 else 252
        equities = np.array([float(e["equity"]) for e in equity_series], dtype=float)
        dates = [str(e.get("date") or "") for e in equity_series]

        final_equity = float(equities[-1])
        total_return_pct = ((final_equity - initial_capital) / initial_capital) * 100.0

        # Daily returns
        daily_returns = np.diff(equities) / np.maximum(equities[:-1], 1e-9)
        num_days = len(daily_returns)
        years = max(num_days / float(per_year), 0.05)

        cagr_pct = (
            (((final_equity / initial_capital) ** (1.0 / years)) - 1.0) * 100.0
            if final_equity > 0
            else -100.0
        )

        # Maximum Drawdown with exact peak, trough, and recovery date + underwater curve
        peaks = np.maximum.accumulate(equities)
        drawdowns = (peaks - equities) / np.maximum(peaks, 1e-9)
        trough_idx = int(np.argmax(drawdowns))
        max_dd_pct = float(drawdowns[trough_idx]) * 100.0
        peak_val = float(peaks[trough_idx])
        peak_idx = int(np.argmax(equities[: trough_idx + 1])) if trough_idx >= 0 else 0
        recovered_date: Optional[str] = None
        if max_dd_pct > 1e-6:
            for k in range(trough_idx + 1, len(equities)):
                if equities[k] >= peak_val:
                    recovered_date = dates[k]
                    break
        drawdown_detail = {
            "depth_pct": round(max_dd_pct, 2),
            "peak_date": dates[peak_idx] if dates else None,
            "trough_date": dates[trough_idx] if dates else None,
            "recovered_date": recovered_date,
            "recovered": recovered_date is not None or max_dd_pct <= 1e-6,
        }
        underwater_series = [
            {"date": dates[idx], "drawdown_pct": round(-float(drawdowns[idx]) * 100.0, 2)}
            for idx in range(len(equities))
        ]

        # Historical 1-day 95% VaR & Expected Shortfall (CVaR), stated as positive loss %
        var_95_1d_pct: Optional[float] = None
        cvar_95_1d_pct: Optional[float] = None
        if num_days >= cls.MIN_RETURNS_FOR_TAIL_RISK:
            q05 = float(np.percentile(daily_returns, 5))
            tail = daily_returns[daily_returns <= q05]
            var_95_1d_pct = round(max(0.0, -q05 * 100.0), 2)
            cvar_95_1d_pct = (
                round(max(0.0, -float(np.mean(tail)) * 100.0), 2) if len(tail) > 0 else var_95_1d_pct
            )

        # Annualized Volatility
        daily_std = float(np.std(daily_returns))
        annual_vol_pct = daily_std * np.sqrt(per_year) * 100.0

        # Sharpe Ratio (Rf = 4%). Undefined when returns do not vary.
        daily_rf = (1.0 + risk_free_rate) ** (1.0 / float(per_year)) - 1.0
        excess_returns = daily_returns - daily_rf
        mean_excess = float(np.mean(excess_returns))
        sharpe = float((mean_excess / daily_std) * np.sqrt(per_year)) if daily_std > 1e-9 else None

        # Sortino Ratio (Downside deviation only). Undefined without downside days.
        downside_returns = daily_returns[daily_returns < 0]
        downside_std = float(np.std(downside_returns)) if len(downside_returns) > 1 else 0.0
        sortino = float((mean_excess / downside_std) * np.sqrt(per_year)) if downside_std > 1e-9 else None

        # Calmar Ratio
        calmar = round(cagr_pct / max_dd_pct, 2) if max_dd_pct > 1e-9 else None

        # QuantStats & SciPy institutional metrics (Omega, Tail Ratio, PSR, t-stat / p-value)
        omega_ratio: Optional[float] = None
        tail_ratio: Optional[float] = None
        probabilistic_sharpe_pct: Optional[float] = None
        return_t_stat: Optional[float] = None
        return_p_value: Optional[float] = None

        ret_series = pd.Series(daily_returns, dtype=float)
        if num_days >= 15 and daily_std > 1e-9:
            try:
                omega_ratio = _finite_or_none(qs_stats.omega(ret_series, rf=risk_free_rate, periods=per_year), 2)
            except Exception:
                omega_ratio = None
            try:
                tail_ratio = _finite_or_none(qs_stats.tail_ratio(ret_series), 2)
            except Exception:
                tail_ratio = None
            try:
                psr_raw = qs_stats.probabilistic_sharpe_ratio(ret_series, rf=daily_rf, periods=per_year)
                if psr_raw is not None and math.isfinite(float(psr_raw)):
                    probabilistic_sharpe_pct = round(float(psr_raw) * 100.0, 2)
            except Exception:
                probabilistic_sharpe_pct = None
            try:
                t_res = sp_stats.ttest_1samp(daily_returns, popmean=0.0)
                return_t_stat = _finite_or_none(t_res.statistic, 2)
                return_p_value = _finite_or_none(t_res.pvalue, 4)
            except Exception:
                return_t_stat = None
                return_p_value = None

        # Trade analytics — only closed/partial-realized legs with non-None pnl count as closed legs.
        closed = [t for t in trades if t.get("pnl") is not None]
        trade_count = len(closed)
        winning_trades = [t for t in closed if t.get("pnl", 0) > 0]
        losing_trades = [t for t in closed if t.get("pnl", 0) < 0]

        win_rate = (len(winning_trades) / trade_count * 100.0) if trade_count > 0 else None

        gross_profit = sum(t.get("pnl", 0) for t in winning_trades)
        gross_loss = abs(sum(t.get("pnl", 0) for t in losing_trades))
        if gross_loss > 1e-9:
            profit_factor = round(gross_profit / gross_loss, 2)
        else:
            profit_factor = None

        avg_win = float(np.mean([t["pnl"] for t in winning_trades])) if winning_trades else None
        avg_loss = float(np.mean([t["pnl"] for t in losing_trades])) if losing_trades else None
        payoff_ratio = round(avg_win / abs(avg_loss), 2) if avg_win and avg_loss else None

        expectancy_amount: Optional[float] = None
        expectancy_r: Optional[float] = None
        if trade_count > 0:
            avg_pnl = float(np.mean([float(t["pnl"]) for t in closed]))
            expectancy_amount = round(avg_pnl, 2)
            if avg_loss is not None and abs(avg_loss) > 1e-9:
                expectancy_r = round(avg_pnl / abs(avg_loss), 3)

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

        # --- Benchmark & QuantStats Beta / Alpha / Information Ratio ---
        benchmark_return_pct = None
        alpha_pct = None
        benchmark_curve_used = False
        beta: Optional[float] = None
        alpha_annualized_pct: Optional[float] = None
        information_ratio: Optional[float] = None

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

        # Decompose Beta & Information Ratio only when a genuine external benchmark curve aligns 1:1
        if benchmark_source not in {"NONE", "BUY_AND_HOLD_SELF"} and len(equity_series) >= 15:
            bench_vals = [e.get("benchmark") for e in equity_series]
            if all(isinstance(v, (int, float)) and float(v) > 0 for v in bench_vals):
                b_arr = np.array([float(v) for v in bench_vals], dtype=float)
                b_rets = np.diff(b_arr) / np.maximum(b_arr[:-1], 1e-9)
                if len(b_rets) == len(daily_returns) and float(np.std(b_rets)) > 1e-9:
                    b_series = pd.Series(b_rets, dtype=float)
                    try:
                        information_ratio = _finite_or_none(
                            qs_stats.information_ratio(ret_series, b_series), 2
                        )
                    except Exception:
                        information_ratio = None
                    try:
                        greeks = qs_stats.greeks(ret_series, b_series, periods=per_year)
                        beta = _finite_or_none(greeks.get("beta"), 2)
                        raw_alpha = greeks.get("alpha")
                        if raw_alpha is not None and math.isfinite(float(raw_alpha)):
                            alpha_annualized_pct = round(float(raw_alpha) * 100.0, 2)
                    except Exception:
                        beta = None
                        alpha_annualized_pct = None

        monthly_returns_matrix = _build_monthly_returns_matrix(dates, equities)

        return {
            "initial_capital": initial_capital,
            "final_equity": round(final_equity, 2),
            "total_return_pct": round(total_return_pct, 2),
            "annualized_return_pct": round(cagr_pct, 2),
            "max_drawdown_pct": round(max_dd_pct, 2),
            "drawdown_detail": drawdown_detail,
            "annualized_volatility_pct": round(annual_vol_pct, 2),
            "var_95_1d_pct": var_95_1d_pct,
            "cvar_95_1d_pct": cvar_95_1d_pct,
            "sharpe_ratio": round(sharpe, 2) if sharpe is not None else None,
            "sortino_ratio": round(sortino, 2) if sortino is not None else None,
            "calmar_ratio": calmar,
            "omega_ratio": omega_ratio,
            "tail_ratio": tail_ratio,
            "probabilistic_sharpe_pct": probabilistic_sharpe_pct,
            "return_t_stat": return_t_stat,
            "return_p_value": return_p_value,
            "win_rate_pct": round(win_rate, 2) if win_rate is not None else None,
            "profit_factor": profit_factor,
            "payoff_ratio": payoff_ratio,
            "expectancy_amount": expectancy_amount,
            "expectancy_r": expectancy_r,
            "trade_count": trade_count,
            "total_orders": len(trades),
            "winning_trades": len(winning_trades),
            "losing_trades": len(losing_trades),
            "avg_holding_days": avg_holding_days,
            "total_fees_paid": round(total_cost, 2),
            "cost_drag_pct": cost_drag_pct,
            "gross_return_pct": gross_return_pct,
            "periods_per_year": per_year,
            "benchmark_symbol": benchmark_symbol,
            "benchmark_source": benchmark_source,
            "benchmark_curve_used": benchmark_curve_used,
            "benchmark_return_pct": benchmark_return_pct,
            "alpha_pct": alpha_pct,
            "beta": beta,
            "alpha_annualized_pct": alpha_annualized_pct,
            "information_ratio": information_ratio,
            "monthly_returns_matrix": monthly_returns_matrix,
            "underwater_series": underwater_series,
            "metric_notes": {
                "sharpe_ratio": f"无风险利率 4%，按 {per_year} 交易周期年化；收益无波动时为 null",
                "probabilistic_sharpe_pct": "QuantStats 概率夏普比（PSR），衡量考虑偏度/峰度后夏普比显著大于 0 的置信度",
                "information_ratio": "剥离基准指数 Beta 后的主动超额信息比率（仅在真实指数基准下计算）",
                "profit_factor": "无亏损交易时无法定义，返回 null",
                "var_95_1d_pct": f"历史 1 日 95% 在险价值（正数表示亏损百分比），样本 < {cls.MIN_RETURNS_FOR_TAIL_RISK} 天时返回 null",
                "cvar_95_1d_pct": "历史 95% 条件在险价值（Expected Shortfall，最差 5% 尾部均值亏损）",
                "avg_holding_days": "按自然日计算（含周末）",
            },
        }

    @classmethod
    def _empty_metrics(
        cls, initial_capital: float, benchmark_source: str = "NONE", benchmark_symbol=None
    ) -> Dict[str, Any]:
        return {
            "initial_capital": initial_capital,
            "final_equity": initial_capital,
            "total_return_pct": 0.0,
            "annualized_return_pct": 0.0,
            "max_drawdown_pct": 0.0,
            "drawdown_detail": None,
            "annualized_volatility_pct": 0.0,
            "var_95_1d_pct": None,
            "cvar_95_1d_pct": None,
            "sharpe_ratio": None,
            "sortino_ratio": None,
            "calmar_ratio": None,
            "omega_ratio": None,
            "tail_ratio": None,
            "probabilistic_sharpe_pct": None,
            "return_t_stat": None,
            "return_p_value": None,
            "win_rate_pct": None,
            "profit_factor": None,
            "payoff_ratio": None,
            "expectancy_amount": None,
            "expectancy_r": None,
            "trade_count": 0,
            "total_orders": 0,
            "winning_trades": 0,
            "losing_trades": 0,
            "avg_holding_days": None,
            "total_fees_paid": 0.0,
            "cost_drag_pct": 0.0,
            "gross_return_pct": 0.0,
            "periods_per_year": 252,
            "benchmark_symbol": benchmark_symbol,
            "benchmark_source": benchmark_source,
            "benchmark_curve_used": False,
            "benchmark_return_pct": None,
            "alpha_pct": None,
            "beta": None,
            "alpha_annualized_pct": None,
            "information_ratio": None,
            "monthly_returns_matrix": [],
            "underwater_series": [],
        }
