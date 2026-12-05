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

from engine.dsl_compiler import compile_strategy_dsl
from engine.param_parser import (
    compute_code_hash,
    compute_params_signature,
    expand_param_grid,
    merge_and_coerce_params,
    parse_param_headers,
)
from engine.portfolio_backtester import (
    PreparedPortfolioData,
    _collect_v2_intents_by_date,
    run_portfolio_backtest,
)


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
    holdout_top_k: int = 3,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    public_only: bool = False,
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
            lightweight=True,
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
            lightweight=True,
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

        done_steps = est_total_steps
        _emit_progress("COMPLETED")
    except InterruptedError:
        if not public_only:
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

    trial_row = (
        {"experiment_uid": None}
        if public_only
        else record_research_trial(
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
            metrics={
                "oos_return_pct": champion["oos_metrics"]["total_return_pct"],
                "holdout_return_pct": champion["holdout_metrics"]["total_return_pct"] if champion["holdout_metrics"] else None,
                "net_return_2x_pct": cost_stress_2x["net_return_2x_pct"],
            },
        )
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
            "ledger_recorded": not public_only,
            "dataset_fingerprint": ds_fp,
            "prior_holdout_unseals": pollution_info["prior_holdout_unseals"],
            "cumulative_trials_on_dataset": pollution_info["cumulative_trials_on_universe"] + len(eval_records),
            "holdout_polluted": pollution_info["holdout_polluted"],
            "warning_zh": pollution_info["warning_zh"],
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
