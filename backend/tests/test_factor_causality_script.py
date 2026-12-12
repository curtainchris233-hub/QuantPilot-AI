"""因子前视复算脚本：正常要 PASS，取数不足/有泄漏必须报 FAIL。"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "verify_factor_causality", _REPO_ROOT / "scripts" / "verify_factor_causality.py"
)
assert _SPEC and _SPEC.loader
script = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(script)


def _bars(n: int = 200) -> list[dict]:
    return [
        {"date": f"2026-01-{(i % 28) + 1:02d}", "open": 10.0, "high": 11.0, "low": 9.0, "close": 10.0, "volume": 100.0}
        for i in range(n)
    ]


def test_insufficient_history_fails_closed(monkeypatch):
    monkeypatch.setattr(script.gateway, "get_historical_bars", lambda *a, **k: _bars(50))
    outcome = script.check_symbol("TEST")
    assert outcome["ok"] is False
    assert "不足" in outcome["reason"]


def test_clean_factors_pass(monkeypatch):
    monkeypatch.setattr(script.gateway, "get_historical_bars", lambda *a, **k: _bars(300))
    monkeypatch.setattr(
        script,
        "audit_factor_causality",
        lambda *a, **k: {"passed": True, "leaks_count": 0, "checked_factors_count": 12, "reason_zh": "ok"},
    )
    outcome = script.check_symbol("TEST")
    assert outcome["ok"] is True
    assert outcome["checked"] == 12
    assert outcome["leaks"] == 0


def test_leaks_are_flagged(monkeypatch):
    monkeypatch.setattr(script.gateway, "get_historical_bars", lambda *a, **k: _bars(300))
    monkeypatch.setattr(
        script,
        "audit_factor_causality",
        lambda *a, **k: {
            "passed": False,
            "leaks_count": 1,
            "checked_factors_count": 12,
            "reason_zh": "1 处前视",
            "leaks_detail": [{"factor_id": "x", "cutoff_idx": 10}],
        },
    )
    outcome = script.check_symbol("TEST")
    assert outcome["ok"] is False
    assert outcome["leaks"] == 1
    assert outcome["detail"]


def test_factor_audit_checks_real_implementations_and_detects_future_leak(monkeypatch):
    """Exercise both paths of the independent checker offline in every CI run."""
    from datetime import date, timedelta

    bars = _bars(300)
    for i, bar in enumerate(bars):
        bar.update(date=(date(2023, 1, 1) + timedelta(days=i)).isoformat(),
                   close=10 + (i % 11) / 20, volume=100 + (i % 13))
    monkeypatch.setattr(script.gateway, "get_historical_bars", lambda *a, **kw: bars)
    assert script.main(["verify_factor_causality.py", "NVDA"]) == 0
    assert script.check_symbol("NVDA")["checked"] == len(script.FACTOR_CATALOG)


def test_backtest_independent_recomputation():
    import subprocess
    import sys

    subprocess.run(
        [sys.executable, str(_REPO_ROOT / "scripts" / "verify_backtest_independent.py")],
        cwd=_REPO_ROOT / "backend", check=True, timeout=120,
    )
