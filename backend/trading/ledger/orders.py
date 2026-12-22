"""Order intent submission, risk checks and pending order confirmation."""

from __future__ import annotations

import json
import uuid
from datetime import timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import text as sa_text
from sqlalchemy.exc import IntegrityError

from data_gateway.symbols import resolve_symbol_identity
from models.trading import BrokerAccount, ExecutionOrder
from observability.telemetry import metrics_registry
from security.local_auth import (
    QuantPilotHttpError,
    enforce_local_paper_account_scope,
    enforce_local_paper_order_scope,
    is_local_research_mode,
)
from trading.brokers.base import OrderRequest
from trading.quantizer import quantize_order_quantity
from trading.risk_guard import RiskGuard

from . import _service, common, pricing, serialization
from .common import SessionLocal, _parse_json, _utcnow_naive, ensure_trading_tables
from .execution import _execute_order_row
from .leases import _client_order_id_lock
from .pricing import REFERENCE_PRICE_MAX_DEVIATION_RATIO, _resolve_authoritative_market_price
from .serialization import _serialize_order
from .venue import _find_frozen_unknown_orders


def submit_order_intent(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Validate, risk-check, and route a trade order intent according to the 3-tier safety policy."""
    client_order_id = str(payload.get("client_order_id") or f"QP-{uuid.uuid4().hex[:14].upper()}").strip()[:96]
    with _client_order_id_lock(client_order_id):
        return _submit_order_intent_impl(payload, client_order_id)


def _submit_order_intent_impl(payload: Dict[str, Any], client_order_id: str) -> Dict[str, Any]:
    ensure_trading_tables()
    raw_sym = str(payload.get("symbol") or "").strip().upper()
    if not raw_sym:
        raise ValueError("缺少交易标的代码（symbol）。")
    ident = resolve_symbol_identity(raw_sym)
    canonical = ident["canonical"]
    market = ident["market"]
    currency = str(payload.get("currency") or ident["currency"]).upper()

    side = str(payload.get("side") or "BUY").strip().upper()
    if side not in ("BUY", "SELL"):
        raise ValueError("交易方向必须为 BUY 或 SELL。")

    order_type = str(payload.get("order_type") or "LIMIT").strip().upper()
    if order_type not in ("LIMIT", "MARKET"):
        raise ValueError("委托类型必须为 LIMIT 或 MARKET。")

    try:
        quantity = float(payload.get("quantity"))
    except (TypeError, ValueError) as exc:
        raise ValueError("quantity 必须为有效数字。") from exc

    limit_price_raw = payload.get("limit_price")
    limit_price = float(limit_price_raw) if limit_price_raw not in (None, "") else None
    if limit_price is not None and limit_price <= 0:
        raise ValueError("限价必须大于 0；当前价格不可用，未创建或发送任何委托。")
    if order_type == "LIMIT" and limit_price is None:
        raise ValueError("限价单必须指定大于 0 的限价（limit_price）；当前价格不可用，未创建或发送任何委托。")

    ref_price_raw = payload.get("reference_price")
    client_ref_price: Optional[float] = None
    if ref_price_raw not in (None, ""):
        try:
            client_ref_price = float(ref_price_raw)
        except (TypeError, ValueError) as exc:
            raise ValueError("reference_price 必须为有效数字。") from exc
        if client_ref_price <= 0:
            raise ValueError("reference_price 必须大于 0。")

    sl_raw = payload.get("stop_loss_price")
    stop_loss = float(sl_raw) if sl_raw not in (None, "") else None
    tp_raw = payload.get("take_profit_price")
    take_profit = float(tp_raw) if tp_raw not in (None, "") else None

    source = str(payload.get("source") or "MANUAL").strip().upper()[:32]
    strategy_id = str(payload.get("strategy_id") or "").strip()[:64] or None
    ver_id_raw = payload.get("strategy_version_id")
    strategy_version_id = int(ver_id_raw) if ver_id_raw not in (None, "") else None
    appr_id_raw = payload.get("approval_id")
    approval_id = int(appr_id_raw) if appr_id_raw not in (None, "") else None
    bot_id_raw = payload.get("bot_id")
    bot_id = int(bot_id_raw) if bot_id_raw not in (None, "") else None
    close_reason = str(payload.get("close_reason") or "").strip().upper()[:48] or None
    note = str(payload.get("note") or "").strip()[:250] or None

    veto_result = payload.get("veto_result") if isinstance(payload.get("veto_result"), dict) else None
    laws_result = payload.get("laws_result") if isinstance(payload.get("laws_result"), dict) else None
    entry_snapshot = payload.get("entry_snapshot") if isinstance(payload.get("entry_snapshot"), dict) else None
    force_human_confirm = bool(payload.get("force_human_confirm", False)) or bool(
        veto_result and veto_result.get("force_human_confirm")
    )

    if is_local_research_mode():
        raw_req_broker = str(payload.get("broker") or "").strip().lower()
        raw_req_env = str(payload.get("environment") or "").strip().upper()
        if (raw_req_broker and raw_req_broker != "local_paper") or (raw_req_env and raw_req_env != "PAPER"):
            raise QuantPilotHttpError(
                status_code=403,
                code="LOCAL_ADMIN_FORBIDDEN",
                detail="LOCAL_ADMIN_FORBIDDEN",
            )

    db = SessionLocal()
    try:
        default_acct, policy = _service(common)._ensure_defaults(db)

        account_id = payload.get("account_id")
        if account_id is not None:
            acct = db.query(BrokerAccount).filter_by(id=int(account_id)).first()
            if acct is None:
                raise LookupError("指定的交易账户不存在。")
        else:
            acct = default_acct

        enforce_local_paper_account_scope(acct)

        # Idempotency check (after validating target account scope so forbidden accounts never leak/replay)
        existing = db.query(ExecutionOrder).filter_by(client_order_id=client_order_id).first()
        if existing is not None:
            enforce_local_paper_order_scope(existing, acct)
            return {
                "duplicate": True,
                "order": _serialize_order(existing),
                "risk_evaluation": _parse_json(existing.risk_check_json, None),
                "laws_evaluation": _parse_json(getattr(existing, "laws_json", None), None),
            }

        # Authoritative server-side market reference price (never trusts client reference_price or limit_price)
        ref_price = _resolve_authoritative_market_price(canonical)
        if client_ref_price is not None:
            deviation_ratio = abs(client_ref_price - ref_price) / ref_price
            if deviation_ratio > REFERENCE_PRICE_MAX_DEVIATION_RATIO:
                raise QuantPilotHttpError(
                    status_code=400,
                    code="REFERENCE_PRICE_DEVIATION_EXCEEDED",
                    detail=(
                        f"客户端参考价 {client_ref_price:.4f} 与服务端权威行情价 {ref_price:.4f} "
                        f"偏差 {deviation_ratio * 100:.2f}% 超过 {REFERENCE_PRICE_MAX_DEVIATION_RATIO * 100:.0f}% 阈值，已拒绝委托。"
                    ),
                )

        if laws_result is None and bool(payload.get("enforce_trade_laws")) and side == "BUY":
            from trading.trade_laws import evaluate_symbol_trade_laws

            laws_result = evaluate_symbol_trade_laws(
                {
                    **payload,
                    "symbol": canonical,
                    "side": side,
                    "entry_price": limit_price or ref_price,
                    "stop_loss_price": stop_loss,
                    "take_profit_price": take_profit,
                    "quantity": quantity,
                }
            )

        orig_quantity = quantity
        veto_mult = 0.5 if (veto_result and veto_result.get("decision") == "REDUCE_HALF" and side == "BUY") else 1.0
        laws_mult = 1.0
        if laws_result and laws_result.get("verdict") == "GO_SMALLER" and side == "BUY":
            try:
                lm = float(laws_result.get("size_factor") or 1.0)
                if 0.0 < lm < 1.0:
                    laws_mult = lm
            except (TypeError, ValueError):
                laws_mult = 0.5

        pre_mult = min(veto_mult, laws_mult)
        if pre_mult < 1.0 and side == "BUY":
            if market == "crypto":
                quantity = max(0.0001, round(orig_quantity * pre_mult, 6))
            elif orig_quantity >= 2:
                scaled_pre = quantize_order_quantity(orig_quantity * pre_mult, market, side)
                quantity = scaled_pre if scaled_pre > 0 else max(1.0, float(int(orig_quantity * pre_mult)) or 1.0)
            tags: List[str] = []
            if veto_mult < 1.0:
                tags.append("[AI Veto 半仓保护]")
            if laws_mult < 1.0:
                tags.append(f"[法则缩仓 {laws_mult:.2f}x]")
            tag_str = " ".join(tags)
            note = f"{tag_str} {note}"[:250] if note else tag_str

        # M4 Freeze-on-Unknown Guard (HZ-08 / T01 / F22): block duplicate submissions while any
        # UNKNOWN_OUTCOME order exists for (account_id, symbol) until reconciled against venue!
        frozen_unknown = _find_frozen_unknown_orders(db, acct.id, canonical)
        if frozen_unknown:
            frozen_ids = [o.id for o in frozen_unknown]
            freeze_msg = (
                f"UNKNOWN_OUTCOME_FREEZE: 账户 {acct.name} 标的 {canonical} 存在未核实的超时冻结委托"
                f"（order_ids={frozen_ids}），已禁止重复提交，请先执行账户对账（reconcile）按 client_order_id 查证。"
            )[:300]
            freeze_eval = {
                "allowed": False,
                "code": "UNKNOWN_OUTCOME_FREEZE",
                "summary": freeze_msg,
                "frozen_order_ids": frozen_ids,
            }
            frozen_blocked = ExecutionOrder(
                client_order_id=client_order_id,
                account_id=acct.id,
                broker=acct.broker,
                environment=acct.environment,
                strategy_id=strategy_id,
                strategy_version_id=strategy_version_id,
                approval_id=approval_id,
                bot_id=bot_id,
                source=source,
                symbol=canonical,
                market=market,
                side=side,
                order_type=order_type,
                quantity=quantity,
                limit_price=limit_price,
                reference_price=ref_price,
                stop_loss_price=stop_loss,
                take_profit_price=take_profit,
                currency=currency,
                status="RISK_REJECTED",
                reject_reason=freeze_msg,
                close_reason=close_reason,
                risk_check_json=json.dumps(freeze_eval, ensure_ascii=False),
                veto_json=json.dumps(veto_result, ensure_ascii=False) if veto_result else None,
                laws_json=json.dumps(laws_result, ensure_ascii=False) if laws_result else None,
                entry_snapshot_json=json.dumps(entry_snapshot, ensure_ascii=False) if entry_snapshot else None,
                note=note,
            )
            db.add(frozen_blocked)
            db.commit()
            db.refresh(frozen_blocked)
            metrics_registry.increment(
                "trading",
                "oms_unknown_outcome_freeze_blocks_total",
                1.0,
                labels={"broker": acct.broker, "environment": acct.environment},
            )
            return {
                "duplicate": False,
                "frozen_by_unknown_outcome": True,
                "order": _serialize_order(frozen_blocked),
                "risk_evaluation": freeze_eval,
                "veto_evaluation": veto_result,
                "laws_evaluation": laws_result,
            }

        # M4 Non-bypassable Per-Strategy Independent Live Approval Gate on LIVE opening strategy orders
        if (
            str(acct.environment or "").upper() == "LIVE"
            and side == "BUY"
            and (strategy_id is not None or strategy_version_id is not None or approval_id is not None or source == "BOT")
        ):
            from strategy_lab.registry import verify_strategy_live_approval

            try:
                appr_meta = verify_strategy_live_approval(
                    db,
                    account_id=int(acct.id),
                    account_environment=acct.environment,
                    strategy_id=strategy_id,
                    strategy_version_id=strategy_version_id,
                    approval_id=approval_id,
                    symbol=canonical,
                    order_notional=float(quantity) * float(limit_price or ref_price or 0.0),
                )
                if appr_meta:
                    approval_id = int(appr_meta["id"])
                    strategy_version_id = int(appr_meta["strategy_version_id"])
            except ValueError as exc:
                appr_reason = str(exc)[:300]
                appr_blocked = ExecutionOrder(
                    client_order_id=client_order_id,
                    account_id=acct.id,
                    broker=acct.broker,
                    environment=acct.environment,
                    strategy_id=strategy_id,
                    strategy_version_id=strategy_version_id,
                    approval_id=approval_id,
                    bot_id=bot_id,
                    source=source,
                    symbol=canonical,
                    market=market,
                    side=side,
                    order_type=order_type,
                    quantity=quantity,
                    limit_price=limit_price,
                    reference_price=ref_price,
                    stop_loss_price=stop_loss,
                    take_profit_price=take_profit,
                    currency=currency,
                    status="RISK_REJECTED",
                    reject_reason=appr_reason,
                    close_reason=close_reason,
                    risk_check_json=json.dumps({"allowed": False, "summary": appr_reason, "code": "STRATEGY_APPROVAL_REQUIRED"}, ensure_ascii=False),
                    veto_json=json.dumps(veto_result, ensure_ascii=False) if veto_result else None,
                    laws_json=json.dumps(laws_result, ensure_ascii=False) if laws_result else None,
                    entry_snapshot_json=json.dumps(entry_snapshot, ensure_ascii=False) if entry_snapshot else None,
                    note=note,
                )
                db.add(appr_blocked)
                db.commit()
                db.refresh(appr_blocked)
                return {
                    "duplicate": False,
                    "order": _serialize_order(appr_blocked),
                    "risk_evaluation": {"allowed": False, "summary": appr_reason, "code": "STRATEGY_APPROVAL_REQUIRED"},
                    "veto_evaluation": veto_result,
                    "laws_evaluation": laws_result,
                }

        # Record & halt immediately if AI Black-Swan Veto explicitly blocked the entry
        if veto_result and veto_result.get("decision") == "VETO_BLOCK" and side == "BUY":
            veto_reason = str(veto_result.get("reason") or "AI 黑天鹅 Veto 拦截开仓")[:300]
            blocked_row = ExecutionOrder(
                client_order_id=client_order_id,
                account_id=acct.id,
                broker=acct.broker,
                environment=acct.environment,
                strategy_id=strategy_id,
                strategy_version_id=strategy_version_id,
                approval_id=approval_id,
                bot_id=bot_id,
                source=source,
                symbol=canonical,
                market=market,
                side=side,
                order_type=order_type,
                quantity=quantity,
                limit_price=limit_price,
                reference_price=ref_price,
                stop_loss_price=stop_loss,
                take_profit_price=take_profit,
                currency=currency,
                status="VETO_BLOCKED",
                reject_reason=veto_reason,
                close_reason=close_reason,
                veto_json=json.dumps(veto_result, ensure_ascii=False),
                laws_json=json.dumps(laws_result, ensure_ascii=False) if laws_result else None,
                entry_snapshot_json=json.dumps(entry_snapshot, ensure_ascii=False) if entry_snapshot else None,
                note=note,
            )
            db.add(blocked_row)
            db.commit()
            db.refresh(blocked_row)
            return {
                "duplicate": False,
                "order": _serialize_order(blocked_row),
                "risk_evaluation": None,
                "veto_evaluation": veto_result,
                "laws_evaluation": laws_result,
            }

        # Record & halt immediately if Post-LLM Trading Laws returned NO_GO
        if laws_result and laws_result.get("verdict") == "NO_GO" and side == "BUY":
            laws_reason = str(laws_result.get("summary") or "交易台确定性法则否决开仓")[:300]
            laws_blocked_row = ExecutionOrder(
                client_order_id=client_order_id,
                account_id=acct.id,
                broker=acct.broker,
                environment=acct.environment,
                strategy_id=strategy_id,
                strategy_version_id=strategy_version_id,
                approval_id=approval_id,
                bot_id=bot_id,
                source=source,
                symbol=canonical,
                market=market,
                side=side,
                order_type=order_type,
                quantity=quantity,
                limit_price=limit_price,
                reference_price=ref_price,
                stop_loss_price=stop_loss,
                take_profit_price=take_profit,
                currency=currency,
                status="LAWS_BLOCKED",
                reject_reason=laws_reason,
                close_reason=close_reason,
                veto_json=json.dumps(veto_result, ensure_ascii=False) if veto_result else None,
                laws_json=json.dumps(laws_result, ensure_ascii=False),
                entry_snapshot_json=json.dumps(entry_snapshot, ensure_ascii=False) if entry_snapshot else None,
                note=note,
            )
            db.add(laws_blocked_row)
            db.commit()
            db.refresh(laws_blocked_row)
            return {
                "duplicate": False,
                "order": _serialize_order(laws_blocked_row),
                "risk_evaluation": None,
                "veto_evaluation": veto_result,
                "laws_evaluation": laws_result,
            }

        # V5.3 / Phase 4 Per-Strategy Position Ownership Hard Guard:
        # Prevent Strategy A from selling manual core holdings ("manual") or Strategy B's shares!
        if side == "SELL" and strategy_id and str(strategy_id).strip().lower() != "manual":
            from engine.deployments.ownership_and_audit import check_strategy_sell_ownership

            ownership_block = check_strategy_sell_ownership(
                db,
                account_id=acct.id,
                strategy_id=strategy_id,
                strategy_version_id=strategy_version_id,
                symbol=canonical,
                sell_qty=float(quantity),
            )
            if ownership_block is not None:
                own_reason = str(ownership_block["summary"])[:300]
                own_blocked_row = ExecutionOrder(
                    client_order_id=client_order_id,
                    account_id=acct.id,
                    broker=acct.broker,
                    environment=acct.environment,
                    strategy_id=strategy_id,
                    strategy_version_id=strategy_version_id,
                    approval_id=approval_id,
                    bot_id=bot_id,
                    source=source,
                    symbol=canonical,
                    market=market,
                    side=side,
                    order_type=order_type,
                    quantity=quantity,
                    limit_price=limit_price,
                    reference_price=ref_price,
                    stop_loss_price=stop_loss,
                    take_profit_price=take_profit,
                    currency=currency,
                    status="RISK_REJECTED",
                    reject_reason=own_reason,
                    close_reason=close_reason,
                    risk_check_json=json.dumps(ownership_block, ensure_ascii=False),
                    veto_json=json.dumps(veto_result, ensure_ascii=False) if veto_result else None,
                    laws_json=json.dumps(laws_result, ensure_ascii=False) if laws_result else None,
                    entry_snapshot_json=json.dumps(entry_snapshot, ensure_ascii=False) if entry_snapshot else None,
                    note=note,
                )
                db.add(own_blocked_row)
                db.commit()
                db.refresh(own_blocked_row)
                return {
                    "duplicate": False,
                    "order": _serialize_order(own_blocked_row),
                    "risk_evaluation": ownership_block,
                    "veto_evaluation": veto_result,
                    "laws_evaluation": laws_result,
                }

        req = OrderRequest(
            client_order_id=client_order_id,
            symbol=canonical,
            market=market,
            side=side,
            order_type=order_type,
            quantity=quantity,
            reference_price=ref_price,
            limit_price=limit_price,
            stop_loss_price=stop_loss,
            take_profit_price=take_profit,
            currency=currency,
            note=note or "",
        )

        ctx = _service(pricing)._load_account_risk_context(db, acct, canonical)
        policy_dict = _service(serialization)._serialize_policy(policy)
        is_closing_request = side == "SELL" and ctx["existing_qty"] >= max(0.0, quantity - 1e-9)
        avg_daily_volume = None if is_closing_request else _service(pricing)._estimate_20d_adv(canonical)
        risk_eval = RiskGuard.evaluate(
            order_req=req,
            account_broker=acct.broker,
            account_environment=acct.environment,
            account_access_mode=acct.access_mode,
            policy=policy_dict,
            current_equity=ctx["current_equity"],
            existing_symbol_qty=ctx["existing_qty"],
            existing_symbol_value=ctx["existing_val"],
            total_holdings_value=ctx["total_holdings_value"],
            avg_daily_volume=avg_daily_volume,
            require_liquidity_data=True,
            same_day_bought_qty=ctx["same_day_bought_qty"],
            day_start_equity=ctx["day_start_equity"],
            peak_equity=ctx["peak_equity"],
            today_order_count=ctx["today_order_count"],
            already_confirmed=False,
            held_symbols=ctx["held_symbols"],
            prices_unreliable=bool(ctx.get("equity_unreliable")),
        )

        # Apply non-redistributing graduated drawdown halving (non-compounding with prior 0.5x cut)
        eff_total_mult = min(pre_mult, float(risk_eval.size_multiplier))
        if risk_eval.allowed and eff_total_mult < pre_mult - 1e-6 and side == "BUY":
            scaled_qty = quantize_order_quantity(orig_quantity * eff_total_mult, market, side)
            if scaled_qty > 0:
                quantity = scaled_qty
                req.quantity = scaled_qty
                tag = f"[分级回撤减半 {risk_eval.size_multiplier:g}x]"
                note = f"{tag} {note}"[:250] if note else tag
                req.note = note

        # Auto-trip global Kill-Switch if total drawdown breached
        if risk_eval.auto_trigger_kill_switch:
            policy.kill_switch_active = True
            policy.kill_switch_reason = (risk_eval.kill_switch_reason or "总回撤自动熔断")[:250]
            policy.kill_switch_triggered_at = _utcnow_naive()
            policy.live_unlocked_at = None
            if policy.execution_mode == "LIVE_AUTO":
                policy.execution_mode = "SEMI_AUTO"

        force_all_sides = bool(payload.get("force_human_confirm_all_sides")) or source == "TRADINGVIEW_WEBHOOK"
        needs_human = bool(
            risk_eval.requires_human_confirmation
            or force_all_sides
            or (force_human_confirm and side == "BUY")
        )
        row_status = (
            "RISK_REJECTED"
            if not risk_eval.allowed
            else ("PENDING_CONFIRM" if needs_human else "SUBMITTED")
        )

        from services.fx_rates import serialize_fx_rates_anchor

        order_row = ExecutionOrder(
            client_order_id=client_order_id,
            account_id=acct.id,
            broker=acct.broker,
            environment=acct.environment,
            strategy_id=strategy_id,
            strategy_version_id=strategy_version_id,
            approval_id=approval_id,
            bot_id=bot_id,
            source=source,
            symbol=canonical,
            market=market,
            side=side,
            order_type=order_type,
            quantity=quantity,
            limit_price=limit_price,
            reference_price=ref_price,
            stop_loss_price=stop_loss,
            take_profit_price=take_profit,
            currency=currency,
            status=row_status,
            reject_reason=None if risk_eval.allowed else risk_eval.summary[:300],
            close_reason=close_reason,
            risk_check_json=json.dumps(risk_eval.to_dict(), ensure_ascii=False),
            veto_json=json.dumps(veto_result, ensure_ascii=False) if veto_result else None,
            laws_json=json.dumps(laws_result, ensure_ascii=False) if laws_result else None,
            entry_snapshot_json=json.dumps(entry_snapshot, ensure_ascii=False) if entry_snapshot else None,
            fx_rates_json=serialize_fx_rates_anchor(),
            note=note,
        )
        db.add(order_row)
        db.commit()
        db.refresh(order_row)

        if not risk_eval.allowed:
            return {
                "duplicate": False,
                "order": _serialize_order(order_row),
                "risk_evaluation": risk_eval.to_dict(),
                "veto_evaluation": veto_result,
                "laws_evaluation": laws_result,
            }

        # Record GO / GO_SMALLER desk calls with p_win + stop + T1 into signal_ledger for Brier self-scoring
        if laws_result and side == "BUY" and laws_result.get("verdict") in ("GO", "GO_SMALLER"):
            try:
                from services.signal_ledger import record_signal_event

                p_cal = (laws_result.get("numbers") or {}).get("p_win_calibrated")
                if p_cal and stop_loss and take_profit:
                    record_signal_event(
                        dedupe_key=f"desk:{client_order_id}",
                        source="DESK_LAWS",
                        signal_type=f"DESK_{laws_result['verdict']}",
                        direction="LONG",
                        symbol=canonical,
                        market=market,
                        title=f"{canonical} 交易台法则放行 ({laws_result['verdict']})",
                        entry_price=float(limit_price or ref_price),
                        p_pred=float(p_cal),
                        stop_loss_price=float(stop_loss),
                        target_1_price=float(take_profit),
                    )
            except Exception:
                pass

        if needs_human:
            if source == "BOT":
                summary_txt = (
                    f"机器人 {strategy_id or ''} 触发 {side} {quantity} {canonical} @ {ref_price:.2f}，"
                    f"止损 {stop_loss or '—'} / 止盈 {take_profit or '—'}，请前往 /trading 审批执行。"
                )
                try:
                    from sentinel.notify import dispatch_unified_notification

                    dispatch_unified_notification(
                        event_category="PENDING_CONFIRM",
                        level="L2",
                        symbol=canonical,
                        title=f"待人工确认委托：{side} {canonical}",
                        text_body=summary_txt,
                        dedupe_base=f"PENDING_CONFIRM:{order_row.client_order_id}",
                        channels=["email", "pushplus", "telegram", "bark", "discord"],
                    )
                except Exception:
                    pass
                try:
                    from trend.monitor import dispatch_webhook_message, get_webhook_settings_public

                    wh = get_webhook_settings_public()
                    if wh.get("enabled") and wh.get("configured"):
                        dispatch_webhook_message(
                            title=f"待人工确认委托：{side} {canonical}",
                            summary=summary_txt,
                            symbol=canonical,
                            change_type="PENDING_CONFIRM",
                        )
                except Exception:
                    pass
            return {
                "duplicate": False,
                "order": _serialize_order(order_row),
                "risk_evaluation": risk_eval.to_dict(),
                "veto_evaluation": veto_result,
                "laws_evaluation": laws_result,
            }

        # Direct dispatch to broker adapter
        res = _execute_order_row(db, order_row, acct, req, risk_eval.to_dict())
        res["veto_evaluation"] = veto_result
        res["laws_evaluation"] = laws_result
        return res
    except IntegrityError:
        db.rollback()
        existing_race = db.query(ExecutionOrder).filter_by(client_order_id=client_order_id).first()
        if existing_race is not None:
            enforce_local_paper_order_scope(existing_race)
            return {
                "duplicate": True,
                "order": _serialize_order(existing_race),
                "risk_evaluation": _parse_json(existing_race.risk_check_json, None),
                "laws_evaluation": _parse_json(getattr(existing_race, "laws_json", None), None),
            }
        raise
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def confirm_pending_order(order_id: int) -> Dict[str, Any]:
    """Human confirmation of a `PENDING_CONFIRM` order with atomic SQL CAS, idempotent replay, freeze check & M4 approval recheck."""
    ensure_trading_tables()
    db = SessionLocal()
    try:
        _, policy = _service(common)._ensure_defaults(db)
        order_row = db.query(ExecutionOrder).filter_by(id=order_id).first()
        if order_row is None:
            raise LookupError("委托单不存在。")
        acct_for_scope = db.query(BrokerAccount).filter_by(id=order_row.account_id).first()
        enforce_local_paper_order_scope(order_row, acct_for_scope)

        # P0-08 / T08 / F22 Idempotent double-confirm replay: never double-submit or error on already-dispatched orders!
        if order_row.status in ("CONFIRMING", "SUBMITTED", "PARTIALLY_FILLED", "FILLED"):
            return {
                "duplicate": True,
                "duplicate_confirm": True,
                "idempotent_replay": True,
                "order": _serialize_order(order_row),
                "risk_evaluation": _parse_json(order_row.risk_check_json, None),
            }
        if order_row.status == "UNKNOWN_OUTCOME":
            raise ValueError("当前订单状态为 UNKNOWN_OUTCOME（已冻结），必须先执行对账查证，禁止重复确认提交。")
        if order_row.status != "PENDING_CONFIRM":
            raise ValueError(f"当前订单状态为 {order_row.status}，无法确认执行。")

        # Resolve fresh authoritative server-side market price BEFORE CAS so quote outages never wedge CONFIRMING
        live_market_ref = _resolve_authoritative_market_price(order_row.symbol)

        # Atomic Compare-And-Swap (`PENDING_CONFIRM` -> `CONFIRMING`) guarantees concurrent confirms
        # submit at most ONE broker order (T01 / F22).
        cas_res = db.execute(
            sa_text(
                "UPDATE execution_orders SET status = 'CONFIRMING', updated_at = :now "
                "WHERE id = :oid AND status = 'PENDING_CONFIRM'"
            ),
            {"oid": int(order_id), "now": _utcnow_naive()},
        )
        db.commit()
        if (cas_res.rowcount or 0) != 1:
            db.expire_all()
            fresh = db.query(ExecutionOrder).filter_by(id=order_id).first()
            if fresh is not None and fresh.status in ("CONFIRMING", "SUBMITTED", "PARTIALLY_FILLED", "FILLED"):
                return {
                    "duplicate": True,
                    "duplicate_confirm": True,
                    "idempotent_replay": True,
                    "order": _serialize_order(fresh),
                    "risk_evaluation": _parse_json(fresh.risk_check_json, None),
                }
            raise ValueError(f"当前订单状态为 {fresh.status if fresh else 'UNKNOWN'}，无法确认执行。")

        db.expire_all()
        order_row = db.query(ExecutionOrder).filter_by(id=order_id).first()
        if order_row is None:
            raise LookupError("委托单不存在。")

        ttl_mins = int(getattr(policy, "pending_order_ttl_minutes", 60) or 60)
        if order_row.created_at is not None and (_utcnow_naive() - order_row.created_at) > timedelta(minutes=ttl_mins):
            order_row.status = "EXPIRED"
            order_row.reject_reason = f"待人工确认委托已超过有效期（{ttl_mins} 分钟），系统已自动作废。"
            db.commit()
            db.refresh(order_row)
            raise ValueError(order_row.reject_reason)

        acct = db.query(BrokerAccount).filter_by(id=order_row.account_id).first()
        if acct is None:
            order_row.status = "FAILED"
            order_row.reject_reason = "订单所属账户不存在。"
            db.commit()
            raise LookupError("订单所属账户不存在。")

        # Freeze-on-Unknown recheck right before confirmation dispatch
        frozen_unknown = _find_frozen_unknown_orders(db, acct.id, order_row.symbol)
        if frozen_unknown:
            frozen_ids = [o.id for o in frozen_unknown]
            freeze_msg = (
                f"UNKNOWN_OUTCOME_FREEZE: 账户 {acct.name} 标的 {order_row.symbol} 存在未核实的超时冻结委托"
                f"（order_ids={frozen_ids}），已拦截确认提交，请先执行账户对账（reconcile）。"
            )[:300]
            order_row.status = "RISK_REJECTED"
            order_row.reject_reason = freeze_msg
            db.commit()
            db.refresh(order_row)
            return {
                "duplicate": False,
                "frozen_by_unknown_outcome": True,
                "order": _serialize_order(order_row),
                "risk_evaluation": {"allowed": False, "code": "UNKNOWN_OUTCOME_FREEZE", "summary": freeze_msg},
            }

        if str(acct.environment or "").upper() == "LIVE" and acct.status == "ERROR" and order_row.side == "BUY":
            reason_err = "实盘账户对账状态异常（ERROR），请先执行账户同步/挂单对账恢复一致后再确认开仓。"
            order_row.status = "RISK_REJECTED"
            order_row.reject_reason = reason_err
            db.commit()
            db.refresh(order_row)
            return {"order": _serialize_order(order_row), "risk_evaluation": {"allowed": False, "summary": reason_err}}

        # Recheck M4 StrategyApproval right before LIVE execution (catches approvals revoked while PENDING_CONFIRM!)
        if (
            str(acct.environment or "").upper() == "LIVE"
            and order_row.side == "BUY"
            and (
                order_row.strategy_id is not None
                or getattr(order_row, "strategy_version_id", None) is not None
                or getattr(order_row, "approval_id", None) is not None
                or order_row.source == "BOT"
            )
        ):
            from strategy_lab.registry import verify_strategy_live_approval

            try:
                verify_strategy_live_approval(
                    db,
                    account_id=int(acct.id),
                    account_environment=acct.environment,
                    strategy_id=order_row.strategy_id,
                    strategy_version_id=getattr(order_row, "strategy_version_id", None),
                    approval_id=getattr(order_row, "approval_id", None),
                    symbol=order_row.symbol,
                    order_notional=float(order_row.quantity) * float(order_row.limit_price or order_row.reference_price or 0.0),
                )
            except ValueError as exc:
                rev_msg = str(exc)[:300]
                order_row.status = "RISK_REJECTED"
                order_row.reject_reason = rev_msg
                db.commit()
                db.refresh(order_row)
                return {"order": _serialize_order(order_row), "risk_evaluation": {"allowed": False, "summary": rev_msg}}

        if order_row.side == "BUY":
            from trading.protections import evaluate_protections

            prot = evaluate_protections(acct.id, order_row.symbol)
            if prot.get("locked"):
                p_reason = str(prot.get("reason") or "触发连亏保护锁，已拦截确认开仓")[:300]
                order_row.status = "RISK_REJECTED"
                order_row.reject_reason = p_reason
                db.commit()
                db.refresh(order_row)
                return {"order": _serialize_order(order_row), "risk_evaluation": {"allowed": False, "summary": p_reason}}

        order_row.reference_price = live_market_ref
        req = OrderRequest(
            client_order_id=order_row.client_order_id,
            symbol=order_row.symbol,
            market=order_row.market,
            side=order_row.side,
            order_type=order_row.order_type,
            quantity=float(order_row.quantity),
            reference_price=live_market_ref,
            limit_price=float(order_row.limit_price) if order_row.limit_price is not None else None,
            stop_loss_price=float(order_row.stop_loss_price) if order_row.stop_loss_price is not None else None,
            take_profit_price=float(order_row.take_profit_price) if order_row.take_profit_price is not None else None,
            currency=order_row.currency,
            note=order_row.note or "",
        )
        ctx = _service(pricing)._load_account_risk_context(db, acct, order_row.symbol)
        adv_20d = _service(pricing)._estimate_20d_adv(order_row.symbol)
        risk_eval = RiskGuard.evaluate(
            order_req=req,
            account_broker=acct.broker,
            account_environment=acct.environment,
            account_access_mode=acct.access_mode,
            policy=_service(serialization)._serialize_policy(policy),
            current_equity=ctx["current_equity"],
            existing_symbol_qty=ctx["existing_qty"],
            existing_symbol_value=ctx["existing_val"],
            total_holdings_value=ctx["total_holdings_value"],
            avg_daily_volume=adv_20d,
            require_liquidity_data=True,
            same_day_bought_qty=ctx["same_day_bought_qty"],
            day_start_equity=ctx["day_start_equity"],
            peak_equity=ctx["peak_equity"],
            today_order_count=ctx["today_order_count"],
            already_confirmed=True,
            held_symbols=ctx["held_symbols"],
            prices_unreliable=bool(ctx.get("equity_unreliable")),
        )
        order_row.risk_check_json = json.dumps(risk_eval.to_dict(), ensure_ascii=False)
        if not risk_eval.allowed:
            order_row.status = "RISK_REJECTED"
            order_row.reject_reason = risk_eval.summary[:300]
            db.commit()
            db.refresh(order_row)
            return {"order": _serialize_order(order_row), "risk_evaluation": risk_eval.to_dict()}

        return _execute_order_row(db, order_row, acct, req, risk_eval.to_dict())
    finally:
        db.close()
