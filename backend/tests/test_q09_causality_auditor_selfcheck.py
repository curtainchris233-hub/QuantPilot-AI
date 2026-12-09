"""Q09 self-check: prove the future-leak auditor actually detects a leak.

The production script `scripts/verify_factor_causality.py` uses the business module's
auditor. If that auditor silently stopped working, every run would print PASS and nobody
would notice. This test injects a deliberately leaky factor (and a clean one) and asserts
the auditor separates them, so "script exists" can never be mistaken for "verified".
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

from strategy_lab.factors import FACTOR_CATALOG, audit_factor_causality


def _bars(count: int = 180) -> list[dict]:
    start = datetime.now(timezone.utc).date() - timedelta(days=count)
    rows = []
    price = 100.0
    rng = np.random.default_rng(7)
    for i in range(count):
        price = max(5.0, price * (1.0 + float(rng.normal(0.0005, 0.01))))
        rows.append(
            {
                "date": (start + timedelta(days=i)).isoformat(),
                "open": price * 0.998,
                "high": price * 1.01,
                "low": price * 0.99,
                "close": price,
                "volume": 1_000_000 + i * 1000,
            }
        )
    return rows


def test_auditor_detects_forward_looking_factor():
    def _leaky(df: pd.DataFrame) -> pd.Series:
        # Peeking 3 bars into the future must be flagged at every truncation point.
        return df["close"].shift(-3)

    FACTOR_CATALOG["_selfcheck_future_peek"] = {
        "name_zh": "自检：未来函数",
        "category": "SELFCHECK",
        "formula": "shift(close, -3)",
        "economic_rationale": "auditor self-check",
        "applicable_markets": ["US"],
        "fn": _leaky,
    }
    try:
        result = audit_factor_causality(_bars(), factor_ids=["_selfcheck_future_peek"], sample_points=4)
    finally:
        FACTOR_CATALOG.pop("_selfcheck_future_peek", None)

    assert result["passed"] is False, result
    assert result["leaks_count"] > 0
    assert any(item["factor_id"] == "_selfcheck_future_peek" for item in result["leaks_detail"])


def test_auditor_accepts_a_strictly_past_only_factor():
    def _clean(df: pd.DataFrame) -> pd.Series:
        return df["close"].pct_change(5)

    FACTOR_CATALOG["_selfcheck_past_only"] = {
        "name_zh": "自检：仅用历史",
        "category": "SELFCHECK",
        "formula": "pct_change(close,5)",
        "economic_rationale": "auditor self-check",
        "applicable_markets": ["US"],
        "fn": _clean,
    }
    try:
        result = audit_factor_causality(_bars(), factor_ids=["_selfcheck_past_only"], sample_points=4)
    finally:
        FACTOR_CATALOG.pop("_selfcheck_past_only", None)

    assert result["passed"] is True, result
    assert result["leaks_count"] == 0


def test_auditor_refuses_to_pass_on_insufficient_bars():
    result = audit_factor_causality(_bars(30), factor_ids=["alpha_tsmom_vol_scaled"])
    assert result["passed"] is False
    assert "不足" in result["reason_zh"]
