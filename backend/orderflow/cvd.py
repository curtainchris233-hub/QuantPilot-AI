"""Session-Anchored Cumulative Volume Delta (CVD) & Divergence Engine.

Strictly causal (zero look-ahead leakage):
- Session anchoring: intraday bars reset per trading day; daily bars reset per calendar
  month (`anchor="session"`) or accumulate continuously (`anchor="continuous"`).
- Classic Price/CVD Divergence: evaluated strictly on confirmed swing pivots (pivot at `p`
  emits ONLY at confirmation bar `p + pivot_right`).
- Absorption Divergence: rolling `window` bar price drift vs `ATR(14)` paired with
  statistically opposite rolling CVD drift z-score (`|z| >= z_threshold`), with per-side
  cooldown to suppress duplicate signals during one move.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Literal, Sequence, Tuple

import numpy as np
import pandas as pd

from quant_core import indicators as QI

AnchorMode = Literal["session", "continuous"]


def _session_key(bar: Dict[str, Any], is_intraday: bool) -> str:
    lbl = str(bar.get("label") or bar.get("date") or "")
    if is_intraday:
        return lbl[:10] if len(lbl) >= 10 else "day"
    # Monthly session reset keeps daily CVD interpretable across 3m–1y windows
    return lbl[:7] if len(lbl) >= 7 else "month"


def _compute_causal_atr(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period: int = 14) -> np.ndarray:
    """Causal Wilder ATR (single source: `quant_core.indicators.atr`).

    2026-12 重构：本模块原先是 `trend/chanlun.py` 同一份 ATR 的逐行拷贝（扩张均值预热 +
    TR 下限 close×0.001），与全平台 Wilder 定义最大相差 18.63%。现在直接用唯一真源；
    预热期返回 NaN，调用方必须显式判断有限性，不得用常量顶替。
    """
    n = len(closes)
    if n == 0:
        return np.zeros(0, dtype=np.float64)
    df = pd.DataFrame(
        {
            "high": np.asarray(highs, dtype=np.float64),
            "low": np.asarray(lows, dtype=np.float64),
            "close": np.asarray(closes, dtype=np.float64),
        }
    )
    return QI.atr(df, max(2, int(period))).to_numpy(dtype=np.float64)


def compute_cvd_and_divergences(
    bars: Sequence[Dict[str, Any]],
    *,
    is_intraday: bool = False,
    anchor: AnchorMode = "session",
    pivot_strength: int = 3,
    pivot_lookback_bars: int = 45,
    absorption_window: int = 5,
    absorption_min_atr_mult: float = 0.6,
    absorption_z_threshold: float = 1.5,
    absorption_cooldown: int = 5,
) -> Dict[str, Any]:
    """Compute session-anchored CVD series + causal classic & absorption divergence events."""
    n = len(bars)
    if n == 0:
        return {
            "anchor": anchor,
            "series": [],
            "divergences": [],
            "latest_cvd": 0.0,
            "session_net_delta": 0.0,
        }

    highs = np.array([float(b["high"]) for b in bars], dtype=np.float64)
    lows = np.array([float(b["low"]) for b in bars], dtype=np.float64)
    closes = np.array([float(b["close"]) for b in bars], dtype=np.float64)
    deltas = np.array([float(b.get("delta") or 0.0) for b in bars], dtype=np.float64)
    vols = np.array([float(b.get("volume") or 0.0) for b in bars], dtype=np.float64)

    cvd = np.empty(n, dtype=np.float64)
    session_keys: List[str] = []
    resets: List[bool] = []
    running = 0.0
    prev_sk = ""
    for i, b in enumerate(bars):
        sk = _session_key(b, is_intraday)
        is_reset = (anchor == "session") and (i == 0 or sk != prev_sk)
        if is_reset:
            running = float(deltas[i])
        else:
            running += float(deltas[i])
        cvd[i] = running
        session_keys.append(sk)
        resets.append(is_reset)
        prev_sk = sk

    atrs = _compute_causal_atr(highs, lows, closes, period=14)

    # 1. Strictly causal Classic Price vs CVD Divergence at confirmed swing pivots
    # Pivot `p` is confirmed strictly at bar `c_idx = p + k`, using ONLY bars `<= c_idx`.
    k = max(2, int(pivot_strength))
    divergences: List[Dict[str, Any]] = []
    confirmed_high_pivots: List[int] = []
    confirmed_low_pivots: List[int] = []

    for c_idx in range(2 * k, n):
        p = c_idx - k
        win_hi = highs[p - k : p + k + 1]
        win_lo = lows[p - k : p + k + 1]
        is_swing_hi = highs[p] >= np.max(win_hi) and highs[p] > highs[p - 1] and highs[p] >= highs[p + 1]
        is_swing_lo = lows[p] <= np.min(win_lo) and lows[p] < lows[p - 1] and lows[p] <= lows[p + 1]

        if is_swing_hi:
            if confirmed_high_pivots:
                prev_p = confirmed_high_pivots[-1]
                same_sess = (anchor == "continuous") or (session_keys[p] == session_keys[prev_p])
                if (
                    same_sess
                    and (p - prev_p) <= pivot_lookback_bars
                    and highs[p] > highs[prev_p] * 1.001
                    and cvd[p] < cvd[prev_p]
                ):
                    divergences.append(
                        {
                            "kind": "CLASSIC_BEAR",
                            "side": "BEARISH",
                            "label_zh": "CVD 顶背离",
                            "pivot_idx": int(p),
                            "confirm_idx": int(c_idx),
                            "time": bars[c_idx]["time"],
                            "label": bars[c_idx]["label"],
                            "price": round(float(highs[p]), 4),
                            "confirm_close": round(float(closes[c_idx]), 4),
                            "cvd_value": round(float(cvd[p]), 2),
                            "detail_zh": (
                                f"价格创出新高 ({highs[p]:.2f} > {highs[prev_p]:.2f})，"
                                f"但 CVD 高点下移，买方主动跟进力度不足。"
                            ),
                        }
                    )
            confirmed_high_pivots.append(p)

        if is_swing_lo:
            if confirmed_low_pivots:
                prev_p = confirmed_low_pivots[-1]
                same_sess = (anchor == "continuous") or (session_keys[p] == session_keys[prev_p])
                if (
                    same_sess
                    and (p - prev_p) <= pivot_lookback_bars
                    and lows[p] < lows[prev_p] * 0.999
                    and cvd[p] > cvd[prev_p]
                ):
                    divergences.append(
                        {
                            "kind": "CLASSIC_BULL",
                            "side": "BULLISH",
                            "label_zh": "CVD 底背离",
                            "pivot_idx": int(p),
                            "confirm_idx": int(c_idx),
                            "time": bars[c_idx]["time"],
                            "label": bars[c_idx]["label"],
                            "price": round(float(lows[p]), 4),
                            "confirm_close": round(float(closes[c_idx]), 4),
                            "cvd_value": round(float(cvd[p]), 2),
                            "detail_zh": (
                                f"价格创出新低 ({lows[p]:.2f} < {lows[prev_p]:.2f})，"
                                f"但 CVD 低点抬高，空头主动抛压衰减。"
                            ),
                        }
                    )
            confirmed_low_pivots.append(p)

    # 2. Strictly causal Absorption Divergence (price drift vs opposite z-scored CVD drift)
    win = max(3, int(absorption_window))
    s_deltas = pd.Series(deltas, dtype=np.float64)
    # Sum deltas strictly across `[i - win + 1 .. i]` so session resets don't corrupt drift!
    cvd_drifts = np.zeros(n, dtype=np.float64)
    if n > win:
        roll_sum = s_deltas.rolling(window=win, min_periods=win).sum().to_numpy(dtype=np.float64)
        cvd_drifts[win:] = roll_sum[win:]

    last_bull_abs = -9999
    last_bear_abs = -9999
    z_win = 60
    drift_z_arr = np.full(n, np.nan, dtype=np.float64)
    if n > win:
        s_dr = pd.Series(cvd_drifts[win:], dtype=np.float64)
        r_dr = s_dr.rolling(window=z_win, min_periods=10)
        dr_mu = r_dr.mean().to_numpy(dtype=np.float64)
        dr_sd = r_dr.std(ddof=0).to_numpy(dtype=np.float64)
        valid_dr = np.isfinite(dr_sd) & (dr_sd > 1e-9)
        drift_z_arr[win:] = np.where(
            valid_dr,
            (cvd_drifts[win:] - np.where(valid_dr, dr_mu, 0.0)) / np.where(valid_dr, dr_sd, 1.0),
            np.nan,
        )

    for i in range(max(win + 10, 15), n):
        drift_z = float(drift_z_arr[i])
        if not math.isfinite(drift_z):
            continue
        px_drift = float(closes[i] - closes[i - win])
        atr_i = float(atrs[i])
        if not math.isfinite(atr_i) or atr_i <= 0.0:
            # ATR 未预热：该根不参与吸筹判定（不编造波动率阈值）。
            continue
        atr_ref = max(atr_i, float(closes[i]) * 0.005)
        min_move = absorption_min_atr_mult * atr_ref

        if (
            px_drift >= min_move
            and drift_z <= -absorption_z_threshold
            and (i - last_bear_abs) >= absorption_cooldown
        ):
            last_bear_abs = i
            divergences.append(
                {
                    "kind": "ABSORPTION_BEAR",
                    "side": "BEARISH",
                    "label_zh": "高位派发吸收",
                    "pivot_idx": int(i),
                    "confirm_idx": int(i),
                    "time": bars[i]["time"],
                    "label": bars[i]["label"],
                    "price": round(float(highs[i]), 4),
                    "confirm_close": round(float(closes[i]), 4),
                    "cvd_value": round(float(cvd[i]), 2),
                    "drift_z": round(float(drift_z), 2),
                    "detail_zh": (
                        f"近 {win} 根 K 线价格上行 +{px_drift / max(atr_ref, 1e-9):.1f} ATR，"
                        f"但净 Delta 漂移 Z={drift_z:.2f} 显著为负，高位存在主动卖盘吸收/派发。"
                    ),
                }
            )
        elif (
            px_drift <= -min_move
            and drift_z >= absorption_z_threshold
            and (i - last_bull_abs) >= absorption_cooldown
        ):
            last_bull_abs = i
            divergences.append(
                {
                    "kind": "ABSORPTION_BULL",
                    "side": "BULLISH",
                    "label_zh": "低位承接吸收",
                    "pivot_idx": int(i),
                    "confirm_idx": int(i),
                    "time": bars[i]["time"],
                    "label": bars[i]["label"],
                    "price": round(float(lows[i]), 4),
                    "confirm_close": round(float(closes[i]), 4),
                    "cvd_value": round(float(cvd[i]), 2),
                    "drift_z": round(float(drift_z), 2),
                    "detail_zh": (
                        f"近 {win} 根 K 线价格回落 {px_drift / max(atr_ref, 1e-9):.1f} ATR，"
                        f"但净 Delta 漂移 Z=+{drift_z:.2f} 逆势走强，低位存在买盘主动承接。"
                    ),
                }
            )

    divergences.sort(key=lambda d: (d["confirm_idx"], d["kind"]))

    series: List[Dict[str, Any]] = []
    for i, b in enumerate(bars):
        series.append(
            {
                "idx": int(b.get("idx", i)),
                "time": b["time"],
                "label": b["label"],
                "open": b["open"],
                "high": b["high"],
                "low": b["low"],
                "close": b["close"],
                "volume": round(float(vols[i]), 2),
                "buy_vol": round(float(b.get("buy_vol") or 0.0), 2),
                "sell_vol": round(float(b.get("sell_vol") or 0.0), 2),
                "delta": round(float(deltas[i]), 2),
                "cvd": round(float(cvd[i]), 2),
                "session_key": session_keys[i],
                "session_reset": resets[i],
            }
        )

    return {
        "anchor": anchor,
        "series": series,
        "divergences": divergences,
        "latest_cvd": round(float(cvd[-1]), 2),
        "session_net_delta": round(float(cvd[-1]), 2),
    }
