"""QP-024: known-series risk contracts and missing-sample semantics."""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any, Dict, List

import numpy as np

from backtest.metrics import BacktestMetricsCalculator
from engine.autopilot import _compute_merged_portfolio_max_drawdown_pct
from services.fx_rates import decompose_fx_position_pnl
from trading.portfolio_diagnostics import compute_portfolio_diagnostics


def _bars(symbol: str, returns: np.ndarray, start_price: float = 100.0) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    price = start_price
    current = date(2026, 1, 2)
    for idx, daily_ret in enumerate(returns):
        if idx:
            current += timedelta(days=1)
            while current.weekday() >= 5:
                current += timedelta(days=1)
            price *= 1.0 + float(daily_ret)
        rows.append(
            {
                "date": current.isoformat(),
                "open": price,
                "high": price * 1.01,
                "low": price * 0.99,
                "close": price,
                "volume": 1_000_000,
            }
        )
    return rows


def _fx_snapshot() -> Dict[str, Any]:
    return {
        "rates_per_usd": {"USD": 1.0, "CNY": 7.25, "HKD": 7.78, "USDT": 1.0, "USDC": 1.0},
        "fx_quality": "LIVE",
        "sources": {"USD": "IDENTITY", "CNY": "test", "HKD": "test"},
        "as_of": "2026-12-05T00:00:00Z",
    }


def test_known_equity_curve_uses_initial_capital_as_peak_and_reconciles_costs():
    result = BacktestMetricsCalculator.calculate(
        [
            {"date": "2026-01-02", "equity": 90.0},
            {"date": "2026-01-03", "equity": 95.0},
            {"date": "2026-01-04", "equity": 85.0},
            {"date": "2026-01-05", "equity": 110.0},
            {"date": "2026-01-06", "equity": 99.0},
        ],
        [
            {
                "pnl": 10.0,
                "amount": 90.0,
                "commission": 5.0,
                "slippage": 2.0,
                "entry_date": "2026-01-02",
                "exit_date": "2026-01-03",
            }
        ],
        100.0,
        interval_label="1D",
        valuation_currency="USD",
    )

    assert result["total_return_pct"] == -1.0
    # Augmented series [100, 90, 95, 85, 110, 99] -> 100 to 85 = 15%.
    # Starting the first peak at 90 would understate it as 10.53%.
    assert result["max_drawdown_pct"] == 15.0
    assert result["drawdown_detail"]["peak_kind"] == "INITIAL_CAPITAL"
    assert result["drawdown_detail"]["peak_date"] is None
    assert result["drawdown_detail"]["trough_date"] == "2026-01-04"
    assert result["drawdown_detail"]["recovered_date"] == "2026-01-05"
    assert result["total_commission_paid"] == 5.0
    assert result["total_slippage_paid"] == 2.0
    assert result["total_fees_paid"] == 7.0
    assert result["cost_drag_pct"] == 7.0
    contract = result["risk_contract"]
    assert contract["scope"] == "STRATEGY_BACKTEST"
    assert contract["sample"] == {
        "status": "AVAILABLE",
        "status_label_zh": "可用",
        "start_date": "2026-01-02",
        "end_date": "2026-01-06",
        "valuation_observations": 5,
        "return_observations": 4,
    }
    assert contract["annualization"]["periods_per_year"] == 252
    assert contract["currency"]["code"] == "USD"
    assert contract["costs"]["total_fees_paid"] == 7.0
    assert contract["metrics"]["max_drawdown_pct"]["initial_capital_included"] is True
    assert contract["metrics"]["var_95_1d_pct"]["status"] == "INSUFFICIENT_SAMPLE"
    assert contract["metrics"]["var_95_1d_pct"]["minimum_samples"] == 60


def test_tail_risk_transitions_only_at_60_return_samples():
    base = 100.0
    values_59 = [base]
    for idx in range(59):
        values_59.append(values_59[-1] * (1.0 - 0.02 if idx in (3, 17, 41) else 1.001))
    short = BacktestMetricsCalculator.calculate(
        [{"date": f"2026-02-{(idx % 28) + 1:02d}", "equity": value} for idx, value in enumerate(values_59)],
        [],
        base,
    )
    assert short["var_95_1d_pct"] is None
    assert short["cvar_95_1d_pct"] is None
    assert short["risk_contract"]["metrics"]["var_95_1d_pct"]["status"] == "INSUFFICIENT_SAMPLE"
    assert short["risk_contract"]["metrics"]["var_95_1d_pct"]["sample_count"] == 59

    values_60 = values_59 + [values_59[-1] * 0.97]
    enough = BacktestMetricsCalculator.calculate(
        [{"date": f"2026-03-{(idx % 28) + 1:02d}", "equity": value} for idx, value in enumerate(values_60)],
        [],
        base,
    )
    assert enough["risk_contract"]["metrics"]["var_95_1d_pct"]["status"] == "AVAILABLE"
    assert enough["risk_contract"]["metrics"]["var_95_1d_pct"]["sample_count"] == 60
    assert enough["var_95_1d_pct"] is not None
    assert enough["cvar_95_1d_pct"] is not None
    assert enough["cvar_95_1d_pct"] >= enough["var_95_1d_pct"] >= 0.0


def test_non_daily_interval_is_explicit_in_contract():
    weekly = BacktestMetricsCalculator.calculate(
        [
            {"date": "2026-01-02", "equity": 100.0},
            {"date": "2026-01-09", "equity": 101.0},
            {"date": "2026-01-16", "equity": 102.0},
        ],
        [],
        100.0,
        periods_per_year=52,
        interval_label="1W",
    )
    assert weekly["risk_contract"]["interval_label"] == "1W"
    assert weekly["risk_contract"]["annualization"]["return_frequency"] == "1W"
    assert weekly["risk_contract"]["annualization"]["periods_per_year"] == 52


def test_empty_backtest_returns_nulls_and_no_low_risk_conclusion():
    result = BacktestMetricsCalculator.calculate([], [], 100_000.0)
    for field in (
        "final_equity",
        "total_return_pct",
        "annualized_return_pct",
        "max_drawdown_pct",
        "annualized_volatility_pct",
        "var_95_1d_pct",
        "cvar_95_1d_pct",
        "sharpe_ratio",
    ):
        assert result[field] is None
    assert result["risk_contract"]["sample"]["status"] == "NO_SAMPLE"
    assert result["risk_contract"]["metrics"]["max_drawdown_pct"]["status"] == "NO_SAMPLE"
    assert result["risk_contract"]["metrics"]["var_95_1d_pct"]["status"] == "NO_SAMPLE"
    assert "不得解释为 0 回撤或低风险" in result["risk_contract"]["notes_zh"][0]


def test_fx_conversion_known_values_are_additive():
    split = decompose_fx_position_pnl(
        quantity=10.0,
        entry_price=100.0,
        current_price=110.0,
        native_currency="USD",
        base_currency="CNY",
        spot_rates_per_usd={"USD": 1.0, "CNY": 7.25, "HKD": 7.78, "USDT": 1.0, "USDC": 1.0},
        entry_rates_per_usd={"USD": 1.0, "CNY": 7.10, "HKD": 7.80, "USDT": 1.0, "USDC": 1.0},
    )
    assert split["total_pnl_base"] == 875.0
    assert split["asset_alpha_pnl_base"] == 725.0
    assert split["fx_translation_pnl_base"] == 150.0
    assert round(split["asset_alpha_pnl_base"] + split["fx_translation_pnl_base"], 2) == split["total_pnl_base"]


def test_portfolio_contract_exposes_methods_and_insufficient_tail_state():
    rng = np.random.default_rng(24)
    returns = rng.normal(0.0005, 0.01, 65)
    bars = {
        "AAA": _bars("AAA", returns),
        "BBB": _bars("BBB", returns * 0.6 + rng.normal(0.0, 0.006, 65)),
        "SPY": _bars("SPY", returns * 0.8),
    }
    available = compute_portfolio_diagnostics(
        base_currency="CNY",
        custom_items=[
            {"symbol": "AAA", "weight_pct": 60},
            {"symbol": "BBB", "weight_pct": 40},
        ],
        bars_override=bars,
        fx_snapshot_override=_fx_snapshot(),
    )
    assert available["available"] is True
    contract = available["risk_contract"]
    assert contract["scope"] == "PORTFOLIO_DIAGNOSTICS"
    assert contract["sample"]["status"] == "AVAILABLE"
    assert contract["sample"]["return_observations"] == 64
    assert contract["annualization"]["periods_per_year"] == 252
    assert contract["currency"]["display_currency"] == "CNY"
    assert contract["currency"]["fx_conversion_applied"] is True
    assert contract["costs"]["included_in_returns"] is False
    assert contract["metrics"]["max_drawdown_pct"]["status"] == "NOT_APPLICABLE"
    assert contract["metrics"]["var_95_1d_pct"]["status"] == "AVAILABLE"
    assert available["summary"]["tail_risk_status"] == "AVAILABLE"
    assert available["summary"]["var_95_1d_pct"] is not None
    assert available["summary"]["cvar_95_1d_pct"] is not None
    assert available["multi_fx_totals"]["CNY"]["cvar_95_1d_amount"] is not None

    short_returns = returns[:30]
    short_bars = {
        "AAA": _bars("AAA", short_returns),
        "BBB": _bars("BBB", short_returns * 0.8),
        "SPY": _bars("SPY", short_returns),
    }
    insufficient = compute_portfolio_diagnostics(
        base_currency="CNY",
        custom_items=[
            {"symbol": "AAA", "weight_pct": 60},
            {"symbol": "BBB", "weight_pct": 40},
        ],
        bars_override=short_bars,
        fx_snapshot_override=_fx_snapshot(),
    )
    assert insufficient["available"] is True
    assert insufficient["summary"]["tail_risk_status"] == "INSUFFICIENT_SAMPLE"
    assert insufficient["summary"]["var_95_1d_pct"] is None
    assert insufficient["summary"]["cvar_95_1d_pct"] is None
    assert insufficient["multi_fx_totals"]["CNY"]["cvar_95_1d_amount"] is None
    assert insufficient["risk_contract"]["metrics"]["cvar_95_1d_pct"]["status"] == "INSUFFICIENT_SAMPLE"

    empty = compute_portfolio_diagnostics(
        base_currency="CNY",
        custom_items=[
            {"symbol": "AAA", "weight_pct": 60},
            {"symbol": "BBB", "weight_pct": 40},
        ],
        bars_override={"AAA": [], "BBB": [], "SPY": []},
        fx_snapshot_override=_fx_snapshot(),
    )
    assert empty["available"] is False
    assert empty["risk_contract"]["sample"]["status"] == "NO_SAMPLE"
    assert "cvar_95_1d_pct" not in empty


class _FakeQuery:
    def __init__(self, values: List[Any]):
        self._values = values

    def filter(self, *args: Any, **kwargs: Any):
        return self

    def order_by(self, *args: Any, **kwargs: Any):
        return self

    def all(self):
        return self._values


class _FakeDB:
    def __init__(self, values: List[Any]):
        self._values = values

    def query(self, *args: Any, **kwargs: Any):
        return _FakeQuery(self._values)


class _FakeDeployment:
    def __init__(self, dep_id: int):
        self.id = dep_id
        self.initial_capital = 50_000.0
        self.universe_ref = "pool:US"
        self.benchmark_symbol = "QQQ"


class _FakeValuation:
    def __init__(self, dep_id: int, bar_date: str, equity: float):
        self.deployment_id = dep_id
        self.bar_date = bar_date
        self.equity = equity


def test_homepage_and_paper_merge_use_same_initial_capital_drawdown_basis():
    deps = [_FakeDeployment(1), _FakeDeployment(2)]
    vals = [
        _FakeValuation(1, "2026-01-01", 45_000.0),
        _FakeValuation(2, "2026-01-01", 50_000.0),
        _FakeValuation(1, "2026-01-02", 47_000.0),
        _FakeValuation(2, "2026-01-02", 45_000.0),
        _FakeValuation(1, "2026-01-03", 52_000.0),
        _FakeValuation(2, "2026-01-03", 48_000.0),
    ]
    backend_dd = _compute_merged_portfolio_max_drawdown_pct(
        _FakeDB(vals),
        deps,
        {"USD_TO_USD": 1.0},
    )
    # Combined curve: 100,000 -> 95,000 -> 92,000 -> 100,000 = 8%.
    assert backend_dd == 8.0
    frontend_equivalent = [95_000.0, 92_000.0, 100_000.0]
    peak = 100_000.0
    frontend_dd = 0.0
    for value in frontend_equivalent:
        peak = max(peak, value)
        frontend_dd = min(frontend_dd, (value / peak - 1.0) * 100.0)
    assert math.isclose(round(abs(frontend_dd), 2), backend_dd, abs_tol=1e-9)
