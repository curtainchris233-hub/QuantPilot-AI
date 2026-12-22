"""Twelve-stage strategy verification and report retrieval."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import pandas as pd
from fastapi import HTTPException, Query

import database
from backtest.execution_model import EXECUTION_MODEL_VERSION
from models.market_manifest import ParquetSnapshotManifest
from models.strategy_registry import StrategyValidationReport
from quant_core.markets import normalize_interval_token, normalize_market_code, to_contract_interval
from schemas.v2_quant import V2TwelveStageVerifyRequest
from strategy_lab.registry import DEFAULT_FROZEN_THRESHOLDS
from strategy_lab.universe_verifier import run_universe_12_stage_validation
from strategy_lab.verifier import compute_indicator_manifest_hash, run_12_stage_validation
from strategy_spec.schema_v2 import StrategySpecV2, compile_and_audit_spec

from .canonical import CANONICAL_ORDER, CANONICAL_STRATEGIES
from .evidence import _read_db_strategy_snapshot, _safe_float
from .market_data import _load_closed_bars_for_symbol
from .simulation import _generate_canonical_signals, _simulate_causal_next_open


# =============================================================================
# 7. Real 12-Stage Scientific Verification API (`/verify-12stage`)
# =============================================================================


def _discover_universe_us_symbols(explicit: Optional[Sequence[str]], *, interval: str, max_symbols: int = 30) -> List[str]:
    if explicit:
        cleaned = [str(s or "").strip().upper() for s in explicit if str(s or "").strip()]
        return list(dict.fromkeys(cleaned))[:max_symbols]
    db = database.SessionLocal()
    try:
        rows = (
            db.query(ParquetSnapshotManifest)
            .filter(
                ParquetSnapshotManifest.is_latest.is_(True),
                ParquetSnapshotManifest.market == "US",
                ParquetSnapshotManifest.interval == interval,
            )
            .order_by(ParquetSnapshotManifest.symbol.asc())
            .all()
        )
        syms = [str(r.symbol).strip().upper() for r in rows if r.symbol and int(r.row_count or 0) >= 150]
        return list(dict.fromkeys(syms))[:max_symbols]
    finally:
        db.close()


def _serialize_db_validation_to_v2(
    *,
    canonical_strategy_id: str,
    cfg: Mapping[str, Any],
    row: StrategyValidationReport,
) -> Dict[str, Any]:
    stages_raw = json.loads(row.stages_json or "[]") if row.stages_json else []
    thresholds_raw = json.loads(row.frozen_thresholds_json or "{}") if row.frozen_thresholds_json else dict(DEFAULT_FROZEN_THRESHOLDS)
    reg_raw = json.loads(row.regime_summary_json or "{}") if row.regime_summary_json else {}
    is_universe = str(row.symbol or "").startswith("UNIVERSE:")
    val_inputs = (
        (stages_raw[0].get("metrics") or {}).get("validation_inputs")
        if stages_raw and isinstance(stages_raw[0], dict)
        else {}
    ) or {}
    ds_sha = str(
        reg_raw.get("dataset_sha256")
        or val_inputs.get("dataset_sha256")
        or val_inputs.get("bars_sha256")
        or hashlib.sha256(f"{row.id}|{row.strategy_id}|{row.symbol}".encode("utf-8")).hexdigest()
    )
    ind_sha = str(val_inputs.get("indicator_manifest_hash") or compute_indicator_manifest_hash())
    s8_metrics = next(
        (st.get("metrics") or {} for st in stages_raw if isinstance(st, dict) and st.get("stage_num") == 8),
        {},
    )
    s5_metrics = next(
        (st.get("metrics") or {} for st in stages_raw if isinstance(st, dict) and st.get("stage_num") == 5),
        {},
    )
    s3_metrics = next(
        (st.get("metrics") or {} for st in stages_raw if isinstance(st, dict) and st.get("stage_num") == 3),
        {},
    )
    failure_reasons = [
        f"STAGE_{st.get('stage_num')}_{st.get('key')}"
        for st in stages_raw
        if isinstance(st, dict) and int(st.get("stage_num") or 0) <= 10 and st.get("status") == "FAIL"
    ]
    created_iso = (
        row.created_at.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
        if row.created_at is not None
        else datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    )
    return {
        "schema_version": "quantpilot.twelve_stage_verify/v2",
        "mode": "universe" if is_universe else "single_symbol",
        "persisted": True,
        "report_id": int(row.id),
        "strategy_id": canonical_strategy_id,
        "db_strategy_id": str(row.strategy_id),
        "strategy_title": cfg["spec"].title,
        "symbol_or_universe": str(row.symbol),
        "symbols_evaluated": [],
        "market": str(row.market or "US"),
        "timeframe": str(row.timeframe or "1d"),
        "overall_status": str(row.overall_status),
        "recommendation": str(row.recommendation or "CONTINUE_RESEARCH"),
        "recommendation_zh": str(row.recommendation_zh or ""),
        "core_10_passed": bool(row.core_10_passed),
        "passed_stages_count": int(row.passed_stages_count or 0),
        "total_stages": 12,
        "cumulative_trials_used": int(row.cumulative_trials_used or 1),
        "net_return_pct": _safe_float(row.net_return_pct, 2),
        "is_sharpe": _safe_float(reg_raw.get("is_sharpe") or s3_metrics.get("is_sharpe"), 3),
        "oos_return_pct": _safe_float(row.oos_return_pct, 2),
        "oos_sharpe": _safe_float(row.oos_sharpe, 3),
        "dsr_pct": _safe_float(row.dsr_pct, 2),
        "pbo": _safe_float(row.pbo, 4),
        "stress_1x_return_pct": _safe_float((s8_metrics.get("1x") or {}).get("return_pct"), 2),
        "stress_2x_return_pct": _safe_float(row.stress_2x_return_pct, 2),
        "stress_3x_return_pct": _safe_float((s8_metrics.get("3x") or {}).get("return_pct"), 2),
        "wf_folds_passed": int(reg_raw.get("wf_folds_passed") or s5_metrics.get("positive_oos_folds") or 0),
        "wf_folds_total": int(reg_raw.get("wf_folds_total") or s5_metrics.get("folds_count") or 0),
        "total_trades_n": int(reg_raw.get("total_trades_n") or s3_metrics.get("trade_count") or 0),
        "oos_trades_n": int(reg_raw.get("oos_trades_n") or s5_metrics.get("combined_oos_trades") or 0),
        "mc_p95_max_dd_pct": _safe_float(reg_raw.get("mc_p95_max_dd_pct"), 2),
        "execution_model_version": EXECUTION_MODEL_VERSION,
        "indicator_manifest_hash": ind_sha,
        "dataset_sha256": ds_sha,
        "frozen_thresholds": thresholds_raw,
        "failure_reasons": failure_reasons,
        "stages": stages_raw,
        "symbol_breakdown": [],
        "as_of_utc": created_iso,
    }


def verify_v2_strategy_12stage(req: V2TwelveStageVerifyRequest) -> Dict[str, Any]:
    """Execute the non-bypassable 12-stage institutional strategy verification pipeline on local Parquet data."""
    cfg = CANONICAL_STRATEGIES.get(req.strategy_id)
    if cfg is None:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "UNKNOWN_CANONICAL_STRATEGY",
                "message": f"Unknown canonical strategy_id {req.strategy_id!r}; allowed: {list(CANONICAL_ORDER)}",
            },
        )
    spec: StrategySpecV2 = cfg["spec"]
    db_strategy_id = str(cfg["db_aliases"][0])
    audit = compile_and_audit_spec(spec)
    snap_hash = audit.snapshot_hash or hashlib.sha256(req.strategy_id.encode("utf-8")).hexdigest()
    norm_tf = to_contract_interval(normalize_interval_token(req.interval))

    if req.mode == "universe":
        target_syms = _discover_universe_us_symbols(req.symbols, interval=norm_tf)
        loaded: Dict[str, Tuple[pd.DataFrame, List[str], List[Dict[str, Any]], str]] = {}
        for sym in target_syms:
            try:
                res = _load_closed_bars_for_symbol(
                    sym,
                    interval=norm_tf,
                    adjustment=req.adjustment,
                    include_user_imported=req.include_user_imported,
                )
            except Exception:
                res = None
            if res is not None and len(res[0]) >= 140:
                loaded[sym] = res
        if len(loaded) < 3:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "INSUFFICIENT_UNIVERSE_PARQUET_DATA",
                    "message": (
                        f"本地 Parquet 湖中满足 {norm_tf} 周期（≥140 根闭合 K 线）的标的仅 {len(loaded)} 只，组合池 12 阶验证至少需要 3 只。"
                    ),
                },
            )
        return run_universe_12_stage_validation(
            canonical_strategy_id=req.strategy_id,
            db_strategy_id=db_strategy_id,
            strategy_title=spec.title,
            spec_snapshot_hash=snap_hash,
            signal_fn=lambda df: _generate_canonical_signals(req.strategy_id, df),
            simulate_fn=_simulate_causal_next_open,
            loaded_symbols=loaded,
            benchmark_symbol="SPY",
            interval=norm_tf,
            initial_capital=req.initial_capital,
            persist=bool(req.persist),
        )

    # Single-symbol 12-stage validation routed to canonical `run_12_stage_validation`
    loaded_one = _load_closed_bars_for_symbol(
        req.symbol,
        interval=norm_tf,
        adjustment=req.adjustment,
        include_user_imported=req.include_user_imported,
    )
    if loaded_one is None or len(loaded_one[2]) < 140:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INSUFFICIENT_SYMBOL_PARQUET_DATA",
                "message": f"标的 {req.symbol} 本地闭合 K 线不足 140 根，无法运行 12 阶验证。",
            },
        )
    _, _, closed_bars, used_tf = loaded_one
    bench_loaded = _load_closed_bars_for_symbol("SPY", interval=used_tf, adjustment=req.adjustment, include_user_imported=True)
    bench_bars = bench_loaded[2] if bench_loaded is not None else None
    raw_res = run_12_stage_validation(
        symbol=req.symbol,
        bars=closed_bars,
        strategy_id=db_strategy_id,
        interval=used_tf,
        initial_capital=req.initial_capital,
        stop_loss_pct=None,
        take_profit_pct=None,
        benchmark_bars=bench_bars,
        benchmark_symbol="SPY" if bench_bars else None,
    )
    stages_list = raw_res.get("stages") or []
    s1_inputs = ((stages_list[0].get("metrics") or {}).get("validation_inputs") if stages_list else {}) or {}
    s3_m = (stages_list[2].get("metrics") if len(stages_list) >= 3 else {}) or {}
    s5_m = (stages_list[4].get("metrics") if len(stages_list) >= 5 else {}) or {}
    s8_m = (stages_list[7].get("metrics") if len(stages_list) >= 8 else {}) or {}
    s9_mc = ((stages_list[8].get("metrics") or {}).get("trade_monte_carlo_summary") if len(stages_list) >= 9 else {}) or {}
    return {
        "schema_version": "quantpilot.twelve_stage_verify/v2",
        "mode": "single_symbol",
        "persisted": True,
        "report_id": raw_res.get("id"),
        "strategy_id": req.strategy_id,
        "db_strategy_id": db_strategy_id,
        "strategy_title": spec.title,
        "symbol_or_universe": str(raw_res.get("symbol") or req.symbol),
        "symbols_evaluated": [str(raw_res.get("symbol") or req.symbol)],
        "market": str(raw_res.get("market") or normalize_market_code(req.symbol)),
        "timeframe": used_tf,
        "overall_status": str(raw_res.get("overall_status") or "REJECTED"),
        "recommendation": str(raw_res.get("recommendation") or "CONTINUE_RESEARCH"),
        "recommendation_zh": str(raw_res.get("recommendation_zh") or ""),
        "core_10_passed": bool(raw_res.get("core_10_passed")),
        "passed_stages_count": int(raw_res.get("passed_stages_count") or 0),
        "total_stages": 12,
        "cumulative_trials_used": int(raw_res.get("cumulative_trials_used") or 1),
        "net_return_pct": _safe_float(raw_res.get("net_return_pct"), 2),
        "is_sharpe": _safe_float(s3_m.get("sharpe_ratio"), 3),
        "oos_return_pct": _safe_float(raw_res.get("oos_return_pct"), 2),
        "oos_sharpe": _safe_float(raw_res.get("oos_sharpe"), 3),
        "dsr_pct": _safe_float(raw_res.get("dsr_pct"), 2),
        "pbo": _safe_float(raw_res.get("pbo"), 4),
        "stress_1x_return_pct": _safe_float((s8_m.get("1x") or {}).get("return_pct"), 2),
        "stress_2x_return_pct": _safe_float(raw_res.get("stress_2x_return_pct"), 2),
        "stress_3x_return_pct": _safe_float((s8_m.get("3x") or {}).get("return_pct"), 2),
        "wf_folds_passed": int(s5_m.get("positive_oos_folds") or 0),
        "wf_folds_total": int(s5_m.get("folds_count") or 0),
        "total_trades_n": int(s3_m.get("trade_count") or 0),
        "oos_trades_n": int(s5_m.get("combined_oos_trades") or 0),
        "mc_p95_max_dd_pct": _safe_float(s9_mc.get("p95_max_dd_pct") or s9_mc.get("p95_max_drawdown_pct"), 2),
        "execution_model_version": EXECUTION_MODEL_VERSION,
        "indicator_manifest_hash": str(s1_inputs.get("indicator_manifest_hash") or compute_indicator_manifest_hash()),
        "dataset_sha256": str(s1_inputs.get("bars_sha256") or ""),
        "frozen_thresholds": dict(raw_res.get("frozen_thresholds") or DEFAULT_FROZEN_THRESHOLDS),
        "failure_reasons": list(raw_res.get("failure_reasons") or []),
        "stages": stages_list,
        "symbol_breakdown": [],
        "as_of_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def get_latest_v2_12stage_report(
    strategy_id: str = Query(..., min_length=1, max_length=128),
) -> Dict[str, Any]:
    """Return the latest non-revoked persisted 12-stage scientific verification report for a strategy."""
    cfg = CANONICAL_STRATEGIES.get(strategy_id)
    if cfg is None:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "UNKNOWN_CANONICAL_STRATEGY",
                "message": f"Unknown canonical strategy_id {strategy_id!r}; allowed: {list(CANONICAL_ORDER)}",
            },
        )
    aliases = tuple(cfg["db_aliases"])
    db_state = _read_db_strategy_snapshot()
    revoked_ids = {int(item["version"].id) for item in db_state["revoked_versions"]}
    matching = [
        v
        for v in db_state["validations"]
        if str(v.strategy_id or "") in aliases and int(v.strategy_version_id) not in revoked_ids
    ]
    if not matching:
        return {
            "schema_version": "quantpilot.twelve_stage_latest/v2",
            "found": False,
            "strategy_id": strategy_id,
            "report": None,
        }
    return {
        "schema_version": "quantpilot.twelve_stage_latest/v2",
        "found": True,
        "strategy_id": strategy_id,
        "report": _serialize_db_validation_to_v2(
            canonical_strategy_id=strategy_id,
            cfg=cfg,
            row=matching[0],
        ),
    }
