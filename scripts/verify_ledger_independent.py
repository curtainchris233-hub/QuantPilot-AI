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

用法：
    python3 scripts/verify_ledger_independent.py            # 全量检查
    python3 scripts/verify_ledger_independent.py --json     # 机器可读
    python3 scripts/verify_ledger_independent.py --deployment 3

退出码：0 = 全部通过（允许 WARN）；1 = 有 FAIL。
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1] / "backend"))

import database  # noqa: E402
from sqlalchemy import text  # noqa: E402

ABS_TOL = 0.05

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


def _rows(sql: str, params: Dict[str, Any] | None = None) -> List[Dict[str, Any]]:
    with database.engine.connect() as conn:
        result = conn.execute(text(sql), params or {})
        keys = list(result.keys())
        return [dict(zip(keys, row)) for row in result.fetchall()]


def _close(a: Any, b: Any, *, abs_tol: float = ABS_TOL, rel_tol: float = 1e-4) -> bool:
    try:
        left, right = float(a), float(b)
    except (TypeError, ValueError):
        return False
    if not (math.isfinite(left) and math.isfinite(right)):
        return False
    return abs(left - right) <= max(abs_tol, abs(right) * rel_tol)


def reconstruct_positions(
    orders: List[Dict[str, Any]],
) -> tuple[Dict[str, Dict[str, float]], List[Dict[str, Any]]]:
    """按成交逐笔重建持仓：数量、含费成本、已实现盈亏。不调用引擎代码。

    返回 `(positions, oversells)`；卖出数量大于当时持仓会记入 oversells，
    由调用方报告为 FAIL（引擎会把数量夹到 0，但账户语义上不允许超卖）。
    """
    filled = [order for order in orders if str(order["status"]).upper() == "FILLED"]
    filled.sort(key=lambda order: (str(order.get("filled_bar_date") or order.get("signal_bar_date") or ""), int(order["id"])))
    positions: Dict[str, Dict[str, float]] = {}
    oversells: List[Dict[str, Any]] = []
    for order in filled:
        symbol = str(order["symbol"])
        state = positions.setdefault(symbol, {"qty": 0.0, "avg": 0.0, "realized": 0.0})
        qty = float(order["filled_qty"] or 0.0)
        price = float(order["fill_price"] or 0.0)
        notional = float(order["notional"] or 0.0)
        fee = float(order["fee"] or 0.0)
        side = str(order["side"]).upper()
        if side == "BUY":
            total_qty = state["qty"] + qty
            if total_qty > 1e-12:
                # 买入费用计入成本（与引擎一致）
                state["avg"] = (state["qty"] * state["avg"] + notional + fee) / total_qty
            state["qty"] = total_qty
        elif side == "SELL":
            if qty > state["qty"] + 1e-6:
                oversells.append(
                    {
                        "symbol": symbol,
                        "order_id": int(order["id"]),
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
    """逐笔检查成交价格、滑点与费用是否自洽（不依赖市场费率常数）。"""
    findings: List[Dict[str, str]] = []
    side = str(order["side"]).upper()
    qty = float(order["filled_qty"] or 0.0)
    price = float(order["fill_price"] or 0.0)
    raw = float(order["raw_open_price"] or 0.0)
    ref = float(order["reference_close_price"] or 0.0)
    notional = float(order["notional"] or 0.0)
    fee = float(order["fee"] or 0.0)
    slip_bps = order.get("slippage_bps")
    gap_bps = order.get("gap_plus_slip_bps")
    slip_cost = order.get("slippage_cost")

    if raw > 0 and price > 0:
        if side == "BUY" and price < raw - 1e-9:
            findings.append(
                {"code": "SLIPPAGE_DIRECTION", "message": f"买单成交价 {price} 低于原始开盘价 {raw}"}
            )
        if side == "SELL" and price > raw + 1e-9:
            findings.append(
                {"code": "SLIPPAGE_DIRECTION", "message": f"卖单成交价 {price} 高于原始开盘价 {raw}"}
            )
        expected_slip = abs(price - raw) / raw * 10000.0
        if slip_bps is not None and abs(float(slip_bps) - expected_slip) > 0.05:
            findings.append(
                {
                    "code": "SLIPPAGE_BPS_MISMATCH",
                    "message": f"记录滑点 {slip_bps} bps 与成交价推算 {expected_slip:.2f} bps 不一致",
                }
            )
        if slip_cost is not None and abs(float(slip_cost) - abs(price - raw) * qty) > 0.05:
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
        if gap_bps is not None and abs(float(gap_bps) - expected_gap) > 0.05:
            findings.append(
                {
                    "code": "GAP_BPS_MISMATCH",
                    "message": f"记录含跳空成本 {gap_bps} bps 与推算 {expected_gap:.2f} bps 不一致",
                }
            )

    if realistic_costs and notional > 0:
        if fee <= 0:
            findings.append(
                {"code": "ZERO_FEE_ON_REALISTIC", "message": f"名义额 {notional:.2f} 却记录 0 费用"}
            )
        elif fee / notional > 0.03:
            findings.append(
                {
                    "code": "FEE_OUT_OF_RANGE",
                    "message": f"费用率 {fee / notional * 10000:.2f} bps 超过 300 bps",
                }
            )
    return findings


def verify(deployment_id: int | None = None) -> Dict[str, Any]:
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

    deployments = _rows("SELECT * FROM engine_deployments ORDER BY id")
    if deployment_id is not None:
        deployments = [d for d in deployments if int(d["id"]) == int(deployment_id)]
    if not deployments:
        add("FAIL", deployment_id, "NO_DEPLOYMENTS", "没有找到可核对的部署账户")
        return {"ok": False, "checks": checks, "deployments": 0}

    positions = _rows("SELECT * FROM engine_virtual_positions ORDER BY deployment_id, symbol")
    orders = _rows("SELECT * FROM engine_virtual_orders ORDER BY deployment_id, id")
    signals = _rows(
        "SELECT id, deployment_id, symbol, market, bar_date, classification, action, target_weight_pct, "
        "opportunity_status, execution_status, valid_until_date, detail_json "
        "FROM engine_formal_signals ORDER BY deployment_id, id"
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

        if not _close(cash, expected_cash, abs_tol=max(1.0, init_cap * 1e-4), rel_tol=1e-6):
            add(
                "FAIL",
                dep_id,
                "CASH_RECONCILIATION_FAILED",
                f"记录现金 {cash:.4f} != 按成交重算 {expected_cash:.4f}（{filled} 笔成交）",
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
        "fail_count": len(fails),
        "warn_count": len(warns),
        "checks": checks,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--deployment", type=int, default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    result = verify(args.deployment)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    else:
        print(f"核对部署数：{result['deployments']}")
        for item in result["checks"]:
            print(f"  [{item['level']}] #{item['deployment_id']} {item['code']}: {item['message']}")
        print(
            "\n结论：" + ("PASS" if result["ok"] else "FAIL")
            + f"（FAIL {result['fail_count']} / WARN {result['warn_count']}）"
        )
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
