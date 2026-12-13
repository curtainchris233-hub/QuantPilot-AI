"""QuantPilot AI 2.0 Strict 4-Book Portfolio, Allocation & Trade Journal APIs.

Implements:
  - `GET /api/v2/portfolio/books`:
    * Strictly isolated per-book summaries for `local_paper`, `manual_imported`,
      `broker_readonly`, and `shadow_virtual`.
    * Every book enforces `live_execution_locked_off: True`; NEVER computes a cross-book sum.
    * Passing `aggregate_books=true` immediately returns HTTP 400 `CROSS_BOOK_AGGREGATION_FORBIDDEN`.
  - `GET /api/v2/portfolio/books/{book_type}`:
    * Detailed single-book positions, cash, equity, concentration warnings (45% single-sector threshold),
      and tri-state attribution (`ATTRIBUTED_STRICT | ATTRIBUTED_DEVIATED | UNATTRIBUTED`).
  - `POST /api/v2/portfolio/books/manual/import-csv`:
    * Idempotent CSV import strictly into `manual_imported`, deduplicating on deterministic
      SHA-256 hash of `(date, symbol, side, shares, price)` and never touching `local_paper`.
  - `POST /api/v2/portfolio/allocate`:
    * Delegates exclusively to `quant_core.portfolio_optimizer.optimize_portfolio` (`equal_weight`,
      `inv_vol`, `risk_parity`, `vol_target`, `hrp`, `herc`, `min_cvar`) and `execution_model.py`
      turnover cost drag, returning weights, current->target deltas, or explicit `INFEASIBLE`.
  - `GET /api/v2/portfolio/journal` & `PATCH /api/v2/portfolio/journal/{entry_id}/note`:
    * Immutable `frozen_judgment_hash`, attribution tag, entry bar timestamp for 1-click replay jump,
      and editable post-trade reflection notes that never mutate the frozen judgment.
"""

from __future__ import annotations

import base64
import binascii
import csv
from datetime import datetime, timezone
import hashlib
import io
import json
import math
from pathlib import Path
import tempfile
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple
from urllib.parse import quote

from fastapi import APIRouter, Body, HTTPException, Query
import numpy as np
import pandas as pd
from sqlalchemy.exc import IntegrityError

from config import get_backups_dir, resolve_user_data_dir
import database
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from models.market import FundamentalSnapshotRecord
from models.shadow import ShadowSession
from models.trading import (
    AccountSnapshot,
    BrokerAccount,
    ExecutionFill,
    ExecutionOrder,
    StrategyPosition,
    TradeJournalNote,
)
from quant_core.portfolio_optimizer import SUPPORTED_METHODS, optimize_portfolio
from schemas.v2 import (
    V2ManualCsvImportResponse,
    V2PortfolioAllocateResponse,
    V2PortfolioBookDetailResponse,
    V2PortfolioBooksResponse,
    V2PortfolioJournalResponse,
    V2TradeJournalNoteUpdateResponse,
)
from schemas.v2_restore import (
    V2BackupCreateRequest,
    V2BackupCreateResponse,
    V2BackupListResponse,
    V2RestoreDryRunRequest,
    V2RestoreDryRunResponse,
)
from security.ledger_audit_standalone import (
    create_wal_safe_backup,
    list_backups_in_dir,
    resolve_safe_backup_path,
    run_sandbox_restore_dry_run,
)
from storage.local_market_store import LocalMarketStore, local_market_store
from trading.execution_service import (
    _ensure_defaults,
    ensure_trading_tables,
    reconcile_manual_ledger_account,
)

router = APIRouter(prefix="/api/v2/portfolio", tags=["v2-portfolio"])

CANONICAL_BOOK_TYPES: Tuple[str, ...] = (
    "local_paper",
    "manual_imported",
    "broker_readonly",
    "shadow_virtual",
)

BOOK_LABELS_ZH: Dict[str, str] = {
    "local_paper": "本地模拟盘（虚拟资金）",
    "manual_imported": "手工/CSV 实盘导入账本",
    "broker_readonly": "只读券商快照账本",
    "shadow_virtual": "零资金影子前向验证账本",
}

SINGLE_SECTOR_CONCENTRATION_THRESHOLD: float = 0.45

_BUILTIN_SECTOR_FALLBACK: Dict[str, str] = {
    "NVDA": "Technology",
    "AAPL": "Technology",
    "MSFT": "Technology",
    "AVGO": "Technology",
    "AMD": "Technology",
    "MU": "Technology",
    "ASML": "Technology",
    "TSM": "Technology",
    "ANET": "Technology",
    "GOOGL": "Communication Services",
    "META": "Communication Services",
    "AMZN": "Consumer Discretionary",
    "TSLA": "Consumer Discretionary",
    "JPM": "Financials",
    "XOM": "Energy",
    "LLY": "Healthcare",
    "SPY": "Broad Index ETF",
    "QQQ": "Broad Index ETF",
    "GLD": "Commodities ETF",
    "TLT": "Fixed Income ETF",
    "BIL": "Cash Equivalents ETF",
    "0700.HK": "Communication Services",
    "600519.SH": "Consumer Staples",
    "BTC-USDT": "Crypto",
    "ETH-USDT": "Crypto",
}


def _get_market_store() -> LocalMarketStore:
    """Indirection seam so tests can inject an isolated LocalMarketStore."""
    return local_market_store


def _utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _parse_json(raw: Optional[str], fallback: Any) -> Any:
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or isinstance(val, bool):
        return default
    try:
        f = float(val)
    except (TypeError, ValueError):
        return default
    return f if math.isfinite(f) else default


def _normalize_book_type(raw: str) -> str:
    cleaned = str(raw or "").strip().lower()
    if cleaned in CANONICAL_BOOK_TYPES:
        return cleaned
    raise HTTPException(
        status_code=400,
        detail={
            "code": "INVALID_BOOK_TYPE",
            "message": f"Unsupported book_type {raw!r}; expected one of {list(CANONICAL_BOOK_TYPES)}.",
        },
    )


def _classify_v2_book(account: BrokerAccount) -> Optional[str]:
    broker = str(getattr(account, "broker", "") or "").strip().lower()
    access_mode = str(getattr(account, "access_mode", "") or "").strip().upper()
    if broker == "local_paper":
        return "local_paper"
    if broker == "manual_imported":
        return "manual_imported"
    if access_mode == "READ_ONLY":
        return "broker_readonly"
    return None


def _ensure_v2_portfolio_tables() -> None:
    ensure_trading_tables()
    ShadowSession.__table__.create(bind=database.engine, checkfirst=True)
    FundamentalSnapshotRecord.__table__.create(bind=database.engine, checkfirst=True)


def _resolve_sector_map(db, symbols: Sequence[str]) -> Dict[str, str]:
    sym_set = {str(s).strip().upper() for s in symbols if str(s).strip()}
    sector_map: Dict[str, str] = {}
    if sym_set:
        try:
            rows = (
                db.query(FundamentalSnapshotRecord)
                .filter(FundamentalSnapshotRecord.canonical_symbol.in_(list(sym_set)))
                .all()
            )
            for r in rows:
                if r.sector and str(r.sector).strip():
                    sector_map[str(r.canonical_symbol).strip().upper()] = str(r.sector).strip()
        except Exception:
            pass
    for sym in sym_set:
        if sym not in sector_map:
            sector_map[sym] = _BUILTIN_SECTOR_FALLBACK.get(sym, "Unknown")
    return sector_map


def _classify_order_attribution(order: ExecutionOrder, book_type: str) -> str:
    """Classify an order into tri-state attribution: ATTRIBUTED_STRICT | ATTRIBUTED_DEVIATED | UNATTRIBUTED."""
    strat = str(order.strategy_id or "").strip().lower()
    source = str(order.source or "").strip().upper()
    close_reason = str(order.close_reason or "").strip().upper()
    entry_snap = _parse_json(order.entry_snapshot_json, {})

    if not strat or strat in ("unattributed", "manual", "none"):
        return "UNATTRIBUTED"
    if book_type == "manual_imported" and source in ("MANUAL_CSV", "MANUAL_ENTRY", "MANUAL") and strat in ("", "unattributed", "manual"):
        return "UNATTRIBUTED"
    if isinstance(entry_snap, Mapping) and entry_snap.get("deviated_from_plan") is True:
        return "ATTRIBUTED_DEVIATED"
    if close_reason == "MANUAL_CLOSE" and source != "BOT":
        return "ATTRIBUTED_DEVIATED"
    return "ATTRIBUTED_STRICT"


def _compute_order_frozen_judgment_hash(order: ExecutionOrder) -> str:
    """Compute immutable SHA-256 judgment digest exclusively from frozen execution fields."""
    payload = {
        "order_id": int(order.id),
        "client_order_id": str(order.client_order_id or ""),
        "account_id": int(order.account_id),
        "symbol": str(order.symbol or ""),
        "side": str(order.side or ""),
        "quantity": f"{_safe_float(order.quantity):.8f}",
        "reference_price": f"{_safe_float(order.reference_price):.8f}",
        "strategy_id": str(order.strategy_id or ""),
        "entry_snapshot_json": str(order.entry_snapshot_json or ""),
        "created_at_utc": _iso_utc(order.created_at),
    }
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _extract_positions_from_broker_accounts(
    db,
    accounts: Sequence[BrokerAccount],
    book_type: str,
) -> Tuple[float, Dict[str, float], float, float, List[Dict[str, Any]]]:
    """Load strictly single-book cash, equity, and positions for broker-backed books."""
    total_cash = 0.0
    total_holdings = 0.0
    total_equity = 0.0
    cash_by_ccy: Dict[str, float] = {}
    positions: List[Dict[str, Any]] = []

    for acct in accounts:
        snap = (
            db.query(AccountSnapshot)
            .filter_by(account_id=acct.id)
            .order_by(AccountSnapshot.synced_at.desc(), AccountSnapshot.id.desc())
            .first()
        )
        if snap is not None:
            acct_cash = _safe_float(snap.available_cash)
            acct_hold = _safe_float(snap.holdings_value)
            acct_eq = _safe_float(snap.total_equity)
            total_cash += acct_cash
            total_holdings += acct_hold
            total_equity += acct_eq
            ccy = str(snap.base_currency or "USD").upper()
            cash_by_ccy[ccy] = round(cash_by_ccy.get(ccy, 0.0) + acct_cash, 6)

            raw_pos = _parse_json(snap.positions_json, [])
            if isinstance(raw_pos, list) and raw_pos:
                for p in raw_pos:
                    if not isinstance(p, Mapping):
                        continue
                    qty = _safe_float(p.get("quantity"))
                    if abs(qty) <= 1e-12:
                        continue
                    sym = str(p.get("symbol") or "").strip().upper()
                    avg_px = _safe_float(p.get("avg_entry_price") or p.get("avg_cost"))
                    mark_px = _safe_float(p.get("mark_price") or p.get("market_price") or avg_px)
                    mv = _safe_float(p.get("market_value"), default=qty * mark_px)
                    strat_id = str(p.get("strategy_id") or "").strip()
                    attr_state = (
                        "UNATTRIBUTED"
                        if (not strat_id or strat_id.lower() in ("unattributed", "manual"))
                        else str(p.get("attribution_state") or "ATTRIBUTED_STRICT").upper()
                    )
                    positions.append(
                        {
                            "account_id": int(acct.id),
                            "symbol": sym,
                            "quantity": round(qty, 8),
                            "avg_entry_price": round(avg_px, 6),
                            "mark_price": round(mark_px, 6),
                            "market_value": round(mv, 6),
                            "currency": str(p.get("currency") or ccy).upper(),
                            "sector": str(p.get("sector") or "").strip() or None,
                            "strategy_id": strat_id or "unattributed",
                            "attribution_state": attr_state,
                        }
                    )
                continue

        # Fallback to config initial cash + StrategyPosition / ExecutionFill when no AccountSnapshot yet
        cfg = _parse_json(acct.config_json, {})
        init_cash = _safe_float(cfg.get("initial_cash"), default=100_000.0 if book_type == "local_paper" else 0.0)
        ccy = str(cfg.get("currency") or "USD").upper()

        if book_type == "manual_imported":
            fills = (
                db.query(ExecutionFill)
                .filter_by(account_id=acct.id)
                .order_by(ExecutionFill.filled_at.asc(), ExecutionFill.id.asc())
                .all()
            )
            qty_by_sym: Dict[str, float] = {}
            cost_by_sym: Dict[str, float] = {}
            last_px_by_sym: Dict[str, float] = {}
            cash_val = init_cash
            for fl in fills:
                sym = str(fl.symbol).upper()
                q = _safe_float(fl.fill_qty)
                px = _safe_float(fl.fill_price)
                fee = _safe_float(fl.fee)
                last_px_by_sym[sym] = px
                if str(fl.side).upper() == "BUY":
                    cash_val -= q * px + fee
                    qty_by_sym[sym] = qty_by_sym.get(sym, 0.0) + q
                    cost_by_sym[sym] = cost_by_sym.get(sym, 0.0) + q * px
                elif str(fl.side).upper() == "SELL":
                    cash_val += q * px - fee
                    prev_q = qty_by_sym.get(sym, 0.0)
                    new_q = max(0.0, prev_q - q)
                    if prev_q > 1e-12:
                        cost_by_sym[sym] = cost_by_sym.get(sym, 0.0) * (new_q / prev_q)
                    qty_by_sym[sym] = new_q
            hold_val = 0.0
            for sym, q in sorted(qty_by_sym.items()):
                if q <= 1e-9:
                    continue
                avg_px = cost_by_sym.get(sym, 0.0) / q
                mark_px = last_px_by_sym.get(sym, avg_px)
                mv = q * mark_px
                hold_val += mv
                positions.append(
                    {
                        "account_id": int(acct.id),
                        "symbol": sym,
                        "quantity": round(q, 8),
                        "avg_entry_price": round(avg_px, 6),
                        "mark_price": round(mark_px, 6),
                        "market_value": round(mv, 6),
                        "currency": ccy,
                        "sector": None,
                        "strategy_id": "unattributed",
                        "attribution_state": "UNATTRIBUTED",
                    }
                )
            total_cash += cash_val
            total_holdings += hold_val
            total_equity += cash_val + hold_val
            cash_by_ccy[ccy] = round(cash_by_ccy.get(ccy, 0.0) + cash_val, 6)
        else:
            strat_rows = (
                db.query(StrategyPosition)
                .filter(StrategyPosition.account_id == acct.id, StrategyPosition.quantity > 1e-9)
                .all()
            )
            hold_val = 0.0
            for sp in strat_rows:
                qty = _safe_float(sp.quantity)
                avg_px = _safe_float(sp.avg_entry_price)
                mv = qty * avg_px
                hold_val += mv
                sid = str(sp.strategy_id or "").strip()
                attr_state = (
                    "UNATTRIBUTED"
                    if (not sid or sid.lower() in ("unattributed", "manual"))
                    else "ATTRIBUTED_STRICT"
                )
                positions.append(
                    {
                        "account_id": int(acct.id),
                        "symbol": str(sp.symbol).upper(),
                        "quantity": round(qty, 8),
                        "avg_entry_price": round(avg_px, 6),
                        "mark_price": round(avg_px, 6),
                        "market_value": round(mv, 6),
                        "currency": str(sp.currency or ccy).upper(),
                        "sector": None,
                        "strategy_id": sid or "unattributed",
                        "attribution_state": attr_state,
                    }
                )
            acct_cash = max(0.0, init_cash - hold_val) if snap is None else _safe_float(snap.available_cash)
            total_cash += acct_cash
            total_holdings += hold_val
            total_equity += acct_cash + hold_val
            cash_by_ccy[ccy] = round(cash_by_ccy.get(ccy, 0.0) + acct_cash, 6)

    return (
        round(total_cash, 6),
        cash_by_ccy,
        round(total_holdings, 6),
        round(total_equity, 6),
        positions,
    )


def _extract_shadow_virtual_book(
    db,
) -> Tuple[int, float, Dict[str, float], float, float, List[Dict[str, Any]]]:
    """Load strictly isolated read-only `shadow_virtual` forward validation book."""
    sessions = db.query(ShadowSession).filter(ShadowSession.is_archived.is_(False)).all()
    total_cash = 0.0
    total_holdings = 0.0
    total_equity = 0.0
    cash_by_ccy: Dict[str, float] = {}
    positions: List[Dict[str, Any]] = []

    for sess in sessions:
        ccy = str(sess.currency or "USD").upper()
        s_cash = _safe_float(sess.cash)
        s_eq = _safe_float(sess.current_equity, default=s_cash)
        s_qty = _safe_float(sess.position_qty)
        s_entry = _safe_float(sess.avg_entry_price)
        s_mv = max(0.0, s_eq - s_cash) if s_qty > 1e-9 else 0.0
        if s_qty > 1e-9 and s_mv <= 0.0:
            s_mv = s_qty * s_entry

        total_cash += s_cash
        total_holdings += s_mv
        total_equity += s_eq
        cash_by_ccy[ccy] = round(cash_by_ccy.get(ccy, 0.0) + s_cash, 6)

        if s_qty > 1e-9:
            mark_px = (s_mv / s_qty) if s_qty > 1e-9 else s_entry
            positions.append(
                {
                    "session_id": int(sess.id),
                    "symbol": str(sess.symbol).upper(),
                    "quantity": round(s_qty, 8),
                    "avg_entry_price": round(s_entry, 6),
                    "mark_price": round(mark_px, 6),
                    "market_value": round(s_mv, 6),
                    "currency": ccy,
                    "sector": None,
                    "strategy_id": str(sess.strategy_id or "shadow"),
                    "attribution_state": "ATTRIBUTED_STRICT",
                }
            )

    return (
        len(sessions),
        round(total_cash, 6),
        cash_by_ccy,
        round(total_holdings, 6),
        round(total_equity, 6),
        positions,
    )


def _build_concentration_and_attribution(
    db,
    positions: List[Dict[str, Any]],
    total_holdings: float,
    total_equity: float,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, int], str]:
    """Attach sector weights, 45% single-sector warnings, and tri-state attribution summary."""
    denom = total_holdings if total_holdings > 1e-9 else (total_equity if total_equity > 1e-9 else 0.0)
    sector_lookup = _resolve_sector_map(db, [p["symbol"] for p in positions])

    sector_values: Dict[str, float] = {}
    attr_counts: Dict[str, int] = {
        "ATTRIBUTED_STRICT": 0,
        "ATTRIBUTED_DEVIATED": 0,
        "UNATTRIBUTED": 0,
    }

    enriched: List[Dict[str, Any]] = []
    for p in positions:
        item = dict(p)
        sec = item.get("sector") or sector_lookup.get(item["symbol"], "Unknown")
        item["sector"] = sec
        mv = max(0.0, _safe_float(item.get("market_value")))
        item["weight"] = round(mv / denom, 6) if denom > 0 else 0.0
        sector_values[sec] = sector_values.get(sec, 0.0) + mv

        state = str(item.get("attribution_state") or "UNATTRIBUTED").upper()
        if state not in attr_counts:
            state = "UNATTRIBUTED"
        item["attribution_state"] = state
        attr_counts[state] += 1
        enriched.append(item)

    warnings: List[Dict[str, Any]] = []
    if denom > 0:
        for sec, sec_val in sorted(sector_values.items()):
            sec_w = sec_val / denom
            if sec_w >= SINGLE_SECTOR_CONCENTRATION_THRESHOLD - 1e-9:
                warnings.append(
                    {
                        "code": "SINGLE_SECTOR_CONCENTRATION",
                        "sector": sec,
                        "weight": round(sec_w, 6),
                        "threshold": SINGLE_SECTOR_CONCENTRATION_THRESHOLD,
                        "severity": "WARNING",
                        "message": (
                            f"Sector '{sec}' accounts for {sec_w * 100:.1f}% of book holdings, "
                            f"exceeding the {SINGLE_SECTOR_CONCENTRATION_THRESHOLD * 100:.0f}% single-sector threshold."
                        ),
                    }
                )

    if attr_counts["UNATTRIBUTED"] > 0 and attr_counts["ATTRIBUTED_STRICT"] == 0 and attr_counts["ATTRIBUTED_DEVIATED"] == 0:
        book_attr = "UNATTRIBUTED"
    elif attr_counts["ATTRIBUTED_DEVIATED"] > 0:
        book_attr = "ATTRIBUTED_DEVIATED"
    elif attr_counts["ATTRIBUTED_STRICT"] > 0:
        book_attr = "ATTRIBUTED_STRICT"
    else:
        book_attr = "UNATTRIBUTED"

    return enriched, warnings, attr_counts, book_attr


@router.get("/books", response_model=V2PortfolioBooksResponse)
def get_v2_portfolio_books(
    aggregate_books: bool = Query(
        default=False,
        description="Forbidden cross-book aggregation flag; setting true always returns HTTP 400.",
    ),
) -> Dict[str, Any]:
    """Return strictly isolated summaries for all 4 books (ZERO cross-book sums)."""
    if aggregate_books:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "CROSS_BOOK_AGGREGATION_FORBIDDEN",
                "message": (
                    "CROSS_BOOK_AGGREGATION_FORBIDDEN: Summing cash, holdings, or equity across "
                    "local_paper, manual_imported, broker_readonly, and shadow_virtual is strictly prohibited."
                ),
            },
        )

    _ensure_v2_portfolio_tables()
    db = database.SessionLocal()
    try:
        _ensure_defaults(db)
        all_accounts = db.query(BrokerAccount).order_by(BrokerAccount.id.asc()).all()
        by_book: Dict[str, List[BrokerAccount]] = {
            "local_paper": [],
            "manual_imported": [],
            "broker_readonly": [],
        }
        for acct in all_accounts:
            b_type = _classify_v2_book(acct)
            if b_type in by_book:
                by_book[b_type].append(acct)

        books_out: Dict[str, Dict[str, Any]] = {}
        for b_type in ("local_paper", "manual_imported", "broker_readonly"):
            accts = by_book[b_type]
            cash, cash_ccy, hold_val, eq_val, pos = _extract_positions_from_broker_accounts(
                db, accts, b_type
            )
            books_out[b_type] = {
                "book_type": b_type,
                "label_zh": BOOK_LABELS_ZH[b_type],
                "live_execution_locked_off": True,
                "read_only": b_type == "broker_readonly",
                "accounts_count": len(accts),
                "positions_count": len(pos),
                "cash": cash,
                "cash_by_currency": cash_ccy,
                "holdings_value": hold_val,
                "equity": eq_val,
            }

        sess_cnt, s_cash, s_ccy, s_hold, s_eq, s_pos = _extract_shadow_virtual_book(db)
        books_out["shadow_virtual"] = {
            "book_type": "shadow_virtual",
            "label_zh": BOOK_LABELS_ZH["shadow_virtual"],
            "live_execution_locked_off": True,
            "read_only": True,
            "sessions_count": sess_cnt,
            "positions_count": len(s_pos),
            "cash": s_cash,
            "cash_by_currency": s_ccy,
            "holdings_value": s_hold,
            "equity": s_eq,
        }

        return {
            "cross_book_aggregation_forbidden": True,
            "live_execution_locked_off": True,
            "books": books_out,
        }
    finally:
        db.close()


@router.get("/books/{book_type}", response_model=V2PortfolioBookDetailResponse)
def get_v2_portfolio_book_detail(book_type: str) -> Dict[str, Any]:
    """Return isolated positions, cash, equity, 45% sector warnings, and attribution for ONE book."""
    canon_book = _normalize_book_type(book_type)
    _ensure_v2_portfolio_tables()
    db = database.SessionLocal()
    try:
        _ensure_defaults(db)
        if canon_book == "shadow_virtual":
            sess_cnt, cash, cash_ccy, hold_val, eq_val, raw_pos = _extract_shadow_virtual_book(db)
            accounts_meta: List[Dict[str, Any]] = []
            read_only = True
        else:
            all_accounts = db.query(BrokerAccount).order_by(BrokerAccount.id.asc()).all()
            matching = [a for a in all_accounts if _classify_v2_book(a) == canon_book]
            cash, cash_ccy, hold_val, eq_val, raw_pos = _extract_positions_from_broker_accounts(
                db, matching, canon_book
            )
            accounts_meta = [
                {
                    "id": int(a.id),
                    "name": a.name,
                    "broker": a.broker,
                    "environment": a.environment,
                    "access_mode": a.access_mode,
                    "status": a.status,
                }
                for a in matching
            ]
            sess_cnt = 0
            read_only = canon_book == "broker_readonly"

        positions, warnings, attr_counts, book_attr = _build_concentration_and_attribution(
            db, raw_pos, hold_val, eq_val
        )

        return {
            "book_type": canon_book,
            "label_zh": BOOK_LABELS_ZH[canon_book],
            "live_execution_locked_off": True,
            "read_only": read_only,
            "accounts": accounts_meta,
            "sessions_count": sess_cnt,
            "cash": cash,
            "cash_by_currency": cash_ccy,
            "holdings_value": hold_val,
            "equity": eq_val,
            "positions": positions,
            "concentration_threshold": SINGLE_SECTOR_CONCENTRATION_THRESHOLD,
            "concentration_warnings": warnings,
            "attribution_state": book_attr,
            "attribution_breakdown": attr_counts,
        }
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Idempotent Manual CSV Import into `manual_imported` ONLY
# ---------------------------------------------------------------------------


def _compute_csv_row_hash(
    date_norm: str,
    symbol: str,
    side: str,
    shares: float,
    price: float,
) -> str:
    """Deterministic SHA-256 dedupe key for `(date, symbol, side, shares, price)`."""
    canonical = f"{date_norm}|{symbol.upper()}|{side.upper()}|{shares:.8f}|{price:.8f}"
    return "csvhash-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]


def _parse_csv_datetime(raw: Any) -> Tuple[str, datetime]:
    s = str(raw or "").strip()
    if not s:
        raise ValueError("Missing date/executed_at value.")
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        dt = datetime.fromisoformat(f"{s}T00:00:00+00:00")
        return s, dt.replace(tzinfo=None)
    norm = s.replace(" ", "T")
    if norm.endswith("Z"):
        norm = norm[:-1] + "+00:00"
    dt = datetime.fromisoformat(norm)
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc)
    else:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.isoformat().replace("+00:00", "Z"), dt.replace(tzinfo=None)


def _get_or_create_manual_account(
    db,
    *,
    account_id: Optional[int],
    account_name: Optional[str],
    initial_cash: Optional[float],
    currency: str,
) -> BrokerAccount:
    if account_id is not None:
        acct = db.query(BrokerAccount).filter_by(id=int(account_id)).first()
        if acct is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "ACCOUNT_NOT_FOUND", "message": f"Account #{account_id} not found."},
            )
        if acct.broker != "manual_imported" or str(acct.access_mode or "").upper() != "MANUAL_LEDGER":
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "BOOK_ISOLATION_VIOLATION",
                    "message": (
                        f"CSV import can ONLY target book_type='manual_imported' "
                        f"(blocked attempt on broker={acct.broker!r})."
                    ),
                },
            )
        return acct

    acct = (
        db.query(BrokerAccount)
        .filter(BrokerAccount.broker == "manual_imported")
        .order_by(BrokerAccount.id.asc())
        .first()
    )
    if acct is not None:
        return acct

    eff_cash = max(0.0, _safe_float(initial_cash, default=0.0))
    cfg = {
        "currency": currency,
        "initial_cash": round(eff_cash, 6),
        "initial_cash_by_currency": {currency: round(eff_cash, 6)},
        "book_type": "manual_imported",
        "live_execution_locked_off": True,
    }
    acct = BrokerAccount(
        name=(str(account_name or "").strip()[:96] or "手工/CSV 导入账本"),
        broker="manual_imported",
        environment="MANUAL",
        access_mode="MANUAL_LEDGER",
        config_json=json.dumps(cfg, ensure_ascii=False),
        status="ACTIVE",
        is_default=False,
    )
    db.add(acct)
    db.flush()
    return acct


@router.post("/books/manual/import-csv", response_model=V2ManualCsvImportResponse)
def import_v2_manual_csv(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Idempotently import CSV trades into `manual_imported`, deduping on `(date, symbol, side, shares, price)` hash."""
    _ensure_v2_portfolio_tables()

    csv_text = str(payload.get("csv_text") or "").lstrip("\ufeff").strip()
    raw_rows: List[Dict[str, Any]] = []
    if csv_text:
        reader = csv.DictReader(io.StringIO(csv_text))
        if not reader.fieldnames:
            raise HTTPException(
                status_code=400,
                detail={"code": "INVALID_CSV", "message": "CSV header row is missing."},
            )
        for row in reader:
            if any(str(v or "").strip() for v in row.values()):
                raw_rows.append({str(k or "").strip().lower(): v for k, v in row.items() if k is not None})
    if isinstance(payload.get("rows"), list):
        for r in payload["rows"]:
            if isinstance(r, Mapping):
                raw_rows.append({str(k or "").strip().lower(): v for k, v in r.items() if k is not None})

    if not raw_rows:
        raise HTTPException(
            status_code=400,
            detail={"code": "EMPTY_CSV", "message": "No valid rows found in csv_text/rows."},
        )

    default_ccy = str(payload.get("currency") or "USD").strip().upper()[:16] or "USD"
    account_id_raw = payload.get("account_id")
    account_id_int = int(account_id_raw) if account_id_raw is not None else None
    init_cash_opt = payload.get("initial_cash")

    imported_count = 0
    deduped_count = 0
    errors: List[Dict[str, Any]] = []

    db = database.SessionLocal()
    try:
        acct = _get_or_create_manual_account(
            db,
            account_id=account_id_int,
            account_name=payload.get("account_name"),
            initial_cash=init_cash_opt,
            currency=default_ccy,
        )
        if init_cash_opt is not None:
            cfg = _parse_json(acct.config_json, {})
            cfg_dict = dict(cfg) if isinstance(cfg, dict) else {}
            cash_f = max(0.0, _safe_float(init_cash_opt, default=0.0))
            cfg_dict["initial_cash"] = round(cash_f, 6)
            init_map = dict(cfg_dict.get("initial_cash_by_currency") or {})
            init_map[default_ccy] = round(cash_f, 6)
            cfg_dict["initial_cash_by_currency"] = init_map
            acct.config_json = json.dumps(cfg_dict, ensure_ascii=False)

        seen_in_batch: set[str] = set()
        for idx, row in enumerate(raw_rows, start=1):
            try:
                raw_date = (
                    row.get("date")
                    or row.get("executed_at")
                    or row.get("timestamp")
                    or row.get("filled_at")
                )
                date_norm, exec_dt = _parse_csv_datetime(raw_date)

                raw_sym = str(row.get("symbol") or row.get("ticker") or "").strip().upper()
                if not raw_sym:
                    raise ValueError("Missing symbol.")
                try:
                    ident = resolve_symbol_identity(raw_sym)
                    canon_sym = str(ident["canonical"])
                    market = str(ident.get("market") or "us_equity")
                    sym_ccy = str(ident.get("currency") or default_ccy).upper()
                except InvalidSymbolError:
                    canon_sym = raw_sym
                    market = "us_equity"
                    sym_ccy = default_ccy

                side = str(row.get("side") or row.get("direction") or "").strip().upper()
                if side not in ("BUY", "SELL"):
                    raise ValueError(f"Invalid side {side!r}; expected BUY or SELL.")

                shares = _safe_float(row.get("shares") if row.get("shares") not in (None, "") else (row.get("quantity") or row.get("qty")), default=-1.0)
                price = _safe_float(row.get("price") if row.get("price") not in (None, "") else row.get("fill_price"), default=-1.0)
                fee = _safe_float(row.get("fee") if row.get("fee") not in (None, "") else row.get("commission"), default=0.0)
                if shares <= 0 or price <= 0 or fee < 0:
                    raise ValueError("shares and price must be > 0 and fee must be >= 0.")

                row_ccy = str(row.get("currency") or sym_ccy or default_ccy).strip().upper()[:16]
                note = str(row.get("note") or row.get("memo") or "").strip()[:255] or None

                dedupe_hash = _compute_csv_row_hash(date_norm, canon_sym, side, shares, price)
                if dedupe_hash in seen_in_batch:
                    deduped_count += 1
                    continue
                seen_in_batch.add(dedupe_hash)

                existing = (
                    db.query(ExecutionFill)
                    .filter_by(account_id=acct.id, venue_fill_id=dedupe_hash)
                    .first()
                )
                if existing is not None:
                    deduped_count += 1
                    continue

                client_oid = f"manual:{acct.id}:{dedupe_hash}"[:96]
                ord_row = ExecutionOrder(
                    client_order_id=client_oid,
                    broker_order_id=dedupe_hash,
                    account_id=acct.id,
                    broker="manual_imported",
                    environment="MANUAL",
                    strategy_id="unattributed",
                    source="MANUAL_CSV",
                    symbol=canon_sym,
                    market=market,
                    side=side,
                    order_type="LIMIT",
                    quantity=round(shares, 8),
                    limit_price=round(price, 8),
                    reference_price=round(price, 8),
                    filled_qty=round(shares, 8),
                    accounted_filled_qty=round(shares, 8),
                    filled_avg_price=round(price, 8),
                    fee=round(fee, 8),
                    currency=row_ccy,
                    status="FILLED",
                    close_reason="MANUAL_CLOSE" if side == "SELL" else None,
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
                            broker_order_id=dedupe_hash,
                            venue_fill_id=dedupe_hash,
                            symbol=canon_sym,
                            side=side,
                            fill_qty=round(shares, 8),
                            fill_price=round(price, 8),
                            fee=round(fee, 8),
                            fee_currency=row_ccy,
                            filled_at=exec_dt,
                            raw_json=json.dumps(
                                {
                                    "dedupe_hash": dedupe_hash,
                                    "date": date_norm,
                                    "symbol": canon_sym,
                                    "side": side,
                                    "shares": round(shares, 8),
                                    "price": round(price, 8),
                                    "attribution_state": "UNATTRIBUTED",
                                },
                                ensure_ascii=False,
                            )[:1000],
                        )
                        db.add(fill_row)
                        db.flush()
                    imported_count += 1
                except IntegrityError:
                    deduped_count += 1
            except ValueError as exc:
                errors.append({"row": idx, "message": str(exc)})

        db.commit()
        acct_id_final = int(acct.id)
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    mark_prices_raw = payload.get("mark_prices")
    mark_prices = dict(mark_prices_raw) if isinstance(mark_prices_raw, Mapping) else None
    reconciliation = reconcile_manual_ledger_account(
        acct_id_final,
        mark_prices=mark_prices,
        persist_snapshot=True,
        fetch_market_prices=False,
    )
    return {
        "book_type": "manual_imported",
        "account_id": acct_id_final,
        "live_execution_locked_off": True,
        "imported_count": imported_count,
        "deduped_count": deduped_count,
        "total_processed": imported_count + deduped_count,
        "errors": errors,
        "reconciliation": reconciliation,
    }


# ---------------------------------------------------------------------------
# Portfolio Optimizer Allocation Endpoint (`skfolio` + `execution_model.py`)
# ---------------------------------------------------------------------------


def _build_returns_from_local_store(symbols: Sequence[str]) -> Tuple[Optional[pd.DataFrame], Optional[str]]:
    store = _get_market_store()
    close_maps: Dict[str, Dict[str, float]] = {}
    for raw_sym in symbols:
        sym = str(raw_sym).strip().upper()
        snap = store.query_snapshot(sym, interval="1d", adjustment=None, include_user_imported=True)
        if not snap or not snap.get("bars"):
            return None, f"Local closed daily bars unavailable for symbol '{sym}'."
        c_map: Dict[str, float] = {}
        for bar in snap["bars"]:
            if bar.get("closed") is False:
                continue
            d = str(bar.get("session_date") or bar.get("date") or "")[:10]
            px = _safe_float(bar.get("close"), default=-1.0)
            if len(d) == 10 and px > 0:
                c_map[d] = px
        if len(c_map) < 3:
            return None, f"Insufficient local daily bars for symbol '{sym}' ({len(c_map)} < 3)."
        close_maps[sym] = c_map

    shared_dates = sorted(set.intersection(*(set(m.keys()) for m in close_maps.values())))
    if len(shared_dates) < 3:
        return None, f"Insufficient overlapping daily dates across {list(close_maps.keys())} ({len(shared_dates)} < 3)."

    ordered_syms = list(close_maps.keys())
    prices = np.array([[close_maps[s][d] for s in ordered_syms] for d in shared_dates], dtype=float)
    rets = np.diff(prices, axis=0) / np.maximum(prices[:-1], 1e-12)
    return pd.DataFrame(rets, index=shared_dates[1:], columns=ordered_syms), None


@router.post("/allocate", response_model=V2PortfolioAllocateResponse)
def allocate_v2_portfolio(payload: Dict[str, Any] = Body(...)) -> Dict[str, Any]:
    """Run deterministic portfolio optimization via `quant_core.portfolio_optimizer` + `execution_model.py`."""
    method = str(payload.get("method") or "risk_parity").strip().lower()
    returns_input = payload.get("returns")
    symbols_input = payload.get("symbols")
    current_weights_raw = payload.get("current_weights")

    if returns_input is None:
        if not isinstance(symbols_input, list) or len(symbols_input) == 0:
            return {
                "status": "INFEASIBLE",
                "method": method,
                "engine": "constraint_validator",
                "weights": {},
                "deltas": {},
                "cash_weight": 0.0,
                "estimated_cost_drag": 0.0,
                "estimated_cost_drag_bps": 0.0,
                "cost_model": "backtest.execution_model",
                "infeasibility_reason": "Either 'returns' matrix or non-empty 'symbols' list is required.",
                "diagnostics": {"supported_methods": list(SUPPORTED_METHODS)},
                "live_execution_locked_off": True,
            }
        rets_df, err = _build_returns_from_local_store(symbols_input)
        if rets_df is None:
            return {
                "status": "INFEASIBLE",
                "method": method,
                "engine": "local_market_store",
                "weights": {},
                "deltas": {},
                "cash_weight": 0.0,
                "estimated_cost_drag": 0.0,
                "estimated_cost_drag_bps": 0.0,
                "cost_model": "backtest.execution_model",
                "infeasibility_reason": err or "Insufficient local return history.",
                "diagnostics": {"symbols": symbols_input},
                "live_execution_locked_off": True,
            }
        returns_input = rets_df

    result = optimize_portfolio(
        returns_input,
        method=method,
        symbols=symbols_input if isinstance(symbols_input, list) else None,
        min_weight=payload.get("min_weight", 0.0),
        max_weight=payload.get("max_weight", 1.0),
        target_vol=payload.get("target_vol"),
        current_weights=current_weights_raw,
        max_turnover=payload.get("max_turnover"),
        annualization_factor=float(payload.get("annualization_factor", 252.0)),
        notional=float(payload.get("notional", 100_000.0)),
        cost_multiplier=float(payload.get("cost_multiplier", 1.0)),
        prices=payload.get("prices") if isinstance(payload.get("prices"), Mapping) else None,
        cvar_beta=float(payload.get("cvar_beta", 0.95)),
    )

    res_dict = result.to_dict()
    curr_map: Dict[str, float] = {}
    if isinstance(current_weights_raw, Mapping):
        curr_map = {str(k).strip(): _safe_float(v) for k, v in current_weights_raw.items() if str(k).strip()}

    deltas: Dict[str, float] = {}
    if result.status == "OK":
        all_syms = sorted(set(result.weights.keys()) | set(curr_map.keys()))
        for sym in all_syms:
            deltas[sym] = round(float(result.weights.get(sym, 0.0)) - float(curr_map.get(sym, 0.0)), 8)

    res_dict["current_weights"] = curr_map
    res_dict["deltas"] = deltas
    res_dict["live_execution_locked_off"] = True
    return res_dict


# ---------------------------------------------------------------------------
# Immutable Trade Journal & Editable Post-Trade Reflection Notes
# ---------------------------------------------------------------------------


def _serialize_journal_note(note_row: Optional[TradeJournalNote]) -> Optional[Dict[str, Any]]:
    if note_row is None:
        return None
    raw_tags = _parse_json(note_row.tags_json, [])
    tags = [str(t).strip() for t in raw_tags if str(t).strip()] if isinstance(raw_tags, list) else []
    return {
        "id": int(note_row.id),
        "order_id": int(note_row.order_id),
        "reason_note": note_row.reason_note,
        "deviation_note": note_row.deviation_note,
        "next_rule_to_test": note_row.next_rule_to_test,
        "tags": tags,
        "updated_at_utc": _iso_utc(note_row.updated_at),
    }


@router.get("/journal", response_model=V2PortfolioJournalResponse)
def get_v2_portfolio_journal(
    book_type: Optional[str] = Query(default=None),
    symbol: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> Dict[str, Any]:
    """Return trade journal entries with immutable `frozen_judgment_hash`, replay timestamp, and editable notes."""
    canon_book: Optional[str] = None
    if book_type and book_type.strip():
        canon_book = _normalize_book_type(book_type)

    _ensure_v2_portfolio_tables()
    db = database.SessionLocal()
    try:
        accts = db.query(BrokerAccount).all()
        acct_book: Dict[int, str] = {}
        for a in accts:
            b = _classify_v2_book(a)
            if b:
                acct_book[int(a.id)] = b

        notes_map: Dict[int, Dict[str, Any]] = {}
        for n in db.query(TradeJournalNote).all():
            ser = _serialize_journal_note(n)
            if ser is not None:
                notes_map[int(n.order_id)] = ser

        q = db.query(ExecutionOrder)
        if symbol and symbol.strip():
            q = q.filter(ExecutionOrder.symbol == symbol.strip().upper())
        orders = q.order_by(ExecutionOrder.created_at.desc(), ExecutionOrder.id.desc()).limit(limit * 2).all()

        entries: List[Dict[str, Any]] = []
        for ord_row in orders:
            b_type = acct_book.get(int(ord_row.account_id), "local_paper")
            if canon_book and b_type != canon_book:
                continue
            entry_ts = _iso_utc(ord_row.created_at)
            sym_enc = quote(str(ord_row.symbol or "").strip().upper(), safe="")
            replay_url = (
                f"/stock/{sym_enc}?tf=1d&replay_cutoff_utc={quote(entry_ts, safe='')}"
                if entry_ts
                else f"/stock/{sym_enc}?tf=1d"
            )
            entries.append(
                {
                    "entry_id": int(ord_row.id),
                    "order_id": int(ord_row.id),
                    "book_type": b_type,
                    "symbol": ord_row.symbol,
                    "side": ord_row.side,
                    "quantity": round(_safe_float(ord_row.filled_qty or ord_row.quantity), 8),
                    "reference_price": round(_safe_float(ord_row.reference_price), 6),
                    "filled_avg_price": (
                        round(_safe_float(ord_row.filled_avg_price), 6)
                        if ord_row.filled_avg_price is not None
                        else None
                    ),
                    "fee": round(_safe_float(ord_row.fee), 6),
                    "currency": str(ord_row.currency or "USD").upper(),
                    "status": ord_row.status,
                    "attribution_tag": _classify_order_attribution(ord_row, b_type),
                    "frozen_judgment_hash": _compute_order_frozen_judgment_hash(ord_row),
                    "entry_bar_timestamp_utc": entry_ts,
                    "replay_jump_url": replay_url,
                    "post_trade_note": notes_map.get(int(ord_row.id)),
                }
            )
            if len(entries) >= limit:
                break

        return {
            "count": len(entries),
            "live_execution_locked_off": True,
            "entries": entries,
        }
    finally:
        db.close()


@router.patch("/journal/{entry_id}/note", response_model=V2TradeJournalNoteUpdateResponse)
def patch_v2_portfolio_journal_note(
    entry_id: int,
    payload: Dict[str, Any] = Body(...),
) -> Dict[str, Any]:
    """Edit post-trade reflection note while strictly preserving `frozen_judgment_hash`."""
    _ensure_v2_portfolio_tables()
    db = database.SessionLocal()
    try:
        ord_row = db.query(ExecutionOrder).filter_by(id=int(entry_id)).first()
        if ord_row is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "JOURNAL_ENTRY_NOT_FOUND", "message": f"Journal entry #{entry_id} not found."},
            )

        pre_hash = _compute_order_frozen_judgment_hash(ord_row)
        note_row = db.query(TradeJournalNote).filter_by(order_id=int(entry_id)).first()
        if note_row is None:
            note_row = TradeJournalNote(order_id=int(entry_id))
            db.add(note_row)

        if "reason_note" in payload or "note_text" in payload or "note" in payload:
            raw_reason = (
                payload["reason_note"]
                if "reason_note" in payload
                else (payload["note_text"] if "note_text" in payload else payload.get("note"))
            )
            note_row.reason_note = str(raw_reason).strip()[:2000] if raw_reason not in (None, "") else None
        if "deviation_note" in payload:
            raw_dev = payload.get("deviation_note")
            note_row.deviation_note = str(raw_dev).strip()[:2000] if raw_dev not in (None, "") else None
        if "next_rule_to_test" in payload:
            raw_next = payload.get("next_rule_to_test")
            note_row.next_rule_to_test = str(raw_next).strip()[:2000] if raw_next not in (None, "") else None
        if "tags" in payload:
            raw_tags = payload.get("tags")
            if isinstance(raw_tags, list):
                tag_items = [str(t).strip()[:48] for t in raw_tags if str(t).strip()]
            elif isinstance(raw_tags, str):
                tag_items = [t.strip()[:48] for t in raw_tags.split(",") if t.strip()]
            else:
                tag_items = []
            note_row.tags_json = json.dumps(list(dict.fromkeys(tag_items))[:12], ensure_ascii=False)

        note_row.updated_at = _utcnow_naive()
        db.commit()
        db.refresh(note_row)
        db.refresh(ord_row)

        post_hash = _compute_order_frozen_judgment_hash(ord_row)
        return {
            "status": "SAVED",
            "entry_id": int(entry_id),
            "frozen_judgment_hash": post_hash,
            "frozen_judgment_preserved": post_hash == pre_hash,
            "live_execution_locked_off": True,
            "post_trade_note": _serialize_journal_note(note_row),
        }
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


# ---------------------------------------------------------------------------
# A34 WAL-Safe SQLite Backups & 4-Gate Isolated Sandbox Restore Dry-Run
# ---------------------------------------------------------------------------

MAX_RESTORE_DRY_RUN_BYTES: int = 128 * 1024 * 1024


def _get_backup_dir() -> Path:
    """Resolve the local SQLite backup directory (indirection seam for isolated tests)."""
    if resolve_user_data_dir() is not None:
        bdir = get_backups_dir(ensure_dirs=True)
    else:
        sqlite_path = database._sqlite_path_from_engine(database.engine)
        if sqlite_path is not None:
            bdir = (sqlite_path.parent / "backups").resolve()
        else:
            bdir = get_backups_dir(ensure_dirs=True)
    bdir.mkdir(parents=True, exist_ok=True)
    return bdir


@router.get("/backups", response_model=V2BackupListResponse)
def list_v2_portfolio_backups() -> Dict[str, Any]:
    """List local `.db` backups with safe filenames only (zero host path exposure)."""
    backups = list_backups_in_dir(_get_backup_dir())
    return {
        "count": len(backups),
        "backups": backups,
        "live_execution_locked_off": True,
    }


@router.post("/backup/create", response_model=V2BackupCreateResponse)
def create_v2_portfolio_backup(
    payload: Optional[V2BackupCreateRequest] = Body(default=None),
) -> Dict[str, Any]:
    """Create a WAL-safe online backup + `.sha256` sidecar of the current file-backed SQLite DB."""
    sqlite_path = database._sqlite_path_from_engine(database.engine)
    if sqlite_path is None or not sqlite_path.is_file() or sqlite_path.stat().st_size == 0:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "SQLITE_FILE_DB_REQUIRED",
                "message": (
                    "WAL-safe backup requires a file-backed SQLite database; "
                    "in-memory or non-SQLite databases are unsupported."
                ),
            },
        )

    label = payload.label if payload is not None else "manual"
    try:
        meta = create_wal_safe_backup(sqlite_path, _get_backup_dir(), label=label)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(
            status_code=400,
            detail={"code": "BACKUP_CREATE_FAILED", "message": str(exc)},
        ) from exc

    return {
        "status": "CREATED",
        **meta,
        "live_execution_locked_off": True,
    }


@router.post("/backup/restore-dry-run", response_model=V2RestoreDryRunResponse)
def restore_v2_portfolio_dry_run(
    payload: V2RestoreDryRunRequest = Body(...),
) -> Dict[str, Any]:
    """Run the 4-gate A34 restore dry-run inside an isolated temp sandbox (NEVER touches live DB)."""
    raw_filename = (payload.backup_filename or "").strip() if payload.backup_filename is not None else ""
    raw_b64 = (payload.base64_db_bytes or "").strip() if payload.base64_db_bytes is not None else ""

    if raw_filename and raw_b64:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "AMBIGUOUS_RESTORE_SOURCE",
                "message": "Provide either 'backup_filename' or 'base64_db_bytes', not both.",
            },
        )
    if not raw_filename and not raw_b64:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "MISSING_RESTORE_SOURCE",
                "message": "Either 'backup_filename' or 'base64_db_bytes' is required.",
            },
        )

    expected_sha256 = payload.expected_sha256

    if raw_filename:
        try:
            candidate_path = resolve_safe_backup_path(_get_backup_dir(), raw_filename)
        except ValueError as exc:
            raise HTTPException(
                status_code=400,
                detail={"code": "INVALID_BACKUP_FILENAME", "message": str(exc)},
            ) from exc
        if not candidate_path.is_file():
            raise HTTPException(
                status_code=404,
                detail={
                    "code": "BACKUP_NOT_FOUND",
                    "message": "Requested backup file was not found in local backups directory.",
                },
            )
        report = run_sandbox_restore_dry_run(candidate_path, expected_sha256=expected_sha256)
        report["source_kind"] = "backup_file"
        report["candidate_name"] = candidate_path.name
    else:
        max_b64_chars = (MAX_RESTORE_DRY_RUN_BYTES * 4 // 3) + 64
        if len(raw_b64) > max_b64_chars:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "PAYLOAD_TOO_LARGE",
                    "message": "Uploaded base64 backup payload exceeds maximum allowed size.",
                },
            )
        try:
            decoded_bytes = base64.b64decode(raw_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "INVALID_BASE64_PAYLOAD",
                    "message": "Provided base64_db_bytes is not valid Base64.",
                },
            ) from exc
        if len(decoded_bytes) > MAX_RESTORE_DRY_RUN_BYTES:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "PAYLOAD_TOO_LARGE",
                    "message": "Decoded backup payload exceeds maximum allowed size.",
                },
            )
        with tempfile.TemporaryDirectory(prefix="qp_a34_upload_") as tmp_dir:
            uploaded_path = Path(tmp_dir) / "uploaded_candidate.db"
            uploaded_path.write_bytes(decoded_bytes)
            report = run_sandbox_restore_dry_run(uploaded_path, expected_sha256=expected_sha256)
        report["source_kind"] = "uploaded_bytes"
        report["candidate_name"] = "uploaded_candidate.db"

    if not report.get("can_hot_swap", False):
        fail_code = str(report.get("failure_code") or "LEDGER_CONSERVATION_FAILED")
        fail_msg = str(
            report.get("failure_message")
            or "Restore dry-run failed; hot swap disabled and live database untouched."
        )
        raise HTTPException(
            status_code=422,
            detail={
                "code": fail_code,
                "message": fail_msg,
                "report": report,
            },
        )

    return report


__all__ = ["router"]
