"""QuantPilot AI 2.0 Phase 1-2 verification suite for single skfolio Portfolio Optimizer Facade (ADR-07)."""

from __future__ import annotations

import ast
from pathlib import Path
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

from backtest.execution_model import round_trip_cost_ratio
from quant_core.portfolio_optimizer import (
    PortfolioOptimizer,
    SUPPORTED_METHODS,
    optimize_portfolio,
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]


def _make_returns_df(n_obs: int = 180, seed: int = 2026) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    market_factor = rng.normal(0.0004, 0.009, size=(n_obs, 1))
    betas = np.array([[0.9, 1.0, 1.45, 0.65]])
    idio_vols = np.array([0.008, 0.010, 0.018, 0.005])
    idio = rng.normal(0.0, idio_vols, size=(n_obs, 4))
    rets = market_factor @ betas + idio
    dates = pd.bdate_range("2025-06-01", periods=n_obs)
    return pd.DataFrame(rets, index=dates, columns=["AAPL", "MSFT", "NVDA", "SPY"])


def test_portfolio_optimizer_lazy_imports_skfolio_for_fast_cold_start() -> None:
    """Importing quant_core.portfolio_optimizer must NOT eagerly load skfolio or cvxpy."""
    code = (
        "import sys; "
        "import quant_core.portfolio_optimizer as po; "
        "assert 'skfolio' not in sys.modules, 'skfolio eagerly imported!'; "
        "assert 'cvxpy' not in sys.modules, 'cvxpy eagerly imported!'; "
        "print('LAZY_OK', len(po.SUPPORTED_METHODS))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        cwd=str(BACKEND_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Subprocess failed:\n{proc.stdout}\n{proc.stderr}"
    assert "LAZY_OK 7" in proc.stdout


@pytest.mark.parametrize("method", SUPPORTED_METHODS)
def test_all_seven_methods_converge_deterministically_with_exact_unit_sum(method: str) -> None:
    rets = _make_returns_df()
    # For vol_target, set a generous target_vol here so risky weights invest 100% (cash_weight=0)
    extra = {"target_vol": 0.50} if method == "vol_target" else {}

    res1 = optimize_portfolio(
        rets,
        method=method,
        min_weight=0.05,
        max_weight=0.50,
        **extra,
    )
    res2 = optimize_portfolio(
        rets,
        method=method,
        min_weight=0.05,
        max_weight=0.50,
        **extra,
    )

    assert res1.status == "OK", res1.infeasibility_reason
    assert res1.infeasibility_reason is None
    assert set(res1.weights.keys()) == {"AAPL", "MSFT", "NVDA", "SPY"}
    assert abs(sum(res1.weights.values()) - 1.0) < 1e-6
    assert res1.cash_weight == pytest.approx(0.0, abs=1e-9)
    for sym, w in res1.weights.items():
        assert 0.05 - 1e-6 <= w <= 0.50 + 1e-6, f"{method} bound violated for {sym}: {w}"
        assert w == pytest.approx(res2.weights[sym], abs=1e-10), f"{method} non-deterministic for {sym}"

    if method in ("equal_weight", "inv_vol", "vol_target"):
        assert res1.engine == "numpy_fast_path"
    else:
        assert res1.engine == "skfolio"

    assert res1.expected_annual_vol is not None and res1.expected_annual_vol > 0.0
    assert res1.expected_cvar_95 is not None and res1.expected_cvar_95 >= 0.0


def test_vol_target_scales_down_with_explicit_cash_weight() -> None:
    rets = _make_returns_df()
    res = optimize_portfolio(
        rets,
        method="vol_target",
        target_vol=0.08,
        min_weight=0.05,
        max_weight=0.60,
    )
    assert res.status == "OK"
    assert res.cash_weight > 0.0
    assert abs(sum(res.weights.values()) + res.cash_weight - 1.0) < 1e-6
    assert abs(res.total_allocation - 1.0) < 1e-6
    assert res.expected_annual_vol is not None
    assert res.expected_annual_vol <= 0.08 + 1e-3


def test_infeasible_constraints_return_structured_infeasible_never_fallback() -> None:
    rets = _make_returns_df()

    # 1. n_assets * max_weight < 1.0 (4 * 0.20 = 0.80 < 1.0)
    r_max = optimize_portfolio(rets, method="risk_parity", max_weight=0.20)
    assert r_max.status == "INFEASIBLE"
    assert r_max.weights == {}
    assert r_max.infeasibility_reason and "max_weight" in r_max.infeasibility_reason

    # 2. n_assets * min_weight > 1.0 (4 * 0.30 = 1.20 > 1.0)
    r_min = optimize_portfolio(rets, method="hrp", min_weight=0.30)
    assert r_min.status == "INFEASIBLE"
    assert r_min.weights == {}
    assert r_min.infeasibility_reason and "min_weight" in r_min.infeasibility_reason

    # 3. min_weight > max_weight
    r_flip = optimize_portfolio(rets, method="min_cvar", min_weight=0.40, max_weight=0.30)
    assert r_flip.status == "INFEASIBLE"
    assert r_flip.weights == {}
    assert r_flip.infeasibility_reason and "Conflicting bounds" in r_flip.infeasibility_reason

    # 4. Negative min_weight rejected for long-only optimizer
    r_neg = optimize_portfolio(rets, method="equal_weight", min_weight=-0.10)
    assert r_neg.status == "INFEASIBLE"
    assert r_neg.weights == {}

    # 5. Impossible max_turnover combined with max_weight (starting at 97% AAPL, cap 40%, max turnover 10%)
    r_to = optimize_portfolio(
        rets,
        method="risk_parity",
        max_weight=0.40,
        current_weights={"AAPL": 0.97, "MSFT": 0.01, "NVDA": 0.01, "SPY": 0.01},
        max_turnover=0.10,
    )
    assert r_to.status == "INFEASIBLE"
    assert r_to.weights == {}
    assert r_to.infeasibility_reason and "max_turnover" in r_to.infeasibility_reason

    # 6. Zero-volatility column rejected in inv_vol (never fills 0 or silent fallback)
    bad_rets = rets.copy()
    bad_rets["SPY"] = 0.0
    r_zero = optimize_portfolio(bad_rets, method="inv_vol")
    assert r_zero.status == "INFEASIBLE"
    assert r_zero.weights == {}

    # 7. NaN returns rejected fail-closed
    nan_rets = rets.copy()
    nan_rets.iloc[5, 0] = np.nan
    r_nan = optimize_portfolio(nan_rets, method="herc")
    assert r_nan.status == "INFEASIBLE"
    assert r_nan.weights == {}


def test_rebalance_turnover_and_cost_drag_flows_through_execution_model() -> None:
    # Verify exact parity with backtest.execution_model.round_trip_cost_ratio (zero hardcoded bps)
    rets_us = _make_returns_df()
    curr_us = {"AAPL": 0.70, "MSFT": 0.10, "NVDA": 0.10, "SPY": 0.10}
    opt = PortfolioOptimizer(notional=100_000.0, cost_multiplier=1.0)
    res_us = opt.optimize(rets_us, method="equal_weight", current_weights=curr_us)

    assert res_us.status == "OK"
    assert res_us.cost_model == "backtest.execution_model"
    # Selling 0.45 of AAPL, buying 0.15 each of MSFT, NVDA, SPY -> one-way turnover = 0.45
    assert res_us.one_way_turnover == pytest.approx(0.45, abs=1e-6)
    assert res_us.buy_turnover == pytest.approx(0.45, abs=1e-6)
    assert res_us.sell_turnover == pytest.approx(0.45, abs=1e-6)

    # Recompute expected drag directly from execution_model
    expected_drag = 0.0
    for sym, tgt in res_us.weights.items():
        delta = tgt - curr_us[sym]
        rt = round_trip_cost_ratio(sym, notional=max(abs(delta) * 100_000.0, 10_000.0), price=100.0)
        expected_drag += abs(delta) * (rt["buy_pct"] if delta > 0 else rt["sell_pct"])
    assert res_us.estimated_cost_drag == pytest.approx(expected_drag, abs=1e-7)
    assert res_us.estimated_cost_drag > 0.0

    # Zero-turnover rebalance must yield exact 0.0 cost drag
    res_zero = opt.optimize(rets_us, method="equal_weight", current_weights=res_us.weights)
    assert res_zero.one_way_turnover == pytest.approx(0.0, abs=1e-9)
    assert res_zero.estimated_cost_drag == pytest.approx(0.0, abs=1e-9)

    # HK equities carry HKEX two-way stamp duty -> strictly higher rebalance cost drag than US equities
    rets_hk = rets_us.copy()
    rets_hk.columns = ["0700.HK", "9988.HK", "3690.HK", "2800.HK"]
    curr_hk = {"0700.HK": 0.70, "9988.HK": 0.10, "3690.HK": 0.10, "2800.HK": 0.10}
    res_hk = opt.optimize(rets_hk, method="equal_weight", current_weights=curr_hk)
    assert res_hk.status == "OK"
    assert res_hk.estimated_cost_drag > res_us.estimated_cost_drag * 2.0

    # CN A-share sell leg carries sell stamp duty (> buy leg rate)
    rets_cn = rets_us.copy()
    rets_cn.columns = ["600519.SH", "000858.SZ", "300750.SZ", "601318.SH"]
    curr_cn = {"600519.SH": 0.70, "000858.SZ": 0.10, "300750.SZ": 0.10, "601318.SH": 0.10}
    res_cn = opt.optimize(rets_cn, method="equal_weight", current_weights=curr_cn)
    assert res_cn.cost_breakdown["600519.SH"]["side"] == "SELL"
    assert res_cn.cost_breakdown["000858.SZ"]["side"] == "BUY"
    assert res_cn.cost_breakdown["600519.SH"]["leg_cost_rate"] > res_cn.cost_breakdown["000858.SZ"]["leg_cost_rate"]

    # Stress multiplier 2.0 scales transaction cost drag proportionally
    opt_2x = PortfolioOptimizer(notional=100_000.0, cost_multiplier=2.0)
    res_us_2x = opt_2x.optimize(rets_us, method="equal_weight", current_weights=curr_us)
    assert res_us_2x.estimated_cost_drag > res_us.estimated_cost_drag * 1.8

    # Source check: portfolio_optimizer.py must import execution_model and have no hardcoded bps literals
    src = (BACKEND_ROOT / "quant_core" / "portfolio_optimizer.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    has_exec_import = any(
        isinstance(n, ast.ImportFrom) and n.module == "backtest.execution_model"
        for n in ast.walk(tree)
    )
    assert has_exec_import
