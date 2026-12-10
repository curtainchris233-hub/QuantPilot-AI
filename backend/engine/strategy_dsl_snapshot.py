"""Shared live snapshot evaluation for declarative cross-sectional strategies.

The API preview and persistent alert subscriptions must consume the same compiled
DSL program, snapshot features, filter, ranking, and weights. This module is the
single application-level entry point for that snapshot path.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

import pandas as pd

from data_gateway.gateway import gateway
from engine.dsl_compiler import compile_strategy_dsl
from engine.indicators_builtin import extract_snapshot_features

MIN_SNAPSHOT_BARS = 25
MAX_BAR_LABEL_LEN = 32


FUNDAMENTAL_FIELDS = frozenset(
    {
        "pe_ratio",
        "pb_ratio",
        "roe_ttm",
        "revenue_growth",
        "market_cap",
        "dividend_yield",
    }
)


def _bars_to_dataframe(bars: Sequence[Mapping[str, Any]]) -> pd.DataFrame:
    if not bars:
        return pd.DataFrame()
    df = pd.DataFrame([dict(item) for item in bars])
    for column in ("open", "high", "low", "close"):
        if column not in df.columns:
            return pd.DataFrame()
        df[column] = pd.to_numeric(df[column], errors="coerce")
    if "volume" in df.columns:
        df["volume"] = pd.to_numeric(df["volume"], errors="coerce").fillna(0.0)
    if "date" not in df.columns:
        df["date"] = [str(index) for index in range(len(df))]
    return df.dropna(subset=["open", "high", "low", "close"]).reset_index(drop=True)


def evaluate_dsl_snapshot(
    spec: Mapping[str, Any] | str,
    *,
    symbols: Sequence[str],
    name_map: Mapping[str, str],
    bars_map: Mapping[str, Sequence[Mapping[str, Any]]],
    universe_ref: str,
    universe_label_zh: str,
    fundamentals_map: Optional[Mapping[str, Mapping[str, Any]]] = None,
    as_of: Optional[str] = None,
    universe_scope: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    """Evaluate one compiled DSL snapshot over pre-fetched closed-bar data.

    Missing data is excluded. Fundamentals are fetched only when the expression
    references a fundamental field, and unavailable values remain absent instead
    of being replaced with neutral constants.

    The returned `coverage` block separates three outcomes a user must never
    confuse: no usable data, insufficient warm-up, and a genuine zero hit.
    """
    program = compile_strategy_dsl(spec)
    needs_fundamentals = bool(set(program.referenced_fields) & FUNDAMENTAL_FIELDS)
    rows: List[Dict[str, Any]] = []
    latest_dates: Dict[str, str] = {}
    requested: List[str] = []
    missing_bars: List[str] = []
    warmup_insufficient: List[str] = []

    for raw_symbol in symbols:
        symbol = str(raw_symbol).strip().upper()
        if not symbol or symbol in requested:
            continue
        requested.append(symbol)
        bars = bars_map.get(symbol) or bars_map.get(raw_symbol) or []
        df = _bars_to_dataframe(bars)
        if len(df) < MIN_SNAPSHOT_BARS:
            # Empty history and short history are different failures; keep them apart.
            (missing_bars if not bars else warmup_insufficient).append(symbol)
            continue
        fundamentals = None
        if needs_fundamentals:
            fundamentals = dict((fundamentals_map or {}).get(symbol) or {})
            if not fundamentals:
                try:
                    fundamentals = gateway.get_fundamentals(symbol)
                except Exception:
                    fundamentals = None
        features = extract_snapshot_features(df, fundamentals)
        if not features:
            warmup_insufficient.append(symbol)
            continue
        # Keep the full closed-bar timestamp so intraday triggers stay locatable.
        latest_dates[symbol] = str(df["date"].iloc[-1])[:MAX_BAR_LABEL_LEN]
        rows.append(
            {
                "symbol": symbol,
                "name": name_map.get(symbol, name_map.get(raw_symbol, symbol)),
                **features,
            }
        )

    panel = pd.DataFrame(rows) if rows else pd.DataFrame(columns=["symbol"])
    result = program.evaluate_cross_section(panel)
    for selected in result.get("selected", []):
        symbol = str(selected.get("symbol") or "")
        selected["bar_label"] = latest_dates.get(symbol)
        selected["universe_ref"] = universe_ref

    evaluated_count = int(result.get("total_evaluated") or 0)
    passed_count = int(result.get("passed_filter_count") or 0)
    coverage = {
        "symbols_requested": len(requested),
        "symbols_with_bars": len(requested) - len(missing_bars),
        "symbols_missing_bars": len(missing_bars),
        "symbols_warmup_insufficient": len(warmup_insufficient),
        "symbols_evaluated": evaluated_count,
        "symbols_missing_bars_sample": missing_bars[:20],
        "symbols_warmup_insufficient_sample": warmup_insufficient[:20],
    }
    if evaluated_count == 0:
        result_status = "NO_DATA"
        result_status_zh = (
            f"无有效数据：请求 {len(requested)} 只标的，其中 {len(missing_bars)} 只缺少行情、"
            f"{len(warmup_insufficient)} 只历史或预热不足；本次结果不能说明“没有符合条件的标的”。"
        )
    elif missing_bars or warmup_insufficient:
        result_status = "PARTIAL_DATA"
        result_status_zh = (
            f"部分数据：{evaluated_count} 只参与计算，另有 {len(missing_bars)} 只缺少行情、"
            f"{len(warmup_insufficient)} 只预热不足已被排除。"
        )
    else:
        result_status = "OK"
        result_status_zh = f"完整数据：{evaluated_count} 只标的全部参与计算。"

    zero_hit_zh: Optional[str] = None
    if passed_count == 0:
        if evaluated_count > 0 and (missing_bars or warmup_insufficient):
            zero_hit_zh = (
                "部分零命中：已完成计算的标的都不满足过滤条件，但缺失或预热不足的标的"
                "尚未验证，不能据此判断完整标的池没有命中。"
            )
        elif evaluated_count > 0:
            zero_hit_zh = "真实零命中：全部参与计算的标的都不满足过滤条件。"
        else:
            zero_hit_zh = "无法判断命中：没有任何标的具备可计算的数据。"

    payload: Dict[str, Any] = {
        "name_zh": program.name_zh,
        "universe_ref": universe_ref,
        "universe_label_zh": universe_label_zh,
        "filter": program.filter_expr,
        "order_by": program.order_by_expr,
        "top_n": program.top_n,
        "rebalance": program.rebalance,
        "weight_scheme": program.weight_scheme,
        "code_hash": program.code_hash,
        "scope_mode": program.scope_mode,
        "scope_limit": program.scope_limit,
        **result,
        "coverage": coverage,
        "result_status": result_status,
        "result_status_zh": result_status_zh,
        "zero_hit_reason_zh": zero_hit_zh,
        "as_of": as_of or datetime.now(timezone.utc).isoformat(),
    }
    if universe_scope is not None:
        payload["universe_scope"] = dict(universe_scope)
    return payload


__all__ = ["FUNDAMENTAL_FIELDS", "MIN_SNAPSHOT_BARS", "evaluate_dsl_snapshot"]
