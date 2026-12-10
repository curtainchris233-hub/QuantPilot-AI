"""Shared evidence-size rules for user-facing trading statistics.

Small samples are useful raw observations, but presenting their ratios as a
stable win rate creates false precision.  Keep the policy in one backend module
so signals, journals, shadow sessions and notifications all disclose the same
threshold.
"""

from __future__ import annotations

from typing import Optional

MIN_WIN_RATE_SAMPLES = 10


def sample_is_sufficient(
    sample_count: object,
    *,
    minimum: int = MIN_WIN_RATE_SAMPLES,
) -> bool:
    """Return whether a sample count clears the shared win-rate threshold."""
    try:
        count = int(sample_count or 0)
    except (TypeError, ValueError):
        return False
    return count >= max(1, int(minimum))


def rate_pct_if_sufficient(
    numerator: object,
    denominator: object,
    *,
    minimum: int = MIN_WIN_RATE_SAMPLES,
    digits: int = 1,
) -> Optional[float]:
    """Return a rounded percentage only when its denominator is large enough."""
    try:
        den = int(denominator or 0)
        num = int(numerator or 0)
    except (TypeError, ValueError):
        return None
    if not sample_is_sufficient(den, minimum=minimum):
        return None
    return round((num / den) * 100.0, max(0, int(digits)))


__all__ = [
    "MIN_WIN_RATE_SAMPLES",
    "rate_pct_if_sufficient",
    "sample_is_sufficient",
]
