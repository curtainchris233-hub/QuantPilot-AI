"""Compatibility layer over `quant_core.indicators` (the only indicator implementation).

Historically this module was a second, independent indicator library: its RSI seeded
Wilder smoothing with a NaN->0 first delta while `strategy_lab/indicators.py` seeded
differently, so the same symbol produced RSI values up to 13-15 points apart depending
on which page/engine asked. ATR had three definitions across the repo and MACD hist
differed by a factor of two.

Every number now comes from quant_core. This module keeps the historical function
names and dict shapes so existing callers (signal registry, DSL feature panel, portfolio
backtester) keep working without their own math.
"""

from __future__ import annotations

import math
from typing import Dict, Tuple

import numpy as np
import pandas as pd


from quant_core.indicators import (  # noqa: F401  canonical implementations re-exported
    adx,
    atr,
    bollinger_bands,
    cmf,
    cross_down,
    cross_up,
    donchian_channel,
    ema,
    hma,
    kdj,
    keltner_channels,
    macd,
    obv,
    rolling_vwap,
    rolling_zscore,
    rsi,
    sma,
    supertrend,
    true_range,
    ttm_squeeze,
    volume_ratio,
    wma,
)


def _s(values: pd.Series) -> pd.Series:
    return pd.to_numeric(values, errors="coerce").astype(float)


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

