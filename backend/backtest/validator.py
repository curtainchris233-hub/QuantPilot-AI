"""Walk-Forward Out-of-Sample Validator, Multi-Symbol Batch Scanner & Ledoit-Wolf Risk-Parity Optimizer.

Absorbs institutional quantitative validation principles:
  * Rolling Walk-Forward In-Sample (IS) -> Out-of-Sample (OOS) validation to catch overfit strategies.
  * Ledoit-Wolf (2004) analytical shrinkage covariance matrix for stable Risk Parity & Minimum-Variance
    portfolio weight allocation (avoiding noisy historical mean-return Max-Sharpe concentration).
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from backtest.engine import BacktestEngine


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
) -> Dict[str, Any]:
    """Run rolling Walk-Forward In-Sample / Out-of-Sample validation on historical bars."""
    total = len(bars)
    min_fold_bars = 55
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

    splits = max(2, min(int(n_splits), 4))
    # Rolling expanding-IS -> forward-OOS splits:
    # Reserve first 45% as minimum initial IS base, divide remaining 55% into `splits` OOS slices.
    base_end = max(min_fold_bars, int(total * 0.45))
    rem = total - base_end
    oos_len = rem // splits
    while oos_len < min_fold_bars and splits > 1:
        splits -= 1
        oos_len = rem // splits

    if oos_len < min_fold_bars:
        # Single 60% IS / 40% OOS split fallback
        splits = 1
        base_end = max(min_fold_bars, int(total * 0.60))
        oos_len = total - base_end

    folds: List[Dict[str, Any]] = []
    for k in range(splits):
        is_end = base_end + k * oos_len
        oos_start = is_end
        oos_end = total if k == splits - 1 else min(total, oos_start + oos_len)
        is_bars = bars[:is_end]
        oos_bars = bars[oos_start:oos_end]
        if len(is_bars) < 50 or len(oos_bars) < 50:
            continue

        is_res = BacktestEngine.run_backtest(
            symbol=symbol,
            bars=is_bars,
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
        )
        oos_res = BacktestEngine.run_backtest(
            symbol=symbol,
            bars=oos_bars,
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
            "avg_is_return_pct": round(avg_is_ret, 2),
            "avg_oos_return_pct": round(avg_oos_ret, 2),
            "avg_oos_sharpe": avg_oos_sharpe,
            "worst_oos_drawdown_pct": worst_oos_dd,
            "total_oos_trades": total_oos_trades,
            "oos_retention_ratio": retention,
        },
    }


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

    rets_df = pd.DataFrame(rets, index=shared_dates[1:], columns=symbols)
    sigma_daily, shrinkage = ledoit_wolf_shrinkage_covariance(rets)
    sigma_ann = sigma_daily * 252.0 + np.eye(p) * 1e-8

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
