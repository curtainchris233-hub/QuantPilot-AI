"""Boundary tests for the shared 10-sample public-statistics policy."""

from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace

from engine.contracts import ParamSpec
from engine.signals import signal_optimizer
from engine.signals.signal_backtester import summarize_signal_events


def _events(count: int):
    return [
        {
            "symbol": f"S{i:02d}",
            "signal_date": f"2026-01-{i + 1:02d}",
            "returns": {"10d": 1.0},
            "mfe_10d_pct": None,
            "mae_10d_pct": None,
        }
        for i in range(count)
    ]


def _horizon_summary(samples: int, *, win_rate: float = 60.0, avg_return: float = 1.0):
    return {
        "sample_count": samples,
        "win_rate_pct": win_rate,
        "win_rate_sample_sufficient": samples >= 10,
        "min_win_rate_samples": 10,
        "avg_return_pct": avg_return,
        "median_return_pct": avg_return,
        "profit_factor": 1.5,
    }


def _split_summary(samples: int, *, avg_return: float):
    return {"horizons": {"10d": _horizon_summary(samples, avg_return=avg_return)}}


def _bars(count: int = 80):
    start = date(2026, 1, 1)
    return [
        {
            "date": (start + timedelta(days=i)).isoformat(),
            "open": 100.0,
            "high": 101.0,
            "low": 99.0,
            "close": 100.0,
            "volume": 1000.0,
        }
        for i in range(count)
    ]


def test_signal_horizon_hides_win_rate_at_nine_but_publishes_at_ten():
    nine = summarize_signal_events(_events(9), primary_horizon=10, horizons=(10,))
    assert nine["horizons"]["10d"]["sample_count"] == 9
    assert nine["horizons"]["10d"]["win_rate_pct"] is None
    assert nine["horizons"]["10d"]["win_rate_sample_sufficient"] is False
    assert nine["grade"] == "INSUFFICIENT_SAMPLES"

    ten = summarize_signal_events(_events(10), primary_horizon=10, horizons=(10,))
    assert ten["horizons"]["10d"]["sample_count"] == 10
    assert ten["horizons"]["10d"]["win_rate_pct"] == 100.0
    assert ten["horizons"]["10d"]["win_rate_sample_sufficient"] is True


def test_optimizer_requires_ten_oos_events_before_improvement_or_auto_apply(monkeypatch):
    param = ParamSpec(
        name="threshold",
        param_type="int",
        default=2,
        label_zh="测试阈值",
        min_val=1,
        max_val=3,
        step=1,
    )
    spec = SimpleNamespace(
        name_zh="测试信号",
        direction="BUY",
        params=(param,),
        describer=lambda p: f"阈值 {p['threshold']}",
    )
    monkeypatch.setattr(signal_optimizer, "get_signal_spec", lambda _signal_id: spec)
    monkeypatch.setattr(
        signal_optimizer,
        "get_effective_signal_config",
        lambda _signal_id: {
            "params": {"threshold": 5},
            "rule_plain_zh": "基准阈值 5",
        },
    )

    oos_samples = {"value": 9}

    def fake_eval_split(_dfs, _signal_id, params, _direction, **_kwargs):
        if params["threshold"] == 5:
            return _split_summary(20, avg_return=0.0), _split_summary(20, avg_return=0.0)
        return _split_summary(20, avg_return=1.0), _split_summary(
            oos_samples["value"],
            avg_return=2.0,
        )

    monkeypatch.setattr(signal_optimizer, "_eval_split", fake_eval_split)
    applied = []
    monkeypatch.setattr(
        signal_optimizer,
        "save_effective_signal_config",
        lambda *args, **kwargs: applied.append((args, kwargs)) or {"params": kwargs.get("params", {})},
    )

    few = signal_optimizer.optimize_signal_on_bars_map(
        "test_signal",
        {"AAPL": _bars()},
        auto_apply=True,
    )
    assert few["best_candidate"]["oos_samples"] == 9
    assert few["best_candidate"]["oos_win_rate_sample_sufficient"] is False
    assert few["min_oos_samples_for_improvement"] == 10
    assert few["improved_oos"] is False
    assert few["applied"] is False
    assert applied == []

    oos_samples["value"] = 10
    enough = signal_optimizer.optimize_signal_on_bars_map(
        "test_signal",
        {"AAPL": _bars()},
        auto_apply=True,
    )
    assert enough["best_candidate"]["oos_samples"] == 10
    assert enough["best_candidate"]["oos_win_rate_sample_sufficient"] is True
    assert enough["improved_oos"] is True
    assert enough["applied"] is True
    assert len(applied) == 1
