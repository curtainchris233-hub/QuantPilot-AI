"""Cross-Symbol Portfolio Risk Radar, Scenario Shock & Hedge Diagnostics (`v3.8` PR-A).

Provides deterministic, zero-lookahead portfolio-level risk analytics:
1. Smart Basket Resolution:
   - Uses live/paper aggregated holdings (`mode = "HOLDINGS"`) when `>= 2` active symbols exist.
   - Automatically falls back to the user's watchlist preview basket (`mode = "WATCHLIST_PREVIEW"`)
     when `< 2` positions are held, eliminating dead-end empty screens while disclosing provenance.
   - Supports custom what-if baskets (`mode = "CUSTOM_BASKET"`).
2. Ledoit-Wolf (2004) Shrunk Correlation Matrix & Crowding Detection:
   - Aligns closed daily returns across US / HK / CN / Crypto symbols.
   - Guarantees symmetric positive-semidefinite correlation matrix (`R_ii = 1.0`) and flags
     crowded pairs (`rho >= 0.72`), Effective Number of Bets (`N_eff`), and Diversification Benefit.
3. Multi-Currency Scenario Stress Suite (`CNY` default, `CNY / USD / HKD` 0ms views):
   - Zero-residual decomposition: `total_shock_pnl == round(asset_shock_pnl + fx_shock_pnl, 2)`
     across all display currencies.
4. Deterministic `skfolio` (`HRP` & `Min-CVaR`) Rebalance Deltas & Low-Correlation Hedge Candidates.
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from services.fx_rates import (
    SUPPORTED_DISPLAY_CURRENCIES,
    cross_rate,
    get_units_per_usd_snapshot,
    infer_native_currency,
    normalize_currency_code,
)
from services.risk_contract import (
    STATUS_AVAILABLE,
    STATUS_NOT_APPLICABLE,
    TAIL_RISK_MIN_RETURNS,
    build_risk_contract,
    metric_contract,
    sample_status,
    tail_risk_metric_contracts,
)

logger = logging.getLogger(__name__)

DEFAULT_PREVIEW_SYMBOLS = ("NVDA", "AAPL", "MSFT", "0700.HK", "600519.SH", "BTC-USDT")
HEDGE_CANDIDATES = (
    {"symbol": "BIL", "name": "1-3月短债停泊 ETF", "role_zh": "零久期现金停泊", "mirror_of": None},
    {"symbol": "GLD", "name": "SPDR 黄金现货 ETF", "role_zh": "跨资产避险与抗通胀对冲", "mirror_of": None},
    {"symbol": "TLT", "name": "20年期以上美债 ETF", "role_zh": "衰退降息久期对冲（加息期负相关失效需警惕）", "mirror_of": None},
    {"symbol": "SH", "name": "ProShares 1x 做空标普 ETF", "role_zh": "大盘尾部下行保护", "mirror_of": "SPY"},
)


def _classify_market_bucket(canonical_symbol: str) -> str:
    s = canonical_symbol.upper()
    if s.endswith(("-USDT", "-USD", "-USDC")):
        return "CRYPTO"
    if s.endswith(".HK"):
        return "HK"
    if s.endswith((".SH", ".SS", ".SZ", ".BJ")):
        return "CN"
    return "US"


def _extract_close_map(bars: Sequence[Dict[str, Any]]) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for row in bars or []:
        d = str(row.get("date") or row.get("time") or "")[:10]
        c = row.get("close")
        if len(d) == 10 and c is not None:
            try:
                fc = float(c)
                if math.isfinite(fc) and fc > 0:
                    out[d] = fc
            except (TypeError, ValueError):
                continue
    return out


def _nearest_correlation_psd(corr: np.ndarray) -> np.ndarray:
    """Project a symmetric matrix onto a valid PSD correlation matrix with unit diagonal."""
    sym = 0.5 * (corr + corr.T)
    sym = np.nan_to_num(sym, nan=0.0, posinf=0.0, neginf=0.0)
    eigvals, eigvecs = np.linalg.eigh(sym)
    eigvals_clipped = np.maximum(eigvals, 1e-6)
    psd = eigvecs @ np.diag(eigvals_clipped) @ eigvecs.T
    d = np.sqrt(np.maximum(np.diag(psd), 1e-12))
    normed = psd / np.outer(d, d)
    normed = np.clip(0.5 * (normed + normed.T), -1.0, 1.0)
    np.fill_diagonal(normed, 1.0)
    return normed


def _build_aligned_returns(
    symbols: List[str],
    bars_by_symbol: Dict[str, List[Dict[str, Any]]],
    max_lookback_days: int = 90,
) -> Tuple[Optional[pd.DataFrame], str]:
    """Build aligned daily simple returns DataFrame across multi-market symbols."""
    close_maps = {s: _extract_close_map(bars_by_symbol.get(s, [])) for s in symbols}
    valid_syms = [s for s in symbols if len(close_maps[s]) >= 22]
    if len(valid_syms) < 2:
        return None, "INSUFFICIENT_BARS"

    shared_dates = sorted(set.intersection(*(set(close_maps[s].keys()) for s in valid_syms)))
    if len(shared_dates) >= 22:
        tail_dates = shared_dates[-(max_lookback_days + 1) :]
        prices = np.array([[close_maps[s][d] for s in valid_syms] for d in tail_dates], dtype=float)
        rets = np.diff(prices, axis=0) / np.maximum(prices[:-1], 1e-9)
        df = pd.DataFrame(rets, index=tail_dates[1:], columns=valid_syms)
        return df, "STRICT_INTERSECTION"

    # Multi-holiday union fallback: forward-fill closed prices across union weekday calendar, drop rows where <2 moved
    all_dates = sorted(set.union(*(set(close_maps[s].keys()) for s in valid_syms)))
    if len(all_dates) < 25:
        return None, "INSUFFICIENT_BARS"
    price_df = pd.DataFrame({s: pd.Series(close_maps[s]) for s in valid_syms}, index=all_dates)
    price_df = price_df.ffill().dropna(how="any")
    if len(price_df) < 22:
        return None, "INSUFFICIENT_BARS"
    price_df = price_df.iloc[-(max_lookback_days + 1) :]
    ret_df = price_df.pct_change().iloc[1:].replace([np.inf, -np.inf], np.nan).dropna(how="any")
    if len(ret_df) < 20:
        return None, "INSUFFICIENT_BARS"
    return ret_df, "CALENDAR_FFILL_ALIGNED"


def _compute_lw_corr_and_cov(rets_df: pd.DataFrame) -> Tuple[np.ndarray, np.ndarray, float]:
    """Compute Ledoit-Wolf shrunk daily covariance and PSD correlation matrix."""
    from sklearn.covariance import LedoitWolf as SklearnLedoitWolf

    arr = rets_df.to_numpy(dtype=float)
    lw = SklearnLedoitWolf(assume_centered=False).fit(arr)
    cov_daily = np.asarray(lw.covariance_, dtype=float)
    shrinkage = round(float(lw.shrinkage_), 4)
    std = np.sqrt(np.maximum(np.diag(cov_daily), 1e-12))
    raw_corr = cov_daily / np.outer(std, std)
    corr = _nearest_correlation_psd(raw_corr)
    return cov_daily, corr, shrinkage


def _compute_empirical_betas(
    symbols: List[str],
    bars_by_symbol: Dict[str, List[Dict[str, Any]]],
    spy_bars: Sequence[Dict[str, Any]],
) -> Tuple[Dict[str, float], str]:
    """Estimate empirical beta vs SPY on overlapping daily closes."""
    spy_map = _extract_close_map(spy_bars)
    fallback_priors = {"US": 1.10, "HK": 0.85, "CN": 0.55, "CRYPTO": 1.45}
    if len(spy_map) < 22:
        return (
            {s: fallback_priors[_classify_market_bucket(s)] for s in symbols},
            "ASSET_CLASS_PRIOR",
        )

    betas: Dict[str, float] = {}
    measured = 0
    for s in symbols:
        if s == "BIL":
            betas[s] = 0.01
            continue
        s_map = _extract_close_map(bars_by_symbol.get(s, []))
        common = sorted(set(s_map.keys()) & set(spy_map.keys()))[-91:]
        if len(common) >= 22:
            s_px = np.array([s_map[d] for d in common], dtype=float)
            b_px = np.array([spy_map[d] for d in common], dtype=float)
            s_ret = np.diff(s_px) / np.maximum(s_px[:-1], 1e-9)
            b_ret = np.diff(b_px) / np.maximum(b_px[:-1], 1e-9)
            b_var = float(np.var(b_ret))
            if b_var > 1e-10:
                cov = float(np.cov(s_ret, b_ret, ddof=0)[0, 1])
                betas[s] = round(float(np.clip(cov / b_var, -2.5, 3.5)), 2)
                measured += 1
                continue
        betas[s] = fallback_priors[_classify_market_bucket(s)]

    return betas, ("MEASURED_SPY_60D" if measured == len(symbols) else "PARTIAL_MEASURED")


def _solve_erc_weights(cov_ann: np.ndarray) -> np.ndarray:
    """Deterministic Spinu (2013) cyclical coordinate descent solver for Equal Risk Contribution (ERC)."""
    p = int(cov_ann.shape[0])
    if p <= 0:
        return np.array([], dtype=float)
    if p == 1:
        return np.array([1.0], dtype=float)
    sigma = 0.5 * (cov_ann + cov_ann.T) + np.eye(p, dtype=float) * 1e-8
    diag = np.maximum(np.diag(sigma), 1e-10)
    y = 1.0 / np.sqrt(diag)
    y = y / max(float(np.sum(y)), 1e-12)
    budget = 1.0 / float(p)
    for _ in range(250):
        y_prev = y.copy()
        for i in range(p):
            a = float(sigma[i, i])
            b = float(np.dot(sigma[i], y) - a * y[i])
            disc = max(0.0, b * b + 4.0 * a * budget)
            y[i] = max(1e-12, (-b + math.sqrt(disc)) / (2.0 * a))
        if float(np.max(np.abs(y - y_prev))) < 1e-10:
            break
    s = float(np.sum(y))
    return (y / s) if s > 1e-12 else (np.ones(p, dtype=float) / float(p))


def _project_bounded_simplex(target: np.ndarray, low: float, high: float) -> Optional[np.ndarray]:
    """Exact Euclidean projection onto {w : low <= w_i <= high, sum(w) = 1}."""
    p = len(target)
    if p == 0 or low > high + 1e-12 or p * low > 1.0 + 1e-9 or p * high < 1.0 - 1e-9:
        return None
    lo_tau = float(np.min(target - high)) - 1.0
    hi_tau = float(np.max(target - low)) + 1.0
    for _ in range(100):
        mid = 0.5 * (lo_tau + hi_tau)
        w = np.clip(target - mid, low, high)
        s = float(np.sum(w))
        if abs(s - 1.0) <= 1e-11:
            return w
        if s > 1.0:
            lo_tau = mid
        else:
            hi_tau = mid
    w = np.clip(target - 0.5 * (lo_tau + hi_tau), low, high)
    return w


def _min_turnover_box_simplex_anchor(w_curr: np.ndarray, low: float, high: float) -> Optional[np.ndarray]:
    """Find a point in {low <= w_i <= high, sum(w) = 1} attaining exact minimum L1 turnover from w_curr."""
    p = len(w_curr)
    if p == 0 or low > high + 1e-12 or p * low > 1.0 + 1e-9 or p * high < 1.0 - 1e-9:
        return None
    w = np.clip(w_curr.astype(float).copy(), low, high)
    for _ in range(30):
        rem = 1.0 - float(np.sum(w))
        if abs(rem) <= 1e-11:
            break
        if rem > 0:
            headroom = np.maximum(0.0, high - w)
            cap = float(np.sum(headroom))
            if cap <= 1e-12:
                return None
            step = min(rem, cap)
            w = np.minimum(high, w + headroom * (step / cap))
        else:
            headroom = np.maximum(0.0, w - low)
            cap = float(np.sum(headroom))
            if cap <= 1e-12:
                return None
            step = min(-rem, cap)
            w = np.maximum(low, w - headroom * (step / cap))
    return w


def _solve_constrained_risk_budget(
    w_target: np.ndarray,
    w_curr: np.ndarray,
    *,
    min_weight: float,
    max_weight: float,
    max_turnover: float,
) -> Tuple[bool, Optional[np.ndarray], Optional[str]]:
    """Solve bounded-weight + turnover-capped risk budget allocation; NEVER silently drop constraints."""
    p = len(w_target)
    if min_weight < -1e-9 or max_weight > 1.0 + 1e-9 or min_weight > max_weight + 1e-9:
        return (
            False,
            None,
            f"权重边界约束配置非法（min={min_weight*100:.1f}%, max={max_weight*100:.1f}%）。",
        )
    if max_turnover < -1e-9:
        return (
            False,
            None,
            f"换手率上限约束非法（max_turnover={max_turnover*100:.1f}%）。",
        )
    if p * min_weight > 1.0 + 1e-9:
        return (
            False,
            None,
            f"权重下限不可行：{p} 只标的 × 最小权重 {min_weight*100:.1f}% = {p*min_weight*100:.1f}% > 100%（未静默放宽约束）。",
        )
    if p * max_weight < 1.0 - 1e-9:
        return (
            False,
            None,
            f"权重上限不可行：{p} 只标的 × 最大权重 {max_weight*100:.1f}% = {p*max_weight*100:.1f}% < 100%（未静默放宽约束）。",
        )

    w_anchor = _min_turnover_box_simplex_anchor(w_curr, min_weight, max_weight)
    if w_anchor is None:
        return False, None, "无法构建满足权重上下限约束的可行组合（未静默放宽约束）。"

    min_possible_turnover = 0.5 * float(np.sum(np.abs(w_anchor - w_curr)))
    if min_possible_turnover > max_turnover + 1e-6:
        return (
            False,
            None,
            (
                f"换手率上限不可行：从当前仓位调整至 [{min_weight*100:.1f}%, {max_weight*100:.1f}%] "
                f"区间至少需要单边换手 {min_possible_turnover*100:.2f}%，超过上限 {max_turnover*100:.1f}%（未静默放宽约束）。"
            ),
        )

    w_box = _project_bounded_simplex(w_target, min_weight, max_weight)
    if w_box is None:
        return False, None, "目标风险预算权重投影到约束集合失败（未静默放宽约束）。"

    to_box = 0.5 * float(np.sum(np.abs(w_box - w_curr)))
    if to_box <= max_turnover + 1e-9:
        w_sol = w_box
    else:
        lo_a, hi_a = 0.0, 1.0
        for _ in range(80):
            mid = 0.5 * (lo_a + hi_a)
            cand = (1.0 - mid) * w_anchor + mid * w_box
            to_cand = 0.5 * float(np.sum(np.abs(cand - w_curr)))
            if to_cand <= max_turnover:
                lo_a = mid
            else:
                hi_a = mid
        w_sol = (1.0 - lo_a) * w_anchor + lo_a * w_box

    # Strict post-solve verification: never emit a solution that violates any bound.
    if (
        float(np.min(w_sol)) < min_weight - 1e-5
        or float(np.max(w_sol)) > max_weight + 1e-5
        or abs(float(np.sum(w_sol)) - 1.0) > 1e-5
        or 0.5 * float(np.sum(np.abs(w_sol - w_curr))) > max_turnover + 1e-5
    ):
        return False, None, "受约束求解结果未能同时满足全部权重与换手率约束，已拒绝输出。"
    return True, w_sol, None


def _fit_skfolio_targets(
    rets_df: pd.DataFrame,
    *,
    cov_ann: Optional[np.ndarray] = None,
    current_weights: Optional[np.ndarray] = None,
    target_vol_pct: float = 12.0,
    constraints: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compute HRP, Min-CVaR (backward compat) AND all 4 research allocation methods side-by-side:

    1. `equal_weight` (1/N benchmark)
    2. `risk_parity` (Equal Risk Contribution via skfolio RiskBudgeting + Spinu ERC fallback)
    3. `vol_target` (Target annualized volatility with explicit cash buffer when vol > target)
    4. `constrained_risk_budget` (Bounded per-asset weights + turnover cap with explicit infeasibility disclosure)
    """
    from backtest.execution_model import round_trip_cost_ratio
    from skfolio import RiskMeasure
    from skfolio.moments import LedoitWolf
    from skfolio.optimization import (
        HierarchicalRiskParity,
        MeanRisk,
        ObjectiveFunction,
        RiskBudgeting,
    )
    from skfolio.prior import EmpiricalPrior

    cols = list(rets_df.columns)
    p = len(cols)
    eq = np.ones(p, dtype=float) / float(p)
    w_curr = (
        np.asarray(current_weights, dtype=float)
        if current_weights is not None and len(current_weights) == p
        else eq.copy()
    )
    if float(np.sum(w_curr)) > 1e-9:
        w_curr = w_curr / float(np.sum(w_curr))
    else:
        w_curr = eq.copy()

    if cov_ann is None:
        cov_d, _, _ = _compute_lw_corr_and_cov(rets_df)
        cov_ann_mat = cov_d * 252.0
    else:
        cov_ann_mat = np.asarray(cov_ann, dtype=float)

    prior = EmpiricalPrior(covariance_estimator=LedoitWolf())

    def _safe_fit(est: Any, fallback: np.ndarray) -> np.ndarray:
        try:
            w = np.asarray(est.fit(rets_df).weights_, dtype=float)
            w = np.clip(w, 0.0, 1.0)
            s = float(np.sum(w))
            return (w / s) if s > 1e-9 else fallback
        except Exception as exc:
            logger.debug("skfolio optimizer fallback: %s", exc)
            return fallback

    w_hrp = _safe_fit(HierarchicalRiskParity(), eq)
    w_cvar = _safe_fit(
        MeanRisk(
            objective_function=ObjectiveFunction.MINIMIZE_RISK,
            risk_measure=RiskMeasure.CVAR,
            prior_estimator=prior,
        ),
        eq,
    )

    # 1. Equal-Weight (1/N)
    w_eq = eq.copy()

    # 2. Risk-Parity (Equal Risk Contribution)
    w_erc_fallback = _solve_erc_weights(cov_ann_mat)
    w_rp = _safe_fit(
        RiskBudgeting(
            risk_measure=RiskMeasure.VARIANCE,
            prior_estimator=prior,
        ),
        w_erc_fallback,
    )
    # Verify risk contribution dispersion; prefer exact Spinu ERC if skfolio did not balance closely.
    rp_var = max(float(w_rp @ cov_ann_mat @ w_rp), 1e-12)
    rp_rc = (w_rp * (cov_ann_mat @ w_rp)) / rp_var
    if float(np.max(np.abs(rp_rc - (1.0 / float(p))))) > 0.03:
        w_rp = w_erc_fallback

    # 3. Vol-Target (long-only no-leverage scaling with explicit cash weight when risky vol > target)
    eff_target_vol_pct = max(2.0, min(60.0, float(target_vol_pct or 12.0)))
    target_vol = eff_target_vol_pct / 100.0
    risky_base = w_rp.copy()
    risky_vol = math.sqrt(max(float(risky_base @ cov_ann_mat @ risky_base), 1e-12))
    vol_scale = min(1.0, target_vol / max(risky_vol, 1e-9))
    w_vol_target = risky_base * vol_scale
    vol_target_cash_pct = round(max(0.0, (1.0 - float(np.sum(w_vol_target))) * 100.0), 2)

    # 4. Constrained Risk-Budget (min/max weight bounds + turnover cap, never silently dropped)
    c_cfg = dict(constraints or {})
    min_w_pct = float(c_cfg.get("min_weight_pct", 2.0))
    max_w_pct = float(c_cfg.get("max_weight_pct", 35.0))
    max_to_pct = float(c_cfg.get("max_turnover_pct", 30.0))
    crb_feasible, w_crb, crb_infeas_reason = _solve_constrained_risk_budget(
        w_rp,
        w_curr,
        min_weight=min_w_pct / 100.0,
        max_weight=max_w_pct / 100.0,
        max_turnover=max_to_pct / 100.0,
    )

    # One-way friction per symbol from unified backend/backtest/execution_model.py (no hardcoded bps!)
    one_way_cost_by_sym: Dict[str, float] = {}
    for sym in cols:
        try:
            rt = round_trip_cost_ratio(sym)
            one_way_cost_by_sym[sym] = 0.5 * float(rt.get("round_trip_pct") or 0.0)
        except Exception:
            one_way_cost_by_sym[sym] = 0.0

    def _method_card(
        method_id: str,
        label_zh: str,
        note_zh: str,
        w_vec: Optional[np.ndarray],
        *,
        feasible: bool = True,
        infeasibility_reason: Optional[str] = None,
        cash_weight_pct: float = 0.0,
        method_constraints: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if not feasible or w_vec is None:
            return {
                "method_id": method_id,
                "label_zh": label_zh,
                "feasible": False,
                "infeasibility_reason": infeasibility_reason or "约束集合不可行。",
                "weights_pct": None,
                "cash_weight_pct": None,
                "expected_annualized_vol_pct": None,
                "effective_bets": None,
                "estimated_turnover_pct": None,
                "estimated_cost_bps": None,
                "eligible_symbols": cols,
                "estimation_window_days": int(len(rets_df)),
                "rebalance_frequency": "MONTHLY",
                "constraints": method_constraints or {},
                "research_only": True,
                "note_zh": note_zh,
            }
        exp_vol = math.sqrt(max(float(w_vec @ cov_ann_mat @ w_vec), 1e-12)) * 100.0
        w_risky_sum = float(np.sum(w_vec))
        norm_w = (w_vec / w_risky_sum) if w_risky_sum > 1e-9 else eq
        hhi_m = float(np.sum(norm_w ** 2))
        n_eff_m = round(1.0 / max(hhi_m, 1e-9), 2)
        cash_delta = abs((cash_weight_pct / 100.0) - max(0.0, 1.0 - float(np.sum(w_curr))))
        turnover_one_way = 0.5 * (float(np.sum(np.abs(w_vec - w_curr))) + cash_delta)
        est_cost_bps = sum(
            abs(float(w_vec[i]) - float(w_curr[i])) * one_way_cost_by_sym.get(cols[i], 0.0)
            for i in range(p)
        ) * 10000.0
        return {
            "method_id": method_id,
            "label_zh": label_zh,
            "feasible": True,
            "infeasibility_reason": None,
            "weights_pct": {cols[i]: round(float(w_vec[i]) * 100.0, 2) for i in range(p)},
            "cash_weight_pct": round(float(cash_weight_pct), 2),
            "expected_annualized_vol_pct": round(exp_vol, 2),
            "effective_bets": n_eff_m,
            "estimated_turnover_pct": round(turnover_one_way * 100.0, 2),
            "estimated_cost_bps": round(est_cost_bps, 2),
            "eligible_symbols": cols,
            "estimation_window_days": int(len(rets_df)),
            "rebalance_frequency": "MONTHLY",
            "constraints": method_constraints or {},
            "research_only": True,
            "note_zh": note_zh,
        }

    methods_map: Dict[str, Dict[str, Any]] = {
        "equal_weight": _method_card(
            "equal_weight",
            "等权基准 (1/N)",
            "每只合格标的分配相同权重 1/N，作为无参数基线对照。",
            w_eq,
        ),
        "risk_parity": _method_card(
            "risk_parity",
            "风险平价 (ERC)",
            "基于 Ledoit-Wolf 收缩协方差使各标的边际风险贡献相等，避免高波资产垄断组合波动。",
            w_rp,
        ),
        "vol_target": _method_card(
            "vol_target",
            f"波动率目标 ({eff_target_vol_pct:.0f}% Vol-Target)",
            f"以风险平价为风险篮子，按 {eff_target_vol_pct:.1f}% 目标年化波动缩放风险仓位，超出部分自动停泊现金（不加杠杆）。",
            w_vol_target,
            cash_weight_pct=vol_target_cash_pct,
            method_constraints={"target_vol_pct": eff_target_vol_pct, "leverage_allowed": False},
        ),
        "constrained_risk_budget": _method_card(
            "constrained_risk_budget",
            "受约束风险预算",
            f"在单标权重 [{min_w_pct:.1f}%, {max_w_pct:.1f}%] 与单边换手上限 {max_to_pct:.1f}% 内逼近风险平价；不可行时显式报错不静默放松。",
            w_crb,
            feasible=crb_feasible,
            infeasibility_reason=crb_infeas_reason,
            method_constraints={
                "min_weight_pct": min_w_pct,
                "max_weight_pct": max_w_pct,
                "max_turnover_pct": max_to_pct,
            },
        ),
    }

    return {
        "hrp": {cols[i]: round(float(w_hrp[i]) * 100.0, 2) for i in range(p)},
        "min_cvar": {cols[i]: round(float(w_cvar[i]) * 100.0, 2) for i in range(p)},
        "equal_weight": methods_map["equal_weight"]["weights_pct"],
        "risk_parity": methods_map["risk_parity"]["weights_pct"],
        "vol_target": methods_map["vol_target"]["weights_pct"],
        "constrained_risk_budget": methods_map["constrained_risk_budget"]["weights_pct"],
        "allocation_comparison": {
            "research_only": True,
            "research_only_note_zh": "以下 4 种配置方案均为量化研究对照（基于历史收缩协方差与统一交易成本模型估算），不触发任何自动下单。",
            "eligible_symbols": cols,
            "estimation_window_days": int(len(rets_df)),
            "rebalance_frequency": "MONTHLY",
            "rebalance_frequency_label_zh": "月度再平衡（研究估算）",
            "methods": methods_map,
            "methods_list": [
                methods_map["equal_weight"],
                methods_map["risk_parity"],
                methods_map["vol_target"],
                methods_map["constrained_risk_budget"],
            ],
        },
    }


def _resolve_basket(
    *,
    custom_items: Optional[Sequence[Dict[str, Any]]],
    public_only: bool,
    rates_per_usd: Dict[str, float],
) -> Dict[str, Any]:
    """Resolve diagnostic positions in USD anchor before projecting into CNY/USD/HKD."""
    # 1. Explicit Custom Basket
    if custom_items:
        parsed_rows: List[Dict[str, Any]] = []
        seen = set()
        for raw in list(custom_items)[:12]:
            raw_sym = str(raw.get("symbol") or "").strip()
            if not raw_sym:
                continue
            ident = resolve_symbol_identity(raw_sym)
            canon = ident["canonical"]
            if canon in seen:
                continue
            seen.add(canon)
            w_raw = float(raw.get("weight_pct") or raw.get("weight") or 1.0)
            if not math.isfinite(w_raw) or w_raw <= 0:
                continue
            parsed_rows.append(
                {
                    "symbol": canon,
                    "name": ident.get("name") or canon,
                    "native_currency": infer_native_currency(canon, ident.get("currency")),
                    "raw_weight": w_raw,
                }
            )
        if len(parsed_rows) < 2:
            raise ValueError("自定义组合风控推演至少需要 2 只有效标的。")
        w_sum = sum(r["raw_weight"] for r in parsed_rows)
        notional_usd = 100_000.0
        items = [
            {
                "symbol": r["symbol"],
                "name": r["name"],
                "native_currency": r["native_currency"],
                "value_usd": notional_usd * (r["raw_weight"] / w_sum),
            }
            for r in parsed_rows
        ]
        return {
            "source_mode": "CUSTOM_BASKET",
            "source_note_zh": "当前为自定义篮子推演模式（名义基准 $100,000 等值资金，零资金占用）。",
            "items": items,
            "cash_by_ccy": {},
            "total_equity_usd": notional_usd,
            "equity_basis": "NOTIONAL_100K",
        }

    # 2. Live / Paper Aggregated Holdings (when private access is permitted)
    # 账户权益不可用时不假装有 10 万美元：保留名义推演，但必须标注口径。
    total_equity_usd = 100_000.0
    account_equity_available = False
    cash_by_ccy: Dict[str, float] = {}
    if not public_only:
        try:
            from trading.execution_service import get_aggregated_portfolio

            agg = get_aggregated_portfolio()
            eq_usd_acc = 0.0
            for ccy_code, bucket in (agg.get("totals_by_currency") or {}).items():
                eq_val = float(bucket.get("total_equity") or 0.0)
                cash_val = float(bucket.get("available_cash") or 0.0)
                eq_usd_acc += eq_val * cross_rate(ccy_code, "USD", rates_per_usd)
                if abs(cash_val) > 1e-6:
                    norm_c = normalize_currency_code(ccy_code, fallback="USD")
                    cash_by_ccy[norm_c] = cash_by_ccy.get(norm_c, 0.0) + cash_val
            if eq_usd_acc > 100.0:
                total_equity_usd = eq_usd_acc
                account_equity_available = True

            by_sym: Dict[str, Dict[str, Any]] = {}
            for pos in agg.get("positions") or []:
                qty = float(pos.get("quantity") or 0.0)
                mv = float(pos.get("market_value") or 0.0)
                if qty <= 0 and mv <= 0:
                    continue
                raw_sym = str(pos.get("symbol") or "").strip()
                if not raw_sym:
                    continue
                try:
                    ident = resolve_symbol_identity(raw_sym)
                    canon = ident["canonical"]
                except InvalidSymbolError:
                    canon = raw_sym.upper()
                    ident = {"name": canon, "currency": pos.get("currency")}
                native_ccy = infer_native_currency(canon, pos.get("currency") or ident.get("currency"))
                px = float(pos.get("market_price") or pos.get("current_price") or pos.get("avg_cost") or 0.0)
                mv_native = mv if mv > 0 else max(0.0, qty * px)
                if mv_native <= 0:
                    continue
                val_usd = mv_native * cross_rate(native_ccy, "USD", rates_per_usd)
                if canon in by_sym:
                    by_sym[canon]["value_usd"] += val_usd
                else:
                    by_sym[canon] = {
                        "symbol": canon,
                        "name": pos.get("name") or ident.get("name") or canon,
                        "native_currency": native_ccy,
                        "value_usd": val_usd,
                    }
            if len(by_sym) >= 2:
                holdings_usd = sum(x["value_usd"] for x in by_sym.values())
                eff_equity_usd = (
                    max(total_equity_usd, holdings_usd)
                    if account_equity_available
                    else holdings_usd
                )
                return {
                    "source_mode": "HOLDINGS",
                    "source_note_zh": (
                        f"基于当前账户真实/模拟持仓（共 {len(by_sym)} 只标的）实测组合相关性与情景冲击。"
                        if account_equity_available
                        else (
                            f"基于当前账户持仓（共 {len(by_sym)} 只标的）估算；账户权益不可用，"
                            "冲击金额按持仓市值口径，不含现金与融资，不等于真实账户权益。"
                        )
                    ),
                    "items": sorted(by_sym.values(), key=lambda x: x["value_usd"], reverse=True)[:12],
                    "cash_by_ccy": cash_by_ccy,
                    "total_equity_usd": eff_equity_usd,
                    "equity_basis": "ACCOUNT" if account_equity_available else "HOLDINGS_VALUE",
                }
        except Exception as exc:
            logger.warning("Portfolio holdings lookup degraded, falling back to watchlist preview: %s", exc)

    # 3. Watchlist / Demo Preview Fallback (when holdings < 2 or public visitor)
    preview_syms: List[Dict[str, str]] = []
    used_sample_symbols = False
    if not public_only:
        try:
            from intelligence.workbench_service import get_watchlist

            wl = get_watchlist()
            for it in (wl.get("items") or [])[:6]:
                c = str(it.get("canonical_symbol") or it.get("symbol") or "").strip().upper()
                if c and all(x["symbol"] != c for x in preview_syms):
                    preview_syms.append(
                        {
                            "symbol": c,
                            "name": str(it.get("name") or c),
                            "native_currency": infer_native_currency(c, it.get("currency")),
                        }
                    )
        except Exception:
            pass

    for sym in DEFAULT_PREVIEW_SYMBOLS:
        if len(preview_syms) >= 6:
            break
        if all(x["symbol"] != sym for x in preview_syms):
            used_sample_symbols = True
            try:
                ident = resolve_symbol_identity(sym)
                preview_syms.append(
                    {
                        "symbol": ident["canonical"],
                        "name": ident.get("name") or sym,
                        "native_currency": infer_native_currency(ident["canonical"], ident.get("currency")),
                    }
                )
            except Exception:
                preview_syms.append(
                    {
                        "symbol": sym,
                        "name": sym,
                        "native_currency": infer_native_currency(sym),
                    }
                )

    per_item_usd = total_equity_usd / float(max(len(preview_syms), 1))
    return {
        "source_mode": "WATCHLIST_PREVIEW",
        "source_note_zh": (
            "当前账户持仓少于 2 只标的，已自动按自选观察池等权篮子预演组合相关性与极端情景压力。"
            if account_equity_available and not used_sample_symbols
            else (
                "自选为空，以下为示例篮子（不是你的自选）；"
                + (
                    "账户权益可用，按等权篮子预演组合相关性与情景压力。"
                    if account_equity_available
                    else "账户权益不可用，再叠加名义基准 $100,000 预演；冲击金额不是真实账户权益。"
                )
            )
        ),
        "items": [{**p, "value_usd": per_item_usd} for p in preview_syms],
        "cash_by_ccy": {},
        "total_equity_usd": total_equity_usd,
        "equity_basis": "ACCOUNT" if account_equity_available else "NOTIONAL_100K",
    }


def _evaluate_stress_scenarios(
    *,
    items: List[Dict[str, Any]],
    weights: np.ndarray,
    cov_daily: np.ndarray,
    betas: Dict[str, float],
    cash_by_ccy: Dict[str, float],
    total_equity_usd: float,
    rates_per_usd: Dict[str, float],
) -> List[Dict[str, Any]]:
    """Compute 4 institutional stress scenarios with exact zero-residual Asset + FX decomposition."""
    p = len(items)
    std_daily = np.sqrt(np.maximum(np.diag(cov_daily), 1e-10))
    # Stressed correlation -> 0.85 covariance for scenario 2
    stressed_corr = np.full((p, p), 0.85, dtype=float)
    np.fill_diagonal(stressed_corr, 1.0)
    stressed_cov_5d = 5.0 * (stressed_corr * np.outer(std_daily, std_daily))
    port_stressed_5d_std = float(np.sqrt(max(float(weights @ stressed_cov_5d @ weights), 1e-10)))
    # 99% normal-equivalent CVaR multiplier (~2.665 sigma) bounded sensibly
    vix_tail_scale = min(0.35, max(0.06, 2.665 * port_stressed_5d_std))

    scenario_defs = [
        {
            "id": "TECH_GROWTH_PULLBACK",
            "title_zh": "纳指成长回调 -12% & 美元避险走强",
            "subtitle_zh": "模拟高估值科技龙头回撤按实测 Beta 放大，伴随 USD 兑非美货币升值 +1.2%",
            "usd_cny_shift": +0.012,
            "usd_hkd_shift": +0.001,
        },
        {
            "id": "VIX_CORRELATION_SPIKE",
            "title_zh": "VIX 恐慌飙升 & 跨资产相关性趋同 (ρ→0.85)",
            "subtitle_zh": "模拟流动性挤兑下分散化失效（5 日 99% 压力尾部回撤），美元避险升值 +1.5%",
            "usd_cny_shift": +0.015,
            "usd_hkd_shift": +0.0015,
        },
        {
            "id": "RATES_UP_50BPS",
            "title_zh": "美债长端收益率跳升 +50bps 估值重估",
            "subtitle_zh": "模拟无风险利率急升压制长久期成长股与港股估值，美元走强 +0.9%",
            "usd_cny_shift": +0.009,
            "usd_hkd_shift": +0.0008,
        },
        {
            "id": "CRYPTO_RISK_DELEVERAGE",
            "title_zh": "加密现货去杠杆 -25% & 高 Beta 情绪传导",
            "subtitle_zh": "模拟加密市场连环清算向高弹性科技股的跨市场风险偏好传导",
            "usd_cny_shift": +0.003,
            "usd_hkd_shift": 0.0,
        },
    ]

    results: List[Dict[str, Any]] = []
    for sc in scenario_defs:
        sid = sc["id"]
        # Per-item native asset return shock
        asset_returns: List[float] = []
        for idx, it in enumerate(items):
            sym = it["symbol"]
            bucket = _classify_market_bucket(sym)
            beta = float(betas.get(sym, 1.0))
            if sym == "BIL":
                r_shock = 0.001 if sid == "RATES_UP_50BPS" else 0.0
            elif sym == "TLT":
                r_shock = -0.065 if sid == "RATES_UP_50BPS" else (+0.025 if sid == "TECH_GROWTH_PULLBACK" else -0.02)
            elif sym == "GLD":
                r_shock = +0.018 if sid in ("TECH_GROWTH_PULLBACK", "VIX_CORRELATION_SPIKE") else -0.022
            elif sid == "TECH_GROWTH_PULLBACK":
                if bucket == "US":
                    r_shock = -0.12 * max(0.35, min(beta, 2.2))
                elif bucket == "HK":
                    r_shock = -0.085 * max(0.45, min(beta, 1.8))
                elif bucket == "CN":
                    r_shock = -0.055 * max(0.45, min(beta, 1.6))
                else:
                    r_shock = -0.16
            elif sid == "VIX_CORRELATION_SPIKE":
                vol_ratio = float(std_daily[idx]) / max(float(np.mean(std_daily)), 1e-6)
                r_shock = -float(np.clip(vix_tail_scale * np.clip(vol_ratio, 0.55, 1.65), 0.04, 0.42))
            elif sid == "RATES_UP_50BPS":
                if bucket in ("US", "HK"):
                    r_shock = -0.075 * max(0.5, min(beta, 1.9))
                elif bucket == "CN":
                    r_shock = -0.038
                else:
                    r_shock = -0.095
            else:  # CRYPTO_RISK_DELEVERAGE
                if bucket == "CRYPTO":
                    r_shock = -0.25
                elif beta >= 1.2:
                    r_shock = -0.065
                else:
                    r_shock = -0.022
            asset_returns.append(float(r_shock))

        # Stressed FX table (units per 1 USD)
        stressed_rates = dict(rates_per_usd)
        stressed_rates["CNY"] = float(rates_per_usd["CNY"]) * (1.0 + float(sc["usd_cny_shift"]))
        stressed_rates["HKD"] = float(rates_per_usd["HKD"]) * (1.0 + float(sc["usd_hkd_shift"]))

        fx_views: Dict[str, Dict[str, float]] = {}
        for disp_ccy in SUPPORTED_DISPLAY_CURRENCIES:
            eq_disp = total_equity_usd * cross_rate("USD", disp_ccy, rates_per_usd)
            asset_pnl_sum = 0.0
            total_pnl_sum = 0.0

            for idx, it in enumerate(items):
                nat_ccy = it["native_currency"]
                val_disp_0 = float(it["value_usd"]) * cross_rate("USD", disp_ccy, rates_per_usd)
                fx_0 = cross_rate(nat_ccy, disp_ccy, rates_per_usd)
                fx_1 = cross_rate(nat_ccy, disp_ccy, stressed_rates)
                fx_ratio = fx_1 / max(fx_0, 1e-9)
                r_a = asset_returns[idx]
                a_pnl = val_disp_0 * r_a
                t_pnl = val_disp_0 * ((1.0 + r_a) * fx_ratio - 1.0)
                asset_pnl_sum += a_pnl
                total_pnl_sum += t_pnl

            # Cash translation impact when holding non-display currency cash
            for cash_ccy, cash_amt in cash_by_ccy.items():
                if abs(cash_amt) <= 1e-6:
                    continue
                c_disp_0 = cash_amt * cross_rate(cash_ccy, disp_ccy, rates_per_usd)
                fx_0 = cross_rate(cash_ccy, disp_ccy, rates_per_usd)
                fx_1 = cross_rate(cash_ccy, disp_ccy, stressed_rates)
                total_pnl_sum += c_disp_0 * ((fx_1 / max(fx_0, 1e-9)) - 1.0)

            total_rounded = round(total_pnl_sum, 2)
            asset_rounded = round(asset_pnl_sum, 2)
            # Zero-residual guarantee: fx_shock_pnl absorbs rounding + cross-term exactly
            fx_rounded = round(total_rounded - asset_rounded, 2)
            shock_pct = round((total_rounded / max(eq_disp, 1e-6)) * 100.0, 2)

            fx_views[disp_ccy] = {
                "total_shock_pnl": total_rounded,
                "asset_shock_pnl": asset_rounded,
                "fx_shock_pnl": fx_rounded,
                "shock_pct": shock_pct,
                "post_stress_nav": round(eq_disp + total_rounded, 2),
            }

        worst_idx = int(np.argmin(asset_returns))
        results.append(
            {
                "id": sid,
                "title_zh": sc["title_zh"],
                "subtitle_zh": sc["subtitle_zh"],
                "worst_driver_symbol": items[worst_idx]["symbol"],
                "worst_driver_shock_pct": round(asset_returns[worst_idx] * 100.0, 2),
                "multi_fx": fx_views,
            }
        )
    return results


def _evaluate_hedge_candidates(
    *,
    held_symbols: List[str],
    port_daily_rets: pd.Series,
    bars_override: Optional[Dict[str, List[Dict[str, Any]]]],
) -> List[Dict[str, Any]]:
    """Rank defensive/hedge ETFs by empirical correlation against current portfolio return stream."""
    held_upper = {s.upper() for s in held_symbols}
    out: List[Dict[str, Any]] = []

    for cand in HEDGE_CANDIDATES:
        csym = cand["symbol"]
        if csym in held_upper:
            continue
        bars: List[Dict[str, Any]] = []
        if bars_override is not None and csym in bars_override:
            bars = bars_override[csym]
        elif bars_override is None:
            try:
                from data_gateway.gateway import gateway

                bars = gateway.get_historical_bars(csym, period="6mo", interval="1d") or []
                from data_gateway.closed_bars import select_closed_bars

                bars = select_closed_bars(bars, symbol=csym, interval="1d")
            except Exception:
                bars = []

        corr_val: Optional[float] = None
        ann_vol: Optional[float] = None
        cmap = _extract_close_map(bars)
        if len(cmap) >= 22:
            c_series = pd.Series(cmap).sort_index().pct_change().dropna()
            common_idx = port_daily_rets.index.intersection(c_series.index)
            if len(common_idx) >= 18:
                p_sub = port_daily_rets.loc[common_idx].to_numpy(dtype=float)
                c_sub = c_series.loc[common_idx].to_numpy(dtype=float)
                if float(np.std(p_sub)) > 1e-8 and float(np.std(c_sub)) > 1e-8:
                    corr_val = round(float(np.corrcoef(p_sub, c_sub)[0, 1]), 3)
                ann_vol = round(float(np.std(c_sub) * math.sqrt(252.0) * 100.0), 2)

        mirror_ref = cand["mirror_of"]
        mutex_blocked = bool(mirror_ref and mirror_ref in held_upper)
        out.append(
            {
                "symbol": csym,
                "name": cand["name"],
                "role_zh": cand["role_zh"],
                "corr_to_portfolio": corr_val,
                "annualized_vol_pct": ann_vol,
                "mirror_mutex_warning": (
                    f"注意：当前组合已持有 {mirror_ref}，RiskGuard 默认拦截同向镜像反向 ETF 对锁，建议优先减仓高拥挤多头或停泊 BIL/GLD。"
                    if mutex_blocked
                    else None
                ),
            }
        )

    out.sort(key=lambda x: (x["corr_to_portfolio"] if x["corr_to_portfolio"] is not None else 0.5))
    return out


def _portfolio_risk_contract(
    *,
    display_currency: str,
    fx_quality: str,
    rates_per_usd: Dict[str, float],
    rets_df: Optional[pd.DataFrame],
    var_95_1d_pct: Optional[float],
    cvar_95_1d_pct: Optional[float],
    beta_source: str,
) -> Dict[str, Any]:
    sample_count = int(len(rets_df)) if rets_df is not None else 0
    tail_contracts = tail_risk_metric_contracts(sample_count=sample_count)
    if sample_count == 0:
        volatility_status = "NO_SAMPLE"
    elif sample_count < 2:
        volatility_status = "INSUFFICIENT_SAMPLE"
    else:
        volatility_status = STATUS_AVAILABLE
    return build_risk_contract(
        scope="PORTFOLIO_DIAGNOSTICS",
        scope_label_zh="组合风险（当前持仓/观察篮子的对齐收盘收益，非模拟账本）",
        interval_label="1D",
        start_date=str(rets_df.index[0]) if rets_df is not None and len(rets_df) else None,
        end_date=str(rets_df.index[-1]) if rets_df is not None and len(rets_df) else None,
        valuation_observations=(sample_count + 1) if sample_count else 0,
        return_samples=sample_count,
        periods_per_year=252,
        currency={
            "basis": "USD_VALUATION_ANCHOR",
            "display_currency": display_currency,
            "fx_conversion_applied": True,
            "fx_quality": fx_quality,
            "rates_per_usd": rates_per_usd,
            "notes_zh": "持仓先按美元估值锚折算，再投影到展示币种；汇率快照只来自服务端。",
        },
        costs={
            "included_in_returns": False,
            "commission_paid": None,
            "slippage_paid": None,
            "total_fees_paid": None,
            "cost_drag_pct": None,
            "method": "市场收盘收益诊断，不含佣金、滑点、税费或调仓摩擦",
        },
        benchmark={
            "symbol": "SPY",
            "source": beta_source,
            "return_comparison_available": False,
        },
        metrics={
            "max_drawdown_pct": metric_contract(
                status=STATUS_NOT_APPLICABLE,
                method="组合诊断接口不持有组合日频净值曲线，故不计算最大回撤",
                sample_count=sample_count,
                value_field="max_drawdown_pct",
                details={"use_instead": "模拟组合风险或策略回测的最大回撤"},
            ),
            "annualized_volatility_pct": metric_contract(
                status=volatility_status,
                method="对齐日简单收益的 Ledoit-Wolf 协方差年化（252 个交易日）",
                sample_count=sample_count,
                value_field="annualized_vol_pct",
                minimum_samples=2,
            ),
            **tail_contracts,
        },
        notes_zh=[
            "区间从当前可对齐样本的首个收益日开始，截止最后一个共同收盘日。",
            "年化周期固定 252；VaR/CVaR 使用 1 日历史尾部，正数表示亏损。",
            "少于 60 个收益样本时，尾部风险保持 null 并标记为历史不足。",
        ],
    )


def compute_portfolio_diagnostics(
    *,
    base_currency: str = "CNY",
    custom_items: Optional[Sequence[Dict[str, Any]]] = None,
    public_only: bool = False,
    bars_override: Optional[Dict[str, List[Dict[str, Any]]]] = None,
    fx_snapshot_override: Optional[Dict[str, Any]] = None,
    target_vol_pct: float = 12.0,
    constraints: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Compute full cross-symbol portfolio correlation, crowding, stress scenarios, and skfolio rebalance targets."""
    disp_ccy = normalize_currency_code(base_currency, fallback="CNY")
    if disp_ccy not in SUPPORTED_DISPLAY_CURRENCIES:
        disp_ccy = "CNY"

    fx_snap = fx_snapshot_override or get_units_per_usd_snapshot()
    rates_per_usd = fx_snap["rates_per_usd"]

    basket = _resolve_basket(
        custom_items=custom_items,
        public_only=public_only,
        rates_per_usd=rates_per_usd,
    )
    raw_items: List[Dict[str, Any]] = basket["items"]
    total_equity_usd = float(basket["total_equity_usd"])
    symbols = [it["symbol"] for it in raw_items]

    # Fetch historical bars (or use deterministic override in tests)
    bars_by_symbol: Dict[str, List[Dict[str, Any]]] = {}
    spy_bars: List[Dict[str, Any]] = []
    if bars_override is not None:
        for s in symbols:
            bars_by_symbol[s] = list(bars_override.get(s, []))
        spy_bars = list(bars_override.get("SPY", []))
    else:
        from data_gateway.gateway import gateway

        for s in symbols:
            try:
                bars_by_symbol[s] = gateway.get_historical_bars(s, period="6mo", interval="1d") or []
            except Exception as exc:
                logger.debug("Bars fetch failed for %s in portfolio diagnostics: %s", s, exc)
                bars_by_symbol[s] = []
        try:
            spy_bars = gateway.get_historical_bars("SPY", period="6mo", interval="1d") or []
        except Exception:
            spy_bars = []

    rets_df, align_mode = _build_aligned_returns(symbols, bars_by_symbol)
    if rets_df is None or len(rets_df.columns) < 2:
        risk_contract = _portfolio_risk_contract(
            display_currency=disp_ccy,
            fx_quality=fx_snap["fx_quality"],
            rates_per_usd=rates_per_usd,
            rets_df=None,
            var_95_1d_pct=None,
            cvar_95_1d_pct=None,
            beta_source="NOT_AVAILABLE",
        )
        return {
            "available": False,
            "reason": "历史收盘 K 线不足（至少需 2 只标具备 20 个共同交易日），暂无法构建稳健相关性矩阵。",
            "source_mode": basket["source_mode"],
            "source_note_zh": basket["source_note_zh"],
            "equity_basis": basket.get("equity_basis", "ACCOUNT"),
            "display_currency": disp_ccy,
            "fx_quality": fx_snap["fx_quality"],
            "fx_rates_per_usd": rates_per_usd,
            "as_of": datetime.now(timezone.utc).isoformat(),
            "risk_contract": risk_contract,
        }

    active_symbols = list(rets_df.columns)
    active_items = [it for it in raw_items if it["symbol"] in active_symbols]
    holdings_usd = sum(float(it["value_usd"]) for it in active_items)
    weights = np.array([float(it["value_usd"]) / max(holdings_usd, 1e-9) for it in active_items], dtype=float)
    weights = weights / max(float(np.sum(weights)), 1e-9)

    cov_daily, corr, shrinkage = _compute_lw_corr_and_cov(rets_df)
    betas, beta_source = _compute_empirical_betas(active_symbols, bars_by_symbol, spy_bars)
    cov_ann = cov_daily * 252.0
    sk_targets = _fit_skfolio_targets(
        rets_df,
        cov_ann=cov_ann,
        current_weights=weights,
        target_vol_pct=target_vol_pct,
        constraints=constraints,
    )

    # Portfolio volatility, diversification benefit & empirical tail CVaR
    mrc_ann = cov_ann @ weights
    port_var_ann = max(float(weights @ mrc_ann), 1e-12)
    port_vol_ann_pct = round(float(math.sqrt(port_var_ann) * 100.0), 2)

    indiv_vols_ann = np.sqrt(np.maximum(np.diag(cov_ann), 1e-12)) * 100.0
    weighted_avg_vol_pct = float(weights @ indiv_vols_ann)
    div_benefit_pct = round(
        max(0.0, (1.0 - (port_vol_ann_pct / max(weighted_avg_vol_pct, 1e-6))) * 100.0),
        2,
    )
    risk_shares = (weights * mrc_ann) / port_var_ann

    port_daily_arr = rets_df.to_numpy(dtype=float) @ weights
    port_daily_series = pd.Series(port_daily_arr, index=rets_df.index)
    q05 = float(np.percentile(port_daily_arr, 5))
    tail_05 = port_daily_arr[port_daily_arr <= q05]
    tail_status = sample_status(len(port_daily_arr), TAIL_RISK_MIN_RETURNS)
    if tail_status == STATUS_AVAILABLE:
        var_95_1d_pct: Optional[float] = round(max(0.0, -q05 * 100.0), 2)
        cvar_95_1d_pct: Optional[float] = (
            round(max(0.0, -float(np.mean(tail_05)) * 100.0), 2) if len(tail_05) > 0 else var_95_1d_pct
        )
    else:
        var_95_1d_pct = None
        cvar_95_1d_pct = None

    hhi = float(np.sum(weights**2))
    effective_bets = round(1.0 / max(hhi, 1e-9), 2)
    sorted_w = np.sort(weights)[::-1]
    top3_conc_pct = round(float(np.sum(sorted_w[:3])) * 100.0, 2)
    portfolio_beta = round(float(sum(weights[i] * betas.get(active_symbols[i], 1.0) for i in range(len(active_symbols)))), 2)

    # Crowding pairs (i < j)
    crowding_pairs: List[Dict[str, Any]] = []
    all_off_diag: List[float] = []
    n_sym = len(active_symbols)
    for i in range(n_sym):
        for j in range(i + 1, n_sym):
            rho = round(float(corr[i, j]), 3)
            all_off_diag.append(rho)
            if rho >= 0.72:
                combined_w = round(float(weights[i] + weights[j]) * 100.0, 2)
                crowding_pairs.append(
                    {
                        "symbol_a": active_symbols[i],
                        "symbol_b": active_symbols[j],
                        "correlation": rho,
                        "combined_weight_pct": combined_w,
                        "severity": "HIGH_CROWDING" if rho >= 0.82 else "ELEVATED_CORRELATION",
                        "label_zh": "高度同涨同跌拥挤对" if rho >= 0.82 else "中高相关联动对",
                    }
                )
    crowding_pairs.sort(key=lambda x: x["correlation"] * x["combined_weight_pct"], reverse=True)
    avg_pairwise_corr = round(float(np.mean(all_off_diag)), 3) if all_off_diag else 0.0

    # Multi-FX Equity Totals
    multi_fx_totals: Dict[str, Dict[str, Any]] = {}
    for c_code in SUPPORTED_DISPLAY_CURRENCIES:
        eq_c = round(total_equity_usd * cross_rate("USD", c_code, rates_per_usd), 2)
        hold_c = round(holdings_usd * cross_rate("USD", c_code, rates_per_usd), 2)
        cvar_amt_c = (
            round(hold_c * (cvar_95_1d_pct / 100.0), 2) if cvar_95_1d_pct is not None else None
        )
        multi_fx_totals[c_code] = {
            "total_equity": eq_c,
            "holdings_value": hold_c,
            "cvar_95_1d_amount": cvar_amt_c,
        }

    # Per-position rebalance & risk contribution rows
    positions_table: List[Dict[str, Any]] = []
    for i, it in enumerate(active_items):
        sym = it["symbol"]
        cur_w = round(float(weights[i]) * 100.0, 2)
        hrp_w = sk_targets["hrp"].get(sym, cur_w)
        cvar_w = sk_targets["min_cvar"].get(sym, cur_w)
        eq_w = (sk_targets.get("equal_weight") or {}).get(sym)
        rp_w = (sk_targets.get("risk_parity") or {}).get(sym)
        vt_w = (sk_targets.get("vol_target") or {}).get(sym)
        crb_w = (sk_targets.get("constrained_risk_budget") or {}).get(sym)
        delta_hrp = round(hrp_w - cur_w, 2)
        if delta_hrp <= -4.0:
            action = "TRIM"
            action_zh = "建议降仓分散"
        elif delta_hrp >= 4.0:
            action = "ADD"
            action_zh = "可增配均衡"
        else:
            action = "HOLD"
            action_zh = "权重适中"

        val_by_fx = {
            c_code: round(float(it["value_usd"]) * cross_rate("USD", c_code, rates_per_usd), 2)
            for c_code in SUPPORTED_DISPLAY_CURRENCIES
        }
        positions_table.append(
            {
                "symbol": sym,
                "name": it["name"],
                "native_currency": it["native_currency"],
                "market_bucket": _classify_market_bucket(sym),
                "current_weight_pct": cur_w,
                "risk_contribution_pct": round(float(risk_shares[i]) * 100.0, 2),
                "hrp_target_weight_pct": hrp_w,
                "min_cvar_target_weight_pct": cvar_w,
                "equal_weight_target_weight_pct": eq_w,
                "risk_parity_target_weight_pct": rp_w,
                "vol_target_weight_pct": vt_w,
                "constrained_risk_budget_weight_pct": crb_w,
                "delta_hrp_pct": delta_hrp,
                "action": action,
                "action_label_zh": action_zh,
                "beta_spy": betas.get(sym, 1.0),
                "annualized_vol_pct": round(float(indiv_vols_ann[i]), 2),
                "value_by_fx": val_by_fx,
            }
        )

    scenarios = _evaluate_stress_scenarios(
        items=active_items,
        weights=weights,
        cov_daily=cov_daily,
        betas=betas,
        cash_by_ccy=basket["cash_by_ccy"],
        total_equity_usd=total_equity_usd,
        rates_per_usd=rates_per_usd,
    )
    hedges = _evaluate_hedge_candidates(
        held_symbols=active_symbols,
        port_daily_rets=port_daily_series,
        bars_override=bars_override,
    )

    corr_grid = [[round(float(corr[i, j]), 3) for j in range(n_sym)] for i in range(n_sym)]
    corr_dict = {
        active_symbols[i]: {active_symbols[j]: corr_grid[i][j] for j in range(n_sym)}
        for i in range(n_sym)
    }

    if crowding_pairs and crowding_pairs[0]["severity"] == "HIGH_CROWDING":
        regime_verdict = "CROWDED_CLUSTER"
        regime_label_zh = f"检测到高度拥挤共振簇（{crowding_pairs[0]['symbol_a']} × {crowding_pairs[0]['symbol_b']} ρ={crowding_pairs[0]['correlation']:.2f}）"
    elif effective_bets < 2.2 and n_sym >= 3:
        regime_verdict = "CONCENTRATED"
        regime_label_zh = f"有效独立押注仅 {effective_bets:.2f} 个，单标波动主导组合净值"
    else:
        regime_verdict = "BALANCED"
        regime_label_zh = f"跨资产分散度良好（分散化降波收益 {div_benefit_pct:.1f}% · 有效押注 {effective_bets:.2f}）"

    risk_contract = _portfolio_risk_contract(
        display_currency=disp_ccy,
        fx_quality=fx_snap["fx_quality"],
        rates_per_usd=rates_per_usd,
        rets_df=rets_df,
        var_95_1d_pct=var_95_1d_pct,
        cvar_95_1d_pct=cvar_95_1d_pct,
        beta_source=beta_source,
    )

    return {
        "available": True,
        "as_of": datetime.now(timezone.utc).isoformat(),
        "source_mode": basket["source_mode"],
        "source_note_zh": basket["source_note_zh"],
        "equity_basis": basket.get("equity_basis", "ACCOUNT"),
        "alignment_mode": align_mode,
        "aligned_days": int(len(rets_df)),
        "date_range": f"{rets_df.index[0]} ~ {rets_df.index[-1]}",
        "display_currency": disp_ccy,
        "fx_quality": fx_snap["fx_quality"],
        "fx_rates_per_usd": rates_per_usd,
        "risk_contract": risk_contract,
        "multi_fx_totals": multi_fx_totals,
        "summary": {
            "symbols_count": n_sym,
            "effective_bets": effective_bets,
            "top3_concentration_pct": top3_conc_pct,
            "portfolio_beta_spy": portfolio_beta,
            "beta_source": beta_source,
            "annualized_vol_pct": port_vol_ann_pct,
            "diversification_benefit_pct": div_benefit_pct,
            "var_95_1d_pct": var_95_1d_pct,
            "cvar_95_1d_pct": cvar_95_1d_pct,
            "tail_risk_status": tail_status,
            "sample_count": int(len(rets_df)),
            "annualization_periods": 252,
            "avg_pairwise_corr": avg_pairwise_corr,
            "ledoit_wolf_shrinkage": shrinkage,
            "verdict": regime_verdict,
            "verdict_label_zh": regime_label_zh,
        },
        "symbols": active_symbols,
        "correlation_grid": corr_grid,
        "correlation_matrix": corr_dict,
        "crowding_pairs": crowding_pairs,
        "positions": positions_table,
        "allocation_comparison": sk_targets["allocation_comparison"],
        "stress_scenarios": scenarios,
        "hedge_candidates": hedges,
    }
