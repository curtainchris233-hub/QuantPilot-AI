"""Unified Causal Factor Engine & Point-in-Time (PIT) Operator Library (`v4.2.0` · Milestone M2).

100% MIT Clean-Room implementation synthesizing:
1. Qlib-style strictly causal time-series (`ts_*`) and cross-sectional (`cs_*`) PIT operators.
2. Public academic formulas from Kakushadze (2015, arXiv:1601.00991, *101 Formulaic Alphas*),
   Moskowitz, Ooi & Pedersen (2012, *Time Series Momentum*), Amihud (2002, *Illiquidity*),
   and Bernard & Thomas (1989, *Post-Earnings-Announcement Drift*).
3. Honest out-of-sample factor evaluation using executable `NEXT_OPEN` forward returns
   (`open[t + 1 + h] / open[t + 1] - 1`), Pearson `IC`, Spearman `RankIC`, `ICIR`,
   Newey-West HAC `t-stat`, cost-adjusted Top-Bottom quantile spread, turnover decay,
   and automated prefix-truncation `0`-leakage verification.

Zero code copied from unlicensed repositories (`yli188/WorldQuant_alpha101_code`) or copyleft packages.
"""

from __future__ import annotations

import math as math
from typing import (
    TYPE_CHECKING as TYPE_CHECKING,
    Any as Any,
    Callable as Callable,
    Dict as Dict,
    List as List,
    Mapping as Mapping,
    Optional as Optional,
    Sequence as Sequence,
    Tuple as Tuple,
)

from backtest.metrics import _hac_newey_west_tstat as _hac_newey_west_tstat
from data_gateway.closed_bars import select_closed_bars as select_closed_bars
from strategy_lab.indicators import (
    causal_atr as causal_atr,
    normalize_market_code as normalize_market_code,
    periods_per_year_for as periods_per_year_for,
)

from _module_facade import link_exports as _link_exports
from factor_lab import (
    factor_library as _factor_library,
    ic_suite as _ic_suite,
    cross_section as _cross_section,
    candidates as _candidates,
)

np = _factor_library.np
pd = _factor_library.pd

_to_float_series = _factor_library._to_float_series
ts_delay = _factor_library.ts_delay
ts_delta = _factor_library.ts_delta
ts_mean = _factor_library.ts_mean
ts_std = _factor_library.ts_std
ts_min = _factor_library.ts_min
ts_max = _factor_library.ts_max
ts_argmax = _factor_library.ts_argmax
ts_argmin = _factor_library.ts_argmin
ts_rank = _factor_library.ts_rank
ts_corr = _factor_library.ts_corr
ts_decay_linear = _factor_library.ts_decay_linear
ts_zscore = _factor_library.ts_zscore
cs_rank = _factor_library.cs_rank
cs_zscore = _factor_library.cs_zscore
_prepare_ohlcv_df = _factor_library._prepare_ohlcv_df
_f_tsmom_vol_scaled = _factor_library._f_tsmom_vol_scaled
_f_alpha006_neg_open_vol_corr = _factor_library._f_alpha006_neg_open_vol_corr
_f_alpha012_vol_sign_reversal = _factor_library._f_alpha012_vol_sign_reversal
_f_alpha026_high_vol_exhaustion = _factor_library._f_alpha026_high_vol_exhaustion
_f_alpha041_vwap_displacement = _factor_library._f_alpha041_vwap_displacement
_f_alpha054_candle_body_power = _factor_library._f_alpha054_candle_body_power
_f_alpha101_intrabar_strength = _factor_library._f_alpha101_intrabar_strength
_f_amihud_liquidity_quality = _factor_library._f_amihud_liquidity_quality
_f_vol_squeeze_breakout_score = _factor_library._f_vol_squeeze_breakout_score
_f_quality_sortino_stability = _factor_library._f_quality_sortino_stability
_f_pead_catalyst_drift = _factor_library._f_pead_catalyst_drift
_f_crypto_funding_liquidity_flow = _factor_library._f_crypto_funding_liquidity_flow
FACTOR_CATALOG = _factor_library.FACTOR_CATALOG
list_factor_catalog = _factor_library.list_factor_catalog
compute_factor_frame = _factor_library.compute_factor_frame
audit_factor_causality = _factor_library.audit_factor_causality

_compute_forward_next_open_returns = _ic_suite._compute_forward_next_open_returns
PANEL_LIMITS = _ic_suite.PANEL_LIMITS
evaluate_factor_ic_suite = _ic_suite.evaluate_factor_ic_suite

_evaluate_cross_sectional_panel_factors_pandas = _cross_section._evaluate_cross_sectional_panel_factors_pandas
_pl_clean_float = _cross_section._pl_clean_float
_pl_ts_corr = _cross_section._pl_ts_corr
_pl_ts_zscore = _cross_section._pl_ts_zscore
_pl_ts_decay_linear = _cross_section._pl_ts_decay_linear
_pl_ts_rank = _cross_section._pl_ts_rank
_pl_causal_atr = _cross_section._pl_causal_atr
_pl_exact_lag_zscore = _cross_section._pl_exact_lag_zscore
_attach_polars_factors_staged = _cross_section._attach_polars_factors_staged
_safe_finite_opt = _cross_section._safe_finite_opt
evaluate_cross_sectional_panel_factors = _cross_section.evaluate_cross_sectional_panel_factors

_f_intel_rvol_shock = _candidates._f_intel_rvol_shock
_f_intel_abn_move_z = _candidates._f_intel_abn_move_z
_f_intel_gap_hold_momentum = _candidates._f_intel_gap_hold_momentum
INTELLIGENCE_CANDIDATE_FACTORS = _candidates.INTELLIGENCE_CANDIDATE_FACTORS
list_intelligence_candidate_factors = _candidates.list_intelligence_candidate_factors
compute_intelligence_candidate_frame = _candidates.compute_intelligence_candidate_frame
verify_intelligence_candidates_zero_leakage = _candidates.verify_intelligence_candidates_zero_leakage

_link_exports(__name__, _factor_library, _ic_suite, _cross_section, _candidates)
