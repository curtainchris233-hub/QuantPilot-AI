#!/usr/bin/env python3
"""独立复算：部署虚拟盘账本是否自洽（只读，不调用引擎的对账逻辑）。

审计纪律：不能只用开发者自己的对账函数来证明账本正确。本脚本直接用 SQL 读表，
用普通 Python 重算：

1. 现金 + Σ(持仓数量 × 最新价) 是否等于记录的 current_equity；
2. 每笔已成交订单：filled_qty > 0、fill_price > 0、notional ≈ qty × price、fee ≥ 0；
3. 从 initial_capital 出发，按"买入付出（名义额+费用）、卖出收回（名义额-费用）"
   重算现金，是否等于记录值；
4. 持仓数量非负、市值与数量×最新价一致；
5. 正式信号的目标权重在 [0, 100]，且新信号（有 construction 的）口径合法。
6. 全库审计自动识别 2.1 六表账本，与旧账本合并统计失败数。指定文件只依赖标准库。

用法：
    python3 scripts/verify_ledger_independent.py                     # 全量检查
    python3 scripts/verify_ledger_independent.py --json              # 机器可读
    python3 scripts/verify_ledger_independent.py --deployment 3
    python3 scripts/verify_ledger_independent.py --db-path /path/to/candidate.db

退出码：0 = 全部通过（允许 WARN）；1 = 有 FAIL。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
from pathlib import Path
import sys
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

_BACKEND_DIR = Path(__file__).resolve().parents[1] / "backend"
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))


def _load_standalone_audit_module():
    mod_path = _BACKEND_DIR / "security" / "ledger_audit_standalone.py"
    spec = importlib.util.spec_from_file_location("_qp_ledger_audit_standalone", mod_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load standalone ledger audit module at {mod_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_STANDALONE = _load_standalone_audit_module()

ABS_TOL = _STANDALONE.ABS_TOL
CASH_ABS_TOL = _STANDALONE.CASH_ABS_TOL
reconstruct_positions = _STANDALONE.reconstruct_positions
check_fill_costs = _STANDALONE.check_fill_costs
audit_sqlite_ledger = _STANDALONE.audit_sqlite_ledger

_MARKET_TZ = {
    "US": "America/New_York",
    "HK": "Asia/Hong_Kong",
    "CN": "Asia/Shanghai",
    "CRYPTO": "UTC",
}


def _market_today(market: Any, now: datetime | None = None) -> str:
    """信号过期按市场当地日期判断，避免 UTC 跨日造成误报。"""
    key = str(market or "US").strip().upper()
    tz = ZoneInfo(_MARKET_TZ.get(key, "UTC"))
    return (now or datetime.now(timezone.utc)).astimezone(tz).date().isoformat()


def _table_exists(table_name: str) -> bool:
    import database
    from sqlalchemy import inspect as sa_inspect

    try:
        return table_name in set(sa_inspect(database.engine).get_table_names())
    except Exception:
        return False


def _rows(sql: str, params: Dict[str, Any] | None = None) -> List[Dict[str, Any]]:
    import database
    from sqlalchemy import text

    with database.engine.connect() as conn:
        result = conn.execute(text(sql), params or {})
        keys = list(result.keys())
        return [dict(zip(keys, row)) for row in result.fetchall()]


def _close(a: Any, b: Any, *, abs_tol: float = ABS_TOL, rel_tol: float = 1e-6) -> bool:
    try:
        left, right = float(a), float(b)
    except (TypeError, ValueError):
        return False
    if not (math.isfinite(left) and math.isfinite(right)):
        return False
    return abs(left - right) <= max(abs_tol, abs(right) * rel_tol)


def _verify_manual_imported_books(add) -> int:
    """Independently replay `manual_imported` ExecutionFill + ManualLedgerEvent books via raw SQL."""
    if not _table_exists("broker_accounts"):
        return 0
    manual_accounts = _rows(
        "SELECT id, name, broker, environment, access_mode, config_json, status "
        "FROM broker_accounts WHERE broker = 'manual_imported' AND status != 'ARCHIVED' ORDER BY id"
    )
    if not manual_accounts:
        return 0

    has_fills = _table_exists("execution_fills")
    has_events = _table_exists("manual_ledger_events")
    has_snaps = _table_exists("account_snapshots")

    for acct in manual_accounts:
        acct_id = int(acct["id"])
        tag = f"manual:{acct_id}"
        try:
            cfg = json.loads(acct.get("config_json") or "{}")
            if not isinstance(cfg, dict):
                cfg = {}
        except (TypeError, ValueError):
            cfg = {}
        base_ccy = str(cfg.get("currency") or "USD").strip().upper() or "USD"
        init_map = cfg.get("initial_cash_by_currency")
        cash_by_ccy: Dict[str, float] = {}
        if isinstance(init_map, dict) and init_map:
            for k, v in init_map.items():
                cash_by_ccy[str(k).strip().upper()] = float(v or 0.0)
        else:
            cash_by_ccy[base_ccy] = float(cfg.get("initial_cash") or 0.0)

        fills = (
            _rows(
                "SELECT id, venue_fill_id, symbol, side, fill_qty, fill_price, fee, fee_currency, filled_at "
                "FROM execution_fills WHERE account_id = :aid AND orphan_reason IS NULL ORDER BY filled_at ASC, id ASC",
                {"aid": acct_id},
            )
            if has_fills
            else []
        )
        events = (
            _rows(
                "SELECT id, external_event_id, event_type, symbol, currency, amount, split_ratio, event_time_utc "
                "FROM manual_ledger_events WHERE account_id = :aid ORDER BY event_time_utc ASC, id ASC",
                {"aid": acct_id},
            )
            if has_events
            else []
        )

        timeline: List[tuple[str, int, int, str, Dict[str, Any]]] = []
        for f in fills:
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
                qty = float(row["fill_qty"] or 0.0)
                price = float(row["fill_price"] or 0.0)
                fee = float(row["fee"] or 0.0)
                ccy = str(row.get("fee_currency") or base_ccy).strip().upper()
                cash_by_ccy.setdefault(ccy, 0.0)
                if qty <= 0 or price <= 0:
                    add("FAIL", tag, "MANUAL_BAD_FILL", f"手工成交 {row['venue_fill_id']} 数量/价格非法：{qty} @ {price}")
                    continue
                if fee < -1e-9:
                    add("FAIL", tag, "MANUAL_NEGATIVE_FEE", f"手工成交 {row['venue_fill_id']} 费用为负：{fee}")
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
                    if qty > st["qty"] + 1e-6:
                        add(
                            "FAIL",
                            tag,
                            "MANUAL_OVERSELL",
                            f"手工账本 {sym} 卖出 {qty} 超过持仓 {st['qty']}（成交 {row['venue_fill_id']}）",
                        )
                    matched = min(st["qty"], qty)
                    st["cost_basis"] = max(0.0, st["cost_basis"] - st["avg"] * matched)
                    st["qty"] = max(0.0, st["qty"] - qty)
                    st["avg"] = st["cost_basis"] / st["qty"] if st["qty"] > 1e-9 else 0.0
                else:
                    add("FAIL", tag, "MANUAL_BAD_SIDE", f"手工成交 {row['venue_fill_id']} 方向非法：{side}")
            else:
                et = str(row.get("event_type") or "").upper()
                ccy = str(row.get("currency") or base_ccy).strip().upper()
                amt = abs(float(row.get("amount") or 0.0))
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
                    ratio = float(row.get("split_ratio") or 0.0)
                    sym = str(row.get("symbol") or "").strip().upper()
                    if ratio <= 0:
                        add("FAIL", tag, "MANUAL_BAD_SPLIT", f"拆股事件 {row['external_event_id']} 比例非法：{ratio}")
                    elif sym in positions and positions[sym]["qty"] > 1e-9:
                        positions[sym]["qty"] *= ratio
                        positions[sym]["avg"] = positions[sym]["cost_basis"] / positions[sym]["qty"]

        if has_snaps:
            snaps = _rows(
                "SELECT base_currency, total_equity, available_cash, holdings_value "
                "FROM account_snapshots WHERE account_id = :aid ORDER BY synced_at DESC, id DESC LIMIT 1",
                {"aid": acct_id},
            )
            if snaps:
                snap = snaps[0]
                s_ccy = str(snap.get("base_currency") or base_ccy).strip().upper()
                expected_cash = float(cash_by_ccy.get(s_ccy, 0.0))
                rec_cash = float(snap.get("available_cash") or 0.0)
                rec_hold = float(snap.get("holdings_value") or 0.0)
                rec_eq = float(snap.get("total_equity") or 0.0)
                if not _close(rec_cash, expected_cash, abs_tol=CASH_ABS_TOL, rel_tol=0.0):
                    add(
                        "FAIL",
                        tag,
                        "MANUAL_CASH_RECONCILIATION_FAILED",
                        f"手工账本快照现金 {rec_cash:.4f} != 按成交/事件重算 {expected_cash:.4f} ({s_ccy})",
                    )
                if not _close(rec_eq, rec_cash + rec_hold, abs_tol=CASH_ABS_TOL, rel_tol=0.0):
                    add(
                        "FAIL",
                        tag,
                        "MANUAL_EQUITY_MISMATCH",
                        f"手工账本快照净值 {rec_eq:.4f} != 现金 {rec_cash:.4f} + 持仓市值 {rec_hold:.4f}",
                    )
    return len(manual_accounts)


def verify(
    deployment_id: int | None = None,
    db_path: str | Path | None = None,
) -> Dict[str, Any]:
    if db_path is not None:
        return audit_sqlite_ledger(Path(db_path), deployment_id=deployment_id)

    import database

    sqlite_path = database._sqlite_path_from_engine(database.engine)
    if sqlite_path is not None:
        return audit_sqlite_ledger(sqlite_path, deployment_id=deployment_id)

    checks: List[Dict[str, Any]] = []

    def add(level: str, deployment, code: str, message: str, **extra: Any) -> None:
        checks.append(
            {
                "level": level,
                "deployment_id": deployment,
                "code": code,
                "message": message,
                **extra,
            }
        )

    has_dep_table = _table_exists("engine_deployments")
    has_broker_table = _table_exists("broker_accounts")
    if not has_dep_table and not has_broker_table:
        add("FAIL", deployment_id, "NO_LEDGER_TABLES", "数据库中未发现任何账本表（engine_deployments / broker_accounts），拒绝伪 PASS")
        return {
            "ok": False,
            "deployments": 0,
            "manual_accounts": 0,
            "fail_count": 1,
            "warn_count": 0,
            "checks": checks,
        }

    deployments = _rows("SELECT * FROM engine_deployments ORDER BY id") if has_dep_table else []
    if deployment_id is not None:
        deployments = [d for d in deployments if int(d["id"]) == int(deployment_id)]
        if not deployments:
            add("FAIL", deployment_id, "NO_DEPLOYMENTS", "没有找到可核对的部署账户")
            return {
                "ok": False,
                "deployments": 0,
                "manual_accounts": 0,
                "fail_count": 1,
                "warn_count": 0,
                "checks": checks,
            }

    manual_count = _verify_manual_imported_books(add) if deployment_id is None else 0
    if not deployments and manual_count == 0:
        add("FAIL", deployment_id, "NO_DEPLOYMENTS", "没有找到可核对的部署账户或手工导入账本")
        return {
            "ok": False,
            "deployments": 0,
            "manual_accounts": 0,
            "fail_count": 1,
            "warn_count": 0,
            "checks": checks,
        }

    positions = (
        _rows("SELECT * FROM engine_virtual_positions ORDER BY deployment_id, symbol")
        if deployments and _table_exists("engine_virtual_positions")
        else []
    )
    orders = (
        _rows("SELECT * FROM engine_virtual_orders ORDER BY deployment_id, id")
        if deployments and _table_exists("engine_virtual_orders")
        else []
    )
    signals = (
        _rows(
            "SELECT id, deployment_id, symbol, market, bar_date, classification, action, target_weight_pct, "
            "opportunity_status, execution_status, valid_until_date, detail_json "
            "FROM engine_formal_signals ORDER BY deployment_id, id"
        )
        if deployments and _table_exists("engine_formal_signals")
        else []
    )

    pos_by_dep: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for row in positions:
        pos_by_dep[int(row["deployment_id"])].append(row)
    orders_by_dep: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for row in orders:
        orders_by_dep[int(row["deployment_id"])].append(row)
    sig_by_dep: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for row in signals:
        sig_by_dep[int(row["deployment_id"])].append(row)

    for dep in deployments:
        dep_id = int(dep["id"])
        if deployment_id is not None and dep_id != int(deployment_id):
            continue
        init_cap = float(dep["initial_capital"] or 0.0)
        cash = float(dep["cash"] or 0.0)
        equity = float(dep["current_equity"] or 0.0)

        positions_value = 0.0
        for pos in pos_by_dep.get(dep_id, []):
            qty = float(pos["quantity"] or 0.0)
            last = float(pos["last_price"] or 0.0)
            mv = float(pos["market_value"] or 0.0)
            if qty < -1e-9:
                add("FAIL", dep_id, "NEGATIVE_POSITION", f"{pos['symbol']} 持仓量为负：{qty}")
            if qty > 1e-9 and last <= 0:
                add("FAIL", dep_id, "POSITION_NO_PRICE", f"{pos['symbol']} 有持仓但最新价为 {last}")
            if not _close(mv, qty * last):
                add(
                    "FAIL",
                    dep_id,
                    "POSITION_MARK_MISMATCH",
                    f"{pos['symbol']} 市值 {mv:.4f} != 数量×最新价 {qty * last:.4f}",
                )
            positions_value += mv

        if not _close(equity, cash + positions_value):
            add(
                "FAIL",
                dep_id,
                "EQUITY_MISMATCH",
                f"记录净值 {equity:.4f} != 现金 {cash:.4f} + 持仓市值 {positions_value:.4f}",
            )

        # 现金复算：初始资金 - 买入（名义额+费用）+ 卖出（名义额-费用）
        expected_cash = init_cap
        filled = 0
        seen_signals: Dict[int, int] = defaultdict(int)
        for order in orders_by_dep.get(dep_id, []):
            if str(order["status"]).upper() != "FILLED":
                continue
            filled += 1
            qty = float(order["filled_qty"] or 0.0)
            price = float(order["fill_price"] or 0.0)
            notional = float(order["notional"] or 0.0)
            fee = float(order["fee"] or 0.0)
            side = str(order["side"]).upper()
            if qty <= 0 or price <= 0:
                add("FAIL", dep_id, "BAD_FILL", f"订单 {order['order_uid']} 成交数量/价格非法：{qty} @ {price}")
                continue
            if fee < -1e-9:
                add("FAIL", dep_id, "NEGATIVE_FEE", f"订单 {order['order_uid']} 费用为负：{fee}")
            if not _close(notional, qty * price):
                add(
                    "FAIL",
                    dep_id,
                    "NOTIONAL_MISMATCH",
                    f"订单 {order['order_uid']} 名义额 {notional:.4f} != 数量×成交价 {qty * price:.4f}",
                )
            if side == "BUY":
                expected_cash -= notional + fee
            elif side == "SELL":
                expected_cash += notional - fee
            else:
                add("FAIL", dep_id, "BAD_SIDE", f"订单 {order['order_uid']} 方向非法：{side}")
            for finding in check_fill_costs(
                order, realistic_costs=bool(dep.get("realistic_costs", 1))
            ):
                add(
                    "FAIL",
                    dep_id,
                    finding["code"],
                    f"订单 {order['order_uid']}: {finding['message']}",
                )
            sig_id = order["signal_id"]
            if sig_id is not None:
                seen_signals[int(sig_id)] += 1

        if not _close(cash, expected_cash, abs_tol=CASH_ABS_TOL, rel_tol=0.0):
            add(
                "FAIL",
                dep_id,
                "CASH_RECONCILIATION_FAILED",
                f"记录现金 {cash:.4f} != 按成交重算 {expected_cash:.4f}（{filled} 笔成交，容差 ±{CASH_ABS_TOL:.2f}）",
            )

        filled_order_signal_ids = {
            int(order["signal_id"])
            for order in orders_by_dep.get(dep_id, [])
            if order["signal_id"] is not None and str(order["status"]).upper() == "FILLED"
        }
        pending_order_signal_ids = {
            int(order["signal_id"])
            for order in orders_by_dep.get(dep_id, [])
            if order["signal_id"] is not None
            and str(order["status"]).upper() == "PENDING_NEXT_OPEN"
        }

        # 持仓成本与已实现盈亏：用成交逐笔重建后与库里的持仓行对账
        rebuilt, oversells = reconstruct_positions(orders_by_dep.get(dep_id, []))
        for item in oversells:
            add(
                "FAIL",
                dep_id,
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
                        dep_id,
                        "MISSING_POSITION_ROW",
                        f"{symbol} 按成交应有 {expected['qty']} 股持仓，但账本里没有持仓行",
                    )
                continue
            qty = float(row["quantity"] or 0.0)
            avg = float(row["avg_entry_price"] or 0.0)
            realized = float(row["realized_pnl"] or 0.0)
            if abs(qty - expected["qty"]) > 1e-6:
                add(
                    "FAIL",
                    dep_id,
                    "POSITION_QTY_MISMATCH",
                    f"{symbol} 持仓数量 {qty} != 按成交重建 {expected['qty']}",
                )
            if expected["qty"] > 1e-9 and abs(avg - expected["avg"]) > max(1e-4, abs(expected["avg"]) * 1e-5):
                add(
                    "FAIL",
                    dep_id,
                    "POSITION_AVG_MISMATCH",
                    f"{symbol} 成本价 {avg:.6f} != 按成交重建 {expected['avg']:.6f}",
                )
            if abs(realized - expected["realized"]) > 0.05:
                add(
                    "FAIL",
                    dep_id,
                    "POSITION_REALIZED_MISMATCH",
                    f"{symbol} 已实现盈亏 {realized:.4f} != 按成交重建 {expected['realized']:.4f}",
                )
        duplicate_sig = {sid: cnt for sid, cnt in seen_signals.items() if cnt > 1}
        if duplicate_sig:
            add(
                "WARN",
                dep_id,
                "MULTIPLE_FILLS_PER_SIGNAL",
                f"同一信号存在多笔成交（可能是分批/部分成交）：{duplicate_sig}",
            )

        for sig in sig_by_dep.get(dep_id, []):
            weight = float(sig["target_weight_pct"] or 0.0)
            if weight < -1e-9 or weight > 100.0 + 1e-9:
                add(
                    "FAIL",
                    dep_id,
                    "SIGNAL_WEIGHT_OUT_OF_RANGE",
                    f"信号 {sig['id']} 目标权重越界：{weight}",
                )
            construction = None
            try:
                construction = (json.loads(sig["detail_json"] or "{}") or {}).get("construction")
            except (TypeError, ValueError):
                construction = None
            if construction and not str(construction.get("model") or "").strip():
                add("FAIL", dep_id, "BAD_CONSTRUCTION", f"信号 {sig['id']} 的 construction 缺少模型版本")

            exec_status = str(sig.get("execution_status") or "").upper()
            if exec_status == "VIRTUAL_FILLED" and int(sig["id"]) not in filled_order_signal_ids:
                add(
                    "FAIL",
                    dep_id,
                    "SIGNAL_CLAIMS_FILL_WITHOUT_ORDER",
                    f"信号 {sig['id']} 声称已模拟成交，但找不到对应的 FILLED 订单",
                )
            if exec_status == "VIRTUAL_PENDING" and int(sig["id"]) not in pending_order_signal_ids:
                add(
                    "FAIL",
                    dep_id,
                    "SIGNAL_CLAIMS_PENDING_WITHOUT_ORDER",
                    f"信号 {sig['id']} 声称等待成交，但找不到对应的未成交订单",
                )

            opportunity = str(sig.get("opportunity_status") or "").upper()
            if opportunity in ("NEW", "ACTIVE") and str(sig.get("valid_until_date") or "") < _market_today(
                sig.get("market")
            ):
                add(
                    "WARN",
                    dep_id,
                    "SIGNAL_ACTIVE_PAST_VALIDITY",
                    f"信号 {sig['id']} 已过有效期 {sig.get('valid_until_date')} 仍为 {opportunity}（等待下一次 step 标记过期）",
                )

    fails = [c for c in checks if c["level"] == "FAIL"]
    warns = [c for c in checks if c["level"] == "WARN"]
    return {
        "ok": not fails,
        "deployments": len(deployments),
        "manual_accounts": manual_count,
        "fail_count": len(fails),
        "warn_count": len(warns),
        "checks": checks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deployment", type=int, default=None)
    parser.add_argument("--db-path", type=str, default=None, help="Optional standalone SQLite DB path to audit")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    result = verify(args.deployment, db_path=args.db_path)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    else:
        print(f"核对部署数：{result['deployments']}")
        if result.get("v2_accounts"):
            print(f"核对六表账本账户数：{result['v2_accounts']}")
        for item in result["checks"]:
            print(f"  [{item['level']}] #{item['deployment_id']} {item['code']}: {item['message']}")
        print(
            "\n结论：" + ("PASS" if result["ok"] else "FAIL")
            + f"（FAIL {result['fail_count']} / WARN {result['warn_count']}）"
        )
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
