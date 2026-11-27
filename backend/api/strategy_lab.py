"""FastAPI Router for the Strategy Research Center, 12-Stage Credible Verifier,
Append-Only Experiment Trial Ledger & Live Admission Governance (`v4.1.0`).
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, HTTPException, Query

from api.backtest import _resolve_benchmark_symbol
from data_gateway.gateway import gateway
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from database import SessionLocal, ensure_strategy_tables
from models.strategy_registry import StrategyValidationReport, StrategyVersion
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

router = APIRouter(prefix="/api/strategy-lab", tags=["Credible Strategy Validation & Governance"])


@router.get("/overview")
def api_strategy_lab_overview():
    """Return Strategy Leaderboard, Continue-vs-Retire triage, trial counts & drift warnings."""
    return build_strategy_leaderboard_and_triage()


@router.get("/versions")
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
        if lifecycle_state:
            q = q.filter(StrategyVersion.lifecycle_state == lifecycle_state.strip().upper())
        rows = q.order_by(StrategyVersion.updated_at.desc(), StrategyVersion.id.desc()).all()
        return {"count": len(rows), "items": [serialize_strategy_version(r) for r in rows]}
    finally:
        db.close()


@router.post("/versions")
def api_register_strategy_version(payload: Dict[str, Any] = Body(...)):
    """Create or retrieve an immutable StrategyVersion snapshot with frozen admission thresholds."""
    strategy_id = str(payload.get("strategy_id") or "").strip()
    if not strategy_id:
        raise HTTPException(status_code=400, detail={"code": "MISSING_STRATEGY", "message": "请指定 strategy_id。"})
    try:
        ver = get_or_create_strategy_version(
            strategy_id,
            params=payload.get("params") or {},
            timeframe=str(payload.get("timeframe") or "1d"),
            target_symbol=payload.get("symbol"),
            custom_thresholds=payload.get("custom_thresholds"),
        )
        return {"version": ver}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_STRATEGY", "message": str(exc)})


@router.post("/verify")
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
    interval = str(payload.get("interval") or "1d").strip().lower()
    period = str(payload.get("period") or ("3mo" if interval == "60m" else "2y")).strip()

    if interval == "60m":
        bars, _ = gateway.get_trend_bars(symbol, interval="60m", period=period)
    else:
        bars = gateway.get_historical_bars(symbol, period=period)
    if not bars:
        raise HTTPException(
            status_code=400,
            detail={"code": "NO_BARS", "message": f"未取得 {symbol} 的历史 K 线，无法执行 12 阶策略验真。"},
        )

    bench_sym = _resolve_benchmark_symbol(symbol, payload.get("benchmark_symbol"))
    bench_bars = []
    if interval == "1d" and bench_sym != symbol:
        try:
            bench_bars = gateway.get_historical_bars(bench_sym, period=period) or []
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


@router.get("/validations")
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


@router.get("/validations/{report_id}")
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


@router.get("/experiments")
def api_list_experiments(
    strategy_id: Optional[str] = Query(default=None),
    status: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
):
    """Return the append-only experiment & parameter-search trial ledger."""
    return list_experiment_trials(strategy_id=strategy_id, status=status, limit=limit)


@router.delete("/experiments/{experiment_id}")
def api_delete_experiment_forbidden(experiment_id: int):
    """Hard immutability rule: research trials (including failures) can NEVER be deleted."""
    raise HTTPException(
        status_code=405,
        detail={
            "code": "APPEND_ONLY_IMMUTABLE",
            "message": f"研究试验记录 #{experiment_id} 受不可篡改多重检验审计保护，严禁删除失败或历史试验！",
        },
    )


@router.post("/versions/{version_id}/promote-shadow")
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


@router.post("/versions/{version_id}/approve-live")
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


@router.post("/versions/{version_id}/retire")
def api_retire_version(version_id: int, payload: Optional[Dict[str, Any]] = Body(default=None)):
    body = dict(payload or {})
    try:
        ver = retire_strategy_version(version_id, reason=str(body.get("reason") or "人工主动淘汰下线"))
        return {"version": ver}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "NOT_FOUND", "message": str(exc)})


@router.post("/drift/check")
def api_trigger_drift_check(payload: Optional[Dict[str, Any]] = Body(default=None)):
    body = dict(payload or {})
    notify = bool(body.get("dispatch_notifications", True))
    return evaluate_strategy_drift_and_health(dispatch_notifications=notify)
