"""Closed-bar deployment processing and virtual execution in one transaction."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

import pandas as pd
from sqlalchemy.exc import IntegrityError

import database
from backtest.execution_model import (
    compute_leg_execution,
    is_bar_suspended,
    is_limit_locked,
    resolve_market_execution_spec,
    round_buy_quantity,
    round_sell_quantity,
)
from engine.builtin_portfolio_adapters import BuiltinPortfolioEvaluator, compile_builtin_portfolio_spec
from engine.portfolio_backtester import (
    _apply_dsl_param_overrides,
    _apply_portfolio_constraints,
    _clamp_weights_pct_to_policy,
    _collect_v2_intents_by_date,
    _is_causal_rebalance_day,
    prepare_portfolio_data,
    resolve_portfolio_constraint_spec,
)
from engine.risk_overlay import (
    RiskOverlayConfig,
    apply_cash_parking_overlay,
    apply_vol_target_overlay,
    compute_regime_scale,
    evaluate_daily_position_stops,
    overlay_extra_symbols,
    parse_risk_overlay_config,
)
from engine.strategy_verdict import evaluate_version_row
from engine.universe_scope import SCOPE_MODE_FULL, resolve_universe_scope
from models.engine_models import (
    EngineDeployment,
    EngineFormalSignal,
    EngineStrategyVersion,
    EngineVirtualOrder,
    EngineVirtualPosition,
    EngineVirtualValuation,
)

from . import _runner, market_data
from .common import (
    DEPLOYMENT_SCOPE_CEILING,
    WEIGHT_CHANGE_THRESHOLD_PCT,
    _add_calendar_days,
    _parse_json,
    _utcnow_naive,
    _validity_days_for_schedule,
)
from .deployments import (
    _deployment_config_matches_evidence,
    _runtime_execution_config_matches_evidence,
    serialize_deployment,
)
from .guardian import _evaluate_guardian, _update_posterior_outcomes_for_deployment
from .market_data import _frozen_universe_freshness_issues
from .risk import _deployment_risk_gate, _deployment_risk_policy, _same_day_bought_qty
from .signals import build_construction_record, serialize_formal_signal


def step_deployment(
    deployment_id: int,
    *,
    bars_by_symbol: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
    benchmark_bars: Optional[Sequence[Mapping[str, Any]]] = None,
    lookback_bars: int = 1,
    enforce_freshness: bool = False,
    max_stale_days: int = 7,
    as_of_today: Optional[str] = None,
) -> Dict[str, Any]:
    """Process closed market bars strictly after `last_watermark_date` with 100% replay idempotency."""
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        dep = db.query(EngineDeployment).filter(EngineDeployment.id == int(deployment_id)).first()
        if dep is None:
            raise LookupError("未找到该策略部署。")
        if dep.status == "STOPPED" or dep.guardian_state == "RETIRED":
            ver = db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id == dep.version_id).first()
            return {
                "deployment": serialize_deployment(dep, ver),
                "processed_bars": 0,
                "already_up_to_date": False,
                "skipped_paused": True,
                "new_signals_count": 0,
                "filled_virtual_orders": 0,
                "summary_plain_zh": f"部署当前处于 {dep.status}（守护状态 {dep.guardian_state}），已停止执行。",
            }

        ver = db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id == dep.version_id).first()
        if ver is None:
            raise ValueError("关联的策略版本不存在。")

        effective_evidence = evaluate_version_row(ver)
        evidence_execution_config = _parse_json(
            getattr(ver, "evidence_execution_config_json", None), {}
        )
        if not isinstance(evidence_execution_config, Mapping):
            evidence_execution_config = {}
        client_bar_override = bars_by_symbol is not None or benchmark_bars is not None
        runtime_stop_loss_pct = (
            float(evidence_execution_config["stop_loss_pct"])
            if evidence_execution_config.get("stop_loss_pct") is not None
            else None
        )
        runtime_cost_multiplier = float(
            evidence_execution_config.get("cost_multiplier") or 1.0
        )
        runtime_warmup_bars = int(
            evidence_execution_config.get("warmup_bars") or 30
        )
        runtime_max_single_weight = float(
            evidence_execution_config.get("max_single_weight") or 0.35
        )
        frozen_params = _parse_json(ver.params_json, {})
        kind_norm = str(ver.kind or "dsl_cross_section").strip().lower()
        pre_spec_overlay: Dict[str, Any] = {}
        try:
            parsed_src = json.loads(ver.source_code_snapshot or "{}")
            if isinstance(parsed_src, Mapping):
                if isinstance(parsed_src.get("risk_overlay"), Mapping):
                    pre_spec_overlay["risk_overlay"] = dict(parsed_src["risk_overlay"])
                for ok in ("cash_parking_symbol", "target_vol_pct"):
                    if parsed_src.get(ok) is not None:
                        pre_spec_overlay[ok] = parsed_src.get(ok)
        except Exception:
            pass
        merged_overlay_in = dict(pre_spec_overlay)
        if isinstance(frozen_params, Mapping):
            if isinstance(frozen_params.get("risk_overlay"), Mapping):
                merged_overlay_in["risk_overlay"] = {
                    **(merged_overlay_in.get("risk_overlay") or {}),
                    **dict(frozen_params["risk_overlay"]),
                }
            for ok in ("regime_cash_shield", "daily_atr_stop_enabled", "cash_parking_symbol", "target_vol_pct"):
                if ok in frozen_params and frozen_params[ok] is not None:
                    merged_overlay_in[ok] = frozen_params[ok]
        overlay_cfg: RiskOverlayConfig = parse_risk_overlay_config(
            merged_overlay_in,
            legacy_shadow_default=not bool(evidence_execution_config),
        )
        if dep.mode != "VIRTUAL_PAPER" and overlay_cfg.daily_atr_stop_enabled:
            overlay_cfg = RiskOverlayConfig(
                **{**overlay_cfg.to_dict(), "daily_atr_stop_enabled": False}
            )
        extra_overlay_syms = overlay_extra_symbols(overlay_cfg)

        # Resolve & load market bars
        if bars_by_symbol is not None:
            raw_map = {str(k).strip().upper(): list(v) for k, v in bars_by_symbol.items() if v}
            bench_raw = list(benchmark_bars) if benchmark_bars is not None else raw_map.get(dep.benchmark_symbol)
            scope = resolve_universe_scope(
                custom_symbols=list(raw_map.keys()),
                scope_mode=SCOPE_MODE_FULL,
                ceiling=max(DEPLOYMENT_SCOPE_CEILING, len(raw_map)),
            )
            syms = list(scope.members)
        else:
            scope = _runner(market_data)._resolve_frozen_scope(
                universe_ref=dep.universe_ref,
                source_code=ver.source_code_snapshot,
                frozen_params=frozen_params,
            )
            syms = list(scope.members)
            if not syms:
                dep.status = "DATA_BLOCKED"
                dep.last_evaluated_at = _utcnow_naive()
                dep.last_summary_zh = "标的池为空，已阻断正式信号生成。"
                db.commit()
                return {
                    "deployment": serialize_deployment(dep, ver),
                    "processed_bars": 0,
                    "already_up_to_date": False,
                    "data_blocked": True,
                    "new_signals_count": 0,
                    "filled_virtual_orders": 0,
                    "universe_scope": scope.to_dict(),
                    "summary_plain_zh": dep.last_summary_zh,
                }
            fetch_list = list(syms)
            for ex_s in extra_overlay_syms:
                if ex_s not in fetch_list:
                    fetch_list.append(ex_s)
            if dep.benchmark_symbol and dep.benchmark_symbol not in fetch_list:
                fetch_list.append(dep.benchmark_symbol)
            fetched = _runner(market_data)._fetch_bars_parallel(fetch_list, period="1y")
            bench_raw = fetched.get(dep.benchmark_symbol)
            raw_map = {s: fetched[s] for s in list(syms) + list(extra_overlay_syms) if s in fetched}

        prepared = prepare_portfolio_data(
            raw_map,
            benchmark_symbol=dep.benchmark_symbol,
            benchmark_bars=bench_raw,
            min_bars_per_symbol=max(20, runtime_warmup_bars + 1),
        )

        # Data Availability & Freshness Block (C09 / Manual Ch. 11.4)
        freshness_reference_date: Optional[str] = None
        frozen_freshness_issues: List[Dict[str, Any]] = []
        if not prepared.ohlcv_by_symbol or not prepared.all_dates:
            dep.status = "DATA_BLOCKED"
            dep.last_evaluated_at = _utcnow_naive()
            dep.last_summary_zh = "数据延迟或缺失：未能获取到有效闭合日线行情，暂不产生正式信号。"
            db.commit()
            return {
                "deployment": serialize_deployment(dep, ver),
                "processed_bars": 0,
                "already_up_to_date": False,
                "data_blocked": True,
                "new_signals_count": 0,
                "filled_virtual_orders": 0,
                "universe_scope": scope.to_dict(),
                "summary_plain_zh": dep.last_summary_zh,
            }

        latest_avail_date = prepared.all_dates[-1]
        if enforce_freshness:
            ref_today = as_of_today or datetime.now(timezone.utc).strftime("%Y-%m-%d")
            freshness_reference_date = str(ref_today)[:10]
            try:
                gap_days = (
                    datetime.strptime(freshness_reference_date, "%Y-%m-%d")
                    - datetime.strptime(latest_avail_date[:10], "%Y-%m-%d")
                ).days
            except Exception:
                gap_days = 0
            if gap_days > max(2, int(max_stale_days)):
                dep.status = "DATA_BLOCKED"
                dep.last_evaluated_at = _utcnow_naive()
                dep.last_summary_zh = (
                    f"数据延迟阻断：最新闭合日线停留在 {latest_avail_date}（滞后 {gap_days} 天），按规则暂停产出正式信号。"
                )
                db.commit()
                return {
                    "deployment": serialize_deployment(dep, ver),
                    "processed_bars": 0,
                    "already_up_to_date": False,
                    "data_blocked": True,
                    "new_signals_count": 0,
                    "filled_virtual_orders": 0,
                    "universe_scope": scope.to_dict(),
                    "summary_plain_zh": dep.last_summary_zh,
                }

        if dep.status == "DATA_BLOCKED":
            dep.status = "RUNNING"

        # Determine unprocessed closed bars strictly after watermark (C08 idempotency!)
        all_dates = prepared.all_dates
        if dep.last_watermark_date is not None:
            target_dates = [d for d in all_dates if d > dep.last_watermark_date]
        else:
            n_back = max(1, min(int(lookback_bars or 1), max(1, len(all_dates) - 20)))
            target_dates = all_dates[-n_back:]

        if not target_dates:
            # Even if watermark is already up to date, refresh posterior outcomes idempotently
            _update_posterior_outcomes_for_deployment(db, dep, prepared.ohlcv_by_symbol)
            dep.last_evaluated_at = _utcnow_naive()
            db.commit()
            return {
                "deployment": serialize_deployment(dep, ver),
                "processed_bars": 0,
                "already_up_to_date": True,
                "new_signals_count": 0,
                "filled_virtual_orders": 0,
                "universe_scope": scope.to_dict(),
                "summary_plain_zh": f"水位已对齐至最新闭合日线 {dep.last_watermark_date}，重复运行零新增信号（幂等通过）。",
            }

        # Prepare frozen strategy execution program
        compiled_dsl = None
        compiled_builtin = None
        builtin_evaluator = None
        v2_intents_by_date: Dict[str, Dict[str, List[Dict[str, Any]]]] = {}

        if kind_norm == "dsl_cross_section":
            compiled_dsl, _ = _apply_dsl_param_overrides(ver.source_code_snapshot, frozen_params)
            eff_rebalance = compiled_dsl.rebalance
            eff_top_n = compiled_dsl.top_n
            eff_weight_scheme = str(
                getattr(compiled_dsl, "weight_scheme", None) or "equal"
            ).lower()
        elif kind_norm == "builtin_portfolio":
            compiled_builtin = compile_builtin_portfolio_spec(
                ver.source_code_snapshot,
                param_overrides=frozen_params,
            )
            builtin_evaluator = BuiltinPortfolioEvaluator(
                compiled_builtin,
                prepared.ohlcv_by_symbol,
                prepared.feature_panels,
            )
            eff_rebalance = compiled_builtin.rebalance
            eff_top_n = compiled_builtin.top_n
            eff_weight_scheme = str(
                getattr(compiled_builtin, "weight_scheme", None) or "equal"
            ).lower()
        else:
            eff_rebalance = str(frozen_params.get("rebalance") or "daily").lower()
            eff_top_n = max(1, min(int(frozen_params.get("top_n") or 8), 30))
            eff_weight_scheme = str(
                frozen_params.get("weight_scheme") or "equal"
            ).lower()
            v2_intents_by_date, _ = _collect_v2_intents_by_date(
                ver.source_code_snapshot,
                prepared,
                params=frozen_params,
                max_date=target_dates[-1],
            )

        symbols = sorted(prepared.ohlcv_by_symbol.keys())
        frozen_symbols = _parse_json(
            getattr(ver, "evidence_universe_symbols_json", None), []
        )
        frozen_symbols = (
            sorted(
                {
                    str(symbol).strip().upper()
                    for symbol in frozen_symbols
                    if str(symbol).strip()
                }
            )
            if isinstance(frozen_symbols, list)
            else []
        )
        if enforce_freshness and frozen_symbols and freshness_reference_date:
            frozen_freshness_issues = _frozen_universe_freshness_issues(
                prepared,
                frozen_symbols,
                reference_date=freshness_reference_date,
                max_stale_days=max_stale_days,
            )
        frozen_freshness_matches = bool(frozen_symbols) and not frozen_freshness_issues
        runtime_execution_config = {
            "kind": kind_norm,
            "interval": "1d",
            "initial_capital": float(dep.initial_capital or 0.0),
            "max_single_weight": runtime_max_single_weight,
            "stop_loss_pct": runtime_stop_loss_pct,
            "realistic_costs": bool(dep.realistic_costs),
            "cost_multiplier": runtime_cost_multiplier,
            "warmup_bars": runtime_warmup_bars,
            "rebalance": eff_rebalance,
            "top_n": eff_top_n,
            "weight_scheme": eff_weight_scheme,
            "risk_overlay": overlay_cfg.to_dict(),
            "benchmark_symbol": str(dep.benchmark_symbol or "").upper(),
        }
        runtime_config_matches = _runtime_execution_config_matches_evidence(
            evidence_execution_config, runtime_execution_config
        )
        frozen_universe_matches = bool(frozen_symbols) and frozen_symbols == symbols

        # 正式信号必须同时满足服务端证据、部署设置、实际执行配置、行情来源和冻结股票池。
        formal_eligible = (
            bool(effective_evidence.get("formal_eligible"))
            and _deployment_config_matches_evidence(dep, ver)
            and runtime_config_matches
            and frozen_universe_matches
            and frozen_freshness_matches
            and not client_bar_override
            and str(dep.timeframe or "1d").lower() == "1d"
            and (
                runtime_stop_loss_pct is None
                or dep.mode == "VIRTUAL_PAPER"
            )
        )
        classification = (
            "FORMAL"
            if (formal_eligible and dep.mode in ("FORMAL_NOTIFY", "VIRTUAL_PAPER"))
            else "RESEARCH_OBSERVE"
        )
        signal_data_quality = (
            "CLIENT_OVERRIDE" if client_bar_override else "SERVER_MARKET_DATA"
        )
        specs = {
            s: resolve_market_execution_spec(s, cost_multiplier=runtime_cost_multiplier)
            for s in symbols
        }

        # Fast bar & prev_close maps
        bar_lookup: Dict[str, Dict[str, Dict[str, float]]] = {}
        prev_close_lookup: Dict[str, Dict[str, float]] = {}
        for sym in symbols:
            df = prepared.ohlcv_by_symbol[sym]
            b_map: Dict[str, Dict[str, float]] = {}
            pc_map: Dict[str, float] = {}
            prev_c: Optional[float] = None
            for d_idx, row in df.iterrows():
                c_v = float(row["close"])
                b_map[d_idx] = {
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": c_v,
                    "volume": float(row["volume"]),
                }
                if prev_c is not None:
                    pc_map[d_idx] = prev_c
                prev_c = c_v
            bar_lookup[sym] = b_map
            prev_close_lookup[sym] = pc_map

        # Load current virtual positions & active signal weights
        pos_rows = {
            p.symbol: p
            for p in db.query(EngineVirtualPosition).filter(EngineVirtualPosition.deployment_id == dep.id).all()
        }
        active_sig_rows = {
            s.symbol: s
            for s in db.query(EngineFormalSignal)
            .filter(
                EngineFormalSignal.deployment_id == dep.id,
                EngineFormalSignal.opportunity_status.in_(("NEW", "ACTIVE")),
            )
            .all()
        }

        # Benchmark baseline
        bench_df = prepared.benchmark_df
        first_val = (
            db.query(EngineVirtualValuation)
            .filter(EngineVirtualValuation.deployment_id == dep.id)
            .order_by(EngineVirtualValuation.bar_date.asc())
            .first()
        )
        bench_base_px: Optional[float] = None
        if not bench_df.empty:
            anchor_d = first_val.bar_date if first_val else target_dates[0]
            prior_b = bench_df.loc[bench_df.index <= anchor_d]
            if not prior_b.empty:
                bench_base_px = float(prior_b["close"].iloc[-1])

        new_signals_emitted: List[EngineFormalSignal] = []
        filled_orders_count = 0
        # Keep `prev_date_cursor = None` when a brand-new deployment has no prior watermark yet
        # so `_is_causal_rebalance_day(dk, None, eff_rebalance)` fires its initial entry on Day 1,
        # achieving exact schedule parity with `portfolio_backtester.py` across weekly/monthly cadences.
        prev_date_cursor = dep.last_watermark_date

        for dk in target_dates:
            # ------------------------------------------------------------------
            # 1) Execute PENDING_NEXT_OPEN virtual orders at today's open
            # ------------------------------------------------------------------
            pending_orders = (
                db.query(EngineVirtualOrder)
                .filter(
                    EngineVirtualOrder.deployment_id == dep.id,
                    EngineVirtualOrder.status == "PENDING_NEXT_OPEN",
                    EngineVirtualOrder.signal_bar_date < dk,
                )
                .order_by(EngineVirtualOrder.side.desc(), EngineVirtualOrder.id.asc())  # SELL ("SELL") > BUY ("BUY")!
                .all()
            )
            if pending_orders:
                open_pos_val = 0.0
                for sym, pr in pos_rows.items():
                    if pr.quantity <= 1e-9:
                        continue
                    b = bar_lookup.get(sym, {}).get(dk)
                    px = b["open"] if b else float(pr.last_price or pr.avg_entry_price)
                    open_pos_val += float(pr.quantity) * px
                open_eq = float(dep.cash) + open_pos_val

                for vo in pending_orders:
                    sym = vo.symbol
                    risk_increase_blocked = (
                        vo.side == "BUY"
                        and (
                            str(dep.status or "").upper() == "PAUSED"
                            or str(dep.guardian_state or "").upper()
                            == "PAUSED_BY_GUARDIAN"
                        )
                    )
                    if risk_increase_blocked:
                        vo.status = "BLOCKED_BY_GUARDIAN"
                        vo.filled_bar_date = dk
                        vo.reason_zh = "策略已暂停新增风险，原待开仓委托不再执行"
                        sig_row = (
                            db.query(EngineFormalSignal)
                            .filter(EngineFormalSignal.id == vo.signal_id)
                            .first()
                            if vo.signal_id
                            else None
                        )
                        if sig_row:
                            sig_row.execution_status = "BLOCKED_BY_GUARDIAN"
                        continue
                    b = bar_lookup.get(sym, {}).get(dk)
                    if b is None:
                        # Market holiday for this symbol — keep pending for its next trading session
                        continue
                    spec = specs.get(sym) or resolve_market_execution_spec(
                        sym, cost_multiplier=runtime_cost_multiplier
                    )
                    sig_row = (
                        db.query(EngineFormalSignal).filter(EngineFormalSignal.id == vo.signal_id).first()
                        if vo.signal_id
                        else None
                    )

                    if is_bar_suspended(b):
                        vo.status = "REJECTED_SUSPENDED"
                        vo.filled_bar_date = dk
                        vo.reason_zh = f"{dk} 停牌（成交量为 0），按真实规则拒绝虚拟成交"
                        if sig_row:
                            sig_row.execution_status = "VIRTUAL_REJECTED"
                        continue

                    if is_limit_locked(b, prev_close_lookup.get(sym, {}).get(dk), spec, vo.side):
                        vo.status = "REJECTED_LIMIT_LOCKED"
                        vo.filled_bar_date = dk
                        vo.reason_zh = f"{dk} 开盘涨跌停一字锁死，按真实规则无法成交"
                        if sig_row:
                            sig_row.execution_status = "VIRTUAL_REJECTED"
                        continue

                    pr = pos_rows.get(sym)
                    held_qty = float(pr.quantity) if pr else 0.0

                    if vo.side == "SELL":
                        # A-share T+1 is enforced by the same RiskGuard below with
                        # same_day_bought_qty, so the rejection status is REJECTED_RISK_GUARD
                        # (not a separate deployment-only T+1 status).
                        tgt_val = open_eq * (float(vo.target_weight_pct) / 100.0)
                        tgt_q = round_buy_quantity(tgt_val / max(b["open"], 1e-9), spec) if vo.target_weight_pct > 0 else 0.0
                        sell_q = max(0.0, held_qty - tgt_q)
                        if vo.target_weight_pct > 0:
                            sell_q = round_sell_quantity(sell_q, spec, allow_odd_lot=True)
                        if sell_q <= 1e-9:
                            vo.status = "CANCELLED"
                            vo.filled_bar_date = dk
                            vo.reason_zh = "无需减仓（当前持仓已满足目标比例）"
                            continue

                        # SELL is closing risk, but must still pass venue rules (A-share T+1 etc.).
                        sell_gate = _deployment_risk_gate(
                            db,
                            dep,
                            symbol=sym,
                            side="SELL",
                            quantity=sell_q,
                            price=float(b["open"]),
                            current_equity=open_eq,
                            existing_qty=held_qty,
                            existing_value=held_qty * float(b["open"]),
                            holdings_value=0.0,
                            held_symbols=[],
                            prices_unreliable=False,
                            same_day_bought_qty=_same_day_bought_qty(db, int(dep.id), sym, str(dk)),
                        )
                        if not sell_gate["allowed"]:
                            vo.status = "REJECTED_RISK_GUARD"
                            vo.filled_bar_date = dk
                            vo.reason_zh = f"RiskGuard 拒绝减仓：{sell_gate['reason']}"[:900]
                            if sig_row:
                                sig_row.execution_status = "VIRTUAL_REJECTED"
                            continue

                        leg = compute_leg_execution(
                            side="SELL",
                            desired_qty=sell_q,
                            raw_exec_price=b["open"],
                            bar_volume=b["volume"],
                            spec=spec,
                            realistic_costs=bool(dep.realistic_costs),
                        )
                        f_qty = float(leg["qty"])
                        if f_qty <= 1e-9:
                            vo.status = "REJECTED_SUSPENDED"
                            vo.filled_bar_date = dk
                            vo.reason_zh = "柱成交量不足以支持最小卖出单位"
                            if sig_row:
                                sig_row.execution_status = "VIRTUAL_REJECTED"
                            continue

                        f_px = float(leg["fill_price"])
                        notional = float(leg["notional"])
                        fee = float(leg["fee"])
                        slip = float(leg["slippage_cost"])
                        avg_c = float(pr.avg_entry_price) if pr else f_px
                        realized = (f_px - avg_c) * f_qty - fee

                        dep.cash = float(dep.cash) + notional - fee
                        dep.total_virtual_trades = int(dep.total_virtual_trades or 0) + 1
                        vo.desired_qty = sell_q
                        vo.filled_qty = f_qty
                        vo.raw_open_price = b["open"]
                        vo.fill_price = f_px
                        vo.notional = notional
                        vo.fee = fee
                        vo.slippage_cost = slip
                        vo.slippage_bps = round(((b["open"] - f_px) / max(b["open"], 1e-9)) * 10000.0, 2)
                        vo.gap_plus_slip_bps = round(
                            ((vo.reference_close_price - f_px) / max(vo.reference_close_price, 1e-9)) * 10000.0, 2
                        )
                        vo.realized_pnl = realized
                        vo.filled_bar_date = dk
                        vo.status = "FILLED"
                        filled_orders_count += 1
                        if sig_row:
                            sig_row.execution_status = "VIRTUAL_FILLED"

                        if pr:
                            pr.quantity = max(0.0, float(pr.quantity) - f_qty)
                            pr.realized_pnl = float(pr.realized_pnl or 0.0) + realized
                            pr.target_weight_pct = float(vo.target_weight_pct)
                            if pr.quantity <= 1e-9:
                                pr.avg_entry_price = 0.0
                                pr.market_value = 0.0
                                pr.unrealized_pnl = 0.0
                    else:
                        # BUY order
                        tgt_val = open_eq * (float(vo.target_weight_pct) / 100.0)
                        est_rate = spec.commission_rate + spec.buy_tax_rate + spec.base_slippage_pct
                        tgt_q = round_buy_quantity(tgt_val / (b["open"] * (1.0 + max(0.002, est_rate * 2.0))), spec)
                        add_q = max(0.0, tgt_q - held_qty)
                        max_afford = round_buy_quantity(
                            max(0.0, float(dep.cash) - spec.min_commission)
                            / (b["open"] * (1.0 + max(0.002, est_rate * 2.0))),
                            spec,
                        )
                        buy_q = min(round_buy_quantity(add_q, spec), max_afford)
                        if buy_q <= 1e-9:
                            vo.status = "REJECTED_CASH"
                            vo.filled_bar_date = dk
                            vo.reason_zh = "可用虚拟现金不足购买最小整手份额"
                            if sig_row:
                                sig_row.execution_status = "VIRTUAL_REJECTED"
                            continue

                        # S3-C2: every NEW deployment exposure must pass the same RiskGuard.
                        holdings_value = 0.0
                        held_symbols: List[str] = []
                        prices_unreliable = False
                        for sym2, pr2 in pos_rows.items():
                            if float(pr2.quantity or 0.0) <= 1e-9:
                                continue
                            b2 = bar_lookup.get(sym2, {}).get(dk)
                            px2 = (
                                float(b2["open"])
                                if b2
                                else float(pr2.last_price or pr2.avg_entry_price or 0.0)
                            )
                            holdings_value += float(pr2.quantity) * px2
                            held_symbols.append(str(sym2))
                            if b2 is None and float(pr2.last_price or 0.0) <= 0:
                                prices_unreliable = True
                        gate = _deployment_risk_gate(
                            db,
                            dep,
                            symbol=sym,
                            side="BUY",
                            quantity=buy_q,
                            price=b["open"],
                            current_equity=open_eq,
                            existing_qty=held_qty,
                            existing_value=held_qty * float(b["open"]),
                            holdings_value=holdings_value,
                            held_symbols=held_symbols,
                            prices_unreliable=prices_unreliable,
                            cash_parking_symbol=(
                                str(overlay_cfg.cash_parking_symbol)
                                if getattr(overlay_cfg, "cash_parking_symbol", None)
                                else None
                            ),
                        )
                        if not gate["allowed"]:
                            vo.status = "REJECTED_RISK_GUARD"
                            vo.filled_bar_date = dk
                            vo.reason_zh = f"RiskGuard 拒绝新开仓：{gate['reason']}"[:900]
                            if sig_row:
                                sig_row.execution_status = "VIRTUAL_REJECTED"
                            continue
                        risk_scale = max(0.0, min(1.0, float(gate.get("size_multiplier") or 1.0)))
                        if risk_scale < 1.0:
                            scaled_q = round_buy_quantity(buy_q * risk_scale, spec)
                            if scaled_q <= 1e-9:
                                vo.status = "REJECTED_RISK_GUARD"
                                vo.filled_bar_date = dk
                                vo.reason_zh = f"RiskGuard 半仓减速后不足最小交易单位：{gate['reason']}"[:900]
                                if sig_row:
                                    sig_row.execution_status = "VIRTUAL_REJECTED"
                                continue
                            buy_q = scaled_q
                            vo.reason_zh = (f"{vo.reason_zh}【RiskGuard 减仓 {risk_scale:.2f}x】")[:900]

                        leg = compute_leg_execution(
                            side="BUY",
                            desired_qty=buy_q,
                            raw_exec_price=b["open"],
                            bar_volume=b["volume"],
                            spec=spec,
                            realistic_costs=bool(dep.realistic_costs),
                        )
                        f_qty = float(leg["qty"])
                        total_cost = float(leg["notional"]) + float(leg["fee"])
                        if f_qty <= 1e-9 or total_cost > float(dep.cash):
                            vo.status = "REJECTED_CASH"
                            vo.filled_bar_date = dk
                            vo.reason_zh = "滑点与费用计入后超出可用虚拟现金，已安全拒单"
                            if sig_row:
                                sig_row.execution_status = "VIRTUAL_REJECTED"
                            continue

                        f_px = float(leg["fill_price"])
                        notional = float(leg["notional"])
                        fee = float(leg["fee"])
                        slip = float(leg["slippage_cost"])

                        dep.cash = float(dep.cash) - total_cost
                        dep.total_virtual_trades = int(dep.total_virtual_trades or 0) + 1
                        vo.desired_qty = buy_q
                        vo.filled_qty = f_qty
                        vo.raw_open_price = b["open"]
                        vo.fill_price = f_px
                        vo.notional = notional
                        vo.fee = fee
                        vo.slippage_cost = slip
                        vo.slippage_bps = round(((f_px - b["open"]) / max(b["open"], 1e-9)) * 10000.0, 2)
                        vo.gap_plus_slip_bps = round(
                            ((f_px - vo.reference_close_price) / max(vo.reference_close_price, 1e-9)) * 10000.0, 2
                        )
                        vo.filled_bar_date = dk
                        vo.status = "FILLED"
                        filled_orders_count += 1
                        if sig_row:
                            sig_row.execution_status = "VIRTUAL_FILLED"

                        if pr is None:
                            pr = EngineVirtualPosition(
                                deployment_id=dep.id,
                                symbol=sym,
                                market=spec.market,
                                currency=spec.currency,
                                quantity=f_qty,
                                avg_entry_price=(notional + fee) / max(f_qty, 1e-9),
                                last_price=b["close"],
                                market_value=f_qty * b["close"],
                                target_weight_pct=float(vo.target_weight_pct),
                                realized_pnl=0.0,
                                unrealized_pnl=(b["close"] - ((notional + fee) / max(f_qty, 1e-9))) * f_qty,
                                last_buy_date=dk,
                            )
                            db.add(pr)
                            db.flush()
                            pos_rows[sym] = pr
                        else:
                            new_q = float(pr.quantity) + f_qty
                            pr.avg_entry_price = ((float(pr.quantity) * float(pr.avg_entry_price)) + notional + fee) / max(
                                new_q, 1e-9
                            )
                            pr.quantity = new_q
                            pr.target_weight_pct = float(vo.target_weight_pct)
                            pr.last_buy_date = dk

            # ------------------------------------------------------------------
            # 2) Expire stale opportunities past valid_until_date
            # ------------------------------------------------------------------
            for sym_k, sig_act in list(active_sig_rows.items()):
                if sig_act.valid_until_date < dk and sig_act.opportunity_status in ("NEW", "ACTIVE"):
                    sig_act.opportunity_status = "EXPIRED"
                    active_sig_rows.pop(sym_k, None)
                elif sig_act.opportunity_status == "NEW" and sig_act.bar_date < dk:
                    sig_act.opportunity_status = "ACTIVE"

            # ------------------------------------------------------------------
            # 3) Close mark-to-market valuation & Guardian check
            # ------------------------------------------------------------------
            holdings_val = 0.0
            active_hold_cnt = 0
            for sym, pr in pos_rows.items():
                if pr.quantity <= 1e-9:
                    continue
                b = bar_lookup.get(sym, {}).get(dk)
                if b is not None:
                    pr.last_price = b["close"]
                px = float(pr.last_price or pr.avg_entry_price)
                pr.market_value = float(pr.quantity) * px
                pr.unrealized_pnl = (px - float(pr.avg_entry_price)) * float(pr.quantity)
                holdings_val += pr.market_value
                active_hold_cnt += 1

            cur_eq = float(dep.cash) + holdings_val
            dep.current_equity = cur_eq
            if cur_eq > float(dep.peak_equity or dep.initial_capital):
                dep.peak_equity = cur_eq
            peak_eq = max(1.0, float(dep.peak_equity or dep.initial_capital))
            dd_pct = ((peak_eq - cur_eq) / peak_eq) * 100.0
            if dd_pct > float(dep.max_drawdown_pct or 0.0):
                dep.max_drawdown_pct = dd_pct

            bench_eq = float(dep.initial_capital)
            if bench_base_px and bench_base_px > 0 and not bench_df.empty:
                avail_b = bench_df.loc[bench_df.index <= dk]
                if not avail_b.empty:
                    bench_eq = float(dep.initial_capital) * (float(avail_b["close"].iloc[-1]) / bench_base_px)

            val_row = (
                db.query(EngineVirtualValuation)
                .filter_by(deployment_id=dep.id, bar_date=dk)
                .first()
            )
            if val_row is None:
                val_row = EngineVirtualValuation(
                    deployment_id=dep.id,
                    bar_date=dk,
                    cash=float(dep.cash),
                    holdings_value=holdings_val,
                    equity=cur_eq,
                    benchmark_equity=bench_eq,
                    drawdown_pct=dd_pct,
                    holdings_count=active_hold_cnt,
                )
                db.add(val_row)
            else:
                val_row.cash = float(dep.cash)
                val_row.holdings_value = holdings_val
                val_row.equity = cur_eq
                val_row.benchmark_equity = bench_eq
                val_row.drawdown_pct = dd_pct
                val_row.holdings_count = active_hold_cnt

            closed_cnt = (
                db.query(EngineVirtualOrder)
                .filter(
                    EngineVirtualOrder.deployment_id == dep.id,
                    EngineVirtualOrder.status == "FILLED",
                    EngineVirtualOrder.side == "SELL",
                )
                .count()
            )
            _evaluate_guardian(dep, ver, closed_cnt)

            # ------------------------------------------------------------------
            # 4) Close Signal Evaluation (Shared RiskOverlay + Dedupe Watermark)
            # ------------------------------------------------------------------
            desired_weights_pct: Optional[Dict[str, float]] = None
            # 本轮调仓"归一化之前"的原始权重（按标的小数）。只在能拿到时记录，
            # 拿不到就如实写 null；历史信号没有这项，事后也无法精确重建。
            rebalance_raw_weights: Dict[str, float] = {}
            reason_by_sym: Dict[str, str] = {}
            risk_stop_syms: set[str] = set()
            parking_sym_cfg = overlay_cfg.cash_parking_symbol
            active_risk_policy = _deployment_risk_policy(db)
            policy_max_pos_pct = max(
                1.0,
                min(100.0, float(active_risk_policy.get("max_position_pct") or 20.0)),
            )
            policy_max_gross_pct = max(
                1.0,
                min(100.0, float(active_risk_policy.get("max_gross_exposure_pct") or 95.0)),
            )
            eff_max_single_w = min(
                max(0.05, min(1.0, float(runtime_max_single_weight))),
                policy_max_pos_pct / 100.0,
            )

            regime_scale, regime_note_zh = compute_regime_scale(
                bench_df, dk, dep.benchmark_symbol, overlay_cfg
            )

            if kind_norm == "dsl_cross_section" and compiled_dsl is not None:
                if _is_causal_rebalance_day(dk, prev_date_cursor, eff_rebalance):
                    snap_rows: List[Dict[str, Any]] = []
                    for sym in symbols:
                        if parking_sym_cfg and sym == parking_sym_cfg:
                            continue
                        panel = prepared.feature_panels[sym]
                        if dk not in panel.index:
                            continue
                        r_dict = panel.loc[dk].to_dict()
                        r_dict["symbol"] = sym
                        snap_rows.append(r_dict)
                    if snap_rows:
                        eval_res = compiled_dsl.evaluate_cross_section(pd.DataFrame(snap_rows))
                        raw_w = {
                            it["symbol"]: float(it.get("target_weight_pct") or 0.0) / 100.0
                            for it in (eval_res.get("selected") or [])
                        }
                        rebalance_raw_weights = dict(raw_w)
                        desired_weights_pct = {
                            s: round(w * 100.0 * regime_scale, 2) for s, w in raw_w.items()
                        }
                        for it in eval_res.get("selected") or []:
                            s_code = it["symbol"]
                            reason_by_sym[s_code] = (
                                f"满足过滤条件且截面综合得分排第 #{it['rank']}（得分 {it.get('score')}），入选 {eff_rebalance} Top-{eff_top_n} 轮动组合{regime_note_zh}"
                            )
                    else:
                        desired_weights_pct = {}
            elif kind_norm == "builtin_portfolio" and builtin_evaluator is not None:
                if _is_causal_rebalance_day(dk, prev_date_cursor, eff_rebalance):
                    raw_pct, builtin_rsns = builtin_evaluator.evaluate_date(
                        dk,
                        symbols,
                        max_single_weight_pct=eff_max_single_w * 100.0,
                    )
                    rebalance_raw_weights = {
                        str(key): float(value) / 100.0 for key, value in (raw_pct or {}).items()
                    }
                    if regime_scale < 1.0:
                        desired_weights_pct = {
                            s: round(w * regime_scale, 2) for s, w in raw_pct.items()
                        }
                    else:
                        desired_weights_pct = dict(raw_pct)
                    for s_code, rsn in builtin_rsns.items():
                        reason_by_sym[s_code] = f"{rsn}{regime_note_zh}"
            else:
                day_intents = v2_intents_by_date.get(dk)
                if day_intents:
                    cur_map: Dict[str, float] = {
                        s: round((float(pr.market_value) / max(cur_eq, 1e-9)) * 100.0, 2)
                        for s, pr in pos_rows.items()
                        if pr.quantity > 1e-9
                    }
                    slot_pct = round(
                        min(eff_max_single_w * 100.0, 100.0 / max(1, min(eff_top_n, max(1, len(symbols))))),
                        2,
                    )
                    for sym, intents in day_intents.items():
                        for intent in intents:
                            act = str(intent.get("action") or "").upper()
                            val = float(intent.get("value") or 0.0)
                            rsn = str(intent.get("reason") or "触发策略 V2 规则信号")
                            if act == "CLOSE" or (act == "TARGET_PCT" and val <= 1e-6) or act == "SELL_SHARES":
                                cur_map[sym] = 0.0
                                reason_by_sym[sym] = rsn
                            elif act in ("TARGET_PCT", "BUY_SHARES") and val > 0:
                                base_pct = min(round(val * 100.0, 2), slot_pct) if act == "TARGET_PCT" else slot_pct
                                cur_map[sym] = round(base_pct * regime_scale, 2)
                                reason_by_sym[sym] = f"{rsn}{regime_note_zh}"
                    desired_weights_pct = cur_map

            if desired_weights_pct is not None:
                dep_constraint_spec, _ = resolve_portfolio_constraint_spec(
                    max_single_weight=eff_max_single_w,
                    symbols=symbols,
                    specs_by_symbol=specs,
                    params=frozen_params,
                    max_gross_exposure=min(
                        policy_max_gross_pct / 100.0,
                        float(frozen_params.get("max_gross_exposure") or 1.0)
                        if isinstance(frozen_params, Mapping)
                        else 1.0,
                    ),
                )
                dep_current_weights = {
                    s_h: (float(pr.market_value) / max(cur_eq, 1e-9))
                    for s_h, pr in pos_rows.items()
                    if pr.quantity > 1e-9
                }
                dep_prices = {
                    s_p: float(bar_lookup[s_p][dk]["close"])
                    for s_p in (set(desired_weights_pct.keys()) | set(dep_current_weights.keys()))
                    if s_p in bar_lookup and dk in bar_lookup[s_p] and bar_lookup[s_p][dk]["close"] > 0
                }
                use_turnover_state = (
                    dep_constraint_spec.max_turnover is not None
                    or dep_constraint_spec.min_trade_threshold > 0.0
                )
                use_unit_rounding = (
                    dep_constraint_spec.lot_size > 0.0
                    or dep_constraint_spec.min_notional > 0.0
                    or dep_constraint_spec.min_qty > 0.0
                )
                constrained = _apply_portfolio_constraints(
                    dk,
                    {
                        symbol: float(weight) / 100.0
                        for symbol, weight in desired_weights_pct.items()
                    },
                    eff_max_single_w,
                    portfolio_spec=dep_constraint_spec,
                    equity=cur_eq if use_unit_rounding else None,
                    prices=(dep_prices or None) if use_unit_rounding else None,
                    current_weights=dep_current_weights if use_turnover_state else None,
                )
                desired_weights_pct = {
                    symbol: round(weight * 100.0, 2)
                    for symbol, weight in constrained.items()
                }

            # Apply volatility-target & defensive cash-parking overlays on signal days
            if desired_weights_pct is not None and overlay_cfg.any_active():
                desired_weights_pct, vol_note_zh = apply_vol_target_overlay(
                    desired_weights_pct, prepared.feature_panels, dk, overlay_cfg
                )
                if vol_note_zh:
                    for s_code in list(desired_weights_pct.keys()):
                        if s_code in reason_by_sym:
                            reason_by_sym[s_code] = f"{reason_by_sym[s_code]}{vol_note_zh}"
                desired_weights_pct, park_sym, park_rsn = apply_cash_parking_overlay(
                    desired_weights_pct,
                    prepared.feature_panels,
                    prepared.ohlcv_by_symbol,
                    dk,
                    overlay_cfg,
                )
                if park_sym and park_rsn:
                    reason_by_sym[park_sym] = park_rsn
                desired_weights_pct = _clamp_weights_pct_to_policy(
                    desired_weights_pct,
                    max_position_pct=policy_max_pos_pct,
                    max_gross_exposure_pct=policy_max_gross_pct,
                )

            # Fixed stop-loss evidence is executable only where the runtime owns a position.
            if runtime_stop_loss_pct is not None and pos_rows:
                fixed_stop_hits: List[str] = []
                for stop_sym, position in pos_rows.items():
                    if float(position.quantity or 0.0) <= 1e-9:
                        continue
                    bar = bar_lookup.get(stop_sym, {}).get(dk)
                    if bar is None:
                        continue
                    spec = specs.get(stop_sym)
                    if (
                        spec is not None
                        and spec.t_plus_one
                        and str(position.last_buy_date or "") == dk
                    ):
                        continue
                    avg_entry = float(position.avg_entry_price or 0.0)
                    if avg_entry <= 0:
                        continue
                    stop_price = avg_entry * (1.0 - float(runtime_stop_loss_pct))
                    if float(bar["low"]) <= stop_price:
                        fixed_stop_hits.append(stop_sym)
                if fixed_stop_hits:
                    if desired_weights_pct is None:
                        desired_weights_pct = {
                            s_hold: round(
                                (
                                    float(p_hold.quantity or 0.0)
                                    * bar_lookup.get(s_hold, {})
                                    .get(dk, {})
                                    .get("close", float(p_hold.avg_entry_price or 0.0))
                                    / max(cur_eq, 1e-9)
                                )
                                * 100.0,
                                2,
                            )
                            for s_hold, p_hold in pos_rows.items()
                            if float(p_hold.quantity or 0.0) > 1e-9
                        }
                    for stop_sym in fixed_stop_hits:
                        desired_weights_pct[stop_sym] = 0.0
                        risk_stop_syms.add(stop_sym)
                        reason_by_sym[stop_sym] = (
                            f"触发证据绑定的固定止损：收盘前最低价触及持仓成本下方 "
                            f"{runtime_stop_loss_pct * 100.0:.1f}%。"
                        )

            # Daily per-position ATR Hard Stop & Trailing Profit Lock (shared identically with backtester!)
            if overlay_cfg.daily_atr_stop_enabled:
                pending_sell_syms = {
                    r.symbol
                    for r in db.query(EngineVirtualOrder)
                    .filter(
                        EngineVirtualOrder.deployment_id == dep.id,
                        EngineVirtualOrder.status == "PENDING_NEXT_OPEN",
                        EngineVirtualOrder.side == "SELL",
                    )
                    .all()
                }
                held_snapshot = {
                    s_h: {
                        "quantity": float(pr_h.quantity or 0.0),
                        "avg_entry_price": float(pr_h.avg_entry_price or 0.0),
                        "last_buy_date": pr_h.last_buy_date,
                    }
                    for s_h, pr_h in pos_rows.items()
                    if float(pr_h.quantity or 0.0) > 1e-9
                }
                stops_hit = evaluate_daily_position_stops(
                    held_snapshot,
                    prepared.feature_panels,
                    prepared.ohlcv_by_symbol,
                    bar_lookup,
                    specs,
                    dk,
                    overlay_cfg,
                    pending_sell_syms=pending_sell_syms,
                    fallback_start_date=target_dates[0],
                )
                if stops_hit:
                    if desired_weights_pct is None:
                        desired_weights_pct = {
                            s_hold: round((float(p_hold.market_value) / max(cur_eq, 1e-9)) * 100.0, 2)
                            for s_hold, p_hold in pos_rows.items()
                            if p_hold.quantity > 1e-9
                        }
                    for stop_sym, (is_hard, stop_reason_zh) in stops_hit.items():
                        desired_weights_pct[stop_sym] = 0.0
                        reason_by_sym[stop_sym] = stop_reason_zh
                        if is_hard:
                            risk_stop_syms.add(stop_sym)
                    if overlay_cfg.cash_parking_symbol:
                        desired_weights_pct, park_sym2, park_rsn2 = apply_cash_parking_overlay(
                            desired_weights_pct,
                            prepared.feature_panels,
                            prepared.ohlcv_by_symbol,
                            dk,
                            overlay_cfg,
                        )
                        if park_sym2 and park_rsn2:
                            reason_by_sym[park_sym2] = park_rsn2
                    desired_weights_pct = _clamp_weights_pct_to_policy(
                        desired_weights_pct,
                        max_position_pct=policy_max_pos_pct,
                        max_gross_exposure_pct=policy_max_gross_pct,
                    )

            if desired_weights_pct is not None:
                # Baseline current target weights per symbol (from virtual position or active signal)
                current_weights_pct: Dict[str, float] = {}
                if dep.mode == "VIRTUAL_PAPER":
                    for s, pr in pos_rows.items():
                        if pr.quantity > 1e-9:
                            current_weights_pct[s] = round((float(pr.market_value) / max(cur_eq, 1e-9)) * 100.0, 2)
                else:
                    for s, sig_r in active_sig_rows.items():
                        if sig_r.target_weight_pct > 0:
                            current_weights_pct[s] = float(sig_r.target_weight_pct)

                union_syms = sorted(set(current_weights_pct.keys()) | set(desired_weights_pct.keys()))
                valid_until = _add_calendar_days(dk, _validity_days_for_schedule(eff_rebalance))

                for sym in union_syms:
                    prev_w = float(current_weights_pct.get(sym, 0.0))
                    new_w = float(desired_weights_pct.get(sym, 0.0))
                    delta_w = new_w - prev_w

                    # State-change-only filter (Manual Ch. 11.1 #4): skip unchanged holdings!
                    if sym in risk_stop_syms and prev_w >= 0.5 and new_w <= 0.1:
                        action = "RISK_STOP"
                    elif prev_w <= 0.1 and new_w >= 1.0:
                        action = "ENTRY"
                    elif prev_w >= 0.5 and new_w <= 0.1:
                        action = "EXIT"
                    elif delta_w >= WEIGHT_CHANGE_THRESHOLD_PCT:
                        action = "INCREASE"
                    elif delta_w <= -WEIGHT_CHANGE_THRESHOLD_PCT:
                        action = "REDUCE"
                    else:
                        continue

                    b = bar_lookup.get(sym, {}).get(dk)
                    if b is None or b["close"] <= 0:
                        continue

                    # Guardian blocks new risk-increasing signals when paused!
                    blocked_by_guardian = (
                        str(dep.status or "").upper() == "PAUSED"
                        or str(dep.guardian_state or "").upper()
                        == "PAUSED_BY_GUARDIAN"
                    ) and action in ("ENTRY", "INCREASE")
                    if blocked_by_guardian:
                        exec_status = "BLOCKED_BY_GUARDIAN"
                    elif dep.mode == "VIRTUAL_PAPER":
                        exec_status = "VIRTUAL_PENDING"
                    else:
                        exec_status = "NOT_REQUESTED"

                    spec = specs.get(sym) or resolve_market_execution_spec(
                        sym, cost_multiplier=runtime_cost_multiplier
                    )
                    dedupe_key = f"dep:{dep.id}:ver:{ver.id}:bar:{dk}:sym:{sym}:act:{action}"
                    sig_uid = "sig_" + hashlib.sha256(dedupe_key.encode("utf-8")).hexdigest()[:16]

                    # Supersede prior active signal on the same (deployment, symbol)
                    prior_sig = active_sig_rows.get(sym)
                    if prior_sig is not None and prior_sig.dedupe_key != dedupe_key:
                        prior_sig.opportunity_status = "SUPERSEDED"

                    panel = prepared.feature_panels.get(sym)
                    atr_val = (
                        float(panel.loc[dk, "atr_14"])
                        if (panel is not None and dk in panel.index and pd.notna(panel.loc[dk, "atr_14"]))
                        else None
                    )
                    inv_px = (
                        round(max(0.01, b["close"] - 2.0 * atr_val), 4)
                        if (atr_val and action in ("ENTRY", "INCREASE"))
                        else round(b["close"] * 0.93, 4)
                    )

                    est_notional = abs(delta_w / 100.0) * cur_eq
                    est_qty = round_buy_quantity(est_notional / max(b["close"], 1e-9), spec)
                    rsn = reason_by_sym.get(sym) or (
                        f"跌出 {eff_rebalance} 轮动前 {eff_top_n} 名或不再满足过滤条件，退出持仓"
                        if action == "EXIT"
                        else f"按 {eff_rebalance} 调仓规则更新目标权重"
                    )

                    existing_sig = (
                        db.query(EngineFormalSignal).filter(EngineFormalSignal.dedupe_key == dedupe_key).first()
                    )
                    if existing_sig is None:
                        sig_obj = EngineFormalSignal(
                            signal_uid=sig_uid,
                            dedupe_key=dedupe_key,
                            deployment_id=dep.id,
                            version_id=ver.id,
                            version_tag=ver.version_tag,
                            strategy_name_zh=ver.name_zh,
                            classification=classification,
                            symbol=sym,
                            symbol_name=sym,
                            market=spec.market,
                            timeframe="1d",
                            bar_date=dk,
                            valid_until_date=valid_until,
                            action=action,
                            prev_weight_pct=prev_w,
                            target_weight_pct=new_w,
                            reference_price=b["close"],
                            price_kind="CLOSED_BAR_CLOSE_WAIT_NEXT_OPEN",
                            invalidation_price=inv_px if action in ("ENTRY", "INCREASE") else None,
                            data_quality=signal_data_quality,
                            opportunity_status="NEW" if dk == target_dates[-1] else "ACTIVE",
                            execution_status=exec_status,
                            delivery_status="NOT_CONFIGURED",
                            outcome_status="PENDING_WINDOW",
                            reason_zh=rsn,
                            detail_json=json.dumps(
                                {
                                    "estimated_qty": est_qty,
                                    "estimated_notional": round(est_notional, 2),
                                    "rebalance": eff_rebalance,
                                    "classification_reason": (
                                        "服务端证据、执行配置、冻结股票池和行情来源全部匹配"
                                        if classification == "FORMAL"
                                        else (
                                            "客户端行情覆盖只能用于研究观察"
                                            if client_bar_override
                                            else (
                                                "冻结股票池存在缺失或陈旧成员行情，本次降级为研究观察"
                                                if frozen_freshness_issues
                                                else "证据、执行配置或冻结股票池复核未通过"
                                            )
                                        )
                                    ),
                                    "data_source": signal_data_quality,
                                    "universe_freshness": {
                                        "reference_date": freshness_reference_date,
                                        "max_stale_days": max(2, int(max_stale_days)),
                                        "issues": frozen_freshness_issues,
                                    },
                                    "evidence_execution_config_fingerprint": getattr(
                                        ver,
                                        "evidence_execution_config_fingerprint",
                                        None,
                                    ),
                                    # 组合构造口径：这个目标仓位是怎么算出来的、上限多少、
                                    # 有没有把超限部分回补给其它标的。历史信号没有这块 → 页面会说"未记录"。
                                    "construction": build_construction_record(
                                        symbol=sym,
                                        raw_weights=rebalance_raw_weights,
                                        max_symbol_weight=eff_max_single_w,
                                        regime_scale=regime_scale,
                                    ),
                                },
                                ensure_ascii=False,
                            ),
                        )
                        db.add(sig_obj)
                        db.flush()
                        dep.total_signals = int(dep.total_signals or 0) + 1
                        new_signals_emitted.append(sig_obj)
                        active_sig_rows[sym] = sig_obj

                        if dep.mode == "VIRTUAL_PAPER" and not blocked_by_guardian:
                            side = "BUY" if action in ("ENTRY", "INCREASE") else "SELL"
                            ord_uid = "vord_" + hashlib.sha256(f"{dedupe_key}:ord".encode("utf-8")).hexdigest()[:16]
                            v_ord = EngineVirtualOrder(
                                order_uid=ord_uid,
                                deployment_id=dep.id,
                                signal_id=sig_obj.id,
                                symbol=sym,
                                market=spec.market,
                                side=side,
                                signal_bar_date=dk,
                                target_weight_pct=new_w,
                                desired_qty=est_qty,
                                filled_qty=0.0,
                                reference_close_price=b["close"],
                                status="PENDING_NEXT_OPEN",
                                reason_zh=rsn,
                            )
                            db.add(v_ord)
                            db.flush()

            dep.last_watermark_date = dk
            dep.total_evaluations = int(dep.total_evaluations or 0) + 1
            prev_date_cursor = dk
            db.flush()

        # Refresh 1D/5D/20D posterior outcomes across all matured signals
        _update_posterior_outcomes_for_deployment(db, dep, prepared.ohlcv_by_symbol)

        dep.last_evaluated_at = _utcnow_naive()
        dep.last_summary_zh = (
            f"已推进 {len(target_dates)} 个闭合交易日至水位 {dep.last_watermark_date}："
            f"新增信号 {len(new_signals_emitted)} 条，完成虚拟次日开盘成交 {filled_orders_count} 笔，"
            f"当前虚拟净值 {dep.current_equity:,.2f}（守护状态：{dep.guardian_state}）。"
        )
        if frozen_freshness_issues:
            stale_symbols = "、".join(item["symbol"] for item in frozen_freshness_issues[:5])
            dep.last_summary_zh += (
                f" 冻结股票池成员 {stale_symbols} 行情缺失或陈旧，"
                "本次信号已降级为研究观察。"
            )
        db.commit()
        db.refresh(dep)

        return {
            "deployment": serialize_deployment(dep, ver),
            "processed_bars": len(target_dates),
            "already_up_to_date": False,
            "data_blocked": False,
            "new_signals_count": len(new_signals_emitted),
            "filled_virtual_orders": filled_orders_count,
            "new_signals": [serialize_formal_signal(s, ver, dep) for s in new_signals_emitted[-25:]],
            "data_source": signal_data_quality,
            "classification": classification,
            "evidence_verified": bool(formal_eligible),
            "universe_freshness": {
                "reference_date": freshness_reference_date,
                "max_stale_days": max(2, int(max_stale_days)),
                "issues": frozen_freshness_issues,
            },
            "evidence_execution_config_fingerprint": getattr(
                ver, "evidence_execution_config_fingerprint", None
            ),
            "universe_scope": scope.to_dict(),
            "summary_plain_zh": dep.last_summary_zh,
        }
    except IntegrityError:
        db.rollback()
        raise ValueError("并发水位更新冲突，幂等唯一锁已拦截重复写入，请刷新后查看最新结果。")
    finally:
        db.close()
