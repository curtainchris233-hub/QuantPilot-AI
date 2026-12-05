"""Unified Multi-Symbol Portfolio Backtester for QuantPilot AI v5.0 (Phase 3).

Supports both:
1. Declarative Cross-Sectional Strategy DSL (`dsl_cross_section`) over any resolved universe
   (e.g., watchlist groups, the active watchlist, or custom symbols).
2. Python Strategy API V2 (`strategy_v2`) executed inside the credential-free isolated sandbox,
   aggregating `OrderIntent` signals into a shared multi-symbol portfolio cash pool.

Key integrity guarantees:
- Strictly causal signal generation: rebalance decisions at bar `t` close depend ONLY on bars
  `<= t`, and execute at `t+1` open (`NEXT_OPEN`).
- Reuses `backend/backtest/execution_model.py` four-market microstructure & realistic cost rules
  (A-share T+1, daily price-limit lockouts, suspension lockouts, STAR 200-share min lot,
  HK board lots & two-way stamp duty, US/Crypto slippage & bar-volume liquidity caps, and
  conservative gap-through stop fills).
- Transparently discloses gross vs. net return cost drag, survivor bias, and multi-market
  calendar alignment in plain Chinese.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from backtest.execution_model import (
    ExecutionDiagnosticsTracker,
    MarketExecutionSpec,
    compute_leg_execution,
    is_bar_suspended,
    is_limit_locked,
    resolve_intrabar_stop_and_target,
    resolve_market_execution_spec,
    round_buy_quantity,
    round_sell_quantity,
)
from data_gateway.bar_validation import validate_bar_series
from engine.builtin_portfolio_adapters import (
    BuiltinPortfolioEvaluator,
    CompiledBuiltinPortfolio,
    compile_builtin_portfolio_spec,
)
from engine.dsl_compiler import CompiledDslProgram, DEFAULT_DSL_FIELDS, DslSyntaxError, compile_strategy_dsl
from engine.indicators_builtin import extract_causal_feature_panel
from engine.param_parser import compute_code_hash
from engine.risk_overlay import (
    RiskOverlayConfig,
    apply_cash_parking_overlay,
    apply_vol_target_overlay,
    compute_regime_scale,
    evaluate_daily_position_stops,
    parse_risk_overlay_config,
)
from engine.sandbox_runner import run_strategy_v2_signals

_FUNDAMENTAL_FIELDS = frozenset(
    {"pe_ratio", "pb_ratio", "roe_ttm", "revenue_growth", "market_cap", "dividend_yield"}
)


def _date_key(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text or text.lower() == "nan":
        return None
    if len(text) >= 10 and text[4] == "-" and text[7] == "-":
        return text[:10]
    try:
        dt = pd.to_datetime(text)
        if pd.isna(dt):
            return None
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return None


def normalize_symbol_bars_df(bars: Sequence[Mapping[str, Any]]) -> pd.DataFrame:
    """Convert raw bar dicts into a sorted, deduplicated YYYY-MM-DD indexed OHLCV DataFrame."""
    rows: List[Dict[str, Any]] = []
    for b in bars or ():
        dk = _date_key(b.get("date") or b.get("label"))
        if not dk:
            continue
        try:
            o = float(b.get("open"))
            h = float(b.get("high"))
            l = float(b.get("low"))
            c = float(b.get("close"))
            v = float(b.get("volume") or 0.0)
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(o) and math.isfinite(h) and math.isfinite(l) and math.isfinite(c)):
            continue
        if o <= 0 or c <= 0 or h <= 0 or l <= 0 or h < l:
            continue
        if h < max(o, c) or l > min(o, c):
            continue
        if not math.isfinite(v) or v < 0:
            continue
        rows.append(
            {
                "date_key": dk,
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": v,
            }
        )
    if not rows:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume"])
    df = pd.DataFrame(rows)
    df = df.sort_values("date_key").drop_duplicates(subset=["date_key"], keep="last")
    df = df.set_index("date_key")
    return df


@dataclass
class PreparedPortfolioData:
    """Pre-normalized OHLCV tables and strictly causal feature panels reusable across trials."""

    ohlcv_by_symbol: Dict[str, pd.DataFrame]
    feature_panels: Dict[str, pd.DataFrame]
    bar_dicts_by_symbol: Dict[str, List[Dict[str, Any]]]
    all_dates: List[str]
    benchmark_symbol: str
    benchmark_df: pd.DataFrame
    markets_present: Tuple[str, ...]
    skipped_symbols: List[str] = field(default_factory=list)
    skipped_reasons: Dict[str, Dict[str, Any]] = field(default_factory=dict)


def prepare_portfolio_data(
    bars_by_symbol: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    benchmark_symbol: str = "QQQ",
    benchmark_bars: Optional[Sequence[Mapping[str, Any]]] = None,
    min_bars_per_symbol: int = 30,
) -> PreparedPortfolioData:
    """Normalize raw OHLCV maps and precompute strictly causal feature panels once."""
    ohlcv_map: Dict[str, pd.DataFrame] = {}
    panel_map: Dict[str, pd.DataFrame] = {}
    bar_dicts_map: Dict[str, List[Dict[str, Any]]] = {}
    skipped: List[str] = []
    skipped_reasons: Dict[str, Dict[str, Any]] = {}
    date_union: set[str] = set()
    markets: set[str] = set()

    for raw_sym, raw_bars in (bars_by_symbol or {}).items():
        sym = str(raw_sym).strip().upper()
        if not sym:
            continue
        raw_sequence = list(raw_bars or ())
        validation = validate_bar_series(
            raw_sequence,
            interval="1d",
            timezone_name="UTC",
            now_utc=datetime.now(timezone.utc),
            require_closed=False,
        )
        if validation.rejections:
            skipped.append(sym)
            skipped_reasons[sym] = {
                "code": "INVALID_BAR_SERIES_REJECTED",
                "bar_validation": validation.metadata(),
            }
            continue
        df = normalize_symbol_bars_df(validation.valid_bars)
        if len(df) < max(5, int(min_bars_per_symbol)):
            skipped.append(sym)
            skipped_reasons.setdefault(
                sym,
                {
                    "code": "INSUFFICIENT_BARS",
                    "bar_count": len(df),
                    "minimum_required": max(5, int(min_bars_per_symbol)),
                },
            )
            continue
        ohlcv_map[sym] = df
        panel_map[sym] = extract_causal_feature_panel(df)
        bar_dicts_map[sym] = [
            {
                "date": dk,
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": float(row["close"]),
                "volume": float(row["volume"]),
            }
            for dk, row in df.iterrows()
        ]
        date_union.update(df.index.tolist())
        markets.add(resolve_market_execution_spec(sym).market)

    bench_sym = str(benchmark_symbol or "QQQ").strip().upper()
    bench_df = normalize_symbol_bars_df(benchmark_bars or ())
    if bench_df.empty and bench_sym in ohlcv_map:
        bench_df = ohlcv_map[bench_sym]

    return PreparedPortfolioData(
        ohlcv_by_symbol=ohlcv_map,
        feature_panels=panel_map,
        bar_dicts_by_symbol=bar_dicts_map,
        all_dates=sorted(date_union),
        benchmark_symbol=bench_sym,
        benchmark_df=bench_df,
        markets_present=tuple(sorted(markets)),
        skipped_symbols=sorted(skipped),
        skipped_reasons=skipped_reasons,
    )


def _is_causal_rebalance_day(date_str: str, prev_date_str: Optional[str], schedule: str) -> bool:
    """Strictly causal rebalance schedule trigger depending ONLY on (date_t, date_{t-1})."""
    if prev_date_str is None:
        return True
    if schedule == "daily":
        return True
    if schedule == "monthly":
        return date_str[:7] != prev_date_str[:7]
    # Default: weekly — trigger on first trading day of each ISO week (strictly causal)
    try:
        cur_dt = datetime.strptime(date_str, "%Y-%m-%d")
        prev_dt = datetime.strptime(prev_date_str, "%Y-%m-%d")
        return cur_dt.isocalendar()[:2] != prev_dt.isocalendar()[:2]
    except Exception:
        return True


def _apply_weight_cap(raw_weights: Dict[str, float], max_single_weight: float) -> Dict[str, float]:
    """Normalize positive target weights and cap any single name cleanly when feasible."""
    clean = {k: float(v) for k, v in raw_weights.items() if math.isfinite(float(v)) and float(v) > 1e-6}
    if not clean:
        return {}
    total = sum(clean.values())
    if total <= 0:
        return {}
    weights = {k: v / total for k, v in clean.items()}

    cap = min(1.0, max(0.05, float(max_single_weight or 1.0)))
    if len(weights) == 1 or cap >= 1.0:
        return {k: min(cap, v) for k, v in weights.items()}

    # If n * cap < 1.0, keep cash buffer so no single position breaches max_single_weight.
    if len(weights) * cap < 1.0 - 1e-9:
        return {k: min(cap, v) for k, v in weights.items()}

    for _ in range(12):
        over = {k: v - cap for k, v in weights.items() if v > cap + 1e-9}
        if not over:
            break
        excess = sum(over.values())
        for k in over:
            weights[k] = cap
        under = [k for k, v in weights.items() if v < cap - 1e-9]
        if not under:
            break
        under_sum = sum(weights[k] for k in under)
        if under_sum <= 1e-12:
            share = excess / len(under)
            for k in under:
                weights[k] += share
        else:
            for k in under:
                weights[k] += excess * (weights[k] / under_sum)
    return {k: round(v, 6) for k, v in weights.items() if v > 1e-6}


def _apply_dsl_param_overrides(
    source_code: str,
    params: Optional[Mapping[str, Any]],
) -> Tuple[CompiledDslProgram, Dict[str, Any]]:
    """Compile DSL spec with optional parameter overrides (`top_n`, `rebalance`, `weight_scheme`, etc.)."""
    try:
        spec = json.loads(source_code) if isinstance(source_code, str) else dict(source_code)
    except json.JSONDecodeError as exc:
        raise DslSyntaxError(f"DSL 配置不是有效的 JSON：{exc.msg}") from exc
    if not isinstance(spec, dict):
        raise DslSyntaxError("DSL 配置必须是 JSON 对象。")

    merged = dict(spec)
    overrides = dict(params or {})
    if "top_n" in overrides and overrides["top_n"] is not None:
        merged["top_n"] = max(1, min(int(round(float(overrides["top_n"]))), 50))
    if "rebalance" in overrides and overrides["rebalance"]:
        merged["rebalance"] = str(overrides["rebalance"]).strip().lower()
    if "weight_scheme" in overrides and overrides["weight_scheme"]:
        merged["weight_scheme"] = str(overrides["weight_scheme"]).strip().lower()
    if "filter" in overrides and overrides["filter"] is not None:
        merged["filter"] = str(overrides["filter"])
    if "order_by" in overrides and overrides["order_by"]:
        merged["order_by"] = str(overrides["order_by"])

    compiled = compile_strategy_dsl(merged)
    effective_params = {
        "top_n": compiled.top_n,
        "rebalance": compiled.rebalance,
        "weight_scheme": compiled.weight_scheme,
    }
    return compiled, effective_params


def _collect_v2_intents_by_date(
    source_code: str,
    prepared: PreparedPortfolioData,
    *,
    params: Optional[Mapping[str, Any]] = None,
    max_date: Optional[str] = None,
    timeout_sec: float = 12.0,
) -> Tuple[Dict[str, Dict[str, List[Dict[str, Any]]]], Dict[str, Any]]:
    """Run Strategy V2 sandbox per symbol strictly up to `max_date` and index intents by date."""
    intents_by_date: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
    effective_params: Dict[str, Any] = dict(params or {})

    for sym, raw_bars in prepared.bar_dicts_by_symbol.items():
        sliced = [b for b in raw_bars if (max_date is None or b["date"] <= max_date)]
        if len(sliced) < 20:
            continue
        res = run_strategy_v2_signals(
            source_code,
            sym,
            sliced,
            param_overrides=params,
            timeout_sec=timeout_sec,
        )
        effective_params = dict(res.get("params") or effective_params)
        for intent in res.get("intents") or []:
            dk = _date_key(intent.get("bar_label"))
            if not dk:
                b_idx = intent.get("bar_index")
                if isinstance(b_idx, int) and 0 <= b_idx < len(sliced):
                    dk = sliced[b_idx]["date"]
            if not dk:
                continue
            intents_by_date.setdefault(dk, {}).setdefault(sym, []).append(intent)
    return intents_by_date, effective_params


@dataclass
class _HeldPosition:
    symbol: str
    qty: float = 0.0
    avg_cost: float = 0.0
    last_entry_date: str = ""
    bought_today_qty: float = 0.0
    bought_today_date: str = ""


def _compute_monthly_returns(equity_points: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if len(equity_points) < 2:
        return []
    month_end: Dict[str, float] = {}
    for pt in equity_points:
        ym = str(pt["date"])[:7]
        month_end[ym] = float(pt["equity"])
    months = sorted(month_end.keys())
    if not months:
        return []
    out: List[Dict[str, Any]] = []
    prev_eq = float(equity_points[0]["equity"])
    for ym in months:
        cur_eq = month_end[ym]
        ret = ((cur_eq / prev_eq) - 1.0) * 100.0 if prev_eq > 0 else 0.0
        parts = ym.split("-")
        out.append(
            {
                "year": int(parts[0]),
                "month": int(parts[1]),
                "ym": ym,
                "return_pct": round(ret, 2),
            }
        )
        prev_eq = cur_eq
    return out


def run_portfolio_backtest(
    *,
    kind: str,
    source_code: str,
    prepared: PreparedPortfolioData,
    name_zh: str = "多标的组合策略",
    universe_ref: str = "watchlist:all",
    params: Optional[Mapping[str, Any]] = None,
    initial_capital: float = 100000.0,
    rebalance: Optional[str] = None,
    top_n: Optional[int] = None,
    weight_scheme: Optional[str] = None,
    max_single_weight: float = 0.35,
    realistic_costs: bool = True,
    cost_multiplier: float = 1.0,
    stop_loss_pct: Optional[float] = None,
    risk_overlay: Optional[Mapping[str, Any]] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    warmup_bars: int = 30,
    precomputed_v2_intents: Optional[Dict[str, Dict[str, List[Dict[str, Any]]]]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    lightweight: bool = False,
) -> Dict[str, Any]:
    """Execute a strictly causal multi-symbol portfolio backtest over `prepared` data."""
    if not prepared.ohlcv_by_symbol or not prepared.all_dates:
        raise ValueError("标的池内缺少足够的历史日线数据，无法运行组合回测。")

    init_cap = max(1000.0, float(initial_capital or 100000.0))
    kind_norm = str(kind or "dsl_cross_section").strip().lower()
    if kind_norm not in ("dsl_cross_section", "strategy_v2", "builtin_portfolio"):
        raise ValueError(f"组合回测仅支持 dsl_cross_section、builtin_portfolio 或 strategy_v2，收到：{kind_norm}")

    compiled_dsl: Optional[CompiledDslProgram] = None
    compiled_builtin: Optional[CompiledBuiltinPortfolio] = None
    builtin_evaluator: Optional[BuiltinPortfolioEvaluator] = None
    effective_params: Dict[str, Any] = dict(params or {})
    v2_intents_by_date: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}
    spec_overlay_raw: Dict[str, Any] = {}

    if kind_norm == "dsl_cross_section":
        dsl_overrides = dict(params or {})
        if top_n is not None:
            dsl_overrides["top_n"] = top_n
        if rebalance:
            dsl_overrides["rebalance"] = rebalance
        if weight_scheme:
            dsl_overrides["weight_scheme"] = weight_scheme
        compiled_dsl, effective_params = _apply_dsl_param_overrides(source_code, dsl_overrides)
        code_hash = compiled_dsl.code_hash
        eff_rebalance = compiled_dsl.rebalance
        eff_top_n = compiled_dsl.top_n
        eff_weight_scheme = compiled_dsl.weight_scheme
        eff_name = compiled_dsl.name_zh or name_zh
        if compiled_dsl.risk_overlay:
            spec_overlay_raw["risk_overlay"] = dict(compiled_dsl.risk_overlay)
        if compiled_dsl.cash_parking_symbol:
            spec_overlay_raw["cash_parking_symbol"] = compiled_dsl.cash_parking_symbol
        if compiled_dsl.target_vol_pct is not None:
            spec_overlay_raw["target_vol_pct"] = compiled_dsl.target_vol_pct
    elif kind_norm == "builtin_portfolio":
        b_overrides = dict(params or {})
        if top_n is not None:
            b_overrides["top_n"] = top_n
        if rebalance:
            b_overrides["rebalance"] = rebalance
        if weight_scheme:
            b_overrides["weight_scheme"] = weight_scheme
        compiled_builtin = compile_builtin_portfolio_spec(source_code, param_overrides=b_overrides)
        builtin_evaluator = BuiltinPortfolioEvaluator(
            compiled_builtin,
            prepared.ohlcv_by_symbol,
            prepared.feature_panels,
        )
        code_hash = compiled_builtin.code_hash
        eff_rebalance = compiled_builtin.rebalance
        eff_top_n = compiled_builtin.top_n
        eff_weight_scheme = compiled_builtin.weight_scheme
        eff_name = compiled_builtin.name_zh or name_zh
        effective_params = {
            **compiled_builtin.params,
            "top_n": eff_top_n,
            "rebalance": eff_rebalance,
            "weight_scheme": eff_weight_scheme,
        }
        if compiled_builtin.risk_overlay:
            spec_overlay_raw["risk_overlay"] = dict(compiled_builtin.risk_overlay)
    else:
        code_hash = compute_code_hash(source_code)
        eff_rebalance = str(rebalance or "daily").strip().lower()
        eff_top_n = max(1, min(int(top_n or 8), 50))
        eff_weight_scheme = str(weight_scheme or "equal").strip().lower()
        eff_name = name_zh
        if precomputed_v2_intents is not None:
            v2_intents_by_date = precomputed_v2_intents
        else:
            v2_intents_by_date, effective_params = _collect_v2_intents_by_date(
                source_code,
                prepared,
                params=params,
                max_date=end_date,
            )

    # Resolve unified causal RiskOverlayConfig (explicit arg > params > strategy spec)
    merged_overlay_input: Dict[str, Any] = dict(spec_overlay_raw)
    if isinstance(params, Mapping):
        if isinstance(params.get("risk_overlay"), Mapping):
            merged_overlay_input["risk_overlay"] = {
                **(merged_overlay_input.get("risk_overlay") or {}),
                **dict(params["risk_overlay"]),
            }
        for ok in ("regime_cash_shield", "daily_atr_stop_enabled", "cash_parking_symbol", "target_vol_pct"):
            if ok in params and params[ok] is not None:
                merged_overlay_input[ok] = params[ok]
    if isinstance(risk_overlay, Mapping):
        merged_overlay_input["risk_overlay"] = {
            **(merged_overlay_input.get("risk_overlay") or {}),
            **dict(risk_overlay),
        }
    overlay_cfg: RiskOverlayConfig = parse_risk_overlay_config(
        merged_overlay_input,
        legacy_shadow_default=False,
    )
    eff_max_single_weight = (
        max(0.05, min(1.0, overlay_cfg.max_single_weight_pct / 100.0))
        if overlay_cfg.any_active()
        else max_single_weight
    )

    # Determine evaluation date window while preserving prior bars as causal warmup.
    all_dates = prepared.all_dates
    min_warmup_idx = min(max(0, int(warmup_bars)), max(0, len(all_dates) - 10))
    eval_dates = [
        d
        for idx, d in enumerate(all_dates)
        if idx >= min_warmup_idx
        and (start_date is None or d >= start_date)
        and (end_date is None or d <= end_date)
    ]
    if len(eval_dates) < 5:
        eval_dates = [
            d
            for d in all_dates
            if (start_date is None or d >= start_date) and (end_date is None or d <= end_date)
        ]
    if len(eval_dates) < 2:
        raise ValueError("选定时间区间内有效交易日不足（少于 2 天），请拉长回测区间或更换标的池。")

    symbols = sorted(prepared.ohlcv_by_symbol.keys())
    specs: Dict[str, MarketExecutionSpec] = {
        sym: resolve_market_execution_spec(sym, cost_multiplier=cost_multiplier) for sym in symbols
    }

    # Build fast date -> bar lookup & prev_close lookup per symbol
    bar_lookup: Dict[str, Dict[str, Dict[str, float]]] = {}
    prev_close_lookup: Dict[str, Dict[str, float]] = {}
    for sym in symbols:
        df = prepared.ohlcv_by_symbol[sym]
        b_map: Dict[str, Dict[str, float]] = {}
        pc_map: Dict[str, float] = {}
        prev_c: Optional[float] = None
        for dk, row in df.iterrows():
            c_val = float(row["close"])
            b_map[dk] = {
                "open": float(row["open"]),
                "high": float(row["high"]),
                "low": float(row["low"]),
                "close": c_val,
                "volume": float(row["volume"]),
            }
            if prev_c is not None:
                pc_map[dk] = prev_c
            prev_c = c_val
        bar_lookup[sym] = b_map
        prev_close_lookup[sym] = pc_map

    # Pre-seed last known close before eval_dates[0] for mark-to-market continuity across market holidays
    last_known_close: Dict[str, float] = {}
    first_eval_date = eval_dates[0]
    for sym in symbols:
        df = prepared.ohlcv_by_symbol[sym]
        prior = df.loc[df.index < first_eval_date]
        if not prior.empty:
            last_known_close[sym] = float(prior["close"].iloc[-1])

    # Benchmark series alignment
    bench_df = prepared.benchmark_df
    use_external_bench = not bench_df.empty and any(d in bench_df.index for d in eval_dates)
    bench_label = prepared.benchmark_symbol if use_external_bench else "标的池等权基准"
    bench_start_close: Optional[float] = None
    bench_last_close: Optional[float] = None
    if use_external_bench:
        prior_b = bench_df.loc[bench_df.index <= first_eval_date]
        if not prior_b.empty:
            bench_start_close = float(prior_b["close"].iloc[-1])
            bench_last_close = bench_start_close

    # Synthetic equal-weight universe baseline if external benchmark is unavailable
    ew_base_prices: Dict[str, float] = {}
    if not use_external_bench:
        for sym in symbols:
            df = prepared.ohlcv_by_symbol[sym]
            first_avail = df.loc[df.index >= first_eval_date]
            if not first_avail.empty:
                ew_base_prices[sym] = float(first_avail["close"].iloc[0])

    # Portfolio runtime state
    cash = init_cap
    positions: Dict[str, _HeldPosition] = {}
    pending_targets: Optional[Dict[str, float]] = None
    pending_reason: str = ""
    v2_active_targets: Dict[str, float] = {}

    total_fees = 0.0
    total_slippage = 0.0
    total_traded_notional = 0.0
    closed_pnls: List[float] = []
    symbol_realized_pnl: Dict[str, float] = {s: 0.0 for s in symbols}
    symbol_trade_count: Dict[str, int] = {s: 0 for s in symbols}

    diag = ExecutionDiagnosticsTracker()
    suspended_skips = 0
    limit_locked_skips = 0
    t_plus_one_skips = 0
    stop_loss_exits = 0
    overlay_stop_exits = 0

    equity_curve: List[Dict[str, Any]] = []
    trades_log: List[Dict[str, Any]] = []
    rebalance_history: List[Dict[str, Any]] = []
    holdings_counts: List[int] = []
    risk_holdings_counts: List[int] = []

    peak_equity = init_cap
    max_dd_pct = 0.0
    cur_dd_days = 0
    max_dd_days = 0
    prev_eval_date: Optional[str] = None
    stop_pct = float(stop_loss_pct) if (stop_loss_pct is not None and float(stop_loss_pct) > 0) else None

    for day_idx, dk in enumerate(eval_dates):
        if cancel_check is not None and (day_idx % 20 == 0) and cancel_check():
            raise InterruptedError("PORTFOLIO_BACKTEST_CANCELLED")

        # ------------------------------------------------------------------
        # Step A1: Execute pending rebalance / strategy targets at TODAY OPEN
        # ------------------------------------------------------------------
        if pending_targets is not None:
            rebal_buys: List[str] = []
            rebal_sells: List[str] = []
            rebal_notional = 0.0

            # Compute open equity mark for sizing
            open_pos_val = 0.0
            for sym, pos in positions.items():
                if pos.qty <= 1e-9:
                    continue
                b = bar_lookup[sym].get(dk)
                px = b["open"] if b is not None else last_known_close.get(sym, pos.avg_cost)
                open_pos_val += pos.qty * px
            open_equity = cash + open_pos_val

            # Determine desired share quantities at open
            target_shares: Dict[str, float] = {}
            for sym, w in pending_targets.items():
                b = bar_lookup[sym].get(dk)
                if b is None or b["open"] <= 0:
                    continue
                spec = specs[sym]
                budget = open_equity * w
                # Reserve a conservative buffer for slippage + fees so buy sizing stays cash-safe
                est_rate = (spec.commission_rate + spec.buy_tax_rate + spec.base_slippage_pct) if realistic_costs else 0.001
                raw_q = budget / (b["open"] * (1.0 + max(0.002, est_rate * 2.0)))
                target_shares[sym] = round_buy_quantity(raw_q, spec)

            # 1) SELLS FIRST (free cash accurately before buys)
            for sym in sorted(list(positions.keys())):
                pos = positions[sym]
                if pos.qty <= 1e-9:
                    continue
                b = bar_lookup[sym].get(dk)
                if b is None:
                    continue
                spec = specs[sym]
                tgt_w = pending_targets.get(sym, 0.0)
                tgt_q = target_shares.get(sym, 0.0) if tgt_w > 0 else 0.0
                sell_delta = pos.qty - tgt_q
                # Avoid tiny dust trims unless fully exiting
                if tgt_w > 0 and sell_delta * b["open"] < max(spec.min_notional, open_equity * 0.015):
                    continue
                if sell_delta <= 1e-9:
                    continue

                if is_bar_suspended(b):
                    suspended_skips += 1
                    continue
                sellable_qty = pos.qty - (pos.bought_today_qty if (spec.t_plus_one and pos.bought_today_date == dk) else 0.0)
                if sellable_qty <= 1e-9:
                    t_plus_one_skips += 1
                    continue
                if is_limit_locked(b, prev_close_lookup[sym].get(dk), spec, "SELL"):
                    limit_locked_skips += 1
                    continue

                desired_sell = min(sellable_qty, sell_delta)
                if tgt_w > 0:
                    desired_sell = round_sell_quantity(desired_sell, spec, allow_odd_lot=True)
                if desired_sell <= 1e-9:
                    continue

                leg = compute_leg_execution(
                    side="SELL",
                    desired_qty=desired_sell,
                    raw_exec_price=b["open"],
                    bar_volume=b["volume"],
                    spec=spec,
                    realistic_costs=realistic_costs,
                )
                diag.record_leg("SELL", leg)
                fill_qty = float(leg["qty"])
                if fill_qty <= 1e-9:
                    continue

                fill_px = float(leg["fill_price"])
                notional = float(leg["notional"])
                fee = float(leg["fee"])
                slip = float(leg["slippage_cost"])
                realized = (fill_px - pos.avg_cost) * fill_qty - fee

                cash += notional - fee
                total_fees += fee
                total_slippage += slip
                total_traded_notional += notional
                rebal_notional += notional
                closed_pnls.append(realized)
                symbol_realized_pnl[sym] = symbol_realized_pnl.get(sym, 0.0) + realized
                symbol_trade_count[sym] = symbol_trade_count.get(sym, 0) + 1
                rebal_sells.append(sym)

                pos.qty = max(0.0, pos.qty - fill_qty)
                if pos.qty <= 1e-9:
                    del positions[sym]

                if not lightweight:
                    trades_log.append(
                        {
                            "date": dk,
                            "symbol": sym,
                            "side": "SELL",
                            "qty": round(fill_qty, 6),
                            "price": round(fill_px, 4),
                            "notional": round(notional, 2),
                            "fee": round(fee, 2),
                            "slippage": round(slip, 2),
                            "realized_pnl": round(realized, 2),
                            "reason": pending_reason or ("调仓清仓" if tgt_w <= 0 else "调仓减仓"),
                        }
                    )

            # 2) BUYS SECOND (sorted by target weight desc, symbol asc)
            buy_candidates = sorted(
                [(sym, w) for sym, w in pending_targets.items() if w > 0],
                key=lambda kv: (-kv[1], kv[0]),
            )
            for sym, w in buy_candidates:
                if cash <= 1.0:
                    break
                b = bar_lookup[sym].get(dk)
                if b is None or b["open"] <= 0:
                    continue
                spec = specs[sym]
                if is_bar_suspended(b):
                    suspended_skips += 1
                    continue
                if is_limit_locked(b, prev_close_lookup[sym].get(dk), spec, "BUY"):
                    limit_locked_skips += 1
                    continue

                held_q = positions[sym].qty if sym in positions else 0.0
                tgt_q = target_shares.get(sym, 0.0)
                add_q = tgt_q - held_q
                if add_q <= 1e-9:
                    continue
                if add_q * b["open"] < max(spec.min_notional, open_equity * 0.015):
                    continue

                # Clamp desired buy to affordable cash
                est_unit = b["open"] * (1.0 + max(0.002, spec.base_slippage_pct + spec.commission_rate + spec.buy_tax_rate))
                max_cash_q = round_buy_quantity(max(0.0, cash - spec.min_commission) / est_unit, spec)
                desired_buy = min(round_buy_quantity(add_q, spec), max_cash_q)
                if desired_buy <= 1e-9:
                    continue

                leg = compute_leg_execution(
                    side="BUY",
                    desired_qty=desired_buy,
                    raw_exec_price=b["open"],
                    bar_volume=b["volume"],
                    spec=spec,
                    realistic_costs=realistic_costs,
                )
                # Ensure strict zero-margin cash invariant even if volume-impact slippage exceeded buffer
                if float(leg["qty"]) > 0 and (float(leg["notional"]) + float(leg["fee"])) > cash:
                    scale = (cash * 0.995) / max(float(leg["notional"]) + float(leg["fee"]), 1e-9)
                    shrunk = round_buy_quantity(float(leg["qty"]) * scale, spec)
                    if shrunk <= 1e-9:
                        continue
                    leg = compute_leg_execution(
                        side="BUY",
                        desired_qty=shrunk,
                        raw_exec_price=b["open"],
                        bar_volume=b["volume"],
                        spec=spec,
                        realistic_costs=realistic_costs,
                    )
                    if float(leg["notional"]) + float(leg["fee"]) > cash:
                        continue

                diag.record_leg("BUY", leg)
                fill_qty = float(leg["qty"])
                if fill_qty <= 1e-9:
                    continue

                fill_px = float(leg["fill_price"])
                notional = float(leg["notional"])
                fee = float(leg["fee"])
                slip = float(leg["slippage_cost"])

                cash -= notional + fee
                total_fees += fee
                total_slippage += slip
                total_traded_notional += notional
                rebal_notional += notional
                symbol_trade_count[sym] = symbol_trade_count.get(sym, 0) + 1
                rebal_buys.append(sym)

                if sym in positions:
                    pos = positions[sym]
                    new_qty = pos.qty + fill_qty
                    pos.avg_cost = ((pos.qty * pos.avg_cost) + notional + fee) / max(new_qty, 1e-9)
                    pos.qty = new_qty
                    pos.last_entry_date = dk
                    if pos.bought_today_date == dk:
                        pos.bought_today_qty += fill_qty
                    else:
                        pos.bought_today_date = dk
                        pos.bought_today_qty = fill_qty
                else:
                    positions[sym] = _HeldPosition(
                        symbol=sym,
                        qty=fill_qty,
                        avg_cost=(notional + fee) / max(fill_qty, 1e-9),
                        last_entry_date=dk,
                        bought_today_qty=fill_qty,
                        bought_today_date=dk,
                    )

                if not lightweight:
                    trades_log.append(
                        {
                            "date": dk,
                            "symbol": sym,
                            "side": "BUY",
                            "qty": round(fill_qty, 6),
                            "price": round(fill_px, 4),
                            "notional": round(notional, 2),
                            "fee": round(fee, 2),
                            "slippage": round(slip, 2),
                            "realized_pnl": None,
                            "reason": pending_reason or f"目标权重 {round(w * 100, 1)}%",
                        }
                    )

            if not lightweight and (rebal_buys or rebal_sells or len(rebalance_history) == 0):
                post_pos_val = sum(
                    p.qty * (bar_lookup[s][dk]["open"] if dk in bar_lookup[s] else last_known_close.get(s, p.avg_cost))
                    for s, p in positions.items()
                )
                post_eq = max(cash + post_pos_val, 1e-9)
                rebalance_history.append(
                    {
                        "date": dk,
                        "holdings_count": len(positions),
                        "buys": rebal_buys,
                        "sells": rebal_sells,
                        "turnover_pct": round((rebal_notional / max(open_equity, 1e-9)) * 100.0, 2),
                        "cash_weight_pct": round((cash / post_eq) * 100.0, 2),
                        "target_symbols": [s for s, _ in buy_candidates[:15]],
                    }
                )

            pending_targets = None
            pending_reason = ""

        # ------------------------------------------------------------------
        # Step A2: Conservative intrabar stop-loss check (respecting T+1 & limits)
        # ------------------------------------------------------------------
        if stop_pct is not None and positions:
            for sym in sorted(list(positions.keys())):
                pos = positions[sym]
                b = bar_lookup[sym].get(dk)
                if b is None or pos.qty <= 1e-9:
                    continue
                spec = specs[sym]
                sellable_qty = pos.qty - (pos.bought_today_qty if (spec.t_plus_one and pos.bought_today_date == dk) else 0.0)
                if sellable_qty <= 1e-9:
                    continue
                if is_bar_suspended(b) or is_limit_locked(b, prev_close_lookup[sym].get(dk), spec, "SELL"):
                    continue
                stop_px = pos.avg_cost * (1.0 - stop_pct)
                res = resolve_intrabar_stop_and_target(
                    open_price=b["open"],
                    high_price=b["high"],
                    low_price=b["low"],
                    stop_price=stop_px,
                    side="LONG",
                )
                if res["outcome"] != "STOP_FIRST" or res["raw_fill_price"] is None:
                    continue
                diag.record_intrabar_resolution(res)
                leg = compute_leg_execution(
                    side="SELL",
                    desired_qty=sellable_qty,
                    raw_exec_price=float(res["raw_fill_price"]),
                    bar_volume=b["volume"],
                    spec=spec,
                    realistic_costs=realistic_costs,
                )
                diag.record_leg("SELL", leg)
                fill_qty = float(leg["qty"])
                if fill_qty <= 1e-9:
                    continue
                fill_px = float(leg["fill_price"])
                notional = float(leg["notional"])
                fee = float(leg["fee"])
                slip = float(leg["slippage_cost"])
                realized = (fill_px - pos.avg_cost) * fill_qty - fee
                cash += notional - fee
                total_fees += fee
                total_slippage += slip
                total_traded_notional += notional
                closed_pnls.append(realized)
                symbol_realized_pnl[sym] = symbol_realized_pnl.get(sym, 0.0) + realized
                symbol_trade_count[sym] = symbol_trade_count.get(sym, 0) + 1
                stop_loss_exits += 1
                pos.qty = max(0.0, pos.qty - fill_qty)
                if pos.qty <= 1e-9:
                    del positions[sym]
                if sym in v2_active_targets:
                    v2_active_targets.pop(sym, None)
                if not lightweight:
                    trades_log.append(
                        {
                            "date": dk,
                            "symbol": sym,
                            "side": "SELL",
                            "qty": round(fill_qty, 6),
                            "price": round(fill_px, 4),
                            "notional": round(notional, 2),
                            "fee": round(fee, 2),
                            "slippage": round(slip, 2),
                            "realized_pnl": round(realized, 2),
                            "reason": f"触发止损（-{round(stop_pct * 100, 1)}%，{res['resolution_rule']}）",
                        }
                    )

        # ------------------------------------------------------------------
        # Step B: Close mark-to-market & benchmark curve update
        # ------------------------------------------------------------------
        for sym in symbols:
            b = bar_lookup[sym].get(dk)
            if b is not None:
                last_known_close[sym] = b["close"]

        pos_val = sum(pos.qty * last_known_close.get(sym, pos.avg_cost) for sym, pos in positions.items())
        equity = cash + pos_val
        holdings_counts.append(len(positions))
        park_sym_chk = overlay_cfg.cash_parking_symbol
        risk_holdings_counts.append(
            sum(1 for s_k, p_v in positions.items() if p_v.qty > 1e-9 and (not park_sym_chk or s_k != park_sym_chk))
        )

        if equity > peak_equity:
            peak_equity = equity
            cur_dd_days = 0
        else:
            cur_dd_days += 1
            if cur_dd_days > max_dd_days:
                max_dd_days = cur_dd_days
        dd_pct = ((peak_equity - equity) / peak_equity) * 100.0 if peak_equity > 0 else 0.0
        if dd_pct > max_dd_pct:
            max_dd_pct = dd_pct

        # Benchmark equity
        if use_external_bench:
            if dk in bench_df.index:
                bench_last_close = float(bench_df.loc[dk, "close"])
                if bench_start_close is None:
                    bench_start_close = bench_last_close
            if bench_start_close and bench_last_close and bench_start_close > 0:
                bench_eq = init_cap * (bench_last_close / bench_start_close)
            else:
                bench_eq = init_cap
        else:
            ratios = [
                last_known_close[s] / bp
                for s, bp in ew_base_prices.items()
                if s in last_known_close and bp > 0
            ]
            bench_eq = init_cap * (sum(ratios) / len(ratios)) if ratios else init_cap

        equity_curve.append(
            {
                "date": dk,
                "equity": round(equity, 2),
                "benchmark": round(bench_eq, 2),
                "drawdown_pct": round(dd_pct, 2),
                "cash_pct": round((cash / max(equity, 1e-9)) * 100.0, 2),
                "holdings_count": len(positions),
            }
        )

        # ------------------------------------------------------------------
        # Step C: Close signal generation (STRICTLY CAUSAL for t+1 open)
        # ------------------------------------------------------------------
        if day_idx < len(eval_dates) - 1:
            regime_scale, regime_note = compute_regime_scale(
                bench_df, dk, prepared.benchmark_symbol, overlay_cfg
            )
            desired_weights_pct: Optional[Dict[str, float]] = None
            step_reason = ""
            parking_sym_cfg = overlay_cfg.cash_parking_symbol

            if kind_norm == "dsl_cross_section" and compiled_dsl is not None:
                if _is_causal_rebalance_day(dk, prev_eval_date, eff_rebalance):
                    snap_rows: List[Dict[str, Any]] = []
                    for sym in symbols:
                        if parking_sym_cfg and sym == parking_sym_cfg:
                            continue
                        panel = prepared.feature_panels[sym]
                        if dk not in panel.index:
                            continue
                        row_dict = panel.loc[dk].to_dict()
                        row_dict["symbol"] = sym
                        snap_rows.append(row_dict)
                    if snap_rows:
                        snap_df = pd.DataFrame(snap_rows)
                        eval_res = compiled_dsl.evaluate_cross_section(snap_df)
                        raw_w = {
                            item["symbol"]: float(item.get("target_weight_pct") or 0.0) / 100.0
                            for item in (eval_res.get("selected") or [])
                        }
                        capped = _apply_weight_cap(raw_w, eff_max_single_weight)
                        desired_weights_pct = {
                            s: round(w * 100.0 * regime_scale, 2) for s, w in capped.items()
                        }
                        step_reason = f"周期调仓（{eff_rebalance}，入选 {len(desired_weights_pct)} 只）{regime_note}"
                    else:
                        desired_weights_pct = {}
                        step_reason = f"无可用标的，转现金/避险观望{regime_note}"
            elif kind_norm == "builtin_portfolio" and builtin_evaluator is not None:
                if _is_causal_rebalance_day(dk, prev_eval_date, eff_rebalance):
                    raw_pct, _rsns = builtin_evaluator.evaluate_date(
                        dk,
                        symbols,
                        max_single_weight_pct=eff_max_single_weight * 100.0,
                    )
                    if regime_scale < 1.0:
                        desired_weights_pct = {
                            s: round(w * regime_scale, 2) for s, w in raw_pct.items()
                        }
                    else:
                        desired_weights_pct = dict(raw_pct)
                    step_reason = f"原生策略调仓（{eff_rebalance}，入选 {len(desired_weights_pct)} 只）{regime_note}"
            else:
                day_intents = v2_intents_by_date.get(dk)
                if day_intents:
                    changed = False
                    slot_w = min(eff_max_single_weight, 1.0 / max(1, min(eff_top_n, max(1, len(symbols)))))
                    for sym, intents in day_intents.items():
                        for intent in intents:
                            act = str(intent.get("action") or "").upper()
                            val = float(intent.get("value") or 0.0)
                            if act == "CLOSE" or (act == "TARGET_PCT" and val <= 1e-6):
                                if sym in v2_active_targets:
                                    v2_active_targets.pop(sym, None)
                                    changed = True
                            elif act == "TARGET_PCT" and val > 1e-6:
                                v2_active_targets[sym] = min(val, slot_w) if len(symbols) > 1 else min(val, 1.0)
                                changed = True
                            elif act == "BUY_SHARES" and val > 0:
                                v2_active_targets[sym] = slot_w
                                changed = True
                            elif act == "SELL_SHARES" and val > 0:
                                v2_active_targets.pop(sym, None)
                                changed = True
                    if changed:
                        if len(v2_active_targets) > eff_top_n:
                            trimmed = sorted(v2_active_targets.items(), key=lambda kv: (-kv[1], kv[0]))[:eff_top_n]
                            v2_active_targets = dict(trimmed)
                        total_w = sum(v2_active_targets.values())
                        base_v2 = (
                            _apply_weight_cap(v2_active_targets, eff_max_single_weight)
                            if total_w > 1.0
                            else dict(v2_active_targets)
                        )
                        desired_weights_pct = {
                            s: round(w * 100.0 * regime_scale, 2) for s, w in base_v2.items()
                        }
                        step_reason = f"策略 V2 信号调仓{regime_note}"

            # Apply volatility target & defensive cash-parking overlays on signal days
            if desired_weights_pct is not None and overlay_cfg.any_active():
                desired_weights_pct, vol_note = apply_vol_target_overlay(
                    desired_weights_pct, prepared.feature_panels, dk, overlay_cfg
                )
                if vol_note:
                    step_reason = f"{step_reason}{vol_note}"
                desired_weights_pct, _park_sym, park_rsn = apply_cash_parking_overlay(
                    desired_weights_pct,
                    prepared.feature_panels,
                    prepared.ohlcv_by_symbol,
                    dk,
                    overlay_cfg,
                )
                if park_rsn and not step_reason:
                    step_reason = park_rsn

            # Daily per-position ATR hard-stop & trailing profit lock (runs EVERY bar, even between rebalances!)
            if overlay_cfg.daily_atr_stop_enabled and positions:
                held_snapshot = {
                    s: {
                        "quantity": p.qty,
                        "avg_entry_price": p.avg_cost,
                        "last_buy_date": p.last_entry_date,
                    }
                    for s, p in positions.items()
                    if p.qty > 1e-9
                }
                stops_hit = evaluate_daily_position_stops(
                    held_snapshot,
                    prepared.feature_panels,
                    prepared.ohlcv_by_symbol,
                    bar_lookup,
                    specs,
                    dk,
                    overlay_cfg,
                    fallback_start_date=eval_dates[0],
                )
                if stops_hit:
                    if desired_weights_pct is None:
                        desired_weights_pct = {
                            s_h: round(
                                (p_h.qty * last_known_close.get(s_h, p_h.avg_cost) / max(equity, 1e-9)) * 100.0,
                                2,
                            )
                            for s_h, p_h in positions.items()
                            if p_h.qty > 1e-9
                        }
                    for stop_sym, (_is_hard, stop_rsn) in stops_hit.items():
                        desired_weights_pct[stop_sym] = 0.0
                        overlay_stop_exits += 1
                        step_reason = stop_rsn
                    if overlay_cfg.cash_parking_symbol:
                        desired_weights_pct, _ps, _pr = apply_cash_parking_overlay(
                            desired_weights_pct,
                            prepared.feature_panels,
                            prepared.ohlcv_by_symbol,
                            dk,
                            overlay_cfg,
                        )

            if desired_weights_pct is not None:
                pending_targets = {
                    s: round(w / 100.0, 6)
                    for s, w in desired_weights_pct.items()
                    if w > 0
                }
                pending_reason = step_reason or "策略调仓"

        prev_eval_date = dk

    # ------------------------------------------------------------------
    # Final Metrics & Transparent Plain-Chinese Report
    # ------------------------------------------------------------------
    final_equity = float(equity_curve[-1]["equity"])
    final_bench = float(equity_curve[-1]["benchmark"])
    total_return_pct = ((final_equity / init_cap) - 1.0) * 100.0
    gross_equity = final_equity + total_fees + total_slippage
    gross_return_pct = ((gross_equity / init_cap) - 1.0) * 100.0
    cost_drag_pct = gross_return_pct - total_return_pct
    benchmark_return_pct = ((final_bench / init_cap) - 1.0) * 100.0
    excess_return_pct = total_return_pct - benchmark_return_pct

    eq_arr = np.array([pt["equity"] for pt in equity_curve], dtype=np.float64)
    daily_rets = np.diff(eq_arr) / np.maximum(eq_arr[:-1], 1e-9)
    n_days = max(1, len(daily_rets))
    years = max(n_days / 252.0, 1.0 / 252.0)
    cagr_pct = (((final_equity / init_cap) ** (1.0 / years)) - 1.0) * 100.0 if final_equity > 0 else -100.0

    ann_vol_pct = float(np.std(daily_rets, ddof=1) * math.sqrt(252.0) * 100.0) if n_days > 1 else 0.0
    mean_daily = float(np.mean(daily_rets)) if n_days > 0 else 0.0
    std_daily = float(np.std(daily_rets, ddof=1)) if n_days > 1 else 0.0
    sharpe = (mean_daily / std_daily) * math.sqrt(252.0) if std_daily > 1e-12 else 0.0

    downside = daily_rets[daily_rets < 0]
    downside_std = float(np.std(downside, ddof=1)) if len(downside) > 1 else 0.0
    sortino = (mean_daily / downside_std) * math.sqrt(252.0) if downside_std > 1e-12 else sharpe
    calmar = (cagr_pct / max_dd_pct) if max_dd_pct > 1e-6 else (cagr_pct if cagr_pct > 0 else 0.0)

    wins = [p for p in closed_pnls if p > 0]
    losses = [p for p in closed_pnls if p < 0]
    win_rate_pct = (len(wins) / len(closed_pnls) * 100.0) if closed_pnls else 0.0
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    profit_factor = (gross_win / gross_loss) if gross_loss > 1e-9 else (3.0 if gross_win > 0 else 0.0)

    avg_win_pnl = (gross_win / len(wins)) if wins else 0.0
    avg_loss_pnl = (gross_loss / len(losses)) if losses else 0.0
    payoff_asymmetry_ratio = (
        (avg_win_pnl / avg_loss_pnl)
        if avg_loss_pnl > 1e-9
        else (2.5 if avg_win_pnl > 0 else 0.0)
    )
    pain_sum = float(np.abs(downside).sum()) if len(downside) > 0 else 0.0
    gain_sum = float(daily_rets.sum()) if n_days > 0 else 0.0
    gain_to_pain_ratio = (gain_sum / pain_sum) if pain_sum > 1e-9 else (3.0 if gain_sum > 0 else 0.0)
    if n_days >= 10:
        p95 = float(np.percentile(daily_rets, 95))
        p05 = abs(float(np.percentile(daily_rets, 5)))
        tail_asymmetry_ratio = (p95 / p05) if p05 > 1e-9 else (2.0 if p95 > 0 else 1.0)
    else:
        tail_asymmetry_ratio = 1.0
    active_exposure_pct = (
        (sum(1 for c_cnt in risk_holdings_counts if c_cnt > 0) / len(risk_holdings_counts)) * 100.0
        if risk_holdings_counts
        else 0.0
    )

    avg_equity = float(np.mean(eq_arr)) if len(eq_arr) else init_cap
    annual_turnover_pct = (total_traded_notional / max(avg_equity, 1e-9)) / years * 100.0
    avg_holdings = float(np.mean(holdings_counts)) if holdings_counts else 0.0

    # Symbol contribution breakdown (realized + end unrealized)
    symbol_contribs: List[Dict[str, Any]] = []
    if not lightweight:
        for sym in symbols:
            realized = symbol_realized_pnl.get(sym, 0.0)
            unrealized = 0.0
            if sym in positions:
                pos = positions[sym]
                unrealized = (last_known_close.get(sym, pos.avg_cost) - pos.avg_cost) * pos.qty
            total_sym_pnl = realized + unrealized
            t_cnt = symbol_trade_count.get(sym, 0)
            if t_cnt > 0 or abs(total_sym_pnl) > 0.01:
                symbol_contribs.append(
                    {
                        "symbol": sym,
                        "trades": t_cnt,
                        "realized_pnl": round(realized, 2),
                        "unrealized_pnl": round(unrealized, 2),
                        "total_pnl": round(total_sym_pnl, 2),
                        "return_contrib_pct": round((total_sym_pnl / init_cap) * 100.0, 2),
                    }
                )
        symbol_contribs.sort(key=lambda x: (-x["total_pnl"], x["symbol"]))

    disclosures: List[str] = [
        "严格遵循「收盘出信号、次日开盘成交（NEXT_OPEN）」原则，杜绝当日收盘价偷看未来。",
        "幸存者偏差提示：当前标的池基于现存自选股列表，未包含历史已退市公司，历史收益可能略高于真实可投资环境。",
    ]
    if len(prepared.markets_present) > 1:
        disclosures.append(
            f"跨市场日历说明：组合覆盖 {'/'.join(prepared.markets_present)} 市场，非交易日沿用前收盘估值，仅在标的自身开市日下单（未叠加动态汇率波动）。"
        )
    if compiled_dsl is not None and any(f in _FUNDAMENTAL_FIELDS for f in compiled_dsl.referenced_fields):
        disclosures.append(
            "基本面字段提示：历史回测未将今日快照财务数据倒灌至过去，引用历史基本面字段的标的将按缺值过滤规则安全跳过。"
        )
    if prepared.skipped_symbols:
        disclosures.append(
            f"数据不足已自动跳过 {len(prepared.skipped_symbols)} 只标的（历史 K 线少于最短期要求）。"
        )

    outperform_word = "跑赢" if excess_return_pct >= 0 else "跑输"
    plain_summary = (
        f"在 {eval_dates[0]} 至 {eval_dates[-1]}（共 {len(eval_dates)} 个交易日）内，按 {eff_rebalance} 周期在 {len(symbols)} 只标的中运行「{eff_name}」，"
        f"初始资金 {init_cap:,.0f} 扣除手续费与滑点后期末净值 {final_equity:,.0f}（净收益 {total_return_pct:+.2f}%，"
        f"{outperform_word}基准 {bench_label} {abs(excess_return_pct):.2f}%），最大回撤 -{max_dd_pct:.2f}%，夏普比率 {sharpe:.2f}，"
        f"盈亏不对称比 {min(payoff_asymmetry_ratio, 99.99):.2f}x（择机出击率 {active_exposure_pct:.0f}%）。"
    )
    if len(closed_pnls) == 0 and total_traded_notional <= 0:
        plain_summary += " 本区间未触发任何成交，建议放宽筛选条件或拉长回测区间。"
    elif cost_drag_pct > 2.0:
        plain_summary += f" 注意：交易摩擦成本累计侵蚀了 {cost_drag_pct:.2f}% 收益，可考虑降低调仓频率。"

    metrics = {
        "initial_capital": round(init_cap, 2),
        "final_equity": round(final_equity, 2),
        "total_return_pct": round(total_return_pct, 2),
        "gross_return_pct": round(gross_return_pct, 2),
        "cost_drag_pct": round(cost_drag_pct, 2),
        "benchmark_symbol": bench_label,
        "benchmark_return_pct": round(benchmark_return_pct, 2),
        "excess_return_pct": round(excess_return_pct, 2),
        "cagr_pct": round(cagr_pct, 2),
        "annual_volatility_pct": round(ann_vol_pct, 2),
        "sharpe_ratio": round(sharpe, 3),
        "sortino_ratio": round(sortino, 3),
        "calmar_ratio": round(calmar, 3),
        "max_drawdown_pct": round(max_dd_pct, 2),
        "max_drawdown_duration_days": int(max_dd_days),
        "win_rate_pct": round(win_rate_pct, 2),
        "profit_factor": round(min(profit_factor, 99.99), 2),
        "payoff_asymmetry_ratio": round(min(payoff_asymmetry_ratio, 99.99), 2),
        "gain_to_pain_ratio": round(max(-99.99, min(gain_to_pain_ratio, 99.99)), 2),
        "tail_asymmetry_ratio": round(min(tail_asymmetry_ratio, 99.99), 2),
        "active_exposure_pct": round(active_exposure_pct, 1),
        "trade_count": int(sum(symbol_trade_count.values())),
        "closed_trade_count": int(len(closed_pnls)),
        "rebalance_count": int(len(rebalance_history)),
        "avg_holdings": round(avg_holdings, 2),
        "annual_turnover_pct": round(annual_turnover_pct, 1),
        "total_fees": round(total_fees, 2),
        "total_slippage": round(total_slippage, 2),
    }

    exec_diag = diag.to_dict()
    exec_diag.update(
        {
            "suspended_skips": int(suspended_skips),
            "limit_locked_skips": int(limit_locked_skips),
            "t_plus_one_skips": int(t_plus_one_skips),
            "stop_loss_exits": int(stop_loss_exits + overlay_stop_exits),
            "overlay_stop_exits": int(overlay_stop_exits),
        }
    )

    result: Dict[str, Any] = {
        "name_zh": eff_name,
        "kind": kind_norm,
        "code_hash": code_hash,
        "universe_ref": universe_ref,
        "symbols_evaluated": len(symbols),
        "symbols_skipped": len(prepared.skipped_symbols),
        "markets": list(prepared.markets_present),
        "start_date": eval_dates[0],
        "end_date": eval_dates[-1],
        "trading_days": len(eval_dates),
        "rebalance": eff_rebalance,
        "top_n": eff_top_n,
        "weight_scheme": eff_weight_scheme,
        "params": effective_params,
        "risk_overlay": overlay_cfg.to_dict(),
        "realistic_costs": bool(realistic_costs),
        "metrics": metrics,
        "execution_diagnostics": exec_diag,
        "plain_summary_zh": plain_summary,
        "disclosures_zh": disclosures,
    }

    if not lightweight:
        result["equity_curve"] = equity_curve
        result["monthly_returns"] = _compute_monthly_returns(equity_curve)
        result["symbol_contributions"] = symbol_contribs[:30]
        result["rebalance_history"] = rebalance_history[-60:]
        result["trades"] = trades_log[-200:]
        result["current_holdings"] = [
            {
                "symbol": sym,
                "qty": round(pos.qty, 6),
                "avg_cost": round(pos.avg_cost, 4),
                "last_price": round(last_known_close.get(sym, pos.avg_cost), 4),
                "market_value": round(pos.qty * last_known_close.get(sym, pos.avg_cost), 2),
                "weight_pct": round(
                    (pos.qty * last_known_close.get(sym, pos.avg_cost)) / max(final_equity, 1e-9) * 100.0,
                    2,
                ),
            }
            for sym, pos in sorted(positions.items())
        ]
    return result
