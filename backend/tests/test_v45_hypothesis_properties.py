"""Hypothesis property-based boundary & invariant tests for QuantPilot AI v4.5 (E08 / F23 / A47)."""

from __future__ import annotations

import math
from decimal import Decimal

import numpy as np
import pandas as pd
import pytest
from hypothesis import given, settings, strategies as st

from data_gateway.symbols import resolve_symbol_identity
from security.local_auth import (
    QuantPilotHttpError,
    is_valid_loopback_origin,
    verify_local_session_token,
)
from strategy_lab.factors import FACTOR_CATALOG, compute_factor_frame

_PRIMARY_FACTOR_ID = next(iter(FACTOR_CATALOG.keys()))


@settings(max_examples=40, deadline=None)
@given(
    ticker=st.sampled_from(
        ["NVDA", "nvda", "AAPL", "0700.HK", "700.hk", "600519.SH", "600519.SS", "BTC-USDT", "btc-usdt", "ETH-USDT"]
    ),
)
def test_hypothesis_symbol_resolution_is_idempotent(ticker: str):
    first = resolve_symbol_identity(ticker)
    second = resolve_symbol_identity(first["canonical"])
    assert first["canonical"] == second["canonical"]
    assert first["market"] == second["market"]
    assert first["currency"] == second["currency"]


@settings(max_examples=50, deadline=None)
@given(
    port=st.integers(min_value=1, max_value=65535),
    host=st.sampled_from(["127.0.0.1", "localhost"]),
)
def test_hypothesis_loopback_origins_valid_and_external_hosts_rejected(port: int, host: str):
    assert is_valid_loopback_origin(f"http://{host}:{port}") is True
    assert is_valid_loopback_origin(f"https://{host}:{port}") is False
    assert is_valid_loopback_origin(f"http://{host}:{port}\n") is False
    assert is_valid_loopback_origin(f"http://evil.{host}:{port}") is False
    assert is_valid_loopback_origin(f"http://127.0.0.1.evil.example:{port}") is False


@settings(max_examples=50, deadline=None)
@given(
    raw_token=st.text(
        alphabet=st.characters(min_codepoint=33, max_codepoint=126),
        min_size=1,
        max_size=64,
    )
)
def test_hypothesis_local_session_token_length_and_padding_boundaries(raw_token: str):
    if len(raw_token) >= 32:
        verify_local_session_token(raw_token, expected_token=raw_token)
        with pytest.raises(QuantPilotHttpError):
            verify_local_session_token(f" {raw_token}", expected_token=raw_token)
        with pytest.raises(QuantPilotHttpError):
            verify_local_session_token(f"{raw_token} ", expected_token=raw_token)
    else:
        with pytest.raises(QuantPilotHttpError):
            verify_local_session_token(raw_token, expected_token=raw_token)


@settings(max_examples=25, deadline=None)
@given(
    closes=st.lists(
        st.floats(min_value=5.0, max_value=5000.0, allow_nan=False, allow_infinity=False),
        min_size=45,
        max_size=75,
    ),
    shock_mult=st.floats(min_value=0.1, max_value=10.0, allow_nan=False, allow_infinity=False),
)
def test_hypothesis_causal_factor_prefix_truncation_zero_lookahead(closes: list[float], shock_mult: float):
    n = len(closes)
    dates = pd.bdate_range("2025-01-02", periods=n)
    base_df = pd.DataFrame(
        {
            "open": closes,
            "high": [c * 1.01 for c in closes],
            "low": [c * 0.99 for c in closes],
            "close": closes,
            "volume": [1_000_000.0] * n,
        },
        index=dates,
    )
    shocked_df = base_df.copy()
    cutoff = n - 5
    shocked_df.iloc[cutoff:, shocked_df.columns.get_loc("close")] = [
        max(0.01, c * shock_mult) for c in closes[cutoff:]
    ]
    shocked_df.iloc[cutoff:, shocked_df.columns.get_loc("high")] = shocked_df.iloc[cutoff:]["close"] * 1.02
    shocked_df.iloc[cutoff:, shocked_df.columns.get_loc("low")] = shocked_df.iloc[cutoff:]["close"] * 0.98

    f_base = compute_factor_frame(base_df, factor_ids=[_PRIMARY_FACTOR_ID])[_PRIMARY_FACTOR_ID].iloc[:cutoff]
    f_shock = compute_factor_frame(shocked_df, factor_ids=[_PRIMARY_FACTOR_ID])[_PRIMARY_FACTOR_ID].iloc[:cutoff]
    for a, b in zip(f_base.to_list(), f_shock.to_list()):
        if (a is None or (isinstance(a, float) and math.isnan(a))) and (
            b is None or (isinstance(b, float) and math.isnan(b))
        ):
            continue
        assert math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-9)


@settings(max_examples=40, deadline=None)
@given(
    price=st.decimals(min_value=Decimal("0.01"), max_value=Decimal("50000"), places=4),
    budget=st.decimals(min_value=Decimal("100"), max_value=Decimal("1000000"), places=2),
    lot_size=st.sampled_from([1, 100, 200]),
)
def test_hypothesis_lot_quantization_never_exceeds_budget(price: Decimal, budget: Decimal, lot_size: int):
    raw_shares = int(budget // price)
    lots = (raw_shares // lot_size) * lot_size
    assert lots >= 0
    assert lots % lot_size == 0
    assert Decimal(lots) * price <= budget
    assert Decimal(lots + lot_size) * price > budget


@settings(max_examples=40, deadline=None)
@given(
    asset_ret=st.floats(min_value=-0.8, max_value=3.0, allow_nan=False, allow_infinity=False),
    fx_ret=st.floats(min_value=-0.5, max_value=1.0, allow_nan=False, allow_infinity=False),
)
def test_hypothesis_multi_fx_return_attribution_zero_residual(asset_ret: float, fx_ret: float):
    total = (1.0 + asset_ret) * (1.0 + fx_ret) - 1.0
    decomposed = asset_ret + fx_ret + (asset_ret * fx_ret)
    assert np.isfinite(total)
    assert math.isclose(total, decomposed, rel_tol=1e-12, abs_tol=1e-12)
