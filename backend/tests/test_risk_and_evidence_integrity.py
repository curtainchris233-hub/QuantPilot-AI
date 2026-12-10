"""Regression tests for authoritative pre-trade sizing and sample-qualified evidence."""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace

from engine.deployments.deployment_runner import (
    _runtime_execution_config_matches_evidence,
)
from engine.risk_overlay import RiskOverlayConfig
from services.signal_ledger import compute_brier_calibration
from trading.brokers.base import OrderRequest
from trading.risk_guard import RiskGuard
from trading.shadow_engine import _compute_session_stats


def _policy() -> dict:
    return {
        "execution_mode": "READ_ONLY_PAPER",
        "require_stop_loss": True,
        "max_risk_per_trade_pct": 1.5,
        "max_position_pct": 20.0,
        "max_gross_exposure_pct": 95.0,
        "max_adv_pct": 2.0,
        "max_daily_loss_pct": 4.0,
        "halve_drawdown_pct": 5.0,
        "max_total_drawdown_pct": 10.0,
        "max_daily_orders": 15,
    }


def _risk_evaluation(limit_price: float, *, avg_daily_volume=None, require_liquidity_data=False):
    return RiskGuard.evaluate(
        order_req=OrderRequest(
            client_order_id=f"REF-PRICE-{limit_price}",
            symbol="AAPL",
            market="us_equity",
            side="BUY",
            order_type="LIMIT",
            quantity=10.0,
            reference_price=100.0,
            limit_price=limit_price,
            stop_loss_price=95.0,
            take_profit_price=120.0,
            currency="USD",
        ),
        account_broker="local_paper",
        account_environment="PAPER",
        account_access_mode="TRADE_ENABLED",
        policy=_policy(),
        current_equity=100_000.0,
        total_holdings_value=0.0,
        avg_daily_volume=avg_daily_volume,
        day_start_equity=100_000.0,
        peak_equity=100_000.0,
        require_liquidity_data=require_liquidity_data,
    )


def _check(result, rule: str):
    return next(item for item in result.checks if item.rule == rule)


def test_risk_guard_uses_authoritative_reference_price_instead_of_limit_price():
    low_limit = _risk_evaluation(1.0).to_dict()
    high_limit = _risk_evaluation(10_000.0).to_dict()

    low_sanity = next(c for c in low_limit["checks"] if c["rule"] == "order_sanity")
    high_sanity = next(c for c in high_limit["checks"] if c["rule"] == "order_sanity")
    low_position = next(c for c in low_limit["checks"] if c["rule"] == "max_position_pct")
    high_position = next(c for c in high_limit["checks"] if c["rule"] == "max_position_pct")

    assert low_sanity == high_sanity
    assert low_position == high_position
    assert "1,000.00" in low_sanity["detail"]
    assert "1.00%" in low_position["detail"]


def test_risk_guard_fails_closed_for_missing_opening_liquidity_and_allows_close():
    opening = _risk_evaluation(100.0, require_liquidity_data=True)
    assert opening.allowed is False
    assert _check(opening, "max_adv_pct").passed is False
    assert "无法验证流动性" in _check(opening, "max_adv_pct").detail

    closing = RiskGuard.evaluate(
        order_req=OrderRequest(
            client_order_id="CLOSE-WITHOUT-ADV",
            symbol="AAPL",
            market="us_equity",
            side="SELL",
            order_type="MARKET",
            quantity=10.0,
            reference_price=100.0,
            currency="USD",
        ),
        account_broker="local_paper",
        account_environment="PAPER",
        account_access_mode="TRADE_ENABLED",
        policy=_policy(),
        current_equity=100_000.0,
        existing_symbol_qty=10.0,
        existing_symbol_value=1_000.0,
        total_holdings_value=1_000.0,
        avg_daily_volume=None,
        day_start_equity=100_000.0,
        peak_equity=100_000.0,
        require_liquidity_data=True,
    )
    assert closing.is_closing_order is True
    assert not any(item.rule == "max_adv_pct" for item in closing.checks)


def test_shadow_win_rate_is_hidden_at_nine_and_graduation_opens_at_ten():
    session = SimpleNamespace(
        current_equity=110_000.0,
        initial_capital=100_000.0,
        created_at=datetime(2026, 12, 1),
        expected_return_pct=None,
        min_graduation_trades=5,
        status="RUNNING",
        max_drawdown_pct=0.0,
        max_allowed_dd_pct=10.0,
    )
    trades = [SimpleNamespace(pnl=100.0) for _ in range(9)]

    stats = _compute_session_stats(session, trades)

    assert stats["win_rate_pct"] is None
    assert stats["winning_trades"] == 9
    assert stats["effective_min_graduation_trades"] == 10
    assert stats["win_rate_sample_sufficient"] is False
    assert stats["min_win_rate_samples"] == 10
    assert stats["graduation_ready"] is False

    enough = _compute_session_stats(session, [*trades, SimpleNamespace(pnl=100.0)])
    assert enough["trade_count"] == 10
    assert enough["win_rate_pct"] == 100.0
    assert enough["win_rate_sample_sufficient"] is True
    assert enough["graduation_ready"] is True


def test_t1_win_rate_is_hidden_below_ten_resolved_trades():
    calibration = compute_brier_calibration(
        [
            {
                "p_pred": 0.7,
                "t1_stop_outcome": "WIN",
                "t1_stop_resolved_date": "2026-12-01",
                "trigger_date": "2026-11-28",
            }
        ]
    )

    assert calibration["t1_race_stats"]["wins"] == 1
    assert calibration["t1_race_stats"]["win_rate_pct"] is None
    assert calibration["t1_race_stats"]["win_rate_sample_sufficient"] is False
    assert calibration["t1_race_stats"]["min_win_rate_samples"] == 10


def test_live_runtime_must_match_every_result_changing_evidence_input():
    expected = {
        "kind": "dsl_cross_section",
        "interval": "1d",
        "initial_capital": 100_000.0,
        "max_single_weight": 0.1,
        "stop_loss_pct": 0.04,
        "realistic_costs": True,
        "cost_multiplier": 2.0,
        "warmup_bars": 30,
        "rebalance": "weekly",
        "top_n": 5,
        "weight_scheme": "equal",
        "risk_overlay": RiskOverlayConfig().to_dict(),
        "benchmark_symbol": "QQQ",
    }
    runtime = dict(expected)
    assert _runtime_execution_config_matches_evidence(expected, runtime) is True

    for key, bad_value in (
        ("max_single_weight", 0.35),
        ("stop_loss_pct", None),
        ("cost_multiplier", 1.0),
        ("top_n", 8),
        ("risk_overlay", RiskOverlayConfig(regime_cash_shield=True).to_dict()),
    ):
        mismatched = {**runtime, key: bad_value}
        assert (
            _runtime_execution_config_matches_evidence(expected, mismatched)
            is False
        ), key
