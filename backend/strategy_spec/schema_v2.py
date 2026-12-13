"""QuantPilot AI 2.0 — Unified StrategySpec v2 Schema, Static Compiler & Dimensional Auditor.

Implements `docs/v2_architecture/06_unified_quant_engine_spec.md` §3:
  - Single Pydantic v2 `StrategySpecV2` contract (JSON & YAML isomorphic) with explicit
    `idea_card`, dimensional `indicator_bindings` (`PRICE | RATIO_0_100 | PCT | VOL_RATIO |
    ZSCORE | ATR | BOOL`), L1 `entry_dsl` / `exit_dsl` AST expressions, risk guardrails,
    locked `execution_timing="NEXT_OPEN"`, and `consumer_capabilities`.
  - Static compiler & auditor `compile_and_audit_spec(spec)`:
      1. Rejects hardcoded `slippage_bps` / `commission` overrides anywhere in the spec
         (all execution friction must defer to `backend/backtest/execution_model.py`).
      2. Rejects lookahead expressions (`shift(-n)`, `future_*`, `lead(...)`, `bfill(...)`,
         `center=True`, `next_*`).
      3. Enforces dimensional unit consistency & scale sanity (e.g., rejects `rsi_14 < 0.7`
         and cross-unit comparisons such as `close > rsi_14`).
      4. Locks `source_origin == "NL_AI"` strictly to `lifecycle_stage = "RESEARCH_DRAFT"`
         (never `FORMAL`) and `engine = "dsl_ast"`.
      5. Computes a deterministic `snapshot_hash = sha256(canonical_json)` bound to
         `quant_core.indicators` and `backtest.execution_model.EXECUTION_MODEL_VERSION`.
  - Safe causal evaluator using solely `quant_core.indicators` (zero inline math, zero `eval`).
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
from typing import Any, Dict, List, Literal, Mapping, Optional, Sequence, Set, Tuple, Union

import numpy as np
import pandas as pd
import yaml
from pydantic import AliasChoices, BaseModel, ConfigDict, Field, ValidationError, field_validator

from backtest.execution_model import EXECUTION_MODEL_VERSION
from quant_core import indicators as qind
from strategy_lab.verifier import compute_indicator_manifest_hash

IndicatorUnit = Literal[
    "PRICE",
    "RATIO_0_100",
    "PCT",
    "VOL_RATIO",
    "ZSCORE",
    "ATR",
    "BOOL",
]

StrategyDirection = Literal["LONG_ONLY", "SHORT_ONLY", "LONG_SHORT"]

SourceOrigin = Literal[
    "BUILTIN",
    "USER_DSL",
    "VISUAL_BUILDER",
    "NL_AI",
    "PYTHON_SANDBOX",
]

LifecycleStage = Literal[
    "RESEARCH_DRAFT",
    "RESEARCH_BACKTEST",
    "VALIDATED_OOS",
    "SHADOW_PROVING",
    "ACTIVE_CHAMPION",
    "WATCH_DEGRADED",
    "PAUSED_BY_GUARDIAN",
    "RETIRED_OBITUARY",
    "REVOKED_NON_REPRODUCIBLE",
    "FORMAL",
]

ChartMarkerMode = Literal[
    "DIRECT_BAR_SIGNALS",
    "PORTFOLIO_REBALANCE_MARKER",
    "PAIR_SPREAD_ONLY",
]

StrategyEngineKind = Literal["dsl_ast", "causal_primitive", "python_v2_sandbox"]

_UNIT_ALIASES: Dict[str, IndicatorUnit] = {
    "PRICE": "PRICE",
    "RATIO_0_100": "RATIO_0_100",
    "PCT_0_100": "RATIO_0_100",
    "OSC_0_100": "RATIO_0_100",
    "PCT": "PCT",
    "PERCENT": "PCT",
    "FRACTION": "PCT",
    "VOL_RATIO": "VOL_RATIO",
    "RATIO": "VOL_RATIO",
    "ZSCORE": "ZSCORE",
    "Z_SCORE": "ZSCORE",
    "ATR": "ATR",
    "BOOL": "BOOL",
    "BOOLEAN": "BOOL",
}

_DIRECTION_ALIASES: Dict[str, StrategyDirection] = {
    "LONG_ONLY": "LONG_ONLY",
    "LONG": "LONG_ONLY",
    "SHORT_ONLY": "SHORT_ONLY",
    "SHORT": "SHORT_ONLY",
    "LONG_SHORT": "LONG_SHORT",
    "BOTH": "LONG_SHORT",
}

_IDENTIFIER_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")
_SLUG_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}$")

# Hardcoded cost override keys that MUST be rejected so every strategy defers to execution_model.py.
FORBIDDEN_COST_OVERRIDE_KEYS: frozenset[str] = frozenset(
    {
        "slippage_bps",
        "slippage_pct",
        "custom_slippage_pct",
        "base_slippage_pct",
        "slippage",
        "commission",
        "commission_bps",
        "commission_rate",
        "commission_per_trade",
        "custom_commission",
        "min_commission",
        "fee_bps",
        "flat_fee",
        "taker_fee_bps",
        "stamp_duty",
    }
)

FORBIDDEN_LOOKAHEAD_FUNCTIONS: frozenset[str] = frozenset(
    {
        "lead",
        "future",
        "bfill",
        "backfill",
        "peek",
        "next_open",
        "next_close",
        "next_high",
        "next_low",
        "next_bar",
    }
)

FORBIDDEN_LOOKAHEAD_PREFIXES: Tuple[str, ...] = (
    "future_",
    "lead_",
    "next_",
    "lookahead_",
)

ALLOWED_DSL_HELPER_FUNCTIONS: frozenset[str] = frozenset(
    {
        "shift",
        "ref_high",
        "ref_low",
        "highest",
        "lowest",
        "abs",
        "min",
        "max",
        "cross_up",
        "cross_down",
        "delta",
        "pct_change",
    }
)

BUILTIN_OHLCV_UNITS: Dict[str, str] = {
    "open": "PRICE",
    "high": "PRICE",
    "low": "PRICE",
    "close": "PRICE",
    "adj_close": "PRICE",
    "vwap": "PRICE",
    "volume": "VOLUME",
}

# Registered `quant_core.indicators` single-source functions and their legal output units.
QUANT_CORE_INDICATOR_REGISTRY: Dict[str, Dict[str, Any]] = {
    "sma": {"allowed_units": frozenset({"PRICE", "VOL_RATIO", "PCT", "ZSCORE"}), "default_field": None},
    "ema": {"allowed_units": frozenset({"PRICE", "VOL_RATIO", "PCT", "ZSCORE"}), "default_field": None},
    "wma": {"allowed_units": frozenset({"PRICE"}), "default_field": None},
    "hma": {"allowed_units": frozenset({"PRICE"}), "default_field": None},
    "rsi": {"allowed_units": frozenset({"RATIO_0_100"}), "default_field": None},
    "atr": {"allowed_units": frozenset({"ATR", "PRICE"}), "default_field": None},
    "atr_pct": {"allowed_units": frozenset({"PCT"}), "default_field": None},
    "macd": {
        "allowed_units": frozenset({"PRICE", "ATR", "PCT", "ZSCORE"}),
        "default_field": "hist",
        "fields": frozenset({"macd", "signal", "hist"}),
    },
    "adx": {
        "allowed_units": frozenset({"RATIO_0_100"}),
        "default_field": "adx",
        "fields": frozenset({"adx", "plus_di", "minus_di"}),
    },
    "bollinger_bands": {
        "allowed_units": frozenset({"PRICE", "PCT", "VOL_RATIO", "ZSCORE"}),
        "default_field": "mid",
        "fields": frozenset({"mid", "upper", "lower", "width", "pct_b"}),
    },
    "keltner_channels": {
        "allowed_units": frozenset({"PRICE"}),
        "default_field": "mid",
        "fields": frozenset({"mid", "upper", "lower"}),
    },
    "ttm_squeeze": {
        "allowed_units": frozenset({"BOOL", "PRICE", "PCT", "ZSCORE"}),
        "default_field": "squeeze_on",
        "fields": frozenset({"squeeze_on", "squeeze_release", "momentum", "bb_width"}),
    },
    "supertrend": {
        "allowed_units": frozenset({"PRICE", "BOOL", "ZSCORE"}),
        "default_field": "line",
        "fields": frozenset({"line", "direction", "upper", "lower", "flip_bull", "flip_bear"}),
    },
    "donchian_channel": {
        "allowed_units": frozenset({"PRICE"}),
        "default_field": "upper",
        "fields": frozenset({"upper", "lower", "mid"}),
    },
    "kdj": {
        "allowed_units": frozenset({"RATIO_0_100"}),
        "default_field": "k",
        "fields": frozenset({"k", "d", "j"}),
    },
    "rolling_vwap": {"allowed_units": frozenset({"PRICE"}), "default_field": None},
    "volume_ratio": {"allowed_units": frozenset({"VOL_RATIO"}), "default_field": None},
    "obv": {"allowed_units": frozenset({"VOL_RATIO", "ZSCORE"}), "default_field": None},
    "cmf": {"allowed_units": frozenset({"PCT", "ZSCORE", "VOL_RATIO"}), "default_field": None},
    "rolling_zscore": {"allowed_units": frozenset({"ZSCORE"}), "default_field": None},
    "ret_pct": {"allowed_units": frozenset({"PCT"}), "default_field": None},
}

MAX_AST_DEPTH = 14
MAX_AST_NODES = 120
MAX_OPTIMIZABLE_PARAMS_WARN = 5
MAX_ENTRY_AND_CLAUSES_WARN = 8


# =============================================================================
# Pydantic v2 Models
# =============================================================================


class IdeaCard(BaseModel):
    """Falsifiable human or AI research hypothesis attached to a StrategySpec v2."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    hypothesis: str = Field(
        ...,
        min_length=1,
        validation_alias=AliasChoices("hypothesis", "hypothesis_zh"),
    )
    expected_regimes: List[str] = Field(default_factory=lambda: ["UP_LOW_VOL", "UP_NORMAL"])
    known_failure_modes: List[str] = Field(default_factory=list)
    invalidation_criteria: str = Field(
        default="",
        validation_alias=AliasChoices("invalidation_criteria", "invalidation_rule_zh"),
    )


class IndicatorBinding(BaseModel):
    """Single-source indicator binding with mandatory dimensional unit declaration."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    alias: str = Field(..., min_length=1, max_length=64)
    fn: str = Field(..., min_length=1, max_length=64)
    output_field: Optional[str] = Field(default=None, max_length=32)
    unit: IndicatorUnit
    smoothing_method: Literal["wilder", "ema", "sma", "none"] = Field(default="wilder")
    timeframe: str = Field(default="primary", validation_alias=AliasChoices("timeframe", "tf"))
    params: Dict[str, Union[int, float, bool, str]] = Field(
        default_factory=dict,
        validation_alias=AliasChoices("params", "args"),
    )

    @field_validator("alias")
    @classmethod
    def _validate_alias(cls, value: str) -> str:
        cleaned = str(value or "").strip()
        if not _IDENTIFIER_RE.match(cleaned):
            raise ValueError(f"Indicator alias {value!r} must be a valid identifier")
        return cleaned

    @field_validator("fn")
    @classmethod
    def _normalize_fn(cls, value: str) -> str:
        return str(value or "").strip().lower()

    @field_validator("unit", mode="before")
    @classmethod
    def _normalize_unit(cls, value: Any) -> str:
        raw = str(value or "").strip().upper()
        if raw in _UNIT_ALIASES:
            return _UNIT_ALIASES[raw]
        return raw


class RiskConfig(BaseModel):
    """Position & trade-level risk controls (zero hardcoded slippage/commission allowed)."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    stop_loss_atr_mult: float = Field(default=2.0, gt=0.0, le=10.0)
    take_profit_r_mult: float = Field(default=3.0, gt=0.0, le=20.0)
    max_holding_bars: int = Field(default=15, ge=1, le=252)
    risk_per_trade_pct: float = Field(default=1.0, gt=0.0, le=5.0)
    max_single_weight_pct: float = Field(default=18.0, gt=0.0, le=100.0)
    trailing_stop_atr_mult: Optional[float] = Field(default=None, gt=0.0, le=10.0)
    cooldown_bars: int = Field(default=0, ge=0, le=60)


class ConsumerCapabilities(BaseModel):
    """Declares which of the 6 unified consumers can project this compiled StrategySpec."""

    model_config = ConfigDict(extra="allow")

    backtest: bool = True
    market_scan: bool = True
    chart_marker_mode: ChartMarkerMode = "DIRECT_BAR_SIGNALS"
    alerts_a09: bool = True
    paper_shadow: bool = True
    scorecard_tracks: List[str] = Field(
        default_factory=lambda: ["direction_multi_h_v2", "plan_outcome_1_5d_v2"]
    )


class StrategySpecV2(BaseModel):
    """Unified QuantPilot AI 2.0 Strategy Specification (JSON/YAML isomorphic)."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    api_version: str = Field(default="quantpilot.strategy/v2")
    id: str = Field(..., min_length=1, max_length=128)
    version: str = Field(default="2.0.0", min_length=1, max_length=32)
    title: str = Field(
        ...,
        min_length=1,
        max_length=160,
        validation_alias=AliasChoices("title", "name_zh", "name"),
    )
    family: str = Field(..., min_length=1, max_length=64)
    market: str = Field(default="US", min_length=2, max_length=16)
    timeframe: str = Field(default="1d", min_length=2, max_length=16)
    direction: StrategyDirection = Field(
        default="LONG_ONLY",
        validation_alias=AliasChoices("direction", "direction_mode"),
    )
    source_origin: SourceOrigin = Field(default="USER_DSL")
    lifecycle_stage: LifecycleStage = Field(
        default="RESEARCH_DRAFT",
        validation_alias=AliasChoices("lifecycle_stage", "initial_lifecycle_stage"),
    )
    engine: StrategyEngineKind = Field(default="dsl_ast")
    idea_card: IdeaCard
    indicator_bindings: List[IndicatorBinding] = Field(default_factory=list)
    hard_gates: List[str] = Field(default_factory=list)
    entry_dsl: Union[str, List[str]]
    exit_dsl: Union[str, List[str]]
    risk: RiskConfig = Field(default_factory=RiskConfig)
    execution_timing: str = Field(
        default="NEXT_OPEN",
        validation_alias=AliasChoices("execution_timing", "decision_timing"),
    )
    cost_profile: str = Field(default="MARKET_REALISTIC")
    stress_multiplier: float = Field(default=1.0)
    consumer_capabilities: ConsumerCapabilities = Field(default_factory=ConsumerCapabilities)
    params: Dict[str, Any] = Field(default_factory=dict)
    universe: Optional[Dict[str, Any]] = Field(default=None)

    @field_validator("id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        cleaned = str(value or "").strip()
        if not _SLUG_RE.match(cleaned):
            raise ValueError(f"Strategy id {value!r} must match {_SLUG_RE.pattern}")
        return cleaned

    @field_validator("family", "market")
    @classmethod
    def _normalize_upper_token(cls, value: str) -> str:
        return str(value or "").strip().upper()

    @field_validator("direction", mode="before")
    @classmethod
    def _normalize_direction(cls, value: Any) -> str:
        raw = str(value or "LONG_ONLY").strip().upper()
        return _DIRECTION_ALIASES.get(raw, raw)

    @field_validator("source_origin", mode="before")
    @classmethod
    def _normalize_origin(cls, value: Any) -> str:
        return str(value or "USER_DSL").strip().upper()

    @field_validator("lifecycle_stage", mode="before")
    @classmethod
    def _normalize_lifecycle(cls, value: Any) -> str:
        return str(value or "RESEARCH_DRAFT").strip().upper()

    @field_validator("execution_timing", mode="before")
    @classmethod
    def _normalize_timing(cls, value: Any) -> str:
        return str(value or "NEXT_OPEN").strip().upper()


class AuditViolation(BaseModel):
    """Structured compiler/auditor violation or warning."""

    code: str
    severity: Literal["ERROR", "WARNING"] = "ERROR"
    field: str
    message: str
    expression: Optional[str] = None


class CompiledStrategyIR(BaseModel):
    """Deterministic compiled intermediate representation summary of a validated StrategySpecV2."""

    id: str
    version: str
    title: str
    family: str
    market: str
    timeframe: str
    direction: StrategyDirection
    engine: StrategyEngineKind
    source_origin: SourceOrigin
    effective_lifecycle_stage: LifecycleStage
    formal_eligible: bool
    execution_timing: str
    cost_profile: str
    stress_multiplier: float
    indicator_aliases: List[str]
    inferred_units: Dict[str, str]
    hard_gates: List[str]
    entry_expressions: List[str]
    exit_expressions: List[str]
    entry_ast_node_count: int
    exit_ast_node_count: int
    optimizable_param_count: int
    indicator_manifest_hash: str
    execution_model_version: str


class SpecAuditResult(BaseModel):
    """Result returned by `compile_and_audit_spec`."""

    ok: bool
    snapshot_hash: Optional[str] = None
    effective_lifecycle_stage: LifecycleStage
    formal_eligible: bool
    nl_ai_locked_to_draft: bool = False
    compiled_ir: Optional[CompiledStrategyIR] = None
    violations: List[AuditViolation] = Field(default_factory=list)
    warnings: List[AuditViolation] = Field(default_factory=list)


# =============================================================================
# Parsing & Static Compilation Helpers
# =============================================================================


def parse_strategy_spec_text(raw_text: str) -> StrategySpecV2:
    """Parse JSON or YAML text into a `StrategySpecV2` model (raising ValueError on bad syntax)."""
    text = str(raw_text or "").strip()
    if not text:
        raise ValueError("Strategy spec input text cannot be empty")
    try:
        loaded = json.loads(text)
    except json.JSONDecodeError:
        try:
            loaded = yaml.safe_load(text)
        except yaml.YAMLError as exc:
            raise ValueError(f"Malformed JSON/YAML strategy spec: {exc}") from exc
    if not isinstance(loaded, Mapping):
        raise ValueError("Strategy spec root must be a JSON/YAML mapping object")
    try:
        return StrategySpecV2.model_validate(dict(loaded))
    except ValidationError as exc:
        raise ValueError(f"StrategySpecV2 schema validation failed: {exc}") from exc


def _normalize_dsl_list(raw: Union[str, List[str]]) -> List[str]:
    if isinstance(raw, str):
        stripped = raw.strip()
        return [stripped] if stripped else []
    out: List[str] = []
    for item in raw:
        s = str(item or "").strip()
        if s:
            out.append(s)
    return out


def _scan_forbidden_cost_keys(obj: Any, path: str, violations: List[AuditViolation]) -> None:
    """Recursively reject hardcoded slippage/commission keys anywhere in the spec payload."""
    if isinstance(obj, Mapping):
        for key, val in obj.items():
            key_norm = str(key).strip().lower()
            child_path = f"{path}.{key}" if path else str(key)
            if key_norm in FORBIDDEN_COST_OVERRIDE_KEYS and val is not None:
                violations.append(
                    AuditViolation(
                        code="HARDCODED_EXECUTION_COST_FORBIDDEN",
                        severity="ERROR",
                        field=child_path,
                        message=(
                            f"Forbidden execution cost override '{key}'={val!r}. "
                            "All slippage, commission, and tax calculations must defer to "
                            "backend/backtest/execution_model.py via cost_profile & stress_multiplier."
                        ),
                    )
                )
            else:
                _scan_forbidden_cost_keys(val, child_path, violations)
    elif isinstance(obj, list):
        for idx, item in enumerate(obj):
            _scan_forbidden_cost_keys(item, f"{path}[{idx}]", violations)


def _ast_depth_and_count(node: ast.AST) -> Tuple[int, int]:
    children = list(ast.iter_child_nodes(node))
    if not children:
        return 1, 1
    max_d = 0
    total = 1
    for child in children:
        d, c = _ast_depth_and_count(child)
        if d > max_d:
            max_d = d
        total += c
    return max_d + 1, total


def _count_and_clauses(node: ast.AST) -> int:
    if isinstance(node, ast.Expression):
        return _count_and_clauses(node.body)
    if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.And):
        return sum(_count_and_clauses(v) for v in node.values)
    return 1


def _extract_numeric_constant(node: ast.AST) -> Optional[float]:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        inner = _extract_numeric_constant(node.operand)
        if inner is None:
            return None
        return -inner if isinstance(node.op, ast.USub) else inner
    return None


def _are_units_comparable(u_left: str, u_right: str) -> bool:
    if u_left == "SCALAR" or u_right == "SCALAR":
        return True
    if u_left == u_right:
        return True
    pair = {u_left, u_right}
    # Price differences (e.g. close - ema_20) share currency-delta dimension with ATR.
    if pair == {"PRICE_DELTA", "ATR"}:
        return True
    return False


def _validate_unit_vs_scalar(
    unit: str,
    scalar: float,
    *,
    field: str,
    expr_str: str,
    violations: List[AuditViolation],
) -> None:
    if unit == "RATIO_0_100":
        if 0.0 < abs(scalar) < 1.0:
            violations.append(
                AuditViolation(
                    code="DIMENSIONAL_SCALE_MISMATCH",
                    severity="ERROR",
                    field=field,
                    expression=expr_str,
                    message=(
                        f"RATIO_0_100 indicator compared against fractional decimal {scalar!r} (< 1.0). "
                        "Use 0-100 scale (e.g., 70 instead of 0.7)."
                    ),
                )
            )
        elif scalar < 0.0 or scalar > 100.0:
            violations.append(
                AuditViolation(
                    code="DIMENSIONAL_SCALE_MISMATCH",
                    severity="ERROR",
                    field=field,
                    expression=expr_str,
                    message=(
                        f"RATIO_0_100 indicator compared against out-of-range value {scalar!r}; "
                        "expected range [0, 100]."
                    ),
                )
            )
    elif unit == "PCT":
        if abs(scalar) > 5.0:
            violations.append(
                AuditViolation(
                    code="DIMENSIONAL_SCALE_MISMATCH",
                    severity="ERROR",
                    field=field,
                    expression=expr_str,
                    message=(
                        f"PCT decimal ratio compared against {scalar!r} (|x| > 5.0); "
                        "use decimal fraction (e.g., 0.05 for 5%, not 5 or 50)."
                    ),
                )
            )
    elif unit == "VOL_RATIO":
        if scalar < 0.0:
            violations.append(
                AuditViolation(
                    code="DIMENSIONAL_SCALE_MISMATCH",
                    severity="ERROR",
                    field=field,
                    expression=expr_str,
                    message=f"VOL_RATIO cannot be compared against negative constant {scalar!r}.",
                )
            )
    elif unit == "ZSCORE":
        if abs(scalar) > 10.0:
            violations.append(
                AuditViolation(
                    code="DIMENSIONAL_SCALE_MISMATCH",
                    severity="ERROR",
                    field=field,
                    expression=expr_str,
                    message=(
                        f"ZSCORE indicator compared against extreme constant {scalar!r} (|z| > 10); "
                        "verify indicator unit is not RATIO_0_100."
                    ),
                )
            )
    elif unit in ("PRICE", "ATR", "VOLUME"):
        if scalar < 0.0:
            violations.append(
                AuditViolation(
                    code="DIMENSIONAL_SCALE_MISMATCH",
                    severity="ERROR",
                    field=field,
                    expression=expr_str,
                    message=f"{unit} cannot be compared against negative constant {scalar!r}.",
                )
            )


def _infer_and_audit_ast_node(
    node: ast.AST,
    *,
    symbol_units: Mapping[str, str],
    field: str,
    expr_str: str,
    violations: List[AuditViolation],
) -> str:
    """Recursively audit AST safety, lookahead prohibition, and dimensional unit consistency."""
    if isinstance(node, ast.Expression):
        return _infer_and_audit_ast_node(
            node.body,
            symbol_units=symbol_units,
            field=field,
            expr_str=expr_str,
            violations=violations,
        )

    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            return "BOOL"
        if isinstance(node.value, (int, float)):
            return "SCALAR"
        violations.append(
            AuditViolation(
                code="AST_DISALLOWED_CONSTANT",
                severity="ERROR",
                field=field,
                expression=expr_str,
                message=f"Unsupported constant literal {node.value!r} in L1 DSL.",
            )
        )
        return "UNKNOWN"

    if isinstance(node, ast.Name):
        ident = node.id
        lower = ident.lower()
        if lower in FORBIDDEN_COST_OVERRIDE_KEYS:
            violations.append(
                AuditViolation(
                    code="HARDCODED_EXECUTION_COST_FORBIDDEN",
                    severity="ERROR",
                    field=field,
                    expression=expr_str,
                    message=(
                        f"DSL references forbidden cost override identifier '{ident}'; "
                        "execution costs must be handled exclusively by execution_model.py."
                    ),
                )
            )
            return "UNKNOWN"
        if lower.startswith(FORBIDDEN_LOOKAHEAD_PREFIXES) or lower in FORBIDDEN_LOOKAHEAD_FUNCTIONS:
            violations.append(
                AuditViolation(
                    code="LOOKAHEAD_EXPRESSION_FORBIDDEN",
                    severity="ERROR",
                    field=field,
                    expression=expr_str,
                    message=f"Lookahead identifier '{ident}' is strictly prohibited in causal strategies.",
                )
            )
            return "UNKNOWN"
        if ident in symbol_units:
            return symbol_units[ident]
        violations.append(
            AuditViolation(
                code="UNKNOWN_DSL_IDENTIFIER",
                severity="ERROR",
                field=field,
                expression=expr_str,
                message=(
                    f"Identifier '{ident}' is neither a built-in OHLCV field nor declared in indicator_bindings."
                ),
            )
        )
        return "UNKNOWN"

    if isinstance(node, ast.UnaryOp):
        operand_unit = _infer_and_audit_ast_node(
            node.operand,
            symbol_units=symbol_units,
            field=field,
            expr_str=expr_str,
            violations=violations,
        )
        if isinstance(node.op, ast.Not):
            return "BOOL"
        if isinstance(node.op, (ast.UAdd, ast.USub)):
            return operand_unit
        violations.append(
            AuditViolation(
                code="AST_DISALLOWED_OPERATOR",
                severity="ERROR",
                field=field,
                expression=expr_str,
                message=f"Unsupported unary operator {type(node.op).__name__} in L1 DSL.",
            )
        )
        return "UNKNOWN"

    if isinstance(node, ast.BoolOp):
        if not isinstance(node.op, (ast.And, ast.Or)):
            violations.append(
                AuditViolation(
                    code="AST_DISALLOWED_OPERATOR",
                    severity="ERROR",
                    field=field,
                    expression=expr_str,
                    message=f"Unsupported boolean operator {type(node.op).__name__}.",
                )
            )
        for val in node.values:
            _infer_and_audit_ast_node(
                val,
                symbol_units=symbol_units,
                field=field,
                expr_str=expr_str,
                violations=violations,
            )
        return "BOOL"

    if isinstance(node, ast.BinOp):
        if isinstance(node.op, ast.Pow):
            violations.append(
                AuditViolation(
                    code="AST_DISALLOWED_OPERATOR",
                    severity="ERROR",
                    field=field,
                    expression=expr_str,
                    message="Exponentiation ('**') is disabled in L1 DSL to prevent CPU DoS.",
                )
            )
            return "UNKNOWN"
        if not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            violations.append(
                AuditViolation(
                    code="AST_DISALLOWED_OPERATOR",
                    severity="ERROR",
                    field=field,
                    expression=expr_str,
                    message=f"Unsupported binary operator {type(node.op).__name__} in L1 DSL.",
                )
            )
            return "UNKNOWN"

        u_l = _infer_and_audit_ast_node(
            node.left,
            symbol_units=symbol_units,
            field=field,
            expr_str=expr_str,
            violations=violations,
        )
        u_r = _infer_and_audit_ast_node(
            node.right,
            symbol_units=symbol_units,
            field=field,
            expr_str=expr_str,
            violations=violations,
        )
        if "UNKNOWN" in (u_l, u_r):
            return "UNKNOWN"

        if isinstance(node.op, (ast.Add, ast.Sub)):
            if u_l == "PRICE" and u_r == "PRICE":
                return "PRICE_DELTA" if isinstance(node.op, ast.Sub) else "PRICE"
            if {u_l, u_r} == {"PRICE", "ATR"} or {u_l, u_r} == {"PRICE", "PRICE_DELTA"}:
                return "PRICE"
            if u_l == u_r:
                return u_l
            if u_l == "SCALAR":
                return u_r
            if u_r == "SCALAR":
                return u_l
            violations.append(
                AuditViolation(
                    code="DIMENSIONAL_UNIT_MISMATCH",
                    severity="ERROR",
                    field=field,
                    expression=expr_str,
                    message=f"Incompatible units in arithmetic: {u_l} {type(node.op).__name__} {u_r}.",
                )
            )
            return "UNKNOWN"

        if isinstance(node.op, ast.Mult):
            if u_l == "SCALAR":
                return u_r
            if u_r == "SCALAR":
                return u_l
            if u_l == "PRICE" and u_r == "PCT":
                return "PRICE_DELTA"
            if u_r == "PRICE" and u_l == "PCT":
                return "PRICE_DELTA"
            return "SCALAR"

        # ast.Div
        if u_r == "SCALAR":
            return u_l
        if u_l == "PRICE_DELTA" and u_r == "ATR":
            return "ZSCORE"
        if u_l == "PRICE_DELTA" and u_r == "PRICE":
            return "PCT"
        if u_l == "ATR" and u_r == "PRICE":
            return "PCT"
        if u_l == u_r:
            return "VOL_RATIO"
        return "SCALAR"

    if isinstance(node, ast.Compare):
        allowed_cmp = (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)
        left_node = node.left
        left_unit = _infer_and_audit_ast_node(
            left_node,
            symbol_units=symbol_units,
            field=field,
            expr_str=expr_str,
            violations=violations,
        )
        for op, comp in zip(node.ops, node.comparators):
            if not isinstance(op, allowed_cmp):
                violations.append(
                    AuditViolation(
                        code="AST_DISALLOWED_OPERATOR",
                        severity="ERROR",
                        field=field,
                        expression=expr_str,
                        message=f"Unsupported comparison operator {type(op).__name__}.",
                    )
                )
            right_unit = _infer_and_audit_ast_node(
                comp,
                symbol_units=symbol_units,
                field=field,
                expr_str=expr_str,
                violations=violations,
            )
            if "UNKNOWN" not in (left_unit, right_unit):
                if not _are_units_comparable(left_unit, right_unit):
                    violations.append(
                        AuditViolation(
                            code="DIMENSIONAL_UNIT_MISMATCH",
                            severity="ERROR",
                            field=field,
                            expression=expr_str,
                            message=(
                                f"Cannot compare incompatible dimensional units: "
                                f"{left_unit} vs {right_unit}."
                            ),
                        )
                    )
                else:
                    # Validate scale sanity when comparing a typed indicator against a numeric constant.
                    right_const = _extract_numeric_constant(comp)
                    left_const = _extract_numeric_constant(left_node)
                    if left_unit != "SCALAR" and right_const is not None:
                        _validate_unit_vs_scalar(
                            left_unit,
                            right_const,
                            field=field,
                            expr_str=expr_str,
                            violations=violations,
                        )
                    elif right_unit != "SCALAR" and left_const is not None:
                        _validate_unit_vs_scalar(
                            right_unit,
                            left_const,
                            field=field,
                            expr_str=expr_str,
                            violations=violations,
                        )
            left_node = comp
            left_unit = right_unit
        return "BOOL"

    if isinstance(node, ast.Call):
        # Catch method calls like `close.shift(-1)` or `df.bfill()` explicitly for lookahead before rejecting attributes.
        if isinstance(node.func, ast.Attribute):
            attr_name = node.func.attr.lower()
            if attr_name in FORBIDDEN_LOOKAHEAD_FUNCTIONS:
                violations.append(
                    AuditViolation(
                        code="LOOKAHEAD_EXPRESSION_FORBIDDEN",
                        severity="ERROR",
                        field=field,
                        expression=expr_str,
                        message=f"Lookahead method '.{node.func.attr}(...)' is strictly forbidden.",
                    )
                )
                return "UNKNOWN"
            if attr_name == "shift" and node.args:
                lag_val = _extract_numeric_constant(node.args[0])
                if lag_val is None or lag_val < 0:
                    violations.append(
                        AuditViolation(
                            code="LOOKAHEAD_EXPRESSION_FORBIDDEN",
                            severity="ERROR",
                            field=field,
                            expression=expr_str,
                            message=(
                                f"Negative or non-constant lag in '.shift({lag_val!r})' introduces lookahead bias."
                            ),
                        )
                    )
                    return "UNKNOWN"
            violations.append(
                AuditViolation(
                    code="AST_DISALLOWED_NODE",
                    severity="ERROR",
                    field=field,
                    expression=expr_str,
                    message=f"Attribute call '.{node.func.attr}(...)' is not permitted in L1 DSL.",
                )
            )
            return "UNKNOWN"

        if not isinstance(node.func, ast.Name):
            violations.append(
                AuditViolation(
                    code="AST_DISALLOWED_NODE",
                    severity="ERROR",
                    field=field,
                    expression=expr_str,
                    message="Dynamic call expressions are forbidden in L1 DSL.",
                )
            )
            return "UNKNOWN"

        fn_name = node.func.id.lower()

        # Check keyword arguments for `center=True` lookahead rolling trap.
        for kw in node.keywords:
            if kw.arg == "center":
                if isinstance(kw.value, ast.Constant) and kw.value.value is True:
                    violations.append(
                        AuditViolation(
                            code="LOOKAHEAD_EXPRESSION_FORBIDDEN",
                            severity="ERROR",
                            field=field,
                            expression=expr_str,
                            message="Centered rolling windows (`center=True`) cause future data leakage.",
                        )
                    )
                    return "UNKNOWN"

        if fn_name in FORBIDDEN_LOOKAHEAD_FUNCTIONS or fn_name.startswith(FORBIDDEN_LOOKAHEAD_PREFIXES):
            violations.append(
                AuditViolation(
                    code="LOOKAHEAD_EXPRESSION_FORBIDDEN",
                    severity="ERROR",
                    field=field,
                    expression=expr_str,
                    message=f"Lookahead function '{fn_name}(...)' is strictly forbidden.",
                )
            )
            return "UNKNOWN"

        if fn_name not in ALLOWED_DSL_HELPER_FUNCTIONS:
            violations.append(
                AuditViolation(
                    code="UNKNOWN_DSL_FUNCTION",
                    severity="ERROR",
                    field=field,
                    expression=expr_str,
                    message=(
                        f"Function '{fn_name}' is not in the L1 DSL whitelist. "
                        "Declare indicators in indicator_bindings instead of calling arbitrary functions."
                    ),
                )
            )
            return "UNKNOWN"

        arg_units = [
            _infer_and_audit_ast_node(
                arg,
                symbol_units=symbol_units,
                field=field,
                expr_str=expr_str,
                violations=violations,
            )
            for arg in node.args
        ]

        if fn_name == "shift":
            if len(node.args) != 2:
                violations.append(
                    AuditViolation(
                        code="DSL_ARITY_ERROR",
                        severity="ERROR",
                        field=field,
                        expression=expr_str,
                        message="shift(series, lag) requires exactly 2 arguments.",
                    )
                )
                return "UNKNOWN"
            lag = _extract_numeric_constant(node.args[1])
            if lag is None or lag < 0 or lag != int(lag):
                violations.append(
                    AuditViolation(
                        code="LOOKAHEAD_EXPRESSION_FORBIDDEN",
                        severity="ERROR",
                        field=field,
                        expression=expr_str,
                        message=(
                            f"shift() lag must be a non-negative integer constant; got {lag!r} "
                            "(negative shift reads future bars)."
                        ),
                    )
                )
                return "UNKNOWN"
            return arg_units[0]

        if fn_name in ("ref_high", "ref_low"):
            if len(node.args) != 1:
                violations.append(
                    AuditViolation(
                        code="DSL_ARITY_ERROR",
                        severity="ERROR",
                        field=field,
                        expression=expr_str,
                        message=f"{fn_name}(window) requires exactly 1 integer window argument.",
                    )
                )
                return "UNKNOWN"
            win = _extract_numeric_constant(node.args[0])
            if win is None or win < 1 or win != int(win):
                violations.append(
                    AuditViolation(
                        code="DSL_INVALID_ARGUMENT",
                        severity="ERROR",
                        field=field,
                        expression=expr_str,
                        message=f"{fn_name}(window) requires a positive integer window >= 1.",
                    )
                )
                return "UNKNOWN"
            return "PRICE"

        if fn_name in ("highest", "lowest"):
            if len(node.args) != 2:
                violations.append(
                    AuditViolation(
                        code="DSL_ARITY_ERROR",
                        severity="ERROR",
                        field=field,
                        expression=expr_str,
                        message=f"{fn_name}(series, window) requires 2 arguments.",
                    )
                )
                return "UNKNOWN"
            win = _extract_numeric_constant(node.args[1])
            if win is None or win < 1 or win != int(win):
                violations.append(
                    AuditViolation(
                        code="DSL_INVALID_ARGUMENT",
                        severity="ERROR",
                        field=field,
                        expression=expr_str,
                        message=f"{fn_name}(series, window) requires a positive integer window >= 1.",
                    )
                )
                return "UNKNOWN"
            return arg_units[0]

        if fn_name == "abs":
            if len(node.args) != 1:
                violations.append(
                    AuditViolation(
                        code="DSL_ARITY_ERROR",
                        severity="ERROR",
                        field=field,
                        expression=expr_str,
                        message="abs(x) requires 1 argument.",
                    )
                )
                return "UNKNOWN"
            return arg_units[0]

        if fn_name in ("min", "max"):
            if len(node.args) < 2:
                violations.append(
                    AuditViolation(
                        code="DSL_ARITY_ERROR",
                        severity="ERROR",
                        field=field,
                        expression=expr_str,
                        message=f"{fn_name}(a, b) requires at least 2 arguments.",
                    )
                )
                return "UNKNOWN"
            base = arg_units[0]
            for other in arg_units[1:]:
                if "UNKNOWN" not in (base, other) and not _are_units_comparable(base, other):
                    violations.append(
                        AuditViolation(
                            code="DIMENSIONAL_UNIT_MISMATCH",
                            severity="ERROR",
                            field=field,
                            expression=expr_str,
                            message=f"{fn_name}() arguments have incompatible units: {base} vs {other}.",
                        )
                    )
                    return "UNKNOWN"
                if base == "SCALAR" and other != "SCALAR":
                    base = other
            return base

        if fn_name in ("cross_up", "cross_down"):
            if len(node.args) != 2:
                violations.append(
                    AuditViolation(
                        code="DSL_ARITY_ERROR",
                        severity="ERROR",
                        field=field,
                        expression=expr_str,
                        message=f"{fn_name}(a, b) requires exactly 2 arguments.",
                    )
                )
                return "UNKNOWN"
            if "UNKNOWN" not in (arg_units[0], arg_units[1]):
                if not _are_units_comparable(arg_units[0], arg_units[1]):
                    violations.append(
                        AuditViolation(
                            code="DIMENSIONAL_UNIT_MISMATCH",
                            severity="ERROR",
                            field=field,
                            expression=expr_str,
                            message=(
                                f"{fn_name}() cannot cross incompatible units: "
                                f"{arg_units[0]} vs {arg_units[1]}."
                            ),
                        )
                    )
                    return "UNKNOWN"
                right_const = _extract_numeric_constant(node.args[1])
                if arg_units[0] != "SCALAR" and right_const is not None:
                    _validate_unit_vs_scalar(
                        arg_units[0],
                        right_const,
                        field=field,
                        expr_str=expr_str,
                        violations=violations,
                    )
            return "BOOL"

        if fn_name == "delta":
            if len(node.args) != 2:
                violations.append(
                    AuditViolation(
                        code="DSL_ARITY_ERROR",
                        severity="ERROR",
                        field=field,
                        expression=expr_str,
                        message="delta(series, lag) requires 2 arguments.",
                    )
                )
                return "UNKNOWN"
            lag = _extract_numeric_constant(node.args[1])
            if lag is None or lag < 1 or lag != int(lag):
                violations.append(
                    AuditViolation(
                        code="LOOKAHEAD_EXPRESSION_FORBIDDEN",
                        severity="ERROR",
                        field=field,
                        expression=expr_str,
                        message=f"delta() lag must be a positive integer >= 1; got {lag!r}.",
                    )
                )
                return "UNKNOWN"
            return "PRICE_DELTA" if arg_units[0] == "PRICE" else arg_units[0]

        if fn_name == "pct_change":
            if len(node.args) != 2:
                violations.append(
                    AuditViolation(
                        code="DSL_ARITY_ERROR",
                        severity="ERROR",
                        field=field,
                        expression=expr_str,
                        message="pct_change(series, lag) requires 2 arguments.",
                    )
                )
                return "UNKNOWN"
            lag = _extract_numeric_constant(node.args[1])
            if lag is None or lag < 1 or lag != int(lag):
                violations.append(
                    AuditViolation(
                        code="LOOKAHEAD_EXPRESSION_FORBIDDEN",
                        severity="ERROR",
                        field=field,
                        expression=expr_str,
                        message=f"pct_change() lag must be a positive integer >= 1; got {lag!r}.",
                    )
                )
                return "UNKNOWN"
            return "PCT"

        return "UNKNOWN"

    violations.append(
        AuditViolation(
            code="AST_DISALLOWED_NODE",
            severity="ERROR",
            field=field,
            expression=expr_str,
            message=f"AST node '{type(node).__name__}' is disallowed in L1 DSL.",
        )
    )
    return "UNKNOWN"


def _audit_dsl_expressions(
    expressions: Sequence[str],
    *,
    field: str,
    symbol_units: Mapping[str, str],
    violations: List[AuditViolation],
) -> Tuple[int, int]:
    """Parse and statically audit a list of DSL expressions, returning `(total_nodes, and_clauses)`."""
    total_nodes = 0
    total_clauses = 0
    for idx, expr in enumerate(expressions):
        expr_field = f"{field}[{idx}]" if len(expressions) > 1 else field
        try:
            tree = ast.parse(expr, mode="eval")
        except SyntaxError as exc:
            violations.append(
                AuditViolation(
                    code="DSL_SYNTAX_ERROR",
                    severity="ERROR",
                    field=expr_field,
                    expression=expr,
                    message=f"Invalid L1 DSL syntax: {exc.msg}",
                )
            )
            continue

        depth, nodes = _ast_depth_and_count(tree)
        total_nodes += nodes
        total_clauses += _count_and_clauses(tree)

        if depth > MAX_AST_DEPTH:
            violations.append(
                AuditViolation(
                    code="AST_DEPTH_EXCEEDED",
                    severity="ERROR",
                    field=expr_field,
                    expression=expr,
                    message=f"Expression AST depth {depth} exceeds hard limit {MAX_AST_DEPTH}.",
                )
            )
        if nodes > MAX_AST_NODES:
            violations.append(
                AuditViolation(
                    code="AST_COMPLEXITY_EXCEEDED",
                    severity="ERROR",
                    field=expr_field,
                    expression=expr,
                    message=f"Expression AST node count {nodes} exceeds hard limit {MAX_AST_NODES}.",
                )
            )

        _infer_and_audit_ast_node(
            tree,
            symbol_units=symbol_units,
            field=expr_field,
            expr_str=expr,
            violations=violations,
        )
    return total_nodes, total_clauses


def _canonical_spec_payload(
    spec: StrategySpecV2,
    *,
    entry_exprs: Sequence[str],
    exit_exprs: Sequence[str],
    hard_gates: Sequence[str],
    indicator_manifest_hash: str,
) -> Dict[str, Any]:
    """Build canonical, mutable-state-free spec dictionary for deterministic SHA-256 hashing."""
    bindings_norm = [
        {
            "alias": b.alias,
            "fn": b.fn,
            "output_field": b.output_field,
            "unit": b.unit,
            "smoothing_method": b.smoothing_method,
            "timeframe": b.timeframe,
            "params": dict(sorted(b.params.items())),
        }
        for b in spec.indicator_bindings
    ]
    return {
        "api_version": spec.api_version,
        "id": spec.id,
        "version": spec.version,
        "title": spec.title,
        "family": spec.family,
        "market": spec.market,
        "timeframe": spec.timeframe,
        "direction": spec.direction,
        "engine": spec.engine,
        "source_origin": spec.source_origin,
        "idea_card": {
            "hypothesis": spec.idea_card.hypothesis,
            "expected_regimes": list(spec.idea_card.expected_regimes),
            "known_failure_modes": list(spec.idea_card.known_failure_modes),
            "invalidation_criteria": spec.idea_card.invalidation_criteria,
        },
        "indicator_bindings": bindings_norm,
        "hard_gates": list(hard_gates),
        "entry_dsl": list(entry_exprs),
        "exit_dsl": list(exit_exprs),
        "risk": {
            "stop_loss_atr_mult": spec.risk.stop_loss_atr_mult,
            "take_profit_r_mult": spec.risk.take_profit_r_mult,
            "max_holding_bars": spec.risk.max_holding_bars,
            "risk_per_trade_pct": spec.risk.risk_per_trade_pct,
            "max_single_weight_pct": spec.risk.max_single_weight_pct,
            "trailing_stop_atr_mult": spec.risk.trailing_stop_atr_mult,
            "cooldown_bars": spec.risk.cooldown_bars,
        },
        "execution_timing": "NEXT_OPEN",
        "cost_profile": spec.cost_profile,
        "stress_multiplier": float(spec.stress_multiplier),
        "consumer_capabilities": spec.consumer_capabilities.model_dump(exclude_none=False),
        "params": dict(sorted(spec.params.items())),
        "indicator_manifest_hash": indicator_manifest_hash,
        "execution_model_version": EXECUTION_MODEL_VERSION,
    }


def compile_and_audit_spec(spec: StrategySpecV2) -> SpecAuditResult:
    """Statically compile and audit a `StrategySpecV2` under QuantPilot 2.0 hard invariants."""
    violations: List[AuditViolation] = []
    warnings: List[AuditViolation] = []

    nl_ai_locked = spec.source_origin == "NL_AI"
    effective_stage: LifecycleStage = "RESEARCH_DRAFT" if nl_ai_locked else spec.lifecycle_stage

    # 1. Execution timing lock (NEXT_OPEN only; zero SAME_CLOSE lookahead)
    if spec.execution_timing != "NEXT_OPEN":
        violations.append(
            AuditViolation(
                code="EXECUTION_TIMING_LOCKED",
                severity="ERROR",
                field="execution_timing",
                message=(
                    f"execution_timing={spec.execution_timing!r} is forbidden; "
                    "official backtests and signals are strictly locked to 'NEXT_OPEN'."
                ),
            )
        )

    if float(spec.stress_multiplier) not in (1.0, 2.0, 3.0):
        violations.append(
            AuditViolation(
                code="INVALID_STRESS_MULTIPLIER",
                severity="ERROR",
                field="stress_multiplier",
                message=(
                    f"stress_multiplier={spec.stress_multiplier!r} is unsupported; "
                    "must be one of 1.0, 2.0, or 3.0."
                ),
            )
        )

    # 2. Reject hardcoded slippage_bps / commission overrides anywhere in the spec payload
    raw_dump = spec.model_dump()
    _scan_forbidden_cost_keys(raw_dump, "", violations)

    # 3. NL_AI strict draft lock & L1 DSL-only enforcement
    if nl_ai_locked:
        effective_stage = "RESEARCH_DRAFT"
        if spec.lifecycle_stage != "RESEARCH_DRAFT":
            violations.append(
                AuditViolation(
                    code="NL_AI_LIFECYCLE_LOCKED",
                    severity="ERROR",
                    field="lifecycle_stage",
                    message=(
                        f"source_origin='NL_AI' attempted lifecycle_stage={spec.lifecycle_stage!r}; "
                        "NL_AI specifications are strictly locked to 'RESEARCH_DRAFT' and can never be FORMAL."
                    ),
                )
            )
        if spec.engine != "dsl_ast":
            violations.append(
                AuditViolation(
                    code="NL_AI_REQUIRES_DSL_AST",
                    severity="ERROR",
                    field="engine",
                    message=(
                        f"source_origin='NL_AI' cannot use engine={spec.engine!r}; "
                        "only L1 declarative 'dsl_ast' is permitted."
                    ),
                )
            )
    elif spec.lifecycle_stage == "FORMAL":
        # Clients may never self-declare FORMAL status without server-side 12-stage validation.
        effective_stage = "RESEARCH_DRAFT"
        violations.append(
            AuditViolation(
                code="CLIENT_FORMAL_CLAIM_FORBIDDEN",
                severity="ERROR",
                field="lifecycle_stage",
                message=(
                    "Client specs cannot self-declare lifecycle_stage='FORMAL'; "
                    "FORMAL admission requires passing server-side 12-stage verification."
                ),
            )
        )

    # 4. Indicator bindings single-source whitelist & dimensional sanity
    symbol_units: Dict[str, str] = dict(BUILTIN_OHLCV_UNITS)
    seen_aliases: Set[str] = set()
    for idx, binding in enumerate(spec.indicator_bindings):
        if binding.alias in seen_aliases or binding.alias in BUILTIN_OHLCV_UNITS:
            violations.append(
                AuditViolation(
                    code="DUPLICATE_INDICATOR_ALIAS",
                    severity="ERROR",
                    field=f"indicator_bindings[{idx}].alias",
                    message=f"Indicator alias '{binding.alias}' is duplicated or collides with OHLCV built-ins.",
                )
            )
            continue
        seen_aliases.add(binding.alias)

        reg = QUANT_CORE_INDICATOR_REGISTRY.get(binding.fn)
        if reg is None:
            violations.append(
                AuditViolation(
                    code="UNKNOWN_INDICATOR_FUNCTION",
                    severity="ERROR",
                    field=f"indicator_bindings[{idx}].fn",
                    message=(
                        f"Indicator function '{binding.fn}' is not registered in quant_core.indicators."
                    ),
                )
            )
            continue

        allowed_fields = reg.get("fields")
        if binding.output_field is not None and allowed_fields is not None:
            if binding.output_field not in allowed_fields:
                violations.append(
                    AuditViolation(
                        code="UNKNOWN_INDICATOR_OUTPUT_FIELD",
                        severity="ERROR",
                        field=f"indicator_bindings[{idx}].output_field",
                        message=(
                            f"Output field '{binding.output_field}' is not valid for '{binding.fn}' "
                            f"(allowed: {sorted(allowed_fields)})."
                        ),
                    )
                )

        if binding.unit not in reg["allowed_units"]:
            violations.append(
                AuditViolation(
                    code="INDICATOR_UNIT_MISMATCH",
                    severity="ERROR",
                    field=f"indicator_bindings[{idx}].unit",
                    message=(
                        f"Indicator '{binding.fn}' declared incompatible unit '{binding.unit}'; "
                        f"expected one of {sorted(reg['allowed_units'])}."
                    ),
                )
            )
            continue

        symbol_units[binding.alias] = binding.unit

    # 5. Entry / Exit / Hard-Gate L1 AST security, lookahead & dimensional unit audits
    hard_gates = _normalize_dsl_list(spec.hard_gates)
    entry_exprs = _normalize_dsl_list(spec.entry_dsl)
    exit_exprs = _normalize_dsl_list(spec.exit_dsl)

    if not entry_exprs:
        violations.append(
            AuditViolation(
                code="EMPTY_ENTRY_DSL",
                severity="ERROR",
                field="entry_dsl",
                message="entry_dsl must contain at least one non-empty causal condition.",
            )
        )
    if not exit_exprs:
        violations.append(
            AuditViolation(
                code="EMPTY_EXIT_DSL",
                severity="ERROR",
                field="exit_dsl",
                message="exit_dsl must contain at least one non-empty causal exit condition.",
            )
        )

    gate_nodes, gate_clauses = _audit_dsl_expressions(
        hard_gates, field="hard_gates", symbol_units=symbol_units, violations=violations
    )
    entry_nodes, entry_clauses = _audit_dsl_expressions(
        entry_exprs, field="entry_dsl", symbol_units=symbol_units, violations=violations
    )
    exit_nodes, _ = _audit_dsl_expressions(
        exit_exprs, field="exit_dsl", symbol_units=symbol_units, violations=violations
    )

    # 6. Overfit complexity warnings (non-blocking governance disclosures)
    opt_params = sum(
        1
        for val in spec.params.values()
        if isinstance(val, Mapping) and bool(val.get("optimizable", False))
    )
    total_entry_clauses = gate_clauses + entry_clauses
    if opt_params > MAX_OPTIMIZABLE_PARAMS_WARN or total_entry_clauses > MAX_ENTRY_AND_CLAUSES_WARN:
        warnings.append(
            AuditViolation(
                code="OVERFIT_COMPLEXITY_WARNING",
                severity="WARNING",
                field="entry_dsl",
                message=(
                    f"High strategy degrees of freedom ({opt_params} optimizable params, "
                    f"{total_entry_clauses} entry clauses) increase multiple-testing overfitting risk."
                ),
            )
        )

    if nl_ai_locked and not violations:
        warnings.append(
            AuditViolation(
                code="NL_AI_DRAFT_ONLY_NOTICE",
                severity="WARNING",
                field="lifecycle_stage",
                message=(
                    "NL_AI strategy compiled as RESEARCH_DRAFT only; must pass server-side "
                    "12-stage validation before any shadow or formal admission."
                ),
            )
        )

    if violations:
        return SpecAuditResult(
            ok=False,
            snapshot_hash=None,
            effective_lifecycle_stage=effective_stage,
            formal_eligible=False,
            nl_ai_locked_to_draft=nl_ai_locked,
            compiled_ir=None,
            violations=violations,
            warnings=warnings,
        )

    indicator_manifest_hash = compute_indicator_manifest_hash()
    canonical_obj = _canonical_spec_payload(
        spec,
        entry_exprs=entry_exprs,
        exit_exprs=exit_exprs,
        hard_gates=hard_gates,
        indicator_manifest_hash=indicator_manifest_hash,
    )
    canonical_json = json.dumps(canonical_obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    snapshot_hash = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

    compiled_ir = CompiledStrategyIR(
        id=spec.id,
        version=spec.version,
        title=spec.title,
        family=spec.family,
        market=spec.market,
        timeframe=spec.timeframe,
        direction=spec.direction,
        engine=spec.engine,
        source_origin=spec.source_origin,
        effective_lifecycle_stage=effective_stage,
        formal_eligible=False,  # Admission to FORMAL requires 12-stage DB verification, never static compile alone.
        execution_timing="NEXT_OPEN",
        cost_profile=spec.cost_profile,
        stress_multiplier=float(spec.stress_multiplier),
        indicator_aliases=[b.alias for b in spec.indicator_bindings],
        inferred_units={k: v for k, v in symbol_units.items() if k != "volume"},
        hard_gates=hard_gates,
        entry_expressions=entry_exprs,
        exit_expressions=exit_exprs,
        entry_ast_node_count=gate_nodes + entry_nodes,
        exit_ast_node_count=exit_nodes,
        optimizable_param_count=opt_params,
        indicator_manifest_hash=indicator_manifest_hash,
        execution_model_version=EXECUTION_MODEL_VERSION,
    )

    return SpecAuditResult(
        ok=True,
        snapshot_hash=snapshot_hash,
        effective_lifecycle_stage=effective_stage,
        formal_eligible=False,
        nl_ai_locked_to_draft=nl_ai_locked,
        compiled_ir=compiled_ir,
        violations=[],
        warnings=warnings,
    )


# =============================================================================
# Causal Indicator Materialization & L1 AST Runtime Evaluator
# =============================================================================


def compute_bound_indicators(df: pd.DataFrame, bindings: Sequence[IndicatorBinding]) -> Dict[str, pd.Series]:
    """Materialize all declared `IndicatorBinding`s strictly via `quant_core.indicators`."""
    closes = pd.to_numeric(df["close"], errors="coerce").astype(float)
    opens = pd.to_numeric(df["open"], errors="coerce").astype(float)
    highs = pd.to_numeric(df["high"], errors="coerce").astype(float)
    lows = pd.to_numeric(df["low"], errors="coerce").astype(float)
    volumes = (
        pd.to_numeric(df["volume"], errors="coerce").astype(float)
        if "volume" in df.columns
        else pd.Series(0.0, index=df.index, dtype=float)
    )

    context: Dict[str, pd.Series] = {
        "open": opens,
        "high": highs,
        "low": lows,
        "close": closes,
        "adj_close": closes,
        "volume": volumes,
        "vwap": qind.rolling_vwap(df, length=20),
    }

    for binding in bindings:
        fn = binding.fn
        p = binding.params
        length = int(p.get("length", p.get("period", 14)))
        if fn == "sma":
            context[binding.alias] = qind.sma(closes, length=length)
        elif fn == "ema":
            context[binding.alias] = qind.ema(closes, length=length)
        elif fn == "wma":
            context[binding.alias] = qind.wma(closes, length=length)
        elif fn == "hma":
            context[binding.alias] = qind.hma(closes, length=length)
        elif fn == "rsi":
            context[binding.alias] = qind.rsi(closes, length=length)
        elif fn == "atr":
            context[binding.alias] = qind.atr(df, length=length)
        elif fn == "atr_pct":
            context[binding.alias] = qind.atr(df, length=length) / closes.replace(0.0, np.nan)
        elif fn == "macd":
            res = qind.macd(
                closes,
                fast=int(p.get("fast", 12)),
                slow=int(p.get("slow", 26)),
                signal=int(p.get("signal", 9)),
            )
            field_key = binding.output_field or "hist"
            context[binding.alias] = res[field_key]
        elif fn == "adx":
            res = qind.adx(df, length=length)
            field_key = binding.output_field or "adx"
            context[binding.alias] = res[field_key]
        elif fn == "bollinger_bands":
            res = qind.bollinger_bands(
                closes,
                length=int(p.get("length", p.get("period", 20))),
                mult=float(p.get("mult", 2.0)),
            )
            field_key = binding.output_field or "mid"
            context[binding.alias] = res[field_key]
        elif fn == "keltner_channels":
            res = qind.keltner_channels(
                df,
                length=int(p.get("length", p.get("period", 20))),
                mult=float(p.get("mult", 1.5)),
            )
            field_key = binding.output_field or "mid"
            context[binding.alias] = res[field_key]
        elif fn == "ttm_squeeze":
            res = qind.ttm_squeeze(
                df,
                bb_len=int(p.get("bb_len", 20)),
                bb_mult=float(p.get("bb_mult", 2.0)),
                kc_len=int(p.get("kc_len", 20)),
                kc_mult=float(p.get("kc_mult", 1.5)),
            )
            field_key = binding.output_field or "squeeze_on"
            context[binding.alias] = res[field_key]
        elif fn == "supertrend":
            res = qind.supertrend(
                df,
                length=int(p.get("length", p.get("period", 10))),
                mult=float(p.get("mult", 3.0)),
            )
            field_key = binding.output_field or "line"
            context[binding.alias] = res[field_key]
        elif fn == "donchian_channel":
            res = qind.donchian_channel(df, length=int(p.get("length", p.get("period", 20))))
            field_key = binding.output_field or "upper"
            context[binding.alias] = res[field_key]
        elif fn == "kdj":
            res = qind.kdj(
                df,
                length=int(p.get("length", p.get("period", 9))),
                k_smooth=int(p.get("k_smooth", 3)),
                d_smooth=int(p.get("d_smooth", 3)),
            )
            field_key = binding.output_field or "k"
            context[binding.alias] = res[field_key]
        elif fn == "rolling_vwap":
            context[binding.alias] = qind.rolling_vwap(df, length=int(p.get("length", p.get("period", 20))))
        elif fn == "volume_ratio":
            context[binding.alias] = qind.volume_ratio(
                df,
                short_win=int(p.get("short_win", p.get("fast", 5))),
                long_win=int(p.get("long_win", p.get("slow", 20))),
            )
        elif fn == "obv":
            context[binding.alias] = qind.obv(df)
        elif fn == "cmf":
            context[binding.alias] = qind.cmf(df, length=int(p.get("length", p.get("period", 20))))
        elif fn == "rolling_zscore":
            context[binding.alias] = qind.rolling_zscore(
                closes,
                length=int(p.get("length", p.get("period", 20))),
                clip=float(p.get("clip", 4.0)),
            )
        elif fn == "ret_pct":
            context[binding.alias] = closes.pct_change(max(1, int(p.get("length", p.get("period", 1)))))
        else:
            raise ValueError(f"Unsupported indicator function: {fn!r}")

    return context


def _as_bool_series(val: Union[pd.Series, float, int, bool], index: pd.Index) -> pd.Series:
    if isinstance(val, pd.Series):
        return val.fillna(False).astype(bool)
    return pd.Series(bool(val), index=index, dtype=bool)


def _eval_ast_node(
    node: ast.AST,
    context: Mapping[str, pd.Series],
    index: pd.Index,
) -> Union[pd.Series, float, bool]:
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body, context, index)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            return bool(node.value)
        return float(node.value)
    if isinstance(node, ast.Name):
        return context[node.id]
    if isinstance(node, ast.UnaryOp):
        val = _eval_ast_node(node.operand, context, index)
        if isinstance(node.op, ast.Not):
            return ~_as_bool_series(val, index)
        if isinstance(node.op, ast.USub):
            return -val
        return val
    if isinstance(node, ast.BoolOp):
        series_vals = [_as_bool_series(_eval_ast_node(v, context, index), index) for v in node.values]
        acc = series_vals[0]
        for nxt in series_vals[1:]:
            acc = (acc & nxt) if isinstance(node.op, ast.And) else (acc | nxt)
        return acc
    if isinstance(node, ast.BinOp):
        left = _eval_ast_node(node.left, context, index)
        right = _eval_ast_node(node.right, context, index)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            if isinstance(right, pd.Series):
                return left / right.replace(0.0, np.nan)
            return np.nan if right == 0 else left / right
        raise ValueError(f"Disallowed binary operator {type(node.op).__name__}")
    if isinstance(node, ast.Compare):
        left = _eval_ast_node(node.left, context, index)
        acc = pd.Series(True, index=index, dtype=bool)
        for op, comp in zip(node.ops, node.comparators):
            right = _eval_ast_node(comp, context, index)
            if isinstance(op, ast.Eq):
                step = left == right
            elif isinstance(op, ast.NotEq):
                step = left != right
            elif isinstance(op, ast.Lt):
                step = left < right
            elif isinstance(op, ast.LtE):
                step = left <= right
            elif isinstance(op, ast.Gt):
                step = left > right
            elif isinstance(op, ast.GtE):
                step = left >= right
            else:
                raise ValueError(f"Disallowed comparison {type(op).__name__}")
            acc = acc & _as_bool_series(step, index)
            left = right
        return acc
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        fn = node.func.id.lower()
        args = [_eval_ast_node(a, context, index) for a in node.args]
        if fn == "shift":
            lag = int(args[1])
            if lag < 0:
                raise ValueError("Negative shift is prohibited")
            series = args[0] if isinstance(args[0], pd.Series) else pd.Series(args[0], index=index)
            return series.shift(lag)
        if fn == "ref_high":
            win = max(1, int(args[0]))
            return context["high"].rolling(win, min_periods=win).max().shift(1)
        if fn == "ref_low":
            win = max(1, int(args[0]))
            return context["low"].rolling(win, min_periods=win).min().shift(1)
        if fn == "highest":
            win = max(1, int(args[1]))
            series = args[0] if isinstance(args[0], pd.Series) else pd.Series(args[0], index=index)
            return series.rolling(win, min_periods=win).max()
        if fn == "lowest":
            win = max(1, int(args[1]))
            series = args[0] if isinstance(args[0], pd.Series) else pd.Series(args[0], index=index)
            return series.rolling(win, min_periods=win).min()
        if fn == "abs":
            return args[0].abs() if isinstance(args[0], pd.Series) else abs(float(args[0]))
        if fn == "min":
            cur = args[0]
            for other in args[1:]:
                cur = np.minimum(cur, other)
            return pd.Series(cur, index=index) if not isinstance(cur, pd.Series) else cur
        if fn == "max":
            cur = args[0]
            for other in args[1:]:
                cur = np.maximum(cur, other)
            return pd.Series(cur, index=index) if not isinstance(cur, pd.Series) else cur
        if fn == "cross_up":
            a = args[0] if isinstance(args[0], pd.Series) else pd.Series(float(args[0]), index=index)
            return qind.cross_up(a, args[1])
        if fn == "cross_down":
            a = args[0] if isinstance(args[0], pd.Series) else pd.Series(float(args[0]), index=index)
            return qind.cross_down(a, args[1])
        if fn == "delta":
            lag = max(1, int(args[1]))
            series = args[0] if isinstance(args[0], pd.Series) else pd.Series(args[0], index=index)
            return series.diff(lag)
        if fn == "pct_change":
            lag = max(1, int(args[1]))
            series = args[0] if isinstance(args[0], pd.Series) else pd.Series(args[0], index=index)
            return series.pct_change(lag)
    raise ValueError(f"Unsupported AST node during evaluation: {type(node).__name__}")


def evaluate_dsl_expression(expr: str, context: Mapping[str, pd.Series], index: pd.Index) -> pd.Series:
    """Safely evaluate an already-audited L1 DSL boolean expression into a causal boolean Series."""
    tree = ast.parse(expr, mode="eval")
    res = _eval_ast_node(tree, context, index)
    return _as_bool_series(res, index)
