"""Manual account creation, CSV import and transaction events."""

from __future__ import annotations

import csv
import io
import json
import math
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.exc import IntegrityError

from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from models.trading import AccountSnapshot, BrokerAccount, ExecutionFill, ExecutionOrder, ManualLedgerEvent
from security.local_auth import enforce_manual_imported_account_scope

from . import _service, common
from .common import SessionLocal, _parse_json, _utcnow_naive, ensure_trading_tables
from .manual_reconciliation import reconcile_manual_ledger_account
from .serialization import _serialize_account


# ------------------------------------------------------------------
# Stage 7: Manual / CSV Trade Ledger, Corporate Actions & Exact Reconciliation (A06)
# ------------------------------------------------------------------

VALID_MANUAL_EVENT_TYPES = frozenset({"DEPOSIT", "WITHDRAW", "DIVIDEND", "INTEREST", "FEE", "SPLIT"})


def _parse_iso_datetime(raw: Any) -> datetime:
    if isinstance(raw, datetime):
        return raw.astimezone(timezone.utc).replace(tzinfo=None) if raw.tzinfo else raw
    s = str(raw or "").strip()
    if not s:
        return _utcnow_naive()
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt
    except Exception:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return _utcnow_naive()


def _parse_optional_float(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    s = str(raw).strip().replace(",", "")
    if not s:
        return None
    val = float(s)
    if not math.isfinite(val):
        raise ValueError(f"非有限数值：{raw}")
    return val


def create_manual_ledger_account(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Create a strictly isolated local `manual_imported` account book (allowed in local_research)."""
    ensure_trading_tables()
    name = str(payload.get("name") or "手工导入实盘账本").strip()[:96]
    if not name:
        name = "手工导入实盘账本"
    currency = str(payload.get("currency") or "USD").strip().upper()[:16] or "USD"
    init_cash_val = _parse_optional_float(payload.get("initial_cash"))
    initial_cash = 0.0 if init_cash_val is None else float(init_cash_val)
    if initial_cash < 0.0:
        raise ValueError("初始现金 initial_cash 不能为负数。")

    note = str(payload.get("note") or "").strip()[:240]
    cfg: Dict[str, Any] = {
        "initial_cash": round(initial_cash, 6),
        "currency": currency,
        "initial_cash_by_currency": {currency: round(initial_cash, 6)},
        "book_type": "manual_imported",
    }
    if note:
        cfg["note"] = note

    db = SessionLocal()
    try:
        _service(common)._ensure_defaults(db)
        acct = BrokerAccount(
            name=name,
            broker="manual_imported",
            environment="MANUAL",
            access_mode="MANUAL_LEDGER",
            credentials_encrypted=None,
            config_json=json.dumps(cfg, ensure_ascii=False),
            status="ACTIVE",
            is_default=False,
        )
        db.add(acct)
        db.flush()
        snap = AccountSnapshot(
            account_id=acct.id,
            base_currency=currency,
            total_equity=round(initial_cash, 4),
            available_cash=round(initial_cash, 4),
            holdings_value=0.0,
            unrealized_pnl=0.0,
            balances_json=json.dumps(
                [
                    {
                        "currency": currency,
                        "total": round(initial_cash, 4),
                        "available": round(initial_cash, 4),
                        "frozen": 0.0,
                        "usd_equivalent": round(initial_cash, 4) if currency == "USD" else None,
                    }
                ],
                ensure_ascii=False,
            ),
            positions_json="[]",
            synced_at=_utcnow_naive(),
        )
        db.add(snap)
        acct.last_sync_at = snap.synced_at
        db.commit()
        db.refresh(acct)
        db.refresh(snap)
        return _serialize_account(acct, snap)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _normalize_manual_symbol(raw_symbol: str, default_currency: str) -> Tuple[str, str, str]:
    sym_clean = str(raw_symbol or "").strip().upper()
    if not sym_clean:
        raise ValueError("缺少标的代码 symbol。")
    try:
        ident = resolve_symbol_identity(sym_clean)
        return (
            str(ident["canonical"]),
            str(ident.get("market") or "us_equity"),
            str(ident.get("currency") or default_currency or "USD").upper(),
        )
    except InvalidSymbolError:
        return sym_clean, "us_equity", (default_currency or "USD").upper()


def _normalize_csv_row(raw: Dict[str, Any]) -> Dict[str, Any]:
    lowered = {str(k or "").strip().lower(): v for k, v in raw.items() if k is not None}

    def _pick(*keys: str) -> Any:
        for k in keys:
            if k in lowered and lowered[k] is not None and str(lowered[k]).strip() != "":
                return lowered[k]
        return None

    return {
        "external_fill_id": _pick("external_fill_id", "external_event_id", "fill_id", "trade_id", "event_id", "id"),
        "event_type": _pick("event_type", "type", "action_type"),
        "symbol": _pick("symbol", "ticker"),
        "side": _pick("side", "direction"),
        "quantity": _pick("quantity", "qty", "shares"),
        "price": _pick("price", "fill_price", "exec_price"),
        "fee": _pick("fee", "commission"),
        "amount": _pick("amount", "cash_amount"),
        "currency": _pick("currency", "ccy"),
        "executed_at": _pick("executed_at", "event_time_utc", "filled_at", "timestamp", "date"),
        "split_ratio": _pick("split_ratio", "ratio"),
        "note": _pick("note", "memo", "remark"),
        "strategy_id": _pick("strategy_id"),
    }


def _parse_manual_csv_rows(csv_text: str) -> List[Dict[str, Any]]:
    cleaned = str(csv_text or "").lstrip("\ufeff").strip()
    if not cleaned:
        return []
    reader = csv.DictReader(io.StringIO(cleaned))
    if not reader.fieldnames:
        raise ValueError("CSV 缺少表头行。")
    rows: List[Dict[str, Any]] = []
    for raw in reader:
        if not any(str(v or "").strip() for v in raw.values()):
            continue
        rows.append(_normalize_csv_row(raw))
    return rows


def _insert_manual_row(
    db,
    acct: BrokerAccount,
    row: Dict[str, Any],
    *,
    default_currency: str,
    source_tag: str = "MANUAL_CSV",
) -> Tuple[str, Optional[str]]:
    """Insert one trade fill or corporate-action/cash event with per-account idempotent deduplication.

    Returns `(outcome, detail)` where outcome in `("fill", "event", "deduped")`.
    """
    norm = _normalize_csv_row(row)
    raw_event = str(norm.get("event_type") or "").strip().upper()
    raw_side = str(norm.get("side") or "").strip().upper()
    if raw_event in ("BUY", "SELL"):
        raw_side = raw_side or raw_event
        event_type = "TRADE"
    elif not raw_event or raw_event in ("TRADE", "FILL", "EXECUTION"):
        event_type = "TRADE"
    else:
        event_type = raw_event

    ext_id = str(norm.get("external_fill_id") or "").strip()[:128]
    if not ext_id:
        ext_id = f"manual-{uuid.uuid4().hex[:16]}"
    ccy = str(norm.get("currency") or default_currency or "USD").strip().upper()[:16] or "USD"
    exec_dt = _parse_iso_datetime(norm.get("executed_at"))
    note = str(norm.get("note") or "").strip()[:255] or None

    if event_type == "TRADE":
        if raw_side not in ("BUY", "SELL"):
            raise ValueError(f"成交行 {ext_id} 的 side 必须为 BUY 或 SELL（当前：{raw_side or '空'}）。")
        canon_sym, market, sym_ccy = _normalize_manual_symbol(str(norm.get("symbol") or ""), ccy)
        eff_ccy = str(norm.get("currency") or sym_ccy or default_currency or "USD").strip().upper()[:16]
        qty = _parse_optional_float(norm.get("quantity"))
        price = _parse_optional_float(norm.get("price"))
        fee = _parse_optional_float(norm.get("fee"))
        if qty is None or qty <= 0:
            raise ValueError(f"成交行 {ext_id} 的数量 quantity 必须大于 0。")
        if price is None or price <= 0:
            raise ValueError(f"成交行 {ext_id} 的成交价 price 必须大于 0。")
        fee_val = 0.0 if fee is None else float(fee)
        if fee_val < 0:
            raise ValueError(f"成交行 {ext_id} 的手续费 fee 不能为负数。")

        existing_fill = (
            db.query(ExecutionFill)
            .filter_by(account_id=acct.id, venue_fill_id=ext_id)
            .first()
        )
        if existing_fill is not None:
            return "deduped", ext_id

        raw_strat = str(norm.get("strategy_id") or "").strip()
        # NEVER forcibly attribute unlinked manual/CSV fills to any strategy.
        eff_strat = raw_strat if raw_strat else "unattributed"
        client_oid = f"manual:{acct.id}:{ext_id}"[:96]
        ord_row = ExecutionOrder(
            client_order_id=client_oid,
            broker_order_id=ext_id[:128],
            account_id=acct.id,
            broker="manual_imported",
            environment=acct.environment,
            strategy_id=eff_strat,
            source=source_tag,
            symbol=canon_sym,
            market=market,
            side=raw_side,
            order_type="LIMIT",
            quantity=round(qty, 8),
            limit_price=round(price, 8),
            reference_price=round(price, 8),
            filled_qty=round(qty, 8),
            accounted_filled_qty=round(qty, 8),
            filled_avg_price=round(price, 8),
            fee=round(fee_val, 8),
            currency=eff_ccy,
            status="FILLED",
            close_reason="MANUAL_CLOSE" if raw_side == "SELL" else None,
            note=note,
            created_at=exec_dt,
            updated_at=exec_dt,
        )
        try:
            with db.begin_nested():
                db.add(ord_row)
                db.flush()
                fill_row = ExecutionFill(
                    order_id=ord_row.id,
                    account_id=acct.id,
                    broker="manual_imported",
                    client_order_id=client_oid,
                    broker_order_id=ext_id[:128],
                    venue_fill_id=ext_id,
                    symbol=canon_sym,
                    side=raw_side,
                    fill_qty=round(qty, 8),
                    fill_price=round(price, 8),
                    fee=round(fee_val, 8),
                    fee_currency=eff_ccy,
                    filled_at=exec_dt,
                    raw_json=json.dumps(
                        {
                            "source": source_tag,
                            "strategy_id": eff_strat,
                            "strategy_label_zh": "未归因" if eff_strat == "unattributed" else eff_strat,
                            "note": note,
                        },
                        ensure_ascii=False,
                    )[:1000],
                )
                db.add(fill_row)
                db.flush()
            return "fill", ext_id
        except IntegrityError:
            return "deduped", ext_id

    if event_type not in VALID_MANUAL_EVENT_TYPES:
        raise ValueError(
            f"不支持的账本事件类型：{event_type}（仅支持 TRADE/DEPOSIT/WITHDRAW/DIVIDEND/INTEREST/FEE/SPLIT）。"
        )

    existing_evt = (
        db.query(ManualLedgerEvent)
        .filter_by(account_id=acct.id, external_event_id=ext_id)
        .first()
    )
    if existing_evt is not None:
        return "deduped", ext_id

    sym_clean: Optional[str] = None
    if norm.get("symbol"):
        sym_clean, _, sym_ccy = _normalize_manual_symbol(str(norm.get("symbol")), ccy)
        if not norm.get("currency"):
            ccy = sym_ccy

    split_ratio_val: Optional[float] = None
    amount_val = 0.0
    if event_type == "SPLIT":
        if not sym_clean:
            raise ValueError(f"拆股事件 {ext_id} 必须指定 symbol。")
        ratio = _parse_optional_float(norm.get("split_ratio"))
        if ratio is None:
            ratio = _parse_optional_float(norm.get("quantity"))
        if ratio is None or ratio <= 0:
            raise ValueError(f"拆股事件 {ext_id} 的 split_ratio 必须大于 0。")
        split_ratio_val = float(ratio)
    else:
        explicit_amt = _parse_optional_float(norm.get("amount"))
        if explicit_amt is not None:
            amount_val = abs(float(explicit_amt))
        elif event_type == "FEE":
            fee_v = _parse_optional_float(norm.get("fee"))
            px_v = _parse_optional_float(norm.get("price"))
            amount_val = abs(float(fee_v if fee_v is not None else (px_v or 0.0)))
        else:
            q_v = _parse_optional_float(norm.get("quantity"))
            p_v = _parse_optional_float(norm.get("price"))
            if q_v is not None and p_v is not None and q_v > 0 and p_v > 0:
                amount_val = abs(float(q_v) * float(p_v))
            elif p_v is not None and p_v > 0:
                amount_val = abs(float(p_v))
            elif q_v is not None and q_v > 0:
                amount_val = abs(float(q_v))
            else:
                amount_val = 0.0
        if amount_val <= 0:
            raise ValueError(f"事件 {ext_id} ({event_type}) 的金额必须大于 0。")

    evt_row = ManualLedgerEvent(
        account_id=acct.id,
        external_event_id=ext_id,
        event_type=event_type,
        symbol=sym_clean,
        currency=ccy,
        amount=round(amount_val, 8),
        split_ratio=split_ratio_val,
        event_time_utc=exec_dt,
        note=note,
        raw_json=json.dumps({k: v for k, v in norm.items() if v is not None}, ensure_ascii=False)[:1000],
    )
    try:
        with db.begin_nested():
            db.add(evt_row)
            db.flush()
        return "event", ext_id
    except IntegrityError:
        return "deduped", ext_id


def record_manual_trade_or_event(
    account_id: int,
    payload: Dict[str, Any],
    *,
    mark_prices: Optional[Dict[str, Optional[float]]] = None,
) -> Dict[str, Any]:
    """Record a single manual trade fill or corporate-action/cashflow event into a `manual_imported` account."""
    return import_manual_ledger_csv(
        account_id,
        {
            "rows": [payload],
            "mark_prices": mark_prices if mark_prices is not None else payload.get("mark_prices"),
            "source_tag": "MANUAL_ENTRY",
        },
    )


def import_manual_ledger_csv(account_id: int, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Import manual/CSV fills & corporate actions with per-account idempotent deduplication (A06)."""
    ensure_trading_tables()
    db = SessionLocal()
    try:
        acct = db.query(BrokerAccount).filter_by(id=int(account_id)).first()
        if acct is None:
            raise LookupError(f"账户 #{account_id} 不存在。")
        enforce_manual_imported_account_scope(acct)

        cfg = _parse_json(acct.config_json, {})
        cfg_dict = dict(cfg) if isinstance(cfg, dict) else {}
        default_ccy = str(cfg_dict.get("currency") or "USD").strip().upper() or "USD"

        if payload.get("initial_cash") is not None:
            init_v = _parse_optional_float(payload.get("initial_cash"))
            if init_v is None or init_v < 0:
                raise ValueError("initial_cash 必须为非负数字。")
            cfg_dict["initial_cash"] = round(float(init_v), 6)
            init_map = dict(cfg_dict.get("initial_cash_by_currency") or {})
            init_map[default_ccy] = round(float(init_v), 6)
            cfg_dict["initial_cash_by_currency"] = init_map
            acct.config_json = json.dumps(cfg_dict, ensure_ascii=False)

        rows: List[Dict[str, Any]] = []
        if isinstance(payload.get("csv_text"), str) and payload["csv_text"].strip():
            rows.extend(_parse_manual_csv_rows(payload["csv_text"]))
        if isinstance(payload.get("rows"), list):
            for r in payload["rows"]:
                if isinstance(r, dict):
                    rows.append(r)

        source_tag = str(payload.get("source_tag") or "MANUAL_CSV").strip()[:32]
        imported_fills = 0
        imported_events = 0
        deduped = 0
        errors: List[Dict[str, Any]] = []

        for idx, row in enumerate(rows, start=1):
            try:
                outcome, _ = _insert_manual_row(
                    db,
                    acct,
                    row,
                    default_currency=default_ccy,
                    source_tag=source_tag,
                )
                if outcome == "fill":
                    imported_fills += 1
                elif outcome == "event":
                    imported_events += 1
                else:
                    deduped += 1
            except ValueError as exc:
                errors.append({"row": idx, "message": str(exc)})

        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    raw_marks = payload.get("mark_prices")
    mark_prices: Optional[Dict[str, Optional[float]]] = (
        dict(raw_marks) if isinstance(raw_marks, dict) else None
    )
    fetch_market = bool(payload.get("fetch_market_prices", mark_prices is None))
    reconciliation = reconcile_manual_ledger_account(
        int(account_id),
        mark_prices=mark_prices,
        fx_rates=payload.get("fx_rates") if isinstance(payload.get("fx_rates"), dict) else None,
        persist_snapshot=True,
        fetch_market_prices=fetch_market,
    )
    return {
        "account_id": int(account_id),
        "imported_fills": imported_fills,
        "imported_events": imported_events,
        "deduped": deduped,
        "total_processed": imported_fills + imported_events + deduped,
        "errors": errors,
        "reconciliation": reconciliation,
    }
