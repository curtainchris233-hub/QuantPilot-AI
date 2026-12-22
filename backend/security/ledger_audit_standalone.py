"""Standalone zero-engine-dependency SQLite ledger conservation audit & A34 restore sandbox.

Architectural Mandate (QuantPilot AI 2.0 / ADR / Cross-Review 7.3):
- Strictly stdlib-only: ZERO imports from quant_core, backtest, trading, engine,
  database, config, models, or SQLAlchemy so audit proofs can NEVER be circular.
- Performs 5 double-entry conservation invariants across legacy/current tables
  (`engine_deployments`/`deployments`, `engine_virtual_orders`/`virtual_orders`,
  `engine_virtual_positions`/`virtual_positions`, `engine_formal_signals`,
  `broker_accounts`, `execution_orders`, `execution_fills`, `manual_ledger_events`,
  `account_snapshots`, `strategy_positions`, `shadow_sessions`, `shadow_trades`,
  `risk_policies`) AND QuantPilot 2.0/2.1 unified 6-table ledgers (`accounts`,
  `ledger_orders`, `ledger_fills`, `ledger_cash_events`, `position_lots`,
  `equity_snapshots`).
- Provides WAL-safe online backup (`sqlite3.Connection.backup`) + `.sha256` sidecar
  and 4-gate isolated sandbox restore dry-run that NEVER touches any live database.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple
from zoneinfo import ZoneInfo

ABS_TOL = 0.01
CASH_ABS_TOL = 0.01
QTY_TOL = 1e-6

SQLITE_HEADER_MAGIC = b"SQLite format 3\x00"
MIN_SQLITE_BYTES = 100

INVARIANT_IDS: Tuple[str, ...] = (
    "1_cash_conservation",
    "2_zero_oversell_positions",
    "3_valuation_equity_honesty",
    "4_fill_integrity_zero_orphans",
    "5_book_isolation_and_backfill_exclusion",
)

VALID_V2_BOOK_TYPES = frozenset(
    {"SHADOW_VIRTUAL", "LOCAL_PAPER", "MANUAL_IMPORTED", "BROKER_READONLY"}
)

KNOWN_QUANTPILOT_LEDGER_TABLES = frozenset(
    {
        "engine_deployments",
        "engine_virtual_orders",
        "engine_virtual_positions",
        "deployments",
        "virtual_orders",
        "virtual_positions",
        "broker_accounts",
        "execution_orders",
        "execution_fills",
        "manual_ledger_events",
        "account_snapshots",
        "strategy_positions",
        "shadow_sessions",
        "shadow_trades",
        "accounts",
        "ledger_orders",
        "ledger_fills",
        "ledger_cash_events",
        "position_lots",
        "equity_snapshots",
    }
)

KNOWN_QUANTPILOT_CORE_TABLES = KNOWN_QUANTPILOT_LEDGER_TABLES | frozenset(
    {
        "engine_formal_signals",
        "engine_virtual_valuations",
        "risk_policies",
        "trade_journal_notes",
        "app_settings",
        "historical_bars",
        "investment_hypotheses",
        "local_research_jobs",
        "parquet_snapshot_manifests",
    }
)

_MARKET_TZ = {
    "US": "America/New_York",
    "HK": "Asia/Hong_Kong",
    "CN": "Asia/Shanghai",
    "CRYPTO": "UTC",
}

_SAFE_LABEL_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_SHA256_HEX_RE = re.compile(r"^[0-9a-f]{64}$")
_SAFE_BACKUP_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,180}\.db$")


def _utcnow_iso() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _market_today(market: Any, now: Optional[datetime] = None) -> str:
    key = str(market or "US").strip().upper()
    tz = ZoneInfo(_MARKET_TZ.get(key, "UTC"))
    return (now or datetime.now(timezone.utc)).astimezone(tz).date().isoformat()


def _close(a: Any, b: Any, *, abs_tol: float = ABS_TOL, rel_tol: float = 1e-6) -> bool:
    try:
        left, right = float(a), float(b)
    except (TypeError, ValueError):
        return False
    if not (math.isfinite(left) and math.isfinite(right)):
        return False
    return abs(left - right) <= max(abs_tol, abs(right) * rel_tol)


def _safe_float(val: Any, default: float = 0.0) -> float:
    if val is None or isinstance(val, bool):
        return default
    try:
        out = float(val)
    except (TypeError, ValueError):
        return default
    return out if math.isfinite(out) else default


def _parse_json(raw: Any, fallback: Any) -> Any:
    if raw is None or raw == "":
        return fallback
    if not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return fallback


def _encode_sqlite_uri_path(path: Path) -> str:
    posix = path.expanduser().resolve().as_posix()
    return posix.replace("%", "%25").replace("?", "%3F").replace("#", "%23")


def _open_readonly_sqlite(db_path: Path, *, immutable: bool = False) -> sqlite3.Connection:
    resolved = db_path.expanduser().resolve()
    if immutable:
        uri = f"file:{_encode_sqlite_uri_path(resolved)}?mode=ro&immutable=1"
        conn = sqlite3.connect(uri, uri=True, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn
    try:
        conn = sqlite3.connect(str(resolved), timeout=30.0)
        conn.execute("PRAGMA query_only = ON")
        conn.row_factory = sqlite3.Row
        return conn
    except sqlite3.OperationalError:
        uri = f"file:{_encode_sqlite_uri_path(resolved)}?mode=ro"
        conn = sqlite3.connect(uri, uri=True, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn


def sha256_file(path: Path | str) -> str:
    """Compute SHA-256 hex digest of a file in streaming chunks."""
    target = Path(path)
    digest = hashlib.sha256()
    with target.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _has_sqlite_magic_header(path: Path) -> bool:
    try:
        if not path.is_file() or path.stat().st_size < MIN_SQLITE_BYTES:
            return False
        with path.open("rb") as handle:
            head = handle.read(len(SQLITE_HEADER_MAGIC))
        return head == SQLITE_HEADER_MAGIC
    except OSError:
        return False


def _read_sha256_sidecar(db_file: Path) -> Optional[str]:
    sidecar = Path(f"{db_file}.sha256")
    if not sidecar.is_file():
        return None
    try:
        raw = sidecar.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    if not raw:
        return None
    token = raw.split()[0].strip().lower()
    return token if _SHA256_HEX_RE.match(token) else None


def _table_columns(conn: sqlite3.Connection, table_name: str) -> Set[str]:
    rows = conn.execute(f'PRAGMA table_info("{table_name}")').fetchall()
    return {str(row["name"]) for row in rows}


def _fetch_rows(
    conn: sqlite3.Connection,
    sql: str,
    params: Sequence[Any] = (),
) -> List[Dict[str, Any]]:
    cur = conn.execute(sql, params)
    return [dict(row) for row in cur.fetchall()]


def reconstruct_positions(
    orders: List[Dict[str, Any]],
) -> Tuple[Dict[str, Dict[str, float]], List[Dict[str, Any]]]:
    """Replay filled orders chronologically to rebuild qty, weighted cost basis, and realized PnL.

    Returns `(positions, oversells)` where any SELL exceeding current held qty (+1e-6)
    is recorded in `oversells` for the caller to report as FAIL.
    """
    filled = [order for order in orders if str(order.get("status") or "").upper() == "FILLED"]
    filled.sort(
        key=lambda order: (
            str(order.get("filled_bar_date") or order.get("signal_bar_date") or ""),
            int(order.get("id") or 0),
        )
    )
    positions: Dict[str, Dict[str, float]] = {}
    oversells: List[Dict[str, Any]] = []
    for order in filled:
        symbol = str(order["symbol"])
        state = positions.setdefault(symbol, {"qty": 0.0, "avg": 0.0, "realized": 0.0})
        qty = _safe_float(order.get("filled_qty"))
        price = _safe_float(order.get("fill_price"))
        notional = _safe_float(order.get("notional"))
        fee = _safe_float(order.get("fee"))
        side = str(order.get("side") or "").upper()
        if side == "BUY":
            total_qty = state["qty"] + qty
            if total_qty > 1e-12:
                state["avg"] = (state["qty"] * state["avg"] + notional + fee) / total_qty
            state["qty"] = total_qty
        elif side == "SELL":
            if qty > state["qty"] + QTY_TOL:
                oversells.append(
                    {
                        "symbol": symbol,
                        "order_id": int(order.get("id") or 0),
                        "sold_qty": qty,
                        "held_qty": state["qty"],
                    }
                )
            matched = min(state["qty"], qty)
            if matched > 1e-12:
                state["realized"] += (price - state["avg"]) * matched - fee
            state["qty"] = max(0.0, state["qty"] - qty)
            if state["qty"] <= 1e-9:
                state["avg"] = 0.0
    return positions, oversells


def check_fill_costs(order: Dict[str, Any], *, realistic_costs: bool) -> List[Dict[str, str]]:
    """Audit fill slippage direction, bps consistency, and fee bounds without market constants."""
    findings: List[Dict[str, str]] = []
    side = str(order.get("side") or "").upper()
    qty = _safe_float(order.get("filled_qty") if "filled_qty" in order else order.get("fill_qty"))
    price = _safe_float(order.get("fill_price"))
    raw = _safe_float(order.get("raw_open_price"))
    ref = _safe_float(order.get("reference_close_price"))
    notional = _safe_float(order.get("notional"))
    fee = _safe_float(order.get("fee") if "fee" in order else order.get("fee_total"))
    slip_bps = order.get("slippage_bps")
    gap_bps = order.get("gap_plus_slip_bps")
    slip_cost = order.get("slippage_cost")

    if raw > 0 and price > 0:
        if side == "BUY" and price < raw - 1e-9:
            findings.append(
                {
                    "code": "SLIPPAGE_DIRECTION",
                    "message": f"买单成交价 {price} 低于原始开盘价 {raw}",
                }
            )
        if side == "SELL" and price > raw + 1e-9:
            findings.append(
                {
                    "code": "SLIPPAGE_DIRECTION",
                    "message": f"卖单成交价 {price} 高于原始开盘价 {raw}",
                }
            )
        expected_slip = abs(price - raw) / raw * 10000.0
        if slip_bps is not None and abs(_safe_float(slip_bps) - expected_slip) > 0.05:
            findings.append(
                {
                    "code": "SLIPPAGE_BPS_MISMATCH",
                    "message": f"记录滑点 {slip_bps} bps 与成交价推算 {expected_slip:.2f} bps 不一致",
                }
            )
        if slip_cost is not None and abs(_safe_float(slip_cost) - abs(price - raw) * qty) > 0.05:
            findings.append(
                {
                    "code": "SLIPPAGE_COST_MISMATCH",
                    "message": f"记录滑点成本 {slip_cost} 与 |成交价-开盘价|×数量 不一致",
                }
            )

    if ref > 0 and price > 0:
        expected_gap = (
            (price - ref) / ref * 10000.0 if side == "BUY" else (ref - price) / ref * 10000.0
        )
        if gap_bps is not None and abs(_safe_float(gap_bps) - expected_gap) > 0.05:
            findings.append(
                {
                    "code": "GAP_BPS_MISMATCH",
                    "message": f"记录含跳空成本 {gap_bps} bps 与推算 {expected_gap:.2f} bps 不一致",
                }
            )

    if realistic_costs and notional > 0:
        if fee <= 0:
            findings.append(
                {
                    "code": "ZERO_FEE_ON_REALISTIC",
                    "message": f"名义额 {notional:.2f} 却记录 0 费用",
                }
            )
        elif fee / notional > 0.03:
            findings.append(
                {
                    "code": "FEE_OUT_OF_RANGE",
                    "message": f"费用率 {fee / notional * 10000:.2f} bps 超过 300 bps",
                }
            )
    return findings


def _audit_engine_deployments(
    conn: sqlite3.Connection,
    tables: Set[str],
    deployment_id: Optional[int],
    add: Any,
) -> int:
    dep_table = (
        "engine_deployments"
        if "engine_deployments" in tables
        else ("deployments" if "deployments" in tables else None)
    )
    if dep_table is None:
        return 0

    ord_table = (
        "engine_virtual_orders"
        if "engine_virtual_orders" in tables
        else ("virtual_orders" if "virtual_orders" in tables else None)
    )
    pos_table = (
        "engine_virtual_positions"
        if "engine_virtual_positions" in tables
        else ("virtual_positions" if "virtual_positions" in tables else None)
    )
    sig_table = "engine_formal_signals" if "engine_formal_signals" in tables else None

    all_deployments = _fetch_rows(conn, f'SELECT * FROM "{dep_table}" ORDER BY id')
    all_dep_ids = {int(d["id"]) for d in all_deployments}

    if deployment_id is not None:
        deployments = [d for d in all_deployments if int(d["id"]) == int(deployment_id)]
        if not deployments:
            add(
                "FAIL",
                "4_fill_integrity_zero_orphans",
                deployment_id,
                f"deployment:{deployment_id}",
                "NO_DEPLOYMENTS",
                "没有找到可核对的部署账户",
            )
            return 0
    else:
        deployments = all_deployments

    positions = (
        _fetch_rows(conn, f'SELECT * FROM "{pos_table}" ORDER BY deployment_id, symbol')
        if pos_table is not None
        else []
    )
    orders = (
        _fetch_rows(conn, f'SELECT * FROM "{ord_table}" ORDER BY deployment_id, id')
        if ord_table is not None
        else []
    )
    signals = (
        _fetch_rows(
            conn,
            "SELECT id, deployment_id, symbol, market, bar_date, classification, action, "
            "target_weight_pct, opportunity_status, execution_status, valid_until_date, detail_json "
            f'FROM "{sig_table}" ORDER BY deployment_id, id',
        )
        if sig_table is not None
        else []
    )

    pos_by_dep: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for row in positions:
        did = int(row["deployment_id"])
        if deployment_id is None and did not in all_dep_ids:
            add(
                "FAIL",
                "4_fill_integrity_zero_orphans",
                did,
                f"deployment:{did}",
                "ORPHAN_POSITION_DEPLOYMENT",
                f"持仓行 {row.get('symbol')} 引用了不存在的部署 #{did}",
            )
            continue
        pos_by_dep[did].append(row)

    orders_by_dep: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for row in orders:
        did = int(row["deployment_id"])
        if deployment_id is None and did not in all_dep_ids:
            add(
                "FAIL",
                "4_fill_integrity_zero_orphans",
                did,
                f"deployment:{did}",
                "ORPHAN_ORDER_DEPLOYMENT",
                f"虚拟订单 {row.get('order_uid') or row.get('id')} 引用了不存在的部署 #{did}",
            )
            continue
        orders_by_dep[did].append(row)

    sig_by_dep: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for row in signals:
        sig_by_dep[int(row["deployment_id"])].append(row)

    for dep in deployments:
        dep_id = int(dep["id"])
        scope = f"deployment:{dep_id}"
        init_cap = _safe_float(dep.get("initial_capital"))
        cash = _safe_float(dep.get("cash"))
        equity = _safe_float(dep.get("current_equity"))

        if "live_execution_locked_off" in dep and int(dep.get("live_execution_locked_off") or 0) != 1:
            add(
                "FAIL",
                "5_book_isolation_and_backfill_exclusion",
                dep_id,
                scope,
                "LIVE_EXECUTION_LOCK_VIOLATION",
                f"部署 #{dep_id} 实盘安全锁 live_execution_locked_off != 1",
            )

        positions_value = 0.0
        for pos in pos_by_dep.get(dep_id, []):
            qty = _safe_float(pos.get("quantity"))
            last = _safe_float(pos.get("last_price"))
            mv = _safe_float(pos.get("market_value"))
            if qty < -QTY_TOL:
                add(
                    "FAIL",
                    "2_zero_oversell_positions",
                    dep_id,
                    scope,
                    "NEGATIVE_POSITION",
                    f"{pos['symbol']} 持仓量为负：{qty}",
                )
            if qty > 1e-9 and last <= 0:
                add(
                    "FAIL",
                    "3_valuation_equity_honesty",
                    dep_id,
                    scope,
                    "POSITION_NO_PRICE",
                    f"{pos['symbol']} 有持仓但最新价为 {last}",
                )
            if not _close(mv, qty * last):
                add(
                    "FAIL",
                    "3_valuation_equity_honesty",
                    dep_id,
                    scope,
                    "POSITION_MARK_MISMATCH",
                    f"{pos['symbol']} 市值 {mv:.4f} != 数量×最新价 {qty * last:.4f}",
                )
            positions_value += mv

        if not _close(equity, cash + positions_value):
            add(
                "FAIL",
                "3_valuation_equity_honesty",
                dep_id,
                scope,
                "EQUITY_MISMATCH",
                f"记录净值 {equity:.4f} != 现金 {cash:.4f} + 持仓市值 {positions_value:.4f}",
            )

        expected_cash = init_cap
        filled = 0
        seen_signals: Dict[int, int] = defaultdict(int)
        dep_orders = orders_by_dep.get(dep_id, [])
        for order in dep_orders:
            origin = str(order.get("execution_origin") or "").strip().upper()
            dep_mode = str(dep.get("mode") or "").strip().upper()
            if origin in ("BACKFILL", "REPLAY") and (
                bool(order.get("counted_as_forward")) or dep_mode == "SHADOW_VIRTUAL"
            ):
                add(
                    "FAIL",
                    "5_book_isolation_and_backfill_exclusion",
                    dep_id,
                    scope,
                    "BACKFILL_CONTAMINATION",
                    f"订单 {order.get('order_uid') or order.get('id')} 属于 {origin} 但混入前向验证",
                )
            if str(order.get("status") or "").upper() != "FILLED":
                continue
            filled += 1
            qty = _safe_float(order.get("filled_qty"))
            price = _safe_float(order.get("fill_price"))
            notional = _safe_float(order.get("notional"))
            fee = _safe_float(order.get("fee"))
            side = str(order.get("side") or "").upper()
            order_label = order.get("order_uid") or order.get("id")
            if qty <= 0 or price <= 0:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    dep_id,
                    scope,
                    "BAD_FILL",
                    f"订单 {order_label} 成交数量/价格非法：{qty} @ {price}",
                )
                continue
            if fee < -1e-9:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    dep_id,
                    scope,
                    "NEGATIVE_FEE",
                    f"订单 {order_label} 费用为负：{fee}",
                )
            if not _close(notional, qty * price):
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    dep_id,
                    scope,
                    "NOTIONAL_MISMATCH",
                    f"订单 {order_label} 名义额 {notional:.4f} != 数量×成交价 {qty * price:.4f}",
                )
            if side == "BUY":
                expected_cash -= notional + fee
            elif side == "SELL":
                expected_cash += notional - fee
            else:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    dep_id,
                    scope,
                    "BAD_SIDE",
                    f"订单 {order_label} 方向非法：{side}",
                )
            for finding in check_fill_costs(
                order, realistic_costs=bool(dep.get("realistic_costs", 1))
            ):
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    dep_id,
                    scope,
                    finding["code"],
                    f"订单 {order_label}: {finding['message']}",
                )
            sig_id = order.get("signal_id")
            if sig_id is not None:
                seen_signals[int(sig_id)] += 1

        if not _close(cash, expected_cash, abs_tol=CASH_ABS_TOL, rel_tol=0.0):
            add(
                "FAIL",
                "1_cash_conservation",
                dep_id,
                scope,
                "CASH_RECONCILIATION_FAILED",
                f"记录现金 {cash:.4f} != 按成交重算 {expected_cash:.4f}（{filled} 笔成交，容差 ±{CASH_ABS_TOL:.2f}）",
            )

        filled_order_signal_ids = {
            int(order["signal_id"])
            for order in dep_orders
            if order.get("signal_id") is not None and str(order.get("status") or "").upper() == "FILLED"
        }
        pending_order_signal_ids = {
            int(order["signal_id"])
            for order in dep_orders
            if order.get("signal_id") is not None
            and str(order.get("status") or "").upper() == "PENDING_NEXT_OPEN"
        }

        rebuilt, oversells = reconstruct_positions(dep_orders)
        for item in oversells:
            add(
                "FAIL",
                "2_zero_oversell_positions",
                dep_id,
                scope,
                "OVERSELL",
                f"{item['symbol']} 卖出 {item['sold_qty']} 但当时只持有 {item['held_qty']}（订单 {item['order_id']}）",
            )

        db_positions = {str(pos["symbol"]): pos for pos in pos_by_dep.get(dep_id, [])}
        for symbol, expected in rebuilt.items():
            row = db_positions.get(symbol)
            if row is None:
                if expected["qty"] > 1e-9:
                    add(
                        "FAIL",
                        "2_zero_oversell_positions",
                        dep_id,
                        scope,
                        "MISSING_POSITION_ROW",
                        f"{symbol} 按成交应有 {expected['qty']} 股持仓，但账本里没有持仓行",
                    )
                continue
            qty = _safe_float(row.get("quantity"))
            if abs(qty - expected["qty"]) > QTY_TOL:
                add(
                    "FAIL",
                    "2_zero_oversell_positions",
                    dep_id,
                    scope,
                    "POSITION_QTY_MISMATCH",
                    f"{symbol} 持仓数量 {qty} != 按成交重建 {expected['qty']}",
                )
            if "avg_entry_price" in row:
                avg = _safe_float(row.get("avg_entry_price"))
                if expected["qty"] > 1e-9 and abs(avg - expected["avg"]) > max(
                    1e-4, abs(expected["avg"]) * 1e-5
                ):
                    add(
                        "FAIL",
                        "2_zero_oversell_positions",
                        dep_id,
                        scope,
                        "POSITION_AVG_MISMATCH",
                        f"{symbol} 成本价 {avg:.6f} != 按成交重建 {expected['avg']:.6f}",
                    )
            if "realized_pnl" in row:
                realized = _safe_float(row.get("realized_pnl"))
                if abs(realized - expected["realized"]) > 0.05:
                    add(
                        "FAIL",
                        "2_zero_oversell_positions",
                        dep_id,
                        scope,
                        "POSITION_REALIZED_MISMATCH",
                        f"{symbol} 已实现盈亏 {realized:.4f} != 按成交重建 {expected['realized']:.4f}",
                    )

        duplicate_sig = {sid: cnt for sid, cnt in seen_signals.items() if cnt > 1}
        if duplicate_sig:
            add(
                "WARN",
                "4_fill_integrity_zero_orphans",
                dep_id,
                scope,
                "MULTIPLE_FILLS_PER_SIGNAL",
                f"同一信号存在多笔成交（可能是分批/部分成交）：{duplicate_sig}",
            )

        for sig in sig_by_dep.get(dep_id, []):
            weight = _safe_float(sig.get("target_weight_pct"))
            if weight < -1e-9 or weight > 100.0 + 1e-9:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    dep_id,
                    scope,
                    "SIGNAL_WEIGHT_OUT_OF_RANGE",
                    f"信号 {sig['id']} 目标权重越界：{weight}",
                )
            construction = (_parse_json(sig.get("detail_json"), {}) or {}).get("construction")
            if isinstance(construction, dict) and not str(construction.get("model") or "").strip():
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    dep_id,
                    scope,
                    "BAD_CONSTRUCTION",
                    f"信号 {sig['id']} 的 construction 缺少模型版本",
                )
            exec_status = str(sig.get("execution_status") or "").upper()
            if exec_status == "VIRTUAL_FILLED" and int(sig["id"]) not in filled_order_signal_ids:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    dep_id,
                    scope,
                    "SIGNAL_CLAIMS_FILL_WITHOUT_ORDER",
                    f"信号 {sig['id']} 声称已模拟成交，但找不到对应的 FILLED 订单",
                )
            if exec_status == "VIRTUAL_PENDING" and int(sig["id"]) not in pending_order_signal_ids:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    dep_id,
                    scope,
                    "SIGNAL_CLAIMS_PENDING_WITHOUT_ORDER",
                    f"信号 {sig['id']} 声称等待成交，但找不到对应的未成交订单",
                )
            opportunity = str(sig.get("opportunity_status") or "").upper()
            if opportunity in ("NEW", "ACTIVE") and str(sig.get("valid_until_date") or "") < _market_today(
                sig.get("market")
            ):
                add(
                    "WARN",
                    "4_fill_integrity_zero_orphans",
                    dep_id,
                    scope,
                    "SIGNAL_ACTIVE_PAST_VALIDITY",
                    f"信号 {sig['id']} 已过有效期 {sig.get('valid_until_date')} 仍为 {opportunity}（等待下一次 step 标记过期）",
                )

    return len(deployments)


def _audit_broker_and_manual_books(
    conn: sqlite3.Connection,
    tables: Set[str],
    add: Any,
) -> Tuple[int, int]:
    """Audit `broker_accounts`, `execution_orders`, `execution_fills`, `manual_ledger_events`, `account_snapshots`."""
    if "broker_accounts" not in tables:
        return 0, 0

    all_accounts = _fetch_rows(
        conn,
        "SELECT id, name, broker, environment, access_mode, config_json, status "
        "FROM broker_accounts ORDER BY id",
    )
    active_accounts = [a for a in all_accounts if str(a.get("status") or "").upper() != "ARCHIVED"]
    acct_by_id = {int(a["id"]): a for a in all_accounts}

    has_fills = "execution_fills" in tables
    has_orders = "execution_orders" in tables
    has_events = "manual_ledger_events" in tables
    has_snaps = "account_snapshots" in tables
    has_strat_pos = "strategy_positions" in tables

    # Invariant 5: Live execution lock check across broker_accounts & risk_policies
    for acct in active_accounts:
        aid = int(acct["id"])
        tag = f"broker:{aid}"
        cfg = _parse_json(acct.get("config_json"), {})
        if isinstance(cfg, dict) and cfg.get("live_execution_locked_off") is False:
            add(
                "FAIL",
                "5_book_isolation_and_backfill_exclusion",
                tag,
                tag,
                "LIVE_EXECUTION_LOCK_VIOLATION",
                f"账户 #{aid} 配置中 live_execution_locked_off 被关闭",
            )
        env = str(acct.get("environment") or "").strip().upper()
        access_mode = str(acct.get("access_mode") or "").strip().upper()
        if env == "LIVE" and access_mode == "TRADE_ENABLED":
            add(
                "FAIL",
                "5_book_isolation_and_backfill_exclusion",
                tag,
                tag,
                "LIVE_EXECUTION_LOCK_VIOLATION",
                f"账户 #{aid} 违反实盘永久安全锁（LIVE + TRADE_ENABLED）",
            )

    if "risk_policies" in tables:
        for rp in _fetch_rows(conn, "SELECT id, execution_mode FROM risk_policies"):
            if str(rp.get("execution_mode") or "").strip().upper() == "LIVE_AUTO":
                add(
                    "FAIL",
                    "5_book_isolation_and_backfill_exclusion",
                    f"risk_policy:{rp['id']}",
                    f"risk_policy:{rp['id']}",
                    "LIVE_EXECUTION_LOCK_VIOLATION",
                    f"风控策略 #{rp['id']} 处于禁止的 LIVE_AUTO 模式",
                )

    # Invariant 4 & 5: execution_orders & active execution_fills referential integrity & cross-book check
    order_map: Dict[int, Dict[str, Any]] = {}
    if has_orders:
        order_cols = _table_columns(conn, "execution_orders")
        ord_rows = _fetch_rows(conn, "SELECT * FROM execution_orders ORDER BY id")
        for o in ord_rows:
            oid = int(o["id"])
            order_map[oid] = o
            aid = int(o["account_id"])
            acct = acct_by_id.get(aid)
            if acct is None:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    f"order:{oid}",
                    f"order:{oid}",
                    "ORPHAN_ORDER_ACCOUNT",
                    f"执行订单 #{oid} 引用了不存在的账户 #{aid}",
                )
            else:
                o_broker = str(o.get("broker") or "").strip().lower()
                a_broker = str(acct.get("broker") or "").strip().lower()
                if o_broker and a_broker and o_broker != a_broker:
                    add(
                        "FAIL",
                        "5_book_isolation_and_backfill_exclusion",
                        f"broker:{aid}",
                        f"broker:{aid}",
                        "CROSS_BOOK_CONTAMINATION",
                        f"执行订单 #{oid} broker={o_broker} 与所属账户 #{aid} broker={a_broker} 不一致",
                    )
            if "execution_origin" in order_cols:
                origin = str(o.get("execution_origin") or "").strip().upper()
                if origin in ("BACKFILL", "REPLAY") and str(o.get("source") or "").upper() == "FORWARD":
                    add(
                        "FAIL",
                        "5_book_isolation_and_backfill_exclusion",
                        f"broker:{aid}",
                        f"broker:{aid}",
                        "BACKFILL_CONTAMINATION",
                        f"执行订单 #{oid} 为 {origin} 却标记为 FORWARD",
                    )

    checked_manual_fill_ids: Set[int] = set()
    manual_accounts = [
        a for a in active_accounts if str(a.get("broker") or "").strip().lower() == "manual_imported"
    ]

    for acct in manual_accounts:
        acct_id = int(acct["id"])
        tag = f"manual:{acct_id}"
        cfg = _parse_json(acct.get("config_json"), {})
        if not isinstance(cfg, dict):
            cfg = {}
        base_ccy = str(cfg.get("currency") or "USD").strip().upper() or "USD"
        init_map = cfg.get("initial_cash_by_currency")
        cash_by_ccy: Dict[str, float] = {}
        if isinstance(init_map, dict) and init_map:
            for k, v in init_map.items():
                cash_by_ccy[str(k).strip().upper()] = _safe_float(v)
        else:
            cash_by_ccy[base_ccy] = _safe_float(cfg.get("initial_cash"))

        fills = (
            _fetch_rows(
                conn,
                "SELECT id, order_id, broker, venue_fill_id, symbol, side, fill_qty, fill_price, "
                "fee, fee_currency, filled_at FROM execution_fills "
                "WHERE account_id = ? AND orphan_reason IS NULL ORDER BY filled_at ASC, id ASC",
                (acct_id,),
            )
            if has_fills
            else []
        )
        events = (
            _fetch_rows(
                conn,
                "SELECT id, external_event_id, event_type, symbol, currency, amount, split_ratio, "
                "event_time_utc FROM manual_ledger_events WHERE account_id = ? "
                "ORDER BY event_time_utc ASC, id ASC",
                (acct_id,),
            )
            if has_events
            else []
        )

        timeline: List[Tuple[str, int, int, str, Dict[str, Any]]] = []
        for f in fills:
            checked_manual_fill_ids.add(int(f["id"]))
            timeline.append((str(f.get("filled_at") or ""), 1, int(f["id"]), "FILL", f))
        for ev in events:
            et = str(ev.get("event_type") or "").upper()
            prio = 0 if et in ("DEPOSIT", "SPLIT") else 2
            timeline.append((str(ev.get("event_time_utc") or ""), prio, int(ev["id"]), "EVENT", ev))
        timeline.sort(key=lambda item: (item[0], item[1], item[2]))

        positions: Dict[str, Dict[str, float]] = {}
        for _ts, _prio, _rid, kind, row in timeline:
            if kind == "FILL":
                sym = str(row["symbol"]).strip().upper()
                side = str(row["side"]).strip().upper()
                qty = _safe_float(row.get("fill_qty"))
                price = _safe_float(row.get("fill_price"))
                fee = _safe_float(row.get("fee"))
                ccy = str(row.get("fee_currency") or base_ccy).strip().upper()
                cash_by_ccy.setdefault(ccy, 0.0)
                if qty <= 0 or price <= 0:
                    add(
                        "FAIL",
                        "4_fill_integrity_zero_orphans",
                        tag,
                        tag,
                        "MANUAL_BAD_FILL",
                        f"手工成交 {row['venue_fill_id']} 数量/价格非法：{qty} @ {price}",
                    )
                    continue
                if fee < -1e-9:
                    add(
                        "FAIL",
                        "4_fill_integrity_zero_orphans",
                        tag,
                        tag,
                        "MANUAL_NEGATIVE_FEE",
                        f"手工成交 {row['venue_fill_id']} 费用为负：{fee}",
                    )
                st = positions.setdefault(sym, {"qty": 0.0, "cost_basis": 0.0, "avg": 0.0})
                if side == "BUY":
                    notional = qty * price
                    cash_by_ccy[ccy] -= notional + fee
                    st["cost_basis"] += notional + fee
                    st["qty"] += qty
                    st["avg"] = st["cost_basis"] / st["qty"] if st["qty"] > 1e-12 else 0.0
                elif side == "SELL":
                    notional = qty * price
                    cash_by_ccy[ccy] += notional - fee
                    if qty > st["qty"] + QTY_TOL:
                        add(
                            "FAIL",
                            "2_zero_oversell_positions",
                            tag,
                            tag,
                            "MANUAL_OVERSELL",
                            f"手工账本 {sym} 卖出 {qty} 超过持仓 {st['qty']}（成交 {row['venue_fill_id']}）",
                        )
                    matched = min(st["qty"], qty)
                    st["cost_basis"] = max(0.0, st["cost_basis"] - st["avg"] * matched)
                    st["qty"] = max(0.0, st["qty"] - qty)
                    st["avg"] = st["cost_basis"] / st["qty"] if st["qty"] > 1e-9 else 0.0
                else:
                    add(
                        "FAIL",
                        "4_fill_integrity_zero_orphans",
                        tag,
                        tag,
                        "MANUAL_BAD_SIDE",
                        f"手工成交 {row['venue_fill_id']} 方向非法：{side}",
                    )
            else:
                et = str(row.get("event_type") or "").upper()
                ccy = str(row.get("currency") or base_ccy).strip().upper()
                amt = abs(_safe_float(row.get("amount")))
                cash_by_ccy.setdefault(ccy, 0.0)
                if et == "DEPOSIT":
                    cash_by_ccy[ccy] += amt
                elif et == "WITHDRAW":
                    cash_by_ccy[ccy] -= amt
                elif et in ("DIVIDEND", "INTEREST"):
                    cash_by_ccy[ccy] += amt
                elif et == "FEE":
                    cash_by_ccy[ccy] -= amt
                elif et == "SPLIT":
                    ratio = _safe_float(row.get("split_ratio"))
                    sym = str(row.get("symbol") or "").strip().upper()
                    if ratio <= 0:
                        add(
                            "FAIL",
                            "2_zero_oversell_positions",
                            tag,
                            tag,
                            "MANUAL_BAD_SPLIT",
                            f"拆股事件 {row['external_event_id']} 比例非法：{ratio}",
                        )
                    elif sym in positions and positions[sym]["qty"] > 1e-9:
                        positions[sym]["qty"] *= ratio
                        positions[sym]["avg"] = positions[sym]["cost_basis"] / positions[sym]["qty"]

        if has_snaps:
            snaps = _fetch_rows(
                conn,
                "SELECT base_currency, total_equity, available_cash, holdings_value, positions_json "
                "FROM account_snapshots WHERE account_id = ? ORDER BY synced_at DESC, id DESC LIMIT 1",
                (acct_id,),
            )
            if snaps:
                snap = snaps[0]
                s_ccy = str(snap.get("base_currency") or base_ccy).strip().upper()
                expected_cash = _safe_float(cash_by_ccy.get(s_ccy, 0.0))
                rec_cash = _safe_float(snap.get("available_cash"))
                rec_hold = _safe_float(snap.get("holdings_value"))
                rec_eq = _safe_float(snap.get("total_equity"))
                if not _close(rec_cash, expected_cash, abs_tol=CASH_ABS_TOL, rel_tol=0.0):
                    add(
                        "FAIL",
                        "1_cash_conservation",
                        tag,
                        tag,
                        "MANUAL_CASH_RECONCILIATION_FAILED",
                        f"手工账本快照现金 {rec_cash:.4f} != 按成交/事件重算 {expected_cash:.4f} ({s_ccy})",
                    )
                if not _close(rec_eq, rec_cash + rec_hold, abs_tol=CASH_ABS_TOL, rel_tol=0.0):
                    add(
                        "FAIL",
                        "3_valuation_equity_honesty",
                        tag,
                        tag,
                        "MANUAL_EQUITY_MISMATCH",
                        f"手工账本快照净值 {rec_eq:.4f} != 现金 {rec_cash:.4f} + 持仓市值 {rec_hold:.4f}",
                    )

    # Active execution_fills checks across ALL broker accounts (un-quarantined rows only)
    if has_fills:
        fill_cols = _table_columns(conn, "execution_fills")
        where_clause = "WHERE orphan_reason IS NULL" if "orphan_reason" in fill_cols else ""
        active_fills = _fetch_rows(conn, f"SELECT * FROM execution_fills {where_clause} ORDER BY id")
        for f in active_fills:
            fid = int(f["id"])
            aid = int(f["account_id"])
            tag = f"broker:{aid}"
            acct = acct_by_id.get(aid)
            if acct is None:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    f"fill:{fid}",
                    f"fill:{fid}",
                    "ORPHAN_FILL_ACCOUNT",
                    f"成交 #{fid} ({f.get('venue_fill_id')}) 引用了不存在的账户 #{aid}",
                )
                continue
            f_broker = str(f.get("broker") or "").strip().lower()
            a_broker = str(acct.get("broker") or "").strip().lower()
            if f_broker and a_broker and f_broker != a_broker:
                add(
                    "FAIL",
                    "5_book_isolation_and_backfill_exclusion",
                    tag,
                    tag,
                    "CROSS_BOOK_CONTAMINATION",
                    f"成交 #{fid} broker={f_broker} 与账户 #{aid} broker={a_broker} 跨账本混用",
                )
            oid = f.get("order_id")
            if has_orders and oid is not None and int(oid) not in order_map:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    tag,
                    tag,
                    "ORPHAN_FILL_ORDER",
                    f"活跃成交 #{fid} ({f.get('venue_fill_id')}) 引用了不存在的订单 #{oid}",
                )
            elif has_orders and oid is not None and int(oid) in order_map:
                parent_ord = order_map[int(oid)]
                if int(parent_ord["account_id"]) != aid:
                    add(
                        "FAIL",
                        "5_book_isolation_and_backfill_exclusion",
                        tag,
                        tag,
                        "CROSS_BOOK_CONTAMINATION",
                        f"成交 #{fid} 账户 #{aid} 与订单 #{oid} 账户 #{parent_ord['account_id']} 跨账本错配",
                    )
            if fid not in checked_manual_fill_ids:
                qty = _safe_float(f.get("fill_qty"))
                px = _safe_float(f.get("fill_price"))
                fee = _safe_float(f.get("fee"))
                side = str(f.get("side") or "").strip().upper()
                if qty <= 0 or px <= 0:
                    add(
                        "FAIL",
                        "4_fill_integrity_zero_orphans",
                        tag,
                        tag,
                        "BAD_FILL",
                        f"成交 #{fid} 数量/价格非法：{qty} @ {px}",
                    )
                if fee < -1e-9:
                    add(
                        "FAIL",
                        "4_fill_integrity_zero_orphans",
                        tag,
                        tag,
                        "NEGATIVE_FEE",
                        f"成交 #{fid} 费用为负：{fee}",
                    )
                if side not in ("BUY", "SELL"):
                    add(
                        "FAIL",
                        "4_fill_integrity_zero_orphans",
                        tag,
                        tag,
                        "BAD_SIDE",
                        f"成交 #{fid} 方向非法：{side}",
                    )

    # Snapshot equity & UNVALUED honesty for all active broker accounts
    if has_snaps:
        for acct in active_accounts:
            aid = int(acct["id"])
            is_manual = str(acct.get("broker") or "").strip().lower() == "manual_imported"
            tag = f"manual:{aid}" if is_manual else f"broker:{aid}"
            snaps = _fetch_rows(
                conn,
                "SELECT base_currency, total_equity, available_cash, holdings_value, positions_json "
                "FROM account_snapshots WHERE account_id = ? ORDER BY synced_at DESC, id DESC LIMIT 1",
                (aid,),
            )
            if not snaps:
                continue
            snap = snaps[0]
            rec_cash = _safe_float(snap.get("available_cash"))
            rec_hold = _safe_float(snap.get("holdings_value"))
            rec_eq = _safe_float(snap.get("total_equity"))
            if not is_manual and not _close(rec_eq, rec_cash + rec_hold, abs_tol=CASH_ABS_TOL, rel_tol=0.0):
                add(
                    "FAIL",
                    "3_valuation_equity_honesty",
                    tag,
                    tag,
                    "ACCOUNT_SNAPSHOT_EQUITY_MISMATCH",
                    f"账户 #{aid} 快照净值 {rec_eq:.4f} != 现金 {rec_cash:.4f} + 持仓市值 {rec_hold:.4f}",
                )
            pos_list = _parse_json(snap.get("positions_json"), [])
            if isinstance(pos_list, list):
                for p in pos_list:
                    if not isinstance(p, dict):
                        continue
                    qty = _safe_float(p.get("quantity"))
                    if qty < -QTY_TOL:
                        add(
                            "FAIL",
                            "2_zero_oversell_positions",
                            tag,
                            tag,
                            "NEGATIVE_POSITION",
                            f"账户 #{aid} 快照持仓 {p.get('symbol')} 数量为负：{qty}",
                        )
                    val_status = str(p.get("valuation_status") or "").strip().upper()
                    raw_px = p.get("market_price") if "market_price" in p else p.get("mark_price")
                    raw_mv = p.get("market_value")
                    if val_status == "UNVALUED":
                        if raw_mv is not None and abs(_safe_float(raw_mv)) > 1e-9:
                            add(
                                "FAIL",
                                "3_valuation_equity_honesty",
                                tag,
                                tag,
                                "UNVALUED_POSITION_CONFLICT",
                                f"账户 #{aid} 标的 {p.get('symbol')} 标记 UNVALUED 却含非零市值 {raw_mv}",
                            )
                    elif qty > 1e-9:
                        if raw_px is not None and _safe_float(raw_px) > 0 and raw_mv is not None:
                            if not _close(_safe_float(raw_mv), qty * _safe_float(raw_px)):
                                add(
                                    "FAIL",
                                    "3_valuation_equity_honesty",
                                    tag,
                                    tag,
                                    "POSITION_MARK_MISMATCH",
                                    f"账户 #{aid} 标的 {p.get('symbol')} 市值 {raw_mv} != 数量×价格",
                                )
                        elif ("market_price" in p or "mark_price" in p) and (
                            raw_px is None or _safe_float(raw_px) <= 0
                        ):
                            add(
                                "FAIL",
                                "3_valuation_equity_honesty",
                                tag,
                                tag,
                                "UNVALUED_POSITION_UNDISCLOSED",
                                f"账户 #{aid} 持仓 {p.get('symbol')} 缺少有效标价且未标记 UNVALUED",
                            )

    # Strategy positions non-negative & referential integrity
    if has_strat_pos:
        for sp in _fetch_rows(conn, "SELECT id, account_id, symbol, quantity FROM strategy_positions"):
            aid = int(sp["account_id"])
            if aid not in acct_by_id:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    f"broker:{aid}",
                    f"broker:{aid}",
                    "ORPHAN_POSITION_ACCOUNT",
                    f"策略持仓 #{sp['id']} ({sp['symbol']}) 引用不存在的账户 #{aid}",
                )
            qty = _safe_float(sp.get("quantity"))
            if qty < -QTY_TOL:
                add(
                    "FAIL",
                    "2_zero_oversell_positions",
                    f"broker:{aid}",
                    f"broker:{aid}",
                    "NEGATIVE_POSITION",
                    f"策略持仓 {sp['symbol']} 数量为负：{qty}",
                )

    return len(active_accounts), len(manual_accounts)


def _audit_shadow_sessions(
    conn: sqlite3.Connection,
    tables: Set[str],
    add: Any,
) -> int:
    if "shadow_sessions" not in tables:
        return 0
    sessions = _fetch_rows(conn, "SELECT * FROM shadow_sessions WHERE COALESCE(is_archived, 0) = 0 ORDER BY id")
    if not sessions:
        return 0
    sess_ids = {int(s["id"]) for s in sessions}
    trades_by_sess: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    if "shadow_trades" in tables:
        for tr in _fetch_rows(conn, "SELECT * FROM shadow_trades ORDER BY id"):
            sid = int(tr["session_id"])
            if sid not in sess_ids:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    f"shadow:{sid}",
                    f"shadow:{sid}",
                    "ORPHAN_SHADOW_TRADE",
                    f"影子成交 #{tr['id']} 引用了不存在或已归档的会话 #{sid}",
                )
                continue
            trades_by_sess[sid].append(tr)

    for sess in sessions:
        sid = int(sess["id"])
        tag = f"shadow:{sid}"
        init_cap = _safe_float(sess.get("initial_capital"))
        rec_cash = _safe_float(sess.get("cash"))
        rec_qty = _safe_float(sess.get("position_qty"))
        rec_eq = _safe_float(sess.get("current_equity"))
        if rec_qty < -QTY_TOL:
            add(
                "FAIL",
                "2_zero_oversell_positions",
                tag,
                tag,
                "SHADOW_NEGATIVE_POSITION",
                f"影子会话 #{sid} 持仓量为负：{rec_qty}",
            )
        if rec_qty <= 1e-9 and not _close(rec_eq, rec_cash, abs_tol=CASH_ABS_TOL, rel_tol=0.0):
            add(
                "FAIL",
                "3_valuation_equity_honesty",
                tag,
                tag,
                "SHADOW_EQUITY_MISMATCH",
                f"影子会话 #{sid} 空仓时净值 {rec_eq:.4f} != 现金 {rec_cash:.4f}",
            )

        expected_cash = init_cap
        held_qty = 0.0
        for tr in trades_by_sess.get(sid, []):
            origin = str(tr.get("execution_origin") or "").strip().upper()
            if origin in ("BACKFILL", "REPLAY"):
                add(
                    "FAIL",
                    "5_book_isolation_and_backfill_exclusion",
                    tag,
                    tag,
                    "BACKFILL_CONTAMINATION",
                    f"影子会话 #{sid} 成交 #{tr['id']} 携带非前向来源 {origin}",
                )
            qty = _safe_float(tr.get("quantity"))
            price = _safe_float(tr.get("price"))
            fee = _safe_float(tr.get("fee"))
            notional = _safe_float(tr.get("notional"))
            action = str(tr.get("action") or "").strip().upper()
            if qty <= 0 or price <= 0:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    tag,
                    tag,
                    "BAD_FILL",
                    f"影子成交 #{tr['id']} 数量/价格非法：{qty} @ {price}",
                )
                continue
            if fee < -1e-9:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    tag,
                    tag,
                    "NEGATIVE_FEE",
                    f"影子成交 #{tr['id']} 费用为负：{fee}",
                )
            if notional > 0 and not _close(notional, qty * price):
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    tag,
                    tag,
                    "NOTIONAL_MISMATCH",
                    f"影子成交 #{tr['id']} 名义额 {notional:.4f} != 数量×价格 {qty * price:.4f}",
                )
            eff_notional = notional if notional > 0 else qty * price
            if action == "BUY":
                expected_cash -= eff_notional + fee
                held_qty += qty
            elif action.startswith("SELL"):
                if qty > held_qty + QTY_TOL:
                    add(
                        "FAIL",
                        "2_zero_oversell_positions",
                        tag,
                        tag,
                        "SHADOW_OVERSELL",
                        f"影子会话 #{sid} 卖出 {qty} 超过持仓 {held_qty}（成交 #{tr['id']}）",
                    )
                expected_cash += eff_notional - fee
                held_qty = max(0.0, held_qty - qty)

        if not _close(rec_cash, expected_cash, abs_tol=CASH_ABS_TOL, rel_tol=0.0):
            add(
                "FAIL",
                "1_cash_conservation",
                tag,
                tag,
                "SHADOW_CASH_RECONCILIATION_FAILED",
                f"影子会话 #{sid} 现金 {rec_cash:.4f} != 重算现金 {expected_cash:.4f}",
            )
        if abs(rec_qty - held_qty) > QTY_TOL:
            add(
                "FAIL",
                "2_zero_oversell_positions",
                tag,
                tag,
                "POSITION_QTY_MISMATCH",
                f"影子会话 #{sid} 持仓 {rec_qty} != 重建持仓 {held_qty}",
            )

    return len(sessions)


def _audit_qp20(
    conn: sqlite3.Connection,
    tables: Set[str],
    add: Any,
) -> int:
    """Audit QuantPilot 2.0 unified 6-table ledger (`accounts`, `ledger_orders`, `ledger_fills`,
    `ledger_cash_events`, `position_lots`, `equity_snapshots`) when present."""
    if "accounts" not in tables:
        return 0

    accts = _fetch_rows(conn, "SELECT * FROM accounts ORDER BY account_id")
    acct_map: Dict[str, Dict[str, Any]] = {}
    for a in accts:
        aid = str(a["account_id"])
        acct_map[aid] = a
        tag = f"v2_account:{aid}"
        btype = str(a.get("book_type") or "").strip().upper()
        if btype not in VALID_V2_BOOK_TYPES:
            add(
                "FAIL",
                "5_book_isolation_and_backfill_exclusion",
                tag,
                tag,
                "V2_INVALID_BOOK_TYPE",
                f"v2 账户 {aid} 的 book_type 非法：{btype}",
            )
        if int(a.get("live_execution_locked_off") or 0) != 1:
            add(
                "FAIL",
                "5_book_isolation_and_backfill_exclusion",
                tag,
                tag,
                "LIVE_EXECUTION_LOCK_VIOLATION",
                f"v2 账户 {aid} 实盘锁 live_execution_locked_off != 1",
            )

    orders_map: Dict[str, Dict[str, Any]] = {}
    if "ledger_orders" in tables:
        for o in _fetch_rows(conn, "SELECT * FROM ledger_orders"):
            oid = str(o["order_id"])
            orders_map[oid] = o
            aid = str(o["account_id"])
            tag = f"v2_account:{aid}"
            parent = acct_map.get(aid)
            if parent is None:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    tag,
                    tag,
                    "V2_ORPHAN_ORDER_ACCOUNT",
                    f"ledger_orders {oid} 引用不存在的账户 {aid}",
                )
            elif str(o.get("book_type") or "").upper() != str(parent.get("book_type") or "").upper():
                add(
                    "FAIL",
                    "5_book_isolation_and_backfill_exclusion",
                    tag,
                    tag,
                    "CROSS_BOOK_CONTAMINATION",
                    f"ledger_orders {oid} book_type={o.get('book_type')} 与账户 {aid} book_type={parent.get('book_type')} 冲突",
                )

    fills_map: Dict[str, Dict[str, Any]] = {}
    fills_by_acct: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    if "ledger_fills" in tables:
        for fl in _fetch_rows(conn, "SELECT * FROM ledger_fills ORDER BY filled_at_utc ASC, fill_id ASC"):
            fid = str(fl["fill_id"])
            fills_map[fid] = fl
            aid = str(fl["account_id"])
            tag = f"v2_account:{aid}"
            parent = acct_map.get(aid)
            if parent is None:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    tag,
                    tag,
                    "V2_ORPHAN_FILL_ACCOUNT",
                    f"ledger_fills {fid} 引用不存在的账户 {aid}",
                )
                continue
            fills_by_acct[aid].append(fl)

            btype = str(fl.get("book_type") or "").upper()
            parent_btype = str(parent.get("book_type") or "").upper()
            if btype != parent_btype:
                add(
                    "FAIL",
                    "5_book_isolation_and_backfill_exclusion",
                    tag,
                    tag,
                    "CROSS_BOOK_CONTAMINATION",
                    f"ledger_fills {fid} book_type={btype} 与账户 {aid} book_type={parent_btype} 跨账本混用",
                )

            oid = fl.get("order_id")
            imp_id = fl.get("import_batch_id")
            if btype in ("SHADOW_VIRTUAL", "LOCAL_PAPER"):
                if not oid or str(oid) not in orders_map:
                    add(
                        "FAIL",
                        "4_fill_integrity_zero_orphans",
                        tag,
                        tag,
                        "V2_ORPHAN_FILL_ORDER",
                        f"{btype} 成交 {fid} 缺少有效 order_id",
                    )
                else:
                    ord_row = orders_map[str(oid)]
                    if str(ord_row["account_id"]) != aid or str(ord_row.get("book_type") or "").upper() != btype:
                        add(
                            "FAIL",
                            "5_book_isolation_and_backfill_exclusion",
                            tag,
                            tag,
                            "CROSS_BOOK_CONTAMINATION",
                            f"成交 {fid} 与订单 {oid} 跨账户或跨 book_type 引用",
                        )
                    ord_origin = str(ord_row.get("execution_origin") or "").upper()
                    fill_origin = str(fl.get("execution_origin") or "").upper()
                    if btype == "SHADOW_VIRTUAL" and ord_origin in ("BACKFILL", "REPLAY") and fill_origin == "FORWARD":
                        add(
                            "FAIL",
                            "5_book_isolation_and_backfill_exclusion",
                            tag,
                            tag,
                            "BACKFILL_CONTAMINATION",
                            f"SHADOW_VIRTUAL 成交 {fid} 将 {ord_origin} 订单伪装为 FORWARD",
                        )
            elif btype in ("MANUAL_IMPORTED", "BROKER_READONLY"):
                if not str(imp_id or "").strip():
                    add(
                        "FAIL",
                        "4_fill_integrity_zero_orphans",
                        tag,
                        tag,
                        "V2_ORPHAN_FILL_IMPORT_BATCH",
                        f"{btype} 成交 {fid} 缺少 import_batch_id",
                    )

            fill_origin = str(fl.get("execution_origin") or "").upper()
            if btype == "SHADOW_VIRTUAL" and fill_origin in ("BACKFILL", "REPLAY"):
                if bool(fl.get("counted_as_forward")) or bool(fl.get("stage11_included")):
                    add(
                        "FAIL",
                        "5_book_isolation_and_backfill_exclusion",
                        tag,
                        tag,
                        "BACKFILL_CONTAMINATION",
                        f"SHADOW_VIRTUAL 成交 {fid} 为 {fill_origin} 但被计入 Stage 11 前向验证",
                    )

            qty = _safe_float(fl.get("fill_qty"))
            px = _safe_float(fl.get("fill_price"))
            notional = _safe_float(fl.get("notional"))
            fee_total = _safe_float(fl.get("fee_total"))
            comm = _safe_float(fl.get("commission"))
            tax = _safe_float(fl.get("tax"))
            if qty <= 0 or px <= 0:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    tag,
                    tag,
                    "V2_BAD_FILL",
                    f"ledger_fills {fid} 数量/价格非法：{qty} @ {px}",
                )
            if fee_total < -1e-9 or comm < -1e-9 or tax < -1e-9:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    tag,
                    tag,
                    "V2_NEGATIVE_FEE",
                    f"ledger_fills {fid} 存在负费用（fee_total={fee_total}）",
                )
            if qty > 0 and px > 0 and not _close(notional, qty * px):
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    tag,
                    tag,
                    "V2_NOTIONAL_MISMATCH",
                    f"ledger_fills {fid} 名义额 {notional:.4f} != 数量×价格 {qty * px:.4f}",
                )
            for finding in check_fill_costs(fl, realistic_costs=False):
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    tag,
                    tag,
                    finding["code"],
                    f"ledger_fills {fid}: {finding['message']}",
                )

            attr_status = str(fl.get("attribution_status") or "").upper()
            strat_attr = fl.get("strategy_attribution_id")
            if attr_status == "UNATTRIBUTED" and strat_attr is not None:
                add(
                    "FAIL",
                    "5_book_isolation_and_backfill_exclusion",
                    tag,
                    tag,
                    "V2_ATTRIBUTION_VIOLATION",
                    f"ledger_fills {fid} 为 UNATTRIBUTED 但 strategy_attribution_id 非 NULL",
                )
            elif attr_status in ("ATTRIBUTED_STRICT", "ATTRIBUTED_DEVIATED") and not str(strat_attr or "").strip():
                add(
                    "FAIL",
                    "5_book_isolation_and_backfill_exclusion",
                    tag,
                    tag,
                    "V2_ATTRIBUTION_VIOLATION",
                    f"ledger_fills {fid} 为 {attr_status} 但缺少 strategy_attribution_id",
                )

    cash_events_by_acct: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    if "ledger_cash_events" in tables:
        for ev in _fetch_rows(
            conn, "SELECT * FROM ledger_cash_events ORDER BY event_time_utc ASC, cash_event_id ASC"
        ):
            aid = str(ev["account_id"])
            tag = f"v2_account:{aid}"
            parent = acct_map.get(aid)
            if parent is None:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    tag,
                    tag,
                    "V2_ORPHAN_CASH_EVENT",
                    f"ledger_cash_events {ev['cash_event_id']} 引用不存在的账户 {aid}",
                )
                continue
            if str(ev.get("book_type") or "").upper() != str(parent.get("book_type") or "").upper():
                add(
                    "FAIL",
                    "5_book_isolation_and_backfill_exclusion",
                    tag,
                    tag,
                    "CROSS_BOOK_CONTAMINATION",
                    f"现金流水 {ev['cash_event_id']} book_type 与账户 {aid} 冲突",
                )
            rfid = ev.get("related_fill_id")
            if rfid is not None:
                ref_fill = fills_map.get(str(rfid))
                if ref_fill is None:
                    add(
                        "FAIL",
                        "4_fill_integrity_zero_orphans",
                        tag,
                        tag,
                        "V2_ORPHAN_CASH_FILL_REF",
                        f"现金流水 {ev['cash_event_id']} 引用不存在的成交 {rfid}",
                    )
                elif (
                    str(ref_fill["account_id"]) != aid
                    or str(ref_fill.get("book_type") or "").upper() != str(ev.get("book_type") or "").upper()
                ):
                    add(
                        "FAIL",
                        "5_book_isolation_and_backfill_exclusion",
                        tag,
                        tag,
                        "CROSS_BOOK_CONTAMINATION",
                        f"现金流水 {ev['cash_event_id']} 跨账本引用成交 {rfid}",
                    )
            cash_events_by_acct[aid].append(ev)

    lots_by_acct: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    if "position_lots" in tables:
        for lot in _fetch_rows(conn, "SELECT * FROM position_lots ORDER BY opened_at_utc ASC, lot_id ASC"):
            aid = str(lot["account_id"])
            tag = f"v2_account:{aid}"
            parent = acct_map.get(aid)
            if parent is None:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    tag,
                    tag,
                    "V2_ORPHAN_POSITION_LOT",
                    f"position_lots {lot['lot_id']} 引用不存在的账户 {aid}",
                )
                continue
            if str(lot.get("book_type") or "").upper() != str(parent.get("book_type") or "").upper():
                add(
                    "FAIL",
                    "5_book_isolation_and_backfill_exclusion",
                    tag,
                    tag,
                    "CROSS_BOOK_CONTAMINATION",
                    f"position_lots {lot['lot_id']} book_type 与账户 {aid} 冲突",
                )
            ofid = str(lot.get("open_fill_id") or "")
            if ofid and fills_map and ofid not in fills_map:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    tag,
                    tag,
                    "V2_ORPHAN_POSITION_LOT",
                    f"position_lots {lot['lot_id']} 引用不存在的开仓成交 {ofid}",
                )
            rem = _safe_float(lot.get("remaining_qty"))
            if rem < -QTY_TOL:
                add(
                    "FAIL",
                    "2_zero_oversell_positions",
                    tag,
                    tag,
                    "V2_NEGATIVE_POSITION",
                    f"position_lots {lot['lot_id']} 剩余持仓为负：{rem}",
                )
            lots_by_acct[aid].append(lot)

    snaps_by_acct: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    if "equity_snapshots" in tables:
        for snap in _fetch_rows(
            conn, "SELECT * FROM equity_snapshots ORDER BY as_of_utc DESC, snapshot_id DESC"
        ):
            aid = str(snap["account_id"])
            tag = f"v2_account:{aid}"
            parent = acct_map.get(aid)
            if parent is None:
                add(
                    "FAIL",
                    "4_fill_integrity_zero_orphans",
                    tag,
                    tag,
                    "V2_ORPHAN_EQUITY_SNAPSHOT",
                    f"equity_snapshots {snap['snapshot_id']} 引用不存在的账户 {aid}",
                )
                continue
            if str(snap.get("book_type") or "").upper() != str(parent.get("book_type") or "").upper():
                add(
                    "FAIL",
                    "5_book_isolation_and_backfill_exclusion",
                    tag,
                    tag,
                    "CROSS_BOOK_CONTAMINATION",
                    f"equity_snapshots {snap['snapshot_id']} book_type 与账户 {aid} 冲突",
                )
            snaps_by_acct[aid].append(snap)

    # Per-account double-entry reconciliation (Invariants 1, 2, 3)
    for aid, acct in acct_map.items():
        tag = f"v2_account:{aid}"
        base_ccy = str(acct.get("base_currency") or "USD").strip().upper()
        init_cash_raw = _parse_json(acct.get("initial_cash_by_ccy_json"), {})
        init_cash_map: Dict[str, float] = (
            {str(k).upper(): _safe_float(v) for k, v in init_cash_raw.items()}
            if isinstance(init_cash_raw, dict)
            else {}
        )

        # Invariant 2: replay fills for oversell & qty
        rebuilt_qty: Dict[str, float] = defaultdict(float)
        for fl in fills_by_acct.get(aid, []):
            sym = str(fl["symbol"]).strip().upper()
            side = str(fl.get("side") or "").strip().upper()
            qty = _safe_float(fl.get("fill_qty"))
            if side == "BUY":
                rebuilt_qty[sym] += qty
            elif side == "SELL":
                if qty > rebuilt_qty[sym] + QTY_TOL:
                    add(
                        "FAIL",
                        "2_zero_oversell_positions",
                        tag,
                        tag,
                        "V2_OVERSELL",
                        f"v2 账户 {aid} 标的 {sym} 卖出 {qty} 超过持仓 {rebuilt_qty[sym]}（成交 {fl['fill_id']}）",
                    )
                rebuilt_qty[sym] = max(0.0, rebuilt_qty[sym] - qty)

        acct_lots = lots_by_acct.get(aid, [])
        if acct_lots:
            lot_qty_by_sym: Dict[str, float] = defaultdict(float)
            has_split_by_sym: Set[str] = set()
            for lot in acct_lots:
                sym = str(lot["symbol"]).strip().upper()
                lot_qty_by_sym[sym] += _safe_float(lot.get("remaining_qty"))
                if abs(_safe_float(lot.get("split_factor_applied"), 1.0) - 1.0) > 1e-9:
                    has_split_by_sym.add(sym)
            for sym in sorted(set(rebuilt_qty.keys()) | set(lot_qty_by_sym.keys())):
                if sym in has_split_by_sym:
                    continue
                if abs(lot_qty_by_sym.get(sym, 0.0) - rebuilt_qty.get(sym, 0.0)) > QTY_TOL:
                    add(
                        "FAIL",
                        "2_zero_oversell_positions",
                        tag,
                        tag,
                        "V2_POSITION_QTY_MISMATCH",
                        f"v2 账户 {aid} 标的 {sym} position_lots 合计 {lot_qty_by_sym.get(sym, 0.0)} != 成交重建 {rebuilt_qty.get(sym, 0.0)}",
                    )

        # Invariant 1: replay cash events per currency
        acct_events = cash_events_by_acct.get(aid, [])
        reconstructed_cash: Dict[str, float] = {}
        if acct_events:
            has_init_ccys = {
                str(ev.get("currency") or base_ccy).upper()
                for ev in acct_events
                if str(ev.get("event_type") or "").upper() == "INIT"
            }
            for ccy, init_amt in init_cash_map.items():
                if ccy not in has_init_ccys:
                    reconstructed_cash[ccy] = init_amt
            for ev in acct_events:
                ccy = str(ev.get("currency") or base_ccy).upper()
                reconstructed_cash[ccy] = reconstructed_cash.get(ccy, 0.0) + _safe_float(
                    ev.get("amount_signed")
                )
        else:
            reconstructed_cash = dict(init_cash_map)
            for fl in fills_by_acct.get(aid, []):
                ccy = str(fl.get("currency") or base_ccy).upper()
                notional = _safe_float(fl.get("notional"))
                fee_total = _safe_float(fl.get("fee_total"))
                side = str(fl.get("side") or "").upper()
                if side == "BUY":
                    reconstructed_cash[ccy] = reconstructed_cash.get(ccy, 0.0) - (notional + fee_total)
                elif side == "SELL":
                    reconstructed_cash[ccy] = reconstructed_cash.get(ccy, 0.0) + (notional - fee_total)

        # Invariant 1 + 3 against latest equity_snapshot
        acct_snaps = snaps_by_acct.get(aid, [])
        if acct_snaps:
            latest = acct_snaps[0]
            snap_ccy_map = _parse_json(latest.get("cash_by_ccy_json"), {})
            if not isinstance(snap_ccy_map, dict):
                snap_ccy_map = {}
            snap_cash_norm = {str(k).upper(): _safe_float(v) for k, v in snap_ccy_map.items()}
            for ccy in sorted(set(reconstructed_cash.keys()) | set(snap_cash_norm.keys())):
                rec_val = snap_cash_norm.get(ccy, 0.0)
                exp_val = reconstructed_cash.get(ccy, 0.0)
                if not _close(rec_val, exp_val, abs_tol=CASH_ABS_TOL, rel_tol=0.0):
                    add(
                        "FAIL",
                        "1_cash_conservation",
                        tag,
                        tag,
                        "V2_CASH_RECONCILIATION_FAILED",
                        f"v2 账户 {aid} 快照现金 {rec_val:.4f} != 流水重算 {exp_val:.4f} ({ccy})",
                    )

            fx_raw = _parse_json(latest.get("fx_rates_snapshot_json"), {})
            fx_map = {str(k).upper(): _safe_float(v) for k, v in fx_raw.items()} if isinstance(fx_raw, dict) else {}
            s_base = str(latest.get("base_currency") or base_ccy).upper()
            cash_base = 0.0
            fx_ok = True
            for ccy, amt in snap_cash_norm.items():
                if ccy == s_base:
                    cash_base += amt
                elif ccy in fx_map and fx_map[ccy] > 0:
                    cash_base += amt * fx_map[ccy]
                elif abs(amt) > 1e-9:
                    fx_ok = False
            mv_base = _safe_float(latest.get("market_value_base"))
            eq_base = _safe_float(latest.get("total_equity_base"))
            if fx_ok and not _close(eq_base, cash_base + mv_base, abs_tol=CASH_ABS_TOL, rel_tol=0.0):
                add(
                    "FAIL",
                    "3_valuation_equity_honesty",
                    tag,
                    tag,
                    "V2_EQUITY_MISMATCH",
                    f"v2 账户 {aid} 快照总权益 {eq_base:.4f} != 本币现金 {cash_base:.4f} + 持仓市值 {mv_base:.4f}",
                )

            eq_complete = int(latest.get("equity_complete") if latest.get("equity_complete") is not None else 1)
            unvalued = _parse_json(latest.get("unvalued_positions_json"), [])
            if not isinstance(unvalued, list):
                unvalued = []
            if len(unvalued) > 0 and eq_complete != 0:
                add(
                    "FAIL",
                    "3_valuation_equity_honesty",
                    tag,
                    tag,
                    "V2_UNVALUED_EQUITY_COMPLETE_INCONSISTENCY",
                    f"v2 账户 {aid} 存在 {len(unvalued)} 笔未估值持仓但 equity_complete={eq_complete}",
                )
            elif eq_complete == 0 and len(unvalued) == 0:
                add(
                    "FAIL",
                    "3_valuation_equity_honesty",
                    tag,
                    tag,
                    "V2_EQUITY_INCOMPLETE_WITHOUT_UNVALUED",
                    f"v2 账户 {aid} equity_complete=0 但 unvalued_positions_json 为空",
                )
            has_open_lots = any(_safe_float(lot.get("remaining_qty")) > 1e-9 for lot in acct_lots)
            if has_open_lots and abs(mv_base) <= 1e-9 and eq_complete == 1 and len(unvalued) == 0:
                add(
                    "FAIL",
                    "3_valuation_equity_honesty",
                    tag,
                    tag,
                    "V2_UNVALUED_POSITION_UNDISCLOSED",
                    f"v2 账户 {aid} 存在未平仓批次但 market_value_base=0 且未披露 UNVALUED",
                )

    return len(accts)


_SIX_TABLES = {
    "accounts", "ledger_orders", "ledger_fills", "ledger_cash_events", "position_lots", "equity_snapshots",
}


def _audit_qp21(conn: sqlite3.Connection, add: Any) -> int:
    """Read one consistent 2.1 snapshot. Never infer a missing posting from its fill."""
    cash, positions, equity, integrity, isolation = INVARIANT_IDS
    cent = Decimal(str(CASH_ABS_TOL))

    def fail(invariant: str, aid: str, code: str, message: str) -> None:
        tag = f"v2_account:{aid}"
        add("FAIL", invariant, tag, tag, code, message)

    def number(value: Any) -> Decimal:
        result = Decimal(str(value))
        if not result.is_finite():
            raise ValueError("账本金额或数量不是有限数值")
        return result

    accounts = {a["account_id"]: a for a in conn.execute("SELECT * FROM accounts")}
    for aid, account in accounts.items():
        if account["live_execution_locked_off"] != 1:
            fail(isolation, aid, "LIVE_EXECUTION_LOCK_VIOLATION", "账户实盘锁未关闭")
        if account["book_type"] not in VALID_V2_BOOK_TYPES:
            fail(isolation, aid, "V2_INVALID_BOOK_TYPE", "账户账本类型非法")

    orders = {}
    for row in conn.execute("SELECT * FROM ledger_orders"):
        aid = row["account_id"]
        orders[row["order_id"]] = row
        if aid not in accounts:
            fail(integrity, aid, "V2_ORPHAN_ORDER_ACCOUNT", f"订单 {row['order_id']} 缺少账户")
        elif row["book_type"] != accounts[aid]["book_type"]:
            fail(isolation, aid, "CROSS_BOOK_CONTAMINATION", f"订单 {row['order_id']} 与账户类型不符")

    # Replay by execution time, using insertion order for equal timestamps.
    net = defaultdict(Decimal)
    fills = {}
    expected_postings = {}
    for row in conn.execute("SELECT * FROM ledger_fills ORDER BY filled_at_utc, rowid"):
        aid, fid, symbol = row["account_id"], row["fill_id"], row["symbol"]
        fills[fid] = row
        order = orders.get(row["order_id"])
        if aid not in accounts:
            fail(integrity, aid, "V2_ORPHAN_FILL_ACCOUNT", f"成交 {fid} 缺少账户")
        elif row["book_type"] != accounts[aid]["book_type"]:
            fail(isolation, aid, "CROSS_BOOK_CONTAMINATION", f"成交 {fid} 与账户类型不符")
        if order is None:
            fail(integrity, aid, "V2_ORPHAN_FILL_ORDER", f"成交 {fid} 缺少原始订单")
        else:
            if any(order[k] != row[k] for k in ("book_type", "account_id")):
                fail(isolation, aid, "CROSS_BOOK_CONTAMINATION", f"成交 {fid} 跨账本引用订单")
            if order["execution_origin"] != row["execution_origin"] or row["execution_origin"] not in (
                "FORWARD", "BACKFILL", "REPLAY",
            ):
                fail(isolation, aid, "BACKFILL_CONTAMINATION", f"成交 {fid} 来源与订单不符或无效")
            attr = row["attribution_status"]
            if (attr != order["attribution_status"] or
                    attr not in ("UNATTRIBUTED", "ATTRIBUTED_STRICT", "ATTRIBUTED_DEVIATED") or
                    (attr != "UNATTRIBUTED" and not (order["strategy_snapshot_id"] or "").strip())):
                fail(isolation, aid, "V2_ATTRIBUTION_MISMATCH", f"成交 {fid} 归因与策略快照不符")
            if order["symbol"] != symbol or order["side"] != row["side"]:
                fail(integrity, aid, "V2_ORDER_FILL_MISMATCH", f"成交 {fid} 与订单标的或方向不符")
        qty, price, fee = map(number, (row["quantity"], row["fill_price"], row["fee"]))
        if qty <= 0 or price <= 0 or fee < 0 or row["side"] not in ("BUY", "SELL"):
            fail(integrity, aid, "V2_BAD_FILL", f"成交 {fid} 数量、价格、方向或费用非法")
        signed = qty if row["side"] == "BUY" else -qty
        net[aid, symbol] += signed
        if net[aid, symbol] < 0:
            fail(positions, aid, "V2_OVERSELL", f"{symbol} 在成交 {fid} 时超卖")
        expected_postings[fid] = -signed * price - fee

    deltas = defaultdict(Decimal)
    postings = defaultdict(Decimal)
    for row in conn.execute("SELECT * FROM ledger_cash_events"):
        aid, fid, eid = row["account_id"], row["fill_id"], row["event_id"]
        amount = number(row["amount"])
        if aid not in accounts:
            fail(integrity, aid, "V2_ORPHAN_CASH_EVENT", f"流水 {eid} 缺少账户")
        elif row["currency"] != accounts[aid]["base_currency"]:
            fail(cash, aid, "V2_CASH_CURRENCY_MISMATCH", f"流水 {eid} 币种与账户不符")
        deltas[aid] += amount
        if fid is not None:
            if fid not in fills:
                fail(integrity, aid, "V2_ORPHAN_CASH_FILL_REF", f"流水 {eid} 引用不存在的成交")
            elif fills[fid]["account_id"] != aid:
                fail(isolation, aid, "CROSS_BOOK_CONTAMINATION", f"流水 {eid} 跨账户引用成交")
            if row["event_type"] in ("TRADE_SETTLEMENT", "FEE"):
                postings[fid] += amount
        elif row["event_type"] == "TRADE_SETTLEMENT":
            fail(integrity, aid, "V2_ORPHAN_CASH_FILL_REF", f"结算流水 {eid} 缺少成交")
    for fid, expected in expected_postings.items():
        if fid not in postings or abs(postings[fid] - expected) > cent:
            fail(cash, fills[fid]["account_id"], "V2_SETTLEMENT_MISMATCH", f"成交 {fid} 结算与费用合计不符")
    for aid, account in accounts.items():
        expected = number(account["initial_cash"]) + deltas[aid]
        actual = number(account["cash_balance"])
        if actual < 0 or abs(expected - actual) > cent:
            fail(cash, aid, "V2_CASH_RECONCILIATION_FAILED", f"现金余额 {actual} 与流水重算 {expected} 不符或为负")

    lots = defaultdict(Decimal)
    for row in conn.execute("SELECT * FROM position_lots"):
        aid, symbol = row["account_id"], row["symbol"]
        if aid not in accounts:
            fail(integrity, aid, "V2_ORPHAN_LOT_ACCOUNT", f"{symbol} 持仓缺少账户")
        qty = number(row["quantity_open"])
        if qty < 0:
            fail(positions, aid, "V2_NEGATIVE_POSITION", f"{symbol} 持仓为负")
        lots[aid, symbol] += qty
    for aid, symbol in net.keys() | lots.keys():
        if abs(net[aid, symbol] - lots[aid, symbol]) > Decimal("1e-9"):
            fail(positions, aid, "V2_POSITION_QTY_MISMATCH", f"{symbol} 剩余持仓与逐笔重建不符")

    seen = set()
    for row in conn.execute("SELECT * FROM equity_snapshots ORDER BY as_of_utc DESC, rowid DESC"):
        aid, sid = row["account_id"], row["snapshot_id"]
        account = accounts.get(aid)
        if account is None:
            fail(integrity, aid, "V2_ORPHAN_EQUITY_SNAPSHOT", f"净值快照 {sid} 缺少账户")
            continue
        unvalued = _parse_json(row["unvalued_positions_json"], None)
        if not isinstance(unvalued, list):
            fail(equity, aid, "V2_INVALID_UNVALUED_POSITIONS", f"净值快照 {sid} 无法核实未估值持仓")
        elif unvalued and (row["equity_complete"] != 0 or (aid not in seen and account["equity_complete"] != 0)):
            fail(equity, aid, "V2_UNVALUED_EQUITY_COMPLETE_INCONSISTENCY", f"快照 {sid} 有未估值持仓却标为完整")
        if abs(number(row["cash_balance"]) + number(row["market_value"]) - number(row["total_equity"])) > cent:
            fail(equity, aid, "V2_EQUITY_MISMATCH", f"快照 {sid} 的现金与持仓市值之和不等于净值")
        seen.add(aid)
    return len(accounts)


def _audit_v2_six_table_ledger(conn: sqlite3.Connection, tables: Set[str], add: Any) -> int:
    if not _SIX_TABLES.intersection(tables) and conn.execute("PRAGMA user_version").fetchone()[0] != 210:
        return 0
    try:
        columns = _table_columns(conn, "accounts")
        if "initial_cash_by_ccy_json" in columns and "cash_balance" not in columns:
            return _audit_qp20(conn, tables, add)
        if missing := _SIX_TABLES - tables:
            raise ValueError(f"缺少账本表 {sorted(missing)}")
        return _audit_qp21(conn, add)
    except (sqlite3.Error, IndexError, KeyError, ValueError, ArithmeticError) as exc:
        add("FAIL", INVARIANT_IDS[3], None, "database", "V2_INVALID_LEDGER", f"无法核实账本数据，{exc}")
        return 0


def audit_v2_six_table_ledger(db_path: Path | str) -> Dict[str, Any]:
    """Audit just the unified ledger, independent of any legacy deployments."""
    return audit_sqlite_ledger(db_path, _v2_only=True)


def audit_sqlite_ledger(
    db_path: Path | str,
    *,
    deployment_id: Optional[int] = None,
    read_only_immutable: bool = False,
    _v2_only: bool = False,
) -> Dict[str, Any]:
    """Run all 5 double-entry conservation invariants on any SQLite database (zero engine imports)."""
    checks: List[Dict[str, Any]] = []

    def add(
        level: str,
        invariant: str,
        deployment: Any,
        scope: str,
        code: str,
        message: str,
        **extra: Any,
    ) -> None:
        checks.append(
            {
                "level": level,
                "invariant": invariant,
                "deployment_id": deployment,
                "scope": scope,
                "code": code,
                "message": message,
                **extra,
            }
        )

    def _finalize(
        deployments_cnt: int = 0,
        manual_cnt: int = 0,
        broker_cnt: int = 0,
        v2_cnt: int = 0,
        shadow_cnt: int = 0,
    ) -> Dict[str, Any]:
        fails = [c for c in checks if c["level"] == "FAIL"]
        warns = [c for c in checks if c["level"] == "WARN"]
        invariants_summary: Dict[str, Dict[str, Any]] = {}
        for inv_id in INVARIANT_IDS:
            inv_fails = [c for c in fails if c["invariant"] == inv_id]
            inv_warns = [c for c in warns if c["invariant"] == inv_id]
            invariants_summary[inv_id] = {
                "ok": len(inv_fails) == 0,
                "fail_count": len(inv_fails),
                "warn_count": len(inv_warns),
            }
        return {
            "ok": len(fails) == 0,
            "deployments": deployments_cnt,
            "manual_accounts": manual_cnt,
            "broker_accounts": broker_cnt,
            "v2_accounts": v2_cnt,
            "shadow_sessions": shadow_cnt,
            "fail_count": len(fails),
            "warn_count": len(warns),
            "invariants": invariants_summary,
            "checks": checks,
            "failures": fails,
            "warnings": warns,
        }

    target = Path(db_path).expanduser().resolve()
    if not target.is_file() or target.stat().st_size == 0:
        add(
            "FAIL",
            "4_fill_integrity_zero_orphans",
            deployment_id,
            "database",
            "NO_LEDGER_TABLES",
            "目标 SQLite 文件不存在或为空，拒绝伪 PASS",
        )
        return _finalize()

    try:
        conn = _open_readonly_sqlite(target, immutable=read_only_immutable)
    except sqlite3.Error as exc:
        add(
            "FAIL",
            "4_fill_integrity_zero_orphans",
            deployment_id,
            "database",
            "SQLITE_OPEN_FAILED",
            f"无法以只读模式打开 SQLite 数据库：{exc}",
        )
        return _finalize()

    try:
        try:
            conn.execute("BEGIN")
            tables = {
                str(r[0])
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
        except sqlite3.Error as exc:
            add(
                "FAIL",
                "4_fill_integrity_zero_orphans",
                deployment_id,
                "database",
                "SQLITE_SCHEMA_READ_FAILED",
                f"无法读取 SQLite 表清单：{exc}",
            )
            return _finalize()

        has_any_ledger = bool(
            tables
            & {
                "engine_deployments",
                "deployments",
                "broker_accounts",
                "accounts",
                "shadow_sessions",
            }
        )
        if not has_any_ledger:
            add(
                "FAIL",
                "4_fill_integrity_zero_orphans",
                deployment_id,
                "database",
                "NO_LEDGER_TABLES",
                "数据库中未发现任何账本表（engine_deployments / broker_accounts / accounts / shadow_sessions），拒绝伪 PASS",
            )
            return _finalize()

        if _v2_only:
            count = _audit_v2_six_table_ledger(conn, tables, add)
            if not count and not checks:
                add("FAIL", INVARIANT_IDS[3], None, "database", "NO_DEPLOYMENTS", "没有可核对的 2.1 账户")
            return _finalize(v2_cnt=count)

        dep_cnt = _audit_engine_deployments(conn, tables, deployment_id, add)
        if deployment_id is not None:
            return _finalize(deployments_cnt=dep_cnt)

        broker_cnt, manual_cnt = _audit_broker_and_manual_books(conn, tables, add)
        shadow_cnt = _audit_shadow_sessions(conn, tables, add)
        v2_cnt = _audit_v2_six_table_ledger(conn, tables, add)

        if dep_cnt == 0 and broker_cnt == 0 and manual_cnt == 0 and shadow_cnt == 0 and v2_cnt == 0:
            add(
                "FAIL",
                "4_fill_integrity_zero_orphans",
                None,
                "database",
                "NO_DEPLOYMENTS",
                "没有找到可核对的部署账户、模拟/手工账本或 v2 账本记录",
            )
        return _finalize(
            deployments_cnt=dep_cnt,
            manual_cnt=manual_cnt,
            broker_cnt=broker_cnt,
            v2_cnt=v2_cnt,
            shadow_cnt=shadow_cnt,
        )
    finally:
        conn.close()


def _sanitize_label(label: str) -> str:
    cleaned = _SAFE_LABEL_RE.sub("_", str(label or "manual").strip()).strip("_").lower()
    return (cleaned[:32] or "manual")


def resolve_safe_backup_path(backup_dir: Path | str, filename: str) -> Path:
    """Strictly resolve `filename` inside `backup_dir`, blocking traversal, slashes, and symlink escapes."""
    raw = str(filename or "").strip()
    if (
        not raw
        or "\x00" in raw
        or "/" in raw
        or "\\" in raw
        or ".." in raw
        or raw.startswith(".")
        or not _SAFE_BACKUP_FILENAME_RE.match(raw)
    ):
        raise ValueError("Invalid backup filename: path traversal or unsupported characters rejected.")

    bdir = Path(backup_dir).expanduser().resolve()
    candidate = bdir / raw
    if candidate.is_symlink():
        raise ValueError("Invalid backup filename: symbolic links are not permitted.")
    resolved = candidate.resolve()
    try:
        rel = resolved.relative_to(bdir)
    except ValueError as exc:
        raise ValueError("Invalid backup filename: resolved path escapes backup directory.") from exc
    if len(rel.parts) != 1 or rel.parts[0] != raw:
        raise ValueError("Invalid backup filename: must refer to a direct child .db file.")
    return resolved


def list_backups_in_dir(backup_dir: Path | str) -> List[Dict[str, Any]]:
    """List direct `.db` backups inside `backup_dir` without exposing host absolute paths."""
    bdir = Path(backup_dir).expanduser().resolve()
    if not bdir.is_dir():
        return []

    items: List[Tuple[float, Dict[str, Any]]] = []
    for entry in bdir.iterdir():
        if entry.name.startswith(".") or entry.suffix.lower() != ".db":
            continue
        if entry.is_symlink() or not entry.is_file():
            continue
        try:
            resolved = entry.resolve()
            resolved.relative_to(bdir)
        except ValueError:
            continue
        try:
            st = resolved.stat()
        except OSError:
            continue
        sidecar_sha = _read_sha256_sidecar(resolved)
        digest = sidecar_sha or sha256_file(resolved)
        created_iso = (
            datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)
            .isoformat()
            .replace("+00:00", "Z")
        )
        items.append(
            (
                st.st_mtime,
                {
                    "backup_id": resolved.stem,
                    "filename": resolved.name,
                    "sha256": digest,
                    "size_bytes": int(st.st_size),
                    "created_at_utc": created_iso,
                    "has_sha256_sidecar": sidecar_sha is not None,
                },
            )
        )
    items.sort(key=lambda pair: (pair[0], pair[1]["filename"]), reverse=True)
    return [meta for _, meta in items]


def create_wal_safe_backup(
    source_db_path: Path | str,
    backup_dir: Path | str,
    label: str = "manual",
) -> Dict[str, Any]:
    """Create a WAL-safe online SQLite backup via `sqlite3.Connection.backup()` + `.sha256` sidecar."""
    src = Path(source_db_path).expanduser().resolve()
    if not src.is_file() or src.stat().st_size == 0:
        raise FileNotFoundError("Source SQLite database file not found or empty.")

    bdir = Path(backup_dir).expanduser().resolve()
    bdir.mkdir(parents=True, exist_ok=True)

    safe_label = _sanitize_label(label)
    now_utc = datetime.now(timezone.utc)
    ts = now_utc.strftime("%Y%m%dT%H%M%S_%fZ")
    backup_id = f"qp_backup_{safe_label}_{ts}"
    filename = f"{backup_id}.db"
    final_path = bdir / filename
    tmp_path = bdir / f".{filename}.tmp"

    try:
        src_conn = sqlite3.connect(str(src), timeout=30.0)
        try:
            dst_conn = sqlite3.connect(str(tmp_path), timeout=30.0)
            try:
                src_conn.backup(dst_conn)
                dst_conn.commit()
            finally:
                dst_conn.close()
        finally:
            src_conn.close()

        # Verify integrity on temp copy before atomic rename
        check_conn = _open_readonly_sqlite(tmp_path, immutable=True)
        try:
            rows = check_conn.execute("PRAGMA integrity_check").fetchall()
            if not rows or any(str(r[0]).strip().lower() != "ok" for r in rows):
                raise ValueError("SQLite integrity_check failed on newly created backup.")
        finally:
            check_conn.close()

        # Windows requires a writable handle to flush the temporary copy.
        with tmp_path.open("r+b") as fh:
            os.fsync(fh.fileno())
        os.replace(tmp_path, final_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise

    digest = sha256_file(final_path)
    sidecar_final = bdir / f"{filename}.sha256"
    sidecar_tmp = bdir / f".{filename}.sha256.tmp"
    sidecar_tmp.write_text(f"{digest}  {filename}\n", encoding="utf-8")
    os.replace(sidecar_tmp, sidecar_final)

    audit = audit_sqlite_ledger(final_path, read_only_immutable=True)
    return {
        "backup_id": backup_id,
        "filename": filename,
        "label": safe_label,
        "sha256": digest,
        "size_bytes": int(final_path.stat().st_size),
        "created_at_utc": now_utc.isoformat().replace("+00:00", "Z"),
        "audit_ok": bool(audit["ok"]),
        "audit_fail_count": int(audit["fail_count"]),
        "audit_warn_count": int(audit["warn_count"]),
        "has_sha256_sidecar": True,
    }


def run_sandbox_restore_dry_run(
    candidate_db_path: Path | str,
    expected_sha256: Optional[str] = None,
) -> Dict[str, Any]:
    """Execute the 4-gate A34 restore dry-run inside an isolated temp sandbox (NEVER touches live DB).

    Sequential gates:
      1. SHA-256 computation & optional match (`SHA256_MISMATCH`)
      2. SQLite header + `PRAGMA integrity_check == ok` (`SQLITE_INTEGRITY_FAILED`)
      3. Schema version (`PRAGMA user_version`) & known QuantPilot core tables (`SCHEMA_VERSION_INVALID`)
      4. `audit_sqlite_ledger()` 5-invariant conservation check (`LEDGER_CONSERVATION_FAILED`)
    """
    src = Path(candidate_db_path).expanduser().resolve()
    checked_at = _utcnow_iso()
    norm_expected = str(expected_sha256).strip().lower() if expected_sha256 is not None else None
    if norm_expected == "":
        norm_expected = None

    def _skipped(gate: str, title: str, reason: str) -> Dict[str, Any]:
        return {
            "gate": gate,
            "title": title,
            "status": "SKIPPED",
            "code": None,
            "message": reason,
            "details": {},
        }

    if not src.is_file():
        fail_code = "SHA256_MISMATCH" if norm_expected else "SQLITE_INTEGRITY_FAILED"
        fail_msg = "Candidate backup file does not exist or is not a regular file."
        return {
            "ok": False,
            "can_hot_swap": False,
            "failure_code": fail_code,
            "failure_message": fail_msg,
            "sha256": None,
            "expected_sha256": norm_expected,
            "size_bytes": 0,
            "schema_version": None,
            "detected_tables": [],
            "gates": [
                {
                    "gate": "sha256",
                    "title": "SHA-256 Digest Verification",
                    "status": "FAIL",
                    "code": fail_code,
                    "message": fail_msg,
                    "details": {},
                },
                _skipped("sqlite_integrity", "SQLite Integrity Check", "Skipped after prior gate failure."),
                _skipped("schema_sanity", "Schema Version & Core Tables", "Skipped after prior gate failure."),
                _skipped("ledger_conservation", "5-Invariant Ledger Conservation Audit", "Skipped after prior gate failure."),
            ],
            "failures": [
                {
                    "level": "FAIL",
                    "invariant": "4_fill_integrity_zero_orphans",
                    "deployment_id": None,
                    "scope": "sandbox",
                    "code": fail_code,
                    "message": fail_msg,
                }
            ],
            "warnings": [],
            "audit_summary": {},
            "checked_at_utc": checked_at,
            "live_db_touched": False,
            "live_execution_locked_off": True,
        }

    with tempfile.TemporaryDirectory(prefix="qp_a34_sandbox_") as tmp_dir:
        sandbox_db = Path(tmp_dir) / "candidate_sandbox.db"
        shutil.copy2(src, sandbox_db)
        size_bytes = int(sandbox_db.stat().st_size)

        # Gate 1: SHA-256 computation & optional match
        actual_sha256 = sha256_file(sandbox_db).lower()
        if norm_expected is not None and (
            not _SHA256_HEX_RE.match(norm_expected) or actual_sha256 != norm_expected
        ):
            msg = "Candidate backup SHA-256 digest does not match expected_sha256."
            return {
                "ok": False,
                "can_hot_swap": False,
                "failure_code": "SHA256_MISMATCH",
                "failure_message": msg,
                "sha256": actual_sha256,
                "expected_sha256": norm_expected,
                "size_bytes": size_bytes,
                "schema_version": None,
                "detected_tables": [],
                "gates": [
                    {
                        "gate": "sha256",
                        "title": "SHA-256 Digest Verification",
                        "status": "FAIL",
                        "code": "SHA256_MISMATCH",
                        "message": msg,
                        "details": {
                            "actual_sha256": actual_sha256,
                            "expected_sha256": norm_expected,
                            "matched": False,
                        },
                    },
                    _skipped("sqlite_integrity", "SQLite Integrity Check", "Skipped after SHA256_MISMATCH."),
                    _skipped("schema_sanity", "Schema Version & Core Tables", "Skipped after SHA256_MISMATCH."),
                    _skipped("ledger_conservation", "5-Invariant Ledger Conservation Audit", "Skipped after SHA256_MISMATCH."),
                ],
                "failures": [
                    {
                        "level": "FAIL",
                        "invariant": "4_fill_integrity_zero_orphans",
                        "deployment_id": None,
                        "scope": "sandbox",
                        "code": "SHA256_MISMATCH",
                        "message": msg,
                    }
                ],
                "warnings": [],
                "audit_summary": {},
                "checked_at_utc": checked_at,
                "live_db_touched": False,
                "live_execution_locked_off": True,
            }

        gate1 = {
            "gate": "sha256",
            "title": "SHA-256 Digest Verification",
            "status": "PASS",
            "code": None,
            "message": (
                "SHA-256 matched expected_sha256."
                if norm_expected is not None
                else "SHA-256 computed successfully."
            ),
            "details": {
                "actual_sha256": actual_sha256,
                "expected_sha256": norm_expected,
                "matched": True if norm_expected is not None else None,
            },
        }

        # Gate 2: SQLite header + PRAGMA integrity_check == ok
        integrity_ok = False
        integrity_detail = ""
        if not _has_sqlite_magic_header(sandbox_db):
            integrity_detail = "File is missing a valid SQLite 3 format header or is truncated."
        else:
            try:
                conn = _open_readonly_sqlite(sandbox_db, immutable=True)
                try:
                    rows = conn.execute("PRAGMA integrity_check").fetchall()
                    values = [str(r[0]).strip() for r in rows]
                    if values and all(v.lower() == "ok" for v in values):
                        integrity_ok = True
                        integrity_detail = "PRAGMA integrity_check returned ok."
                    else:
                        integrity_detail = f"PRAGMA integrity_check reported errors: {values[:5]}"
                finally:
                    conn.close()
            except sqlite3.Error as exc:
                integrity_detail = f"SQLite integrity check raised an error: {exc}"

        if not integrity_ok:
            return {
                "ok": False,
                "can_hot_swap": False,
                "failure_code": "SQLITE_INTEGRITY_FAILED",
                "failure_message": integrity_detail,
                "sha256": actual_sha256,
                "expected_sha256": norm_expected,
                "size_bytes": size_bytes,
                "schema_version": None,
                "detected_tables": [],
                "gates": [
                    gate1,
                    {
                        "gate": "sqlite_integrity",
                        "title": "SQLite Integrity Check",
                        "status": "FAIL",
                        "code": "SQLITE_INTEGRITY_FAILED",
                        "message": integrity_detail,
                        "details": {"integrity_check": "failed"},
                    },
                    _skipped("schema_sanity", "Schema Version & Core Tables", "Skipped after SQLITE_INTEGRITY_FAILED."),
                    _skipped("ledger_conservation", "5-Invariant Ledger Conservation Audit", "Skipped after SQLITE_INTEGRITY_FAILED."),
                ],
                "failures": [
                    {
                        "level": "FAIL",
                        "invariant": "4_fill_integrity_zero_orphans",
                        "deployment_id": None,
                        "scope": "sandbox",
                        "code": "SQLITE_INTEGRITY_FAILED",
                        "message": integrity_detail,
                    }
                ],
                "warnings": [],
                "audit_summary": {},
                "checked_at_utc": checked_at,
                "live_db_touched": False,
                "live_execution_locked_off": True,
            }

        gate2 = {
            "gate": "sqlite_integrity",
            "title": "SQLite Integrity Check",
            "status": "PASS",
            "code": None,
            "message": integrity_detail,
            "details": {"integrity_check": "ok"},
        }

        # Gate 3: Schema version / table sanity check
        schema_version: Optional[int] = None
        alembic_version: Optional[str] = None
        all_tables: Set[str] = set()
        schema_error: Optional[str] = None
        try:
            conn = _open_readonly_sqlite(sandbox_db, immutable=True)
            try:
                uv_row = conn.execute("PRAGMA user_version").fetchone()
                schema_version = int(uv_row[0]) if uv_row and uv_row[0] is not None else 0
                all_tables = {
                    str(r[0])
                    for r in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    ).fetchall()
                }
                if "alembic_version" in all_tables:
                    av_row = conn.execute("SELECT version_num FROM alembic_version LIMIT 1").fetchone()
                    alembic_version = str(av_row[0]).strip() if av_row and av_row[0] else ""
                    if not alembic_version:
                        schema_error = "alembic_version table is present but version_num is empty."
            finally:
                conn.close()
        except sqlite3.Error as exc:
            schema_error = f"Failed to inspect SQLite schema metadata: {exc}"

        core_tables_found = sorted(all_tables & KNOWN_QUANTPILOT_CORE_TABLES)
        ledger_tables_found = sorted(all_tables & KNOWN_QUANTPILOT_LEDGER_TABLES)

        if schema_error is None:
            if schema_version is None or schema_version < 0:
                schema_error = f"Invalid PRAGMA user_version: {schema_version}."
            elif not ledger_tables_found:
                schema_error = (
                    "No known QuantPilot core ledger tables found in candidate SQLite database."
                )

        if schema_error is not None:
            return {
                "ok": False,
                "can_hot_swap": False,
                "failure_code": "SCHEMA_VERSION_INVALID",
                "failure_message": schema_error,
                "sha256": actual_sha256,
                "expected_sha256": norm_expected,
                "size_bytes": size_bytes,
                "schema_version": schema_version,
                "detected_tables": core_tables_found,
                "gates": [
                    gate1,
                    gate2,
                    {
                        "gate": "schema_sanity",
                        "title": "Schema Version & Core Tables",
                        "status": "FAIL",
                        "code": "SCHEMA_VERSION_INVALID",
                        "message": schema_error,
                        "details": {
                            "user_version": schema_version,
                            "alembic_version": alembic_version,
                            "table_count": len(all_tables),
                            "core_tables": core_tables_found,
                        },
                    },
                    _skipped(
                        "ledger_conservation",
                        "5-Invariant Ledger Conservation Audit",
                        "Skipped after SCHEMA_VERSION_INVALID.",
                    ),
                ],
                "failures": [
                    {
                        "level": "FAIL",
                        "invariant": "4_fill_integrity_zero_orphans",
                        "deployment_id": None,
                        "scope": "sandbox",
                        "code": "SCHEMA_VERSION_INVALID",
                        "message": schema_error,
                    }
                ],
                "warnings": [],
                "audit_summary": {},
                "checked_at_utc": checked_at,
                "live_db_touched": False,
                "live_execution_locked_off": True,
            }

        gate3 = {
            "gate": "schema_sanity",
            "title": "Schema Version & Core Tables",
            "status": "PASS",
            "code": None,
            "message": f"Schema valid (user_version={schema_version}, {len(ledger_tables_found)} core ledger tables).",
            "details": {
                "user_version": schema_version,
                "alembic_version": alembic_version,
                "table_count": len(all_tables),
                "core_tables": core_tables_found,
                "ledger_tables": ledger_tables_found,
            },
        }

        # Gate 4: 5-invariant double-entry ledger conservation audit
        audit = audit_sqlite_ledger(sandbox_db, read_only_immutable=True)
        audit_summary = {
            "ok": bool(audit["ok"]),
            "deployments": int(audit["deployments"]),
            "manual_accounts": int(audit["manual_accounts"]),
            "broker_accounts": int(audit["broker_accounts"]),
            "v2_accounts": int(audit["v2_accounts"]),
            "shadow_sessions": int(audit["shadow_sessions"]),
            "fail_count": int(audit["fail_count"]),
            "warn_count": int(audit["warn_count"]),
            "invariants": audit["invariants"],
        }

        if int(audit["fail_count"]) > 0:
            fail_msg = (
                f"Ledger conservation audit failed with {audit['fail_count']} violation(s); "
                "hot swap permanently disabled for this backup."
            )
            gate4 = {
                "gate": "ledger_conservation",
                "title": "5-Invariant Ledger Conservation Audit",
                "status": "FAIL",
                "code": "LEDGER_CONSERVATION_FAILED",
                "message": fail_msg,
                "details": audit_summary,
            }
            return {
                "ok": False,
                "can_hot_swap": False,
                "failure_code": "LEDGER_CONSERVATION_FAILED",
                "failure_message": fail_msg,
                "sha256": actual_sha256,
                "expected_sha256": norm_expected,
                "size_bytes": size_bytes,
                "schema_version": schema_version,
                "detected_tables": core_tables_found,
                "gates": [gate1, gate2, gate3, gate4],
                "failures": list(audit["failures"]),
                "warnings": list(audit["warnings"]),
                "audit_summary": audit_summary,
                "checked_at_utc": checked_at,
                "live_db_touched": False,
                "live_execution_locked_off": True,
            }

        gate4 = {
            "gate": "ledger_conservation",
            "title": "5-Invariant Ledger Conservation Audit",
            "status": "PASS",
            "code": None,
            "message": "All 5 double-entry ledger conservation invariants passed (0 FAIL).",
            "details": audit_summary,
        }
        return {
            "ok": True,
            "can_hot_swap": True,
            "failure_code": None,
            "failure_message": None,
            "sha256": actual_sha256,
            "expected_sha256": norm_expected,
            "size_bytes": size_bytes,
            "schema_version": schema_version,
            "detected_tables": core_tables_found,
            "gates": [gate1, gate2, gate3, gate4],
            "failures": [],
            "warnings": list(audit["warnings"]),
            "audit_summary": audit_summary,
            "checked_at_utc": checked_at,
            "live_db_touched": False,
            "live_execution_locked_off": True,
        }


__all__ = [
    "ABS_TOL",
    "CASH_ABS_TOL",
    "INVARIANT_IDS",
    "KNOWN_QUANTPILOT_CORE_TABLES",
    "KNOWN_QUANTPILOT_LEDGER_TABLES",
    "QTY_TOL",
    "VALID_V2_BOOK_TYPES",
    "audit_sqlite_ledger",
    "check_fill_costs",
    "create_wal_safe_backup",
    "list_backups_in_dir",
    "reconstruct_positions",
    "resolve_safe_backup_path",
    "run_sandbox_restore_dry_run",
    "sha256_file",
]
