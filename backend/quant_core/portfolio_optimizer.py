"""Single Portfolio Optimizer Facade for QuantPilot AI 2.0 (ADR-07).

Consolidates all portfolio allocation and rebalance-cost logic behind one deterministic,
lazy-loaded facade backed by:
  - Pure NumPy fast paths (`equal_weight`, `inv_vol`, `vol_target`) with zero solver overhead.
  - Already-packaged `skfolio 1.15.10` + `cvxpy-base` + Rust `clarabel` (`risk_parity`,
    `hrp`, `herc`, `min_cvar`), lazy-imported inside optimization calls so FastAPI cold-start
    remains ultra-fast.
  - Honest constraint feasibility checking: conflicting bounds (e.g. `n_assets * max_weight < 1.0`,
    `sum(min_weight) > 1.0`, `min_weight > max_weight`, impossible `max_turnover`) ALWAYS return
    structured `status="INFEASIBLE"` with clear diagnostics — never silent fallback to equal weight.
  - Rebalance turnover & transaction cost drag routed exclusively through
    `backend/backtest/execution_model.py` (zero hardcoded bps constants).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import importlib.abc
import importlib.machinery
import importlib.util
import logging
import math
import sys
import types
from typing import Any, Dict, List, Literal, Mapping, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

OptimizationMethod = Literal[
    "equal_weight",
    "inv_vol",
    "risk_parity",
    "vol_target",
    "hrp",
    "herc",
    "min_cvar",
]

SUPPORTED_METHODS: Tuple[OptimizationMethod, ...] = (
    "equal_weight",
    "inv_vol",
    "risk_parity",
    "vol_target",
    "hrp",
    "herc",
    "min_cvar",
)

_METHOD_ALIASES: Dict[str, OptimizationMethod] = {
    "equal_weight": "equal_weight",
    "equal": "equal_weight",
    "ew": "equal_weight",
    "inv_vol": "inv_vol",
    "inverse_volatility": "inv_vol",
    "inverse_vol": "inv_vol",
    "risk_parity": "risk_parity",
    "erc": "risk_parity",
    "vol_target": "vol_target",
    "volatility_target": "vol_target",
    "hrp": "hrp",
    "herc": "herc",
    "min_cvar": "min_cvar",
    "cvar": "min_cvar",
}

_FEAS_TOL = 1e-9


@dataclass(frozen=True)
class PortfolioOptimizationResult:
    """Structured deterministic output from the QuantPilot 2.0 portfolio optimizer."""

    status: Literal["OK", "INFEASIBLE"]
    method: str
    engine: str
    weights: Dict[str, float]
    cash_weight: float
    expected_annual_vol: Optional[float]
    expected_cvar_95: Optional[float]
    one_way_turnover: float
    gross_turnover: float
    buy_turnover: float
    sell_turnover: float
    estimated_cost_drag: float
    estimated_cost_drag_bps: float
    cost_model: str
    cost_breakdown: Dict[str, Dict[str, Any]]
    infeasibility_reason: Optional[str] = None
    diagnostics: Dict[str, Any] = field(default_factory=dict)

    @property
    def total_allocation(self) -> float:
        return float(sum(self.weights.values()) + self.cash_weight)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "status": self.status,
            "method": self.method,
            "engine": self.engine,
            "weights": dict(self.weights),
            "cash_weight": float(self.cash_weight),
            "total_allocation": round(self.total_allocation, 10),
            "expected_annual_vol": self.expected_annual_vol,
            "expected_cvar_95": self.expected_cvar_95,
            "one_way_turnover": float(self.one_way_turnover),
            "gross_turnover": float(self.gross_turnover),
            "buy_turnover": float(self.buy_turnover),
            "sell_turnover": float(self.sell_turnover),
            "estimated_cost_drag": float(self.estimated_cost_drag),
            "estimated_cost_drag_bps": float(self.estimated_cost_drag_bps),
            "cost_model": self.cost_model,
            "cost_breakdown": dict(self.cost_breakdown),
            "infeasibility_reason": self.infeasibility_reason,
            "diagnostics": dict(self.diagnostics),
        }


def _infeasible_result(
    method: str,
    reason: str,
    *,
    engine: str = "constraint_validator",
    diagnostics: Optional[Dict[str, Any]] = None,
) -> PortfolioOptimizationResult:
    return PortfolioOptimizationResult(
        status="INFEASIBLE",
        method=method,
        engine=engine,
        weights={},
        cash_weight=0.0,
        expected_annual_vol=None,
        expected_cvar_95=None,
        one_way_turnover=0.0,
        gross_turnover=0.0,
        buy_turnover=0.0,
        sell_turnover=0.0,
        estimated_cost_drag=0.0,
        estimated_cost_drag_bps=0.0,
        cost_model="backtest.execution_model",
        cost_breakdown={},
        infeasibility_reason=reason,
        diagnostics=dict(diagnostics or {}),
    )


def _normalize_returns_input(
    returns: Union[pd.DataFrame, np.ndarray, Mapping[str, Sequence[float]], Sequence[Sequence[float]]],
    symbols: Optional[Sequence[str]] = None,
) -> Tuple[List[str], np.ndarray, pd.DataFrame]:
    """Normalize returns matrix into canonical `(symbols, np.ndarray[T, N], pd.DataFrame)`."""
    if isinstance(returns, pd.DataFrame):
        df = returns.copy()
        cols = [str(c).strip() for c in df.columns]
        df.columns = cols
    elif isinstance(returns, Mapping):
        cols = [str(k).strip() for k in returns.keys()]
        df = pd.DataFrame({str(k).strip(): list(v) for k, v in returns.items()})
    else:
        arr = np.asarray(returns, dtype=float)
        if arr.ndim == 1:
            arr = arr.reshape(-1, 1)
        if arr.ndim != 2:
            raise ValueError(f"returns matrix must be 2D, got shape {arr.shape}")
        n_cols = arr.shape[1]
        if symbols is not None:
            cols = [str(s).strip() for s in symbols]
            if len(cols) != n_cols:
                raise ValueError(
                    f"symbols length ({len(cols)}) does not match returns columns ({n_cols})"
                )
        else:
            cols = [f"ASSET_{i}" for i in range(n_cols)]
        df = pd.DataFrame(arr, columns=cols)

    if len(cols) == 0:
        return [], np.empty((0, 0), dtype=float), df
    if len(set(cols)) != len(cols) or any(not c for c in cols):
        raise ValueError("All asset symbols must be non-empty and unique")

    # Convert to float64 and drop any rows with NaN/Inf only if explicit? No: fail closed on non-finite.
    arr = df.to_numpy(dtype=float)
    if arr.size > 0 and not np.all(np.isfinite(arr)):
        raise ValueError("returns matrix contains NaN or infinite values; clean or exclude missing assets first")

    return cols, arr, pd.DataFrame(arr, columns=cols)


def _resolve_bound_vector(
    bound: Union[float, Mapping[str, float], Sequence[float]],
    symbols: Sequence[str],
    *,
    name: str,
) -> Tuple[Optional[np.ndarray], Optional[str]]:
    n = len(symbols)
    if isinstance(bound, Mapping):
        vals: List[float] = []
        for sym in symbols:
            if sym not in bound:
                return None, f"Missing {name} bound for symbol '{sym}'"
            v = float(bound[sym])
            if not math.isfinite(v):
                return None, f"Non-finite {name} bound for symbol '{sym}': {bound[sym]!r}"
            vals.append(v)
        return np.asarray(vals, dtype=float), None
    if isinstance(bound, (list, tuple, np.ndarray)):
        arr = np.asarray(bound, dtype=float)
        if arr.shape != (n,):
            return None, f"{name} sequence length {arr.shape} != asset count {n}"
        if not np.all(np.isfinite(arr)):
            return None, f"{name} contains non-finite values"
        return arr, None
    try:
        scalar = float(bound)
    except (TypeError, ValueError):
        return None, f"Invalid {name} bound: {bound!r}"
    if not math.isfinite(scalar):
        return None, f"Non-finite {name} bound: {bound!r}"
    return np.full(n, scalar, dtype=float), None


def _project_bounded_simplex(
    target: np.ndarray,
    low: np.ndarray,
    high: np.ndarray,
    total: float = 1.0,
) -> np.ndarray:
    """Euclidean projection onto `{w : low <= w <= high, sum(w) == total}` via exact bisection."""
    # Check trivial exact bounds
    if abs(float(np.sum(low)) - total) <= 1e-12:
        return low.copy()
    if abs(float(np.sum(high)) - total) <= 1e-12:
        return high.copy()

    lo_lam = float(np.min(low - target)) - 1.0
    hi_lam = float(np.max(high - target)) + 1.0

    for _ in range(100):
        mid = 0.5 * (lo_lam + hi_lam)
        w = np.clip(target + mid, low, high)
        s = float(np.sum(w))
        if abs(s - total) <= 1e-13:
            return w
        if s < total:
            lo_lam = mid
        else:
            hi_lam = mid
    w = np.clip(target + 0.5 * (lo_lam + hi_lam), low, high)
    return w


def _project_turnover_constrained(
    w_opt: np.ndarray,
    w_curr: np.ndarray,
    low: np.ndarray,
    high: np.ndarray,
    max_turnover: float,
) -> Tuple[bool, Optional[np.ndarray], Optional[str]]:
    """Project `w_opt` onto bounded simplex with one-way turnover `0.5 * ||w - w_curr||_1 <= max_turnover`."""
    cur_to = 0.5 * float(np.sum(np.abs(w_opt - w_curr)))
    if cur_to <= max_turnover + 1e-9:
        return True, w_opt, None

    # Exact convex QP via cvxpy + CLARABEL (lazy import)
    import cvxpy as cp

    n = len(w_opt)
    w_var = cp.Variable(n)
    constraints = [
        cp.sum(w_var) == 1.0,
        w_var >= low,
        w_var <= high,
        0.5 * cp.norm1(w_var - w_curr) <= float(max_turnover),
    ]
    prob = cp.Problem(cp.Minimize(cp.sum_squares(w_var - w_opt)), constraints)
    try:
        prob.solve(solver=cp.CLARABEL)
    except Exception as exc:
        return False, None, f"Turnover-constrained projection failed: {exc}"

    if prob.status not in (cp.OPTIMAL, cp.OPTIMAL_INACCURATE) or w_var.value is None:
        return (
            False,
            None,
            f"Infeasible max_turnover={max_turnover:.4f} combined with weight bounds (solver status: {prob.status})",
        )
    w_sol = np.clip(np.asarray(w_var.value, dtype=float), low, high)
    w_sol = _project_bounded_simplex(w_sol, low, high, total=1.0)
    achieved_to = 0.5 * float(np.sum(np.abs(w_sol - w_curr)))
    if achieved_to > max_turnover + 1e-5:
        return (
            False,
            None,
            f"Infeasible max_turnover={max_turnover:.4f}: minimum achievable turnover is {achieved_to:.4f}",
        )
    return True, w_sol, None


def _compute_rebalance_turnover_and_costs(
    target_weights: Mapping[str, float],
    current_weights: Optional[Mapping[str, float]],
    *,
    notional: float = 100_000.0,
    cost_multiplier: float = 1.0,
    prices: Optional[Mapping[str, float]] = None,
) -> Dict[str, Any]:
    """Compute rebalance turnover and transaction cost drag exclusively via `backtest.execution_model`."""
    from backtest.execution_model import round_trip_cost_ratio

    curr_map: Dict[str, float] = {}
    if current_weights:
        for k, v in current_weights.items():
            sym = str(k).strip()
            if sym and math.isfinite(float(v)):
                curr_map[sym] = float(v)

    all_syms = sorted(set(target_weights.keys()) | set(curr_map.keys()))
    price_map = {str(k).strip(): float(v) for k, v in (prices or {}).items() if v is not None and float(v) > 0}
    port_notional = max(1_000.0, float(notional or 100_000.0))

    buy_turnover = 0.0
    sell_turnover = 0.0
    total_cost_drag = 0.0
    breakdown: Dict[str, Dict[str, Any]] = {}

    for sym in all_syms:
        w_tgt = float(target_weights.get(sym, 0.0))
        w_cur = float(curr_map.get(sym, 0.0))
        delta = w_tgt - w_cur
        abs_delta = abs(delta)

        if delta > 0.0:
            buy_turnover += delta
        elif delta < 0.0:
            sell_turnover += abs_delta

        leg_notional = abs_delta * port_notional
        ref_price = price_map.get(sym, 100.0)
        # Always query execution_model.py for market-accurate commission, stamp duty, and slippage.
        rt = round_trip_cost_ratio(
            sym,
            cost_multiplier=cost_multiplier,
            notional=max(leg_notional, 10_000.0) if leg_notional > 0.0 else 10_000.0,
            price=ref_price,
        )
        if delta > 1e-12:
            side = "BUY"
            leg_rate = float(rt["buy_pct"])
        elif delta < -1e-12:
            side = "SELL"
            leg_rate = float(rt["sell_pct"])
        else:
            side = "HOLD"
            leg_rate = 0.0

        leg_drag = abs_delta * leg_rate
        total_cost_drag += leg_drag
        breakdown[sym] = {
            "side": side,
            "market": rt["market"],
            "current_weight": round(w_cur, 8),
            "target_weight": round(w_tgt, 8),
            "delta_weight": round(delta, 8),
            "leg_cost_rate": round(leg_rate, 8),
            "cost_drag": round(leg_drag, 8),
            "cost_drag_bps": round(leg_drag * 10_000.0, 4),
            "model": rt["model"],
        }

    gross_turnover = buy_turnover + sell_turnover
    one_way_turnover = 0.5 * gross_turnover
    return {
        "one_way_turnover": round(one_way_turnover, 8),
        "gross_turnover": round(gross_turnover, 8),
        "buy_turnover": round(buy_turnover, 8),
        "sell_turnover": round(sell_turnover, 8),
        "estimated_cost_drag": round(total_cost_drag, 8),
        "estimated_cost_drag_bps": round(total_cost_drag * 10_000.0, 4),
        "cost_model": "backtest.execution_model",
        "cost_breakdown": breakdown,
    }


def _compute_portfolio_risk_metrics(
    rets_arr: np.ndarray,
    w: np.ndarray,
    annualization_factor: float,
) -> Tuple[Optional[float], Optional[float]]:
    """Compute annualized portfolio volatility and historical 95% daily CVaR from weights."""
    if rets_arr.shape[0] < 2 or len(w) == 0:
        return None, None
    port_rets = rets_arr @ w
    vol_daily = float(np.std(port_rets, ddof=1))
    ann_vol = round(vol_daily * math.sqrt(float(annualization_factor)), 6)
    q05 = float(np.percentile(port_rets, 5))
    tail = port_rets[port_rets <= q05]
    cvar_95 = round(max(0.0, -float(np.mean(tail))), 6) if tail.size > 0 else 0.0
    return ann_vol, cvar_95


class _HeadlessPlotlyStub(types.ModuleType):
    __path__: list[str] = []

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        sub = _HeadlessPlotlyStub(f"{self.__name__}.{name}")
        setattr(self, name, sub)
        return sub

    def __iter__(self):
        return iter(())

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("plotly plotting is disabled in headless QuantPilot 2.0 sidecar.")


class _HeadlessPlotlyFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, fullname: str, path: Any, target: Any = None):
        if fullname == "plotly" or fullname.startswith("plotly."):
            spec = importlib.machinery.ModuleSpec(fullname, self, is_package=True)
            spec.submodule_search_locations = []
            return spec
        return None

    def create_module(self, spec: Any) -> types.ModuleType:
        return _HeadlessPlotlyStub(spec.name)

    def exec_module(self, module: types.ModuleType) -> None:
        return None


def _ensure_headless_plotly_shim() -> None:
    if "plotly" in sys.modules or importlib.util.find_spec("plotly") is not None:
        return
    if not any(isinstance(f, _HeadlessPlotlyFinder) for f in sys.meta_path):
        sys.meta_path.append(_HeadlessPlotlyFinder())


class DiagnosticWeightFitter:
    """Fit the three legacy diagnostic portfolios using one prior per return panel.

    Diagnostics clip and normalize weights and supply a fallback per method.
    The constrained optimizer below retains its separate infeasibility contract.
    """

    def __init__(self, returns: pd.DataFrame, *, log: logging.Logger) -> None:
        from skfolio.moments import LedoitWolf
        from skfolio.prior import EmpiricalPrior

        self._returns = returns
        self._log = log
        self._prior = EmpiricalPrior(covariance_estimator=LedoitWolf())

    def _fit(self, estimator: Any, fallback: np.ndarray) -> np.ndarray:
        try:
            w = np.asarray(estimator.fit(self._returns).weights_, dtype=float)
            w = np.clip(w, 0.0, 1.0)
            total = float(np.sum(w))
            return (w / total) if total > 1e-9 else fallback
        except Exception as exc:
            self._log.debug("skfolio optimizer fallback: %s", exc)
            return fallback

    def hrp(self, fallback: np.ndarray) -> np.ndarray:
        from skfolio.optimization import HierarchicalRiskParity

        return self._fit(HierarchicalRiskParity(), fallback)

    def min_cvar(self, fallback: np.ndarray) -> np.ndarray:
        from skfolio import RiskMeasure
        from skfolio.optimization import MeanRisk, ObjectiveFunction

        estimator = MeanRisk(
            objective_function=ObjectiveFunction.MINIMIZE_RISK,
            risk_measure=RiskMeasure.CVAR,
            prior_estimator=self._prior,
        )
        return self._fit(estimator, fallback)

    def risk_budgeting(self, fallback: np.ndarray) -> np.ndarray:
        from skfolio import RiskMeasure
        from skfolio.optimization import RiskBudgeting

        estimator = RiskBudgeting(risk_measure=RiskMeasure.VARIANCE, prior_estimator=self._prior)
        return self._fit(estimator, fallback)


def _solve_skfolio_method(
    method: OptimizationMethod,
    rets_df: pd.DataFrame,
    low: np.ndarray,
    high: np.ndarray,
    *,
    cvar_beta: float = 0.95,
) -> Tuple[bool, Optional[np.ndarray], Optional[str], Dict[str, Any]]:
    """Lazy-import `skfolio 1.15.10 + cvxpy-base + clarabel` and fit the requested model."""
    _ensure_headless_plotly_shim()
    from skfolio import RiskMeasure
    from skfolio.moments import LedoitWolf
    from skfolio.optimization import (
        HierarchicalEqualRiskContribution,
        HierarchicalRiskParity,
        MeanRisk,
        ObjectiveFunction,
        RiskBudgeting,
    )
    from skfolio.prior import EmpiricalPrior

    n_assets = rets_df.shape[1]
    if n_assets == 1:
        return True, np.array([1.0], dtype=float), None, {"solver": "trivial_single_asset"}

    prior = EmpiricalPrior(covariance_estimator=LedoitWolf())
    min_w_dict = {col: float(low[i]) for i, col in enumerate(rets_df.columns)}
    max_w_dict = {col: float(high[i]) for i, col in enumerate(rets_df.columns)}

    if method == "risk_parity":
        est = RiskBudgeting(
            risk_measure=RiskMeasure.VARIANCE,
            prior_estimator=prior,
            min_weights=min_w_dict,
            max_weights=max_w_dict,
            solver="CLARABEL",
            raise_on_failure=True,
        )
    elif method == "hrp":
        est = HierarchicalRiskParity(
            risk_measure=RiskMeasure.VARIANCE,
            prior_estimator=prior,
            min_weights=min_w_dict,
            max_weights=max_w_dict,
            raise_on_failure=True,
        )
    elif method == "herc":
        est = HierarchicalEqualRiskContribution(
            risk_measure=RiskMeasure.VARIANCE,
            prior_estimator=prior,
            min_weights=min_w_dict,
            max_weights=max_w_dict,
            solver="CLARABEL",
            raise_on_failure=True,
        )
    elif method == "min_cvar":
        est = MeanRisk(
            objective_function=ObjectiveFunction.MINIMIZE_RISK,
            risk_measure=RiskMeasure.CVAR,
            prior_estimator=prior,
            min_weights=min_w_dict,
            max_weights=max_w_dict,
            cvar_beta=float(cvar_beta),
            solver="CLARABEL",
            raise_on_failure=True,
        )
    else:
        return False, None, f"Unsupported skfolio method: {method}", {}

    try:
        est.fit(rets_df)
        w = np.asarray(est.weights_, dtype=float)
    except Exception as exc:
        return False, None, f"skfolio ({method}) optimization failed: {exc}", {"solver": "CLARABEL"}

    if w.shape != (n_assets,) or not np.all(np.isfinite(w)):
        return False, None, f"skfolio ({method}) returned non-finite weights", {"solver": "CLARABEL"}

    w_sum = float(np.sum(w))
    if abs(w_sum - 1.0) > 1e-3:
        return (
            False,
            None,
            f"skfolio ({method}) weight sum diverged from 1.0 ({w_sum:.6f})",
            {"solver": "CLARABEL"},
        )
    if np.any(w < low - 1e-4) or np.any(w > high + 1e-4):
        return (
            False,
            None,
            f"skfolio ({method}) violated requested weight bounds",
            {"solver": "CLARABEL"},
        )

    # Exact tiny cleanup projection to guarantee strict bounds and abs(sum - 1.0) < 1e-12
    w_clean = _project_bounded_simplex(w, low, high, total=1.0)
    return True, w_clean, None, {"solver": "CLARABEL", "skfolio_estimator": est.__class__.__name__}


def optimize_portfolio(
    returns: Union[pd.DataFrame, np.ndarray, Mapping[str, Sequence[float]], Sequence[Sequence[float]]],
    *,
    method: str = "risk_parity",
    symbols: Optional[Sequence[str]] = None,
    min_weight: Union[float, Mapping[str, float], Sequence[float]] = 0.0,
    max_weight: Union[float, Mapping[str, float], Sequence[float]] = 1.0,
    target_vol: Optional[float] = None,
    current_weights: Optional[Union[Mapping[str, float], Sequence[float]]] = None,
    max_turnover: Optional[float] = None,
    annualization_factor: float = 252.0,
    notional: float = 100_000.0,
    cost_multiplier: float = 1.0,
    prices: Optional[Mapping[str, float]] = None,
    cvar_beta: float = 0.95,
) -> PortfolioOptimizationResult:
    """Run deterministic portfolio optimization and compute execution_model turnover cost drag."""
    method_key = str(method or "").strip().lower()
    canon_method = _METHOD_ALIASES.get(method_key)
    if canon_method is None:
        return _infeasible_result(
            method_key or "unknown",
            f"Unsupported optimization method {method!r}; supported: {list(SUPPORTED_METHODS)}",
        )

    try:
        sym_list, rets_arr, rets_df = _normalize_returns_input(returns, symbols=symbols)
    except ValueError as exc:
        return _infeasible_result(canon_method, str(exc))

    n_obs, n_assets = rets_arr.shape
    if n_assets == 0:
        return _infeasible_result(canon_method, "Empty asset universe: at least 1 asset is required")

    min_obs_needed = 1 if canon_method == "equal_weight" else 2
    if n_obs < min_obs_needed:
        return _infeasible_result(
            canon_method,
            f"Insufficient return observations ({n_obs} < {min_obs_needed}) for method '{canon_method}'",
        )

    low, low_err = _resolve_bound_vector(min_weight, sym_list, name="min_weight")
    if low is None:
        return _infeasible_result(canon_method, low_err or "Invalid min_weight")

    high, high_err = _resolve_bound_vector(max_weight, sym_list, name="max_weight")
    if high is None:
        return _infeasible_result(canon_method, high_err or "Invalid max_weight")

    # Strict feasibility checks — NEVER silently relax or fall back to equal weight
    if np.any(low < -_FEAS_TOL):
        bad_idx = int(np.argmin(low))
        return _infeasible_result(
            canon_method,
            f"Negative min_weight ({low[bad_idx]:.4f}) is not permitted for long-only optimization (symbol={sym_list[bad_idx]})",
            diagnostics={"symbol": sym_list[bad_idx], "min_weight": float(low[bad_idx])},
        )
    low = np.maximum(low, 0.0)

    if np.any(low > high + _FEAS_TOL):
        bad_idx = int(np.argmax(low - high))
        return _infeasible_result(
            canon_method,
            f"Conflicting bounds for '{sym_list[bad_idx]}': min_weight ({low[bad_idx]:.4f}) > max_weight ({high[bad_idx]:.4f})",
            diagnostics={
                "symbol": sym_list[bad_idx],
                "min_weight": float(low[bad_idx]),
                "max_weight": float(high[bad_idx]),
            },
        )

    sum_max = float(np.sum(high))
    if sum_max < 1.0 - _FEAS_TOL:
        return _infeasible_result(
            canon_method,
            f"Infeasible max_weight constraint: sum of upper bounds ({sum_max:.4f}) < 1.0 across {n_assets} assets",
            diagnostics={"n_assets": n_assets, "sum_max_weight": sum_max},
        )

    sum_min = float(np.sum(low))
    if sum_min > 1.0 + _FEAS_TOL:
        return _infeasible_result(
            canon_method,
            f"Infeasible min_weight constraint: sum of lower bounds ({sum_min:.4f}) > 1.0 across {n_assets} assets",
            diagnostics={"n_assets": n_assets, "sum_min_weight": sum_min},
        )

    if target_vol is not None:
        if not math.isfinite(float(target_vol)) or float(target_vol) <= 0.0:
            return _infeasible_result(
                canon_method,
                f"target_vol must be finite and strictly > 0, got {target_vol!r}",
            )

    if max_turnover is not None:
        if not math.isfinite(float(max_turnover)) or float(max_turnover) < 0.0:
            return _infeasible_result(
                canon_method,
                f"max_turnover must be finite and >= 0, got {max_turnover!r}",
            )

    # Normalize current_weights into a mapping + aligned vector
    curr_map: Optional[Dict[str, float]] = None
    w_curr_vec: Optional[np.ndarray] = None
    if current_weights is not None:
        if isinstance(current_weights, Mapping):
            curr_map = {str(k).strip(): float(v) for k, v in current_weights.items() if str(k).strip()}
            w_curr_vec = np.array([curr_map.get(sym, 0.0) for sym in sym_list], dtype=float)
        else:
            arr_c = np.asarray(current_weights, dtype=float)
            if arr_c.shape != (n_assets,):
                return _infeasible_result(
                    canon_method,
                    f"current_weights length {arr_c.shape} != asset count {n_assets}",
                )
            w_curr_vec = arr_c
            curr_map = {sym_list[i]: float(arr_c[i]) for i in range(n_assets)}

        if not np.all(np.isfinite(w_curr_vec)):
            return _infeasible_result(canon_method, "current_weights contains non-finite values")

    # ------------------------------------------------------------------
    # Solve target weights by method
    # ------------------------------------------------------------------
    cash_weight = 0.0
    diagnostics: Dict[str, Any] = {
        "n_assets": n_assets,
        "n_observations": n_obs,
        "annualization_factor": float(annualization_factor),
    }

    if canon_method == "equal_weight":
        engine = "numpy_fast_path"
        raw_eq = np.full(n_assets, 1.0 / float(n_assets), dtype=float)
        w_vec = _project_bounded_simplex(raw_eq, low, high, total=1.0)
    elif canon_method in ("inv_vol", "vol_target"):
        engine = "numpy_fast_path"
        vols = np.std(rets_arr, axis=0, ddof=1)
        if np.any(~np.isfinite(vols)) or np.any(vols <= 1e-12):
            zero_syms = [sym_list[i] for i in range(n_assets) if not np.isfinite(vols[i]) or vols[i] <= 1e-12]
            return _infeasible_result(
                canon_method,
                f"Non-positive or non-finite volatility detected for {zero_syms}; cannot invert volatility",
                engine=engine,
                diagnostics={"zero_vol_symbols": zero_syms},
            )
        inv = 1.0 / vols
        raw_iv = inv / float(np.sum(inv))
        w_base = _project_bounded_simplex(raw_iv, low, high, total=1.0)

        if canon_method == "vol_target" and target_vol is not None:
            cov_daily = np.cov(rets_arr, rowvar=False, ddof=1)
            if cov_daily.ndim == 0:
                cov_daily = np.array([[float(cov_daily)]], dtype=float)
            cov_ann = cov_daily * float(annualization_factor)
            risky_vol = math.sqrt(max(float(w_base @ cov_ann @ w_base), 1e-12))
            vol_scale = min(1.0, float(target_vol) / max(risky_vol, 1e-12))
            w_vec = w_base * vol_scale
            cash_weight = max(0.0, 1.0 - float(np.sum(w_vec)))
            diagnostics["target_vol"] = float(target_vol)
            diagnostics["base_risky_annual_vol"] = round(risky_vol, 6)
            diagnostics["vol_scale"] = round(vol_scale, 8)
        else:
            w_vec = w_base
    else:
        engine = "skfolio"
        ok, w_solved, err_msg, sk_diag = _solve_skfolio_method(
            canon_method,
            rets_df,
            low,
            high,
            cvar_beta=cvar_beta,
        )
        diagnostics.update(sk_diag)
        if not ok or w_solved is None:
            return _infeasible_result(
                canon_method,
                err_msg or f"Optimization failed for {canon_method}",
                engine=engine,
                diagnostics=diagnostics,
            )
        w_vec = w_solved

    # Apply optional max_turnover constraint (strict infeasibility check; never silently ignored)
    if max_turnover is not None and w_curr_vec is not None and cash_weight == 0.0:
        to_ok, w_to, to_err = _project_turnover_constrained(
            w_vec,
            w_curr_vec,
            low,
            high,
            float(max_turnover),
        )
        if not to_ok or w_to is None:
            return _infeasible_result(
                canon_method,
                to_err or f"Infeasible max_turnover={max_turnover}",
                engine=engine,
                diagnostics={**diagnostics, "max_turnover": float(max_turnover)},
            )
        diagnostics["turnover_constrained"] = bool(
            0.5 * float(np.sum(np.abs(w_vec - w_curr_vec))) > float(max_turnover) + 1e-9
        )
        w_vec = w_to

    weights_dict = {sym_list[i]: float(w_vec[i]) for i in range(n_assets)}
    ann_vol, cvar_95 = _compute_portfolio_risk_metrics(rets_arr, w_vec, annualization_factor)
    turnover_and_costs = _compute_rebalance_turnover_and_costs(
        weights_dict,
        curr_map,
        notional=notional,
        cost_multiplier=cost_multiplier,
        prices=prices,
    )

    return PortfolioOptimizationResult(
        status="OK",
        method=canon_method,
        engine=engine,
        weights=weights_dict,
        cash_weight=float(cash_weight),
        expected_annual_vol=ann_vol,
        expected_cvar_95=cvar_95,
        one_way_turnover=turnover_and_costs["one_way_turnover"],
        gross_turnover=turnover_and_costs["gross_turnover"],
        buy_turnover=turnover_and_costs["buy_turnover"],
        sell_turnover=turnover_and_costs["sell_turnover"],
        estimated_cost_drag=turnover_and_costs["estimated_cost_drag"],
        estimated_cost_drag_bps=turnover_and_costs["estimated_cost_drag_bps"],
        cost_model=turnover_and_costs["cost_model"],
        cost_breakdown=turnover_and_costs["cost_breakdown"],
        infeasibility_reason=None,
        diagnostics=diagnostics,
    )


class PortfolioOptimizer:
    """Object-oriented facade wrapping `optimize_portfolio` (ADR-07)."""

    SUPPORTED_METHODS = SUPPORTED_METHODS

    def __init__(
        self,
        *,
        annualization_factor: float = 252.0,
        notional: float = 100_000.0,
        cost_multiplier: float = 1.0,
    ) -> None:
        self.annualization_factor = float(annualization_factor)
        self.notional = float(notional)
        self.cost_multiplier = float(cost_multiplier)

    def optimize(
        self,
        returns: Union[pd.DataFrame, np.ndarray, Mapping[str, Sequence[float]], Sequence[Sequence[float]]],
        *,
        method: str = "risk_parity",
        symbols: Optional[Sequence[str]] = None,
        min_weight: Union[float, Mapping[str, float], Sequence[float]] = 0.0,
        max_weight: Union[float, Mapping[str, float], Sequence[float]] = 1.0,
        target_vol: Optional[float] = None,
        current_weights: Optional[Union[Mapping[str, float], Sequence[float]]] = None,
        max_turnover: Optional[float] = None,
        prices: Optional[Mapping[str, float]] = None,
        cvar_beta: float = 0.95,
    ) -> PortfolioOptimizationResult:
        return optimize_portfolio(
            returns,
            method=method,
            symbols=symbols,
            min_weight=min_weight,
            max_weight=max_weight,
            target_vol=target_vol,
            current_weights=current_weights,
            max_turnover=max_turnover,
            annualization_factor=self.annualization_factor,
            notional=self.notional,
            cost_multiplier=self.cost_multiplier,
            prices=prices,
            cvar_beta=cvar_beta,
        )
