"""Deterministic technical & risk indicator computation engine.

Design guarantees (MD-11, SC-5):
- ZERO synthetic defaults: when history is insufficient or an input is missing,
  affected metrics are returned as `None` (never fabricated as `0.025`, `0.25`,
  `50.0`, `1.0`, or `close * 0.95`).
- Flat-price RSI guard: when 14-day avg gain == 0 and avg loss == 0, RSI-14 is
  50.0 (neutral), NEVER 100.0.
- Price-normalized MACD (SC-5): alongside raw MACD values, computes scale-invariant
  `macd_dif_pct`, `macd_dea_pct`, `macd_hist_pct`, and `macd_bullish` so a $2
  stock and a $2000 stock with identical percentage series yield identical signals.
- Strictly finite outputs: any NaN or Inf is converted to `None`.
- **Single source of truth**: SMA / Wilder-RSI / Wilder-ATR / MACD / ADX / BOLL / OBV
  are delegated to `quant_core.indicators` (the platform's only indicator implementation).
  `ta` remains only for Stochastic %K, which has no `quant_core` equivalent yet.
- MACD histogram convention: the data layer returns the canonical `hist = dif - dea`
  (×1). Chinese charting software displays ×2; consumers that were calibrated on the
  ×2 scale (e.g. `scoring.timing`) convert explicitly at the formula boundary via
  `macd_hist_pct * 2`, and `macd_hist_display` exposes the ×2 value for display.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd
import ta

from adapters.vibe_research_adapter import vibe_research_adapter
from quant_core import indicators as QI


def _clean_num(val: Any, digits: int = 4) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return round(f, digits) if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _bar_to_dict(bar: Any) -> Optional[Dict[str, Any]]:
    if isinstance(bar, dict):
        d = bar
    elif hasattr(bar, "model_dump") and callable(bar.model_dump):
        d = bar.model_dump()
    else:
        return None
    close = _clean_num(d.get("close"), digits=8)
    if close is None or close <= 0:
        return None
    open_v = _clean_num(d.get("open"), digits=8)
    high_v = _clean_num(d.get("high"), digits=8)
    low_v = _clean_num(d.get("low"), digits=8)
    vol_v = _clean_num(d.get("volume"), digits=4)
    return {
        "date": str(d.get("date")) if d.get("date") is not None else None,
        "open": open_v if (open_v is not None and open_v > 0) else close,
        "high": high_v if (high_v is not None and high_v > 0) else close,
        "low": low_v if (low_v is not None and low_v > 0) else close,
        "close": close,
        "volume": vol_v if (vol_v is not None and vol_v >= 0) else None,
        "_has_hl": high_v is not None and high_v > 0 and low_v is not None and low_v > 0,
    }


def _empty_snapshot(bars_count: int = 0) -> Dict[str, Any]:
    return {
        "last_date": None,
        "bars_count": bars_count,
        "insufficient_data": True,
        "last_close": None,
        "close": None,
        "ma5": None,
        "ma20": None,
        "ma50": None,
        "ma60": None,
        "ma120": None,
        "ma20_above_ma60": None,
        "full_bull_alignment": None,
        "return_5d": None,
        "return_20d": None,
        "return_60d": None,
        "return_120d": None,
        "rsi_14": None,
        "macd_dif": None,
        "macd_dea": None,
        "macd_hist": None,
        "macd_hist_display": None,
        "macd_dif_pct": None,
        "macd_dea_pct": None,
        "macd_hist_pct": None,
        "macd_hist_prev_pct": None,
        "macd_bullish": None,
        "volume_ratio_20d": None,
        "atr_14": None,
        "atr_pct": None,
        "adx_14": None,
        "bb_width_pct": None,
        "stoch_k": None,
        "obv_slope_20d": None,
        "annual_volatility_60d": None,
        "max_drawdown_252d": None,
        "high_52w": None,
        "low_52w": None,
        "dist_from_52w_high": None,
        "support_20d": None,
        "resistance_20d": None,
        "relative_strength_60d": None,
        "vr_calc_verified": False,
    }


def compute_technical_indicators(
    bars: Sequence[Any],
    benchmark_bars: Optional[Sequence[Any]] = None,
) -> Dict[str, Any]:
    """Compute deterministic technical, momentum, trend, volume, ATR & risk metrics.

    Never fabricates synthetic defaults when bars are empty or short; any metric
    lacking sufficient history is explicitly returned as `None`.
    """
    cleaned = [row for b in (bars or []) if (row := _bar_to_dict(b)) is not None]
    n = len(cleaned)
    if n == 0:
        return _empty_snapshot(0)

    df = pd.DataFrame(cleaned)
    close = df["close"].astype(float)
    high = df["high"].astype(float)
    low = df["low"].astype(float)
    has_hl = bool(df["_has_hl"].all())
    last_close = float(close.iloc[-1])
    last_date = df["date"].iloc[-1]

    def _ma(length: int) -> Optional[float]:
        """Last SMA from quant_core (NaN warmup -> None; never a fabricated default)."""
        if n < length:
            return None
        return _clean_num(float(QI.sma(close, length).iloc[-1]))

    ma5 = _ma(5)
    ma20 = _ma(20)
    ma50 = _ma(50)
    ma60 = _ma(60)
    ma120 = _ma(120)

    def _ret(lookback: int) -> Optional[float]:
        if n <= lookback:
            return None
        prev = float(close.iloc[-1 - lookback])
        if prev <= 0:
            return None
        return _clean_num((last_close - prev) / prev, 6)

    ret_5d = _ret(5)
    ret_20d = _ret(20) if n > 20 else (_ret(n - 1) if n >= 20 else None)
    ret_60d = _ret(60)
    ret_120d = _ret(120)

    # RSI-14: Wilder smoothing from quant_core (flat -> 50, pure up -> 100, pure down -> 0).
    # 2026-12: 由本模块的 SMA/Cutler 口径改为全平台统一的 Wilder 口径，
    # 同一序列与 engine/indicators_builtin、strategy_lab、前端 trendHelpers 完全一致。
    rsi_14: Optional[float] = None
    if n >= 15:
        rsi_series = QI.rsi(close, 14)
        rsi_14 = _clean_num(float(rsi_series.iloc[-1]), 2)

    # MACD (12, 26, 9) from quant_core. Convention: hist = dif - dea (×1, canonical).
    # `macd_hist_display` = 2 × hist（国内行情软件展示习惯），仅供展示，不参与打分。
    macd_dif: Optional[float] = None
    macd_dea: Optional[float] = None
    macd_hist: Optional[float] = None
    macd_hist_display: Optional[float] = None
    macd_dif_pct: Optional[float] = None
    macd_dea_pct: Optional[float] = None
    macd_hist_pct: Optional[float] = None
    macd_hist_prev_pct: Optional[float] = None
    macd_bullish: Optional[bool] = None
    # quant_core 的 MACD 预热：EMA(26) 到第 26 根才有效，DEA(9) 再要 9 个有效 DIF，
    # 所以 dif/dea 需要 >=26 根、hist 需要 >=34 根。样本不足时如实返回 None（NaN→None），
    # 不用"半预热"的递推值冒充结果。
    if n >= 26 and last_close > 0:
        macd_out = QI.macd(close, 12, 26, 9)
        dif = macd_out["macd"]
        dea = macd_out["signal"]
        hist = macd_out["hist"]

        raw_dif = float(dif.iloc[-1])
        raw_dea = float(dea.iloc[-1])
        raw_hist = float(hist.iloc[-1])
        raw_hist_display = raw_hist * 2.0
        prev_close_val = float(close.iloc[-2]) if n >= 2 else last_close
        raw_hist_prev = float(hist.iloc[-2]) * 2.0 if n >= 2 else raw_hist_display

        macd_dif = _clean_num(raw_dif, 4)
        macd_dea = _clean_num(raw_dea, 4)
        macd_hist = _clean_num(raw_hist, 4)
        macd_hist_display = _clean_num(raw_hist_display, 4)
        macd_dif_pct = _clean_num(raw_dif / last_close, 6)
        macd_dea_pct = _clean_num(raw_dea / last_close, 6)
        macd_hist_pct = _clean_num(raw_hist / last_close, 6)
        macd_hist_prev_pct = (
            _clean_num(raw_hist_prev / prev_close_val, 6) if prev_close_val > 0 else None
        )
        if macd_dif_pct is not None and macd_dea_pct is not None and macd_hist_pct is not None:
            prev_cmp = macd_hist_prev_pct if macd_hist_prev_pct is not None else macd_hist_pct
            macd_bullish = bool(macd_dif_pct > macd_dea_pct and macd_hist_pct >= prev_cmp)

    # Volume dynamics (5d avg vs 20d avg) from quant_core.volume_ratio; clipped to [0, 20].
    volume_ratio_20d: Optional[float] = None
    if n >= 20 and df["volume"].notna().all():
        vol = df["volume"].astype(float)
        vol_20 = float(vol.tail(20).mean())
        if math.isfinite(vol_20) and vol_20 > 0:
            vr_val = float(QI.volume_ratio(df, 5, 20).iloc[-1])
            volume_ratio_20d = _clean_num(vr_val, 4)

    # ATR-14: Wilder smoothing from quant_core (同一序列与 trend/chanlun、参数字段共用口径).
    # 2026-12: 由本模块的 SMA(TR) 口径改为全平台统一的 Wilder 口径。
    atr_14: Optional[float] = None
    atr_pct: Optional[float] = None
    if n >= 14 and has_hl:
        atr_val = _clean_num(float(QI.atr(df, 14).iloc[-1]), 4)
        if atr_val is not None and last_close > 0:
            atr_14 = atr_val
            atr_pct = _clean_num(atr_val / last_close, 6)

    # Institutional TA metrics. ADX / BOLL / OBV now delegate to quant_core (数值与原
    # `ta` 实现逐位一致，见 tests/test_phase0_indicator_consistency.py)；仅 Stochastic %K
    # 在 quant_core 尚无等价实现，继续使用 `ta`（已标注，待后续收敛）。
    adx_14: Optional[float] = None
    bb_width_pct: Optional[float] = None
    stoch_k: Optional[float] = None
    obv_slope_20d: Optional[float] = None

    if n >= 28 and has_hl:
        adx_14 = _clean_num(float(QI.adx(df, 14)["adx"].iloc[-1]), 2)

    if n >= 20 and last_close > 0:
        # quant_core width = (upper - lower) / mid（比率）；历史字段 `bb_width_pct` 是百分数。
        bb_width_pct = _clean_num(float(QI.bollinger_bands(close, 20, 2.0)["width"].iloc[-1]) * 100.0, 4)

    if n >= 16 and has_hl:
        try:
            stoch_s = ta.momentum.StochasticOscillator(
                high=high, low=low, close=close, window=14, smooth_window=3
            ).stoch()
            stoch_k = _clean_num(stoch_s.iloc[-1], 2)
        except Exception:
            stoch_k = None

    if n >= 21 and df["volume"].notna().all():
        vol_s = df["volume"].astype(float)
        vol_sum_20 = float(vol_s.tail(20).sum())
        if vol_sum_20 > 0:
            obv_s = QI.obv(df)
            obv_diff = float(obv_s.iloc[-1] - obv_s.iloc[-20])
            obv_slope_20d = _clean_num(obv_diff / max(vol_sum_20, 1.0), 6)

    # Annualized 60d Volatility (strictly requires >= 10 daily returns; None otherwise)
    daily_rets = close.pct_change().dropna()
    annual_vol_60d: Optional[float] = None
    if len(daily_rets) >= 10:
        vol_window = daily_rets.tail(min(60, len(daily_rets)))
        annual_vol_60d = _clean_num(float(vol_window.std(ddof=1)) * math.sqrt(252.0), 6)

    # 252d Max Drawdown (real 0.0 when monotonically non-decreasing; None if < 2 bars)
    max_drawdown_252d: Optional[float] = None
    if n >= 2:
        dd_window = close.tail(min(252, n))
        running_peak = dd_window.cummax()
        drawdowns = (dd_window - running_peak) / running_peak
        raw_dd = abs(float(drawdowns.min()))
        max_drawdown_252d = _clean_num(raw_dd, 6)

    # 52W High / Low & distance from 52W High (real 0.0 when at 52W high)
    high_52w: Optional[float] = None
    low_52w: Optional[float] = None
    dist_52w_high: Optional[float] = None
    if n >= 20:
        h52 = float(high.tail(min(252, n)).max())
        l52 = float(low.tail(min(252, n)).min())
        if math.isfinite(h52) and h52 > 0:
            high_52w = round(h52, 4)
            dist_52w_high = _clean_num((last_close - h52) / h52, 6)
        if math.isfinite(l52) and l52 > 0:
            low_52w = round(l52, 4)

    support_20d = _clean_num(float(low.tail(20).min()), 4) if n >= 20 else None
    resistance_20d = _clean_num(float(high.tail(20).max()), 4) if n >= 20 else None

    # 60D Relative Strength vs market benchmark
    rel_strength_60d: Optional[float] = None
    if benchmark_bars and ret_60d is not None:
        clean_bench = [row for b in benchmark_bars if (row := _bar_to_dict(b)) is not None]
        if len(clean_bench) > 60:
            b_prev = clean_bench[-61]["close"]
            b_last = clean_bench[-1]["close"]
            if b_prev > 0:
                bench_ret_60d = (b_last - b_prev) / b_prev
                rel_strength_60d = _clean_num(ret_60d - bench_ret_60d, 6)

    vr_check = None
    if n >= 20 and vibe_research_adapter.mounted:
        vr_check = vibe_research_adapter.compute_vr_indicators(
            [
                {
                    "date": r["date"],
                    "open": r["open"],
                    "high": r["high"],
                    "low": r["low"],
                    "close": r["close"],
                    "volume": r["volume"] if r["volume"] is not None else 0.0,
                }
                for r in cleaned[-120:]
            ]
        )

    ma20_above_ma60: Optional[bool] = (
        bool(ma20 > ma60) if (ma20 is not None and ma60 is not None) else None
    )
    full_bull_alignment: Optional[bool] = (
        bool(last_close > ma5 > ma20 > ma60)
        if (ma5 is not None and ma20 is not None and ma60 is not None)
        else None
    )

    return {
        "last_date": last_date,
        "bars_count": n,
        "insufficient_data": n < 20,
        "last_close": round(last_close, 4),
        "close": round(last_close, 4),
        "ma5": ma5,
        "ma20": ma20,
        "ma50": ma50,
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
        "macd_hist_display": macd_hist_display,
        "macd_dif_pct": macd_dif_pct,
        "macd_dea_pct": macd_dea_pct,
        "macd_hist_pct": macd_hist_pct,
        "macd_hist_prev_pct": macd_hist_prev_pct,
        "macd_bullish": macd_bullish,
        "volume_ratio_20d": volume_ratio_20d,
        "atr_14": atr_14,
        "atr_pct": atr_pct,
        "adx_14": adx_14,
        "bb_width_pct": bb_width_pct,
        "stoch_k": stoch_k,
        "obv_slope_20d": obv_slope_20d,
        "annual_volatility_60d": annual_vol_60d,
        "max_drawdown_252d": max_drawdown_252d,
        "high_52w": high_52w,
        "low_52w": low_52w,
        "dist_from_52w_high": dist_52w_high,
        "support_20d": support_20d,
        "resistance_20d": resistance_20d,
        "relative_strength_60d": rel_strength_60d,
        "vr_calc_verified": vr_check is not None,
    }


# Alias preserving naming compatibility with dormant app/services/indicators.py
compute_technical_snapshot = compute_technical_indicators
