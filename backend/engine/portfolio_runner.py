"""Shared orchestration helpers for Phase 3 Portfolio Backtesting & Strategy Evolution.

Used identically by synchronous FastAPI endpoints (`backend/api/engine.py`) and
asynchronous background jobs (`backend/jobs/runner.py`), guaranteeing a single source
of truth with zero circular imports.
"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import database
from data_gateway.gateway import gateway
from engine.dsl_compiler import compile_strategy_dsl
from engine.evolution import run_strategy_evolution
from engine.portfolio_backtester import prepare_portfolio_data, run_portfolio_backtest
from engine.universe_resolver import resolve_universe
from library.catalog import get_library_item
from models.engine_models import EngineStrategySource, EngineStrategyVersion

logger = logging.getLogger(__name__)


def _parse_json(raw: Optional[str], fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def resolve_strategy_input(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Resolve strategy source code and defaults from version_id, source_id, template_id, or inline source."""
    version_id = payload.get("version_id")
    source_id = payload.get("source_id")
    template_id = str(payload.get("template_id") or "").strip() or None
    inline_code = payload.get("source_code")
    if isinstance(inline_code, Mapping):
        inline_code = json.dumps(dict(inline_code), ensure_ascii=False)
    inline_code_str = str(inline_code or "").strip()
    inline_kind = str(payload.get("kind") or "").strip().lower()

    kind = inline_kind
    source_code = inline_code_str
    name_zh = str(payload.get("name_zh") or "").strip()
    universe_ref = str(payload.get("universe_ref") or "").strip()
    benchmark_symbol = str(payload.get("benchmark_symbol") or "").strip().upper()
    default_params: Dict[str, Any] = {}

    if not source_code and version_id is not None:
        database.ensure_engine_tables()
        db = database.SessionLocal()
        try:
            ver = db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id == int(version_id)).first()
            if ver is None:
                raise ValueError(f"找不到 ID={version_id} 的已固化策略版本。")
            kind = ver.kind
            source_code = ver.source_code_snapshot
            name_zh = name_zh or f"{ver.name_zh} ({ver.version_tag})"
            universe_ref = universe_ref or ver.universe_ref
            benchmark_symbol = benchmark_symbol or ver.benchmark_symbol
            default_params = _parse_json(ver.params_json, {})
        finally:
            db.close()
    elif not source_code and source_id is not None:
        database.ensure_engine_tables()
        db = database.SessionLocal()
        try:
            src = db.query(EngineStrategySource).filter(EngineStrategySource.id == int(source_id)).first()
            if src is None:
                raise ValueError(f"找不到 ID={source_id} 的自定义策略。")
            kind = src.kind
            source_code = src.source_code
            name_zh = name_zh or src.name_zh
            universe_ref = universe_ref or src.universe_ref
            benchmark_symbol = benchmark_symbol or src.benchmark_symbol
            default_params = _parse_json(src.params_json, {})
        finally:
            db.close()
    elif not source_code and template_id:
        tpl = get_library_item("strategy", template_id)
        if tpl is None:
            raise ValueError(f"找不到内置策略模板：{template_id}")
        kind = str(tpl.get("kind") or "strategy_v2")
        source_code = str(tpl.get("source_code") or "")
        name_zh = name_zh or str(tpl.get("name_zh") or template_id)
        universe_ref = universe_ref or str(tpl.get("default_universe") or "group:00｜核心投资池")
        benchmark_symbol = benchmark_symbol or str(tpl.get("benchmark_symbol") or "QQQ")
        for p in tpl.get("params") or []:
            if isinstance(p, Mapping) and p.get("name"):
                default_params[str(p["name"])] = p.get("default")

    if not source_code:
        raise ValueError("请提供策略模板（template_id）、已保存策略（source_id / version_id）或策略源码（source_code）。")

    if not kind:
        stripped = source_code.lstrip()
        kind = "dsl_cross_section" if stripped.startswith("{") else "strategy_v2"

    if kind == "dsl_cross_section":
        compiled = compile_strategy_dsl(source_code)
        name_zh = name_zh or compiled.name_zh
        universe_ref = universe_ref or compiled.universe_ref or "group:00｜核心投资池"
        benchmark_symbol = benchmark_symbol or compiled.benchmark_symbol or "QQQ"
    else:
        name_zh = name_zh or "Python 策略 V2 组合"
        universe_ref = universe_ref or "group:00｜核心投资池"
        benchmark_symbol = benchmark_symbol or "QQQ"

    merged_params = dict(default_params)
    if isinstance(payload.get("params"), Mapping):
        merged_params.update(dict(payload["params"]))

    return {
        "kind": kind,
        "source_code": source_code,
        "name_zh": name_zh,
        "universe_ref": universe_ref,
        "benchmark_symbol": benchmark_symbol,
        "params": merged_params,
        "source_id": int(source_id) if source_id is not None else None,
        "template_id": template_id,
    }


def _fetch_bars_parallel(
    symbols: Sequence[str],
    *,
    period: str = "2y",
    max_workers: int = 8,
) -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {}

    def _one(sym: str) -> Tuple[str, List[Dict[str, Any]]]:
        try:
            bars = gateway.get_bars(sym, period=period, interval="1d") or []
            return sym, bars
        except Exception as exc:
            logger.debug("Portfolio bar fetch skipped for %s: %s", sym, exc)
            return sym, []

    unique_syms = list(dict.fromkeys(str(s).strip().upper() for s in symbols if str(s).strip()))
    if not unique_syms:
        return out
    with ThreadPoolExecutor(max_workers=min(max_workers, len(unique_syms))) as pool:
        futs = [pool.submit(_one, s) for s in unique_syms]
        for fut in as_completed(futs):
            sym, bars = fut.result()
            if bars:
                out[sym] = bars
    return out


def _resolve_and_prepare_data(
    payload: Mapping[str, Any],
    *,
    resolved_universe_ref: str,
    benchmark_symbol: str,
    max_symbols_cap: int = 35,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
):
    period = str(payload.get("period") or "2y").strip().lower()
    if period not in ("6mo", "1y", "2y", "3y", "5y"):
        period = "2y"

    custom_symbols = payload.get("custom_symbols") or payload.get("symbols")
    if isinstance(custom_symbols, str):
        custom_symbols = [s.strip() for s in custom_symbols.replace(";", ",").split(",") if s.strip()]
    max_syms = max(1, min(int(payload.get("max_symbols") or max_symbols_cap), max_symbols_cap))

    bars_override = payload.get("bars_by_symbol")
    bench_override = payload.get("benchmark_bars")

    if isinstance(bars_override, Mapping) and bars_override:
        bars_map = {str(k).strip().upper(): list(v) for k, v in bars_override.items() if v}
        bench_bars = list(bench_override) if isinstance(bench_override, Sequence) else bars_map.get(benchmark_symbol)
        universe_label = str(payload.get("universe_label_zh") or f"自定义数据池 ({len(bars_map)} 只)")
    else:
        uni = resolve_universe(
            resolved_universe_ref,
            custom_symbols=custom_symbols if isinstance(custom_symbols, list) else None,
            max_symbols=max_syms,
        )
        universe_label = str(uni.get("label_zh") or resolved_universe_ref)
        target_syms = list(uni.get("symbols") or [])
        if not target_syms:
            raise ValueError(f"标的池「{universe_label}」中没有可用标的。")
        if progress_cb is not None:
            progress_cb(0, max(2, len(target_syms)), "FETCHING_MARKET_DATA")
        if cancel_check is not None and cancel_check():
            raise InterruptedError("JOB_CANCELLED")
        fetch_list = list(target_syms)
        if benchmark_symbol and benchmark_symbol not in fetch_list:
            fetch_list.append(benchmark_symbol)
        fetched = _fetch_bars_parallel(fetch_list, period=period)
        bench_bars = fetched.get(benchmark_symbol)
        bars_map = {s: fetched[s] for s in target_syms if s in fetched}

    if not bars_map:
        raise ValueError("未能获取到有效历史日线行情，请稍后重试或切换其他标的池。")

    prepared = prepare_portfolio_data(
        bars_map,
        benchmark_symbol=benchmark_symbol,
        benchmark_bars=bench_bars,
        min_bars_per_symbol=int(payload.get("min_bars_per_symbol") or 30),
    )
    return prepared, universe_label


def execute_portfolio_backtest_request(
    payload: Mapping[str, Any],
    *,
    max_symbols_cap: int = 35,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """Resolve inputs, fetch data, and execute a multi-symbol portfolio backtest."""
    strat = resolve_strategy_input(payload)
    prepared, universe_label = _resolve_and_prepare_data(
        payload,
        resolved_universe_ref=strat["universe_ref"],
        benchmark_symbol=strat["benchmark_symbol"],
        max_symbols_cap=max_symbols_cap,
        progress_cb=progress_cb,
        cancel_check=cancel_check,
    )
    if progress_cb is not None:
        progress_cb(1, 3, "SIMULATING_PORTFOLIO")

    res = run_portfolio_backtest(
        kind=strat["kind"],
        source_code=strat["source_code"],
        prepared=prepared,
        name_zh=strat["name_zh"],
        universe_ref=strat["universe_ref"],
        params=strat["params"],
        initial_capital=float(payload.get("initial_capital") or 100000.0),
        rebalance=payload.get("rebalance"),
        top_n=int(payload["top_n"]) if payload.get("top_n") is not None else None,
        weight_scheme=payload.get("weight_scheme"),
        max_single_weight=float(payload.get("max_single_weight") or 0.35),
        realistic_costs=bool(payload.get("realistic_costs", True)),
        cost_multiplier=float(payload.get("cost_multiplier") or 1.0),
        stop_loss_pct=float(payload["stop_loss_pct"]) if payload.get("stop_loss_pct") else None,
        start_date=payload.get("start_date"),
        end_date=payload.get("end_date"),
        warmup_bars=int(payload.get("warmup_bars") or 30),
        cancel_check=cancel_check,
    )
    res["universe_label_zh"] = universe_label
    if progress_cb is not None:
        progress_cb(3, 3, "COMPLETED")
    return res


def execute_evolution_request(
    payload: Mapping[str, Any],
    *,
    max_symbols_cap: int = 35,
    max_trials_cap: int = 48,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """Resolve inputs, fetch data, and run three-stage IS/OOS/Blind Holdout parameter evolution."""
    strat = resolve_strategy_input(payload)
    prepared, universe_label = _resolve_and_prepare_data(
        payload,
        resolved_universe_ref=strat["universe_ref"],
        benchmark_symbol=strat["benchmark_symbol"],
        max_symbols_cap=max_symbols_cap,
        progress_cb=progress_cb,
        cancel_check=cancel_check,
    )
    requested_trials = int(payload.get("max_trials") or 16)
    res = run_strategy_evolution(
        kind=strat["kind"],
        source_code=strat["source_code"],
        prepared=prepared,
        name_zh=strat["name_zh"],
        universe_ref=strat["universe_ref"],
        base_params=strat["params"],
        param_space=payload.get("param_space") if isinstance(payload.get("param_space"), Mapping) else None,
        search_method=str(payload.get("search_method") or "adaptive_refine"),
        max_trials=min(requested_trials, max_trials_cap),
        initial_capital=float(payload.get("initial_capital") or 100000.0),
        max_single_weight=float(payload.get("max_single_weight") or 0.35),
        realistic_costs=bool(payload.get("realistic_costs", True)),
        cost_multiplier=float(payload.get("cost_multiplier") or 1.0),
        stop_loss_pct=float(payload["stop_loss_pct"]) if payload.get("stop_loss_pct") else None,
        warmup_bars=int(payload.get("warmup_bars") or 30),
        holdout_top_k=int(payload.get("holdout_top_k") or 3),
        progress_cb=progress_cb,
        cancel_check=cancel_check,
    )
    res["universe_label_zh"] = universe_label
    return res
