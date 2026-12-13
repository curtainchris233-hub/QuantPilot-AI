"""A research cutoff must also bound the outcomes used to measure the signal."""
from types import SimpleNamespace

import pandas as pd
import pytest

from engine.factors.analyzer import _build_factor_and_forward_matrices


def test_forward_outcomes_stop_at_research_cutoff():
    dates = ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08", "2026-01-09"]
    bars = pd.DataFrame({"open": [10, 20, 30, 40, 50], "close": [11, 22, 33, 44, 55]}, index=dates)
    prepared = SimpleNamespace(all_dates=dates, ohlcv_by_symbol={"A": bars}, feature_panels={})

    def outcomes():
        return _build_factor_and_forward_matrices(
            prepared, [], [1, 2, 5], start_date=dates[1], end_date=dates[3]
        )[3]

    before = outcomes()
    assert before[1]["A"].iloc[0] == pytest.approx(33 / 30 - 1)
    assert before[2]["A"].iloc[0] == pytest.approx(44 / 30 - 1)
    for h in before:
        assert before[h].tail(h).isna().all().all()
    bars.loc[dates[-1]] = [1, 10000]
    after = outcomes()
    for h in before:
        pd.testing.assert_frame_equal(before[h], after[h])
