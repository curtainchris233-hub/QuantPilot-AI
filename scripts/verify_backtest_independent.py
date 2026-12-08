#!/usr/bin/env python3
"""独立复算脚本：不信任回测引擎自报的数字，自己从 K 线与成交记录反推。

检查项：
1. 成交时点：信号在第 k 根收盘产生，成交必须发生在第 k+1 根开盘（NEXT_OPEN），
   成交价必须落在第 k+1 根开盘价的可解释滑点范围内，不能是第 k 根收盘价。
2. 账本恒等式：逐笔 cash_after 可由成交金额/费用反推；期末 现金+持仓市值=净值。
3. 绩效复算：总收益、最大回撤、交易次数、胜率由 equity_curve / trades 独立重算，
   与引擎 metrics 对比。
4. 时间单调：equity_curve 日期严格递增且不超出输入 bars。

用法：cd backend && .venv/bin/python ../scripts/verify_backtest_independent.py
"""

from __future__ import annotations

import datetime as dt
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend"))

from backtest.engine import BacktestEngine  # noqa: E402
from backtest.execution_model import resolve_market_execution_spec  # noqa: E402
from backtest.strategies import BaseStrategy  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS  " if ok else "FAIL  ") + name + (f"  [{detail}]" if detail and not ok else ""))
    if not ok:
        FAILS.append(name)


def make_bars(n: int = 160, seed: int = 42, start: float = 100.0) -> list[dict]:
    rng = np.random.default_rng(seed)
    close = start * np.exp(np.cumsum(rng.normal(0.0005, 0.012, n)))
    open_ = np.empty(n)
    open_[0] = start
    open_[1:] = close[:-1] * (1 + rng.normal(0, 0.0015, n - 1))
    high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.003, n)))
    low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.003, n)))
    vol = rng.integers(2_000_000, 8_000_000, n).astype(float)
    bars = []
    day = dt.date(2023, 1, 3)
    for i in range(n):
        while day.weekday() >= 5:
            day += dt.timedelta(days=1)
        bars.append(
            {
                "date": day.isoformat(),
                "open": float(open_[i]),
                "high": float(high[i]),
                "low": float(low[i]),
                "close": float(close[i]),
                "volume": float(vol[i]),
            }
        )
        day += dt.timedelta(days=1)
    return bars


class SingleEntryExitStrategy(BaseStrategy):
    """Signal at bar k only: buy at k, sell at k+hold. Everything else 0."""

    def __init__(self, entry: int, hold: int = 10):
        super().__init__(name="verify_single_entry", params={"entry": entry, "hold": hold})

    def generate_signals(self, df):
        import pandas as pd

        sig = pd.Series(0, index=df.index, dtype=int)
        entry = int(self.params["entry"])
        exit_bar = entry + int(self.params["hold"])
        if 0 <= entry < len(df):
            sig.iloc[entry] = 1
        if 0 <= exit_bar < len(df):
            sig.iloc[exit_bar] = -1
        return sig


def verify_execution_timing():
    bars = make_bars()
    entry, hold = 40, 12
    strat = SingleEntryExitStrategy(entry, hold)
    res = BacktestEngine.run_backtest(
        "NVDA",
        bars,
        strategy_id="ma_trend_cross",
        strategy_instance=strat,
        initial_capital=100_000.0,
        stop_loss_pct=None,
        take_profit_pct=None,
        cooldown_bars=0,
    )
    check("回测成功（单笔进出场）", bool(res.get("success")), str(res.get("gate_error"))[:200])
    if not res.get("success"):
        return
    trades = res["trades"]
    check("产生买入与卖出两笔成交", len(trades) == 2, f"trades={len(trades)}")
    if len(trades) != 2:
        return
    buy, sell = trades[0], trades[1]
    spec = resolve_market_execution_spec("NVDA")

    expected_entry_bar = bars[entry + 1]
    check("买入发生在信号次根 bar", buy["date"] == expected_entry_bar["date"], f"{buy['date']} != {expected_entry_bar['date']}")
    max_slip = spec.base_slippage_pct * 3 + 0.002  # slippage + impact + 容差
    entry_dev = abs(float(buy["price"]) - float(expected_entry_bar["open"])) / float(expected_entry_bar["open"])
    check("买入价可解释为次根开盘价+滑点", entry_dev <= max_slip, f"dev={entry_dev:.5f} > {max_slip:.5f}")
    signal_bar_close = float(bars[entry]["close"])
    check(
        "买入价不是信号 bar 收盘价（除非恰好相等）",
        abs(float(buy["price"]) - signal_bar_close) > 1e-9 or abs(float(buy["price"]) - float(expected_entry_bar["open"])) < 1e-9,
        f"price={buy['price']} close={signal_bar_close}",
    )

    expected_exit_bar = bars[entry + hold + 1]
    check("卖出发生在离场信号次根 bar", sell["date"] == expected_exit_bar["date"], f"{sell['date']} != {expected_exit_bar['date']}")
    exit_dev = abs(float(sell["price"]) - float(expected_exit_bar["open"])) / float(expected_exit_bar["open"])
    check("卖出价可解释为次根开盘价-滑点", exit_dev <= max_slip, f"dev={exit_dev:.5f}")

    # 账本恒等式
    cash = 100_000.0
    position = 0.0
    ledger_ok = True
    for t in trades:
        amount, fee = float(t["amount"]), float(t["commission"])
        if t["action"].startswith("BUY"):
            cash -= amount + fee
            position += float(t["shares"])
        else:
            cash += amount - fee
            position -= float(t["shares"])
        if abs(cash - float(t["cash_after"])) > 0.02:
            ledger_ok = False
    check("逐笔 cash_after 可由成交反推", ledger_ok)
    last_close = float(bars[-1]["close"])
    final_equity = float(res["equity_curve"][-1]["equity"])
    check("期末 现金+持仓市值=净值", abs(cash + position * last_close - final_equity) <= 0.05, f"{cash + position * last_close:.2f} vs {final_equity:.2f}")


def make_cyclical_bars(n: int = 300, seed: int = 9, start: float = 100.0) -> list[dict]:
    """Oscillating series so mean-reversion strategies actually trade (>=10 round trips)."""
    rng = np.random.default_rng(seed)
    t = np.arange(n)
    close = start * (1 + 0.18 * np.sin(2 * np.pi * t / 18.0)) * np.exp(np.cumsum(rng.normal(0, 0.004, n)))
    open_ = np.empty(n)
    open_[0] = start
    open_[1:] = close[:-1] * (1 + rng.normal(0, 0.001, n - 1))
    high = np.maximum(open_, close) * 1.006
    low = np.minimum(open_, close) * 0.994
    vol = rng.integers(3_000_000, 9_000_000, n).astype(float)
    bars = []
    day = dt.date(2022, 1, 3)
    for i in range(n):
        while day.weekday() >= 5:
            day += dt.timedelta(days=1)
        bars.append(
            {
                "date": day.isoformat(),
                "open": float(open_[i]),
                "high": float(high[i]),
                "low": float(low[i]),
                "close": float(close[i]),
                "volume": float(vol[i]),
            }
        )
        day += dt.timedelta(days=1)
    return bars


def verify_metrics_recompute():
    bars = make_cyclical_bars()
    res = BacktestEngine.run_backtest(
        "AAPL",
        bars,
        strategy_id="rsi_reversion",
        strategy_params={"rsi_period": 10, "oversold": 46.0, "overbought": 58.0},
        initial_capital=100_000.0,
        stop_loss_pct=None,
        take_profit_pct=None,
    )
    check("回测成功（趋势策略）", bool(res.get("success")), str(res.get("gate_error"))[:200])
    if not res.get("success"):
        return
    eq = [float(p["equity"]) for p in res["equity_curve"]]
    m = res["metrics"]

    total_ret = (eq[-1] / eq[0] - 1) * 100
    check("总收益可独立复算", abs(total_ret - float(m["total_return_pct"])) <= 0.01, f"{total_ret:.4f} vs {m['total_return_pct']}")

    peaks = np.maximum.accumulate(np.array(eq))
    dd = float(((np.array(eq) - peaks) / peaks).min() * 100)
    check("最大回撤可独立复算", abs(abs(dd) - float(m["max_drawdown_pct"])) <= 0.01, f"{dd:.4f} vs {m['max_drawdown_pct']}")

    per_year = int(m.get("periods_per_year") or 252)
    rf = float(m.get("risk_free_rate_used") or 0.04)
    daily_rf = (1 + rf) ** (1 / per_year) - 1
    rets = np.diff(np.array(eq)) / np.array(eq)[:-1]
    if rets.std() > 0:
        sharpe = float((rets.mean() - daily_rf) / rets.std(ddof=1) * math.sqrt(per_year))
        if m.get("sharpe_ratio") is None:
            check("Sharpe 有波动时必须给出数值", False, "引擎返回 None 但净值有波动")
        else:
            check("Sharpe 可独立复算", abs(sharpe - float(m["sharpe_ratio"])) <= 0.02, f"{sharpe:.4f} vs {m['sharpe_ratio']}")
    else:
        check("净值无波动时 Sharpe 诚实为空", m.get("sharpe_ratio") is None, str(m.get("sharpe_ratio")))

    round_trips = [t for t in res["trades"] if t.get("pnl") is not None]
    wins = [t for t in round_trips if float(t["pnl"]) > 0]
    reported_count = int(m.get("closed_trade_count") or 0)
    check("闭环交易笔数可独立复算", len(round_trips) == reported_count, f"{len(round_trips)} vs {reported_count}")
    check("本轮确实产生了 >=10 笔闭环交易（否则样本门槛无意义）", len(round_trips) >= 10, f"n={len(round_trips)}")
    if len(round_trips) >= int(m.get("min_trades_for_win_rate") or 10) and m.get("win_rate_pct") is not None:
        win_rate = len(wins) / len(round_trips) * 100
        check("胜率可独立复算", abs(win_rate - float(m["win_rate_pct"])) <= 0.5, f"{win_rate:.2f} vs {m['win_rate_pct']}")
    elif len(round_trips) < int(m.get("min_trades_for_win_rate") or 10):
        check("样本不足时胜率诚实为空", m.get("win_rate_pct") is None, str(m.get("win_rate_pct")))

    dates = [str(p["date"]) for p in res["equity_curve"]]
    check("净值曲线时间严格递增", all(dates[i] < dates[i + 1] for i in range(len(dates) - 1)))
    check("净值曲线不超出输入数据", dates[-1] <= str(bars[-1]["date"]))


def verify_cost_stress_is_worse():
    bars = make_cyclical_bars(seed=11)
    base = BacktestEngine.run_backtest("MSFT", bars, strategy_id="breakout_momentum", cost_multiplier=1.0)
    stress = BacktestEngine.run_backtest("MSFT", bars, strategy_id="breakout_momentum", cost_multiplier=2.0)
    check("两倍成本回测均成功", bool(base.get("success")) and bool(stress.get("success")))
    if base.get("success") and stress.get("success"):
        check(
            "两倍成本不会比单倍成本更赚钱",
            float(stress["metrics"]["total_return_pct"]) <= float(base["metrics"]["total_return_pct"]) + 1e-6,
            f"{stress['metrics']['total_return_pct']} vs {base['metrics']['total_return_pct']}",
        )
        check(
            "两倍成本费用更高",
            float(stress["metrics"]["total_fees_paid"]) >= float(base["metrics"]["total_fees_paid"]),
            f"{stress['metrics']['total_fees_paid']} vs {base['metrics']['total_fees_paid']}",
        )


if __name__ == "__main__":
    verify_execution_timing()
    verify_metrics_recompute()
    verify_cost_stress_is_worse()
    print()
    if FAILS:
        print(f"独立复算失败 {len(FAILS)} 项：" + "；".join(FAILS))
        raise SystemExit(1)
    print("独立复算全部通过。")
