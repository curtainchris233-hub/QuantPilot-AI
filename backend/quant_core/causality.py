"""因果性（无未来函数）验证工具（quant_core v1.0.0）。

任何指标、因子、策略信号都必须满足**前缀截断不变式**：

    对任意 t，fn(data[:t+1])[t] == fn(data)[t]

违反它意味着第 t 根 bar 的计算偷看了 t 之后的数据 —— 这就是未来函数，
回测会虚高，实盘会失效。本模块提供可复用的独立校验器，测试与运维脚本共用。
"""

from __future__ import annotations

from typing import Any, Callable, Iterable, List, Sequence

import numpy as np
import pandas as pd


def _last_value(obj: Any) -> Any:
    if isinstance(obj, pd.Series):
        return obj.iloc[-1] if len(obj) else np.nan
    if isinstance(obj, pd.DataFrame):
        return obj.iloc[-1] if len(obj) else np.nan
    if isinstance(obj, dict):
        return {k: _last_value(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return type(obj)(_last_value(v) for v in obj)
    return obj


def _values_equal(a: Any, b: Any, tol: float = 1e-10) -> bool:
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_values_equal(a[k], b[k], tol) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_values_equal(x, y, tol) for x, y in zip(a, b))
    try:
        fa, fb = float(a), float(b)
    except (TypeError, ValueError):
        return a == b
    if np.isnan(fa) and np.isnan(fb):
        return True
    return abs(fa - fb) <= tol


def prefix_invariant(
    fn: Callable[[pd.DataFrame], Any],
    df: pd.DataFrame,
    checkpoints: Sequence[int] | None = None,
    tol: float = 1e-10,
) -> List[dict]:
    """Return violations of the prefix-truncation invariant, empty list means causal.

    `fn` receives a DataFrame and may return a Series / DataFrame / dict / tuple of them.
    """
    full = fn(df)
    n = len(df)
    if n < 2:
        return []
    points = list(checkpoints) if checkpoints else [n // 4, n // 2, (3 * n) // 4, n - 1]
    violations: List[dict] = []
    for t in sorted({int(p) for p in points if 0 < p < n}):
        truncated = fn(df.iloc[: t + 1])
        expected = _last_value(full)
        actual = _last_value(truncated)
        # full's value at index t, not the last value of full
        expected_at_t = _at_index(full, t)
        if not _values_equal(actual, expected_at_t, tol):
            violations.append({"index": t, "full_at_t": expected_at_t, "prefix_last": actual})
    return violations


def _at_index(obj: Any, t: int) -> Any:
    if isinstance(obj, pd.Series):
        return obj.iloc[t]
    if isinstance(obj, pd.DataFrame):
        return obj.iloc[t]
    if isinstance(obj, dict):
        return {k: _at_index(v, t) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return type(obj)(_at_index(v, t) for v in obj)
    return obj


def perturb_future(
    df: pd.DataFrame,
    cutoff: int,
    multiplier: float = 1.8,
    volume_multiplier: float = 3.0,
) -> pd.DataFrame:
    """Copy `df` and violently perturb every bar strictly after `cutoff`.

    A causal computation must produce byte-identical values up to and including
    `cutoff`; any change before that means it peeked into the future.
    """
    out = df.copy()
    future = out.index[cutoff + 1 :]
    for col in ("open", "high", "low", "close"):
        if col in out.columns:
            out.loc[future, col] = out.loc[future, col] * multiplier
    if "volume" in out.columns:
        out.loc[future, "volume"] = out.loc[future, "volume"] * volume_multiplier
    return out


def future_perturbation_invariant(
    fn: Callable[[pd.DataFrame], Any],
    df: pd.DataFrame,
    cutoff: int,
    tol: float = 1e-10,
) -> List[dict]:
    """Return bars <= cutoff whose values changed after perturbing bars > cutoff."""
    base = fn(df)
    perturbed = fn(perturb_future(df, cutoff))
    violations: List[dict] = []
    upto = min(cutoff, len(df) - 1)
    for t in range(0, upto + 1):
        a, b = _at_index(base, t), _at_index(perturbed, t)
        if not _values_equal(a, b, tol):
            violations.append({"index": t, "original": a, "perturbed": b})
            if len(violations) >= 10:
                break
    return violations


def assert_prefix_causal(
    fn: Callable[[pd.DataFrame], Any],
    df: pd.DataFrame,
    name: str = "indicator",
    tol: float = 1e-10,
) -> None:
    """Raise `AssertionError` when `fn` is not strictly causal."""
    violations = prefix_invariant(fn, df, tol=tol)
    if violations:
        raise AssertionError(f"{name} 存在未来函数（前缀截断不一致）：{violations[:3]}")


__all__ = [
    "prefix_invariant",
    "future_perturbation_invariant",
    "perturb_future",
    "assert_prefix_causal",
]
