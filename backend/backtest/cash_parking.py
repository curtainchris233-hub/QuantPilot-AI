"""Zero-Lookahead Core-Satellite SMA200 Dynamic Cash-Parking & Rotation Engine (`v3.7` PR-A).

Solves the classic single-stock / tactical strategy "cash drag" problem without look-ahead leakage:
1. Single-Satellite + SMA200 Cash-Parking (`mode="single"`):
   - Runs any registered QuantPilot strategy on the target satellite asset.
   - Whenever the satellite strategy is flat at close of bar `t - 1`, idle capital parks on bar `t`
     into `parking_symbol` (e.g. `QQQ`, `SPY`, `2800.HK`, `510300.SS`) IF AND ONLY IF causal
     `parking_close[t - 1] > SMA(parking_close[:t], sma_window)`.
   - Otherwise idle capital stays in Defensive Cash earning `risk_free_annual_pct` (default `0.0%`).
2. Multi-Satellite Top-K Rotation + SMA200 Cash-Parking (`mode="rotation"`):
   - Every `rebalance_days` bars, ranks candidate `satellite_symbols` strictly using causal `t - 1`
     risk-adjusted momentum (`ret_20d / vol_20d` gated by `close > SMA60` and `ret_20d > 0`).
   - Allocates `1 / top_k` per qualifying satellite; any unallocated slot parks into `parking_symbol`
     when `parking_close[t - 1] > SMA200[t - 1]`, else Defensive Cash.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Literal, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from backtest.engine import BacktestEngine, _is_crypto_symbol
from backtest.execution_model import (
    EXECUTION_MODEL_VERSION,
    MarketExecutionSpec,
    compute_leg_execution,
    resolve_market_execution_spec,
)
from backtest.metrics import BacktestMetricsCalculator

ParkingMode = Literal["single", "rotation"]


def default_parking_symbol_for_market(symbol: str) -> str:
    """Pick market-consistent liquid broad ETF for cash parking when caller omits `parking_symbol`."""
    s = (symbol or "").strip().upper()
    if s.endswith(".HK"):
        return "2800.HK"
    if s.endswith((".SH", ".SS", ".SZ", ".BJ")):
        return "000300.SH"
    return "QQQ"


def _clean_daily_df(bars: Sequence[Dict[str, Any]]) -> pd.DataFrame:
    rows: List[Dict[str, Any]] = []
    for b in bars or ():
        if not isinstance(b, dict):
            continue
        d_raw = str(b.get("date") or b.get("time") or b.get("label") or "")[:10]
        if len(d_raw) < 8:
            continue
        try:
            c = float(b["close"])
            o = float(b.get("open", c))
            h = float(b.get("high", max(o, c)))
            l = float(b.get("low", min(o, c)))
            v = float(b.get("volume", 0.0) or 0.0)
        except (KeyError, TypeError, ValueError):
            continue
        if not (math.isfinite(c) and c > 0):
            continue
        rows.append({"date_str": d_raw, "open": o, "high": h, "low": l, "close": c, "volume": max(0.0, v)})
    if not rows:
        return pd.DataFrame(columns=["date_str", "open", "high", "low", "close", "volume"])
    df = pd.DataFrame(rows).drop_duplicates(subset=["date_str"], keep="last")
    return df.sort_values("date_str", kind="mergesort").reset_index(drop=True)


def _prepare_causal_parking_lookup(
    parking_bars: Sequence[Dict[str, Any]],
    sma_window: int = 200,
) -> Tuple[pd.DataFrame, int]:
    """Compute strictly causal close, daily return, and SMA regime on full `parking_bars` history."""
    p_df = _clean_daily_df(parking_bars)
    req_win = max(20, min(int(sma_window or 200), 300))
    if p_df.empty:
        return p_df, req_win

    # Honest window adaptation when upstream history has fewer than 200 bars (e.g. short test slices)
    n = len(p_df)
    eff_win = req_win if n >= req_win else (100 if n >= 100 else (50 if n >= 50 else max(10, n // 2)))
    closes = p_df["close"].astype(float)
    sma = closes.rolling(window=eff_win, min_periods=eff_win).mean()
    p_df["sma"] = sma
    p_df["bull_regime"] = (closes > sma) & sma.notna()
    p_df["ret_1d"] = closes.pct_change(1).fillna(0.0)
    return p_df, eff_win


def _align_parking_to_dates(
    target_dates: Sequence[str],
    p_df: pd.DataFrame,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Align parking ETF close, causal 1d return, and bull regime onto `target_dates` via backward merge_asof.

    Never peeks into future dates: if a target date is a holiday on the parking venue,
    uses the most recent prior close (`ret_on_date = 0.0`).
    """
    m = len(target_dates)
    if m == 0 or p_df.empty:
        return np.zeros(m, dtype=float), np.zeros(m, dtype=bool), np.zeros(m, dtype=float)

    left = pd.DataFrame({"date_dt": pd.to_datetime(list(target_dates)), "date_str": list(target_dates)})
    right = p_df.copy()
    right["date_dt"] = pd.to_datetime(right["date_str"])
    merged = pd.merge_asof(
        left.sort_values("date_dt"),
        right[["date_dt", "date_str", "close", "bull_regime"]].rename(columns={"date_str": "park_date"}),
        on="date_dt",
        direction="backward",
    )

    closes = merged["close"].ffill().to_numpy(dtype=float)
    valid = np.isfinite(closes) & (closes > 0)
    park_ret = np.zeros(m, dtype=float)
    for i in range(1, m):
        if valid[i] and valid[i - 1]:
            park_ret[i] = (closes[i] / closes[i - 1]) - 1.0

    bull = merged["bull_regime"].fillna(False).to_numpy(dtype=bool)
    return park_ret, bull, np.where(valid, closes, np.nan)


def _align_parking_volumes(
    target_dates: Sequence[str],
    p_df: pd.DataFrame,
) -> np.ndarray:
    """Align causal bar volume of the parking asset onto `target_dates` via backward merge_asof."""
    m = len(target_dates)
    if m == 0 or p_df.empty or "volume" not in p_df.columns:
        return np.zeros(m, dtype=float)
    left = pd.DataFrame({"date_dt": pd.to_datetime(list(target_dates))})
    right = p_df[["date_str", "volume"]].copy()
    right["date_dt"] = pd.to_datetime(right["date_str"])
    merged = pd.merge_asof(
        left.sort_values("date_dt"),
        right[["date_dt", "volume"]],
        on="date_dt",
        direction="backward",
    )
    vols = merged["volume"].fillna(0.0).to_numpy(dtype=float)
    return np.where(np.isfinite(vols) & (vols > 0.0), vols, 0.0)


def _compute_execution_leg_cost(
    *,
    side: str,
    notional_value: float,
    exec_price: float,
    bar_volume: float,
    spec: MarketExecutionSpec,
    realistic_costs: bool = True,
    custom_commission: Optional[float] = None,
    custom_slippage_pct: Optional[float] = None,
) -> float:
    """Compute single-leg commission, statutory taxes, and slippage via unified `execution_model.py`."""
    if not math.isfinite(notional_value) or notional_value <= 0.0:
        return 0.0
    px = float(exec_price) if (math.isfinite(exec_price) and exec_price > 0.0) else 100.0
    qty = notional_value / px
    leg = compute_leg_execution(
        side=side,
        desired_qty=qty,
        raw_exec_price=px,
        bar_volume=max(0.0, float(bar_volume or 0.0)),
        spec=spec,
        realistic_costs=realistic_costs,
        custom_commission=(
            float(custom_commission) if custom_commission is not None else spec.min_commission
        ),
        custom_slippage_pct=(
            float(custom_slippage_pct) if custom_slippage_pct is not None else spec.base_slippage_pct
        ),
        enforce_volume_cap=False,
    )
    return float(leg["fee"]) + float(leg["slippage_cost"])


def run_cash_parking_backtest(
    *,
    mode: ParkingMode = "single",
    symbol: str = "NVDA",
    bars: Optional[Sequence[Dict[str, Any]]] = None,
    satellite_bars_map: Optional[Dict[str, Sequence[Dict[str, Any]]]] = None,
    parking_symbol: str = "QQQ",
    parking_bars: Optional[Sequence[Dict[str, Any]]] = None,
    strategy_id: str = "chanlun_structure",
    strategy_params: Optional[Dict[str, Any]] = None,
    sma_window: int = 200,
    top_k: int = 2,
    rebalance_days: int = 10,
    risk_free_annual_pct: float = 0.0,
    initial_capital: float = 100000.0,
    commission_per_trade: Optional[float] = None,
    slippage_pct: Optional[float] = None,
    realistic_costs: bool = True,
    cost_multiplier: float = 1.0,
    stop_loss_pct: Optional[float] = 0.06,
    take_profit_pct: Optional[float] = 0.15,
    cooldown_bars: int = 0,
    trailing_stop_pct: Optional[float] = None,
    partial_tp_pct: Optional[float] = None,
    closed_bars_only: bool = False,
) -> Dict[str, Any]:
    """Execute zero-lookahead Core-Satellite SMA200 Cash-Parking simulation (`single` or `rotation`)."""
    if initial_capital <= 0:
        raise ValueError("initial_capital must be > 0")
    from backtest.closed_bars import select_closed_bars

    # One closed-bar contract for both modes (`backtest.closed_bars`). Rotation used to
    # ignore the flag entirely; satellite and parking series are now selected the same way
    # as /api/backtest/run and /api/jobs.
    if closed_bars_only:
        bars = select_closed_bars(list(bars or []), symbol=symbol)
        satellite_bars_map = {
            sym: select_closed_bars(list(series or []), symbol=str(sym))
            for sym, series in (satellite_bars_map or {}).items()
        }
        parking_bars = select_closed_bars(list(parking_bars or []), symbol=parking_symbol)
        closed_bars_only = False  # already selected above; avoid a second filter pass

    rf_annual = max(-5.0, min(float(risk_free_annual_pct or 0.0), 15.0))
    p_df, eff_sma_win = _prepare_causal_parking_lookup(parking_bars or [], sma_window=sma_window)
    parking_available = not p_df.empty

    if mode == "rotation":
        return _run_rotation_cash_parking(
            satellite_bars_map=satellite_bars_map or {},
            parking_symbol=parking_symbol,
            p_df=p_df,
            eff_sma_win=eff_sma_win,
            requested_sma_win=int(sma_window or 200),
            top_k=top_k,
            rebalance_days=rebalance_days,
            rf_annual=rf_annual,
            initial_capital=initial_capital,
            commission_per_trade=commission_per_trade,
            slippage_pct=slippage_pct,
            realistic_costs=realistic_costs,
            cost_multiplier=cost_multiplier,
        )

    # --- Single-Satellite + SMA200 Cash-Parking ---
    sat_bars = list(bars or [])
    sat_spec = resolve_market_execution_spec(symbol, cost_multiplier=cost_multiplier)
    park_spec = resolve_market_execution_spec(parking_symbol, cost_multiplier=cost_multiplier)
    eff_sat_comm = float(commission_per_trade) if commission_per_trade is not None else sat_spec.min_commission
    eff_sat_slip = float(slippage_pct) if slippage_pct is not None else sat_spec.base_slippage_pct

    base_res = BacktestEngine.run_backtest(
        symbol=symbol,
        bars=sat_bars,
        strategy_id=strategy_id,
        strategy_params=strategy_params,
        initial_capital=initial_capital,
        commission_per_trade=eff_sat_comm,
        slippage_pct=eff_sat_slip,
        realistic_costs=realistic_costs,
        cost_multiplier=cost_multiplier,
        stop_loss_pct=stop_loss_pct,
        take_profit_pct=take_profit_pct,
        benchmark_bars=list(parking_bars or []) if parking_available else None,
        benchmark_symbol=parking_symbol if parking_available else None,
        cooldown_bars=cooldown_bars,
        trailing_stop_pct=trailing_stop_pct,
        partial_tp_pct=partial_tp_pct,
        closed_bars_only=closed_bars_only,
    )
    if not base_res.get("success"):
        return base_res

    eq_base = base_res["equity_curve"]
    n = len(eq_base)
    dates = [str(pt["date"])[:10] for pt in eq_base]
    is_crypto = _is_crypto_symbol(symbol)
    periods_per_year = 365 if is_crypto else 252
    rf_daily = (1.0 + rf_annual / 100.0) ** (1.0 / periods_per_year) - 1.0

    park_ret, park_bull, park_closes = _align_parking_to_dates(dates, p_df)
    park_vols = _align_parking_volumes(dates, p_df)

    # Extract causal daily unparked strategy return & end-of-day idle cash ratio
    unparked_eq = np.array([float(pt["equity"]) for pt in eq_base], dtype=float)
    unparked_pos = np.array([float(pt.get("position_value") or 0.0) for pt in eq_base], dtype=float)
    sat_active = unparked_pos > 1e-6

    parked_eq = np.zeros(n, dtype=float)
    parked_eq[0] = unparked_eq[0]
    regime_timeline: List[str] = ["SATELLITE" if sat_active[0] else "DEFENSIVE_CASH"]

    parked_etf_days = 0
    defensive_cash_days = 0
    satellite_days = 1 if sat_active[0] else 0
    parking_switches = 0
    switching_cost_total = 0.0
    prev_parked = False

    for t in range(1, n):
        base_prev = max(unparked_eq[t - 1], 1e-9)
        r_unparked_t = (unparked_eq[t] / base_prev) - 1.0

        # Strictly causal decision at close of `t - 1`:
        # Was capital sitting in cash at `t - 1` close, and was `parking_symbol` above SMA at `t - 1` close?
        idle_at_prev_close = not sat_active[t - 1]
        use_etf_t = bool(idle_at_prev_close and parking_available and park_bull[t - 1])

        fee_drag = 0.0
        # Charge switching friction via unified `execution_model.py` on BOTH
        # entry/exit of parked ETF AND liquidation of parked ETF into satellite.
        switch_legs: List[str] = []
        if use_etf_t and not prev_parked:
            switch_legs.append("BUY")
        elif (not use_etf_t) and prev_parked:
            switch_legs.append("SELL")
        if use_etf_t and sat_active[t]:
            switch_legs.append("SELL")

        if switch_legs:
            parking_switches += len(switch_legs)
            fee_cost = sum(
                _compute_execution_leg_cost(
                    side=leg_side,
                    notional_value=float(parked_eq[t - 1]),
                    exec_price=float(park_closes[t]),
                    bar_volume=float(park_vols[t]),
                    spec=park_spec,
                    realistic_costs=realistic_costs,
                    custom_commission=commission_per_trade,
                    custom_slippage_pct=slippage_pct,
                )
                for leg_side in switch_legs
            )
            switching_cost_total += fee_cost
            fee_drag = fee_cost / max(parked_eq[t - 1], 1e-9)

        if not idle_at_prev_close:
            satellite_days += 1
            r_total = r_unparked_t - fee_drag
            state_t = "SATELLITE"
        elif use_etf_t:
            parked_etf_days += 1
            # Includes `r_unparked_t` (0 when flat, or exact entry slippage/commission if satellite enters at `t` open/close)
            r_total = float(park_ret[t]) + r_unparked_t - fee_drag
            state_t = "SATELLITE" if sat_active[t] else "PARKED_ETF"
        else:
            defensive_cash_days += 1
            r_total = rf_daily + r_unparked_t - fee_drag
            state_t = "SATELLITE" if sat_active[t] else "DEFENSIVE_CASH"

        parked_eq[t] = max(1.0, parked_eq[t - 1] * (1.0 + r_total))
        prev_parked = use_etf_t and (not sat_active[t])
        regime_timeline.append(state_t)

    # Benchmark Buy & Hold curve (parking ETF if available, else asset buy & hold)
    bench_curve: List[Optional[float]] = []
    valid_p0 = next((float(c) for c in park_closes if math.isfinite(c) and c > 0), None)
    for t in range(n):
        if valid_p0 is not None and math.isfinite(park_closes[t]) and park_closes[t] > 0:
            bench_curve.append(round(initial_capital * (float(park_closes[t]) / valid_p0), 2))
        else:
            bench_curve.append(eq_base[t].get("benchmark"))

    parked_series: List[Dict[str, Any]] = []
    peaks = np.maximum.accumulate(parked_eq)
    dds = (parked_eq - peaks) / np.maximum(peaks, 1e-9) * 100.0
    for t in range(n):
        parked_series.append(
            {
                "date": dates[t],
                "equity": round(float(parked_eq[t]), 2),
                "unparked_equity": round(float(unparked_eq[t]), 2),
                "benchmark": bench_curve[t],
                "sleeve_state": regime_timeline[t],
                "drawdown_pct": round(float(dds[t]), 2),
            }
        )

    parked_metrics = BacktestMetricsCalculator.calculate(
        [{"date": pt["date"], "equity": pt["equity"], "benchmark": pt["benchmark"]} for pt in parked_series],
        base_res["trades"],
        initial_capital,
        benchmark_source="INDEX_BARS" if valid_p0 is not None else "BUY_AND_HOLD_SELF",
        benchmark_symbol=parking_symbol if valid_p0 is not None else symbol,
        periods_per_year=periods_per_year,
    )
    unparked_metrics = base_res["metrics"]

    total_ret = float(parked_metrics["total_return_pct"])
    unparked_ret = float(unparked_metrics["total_return_pct"])
    parking_contrib = round(total_ret - unparked_ret, 2)
    total_days = max(1, satellite_days + parked_etf_days + defensive_cash_days)

    return {
        "success": True,
        "mode": "single",
        "symbol": symbol,
        "satellite_symbols": [symbol],
        "strategy_id": strategy_id,
        "parking": {
            "symbol": parking_symbol,
            "available": parking_available,
            "requested_sma_window": int(sma_window or 200),
            "sma_window_used": eff_sma_win,
            "window_adapted": bool(eff_sma_win != int(sma_window or 200)),
            "risk_free_annual_pct": rf_annual,
            "parking_switches": parking_switches,
            "switching_cost_total": round(switching_cost_total, 2),
            "execution_model": EXECUTION_MODEL_VERSION,
        },
        "attribution": {
            "parked_total_return_pct": round(total_ret, 2),
            "unparked_return_pct": round(unparked_ret, 2),
            "parking_alpha_contribution_pct": parking_contrib,
            "parked_sharpe": parked_metrics["sharpe_ratio"],
            "unparked_sharpe": unparked_metrics["sharpe_ratio"],
            "parked_max_dd_pct": parked_metrics["max_drawdown_pct"],
            "unparked_max_dd_pct": unparked_metrics["max_drawdown_pct"],
            "satellite_active_days": satellite_days,
            "parked_etf_days": parked_etf_days,
            "defensive_cash_days": defensive_cash_days,
            "satellite_exposure_pct": round(satellite_days / total_days * 100.0, 1),
            "parked_etf_exposure_pct": round(parked_etf_days / total_days * 100.0, 1),
            "defensive_cash_exposure_pct": round(defensive_cash_days / total_days * 100.0, 1),
        },
        "parked_metrics": parked_metrics,
        "unparked_metrics": unparked_metrics,
        "equity_curve": parked_series,
    }


def _run_rotation_cash_parking(
    *,
    satellite_bars_map: Dict[str, Sequence[Dict[str, Any]]],
    parking_symbol: str,
    p_df: pd.DataFrame,
    eff_sma_win: int,
    requested_sma_win: int,
    top_k: int,
    rebalance_days: int,
    rf_annual: float,
    initial_capital: float,
    commission_per_trade: Optional[float],
    slippage_pct: Optional[float],
    realistic_costs: bool = True,
    cost_multiplier: float = 1.0,
) -> Dict[str, Any]:
    """Causal Top-K Satellite Momentum Rotation with SMA200 Cash-Parking for unfilled slots."""
    cleaned: Dict[str, pd.DataFrame] = {}
    for sym, raw in (satellite_bars_map or {}).items():
        if len(cleaned) >= 10:
            break
        df_s = _clean_daily_df(raw)
        if len(df_s) >= 40:
            cleaned[sym.upper()] = df_s

    if not cleaned:
        return {
            "success": False,
            "mode": "rotation",
            "gate_error": {
                "passed": False,
                "reason": "未提供至少 1 只具备 40 根以上日线的有效卫星标的。",
            },
        }

    # Build union sorted trading calendar across satellites
    all_dates = sorted({d for df_s in cleaned.values() for d in df_s["date_str"].tolist()})
    if len(all_dates) < 45:
        return {
            "success": False,
            "mode": "rotation",
            "gate_error": {
                "passed": False,
                "reason": "联合交易日历不足 45 个交易日，无法执行轮动回测。",
            },
        }

    m = len(all_dates)
    syms = list(cleaned.keys())
    k_slots = max(1, min(int(top_k or 2), len(syms), 5))
    reb_step = max(3, min(int(rebalance_days or 10), 60))
    rf_daily = (1.0 + rf_annual / 100.0) ** (1.0 / 252.0) - 1.0

    # Align each satellite via backward merge_asof (zero future leakage)
    close_mat = np.full((len(syms), m), np.nan, dtype=float)
    vol_mat = np.zeros((len(syms), m), dtype=float)
    ret_1d_mat = np.zeros((len(syms), m), dtype=float)
    score_mat = np.full((len(syms), m), -np.inf, dtype=float)

    base_dates_df = pd.DataFrame({"date_dt": pd.to_datetime(all_dates)})
    for idx_s, sym in enumerate(syms):
        df_s = cleaned[sym].copy()
        df_s["date_dt"] = pd.to_datetime(df_s["date_str"])
        merged = pd.merge_asof(
            base_dates_df,
            df_s[["date_dt", "close", "volume"]],
            on="date_dt",
            direction="backward",
        )
        c_s = merged["close"].ffill()
        c_arr = c_s.to_numpy(dtype=float)
        v_arr = merged["volume"].fillna(0.0).to_numpy(dtype=float)
        close_mat[idx_s] = c_arr
        vol_mat[idx_s] = np.where(np.isfinite(v_arr) & (v_arr > 0.0), v_arr, 0.0)
        for t in range(1, m):
            if math.isfinite(c_arr[t]) and math.isfinite(c_arr[t - 1]) and c_arr[t - 1] > 0:
                ret_1d_mat[idx_s, t] = (c_arr[t] / c_arr[t - 1]) - 1.0

        ret_20 = c_s.pct_change(20)
        sma_60 = c_s.rolling(60, min_periods=20).mean()
        vol_20 = c_s.pct_change(1).rolling(20, min_periods=10).std() * math.sqrt(252.0)
        eligible = (c_s > sma_60) & (ret_20 > 0.0) & sma_60.notna() & ret_20.notna()
        rk_score = ret_20 / vol_20.clip(lower=0.08)
        score_mat[idx_s] = np.where(eligible, rk_score.fillna(-np.inf), -np.inf)

    park_ret, park_bull, park_closes = _align_parking_to_dates(all_dates, p_df)
    park_vols = _align_parking_volumes(all_dates, p_df)
    parking_available = not p_df.empty
    sat_specs: Dict[str, MarketExecutionSpec] = {
        sym: resolve_market_execution_spec(sym, cost_multiplier=cost_multiplier) for sym in syms
    }
    park_spec = resolve_market_execution_spec(parking_symbol, cost_multiplier=cost_multiplier)

    parked_eq = np.zeros(m, dtype=float)
    unparked_eq = np.zeros(m, dtype=float)
    parked_eq[0] = initial_capital
    unparked_eq[0] = initial_capital

    active_weights = np.zeros(len(syms), dtype=float)
    regime_timeline: List[str] = ["DEFENSIVE_CASH"]
    rebalance_log: List[Dict[str, Any]] = []

    sat_slot_days = 0.0
    etf_slot_days = 0.0
    cash_slot_days = 0.0
    parking_switches = 0
    switching_cost_total = 0.0
    prev_etf_w = 0.0

    warmup = 25
    for t in range(1, m):
        sat_deltas = np.zeros(len(syms), dtype=float)
        # Rebalance decision strictly at close of `t - 1`
        if (t - 1) >= warmup and ((t - 1 - warmup) % reb_step == 0):
            scores_prev = score_mat[:, t - 1]
            qualifying = [i for i in np.argsort(-scores_prev) if math.isfinite(scores_prev[i]) and scores_prev[i] > -1e9]
            chosen = qualifying[:k_slots]
            new_w = np.zeros(len(syms), dtype=float)
            slot_w = 1.0 / k_slots
            for idx_s in chosen:
                new_w[idx_s] = slot_w
            sat_deltas = new_w - active_weights
            active_weights = new_w
            rebalance_log.append(
                {
                    "date": all_dates[t - 1],
                    "selected_symbols": [syms[i] for i in chosen],
                    "idle_weight": round(max(0.0, 1.0 - float(np.sum(new_w))), 3),
                    "parked_in_etf": bool(parking_available and park_bull[t - 1] and np.sum(new_w) < 0.999),
                }
            )

        sat_w = float(np.sum(active_weights))
        idle_w = max(0.0, 1.0 - sat_w)
        etf_w = idle_w if (idle_w > 1e-6 and parking_available and park_bull[t - 1]) else 0.0
        cash_w = max(0.0, idle_w - etf_w)

        sat_cost_parked = 0.0
        sat_cost_unparked = 0.0
        for idx_s, delta_w in enumerate(sat_deltas):
            if abs(delta_w) <= 1e-9:
                continue
            leg_side = "BUY" if delta_w > 0 else "SELL"
            s_spec = sat_specs[syms[idx_s]]
            s_px = float(close_mat[idx_s, t])
            s_vol = float(vol_mat[idx_s, t])
            sat_cost_parked += _compute_execution_leg_cost(
                side=leg_side,
                notional_value=float(parked_eq[t - 1]) * abs(float(delta_w)),
                exec_price=s_px,
                bar_volume=s_vol,
                spec=s_spec,
                realistic_costs=realistic_costs,
                custom_commission=commission_per_trade,
                custom_slippage_pct=slippage_pct,
            )
            sat_cost_unparked += _compute_execution_leg_cost(
                side=leg_side,
                notional_value=float(unparked_eq[t - 1]) * abs(float(delta_w)),
                exec_price=s_px,
                bar_volume=s_vol,
                spec=s_spec,
                realistic_costs=realistic_costs,
                custom_commission=commission_per_trade,
                custom_slippage_pct=slippage_pct,
            )

        park_cost = 0.0
        delta_etf = etf_w - prev_etf_w
        if abs(delta_etf) > 1e-6:
            parking_switches += 1
            park_cost = _compute_execution_leg_cost(
                side="BUY" if delta_etf > 0 else "SELL",
                notional_value=float(parked_eq[t - 1]) * abs(float(delta_etf)),
                exec_price=float(park_closes[t]),
                bar_volume=float(park_vols[t]),
                spec=park_spec,
                realistic_costs=realistic_costs,
                custom_commission=commission_per_trade,
                custom_slippage_pct=slippage_pct,
            )
        prev_etf_w = etf_w

        total_cost_parked = sat_cost_parked + park_cost
        if total_cost_parked > 0.0:
            switching_cost_total += total_cost_parked
        fee_drag = total_cost_parked / max(parked_eq[t - 1], 1e-9)
        unparked_fee_drag = sat_cost_unparked / max(unparked_eq[t - 1], 1e-9)

        sat_ret_t = float(np.dot(active_weights, ret_1d_mat[:, t]))
        r_unparked = sat_ret_t - unparked_fee_drag
        r_parked = sat_ret_t + etf_w * float(park_ret[t]) + cash_w * rf_daily - fee_drag

        unparked_eq[t] = max(1.0, unparked_eq[t - 1] * (1.0 + r_unparked))
        parked_eq[t] = max(1.0, parked_eq[t - 1] * (1.0 + r_parked))

        sat_slot_days += sat_w
        etf_slot_days += etf_w
        cash_slot_days += cash_w
        regime_timeline.append(
            "SATELLITE" if sat_w >= 0.99 else ("PARKED_ETF" if etf_w > 0 else "DEFENSIVE_CASH")
        )

    valid_p0 = next((float(c) for c in park_closes if math.isfinite(c) and c > 0), None)
    series: List[Dict[str, Any]] = []
    peaks = np.maximum.accumulate(parked_eq)
    dds = (parked_eq - peaks) / np.maximum(peaks, 1e-9) * 100.0
    for t in range(m):
        bench_v = (
            round(initial_capital * (float(park_closes[t]) / valid_p0), 2)
            if (valid_p0 is not None and math.isfinite(park_closes[t]) and park_closes[t] > 0)
            else None
        )
        series.append(
            {
                "date": all_dates[t],
                "equity": round(float(parked_eq[t]), 2),
                "unparked_equity": round(float(unparked_eq[t]), 2),
                "benchmark": bench_v,
                "sleeve_state": regime_timeline[t],
                "drawdown_pct": round(float(dds[t]), 2),
            }
        )

    parked_metrics = BacktestMetricsCalculator.calculate(
        [{"date": pt["date"], "equity": pt["equity"], "benchmark": pt["benchmark"]} for pt in series],
        [],
        initial_capital,
        benchmark_source="INDEX_BARS" if valid_p0 is not None else "NONE",
        benchmark_symbol=parking_symbol if valid_p0 is not None else None,
        periods_per_year=252,
    )
    unparked_metrics = BacktestMetricsCalculator.calculate(
        [{"date": pt["date"], "equity": pt["unparked_equity"], "benchmark": pt["benchmark"]} for pt in series],
        [],
        initial_capital,
        benchmark_source="INDEX_BARS" if valid_p0 is not None else "NONE",
        benchmark_symbol=parking_symbol if valid_p0 is not None else None,
        periods_per_year=252,
    )

    tot_slot_days = max(1.0, sat_slot_days + etf_slot_days + cash_slot_days)
    total_ret = float(parked_metrics["total_return_pct"])
    unparked_ret = float(unparked_metrics["total_return_pct"])

    return {
        "success": True,
        "mode": "rotation",
        "symbol": syms[0],
        "satellite_symbols": syms,
        "top_k": k_slots,
        "rebalance_days": reb_step,
        "parking": {
            "symbol": parking_symbol,
            "available": parking_available,
            "requested_sma_window": requested_sma_win,
            "sma_window_used": eff_sma_win,
            "risk_free_annual_pct": rf_annual,
            "parking_switches": parking_switches,
            "switching_cost_total": round(switching_cost_total, 2),
            "execution_model": EXECUTION_MODEL_VERSION,
        },
        "attribution": {
            "parked_total_return_pct": round(total_ret, 2),
            "unparked_return_pct": round(unparked_ret, 2),
            "parking_alpha_contribution_pct": round(total_ret - unparked_ret, 2),
            "parked_sharpe": parked_metrics["sharpe_ratio"],
            "unparked_sharpe": unparked_metrics["sharpe_ratio"],
            "parked_max_dd_pct": parked_metrics["max_drawdown_pct"],
            "unparked_max_dd_pct": unparked_metrics["max_drawdown_pct"],
            "satellite_active_days": int(round(sat_slot_days)),
            "parked_etf_days": int(round(etf_slot_days)),
            "defensive_cash_days": int(round(cash_slot_days)),
            "satellite_exposure_pct": round(sat_slot_days / tot_slot_days * 100.0, 1),
            "parked_etf_exposure_pct": round(etf_slot_days / tot_slot_days * 100.0, 1),
            "defensive_cash_exposure_pct": round(cash_slot_days / tot_slot_days * 100.0, 1),
        },
        "parked_metrics": parked_metrics,
        "unparked_metrics": unparked_metrics,
        "rebalance_log": rebalance_log[-15:],
        "equity_curve": series,
    }
