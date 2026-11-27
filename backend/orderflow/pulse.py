"""Delta Pulse Engine: Rolling Z-Score Heatmap, Climax Exhaustion & Per-Leg Absorption Prints.

All calculations are strictly causal (only use bars `<= i` at bar `i`):
1. Gradient Map: rolling causal z-score of per-bar `delta` (default lookback 200 bars,
   warmup >= 10 bars), normalized to `heat_intensity ∈ [0, 1]` at `saturation_z`.
2. Extreme Move & Climax: flags sustained one-sided aggression where BOTH single-bar
   `|delta_z| >= bar_z_threshold` and rolling trend-sum `|trend_z| >= trend_z_threshold`;
   when the run rolls over, emits a causal `CLIMAX_HIGH` or `CLIMAX_LOW` exhaustion point.
3. Delta Print (Per-Leg Absorption Arrows): tracks the strongest counter-direction delta
   bar inside each swing leg and emits a causal absorption arrow on pivot confirmation.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Sequence

import numpy as np
import pandas as pd


def compute_delta_pulse(
    bars: Sequence[Dict[str, Any]],
    *,
    z_lookback: int = 200,
    saturation_z: float = 2.5,
    bar_z_threshold: float = 1.8,
    trend_len: int = 5,
    trend_z_threshold: float = 1.5,
    pivot_strength: int = 3,
    absorption_z_threshold: float = 1.5,
) -> Dict[str, Any]:
    """Compute vectorized causal Delta Pulse z-scores, climax markers, and leg absorption prints."""
    n = len(bars)
    if n == 0:
        return {
            "bar_metrics": [],
            "climax_markers": [],
            "absorption_prints": [],
            "latest_delta_z": 0.0,
            "latest_regime": "NEUTRAL",
        }

    highs = np.array([float(b["high"]) for b in bars], dtype=np.float64)
    lows = np.array([float(b["low"]) for b in bars], dtype=np.float64)
    closes = np.array([float(b["close"]) for b in bars], dtype=np.float64)
    deltas = np.array([float(b.get("delta") or 0.0) for b in bars], dtype=np.float64)

    # 1. Causal rolling z-score of per-bar delta & rolling trend sum (Welford-stable O(N))
    tl = max(2, int(trend_len))
    lb = max(15, int(z_lookback))

    s_delta = pd.Series(deltas, dtype=np.float64)
    s_trend = s_delta.rolling(window=tl, min_periods=1).sum()
    trend_sum = s_trend.to_numpy(dtype=np.float64)

    r_delta = s_delta.rolling(window=lb, min_periods=10)
    d_mu = r_delta.mean().to_numpy(dtype=np.float64)
    d_sd = r_delta.std(ddof=0).to_numpy(dtype=np.float64)
    valid_d = np.isfinite(d_sd) & (d_sd > 1e-9)
    delta_z = np.where(valid_d, (deltas - np.where(valid_d, d_mu, 0.0)) / np.where(valid_d, d_sd, 1.0), 0.0)

    r_trend = s_trend.rolling(window=lb, min_periods=10)
    t_mu = r_trend.mean().to_numpy(dtype=np.float64)
    t_sd = r_trend.std(ddof=0).to_numpy(dtype=np.float64)
    valid_t = np.isfinite(t_sd) & (t_sd > 1e-9)
    trend_z = np.where(valid_t, (trend_sum - np.where(valid_t, t_mu, 0.0)) / np.where(valid_t, t_sd, 1.0), 0.0)

    # 2. Extreme Move & Climax Rollover (causal: fires on rollover bar `i`)
    climax_markers: List[Dict[str, Any]] = []
    extreme_dir = 0  # +1 bull run, -1 bear run, 0 idle
    run_peak_idx = 0
    run_peak_px = 0.0
    run_peak_z = 0.0
    run_len = 0

    bar_metrics: List[Dict[str, Any]] = []
    for i, b in enumerate(bars):
        dz = float(delta_z[i])
        tz = float(trend_z[i])
        intensity = min(1.0, abs(dz) / max(0.5, float(saturation_z)))
        is_bull_ext = dz >= bar_z_threshold and tz >= trend_z_threshold
        is_bear_ext = dz <= -bar_z_threshold and tz <= -trend_z_threshold

        if is_bull_ext:
            if extreme_dir == 1:
                run_len += 1
                if highs[i] >= run_peak_px:
                    run_peak_px = float(highs[i])
                    run_peak_idx = i
                    run_peak_z = max(run_peak_z, dz)
            else:
                if extreme_dir == -1 and run_len >= 1:
                    climax_markers.append(
                        {
                            "kind": "CLIMAX_LOW",
                            "side": "BULLISH",
                            "label_zh": "抛压高潮耗竭",
                            "extreme_idx": int(run_peak_idx),
                            "confirm_idx": int(i),
                            "time": bars[i]["time"],
                            "label": bars[i]["label"],
                            "price": round(run_peak_px, 4),
                            "peak_z": round(run_peak_z, 2),
                            "detail_zh": f"连续空头极端推动（峰值 Z={run_peak_z:.2f}）出现动能回落，短线抛压趋近高潮。",
                        }
                    )
                extreme_dir = 1
                run_peak_idx = i
                run_peak_px = float(highs[i])
                run_peak_z = dz
                run_len = 1
        elif is_bear_ext:
            if extreme_dir == -1:
                run_len += 1
                if lows[i] <= run_peak_px:
                    run_peak_px = float(lows[i])
                    run_peak_idx = i
                    run_peak_z = min(run_peak_z, dz)
            else:
                if extreme_dir == 1 and run_len >= 1:
                    climax_markers.append(
                        {
                            "kind": "CLIMAX_HIGH",
                            "side": "BEARISH",
                            "label_zh": "买压高潮耗竭",
                            "extreme_idx": int(run_peak_idx),
                            "confirm_idx": int(i),
                            "time": bars[i]["time"],
                            "label": bars[i]["label"],
                            "price": round(run_peak_px, 4),
                            "peak_z": round(run_peak_z, 2),
                            "detail_zh": f"连续多头极端推动（峰值 Z=+{run_peak_z:.2f}）出现动能回落，短线追买过热。",
                        }
                    )
                extreme_dir = -1
                run_peak_idx = i
                run_peak_px = float(lows[i])
                run_peak_z = dz
                run_len = 1
        else:
            if extreme_dir == 1 and run_len >= 1:
                climax_markers.append(
                    {
                        "kind": "CLIMAX_HIGH",
                        "side": "BEARISH",
                        "label_zh": "买压高潮耗竭",
                        "extreme_idx": int(run_peak_idx),
                        "confirm_idx": int(i),
                        "time": bars[i]["time"],
                        "label": bars[i]["label"],
                        "price": round(run_peak_px, 4),
                        "peak_z": round(run_peak_z, 2),
                        "detail_zh": f"多头极端增量（峰值 Z=+{run_peak_z:.2f}）回落，防范短线买力透支。",
                    }
                )
            elif extreme_dir == -1 and run_len >= 1:
                climax_markers.append(
                    {
                        "kind": "CLIMAX_LOW",
                        "side": "BULLISH",
                        "label_zh": "抛压高潮耗竭",
                        "extreme_idx": int(run_peak_idx),
                        "confirm_idx": int(i),
                        "time": bars[i]["time"],
                        "label": bars[i]["label"],
                        "price": round(run_peak_px, 4),
                        "peak_z": round(run_peak_z, 2),
                        "detail_zh": f"空头极端砸盘（峰值 Z={run_peak_z:.2f}）回落，恐慌盘出现阶段耗竭迹象。",
                    }
                )
            extreme_dir = 0
            run_len = 0

        regime = (
            "BUY_EXTREME"
            if is_bull_ext
            else "SELL_EXTREME"
            if is_bear_ext
            else "BUY_BIAS"
            if dz >= 0.8
            else "SELL_BIAS"
            if dz <= -0.8
            else "NEUTRAL"
        )
        bar_metrics.append(
            {
                "idx": int(b.get("idx", i)),
                "time": b["time"],
                "label": b["label"],
                "delta": round(float(deltas[i]), 2),
                "delta_z": round(dz, 2),
                "trend_z": round(tz, 2),
                "heat_intensity": round(intensity, 3),
                "regime": regime,
                "is_extreme": bool(is_bull_ext or is_bear_ext),
            }
        )

    # 3. Per-Leg Absorption Prints (causal: emitted strictly on pivot confirmation bar `c_idx = p + k`)
    k = max(2, int(pivot_strength))
    absorption_prints: List[Dict[str, Any]] = []
    last_piv: Dict[str, Any] | None = None

    for c_idx in range(2 * k, n):
        p = c_idx - k
        is_hi = highs[p] >= np.max(highs[p - k : p + k + 1]) and highs[p] > highs[p - 1]
        is_lo = lows[p] <= np.min(lows[p - k : p + k + 1]) and lows[p] < lows[p - 1]
        if not (is_hi or is_lo):
            continue

        piv_type = "HIGH" if is_hi else "LOW"
        if last_piv is not None and last_piv["type"] != piv_type:
            s_i = int(last_piv["idx"])
            leg_z = delta_z[s_i : p + 1]
            if len(leg_z) >= 2:
                if piv_type == "HIGH":
                    # Rally leg (LOW -> HIGH): look for strongest negative (seller) delta bar absorbed inside rally
                    min_rel = int(np.argmin(leg_z))
                    counter_z = float(leg_z[min_rel])
                    if counter_z <= -absorption_z_threshold:
                        absorption_prints.append(
                            {
                                "kind": "ABSORPTION_TOP",
                                "side": "BEARISH",
                                "label_zh": "上行腿卖盘吸收",
                                "pivot_idx": int(p),
                                "confirm_idx": int(c_idx),
                                "source_bar_idx": int(s_i + min_rel),
                                "time": bars[c_idx]["time"],
                                "label": bars[c_idx]["label"],
                                "price": round(float(highs[p]), 4),
                                "counter_z": round(counter_z, 2),
                                "detail_zh": (
                                    f"上涨波段内出现强反向卖压（Z={counter_z:.2f}）并确认阶段高点 "
                                    f"{highs[p]:.2f}，提示高位筹码派发。"
                                ),
                            }
                        )
                else:
                    # Selloff leg (HIGH -> LOW): look for strongest positive (buyer) delta bar absorbed inside selloff
                    max_rel = int(np.argmax(leg_z))
                    counter_z = float(leg_z[max_rel])
                    if counter_z >= absorption_z_threshold:
                        absorption_prints.append(
                            {
                                "kind": "ABSORPTION_BOTTOM",
                                "side": "BULLISH",
                                "label_zh": "下行腿买盘承接",
                                "pivot_idx": int(p),
                                "confirm_idx": int(c_idx),
                                "source_bar_idx": int(s_i + max_rel),
                                "time": bars[c_idx]["time"],
                                "label": bars[c_idx]["label"],
                                "price": round(float(lows[p]), 4),
                                "counter_z": round(counter_z, 2),
                                "detail_zh": (
                                    f"下跌波段内出现强反向买压（Z=+{counter_z:.2f}）并确认阶段低点 "
                                    f"{lows[p]:.2f}，提示低位主动承接。"
                                ),
                            }
                        )
            last_piv = {"type": piv_type, "idx": p}
        elif last_piv is None:
            last_piv = {"type": piv_type, "idx": p}
        else:
            # Same-direction pivot: keep more extreme anchor
            if (piv_type == "HIGH" and highs[p] >= highs[last_piv["idx"]]) or (
                piv_type == "LOW" and lows[p] <= lows[last_piv["idx"]]
            ):
                last_piv = {"type": piv_type, "idx": p}

    latest_metric = bar_metrics[-1]
    return {
        "bar_metrics": bar_metrics,
        "climax_markers": climax_markers,
        "absorption_prints": absorption_prints,
        "latest_delta_z": latest_metric["delta_z"],
        "latest_regime": latest_metric["regime"],
    }
