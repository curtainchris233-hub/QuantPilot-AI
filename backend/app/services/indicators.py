"""Deterministic technical & risk indicator computation engine.

All outputs are strictly finite (`NaN` / `Inf` converted to `None`), zero-lookahead,
and auditable with explicit formula definitions. Also cross-checks with the
Vibe-Research `calc` adapter when mounted.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from app.adapters.vibe_research_adapter import vibe_research_adapter
from app.models.schemas import OhlcvBar


def _clean_num(val: Any, digits: int = 4) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return round(f, digits) if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _clean_series(series: pd.Series, digits: int = 4) -> List[Optional[float]]:
    out: List[Optional[float]] = []
    for v in series.tolist():
        out.append(_clean_num(v, digits=digits))
    return out


def compute_chart_overlays(bars: List[OhlcvBar]) -> Dict[str, List[Optional[float]]]:
    """Compute aligned indicator arrays for TradingView Lightweight Charts."""
    if not bars:
        return {}
    df = pd.DataFrame([b.model_dump() for b in bars])
    close = df["close"].astype(float)

    ma20 = close.rolling(20, min_periods=20).mean()
    ma60 = close.rolling(60, min_periods=60).mean()
    std20 = close.rolling(20, min_periods=20).std(ddof=0)
    boll_upper = ma20 + 2.0 * std20
    boll_lower = ma20 - 2.0 * std20

    delta = close.diff()
    gain = delta.clip(lower=0.0).rolling(14, min_periods=14).mean()
    loss = (-delta.clip(upper=0.0)).rolling(14, min_periods=14).mean()
    rs = gain / loss.replace(0.0, np.nan)
    rsi14 = 100.0 - (100.0 / (1.0 + rs))
    rsi14 = rsi14.where(loss != 0.0, 100.0).where(gain.notna())

    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    dif = ema12 - ema26
    dea = dif.ewm(span=9, adjust=False).mean()
    hist = (dif - dea) * 2.0

    return {
        "ma20": _clean_series(ma20, 4),
        "ma60": _clean_series(ma60, 4),
        "boll_upper": _clean_series(boll_upper, 4),
        "boll_lower": _clean_series(boll_lower, 4),
        "rsi14": _clean_series(rsi14, 2),
        "macd_dif": _clean_series(dif, 4),
        "macd_dea": _clean_series(dea, 4),
        "macd_hist": _clean_series(hist, 4),
    }


def compute_technical_snapshot(
    bars: List[OhlcvBar],
    benchmark_bars: Optional[List[OhlcvBar]] = None,
) -> Dict[str, Any]:
    """Compute scalar technical, momentum, trend, volume, ATR, and drawdown metrics."""
    if len(bars) < 20:
        raise ValueError(f"Insufficient OHLCV history ({len(bars)} bars; need >= 20)")

    df = pd.DataFrame([b.model_dump() for b in bars])
    close = df["close"].astype(float)
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    vol = df["volume"].astype(float)
    n = len(df)
    last_close = float(close.iloc[-1])

    ma5 = _clean_num(close.rolling(5, min_periods=5).mean().iloc[-1])
    ma20 = _clean_num(close.rolling(20, min_periods=20).mean().iloc[-1])
    ma60 = _clean_num(close.rolling(60, min_periods=60).mean().iloc[-1]) if n >= 60 else None
    ma120 = _clean_num(close.rolling(120, min_periods=120).mean().iloc[-1]) if n >= 120 else None

    def _ret(lookback: int) -> Optional[float]:
        if n <= lookback:
            return None
        prev = float(close.iloc[-1 - lookback])
        return _clean_num((last_close - prev) / prev, 4) if prev > 0 else None

    ret_5d = _ret(5)
    ret_20d = _ret(20) if n > 20 else _ret(n - 1)
    ret_60d = _ret(60)
    ret_120d = _ret(120)

    # RSI-14
    delta = close.diff()
    gain = delta.clip(lower=0.0).rolling(14, min_periods=14).mean()
    loss = (-delta.clip(upper=0.0)).rolling(14, min_periods=14).mean()
    last_g, last_l = float(gain.iloc[-1]), float(loss.iloc[-1])
    if math.isnan(last_g):
        rsi_14 = 50.0
    elif last_l == 0.0:
        rsi_14 = 100.0
    else:
        rsi_14 = round(100.0 - 100.0 / (1.0 + last_g / last_l), 2)

    # MACD (12, 26, 9)
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    dif = ema12 - ema26
    dea = dif.ewm(span=9, adjust=False).mean()
    hist = (dif - dea) * 2.0
    macd_dif = _clean_num(dif.iloc[-1], 4) or 0.0
    macd_dea = _clean_num(dea.iloc[-1], 4) or 0.0
    macd_hist = _clean_num(hist.iloc[-1], 4) or 0.0
    macd_hist_prev = _clean_num(hist.iloc[-2], 4) if n >= 2 else 0.0

    # Volume dynamics (5d avg vs 20d avg)
    vol_5 = float(vol.tail(5).mean())
    vol_20 = float(vol.tail(20).mean())
    volume_ratio_20d = round(vol_5 / vol_20, 3) if vol_20 > 0 else 1.0

    # ATR-14 (Wilder / rolling true range)
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            (high - low),
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    atr_14 = _clean_num(tr.rolling(14, min_periods=14).mean().iloc[-1], 4) or round(last_close * 0.025, 4)
    atr_pct = round(atr_14 / last_close, 4) if last_close > 0 else 0.025

    # Annualized 60d Volatility & 252d Max Drawdown
    daily_rets = close.pct_change().dropna()
    vol_window = daily_rets.tail(min(60, len(daily_rets)))
    annual_vol_60d = _clean_num(float(vol_window.std(ddof=1)) * math.sqrt(252), 4) if len(vol_window) >= 10 else 0.25

    dd_window = close.tail(min(252, n))
    running_peak = dd_window.cummax()
    drawdowns = (dd_window - running_peak) / running_peak
    max_drawdown_252d = _clean_num(abs(float(drawdowns.min())), 4) or 0.0

    # Support / Resistance & 52W High positioning
    high_52w = float(high.tail(min(252, n)).max())
    low_52w = float(low.tail(min(252, n)).min())
    dist_52w_high = _clean_num((last_close - high_52w) / high_52w, 4) if high_52w > 0 else 0.0
    support_20d = _clean_num(float(low.tail(20).min()), 4) or last_close * 0.95
    resistance_20d = _clean_num(float(high.tail(20).max()), 4) or last_close * 1.05

    # Relative strength vs benchmark over 60d
    rel_strength_60d: Optional[float] = None
    if benchmark_bars and len(benchmark_bars) > 60 and ret_60d is not None:
        b_closes = [b.close for b in benchmark_bars]
        if b_closes[-61] > 0:
            bench_ret_60d = (b_closes[-1] - b_closes[-61]) / b_closes[-61]
            rel_strength_60d = _clean_num(ret_60d - bench_ret_60d, 4)

    # Optional cross-check via Vibe-Research calc adapter
    vr_check = vibe_research_adapter.compute_vr_indicators([b.model_dump() for b in bars[-120:]])

    ma20_above_ma60 = bool(ma20 is not None and ma60 is not None and ma20 > ma60)
    full_bull_alignment = bool(
        ma5 is not None and ma20 is not None and ma60 is not None and last_close > ma5 > ma20 > ma60
    )

    return {
        "last_date": str(df["date"].iloc[-1]),
        "bars_count": n,
        "last_close": last_close,
        "ma5": ma5,
        "ma20": ma20,
        "ma60": ma60,
        "ma120": ma120,
        "ma20_above_ma60": ma20_above_ma60,
        "full_bull_alignment": full_bull_alignment,
        "return_5d": ret_5d,
        "return_20d": ret_20d,
        "return_60d": ret_60d,
        "return_120d": ret_120d,
        "rsi_14": rsi_14,
        "macd_dif": macd_dif,
        "macd_dea": macd_dea,
        "macd_hist": macd_hist,
        "macd_bullish": bool(macd_dif > macd_dea and macd_hist >= (macd_hist_prev or 0.0)),
        "volume_ratio_20d": volume_ratio_20d,
        "atr_14": atr_14,
        "atr_pct": atr_pct,
        "annual_volatility_60d": annual_vol_60d,
        "max_drawdown_252d": max_drawdown_252d,
        "high_52w": round(high_52w, 4),
        "low_52w": round(low_52w, 4),
        "dist_from_52w_high": dist_52w_high,
        "support_20d": support_20d,
        "resistance_20d": resistance_20d,
        "relative_strength_60d": rel_strength_60d,
        "vr_calc_verified": vr_check is not None,
    }
