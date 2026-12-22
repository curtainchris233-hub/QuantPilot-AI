"""QuantPilot AI 2.0 — Unified Polars Vectorized Causal Factor Lab (`factor_lab`).

Provides strictly causal factor evaluation on `LocalMarketStore` Parquet panels
or arbitrary Polars DataFrames, with MAD 5σ winsorization, In-Sample-only Sector
+ Log-Volume OLS orthogonalization, NEXT_OPEN forward returns, Newey-West HAC
t-stats, quantile monotonicity, VIF collinearity gating, Benjamini-Hochberg FDR,
Long-Only 1x/2x execution-model net return curves, survivorship coverage gates,
and compilation to `RESEARCH_DRAFT` `StrategySpecV2`.
"""

from __future__ import annotations

from factor_lab.polars_engine import (
    CANONICAL_FACTOR_NAMES,
    DEFAULT_FACTOR_HORIZONS,
    SURVIVORSHIP_MIN_COVERAGE,
    VIF_BLOCK_THRESHOLD,
    assert_causal_factor_expression,
    attach_next_open_forward_returns,
    benjamini_hochberg_fdr,
    compile_factor_to_strategy_spec_draft,
    compute_builtin_factors,
    compute_factor_vif,
    evaluate_factor_panel,
    evaluate_local_parquet_factors,
    load_local_parquet_panel,
    mad_winsorize_cross_section,
    merge_factor_panel_conserving,
    ols_orthogonalize_in_sample_only,
    verify_prefix_invariance,
)

__all__ = [
    "CANONICAL_FACTOR_NAMES",
    "DEFAULT_FACTOR_HORIZONS",
    "SURVIVORSHIP_MIN_COVERAGE",
    "VIF_BLOCK_THRESHOLD",
    "assert_causal_factor_expression",
    "attach_next_open_forward_returns",
    "benjamini_hochberg_fdr",
    "compile_factor_to_strategy_spec_draft",
    "compute_builtin_factors",
    "compute_factor_vif",
    "evaluate_factor_panel",
    "evaluate_local_parquet_factors",
    "load_local_parquet_panel",
    "mad_winsorize_cross_section",
    "merge_factor_panel_conserving",
    "ols_orthogonalize_in_sample_only",
    "verify_prefix_invariance",
]
