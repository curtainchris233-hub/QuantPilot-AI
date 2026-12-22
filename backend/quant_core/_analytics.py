"""Numeric boundaries shared by the local statistical diagnostics."""

import math

import numpy as np


def number(value) -> float | None:
    return float(value) if value is not None and math.isfinite(value) else None


def nullable(values) -> list[float | None]:
    return [number(value) for value in values]


def vector(values) -> np.ndarray:
    data = np.asarray(values, dtype=float)
    if data.ndim != 1:
        raise ValueError("Expected one time series")
    return np.where(np.isfinite(data), data, np.nan)


def prices(values) -> np.ndarray:
    data = vector(values)
    return np.where(data > 0, data, np.nan)
