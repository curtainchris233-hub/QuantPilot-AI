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
from engine.evidence_provenance import (
    build_strategy_evidence_envelope,
    compute_prepared_dataset_fingerprint,
)
from engine.evolution import run_strategy_evolution
from engine.portfolio_backtester import prepare_portfolio_data, run_portfolio_backtest
from engine.universe_scope import (
    SCOPE_MODE_FULL,
    SCOPE_MODE_LIMITED,
    resolve_universe_scope,
    scope_declaration_from_spec,
)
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


def _market_data_source(payload: Mapping[str, Any]) -> str:
    return (
        "CLIENT_OVERRIDE"
        if bool(payload.get("bars_by_symbol")) or bool(payload.get("benchmark_bars"))
        else "SERVER_MARKET_DATA"
    )


def _attach_portfolio_identity(
    res: Dict[str, Any],
    *,
    runtime_health: Mapping[str, Any],
    data_as_of: Optional[str],
    dataset_fingerprint: str,
) -> Dict[str, Any]:
    result_id = f"pbt_{uuid.uuid4().hex[:16]}"
    res["result_id"] = result_id
    res["execution_stage"] = "HISTORICAL_BACKTEST"
    res["data_as_of"] = data_as_of
    res["runtime"] = _runtime_evidence(runtime_health)
    res["data_contract"] = {
        "input_sha256": dataset_fingerprint,
        "data_as_of": data_as_of,
        "execution_rule": "NEXT_OPEN",
        "historical_only": True,
        "synthetic_results": False,
        "costs_applied": bool(res.get("realistic_costs", True)),
        "symbols_evaluated": int(res.get("symbols_evaluated") or 0),
        "symbols_skipped": int(res.get("symbols_skipped") or 0),
    }
    res["workflow"] = {
        "result_id": result_id,
        "completed_stage": "HISTORICAL_BACKTEST",
        "next_stage": "OUT_OF_SAMPLE_VALIDATION",
        "next_stage_allowed": bool((res.get("equity_curve") or []) and (res.get("trades") or [])),
        "reason_zh": (
            "历史回测已产生真实净值与成交，可继续执行独立样本外验证。"
            if res.get("trades")
            else "本次回测没有成交样本，不能把下一步伪装成已通过；可调整策略或延长区间后重跑。"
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
    allowed = verdict != "REJECT" and windows_valid and has_holdout
    if verdict == "REJECT":
        reason = "样本外验证结论为不通过，禁止进入模拟运行。"
    elif not windows_valid:
        reason = "训练区间与样本外区间没有形成有效的先后隔离，禁止进入模拟运行。"
    elif not has_holdout:
        reason = "盲测保留区缺少真实结果，禁止进入模拟运行。"
    else:
        reason = "样本内外窗口已隔离且盲测结果已产出，可进入独立模拟运行任务。"
    res["result_id"] = result_id
    res["execution_stage"] = "OUT_OF_SAMPLE_VALIDATION"
    res["data_as_of"] = data_as_of
    res["runtime"] = _runtime_evidence(runtime_health)
    res["data_contract"] = {
        "input_sha256": dataset_fingerprint,
        "data_as_of": data_as_of,
        "execution_rule": "NEXT_OPEN",
        "historical_only": True,
        "synthetic_results": False,
        "windows_non_overlapping": windows_valid,
        "blind_holdout_available": has_holdout,
    }
    res["workflow"] = {
        "result_id": result_id,
        "completed_stage": "OUT_OF_SAMPLE_VALIDATION",
        "next_stage": "SIMULATION",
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
        universe_ref = universe_ref or compiled.universe_ref or "group:00｜核心投资池"
        benchmark_symbol = benchmark_symbol or compiled.benchmark_symbol or "QQQ"
    elif kind == "builtin_portfolio":
        from engine.builtin_portfolio_adapters import compile_builtin_portfolio_spec

        compiled_b = compile_builtin_portfolio_spec(source_code)
        name_zh = name_zh or compiled_b.name_zh
        universe_ref = universe_ref or compiled_b.universe_ref or "pool:US"
        benchmark_symbol = benchmark_symbol or compiled_b.benchmark_symbol or "QQQ"
    else:
        name_zh = name_zh or "Python 策略 V2 组合"
        universe_ref = universe_ref or "group:00｜核心投资池"
        benchmark_symbol = benchmark_symbol or "QQQ"

    merged_params = dict(default_params)
    if isinstance(payload.get("params"), Mapping):
        merged_params.update(dict(payload["params"]))

    interval = str(payload.get("interval") or "1d").strip().lower()
    if interval in ("1h", "60m"):
        interval = "60m"
    scope_mode: Optional[str] = None
    scope_limit: Optional[int] = None
    if kind == "dsl_cross_section":
        # The rule itself declares the scope, so screening / backtesting / alerting /
        # virtual paper runs cannot silently compute over different symbol sets.
        scope_mode = compiled.scope_mode
        scope_limit = compiled.scope_limit
    return {
        "kind": kind,
        "source_code": source_code,
        "name_zh": name_zh,
        "universe_ref": universe_ref,
        "benchmark_symbol": benchmark_symbol,
        "interval": interval,
        "params": merged_params,
        "scope_mode": scope_mode,
        "scope_limit": scope_limit,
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
    strategy_scope: Optional[Tuple[Optional[str], Optional[int]]] = None,
    closed_bars_now_utc: Optional[datetime] = None,
) -> Tuple[Any, str, Any, Dict[str, Any]]:
    """Fetch/prepare portfolio bars under the single closed-bar contract.

    ``closed_bars_only`` (payload, default True) is forwarded to
    ``prepare_portfolio_data``; ``closed_bars_now_utc`` exists only so tests can pin the
    market clock. All four portfolio routes share this function.
    """
    closed_bars_only = bool(payload.get("closed_bars_only", True))
    period = str(payload.get("period") or "2y").strip().lower()
    if period not in ("6mo", "1y", "2y", "3y", "5y", "10y"):
        period = "2y"

    custom_symbols = payload.get("custom_symbols") or payload.get("symbols")
    if isinstance(custom_symbols, str):
        custom_symbols = [s.strip() for s in custom_symbols.replace(";", ",").split(",") if s.strip()]

    bars_override = payload.get("bars_by_symbol")
    bench_override = payload.get("benchmark_bars")

    if isinstance(bars_override, Mapping) and bars_override:
        bars_map = {str(k).strip().upper(): list(v) for k, v in bars_override.items() if v}
        bench_bars = list(bench_override) if isinstance(bench_override, Sequence) else bars_map.get(benchmark_symbol)
        # Caller supplied the exact dataset: the scope is that dataset, in full.
        scope = resolve_universe_scope(
            custom_symbols=list(bars_map.keys()),
            scope_mode=SCOPE_MODE_FULL,
            ceiling=max(int(max_symbols_cap), len(bars_map)),
        )
        universe_label = str(payload.get("universe_label_zh") or scope.label_zh)
        target_syms = list(scope.members)
    else:
        strategy_mode, strategy_limit = strategy_scope or (None, None)
        if strategy_mode is not None or strategy_limit is not None:
            # A saved/frozen strategy owns its scope. Request parameters are transport
            # settings and must never silently narrow the rule that is being backtested.
            declared_mode, declared_limit = strategy_mode, strategy_limit
        else:
            declared_mode = payload.get("scope_mode")
            declared_limit = payload.get("scope_limit")
            if declared_mode is None and declared_limit is None and payload.get("max_symbols") is not None:
                # Legacy ceiling for inline payloads without a saved rule declaration.
                declared_limit = int(payload.get("max_symbols"))
        if declared_mode is None and declared_limit is None:
            declared_mode, declared_limit = scope_declaration_from_spec(payload.get("source_code"))
        scope = resolve_universe_scope(
            universe_ref=resolved_universe_ref,
            custom_symbols=custom_symbols if isinstance(custom_symbols, list) else None,
            scope_mode=declared_mode,
            scope_limit=declared_limit,
            fallback_mode=SCOPE_MODE_LIMITED,
            fallback_limit=max_symbols_cap,
            ceiling=max_symbols_cap,
        )
        target_syms = list(scope.members)
        universe_label = scope.label_zh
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
        closed_bars_only=closed_bars_only,
        closed_bars_now_utc=closed_bars_now_utc,
    )
    missing_bars = [s for s in target_syms if s not in bars_map]
    coverage = {
        "symbols_requested": int(scope.resolved_count),
        "symbols_with_bars": int(len(target_syms) - len(missing_bars)),
        "symbols_missing_bars": int(len(missing_bars)),
        "symbols_missing_bars_sample": missing_bars[:20],
        "symbols_skipped_short_history": list(getattr(prepared, "skipped_symbols", []) or [])[:20],
        "symbols_evaluated": int(len(getattr(prepared, "ohlcv_by_symbol", {}) or {})),
    }
    return prepared, universe_label, scope, coverage


def execute_portfolio_backtest_request(
    payload: Mapping[str, Any],
    *,
    max_symbols_cap: int = 35,
    progress_cb: Optional[Callable[[int, int, str], None]] = None,
    cancel_check: Optional[Callable[[], bool]] = None,
    closed_bars_now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Resolve inputs, fetch data, and execute a multi-symbol portfolio backtest with 2x cost stress comparison."""
    runtime_health = ensure_backtest_runtime()
    from engine.factors.analyzer import compute_dataset_fingerprint, record_research_trial
    from engine.risk_overlay import overlay_extra_symbols, parse_risk_overlay_config

    strat = resolve_strategy_input(payload)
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

    prepared, universe_label, universe_scope, data_coverage = _resolve_and_prepare_data(
        enriched_payload,
        resolved_universe_ref=strat["universe_ref"],
        benchmark_symbol=strat["benchmark_symbol"],
        max_symbols_cap=max_symbols_cap,
        progress_cb=progress_cb,
        cancel_check=cancel_check,
        strategy_scope=(strat.get("scope_mode"), strat.get("scope_limit")),
        closed_bars_now_utc=closed_bars_now_utc,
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
    ds_fp = compute_dataset_fingerprint(
        strat["universe_ref"],
        sorted(prepared.ohlcv_by_symbol.keys()),
        prepared.all_dates,
    )
    dataset_content_fp = compute_prepared_dataset_fingerprint(prepared)
    data_source = _market_data_source(payload)
    data_as_of = str(prepared.all_dates[-1]) if prepared.all_dates else None
    evidence_config = {
        "config_version": 1,
        "initial_capital": init_cap,
        "max_single_weight": max_sw,
        "stop_loss_pct": stop_pct,
        "realistic_costs": bool(payload.get("realistic_costs", True)),
        "cost_multiplier": base_cost_mult,
        "warmup_bars": warm,
        "start_date": payload.get("start_date"),
        "end_date": payload.get("end_date"),
        "rebalance": reb,
        "top_n": top_n_val,
        "weight_scheme": ws,
        "risk_overlay": risk_overlay_arg,
        "benchmark_symbol": strat["benchmark_symbol"],
    }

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
    res["universe_scope"] = universe_scope.to_dict()
    res["data_coverage"] = data_coverage
    stress_return_2x = (res.get("cost_stress_2x") or {}).get("net_return_2x_pct")
    resolved_overlay = (
        dict(res.get("risk_overlay") or {})
        if isinstance(res.get("risk_overlay"), Mapping)
        else {}
    )
    overlay_active = bool(
        resolved_overlay.get("regime_cash_shield")
        or resolved_overlay.get("daily_atr_stop_enabled")
        or resolved_overlay.get("cash_parking_symbol")
        or float(resolved_overlay.get("target_vol_pct") or 0.0) > 0.0
    )
    effective_max_single_weight = (
        float(resolved_overlay.get("max_single_weight_pct") or 35.0) / 100.0
        if overlay_active
        else max_sw
    )
    execution_config = {
        "config_version": 1,
        "kind": str(strat["kind"]),
        "interval": str(strat.get("interval") or "1d").lower(),
        "initial_capital": init_cap,
        "max_single_weight": effective_max_single_weight,
        "stop_loss_pct": stop_pct,
        "realistic_costs": bool(res.get("realistic_costs", True)),
        "cost_multiplier": base_cost_mult,
        "warmup_bars": warm,
        "rebalance": res.get("rebalance"),
        "top_n": res.get("top_n"),
        "weight_scheme": res.get("weight_scheme"),
        "risk_overlay": resolved_overlay,
        "benchmark_symbol": str(strat["benchmark_symbol"]).upper(),
    }
    evidence_envelope = build_strategy_evidence_envelope(
        kind=strat["kind"],
        code_hash=str(res.get("code_hash") or ""),
        params=res.get("params") if isinstance(res.get("params"), Mapping) else strat["params"],
        interval=strat.get("interval") or "1d",
        full_metrics=res["metrics"],
        stress_2x_return_pct=float(stress_return_2x) if stress_return_2x is not None else None,
        dataset_scope_fingerprint=ds_fp,
        dataset_content_fingerprint=dataset_content_fp,
        data_source=data_source,
        data_as_of=data_as_of,
        evidence_config=evidence_config,
        execution_config=execution_config,
        universe_symbols=sorted(prepared.ohlcv_by_symbol.keys()),
    )
    trial_rec = record_research_trial(
        run_kind="PORTFOLIO_BACKTEST",
        name_zh=strat["name_zh"],
        kind=strat["kind"],
        code_hash=res.get("code_hash"),
        universe_ref=strat["universe_ref"],
        dataset_fingerprint=ds_fp,
        cost_multiplier=base_cost_mult,
        status="SUCCEEDED",
        summary_zh=res.get("plain_summary_zh"),
        metrics=evidence_envelope,
    )
    res["trial_uid"] = trial_rec.get("experiment_uid")
    res["evidence_governance"] = {
        "experiment_uid": res["trial_uid"],
        "dataset_scope_fingerprint": ds_fp,
        "dataset_content_fingerprint": dataset_content_fp,
        "data_source": data_source,
        "data_as_of": data_as_of,
        "evidence_config": evidence_config,
        "execution_config": execution_config,
    }
    _attach_portfolio_identity(
        res,
        runtime_health=runtime_health,
        data_as_of=data_as_of,
        dataset_fingerprint=ds_fp,
    )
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
    closed_bars_now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Resolve inputs, fetch data, and run three-stage IS/OOS/Blind Holdout parameter evolution."""
    from engine.factors.analyzer import compute_dataset_fingerprint

    runtime_health = ensure_backtest_runtime()
    strat = resolve_strategy_input(payload)
    prepared, universe_label, universe_scope, data_coverage = _resolve_and_prepare_data(
        payload,
        resolved_universe_ref=strat["universe_ref"],
        benchmark_symbol=strat["benchmark_symbol"],
        max_symbols_cap=max_symbols_cap,
        progress_cb=progress_cb,
        cancel_check=cancel_check,
        strategy_scope=(strat.get("scope_mode"), strat.get("scope_limit")),
        closed_bars_now_utc=closed_bars_now_utc,
    )
    requested_trials = int(payload.get("max_trials") or 16)
    effective_trials = min(requested_trials, max_trials_cap)
    search_method = str(payload.get("search_method") or "adaptive_refine")
    init_cap = float(payload.get("initial_capital") or 100000.0)
    max_sw = float(payload.get("max_single_weight") or 0.35)
    realistic_costs = bool(payload.get("realistic_costs", True))
    base_cost_mult = float(payload.get("cost_multiplier") or 1.0)
    stop_pct = float(payload["stop_loss_pct"]) if payload.get("stop_loss_pct") else None
    warm = int(payload.get("warmup_bars") or 30)
    holdout_top_k = int(payload.get("holdout_top_k") or 3)
    interval = str(strat.get("interval") or "1d")
    dataset_scope_fp = compute_dataset_fingerprint(
        strat["universe_ref"],
        sorted(prepared.ohlcv_by_symbol.keys()),
        prepared.all_dates,
    )
    dataset_content_fp = compute_prepared_dataset_fingerprint(prepared)
    data_source = _market_data_source(payload)
    data_as_of = str(prepared.all_dates[-1]) if prepared.all_dates else None
    evidence_config = {
        "config_version": 1,
        "initial_capital": init_cap,
        "max_single_weight": max_sw,
        "realistic_costs": realistic_costs,
        "cost_multiplier": base_cost_mult,
        "stop_loss_pct": stop_pct,
        "warmup_bars": warm,
        "holdout_top_k": holdout_top_k,
        "max_trials": effective_trials,
        "search_method": search_method,
        "interval": interval,
        "benchmark_symbol": strat["benchmark_symbol"],
    }
    res = run_strategy_evolution(
        kind=strat["kind"],
        source_code=strat["source_code"],
        prepared=prepared,
        name_zh=strat["name_zh"],
        universe_ref=strat["universe_ref"],
        base_params=strat["params"],
        param_space=payload.get("param_space") if isinstance(payload.get("param_space"), Mapping) else None,
        search_method=search_method,
        max_trials=effective_trials,
        initial_capital=init_cap,
        max_single_weight=max_sw,
        realistic_costs=realistic_costs,
        cost_multiplier=base_cost_mult,
        stop_loss_pct=stop_pct,
        warmup_bars=warm,
        holdout_top_k=holdout_top_k,
        interval=interval,
        data_source=data_source,
        dataset_scope_fingerprint=dataset_scope_fp,
        dataset_content_fingerprint=dataset_content_fp,
        data_as_of=data_as_of,
        evidence_config=evidence_config,
        progress_cb=progress_cb,
        cancel_check=cancel_check,
    )
    res["universe_label_zh"] = universe_label
    res["universe_scope"] = universe_scope.to_dict()
    res["data_coverage"] = data_coverage
    _attach_evolution_identity(
        res,
        runtime_health=runtime_health,
        data_as_of=data_as_of,
        dataset_fingerprint=dataset_scope_fp,
    )
    return res
