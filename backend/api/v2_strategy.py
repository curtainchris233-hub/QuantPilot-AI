"""QuantPilot AI 2.0 — Unified Strategy Comparison Registry, Spec Validator,
Deterministic Causal Backtest & Strategy Mortality API (`/api/v2/strategies`).

Implements `docs/v2_architecture/06_unified_quant_engine_spec.md` §3 and
`docs/v2_architecture/07_multi_strategy_and_factor_research.md` §8–§9:
  - `GET  /api/v2/strategies/comparison-registry`: 5-Pillar Comparable Strategy Registry
    across the 6 canonical families (`A1_TSMOM_EMA_ADX`, `B1_SWING_3_5D_ATR`,
    `D1_TTM_SQUEEZE_ORB`, `C1_RSI_ZSCORE_MR`, `E1_CAUSAL_STRUCTURE`, `F1_VWAP_CMF_PROXY`)
    plus `H1_FREE_PEAD` (free SEC `acceptanceDateTime` + gap + RVOL + seasonal RW SUE).
    Honesty lock: never inflates `0/6 Validated` and delegates all cost metrics to
    `backend/backtest/execution_model.py`.
  - `POST /api/v2/strategies/compare`: Aligned 2–3 strategy side-by-side 5-pillar
    comparison with per-metric winner index and explicit trade-off notes.
  - `POST /api/v2/strategies/validate-spec`: Static compilation & audit of JSON/YAML
    `StrategySpecV2` payloads via `compile_and_audit_spec`.
  - `POST /api/v2/strategies/backtest`: Real deterministic causal `NEXT_OPEN` backtest
    consuming `LocalMarketStore` closed bars, `quant_core.indicators`, and
    `backend/backtest/execution_model.py` (`1x/2x/3x` cost stress, `1/3/5`-bar horizon
    summary, and normalized equity curve starting at `100.0`).
  - `GET  /api/v2/strategies/mortality`: Immutable `StrategyObituary` ledger including
    revoked `rsi_reversion@v2` (`REVOKED_NON_REPRODUCIBLE`) and eliminated candidates
    with preserved `n_trials`.
"""

from __future__ import annotations

# Explicit re-exports keep existing imports and runtime overrides on this module.
import hashlib as hashlib
import json as json
import math as math
from datetime import datetime as datetime, timezone as timezone
from typing import (
    Any as Any,
    Dict as Dict,
    List as List,
    Literal as Literal,
    Mapping as Mapping,
    Optional as Optional,
    Sequence as Sequence,
    Tuple as Tuple,
)

import yaml as yaml
from fastapi import APIRouter, HTTPException as HTTPException, Query as Query, Request as Request
from pydantic import BaseModel as BaseModel, Field as Field, ValidationError as ValidationError

import database as database
from backtest.execution_model import (
    EXECUTION_MODEL_VERSION as EXECUTION_MODEL_VERSION,
    ExecutionDiagnosticsTracker as ExecutionDiagnosticsTracker,
    compute_leg_execution as compute_leg_execution,
    is_bar_suspended as is_bar_suspended,
    is_limit_locked as is_limit_locked,
    next_open_entry as next_open_entry,
    resolve_intrabar_stop_and_target as resolve_intrabar_stop_and_target,
    resolve_market_execution_spec as resolve_market_execution_spec,
    round_trip_cost_ratio as round_trip_cost_ratio,
)
from backtest.strategies import get_available_strategies as get_available_strategies
from data_gateway.closed_bars import select_closed_bars as select_closed_bars
from data_gateway.symbols import InvalidSymbolError as InvalidSymbolError
from factor_lab.polars_engine import evaluate_local_parquet_factors as evaluate_local_parquet_factors
from models.market_manifest import ParquetSnapshotManifest as ParquetSnapshotManifest
from models.shadow import ShadowSession as ShadowSession, ShadowTrade as ShadowTrade
from models.strategy_registry import (
    StrategyExperiment as StrategyExperiment,
    StrategyValidationReport as StrategyValidationReport,
    StrategyVersion as StrategyVersion,
)
from quant_core.markets import (
    normalize_interval_token as normalize_interval_token,
    normalize_market_code as normalize_market_code,
    periods_per_year_for as periods_per_year_for,
    risk_free_rate_for as risk_free_rate_for,
    to_contract_interval as to_contract_interval,
)
from quant_core.quality import validate_bars as validate_bars
from quant_engine.a09_signal_hub import (
    A09PermissionError as A09PermissionError,
    A09SignalHub as A09SignalHub,
    evaluate_near_proximity as evaluate_near_proximity,
)
from schemas.v2 import V2BacktestResponse, V2ValidateSpecResponse
from schemas.v2_quant import (
    V2A09OpportunityListResponse,
    V2A09SignalEmitRequest as V2A09SignalEmitRequest,
    V2A09SignalEmitResponse,
    V2FactorLabRequest as V2FactorLabRequest,
    V2FactorLabResponse,
    V2MortalityCascadeRequest as V2MortalityCascadeRequest,
    V2MortalityCascadeResponse,
    V2NlDraftRequest as V2NlDraftRequest,
    V2NlDraftResponse,
    V2PlateauRequest as V2PlateauRequest,
    V2PlateauResponse,
    V2TwelveStageLatestResponse,
    V2TwelveStageVerifyRequest as V2TwelveStageVerifyRequest,
    V2TwelveStageVerifyResponse,
)
from storage.local_market_store import (
    InvalidSnapshotQueryError as InvalidSnapshotQueryError,
    local_market_store as local_market_store,
)
from strategy_lab.registry import (
    DEFAULT_FROZEN_THRESHOLDS as DEFAULT_FROZEN_THRESHOLDS,
    compute_strategy_code_hash as compute_strategy_code_hash,
)
from strategy_lab.universe_verifier import (
    run_universe_12_stage_validation as run_universe_12_stage_validation,
)
from strategy_lab.verifier import (
    REVOKED_NON_REPRODUCIBLE_STATUS as REVOKED_NON_REPRODUCIBLE_STATUS,
    compute_indicator_manifest_hash as compute_indicator_manifest_hash,
    evaluate_stage11_shadow_orders as evaluate_stage11_shadow_orders,
    evaluate_validation_integrity as evaluate_validation_integrity,
    run_12_stage_validation as run_12_stage_validation,
)
from strategy_spec.nl_drafter import draft_strategy_spec_from_nl as draft_strategy_spec_from_nl
from strategy_spec.schema_v2 import (
    ConsumerCapabilities as ConsumerCapabilities,
    IdeaCard as IdeaCard,
    IndicatorBinding as IndicatorBinding,
    RiskConfig as RiskConfig,
    StrategySpecV2 as StrategySpecV2,
    compile_and_audit_spec as compile_and_audit_spec,
    compute_bound_indicators as compute_bound_indicators,
    evaluate_dsl_expression as evaluate_dsl_expression,
    parse_strategy_spec_text as parse_strategy_spec_text,
)

from .v2_strategy_handlers.backtest import run_v2_causal_backtest
from .v2_strategy_handlers.canonical import (
    CANONICAL_ORDER as CANONICAL_ORDER,
    CANONICAL_STRATEGIES as CANONICAL_STRATEGIES,
    _build_canonical_specs as _build_canonical_specs,
)
from .v2_strategy_handlers.comparison import (
    _build_comparison_registry_payload as _build_comparison_registry_payload,
    _build_regime_pillar as _build_regime_pillar,
    _compute_cost_pillar_via_execution_model as _compute_cost_pillar_via_execution_model,
    compare_strategies,
    get_comparison_registry,
)
from .v2_strategy_handlers.evidence import (
    _read_db_strategy_snapshot as _read_db_strategy_snapshot,
    _safe_float as _safe_float,
)
from .v2_strategy_handlers.factor_lab import evaluate_v2_factor_lab
from .v2_strategy_handlers.market_data import (
    _extract_bar_day_key as _extract_bar_day_key,
    _load_closed_bars_for_symbol as _load_closed_bars_for_symbol,
    _resample_intraday_bars_to_daily as _resample_intraday_bars_to_daily,
)
from .v2_strategy_handlers.models import (
    CANONICAL_REGIME_KEYS as CANONICAL_REGIME_KEYS,
    LEGACY_ZERO_TRADE_SENTINEL as LEGACY_ZERO_TRADE_SENTINEL,
    MIN_SAMPLE_FOR_RATE as MIN_SAMPLE_FOR_RATE,
    CompactRegimeCell as CompactRegimeCell,
    CompareStrategiesRequest as CompareStrategiesRequest,
    CompareStrategiesResponse,
    ComparisonRegistryResponse,
    CostPillar as CostPillar,
    ForwardPaperPillar as ForwardPaperPillar,
    MetricComparisonRow as MetricComparisonRow,
    MortalityLogResponse,
    OosPillar as OosPillar,
    RegimeAdaptabilityPillar as RegimeAdaptabilityPillar,
    RegimeCell as RegimeCell,
    RegimeComparisonRow as RegimeComparisonRow,
    RegimeKey as RegimeKey,
    RetentionVerdict as RetentionVerdict,
    SamplePillar as SamplePillar,
    StrategyComparisonRecord as StrategyComparisonRecord,
    StrategyObituaryRecord as StrategyObituaryRecord,
    V2BacktestRequest as V2BacktestRequest,
)
from .v2_strategy_handlers.mortality import (
    get_strategy_mortality_log,
    retire_v2_strategy_mortality_cascade,
    sa_inspect as sa_inspect,
)
from .v2_strategy_handlers.plateau import (
    _PLATEAU_DEFAULTS_BY_STRATEGY as _PLATEAU_DEFAULTS_BY_STRATEGY,
    _PLATEAU_PARAM_LABELS_ZH as _PLATEAU_PARAM_LABELS_ZH,
    MAX_PLATEAU_CELLS as MAX_PLATEAU_CELLS,
    _generate_parameterized_signals as _generate_parameterized_signals,
    run_v2_parameter_plateau,
)
from .v2_strategy_handlers.signals import (
    _A09_STAGE_ORDER as _A09_STAGE_ORDER,
    _CORE_A09_SCAN_PRIORITY as _CORE_A09_SCAN_PRIORITY,
    _VALID_A09_STAGES as _VALID_A09_STAGES,
    _compute_dual_track_scorecard_summary as _compute_dual_track_scorecard_summary,
    _discover_core_a09_symbols as _discover_core_a09_symbols,
    _format_proximity_label_zh as _format_proximity_label_zh,
    _get_a09_signal_hub as _get_a09_signal_hub,
    emit_v2_a09_signal,
    list_v2_a09_opportunities,
    sa_text as sa_text,
)
from .v2_strategy_handlers.simulation import (
    _compute_horizon_summary as _compute_horizon_summary,
    _generate_canonical_signals as _generate_canonical_signals,
    _simulate_causal_next_open as _simulate_causal_next_open,
    np as np,
    pd as pd,
    qind as qind,
)
from .v2_strategy_handlers.specs import create_v2_nl_strategy_draft, validate_strategy_spec
from .v2_strategy_handlers.verification import (
    _discover_universe_us_symbols as _discover_universe_us_symbols,
    _serialize_db_validation_to_v2 as _serialize_db_validation_to_v2,
    get_latest_v2_12stage_report,
    verify_v2_strategy_12stage,
)


router = APIRouter(prefix="/api/v2/strategies", tags=["v2-strategies"])
router.get("/comparison-registry", response_model=ComparisonRegistryResponse)(get_comparison_registry)
router.post("/compare", response_model=CompareStrategiesResponse)(compare_strategies)
router.post("/validate-spec", response_model=V2ValidateSpecResponse)(validate_strategy_spec)
router.post("/backtest", response_model=V2BacktestResponse)(run_v2_causal_backtest)
router.get("/mortality", response_model=MortalityLogResponse)(get_strategy_mortality_log)
router.post("/factor-lab/evaluate", response_model=V2FactorLabResponse)(evaluate_v2_factor_lab)
router.post("/mortality/retire", response_model=V2MortalityCascadeResponse)(retire_v2_strategy_mortality_cascade)
router.post("/signals/emit-a09", response_model=V2A09SignalEmitResponse)(emit_v2_a09_signal)
router.post("/nl-draft", response_model=V2NlDraftResponse)(create_v2_nl_strategy_draft)
router.post("/plateau", response_model=V2PlateauResponse)(run_v2_parameter_plateau)
router.get("/signals/a09", response_model=V2A09OpportunityListResponse)(list_v2_a09_opportunities)
router.post("/verify-12stage", response_model=V2TwelveStageVerifyResponse)(verify_v2_strategy_12stage)
router.get("/verify-12stage/latest", response_model=V2TwelveStageLatestResponse)(get_latest_v2_12stage_report)
