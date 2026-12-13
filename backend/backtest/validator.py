"""Walk-Forward Out-of-Sample Validator, Combinatorial Purged CV (CPCV + PBO), Batch Scanner & Risk-Parity Optimizer.

Absorbs institutional quantitative validation principles:
  * Rolling Purged Walk-Forward In-Sample (IS) -> Warmed-Up Out-of-Sample (OOS) validation.
  * Combinatorial Purged Cross-Validation (`skfolio.model_selection.CombinatorialPurgedCV`) & CSCV
    Probability of Backtest Overfitting (`PBO`, Bailey et al. 2016).
  * Ledoit-Wolf (2004) analytical shrinkage covariance matrix for stable Risk Parity & Minimum-Variance
    portfolio weight allocation.
"""

from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
import math
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from backtest.engine import BacktestEngine, prepare_backtest_frame
from backtest.gate import BacktestGate
from backtest.robustness import DEFAULT_STRATEGY_GRIDS, EXECUTION_RISK_PARAMS, _is_valid_param_pair
from backtest.strategies import get_available_strategies
from strategy_lab.indicators import normalize_market_code, periods_per_year_for, risk_free_rate_for


def _init_bounded_bt_worker() -> None:
    """Enforce single-threaded BLAS/OpenMP inside worker processes (A44 resource bound)."""
    os.environ["OMP_NUM_THREADS"] = "1"
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    os.environ["MKL_NUM_THREADS"] = "1"
    os.environ["NUMEXPR_NUM_THREADS"] = "1"


def _eval_single_grid_task(task: Dict[str, Any]) -> Dict[str, Any]:
    return BacktestEngine.run_backtest(
        symbol=task["symbol"],
        bars=task["bars"],
        warmup_bars=task.get("warmup_bars"),
        interval=task.get("interval", "1d"),
        strategy_id=task["strategy_id"],
        strategy_params=task["strategy_params"],
        initial_capital=task["initial_capital"],
        commission_per_trade=task["commission_per_trade"],
        slippage_pct=task["slippage_pct"],
        engine_mode=task.get("engine_mode", "accelerated"),
        **task["exec_kw"],
    )


def run_parameter_grid_accelerated(
    *,
    symbol: str,
    bars: Sequence[Dict[str, Any]],
    strategy_id: str,
    param_candidates: Sequence[Tuple[Dict[str, Any], Dict[str, Any]]],
    interval: str = "1d",
    warmup_bars: Optional[Sequence[Dict[str, Any]]] = None,
    initial_capital: float = 100000.0,
    commission_per_trade: float = 1.0,
    slippage_pct: float = 0.0005,
    engine_mode: str = "accelerated",
    max_workers: int = 1,
    closed_bars_only: bool = False,
) -> List[Dict[str, Any]]:
    """Evaluate a batch of parameter candidates with pre-parsed frame reuse or bounded multiprocessing (max_workers <= 2).

    ``closed_bars_only`` defaults to False because callers already hand over a closed-bar
    slice (see ``backtest.closed_bars``); pass True when the caller hands over raw provider bars.
    """
    bar_list = list(bars or [])
    warm_list = list(warmup_bars) if warmup_bars is not None else None
    capped_workers = min(max(1, int(max_workers)), 2, max(1, (os.cpu_count() or 1)))

    if capped_workers > 1 and len(param_candidates) >= 6:
        tasks = [
            {
                "symbol": symbol,
                "bars": bar_list,
                "warmup_bars": warm_list,
                "interval": interval,
                "strategy_id": strategy_id,
                "strategy_params": dict(sp),
                "initial_capital": initial_capital,
                "commission_per_trade": commission_per_trade,
                "slippage_pct": slippage_pct,
                "engine_mode": engine_mode,
                "exec_kw": {**dict(ek), "closed_bars_only": closed_bars_only},
            }
            for sp, ek in param_candidates
        ]
        with ProcessPoolExecutor(max_workers=capped_workers, initializer=_init_bounded_bt_worker) as pool:
            return list(pool.map(_eval_single_grid_task, tasks))

    use_acc = str(engine_mode or "accelerated").lower() != "baseline"
    prep: Optional[Dict[str, Any]] = None
    gate: Optional[Any] = None
    if use_acc:
        strat_meta = get_available_strategies().get(strategy_id)
        if strat_meta is not None:
            prep = prepare_backtest_frame(
                symbol,
                bar_list,
                warmup_bars=warm_list,
                interval=interval,
                closed_bars_only=closed_bars_only,
            )
            gate = BacktestGate.validate(
                symbol,
                prep["eval_bars"],
                initial_capital,
                strategy_id,
                applicable_markets=strat_meta.get("applicable_markets"),
                supported_intervals=strat_meta.get("supported_intervals"),
                interval=interval,
            )

    return [
        BacktestEngine.run_backtest(
            symbol=symbol,
            bars=bar_list,
            warmup_bars=warm_list,
            interval=interval,
            strategy_id=strategy_id,
            strategy_params=sp,
            initial_capital=initial_capital,
            commission_per_trade=commission_per_trade,
            slippage_pct=slippage_pct,
            _prepared_slice=prep,
            _prevalidated_gate=gate,
            engine_mode=engine_mode,
            closed_bars_only=closed_bars_only,
            **ek,
        )
        for sp, ek in param_candidates
    ]


def run_walk_forward_validation(
    *,
    symbol: str,
    bars: List[Dict[str, Any]],
    strategy_id: str = "chanlun_structure",
    strategy_params: Optional[Dict[str, Any]] = None,
    initial_capital: float = 100000.0,
    commission_per_trade: float = 1.0,
    slippage_pct: float = 0.0005,
    stop_loss_pct: Optional[float] = 0.06,
    take_profit_pct: Optional[float] = 0.15,
    cooldown_bars: int = 0,
    trailing_stop_pct: Optional[float] = None,
    partial_tp_pct: Optional[float] = None,
    n_splits: int = 3,
    embargo_bars: int = 2,
    closed_bars_only: bool = True,
    interval: str = "1d",
) -> Dict[str, Any]:
    """Run rolling Purged Walk-Forward In-Sample / Warmed-Up Out-of-Sample validation on historical bars.

    ``closed_bars_only`` is forwarded to every fold backtest so walk-forward uses the same
    closed-bar set as the synchronous/async backtest entries (`backtest.closed_bars`).
    """
    total = len(bars)
    min_fold_bars = 50
    if total < 130:
        return {
            "success": False,
            "symbol": symbol,
            "strategy_id": strategy_id,
            "verdict": "INSUFFICIENT_HISTORY",
            "verdict_label": "历史样本不足（至少需 130 根 K 线进行样本外切分）",
            "folds": [],
            "summary": None,
        }

    embargo = max(0, min(int(embargo_bars), 10))
    splits = max(2, min(int(n_splits), 4))
    # Rolling expanding-IS -> purged forward-OOS splits:
    base_end = max(55, int(total * 0.45))
    rem = total - base_end
    oos_len = rem // splits
    while (oos_len - embargo) < min_fold_bars and splits > 1:
        splits -= 1
        oos_len = rem // splits

    if (oos_len - embargo) < min_fold_bars:
        splits = 1
        base_end = max(55, int(total * 0.58))
        oos_len = total - base_end

    folds: List[Dict[str, Any]] = []
    for k in range(splits):
        is_end = base_end + k * oos_len
        oos_start = min(total, is_end + embargo)
        oos_end = total if k == splits - 1 else min(total, is_end + oos_len)
        is_bars = bars[:is_end]
        oos_bars = bars[oos_start:oos_end]
        if len(is_bars) < 50 or len(oos_bars) < min_fold_bars:
            continue

        # Causal indicator warmup strictly preceding `oos_start` (no trades executed in warmup!)
        oos_warmup = bars[max(0, oos_start - 150) : oos_start]

        is_res = BacktestEngine.run_backtest(
            symbol=symbol,
            bars=is_bars,
            interval=interval,
            strategy_id=strategy_id,
            strategy_params=strategy_params,
            initial_capital=initial_capital,
            commission_per_trade=commission_per_trade,
            slippage_pct=slippage_pct,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct,
            cooldown_bars=cooldown_bars,
            trailing_stop_pct=trailing_stop_pct,
            partial_tp_pct=partial_tp_pct,
            closed_bars_only=closed_bars_only,
        )
        oos_res = BacktestEngine.run_backtest(
            symbol=symbol,
            bars=oos_bars,
            warmup_bars=oos_warmup,
            interval=interval,
            strategy_id=strategy_id,
            strategy_params=strategy_params,
            initial_capital=initial_capital,
            commission_per_trade=commission_per_trade,
            slippage_pct=slippage_pct,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct,
            cooldown_bars=cooldown_bars,
            trailing_stop_pct=trailing_stop_pct,
            partial_tp_pct=partial_tp_pct,
            closed_bars_only=closed_bars_only,
        )
        if not is_res["success"] or not oos_res["success"]:
            continue

        is_m = is_res["metrics"]
        oos_m = oos_res["metrics"]
        folds.append(
            {
                "fold": len(folds) + 1,
                "is_range": f"{is_bars[0]['date']} ~ {is_bars[-1]['date']}",
                "oos_range": f"{oos_bars[0]['date']} ~ {oos_bars[-1]['date']}",
                "embargo_bars": embargo,
                "warmup_bars": len(oos_warmup),
                "is_bars": len(is_bars),
                "oos_bars": len(oos_bars),
                "is_return_pct": is_m["total_return_pct"],
                "oos_return_pct": oos_m["total_return_pct"],
                "is_sharpe": is_m["sharpe_ratio"],
                "oos_sharpe": oos_m["sharpe_ratio"],
                "oos_max_dd_pct": oos_m["max_drawdown_pct"],
                "oos_win_rate_pct": oos_m["win_rate_pct"],
                "oos_profit_factor": oos_m["profit_factor"],
                "oos_trades": oos_m["trade_count"],
                "oos_var_95_1d_pct": oos_m.get("var_95_1d_pct"),
            }
        )

    if not folds:
        return {
            "success": False,
            "symbol": symbol,
            "strategy_id": strategy_id,
            "verdict": "INSUFFICIENT_HISTORY",
            "verdict_label": "无法切分出有效样本外窗口（每段至少需 50 根 K 线）",
            "folds": [],
            "summary": None,
        }

    avg_is_ret = float(np.mean([f["is_return_pct"] for f in folds]))
    avg_oos_ret = float(np.mean([f["oos_return_pct"] for f in folds]))
    oos_sharpes = [float(f["oos_sharpe"]) for f in folds if f["oos_sharpe"] is not None]
    avg_oos_sharpe = round(float(np.mean(oos_sharpes)), 2) if oos_sharpes else None
    worst_oos_dd = round(float(max(f["oos_max_dd_pct"] for f in folds)), 2)
    total_oos_trades = sum(int(f["oos_trades"]) for f in folds)
    positive_oos_folds = sum(1 for f in folds if f["oos_return_pct"] > 0)

    retention = round(avg_oos_ret / avg_is_ret, 2) if avg_is_ret > 0.5 else None

    if total_oos_trades < 2:
        verdict = "INSUFFICIENT_TRADES"
        verdict_label = "样本外成交过少（<2笔），暂无法证明统计显著性"
    elif avg_oos_ret > 0 and (avg_oos_sharpe is None or avg_oos_sharpe >= 0.35) and worst_oos_dd <= 25.0:
        verdict = "EXPECTANCY_PASS"
        verdict_label = "样本外正期望通过（可部署影子盘继续前向验证）"
    elif avg_is_ret > 2.0 and (avg_oos_ret <= 0 or (retention is not None and retention < 0.25)):
        verdict = "OVERFIT_WARN"
        verdict_label = "疑似过拟合警示（样本内盈利但样本外明显衰减）"
    else:
        verdict = "NEGATIVE_EXPECTANCY"
        verdict_label = "样本外负期望或回撤偏大，不建议上线实盘"

    return {
        "success": True,
        "symbol": symbol,
        "strategy_id": strategy_id,
        "verdict": verdict,
        "verdict_label": verdict_label,
        "folds": folds,
        "summary": {
            "folds_count": len(folds),
            "positive_oos_folds": positive_oos_folds,
            "embargo_bars": embargo,
            "avg_is_return_pct": round(avg_is_ret, 2),
            "avg_oos_return_pct": round(avg_oos_ret, 2),
            "avg_oos_sharpe": avg_oos_sharpe,
            "worst_oos_drawdown_pct": worst_oos_dd,
            "total_oos_trades": total_oos_trades,
            "oos_retention_ratio": retention,
        },
    }


def compute_cpcv_pbo_from_returns(
    returns_matrix: Any,
    *,
    periods_per_year: int = 252,
    risk_free_rate: float = 0.03,
    n_folds: int = 6,
    n_test_folds: int = 2,
    purged_size: int = 3,
    embargo_size: int = 3,
) -> Dict[str, Any]:
    """Compute CSCV probability of backtest overfitting from a ``T x M`` return matrix.

    Each column is one candidate configuration and each row is one aligned bar.
    The helper is strategy-agnostic so portfolio evolution and single-asset
    validation share the same statistical definition.
    """
    from skfolio.model_selection import CombinatorialPurgedCV

    matrix = np.asarray(returns_matrix, dtype=float)
    if matrix.ndim != 2:
        return {
            "success": False,
            "pbo": None,
            "reason": "收益矩阵必须为 T×M 二维数组。",
        }
    if matrix.shape[0] < 90:
        return {
            "success": False,
            "pbo": None,
            "reason": f"样本长度不足（{matrix.shape[0]} < 90），无法执行 CPCV/PBO。",
        }
    if matrix.shape[1] < 2:
        return {
            "success": False,
            "pbo": None,
            "reason": "候选配置少于 2 个，无法估计选择偏差。",
        }
    if not np.isfinite(matrix).all():
        return {
            "success": False,
            "pbo": None,
            "reason": "收益矩阵包含空值或非有限值。",
        }

    t_obs, m_cfg = matrix.shape
    ppy = max(12, int(periods_per_year or 252))
    per_bar_rf = (1.0 + float(risk_free_rate)) ** (1.0 / ppy) - 1.0
    eff_folds = min(max(4, int(n_folds)), 8)
    eff_test = min(max(2, int(n_test_folds)), eff_folds - 2)
    cv = CombinatorialPurgedCV(
        n_folds=eff_folds,
        n_test_folds=eff_test,
        purged_size=max(1, min(int(purged_size), t_obs // 30)),
        embargo_size=max(1, min(int(embargo_size), t_obs // 30)),
    )

    def _column_sharpes(subset: np.ndarray) -> np.ndarray:
        excess = subset - per_bar_rf
        mean = np.mean(excess, axis=0)
        std = np.std(excess, axis=0, ddof=1)
        return np.divide(
            mean,
            std,
            out=np.zeros_like(mean),
            where=std > 1e-12,
        ) * math.sqrt(ppy)

    logits: List[float] = []
    target_oos_sharpes: List[float] = []
    is_best_oos_sharpes: List[float] = []
    for train_idx, test_ids in cv.split(matrix):
        test_idx = (
            np.concatenate(test_ids)
            if isinstance(test_ids, list)
            else np.asarray(test_ids)
        )
        if len(train_idx) < 20 or len(test_idx) < 15:
            continue
        train_sharpes = _column_sharpes(matrix[train_idx])
        test_sharpes = _column_sharpes(matrix[test_idx])
        target_oos_sharpes.append(float(test_sharpes[0]))
        best_cfg = int(np.argmax(train_sharpes))
        best_oos = float(test_sharpes[best_cfg])
        is_best_oos_sharpes.append(best_oos)
        less_or_equal = float(np.sum(test_sharpes <= best_oos))
        omega = max(
            1.0 / (m_cfg + 1.0),
            min(m_cfg / (m_cfg + 1.0), less_or_equal / (m_cfg + 1.0)),
        )
        logits.append(math.log(omega / (1.0 - omega)))

    if not target_oos_sharpes:
        return {
            "success": False,
            "pbo": None,
            "reason": "CPCV 净化切分后测试折样本不足。",
        }

    pbo = (
        round(float(np.mean([1.0 if value <= 0.0 else 0.0 for value in logits])), 4)
        if logits
        else 0.5
    )
    return {
        "success": True,
        "engine": "skfolio.CombinatorialPurgedCV",
        "n_folds": eff_folds,
        "n_test_folds": eff_test,
        "n_combinations": len(target_oos_sharpes),
        "n_configs_tested": m_cfg,
        "n_observations": t_obs,
        "pbo": pbo,
        "pbo_pct": round(pbo * 100.0, 2),
        "logit_median": round(float(np.median(logits)), 3) if logits else 0.0,
        "cpcv_mean_oos_sharpe": round(float(np.mean(target_oos_sharpes)), 3),
        "cpcv_positive_oos_pct": round(
            100.0
            * float(np.mean([1.0 if value > 0.0 else 0.0 for value in target_oos_sharpes])),
            1,
        ),
        "is_best_mean_oos_sharpe": (
            round(float(np.mean(is_best_oos_sharpes)), 3)
            if is_best_oos_sharpes
            else round(float(np.mean(target_oos_sharpes)), 3)
        ),
    }


def run_cpcv_pbo_validation(
    *,
    symbol: str,
    bars: Sequence[Dict[str, Any]],
    strategy_id: str = "ma_trend_cross",
    base_params: Optional[Dict[str, Any]] = None,
    interval: str = "1d",
    initial_capital: float = 100000.0,
    commission_per_trade: float = 1.0,
    slippage_pct: float = 0.0005,
    stop_loss_pct: Optional[float] = 0.06,
    take_profit_pct: Optional[float] = 0.15,
    n_folds: int = 6,
    n_test_folds: int = 2,
    purged_size: int = 3,
    embargo_size: int = 3,
) -> Dict[str, Any]:
    """Combinatorial Purged Cross-Validation (`skfolio.CombinatorialPurgedCV`) & CSCV PBO (Bailey et al. 2016).

    Evaluates a parameter family (`M` candidate configurations around `base_params`) once on `bars`
    to construct a `(T, M)` net bar-return matrix, then slices `C(n_folds, n_test_folds)` purged
    combinatorial train/test partitions to measure:
      - `pbo` (0..1): Probability of Backtest Overfitting (fraction of combinations where the IS-best
        parameter configuration ranks below median out-of-sample).
      - `cpcv_mean_oos_sharpe`: Mean OOS Sharpe of the target strategy configuration across all combinations.
      - `cpcv_positive_oos_pct`: Percentage of combinatorial test paths with positive OOS Sharpe.
    """
    from skfolio.model_selection import CombinatorialPurgedCV

    bar_list = list(bars or [])
    if len(bar_list) < 90:
        return {
            "success": False,
            "pbo": None,
            "cpcv_mean_oos_sharpe": None,
            "reason": f"样本长度不足（{len(bar_list)} < 90），无法执行净化组合交叉验证（CPCV/PBO）。",
        }

    preset = DEFAULT_STRATEGY_GRIDS.get(strategy_id, DEFAULT_STRATEGY_GRIDS["ma_trend_cross"])
    xp = preset["x_param"]
    yp = preset["y_param"]
    xv = list(preset["x_values"])
    yv = list(preset["y_values"])
    fixed_overrides = dict(preset.get("fixed_overrides") or {})

    # Subsample up to 3x4 = 12 representative grid configurations + exact `base_params` first
    x_sub = xv if len(xv) <= 3 else [xv[0], xv[len(xv) // 2], xv[-1]]
    y_sub = yv if len(yv) <= 4 else [yv[0], yv[len(yv) // 3], yv[(2 * len(yv)) // 3], yv[-1]]

    candidate_specs: List[Tuple[Dict[str, Any], Dict[str, Any]]] = []
    target_exec = {"stop_loss_pct": stop_loss_pct, "take_profit_pct": take_profit_pct}
    target_params = {**(base_params or {}), **fixed_overrides}
    candidate_specs.append((target_params, target_exec))

    for y_val in y_sub:
        for x_val in x_sub:
            sp = {**(base_params or {}), **fixed_overrides}
            ek = {"stop_loss_pct": stop_loss_pct, "take_profit_pct": take_profit_pct}
            for pname, pval in ((xp, x_val), (yp, y_val)):
                casted = int(round(pval)) if isinstance(pval, int) or float(pval).is_integer() else round(float(pval), 4)
                if pname in EXECUTION_RISK_PARAMS:
                    ek[pname] = casted
                else:
                    sp[pname] = casted
            if not _is_valid_param_pair(strategy_id, sp, ek):
                continue
            if (sp, ek) not in candidate_specs:
                candidate_specs.append((sp, ek))
            if len(candidate_specs) >= 12:
                break
        if len(candidate_specs) >= 12:
            break

    ret_cols: List[np.ndarray] = []
    batch_results = run_parameter_grid_accelerated(
        symbol=symbol,
        bars=bar_list,
        strategy_id=strategy_id,
        param_candidates=candidate_specs,
        interval=interval,
        initial_capital=initial_capital,
        commission_per_trade=commission_per_trade,
        slippage_pct=slippage_pct,
    )
    for res in batch_results:
        if not res.get("success") or not res.get("equity_curve"):
            continue
        eq = np.asarray([float(pt["equity"]) for pt in res["equity_curve"]], dtype=np.float64)
        if len(eq) < 60:
            continue
        r_vec = np.diff(eq) / np.maximum(eq[:-1], 1e-9)
        ret_cols.append(r_vec)

    if not ret_cols:
        return {
            "success": False,
            "pbo": None,
            "cpcv_mean_oos_sharpe": None,
            "reason": "候选参数族均未生成有效回测序列。",
        }

    min_t = min(len(v) for v in ret_cols)
    ret_mat = np.column_stack([v[-min_t:] for v in ret_cols])  # shape (T, M)
    mkt = normalize_market_code(symbol)
    return compute_cpcv_pbo_from_returns(
        ret_mat,
        periods_per_year=periods_per_year_for(mkt, interval),
        risk_free_rate=risk_free_rate_for(mkt),
        n_folds=n_folds,
        n_test_folds=n_test_folds,
        purged_size=purged_size,
        embargo_size=embargo_size,
    )


def ledoit_wolf_shrinkage_covariance(returns_matrix: np.ndarray) -> Tuple[np.ndarray, float]:
    """Ledoit-Wolf (2004) analytical shrinkage covariance via scikit-learn / skfolio."""
    from sklearn.covariance import LedoitWolf as SklearnLedoitWolf

    lw = SklearnLedoitWolf(assume_centered=False).fit(returns_matrix)
    return lw.covariance_, round(float(lw.shrinkage_), 4)


def compute_ledoit_wolf_allocations(
    symbol_bars: Dict[str, List[Dict[str, Any]]],
) -> Optional[Dict[str, Any]]:
    """Compute Risk Parity, Hierarchical Risk Parity (HRP), Min-Variance & Min-CVaR weights via `skfolio`."""
    import pandas as pd
    from skfolio import RiskMeasure
    from skfolio.moments import LedoitWolf
    from skfolio.optimization import (
        HierarchicalRiskParity,
        MeanRisk,
        ObjectiveFunction,
        RiskBudgeting,
    )
    from skfolio.prior import EmpiricalPrior

    symbols = [s for s, b in symbol_bars.items() if len(b) >= 35]
    if len(symbols) < 2:
        return None

    date_maps: Dict[str, Dict[str, float]] = {}
    for sym in symbols:
        dmap: Dict[str, float] = {}
        for row in symbol_bars[sym]:
            d = str(row.get("date") or "")[:10]
            c = row.get("close")
            if d and c and float(c) > 0:
                dmap[d] = float(c)
        date_maps[sym] = dmap

    shared_dates = sorted(set.intersection(*(set(m.keys()) for m in date_maps.values())))
    if len(shared_dates) < 30:
        return None

    prices = np.array([[date_maps[s][d] for s in symbols] for d in shared_dates], dtype=float)
    rets = np.diff(prices, axis=0) / np.maximum(prices[:-1], 1e-9)
    n_obs, p = rets.shape
    if n_obs < 25:
        return None

    mkts = {normalize_market_code(s) for s in symbols}
    if len(mkts) == 1:
        ann_factor = float(periods_per_year_for(next(iter(mkts)), "1d"))
    else:
        ann_factor = 365.0 if mkts == {"CRYPTO"} else 252.0

    rets_df = pd.DataFrame(rets, index=shared_dates[1:], columns=symbols)
    sigma_daily, shrinkage = ledoit_wolf_shrinkage_covariance(rets)
    sigma_ann = sigma_daily * ann_factor + np.eye(p) * 1e-8

    prior = EmpiricalPrior(covariance_estimator=LedoitWolf())
    equal_w = np.ones(p) / float(p)

    def _fit_weights(estimator: Any) -> np.ndarray:
        try:
            w = np.asarray(estimator.fit(rets_df).weights_, dtype=float)
            w = np.clip(w, 0.0, 1.0)
            s = float(np.sum(w))
            return (w / s) if s > 1e-9 else equal_w
        except Exception:
            return equal_w

    w_rp = _fit_weights(RiskBudgeting(prior_estimator=prior))
    w_mv = _fit_weights(
        MeanRisk(
            objective_function=ObjectiveFunction.MINIMIZE_RISK,
            risk_measure=RiskMeasure.VARIANCE,
            prior_estimator=prior,
        )
    )
    w_hrp = _fit_weights(HierarchicalRiskParity())
    w_cvar = _fit_weights(
        MeanRisk(
            objective_function=ObjectiveFunction.MINIMIZE_RISK,
            risk_measure=RiskMeasure.CVAR,
            prior_estimator=prior,
        )
    )

    def _stats(w: np.ndarray) -> Dict[str, Any]:
        mrc = sigma_ann @ w
        p_var = max(float(w @ mrc), 1e-12)
        p_vol = float(np.sqrt(p_var)) * 100.0
        risk_shares = (w * mrc) / p_var
        port_daily = rets @ w
        q05 = float(np.percentile(port_daily, 5))
        tail = port_daily[port_daily <= q05]
        cvar_95 = round(max(0.0, -float(np.mean(tail)) * 100.0), 2) if len(tail) > 0 else None
        return {
            "weights": {symbols[i]: round(float(w[i]) * 100.0, 2) for i in range(p)},
            "risk_shares": {symbols[i]: round(float(risk_shares[i]) * 100.0, 2) for i in range(p)},
            "annualized_volatility_pct": round(p_vol, 2),
            "cvar_95_1d_pct": cvar_95,
        }

    corr = np.corrcoef(rets.T)
    corr_matrix = {
        symbols[i]: {symbols[j]: round(float(corr[i, j]), 3) for j in range(p)}
        for i in range(p)
    }

    return {
        "symbols": symbols,
        "aligned_observations": n_obs,
        "annualization_days": int(ann_factor),
        "date_range": f"{shared_dates[0]} ~ {shared_dates[-1]}",
        "engine": "skfolio",
        "ledoit_wolf_shrinkage": shrinkage,
        "risk_parity": _stats(w_rp),
        "hrp": _stats(w_hrp),
        "min_variance": _stats(w_mv),
        "min_cvar": _stats(w_cvar),
        "correlation_matrix": corr_matrix,
        "note": "由开源组合优化库 skfolio 驱动（Ledoit-Wolf 收缩协方差）：支持风险平价（Risk Parity）、层次聚类风险平价（HRP）、最小方差与最小 95% CVaR 尾部风险配仓。",
    }


def run_batch_strategy_scan(
    *,
    symbol_bars: Dict[str, List[Dict[str, Any]]],
    strategy_id: str = "chanlun_structure",
    strategy_params: Optional[Dict[str, Any]] = None,
    initial_capital: float = 100000.0,
    commission_per_trade: float = 1.0,
    slippage_pct: float = 0.0005,
    stop_loss_pct: Optional[float] = 0.06,
    take_profit_pct: Optional[float] = 0.15,
    cooldown_bars: int = 0,
    trailing_stop_pct: Optional[float] = None,
    partial_tp_pct: Optional[float] = None,
    closed_bars_only: bool = True,
    interval: str = "1d",
) -> Dict[str, Any]:
    """Run one strategy across multiple symbols, rank results, and compute Risk-Parity allocation."""
    rows: List[Dict[str, Any]] = []
    valid_bars_map: Dict[str, List[Dict[str, Any]]] = {}

    for sym, bars in symbol_bars.items():
        if not bars or len(bars) < 50:
            rows.append(
                {
                    "symbol": sym,
                    "success": False,
                    "error": f"有效 K 线不足（{len(bars) if bars else 0} < 50）",
                }
            )
            continue
        res = BacktestEngine.run_backtest(
            symbol=sym,
            bars=bars,
            interval=interval,
            strategy_id=strategy_id,
            strategy_params=strategy_params,
            initial_capital=initial_capital,
            commission_per_trade=commission_per_trade,
            slippage_pct=slippage_pct,
            stop_loss_pct=stop_loss_pct,
            take_profit_pct=take_profit_pct,
            cooldown_bars=cooldown_bars,
            trailing_stop_pct=trailing_stop_pct,
            partial_tp_pct=partial_tp_pct,
            closed_bars_only=closed_bars_only,
        )
        if not res["success"]:
            rows.append(
                {
                    "symbol": sym,
                    "success": False,
                    "error": (res.get("gate_error") or {}).get("reason", "校验未通过"),
                }
            )
            continue

        valid_bars_map[sym] = bars
        m = res["metrics"]
        rows.append(
            {
                "symbol": sym,
                "success": True,
                "bars": res["period"]["bars"],
                "total_return_pct": m["total_return_pct"],
                "annualized_return_pct": m["annualized_return_pct"],
                "max_drawdown_pct": m["max_drawdown_pct"],
                "sharpe_ratio": m["sharpe_ratio"],
                "sortino_ratio": m["sortino_ratio"],
                "var_95_1d_pct": m.get("var_95_1d_pct"),
                "cvar_95_1d_pct": m.get("cvar_95_1d_pct"),
                "win_rate_pct": m["win_rate_pct"],
                "profit_factor": m["profit_factor"],
                "expectancy_r": m.get("expectancy_r"),
                "trade_count": m["trade_count"],
            }
        )

    # Sort successful rows by Sharpe (desc), then total_return_pct (desc)
    rows.sort(
        key=lambda r: (
            1 if r.get("success") else 0,
            r.get("sharpe_ratio") if r.get("sharpe_ratio") is not None else -999.0,
            r.get("total_return_pct") if r.get("total_return_pct") is not None else -999.0,
        ),
        reverse=True,
    )

    allocation = compute_ledoit_wolf_allocations(valid_bars_map)
    return {
        "strategy_id": strategy_id,
        "count": len(rows),
        "succeeded_count": len(valid_bars_map),
        "leaderboard": rows,
        "portfolio_allocation": allocation,
    }

