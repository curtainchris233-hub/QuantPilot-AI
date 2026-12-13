from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from quant_core.markets import (
    INTRADAY_INTERVALS,
    daily_periods_per_year_for,
    normalize_interval_token,
)
from services.risk_contract import (
    STATUS_AVAILABLE,
    STATUS_NOT_COMPUTABLE,
    TAIL_RISK_MIN_RETURNS,
    build_risk_contract,
    metric_contract,
    sample_status,
    tail_risk_metric_contracts,
)


def _finite_or_none(val: Any, digits: int = 2) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return round(f, digits) if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def compute_deflated_sharpe_ratio(
    returns: np.ndarray,
    *,
    observed_sharpe_annual: Optional[float] = None,
    n_trials: int = 1,
    trials_sharpe_std: Optional[float] = None,
    periods_per_year: int = 252,
    risk_free_rate: float = 0.04,
) -> Dict[str, Optional[float]]:
    """Compute Deflated Sharpe Ratio (`DSR`, Bailey & López de Prado, 2014).

    Adjusts the observed Sharpe ratio for:
    1. Non-Normal skewness (`gamma_3`) and kurtosis (`gamma_4`), AND
    2. Multiple testing selection bias across `n_trials` evaluated configurations (`SR_0`).

    Returns `{"dsr_prob": 0..1, "dsr_pct": 0..100, "expected_max_sr": float, "n_trials": int}`.
    """
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    n = len(r)
    trials = max(1, int(n_trials or 1))
    if n < 20:
        return {"dsr_prob": None, "dsr_pct": None, "expected_max_sr": None, "n_trials": trials}

    per_yr = max(12, int(periods_per_year or 252))
    daily_rf = (1.0 + float(risk_free_rate)) ** (1.0 / float(per_yr)) - 1.0
    ex = r - daily_rf
    sd = float(np.std(ex, ddof=1))
    if sd <= 1e-12:
        return {"dsr_prob": None, "dsr_pct": None, "expected_max_sr": None, "n_trials": trials}

    sr_bar = float(np.mean(ex) / sd)  # non-annualized per-bar Sharpe
    if observed_sharpe_annual is not None and math.isfinite(float(observed_sharpe_annual)):
        sr_bar = float(observed_sharpe_annual) / math.sqrt(float(per_yr))

    from scipy import stats as sp_stats

    skew = float(sp_stats.skew(ex, bias=False)) if n >= 8 else 0.0
    kurt = float(sp_stats.kurtosis(ex, fisher=False, bias=False)) if n >= 8 else 3.0  # Pearson kurtosis (Normal = 3)

    # Expected maximum per-bar Sharpe under the null across `trials` independent configurations
    if trials <= 1:
        sr0_bar = 0.0
    else:
        if trials_sharpe_std is not None and math.isfinite(float(trials_sharpe_std)) and float(trials_sharpe_std) > 0:
            sigma_sr_bar = float(trials_sharpe_std) / math.sqrt(float(per_yr))
        else:
            # Theoretical null variance of per-bar Sharpe ~ 1 / (n - 1)
            sigma_sr_bar = 1.0 / math.sqrt(max(1.0, float(n - 1)))
        euler_gamma = 0.5772156649015329
        z1 = float(sp_stats.norm.ppf(1.0 - 1.0 / float(trials)))
        z2 = float(sp_stats.norm.ppf(1.0 - 1.0 / (float(trials) * math.e)))
        sr0_bar = sigma_sr_bar * ((1.0 - euler_gamma) * z1 + euler_gamma * z2)

    denom_sq = 1.0 - skew * sr_bar + ((kurt - 1.0) / 4.0) * (sr_bar ** 2)
    denom = math.sqrt(max(1e-9, denom_sq))
    z_stat = ((sr_bar - sr0_bar) * math.sqrt(max(1.0, float(n - 1)))) / denom
    prob = float(sp_stats.norm.cdf(z_stat))
    return {
        "dsr_prob": round(prob, 4),
        "dsr_pct": round(prob * 100.0, 2),
        "expected_max_sr": round(sr0_bar * math.sqrt(float(per_yr)), 3),
        "n_trials": trials,
    }


def _omega_ratio(returns: np.ndarray, *, rf: float = 0.0, periods: int = 252) -> Optional[float]:
    """Exact Omega ratio matching `quantstats.stats.omega` without importing matplotlib."""
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < 2:
        return None
    rf_per = (1.0 + float(rf)) ** (1.0 / float(max(1, periods))) - 1.0 if periods > 1 else float(rf)
    ex = r - rf_per
    numer = float(np.sum(ex[ex > 0.0]))
    denom = float(-np.sum(ex[ex < 0.0]))
    if denom <= 1e-18:
        return None
    return _finite_or_none(numer / denom, 2)


def _tail_ratio(returns: np.ndarray, *, cutoff: float = 0.95) -> Optional[float]:
    """Exact 95/5 tail ratio matching `quantstats.stats.tail_ratio`."""
    r = np.asarray(returns, dtype=float)
    r = r[np.isfinite(r)]
    if len(r) < 2:
        return None
    upper = float(np.quantile(r, cutoff))
    lower = float(np.quantile(r, 1.0 - cutoff))
    if not (math.isfinite(upper) and math.isfinite(lower)) or abs(lower) <= 1e-18:
        return None
    return _finite_or_none(abs(upper / lower), 2)


def _information_ratio(returns: np.ndarray, benchmark: np.ndarray) -> Optional[float]:
    """Exact Information Ratio matching `quantstats.stats.information_ratio`."""
    diff = np.asarray(returns, dtype=float) - np.asarray(benchmark, dtype=float)
    diff = diff[np.isfinite(diff)]
    if len(diff) < 2:
        return None
    sd = float(np.std(diff, ddof=1))
    if sd <= 1e-18:
        return 0.0
    return _finite_or_none(float(np.mean(diff)) / sd, 2)


def _alpha_beta_greeks(
    returns: np.ndarray, benchmark: np.ndarray, *, periods: float = 252.0
) -> tuple[Optional[float], Optional[float]]:
    """Exact annualized Alpha & Beta matching `quantstats.stats.greeks`."""
    r = np.asarray(returns, dtype=float)
    b = np.asarray(benchmark, dtype=float)
    mask = np.isfinite(r) & np.isfinite(b)
    r, b = r[mask], b[mask]
    if len(r) < 2:
        return None, None
    cov = np.cov(r, b)
    if cov.shape != (2, 2) or float(cov[1, 1]) <= 1e-18:
        return None, None
    beta = float(cov[0, 1] / cov[1, 1])
    alpha_ann = (float(np.mean(r)) - beta * float(np.mean(b))) * float(periods)
    return _finite_or_none(beta, 2), _finite_or_none(alpha_ann * 100.0, 2)


def _hac_newey_west_tstat(excess_returns: np.ndarray) -> tuple[Optional[float], Optional[float]]:
    """Newey-West HAC autocorrelation-robust t-statistic & two-sided p-value on `E[excess_returns] = 0`."""
    x = np.asarray(excess_returns, dtype=float)
    x = x[np.isfinite(x)]
    n = len(x)
    if n < 15:
        return None, None
    mu = float(np.mean(x))
    u = x - mu
    gamma_0 = float(np.dot(u, u)) / float(n)
    if gamma_0 <= 1e-18:
        return None, None
    max_lag = max(1, min(int(math.floor(4.0 * ((n / 100.0) ** (2.0 / 9.0)))), n // 4))
    lrv = gamma_0
    for lag in range(1, max_lag + 1):
        weight = 1.0 - (float(lag) / float(max_lag + 1))
        gamma_l = float(np.dot(u[lag:], u[:-lag])) / float(n)
        lrv += 2.0 * weight * gamma_l
    from scipy import stats as sp_stats

    if lrv <= 1e-18:
        t_res = sp_stats.ttest_1samp(x, popmean=0.0)
        return _finite_or_none(t_res.statistic, 2), _finite_or_none(t_res.pvalue, 4)
    se_mu = math.sqrt(lrv / float(n))
    t_stat = mu / se_mu
    p_val = float(2.0 * sp_stats.t.sf(abs(t_stat), df=max(1, n - 1)))
    return _finite_or_none(t_stat, 2), _finite_or_none(p_val, 4)


def compute_regime_split_metrics(
    equity_series: List[Dict[str, Any]],
    *,
    reference_closes: Optional[List[float]] = None,
    periods_per_year: int = 252,
    risk_free_rate: float = 0.04,
) -> Dict[str, Dict[str, Any]]:
    """Evaluate strategy net performance across Bull / Bear / Sideways & High-Vol / Low-Vol regimes.

    Regimes at return step `t` (`equity[t-1] -> equity[t]`) are classified strictly causally using
    trailing `<= t-1` reference asset/benchmark returns & realized volatility (zero look-ahead).
    """
    if len(equity_series) < 30:
        return {}
    eq = np.array([float(e["equity"]) for e in equity_series], dtype=float)
    strat_rets = np.diff(eq) / np.maximum(eq[:-1], 1e-9)
    n = len(strat_rets)

    if reference_closes is not None and len(reference_closes) == len(equity_series):
        ref = np.asarray(reference_closes, dtype=float)
    else:
        b_vals = [e.get("benchmark") for e in equity_series]
        if all(isinstance(v, (int, float)) and float(v) > 0 for v in b_vals):
            ref = np.asarray(b_vals, dtype=float)
        else:
            ref = eq

    ref_s = pd.Series(ref, dtype=float)
    ref_macro = ref_s.rolling(12, min_periods=3).mean()
    win = min(90, max(25, n // 5))
    ret_roll = ref_macro.pct_change(win).shift(1)  # strictly causal `< t` macro regime
    vol_roll = ref_s.pct_change().rolling(20, min_periods=10).std().shift(1) * math.sqrt(float(periods_per_year))
    vol_med = vol_roll.expanding(min_periods=20).median()

    per_yr = max(12, int(periods_per_year or 252))
    daily_rf = (1.0 + float(risk_free_rate)) ** (1.0 / float(per_yr)) - 1.0

    thresh = 0.05 if win >= 45 else 0.03
    rv_arr = ret_roll.to_numpy(dtype=np.float64)[1 : n + 1]
    vv_arr = vol_roll.to_numpy(dtype=np.float64)[1 : n + 1]
    vm_arr = vol_med.to_numpy(dtype=np.float64)[1 : n + 1]

    rv_valid = ~np.isnan(rv_arr)
    bull_mask = rv_valid & (rv_arr >= thresh)
    bear_mask = rv_valid & (rv_arr <= -thresh)
    sideways_mask = rv_valid & (~bull_mask) & (~bear_mask)

    vol_valid = (~np.isnan(vv_arr)) & (~np.isnan(vm_arr))
    high_vol_mask = vol_valid & (vv_arr >= vm_arr)
    low_vol_mask = vol_valid & (vv_arr < vm_arr)

    def _summarize(mask: np.ndarray) -> Dict[str, Any]:
        sub = strat_rets[mask]
        cnt = int(len(sub))
        if cnt < 5:
            return {"bars": cnt, "share_pct": round(cnt / max(1, n) * 100.0, 1), "total_return_pct": None, "sharpe_ratio": None, "max_drawdown_pct": None}
        comp = np.cumprod(1.0 + sub)
        tot_ret = (float(comp[-1]) - 1.0) * 100.0
        peaks = np.maximum.accumulate(np.insert(comp, 0, 1.0))
        dd = float(np.max((peaks - np.insert(comp, 0, 1.0)) / np.maximum(peaks, 1e-9))) * 100.0
        sd = float(np.std(sub, ddof=1)) if cnt > 1 else 0.0
        sr = float(((np.mean(sub - daily_rf)) / sd) * math.sqrt(float(per_yr))) if sd > 1e-9 else None
        return {
            "bars": cnt,
            "share_pct": round(cnt / max(1, n) * 100.0, 1),
            "total_return_pct": round(tot_ret, 2),
            "sharpe_ratio": round(sr, 2) if sr is not None else None,
            "max_drawdown_pct": round(dd, 2),
        }

    return {
        "BULL": _summarize(bull_mask),
        "BEAR": _summarize(bear_mask),
        "SIDEWAYS": _summarize(sideways_mask),
        "HIGH_VOL": _summarize(high_vol_mask),
        "LOW_VOL": _summarize(low_vol_mask),
    }


def _build_monthly_returns_matrix(dates: List[str], equities: np.ndarray) -> List[Dict[str, Any]]:
    """Build Year x Month return matrix (%) from equity curve dates without synthetic padding."""
    if len(dates) < 5 or len(equities) != len(dates):
        return []
    parsed = pd.to_datetime(dates, errors="coerce")
    valid_mask = ~parsed.isna()
    if int(valid_mask.sum()) < 5:
        return []

    s = pd.Series(equities[valid_mask], index=parsed[valid_mask]).sort_index()
    s = s[~s.index.duplicated(keep="last")]
    daily_ret = s.pct_change().dropna()
    if daily_ret.empty:
        return []

    idx_dt = daily_ret.index
    yrs = idx_dt.year.to_numpy(dtype=np.int64)
    mos = idx_dt.month.to_numpy(dtype=np.int64)
    r_vals = daily_ret.to_numpy(dtype=np.float64)

    by_year: Dict[int, Dict[int, float]] = {}
    n_r = len(r_vals)
    pos = 0
    while pos < n_r:
        yr_cur = int(yrs[pos])
        mo_cur = int(mos[pos])
        end_pos = pos + 1
        while end_pos < n_r and yrs[end_pos] == yr_cur and mos[end_pos] == mo_cur:
            end_pos += 1
        m_val = float(np.prod(1.0 + r_vals[pos:end_pos]) - 1.0)
        if math.isfinite(m_val):
            by_year.setdefault(yr_cur, {})[mo_cur] = round(m_val * 100.0, 2)
        pos = end_pos

    if not by_year:
        return []

    rows: List[Dict[str, Any]] = []
    for yr in sorted(by_year.keys()):
        months_map = by_year[yr]
        ytd_factor = 1.0
        for v in months_map.values():
            ytd_factor *= 1.0 + (v / 100.0)
        rows.append(
            {
                "year": yr,
                "months": {str(m): months_map.get(m) for m in range(1, 13)},
                "ytd_pct": round((ytd_factor - 1.0) * 100.0, 2),
            }
        )
    return rows


class BacktestMetricsCalculator:
    """
    Computes rigorous quantitative metrics powered by `quantstats` (Apache-2.0) and `scipy.stats`,
    with v4.1 fixes:
      * Exact per-leg fee & slippage summation (zero double-counting).
      * True target downside semi-deviation Sortino (`ddof=1` sample std).
      * Fixed `probabilistic_sharpe_ratio` annualized `rf` argument (eliminating double `/252` bug).
      * Newey-West HAC autocorrelation-robust `t-stat` & `p-value` against risk-free rate.
      * Deflated Sharpe Ratio (`DSR`) adjusting for skewness, kurtosis & `n_trials` multiple testing.
      * Multi-timeframe `periods_per_year` support (`252`, `365`, `60m`, `1wk`, `1mo`).
    """

    MIN_RETURNS_FOR_TAIL_RISK = TAIL_RISK_MIN_RETURNS

    @classmethod
    def calculate(
        cls,
        equity_series: List[Dict[str, Any]],
        trades: List[Dict[str, Any]],
        initial_capital: float,
        benchmark_returns: Optional[List[float]] = None,
        risk_free_rate: float = 0.04,
        benchmark_source: str = "NONE",
        benchmark_symbol: Optional[str] = None,
        periods_per_year: int = 252,
        n_trials: int = 1,
        trials_sharpe_std: Optional[float] = None,
        interval_label: Optional[str] = None,
        valuation_currency: Optional[str] = None,
        market_code: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not equity_series or len(equity_series) < 2:
            return cls._empty_metrics(
                initial_capital,
                benchmark_source,
                benchmark_symbol,
                periods_per_year=periods_per_year,
                risk_free_rate=risk_free_rate,
                interval_label=interval_label,
                valuation_currency=valuation_currency,
            )

        per_year = max(12, int(periods_per_year or 252))
        equities = np.array([float(e["equity"]) for e in equity_series], dtype=float)
        dates = [str(e.get("date") or "") for e in equity_series]

        final_equity = float(equities[-1])
        total_return_pct = ((final_equity - initial_capital) / initial_capital) * 100.0

        daily_returns = np.diff(equities) / np.maximum(equities[:-1], 1e-9)
        num_days = len(daily_returns)
        years = max(num_days / float(per_year), 0.05)

        cagr_pct = (
            (((final_equity / initial_capital) ** (1.0 / years)) - 1.0) * 100.0
            if final_equity > 0
            else -100.0
        )

        # The committed initial capital is a real peak even though it is not a
        # dated equity observation.  Omitting it underestimates drawdown when
        # the first marked valuation is already below cost.
        valuation_points = np.concatenate((np.array([float(initial_capital)], dtype=float), equities))
        peaks = np.maximum.accumulate(valuation_points)
        drawdowns = (peaks - valuation_points) / np.maximum(peaks, 1e-9)
        trough_aug_idx = int(np.argmax(drawdowns))
        trough_idx = max(0, trough_aug_idx - 1)
        max_dd_pct = float(drawdowns[trough_aug_idx]) * 100.0
        peak_aug_idx = int(np.argmax(valuation_points[: trough_aug_idx + 1]))
        peak_val = float(valuation_points[peak_aug_idx])
        peak_date = dates[peak_aug_idx - 1] if peak_aug_idx > 0 else None
        peak_kind = "INITIAL_CAPITAL" if peak_aug_idx == 0 else "EQUITY_POINT"
        recovered_date: Optional[str] = None
        if max_dd_pct > 1e-6:
            for k in range(trough_idx + 1, len(equities)):
                if equities[k] >= peak_val:
                    recovered_date = dates[k]
                    break
        drawdown_detail = {
            "depth_pct": round(max_dd_pct, 2),
            "peak_date": peak_date,
            "peak_kind": peak_kind,
            "trough_date": dates[trough_idx] if dates else None,
            "recovered_date": recovered_date,
            "recovered": recovered_date is not None or max_dd_pct <= 1e-6,
            "method": "PEAK_TO_TROUGH_ON_NET_EQUITY_CURVE",
            "initial_capital_included": True,
            "sign_convention": "POSITIVE_MEANS_LOSS",
        }
        underwater_series = [
            {"date": dates[idx], "drawdown_pct": round(-float(drawdowns[idx + 1]) * 100.0, 2)}
            for idx in range(len(equities))
        ]

        var_95_1d_pct: Optional[float] = None
        cvar_95_1d_pct: Optional[float] = None
        if num_days >= cls.MIN_RETURNS_FOR_TAIL_RISK:
            q05 = float(np.percentile(daily_returns, 5))
            tail = daily_returns[daily_returns <= q05]
            var_95_1d_pct = round(max(0.0, -q05 * 100.0), 2)
            cvar_95_1d_pct = (
                round(max(0.0, -float(np.mean(tail)) * 100.0), 2) if len(tail) > 0 else var_95_1d_pct
            )

        ddof = 1 if num_days > 1 else 0
        daily_std = float(np.std(daily_returns, ddof=ddof))
        bar_annual_vol_pct: Optional[float] = (
            daily_std * np.sqrt(per_year) * 100.0 if num_days >= 2 else None
        )

        daily_rf = (1.0 + risk_free_rate) ** (1.0 / float(per_year)) - 1.0
        excess_returns = daily_returns - daily_rf
        mean_excess = float(np.mean(excess_returns))
        bar_sharpe = float((mean_excess / daily_std) * np.sqrt(per_year)) if daily_std > 1e-9 else None

        # True Target Downside Semi-Deviation over ALL observations (`min(0, r - rf)`)
        downside_diff = np.minimum(0.0, excess_returns)
        downside_semi_std = float(np.sqrt(np.mean(downside_diff ** 2)))
        bar_sortino = (
            float((mean_excess / downside_semi_std) * np.sqrt(per_year))
            if downside_semi_std > 1e-9
            else None
        )

        # Comparative external risk metrics: for intraday series (`4h`, `60m`, `15m`, ...),
        # prefer computing comparable Sharpe/Sortino/Vol from end-of-day net equity so
        # strategies across timeframes share one daily-return yardstick.
        norm_interval = normalize_interval_token(interval_label) if interval_label else "1d"
        is_intraday_series = norm_interval in INTRADAY_INTERVALS
        daily_ppy = (
            daily_periods_per_year_for(market_code)
            if market_code
            else (365 if per_year >= 2000 and per_year % 365 == 0 else 252)
        )
        annual_vol_pct = bar_annual_vol_pct
        sharpe = bar_sharpe
        sortino = bar_sortino
        annualization_basis = "CALENDAR_SESSION_SEGMENTS" if is_intraday_series else "DAILY_EQUITY"
        comparative_daily_obs = 0
        comparative_risk_metrics: Dict[str, Any] = {
            "basis": annualization_basis,
            "daily_periods_per_year": daily_ppy,
            "bar_periods_per_year": per_year,
            "daily_observations": len(equities) if not is_intraday_series else 0,
            "sharpe_ratio": round(bar_sharpe, 2) if bar_sharpe is not None else None,
            "sortino_ratio": round(bar_sortino, 2) if bar_sortino is not None else None,
            "annualized_volatility_pct": round(bar_annual_vol_pct, 2) if bar_annual_vol_pct is not None else None,
        }
        if is_intraday_series:
            eod_map: Dict[str, float] = {}
            for d_str, eq_val in zip(dates, equities):
                day_key = str(d_str)[:10]
                if len(day_key) == 10 and day_key[4] == "-" and day_key[7] == "-":
                    eod_map[day_key] = float(eq_val)
            eod_vals = np.array([eod_map[k] for k in sorted(eod_map)], dtype=float)
            comparative_daily_obs = len(eod_vals)
            if len(eod_vals) >= 6:
                eod_rets = np.diff(eod_vals) / np.maximum(eod_vals[:-1], 1e-9)
                eod_std = float(np.std(eod_rets, ddof=1))
                eod_rf = (1.0 + risk_free_rate) ** (1.0 / float(daily_ppy)) - 1.0
                eod_ex = eod_rets - eod_rf
                eod_mean = float(np.mean(eod_ex))
                eod_vol = eod_std * np.sqrt(daily_ppy) * 100.0
                eod_sharpe = float((eod_mean / eod_std) * np.sqrt(daily_ppy)) if eod_std > 1e-9 else None
                eod_down = float(np.sqrt(np.mean(np.minimum(0.0, eod_ex) ** 2)))
                eod_sortino = float((eod_mean / eod_down) * np.sqrt(daily_ppy)) if eod_down > 1e-9 else None
                annual_vol_pct = eod_vol
                sharpe = eod_sharpe
                sortino = eod_sortino
                annualization_basis = "DAILY_EQUITY"
                comparative_risk_metrics = {
                    "basis": "DAILY_EQUITY",
                    "daily_periods_per_year": daily_ppy,
                    "bar_periods_per_year": per_year,
                    "daily_observations": comparative_daily_obs,
                    "sharpe_ratio": round(eod_sharpe, 2) if eod_sharpe is not None else None,
                    "sortino_ratio": round(eod_sortino, 2) if eod_sortino is not None else None,
                    "annualized_volatility_pct": round(eod_vol, 2) if math.isfinite(eod_vol) else None,
                }
        bar_level_metrics = {
            "basis": "CALENDAR_SESSION_SEGMENTS" if is_intraday_series else "STANDARD_TRADING_CALENDAR",
            "periods_per_year": per_year,
            "bar_observations": len(equities),
            "sharpe_ratio": round(bar_sharpe, 2) if bar_sharpe is not None else None,
            "sortino_ratio": round(bar_sortino, 2) if bar_sortino is not None else None,
            "annualized_volatility_pct": round(bar_annual_vol_pct, 2) if bar_annual_vol_pct is not None else None,
        }

        calmar = round(cagr_pct / max_dd_pct, 2) if max_dd_pct > 1e-9 else None

        omega_ratio: Optional[float] = None
        tail_ratio: Optional[float] = None
        probabilistic_sharpe_pct: Optional[float] = None
        return_t_stat: Optional[float] = None
        return_p_value: Optional[float] = None

        if num_days >= 20 and daily_std > 1e-9:
            omega_ratio = _omega_ratio(daily_returns, rf=risk_free_rate, periods=per_year)
            tail_ratio = _tail_ratio(daily_returns)
            psr_info = compute_deflated_sharpe_ratio(
                daily_returns,
                observed_sharpe_annual=bar_sharpe,
                n_trials=1,
                periods_per_year=per_year,
                risk_free_rate=risk_free_rate,
            )
            probabilistic_sharpe_pct = psr_info["dsr_pct"]
            return_t_stat, return_p_value = _hac_newey_west_tstat(excess_returns)

        dsr_info = compute_deflated_sharpe_ratio(
            daily_returns,
            observed_sharpe_annual=bar_sharpe,
            n_trials=n_trials,
            trials_sharpe_std=trials_sharpe_std,
            periods_per_year=per_year,
            risk_free_rate=risk_free_rate,
        )

        # Trade analytics: aggregate partial exits belonging to the same round-trip (`round_trip_id`)
        # when available so partial TP does not artificially double-count winning trades.
        closed_legs = [t for t in trades if t.get("pnl") is not None]
        has_rt_ids = any(t.get("round_trip_id") is not None for t in closed_legs)
        if has_rt_ids:
            rt_map: Dict[Any, Dict[str, Any]] = {}
            for leg in closed_legs:
                rt_id = leg.get("round_trip_id")
                if rt_id is None:
                    rt_id = f"leg_{id(leg)}"
                cur = rt_map.get(rt_id)
                if cur is None:
                    rt_map[rt_id] = {
                        "pnl": float(leg.get("pnl") or 0.0),
                        "entry_date": leg.get("entry_date"),
                        "exit_date": leg.get("exit_date"),
                    }
                else:
                    cur["pnl"] += float(leg.get("pnl") or 0.0)
                    cur["exit_date"] = leg.get("exit_date") or cur["exit_date"]
            closed = list(rt_map.values())
        else:
            closed = closed_legs

        trade_count = len(closed)
        winning_trades = [t for t in closed if float(t.get("pnl") or 0.0) > 0]
        losing_trades = [t for t in closed if float(t.get("pnl") or 0.0) < 0]

        win_rate_sample_sufficient = trade_count >= 10
        win_rate = (len(winning_trades) / trade_count * 100.0) if win_rate_sample_sufficient else None

        gross_profit = sum(float(t.get("pnl") or 0.0) for t in winning_trades)
        gross_loss = abs(sum(float(t.get("pnl") or 0.0) for t in losing_trades))
        profit_factor = (
            round(gross_profit / gross_loss, 2)
            if (win_rate_sample_sufficient and gross_loss > 1e-9)
            else None
        )

        avg_win = float(np.mean([float(t["pnl"]) for t in winning_trades])) if winning_trades else None
        avg_loss = float(np.mean([float(t["pnl"]) for t in losing_trades])) if losing_trades else None
        payoff_ratio = round(avg_win / abs(avg_loss), 2) if avg_win and avg_loss else None

        expectancy_amount: Optional[float] = None
        expectancy_r: Optional[float] = None
        if trade_count > 0:
            avg_pnl = float(np.mean([float(t["pnl"]) for t in closed]))
            expectancy_amount = round(avg_pnl, 2)
            if avg_loss is not None and abs(avg_loss) > 1e-9:
                expectancy_r = round(avg_pnl / abs(avg_loss), 3)

        holding_days = []
        for t in closed:
            try:
                entry = np.datetime64(str(t["entry_date"])[:10])
                exit_ = np.datetime64(str(t["exit_date"])[:10])
                holding_days.append(max(0, int((exit_ - entry) / np.timedelta64(1, "D"))))
            except Exception:
                continue
        avg_holding_days = round(float(np.mean(holding_days)), 1) if holding_days else None

        # Exact single-leg summation (BacktestEngine v4.1 logs per-leg fee & slippage without duplication)
        total_commission = sum(float(t.get("commission") or 0.0) for t in trades)
        total_slippage = sum(float(t.get("slippage") or 0.0) for t in trades)
        total_cost = total_commission + total_slippage
        cost_drag_pct = round(total_cost / initial_capital * 100.0, 2)
        gross_return_pct = round(total_return_pct + cost_drag_pct, 2)

        # Turnover (% of average equity traded across all legs)
        avg_equity = float(np.mean(equities)) if len(equities) > 0 else initial_capital
        total_traded_notional = sum(abs(float(t.get("amount") or 0.0)) for t in trades)
        annual_turnover_pct = round((total_traded_notional / max(avg_equity, 1e-9)) / years * 100.0, 1)

        benchmark_return_pct = None
        alpha_pct = None
        benchmark_curve_used = False
        beta: Optional[float] = None
        alpha_annualized_pct: Optional[float] = None
        information_ratio: Optional[float] = None

        if benchmark_returns:
            benchmark_return_pct = round(float(benchmark_returns[-1]), 2)
            benchmark_curve_used = True
        else:
            series = [e.get("benchmark") for e in equity_series if e.get("benchmark") is not None]
            if len(series) >= 2:
                first_bench = float(series[0])
                last_bench = float(series[-1])
                if first_bench > 0:
                    benchmark_return_pct = round((last_bench / first_bench - 1.0) * 100.0, 2)
                    benchmark_curve_used = True

        if benchmark_return_pct is not None:
            alpha_pct = round(total_return_pct - benchmark_return_pct, 2)

        if benchmark_source not in {"NONE", "BUY_AND_HOLD_SELF"} and len(equity_series) >= 15:
            # Forward-fill weekend/holiday None benchmark points so crypto/cross-market Beta/IR remain computable
            raw_b = pd.Series([e.get("benchmark") for e in equity_series], dtype=float).ffill().bfill()
            if raw_b.notna().all() and (raw_b > 0).all():
                b_arr = raw_b.to_numpy(dtype=float)
                b_rets = np.diff(b_arr) / np.maximum(b_arr[:-1], 1e-9)
                if len(b_rets) == len(daily_returns) and float(np.std(b_rets, ddof=ddof)) > 1e-9:
                    information_ratio = _information_ratio(daily_returns, b_rets)
                    beta, alpha_annualized_pct = _alpha_beta_greeks(
                        daily_returns, b_rets, periods=float(per_year)
                    )

        monthly_returns_matrix = _build_monthly_returns_matrix(dates, equities)
        regime_splits = compute_regime_split_metrics(
            equity_series,
            periods_per_year=per_year,
            risk_free_rate=risk_free_rate,
        )

        tail_contracts = tail_risk_metric_contracts(sample_count=num_days)
        mdd_status = sample_status(len(equities), 1)
        vol_status = (
            sample_status(num_days, 2) if annual_vol_pct is not None else STATUS_NOT_COMPUTABLE
        )
        sharpe_status = STATUS_AVAILABLE if sharpe is not None else STATUS_NOT_COMPUTABLE
        risk_contract = build_risk_contract(
            scope="STRATEGY_BACKTEST",
            scope_label_zh="策略历史回测（扣费后净值，单一账户计价币种）",
            interval_label=interval_label,
            start_date=dates[0] if dates else None,
            end_date=dates[-1] if dates else None,
            valuation_observations=len(equities),
            return_samples=num_days,
            periods_per_year=per_year,
            currency={
                "basis": "ACCOUNT_BASE_CURRENCY",
                "code": valuation_currency,
                "fx_conversion_applied": False,
                "notes_zh": "回测指标只读取输入净值原币；若输入前已折算，调用方必须记录折算汇率与时间。",
            },
            costs={
                "included_in_returns": True,
                "commission_paid": round(total_commission, 2),
                "slippage_paid": round(total_slippage, 2),
                "total_fees_paid": round(total_cost, 2),
                "cost_drag_pct": cost_drag_pct,
                "method": "逐腿手续费与滑点求和；净值视为扣费后口径",
            },
            benchmark={
                "symbol": benchmark_symbol,
                "source": benchmark_source,
                "return_comparison_available": benchmark_return_pct is not None,
            },
            metrics={
                "max_drawdown_pct": metric_contract(
                    status=mdd_status,
                    method="扣费后净值峰值至谷值最大跌幅，初始资金计入初始峰",
                    sample_count=len(equities),
                    value_field="max_drawdown_pct",
                    minimum_samples=1,
                    details={
                        "initial_capital_included": True,
                        "sign_convention": "POSITIVE_MEANS_LOSS",
                    },
                ),
                "annualized_volatility_pct": metric_contract(
                    status=vol_status,
                    method="相邻净值简单收益样本标准差（ddof=1）× √periods_per_year",
                    sample_count=num_days,
                    value_field="annualized_volatility_pct",
                    minimum_samples=2,
                ),
                "sharpe_ratio": metric_contract(
                    status=sharpe_status,
                    method="超额简单收益均值 / 样本标准差 × √periods_per_year",
                    sample_count=num_days,
                    value_field="sharpe_ratio",
                    minimum_samples=2,
                    details={"risk_free_rate": round(risk_free_rate, 4)},
                ),
                **tail_contracts,
            },
            notes_zh=[
                "最大回撤、波动率、夏普与尾部风险均基于同一净值序列和区间。",
                "费用与滑点按逐腿记录汇总；年化收益按收益样本数与 periods_per_year 折算。",
                "VaR/CVaR 在收益样本少于 60 时返回 null，并标记为历史不足。",
            ],
        )

        return {
            "initial_capital": initial_capital,
            "final_equity": round(final_equity, 2),
            "total_return_pct": round(total_return_pct, 2),
            "annualized_return_pct": round(cagr_pct, 2),
            "max_drawdown_pct": round(max_dd_pct, 2),
            "drawdown_detail": drawdown_detail,
            "annualized_volatility_pct": round(annual_vol_pct, 2) if annual_vol_pct is not None else None,
            "var_95_1d_pct": var_95_1d_pct,
            "cvar_95_1d_pct": cvar_95_1d_pct,
            "sharpe_ratio": round(sharpe, 2) if sharpe is not None else None,
            "sortino_ratio": round(sortino, 2) if sortino is not None else None,
            "calmar_ratio": calmar,
            "omega_ratio": omega_ratio,
            "tail_ratio": tail_ratio,
            "probabilistic_sharpe_pct": probabilistic_sharpe_pct,
            "deflated_sharpe_pct": dsr_info["dsr_pct"],
            "deflated_sharpe_prob": dsr_info["dsr_prob"],
            "n_trials_adjusted": dsr_info["n_trials"],
            "return_t_stat": return_t_stat,
            "return_p_value": return_p_value,
            "win_rate_pct": round(win_rate, 2) if win_rate is not None else None,
            "win_rate_sample_sufficient": win_rate_sample_sufficient,
            "closed_trade_count": trade_count,
            "min_trades_for_win_rate": 10,
            "profit_factor": profit_factor,
            "payoff_ratio": payoff_ratio,
            "expectancy_amount": expectancy_amount,
            "expectancy_r": expectancy_r,
            "trade_count": trade_count,
            "closed_legs_count": len(closed_legs),
            "total_orders": len(trades),
            "winning_trades": len(winning_trades),
            "losing_trades": len(losing_trades),
            "avg_holding_days": avg_holding_days,
            "annual_turnover_pct": annual_turnover_pct,
            "total_commission_paid": round(total_commission, 2),
            "total_slippage_paid": round(total_slippage, 2),
            "total_fees_paid": round(total_cost, 2),
            "cost_drag_pct": cost_drag_pct,
            "gross_return_pct": gross_return_pct,
            "risk_free_rate_used": round(risk_free_rate, 4),
            "periods_per_year": per_year,
            "annualization_basis": annualization_basis,
            "comparative_risk_metrics": comparative_risk_metrics,
            "bar_level_metrics": bar_level_metrics,
            "benchmark_symbol": benchmark_symbol,
            "benchmark_source": benchmark_source,
            "benchmark_curve_used": benchmark_curve_used,
            "benchmark_return_pct": benchmark_return_pct,
            "alpha_pct": alpha_pct,
            "beta": beta,
            "alpha_annualized_pct": alpha_annualized_pct,
            "information_ratio": information_ratio,
            "regime_splits": regime_splits,
            "monthly_returns_matrix": monthly_returns_matrix,
            "underwater_series": underwater_series,
            "risk_contract": risk_contract,
            "metric_notes": {
                "sharpe_ratio": f"无风险利率 {risk_free_rate*100:.2f}%，按 {per_year} 周期样本标准差（ddof=1）年化",
                "probabilistic_sharpe_pct": "考虑偏度/峰度后的概率夏普比（PSR）",
                "deflated_sharpe_pct": f"扣除 {dsr_info['n_trials']} 次试验多重检验偏差与非正态高阶矩后的去偏夏普置信度（DSR）",
                "return_t_stat": "Newey-West HAC 自相关稳健超额收益 t 统计量",
                "information_ratio": "剥离基准指数 Beta 后的主动超额信息比率",
                "var_95_1d_pct": f"历史 95% 在险价值（样本 < {cls.MIN_RETURNS_FOR_TAIL_RISK} 期时返回 null）",
            },
        }

    @classmethod
    def _empty_metrics(
        cls,
        initial_capital: float,
        benchmark_source: str = "NONE",
        benchmark_symbol=None,
        *,
        periods_per_year: int = 252,
        risk_free_rate: float = 0.04,
        interval_label: Optional[str] = None,
        valuation_currency: Optional[str] = None,
    ) -> Dict[str, Any]:
        per_year = max(12, int(periods_per_year or 252))
        tail_contracts = tail_risk_metric_contracts(sample_count=0)
        risk_contract = build_risk_contract(
            scope="STRATEGY_BACKTEST",
            scope_label_zh="策略历史回测（无净值样本）",
            interval_label=interval_label,
            start_date=None,
            end_date=None,
            valuation_observations=0,
            return_samples=0,
            periods_per_year=per_year,
            currency={
                "basis": "ACCOUNT_BASE_CURRENCY",
                "code": valuation_currency,
                "fx_conversion_applied": False,
            },
            costs={
                "included_in_returns": True,
                "commission_paid": 0.0,
                "slippage_paid": 0.0,
                "total_fees_paid": 0.0,
                "cost_drag_pct": None,
            },
            benchmark={
                "symbol": benchmark_symbol,
                "source": benchmark_source,
                "return_comparison_available": False,
            },
            metrics={
                "max_drawdown_pct": metric_contract(
                    status="NO_SAMPLE",
                    method="扣费后净值峰值至谷值最大跌幅，初始资金计入初始峰",
                    sample_count=0,
                    value_field="max_drawdown_pct",
                ),
                "annualized_volatility_pct": metric_contract(
                    status="NO_SAMPLE",
                    method="相邻净值简单收益样本标准差（ddof=1）× √periods_per_year",
                    sample_count=0,
                    value_field="annualized_volatility_pct",
                    minimum_samples=2,
                ),
                "sharpe_ratio": metric_contract(
                    status="NO_SAMPLE",
                    method="超额简单收益均值 / 样本标准差 × √periods_per_year",
                    sample_count=0,
                    value_field="sharpe_ratio",
                    minimum_samples=2,
                    details={"risk_free_rate": round(risk_free_rate, 4)},
                ),
                **tail_contracts,
            },
            notes_zh=[
                "没有净值样本，所有风险指标返回 null；不得解释为 0 回撤或低风险。",
            ],
        )
        return {
            "initial_capital": initial_capital,
            "final_equity": None,
            "total_return_pct": None,
            "annualized_return_pct": None,
            "max_drawdown_pct": None,
            "drawdown_detail": None,
            "annualized_volatility_pct": None,
            "var_95_1d_pct": None,
            "cvar_95_1d_pct": None,
            "sharpe_ratio": None,
            "sortino_ratio": None,
            "calmar_ratio": None,
            "omega_ratio": None,
            "tail_ratio": None,
            "probabilistic_sharpe_pct": None,
            "deflated_sharpe_pct": None,
            "deflated_sharpe_prob": None,
            "n_trials_adjusted": 1,
            "return_t_stat": None,
            "return_p_value": None,
            "win_rate_pct": None,
            "profit_factor": None,
            "payoff_ratio": None,
            "expectancy_amount": None,
            "expectancy_r": None,
            "trade_count": 0,
            "closed_legs_count": 0,
            "total_orders": 0,
            "winning_trades": 0,
            "losing_trades": 0,
            "avg_holding_days": None,
            "annual_turnover_pct": None,
            "total_commission_paid": 0.0,
            "total_slippage_paid": 0.0,
            "total_fees_paid": 0.0,
            "cost_drag_pct": None,
            "gross_return_pct": None,
            "risk_free_rate_used": round(risk_free_rate, 4),
            "periods_per_year": per_year,
            "annualization_basis": None,
            "comparative_risk_metrics": None,
            "bar_level_metrics": None,
            "benchmark_symbol": benchmark_symbol,
            "benchmark_source": benchmark_source,
            "benchmark_curve_used": False,
            "benchmark_return_pct": None,
            "alpha_pct": None,
            "beta": None,
            "alpha_annualized_pct": None,
            "information_ratio": None,
            "regime_splits": {},
            "monthly_returns_matrix": [],
            "underwater_series": [],
            "risk_contract": risk_contract,
            "metric_notes": {
                "sample": "无净值样本：风险指标为 null，不代表 0 回撤或低风险。",
            },
        }
