"""Immutable Strategy Registry, Append-Only Experiment Ledger, Drift Monitor & Leaderboard Triage (`v4.1.0`)."""

from __future__ import annotations

import hashlib
import inspect
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from backtest.strategies import BaseStrategy, get_available_strategies
from data_gateway.symbols import resolve_symbol_identity
from database import SessionLocal, ensure_bot_tables, ensure_monitor_tables, ensure_shadow_tables, ensure_strategy_tables
from models.bot import TradingBot
from models.shadow import ShadowSession, ShadowTrade
from models.strategy_registry import (
    StrategyDriftEvent,
    StrategyExperiment,
    StrategyValidationReport,
    StrategyVersion,
)
from strategy_lab.indicators import normalize_market_code

logger = logging.getLogger(__name__)

# Frozen institutional admission thresholds (locked on StrategyVersion before Holdout runs)
DEFAULT_FROZEN_THRESHOLDS: Dict[str, Any] = {
    "min_oos_trades_1d": 20,
    "min_oos_trades_60m": 30,
    "min_oos_sharpe": 0.60,
    "min_dsr_pct": 90.0,
    "max_pbo": 0.35,
    "min_stress_2x_return_pct": 0.0,
    "max_lookahead_flips": 0,
    "min_shadow_days": 14,
    "min_shadow_trades": 10,
    "max_return_drift_pct": 12.0,
    "max_dd_excess_pct": 5.0,
}

FORMAL_SIGNAL_STATES = frozenset({"VALIDATED", "SHADOW_RUNNING", "SHADOW_PASSED", "APPROVED_LIVE"})


def _utc_naive_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).isoformat()


def _parse_json(raw: Optional[str], fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def _canonical_json(obj: Any) -> str:
    return json.dumps(obj or {}, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def compute_strategy_code_hash(strat_cls: type[BaseStrategy]) -> str:
    """Compute SHA-256 hash of strategy class source code so any logic edit creates a new version."""
    try:
        src = inspect.getsource(strat_cls)
    except (OSError, TypeError):
        src = f"{strat_cls.__module__}.{strat_cls.__qualname__}"
    return hashlib.sha256(src.encode("utf-8")).hexdigest()


def compute_params_hash(params: Optional[Dict[str, Any]], timeframe: str = "1d") -> str:
    payload = {"timeframe": str(timeframe or "1d").lower(), "params": params or {}}
    return hashlib.sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def serialize_strategy_version(row: StrategyVersion) -> Dict[str, Any]:
    return {
        "id": row.id,
        "strategy_id": row.strategy_id,
        "strategy_name": row.strategy_name,
        "version": row.version,
        "version_tag": row.version_tag,
        "code_hash": row.code_hash,
        "params_hash": row.params_hash,
        "params": _parse_json(row.params_json, {}),
        "family": row.family,
        "economic_rationale": row.economic_rationale,
        "applicable_markets": _parse_json(row.applicable_markets_json, []),
        "timeframe": row.timeframe,
        "param_bounds": _parse_json(row.param_bounds_json, {}),
        "risk_budget_pct": float(row.risk_budget_pct or 1.0),
        "execution_conditions": row.execution_conditions,
        "invalidation_conditions": row.invalidation_conditions,
        "frozen_thresholds": _parse_json(row.frozen_thresholds_json, DEFAULT_FROZEN_THRESHOLDS),
        "thresholds_frozen": bool(row.thresholds_frozen),
        "lifecycle_state": row.lifecycle_state,
        "can_emit_formal_signal": row.lifecycle_state in FORMAL_SIGNAL_STATES,
        "can_trade_live": row.lifecycle_state == "APPROVED_LIVE",
        "target_symbol": row.target_symbol,
        "target_market": row.target_market,
        "expected_metrics": _parse_json(row.expected_metrics_json, None),
        "latest_validation_id": row.latest_validation_id,
        "linked_shadow_session_id": row.linked_shadow_session_id,
        "holdout_eval_count": int(row.holdout_eval_count or 0),
        "approved_by": row.approved_by,
        "approved_at": _iso_utc(row.approved_at),
        "approval_note": row.approval_note,
        "retired_reason": row.retired_reason,
        "created_at": _iso_utc(row.created_at),
        "updated_at": _iso_utc(row.updated_at),
    }


def serialize_experiment(row: StrategyExperiment) -> Dict[str, Any]:
    return {
        "id": row.id,
        "experiment_uid": row.experiment_uid,
        "strategy_id": row.strategy_id,
        "strategy_version_id": row.strategy_version_id,
        "experiment_type": row.experiment_type,
        "symbol": row.symbol,
        "market": row.market,
        "timeframe": row.timeframe,
        "params": _parse_json(row.params_json, {}),
        "trial_count_added": int(row.trial_count_added or 1),
        "cumulative_trials": int(row.cumulative_trials or 1),
        "net_return_pct": row.net_return_pct,
        "oos_return_pct": row.oos_return_pct,
        "sharpe_ratio": row.sharpe_ratio,
        "oos_sharpe_ratio": row.oos_sharpe_ratio,
        "dsr_pct": row.dsr_pct,
        "pbo": row.pbo,
        "max_drawdown_pct": row.max_drawdown_pct,
        "trade_count": int(row.trade_count or 0),
        "status": row.status,
        "failure_reasons": _parse_json(row.failure_reasons_json, []),
        "summary": _parse_json(row.summary_json, None),
        "created_at": _iso_utc(row.created_at),
    }


def serialize_validation_report(row: StrategyValidationReport) -> Dict[str, Any]:
    return {
        "id": row.id,
        "strategy_version_id": row.strategy_version_id,
        "strategy_id": row.strategy_id,
        "symbol": row.symbol,
        "market": row.market,
        "timeframe": row.timeframe,
        "frozen_thresholds": _parse_json(row.frozen_thresholds_json, DEFAULT_FROZEN_THRESHOLDS),
        "stages": _parse_json(row.stages_json, []),
        "overall_status": row.overall_status,
        "passed_stages_count": int(row.passed_stages_count or 0),
        "core_10_passed": bool(row.core_10_passed),
        "cumulative_trials_used": int(row.cumulative_trials_used or 1),
        "net_return_pct": row.net_return_pct,
        "oos_return_pct": row.oos_return_pct,
        "oos_sharpe": row.oos_sharpe,
        "dsr_pct": row.dsr_pct,
        "pbo": row.pbo,
        "stress_2x_return_pct": row.stress_2x_return_pct,
        "regime_summary": _parse_json(row.regime_summary_json, None),
        "bootstrap_summary": _parse_json(row.bootstrap_summary_json, None),
        "recommendation": row.recommendation,
        "recommendation_zh": row.recommendation_zh,
        "created_at": _iso_utc(row.created_at),
    }


def serialize_drift_event(row: StrategyDriftEvent) -> Dict[str, Any]:
    return {
        "id": row.id,
        "strategy_id": row.strategy_id,
        "strategy_version_id": row.strategy_version_id,
        "source_type": row.source_type,
        "symbol": row.symbol,
        "expected_return_pct": row.expected_return_pct,
        "actual_return_pct": row.actual_return_pct,
        "return_drift_pct": row.return_drift_pct,
        "expected_max_dd_pct": row.expected_max_dd_pct,
        "actual_max_dd_pct": row.actual_max_dd_pct,
        "severity": row.severity,
        "action_taken": row.action_taken,
        "detail_zh": row.detail_zh,
        "created_at": _iso_utc(row.created_at),
    }


def get_or_create_strategy_version(
    strategy_id: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    timeframe: str = "1d",
    target_symbol: Optional[str] = None,
    custom_thresholds: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Return existing immutable StrategyVersion for `(strategy_id, code_hash, params_hash, timeframe)`
    or create a new version snapshot with frozen admission thresholds."""
    ensure_strategy_tables()
    catalog = get_available_strategies()
    if strategy_id not in catalog:
        raise ValueError(f"未注册的策略 ID：{strategy_id}")

    meta = catalog[strategy_id]
    strat_cls = meta["class"]
    merged_params = {**(meta.get("default_params") or {}), **(params or {})}
    tf = str(timeframe or "1d").strip().lower()
    code_h = compute_strategy_code_hash(strat_cls)
    params_h = compute_params_hash(merged_params, timeframe=tf)

    canon_sym: Optional[str] = None
    target_mkt: Optional[str] = None
    if target_symbol:
        try:
            ident = resolve_symbol_identity(target_symbol)
            canon_sym = ident["canonical"]
            target_mkt = normalize_market_code(canon_sym, ident.get("market"))
        except Exception:
            canon_sym = str(target_symbol).strip().upper() or None
            target_mkt = normalize_market_code(canon_sym or "")

    db = SessionLocal()
    try:
        existing = (
            db.query(StrategyVersion)
            .filter_by(strategy_id=strategy_id, code_hash=code_h, params_hash=params_h, timeframe=tf)
            .order_by(StrategyVersion.id.desc())
            .first()
        )
        if existing is not None:
            # Never mutate frozen_thresholds once created/evaluated!
            if canon_sym and not existing.target_symbol:
                existing.target_symbol = canon_sym
                existing.target_market = target_mkt
                db.commit()
                db.refresh(existing)
            return serialize_strategy_version(existing)

        max_ver_row = (
            db.query(StrategyVersion)
            .filter_by(strategy_id=strategy_id)
            .order_by(StrategyVersion.version.desc())
            .first()
        )
        next_ver = int(max_ver_row.version + 1) if max_ver_row is not None else 1
        ver_tag = f"{strategy_id}@v{next_ver}-{code_h[:6]}{params_h[:6]}"

        frozen = dict(DEFAULT_FROZEN_THRESHOLDS)
        if isinstance(custom_thresholds, dict):
            # Only allow tightening thresholds (stricter, never looser than institutional floor!)
            for k, v in custom_thresholds.items():
                if k in frozen and isinstance(v, (int, float)):
                    if k.startswith("min_"):
                        frozen[k] = max(float(frozen[k]), float(v))
                    elif k.startswith("max_"):
                        frozen[k] = min(float(frozen[k]), float(v))

        row = StrategyVersion(
            strategy_id=strategy_id,
            strategy_name=meta["name"],
            version=next_ver,
            version_tag=ver_tag,
            code_hash=code_h,
            params_hash=params_h,
            params_json=_canonical_json(merged_params),
            family=str(meta.get("family") or "quantitative"),
            economic_rationale=str(meta.get("economic_rationale") or meta.get("description") or ""),
            applicable_markets_json=json.dumps(meta.get("applicable_markets") or ["CN", "US", "CRYPTO", "HK"]),
            timeframe=tf,
            param_bounds_json=_canonical_json(meta.get("param_bounds") or {}),
            risk_budget_pct=float(meta.get("risk_budget_pct") or 1.0),
            execution_conditions=str(meta.get("execution_conditions") or "闭合 K 线确认后于下一根 K 线开盘成交"),
            invalidation_conditions=str(meta.get("invalidation_conditions") or "跌破止损位或滚动样本外漂移超限自动停机"),
            frozen_thresholds_json=_canonical_json(frozen),
            thresholds_frozen=True,
            lifecycle_state="RESEARCH",
            target_symbol=canon_sym,
            target_market=target_mkt,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return serialize_strategy_version(row)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def ensure_registered_strategy_versions() -> List[Dict[str, Any]]:
    """Seed baseline `v1` StrategyVersion rows for every registered strategy idempotently."""
    ensure_strategy_tables()
    catalog = get_available_strategies()
    out: List[Dict[str, Any]] = []
    for sid, meta in catalog.items():
        out.append(get_or_create_strategy_version(sid, params=meta.get("default_params") or {}, timeframe="1d"))
    return out


def get_cumulative_trials(strategy_id: str, market: Optional[str] = None) -> int:
    """Return total historical parameter/backtest trials run for `strategy_id` (minimum 1)."""
    ensure_strategy_tables()
    db = SessionLocal()
    try:
        q = db.query(StrategyExperiment).filter(StrategyExperiment.strategy_id == strategy_id)
        if market:
            q = q.filter(StrategyExperiment.market == str(market).upper())
        rows = q.all()
        total = sum(max(1, int(r.trial_count_added or 1)) for r in rows)
        return max(1, total)
    finally:
        db.close()


def record_experiment_trial(
    *,
    strategy_id: str,
    experiment_type: str,
    symbol: str,
    timeframe: str = "1d",
    params: Optional[Dict[str, Any]] = None,
    strategy_version_id: Optional[int] = None,
    trial_count_added: int = 1,
    net_return_pct: Optional[float] = None,
    oos_return_pct: Optional[float] = None,
    sharpe_ratio: Optional[float] = None,
    oos_sharpe_ratio: Optional[float] = None,
    dsr_pct: Optional[float] = None,
    pbo: Optional[float] = None,
    max_drawdown_pct: Optional[float] = None,
    trade_count: int = 0,
    status: str = "EXPLORATORY",
    failure_reasons: Optional[Sequence[str]] = None,
    summary: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Append an immutable trial record (including failures, grid searches & eliminations) to `strategy_experiments`."""
    ensure_strategy_tables()
    sym = str(symbol or "PORTFOLIO").strip().upper()
    mkt = normalize_market_code(sym)
    added = max(1, int(trial_count_added or 1))

    if strategy_version_id is None and strategy_id in get_available_strategies():
        try:
            ver = get_or_create_strategy_version(strategy_id, params=params, timeframe=timeframe, target_symbol=sym)
            strategy_version_id = ver["id"]
        except Exception:
            strategy_version_id = None

    db = SessionLocal()
    try:
        prev_rows = (
            db.query(StrategyExperiment.trial_count_added)
            .filter(StrategyExperiment.strategy_id == strategy_id)
            .all()
        )
        prev_total = sum(max(1, int(r[0] or 1)) for r in prev_rows)
        cum_trials = prev_total + added

        row = StrategyExperiment(
            experiment_uid=f"EXP-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}-{uuid.uuid4().hex[:8]}",
            strategy_id=strategy_id,
            strategy_version_id=strategy_version_id,
            experiment_type=str(experiment_type or "SINGLE_BACKTEST").upper()[:32],
            symbol=sym[:32],
            market=mkt[:16],
            timeframe=str(timeframe or "1d")[:16],
            params_json=_canonical_json(params or {}),
            trial_count_added=added,
            cumulative_trials=cum_trials,
            net_return_pct=round(float(net_return_pct), 2) if net_return_pct is not None else None,
            oos_return_pct=round(float(oos_return_pct), 2) if oos_return_pct is not None else None,
            sharpe_ratio=round(float(sharpe_ratio), 3) if sharpe_ratio is not None else None,
            oos_sharpe_ratio=round(float(oos_sharpe_ratio), 3) if oos_sharpe_ratio is not None else None,
            dsr_pct=round(float(dsr_pct), 2) if dsr_pct is not None else None,
            pbo=round(float(pbo), 4) if pbo is not None else None,
            max_drawdown_pct=round(float(max_drawdown_pct), 2) if max_drawdown_pct is not None else None,
            trade_count=max(0, int(trade_count or 0)),
            status=str(status or "EXPLORATORY").upper()[:24],
            failure_reasons_json=json.dumps(list(failure_reasons or []), ensure_ascii=False),
            summary_json=json.dumps(summary, ensure_ascii=False) if summary is not None else None,
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return serialize_experiment(row)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def list_experiment_trials(
    *,
    strategy_id: Optional[str] = None,
    status: Optional[str] = None,
    limit: int = 50,
) -> Dict[str, Any]:
    ensure_strategy_tables()
    lim = max(1, min(int(limit or 50), 200))
    db = SessionLocal()
    try:
        q = db.query(StrategyExperiment)
        if strategy_id:
            q = q.filter(StrategyExperiment.strategy_id == strategy_id)
        if status:
            q = q.filter(StrategyExperiment.status == status.upper())
        total_records = q.count()
        all_added = db.query(StrategyExperiment.trial_count_added, StrategyExperiment.status).all()
        total_trials_searched = sum(max(1, int(r[0] or 1)) for r in all_added)
        failed_or_elim = sum(1 for r in all_added if r[1] in ("FAIL", "ELIMINATED"))
        rows = q.order_by(StrategyExperiment.id.desc()).limit(lim).all()
        return {
            "total_records": total_records,
            "total_trials_searched": total_trials_searched,
            "failed_or_eliminated_count": failed_or_elim,
            "append_only": True,
            "items": [serialize_experiment(r) for r in rows],
        }
    finally:
        db.close()


def promote_version_to_shadow(
    version_id: int,
    *,
    symbol: Optional[str] = None,
    initial_capital: float = 100000.0,
    max_allowed_dd_pct: float = 12.0,
) -> Dict[str, Any]:
    """Promote a VALIDATED StrategyVersion into real-time zero-capital Shadow Trading (Stage 11)."""
    ensure_strategy_tables()
    ensure_shadow_tables()
    from trading.shadow_engine import create_shadow_session

    db = SessionLocal()
    try:
        ver = db.query(StrategyVersion).filter_by(id=version_id).first()
        if ver is None:
            raise LookupError("策略版本不存在。")
        if ver.lifecycle_state not in ("VALIDATED", "SHADOW_RUNNING", "SHADOW_PASSED"):
            raise ValueError(
                f"当前策略版本状态为 {ver.lifecycle_state}，未通过前 10 阶可信历史验证，禁止直接进入准入影子盘。"
            )
        target_sym = (symbol or ver.target_symbol or "NVDA").strip().upper()
        params = _parse_json(ver.params_json, {})
        exp = _parse_json(ver.expected_metrics_json, {}) or {}
        thresh = _parse_json(ver.frozen_thresholds_json, DEFAULT_FROZEN_THRESHOLDS)
    finally:
        db.close()

    shadow = create_shadow_session(
        {
            "name": f"{target_sym} · {ver.version_tag}",
            "symbol": target_sym,
            "strategy_id": ver.strategy_id,
            "strategy_version_id": ver.id,
            "strategy_params": params,
            "interval": ver.timeframe if ver.timeframe in ("1d", "60m") else "1d",
            "initial_capital": initial_capital,
            "max_allowed_dd_pct": max_allowed_dd_pct,
            "min_graduation_trades": int(thresh.get("min_shadow_trades") or 10),
            "expected_return_pct": exp.get("oos_return_pct"),
            "expected_sharpe": exp.get("oos_sharpe"),
            "expected_win_rate_pct": exp.get("win_rate_pct"),
        }
    )

    db = SessionLocal()
    try:
        ver = db.query(StrategyVersion).filter_by(id=version_id).first()
        if ver is not None:
            ver.linked_shadow_session_id = shadow["id"]
            if ver.lifecycle_state == "VALIDATED":
                ver.lifecycle_state = "SHADOW_RUNNING"
            if not ver.target_symbol:
                ver.target_symbol = shadow["symbol"]
                ver.target_market = normalize_market_code(shadow["symbol"], shadow.get("market"))
            db.commit()
            db.refresh(ver)
            return {"version": serialize_strategy_version(ver), "shadow_session": shadow}
        raise LookupError("策略版本不存在。")
    finally:
        db.close()


def inspect_shadow_gate_for_version(ver: StrategyVersion, db) -> Dict[str, Any]:
    """Evaluate Stage 11 Shadow Verification gate for a StrategyVersion."""
    ensure_shadow_tables()
    thresh = _parse_json(ver.frozen_thresholds_json, DEFAULT_FROZEN_THRESHOLDS)
    min_days = int(thresh.get("min_shadow_days") or 14)
    min_trades = int(thresh.get("min_shadow_trades") or 10)

    sess: Optional[ShadowSession] = None
    if ver.linked_shadow_session_id:
        sess = db.query(ShadowSession).filter_by(id=ver.linked_shadow_session_id).first()
    if sess is None:
        sess = (
            db.query(ShadowSession)
            .filter(ShadowSession.strategy_version_id == ver.id)
            .order_by(ShadowSession.id.desc())
            .first()
        )
    if sess is None:
        return {
            "passed": False,
            "status": "PENDING",
            "reason_zh": f"尚未绑定实时影子交易会话（准入要求：≥{min_days} 天且 ≥{min_trades} 笔闭环成交）。",
            "elapsed_days": 0.0,
            "closed_trades": 0,
            "min_days": min_days,
            "min_trades": min_trades,
        }

    trades = db.query(ShadowTrade).filter_by(session_id=sess.id).all()
    closed = [t for t in trades if t.pnl is not None]
    now = _utc_naive_now()
    elapsed_days = max(0.0, (now - sess.created_at).total_seconds() / 86400.0) if sess.created_at else 0.0
    ret_pct = round(
        ((float(sess.current_equity) - float(sess.initial_capital)) / max(float(sess.initial_capital), 1e-9)) * 100.0,
        2,
    )

    if sess.status == "KILLED_BY_MORTALITY":
        return {
            "passed": False,
            "status": "FAIL",
            "session_id": sess.id,
            "reason_zh": f"影子盘会话 #{sess.id} 已触发淘汰回撤红线（MaxDD {sess.max_drawdown_pct:.2f}%），严禁进入实盘。",
            "elapsed_days": round(elapsed_days, 1),
            "closed_trades": len(closed),
            "total_return_pct": ret_pct,
            "min_days": min_days,
            "min_trades": min_trades,
        }

    if elapsed_days < min_days or len(closed) < min_trades:
        return {
            "passed": False,
            "status": "PENDING",
            "session_id": sess.id,
            "reason_zh": (
                f"影子盘 #{sess.id} 观察积累中：已运行 {elapsed_days:.1f}/{min_days} 天、"
                f"闭环成交 {len(closed)}/{min_trades} 笔（当前净收益 {ret_pct:+.2f}%）。"
            ),
            "elapsed_days": round(elapsed_days, 1),
            "closed_trades": len(closed),
            "total_return_pct": ret_pct,
            "min_days": min_days,
            "min_trades": min_trades,
        }

    if ret_pct <= 0.0:
        return {
            "passed": False,
            "status": "FAIL",
            "session_id": sess.id,
            "reason_zh": f"影子盘 #{sess.id} 虽满期但净收益为负（{ret_pct:+.2f}%），未达实盘准入正期望要求。",
            "elapsed_days": round(elapsed_days, 1),
            "closed_trades": len(closed),
            "total_return_pct": ret_pct,
            "min_days": min_days,
            "min_trades": min_trades,
        }

    return {
        "passed": True,
        "status": "PASS",
        "session_id": sess.id,
        "reason_zh": f"影子盘 #{sess.id} 通过前向验真：运行 {elapsed_days:.1f} 天、闭环 {len(closed)} 笔、净收益 {ret_pct:+.2f}%。",
        "elapsed_days": round(elapsed_days, 1),
        "closed_trades": len(closed),
        "total_return_pct": ret_pct,
        "min_days": min_days,
        "min_trades": min_trades,
    }


def approve_strategy_version_for_live(
    version_id: int,
    *,
    approved_by: str,
    approval_note: str = "",
) -> Dict[str, Any]:
    """Stage 12 Human Audit & Live Admission Gate — non-bypassable check of Stages 1–11."""
    ensure_strategy_tables()
    ensure_shadow_tables()
    reviewer = str(approved_by or "").strip()
    if len(reviewer) < 2:
        raise ValueError("实盘准入人工签署必须提供审核人标识（approved_by）。")

    db = SessionLocal()
    try:
        ver = db.query(StrategyVersion).filter_by(id=version_id).first()
        if ver is None:
            raise LookupError("策略版本不存在。")
        if ver.lifecycle_state in ("RETIRED", "PAUSED_DRIFT"):
            raise ValueError(f"策略版本处于 {ver.lifecycle_state} 状态，禁止授予实盘权限。")
        if int(ver.holdout_eval_count or 0) > 1:
            raise ValueError("该策略版本已重复触碰独立保留测试集（HOLDOUT_CONTAMINATED），违反防窥探铁律，禁止进入实盘。")

        latest_val = (
            db.query(StrategyValidationReport)
            .filter_by(strategy_version_id=ver.id)
            .order_by(StrategyValidationReport.id.desc())
            .first()
        )
        if latest_val is None or not latest_val.core_10_passed or latest_val.overall_status in ("REJECTED", "HOLDOUT_CONTAMINATED"):
            raise ValueError("策略未通过第 1–10 阶可信历史与统计验真流水线，禁止人工越权放行实盘。")

        shadow_gate = inspect_shadow_gate_for_version(ver, db)
        if not shadow_gate["passed"]:
            raise ValueError(f"第 11 阶实时影子验证未达标：{shadow_gate['reason_zh']}")

        ver.lifecycle_state = "APPROVED_LIVE"
        ver.approved_by = reviewer[:64]
        ver.approved_at = _utc_naive_now()
        ver.approval_note = str(approval_note or "人工复核通过 12 阶全链路准入")[:320]
        db.commit()
        db.refresh(ver)
        return serialize_strategy_version(ver)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def retire_strategy_version(version_id: int, *, reason: str) -> Dict[str, Any]:
    """Retire an invalidated or underperforming StrategyVersion and pause bound shadow/bot sessions."""
    ensure_strategy_tables()
    ensure_shadow_tables()
    ensure_bot_tables()
    why = str(reason or "研究/实盘表现不达标，主动淘汰下线").strip()[:300]

    db = SessionLocal()
    try:
        ver = db.query(StrategyVersion).filter_by(id=version_id).first()
        if ver is None:
            raise LookupError("策略版本不存在。")
        ver.lifecycle_state = "RETIRED"
        ver.retired_reason = why

        for sess in db.query(ShadowSession).filter_by(strategy_version_id=ver.id, status="RUNNING").all():
            sess.status = "PAUSED"
            sess.last_note = f"绑定策略版本已淘汰退役：{why}"[:250]

        for bot in db.query(TradingBot).filter_by(strategy_version_id=ver.id, status="RUNNING").all():
            bot.status = "HALTED_BY_RISK"
            bot.halt_reason = f"绑定策略版本已淘汰退役：{why}"[:300]

        db.commit()
        db.refresh(ver)
        return serialize_strategy_version(ver)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def evaluate_strategy_drift_and_health(*, dispatch_notifications: bool = True) -> Dict[str, Any]:
    """Compare real-time Shadow & Signal Ledger outcomes against OOS expected metrics.

    Automatically pauses drifting versions (`PAUSED_DRIFT`), halts bound running bots,
    and dispatches immediate L1 `STRATEGY_INVALIDATION` notifications.
    """
    ensure_strategy_tables()
    ensure_shadow_tables()
    ensure_bot_tables()
    ensure_monitor_tables()

    events_recorded: List[Dict[str, Any]] = []
    auto_paused_versions: List[str] = []

    db = SessionLocal()
    try:
        versions = (
            db.query(StrategyVersion)
            .filter(StrategyVersion.lifecycle_state.in_(list(FORMAL_SIGNAL_STATES)))
            .all()
        )
        for ver in versions:
            exp = _parse_json(ver.expected_metrics_json, {}) or {}
            thresh = _parse_json(ver.frozen_thresholds_json, DEFAULT_FROZEN_THRESHOLDS)
            max_ret_drift = float(thresh.get("max_return_drift_pct") or 12.0)
            max_dd_excess = float(thresh.get("max_dd_excess_pct") or 5.0)

            exp_ret = float(exp.get("oos_return_pct") or 0.0)
            exp_dd = float(exp.get("oos_max_dd_pct") or 10.0)

            sessions = db.query(ShadowSession).filter(ShadowSession.strategy_version_id == ver.id).all()
            if not sessions and ver.linked_shadow_session_id:
                s_one = db.query(ShadowSession).filter_by(id=ver.linked_shadow_session_id).first()
                if s_one:
                    sessions = [s_one]

            for sess in sessions:
                if getattr(sess, "is_archived", False):
                    continue
                trades = db.query(ShadowTrade).filter_by(session_id=sess.id).all()
                closed = [t for t in trades if t.pnl is not None]
                act_ret = round(
                    ((float(sess.current_equity) - float(sess.initial_capital)) / max(float(sess.initial_capital), 1e-9))
                    * 100.0,
                    2,
                )
                act_dd = round(float(sess.max_drawdown_pct or 0.0), 2)
                ret_drift = round(act_ret - exp_ret, 2)

                killed = sess.status == "KILLED_BY_MORTALITY"
                dd_breach = act_dd > (exp_dd + max_dd_excess)
                ret_breach = len(closed) >= 3 and ret_drift <= -max_ret_drift

                if killed or dd_breach or ret_breach:
                    severity = "CRITICAL_AUTO_PAUSED"
                    action_taken = "VERSION_PAUSED_AND_BOTS_HALTED"
                    detail = (
                        f"策略 {ver.version_tag} 在 {sess.symbol} 发生严重实盘/影子负向漂移："
                        f"实际收益 {act_ret:+.2f}% vs 样本外预期 {exp_ret:+.2f}%（偏差 {ret_drift:+.2f}%），"
                        f"实际回撤 {act_dd:.2f}% vs 预期回撤 {exp_dd:.2f}%。已自动冻结策略版本并停机关联机器人。"
                    )
                    ver.lifecycle_state = "PAUSED_DRIFT"
                    auto_paused_versions.append(ver.version_tag)
                    for bot in db.query(TradingBot).filter_by(strategy_version_id=ver.id, status="RUNNING").all():
                        bot.status = "HALTED_BY_RISK"
                        bot.halt_reason = detail[:300]
                elif len(closed) >= 2 and (ret_drift <= -0.6 * max_ret_drift or act_dd > exp_dd):
                    severity = "WARN"
                    action_taken = "WATCH_CLOSELY"
                    detail = (
                        f"策略 {ver.version_tag} ({sess.symbol}) 出现早期绩效衰减："
                        f"实际收益 {act_ret:+.2f}%（较样本外预期偏离 {ret_drift:+.2f}%），回撤 {act_dd:.2f}%。"
                    )
                else:
                    continue

                ev = StrategyDriftEvent(
                    strategy_id=ver.strategy_id,
                    strategy_version_id=ver.id,
                    source_type="SHADOW",
                    symbol=sess.symbol,
                    expected_return_pct=exp_ret,
                    actual_return_pct=act_ret,
                    return_drift_pct=ret_drift,
                    expected_max_dd_pct=exp_dd,
                    actual_max_dd_pct=act_dd,
                    severity=severity,
                    action_taken=action_taken,
                    detail_zh=detail[:420],
                )
                db.add(ev)
                db.flush()
                events_recorded.append(serialize_drift_event(ev))

        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    # Immediate L1 notification outside DB transaction for any auto-paused strategy!
    if dispatch_notifications:
        for item in events_recorded:
            if item["severity"] == "CRITICAL_AUTO_PAUSED":
                try:
                    from services.realtime_monitor import upsert_signal_event

                    upsert_signal_event(
                        {
                            "symbol": item["symbol"],
                            "market": normalize_market_code(item["symbol"]),
                            "category": "RISK_SYSTEM",
                            "signal_tier": "PROTECTIVE_RISK",
                            "strategy_id": item["strategy_id"],
                            "strategy_name": f"DriftGuard:{item['strategy_id']}",
                            "direction": "RISK",
                            "level": "L1",
                            "title": f"策略失效停机预警：{item['strategy_id']} ({item['symbol']})",
                            "trigger_basis": item["detail_zh"],
                            "invalidation_condition": "须重新完成参数复盘并通过 12 阶验证生成新策略版本后方可恢复",
                            "data_source": "strategy_drift_monitor",
                            "data_quality": "REALTIME",
                            "risk_note": "策略实际表现显著偏离历史样本外预期，系统已自动熔断该版本正式信号与关联交易机器人。",
                        },
                        dispatch_notifications=True,
                    )
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Strategy drift L1 notification failed: %s", exc)

    return {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "events_count": len(events_recorded),
        "auto_paused_versions": auto_paused_versions,
        "events": events_recorded,
    }


def build_strategy_leaderboard_and_triage() -> Dict[str, Any]:
    """Build objective Strategy Research Center leaderboard & Continue-vs-Retire governance triage."""
    ensure_strategy_tables()
    ensure_shadow_tables()
    ensure_registered_strategy_versions()

    db = SessionLocal()
    try:
        versions = db.query(StrategyVersion).order_by(StrategyVersion.updated_at.desc(), StrategyVersion.id.desc()).all()
        validations = {
            r.id: r
            for r in db.query(StrategyValidationReport).all()
        }
        # Also map latest validation per version
        latest_val_by_ver: Dict[int, StrategyValidationReport] = {}
        for r in db.query(StrategyValidationReport).order_by(StrategyValidationReport.id.asc()).all():
            latest_val_by_ver[r.strategy_version_id] = r

        trial_counts_by_strat: Dict[str, int] = {}
        failed_by_strat: Dict[str, int] = {}
        all_exps = db.query(StrategyExperiment).all()
        for ex in all_exps:
            trial_counts_by_strat[ex.strategy_id] = trial_counts_by_strat.get(ex.strategy_id, 0) + max(
                1, int(ex.trial_count_added or 1)
            )
            if ex.status in ("FAIL", "ELIMINATED"):
                failed_by_strat[ex.strategy_id] = failed_by_strat.get(ex.strategy_id, 0) + 1

        recent_drifts = (
            db.query(StrategyDriftEvent)
            .order_by(StrategyDriftEvent.id.desc())
            .limit(15)
            .all()
        )
        drift_by_ver: Dict[int, StrategyDriftEvent] = {}
        for d in reversed(recent_drifts):
            if d.strategy_version_id:
                drift_by_ver[d.strategy_version_id] = d

        leaderboard: List[Dict[str, Any]] = []
        verified_active: List[Dict[str, Any]] = []
        continue_research: List[Dict[str, Any]] = []
        retire_recommended: List[Dict[str, Any]] = []

        for ver in versions:
            v_dict = serialize_strategy_version(ver)
            val = validations.get(ver.latest_validation_id) if ver.latest_validation_id else latest_val_by_ver.get(ver.id)
            shadow_gate = inspect_shadow_gate_for_version(ver, db)
            drift = drift_by_ver.get(ver.id)
            cum_trials = trial_counts_by_strat.get(ver.strategy_id, 0)

            oos_sharpe = val.oos_sharpe if val else None
            dsr_pct = val.dsr_pct if val else None
            pbo = val.pbo if val else None
            stress_2x = val.stress_2x_return_pct if val else None
            oos_ret = val.oos_return_pct if val else None

            # Objective composite credibility score (0..100) — rewards OOS Sharpe, DSR, low PBO, 2x cost survival & shadow proof
            credibility = 0.0
            if val is not None:
                s_term = max(-20.0, min(35.0, float(oos_sharpe or 0.0) * 20.0))
                dsr_term = max(0.0, min(25.0, float(dsr_pct or 0.0) * 0.25))
                pbo_term = max(0.0, min(20.0, (1.0 - min(1.0, float(pbo if pbo is not None else 0.5))) * 20.0))
                stress_term = 10.0 if (stress_2x is not None and stress_2x > 0.0) else 0.0
                shadow_term = 10.0 if shadow_gate["passed"] else (4.0 if shadow_gate["status"] == "PENDING" and val.core_10_passed else 0.0)
                credibility = round(max(0.0, min(100.0, s_term + dsr_term + pbo_term + stress_term + shadow_term)), 1)

            entry = {
                **v_dict,
                "cumulative_trials": cum_trials,
                "failed_experiments": failed_by_strat.get(ver.strategy_id, 0),
                "credibility_score": credibility,
                "validation_summary": (
                    {
                        "validation_id": val.id,
                        "symbol": val.symbol,
                        "overall_status": val.overall_status,
                        "passed_stages_count": val.passed_stages_count,
                        "core_10_passed": bool(val.core_10_passed),
                        "oos_return_pct": oos_ret,
                        "oos_sharpe": oos_sharpe,
                        "dsr_pct": dsr_pct,
                        "pbo": pbo,
                        "stress_2x_return_pct": stress_2x,
                        "recommendation": val.recommendation,
                        "recommendation_zh": val.recommendation_zh,
                        "validated_at": _iso_utc(val.created_at),
                    }
                    if val is not None
                    else None
                ),
                "shadow_gate": shadow_gate,
                "latest_drift": serialize_drift_event(drift) if drift else None,
            }
            leaderboard.append(entry)

            # Triage into Verified Active vs Continue Research vs Retire Recommended
            should_retire = (
                ver.lifecycle_state in ("RETIRED", "PAUSED_DRIFT")
                or shadow_gate["status"] == "FAIL"
                or (val is not None and val.overall_status == "HOLDOUT_CONTAMINATED")
                or (val is not None and val.recommendation == "RETIRE")
                or (val is not None and pbo is not None and pbo > 0.60)
                or (cum_trials >= 8 and val is not None and (oos_sharpe or 0.0) <= 0.0)
            )
            if should_retire:
                reason_zh = (
                    ver.retired_reason
                    or (drift.detail_zh if drift and drift.severity == "CRITICAL_AUTO_PAUSED" else None)
                    or (val.recommendation_zh if val else None)
                    or shadow_gate["reason_zh"]
                )
                retire_recommended.append({**entry, "triage_bucket": "RETIRE_RECOMMENDED", "triage_reason_zh": reason_zh})
            elif ver.lifecycle_state in FORMAL_SIGNAL_STATES:
                verified_active.append(
                    {
                        **entry,
                        "triage_bucket": "VERIFIED_ACTIVE",
                        "triage_reason_zh": (
                            val.recommendation_zh
                            if val and val.recommendation_zh
                            else f"处于 {ver.lifecycle_state} 阶段，具备正式策略跟踪资格。"
                        ),
                    }
                )
            else:
                reason_zh = (
                    val.recommendation_zh
                    if val and val.recommendation_zh
                    else "尚未执行完整 12 阶可信验真流水线，当前仅标记为研究候选，禁止产生正式实盘信号。"
                )
                continue_research.append({**entry, "triage_bucket": "CONTINUE_RESEARCH", "triage_reason_zh": reason_zh})

        leaderboard.sort(
            key=lambda x: (
                1 if x["lifecycle_state"] in FORMAL_SIGNAL_STATES else 0,
                float(x["credibility_score"] or 0.0),
                float((x.get("validation_summary") or {}).get("oos_sharpe") or -99.0),
            ),
            reverse=True,
        )

        total_trials_searched = sum(trial_counts_by_strat.values())
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "counts": {
                "total_versions": len(leaderboard),
                "verified_active": len(verified_active),
                "approved_live": sum(1 for v in leaderboard if v["lifecycle_state"] == "APPROVED_LIVE"),
                "continue_research": len(continue_research),
                "retire_recommended": len(retire_recommended),
                "total_experiments_logged": len(all_exps),
                "total_trials_searched": total_trials_searched,
                "active_drift_alerts": sum(1 for d in recent_drifts if d.severity in ("WARN", "CRITICAL_AUTO_PAUSED")),
            },
            "frozen_default_thresholds": DEFAULT_FROZEN_THRESHOLDS,
            "leaderboard": leaderboard,
            "triage": {
                "verified_active": verified_active,
                "continue_research": continue_research,
                "retire_recommended": retire_recommended,
            },
            "recent_drift_events": [serialize_drift_event(d) for d in recent_drifts],
        }
    finally:
        db.close()
