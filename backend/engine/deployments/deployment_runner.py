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
from data_gateway.gateway import gateway
from engine.strategy_verdict import evaluate_version_row, evaluate_version_rows
from engine.builtin_portfolio_adapters import (
    BuiltinPortfolioEvaluator,
    compile_builtin_portfolio_spec,
)
from engine.portfolio_backtester import (
    _apply_dsl_param_overrides,
    _apply_portfolio_constraints,
    _clamp_weights_pct_to_policy,
    _collect_v2_intents_by_date,
    _is_causal_rebalance_day,
    prepare_portfolio_data,
    resolve_portfolio_constraint_spec,
    run_portfolio_backtest,
)
from quant_core.portfolio import NORMALIZATION_MODEL
from engine.risk_overlay import (
    RiskOverlayConfig,
    apply_cash_parking_overlay,
    apply_vol_target_overlay,
    compute_regime_scale,
    evaluate_daily_position_stops,
    overlay_extra_symbols,
    parse_risk_overlay_config,
)
from engine.universe_scope import (
    MAX_SCOPE_LIMIT,
    SCOPE_MODE_FULL,
    SCOPE_MODE_LIMITED,
    resolve_universe_scope,
    scope_declaration_from_spec,
)
from models.engine_models import (
    EngineDeployment,
    EngineFormalSignal,
    EngineStrategyVersion,
    EngineVirtualOrder,
    EngineVirtualPosition,
    EngineVirtualValuation,
)

logger = logging.getLogger(__name__)

VALID_DEPLOYMENT_MODES = frozenset({"RESEARCH_OBSERVE", "FORMAL_NOTIFY", "VIRTUAL_PAPER"})
VALID_DEPLOYMENT_STATUSES = frozenset({"RUNNING", "PAUSED", "DATA_BLOCKED", "STOPPED"})
VALID_GUARDIAN_STATES = frozenset({"HEALTHY", "WATCH", "PAUSED_BY_GUARDIAN", "RETIRED"})
WEIGHT_CHANGE_THRESHOLD_PCT = 2.0

# Use the same product-wide capability ceiling as scanning, alerts and backtests.
# Larger definitions are refused explicitly instead of being silently narrowed.
DEPLOYMENT_SCOPE_CEILING = MAX_SCOPE_LIMIT


def _resolve_frozen_scope(
    *,
    universe_ref: str,
    source_code: Optional[str] = None,
    frozen_params: Optional[Mapping[str, Any]] = None,
    ceiling: int = DEPLOYMENT_SCOPE_CEILING,
    custom_symbols: Optional[Sequence[str]] = None,
):
    """Resolve the scope frozen into a strategy version.

    The frozen version (not the live, editable source) decides which symbols a
    virtual paper run sees, so editing a strategy cannot silently change an
    already-running deployment.
    """
    mode, limit = scope_declaration_from_spec(source_code)
    if mode is None and limit is None and isinstance(frozen_params, Mapping):
        raw_mode = frozen_params.get("scope_mode")
        raw_limit = frozen_params.get("scope_limit")
        mode = str(raw_mode) if raw_mode not in (None, "") else None
        limit = raw_limit if raw_limit not in (None, "") else None
    return resolve_universe_scope(
        universe_ref=universe_ref,
        custom_symbols=custom_symbols,
        scope_mode=mode,
        scope_limit=limit,
        fallback_mode=SCOPE_MODE_LIMITED,
        fallback_limit=ceiling,
        ceiling=ceiling,
    )

_SIGNAL_MARKET_TIMEZONE: Dict[str, ZoneInfo] = {
    "US": ZoneInfo("America/New_York"),
    "HK": ZoneInfo("Asia/Hong_Kong"),
    "CN": ZoneInfo("Asia/Shanghai"),
    "CRYPTO": ZoneInfo("UTC"),
}


def _deployment_risk_policy(
    db,
    *,
    symbol: Optional[str] = None,
    cash_parking_symbol: Optional[str] = None,
) -> Dict[str, Any]:
    """S3-C2: reuse the single RiskGuard policy for deployment virtual orders.

    Stop-loss is enforced by the deployment's daily ATR stop overlay, not by a per-order
    stop instruction, so `require_stop_loss` is turned off for this virtual book; all other
    hard limits (equity, market data trust, position/gross concentration, drawdown) stay on.
    """
    from models.trading import RiskPolicy
    from trading.execution_service import _serialize_policy

    row = db.query(RiskPolicy).order_by(RiskPolicy.id.asc()).first()
    if row is None:
        return {
            "execution_mode": "READ_ONLY_PAPER",
            "kill_switch_active": False,
            "max_risk_per_trade_pct": 1.5,
            "max_position_pct": 20.0,
            "max_gross_exposure_pct": 95.0,
            "max_daily_loss_pct": 4.0,
            "halve_drawdown_pct": 5.0,
            "max_total_drawdown_pct": 10.0,
            "max_adv_pct": 2.0,
            "max_daily_orders": 100,
            "pending_order_ttl_minutes": 60,
            "require_stop_loss": False,
            "symbol_whitelist": [],
        }
    policy = _serialize_policy(row)
    # Stop-loss is enforced by the deployment's daily ATR stop overlay rather than a
    # per-order stop instruction, while global RiskPolicy upper limits
    # (`max_position_pct`, `max_gross_exposure_pct`, drawdown, kill-switch) are
    # preserved verbatim and never silently loosened (QuantPilot 2.0 Phase 0 V-07).
    policy["require_stop_loss"] = False
    _ = (symbol, cash_parking_symbol)
    return policy


def _same_day_bought_qty(db, deployment_id: int, symbol: str, bar_date: str) -> float:
    """Today's filled BUY quantity for one deployment/symbol (T+1 only locks that portion)."""
    from models.engine_models import EngineVirtualOrder

    try:
        db.flush()
    except Exception:
        pass
    rows = (
        db.query(EngineVirtualOrder)
        .filter(
            EngineVirtualOrder.deployment_id == int(deployment_id),
            EngineVirtualOrder.symbol == str(symbol).upper(),
            EngineVirtualOrder.side == "BUY",
            EngineVirtualOrder.status == "FILLED",
            EngineVirtualOrder.filled_bar_date == str(bar_date),
        )
        .all()
    )
    return float(sum(float(row.filled_qty or 0.0) for row in rows))


def _deployment_risk_gate(
    db,
    dep: EngineDeployment,
    *,
    symbol: str,
    side: str,
    quantity: float,
    price: float,
    current_equity: float,
    existing_qty: float,
    existing_value: float,
    holdings_value: float,
    held_symbols: Sequence[str],
    prices_unreliable: bool = False,
    cash_parking_symbol: Optional[str] = None,
    same_day_bought_qty: float = 0.0,
) -> Dict[str, Any]:
    """Run the same RiskGuard as live/manual orders before a virtual fill (S3-C2)."""
    from trading.brokers.base import OrderRequest
    from trading.risk_guard import RiskGuard

    norm_side = str(side or "BUY").upper()
    if norm_side != "SELL" and (not math.isfinite(float(current_equity)) or float(current_equity) <= 0):
        return {
            "allowed": False,
            "reason": "账户有效净值不可用（<=0 或非有限值），RiskGuard 拒绝新开仓。",
            "size_multiplier": 1.0,
            "checks": [],
        }
    policy = _deployment_risk_policy(db, symbol=symbol, cash_parking_symbol=cash_parking_symbol)
    # RiskGuard expects venue market names, not the deployment timeframe ("1d").
    try:
        from data_gateway.symbols import resolve_symbol_identity

        market_for_risk = str(resolve_symbol_identity(str(symbol)).get("market") or "us_equity")
    except Exception:
        market_for_risk = "us_equity"
    req = OrderRequest(
        client_order_id=f"virt_{dep.id}_{str(symbol).upper()}"[:96],
        symbol=str(symbol).upper(),
        market=market_for_risk,
        side=norm_side,
        order_type="MARKET",
        quantity=max(float(quantity or 0.0), 1e-9),
        reference_price=max(float(price or 0.0), 1e-9),
        currency="USD",
        note="deployment virtual paper",
    )
    res = RiskGuard.evaluate(
        order_req=req,
        account_broker="local_paper",
        account_environment="PAPER",
        account_access_mode="TRADE_ENABLED",
        policy=policy,
        current_equity=float(current_equity),
        existing_symbol_qty=float(existing_qty or 0.0),
        existing_symbol_value=float(existing_value or 0.0),
        total_holdings_value=float(holdings_value or 0.0),
        peak_equity=float(dep.peak_equity or current_equity),
        prices_unreliable=bool(prices_unreliable),
        held_symbols=list(held_symbols or []),
        same_day_bought_qty=float(same_day_bought_qty or 0.0),
    )
    hard = [c for c in res.checks if not c.passed and str(c.severity).upper() == "HARD"]
    reason = "；".join(c.detail for c in hard) if hard else (res.summary or "")
    return {
        "allowed": bool(res.allowed),
        "reason": reason or "通过 RiskGuard",
        "size_multiplier": float(res.size_multiplier or 1.0),
        "checks": [c.to_dict() for c in res.checks],
        "auto_kill_switch": bool(res.auto_trigger_kill_switch),
    }


def _signal_market_date(market: str, as_of: Optional[datetime]) -> date:
    """Convert the audit instant to the market-local civil date used by daily bars."""
    instant = as_of or datetime.now(timezone.utc)
    if instant.tzinfo is None:
        instant = instant.replace(tzinfo=timezone.utc)
    tz = _SIGNAL_MARKET_TIMEZONE.get(str(market or "US").strip().upper(), ZoneInfo("America/New_York"))
    return instant.astimezone(tz).date()


def _signal_is_usable(row: EngineFormalSignal, local_today: date) -> bool:
    """A signal is usable only while its stated market-local validity date is still open."""
    if str(row.opportunity_status or "").upper() not in ("NEW", "ACTIVE"):
        return False
    try:
        valid_until = date.fromisoformat(str(row.valid_until_date or "")[:10])
    except (TypeError, ValueError):
        return False
    return valid_until >= local_today


def _frozen_universe_freshness_issues(
    prepared: Any,
    expected_symbols: Sequence[str],
    *,
    reference_date: str,
    max_stale_days: int,
) -> List[Dict[str, Any]]:
    """Return per-member closed-bar freshness gaps for the frozen universe."""
    try:
        reference = datetime.strptime(str(reference_date)[:10], "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return [
            {
                "symbol": symbol,
                "latest_bar_date": None,
                "lag_days": None,
                "issue": "INVALID_REFERENCE_DATE",
            }
            for symbol in sorted({str(s).strip().upper() for s in expected_symbols if str(s).strip()})
        ]

    threshold = max(2, int(max_stale_days))
    issues: List[Dict[str, Any]] = []
    by_symbol = getattr(prepared, "ohlcv_by_symbol", {}) or {}
    normalized_frames = {str(symbol).upper(): frame for symbol, frame in by_symbol.items()}
    for symbol in sorted({str(s).strip().upper() for s in expected_symbols if str(s).strip()}):
        frame = normalized_frames.get(symbol)
        if frame is None or getattr(frame, "empty", True):
            issues.append(
                {
                    "symbol": symbol,
                    "latest_bar_date": None,
                    "lag_days": None,
                    "issue": "MISSING_BARS",
                }
            )
            continue
        try:
            latest_text = max(str(value)[:10] for value in frame.index)
            latest_date = datetime.strptime(latest_text, "%Y-%m-%d").date()
        except (TypeError, ValueError):
            issues.append(
                {
                    "symbol": symbol,
                    "latest_bar_date": None,
                    "lag_days": None,
                    "issue": "INVALID_BAR_DATE",
                }
            )
            continue
        lag_days = max(0, (reference - latest_date).days)
        if lag_days > threshold:
            issues.append(
                {
                    "symbol": symbol,
                    "latest_bar_date": latest_text,
                    "lag_days": lag_days,
                    "issue": "STALE_BARS",
                }
            )
    return issues


def _deployment_state_allows_formal_signal(
    deployment: Optional[EngineDeployment],
    version: Optional[EngineStrategyVersion],
    signal: EngineFormalSignal,
) -> bool:
    """Archive/stop all signals; pause only after allowing risk-reducing exits."""
    if deployment is None or version is None:
        return False
    if bool(getattr(deployment, "is_archived", False)) or bool(
        getattr(version, "is_archived", False)
    ):
        return False
    status = str(deployment.status or "").upper()
    guardian_state = str(deployment.guardian_state or "").upper()
    action = str(signal.action or "").upper()
    risk_reducing = action in ("EXIT", "REDUCE", "RISK_STOP")

    if status == "STOPPED":
        return False
    if guardian_state == "RETIRED":
        return False
    if guardian_state == "PAUSED_BY_GUARDIAN":
        return risk_reducing
    if status == "PAUSED":
        # A manual pause stops new risk but must not hide already-issued exits.
        return risk_reducing
    if status != "RUNNING":
        return False
    return True


def revoke_invalid_formal_signals(
    session: Any,
    *,
    deployment_id: Optional[int] = None,
) -> int:
    """Revoke still-active formal signals when current server evidence no longer supports them."""
    q = session.query(EngineFormalSignal).filter(
        EngineFormalSignal.classification == "FORMAL",
        EngineFormalSignal.opportunity_status.in_(("NEW", "ACTIVE")),
    )
    if deployment_id is not None:
        q = q.filter(EngineFormalSignal.deployment_id == int(deployment_id))
    rows = q.all()
    if not rows:
        return 0

    version_ids = {int(row.version_id) for row in rows}
    deployment_ids = {int(row.deployment_id) for row in rows}
    versions = {
        row.id: row
        for row in session.query(EngineStrategyVersion)
        .filter(EngineStrategyVersion.id.in_(sorted(version_ids)))
        .all()
    }
    deployments = {
        row.id: row
        for row in session.query(EngineDeployment)
        .filter(EngineDeployment.id.in_(sorted(deployment_ids)))
        .all()
    }
    evidence_by_version = evaluate_version_rows(versions.values())
    revoked_count = 0
    now = _utcnow_naive()
    for signal in rows:
        version = versions.get(int(signal.version_id))
        deployment = deployments.get(int(signal.deployment_id))
        evidence = evidence_by_version.get(int(signal.version_id), {})
        valid = bool(
            _deployment_state_allows_formal_signal(deployment, version, signal)
            and deployment.mode in ("FORMAL_NOTIFY", "VIRTUAL_PAPER")
            and evidence.get("formal_eligible")
            and _deployment_config_matches_evidence(deployment, version)
            and str(signal.data_quality or "").upper()
            in {"VERIFIED", "SERVER_MARKET_DATA"}
        )
        if valid:
            continue
        detail = _parse_json(signal.detail_json, {})
        if not isinstance(detail, Mapping):
            detail = {}
        detail = dict(detail)
        detail["evidence_revocation"] = {
            "revoked_at": _iso_utc(now),
            "reason_zh": "当前服务端证据、执行配置或行情来源已不再支持正式信号",
            "evidence_issue": (evidence.get("checks") or {}).get("evidence_issue"),
        }
        signal.opportunity_status = "REVOKED"
        signal.execution_status = "BLOCKED_BY_EVIDENCE"
        signal.detail_json = json.dumps(detail, ensure_ascii=False)
        signal.updated_at = now
        revoked_count += 1
    if revoked_count:
        session.commit()
    return revoked_count


def expire_overdue_signals(
    session: Any,
    *,
    now_utc: Optional[datetime] = None,
    deployment_id: Optional[int] = None,
) -> Dict[str, Any]:
    """S3-C2: persist NEW/ACTIVE -> EXPIRED for signals past their market-local validity.

    The nightly step only expires signals it happens to re-evaluate; this explicit sweep
    guarantees a daily job can expire stale opportunities even when a deployment is paused
    or no market data arrives.
    """
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    q = session.query(EngineFormalSignal).filter(
        EngineFormalSignal.opportunity_status.in_(("NEW", "ACTIVE"))
    )
    if deployment_id is not None:
        q = q.filter(EngineFormalSignal.deployment_id == int(deployment_id))
    rows = q.all()
    expired = 0
    by_market: Dict[str, int] = {}
    by_classification: Dict[str, int] = {}
    for row in rows:
        local_today = _signal_market_date(getattr(row, "market", None), now)
        try:
            valid_until = date.fromisoformat(str(row.valid_until_date or "")[:10])
        except (TypeError, ValueError):
            valid_until = None
        if valid_until is not None and valid_until >= local_today:
            continue
        detail = _parse_json(row.detail_json, {})
        if not isinstance(detail, Mapping):
            detail = {}
        detail = dict(detail)
        detail["expiry_sweep"] = {
            "expired_at": _iso_utc(now),
            "market_local_today": local_today.isoformat(),
            "valid_until_date": str(row.valid_until_date or "")[:10] or None,
            "reason_zh": "有效期已过，由每日信号过期任务统一转为 EXPIRED",
        }
        row.opportunity_status = "EXPIRED"
        row.detail_json = json.dumps(detail, ensure_ascii=False)
        row.updated_at = now.replace(tzinfo=None) if now.tzinfo else now
        expired += 1
        mkey = str(getattr(row, "market", "") or "UNKNOWN").upper()
        ckey = str(getattr(row, "classification", "") or "UNKNOWN").upper()
        by_market[mkey] = by_market.get(mkey, 0) + 1
        by_classification[ckey] = by_classification.get(ckey, 0) + 1
    if expired:
        session.commit()
    remaining = session.query(EngineFormalSignal).filter(
        EngineFormalSignal.opportunity_status.in_(("NEW", "ACTIVE"))
    ).count()
    return {
        "scanned": len(rows),
        "expired": expired,
        "remaining_active": int(remaining),
        "by_market": by_market,
        "by_classification": by_classification,
        "coverage_pct": round((expired / len(rows)) * 100.0, 2) if rows else 100.0,
        "as_of_utc": now.astimezone(timezone.utc).isoformat(),
        "policy_zh": "按每条信号所属市场当地交易日判断 valid_until_date；过期即 EXPIRED，历史字段不重写（仅追加 expiry_sweep 明细）。",
    }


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


def build_construction_record(
    *,
    symbol: str,
    raw_weights: Dict[str, float],
    max_symbol_weight: float,
    regime_scale: float = 1.0,
) -> Dict[str, Any]:
    """记录"这个目标仓位是怎么来的"：口径版本、上限、原始权重、是否回补。

    只有调用方真的拿到归一化之前的原始权重时才写 raw_weight_pct；拿不到就写 null，
    不做推测。换算法时必须同步改 NORMALIZATION_MODEL，否则历史信号会被错误归因。
    """
    raw = raw_weights.get(symbol)
    return {
        "model": NORMALIZATION_MODEL,
        "max_symbol_weight_pct": round(float(max_symbol_weight) * 100.0, 4),
        "regime_scale": round(float(regime_scale), 6),
        "redistributes_excess": False,
        "raw_weight_pct": round(float(raw) * 100.0, 4) if raw is not None else None,
    }


def build_signal_5part_detail(
    sig: EngineFormalSignal,
    ver: Optional[EngineStrategyVersion],
    dep: Optional[EngineDeployment],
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
    construction = extra.get("construction") or {}
    if construction.get("model"):
        raw_pct = construction.get("raw_weight_pct")
        raw_txt = f"{float(raw_pct):.2f}%" if raw_pct is not None else "未记录原始权重"
        construction_txt = (
            f"组合构造：{construction.get('model')}（原始 {raw_txt} → 目标 {sig.target_weight_pct:.2f}%；"
            f"单标的上限 {construction.get('max_symbol_weight_pct')}%，超限部分留作现金）"
        )
    else:
        construction_txt = "组合构造：历史信号未记录口径（当时未保存原始权重，无法事后精确重建）"

    why_zh = (
        f"基于 {sig.bar_date} 收盘确认行情：{sig.reason_zh}（{action_map.get(sig.action, sig.action)}；"
        f"收盘参考价 {sig.reference_price:.2f}，非盘中实时成交报价）。{construction_txt}。"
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
        outcome_zh = f"机会状态：{sig.opportunity_status} · 后验评估等待后续 1/5/20 个交易日收盘数据完成后自动回填。"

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
) -> Dict[str, Any]:
    return {
        "id": sig.id,
        "signal_uid": sig.signal_uid,
        "deployment_id": sig.deployment_id,
        "version_id": sig.version_id,
        "version_tag": sig.version_tag,
        "strategy_name_zh": sig.strategy_name_zh,
        "classification": sig.classification,
        "classification_at_emit": sig.classification,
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
        "opportunity_status": sig.opportunity_status,
        "execution_status": sig.execution_status,
        "delivery_status": sig.delivery_status,
        "outcome_status": sig.outcome_status,
        "entry_eval_price": round(float(sig.entry_eval_price), 4) if sig.entry_eval_price is not None else None,
        "ret_1d_pct": round(float(sig.ret_1d_pct), 2) if sig.ret_1d_pct is not None else None,
        "ret_5d_pct": round(float(sig.ret_5d_pct), 2) if sig.ret_5d_pct is not None else None,
        "ret_20d_pct": round(float(sig.ret_20d_pct), 2) if sig.ret_20d_pct is not None else None,
        "mfe_20d_pct": round(float(sig.mfe_20d_pct), 2) if sig.mfe_20d_pct is not None else None,
        "mae_20d_pct": round(float(sig.mae_20d_pct), 2) if sig.mae_20d_pct is not None else None,
        "reason_zh": sig.reason_zh,
        "construction": (_parse_json(sig.detail_json, {}) or {}).get("construction"),
        "data_source": (_parse_json(sig.detail_json, {}) or {}).get("data_source"),
        "classification_reason_zh": (
            _parse_json(sig.detail_json, {}) or {}
        ).get("classification_reason"),
        "detail_5part": build_signal_5part_detail(sig, ver, dep),
        "created_at": _iso_utc(sig.created_at),
        "updated_at": _iso_utc(sig.updated_at),
    }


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
            scope = _resolve_frozen_scope(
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
            fetched = _fetch_bars_parallel(fetch_list, period="1y")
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


def list_formal_signals_ledger(
    *,
    classification: Optional[str] = None,
    opportunity_status: Optional[str] = None,
    market: Optional[str] = None,
    symbol: Optional[str] = None,
    before_or_on_date: Optional[str] = None,
    deployment_id: Optional[int] = None,
    actions: Optional[str] = None,
    offset: int = 0,
    limit: int = 80,
    as_of: Optional[datetime] = None,
    db: Any = None,
    preloaded_vers: Optional[Dict[int, Any]] = None,
    preloaded_deps: Optional[Dict[int, Any]] = None,
) -> Dict[str, Any]:
    """Query the single authoritative V5.3 Strategy Signal Ledger with posterior outcome stats."""
    database.ensure_engine_tables()
    owns_session = db is None
    session = database.SessionLocal() if owns_session else db
    try:
        revoke_invalid_formal_signals(
            session,
            deployment_id=int(deployment_id) if deployment_id is not None else None,
        )
        base_q = session.query(EngineFormalSignal)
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

        q = base_q
        if actions and actions.strip().upper() != "ALL":
            wanted = [a.strip().upper() for a in actions.split(",") if a.strip()]
            if wanted:
                q = q.filter(EngineFormalSignal.action.in_(wanted))
        if opportunity_status and opportunity_status.upper() != "ALL":
            if opportunity_status.upper() == "ACTIVE_OR_NEW":
                q = q.filter(EngineFormalSignal.opportunity_status.in_(("NEW", "ACTIVE")))
            else:
                q = q.filter(EngineFormalSignal.opportunity_status == opportunity_status.strip().upper())

        from sqlalchemy import func as _sa_func

        filtered_total_count = int(q.count())
        eff_offset = max(0, int(offset or 0))
        rows = (
            q.order_by(EngineFormalSignal.bar_date.desc(), EngineFormalSignal.id.desc())
            .offset(eff_offset)
            .limit(limit)
            .all()
        )
        scope_groups = (
            base_q.with_entities(
                EngineFormalSignal.market,
                EngineFormalSignal.opportunity_status,
                EngineFormalSignal.bar_date,
                EngineFormalSignal.valid_until_date,
                EngineFormalSignal.classification,
                _sa_func.count(EngineFormalSignal.id),
            )
            .group_by(
                EngineFormalSignal.market,
                EngineFormalSignal.opportunity_status,
                EngineFormalSignal.bar_date,
                EngineFormalSignal.valid_until_date,
                EngineFormalSignal.classification,
            )
            .all()
        )

        ver_ids = list({r.version_id for r in rows})
        dep_ids = list({r.deployment_id for r in rows})
        if preloaded_vers is not None:
            vers = dict(preloaded_vers)
            missing_v = [vid for vid in ver_ids if vid not in vers]
            if missing_v:
                for v in session.query(EngineStrategyVersion).filter(EngineStrategyVersion.id.in_(missing_v)).all():
                    vers[v.id] = v
        else:
            vers = (
                {v.id: v for v in session.query(EngineStrategyVersion).filter(EngineStrategyVersion.id.in_(ver_ids)).all()}
                if ver_ids
                else {}
            )
        if preloaded_deps is not None:
            deps = dict(preloaded_deps)
            missing_d = [did for did in dep_ids if did not in deps]
            if missing_d:
                for d in session.query(EngineDeployment).filter(EngineDeployment.id.in_(missing_d)).all():
                    deps[d.id] = d
        else:
            deps = (
                {d.id: d for d in session.query(EngineDeployment).filter(EngineDeployment.id.in_(dep_ids)).all()}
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
        scope_total_count = 0
        for g_market, g_status, g_bar_date, g_valid_until, g_cls, g_cnt_raw in scope_groups:
            cnt = int(g_cnt_raw or 0)
            scope_total_count += cnt
            local_today = _signal_market_date(g_market, as_of)
            status = str(g_status or "").upper()
            if status in lifecycle_counts:
                lifecycle_counts[status] += cnt
            bar_date = str(g_bar_date or "")[:10]
            try:
                valid_until = date.fromisoformat(str(g_valid_until or "")[:10])
            except (TypeError, ValueError):
                valid_until = None
            usable = status in ("NEW", "ACTIVE") and valid_until is not None and valid_until >= local_today
            if usable:
                usable_now += cnt
                if bar_date == local_today.isoformat():
                    new_today += cnt
                if g_cls == "FORMAL":
                    formal_active += cnt
                elif g_cls == "RESEARCH_OBSERVE":
                    research_active += cnt
            elif status in ("NEW", "ACTIVE") and (valid_until is None or valid_until < local_today):
                stale_active += cnt

        lifecycle_counts["EXPIRED"] += stale_active
        expiry_counts = {
            "ACTIVE_OR_NEW": formal_active + research_active,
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

        items = [serialize_formal_signal(r, vers.get(r.version_id), deps.get(r.deployment_id)) for r in rows]
        return {
            "count": len(items),
            "total_count": filtered_total_count,
            "offset": eff_offset,
            "limit": int(limit),
            "has_more": eff_offset + len(items) < filtered_total_count,
            "scope_total_count": int(scope_total_count),
            "formal_active_count": int(formal_active),
            "research_active_count": int(research_active),
            "today_new_count": int(new_today),
            "valid_now_count": int(usable_now),
            "expired_count": int(expiry_counts["EXPIRED"]),
            "lifecycle_counts": expiry_counts,
            "status_counts": lifecycle_counts,
            "stale_active_reclassified_expired": int(stale_active),
            "as_of": (as_of or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(),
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
        if owns_session:
            session.close()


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
        scope = _resolve_frozen_scope(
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
