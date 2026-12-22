"""Causal backtest endpoint."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, List, Mapping, Optional

import numpy as np
import pandas as pd
from fastapi import HTTPException

from backtest.execution_model import EXECUTION_MODEL_VERSION
from data_gateway.closed_bars import select_closed_bars
from data_gateway.symbols import InvalidSymbolError
from quant_core import indicators as qind
from quant_core.markets import normalize_interval_token, normalize_market_code, to_contract_interval
from quant_core.quality import validate_bars
from storage.local_market_store import InvalidSnapshotQueryError
from strategy_lab.verifier import compute_indicator_manifest_hash
from strategy_spec.schema_v2 import compile_and_audit_spec, compute_bound_indicators, evaluate_dsl_expression

from .canonical import CANONICAL_ORDER, CANONICAL_STRATEGIES
from .market_data import _resample_intraday_bars_to_daily, get_market_store
from .models import V2BacktestRequest
from .simulation import _compute_horizon_summary, _generate_canonical_signals, _simulate_causal_next_open


def run_v2_causal_backtest(req: V2BacktestRequest) -> Dict[str, Any]:
    """Run a real deterministic causal `NEXT_OPEN` backtest on `LocalMarketStore` closed bars."""
    symbol = req.symbol.strip().upper()
    norm_iv = to_contract_interval(normalize_interval_token(req.interval))

    try:
        snap = get_market_store().query_snapshot(
            symbol,
            interval=norm_iv,
            adjustment=req.adjustment,
            source_id=req.source_id,
            start=req.start,
            end=req.end,
            cutoff_ts=req.cutoff_ts,
            include_user_imported=req.include_user_imported,
        )
    except InvalidSymbolError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_SYMBOL", "message": str(exc)},
        ) from exc
    except InvalidSnapshotQueryError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_SNAPSHOT_QUERY", "message": str(exc)},
        ) from exc

    if (not snap or not snap.get("bars")) and norm_iv == "1d":
        best_daily_snap: Optional[Dict[str, Any]] = None
        best_daily_count = 0
        for fallback_iv in ("1h", "4h"):
            src_snap = get_market_store().query_snapshot(
                symbol,
                interval=fallback_iv,
                adjustment=req.adjustment,
                source_id=req.source_id,
                start=req.start,
                end=req.end,
                cutoff_ts=req.cutoff_ts,
                include_user_imported=req.include_user_imported,
            )
            if not src_snap or not src_snap.get("bars"):
                continue
            resampled_1d = _resample_intraday_bars_to_daily(
                src_snap["bars"],
                symbol=symbol,
                source_interval=fallback_iv,
            )
            if not resampled_1d:
                continue
            candidate_snap = {**src_snap, "bars": resampled_1d, "interval": "1d"}
            if len(resampled_1d) > best_daily_count:
                best_daily_snap = candidate_snap
                best_daily_count = len(resampled_1d)
            if len(resampled_1d) >= 30:
                snap = candidate_snap
                break
        if (not snap or not snap.get("bars")) and best_daily_snap is not None:
            snap = best_daily_snap

    if (not snap or not snap.get("bars")) and norm_iv == "4h":
        snap_1h = get_market_store().query_snapshot(
            symbol,
            interval="1h",
            adjustment=req.adjustment,
            source_id=req.source_id,
            start=req.start,
            end=req.end,
            cutoff_ts=req.cutoff_ts,
            include_user_imported=req.include_user_imported,
        )
        if snap_1h and snap_1h.get("bars"):
            h1_bars = select_closed_bars(list(snap_1h["bars"]), symbol=symbol, interval="1h")
            resampled: List[Dict[str, Any]] = []
            for idx in range(0, len(h1_bars), 4):
                chunk = h1_bars[idx : idx + 4]
                if not chunk:
                    continue
                first_b = chunk[0]
                last_b = chunk[-1]
                resampled.append(
                    {
                        **last_b,
                        "open": float(first_b.get("open", first_b.get("close", 0.0))),
                        "high": max(float(b.get("high", b.get("close", 0.0))) for b in chunk),
                        "low": min(float(b.get("low", b.get("close", 0.0))) for b in chunk),
                        "close": float(last_b.get("close", 0.0)),
                        "volume": sum(float(b.get("volume", 0.0) or 0.0) for b in chunk),
                        "interval": "4h",
                    }
                )
            if resampled:
                snap = {**snap_1h, "bars": resampled}

    if not snap or not snap.get("bars"):
        raise HTTPException(
            status_code=404,
            detail={
                "code": "LOCAL_BARS_NOT_FOUND",
                "message": (
                    f"No local Parquet bars found in LocalMarketStore for {symbol} "
                    f"(interval={norm_iv}, adjustment={req.adjustment})."
                ),
            },
        )

    raw_bars = list(snap["bars"])
    closed_bars = select_closed_bars(raw_bars, symbol=symbol, interval=norm_iv)
    dq = validate_bars(closed_bars, interval=norm_iv, require_closed=True)
    if dq.errors:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INVALID_MARKET_BARS",
                "message": dq.summary_zh(),
                "data_quality": dq.to_dict(),
            },
        )
    if len(closed_bars) < 30:
        raise HTTPException(
            status_code=422,
            detail={
                "code": "INSUFFICIENT_CLOSED_BARS",
                "message": f"At least 30 closed bars are required for causal backtest; found {len(closed_bars)}.",
            },
        )

    df = pd.DataFrame(closed_bars)
    dates = [str(b.get("date") or b.get("session_date") or "") for b in closed_bars]
    for col in ("open", "high", "low", "close", "volume"):
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    df = df.reset_index(drop=True)

    # Compile spec or resolve canonical strategy strictly through quant_core.indicators.
    if req.spec is not None:
        audit = compile_and_audit_spec(req.spec)
        if not audit.ok:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "SPEC_AUDIT_FAILED",
                    "valid": False,
                    "violation_codes": [v.code for v in audit.violations],
                    "violations": [v.model_dump() for v in audit.violations],
                },
            )
        strategy_id = req.spec.id
        snapshot_hash = audit.snapshot_hash
        ctx = compute_bound_indicators(df, req.spec.indicator_bindings)
        atr_series = qind.atr(df, length=14)
        entry_s = pd.Series(True, index=df.index, dtype=bool)
        for gate_expr in req.spec.hard_gates:
            entry_s = entry_s & evaluate_dsl_expression(gate_expr, ctx, df.index)
        entry_exprs = [req.spec.entry_dsl] if isinstance(req.spec.entry_dsl, str) else list(req.spec.entry_dsl)
        for expr in entry_exprs:
            entry_s = entry_s & evaluate_dsl_expression(expr, ctx, df.index)
        exit_exprs = [req.spec.exit_dsl] if isinstance(req.spec.exit_dsl, str) else list(req.spec.exit_dsl)
        exit_s = pd.Series(False, index=df.index, dtype=bool)
        for expr in exit_exprs:
            exit_s = exit_s | evaluate_dsl_expression(expr, ctx, df.index)
        risk_cfg = req.spec.risk
    else:
        strategy_id = str(req.strategy_id or "A1_TSMOM_EMA_ADX").strip()
        if strategy_id not in CANONICAL_STRATEGIES:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "UNKNOWN_STRATEGY_ID",
                    "message": f"Unknown v2 strategy_id={strategy_id!r}. Allowed: {list(CANONICAL_ORDER)}",
                },
            )
        spec_audit = compile_and_audit_spec(CANONICAL_STRATEGIES[strategy_id]["spec"])
        snapshot_hash = spec_audit.snapshot_hash
        entry_s, exit_s, atr_series, risk_cfg = _generate_canonical_signals(strategy_id, df)

    stop_mult = float(req.stop_loss_atr_mult) if req.stop_loss_atr_mult is not None else float(risk_cfg.stop_loss_atr_mult)
    tp_r_mult = float(req.take_profit_r_mult) if req.take_profit_r_mult is not None else float(risk_cfg.take_profit_r_mult)
    max_hold = int(req.max_holding_bars) if req.max_holding_bars is not None else int(risk_cfg.max_holding_bars)

    entry_arr = entry_s.to_numpy(dtype=bool)
    exit_arr = exit_s.to_numpy(dtype=bool)
    atr_arr = atr_series.to_numpy(dtype=np.float64)

    common_kwargs = {
        "symbol": symbol,
        "df": df,
        "dates": dates,
        "entry_flags": entry_arr,
        "exit_flags": exit_arr,
        "atr_arr": atr_arr,
        "initial_capital": float(req.initial_capital),
        "stop_loss_atr_mult": stop_mult,
        "take_profit_r_mult": tp_r_mult,
        "max_holding_bars": max_hold,
        "interval": norm_iv,
    }

    gross_run = _simulate_causal_next_open(
        **common_kwargs,
        cost_multiplier=0.0,
        max_bar_volume_pct=float(req.max_bar_volume_pct),
    )
    run_1x = _simulate_causal_next_open(
        **common_kwargs,
        cost_multiplier=1.0,
        max_bar_volume_pct=float(req.max_bar_volume_pct),
    )
    run_2x = _simulate_causal_next_open(
        **common_kwargs,
        cost_multiplier=2.0,
        max_bar_volume_pct=min(float(req.max_bar_volume_pct), 0.02),
    )
    run_3x = _simulate_causal_next_open(
        **common_kwargs,
        cost_multiplier=3.0,
        max_bar_volume_pct=min(float(req.max_bar_volume_pct), 0.02),
    )

    gross_ret = float(gross_run["return_pct"])
    net_1x = float(run_1x["return_pct"])
    cost_drag = round(gross_ret - net_1x, 4)
    breakeven_mult = round(max(0.0, gross_ret / cost_drag), 2) if cost_drag > 1e-9 else None

    horizon_summary = _compute_horizon_summary(
        symbol=symbol,
        opens=df["open"].to_numpy(dtype=np.float64),
        closes=df["close"].to_numpy(dtype=np.float64),
        entry_flags=entry_arr,
        initial_capital=float(req.initial_capital),
    )

    manifest_meta = snap.get("manifest") if isinstance(snap.get("manifest"), Mapping) else {}
    raw_manifest_sha = str(manifest_meta.get("snapshot_sha256") or manifest_meta.get("sha256") or "")
    parquet_sha = (
        raw_manifest_sha
        if len(raw_manifest_sha) == 64
        else hashlib.sha256(
            json.dumps(
                {
                    "symbol": symbol,
                    "interval": norm_iv,
                    "dates": [dates[0], dates[-1]],
                    "count": len(dates),
                    "last_close": float(df["close"].iloc[-1]),
                },
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()
    )

    ind_hash = compute_indicator_manifest_hash()
    det_payload = {
        "strategy_id": strategy_id,
        "snapshot_hash": snapshot_hash,
        "symbol": symbol,
        "interval": norm_iv,
        "bars": len(closed_bars),
        "net_1x": run_1x["return_pct"],
        "net_2x": run_2x["return_pct"],
        "net_3x": run_3x["return_pct"],
        "trades": len(run_1x["trades"]),
        "parquet_sha": parquet_sha,
    }
    deterministic_hash = hashlib.sha256(
        json.dumps(det_payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()

    return {
        "schema_version": "quantpilot.backtest_result/v2",
        "strategy_id": strategy_id,
        "snapshot_hash": snapshot_hash,
        "symbol": symbol,
        "market": normalize_market_code(symbol),
        "interval": norm_iv,
        "execution_timing": "NEXT_OPEN",
        "closed_bars_only": True,
        "bars_evaluated": len(closed_bars),
        "date_range": f"{dates[0]}..{dates[-1]}",
        "parquet_snapshot_sha256": parquet_sha,
        "execution_model_version": EXECUTION_MODEL_VERSION,
        "indicator_manifest_hash": ind_hash,
        "deterministic_hash": deterministic_hash,
        "metrics": {
            "gross_return_pct": gross_ret,
            "net_return_pct": net_1x,
            "cost_drag_pct": cost_drag,
            "sharpe_ratio": run_1x["sharpe_ratio"],
            "max_drawdown_pct": run_1x["max_drawdown_pct"],
            "closed_trade_count": run_1x["closed_trade_count"],
            "win_rate_pct": run_1x["win_rate_pct"],
            "avg_r_multiple": run_1x["avg_r_multiple"],
            "total_fees": run_1x["total_fees"],
            "total_slippage": run_1x["total_slippage"],
        },
        "stress_test": {
            "1x": {
                "cost_multiplier": 1.0,
                "return_pct": run_1x["return_pct"],
                "sharpe_ratio": run_1x["sharpe_ratio"],
                "avg_r_multiple": run_1x["avg_r_multiple"],
                "total_fees": run_1x["total_fees"],
                "total_slippage": run_1x["total_slippage"],
            },
            "2x": {
                "cost_multiplier": 2.0,
                "return_pct": run_2x["return_pct"],
                "sharpe_ratio": run_2x["sharpe_ratio"],
                "avg_r_multiple": run_2x["avg_r_multiple"],
                "total_fees": run_2x["total_fees"],
                "total_slippage": run_2x["total_slippage"],
            },
            "3x": {
                "cost_multiplier": 3.0,
                "return_pct": run_3x["return_pct"],
                "sharpe_ratio": run_3x["sharpe_ratio"],
                "avg_r_multiple": run_3x["avg_r_multiple"],
                "total_fees": run_3x["total_fees"],
                "total_slippage": run_3x["total_slippage"],
            },
            "breakeven_cost_mult": breakeven_mult,
            "passes_2x_gate": bool(float(run_2x["return_pct"]) > 0.0),
        },
        "horizon_summary": horizon_summary,
        "equity_curve": run_1x["equity_curve"],
        "trades": run_1x["trades"],
        "diagnostics": run_1x["diagnostics"],
    }
