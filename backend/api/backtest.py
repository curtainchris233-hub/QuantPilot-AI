import hashlib
import json
import logging
import uuid

from fastapi import APIRouter, HTTPException, Body, Request
from fastapi.encoders import jsonable_encoder
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone
from backtest.engine import BacktestEngine
from backtest.factor_availability import build_strategy_factor_availability
from backtest.strategies import get_available_strategies
from backtest.validator import run_batch_strategy_scan, run_walk_forward_validation
from data_gateway.gateway import PERIOD_SPECS, gateway
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from config import settings
from schemas.backtest import (
    BacktestRuntimeHealthResponse,
    BacktestRunResponse,
    BatchValidateResponse,
    CashParkingResponse,
    MonteCarloResponse,
    ParamHeatmapResponse,
    StrategySpecItem,
    WalkForwardResponse,
)
from backtest.runtime_health import (
    BacktestRuntimeError,
    ensure_backtest_runtime,
    probe_backtest_runtime,
)

router = APIRouter(prefix="/api/backtest", tags=["Strategy & Backtest"])
logger = logging.getLogger(__name__)

MAX_PERIOD = "5y"
SUPPORTED_BACKTEST_PERIODS = frozenset(PERIOD_SPECS)


def _normalize_backtest_period(raw: Any, *, default: str = "1y") -> str:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        period = default
    elif isinstance(raw, str):
        period = raw.strip().lower()
    else:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_PERIOD", "message": "回测区间必须是文本格式。"},
        )
    if period not in SUPPORTED_BACKTEST_PERIODS:
        supported = ", ".join(sorted(SUPPORTED_BACKTEST_PERIODS))
        raise HTTPException(
            status_code=400,
            detail={
                "code": "INVALID_PERIOD",
                "message": f"不支持的回测区间 {raw!r}；可用区间：{supported}。",
            },
        )
    return period


def _backtest_workflow(result_id: str, data_as_of: Optional[str], *, next_stage: str = "OUT_OF_SAMPLE_VALIDATION") -> Dict[str, Any]:
    return {
        "result_id": result_id,
        "completed_stage": "HISTORICAL_BACKTEST",
        "next_stage": next_stage,
        "next_stage_allowed": True,
        "basis": "本次真实回测已产出非空净值与可复算数据；下一阶段仍需独立任务通过后才能继续。",
        "data_as_of": data_as_of,
    }


@router.get(
    "/runtime-health",
    response_model=BacktestRuntimeHealthResponse,
    response_model_exclude_unset=True,
)
def backtest_runtime_health(force: bool = False):
    """Report whether the isolated Python environment can execute real backtests."""
    return probe_backtest_runtime(force=force)


@router.get(
    "/strategies",
    response_model=List[StrategySpecItem],
    response_model_exclude_unset=True,
)
def list_strategies():
    """
    List all registered backtest strategies and full institutional specifications.
    """
    strats = get_available_strategies()
    return [
        {
            "id": k,
            "name": v["name"],
            "description": v["description"],
            "default_params": v["default_params"],
            "family": v.get("family"),
            "economic_rationale": v.get("economic_rationale"),
            "applicable_markets": v.get("applicable_markets"),
            "supported_intervals": v.get("supported_intervals"),
            "risk_budget_pct": v.get("risk_budget_pct"),
            "execution_conditions": v.get("execution_conditions"),
            "invalidation_conditions": v.get("invalidation_conditions"),
            "param_bounds": v.get("param_bounds"),
        }
        for k, v in strats.items()
    ]


def _resolve_benchmark_symbol(symbol: str, explicit_benchmark: Optional[str] = None) -> str:
    if explicit_benchmark and str(explicit_benchmark).strip():
        return str(explicit_benchmark).strip().upper()
    s = (symbol or "").strip().upper()
    if s.endswith((".SH", ".SS", ".SZ", ".BJ")):
        return "000300.SH"
    if s.endswith(".HK"):
        return "2800.HK"
    if "-" in s and any(s.endswith(q) for q in ("-USDT", "-USDC", "-USD", "-BTC")):
        return "BTC-USDT"
    from runtime_config import get_runtime_config

    return str(get_runtime_config().get("benchmark") or settings.DEFAULT_BENCHMARK).upper()


def _safe_log_experiment(request: Optional[Request] = None, **kwargs: Any) -> Optional[Dict[str, Any]]:
    if request is not None and not bool(getattr(request.state, "can_access_private_data", False)):
        return None
    try:
        from strategy_lab.registry import record_experiment_trial

        return record_experiment_trial(**kwargs)
    except Exception:
        return None


def _private_owner_scope(request: Request) -> str:
    if not bool(getattr(request.state, "can_access_private_data", False)):
        raise HTTPException(
            status_code=403,
            detail={"code": "ADMIN_ROLE_REQUIRED", "message": "该操作需要管理员登录。"},
        )
    role = str(getattr(request.state, "viewer_role", "") or "private").strip()
    tier = str(getattr(request.state, "access_tier", "") or "").strip()
    return f"{role}:{tier}" if tier else role


def _persist_result_artifact(
    request: Request,
    *,
    result_kind: str,
    result_uid: str,
    request_snapshot: Dict[str, Any],
    result: Dict[str, Any],
    data_as_of: Optional[str],
) -> None:
    if not bool(getattr(request.state, "can_access_private_data", False)):
        return
    from database import SessionLocal, ensure_backtest_result_tables
    from models.backtest_results import BacktestResultArtifact

    owner_id = _private_owner_scope(request)
    canonical_request = json.dumps(
        request_snapshot,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=str,
    )
    payload = json.dumps(
        jsonable_encoder(result),
        separators=(",", ":"),
        ensure_ascii=False,
    )
    try:
        ensure_backtest_result_tables()
        with SessionLocal() as db:
            row = BacktestResultArtifact(
                artifact_uid=result_uid,
                result_kind=result_kind,
                owner_id=owner_id,
                request_sha256=hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
                request_json=canonical_request,
                result_json=payload,
                data_as_of=data_as_of,
            )
            db.add(row)
            db.commit()
    except Exception as exc:
        logger.exception("Unable to persist %s artifact %s", result_kind, result_uid)
        raise HTTPException(
            status_code=503,
            detail={
                "code": "RESULT_PERSISTENCE_FAILED",
                "message": "回测已完成，但服务端无法保存可恢复结果；本次结果不标记为可续看。",
            },
        ) from exc


def _load_result_artifact(request: Request, *, result_kind: str, result_uid: str) -> Dict[str, Any]:
    from database import SessionLocal, ensure_backtest_result_tables
    from models.backtest_results import BacktestResultArtifact

    owner_id = _private_owner_scope(request)
    try:
        ensure_backtest_result_tables()
        with SessionLocal() as db:
            row = (
                db.query(BacktestResultArtifact)
                .filter(
                    BacktestResultArtifact.artifact_uid == result_uid,
                    BacktestResultArtifact.result_kind == result_kind,
                    BacktestResultArtifact.owner_id == owner_id,
                )
                .first()
            )
            if row is None:
                raise HTTPException(
                    status_code=404,
                    detail={
                        "code": "RESULT_NOT_FOUND",
                        "message": "该任务结果不存在、已过期，或不属于当前账户。",
                    },
                )
            return json.loads(row.result_json)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("Unable to load %s artifact %s", result_kind, result_uid)
        raise HTTPException(
            status_code=503,
            detail={
                "code": "RESULT_READ_FAILED",
                "message": "服务端暂时无法读取该任务结果。",
            },
        ) from exc


def build_backtest_research_verdict(
    metrics: Optional[Dict[str, Any]],
    *,
    period: Optional[str] = None,
) -> Dict[str, Any]:
    """Canonical 4-state post-backtest research verdict for immediate user decisioning (P1-04)."""
    m = metrics or {}
    trades = int(m.get("trade_count") or 0)
    ret = float(m.get("total_return_pct") or 0.0)
    sharpe = float(m.get("sharpe_ratio") or 0.0)
    dsr = float(m.get("deflated_sharpe_pct") or 0.0)
    mdd = abs(float(m.get("max_drawdown_pct") or 0.0))
    norm_period = str(period or "").strip().lower()

    if trades < 10:
        if norm_period in ("5y", "max"):
            summary_zh = f"当前 5 年区间内闭环成交仅 {trades} 笔（建议 ≥15 笔），统计显著性偏弱，建议切换多股组合回测或适当放宽入场条件以增加样本量。"
            next_step_zh = "切换至多股组合回测扩展标的样本，或执行未来行情滚动复验"
        elif norm_period == "2y":
            summary_zh = f"当前 2 年区间内闭环成交仅 {trades} 笔（建议 ≥15 笔），统计显著性偏弱，建议延长回测区间至 5 年，或改用多股组合回测扩展样本。"
            next_step_zh = "延长区间至 5 年，或执行未来行情滚动复验"
        else:
            summary_zh = f"当前区间闭环成交仅 {trades} 笔（建议 ≥15 笔），统计显著性偏弱，建议延长回测区间至 2 年或 5 年，或扩展多股组合检验。"
            next_step_zh = "延长区间至 2 年 / 5 年，或执行未来行情滚动复验"
        return {
            "code": "INSUFFICIENT_EVIDENCE",
            "label_zh": "样本证据不足",
            "tone": "warning",
            "summary_zh": summary_zh,
            "next_step_zh": next_step_zh,
            "can_send_to_shadow_sandbox": True,
            "requires_12_stage_for_formal": True,
        }
    if ret <= 0.0 or sharpe < 0.30 or mdd > 30.0:
        return {
            "code": "ELIMINATED_OR_BELOW_THRESHOLD",
            "label_zh": "不达标 / 建议淘汰或重设",
            "tone": "danger",
            "summary_zh": f"扣费净收益 {ret:+.2f}%、Sharpe {sharpe:.2f}、最大回撤 {mdd:.2f}%，风险调整后收益不具备正期望，不建议进入下一阶段。",
            "next_step_zh": "调整策略逻辑/风控边界，避免在原区间反复调参拟合",
            "can_send_to_shadow_sandbox": False,
            "requires_12_stage_for_formal": True,
        }
    if trades >= 15 and sharpe >= 0.80 and dsr >= 75.0 and mdd <= 22.0:
        return {
            "code": "READY_FOR_NEXT_STAGE_SIM",
            "label_zh": "建议进入 12 阶验真与影子验证",
            "tone": "positive",
            "summary_zh": f"扣费净收益 {ret:+.2f}%、Sharpe {sharpe:.2f}、去偏 DSR {dsr:.1f}%、成交 {trades} 笔，单标初筛达标，建议提交完整 12 阶验真或启动探索影子观察。",
            "next_step_zh": "前往「策略中心 → 验真与治理」执行独立保留集与压力测试",
            "can_send_to_shadow_sandbox": True,
            "requires_12_stage_for_formal": True,
        }
    return {
        "code": "CONTINUE_RESEARCH",
        "label_zh": "继续研究（需样本外稳健性复核）",
        "tone": "neutral",
        "summary_zh": f"扣费净收益 {ret:+.2f}%、Sharpe {sharpe:.2f}（DSR {dsr:.1f}%），具备初步边际但尚未达到高置信准入门槛，建议执行参数高原与蒙特卡洛检验。",
        "next_step_zh": "运行滚动 Walk-Forward 与参数敏感性扫描排查单点过拟合",
        "can_send_to_shadow_sandbox": True,
        "requires_12_stage_for_formal": True,
    }


@router.post(
    "/run",
    response_model=BacktestRunResponse,
    response_model_exclude_unset=True,
)
def run_backtest(request: Request, payload: Dict[str, Any] = Body(...)):
    """
    Executes a backtest with gate check, realistic market rules (`NEXT_OPEN` + taxes/lots/limits),
    and institutional metrics (Sharpe, DSR, Regime Split, Sortino, Calmar, 95% VaR, CVaR).
    """
    raw_symbol = str(payload.get("symbol", "")).upper().strip()
    if not raw_symbol:
        raise HTTPException(status_code=400, detail={"code": "MISSING_SYMBOL", "message": "请选择回测标的。"})
    try:
        symbol = resolve_symbol_identity(raw_symbol)["canonical"]
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": str(exc)}) from exc

    strategy_id = payload.get("strategy_id", "3d_multi_factor")
    params = payload.get("params", {}) or {}
    initial_capital = float(payload.get("initial_capital", 100000.0))
    period = _normalize_backtest_period(payload.get("period"), default="1y")
    interval = str(payload.get("interval") or "1d").strip().lower()
    commission = float(payload.get("commission", 1.0))
    slippage = float(payload.get("slippage_pct", 0.0005))
    stop_loss = float(payload.get("stop_loss_pct")) if payload.get("stop_loss_pct") else None
    take_profit = float(payload.get("take_profit_pct")) if payload.get("take_profit_pct") else None
    cooldown_bars = int(payload.get("cooldown_bars") or 0)
    trailing_stop = float(payload.get("trailing_stop_pct")) if payload.get("trailing_stop_pct") else None
    partial_tp = float(payload.get("partial_tp_pct")) if payload.get("partial_tp_pct") else None
    partial_tp_ratio = float(payload.get("partial_tp_ratio") or 0.5)
    closed_bars_only = bool(payload.get("closed_bars_only", False))
    source_id = str(payload.get("source_id") or "").strip() or None
    can_access_private_data = bool(getattr(request.state, "can_access_private_data", False))

    if initial_capital <= 0:
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_CAPITAL", "message": "初始资金必须大于 0。"},
        )

    if source_id == "USER_IMPORTED" and not can_access_private_data:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "ADMIN_ROLE_REQUIRED",
                "message": "该操作需要管理员登录。",
            },
        )
    if source_id and not can_access_private_data:
        from storage.local_market_store import public_snapshot_source_allowed

        market = resolve_symbol_identity(symbol)["market"]
        if not public_snapshot_source_allowed(
            source_id,
            market=market,
            capability_kind="bars",
        ):
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "DATA_SOURCE_NOT_AUTHORIZED",
                    "message": "该行情数据源尚未取得公开展示与生产使用授权。",
                },
            )

    try:
        runtime_health = ensure_backtest_runtime()
    except BacktestRuntimeError as exc:
        raise HTTPException(
            status_code=503,
            detail={
                "code": exc.code,
                "message": str(exc),
                "runtime": exc.health,
            },
        ) from exc

    request_snapshot = {
        "symbol": symbol,
        "strategy_id": strategy_id,
        "params": params,
        "initial_capital": initial_capital,
        "period": period,
        "interval": interval,
        "commission": commission,
        "slippage_pct": slippage,
        "stop_loss_pct": stop_loss,
        "take_profit_pct": take_profit,
        "cooldown_bars": cooldown_bars,
        "trailing_stop_pct": trailing_stop,
        "partial_tp_pct": partial_tp,
        "partial_tp_ratio": partial_tp_ratio,
        "closed_bars_only": closed_bars_only,
        "requested_at": datetime.now(timezone.utc).isoformat(),
    }

    adjustment = str(payload.get("adjustment") or "raw").strip()
    if source_id:
        request_snapshot["source_id"] = source_id
        from storage.local_market_store import local_market_store

        snap = local_market_store.query_snapshot(
            symbol,
            interval=interval,
            adjustment=adjustment,
            source_id=source_id,
            include_user_imported=can_access_private_data,
            public_only=not can_access_private_data,
        )
        bars = list(snap["bars"]) if snap and snap.get("bars") else []
    else:
        if interval in ("1d", "1D", ""):
            bars = gateway.get_historical_bars(symbol, period=period)
        else:
            bars = gateway.get_historical_bars(symbol, period=period, interval=interval)

    if closed_bars_only and bars:
        bars = [
            b
            for b in bars
            if bool(
                b.get("closed")
                if ("closed" in b and b["closed"] is not None)
                else b.get("is_closed", True)
            )
        ]

    if not bars:
        raise HTTPException(
            status_code=400,
            detail={"code": "NO_BARS", "message": f"未取得 {symbol} 的历史行情，无法回测。"},
        )

    benchmark_symbol = _resolve_benchmark_symbol(symbol, payload.get("benchmark_symbol"))
    benchmark_bars = []
    benchmark_error = None
    benchmark_mode = "MARKET_INDEX"
    if symbol == benchmark_symbol:
        # Target symbol IS the market benchmark (e.g. BTC-USDT, SPY, 000300.SH, 2800.HK):
        # compare strategy active timing directly against buy-and-hold of itself!
        benchmark_bars = list(bars)
        benchmark_mode = "SELF_BUY_AND_HOLD"
    else:
        try:
            benchmark_bars = gateway.get_historical_bars(benchmark_symbol, period=period) or []
        except Exception as e:  # pragma: no cover - upstream failure
            benchmark_error = str(e)
            benchmark_bars = []
        if not benchmark_bars and benchmark_symbol == "000300.SH" and symbol != "510300.SH":
            try:
                alt_bars = gateway.get_historical_bars("510300.SH", period=period) or []
                if alt_bars:
                    benchmark_symbol = "510300.SH"
                    benchmark_bars = alt_bars
                    benchmark_error = None
            except Exception:
                pass
    if not benchmark_bars:
        benchmark_error = benchmark_error or "指数基准行情不可用"

    cum_trials = 1
    if bool(getattr(request.state, "can_access_private_data", False)):
        try:
            from strategy_lab.registry import get_cumulative_trials

            cum_trials = get_cumulative_trials(strategy_id) + 1
        except Exception:
            pass

    max_bar_volume_pct = float(payload.get("max_bar_volume_pct") or 0.05)

    result = BacktestEngine.run_backtest(
        symbol=symbol,
        bars=bars,
        interval=interval,
        strategy_id=strategy_id,
        strategy_params=params,
        initial_capital=initial_capital,
        commission_per_trade=commission,
        slippage_pct=slippage,
        stop_loss_pct=stop_loss,
        take_profit_pct=take_profit,
        benchmark_bars=benchmark_bars,
        benchmark_symbol=benchmark_symbol if benchmark_bars else None,
        cooldown_bars=cooldown_bars,
        trailing_stop_pct=trailing_stop,
        partial_tp_pct=partial_tp,
        partial_tp_ratio=partial_tp_ratio,
        closed_bars_only=closed_bars_only,
        max_bar_volume_pct=max_bar_volume_pct,
        n_trials=cum_trials,
    )

    if not result["success"]:
        gate = result.get("gate_error", {}) or {}
        _safe_log_experiment(
            request,
            strategy_id=strategy_id,
            experiment_type="SINGLE_BACKTEST",
            symbol=symbol,
            timeframe=interval,
            params=params,
            trial_count_added=1,
            status="FAIL",
            failure_reasons=[gate.get("reason") or "GATE_FAILED"],
        )
        raise HTTPException(
            status_code=422,
            detail={
                "code": "GATE_FAILED",
                "message": gate.get("reason", "回测前置校验未通过"),
                "gate": gate,
            },
        )

    m = result.get("metrics") or {}
    exp_logged = _safe_log_experiment(
        request,
        strategy_id=strategy_id,
        experiment_type="SINGLE_BACKTEST",
        symbol=symbol,
        timeframe=interval,
        params=params,
        trial_count_added=1,
        net_return_pct=m.get("total_return_pct"),
        sharpe_ratio=m.get("sharpe_ratio"),
        dsr_pct=m.get("deflated_sharpe_pct"),
        max_drawdown_pct=m.get("max_drawdown_pct"),
        trade_count=int(m.get("trade_count") or 0),
        status="EXPLORATORY",
    )
    result["experiment_trial"] = exp_logged
    result["request"] = request_snapshot
    result["benchmark_mode"] = benchmark_mode
    result["benchmark_error"] = benchmark_error
    result["research_verdict"] = build_backtest_research_verdict(m, period=period)
    result["completed_at"] = datetime.now(timezone.utc).isoformat()
    result_id = f"bt_{uuid.uuid4().hex[:16]}"
    data_as_of = str(bars[-1].get("date") or bars[-1].get("label") or "")[:19] or None
    canonical_request = json.dumps(request_snapshot, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    result["result_id"] = result_id
    result["execution_stage"] = "HISTORICAL_BACKTEST"
    result["data_as_of"] = data_as_of
    result["factor_availability"] = build_strategy_factor_availability(
        strategy_id,
        bars,
        data_as_of=data_as_of,
    )
    result["runtime"] = {
        key: runtime_health.get(key)
        for key in ("status", "checked_at_utc", "python_version", "dependencies")
    }
    result["data_contract"] = {
        "input_sha256": hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        "data_as_of": data_as_of,
        "execution_rule": "NEXT_OPEN" if not closed_bars_only else "CLOSED_BARS_ONLY_NEXT_OPEN",
        "bar_count": len(bars),
        "historical_only": True,
        "synthetic_results": False,
        "costs_applied": True,
    }
    result["workflow"] = _backtest_workflow(result_id, data_as_of)
    _persist_result_artifact(
        request,
        result_kind="BACKTEST",
        result_uid=result_id,
        request_snapshot=request_snapshot,
        result=result,
        data_as_of=data_as_of,
    )
    return result


@router.get(
    "/results/{result_id}",
    response_model=BacktestRunResponse,
    response_model_exclude_unset=True,
)
def get_backtest_result(request: Request, result_id: str):
    """Read the exact persisted backtest result; never rerun a task on refresh."""
    return _load_result_artifact(request, result_kind="BACKTEST", result_uid=result_id)


@router.post(
    "/walk-forward",
    response_model=WalkForwardResponse,
    response_model_exclude_unset=True,
)
def api_walk_forward(request: Request, payload: Dict[str, Any] = Body(...)):
    """Run rolling Walk-Forward In-Sample -> Out-of-Sample validation to detect overfitting."""
    raw_symbol = str(payload.get("symbol", "")).upper().strip()
    if not raw_symbol:
        raise HTTPException(status_code=400, detail={"code": "MISSING_SYMBOL", "message": "请选择验证标的。"})
    try:
        symbol = resolve_symbol_identity(raw_symbol)["canonical"]
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": str(exc)}) from exc

    strategy_id = str(payload.get("strategy_id") or "chanlun_structure")
    period = _normalize_backtest_period(payload.get("period"), default="2y")
    n_splits = max(2, min(int(payload.get("n_splits") or 3), 4))
    stop_loss = float(payload.get("stop_loss_pct")) if payload.get("stop_loss_pct") else 0.06
    take_profit = float(payload.get("take_profit_pct")) if payload.get("take_profit_pct") else 0.15
    cooldown_bars = int(payload.get("cooldown_bars") or 0)
    trailing_stop = float(payload.get("trailing_stop_pct")) if payload.get("trailing_stop_pct") else None
    partial_tp = float(payload.get("partial_tp_pct")) if payload.get("partial_tp_pct") else None
    partial_tp_ratio = float(payload.get("partial_tp_ratio") or 0.5)
    closed_bars_only = bool(payload.get("closed_bars_only", True))
    initial_capital = float(payload.get("initial_capital") or 100000.0)
    commission = float(payload.get("commission") or 1.0)
    slippage_pct = float(payload.get("slippage_pct") or 0.0005)
    params = payload.get("params") or {}

    bars = gateway.get_historical_bars(symbol, period=period)
    if closed_bars_only and bars:
        bars = [
            b
            for b in bars
            if bool(
                b.get("closed")
                if ("closed" in b and b["closed"] is not None)
                else b.get("is_closed", True)
            )
        ]
    if not bars:
        raise HTTPException(
            status_code=400,
            detail={"code": "NO_BARS", "message": f"未取得 {symbol} 的历史行情，无法执行样本外检验。"},
        )

    res = run_walk_forward_validation(
        symbol=symbol,
        bars=bars,
        strategy_id=strategy_id,
        strategy_params=params,
        initial_capital=initial_capital,
        commission_per_trade=commission,
        slippage_pct=slippage_pct,
        stop_loss_pct=stop_loss,
        take_profit_pct=take_profit,
        cooldown_bars=cooldown_bars,
        trailing_stop_pct=trailing_stop,
        partial_tp_pct=partial_tp,
        partial_tp_ratio=partial_tp_ratio,
        n_splits=n_splits,
    )
    wsum = res.get("summary") or {}
    _safe_log_experiment(
        request,
        strategy_id=strategy_id,
        experiment_type="WALK_FORWARD",
        symbol=symbol,
        params=params,
        trial_count_added=1,
        oos_return_pct=wsum.get("avg_oos_return_pct"),
        oos_sharpe_ratio=wsum.get("avg_oos_sharpe"),
        max_drawdown_pct=wsum.get("worst_oos_drawdown_pct"),
        trade_count=int(wsum.get("total_oos_trades") or 0),
        status="PASS" if res.get("verdict") == "EXPECTANCY_PASS" else "FAIL",
        failure_reasons=[] if res.get("verdict") == "EXPECTANCY_PASS" else [str(res.get("verdict") or "WFO_FAIL")],
    )
    result_id = f"wf_{uuid.uuid4().hex[:16]}"
    res["period"] = period
    res["result_id"] = result_id
    data_as_of = str(bars[-1].get("date") or bars[-1].get("label") or "")[:19] or None
    res["request"] = {
        "symbol": symbol,
        "strategy_id": strategy_id,
        "period": period,
        "interval": "1d",
        "params": params,
        "n_splits": n_splits,
        "initial_capital": initial_capital,
        "commission": commission,
        "slippage_pct": slippage_pct,
        "stop_loss_pct": stop_loss,
        "take_profit_pct": take_profit,
        "cooldown_bars": cooldown_bars,
        "trailing_stop_pct": trailing_stop,
        "partial_tp_pct": partial_tp,
        "partial_tp_ratio": partial_tp_ratio,
        "closed_bars_only": closed_bars_only,
        "data_as_of": data_as_of,
        "bar_count": len(bars),
        "engine_version": settings.APP_VERSION,
    }
    res["factor_availability"] = build_strategy_factor_availability(
        strategy_id,
        bars,
        data_as_of=data_as_of,
    )
    res["completed_at"] = datetime.now(timezone.utc).isoformat()
    _persist_result_artifact(
        request,
        result_kind="WALK_FORWARD",
        result_uid=result_id,
        request_snapshot=res["request"],
        result=res,
        data_as_of=data_as_of,
    )
    return res


@router.get(
    "/walk-forward/results/{result_id}",
    response_model=WalkForwardResponse,
    response_model_exclude_unset=True,
)
def get_walk_forward_result(request: Request, result_id: str):
    """Read the exact persisted walk-forward result without recomputing folds."""
    return _load_result_artifact(request, result_kind="WALK_FORWARD", result_uid=result_id)


@router.post(
    "/batch-validate",
    response_model=BatchValidateResponse,
    response_model_exclude_unset=True,
)
def api_batch_validate(request: Request, payload: Dict[str, Any] = Body(...)):
    """Batch-run a strategy across multiple symbols and compute Ledoit-Wolf Risk-Parity portfolio weights."""
    raw_symbols = payload.get("symbols")
    symbols: List[str] = []
    if isinstance(raw_symbols, str):
        symbols = [x.strip().upper() for x in raw_symbols.replace("，", ",").split(",") if x.strip()]
    elif isinstance(raw_symbols, list):
        symbols = [str(x).strip().upper() for x in raw_symbols if str(x).strip()]

    if not symbols:
        if request.state.can_access_private_data:
            from intelligence.workbench_service import get_watchlist

            symbols = [item["canonical_symbol"] for item in get_watchlist()["items"]][:8]
        else:
            symbols = settings.DEFAULT_UNIVERSE[:8]

    cleaned_symbols: List[str] = []
    for sym in symbols[:10]:
        try:
            cleaned_symbols.append(resolve_symbol_identity(sym)["canonical"])
        except InvalidSymbolError:
            continue

    cleaned_symbols = list(dict.fromkeys(cleaned_symbols))
    if not cleaned_symbols:
        raise HTTPException(status_code=400, detail={"code": "NO_SYMBOLS", "message": "未提供有效标的代码列表。"})

    strategy_id = str(payload.get("strategy_id") or "chanlun_structure")
    period = _normalize_backtest_period(payload.get("period"), default="1y")
    stop_loss = float(payload.get("stop_loss_pct")) if payload.get("stop_loss_pct") else 0.06
    take_profit = float(payload.get("take_profit_pct")) if payload.get("take_profit_pct") else 0.15
    cooldown_bars = int(payload.get("cooldown_bars") or 0)
    trailing_stop = float(payload.get("trailing_stop_pct")) if payload.get("trailing_stop_pct") else None
    partial_tp = float(payload.get("partial_tp_pct")) if payload.get("partial_tp_pct") else None

    symbol_bars: Dict[str, List[Dict[str, Any]]] = {}
    for sym in cleaned_symbols:
        try:
            symbol_bars[sym] = gateway.get_historical_bars(sym, period=period) or []
        except Exception:
            symbol_bars[sym] = []

    params = payload.get("params") or {}
    res = run_batch_strategy_scan(
        symbol_bars=symbol_bars,
        strategy_id=strategy_id,
        strategy_params=params,
        initial_capital=float(payload.get("initial_capital") or 100000.0),
        commission_per_trade=float(payload.get("commission") or 1.0),
        slippage_pct=float(payload.get("slippage_pct") or 0.0005),
        stop_loss_pct=stop_loss,
        take_profit_pct=take_profit,
        cooldown_bars=cooldown_bars,
        trailing_stop_pct=trailing_stop,
        partial_tp_pct=partial_tp,
    )
    _safe_log_experiment(
        request,
        strategy_id=strategy_id,
        experiment_type="BATCH_SCAN",
        symbol=cleaned_symbols[0],
        params=params,
        trial_count_added=max(1, len(cleaned_symbols)),
        status="EXPLORATORY",
        summary={"symbols": cleaned_symbols, "succeeded_count": res.get("succeeded_count")},
    )
    res["period"] = period
    res["completed_at"] = datetime.now(timezone.utc).isoformat()
    return res


@router.post(
    "/cash-parking",
    response_model=CashParkingResponse,
    response_model_exclude_unset=True,
)
def api_cash_parking_backtest(request: Request, payload: Dict[str, Any] = Body(...)):
    """Run zero-lookahead Core-Satellite SMA200 Dynamic Cash-Parking (`single` or `rotation`)."""
    from backtest.cash_parking import default_parking_symbol_for_market, run_cash_parking_backtest

    mode = str(payload.get("mode") or "single").strip().lower()
    if mode not in ("single", "rotation"):
        raise HTTPException(
            status_code=400,
            detail={"code": "INVALID_MODE", "message": "停泊模式必须为 single 或 rotation。"},
        )

    period = _normalize_backtest_period(payload.get("period"), default="2y")
    initial_capital = float(payload.get("initial_capital") or 100000.0)
    if initial_capital <= 0:
        raise HTTPException(status_code=400, detail={"code": "INVALID_CAPITAL", "message": "初始资金必须大于 0。"})

    sma_window = int(payload.get("sma_window") or 200)
    rf_annual = float(payload.get("risk_free_annual_pct") or 0.0)
    commission = float(payload.get("commission") or 1.0)
    slippage = float(payload.get("slippage_pct") or 0.0005)
    stop_loss = float(payload.get("stop_loss_pct")) if payload.get("stop_loss_pct") else 0.06
    take_profit = float(payload.get("take_profit_pct")) if payload.get("take_profit_pct") else 0.15
    cooldown_bars = int(payload.get("cooldown_bars") or 0)
    trailing_stop = float(payload.get("trailing_stop_pct")) if payload.get("trailing_stop_pct") else None
    partial_tp = float(payload.get("partial_tp_pct")) if payload.get("partial_tp_pct") else None
    closed_bars_only = bool(payload.get("closed_bars_only", False))

    parking_fetch_period = "5y" if period in ("2y", "3y", "5y") else "2y"

    if mode == "rotation":
        raw_sats = payload.get("satellite_symbols") or []
        if isinstance(raw_sats, str):
            sats = [s.strip().upper() for s in raw_sats.replace("，", ",").split(",") if s.strip()]
        elif isinstance(raw_sats, list):
            sats = [str(s).strip().upper() for s in raw_sats if str(s).strip()]
        else:
            sats = []
        cleaned_sats: List[str] = []
        for sym in sats[:10]:
            try:
                cleaned_sats.append(resolve_symbol_identity(sym)["canonical"])
            except InvalidSymbolError:
                continue
        cleaned_sats = list(dict.fromkeys(cleaned_sats))
        if not cleaned_sats:
            raise HTTPException(
                status_code=400,
                detail={"code": "NO_SATELLITES", "message": "请至少提供 1 只有效的卫星轮动标的。"},
            )
        park_sym_raw = str(payload.get("parking_symbol") or "").strip().upper()
        park_sym = (
            resolve_symbol_identity(park_sym_raw)["canonical"]
            if park_sym_raw
            else default_parking_symbol_for_market(cleaned_sats[0])
        )
        sat_map: Dict[str, List[Dict[str, Any]]] = {}
        for sym in cleaned_sats:
            try:
                sat_map[sym] = gateway.get_historical_bars(sym, period=period) or []
            except Exception:
                sat_map[sym] = []
        try:
            p_bars = gateway.get_historical_bars(park_sym, period=parking_fetch_period) or []
        except Exception:
            p_bars = []

        try:
            res = run_cash_parking_backtest(
                mode="rotation",
                satellite_bars_map=sat_map,
                parking_symbol=park_sym,
                parking_bars=p_bars,
                sma_window=sma_window,
                top_k=int(payload.get("top_k") or 2),
                rebalance_days=int(payload.get("rebalance_days") or 10),
                risk_free_annual_pct=rf_annual,
                initial_capital=initial_capital,
                commission_per_trade=commission,
                slippage_pct=slippage,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"code": "INVALID_PARAM", "message": str(exc)})
    else:
        sym_raw = str(payload.get("symbol") or "").strip().upper()
        if not sym_raw:
            raise HTTPException(status_code=400, detail={"code": "MISSING_SYMBOL", "message": "请选择卫星回测标的。"})
        try:
            symbol = resolve_symbol_identity(sym_raw)["canonical"]
        except InvalidSymbolError as exc:
            raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": str(exc)})

        park_sym_raw = str(payload.get("parking_symbol") or "").strip().upper()
        try:
            park_sym = (
                resolve_symbol_identity(park_sym_raw)["canonical"]
                if park_sym_raw
                else default_parking_symbol_for_market(symbol)
            )
        except InvalidSymbolError as exc:
            raise HTTPException(status_code=400, detail={"code": "INVALID_PARKING_SYMBOL", "message": str(exc)})

        sat_bars = gateway.get_historical_bars(symbol, period=period) or []
        if not sat_bars:
            raise HTTPException(
                status_code=400,
                detail={"code": "NO_BARS", "message": f"未取得 {symbol} 的历史行情，无法执行底仓停泊回测。"},
            )
        try:
            p_bars = gateway.get_historical_bars(park_sym, period=parking_fetch_period) or []
        except Exception:
            p_bars = []

        try:
            res = run_cash_parking_backtest(
                mode="single",
                symbol=symbol,
                bars=sat_bars,
                parking_symbol=park_sym,
                parking_bars=p_bars,
                strategy_id=str(payload.get("strategy_id") or "chanlun_structure"),
                strategy_params=payload.get("params") or {},
                sma_window=sma_window,
                risk_free_annual_pct=rf_annual,
                initial_capital=initial_capital,
                commission_per_trade=commission,
                slippage_pct=slippage,
                stop_loss_pct=stop_loss,
                take_profit_pct=take_profit,
                cooldown_bars=cooldown_bars,
                trailing_stop_pct=trailing_stop,
                partial_tp_pct=partial_tp,
                closed_bars_only=closed_bars_only,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"code": "INVALID_PARAM", "message": str(exc)})

    if not res.get("success"):
        gate = res.get("gate_error") or {}
        raise HTTPException(
            status_code=422,
            detail={"code": "GATE_FAILED", "message": gate.get("reason", "底仓停泊前置校验未通过"), "gate": gate},
        )
    pm = res.get("parked_metrics") or {}
    _safe_log_experiment(
        request,
        strategy_id=str(res.get("strategy_id") or "rotation_cash_parking"),
        experiment_type="CASH_PARKING",
        symbol=str(res.get("symbol") or "PORTFOLIO"),
        params=payload.get("params") or {},
        trial_count_added=1,
        net_return_pct=pm.get("total_return_pct"),
        sharpe_ratio=pm.get("sharpe_ratio"),
        max_drawdown_pct=pm.get("max_drawdown_pct"),
        status="EXPLORATORY",
    )
    res["period"] = period
    res["completed_at"] = datetime.now(timezone.utc).isoformat()
    return res


@router.post(
    "/param-heatmap",
    response_model=ParamHeatmapResponse,
    response_model_exclude_unset=True,
)
def api_param_heatmap(request: Request, payload: Dict[str, Any] = Body(...)):
    """Run bounded 2D parameter plateau scan (`<= 81` cells) with anti-overfit spike detection."""
    from backtest.robustness import run_2d_param_heatmap

    sym_raw = str(payload.get("symbol") or "").strip().upper()
    if not sym_raw:
        raise HTTPException(status_code=400, detail={"code": "MISSING_SYMBOL", "message": "请选择回测标的。"})
    try:
        symbol = resolve_symbol_identity(sym_raw)["canonical"]
    except InvalidSymbolError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": str(exc)})

    period = _normalize_backtest_period(payload.get("period"), default="2y")
    bars = gateway.get_historical_bars(symbol, period=period) or []
    if not bars:
        raise HTTPException(
            status_code=400,
            detail={"code": "NO_BARS", "message": f"未取得 {symbol} 的历史行情，无法生成参数高原热力图。"},
        )

    strat_id = str(payload.get("strategy_id") or "ma_trend_cross")
    base_params = payload.get("params") or {}
    try:
        res = run_2d_param_heatmap(
            symbol=symbol,
            bars=bars,
            strategy_id=strat_id,
            base_params=base_params,
            x_param=payload.get("x_param"),
            x_values=payload.get("x_values"),
            y_param=payload.get("y_param"),
            y_values=payload.get("y_values"),
            initial_capital=float(payload.get("initial_capital") or 100000.0),
            commission_per_trade=float(payload.get("commission") or 1.0),
            slippage_pct=float(payload.get("slippage_pct") or 0.0005),
            stop_loss_pct=float(payload.get("stop_loss_pct")) if payload.get("stop_loss_pct") else 0.06,
            take_profit_pct=float(payload.get("take_profit_pct")) if payload.get("take_profit_pct") else 0.15,
            cooldown_bars=int(payload.get("cooldown_bars") or 0),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_GRID", "message": str(exc)})

    rec = res.get("recommended_cell") or {}
    _safe_log_experiment(
        request,
        strategy_id=strat_id,
        experiment_type="PARAM_GRID",
        symbol=symbol,
        params=base_params,
        trial_count_added=max(1, int(res.get("valid_trials_count") or 1)),
        net_return_pct=rec.get("total_return_pct"),
        oos_return_pct=rec.get("oos_return_pct"),
        sharpe_ratio=rec.get("sharpe_ratio"),
        oos_sharpe_ratio=rec.get("oos_sharpe_ratio"),
        max_drawdown_pct=rec.get("max_drawdown_pct"),
        trade_count=int(rec.get("trade_count") or 0),
        status="PASS" if res.get("verdict") == "ROBUST_SURFACE" else "FAIL",
        failure_reasons=[] if res.get("verdict") == "ROBUST_SURFACE" else [str(res.get("verdict"))],
        summary={"counts": res.get("counts"), "plateau_ratio_pct": res.get("plateau_ratio_pct")},
    )
    res["period"] = period
    res["completed_at"] = datetime.now(timezone.utc).isoformat()
    return res


@router.post(
    "/monte-carlo",
    response_model=MonteCarloResponse,
    response_model_exclude_unset=True,
)
def api_monte_carlo(payload: Dict[str, Any] = Body(...)):
    """Run vectorized Monte Carlo trade-order, slippage & missed-trade stress test (`50..2000` sims)."""
    from backtest.robustness import run_monte_carlo_stress

    initial_capital = float(payload.get("initial_capital") or 100000.0)
    trades = payload.get("trades")
    symbol = str(payload.get("symbol") or "").strip().upper()
    strategy_id = str(payload.get("strategy_id") or "chanlun_structure")

    if not isinstance(trades, list):
        if not symbol:
            raise HTTPException(
                status_code=400,
                detail={"code": "MISSING_INPUT", "message": "请传入成交列表 trades 或指定回测标的 symbol。"},
            )
        try:
            symbol = resolve_symbol_identity(symbol)["canonical"]
        except InvalidSymbolError as exc:
            raise HTTPException(status_code=400, detail={"code": "INVALID_SYMBOL", "message": str(exc)})
        period = _normalize_backtest_period(payload.get("period"), default="2y")
        bars = gateway.get_historical_bars(symbol, period=period) or []
        if not bars:
            raise HTTPException(status_code=400, detail={"code": "NO_BARS", "message": f"未取得 {symbol} 历史行情。"})
        bt = BacktestEngine.run_backtest(
            symbol=symbol,
            bars=bars,
            strategy_id=strategy_id,
            strategy_params=payload.get("params") or {},
            initial_capital=initial_capital,
            commission_per_trade=float(payload.get("commission") or 1.0),
            slippage_pct=float(payload.get("slippage_pct") or 0.0005),
            stop_loss_pct=float(payload.get("stop_loss_pct")) if payload.get("stop_loss_pct") else 0.06,
            take_profit_pct=float(payload.get("take_profit_pct")) if payload.get("take_profit_pct") else 0.15,
            cooldown_bars=int(payload.get("cooldown_bars") or 0),
        )
        if not bt.get("success"):
            gate = bt.get("gate_error") or {}
            raise HTTPException(status_code=422, detail={"code": "GATE_FAILED", "message": gate.get("reason", "回测未通过")})
        trades = bt["trades"]

    try:
        res = run_monte_carlo_stress(
            trades=trades,
            initial_capital=initial_capital,
            n_sims=int(payload.get("n_sims") or 600),
            slippage_shock_bps=float(payload.get("slippage_shock_bps") if payload.get("slippage_shock_bps") is not None else 10.0),
            skip_prob=float(payload.get("skip_prob") if payload.get("skip_prob") is not None else 0.05),
            dd_threshold_pct=float(payload.get("dd_threshold_pct") or 20.0),
            seed=int(payload.get("seed") or 42),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "INVALID_MONTE_CARLO_PARAMS", "message": str(exc)})

    res["symbol"] = symbol or None
    res["strategy_id"] = strategy_id
    res["completed_at"] = datetime.now(timezone.utc).isoformat()
    return res
