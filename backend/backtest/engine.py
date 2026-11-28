from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from backtest.execution_model import (
    compute_leg_execution,
    is_bar_suspended,
    is_limit_locked,
    resolve_market_execution_spec,
    round_buy_quantity,
)
from backtest.gate import BacktestGate
from backtest.metrics import BacktestMetricsCalculator
from backtest.strategies import BaseStrategy, get_available_strategies
from strategy_lab.indicators import (
    normalize_market_code,
    periods_per_year_for,
    risk_free_rate_for,
)

logger = logging.getLogger(__name__)


def _is_crypto_symbol(symbol: str) -> bool:
    return normalize_market_code(symbol) == "CRYPTO"


def _select_closed_bars(bars: List[Dict[str, Any]], closed_bars_only: bool) -> List[Dict[str, Any]]:
    if not closed_bars_only or len(bars) <= 1:
        return list(bars)
    if any("is_closed" in b for b in bars):
        return [b for b in bars if bool(b.get("is_closed", True))]
    return list(bars[:-1])


def _bar_timestamp_label(row: pd.Series, interval: str) -> str:
    raw_lbl = row.get("label")
    if raw_lbl is not None and str(raw_lbl).strip() and str(raw_lbl) != "nan":
        s = str(raw_lbl).strip()
        if interval not in ("1d", "1wk", "1mo") or len(s) >= 10:
            return s
    d_val = row["date"]
    if hasattr(d_val, "strftime"):
        if interval in ("60m", "30m", "15m", "1h") and (getattr(d_val, "hour", 0) or getattr(d_val, "minute", 0)):
            return d_val.strftime("%Y-%m-%d %H:%M")
        return d_val.strftime("%Y-%m-%d")
    return str(d_val)[:16] if interval in ("60m", "30m", "15m", "1h") else str(d_val)[:10]


class BacktestEngine:
    """
    Causal Historical Execution Simulator (`v4.1`):
      * Default `fill_mode="next_open"`: signal emitted at bar `t` close fills at bar `t+1` open (`NEXT_OPEN`),
        eliminating same-bar close execution look-ahead.
      * Pluggable real-market rules (`CN` T+1, ±10%/±20%/±30%/±5% price-limit lockouts, `volume==0` suspension
        lockouts, 100-share & STAR 200-share lots, sell stamp duty; `HK` board lots & two-way stamp duty;
        `CRYPTO` 10 bps taker fee; `US` SEC/FINRA sell fees) + bar-volume liquidity cap & impact slippage.
      * Gap-aware conservative stop-first intrabar resolution (`min(open, stop_px)` on gap-down breaches;
        stop checked strictly BEFORE partial/full take-profit, and `peak_since_entry` updated post-check).
      * Optional `warmup_bars` prepended solely for indicator warmup and stripped before simulation starts,
        preventing cold-start distortion in Walk-Forward / OOS / Holdout slices.
      * Exact single-leg commission & slippage accounting with `round_trip_id` grouping (zero double-counting).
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
        slippage_pct: float = 0.0005,
        stop_loss_pct: Optional[float] = 0.06,
        take_profit_pct: Optional[float] = 0.15,
        benchmark_bars: Optional[List[Dict[str, Any]]] = None,
        benchmark_symbol: Optional[str] = None,
        cooldown_bars: int = 0,
        trailing_stop_pct: Optional[float] = None,
        partial_tp_pct: Optional[float] = None,
        partial_tp_ratio: float = 0.5,
        closed_bars_only: bool = False,
        *,
        interval: str = "1d",
        fill_mode: str = "next_open",
        realistic_costs: bool = True,
        cost_multiplier: float = 1.0,
        max_bar_volume_pct: float = 0.05,
        warmup_bars: Optional[List[Dict[str, Any]]] = None,
        n_trials: int = 1,
        trials_sharpe_std: Optional[float] = None,
        strategy_instance: Optional[BaseStrategy] = None,
    ) -> Dict[str, Any]:
        eval_bars = _select_closed_bars(bars, closed_bars_only)

        if strategy_instance is not None:
            strategy: BaseStrategy = strategy_instance
            params = dict(getattr(strategy_instance, "params", {}) or (strategy_params or {}))
            strat_meta: Dict[str, Any] = {
                "name": getattr(strategy_instance, "name", strategy_id),
                "description": "AST Sandbox Causal Candidate Strategy",
                "family": "RD_AGENT_SANDBOX",
                "economic_rationale": "受控 RD-Agent 安全 AST 因果表达式候选策略",
            }
        else:
            available = get_available_strategies()
            if strategy_id not in available:
                return {
                    "success": False,
                    "gate_error": {
                        "passed": False,
                        "reason": f"未注册的策略 ID：{strategy_id}",
                        "remedy": f"请从已注册策略中选择：{', '.join(available.keys())}",
                        "plan_summary": {},
                    },
                    "metrics": None,
                    "equity_curve": [],
                    "trades": [],
                }
            strat_meta = available[strategy_id]
            strat_cls = strat_meta["class"]
            params = {**strat_meta["default_params"], **(strategy_params or {})}
            strategy = strat_cls(**params)

        # 1. Gate Check on target evaluation slice (including market & interval applicability)
        gate_res = BacktestGate.validate(
            symbol,
            eval_bars,
            initial_capital,
            strategy_id,
            applicable_markets=strat_meta.get("applicable_markets"),
            supported_intervals=strat_meta.get("supported_intervals"),
            interval=interval,
        )
        if not gate_res.passed:
            return {
                "success": False,
                "gate_error": gate_res.to_dict(),
                "metrics": None,
                "equity_curve": [],
                "trades": [],
            }

        mkt_code = normalize_market_code(symbol)
        is_crypto = mkt_code == "CRYPTO"
        periods_per_year = periods_per_year_for(mkt_code, interval)
        rf_rate = risk_free_rate_for(mkt_code)
        spec = resolve_market_execution_spec(
            symbol,
            cost_multiplier=cost_multiplier,
            max_bar_volume_pct=max_bar_volume_pct,
        )

        # Combine optional pre-slice warmup bars purely for causal indicator warmup
        pre_bars = list(warmup_bars or [])
        combined_bars = pre_bars + eval_bars
        warmup_offset = len(pre_bars)

        df_all = pd.DataFrame(combined_bars)
        df_all["date"] = pd.to_datetime(df_all["date"])
        if warmup_offset == 0:
            df_all = df_all.sort_values("date").reset_index(drop=True)
        else:
            df_all = df_all.reset_index(drop=True)
        df_all.attrs["periods_per_year"] = periods_per_year
        df_all.attrs["interval"] = interval
        df_all.attrs["market"] = mkt_code

        signals_all = strategy.generate_signals(df_all)
        df = df_all.iloc[warmup_offset:].reset_index(drop=True)
        signals = signals_all.iloc[warmup_offset:].reset_index(drop=True)

        cooldown_n = max(0, int(cooldown_bars or 0))
        partial_ratio = min(0.8, max(0.1, float(partial_tp_ratio or 0.5)))
        use_next_open = str(fill_mode or "next_open").lower() != "same_close"

        cash = float(initial_capital)
        shares = 0.0
        entry_price = 0.0
        entry_fee_remaining = 0.0
        entry_date: Optional[str] = None
        entry_day_key: Optional[str] = None
        peak_since_entry = 0.0
        partial_taken = False
        breakeven_stop_active = False
        cooldown_left = 0
        round_trip_seq = 0
        active_rt_id: Optional[int] = None

        # Pending signal from bar `i - 1` close awaiting execution at bar `i` open
        pending_signal: int = 0

        trades: List[Dict[str, Any]] = []
        equity_series: List[Dict[str, Any]] = []
        blocked_fills_count = 0

        initial_price = float(df.iloc[0]["close"])

        # Benchmark alignment
        bench_by_date: Dict[str, float] = {}
        if benchmark_bars:
            for b in benchmark_bars:
                try:
                    bench_by_date[str(b["date"])[:10]] = float(b["close"])
                except (KeyError, TypeError, ValueError):
                    continue

        eval_day_keys = [str(x)[:10] for x in df["date"]]
        bench_dates = [d for d in eval_day_keys if d in bench_by_date]
        benchmark_available = len(bench_dates) >= max(2, int(len(df) * 0.6))
        if benchmark_available and benchmark_symbol:
            benchmark_source = "INDEX_BARS"
            benchmark_label = benchmark_symbol.upper()
            bench_initial = bench_by_date[bench_dates[0]]
        else:
            benchmark_source = "BUY_AND_HOLD_SELF"
            benchmark_label = symbol
            bench_initial = initial_price

        last_bench_val: Optional[float] = None

        for i in range(len(df)):
            row = df.iloc[i]
            cur_label = _bar_timestamp_label(row, interval)
            cur_day_key = cur_label[:10]
            open_p = float(row["open"])
            high_p = float(row["high"])
            low_p = float(row["low"])
            close_p = float(row["close"])
            vol_p = float(row.get("volume", 0.0) or 0.0)
            prev_close: Optional[float] = None
            if i > 0:
                prev_close = float(df.iloc[i - 1]["close"])
            elif warmup_offset > 0:
                prev_close = float(df_all.iloc[warmup_offset - 1]["close"])

            suspended = is_bar_suspended({"volume": vol_p})
            if cooldown_left > 0 and shares <= 0:
                cooldown_left -= 1

            # -----------------------------------------------------------------
            # Phase A (Bar Open): Execute pending signal from bar `i - 1` close
            # -----------------------------------------------------------------
            if use_next_open and pending_signal != 0 and not suspended:
                if pending_signal == -1 and shares > 0:
                    can_sell_today = (not spec.t_plus_one) or (entry_day_key != cur_day_key)
                    if can_sell_today and not is_limit_locked(row, prev_close, spec, "SELL"):
                        leg = compute_leg_execution(
                            side="SELL",
                            desired_qty=shares,
                            raw_exec_price=open_p,
                            bar_volume=vol_p,
                            spec=spec,
                            realistic_costs=realistic_costs,
                            custom_commission=commission_per_trade * cost_multiplier,
                            custom_slippage_pct=slippage_pct * cost_multiplier,
                        )
                        if leg["qty"] > 0:
                            pnl = leg["notional"] - (leg["qty"] * entry_price) - entry_fee_remaining - leg["fee"]
                            pnl_pct = (pnl / max(leg["qty"] * entry_price, 1e-9)) * 100.0
                            cash += leg["notional"] - leg["fee"]
                            trades.append(
                                {
                                    "symbol": symbol,
                                    "round_trip_id": active_rt_id,
                                    "action": "SELL",
                                    "side": "BUY_SELL",
                                    "exit_reason": "SIGNAL_EXIT",
                                    "date": cur_label,
                                    "entry_date": entry_date,
                                    "exit_date": cur_label,
                                    "entry_price": round(entry_price, 4),
                                    "exit_price": round(leg["fill_price"], 4),
                                    "price": round(leg["fill_price"], 4),
                                    "shares": round(leg["qty"], 6) if is_crypto else int(round(leg["qty"])),
                                    "amount": round(leg["notional"], 2),
                                    "pnl": round(pnl, 2),
                                    "pnl_pct": round(pnl_pct, 2),
                                    "commission": round(leg["fee"], 2),
                                    "slippage": round(leg["slippage_cost"], 2),
                                    "cash_after": round(cash, 2),
                                }
                            )
                            shares = 0.0
                            entry_price = 0.0
                            entry_fee_remaining = 0.0
                            entry_date = None
                            entry_day_key = None
                            peak_since_entry = 0.0
                            partial_taken = False
                            breakeven_stop_active = False
                            active_rt_id = None
                            cooldown_left = cooldown_n
                            pending_signal = 0
                    else:
                        blocked_fills_count += 1

                elif pending_signal == 1 and shares == 0 and cash > 0 and cooldown_left == 0:
                    if not is_limit_locked(row, prev_close, spec, "BUY"):
                        est_slip = max(slippage_pct, spec.base_slippage_pct) if realistic_costs else slippage_pct
                        est_price = open_p * (1.0 + est_slip)
                        target_alloc = cash * 0.95
                        raw_qty = target_alloc / max(est_price, 1e-9)
                        buy_qty = round_buy_quantity(raw_qty, spec)
                        if buy_qty > 0:
                            leg = compute_leg_execution(
                                side="BUY",
                                desired_qty=buy_qty,
                                raw_exec_price=open_p,
                                bar_volume=vol_p,
                                spec=spec,
                                realistic_costs=realistic_costs,
                                custom_commission=commission_per_trade * cost_multiplier,
                                custom_slippage_pct=slippage_pct * cost_multiplier,
                            )
                            # Re-check cash sufficiency with exact slippage + fee
                            if leg["qty"] > 0 and (leg["notional"] + leg["fee"]) > cash:
                                scale = (cash * 0.98) / max(leg["notional"] + leg["fee"], 1e-9)
                                buy_qty = round_buy_quantity(leg["qty"] * scale, spec)
                                leg = compute_leg_execution(
                                    side="BUY",
                                    desired_qty=buy_qty,
                                    raw_exec_price=open_p,
                                    bar_volume=vol_p,
                                    spec=spec,
                                    realistic_costs=realistic_costs,
                                    custom_commission=commission_per_trade * cost_multiplier,
                                    custom_slippage_pct=slippage_pct * cost_multiplier,
                                )
                            if (
                                leg["qty"] > 0
                                and leg["notional"] >= spec.min_notional
                                and cash >= (leg["notional"] + leg["fee"])
                            ):
                                round_trip_seq += 1
                                active_rt_id = round_trip_seq
                                cash -= leg["notional"] + leg["fee"]
                                shares = float(leg["qty"])
                                entry_price = float(leg["fill_price"])
                                entry_fee_remaining = float(leg["fee"])
                                entry_date = cur_label
                                entry_day_key = cur_day_key
                                peak_since_entry = entry_price
                                partial_taken = False
                                breakeven_stop_active = False
                                trades.append(
                                    {
                                        "symbol": symbol,
                                        "round_trip_id": active_rt_id,
                                        "action": "BUY",
                                        "date": cur_label,
                                        "price": round(entry_price, 4),
                                        "shares": round(shares, 6) if is_crypto else int(round(shares)),
                                        "amount": round(leg["notional"], 2),
                                        "commission": round(leg["fee"], 2),
                                        "slippage": round(leg["slippage_cost"], 2),
                                        "cash_after": round(cash, 2),
                                        "pnl": None,
                                        "pnl_pct": None,
                                    }
                                )
                        pending_signal = 0
                    else:
                        blocked_fills_count += 1
                        pending_signal = 0  # Do not chase stale breakout days later if limit-up locked

            elif use_next_open and pending_signal != 0 and suspended:
                blocked_fills_count += 1
                if pending_signal == 1:
                    pending_signal = 0

            # -----------------------------------------------------------------
            # Phase B (Intrabar): Stop-first risk checks on held positions
            # (Conservative stop-before-TP; respects A-share T+1; gap-through stop fill)
            # -----------------------------------------------------------------
            can_exit_this_bar = (
                shares > 0
                and not suspended
                and ((not spec.t_plus_one) or (entry_day_key != cur_day_key))
            )
            if can_exit_this_bar and not is_limit_locked(row, prev_close, spec, "SELL"):
                stop_candidates: List[tuple[float, str]] = []
                if stop_loss_pct:
                    stop_candidates.append((entry_price * (1.0 - float(stop_loss_pct)), "STOP_LOSS"))
                if breakeven_stop_active:
                    stop_candidates.append((entry_price, "BREAKEVEN_STOP"))
                if trailing_stop_pct and peak_since_entry > 0:
                    stop_candidates.append((peak_since_entry * (1.0 - float(trailing_stop_pct)), "TRAILING_STOP"))

                active_stop_px: Optional[float] = None
                active_stop_reason: Optional[str] = None
                if stop_candidates:
                    # Highest stop price is the tightest protective stop
                    active_stop_px, active_stop_reason = max(stop_candidates, key=lambda x: x[0])

                if active_stop_px is not None and low_p <= active_stop_px:
                    # Gap-aware stop execution: if bar opened below stop, fill at open_p, not stop_px!
                    raw_stop_fill = min(open_p, active_stop_px)
                    leg = compute_leg_execution(
                        side="SELL",
                        desired_qty=shares,
                        raw_exec_price=raw_stop_fill,
                        bar_volume=vol_p,
                        spec=spec,
                        realistic_costs=realistic_costs,
                        custom_commission=commission_per_trade * cost_multiplier,
                        custom_slippage_pct=slippage_pct * cost_multiplier,
                    )
                    pnl = leg["notional"] - (leg["qty"] * entry_price) - entry_fee_remaining - leg["fee"]
                    pnl_pct = (pnl / max(leg["qty"] * entry_price, 1e-9)) * 100.0
                    cash += leg["notional"] - leg["fee"]
                    trades.append(
                        {
                            "symbol": symbol,
                            "round_trip_id": active_rt_id,
                            "action": "SELL",
                            "side": "BUY_SELL",
                            "exit_reason": active_stop_reason,
                            "date": cur_label,
                            "entry_date": entry_date,
                            "exit_date": cur_label,
                            "entry_price": round(entry_price, 4),
                            "exit_price": round(leg["fill_price"], 4),
                            "price": round(leg["fill_price"], 4),
                            "shares": round(leg["qty"], 6) if is_crypto else int(round(leg["qty"])),
                            "amount": round(leg["notional"], 2),
                            "pnl": round(pnl, 2),
                            "pnl_pct": round(pnl_pct, 2),
                            "commission": round(leg["fee"], 2),
                            "slippage": round(leg["slippage_cost"], 2),
                            "cash_after": round(cash, 2),
                        }
                    )
                    shares = 0.0
                    entry_price = 0.0
                    entry_fee_remaining = 0.0
                    entry_date = None
                    entry_day_key = None
                    peak_since_entry = 0.0
                    partial_taken = False
                    breakeven_stop_active = False
                    active_rt_id = None
                    cooldown_left = cooldown_n
                    pending_signal = 0
                else:
                    # Partial T1 check (only if stop was NOT touched on this bar)
                    if (
                        partial_tp_pct
                        and not partial_taken
                        and (not take_profit_pct or partial_tp_pct < take_profit_pct)
                    ):
                        t1_px = entry_price * (1.0 + float(partial_tp_pct))
                        if high_p >= t1_px:
                            raw_part_qty = shares * partial_ratio
                            sell_qty = (
                                round(raw_part_qty, 6)
                                if is_crypto
                                else round_buy_quantity(raw_part_qty, spec)
                            )
                            rem_qty = shares - sell_qty
                            if sell_qty > 0 and rem_qty >= (1e-6 if is_crypto else spec.min_buy_qty):
                                raw_t1_fill = max(open_p, t1_px)
                                leg = compute_leg_execution(
                                    side="SELL",
                                    desired_qty=sell_qty,
                                    raw_exec_price=raw_t1_fill,
                                    bar_volume=vol_p,
                                    spec=spec,
                                    realistic_costs=realistic_costs,
                                    custom_commission=commission_per_trade * cost_multiplier,
                                    custom_slippage_pct=slippage_pct * cost_multiplier,
                                )
                                alloc_entry_fee = entry_fee_remaining * (sell_qty / shares)
                                entry_fee_remaining = max(0.0, entry_fee_remaining - alloc_entry_fee)
                                pnl = leg["notional"] - (sell_qty * entry_price) - alloc_entry_fee - leg["fee"]
                                pnl_pct = (pnl / max(sell_qty * entry_price, 1e-9)) * 100.0
                                cash += leg["notional"] - leg["fee"]
                                shares = round(rem_qty, 8) if is_crypto else float(int(round(rem_qty)))
                                partial_taken = True
                                breakeven_stop_active = True
                                trades.append(
                                    {
                                        "symbol": symbol,
                                        "round_trip_id": active_rt_id,
                                        "action": "SELL_PARTIAL",
                                        "side": "BUY_SELL",
                                        "exit_reason": "PARTIAL_TP_T1",
                                        "date": cur_label,
                                        "entry_date": entry_date,
                                        "exit_date": cur_label,
                                        "entry_price": round(entry_price, 4),
                                        "exit_price": round(leg["fill_price"], 4),
                                        "price": round(leg["fill_price"], 4),
                                        "shares": sell_qty if is_crypto else int(round(sell_qty)),
                                        "amount": round(leg["notional"], 2),
                                        "pnl": round(pnl, 2),
                                        "pnl_pct": round(pnl_pct, 2),
                                        "commission": round(leg["fee"], 2),
                                        "slippage": round(leg["slippage_cost"], 2),
                                        "cash_after": round(cash, 2),
                                    }
                                )

                    # Full Take-Profit T2 check
                    if shares > 0 and take_profit_pct:
                        tp_px = entry_price * (1.0 + float(take_profit_pct))
                        if high_p >= tp_px:
                            raw_tp_fill = max(open_p, tp_px)
                            leg = compute_leg_execution(
                                side="SELL",
                                desired_qty=shares,
                                raw_exec_price=raw_tp_fill,
                                bar_volume=vol_p,
                                spec=spec,
                                realistic_costs=realistic_costs,
                                custom_commission=commission_per_trade * cost_multiplier,
                                custom_slippage_pct=slippage_pct * cost_multiplier,
                            )
                            pnl = leg["notional"] - (leg["qty"] * entry_price) - entry_fee_remaining - leg["fee"]
                            pnl_pct = (pnl / max(leg["qty"] * entry_price, 1e-9)) * 100.0
                            cash += leg["notional"] - leg["fee"]
                            trades.append(
                                {
                                    "symbol": symbol,
                                    "round_trip_id": active_rt_id,
                                    "action": "SELL",
                                    "side": "BUY_SELL",
                                    "exit_reason": "TAKE_PROFIT",
                                    "date": cur_label,
                                    "entry_date": entry_date,
                                    "exit_date": cur_label,
                                    "entry_price": round(entry_price, 4),
                                    "exit_price": round(leg["fill_price"], 4),
                                    "price": round(leg["fill_price"], 4),
                                    "shares": round(leg["qty"], 6) if is_crypto else int(round(leg["qty"])),
                                    "amount": round(leg["notional"], 2),
                                    "pnl": round(pnl, 2),
                                    "pnl_pct": round(pnl_pct, 2),
                                    "commission": round(leg["fee"], 2),
                                    "slippage": round(leg["slippage_cost"], 2),
                                    "cash_after": round(cash, 2),
                                }
                            )
                            shares = 0.0
                            entry_price = 0.0
                            entry_fee_remaining = 0.0
                            entry_date = None
                            entry_day_key = None
                            peak_since_entry = 0.0
                            partial_taken = False
                            breakeven_stop_active = False
                            active_rt_id = None
                            cooldown_left = cooldown_n
                            pending_signal = 0

            # Update trailing peak at end of bar `i` for bar `i + 1`
            if shares > 0:
                peak_since_entry = max(peak_since_entry, high_p, close_p)

            # -----------------------------------------------------------------
            # Phase C (Bar Close): Read causal signal `sig[i]` for bar `i + 1` open
            # -----------------------------------------------------------------
            sig = int(signals.iloc[i]) if i < len(signals) else 0
            if use_next_open:
                if sig == 1 and shares == 0 and cooldown_left == 0:
                    pending_signal = 1
                elif sig == -1 and shares > 0:
                    pending_signal = -1
            else:
                # Explicit legacy comparison mode ONLY (`fill_mode="same_close"`)
                if not suspended:
                    if sig == 1 and shares == 0 and cash > 0 and cooldown_left == 0 and not is_limit_locked(row, prev_close, spec, "BUY"):
                        buy_qty = round_buy_quantity((cash * 0.95) / max(close_p, 1e-9), spec)
                        if buy_qty > 0:
                            leg = compute_leg_execution(
                                side="BUY",
                                desired_qty=buy_qty,
                                raw_exec_price=close_p,
                                bar_volume=vol_p,
                                spec=spec,
                                realistic_costs=realistic_costs,
                                custom_commission=commission_per_trade * cost_multiplier,
                                custom_slippage_pct=slippage_pct * cost_multiplier,
                            )
                            if leg["qty"] > 0 and cash >= (leg["notional"] + leg["fee"]):
                                round_trip_seq += 1
                                active_rt_id = round_trip_seq
                                cash -= leg["notional"] + leg["fee"]
                                shares = float(leg["qty"])
                                entry_price = float(leg["fill_price"])
                                entry_fee_remaining = float(leg["fee"])
                                entry_date = cur_label
                                entry_day_key = cur_day_key
                                peak_since_entry = entry_price
                                trades.append(
                                    {
                                        "symbol": symbol,
                                        "round_trip_id": active_rt_id,
                                        "action": "BUY",
                                        "date": cur_label,
                                        "price": round(entry_price, 4),
                                        "shares": round(shares, 6) if is_crypto else int(round(shares)),
                                        "amount": round(leg["notional"], 2),
                                        "commission": round(leg["fee"], 2),
                                        "slippage": round(leg["slippage_cost"], 2),
                                        "cash_after": round(cash, 2),
                                        "pnl": None,
                                        "pnl_pct": None,
                                    }
                                )
                    elif sig == -1 and shares > 0 and ((not spec.t_plus_one) or (entry_day_key != cur_day_key)) and not is_limit_locked(row, prev_close, spec, "SELL"):
                        leg = compute_leg_execution(
                            side="SELL",
                            desired_qty=shares,
                            raw_exec_price=close_p,
                            bar_volume=vol_p,
                            spec=spec,
                            realistic_costs=realistic_costs,
                            custom_commission=commission_per_trade * cost_multiplier,
                            custom_slippage_pct=slippage_pct * cost_multiplier,
                        )
                        pnl = leg["notional"] - (leg["qty"] * entry_price) - entry_fee_remaining - leg["fee"]
                        pnl_pct = (pnl / max(leg["qty"] * entry_price, 1e-9)) * 100.0
                        cash += leg["notional"] - leg["fee"]
                        trades.append(
                            {
                                "symbol": symbol,
                                "round_trip_id": active_rt_id,
                                "action": "SELL",
                                "side": "BUY_SELL",
                                "exit_reason": "SIGNAL_EXIT",
                                "date": cur_label,
                                "entry_date": entry_date,
                                "exit_date": cur_label,
                                "entry_price": round(entry_price, 4),
                                "exit_price": round(leg["fill_price"], 4),
                                "price": round(leg["fill_price"], 4),
                                "shares": round(leg["qty"], 6) if is_crypto else int(round(leg["qty"])),
                                "amount": round(leg["notional"], 2),
                                "pnl": round(pnl, 2),
                                "pnl_pct": round(pnl_pct, 2),
                                "commission": round(leg["fee"], 2),
                                "slippage": round(leg["slippage_cost"], 2),
                                "cash_after": round(cash, 2),
                            }
                        )
                        shares = 0.0
                        entry_price = 0.0
                        entry_fee_remaining = 0.0
                        active_rt_id = None
                        cooldown_left = cooldown_n

            # End-of-bar portfolio mark-to-market
            port_val = cash + (shares * close_p)
            point: Dict[str, Any] = {
                "date": cur_label,
                "equity": round(port_val, 2),
                "cash": round(cash, 2),
                "position_value": round(shares * close_p, 2),
            }

            if benchmark_source == "INDEX_BARS":
                if cur_day_key in bench_by_date:
                    last_bench_val = round(initial_capital * (bench_by_date[cur_day_key] / bench_initial), 2)
                    point["benchmark"] = last_bench_val
                else:
                    point["benchmark"] = last_bench_val
            else:
                point["benchmark"] = round(initial_capital * (close_p / initial_price), 2)

            equity_series.append(point)

        metrics = BacktestMetricsCalculator.calculate(
            equity_series,
            trades,
            initial_capital,
            risk_free_rate=rf_rate,
            benchmark_source=benchmark_source,
            benchmark_symbol=benchmark_label,
            periods_per_year=periods_per_year,
            n_trials=n_trials,
            trials_sharpe_std=trials_sharpe_std,
        )
        metrics["open_position_at_end"] = shares > 0
        metrics["blocked_fills_count"] = blocked_fills_count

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
                "family": strat_meta.get("family"),
                "economic_rationale": strat_meta.get("economic_rationale"),
                "params": params,
            },
            "execution_rules": {
                "fill_mode": "NEXT_OPEN" if use_next_open else "SAME_CLOSE",
                "market": spec.market,
                "currency": spec.currency,
                "t_plus_one": spec.t_plus_one,
                "price_limit_pct": spec.price_limit_pct,
                "min_buy_qty": spec.min_buy_qty,
                "realistic_costs": realistic_costs,
                "cost_multiplier": cost_multiplier,
                "max_bar_volume_pct": spec.max_bar_volume_pct,
                "interval": interval,
                "cooldown_bars": cooldown_n,
                "trailing_stop_pct": trailing_stop_pct,
                "partial_tp_pct": partial_tp_pct,
                "partial_tp_ratio": partial_ratio if partial_tp_pct else None,
                "closed_bars_only": closed_bars_only,
                "blocked_fills_count": blocked_fills_count,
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
