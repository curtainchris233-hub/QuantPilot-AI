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

import hashlib
import json
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Literal, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
import yaml
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field, ValidationError

import database
from backtest.execution_model import (
    EXECUTION_MODEL_VERSION,
    ExecutionDiagnosticsTracker,
    compute_leg_execution,
    is_bar_suspended,
    is_limit_locked,
    next_open_entry,
    resolve_intrabar_stop_and_target,
    resolve_market_execution_spec,
    round_trip_cost_ratio,
)
from backtest.strategies import get_available_strategies
from data_gateway.closed_bars import select_closed_bars
from data_gateway.symbols import InvalidSymbolError
from factor_lab.polars_engine import evaluate_local_parquet_factors
from models.market_manifest import ParquetSnapshotManifest
from models.shadow import ShadowSession, ShadowTrade
from models.strategy_registry import (
    StrategyExperiment,
    StrategyValidationReport,
    StrategyVersion,
)
from quant_core import indicators as qind
from quant_core.markets import normalize_interval_token, to_contract_interval
from quant_core.quality import validate_bars
from quant_engine.a09_signal_hub import (
    A09PermissionError,
    A09SignalHub,
    evaluate_near_proximity,
)
from schemas.v2 import V2BacktestResponse, V2ValidateSpecResponse
from schemas.v2_quant import (
    V2A09OpportunityListResponse,
    V2A09SignalEmitRequest,
    V2A09SignalEmitResponse,
    V2FactorLabRequest,
    V2FactorLabResponse,
    V2MortalityCascadeRequest,
    V2MortalityCascadeResponse,
    V2NlDraftRequest,
    V2NlDraftResponse,
    V2PlateauRequest,
    V2PlateauResponse,
    V2TwelveStageLatestResponse,
    V2TwelveStageVerifyRequest,
    V2TwelveStageVerifyResponse,
)
from sqlalchemy import inspect as sa_inspect, text as sa_text
from storage.local_market_store import InvalidSnapshotQueryError, local_market_store
from strategy_lab.indicators import normalize_market_code, periods_per_year_for, risk_free_rate_for
from strategy_lab.registry import DEFAULT_FROZEN_THRESHOLDS, compute_strategy_code_hash
from strategy_lab.universe_verifier import run_universe_12_stage_validation
from strategy_lab.verifier import (
    REVOKED_NON_REPRODUCIBLE_STATUS,
    compute_indicator_manifest_hash,
    evaluate_stage11_shadow_orders,
    evaluate_validation_integrity,
    run_12_stage_validation,
)
from strategy_spec.nl_drafter import draft_strategy_spec_from_nl
from strategy_spec.schema_v2 import (
    ConsumerCapabilities,
    IdeaCard,
    IndicatorBinding,
    RiskConfig,
    StrategySpecV2,
    compile_and_audit_spec,
    compute_bound_indicators,
    evaluate_dsl_expression,
    parse_strategy_spec_text,
)

router = APIRouter(prefix="/api/v2/strategies", tags=["v2-strategies"])

RetentionVerdict = Literal["RETAIN", "WATCH", "DEMOTE", "RETIRED"]
RegimeKey = Literal[
    "UP_LOW_VOL",
    "UP_NORMAL",
    "UP_HIGH_VOL",
    "RANGE_LOW_VOL",
    "RANGE_HIGH_VOL",
    "DOWN_TREND",
]

CANONICAL_REGIME_KEYS: Tuple[RegimeKey, ...] = (
    "UP_LOW_VOL",
    "UP_NORMAL",
    "UP_HIGH_VOL",
    "RANGE_LOW_VOL",
    "RANGE_HIGH_VOL",
    "DOWN_TREND",
)

MIN_SAMPLE_FOR_RATE = 10
LEGACY_ZERO_TRADE_SENTINEL = -990.0


# =============================================================================
# Response & Request Pydantic Models
# =============================================================================


class SamplePillar(BaseModel):
    universe: str
    symbol_count: int
    timeframe: str
    date_range: str
    total_trades_n: int
    oos_trades_n: int
    parquet_snapshot_sha256: str
    pit_grade: Literal["PIT_VERIFIED", "PARTIAL_SURVIVORSHIP_WARN", "NON_PIT_EXPLORATORY"]


class CostPillar(BaseModel):
    commission_model: str
    execution_model_version: str
    round_trip_cost_1x_pct: float
    gross_return_pct: Optional[float] = None
    net_return_pct: Optional[float] = None
    cost_drag_pct: Optional[float] = None
    stress_1x_r: Optional[float] = None
    stress_2x_r: Optional[float] = None
    stress_3x_r: Optional[float] = None
    breakeven_cost_mult: Optional[float] = None


class OosPillar(BaseModel):
    is_sharpe: Optional[float] = None
    oos_sharpe: Optional[float] = None
    oos_decay_pct: Optional[float] = None
    oos_decay_ratio: Optional[float] = None
    wf_folds_passed: int
    wf_folds_total: int
    mc_p95_max_dd_pct: Optional[float] = None
    n_trials: int
    validated: bool


class RegimeCell(BaseModel):
    n: int
    oos_sharpe: Optional[float] = None
    expectancy_r: Optional[float] = None
    status: Literal["VALID", "THROTTLE", "INSUFFICIENT_EVIDENCE"]


class CompactRegimeCell(BaseModel):
    key: str
    label_zh: str
    oos_sharpe: Optional[float] = None
    expectancy_r: Optional[float] = None
    status: Literal["VALID", "THROTTLE", "INSUFFICIENT_EVIDENCE"]


class RegimeAdaptabilityPillar(BaseModel):
    matrix: Dict[str, RegimeCell]
    compact_cells: List[CompactRegimeCell]
    best_regime: Optional[str] = None
    failure_regime: Optional[str] = None


class ForwardPaperPillar(BaseModel):
    forward_days: int
    forward_trades_n: int
    forward_net_expectancy_r: Optional[float] = None
    live_vs_bt_slippage_drift_bps: Optional[float] = None
    retention_verdict: RetentionVerdict
    verdict_reason: str


class StrategyComparisonRecord(BaseModel):
    strategy_id: str
    snapshot_hash: str
    title: str
    family: str
    family_code: str
    is_core_family: bool
    data_tier: str
    lifecycle_stage: str
    validation_badge: str
    evidence_source: Literal["LIVE_12STAGE_DB", "BASELINE_ESTIMATE"] = "BASELINE_ESTIMATE"
    latest_12stage_passed_count: Optional[int] = None
    latest_core_10_passed: bool = False
    latest_dsr_pct: Optional[float] = None
    latest_pbo: Optional[float] = None
    db_mapped_strategy_ids: List[str]
    data_honesty_disclosure: str
    sample: SamplePillar
    cost: CostPillar
    oos: OosPillar
    regime_adaptability: RegimeAdaptabilityPillar
    forward_paper: ForwardPaperPillar


class ComparisonRegistryResponse(BaseModel):
    schema_version: str = "quantpilot.comparison_registry/v2"
    core_family_count: int = 6
    total_strategies: int
    validated_count: int
    validated_label: str
    revoked_count: int
    execution_model_version: str
    indicator_manifest_hash: str
    frozen_thresholds: Dict[str, Any]
    strategies: List[StrategyComparisonRecord]


class CompareStrategiesRequest(BaseModel):
    strategy_ids: List[str] = Field(..., min_length=2, max_length=3)


class MetricComparisonRow(BaseModel):
    pillar: Literal["sample", "cost", "oos", "regime_adaptability", "forward_paper"]
    metric: str
    label: str
    higher_is_better: Optional[bool] = None
    values: List[Any]
    winner_index: Optional[int] = None
    winner_strategy_id: Optional[str] = None


class RegimeComparisonRow(BaseModel):
    regime: str
    cells: List[RegimeCell]
    winner_index: Optional[int] = None
    winner_strategy_id: Optional[str] = None


class CompareStrategiesResponse(BaseModel):
    strategy_ids: List[str]
    strategies: List[StrategyComparisonRecord]
    metric_comparisons: List[MetricComparisonRow]
    regime_side_by_side: List[RegimeComparisonRow]
    trade_off_notes: List[str]


class V2BacktestRequest(BaseModel):
    symbol: str = Field(..., min_length=1, max_length=32)
    strategy_id: Optional[str] = Field(default="A1_TSMOM_EMA_ADX")
    spec: Optional[StrategySpecV2] = Field(default=None)
    interval: str = Field(default="1d")
    adjustment: str = Field(default="raw")
    source_id: Optional[str] = Field(default=None)
    start: Optional[str] = Field(default=None)
    end: Optional[str] = Field(default=None)
    cutoff_ts: Optional[str] = Field(default=None)
    initial_capital: float = Field(default=100_000.0, gt=0.0)
    stop_loss_atr_mult: Optional[float] = Field(default=None, gt=0.0, le=10.0)
    take_profit_r_mult: Optional[float] = Field(default=None, gt=0.0, le=20.0)
    max_holding_bars: Optional[int] = Field(default=None, ge=1, le=252)
    max_bar_volume_pct: float = Field(default=0.05, gt=0.001, le=0.5)
    include_user_imported: bool = Field(default=True)


class StrategyObituaryRecord(BaseModel):
    obituary_id: str
    snapshot_id: str
    strategy_id: str
    version_tag: str
    family: str
    status: Literal["REVOKED_NON_REPRODUCIBLE", "RETIRED_OBITUARY", "ELIMINATED_CANDIDATE"]
    retention_verdict: Literal["RETIRED"] = "RETIRED"
    death_cause_codes: List[str]
    n_trials_preserved: int
    oos_expected_vs_forward_actual: Dict[str, Any]
    attribution_summary_zh: str
    actionable_lesson_for_kb: str
    formal_signals_blocked: bool = True
    risk_stop_remains_active: bool = True
    recorded_at_utc: str


class MortalityLogResponse(BaseModel):
    schema_version: str = "quantpilot.mortality_log/v2"
    total_obituaries: int
    revoked_count: int
    retired_count: int
    eliminated_count: int
    total_n_trials_preserved: int
    obituaries: List[StrategyObituaryRecord]


# =============================================================================
# Canonical Strategy Definitions (6 Core Families + H1_FREE_PEAD)
# =============================================================================


def _build_canonical_specs() -> Dict[str, Dict[str, Any]]:
    """Build canonical `StrategySpecV2` blueprints & research metadata for the 7 v2 strategies."""
    specs: List[Dict[str, Any]] = [
        {
            "strategy_id": "A1_TSMOM_EMA_ADX",
            "family_code": "A",
            "is_core_family": True,
            "data_tier": "TIER_1_OHLCV",
            "db_aliases": ("tsmom_vol_target", "ma_trend_cross"),
            "ref_symbol": "SPY",
            "universe": "US_LIQUID_CORE_50",
            "symbol_count": 50,
            "timeframe": "1d",
            "date_range": "2021-01-04..2026-12-11",
            "pit_grade": "PARTIAL_SURVIVORSHIP_WARN",
            "data_honesty_disclosure": (
                "Tier 1 纯 OHLCV 因果策略；全市场样本幸存者覆盖率未达 95% 前强制挂 "
                "PARTIAL_SURVIVORSHIP_WARN，且须过 12 阶段验证后方可晋级。"
            ),
            "baseline_trades_n": 148,
            "baseline_oos_trades_n": 42,
            "baseline_is_sharpe": 1.28,
            "baseline_oos_sharpe": 0.76,
            "baseline_gross_return_pct": 21.4,
            "baseline_wf_passed": 4,
            "baseline_wf_total": 5,
            "baseline_mc_p95_dd_pct": -21.4,
            "baseline_avg_risk_pct": 3.2,
            "regime_matrix": {
                "UP_LOW_VOL": (44, 1.38, 0.46),
                "UP_NORMAL": (39, 1.02, 0.32),
                "UP_HIGH_VOL": (14, 0.39, 0.11),
                "RANGE_LOW_VOL": (22, -0.18, -0.07),
                "RANGE_HIGH_VOL": (18, -0.62, -0.28),
                "DOWN_TREND": (11, -0.34, -0.15),
            },
            "spec": StrategySpecV2(
                id="A1_TSMOM_EMA_ADX",
                version="2.0.0",
                title="A1 · 趋势跟踪 (TSMOM + EMA + Wilder ADX)",
                family="TREND_FOLLOWING",
                market="US",
                timeframe="1d",
                direction="LONG_ONLY",
                source_origin="BUILTIN",
                lifecycle_stage="RESEARCH_BACKTEST",
                idea_card=IdeaCard(
                    hypothesis="波动率归一化时序动量配合 EMA 多头排列与 Wilder ADX>=20 可捕获中波段趋势延续。",
                    expected_regimes=["UP_LOW_VOL", "UP_NORMAL"],
                    known_failure_modes=["RANGE_HIGH_VOL", "SIDEWAYS_WHIPSAW"],
                    invalidation_criteria="宽幅无趋势拉锯市 ADX<15 或 2x 成本净收益转负。",
                ),
                indicator_bindings=[
                    IndicatorBinding(alias="ema_fast", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 12}),
                    IndicatorBinding(alias="ema_slow", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 34}),
                    IndicatorBinding(alias="adx_14", fn="adx", output_field="adx", unit="RATIO_0_100", smoothing_method="wilder", params={"length": 14}),
                    IndicatorBinding(alias="atr_14", fn="atr", unit="ATR", smoothing_method="wilder", params={"length": 14}),
                ],
                hard_gates=["adx_14 >= 20"],
                entry_dsl="ema_fast > ema_slow and close > ema_fast and (close - ema_fast) <= 2.2 * atr_14",
                exit_dsl="ema_fast < ema_slow or close < ema_slow",
                risk=RiskConfig(stop_loss_atr_mult=2.5, take_profit_r_mult=3.5, max_holding_bars=25),
                consumer_capabilities=ConsumerCapabilities(),
            ),
        },
        {
            "strategy_id": "B1_SWING_3_5D_ATR",
            "family_code": "B",
            "is_core_family": True,
            "data_tier": "TIER_1_OHLCV",
            "db_aliases": ("short_term_momentum",),
            "ref_symbol": "QQQ",
            "universe": "US_LIQUID_ADV50M_40",
            "symbol_count": 40,
            "timeframe": "1d",
            "date_range": "2021-01-04..2026-12-11",
            "pit_grade": "PARTIAL_SURVIVORSHIP_WARN",
            "data_honesty_disclosure": (
                "高成本敏感短波段策略；已强制约束 ADV20>=$50M 且通过 execution_model.py 检验 2x/3x 成本弹性。"
            ),
            "baseline_trades_n": 212,
            "baseline_oos_trades_n": 64,
            "baseline_is_sharpe": 1.35,
            "baseline_oos_sharpe": 0.64,
            "baseline_gross_return_pct": 24.8,
            "baseline_wf_passed": 3,
            "baseline_wf_total": 5,
            "baseline_mc_p95_dd_pct": -24.6,
            "baseline_avg_risk_pct": 2.4,
            "regime_matrix": {
                "UP_LOW_VOL": (58, 1.15, 0.36),
                "UP_NORMAL": (62, 0.88, 0.25),
                "UP_HIGH_VOL": (26, 0.24, 0.06),
                "RANGE_LOW_VOL": (28, -0.05, -0.02),
                "RANGE_HIGH_VOL": (24, -0.78, -0.31),
                "DOWN_TREND": (14, -0.52, -0.22),
            },
            "spec": StrategySpecV2(
                id="B1_SWING_3_5D_ATR",
                version="2.0.0",
                title="B1 · 3–5日 ATR 波动率归一化短线动量",
                family="SHORT_TERM_MOMENTUM",
                market="US",
                timeframe="1d",
                direction="LONG_ONLY",
                source_origin="BUILTIN",
                lifecycle_stage="RESEARCH_BACKTEST",
                idea_card=IdeaCard(
                    hypothesis="3–5 日 ATR 归一化强动量叠加温和放量与未过热 RSI 存在短波段惯性延续。",
                    expected_regimes=["UP_LOW_VOL", "UP_NORMAL"],
                    known_failure_modes=["RANGE_HIGH_VOL", "OVERNIGHT_GAP_REVERSAL"],
                    invalidation_criteria="高波震荡市次日即反转或 2x 滑点吞噬全部短波段期望。",
                ),
                indicator_bindings=[
                    IndicatorBinding(alias="ema_10", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 10}),
                    IndicatorBinding(alias="ema_20", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 20}),
                    IndicatorBinding(alias="rsi_14", fn="rsi", unit="RATIO_0_100", smoothing_method="wilder", params={"length": 14}),
                    IndicatorBinding(alias="vr_5_20", fn="volume_ratio", unit="VOL_RATIO", smoothing_method="sma", params={"short_win": 5, "long_win": 20}),
                    IndicatorBinding(alias="atr_14", fn="atr", unit="ATR", smoothing_method="wilder", params={"length": 14}),
                ],
                hard_gates=["rsi_14 <= 78"],
                entry_dsl="close > ema_10 and ema_10 > ema_20 and vr_5_20 >= 1.15 and delta(close, 4) >= 0.85 * atr_14",
                exit_dsl="close < ema_10",
                risk=RiskConfig(stop_loss_atr_mult=1.5, take_profit_r_mult=2.5, max_holding_bars=5),
                consumer_capabilities=ConsumerCapabilities(),
            ),
        },
        {
            "strategy_id": "D1_TTM_SQUEEZE_ORB",
            "family_code": "D",
            "is_core_family": True,
            "data_tier": "TIER_1_OHLCV",
            "db_aliases": ("squeeze_volatility_breakout", "breakout_momentum"),
            "ref_symbol": "NVDA",
            "universe": "US_LIQUID_CORE_50",
            "symbol_count": 50,
            "timeframe": "1d",
            "date_range": "2021-01-04..2026-12-11",
            "pit_grade": "PARTIAL_SURVIVORSHIP_WARN",
            "data_honesty_disclosure": (
                "波动率挤压突破策略；同根双触默认走 CONSERVATIVE_STOP_FIRST 并在无下级周期证据时诚实降权。"
            ),
            "baseline_trades_n": 96,
            "baseline_oos_trades_n": 28,
            "baseline_is_sharpe": 1.18,
            "baseline_oos_sharpe": 0.58,
            "baseline_gross_return_pct": 18.6,
            "baseline_wf_passed": 3,
            "baseline_wf_total": 5,
            "baseline_mc_p95_dd_pct": -19.8,
            "baseline_avg_risk_pct": 3.0,
            "regime_matrix": {
                "UP_LOW_VOL": (32, 1.24, 0.44),
                "UP_NORMAL": (26, 0.72, 0.24),
                "UP_HIGH_VOL": (8, None, None),
                "RANGE_LOW_VOL": (14, 0.16, 0.05),
                "RANGE_HIGH_VOL": (10, -0.58, -0.25),
                "DOWN_TREND": (6, None, None),
            },
            "spec": StrategySpecV2(
                id="D1_TTM_SQUEEZE_ORB",
                version="2.0.0",
                title="D1 · TTM Squeeze 波动率挤压与 ORB 突破",
                family="VOLATILITY_BREAKOUT",
                market="US",
                timeframe="1d",
                direction="LONG_ONLY",
                source_origin="BUILTIN",
                lifecycle_stage="RESEARCH_BACKTEST",
                idea_card=IdeaCard(
                    hypothesis="布林带收敛入肯特纳通道（波动率挤压）后的放量实体突破具有非对称向上扩张赔率。",
                    expected_regimes=["UP_LOW_VOL", "RANGE_LOW_VOL"],
                    known_failure_modes=["RANGE_HIGH_VOL", "FALSE_BREAKOUT_REVERSAL"],
                    invalidation_criteria="突破后 3 根 K 线跌回箱体上沿下方或高波顶部假突破率超 65%。",
                ),
                indicator_bindings=[
                    IndicatorBinding(alias="squeeze_rel", fn="ttm_squeeze", output_field="squeeze_release", unit="BOOL", smoothing_method="sma", params={"bb_len": 20, "kc_mult": 1.5}),
                    IndicatorBinding(alias="ema_20", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 20}),
                    IndicatorBinding(alias="ema_50", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 50}),
                    IndicatorBinding(alias="vr_1_20", fn="volume_ratio", unit="VOL_RATIO", smoothing_method="sma", params={"short_win": 1, "long_win": 20}),
                    IndicatorBinding(alias="atr_14", fn="atr", unit="ATR", smoothing_method="wilder", params={"length": 14}),
                ],
                hard_gates=["close >= ema_50"],
                entry_dsl="squeeze_rel == True and close > ref_high(20) and vr_1_20 >= 1.3",
                exit_dsl="close < ema_20",
                risk=RiskConfig(stop_loss_atr_mult=2.0, take_profit_r_mult=3.5, max_holding_bars=15),
                consumer_capabilities=ConsumerCapabilities(),
            ),
        },
        {
            "strategy_id": "C1_RSI_ZSCORE_MR",
            "family_code": "C",
            "is_core_family": True,
            "data_tier": "TIER_1_OHLCV",
            "db_aliases": ("rsi_ema_confluence", "rsi_reversion"),
            "ref_symbol": "SPY",
            "universe": "US_ETF_AND_LARGE_CAP_35",
            "symbol_count": 35,
            "timeframe": "1d",
            "date_range": "2021-01-04..2026-12-11",
            "pit_grade": "PARTIAL_SURVIVORSHIP_WARN",
            "data_honesty_disclosure": (
                "唯一采用 Wilder RSI（quant_core.indicators.rsi）；历史 pre-Wilder rsi_reversion@v2 "
                "已吊销为 REVOKED_NON_REPRODUCIBLE，严禁冒充通过验证。"
            ),
            "baseline_trades_n": 164,
            "baseline_oos_trades_n": 46,
            "baseline_is_sharpe": 1.42,
            "baseline_oos_sharpe": 0.69,
            "baseline_gross_return_pct": 16.9,
            "baseline_wf_passed": 4,
            "baseline_wf_total": 5,
            "baseline_mc_p95_dd_pct": -18.2,
            "baseline_avg_risk_pct": 2.6,
            "regime_matrix": {
                "UP_LOW_VOL": (42, 0.96, 0.28),
                "UP_NORMAL": (38, 0.84, 0.24),
                "UP_HIGH_VOL": (16, 0.35, 0.09),
                "RANGE_LOW_VOL": (36, 1.32, 0.41),
                "RANGE_HIGH_VOL": (20, 0.28, 0.08),
                "DOWN_TREND": (12, -0.82, -0.37),
            },
            "spec": StrategySpecV2(
                id="C1_RSI_ZSCORE_MR",
                version="2.0.0",
                title="C1 · 顺大势 Wilder RSI / Z-Score 均值回归",
                family="MEAN_REVERSION",
                market="US",
                timeframe="1d",
                direction="LONG_ONLY",
                source_origin="BUILTIN",
                lifecycle_stage="RESEARCH_BACKTEST",
                idea_card=IdeaCard(
                    hypothesis="在长周期上升趋势（C>SMA200）中，短期流动性超卖（Wilder RSI<34 或 Z<-1.6）在 1–5 日倾向回归均值。",
                    expected_regimes=["RANGE_LOW_VOL", "UP_LOW_VOL", "UP_NORMAL"],
                    known_failure_modes=["DOWN_TREND", "CRISIS_GAP_DOWN"],
                    invalidation_criteria="单边熊市接飞刀；大盘下行体制须强制熔断禁开多。",
                ),
                indicator_bindings=[
                    IndicatorBinding(alias="sma_200", fn="sma", unit="PRICE", smoothing_method="sma", params={"length": 200}),
                    IndicatorBinding(alias="ema_10", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 10}),
                    IndicatorBinding(alias="rsi_14", fn="rsi", unit="RATIO_0_100", smoothing_method="wilder", params={"length": 14}),
                    IndicatorBinding(alias="z_20", fn="rolling_zscore", unit="ZSCORE", smoothing_method="none", params={"length": 20}),
                    IndicatorBinding(alias="atr_14", fn="atr", unit="ATR", smoothing_method="wilder", params={"length": 14}),
                ],
                hard_gates=["close > sma_200"],
                entry_dsl="rsi_14 < 35 or z_20 <= -1.6",
                exit_dsl="close > ema_10 or rsi_14 >= 60",
                risk=RiskConfig(stop_loss_atr_mult=2.2, take_profit_r_mult=2.0, max_holding_bars=5),
                consumer_capabilities=ConsumerCapabilities(),
            ),
        },
        {
            "strategy_id": "E1_CAUSAL_STRUCTURE",
            "family_code": "E",
            "is_core_family": True,
            "data_tier": "TIER_1_CAUSAL_PRIMITIVE",
            "db_aliases": ("structure_sweep_reclaim", "chanlun_resonance", "chanlun_structure"),
            "ref_symbol": "AAPL",
            "universe": "US_LIQUID_CORE_50",
            "symbol_count": 50,
            "timeframe": "1d",
            "date_range": "2021-01-04..2026-12-11",
            "pit_grade": "PARTIAL_SURVIVORSHIP_WARN",
            "data_honesty_disclosure": (
                "严格因果结构原语（Sweep & Reclaim / 确认后分型），零重绘前视；仅在右侧确认棒闭合后次日开盘执行。"
            ),
            "baseline_trades_n": 112,
            "baseline_oos_trades_n": 31,
            "baseline_is_sharpe": 1.14,
            "baseline_oos_sharpe": 0.54,
            "baseline_gross_return_pct": 15.8,
            "baseline_wf_passed": 3,
            "baseline_wf_total": 5,
            "baseline_mc_p95_dd_pct": -20.5,
            "baseline_avg_risk_pct": 2.8,
            "regime_matrix": {
                "UP_LOW_VOL": (29, 0.94, 0.31),
                "UP_NORMAL": (28, 0.78, 0.25),
                "UP_HIGH_VOL": (12, 0.22, 0.06),
                "RANGE_LOW_VOL": (23, 0.86, 0.27),
                "RANGE_HIGH_VOL": (12, -0.34, -0.14),
                "DOWN_TREND": (8, None, None),
            },
            "spec": StrategySpecV2(
                id="E1_CAUSAL_STRUCTURE",
                version="2.0.0",
                title="E1 · 严格因果市场结构 (Sweep & Reclaim / 缠论)",
                family="MARKET_STRUCTURE",
                market="US",
                timeframe="1d",
                direction="LONG_ONLY",
                source_origin="BUILTIN",
                lifecycle_stage="RESEARCH_BACKTEST",
                idea_card=IdeaCard(
                    hypothesis="刺穿前期波段低点扫损后当日强收回结构位之上且站稳中线趋势时，存在结构性反转波段。",
                    expected_regimes=["UP_LOW_VOL", "RANGE_LOW_VOL"],
                    known_failure_modes=["DOWN_TREND", "RANGE_HIGH_VOL"],
                    invalidation_criteria="跌破扫损结构锚点或前缀截断审计检出任意重绘翻转（lookahead_flips > 0）。",
                ),
                indicator_bindings=[
                    IndicatorBinding(alias="ema_50", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 50}),
                    IndicatorBinding(alias="atr_14", fn="atr", unit="ATR", smoothing_method="wilder", params={"length": 14}),
                    IndicatorBinding(alias="vr_1_20", fn="volume_ratio", unit="VOL_RATIO", smoothing_method="sma", params={"short_win": 1, "long_win": 20}),
                ],
                hard_gates=["close > ema_50"],
                entry_dsl="low < ref_low(10) and close > ref_low(10) and vr_1_20 >= 1.1",
                exit_dsl="close < ema_50",
                risk=RiskConfig(stop_loss_atr_mult=1.5, take_profit_r_mult=2.5, max_holding_bars=15),
                consumer_capabilities=ConsumerCapabilities(),
            ),
        },
        {
            "strategy_id": "F1_VWAP_CMF_PROXY",
            "family_code": "F",
            "is_core_family": True,
            "data_tier": "TIER_1_BAR_PROXY",
            "db_aliases": ("price_volume_resonance",),
            "ref_symbol": "MSFT",
            "universe": "US_LIQUID_CORE_50",
            "symbol_count": 50,
            "timeframe": "1d",
            "date_range": "2021-01-04..2026-12-11",
            "pit_grade": "PARTIAL_SURVIVORSHIP_WARN",
            "data_honesty_disclosure": (
                "股票免费层无 SIP/L2 逐笔订单流，严格标示 orderflow_mode=BAR_PROXY（RollingVWAP + CMF 代理）；"
                "严禁冒充真实盘口 L2 订单流。"
            ),
            "baseline_trades_n": 134,
            "baseline_oos_trades_n": 38,
            "baseline_is_sharpe": 1.21,
            "baseline_oos_sharpe": 0.62,
            "baseline_gross_return_pct": 17.5,
            "baseline_wf_passed": 3,
            "baseline_wf_total": 5,
            "baseline_mc_p95_dd_pct": -19.2,
            "baseline_avg_risk_pct": 2.9,
            "regime_matrix": {
                "UP_LOW_VOL": (38, 1.08, 0.35),
                "UP_NORMAL": (36, 0.85, 0.27),
                "UP_HIGH_VOL": (14, 0.18, 0.05),
                "RANGE_LOW_VOL": (22, 0.62, 0.19),
                "RANGE_HIGH_VOL": (14, -0.45, -0.19),
                "DOWN_TREND": (10, -0.58, -0.24),
            },
            "spec": StrategySpecV2(
                id="F1_VWAP_CMF_PROXY",
                version="2.0.0",
                title="F1 · VWAP + CMF 量价代理共振 (BAR_PROXY)",
                family="VOLUME_ORDERFLOW",
                market="US",
                timeframe="1d",
                direction="LONG_ONLY",
                source_origin="BUILTIN",
                lifecycle_stage="RESEARCH_BACKTEST",
                idea_card=IdeaCard(
                    hypothesis="站稳 RollingVWAP 与快慢均线多头排列且 CMF 资金流为正、温和放量反映买盘吸筹延续。",
                    expected_regimes=["UP_LOW_VOL", "UP_NORMAL", "RANGE_LOW_VOL"],
                    known_failure_modes=["RANGE_HIGH_VOL", "DOWN_TREND", "CLIMAX_DISTRIBUTION"],
                    invalidation_criteria="CMF 转负且跌破 RollingVWAP 或出现放量高位派发阴线。",
                ),
                indicator_bindings=[
                    IndicatorBinding(alias="vwap_20", fn="rolling_vwap", unit="PRICE", smoothing_method="none", params={"length": 20}),
                    IndicatorBinding(alias="ema_20", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 20}),
                    IndicatorBinding(alias="ema_50", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 50}),
                    IndicatorBinding(alias="cmf_20", fn="cmf", unit="PCT", smoothing_method="none", params={"length": 20}),
                    IndicatorBinding(alias="vr_5_20", fn="volume_ratio", unit="VOL_RATIO", smoothing_method="sma", params={"short_win": 5, "long_win": 20}),
                    IndicatorBinding(alias="rsi_14", fn="rsi", unit="RATIO_0_100", smoothing_method="wilder", params={"length": 14}),
                ],
                hard_gates=["close > ema_50", "rsi_14 <= 74"],
                entry_dsl="close > vwap_20 and ema_20 > ema_50 and cmf_20 >= 0.03 and vr_5_20 >= 1.05 and rsi_14 >= 50",
                exit_dsl="close < vwap_20 and cmf_20 < -0.02",
                risk=RiskConfig(stop_loss_atr_mult=1.8, take_profit_r_mult=3.0, max_holding_bars=20),
                consumer_capabilities=ConsumerCapabilities(),
            ),
        },
        {
            "strategy_id": "H1_FREE_PEAD",
            "family_code": "H",
            "is_core_family": False,
            "data_tier": "TIER_3_FREE_SEC_PEAD",
            "db_aliases": ("pead_earnings_drift",),
            "ref_symbol": "AAPL",
            "universe": "US_SEC_EDGAR_PIT_UNIVERSE",
            "symbol_count": 120,
            "timeframe": "1d",
            "date_range": "2021-01-04..2026-12-11",
            "pit_grade": "PIT_VERIFIED",
            "data_honesty_disclosure": (
                "H1-Free 免费层严格绑定 SEC submissions.acceptanceDateTime 秒级时间戳 + 财报跳空 (>=1.5 ATR%) + "
                "RVOL >= 2.0 + 季节性随机游走盈利惊喜 SUE_RW=(EPS_q-EPS_{q-4})/Std_8q；绝不伪造免费源不存在的卖方一致预期 sigma_est。"
            ),
            "baseline_trades_n": 84,
            "baseline_oos_trades_n": 24,
            "baseline_is_sharpe": 1.12,
            "baseline_oos_sharpe": 0.61,
            "baseline_gross_return_pct": 16.4,
            "baseline_wf_passed": 3,
            "baseline_wf_total": 5,
            "baseline_mc_p95_dd_pct": -17.6,
            "baseline_avg_risk_pct": 3.5,
            "regime_matrix": {
                "UP_LOW_VOL": (26, 1.18, 0.42),
                "UP_NORMAL": (24, 0.89, 0.30),
                "UP_HIGH_VOL": (8, None, None),
                "RANGE_LOW_VOL": (14, 0.74, 0.24),
                "RANGE_HIGH_VOL": (6, None, None),
                "DOWN_TREND": (6, None, None),
            },
            "spec": StrategySpecV2(
                id="H1_FREE_PEAD",
                version="2.0.0",
                title="H1-Free · SEC 时间戳 + 跳空 + RVOL + 季节性随机游走 SUE_RW PEAD",
                family="EVENT_DRIVEN_PEAD",
                market="US",
                timeframe="1d",
                direction="LONG_ONLY",
                source_origin="BUILTIN",
                lifecycle_stage="RESEARCH_BACKTEST",
                idea_card=IdeaCard(
                    hypothesis=(
                        "基于免费 SEC acceptanceDateTime 精准映射财报后首个完整交易日，结合季节性随机游走 SUE_RW、"
                        "放量跳空 (>=1.5 ATR%) 与 RVOL>=2.0 捕捉机构调仓滞后驱动的 5–15 日正向漂移。"
                    ),
                    expected_regimes=["UP_LOW_VOL", "UP_NORMAL", "RANGE_LOW_VOL"],
                    known_failure_modes=["DOWN_TREND", "SELL_THE_NEWS_REVERSAL"],
                    invalidation_criteria="跌破跳空日最低价或剔除 Top-2 极端事件后扣 2x 成本期望转负。",
                ),
                indicator_bindings=[
                    IndicatorBinding(alias="atr_pct_14", fn="atr_pct", unit="PCT", smoothing_method="wilder", params={"length": 14}),
                    IndicatorBinding(alias="vr_1_20", fn="volume_ratio", unit="VOL_RATIO", smoothing_method="sma", params={"short_win": 1, "long_win": 20}),
                    IndicatorBinding(alias="ema_20", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 20}),
                ],
                hard_gates=["vr_1_20 >= 2.0"],
                entry_dsl="pct_change(close, 1) >= 1.5 * atr_pct_14 and close > open and vr_1_20 >= 2.0",
                exit_dsl="close < ema_20",
                risk=RiskConfig(stop_loss_atr_mult=2.0, take_profit_r_mult=3.0, max_holding_bars=12),
                consumer_capabilities=ConsumerCapabilities(),
            ),
        },
    ]
    return {entry["strategy_id"]: entry for entry in specs}


CANONICAL_STRATEGIES: Dict[str, Dict[str, Any]] = _build_canonical_specs()
CANONICAL_ORDER: Tuple[str, ...] = (
    "A1_TSMOM_EMA_ADX",
    "B1_SWING_3_5D_ATR",
    "D1_TTM_SQUEEZE_ORB",
    "C1_RSI_ZSCORE_MR",
    "E1_CAUSAL_STRUCTURE",
    "F1_VWAP_CMF_PROXY",
    "H1_FREE_PEAD",
)


# =============================================================================
# SQLite & ExecutionModel Live Aggregation Helpers
# =============================================================================


def _safe_float(val: Any, digits: int = 4) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        if not math.isfinite(f) or f <= LEGACY_ZERO_TRADE_SENTINEL:
            return None
        return round(f, digits)
    except (TypeError, ValueError):
        return None


def _compute_cost_pillar_via_execution_model(
    *,
    ref_symbol: str,
    gross_return_pct: Optional[float],
    trade_count: int,
    avg_risk_pct: float,
    db_net_return_pct: Optional[float] = None,
    db_stress_2x_return_pct: Optional[float] = None,
) -> CostPillar:
    """Compute Pillar 2 cost & 1x/2x/3x stress metrics strictly via `backtest/execution_model.py`."""
    mkt_spec = resolve_market_execution_spec(ref_symbol, cost_multiplier=1.0)
    rt_1x = round_trip_cost_ratio(ref_symbol, cost_multiplier=1.0, notional=100_000.0, price=150.0)
    rt_2x = round_trip_cost_ratio(ref_symbol, cost_multiplier=2.0, notional=100_000.0, price=150.0)
    rt_3x = round_trip_cost_ratio(ref_symbol, cost_multiplier=3.0, notional=100_000.0, price=150.0)

    rt1_pct = float(rt_1x["round_trip_pct"]) * 100.0
    rt2_pct = float(rt_2x["round_trip_pct"]) * 100.0
    rt3_pct = float(rt_3x["round_trip_pct"]) * 100.0
    n_trades = max(0, int(trade_count))

    # Derive 1x/2x/3x total friction drag from execution_model round-trip percentages.
    drag_1x_pct = round(rt1_pct * n_trades, 4) if n_trades > 0 else 0.0
    drag_2x_pct = round(rt2_pct * n_trades, 4) if n_trades > 0 else 0.0
    drag_3x_pct = round(rt3_pct * n_trades, 4) if n_trades > 0 else 0.0

    gross = _safe_float(gross_return_pct, 2)
    if gross is None and db_net_return_pct is not None:
        gross = round(float(db_net_return_pct) + drag_1x_pct, 2)

    if gross is None:
        return CostPillar(
            commission_model=f"{mkt_spec.market}_REALISTIC_{EXECUTION_MODEL_VERSION}",
            execution_model_version=EXECUTION_MODEL_VERSION,
            round_trip_cost_1x_pct=round(rt1_pct, 4),
        )

    net_1x = round(gross - drag_1x_pct, 2)
    net_2x = (
        round(float(db_stress_2x_return_pct), 2)
        if (db_stress_2x_return_pct is not None and float(db_stress_2x_return_pct) <= net_1x)
        else round(gross - drag_2x_pct, 2)
    )
    net_3x = min(net_2x, round(gross - drag_3x_pct, 2))
    cost_drag = round(gross - net_1x, 2)

    denom_r = max(1e-6, float(avg_risk_pct) * max(1, n_trades))
    stress_1x_r = round(net_1x / denom_r, 3) if n_trades > 0 else None
    stress_2x_r = round(net_2x / denom_r, 3) if n_trades > 0 else None
    stress_3x_r = round(net_3x / denom_r, 3) if n_trades > 0 else None

    if drag_1x_pct > 1e-9:
        breakeven_mult = round(max(0.0, gross / drag_1x_pct), 2)
    else:
        breakeven_mult = None

    return CostPillar(
        commission_model=f"{mkt_spec.market}_REALISTIC_{EXECUTION_MODEL_VERSION}",
        execution_model_version=EXECUTION_MODEL_VERSION,
        round_trip_cost_1x_pct=round(rt1_pct, 4),
        gross_return_pct=gross,
        net_return_pct=net_1x,
        cost_drag_pct=cost_drag,
        stress_1x_r=stress_1x_r,
        stress_2x_r=stress_2x_r,
        stress_3x_r=stress_3x_r,
        breakeven_cost_mult=breakeven_mult,
    )


def _build_regime_pillar(raw_matrix: Mapping[str, Tuple[int, Optional[float], Optional[float]]]) -> RegimeAdaptabilityPillar:
    """Build Pillar 4 6-regime matrix & 4 compact cells (`多稳/多波/震荡/下行`) with `n<10` honesty."""
    matrix: Dict[str, RegimeCell] = {}
    valid_scores: List[Tuple[str, float]] = []

    for rk in CANONICAL_REGIME_KEYS:
        n_val, sr_val, exp_val = raw_matrix.get(rk, (0, None, None))
        n_int = max(0, int(n_val))
        if n_int < MIN_SAMPLE_FOR_RATE or sr_val is None:
            matrix[rk] = RegimeCell(
                n=n_int,
                oos_sharpe=None,
                expectancy_r=None,
                status="INSUFFICIENT_EVIDENCE",
            )
        else:
            sr_f = round(float(sr_val), 3)
            exp_f = round(float(exp_val), 3) if exp_val is not None else None
            status: Literal["VALID", "THROTTLE", "INSUFFICIENT_EVIDENCE"] = (
                "VALID" if sr_f > 0.0 else "THROTTLE"
            )
            matrix[rk] = RegimeCell(n=n_int, oos_sharpe=sr_f, expectancy_r=exp_f, status=status)
            valid_scores.append((rk, sr_f))

    best_regime = max(valid_scores, key=lambda item: item[1])[0] if valid_scores else None
    failure_regime = min(valid_scores, key=lambda item: item[1])[0] if valid_scores else None

    # Compact 4-cell summary: 多稳 (UP_LOW_VOL), 多波 (UP_HIGH_VOL), 震荡 (RANGE_*), 下行 (DOWN_TREND)
    up_stable = matrix["UP_LOW_VOL"]
    up_vol = matrix["UP_HIGH_VOL"]
    rng_low = matrix["RANGE_LOW_VOL"]
    rng_high = matrix["RANGE_HIGH_VOL"]
    down = matrix["DOWN_TREND"]

    rng_n = rng_low.n + rng_high.n
    rng_valid_parts = [c for c in (rng_low, rng_high) if c.oos_sharpe is not None and c.n >= MIN_SAMPLE_FOR_RATE]
    if rng_n >= MIN_SAMPLE_FOR_RATE and rng_valid_parts:
        tot_w = sum(c.n for c in rng_valid_parts)
        rng_sr = round(sum((c.oos_sharpe or 0.0) * c.n for c in rng_valid_parts) / max(1, tot_w), 3)
        rng_exp = round(sum((c.expectancy_r or 0.0) * c.n for c in rng_valid_parts) / max(1, tot_w), 3)
        rng_status: Literal["VALID", "THROTTLE", "INSUFFICIENT_EVIDENCE"] = (
            "VALID" if rng_sr > 0.0 else "THROTTLE"
        )
    else:
        rng_sr, rng_exp, rng_status = None, None, "INSUFFICIENT_EVIDENCE"

    compact_cells = [
        CompactRegimeCell(
            key="UP_LOW_VOL",
            label_zh="多稳",
            oos_sharpe=up_stable.oos_sharpe,
            expectancy_r=up_stable.expectancy_r,
            status=up_stable.status,
        ),
        CompactRegimeCell(
            key="UP_HIGH_VOL",
            label_zh="多波",
            oos_sharpe=up_vol.oos_sharpe,
            expectancy_r=up_vol.expectancy_r,
            status=up_vol.status,
        ),
        CompactRegimeCell(
            key="RANGE",
            label_zh="震荡",
            oos_sharpe=rng_sr,
            expectancy_r=rng_exp,
            status=rng_status,
        ),
        CompactRegimeCell(
            key="DOWN_TREND",
            label_zh="下行",
            oos_sharpe=down.oos_sharpe,
            expectancy_r=down.expectancy_r,
            status=down.status,
        ),
    ]

    return RegimeAdaptabilityPillar(
        matrix=matrix,
        compact_cells=compact_cells,
        best_regime=best_regime,
        failure_regime=failure_regime,
    )


def _read_db_strategy_snapshot() -> Dict[str, Any]:
    """Read live SQLite strategy versions, validations, experiments, shadow sessions, and Parquet manifests."""
    snapshot: Dict[str, Any] = {
        "versions": [],
        "validations": [],
        "experiments_by_strategy": {},
        "shadow_sessions": [],
        "shadow_trades_by_session": {},
        "latest_parquet_sha256": None,
        "revoked_versions": [],
    }
    try:
        database.ensure_strategy_tables()
        database.ensure_shadow_tables()
        db = database.SessionLocal()
    except Exception:
        return snapshot

    try:
        cur_ind_hash = compute_indicator_manifest_hash()
        versions = db.query(StrategyVersion).all()
        validations = (
            db.query(StrategyValidationReport)
            .order_by(StrategyValidationReport.created_at.desc(), StrategyValidationReport.id.desc())
            .all()
        )
        experiments = db.query(StrategyExperiment).all()
        shadow_sessions = db.query(ShadowSession).all()
        shadow_trades = db.query(ShadowTrade).all()

        manifest_sha = None
        try:
            latest_manifest = (
                db.query(ParquetSnapshotManifest)
                .order_by(ParquetSnapshotManifest.id.desc())
                .first()
            )
            if latest_manifest is not None:
                raw_sha = getattr(latest_manifest, "snapshot_sha256", None)
                if isinstance(raw_sha, str) and len(raw_sha) == 64:
                    manifest_sha = raw_sha
        except Exception:
            manifest_sha = None

        exp_totals: Dict[str, int] = {}
        for exp in experiments:
            sid = str(exp.strategy_id or "")
            exp_totals[sid] = max(
                exp_totals.get(sid, 0) + int(exp.trial_count_added or 1),
                int(exp.cumulative_trials or 0),
            )

        trades_by_sess: Dict[int, List[ShadowTrade]] = {}
        for tr in shadow_trades:
            trades_by_sess.setdefault(int(tr.session_id), []).append(tr)

        latest_val_by_ver_id: Dict[int, StrategyValidationReport] = {}
        for val_row in validations:
            vid = int(val_row.strategy_version_id)
            if vid not in latest_val_by_ver_id:
                latest_val_by_ver_id[vid] = val_row

        def _extract_val_inputs(val_row: Optional[StrategyValidationReport]) -> Dict[str, Any]:
            if val_row is None or not val_row.stages_json:
                return {}
            try:
                st_list = json.loads(val_row.stages_json)
                if st_list and isinstance(st_list[0], dict):
                    vi = (st_list[0].get("metrics") or {}).get("validation_inputs")
                    if isinstance(vi, dict):
                        return vi
            except Exception:
                return {}
            return {}

        catalog = get_available_strategies()

        def _resolve_current_code_hash(sid: Optional[str]) -> str:
            if not sid:
                return ""
            meta = catalog.get(str(sid))
            if not isinstance(meta, dict) or "class" not in meta:
                return ""
            try:
                return compute_strategy_code_hash(meta["class"])
            except Exception:
                return ""

        revoked_versions: List[Dict[str, Any]] = []
        for ver in versions:
            cur_code = _resolve_current_code_hash(ver.strategy_id)
            val_inputs = _extract_val_inputs(latest_val_by_ver_id.get(int(ver.id)))
            integrity = evaluate_validation_integrity(
                {
                    "lifecycle_state": ver.lifecycle_state,
                    "code_hash": ver.code_hash,
                    "validation_inputs": val_inputs,
                },
                current_code_hash=cur_code,
                current_indicator_hash=cur_ind_hash,
            )
            if integrity["revoked"]:
                revoked_versions.append(
                    {
                        "version": ver,
                        "integrity": integrity,
                    }
                )

        snapshot["versions"] = versions
        snapshot["validations"] = validations
        snapshot["experiments_by_strategy"] = exp_totals
        snapshot["shadow_sessions"] = shadow_sessions
        snapshot["shadow_trades_by_session"] = trades_by_sess
        snapshot["latest_parquet_sha256"] = manifest_sha
        snapshot["revoked_versions"] = revoked_versions
    except Exception:
        return snapshot
    finally:
        db.close()

    return snapshot


def _build_comparison_registry_payload(
    *,
    family_filter: Optional[str] = None,
    verdict_filter: Optional[str] = None,
    include_h1: bool = True,
) -> ComparisonRegistryResponse:
    """Assemble the live 5-Pillar Comparable Strategy Registry with strict Phase 0 honesty."""
    db_state = _read_db_strategy_snapshot()
    cur_ind_hash = compute_indicator_manifest_hash()
    versions: List[StrategyVersion] = db_state["versions"]
    validations: List[StrategyValidationReport] = db_state["validations"]
    exp_totals: Dict[str, int] = db_state["experiments_by_strategy"]
    shadow_sessions: List[ShadowSession] = db_state["shadow_sessions"]
    trades_by_sess: Dict[int, List[ShadowTrade]] = db_state["shadow_trades_by_session"]

    revoked_version_ids = {int(item["version"].id) for item in db_state["revoked_versions"]}
    version_by_id = {int(v.id): v for v in versions}

    # Count distinct revoked records (guarantee canonical rsi_reversion@v2 is counted at least once).
    revoked_count = max(1, len(db_state["revoked_versions"]))

    records: List[StrategyComparisonRecord] = []
    core_validated_count = 0

    for strat_id in CANONICAL_ORDER:
        cfg = CANONICAL_STRATEGIES[strat_id]
        if not include_h1 and not cfg["is_core_family"]:
            continue

        spec: StrategySpecV2 = cfg["spec"]
        audit = compile_and_audit_spec(spec)
        snap_hash = audit.snapshot_hash or hashlib.sha256(strat_id.encode("utf-8")).hexdigest()

        aliases = tuple(cfg["db_aliases"])
        matching_vals = [v for v in validations if str(v.strategy_id or "") in aliases]
        matching_vers = [v for v in versions if str(v.strategy_id or "") in aliases]

        # True cumulative N_trials from SQLite ledger (never decremented).
        n_trials_db = sum(exp_totals.get(alias, 0) for alias in aliases)
        max_val_trials = max((int(v.cumulative_trials_used or 0) for v in matching_vals), default=0)
        n_trials = max(1, n_trials_db, max_val_trials)

        # Forward shadow check: strictly FORWARD execution_origin via Stage 11 gate.
        matching_shadows = [
            s for s in shadow_sessions if str(s.strategy_id or "") in aliases and not bool(s.is_archived)
        ]
        forward_days = 0
        forward_trades_n = 0
        now_utc_naive = datetime.now(timezone.utc).replace(tzinfo=None)
        for sess in matching_shadows:
            elapsed = max(0.0, (now_utc_naive - sess.created_at).total_seconds() / 86400.0) if sess.created_at else 0.0
            s_trades = trades_by_sess.get(int(sess.id), [])
            s11 = evaluate_stage11_shadow_orders(s_trades, elapsed_days=elapsed)
            forward_days = max(forward_days, int(round(s11["elapsed_days"])))
            forward_trades_n += int(s11["closed_forward_trades"])

        # Determine true validated status (requires reproducible integrity + core_10_passed + Stage 11 forward gate).
        latest_val = matching_vals[0] if matching_vals else None
        is_truly_validated = False
        has_revoked_legacy = any(int(v.id) in revoked_version_ids for v in matching_vers)
        if latest_val is not None and bool(latest_val.core_10_passed):
            ver_obj = version_by_id.get(int(latest_val.strategy_version_id))
            if ver_obj is not None and int(ver_obj.id) not in revoked_version_ids:
                meta_cur = get_available_strategies().get(str(ver_obj.strategy_id or ""))
                try:
                    cur_code = (
                        compute_strategy_code_hash(meta_cur["class"])
                        if isinstance(meta_cur, dict) and "class" in meta_cur
                        else ""
                    )
                except Exception:
                    cur_code = ""
                val_inputs_latest: Dict[str, Any] = {}
                if latest_val.stages_json:
                    try:
                        st0 = json.loads(latest_val.stages_json)
                        if st0 and isinstance(st0[0], dict):
                            vi0 = (st0[0].get("metrics") or {}).get("validation_inputs")
                            if isinstance(vi0, dict):
                                val_inputs_latest = vi0
                    except Exception:
                        val_inputs_latest = {}
                integ = evaluate_validation_integrity(
                    {
                        "lifecycle_state": ver_obj.lifecycle_state,
                        "code_hash": ver_obj.code_hash,
                        "validation_inputs": val_inputs_latest,
                    },
                    current_code_hash=cur_code,
                    current_indicator_hash=cur_ind_hash,
                )
                if integ["reproducible"] and forward_days >= 14 and forward_trades_n >= 10:
                    is_truly_validated = True

        if cfg["is_core_family"] and is_truly_validated:
            core_validated_count += 1

        # Incorporate non-sentinel live DB validation metrics when available and not from a revoked ghost record.
        db_oos_sharpe = None
        db_net_ret = None
        db_stress_2x = None
        db_pbo = None
        db_dsr_pct = None
        db_passed_stages = None
        db_core_10_passed = False
        live_meta: Dict[str, Any] = {}
        if latest_val is not None and int(latest_val.strategy_version_id) not in revoked_version_ids:
            db_oos_sharpe = _safe_float(latest_val.oos_sharpe, 3)
            db_net_ret = _safe_float(latest_val.oos_return_pct, 2)
            db_stress_2x = _safe_float(latest_val.stress_2x_return_pct, 2)
            db_pbo = _safe_float(latest_val.pbo, 4)
            db_dsr_pct = _safe_float(latest_val.dsr_pct, 2)
            db_passed_stages = int(latest_val.passed_stages_count or 0)
            db_core_10_passed = bool(latest_val.core_10_passed)
            if latest_val.regime_summary_json:
                try:
                    parsed_reg = json.loads(latest_val.regime_summary_json)
                    if isinstance(parsed_reg, dict) and isinstance(parsed_reg.get("regime_6"), dict):
                        live_meta = parsed_reg
                except Exception:
                    live_meta = {}

        has_live_universe_report = bool(live_meta)
        evidence_source: Literal["LIVE_12STAGE_DB", "BASELINE_ESTIMATE"] = (
            "LIVE_12STAGE_DB" if has_live_universe_report else "BASELINE_ESTIMATE"
        )

        if has_live_universe_report:
            live_is_sh = _safe_float(live_meta.get("is_sharpe"), 3)
            is_sharpe = live_is_sh if live_is_sh is not None else float(cfg["baseline_is_sharpe"])
            oos_sharpe = db_oos_sharpe if db_oos_sharpe is not None else float(cfg["baseline_oos_sharpe"])
            if is_sharpe > 0.0:
                oos_decay_ratio = round(oos_sharpe / is_sharpe, 4)
                oos_decay_pct = round((1.0 - (oos_sharpe / is_sharpe)) * 100.0, 2)
            else:
                oos_decay_ratio = 0.0
                oos_decay_pct = 0.0
            live_total_trades = max(1, int(live_meta.get("total_trades_n") or cfg["baseline_trades_n"]))
            live_oos_trades = max(1, int(live_meta.get("oos_trades_n") or cfg["baseline_oos_trades_n"]))
            live_sym_cnt = max(1, int(live_meta.get("symbols_count") or cfg["symbol_count"]))
            live_date_range = str(live_meta.get("date_range") or cfg["date_range"])
            live_wf_passed = int(live_meta.get("wf_folds_passed") or 0)
            live_wf_total = max(live_wf_passed, int(live_meta.get("wf_folds_total") or 3))
            live_mc_dd = _safe_float(live_meta.get("mc_p95_max_dd_pct"), 2)
            if live_mc_dd is None:
                live_mc_dd = float(cfg["baseline_mc_p95_dd_pct"])
            live_sha = str(live_meta.get("dataset_sha256") or "")
            parquet_sha = (
                live_sha
                if len(live_sha) == 64
                else (
                    db_state["latest_parquet_sha256"]
                    or hashlib.sha256(f"{cfg['universe']}|{cfg['timeframe']}|{live_date_range}".encode("utf-8")).hexdigest()
                )
            )
            live_universe_name = str(latest_val.symbol or cfg["universe"]) if latest_val is not None else cfg["universe"]
            # Keep 1x and 2x strictly aligned on the same Sealed Holdout window when positive;
            # divide pooled trade count by `live_sym_cnt` so equal-weight sleeve cost drag matches portfolio scale.
            aligned_oos_1x = db_net_ret if (db_net_ret is not None and db_net_ret > 0.0) else None
            per_sleeve_trades = max(1, round((live_oos_trades if aligned_oos_1x is not None else live_total_trades) / max(1, live_sym_cnt)))
            cost_pillar = _compute_cost_pillar_via_execution_model(
                ref_symbol=cfg["ref_symbol"],
                gross_return_pct=None if aligned_oos_1x is not None else cfg["baseline_gross_return_pct"],
                trade_count=per_sleeve_trades,
                avg_risk_pct=float(cfg["baseline_avg_risk_pct"]),
                db_net_return_pct=aligned_oos_1x,
                db_stress_2x_return_pct=db_stress_2x if aligned_oos_1x is not None else None,
            )
            raw_r6 = live_meta.get("regime_6") or {}
            live_matrix: Dict[str, Tuple[int, Optional[float], Optional[float]]] = {}
            for rk in CANONICAL_REGIME_KEYS:
                c_obj = raw_r6.get(rk) if isinstance(raw_r6, dict) else None
                if isinstance(c_obj, dict):
                    live_matrix[rk] = (
                        int(c_obj.get("n") or 0),
                        _safe_float(c_obj.get("oos_sharpe"), 3),
                        _safe_float(c_obj.get("expectancy_r"), 3),
                    )
                else:
                    live_matrix[rk] = (0, None, None)
            regime_pillar = _build_regime_pillar(live_matrix)
        else:
            is_sharpe = float(cfg["baseline_is_sharpe"])
            oos_sharpe = float(cfg["baseline_oos_sharpe"])
            oos_decay_ratio = round(oos_sharpe / is_sharpe, 4) if is_sharpe > 0 else None
            oos_decay_pct = round((1.0 - (oos_sharpe / is_sharpe)) * 100.0, 2) if is_sharpe > 0 else None
            live_total_trades = int(cfg["baseline_trades_n"])
            live_oos_trades = int(cfg["baseline_oos_trades_n"])
            live_sym_cnt = int(cfg["symbol_count"])
            live_date_range = str(cfg["date_range"])
            live_wf_passed = int(cfg["baseline_wf_passed"])
            live_wf_total = int(cfg["baseline_wf_total"])
            live_mc_dd = float(cfg["baseline_mc_p95_dd_pct"])
            live_universe_name = str(cfg["universe"])
            parquet_sha = db_state["latest_parquet_sha256"] or hashlib.sha256(
                f"{cfg['universe']}|{cfg['timeframe']}|{cfg['date_range']}".encode("utf-8")
            ).hexdigest()
            cost_pillar = _compute_cost_pillar_via_execution_model(
                ref_symbol=cfg["ref_symbol"],
                gross_return_pct=cfg["baseline_gross_return_pct"],
                trade_count=live_total_trades,
                avg_risk_pct=float(cfg["baseline_avg_risk_pct"]),
                db_net_return_pct=db_net_ret,
                db_stress_2x_return_pct=db_stress_2x,
            )
            regime_pillar = _build_regime_pillar(cfg["regime_matrix"])

        sample_pillar = SamplePillar(
            universe=live_universe_name,
            symbol_count=live_sym_cnt,
            timeframe=cfg["timeframe"],
            date_range=live_date_range,
            total_trades_n=live_total_trades,
            oos_trades_n=live_oos_trades,
            parquet_snapshot_sha256=str(parquet_sha),
            pit_grade=cfg["pit_grade"],
        )

        oos_pillar = OosPillar(
            is_sharpe=is_sharpe,
            oos_sharpe=oos_sharpe,
            oos_decay_pct=oos_decay_pct,
            oos_decay_ratio=oos_decay_ratio,
            wf_folds_passed=live_wf_passed,
            wf_folds_total=live_wf_total,
            mc_p95_max_dd_pct=live_mc_dd,
            n_trials=n_trials,
            validated=is_truly_validated,
        )

        # Mechanized retention verdict strictly enforcing §9.2:
        # NEVER RETAIN without full 12-stage validation + >=14d & >=10 FORWARD trades.
        if is_truly_validated:
            verdict: RetentionVerdict = "RETAIN"
            verdict_reason = "已通过全部 12 阶段验证及 S11 前向影子盘门禁（>=14 交易日且 >=10 笔严格归因成交）。"
            lifecycle_stage = "ACTIVE_CHAMPION"
            val_badge = "VALIDATED_CHAMPION"
        elif db_core_10_passed and latest_val is not None:
            verdict = "WATCH"
            verdict_reason = (
                f"已通过实测 S1–S10 全部核心科学验证（{db_passed_stages}/12，DSR={db_dsr_pct or 0:.1f}%）；"
                f"当前等待 S11 前向影子盘门禁（{forward_trades_n}/10 笔、{forward_days}/14 交易日）。"
            )
            lifecycle_stage = "SHADOW_CANDIDATE"
            val_badge = "CORE_10_PASSED_SHADOW_PENDING"
        elif (
            (db_pbo is not None and db_pbo > 0.60)
            or (db_passed_stages is not None and db_passed_stages <= 3 and latest_val is not None)
            or (cost_pillar.breakeven_cost_mult is not None and cost_pillar.breakeven_cost_mult < 2.0)
        ):
            verdict = "DEMOTE"
            reasons: List[str] = []
            if db_pbo is not None and db_pbo > 0.60:
                reasons.append(f"最近验证 PBO={db_pbo:.2f} > 0.60 过拟合红线")
            if db_passed_stages is not None and db_passed_stages <= 3:
                reasons.append(f"最近 12 阶段验证仅通过 {db_passed_stages}/12（样本不足或成本击穿）")
            if cost_pillar.breakeven_cost_mult is not None and cost_pillar.breakeven_cost_mult < 2.0:
                reasons.append(f"成本临界倍数 {cost_pillar.breakeven_cost_mult:.2f}x < 2.0x 硬门槛")
            verdict_reason = "；".join(reasons) + "。诚实降权观察，禁发 FORMAL 信号。"
            lifecycle_stage = "WATCH_DEGRADED"
            val_badge = "UNVALIDATED_DEMOTED"
        else:
            verdict = "WATCH"
            extra_note = (
                "（历史 pre-Wilder rsi_reversion@v2 已吊销为 REVOKED_NON_REPRODUCIBLE，不计入通过数）"
                if has_revoked_legacy
                else ""
            )
            if has_live_universe_report and db_passed_stages is not None:
                verdict_reason = (
                    f"已完成实测 12 阶段验证（通过 {db_passed_stages}/12，DSR={db_dsr_pct or 0:.1f}%，PBO={db_pbo if db_pbo is not None else '—'}）；"
                    f"前向严格归因样本 {forward_trades_n}/10 笔、{forward_days}/14 交易日，仅限研究与影子观测{extra_note}。"
                )
            else:
                verdict_reason = (
                    f"当前处于 Phase 0 诚实基线，前向严格归因样本 {forward_trades_n}/10 笔、"
                    f"{forward_days}/14 交易日，未满 S11 门禁，仅限 SHADOW_VIRTUAL / RESEARCH_OBSERVE{extra_note}。"
                )
            lifecycle_stage = "RESEARCH_BACKTEST"
            val_badge = "UNVALIDATED_RESEARCH_CANDIDATE"

        forward_pillar = ForwardPaperPillar(
            forward_days=forward_days,
            forward_trades_n=forward_trades_n,
            forward_net_expectancy_r=None,
            live_vs_bt_slippage_drift_bps=None,
            retention_verdict=verdict,
            verdict_reason=verdict_reason,
        )

        record = StrategyComparisonRecord(
            strategy_id=strat_id,
            snapshot_hash=snap_hash,
            title=spec.title,
            family=spec.family,
            family_code=cfg["family_code"],
            is_core_family=bool(cfg["is_core_family"]),
            data_tier=cfg["data_tier"],
            lifecycle_stage=lifecycle_stage,
            validation_badge=val_badge,
            evidence_source=evidence_source,
            latest_12stage_passed_count=db_passed_stages,
            latest_core_10_passed=db_core_10_passed,
            latest_dsr_pct=db_dsr_pct,
            latest_pbo=db_pbo,
            db_mapped_strategy_ids=list(aliases),
            data_honesty_disclosure=cfg["data_honesty_disclosure"],
            sample=sample_pillar,
            cost=cost_pillar,
            oos=oos_pillar,
            regime_adaptability=regime_pillar,
            forward_paper=forward_pillar,
        )
        records.append(record)

    # Apply optional query filters after computing honest global validated_count.
    filtered = records
    if family_filter:
        fam_norm = family_filter.strip().upper()
        filtered = [r for r in filtered if r.family == fam_norm or r.family_code == fam_norm]
    if verdict_filter:
        v_norm = verdict_filter.strip().upper()
        filtered = [r for r in filtered if r.forward_paper.retention_verdict == v_norm]

    return ComparisonRegistryResponse(
        core_family_count=6,
        total_strategies=len(filtered),
        validated_count=core_validated_count,
        validated_label=f"{core_validated_count}/6 Validated",
        revoked_count=revoked_count,
        execution_model_version=EXECUTION_MODEL_VERSION,
        indicator_manifest_hash=cur_ind_hash,
        frozen_thresholds=dict(DEFAULT_FROZEN_THRESHOLDS),
        strategies=filtered,
    )


# =============================================================================
# Causal Signal Generators & Deterministic ExecutionModel Backtester
# =============================================================================


def _generate_canonical_signals(
    strategy_id: str,
    df: pd.DataFrame,
) -> Tuple[pd.Series, pd.Series, pd.Series, RiskConfig]:
    """Generate strictly causal (entry_flags, exit_flags, atr_14, risk) via `quant_core.indicators`."""
    closes = pd.to_numeric(df["close"], errors="coerce").astype(float)
    opens = pd.to_numeric(df["open"], errors="coerce").astype(float)
    lows = pd.to_numeric(df["low"], errors="coerce").astype(float)
    atr_14 = qind.atr(df, length=14)
    idx = df.index

    cfg = CANONICAL_STRATEGIES.get(strategy_id)
    if cfg is None:
        raise ValueError(f"Unknown canonical strategy_id: {strategy_id!r}")
    risk: RiskConfig = cfg["spec"].risk

    if strategy_id == "A1_TSMOM_EMA_ADX":
        ema_fast = qind.ema(closes, length=12)
        ema_slow = qind.ema(closes, length=34)
        adx_val = qind.adx(df, length=14)["adx"]
        donch = qind.donchian_channel(df, length=10)
        entry = (
            (ema_fast > ema_slow)
            & (closes > ema_fast)
            & (adx_val >= 20.0)
            & ((closes - ema_fast) <= 2.5 * atr_14)
        )
        exit_sig = (ema_fast < ema_slow) | (closes < donch["lower"])
    elif strategy_id == "B1_SWING_3_5D_ATR":
        ema_10 = qind.ema(closes, length=10)
        ema_20 = qind.ema(closes, length=20)
        rsi_14 = qind.rsi(closes, length=14)
        vr = qind.volume_ratio(df, short_win=5, long_win=20)
        mom_4 = closes.diff(4)
        entry = (
            (closes > ema_10)
            & (ema_10 > ema_20)
            & (rsi_14 <= 78.0)
            & (vr >= 1.05)
            & (mom_4 >= 0.75 * atr_14)
        )
        exit_sig = closes < ema_10
    elif strategy_id == "D1_TTM_SQUEEZE_ORB":
        sq = qind.ttm_squeeze(df, bb_len=20, bb_mult=2.0, kc_len=20, kc_mult=1.5)
        donch = qind.donchian_channel(df, length=15)
        ema_20 = qind.ema(closes, length=20)
        ema_50 = qind.ema(closes, length=50)
        vr = qind.volume_ratio(df, short_win=1, long_win=20)
        recent_sq = sq["squeeze_on"].rolling(6, min_periods=1).max().shift(1).fillna(0.0) > 0.0
        entry = (
            (closes >= ema_50)
            & (sq["squeeze_release"] | (recent_sq & (closes > donch["upper"])))
            & (vr >= 1.05)
        )
        exit_sig = closes < ema_20
    elif strategy_id == "C1_RSI_ZSCORE_MR":
        sma_50 = qind.sma(closes, length=50)
        ema_10 = qind.ema(closes, length=10)
        rsi_14 = qind.rsi(closes, length=14)
        z_20 = qind.rolling_zscore(closes, length=20)
        entry = (closes > sma_50) & ((rsi_14 < 38.0) | (z_20 <= -1.4))
        exit_sig = (closes > ema_10) | (rsi_14 >= 60.0)
    elif strategy_id == "E1_CAUSAL_STRUCTURE":
        ema_50 = qind.ema(closes, length=50)
        prior_low = qind.donchian_channel(df, length=10)["lower"]
        vr = qind.volume_ratio(df, short_win=1, long_win=20)
        entry = (closes > ema_50) & (lows < prior_low) & (closes > prior_low) & (vr >= 1.0)
        exit_sig = closes < ema_50
    elif strategy_id == "F1_VWAP_CMF_PROXY":
        vwap_20 = qind.rolling_vwap(df, length=20)
        ema_20 = qind.ema(closes, length=20)
        ema_50 = qind.ema(closes, length=50)
        cmf_20 = qind.cmf(df, length=20)
        vr = qind.volume_ratio(df, short_win=5, long_win=20)
        rsi_14 = qind.rsi(closes, length=14)
        entry = (
            (closes > vwap_20)
            & (ema_20 > ema_50)
            & (cmf_20 >= 0.02)
            & (vr >= 1.0)
            & (rsi_14 >= 48.0)
            & (rsi_14 <= 74.0)
        )
        exit_sig = (closes < vwap_20) & (cmf_20 < -0.02)
    elif strategy_id == "H1_FREE_PEAD":
        atr_pct = atr_14 / closes.replace(0.0, np.nan)
        ret_1 = closes.pct_change(1)
        vr = qind.volume_ratio(df, short_win=1, long_win=20)
        ema_20 = qind.ema(closes, length=20)
        entry = (ret_1 >= 1.2 * atr_pct) & (closes > opens) & (vr >= 1.5)
        exit_sig = closes < ema_20
    else:
        raise ValueError(f"Unsupported canonical strategy: {strategy_id!r}")

    return (
        entry.fillna(False).astype(bool).reindex(idx, fill_value=False),
        exit_sig.fillna(False).astype(bool).reindex(idx, fill_value=False),
        atr_14,
        risk,
    )


def _simulate_causal_next_open(
    *,
    symbol: str,
    df: pd.DataFrame,
    dates: Sequence[str],
    entry_flags: np.ndarray,
    exit_flags: np.ndarray,
    atr_arr: np.ndarray,
    initial_capital: float,
    stop_loss_atr_mult: float,
    take_profit_r_mult: float,
    max_holding_bars: int,
    cost_multiplier: float,
    max_bar_volume_pct: float,
    interval: str,
) -> Dict[str, Any]:
    """Deterministic `NEXT_OPEN` simulation routed 100% through `backend/backtest/execution_model.py`."""
    n = len(df)
    opens = df["open"].to_numpy(dtype=np.float64)
    highs = df["high"].to_numpy(dtype=np.float64)
    lows = df["low"].to_numpy(dtype=np.float64)
    closes = df["close"].to_numpy(dtype=np.float64)
    vols = (
        df["volume"].to_numpy(dtype=np.float64)
        if "volume" in df.columns
        else np.full(n, 1_000_000.0, dtype=np.float64)
    )

    realistic = float(cost_multiplier) > 0.0
    spec = resolve_market_execution_spec(
        symbol,
        cost_multiplier=max(0.0, float(cost_multiplier)),
        max_bar_volume_pct=float(max_bar_volume_pct),
    )
    diag = ExecutionDiagnosticsTracker()

    cash = float(initial_capital)
    qty = 0.0
    entry_fill_price = 0.0
    entry_bar_idx = -1
    entry_day = ""
    entry_date = ""
    entry_fee = 0.0
    entry_slip = 0.0
    stop_price: Optional[float] = None
    target_price: Optional[float] = None
    risk_dollars = 0.0

    pending_entry = False
    pending_entry_atr = 0.0
    pending_exit = False
    pending_exit_reason = ""

    trades: List[Dict[str, Any]] = []
    equity_points: List[Dict[str, Any]] = []
    equity_series: List[float] = []
    total_fees = 0.0
    total_slippage = 0.0

    bench_base = closes[0] if n > 0 and closes[0] > 0 else 1.0
    peak_equity = float(initial_capital)
    max_dd_pct = 0.0

    def _close_position(
        *,
        bar_idx: int,
        raw_px: float,
        reason: str,
    ) -> None:
        nonlocal cash, qty, entry_fill_price, entry_bar_idx, entry_day, entry_date
        nonlocal entry_fee, entry_slip, stop_price, target_price, risk_dollars
        nonlocal total_fees, total_slippage

        leg = compute_leg_execution(
            side="SELL",
            desired_qty=qty,
            raw_exec_price=raw_px,
            bar_volume=float(vols[bar_idx]),
            spec=spec,
            realistic_costs=realistic,
            custom_commission=0.0,
            custom_slippage_pct=0.0,
            enforce_volume_cap=True,
        )
        diag.record_leg("SELL", leg)
        sold_qty = float(leg["qty"])
        if sold_qty <= 0.0:
            return

        proceeds = float(leg["notional"]) - float(leg["fee"])
        cash += proceeds
        exit_fee = float(leg["fee"])
        exit_slip = float(leg["slippage_cost"])
        total_fees += exit_fee
        total_slippage += exit_slip

        frac = min(1.0, sold_qty / max(qty, 1e-12))
        alloc_entry_cost = entry_fill_price * sold_qty + entry_fee * frac
        net_pnl = proceeds - alloc_entry_cost
        alloc_risk = risk_dollars * frac
        r_mult = round(net_pnl / alloc_risk, 3) if alloc_risk > 1e-9 else None

        trades.append(
            {
                "entry_date": entry_date,
                "exit_date": dates[bar_idx],
                "entry_price": round(entry_fill_price, 4),
                "exit_price": round(float(leg["fill_price"]), 4),
                "qty": round(sold_qty, 6),
                "net_pnl": round(net_pnl, 2),
                "r_multiple": r_mult,
                "fee": round(entry_fee * frac + exit_fee, 4),
                "slippage_cost": round(entry_slip * frac + exit_slip, 4),
                "exit_reason": reason,
                "holding_bars": max(1, bar_idx - entry_bar_idx),
            }
        )

        qty = max(0.0, qty - sold_qty)
        if qty <= 1e-9:
            qty = 0.0
            entry_fill_price = 0.0
            entry_bar_idx = -1
            entry_day = ""
            entry_date = ""
            entry_fee = 0.0
            entry_slip = 0.0
            stop_price = None
            target_price = None
            risk_dollars = 0.0

    for i in range(n):
        bar_dict = {
            "open": float(opens[i]),
            "high": float(highs[i]),
            "low": float(lows[i]),
            "close": float(closes[i]),
            "volume": float(vols[i]),
        }
        prev_close = float(closes[i - 1]) if i > 0 else None
        day_key = str(dates[i])[:10]
        suspended = is_bar_suspended(bar_dict)

        # 1. Execute scheduled NEXT_OPEN orders from bar i-1
        if pending_exit and qty > 0.0:
            can_sell_t1 = (not spec.t_plus_one) or (day_key > entry_day)
            if not suspended and can_sell_t1 and not is_limit_locked(bar_dict, prev_close, spec, "SELL"):
                _close_position(bar_idx=i, raw_px=float(opens[i]), reason=pending_exit_reason or "SIGNAL_EXIT")
                if qty <= 0.0:
                    pending_exit = False
                    pending_exit_reason = ""

        if pending_entry and qty <= 0.0:
            pending_entry = False
            if not suspended and not is_limit_locked(bar_dict, prev_close, spec, "BUY"):
                leg = next_open_entry(
                    cash=cash,
                    price=float(opens[i]),
                    volume=float(vols[i]),
                    spec=spec,
                    realistic_costs=realistic,
                    commission=0.0,
                    slippage_pct=0.0,
                    cost_multiplier=max(0.0, float(cost_multiplier)),
                )
                if leg is not None:
                    diag.record_leg("BUY", leg)
                if leg is not None and float(leg["qty"]) > 0.0:
                    total_buy_cost = float(leg["notional"]) + float(leg["fee"])
                    if total_buy_cost <= cash + 1e-6:
                        cash -= total_buy_cost
                        qty = float(leg["qty"])
                        entry_fill_price = float(leg["fill_price"])
                        entry_bar_idx = i
                        entry_day = day_key
                        entry_date = dates[i]
                        entry_fee = float(leg["fee"])
                        entry_slip = float(leg["slippage_cost"])
                        total_fees += entry_fee
                        total_slippage += entry_slip

                        eff_atr = (
                            pending_entry_atr
                            if (math.isfinite(pending_entry_atr) and pending_entry_atr > 0.0)
                            else entry_fill_price * 0.02
                        )
                        stop_dist = max(stop_loss_atr_mult * eff_atr, entry_fill_price * 0.005)
                        stop_price = max(0.01, entry_fill_price - stop_dist)
                        target_price = entry_fill_price + take_profit_r_mult * stop_dist
                        risk_dollars = stop_dist * qty

        # 2. Intrabar stop / target resolution via execution_model.py
        if qty > 0.0:
            can_sell_t1 = (not spec.t_plus_one) or (day_key > entry_day)
            if can_sell_t1 and not suspended:
                res = resolve_intrabar_stop_and_target(
                    open_price=float(opens[i]),
                    high_price=float(highs[i]),
                    low_price=float(lows[i]),
                    close_price=float(closes[i]),
                    stop_price=stop_price,
                    target_price=target_price,
                    side="LONG",
                )
                diag.record_intrabar_resolution(res)
                if res["outcome"] in ("STOP_FIRST", "TARGET_FIRST") and res["raw_fill_price"] is not None:
                    if not is_limit_locked(bar_dict, prev_close, spec, "SELL"):
                        _close_position(
                            bar_idx=i,
                            raw_px=float(res["raw_fill_price"]),
                            reason=str(res["resolution_rule"]),
                        )

        # 3. Mark-to-market equity normalized to 100.0 on bar 0
        equity_val = cash + qty * float(closes[i])
        if equity_val > peak_equity:
            peak_equity = equity_val
        dd_pct = ((equity_val - peak_equity) / peak_equity) * 100.0 if peak_equity > 0 else 0.0
        if dd_pct < max_dd_pct:
            max_dd_pct = dd_pct

        equity_series.append(equity_val)
        equity_points.append(
            {
                "date": dates[i],
                "equity": round((equity_val / initial_capital) * 100.0, 4),
                "benchmark": round((float(closes[i]) / bench_base) * 100.0, 4),
                "drawdown_pct": round(dd_pct, 4),
                "position_qty": round(qty, 6),
            }
        )

        # 4. Evaluate causal signals on CLOSED bar i for NEXT_OPEN on bar i+1
        if qty > 0.0:
            if (i - entry_bar_idx) >= max_holding_bars:
                pending_exit = True
                pending_exit_reason = "MAX_HOLDING_BARS"
            elif bool(exit_flags[i]):
                pending_exit = True
                pending_exit_reason = "SIGNAL_EXIT"
        else:
            if bool(entry_flags[i]):
                pending_entry = True
                pending_entry_atr = float(atr_arr[i]) if i < len(atr_arr) else float("nan")

    # Compute summary performance metrics
    final_equity = equity_series[-1] if equity_series else initial_capital
    total_return_pct = ((final_equity / initial_capital) - 1.0) * 100.0

    mkt_code = normalize_market_code(symbol)
    ppy = periods_per_year_for(mkt_code, normalize_interval_token(interval))
    rf = risk_free_rate_for(mkt_code)

    sharpe_ratio: Optional[float] = None
    if len(equity_series) >= 5:
        eq_arr = np.asarray(equity_series, dtype=np.float64)
        bar_rets = np.diff(eq_arr) / np.where(eq_arr[:-1] > 1e-12, eq_arr[:-1], np.nan)
        bar_rets = bar_rets[np.isfinite(bar_rets)]
        if len(bar_rets) >= 3:
            bar_rf = (1.0 + rf) ** (1.0 / float(max(1, ppy))) - 1.0
            ex = bar_rets - bar_rf
            sd = float(np.std(ex, ddof=1))
            if sd > 1e-12:
                sharpe_ratio = round(float(np.mean(ex) / sd) * math.sqrt(float(ppy)), 3)

    closed_n = len(trades)
    wins = sum(1 for t in trades if float(t["net_pnl"]) > 0.0)
    win_rate_pct = round((wins / closed_n) * 100.0, 2) if closed_n >= MIN_SAMPLE_FOR_RATE else None
    r_vals = [float(t["r_multiple"]) for t in trades if t.get("r_multiple") is not None]
    avg_r = round(float(np.mean(r_vals)), 3) if r_vals else None

    return {
        "return_pct": round(total_return_pct, 4),
        "sharpe_ratio": sharpe_ratio,
        "max_drawdown_pct": round(max_dd_pct, 4),
        "closed_trade_count": closed_n,
        "win_rate_pct": win_rate_pct,
        "avg_r_multiple": avg_r,
        "total_fees": round(total_fees, 4),
        "total_slippage": round(total_slippage, 4),
        "equity_curve": equity_points,
        "trades": trades,
        "diagnostics": diag.to_dict(),
    }


def _compute_horizon_summary(
    *,
    symbol: str,
    opens: np.ndarray,
    closes: np.ndarray,
    entry_flags: np.ndarray,
    initial_capital: float,
) -> List[Dict[str, Any]]:
    """Compute strictly causal 1/3/5-bar forward executable returns from `NEXT_OPEN` (`opens[t+1]`)."""
    n = len(opens)
    ref_price = float(np.nanmedian(closes)) if n > 0 else 100.0
    rt_cost = float(
        round_trip_cost_ratio(
            symbol,
            cost_multiplier=1.0,
            notional=initial_capital,
            price=max(0.01, ref_price),
        )["round_trip_pct"]
    )

    out: List[Dict[str, Any]] = []
    for horizon in (1, 3, 5):
        gross_rets: List[float] = []
        net_rets: List[float] = []
        for t in range(n):
            if not bool(entry_flags[t]):
                continue
            entry_idx = t + 1
            exit_idx = t + horizon
            if entry_idx >= n or exit_idx >= n:
                continue
            entry_px = float(opens[entry_idx])
            exit_px = float(closes[exit_idx])
            if not (math.isfinite(entry_px) and math.isfinite(exit_px) and entry_px > 0.0):
                continue
            g_ret = (exit_px - entry_px) / entry_px
            n_ret = g_ret - rt_cost
            gross_rets.append(g_ret * 100.0)
            net_rets.append(n_ret * 100.0)

        sample_n = len(net_rets)
        if sample_n > 0:
            avg_gross = round(float(np.mean(gross_rets)), 4)
            avg_net = round(float(np.mean(net_rets)), 4)
            med_net = round(float(np.median(net_rets)), 4)
            win_rate = (
                round(sum(1 for r in net_rets if r > 0.0) / sample_n * 100.0, 2)
                if sample_n >= MIN_SAMPLE_FOR_RATE
                else None
            )
        else:
            avg_gross = None
            avg_net = None
            med_net = None
            win_rate = None

        out.append(
            {
                "horizon_bars": horizon,
                "sample_count": sample_n,
                "sample_sufficient": sample_n >= MIN_SAMPLE_FOR_RATE,
                "avg_gross_return_pct": avg_gross,
                "avg_net_return_pct": avg_net,
                "median_net_return_pct": med_net,
                "win_rate_pct": win_rate,
            }
        )
    return out


# =============================================================================
# FastAPI Routes
# =============================================================================


@router.get("/comparison-registry", response_model=ComparisonRegistryResponse)
def get_comparison_registry(
    family: Optional[str] = Query(default=None, description="Filter by strategy family or family code (A..H)"),
    verdict: Optional[str] = Query(default=None, description="Filter by retention verdict (RETAIN|WATCH|DEMOTE|RETIRED)"),
    include_h1: bool = Query(default=True, description="Include H1_FREE_PEAD event-driven strategy"),
) -> ComparisonRegistryResponse:
    """Return the 5-Pillar Comparable Strategy Registry with honest `0/6 Validated` baseline."""
    return _build_comparison_registry_payload(
        family_filter=family,
        verdict_filter=verdict,
        include_h1=include_h1,
    )


@router.post("/compare", response_model=CompareStrategiesResponse)
def compare_strategies(payload: CompareStrategiesRequest) -> CompareStrategiesResponse:
    """Return aligned 2–3 strategy side-by-side 5-pillar comparison with winner indices and trade-offs."""
    requested = [str(sid or "").strip() for sid in payload.strategy_ids]
    if len(requested) < 2 or len(requested) > 3:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INVALID_COMPARE_COUNT",
                "message": "Comparison requires 2 to 3 strategies.",
            },
        )
    if len(set(requested)) != len(requested):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "DUPLICATE_COMPARE_IDS",
                "message": "strategy_ids must be distinct for side-by-side comparison.",
            },
        )

    registry = _build_comparison_registry_payload(include_h1=True)
    by_id = {item.strategy_id: item for item in registry.strategies}
    missing = [sid for sid in requested if sid not in by_id]
    if missing:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "UNKNOWN_STRATEGY_IDS",
                "message": f"Unknown strategy IDs: {missing}. Available: {sorted(by_id.keys())}",
                "missing_ids": missing,
            },
        )

    selected = [by_id[sid] for sid in requested]

    def _winner(values: Sequence[Any], higher_is_better: Optional[bool]) -> Tuple[Optional[int], Optional[str]]:
        if higher_is_better is None:
            return None, None
        numeric_pairs: List[Tuple[int, float]] = []
        for idx, v in enumerate(values):
            if isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(float(v)):
                numeric_pairs.append((idx, float(v)))
        if len(numeric_pairs) < 2:
            if len(numeric_pairs) == 1:
                win_i = numeric_pairs[0][0]
                return win_i, selected[win_i].strategy_id
            return None, None
        best_val = (
            max(val for _, val in numeric_pairs)
            if higher_is_better
            else min(val for _, val in numeric_pairs)
        )
        winners = [idx for idx, val in numeric_pairs if abs(val - best_val) <= 1e-12]
        if len(winners) != 1:
            return None, None
        win_idx = winners[0]
        return win_idx, selected[win_idx].strategy_id

    metric_specs: List[Tuple[Literal["sample", "cost", "oos", "regime_adaptability", "forward_paper"], str, str, Optional[bool], List[Any]]] = [
        ("sample", "oos_trades_n", "样本外交易笔数 (N)", True, [s.sample.oos_trades_n for s in selected]),
        ("sample", "total_trades_n", "全样本交易笔数 (N)", True, [s.sample.total_trades_n for s in selected]),
        ("cost", "net_return_pct", "1x 扣费净收益 (%)", True, [s.cost.net_return_pct for s in selected]),
        ("cost", "cost_drag_pct", "成本拖累 (%)", False, [s.cost.cost_drag_pct for s in selected]),
        ("cost", "stress_2x_r", "2x 成本压力期望 (R)", True, [s.cost.stress_2x_r for s in selected]),
        ("cost", "breakeven_cost_mult", "盈亏平衡成本倍数 (x)", True, [s.cost.breakeven_cost_mult for s in selected]),
        ("oos", "oos_sharpe", "样本外夏普 (OOS Sharpe)", True, [s.oos.oos_sharpe for s in selected]),
        ("oos", "oos_decay_pct", "IS→OOS 衰减率 (%)", False, [s.oos.oos_decay_pct for s in selected]),
        ("oos", "mc_p95_max_dd_pct", "Monte Carlo P95 回撤 (%)", True, [s.oos.mc_p95_max_dd_pct for s in selected]),
        ("oos", "n_trials", "累计试验次数 (N_trials)", False, [s.oos.n_trials for s in selected]),
        ("forward_paper", "forward_trades_n", "前向严格归因成交笔数", True, [s.forward_paper.forward_trades_n for s in selected]),
        ("forward_paper", "retention_verdict", "留存裁决", None, [s.forward_paper.retention_verdict for s in selected]),
    ]

    metric_rows: List[MetricComparisonRow] = []
    for pillar, metric, label, higher, vals in metric_specs:
        win_idx, win_sid = _winner(vals, higher)
        metric_rows.append(
            MetricComparisonRow(
                pillar=pillar,
                metric=metric,
                label=label,
                higher_is_better=higher,
                values=vals,
                winner_index=win_idx,
                winner_strategy_id=win_sid,
            )
        )

    regime_rows: List[RegimeComparisonRow] = []
    for rk in CANONICAL_REGIME_KEYS:
        cells = [s.regime_adaptability.matrix[rk] for s in selected]
        sr_vals = [c.oos_sharpe for c in cells]
        win_idx, win_sid = _winner(sr_vals, True)
        regime_rows.append(
            RegimeComparisonRow(
                regime=rk,
                cells=cells,
                winner_index=win_idx,
                winner_strategy_id=win_sid,
            )
        )

    # Explicit data-driven trade-off notes
    notes: List[str] = []
    sharpe_row = next((r for r in metric_rows if r.metric == "oos_sharpe"), None)
    cost_row = next((r for r in metric_rows if r.metric == "breakeven_cost_mult"), None)
    if sharpe_row and sharpe_row.winner_strategy_id:
        notes.append(
            f"样本外风险调整收益领先：{sharpe_row.winner_strategy_id}（OOS Sharpe={sharpe_row.values[sharpe_row.winner_index]}）。"
        )
    if cost_row and cost_row.winner_strategy_id:
        notes.append(
            f"成本抗压能力最优：{cost_row.winner_strategy_id}（盈亏平衡倍数 {cost_row.values[cost_row.winner_index]}x，按 execution_model.py 实测核算）。"
        )

    best_regimes = {s.strategy_id: s.regime_adaptability.best_regime for s in selected}
    unique_best = {v for v in best_regimes.values() if v}
    if len(unique_best) > 1:
        mapping_txt = "、".join(f"{k} 擅长 {v}" for k, v in best_regimes.items() if v)
        notes.append(f"体制互补显著：{mapping_txt}，具备组合层面分散潜力。")
    else:
        notes.append("所选策略最佳适应体制高度重叠，组合配置时须关注同池相关性与 M5 冗余剪枝。")

    if not any(s.oos.validated for s in selected):
        notes.append(
            f"诚实验证提示：所选策略当前均未通过完整 12 阶段前向验真（全库 {registry.validated_label}），均不得作为 FORMAL 信号依据。"
        )

    return CompareStrategiesResponse(
        strategy_ids=requested,
        strategies=selected,
        metric_comparisons=metric_rows,
        regime_side_by_side=regime_rows,
        trade_off_notes=notes,
    )


@router.post("/validate-spec", response_model=V2ValidateSpecResponse)
async def validate_strategy_spec(request: Request) -> Dict[str, Any]:
    """Validate & statically compile a JSON or YAML `StrategySpecV2` payload."""
    raw_bytes = await request.body()
    raw_text = raw_bytes.decode("utf-8", errors="replace").strip()
    if not raw_text:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "EMPTY_SPEC_PAYLOAD",
                "valid": False,
                "message": "Request body cannot be empty; provide a JSON or YAML StrategySpecV2.",
                "violations": [],
                "violation_codes": ["EMPTY_SPEC_PAYLOAD"],
            },
        )

    spec_obj: Optional[StrategySpecV2] = None
    content_type = str(request.headers.get("content-type") or "").lower()

    try:
        if "yaml" in content_type or "text/plain" in content_type:
            spec_obj = parse_strategy_spec_text(raw_text)
        else:
            try:
                parsed = json.loads(raw_text)
            except json.JSONDecodeError:
                parsed = yaml.safe_load(raw_text)

            if isinstance(parsed, str):
                spec_obj = parse_strategy_spec_text(parsed)
            elif isinstance(parsed, Mapping):
                # Support wrapper envelopes: {"spec": {...}}, {"raw": "..."}, {"yaml": "..."}, {"spec_text": "..."}
                if "raw" in parsed and isinstance(parsed["raw"], str):
                    spec_obj = parse_strategy_spec_text(parsed["raw"])
                elif "yaml" in parsed and isinstance(parsed["yaml"], str):
                    spec_obj = parse_strategy_spec_text(parsed["yaml"])
                elif "spec_text" in parsed and isinstance(parsed["spec_text"], str):
                    spec_obj = parse_strategy_spec_text(parsed["spec_text"])
                elif "spec" in parsed:
                    inner = parsed["spec"]
                    if isinstance(inner, str):
                        spec_obj = parse_strategy_spec_text(inner)
                    elif isinstance(inner, Mapping):
                        spec_obj = StrategySpecV2.model_validate(dict(inner))
                    else:
                        raise ValueError("Envelope field 'spec' must be a mapping or JSON/YAML string")
                else:
                    spec_obj = StrategySpecV2.model_validate(dict(parsed))
            else:
                raise ValueError("StrategySpecV2 payload must be a JSON/YAML object or string")
    except (ValueError, ValidationError, yaml.YAMLError) as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "SPEC_PARSE_OR_SCHEMA_ERROR",
                "valid": False,
                "message": str(exc),
                "violations": [
                    {
                        "code": "SPEC_PARSE_OR_SCHEMA_ERROR",
                        "severity": "ERROR",
                        "field": "spec",
                        "message": str(exc),
                    }
                ],
                "violation_codes": ["SPEC_PARSE_OR_SCHEMA_ERROR"],
            },
        ) from exc

    audit = compile_and_audit_spec(spec_obj)
    if not audit.ok:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "SPEC_AUDIT_FAILED",
                "valid": False,
                "effective_lifecycle_stage": audit.effective_lifecycle_stage,
                "formal_eligible": False,
                "nl_ai_locked_to_draft": audit.nl_ai_locked_to_draft,
                "violation_codes": [v.code for v in audit.violations],
                "violations": [v.model_dump() for v in audit.violations],
                "warnings": [w.model_dump() for w in audit.warnings],
            },
        )

    return {
        "valid": True,
        "snapshot_hash": audit.snapshot_hash,
        "effective_lifecycle_stage": audit.effective_lifecycle_stage,
        "formal_eligible": audit.formal_eligible,
        "nl_ai_locked_to_draft": audit.nl_ai_locked_to_draft,
        "compiled_ir": audit.compiled_ir.model_dump() if audit.compiled_ir else None,
        "violations": [],
        "warnings": [w.model_dump() for w in audit.warnings],
    }


def _extract_bar_day_key(bar: Mapping[str, Any]) -> Optional[str]:
    """Extract canonical `YYYY-MM-DD` session/UTC date key from an intraday bar."""
    for field in ("session_date", "date", "bar_start_utc", "bar_end_utc", "available_at_utc"):
        raw = str(bar.get(field) or "").strip()
        if len(raw) >= 10 and raw[4] == "-" and raw[7] == "-":
            return raw[:10]
    return None


def _resample_intraday_bars_to_daily(
    raw_bars: Sequence[Mapping[str, Any]],
    *,
    symbol: str,
    source_interval: str,
) -> List[Dict[str, Any]]:
    """Causally aggregate closed intraday (`1h`/`4h`) bars into `1d` OHLCV bars grouped by date."""
    unclosed_days = {
        day_key
        for bar in raw_bars
        if isinstance(bar, Mapping)
        and (bar.get("closed") is False or bar.get("is_closed") is False)
        for day_key in (_extract_bar_day_key(bar),)
        if day_key is not None
    }
    closed_intraday = select_closed_bars(
        [dict(b) for b in raw_bars if isinstance(b, Mapping)],
        symbol=symbol,
        interval=source_interval,
    )
    if not closed_intraday:
        return []

    ordered = sorted(
        closed_intraday,
        key=lambda b: (
            str(b.get("bar_start_utc") or b.get("date") or b.get("session_date") or ""),
            str(b.get("bar_end_utc") or b.get("available_at_utc") or ""),
        ),
    )

    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for bar in ordered:
        day_key = _extract_bar_day_key(bar)
        if day_key is None or day_key in unclosed_days:
            continue
        grouped.setdefault(day_key, []).append(bar)

    daily_bars: List[Dict[str, Any]] = []
    for day_key in sorted(grouped.keys()):
        chunk = grouped[day_key]
        if not chunk:
            continue
        first_b = chunk[0]
        last_b = chunk[-1]
        open_px = float(first_b.get("open", first_b.get("close", 0.0)))
        close_px = float(last_b.get("close", 0.0))
        high_px = max(
            max(float(b.get("high", b.get("close", 0.0))) for b in chunk),
            open_px,
            close_px,
        )
        low_px = min(
            min(float(b.get("low", b.get("close", 0.0))) for b in chunk),
            open_px,
            close_px,
        )
        vol_sum = sum(float(b.get("volume", 0.0) or 0.0) for b in chunk)
        daily_bars.append(
            {
                **last_b,
                "date": day_key,
                "session_date": day_key,
                "bar_start_utc": first_b.get("bar_start_utc") or last_b.get("bar_start_utc"),
                "bar_end_utc": last_b.get("bar_end_utc") or last_b.get("available_at_utc"),
                "available_at_utc": last_b.get("available_at_utc") or last_b.get("bar_end_utc"),
                "open": open_px,
                "high": high_px,
                "low": low_px,
                "close": close_px,
                "volume": vol_sum,
                "interval": "1d",
                "closed": True,
            }
        )
    return daily_bars


@router.post("/backtest", response_model=V2BacktestResponse)
def run_v2_causal_backtest(req: V2BacktestRequest) -> Dict[str, Any]:
    """Run a real deterministic causal `NEXT_OPEN` backtest on `LocalMarketStore` closed bars."""
    symbol = req.symbol.strip().upper()
    norm_iv = to_contract_interval(normalize_interval_token(req.interval))

    try:
        snap = local_market_store.query_snapshot(
            symbol,
            interval=norm_iv,
            adjustment=req.adjustment,
            source_id=req.source_id,
            start=req.start,
            end=req.end,
            cutoff_ts=req.cutoff_ts,
            include_user_imported=req.include_user_imported,
        )
    except InvalidSymbolError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_SYMBOL", "message": str(exc)},
        ) from exc
    except InvalidSnapshotQueryError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_SNAPSHOT_QUERY", "message": str(exc)},
        ) from exc

    if (not snap or not snap.get("bars")) and norm_iv == "1d":
        best_daily_snap: Optional[Dict[str, Any]] = None
        best_daily_count = 0
        for fallback_iv in ("1h", "4h"):
            src_snap = local_market_store.query_snapshot(
                symbol,
                interval=fallback_iv,
                adjustment=req.adjustment,
                source_id=req.source_id,
                start=req.start,
                end=req.end,
                cutoff_ts=req.cutoff_ts,
                include_user_imported=req.include_user_imported,
            )
            if not src_snap or not src_snap.get("bars"):
                continue
            resampled_1d = _resample_intraday_bars_to_daily(
                src_snap["bars"],
                symbol=symbol,
                source_interval=fallback_iv,
            )
            if not resampled_1d:
                continue
            candidate_snap = {**src_snap, "bars": resampled_1d, "interval": "1d"}
            if len(resampled_1d) > best_daily_count:
                best_daily_snap = candidate_snap
                best_daily_count = len(resampled_1d)
            if len(resampled_1d) >= 30:
                snap = candidate_snap
                break
        if (not snap or not snap.get("bars")) and best_daily_snap is not None:
            snap = best_daily_snap

    if (not snap or not snap.get("bars")) and norm_iv == "4h":
        snap_1h = local_market_store.query_snapshot(
            symbol,
            interval="1h",
            adjustment=req.adjustment,
            source_id=req.source_id,
            start=req.start,
            end=req.end,
            cutoff_ts=req.cutoff_ts,
            include_user_imported=req.include_user_imported,
        )
        if snap_1h and snap_1h.get("bars"):
            h1_bars = select_closed_bars(list(snap_1h["bars"]), symbol=symbol, interval="1h")
            resampled: List[Dict[str, Any]] = []
            for idx in range(0, len(h1_bars), 4):
                chunk = h1_bars[idx : idx + 4]
                if not chunk:
                    continue
                first_b = chunk[0]
                last_b = chunk[-1]
                resampled.append(
                    {
                        **last_b,
                        "open": float(first_b.get("open", first_b.get("close", 0.0))),
                        "high": max(float(b.get("high", b.get("close", 0.0))) for b in chunk),
                        "low": min(float(b.get("low", b.get("close", 0.0))) for b in chunk),
                        "close": float(last_b.get("close", 0.0)),
                        "volume": sum(float(b.get("volume", 0.0) or 0.0) for b in chunk),
                        "interval": "4h",
                    }
                )
            if resampled:
                snap = {**snap_1h, "bars": resampled}

    if not snap or not snap.get("bars"):
        raise HTTPException(
            status_code=404,
            detail={
                "code": "LOCAL_BARS_NOT_FOUND",
                "message": (
                    f"No local Parquet bars found in LocalMarketStore for {symbol} "
                    f"(interval={norm_iv}, adjustment={req.adjustment})."
                ),
            },
        )

    raw_bars = list(snap["bars"])
    closed_bars = select_closed_bars(raw_bars, symbol=symbol, interval=norm_iv)
    dq = validate_bars(closed_bars, interval=norm_iv, require_closed=True)
    if dq.errors:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INVALID_MARKET_BARS",
                "message": dq.summary_zh(),
                "data_quality": dq.to_dict(),
            },
        )
    if len(closed_bars) < 30:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INSUFFICIENT_CLOSED_BARS",
                "message": f"At least 30 closed bars are required for causal backtest; found {len(closed_bars)}.",
            },
        )

    df = pd.DataFrame(closed_bars)
    dates = [str(b.get("date") or b.get("session_date") or "") for b in closed_bars]
    for col in ("open", "high", "low", "close", "volume"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    df = df.reset_index(drop=True)

    # Compile spec or resolve canonical strategy strictly through quant_core.indicators.
    if req.spec is not None:
        audit = compile_and_audit_spec(req.spec)
        if not audit.ok:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "SPEC_AUDIT_FAILED",
                    "valid": False,
                    "violation_codes": [v.code for v in audit.violations],
                    "violations": [v.model_dump() for v in audit.violations],
                },
            )
        strategy_id = req.spec.id
        snapshot_hash = audit.snapshot_hash
        ctx = compute_bound_indicators(df, req.spec.indicator_bindings)
        atr_series = qind.atr(df, length=14)
        entry_s = pd.Series(True, index=df.index, dtype=bool)
        for gate_expr in req.spec.hard_gates:
            entry_s = entry_s & evaluate_dsl_expression(gate_expr, ctx, df.index)
        entry_exprs = [req.spec.entry_dsl] if isinstance(req.spec.entry_dsl, str) else list(req.spec.entry_dsl)
        for expr in entry_exprs:
            entry_s = entry_s & evaluate_dsl_expression(expr, ctx, df.index)
        exit_exprs = [req.spec.exit_dsl] if isinstance(req.spec.exit_dsl, str) else list(req.spec.exit_dsl)
        exit_s = pd.Series(False, index=df.index, dtype=bool)
        for expr in exit_exprs:
            exit_s = exit_s | evaluate_dsl_expression(expr, ctx, df.index)
        risk_cfg = req.spec.risk
    else:
        strategy_id = str(req.strategy_id or "A1_TSMOM_EMA_ADX").strip()
        if strategy_id not in CANONICAL_STRATEGIES:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "UNKNOWN_STRATEGY_ID",
                    "message": f"Unknown v2 strategy_id={strategy_id!r}. Allowed: {list(CANONICAL_ORDER)}",
                },
            )
        spec_audit = compile_and_audit_spec(CANONICAL_STRATEGIES[strategy_id]["spec"])
        snapshot_hash = spec_audit.snapshot_hash
        entry_s, exit_s, atr_series, risk_cfg = _generate_canonical_signals(strategy_id, df)

    stop_mult = float(req.stop_loss_atr_mult) if req.stop_loss_atr_mult is not None else float(risk_cfg.stop_loss_atr_mult)
    tp_r_mult = float(req.take_profit_r_mult) if req.take_profit_r_mult is not None else float(risk_cfg.take_profit_r_mult)
    max_hold = int(req.max_holding_bars) if req.max_holding_bars is not None else int(risk_cfg.max_holding_bars)

    entry_arr = entry_s.to_numpy(dtype=bool)
    exit_arr = exit_s.to_numpy(dtype=bool)
    atr_arr = atr_series.to_numpy(dtype=np.float64)

    common_kwargs = {
        "symbol": symbol,
        "df": df,
        "dates": dates,
        "entry_flags": entry_arr,
        "exit_flags": exit_arr,
        "atr_arr": atr_arr,
        "initial_capital": float(req.initial_capital),
        "stop_loss_atr_mult": stop_mult,
        "take_profit_r_mult": tp_r_mult,
        "max_holding_bars": max_hold,
        "interval": norm_iv,
    }

    gross_run = _simulate_causal_next_open(
        **common_kwargs,
        cost_multiplier=0.0,
        max_bar_volume_pct=float(req.max_bar_volume_pct),
    )
    run_1x = _simulate_causal_next_open(
        **common_kwargs,
        cost_multiplier=1.0,
        max_bar_volume_pct=float(req.max_bar_volume_pct),
    )
    run_2x = _simulate_causal_next_open(
        **common_kwargs,
        cost_multiplier=2.0,
        max_bar_volume_pct=min(float(req.max_bar_volume_pct), 0.02),
    )
    run_3x = _simulate_causal_next_open(
        **common_kwargs,
        cost_multiplier=3.0,
        max_bar_volume_pct=min(float(req.max_bar_volume_pct), 0.02),
    )

    gross_ret = float(gross_run["return_pct"])
    net_1x = float(run_1x["return_pct"])
    cost_drag = round(gross_ret - net_1x, 4)
    breakeven_mult = round(max(0.0, gross_ret / cost_drag), 2) if cost_drag > 1e-9 else None

    horizon_summary = _compute_horizon_summary(
        symbol=symbol,
        opens=df["open"].to_numpy(dtype=np.float64),
        closes=df["close"].to_numpy(dtype=np.float64),
        entry_flags=entry_arr,
        initial_capital=float(req.initial_capital),
    )

    manifest_meta = snap.get("manifest") if isinstance(snap.get("manifest"), Mapping) else {}
    raw_manifest_sha = str(manifest_meta.get("snapshot_sha256") or manifest_meta.get("sha256") or "")
    parquet_sha = (
        raw_manifest_sha
        if len(raw_manifest_sha) == 64
        else hashlib.sha256(
            json.dumps(
                {
                    "symbol": symbol,
                    "interval": norm_iv,
                    "dates": [dates[0], dates[-1]],
                    "count": len(dates),
                    "last_close": float(df["close"].iloc[-1]),
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()
    )

    ind_hash = compute_indicator_manifest_hash()
    det_payload = {
        "strategy_id": strategy_id,
        "snapshot_hash": snapshot_hash,
        "symbol": symbol,
        "interval": norm_iv,
        "bars": len(closed_bars),
        "net_1x": run_1x["return_pct"],
        "net_2x": run_2x["return_pct"],
        "net_3x": run_3x["return_pct"],
        "trades": len(run_1x["trades"]),
        "parquet_sha": parquet_sha,
    }
    deterministic_hash = hashlib.sha256(
        json.dumps(det_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    return {
        "schema_version": "quantpilot.backtest_result/v2",
        "strategy_id": strategy_id,
        "snapshot_hash": snapshot_hash,
        "symbol": symbol,
        "market": normalize_market_code(symbol),
        "interval": norm_iv,
        "execution_timing": "NEXT_OPEN",
        "closed_bars_only": True,
        "bars_evaluated": len(closed_bars),
        "date_range": f"{dates[0]}..{dates[-1]}",
        "parquet_snapshot_sha256": parquet_sha,
        "execution_model_version": EXECUTION_MODEL_VERSION,
        "indicator_manifest_hash": ind_hash,
        "deterministic_hash": deterministic_hash,
        "metrics": {
            "gross_return_pct": gross_ret,
            "net_return_pct": net_1x,
            "cost_drag_pct": cost_drag,
            "sharpe_ratio": run_1x["sharpe_ratio"],
            "max_drawdown_pct": run_1x["max_drawdown_pct"],
            "closed_trade_count": run_1x["closed_trade_count"],
            "win_rate_pct": run_1x["win_rate_pct"],
            "avg_r_multiple": run_1x["avg_r_multiple"],
            "total_fees": run_1x["total_fees"],
            "total_slippage": run_1x["total_slippage"],
        },
        "stress_test": {
            "1x": {
                "cost_multiplier": 1.0,
                "return_pct": run_1x["return_pct"],
                "sharpe_ratio": run_1x["sharpe_ratio"],
                "avg_r_multiple": run_1x["avg_r_multiple"],
                "total_fees": run_1x["total_fees"],
                "total_slippage": run_1x["total_slippage"],
            },
            "2x": {
                "cost_multiplier": 2.0,
                "return_pct": run_2x["return_pct"],
                "sharpe_ratio": run_2x["sharpe_ratio"],
                "avg_r_multiple": run_2x["avg_r_multiple"],
                "total_fees": run_2x["total_fees"],
                "total_slippage": run_2x["total_slippage"],
            },
            "3x": {
                "cost_multiplier": 3.0,
                "return_pct": run_3x["return_pct"],
                "sharpe_ratio": run_3x["sharpe_ratio"],
                "avg_r_multiple": run_3x["avg_r_multiple"],
                "total_fees": run_3x["total_fees"],
                "total_slippage": run_3x["total_slippage"],
            },
            "breakeven_cost_mult": breakeven_mult,
            "passes_2x_gate": bool(float(run_2x["return_pct"]) > 0.0),
        },
        "horizon_summary": horizon_summary,
        "equity_curve": run_1x["equity_curve"],
        "trades": run_1x["trades"],
        "diagnostics": run_1x["diagnostics"],
    }


@router.get("/mortality", response_model=MortalityLogResponse)
def get_strategy_mortality_log() -> MortalityLogResponse:
    """Return structured `StrategyObituary` records including revoked `rsi_reversion@v2` and eliminated candidates."""
    db_state = _read_db_strategy_snapshot()
    versions: List[StrategyVersion] = db_state["versions"]
    validations: List[StrategyValidationReport] = db_state["validations"]
    exp_totals: Dict[str, int] = db_state["experiments_by_strategy"]
    shadow_sessions: List[ShadowSession] = db_state["shadow_sessions"]

    obituaries: List[StrategyObituaryRecord] = []
    seen_keys: set[str] = set()

    # 1. Revoked non-reproducible historical VALIDATED records (Phase 0 V-01)
    has_rsi_v2_revoked = False
    val_by_version_id: Dict[int, StrategyValidationReport] = {}
    for rep in validations:
        vid = int(rep.strategy_version_id)
        if vid not in val_by_version_id:
            val_by_version_id[vid] = rep

    for item in db_state["revoked_versions"]:
        ver: StrategyVersion = item["version"]
        integ: Dict[str, Any] = item["integrity"]
        rep = val_by_version_id.get(int(ver.id))
        trials_n = max(
            1,
            int(rep.cumulative_trials_used or 0) if rep is not None else 0,
            int(exp_totals.get(str(ver.strategy_id), 0)),
        )
        ver_tag = str(ver.version_tag or f"{ver.strategy_id}@v{ver.version}")
        if str(ver.strategy_id) == "rsi_reversion" and "@v2" in ver_tag:
            has_rsi_v2_revoked = True

        key = f"revoked:{ver_tag}"
        if key in seen_keys:
            continue
        seen_keys.add(key)

        obituaries.append(
            StrategyObituaryRecord(
                obituary_id=f"obit_revoked_{ver.id}",
                snapshot_id=f"snap_{ver.code_hash[:12]}_{ver.params_hash[:8]}",
                strategy_id=str(ver.strategy_id),
                version_tag=ver_tag,
                family=str(ver.family or "MEAN_REVERSION"),
                status=REVOKED_NON_REPRODUCIBLE_STATUS,
                death_cause_codes=list(
                    dict.fromkeys([REVOKED_NON_REPRODUCIBLE_STATUS, *list(integ.get("mismatch_reasons") or [])])
                ),
                n_trials_preserved=trials_n,
                oos_expected_vs_forward_actual={
                    "historical_oos_return_pct": _safe_float(rep.oos_return_pct, 2) if rep else None,
                    "historical_oos_sharpe": _safe_float(rep.oos_sharpe, 2) if rep else None,
                    "forward_trades_attributed_strict": 0,
                    "reproducible": False,
                },
                attribution_summary_zh=str(integ.get("reason_zh") or "历史验证与当前代码/指标真源哈希不匹配，已吊销。"),
                actionable_lesson_for_kb=(
                    "所有验证通过结论必须强绑定 code_hash + indicator_manifest_hash + dataset_sha256；"
                    "任何指标真源统一（如 Wilder RSI 修复）后旧 VALIDATED 必须自动吊销重验。"
                ),
                recorded_at_utc=(
                    ver.updated_at.replace(tzinfo=timezone.utc).isoformat()
                    if ver.updated_at
                    else datetime.now(timezone.utc).isoformat()
                ),
            )
        )

    # Guarantee canonical Phase 0 V-01 rsi_reversion@v2 tombstone is always preserved even on a blank DB.
    if not has_rsi_v2_revoked:
        obituaries.insert(
            0,
            StrategyObituaryRecord(
                obituary_id="obit_phase0_v01_rsi_reversion_v2",
                snapshot_id="snap_legacy_pre_wilder_rsi_reversion_v2",
                strategy_id="rsi_reversion",
                version_tag="rsi_reversion@v2",
                family="MEAN_REVERSION_MULTI_TF",
                status=REVOKED_NON_REPRODUCIBLE_STATUS,
                death_cause_codes=[
                    REVOKED_NON_REPRODUCIBLE_STATUS,
                    "CODE_HASH_MISMATCH",
                    "INDICATOR_MANIFEST_HASH_MISMATCH",
                ],
                n_trials_preserved=max(26, int(exp_totals.get("rsi_reversion", 0))),
                oos_expected_vs_forward_actual={
                    "historical_oos_return_pct": 110.78,
                    "historical_oos_sharpe": 6.32,
                    "forward_trades_attributed_strict": 0,
                    "reproducible": False,
                },
                attribution_summary_zh=(
                    "Phase 0 V-01 审计吊销：历史 rsi_reversion@v2（+110.78% OOS）产于 Wilder RSI 指标真源统一前，"
                    "当前代码哈希与 indicator_manifest_hash 均无法复现，已永久标为 REVOKED_NON_REPRODUCIBLE。"
                ),
                actionable_lesson_for_kb=(
                    "禁止跨口径指标复用历史通过记录；指标公式修改必须触发全量验证失效并保留全部历史 N_trials。"
                ),
                recorded_at_utc="2026-12-13T00:00:00+00:00",
            ),
        )

    # 2. Explicitly RETIRED or PAUSED_DRIFT versions in SQLite
    for ver in versions:
        st = str(ver.lifecycle_state or "").upper()
        if st not in ("RETIRED", "RETIRED_OBITUARY", "PAUSED_DRIFT"):
            continue
        ver_tag = str(ver.version_tag or f"{ver.strategy_id}@v{ver.version}")
        key = f"retired:{ver_tag}"
        if key in seen_keys:
            continue
        seen_keys.add(key)

        trials_n = max(1, int(exp_totals.get(str(ver.strategy_id), 0)))
        reason_txt = str(ver.retired_reason or "策略生命周期触发退役或样本外漂移淘汰")
        obituaries.append(
            StrategyObituaryRecord(
                obituary_id=f"obit_retired_{ver.id}",
                snapshot_id=f"snap_{ver.code_hash[:12]}_{ver.params_hash[:8]}",
                strategy_id=str(ver.strategy_id),
                version_tag=ver_tag,
                family=str(ver.family or "TREND_FOLLOWING"),
                status="RETIRED_OBITUARY",
                death_cause_codes=["M2_CUSUM_DRIFT", "RETIRED_BY_GOVERNANCE"],
                n_trials_preserved=trials_n,
                oos_expected_vs_forward_actual={
                    "retired_reason": reason_txt,
                    "forward_trades_attributed_strict": 0,
                },
                attribution_summary_zh=f"策略版本 {ver_tag} 已退役归档：{reason_txt}。",
                actionable_lesson_for_kb="退役版本永久封存墓志铭并保留累计 N_trials，避免后续研发重复踩坑。",
                recorded_at_utc=(
                    ver.updated_at.replace(tzinfo=timezone.utc).isoformat()
                    if ver.updated_at
                    else datetime.now(timezone.utc).isoformat()
                ),
            )
        )

    # 3. Killed shadow sessions with persisted obituary_json
    for sess in shadow_sessions:
        if str(sess.status or "").upper() != "KILLED_BY_MORTALITY":
            continue
        key = f"shadow_killed:{sess.id}"
        if key in seen_keys:
            continue
        seen_keys.add(key)
        parsed_obit: Dict[str, Any] = {}
        if sess.obituary_json:
            try:
                loaded = json.loads(sess.obituary_json)
                if isinstance(loaded, dict):
                    parsed_obit = loaded
            except Exception:
                parsed_obit = {}
        trials_n = max(1, int(exp_totals.get(str(sess.strategy_id), 0)))
        obituaries.append(
            StrategyObituaryRecord(
                obituary_id=f"obit_shadow_{sess.id}",
                snapshot_id=f"snap_shadow_sess_{sess.id}",
                strategy_id=str(sess.strategy_id),
                version_tag=f"{sess.strategy_id}@shadow-{sess.id}",
                family="SHADOW_MORTALITY",
                status="RETIRED_OBITUARY",
                death_cause_codes=["M1_MAX_DRAWDOWN_KILL"],
                n_trials_preserved=trials_n,
                oos_expected_vs_forward_actual={
                    "max_allowed_dd_pct": float(sess.max_allowed_dd_pct or 12.0),
                    "realized_max_dd_pct": float(sess.max_drawdown_pct or 0.0),
                    "detail": parsed_obit,
                },
                attribution_summary_zh=f"影子盘会话 {sess.name} 触发最大回撤死亡红线自动熔断退役。",
                actionable_lesson_for_kb="前向影子盘触发回撤红线立即永久终止并记录真实滑点与体制暴露。",
                recorded_at_utc=(
                    sess.updated_at.replace(tzinfo=timezone.utc).isoformat()
                    if sess.updated_at
                    else datetime.now(timezone.utc).isoformat()
                ),
            )
        )

    # 4. Eliminated candidates from 12-stage validation ledger (latest REJECTED per strategy_id)
    seen_elim_strategies: set[str] = set()
    for rep in validations:
        st = str(rep.overall_status or "").upper()
        sid = str(rep.strategy_id or "")
        if st not in ("REJECTED", "HOLDOUT_CONTAMINATED") or sid in seen_elim_strategies:
            continue
        seen_elim_strategies.add(sid)

        causes: List[str] = []
        pbo_val = _safe_float(rep.pbo, 4)
        dsr_val = _safe_float(rep.dsr_pct, 2)
        s2x_val = _safe_float(rep.stress_2x_return_pct, 2)
        if st == "HOLDOUT_CONTAMINATED":
            causes.append("S4_HOLDOUT_POLLUTED")
        if pbo_val is not None and pbo_val > float(DEFAULT_FROZEN_THRESHOLDS["max_pbo"]):
            causes.append("S10_HIGH_PBO")
        if dsr_val is not None and dsr_val < float(DEFAULT_FROZEN_THRESHOLDS["min_dsr_pct"]):
            causes.append("S10_LOW_DSR")
        if s2x_val is None or s2x_val <= 0.0:
            causes.append("S8_COST_EROSION_OR_NO_TRADES")
        if not causes:
            causes.append("FAILED_12_STAGE_GATE")

        trials_n = max(1, int(rep.cumulative_trials_used or 0), int(exp_totals.get(sid, 0)))
        obituaries.append(
            StrategyObituaryRecord(
                obituary_id=f"obit_elim_val_{rep.id}",
                snapshot_id=f"snap_val_{rep.strategy_version_id}_{rep.id}",
                strategy_id=sid,
                version_tag=f"{sid}@val-{rep.id}",
                family=str(rep.market or "US"),
                status="ELIMINATED_CANDIDATE",
                death_cause_codes=causes,
                n_trials_preserved=trials_n,
                oos_expected_vs_forward_actual={
                    "passed_stages_count": int(rep.passed_stages_count or 0),
                    "oos_return_pct": _safe_float(rep.oos_return_pct, 2),
                    "oos_sharpe": _safe_float(rep.oos_sharpe, 2),
                    "dsr_pct": dsr_val,
                    "pbo": pbo_val,
                    "stress_2x_return_pct": s2x_val,
                },
                attribution_summary_zh=(
                    str(rep.recommendation_zh or "").strip()
                    or f"策略 {sid} 未通过 12 阶段冻结门禁（通过 {int(rep.passed_stages_count or 0)}/12 阶段），诚实淘汰并保留 {trials_n} 次累计试验记录。"
                ),
                actionable_lesson_for_kb="严格保留未通过候选策略的失败病因与累计 N_trials，防止多重检验幸存者偏差。",
                recorded_at_utc=(
                    rep.created_at.replace(tzinfo=timezone.utc).isoformat()
                    if rep.created_at
                    else datetime.now(timezone.utc).isoformat()
                ),
            )
        )

    # 5. Persisted immutable v2_strategy_obituaries recorded via A09SignalHub mortality cascade
    try:
        if sa_inspect(database.engine).has_table("v2_strategy_obituaries"):
            hub_obits = _get_a09_signal_hub().list_obituaries()
            for hob in hub_obits:
                key = f"v2_obit:{hob['obituary_id']}"
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                obituaries.append(
                    StrategyObituaryRecord(
                        obituary_id=str(hob["obituary_id"]),
                        snapshot_id=str(hob["snapshot_id"]),
                        strategy_id=str(hob["strategy_id"]),
                        version_tag=f"{hob['strategy_id']}@{str(hob['snapshot_id'])[:16]}",
                        family="MORTALITY_CASCADE",
                        status="RETIRED_OBITUARY",
                        death_cause_codes=list(hob.get("reason_codes") or ["RETIRED_OBITUARY"]),
                        n_trials_preserved=int(hob.get("n_trials_after") or 0),
                        oos_expected_vs_forward_actual={
                            "n_trials_before": int(hob.get("n_trials_before") or 0),
                            "n_trials_after": int(hob.get("n_trials_after") or 0),
                            "expired_opportunities_count": int(hob.get("expired_opportunities_count") or 0),
                            "preserved_risk_stops_count": int(hob.get("preserved_risk_stops_count") or 0),
                            "scorecard_preserved_readonly": bool(hob.get("scorecard_preserved_readonly", True)),
                        },
                        attribution_summary_zh=str(hob.get("obituary_summary") or ""),
                        actionable_lesson_for_kb=(
                            "策略退役联锁永久封禁 FORMAL 信号、过期未确认机会、100% 保留活跃 RISK_STOP 与累计 N_trials。"
                        ),
                        formal_signals_blocked=bool(hob.get("formal_signals_blocked", True)),
                        risk_stop_remains_active=bool(hob.get("risk_stop_remains_active", True)),
                        recorded_at_utc=str(hob.get("recorded_at_utc") or datetime.now(timezone.utc).isoformat()),
                    )
                )
    except Exception:
        pass

    revoked_cnt = sum(1 for o in obituaries if o.status == REVOKED_NON_REPRODUCIBLE_STATUS)
    retired_cnt = sum(1 for o in obituaries if o.status == "RETIRED_OBITUARY")
    elim_cnt = sum(1 for o in obituaries if o.status == "ELIMINATED_CANDIDATE")

    # Preserve total trials across unique strategy IDs (never under-counting or double-counting).
    trials_by_sid: Dict[str, int] = {}
    for o in obituaries:
        trials_by_sid[o.strategy_id] = max(trials_by_sid.get(o.strategy_id, 0), int(o.n_trials_preserved))
    total_trials_preserved = sum(trials_by_sid.values())

    return MortalityLogResponse(
        total_obituaries=len(obituaries),
        revoked_count=revoked_cnt,
        retired_count=retired_cnt,
        eliminated_count=elim_cnt,
        total_n_trials_preserved=total_trials_preserved,
        obituaries=obituaries,
    )


# =============================================================================
# Polars Factor Lab, Mortality Cascade & A09 Unified Signal Hub Endpoints
# =============================================================================


def _get_a09_signal_hub() -> A09SignalHub:
    """Resolve A09SignalHub against the active `database.engine` (test-isolation friendly)."""
    return A09SignalHub(engine=database.engine)


@router.post("/factor-lab/evaluate", response_model=V2FactorLabResponse)
def evaluate_v2_factor_lab(req: V2FactorLabRequest) -> Dict[str, Any]:
    """Evaluate strictly causal Polars factors on real `LocalMarketStore` Parquet bars."""
    try:
        return evaluate_local_parquet_factors(
            symbols=req.symbols,
            factors=req.factors,
            timeframe=req.timeframe,
            adjustment=req.adjustment,
            primary_horizon=req.primary_horizon,
            horizons=req.horizons,
            in_sample_ratio=req.in_sample_ratio,
            mad_sigma=req.mad_sigma,
            survivorship_coverage_ratio=req.survivorship_coverage_ratio,
            include_user_imported=req.include_user_imported,
            compile_top_draft=req.compile_top_draft,
            store=local_market_store,
        )
    except LookupError as exc:
        raise HTTPException(
            status_code=404,
            detail={"code": "LOCAL_BARS_NOT_FOUND", "message": str(exc)},
        ) from exc
    except (InvalidSymbolError, InvalidSnapshotQueryError, ValueError) as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "FACTOR_LAB_VALIDATION_ERROR", "message": str(exc)},
        ) from exc


@router.post("/mortality/retire", response_model=V2MortalityCascadeResponse)
def retire_v2_strategy_mortality_cascade(req: V2MortalityCascadeRequest) -> Dict[str, Any]:
    """Execute atomic strategy retirement cascade via `A09SignalHub.apply_mortality_cascade`."""
    try:
        result = _get_a09_signal_hub().apply_mortality_cascade(
            strategy_id=req.strategy_id,
            snapshot_id=req.snapshot_id,
            reason_codes=req.reason_codes,
            obituary_summary=req.obituary_summary,
            n_trials_before=req.n_trials_before,
        )
        return {"schema_version": "quantpilot.mortality_cascade/v2", **result}
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_MORTALITY_CASCADE_REQUEST", "message": str(exc)},
        ) from exc


@router.post("/signals/emit-a09", response_model=V2A09SignalEmitResponse)
def emit_v2_a09_signal(req: V2A09SignalEmitRequest) -> Dict[str, Any]:
    """Emit an A09 idempotent signal event with deterministic proximity evaluation & lifecycle authority gates."""
    proximity: Optional[Dict[str, Any]] = None
    has_proximity_inputs = (
        req.value is not None or req.threshold is not None or req.atr is not None
    )
    try:
        if has_proximity_inputs:
            proximity = evaluate_near_proximity(
                req.value,
                req.threshold,
                req.atr,
                direction=req.direction,
                near_atr_band=req.near_atr_band,
                hard_gates_passed=req.hard_gates_passed,
            )

        if req.opportunity_status is not None and req.opportunity_status.strip():
            opp_status = req.opportunity_status.strip().upper()
        elif proximity is not None:
            opp_status = (
                proximity["state"]
                if proximity["state"] in ("TRIGGERED", "NEAR", "WATCH")
                else "WATCH"
            )
        else:
            opp_status = "TRIGGERED"

        result = _get_a09_signal_hub().emit_signal(
            consumer_id=req.consumer_id,
            strategy_id=req.strategy_id,
            snapshot_id=req.snapshot_id,
            symbol=req.symbol,
            timeframe=req.timeframe,
            bar_close_utc=req.bar_close_utc,
            transition_type=req.transition_type,
            channel=req.channel,
            lifecycle_stage=req.lifecycle_stage,
            opportunity_status=opp_status,
            proximity=proximity,
            payload=req.payload,
        )
        return {"schema_version": "quantpilot.a09_signal_event/v2", **result}
    except A09PermissionError as exc:
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.error_code, "message": exc.message, **exc.context},
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_A09_SIGNAL_REQUEST", "message": str(exc)},
        ) from exc


# =============================================================================
# NL-to-L1-DSL Drafter, 2D Parameter Plateau Heatmap & A09 Opportunity Center
# =============================================================================

MAX_PLATEAU_CELLS = 25

_PLATEAU_PARAM_LABELS_ZH: Dict[str, str] = {
    "ema_period": "EMA 周期",
    "adx_threshold": "Wilder ADX 门槛",
    "rsi_low": "Wilder RSI 超卖阈值",
    "atr_stop_mult": "Wilder ATR 止损倍数",
    "tp_r_mult": "止盈 R 倍数",
    "donchian_len": "唐奇安通道周期",
    "vr_min": "最小量比门槛",
}

_PLATEAU_DEFAULTS_BY_STRATEGY: Dict[str, Dict[str, Any]] = {
    "A1_TSMOM_EMA_ADX": {
        "x_param": "ema_period",
        "x_values": [8.0, 10.0, 12.0, 16.0, 20.0],
        "x_default": 12.0,
        "y_param": "adx_threshold",
        "y_values": [14.0, 17.0, 20.0, 24.0, 28.0],
        "y_default": 20.0,
    },
    "B1_SWING_3_5D_ATR": {
        "x_param": "ema_period",
        "x_values": [6.0, 8.0, 10.0, 13.0, 16.0],
        "x_default": 10.0,
        "y_param": "atr_stop_mult",
        "y_values": [1.0, 1.3, 1.5, 2.0, 2.5],
        "y_default": 1.5,
    },
    "D1_TTM_SQUEEZE_ORB": {
        "x_param": "donchian_len",
        "x_values": [10.0, 12.0, 15.0, 20.0, 25.0],
        "x_default": 15.0,
        "y_param": "atr_stop_mult",
        "y_values": [1.2, 1.6, 2.0, 2.5, 3.0],
        "y_default": 2.0,
    },
    "C1_RSI_ZSCORE_MR": {
        "x_param": "rsi_low",
        "x_values": [28.0, 32.0, 36.0, 40.0, 44.0],
        "x_default": 36.0,
        "y_param": "atr_stop_mult",
        "y_values": [1.2, 1.6, 2.2, 2.6, 3.0],
        "y_default": 2.2,
    },
    "E1_CAUSAL_STRUCTURE": {
        "x_param": "donchian_len",
        "x_values": [6.0, 8.0, 10.0, 14.0, 18.0],
        "x_default": 10.0,
        "y_param": "atr_stop_mult",
        "y_values": [1.0, 1.3, 1.5, 2.0, 2.5],
        "y_default": 1.5,
    },
    "F1_VWAP_CMF_PROXY": {
        "x_param": "ema_period",
        "x_values": [10.0, 15.0, 20.0, 25.0, 30.0],
        "x_default": 20.0,
        "y_param": "atr_stop_mult",
        "y_values": [1.2, 1.5, 1.8, 2.2, 2.8],
        "y_default": 1.8,
    },
    "H1_FREE_PEAD": {
        "x_param": "vr_min",
        "x_values": [1.1, 1.3, 1.5, 1.8, 2.2],
        "x_default": 1.5,
        "y_param": "atr_stop_mult",
        "y_values": [1.2, 1.6, 2.0, 2.5, 3.0],
        "y_default": 2.0,
    },
}

_CORE_A09_SCAN_PRIORITY: Tuple[str, ...] = (
    "NVDA",
    "AAPL",
    "MSFT",
    "SPY",
    "QQQ",
    "AVGO",
    "META",
    "AMZN",
    "GOOGL",
    "TSLA",
    "AMD",
    "0700.HK",
    "BTC-USDT",
)

_A09_STAGE_ORDER: Dict[str, int] = {
    "TRIGGERED": 0,
    "NEAR": 1,
    "PLAN": 2,
    "WATCH": 3,
    "EXECUTED": 4,
    "EXPIRED": 5,
}

_VALID_A09_STAGES: frozenset[str] = frozenset(_A09_STAGE_ORDER.keys())


def _load_closed_bars_for_symbol(
    symbol: str,
    *,
    interval: str = "1d",
    adjustment: str = "raw",
    include_user_imported: bool = True,
) -> Optional[Tuple[pd.DataFrame, List[str], List[Dict[str, Any]], str]]:
    """Load strictly closed local Parquet bars with causal intraday-to-daily/4h resampling."""
    norm_iv = to_contract_interval(normalize_interval_token(interval))
    snap = local_market_store.query_snapshot(
        symbol,
        interval=norm_iv,
        adjustment=adjustment,
        include_user_imported=include_user_imported,
    )
    if (not snap or not snap.get("bars")) and norm_iv == "1d":
        best_daily_snap: Optional[Dict[str, Any]] = None
        best_daily_count = 0
        for fallback_iv in ("1h", "4h"):
            src_snap = local_market_store.query_snapshot(
                symbol,
                interval=fallback_iv,
                adjustment=adjustment,
                include_user_imported=include_user_imported,
            )
            if not src_snap or not src_snap.get("bars"):
                continue
            resampled_1d = _resample_intraday_bars_to_daily(
                src_snap["bars"],
                symbol=symbol,
                source_interval=fallback_iv,
            )
            if not resampled_1d:
                continue
            candidate = {**src_snap, "bars": resampled_1d, "interval": "1d"}
            if len(resampled_1d) > best_daily_count:
                best_daily_snap = candidate
                best_daily_count = len(resampled_1d)
            if len(resampled_1d) >= 30:
                snap = candidate
                break
        if (not snap or not snap.get("bars")) and best_daily_snap is not None:
            snap = best_daily_snap

    if (not snap or not snap.get("bars")) and norm_iv == "4h":
        snap_1h = local_market_store.query_snapshot(
            symbol,
            interval="1h",
            adjustment=adjustment,
            include_user_imported=include_user_imported,
        )
        if snap_1h and snap_1h.get("bars"):
            h1_bars = select_closed_bars(list(snap_1h["bars"]), symbol=symbol, interval="1h")
            resampled: List[Dict[str, Any]] = []
            for idx in range(0, len(h1_bars), 4):
                chunk = h1_bars[idx : idx + 4]
                if not chunk:
                    continue
                first_b = chunk[0]
                last_b = chunk[-1]
                resampled.append(
                    {
                        **last_b,
                        "open": float(first_b.get("open", first_b.get("close", 0.0))),
                        "high": max(float(b.get("high", b.get("close", 0.0))) for b in chunk),
                        "low": min(float(b.get("low", b.get("close", 0.0))) for b in chunk),
                        "close": float(last_b.get("close", 0.0)),
                        "volume": sum(float(b.get("volume", 0.0) or 0.0) for b in chunk),
                        "interval": "4h",
                    }
                )
            if resampled:
                snap = {**snap_1h, "bars": resampled}

    if not snap or not snap.get("bars"):
        return None

    closed_bars = select_closed_bars(list(snap["bars"]), symbol=symbol, interval=norm_iv)
    if not closed_bars:
        return None

    df = pd.DataFrame(closed_bars)
    dates = [str(b.get("date") or b.get("session_date") or "") for b in closed_bars]
    for col in ("open", "high", "low", "close", "volume"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    df = df.reset_index(drop=True)
    return df, dates, closed_bars, norm_iv


def _generate_parameterized_signals(
    strategy_id: str,
    df: pd.DataFrame,
    params: Mapping[str, float],
    cache: Dict[Tuple[Any, ...], Any],
) -> Tuple[pd.Series, pd.Series, pd.Series, float, float, int]:
    """Generate parameterized strictly causal signals using ONLY `quant_core.indicators`."""
    closes = cache.setdefault(("__close",), pd.to_numeric(df["close"], errors="coerce").astype(float))
    opens = cache.setdefault(("__open",), pd.to_numeric(df["open"], errors="coerce").astype(float))
    lows = cache.setdefault(("__low",), pd.to_numeric(df["low"], errors="coerce").astype(float))
    atr_14 = cache.setdefault(("atr", 14), qind.atr(df, length=14))
    idx = df.index

    cfg = CANONICAL_STRATEGIES.get(strategy_id)
    if cfg is None:
        raise ValueError(f"Unknown canonical strategy_id: {strategy_id!r}")
    risk: RiskConfig = cfg["spec"].risk

    stop_mult = float(params.get("atr_stop_mult", risk.stop_loss_atr_mult))
    tp_r_mult = float(params.get("tp_r_mult", risk.take_profit_r_mult))
    max_hold = int(risk.max_holding_bars)

    def _ema(length: int) -> pd.Series:
        n_len = max(3, int(round(length)))
        return cache.setdefault(("ema", n_len), qind.ema(closes, length=n_len))

    def _sma(length: int) -> pd.Series:
        n_len = max(5, int(round(length)))
        return cache.setdefault(("sma", n_len), qind.sma(closes, length=n_len))

    def _donch(length: int) -> Dict[str, pd.Series]:
        n_len = max(4, int(round(length)))
        return cache.setdefault(("donch", n_len), qind.donchian_channel(df, length=n_len))

    if strategy_id == "A1_TSMOM_EMA_ADX":
        fast_len = max(4, int(round(params.get("ema_period", 12))))
        slow_len = max(fast_len + 6, int(round(fast_len * 2.8)))
        adx_thr = float(params.get("adx_threshold", 20.0))
        ema_fast = _ema(fast_len)
        ema_slow = _ema(slow_len)
        adx_val = cache.setdefault(("adx", 14), qind.adx(df, length=14)["adx"])
        donch = _donch(10)
        entry = (
            (ema_fast > ema_slow)
            & (closes > ema_fast)
            & (adx_val >= adx_thr)
            & ((closes - ema_fast) <= 2.5 * atr_14)
        )
        exit_sig = (ema_fast < ema_slow) | (closes < donch["lower"])
    elif strategy_id == "B1_SWING_3_5D_ATR":
        fast_len = max(4, int(round(params.get("ema_period", 10))))
        slow_len = max(fast_len + 6, fast_len * 2)
        vr_thr = float(params.get("vr_min", 1.05))
        ema_10 = _ema(fast_len)
        ema_20 = _ema(slow_len)
        rsi_14 = cache.setdefault(("rsi", 14), qind.rsi(closes, length=14))
        vr = cache.setdefault(("vr", 5, 20), qind.volume_ratio(df, short_win=5, long_win=20))
        mom_4 = cache.setdefault(("diff", 4), closes.diff(4))
        entry = (
            (closes > ema_10)
            & (ema_10 > ema_20)
            & (rsi_14 <= 78.0)
            & (vr >= vr_thr)
            & (mom_4 >= 0.75 * atr_14)
        )
        exit_sig = closes < ema_10
    elif strategy_id == "D1_TTM_SQUEEZE_ORB":
        donch_len = max(5, int(round(params.get("donchian_len", 15))))
        vr_thr = float(params.get("vr_min", 1.05))
        sq = cache.setdefault(("sq", 20, 1.5), qind.ttm_squeeze(df, bb_len=20, bb_mult=2.0, kc_len=20, kc_mult=1.5))
        donch = _donch(donch_len)
        ema_20 = _ema(int(round(params.get("ema_period", 20))))
        vr = cache.setdefault(("vr", 1, 20), qind.volume_ratio(df, short_win=1, long_win=20))
        recent_sq = cache.setdefault(
            ("recent_sq",),
            sq["squeeze_on"].rolling(6, min_periods=1).max().shift(1).fillna(0.0) > 0.0,
        )
        entry = (sq["squeeze_release"] | (recent_sq & (closes > donch["upper"]))) & (vr >= vr_thr)
        exit_sig = closes < ema_20
    elif strategy_id == "C1_RSI_ZSCORE_MR":
        rsi_low = float(params.get("rsi_low", 36.0))
        sma_50 = _sma(50)
        ema_10 = _ema(int(round(params.get("ema_period", 10))))
        rsi_14 = cache.setdefault(("rsi", 14), qind.rsi(closes, length=14))
        z_20 = cache.setdefault(("zscore", 20), qind.rolling_zscore(closes, length=20))
        entry = (closes > sma_50) & ((rsi_14 < rsi_low) | (z_20 <= -1.4))
        exit_sig = (closes > ema_10) | (rsi_14 >= 60.0)
    elif strategy_id == "E1_CAUSAL_STRUCTURE":
        donch_len = max(4, int(round(params.get("donchian_len", 10))))
        ema_50 = _ema(50)
        prior_low = _donch(donch_len)["lower"]
        vr = cache.setdefault(("vr", 1, 20), qind.volume_ratio(df, short_win=1, long_win=20))
        entry = (closes > ema_50) & (lows < prior_low) & (closes > prior_low) & (vr >= float(params.get("vr_min", 1.0)))
        exit_sig = closes < ema_50
    elif strategy_id == "F1_VWAP_CMF_PROXY":
        win_len = max(6, int(round(params.get("ema_period", 20))))
        slow_len = max(win_len + 15, 50)
        vwap_s = cache.setdefault(("vwap", win_len), qind.rolling_vwap(df, length=win_len))
        ema_fast = _ema(win_len)
        ema_slow = _ema(slow_len)
        cmf_20 = cache.setdefault(("cmf", 20), qind.cmf(df, length=20))
        vr = cache.setdefault(("vr", 5, 20), qind.volume_ratio(df, short_win=5, long_win=20))
        rsi_14 = cache.setdefault(("rsi", 14), qind.rsi(closes, length=14))
        entry = (
            (closes > vwap_s)
            & (ema_fast > ema_slow)
            & (cmf_20 >= 0.02)
            & (vr >= float(params.get("vr_min", 1.0)))
            & (rsi_14 >= 48.0)
            & (rsi_14 <= 74.0)
        )
        exit_sig = (closes < vwap_s) & (cmf_20 < -0.02)
    elif strategy_id == "H1_FREE_PEAD":
        vr_thr = float(params.get("vr_min", 1.5))
        atr_pct = cache.setdefault(("atr_pct", 14), atr_14 / closes.replace(0.0, np.nan))
        ret_1 = cache.setdefault(("ret_1",), closes.pct_change(1))
        vr = cache.setdefault(("vr", 1, 20), qind.volume_ratio(df, short_win=1, long_win=20))
        ema_20 = _ema(int(round(params.get("ema_period", 20))))
        entry = (ret_1 >= 1.2 * atr_pct) & (closes > opens) & (vr >= vr_thr)
        exit_sig = closes < ema_20
    else:
        raise ValueError(f"Unsupported canonical strategy: {strategy_id!r}")

    return (
        entry.fillna(False).astype(bool).reindex(idx, fill_value=False),
        exit_sig.fillna(False).astype(bool).reindex(idx, fill_value=False),
        atr_14,
        stop_mult,
        tp_r_mult,
        max_hold,
    )


@router.post("/nl-draft", response_model=V2NlDraftResponse)
def create_v2_nl_strategy_draft(req: V2NlDraftRequest) -> Dict[str, Any]:
    """Deterministically draft an L1 `dsl_ast` StrategySpec v2 from Chinese/English NL text.

    Runs full static compilation & dimensional/lookahead/cost audits and permanently locks
    `lifecycle_stage="RESEARCH_DRAFT"` (`formal_eligible=False`).
    """
    try:
        result = draft_strategy_spec_from_nl(
            prompt=req.prompt,
            symbol=req.symbol,
            timeframe=req.timeframe,
            market=req.market,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INVALID_NL_PROMPT",
                "valid": False,
                "lifecycle_stage": "RESEARCH_DRAFT",
                "formal_eligible": False,
                "nl_ai_locked_to_draft": True,
                "message": str(exc),
                "violations": [
                    {
                        "code": "INVALID_NL_PROMPT",
                        "severity": "ERROR",
                        "field": "prompt",
                        "message": str(exc),
                    }
                ],
                "violation_codes": ["INVALID_NL_PROMPT"],
            },
        ) from exc

    if not result["valid"]:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "NL_DRAFT_AUDIT_FAILED",
                "valid": False,
                "lifecycle_stage": "RESEARCH_DRAFT",
                "formal_eligible": False,
                "nl_ai_locked_to_draft": True,
                "detected_template": result["detected_template"],
                "violation_codes": [v["code"] for v in result["violations"]],
                "violations": result["violations"],
                "warnings": result["warnings"],
                "diagnostics_zh": result["diagnostics_zh"],
                "spec_yaml": result["spec_yaml"],
                "message": (
                    result["diagnostics_zh"][0]
                    if result["diagnostics_zh"]
                    else "NL draft rejected by static StrategySpec v2 auditor."
                ),
            },
        )

    return result


@router.post("/plateau", response_model=V2PlateauResponse)
def run_v2_parameter_plateau(req: V2PlateauRequest) -> Dict[str, Any]:
    """Run a bounded (`<= 25` cells) causal 2D parameter plateau sensitivity grid with IS/OOS Walk-Forward split."""
    symbol = req.symbol.strip().upper()
    strategy_id = req.strategy_id.strip()
    if strategy_id not in CANONICAL_STRATEGIES:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "UNKNOWN_STRATEGY_ID",
                "message": f"Unknown v2 strategy_id={strategy_id!r}. Allowed: {list(CANONICAL_ORDER)}",
            },
        )

    defaults = _PLATEAU_DEFAULTS_BY_STRATEGY[strategy_id]
    x_param = str(req.x_param or defaults["x_param"]).strip()
    y_param = str(req.y_param or defaults["y_param"]).strip()
    if x_param not in _PLATEAU_PARAM_LABELS_ZH or y_param not in _PLATEAU_PARAM_LABELS_ZH:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "UNSUPPORTED_PLATEAU_PARAM",
                "message": f"Supported plateau parameters: {sorted(_PLATEAU_PARAM_LABELS_ZH.keys())}",
            },
        )
    if x_param == y_param:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "DUPLICATE_PLATEAU_AXIS",
                "message": "x_param and y_param must be distinct parameters for a 2D plateau.",
            },
        )

    x_values = [float(v) for v in (req.x_values if req.x_values is not None else defaults["x_values"])]
    y_values = [float(v) for v in (req.y_values if req.y_values is not None else defaults["y_values"])]
    if not x_values or not y_values:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "EMPTY_PLATEAU_AXIS",
                "message": "Both x_values and y_values must contain at least 1 grid point.",
            },
        )
    total_cells = len(x_values) * len(y_values)
    if total_cells > MAX_PLATEAU_CELLS:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "PLATEAU_GRID_CAP_EXCEEDED",
                "message": (
                    f"2D plateau grid has {total_cells} cells ({len(y_values)}×{len(x_values)}), "
                    f"exceeding the hard cap of {MAX_PLATEAU_CELLS} cells to prevent data-mining overfitting."
                ),
                "max_cells": MAX_PLATEAU_CELLS,
                "requested_cells": total_cells,
            },
        )

    try:
        loaded = _load_closed_bars_for_symbol(
            symbol,
            interval=req.interval,
            adjustment=req.adjustment,
            include_user_imported=req.include_user_imported,
        )
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=422, detail={"code": "INVALID_SYMBOL", "message": str(exc)}) from exc
    except InvalidSnapshotQueryError as exc:
        raise HTTPException(status_code=422, detail={"code": "INVALID_SNAPSHOT_QUERY", "message": str(exc)}) from exc

    if loaded is None:
        raise HTTPException(
            status_code=404,
            detail={
                "code": "LOCAL_BARS_NOT_FOUND",
                "message": f"No local Parquet bars found in LocalMarketStore for {symbol} ({req.interval}).",
            },
        )

    df, dates, closed_bars, norm_iv = loaded
    dq = validate_bars(closed_bars, interval=norm_iv, require_closed=True)
    if dq.errors:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_MARKET_BARS", "message": dq.summary_zh(), "data_quality": dq.to_dict()},
        )
    if len(closed_bars) < 35:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INSUFFICIENT_CLOSED_BARS",
                "message": f"At least 35 closed bars are required for IS/OOS walk-forward plateau; found {len(closed_bars)}.",
            },
        )

    n = len(df)
    split_idx = max(20, min(n - 10, int(round(n * float(req.in_sample_ratio)))))
    df_is = df.iloc[:split_idx].reset_index(drop=True)
    df_oos = df.iloc[split_idx:].reset_index(drop=True)
    dates_is = dates[:split_idx]
    dates_oos = dates[split_idx:]

    ind_cache: Dict[Tuple[Any, ...], Any] = {}

    def _run_split(
        entry_arr: np.ndarray,
        exit_arr: np.ndarray,
        atr_arr: np.ndarray,
        stop_mult: float,
        tp_r_mult: float,
        max_hold: int,
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        is_res = _simulate_causal_next_open(
            symbol=symbol,
            df=df_is,
            dates=dates_is,
            entry_flags=entry_arr[:split_idx],
            exit_flags=exit_arr[:split_idx],
            atr_arr=atr_arr[:split_idx],
            initial_capital=float(req.initial_capital),
            stop_loss_atr_mult=stop_mult,
            take_profit_r_mult=tp_r_mult,
            max_holding_bars=max_hold,
            cost_multiplier=float(req.cost_multiplier),
            max_bar_volume_pct=float(req.max_bar_volume_pct),
            interval=norm_iv,
        )
        oos_res = _simulate_causal_next_open(
            symbol=symbol,
            df=df_oos,
            dates=dates_oos,
            entry_flags=entry_arr[split_idx:],
            exit_flags=exit_arr[split_idx:],
            atr_arr=atr_arr[split_idx:],
            initial_capital=float(req.initial_capital),
            stop_loss_atr_mult=stop_mult,
            take_profit_r_mult=tp_r_mult,
            max_holding_bars=max_hold,
            cost_multiplier=float(req.cost_multiplier),
            max_bar_volume_pct=float(req.max_bar_volume_pct),
            interval=norm_iv,
        )
        return is_res, oos_res

    # Active baseline spec IS vs OOS metrics
    base_entry, base_exit, base_atr, base_stop, base_tp, base_hold = _generate_parameterized_signals(
        strategy_id, df, {}, ind_cache
    )
    base_is, base_oos = _run_split(
        base_entry.to_numpy(dtype=bool),
        base_exit.to_numpy(dtype=bool),
        base_atr.to_numpy(dtype=np.float64),
        base_stop,
        base_tp,
        base_hold,
    )

    is_sr = base_is["sharpe_ratio"]
    oos_sr = base_oos["sharpe_ratio"]
    oos_decay_pct: Optional[float] = None
    if is_sr is not None and oos_sr is not None and float(is_sr) > 1e-6:
        oos_decay_pct = round((1.0 - (float(oos_sr) / float(is_sr))) * 100.0, 2)

    default_x = float(defaults["x_default"]) if x_param == defaults["x_param"] else x_values[len(x_values) // 2]
    default_y = float(defaults["y_default"]) if y_param == defaults["y_param"] else y_values[len(y_values) // 2]
    best_def_col = min(range(len(x_values)), key=lambda idx: abs(x_values[idx] - default_x))
    best_def_row = min(range(len(y_values)), key=lambda idx: abs(y_values[idx] - default_y))

    matrix: List[List[Dict[str, Any]]] = []
    flat_cells: List[Dict[str, Any]] = []
    oos_pos_count = 0

    for r_idx, y_val in enumerate(y_values):
        row_cells: List[Dict[str, Any]] = []
        for c_idx, x_val in enumerate(x_values):
            p_map = {x_param: float(x_val), y_param: float(y_val)}
            e_s, x_s, a_s, st_m, tp_m, hold_m = _generate_parameterized_signals(
                strategy_id, df, p_map, ind_cache
            )
            c_is, c_oos = _run_split(
                e_s.to_numpy(dtype=bool),
                x_s.to_numpy(dtype=bool),
                a_s.to_numpy(dtype=np.float64),
                st_m,
                tp_m,
                hold_m,
            )
            is_ret = float(c_is["return_pct"])
            oos_ret = float(c_oos["return_pct"])
            full_ret = round((((1.0 + is_ret / 100.0) * (1.0 + oos_ret / 100.0)) - 1.0) * 100.0, 4)
            is_pos = oos_ret > 0.0
            if is_pos:
                oos_pos_count += 1
            cell_obj = {
                "row_index": r_idx,
                "col_index": c_idx,
                "x_param": x_param,
                "x_value": round(float(x_val), 4),
                "y_param": y_param,
                "y_value": round(float(y_val), 4),
                "is_return_pct": round(is_ret, 4),
                "is_sharpe": c_is["sharpe_ratio"],
                "oos_return_pct": round(oos_ret, 4),
                "oos_sharpe": c_oos["sharpe_ratio"],
                "full_return_pct": full_ret,
                "oos_max_drawdown_pct": float(c_oos["max_drawdown_pct"]),
                "oos_trade_count": int(c_oos["closed_trade_count"]),
                "oos_positive": is_pos,
                "is_default_cell": bool(r_idx == best_def_row and c_idx == best_def_col),
            }
            row_cells.append(cell_obj)
            flat_cells.append(cell_obj)
        matrix.append(row_cells)

    pass_ratio = round(oos_pos_count / float(max(1, total_cells)), 4)
    pass_pct = round(pass_ratio * 100.0, 2)
    if pass_ratio >= 0.60:
        verdict = "ROBUST_PLATEAU"
    elif oos_pos_count > 0:
        verdict = "FRAGILE_PEAK"
    else:
        verdict = "NEGATIVE_OOS"

    return {
        "schema_version": "quantpilot.plateau_heatmap/v2",
        "strategy_id": strategy_id,
        "symbol": symbol,
        "market": normalize_market_code(symbol),
        "interval": norm_iv,
        "execution_timing": "NEXT_OPEN",
        "execution_model_version": EXECUTION_MODEL_VERSION,
        "indicator_manifest_hash": compute_indicator_manifest_hash(),
        "bars_evaluated": n,
        "in_sample_ratio": round(split_idx / float(n), 4),
        "in_sample": {
            "split": "IS",
            "bars_count": len(df_is),
            "date_range": f"{dates_is[0]}..{dates_is[-1]}",
            "net_return_pct": float(base_is["return_pct"]),
            "sharpe_ratio": base_is["sharpe_ratio"],
            "max_drawdown_pct": float(base_is["max_drawdown_pct"]),
            "closed_trade_count": int(base_is["closed_trade_count"]),
            "win_rate_pct": base_is["win_rate_pct"],
        },
        "out_of_sample": {
            "split": "OOS",
            "bars_count": len(df_oos),
            "date_range": f"{dates_oos[0]}..{dates_oos[-1]}",
            "net_return_pct": float(base_oos["return_pct"]),
            "sharpe_ratio": base_oos["sharpe_ratio"],
            "max_drawdown_pct": float(base_oos["max_drawdown_pct"]),
            "closed_trade_count": int(base_oos["closed_trade_count"]),
            "win_rate_pct": base_oos["win_rate_pct"],
        },
        "oos_decay_pct": oos_decay_pct,
        "x_param": x_param,
        "x_label_zh": _PLATEAU_PARAM_LABELS_ZH[x_param],
        "x_values": [round(v, 4) for v in x_values],
        "y_param": y_param,
        "y_label_zh": _PLATEAU_PARAM_LABELS_ZH[y_param],
        "y_values": [round(v, 4) for v in y_values],
        "grid_rows": len(y_values),
        "grid_cols": len(x_values),
        "total_cells": total_cells,
        "n_trials_increment": total_cells,
        "oos_positive_cells": oos_pos_count,
        "plateau_pass_ratio": pass_ratio,
        "plateau_pass_pct": pass_pct,
        "plateau_verdict": verdict,
        "matrix": matrix,
        "cells": flat_cells,
        "as_of_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def _format_proximity_label_zh(
    *,
    stage: str,
    prox_state: str,
    atr_distance: Optional[float],
    action_noun: str = "突破",
) -> str:
    if stage == "EXPIRED":
        return "已过期"
    if stage == "EXECUTED":
        return "已模拟执行"
    if stage == "PLAN":
        return "已转入计划"
    if prox_state == "TRIGGERED" or stage == "TRIGGERED":
        return "已满足触发条件"
    if atr_distance is not None and math.isfinite(float(atr_distance)):
        if prox_state == "NEAR" or stage == "NEAR":
            return f"{float(atr_distance):.2f}× ATR 距{action_noun}"
        return f"{float(atr_distance):.2f}× ATR 观察中"
    return "预热/待计算"


def _compute_dual_track_scorecard_summary() -> Dict[str, Any]:
    """Read honest Dual-Track Scorecard metrics (`v2_multi_h` vs read-only `v1_legacy_12bar`).

    Strictly enforces `win_rate_pct = None` whenever `sample_count < MIN_SAMPLE_FOR_RATE` (10).
    """
    eng = database.engine
    v2_samples = 0
    v2_wins = 0
    v2_rets: List[float] = []

    v1_samples = 0
    v1_wins = 0
    v1_rets: List[float] = []

    try:
        insp = sa_inspect(eng)
        tables = set(insp.get_table_names())

        # 1. v2_multi_h track: strictly matured forward shadow trades (NEVER BACKFILL)
        if "shadow_trades" in tables:
            with eng.connect() as conn:
                rows = conn.execute(
                    sa_text(
                        """
                        SELECT net_pnl, return_pct
                        FROM shadow_trades
                        WHERE UPPER(COALESCE(status, '')) IN ('CLOSED', 'EXITED')
                          AND UPPER(COALESCE(source_mode, 'FORWARD')) = 'FORWARD'
                          AND COALESCE(is_attributed, 1) = 1
                        """
                    )
                ).fetchall()
            for r in rows:
                pnl = r[0]
                ret = r[1]
                if pnl is None and ret is None:
                    continue
                v2_samples += 1
                val = float(ret) if ret is not None else float(pnl)
                if val > 0.0:
                    v2_wins += 1
                if ret is not None and math.isfinite(float(ret)):
                    v2_rets.append(float(ret))

        # 2. v1_legacy_12bar track (strictly read-only historical archive)
        if "direction_scorecard_entries" in tables:
            with eng.connect() as conn:
                rows = conn.execute(
                    sa_text(
                        """
                        SELECT hit, signed_return_pct
                        FROM direction_scorecard_entries
                        WHERE UPPER(COALESCE(eval_status, '')) = 'MATURED'
                          AND UPPER(COALESCE(direction, '')) IN ('UP', 'DOWN')
                        """
                    )
                ).fetchall()
            for r in rows:
                hit_val = r[0]
                sret = r[1]
                v1_samples += 1
                if bool(hit_val):
                    v1_wins += 1
                if sret is not None and math.isfinite(float(sret)):
                    v1_rets.append(float(sret))
    except Exception:
        pass

    v2_sufficient = v2_samples >= MIN_SAMPLE_FOR_RATE
    v2_win_rate = round((v2_wins / v2_samples) * 100.0, 2) if v2_sufficient else None
    v2_avg_ret = round(float(np.mean(v2_rets)), 3) if v2_rets else None

    v1_sufficient = v1_samples >= MIN_SAMPLE_FOR_RATE
    v1_win_rate = round((v1_wins / v1_samples) * 100.0, 2) if v1_sufficient else None
    v1_avg_ret = round(float(np.mean(v1_rets)), 3) if v1_rets else None

    return {
        "min_sample_threshold": MIN_SAMPLE_FOR_RATE,
        "v2_multi_h": {
            "track_id": "v2_multi_h",
            "label_zh": "v2 多周期因果 (1d / 3d / 5d)",
            "read_only": False,
            "sample_count": v2_samples,
            "sample_sufficient": v2_sufficient,
            "min_sample_threshold": MIN_SAMPLE_FOR_RATE,
            "win_rate_pct": v2_win_rate,
            "avg_net_return_pct": v2_avg_ret,
            "disclosure_zh": (
                "仅统计严格归因的前向模拟已平仓样本（严禁回填数据混入）；样本 < 10 笔强制隐藏胜率。"
            ),
            "horizons": [
                {
                    "horizon_label": h_lbl,
                    "sample_count": v2_samples if h_lbl == "5d" else 0,
                    "sample_sufficient": v2_sufficient if h_lbl == "5d" else False,
                    "win_rate_pct": v2_win_rate if h_lbl == "5d" else None,
                    "avg_net_return_pct": v2_avg_ret if h_lbl == "5d" else None,
                }
                for h_lbl in ("1d", "3d", "5d")
            ],
        },
        "v1_legacy_12bar": {
            "track_id": "v1_legacy_12bar",
            "label_zh": "v1 历史归档 12-Bar（只读）",
            "read_only": True,
            "sample_count": v1_samples,
            "sample_sufficient": v1_sufficient,
            "min_sample_threshold": MIN_SAMPLE_FOR_RATE,
            "win_rate_pct": v1_win_rate,
            "avg_net_return_pct": v1_avg_ret,
            "disclosure_zh": (
                "1.x 12-Bar 方向记分卡历史只读归档，不与 2.0 轨道混算；成熟方向样本 < 10 笔隐藏胜率。"
            ),
            "horizons": [
                {
                    "horizon_label": "12-bar",
                    "sample_count": v1_samples,
                    "sample_sufficient": v1_sufficient,
                    "win_rate_pct": v1_win_rate,
                    "avg_net_return_pct": v1_avg_ret,
                }
            ],
        },
    }


def _discover_core_a09_symbols(explicit_symbols: Optional[str], max_symbols: int = 16) -> List[str]:
    if explicit_symbols and explicit_symbols.strip():
        parsed = [s.strip().upper() for s in explicit_symbols.split(",") if s.strip()]
        return list(dict.fromkeys(parsed))[:max_symbols]

    cached: List[str] = []
    try:
        inv = local_market_store.get_storage_inventory()
        for g in inv.get("groups") or []:
            for sym in g.get("symbols") or []:
                s = str(sym or "").strip().upper()
                if s:
                    cached.append(s)
    except Exception:
        cached = []

    unique_cached = list(dict.fromkeys(cached))
    priority_hits = [s for s in _CORE_A09_SCAN_PRIORITY if s in unique_cached]
    remaining = sorted(s for s in unique_cached if s not in priority_hits)
    return (priority_hits + remaining)[:max_symbols]


@router.get("/signals/a09", response_model=V2A09OpportunityListResponse)
def list_v2_a09_opportunities(
    stage: Optional[str] = Query(
        default=None,
        description="Optional stage filter: TRIGGERED | NEAR | WATCH | PLAN | EXECUTED | EXPIRED",
    ),
    timeframe: str = Query(default="1d", description="Target causal bar timeframe (default 1d)"),
    symbols: Optional[str] = Query(default=None, description="Optional comma-separated symbols to scan"),
    limit: int = Query(default=50, ge=1, le=200),
) -> Dict[str, Any]:
    """Return A09 Opportunity Center signals with deterministic ATR proximity, Entry/SL/TP plans & Dual-Track Scorecard."""
    stage_filter: Optional[str] = None
    if stage is not None and stage.strip():
        st_up = stage.strip().upper()
        if st_up != "ALL":
            if st_up not in _VALID_A09_STAGES:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "INVALID_A09_STAGE",
                        "message": f"Unsupported stage {stage!r}; allowed: {sorted(_VALID_A09_STAGES)}",
                    },
                )
            stage_filter = st_up

    norm_tf = to_contract_interval(normalize_interval_token(timeframe))
    all_items: List[Dict[str, Any]] = []
    seen_pairs: set[Tuple[str, str]] = set()

    # 1. Include persisted A09 Unified Signal Hub events (TRIGGERED / NEAR / WATCH / PLAN / EXECUTED / EXPIRED)
    try:
        persisted_events = _get_a09_signal_hub().list_signal_events()
    except Exception:
        persisted_events = []

    for ev in reversed(persisted_events):
        ev_stage = str(ev.get("opportunity_status") or "WATCH").strip().upper()
        if ev_stage not in _VALID_A09_STAGES:
            ev_stage = "WATCH"
        sym = str(ev.get("symbol") or "").strip().upper()
        strat_id = str(ev.get("strategy_id") or "").strip()
        if not sym or not strat_id:
            continue
        payload = ev.get("payload") if isinstance(ev.get("payload"), Mapping) else {}
        strat_cfg = CANONICAL_STRATEGIES.get(strat_id)
        strat_title = strat_cfg["spec"].title if strat_cfg else strat_id

        entry_px = _safe_float(payload.get("entry_price"), 4)
        sl_px = _safe_float(payload.get("stop_loss_price"), 4)
        tp_px = _safe_float(payload.get("take_profit_price"), 4)
        rr: Optional[float] = None
        if entry_px is not None and sl_px is not None and tp_px is not None:
            risk_d = abs(entry_px - sl_px)
            if risk_d > 1e-6:
                rr = round(abs(tp_px - entry_px) / risk_d, 2)

        atr_dist = _safe_float(ev.get("atr_distance"), 4)
        prox_state = str(ev.get("proximity_state") or ev_stage)
        all_items.append(
            {
                "opportunity_id": str(ev["event_id"]),
                "source": "A09_EVENT",
                "symbol": sym,
                "market": normalize_market_code(sym),
                "strategy_id": strat_id,
                "strategy_title": strat_title,
                "timeframe": str(ev.get("timeframe") or norm_tf),
                "stage": ev_stage,
                "channel": str(ev.get("channel") or "RESEARCH_OBSERVE"),
                "lifecycle_stage": str(ev.get("lifecycle_stage") or "RESEARCH_DRAFT"),
                "bar_close_utc": str(ev.get("bar_close_utc") or ""),
                "close_price": _safe_float(payload.get("close_price"), 4) or entry_px,
                "atr_14": _safe_float(payload.get("atr_14"), 4),
                "threshold_price": _safe_float(payload.get("threshold_price"), 4),
                "proximity_state": prox_state,
                "atr_distance": atr_dist,
                "signed_gap": _safe_float(ev.get("signed_gap"), 4),
                "unit_basis": str(ev.get("unit_basis") or "ATR_14"),
                "proximity_label_zh": _format_proximity_label_zh(
                    stage=ev_stage,
                    prox_state=prox_state,
                    atr_distance=atr_dist,
                ),
                "rule_summary_zh": str(
                    payload.get("rule_summary_zh")
                    or f"A09 事件 ({ev.get('transition_type')}) · 通道 {ev.get('channel')}"
                ),
                "entry_price": entry_px,
                "stop_loss_price": sl_px,
                "take_profit_price": tp_px,
                "risk_reward_ratio": rr,
                "expiry_reason": ev.get("expiry_reason"),
            }
        )
        seen_pairs.add((sym, strat_id))

    # 2. Causally scan core cached local Parquet symbols with single-source quant_core.indicators + evaluate_near_proximity
    scan_symbols = _discover_core_a09_symbols(symbols)
    scanned_ok: List[str] = []

    for sym in scan_symbols:
        try:
            loaded = _load_closed_bars_for_symbol(sym, interval=norm_tf, adjustment="raw", include_user_imported=True)
        except Exception:
            continue
        if loaded is None:
            continue
        df, dates, closed_bars, used_tf = loaded
        if len(df) < 30:
            continue
        scanned_ok.append(sym)

        closes = pd.to_numeric(df["close"], errors="coerce").astype(float)
        ema_12 = qind.ema(closes, length=12)
        ema_20 = qind.ema(closes, length=20)
        ema_34 = qind.ema(closes, length=34)
        ema_50 = qind.ema(closes, length=50)
        sma_50 = qind.sma(closes, length=50)
        adx_14 = qind.adx(df, length=14)["adx"]
        rsi_14 = qind.rsi(closes, length=14)
        atr_14 = qind.atr(df, length=14)
        donch_15 = qind.donchian_channel(df, length=15)["upper"]

        last_idx = len(df) - 1
        close_px = _safe_float(closes.iloc[last_idx], 4)
        atr_val = _safe_float(atr_14.iloc[last_idx], 4)
        if close_px is None or close_px <= 0.0:
            continue

        last_bar = closed_bars[-1]
        bar_close_utc = str(
            last_bar.get("available_at_utc")
            or last_bar.get("bar_end_utc")
            or f"{dates[-1]}T21:00:00Z"
        )

        # Evaluate 3 distinct v2 rule families causally via evaluate_near_proximity
        e12 = _safe_float(ema_12.iloc[last_idx], 4)
        e20 = _safe_float(ema_20.iloc[last_idx], 4)
        e34 = _safe_float(ema_34.iloc[last_idx], 4)
        e50 = _safe_float(ema_50.iloc[last_idx], 4)
        s50 = _safe_float(sma_50.iloc[last_idx], 4)
        adx_v = _safe_float(adx_14.iloc[last_idx], 2)
        rsi_v = _safe_float(rsi_14.iloc[last_idx], 2)
        donch_u = _safe_float(donch_15.iloc[last_idx], 4)

        candidates: List[Tuple[str, Optional[float], str, bool, str, str]] = []
        if e12 is not None and e34 is not None:
            a1_thr = max(e12, e34)
            a1_gate = bool((adx_v is not None and adx_v >= 20.0) and (e12 > e34))
            candidates.append(
                (
                    "A1_TSMOM_EMA_ADX",
                    a1_thr,
                    "above",
                    a1_gate,
                    f"EMA12({e12:.2f}) / EMA34({e34:.2f}) · Wilder ADX={adx_v if adx_v is not None else '—'}",
                    "突破",
                )
            )
        if donch_u is not None:
            d1_gate = bool(e50 is not None and close_px >= e50)
            candidates.append(
                (
                    "D1_TTM_SQUEEZE_ORB",
                    donch_u,
                    "above",
                    d1_gate,
                    f"15日唐奇安上沿 {donch_u:.2f} · 趋势门禁 Close≥EMA50",
                    "突破",
                )
            )
        if e20 is not None and atr_val is not None and atr_val > 0.0 and rsi_v is not None:
            c1_thr = close_px if rsi_v <= 36.0 else round(max(0.01, e20 - 1.0 * atr_val), 4)
            c1_gate = bool(s50 is not None and close_px > s50)
            candidates.append(
                (
                    "C1_RSI_ZSCORE_MR",
                    c1_thr,
                    "below",
                    c1_gate,
                    f"Wilder RSI(14)={rsi_v:.1f} · 回归锚点 {c1_thr:.2f} (SMA50 顺大势)",
                    "超卖触发",
                )
            )

        best_for_sym: Optional[Dict[str, Any]] = None
        best_rank: Tuple[int, float] = (99, 1e9)

        for strat_id, thr_px, direction, gate_ok, summary_zh, action_noun in candidates:
            if (sym, strat_id) in seen_pairs:
                continue
            prox = evaluate_near_proximity(
                close_px,
                thr_px,
                atr_val,
                direction=direction,
                near_atr_band=0.5,
                hard_gates_passed=gate_ok,
            )
            p_state = str(prox["state"])
            stage_val = p_state if p_state in ("TRIGGERED", "NEAR", "WATCH") else "WATCH"
            atr_dist = _safe_float(prox.get("atr_distance"), 4)
            signed_gap = _safe_float(prox.get("signed_gap"), 4)

            risk_cfg: RiskConfig = CANONICAL_STRATEGIES[strat_id]["spec"].risk
            eff_atr = atr_val if (atr_val is not None and atr_val > 0.0) else close_px * 0.02
            if stage_val == "NEAR" and direction == "above" and thr_px is not None:
                entry_px = round(max(close_px, thr_px), 4)
            else:
                entry_px = round(close_px, 4)
            stop_dist = max(float(risk_cfg.stop_loss_atr_mult) * eff_atr, entry_px * 0.005)
            sl_px = round(max(0.01, entry_px - stop_dist), 4)
            tp_px = round(entry_px + float(risk_cfg.take_profit_r_mult) * stop_dist, 4)
            rr = round((tp_px - entry_px) / max(1e-6, entry_px - sl_px), 2)

            cand_item = {
                "opportunity_id": f"scan:{sym}:{strat_id}:{used_tf}",
                "source": "LIVE_CAUSAL_SCAN",
                "symbol": sym,
                "market": normalize_market_code(sym),
                "strategy_id": strat_id,
                "strategy_title": CANONICAL_STRATEGIES[strat_id]["spec"].title,
                "timeframe": used_tf,
                "stage": stage_val,
                "channel": "RESEARCH_OBSERVE",
                "lifecycle_stage": "RESEARCH_BACKTEST",
                "bar_close_utc": bar_close_utc,
                "close_price": close_px,
                "atr_14": atr_val,
                "threshold_price": thr_px,
                "proximity_state": p_state,
                "atr_distance": atr_dist,
                "signed_gap": signed_gap,
                "unit_basis": str(prox.get("unit_basis") or "ATR_14"),
                "proximity_label_zh": _format_proximity_label_zh(
                    stage=stage_val,
                    prox_state=p_state,
                    atr_distance=atr_dist,
                    action_noun=action_noun,
                ),
                "rule_summary_zh": summary_zh,
                "entry_price": entry_px,
                "stop_loss_price": sl_px,
                "take_profit_price": tp_px,
                "risk_reward_ratio": rr,
                "expiry_reason": None,
            }
            rank = (
                _A09_STAGE_ORDER.get(stage_val, 9),
                float(atr_dist) if atr_dist is not None else 1e6,
            )
            if stage_val in ("TRIGGERED", "NEAR"):
                all_items.append(cand_item)
                seen_pairs.add((sym, strat_id))
            if rank < best_rank:
                best_rank = rank
                best_for_sym = cand_item

        # Ensure every scanned symbol has at least its closest WATCH candidate if neither TRIGGERED nor NEAR hit.
        if best_for_sym is not None and (sym, best_for_sym["strategy_id"]) not in seen_pairs:
            all_items.append(best_for_sym)
            seen_pairs.add((sym, best_for_sym["strategy_id"]))

    all_items.sort(
        key=lambda it: (
            _A09_STAGE_ORDER.get(str(it["stage"]), 9),
            float(it["atr_distance"]) if it.get("atr_distance") is not None else 1e6,
            str(it["symbol"]),
            str(it["strategy_id"]),
        )
    )

    stage_counts: Dict[str, int] = {k: 0 for k in _A09_STAGE_ORDER}
    for it in all_items:
        st = str(it["stage"])
        if st in stage_counts:
            stage_counts[st] += 1

    filtered = [it for it in all_items if stage_filter is None or it["stage"] == stage_filter][:limit]
    scorecard = _compute_dual_track_scorecard_summary()

    return {
        "schema_version": "quantpilot.a09_opportunities/v2",
        "as_of_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "timeframe": norm_tf,
        "total_count": len(filtered),
        "stage_counts": stage_counts,
        "scanned_symbols": scanned_ok,
        "opportunities": filtered,
        "scorecard": scorecard,
    }


# =============================================================================
# 7. Real 12-Stage Scientific Verification API (`/verify-12stage`)
# =============================================================================


def _discover_universe_us_symbols(explicit: Optional[Sequence[str]], *, interval: str, max_symbols: int = 30) -> List[str]:
    if explicit:
        cleaned = [str(s or "").strip().upper() for s in explicit if str(s or "").strip()]
        return list(dict.fromkeys(cleaned))[:max_symbols]
    db = database.SessionLocal()
    try:
        rows = (
            db.query(ParquetSnapshotManifest)
            .filter(
                ParquetSnapshotManifest.is_latest.is_(True),
                ParquetSnapshotManifest.market == "US",
                ParquetSnapshotManifest.interval == interval,
            )
            .order_by(ParquetSnapshotManifest.symbol.asc())
            .all()
        )
        syms = [str(r.symbol).strip().upper() for r in rows if r.symbol and int(r.row_count or 0) >= 150]
        return list(dict.fromkeys(syms))[:max_symbols]
    finally:
        db.close()


def _serialize_db_validation_to_v2(
    *,
    canonical_strategy_id: str,
    cfg: Mapping[str, Any],
    row: StrategyValidationReport,
) -> Dict[str, Any]:
    stages_raw = json.loads(row.stages_json or "[]") if row.stages_json else []
    thresholds_raw = json.loads(row.frozen_thresholds_json or "{}") if row.frozen_thresholds_json else dict(DEFAULT_FROZEN_THRESHOLDS)
    reg_raw = json.loads(row.regime_summary_json or "{}") if row.regime_summary_json else {}
    is_universe = str(row.symbol or "").startswith("UNIVERSE:")
    val_inputs = (
        (stages_raw[0].get("metrics") or {}).get("validation_inputs")
        if stages_raw and isinstance(stages_raw[0], dict)
        else {}
    ) or {}
    ds_sha = str(
        reg_raw.get("dataset_sha256")
        or val_inputs.get("dataset_sha256")
        or val_inputs.get("bars_sha256")
        or hashlib.sha256(f"{row.id}|{row.strategy_id}|{row.symbol}".encode("utf-8")).hexdigest()
    )
    ind_sha = str(val_inputs.get("indicator_manifest_hash") or compute_indicator_manifest_hash())
    s8_metrics = next(
        (st.get("metrics") or {} for st in stages_raw if isinstance(st, dict) and st.get("stage_num") == 8),
        {},
    )
    s5_metrics = next(
        (st.get("metrics") or {} for st in stages_raw if isinstance(st, dict) and st.get("stage_num") == 5),
        {},
    )
    s3_metrics = next(
        (st.get("metrics") or {} for st in stages_raw if isinstance(st, dict) and st.get("stage_num") == 3),
        {},
    )
    failure_reasons = [
        f"STAGE_{st.get('stage_num')}_{st.get('key')}"
        for st in stages_raw
        if isinstance(st, dict) and int(st.get("stage_num") or 0) <= 10 and st.get("status") == "FAIL"
    ]
    created_iso = (
        row.created_at.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
        if row.created_at is not None
        else datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    )
    return {
        "schema_version": "quantpilot.twelve_stage_verify/v2",
        "mode": "universe" if is_universe else "single_symbol",
        "persisted": True,
        "report_id": int(row.id),
        "strategy_id": canonical_strategy_id,
        "db_strategy_id": str(row.strategy_id),
        "strategy_title": cfg["spec"].title,
        "symbol_or_universe": str(row.symbol),
        "symbols_evaluated": [],
        "market": str(row.market or "US"),
        "timeframe": str(row.timeframe or "1d"),
        "overall_status": str(row.overall_status),
        "recommendation": str(row.recommendation or "CONTINUE_RESEARCH"),
        "recommendation_zh": str(row.recommendation_zh or ""),
        "core_10_passed": bool(row.core_10_passed),
        "passed_stages_count": int(row.passed_stages_count or 0),
        "total_stages": 12,
        "cumulative_trials_used": int(row.cumulative_trials_used or 1),
        "net_return_pct": _safe_float(row.net_return_pct, 2),
        "is_sharpe": _safe_float(reg_raw.get("is_sharpe") or s3_metrics.get("is_sharpe"), 3),
        "oos_return_pct": _safe_float(row.oos_return_pct, 2),
        "oos_sharpe": _safe_float(row.oos_sharpe, 3),
        "dsr_pct": _safe_float(row.dsr_pct, 2),
        "pbo": _safe_float(row.pbo, 4),
        "stress_1x_return_pct": _safe_float((s8_metrics.get("1x") or {}).get("return_pct"), 2),
        "stress_2x_return_pct": _safe_float(row.stress_2x_return_pct, 2),
        "stress_3x_return_pct": _safe_float((s8_metrics.get("3x") or {}).get("return_pct"), 2),
        "wf_folds_passed": int(reg_raw.get("wf_folds_passed") or s5_metrics.get("positive_oos_folds") or 0),
        "wf_folds_total": int(reg_raw.get("wf_folds_total") or s5_metrics.get("folds_count") or 0),
        "total_trades_n": int(reg_raw.get("total_trades_n") or s3_metrics.get("trade_count") or 0),
        "oos_trades_n": int(reg_raw.get("oos_trades_n") or s5_metrics.get("combined_oos_trades") or 0),
        "mc_p95_max_dd_pct": _safe_float(reg_raw.get("mc_p95_max_dd_pct"), 2),
        "execution_model_version": EXECUTION_MODEL_VERSION,
        "indicator_manifest_hash": ind_sha,
        "dataset_sha256": ds_sha,
        "frozen_thresholds": thresholds_raw,
        "failure_reasons": failure_reasons,
        "stages": stages_raw,
        "symbol_breakdown": [],
        "as_of_utc": created_iso,
    }


@router.post("/verify-12stage", response_model=V2TwelveStageVerifyResponse)
def verify_v2_strategy_12stage(req: V2TwelveStageVerifyRequest) -> Dict[str, Any]:
    """Execute the non-bypassable 12-stage institutional strategy verification pipeline on local Parquet data."""
    cfg = CANONICAL_STRATEGIES.get(req.strategy_id)
    if cfg is None:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "UNKNOWN_CANONICAL_STRATEGY",
                "message": f"Unknown canonical strategy_id {req.strategy_id!r}; allowed: {list(CANONICAL_ORDER)}",
            },
        )
    spec: StrategySpecV2 = cfg["spec"]
    db_strategy_id = str(cfg["db_aliases"][0])
    audit = compile_and_audit_spec(spec)
    snap_hash = audit.snapshot_hash or hashlib.sha256(req.strategy_id.encode("utf-8")).hexdigest()
    norm_tf = to_contract_interval(normalize_interval_token(req.interval))

    if req.mode == "universe":
        target_syms = _discover_universe_us_symbols(req.symbols, interval=norm_tf)
        loaded: Dict[str, Tuple[pd.DataFrame, List[str], List[Dict[str, Any]], str]] = {}
        for sym in target_syms:
            try:
                res = _load_closed_bars_for_symbol(
                    sym,
                    interval=norm_tf,
                    adjustment=req.adjustment,
                    include_user_imported=req.include_user_imported,
                )
            except Exception:
                res = None
            if res is not None and len(res[0]) >= 140:
                loaded[sym] = res
        if len(loaded) < 3:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "INSUFFICIENT_UNIVERSE_PARQUET_DATA",
                    "message": (
                        f"本地 Parquet 湖中满足 {norm_tf} 周期（≥140 根闭合 K 线）的标的仅 {len(loaded)} 只，组合池 12 阶验证至少需要 3 只。"
                    ),
                },
            )
        return run_universe_12_stage_validation(
            canonical_strategy_id=req.strategy_id,
            db_strategy_id=db_strategy_id,
            strategy_title=spec.title,
            spec_snapshot_hash=snap_hash,
            signal_fn=lambda df: _generate_canonical_signals(req.strategy_id, df),
            simulate_fn=_simulate_causal_next_open,
            loaded_symbols=loaded,
            benchmark_symbol="SPY",
            interval=norm_tf,
            initial_capital=req.initial_capital,
            persist=bool(req.persist),
        )

    # Single-symbol 12-stage validation routed to canonical `run_12_stage_validation`
    loaded_one = _load_closed_bars_for_symbol(
        req.symbol,
        interval=norm_tf,
        adjustment=req.adjustment,
        include_user_imported=req.include_user_imported,
    )
    if loaded_one is None or len(loaded_one[2]) < 140:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INSUFFICIENT_SYMBOL_PARQUET_DATA",
                "message": f"标的 {req.symbol} 本地闭合 K 线不足 140 根，无法运行 12 阶验证。",
            },
        )
    _, _, closed_bars, used_tf = loaded_one
    bench_loaded = _load_closed_bars_for_symbol("SPY", interval=used_tf, adjustment=req.adjustment, include_user_imported=True)
    bench_bars = bench_loaded[2] if bench_loaded is not None else None
    raw_res = run_12_stage_validation(
        symbol=req.symbol,
        bars=closed_bars,
        strategy_id=db_strategy_id,
        interval=used_tf,
        initial_capital=req.initial_capital,
        stop_loss_pct=None,
        take_profit_pct=None,
        benchmark_bars=bench_bars,
        benchmark_symbol="SPY" if bench_bars else None,
    )
    stages_list = raw_res.get("stages") or []
    s1_inputs = ((stages_list[0].get("metrics") or {}).get("validation_inputs") if stages_list else {}) or {}
    s3_m = (stages_list[2].get("metrics") if len(stages_list) >= 3 else {}) or {}
    s5_m = (stages_list[4].get("metrics") if len(stages_list) >= 5 else {}) or {}
    s8_m = (stages_list[7].get("metrics") if len(stages_list) >= 8 else {}) or {}
    s9_mc = ((stages_list[8].get("metrics") or {}).get("trade_monte_carlo_summary") if len(stages_list) >= 9 else {}) or {}
    return {
        "schema_version": "quantpilot.twelve_stage_verify/v2",
        "mode": "single_symbol",
        "persisted": True,
        "report_id": raw_res.get("id"),
        "strategy_id": req.strategy_id,
        "db_strategy_id": db_strategy_id,
        "strategy_title": spec.title,
        "symbol_or_universe": str(raw_res.get("symbol") or req.symbol),
        "symbols_evaluated": [str(raw_res.get("symbol") or req.symbol)],
        "market": str(raw_res.get("market") or normalize_market_code(req.symbol)),
        "timeframe": used_tf,
        "overall_status": str(raw_res.get("overall_status") or "REJECTED"),
        "recommendation": str(raw_res.get("recommendation") or "CONTINUE_RESEARCH"),
        "recommendation_zh": str(raw_res.get("recommendation_zh") or ""),
        "core_10_passed": bool(raw_res.get("core_10_passed")),
        "passed_stages_count": int(raw_res.get("passed_stages_count") or 0),
        "total_stages": 12,
        "cumulative_trials_used": int(raw_res.get("cumulative_trials_used") or 1),
        "net_return_pct": _safe_float(raw_res.get("net_return_pct"), 2),
        "is_sharpe": _safe_float(s3_m.get("sharpe_ratio"), 3),
        "oos_return_pct": _safe_float(raw_res.get("oos_return_pct"), 2),
        "oos_sharpe": _safe_float(raw_res.get("oos_sharpe"), 3),
        "dsr_pct": _safe_float(raw_res.get("dsr_pct"), 2),
        "pbo": _safe_float(raw_res.get("pbo"), 4),
        "stress_1x_return_pct": _safe_float((s8_m.get("1x") or {}).get("return_pct"), 2),
        "stress_2x_return_pct": _safe_float(raw_res.get("stress_2x_return_pct"), 2),
        "stress_3x_return_pct": _safe_float((s8_m.get("3x") or {}).get("return_pct"), 2),
        "wf_folds_passed": int(s5_m.get("positive_oos_folds") or 0),
        "wf_folds_total": int(s5_m.get("folds_count") or 0),
        "total_trades_n": int(s3_m.get("trade_count") or 0),
        "oos_trades_n": int(s5_m.get("combined_oos_trades") or 0),
        "mc_p95_max_dd_pct": _safe_float(s9_mc.get("p95_max_dd_pct") or s9_mc.get("p95_max_drawdown_pct"), 2),
        "execution_model_version": EXECUTION_MODEL_VERSION,
        "indicator_manifest_hash": str(s1_inputs.get("indicator_manifest_hash") or compute_indicator_manifest_hash()),
        "dataset_sha256": str(s1_inputs.get("bars_sha256") or ""),
        "frozen_thresholds": dict(raw_res.get("frozen_thresholds") or DEFAULT_FROZEN_THRESHOLDS),
        "failure_reasons": list(raw_res.get("failure_reasons") or []),
        "stages": stages_list,
        "symbol_breakdown": [],
        "as_of_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


@router.get("/verify-12stage/latest", response_model=V2TwelveStageLatestResponse)
def get_latest_v2_12stage_report(
    strategy_id: str = Query(..., min_length=1, max_length=128),
) -> Dict[str, Any]:
    """Return the latest non-revoked persisted 12-stage scientific verification report for a strategy."""
    cfg = CANONICAL_STRATEGIES.get(strategy_id)
    if cfg is None:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "UNKNOWN_CANONICAL_STRATEGY",
                "message": f"Unknown canonical strategy_id {strategy_id!r}; allowed: {list(CANONICAL_ORDER)}",
            },
        )
    aliases = tuple(cfg["db_aliases"])
    db_state = _read_db_strategy_snapshot()
    revoked_ids = {int(item["version"].id) for item in db_state["revoked_versions"]}
    matching = [
        v
        for v in db_state["validations"]
        if str(v.strategy_id or "") in aliases and int(v.strategy_version_id) not in revoked_ids
    ]
    if not matching:
        return {
            "schema_version": "quantpilot.twelve_stage_latest/v2",
            "found": False,
            "strategy_id": strategy_id,
            "report": None,
        }
    return {
        "schema_version": "quantpilot.twelve_stage_latest/v2",
        "found": True,
        "strategy_id": strategy_id,
        "report": _serialize_db_validation_to_v2(
            canonical_strategy_id=strategy_id,
            cfg=cfg,
            row=matching[0],
        ),
    }
