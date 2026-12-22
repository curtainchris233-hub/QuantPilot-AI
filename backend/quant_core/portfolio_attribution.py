"""Fama–MacBeth (1973) two-pass regressions on explicitly aligned return matrices."""

import numpy as np

from ._analytics import nullable, number


def _betas(assets, factors):
    """Simultaneous time-series fits, one column per asset, with intercepts."""
    design = np.column_stack((np.ones(len(factors)), factors))
    coeff, _, rank, _ = np.linalg.lstsq(design, assets, rcond=None)
    return coeff[1:].T if rank == design.shape[1] else None


def _premia_t_stats(gammas, lag):
    """Bartlett HAC diagonal with T/(T-1) finite sample correction, including lag zero."""
    t = len(gammas)
    means = gammas.mean(axis=0)
    deviations = gammas - means
    sums = (deviations**2).sum(axis=0)
    for j in range(1, lag + 1):
        sums += 2 * (1 - j / (lag + 1)) * (deviations[j:] * deviations[:-j]).sum(axis=0)
    se = np.sqrt(np.maximum(sums, 0) / (t * (t - 1)))
    tolerance = np.finfo(float).eps * np.max(np.abs(gammas), axis=0) * t
    return means, np.divide(means, se, out=np.full_like(means, np.nan), where=se > tolerance)


def compute_fama_macbeth(asset_returns, factor_returns, *, window=None, newey_west_lag=0) -> dict:
    """Rows are periods, columns are assets or factors. Input returns must share units.

    Full-sample betas are descriptive only. Rolling fits for period t use [t-window, t).
    Require a balanced panel, full rank and at least 12 second-pass observations.
    """
    assets = np.asarray(asset_returns, dtype=float)
    factors = np.asarray(factor_returns, dtype=float)
    if factors.ndim == 1:
        factors = factors[:, None]
    result = dict(
        status="insufficient_data",
        reason="invalid_panel",
        periods=0,
        window=window,
        newey_west_lag=newey_west_lag,
        betas=None,
        gammas=None,
        intercept=None,
        risk_premia=None,
        t_stats=None,
        mean_r_squared=None,
    )
    if assets.ndim != 2 or factors.ndim != 2 or len(assets) != len(factors):
        return result
    t, n = assets.shape
    k = factors.shape[1]
    start = window if window is not None else 0
    if k < 1 or n < k + 2:
        return {**result, "reason": "too_few_assets"}
    if t < k + 2 or t - start < 12 or (window is not None and window < k + 2):
        return {**result, "reason": "too_few_periods"}
    if newey_west_lag < 0 or newey_west_lag >= t - start:
        return {**result, "reason": "invalid_hac_lag"}
    if not (np.isfinite(assets).all() and np.isfinite(factors).all()):
        return {**result, "reason": "missing_returns"}

    # A fixed design can solve all second-pass dates in one least-squares call.
    coefficients, residuals = [], []
    periods = range(start, t) if window is not None else [0]
    for i in periods:
        sample = slice(i - start, i) if window is not None else slice(None)
        betas = _betas(assets[sample], factors[sample])
        if betas is None:
            return {**result, "reason": "singular_factors"}
        design = np.column_stack((np.ones(n), betas))
        target = assets[i : i + 1].T if window is not None else assets.T
        gamma, _, rank, _ = np.linalg.lstsq(design, target, rcond=None)
        if rank != k + 1:
            return {**result, "reason": "singular_exposures"}
        coefficients.append(gamma.T)
        residuals.append(((target - design @ gamma) ** 2).sum(axis=0))

    gammas = np.concatenate(coefficients)
    rss = np.concatenate(residuals)
    total = ((assets[start:] - assets[start:].mean(axis=1, keepdims=True)) ** 2).sum(axis=1)
    varying = np.ptp(assets[start:], axis=1) > 0
    r2 = 1 - rss[varying] / total[varying]
    premia, stats = _premia_t_stats(gammas[:, 1:], newey_west_lag)
    return dict(
        status="ok",
        reason=None,
        periods=len(gammas),
        window=window,
        newey_west_lag=newey_west_lag,
        betas=[nullable(row) for row in betas],
        gammas=[nullable(row) for row in gammas],
        intercept=number(gammas[:, 0].mean()),
        risk_premia=nullable(premia),
        t_stats=nullable(stats),
        mean_r_squared=number(r2.mean()) if len(r2) else None,
    )
