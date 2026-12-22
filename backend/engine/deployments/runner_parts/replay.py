"""Day-by-day replay and deployment parity checks."""

from __future__ import annotations

import json
from typing import Any, Dict, List, Mapping, Optional, Sequence

import database
from engine.portfolio_backtester import prepare_portfolio_data, run_portfolio_backtest
from engine.risk_overlay import overlay_extra_symbols, parse_risk_overlay_config
from engine.universe_scope import SCOPE_MODE_FULL, resolve_universe_scope
from models.engine_models import (
    EngineDeployment,
    EngineFormalSignal,
    EngineStrategyVersion,
    EngineVirtualOrder,
    EngineVirtualPosition,
    EngineVirtualValuation,
)

from . import _runner, market_data, step
from .common import DEPLOYMENT_SCOPE_CEILING, _parse_json, _utcnow_naive
from .risk import _deployment_risk_policy


def replay_deployment_parity(
    deployment_id: int,
    *,
    lookback_bars: int = 60,
    bars_by_symbol: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
    benchmark_bars: Optional[Sequence[Mapping[str, Any]]] = None,
    max_nav_drift_bps: float = 120.0,
) -> Dict[str, Any]:
    """Accelerated Historical Shadow Replay & Backtest-vs-Shadow Parity Audit (V7.1).

    Creates an isolated ephemeral `VIRTUAL_PAPER` shadow deployment for the target deployment's
    frozen `EngineStrategyVersion`, steps it day-by-day through the real `step_deployment`
    state machine over the trailing `lookback_bars` trading days, compares every day against
    `run_portfolio_backtest` using the exact same `RiskOverlayConfig`, and cleans up all
    ephemeral DB rows cleanly without ever mutating the live deployment.
    """
    database.ensure_engine_tables()
    eff_lookback = max(10, min(int(lookback_bars or 60), 250))

    db = database.SessionLocal()
    try:
        src_dep = db.query(EngineDeployment).filter(EngineDeployment.id == int(deployment_id)).first()
        if src_dep is None:
            raise ValueError(f"未找到部署 ID={deployment_id}。")
        ver = db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id == src_dep.version_id).first()
        if ver is None:
            raise ValueError(f"部署 #{deployment_id} 关联的策略版本不存在。")

        dep_name = str(src_dep.name_zh)
        universe_ref = str(src_dep.universe_ref)
        benchmark_symbol = str(src_dep.benchmark_symbol)
        init_cap = float(src_dep.initial_capital or 100000.0)
        max_dd_limit = float(src_dep.max_allowed_dd_pct or 20.0)
        realistic_costs = bool(src_dep.realistic_costs)
        ver_id = int(ver.id)
        ver_kind = str(ver.kind or "dsl_cross_section").strip().lower()
        ver_source = str(ver.source_code_snapshot or "")
        frozen_params = _parse_json(ver.params_json, {})
    finally:
        db.close()

    spec_overlay_raw: Dict[str, Any] = {}
    try:
        parsed_src = json.loads(ver_source or "{}")
        if isinstance(parsed_src, Mapping):
            if isinstance(parsed_src.get("risk_overlay"), Mapping):
                spec_overlay_raw["risk_overlay"] = dict(parsed_src["risk_overlay"])
            for ok in ("cash_parking_symbol", "target_vol_pct"):
                if parsed_src.get(ok) is not None:
                    spec_overlay_raw[ok] = parsed_src.get(ok)
    except Exception:
        pass
    merged_overlay_in = dict(spec_overlay_raw)
    if isinstance(frozen_params, Mapping):
        if isinstance(frozen_params.get("risk_overlay"), Mapping):
            merged_overlay_in["risk_overlay"] = {
                **(merged_overlay_in.get("risk_overlay") or {}),
                **dict(frozen_params["risk_overlay"]),
            }
        for ok in ("regime_cash_shield", "daily_atr_stop_enabled", "cash_parking_symbol", "target_vol_pct"):
            if ok in frozen_params and frozen_params[ok] is not None:
                merged_overlay_in[ok] = frozen_params[ok]
    overlay_cfg = parse_risk_overlay_config(merged_overlay_in, legacy_shadow_default=True)
    extra_overlay_syms = overlay_extra_symbols(overlay_cfg)

    if bars_by_symbol is not None:
        raw_map = {str(k).strip().upper(): list(v) for k, v in bars_by_symbol.items() if v}
        bench_raw = list(benchmark_bars) if benchmark_bars is not None else raw_map.get(benchmark_symbol)
        scope = resolve_universe_scope(
            custom_symbols=list(raw_map.keys()),
            scope_mode=SCOPE_MODE_FULL,
            ceiling=max(DEPLOYMENT_SCOPE_CEILING, len(raw_map)),
        )
        syms = list(scope.members)
    else:
        scope = _runner(market_data)._resolve_frozen_scope(
            universe_ref=universe_ref,
            source_code=ver_source,
            frozen_params=frozen_params,
        )
        syms = list(scope.members)
        fetch_list = list(syms)
        for ex_s in extra_overlay_syms:
            if ex_s not in fetch_list:
                fetch_list.append(ex_s)
        if benchmark_symbol and benchmark_symbol not in fetch_list:
            fetch_list.append(benchmark_symbol)
        fetched = _runner(market_data)._fetch_bars_parallel(fetch_list, period="1y")
        bench_raw = fetched.get(benchmark_symbol)
        raw_map = {s: fetched[s] for s in list(syms) + list(extra_overlay_syms) if s in fetched}

    prepared = prepare_portfolio_data(
        raw_map,
        benchmark_symbol=benchmark_symbol,
        benchmark_bars=bench_raw,
        min_bars_per_symbol=20,
    )
    if not prepared.ohlcv_by_symbol or len(prepared.all_dates) < 25:
        raise ValueError("历史行情数据不足（少于 25 个交易日），无法执行影子盘历史加速回放与偏差核验。")

    n_back = max(5, min(eff_lookback, max(5, len(prepared.all_dates) - 20)))
    replay_dates = prepared.all_dates[-n_back:]
    win_start, win_end = replay_dates[0], replay_dates[-1]

    temp_dep_id: Optional[int] = None
    db_tmp = database.SessionLocal()
    try:
        ephemeral = EngineDeployment(
            name_zh=f"__replay_audit_{deployment_id}_{int(_utcnow_naive().timestamp())}"[:140],
            version_id=ver_id,
            mode="VIRTUAL_PAPER",
            universe_ref=universe_ref[:160],
            benchmark_symbol=benchmark_symbol[:32],
            timeframe="1d",
            initial_capital=init_cap,
            cash=init_cap,
            current_equity=init_cap,
            peak_equity=init_cap,
            max_drawdown_pct=0.0,
            max_allowed_dd_pct=99.0,
            realistic_costs=realistic_costs,
            status="RUNNING",
            guardian_state="HEALTHY",
            is_archived=True,
        )
        db_tmp.add(ephemeral)
        db_tmp.commit()
        db_tmp.refresh(ephemeral)
        temp_dep_id = int(ephemeral.id)
    finally:
        db_tmp.close()

    try:
        step_res = _runner(step).step_deployment(
            temp_dep_id,
            bars_by_symbol=raw_map,
            benchmark_bars=bench_raw,
            lookback_bars=n_back,
        )

        db_read = database.SessionLocal()
        try:
            vals = (
                db_read.query(EngineVirtualValuation)
                .filter(EngineVirtualValuation.deployment_id == temp_dep_id)
                .order_by(EngineVirtualValuation.bar_date.asc())
                .all()
            )
            filled_orders = (
                db_read.query(EngineVirtualOrder)
                .filter(
                    EngineVirtualOrder.deployment_id == temp_dep_id,
                    EngineVirtualOrder.status == "FILLED",
                )
                .all()
            )
            emitted_sigs = (
                db_read.query(EngineFormalSignal)
                .filter(EngineFormalSignal.deployment_id == temp_dep_id)
                .all()
            )
            shadow_curve = {v.bar_date: float(v.equity) for v in vals}
            max_conserv_err = max(
                (abs((float(v.cash) + float(v.holdings_value)) - float(v.equity)) for v in vals),
                default=0.0,
            )
            shadow_max_dd = max((float(v.drawdown_pct or 0.0) for v in vals), default=0.0)
            shadow_final_eq = float(vals[-1].equity) if vals else init_cap
            shadow_orders_cnt = len(filled_orders)
            sigs_cnt = len(emitted_sigs)
            risk_stop_cnt = sum(1 for s in emitted_sigs if s.action == "RISK_STOP")
        finally:
            db_read.close()
    finally:
        if temp_dep_id is not None:
            db_clean = database.SessionLocal()
            try:
                db_clean.query(EngineFormalSignal).filter_by(deployment_id=temp_dep_id).delete(synchronize_session=False)
                db_clean.query(EngineVirtualOrder).filter_by(deployment_id=temp_dep_id).delete(synchronize_session=False)
                db_clean.query(EngineVirtualPosition).filter_by(deployment_id=temp_dep_id).delete(synchronize_session=False)
                db_clean.query(EngineVirtualValuation).filter_by(deployment_id=temp_dep_id).delete(synchronize_session=False)
                db_clean.query(EngineDeployment).filter_by(id=temp_dep_id).delete(synchronize_session=False)
                db_clean.commit()
            finally:
                db_clean.close()

    db_pol = database.SessionLocal()
    try:
        parity_risk_policy = _deployment_risk_policy(db_pol)
    finally:
        db_pol.close()
    parity_max_pos_pct = float(parity_risk_policy.get("max_position_pct") or 20.0)
    parity_max_gross_pct = float(parity_risk_policy.get("max_gross_exposure_pct") or 95.0)
    parity_halve_dd_pct = float(parity_risk_policy.get("halve_drawdown_pct") or 5.0)
    parity_max_dd_pct = float(parity_risk_policy.get("max_total_drawdown_pct") or 10.0)

    bt_res = run_portfolio_backtest(
        kind=ver_kind,
        source_code=ver_source,
        prepared=prepared,
        name_zh=dep_name,
        universe_ref=universe_ref,
        params=frozen_params,
        initial_capital=init_cap,
        realistic_costs=realistic_costs,
        risk_overlay=overlay_cfg.to_dict(),
        policy_max_position_pct=parity_max_pos_pct,
        policy_max_gross_exposure_pct=parity_max_gross_pct,
        policy_halve_drawdown_pct=parity_halve_dd_pct,
        policy_max_total_drawdown_pct=parity_max_dd_pct,
        start_date=win_start,
        end_date=win_end,
        warmup_bars=0,
        lightweight=False,
    )
    bt_curve_rows = bt_res.get("equity_curve") or []
    bt_curve = {str(pt["date"]): float(pt["equity"]) for pt in bt_curve_rows}
    bt_final_eq = float((bt_res.get("metrics") or {}).get("final_equity") or init_cap)
    bt_ret_pct = float((bt_res.get("metrics") or {}).get("total_return_pct") or 0.0)
    bt_max_dd = float((bt_res.get("metrics") or {}).get("max_drawdown_pct") or 0.0)
    bt_trade_cnt = int((bt_res.get("metrics") or {}).get("trade_count") or 0)

    shadow_ret_pct = ((shadow_final_eq / max(init_cap, 1e-9)) - 1.0) * 100.0
    final_drift_bps = (abs(shadow_final_eq - bt_final_eq) / max(init_cap, 1e-9)) * 10000.0

    comparison: List[Dict[str, Any]] = []
    max_daily_drift_bps = 0.0
    for dt in replay_dates:
        b_eq = bt_curve.get(dt)
        s_eq = shadow_curve.get(dt)
        if b_eq is None or s_eq is None:
            continue
        d_bps = (abs(s_eq - b_eq) / max(init_cap, 1e-9)) * 10000.0
        if d_bps > max_daily_drift_bps:
            max_daily_drift_bps = d_bps
        comparison.append(
            {
                "date": dt,
                "backtest_equity": round(b_eq, 2),
                "shadow_equity": round(s_eq, 2),
                "drift_bps": round(d_bps, 2),
            }
        )

    parity_ok = (
        final_drift_bps <= float(max_nav_drift_bps)
        and max_conserv_err < 0.05
        and len(comparison) >= max(2, len(replay_dates) // 2)
    )
    verdict = "PASS" if parity_ok else "WARN"
    summary_zh = (
        f"历史影子回放核验{'通过' if parity_ok else '存在偏差提示'}（{win_start} ~ {win_end}，共 {len(comparison)} 个交易日）："
        f"回测收益 {bt_ret_pct:+.2f}% vs 影子盘回放 {shadow_ret_pct:+.2f}%，"
        f"期末净值偏差 {final_drift_bps:.1f} bps（最大日偏差 {max_daily_drift_bps:.1f} bps），"
        f"账本守恒最大误差 {max_conserv_err:.4f}，模拟成交 {shadow_orders_cnt} 笔 / 正式信号 {sigs_cnt} 条。"
    )

    return {
        "deployment_id": int(deployment_id),
        "deployment_name_zh": dep_name,
        "version_id": ver_id,
        "kind": ver_kind,
        "window_start": win_start,
        "window_end": win_end,
        "trading_days": len(comparison),
        "initial_capital": round(init_cap, 2),
        "max_allowed_dd_pct": max_dd_limit,
        "risk_overlay": overlay_cfg.to_dict(),
        "parity_verdict": verdict,
        "nav_drift_bps": round(final_drift_bps, 2),
        "max_daily_drift_bps": round(max_daily_drift_bps, 2),
        "ledger_max_conservation_error": round(max_conserv_err, 6),
        "backtest_final_equity": round(bt_final_eq, 2),
        "shadow_final_equity": round(shadow_final_eq, 2),
        "backtest_return_pct": round(bt_ret_pct, 2),
        "shadow_return_pct": round(shadow_ret_pct, 2),
        "return_diff_pct": round(shadow_ret_pct - bt_ret_pct, 2),
        "backtest_max_dd_pct": round(bt_max_dd, 2),
        "shadow_max_dd_pct": round(shadow_max_dd, 2),
        "backtest_trade_count": bt_trade_cnt,
        "shadow_filled_orders_count": shadow_orders_cnt,
        "signals_emitted_count": sigs_cnt,
        "risk_stop_signals_count": risk_stop_cnt,
        "processed_bars": int(step_res.get("processed_bars") or 0),
        "equity_comparison": comparison[-120:],
        "summary_plain_zh": summary_zh,
    }
