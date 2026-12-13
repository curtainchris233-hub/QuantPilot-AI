"""2D Parameter Robustness Plateau Scanner & Vectorized Monte Carlo Tail-Risk Stress Engine (`v3.7` PR-A).

Anti-Overfitting Design:
1. `run_2d_param_heatmap`:
   - Evaluates a bounded `rows × cols <= 81` parameter grid across full sample AND a chronological
     `70% IS / 30% OOS` split.
   - Scores every `(i, j)` cell using its `3×3` Moore neighborhood mean & dispersion:
     `plateau_score = 0.55 * center_sharpe + 0.45 * neighbor_mean - 0.50 * neighbor_std`.
   - Explicitly flags `ISOLATED_SPIKE` (overfit lucky spike surrounded by weak neighbors or OOS collapse)
     vs `ROBUST_PLATEAU` (broad flat-top stability), and recommends strictly from plateau cells.
2. `run_monte_carlo_stress`:
   - Runs `50..2000` vectorized NumPy paths combining block/iid trade-order permutation,
     adverse half-normal execution slippage shock, and random missed-trade drop (`skip_prob`).
   - Emits monotonic `p5 / p25 / p50 / p75 / p95` equity fans, pathwise Max Drawdown quantiles,
     drawdown breach probability `P(MaxDD >= dd_threshold_pct)`, and tail-risk verdict.
"""

from __future__ import annotations

import math
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from backtest.engine import BacktestEngine, prepare_backtest_frame
from backtest.execution_model import (
    EXECUTION_MODEL_VERSION,
    resolve_market_execution_spec,
)
from backtest.gate import BacktestGate
from backtest.strategies import get_available_strategies

EXECUTION_RISK_PARAMS = frozenset(
    {"stop_loss_pct", "take_profit_pct", "trailing_stop_pct", "cooldown_bars", "partial_tp_pct"}
)

DEFAULT_STRATEGY_GRIDS: Dict[str, Dict[str, Any]] = {
    "ma_trend_cross": {
        "x_param": "fast_period",
        "x_label": "快线周期 (Fast MA)",
        "x_values": [5, 8, 10, 15, 20],
        "y_param": "slow_period",
        "y_label": "慢线周期 (Slow MA)",
        "y_values": [25, 30, 40, 50, 60],
    },
    "rsi_reversion": {
        "x_param": "oversold",
        "x_label": "RSI 超卖阈值",
        "x_values": [24, 28, 32, 36, 40],
        "y_param": "overbought",
        "y_label": "RSI 超买止盈阈值",
        "y_values": [60, 65, 70, 75, 80],
    },
    "rsi_ema_confluence": {
        "x_param": "rsi_oversold",
        "x_label": "RSI 共振超卖线",
        "x_values": [30, 34, 38, 42, 46],
        "y_param": "ema_slow",
        "y_label": "慢速 EMA 周期",
        "y_values": [15, 18, 21, 26, 32],
    },
    "3d_multi_factor": {
        "x_param": "fast_trend",
        "x_label": "趋势均线窗口",
        "x_values": [8, 12, 15, 20, 25],
        "y_param": "stop_loss_pct",
        "y_label": "固定止损比例",
        "y_values": [0.04, 0.06, 0.08, 0.10, 0.12],
    },
    "breakout_momentum": {
        "x_param": "breakout_period",
        "x_label": "突破观察周期",
        "x_values": [10, 15, 20, 25, 30],
        "y_param": "exit_period",
        "y_label": "唐奇安下轨周期",
        "y_values": [5, 8, 10, 14, 18],
    },
    "chanlun_structure": {
        "x_param": "signal_fresh_bars",
        "x_label": "信号有效确认窗口",
        "x_values": [1, 2, 3, 4, 5],
        "y_param": "stop_loss_pct",
        "y_label": "结构保护止损比例",
        "y_values": [0.04, 0.06, 0.08, 0.10, 0.12],
        "fixed_overrides": {"lookback_window": 110},
    },
    "chanlun_resonance": {
        "x_param": "signal_fresh_bars",
        "x_label": "共振确认窗口",
        "x_values": [1, 2, 3, 4],
        "y_param": "ma_filter_period",
        "y_label": "高周期趋势锚窗口",
        "y_values": [30, 45, 60, 80],
        "fixed_overrides": {"lookback_window": 110},
    },
    "tsmom_vol_target": {
        "x_param": "mom_period",
        "x_label": "时序动量窗口",
        "x_values": [12, 16, 20, 28, 36],
        "y_param": "entry_z",
        "y_label": "波动率缩放入场阈值",
        "y_values": [0.35, 0.45, 0.55, 0.70, 0.85],
    },
    "multi_factor_alpha_rotation": {
        "x_param": "mom_window",
        "x_label": "多因子动量窗口",
        "x_values": [12, 16, 20, 26, 32],
        "y_param": "entry_score",
        "y_label": "合成因子入场分",
        "y_values": [0.35, 0.45, 0.55, 0.65, 0.80],
    },
    "etf_dual_momentum_regime": {
        "x_param": "fast_mom",
        "x_label": "短期动量窗口",
        "x_values": [15, 21, 28, 35],
        "y_param": "regime_sma",
        "y_label": "体制防守均线窗口",
        "y_values": [60, 80, 100, 120],
    },
    "squeeze_volatility_breakout": {
        "x_param": "squeeze_window",
        "x_label": "挤压观察窗口",
        "x_values": [14, 18, 20, 24, 28],
        "y_param": "kc_mult",
        "y_label": "肯特纳通道宽度倍数",
        "y_values": [1.25, 1.40, 1.50, 1.65, 1.80],
    },
    "pead_earnings_drift": {
        "x_param": "gap_pct",
        "x_label": "催化剂跳空阈值",
        "x_values": [0.010, 0.013, 0.015, 0.018, 0.022],
        "y_param": "hold_bars",
        "y_label": "漂移持有交易日",
        "y_values": [6, 8, 10, 14, 18],
    },
    "crypto_funding_liquidity": {
        "x_param": "flow_window",
        "x_label": "净流与流动性窗口",
        "x_values": [10, 14, 16, 20, 24],
        "y_param": "entry_z",
        "y_label": "净吸收流 Z 入场线",
        "y_values": [0.40, 0.50, 0.60, 0.75, 0.90],
    },
}


def _is_valid_param_pair(strategy_id: str, params: Dict[str, Any], exec_kwargs: Dict[str, Any]) -> bool:
    if strategy_id == "ma_trend_cross":
        if float(params.get("fast_period", 10)) >= float(params.get("slow_period", 30)):
            return False
    elif strategy_id == "rsi_reversion":
        if float(params.get("oversold", 32)) >= float(params.get("overbought", 65)) - 5:
            return False
    elif strategy_id == "rsi_ema_confluence":
        if float(params.get("ema_fast", 9)) >= float(params.get("ema_slow", 21)):
            return False
        if float(params.get("rsi_oversold", 38)) >= float(params.get("rsi_overbought", 68)) - 5:
            return False
    elif strategy_id == "breakout_momentum":
        if float(params.get("exit_period", 10)) > float(params.get("breakout_period", 20)):
            return False
    elif strategy_id == "etf_dual_momentum_regime":
        if float(params.get("fast_mom", 21)) >= float(params.get("slow_mom", 63)):
            return False
    elif strategy_id == "tsmom_vol_target":
        if float(params.get("exit_z", -0.10)) >= float(params.get("entry_z", 0.55)):
            return False
    elif strategy_id == "multi_factor_alpha_rotation":
        if float(params.get("exit_score", -0.15)) >= float(params.get("entry_score", 0.55)):
            return False

    sl = exec_kwargs.get("stop_loss_pct")
    tp = exec_kwargs.get("take_profit_pct")
    if sl is not None and tp is not None and float(sl) >= float(tp):
        return False
    return True


def classify_parameter_grid_cells(
    sharpe_grid: np.ndarray,
    return_grid: np.ndarray,
    trades_grid: np.ndarray,
    valid_mask: np.ndarray,
    oos_return_grid: Optional[np.ndarray] = None,
) -> Tuple[np.ndarray, List[List[str]], np.ndarray, np.ndarray]:
    """Classify a 2D metric matrix into `ROBUST_PLATEAU` / `ACCEPTABLE` / `ISOLATED_SPIKE` / `UNPROFITABLE`.

    Exposed as a pure deterministic helper so anti-overfit spike vs plateau behavior can be unit-tested directly.
    """
    rows, cols = sharpe_grid.shape
    clamped_s = np.clip(np.where(np.isfinite(sharpe_grid), sharpe_grid, 0.0), -3.0, 5.0)
    plateau_scores = np.full((rows, cols), np.nan, dtype=float)
    neigh_means = np.full((rows, cols), np.nan, dtype=float)
    neigh_stds = np.full((rows, cols), np.nan, dtype=float)
    classes: List[List[str]] = [["INVALID_PAIR" for _ in range(cols)] for _ in range(rows)]

    for r in range(rows):
        for c in range(cols):
            if not valid_mask[r, c]:
                continue
            neighbors: List[float] = []
            for dr in (-1, 0, 1):
                for dc in (-1, 0, 1):
                    if dr == 0 and dc == 0:
                        continue
                    nr, nc = r + dr, c + dc
                    if 0 <= nr < rows and 0 <= nc < cols and valid_mask[nr, nc]:
                        neighbors.append(float(clamped_s[nr, nc]))

            s_ij = float(clamped_s[r, c])
            ret_ij = float(return_grid[r, c])
            cnt_ij = int(trades_grid[r, c])
            oos_ret = (
                float(oos_return_grid[r, c])
                if (oos_return_grid is not None and math.isfinite(float(oos_return_grid[r, c])))
                else None
            )

            if neighbors:
                n_mu = float(np.mean(neighbors))
                n_sd = float(np.std(neighbors))
                pos_ratio = sum(1 for v in neighbors if v > 0.0) / len(neighbors)
            else:
                n_mu = s_ij
                n_sd = 0.0
                pos_ratio = 1.0 if s_ij > 0 else 0.0

            p_score = 0.55 * s_ij + 0.45 * n_mu - 0.50 * n_sd
            if oos_ret is not None and oos_ret < 0:
                p_score -= min(1.0, abs(oos_ret) * 0.05)

            plateau_scores[r, c] = round(p_score, 3)
            neigh_means[r, c] = round(n_mu, 3)
            neigh_stds[r, c] = round(n_sd, 3)

            if cnt_ij <= 0 or ret_ij <= 0.0 or s_ij <= 0.0:
                classes[r][c] = "UNPROFITABLE"
            elif s_ij >= 0.60 and (
                pos_ratio < 0.50
                or (s_ij - n_mu) > max(0.85, 0.55 * s_ij)
                or (oos_ret is not None and oos_ret < -2.0)
            ):
                classes[r][c] = "ISOLATED_SPIKE"
            elif (
                s_ij >= 0.45
                and n_mu >= 0.35
                and pos_ratio >= 0.70
                and (oos_ret is None or oos_ret >= 0.0)
            ):
                classes[r][c] = "ROBUST_PLATEAU"
            else:
                classes[r][c] = "ACCEPTABLE"

    return plateau_scores, classes, neigh_means, neigh_stds


def run_2d_param_heatmap(
    *,
    symbol: str,
    bars: Sequence[Dict[str, Any]],
    strategy_id: str = "ma_trend_cross",
    base_params: Optional[Dict[str, Any]] = None,
    x_param: Optional[str] = None,
    x_values: Optional[Sequence[float]] = None,
    y_param: Optional[str] = None,
    y_values: Optional[Sequence[float]] = None,
    initial_capital: float = 100000.0,
    commission_per_trade: Optional[float] = None,
    slippage_pct: Optional[float] = None,
    realistic_costs: bool = True,
    cost_multiplier: float = 1.0,
    stop_loss_pct: Optional[float] = 0.06,
    take_profit_pct: Optional[float] = 0.15,
    cooldown_bars: int = 0,
    engine_mode: str = "accelerated",
    cancel_check: Optional[Callable[[], bool]] = None,
    on_cell_complete: Optional[Callable[[int, int], None]] = None,
    closed_bars_only: bool = True,
    interval: str = "1d",
) -> Dict[str, Any]:
    """Sweep a bounded 2D parameter grid strictly on IS bars for blind selection, then audit on warmed-up OOS.

    ``closed_bars_only`` keeps the grid on the same closed-bar set as the other backtest
    entries (`backtest.closed_bars`); raw provider bars are resolved by the exchange calendar.
    """
    preset = DEFAULT_STRATEGY_GRIDS.get(strategy_id, DEFAULT_STRATEGY_GRIDS["ma_trend_cross"])
    xp = (x_param or preset["x_param"]).strip()
    yp = (y_param or preset["y_param"]).strip()
    if xp == yp:
        raise ValueError("x_param and y_param must be distinct parameters")

    xv = [float(v) for v in (x_values if x_values is not None else preset["x_values"])]
    yv = [float(v) for v in (y_values if y_values is not None else preset["y_values"])]
    if len(xv) < 2 or len(yv) < 2 or len(xv) > 9 or len(yv) > 9 or (len(xv) * len(yv)) > 81:
        raise ValueError("Parameter heatmap grid dimensions must satisfy 2 <= rows, cols <= 9 (max 81 cells)")

    bar_list = list(bars or [])
    if len(bar_list) < 35:
        raise ValueError(f"Insufficient historical bars ({len(bar_list)} < 35) for 2D parameter scan")

    oos_split_idx = int(len(bar_list) * 0.70) if len(bar_list) >= 110 else None
    has_oos = bool(oos_split_idx and (len(bar_list) - oos_split_idx) >= 35 and oos_split_idx >= 50)
    is_bars = bar_list[:oos_split_idx] if has_oos else bar_list
    oos_bars = bar_list[oos_split_idx:] if has_oos else None
    oos_warmup = is_bars[-120:] if has_oos else None

    rows = len(yv)
    cols = len(xv)
    total_cells = rows * cols
    sharpe_grid = np.zeros((rows, cols), dtype=float)
    return_grid = np.zeros((rows, cols), dtype=float)
    dd_grid = np.zeros((rows, cols), dtype=float)
    trades_grid = np.zeros((rows, cols), dtype=int)
    oos_return_grid = np.full((rows, cols), np.nan, dtype=float)
    oos_sharpe_grid = np.full((rows, cols), np.nan, dtype=float)
    valid_mask = np.zeros((rows, cols), dtype=bool)

    fixed_overrides = dict(preset.get("fixed_overrides") or {})
    use_acc = str(engine_mode or "accelerated").lower() != "baseline"
    exec_spec = resolve_market_execution_spec(symbol, cost_multiplier=cost_multiplier)
    eff_commission = (
        float(commission_per_trade) if commission_per_trade is not None else exec_spec.min_commission
    )
    eff_slippage = (
        float(slippage_pct) if slippage_pct is not None else exec_spec.base_slippage_pct
    )

    is_prep: Optional[Dict[str, Any]] = None
    is_gate: Optional[Any] = None
    oos_prep: Optional[Dict[str, Any]] = None
    oos_gate: Optional[Any] = None

    if use_acc:
        available = get_available_strategies()
        strat_meta = available.get(strategy_id)
        if strat_meta is not None:
            is_prep = prepare_backtest_frame(
                symbol, is_bars, interval=interval, closed_bars_only=closed_bars_only
            )
            is_gate = BacktestGate.validate(
                symbol,
                is_prep["eval_bars"],
                initial_capital,
                strategy_id,
                applicable_markets=strat_meta.get("applicable_markets"),
                supported_intervals=strat_meta.get("supported_intervals"),
                interval=interval,
            )
            if oos_bars is not None:
                oos_prep = prepare_backtest_frame(
                    symbol,
                    oos_bars,
                    warmup_bars=oos_warmup,
                    interval=interval,
                    closed_bars_only=closed_bars_only,
                )
                oos_gate = BacktestGate.validate(
                    symbol,
                    oos_prep["eval_bars"],
                    initial_capital,
                    strategy_id,
                    applicable_markets=strat_meta.get("applicable_markets"),
                    supported_intervals=strat_meta.get("supported_intervals"),
                    interval=interval,
                )

    def _cast_val(name: str, val: float) -> Any:
        if name in {
            "fast_period",
            "slow_period",
            "trend_period",
            "rsi_period",
            "ema_fast",
            "ema_slow",
            "confirm_window",
            "fast_trend",
            "vol_window",
            "breakout_period",
            "exit_period",
            "lookback_window",
            "signal_fresh_bars",
            "htf_trend_period",
            "ma_filter_period",
            "mom_period",
            "mom_window",
            "quality_window",
            "fast_mom",
            "slow_mom",
            "regime_sma",
            "squeeze_window",
            "hold_bars",
            "flow_window",
            "cooldown_bars",
        }:
            return int(round(val))
        return round(float(val), 4)

    done_cells = 0
    for r, y_val in enumerate(yv):
        for c, x_val in enumerate(xv):
            if cancel_check is not None and cancel_check():
                raise RuntimeError("JOB_CANCELLED")

            s_params = {**(base_params or {}), **fixed_overrides}
            exec_kw: Dict[str, Any] = {
                "stop_loss_pct": stop_loss_pct,
                "take_profit_pct": take_profit_pct,
                "cooldown_bars": cooldown_bars,
            }
            for pname, pval in ((xp, x_val), (yp, y_val)):
                casted = _cast_val(pname, pval)
                if pname in EXECUTION_RISK_PARAMS:
                    exec_kw[pname] = casted
                else:
                    s_params[pname] = casted

            if not _is_valid_param_pair(strategy_id, s_params, exec_kw):
                done_cells += 1
                if on_cell_complete is not None:
                    on_cell_complete(done_cells, total_cells)
                continue

            # Primary grid is strictly In-Sample (`is_bars`) so OOS never contaminates grid scores
            res = BacktestEngine.run_backtest(
                symbol=symbol,
                bars=is_bars,
                interval=interval,
                strategy_id=strategy_id,
                strategy_params=s_params,
                initial_capital=initial_capital,
                commission_per_trade=eff_commission,
                slippage_pct=eff_slippage,
                realistic_costs=realistic_costs,
                cost_multiplier=cost_multiplier,
                _prepared_slice=is_prep,
                _prevalidated_gate=is_gate,
                engine_mode=engine_mode,
                closed_bars_only=closed_bars_only,
                **exec_kw,
            )
            if not res.get("success") or not res.get("metrics"):
                done_cells += 1
                if on_cell_complete is not None:
                    on_cell_complete(done_cells, total_cells)
                continue

            m = res["metrics"]
            valid_mask[r, c] = True
            sharpe_grid[r, c] = float(m.get("sharpe_ratio") or 0.0)
            return_grid[r, c] = float(m.get("total_return_pct") or 0.0)
            dd_grid[r, c] = float(m.get("max_drawdown_pct") or 0.0)
            trades_grid[r, c] = int(m.get("trade_count") or 0)

            if oos_bars is not None:
                oos_res = BacktestEngine.run_backtest(
                    symbol=symbol,
                    bars=oos_bars,
                    warmup_bars=oos_warmup,
                    interval=interval,
                    strategy_id=strategy_id,
                    strategy_params=s_params,
                    initial_capital=initial_capital,
                    commission_per_trade=eff_commission,
                    slippage_pct=eff_slippage,
                    realistic_costs=realistic_costs,
                    cost_multiplier=cost_multiplier,
                    _prepared_slice=oos_prep,
                    _prevalidated_gate=oos_gate,
                    engine_mode=engine_mode,
                    closed_bars_only=closed_bars_only,
                    **exec_kw,
                )
                if oos_res.get("success") and oos_res.get("metrics"):
                    oos_return_grid[r, c] = float(oos_res["metrics"].get("total_return_pct") or 0.0)
                    if oos_res["metrics"].get("sharpe_ratio") is not None:
                        oos_sharpe_grid[r, c] = float(oos_res["metrics"]["sharpe_ratio"])

            done_cells += 1
            if on_cell_complete is not None:
                on_cell_complete(done_cells, total_cells)

    # Blind IS-only classification & plateau score for parameter recommendation (ZERO OOS peeking!)
    is_plateau_scores, is_classes, _, _ = classify_parameter_grid_cells(
        sharpe_grid,
        return_grid,
        trades_grid,
        valid_mask,
        oos_return_grid=None,
    )
    # Full audit classification (incorporates post-hoc OOS collapse warning for user visibility)
    plateau_scores, classes, neigh_means, neigh_stds = classify_parameter_grid_cells(
        sharpe_grid,
        return_grid,
        trades_grid,
        valid_mask,
        oos_return_grid if oos_bars is not None else None,
    )

    cells: List[Dict[str, Any]] = []
    is_plateau_candidates: List[Dict[str, Any]] = []
    is_acceptable_candidates: List[Dict[str, Any]] = []
    counts = {"ROBUST_PLATEAU": 0, "ACCEPTABLE": 0, "ISOLATED_SPIKE": 0, "UNPROFITABLE": 0, "INVALID_PAIR": 0}

    for r, y_val in enumerate(yv):
        for c, x_val in enumerate(xv):
            cls_name = classes[r][c]
            is_cls_name = is_classes[r][c]
            counts[cls_name] = counts.get(cls_name, 0) + 1
            cell = {
                "row": r,
                "col": c,
                "x_value": _cast_val(xp, x_val),
                "y_value": _cast_val(yp, y_val),
                "valid": bool(valid_mask[r, c]),
                "classification": cls_name,
                "is_classification": is_cls_name,
                "sharpe_ratio": round(float(sharpe_grid[r, c]), 2) if valid_mask[r, c] else None,
                "total_return_pct": round(float(return_grid[r, c]), 2) if valid_mask[r, c] else None,
                "max_drawdown_pct": round(float(dd_grid[r, c]), 2) if valid_mask[r, c] else None,
                "trade_count": int(trades_grid[r, c]) if valid_mask[r, c] else 0,
                "oos_return_pct": (
                    round(float(oos_return_grid[r, c]), 2)
                    if (valid_mask[r, c] and math.isfinite(float(oos_return_grid[r, c])))
                    else None
                ),
                "oos_sharpe_ratio": (
                    round(float(oos_sharpe_grid[r, c]), 2)
                    if (valid_mask[r, c] and math.isfinite(float(oos_sharpe_grid[r, c])))
                    else None
                ),
                "neighbor_mean_sharpe": float(neigh_means[r, c]) if valid_mask[r, c] else None,
                "neighbor_std_sharpe": float(neigh_stds[r, c]) if valid_mask[r, c] else None,
                "plateau_score": float(plateau_scores[r, c]) if valid_mask[r, c] else None,
                "is_plateau_score": float(is_plateau_scores[r, c]) if valid_mask[r, c] else None,
            }
            cells.append(cell)
            if is_cls_name == "ROBUST_PLATEAU":
                is_plateau_candidates.append(cell)
            elif is_cls_name == "ACCEPTABLE":
                is_acceptable_candidates.append(cell)

    recommended: Optional[Dict[str, Any]] = None
    if is_plateau_candidates:
        recommended = max(is_plateau_candidates, key=lambda item: float(item["is_plateau_score"] or -999.0))
    elif is_acceptable_candidates:
        recommended = max(is_acceptable_candidates, key=lambda item: float(item["is_plateau_score"] or -999.0))

    valid_total = sum(1 for item in cells if item["valid"])
    plateau_ratio_pct = round(counts["ROBUST_PLATEAU"] / max(1, valid_total) * 100.0, 1)

    if counts["ROBUST_PLATEAU"] >= 3:
        verdict = "ROBUST_SURFACE"
        verdict_zh = f"检测到宽平稳健参数高原（{counts['ROBUST_PLATEAU']} 格，占比 {plateau_ratio_pct}%），邻域扰动敏感度低。"
    elif counts["ISOLATED_SPIKE"] > 0 and counts["ROBUST_PLATEAU"] == 0:
        verdict = "SPIKE_OVERFIT_RISK"
        verdict_zh = f"警惕过拟合尖峰：虽存在局部高收益点（{counts['ISOLATED_SPIKE']} 格孤立尖峰），但相邻参数迅速失效。"
    elif counts["ACCEPTABLE"] > 0 or counts["ROBUST_PLATEAU"] > 0:
        verdict = "NARROW_VIABLE"
        verdict_zh = "存在局部正期望参数区，但稳健高原面积偏窄，建议结合样本外滚动与降仓保护。"
    else:
        verdict = "UNPROFITABLE_SURFACE"
        verdict_zh = "当前标的与策略参数平面整体呈负期望，不建议强行寻优。"

    return {
        "success": True,
        "symbol": symbol,
        "strategy_id": strategy_id,
        "x_param": xp,
        "x_label": preset.get("x_label") if xp == preset["x_param"] else xp,
        "x_values": [_cast_val(xp, v) for v in xv],
        "y_param": yp,
        "y_label": preset.get("y_label") if yp == preset["y_param"] else yp,
        "y_values": [_cast_val(yp, v) for v in yv],
        "oos_evaluated": oos_bars is not None,
        "is_bars_count": len(is_bars),
        "oos_bars_count": len(oos_bars) if oos_bars is not None else 0,
        "valid_trials_count": valid_total,
        "counts": counts,
        "plateau_ratio_pct": plateau_ratio_pct,
        "verdict": verdict,
        "verdict_label_zh": verdict_zh,
        "recommended_cell": recommended,
        "cells": cells,
        "execution_model": EXECUTION_MODEL_VERSION,
        "execution_cost_spec": {
            "market": exec_spec.market,
            "commission_per_trade": eff_commission,
            "slippage_pct": eff_slippage,
            "realistic_costs": bool(realistic_costs),
            "cost_multiplier": float(cost_multiplier),
        },
    }


def run_monte_carlo_stress(
    *,
    trades: Sequence[Dict[str, Any]],
    initial_capital: float = 100000.0,
    n_sims: int = 600,
    slippage_shock_bps: Optional[float] = None,
    skip_prob: float = 0.05,
    dd_threshold_pct: float = 20.0,
    seed: int = 42,
    symbol: Optional[str] = None,
    cost_multiplier: float = 1.0,
) -> Dict[str, Any]:
    """Run vectorized Monte Carlo trade-order, slippage & missed-trade stress simulation (`<60ms`)."""
    sims = int(n_sims or 600)
    if sims < 50 or sims > 2000:
        raise ValueError("n_sims must be between 50 and 2000")
    if initial_capital <= 0:
        raise ValueError("initial_capital must be > 0")

    closed_rets: List[float] = []
    for tr in trades or ():
        if not isinstance(tr, dict):
            continue
        p = tr.get("pnl_pct")
        if p is None:
            continue
        try:
            f = float(p) / 100.0
        except (TypeError, ValueError):
            continue
        if math.isfinite(f):
            closed_rets.append(max(-0.95, min(f, 5.0)))

    k = len(closed_rets)
    if k < 3:
        return {
            "success": False,
            "verdict": "INSUFFICIENT_TRADES",
            "verdict_label_zh": f"已平仓交易笔数不足（当前 {k} 笔，至少需 3 笔闭环交易进行蒙特卡洛抽样）。",
            "trade_count": k,
            "n_sims": sims,
            "fan_curve": [],
            "dd_histogram": [],
            "summary": None,
        }

    inferred_symbol = str(
        symbol
        or next(
            (str(tr.get("symbol")) for tr in (trades or ()) if isinstance(tr, dict) and tr.get("symbol")),
            "SPY",
        )
    )
    exec_spec = resolve_market_execution_spec(inferred_symbol, cost_multiplier=cost_multiplier)
    raw_slip_bps = (
        float(slippage_shock_bps)
        if slippage_shock_bps is not None
        else round(exec_spec.base_slippage_pct * 2.0 * 10000.0, 4)
    )
    slip_bps = max(0.0, min(raw_slip_bps, 100.0))
    drop_p = max(0.0, min(float(skip_prob or 0.0), 0.35))
    dd_thresh = max(2.0, min(float(dd_threshold_pct or 20.0), 80.0))

    rng = np.random.default_rng(int(seed))
    ret_arr = np.asarray(closed_rets, dtype=np.float64)

    # Stationary block bootstrap when K >= 9 (preserves streak clustering), else bootstrap with replacement
    if k >= 9:
        block_len = 3
        n_blocks = int(math.ceil(k / block_len))
        starts = rng.integers(0, k, size=(sims, n_blocks))
        offsets = np.arange(block_len)[None, None, :]
        idx_mat = ((starts[:, :, None] + offsets) % k).reshape(sims, n_blocks * block_len)[:, :k]
    else:
        idx_mat = rng.integers(0, k, size=(sims, k))

    sampled = ret_arr[idx_mat]

    # Adverse half-normal execution slippage shock per closed roundtrip
    if slip_bps > 0:
        shock = np.abs(rng.normal(loc=0.0, scale=slip_bps / 10000.0, size=(sims, k)))
        sampled = np.maximum(-0.95, sampled - shock)

    # Random missed-trade stress (tests concentration reliance on 1–2 outlier winners)
    if drop_p > 0:
        keep_mask = rng.random(size=(sims, k)) >= drop_p
        sampled = np.where(keep_mask, sampled, 0.0)

    growth = np.cumprod(1.0 + sampled, axis=1)
    eq_paths = np.empty((sims, k + 1), dtype=np.float64)
    eq_paths[:, 0] = float(initial_capital)
    eq_paths[:, 1:] = float(initial_capital) * growth

    # Pathwise maximum drawdown (%)
    running_peaks = np.maximum.accumulate(eq_paths, axis=1)
    path_dds = (running_peaks - eq_paths) / np.maximum(running_peaks, 1e-9) * 100.0
    max_dds = np.max(path_dds, axis=1)

    # Downsample fan curve to <= 40 steps for crisp UI rendering
    step_indices = (
        list(range(k + 1))
        if (k + 1) <= 41
        else sorted({0, k, *[int(round(x)) for x in np.linspace(0, k, 40)]})
    )
    pct_mat = np.percentile(eq_paths[:, step_indices], [5, 25, 50, 75, 95], axis=0)
    fan_curve: List[Dict[str, Any]] = []
    for idx_pos, trade_step in enumerate(step_indices):
        fan_curve.append(
            {
                "trade_step": int(trade_step),
                "p5": round(float(pct_mat[0, idx_pos]), 2),
                "p25": round(float(pct_mat[1, idx_pos]), 2),
                "p50": round(float(pct_mat[2, idx_pos]), 2),
                "p75": round(float(pct_mat[3, idx_pos]), 2),
                "p95": round(float(pct_mat[4, idx_pos]), 2),
            }
        )

    term = eq_paths[:, -1]
    term_rets = (term / float(initial_capital) - 1.0) * 100.0
    p5_ret, p50_ret, p95_ret = [round(float(v), 2) for v in np.percentile(term_rets, [5, 50, 95])]
    p50_dd, p95_dd, p99_dd = [round(float(v), 2) for v in np.percentile(max_dds, [50, 95, 99])]
    prob_breach = round(float(np.mean(max_dds >= dd_thresh) * 100.0), 2)
    prob_loss = round(float(np.mean(term < initial_capital) * 100.0), 2)

    # 8-bin Max Drawdown histogram
    hist_counts, hist_edges = np.histogram(max_dds, bins=8)
    dd_histogram = [
        {
            "bin_label": f"{hist_edges[i]:.1f}%–{hist_edges[i + 1]:.1f}%",
            "dd_low": round(float(hist_edges[i]), 2),
            "dd_high": round(float(hist_edges[i + 1]), 2),
            "count": int(hist_counts[i]),
            "freq_pct": round(int(hist_counts[i]) / sims * 100.0, 1),
        }
        for i in range(len(hist_counts))
    ]

    if p5_ret > -8.0 and prob_breach <= 15.0 and p50_ret > 0:
        verdict = "RESILIENT"
        verdict_zh = f"尾部抗压稳健：95% 分位最大回撤 {p95_dd:.1f}%，回撤越界（≥{dd_thresh:.0f}%）概率仅 {prob_breach:.1f}%。"
    elif p50_ret > 0 and prob_breach <= 40.0:
        verdict = "MODERATE_TAIL_RISK"
        verdict_zh = f"中位数保持正收益（{p50_ret:+.1f}%），但顺序打乱与滑点冲击下存在 {prob_breach:.1f}% 概率触及 {dd_thresh:.0f}% 回撤线。"
    else:
        verdict = "FRAGILE"
        verdict_zh = f"路径脆弱警示：亏损概率 {prob_loss:.1f}%，95% 分位极端回撤达 {p95_dd:.1f}%，高度依赖少数顺风交易或零滑点环境。"

    return {
        "success": True,
        "verdict": verdict,
        "verdict_label_zh": verdict_zh,
        "trade_count": k,
        "n_sims": sims,
        "stress_params": {
            "slippage_shock_bps": slip_bps,
            "skip_prob": drop_p,
            "dd_threshold_pct": dd_thresh,
            "seed": int(seed),
            "execution_model": EXECUTION_MODEL_VERSION,
            "market": exec_spec.market,
        },
        "summary": {
            "p5_return_pct": p5_ret,
            "p50_return_pct": p50_ret,
            "p95_return_pct": p95_ret,
            "p50_max_dd_pct": p50_dd,
            "p95_max_dd_pct": p95_dd,
            "p99_max_dd_pct": p99_dd,
            "prob_dd_exceeds_threshold_pct": prob_breach,
            "prob_loss_pct": prob_loss,
            "p5_terminal_equity": round(float(np.percentile(term, 5)), 2),
            "p50_terminal_equity": round(float(np.percentile(term, 50)), 2),
            "p95_terminal_equity": round(float(np.percentile(term, 95)), 2),
        },
        "fan_curve": fan_curve,
        "dd_histogram": dd_histogram,
    }


def run_stationary_block_bootstrap(
    *,
    equity_curve: Sequence[Dict[str, Any]],
    periods_per_year: int = 252,
    risk_free_rate: float = 0.04,
    avg_block_len: int = 10,
    n_sims: int = 1000,
    seed: int = 42,
) -> Dict[str, Any]:
    """Politis & Romano (1994) Stationary Bootstrap on time-series bar returns.

    Preserves volatility clustering and serial dependence via geometric random block lengths
    (`p = 1 / avg_block_len`) with circular wrap-around, emitting 95% CIs for Sharpe, CAGR & MaxDD.
    """
    sims = max(100, min(int(n_sims or 1000), 2000))
    eq_vals = [
        float(pt["equity"])
        for pt in (equity_curve or ())
        if isinstance(pt, dict) and pt.get("equity") is not None and float(pt["equity"]) > 0
    ]
    if len(eq_vals) < 30:
        return {
            "success": False,
            "method": "Politis-Romano Stationary Bootstrap (1994)",
            "reason": f"净值序列长度不足（{len(eq_vals)} < 30），无法构建时间序列块重采样分布。",
            "observations": len(eq_vals),
        }

    eq_arr = np.asarray(eq_vals, dtype=np.float64)
    rets = np.diff(eq_arr) / np.maximum(eq_arr[:-1], 1e-9)
    t_len = len(rets)
    ppy = max(1, int(periods_per_year or 252))
    rf_bar = (1.0 + float(risk_free_rate)) ** (1.0 / ppy) - 1.0
    p_restart = 1.0 / max(2.0, min(float(avg_block_len or 10), float(max(3, t_len // 3))))

    rng = np.random.default_rng(int(seed))
    idx_mat = np.empty((sims, t_len), dtype=np.int64)
    idx_mat[:, 0] = rng.integers(0, t_len, size=sims)
    restarts = rng.random(size=(sims, t_len)) < p_restart
    rand_starts = rng.integers(0, t_len, size=(sims, t_len))
    for step in range(1, t_len):
        idx_mat[:, step] = np.where(
            restarts[:, step],
            rand_starts[:, step],
            (idx_mat[:, step - 1] + 1) % t_len,
        )

    boot_rets = rets[idx_mat]
    excess = boot_rets - rf_bar
    means = np.mean(excess, axis=1)
    stds = np.std(excess, axis=1, ddof=1)
    sharpes = np.divide(means, stds, out=np.zeros_like(means), where=stds > 1e-12) * math.sqrt(ppy)

    growth = np.cumprod(1.0 + boot_rets, axis=1)
    years = max(t_len / float(ppy), 1e-6)
    term_mult = np.maximum(growth[:, -1], 1e-9)
    cagrs = (np.power(term_mult, 1.0 / years) - 1.0) * 100.0
    tot_rets = (term_mult - 1.0) * 100.0

    eq_paths = np.empty((sims, t_len + 1), dtype=np.float64)
    eq_paths[:, 0] = 1.0
    eq_paths[:, 1:] = growth
    peaks = np.maximum.accumulate(eq_paths, axis=1)
    max_dds = np.max((peaks - eq_paths) / np.maximum(peaks, 1e-9) * 100.0, axis=1)

    s_ci = [round(float(x), 3) for x in np.percentile(sharpes, [2.5, 50.0, 97.5])]
    c_ci = [round(float(x), 2) for x in np.percentile(cagrs, [2.5, 50.0, 97.5])]
    d_ci = [round(float(x), 2) for x in np.percentile(max_dds, [2.5, 50.0, 97.5])]
    prob_pos_sharpe = round(float(np.mean(sharpes > 0.0) * 100.0), 2)
    prob_pos_ret = round(float(np.mean(tot_rets > 0.0) * 100.0), 2)

    return {
        "success": True,
        "method": "Politis-Romano Stationary Bootstrap (1994)",
        "observations": t_len,
        "n_sims": sims,
        "avg_block_len": round(1.0 / p_restart, 1),
        "sharpe_ci_95": {"p2_5": s_ci[0], "p50": s_ci[1], "p97_5": s_ci[2]},
        "cagr_pct_ci_95": {"p2_5": c_ci[0], "p50": c_ci[1], "p97_5": c_ci[2]},
        "max_dd_pct_ci_95": {"p2_5": d_ci[0], "p50": d_ci[1], "p97_5": d_ci[2]},
        "prob_positive_sharpe_pct": prob_pos_sharpe,
        "prob_positive_return_pct": prob_pos_ret,
    }
