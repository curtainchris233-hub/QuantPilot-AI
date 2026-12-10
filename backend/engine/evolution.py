"""Asynchronous Strategy Parameter Evolution & Anti-Overfitting Guard (Phase 3).

Implements a clean-room three-stage anti-overfitting workflow for both:
- Cross-Sectional Strategy DSL (`dsl_cross_section`)
- Python Strategy API V2 (`strategy_v2`)

Three strictly chronological, non-overlapping evaluation windows:
1. In-Sample (IS, first 50% of active window): explore candidate parameter sets.
2. Walk-Forward Out-of-Sample (OOS, next 30%): rank candidates by OOS risk-adjusted
   robustness, explicitly penalizing IS->OOS decay, excessive drawdown, and low sample count.
3. Blind Holdout (final 20%): strictly untouched during search! Evaluated ONCE at the end
   on only the top finalists (plus baseline for transparent before-vs-after comparison).

Designed to plug directly into `backend/jobs/runner.py` (`LocalResearchJobManager`) with
cooperative cancellation (`cancel_check`) and honest `done/total` progress reporting.
"""

from __future__ import annotations

import itertools
import json
import math
import random
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np

from backtest.metrics import compute_deflated_sharpe_ratio
from backtest.validator import compute_cpcv_pbo_from_returns
from engine.dsl_compiler import compile_strategy_dsl
from engine.evidence_provenance import build_strategy_evidence_envelope
from engine.param_parser import (
    compute_code_hash,
    compute_params_signature,
    expand_param_grid,
    merge_and_coerce_params,
    parse_param_headers,
)
from engine.strategy_verdict import evaluate_strategy_evidence
from engine.portfolio_backtester import (
    PreparedPortfolioData,
    _collect_v2_intents_by_date,
    prepare_portfolio_data,
    run_portfolio_backtest,
)
from quant_core.markets import periods_per_year_for, risk_free_rate_for


def _daily_returns_from_equity_curves(
    curves: Sequence[Sequence[Mapping[str, Any]]],
) -> Dict[str, float]:
    """Convert one or more capital-reset equity curves into a date-keyed return map."""
    out: Dict[str, float] = {}
    for curve in curves:
        points = sorted(
            (
                (str(point.get("date") or "")[:10], float(point.get("equity") or 0.0))
                for point in (curve or [])
                if point.get("date") and point.get("equity") is not None
            ),
            key=lambda item: item[0],
        )
        for (_, previous), (date_key, current) in zip(points, points[1:]):
            if previous <= 0 or not math.isfinite(previous) or not math.isfinite(current):
                continue
            out[date_key] = (current / previous) - 1.0
    return out


def _parameter_return_matrix(
    records: Sequence[Mapping[str, Any]],
) -> Optional[np.ndarray]:
    """Build a strictly aligned T×M matrix; return None instead of fabricating missing data."""
    series: List[Dict[str, float]] = []
    for record in records:
        curves = record.get("_evidence_equity_curves")
        if not isinstance(curves, (list, tuple)):
            return None
        returns = _daily_returns_from_equity_curves(curves)
        if len(returns) < 89:
            return None
        series.append(returns)
    if len(series) < 2:
        return None
    common_dates = set(series[0])
    for values in series[1:]:
        common_dates &= set(values)
    ordered_dates = sorted(common_dates)
    if len(ordered_dates) < 90:
        return None
    return np.asarray(
        [[values[date_key] for date_key in ordered_dates] for values in series],
        dtype=float,
    ).T


def _compute_evidence_dsr(
    full_backtest: Mapping[str, Any],
    *,
    benchmark_symbol: str,
    n_trials: int,
) -> Dict[str, Any]:
    curve = full_backtest.get("equity_curve")
    if not isinstance(curve, (list, tuple)) or len(curve) < 31:
        return {
            "success": False,
            "reason": "全样本净值曲线不足 31 个点，无法计算 DSR。",
            "dsr_pct": None,
        }
    equity = np.asarray([float(point.get("equity") or 0.0) for point in curve], dtype=float)
    if len(equity) < 31 or np.any(equity[:-1] <= 0):
        return {
            "success": False,
            "reason": "全样本净值曲线无效，无法计算 DSR。",
            "dsr_pct": None,
        }
    returns = np.diff(equity) / equity[:-1]
    result = compute_deflated_sharpe_ratio(
        returns,
        periods_per_year=periods_per_year_for(benchmark_symbol, "1d"),
        risk_free_rate=risk_free_rate_for(benchmark_symbol),
        n_trials=max(1, int(n_trials)),
    )
    dsr_pct = result.get("dsr_pct")
    return {
        "success": dsr_pct is not None,
        "dsr_pct": dsr_pct,
        "dsr_prob": result.get("dsr_prob"),
        "expected_max_sharpe": result.get("expected_max_sr"),
        "n_trials": result.get("n_trials"),
    }


def _audit_champion_prefix_invariance(
    *,
    kind: str,
    source_code: str,
    prepared: PreparedPortfolioData,
    champion_params: Mapping[str, Any],
    champion_full_backtest: Mapping[str, Any],
    name_zh: str,
    universe_ref: str,
    initial_capital: float,
    max_single_weight: float,
    realistic_costs: bool,
    cost_multiplier: float,
    stop_loss_pct: Optional[float],
    warmup_bars: int,
    start_date: str,
    cancel_check: Optional[Callable[[], bool]],
) -> Dict[str, Any]:
    """Re-run the champion on a shorter, forward-hidden prefix and compare the invariant region."""
    full_curve = champion_full_backtest.get("equity_curve")
    if not isinstance(full_curve, (list, tuple)) or len(full_curve) < 30:
        return {
            "success": False,
            "lookahead_flips": None,
            "reason": "全样本净值曲线不足，无法执行前缀截断检验。",
        }
    checkpoint_index = max(1, min(len(full_curve) - 2, int(round(len(full_curve) * 0.70))))
    cut_date = str(full_curve[checkpoint_index].get("date") or "")[:10]
    if not cut_date:
        return {
            "success": False,
            "lookahead_flips": None,
            "reason": "无法确定前缀截断日期。",
        }
    truncated_bars = {
        symbol: [
            dict(bar)
            for bar in bars
            if str(bar.get("date") or "")[:10] <= cut_date
        ]
        for symbol, bars in prepared.bar_dicts_by_symbol.items()
    }
    benchmark_bars = [
        {
            "date": str(index)[:10],
            "open": float(row["open"]),
            "high": float(row["high"]),
            "low": float(row["low"]),
            "close": float(row["close"]),
            "volume": float(row.get("volume") or 0.0),
        }
        for index, row in prepared.benchmark_df.iterrows()
        if str(index)[:10] <= cut_date
    ]
    try:
        truncated_prepared = prepare_portfolio_data(
            truncated_bars,
            benchmark_symbol=prepared.benchmark_symbol,
            benchmark_bars=benchmark_bars,
            min_bars_per_symbol=max(20, int(warmup_bars) + 1),
        )
        truncated_backtest = run_portfolio_backtest(
            kind=kind,
            source_code=source_code,
            prepared=truncated_prepared,
            name_zh=f"{name_zh} (前缀因果审计)",
            universe_ref=universe_ref,
            params=dict(champion_params),
            initial_capital=initial_capital,
            max_single_weight=max_single_weight,
            realistic_costs=realistic_costs,
            cost_multiplier=cost_multiplier,
            stop_loss_pct=stop_loss_pct,
            start_date=start_date,
            end_date=cut_date,
            warmup_bars=warmup_bars,
            cancel_check=cancel_check,
            lightweight=False,
        )
    except Exception as exc:
        return {
            "success": False,
            "lookahead_flips": None,
            "reason": f"前缀截断回测失败：{str(exc)[:180]}",
            "cutoff_date": cut_date,
        }

    full_by_date = {
        str(point.get("date") or "")[:10]: point for point in full_curve
    }
    mismatches: List[Dict[str, Any]] = []
    for point in truncated_backtest.get("equity_curve") or []:
        date_key = str(point.get("date") or "")[:10]
        full_point = full_by_date.get(date_key)
        if full_point is None:
            mismatches.append({"date": date_key, "reason": "MISSING_IN_FULL_RUN"})
        elif not math.isclose(
            float(point.get("equity") or 0.0),
            float(full_point.get("equity") or 0.0),
            abs_tol=0.01,
        ) or int(point.get("holdings_count") or 0) != int(
            full_point.get("holdings_count") or 0
        ):
            mismatches.append({"date": date_key, "reason": "EQUITY_OR_HOLDINGS_CHANGED"})
        if len(mismatches) >= 10:
            break

    full_trades_before_cut = [
        trade
        for trade in (champion_full_backtest.get("trades") or [])
        if str(trade.get("date") or "")[:10] <= cut_date
    ]
    if full_trades_before_cut != list(truncated_backtest.get("trades") or []):
        mismatches.append({"date": cut_date, "reason": "TRADE_SEQUENCE_CHANGED"})
    return {
        "success": True,
        "lookahead_flips": len(mismatches),
        "cutoff_date": cut_date,
        "checkpoint_index": checkpoint_index,
        "comparison_horizon_bars": len(truncated_backtest.get("equity_curve") or []),
        "mismatches": mismatches,
    }


def _split_three_windows(
    all_dates: Sequence[str],
    *,
    warmup_bars: int = 30,
) -> Dict[str, Tuple[str, str]]:
    """Split trading calendar chronologically into non-overlapping IS / OOS / Holdout windows."""
    min_warm = min(max(0, int(warmup_bars)), max(0, len(all_dates) - 45))
    active = list(all_dates[min_warm:])
    n = len(active)
    if n < 45:
        raise ValueError(
            f"有效交易日仅 {n} 天，至少需要 45 个交易日才能划分「样本内 / 样本外 / 盲测区」三段防过拟合校验。请将回测区间拉长至 1y 或 2y。"
        )
    is_end_idx = max(18, int(round(n * 0.50)))
    oos_end_idx = max(is_end_idx + 12, int(round(n * 0.80)))
    if oos_end_idx >= n - 6:
        oos_end_idx = n - 7
    if is_end_idx >= oos_end_idx - 6:
        is_end_idx = max(12, oos_end_idx - 10)

    return {
        "is": (active[0], active[is_end_idx - 1]),
        "oos": (active[is_end_idx], active[oos_end_idx - 1]),
        "holdout": (active[oos_end_idx], active[-1]),
        "full": (active[0], active[-1]),
    }


def _dedup_candidates(raw_list: Sequence[Dict[str, Any]], max_trials: int) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw_list:
        sig = compute_params_signature(item)
        if sig in seen:
            continue
        seen.add(sig)
        out.append(dict(item))
        if len(out) >= max_trials:
            break
    return out


def _build_dsl_candidate_space(
    source_code: str,
    *,
    universe_size: int,
    base_params: Optional[Mapping[str, Any]] = None,
    param_space: Optional[Mapping[str, Sequence[Any]]] = None,
) -> Tuple[Dict[str, Any], Dict[str, List[Any]]]:
    compiled = compile_strategy_dsl(source_code)
    baseline = {
        "top_n": int((base_params or {}).get("top_n") or compiled.top_n),
        "rebalance": str((base_params or {}).get("rebalance") or compiled.rebalance).lower(),
        "weight_scheme": str((base_params or {}).get("weight_scheme") or compiled.weight_scheme).lower(),
    }
    max_n = max(1, min(universe_size, 15))
    default_top_n = sorted(
        {
            max(1, min(max_n, v))
            for v in (2, 4, 6, 8, 10, baseline["top_n"])
            if v <= max_n or v == baseline["top_n"]
        }
    )
    space: Dict[str, List[Any]] = {
        "top_n": default_top_n or [baseline["top_n"]],
        "rebalance": ["weekly", "monthly"],
        "weight_scheme": ["equal", "inverse_vol", "score_weighted"],
    }
    if param_space:
        for k, vals in param_space.items():
            if k in ("top_n", "rebalance", "weight_scheme") and isinstance(vals, (list, tuple)) and vals:
                space[k] = list(vals)
    return baseline, space


def _build_v2_candidate_space(
    source_code: str,
    *,
    base_params: Optional[Mapping[str, Any]] = None,
    param_space: Optional[Mapping[str, Sequence[Any]]] = None,
) -> Tuple[Dict[str, Any], Dict[str, List[Any]], Dict[str, Any]]:
    specs = parse_param_headers(source_code)
    baseline = merge_and_coerce_params(specs, base_params)
    space: Dict[str, List[Any]] = {}
    spec_map = {s.name: s for s in specs}

    for s in specs:
        if param_space and s.name in param_space and param_space[s.name]:
            space[s.name] = [s.coerce(v) for v in param_space[s.name]]
            continue
        if not s.optimizable:
            space[s.name] = [baseline[s.name]]
            continue
        if s.param_type == "bool":
            space[s.name] = [True, False]
        elif s.param_type == "choice" and s.choices:
            space[s.name] = list(s.choices)
        elif s.min_val is not None and s.max_val is not None:
            step = s.step or ((s.max_val - s.min_val) / 4.0)
            vals: List[Any] = []
            cur = float(s.min_val)
            while cur <= float(s.max_val) + 1e-9 and len(vals) < 6:
                vals.append(s.coerce(cur))
                cur += float(step) if step > 0 else 1.0
            if baseline[s.name] not in vals:
                vals.append(baseline[s.name])
            space[s.name] = sorted(set(vals))
        else:
            space[s.name] = [baseline[s.name]]
    return baseline, space, spec_map


def _sample_from_space(
    baseline: Dict[str, Any],
    space: Mapping[str, Sequence[Any]],
    *,
    method: str,
    max_trials: int,
    seed: int = 42,
) -> List[Dict[str, Any]]:
    keys = list(space.keys())
    if not keys:
        return [dict(baseline)]

    if method == "grid":
        all_combos = [dict(baseline)]
        value_lists = [list(space[k]) for k in keys]
        # Guard combinatorial explosion deterministically
        total_cart = 1
        for vl in value_lists:
            total_cart *= max(1, len(vl))
        if total_cart <= max_trials * 4:
            for tup in itertools.product(*value_lists):
                all_combos.append(dict(zip(keys, tup)))
        else:
            rng = random.Random(seed)
            for _ in range(max_trials * 4):
                all_combos.append({k: rng.choice(list(space[k])) for k in keys})
        return _dedup_candidates(all_combos, max_trials)

    # random or initial coarse stage for adaptive_refine
    rng = random.Random(seed)
    sampled = [dict(baseline)]
    # Add single-parameter variations around baseline first for local interpretability
    for k in keys:
        for val in space[k]:
            cand = dict(baseline)
            cand[k] = val
            sampled.append(cand)
    # Fill remaining with random draws
    for _ in range(max_trials * 5):
        sampled.append({k: rng.choice(list(space[k])) for k in keys})
    return _dedup_candidates(sampled, max_trials)


def _generate_adaptive_neighbors(
    top_params: Sequence[Dict[str, Any]],
    space: Mapping[str, Sequence[Any]],
    already_seen: set[str],
    budget: int,
    *,
    seed: int = 108,
) -> List[Dict[str, Any]]:
    """Generate neighborhood perturbations around top-performing IS+OOS parameter sets."""
    if budget <= 0 or not top_params:
        return []
    rng = random.Random(seed)
    keys = list(space.keys())
    neighbors: List[Dict[str, Any]] = []

    for base in top_params:
        for k in keys:
            vals = list(space[k])
            if len(vals) <= 1:
                continue
            cur = base.get(k)
            try:
                idx = vals.index(cur)
            except ValueError:
                idx = 0
            for delta in (-1, 1):
                ni = idx + delta
                if 0 <= ni < len(vals):
                    cand = dict(base)
                    cand[k] = vals[ni]
                    sig = compute_params_signature(cand)
                    if sig not in already_seen:
                        already_seen.add(sig)
                        neighbors.append(cand)
                        if len(neighbors) >= budget:
                            return neighbors

    # Cross-pollinate pairs among top performers if budget remains
    attempts = 0
    while len(neighbors) < budget and attempts < budget * 8:
        attempts += 1
        p1 = rng.choice(list(top_params))
        p2 = rng.choice(list(top_params))
        cand = {k: (p1.get(k) if rng.random() < 0.5 else p2.get(k)) for k in keys}
        if rng.random() < 0.35 and keys:
            rk = rng.choice(keys)
            cand[rk] = rng.choice(list(space[rk]))
        sig = compute_params_signature(cand)
        if sig not in already_seen:
            already_seen.add(sig)
            neighbors.append(cand)
    return neighbors


def _score_candidate(is_m: Mapping[str, Any], oos_m: Mapping[str, Any]) -> Tuple[float, float]:
    """Compute anti-overfitting robustness score prioritizing OOS stability over raw IS return."""
    is_sharpe = float(is_m.get("sharpe_ratio") or 0.0)
    oos_sharpe = float(oos_m.get("sharpe_ratio") or 0.0)
    oos_calmar = float(oos_m.get("calmar_ratio") or 0.0)
    oos_dd = float(oos_m.get("max_drawdown_pct") or 0.0)
    oos_trades = int(oos_m.get("trade_count") or 0)

    if is_sharpe > 0.2:
        decay = max(0.0, (is_sharpe - oos_sharpe) / max(abs(is_sharpe), 0.5))
    else:
        decay = 0.0

    overfit_penalty = max(0.0, decay - 0.35) * 1.15
    low_trade_penalty = 0.9 if oos_trades == 0 else (0.5 if oos_trades < 3 else 0.0)
    dd_penalty = max(0.0, (oos_dd - 25.0) / 15.0)

    score = (
        oos_sharpe
        + 0.25 * max(-3.0, min(3.0, oos_calmar))
        + 0.15 * max(-3.0, min(3.0, is_sharpe))
        - overfit_penalty
        - low_trade_penalty
        - dd_penalty
    )
    return round(score, 4), round(decay, 3)


def _assign_verdict(
    is_m: Mapping[str, Any],
    oos_m: Mapping[str, Any],
    holdout_m: Mapping[str, Any],
    decay_ratio: float,
) -> Tuple[str, str]:
    """Classify candidate into PASS / WARN / REJECT with plain-Chinese reasoning."""
    oos_ret = float(oos_m.get("total_return_pct") or 0.0)
    oos_sharpe = float(oos_m.get("sharpe_ratio") or 0.0)
    oos_dd = float(oos_m.get("max_drawdown_pct") or 0.0)
    oos_trades = int(oos_m.get("trade_count") or 0)

    h_ret = float(holdout_m.get("total_return_pct") or 0.0)
    h_sharpe = float(holdout_m.get("sharpe_ratio") or 0.0)
    h_dd = float(holdout_m.get("max_drawdown_pct") or 0.0)
    h_trades = int(holdout_m.get("trade_count") or 0)

    if oos_trades < 2 and h_trades < 2:
        return (
            "REJECT",
            "样本外与盲测期几乎未触发有效成交（样本数不足），无法证明参数有效性，建议放宽筛选条件后重试。",
        )

    if (
        oos_sharpe >= 0.45
        and oos_ret > 0.0
        and h_sharpe >= 0.10
        and h_ret > -5.0
        and oos_dd <= 35.0
        and h_dd <= 35.0
        and decay_ratio <= 0.70
    ):
        return (
            "PASS",
            f"通过样本外与盲测双重验真：样本外收益 {oos_ret:+.2f}%（夏普 {oos_sharpe:.2f}），盲测区收益 {h_ret:+.2f}%（夏普 {h_sharpe:.2f}，回撤 -{h_dd:.1f}%），衰减可控，适合固化为策略版本进入纯信号追踪。",
        )

    if (oos_sharpe > 0.0 or h_sharpe > 0.0) and oos_dd <= 45.0 and h_ret > -15.0:
        reasons: List[str] = []
        if decay_ratio > 0.70:
            reasons.append("样本外相对样本内有一定收益衰减")
        if h_ret <= 0:
            reasons.append(f"盲测期略有回撤（{h_ret:+.2f}%）")
        if oos_trades < 4:
            reasons.append(f"样本外交易次数偏少（{oos_trades} 笔）")
        detail = "、".join(reasons) if reasons else "风险收益比尚不够突出"
        return (
            "WARN",
            f"谨慎观察（{detail}）：样本外收益 {oos_ret:+.2f}%、盲测区收益 {h_ret:+.2f}%。建议先固化并仅开启纯信号观察，切勿直接用于真实资金交易。",
        )

    return (
        "REJECT",
        f"未通过防过拟合检验：样本外收益 {oos_ret:+.2f}%（夏普 {oos_sharpe:.2f}）、盲测区收益 {h_ret:+.2f}%（夏普 {h_sharpe:.2f}），存在较明显的过拟合或失效风险，不建议启用。",
    )


def run_strategy_evolution(
    *,
    kind: str,
    source_code: str,
    prepared: PreparedPortfolioData,
    name_zh: str = "策略参数进化",
    universe_ref: str = "watchlist:all",
    base_params: Optional[Mapping[str, Any]] = None,
    param_space: Optional[Mapping[str, Sequence[Any]]] = None,
    search_method: str = "adaptive_refine",
    max_trials: int = 16,
    initial_capital: float = 100000.0,
    max_single_weight: float = 0.35,
    realistic_costs: bool = True,
    cost_multiplier: float = 1.0,
    stop_loss_pct: Optional[float] = None,
    warmup_bars: int = 30,
    interval: str = "1d",
    holdout_top_k: int = 3,
    data_source: str = "UNKNOWN",
    dataset_scope_fingerprint: Optional[str] = None,
    dataset_content_fingerprint: Optional[str] = None,
    data_as_of: Optional[str] = None,
    evidence_config: Optional[Mapping[str, Any]] = None,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """Run three-stage IS -> OOS -> Blind Holdout parameter evolution over `prepared` data."""
    kind_norm = str(kind or "dsl_cross_section").strip().lower()
    if kind_norm not in ("dsl_cross_section", "strategy_v2", "builtin_portfolio"):
        raise ValueError(f"参数进化仅支持 dsl_cross_section、builtin_portfolio 或 strategy_v2，收到：{kind_norm}")

    method = str(search_method or "adaptive_refine").strip().lower()
    if method not in ("grid", "random", "adaptive_refine"):
        method = "adaptive_refine"

    budget = max(2, min(int(max_trials or 16), 48))
    windows = _split_three_windows(prepared.all_dates, warmup_bars=warmup_bars)
    is_start, is_end = windows["is"]
    oos_start, oos_end = windows["oos"]
    h_start, h_end = windows["holdout"]
    full_start, full_end = windows["full"]
    effective_evidence_config = {
        **dict(evidence_config or {}),
        "config_version": 1,
        "interval": str(interval or "1d"),
        "initial_capital": float(initial_capital),
        "max_single_weight": float(max_single_weight),
        "realistic_costs": bool(realistic_costs),
        "cost_multiplier": float(cost_multiplier or 1.0),
        "stop_loss_pct": float(stop_loss_pct) if stop_loss_pct is not None else None,
        "warmup_bars": int(warmup_bars),
        "search_method": method,
        "max_trials": int(budget),
        "holdout_top_k": int(holdout_top_k),
        "windows": windows,
    }

    if kind_norm == "dsl_cross_section":
        baseline, space = _build_dsl_candidate_space(
            source_code,
            universe_size=len(prepared.ohlcv_by_symbol),
            base_params=base_params,
            param_space=param_space,
        )
        code_hash = compile_strategy_dsl(source_code).code_hash
    elif kind_norm == "builtin_portfolio":
        from engine.builtin_portfolio_adapters import compile_builtin_portfolio_spec

        compiled_b = compile_builtin_portfolio_spec(source_code, param_overrides=base_params)
        baseline = {
            **compiled_b.params,
            "top_n": compiled_b.top_n,
            "rebalance": compiled_b.rebalance,
            "weight_scheme": compiled_b.weight_scheme,
        }
        max_n = max(1, min(len(prepared.ohlcv_by_symbol), 10))
        space = {
            "top_n": sorted({max(1, min(max_n, v)) for v in (2, 3, 4, 5, baseline["top_n"])}),
            "weight_scheme": ["equal", "inverse_vol"],
        }
        if compiled_b.adapter_id == "pead_catalyst_drift":
            space["hold_bars"] = [7, 10, 14]
        elif compiled_b.adapter_id == "crypto_liquidity_orderflow":
            space["entry_z"] = [0.40, 0.55, 0.75]
        elif compiled_b.adapter_id == "chanlun_multitimeframe_resonance":
            space["min_adx"] = [12.0, 15.0, 20.0]
        else:
            space["rebalance"] = ["weekly", "monthly"]
        if param_space:
            for k, vals in param_space.items():
                if isinstance(vals, (list, tuple)) and vals:
                    space[k] = list(vals)
        code_hash = compiled_b.code_hash
    else:
        baseline, space, _ = _build_v2_candidate_space(
            source_code,
            base_params=base_params,
            param_space=param_space,
        )
        code_hash = compute_code_hash(source_code)

    baseline_sig = compute_params_signature(baseline)
    coarse_budget = max(2, int(round(budget * 0.65))) if method == "adaptive_refine" else budget
    initial_candidates = _sample_from_space(baseline, space, method=method, max_trials=coarse_budget)

    seen_sigs = {compute_params_signature(c) for c in initial_candidates}
    eval_records: List[Dict[str, Any]] = []

    est_total_steps = budget + max(1, min(int(holdout_top_k), 4)) + 1
    done_steps = 0

    def _emit_progress(stage: str) -> None:
        if progress_cb is not None:
            progress_cb(min(done_steps, est_total_steps), est_total_steps, stage)

    def _evaluate_is_oos(cand_params: Dict[str, Any], stage_label: str) -> Optional[Dict[str, Any]]:
        nonlocal done_steps
        if cancel_check is not None and cancel_check():
            raise InterruptedError("STRATEGY_EVOLUTION_CANCELLED")

        v2_intents_up_to_oos = None
        if kind_norm == "strategy_v2":
            # STRICT BLIND HOLDOUT ISOLATION: only pass bars <= oos_end to sandbox during search!
            v2_intents_up_to_oos, _ = _collect_v2_intents_by_date(
                source_code,
                prepared,
                params=cand_params,
                max_date=oos_end,
            )

        is_res = run_portfolio_backtest(
            kind=kind_norm,
            source_code=source_code,
            prepared=prepared,
            name_zh=name_zh,
            universe_ref=universe_ref,
            params=cand_params,
            initial_capital=initial_capital,
            max_single_weight=max_single_weight,
            realistic_costs=realistic_costs,
            cost_multiplier=cost_multiplier,
            stop_loss_pct=stop_loss_pct,
            start_date=is_start,
            end_date=is_end,
            warmup_bars=warmup_bars,
            precomputed_v2_intents=v2_intents_up_to_oos,
            cancel_check=cancel_check,
            lightweight=False,
        )
        oos_res = run_portfolio_backtest(
            kind=kind_norm,
            source_code=source_code,
            prepared=prepared,
            name_zh=name_zh,
            universe_ref=universe_ref,
            params=cand_params,
            initial_capital=initial_capital,
            max_single_weight=max_single_weight,
            realistic_costs=realistic_costs,
            cost_multiplier=cost_multiplier,
            stop_loss_pct=stop_loss_pct,
            start_date=oos_start,
            end_date=oos_end,
            warmup_bars=warmup_bars,
            precomputed_v2_intents=v2_intents_up_to_oos,
            cancel_check=cancel_check,
            lightweight=False,
        )
        is_m = is_res["metrics"]
        oos_m = oos_res["metrics"]
        rob_score, decay = _score_candidate(is_m, oos_m)
        sig = compute_params_signature(cand_params)
        done_steps += 1
        _emit_progress(stage_label)
        return {
            "signature": sig,
            "is_baseline": sig == baseline_sig,
            "params": dict(cand_params),
            "robustness_score": rob_score,
            "decay_ratio": decay,
            "is_metrics": is_m,
            "oos_metrics": oos_m,
            "_evidence_equity_curves": [
                is_res.get("equity_curve") or [],
                oos_res.get("equity_curve") or [],
            ],
            "holdout_metrics": None,
            "verdict": None,
            "verdict_summary_zh": None,
        }

    from engine.factors.analyzer import (
        check_holdout_pollution,
        compute_dataset_fingerprint,
        record_research_trial,
    )

    ds_fp = compute_dataset_fingerprint(
        universe_ref,
        sorted(prepared.ohlcv_by_symbol.keys()),
        prepared.all_dates,
    )
    pollution_info = check_holdout_pollution(
        universe_ref,
        h_start,
        h_end,
        dataset_fingerprint=ds_fp,
    )
    holdout_entered = False
    pbo_result: Dict[str, Any] = {}
    dsr_result: Dict[str, Any] = {}
    lookahead_result: Dict[str, Any] = {}
    formal_evidence_result: Dict[str, Any] = {}

    try:
        # Stage 1: Coarse / Grid / Random IS + OOS search
        _emit_progress("SEARCHING_IS_OOS")
        for cand in initial_candidates:
            rec = _evaluate_is_oos(cand, "SEARCHING_IS_OOS")
            if rec is not None:
                eval_records.append(rec)

        # Stage 2 (adaptive_refine only): Refine around Top-3 IS+OOS regions
        if method == "adaptive_refine" and len(eval_records) < budget:
            eval_records.sort(key=lambda r: (-r["robustness_score"], r["signature"]))
            top_parents = [r["params"] for r in eval_records[:3]]
            refine_budget = budget - len(eval_records)
            neighbors = _generate_adaptive_neighbors(top_parents, space, seen_sigs, refine_budget)
            for cand in neighbors:
                rec = _evaluate_is_oos(cand, "REFINING_PLATEAU")
                if rec is not None:
                    eval_records.append(rec)

        eval_records.sort(key=lambda r: (-r["robustness_score"], r["signature"]))

        # Stage 3: Blind Holdout Audit ONLY on Top-K finalists + Baseline (never searched on!)
        finalists: List[Dict[str, Any]] = list(eval_records[: max(1, min(int(holdout_top_k), len(eval_records)))])
        if not any(r["is_baseline"] for r in finalists):
            base_rec = next((r for r in eval_records if r["is_baseline"]), None)
            if base_rec is not None:
                finalists.append(base_rec)

        _emit_progress("BLIND_HOLDOUT_AUDIT")
        holdout_entered = True
        for rec in finalists:
            if cancel_check is not None and cancel_check():
                raise InterruptedError("STRATEGY_EVOLUTION_CANCELLED")
            h_res = run_portfolio_backtest(
                kind=kind_norm,
                source_code=source_code,
                prepared=prepared,
                name_zh=name_zh,
                universe_ref=universe_ref,
                params=rec["params"],
                initial_capital=initial_capital,
                max_single_weight=max_single_weight,
                realistic_costs=realistic_costs,
                cost_multiplier=cost_multiplier,
                stop_loss_pct=stop_loss_pct,
                start_date=h_start,
                end_date=h_end,
                warmup_bars=warmup_bars,
                cancel_check=cancel_check,
                lightweight=True,
            )
            rec["holdout_metrics"] = h_res["metrics"]
            v_code, v_zh = _assign_verdict(rec["is_metrics"], rec["oos_metrics"], rec["holdout_metrics"], rec["decay_ratio"])
            if v_code == "PASS" and pollution_info["holdout_polluted"]:
                v_code = "WARN"
                v_zh = f"{pollution_info['warning_zh']} 原始评估：{v_zh}"
            rec["verdict"] = v_code
            rec["verdict_summary_zh"] = v_zh
            done_steps += 1
            _emit_progress("BLIND_HOLDOUT_AUDIT")

        # Select champion strictly among holdout-audited top candidates (preferring PASS > WARN > REJECT, then robustness)
        verdict_rank = {"PASS": 2, "WARN": 1, "REJECT": 0}
        audited_top = [r for r in eval_records[: max(1, min(int(holdout_top_k), len(eval_records)))] if r["holdout_metrics"]]
        audited_top.sort(
            key=lambda r: (
                -verdict_rank.get(str(r["verdict"]), 0),
                -float(r["robustness_score"]),
                r["signature"],
            )
        )
        champion = audited_top[0] if audited_top else finalists[0]
        baseline_record = next((r for r in eval_records if r["is_baseline"]), champion)

        pbo_records = [champion] + [
            record
            for record in eval_records
            if record.get("signature") != champion.get("signature")
        ]
        benchmark_for_stats = str(
            getattr(prepared, "benchmark_symbol", "") or "QQQ"
        )
        pbo_matrix = _parameter_return_matrix(pbo_records)
        if pbo_matrix is None:
            pbo_result = {
                "success": False,
                "pbo": None,
                "reason": "候选配置缺少共同对齐的收益序列，无法计算 CPCV/PBO。",
            }
        else:
            pbo_result = compute_cpcv_pbo_from_returns(
                pbo_matrix,
                periods_per_year=periods_per_year_for(benchmark_for_stats, "1d"),
                risk_free_rate=risk_free_rate_for(benchmark_for_stats),
            )
        champion["oos_metrics"] = {
            **dict(champion["oos_metrics"]),
            "pbo": pbo_result.get("pbo"),
        }

        # Full-window detailed curve + 2x Transaction Cost Stress Test for the champion (Manual §8.2 & §9.3)
        _emit_progress("FINALIZING_CHAMPION")
        champion_full_backtest = run_portfolio_backtest(
            kind=kind_norm,
            source_code=source_code,
            prepared=prepared,
            name_zh=name_zh,
            universe_ref=universe_ref,
            params=champion["params"],
            initial_capital=initial_capital,
            max_single_weight=max_single_weight,
            realistic_costs=realistic_costs,
            cost_multiplier=cost_multiplier,
            stop_loss_pct=stop_loss_pct,
            start_date=full_start,
            end_date=full_end,
            warmup_bars=warmup_bars,
            cancel_check=cancel_check,
            lightweight=False,
        )

        stress_mult = max(2.0, float(cost_multiplier or 1.0) * 2.0)
        champion_2x_backtest = run_portfolio_backtest(
            kind=kind_norm,
            source_code=source_code,
            prepared=prepared,
            name_zh=f"{name_zh} (2x成本压力)",
            universe_ref=universe_ref,
            params=champion["params"],
            initial_capital=initial_capital,
            max_single_weight=max_single_weight,
            realistic_costs=True,
            cost_multiplier=stress_mult,
            stop_loss_pct=stop_loss_pct,
            start_date=full_start,
            end_date=full_end,
            warmup_bars=warmup_bars,
            cancel_check=cancel_check,
            lightweight=True,
        )
        m_1x = champion_full_backtest["metrics"]
        m_2x = champion_2x_backtest["metrics"]
        ret_1x = float(m_1x.get("total_return_pct") or 0.0)
        ret_2x = float(m_2x.get("total_return_pct") or 0.0)
        sh_1x = float(m_1x.get("sharpe_ratio") or 0.0)
        sh_2x = float(m_2x.get("sharpe_ratio") or 0.0)
        survives_2x = bool(ret_2x > 0.0 or (ret_1x > 0.0 and ret_2x > -2.0))
        cost_stress_2x = {
            "base_cost_multiplier": float(cost_multiplier or 1.0),
            "stress_cost_multiplier": stress_mult,
            "net_return_1x_pct": round(ret_1x, 2),
            "net_return_2x_pct": round(ret_2x, 2),
            "return_erosion_pct": round(ret_1x - ret_2x, 2),
            "sharpe_1x": round(sh_1x, 3),
            "sharpe_2x": round(sh_2x, 3),
            "cost_drag_1x_pct": round(float(m_1x.get("cost_drag_pct") or 0.0), 2),
            "cost_drag_2x_pct": round(float(m_2x.get("cost_drag_pct") or 0.0), 2),
            "survives_2x_cost": survives_2x,
            "summary_plain_zh": (
                f"双倍交易成本压力测试：标准成本净收益 {ret_1x:+.2f}%（夏普 {sh_1x:.2f}）→ 2倍摩擦下净收益 {ret_2x:+.2f}%（夏普 {sh_2x:.2f}），"
                + ("仍保持正收益/抗摩擦韧性良好。" if survives_2x else "成本翻倍后收益显著转负，说明策略换手偏高、对滑点较敏感。")
            ),
        }
        champion_full_backtest["cost_stress_2x"] = cost_stress_2x

        dsr_result = _compute_evidence_dsr(
            champion_full_backtest,
            benchmark_symbol=benchmark_for_stats,
            n_trials=len(eval_records),
        )
        lookahead_result = _audit_champion_prefix_invariance(
            kind=kind_norm,
            source_code=source_code,
            prepared=prepared,
            champion_params=champion["params"],
            champion_full_backtest=champion_full_backtest,
            name_zh=name_zh,
            universe_ref=universe_ref,
            initial_capital=initial_capital,
            max_single_weight=max_single_weight,
            realistic_costs=realistic_costs,
            cost_multiplier=cost_multiplier,
            stop_loss_pct=stop_loss_pct,
            warmup_bars=warmup_bars,
            start_date=full_start,
            cancel_check=cancel_check,
        )
        champion["oos_metrics"] = {
            **dict(champion["oos_metrics"]),
            "dsr_pct": dsr_result.get("dsr_pct"),
            "stress_2x_return_pct": float(cost_stress_2x["net_return_2x_pct"]),
            "lookahead_flips": lookahead_result.get("lookahead_flips"),
        }
        champion_full_backtest["metrics"] = {
            **dict(champion_full_backtest["metrics"]),
            "dsr_pct": dsr_result.get("dsr_pct"),
            "pbo": pbo_result.get("pbo"),
            "stress_2x_return_pct": float(cost_stress_2x["net_return_2x_pct"]),
            "lookahead_flips": lookahead_result.get("lookahead_flips"),
        }
        formal_evidence_result = evaluate_strategy_evidence(
            metrics_is=champion["is_metrics"],
            metrics_oos=champion["oos_metrics"],
            metrics_holdout=champion["holdout_metrics"],
            metrics_full=champion_full_backtest["metrics"],
            interval=interval,
        )
        if champion["verdict"] != "REJECT" and formal_evidence_result["verdict"] != "PASS":
            champion["verdict"] = formal_evidence_result["verdict"]
            champion["verdict_summary_zh"] = formal_evidence_result["summary_zh"]
        elif formal_evidence_result["verdict"] == "REJECT":
            champion["verdict"] = "REJECT"
            champion["verdict_summary_zh"] = formal_evidence_result["summary_zh"]

        done_steps = est_total_steps
        _emit_progress("COMPLETED")
    except InterruptedError:
        record_research_trial(
            run_kind="EVOLUTION_SEARCH",
            name_zh=name_zh,
            kind=kind_norm,
            code_hash=code_hash,
            universe_ref=universe_ref,
            dataset_fingerprint=ds_fp,
            holdout_window_key=pollution_info["holdout_window_key"],
            holdout_unsealed=holdout_entered,
            trials_count=max(1, len(eval_records)),
            cost_multiplier=cost_multiplier,
            status="CANCELLED",
            verdict=None,
            holdout_polluted=pollution_info["holdout_polluted"],
            summary_zh="用户或系统取消了参数进化任务（按规范不生成可晋级报告，已记入全量试验台账）。",
        )
        raise

    resolved_overlay = (
        dict(champion_full_backtest.get("risk_overlay") or {})
        if isinstance(champion_full_backtest.get("risk_overlay"), Mapping)
        else {}
    )
    overlay_active = bool(
        resolved_overlay.get("regime_cash_shield")
        or resolved_overlay.get("daily_atr_stop_enabled")
        or resolved_overlay.get("cash_parking_symbol")
        or float(resolved_overlay.get("target_vol_pct") or 0.0) > 0.0
    )
    effective_max_single_weight = (
        float(resolved_overlay.get("max_single_weight_pct") or 35.0) / 100.0
        if overlay_active
        else float(max_single_weight)
    )
    execution_config = {
        "config_version": 1,
        "kind": kind_norm,
        "interval": str(interval or "1d").lower(),
        "initial_capital": float(initial_capital),
        "max_single_weight": effective_max_single_weight,
        "stop_loss_pct": stop_loss_pct,
        "realistic_costs": bool(realistic_costs),
        "cost_multiplier": float(cost_multiplier or 1.0),
        "warmup_bars": int(warmup_bars),
        "rebalance": champion_full_backtest.get("rebalance"),
        "top_n": champion_full_backtest.get("top_n"),
        "weight_scheme": champion_full_backtest.get("weight_scheme"),
        "risk_overlay": resolved_overlay,
        "benchmark_symbol": str(
            champion_full_backtest.get("benchmark_symbol")
            or getattr(prepared, "benchmark_symbol", "")
            or ""
        ).upper(),
        "backtest_start_date": full_start,
        "backtest_end_date": full_end,
    }
    evidence_envelope = build_strategy_evidence_envelope(
        kind=kind_norm,
        code_hash=code_hash,
        params=champion["params"],
        interval=interval,
        is_metrics=champion["is_metrics"],
        oos_metrics=champion["oos_metrics"],
        holdout_metrics=champion["holdout_metrics"],
        full_metrics=champion_full_backtest["metrics"],
        stress_2x_return_pct=float(cost_stress_2x["net_return_2x_pct"]),
        dataset_scope_fingerprint=dataset_scope_fingerprint or ds_fp,
        dataset_content_fingerprint=dataset_content_fingerprint,
        data_source=data_source,
        data_as_of=data_as_of,
        evidence_config=effective_evidence_config,
        execution_config=execution_config,
        universe_symbols=sorted(prepared.ohlcv_by_symbol.keys()),
    )
    trial_row = record_research_trial(
        run_kind="EVOLUTION_SEARCH",
        name_zh=name_zh,
        kind=kind_norm,
        code_hash=code_hash,
        universe_ref=universe_ref,
        dataset_fingerprint=ds_fp,
        holdout_window_key=pollution_info["holdout_window_key"],
        holdout_unsealed=True,
        trials_count=len(eval_records),
        cost_multiplier=cost_multiplier,
        status="SUCCEEDED",
        verdict=champion["verdict"],
        holdout_polluted=pollution_info["holdout_polluted"],
        summary_zh=champion["verdict_summary_zh"],
        metrics=evidence_envelope,
    )

    leaderboard = [
        {
            "rank": idx + 1,
            "is_baseline": r["is_baseline"],
            "params": r["params"],
            "robustness_score": r["robustness_score"],
            "decay_ratio": r["decay_ratio"],
            "is_return_pct": r["is_metrics"]["total_return_pct"],
            "is_sharpe": r["is_metrics"]["sharpe_ratio"],
            "oos_return_pct": r["oos_metrics"]["total_return_pct"],
            "oos_sharpe": r["oos_metrics"]["sharpe_ratio"],
            "oos_max_drawdown_pct": r["oos_metrics"]["max_drawdown_pct"],
            "oos_trades": r["oos_metrics"]["trade_count"],
            "holdout_return_pct": r["holdout_metrics"]["total_return_pct"] if r["holdout_metrics"] else None,
            "holdout_sharpe": r["holdout_metrics"]["sharpe_ratio"] if r["holdout_metrics"] else None,
            "holdout_max_drawdown_pct": r["holdout_metrics"]["max_drawdown_pct"] if r["holdout_metrics"] else None,
            "verdict": r["verdict"],
            "verdict_summary_zh": r["verdict_summary_zh"],
        }
        for idx, r in enumerate(eval_records[:20])
    ]

    return {
        "name_zh": name_zh,
        "kind": kind_norm,
        "code_hash": code_hash,
        "universe_ref": universe_ref,
        "symbols_evaluated": len(prepared.ohlcv_by_symbol),
        "search_method": method,
        "trials_evaluated": len(eval_records),
        "windows": {
            "in_sample": {"start": is_start, "end": is_end},
            "out_of_sample": {"start": oos_start, "end": oos_end},
            "holdout_blind": {"start": h_start, "end": h_end},
        },
        "verdict": champion["verdict"],
        "verdict_summary_zh": champion["verdict_summary_zh"],
        "cost_stress_2x": cost_stress_2x,
        "trial_governance": {
            "experiment_uid": trial_row.get("experiment_uid"),
            "dataset_fingerprint": ds_fp,
            "dataset_content_fingerprint": dataset_content_fingerprint,
            "data_source": str(data_source or "UNKNOWN").upper(),
            "data_as_of": data_as_of,
            "evidence_config": effective_evidence_config,
            "execution_config": execution_config,
            "prior_holdout_unseals": pollution_info["prior_holdout_unseals"],
            "cumulative_trials_on_dataset": pollution_info["cumulative_trials_on_universe"] + len(eval_records),
            "holdout_polluted": pollution_info["holdout_polluted"],
            "warning_zh": pollution_info["warning_zh"],
            "anti_overfit": {
                "pbo": pbo_result,
                "dsr": dsr_result,
                "prefix_truncation": lookahead_result,
                "formal_evidence": formal_evidence_result,
            },
        },
        "champion": {
            "params": champion["params"],
            "robustness_score": champion["robustness_score"],
            "decay_ratio": champion["decay_ratio"],
            "is_metrics": champion["is_metrics"],
            "oos_metrics": champion["oos_metrics"],
            "holdout_metrics": champion["holdout_metrics"],
            "verdict": champion["verdict"],
            "verdict_summary_zh": champion["verdict_summary_zh"],
        },
        "baseline": {
            "params": baseline_record["params"],
            "robustness_score": baseline_record["robustness_score"],
            "is_metrics": baseline_record["is_metrics"],
            "oos_metrics": baseline_record["oos_metrics"],
            "holdout_metrics": baseline_record["holdout_metrics"],
            "verdict": baseline_record["verdict"],
        },
        "leaderboard": leaderboard,
        "champion_backtest": champion_full_backtest,
    }
