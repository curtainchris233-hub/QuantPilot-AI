"""Unified Deployment Runtime, Authoritative Formal Signal Ledger, Virtual Accounts & Guardian (V5.3 / Phase 4).

Implements Chapters 11, 12, 13, 15, and 18 (C04-C12, C15) of the QuantPilot AI Unified Strategy Manual:
1. Single Source of Truth for Formal Signals (`EngineFormalSignal`):
   - Only deployments bound to an immutable `EngineStrategyVersion` with `verdict == "PASS"`
     can emit `classification == "FORMAL"` signals (`FORMAL_NOTIFY` mode strictly requires `PASS`;
     `VIRTUAL_PAPER` emits `FORMAL` when `verdict == "PASS"`, else `RESEARCH_OBSERVE`).
   - Persistent `last_watermark_date` + unique `dedupe_key` guarantees 100x replay / restart
     produces ZERO duplicate signals and ZERO duplicate virtual orders (C08).
   - State-change-only emission: holding a steady target weight does not spam daily BUY signals;
     only `ENTRY`, `INCREASE`, `REDUCE`, `EXIT`, or `RISK_STOP` transitions emit a new signal
     and supersede prior active signals on `(deployment_id, symbol)`.
   - Data Delay / Missing Block (C09): missing or stale closed bars mark `DATA_BLOCKED` and
     emit zero bogus signals.
2. Independent Multi-Symbol Virtual Account (`EngineVirtualPosition`, `EngineVirtualOrder`, `EngineVirtualValuation`):
   - Queues virtual orders at `bar_t` close (`PENDING_NEXT_OPEN`) and fills at `bar_{t+1}` open
     under four-market microstructure rules (`execution_model.py`: A-share T+1, limit lockouts,
     suspension lockouts, board lots, realistic slippage & fees), recording adverse `slippage_bps`.
3. Strategy Health Guardian (`HEALTHY -> WATCH -> PAUSED_BY_GUARDIAN -> RETIRED`):
   - Continuously monitors forward virtual drawdown vs `max_allowed_dd_pct` and drift vs OOS
     expectations, automatically pausing new entries when limits are breached.
4. Posterior Signal Outcome Tracker & 5-Part Plain-Chinese Opportunity Card:
   - Tracks 1D / 5D / 20D forward returns & MFE/MAE from `NEXT_OPEN` entry.
   - Builds the 5-part everyday-language card (`why_triggered_zh`, `reliability_zh`,
     `how_to_observe_zh`, `account_plan_zh`, `posterior_outcome_zh`).
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

import pandas as pd
from sqlalchemy import func, or_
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
from sentinel.delivery_status import normalize_delivery_status
from data_gateway.pit_release_gate import assert_pit_release_allowed
from data_gateway.gateway import gateway
from engine.builtin_portfolio_adapters import (
    BuiltinPortfolioEvaluator,
    compile_builtin_portfolio_spec,
)
from engine.portfolio_backtester import (
    _apply_dsl_param_overrides,
    _apply_weight_cap,
    _collect_v2_intents_by_date,
    _is_causal_rebalance_day,
    prepare_portfolio_data,
    run_portfolio_backtest,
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
from engine.universe_resolver import is_public_universe_ref, resolve_universe
from models.engine_models import (
    EngineDeployment,
    EngineFormalSignal,
    EngineStrategyVersion,
    EngineVirtualOrder,
    EngineVirtualPosition,
    EngineVirtualValuation,
    STRATEGY_VISIBILITY_PRIVATE,
    STRATEGY_VISIBILITY_PUBLIC,
    STRATEGY_VISIBILITY_VALUES,
)

logger = logging.getLogger(__name__)

VALID_DEPLOYMENT_MODES = frozenset({"RESEARCH_OBSERVE", "FORMAL_NOTIFY", "VIRTUAL_PAPER"})
VALID_DEPLOYMENT_STATUSES = frozenset({"RUNNING", "PAUSED", "DATA_BLOCKED", "STOPPED"})
VALID_GUARDIAN_STATES = frozenset({"HEALTHY", "WATCH", "PAUSED_BY_GUARDIAN", "RETIRED"})
WEIGHT_CHANGE_THRESHOLD_PCT = 2.0

_SIGNAL_MARKET_TIMEZONE: Dict[str, ZoneInfo] = {
    "US": ZoneInfo("America/New_York"),
    "HK": ZoneInfo("Asia/Hong_Kong"),
    "CN": ZoneInfo("Asia/Shanghai"),
    "CRYPTO": ZoneInfo("UTC"),
}


def build_public_deployment_query(db):
    """Return the only deployments anonymous callers may read or execute publicly."""
    normalized_ref = func.lower(func.trim(EngineDeployment.universe_ref))
    return (
        db.query(EngineDeployment)
        .join(
            EngineStrategyVersion,
            EngineStrategyVersion.id == EngineDeployment.version_id,
        )
        .filter(
            EngineDeployment.visibility == STRATEGY_VISIBILITY_PUBLIC,
            EngineStrategyVersion.visibility == STRATEGY_VISIBILITY_PUBLIC,
            or_(
                normalized_ref.like("pool:%"),
                normalized_ref.like("theme:%"),
            ),
        )
    )


def public_deployment_ids_query(db):
    """Return public deployment IDs after applying every public visibility gate."""
    return build_public_deployment_query(db).with_entities(EngineDeployment.id)


def _signal_market_date(market: str, as_of: Optional[datetime]) -> date:
    """Convert the audit instant to the market-local civil date used by daily bars."""
    instant = as_of or datetime.now(timezone.utc)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    tz = _SIGNAL_MARKET_TIMEZONE.get(str(market or "US").strip().upper(), ZoneInfo("America/New_York"))
    return instant.astimezone(tz).date()


def _signal_effective_status(row: EngineFormalSignal, local_today: date) -> str:
    """Return the lifecycle status after applying the market-local validity boundary."""
    stored_status = str(row.opportunity_status or "").upper()
    if stored_status not in ("NEW", "ACTIVE"):
        return stored_status
    try:
        valid_until = date.fromisoformat(str(row.valid_until_date or "")[:10])
    except (TypeError, ValueError):
        return "EXPIRED"
    return stored_status if valid_until >= local_today else "EXPIRED"


def _signal_is_usable(row: EngineFormalSignal, local_today: date) -> bool:
    """A signal is usable only while its stated market-local validity date is still open."""
    return _signal_effective_status(row, local_today) in ("NEW", "ACTIVE")


def _pending_order_signal_gate(
    row: Optional[EngineFormalSignal],
    execution_date: date | str,
) -> Optional[Tuple[str, str, str]]:
    """Return the terminal state for an order whose originating signal cannot execute."""
    try:
        execution_day = (
            execution_date
            if isinstance(execution_date, date)
            else date.fromisoformat(str(execution_date)[:10])
        )
    except (TypeError, ValueError):
        return (
            "REJECTED_SIGNAL_MISSING",
            "执行日期无效，无法核验信号有效期，拒绝模拟成交",
            "VIRTUAL_REJECTED",
        )
    if row is None:
        return (
            "REJECTED_SIGNAL_MISSING",
            "关联信号缺失，无法核验有效期，拒绝模拟成交",
            "VIRTUAL_REJECTED",
        )
    if not _signal_is_usable(row, execution_day):
        return (
            "CANCELLED_EXPIRED",
            f"信号有效期至 {row.valid_until_date}，{execution_day.isoformat()} 恢复执行时已过期，取消挂单",
            "VIRTUAL_EXPIRED",
        )
    return None


def _utcnow_naive() -> datetime:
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


def _add_calendar_days(date_str: str, days: int) -> str:
    try:
        dt = datetime.strptime(date_str[:10], "%Y-%m-%d")
        return (dt + timedelta(days=days)).strftime("%Y-%m-%d")
    except Exception:
        return date_str


def _validity_days_for_schedule(rebalance: Optional[str]) -> int:
    sched = str(rebalance or "weekly").strip().lower()
    if sched == "daily":
        return 4
    if sched == "monthly":
        return 35
    return 10


def _fetch_bars_parallel(symbols: Sequence[str], *, period: str = "1y") -> Dict[str, List[Dict[str, Any]]]:
    out: Dict[str, List[Dict[str, Any]]] = {}
    unique_syms = list(dict.fromkeys(str(s).strip().upper() for s in symbols if str(s).strip()))
    if not unique_syms:
        return out

    def _one(sym: str) -> Tuple[str, List[Dict[str, Any]]]:
        try:
            bars = gateway.get_bars(sym, period=period, interval="1d") or []
            return sym, bars
        except Exception as exc:
            logger.debug("Deployment bar fetch skipped for %s: %s", sym, exc)
            return sym, []

    with ThreadPoolExecutor(max_workers=min(8, len(unique_syms))) as pool:
        futs = [pool.submit(_one, s) for s in unique_syms]
        for fut in as_completed(futs):
            sym, bars = fut.result()
            if bars:
                out[sym] = bars
    return out


def build_signal_5part_detail(
    sig: EngineFormalSignal,
    ver: Optional[EngineStrategyVersion],
    dep: Optional[EngineDeployment],
    effective_status: Optional[str] = None,
) -> Dict[str, str]:
    """Build the 5-part plain-Chinese opportunity card (Manual Chapter 11.5)."""
    extra = _parse_json(sig.detail_json, {})
    oos_m = _parse_json(ver.metrics_oos_json, {}) if ver else {}
    hold_m = _parse_json(ver.metrics_holdout_json, {}) if ver else {}

    # 1. Why it appeared
    action_map = {
        "ENTRY": f"新纳入组合，建议目标仓位 {sig.target_weight_pct:.1f}%",
        "INCREASE": f"目标仓位由 {sig.prev_weight_pct:.1f}% 上调至 {sig.target_weight_pct:.1f}%",
        "REDUCE": f"目标仓位由 {sig.prev_weight_pct:.1f}% 下调至 {sig.target_weight_pct:.1f}%",
        "EXIT": f"跌出持仓条件或调仓替换（原仓位 {sig.prev_weight_pct:.1f}% → 清零）",
        "RISK_STOP": "触发预设风险保护或止损退出条件",
    }
    why_zh = (
        f"基于 {sig.bar_date} 收盘确认行情：{sig.reason_zh}（{action_map.get(sig.action, sig.action)}；"
        f"收盘参考价 {sig.reference_price:.2f}，非盘中实时成交报价）。"
    )

    # 2. Is this strategy reliable? (Never cite In-Sample as proof!)
    if ver is not None:
        oos_txt = (
            f"滚动样本外收益 {float(oos_m['total_return_pct']):+.2f}%（夏普 {float(oos_m.get('sharpe_ratio') or 0):.2f}，最大回撤 -{float(oos_m.get('max_drawdown_pct') or 0):.1f}%）"
            if oos_m and oos_m.get("total_return_pct") is not None
            else "尚无独立滚动样本外统计"
        )
        hold_txt = (
            f"盲测保留区收益 {float(hold_m['total_return_pct']):+.2f}%（夏普 {float(hold_m.get('sharpe_ratio') or 0):.2f}）"
            if hold_m and hold_m.get("total_return_pct") is not None
            else "尚无盲测保留区终审数据"
        )
        dep_txt = ""
        if dep is not None and dep.initial_capital > 0:
            fwd_ret = ((dep.current_equity / dep.initial_capital) - 1.0) * 100.0
            dep_txt = f"；当前虚拟账户前向收益 {fwd_ret:+.2f}%（最大回撤 -{dep.max_drawdown_pct:.2f}%，守护状态 {dep.guardian_state}）"
        reliability_zh = (
            f"来自不可变版本 {ver.name_zh} ({ver.version_tag}，代码指纹 {ver.code_hash[:8]}，评级 {ver.verdict})：{oos_txt}；{hold_txt}{dep_txt}。历史回测不代表未来收益。"
        )
    else:
        reliability_zh = "关联策略版本元数据缺失，仅作历史记录存档参考。"

    # 3. How to observe
    inv_txt = f"，失效/止损参考价 {sig.invalidation_price:.2f}" if sig.invalidation_price else ""
    how_zh = (
        f"收盘触发，按规则等待下一允许交易时段开盘（NEXT_OPEN）观察或模拟成交；机会有效期至 {sig.valid_until_date}{inv_txt}。"
        f"数据质量标记：{sig.data_quality}。"
    )

    # 4. Account / Virtual plan
    est_qty = extra.get("estimated_qty")
    est_notional = extra.get("estimated_notional")
    if dep is not None and dep.mode == "VIRTUAL_PAPER":
        qty_txt = f"预估虚拟数量 {est_qty:g}（约 {est_notional:,.0f}）" if est_qty and est_notional else "按下一交易日开盘可用虚拟现金计算份额"
        plan_zh = (
            f"绑定独立虚拟账户「{dep.name_zh}」（执行状态：{sig.execution_status}，{qty_txt}，按 {sig.market} 真实费用与整手规则模拟）。"
            "注意：正式信号与模拟盘均不会自动操作真实券商资金。"
        )
    else:
        plan_zh = "当前为纯信号/研究观察部署，未请求任何账户下单；真实资金交易保持默认关闭并需独立授权。"

    # 5. Posterior outcome
    if sig.outcome_status in ("EVALUATED", "PARTIAL"):
        parts: List[str] = []
        if sig.ret_1d_pct is not None:
            parts.append(f"1日 {sig.ret_1d_pct:+.2f}%")
        if sig.ret_5d_pct is not None:
            parts.append(f"5日 {sig.ret_5d_pct:+.2f}%")
        if sig.ret_20d_pct is not None:
            parts.append(f"20日 {sig.ret_20d_pct:+.2f}%")
        if sig.mfe_20d_pct is not None and sig.mae_20d_pct is not None:
            parts.append(f"20日内最大浮盈 {sig.mfe_20d_pct:+.2f}% / 最大回撤 {sig.mae_20d_pct:+.2f}%")
        outcome_zh = (
            f"后验评估（按次日开盘基准价 {sig.entry_eval_price:.2f} 起算）：" + " · ".join(parts)
            if (parts and sig.entry_eval_price)
            else "后验数据部分就绪。"
        )
    elif sig.outcome_status == "MISSING_DATA":
        outcome_zh = "缺少后续交易日行情（如停牌或数据源未更新），暂无法评估后验表现，不计入胜率。"
    else:
        displayed_status = effective_status or sig.opportunity_status
        outcome_zh = f"机会状态：{displayed_status} · 后验评估等待后续 1/5/20 个交易日收盘数据完成后自动回填。"

    return {
        "why_triggered_zh": why_zh,
        "reliability_zh": reliability_zh,
        "how_to_observe_zh": how_zh,
        "account_plan_zh": plan_zh,
        "posterior_outcome_zh": outcome_zh,
    }


def serialize_formal_signal(
    sig: EngineFormalSignal,
    ver: Optional[EngineStrategyVersion] = None,
    dep: Optional[EngineDeployment] = None,
    effective_status: Optional[str] = None,
) -> Dict[str, Any]:
    displayed_status = effective_status or _signal_effective_status(
        sig,
        _signal_market_date(sig.market, None),
    )
    return {
        "id": sig.id,
        "signal_uid": sig.signal_uid,
        "deployment_id": sig.deployment_id,
        "version_id": sig.version_id,
        "version_tag": sig.version_tag,
        "strategy_name_zh": sig.strategy_name_zh,
        "classification": sig.classification,
        "symbol": sig.symbol,
        "symbol_name": sig.symbol_name or sig.symbol,
        "market": sig.market,
        "timeframe": sig.timeframe,
        "bar_date": sig.bar_date,
        "valid_until_date": sig.valid_until_date,
        "action": sig.action,
        "prev_weight_pct": round(float(sig.prev_weight_pct or 0.0), 2),
        "target_weight_pct": round(float(sig.target_weight_pct or 0.0), 2),
        "reference_price": round(float(sig.reference_price or 0.0), 4),
        "price_kind": sig.price_kind,
        "invalidation_price": round(float(sig.invalidation_price), 4) if sig.invalidation_price is not None else None,
        "data_quality": sig.data_quality,
        "opportunity_status": displayed_status,
        "execution_status": sig.execution_status,
        "delivery_status": normalize_delivery_status(sig.delivery_status),
        "outcome_status": sig.outcome_status,
        "entry_eval_price": round(float(sig.entry_eval_price), 4) if sig.entry_eval_price is not None else None,
        "ret_1d_pct": round(float(sig.ret_1d_pct), 2) if sig.ret_1d_pct is not None else None,
        "ret_5d_pct": round(float(sig.ret_5d_pct), 2) if sig.ret_5d_pct is not None else None,
        "ret_20d_pct": round(float(sig.ret_20d_pct), 2) if sig.ret_20d_pct is not None else None,
        "mfe_20d_pct": round(float(sig.mfe_20d_pct), 2) if sig.mfe_20d_pct is not None else None,
        "mae_20d_pct": round(float(sig.mae_20d_pct), 2) if sig.mae_20d_pct is not None else None,
        "reason_zh": sig.reason_zh,
        "detail_5part": build_signal_5part_detail(
            sig,
            ver,
            dep,
            effective_status=displayed_status,
        ),
        "created_at": _iso_utc(sig.created_at),
        "updated_at": _iso_utc(sig.updated_at),
    }


def serialize_deployment(
    dep: EngineDeployment,
    ver: Optional[EngineStrategyVersion] = None,
) -> Dict[str, Any]:
    init_cap = max(1.0, float(dep.initial_capital or 100000.0))
    cur_eq = float(dep.current_equity or init_cap)
    ret_pct = ((cur_eq / init_cap) - 1.0) * 100.0
    return {
        "id": dep.id,
        "visibility": str(getattr(dep, "visibility", None) or "PRIVATE"),
        "name_zh": dep.name_zh,
        "version_id": dep.version_id,
        "version_tag": ver.version_tag if ver else f"v{dep.version_id}",
        "version_verdict": ver.verdict if ver else None,
        "code_hash": ver.code_hash if ver else None,
        "kind": ver.kind if ver else None,
        "mode": dep.mode,
        "classification": "FORMAL"
        if (ver is not None and ver.verdict == "PASS" and dep.mode in ("FORMAL_NOTIFY", "VIRTUAL_PAPER"))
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
    visibility = str(payload.get("visibility") or STRATEGY_VISIBILITY_PRIVATE).strip().upper()
    if visibility not in STRATEGY_VISIBILITY_VALUES:
        raise ValueError("visibility 仅支持 PRIVATE 或 PUBLIC。")
    assert_pit_release_allowed()

    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        ver = db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id == int(version_id_raw)).first()
        if ver is None or ver.is_archived:
            raise ValueError(f"未找到可用的已固化策略版本（ID={version_id_raw}）。")
        if visibility == STRATEGY_VISIBILITY_PUBLIC and ver.visibility != STRATEGY_VISIBILITY_PUBLIC:
            raise ValueError("只有已公开发布的策略版本才能创建公开部署。")

        # Hard Eligibility Gate (C12 / Ch. 11.1): Formal notification strictly requires PASS verdict!
        if mode == "FORMAL_NOTIFY" and ver.verdict != "PASS":
            raise ValueError(
                f"准入拦截：版本 {ver.name_zh} ({ver.version_tag}) 的防过拟合评级为 {ver.verdict}，未达到 PASS 准入标准，"
                "不能开启「正式信号通知 (FORMAL_NOTIFY)」。请改选「虚拟模拟观察 (VIRTUAL_PAPER)」或「研究观察 (RESEARCH_OBSERVE)」。"
            )

        init_cap = max(1000.0, float(payload.get("initial_capital") or 100000.0))
        max_dd = min(80.0, max(3.0, float(payload.get("max_allowed_dd_pct") or 20.0)))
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
        universe_ref = str(payload.get("universe_ref") or ver.universe_ref or "watchlist:all").strip()
        if visibility == STRATEGY_VISIBILITY_PUBLIC and not is_public_universe_ref(universe_ref):
            raise ValueError("公开部署只能使用公共标的池（pool: 或 theme:），不能绑定自选、分组或自定义标的。")
        bench = str(payload.get("benchmark_symbol") or ver.benchmark_symbol or "QQQ").strip().upper()

        dep = EngineDeployment(
            owner_id="owner",
            visibility=visibility,
            name_zh=name_zh[:140],
            version_id=ver.id,
            mode=mode,
            universe_ref=universe_ref[:160],
            benchmark_symbol=bench[:32],
            timeframe="1d",
            initial_capital=init_cap,
            cash=init_cap,
            current_equity=init_cap,
            peak_equity=init_cap,
            max_drawdown_pct=0.0,
            max_allowed_dd_pct=max_dd,
            realistic_costs=bool(payload.get("realistic_costs", True)),
            status="RUNNING",
            guardian_state="HEALTHY",
            guardian_reason_zh="刚创建部署，等待首次闭合行情扫描与水位推进。",
            last_watermark_date=None,
            last_summary_zh="已绑定不可变策略版本，等待运行闭合行情检查。",
        )
        db.add(dep)
        if ver.lifecycle_status == "VALIDATED":
            ver.lifecycle_status = "PAPER" if mode == "VIRTUAL_PAPER" else "SIGNAL_TRACKING"
        db.commit()
        db.refresh(dep)
        return serialize_deployment(dep, ver)
    finally:
        db.close()


def list_deployments(
    *,
    include_archived: bool = False,
    status: Optional[str] = None,
    public_only: bool = False,
) -> Dict[str, Any]:
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        q = build_public_deployment_query(db) if public_only else db.query(EngineDeployment)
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
        items = [serialize_deployment(d, vers.get(d.version_id)) for d in deps]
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
        candidate_visibility = (
            str(payload.get("visibility") or "").strip().upper()
            if "visibility" in payload
            else str(dep.visibility or STRATEGY_VISIBILITY_PRIVATE)
        )
        if candidate_visibility not in STRATEGY_VISIBILITY_VALUES:
            raise ValueError("visibility 仅支持 PRIVATE 或 PUBLIC。")
        candidate_universe_ref = (
            str(payload.get("universe_ref") or "").strip()
            if "universe_ref" in payload
            else str(dep.universe_ref or "")
        )
        if (
            candidate_visibility == STRATEGY_VISIBILITY_PUBLIC
            and (
                ver is None
                or ver.visibility != STRATEGY_VISIBILITY_PUBLIC
                or not is_public_universe_ref(candidate_universe_ref)
            )
        ):
            if ver is None or ver.visibility != STRATEGY_VISIBILITY_PUBLIC:
                raise ValueError("只有已公开发布的策略版本才能创建公开部署。")
            raise ValueError("公开部署只能使用公共标的池（pool: 或 theme:），不能绑定自选、分组或自定义标的。")
        if "visibility" in payload:
            dep.visibility = candidate_visibility
        if "universe_ref" in payload and candidate_universe_ref:
            dep.universe_ref = candidate_universe_ref[:160]
        if "is_archived" in payload:
            dep.is_archived = bool(payload["is_archived"])
            if dep.is_archived:
                dep.status = "STOPPED"
        if "status" in payload and payload["status"]:
            st = str(payload["status"]).strip().upper()
            if st not in VALID_DEPLOYMENT_STATUSES:
                raise ValueError(f"不支持的部署状态：{st}")
            if st == "RUNNING":
                assert_pit_release_allowed()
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


def get_virtual_account_detail(deployment_id: int, *, public_only: bool = False) -> Dict[str, Any]:
    """Return complete virtual account holdings, orders, valuation curve, and signals for a deployment."""
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        dep_q = db.query(EngineDeployment).filter(EngineDeployment.id == int(deployment_id))
        if public_only:
            dep_q = build_public_deployment_query(db).filter(
                EngineDeployment.id == int(deployment_id),
                EngineDeployment.is_archived.is_(False),
            )
        dep = dep_q.first()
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


def _update_posterior_outcomes_for_deployment(
    db,
    dep: EngineDeployment,
    ohlcv_by_symbol: Mapping[str, pd.DataFrame],
) -> int:
    """Evaluate 1D / 5D / 20D forward returns from NEXT_OPEN entry for pending signals."""
    pending_sigs = (
        db.query(EngineFormalSignal)
        .filter(
            EngineFormalSignal.deployment_id == dep.id,
            EngineFormalSignal.outcome_status.in_(("PENDING_WINDOW", "PARTIAL")),
        )
        .all()
    )
    updated_count = 0
    for sig in pending_sigs:
        df = ohlcv_by_symbol.get(sig.symbol)
        if df is None or df.empty:
            continue
        future = df.loc[df.index > sig.bar_date]
        if future.empty:
            continue
        entry_px = float(future["open"].iloc[0])
        if not math.isfinite(entry_px) or entry_px <= 0:
            sig.outcome_status = "MISSING_DATA"
            updated_count += 1
            continue

        sig.entry_eval_price = entry_px
        sign = -1.0 if sig.action in ("EXIT", "REDUCE", "RISK_STOP") else 1.0

        if len(future) >= 1:
            c1 = float(future["close"].iloc[0])
            sig.ret_1d_pct = round(sign * ((c1 / entry_px) - 1.0) * 100.0, 3)
            sig.outcome_status = "PARTIAL"
        if len(future) >= 5:
            c5 = float(future["close"].iloc[4])
            sig.ret_5d_pct = round(sign * ((c5 / entry_px) - 1.0) * 100.0, 3)
            sig.outcome_status = "PARTIAL"
        if len(future) >= 20:
            win20 = future.iloc[:20]
            c20 = float(win20["close"].iloc[-1])
            hi20 = float(win20["high"].max())
            lo20 = float(win20["low"].min())
            sig.ret_20d_pct = round(sign * ((c20 / entry_px) - 1.0) * 100.0, 3)
            sig.mfe_20d_pct = round(((hi20 / entry_px) - 1.0) * 100.0, 3)
            sig.mae_20d_pct = round(((lo20 / entry_px) - 1.0) * 100.0, 3)
            sig.outcome_status = "EVALUATED"
        updated_count += 1
    return updated_count


def _evaluate_guardian(
    dep: EngineDeployment,
    ver: EngineStrategyVersion,
    closed_trades_count: int,
) -> None:
    """Update Strategy Health Guardian (`HEALTHY -> WATCH -> PAUSED_BY_GUARDIAN`)."""
    if dep.guardian_state == "RETIRED":
        return

    dd = float(dep.max_drawdown_pct or 0.0)
    dd_limit = max(3.0, float(dep.max_allowed_dd_pct or 20.0))

    if dd >= dd_limit:
        dep.guardian_state = "PAUSED_BY_GUARDIAN"
        dep.status = "PAUSED"
        dep.guardian_reason_zh = (
            f"策略健康守护自动暂停：前向虚拟最大回撤达到 -{dd:.2f}%，触及预设风控红线 -{dd_limit:.1f}%，已阻断后续新增开仓信号。"
        )
        return

    oos_m = _parse_json(ver.metrics_oos_json, {})
    expected_oos_ret = float(oos_m.get("total_return_pct") or 0.0) if oos_m else 0.0
    fwd_ret = ((float(dep.current_equity) / max(1.0, float(dep.initial_capital))) - 1.0) * 100.0

    if dd >= dd_limit * 0.70:
        dep.guardian_state = "WATCH"
        dep.guardian_reason_zh = (
            f"重点观察预警：当前前向回撤 -{dd:.2f}% 已接近风控红线 -{dd_limit:.1f}% 的 70%，请留意组合暴露。"
        )
    elif closed_trades_count >= 5 and (expected_oos_ret - fwd_ret) >= 12.0 and fwd_ret < -3.0:
        dep.guardian_state = "WATCH"
        dep.guardian_reason_zh = (
            f"绩效偏离预警：前向累计收益 {fwd_ret:+.2f}% 明显弱于历史样本外参考（{expected_oos_ret:+.2f}%），建议复查市场环境是否切换。"
        )
    elif dep.guardian_state != "PAUSED_BY_GUARDIAN":
        dep.guardian_state = "HEALTHY"
        dep.guardian_reason_zh = f"运行健康：当前回撤 -{dd:.2f}%（红线 -{dd_limit:.1f}%），水位与账本一致。"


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
        if dep.status in ("PAUSED", "STOPPED") or dep.guardian_state == "RETIRED":
            ver = db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id == dep.version_id).first()
            return {
                "deployment": serialize_deployment(dep, ver),
                "processed_bars": 0,
                "already_up_to_date": False,
                "skipped_paused": True,
                "new_signals_count": 0,
                "filled_virtual_orders": 0,
                "summary_plain_zh": f"部署当前处于 {dep.status}（守护状态 {dep.guardian_state}），未执行新信号生成。",
            }

        assert_pit_release_allowed()
        ver = db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id == dep.version_id).first()
        if ver is None:
            raise ValueError("关联的策略版本不存在。")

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
            legacy_shadow_default=True,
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
        else:
            syms, _norm_ref, _label_zh, _name_map = resolve_universe(
                universe_ref=dep.universe_ref,
                max_symbols=45,
            )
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
                    "summary_plain_zh": dep.last_summary_zh,
                }
            fetch_list = list(syms)
            for ex_s in extra_overlay_syms:
                if ex_s not in fetch_list:
                    fetch_list.append(ex_s)
            if dep.benchmark_symbol and dep.benchmark_symbol not in fetch_list:
                fetch_list.append(dep.benchmark_symbol)
            fetched = _fetch_bars_parallel(fetch_list, period="1y")
            bench_raw = fetched.get(dep.benchmark_symbol)
            raw_map = {s: fetched[s] for s in list(syms) + list(extra_overlay_syms) if s in fetched}

        prepared = prepare_portfolio_data(
            raw_map,
            benchmark_symbol=dep.benchmark_symbol,
            benchmark_bars=bench_raw,
            min_bars_per_symbol=20,
        )

        # Data Availability & Freshness Block (C09 / Manual Ch. 11.4)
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
                "summary_plain_zh": dep.last_summary_zh,
            }

        latest_avail_date = prepared.all_dates[-1]
        if enforce_freshness:
            ref_today = as_of_today or datetime.now(timezone.utc).strftime("%Y-%m-%d")
            try:
                gap_days = (
                    datetime.strptime(ref_today[:10], "%Y-%m-%d")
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
        else:
            eff_rebalance = str(frozen_params.get("rebalance") or "daily").lower()
            eff_top_n = max(1, min(int(frozen_params.get("top_n") or 8), 30))
            v2_intents_by_date, _ = _collect_v2_intents_by_date(
                ver.source_code_snapshot,
                prepared,
                params=frozen_params,
                max_date=target_dates[-1],
            )

        classification = (
            "FORMAL"
            if (ver.verdict == "PASS" and dep.mode in ("FORMAL_NOTIFY", "VIRTUAL_PAPER"))
            else "RESEARCH_OBSERVE"
        )

        symbols = sorted(prepared.ohlcv_by_symbol.keys())
        specs = {s: resolve_market_execution_spec(s) for s in symbols}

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
                    sig_row = (
                        db.query(EngineFormalSignal).filter(EngineFormalSignal.id == vo.signal_id).first()
                        if vo.signal_id
                        else None
                    )
                    signal_gate = _pending_order_signal_gate(sig_row, dk)
                    if signal_gate is not None:
                        terminal_status, reason_zh, execution_status = signal_gate
                        vo.status = terminal_status
                        vo.filled_bar_date = dk
                        vo.reason_zh = reason_zh
                        if sig_row is not None:
                            sig_row.execution_status = execution_status
                            if terminal_status == "CANCELLED_EXPIRED":
                                sig_row.opportunity_status = "EXPIRED"
                        continue

                    b = bar_lookup.get(sym, {}).get(dk)
                    if b is None:
                        # Market holiday for this symbol — keep pending for its next trading session
                        continue
                    spec = specs.get(sym) or resolve_market_execution_spec(sym)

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
                        if spec.t_plus_one and pr and pr.last_buy_date == dk:
                            vo.status = "REJECTED_T_PLUS_ONE"
                            vo.filled_bar_date = dk
                            vo.reason_zh = f"{dk} 触发 A 股 T+1 限制，当日买入份额不可卖出"
                            if sig_row:
                                sig_row.execution_status = "VIRTUAL_REJECTED"
                            continue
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
            reason_by_sym: Dict[str, str] = {}
            risk_stop_syms: set[str] = set()
            parking_sym_cfg = overlay_cfg.cash_parking_symbol
            eff_max_single_w = max(0.05, min(1.0, overlay_cfg.max_single_weight_pct / 100.0))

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
                        capped = _apply_weight_cap(raw_w, eff_max_single_w)
                        desired_weights_pct = {
                            s: round(w * 100.0 * regime_scale, 2) for s, w in capped.items()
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
                    blocked_by_guardian = dep.guardian_state == "PAUSED_BY_GUARDIAN" and action in ("ENTRY", "INCREASE")
                    if blocked_by_guardian:
                        exec_status = "BLOCKED_BY_GUARDIAN"
                    elif dep.mode == "VIRTUAL_PAPER":
                        exec_status = "VIRTUAL_PENDING"
                    else:
                        exec_status = "NOT_REQUESTED"

                    spec = specs.get(sym) or resolve_market_execution_spec(sym)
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
                            data_quality="VERIFIED",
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
            "summary_plain_zh": dep.last_summary_zh,
        }
    except IntegrityError:
        db.rollback()
        raise ValueError("并发水位更新冲突，幂等唯一锁已拦截重复写入，请刷新后查看最新结果。")
    finally:
        db.close()


def list_formal_signals_ledger(
    *,
    classification: Optional[str] = None,
    opportunity_status: Optional[str] = None,
    market: Optional[str] = None,
    symbol: Optional[str] = None,
    before_or_on_date: Optional[str] = None,
    deployment_id: Optional[int] = None,
    limit: int = 80,
    as_of: Optional[datetime] = None,
    public_only: bool = False,
) -> Dict[str, Any]:
    """Query the single authoritative V5.3 Strategy Signal Ledger with posterior outcome stats."""
    audit_instant = as_of or datetime.now(timezone.utc)
    if audit_instant.tzinfo is None:
        audit_instant = audit_instant.replace(tzinfo=timezone.utc)
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        base_q = db.query(EngineFormalSignal)
        if public_only:
            public_dep_ids = public_deployment_ids_query(db).filter(
                EngineDeployment.is_archived.is_(False),
            )
            base_q = base_q.filter(EngineFormalSignal.deployment_id.in_(public_dep_ids))
        if classification and classification.upper() != "ALL":
            base_q = base_q.filter(EngineFormalSignal.classification == classification.strip().upper())
        if market and market.upper() != "ALL":
            base_q = base_q.filter(EngineFormalSignal.market == market.strip().upper())
        if symbol and symbol.strip():
            base_q = base_q.filter(EngineFormalSignal.symbol == symbol.strip().upper())
        if before_or_on_date and before_or_on_date.strip():
            base_q = base_q.filter(EngineFormalSignal.bar_date <= before_or_on_date.strip()[:10])
        if deployment_id is not None:
            base_q = base_q.filter(EngineFormalSignal.deployment_id == int(deployment_id))

        scope_rows = base_q.order_by(EngineFormalSignal.id.asc()).all()
        effective_status_by_id = {
            int(row.id): _signal_effective_status(
                row,
                _signal_market_date(row.market, audit_instant),
            )
            for row in scope_rows
        }
        requested_status = str(opportunity_status or "ALL").strip().upper()

        def _matches_requested_status(row: EngineFormalSignal) -> bool:
            status = effective_status_by_id[int(row.id)]
            if requested_status == "ALL":
                return True
            if requested_status == "ACTIVE_OR_NEW":
                return status in ("NEW", "ACTIVE")
            return status == requested_status

        rows = [
            row for row in scope_rows if _matches_requested_status(row)
        ]
        rows.sort(key=lambda row: (str(row.bar_date or ""), int(row.id)), reverse=True)
        rows = rows[:limit]

        ver_ids = list({r.version_id for r in rows})
        dep_ids = list({r.deployment_id for r in rows})
        vers = (
            {v.id: v for v in db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id.in_(ver_ids)).all()}
            if ver_ids
            else {}
        )
        deps = (
            {d.id: d for d in db.query(EngineDeployment).filter(EngineDeployment.id.in_(dep_ids)).all()}
            if dep_ids
            else {}
        )

        # Aggregate lifecycle counts over the same classification/market/symbol scope as
        # the list. Opportunity-status filtering is intentionally excluded so tab badges stay
        # stable and can be compared with the unfiltered lifecycle ledger.
        lifecycle_counts = {"NEW": 0, "ACTIVE": 0, "EXPIRED": 0, "SUPERSEDED": 0, "REVOKED": 0}
        formal_active = 0
        research_active = 0
        new_today = 0
        usable_now = 0
        stale_active = 0
        for row in scope_rows:
            local_today = _signal_market_date(row.market, audit_instant)
            stored_status = str(row.opportunity_status or "").upper()
            effective_status = effective_status_by_id[int(row.id)]
            if effective_status in lifecycle_counts:
                lifecycle_counts[effective_status] += 1
            bar_date = str(row.bar_date or "")[:10]
            usable = _signal_is_usable(row, local_today)
            if usable:
                usable_now += 1
                if bar_date == local_today.isoformat():
                    new_today += 1
                if row.classification == "FORMAL":
                    formal_active += 1
                elif row.classification == "RESEARCH_OBSERVE":
                    research_active += 1
            if stored_status in ("NEW", "ACTIVE") and effective_status == "EXPIRED":
                stale_active += 1

        expiry_counts = {
            "ACTIVE_OR_NEW": lifecycle_counts["NEW"] + lifecycle_counts["ACTIVE"],
            "NEW": lifecycle_counts["NEW"],
            "ACTIVE": lifecycle_counts["ACTIVE"],
            "EXPIRED": lifecycle_counts["EXPIRED"],
            "SUPERSEDED": lifecycle_counts["SUPERSEDED"],
            "REVOKED": lifecycle_counts["REVOKED"],
        }

        # Posterior 5D / 20D empirical win-rate on evaluated rows
        eval_5d = [float(r.ret_5d_pct) for r in rows if r.ret_5d_pct is not None]
        eval_20d = [float(r.ret_20d_pct) for r in rows if r.ret_20d_pct is not None]
        win_5d = round((sum(1 for x in eval_5d if x > 0) / len(eval_5d)) * 100.0, 1) if eval_5d else None
        win_20d = round((sum(1 for x in eval_20d if x > 0) / len(eval_20d)) * 100.0, 1) if eval_20d else None

        items = [
            serialize_formal_signal(
                row,
                vers.get(row.version_id),
                deps.get(row.deployment_id),
                effective_status=effective_status_by_id[int(row.id)],
            )
            for row in rows
        ]
        return {
            "count": len(items),
            "scope_total_count": len(scope_rows),
            "formal_active_count": int(formal_active),
            "research_active_count": int(research_active),
            "today_new_count": int(new_today),
            "valid_now_count": int(usable_now),
            "expired_count": int(expiry_counts["EXPIRED"]),
            "lifecycle_counts": expiry_counts,
            "status_counts": lifecycle_counts,
            "stale_active_reclassified_expired": int(stale_active),
            "as_of": audit_instant.astimezone(timezone.utc).isoformat(),
            "timezone_policy_zh": "按每条信号所属市场的交易日历日期判断今日新增与有效期；加密按 UTC 24×7。",
            "posterior_stats": {
                "evaluated_5d_count": len(eval_5d),
                "win_rate_5d_pct": win_5d,
                "avg_ret_5d_pct": round(sum(eval_5d) / len(eval_5d), 2) if eval_5d else None,
                "evaluated_20d_count": len(eval_20d),
                "win_rate_20d_pct": win_20d,
                "avg_ret_20d_pct": round(sum(eval_20d) / len(eval_20d), 2) if eval_20d else None,
            },
            "items": items,
        }
    finally:
        db.close()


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
    else:
        syms, _nref, _lzh, _nmap = resolve_universe(universe_ref=universe_ref, max_symbols=45)
        fetch_list = list(syms)
        for ex_s in extra_overlay_syms:
            if ex_s not in fetch_list:
                fetch_list.append(ex_s)
        if benchmark_symbol and benchmark_symbol not in fetch_list:
            fetch_list.append(benchmark_symbol)
        fetched = _fetch_bars_parallel(fetch_list, period="1y")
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
        step_res = step_deployment(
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
