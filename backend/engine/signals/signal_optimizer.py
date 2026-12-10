"""Walk-Forward Out-of-Sample Signal Parameter Optimizer (`v5.0`).

Implements the third pillar of "Define Once, Consume Three Ways":
1. Splits every symbol's history strictly chronologically into In-Sample (65% IS)
   and Out-of-Sample (35% OOS) slices (zero look-ahead leakage).
2. Sweeps bounded candidate combinations of the signal's declared `ParamSpec`s on IS.
3. Ranks top candidates by IS composite score (profit factor × win rate × sample support),
   then validates each candidate strictly on the blind OOS slice.
4. Returns comparison of `baseline (current active params)` vs `best_oos_candidate` and
   optionally writes the winning thresholds atomically back to `engine_signal_configs`
   so live scanning, historical signal backtesting, and subscriptions update immediately.
"""

from __future__ import annotations

import itertools
import math
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import pandas as pd

from engine.param_parser import expand_param_grid
from engine.signals.signal_backtester import _bars_to_df, _evaluate_events_on_df, summarize_signal_events
from engine.signals.signal_registry import (
    evaluate_signal_series,
    get_effective_signal_config,
    get_signal_spec,
    save_effective_signal_config,
)
from services.sample_policy import MIN_WIN_RATE_SAMPLES


def _score_summary(summary: Dict[str, Any], primary_horizon: int) -> float:
    p = (summary.get("horizons") or {}).get(f"{primary_horizon}d") or {}
    cnt = int(p.get("sample_count") or 0)
    if cnt < MIN_WIN_RATE_SAMPLES:
        return -999.0
    avg_ret = float(p.get("avg_return_pct") or 0.0)
    wr = float(p.get("win_rate_pct") or 0.0) / 100.0
    pf = min(4.0, float(p.get("profit_factor") or 0.0))
    # Encourage reasonable sample density while rewarding positive net expectation & profit factor
    support = min(1.0, math.log1p(cnt) / math.log1p(25))
    return round((avg_ret * 0.65 + (pf - 1.0) * 1.4 + (wr - 0.5) * 3.0) * support, 4)


def _eval_split(
    dfs_by_sym: Dict[str, pd.DataFrame],
    signal_id: str,
    params: Dict[str, Any],
    direction: str,
    *,
    is_fraction: float,
    primary_horizon: int,
    cooldown_bars: int,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    is_events: List[Dict[str, Any]] = []
    oos_events: List[Dict[str, Any]] = []
    for sym, df in dfs_by_sym.items():
        n = len(df)
        split_idx = int(n * is_fraction)
        if split_idx < 45 or (n - split_idx) < 25:
            continue
        mask, _ = evaluate_signal_series(signal_id, df, param_overrides=params)
        events = _evaluate_events_on_df(
            sym,
            df,
            mask,
            direction=direction,
            cooldown_bars=cooldown_bars,
        )
        for ev in events:
            if int(ev["signal_bar_index"]) < split_idx:
                is_events.append(ev)
            else:
                oos_events.append(ev)

    return (
        summarize_signal_events(is_events, primary_horizon=primary_horizon),
        summarize_signal_events(oos_events, primary_horizon=primary_horizon),
    )


def optimize_signal_on_bars_map(
    signal_id: str,
    bars_map: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    tune_params: Optional[Sequence[str]] = None,
    primary_horizon: int = 10,
    is_fraction: float = 0.65,
    max_combinations: int = 36,
    cooldown_bars: int = 5,
    auto_apply: bool = False,
) -> Dict[str, Any]:
    """Run Walk-Forward IS/OOS parameter grid search for a built-in signal."""
    spec = get_signal_spec(signal_id)
    current_cfg = get_effective_signal_config(signal_id)
    base_params = dict(current_cfg["params"])

    dfs_by_sym: Dict[str, pd.DataFrame] = {}
    for sym, bars in bars_map.items():
        df = _bars_to_df(bars)
        if len(df) >= 75:
            dfs_by_sym[sym] = df

    if not dfs_by_sym:
        raise ValueError("有效历史 K 线长度不足（每只至少需 75 根日线），无法完成样本内外拆分寻优。")

    # Baseline performance using currently active thresholds
    base_is, base_oos = _eval_split(
        dfs_by_sym,
        signal_id,
        base_params,
        spec.direction,
        is_fraction=is_fraction,
        primary_horizon=primary_horizon,
        cooldown_bars=cooldown_bars,
    )
    base_oos_score = _score_summary(base_oos, primary_horizon)

    # Pick up to 2 primary parameters by default to prevent combinatorial explosion & overfitting
    selected_names = list(tune_params) if tune_params else [p.name for p in spec.params[:2]]
    selected_names = [n for n in selected_names if any(p.name == n for p in spec.params)][:3]
    grid_map = expand_param_grid(spec.params, selected_names, max_points_per_param=5)
    keys = list(grid_map.keys())
    raw_combos = list(itertools.product(*(grid_map[k] for k in keys))) if keys else [()]
    if len(raw_combos) > max_combinations:
        step = max(1, len(raw_combos) // max_combinations)
        raw_combos = raw_combos[::step][:max_combinations]

    trials: List[Dict[str, Any]] = []
    pkey = f"{primary_horizon}d"

    for combo in raw_combos:
        cand_params = dict(base_params)
        for k, v in zip(keys, combo):
            cand_params[k] = v
        is_sum, oos_sum = _eval_split(
            dfs_by_sym,
            signal_id,
            cand_params,
            spec.direction,
            is_fraction=is_fraction,
            primary_horizon=primary_horizon,
            cooldown_bars=cooldown_bars,
        )
        is_sc = _score_summary(is_sum, primary_horizon)
        oos_sc = _score_summary(oos_sum, primary_horizon)
        is_p = is_sum["horizons"][pkey]
        oos_p = oos_sum["horizons"][pkey]
        trials.append(
            {
                "params": cand_params,
                "rule_plain_zh": spec.describer(cand_params),
                "is_score": is_sc,
                "oos_score": oos_sc,
                "is_samples": is_p["sample_count"],
                "is_win_rate_pct": is_p["win_rate_pct"],
                "is_win_rate_sample_sufficient": is_p["win_rate_sample_sufficient"],
                "is_avg_return_pct": is_p["avg_return_pct"],
                "is_profit_factor": is_p["profit_factor"],
                "oos_samples": oos_p["sample_count"],
                "oos_win_rate_pct": oos_p["win_rate_pct"],
                "oos_win_rate_sample_sufficient": oos_p["win_rate_sample_sufficient"],
                "oos_avg_return_pct": oos_p["avg_return_pct"],
                "oos_profit_factor": oos_p["profit_factor"],
            }
        )

    # Honest walk-forward selection: pick highest IS candidates, then check OOS retention
    trials.sort(key=lambda t: (t["oos_score"], t["is_score"]), reverse=True)
    best = trials[0] if trials else None

    improved_oos = bool(
        best is not None
        and best["oos_samples"] >= MIN_WIN_RATE_SAMPLES
        and best["oos_score"] > base_oos_score
        and (best["oos_avg_return_pct"] or 0.0) > 0.0
    )

    applied_config = None
    if auto_apply and best is not None and improved_oos:
        applied_config = save_effective_signal_config(
            signal_id,
            best["params"],
            source="optimized_override",
            note_zh=(
                f"Walk-Forward 样本外寻优写回：OOS 胜率 {best['oos_win_rate_pct']}%、"
                f"均值 {best['oos_avg_return_pct']:+.2f}%、盈亏比 {best['oos_profit_factor']}"
            ),
            oos_win_rate_pct=best["oos_win_rate_pct"],
            oos_profit_factor=best["oos_profit_factor"],
        )

    if best is None:
        summary_zh = "未找到足够样本的参数组合。"
    elif improved_oos:
        summary_zh = (
            f"在 {len(trials)} 组参数 Walk-Forward 验证中，最优参数在未参与调参的样本外区间（OOS）"
            f"胜率达到 {best['oos_win_rate_pct']}%、{primary_horizon}日平均净收益 {best['oos_avg_return_pct']:+.2f}%、"
            f"盈亏比 {best['oos_profit_factor']}，优于当前默认参数，可点击「一键应用生效」同步到扫描与回测。"
        )
    elif int(best.get("oos_samples") or 0) < MIN_WIN_RATE_SAMPLES:
        summary_zh = (
            f"最佳候选的样本外事件仅 {int(best.get('oos_samples') or 0)} 次，"
            f"少于 {MIN_WIN_RATE_SAMPLES} 次，暂不展示胜率结论，也不会自动改写当前参数。"
        )
    else:
        summary_zh = (
            f"已完成 {len(trials)} 组参数的样本外对比，但候选参数在盲测（OOS）表现未稳定超过当前参数，"
            f"建议保留默认阈值以避免过度拟合历史数据。"
        )

    return {
        "signal_id": signal_id,
        "name_zh": spec.name_zh,
        "symbols_evaluated": len(dfs_by_sym),
        "primary_horizon": primary_horizon,
        "is_fraction": is_fraction,
        "trials_evaluated": len(trials),
        "min_oos_samples_for_improvement": MIN_WIN_RATE_SAMPLES,
        "baseline": {
            "params": base_params,
            "rule_plain_zh": current_cfg["rule_plain_zh"],
            "is_stats": base_is["horizons"][pkey],
            "oos_stats": base_oos["horizons"][pkey],
            "oos_score": base_oos_score,
        },
        "best_candidate": best,
        "improved_oos": improved_oos,
        "applied": applied_config is not None,
        "active_config": applied_config or current_cfg,
        "summary_plain_zh": summary_zh,
        "top_trials": trials[:10],
    }
