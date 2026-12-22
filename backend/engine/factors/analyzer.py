"""Clean-room Cross-Sectional Factor Analyzer & Research Trial Anti-Pollution Ledger (V5.2).

Implements Manual §9.3, §10.2–10.4, §15.1 & Hard Contracts C01/C04/C06/C11/C15:
1. Daily cross-sectional coverage, winsorized dispersion, and strict NaN exclusion (never 0-imputed).
2. Point-in-Time (PIT) fundamental as-of alignment (`filing_date <= bar_date`); refuses to smear
   static today-only snapshots into historical IC backtests.
3. Daily cross-sectional Spearman Rank IC, ICIR, t-stat, positive IC hit rate, and multi-horizon
   decay profile (`1d`, `5d`, `10d`, `20d`) measured from executable `NEXT_OPEN` (`open[t+1] -> close[t+h]`).
4. Quantile bucket portfolios (`Q1`..`QK`) rebalanced at `NEXT_OPEN` with realistic market transaction
   costs (`1x`) AND automatic `2x` transaction cost stress testing on Top Bucket & Long-Minus-Bottom!
5. Multi-factor cross-sectional Spearman correlation matrix & redundancy alerts (`|corr| >= 0.70`).
6. Append-only `EngineResearchTrial` ledger & Holdout Unseal Pollution Guard (`check_holdout_pollution`).
"""

from __future__ import annotations

import hashlib as hashlib
import json as json
import logging as logging
import math as math
import uuid as uuid
from datetime import datetime as datetime, timezone as timezone
from typing import (
    Any as Any,
    Callable as Callable,
    Dict as Dict,
    List as List,
    Mapping as Mapping,
    Optional as Optional,
    Sequence as Sequence,
    Tuple as Tuple,
)

import database as database
from backtest.execution_model import resolve_market_execution_spec as resolve_market_execution_spec
from engine.dsl_compiler import compile_strategy_dsl as compile_strategy_dsl
from engine.factors.catalog import FACTOR_META_BY_ID as FACTOR_META_BY_ID
from engine.portfolio_backtester import (
    PreparedPortfolioData as PreparedPortfolioData,
    prepare_portfolio_data as prepare_portfolio_data,
)
from engine.universe_resolver import resolve_universe as resolve_universe
from models.engine_models import (
    EngineFactorExperiment as EngineFactorExperiment,
    EngineResearchTrial as EngineResearchTrial,
)

from _module_facade import link_exports as _link_exports
from factor_lab import trials as _trials, ic_analyzer as _ic_analyzer, studies as _studies

np = _ic_analyzer.np
pd = _ic_analyzer.pd

DEFAULT_DECAY_HORIZONS = _ic_analyzer.DEFAULT_DECAY_HORIZONS
HOLDOUT_UNSEAL_POLLUTION_LIMIT = _trials.HOLDOUT_UNSEAL_POLLUTION_LIMIT
_iso_utc = _trials._iso_utc
_safe_round = _ic_analyzer._safe_round
compute_dataset_fingerprint = _trials.compute_dataset_fingerprint
check_holdout_pollution = _trials.check_holdout_pollution
record_research_trial = _trials.record_research_trial
list_research_trials = _trials.list_research_trials

_inject_pit_fundamentals_into_panels = _ic_analyzer._inject_pit_fundamentals_into_panels
_spearman_corr_exact = _ic_analyzer._spearman_corr_exact
_build_factor_and_forward_matrices = _ic_analyzer._build_factor_and_forward_matrices
_simulate_quantile_portfolios = _ic_analyzer._simulate_quantile_portfolios
evaluate_factors_cross_section = _ic_analyzer.evaluate_factors_cross_section

execute_factor_study_request = _studies.execute_factor_study_request
_save_factor_experiment_row = _studies._save_factor_experiment_row
list_saved_factor_studies = _studies.list_saved_factor_studies
delete_saved_factor_study = _studies.delete_saved_factor_study

logger = logging.getLogger(__name__)

_link_exports(__name__, _trials, _ic_analyzer, _studies)
