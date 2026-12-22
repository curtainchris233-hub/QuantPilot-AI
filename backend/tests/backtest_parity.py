"""Compare two local backtest runs independently of the production engine.

Compares full execution paths (signal/order timestamps, actions, exit reasons, fills,
commissions, slippage, cash, equity curve, integer/state exact equality, and bounded
floating-point tolerances) — never relying solely on final aggregate return.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Mapping, Optional, Sequence

from jobs.runner import compute_canonical_result_sha256


def _to_float_or_none(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _compare_float(a: Any, b: Any, tol: float) -> tuple[bool, float]:
    fa = _to_float_or_none(a)
    fb = _to_float_or_none(b)
    if fa is None and fb is None:
        return True, 0.0
    if fa is None or fb is None:
        return False, float("inf")
    diff = abs(fa - fb)
    return diff <= tol, diff


def compare_backtest_paths(
    local_result: Mapping[str, Any],
    replay_result: Mapping[str, Any],
    *,
    float_abs_tol: float = 1e-6,
    currency_abs_tol: float = 1e-2,
    price_abs_tol: float = 1e-4,
) -> Dict[str, Any]:
    """Compare full trade-by-trade & equity-curve paths between two local executions."""
    mismatches: List[Dict[str, Any]] = []
    max_float_delta = 0.0

    def _track_delta(delta: float) -> None:
        nonlocal max_float_delta
        if math.isfinite(delta) and delta > max_float_delta:
            max_float_delta = delta

    local_sha = compute_canonical_result_sha256("backtest", local_result)
    replay_sha = compute_canonical_result_sha256("backtest", replay_result)

    # 1. Execution rules exact string/bool/int parity
    loc_rules = local_result.get("execution_rules") or {}
    replay_rules = replay_result.get("execution_rules") or {}
    for key in ("fill_mode", "market", "currency", "t_plus_one", "realistic_costs", "interval", "blocked_fills_count"):
        if loc_rules.get(key) != replay_rules.get(key):
            mismatches.append(
                {
                    "scope": "execution_rules",
                    "field": key,
                    "local": loc_rules.get(key),
                    "replay": replay_rules.get(key),
                }
            )

    # 2. Trade-by-trade path parity (timestamps, actions, exit reasons, fills, fees, slippage, cash)
    loc_trades: Sequence[Mapping[str, Any]] = local_result.get("trades") or []
    replay_trades: Sequence[Mapping[str, Any]] = replay_result.get("trades") or []
    if len(loc_trades) != len(replay_trades):
        mismatches.append(
            {
                "scope": "trades",
                "field": "count",
                "local": len(loc_trades),
                "replay": len(replay_trades),
            }
        )
    else:
        for idx, (lt, ct) in enumerate(zip(loc_trades, replay_trades)):
            for exact_field in ("symbol", "round_trip_id", "action", "exit_reason", "date", "entry_date", "exit_date"):
                if lt.get(exact_field) != ct.get(exact_field):
                    mismatches.append(
                        {
                            "scope": "trade",
                            "index": idx,
                            "field": exact_field,
                            "local": lt.get(exact_field),
                            "replay": ct.get(exact_field),
                        }
                    )
            for num_field, tol in (
                ("shares", float_abs_tol),
                ("price", price_abs_tol),
                ("entry_price", price_abs_tol),
                ("exit_price", price_abs_tol),
                ("amount", currency_abs_tol),
                ("commission", currency_abs_tol),
                ("slippage", currency_abs_tol),
                ("pnl", currency_abs_tol),
                ("pnl_pct", 1e-2),
                ("cash_after", currency_abs_tol),
            ):
                ok, delta = _compare_float(lt.get(num_field), ct.get(num_field), tol)
                _track_delta(delta)
                if not ok:
                    mismatches.append(
                        {
                            "scope": "trade",
                            "index": idx,
                            "field": num_field,
                            "local": lt.get(num_field),
                            "replay": ct.get(num_field),
                            "delta": delta if math.isfinite(delta) else None,
                        }
                    )

    # 3. Equity curve path parity (every bar timestamp, equity, cash, position_value, drawdown)
    loc_eq: Sequence[Mapping[str, Any]] = local_result.get("equity_curve") or []
    replay_eq: Sequence[Mapping[str, Any]] = replay_result.get("equity_curve") or []
    if len(loc_eq) != len(replay_eq):
        mismatches.append(
            {
                "scope": "equity_curve",
                "field": "count",
                "local": len(loc_eq),
                "replay": len(replay_eq),
            }
        )
    else:
        for idx, (le, ce) in enumerate(zip(loc_eq, replay_eq)):
            if le.get("date") != ce.get("date"):
                mismatches.append(
                    {
                        "scope": "equity_curve",
                        "index": idx,
                        "field": "date",
                        "local": le.get("date"),
                        "replay": ce.get("date"),
                    }
                )
            for num_field, tol in (
                ("equity", currency_abs_tol),
                ("cash", currency_abs_tol),
                ("position_value", currency_abs_tol),
                ("drawdown_pct", 1e-2),
            ):
                ok, delta = _compare_float(le.get(num_field), ce.get(num_field), tol)
                _track_delta(delta)
                if not ok:
                    mismatches.append(
                        {
                            "scope": "equity_curve",
                            "index": idx,
                            "field": num_field,
                            "local": le.get(num_field),
                            "replay": ce.get(num_field),
                            "delta": delta if math.isfinite(delta) else None,
                        }
                    )

    # 4. Aggregate metrics parity
    loc_m = local_result.get("metrics") or {}
    replay_m = replay_result.get("metrics") or {}
    for int_field in ("trade_count", "blocked_fills_count"):
        if loc_m.get(int_field) != replay_m.get(int_field):
            mismatches.append(
                {
                    "scope": "metrics",
                    "field": int_field,
                    "local": loc_m.get(int_field),
                    "replay": replay_m.get(int_field),
                }
            )
    for num_field in ("total_return_pct", "max_drawdown_pct", "sharpe_ratio", "win_rate_pct"):
        ok, delta = _compare_float(loc_m.get(num_field), replay_m.get(num_field), max(float_abs_tol, 1e-4))
        _track_delta(delta)
        if not ok:
            mismatches.append(
                {
                    "scope": "metrics",
                    "field": num_field,
                    "local": loc_m.get(num_field),
                    "replay": replay_m.get(num_field),
                    "delta": delta if math.isfinite(delta) else None,
                }
            )

    return {
        "matched": len(mismatches) == 0,
        "exact_hash_match": local_sha == replay_sha,
        "local_result_sha256": local_sha,
        "replay_result_sha256": replay_sha,
        "trade_count_local": len(loc_trades),
        "trade_count_replay": len(replay_trades),
        "equity_points_local": len(loc_eq),
        "equity_points_replay": len(replay_eq),
        "mismatch_count": len(mismatches),
        "mismatches": mismatches[:50],
        "max_float_delta": round(max_float_delta, 8),
        "tolerances": {
            "float_abs_tol": float_abs_tol,
            "price_abs_tol": price_abs_tol,
            "currency_abs_tol": currency_abs_tol,
        },
    }
