"""QP-038 truth defaults: missing state never becomes success or private access."""

from types import SimpleNamespace

from api.backtest import _safe_log_experiment
from models.trade import SimulatedOrder


def test_simulated_order_does_not_default_to_filled():
    assert SimulatedOrder.__table__.c.status.default.arg == "PENDING"


def test_experiment_logging_denies_missing_private_flag():
    request = SimpleNamespace(state=SimpleNamespace())
    assert _safe_log_experiment(request, name="should-not-run") is None
