"""Automated Trade Journal, Realized Slippage Audit & Attribution Review Engine (Phase C).

Pairs filled BUY and SELL execution orders via FIFO per `(account_id, symbol)` to compute:
- Realized net PnL (after fees), PnL %, hold duration, and signed execution slippage in bps
- Exit attribution (`HIT_T1`, `HIT_T2`, `STOP_LOSS`, `SIGNAL_EXIT`, `KILL_SWITCH`, `MANUAL_CLOSE`)
- Preserved entry structure snapshots (`entry_snapshot`) & AI Veto decisions
- Strategy / Symbol / Attribution breakdown tables + cumulative realized PnL curve
- Deterministic quantitative periodic review + optional separated LLM behavioral coach
"""

from __future__ import annotations

import json
import logging
import math
from collections import defaultdict, deque
from datetime import datetime, timezone
from typing import Any, Deque, Dict, List, Optional, Tuple
from urllib.parse import quote

import httpx

from config import resolve_llm_config
from database import SessionLocal
from models.trading import BrokerAccount, ExecutionOrder, TradeJournalNote
from research.service import sanitize_llm_error
from services.sample_policy import (
    MIN_WIN_RATE_SAMPLES,
    rate_pct_if_sufficient,
    sample_is_sufficient,
)
from trading.execution_service import _classify_account_book, ensure_trading_tables

logger = logging.getLogger(__name__)

ATTRIBUTION_LABELS: Dict[str, str] = {
    "HIT_T1": "触达 T1 止盈",
    "HIT_T2": "触达 T2 止盈",
    "STOP_LOSS": "触及结构止损",
    "SIGNAL_EXIT": "策略反向信号平仓",
    "KILL_SWITCH": "急停风控强平",
    "MANUAL_CLOSE": "人工主动平仓",
    "UNATTRIBUTED": "未归因",
}


def _build_chart_deep_link(symbol: str, entry_at_iso: Optional[str]) -> str:
    sym_enc = quote(str(symbol or "").strip().upper(), safe="")
    if entry_at_iso:
        return f"/stock/{sym_enc}?tab=chart&replay_cutoff_utc={quote(str(entry_at_iso), safe='')}"
    return f"/stock/{sym_enc}?tab=chart"


def _compute_roundtrip_mae_mfe(
    symbol: str,
    entry_price: float,
    entry_dt: Optional[datetime],
    exit_dt: Optional[datetime],
    bars_cache: Dict[str, List[Dict[str, Any]]],
    bars_override: Optional[Dict[str, List[Dict[str, Any]]]] = None,
) -> Tuple[Optional[float], Optional[float]]:
    """Compute per-roundtrip MAE/MFE (%) from local historical bars; returns (None, None) when bars missing."""
    if entry_price <= 0 or entry_dt is None or exit_dt is None:
        return None, None
    sym = str(symbol or "").strip().upper()
    if sym not in bars_cache:
        if bars_override is not None:
            bars_cache[sym] = list(bars_override.get(sym, []))
        else:
            try:
                from data_gateway.gateway import gateway

                bars_cache[sym] = (
                    gateway.get_historical_bars(sym, period="1y", interval="1d", closed_only=True)
                    or []
                )
            except Exception:
                bars_cache[sym] = []
    bars = bars_cache.get(sym) or []
    if not bars:
        return None, None

    start_day = entry_dt.strftime("%Y-%m-%d")
    end_day = exit_dt.strftime("%Y-%m-%d")
    if end_day < start_day:
        start_day, end_day = end_day, start_day

    lows: List[float] = []
    highs: List[float] = []
    for bar in bars:
        d = str(bar.get("date") or bar.get("time") or bar.get("label") or "")[:10]
        if len(d) != 10 or d < start_day or d > end_day:
            continue
        try:
            lo = float(bar.get("low") or 0.0)
            hi = float(bar.get("high") or 0.0)
        except (TypeError, ValueError):
            continue
        if math.isfinite(lo) and lo > 0:
            lows.append(lo)
        if math.isfinite(hi) and hi > 0:
            highs.append(hi)

    if not lows or not highs:
        return None, None
    min_low = min(lows)
    max_high = max(highs)
    mae_pct = round(min(0.0, ((min_low - entry_price) / entry_price) * 100.0), 2)
    mfe_pct = round(max(0.0, ((max_high - entry_price) / entry_price) * 100.0), 2)
    return mae_pct, mfe_pct


def _serialize_journal_note(row: Optional[TradeJournalNote]) -> Optional[Dict[str, Any]]:
    if row is None:
        return None
    raw_tags = _parse_json(row.tags_json, [])
    tags = [str(t).strip() for t in raw_tags if str(t).strip()] if isinstance(raw_tags, list) else []
    return {
        "id": int(row.id),
        "order_id": int(row.order_id),
        "reason_note": row.reason_note,
        "deviation_note": row.deviation_note,
        "next_rule_to_test": row.next_rule_to_test,
        "tags": tags,
        "created_at": _iso_utc(row.created_at),
        "updated_at": _iso_utc(row.updated_at),
    }


def save_trade_journal_note(order_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Create or update post-trade review note WITHOUT mutating original frozen execution judgment."""
    ensure_trading_tables()
    db = SessionLocal()
    try:
        ord_row = db.query(ExecutionOrder).filter_by(id=int(order_id)).first()
        if ord_row is None:
            raise LookupError(f"未找到订单 #{order_id}，无法保存复盘笔记。")

        note_row = db.query(TradeJournalNote).filter_by(order_id=int(order_id)).first()
        if note_row is None:
            note_row = TradeJournalNote(order_id=int(order_id))
            db.add(note_row)

        if "reason_note" in payload or "note" in payload:
            raw_reason = payload.get("reason_note") if "reason_note" in payload else payload.get("note")
            note_row.reason_note = str(raw_reason).strip()[:2000] if raw_reason not in (None, "") else None
        if "deviation_note" in payload:
            raw_dev = payload.get("deviation_note")
            note_row.deviation_note = str(raw_dev).strip()[:2000] if raw_dev not in (None, "") else None
        if "next_rule_to_test" in payload:
            raw_next = payload.get("next_rule_to_test")
            note_row.next_rule_to_test = str(raw_next).strip()[:2000] if raw_next not in (None, "") else None
        if "tags" in payload:
            raw_tags = payload.get("tags")
            if isinstance(raw_tags, str):
                tag_items = [t.strip()[:48] for t in raw_tags.replace("，", ",").split(",") if t.strip()]
            elif isinstance(raw_tags, list):
                tag_items = [str(t).strip()[:48] for t in raw_tags if str(t).strip()]
            else:
                tag_items = []
            deduped_tags = list(dict.fromkeys(tag_items))[:12]
            note_row.tags_json = json.dumps(deduped_tags, ensure_ascii=False)

        db.commit()
        db.refresh(note_row)
        return {
            "status": "SAVED",
            "frozen_judgment_preserved": True,
            "note": _serialize_journal_note(note_row),
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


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


def compute_signed_slippage_bps(side: str, reference_price: float, filled_price: Optional[float]) -> Optional[float]:
    """Compute signed execution slippage in basis points (positive = adverse slippage, negative = improvement)."""
    if filled_price is None or reference_price <= 0 or filled_price <= 0:
        return None
    if side.upper() == "BUY":
        bps = ((filled_price - reference_price) / reference_price) * 10000.0
    else:
        bps = ((reference_price - filled_price) / reference_price) * 10000.0
    return round(bps, 2)


def _infer_attribution(sell_order: ExecutionOrder, entry_lot: Dict[str, Any], exit_price: float) -> str:
    if sell_order.close_reason and sell_order.close_reason.upper() in ATTRIBUTION_LABELS:
        return sell_order.close_reason.upper()
    sl = entry_lot.get("stop_loss_price")
    tp = entry_lot.get("take_profit_price")
    if sl is not None and exit_price <= float(sl) * 1.002:
        return "STOP_LOSS"
    if tp is not None and exit_price >= float(tp) * 0.998:
        return "HIT_T1"
    if sell_order.source == "BOT":
        return "SIGNAL_EXIT"
    return "MANUAL_CLOSE"


def get_trade_journal(
    *,
    account_id: Optional[int] = None,
    strategy_id: Optional[str] = None,
    symbol: Optional[str] = None,
    limit: int = 100,
    base_currency: Optional[str] = None,
    include_virtual: bool = False,
    book: Optional[str] = None,
    bars_override: Optional[Dict[str, List[Dict[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Build complete FIFO trade journal, PnL calendar, MAE/MFE, slippage audit & multi-FX attribution."""
    from services.fx_rates import (
        SUPPORTED_DISPLAY_CURRENCIES,
        cross_rate,
        decompose_fx_position_pnl,
        get_units_per_usd_snapshot,
        infer_native_currency,
        normalize_currency_code,
        parse_fx_rates_anchor,
    )

    ensure_trading_tables()
    fx_snap = get_units_per_usd_snapshot()
    spot_rates = fx_snap["rates_per_usd"]
    target_ccy: Optional[str] = None
    if base_currency and base_currency.strip():
        cand = normalize_currency_code(base_currency, fallback="CNY")
        target_ccy = cand if cand in SUPPORTED_DISPLAY_CURRENCIES else "CNY"

    book_norm = str(book or "").strip().lower() or None
    want_virtual = bool(include_virtual or book_norm in ("all", "virtual_deployments"))
    want_broker_orders = book_norm != "virtual_deployments"

    db = SessionLocal()
    try:
        all_accts = db.query(BrokerAccount).all()
        acct_map = {a.id: a.name for a in all_accts}
        acct_book_map = {a.id: _classify_account_book(a) for a in all_accts}

        notes_by_order_id: Dict[int, Dict[str, Any]] = {}
        try:
            for n_row in db.query(TradeJournalNote).all():
                ser = _serialize_journal_note(n_row)
                if ser is not None:
                    notes_by_order_id[int(n_row.order_id)] = ser
        except Exception:
            notes_by_order_id = {}

        orders: List[ExecutionOrder] = []
        if want_broker_orders:
            q = db.query(ExecutionOrder)
            if account_id is not None:
                q = q.filter(ExecutionOrder.account_id == int(account_id))
            if strategy_id:
                q = q.filter(ExecutionOrder.strategy_id == strategy_id.strip())
            if symbol:
                q = q.filter(ExecutionOrder.symbol == symbol.strip().upper())
            raw_orders = q.order_by(ExecutionOrder.created_at.asc(), ExecutionOrder.id.asc()).all()
            if book_norm and book_norm != "all":
                orders = [
                    o
                    for o in raw_orders
                    if acct_book_map.get(o.account_id, ("local_paper", "本地模拟盘"))[0] == book_norm
                ]
            else:
                orders = raw_orders

        bars_cache: Dict[str, List[Dict[str, Any]]] = {}
        open_lots: Dict[Tuple[int, str], Deque[Dict[str, Any]]] = defaultdict(deque)
        roundtrips: List[Dict[str, Any]] = []
        slippage_samples: List[float] = []
        filled_orders_count = 0
        veto_blocked_count = 0
        risk_rejected_count = 0
        total_fees = 0.0
        recent_executions: List[Dict[str, Any]] = []

        for ord_row in orders:
            if ord_row.status == "VETO_BLOCKED":
                veto_blocked_count += 1
            elif ord_row.status == "RISK_REJECTED":
                risk_rejected_count += 1

            has_fill = ord_row.status == "FILLED" or float(ord_row.filled_qty or 0.0) > 1e-9
            exec_price = (
                float(ord_row.filled_avg_price)
                if ord_row.filled_avg_price is not None and float(ord_row.filled_avg_price) > 0
                else (float(ord_row.reference_price) if has_fill else None)
            )
            slip_bps = (
                compute_signed_slippage_bps(ord_row.side, float(ord_row.reference_price), exec_price)
                if has_fill
                else None
            )
            if slip_bps is not None:
                slippage_samples.append(slip_bps)

            native_ccy = infer_native_currency(ord_row.symbol, ord_row.currency)
            ord_fx_rates = parse_fx_rates_anchor(getattr(ord_row, "fx_rates_json", None))
            b_type, b_label_zh = acct_book_map.get(ord_row.account_id, ("local_paper", "本地模拟盘（虚拟资金）"))
            ord_strat = str(ord_row.strategy_id or "").strip()
            is_unlinked_manual = (
                (not ord_strat or ord_strat in ("unattributed", "manual"))
                and ord_row.bot_id is None
                and (b_type == "manual_imported" or str(ord_row.source or "").upper() in ("MANUAL_CSV", "MANUAL_ENTRY"))
            )
            eff_strat_id = "unattributed" if is_unlinked_manual else (ord_strat or "manual")
            strat_label_zh = "未归因" if eff_strat_id == "unattributed" else eff_strat_id
            entry_snap = _parse_json(ord_row.entry_snapshot_json, None)
            ord_note_rec = notes_by_order_id.get(int(ord_row.id))

            if has_fill or ord_row.status in ("VETO_BLOCKED", "RISK_REJECTED", "PARTIALLY_FILLED"):
                recent_executions.append(
                    {
                        "order_id": ord_row.id,
                        "client_order_id": ord_row.client_order_id,
                        "account_id": ord_row.account_id,
                        "account_name": acct_map.get(ord_row.account_id, f"账户 #{ord_row.account_id}"),
                        "book_source": b_type,
                        "book_label_zh": b_label_zh,
                        "symbol": ord_row.symbol,
                        "side": ord_row.side,
                        "strategy_id": eff_strat_id,
                        "strategy_label_zh": strat_label_zh,
                        "bot_id": ord_row.bot_id,
                        "source": ord_row.source,
                        "status": ord_row.status,
                        "quantity": float(ord_row.filled_qty if float(ord_row.filled_qty or 0.0) > 0 else ord_row.quantity),
                        "ordered_quantity": float(ord_row.quantity),
                        "filled_qty": float(ord_row.filled_qty or 0.0),
                        "reference_price": float(ord_row.reference_price),
                        "filled_avg_price": exec_price,
                        "slippage_bps": slip_bps,
                        "fee": round(float(ord_row.fee or 0.0), 4),
                        "currency": native_ccy,
                        "close_reason": ord_row.close_reason,
                        "reject_reason": ord_row.reject_reason,
                        "note": ord_row.note,
                        "review_note": ord_note_rec,
                        "tags": (ord_note_rec.get("tags") if ord_note_rec else []),
                        "veto": _parse_json(ord_row.veto_json, None),
                        "entry_snapshot": entry_snap,
                        "created_at": _iso_utc(ord_row.created_at),
                    }
                )

            if not has_fill:
                continue

            filled_orders_count += 1
            qty = float(ord_row.filled_qty) if float(ord_row.filled_qty or 0.0) > 0 else float(ord_row.quantity)
            if qty <= 0 or exec_price is None:
                continue
            fee = float(ord_row.fee or 0.0)
            fee_conv = fee * cross_rate(native_ccy, target_ccy, spot_rates) if target_ccy else fee
            total_fees += fee_conv
            key = (ord_row.account_id, ord_row.symbol)

            if ord_row.side == "BUY":
                open_lots[key].append(
                    {
                        "order_id": ord_row.id,
                        "qty": qty,
                        "orig_qty": qty,
                        "entry_price": exec_price,
                        "reference_price": float(ord_row.reference_price),
                        "fee": fee,
                        "stop_loss_price": float(ord_row.stop_loss_price) if ord_row.stop_loss_price is not None else None,
                        "take_profit_price": float(ord_row.take_profit_price) if ord_row.take_profit_price is not None else None,
                        "strategy_id": eff_strat_id,
                        "strategy_label_zh": strat_label_zh,
                        "is_unattributed": is_unlinked_manual,
                        "book_source": b_type,
                        "book_label_zh": b_label_zh,
                        "source": ord_row.source,
                        "bot_id": ord_row.bot_id,
                        "currency": native_ccy,
                        "entry_fx_rates": ord_fx_rates,
                        "created_at": ord_row.created_at,
                        "entry_snapshot": entry_snap,
                        "veto": _parse_json(ord_row.veto_json, None),
                        "entry_slippage_bps": slip_bps,
                        "note": ord_row.note,
                    }
                )
            elif ord_row.side == "SELL":
                remaining = qty
                queue = open_lots[key]
                exit_fx_rates = ord_fx_rates or spot_rates
                while remaining > 1e-9 and queue:
                    lot = queue[0]
                    matched = min(remaining, lot["qty"])
                    entry_fee_share = lot["fee"] * (matched / max(lot["orig_qty"], 1e-9))
                    exit_fee_share = fee * (matched / max(qty, 1e-9))
                    total_rt_fee = entry_fee_share + exit_fee_share
                    gross_pnl = (exec_price - lot["entry_price"]) * matched
                    net_pnl = gross_pnl - total_rt_fee
                    cost_basis = max(lot["entry_price"] * matched, 1e-9)
                    pnl_pct = (net_pnl / cost_basis) * 100.0
                    hold_hours = (
                        round(max(0.0, (ord_row.created_at - lot["created_at"]).total_seconds() / 3600.0), 2)
                        if (ord_row.created_at and lot["created_at"])
                        else 0.0
                    )
                    attrib = _infer_attribution(ord_row, lot, exec_price)
                    rt_unattributed = bool(
                        lot.get("is_unattributed")
                        or (
                            lot["strategy_id"] in ("unattributed", "manual")
                            and not (lot["bot_id"] or ord_row.bot_id)
                            and (
                                lot.get("book_source") == "manual_imported"
                                or str(lot.get("source") or "").upper() in ("MANUAL", "MANUAL_CSV", "MANUAL_ENTRY")
                            )
                        )
                    )
                    attrib_label_zh = "未归因" if rt_unattributed else ATTRIBUTION_LABELS.get(attrib, attrib)
                    avg_rt_slip = None
                    s_parts = [x for x in (lot.get("entry_slippage_bps"), slip_bps) if x is not None]
                    if s_parts:
                        avg_rt_slip = round(sum(s_parts) / len(s_parts), 2)

                    if target_ccy:
                        decomp = decompose_fx_position_pnl(
                            quantity=matched,
                            entry_price=lot["entry_price"],
                            current_price=exec_price,
                            native_currency=lot["currency"],
                            base_currency=target_ccy,
                            spot_rates_per_usd=exit_fx_rates,
                            entry_rates_per_usd=lot.get("entry_fx_rates"),
                            fees_native=total_rt_fee,
                        )
                        eff_pnl = decomp["total_pnl_base"]
                        eff_alpha = decomp["asset_alpha_pnl_base"]
                        eff_fx = decomp["fx_translation_pnl_base"]
                        fx_basis = decomp["fx_basis"]
                    else:
                        eff_pnl = round(net_pnl, 2)
                        eff_alpha = round(net_pnl, 2)
                        eff_fx = 0.0
                        fx_basis = "NATIVE_CURRENCY"

                    entry_iso = _iso_utc(lot["created_at"])
                    exit_iso = _iso_utc(ord_row.created_at)
                    mae_pct, mfe_pct = _compute_roundtrip_mae_mfe(
                        ord_row.symbol,
                        float(lot["entry_price"]),
                        lot["created_at"],
                        ord_row.created_at,
                        bars_cache,
                        bars_override=bars_override,
                    )
                    snap_dict = lot.get("entry_snapshot") if isinstance(lot.get("entry_snapshot"), dict) else {}
                    review_note = notes_by_order_id.get(int(ord_row.id)) or notes_by_order_id.get(int(lot["order_id"]))
                    rt_tags = list(review_note.get("tags") or []) if review_note else []
                    rt_note_text = (
                        review_note.get("reason_note")
                        if (review_note and review_note.get("reason_note"))
                        else (ord_row.note or lot.get("note"))
                    )

                    roundtrips.append(
                        {
                            "entry_order_id": lot["order_id"],
                            "exit_order_id": ord_row.id,
                            "account_id": ord_row.account_id,
                            "account_name": acct_map.get(ord_row.account_id, f"账户 #{ord_row.account_id}"),
                            "book_source": lot.get("book_source", b_type),
                            "book_label_zh": lot.get("book_label_zh", b_label_zh),
                            "symbol": ord_row.symbol,
                            "currency": lot["currency"],
                            "display_currency": target_ccy or lot["currency"],
                            "strategy_id": lot["strategy_id"],
                            "strategy_label_zh": lot.get("strategy_label_zh") or ("未归因" if rt_unattributed else lot["strategy_id"]),
                            "bot_id": lot["bot_id"] or ord_row.bot_id,
                            "quantity": round(matched, 6),
                            "entry_price": round(lot["entry_price"], 4),
                            "exit_price": round(exec_price, 4),
                            "stop_loss_price": lot["stop_loss_price"],
                            "take_profit_price": lot["take_profit_price"],
                            "native_realized_pnl": round(net_pnl, 2),
                            "realized_pnl": eff_pnl,
                            "asset_alpha_pnl": eff_alpha,
                            "fx_translation_pnl": eff_fx,
                            "fx_basis": fx_basis,
                            "pnl_pct": round(pnl_pct, 2),
                            "fees": round(total_rt_fee, 4),
                            "mae_pct": mae_pct,
                            "mfe_pct": mfe_pct,
                            "entry_slippage_bps": lot.get("entry_slippage_bps"),
                            "exit_slippage_bps": slip_bps,
                            "avg_slippage_bps": avg_rt_slip,
                            "hold_hours": hold_hours,
                            "attribution": "UNATTRIBUTED" if rt_unattributed else attrib,
                            "attribution_label": attrib_label_zh,
                            "attribution_label_zh": attrib_label_zh,
                            "note": rt_note_text,
                            "review_note": review_note,
                            "tags": rt_tags,
                            "chart_deep_link": _build_chart_deep_link(ord_row.symbol, entry_iso),
                            "scorecard_id": snap_dict.get("scorecard_id"),
                            "signal_id": snap_dict.get("signal_id"),
                            "entry_at": entry_iso,
                            "exit_at": exit_iso,
                            "entry_snapshot": lot.get("entry_snapshot"),
                            "veto": lot.get("veto"),
                        }
                    )
                    lot["qty"] -= matched
                    remaining -= matched
                    if lot["qty"] <= 1e-9:
                        queue.popleft()

        # Optional: include strategy virtual deployment fills (`engine_virtual_orders`) clearly labeled by book source
        if want_virtual and account_id is None:
            try:
                from models.engine_models import EngineDeployment, EngineVirtualOrder

                dep_map = {int(d.id): d for d in db.query(EngineDeployment).all()}
                vq = db.query(EngineVirtualOrder).filter(EngineVirtualOrder.status == "FILLED")
                if symbol:
                    vq = vq.filter(EngineVirtualOrder.symbol == symbol.strip().upper())
                v_orders = vq.order_by(EngineVirtualOrder.filled_bar_date.asc(), EngineVirtualOrder.id.asc()).all()
                v_lots: Dict[Tuple[int, str], Deque[Dict[str, Any]]] = defaultdict(deque)

                def _vo_dt(vo: Any) -> datetime:
                    raw_d = str(getattr(vo, "filled_bar_date", None) or getattr(vo, "signal_bar_date", None) or "")
                    if len(raw_d) >= 10:
                        try:
                            return datetime.strptime(raw_d[:10], "%Y-%m-%d")
                        except ValueError:
                            pass
                    return getattr(vo, "created_at", None) or datetime.now(timezone.utc).replace(tzinfo=None)

                for vo in v_orders:
                    dep = dep_map.get(int(vo.deployment_id))
                    dep_name = dep.name_zh if dep else f"虚拟盘 #{vo.deployment_id}"
                    v_strat = f"deployment:{vo.deployment_id}"
                    if strategy_id and strategy_id.strip() != v_strat:
                        continue
                    v_qty = float(vo.filled_qty or 0.0)
                    v_px = float(vo.fill_price or 0.0)
                    v_fee = float(vo.fee or 0.0)
                    if v_qty <= 0 or v_px <= 0:
                        continue
                    v_ccy = infer_native_currency(vo.symbol, None)
                    v_dt = _vo_dt(vo)
                    v_slip = float(vo.slippage_bps) if vo.slippage_bps is not None else None
                    if v_slip is not None:
                        slippage_samples.append(v_slip)
                    filled_orders_count += 1
                    total_fees += v_fee * cross_rate(v_ccy, target_ccy, spot_rates) if target_ccy else v_fee
                    recent_executions.append(
                        {
                            "order_id": -int(vo.id),
                            "client_order_id": vo.order_uid,
                            "account_id": -int(vo.deployment_id),
                            "account_name": dep_name,
                            "book_source": "virtual_deployment",
                            "book_label_zh": "策略部署虚拟盘",
                            "symbol": vo.symbol,
                            "side": vo.side,
                            "strategy_id": v_strat,
                            "strategy_label_zh": dep_name,
                            "bot_id": None,
                            "source": "VIRTUAL_DEPLOYMENT",
                            "status": vo.status,
                            "quantity": v_qty,
                            "ordered_quantity": float(vo.desired_qty or v_qty),
                            "filled_qty": v_qty,
                            "reference_price": float(vo.reference_close_price or v_px),
                            "filled_avg_price": v_px,
                            "slippage_bps": v_slip,
                            "fee": round(v_fee, 4),
                            "currency": v_ccy,
                            "close_reason": None,
                            "reject_reason": None,
                            "note": vo.reason_zh,
                            "review_note": None,
                            "tags": ["虚拟盘"],
                            "veto": None,
                            "entry_snapshot": None,
                            "created_at": _iso_utc(v_dt),
                        }
                    )
                    v_key = (int(vo.deployment_id), str(vo.symbol).upper())
                    if str(vo.side).upper() == "BUY":
                        v_lots[v_key].append(
                            {
                                "order_id": -int(vo.id),
                                "qty": v_qty,
                                "orig_qty": v_qty,
                                "entry_price": v_px,
                                "fee": v_fee,
                                "currency": v_ccy,
                                "created_at": v_dt,
                                "signal_id": vo.signal_id,
                                "slippage_bps": v_slip,
                                "note": vo.reason_zh,
                            }
                        )
                    elif str(vo.side).upper() == "SELL":
                        rem = v_qty
                        vq_lots = v_lots[v_key]
                        while rem > 1e-9 and vq_lots:
                            lot = vq_lots[0]
                            matched = min(rem, lot["qty"])
                            e_fee = lot["fee"] * (matched / max(lot["orig_qty"], 1e-9))
                            x_fee = v_fee * (matched / max(v_qty, 1e-9))
                            tot_fee = e_fee + x_fee
                            net_pnl = (v_px - lot["entry_price"]) * matched - tot_fee
                            pnl_pct = (net_pnl / max(lot["entry_price"] * matched, 1e-9)) * 100.0
                            hold_h = round(max(0.0, (v_dt - lot["created_at"]).total_seconds() / 3600.0), 2)
                            eff_pnl = (
                                round(net_pnl * cross_rate(lot["currency"], target_ccy, spot_rates), 2)
                                if target_ccy
                                else round(net_pnl, 2)
                            )
                            e_iso = _iso_utc(lot["created_at"])
                            x_iso = _iso_utc(v_dt)
                            mae_p, mfe_p = _compute_roundtrip_mae_mfe(
                                vo.symbol,
                                float(lot["entry_price"]),
                                lot["created_at"],
                                v_dt,
                                bars_cache,
                                bars_override=bars_override,
                            )
                            s_parts = [x for x in (lot.get("slippage_bps"), v_slip) if x is not None]
                            avg_s = round(sum(s_parts) / len(s_parts), 2) if s_parts else None
                            roundtrips.append(
                                {
                                    "entry_order_id": lot["order_id"],
                                    "exit_order_id": -int(vo.id),
                                    "account_id": -int(vo.deployment_id),
                                    "account_name": dep_name,
                                    "book_source": "virtual_deployment",
                                    "book_label_zh": "策略部署虚拟盘",
                                    "symbol": vo.symbol,
                                    "currency": lot["currency"],
                                    "display_currency": target_ccy or lot["currency"],
                                    "strategy_id": v_strat,
                                    "strategy_label_zh": dep_name,
                                    "bot_id": None,
                                    "quantity": round(matched, 6),
                                    "entry_price": round(lot["entry_price"], 4),
                                    "exit_price": round(v_px, 4),
                                    "stop_loss_price": None,
                                    "take_profit_price": None,
                                    "native_realized_pnl": round(net_pnl, 2),
                                    "realized_pnl": eff_pnl,
                                    "asset_alpha_pnl": eff_pnl,
                                    "fx_translation_pnl": 0.0,
                                    "fx_basis": "VIRTUAL_DEPLOYMENT",
                                    "pnl_pct": round(pnl_pct, 2),
                                    "fees": round(tot_fee, 4),
                                    "mae_pct": mae_p,
                                    "mfe_pct": mfe_p,
                                    "entry_slippage_bps": lot.get("slippage_bps"),
                                    "exit_slippage_bps": v_slip,
                                    "avg_slippage_bps": avg_s,
                                    "hold_hours": hold_h,
                                    "attribution": "SIGNAL_EXIT",
                                    "attribution_label": ATTRIBUTION_LABELS["SIGNAL_EXIT"],
                                    "attribution_label_zh": ATTRIBUTION_LABELS["SIGNAL_EXIT"],
                                    "note": vo.reason_zh or lot.get("note"),
                                    "review_note": None,
                                    "tags": ["虚拟盘"],
                                    "chart_deep_link": _build_chart_deep_link(vo.symbol, e_iso),
                                    "scorecard_id": None,
                                    "signal_id": vo.signal_id or lot.get("signal_id"),
                                    "entry_at": e_iso,
                                    "exit_at": x_iso,
                                    "entry_snapshot": None,
                                    "veto": None,
                                }
                            )
                            lot["qty"] -= matched
                            rem -= matched
                            if lot["qty"] <= 1e-9:
                                vq_lots.popleft()
            except Exception as exc:
                logger.debug("Virtual deployment journal enrichment skipped: %s", exc)

        roundtrips.sort(key=lambda r: (str(r.get("exit_at") or ""), int(r.get("exit_order_id") or 0)))

        # Build cumulative realized PnL curve, daily PnL calendar & breakdowns
        cumulative = 0.0
        total_alpha = 0.0
        pnl_curve: List[Dict[str, Any]] = []
        daily_cal: Dict[str, Dict[str, Any]] = {}
        strat_agg: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        sym_agg: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        attrib_agg: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

        for rt in roundtrips:
            cumulative = round(cumulative + rt["realized_pnl"], 2)
            total_alpha = round(total_alpha + rt["asset_alpha_pnl"], 2)
            pnl_curve.append(
                {
                    "timestamp": rt["exit_at"],
                    "symbol": rt["symbol"],
                    "strategy_id": rt["strategy_id"],
                    "trade_pnl": rt["realized_pnl"],
                    "cumulative_pnl": cumulative,
                }
            )
            exit_day = str(rt.get("exit_at") or "")[:10]
            if len(exit_day) == 10:
                cal_row = daily_cal.setdefault(
                    exit_day,
                    {
                        "date": exit_day,
                        "realized_pnl": 0.0,
                        "fees": 0.0,
                        "trade_count": 0,
                        "win_count": 0,
                        "loss_count": 0,
                    },
                )
                cal_row["realized_pnl"] = round(cal_row["realized_pnl"] + float(rt["realized_pnl"]), 2)
                cal_row["fees"] = round(cal_row["fees"] + float(rt.get("fees") or 0.0), 4)
                cal_row["trade_count"] += 1
                if float(rt["realized_pnl"]) > 0:
                    cal_row["win_count"] += 1
                elif float(rt["realized_pnl"]) < 0:
                    cal_row["loss_count"] += 1
            strat_agg[rt["strategy_id"]].append(rt)
            sym_agg[rt["symbol"]].append(rt)
            attrib_agg[rt["attribution"]].append(rt)

        daily_pnl_calendar = [daily_cal[d] for d in sorted(daily_cal.keys())]

        def _scorecard_metrics(pnl_pcts: List[float]) -> Dict[str, Any]:
            n_obs = len(pnl_pcts)
            if n_obs < 5:
                return {
                    "t_stat": None,
                    "allocation_multiplier": 1.0,
                    "allocation_note": f"样本不足（{n_obs}/5 笔），维持 1.00x 基准",
                }
            mean_r = sum(pnl_pcts) / n_obs
            var_r = sum((x - mean_r) ** 2 for x in pnl_pcts) / max(n_obs - 1, 1)
            std_r = var_r ** 0.5
            if std_r <= 1e-9:
                t_val = 5.0 if mean_r > 0 else (-5.0 if mean_r < 0 else 0.0)
            else:
                t_val = mean_r / (std_r / (n_obs ** 0.5))
            # Shrink smoothly toward 1.0 prior when live record is short (ai-hedge-fund scorecard pattern)
            shrink = min(1.0, n_obs / 20.0)
            raw_mult = max(0.25, min(1.25, 1.0 + 0.15 * t_val))
            eff_mult = round(1.0 + shrink * (raw_mult - 1.0), 2)
            eff_mult = max(0.25, min(1.25, eff_mult))
            if eff_mult >= 1.10:
                note = f"正期望显著（t={t_val:+.2f}），建议适度加权"
            elif eff_mult <= 0.75:
                note = f"实盘表现偏弱（t={t_val:+.2f}），建议自动降权"
            else:
                note = f"中性表现（t={t_val:+.2f}），维持稳健仓位"
            return {
                "t_stat": round(t_val, 2),
                "allocation_multiplier": eff_mult,
                "allocation_note": note,
            }

        def _summarize_group(items: List[Dict[str, Any]]) -> Dict[str, Any]:
            n = len(items)
            wins = [x for x in items if x["realized_pnl"] > 0]
            losses = [x for x in items if x["realized_pnl"] < 0]
            gp = sum(x["realized_pnl"] for x in wins)
            gl = abs(sum(x["realized_pnl"] for x in losses))
            slips = [x["avg_slippage_bps"] for x in items if x["avg_slippage_bps"] is not None]
            sc = _scorecard_metrics([float(x["pnl_pct"]) for x in items])
            return {
                "trades": n,
                "wins": len(wins),
                "losses": len(losses),
                "win_rate_pct": rate_pct_if_sufficient(
                    len(wins),
                    n,
                    minimum=MIN_WIN_RATE_SAMPLES,
                    digits=2,
                ),
                "win_rate_sample_sufficient": sample_is_sufficient(
                    n,
                    minimum=MIN_WIN_RATE_SAMPLES,
                ),
                "min_win_rate_samples": MIN_WIN_RATE_SAMPLES,
                "total_pnl": round(sum(x["realized_pnl"] for x in items), 2),
                "avg_pnl_pct": round(sum(x["pnl_pct"] for x in items) / n, 2) if n > 0 else None,
                "profit_factor": round(gp / gl, 2) if gl > 1e-9 else None,
                "avg_slippage_bps": round(sum(slips) / len(slips), 2) if slips else None,
                "t_stat": sc["t_stat"],
                "allocation_multiplier": sc["allocation_multiplier"],
                "allocation_note": sc["allocation_note"],
            }

        by_strategy = sorted(
            [{"strategy_id": sid, **_summarize_group(rows)} for sid, rows in strat_agg.items()],
            key=lambda x: x["total_pnl"],
            reverse=True,
        )
        by_symbol = sorted(
            [{"symbol": sym, **_summarize_group(rows)} for sym, rows in sym_agg.items()],
            key=lambda x: x["total_pnl"],
            reverse=True,
        )
        by_attribution = sorted(
            [
                {
                    "attribution": attr,
                    "label": ATTRIBUTION_LABELS.get(attr, attr),
                    "count": len(rows),
                    "total_pnl": round(sum(x["realized_pnl"] for x in rows), 2),
                }
                for attr, rows in attrib_agg.items()
            ],
            key=lambda x: x["count"],
            reverse=True,
        )

        closed_n = len(roundtrips)
        overall_wins = [x for x in roundtrips if x["realized_pnl"] > 0]
        overall_losses = [x for x in roundtrips if x["realized_pnl"] < 0]
        gp = sum(x["realized_pnl"] for x in overall_wins)
        gl = abs(sum(x["realized_pnl"] for x in overall_losses))
        open_lots_count = sum(len(q) for q in open_lots.values())
        avg_slippage = round(sum(slippage_samples) / len(slippage_samples), 2) if slippage_samples else None

        summary = {
            "display_currency": target_ccy or "MIXED",
            "fx_quality": fx_snap["fx_quality"],
            "total_orders": len(orders),
            "filled_orders": filled_orders_count,
            "closed_roundtrips": closed_n,
            "open_lots_count": open_lots_count,
            "winning_trades": len(overall_wins),
            "losing_trades": len(overall_losses),
            "win_rate_pct": rate_pct_if_sufficient(
                len(overall_wins),
                closed_n,
                minimum=MIN_WIN_RATE_SAMPLES,
                digits=2,
            ),
            "win_rate_sample_sufficient": sample_is_sufficient(
                closed_n,
                minimum=MIN_WIN_RATE_SAMPLES,
            ),
            "min_win_rate_samples": MIN_WIN_RATE_SAMPLES,
            "profit_factor": round(gp / gl, 2) if gl > 1e-9 else None,
            "expectancy_pnl": round(cumulative / closed_n, 2) if closed_n > 0 else None,
            "total_realized_pnl": round(cumulative, 2),
            "total_asset_alpha_pnl": round(total_alpha, 2),
            "total_fx_translation_pnl": round(cumulative - total_alpha, 2) if target_ccy else 0.0,
            "total_fees": round(total_fees, 4),
            "avg_slippage_bps": avg_slippage,
            "veto_blocked_count": veto_blocked_count,
            "risk_rejected_count": risk_rejected_count,
        }

        clamped = max(1, min(int(limit), 200))
        return {
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "display_currency": target_ccy or "MIXED",
            "fx_quality": fx_snap["fx_quality"],
            "summary": summary,
            "by_strategy": by_strategy,
            "by_symbol": by_symbol,
            "by_attribution": by_attribution,
            "daily_pnl_calendar": daily_pnl_calendar,
            "pnl_curve": pnl_curve,
            "roundtrips": list(reversed(roundtrips))[:clamped],
            "recent_executions": list(reversed(recent_executions))[:clamped],
        }
    finally:
        db.close()


def _call_llm_journal_coach(
    llm_cfg: Dict[str, Any],
    summary: Dict[str, Any],
    by_strategy: List[Dict[str, Any]],
    by_attribution: List[Dict[str, Any]],
    findings: List[str],
) -> Tuple[Optional[Dict[str, Any]], str, Optional[str]]:
    api_key = llm_cfg.get("api_key") or ""
    if not api_key:
        return None, "not_configured", None

    provider = str(llm_cfg.get("provider") or "openai_compatible")
    model = str(llm_cfg.get("model") or "gpt-4o-mini")
    base_url = str(llm_cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
    timeout = float(llm_cfg.get("timeout_seconds") or 15.0)

    system_prompt = (
        "你是 QuantPilot AI 量化交易复盘教练。严格基于提供的真实成交统计与归因数据，严禁捏造任何未提供的数字。"
        "用 240 字以内输出：1) 执行纪律与滑点诊断 2) 策略优劣分化 3) 下阶段可量化的 2 条风控/参数纠偏动作。"
    )
    user_prompt = (
        f"汇总指标：{json.dumps(summary, ensure_ascii=False)}\n"
        f"分策略表现：{json.dumps(by_strategy[:5], ensure_ascii=False)}\n"
        f"平仓归因分布：{json.dumps(by_attribution, ensure_ascii=False)}\n"
        f"确定性诊断结论：{'；'.join(findings)}"
    )

    try:
        if provider == "anthropic":
            resp = httpx.post(
                f"{base_url}/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "temperature": 0.2,
                    "max_tokens": 500,
                    "system": system_prompt,
                    "messages": [{"role": "user", "content": user_prompt}],
                },
                timeout=timeout,
            )
            if resp.status_code != 200:
                return None, "error_fallback", sanitize_llm_error(f"HTTP {resp.status_code}", api_key)
            body = resp.json()
            blocks = body.get("content") if isinstance(body, dict) else None
            texts = [b.get("text", "") for b in (blocks or []) if isinstance(b, dict) and b.get("type") == "text"]
            content = "\n".join(t.strip() for t in texts if t and t.strip()).strip()
        else:
            resp = httpx.post(
                f"{base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "temperature": 0.2,
                    "max_tokens": 500,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
                timeout=timeout,
            )
            if resp.status_code != 200:
                return None, "error_fallback", sanitize_llm_error(f"HTTP {resp.status_code}", api_key)
            body = resp.json()
            choices = body.get("choices") if isinstance(body, dict) else None
            if not choices:
                return None, "error_fallback", "LLM response missing choices"
            content = str(((choices[0] or {}).get("message") or {}).get("content") or "").strip()

        if not content:
            return None, "error_fallback", "LLM 返回空内容"

        return (
            {
                "type": "ai_journal_coach",
                "provider": provider,
                "model": model,
                "content": content,
            },
            "ok",
            None,
        )
    except Exception as exc:
        return None, "error_fallback", sanitize_llm_error(f"{type(exc).__name__}: {exc}", api_key)


def generate_journal_review(
    *,
    account_id: Optional[int] = None,
    strategy_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Generate a periodic deterministic + optional LLM trade review report."""
    journal = get_trade_journal(account_id=account_id, strategy_id=strategy_id, limit=200)
    s = journal["summary"]
    by_strategy = journal["by_strategy"]
    by_attribution = journal["by_attribution"]

    findings: List[str] = []
    recommendations: List[str] = []

    closed_n = int(s["closed_roundtrips"])
    if closed_n == 0:
        findings.append("当前尚无已平仓的完整买卖回合（Roundtrip），暂不具备实盘统计胜率结论。")
        recommendations.append(
            f"建议先在影子盘或模拟盘/测试网累计至少 {MIN_WIN_RATE_SAMPLES} 笔完整买卖闭环后再评估实盘扩仓。"
        )
    else:
        if closed_n < MIN_WIN_RATE_SAMPLES:
            findings.append(
                f"当前仅累计 {closed_n} 笔已平仓回合，少于 {MIN_WIN_RATE_SAMPLES} 笔，"
                "暂不发布胜率结论，统计稳定性仍需持续观察。"
            )
        wr = s["win_rate_pct"]
        pf = s["profit_factor"]
        pnl = s["total_realized_pnl"]
        findings.append(
            f"共完成 {closed_n} 笔闭环交易，累计净盈亏 {pnl:+.2f}，胜率 {wr if wr is not None else '—'}%，盈亏比 {pf if pf is not None else '—'}。"
        )
        if closed_n < MIN_WIN_RATE_SAMPLES:
            recommendations.append(
                f"继续积累至少 {MIN_WIN_RATE_SAMPLES - closed_n} 笔已平仓样本后，再依据胜率和盈亏比调整资金分配。"
            )
        elif pf is not None and pf < 1.1:
            recommendations.append("当前盈亏比低于 1.1，建议收紧止损或启用 T1 分批止盈+保本上移，避免盈利单回吐。")
        elif wr is not None and wr >= 50 and (pf is None or pf >= 1.3):
            recommendations.append("当前胜率与盈亏比均处于健康区间，可维持既有单笔风险预算稳步推进。")

    avg_slip = s.get("avg_slippage_bps")
    if avg_slip is not None:
        if avg_slip > 15.0:
            findings.append(f"平均实测滑点达 +{avg_slip:.1f} bps（不利偏移偏高），市价单冲击成本正在侵蚀净期望。")
            recommendations.append("优先改用限价单（LIMIT）分批建仓，避开开盘前 15 分钟与重大数据公布瞬间。")
        else:
            findings.append(f"平均实测滑点为 {avg_slip:+.1f} bps，执行成本控制良好。")

    if s["veto_blocked_count"] > 0 or s["risk_rejected_count"] > 0:
        findings.append(
            f"防线拦截统计：AI 黑天鹅 Veto 拦截 {s['veto_blocked_count']} 笔高危开仓，硬风控 RiskGuard 拦截 {s['risk_rejected_count']} 笔越线委托。"
        )

    if by_strategy:
        best = by_strategy[0]
        findings.append(
            f"最优贡献策略：{best['strategy_id']}（{best['trades']} 笔，净盈亏 {best['total_pnl']:+.2f}）。"
        )
        if len(by_strategy) > 1:
            worst = by_strategy[-1]
            if worst["total_pnl"] < 0:
                recommendations.append(
                    f"策略 {worst['strategy_id']} 当前累计亏损 {worst['total_pnl']:.2f}，建议降权或退回策略实验室重新做 Walk-Forward 样本外检验。"
                )

    stop_hits = next((a["count"] for a in by_attribution if a["attribution"] == "STOP_LOSS"), 0)
    if closed_n >= 3 and stop_hits / max(closed_n, 1) >= 0.6:
        recommendations.append("止损触发占比偏高（≥60%），建议核查入场时机是否过早或止损距离过窄，可适当增加冷静期 K 线数。")

    if not recommendations:
        recommendations.append("继续坚持「仅闭合 K 线触发 + 硬风控强制止损 + AI 黑天鹅 Veto」三道防线，按周复盘滑点与归因。")

    llm_cfg = resolve_llm_config()
    ai_coach, llm_status, llm_error = _call_llm_journal_coach(
        llm_cfg,
        summary=s,
        by_strategy=by_strategy,
        by_attribution=by_attribution,
        findings=findings,
    )

    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "summary": s,
        "findings": findings,
        "recommendations": recommendations,
        "llm_status": llm_status,
        "llm_error": llm_error,
        "ai_coach": ai_coach,
    }
