"""RC-06 Portfolio Constraint Parity Regression Suite (QuantPilot 2.0 Phase 0 · V-07).

Verifies that `engine.portfolio_backtester` and `engine.deployments.deployment_runner`
consume the exact same `quant_core.portfolio.PortfolioSpec` constraint chain as
`build_target_from_weights` — respecting `cash_buffer`, `max_turnover`,
`min_trade_threshold`, and `board_lot` end-to-end — and that `_deployment_risk_policy`
never silently loosens global `RiskPolicy` upper caps.
"""

from __future__ import annotations

import json
import math
from datetime import date, timedelta
from typing import Any, Dict, List

import pytest

import database
from config import sqlite_url_for_path
from engine.portfolio_backtester import (
    _apply_portfolio_constraints,
    prepare_portfolio_data,
    run_portfolio_backtest,
)
from quant_core.portfolio import PortfolioSpec, build_target_from_weights


def _make_daily_bars(
    closes: List[float],
    *,
    start: date = date(2025, 1, 2),
    volume: float = 5_000_000.0,
) -> List[Dict[str, Any]]:
    bars: List[Dict[str, Any]] = []
    d = start
    prev = closes[0]
    for close in closes:
        while d.weekday() >= 5:
            d += timedelta(days=1)
        open_px = prev
        high_px = max(open_px, close) * 1.005
        low_px = min(open_px, close) * 0.995
        bars.append(
            {
                "date": d.isoformat(),
                "open": round(open_px, 4),
                "high": round(high_px, 4),
                "low": round(low_px, 4),
                "close": round(close, 4),
                "volume": volume,
                "is_closed": True,
            }
        )
        prev = close
        d += timedelta(days=1)
    return bars


def _equal_dsl(top_n: int = 2, rebalance: str = "weekly") -> str:
    return json.dumps(
        {
            "name_zh": "RC-06 约束一致性测试策略",
            "filter": "close > 0",
            "order_by": "ret_20d",
            "order_dir": "desc",
            "top_n": top_n,
            "rebalance": rebalance,
            "weight_scheme": "equal",
        }
    )


def test_apply_portfolio_constraints_exact_parity_with_target_chain():
    """`_apply_portfolio_constraints` with full `PortfolioSpec` matches `build_target_from_weights` bit-for-bit."""
    raw = {"NVDA": 0.45, "AAPL": 0.35, "MSFT": 0.20}
    current = {"NVDA": 0.43, "AAPL": 0.10, "AMZN": 0.25}
    prices = {"NVDA": 140.0, "AAPL": 220.0, "MSFT": 410.0, "AMZN": 195.0}
    spec = PortfolioSpec(
        max_symbol_weight=0.35,
        max_gross_exposure=0.90,
        cash_buffer=0.20,
        min_notional=1_000.0,
        min_trade_threshold=0.05,
        max_turnover=0.25,
        allow_short=False,
        lot_size=100.0,
        qty_step=100.0,
        min_qty=100.0,
        equity=200_000.0,
        prices=prices,
    )

    canonical = build_target_from_weights("2026-12-08", raw, spec=spec, current_weights=current)
    runtime = _apply_portfolio_constraints(
        "2026-12-08",
        raw,
        spec.max_symbol_weight,
        portfolio_spec=spec,
        current_weights=current,
    )

    assert runtime == canonical.weight_map
    assert sum(runtime.values()) <= 0.80 + 1e-9  # cash_buffer=0.20 enforced
    for sym, weight in runtime.items():
        assert weight <= 0.35 + 1e-9
        shares = weight * 200_000.0 / prices[sym]
        assert abs(shares / 100.0 - round(shares / 100.0)) < 1e-6  # board_lot=100 enforced


def test_backtester_respects_cash_buffer_throughout_run():
    """PortfolioBacktester keeps cash >= cash_buffer * equity when `cash_buffer` is configured."""
    n = 90
    bars_map = {
        "NVDA": _make_daily_bars([100.0 * (1.003 ** i) for i in range(n)]),
        "AAPL": _make_daily_bars([120.0 * (1.002 ** i) for i in range(n)]),
        "MSFT": _make_daily_bars([150.0 * (1.0015 ** i) for i in range(n)]),
    }
    prepared = prepare_portfolio_data(bars_map, benchmark_symbol="NVDA", closed_bars_only=False)

    res = run_portfolio_backtest(
        kind="dsl_cross_section",
        source_code=_equal_dsl(top_n=3, rebalance="weekly"),
        prepared=prepared,
        initial_capital=100_000.0,
        max_single_weight=0.40,
        cash_buffer=0.25,
        warmup_bars=25,
    )
    assert res["portfolio_constraints"]["cash_buffer"] == pytest.approx(0.25)
    assert res["metrics"]["trade_count"] > 0

    # Every rebalance day must preserve >= 25% cash (allowing minor open-to-close mark movement <= 1.5%)
    for reb in res["rebalance_history"]:
        assert reb["cash_weight_pct"] >= 24.5, f"Cash buffer breached on {reb['date']}: {reb}"
    # Average / post-rebalance equity curve cash must stay well above 20%
    min_cash_pct = min(pt["cash_pct"] for pt in res["equity_curve"])
    assert min_cash_pct >= 22.0, f"Unexpectedly low cash_pct={min_cash_pct} with cash_buffer=0.25"


def test_backtester_respects_max_turnover_constraint():
    """Tight `max_turnover` strictly caps per-rebalance turnover vs unconstrained rotation."""
    n = 110
    # Alternating leaders so the DSL wants to rotate 100% between {A, B} and {C, D}
    bars_map = {
        "AAA": _make_daily_bars([100.0 * (1.006 ** i if (i // 18) % 2 == 0 else 0.994 ** (i % 18)) for i in range(n)]),
        "BBB": _make_daily_bars([110.0 * (1.005 ** i if (i // 18) % 2 == 0 else 0.995 ** (i % 18)) for i in range(n)]),
        "CCC": _make_daily_bars([90.0 * (0.995 ** (i % 18) if (i // 18) % 2 == 0 else 1.007 ** i) for i in range(n)]),
        "DDD": _make_daily_bars([95.0 * (0.996 ** (i % 18) if (i // 18) % 2 == 0 else 1.006 ** i) for i in range(n)]),
    }
    prepared = prepare_portfolio_data(bars_map, benchmark_symbol="AAA", closed_bars_only=False)

    unconstrained = run_portfolio_backtest(
        kind="dsl_cross_section",
        source_code=_equal_dsl(top_n=2, rebalance="weekly"),
        prepared=prepared,
        initial_capital=100_000.0,
        max_single_weight=0.50,
        warmup_bars=25,
    )
    capped = run_portfolio_backtest(
        kind="dsl_cross_section",
        source_code=_equal_dsl(top_n=2, rebalance="weekly"),
        prepared=prepared,
        initial_capital=100_000.0,
        max_single_weight=0.50,
        max_turnover=0.15,
        warmup_bars=25,
    )

    assert capped["portfolio_constraints"]["max_turnover"] == pytest.approx(0.15)
    assert capped["metrics"]["annual_turnover_pct"] < unconstrained["metrics"]["annual_turnover_pct"]
    # `rebalance_history[*]["turnover_pct"]` logs two-way notional / equity * 100 (so one-way <= 15% => two-way <= ~30%)
    for reb in capped["rebalance_history"]:
        assert reb["turnover_pct"] <= 33.0, f"max_turnover=0.15 breached on {reb['date']}: {reb}"


def test_backtester_respects_min_trade_threshold():
    """High `min_trade_threshold` suppresses small weight-drift rebalances."""
    n = 95
    # Two steadily rising stocks that stay top-2; small relative drift triggers trims only if threshold is tiny
    bars_map = {
        "NVDA": _make_daily_bars([100.0 * (1.003 + 0.002 * math.sin(i / 5.0)) ** 1 for i in range(n)]),
        "AAPL": _make_daily_bars([100.0 * (1.002 + 0.002 * math.cos(i / 5.0)) ** 1 for i in range(n)]),
    }
    # Cumulative prices so trends are strictly smooth
    nvda_c = [100.0]
    aapl_c = [100.0]
    for i in range(1, n):
        nvda_c.append(nvda_c[-1] * (1.0025 + 0.002 * math.sin(i / 4.0)))
        aapl_c.append(aapl_c[-1] * (1.0025 + 0.002 * math.cos(i / 4.0)))
    bars_map = {
        "NVDA": _make_daily_bars(nvda_c),
        "AAPL": _make_daily_bars(aapl_c),
    }
    prepared = prepare_portfolio_data(bars_map, benchmark_symbol="NVDA", closed_bars_only=False)

    tight = run_portfolio_backtest(
        kind="dsl_cross_section",
        source_code=_equal_dsl(top_n=2, rebalance="daily"),
        prepared=prepared,
        initial_capital=100_000.0,
        max_single_weight=0.50,
        min_trade_threshold=0.002,
        warmup_bars=25,
    )
    wide = run_portfolio_backtest(
        kind="dsl_cross_section",
        source_code=_equal_dsl(top_n=2, rebalance="daily"),
        prepared=prepared,
        initial_capital=100_000.0,
        max_single_weight=0.50,
        min_trade_threshold=0.20,
        warmup_bars=25,
    )

    assert wide["portfolio_constraints"]["min_trade_threshold"] == pytest.approx(0.20)
    assert wide["metrics"]["trade_count"] >= 2  # initial entry still executes (0 -> 0.50 >= 0.20)
    assert wide["metrics"]["trade_count"] < tight["metrics"]["trade_count"]


def test_backtester_respects_board_lot_constraint():
    """Configured `board_lot=100` (and A-share native 100-share lot) forces every buy fill to a 100-share multiple."""
    n = 80
    bars_map = {
        "NVDA": _make_daily_bars([123.45 * (1.002 ** i) for i in range(n)]),
        "AMD": _make_daily_bars([87.65 * (1.0018 ** i) for i in range(n)]),
    }
    prepared = prepare_portfolio_data(bars_map, benchmark_symbol="NVDA", closed_bars_only=False)

    spec = PortfolioSpec(
        max_symbol_weight=0.45,
        cash_buffer=0.10,
        lot_size=100.0,
        qty_step=100.0,
        min_qty=100.0,
    )
    res = run_portfolio_backtest(
        kind="dsl_cross_section",
        source_code=_equal_dsl(top_n=2, rebalance="weekly"),
        prepared=prepared,
        initial_capital=250_000.0,
        portfolio_spec=spec,
        warmup_bars=25,
    )
    assert res["portfolio_constraints"]["lot_size"] == pytest.approx(100.0)
    buys = [tr for tr in res["trades"] if tr["side"] == "BUY"]
    assert len(buys) >= 2
    for tr in buys:
        qty = float(tr["qty"])
        assert qty >= 100.0
        assert abs(qty % 100.0) < 1e-6, f"Non-board-lot BUY quantity executed: {tr}"


def test_deployment_risk_policy_never_loosens_global_risk_caps(tmp_path):
    """V-07: `_deployment_risk_policy` must preserve global `RiskPolicy` upper caps without silent override."""
    from engine.deployments.deployment_runner import _deployment_risk_policy
    from models.trading import RiskPolicy

    orig_url = str(database.engine.url)
    database.rebind_database_engine(sqlite_url_for_path(tmp_path / "rc06_risk_policy.db"))
    database.init_db()
    try:
        db = database.SessionLocal()
        try:
            row = db.query(RiskPolicy).first()
            if row is None:
                row = RiskPolicy(max_position_pct=15.0, max_gross_exposure_pct=80.0)
                db.add(row)
            else:
                row.max_position_pct = 15.0
                row.max_gross_exposure_pct = 80.0
            db.commit()

            # Regular symbol: must NOT loosen 15% -> 40% or 80% -> 100%
            pol = _deployment_risk_policy(db, symbol="NVDA", cash_parking_symbol="QQQ")
            assert pol["max_position_pct"] == pytest.approx(15.0)
            assert pol["max_gross_exposure_pct"] == pytest.approx(80.0)

            # Even cash_parking_symbol must NOT silently override global caps to 100%
            pol_park = _deployment_risk_policy(db, symbol="QQQ", cash_parking_symbol="QQQ")
            assert pol_park["max_position_pct"] == pytest.approx(15.0)
            assert pol_park["max_gross_exposure_pct"] == pytest.approx(80.0)
        finally:
            db.close()
    finally:
        database.rebind_database_engine(orig_url)
