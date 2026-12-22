"""QuantPilot AI 2.0 — Unified Polars Vectorized Causal Factor Lab Engine.

Implements `docs/v2_architecture/07_multi_strategy_and_factor_research.md` §5:
  1. Static causal expression guard (`assert_causal_factor_expression`) rejecting
     negative shifts (`shift(-...)`), `lead(`, `future_`, `next_close`, `bfill(`,
     `center=True`, and lookahead tokens.
  2. Strictly causal factors operating on Polars `pl.DataFrame` panels (both live
     `LocalMarketStore` Parquet panels and synthetic DataFrames), delegating all
     indicator math exclusively to `quant_core.indicators` (`rsi`, `atr`,
     `volume_ratio`, `rolling_zscore`).
  3. Per-date strictly causal MAD 5σ winsorization (preserving nulls strictly).
  4. Sector + causal log-dollar-volume size proxy OLS orthogonalization fit
     strictly on the chronological In-Sample split only (zero OOS leakage).
  5. Executable `NEXT_OPEN` forward returns (`open[t+1+h] / open[t+1] - 1`) across
     1d / 3d / 5d / 10d horizons (never same-bar close lookahead).
  6. Cross-sectional Spearman Rank IC, ICIR, Newey-West HAC t-stat, Q1..Q5
     quantile returns & monotonicity, VIF collinearity gate (`vif > 5.0`),
     and Benjamini-Hochberg FDR adjusted q-values.
  7. Long-Only net-of-cost return curves (`1x` and `2x` cost stress) routed 100%
     through `backend/backtest/execution_model.py` (zero custom bps/commission constants).
  8. Explicit `survivorship_coverage_ratio` honesty gate (`< 0.95` sets
     `survivorship_warning=True` and `validity_tag="EXPLORATORY_SURVIVORSHIP_BIASED"`).
  9. Compiler helper `compile_factor_to_strategy_spec_draft(...)` emitting a
     validated `RESEARCH_DRAFT` `StrategySpecV2` YAML + dict.
"""

from __future__ import annotations

import ast
import math
import re
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd
import yaml

if TYPE_CHECKING:
    import polars as pl

from backtest.execution_model import (
    EXECUTION_MODEL_VERSION,
    compute_leg_execution,
    resolve_market_execution_spec,
    round_buy_quantity,
)
from quant_core import indicators as qind
from quant_core.markets import normalize_interval_token, to_contract_interval
from storage.local_market_store import LocalMarketStore, local_market_store
from strategy_spec.schema_v2 import (
    ConsumerCapabilities,
    IdeaCard,
    IndicatorBinding,
    RiskConfig,
    StrategySpecV2,
    compile_and_audit_spec,
)

try:
    from services.v2_workbench_service import INSTRUMENT_METADATA as _WORKBENCH_INSTRUMENT_METADATA
except Exception:
    _WORKBENCH_INSTRUMENT_METADATA = {}

SURVIVORSHIP_MIN_COVERAGE = 0.95
VIF_BLOCK_THRESHOLD = 5.0
DEFAULT_FACTOR_HORIZONS: Tuple[int, ...] = (1, 3, 5, 10)

CANONICAL_FACTOR_SPECS: Dict[str, Dict[str, Any]] = {
    "momentum_5d": {
        "description": "5-bar strictly causal price return (close[t] / close[t-5] - 1).",
        "uses_quant_core_indicators": False,
        "family": "SHORT_TERM_MOMENTUM",
    },
    "momentum_20d": {
        "description": "20-bar strictly causal price momentum (close[t] / close[t-20] - 1).",
        "uses_quant_core_indicators": False,
        "family": "TREND_FOLLOWING",
    },
    "volatility_20d": {
        "description": "20-bar strictly causal realized close-to-close return volatility.",
        "uses_quant_core_indicators": False,
        "family": "VOLATILITY_BREAKOUT",
    },
    "volume_ratio": {
        "description": "5-bar / 20-bar causal volume ratio via quant_core.indicators.volume_ratio.",
        "uses_quant_core_indicators": True,
        "family": "VOLUME_ORDERFLOW",
    },
    "mean_reversion_zscore": {
        "description": "Negated 20-bar causal rolling z-score via quant_core.indicators.rolling_zscore.",
        "uses_quant_core_indicators": True,
        "family": "MEAN_REVERSION",
    },
    "range_compression": {
        "description": "Wilder ATR(5) vs Wilder ATR(20) compression (1 - atr5/atr20) via quant_core.indicators.atr.",
        "uses_quant_core_indicators": True,
        "family": "VOLATILITY_BREAKOUT",
    },
    "wilder_rsi_14": {
        "description": "14-bar Wilder RSI via quant_core.indicators.rsi (single-source indicator).",
        "uses_quant_core_indicators": True,
        "family": "MEAN_REVERSION",
    },
}

CANONICAL_FACTOR_NAMES: Tuple[str, ...] = tuple(CANONICAL_FACTOR_SPECS.keys())

_EXTRA_SECTOR_FALLBACK: Dict[str, str] = {
    "QQQM": "Broad Market ETF",
    "VOO": "Broad Market ETF",
    "SMH": "Semiconductors",
    "IWM": "Broad Market ETF",
    "TLT": "Fixed Income ETF",
    "GLD": "Commodities ETF",
    "SGOV": "Cash Equivalent ETF",
    "LINK-USDT": "Digital Assets",
}

_FORBIDDEN_LOOKAHEAD_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("NEGATIVE_SHIFT", re.compile(r"shift\s*\([^)]*-\s*\d+", re.IGNORECASE)),
    ("NEGATIVE_SHIFT_EXPR", re.compile(r"shift\s*\(\s*\[?[^\])]*-\s*\d+", re.IGNORECASE)),
    ("LEAD_OPERATOR", re.compile(r"(?:^|[^A-Za-z0-9_])lead\s*\(", re.IGNORECASE)),
    ("LEAD_PREFIX", re.compile(r"\blead_[A-Za-z0-9_]*", re.IGNORECASE)),
    ("FUTURE_PREFIX", re.compile(r"\bfuture_[A-Za-z0-9_]*", re.IGNORECASE)),
    ("FUTURE_CALL", re.compile(r"(?:^|[^A-Za-z0-9_])future\s*\(", re.IGNORECASE)),
    ("NEXT_BAR_FIELD", re.compile(r"\bnext_(?:close|open|high|low|bar|ret|return|volume)\b", re.IGNORECASE)),
    ("BACKFILL_CALL", re.compile(r"(?:^|[^A-Za-z0-9_])(?:bfill|backfill)\s*\(", re.IGNORECASE)),
    ("CENTERED_ROLLING", re.compile(r"\bcenter\s*=\s*True\b")),
    ("LOOKAHEAD_TOKEN", re.compile(r"\blookahead_[A-Za-z0-9_]*", re.IGNORECASE)),
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _finite_round(value: Any, digits: int = 6) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        f = float(value)
        return round(f, digits) if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _resolve_symbol_sector(symbol: str) -> str:
    sym = str(symbol or "").strip().upper()
    meta = _WORKBENCH_INSTRUMENT_METADATA.get(sym)
    if isinstance(meta, Mapping) and meta.get("sector"):
        return str(meta["sector"])
    if sym in _EXTRA_SECTOR_FALLBACK:
        return _EXTRA_SECTOR_FALLBACK[sym]
    return "Unclassified"


# =============================================================================
# 1. Static Causal Factor Expression Guard
# =============================================================================


def _eval_numeric_ast(node: ast.AST) -> Optional[float]:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        inner = _eval_numeric_ast(node.operand)
        if inner is None:
            return None
        return -inner if isinstance(node.op, ast.USub) else inner
    return None


def assert_causal_factor_expression(expr_or_name: Any) -> bool:
    """Statically reject lookahead expressions (`shift(-...)`, `lead(`, `future_`, `next_close`, etc.).

    Accepts a factor name, DSL/Python expression string, or Polars `pl.Expr`.
    Raises `ValueError` on any detected future-leakage pattern; returns `True` if clean.
    """
    if expr_or_name is None:
        raise ValueError("Causal guard rejected empty/None factor expression.")

    raw_text = str(expr_or_name).strip()
    if not raw_text:
        raise ValueError("Causal guard rejected blank factor expression.")

    for code, pat in _FORBIDDEN_LOOKAHEAD_PATTERNS:
        if pat.search(raw_text):
            raise ValueError(
                f"CAUSAL_FACTOR_VIOLATION ({code}): expression {raw_text!r} contains forbidden lookahead syntax."
            )

    # Deeper AST inspection for valid Python expressions (catches `shift(close, -(1))`, `shift(n=-2)`, etc.)
    if isinstance(expr_or_name, str):
        try:
            tree = ast.parse(raw_text, mode="eval")
        except SyntaxError:
            tree = None
        if tree is not None:
            for node in ast.walk(tree):
                if isinstance(node, ast.Name):
                    low = node.id.lower()
                    if low.startswith(("future_", "lead_", "lookahead_")) or low in (
                        "next_close",
                        "next_open",
                        "next_high",
                        "next_low",
                        "next_bar",
                    ):
                        raise ValueError(
                            f"CAUSAL_FACTOR_VIOLATION (FORBIDDEN_IDENTIFIER): {node.id!r} in {raw_text!r}."
                        )
                elif isinstance(node, ast.Call):
                    fn_name = ""
                    if isinstance(node.func, ast.Name):
                        fn_name = node.func.id.lower()
                    elif isinstance(node.func, ast.Attribute):
                        fn_name = node.func.attr.lower()

                    if fn_name in ("lead", "future", "bfill", "backfill", "peek"):
                        raise ValueError(
                            f"CAUSAL_FACTOR_VIOLATION (FORBIDDEN_CALL): '{fn_name}(...)' is forbidden in {raw_text!r}."
                        )
                    if fn_name == "shift":
                        # Check positional lag arg (method `.shift(lag)` or function `shift(x, lag)`)
                        lag_nodes: List[ast.AST] = []
                        if isinstance(node.func, ast.Attribute) and node.args:
                            lag_nodes.append(node.args[0])
                        elif isinstance(node.func, ast.Name) and len(node.args) >= 2:
                            lag_nodes.append(node.args[1])
                        elif node.args:
                            lag_nodes.append(node.args[-1])
                        for kw in node.keywords:
                            if kw.arg in ("n", "periods", "lag", "offset"):
                                lag_nodes.append(kw.value)
                        for ln in lag_nodes:
                            val = _eval_numeric_ast(ln)
                            if val is not None and val < 0:
                                raise ValueError(
                                    f"CAUSAL_FACTOR_VIOLATION (NEGATIVE_SHIFT): negative shift {val!r} in {raw_text!r}."
                                )
                    for kw in node.keywords:
                        if kw.arg == "center" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                            raise ValueError(
                                f"CAUSAL_FACTOR_VIOLATION (CENTERED_ROLLING): center=True forbidden in {raw_text!r}."
                            )
    return True


# =============================================================================
# 2. Local Parquet Panel Loading (Polars Pushdown + Causal Intraday->Daily Fallback)
# =============================================================================


def _causal_resample_intraday_frame_to_daily(intraday_df: pl.DataFrame) -> pl.DataFrame:
    """Causally aggregate closed intraday Polars bars to daily OHLCV bars grouped by (symbol, session_date)."""
    import polars as pl

    if intraday_df.is_empty():
        return pl.DataFrame()

    avail = set(intraday_df.columns)
    date_expr = (
        pl.col("session_date").cast(pl.String).str.slice(0, 10)
        if "session_date" in avail
        else pl.col("date").cast(pl.String).str.slice(0, 10)
    )
    sort_col = "bar_start_utc" if "bar_start_utc" in avail else "date"

    work = intraday_df.with_columns(date_expr.alias("_day_key"))

    # Exclude any (symbol, day) that has an unclosed bar (strict closed-bars-only rule).
    if "closed" in avail:
        unclosed_days = (
            work.filter(pl.col("closed").eq(False))
            .select(["symbol", "_day_key"])
            .unique()
        )
        if unclosed_days.height > 0:
            work = work.join(unclosed_days, on=["symbol", "_day_key"], how="anti")
        work = work.filter(pl.col("closed").eq(True))

    if work.is_empty():
        return pl.DataFrame()

    daily = (
        work.sort(["symbol", "_day_key", sort_col])
        .group_by(["symbol", "_day_key"], maintain_order=True)
        .agg(
            pl.col("open").cast(pl.Float64).first().alias("open"),
            pl.col("high").cast(pl.Float64).max().alias("high"),
            pl.col("low").cast(pl.Float64).min().alias("low"),
            pl.col("close").cast(pl.Float64).last().alias("close"),
            pl.col("volume").cast(pl.Float64).sum().alias("volume"),
        )
        .rename({"_day_key": "date"})
        .with_columns(
            pl.max_horizontal(["high", "open", "close"]).alias("high"),
            pl.min_horizontal(["low", "open", "close"]).alias("low"),
        )
        .sort(["symbol", "date"])
    )
    return daily


def load_local_parquet_panel(
    symbols: Optional[Sequence[str]] = None,
    *,
    timeframe: str = "1d",
    adjustment: str = "raw",
    start: Optional[str] = None,
    end: Optional[str] = None,
    cutoff_ts: Optional[str] = None,
    include_user_imported: bool = True,
    store: Optional[LocalMarketStore] = None,
) -> Tuple[pl.DataFrame, Dict[str, Any]]:
    """Load a normalized multi-symbol OHLCV Polars panel strictly from `LocalMarketStore`."""
    import polars as pl

    mkt_store = store or local_market_store
    norm_iv = to_contract_interval(normalize_interval_token(timeframe))

    requested: List[str] = [str(s).strip().upper() for s in (symbols or []) if str(s).strip()]
    if not requested:
        inv = mkt_store.get_storage_inventory()
        groups = inv.get("groups") or []
        us_exact: List[str] = []
        us_intraday: List[str] = []
        any_symbols: List[str] = []
        for g in groups:
            g_mkt = str(g.get("market") or "").upper()
            g_tf = str(g.get("timeframe") or "")
            g_syms = [str(x).strip().upper() for x in (g.get("symbols") or []) if str(x).strip()]
            any_symbols.extend(g_syms)
            if g_mkt == "US":
                if g_tf == norm_iv:
                    us_exact.extend(g_syms)
                elif norm_iv == "1d" and g_tf in ("1h", "4h"):
                    us_intraday.extend(g_syms)
        if len(set(us_exact)) >= 5:
            requested = sorted(set(us_exact))
        elif us_exact or us_intraday:
            requested = sorted(set(us_exact) | set(us_intraday))
        else:
            requested = sorted(set(any_symbols))

    if not requested:
        return pl.DataFrame(), {
            "symbols_requested": [],
            "symbols_evaluated": [],
            "missing_symbols": [],
            "source_timeframes_used": [],
        }

    scan_cols = ["symbol", "date", "session_date", "bar_start_utc", "open", "high", "low", "close", "volume", "closed"]
    frames: List[pl.DataFrame] = []
    found_syms: set[str] = set()
    missing_primary: List[str] = []
    source_tfs: set[str] = set()

    for chunk in mkt_store.scan_symbols_chunked(
        requested,
        timeframe=norm_iv,
        chunk_size=100,
        adjustment=adjustment,
        start=start,
        end=end,
        cutoff_ts=cutoff_ts,
        columns=scan_cols,
        closed_only=True,
        include_user_imported=include_user_imported,
        as_polars=True,
    ):
        missing_primary.extend(chunk.get("missing_symbols") or [])
        df_chunk = chunk.get("frame")
        if isinstance(df_chunk, pl.DataFrame) and df_chunk.height > 0:
            date_col = (
                pl.col("session_date").cast(pl.String).str.slice(0, 10)
                if norm_iv == "1d"
                else pl.coalesce([pl.col("bar_start_utc").cast(pl.String), pl.col("date").cast(pl.String)])
            )
            norm_df = df_chunk.select(
                pl.col("symbol").cast(pl.String).str.to_uppercase().alias("symbol"),
                date_col.alias("date"),
                pl.col("open").cast(pl.Float64).alias("open"),
                pl.col("high").cast(pl.Float64).alias("high"),
                pl.col("low").cast(pl.Float64).alias("low"),
                pl.col("close").cast(pl.Float64).alias("close"),
                pl.col("volume").cast(pl.Float64).alias("volume"),
            )
            frames.append(norm_df)
            found_syms.update(norm_df["symbol"].unique().to_list())
            source_tfs.add(norm_iv)

    remaining = [s for s in requested if s not in found_syms]
    if remaining and norm_iv == "1d":
        for fallback_iv in ("1h", "4h"):
            if not remaining:
                break
            fb_frames: List[pl.DataFrame] = []
            for chunk in mkt_store.scan_symbols_chunked(
                remaining,
                timeframe=fallback_iv,
                chunk_size=100,
                adjustment=adjustment,
                start=start,
                end=end,
                cutoff_ts=cutoff_ts,
                columns=scan_cols,
                closed_only=False,
                include_user_imported=include_user_imported,
                as_polars=True,
            ):
                df_fb = chunk.get("frame")
                if isinstance(df_fb, pl.DataFrame) and df_fb.height > 0:
                    fb_frames.append(df_fb)
            if fb_frames:
                combined_fb = pl.concat(fb_frames, how="vertical_relaxed")
                daily_fb = _causal_resample_intraday_frame_to_daily(combined_fb)
                if daily_fb.height > 0:
                    daily_fb = daily_fb.with_columns(pl.col("symbol").cast(pl.String).str.to_uppercase())
                    frames.append(daily_fb.select(["symbol", "date", "open", "high", "low", "close", "volume"]))
                    fb_found = set(daily_fb["symbol"].unique().to_list())
                    found_syms.update(fb_found)
                    source_tfs.add(f"{fallback_iv}->1d")
                    remaining = [s for s in remaining if s not in found_syms]

    if not frames:
        return pl.DataFrame(), {
            "symbols_requested": requested,
            "symbols_evaluated": [],
            "missing_symbols": requested,
            "source_timeframes_used": [],
        }

    panel = (
        pl.concat(frames, how="vertical_relaxed")
        .sort(["symbol", "date"])
        .unique(subset=["symbol", "date"], keep="last", maintain_order=True)
    )
    sector_map = {sym: _resolve_symbol_sector(sym) for sym in panel["symbol"].unique().to_list()}
    panel = panel.with_columns(
        pl.col("symbol").replace_strict(sector_map, default="Unclassified").alias("sector")
    )

    evaluated_syms = sorted(panel["symbol"].unique().to_list())
    final_missing = [s for s in requested if s not in set(evaluated_syms)]
    return panel, {
        "symbols_requested": requested,
        "symbols_evaluated": evaluated_syms,
        "missing_symbols": final_missing,
        "source_timeframes_used": sorted(source_tfs),
    }


# =============================================================================
# 3. Causal Factor Computation (Polars + Single-Source quant_core.indicators)
# =============================================================================


def merge_factor_panel_conserving(
    existing: pl.DataFrame, incoming: pl.DataFrame, key_cols: Sequence[str]
) -> pl.DataFrame:
    """Replace only complete rows emitted for an exact key, never a date range or symbol universe."""
    import polars as pl

    keys = list(key_cols)
    if not keys or len(set(keys)) != len(keys):
        raise ValueError("Factor keys must be nonempty and distinct")
    for frame in (existing, incoming):
        if frame.is_empty():
            continue
        if not set(keys).issubset(frame.columns):
            raise ValueError(f"Missing factor key columns: {set(keys).difference(frame.columns)}")
        index = frame.select(keys)
        if any(index.null_count().row(0)) or any(
            col.is_nan().any() for col in index if col.dtype.is_float()
        ):
            raise ValueError("Missing factor key value")
        if index.is_duplicated().any():
            raise ValueError("Duplicate factor key")
    if incoming.is_empty():
        return existing.clone()
    if existing.is_empty():
        return incoming.clone()
    if set(existing.columns) != set(incoming.columns):
        raise ValueError("A factor backfill must supply the same columns as the existing panel")

    # Relaxed concatenation could silently coerce untouched historical values to strings.
    incoming = incoming.select(existing.columns)
    incoming_schema = incoming.schema
    for name, dtype in existing.schema.items():
        if incoming_schema[name] != dtype and pl.Null not in (dtype, incoming_schema[name]):
            raise ValueError(f"Factor column type differs: {name}")
    unchanged = existing.join(incoming.select(keys), on=keys, how="anti", maintain_order="left")
    return pl.concat([unchanged, incoming], how="vertical_relaxed")


def _normalize_panel_df(df: pl.DataFrame) -> pl.DataFrame:
    """Ensure required columns, float64 OHLCV types, sector column, and deterministic sort order."""
    import polars as pl

    required = {"date", "symbol", "open", "high", "low", "close", "volume"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Factor panel DataFrame missing required columns: {sorted(missing)}")

    out = df.with_columns(
        pl.col("date").cast(pl.String).alias("date"),
        pl.col("symbol").cast(pl.String).str.strip_chars().str.to_uppercase().alias("symbol"),
        pl.col("open").cast(pl.Float64).alias("open"),
        pl.col("high").cast(pl.Float64).alias("high"),
        pl.col("low").cast(pl.Float64).alias("low"),
        pl.col("close").cast(pl.Float64).alias("close"),
        pl.col("volume").cast(pl.Float64).alias("volume"),
    )
    if "sector" not in out.columns:
        sector_map = {sym: _resolve_symbol_sector(sym) for sym in out["symbol"].unique().to_list()}
        out = out.with_columns(
            pl.col("symbol").replace_strict(sector_map, default="Unclassified").alias("sector")
        )
    else:
        out = out.with_columns(pl.col("sector").cast(pl.String).fill_null("Unclassified").alias("sector"))
    return out.sort(["symbol", "date"])


def compute_builtin_factors(
    panel_df: pl.DataFrame,
    factor_names: Optional[Sequence[str]] = None,
) -> pl.DataFrame:
    """Compute requested strictly causal built-in factors on a Polars OHLCV panel.

    All indicator-based factors (`volume_ratio`, `mean_reversion_zscore`,
    `range_compression`, `wilder_rsi_14`) delegate exclusively to `quant_core.indicators`.
    Warmup periods remain strictly `null` (never zero-filled).
    """
    import polars as pl

    df = _normalize_panel_df(panel_df)
    requested = list(factor_names) if factor_names else list(CANONICAL_FACTOR_NAMES)
    for name in requested:
        assert_causal_factor_expression(name)

    # Pure Polars vectorized causal time-series factors.
    pl_exprs: List[pl.Expr] = []
    if "momentum_5d" in requested and "momentum_5d" not in df.columns:
        prev5 = pl.col("close").shift(5).over("symbol")
        pl_exprs.append(
            pl.when(prev5.is_not_null() & (prev5 > 0.0))
            .then((pl.col("close") / prev5) - 1.0)
            .otherwise(None)
            .alias("momentum_5d")
        )
    if "momentum_20d" in requested and "momentum_20d" not in df.columns:
        prev20 = pl.col("close").shift(20).over("symbol")
        pl_exprs.append(
            pl.when(prev20.is_not_null() & (prev20 > 0.0))
            .then((pl.col("close") / prev20) - 1.0)
            .otherwise(None)
            .alias("momentum_20d")
        )
    if "volatility_20d" in requested and "volatility_20d" not in df.columns:
        prev1 = pl.col("close").shift(1).over("symbol")
        ret1 = pl.when(prev1.is_not_null() & (prev1 > 0.0)).then((pl.col("close") / prev1) - 1.0).otherwise(None)
        pl_exprs.append(ret1.rolling_std(window_size=20, min_samples=20).over("symbol").alias("volatility_20d"))

    if pl_exprs:
        df = df.with_columns(pl_exprs)

    # Single-source `quant_core.indicators` factors computed strictly per symbol.
    need_qind = [
        f
        for f in ("volume_ratio", "mean_reversion_zscore", "range_compression", "wilder_rsi_14")
        if f in requested and f not in df.columns
    ]
    if need_qind:
        per_symbol_parts: List[pl.DataFrame] = []
        for sym_frame in df.partition_by("symbol", maintain_order=True):
            pdf = pd.DataFrame(
                {
                    "open": sym_frame["open"].to_numpy(),
                    "high": sym_frame["high"].to_numpy(),
                    "low": sym_frame["low"].to_numpy(),
                    "close": sym_frame["close"].to_numpy(),
                    "volume": sym_frame["volume"].to_numpy(),
                }
            )
            add_cols: List[pl.Series] = []
            if "volume_ratio" in need_qind:
                vr = qind.volume_ratio(pdf, short_win=5, long_win=20).to_numpy(dtype=np.float64)
                add_cols.append(pl.Series("volume_ratio", vr, dtype=pl.Float64).fill_nan(None))
            if "mean_reversion_zscore" in need_qind:
                zs = (-1.0 * qind.rolling_zscore(pdf["close"], length=20)).to_numpy(dtype=np.float64)
                add_cols.append(pl.Series("mean_reversion_zscore", zs, dtype=pl.Float64).fill_nan(None))
            if "range_compression" in need_qind:
                atr_fast = qind.atr(pdf, length=5).to_numpy(dtype=np.float64)
                atr_slow = qind.atr(pdf, length=20).to_numpy(dtype=np.float64)
                comp = np.full(len(pdf), np.nan, dtype=np.float64)
                valid = np.isfinite(atr_fast) & np.isfinite(atr_slow) & (atr_slow > 1e-12)
                comp[valid] = 1.0 - (atr_fast[valid] / atr_slow[valid])
                add_cols.append(pl.Series("range_compression", comp, dtype=pl.Float64).fill_nan(None))
            if "wilder_rsi_14" in need_qind:
                rsi_arr = qind.rsi(pdf["close"], length=14).to_numpy(dtype=np.float64)
                add_cols.append(pl.Series("wilder_rsi_14", rsi_arr, dtype=pl.Float64).fill_nan(None))
            per_symbol_parts.append(sym_frame.with_columns(add_cols))
        df = pl.concat(per_symbol_parts, how="vertical")

    # Normalize any floating NaN to Polars null across requested factor columns.
    clean_cols = [
        pl.col(f).cast(pl.Float64).fill_nan(None).alias(f)
        for f in requested
        if f in df.columns
    ]
    if clean_cols:
        df = df.with_columns(clean_cols)

    unknown = [f for f in requested if f not in df.columns]
    if unknown:
        raise ValueError(
            f"Unknown factor(s) {unknown!r}; supported built-in factors: {list(CANONICAL_FACTOR_NAMES)} "
            "(or pre-computed numeric columns on the input DataFrame)."
        )
    return df


# =============================================================================
# 4. Preprocessing: Per-Date Causal MAD 5σ & In-Sample-Only OLS Orthogonalization
# =============================================================================


def mad_winsorize_cross_section(
    panel_df: pl.DataFrame,
    factor_col: str,
    *,
    date_col: str = "date",
    n_sigma: float = 5.0,
    output_col: Optional[str] = None,
) -> pl.DataFrame:
    """Strictly causal per-date MAD winsorization (`median ± n_sigma * 1.4826 * MAD`).

    Preserves missing/null values strictly as `null` (never imputes 0 or median).
    """
    import polars as pl

    target_col = output_col or factor_col
    raw_s = pl.col(factor_col).cast(pl.Float64).fill_nan(None)
    med = raw_s.median().over(date_col)
    mad = (raw_s - med).abs().median().over(date_col)
    scale = mad * 1.4826 * float(n_sigma)
    winsor_expr = (
        pl.when(raw_s.is_null())
        .then(None)
        .when(scale.is_not_null() & (scale > 1e-12))
        .then(raw_s.clip(lower_bound=med - scale, upper_bound=med + scale))
        .otherwise(raw_s)
        .alias(target_col)
    )
    return panel_df.with_columns(winsor_expr)


def ols_orthogonalize_in_sample_only(
    panel_df: pl.DataFrame,
    factor_col: str,
    *,
    date_col: str = "date",
    sector_col: str = "sector",
    in_sample_ratio: float = 0.70,
    output_col: Optional[str] = None,
) -> Tuple[pl.DataFrame, Dict[str, Any]]:
    """Orthogonalize `factor_col` against Sector + causal log-dollar-volume size proxy.

    CRITICAL ANTI-LEAKAGE CONTRACT:
    OLS regression weights and size standardization parameters are fit **STRICTLY
    on the chronological In-Sample split only** (`date <= is_date_cutoff`), then
    frozen and applied out-of-sample. OOS rows never influence the fitted betas.
    """
    import polars as pl

    target_col = output_col or f"{factor_col}_ortho"
    work = panel_df.sort(["symbol", date_col])

    # Strictly causal trailing 20-bar average dollar volume size proxy.
    dollar_vol = (pl.col("close").cast(pl.Float64) * pl.col("volume").cast(pl.Float64)).clip(lower_bound=0.0)
    work = work.with_columns(
        dollar_vol.rolling_mean(window_size=20, min_samples=1).over("symbol").log1p().alias("_size_proxy")
    )

    unique_dates = sorted(work[date_col].unique().to_list())
    if not unique_dates:
        return work.with_columns(pl.lit(None, dtype=pl.Float64).alias(target_col)).drop("_size_proxy"), {
            "fit_split": "IN_SAMPLE_ONLY",
            "is_date_cutoff": None,
            "is_observations": 0,
            "oos_observations": 0,
            "r2_in_sample": None,
            "sectors_used": [],
            "size_proxy_beta": None,
        }

    dates_arr = work[date_col].to_numpy()
    y_arr = work[factor_col].cast(pl.Float64).fill_nan(None).to_numpy()
    size_arr = work["_size_proxy"].cast(pl.Float64).fill_nan(None).to_numpy()
    sectors_arr = work[sector_col].cast(pl.String).fill_null("Unclassified").to_numpy()
    finite_mask = np.isfinite(y_arr) & np.isfinite(size_arr)

    # Choose chronological In-Sample cutoff over dates with cross-sectional depth (>= 2 finite obs)
    # when available, so a single symbol with longer history does not push all peers into OOS.
    date_counts: Dict[str, int] = {}
    for dt_val, is_fin in zip(dates_arr, finite_mask):
        if is_fin:
            k = str(dt_val)
            date_counts[k] = date_counts.get(k, 0) + 1
    cs_dates = sorted(d for d, cnt in date_counts.items() if cnt >= 2)
    split_dates = cs_dates if len(cs_dates) >= 2 else sorted(date_counts.keys())
    if not split_dates:
        split_dates = unique_dates

    if len(split_dates) == 1:
        is_cutoff = split_dates[0]
    else:
        split_idx = max(1, min(len(split_dates) - 1, int(math.floor(len(split_dates) * float(in_sample_ratio)))))
        is_cutoff = split_dates[split_idx - 1]

    is_mask = dates_arr <= is_cutoff
    is_fit_mask = is_mask & finite_mask
    oos_obs_count = int(np.sum((~is_mask) & finite_mask))
    is_obs_count = int(np.sum(is_fit_mask))

    if is_obs_count < 5:
        out_df = work.with_columns(pl.col(factor_col).cast(pl.Float64).fill_nan(None).alias(target_col)).drop("_size_proxy")
        return out_df, {
            "fit_split": "IN_SAMPLE_ONLY",
            "is_date_cutoff": str(is_cutoff),
            "is_observations": is_obs_count,
            "oos_observations": oos_obs_count,
            "r2_in_sample": None,
            "sectors_used": [],
            "size_proxy_beta": None,
        }

    # Standardize size proxy using ONLY In-Sample mean & std.
    size_is = size_arr[is_fit_mask]
    size_mu = float(np.mean(size_is))
    size_sd = float(np.std(size_is, ddof=1)) if len(size_is) > 1 else 0.0
    size_std_all = (size_arr - size_mu) / size_sd if size_sd > 1e-12 else np.zeros_like(size_arr)

    # Sector dummies discovered strictly from In-Sample rows (drop first category to avoid rank deficiency).
    is_sectors = sorted({str(s) for s in sectors_arr[is_fit_mask]})
    dummy_sectors = is_sectors[1:] if len(is_sectors) > 1 else []

    n_rows = len(y_arr)
    cols_list = [np.ones(n_rows, dtype=np.float64)]
    has_size_var = size_sd > 1e-12
    if has_size_var:
        cols_list.append(np.where(np.isfinite(size_std_all), size_std_all, 0.0))
    for sec in dummy_sectors:
        cols_list.append((sectors_arr == sec).astype(np.float64))

    X_all = np.column_stack(cols_list)
    X_is = X_all[is_fit_mask]
    y_is = y_arr[is_fit_mask]

    beta, *_ = np.linalg.lstsq(X_is, y_is, rcond=None)
    pred_all = X_all @ beta
    resid_all = np.full(n_rows, np.nan, dtype=np.float64)
    resid_all[finite_mask] = y_arr[finite_mask] - pred_all[finite_mask]

    ss_res = float(np.sum((y_is - pred_all[is_fit_mask]) ** 2))
    ss_tot = float(np.sum((y_is - np.mean(y_is)) ** 2))
    r2_is = (1.0 - ss_res / ss_tot) if ss_tot > 1e-12 else 0.0
    size_beta = float(beta[1]) if has_size_var and len(beta) > 1 else 0.0

    out_df = (
        work.with_columns(pl.Series(target_col, resid_all, dtype=pl.Float64).fill_nan(None))
        .drop("_size_proxy")
    )
    return out_df, {
        "fit_split": "IN_SAMPLE_ONLY",
        "is_date_cutoff": str(is_cutoff),
        "is_observations": is_obs_count,
        "oos_observations": oos_obs_count,
        "r2_in_sample": _finite_round(max(0.0, min(1.0, r2_is)), 6),
        "sectors_used": is_sectors,
        "size_proxy_beta": _finite_round(size_beta, 6),
    }


# =============================================================================
# 5. Executable NEXT_OPEN Forward Returns & Statistical Evaluation Metrics
# =============================================================================


def attach_next_open_forward_returns(
    panel_df: pl.DataFrame,
    horizons: Sequence[int] = DEFAULT_FACTOR_HORIZONS,
) -> pl.DataFrame:
    """Attach strictly executable `NEXT_OPEN` forward returns (`open[t+1+h] / open[t+1] - 1`).

    Avoids same-bar close lookahead (`close[t+h] / close[t] - 1`). Used purely as
    evaluation labels, never as factor inputs.
    """
    import polars as pl

    df = panel_df.sort(["symbol", "date"])
    clean_horizons = sorted({max(1, int(h)) for h in horizons})

    entry_open = pl.col("open").shift(-1).over("symbol")
    entry_vol = pl.col("volume").shift(-1).over("symbol")
    exprs: List[pl.Expr] = [
        entry_open.alias("_entry_open"),
        entry_vol.alias("_entry_volume"),
    ]
    for h in clean_horizons:
        exit_open = pl.col("open").shift(-(1 + h)).over("symbol")
        exit_vol = pl.col("volume").shift(-(1 + h)).over("symbol")
        exprs.extend(
            [
                exit_open.alias(f"_exit_open_{h}d"),
                exit_vol.alias(f"_exit_volume_{h}d"),
                pl.when(entry_open.is_not_null() & exit_open.is_not_null() & (entry_open > 0.0) & (exit_open > 0.0))
                .then((exit_open / entry_open) - 1.0)
                .otherwise(None)
                .alias(f"fwd_ret_{h}d"),
            ]
        )
    return df.with_columns(exprs)


def _newey_west_hac_tstat(values: Sequence[float], *, lag: int = 1) -> Tuple[Optional[float], Optional[float]]:
    """Compute Newey-West HAC t-statistic and two-sided Student-t p-value."""
    arr = np.asarray(values, dtype=np.float64)
    arr = arr[np.isfinite(arr)]
    n = len(arr)
    if n < 5:
        return None, None
    mu = float(np.mean(arr))
    u = arr - mu
    gamma_0 = float(np.dot(u, u)) / float(n)
    if gamma_0 <= 1e-18:
        return None, None

    eff_lag = max(0, min(int(lag), max(0, n // 3)))
    lrv = gamma_0
    for k in range(1, eff_lag + 1):
        weight = 1.0 - (float(k) / float(eff_lag + 1))
        gamma_k = float(np.dot(u[k:], u[:-k])) / float(n)
        lrv += 2.0 * weight * gamma_k

    from scipy import stats as sp_stats

    if lrv <= 1e-18:
        t_res = sp_stats.ttest_1samp(arr, popmean=0.0)
        return _finite_round(t_res.statistic, 4), _finite_round(t_res.pvalue, 6)

    se = math.sqrt(lrv / float(n))
    t_stat = mu / se
    p_val = float(2.0 * sp_stats.t.sf(abs(t_stat), df=max(1, n - 1)))
    return _finite_round(t_stat, 4), _finite_round(min(1.0, max(0.0, p_val)), 6)


def _evaluate_ic_for_horizon(
    panel_df: pl.DataFrame,
    factor_col: str,
    horizon: int,
    *,
    date_col: str = "date",
) -> Dict[str, Any]:
    ret_col = f"fwd_ret_{horizon}d"
    if ret_col not in panel_df.columns:
        return {
            "horizon": horizon,
            "rank_ic": None,
            "icir": None,
            "hac_tstat": None,
            "p_value": None,
            "n_dates": 0,
        }

    sub = panel_df.select([date_col, factor_col, ret_col]).drop_nulls()
    if sub.is_empty():
        return {
            "horizon": horizon,
            "rank_ic": None,
            "icir": None,
            "hac_tstat": None,
            "p_value": None,
            "n_dates": 0,
        }

    from scipy import stats as sp_stats

    ic_series: List[float] = []
    for day_df in sub.partition_by(date_col, maintain_order=True):
        if day_df.height < 3:
            continue
        fx = day_df[factor_col].to_numpy()
        ry = day_df[ret_col].to_numpy()
        if np.std(fx) <= 1e-12 or np.std(ry) <= 1e-12:
            continue
        corr, _ = sp_stats.spearmanr(fx, ry)
        if corr is not None and math.isfinite(float(corr)):
            ic_series.append(float(corr))

    n_dates = len(ic_series)
    if n_dates == 0:
        return {
            "horizon": horizon,
            "rank_ic": None,
            "icir": None,
            "hac_tstat": None,
            "p_value": None,
            "n_dates": 0,
        }

    ic_arr = np.asarray(ic_series, dtype=np.float64)
    mean_ic = float(np.mean(ic_arr))
    std_ic = float(np.std(ic_arr, ddof=1)) if n_dates > 1 else 0.0
    icir = (mean_ic / std_ic) if std_ic > 1e-12 else None
    t_hac, p_val = _newey_west_hac_tstat(ic_arr, lag=max(1, horizon - 1))
    return {
        "horizon": int(horizon),
        "rank_ic": _finite_round(mean_ic, 6),
        "icir": _finite_round(icir, 4),
        "hac_tstat": t_hac,
        "p_value": p_val,
        "n_dates": n_dates,
    }


def _evaluate_quantiles(
    panel_df: pl.DataFrame,
    factor_col: str,
    horizon: int,
    *,
    date_col: str = "date",
    n_quantiles: int = 5,
) -> Tuple[List[Dict[str, Any]], Optional[float]]:
    ret_col = f"fwd_ret_{horizon}d"
    buckets: Dict[int, List[float]] = {q: [] for q in range(1, n_quantiles + 1)}

    if ret_col in panel_df.columns:
        sub = panel_df.select([date_col, "symbol", factor_col, ret_col]).drop_nulls().sort([date_col, "symbol"])
        for day_df in sub.partition_by(date_col, maintain_order=True):
            m = day_df.height
            if m < n_quantiles:
                continue
            fx = day_df[factor_col].to_numpy()
            ry = day_df[ret_col].to_numpy()
            order = np.argsort(fx, kind="mergesort")
            for rank_idx, row_idx in enumerate(order):
                q_num = min(n_quantiles, int((rank_idx * n_quantiles) // m) + 1)
                buckets[q_num].append(float(ry[row_idx]))

    out_buckets: List[Dict[str, Any]] = []
    valid_q_nums: List[int] = []
    valid_means: List[float] = []
    for q in range(1, n_quantiles + 1):
        vals = buckets[q]
        if vals:
            mean_pct = float(np.mean(vals)) * 100.0
            out_buckets.append(
                {
                    "quantile": f"Q{q}",
                    "mean_forward_return_pct": _finite_round(mean_pct, 4),
                    "observation_count": len(vals),
                }
            )
            valid_q_nums.append(q)
            valid_means.append(mean_pct)
        else:
            out_buckets.append(
                {
                    "quantile": f"Q{q}",
                    "mean_forward_return_pct": None,
                    "observation_count": 0,
                }
            )

    mono: Optional[float] = None
    if len(valid_means) == n_quantiles and float(np.std(valid_means)) > 1e-12:
        from scipy import stats as sp_stats

        rho, _ = sp_stats.spearmanr(valid_q_nums, valid_means)
        mono = _finite_round(rho, 4)
    return out_buckets, mono


def compute_factor_vif(
    panel_df: pl.DataFrame,
    factor_cols: Sequence[str],
    *,
    vif_threshold: float = VIF_BLOCK_THRESHOLD,
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Optional[float]]]]:
    """Compute Variance Inflation Factor (`VIF_j = 1 / (1 - R_j^2)`) & correlation matrix across factors."""
    import polars as pl

    cols = [c for c in factor_cols if c in panel_df.columns]
    if not cols:
        return {}, {}

    sub = panel_df.select([pl.col(c).cast(pl.Float64).fill_nan(None) for c in cols]).drop_nulls()
    n_obs = sub.height
    k = len(cols)

    corr_matrix: Dict[str, Dict[str, Optional[float]]] = {c: {} for c in cols}
    if n_obs < 5:
        vif_empty = {c: {"vif": None, "collinearity_blocked": False} for c in cols}
        for c1 in cols:
            for c2 in cols:
                corr_matrix[c1][c2] = 1.0 if c1 == c2 else None
        return vif_empty, corr_matrix

    X = np.column_stack([sub[c].to_numpy() for c in cols]).astype(np.float64)
    stds = np.std(X, axis=0, ddof=1)
    means = np.mean(X, axis=0)

    # Pairwise Pearson correlation matrix
    for i, c1 in enumerate(cols):
        for j, c2 in enumerate(cols):
            if i == j:
                corr_matrix[c1][c2] = 1.0
            elif stds[i] <= 1e-12 or stds[j] <= 1e-12:
                corr_matrix[c1][c2] = None
            else:
                r = float(np.corrcoef(X[:, i], X[:, j])[0, 1])
                corr_matrix[c1][c2] = _finite_round(r, 4)

    if k == 1:
        return {cols[0]: {"vif": 1.0, "collinearity_blocked": False}}, corr_matrix

    Z = np.zeros_like(X)
    for j in range(k):
        if stds[j] > 1e-12:
            Z[:, j] = (X[:, j] - means[j]) / stds[j]

    vif_out: Dict[str, Dict[str, Any]] = {}
    for j, col_name in enumerate(cols):
        if stds[j] <= 1e-12:
            vif_out[col_name] = {"vif": None, "collinearity_blocked": False}
            continue
        other_idx = [i for i in range(k) if i != j and stds[i] > 1e-12]
        if not other_idx:
            vif_out[col_name] = {"vif": 1.0, "collinearity_blocked": False}
            continue
        y = Z[:, j]
        X_other = np.column_stack([np.ones(n_obs, dtype=np.float64), Z[:, other_idx]])
        coef, *_ = np.linalg.lstsq(X_other, y, rcond=None)
        y_hat = X_other @ coef
        ss_res = float(np.sum((y - y_hat) ** 2))
        ss_tot = float(np.sum((y - np.mean(y)) ** 2))
        r2 = max(0.0, min(1.0, 1.0 - ss_res / ss_tot)) if ss_tot > 1e-12 else 0.0
        vif_val = min(9999.0, 1.0 / max(1e-6, 1.0 - r2))
        vif_rounded = round(float(vif_val), 4)
        vif_out[col_name] = {
            "vif": vif_rounded,
            "collinearity_blocked": bool(vif_rounded > float(vif_threshold)),
        }

    return vif_out, corr_matrix


def benjamini_hochberg_fdr(p_values: Mapping[str, Optional[float]]) -> Dict[str, Optional[float]]:
    """Compute Benjamini-Hochberg FDR adjusted q-values strictly bounded in `[0, 1]`."""
    valid_items: List[Tuple[str, float]] = []
    out: Dict[str, Optional[float]] = {}
    for name, p in p_values.items():
        if p is None or isinstance(p, bool) or not math.isfinite(float(p)):
            out[name] = None
        else:
            valid_items.append((name, min(1.0, max(0.0, float(p)))))

    m = len(valid_items)
    if m == 0:
        return out

    valid_items.sort(key=lambda item: item[1])
    raw_q = [p * float(m) / float(rank) for rank, (_, p) in enumerate(valid_items, start=1)]
    adj_q = [0.0] * m
    running_min = 1.0
    for idx in range(m - 1, -1, -1):
        running_min = min(running_min, raw_q[idx])
        adj_q[idx] = round(min(1.0, max(0.0, running_min)), 6)

    for (name, _), q_val in zip(valid_items, adj_q):
        out[name] = q_val
    return out


# =============================================================================
# 6. Long-Only Net-of-Cost Return Curve via `backend/backtest/execution_model.py`
# =============================================================================


def _leg_cost_ratio_from_execution_model(
    *,
    symbol: str,
    side: str,
    alloc_notional: float,
    exec_price: float,
    bar_volume: float,
    cost_multiplier: float,
) -> float:
    """Compute single-leg execution cost ratio strictly via `backtest/execution_model.py`."""
    if alloc_notional <= 0.0 or exec_price <= 0.0 or not math.isfinite(exec_price):
        return 0.0
    spec = resolve_market_execution_spec(symbol, cost_multiplier=cost_multiplier)
    qty = round_buy_quantity(alloc_notional / exec_price, spec)
    if qty <= 0.0:
        qty = spec.min_buy_qty
    eff_vol = float(bar_volume) if (bar_volume is not None and math.isfinite(float(bar_volume)) and float(bar_volume) > 0.0) else 0.0
    leg = compute_leg_execution(
        side=side,
        desired_qty=qty,
        raw_exec_price=exec_price,
        bar_volume=eff_vol,
        spec=spec,
        realistic_costs=True,
        enforce_volume_cap=False,
    )
    notional = float(leg.get("notional") or 0.0)
    if notional <= 0.0:
        return 0.0
    total_cost = float(leg.get("fee") or 0.0) + float(leg.get("slippage_cost") or 0.0)
    return total_cost / notional


def simulate_long_only_factor_curve(
    panel_df: pl.DataFrame,
    factor_col: str,
    *,
    rebalance_horizon: int = 5,
    date_col: str = "date",
    portfolio_notional: float = 100_000.0,
) -> Dict[str, Any]:
    """Simulate Long-Only top-quintile NEXT_OPEN net-of-cost return curve (`1x` & `2x` stress).

    Every single fee and slippage term is delegated to `backend/backtest/execution_model.py`.
    """
    h = max(1, int(rebalance_horizon))
    ret_col = f"fwd_ret_{h}d"
    exit_open_col = f"_exit_open_{h}d"
    exit_vol_col = f"_exit_volume_{h}d"
    required_cols = [date_col, "symbol", factor_col, ret_col, "_entry_open", "_entry_volume", exit_open_col, exit_vol_col]
    if any(c not in panel_df.columns for c in required_cols):
        return {
            "execution_model_version": EXECUTION_MODEL_VERSION,
            "rebalance_horizon": h,
            "gross_return_pct": None,
            "net_1x_return_pct": None,
            "net_2x_return_pct": None,
            "cost_drag_1x_pct": None,
            "cost_drag_2x_pct": None,
            "avg_turnover_pct": None,
            "passes_2x_cost_gate": False,
            "curve": [],
        }

    sub = panel_df.select(required_cols).drop_nulls(subset=[factor_col, ret_col, "_entry_open", exit_open_col])
    if sub.is_empty():
        return {
            "execution_model_version": EXECUTION_MODEL_VERSION,
            "rebalance_horizon": h,
            "gross_return_pct": None,
            "net_1x_return_pct": None,
            "net_2x_return_pct": None,
            "cost_drag_1x_pct": None,
            "cost_drag_2x_pct": None,
            "avg_turnover_pct": None,
            "passes_2x_cost_gate": False,
            "curve": [],
        }

    by_date: Dict[str, List[Dict[str, Any]]] = {}
    for rec in sub.sort([date_col, "symbol"]).to_dicts():
        by_date.setdefault(str(rec[date_col]), []).append(rec)

    sorted_dates = sorted(d for d, rows in by_date.items() if len(rows) >= 2)
    rebal_dates = sorted_dates[::h]
    if not rebal_dates:
        return {
            "execution_model_version": EXECUTION_MODEL_VERSION,
            "rebalance_horizon": h,
            "gross_return_pct": None,
            "net_1x_return_pct": None,
            "net_2x_return_pct": None,
            "cost_drag_1x_pct": None,
            "cost_drag_2x_pct": None,
            "avg_turnover_pct": None,
            "passes_2x_cost_gate": False,
            "curve": [],
        }

    nav_gross = 100.0
    nav_1x = 100.0
    nav_2x = 100.0
    curve: List[Dict[str, Any]] = [
        {
            "date": rebal_dates[0],
            "gross_nav": 100.0,
            "net_1x_nav": 100.0,
            "net_2x_nav": 100.0,
            "holdings_count": 0,
        }
    ]
    prev_holdings: set[str] = set()
    turnovers: List[float] = []

    for step_idx, dt in enumerate(rebal_dates):
        rows = by_date[dt]
        if len(rows) < 2:
            continue
        rows_sorted = sorted(rows, key=lambda r: (-float(r[factor_col]), str(r["symbol"])))
        top_k = max(1, int(math.ceil(len(rows_sorted) * 0.20)))
        selected = rows_sorted[:top_k]
        selected_syms = {str(r["symbol"]) for r in selected}

        weight = 1.0 / float(top_k)
        alloc_per_sym = float(portfolio_notional) * weight
        gross_ret = float(np.mean([float(r[ret_col]) for r in selected]))

        # Compute turnover vs prior rebalance basket; initial buy enters all, final step exits all.
        if not prev_holdings:
            turnover = 1.0
        else:
            retained = len(selected_syms & prev_holdings)
            turnover = 1.0 - (float(retained) / float(max(1, top_k)))
        turnovers.append(turnover)

        cost_1x_total = 0.0
        cost_2x_total = 0.0
        is_last = step_idx == (len(rebal_dates) - 1)

        for r in selected:
            sym = str(r["symbol"])
            entry_px = float(r["_entry_open"])
            entry_vol = float(r.get("_entry_volume") or 0.0)
            exit_px = float(r[exit_open_col])
            exit_vol = float(r.get(exit_vol_col) or 0.0)

            # Charge BUY leg when newly entering position (or initial build).
            if sym not in prev_holdings:
                cost_1x_total += weight * _leg_cost_ratio_from_execution_model(
                    symbol=sym,
                    side="BUY",
                    alloc_notional=alloc_per_sym,
                    exec_price=entry_px,
                    bar_volume=entry_vol,
                    cost_multiplier=1.0,
                )
                cost_2x_total += weight * _leg_cost_ratio_from_execution_model(
                    symbol=sym,
                    side="BUY",
                    alloc_notional=alloc_per_sym,
                    exec_price=entry_px,
                    bar_volume=entry_vol,
                    cost_multiplier=2.0,
                )

            # Charge SELL leg on exit (last step or rotated out at next rebalance).
            next_selected_syms: set[str] = set()
            if not is_last:
                nxt_rows = by_date[rebal_dates[step_idx + 1]]
                if len(nxt_rows) >= 2:
                    nxt_sorted = sorted(nxt_rows, key=lambda nr: (-float(nr[factor_col]), str(nr["symbol"])))
                    nxt_k = max(1, int(math.ceil(len(nxt_sorted) * 0.20)))
                    next_selected_syms = {str(nr["symbol"]) for nr in nxt_sorted[:nxt_k]}
            if is_last or (sym not in next_selected_syms):
                cost_1x_total += weight * _leg_cost_ratio_from_execution_model(
                    symbol=sym,
                    side="SELL",
                    alloc_notional=alloc_per_sym,
                    exec_price=exit_px,
                    bar_volume=exit_vol,
                    cost_multiplier=1.0,
                )
                cost_2x_total += weight * _leg_cost_ratio_from_execution_model(
                    symbol=sym,
                    side="SELL",
                    alloc_notional=alloc_per_sym,
                    exec_price=exit_px,
                    bar_volume=exit_vol,
                    cost_multiplier=2.0,
                )

        nav_gross *= max(0.01, 1.0 + gross_ret)
        nav_1x *= max(0.01, 1.0 + gross_ret - cost_1x_total)
        nav_2x *= max(0.01, 1.0 + gross_ret - cost_2x_total)
        prev_holdings = selected_syms

        curve.append(
            {
                "date": dt,
                "gross_nav": round(nav_gross, 4),
                "net_1x_nav": round(nav_1x, 4),
                "net_2x_nav": round(nav_2x, 4),
                "holdings_count": top_k,
            }
        )

    if len(curve) <= 1:
        return {
            "execution_model_version": EXECUTION_MODEL_VERSION,
            "rebalance_horizon": h,
            "gross_return_pct": None,
            "net_1x_return_pct": None,
            "net_2x_return_pct": None,
            "cost_drag_1x_pct": None,
            "cost_drag_2x_pct": None,
            "avg_turnover_pct": None,
            "passes_2x_cost_gate": False,
            "curve": curve,
        }

    gross_pct = round(nav_gross - 100.0, 4)
    net_1x_pct = round(nav_1x - 100.0, 4)
    net_2x_pct = round(nav_2x - 100.0, 4)
    return {
        "execution_model_version": EXECUTION_MODEL_VERSION,
        "rebalance_horizon": h,
        "gross_return_pct": gross_pct,
        "net_1x_return_pct": net_1x_pct,
        "net_2x_return_pct": net_2x_pct,
        "cost_drag_1x_pct": round(gross_pct - net_1x_pct, 4),
        "cost_drag_2x_pct": round(gross_pct - net_2x_pct, 4),
        "avg_turnover_pct": round(float(np.mean(turnovers)) * 100.0, 2) if turnovers else None,
        "passes_2x_cost_gate": bool(net_2x_pct > 0.0),
        "curve": curve,
    }


# =============================================================================
# 7. Prefix-Truncation Causality Invariance Audit
# =============================================================================


def verify_prefix_invariance(
    panel_df: pl.DataFrame,
    factor_names: Optional[Sequence[str]] = None,
    *,
    mad_sigma: float = 5.0,
    sample_points: int = 4,
    tol: float = 1e-9,
) -> Dict[str, Any]:
    """Verify prefix-truncation invariance (`lookahead_flips == 0`) on causal factor + MAD pipeline."""
    import polars as pl

    df = _normalize_panel_df(panel_df)
    target_factors = [
        f for f in (factor_names or CANONICAL_FACTOR_NAMES) if f in CANONICAL_FACTOR_SPECS
    ]
    if not target_factors or df.is_empty():
        return {"passed": True, "lookahead_flips": 0, "checked_cutoffs": 0, "checked_factors": target_factors}

    unique_dates = sorted(df["date"].unique().to_list())
    if len(unique_dates) < 25:
        return {"passed": True, "lookahead_flips": 0, "checked_cutoffs": 0, "checked_factors": target_factors}

    # Compute full panel once (factors + per-date causal MAD 5σ).
    full_df = compute_builtin_factors(df, target_factors)
    for f in target_factors:
        full_df = mad_winsorize_cross_section(full_df, f, n_sigma=mad_sigma)

    # Pick historical cutoffs well past 20-bar warmup (preferring multi-symbol cross-sectional dates).
    cs_counts = df.group_by("date").agg(pl.len().alias("_n")).sort("date")
    cs_dates = cs_counts.filter(pl.col("_n") >= 2)["date"].to_list()
    candidate_dates = cs_dates if len(cs_dates) >= 25 else unique_dates
    start_idx = max(21, int(len(candidate_dates) * 0.50))
    end_idx = len(candidate_dates) - 2
    if start_idx > end_idx:
        cutoffs = [candidate_dates[-2]]
    else:
        idxs = sorted({int(round(x)) for x in np.linspace(start_idx, end_idx, num=max(1, int(sample_points)))})
        cutoffs = [candidate_dates[i] for i in idxs]

    flips = 0
    for cutoff in cutoffs:
        trunc_raw = df.filter(pl.col("date") <= cutoff)
        trunc_df = compute_builtin_factors(trunc_raw, target_factors)
        for f in target_factors:
            trunc_df = mad_winsorize_cross_section(trunc_df, f, n_sigma=mad_sigma)

        full_slice = full_df.filter(pl.col("date") == cutoff).sort("symbol")
        trunc_slice = trunc_df.filter(pl.col("date") == cutoff).sort("symbol")
        if full_slice.height != trunc_slice.height:
            flips += 1
            continue
        for f in target_factors:
            a = full_slice[f].to_numpy()
            b = trunc_slice[f].to_numpy()
            for va, vb in zip(a, b):
                a_fin = va is not None and math.isfinite(float(va))
                b_fin = vb is not None and math.isfinite(float(vb))
                if a_fin != b_fin:
                    flips += 1
                elif a_fin and abs(float(va) - float(vb)) > tol:
                    flips += 1

    return {
        "passed": flips == 0,
        "lookahead_flips": flips,
        "checked_cutoffs": len(cutoffs),
        "checked_factors": target_factors,
    }


# =============================================================================
# 8. Factor-to-StrategySpecV2 Compiler (`RESEARCH_DRAFT` locked)
# =============================================================================


def compile_factor_to_strategy_spec_draft(
    factor_name: str,
    *,
    market: str = "US",
    timeframe: str = "1d",
    evaluation_summary: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Compile a causal factor into a valid `RESEARCH_DRAFT` `StrategySpecV2` YAML + dict."""
    assert_causal_factor_expression(factor_name)
    fname = str(factor_name).strip()
    safe_slug = re.sub(r"[^a-zA-Z0-9_]+", "_", fname.lower()).strip("_") or "custom_factor"
    spec_id = f"factor_draft_{safe_slug}_v2"

    # Build dimensional-unit-safe IndicatorBindings & L1 DSL per factor archetype.
    if fname == "momentum_5d":
        family = "SHORT_TERM_MOMENTUM"
        bindings = [
            IndicatorBinding(alias="ret_5", fn="ret_pct", unit="PCT", smoothing_method="none", params={"length": 5}),
            IndicatorBinding(alias="ema_50", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 50}),
            IndicatorBinding(alias="atr_14", fn="atr", unit="ATR", smoothing_method="wilder", params={"length": 14}),
        ]
        hard_gates = ["close > ema_50"]
        entry_dsl = "ret_5 >= 0.02"
        exit_dsl = "ret_5 <= 0.0 or close < ema_50"
        hypothesis = "5-day causal momentum persistence above EMA50 yields positive NEXT_OPEN swing drift."
    elif fname == "momentum_20d":
        family = "TREND_FOLLOWING"
        bindings = [
            IndicatorBinding(alias="ret_20", fn="ret_pct", unit="PCT", smoothing_method="none", params={"length": 20}),
            IndicatorBinding(alias="ema_50", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 50}),
            IndicatorBinding(alias="atr_14", fn="atr", unit="ATR", smoothing_method="wilder", params={"length": 14}),
        ]
        hard_gates = ["close > ema_50"]
        entry_dsl = "ret_20 >= 0.04"
        exit_dsl = "ret_20 <= 0.0 or close < ema_50"
        hypothesis = "20-day causal momentum persistence above EMA50 captures multi-week trend continuation."
    elif fname == "volatility_20d":
        family = "VOLATILITY_BREAKOUT"
        bindings = [
            IndicatorBinding(alias="atr_pct_14", fn="atr_pct", unit="PCT", smoothing_method="wilder", params={"length": 14}),
            IndicatorBinding(alias="ema_20", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 20}),
            IndicatorBinding(alias="ema_50", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 50}),
        ]
        hard_gates = ["close > ema_50"]
        entry_dsl = "atr_pct_14 <= 0.04 and close > ema_20"
        exit_dsl = "close < ema_20 or atr_pct_14 >= 0.08"
        hypothesis = "Low-volatility regime trend entries avoid whipsaw drawdown and improve risk-adjusted drift."
    elif fname == "volume_ratio":
        family = "VOLUME_ORDERFLOW"
        bindings = [
            IndicatorBinding(
                alias="vr_5_20",
                fn="volume_ratio",
                unit="VOL_RATIO",
                smoothing_method="sma",
                params={"short_win": 5, "long_win": 20},
            ),
            IndicatorBinding(alias="ema_20", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 20}),
            IndicatorBinding(alias="atr_14", fn="atr", unit="ATR", smoothing_method="wilder", params={"length": 14}),
        ]
        hard_gates = ["close > ema_20"]
        entry_dsl = "vr_5_20 >= 1.25"
        exit_dsl = "close < ema_20 or vr_5_20 <= 0.85"
        hypothesis = "Sustained 5d/20d volume expansion above EMA20 signals institutional accumulation."
    elif fname == "mean_reversion_zscore":
        family = "MEAN_REVERSION"
        bindings = [
            IndicatorBinding(alias="z_20", fn="rolling_zscore", unit="ZSCORE", smoothing_method="none", params={"length": 20}),
            IndicatorBinding(alias="sma_200", fn="sma", unit="PRICE", smoothing_method="sma", params={"length": 200}),
            IndicatorBinding(alias="ema_10", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 10}),
        ]
        hard_gates = ["close > sma_200"]
        entry_dsl = "z_20 <= -1.5"
        exit_dsl = "z_20 >= 0.25 or close > ema_10"
        hypothesis = "Oversold 20-bar z-score pullbacks inside a primary uptrend revert toward the short-term mean."
    elif fname == "range_compression":
        family = "VOLATILITY_BREAKOUT"
        bindings = [
            IndicatorBinding(alias="atr_5", fn="atr", unit="ATR", smoothing_method="wilder", params={"length": 5}),
            IndicatorBinding(alias="atr_20", fn="atr", unit="ATR", smoothing_method="wilder", params={"length": 20}),
            IndicatorBinding(alias="ema_50", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 50}),
        ]
        hard_gates = ["close > ema_50"]
        entry_dsl = "atr_5 <= 0.85 * atr_20 and close > ref_high(10)"
        exit_dsl = "close < ema_50"
        hypothesis = "Wilder ATR(5)/ATR(20) compression followed by a 10-bar breakout yields asymmetric expansion."
    elif fname == "wilder_rsi_14":
        family = "MEAN_REVERSION"
        bindings = [
            IndicatorBinding(alias="rsi_14", fn="rsi", unit="RATIO_0_100", smoothing_method="wilder", params={"length": 14}),
            IndicatorBinding(alias="sma_200", fn="sma", unit="PRICE", smoothing_method="sma", params={"length": 200}),
            IndicatorBinding(alias="ema_10", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 10}),
        ]
        hard_gates = ["close > sma_200"]
        entry_dsl = "rsi_14 <= 35"
        exit_dsl = "rsi_14 >= 60 or close > ema_10"
        hypothesis = "Wilder RSI(14) oversold pullbacks above SMA200 revert within 1-5 trading sessions."
    else:
        family = "SHORT_TERM_MOMENTUM"
        bindings = [
            IndicatorBinding(alias="ret_5", fn="ret_pct", unit="PCT", smoothing_method="none", params={"length": 5}),
            IndicatorBinding(alias="ema_20", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": 20}),
            IndicatorBinding(alias="atr_14", fn="atr", unit="ATR", smoothing_method="wilder", params={"length": 14}),
        ]
        hard_gates = ["close > ema_20"]
        entry_dsl = "ret_5 >= 0.01"
        exit_dsl = "close < ema_20"
        hypothesis = f"Factor Lab candidate '{fname}' compiled into a causal RESEARCH_DRAFT swing rule."

    rank_ic_note = ""
    if isinstance(evaluation_summary, Mapping) and evaluation_summary.get("rank_ic") is not None:
        rank_ic_note = f" (Factor Lab Rank IC={evaluation_summary['rank_ic']})"

    spec = StrategySpecV2(
        api_version="quantpilot.strategy/v2",
        id=spec_id,
        version="2.0.0",
        title=f"Factor Lab Draft · {fname}",
        family=family,
        market=str(market or "US").strip().upper(),
        timeframe=str(timeframe or "1d").strip(),
        direction="LONG_ONLY",
        source_origin="USER_DSL",
        lifecycle_stage="RESEARCH_DRAFT",
        engine="dsl_ast",
        idea_card=IdeaCard(
            hypothesis=f"{hypothesis}{rank_ic_note}",
            expected_regimes=["UP_LOW_VOL", "UP_NORMAL"],
            known_failure_modes=["RANGE_HIGH_VOL", "DOWN_TREND"],
            invalidation_criteria="2x execution_model cost stress turns net expectancy negative or BH-FDR q > 0.05.",
        ),
        indicator_bindings=bindings,
        hard_gates=hard_gates,
        entry_dsl=entry_dsl,
        exit_dsl=exit_dsl,
        risk=RiskConfig(stop_loss_atr_mult=2.0, take_profit_r_mult=3.0, max_holding_bars=10),
        execution_timing="NEXT_OPEN",
        cost_profile="MARKET_REALISTIC",
        stress_multiplier=1.0,
        consumer_capabilities=ConsumerCapabilities(),
        params={"source_factor": fname},
    )

    audit = compile_and_audit_spec(spec)
    spec_dict = spec.model_dump(mode="json")
    spec_yaml = yaml.safe_dump(spec_dict, sort_keys=False, allow_unicode=True)

    return {
        "factor_name": fname,
        "lifecycle_stage": audit.effective_lifecycle_stage,
        "formal_eligible": bool(audit.formal_eligible),
        "snapshot_hash": audit.snapshot_hash,
        "audit_ok": bool(audit.ok),
        "violations": [v.model_dump() for v in audit.violations],
        "spec_dict": spec_dict,
        "spec_yaml": spec_yaml,
    }


# =============================================================================
# 9. End-to-End Polars Factor Lab Orchestrator
# =============================================================================


def evaluate_factor_panel(
    panel_df: pl.DataFrame,
    *,
    factors: Optional[Sequence[str]] = None,
    timeframe: str = "1d",
    primary_horizon: int = 5,
    horizons: Sequence[int] = DEFAULT_FACTOR_HORIZONS,
    in_sample_ratio: float = 0.70,
    mad_sigma: float = 5.0,
    survivorship_coverage_ratio: Optional[float] = None,
    compile_top_draft: bool = True,
    symbols_requested: Optional[Sequence[str]] = None,
    missing_symbols: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Run the complete causal Polars Factor Lab evaluation pipeline on an OHLCV panel."""
    factor_list = list(factors) if factors else list(CANONICAL_FACTOR_NAMES)
    if not factor_list:
        raise ValueError("At least one factor must be specified for evaluation.")
    for f_name in factor_list:
        assert_causal_factor_expression(f_name)

    all_horizons = sorted({max(1, int(h)) for h in list(horizons) + [int(primary_horizon)]})
    prim_h = max(1, int(primary_horizon))

    # 1. Compute causal factors (preserving any pre-computed columns already in panel_df).
    computed_df = compute_builtin_factors(panel_df, factor_list)

    # 2. Prefix-truncation invariance audit on built-in factors (lookahead_flips must be 0).
    prefix_audit = verify_prefix_invariance(
        panel_df,
        factor_names=[f for f in factor_list if f in CANONICAL_FACTOR_SPECS],
        mad_sigma=mad_sigma,
    )

    # 3. Per-date causal MAD 5σ winsorization + In-Sample-only Sector/Size OLS orthogonalization.
    work_df = computed_df
    ortho_cols: Dict[str, str] = {}
    ols_summaries: Dict[str, Dict[str, Any]] = {}
    for f_name in factor_list:
        win_col = f"__win_{f_name}"
        orth_col = f"__orth_{f_name}"
        work_df = mad_winsorize_cross_section(work_df, f_name, n_sigma=mad_sigma, output_col=win_col)
        work_df, ols_meta = ols_orthogonalize_in_sample_only(
            work_df,
            win_col,
            in_sample_ratio=in_sample_ratio,
            output_col=orth_col,
        )
        ortho_cols[f_name] = orth_col
        ols_summaries[f_name] = ols_meta

    # 4. Attach strictly executable NEXT_OPEN forward returns (1d, 3d, 5d, 10d).
    work_df = attach_next_open_forward_returns(work_df, horizons=all_horizons)

    # 5. VIF collinearity & correlation across orthogonalized factors.
    vif_by_orth, raw_corr = compute_factor_vif(work_df, [ortho_cols[f] for f in factor_list])
    vif_by_factor = {f: vif_by_orth.get(ortho_cols[f], {"vif": None, "collinearity_blocked": False}) for f in factor_list}
    corr_by_factor: Dict[str, Dict[str, Optional[float]]] = {
        f1: {f2: raw_corr.get(ortho_cols[f1], {}).get(ortho_cols[f2]) for f2 in factor_list}
        for f1 in factor_list
    }

    # 6. Per-factor IC, ICIR, Newey-West HAC, decay curve, quantiles & Long-Only 1x/2x cost curve.
    raw_items: Dict[str, Dict[str, Any]] = {}
    primary_pvals: Dict[str, Optional[float]] = {}

    for f_name in factor_list:
        orth_col = ortho_cols[f_name]
        decay_curve = [_evaluate_ic_for_horizon(work_df, orth_col, h) for h in all_horizons]
        primary_stats = next((pt for pt in decay_curve if pt["horizon"] == prim_h), decay_curve[0])
        quantiles, monotonicity = _evaluate_quantiles(work_df, orth_col, prim_h)
        long_only_cost = simulate_long_only_factor_curve(work_df, orth_col, rebalance_horizon=prim_h)

        primary_pvals[f_name] = primary_stats.get("p_value")
        spec_meta = CANONICAL_FACTOR_SPECS.get(f_name, {})
        vif_info = vif_by_factor[f_name]

        raw_items[f_name] = {
            "factor_name": f_name,
            "description": str(spec_meta.get("description") or f"Custom causal factor column '{f_name}'."),
            "uses_quant_core_indicators": bool(spec_meta.get("uses_quant_core_indicators", False)),
            "primary_horizon": prim_h,
            "rank_ic": primary_stats.get("rank_ic"),
            "icir": primary_stats.get("icir"),
            "hac_tstat": primary_stats.get("hac_tstat"),
            "p_value": primary_stats.get("p_value"),
            "fdr_q_value": None,
            "fdr_significant": False,
            "n_dates": int(primary_stats.get("n_dates") or 0),
            "quantile_monotonicity": monotonicity,
            "quantiles": quantiles,
            "decay_curve": decay_curve,
            "vif": vif_info.get("vif"),
            "collinearity_blocked": bool(vif_info.get("collinearity_blocked", False)),
            "ols_neutralization": ols_summaries[f_name],
            "long_only_net_curve": long_only_cost,
        }

    # 7. Benjamini-Hochberg FDR multiple-testing correction across evaluated factor family.
    fdr_q_map = benjamini_hochberg_fdr(primary_pvals)
    factor_items: List[Dict[str, Any]] = []
    collinearity_blocked_factors: List[str] = []
    for f_name in factor_list:
        item = raw_items[f_name]
        q_val = fdr_q_map.get(f_name)
        item["fdr_q_value"] = q_val
        item["fdr_significant"] = bool(q_val is not None and q_val <= 0.05)
        if item["collinearity_blocked"]:
            collinearity_blocked_factors.append(f_name)
        factor_items.append(item)

    # 8. Survivorship honesty gate.
    # Without an explicit PIT delisted constituent manifest, active-only local Parquet cache has 0.0 PIT coverage.
    cov_ratio = 0.0 if survivorship_coverage_ratio is None else min(1.0, max(0.0, float(survivorship_coverage_ratio)))
    survivorship_warning = cov_ratio < SURVIVORSHIP_MIN_COVERAGE
    validity_tag = "EXPLORATORY_SURVIVORSHIP_BIASED" if survivorship_warning else "PIT_SURVIVORSHIP_VERIFIED"

    # 9. Optionally compile strongest-|Rank IC| factor into a RESEARCH_DRAFT StrategySpecV2.
    compiled_draft: Optional[Dict[str, Any]] = None
    if compile_top_draft and factor_items:
        ranked_for_draft = sorted(
            factor_items,
            key=lambda it: (
                abs(float(it["rank_ic"])) if it.get("rank_ic") is not None else -1.0,
                -factor_list.index(it["factor_name"]),
            ),
            reverse=True,
        )
        top_item = ranked_for_draft[0]
        compiled_draft = compile_factor_to_strategy_spec_draft(
            top_item["factor_name"],
            timeframe=timeframe,
            evaluation_summary=top_item,
        )

    evaluated_syms = sorted(work_df["symbol"].unique().to_list()) if not work_df.is_empty() else []
    dates_sorted = sorted(work_df["date"].unique().to_list()) if not work_df.is_empty() else []
    date_range = f"{dates_sorted[0]}..{dates_sorted[-1]}" if dates_sorted else None

    return {
        "schema_version": "quantpilot.factor_lab/v2",
        "engine": "polars",
        "timeframe": timeframe,
        "execution_timing": "NEXT_OPEN",
        "execution_model_version": EXECUTION_MODEL_VERSION,
        "symbols_requested": list(symbols_requested) if symbols_requested is not None else evaluated_syms,
        "symbols_evaluated": evaluated_syms,
        "missing_symbols": list(missing_symbols) if missing_symbols is not None else [],
        "panel_rows": int(work_df.height),
        "date_range": date_range,
        "mad_sigma": float(mad_sigma),
        "in_sample_ratio": float(in_sample_ratio),
        "survivorship_coverage_ratio": round(cov_ratio, 4),
        "survivorship_warning": survivorship_warning,
        "validity_tag": validity_tag,
        "lookahead_flips": int(prefix_audit.get("lookahead_flips") or 0),
        "collinearity_blocked_factors": collinearity_blocked_factors,
        "correlation_matrix": corr_by_factor,
        "factors": factor_items,
        "compiled_strategy_draft": compiled_draft,
        "as_of_utc": _utc_now_iso(),
    }


def evaluate_local_parquet_factors(
    *,
    symbols: Optional[Sequence[str]] = None,
    factors: Optional[Sequence[str]] = None,
    timeframe: str = "1d",
    adjustment: str = "raw",
    primary_horizon: int = 5,
    horizons: Sequence[int] = DEFAULT_FACTOR_HORIZONS,
    in_sample_ratio: float = 0.70,
    mad_sigma: float = 5.0,
    survivorship_coverage_ratio: Optional[float] = None,
    include_user_imported: bool = True,
    compile_top_draft: bool = True,
    store: Optional[LocalMarketStore] = None,
) -> Dict[str, Any]:
    """Load real local Parquet bars from `LocalMarketStore` and evaluate causal factors in Polars."""
    panel_df, load_meta = load_local_parquet_panel(
        symbols=symbols,
        timeframe=timeframe,
        adjustment=adjustment,
        include_user_imported=include_user_imported,
        store=store,
    )
    if panel_df.is_empty():
        raise LookupError(
            f"No local Parquet bars found in LocalMarketStore for symbols={load_meta.get('symbols_requested')} "
            f"(timeframe={timeframe}, adjustment={adjustment})."
        )
    return evaluate_factor_panel(
        panel_df,
        factors=factors,
        timeframe=to_contract_interval(normalize_interval_token(timeframe)),
        primary_horizon=primary_horizon,
        horizons=horizons,
        in_sample_ratio=in_sample_ratio,
        mad_sigma=mad_sigma,
        survivorship_coverage_ratio=survivorship_coverage_ratio,
        compile_top_draft=compile_top_draft,
        symbols_requested=load_meta.get("symbols_requested"),
        missing_symbols=load_meta.get("missing_symbols"),
    )
