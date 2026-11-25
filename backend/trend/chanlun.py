"""Deterministic Anti-Lookahead Chanlun (缠论) Structural Engine.

Implements the practical swing Chanlun pipeline strictly on the provided input
slice `bars` (zero future-bar lookahead):
1. Raw K-line validation + MACD (12, 26, 9) attachment.
2. Standard K-line containment merging (包含处理: 向上取高高, 向下取低低) while
   preserving exact `peak_raw_idx` and `trough_raw_idx` anchors on real candles.
3. Top & Bottom Fractals (顶分型 / 底分型).
4. Practical New-Bi (新笔: `m_idx` gap >= 3 & `raw_idx` gap >= 4, same-direction
   extremum extension) + 1 unconfirmed forming stroke (`confirmed=False`, dashed)
   so traders see both locked structure and live developing movement.
5. Feature-sequence Line Segments (特征序列线段, >= 3 strokes per segment).
6. Stroke Pivots / Zhongshu (笔中枢 `[ZD, ZG]` + `[DD, GG]` range + extension +
   `UP_TREND / DOWN_TREND / CONSOLIDATION` classification).
7. MACD Histogram Area Divergence & 1st / 2nd / 3rd Buy & Sell Points
   (`1B, 2B, 3B, 1S, 2S, 3S`).
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence


def _clean_bars_with_macd(raw_bars: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Sanitize input slice and attach EMA12/26 MACD (`dif`, `dea`, `macd_hist`)."""
    bars: List[Dict[str, Any]] = []
    ema12: Optional[float] = None
    ema26: Optional[float] = None
    dea: Optional[float] = None
    alpha12 = 2.0 / 13.0
    alpha26 = 2.0 / 27.0
    alpha9 = 2.0 / 10.0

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

        if ema12 is None or ema26 is None or dea is None:
            ema12 = c
            ema26 = c
            dif_val = 0.0
            dea = 0.0
        else:
            ema12 = ema12 * (1.0 - alpha12) + c * alpha12
            ema26 = ema26 * (1.0 - alpha26) + c * alpha26
            dif_val = ema12 - ema26
            dea = dea * (1.0 - alpha9) + dif_val * alpha9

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

        # Determine prior trend direction from merged[-2] -> merged[-1]
        if len(merged) >= 2:
            up_dir = prev["high"] >= merged[-2]["high"]
        else:
            up_dir = b["close"] >= b["open"]

        if up_dir:
            # Upward containment: High = max(highs), Low = max(lows)
            if h >= prev["high"]:
                prev["high"] = h
                prev["peak_raw_idx"] = r_idx
            if l >= prev["low"]:
                prev["low"] = l
                prev["trough_raw_idx"] = r_idx
        else:
            # Downward containment: High = min(highs), Low = min(lows)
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


def _build_strokes(
    fractals: List[Dict[str, Any]],
    bars: List[Dict[str, Any]],
) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Construct practical New-Bi strokes + at most 1 live forming stroke.

    Returns `(all_strokes, pivot_points)`.
    """
    if not fractals or len(bars) < 5:
        return [], []

    pivots: List[Dict[str, Any]] = [dict(fractals[0])]

    for f in fractals[1:]:
        last = pivots[-1]
        if f["type"] == last["type"]:
            # Same-type extremum replacement (同向分型取更极端者)
            if (f["type"] == "TOP" and f["price"] >= last["price"]) or (
                f["type"] == "BOTTOM" and f["price"] <= last["price"]
            ):
                pivots[-1] = dict(f)
            continue

        # Opposite fractal: enforce practical New-Bi separation & price validity
        m_gap = f["m_idx"] - last["m_idx"]
        r_gap = f["raw_idx"] - last["raw_idx"]
        if m_gap < 3 or r_gap < 4:
            continue

        if last["type"] == "BOTTOM" and f["type"] == "TOP":
            if f["price"] <= last["fractal_high"]:
                continue
            # Ensure no raw bar strictly between them exceeded f["price"] or broke below last["price"]
            between = bars[last["raw_idx"] : f["raw_idx"] + 1]
            if min(b["low"] for b in between) < last["price"]:
                continue
            pivots.append(dict(f))
        elif last["type"] == "TOP" and f["type"] == "BOTTOM":
            if f["price"] >= last["fractal_low"]:
                continue
            between = bars[last["raw_idx"] : f["raw_idx"] + 1]
            if max(b["high"] for b in between) > last["price"]:
                continue
            pivots.append(dict(f))

    strokes: List[Dict[str, Any]] = []
    if len(pivots) >= 2:
        for i in range(len(pivots) - 1):
            p0, p1 = pivots[i], pivots[i + 1]
            direction = "UP" if p1["price"] > p0["price"] else "DOWN"
            # The final stroke from pivots[-2] -> pivots[-1] is confirmed once at least 1 bar closes after p1's fractal confirmation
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
                    **metrics,
                }
            )

    # Check if a live developing (unconfirmed dashed) stroke is forming after the last pivot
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

        # Check if a 3-stroke counter-sequence starting at `extreme_idx + 1` breaks structure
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

    # Append active trailing segment if it spans at least 3 strokes (or >= 1 stroke after a prior segment)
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


def _build_zhongshu(confirmed_strokes: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Build standard 3-stroke overlap Zhongshu (笔中枢 `[ZD, ZG]`) with extension."""
    pivots_boxes: List[Dict[str, Any]] = []
    n = len(confirmed_strokes)
    if n < 3:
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
    while i <= n - 3:
        s1, s2, s3 = confirmed_strokes[i], confirmed_strokes[i + 1], confirmed_strokes[i + 2]
        zd = max(s1["low"], s2["low"], s3["low"])
        zg = min(s1["high"], s2["high"], s3["high"])
        if zg <= zd:
            i += 1
            continue

        dd = min(s1["low"], s2["low"], s3["low"])
        gg = max(s1["high"], s2["high"], s3["high"])
        end_stroke_idx = i + 2

        # Extend Zhongshu only when subsequent strokes remain inside [zd, zg]
        # OR when a breakout stroke is pulled back into [zd, zg] by the next stroke
        # (Chanlun Theorem: if S[j] exits > ZG and S[j+1] stays > ZG, S[j] is the
        # departure stroke and S[j+1] is 3B — neither extends the Zhongshu!).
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

            # sj exited above ZG or below ZD: check if j+1 pulls back into [zd, zg]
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
            # Otherwise sj is the genuine departure stroke leaving this Zhongshu!
            break

        entry_stroke_idx = i - 1 if i >= 1 else None
        last_s = confirmed_strokes[end_stroke_idx]

        # Classify relation to previous Zhongshu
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


def _detect_buy_sell_points(
    confirmed_strokes: List[Dict[str, Any]],
    zhongshu_list: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Identify Chanlun 1st / 2nd / 3rd Buy & Sell Points (`1B, 2B, 3B, 1S, 2S, 3S`)."""
    signals: List[Dict[str, Any]] = []
    by_end_idx: Dict[int, Dict[str, Any]] = {}

    def _record(sig: Dict[str, Any]) -> None:
        # Higher structural priority overwrites lower on the exact same bar if any
        priority = {"1B": 3, "3B": 3, "2B": 2, "1S": 3, "3S": 3, "2S": 2}
        e_idx = sig["bar_idx"]
        existing = by_end_idx.get(e_idx)
        if existing is None or priority.get(sig["code"], 1) >= priority.get(existing["code"], 1):
            by_end_idx[e_idx] = sig

    for zs in zhongshu_list:
        entry_s = (
            confirmed_strokes[zs["entry_stroke_idx"]]
            if zs["entry_stroke_idx"] is not None and 0 <= zs["entry_stroke_idx"] < len(confirmed_strokes)
            else None
        )
        exit_idx = zs["end_stroke_idx"] + 1
        if exit_idx >= len(confirmed_strokes):
            continue

        s_exit = confirmed_strokes[exit_idx]

        # --- Upward departure above ZG -> check 1S (顶背驰) and 3B (三买回踩不进中枢) ---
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
                and (s_exit["macd_area"] < ref_area * 0.88 or s_exit["dif_peak"] < ref_dif * 0.95)
            )
            if is_top_div:
                _record(
                    {
                        "code": "1S",
                        "name": "一卖（顶背驰）",
                        "side": "SELL",
                        "bar_idx": s_exit["end_idx"],
                        "time": s_exit["end_time"],
                        "label": s_exit["end_label"],
                        "price": s_exit["end_price"],
                        "zhongshu_label": zs["label"],
                        "reason": (
                            f"向上离开{zs['label']}创新高 ({s_exit['end_price']:.2f})，"
                            f"MACD 多头力度较进入段衰减 ({s_exit['macd_area']:.2f} vs {ref_area:.2f})。"
                        ),
                    }
                )
                # Check 2S on subsequent lower-high bounce
                if exit_idx + 2 < len(confirmed_strokes):
                    s_bounce = confirmed_strokes[exit_idx + 2]
                    if s_bounce["direction"] == "UP" and s_bounce["end_price"] < s_exit["end_price"]:
                        _record(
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
                            }
                        )

            # Check 3B: pullback stroke after upward breakout stays strictly above ZG!
            if exit_idx + 1 < len(confirmed_strokes):
                s_pull = confirmed_strokes[exit_idx + 1]
                if s_pull["direction"] == "DOWN" and s_pull["end_price"] > zs["zg"]:
                    _record(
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
                        }
                    )

        # --- Downward departure below ZD -> check 1B (底背驰) and 3S (三卖反抽不回中枢) ---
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
                and (s_exit["macd_area"] < ref_area * 0.88 or s_exit["dif_peak"] > ref_dif * 0.95)
            )
            if is_bot_div:
                _record(
                    {
                        "code": "1B",
                        "name": "一买（底背驰）",
                        "side": "BUY",
                        "bar_idx": s_exit["end_idx"],
                        "time": s_exit["end_time"],
                        "label": s_exit["end_label"],
                        "price": s_exit["end_price"],
                        "zhongshu_label": zs["label"],
                        "reason": (
                            f"向下离开{zs['label']}创新低 ({s_exit['end_price']:.2f})，"
                            f"MACD 空头力度较进入段明显衰竭 ({s_exit['macd_area']:.2f} vs {ref_area:.2f})。"
                        ),
                    }
                )
                # Check 2B on subsequent higher-low pullback
                if exit_idx + 2 < len(confirmed_strokes):
                    s_pull2 = confirmed_strokes[exit_idx + 2]
                    if s_pull2["direction"] == "DOWN" and s_pull2["end_price"] > s_exit["end_price"]:
                        _record(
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
                            }
                        )

            # Check 3S: bounce stroke after downward breakdown stays strictly below ZD!
            if exit_idx + 1 < len(confirmed_strokes):
                s_rebound = confirmed_strokes[exit_idx + 1]
                if s_rebound["direction"] == "UP" and s_rebound["end_price"] < zs["zd"]:
                    _record(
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
                        }
                    )

    # Fallback structural 2B / 2S when fewer strokes exist (no full 3-stroke Zhongshu yet)
    if not zhongshu_list and len(confirmed_strokes) >= 3:
        s_a, s_b, s_c = confirmed_strokes[-3], confirmed_strokes[-2], confirmed_strokes[-1]
        if (
            s_a["direction"] == "DOWN"
            and s_b["direction"] == "UP"
            and s_c["direction"] == "DOWN"
            and s_c["end_price"] > s_a["end_price"]
            and s_b["end_price"] > s_a["start_price"] * 0.98
        ):
            _record(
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
                }
            )

    signals = [by_end_idx[k] for k in sorted(by_end_idx.keys())]
    return signals


def analyze_chanlun(raw_bars: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Run complete anti-lookahead Chanlun structural decomposition on `raw_bars`."""
    bars = _clean_bars_with_macd(raw_bars)
    if len(bars) < 10:
        return {
            "bars": bars,
            "bars_count": len(bars),
            "merged_count": len(bars),
            "insufficient_data": True,
            "fractals": [],
            "strokes": [],
            "segments": [],
            "zhongshu": [],
            "signals": [],
        }

    merged = _merge_contained_bars(bars)
    fractals = _detect_fractals(merged, bars)
    strokes, _ = _build_strokes(fractals, bars)
    confirmed_strokes = [s for s in strokes if s["confirmed"]]
    segments = _build_segments(confirmed_strokes)
    zhongshu = _build_zhongshu(confirmed_strokes)
    signals = _detect_buy_sell_points(confirmed_strokes, zhongshu)

    return {
        "bars": bars,
        "bars_count": len(bars),
        "merged_count": len(merged),
        "insufficient_data": False,
        "fractals": fractals,
        "strokes": strokes,
        "segments": segments,
        "zhongshu": zhongshu,
        "signals": signals,
    }
