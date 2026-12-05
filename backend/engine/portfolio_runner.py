"""Shared orchestration helpers for Phase 3 Portfolio Backtesting & Strategy Evolution.

Used identically by synchronous FastAPI endpoints (`backend/api/engine.py`) and
asynchronous background jobs (`backend/jobs/runner.py`), guaranteeing a single source
of truth with zero circular imports.
"""

from __future__ import annotations

import json
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple

import database
from backtest.runtime_health import ensure_backtest_runtime
from data_gateway.gateway import gateway
from engine.dsl_compiler import compile_strategy_dsl
from engine.evolution import run_strategy_evolution
from engine.portfolio_backtester import prepare_portfolio_data, run_portfolio_backtest
from engine.universe_resolver import resolve_universe
from library.catalog import get_library_item
from models.engine_models import EngineStrategySource, EngineStrategyVersion

logger = logging.getLogger(__name__)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _runtime_evidence(health: Mapping[str, Any]) -> Dict[str, Any]:
    return {
        key: health.get(key)
        for key in ("status", "checked_at_utc", "python_version", "dependencies")
    }


def _portfolio_factor_availability(
    prepared: Any,
    source_code: str,
    *,
    data_as_of: Optional[str],
) -> List[Dict[str, Any]]:
    from backtest.factor_availability import (
        build_panel_factor_availability,
        build_strategy_factor_availability,
        referenced_factor_ids,
    )

    all_bars = [
        bar
        for bars in (getattr(prepared, "bar_dicts_by_symbol", {}) or {}).values()
        for bar in (bars or [])
    ]
    items = build_strategy_factor_availability(
        "__portfolio__",
        all_bars,
        data_as_of=data_as_of,
    )
    factor_ids = referenced_factor_ids(source_code)
    if factor_ids:
        items.extend(
            build_panel_factor_availability(
                getattr(prepared, "feature_panels", {}) or {},
                factor_ids,
                all_dates=getattr(prepared, "all_dates", []) or [],
                data_as_of=data_as_of,
            )
        )
    deduped: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for item in items:
        fid = str(item.get("factor_id") or "")
        if fid and fid not in seen:
            seen.add(fid)
            deduped.append(item)
    return deduped


def _attach_portfolio_identity(
    res: Dict[str, Any],
    *,
    runtime_health: Mapping[str, Any],
    data_as_of: Optional[str],
    dataset_fingerprint: str,
    caller_supplied_market_data: bool = False,
) -> Dict[str, Any]:
    result_id = f"pbt_{uuid.uuid4().hex[:16]}"
    res["result_id"] = result_id
    execution_stage = "SIMULATED_BACKTEST" if caller_supplied_market_data else "HISTORICAL_BACKTEST"
    res["execution_stage"] = execution_stage
    res["data_as_of"] = data_as_of
    res["runtime"] = _runtime_evidence(runtime_health)
    res["data_contract"] = {
        "input_sha256": dataset_fingerprint,
        "data_as_of": data_as_of,
        "execution_rule": "NEXT_OPEN",
        "historical_only": not caller_supplied_market_data,
        "synthetic_results": caller_supplied_market_data,
        "data_origin": "CALLER_SUPPLIED" if caller_supplied_market_data else "MARKET_DATA_GATEWAY",
        "simulation_only": caller_supplied_market_data,
        "costs_applied": bool(res.get("realistic_costs", True)),
        "symbols_evaluated": int(res.get("symbols_evaluated") or 0),
        "symbols_skipped": int(res.get("symbols_skipped") or 0),
    }
    res["workflow"] = {
        "result_id": result_id,
        "completed_stage": execution_stage,
        "next_stage": "NONE" if caller_supplied_market_data else "OUT_OF_SAMPLE_VALIDATION",
        "next_stage_allowed": (
            False
            if caller_supplied_market_data
            else bool((res.get("equity_curve") or []) and (res.get("trades") or []))
        ),
        "reason_zh": (
            "调用方自造行情仅用于模拟推演，已明确标记为模拟结果，不能晋级为历史验证或样本外验证。"
            if caller_supplied_market_data
            else (
                "历史回测已产生真实净值与成交，可继续执行独立样本外验证。"
                if res.get("trades")
                else "本次回测没有成交样本，不能把下一步伪装成已通过；可调整策略或延长区间后重跑。"
            )
        ),
        "completed_at": _utc_now_iso(),
    }
    return res


def _attach_evolution_identity(
    res: Dict[str, Any],
    *,
    runtime_health: Mapping[str, Any],
    data_as_of: Optional[str],
    dataset_fingerprint: str,
    caller_supplied_market_data: bool = False,
) -> Dict[str, Any]:
    result_id = f"evo_{uuid.uuid4().hex[:16]}"
    verdict = str(res.get("verdict") or "REJECT").upper()
    windows = res.get("windows") if isinstance(res.get("windows"), Mapping) else {}
    is_win = windows.get("in_sample") if isinstance(windows, Mapping) else None
    oos_win = windows.get("out_of_sample") if isinstance(windows, Mapping) else None
    windows_valid = bool(
        isinstance(is_win, Mapping)
        and isinstance(oos_win, Mapping)
        and is_win.get("end")
        and oos_win.get("start")
        and str(is_win["end"]) < str(oos_win["start"])
    )
    has_holdout = bool((res.get("champion") or {}).get("holdout_metrics"))
    allowed = (
        verdict != "REJECT"
        and windows_valid
        and has_holdout
        and not caller_supplied_market_data
    )
    if caller_supplied_market_data:
        reason = "调用方自造行情仅用于模拟参数搜索，不能晋级为真实样本外验证或模拟运行。"
    elif verdict == "REJECT":
        reason = "样本外验证结论为不通过，禁止进入模拟运行。"
    elif not windows_valid:
        reason = "训练区间与样本外区间没有形成有效的先后隔离，禁止进入模拟运行。"
    elif not has_holdout:
        reason = "盲测保留区缺少真实结果，禁止进入模拟运行。"
    else:
        reason = "样本内外窗口已隔离且盲测结果已产出，可进入独立模拟运行任务。"
    res["result_id"] = result_id
    execution_stage = (
        "SIMULATED_EVOLUTION" if caller_supplied_market_data else "OUT_OF_SAMPLE_VALIDATION"
    )
    res["execution_stage"] = execution_stage
    res["data_as_of"] = data_as_of
    res["runtime"] = _runtime_evidence(runtime_health)
    res["data_contract"] = {
        "input_sha256": dataset_fingerprint,
        "data_as_of": data_as_of,
        "execution_rule": "NEXT_OPEN",
        "historical_only": not caller_supplied_market_data,
        "synthetic_results": caller_supplied_market_data,
        "data_origin": "CALLER_SUPPLIED" if caller_supplied_market_data else "MARKET_DATA_GATEWAY",
        "simulation_only": caller_supplied_market_data,
        "windows_non_overlapping": windows_valid,
        "blind_holdout_available": has_holdout,
    }
    res["workflow"] = {
        "result_id": result_id,
        "completed_stage": execution_stage,
        "next_stage": "NONE" if caller_supplied_market_data else "SIMULATION",
        "next_stage_allowed": allowed,
        "reason_zh": reason,
        "completed_at": _utc_now_iso(),
    }
    return res


def _parse_json(raw: Optional[str], fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


_MARKET_DATA_OVERRIDE_FIELDS: Tuple[str, ...] = (
    "bars_by_symbol",
    "benchmark_bars",
    "bars_override",
    "benchmark_bars_override",
    "market_bars",
    "pit_fundamentals_by_symbol",
)


def _caller_supplied_market_data(payload: Mapping[str, Any]) -> bool:
    return any(key in payload and payload.get(key) is not None for key in _MARKET_DATA_OVERRIDE_FIELDS)


def _reject_public_market_data_override(
    payload: Mapping[str, Any],
    *,
    public_only: bool,
) -> None:
    """Fail closed before any public computation accepts caller-supplied market bars."""
    if not public_only:
        return
    fields = [
        key
        for key in _MARKET_DATA_OVERRIDE_FIELDS
        if key in payload and payload.get(key) is not None
    ]
    if fields:
        raise ValueError(
            "公开引擎调用禁止传入调用方行情覆盖（"
            + "、".join(fields)
            + "）；仅特权管理员可用于模拟推演。"
        )


def _bar_metadata_summary(bars: Any, *, fallback_source: str) -> Dict[str, str]:
    if not bars:
        return {
            "source": fallback_source,
            "adjustment": "unknown",
            "interval": "1d",
            "volume_unit": "unknown",
        }
    first = bars[0] if isinstance(bars, Sequence) and not isinstance(bars, (str, bytes)) else {}
    if not isinstance(first, Mapping):
        first = {}
    return {
        "source": str(
            first.get("source")
            or first.get("source_id")
            or first.get("data_source")
            or fallback_source
        ),
        "adjustment": str(
            first.get("adjustment")
            or first.get("adjustment_mode")
            or first.get("adj_type")
            or "unknown"
        ),
        "interval": str(first.get("interval") or first.get("timeframe") or "1d"),
        "volume_unit": str(
            first.get("volume_unit")
            or first.get("volume_unit_source")
            or first.get("volume_units")
            or "unknown"
        ),
    }


def _metadata_for_bars_map(
    bars_map: Mapping[str, Sequence[Mapping[str, Any]]],
    *,
    fallback_source: str,
) -> Dict[str, Dict[str, str]]:
    return {
        str(sym).strip().upper(): _bar_metadata_summary(
            bars,
            fallback_source=fallback_source,
        )
        for sym, bars in bars_map.items()
    }


class StrategyAccessError(ValueError):
    """A strategy artifact exists but is not published to the current caller."""


def resolve_strategy_input(
    payload: Mapping[str, Any],
    *,
    public_only: bool = False,
) -> Dict[str, Any]:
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
            q = db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id == int(version_id))
            if public_only:
                q = q.filter(EngineStrategyVersion.visibility == "PUBLIC")
            ver = q.first()
            if ver is None:
                if public_only:
                    raise StrategyAccessError(f"找不到 ID={version_id} 的已公开策略版本。")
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
            q = db.query(EngineStrategySource).filter(EngineStrategySource.id == int(source_id))
            if public_only:
                q = q.filter(EngineStrategySource.visibility == "PUBLIC")
            src = q.first()
            if src is None:
                if public_only:
                    raise StrategyAccessError(f"找不到 ID={source_id} 的已公开策略。")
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
        universe_ref = universe_ref or str(tpl.get("default_universe") or "watchlist:all")
        benchmark_symbol = benchmark_symbol or str(tpl.get("benchmark_symbol") or "QQQ")
        for p in tpl.get("params") or []:
            if isinstance(p, Mapping) and p.get("name"):
                default_params[str(p["name"])] = p.get("default")

    if not source_code:
        raise ValueError("请提供策略模板（template_id）、已保存策略（source_id / version_id）或策略源码（source_code）。")

    if not kind:
        stripped = source_code.lstrip()
        if stripped.startswith("{"):
            try:
                parsed_kind_probe = json.loads(stripped)
                if isinstance(parsed_kind_probe, Mapping) and parsed_kind_probe.get("adapter_id"):
                    kind = "builtin_portfolio"
                else:
                    kind = "dsl_cross_section"
            except Exception:
                kind = "dsl_cross_section"
        else:
            kind = "strategy_v2"

    if kind == "dsl_cross_section":
        compiled = compile_strategy_dsl(source_code)
        name_zh = name_zh or compiled.name_zh
        universe_ref = universe_ref or compiled.universe_ref or "watchlist:all"
        benchmark_symbol = benchmark_symbol or compiled.benchmark_symbol or "QQQ"
    elif kind == "builtin_portfolio":
        from engine.builtin_portfolio_adapters import compile_builtin_portfolio_spec

        compiled_b = compile_builtin_portfolio_spec(source_code)
        name_zh = name_zh or compiled_b.name_zh
        universe_ref = universe_ref or compiled_b.universe_ref or "pool:US"
        benchmark_symbol = benchmark_symbol or compiled_b.benchmark_symbol or "QQQ"
    else:
        name_zh = name_zh or "Python 策略 V2 组合"
        universe_ref = universe_ref or "watchlist:all"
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
    public_only: bool = False,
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
        target_syms, _norm_ref, universe_label, _name_map = resolve_universe(
            universe_ref=resolved_universe_ref,
            custom_symbols=custom_symbols if isinstance(custom_symbols, list) else None,
            max_symbols=max_syms,
            public_only=public_only,
        )
        if not target_syms:
            raise ValueError(f"标的池「{universe_label}」中没有可用标的。")
        if progress_cb is not None:
            progress_cb(0, max(2, len(target_syms)), "FETCHING_MARKET_DATA")
        if cancel_check is not None and cancel_check():
            raise InterruptedError("JOB_CANCELLED")
        fetch_list = list(target_syms)
        extra_syms = list(payload.get("_extra_overlay_symbols") or [])
        for ex_s in extra_syms:
            if ex_s and ex_s not in fetch_list:
                fetch_list.append(ex_s)
        if benchmark_symbol and benchmark_symbol not in fetch_list:
            fetch_list.append(benchmark_symbol)
        fetched = _fetch_bars_parallel(fetch_list, period=period)
        bench_bars = fetched.get(benchmark_symbol)
        bars_map = {s: fetched[s] for s in list(target_syms) + extra_syms if s in fetched}

    if not bars_map:
        raise ValueError("未能获取到有效历史日线行情，请稍后重试或切换其他标的池。")

    prepared = prepare_portfolio_data(
        bars_map,
        benchmark_symbol=benchmark_symbol,
        benchmark_bars=bench_bars,
        min_bars_per_symbol=int(payload.get("min_bars_per_symbol") or 30),
    )
    return prepared, universe_label, bars_map, bench_bars


def execute_portfolio_backtest_request(
    payload: Mapping[str, Any],
    *,
    max_symbols_cap: int = 35,
    public_only: bool = False,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """Resolve inputs, fetch data, and execute a multi-symbol portfolio backtest with 2x cost stress comparison."""
    _reject_public_market_data_override(payload, public_only=public_only)
    runtime_health = ensure_backtest_runtime()
    from engine.factors.analyzer import compute_dataset_fingerprint, record_research_trial
    from engine.risk_overlay import overlay_extra_symbols, parse_risk_overlay_config

    strat = resolve_strategy_input(payload, public_only=public_only)
    overlay_raw: Dict[str, Any] = {}
    try:
        src_obj = json.loads(strat["source_code"] or "{}")
        if isinstance(src_obj, Mapping):
            if isinstance(src_obj.get("risk_overlay"), Mapping):
                overlay_raw["risk_overlay"] = dict(src_obj["risk_overlay"])
            if src_obj.get("cash_parking_symbol"):
                overlay_raw["cash_parking_symbol"] = src_obj["cash_parking_symbol"]
    except Exception:
        pass
    if isinstance(payload.get("risk_overlay"), Mapping):
        overlay_raw["risk_overlay"] = {
            **(overlay_raw.get("risk_overlay") or {}),
            **dict(payload["risk_overlay"]),
        }
    extra_overlay_syms = overlay_extra_symbols(parse_risk_overlay_config(overlay_raw, legacy_shadow_default=False))
    enriched_payload = dict(payload)
    if extra_overlay_syms:
        enriched_payload["_extra_overlay_symbols"] = extra_overlay_syms

    prepared, universe_label, bars_map, bench_bars = _resolve_and_prepare_data(
        enriched_payload,
        resolved_universe_ref=strat["universe_ref"],
        benchmark_symbol=strat["benchmark_symbol"],
        max_symbols_cap=max_symbols_cap,
        public_only=public_only,
        progress_cb=progress_cb,
        cancel_check=cancel_check,
    )
    if progress_cb is not None:
        progress_cb(1, 3, "SIMULATING_PORTFOLIO")

    base_cost_mult = float(payload.get("cost_multiplier") or 1.0)
    init_cap = float(payload.get("initial_capital") or 100000.0)
    max_sw = float(payload.get("max_single_weight") or 0.35)
    stop_pct = float(payload["stop_loss_pct"]) if payload.get("stop_loss_pct") else None
    risk_overlay_arg = payload.get("risk_overlay") if isinstance(payload.get("risk_overlay"), Mapping) else None
    warm = int(payload.get("warmup_bars") or 30)
    reb = payload.get("rebalance")
    top_n_val = int(payload["top_n"]) if payload.get("top_n") is not None else None
    ws = payload.get("weight_scheme")
    caller_supplied_market_data = _caller_supplied_market_data(payload)
    market_metadata = _metadata_for_bars_map(
        bars_map,
        fallback_source="caller_supplied" if caller_supplied_market_data else "unknown",
    )
    benchmark_metadata = _bar_metadata_summary(
        bench_bars,
        fallback_source="caller_supplied" if caller_supplied_market_data else "unknown",
    )
    ds_fp = compute_dataset_fingerprint(
        strat["universe_ref"],
        sorted(prepared.ohlcv_by_symbol.keys()),
        prepared.all_dates,
        bars_by_symbol=prepared.ohlcv_by_symbol,
        benchmark_symbol=strat["benchmark_symbol"],
        benchmark_bars=prepared.benchmark_df,
        market_metadata=market_metadata,
        benchmark_metadata=benchmark_metadata,
        timeframe="1d",
    )

    try:
        res = run_portfolio_backtest(
            kind=strat["kind"],
            source_code=strat["source_code"],
            prepared=prepared,
            name_zh=strat["name_zh"],
            universe_ref=strat["universe_ref"],
            params=strat["params"],
            initial_capital=init_cap,
            rebalance=reb,
            top_n=top_n_val,
            weight_scheme=ws,
            max_single_weight=max_sw,
            realistic_costs=bool(payload.get("realistic_costs", True)),
            cost_multiplier=base_cost_mult,
            stop_loss_pct=stop_pct,
            risk_overlay=risk_overlay_arg,
            start_date=payload.get("start_date"),
            end_date=payload.get("end_date"),
            warmup_bars=warm,
            cancel_check=cancel_check,
        )

        if bool(payload.get("include_cost_stress", True)):
            stress_mult = max(2.0, base_cost_mult * 2.0)
            res_2x = run_portfolio_backtest(
                kind=strat["kind"],
                source_code=strat["source_code"],
                prepared=prepared,
                name_zh=f"{strat['name_zh']} (2x成本压力)",
                universe_ref=strat["universe_ref"],
                params=strat["params"],
                initial_capital=init_cap,
                rebalance=reb,
                top_n=top_n_val,
                weight_scheme=ws,
                max_single_weight=max_sw,
                realistic_costs=True,
                cost_multiplier=stress_mult,
                stop_loss_pct=stop_pct,
                risk_overlay=risk_overlay_arg,
                start_date=payload.get("start_date"),
                end_date=payload.get("end_date"),
                warmup_bars=warm,
                cancel_check=cancel_check,
                lightweight=True,
            )
            m1 = res["metrics"]
            m2 = res_2x["metrics"]
            r1 = float(m1.get("total_return_pct") or 0.0)
            r2 = float(m2.get("total_return_pct") or 0.0)
            sh1 = float(m1.get("sharpe_ratio") or 0.0)
            sh2 = float(m2.get("sharpe_ratio") or 0.0)
            survives = bool(r2 > 0.0 or (r1 > 0.0 and r2 > -2.0))
            res["cost_stress_2x"] = {
                "base_cost_multiplier": base_cost_mult,
                "stress_cost_multiplier": stress_mult,
                "net_return_1x_pct": round(r1, 2),
                "net_return_2x_pct": round(r2, 2),
                "return_erosion_pct": round(r1 - r2, 2),
                "sharpe_1x": round(sh1, 3),
                "sharpe_2x": round(sh2, 3),
                "cost_drag_1x_pct": round(float(m1.get("cost_drag_pct") or 0.0), 2),
                "cost_drag_2x_pct": round(float(m2.get("cost_drag_pct") or 0.0), 2),
                "survives_2x_cost": survives,
                "summary_plain_zh": (
                    f"双倍交易成本压力对比：1倍标准成本净收益 {r1:+.2f}%（夏普 {sh1:.2f}）→ 2倍摩擦下净收益 {r2:+.2f}%（夏普 {sh2:.2f}），"
                    + ("成本翻倍后依然稳健。" if survives else "成本翻倍后转亏或大幅缩水，需警惕高频换手与滑点吞噬。")
                ),
            }
    except InterruptedError:
        if not public_only and not caller_supplied_market_data:
            record_research_trial(
                run_kind="PORTFOLIO_BACKTEST",
                name_zh=strat["name_zh"],
                kind=strat["kind"],
                universe_ref=strat["universe_ref"],
                dataset_fingerprint=ds_fp,
                cost_multiplier=base_cost_mult,
                status="CANCELLED",
                summary_zh="组合回测被取消（未生成可晋级报告）。",
            )
        raise

    res["universe_label_zh"] = universe_label
    trial_rec = (
        {"experiment_uid": None}
        if public_only or caller_supplied_market_data
        else record_research_trial(
            run_kind="PORTFOLIO_BACKTEST",
            name_zh=strat["name_zh"],
            kind=strat["kind"],
            code_hash=res.get("code_hash"),
            universe_ref=strat["universe_ref"],
            dataset_fingerprint=ds_fp,
            cost_multiplier=base_cost_mult,
            status="SUCCEEDED",
            summary_zh=res.get("plain_summary_zh"),
            metrics={
                "total_return_pct": res["metrics"].get("total_return_pct"),
                "sharpe_ratio": res["metrics"].get("sharpe_ratio"),
                "max_drawdown_pct": res["metrics"].get("max_drawdown_pct"),
                "net_return_2x_pct": res.get("cost_stress_2x", {}).get("net_return_2x_pct"),
            },
        )
    )
    res["trial_uid"] = trial_rec.get("experiment_uid")
    data_as_of = str(prepared.all_dates[-1]) if prepared.all_dates else None
    res["factor_availability"] = _portfolio_factor_availability(
        prepared,
        str(strat.get("source_code") or ""),
        data_as_of=data_as_of,
    )
    _attach_portfolio_identity(
        res,
        runtime_health=runtime_health,
        data_as_of=data_as_of,
        dataset_fingerprint=ds_fp,
        caller_supplied_market_data=caller_supplied_market_data,
    )
    if caller_supplied_market_data:
        res["plain_summary_zh"] = (
            "【模拟结果】本次使用调用方自供行情，仅用于模拟推演。"
            + str(res.get("plain_summary_zh") or "")
        )
        res["disclosures_zh"] = [
            "调用方自供行情不是网关历史行情，结果不得作为真实历史回测或实盘依据。",
            *list(res.get("disclosures_zh") or []),
        ]
    if progress_cb is not None:
        progress_cb(3, 3, "COMPLETED")
    return res


def execute_evolution_request(
    payload: Mapping[str, Any],
    *,
    max_symbols_cap: int = 35,
    max_trials_cap: int = 48,
    public_only: bool = False,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """Resolve inputs, fetch data, and run three-stage IS/OOS/Blind Holdout parameter evolution."""
    _reject_public_market_data_override(payload, public_only=public_only)
    runtime_health = ensure_backtest_runtime()
    strat = resolve_strategy_input(payload, public_only=public_only)
    prepared, universe_label, bars_map, bench_bars = _resolve_and_prepare_data(
        payload,
        resolved_universe_ref=strat["universe_ref"],
        benchmark_symbol=strat["benchmark_symbol"],
        max_symbols_cap=max_symbols_cap,
        public_only=public_only,
        progress_cb=progress_cb,
        cancel_check=cancel_check,
    )
    caller_supplied_market_data = _caller_supplied_market_data(payload)
    market_metadata = _metadata_for_bars_map(
        bars_map,
        fallback_source="caller_supplied" if caller_supplied_market_data else "unknown",
    )
    benchmark_metadata = _bar_metadata_summary(
        bench_bars,
        fallback_source="caller_supplied" if caller_supplied_market_data else "unknown",
    )
    from engine.factors.analyzer import FingerprintDateAxis, compute_dataset_fingerprint

    prepared.all_dates = FingerprintDateAxis(
        prepared.all_dates,
        {
            "bars_by_symbol": prepared.ohlcv_by_symbol,
            "benchmark_symbol": strat["benchmark_symbol"],
            "benchmark_bars": prepared.benchmark_df,
            "market_metadata": market_metadata,
            "benchmark_metadata": benchmark_metadata,
            "timeframe": "1d",
        },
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
        public_only=public_only or caller_supplied_market_data,
    )
    res["universe_label_zh"] = universe_label
    dataset_fp = compute_dataset_fingerprint(
        strat["universe_ref"],
        sorted(prepared.ohlcv_by_symbol.keys()),
        prepared.all_dates,
        bars_by_symbol=prepared.ohlcv_by_symbol,
        benchmark_symbol=strat["benchmark_symbol"],
        benchmark_bars=prepared.benchmark_df,
        market_metadata=market_metadata,
        benchmark_metadata=benchmark_metadata,
        timeframe="1d",
    )
    data_as_of = str(prepared.all_dates[-1]) if prepared.all_dates else None
    res["factor_availability"] = _portfolio_factor_availability(
        prepared,
        str(strat.get("source_code") or ""),
        data_as_of=data_as_of,
    )
    _attach_evolution_identity(
        res,
        runtime_health=runtime_health,
        data_as_of=data_as_of,
        dataset_fingerprint=dataset_fp,
        caller_supplied_market_data=caller_supplied_market_data,
    )
    if caller_supplied_market_data:
        res["verdict_summary_zh"] = (
            "【模拟参数搜索】"
            + str(res.get("verdict_summary_zh") or "")
        )
        res["disclosures_zh"] = [
            "调用方自供行情仅用于模拟参数搜索，不构成真实历史样本外验证。",
        ]
    return res
