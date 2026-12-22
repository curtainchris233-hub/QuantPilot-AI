"""Risk policy updates and kill switch handling."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from models.trading import BrokerAccount, ExecutionOrder
from observability.telemetry import (
    emit_structured_event,
    get_correlation_context,
    metrics_registry,
    resolve_trace_id,
)
from security.local_auth import enforce_local_paper_kill_switch_payload, is_local_research_mode
from trading.risk_guard import HARD_LIMIT_BOUNDS, LIVE_UNLOCK_PHRASE, VALID_EXECUTION_MODES

from . import _service, common, serialization
from .common import SessionLocal, _iso_utc, _utcnow_naive, ensure_trading_tables, logger
from .fills import _apply_order_fill_delta_to_strategy_position
from .venue import _is_unknown_outcome_exception


def get_risk_policy() -> Dict[str, Any]:
    ensure_trading_tables()
    db = SessionLocal()
    try:
        _, policy = _service(common)._ensure_defaults(db)
        return _service(serialization)._serialize_policy(policy)
    finally:
        db.close()


def update_risk_policy(payload: Dict[str, Any]) -> Dict[str, Any]:
    ensure_trading_tables()
    db = SessionLocal()
    try:
        _, policy = _service(common)._ensure_defaults(db)

        if "execution_mode" in payload and payload["execution_mode"] is not None:
            mode = str(payload["execution_mode"]).strip().upper()
            if mode not in VALID_EXECUTION_MODES:
                raise ValueError(f"execution_mode 必须为 {', '.join(VALID_EXECUTION_MODES)} 之一。")
            if mode == "LIVE_AUTO" and policy.live_unlocked_at is None:
                raise ValueError("切换至全自动实盘模式（LIVE_AUTO）前，必须先通过实盘确认短语完成显式解锁。")
            policy.execution_mode = mode

        for field_name, (lo, hi) in HARD_LIMIT_BOUNDS.items():
            if field_name in payload and payload[field_name] is not None:
                raw_val = payload[field_name]
                val = int(raw_val) if field_name in ("max_daily_orders", "pending_order_ttl_minutes") else float(raw_val)
                if not (lo <= val <= hi):
                    raise ValueError(f"{field_name} 超出安全硬范围 [{lo}, {hi}]。")
                setattr(policy, field_name, val)

        if float(policy.halve_drawdown_pct) >= float(policy.max_total_drawdown_pct):
            raise ValueError("回撤自动半仓线（halve_drawdown_pct）必须严格小于总回撤熔断线（max_total_drawdown_pct）。")

        if "require_stop_loss" in payload and payload["require_stop_loss"] is not None:
            policy.require_stop_loss = bool(payload["require_stop_loss"])

        if "symbol_whitelist" in payload and payload["symbol_whitelist"] is not None:
            wl = payload["symbol_whitelist"]
            if isinstance(wl, str):
                items = [x.strip().upper() for x in wl.replace("，", ",").split(",") if x.strip()]
            elif isinstance(wl, list):
                items = [str(x).strip().upper() for x in wl if str(x).strip()]
            else:
                raise ValueError("symbol_whitelist 必须为代码数组或逗号分隔字符串。")
            policy.symbol_whitelist_json = json.dumps(list(dict.fromkeys(items)), ensure_ascii=False)

        db.commit()
        db.refresh(policy)
        return _service(serialization)._serialize_policy(policy)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def unlock_live_auto(confirmation_phrase: str) -> Dict[str, Any]:
    ensure_trading_tables()
    cleaned = (confirmation_phrase or "").strip().upper()
    if cleaned != LIVE_UNLOCK_PHRASE:
        raise ValueError(f"确认短语不匹配，请精确输入：{LIVE_UNLOCK_PHRASE}")
    db = SessionLocal()
    try:
        _, policy = _service(common)._ensure_defaults(db)
        policy.live_unlocked_at = _utcnow_naive()
        policy.execution_mode = "LIVE_AUTO"
        db.commit()
        db.refresh(policy)
        return _service(serialization)._serialize_policy(policy)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def set_kill_switch(
    *,
    active: bool,
    reason: str = "",
    cancel_open_orders: bool = True,
    local_paper_only: bool = False,
    scope_payload: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    ensure_trading_tables()
    effective_local_paper_only = bool(local_paper_only or is_local_research_mode())
    db = SessionLocal()
    cancelled_count = 0
    cancelled_order_ids: List[int] = []
    cancel_pending_ids: List[int] = []
    unknown_frozen_ids: List[int] = []
    try:
        if effective_local_paper_only:
            target_acct = None
            raw_acct_id = (scope_payload or {}).get("account_id") if isinstance(scope_payload, dict) else None
            if raw_acct_id is not None:
                try:
                    target_acct = db.query(BrokerAccount).filter_by(id=int(raw_acct_id)).first()
                except (TypeError, ValueError):
                    target_acct = None
            enforce_local_paper_kill_switch_payload(scope_payload, account=target_acct)

        _, policy = _service(common)._ensure_defaults(db)
        policy.kill_switch_active = bool(active)
        if active:
            default_reason = (
                "用户手动触发本地模拟盘急停（local_paper Kill-Switch）"
                if effective_local_paper_only
                else "用户手动触发一键急停（Kill-Switch）"
            )
            policy.kill_switch_reason = (reason or default_reason)[:250]
            policy.kill_switch_triggered_at = _utcnow_naive()
            if not effective_local_paper_only:
                policy.live_unlocked_at = None
                # Also downgrade LIVE_AUTO -> SEMI_AUTO immediately for safety
                if policy.execution_mode == "LIVE_AUTO":
                    policy.execution_mode = "SEMI_AUTO"

            unknown_q = db.query(ExecutionOrder).filter(ExecutionOrder.status == "UNKNOWN_OUTCOME")
            if effective_local_paper_only:
                unknown_q = unknown_q.filter(
                    ExecutionOrder.broker == "local_paper",
                    ExecutionOrder.environment == "PAPER",
                )
            unknown_frozen_ids = [r.id for r in unknown_q.all()]
            if cancel_open_orders:
                pending_q = db.query(ExecutionOrder).filter(
                    ExecutionOrder.status.in_(["PENDING_CONFIRM", "SUBMITTED", "PARTIALLY_FILLED"])
                )
                if effective_local_paper_only:
                    pending_q = pending_q.filter(
                        ExecutionOrder.broker == "local_paper",
                        ExecutionOrder.environment == "PAPER",
                    )
                pending = pending_q.all()
                for ord_row in pending:
                    final_status = "CANCELLED"
                    if ord_row.status in ("SUBMITTED", "PARTIALLY_FILLED") and ord_row.broker_order_id:
                        acct = db.query(BrokerAccount).filter_by(id=ord_row.account_id).first()
                        if acct is not None:
                            if effective_local_paper_only and (
                                str(acct.broker or "").lower() != "local_paper"
                                or str(acct.environment or "").upper() != "PAPER"
                            ):
                                continue
                            try:
                                adapter = _service(common)._build_adapter(acct)
                                cancel_res = adapter.cancel_order(ord_row.broker_order_id, symbol=ord_row.symbol)
                                if isinstance(cancel_res, dict) and (
                                    str(cancel_res.get("state") or "").lower() in ("cancelling", "canceling", "cancel_pending")
                                    or cancel_res.get("cancel_pending") is True
                                ):
                                    final_status = "CANCEL_PENDING"
                            except Exception as exc:
                                logger.warning("Kill-switch remote cancel failed for %s: %s", ord_row.id, exc)
                                if _is_unknown_outcome_exception(exc):
                                    final_status = "CANCEL_PENDING"
                                elif "already filled" in str(exc).lower():
                                    final_status = "FILLED"
                    _apply_order_fill_delta_to_strategy_position(db, ord_row)
                    ord_row.status = final_status
                    if final_status == "CANCELLED":
                        ord_row.reject_reason = f"Kill-Switch 急停自动撤单：{policy.kill_switch_reason}"
                        cancelled_count += 1
                        cancelled_order_ids.append(ord_row.id)
                    elif final_status == "CANCEL_PENDING":
                        ord_row.reject_reason = f"Kill-Switch 撤单挂起（CANCEL_PENDING）：{policy.kill_switch_reason}"
                        cancel_pending_ids.append(ord_row.id)
        else:
            policy.kill_switch_reason = None
            policy.kill_switch_triggered_at = None

        db.commit()
        db.refresh(policy)

        corr = get_correlation_context()
        metrics_registry.increment(
            "trading",
            "oms_kill_switch_trips_total",
            1.0,
            labels={"status": "activated" if active else "deactivated"},
        )
        emit_structured_event(
            "trading",
            "kill_switch_state_changed",
            level="WARNING" if active else "INFO",
            fields={
                "active": bool(active),
                "local_paper_only": effective_local_paper_only,
                "cancelled_orders": cancelled_count,
                "cancel_pending_orders": len(cancel_pending_ids),
                "unknown_frozen_orders": len(unknown_frozen_ids),
                "liquidates_existing_positions": False,
            },
        )

        halted_bots = 0
        if active and not effective_local_paper_only:
            try:
                from trading.bot_runner import halt_all_running_bots

                halted_bots = halt_all_running_bots(policy.kill_switch_reason or "全局 Kill-Switch 急停")
            except Exception:
                pass
            try:
                from sentinel.notify import dispatch_unified_notification

                dispatch_unified_notification(
                    event_category="KILL_SWITCH",
                    level="L1",
                    symbol="RISK",
                    title="全局 Kill-Switch 急停已触发",
                    text_body=f"原因：{policy.kill_switch_reason}；已撤销/中止 {cancelled_count} 笔挂单，暂停 {halted_bots} 个自动机器人。",
                    channels=["email", "pushplus", "telegram", "bark", "discord"],
                )
            except Exception:
                pass
            try:
                from trend.monitor import dispatch_webhook_message, get_webhook_settings_public

                wh = get_webhook_settings_public()
                if wh.get("enabled") and wh.get("configured"):
                    dispatch_webhook_message(
                        title="全局 Kill-Switch 急停已触发",
                        summary=f"原因：{policy.kill_switch_reason}；已撤销/中止 {cancelled_count} 笔挂单，暂停 {halted_bots} 个自动机器人。",
                        symbol="RISK",
                        change_type="KILL_SWITCH",
                    )
            except Exception:
                pass

        scope_note = (
            "本地研究模式下急停仅作用于本地模拟盘（local_paper）：冻结模拟盘新开仓并撤销模拟盘在途/待确认挂单，不触碰真实券商账户或云端机器人。"
            if effective_local_paper_only
            else (
                "急停立即冻结一切新开仓、撤销未成交与部分成交挂单、暂停全部运行中机器人并重锁 LIVE_AUTO；"
                "为避免恐慌性市价冲击，不会在未经人工确认下强平已有现货持仓。"
            )
        )
        return {
            "policy": _service(serialization)._serialize_policy(policy),
            "cancelled_orders": cancelled_count,
            "halted_bots": halted_bots,
            "audit": {
                "active": bool(active),
                "local_paper_only": effective_local_paper_only,
                "reason": policy.kill_switch_reason,
                "triggered_at": _iso_utc(policy.kill_switch_triggered_at),
                "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
                "trace_id": corr.get("trace_id") or resolve_trace_id(None),
                "request_id": corr.get("request_id"),
                "cancelled_order_ids": cancelled_order_ids,
                "cancel_pending_order_ids": cancel_pending_ids,
                "unknown_frozen_order_ids": unknown_frozen_ids,
            },
            "scope": {
                "local_paper_only": effective_local_paper_only,
                "blocks_new_entries": bool(active),
                "cancels_open_and_partial_orders": bool(active and cancel_open_orders),
                "halts_running_bots": bool(active and not effective_local_paper_only),
                "relocks_live_auto": bool(active and not effective_local_paper_only),
                "liquidates_existing_positions": False,
                "summary_zh": scope_note,
                "scope_note_zh": scope_note,
            },
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
