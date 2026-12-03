"""Strictly causal, vectorized technical & volume-price indicator library (`v5.0`).

Every function in this module guarantees zero look-ahead bias (prefix-truncation
invariant: `fn(df[:t+1]).iloc[t] == fn(df).iloc[t]`) and handles flat/zero-volume
bars cleanly without NaN propagation explosions or division-by-zero errors.
"""

from __future__ import annotations

import math
from typing import Dict, Tuple

import numpy as np
import pandas as pd


def _s(values: pd.Series) -> pd.Series:
    return pd.to_numeric(values, errors="coerce").astype(float)


def sma(series: pd.Series, length: int = 20) -> pd.Series:
    n = max(1, int(length))
    return _s(series).rolling(n, min_periods=n).mean()


def ema(series: pd.Series, length: int = 20) -> pd.Series:
    n = max(1, int(length))
    s = _s(series)
    return s.ewm(span=n, adjust=False, min_periods=n).mean()


def wma(series: pd.Series, length: int = 20) -> pd.Series:
    n = max(1, int(length))
    s = _s(series)
    weights = np.arange(1, n + 1, dtype=np.float64)
    denom = float(weights.sum())
    return s.rolling(n, min_periods=n).apply(lambda arr: float(np.dot(arr, weights)) / denom, raw=True)


def hma(series: pd.Series, length: int = 20) -> pd.Series:
    """Hull Moving Average: WMA(2*WMA(n/2) - WMA(n), sqrt(n))."""
    n = max(2, int(length))
    half = max(1, n // 2)
    sqrt_n = max(1, int(round(math.sqrt(n))))
    raw = 2.0 * wma(series, half) - wma(series, n)
    return wma(raw, sqrt_n)


def rsi(series: pd.Series, length: int = 14) -> pd.Series:
    """Strictly causal Wilder RSI safe on flat bars (returns 50.0 when gain == loss == 0)."""
    n = max(2, int(length))
    s = _s(series)
    delta = s.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()
    avg_loss = loss.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()

    g_arr = avg_gain.to_numpy(dtype=np.float64)
    l_arr = avg_loss.to_numpy(dtype=np.float64)
    out = np.full(len(s), np.nan, dtype=np.float64)
    valid = np.isfinite(g_arr) & np.isfinite(l_arr)
    flat = valid & (g_arr <= 1e-12) & (l_arr <= 1e-12)
    pure_up = valid & (g_arr > 1e-12) & (l_arr <= 1e-12)
    normal = valid & (l_arr > 1e-12)
    out[flat] = 50.0
    out[pure_up] = 100.0
    rs = np.divide(g_arr[normal], l_arr[normal])
    out[normal] = 100.0 - (100.0 / (1.0 + rs))
    return pd.Series(out, index=s.index, dtype=float)


def macd(
    series: pd.Series,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> Dict[str, pd.Series]:
    f = max(2, int(fast))
    sl = max(f + 1, int(slow))
    sig = max(2, int(signal))
    line = ema(series, f) - ema(series, sl)
    sig_line = line.ewm(span=sig, adjust=False, min_periods=sig).mean()
    hist = line - sig_line
    return {"macd": line, "signal": sig_line, "hist": hist}


def true_range(df: pd.DataFrame) -> pd.Series:
    h = _s(df["high"])
    l = _s(df["low"])
    c = _s(df["close"])
    prev_c = c.shift(1)
    tr = pd.concat([(h - l).abs(), (h - prev_c).abs(), (l - prev_c).abs()], axis=1).max(axis=1)
    return tr


def atr(df: pd.DataFrame, length: int = 14) -> pd.Series:
    n = max(2, int(length))
    tr = true_range(df)
    return tr.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean()


def adx(df: pd.DataFrame, length: int = 14) -> Dict[str, pd.Series]:
    """Causal Wilder ADX, +DI, -DI."""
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


def bollinger_bands(series: pd.Series, length: int = 20, mult: float = 2.0) -> Dict[str, pd.Series]:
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
    n = max(2, int(length))
    mid = ema(df["close"], n)
    atr_s = atr(df, n)
    return {
        "mid": mid,
        "upper": mid + float(mult) * atr_s,
        "lower": mid - float(mult) * atr_s,
    }


def ttm_squeeze(
    df: pd.DataFrame,
    bb_len: int = 20,
    bb_mult: float = 2.0,
    kc_len: int = 20,
    kc_mult: float = 1.5,
) -> Dict[str, pd.Series]:
    """TTM Squeeze: Bollinger Bands compressed inside Keltner Channels + momentum oscillator."""
    bb = bollinger_bands(df["close"], bb_len, bb_mult)
    kc = keltner_channels(df, kc_len, kc_mult)
    squeeze_on = ((bb["lower"] > kc["lower"]) & (bb["upper"] < kc["upper"])).fillna(False).astype(bool)
    highest_h = _s(df["high"]).rolling(kc_len, min_periods=kc_len).max()
    lowest_l = _s(df["low"]).rolling(kc_len, min_periods=kc_len).min()
    mid_hl = (highest_h + lowest_l) / 2.0
    mid_ref = (mid_hl + sma(df["close"], kc_len)) / 2.0
    momentum = _s(df["close"]) - mid_ref
    prev_sq = squeeze_on.shift(1, fill_value=False).astype(bool)
    squeeze_release = (~squeeze_on) & prev_sq
    return {
        "squeeze_on": squeeze_on,
        "squeeze_release": squeeze_release,
        "momentum": momentum,
        "bb_width": bb["width"],
    }


def supertrend(df: pd.DataFrame, length: int = 10, mult: float = 3.0) -> Dict[str, pd.Series]:
    """Strictly causal SuperTrend (iterative bar-by-bar state machine, zero lookahead)."""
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

        prev_dir = direction[i - 1]
        if prev_dir == 1:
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
    n = max(2, int(length))
    # Shifted by 1 bar so breakout checks compare current close against strictly PRIOR n highs/lows
    upper = _s(df["high"]).rolling(n, min_periods=n).max().shift(1)
    lower = _s(df["low"]).rolling(n, min_periods=n).min().shift(1)
    mid = (upper + lower) / 2.0
    return {"upper": upper, "lower": lower, "mid": mid}


def kdj(df: pd.DataFrame, length: int = 9, k_smooth: int = 3, d_smooth: int = 3) -> Dict[str, pd.Series]:
    n = max(2, int(length))
    low_n = _s(df["low"]).rolling(n, min_periods=n).min()
    high_n = _s(df["high"]).rolling(n, min_periods=n).max()
    denom = (high_n - low_n).replace(0.0, np.nan)
    rsv = ((_s(df["close"]) - low_n) / denom * 100.0).fillna(50.0)
    k = rsv.ewm(alpha=1.0 / max(1, int(k_smooth)), adjust=False).mean()
    d = k.ewm(alpha=1.0 / max(1, int(d_smooth)), adjust=False).mean()
    j = 3.0 * k - 2.0 * d
    return {"k": k, "d": d, "j": j}


def rolling_vwap(df: pd.DataFrame, length: int = 20) -> pd.Series:
    n = max(2, int(length))
    tp = (_s(df["high"]) + _s(df["low"]) + _s(df["close"])) / 3.0
    vol = _s(df["volume"]).clip(lower=0.0) if "volume" in df.columns else pd.Series(1.0, index=df.index)
    pv = (tp * vol).rolling(n, min_periods=n).sum()
    v_sum = vol.rolling(n, min_periods=n).sum().replace(0.0, np.nan)
    return pv / v_sum


def volume_ratio(df: pd.DataFrame, short_win: int = 5, long_win: int = 20) -> pd.Series:
    if "volume" not in df.columns:
        return pd.Series(1.0, index=df.index, dtype=float)
    v = _s(df["volume"]).clip(lower=0.0)
    s_ma = v.rolling(max(1, int(short_win)), min_periods=1).mean()
    l_ma = v.rolling(max(2, int(long_win)), min_periods=max(2, int(long_win) // 2)).mean().replace(0.0, np.nan)
    return (s_ma / l_ma).clip(0.0, 20.0)


def obv(df: pd.DataFrame) -> pd.Series:
    c = _s(df["close"])
    v = _s(df["volume"]).fillna(0.0) if "volume" in df.columns else pd.Series(0.0, index=df.index)
    sign = np.sign(c.diff().fillna(0.0))
    return (sign * v).cumsum()


def cmf(df: pd.DataFrame, length: int = 20) -> pd.Series:
    """Chaikin Money Flow [-1, +1]."""
    n = max(2, int(length))
    h = _s(df["high"])
    l = _s(df["low"])
    c = _s(df["close"])
    v = _s(df["volume"]).fillna(0.0) if "volume" in df.columns else pd.Series(0.0, index=df.index)
    rng = (h - l).replace(0.0, np.nan)
    mfm = (((c - l) - (h - c)) / rng).fillna(0.0)
    mfv = mfm * v
    return mfv.rolling(n, min_periods=n).sum() / v.rolling(n, min_periods=n).sum().replace(0.0, np.nan)


def cross_up(a: pd.Series, b: pd.Series | float) -> pd.Series:
    b_s = pd.Series(float(b), index=a.index) if isinstance(b, (int, float)) else _s(b)
    a_s = _s(a)
    return ((a_s > b_s) & (a_s.shift(1) <= b_s.shift(1))).fillna(False)


def cross_down(a: pd.Series, b: pd.Series | float) -> pd.Series:
    b_s = pd.Series(float(b), index=a.index) if isinstance(b, (int, float)) else _s(b)
    a_s = _s(a)
    return ((a_s < b_s) & (a_s.shift(1) >= b_s.shift(1))).fillna(False)


def rolling_zscore(series: pd.Series, length: int = 20, clip: float = 4.0) -> pd.Series:
    n = max(3, int(length))
    s = _s(series)
    mu = s.rolling(n, min_periods=n).mean()
    sd = s.rolling(n, min_periods=n).std(ddof=1).replace(0.0, np.nan)
    return ((s - mu) / sd).clip(-abs(clip), abs(clip))


def _compute_five_pillar_series(
    df: pd.DataFrame,
    c: pd.Series,
    h: pd.Series,
    l: pd.Series,
    v: pd.Series,
    rets: pd.Series,
    illiq_raw_s: pd.Series,
) -> Dict[str, pd.Series]:
    """Strictly causal 5-Pillar modern strategy primitives (zero look-ahead, prefix-invariant):
    1. Price formation: `orderflow_absorption_20d`, `dist_vwap_20`
    2. Liquidity change: `liquidity_improvement_20d` (shrinking vs spiking Amihud impact)
    3. Market state: `efficiency_ratio_20d` (Kaufman ER), `vol_compression_ratio` (vol_10 / vol_60)
    4. Payoff asymmetry: `upside_downside_vol_ratio` (20d upside vs downside semi-deviation)
    5. Opportunity quality: `setup_quality_score` ([0, 100] causal confluence gate)
    """
    rng = (h - l).replace(0.0, np.nan)
    clv = (((c - l) - (h - c)) / rng).fillna(0.0)
    vol_ma20 = v.rolling(20, min_periods=10).mean().replace(0.0, np.nan)
    rel_vol = (v / vol_ma20).clip(0.0, 4.0).fillna(1.0)
    absorption_20 = (clv * rel_vol).rolling(20, min_periods=10).mean()

    vwap_20 = rolling_vwap(df, 20)
    dist_vwap_20 = (c / vwap_20.replace(0.0, np.nan)) - 1.0

    illiq_10 = illiq_raw_s.rolling(10, min_periods=5).mean()
    illiq_60 = illiq_raw_s.rolling(60, min_periods=20).mean()
    liq_ratio = (illiq_60 + 1e-9) / (illiq_10 + 1e-9)
    liq_improve_20 = pd.Series(
        np.log(liq_ratio.clip(lower=1e-6)),
        index=df.index,
        dtype=float,
    ).where(illiq_10.notna() & illiq_60.notna(), np.nan).clip(-3.0, 3.0)

    net_move_20 = (c - c.shift(20)).abs()
    path_sum_20 = c.diff().abs().rolling(20, min_periods=20).sum().replace(0.0, np.nan)
    er_20 = (net_move_20 / path_sum_20).clip(0.0, 1.0)

    vol_10_raw = rets.rolling(10, min_periods=5).std(ddof=1)
    vol_60_raw = rets.rolling(60, min_periods=20).std(ddof=1).replace(0.0, np.nan)
    vol_comp = (vol_10_raw / vol_60_raw).clip(0.1, 4.0)

    up_sq = (rets.clip(lower=0.0) ** 2).rolling(20, min_periods=10).mean()
    dn_sq = (rets.clip(upper=0.0) ** 2).rolling(20, min_periods=10).mean()
    ud_vol_ratio = (np.sqrt(up_sq) / np.sqrt(dn_sq + 1e-10)).where(
        up_sq.notna() & dn_sq.notna(), np.nan
    ).clip(0.2, 5.0)

    q_er = (er_20 / 0.50).clip(0.0, 1.0) * 25.0
    q_abs = ((absorption_20 + 0.45) / 0.95).clip(0.0, 1.0) * 25.0
    q_liq = ((liq_improve_20.fillna(0.0) + 0.60) / 1.40).clip(0.0, 1.0) * 25.0
    q_asym = ((ud_vol_ratio - 0.65) / 0.95).clip(0.0, 1.0) * 25.0
    setup_quality = (q_er + q_abs + q_liq + q_asym).where(
        er_20.notna() & absorption_20.notna() & ud_vol_ratio.notna(), np.nan
    ).clip(0.0, 100.0)

    return {
        "orderflow_absorption_20d": absorption_20,
        "dist_vwap_20": dist_vwap_20,
        "liquidity_improvement_20d": liq_improve_20,
        "efficiency_ratio_20d": er_20,
        "vol_compression_ratio": vol_comp,
        "upside_downside_vol_ratio": ud_vol_ratio,
        "setup_quality_score": setup_quality,
    }


def extract_snapshot_features(df: pd.DataFrame, fundamentals: Dict[str, Any] | None = None) -> Dict[str, float]:
    """Compute standardized latest-bar features for DSL cross-sectional screening & ranking."""
    if df is None or len(df) < 5:
        return {}
    c = _s(df["close"])
    o = _s(df["open"])
    h = _s(df["high"])
    l = _s(df["low"])
    v = _s(df["volume"]).fillna(0.0) if "volume" in df.columns else pd.Series(0.0, index=df.index)
    last_c = float(c.iloc[-1])
    if not math.isfinite(last_c) or last_c <= 0:
        return {}

    def _last(ser: pd.Series) -> float:
        if ser is None or len(ser) == 0:
            return float("nan")
        val = float(ser.iloc[-1])
        return val if math.isfinite(val) else float("nan")

    def _ret(days: int) -> float:
        if len(c) <= days:
            return float("nan")
        prev = float(c.iloc[-(days + 1)])
        if not math.isfinite(prev) or prev <= 0:
            return float("nan")
        return (last_c / prev) - 1.0

    rets = c.pct_change()
    vol_20 = _last(rets.rolling(20, min_periods=10).std(ddof=1) * math.sqrt(252.0))
    sma_20 = _last(sma(c, 20))
    sma_50 = _last(sma(c, 50))
    sma_200 = _last(sma(c, 200))
    ema_12 = _last(ema(c, 12))
    ema_26 = _last(ema(c, 26))
    rsi_14 = _last(rsi(c, 14))
    atr_14 = _last(atr(df, 14))
    adx_map = adx(df, 14)
    bb = bollinger_bands(c, 20, 2.0)
    macd_map = macd(c)
    cmf_20 = _last(cmf(df, 20))
    vr_5_20 = _last(volume_ratio(df, 5, 20))
    vr_1_20 = _last(volume_ratio(df, 1, 20))
    peak_60 = float(h.tail(min(60, len(h))).max())
    dd_60 = (peak_60 - last_c) / peak_60 if peak_60 > 0 else float("nan")
    peak_252 = float(h.tail(min(252, len(h))).max())
    dist_high_252 = ((last_c - peak_252) / peak_252) if (len(h) >= 20 and peak_252 > 0) else float("nan")
    illiq_raw = (rets.abs() / (c * v).replace(0.0, np.nan)) * 1e8
    amihud_20 = _last(illiq_raw.rolling(20, min_periods=10).mean())
    pillar_s = _compute_five_pillar_series(df, c, h, l, v, rets, illiq_raw)

    feats: Dict[str, float] = {
        "open": float(o.iloc[-1]),
        "high": float(h.iloc[-1]),
        "low": float(l.iloc[-1]),
        "close": last_c,
        "volume": float(v.iloc[-1]),
        "dollar_vol": float(last_c * float(v.iloc[-1])),
        "ret_1d": _ret(1),
        "ret_5d": _ret(5),
        "ret_10d": _ret(10),
        "ret_20d": _ret(20),
        "ret_60d": _ret(60),
        "ret_120d": _ret(120),
        "volatility_20d": vol_20,
        "sma_20": sma_20,
        "sma_50": sma_50,
        "sma_200": sma_200,
        "ema_12": ema_12,
        "ema_26": ema_26,
        "dist_sma_20": (last_c / sma_20 - 1.0) if math.isfinite(sma_20) and sma_20 > 0 else float("nan"),
        "dist_sma_50": (last_c / sma_50 - 1.0) if math.isfinite(sma_50) and sma_50 > 0 else float("nan"),
        "dist_high_252d": dist_high_252,
        "rsi_14": rsi_14,
        "atr_14": atr_14,
        "atr_pct": (atr_14 / last_c) if math.isfinite(atr_14) and last_c > 0 else float("nan"),
        "adx_14": _last(adx_map["adx"]),
        "macd_hist": _last(macd_map["hist"]),
        "bb_width": _last(bb["width"]),
        "bb_pct_b": _last(bb["pct_b"]),
        "cmf_20": cmf_20,
        "volume_ratio_5_20": vr_5_20,
        "volume_ratio_1_20": vr_1_20,
        "amihud_20d": amihud_20,
        "drawdown_60d": dd_60,
        **{k: _last(ser) for k, ser in pillar_s.items()},
    }

    if fundamentals:
        for k_src, k_dst in (
            ("pe_ratio", "pe_ratio"),
            ("trailingPE", "pe_ratio"),
            ("pb_ratio", "pb_ratio"),
            ("priceToBook", "pb_ratio"),
            ("roe", "roe_ttm"),
            ("returnOnEquity", "roe_ttm"),
            ("revenue_growth", "revenue_growth"),
            ("revenueGrowth", "revenue_growth"),
            ("market_cap", "market_cap"),
            ("marketCap", "market_cap"),
            ("dividend_yield", "dividend_yield"),
        ):
            raw_v = fundamentals.get(k_src)
            if k_dst not in feats and raw_v is not None and not isinstance(raw_v, bool):
                try:
                    fv = float(raw_v)
                    if math.isfinite(fv):
                        feats[k_dst] = fv
                except (TypeError, ValueError):
                    pass
    return feats


def extract_causal_feature_panel(
    df: pd.DataFrame,
    *,
    fundamentals: Optional[Dict[str, Any]] = None,
) -> pd.DataFrame:
    """Compute a strictly causal T x F feature DataFrame matching `extract_snapshot_features`.

    Every column at row `t` depends ONLY on OHLCV data in `0..t` (zero look-ahead).
    Precomputing this panel once per symbol makes multi-year cross-sectional DSL backtesting
    and Walk-Forward parameter evolution 50-100x faster while remaining mathematically identical
    to prefix-truncated `extract_snapshot_features(df.iloc[:t+1])`.
    """
    if df is None or df.empty:
        return pd.DataFrame()

    o = pd.to_numeric(df["open"], errors="coerce").astype(float)
    h = pd.to_numeric(df["high"], errors="coerce").astype(float)
    l = pd.to_numeric(df["low"], errors="coerce").astype(float)
    c = pd.to_numeric(df["close"], errors="coerce").astype(float)
    v = (
        pd.to_numeric(df["volume"], errors="coerce").fillna(0.0).astype(float)
        if "volume" in df.columns
        else pd.Series(0.0, index=df.index, dtype=float)
    )

    def _causal_ret(days: int) -> pd.Series:
        prev = c.shift(days).replace(0.0, np.nan)
        return (c / prev) - 1.0

    rets = c.pct_change()
    vol_20 = rets.rolling(20, min_periods=10).std(ddof=1) * math.sqrt(252.0)
    sma_20_s = sma(c, 20)
    sma_50_s = sma(c, 50)
    sma_200_s = sma(c, 200)
    ema_12_s = ema(c, 12)
    ema_26_s = ema(c, 26)
    rsi_14_s = rsi(c, 14)
    atr_14_s = atr(df, 14)
    adx_map = adx(df, 14)
    bb = bollinger_bands(c, 20, 2.0)
    macd_map = macd(c)
    cmf_20_s = cmf(df, 20)
    vr_5_20_s = volume_ratio(df, 5, 20)
    vr_1_20_s = volume_ratio(df, 1, 20)
    peak_60 = h.rolling(60, min_periods=1).max().replace(0.0, np.nan)
    dd_60 = (peak_60 - c) / peak_60
    peak_252 = h.rolling(252, min_periods=20).max().replace(0.0, np.nan)
    dist_high_252_s = (c - peak_252) / peak_252
    illiq_raw_s = (rets.abs() / (c * v).replace(0.0, np.nan)) * 1e8
    amihud_20_s = illiq_raw_s.rolling(20, min_periods=10).mean()
    pillar_s = _compute_five_pillar_series(df, c, h, l, v, rets, illiq_raw_s)

    panel_data: Dict[str, pd.Series] = {
        "open": o,
        "high": h,
        "low": l,
        "close": c,
        "volume": v,
        "dollar_vol": c * v,
        "ret_1d": _causal_ret(1),
        "ret_5d": _causal_ret(5),
        "ret_10d": _causal_ret(10),
        "ret_20d": _causal_ret(20),
        "ret_60d": _causal_ret(60),
        "ret_120d": _causal_ret(120),
        "volatility_20d": vol_20,
        "sma_20": sma_20_s,
        "sma_50": sma_50_s,
        "sma_200": sma_200_s,
        "ema_12": ema_12_s,
        "ema_26": ema_26_s,
        "dist_sma_20": (c / sma_20_s.replace(0.0, np.nan)) - 1.0,
        "dist_sma_50": (c / sma_50_s.replace(0.0, np.nan)) - 1.0,
        "dist_high_252d": dist_high_252_s,
        "rsi_14": rsi_14_s,
        "atr_14": atr_14_s,
        "atr_pct": atr_14_s / c.replace(0.0, np.nan),
        "adx_14": adx_map["adx"],
        "macd_hist": macd_map["hist"],
        "bb_width": bb["width"],
        "bb_pct_b": bb["pct_b"],
        "cmf_20": cmf_20_s,
        "volume_ratio_5_20": vr_5_20_s,
        "volume_ratio_1_20": vr_1_20_s,
        "amihud_20d": amihud_20_s,
        "drawdown_60d": dd_60,
        **pillar_s,
    }
    panel = pd.DataFrame(panel_data, index=df.index)
    panel = panel.replace([np.inf, -np.inf], np.nan)

    if fundamentals:
        for k_src, k_dst in (
            ("pe_ratio", "pe_ratio"),
            ("trailingPE", "pe_ratio"),
            ("pb_ratio", "pb_ratio"),
            ("priceToBook", "pb_ratio"),
            ("roe", "roe_ttm"),
            ("returnOnEquity", "roe_ttm"),
            ("revenue_growth", "revenue_growth"),
            ("revenueGrowth", "revenue_growth"),
            ("market_cap", "market_cap"),
            ("marketCap", "market_cap"),
            ("dividend_yield", "dividend_yield"),
        ):
            raw_v = fundamentals.get(k_src)
            if k_dst not in panel.columns and raw_v is not None and not isinstance(raw_v, bool):
                try:
                    fv = float(raw_v)
                    if math.isfinite(fv):
                        panel[k_dst] = fv
                except (TypeError, ValueError):
                    pass
    return panel

