"""Evidence checks, deployment lifecycle and virtual account queries."""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional

import database
from engine.strategy_verdict import evaluate_version_row, evaluate_version_rows
from models.engine_models import (
    EngineDeployment,
    EngineFormalSignal,
    EngineStrategyVersion,
    EngineVirtualOrder,
    EngineVirtualPosition,
    EngineVirtualValuation,
)

from .common import (
    VALID_DEPLOYMENT_MODES,
    VALID_DEPLOYMENT_STATUSES,
    VALID_GUARDIAN_STATES,
    _iso_utc,
    _parse_json,
)
from .signals import serialize_formal_signal


def _deployment_config_matches_evidence(
    dep: EngineDeployment,
    ver: Optional[EngineStrategyVersion],
) -> bool:
    if ver is None:
        return False
    execution_config = _parse_json(
        getattr(ver, "evidence_execution_config_json", None), {}
    )
    if not isinstance(execution_config, Mapping) or not execution_config:
        return False
    evidence_initial = execution_config.get("initial_capital")
    if evidence_initial is not None:
        try:
            if abs(float(dep.initial_capital or 0.0) - float(evidence_initial)) > 0.01:
                return False
        except (TypeError, ValueError):
            return False
    evidence_realistic_costs = execution_config.get("realistic_costs")
    if evidence_realistic_costs is not None and bool(dep.realistic_costs) != bool(
        evidence_realistic_costs
    ):
        return False
    return (
        str(dep.universe_ref or "") == str(getattr(ver, "universe_ref", "") or "")
        and str(dep.benchmark_symbol or "").upper()
        == str(getattr(ver, "benchmark_symbol", "") or "").upper()
        and str(dep.timeframe or "1d").lower()
        == str(getattr(ver, "interval", None) or "1d").lower()
        and str(execution_config.get("interval") or "1d").lower() == "1d"
        and str(dep.timeframe or "1d").lower() == "1d"
        and str(execution_config.get("kind") or "").lower()
        == str(getattr(ver, "kind", None) or "").lower()
    )


def _runtime_execution_config_matches_evidence(
    expected: Mapping[str, Any],
    runtime: Mapping[str, Any],
) -> bool:
    """Require the live execution path to use the exact result-changing inputs from evidence."""
    if not expected:
        return False

    for key in ("kind", "interval", "rebalance", "weight_scheme", "benchmark_symbol"):
        if str(expected.get(key) or "").strip().lower() != str(
            runtime.get(key) or ""
        ).strip().lower():
            return False
    if int(expected.get("top_n") or 0) != int(runtime.get("top_n") or 0):
        return False
    if int(expected.get("warmup_bars") or 0) != int(runtime.get("warmup_bars") or 0):
        return False
    if bool(expected.get("realistic_costs")) != bool(runtime.get("realistic_costs")):
        return False

    numeric_keys = (
        "initial_capital",
        "max_single_weight",
        "cost_multiplier",
    )
    for key in numeric_keys:
        try:
            if abs(float(expected.get(key)) - float(runtime.get(key))) > 1e-9:
                return False
        except (TypeError, ValueError):
            return False

    expected_stop = expected.get("stop_loss_pct")
    runtime_stop = runtime.get("stop_loss_pct")
    if (expected_stop is None) != (runtime_stop is None):
        return False
    if expected_stop is not None:
        try:
            if abs(float(expected_stop) - float(runtime_stop)) > 1e-12:
                return False
        except (TypeError, ValueError):
            return False

    expected_overlay = (
        dict(expected.get("risk_overlay"))
        if isinstance(expected.get("risk_overlay"), Mapping)
        else {}
    )
    runtime_overlay = (
        dict(runtime.get("risk_overlay"))
        if isinstance(runtime.get("risk_overlay"), Mapping)
        else {}
    )
    return expected_overlay == runtime_overlay


def serialize_deployment(
    dep: EngineDeployment,
    ver: Optional[EngineStrategyVersion] = None,
    evidence: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    init_cap = max(1.0, float(dep.initial_capital or 100000.0))
    cur_eq = float(dep.current_equity or init_cap)
    ret_pct = ((cur_eq / init_cap) - 1.0) * 100.0
    effective_evidence = (
        dict(evidence)
        if isinstance(evidence, Mapping)
        else evaluate_version_row(ver)
        if ver is not None
        else None
    )
    config_matches = _deployment_config_matches_evidence(dep, ver)
    return {
        "id": dep.id,
        "name_zh": dep.name_zh,
        "version_id": dep.version_id,
        "version_tag": ver.version_tag if ver else f"v{dep.version_id}",
        "version_verdict": (
            (effective_evidence or {}).get("verdict") if ver is not None else None
        ),
        "evidence_verified": bool((effective_evidence or {}).get("checks", {}).get("evidence_verified")),
        "evidence_issue": (effective_evidence or {}).get("checks", {}).get("evidence_issue"),
        "evidence_summary_zh": (effective_evidence or {}).get("summary_zh"),
        "evidence_run_id": getattr(ver, "evidence_run_id", None) if ver is not None else None,
        "evidence_execution_config_fingerprint": (
            (effective_evidence or {}).get("checks", {}).get(
                "evidence_execution_config_fingerprint"
            )
            or (
                getattr(ver, "evidence_execution_config_fingerprint", None)
                if ver is not None
                else None
            )
        ),
        "evidence_universe_symbols": (
            _parse_json(getattr(ver, "evidence_universe_symbols_json", None), []) or []
            if ver is not None
            else []
        ),
        "code_hash": ver.code_hash if ver else None,
        "kind": ver.kind if ver else None,
        "mode": dep.mode,
        # Phase 0：分级以服务端复核的证据为准，不信任库里可能被客户端写过的 verdict。
        "classification": "FORMAL"
        if (
            ver is not None
            and dep.mode in ("FORMAL_NOTIFY", "VIRTUAL_PAPER")
            and bool((effective_evidence or {}).get("formal_eligible"))
            and config_matches
        )
        else "RESEARCH_OBSERVE",
        "universe_ref": dep.universe_ref,
        "benchmark_symbol": dep.benchmark_symbol,
        "timeframe": dep.timeframe,
        "initial_capital": round(init_cap, 2),
        "cash": round(float(dep.cash or 0.0), 2),
        "current_equity": round(cur_eq, 2),
        "total_return_pct": round(ret_pct, 2),
        "peak_equity": round(float(dep.peak_equity or init_cap), 2),
        "max_drawdown_pct": round(float(dep.max_drawdown_pct or 0.0), 2),
        "max_allowed_dd_pct": round(float(dep.max_allowed_dd_pct or 20.0), 2),
        "realistic_costs": bool(dep.realistic_costs),
        "status": dep.status,
        "guardian_state": dep.guardian_state,
        "guardian_reason_zh": dep.guardian_reason_zh,
        "last_watermark_date": dep.last_watermark_date,
        "total_evaluations": int(dep.total_evaluations or 0),
        "total_signals": int(dep.total_signals or 0),
        "total_virtual_trades": int(dep.total_virtual_trades or 0),
        "last_evaluated_at": _iso_utc(dep.last_evaluated_at),
        "last_summary_zh": dep.last_summary_zh,
        "consecutive_elim_days": int(getattr(dep, "consecutive_elim_days", 0) or 0),
        "last_elim_check_date": getattr(dep, "last_elim_check_date", None),
        "is_archived": bool(dep.is_archived),
        "created_at": _iso_utc(dep.created_at),
        "updated_at": _iso_utc(dep.updated_at),
    }


def create_deployment(payload: Mapping[str, Any]) -> Dict[str, Any]:
    """Create a versioned strategy deployment with strict eligibility gating (Manual Ch. 11.1 & C12)."""
    version_id_raw = payload.get("version_id")
    if version_id_raw is None:
        raise ValueError("创建部署必须指定已固化的不可变策略版本 ID (`version_id`)。")

    mode = str(payload.get("mode") or "VIRTUAL_PAPER").strip().upper()
    if mode not in VALID_DEPLOYMENT_MODES:
        raise ValueError(f"不支持的部署模式：{mode}（可选：RESEARCH_OBSERVE / FORMAL_NOTIFY / VIRTUAL_PAPER）")

    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        ver = db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id == int(version_id_raw)).first()
        if ver is None or ver.is_archived:
            raise ValueError(f"未找到可用的已固化策略版本（ID={version_id_raw}）。")

        effective_evidence = evaluate_version_row(ver)
        # Hard Eligibility Gate (C12 / Ch. 11.1): Formal notification strictly requires PASS verdict!
        # Phase 0 修复：verdict 可能来自历史客户端写入，正式通知必须再由服务端按已固化指标复核一次。
        if mode == "FORMAL_NOTIFY":
            if not effective_evidence["formal_eligible"]:
                raise ValueError(
                    f"准入拦截：服务端复核该版本证据不足，未达到 PASS 准入标准（{effective_evidence['summary_zh']}），"
                    "不能开启「正式信号通知 (FORMAL_NOTIFY)」。请改选「虚拟模拟观察 (VIRTUAL_PAPER)」或「研究观察 (RESEARCH_OBSERVE)」。"
                )
            if effective_evidence["verdict"] != "PASS":
                raise ValueError(
                    f"准入拦截：版本 {ver.name_zh} ({ver.version_tag}) 的防过拟合评级为 {effective_evidence['verdict']}，未达到 PASS 准入标准，"
                    "不能开启「正式信号通知 (FORMAL_NOTIFY)」。请改选「虚拟模拟观察 (VIRTUAL_PAPER)」或「研究观察 (RESEARCH_OBSERVE)」。"
                )
            if str(getattr(ver, "interval", None) or "1d").lower() != "1d":
                raise ValueError(
                    "准入拦截：当前正式信号运行器只处理已收盘日线，分钟/小时策略只能作为研究观察。"
                )

        evidence_execution_config = _parse_json(
            getattr(ver, "evidence_execution_config_json", None), {}
        )
        if not isinstance(evidence_execution_config, Mapping):
            evidence_execution_config = {}
        if (
            mode == "FORMAL_NOTIFY"
            and evidence_execution_config.get("stop_loss_pct") is not None
        ):
            raise ValueError(
                "准入拦截：当前通知模式无法执行证据中的固定止损，请使用虚拟模拟或重新以无固定止损配置验证。"
            )
        evidence_init_cap = evidence_execution_config.get("initial_capital")
        requested_init_cap = payload.get("initial_capital")
        if mode == "FORMAL_NOTIFY" and evidence_init_cap is not None and requested_init_cap is not None:
            try:
                config_capital_matches = abs(float(requested_init_cap) - float(evidence_init_cap)) <= 0.01
            except (TypeError, ValueError):
                config_capital_matches = False
            if not config_capital_matches:
                raise ValueError("准入拦截：正式部署资金与证据运行配置不一致，请按证据资金重新部署。")
        init_cap = max(
            1000.0,
            float(requested_init_cap if requested_init_cap is not None else evidence_init_cap or 100000.0),
        )
        max_dd = min(80.0, max(3.0, float(payload.get("max_allowed_dd_pct") or 20.0)))
        evidence_realistic_costs = evidence_execution_config.get("realistic_costs")
        requested_realistic_costs = payload.get("realistic_costs")
        if (
            mode == "FORMAL_NOTIFY"
            and evidence_realistic_costs is not None
            and requested_realistic_costs is not None
            and bool(requested_realistic_costs) != bool(evidence_realistic_costs)
        ):
            raise ValueError("准入拦截：正式部署成本设置与证据运行配置不一致。")
        realistic_costs = (
            bool(requested_realistic_costs)
            if requested_realistic_costs is not None
            else bool(evidence_realistic_costs)
            if evidence_realistic_costs is not None
            else bool(payload.get("realistic_costs", True))
        )
        raw_name_zh = str(payload.get("name_zh") or "").strip()
        base_name_zh = (raw_name_zh or f"{ver.name_zh} ({ver.version_tag})")[:140]
        name_zh = base_name_zh
        if not raw_name_zh:
            existing_names = {
                str(r[0] or "")
                for r in db.query(EngineDeployment.name_zh)
                .filter(
                    EngineDeployment.version_id == ver.id,
                    EngineDeployment.mode == mode,
                    EngineDeployment.is_archived.is_(False),
                )
                .all()
            }
            if name_zh in existing_names:
                suffix = 2
                while f"{base_name_zh[:130]} #{suffix}" in existing_names:
                    suffix += 1
                name_zh = f"{base_name_zh[:130]} #{suffix}"
        universe_ref = str(payload.get("universe_ref") or ver.universe_ref or "group:00｜核心投资池").strip()
        bench = str(payload.get("benchmark_symbol") or ver.benchmark_symbol or "QQQ").strip().upper()
        if mode == "FORMAL_NOTIFY" and (
            universe_ref != str(ver.universe_ref or "")
            or bench != str(ver.benchmark_symbol or "").upper()
        ):
            raise ValueError("准入拦截：正式部署不得替换策略证据绑定的股票池或基准。")

        dep = EngineDeployment(
            name_zh=name_zh[:140],
            version_id=ver.id,
            mode=mode,
            universe_ref=universe_ref[:160],
            benchmark_symbol=bench[:32],
            timeframe=str(getattr(ver, "interval", None) or "1d"),
            initial_capital=init_cap,
            cash=init_cap,
            current_equity=init_cap,
            peak_equity=init_cap,
            max_drawdown_pct=0.0,
            max_allowed_dd_pct=max_dd,
            realistic_costs=realistic_costs,
            status="RUNNING",
            guardian_state="HEALTHY",
            guardian_reason_zh="刚创建部署，等待首次闭合行情扫描与水位推进。",
            last_watermark_date=None,
            last_summary_zh="已绑定不可变策略版本，等待运行闭合行情检查。",
        )
        db.add(dep)
        if ver.lifecycle_status == "VALIDATED" and effective_evidence["formal_eligible"]:
            ver.lifecycle_status = "PAPER" if mode == "VIRTUAL_PAPER" else "SIGNAL_TRACKING"
        db.commit()
        db.refresh(dep)
        return serialize_deployment(dep, ver, evidence=effective_evidence)
    finally:
        db.close()


def list_deployments(
    *,
    include_archived: bool = False,
    status: Optional[str] = None,
) -> Dict[str, Any]:
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        q = db.query(EngineDeployment)
        if not include_archived:
            q = q.filter(EngineDeployment.is_archived == False)  # noqa: E712
        if status:
            q = q.filter(EngineDeployment.status == status.strip().upper())
        deps = q.order_by(EngineDeployment.created_at.desc(), EngineDeployment.id.desc()).all()
        ver_ids = list({d.version_id for d in deps})
        vers = (
            {
                v.id: v
                for v in db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id.in_(ver_ids)).all()
            }
            if ver_ids
            else {}
        )
        versions = [vers[d.version_id] for d in deps if d.version_id in vers]
        evidence_by_version = evaluate_version_rows(versions)
        items = [
            serialize_deployment(
                d,
                vers.get(d.version_id),
                evidence=evidence_by_version.get(d.version_id),
            )
            for d in deps
        ]
        running_cnt = sum(1 for d in deps if d.status == "RUNNING")
        watch_or_paused = sum(1 for d in deps if d.guardian_state in ("WATCH", "PAUSED_BY_GUARDIAN"))
        return {
            "count": len(items),
            "running_count": running_cnt,
            "guardian_alert_count": watch_or_paused,
            "items": items,
        }
    finally:
        db.close()


def update_deployment(deployment_id: int, payload: Mapping[str, Any]) -> Dict[str, Any]:
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        dep = db.query(EngineDeployment).filter(EngineDeployment.id == int(deployment_id)).first()
        if dep is None:
            raise LookupError("未找到该策略部署。")
        ver = db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id == dep.version_id).first()

        if "name_zh" in payload and str(payload["name_zh"]).strip():
            dep.name_zh = str(payload["name_zh"]).strip()[:140]
        if "max_allowed_dd_pct" in payload and payload["max_allowed_dd_pct"] is not None:
            dep.max_allowed_dd_pct = min(80.0, max(3.0, float(payload["max_allowed_dd_pct"])))
        if "is_archived" in payload:
            dep.is_archived = bool(payload["is_archived"])
            if dep.is_archived:
                dep.status = "STOPPED"
        if "status" in payload and payload["status"]:
            st = str(payload["status"]).strip().upper()
            if st not in VALID_DEPLOYMENT_STATUSES:
                raise ValueError(f"不支持的部署状态：{st}")
            dep.status = st
            # Manual resume from guardian pause resets guardian to WATCH so it remains closely monitored
            if st == "RUNNING" and dep.guardian_state == "PAUSED_BY_GUARDIAN":
                dep.guardian_state = "WATCH"
                dep.guardian_reason_zh = "人工确认恢复运行，处于重点观察状态。"
        if "guardian_state" in payload and payload["guardian_state"]:
            gs = str(payload["guardian_state"]).strip().upper()
            if gs in VALID_GUARDIAN_STATES:
                dep.guardian_state = gs
                if gs == "RETIRED":
                    dep.status = "STOPPED"
                    if ver is not None:
                        ver.lifecycle_status = "RETIRED"

        db.commit()
        db.refresh(dep)
        return serialize_deployment(dep, ver)
    finally:
        db.close()


def get_virtual_account_detail(deployment_id: int) -> Dict[str, Any]:
    """Return complete virtual account holdings, orders, valuation curve, and signals for a deployment."""
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        dep = db.query(EngineDeployment).filter(EngineDeployment.id == int(deployment_id)).first()
        if dep is None:
            raise LookupError("未找到该策略部署与虚拟账户。")
        ver = db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id == dep.version_id).first()

        positions = (
            db.query(EngineVirtualPosition)
            .filter(EngineVirtualPosition.deployment_id == dep.id, EngineVirtualPosition.quantity > 1e-9)
            .order_by(EngineVirtualPosition.market_value.desc(), EngineVirtualPosition.symbol.asc())
            .all()
        )
        orders = (
            db.query(EngineVirtualOrder)
            .filter(EngineVirtualOrder.deployment_id == dep.id)
            .order_by(EngineVirtualOrder.id.desc())
            .limit(100)
            .all()
        )
        valuations = (
            db.query(EngineVirtualValuation)
            .filter(EngineVirtualValuation.deployment_id == dep.id)
            .order_by(EngineVirtualValuation.bar_date.asc())
            .all()
        )
        signals = (
            db.query(EngineFormalSignal)
            .filter(EngineFormalSignal.deployment_id == dep.id)
            .order_by(EngineFormalSignal.bar_date.desc(), EngineFormalSignal.id.desc())
            .limit(50)
            .all()
        )

        eq = max(1.0, float(dep.current_equity or dep.initial_capital))
        pos_items = [
            {
                "symbol": p.symbol,
                "market": p.market,
                "currency": p.currency,
                "quantity": round(float(p.quantity), 6),
                "avg_entry_price": round(float(p.avg_entry_price), 4),
                "last_price": round(float(p.last_price), 4),
                "market_value": round(float(p.market_value), 2),
                "actual_weight_pct": round((float(p.market_value) / eq) * 100.0, 2),
                "target_weight_pct": round(float(p.target_weight_pct), 2),
                "realized_pnl": round(float(p.realized_pnl), 2),
                "unrealized_pnl": round(float(p.unrealized_pnl), 2),
                "last_buy_date": p.last_buy_date,
            }
            for p in positions
        ]
        ord_items = [
            {
                "id": o.id,
                "order_uid": o.order_uid,
                "signal_id": o.signal_id,
                "symbol": o.symbol,
                "market": o.market,
                "side": o.side,
                "signal_bar_date": o.signal_bar_date,
                "filled_bar_date": o.filled_bar_date,
                "desired_qty": round(float(o.desired_qty), 6),
                "filled_qty": round(float(o.filled_qty), 6),
                "reference_close_price": round(float(o.reference_close_price), 4),
                "raw_open_price": round(float(o.raw_open_price), 4) if o.raw_open_price is not None else None,
                "fill_price": round(float(o.fill_price), 4) if o.fill_price is not None else None,
                "notional": round(float(o.notional), 2),
                "fee": round(float(o.fee), 2),
                "slippage_cost": round(float(o.slippage_cost), 2),
                "slippage_bps": round(float(o.slippage_bps), 2) if o.slippage_bps is not None else None,
                "gap_plus_slip_bps": round(float(o.gap_plus_slip_bps), 2) if o.gap_plus_slip_bps is not None else None,
                "realized_pnl": round(float(o.realized_pnl), 2) if o.realized_pnl is not None else None,
                "status": o.status,
                "reason_zh": o.reason_zh,
            }
            for o in orders
        ]
        val_items = [
            {
                "date": v.bar_date,
                "cash": round(float(v.cash), 2),
                "holdings_value": round(float(v.holdings_value), 2),
                "equity": round(float(v.equity), 2),
                "benchmark": round(float(v.benchmark_equity), 2),
                "drawdown_pct": round(float(v.drawdown_pct), 2),
                "holdings_count": int(v.holdings_count),
            }
            for v in valuations
        ]

        return {
            "deployment": serialize_deployment(dep, ver),
            "positions": pos_items,
            "orders": ord_items,
            "equity_curve": val_items,
            "signals": [serialize_formal_signal(s, ver, dep) for s in signals],
            "disclosures_zh": [
                "本账户为 100% 隔离的多标的虚拟模拟账本，使用虚拟资金按四市场规则在次日开盘（NEXT_OPEN）模拟撮合，绝不触碰真实券商资金。",
                "模拟成交不承诺真实市场同价成交；遇到停牌、涨跌停一字板、A 股 T+1 或现金不足时会按真实规则拒绝并在订单流水中标明原因。",
            ],
        }
    finally:
        db.close()
