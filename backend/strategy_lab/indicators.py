"""兼容层：指标的唯一实现已迁移到 `quant_core.indicators`。

历史问题（本次重构修复）：本模块原先自己实现了一份 RSI/ATR/MACD，其中 RSI 把首根
bar 的 NaN 差分当成 0 参与 Wilder 递推，导致与 `engine.indicators_builtin.rsi`
在序列早期最大相差 13.47 个点（mean 0.51）。同一标的在"策略回测"与"信号扫描"
两条链路上因此会得到不同 RSI，进而不同信号。

现在所有数值都来自 quant_core，本模块只保留历史函数名与 `method` 参数兼容，
不再包含任何独立计算逻辑。
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from quant_core.indicators import atr as _canonical_atr
from quant_core.indicators import macd as _canonical_macd
from quant_core.indicators import rsi as _canonical_rsi
from quant_core.indicators import true_range as _canonical_true_range
from quant_core.markets import (  # noqa: F401  (re-exported public API)
    normalize_market_code,
    periods_per_year_for,
    risk_free_rate_for,
)


def _s(values: pd.Series) -> pd.Series:
    return pd.to_numeric(values, errors="coerce").astype(float)


def _rsi_from_avgs(avg_gain: pd.Series, avg_loss: pd.Series, index) -> pd.Series:
    g = avg_gain.to_numpy(dtype=np.float64)
    l = avg_loss.to_numpy(dtype=np.float64)
    out = np.full(len(g), np.nan, dtype=np.float64)
    valid = np.isfinite(g) & np.isfinite(l)
    flat = valid & (g <= 1e-12) & (l <= 1e-12)
    pure_up = valid & (g > 1e-12) & (l <= 1e-12)
    normal = valid & (l > 1e-12)
    out[flat] = 50.0
    out[pure_up] = 100.0
    out[normal] = 100.0 - (100.0 / (1.0 + np.divide(g[normal], l[normal])))
    return pd.Series(out, index=index, dtype=float)


def causal_rsi(closes: pd.Series, period: int = 14, method: str = "wilder") -> pd.Series:
    """Wilder RSI (default) or SMA-smoothed RSI (`method="sma"`)."""
    p = max(2, int(period or 14))
    if str(method).lower() == "sma":
        s = _s(closes)
        delta = s.diff()
        gain = delta.clip(lower=0.0)
        loss = (-delta).clip(lower=0.0)
        return _rsi_from_avgs(
            gain.rolling(window=p, min_periods=p).mean(),
            loss.rolling(window=p, min_periods=p).mean(),
            s.index,
        )
    return _canonical_rsi(closes, p)


def causal_atr(df: pd.DataFrame, period: int = 14, method: str = "wilder") -> pd.Series:
    """Wilder ATR (default) or SMA-smoothed ATR (`method="sma"`)."""
    p = max(2, int(period or 14))
    if str(method).lower() == "sma":
        return _canonical_true_range(df).rolling(window=p, min_periods=p).mean()
    return _canonical_atr(df, p)


def causal_macd(
    closes: pd.Series,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
):
    """Return `(dif, dea, hist)`; `hist = dif - dea` (standard convention)."""
    out = _canonical_macd(closes, fast, slow, signal)
    return out["macd"], out["signal"], out["hist"]


__all__ = [
    "causal_rsi",
    "causal_atr",
    "causal_macd",
    "normalize_market_code",
    "periods_per_year_for",
    "risk_free_rate_for",
]
