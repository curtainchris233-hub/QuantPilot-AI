"""Core unified contracts for QuantPilot AI v5.0 Strategy & Signal Engine.

Every strategy and indicator — whether authored via zero-code template sliders,
declarative Strategy DSL, or Python Strategy/Indicator API V2 — compiles into
the same `StrategyManifest`, `ParamSpec`, `OrderIntent`, and `SignalMarker`
data structures so Screening, Backtesting, Optimization, Signal Alerting,
Virtual Accounts, and Live Execution share one single source of truth.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal, Optional, Tuple

ParamType = Literal["int", "float", "bool", "choice"]
ExecutionMode = Literal["backtest", "signal_virtual", "paper", "live"]
StrategyKind = Literal[
    "dsl_cross_section",
    "bar_timing_v2",
    "portfolio_rebalance_v2",
    "indicator_v2",
]
UniverseKind = Literal["symbols", "watchlist_group", "watchlist_all", "market_pool"]
DirectionMode = Literal["long_only", "long_short"]


@dataclass(frozen=True)
class ParamSpec:
    """Typed parameter metadata parsed from `# @param` headers or signal schemas."""

    name: str
    param_type: ParamType
    default: Any
    label_zh: str
    description_zh: str = ""
    min_val: Optional[float] = None
    max_val: Optional[float] = None
    step: Optional[float] = None
    choices: Tuple[Any, ...] = ()
    optimizable: bool = True

    def coerce(self, raw: Any) -> Any:
        """Coerce an external value safely into this parameter's typed domain."""
        if raw is None or raw == "":
            return self.default
        if self.param_type == "bool":
            if isinstance(raw, bool):
                return raw
            text = str(raw).strip().lower()
            if text in ("1", "true", "yes", "on"):
                return True
            if text in ("0", "false", "no", "off"):
                return False
            return bool(self.default)
        if self.param_type == "choice":
            val = str(raw).strip()
            if self.choices and val in [str(c) for c in self.choices]:
                for c in self.choices:
                    if str(c) == val:
                        return c
            return self.default
        try:
            num = float(raw)
        except (TypeError, ValueError):
            return self.default
        if num != num:  # NaN check
            return self.default
        if self.min_val is not None:
            num = max(float(self.min_val), num)
        if self.max_val is not None:
            num = min(float(self.max_val), num)
        if self.param_type == "int":
            return int(round(num))
        return round(float(num), 6)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "param_type": self.param_type,
            "default": self.default,
            "label_zh": self.label_zh,
            "description_zh": self.description_zh,
            "min_val": self.min_val,
            "max_val": self.max_val,
            "step": self.step,
            "choices": list(self.choices),
            "optimizable": self.optimizable,
        }


@dataclass(frozen=True)
class UniverseTarget:
    """Target symbol universe (explicit list, Longbridge Watchlist group, or market pool)."""

    kind: UniverseKind = "symbols"
    reference: str = ""
    symbols: Tuple[str, ...] = ()
    # Declared scope: `full` computes the whole reference, `limited` computes the
    # first `scope_limit` symbols. Screening, backtesting, alerting and virtual
    # paper runs must all honour the same declaration.
    scope_mode: str = "full"
    scope_limit: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "reference": self.reference,
            "symbols": list(self.symbols),
            "scope_mode": self.scope_mode,
            "scope_limit": self.scope_limit,
        }


@dataclass(frozen=True)
class StrategyManifest:
    """Normalized metadata discovered from DSL or Strategy/Indicator API V2 source."""

    code_hash: str
    kind: StrategyKind
    name_zh: str
    summary_plain_zh: str
    universe: UniverseTarget
    benchmark_symbol: str = "SPY"
    frequencies: Tuple[str, ...] = ("1d",)
    rebalance_schedule: Optional[str] = None
    warmup_bars: int = 60
    direction_mode: DirectionMode = "long_only"
    applicable_markets: Tuple[str, ...] = ("US", "HK", "CN", "CRYPTO")
    params: Tuple[ParamSpec, ...] = ()
    handlers: Tuple[str, ...] = ()
    strategy_family: str = "custom"
    tags: Tuple[str, ...] = ()

    def default_params(self) -> Dict[str, Any]:
        return {p.name: p.default for p in self.params}

    def to_dict(self) -> Dict[str, Any]:
        return {
            "code_hash": self.code_hash,
            "kind": self.kind,
            "name_zh": self.name_zh,
            "summary_plain_zh": self.summary_plain_zh,
            "universe": self.universe.to_dict(),
            "benchmark_symbol": self.benchmark_symbol,
            "frequencies": list(self.frequencies),
            "rebalance_schedule": self.rebalance_schedule,
            "warmup_bars": int(self.warmup_bars),
            "direction_mode": self.direction_mode,
            "applicable_markets": list(self.applicable_markets),
            "params": [p.to_dict() for p in self.params],
            "handlers": list(self.handlers),
            "strategy_family": self.strategy_family,
            "tags": list(self.tags),
        }


@dataclass(frozen=True)
class OrderIntent:
    """Validated order intent emitted by a strategy sandbox (never touches broker keys)."""

    symbol: str
    action: Literal["TARGET_PCT", "BUY_SHARES", "SELL_SHARES", "CLOSE"]
    value: float
    reason: str = ""
    bar_index: Optional[int] = None
    bar_label: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "symbol": self.symbol,
            "action": self.action,
            "value": float(self.value),
            "reason": self.reason,
            "bar_index": self.bar_index,
            "bar_label": self.bar_label,
        }


@dataclass(frozen=True)
class SignalMarker:
    """Standard chart / alert signal marker produced by Indicator V2 or Signal Hub."""

    bar_index: int
    bar_label: str
    signal_type: Literal["BUY", "SELL", "WATCH", "EXIT_RISK"]
    price: float
    label_zh: str
    reason_zh: str = ""
    strength: float = 1.0
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "bar_index": int(self.bar_index),
            "bar_label": self.bar_label,
            "signal_type": self.signal_type,
            "price": float(self.price),
            "label_zh": self.label_zh,
            "reason_zh": self.reason_zh,
            "strength": float(self.strength),
            "metadata": dict(self.metadata),
        }
