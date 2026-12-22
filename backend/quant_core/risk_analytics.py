"""Descriptive risk statistics for daily observations, in decimal return units."""

import math

import numpy as np
from scipy.special import ndtri

from ._analytics import nullable, number, prices, vector


def compute_tail_risk(returns, confidence=0.95) -> dict:
    """Left-tail loss quantiles (losses positive). ES integrates the empirical quantile
    including fractional mass at the boundary. Require at least one tail observation.
    """
    if not 0.5 < confidence < 1:
        raise ValueError("Confidence must be between 0.5 and 1")
    data = vector(returns)
    x = np.sort(data[np.isfinite(data)])
    n = len(x)
    mass = n * (1 - confidence)
    result = dict(
        status="insufficient_data",
        count=n,
        confidence=float(confidence),
        var=None,
        cvar=None,
        cornish_fisher_var=None,
        skewness=None,
        excess_kurtosis=None,
        jarque_bera=None,
        jarque_bera_p_value=None,
    )
    if n < 8 or mass < 1 - 1e-12:
        return result
    whole = int(mass)
    result.update(
        status="ok",
        var=number(-np.quantile(x, 1 - confidence)),
        cvar=number(-(x[:whole].sum() + (mass - whole) * x[whole]) / mass),
    )
    if x[0] == x[-1]:
        result["status"] = "constant_series"
        return result
    mean, sigma = x.mean(), x.std()
    if not np.isfinite(sigma) or sigma == 0:
        result["status"] = "degenerate"
        return result
    standardized = (x - mean) / sigma
    s = np.mean(standardized**3)
    k = np.mean(standardized**4) - 3
    z = ndtri(1 - confidence)
    adjusted = z + (z * z - 1) * s / 6 + (z**3 - 3 * z) * k / 24 - (2 * z**3 - 5 * z) * s * s / 36
    jb = n * (s * s + k * k / 4) / 6
    result.update(
        cornish_fisher_var=number(-(mean + adjusted * sigma)),
        skewness=number(s),
        excess_kurtosis=number(k),
        jarque_bera=number(jb),
        jarque_bera_p_value=number(np.exp(-jb / 2)),
    )
    return result


def compute_drawdown_analytics(equity_or_returns, *, input_kind="auto", top_n=5) -> dict:
    """Signed underwater fractions. Specify 'returns' for all-positive returns.
    Returns include the initial unit of capital at index 0. Durations count sessions.
    """
    data = vector(equity_or_returns)
    if input_kind == "auto":
        input_kind = "returns" if np.any(data < 0) else "equity"
    if input_kind not in ("returns", "equity") or top_n < 1:
        raise ValueError("Invalid drawdown parameters")
    result = dict(
        status="insufficient_data",
        max_drawdown=None,
        peak_index=None,
        trough_index=None,
        recovery_index=None,
        ulcer_index=None,
        underwater=[],
        episodes=[],
    )
    if input_kind == "returns":
        if not len(data) or not np.isfinite(data).all() or (data < -1).any():
            return result
        with np.errstate(over="ignore", invalid="ignore"):
            data = np.cumprod(np.r_[1.0, 1 + data])
    if len(data) < 2 or not np.isfinite(data).all() or data[0] <= 0 or (data < 0).any():
        return result
    dd = data / np.maximum.accumulate(data) - 1
    changes = np.diff(np.r_[False, dd < 0, False].astype(int))
    episodes = []
    for start, stop in zip(np.flatnonzero(changes == 1), np.flatnonzero(changes == -1)):
        peak = int(start - 1)
        trough = int(start + dd[start:stop].argmin())
        recovery = int(stop) if stop < len(dd) else None
        episodes.append(
            dict(
                peak_index=peak,
                trough_index=trough,
                recovery_index=recovery,
                depth=float(dd[trough]),
                duration=int(min(stop, len(dd) - 1)) - peak,
                recovery_days=recovery - trough if recovery is not None else None,
            )
        )
    episodes.sort(key=lambda item: item["depth"])
    if episodes:
        for field in ("peak_index", "trough_index", "recovery_index"):
            result[field] = episodes[0][field]
    result.update(
        status="ok",
        max_drawdown=float(dd.min()),
        underwater=dd.tolist(),
        ulcer_index=float(np.sqrt(np.mean(dd**2))),
        episodes=episodes[:top_n],
    )
    return result


def compute_rolling_beta(asset_returns, benchmark_returns, window=60) -> dict:
    """Trailing paired OLS with intercept. Alpha and tracking error annualize at 252.
    A gap invalidates a window. Downside fits require two distinct negative observations.
    """
    y, x = vector(asset_returns), vector(benchmark_returns)
    if len(x) != len(y) or window < 2:
        raise ValueError("Expected aligned returns and a window of at least two")
    keys = ("beta", "alpha_annualized", "r_squared", "correlation", "tracking_error", "downside_beta")
    result = dict(status="insufficient_data", window=int(window))
    if len(x) < window:
        return {**result, **{key: [None] * len(x) for key in keys}}
    x, y = (np.lib.stride_tricks.sliding_window_view(v, window) for v in (x, y))
    full = np.isfinite(x).all(axis=1) & np.isfinite(y).all(axis=1)
    mx, my = x.mean(axis=1), y.mean(axis=1)
    dx, dy = x - mx[:, None], y - my[:, None]
    xx, yy, xy = (np.sum(a * b, axis=1) for a, b in ((dx, dx), (dy, dy), (dx, dy)))
    varying = full & (np.ptp(x, axis=1) > 0)
    down = x < 0
    count = down.sum(axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        beta = np.where(varying, xy / xx, np.nan)
        corr = np.where(varying & (np.ptp(y, axis=1) > 0), np.clip(xy / np.sqrt(xx * yy), -1, 1), np.nan)
        dx = np.where(down, x - (np.where(down, x, 0).sum(axis=1) / count)[:, None], 0)
        dy = np.where(down, y - (np.where(down, y, 0).sum(axis=1) / count)[:, None], 0)
        distinct = np.max(x, where=down, initial=-np.inf, axis=1) > np.min(x, where=down, initial=np.inf, axis=1)
        downside = np.where(full & distinct, (dx * dy).sum(axis=1) / (dx * dx).sum(axis=1), np.nan)
    metrics = (beta, (my - beta * mx) * 252, corr**2, corr, (y - x).std(axis=1, ddof=1) * np.sqrt(252), downside)
    result.update({key: [None] * (window - 1) + nullable(values) for key, values in zip(keys, metrics)})
    result["status"] = "ok" if np.isfinite(beta[-1]) else "degenerate" if full[-1] else "insufficient_data"
    return result


def compute_effective_bets(cov_matrix, weights) -> dict:
    """Meucci PCA variance entropy. HHI uses absolute capital weights normalized by gross exposure."""
    cov, w = np.asarray(cov_matrix, dtype=float), vector(weights)
    result = dict(status="insufficient_data", enb=None, hhi=None, risk_shares=[])
    if not len(w) or cov.shape != (len(w), len(w)) or not np.isfinite(cov).all() or not np.isfinite(w).all():
        return result
    if not np.allclose(cov, cov.T, rtol=1e-10, atol=0) or not np.any(w):
        return result
    w = w / np.abs(w).sum()
    result["hhi"] = number(w @ w)
    eigenvalues, axes = np.linalg.eigh(cov)
    tolerance = np.max(np.abs(eigenvalues)) * len(w) * np.finfo(float).eps
    if eigenvalues.min() < -tolerance:
        result["status"] = "invalid_covariance"
        return result
    risk = np.where(eigenvalues > tolerance, eigenvalues, 0) * (axes.T @ w) ** 2
    if risk.sum() <= 0 or not np.isfinite(risk.sum()):
        return result
    shares = risk / risk.sum()
    positive = shares[shares > 0]
    result.update(status="ok", enb=number(np.exp(-positive @ np.log(positive))), risk_shares=nullable(shares))
    return result


def compute_amihud_liquidity(closes, volumes, window=20) -> dict:
    """Amihud |simple return| / same-day traded value, raw and per million quote units."""
    c, v = prices(closes), prices(volumes)
    if len(c) != len(v) or window < 1:
        raise ValueError("Expected aligned prices and volumes and a positive window")
    result = dict(status="insufficient_data", window=int(window), count=0, illiquidity=None, per_million=None)
    if len(c) <= window:
        return result
    with np.errstate(over="ignore", divide="ignore", invalid="ignore"):
        value = c[-window:] * v[-window:]
        ratios = np.abs(c[-window:] / c[-window - 1 : -1] - 1) / value
    valid = ratios[np.isfinite(ratios) & np.isfinite(value)]
    if valid.size:
        result.update(
            status="ok", count=len(valid), illiquidity=number(valid.mean()), per_million=number(valid.mean() * 1e6)
        )
    return result


def compute_pairs_cointegration(series_a, series_b) -> dict:
    """Engle-Granger residual ADF without deterministic terms, BIC on a common sample.
    OU half-life uses the discrete AR(1) projection of the fitted spread.
    """
    y, x = vector(series_a), vector(series_b)
    result = dict(
        status="insufficient_data",
        hedge_ratio=None,
        intercept=None,
        spread=[],
        half_life=None,
        adf_t_stat=None,
        adf_lag=None,
        note="残差检验须用含截距的双变量 Engle-Granger 临界值，未计算 MacKinnon 显著性。",
    )
    if len(x) != len(y) or len(x) < 30 or not (np.isfinite(x).all() and np.isfinite(y).all()):
        return result
    design = np.column_stack((np.ones(len(x)), x))
    coef, _, rank, _ = np.linalg.lstsq(design, y, rcond=None)
    if rank < 2:
        return result
    spread = y - design @ coef
    result.update(hedge_ratio=number(coef[1]), intercept=number(coef[0]), spread=nullable(spread))
    if np.linalg.norm(spread) <= np.finfo(float).eps * len(x) * np.linalg.norm(y):
        result["status"] = "degenerate"
        return result
    lagged = spread[:-1] - spread[:-1].mean()
    if lagged @ lagged > 0:
        phi = (lagged @ spread[1:]) / (lagged @ lagged)
        if 0 < phi < 1:
            result["half_life"] = number(-math.log(2) / math.log(phi))
    delta = np.diff(spread)
    max_lag = min(8, len(delta) // 5)
    target = delta[max_lag:]
    factors = [spread[max_lag:-1]] + [delta[max_lag - i : -i] for i in range(1, max_lag + 1)]
    best_bic = math.inf
    for lag in range(max_lag + 1):
        regressors = np.column_stack(factors[: lag + 1])
        coeff, rss, rank, _ = np.linalg.lstsq(regressors, target, rcond=None)
        if rank != lag + 1 or not rss.size or rss[0] <= 0:
            continue
        n = len(target)
        bic = n * np.log(rss[0] / n) + rank * math.log(n)
        if bic < best_bic:
            best_bic = bic
            se = np.linalg.norm(np.linalg.pinv(regressors)[0]) * np.sqrt(rss[0] / (n - rank))
            result.update(status="ok", adf_lag=lag, adf_t_stat=number(coeff[0] / se) if se else None)
    return result
