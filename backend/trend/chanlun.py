"""Deterministic Anti-Lookahead Chanlun Pro (缠论 Pro) Structural Engine.

Clean-room MIT implementation of the anti-lookahead Chanlun structural pipeline
computed strictly on the provided input slice `bars` (zero future-bar lookahead):
1. Raw K-line validation + configurable EMA MACD (`dif`, `dea`, `macd_hist`),
   causal ATR(14), and optional causal SMA trend anchor.
2. Standard K-line containment merging (包含处理: 向上取高高, 向下取低低) while
   preserving exact `peak_raw_idx` and `trough_raw_idx` anchors on real candles.
3. Top & Bottom Fractals (顶分型 / 底分型).
4. Configurable Strokes (`practical` default preserving backward compatibility,
   `strict` 5-merged-bar two-stage stroke construction, `loose` faster ETF/intraday
   preset) + at most 1 live forming stroke (`confirmed=False`, dashed).
5. Feature-sequence Line Segments (特征序列线段, >= 3 strokes per segment).
6. Stroke Pivots / Zhongshu (笔中枢 `[ZD, ZG]` + `[DD, GG]` range + extension +
   `UP_TREND / DOWN_TREND / CONSOLIDATION` classification + optional width filter).
7. Explicit split of **Trend Divergence** (趋势背驰, >= 2 same-direction Zhongshu)
   vs **Consolidation Divergence** (盘整背驰, single-Zhongshu / internal exhaustion).
8. 1st / 2nd / 3rd Buy & Sell Points (`1B, 2B, 3B, 1S, 2S, 3S`) enriched with
   causal 0–100 `quality_score`, `quality_breakdown`, per-signal `stop_ref`,
   optional spacing & MA trend filter tags.
9. Live causal pending trigger table (`pending[]` for `1B / 2B / 3B / 1S / 3S`)
   and full-pipeline `diagnostics` structural invariant checks.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from quant_core import indicators as QI


@dataclass(frozen=True)
class ChanlunConfig:
    """Configurable parameters for clean-room Chanlun decomposition."""

    preset: str = "practical"
    # Merged-bar index delta between opposite fractals:
    # 3 => >= 4 merged bars inclusive (practical New-Bi), 4 => >= 5 merged bars inclusive (classic strict)
    min_merged_gap: int = 3
    min_raw_gap: int = 4
    two_stage_stroke: bool = False
    min_stroke_change_pct: float = 0.0
    min_zhongshu_strokes: int = 3
    min_zhongshu_width_pct: float = 0.0
    macd_fast: int = 12
    macd_slow: int = 26
    macd_signal: int = 9
    divergence_area_ratio: float = 0.88
    divergence_dif_ratio: float = 0.95
    min_signal_spacing_bars: int = 0
    ma_trend_filter: bool = False
    ma_trend_period: int = 60
    atr_period: int = 14
    stop_atr_mult: float = 1.5
    stop_min_pct: float = 0.02
    proximity_alert_pct: float = 0.5


CHANLUN_PRESETS: Dict[str, ChanlunConfig] = {
    # Default: 100% backward compatible with QuantPilot v2.1–v3.5 structural outputs
    "practical": ChanlunConfig(
        preset="practical",
        min_merged_gap=3,
        min_raw_gap=4,
        two_stage_stroke=False,
        min_stroke_change_pct=0.0,
        min_zhongshu_strokes=3,
        min_zhongshu_width_pct=0.0,
        divergence_area_ratio=0.88,
        divergence_dif_ratio=0.95,
        min_signal_spacing_bars=0,
    ),
    # Classic strict stroke (>= 5 merged bars inclusive, two-stage pivot scanning, noise filters)
    "strict": ChanlunConfig(
        preset="strict",
        min_merged_gap=4,
        min_raw_gap=4,
        two_stage_stroke=True,
        min_stroke_change_pct=0.3,
        min_zhongshu_strokes=3,
        min_zhongshu_width_pct=0.1,
        divergence_area_ratio=0.80,
        divergence_dif_ratio=0.92,
        min_signal_spacing_bars=8,
    ),
    # Sensitive swing preset for lower-volatility ETFs or 60m intraday charts
    "loose": ChanlunConfig(
        preset="loose",
        min_merged_gap=2,
        min_raw_gap=3,
        two_stage_stroke=True,
        min_stroke_change_pct=0.0,
        min_zhongshu_strokes=3,
        min_zhongshu_width_pct=0.0,
        divergence_area_ratio=0.90,
        divergence_dif_ratio=0.96,
        min_signal_spacing_bars=0,
    ),
}

VALID_CHANLUN_PRESETS: Tuple[str, ...] = tuple(CHANLUN_PRESETS.keys())


def resolve_chanlun_config(
    preset: Optional[str] = None,
    *,
    ma_trend_filter: Optional[bool] = None,
    ma_trend_period: Optional[int] = None,
    min_signal_spacing_bars: Optional[int] = None,
) -> ChanlunConfig:
    """Resolve a named Chanlun preset with optional safe overrides."""
    key = (preset or "practical").strip().lower()
    if key not in CHANLUN_PRESETS:
        raise ValueError(f"Unsupported Chanlun preset {preset!r}; expected one of {VALID_CHANLUN_PRESETS}")
    base = CHANLUN_PRESETS[key]
    updates: Dict[str, Any] = {}
    if ma_trend_filter is not None:
        updates["ma_trend_filter"] = bool(ma_trend_filter)
    if ma_trend_period is not None and 5 <= int(ma_trend_period) <= 250:
        updates["ma_trend_period"] = int(ma_trend_period)
    if min_signal_spacing_bars is not None and 0 <= int(min_signal_spacing_bars) <= 60:
        updates["min_signal_spacing_bars"] = int(min_signal_spacing_bars)
    if not updates:
        return base
    merged = {**asdict(base), **updates}
    return ChanlunConfig(**merged)


def _clean_bars_with_macd(
    raw_bars: Sequence[Dict[str, Any]],
    cfg: Optional[ChanlunConfig] = None,
) -> List[Dict[str, Any]]:
    """Sanitize input slice and attach causal MACD (`dif`, `dea`, `macd_hist`)."""
    conf = cfg or CHANLUN_PRESETS["practical"]
    bars: List[Dict[str, Any]] = []
    ema_fast: Optional[float] = None
    ema_slow: Optional[float] = None
    dea: Optional[float] = None
    alpha_f = 2.0 / (max(2, conf.macd_fast) + 1.0)
    alpha_s = 2.0 / (max(3, conf.macd_slow) + 1.0)
    alpha_sig = 2.0 / (max(2, conf.macd_signal) + 1.0)

    for b in raw_bars or ():
        if not isinstance(b, dict):
            continue
        try:
            o = float(b["open"])
            h = float(b["high"])
            l = float(b["low"])
            c = float(b["close"])
            v = float(b.get("volume") or 0.0)
        except (KeyError, TypeError, ValueError):
            continue
        if not (math.isfinite(o) and math.isfinite(h) and math.isfinite(l) and math.isfinite(c)):
            continue
        if o <= 0 or h <= 0 or l <= 0 or c <= 0 or h < l:
            continue

        t_key = b.get("time") if b.get("time") is not None else b.get("date")
        if t_key is None:
            continue
        label = str(b.get("label") or b.get("date") or t_key)

        h_c = max(h, o, c)
        l_c = min(l, o, c)

        if ema_fast is None or ema_slow is None or dea is None:
            ema_fast = c
            ema_slow = c
            dif_val = 0.0
            dea = 0.0
        else:
            ema_fast = ema_fast * (1.0 - alpha_f) + c * alpha_f
            ema_slow = ema_slow * (1.0 - alpha_s) + c * alpha_s
            dif_val = ema_fast - ema_slow
            dea = dea * (1.0 - alpha_sig) + dif_val * alpha_sig

        hist_val = (dif_val - dea) * 2.0
        idx = len(bars)
        bars.append(
            {
                "idx": idx,
                "time": t_key,
                "label": label,
                "open": round(o, 4),
                "high": round(h_c, 4),
                "low": round(l_c, 4),
                "close": round(c, 4),
                "volume": round(max(0.0, v if math.isfinite(v) else 0.0), 2),
                "dif": round(dif_val, 4),
                "dea": round(dea, 4),
                "macd_hist": round(hist_val, 4),
            }
        )
    return bars


def _bars_to_ohlc_df(bars: Sequence[Dict[str, Any]]) -> pd.DataFrame:
    """Minimal OHLC frame for the canonical indicator library (缺列就当缺数据)."""
    return pd.DataFrame(
        {
            "high": pd.to_numeric(pd.Series([b.get("high") for b in bars]), errors="coerce").astype(float),
            "low": pd.to_numeric(pd.Series([b.get("low") for b in bars]), errors="coerce").astype(float),
            "close": pd.to_numeric(pd.Series([b.get("close") for b in bars]), errors="coerce").astype(float),
        }
    )


def _compute_causal_atr_series(bars: List[Dict[str, Any]], period: int = 14) -> List[float]:
    """Causal Wilder ATR at every bar index, delegated to `quant_core.indicators.atr`.

    2026-12 重构：本模块原先是第三份 ATR 实现（前 period 根用"扩张均值"，并把每根 TR
    的下限写成 close×0.001 / 首根 close×0.005），与全平台的 Wilder 定义最大相差 18.63%。
    现在直接使用唯一真源；预热期如实返回 `NaN`（消费方必须经 `_causal_atr_at` 读取，
    不允许把 NaN 当成 0 或常量参与止损计算）。
    """
    if not bars:
        return []
    df = _bars_to_ohlc_df(bars)
    return [float(v) for v in QI.atr(df, max(2, int(period))).to_numpy(dtype=np.float64)]


def _causal_atr_at(atrs: Sequence[float], idx: int) -> Optional[float]:
    """Return the causal ATR at `idx`, or `None` while the Wilder chain is still warming up."""
    if 0 <= idx < len(atrs):
        v = float(atrs[idx])
        if math.isfinite(v) and v > 0.0:
            return v
    return None


def _compute_causal_sma_series(bars: List[Dict[str, Any]], period: int = 60) -> List[Optional[float]]:
    """Causal SMA at every bar index (`None` before warmup), delegated to `quant_core.indicators.sma`."""
    if not bars:
        return []
    closes = pd.Series(
        pd.to_numeric(pd.Series([b.get("close") for b in bars]), errors="coerce").astype(float)
    )
    sma_series = QI.sma(closes, max(2, int(period)))
    return [None if not math.isfinite(float(v)) else float(v) for v in sma_series.to_numpy(dtype=np.float64)]


def _merge_contained_bars(bars: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Standard Chanlun K-line containment processing (向上高高, 向下低低)."""
    merged: List[Dict[str, Any]] = []
    for b in bars:
        r_idx = b["idx"]
        h = b["high"]
        l = b["low"]
        if not merged:
            merged.append(
                {
                    "m_idx": 0,
                    "high": h,
                    "low": l,
                    "raw_start_idx": r_idx,
                    "raw_end_idx": r_idx,
                    "peak_raw_idx": r_idx,
                    "trough_raw_idx": r_idx,
                    "merged_count": 1,
                }
            )
            continue

        prev = merged[-1]
        is_contained = (h <= prev["high"] and l >= prev["low"]) or (
            h >= prev["high"] and l <= prev["low"]
        )
        if not is_contained:
            merged.append(
                {
                    "m_idx": len(merged),
                    "high": h,
                    "low": l,
                    "raw_start_idx": r_idx,
                    "raw_end_idx": r_idx,
                    "peak_raw_idx": r_idx,
                    "trough_raw_idx": r_idx,
                    "merged_count": 1,
                }
            )
            continue

        if len(merged) >= 2:
            up_dir = prev["high"] >= merged[-2]["high"]
        else:
            up_dir = b["close"] >= b["open"]

        if up_dir:
            if h >= prev["high"]:
                prev["high"] = h
                prev["peak_raw_idx"] = r_idx
            if l >= prev["low"]:
                prev["low"] = l
                prev["trough_raw_idx"] = r_idx
        else:
            if h <= prev["high"]:
                prev["high"] = h
                prev["peak_raw_idx"] = r_idx
            if l <= prev["low"]:
                prev["low"] = l
                prev["trough_raw_idx"] = r_idx

        prev["raw_end_idx"] = r_idx
        prev["merged_count"] += 1

    return merged


def _detect_fractals(
    merged: List[Dict[str, Any]],
    bars: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Detect Top (顶分型) and Bottom (底分型) fractals on merged bars."""
    fractals: List[Dict[str, Any]] = []
    if len(merged) < 3:
        return fractals

    for i in range(1, len(merged) - 1):
        left, mid, right = merged[i - 1], merged[i], merged[i + 1]
        is_top = (
            mid["high"] > left["high"]
            and mid["high"] > right["high"]
            and mid["low"] > left["low"]
            and mid["low"] > right["low"]
        )
        is_bottom = (
            mid["low"] < left["low"]
            and mid["low"] < right["low"]
            and mid["high"] < left["high"]
            and mid["high"] < right["high"]
        )
        if is_top:
            r_idx = mid["peak_raw_idx"]
            fractals.append(
                {
                    "type": "TOP",
                    "m_idx": i,
                    "raw_idx": r_idx,
                    "confirm_raw_idx": right["raw_end_idx"],
                    "time": bars[r_idx]["time"],
                    "label": bars[r_idx]["label"],
                    "price": bars[r_idx]["high"],
                    "fractal_high": mid["high"],
                    "fractal_low": min(left["low"], mid["low"], right["low"]),
                }
            )
        elif is_bottom:
            r_idx = mid["trough_raw_idx"]
            fractals.append(
                {
                    "type": "BOTTOM",
                    "m_idx": i,
                    "raw_idx": r_idx,
                    "confirm_raw_idx": right["raw_end_idx"],
                    "time": bars[r_idx]["time"],
                    "label": bars[r_idx]["label"],
                    "price": bars[r_idx]["low"],
                    "fractal_high": max(left["high"], mid["high"], right["high"]),
                    "fractal_low": mid["low"],
                }
            )
    return fractals


def _stroke_macd_metrics(bars: List[Dict[str, Any]], start_idx: int, end_idx: int, direction: str) -> Dict[str, float]:
    s_i = max(0, min(start_idx, end_idx))
    e_i = min(len(bars) - 1, max(start_idx, end_idx))
    sub = bars[s_i : e_i + 1]
    if not sub:
        return {"macd_area": 0.0, "abs_area": 0.0, "dif_peak": 0.0}

    if direction == "UP":
        dir_area = sum(max(0.0, b["macd_hist"]) for b in sub)
        dif_peak = max(b["dif"] for b in sub)
    else:
        dir_area = sum(abs(min(0.0, b["macd_hist"])) for b in sub)
        dif_peak = min(b["dif"] for b in sub)

    abs_area = sum(abs(b["macd_hist"]) for b in sub)
    return {
        "macd_area": round(dir_area if dir_area > 0 else abs_area * 0.5, 4),
        "abs_area": round(abs_area, 4),
        "dif_peak": round(dif_peak, 4),
    }


def _is_valid_opposite_endpoint(
    start_piv: Dict[str, Any],
    cand: Dict[str, Any],
    bars: List[Dict[str, Any]],
    cfg: ChanlunConfig,
) -> bool:
    """Validate Chanlun stroke geometry between `start_piv` and opposite fractal `cand`."""
    if cand["type"] == start_piv["type"]:
        return False
    m_gap = cand["m_idx"] - start_piv["m_idx"]
    r_gap = cand["raw_idx"] - start_piv["raw_idx"]
    if m_gap < cfg.min_merged_gap or r_gap < cfg.min_raw_gap:
        return False
    if cfg.min_stroke_change_pct > 0 and start_piv["price"] > 0:
        chg_pct = abs(cand["price"] - start_piv["price"]) / start_piv["price"] * 100.0
        if chg_pct < cfg.min_stroke_change_pct:
            return False

    between = bars[start_piv["raw_idx"] : cand["raw_idx"] + 1]
    if start_piv["type"] == "BOTTOM" and cand["type"] == "TOP":
        if cand["price"] <= start_piv["fractal_high"]:
            return False
        if min(b["low"] for b in between) < start_piv["price"]:
            return False
        return True
    if start_piv["type"] == "TOP" and cand["type"] == "BOTTOM":
        if cand["price"] >= start_piv["fractal_low"]:
            return False
        if max(b["high"] for b in between) > start_piv["price"]:
            return False
        return True
    return False


def _select_pivots_practical(
    fractals: List[Dict[str, Any]],
    bars: List[Dict[str, Any]],
    cfg: ChanlunConfig,
) -> List[Dict[str, Any]]:
    """Original greedy New-Bi pivot selection (preserves 100% v3.5 compatibility)."""
    pivots: List[Dict[str, Any]] = [dict(fractals[0])]
    for f in fractals[1:]:
        last = pivots[-1]
        if f["type"] == last["type"]:
            if (f["type"] == "TOP" and f["price"] >= last["price"]) or (
                f["type"] == "BOTTOM" and f["price"] <= last["price"]
            ):
                pivots[-1] = dict(f)
            continue
        if _is_valid_opposite_endpoint(last, f, bars, cfg):
            pivots.append(dict(f))
    return pivots


def _select_pivots_two_stage(
    fractals: List[Dict[str, Any]],
    bars: List[Dict[str, Any]],
    cfg: ChanlunConfig,
) -> List[Dict[str, Any]]:
    """Clean-room two-stage pivot construction with isolated-fractal skipping & endpoint scoring.

    Stage 1 locks the starting anchor (refining only if a subsequent same-direction fractal
    beats the anchor BEFORE a valid opposite endpoint is confirmed).
    Stage 2 scans ahead across consecutive opposite-direction candidates, skipping isolated
    noise fractals and selecting the furthest valid price extension while guaranteeing strict
    alternating directions and monotonic bar indices.
    """
    n = len(fractals)
    if n == 0:
        return []

    pivots: List[Dict[str, Any]] = []
    cur_idx = 0
    anchor = dict(fractals[0])
    pivots.append(anchor)

    i = 1
    while i < n:
        anchor = pivots[-1]
        best_j: Optional[int] = None
        best_ext = -1.0

        j = i
        while j < n:
            cand = fractals[j]
            if cand["type"] == anchor["type"]:
                # Same-direction fractal:
                # If no valid opposite endpoint has been found yet, allow refining the anchor to a deeper extremum.
                if best_j is None:
                    is_more_extreme = (
                        (anchor["type"] == "TOP" and cand["price"] >= anchor["price"])
                        or (anchor["type"] == "BOTTOM" and cand["price"] <= anchor["price"])
                    )
                    if is_more_extreme:
                        pivots[-1] = dict(cand)
                        anchor = pivots[-1]
                        cur_idx = j
                    j += 1
                    continue
                # Once we already have a valid opposite endpoint `best_j`, check whether `cand`
                # begins a valid next stroke FROM `fractals[best_j]`. If so, `best_j` is locked!
                if _is_valid_opposite_endpoint(fractals[best_j], cand, bars, cfg):
                    break
                # Otherwise `cand` is an isolated noise fractal — skip it and keep looking for a better endpoint!
                j += 1
                continue

            # Opposite-direction fractal candidate
            if _is_valid_opposite_endpoint(anchor, cand, bars, cfg):
                ext = abs(cand["price"] - anchor["price"])
                if best_j is None or ext >= best_ext:
                    best_j = j
                    best_ext = ext
            j += 1

        if best_j is None:
            # No valid opposite endpoint exists in the remaining slice; stop cleanly.
            break

        pivots.append(dict(fractals[best_j]))
        cur_idx = best_j
        i = cur_idx + 1

    return pivots


def _build_strokes(
    fractals: List[Dict[str, Any]],
    bars: List[Dict[str, Any]],
    cfg: Optional[ChanlunConfig] = None,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Construct confirmed Chanlun strokes + at most 1 live forming stroke."""
    conf = cfg or CHANLUN_PRESETS["practical"]
    if not fractals or len(bars) < 5:
        return [], []

    if conf.two_stage_stroke:
        pivots = _select_pivots_two_stage(fractals, bars, conf)
    else:
        pivots = _select_pivots_practical(fractals, bars, conf)

    strokes: List[Dict[str, Any]] = []
    if len(pivots) >= 2:
        for i in range(len(pivots) - 1):
            p0, p1 = pivots[i], pivots[i + 1]
            direction = "UP" if p1["price"] > p0["price"] else "DOWN"
            is_last = i == len(pivots) - 2
            confirmed = (not is_last) or (p1["confirm_raw_idx"] <= len(bars) - 1)
            metrics = _stroke_macd_metrics(bars, p0["raw_idx"], p1["raw_idx"], direction)
            strokes.append(
                {
                    "index": len(strokes),
                    "direction": direction,
                    "confirmed": confirmed,
                    "start_idx": p0["raw_idx"],
                    "end_idx": p1["raw_idx"],
                    "start_time": p0["time"],
                    "end_time": p1["time"],
                    "start_label": p0["label"],
                    "end_label": p1["label"],
                    "start_price": round(p0["price"], 4),
                    "end_price": round(p1["price"], 4),
                    "high": round(max(p0["price"], p1["price"]), 4),
                    "low": round(min(p0["price"], p1["price"]), 4),
                    "bars_span": p1["raw_idx"] - p0["raw_idx"] + 1,
                    "merged_span": p1["m_idx"] - p0["m_idx"] + 1,
                    **metrics,
                }
            )

    last_piv = pivots[-1]
    tail_bars = bars[last_piv["raw_idx"] + 1 :]
    if len(tail_bars) >= 3:
        if last_piv["type"] == "TOP":
            min_b = min(tail_bars, key=lambda x: x["low"])
            if min_b["idx"] - last_piv["raw_idx"] >= 3 and min_b["low"] < last_piv["price"] * 0.996:
                metrics = _stroke_macd_metrics(bars, last_piv["raw_idx"], min_b["idx"], "DOWN")
                strokes.append(
                    {
                        "index": len(strokes),
                        "direction": "DOWN",
                        "confirmed": False,
                        "start_idx": last_piv["raw_idx"],
                        "end_idx": min_b["idx"],
                        "start_time": last_piv["time"],
                        "end_time": min_b["time"],
                        "start_label": last_piv["label"],
                        "end_label": min_b["label"],
                        "start_price": round(last_piv["price"], 4),
                        "end_price": round(min_b["low"], 4),
                        "high": round(last_piv["price"], 4),
                        "low": round(min_b["low"], 4),
                        "bars_span": min_b["idx"] - last_piv["raw_idx"] + 1,
                        **metrics,
                    }
                )
        else:
            max_b = max(tail_bars, key=lambda x: x["high"])
            if max_b["idx"] - last_piv["raw_idx"] >= 3 and max_b["high"] > last_piv["price"] * 1.004:
                metrics = _stroke_macd_metrics(bars, last_piv["raw_idx"], max_b["idx"], "UP")
                strokes.append(
                    {
                        "index": len(strokes),
                        "direction": "UP",
                        "confirmed": False,
                        "start_idx": last_piv["raw_idx"],
                        "end_idx": max_b["idx"],
                        "start_time": last_piv["time"],
                        "end_time": max_b["time"],
                        "start_label": last_piv["label"],
                        "end_label": max_b["label"],
                        "start_price": round(last_piv["price"], 4),
                        "end_price": round(max_b["high"], 4),
                        "high": round(max_b["high"], 4),
                        "low": round(last_piv["price"], 4),
                        "bars_span": max_b["idx"] - last_piv["raw_idx"] + 1,
                        **metrics,
                    }
                )

    return strokes, pivots


def _build_segments(confirmed_strokes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Construct feature-sequence line segments (特征序列线段, >= 3 strokes per segment)."""
    if len(confirmed_strokes) < 3:
        return []

    segments: List[Dict[str, Any]] = []
    seg_start = 0
    cur_dir = confirmed_strokes[0]["direction"]
    extreme_idx = 0
    extreme_price = confirmed_strokes[0]["end_price"]

    i = 1
    n = len(confirmed_strokes)
    while i < n:
        s = confirmed_strokes[i]
        if s["direction"] == cur_dir:
            if (cur_dir == "UP" and s["end_price"] >= extreme_price) or (
                cur_dir == "DOWN" and s["end_price"] <= extreme_price
            ):
                extreme_idx = i
                extreme_price = s["end_price"]

        if i >= extreme_idx + 3 and (extreme_idx - seg_start + 1) >= 3:
            c1 = confirmed_strokes[extreme_idx + 1]
            c2 = confirmed_strokes[extreme_idx + 2]
            c3 = confirmed_strokes[extreme_idx + 3]
            counter_breaks = (
                cur_dir == "UP"
                and c3["end_price"] < c1["end_price"]
                and c2["end_price"] <= extreme_price
            ) or (
                cur_dir == "DOWN"
                and c3["end_price"] > c1["end_price"]
                and c2["end_price"] >= extreme_price
            )
            if counter_breaks:
                s_first = confirmed_strokes[seg_start]
                s_end = confirmed_strokes[extreme_idx]
                segments.append(
                    {
                        "index": len(segments),
                        "direction": cur_dir,
                        "confirmed": True,
                        "start_idx": s_first["start_idx"],
                        "end_idx": s_end["end_idx"],
                        "start_time": s_first["start_time"],
                        "end_time": s_end["end_time"],
                        "start_label": s_first["start_label"],
                        "end_label": s_end["end_label"],
                        "start_price": s_first["start_price"],
                        "end_price": s_end["end_price"],
                        "stroke_count": extreme_idx - seg_start + 1,
                    }
                )
                seg_start = extreme_idx + 1
                cur_dir = confirmed_strokes[seg_start]["direction"]
                extreme_idx = seg_start
                extreme_price = confirmed_strokes[seg_start]["end_price"]
                i = seg_start + 1
                continue
        i += 1

    rem_count = n - seg_start
    if rem_count >= 3 or (segments and rem_count >= 1):
        s_first = confirmed_strokes[seg_start]
        s_end = confirmed_strokes[extreme_idx] if extreme_idx >= seg_start else confirmed_strokes[-1]
        segments.append(
            {
                "index": len(segments),
                "direction": cur_dir,
                "confirmed": False,
                "start_idx": s_first["start_idx"],
                "end_idx": s_end["end_idx"],
                "start_time": s_first["start_time"],
                "end_time": s_end["end_time"],
                "start_label": s_first["start_label"],
                "end_label": s_end["end_label"],
                "start_price": s_first["start_price"],
                "end_price": s_end["end_price"],
                "stroke_count": extreme_idx - seg_start + 1,
            }
        )
    return segments


def _build_zhongshu(
    confirmed_strokes: List[Dict[str, Any]],
    cfg: Optional[ChanlunConfig] = None,
) -> List[Dict[str, Any]]:
    """Build standard 3-stroke overlap Zhongshu (笔中枢 `[ZD, ZG]`) with extension & width filter."""
    conf = cfg or CHANLUN_PRESETS["practical"]
    pivots_boxes: List[Dict[str, Any]] = []
    n = len(confirmed_strokes)
    min_s = max(3, int(conf.min_zhongshu_strokes))
    if n < min_s:
        return pivots_boxes

    i = 0
    if n >= 4:
        s0, s1, s2, s3 = confirmed_strokes[0], confirmed_strokes[1], confirmed_strokes[2], confirmed_strokes[3]
        zd_123 = max(s1["low"], s2["low"], s3["low"])
        zg_123 = min(s1["high"], s2["high"], s3["high"])
        min_123 = min(s1["low"], s2["low"], s3["low"])
        max_123 = max(s1["high"], s2["high"], s3["high"])
        if (
            zg_123 > zd_123
            and zd_123 <= s3["end_price"] <= zg_123
            and (s0["start_price"] < min_123 or s0["start_price"] > max_123)
        ):
            i = 1

    while i <= n - min_s:
        s1, s2, s3 = confirmed_strokes[i], confirmed_strokes[i + 1], confirmed_strokes[i + 2]
        zd = max(s1["low"], s2["low"], s3["low"])
        zg = min(s1["high"], s2["high"], s3["high"])
        if zg <= zd:
            i += 1
            continue
        if conf.min_zhongshu_width_pct > 0 and zd > 0:
            width_pct = ((zg - zd) / zd) * 100.0
            if width_pct < conf.min_zhongshu_width_pct:
                i += 1
                continue

        dd = min(s1["low"], s2["low"], s3["low"])
        gg = max(s1["high"], s2["high"], s3["high"])
        end_stroke_idx = i + 2

        j = i + 3
        while j < n and (end_stroke_idx - i + 1) < 9:
            sj = confirmed_strokes[j]
            ends_inside = zd <= sj["end_price"] <= zg
            if ends_inside:
                end_stroke_idx = j
                dd = min(dd, sj["low"])
                gg = max(gg, sj["high"])
                j += 1
                continue

            if j + 1 < n:
                s_next = confirmed_strokes[j + 1]
                pulled_back_in = (
                    (sj["end_price"] > zg and s_next["end_price"] <= zg and s_next["high"] >= zd)
                    or (sj["end_price"] < zd and s_next["end_price"] >= zd and s_next["low"] <= zg)
                )
                if pulled_back_in:
                    end_stroke_idx = j + 1
                    dd = min(dd, sj["low"], s_next["low"])
                    gg = max(gg, sj["high"], s_next["high"])
                    j += 2
                    continue
            break

        if (end_stroke_idx - i + 1) < min_s:
            i += 1
            continue

        entry_stroke_idx = i - 1 if i >= 1 else None
        last_s = confirmed_strokes[end_stroke_idx]

        relation = "CONSOLIDATION"
        if pivots_boxes:
            prev_zs = pivots_boxes[-1]
            if zd > prev_zs["zg"]:
                relation = "UP_TREND"
            elif zg < prev_zs["zd"]:
                relation = "DOWN_TREND"

        pivots_boxes.append(
            {
                "index": len(pivots_boxes) + 1,
                "label": f"中枢 Z{len(pivots_boxes) + 1}",
                "zd": round(zd, 4),
                "zg": round(zg, 4),
                "dd": round(dd, 4),
                "gg": round(gg, 4),
                "mid": round((zd + zg) / 2.0, 4),
                "start_stroke_idx": i,
                "end_stroke_idx": end_stroke_idx,
                "entry_stroke_idx": entry_stroke_idx,
                "stroke_count": end_stroke_idx - i + 1,
                "start_idx": s1["start_idx"],
                "end_idx": last_s["end_idx"],
                "start_time": s1["start_time"],
                "end_time": last_s["end_time"],
                "start_label": s1["start_label"],
                "end_label": last_s["end_label"],
                "relation": relation,
            }
        )
        i = end_stroke_idx + 1

    return pivots_boxes


def _causal_trend_direction_at_bar(
    confirmed_strokes: List[Dict[str, Any]],
    bar_idx: int,
) -> str:
    """Estimate prevailing directional bias strictly from strokes completed at or before `bar_idx`."""
    prior = [s for s in confirmed_strokes if s["end_idx"] <= bar_idx][-5:]
    if len(prior) < 3:
        return "NEUTRAL"
    highs = [s["end_price"] for s in prior if s["direction"] == "UP"]
    lows = [s["end_price"] for s in prior if s["direction"] == "DOWN"]
    higher_highs = len(highs) >= 2 and highs[-1] > highs[0]
    higher_lows = len(lows) >= 2 and lows[-1] > lows[0]
    lower_highs = len(highs) >= 2 and highs[-1] < highs[0]
    lower_lows = len(lows) >= 2 and lows[-1] < lows[0]
    if higher_highs and higher_lows:
        return "UP"
    if lower_highs and lower_lows:
        return "DOWN"
    return "NEUTRAL"


def _compute_signal_stop_and_quality(
    sig: Dict[str, Any],
    *,
    zs: Optional[Dict[str, Any]],
    bars: List[Dict[str, Any]],
    atrs: List[float],
    confirmed_strokes: List[Dict[str, Any]],
    cfg: ChanlunConfig,
    ref_price_override: Optional[float] = None,
) -> Dict[str, Any]:
    """Attach causal per-signal reference stop and 0–100 quality breakdown."""
    bar_idx = max(0, min(int(sig["bar_idx"]), len(bars) - 1))
    px = float(sig["price"])
    atr_val = _causal_atr_at(atrs, bar_idx)
    atr_basis = "wilder_atr(quant_core)"
    if atr_val is None:
        # ATR 仍未预热（序列前 period 根）：不编造波动率，退回配置的最小止损百分比，
        # 并把 `stop_basis` 写进信号，前端/审计能看出这条止损不是 ATR 推出来的。
        atr_val = max(px * cfg.stop_min_pct, 1e-4)
        atr_basis = "atr_warmup_fallback(stop_min_pct)"
    cushion = max(atr_val * cfg.stop_atr_mult, px * cfg.stop_min_pct)

    code = sig["code"]
    side = sig["side"]

    if side == "BUY":
        if code == "3B" and zs is not None:
            raw_3b_stop = min(float(zs["zg"]) - cushion * 0.35, px - cushion * 0.65)
            stop_ref = round(max(0.0001, max(raw_3b_stop, px * 0.85)), 4)
        elif code == "2B" and ref_price_override is not None and ref_price_override < px:
            stop_ref = round(max(0.0001, min(ref_price_override * 0.995, px - cushion * 0.7)), 4)
        else:
            stop_ref = round(max(0.0001, px - cushion), 4)
        if stop_ref >= px:
            stop_ref = round(max(0.0001, px * 0.97), 4)
        stop_dist_pct = round(((px - stop_ref) / px) * 100.0, 2) if px > 0 else 0.0
    else:
        if code == "3S" and zs is not None:
            raw_3s_stop = max(float(zs["zd"]) + cushion * 0.35, px + cushion * 0.65)
            stop_ref = round(min(raw_3s_stop, px * 1.18), 4)
        elif code == "2S" and ref_price_override is not None and ref_price_override > px:
            stop_ref = round(min(max(ref_price_override * 1.005, px + cushion * 0.7), px * 1.20), 4)
        else:
            stop_ref = round(px + cushion, 4)
        if stop_ref <= px:
            stop_ref = round(px * 1.03, 4)
        stop_dist_pct = round(((stop_ref - px) / px) * 100.0, 2) if px > 0 else 0.0

    stop_price_delta_pct = round(((stop_ref - px) / px) * 100.0, 2) if px > 0 else 0.0
    stop_direction_label_zh = (
        f"下方 {stop_price_delta_pct:+.1f}% 参考止损"
        if side == "BUY"
        else f"上方 {stop_price_delta_pct:+.1f}% 结构失效位"
    )

    # 1) Divergence / structural geometry component (0..45 pts)
    area_ratio = sig.get("macd_area_ratio")
    if code in ("1B", "1S"):
        ratio_clamped = max(0.0, min(1.0, float(area_ratio) if area_ratio is not None else 0.75))
        base_div = int(round((1.0 - ratio_clamped) * 42.0)) + 12
        if sig.get("divergence_kind") == "TREND":
            base_div += 8
        div_pts = max(10, min(45, base_div))
    elif code in ("3B", "3S") and zs is not None:
        # Clean hold strictly outside [ZD, ZG] without touching mid
        zs_span = max(float(zs["zg"]) - float(zs["zd"]), px * 0.005)
        clearance = (px - float(zs["zg"])) / zs_span if code == "3B" else (float(zs["zd"]) - px) / zs_span
        div_pts = max(18, min(42, int(round(26 + min(1.0, max(0.0, clearance)) * 16))))
    else:
        # 2B / 2S higher-low / lower-high confirmation
        if ref_price_override is not None and px > 0:
            margin_pct = abs(px - ref_price_override) / px * 100.0
            div_pts = max(18, min(40, int(round(24 + min(4.0, margin_pct) * 4.0))))
        else:
            div_pts = 26

    # 2) Zhongshu maturity component (0..25 pts)
    if zs is not None:
        sc = int(zs.get("stroke_count") or 3)
        zs_pts = min(25, 12 + max(0, sc - 3) * 3)
    else:
        zs_pts = 8

    # 3) Trend alignment component (0..30 pts, strictly causal up to `bar_idx`)
    trend_dir = _causal_trend_direction_at_bar(confirmed_strokes, bar_idx)
    if (side == "BUY" and trend_dir == "UP") or (side == "SELL" and trend_dir == "DOWN"):
        trend_pts = 30
    elif trend_dir == "NEUTRAL":
        trend_pts = 20
    else:
        # Counter-trend reversal (e.g. 1B at bottom of downtrend is naturally counter-trend)
        trend_pts = 15 if code in ("1B", "1S") else 10

    total_score = max(0, min(100, div_pts + zs_pts + trend_pts))
    tier = "HIGH" if total_score >= 75 else ("MEDIUM" if total_score >= 50 else "LOW")

    return {
        **sig,
        "stop_ref": stop_ref,
        "stop_distance_pct": stop_dist_pct,
        "stop_price_delta_pct": stop_price_delta_pct,
        "stop_direction_label_zh": stop_direction_label_zh,
        "stop_basis": atr_basis,
        "quality_score": total_score,
        "quality_tier": tier,
        "quality_breakdown": {
            "divergence_pts": div_pts,
            "zhongshu_pts": zs_pts,
            "trend_pts": trend_pts,
            "orderflow_bonus": 0,
        },
        "filtered_by": list(sig.get("filtered_by") or []),
    }


def _detect_buy_sell_points_and_divergences(
    confirmed_strokes: List[Dict[str, Any]],
    zhongshu_list: List[Dict[str, Any]],
    bars: List[Dict[str, Any]],
    atrs: List[float],
    smas: List[Optional[float]],
    cfg: ChanlunConfig,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Identify Chanlun 1B–3S points and split Trend vs Consolidation Divergences."""
    by_end_idx: Dict[int, Dict[str, Any]] = {}
    divergences: List[Dict[str, Any]] = []

    def _record(sig: Dict[str, Any]) -> None:
        priority = {"1B": 3, "3B": 3, "2B": 2, "1S": 3, "3S": 3, "2S": 2}
        e_idx = sig["bar_idx"]
        existing = by_end_idx.get(e_idx)
        if existing is None or priority.get(sig["code"], 1) >= priority.get(existing["code"], 1):
            by_end_idx[e_idx] = sig

    for zs in zhongshu_list:
        # Check internal consolidation divergence inside multi-stroke Zhongshu (>= 5 strokes)
        zs_strokes = confirmed_strokes[zs["start_stroke_idx"] : zs["end_stroke_idx"] + 1]
        up_in = [s for s in zs_strokes if s["direction"] == "UP"]
        dn_in = [s for s in zs_strokes if s["direction"] == "DOWN"]
        if len(up_in) >= 2:
            prev_u, last_u = up_in[-2], up_in[-1]
            if (
                last_u["end_price"] >= prev_u["end_price"]
                and prev_u["macd_area"] > 0
                and last_u["macd_area"] < prev_u["macd_area"] * cfg.divergence_area_ratio
            ):
                ratio_u = round(last_u["macd_area"] / max(prev_u["macd_area"], 1e-9), 3)
                divergences.append(
                    {
                        "kind": "CONSOLIDATION",
                        "kind_label": "盘整顶背驰",
                        "side": "TOP",
                        "bar_idx": last_u["end_idx"],
                        "time": last_u["end_time"],
                        "label": last_u["end_label"],
                        "price": last_u["end_price"],
                        "area_ratio": ratio_u,
                        "zhongshu_label": zs["label"],
                    }
                )
        if len(dn_in) >= 2:
            prev_d, last_d = dn_in[-2], dn_in[-1]
            if (
                last_d["end_price"] <= prev_d["end_price"]
                and prev_d["macd_area"] > 0
                and last_d["macd_area"] < prev_d["macd_area"] * cfg.divergence_area_ratio
            ):
                ratio_d = round(last_d["macd_area"] / max(prev_d["macd_area"], 1e-9), 3)
                divergences.append(
                    {
                        "kind": "CONSOLIDATION",
                        "kind_label": "盘整底背驰",
                        "side": "BOTTOM",
                        "bar_idx": last_d["end_idx"],
                        "time": last_d["end_time"],
                        "label": last_d["end_label"],
                        "price": last_d["end_price"],
                        "area_ratio": ratio_d,
                        "zhongshu_label": zs["label"],
                    }
                )

        entry_s = (
            confirmed_strokes[zs["entry_stroke_idx"]]
            if zs["entry_stroke_idx"] is not None and 0 <= zs["entry_stroke_idx"] < len(confirmed_strokes)
            else None
        )
        exit_idx = zs["end_stroke_idx"] + 1
        if exit_idx >= len(confirmed_strokes):
            continue

        s_exit = confirmed_strokes[exit_idx]

        # --- Upward departure above ZG -> check 1S and 3B ---
        if s_exit["direction"] == "UP" and s_exit["end_price"] > zs["zg"]:
            ref_area = (
                entry_s["macd_area"]
                if (entry_s and entry_s["direction"] == "UP")
                else confirmed_strokes[zs["start_stroke_idx"]]["macd_area"]
            )
            ref_dif = (
                entry_s["dif_peak"]
                if (entry_s and entry_s["direction"] == "UP")
                else confirmed_strokes[zs["start_stroke_idx"]]["dif_peak"]
            )
            is_top_div = (
                s_exit["end_price"] >= zs["gg"]
                and ref_area > 0
                and (
                    s_exit["macd_area"] < ref_area * cfg.divergence_area_ratio
                    or s_exit["dif_peak"] < ref_dif * cfg.divergence_dif_ratio
                )
            )
            if is_top_div:
                div_kind = "TREND" if zs["relation"] == "UP_TREND" else "CONSOLIDATION"
                div_lbl = "趋势顶背驰" if div_kind == "TREND" else "盘整顶背驰"
                area_ratio = round(s_exit["macd_area"] / max(ref_area, 1e-9), 3)
                divergences.append(
                    {
                        "kind": div_kind,
                        "kind_label": div_lbl,
                        "side": "TOP",
                        "bar_idx": s_exit["end_idx"],
                        "time": s_exit["end_time"],
                        "label": s_exit["end_label"],
                        "price": s_exit["end_price"],
                        "area_ratio": area_ratio,
                        "zhongshu_label": zs["label"],
                    }
                )
                sig_1s = _compute_signal_stop_and_quality(
                    {
                        "code": "1S",
                        "name": f"一卖（{div_lbl}）",
                        "side": "SELL",
                        "bar_idx": s_exit["end_idx"],
                        "time": s_exit["end_time"],
                        "label": s_exit["end_label"],
                        "price": s_exit["end_price"],
                        "zhongshu_label": zs["label"],
                        "divergence_kind": div_kind,
                        "divergence_label": div_lbl,
                        "macd_area_ratio": area_ratio,
                        "reason": (
                            f"向上离开{zs['label']}创新高 ({s_exit['end_price']:.2f})，"
                            f"触发{div_lbl}，MACD 多头力度较进入段衰减 ({s_exit['macd_area']:.2f} vs {ref_area:.2f}，比值 {area_ratio:.2f})。"
                        ),
                    },
                    zs=zs,
                    bars=bars,
                    atrs=atrs,
                    confirmed_strokes=confirmed_strokes,
                    cfg=cfg,
                )
                _record(sig_1s)

                if exit_idx + 2 < len(confirmed_strokes):
                    s_bounce = confirmed_strokes[exit_idx + 2]
                    if s_bounce["direction"] == "UP" and s_bounce["end_price"] < s_exit["end_price"]:
                        sig_2s = _compute_signal_stop_and_quality(
                            {
                                "code": "2S",
                                "name": "二卖（次高确认）",
                                "side": "SELL",
                                "bar_idx": s_bounce["end_idx"],
                                "time": s_bounce["end_time"],
                                "label": s_bounce["end_label"],
                                "price": s_bounce["end_price"],
                                "zhongshu_label": zs["label"],
                                "reason": f"一卖回落后次笔反弹高点 ({s_bounce['end_price']:.2f}) 未突破前高 ({s_exit['end_price']:.2f})。",
                            },
                            zs=zs,
                            bars=bars,
                            atrs=atrs,
                            confirmed_strokes=confirmed_strokes,
                            cfg=cfg,
                            ref_price_override=s_exit["end_price"],
                        )
                        _record(sig_2s)

            if exit_idx + 1 < len(confirmed_strokes):
                s_pull = confirmed_strokes[exit_idx + 1]
                if s_pull["direction"] == "DOWN" and s_pull["end_price"] > zs["zg"]:
                    sig_3b = _compute_signal_stop_and_quality(
                        {
                            "code": "3B",
                            "name": "三买（突破回踩不进中枢）",
                            "side": "BUY",
                            "bar_idx": s_pull["end_idx"],
                            "time": s_pull["end_time"],
                            "label": s_pull["end_label"],
                            "price": s_pull["end_price"],
                            "zhongshu_label": zs["label"],
                            "reason": (
                                f"向上突破{zs['label']}后，次笔回踩低点 ({s_pull['end_price']:.2f}) "
                                f"稳守中枢上沿 ZG ({zs['zg']:.2f}) 之上。"
                            ),
                        },
                        zs=zs,
                        bars=bars,
                        atrs=atrs,
                        confirmed_strokes=confirmed_strokes,
                        cfg=cfg,
                    )
                    _record(sig_3b)

        # --- Downward departure below ZD -> check 1B and 3S ---
        elif s_exit["direction"] == "DOWN" and s_exit["end_price"] < zs["zd"]:
            ref_area = (
                entry_s["macd_area"]
                if (entry_s and entry_s["direction"] == "DOWN")
                else confirmed_strokes[zs["start_stroke_idx"]]["macd_area"]
            )
            ref_dif = (
                entry_s["dif_peak"]
                if (entry_s and entry_s["direction"] == "DOWN")
                else confirmed_strokes[zs["start_stroke_idx"]]["dif_peak"]
            )
            is_bot_div = (
                s_exit["end_price"] <= zs["dd"]
                and ref_area > 0
                and (
                    s_exit["macd_area"] < ref_area * cfg.divergence_area_ratio
                    or s_exit["dif_peak"] > ref_dif * cfg.divergence_dif_ratio
                )
            )
            if is_bot_div:
                div_kind = "TREND" if zs["relation"] == "DOWN_TREND" else "CONSOLIDATION"
                div_lbl = "趋势底背驰" if div_kind == "TREND" else "盘整底背驰"
                area_ratio = round(s_exit["macd_area"] / max(ref_area, 1e-9), 3)
                divergences.append(
                    {
                        "kind": div_kind,
                        "kind_label": div_lbl,
                        "side": "BOTTOM",
                        "bar_idx": s_exit["end_idx"],
                        "time": s_exit["end_time"],
                        "label": s_exit["end_label"],
                        "price": s_exit["end_price"],
                        "area_ratio": area_ratio,
                        "zhongshu_label": zs["label"],
                    }
                )
                sig_1b = _compute_signal_stop_and_quality(
                    {
                        "code": "1B",
                        "name": f"一买（{div_lbl}）",
                        "side": "BUY",
                        "bar_idx": s_exit["end_idx"],
                        "time": s_exit["end_time"],
                        "label": s_exit["end_label"],
                        "price": s_exit["end_price"],
                        "zhongshu_label": zs["label"],
                        "divergence_kind": div_kind,
                        "divergence_label": div_lbl,
                        "macd_area_ratio": area_ratio,
                        "reason": (
                            f"向下离开{zs['label']}创新低 ({s_exit['end_price']:.2f})，"
                            f"触发{div_lbl}，MACD 空头力度较进入段明显衰竭 ({s_exit['macd_area']:.2f} vs {ref_area:.2f}，比值 {area_ratio:.2f})。"
                        ),
                    },
                    zs=zs,
                    bars=bars,
                    atrs=atrs,
                    confirmed_strokes=confirmed_strokes,
                    cfg=cfg,
                )
                _record(sig_1b)

                if exit_idx + 2 < len(confirmed_strokes):
                    s_pull2 = confirmed_strokes[exit_idx + 2]
                    if s_pull2["direction"] == "DOWN" and s_pull2["end_price"] > s_exit["end_price"]:
                        sig_2b = _compute_signal_stop_and_quality(
                            {
                                "code": "2B",
                                "name": "二买（次低不破前低）",
                                "side": "BUY",
                                "bar_idx": s_pull2["end_idx"],
                                "time": s_pull2["end_time"],
                                "label": s_pull2["end_label"],
                                "price": s_pull2["end_price"],
                                "zhongshu_label": zs["label"],
                                "reason": f"一买反弹后二次回踩低点 ({s_pull2['end_price']:.2f}) 高于前低 ({s_exit['end_price']:.2f})。",
                            },
                            zs=zs,
                            bars=bars,
                            atrs=atrs,
                            confirmed_strokes=confirmed_strokes,
                            cfg=cfg,
                            ref_price_override=s_exit["end_price"],
                        )
                        _record(sig_2b)

            if exit_idx + 1 < len(confirmed_strokes):
                s_rebound = confirmed_strokes[exit_idx + 1]
                if s_rebound["direction"] == "UP" and s_rebound["end_price"] < zs["zd"]:
                    sig_3s = _compute_signal_stop_and_quality(
                        {
                            "code": "3S",
                            "name": "三卖（破位反抽不回中枢）",
                            "side": "SELL",
                            "bar_idx": s_rebound["end_idx"],
                            "time": s_rebound["end_time"],
                            "label": s_rebound["end_label"],
                            "price": s_rebound["end_price"],
                            "zhongshu_label": zs["label"],
                            "reason": (
                                f"向下跌破{zs['label']}后，次笔反抽高点 ({s_rebound['end_price']:.2f}) "
                                f"受阻于中枢下沿 ZD ({zs['zd']:.2f}) 下方。"
                            ),
                        },
                        zs=zs,
                        bars=bars,
                        atrs=atrs,
                        confirmed_strokes=confirmed_strokes,
                        cfg=cfg,
                    )
                    _record(sig_3s)

    if not zhongshu_list and len(confirmed_strokes) >= 3:
        s_a, s_b, s_c = confirmed_strokes[-3], confirmed_strokes[-2], confirmed_strokes[-1]
        if (
            s_a["direction"] == "DOWN"
            and s_b["direction"] == "UP"
            and s_c["direction"] == "DOWN"
            and s_c["end_price"] > s_a["end_price"]
            and s_b["end_price"] > s_a["start_price"] * 0.98
        ):
            sig_2b_fb = _compute_signal_stop_and_quality(
                {
                    "code": "2B",
                    "name": "二买（底抬高结构）",
                    "side": "BUY",
                    "bar_idx": s_c["end_idx"],
                    "time": s_c["end_time"],
                    "label": s_c["end_label"],
                    "price": s_c["end_price"],
                    "zhongshu_label": None,
                    "reason": f"回调低点 ({s_c['end_price']:.2f}) 稳守前低 ({s_a['end_price']:.2f}) 之上，形成底抬高结构。",
                },
                zs=None,
                bars=bars,
                atrs=atrs,
                confirmed_strokes=confirmed_strokes,
                cfg=cfg,
                ref_price_override=s_a["end_price"],
            )
            _record(sig_2b_fb)

    raw_signals = [by_end_idx[k] for k in sorted(by_end_idx.keys())]

    # Apply optional spacing filter & causal MA trend filter (zero filtering when defaults are off)
    final_signals: List[Dict[str, Any]] = []
    last_bar_by_code: Dict[str, int] = {}
    for sig in raw_signals:
        code = sig["code"]
        b_idx = int(sig["bar_idx"])
        filtered_reasons: List[str] = []

        if cfg.min_signal_spacing_bars > 0:
            prev_b = last_bar_by_code.get(code)
            if prev_b is not None and (b_idx - prev_b) < cfg.min_signal_spacing_bars:
                filtered_reasons.append("SIGNAL_SPACING")

        if cfg.ma_trend_filter and b_idx < len(smas) and smas[b_idx] is not None:
            ma_val = float(smas[b_idx])
            bar_c = float(bars[b_idx]["close"])
            if (sig["side"] == "BUY" and bar_c < ma_val) or (sig["side"] == "SELL" and bar_c > ma_val):
                filtered_reasons.append(f"MA{cfg.ma_trend_period}_TREND")

        if filtered_reasons:
            # Spacing filter removes redundant duplicate in strict preset; MA filter keeps signal tagged transparently
            if "SIGNAL_SPACING" in filtered_reasons:
                continue
            sig = {**sig, "filtered_by": filtered_reasons}

        last_bar_by_code[code] = b_idx
        final_signals.append(sig)

    # Deduplicate divergences chronologically by (bar_idx, side)
    div_map: Dict[Tuple[int, str], Dict[str, Any]] = {}
    for dv in divergences:
        key = (int(dv["bar_idx"]), str(dv["side"]))
        if key not in div_map or dv["kind"] == "TREND":
            div_map[key] = dv
    dedup_divs = [div_map[k] for k in sorted(div_map.keys())]

    return final_signals, dedup_divs


def predict_pending_signals(
    *,
    bars: List[Dict[str, Any]],
    confirmed_strokes: List[Dict[str, Any]],
    all_strokes: List[Dict[str, Any]],
    zhongshu_list: List[Dict[str, Any]],
    signals: List[Dict[str, Any]],
    atrs: List[float],
    cfg: ChanlunConfig,
) -> List[Dict[str, Any]]:
    """Generate causal live pending structural trigger watch table (`B1 / B2 / B3 / S1 / S3`)."""
    if not bars or not confirmed_strokes:
        return []

    last_bar = bars[-1]
    cur_px = float(last_bar["close"])
    cur_idx = int(last_bar["idx"])
    atr_now = _causal_atr_at(atrs, len(atrs) - 1) if atrs else None
    if atr_now is None:
        atr_now = max(cur_px * cfg.stop_min_pct, 1e-4)
    cushion = max(atr_now * cfg.stop_atr_mult, cur_px * cfg.stop_min_pct)
    last_zs = zhongshu_list[-1] if zhongshu_list else None
    recent_sig_codes = {s["code"] for s in signals if (cur_idx - int(s["bar_idx"])) <= 3}
    active_stroke = all_strokes[-1] if all_strokes else confirmed_strokes[-1]

    pending: List[Dict[str, Any]] = []

    def _add(
        *,
        code: str,
        name: str,
        side: str,
        trigger_price: float,
        stop_ref: float,
        status: str,
        status_label_zh: str,
        condition_zh: str,
        zs_label: Optional[str],
    ) -> None:
        if trigger_price <= 0:
            return
        dist_pct = round(((cur_px - trigger_price) / trigger_price) * 100.0, 2)
        abs_dist = abs(dist_pct)
        stop_dist_pct = (
            round(((cur_px - stop_ref) / cur_px) * 100.0, 2)
            if side == "BUY"
            else round(((stop_ref - cur_px) / cur_px) * 100.0, 2)
        )
        stop_price_delta_pct = round(((stop_ref - cur_px) / cur_px) * 100.0, 2) if cur_px > 0 else 0.0
        stop_dir_zh = (
            f"现价下方 {stop_price_delta_pct:+.1f}% 止损"
            if side == "BUY"
            else f"现价上方 {stop_price_delta_pct:+.1f}% 失效位"
        )
        is_near = bool(status != "TRIGGERED" and abs_dist <= cfg.proximity_alert_pct)
        pending.append(
            {
                "code": code,
                "name": name,
                "side": side,
                "trigger_price": round(trigger_price, 4),
                "current_price": round(cur_px, 4),
                "distance_pct": dist_pct,
                "abs_distance_pct": round(abs_dist, 2),
                "stop_ref": round(stop_ref, 4),
                "stop_distance_pct": stop_dist_pct,
                "stop_price_delta_pct": stop_price_delta_pct,
                "stop_direction_label_zh": stop_dir_zh,
                "status": status,
                "status_label_zh": status_label_zh,
                "condition_zh": condition_zh,
                "zhongshu_label": zs_label,
                "is_near": is_near,
            }
        )

    if last_zs is not None:
        zg = float(last_zs["zg"])
        zd = float(last_zs["zd"])
        gg = float(last_zs["gg"])
        dd = float(last_zs["dd"])
        zs_lbl = last_zs["label"]
        stop_3b = max(0.0001, max(min(zg - cushion * 0.35, cur_px - cushion * 0.65), min(zd, cur_px * 0.95) if cur_px > zd else trigger_floor)) if False else max(0.0001, max(zd, min(zg - cushion * 0.35, cur_px - cushion * 0.65)) if cur_px >= zg else max(0.0001, min(zd, zg - cushion * 0.65)))
        stop_3s = min(max(zd + cushion * 0.35, cur_px + cushion * 0.65), cur_px * 1.18)

        # 1) 3B (三买预判): Breakout above ZG and pullback holding ZG
        if "3B" in recent_sig_codes:
            _add(
                code="3B",
                name="三买（回踩不进中枢）",
                side="BUY",
                trigger_price=zg,
                stop_ref=stop_3b,
                status="TRIGGERED",
                status_label_zh="已触发",
                condition_zh=f"近 3 根 K 线已确认站稳 {zs_lbl} 上沿 ZG ({zg:.2f}) 的三买结构。",
                zs_label=zs_lbl,
            )
        elif cur_px >= zg:
            _add(
                code="3B",
                name="三买（回踩不进中枢）",
                side="BUY",
                trigger_price=zg,
                stop_ref=stop_3b,
                status="FORMING",
                status_label_zh="形成中",
                condition_zh=f"现价已位于 {zs_lbl} 上沿 ZG ({zg:.2f}) 上方，观察次笔回踩不破 ZG 形成底分型。",
                zs_label=zs_lbl,
            )
        else:
            _add(
                code="3B",
                name="三买（回踩不进中枢）",
                side="BUY",
                trigger_price=zg,
                stop_ref=max(0.0001, max(zd, zg - cushion)),
                status="WAITING",
                status_label_zh="等待突破",
                condition_zh=f"等待放量向上离开 {zs_lbl} 上沿 ZG ({zg:.2f}) 后，再观察回踩不进中枢。",
                zs_label=zs_lbl,
            )

        # 2) 1B (一买底背驰预判): Downward departure below DD with MACD exhaustion
        if "1B" in recent_sig_codes:
            _add(
                code="1B",
                name="一买（底背驰反转）",
                side="BUY",
                trigger_price=dd,
                stop_ref=max(0.0001, dd - cushion),
                status="TRIGGERED",
                status_label_zh="已触发",
                condition_zh=f"近 3 根 K 线已确认离开 {zs_lbl} 的底背驰一买信号。",
                zs_label=zs_lbl,
            )
        elif cur_px <= dd:
            _add(
                code="1B",
                name="一买（底背驰反转）",
                side="BUY",
                trigger_price=dd,
                stop_ref=max(0.0001, cur_px - cushion),
                status="OBSERVING_DIVERGENCE",
                status_label_zh="观察背驰",
                condition_zh=f"现价已破 {zs_lbl} 区间低点 DD ({dd:.2f})，正在观察 MACD 空头面积衰减与底分型确认。",
                zs_label=zs_lbl,
            )
        elif cur_px <= zg:
            _add(
                code="1B",
                name="一买（底背驰反转）",
                side="BUY",
                trigger_price=dd,
                stop_ref=max(0.0001, dd - cushion),
                status="WAITING",
                status_label_zh="等待触发",
                condition_zh=f"若向下跌破 {zs_lbl} 区间极低 DD ({dd:.2f}) 且 MACD 绿柱面积萎缩，将构筑一买。",
                zs_label=zs_lbl,
            )

        # 3) 1S (一卖顶背驰预判): Upward departure above GG with MACD exhaustion
        if "1S" in recent_sig_codes:
            _add(
                code="1S",
                name="一卖（顶背驰减仓）",
                side="SELL",
                trigger_price=gg,
                stop_ref=gg + cushion,
                status="TRIGGERED",
                status_label_zh="已触发",
                condition_zh=f"近 3 根 K 线已确认离开 {zs_lbl} 的顶背驰一卖信号。",
                zs_label=zs_lbl,
            )
        elif cur_px >= gg:
            _add(
                code="1S",
                name="一卖（顶背驰减仓）",
                side="SELL",
                trigger_price=gg,
                stop_ref=cur_px + cushion,
                status="OBSERVING_DIVERGENCE",
                status_label_zh="观察背驰",
                condition_zh=f"现价已突破 {zs_lbl} 极高 GG ({gg:.2f})，观察 MACD 红柱力度是否不及进入段。",
                zs_label=zs_lbl,
            )
        elif cur_px >= zd:
            _add(
                code="1S",
                name="一卖（顶背驰减仓）",
                side="SELL",
                trigger_price=gg,
                stop_ref=gg + cushion,
                status="WAITING",
                status_label_zh="等待触发",
                condition_zh=f"若向上突破 {zs_lbl} 前高 GG ({gg:.2f}) 但 MACD 动能衰减，将形成一卖风险提示。",
                zs_label=zs_lbl,
            )

        # 4) 3S (三卖反抽预判): Breakdown below ZD and weak rebound failing below ZD
        if "3S" in recent_sig_codes:
            _add(
                code="3S",
                name="三卖（反抽不回中枢）",
                side="SELL",
                trigger_price=zd,
                stop_ref=stop_3s,
                status="TRIGGERED",
                status_label_zh="已触发",
                condition_zh=f"近 3 根 K 线已确认反抽受阻于 {zs_lbl} 下沿 ZD ({zd:.2f}) 下方的三卖信号。",
                zs_label=zs_lbl,
            )
        elif cur_px <= zd:
            _add(
                code="3S",
                name="三卖（反抽不回中枢）",
                side="SELL",
                trigger_price=zd,
                stop_ref=stop_3s,
                status="FORMING",
                status_label_zh="形成中",
                condition_zh=f"现价位于 {zs_lbl} 下沿 ZD ({zd:.2f}) 下方，若次笔反抽受阻于 ZD 下方将确认三卖。",
                zs_label=zs_lbl,
            )

    # 5) 2B (二买回踩预判) if recent 1B exists within last 25 bars and price bounced above it
    recent_1b = next((s for s in reversed(signals) if s["code"] == "1B" and (cur_idx - int(s["bar_idx"])) <= 25), None)
    if recent_1b is not None and "2B" not in recent_sig_codes:
        low_1b = float(recent_1b["price"])
        if cur_px > low_1b * 1.01 and active_stroke["direction"] in ("UP", "DOWN"):
            retest_px = round(low_1b + (cur_px - low_1b) * 0.382, 4)
            _add(
                code="2B",
                name="二买（回踩不破一买低点）",
                side="BUY",
                trigger_price=retest_px,
                stop_ref=round(low_1b * 0.995, 4),
                status="FORMING" if active_stroke["direction"] == "DOWN" else "WAITING",
                status_label_zh="回踩形成中" if active_stroke["direction"] == "DOWN" else "等待回踩",
                condition_zh=f"一买 ({low_1b:.2f}) 反弹后等待次笔回踩，只要不破 {low_1b:.2f} 并出底分型即确认二买。",
                zs_label=recent_1b.get("zhongshu_label"),
            )

    # Sort closest triggers first (keep TRIGGERED items last)
    pending.sort(key=lambda item: (1 if item["status"] == "TRIGGERED" else 0, item["abs_distance_pct"]))
    return pending


def _build_diagnostics(
    *,
    cfg: ChanlunConfig,
    bars: List[Dict[str, Any]],
    merged: List[Dict[str, Any]],
    fractals: List[Dict[str, Any]],
    strokes: List[Dict[str, Any]],
    confirmed_strokes: List[Dict[str, Any]],
    segments: List[Dict[str, Any]],
    zhongshu: List[Dict[str, Any]],
    divergences: List[Dict[str, Any]],
    signals: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Compute end-to-end pipeline statistics and mathematical invariant checks."""
    raw_n = len(bars)
    merged_n = len(merged)
    merge_ratio = round(((raw_n - merged_n) / raw_n) * 100.0, 1) if raw_n > 0 else 0.0

    same_dir_pairs = sum(
        1 for a, b in zip(fractals, fractals[1:]) if a["type"] == b["type"]
    )

    strokes_alternate = all(
        a["direction"] != b["direction"] for a, b in zip(confirmed_strokes, confirmed_strokes[1:])
    )
    strokes_chronological = all(s["start_idx"] < s["end_idx"] for s in strokes) and all(
        a["end_idx"] == b["start_idx"] for a, b in zip(confirmed_strokes, confirmed_strokes[1:])
    )
    zhongshu_valid = all(
        z["stroke_count"] >= cfg.min_zhongshu_strokes
        and z["zg"] > z["zd"]
        and z["gg"] >= z["zg"]
        and z["dd"] <= z["zd"]
        and z["start_idx"] < z["end_idx"]
        for z in zhongshu
    )

    sig_counts = {code: 0 for code in ("1B", "2B", "3B", "1S", "2S", "3S")}
    for s in signals:
        c = s.get("code")
        if c in sig_counts:
            sig_counts[c] += 1

    trend_div_cnt = sum(1 for d in divergences if d["kind"] == "TREND")
    cons_div_cnt = sum(1 for d in divergences if d["kind"] == "CONSOLIDATION")

    return {
        "preset": cfg.preset,
        "min_merged_bars": cfg.min_merged_gap + 1,
        "ma_trend_filter": cfg.ma_trend_filter,
        "ma_trend_period": cfg.ma_trend_period,
        "raw_bars_count": raw_n,
        "merged_bars_count": merged_n,
        "containment_merge_ratio_pct": merge_ratio,
        "fractals_count": len(fractals),
        "consecutive_same_dir_fractals": same_dir_pairs,
        "confirmed_strokes_count": len(confirmed_strokes),
        "forming_strokes_count": len(strokes) - len(confirmed_strokes),
        "segments_count": len(segments),
        "zhongshu_count": len(zhongshu),
        "trend_divergences_count": trend_div_cnt,
        "consolidation_divergences_count": cons_div_cnt,
        "signal_counts": sig_counts,
        "invariants": {
            "strokes_alternate": strokes_alternate,
            "strokes_chronological": strokes_chronological,
            "zhongshu_valid": zhongshu_valid,
            "all_passed": bool(strokes_alternate and strokes_chronological and zhongshu_valid),
        },
        "indicator_conventions": {
            "atr": "wilder, quant_core.indicators.atr, warmup→NaN (stop_basis 标注是否退回 stop_min_pct)",
            "sma": "quant_core.indicators.sma, warmup→None",
            "macd": "dif/dea 与 quant_core.indicators.macd 同值；macd_hist = 2×(dif-dea)（国内行情软件展示口径）",
            "macd_hist_convention": "2*(dif-dea)",
        },
    }


def _apply_causal_orderflow_resonance(
    signals: List[Dict[str, Any]],
    bars: List[Dict[str, Any]],
    *,
    orderflow_events: Optional[Sequence[Dict[str, Any]]] = None,
    delta_source: str = "BAR_PROXY",
) -> List[Dict[str, Any]]:
    """Boost Chanlun signal `quality_score` (+10 max, capped at 100) when causal orderflow confirms.

    Strict zero-lookahead guarantee: only events with `confirm_idx <= signal["bar_idx"]`
    and within `[bar_idx - 6, bar_idx]` can confirm a signal.
    """
    if not signals or len(bars) < 15:
        return signals

    events: Sequence[Dict[str, Any]]
    if orderflow_events is not None:
        events = orderflow_events
    else:
        try:
            from orderflow.cvd import compute_cvd_and_divergences
            from orderflow.pulse import compute_delta_pulse
            from orderflow.sources import attach_bar_proxy_delta

            of_bars = attach_bar_proxy_delta(bars)
            cvd_res = compute_cvd_and_divergences(of_bars, is_intraday=False, anchor="session")
            pulse_res = compute_delta_pulse(of_bars)
            events = sorted(
                [
                    *(cvd_res.get("divergences") or []),
                    *(pulse_res.get("climax_markers") or []),
                    *(pulse_res.get("absorption_prints") or []),
                ],
                key=lambda item: int(item.get("confirm_idx", 0)),
            )
        except Exception:
            return signals

    if not events:
        return signals

    enriched: List[Dict[str, Any]] = []
    for sig in signals:
        b_idx = int(sig["bar_idx"])
        want_side = "BULLISH" if sig.get("side") == "BUY" else "BEARISH"
        matched = None
        for ev in reversed(events):
            c_idx = int(ev.get("confirm_idx", -1))
            if c_idx <= b_idx and (b_idx - c_idx) <= 6 and ev.get("side") == want_side:
                matched = ev
                break
        if matched is None:
            enriched.append(sig)
            continue

        base_score = int(sig.get("quality_score") or 0)
        bonus = max(0, min(10, 100 - base_score))
        new_score = min(100, base_score + bonus)
        new_tier = "HIGH" if new_score >= 75 else ("MEDIUM" if new_score >= 50 else "LOW")
        bd = dict(sig.get("quality_breakdown") or {})
        bd["orderflow_bonus"] = bonus
        enriched.append(
            {
                **sig,
                "quality_score": new_score,
                "quality_tier": new_tier,
                "quality_breakdown": bd,
                "orderflow_resonance": {
                    "confirmed": True,
                    "bonus_pts": bonus,
                    "event_kind": matched.get("kind"),
                    "label_zh": matched.get("label_zh") or "订单流共振确认",
                    "delta_source": delta_source,
                },
            }
        )
    return enriched


def compute_chanlun_signal_event_study(
    bars: Sequence[Dict[str, Any]],
    signals: Sequence[Dict[str, Any]],
    fractals: Sequence[Dict[str, Any]],
    *,
    roundtrip_cost_pct: float = 0.25,
) -> Dict[str, Any]:
    """Evaluate historical Chanlun B/S signals strictly at post-confirmation NEXT_OPEN (`open[confirm_raw_idx + 1]`).

    Never measures entry from the hindsight fractal extremum (`bar_idx`), eliminating
    fractal-confirmation lookahead bias (P1-04).
    """
    n_bars = len(bars)
    confirm_by_raw: Dict[int, int] = {}
    for fr in fractals:
        r_i = int(fr.get("raw_idx", -1))
        c_i = int(fr.get("confirm_raw_idx", r_i + 1))
        if r_i >= 0:
            confirm_by_raw[r_i] = max(confirm_by_raw.get(r_i, 0), c_i)

    horizons = (5, 10, 20)
    by_code_rows: Dict[str, List[Dict[str, Any]]] = {}
    unsettled_count = 0
    lags: List[int] = []
    extremum_slippages: List[float] = []

    for sig in signals:
        b_idx = int(sig.get("bar_idx", -1))
        if b_idx < 0 or b_idx >= n_bars:
            continue
        conf_idx = max(b_idx + 1, confirm_by_raw.get(b_idx, b_idx + 1))
        entry_idx = conf_idx + 1
        if entry_idx >= n_bars:
            unsettled_count += 1
            continue

        entry_px = float(bars[entry_idx].get("open") or bars[entry_idx].get("close") or 0.0)
        ext_px = float(sig.get("price") or 0.0)
        if entry_px <= 0 or ext_px <= 0:
            continue

        side = str(sig.get("side") or "BUY").upper()
        code = str(sig.get("code") or "1B")
        lag = conf_idx - b_idx
        lags.append(lag)
        slip_vs_ext = (
            ((entry_px - ext_px) / ext_px) * 100.0
            if side == "BUY"
            else ((ext_px - entry_px) / ext_px) * 100.0
        )
        extremum_slippages.append(slip_vs_ext)

        stop_ref = float(sig.get("stop_ref") or 0.0)
        if side == "BUY":
            eff_stop = stop_ref if 0 < stop_ref < entry_px else entry_px * 0.94
            risk_unit = max(entry_px - eff_stop, entry_px * 0.01)
            target_2r = entry_px + 2.0 * risk_unit
        else:
            eff_stop = stop_ref if stop_ref > entry_px else entry_px * 1.06
            risk_unit = max(eff_stop - entry_px, entry_px * 0.01)
            target_2r = max(0.0001, entry_px - 2.0 * risk_unit)

        max_h_avail = n_bars - 1 - entry_idx
        if max_h_avail < 5:
            unsettled_count += 1
            continue

        horizon_rets: Dict[int, Optional[float]] = {}
        for h in horizons:
            if entry_idx + h < n_bars:
                exit_px = float(bars[entry_idx + h]["close"])
                gross = (
                    ((exit_px - entry_px) / entry_px) * 100.0
                    if side == "BUY"
                    else ((entry_px - exit_px) / entry_px) * 100.0
                )
                horizon_rets[h] = round(gross - roundtrip_cost_pct, 3)
            else:
                horizon_rets[h] = None

        window_end = min(n_bars, entry_idx + 21)
        fwd_slice = bars[entry_idx:window_end]
        if side == "BUY":
            mfe = max(((float(b["high"]) - entry_px) / entry_px) * 100.0 for b in fwd_slice)
            mae = min(((float(b["low"]) - entry_px) / entry_px) * 100.0 for b in fwd_slice)
        else:
            mfe = max(((entry_px - float(b["low"])) / entry_px) * 100.0 for b in fwd_slice)
            mae = min(((entry_px - float(b["high"])) / entry_px) * 100.0 for b in fwd_slice)

        # Conservative stop-first intrabar 2R check
        outcome_2r = "OPEN"
        for b in fwd_slice:
            hi = float(b["high"])
            lo = float(b["low"])
            if side == "BUY":
                if lo <= eff_stop:
                    outcome_2r = "STOP"
                    break
                if hi >= target_2r:
                    outcome_2r = "HIT_2R"
                    break
            else:
                if hi >= eff_stop:
                    outcome_2r = "STOP"
                    break
                if lo <= target_2r:
                    outcome_2r = "HIT_2R"
                    break

        rec = {
            "code": code,
            "side": side,
            "ret_5": horizon_rets[5],
            "ret_10": horizon_rets[10],
            "ret_20": horizon_rets[20],
            "mfe_pct": round(mfe, 2),
            "mae_pct": round(mae, 2),
            "hit_2r": outcome_2r == "HIT_2R",
            "hit_stop": outcome_2r == "STOP",
        }
        by_code_rows.setdefault(code, []).append(rec)

    def _summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        n = len(rows)
        if n == 0:
            return {
                "settled_count": 0,
                "small_sample": True,
                "win_rate_5b_pct": None,
                "avg_net_ret_5b_pct": None,
                "win_rate_10b_pct": None,
                "avg_net_ret_10b_pct": None,
                "win_rate_20b_pct": None,
                "avg_net_ret_20b_pct": None,
                "hit_2r_before_stop_pct": None,
                "mean_mfe_pct": None,
                "mean_mae_pct": None,
            }

        def _h_stats(key: str) -> tuple[Optional[float], Optional[float]]:
            vals = [float(r[key]) for r in rows if r.get(key) is not None]
            if not vals:
                return None, None
            wr = round((sum(1 for v in vals if v > 0) / len(vals)) * 100.0, 1)
            avg = round(sum(vals) / len(vals), 2)
            return wr, avg

        wr5, avg5 = _h_stats("ret_5")
        wr10, avg10 = _h_stats("ret_10")
        wr20, avg20 = _h_stats("ret_20")
        hit2r = round((sum(1 for r in rows if r["hit_2r"]) / n) * 100.0, 1)
        mfe_avg = round(sum(float(r["mfe_pct"]) for r in rows) / n, 2)
        mae_avg = round(sum(float(r["mae_pct"]) for r in rows) / n, 2)
        return {
            "settled_count": n,
            "small_sample": n < 10,
            "win_rate_5b_pct": wr5,
            "avg_net_ret_5b_pct": avg5,
            "win_rate_10b_pct": wr10,
            "avg_net_ret_10b_pct": avg10,
            "win_rate_20b_pct": wr20,
            "avg_net_ret_20b_pct": avg20,
            "hit_2r_before_stop_pct": hit2r,
            "mean_mfe_pct": mfe_avg,
            "mean_mae_pct": mae_avg,
        }

    all_rows = [r for sub in by_code_rows.values() for r in sub]
    buy_rows = [r for r in all_rows if r["side"] == "BUY"]
    sell_rows = [r for r in all_rows if r["side"] == "SELL"]
    by_code_summary = {
        c: _summarize(by_code_rows.get(c, []))
        for c in ("1B", "2B", "3B", "1S", "2S", "3S")
        if by_code_rows.get(c)
    }

    return {
        "entry_basis": "POST_CONFIRMATION_NEXT_OPEN",
        "entry_basis_label_zh": "分型确认后次根 K 线开盘可交易口径（已扣除双边摩擦成本，严禁按极值点事后计价）",
        "roundtrip_cost_pct": round(roundtrip_cost_pct, 3),
        "total_detected": len(signals),
        "settled_count": len(all_rows),
        "unsettled_count": unsettled_count,
        "small_sample": len(all_rows) < 10,
        "avg_confirmation_lag_bars": round(sum(lags) / len(lags), 2) if lags else None,
        "avg_entry_vs_extremum_pct": round(sum(extremum_slippages) / len(extremum_slippages), 2) if extremum_slippages else None,
        "overall": _summarize(all_rows),
        "buy_signals": _summarize(buy_rows),
        "sell_signals": _summarize(sell_rows),
        "by_code": by_code_summary,
    }


def analyze_chanlun(
    raw_bars: Sequence[Dict[str, Any]],
    *,
    preset: Optional[str] = None,
    config: Optional[ChanlunConfig] = None,
    ma_trend_filter: Optional[bool] = None,
    orderflow_events: Optional[Sequence[Dict[str, Any]]] = None,
    roundtrip_cost_pct: float = 0.25,
) -> Dict[str, Any]:
    """Run complete anti-lookahead Chanlun structural decomposition on `raw_bars`."""
    cfg = config or resolve_chanlun_config(preset, ma_trend_filter=ma_trend_filter)
    bars = _clean_bars_with_macd(raw_bars, cfg=cfg)
    if len(bars) < 10:
        empty_diag = _build_diagnostics(
            cfg=cfg,
            bars=bars,
            merged=bars,
            fractals=[],
            strokes=[],
            confirmed_strokes=[],
            segments=[],
            zhongshu=[],
            divergences=[],
            signals=[],
        )
        return {
            "preset": cfg.preset,
            "bars": bars,
            "bars_count": len(bars),
            "merged_count": len(bars),
            "insufficient_data": True,
            "fractals": [],
            "strokes": [],
            "segments": [],
            "zhongshu": [],
            "divergences": [],
            "signals": [],
            "pending": [],
            "signal_stats": compute_chanlun_signal_event_study([], [], [], roundtrip_cost_pct=roundtrip_cost_pct),
            "diagnostics": empty_diag,
        }

    atrs = _compute_causal_atr_series(bars, period=cfg.atr_period)
    smas = _compute_causal_sma_series(bars, period=cfg.ma_trend_period)
    merged = _merge_contained_bars(bars)
    fractals = _detect_fractals(merged, bars)
    strokes, _ = _build_strokes(fractals, bars, cfg=cfg)
    confirmed_strokes = [s for s in strokes if s["confirmed"]]
    segments = _build_segments(confirmed_strokes)
    zhongshu = _build_zhongshu(confirmed_strokes, cfg=cfg)
    signals, divergences = _detect_buy_sell_points_and_divergences(
        confirmed_strokes,
        zhongshu,
        bars,
        atrs,
        smas,
        cfg,
    )
    signals = _apply_causal_orderflow_resonance(
        signals,
        bars,
        orderflow_events=orderflow_events,
    )
    pending = predict_pending_signals(
        bars=bars,
        confirmed_strokes=confirmed_strokes,
        all_strokes=strokes,
        zhongshu_list=zhongshu,
        signals=signals,
        atrs=atrs,
        cfg=cfg,
    )
    diagnostics = _build_diagnostics(
        cfg=cfg,
        bars=bars,
        merged=merged,
        fractals=fractals,
        strokes=strokes,
        confirmed_strokes=confirmed_strokes,
        segments=segments,
        zhongshu=zhongshu,
        divergences=divergences,
        signals=signals,
    )
    signal_stats = compute_chanlun_signal_event_study(
        bars,
        signals,
        fractals,
        roundtrip_cost_pct=roundtrip_cost_pct,
    )

    return {
        "preset": cfg.preset,
        "bars": bars,
        "bars_count": len(bars),
        "merged_count": len(merged),
        "insufficient_data": False,
        "fractals": fractals,
        "strokes": strokes,
        "segments": segments,
        "zhongshu": zhongshu,
        "divergences": divergences,
        "signals": signals,
        "pending": pending,
        "signal_stats": signal_stats,
        "diagnostics": diagnostics,
    }


def analyze_chanlun_fast_for_backtest(
    raw_bars: Sequence[Dict[str, Any]],
    *,
    preset: Optional[str] = None,
    config: Optional[ChanlunConfig] = None,
    ma_trend_filter: Optional[bool] = None,
) -> Dict[str, Any]:
    """Lightweight strictly-causal Chanlun structural step for walk-forward backtests.

    Runs the exact same containment merge, fractal, stroke, zhongshu, and buy/sell signal
    pipeline as `analyze_chanlun`, while skipping chart-only stages (segments, pending alerts,
    diagnostics, orderflow resonance, and O(W^2) event-study statistics) that backtest signal
    generation does not consume. Produces 100% bit-identical signals & zhongshu bounds.
    """
    cfg = config or resolve_chanlun_config(preset, ma_trend_filter=ma_trend_filter)
    bars = _clean_bars_with_macd(raw_bars, cfg=cfg)
    if len(bars) < 15:
        return {"bars": bars, "signals": [], "zhongshu": []}

    atrs = _compute_causal_atr_series(bars, period=cfg.atr_period)
    smas = _compute_causal_sma_series(bars, period=cfg.ma_trend_period)
    merged = _merge_contained_bars(bars)
    fractals = _detect_fractals(merged, bars)
    strokes, _ = _build_strokes(fractals, bars, cfg=cfg)
    confirmed_strokes = [s for s in strokes if s["confirmed"]]
    zhongshu = _build_zhongshu(confirmed_strokes, cfg=cfg)
    signals, _ = _detect_buy_sell_points_and_divergences(
        confirmed_strokes,
        zhongshu,
        bars,
        atrs,
        smas,
        cfg,
    )
    return {
        "bars": bars,
        "signals": signals,
        "zhongshu": zhongshu,
    }
