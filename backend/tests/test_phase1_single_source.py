"""Phase-1 single-source tests (engine convergence).

Covers the three engine-level duplicates the audit flagged:
  02-4-4  signal verification charged a flat 10 bps instead of real market costs
  02-7-2  the polars factor panel still smoothed ATR with plain EWM while the
          pandas path had moved to the SMA-seeded Wilder definition
"""

from __future__ import annotations

import datetime as dt
import math

import numpy as np
import pandas as pd
import polars as pl
import pytest

from backtest.execution_model import round_trip_cost_ratio
from engine.signals.signal_backtester import _evaluate_events_on_df
from quant_core.indicators import atr as canonical_atr
from quant_core.indicators import true_range


def _flat_bars(n: int = 40, price: float = 100.0) -> list[dict]:
    day = dt.date(2026, 1, 5)
    bars = []
    for _ in range(n):
        while day.weekday() >= 5:
            day += dt.timedelta(days=1)
        bars.append(
            {
                "date": day.isoformat(),
                "open": price,
                "high": price,
                "low": price,
                "close": price,
                "volume": 1_000_000,
            }
        )
        day += dt.timedelta(days=1)
    return bars


def _trending_bars(n: int = 120, seed: int = 7) -> list[dict]:
    rng = np.random.default_rng(seed)
    day = dt.date(2025, 1, 6)
    price = 100.0
    bars = []
    for _ in range(n):
        while day.weekday() >= 5:
            day += dt.timedelta(days=1)
        drift = float(rng.normal(0.25, 1.4))
        open_px = price
        close_px = max(1.0, price + drift)
        high = max(open_px, close_px) + abs(float(rng.normal(0.0, 0.7)))
        low = max(0.5, min(open_px, close_px) - abs(float(rng.normal(0.0, 0.7))))
        bars.append(
            {
                "date": day.isoformat(),
                "open": open_px,
                "high": high,
                "low": low,
                "close": close_px,
                "volume": float(1_000_000 + rng.integers(0, 100_000)),
            }
        )
        price = close_px
        day += dt.timedelta(days=1)
    return bars


# ---------------------------------------------------------------------------
# 02-4-4  round-trip costs come from one market model
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("symbol", "market", "expected_pct"),
    [
        ("NVDA", "US", 0.1427),
        ("600519.SH", "CN", 0.2718),
        ("0700.HK", "HK", 0.6765),
        ("BTC-USDT", "CRYPTO", 0.3198),
    ],
)
def test_round_trip_cost_matches_the_market_spec(symbol, market, expected_pct):
    meta = round_trip_cost_ratio(symbol)
    assert meta["market"] == market
    assert round(meta["round_trip_pct"] * 100.0, 4) == expected_pct


def test_round_trip_costs_are_not_a_flat_10bps():
    hk = round_trip_cost_ratio("0700.HK")["round_trip_pct"]
    us = round_trip_cost_ratio("NVDA")["round_trip_pct"]
    assert hk > 4.0 * us  # the old flat 10 bps was ~6.8x too cheap for HK


@pytest.mark.parametrize(("symbol", "expected_cost"), [("NVDA", 0.001427), ("0700.HK", 0.006765)])
def test_signal_verifier_charges_the_market_round_trip_cost(symbol, expected_cost):
    bars = _flat_bars()
    df = pd.DataFrame(bars)
    mask = pd.Series([i == 10 for i in range(len(df))])
    events = _evaluate_events_on_df(symbol, df, mask, horizons=(1,), cooldown_bars=1)
    assert len(events) == 1
    # Entry at bar 11 open, exit at bar 12 close; both are the same flat price,
    # so the only P&L is the round-trip cost of that market.
    # Event returns are rounded to 3 decimals, so allow half a basis point.
    assert events[0]["returns"]["1d"] == pytest.approx(-expected_cost * 100.0, abs=5e-4)
    assert events[0]["returns"]["1d"] != pytest.approx(-0.1, abs=1e-6)  # not the old flat 10 bps


# ---------------------------------------------------------------------------
# 07-2  polars ATR uses the same SMA-seeded Wilder definition as pandas
# ---------------------------------------------------------------------------



def test_rating_filter_drops_todays_forming_daily_bar():
    """The exact regression behind "research says 85.8, rating says 84.7".

    A daily bar for today carries no closed flag from every provider, so the filter
    must ask the exchange calendar rather than trusting the absence of a flag.
    """
    import datetime as _dt

    from scoring.fusion import filter_closed_bars

    now = _dt.datetime(2026, 12, 8, 15, 0, tzinfo=_dt.timezone.utc)  # 10:00 ET
    bars = [
        {"date": "2026-12-04", "open": 1, "high": 2, "low": 0.5, "close": 1.3, "volume": 10},
        {"date": "2026-12-07", "open": 1, "high": 2, "low": 0.5, "close": 1.4, "volume": 10},
        {"date": "2026-12-08", "open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 10},
    ]
    kept, dropped = filter_closed_bars(bars, "us_equity", now)
    assert dropped == 1
    assert [bar["date"] for bar in kept] == ["2026-12-04", "2026-12-07"]

    after_close = _dt.datetime(2026, 12, 8, 21, 5, tzinfo=_dt.timezone.utc)  # 16:05 ET
    kept_after, dropped_after = filter_closed_bars(bars, "us_equity", after_close)
    assert dropped_after == 0
    assert len(kept_after) == 3

def test_polars_atr_matches_quant_core_exactly():
    from strategy_lab.factors import _pl_causal_atr

    bars = _trending_bars()
    pdf = pd.DataFrame(bars)
    expected = canonical_atr(pdf, 14).to_numpy(dtype=float)

    work = pdf.copy()
    work["symbol"] = "TEST"
    work["row_nr"] = np.arange(len(work))
    work["_tr"] = true_range(pdf).to_numpy(dtype=float)
    out = pl.from_pandas(work).with_columns(_pl_causal_atr(14).alias("atr"))
    got = out["atr"].to_numpy()

    assert len(got) == len(expected)
    for idx, (want, have) in enumerate(zip(expected, got)):
        if math.isnan(want):
            assert have is None or math.isnan(have), (idx, want, have)
        else:
            assert have is not None and abs(float(have) - want) <= 1e-9, (idx, want, have)
