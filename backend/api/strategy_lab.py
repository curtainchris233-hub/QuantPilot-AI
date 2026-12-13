"""FastAPI Router for the Strategy Research Center, 12-Stage Credible Verifier,
Append-Only Experiment Trial Ledger & Live Admission Governance (`v4.1.0`).
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, HTTPException, Query

from api.backtest import _resolve_benchmark_symbol
from data_gateway.bar_validation import UnsupportedAggregationError
from data_gateway.gateway import gateway
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from database import SessionLocal, ensure_strategy_tables
from models.strategy_registry import StrategyValidationReport, StrategyVersion
from quant_core.markets import normalize_interval_token, to_contract_interval
from strategy_lab.registry import (
    approve_strategy_version_for_live,
    build_strategy_leaderboard_and_triage,
    ensure_registered_strategy_versions,
    evaluate_strategy_drift_and_health,
    get_or_create_strategy_version,
    list_experiment_trials,
    promote_version_to_shadow,
    retire_strategy_version,
    serialize_strategy_version,
    serialize_validation_report,
)
from strategy_lab.verifier import run_12_stage_validation
from schemas.common import ApiErrorEnvelope
from schemas.strategy_lab import (
    ExperimentTrialsListResponse,
    FactorCatalogListResponse,
    FactorEvaluationResponse,
    FamilyArenaRunResponse,
    PromoteShadowResponse,
    RdDiscoveryRunResponse,
    RdOverviewResponse,
    RdSandboxSpecResponse,
    StrategyDriftCheckResponse,
    StrategyFamiliesListResponse,
    StrategyHorizonCompareResponse,
    StrategyLabOverviewResponse,
    StrategyTimeframeCompareResponse,
    StrategyVersionEnvelopeResponse,
    StrategyVersionsListResponse,
    ValidationReportResponse,
    ValidationReportsListResponse,
)

router = APIRouter(prefix="/api/strategy-lab", tags=["Credible Strategy Validation & Governance"])

SUPPORTED_VERIFICATION_INTERVALS = frozenset({"1d", "4h", "60m"})
SUPPORTED_MULTI_TF_INTERVALS = frozenset({"1d", "4h", "60m", "1d+4h"})
DAILY_ONLY_INTERVALS = frozenset({"1d"})


def _validate_multi_tf_token(raw_interval: Any, *, endpoint_label: str) -> str:
    raw = str(raw_interval if raw_interval is not None else "1d").strip()
    low = raw.lower().replace(" ", "")
    if low in ("1d+4h", "1d+240m", "daily+4h"):
        return "1d+4h"
    return _validate_lab_interval(
        raw,
        allowed=SUPPORTED_VERIFICATION_INTERVALS,
        endpoint_label=endpoint_label,
    )


def _validate_lab_interval(
    raw_interval: Any,
    *,
    allowed: frozenset[str] = SUPPORTED_VERIFICATION_INTERVALS,
    endpoint_label: str = "策略验真",
) -> str:
    norm = normalize_interval_token(str(raw_interval) if raw_interval is not None else "1d")
    if norm not in allowed:
        allowed_text = ", ".join(sorted(allowed))
        raise HTTPException(
            status_code=422,
            detail={
                "code": "UNSUPPORTED_INTERVAL",
                "message": f"{endpoint_label}暂不支持周期 {raw_interval!r}（规范化为 {norm}）；当前仅支持：{allowed_text}。禁止用日线冒充其他周期。",
                "requested_interval": raw_interval,
                "normalized_interval": norm,
                "supported_intervals": sorted(allowed),
            },
        )
    return norm


def _fetch_lab_bars(
    symbol: str,
    *,
    interval: str,
    period: str,
    source_id: Optional[str] = None,
    adjustment: str = "raw",
) -> list[Dict[str, Any]]:
    """Fetch bars strictly matching `interval` (never silently falling back to daily bars)."""
    if source_id:
        from storage.local_market_store import local_market_store

        snap = local_market_store.query_snapshot(
            symbol,
            interval=to_contract_interval(interval),
            adjustment=adjustment,
            source_id=source_id,
            include_user_imported=True,
        )
        return list(snap["bars"]) if snap and snap.get("bars") else []

    try:
        if interval == "1d":
            return list(gateway.get_historical_bars(symbol, period=period) or [])
        bars, _ = gateway.get_trend_bars(symbol, interval=interval, period=period)
        return list(bars or [])
    except UnsupportedAggregationError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INTERVAL_UNAVAILABLE",
                "message": f"{symbol} 当前无法提供真实 {interval} 行情：{exc}",
                "interval": interval,
            },
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INVALID_BAR_SERIES",
                "message": str(exc),
                "interval": interval,
            },
        ) from exc


@router.get(
    "/overview",
    response_model=StrategyLabOverviewResponse,
    response_model_exclude_unset=True,
)
def api_strategy_lab_overview():
    """Return Strategy Leaderboard, Continue-vs-Retire triage, trial counts & drift warnings."""
    return build_strategy_leaderboard_and_triage()


@router.get(
    "/versions",
    response_model=StrategyVersionsListResponse,
    response_model_exclude_unset=True,
)
def api_list_strategy_versions(
    strategy_id: Optional[str] = Query(default=None),
    lifecycle_state: Optional[str] = Query(default=None),
):
    """List immutable StrategyVersions with frozen thresholds and lifecycle statuses."""
    ensure_registered_strategy_versions()
    db = SessionLocal()
    try:
        q = db.query(StrategyVersion)
        if strategy_id:
            q = q.filter(StrategyVersion.strategy_id == strategy_id.strip())
        rows = q.order_by(StrategyVersion.updated_at.desc(), StrategyVersion.id.desc()).all()
        items = [serialize_strategy_version(r) for r in rows]
        if lifecycle_state:
            items = [item for item in items if item["lifecycle_state"] == lifecycle_state.strip().upper()]
        return {"count": len(items), "items": items}
    finally:
        db.close()


@router.post(
    "/versions",
    response_model=StrategyVersionEnvelopeResponse,
    response_model_exclude_unset=True,
)
def api_register_strategy_version(payload: Dict[str, Any] = Body(...)):
    """Create or retrieve an immutable StrategyVersion snapshot with frozen admission thresholds."""
    strategy_id = str(payload.get("strategy_id") or "").strip()
    if not strategy_id:
        raise HTTPException(status_code=400, detail={"code": "MISSING_STRATEGY", "message": "请指定 strategy_id。"})
    try:
        ver = get_or_create_strategy_version(
            strategy_id,
            params=payload.get("params") or {},
            timeframe=normalize_interval_token(str(payload.get("timeframe") or "1d")),
            target_symbol=payload.get("symbol"),
            custom_thresholds=payload.get("custom_thresholds"),
        )
        return {"version": ver}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_STRATEGY", "message": str(exc)})


@router.post(
    "/verify",
    response_model=ValidationReportResponse,
    response_model_exclude_unset=True,
)
def api_run_12_stage_verification(payload: Dict[str, Any] = Body(...)):
    """Run & persist the non-bypassable 12-Stage Credible Strategy Validation Pipeline."""
    sym_raw = str(payload.get("symbol") or "").strip().upper()
    if not sym_raw:
        raise HTTPException(status_code=400, detail={"code": "MISSING_SYMBOL", "message": "请选择验证标的。"})
    try:
        symbol = resolve_symbol_identity(sym_raw)["canonical"]
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": str(exc)})

    strategy_id = str(payload.get("strategy_id") or "ma_trend_cross").strip()
    interval = _validate_lab_interval(
        payload.get("interval") or "1d",
        allowed=SUPPORTED_VERIFICATION_INTERVALS,
        endpoint_label="12 阶策略验真",
    )
    default_period = "6mo" if interval == "4h" else ("3mo" if interval == "60m" else "2y")
    period = str(payload.get("period") or default_period).strip()
    source_id = str(payload.get("source_id") or "").strip() or None
    adjustment = str(payload.get("adjustment") or "raw").strip()

    bars = _fetch_lab_bars(
        symbol,
        interval=interval,
        period=period,
        source_id=source_id,
        adjustment=adjustment,
    )
    if not bars:
        raise HTTPException(
            status_code=400,
            detail={"code": "NO_BARS", "message": f"未取得 {symbol} 的 {interval} 历史 K 线，无法执行 12 阶策略验真。"},
        )

    bench_sym = _resolve_benchmark_symbol(symbol, payload.get("benchmark_symbol"))
    bench_bars = []
    if bench_sym != symbol:
        try:
            bench_bars = _fetch_lab_bars(bench_sym, interval=interval, period=period)
        except Exception:
            bench_bars = []

    try:
        report = run_12_stage_validation(
            symbol=symbol,
            bars=bars,
            strategy_id=strategy_id,
            strategy_params=payload.get("params") or {},
            interval=interval,
            initial_capital=float(payload.get("initial_capital") or 100000.0),
            commission_per_trade=float(payload.get("commission") or 1.0),
            slippage_pct=float(payload.get("slippage_pct") or 0.0005),
            stop_loss_pct=float(payload.get("stop_loss_pct")) if payload.get("stop_loss_pct") is not None else 0.06,
            take_profit_pct=float(payload.get("take_profit_pct")) if payload.get("take_profit_pct") is not None else 0.15,
            cooldown_bars=int(payload.get("cooldown_bars") or 0),
            benchmark_bars=bench_bars if bench_bars else None,
            benchmark_symbol=bench_sym if bench_bars else None,
        )
        return report
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_VERIFY_REQUEST", "message": str(exc)})


@router.get(
    "/validations",
    response_model=ValidationReportsListResponse,
    response_model_exclude_unset=True,
)
def api_list_validation_reports(
    strategy_id: Optional[str] = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
):
    ensure_strategy_tables()
    db = SessionLocal()
    try:
        q = db.query(StrategyValidationReport)
        if strategy_id:
            q = q.filter(StrategyValidationReport.strategy_id == strategy_id.strip())
        rows = q.order_by(StrategyValidationReport.id.desc()).limit(limit).all()
        return {"count": len(rows), "items": [serialize_validation_report(r) for r in rows]}
    finally:
        db.close()


@router.get(
    "/validations/{report_id}",
    response_model=ValidationReportResponse,
    response_model_exclude_unset=True,
)
def api_get_validation_report(report_id: int):
    ensure_strategy_tables()
    db = SessionLocal()
    try:
        row = db.query(StrategyValidationReport).filter_by(id=report_id).first()
        if row is None:
            raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": "12 阶验证报告不存在。"})
        return serialize_validation_report(row)
    finally:
        db.close()


@router.get(
    "/experiments",
    response_model=ExperimentTrialsListResponse,
    response_model_exclude_unset=True,
)
def api_list_experiments(
    strategy_id: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
):
    """Return the append-only experiment & parameter-search trial ledger."""
    return list_experiment_trials(strategy_id=strategy_id, status=status, limit=limit)


@router.delete(
    "/experiments/{experiment_id}",
    status_code=405,
    response_model=ApiErrorEnvelope,
)
def api_delete_experiment_forbidden(experiment_id: int):
    """Hard immutability rule: research trials (including failures) can NEVER be deleted."""
    raise HTTPException(
        status_code=405,
        detail={
            "code": "APPEND_ONLY_IMMUTABLE",
            "message": f"研究试验记录 #{experiment_id} 受不可篡改多重检验审计保护，严禁删除失败或历史试验！",
        },
    )


@router.post(
    "/versions/{version_id}/promote-shadow",
    response_model=PromoteShadowResponse,
    response_model_exclude_unset=True,
)
def api_promote_version_shadow(version_id: int, payload: Optional[Dict[str, Any]] = Body(default=None)):
    body = dict(payload or {})
    try:
        return promote_version_to_shadow(
            version_id,
            symbol=body.get("symbol"),
            initial_capital=float(body.get("initial_capital") or 100000.0),
            max_allowed_dd_pct=float(body.get("max_allowed_dd_pct") or 12.0),
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "PROMOTE_DENIED", "message": str(exc)})


@router.post(
    "/versions/{version_id}/approve-live",
    response_model=StrategyVersionEnvelopeResponse,
    response_model_exclude_unset=True,
)
def api_approve_version_live(version_id: int, payload: Dict[str, Any] = Body(...)):
    """Stage 12 Human Sign-Off for Live Capital Admission (strictly blocks if Stages 1–11 incomplete)."""
    try:
        ver = approve_strategy_version_for_live(
            version_id,
            approved_by=str(payload.get("approved_by") or ""),
            approval_note=str(payload.get("approval_note") or ""),
        )
        return {"version": ver}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "LIVE_ADMISSION_BLOCKED", "message": str(exc)})


@router.post(
    "/versions/{version_id}/retire",
    response_model=StrategyVersionEnvelopeResponse,
    response_model_exclude_unset=True,
)
def api_retire_version(version_id: int, payload: Optional[Dict[str, Any]] = Body(default=None)):
    body = dict(payload or {})
    try:
        ver = retire_strategy_version(version_id, reason=str(body.get("reason") or "人工主动淘汰下线"))
        return {"version": ver}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)})


@router.post(
    "/drift/check",
    response_model=StrategyDriftCheckResponse,
    response_model_exclude_unset=True,
)
def api_trigger_drift_check(payload: Optional[Dict[str, Any]] = Body(default=None)):
    body = dict(payload or {})
    notify = bool(body.get("dispatch_notifications", True))
    return evaluate_strategy_drift_and_health(dispatch_notifications=notify)


@router.get(
    "/factors",
    response_model=FactorCatalogListResponse,
    response_model_exclude_unset=True,
)
def api_list_causal_factors():
    """List the clean-room Kakushadze Alpha101 + Qlib PIT causal factor catalog (`v4.2`)."""
    from strategy_lab.factors import list_factor_catalog

    items = list_factor_catalog()
    return {"count": len(items), "items": items}


@router.post(
    "/factors/evaluate",
    response_model=FactorEvaluationResponse,
    response_model_exclude_unset=True,
)
def api_evaluate_causal_factors(payload: Dict[str, Any] = Body(...)):
    """Evaluate causal factor IC, RankIC, ICIR, HAC t-stat, cost-adjusted spread & zero-leakage proof."""
    from strategy_lab.factors import evaluate_cross_sectional_panel_factors, evaluate_factor_ic_suite

    if payload.get("interval") is not None:
        _validate_lab_interval(
            payload.get("interval"),
            allowed=DAILY_ONLY_INTERVALS,
            endpoint_label="因果因子 IC 评估",
        )
    horizon = max(1, min(int(payload.get("horizon") or 5), 30))
    cost_bps = max(0.0, min(float(payload.get("cost_bps") or 10.0), 100.0))
    period = str(payload.get("period") or "2y").strip()
    raw_symbols = payload.get("symbols")

    if isinstance(raw_symbols, list) and len(raw_symbols) >= 3:
        bars_map: Dict[str, Any] = {}
        for s in raw_symbols[:16]:
            try:
                canon = resolve_symbol_identity(str(s).strip().upper())["canonical"]
                b = gateway.get_historical_bars(canon, period=period)
                if b:
                    bars_map[canon] = b
            except Exception:
                continue
        return evaluate_cross_sectional_panel_factors(bars_map, horizon=horizon)

    sym_raw = str(payload.get("symbol") or "").strip().upper()
    if not sym_raw:
        raise HTTPException(status_code=400, detail={"code": "MISSING_SYMBOL", "message": "请提供评估标的 symbol。"})
    try:
        canon_sym = resolve_symbol_identity(sym_raw)["canonical"]
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": str(exc)})

    bars = gateway.get_historical_bars(canon_sym, period=period)
    if not bars:
        raise HTTPException(status_code=400, detail={"code": "NO_BARS", "message": f"未取得 {canon_sym} 的历史 K 线。"})

    return evaluate_factor_ic_suite(canon_sym, bars, horizon=horizon, cost_bps=cost_bps)


@router.get(
    "/families",
    response_model=StrategyFamiliesListResponse,
    response_model_exclude_unset=True,
)
def api_list_strategy_families():
    """Return all 8 canonical quantitative strategy families + 6 Core Research Families (`v4.2+`)."""
    from backtest.strategies import list_core_research_families, list_strategy_families

    items = list_strategy_families()
    core_6 = list_core_research_families()
    return {"count": len(items), "items": items, "core_6_families": core_6}


@router.post(
    "/arena/run",
    response_model=FamilyArenaRunResponse,
    response_model_exclude_unset=True,
)
def api_run_8_family_arena(payload: Dict[str, Any] = Body(...)):
    """Run strategy families honestly through the frozen 12-stage verifier (`v4.2+`)."""
    from strategy_lab.family_arena import run_6_family_benchmark_arena, run_8_family_benchmark_arena
    from strategy_lab.indicators import normalize_market_code

    sym_raw = str(payload.get("symbol") or "QQQ").strip().upper()
    try:
        canon_sym = resolve_symbol_identity(sym_raw)["canonical"]
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": str(exc)})

    family_scope = str(payload.get("family_scope") or "all").strip().lower()
    if family_scope == "core6":
        norm_iv = _validate_multi_tf_token(
            payload.get("interval") or "1d",
            endpoint_label="六大核心研究家族对决场",
        )
        default_period = "6mo" if norm_iv in ("4h", "1d+4h") else ("3mo" if norm_iv == "60m" else "2y")
        period = str(payload.get("period") or default_period).strip()
        source_id = str(payload.get("source_id") or "").strip() or None
        adjustment = str(payload.get("adjustment") or "raw").strip()
        if norm_iv == "1d+4h":
            daily_bars = _fetch_lab_bars(
                canon_sym,
                interval="1d",
                period=str(payload.get("period_1d") or "2y").strip(),
                source_id=source_id,
                adjustment=adjustment,
            )
            bars_4h = _fetch_lab_bars(
                canon_sym,
                interval="4h",
                period=period,
                source_id=source_id,
                adjustment=adjustment,
            )
            if not bars_4h or not daily_bars:
                raise HTTPException(
                    status_code=400,
                    detail={"code": "NO_BARS", "message": f"未取得 {canon_sym} 的 1d/4h 历史 K 线，无法启动 1d+4h 层次确认对决。"},
                )
            return run_6_family_benchmark_arena(
                symbol=canon_sym,
                bars=bars_4h,
                daily_bars=daily_bars,
                interval="1d+4h",
                initial_capital=float(payload.get("initial_capital") or 100000.0),
                holding_horizon_bars=int(payload["holding_horizon_bars"]) if payload.get("holding_horizon_bars") is not None else None,
                allow_short=bool(payload.get("allow_short", False)),
            )
        bars = _fetch_lab_bars(
            canon_sym,
            interval=norm_iv,
            period=period,
            source_id=source_id,
            adjustment=adjustment,
        )
        if not bars:
            raise HTTPException(
                status_code=400,
                detail={"code": "NO_BARS", "message": f"未取得 {canon_sym} 的 {norm_iv} 历史 K 线，无法启动六大核心策略族实测。"},
            )
        return run_6_family_benchmark_arena(
            symbol=canon_sym,
            bars=bars,
            interval=norm_iv,
            initial_capital=float(payload.get("initial_capital") or 100000.0),
            holding_horizon_bars=int(payload["holding_horizon_bars"]) if payload.get("holding_horizon_bars") is not None else None,
            allow_short=bool(payload.get("allow_short", False)),
        )

    if payload.get("interval") is not None:
        _validate_lab_interval(
            payload.get("interval"),
            allowed=DAILY_ONLY_INTERVALS,
            endpoint_label="策略族对决场",
        )
    period = str(payload.get("period") or "2y").strip()
    include_cross_market = bool(payload.get("include_cross_market", True))
    bars = gateway.get_historical_bars(canon_sym, period=period)
    if not bars:
        raise HTTPException(
            status_code=400,
            detail={"code": "NO_BARS", "message": f"未取得 {canon_sym} 的历史 K 线，无法启动八大策略族实测。"},
        )

    mkt = normalize_market_code(canon_sym)
    crypto_bars = None
    eq_bars = None
    crypto_sym = str(payload.get("crypto_symbol") or "BTC-USDT").strip().upper()
    eq_sym = str(payload.get("equity_symbol") or "QQQ").strip().upper()

    if include_cross_market:
        if mkt != "CRYPTO":
            try:
                crypto_bars = gateway.get_historical_bars(crypto_sym, period=period)
            except Exception:
                crypto_bars = None
        else:
            try:
                eq_bars = gateway.get_historical_bars(eq_sym, period=period)
            except Exception:
                eq_bars = None

    return run_8_family_benchmark_arena(
        symbol=canon_sym,
        bars=bars,
        crypto_symbol=crypto_sym,
        crypto_bars=crypto_bars,
        equity_fallback_symbol=eq_sym,
        equity_fallback_bars=eq_bars,
        interval="1d",
        initial_capital=float(payload.get("initial_capital") or 100000.0),
    )


@router.post(
    "/core-arena/run",
    response_model=FamilyArenaRunResponse,
    response_model_exclude_unset=True,
)
def api_run_6_core_family_arena(payload: Dict[str, Any] = Body(...)):
    """Run all 6 Core Research Families across `1d`, `4h`, `60m`, or causal `1d+4h`."""
    return api_run_8_family_arena({**dict(payload or {}), "family_scope": "core6"})


@router.post(
    "/horizon-compare",
    response_model=StrategyHorizonCompareResponse,
    response_model_exclude_unset=True,
)
def api_compare_holding_horizons(payload: Dict[str, Any] = Body(...)):
    """Pre-registered 1/3/5-bar holding horizon comparison on identical closed bars."""
    from strategy_lab.family_arena import run_horizon_comparison

    sym_raw = str(payload.get("symbol") or "").strip().upper()
    if not sym_raw:
        raise HTTPException(status_code=400, detail={"code": "MISSING_SYMBOL", "message": "请选择对比标的 symbol。"})
    try:
        canon_sym = resolve_symbol_identity(sym_raw)["canonical"]
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": str(exc)}) from exc

    strategy_id = str(payload.get("strategy_id") or "ma_trend_cross").strip()
    interval = _validate_lab_interval(
        payload.get("interval") or "1d",
        allowed=SUPPORTED_VERIFICATION_INTERVALS,
        endpoint_label="持有期对比实验",
    )
    default_period = "6mo" if interval == "4h" else ("3mo" if interval == "60m" else "2y")
    period = str(payload.get("period") or default_period).strip()
    source_id = str(payload.get("source_id") or "").strip() or None
    adjustment = str(payload.get("adjustment") or "raw").strip()
    bars = _fetch_lab_bars(canon_sym, interval=interval, period=period, source_id=source_id, adjustment=adjustment)
    if not bars:
        raise HTTPException(
            status_code=400,
            detail={"code": "NO_BARS", "message": f"未取得 {canon_sym} 的 {interval} 历史 K 线，无法运行持有期对比。"},
        )

    raw_horizons = payload.get("horizons")
    horizons = [1, 3, 5] if raw_horizons is None else list(raw_horizons)
    try:
        return run_horizon_comparison(
            symbol=canon_sym,
            bars=bars,
            strategy_id=strategy_id,
            strategy_params=payload.get("params") or {},
            horizons=horizons,
            include_rule_exit=bool(payload.get("include_rule_exit", True)),
            interval=interval,
            initial_capital=float(payload.get("initial_capital") or 100000.0),
            commission_per_trade=float(payload.get("commission") or 1.0),
            slippage_pct=float(payload.get("slippage_pct") or 0.0005),
            stop_loss_pct=float(payload["stop_loss_pct"]) if payload.get("stop_loss_pct") is not None else 0.06,
            take_profit_pct=float(payload["take_profit_pct"]) if payload.get("take_profit_pct") is not None else 0.15,
            cooldown_bars=int(payload.get("cooldown_bars") or 0),
            allow_short=bool(payload.get("allow_short", False)),
            short_borrow_annual_rate=float(
                payload.get("short_borrow_annual_rate")
                if payload.get("short_borrow_annual_rate") is not None
                else 0.02
            ),
            closed_bars_only=bool(payload.get("closed_bars_only", True)),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_HORIZON_REQUEST", "message": str(exc)}) from exc


@router.post(
    "/timeframe-compare",
    response_model=StrategyTimeframeCompareResponse,
    response_model_exclude_unset=True,
)
def api_compare_timeframes(payload: Dict[str, Any] = Body(...)):
    """Compare `1d`, `4h`, and strictly causal `1d+4h` hierarchical confirmation side-by-side."""
    from strategy_lab.family_arena import run_timeframe_comparison

    sym_raw = str(payload.get("symbol") or "").strip().upper()
    if not sym_raw:
        raise HTTPException(status_code=400, detail={"code": "MISSING_SYMBOL", "message": "请选择多周期对比标的 symbol。"})
    try:
        canon_sym = resolve_symbol_identity(sym_raw)["canonical"]
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": str(exc)}) from exc

    raw_tfs = payload.get("timeframes")
    req_tfs = list(raw_tfs) if isinstance(raw_tfs, list) and raw_tfs else ["1d", "4h", "1d+4h"]
    norm_tfs = [_validate_multi_tf_token(tf, endpoint_label="多周期对比") for tf in req_tfs]

    strategy_id = str(payload.get("strategy_id") or "ma_trend_cross").strip()
    source_id = str(payload.get("source_id") or "").strip() or None
    adjustment = str(payload.get("adjustment") or "raw").strip()
    period_1d = str(payload.get("period_1d") or "2y").strip()
    period_4h = str(payload.get("period_4h") or "6mo").strip()
    period_60m = str(payload.get("period_60m") or "3mo").strip()

    bars_1d = (
        _fetch_lab_bars(canon_sym, interval="1d", period=period_1d, source_id=source_id, adjustment=adjustment)
        if any(tf in ("1d", "1d+4h") for tf in norm_tfs)
        else []
    )
    bars_4h = (
        _fetch_lab_bars(canon_sym, interval="4h", period=period_4h, source_id=source_id, adjustment=adjustment)
        if any(tf in ("4h", "1d+4h") for tf in norm_tfs)
        else []
    )
    bars_60m = (
        _fetch_lab_bars(canon_sym, interval="60m", period=period_60m, source_id=source_id, adjustment=adjustment)
        if "60m" in norm_tfs
        else []
    )

    if not bars_1d and not bars_4h and not bars_60m:
        raise HTTPException(
            status_code=400,
            detail={"code": "NO_BARS", "message": f"未取得 {canon_sym} 的多周期历史 K 线，无法执行对比。"},
        )

    raw_horizon = payload.get("holding_horizon_bars")
    holding_horizon_bars = int(raw_horizon) if raw_horizon is not None and str(raw_horizon).strip() != "" else None
    try:
        return run_timeframe_comparison(
            symbol=canon_sym,
            strategy_id=strategy_id,
            bars_1d=bars_1d,
            bars_4h=bars_4h,
            bars_60m=bars_60m,
            timeframes=norm_tfs,
            strategy_params=payload.get("params") or {},
            initial_capital=float(payload.get("initial_capital") or 100000.0),
            commission_per_trade=float(payload.get("commission") or 1.0),
            slippage_pct=float(payload.get("slippage_pct") or 0.0005),
            stop_loss_pct=float(payload["stop_loss_pct"]) if payload.get("stop_loss_pct") is not None else 0.06,
            take_profit_pct=float(payload["take_profit_pct"]) if payload.get("take_profit_pct") is not None else 0.15,
            cooldown_bars=int(payload.get("cooldown_bars") or 0),
            holding_horizon_bars=holding_horizon_bars,
            allow_short=bool(payload.get("allow_short", False)),
            short_borrow_annual_rate=float(
                payload.get("short_borrow_annual_rate")
                if payload.get("short_borrow_annual_rate") is not None
                else 0.02
            ),
            daily_trend_ma=int(payload.get("daily_trend_ma") or 20),
            daily_slow_ma=int(payload.get("daily_slow_ma") or 50),
            closed_bars_only=bool(payload.get("closed_bars_only", True)),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_TIMEFRAME_COMPARE", "message": str(exc)}) from exc


# =============================================================================
# Controlled RD-Agent Automated Strategy Discovery Endpoints (`v4.3` · M3)
# =============================================================================


@router.get(
    "/rd/sandbox-spec",
    response_model=RdSandboxSpecResponse,
    response_model_exclude_unset=True,
)
def api_rd_sandbox_spec():
    """Return the immutable AST causal whitelist sandbox policy & frozen M1 thresholds."""
    from strategy_lab.ast_sandbox import get_sandbox_specification
    from strategy_lab.registry import DEFAULT_FROZEN_THRESHOLDS

    return {
        "sandbox": get_sandbox_specification(),
        "frozen_thresholds": dict(DEFAULT_FROZEN_THRESHOLDS),
        "governance_rules_zh": [
            "仅允许白名单因果算子与正整数回溯窗口 [1, 120]，杜绝任意代码执行与负向未来偏移。",
            "探索阶段严格锁定前 75% 开发集，严禁反复试探 25% 密封保留集（单次会话保留集拆封上限 ≤ 1）。",
            "全部失败、被沙箱拒绝与被淘汰的假设永久记入只增台账并推高 DSR 试验计数 N。",
            "AI 与外部请求严禁放宽冻结门槛、删除失败试验或直接开启真实资金交易。",
        ],
    }


@router.get(
    "/rd/overview",
    response_model=RdOverviewResponse,
    response_model_exclude_unset=True,
)
def api_rd_overview(
    limit_sessions: int = Query(12, ge=1, le=50),
    limit_hypotheses: int = Query(30, ge=1, le=100),
):
    """Return RD-Agent automated research sessions, permanent hypothesis archive & governance counts."""
    from strategy_lab.rd_loop import get_rd_agent_overview

    return get_rd_agent_overview(limit_sessions=limit_sessions, limit_hypotheses=limit_hypotheses)


@router.post(
    "/rd/run",
    response_model=RdDiscoveryRunResponse,
    response_model_exclude_unset=True,
)
def api_rd_run_discovery(payload: Dict[str, Any] = Body(...)):
    """Launch a controlled RD-Agent discovery session with Sealed Holdout Vault isolation."""
    from strategy_lab.rd_loop import ThresholdTamperingError, run_controlled_rd_discovery

    sym_raw = str(payload.get("symbol") or "QQQ").strip().upper()
    try:
        canon_sym = resolve_symbol_identity(sym_raw)["canonical"]
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": str(exc)})

    interval = _validate_lab_interval(
        payload.get("interval") or "1d",
        allowed=SUPPORTED_VERIFICATION_INTERVALS,
        endpoint_label="受控 RD-Agent 研发闭环",
    )
    default_period = "6mo" if interval == "4h" else ("3mo" if interval == "60m" else "2y")
    period = str(payload.get("period") or default_period).strip()
    source_id = str(payload.get("source_id") or "").strip() or None
    adjustment = str(payload.get("adjustment") or "raw").strip()
    bars = _fetch_lab_bars(
        canon_sym,
        interval=interval,
        period=period,
        source_id=source_id,
        adjustment=adjustment,
    )
    if not bars:
        raise HTTPException(
            status_code=400,
            detail={"code": "NO_BARS", "message": f"未取得 {canon_sym} 的 {interval} 历史 K 线，无法启动受控 RD-Agent 研发闭环。"},
        )

    try:
        return run_controlled_rd_discovery(
            symbol=canon_sym,
            bars=bars,
            interval=interval,
            max_iterations=int(payload.get("max_iterations") or 4),
            holdout_budget=int(payload.get("holdout_budget") if payload.get("holdout_budget") is not None else 1),
            use_llm=bool(payload.get("use_llm", False)),
            custom_hypotheses=payload.get("custom_hypotheses"),
            custom_thresholds=payload.get("custom_thresholds"),
            initial_capital=float(payload.get("initial_capital") or 100000.0),
        )
    except ThresholdTamperingError as exc:
        raise HTTPException(status_code=400, detail={"code": "THRESHOLD_TAMPERING_BLOCKED", "message": str(exc)})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "RD_RUN_INVALID", "message": str(exc)})


@router.post(
    "/rd/evaluate-expression",
    response_model=RdDiscoveryRunResponse,
    response_model_exclude_unset=True,
)
def api_rd_evaluate_expression(payload: Dict[str, Any] = Body(...)):
    """Safely evaluate one custom AST causal factor expression against the dev set (or 1-shot holdout)."""
    from strategy_lab.rd_loop import ThresholdTamperingError, evaluate_single_rd_expression

    sym_raw = str(payload.get("symbol") or "QQQ").strip().upper()
    expr = str(payload.get("expression") or "").strip()
    if not expr:
        raise HTTPException(status_code=400, detail={"code": "MISSING_EXPRESSION", "message": "请提供待验证的因果因子表达式。"})
    try:
        canon_sym = resolve_symbol_identity(sym_raw)["canonical"]
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": str(exc)})

    interval = _validate_lab_interval(
        payload.get("interval") or "1d",
        allowed=SUPPORTED_VERIFICATION_INTERVALS,
        endpoint_label="自定义因果因子表达式验证",
    )
    default_period = "6mo" if interval == "4h" else ("3mo" if interval == "60m" else "2y")
    period = str(payload.get("period") or default_period).strip()
    bars = _fetch_lab_bars(canon_sym, interval=interval, period=period)
    if not bars:
        raise HTTPException(status_code=400, detail={"code": "NO_BARS", "message": f"未取得 {canon_sym} 的 {interval} 历史 K 线。"})

    try:
        return evaluate_single_rd_expression(
            symbol=canon_sym,
            bars=bars,
            expression=expr,
            interval=interval,
            title_zh=str(payload.get("title_zh") or "自定义因果因子假设"),
            economic_rationale=str(payload.get("economic_rationale") or "人工提交的因果表达式安全沙箱验真"),
            entry_z=float(payload.get("entry_z") if payload.get("entry_z") is not None else 0.55),
            exit_z=float(payload.get("exit_z") if payload.get("exit_z") is not None else -0.15),
            norm_window=int(payload.get("norm_window") or 20),
            unlock_holdout=bool(payload.get("unlock_holdout", False)),
            custom_thresholds=payload.get("custom_thresholds"),
        )
    except ThresholdTamperingError as exc:
        raise HTTPException(status_code=400, detail={"code": "THRESHOLD_TAMPERING_BLOCKED", "message": str(exc)})
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "RD_EVAL_INVALID", "message": str(exc)})


@router.delete(
    "/rd/sessions/{session_id}",
    status_code=405,
    response_model=ApiErrorEnvelope,
)
@router.delete(
    "/rd/hypotheses/{hypothesis_id}",
    status_code=405,
    response_model=ApiErrorEnvelope,
)
def api_forbid_delete_rd_archive(session_id: Optional[int] = None, hypothesis_id: Optional[int] = None):
    """RD-Agent research sessions & hypotheses are strictly append-only (HTTP 405)."""
    raise HTTPException(
        status_code=405,
        detail={
            "code": "APPEND_ONLY_LEDGER",
            "message": "RD-Agent 自动化研发记录与失败假设库为不可删改审计账本，禁止物理删除。",
        },
    )

