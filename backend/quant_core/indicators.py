"""QuantPilot 唯一指标计算真源（Single Source of Truth）· quant_core v1.0.0

本模块是平台内**唯一**的技术指标实现。任何页面、回测、信号扫描、模拟交易、
因子计算都必须经由这里，禁止在别处再写一份 SMA/EMA/RSI/ATR/MACD。

约定（与第三方库 `ta` 的 Wilder 递推一致，可独立复算）：
1. **严格因果**：第 t 根 bar 的输出只依赖 0..t，前缀截断不变式
   `fn(df[:t+1])[-1] == fn(df)[t]` 必须成立（见 quant_core.causality）。
2. **预热期诚实**：窗口未满时返回 NaN，绝不用 0 或首值填充，避免把
   "还没算出来" 伪装成 "算出来是 0"。
3. **退化行情诚实**：完全无波动的 RSI 返回 50（不是 0 或 100），
   纯涨返回 100，纯跌返回 0。
4. **口径固定**：
   - EMA 用 `ewm(span=n, adjust=False, min_periods=n)`；
   - Wilder 平滑用 `ewm(alpha=1/n, adjust=False, min_periods=n)`；
   - MACD 柱 `hist = dif - dea`（中国行情软件的 2 倍柱是展示习惯，不在数据层做）；
   - 布林带标准差 `ddof=0`（总体标准差，与 TradingView 一致）；
   - 唐奇安通道上/下轨 `shift(1)`，避免"用当根 bar 的最高价突破当根 bar 的上轨"。

修改本文件即改变全平台历史结果，必须同时：升级 `INDICATOR_VERSION`、
重跑 `tests/test_quant_core_indicators.py`、对受影响的策略版本重新验证。
"""

from __future__ import annotations

import math
from typing import Dict, Tuple

import numpy as np
import pandas as pd

INDICATOR_VERSION = "1.0.0"


def _s(values: pd.Series | np.ndarray | list) -> pd.Series:
    """Coerce any numeric-ish input into a float Series without silently zero-filling."""
    return pd.to_numeric(pd.Series(values) if not isinstance(values, pd.Series) else values, errors="coerce").astype(float)


# ---------------------------------------------------------------------------
# 均线族
# ---------------------------------------------------------------------------


def sma(series: pd.Series, length: int = 20) -> pd.Series:
    """Simple Moving Average. Warmup: first `length-1` values are NaN."""
    n = max(1, int(length))
    return _s(series).rolling(n, min_periods=n).mean()


def ema(series: pd.Series, length: int = 20) -> pd.Series:
    """Exponential Moving Average (adjust=False). Warmup: first `length-1` NaN."""
    n = max(1, int(length))
    return _s(series).ewm(span=n, adjust=False, min_periods=n).mean()


def wma(series: pd.Series, length: int = 20) -> pd.Series:
    """Linearly Weighted Moving Average (recent bars weigh more)."""
    n = max(1, int(length))
    weights = np.arange(1, n + 1, dtype=np.float64)
    denom = float(weights.sum())
    return _s(series).rolling(n, min_periods=n).apply(lambda arr: float(np.dot(arr, weights)) / denom, raw=True)


def hma(series: pd.Series, length: int = 20) -> pd.Series:
    """Hull Moving Average: WMA(2*WMA(n/2) - WMA(n), sqrt(n))."""
    n = max(2, int(length))
    half = max(1, n // 2)
    sqrt_n = max(1, int(round(math.sqrt(n))))
    raw = 2.0 * wma(series, half) - wma(series, n)
    return wma(raw, sqrt_n)


# ---------------------------------------------------------------------------
# 动量 / 波动率
# ---------------------------------------------------------------------------


def rsi(series: pd.Series, length: int = 14) -> pd.Series:
    """Wilder RSI. Degenerate windows: flat → 50, pure up → 100, pure down → 0."""
    n = max(2, int(length))
    s = _s(series)
    delta = s.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()
    avg_loss = loss.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()

    g = avg_gain.to_numpy(dtype=np.float64)
    l = avg_loss.to_numpy(dtype=np.float64)
    out = np.full(len(s), np.nan, dtype=np.float64)
    valid = np.isfinite(g) & np.isfinite(l)
    flat = valid & (g <= 1e-12) & (l <= 1e-12)
    pure_up = valid & (g > 1e-12) & (l <= 1e-12)
    normal = valid & (l > 1e-12)
    out[flat] = 50.0
    out[pure_up] = 100.0
    out[normal] = 100.0 - (100.0 / (1.0 + np.divide(g[normal], l[normal])))
    return pd.Series(out, index=s.index, dtype=float)


def true_range(df: pd.DataFrame) -> pd.Series:
    """True Range = max(H-L, |H-prevC|, |L-prevC|). First bar uses H-L only."""
    h = _s(df["high"])
    l = _s(df["low"])
    c = _s(df["close"])
    prev_c = c.shift(1)
    return pd.concat([(h - l).abs(), (h - prev_c).abs(), (l - prev_c).abs()], axis=1).max(axis=1)


def _wilder_smoothed(arr: np.ndarray, n: int) -> np.ndarray:
    """Wilder smoothing seeded by the SMA of the first n observations.

    Matches Wilder (1978) / TA-Lib / TradingView `ta.rma`: the first output is the
    simple mean of the first window, then `y_t = (y_{t-1}*(n-1) + x_t) / n`.
    Values before the seed are NaN; NaN gaps are skipped without inventing values.
    """
    out = np.full(len(arr), np.nan, dtype=float)
    finite = np.isfinite(arr)
    run = 0
    start = None
    for i in range(len(arr)):
        if finite[i]:
            run += 1
            if run == n:
                start = i - n + 1
                break
        else:
            run = 0
    if start is None:
        return out
    seed_idx = start + n - 1
    y = float(np.mean(arr[start : seed_idx + 1]))
    out[seed_idx] = y
    for t in range(seed_idx + 1, len(arr)):
        if not finite[t]:
            continue
        y = (y * (n - 1) + arr[t]) / n
        out[t] = y
    return out


def atr(df: pd.DataFrame, length: int = 14) -> pd.Series:
    """Wilder Average True Range (SMA-seeded). Warmup: first `length-1` NaN."""
    n = max(2, int(length))
    values = _wilder_smoothed(true_range(df).to_numpy(dtype=np.float64), n)
    return pd.Series(values, index=df.index, dtype=float)


def macd(
    series: pd.Series,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> Dict[str, pd.Series]:
    """MACD. `macd` = DIF = EMA(fast)-EMA(slow); `signal` = DEA; `hist` = DIF-DEA."""
    f = max(2, int(fast))
    sl = max(f + 1, int(slow))
    sig = max(2, int(signal))
    line = ema(series, f) - ema(series, sl)
    sig_line = line.ewm(span=sig, adjust=False, min_periods=sig).mean()
    return {"macd": line, "signal": sig_line, "hist": line - sig_line}


def adx(df: pd.DataFrame, length: int = 14) -> Dict[str, pd.Series]:
    """Wilder ADX / +DI / -DI (causal, zero-division safe)."""
    n = max(2, int(length))
    h = _s(df["high"])
    l = _s(df["low"])
    up_move = h.diff()
    down_move = -l.diff()
    plus_dm = pd.Series(np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), index=df.index)

    tr_s = true_range(df).ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean().replace(0.0, np.nan)
    p_di = 100.0 * plus_dm.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean() / tr_s
    m_di = 100.0 * minus_dm.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean() / tr_s
    denom = (p_di + m_di).replace(0.0, np.nan)
    dx = 100.0 * (p_di - m_di).abs() / denom
    adx_s = dx.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()
    return {"adx": adx_s, "plus_di": p_di, "minus_di": m_di}


# ---------------------------------------------------------------------------
# 通道 / 结构
# ---------------------------------------------------------------------------


def bollinger_bands(series: pd.Series, length: int = 20, mult: float = 2.0) -> Dict[str, pd.Series]:
    """Bollinger Bands with population std (ddof=0)."""
    n = max(2, int(length))
    s = _s(series)
    mid = s.rolling(n, min_periods=n).mean()
    std = s.rolling(n, min_periods=n).std(ddof=0)
    upper = mid + float(mult) * std
    lower = mid - float(mult) * std
    width = (upper - lower) / mid.replace(0.0, np.nan)
    pct_b = (s - lower) / (upper - lower).replace(0.0, np.nan)
    return {"mid": mid, "upper": upper, "lower": lower, "width": width, "pct_b": pct_b}


def keltner_channels(df: pd.DataFrame, length: int = 20, mult: float = 1.5) -> Dict[str, pd.Series]:
    """Keltner Channels: EMA(mid) ± mult * ATR."""
    n = max(2, int(length))
    mid = ema(df["close"], n)
    atr_s = atr(df, n)
    return {"mid": mid, "upper": mid + float(mult) * atr_s, "lower": mid - float(mult) * atr_s}


def ttm_squeeze(
    df: pd.DataFrame,
    bb_len: int = 20,
    bb_mult: float = 2.0,
    kc_len: int = 20,
    kc_mult: float = 1.5,
) -> Dict[str, pd.Series]:
    """TTM Squeeze: Bollinger Bands inside Keltner Channels + momentum oscillator."""
    bb = bollinger_bands(df["close"], bb_len, bb_mult)
    kc = keltner_channels(df, kc_len, kc_mult)
    squeeze_on = ((bb["lower"] > kc["lower"]) & (bb["upper"] < kc["upper"])).fillna(False).astype(bool)
    highest_h = _s(df["high"]).rolling(kc_len, min_periods=kc_len).max()
    lowest_l = _s(df["low"]).rolling(kc_len, min_periods=kc_len).min()
    mid_hl = (highest_h + lowest_l) / 2.0
    mid_ref = (mid_hl + sma(df["close"], kc_len)) / 2.0
    momentum = _s(df["close"]) - mid_ref
    prev_sq = squeeze_on.shift(1, fill_value=False).astype(bool)
    return {
        "squeeze_on": squeeze_on,
        "squeeze_release": (~squeeze_on) & prev_sq,
        "momentum": momentum,
        "bb_width": bb["width"],
    }


def supertrend(df: pd.DataFrame, length: int = 10, mult: float = 3.0) -> Dict[str, pd.Series]:
    """Strictly causal SuperTrend (bar-by-bar state machine)."""
    n = max(2, int(length))
    factor = max(0.5, float(mult))
    h = _s(df["high"]).to_numpy(dtype=np.float64)
    l = _s(df["low"]).to_numpy(dtype=np.float64)
    c = _s(df["close"]).to_numpy(dtype=np.float64)
    atr_arr = atr(df, n).to_numpy(dtype=np.float64)
    hl2 = (h + l) / 2.0

    size = len(c)
    final_upper = np.full(size, np.nan, dtype=np.float64)
    final_lower = np.full(size, np.nan, dtype=np.float64)
    direction = np.zeros(size, dtype=np.int64)
    st_line = np.full(size, np.nan, dtype=np.float64)

    for i in range(size):
        if not np.isfinite(atr_arr[i]):
            continue
        bu = hl2[i] + factor * atr_arr[i]
        bl = hl2[i] - factor * atr_arr[i]
        if i == 0 or not np.isfinite(final_upper[i - 1]):
            final_upper[i] = bu
            final_lower[i] = bl
            direction[i] = 1 if c[i] >= hl2[i] else -1
            st_line[i] = final_lower[i] if direction[i] == 1 else final_upper[i]
            continue

        final_upper[i] = bu if (bu < final_upper[i - 1] or c[i - 1] > final_upper[i - 1]) else final_upper[i - 1]
        final_lower[i] = bl if (bl > final_lower[i - 1] or c[i - 1] < final_lower[i - 1]) else final_lower[i - 1]

        if direction[i - 1] == 1:
            direction[i] = -1 if c[i] < final_lower[i] else 1
        else:
            direction[i] = 1 if c[i] > final_upper[i] else -1
        st_line[i] = final_lower[i] if direction[i] == 1 else final_upper[i]

    dir_s = pd.Series(direction, index=df.index, dtype=int)
    return {
        "line": pd.Series(st_line, index=df.index, dtype=float),
        "direction": dir_s,
        "upper": pd.Series(final_upper, index=df.index, dtype=float),
        "lower": pd.Series(final_lower, index=df.index, dtype=float),
        "flip_bull": (dir_s == 1) & (dir_s.shift(1) == -1),
        "flip_bear": (dir_s == -1) & (dir_s.shift(1) == 1),
    }


def donchian_channel(df: pd.DataFrame, length: int = 20) -> Dict[str, pd.Series]:
    """Donchian channel, shifted by one bar so breakouts compare against strictly prior extremes."""
    n = max(2, int(length))
    upper = _s(df["high"]).rolling(n, min_periods=n).max().shift(1)
    lower = _s(df["low"]).rolling(n, min_periods=n).min().shift(1)
    return {"upper": upper, "lower": lower, "mid": (upper + lower) / 2.0}


def kdj(df: pd.DataFrame, length: int = 9, k_smooth: int = 3, d_smooth: int = 3) -> Dict[str, pd.Series]:
    """Stochastic KDJ with EMA smoothing (Chinese charting convention)."""
    n = max(2, int(length))
    low_n = _s(df["low"]).rolling(n, min_periods=n).min()
    high_n = _s(df["high"]).rolling(n, min_periods=n).max()
    denom = (high_n - low_n).replace(0.0, np.nan)
    # 预热期保持 NaN：缺数据就是缺数据，不用 50 冒充"中性值"（产品红线）。
    rsv = (_s(df["close"]) - low_n) / denom * 100.0
    k = rsv.ewm(alpha=1.0 / max(1, int(k_smooth)), adjust=False, min_periods=n).mean()
    d = k.ewm(alpha=1.0 / max(1, int(d_smooth)), adjust=False, min_periods=n).mean()
    return {"k": k, "d": d, "j": 3.0 * k - 2.0 * d}


def stochastic_k(df: pd.DataFrame, length: int = 14) -> pd.Series:
    """Fast Stochastic %K (George Lane): 100 * (close - low_n) / (high_n - low_n).

    Warmup bars (< length) and zero-range windows strictly remain NaN.
    """
    n = max(2, int(length))
    low_n = _s(df["low"]).rolling(n, min_periods=n).min()
    high_n = _s(df["high"]).rolling(n, min_periods=n).max()
    denom = (high_n - low_n).replace(0.0, np.nan)
    return 100.0 * (_s(df["close"]) - low_n) / denom


# ---------------------------------------------------------------------------
# 量价
# ---------------------------------------------------------------------------


def rolling_vwap(df: pd.DataFrame, length: int = 20) -> pd.Series:
    """Rolling volume-weighted average price over the last `length` bars."""
    n = max(2, int(length))
    tp = (_s(df["high"]) + _s(df["low"]) + _s(df["close"])) / 3.0
    vol = _s(df["volume"]).clip(lower=0.0) if "volume" in df.columns else pd.Series(1.0, index=df.index)
    pv = (tp * vol).rolling(n, min_periods=n).sum()
    v_sum = vol.rolling(n, min_periods=n).sum().replace(0.0, np.nan)
    return pv / v_sum


def volume_ratio(df: pd.DataFrame, short_win: int = 5, long_win: int = 20) -> pd.Series:
    """Short-window average volume / long-window average volume, clipped to [0, 20]."""
    if "volume" not in df.columns:
        return pd.Series(1.0, index=df.index, dtype=float)
    v = _s(df["volume"]).clip(lower=0.0)
    s_ma = v.rolling(max(1, int(short_win)), min_periods=1).mean()
    l_ma = v.rolling(max(2, int(long_win)), min_periods=max(2, int(long_win) // 2)).mean().replace(0.0, np.nan)
    return (s_ma / l_ma).clip(0.0, 20.0)


def obv(df: pd.DataFrame) -> pd.Series:
    """On-Balance Volume."""
    c = _s(df["close"])
    v = _s(df["volume"]).fillna(0.0) if "volume" in df.columns else pd.Series(0.0, index=df.index)
    sign = np.sign(c.diff().fillna(0.0))
    return (sign * v).cumsum()


def cmf(df: pd.DataFrame, length: int = 20) -> pd.Series:
    """Chaikin Money Flow in [-1, +1]."""
    n = max(2, int(length))
    h = _s(df["high"])
    l = _s(df["low"])
    c = _s(df["close"])
    v = _s(df["volume"]).fillna(0.0) if "volume" in df.columns else pd.Series(0.0, index=df.index)
    rng = (h - l).replace(0.0, np.nan)
    mfm = (((c - l) - (h - c)) / rng).fillna(0.0)
    mfv = mfm * v
    return mfv.rolling(n, min_periods=n).sum() / v.rolling(n, min_periods=n).sum().replace(0.0, np.nan)


# ---------------------------------------------------------------------------
# 交叉 / 标准化
# ---------------------------------------------------------------------------


def cross_up(a: pd.Series, b: pd.Series | float) -> pd.Series:
    """True on the bar where `a` crosses above `b`."""
    a_s = _s(a)
    b_s = pd.Series(float(b), index=a_s.index) if isinstance(b, (int, float)) else _s(b)
    return ((a_s > b_s) & (a_s.shift(1) <= b_s.shift(1))).fillna(False)


def cross_down(a: pd.Series, b: pd.Series | float) -> pd.Series:
    """True on the bar where `a` crosses below `b`."""
    a_s = _s(a)
    b_s = pd.Series(float(b), index=a_s.index) if isinstance(b, (int, float)) else _s(b)
    return ((a_s < b_s) & (a_s.shift(1) >= b_s.shift(1))).fillna(False)


def rolling_zscore(series: pd.Series, length: int = 20, clip: float = 4.0) -> pd.Series:
    """Rolling z-score clipped to ±`clip`."""
    n = max(3, int(length))
    s = _s(series)
    mu = s.rolling(n, min_periods=n).mean()
    sd = s.rolling(n, min_periods=n).std(ddof=1).replace(0.0, np.nan)
    return ((s - mu) / sd).clip(-abs(clip), abs(clip))


__all__ = [
    "INDICATOR_VERSION",
    "sma",
    "ema",
    "wma",
    "hma",
    "rsi",
    "true_range",
    "atr",
    "macd",
    "adx",
    "bollinger_bands",
    "keltner_channels",
    "ttm_squeeze",
    "supertrend",
    "donchian_channel",
    "kdj",
    "rolling_vwap",
    "volume_ratio",
    "obv",
    "cmf",
    "cross_up",
    "cross_down",
    "rolling_zscore",
]
