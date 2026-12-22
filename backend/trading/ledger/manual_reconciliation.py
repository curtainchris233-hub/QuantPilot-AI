"""Manual book balances, positions and corporate action reconciliation."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from models.trading import AccountSnapshot, BrokerAccount, ExecutionFill, ExecutionOrder, ManualLedgerEvent

from .common import SessionLocal, _classify_account_book, _parse_json, _utcnow_naive, ensure_trading_tables


def reconcile_manual_ledger_account(
    account_id: int,
    *,
    mark_prices: Optional[Dict[str, Optional[float]]] = None,
    fx_rates: Optional[Dict[str, float]] = None,
    persist_snapshot: bool = False,
    fetch_market_prices: bool = True,
) -> Dict[str, Any]:
    """Replay a manual/CSV account from initial cash + fills + corporate actions/cashflows (A06).

    - Tracks cash and holdings strictly per currency.
    - Never values unpriced or missing-FX positions at 0 (reports them in `unvalued_positions`).
    - Computes Time-Weighted Return (`twr_return_pct`) excluding external cashflows (`DEPOSIT`/`WITHDRAW`).
    """
    ensure_trading_tables()
    db = SessionLocal()
    try:
        acct = db.query(BrokerAccount).filter_by(id=int(account_id)).first()
        if acct is None:
            raise LookupError(f"账户 #{account_id} 不存在。")

        cfg = _parse_json(acct.config_json, {})
        cfg_dict = dict(cfg) if isinstance(cfg, dict) else {}
        base_ccy = str(cfg_dict.get("currency") or "USD").strip().upper() or "USD"
        init_map_raw = cfg_dict.get("initial_cash_by_currency")
        cash_by_ccy: Dict[str, float] = {}
        if isinstance(init_map_raw, dict) and init_map_raw:
            for k, v in init_map_raw.items():
                cash_by_ccy[str(k).strip().upper()] = float(v or 0.0)
        else:
            cash_by_ccy[base_ccy] = float(cfg_dict.get("initial_cash") or 0.0)
        initial_cash_by_ccy = dict(cash_by_ccy)

        fills = (
            db.query(ExecutionFill)
            .filter(
                ExecutionFill.account_id == int(account_id),
                ExecutionFill.orphan_reason.is_(None),
            )
            .order_by(ExecutionFill.filled_at.asc(), ExecutionFill.id.asc())
            .all()
        )
        orders_by_id = {
            int(o.id): o
            for o in db.query(ExecutionOrder).filter_by(account_id=int(account_id)).all()
        }
        events = (
            db.query(ManualLedgerEvent)
            .filter(ManualLedgerEvent.account_id == int(account_id))
            .order_by(ManualLedgerEvent.event_time_utc.asc(), ManualLedgerEvent.id.asc())
            .all()
        )

        # Unified chronological timeline:
        # priority 0 = DEPOSIT/SPLIT, 1 = TRADE, 2 = DIVIDEND/INTEREST/FEE/WITHDRAW
        timeline: List[Tuple[datetime, int, int, str, Any]] = []
        for f in fills:
            timeline.append((f.filled_at or _utcnow_naive(), 1, int(f.id), "FILL", f))
        for ev in events:
            prio = 0 if ev.event_type in ("DEPOSIT", "SPLIT") else 2
            timeline.append((ev.event_time_utc or _utcnow_naive(), prio, int(ev.id), "EVENT", ev))
        timeline.sort(key=lambda item: (item[0], item[1], item[2]))

        positions: Dict[str, Dict[str, Any]] = {}
        last_known_px: Dict[str, float] = {}
        anomalies: List[Dict[str, Any]] = []
        total_fees_by_ccy: Dict[str, float] = {}
        total_dividends_by_ccy: Dict[str, float] = {}
        external_cashflows_by_ccy: Dict[str, float] = {}

        # Track TWR sub-periods in base_ccy (exact when single-currency or FX rates available)
        twr_factor = 1.0
        twr_valid = True
        sub_start_val = float(cash_by_ccy.get(base_ccy, 0.0))

        def _rate_to_base(ccy_code: str) -> Optional[float]:
            c = str(ccy_code or base_ccy).strip().upper()
            if c == base_ccy:
                return 1.0
            if fx_rates and c in fx_rates and fx_rates[c] and float(fx_rates[c]) > 0:
                return float(fx_rates[c])
            return None

        def _estimate_nav_in_base() -> Optional[float]:
            total = 0.0
            for c_code, c_amt in cash_by_ccy.items():
                r = _rate_to_base(c_code)
                if r is None:
                    if abs(c_amt) > 1e-9:
                        return None
                    continue
                total += c_amt * r
            for sym, st in positions.items():
                if st["quantity"] <= 1e-9:
                    continue
                px = last_known_px.get(sym) or st["avg_cost"]
                r = _rate_to_base(st["currency"])
                if r is None or px <= 0:
                    return None
                total += st["quantity"] * px * r
            return total

        for _ts, _prio, _rid, kind, obj in timeline:
            if kind == "FILL":
                f: ExecutionFill = obj
                sym = str(f.symbol).strip().upper()
                ccy = str(f.fee_currency or base_ccy).strip().upper()
                ord_row = orders_by_id.get(int(f.order_id))
                strat_id = str(ord_row.strategy_id) if (ord_row and ord_row.strategy_id) else "unattributed"
                qty = float(f.fill_qty or 0.0)
                price = float(f.fill_price or 0.0)
                fee = float(f.fee or 0.0)
                side = str(f.side or "").upper()
                cash_by_ccy.setdefault(ccy, 0.0)
                total_fees_by_ccy[ccy] = total_fees_by_ccy.get(ccy, 0.0) + fee
                st = positions.setdefault(
                    sym,
                    {
                        "symbol": sym,
                        "market": (ord_row.market if ord_row else "us_equity"),
                        "currency": ccy,
                        "quantity": 0.0,
                        "cost_basis": 0.0,
                        "avg_cost": 0.0,
                        "realized_pnl": 0.0,
                        "fees": 0.0,
                        "dividends": 0.0,
                        "strategy_id": strat_id,
                        "strategy_label_zh": "未归因" if strat_id == "unattributed" else strat_id,
                    },
                )
                last_known_px[sym] = price
                st["fees"] += fee
                if side == "BUY":
                    notional = qty * price
                    cash_by_ccy[ccy] -= notional + fee
                    st["cost_basis"] += notional + fee
                    st["quantity"] += qty
                    st["avg_cost"] = st["cost_basis"] / st["quantity"] if st["quantity"] > 1e-12 else 0.0
                elif side == "SELL":
                    notional = qty * price
                    cash_by_ccy[ccy] += notional - fee
                    if qty > st["quantity"] + 1e-6:
                        anomalies.append(
                            {
                                "code": "OVERSELL",
                                "symbol": sym,
                                "fill_id": f.venue_fill_id,
                                "sold_qty": qty,
                                "held_qty": st["quantity"],
                            }
                        )
                    matched = min(st["quantity"], qty)
                    cost_removed = st["avg_cost"] * matched
                    st["realized_pnl"] += (price * matched - fee) - cost_removed
                    st["quantity"] = max(0.0, st["quantity"] - qty)
                    st["cost_basis"] = max(0.0, st["cost_basis"] - cost_removed) if st["quantity"] > 1e-9 else 0.0
                    st["avg_cost"] = (st["cost_basis"] / st["quantity"]) if st["quantity"] > 1e-9 else 0.0
                else:
                    anomalies.append({"code": "INVALID_SIDE", "fill_id": f.venue_fill_id, "side": side})
            else:
                ev: ManualLedgerEvent = obj
                etype = str(ev.event_type or "").upper()
                ccy = str(ev.currency or base_ccy).strip().upper()
                amt = abs(float(ev.amount or 0.0))
                cash_by_ccy.setdefault(ccy, 0.0)

                if etype in ("DEPOSIT", "WITHDRAW"):
                    signed_flow = amt if etype == "DEPOSIT" else -amt
                    flow_rate = _rate_to_base(ccy)
                    pre_nav = _estimate_nav_in_base()
                    if pre_nav is not None and flow_rate is not None:
                        if sub_start_val > 1e-9:
                            twr_factor *= pre_nav / sub_start_val
                        sub_start_val = pre_nav + signed_flow * flow_rate
                    else:
                        twr_valid = False
                    cash_by_ccy[ccy] += signed_flow
                    external_cashflows_by_ccy[ccy] = external_cashflows_by_ccy.get(ccy, 0.0) + signed_flow
                elif etype == "DIVIDEND":
                    cash_by_ccy[ccy] += amt
                    total_dividends_by_ccy[ccy] = total_dividends_by_ccy.get(ccy, 0.0) + amt
                    if ev.symbol and ev.symbol.upper() in positions:
                        positions[ev.symbol.upper()]["dividends"] += amt
                elif etype == "INTEREST":
                    cash_by_ccy[ccy] += amt
                elif etype == "FEE":
                    cash_by_ccy[ccy] -= amt
                    total_fees_by_ccy[ccy] = total_fees_by_ccy.get(ccy, 0.0) + amt
                elif etype == "SPLIT":
                    ratio = float(ev.split_ratio or 0.0)
                    sym = str(ev.symbol or "").strip().upper()
                    if ratio <= 0:
                        anomalies.append({"code": "INVALID_SPLIT_RATIO", "event_id": ev.external_event_id, "ratio": ratio})
                    elif sym in positions and positions[sym]["quantity"] > 1e-9:
                        st = positions[sym]
                        st["quantity"] = st["quantity"] * ratio
                        st["avg_cost"] = st["cost_basis"] / st["quantity"] if st["quantity"] > 1e-12 else 0.0
                        if sym in last_known_px and last_known_px[sym] > 0:
                            last_known_px[sym] = last_known_px[sym] / ratio

        # Resolve mark prices (NEVER treat missing price/FX as 0!)
        norm_marks: Dict[str, Optional[float]] = {}
        if mark_prices is not None:
            for k, v in mark_prices.items():
                norm_marks[str(k).strip().upper()] = float(v) if (v is not None and float(v) > 0) else None

        from trading.brokers.local_paper import LocalPaperAdapter

        serialized_positions: List[Dict[str, Any]] = []
        unvalued_positions: List[Dict[str, Any]] = []
        valued_holdings_by_ccy: Dict[str, float] = {}
        unrealized_by_ccy: Dict[str, float] = {}
        realized_by_ccy: Dict[str, float] = {}
        unvalued_ccys: set[str] = set()

        for sym, st in sorted(positions.items()):
            ccy = st["currency"]
            realized_by_ccy[ccy] = realized_by_ccy.get(ccy, 0.0) + float(st["realized_pnl"])
            qty = round(float(st["quantity"]), 8)
            if qty <= 1e-9:
                continue

            m_px: Optional[float] = None
            px_source = "UNAVAILABLE"
            if sym in norm_marks:
                m_px = norm_marks[sym]
                px_source = "USER_MARK" if m_px is not None else "MARK_MISSING"
            elif fetch_market_prices:
                resolved_px, src, is_stale = LocalPaperAdapter._resolve_mark_price(sym)
                if not is_stale and resolved_px > 0:
                    m_px = float(resolved_px)
                    px_source = src

            if m_px is None or m_px <= 0:
                unvalued_ccys.add(ccy)
                unvalued_entry = {
                    "symbol": sym,
                    "market": st["market"],
                    "currency": ccy,
                    "quantity": qty,
                    "avg_cost": round(float(st["avg_cost"]), 6),
                    "cost_basis": round(float(st["cost_basis"]), 4),
                    "market_price": None,
                    "market_value": None,
                    "unrealized_pnl": None,
                    "realized_pnl": round(float(st["realized_pnl"]), 4),
                    "fees": round(float(st["fees"]), 4),
                    "dividends": round(float(st["dividends"]), 4),
                    "strategy_id": st["strategy_id"],
                    "strategy_label_zh": st["strategy_label_zh"],
                    "valuation_status": "UNVALUED",
                    "price_source": px_source,
                    "reason": "MARK_PRICE_UNAVAILABLE",
                }
                unvalued_positions.append(unvalued_entry)
                serialized_positions.append(unvalued_entry)
                continue

            mv = round(qty * m_px, 4)
            upnl = round(mv - float(st["cost_basis"]), 4)
            pnl_pct = round((upnl / float(st["cost_basis"])) * 100.0, 2) if float(st["cost_basis"]) > 1e-9 else 0.0
            valued_holdings_by_ccy[ccy] = valued_holdings_by_ccy.get(ccy, 0.0) + mv
            unrealized_by_ccy[ccy] = unrealized_by_ccy.get(ccy, 0.0) + upnl
            serialized_positions.append(
                {
                    "symbol": sym,
                    "market": st["market"],
                    "currency": ccy,
                    "quantity": qty,
                    "avg_cost": round(float(st["avg_cost"]), 6),
                    "cost_basis": round(float(st["cost_basis"]), 4),
                    "market_price": round(m_px, 6),
                    "market_value": mv,
                    "unrealized_pnl": upnl,
                    "pnl_percent": pnl_pct,
                    "realized_pnl": round(float(st["realized_pnl"]), 4),
                    "fees": round(float(st["fees"]), 4),
                    "dividends": round(float(st["dividends"]), 4),
                    "strategy_id": st["strategy_id"],
                    "strategy_label_zh": st["strategy_label_zh"],
                    "valuation_status": "VALUED",
                    "price_source": px_source,
                }
            )

        all_ccys = sorted(
            set(cash_by_ccy.keys())
            | set(valued_holdings_by_ccy.keys())
            | set(realized_by_ccy.keys())
            | unvalued_ccys
        )
        cash_rounded = {c: round(float(cash_by_ccy.get(c, 0.0)), 4) for c in all_ccys}
        holdings_rounded = {c: round(float(valued_holdings_by_ccy.get(c, 0.0)), 4) for c in all_ccys}
        realized_rounded = {c: round(float(realized_by_ccy.get(c, 0.0)), 4) for c in all_ccys}
        unrealized_rounded: Dict[str, Optional[float]] = {
            c: (None if c in unvalued_ccys else round(float(unrealized_by_ccy.get(c, 0.0)), 4))
            for c in all_ccys
        }
        equity_by_ccy: Dict[str, Optional[float]] = {
            c: (
                None
                if c in unvalued_ccys
                else round(cash_rounded[c] + holdings_rounded[c], 4)
            )
            for c in all_ccys
        }
        valued_equity_excl_unvalued = {
            c: round(cash_rounded[c] + holdings_rounded[c], 4) for c in all_ccys
        }

        # Check multi-currency FX availability for base-currency consolidation & TWR
        base_equity: Optional[float] = None
        if not unvalued_positions:
            acc_base = 0.0
            fx_complete = True
            for c in all_ccys:
                eq_c = equity_by_ccy[c]
                if eq_c is None:
                    fx_complete = False
                    break
                r = _rate_to_base(c)
                if r is None:
                    if abs(eq_c) > 1e-9:
                        fx_complete = False
                        unvalued_positions.append(
                            {
                                "symbol": f"FX:{c}->{base_ccy}",
                                "currency": c,
                                "quantity": eq_c,
                                "reason": "FX_RATE_UNAVAILABLE",
                                "valuation_status": "UNVALUED",
                            }
                        )
                        break
                    continue
                acc_base += eq_c * r
            if fx_complete:
                base_equity = round(acc_base, 4)

        twr_return_pct: Optional[float] = None
        if twr_valid and base_equity is not None:
            if sub_start_val > 1e-9:
                twr_factor *= base_equity / sub_start_val
                twr_return_pct = round((twr_factor - 1.0) * 100.0, 4)
            elif abs(base_equity) <= 1e-9:
                twr_return_pct = 0.0

        reconciled_ok = len(anomalies) == 0

        if persist_snapshot:
            now_dt = _utcnow_naive()
            snap_cash = cash_rounded.get(base_ccy, 0.0)
            snap_holdings = holdings_rounded.get(base_ccy, 0.0)
            snap_upnl = float(unrealized_rounded.get(base_ccy) or 0.0)
            snap_equity = (
                float(equity_by_ccy[base_ccy])
                if equity_by_ccy.get(base_ccy) is not None
                else round(snap_cash + snap_holdings, 4)
            )
            balances_payload = [
                {
                    "currency": c,
                    "total": cash_rounded[c],
                    "available": cash_rounded[c],
                    "frozen": 0.0,
                    "usd_equivalent": cash_rounded[c] if c == "USD" else None,
                }
                for c in all_ccys
            ]
            snap = AccountSnapshot(
                account_id=acct.id,
                base_currency=base_ccy,
                total_equity=snap_equity,
                available_cash=snap_cash,
                holdings_value=snap_holdings,
                unrealized_pnl=snap_upnl,
                balances_json=json.dumps(balances_payload, ensure_ascii=False),
                positions_json=json.dumps(serialized_positions, ensure_ascii=False),
                synced_at=now_dt,
            )
            db.add(snap)
            acct.last_sync_at = now_dt
            acct.status = "ACTIVE"
            acct.last_error = None
            db.commit()

        return {
            "account_id": int(acct.id),
            "account_name": acct.name,
            "broker": acct.broker,
            "book_type": _classify_account_book(acct)[0],
            "base_currency": base_ccy,
            "initial_cash": initial_cash_by_ccy,
            "cash": cash_rounded,
            "holdings_value": holdings_rounded,
            "positions": serialized_positions,
            "unvalued_positions": unvalued_positions,
            "realized_pnl": realized_rounded,
            "unrealized_pnl": unrealized_rounded,
            "fees_total": {c: round(v, 4) for c, v in total_fees_by_ccy.items()},
            "dividends_total": {c: round(v, 4) for c, v in total_dividends_by_ccy.items()},
            "external_cashflows": {c: round(v, 4) for c, v in external_cashflows_by_ccy.items()},
            "equity_by_currency": equity_by_ccy,
            "valued_equity_excl_unvalued": valued_equity_excl_unvalued,
            "equity": base_equity,
            "equity_complete": len(unvalued_positions) == 0,
            "twr_return_pct": twr_return_pct,
            "fills_count": len(fills),
            "events_count": len(events),
            "anomalies": anomalies,
            "reconciled": reconciled_ok,
            "reconciled_at": datetime.now(timezone.utc).isoformat(),
        }
    finally:
        db.close()
