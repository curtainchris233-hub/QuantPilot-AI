"""Causal signals, next-open execution and horizon statistics."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from backtest.execution_model import (
    ExecutionDiagnosticsTracker,
    compute_leg_execution,
    is_bar_suspended,
    is_limit_locked,
    next_open_entry,
    resolve_intrabar_stop_and_target,
    resolve_market_execution_spec,
    round_trip_cost_ratio,
)
from quant_core import indicators as qind
from quant_core.markets import (
    normalize_interval_token,
    normalize_market_code,
    periods_per_year_for,
    risk_free_rate_for,
)
from strategy_spec.schema_v2 import RiskConfig

from .canonical import CANONICAL_STRATEGIES
from .models import MIN_SAMPLE_FOR_RATE


# =============================================================================
# Causal Signal Generators & Deterministic ExecutionModel Backtester
# =============================================================================


def _generate_canonical_signals(
    strategy_id: str,
    df: pd.DataFrame,
) -> Tuple[pd.Series, pd.Series, pd.Series, RiskConfig]:
    """Generate strictly causal (entry_flags, exit_flags, atr_14, risk) via `quant_core.indicators`."""
    closes = pd.to_numeric(df["close"], errors="coerce").astype(float)
    opens = pd.to_numeric(df["open"], errors="coerce").astype(float)
    lows = pd.to_numeric(df["low"], errors="coerce").astype(float)
    atr_14 = qind.atr(df, length=14)
    idx = df.index

    cfg = CANONICAL_STRATEGIES.get(strategy_id)
    if cfg is None:
        raise ValueError(f"Unknown canonical strategy_id: {strategy_id!r}")
    risk: RiskConfig = cfg["spec"].risk

    if strategy_id == "A1_TSMOM_EMA_ADX":
        ema_fast = qind.ema(closes, length=12)
        ema_slow = qind.ema(closes, length=34)
        adx_val = qind.adx(df, length=14)["adx"]
        donch = qind.donchian_channel(df, length=10)
        entry = (
            (ema_fast > ema_slow)
            & (closes > ema_fast)
            & (adx_val >= 20.0)
            & ((closes - ema_fast) <= 2.5 * atr_14)
        )
        exit_sig = (ema_fast < ema_slow) | (closes < donch["lower"])
    elif strategy_id == "B1_SWING_3_5D_ATR":
        ema_10 = qind.ema(closes, length=10)
        ema_20 = qind.ema(closes, length=20)
        rsi_14 = qind.rsi(closes, length=14)
        vr = qind.volume_ratio(df, short_win=5, long_win=20)
        mom_4 = closes.diff(4)
        entry = (
            (closes > ema_10)
            & (ema_10 > ema_20)
            & (rsi_14 <= 78.0)
            & (vr >= 1.05)
            & (mom_4 >= 0.75 * atr_14)
        )
        exit_sig = closes < ema_10
    elif strategy_id == "D1_TTM_SQUEEZE_ORB":
        sq = qind.ttm_squeeze(df, bb_len=20, bb_mult=2.0, kc_len=20, kc_mult=1.5)
        donch = qind.donchian_channel(df, length=15)
        ema_20 = qind.ema(closes, length=20)
        ema_50 = qind.ema(closes, length=50)
        vr = qind.volume_ratio(df, short_win=1, long_win=20)
        recent_sq = sq["squeeze_on"].rolling(6, min_periods=1).max().shift(1).fillna(0.0) > 0.0
        entry = (
            (closes >= ema_50)
            & (sq["squeeze_release"] | (recent_sq & (closes > donch["upper"])))
            & (vr >= 1.05)
        )
        exit_sig = closes < ema_20
    elif strategy_id == "C1_RSI_ZSCORE_MR":
        sma_50 = qind.sma(closes, length=50)
        ema_10 = qind.ema(closes, length=10)
        rsi_14 = qind.rsi(closes, length=14)
        z_20 = qind.rolling_zscore(closes, length=20)
        entry = (closes > sma_50) & ((rsi_14 < 38.0) | (z_20 <= -1.4))
        exit_sig = (closes > ema_10) | (rsi_14 >= 60.0)
    elif strategy_id == "E1_CAUSAL_STRUCTURE":
        ema_50 = qind.ema(closes, length=50)
        prior_low = qind.donchian_channel(df, length=10)["lower"]
        vr = qind.volume_ratio(df, short_win=1, long_win=20)
        entry = (closes > ema_50) & (lows < prior_low) & (closes > prior_low) & (vr >= 1.0)
        exit_sig = closes < ema_50
    elif strategy_id == "F1_VWAP_CMF_PROXY":
        vwap_20 = qind.rolling_vwap(df, length=20)
        ema_20 = qind.ema(closes, length=20)
        ema_50 = qind.ema(closes, length=50)
        cmf_20 = qind.cmf(df, length=20)
        vr = qind.volume_ratio(df, short_win=5, long_win=20)
        rsi_14 = qind.rsi(closes, length=14)
        entry = (
            (closes > vwap_20)
            & (ema_20 > ema_50)
            & (cmf_20 >= 0.02)
            & (vr >= 1.0)
            & (rsi_14 >= 48.0)
            & (rsi_14 <= 74.0)
        )
        exit_sig = (closes < vwap_20) & (cmf_20 < -0.02)
    elif strategy_id == "H1_FREE_PEAD":
        atr_pct = atr_14 / closes.replace(0.0, np.nan)
        ret_1 = closes.pct_change(1)
        vr = qind.volume_ratio(df, short_win=1, long_win=20)
        ema_20 = qind.ema(closes, length=20)
        entry = (ret_1 >= 1.2 * atr_pct) & (closes > opens) & (vr >= 1.5)
        exit_sig = closes < ema_20
    else:
        raise ValueError(f"Unsupported canonical strategy: {strategy_id!r}")

    return (
        entry.fillna(False).astype(bool).reindex(idx, fill_value=False),
        exit_sig.fillna(False).astype(bool).reindex(idx, fill_value=False),
        atr_14,
        risk,
    )


def _simulate_causal_next_open(
    *,
    symbol: str,
    df: pd.DataFrame,
    dates: Sequence[str],
    entry_flags: np.ndarray,
    exit_flags: np.ndarray,
    atr_arr: np.ndarray,
    initial_capital: float,
    stop_loss_atr_mult: float,
    take_profit_r_mult: float,
    max_holding_bars: int,
    cost_multiplier: float,
    max_bar_volume_pct: float,
    interval: str,
) -> Dict[str, Any]:
    """Deterministic `NEXT_OPEN` simulation routed 100% through `backend/backtest/execution_model.py`."""
    n = len(df)
    opens = df["open"].to_numpy(dtype=np.float64)
    highs = df["high"].to_numpy(dtype=np.float64)
    lows = df["low"].to_numpy(dtype=np.float64)
    closes = df["close"].to_numpy(dtype=np.float64)
    vols = (
        df["volume"].to_numpy(dtype=np.float64)
        if "volume" in df.columns
        else np.full(n, 1_000_000.0, dtype=np.float64)
    )

    realistic = float(cost_multiplier) > 0.0
    spec = resolve_market_execution_spec(
        symbol,
        cost_multiplier=max(0.0, float(cost_multiplier)),
        max_bar_volume_pct=float(max_bar_volume_pct),
    )
    diag = ExecutionDiagnosticsTracker()

    cash = float(initial_capital)
    qty = 0.0
    entry_fill_price = 0.0
    entry_bar_idx = -1
    entry_day = ""
    entry_date = ""
    entry_fee = 0.0
    entry_slip = 0.0
    stop_price: Optional[float] = None
    target_price: Optional[float] = None
    risk_dollars = 0.0

    pending_entry = False
    pending_entry_atr = 0.0
    pending_exit = False
    pending_exit_reason = ""

    trades: List[Dict[str, Any]] = []
    equity_points: List[Dict[str, Any]] = []
    equity_series: List[float] = []
    total_fees = 0.0
    total_slippage = 0.0

    bench_base = closes[0] if n > 0 and closes[0] > 0 else 1.0
    peak_equity = float(initial_capital)
    max_dd_pct = 0.0

    def _close_position(
        *,
        bar_idx: int,
        raw_px: float,
        reason: str,
    ) -> None:
        nonlocal cash, qty, entry_fill_price, entry_bar_idx, entry_day, entry_date
        nonlocal entry_fee, entry_slip, stop_price, target_price, risk_dollars
        nonlocal total_fees, total_slippage

        leg = compute_leg_execution(
            side="SELL",
            desired_qty=qty,
            raw_exec_price=raw_px,
            bar_volume=float(vols[bar_idx]),
            spec=spec,
            realistic_costs=realistic,
            custom_commission=0.0,
            custom_slippage_pct=0.0,
            enforce_volume_cap=True,
        )
        diag.record_leg("SELL", leg)
        sold_qty = float(leg["qty"])
        if sold_qty <= 0.0:
            return

        proceeds = float(leg["notional"]) - float(leg["fee"])
        cash += proceeds
        exit_fee = float(leg["fee"])
        exit_slip = float(leg["slippage_cost"])
        total_fees += exit_fee
        total_slippage += exit_slip

        frac = min(1.0, sold_qty / max(qty, 1e-12))
        alloc_entry_cost = entry_fill_price * sold_qty + entry_fee * frac
        net_pnl = proceeds - alloc_entry_cost
        alloc_risk = risk_dollars * frac
        r_mult = round(net_pnl / alloc_risk, 3) if alloc_risk > 1e-9 else None

        trades.append(
            {
                "entry_date": entry_date,
                "exit_date": dates[bar_idx],
                "entry_price": round(entry_fill_price, 4),
                "exit_price": round(float(leg["fill_price"]), 4),
                "qty": round(sold_qty, 6),
                "net_pnl": round(net_pnl, 2),
                "r_multiple": r_mult,
                "fee": round(entry_fee * frac + exit_fee, 4),
                "slippage_cost": round(entry_slip * frac + exit_slip, 4),
                "exit_reason": reason,
                "holding_bars": max(1, bar_idx - entry_bar_idx),
            }
        )

        qty = max(0.0, qty - sold_qty)
        if qty <= 1e-9:
            qty = 0.0
            entry_fill_price = 0.0
            entry_bar_idx = -1
            entry_day = ""
            entry_date = ""
            entry_fee = 0.0
            entry_slip = 0.0
            stop_price = None
            target_price = None
            risk_dollars = 0.0

    for i in range(n):
        bar_dict = {
            "open": float(opens[i]),
            "high": float(highs[i]),
            "low": float(lows[i]),
            "close": float(closes[i]),
            "volume": float(vols[i]),
        }
        prev_close = float(closes[i - 1]) if i > 0 else None
        day_key = str(dates[i])[:10]
        suspended = is_bar_suspended(bar_dict)

        # 1. Execute scheduled NEXT_OPEN orders from bar i-1
        if pending_exit and qty > 0.0:
            can_sell_t1 = (not spec.t_plus_one) or (day_key > entry_day)
            if not suspended and can_sell_t1 and not is_limit_locked(bar_dict, prev_close, spec, "SELL"):
                _close_position(bar_idx=i, raw_px=float(opens[i]), reason=pending_exit_reason or "SIGNAL_EXIT")
                if qty <= 0.0:
                    pending_exit = False
                    pending_exit_reason = ""

        if pending_entry and qty <= 0.0:
            pending_entry = False
            if not suspended and not is_limit_locked(bar_dict, prev_close, spec, "BUY"):
                leg = next_open_entry(
                    cash=cash,
                    price=float(opens[i]),
                    volume=float(vols[i]),
                    spec=spec,
                    realistic_costs=realistic,
                    commission=0.0,
                    slippage_pct=0.0,
                    cost_multiplier=max(0.0, float(cost_multiplier)),
                )
                if leg is not None:
                    diag.record_leg("BUY", leg)
                if leg is not None and float(leg["qty"]) > 0.0:
                    total_buy_cost = float(leg["notional"]) + float(leg["fee"])
                    if total_buy_cost <= cash + 1e-6:
                        cash -= total_buy_cost
                        qty = float(leg["qty"])
                        entry_fill_price = float(leg["fill_price"])
                        entry_bar_idx = i
                        entry_day = day_key
                        entry_date = dates[i]
                        entry_fee = float(leg["fee"])
                        entry_slip = float(leg["slippage_cost"])
                        total_fees += entry_fee
                        total_slippage += entry_slip

                        eff_atr = (
                            pending_entry_atr
                            if (math.isfinite(pending_entry_atr) and pending_entry_atr > 0.0)
                            else entry_fill_price * 0.02
                        )
                        stop_dist = max(stop_loss_atr_mult * eff_atr, entry_fill_price * 0.005)
                        stop_price = max(0.01, entry_fill_price - stop_dist)
                        target_price = entry_fill_price + take_profit_r_mult * stop_dist
                        risk_dollars = stop_dist * qty

        # 2. Intrabar stop / target resolution via execution_model.py
        if qty > 0.0:
            can_sell_t1 = (not spec.t_plus_one) or (day_key > entry_day)
            if can_sell_t1 and not suspended:
                res = resolve_intrabar_stop_and_target(
                    open_price=float(opens[i]),
                    high_price=float(highs[i]),
                    low_price=float(lows[i]),
                    close_price=float(closes[i]),
                    stop_price=stop_price,
                    target_price=target_price,
                    side="LONG",
                )
                diag.record_intrabar_resolution(res)
                if res["outcome"] in ("STOP_FIRST", "TARGET_FIRST") and res["raw_fill_price"] is not None:
                    if not is_limit_locked(bar_dict, prev_close, spec, "SELL"):
                        _close_position(
                            bar_idx=i,
                            raw_px=float(res["raw_fill_price"]),
                            reason=str(res["resolution_rule"]),
                        )

        # 3. Mark-to-market equity normalized to 100.0 on bar 0
        equity_val = cash + qty * float(closes[i])
        if equity_val > peak_equity:
            peak_equity = equity_val
        dd_pct = ((equity_val - peak_equity) / peak_equity) * 100.0 if peak_equity > 0 else 0.0
        if dd_pct < max_dd_pct:
            max_dd_pct = dd_pct

        equity_series.append(equity_val)
        equity_points.append(
            {
                "date": dates[i],
                "equity": round((equity_val / initial_capital) * 100.0, 4),
                "benchmark": round((float(closes[i]) / bench_base) * 100.0, 4),
                "drawdown_pct": round(dd_pct, 4),
                "position_qty": round(qty, 6),
            }
        )

        # 4. Evaluate causal signals on CLOSED bar i for NEXT_OPEN on bar i+1
        if qty > 0.0:
            if (i - entry_bar_idx) >= max_holding_bars:
                pending_exit = True
                pending_exit_reason = "MAX_HOLDING_BARS"
            elif bool(exit_flags[i]):
                pending_exit = True
                pending_exit_reason = "SIGNAL_EXIT"
        else:
            if bool(entry_flags[i]):
                pending_entry = True
                pending_entry_atr = float(atr_arr[i]) if i < len(atr_arr) else float("nan")

    # Compute summary performance metrics
    final_equity = equity_series[-1] if equity_series else initial_capital
    total_return_pct = ((final_equity / initial_capital) - 1.0) * 100.0

    mkt_code = normalize_market_code(symbol)
    ppy = periods_per_year_for(mkt_code, normalize_interval_token(interval))
    rf = risk_free_rate_for(mkt_code)

    sharpe_ratio: Optional[float] = None
    if len(equity_series) >= 5:
        eq_arr = np.asarray(equity_series, dtype=np.float64)
        bar_rets = np.diff(eq_arr) / np.where(eq_arr[:-1] > 1e-12, eq_arr[:-1], np.nan)
        bar_rets = bar_rets[np.isfinite(bar_rets)]
        if len(bar_rets) >= 3:
            bar_rf = (1.0 + rf) ** (1.0 / float(max(1, ppy))) - 1.0
            ex = bar_rets - bar_rf
            sd = float(np.std(ex, ddof=1))
            if sd > 1e-12:
                sharpe_ratio = round(float(np.mean(ex) / sd) * math.sqrt(float(ppy)), 3)

    closed_n = len(trades)
    wins = sum(1 for t in trades if float(t["net_pnl"]) > 0.0)
    win_rate_pct = round((wins / closed_n) * 100.0, 2) if closed_n >= MIN_SAMPLE_FOR_RATE else None
    r_vals = [float(t["r_multiple"]) for t in trades if t.get("r_multiple") is not None]
    avg_r = round(float(np.mean(r_vals)), 3) if r_vals else None

    return {
        "return_pct": round(total_return_pct, 4),
        "sharpe_ratio": sharpe_ratio,
        "max_drawdown_pct": round(max_dd_pct, 4),
        "closed_trade_count": closed_n,
        "win_rate_pct": win_rate_pct,
        "avg_r_multiple": avg_r,
        "total_fees": round(total_fees, 4),
        "total_slippage": round(total_slippage, 4),
        "equity_curve": equity_points,
        "trades": trades,
        "diagnostics": diag.to_dict(),
    }


def _compute_horizon_summary(
    *,
    symbol: str,
    opens: np.ndarray,
    closes: np.ndarray,
    entry_flags: np.ndarray,
    initial_capital: float,
) -> List[Dict[str, Any]]:
    """Compute strictly causal 1/3/5-bar forward executable returns from `NEXT_OPEN` (`opens[t+1]`)."""
    n = len(opens)
    ref_price = float(np.nanmedian(closes)) if n > 0 else 100.0
    rt_cost = float(
        round_trip_cost_ratio(
            symbol,
            cost_multiplier=1.0,
            notional=initial_capital,
            price=max(0.01, ref_price),
        )["round_trip_pct"]
    )

    out: List[Dict[str, Any]] = []
    for horizon in (1, 3, 5):
        gross_rets: List[float] = []
        net_rets: List[float] = []
        for t in range(n):
            if not bool(entry_flags[t]):
                continue
            entry_idx = t + 1
            exit_idx = t + horizon
            if entry_idx >= n or exit_idx >= n:
                continue
            entry_px = float(opens[entry_idx])
            exit_px = float(closes[exit_idx])
            if not (math.isfinite(entry_px) and math.isfinite(exit_px) and entry_px > 0.0):
                continue
            g_ret = (exit_px - entry_px) / entry_px
            n_ret = g_ret - rt_cost
            gross_rets.append(g_ret * 100.0)
            net_rets.append(n_ret * 100.0)

        sample_n = len(net_rets)
        if sample_n > 0:
            avg_gross = round(float(np.mean(gross_rets)), 4)
            avg_net = round(float(np.mean(net_rets)), 4)
            med_net = round(float(np.median(net_rets)), 4)
            win_rate = (
                round(sum(1 for r in net_rets if r > 0.0) / sample_n * 100.0, 2)
                if sample_n >= MIN_SAMPLE_FOR_RATE
                else None
            )
        else:
            avg_gross = None
            avg_net = None
            med_net = None
            win_rate = None

        out.append(
            {
                "horizon_bars": horizon,
                "sample_count": sample_n,
                "sample_sufficient": sample_n >= MIN_SAMPLE_FOR_RATE,
                "avg_gross_return_pct": avg_gross,
                "avg_net_return_pct": avg_net,
                "median_net_return_pct": med_net,
                "win_rate_pct": win_rate,
            }
        )
    return out
