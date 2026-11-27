"""Active-Leg Net-Delta Price Profile (`POC` & `dPOC`) Engine.

Strictly causal:
- Anchors to the most recently CONFIRMED swing pivot (`p <= n - 1 - pivot_strength`),
  or falls back to the last `fallback_bars` (default 20) bars when no swing pivot has
  confirmed yet.
- Distributes each bar's `buy_vol` and `sell_vol` uniformly across the price bins
  overlapped by its `[low, high]` range.
- Computes:
  - `POC`: price row with highest total volume (`buy_vol + sell_vol`) — active leg fair price.
  - `dPOC`: price row with highest `|net_delta|` — locus of strongest one-sided battle.
  - `is_neutral`: drops/flags rows where `|net_delta| / total_vol < neutral_band` so the
    UI histogram highlights real directional imbalances cleanly.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Sequence

import numpy as np


def _find_latest_confirmed_pivot(
    bars: Sequence[Dict[str, Any]],
    pivot_strength: int = 3,
) -> Dict[str, Any]:
    n = len(bars)
    k = max(2, int(pivot_strength))
    if n < 2 * k + 1:
        start_i = max(0, n - min(20, n))
        leg_dir = "UP" if float(bars[-1]["close"]) >= float(bars[start_i]["close"]) else "DOWN"
        return {
            "pivot_idx": start_i,
            "pivot_type": "LOW" if leg_dir == "UP" else "HIGH",
            "leg_direction": leg_dir,
            "pivot_price": float(bars[start_i]["low"] if leg_dir == "UP" else bars[start_i]["high"]),
            "pivot_label": str(bars[start_i]["label"]),
        }

    highs = np.array([float(b["high"]) for b in bars], dtype=np.float64)
    lows = np.array([float(b["low"]) for b in bars], dtype=np.float64)

    latest: Dict[str, Any] | None = None
    for c_idx in range(2 * k, n):
        p = c_idx - k
        if highs[p] >= np.max(highs[p - k : p + k + 1]) and highs[p] > highs[p - 1]:
            latest = {
                "pivot_idx": int(p),
                "pivot_type": "HIGH",
                "leg_direction": "DOWN",
                "pivot_price": round(float(highs[p]), 4),
                "pivot_label": str(bars[p]["label"]),
            }
        elif lows[p] <= np.min(lows[p - k : p + k + 1]) and lows[p] < lows[p - 1]:
            latest = {
                "pivot_idx": int(p),
                "pivot_type": "LOW",
                "leg_direction": "UP",
                "pivot_price": round(float(lows[p]), 4),
                "pivot_label": str(bars[p]["label"]),
            }

    if latest is None:
        start_i = max(0, n - min(20, n))
        leg_dir = "UP" if float(bars[-1]["close"]) >= float(bars[start_i]["close"]) else "DOWN"
        return {
            "pivot_idx": start_i,
            "pivot_type": "LOW" if leg_dir == "UP" else "HIGH",
            "leg_direction": leg_dir,
            "pivot_price": round(float(bars[start_i]["low"] if leg_dir == "UP" else bars[start_i]["high"]), 4),
            "pivot_label": str(bars[start_i]["label"]),
        }
    return latest


def compute_leg_delta_profile(
    bars: Sequence[Dict[str, Any]],
    *,
    pivot_strength: int = 3,
    num_bins: int = 24,
    neutral_band: float = 0.10,
) -> Dict[str, Any]:
    """Build active-leg net-delta price profile with `POC`, `dPOC`, and neutral-band filtering."""
    n = len(bars)
    if n == 0:
        return {
            "available": False,
            "leg_direction": "NEUTRAL",
            "pivot_idx": 0,
            "pivot_label": None,
            "pivot_price": None,
            "bars_in_leg": 0,
            "price_min": None,
            "price_max": None,
            "poc_price": None,
            "dpoc_price": None,
            "dpoc_delta": None,
            "dpoc_side": "NEUTRAL",
            "leg_net_delta": 0.0,
            "leg_total_vol": 0.0,
            "absorption_hint_zh": "样本不足，无法构建当前波段净 Delta 剖面。",
            "rows": [],
        }

    piv = _find_latest_confirmed_pivot(bars, pivot_strength=pivot_strength)
    start_idx = max(0, min(int(piv["pivot_idx"]), n - 1))
    leg_bars = bars[start_idx:]
    if len(leg_bars) < 2:
        start_idx = max(0, n - min(12, n))
        leg_bars = bars[start_idx:]

    price_min = min(float(b["low"]) for b in leg_bars)
    price_max = max(float(b["high"]) for b in leg_bars)
    if price_max <= price_min:
        price_max = price_min * 1.005

    bins = max(8, min(int(num_bins), 48))
    step = (price_max - price_min) / bins
    buy_bins = np.zeros(bins, dtype=np.float64)
    sell_bins = np.zeros(bins, dtype=np.float64)

    for b in leg_bars:
        lo = float(b["low"])
        hi = float(b["high"])
        bv = max(0.0, float(b.get("buy_vol") or 0.0))
        sv = max(0.0, float(b.get("sell_vol") or 0.0))
        if (bv + sv) <= 0:
            continue
        i0 = max(0, min(bins - 1, int(math.floor((lo - price_min) / step))))
        i1 = max(0, min(bins - 1, int(math.floor((hi - price_min) / step))))
        count = max(1, i1 - i0 + 1)
        buy_bins[i0 : i1 + 1] += bv / count
        sell_bins[i0 : i1 + 1] += sv / count

    tot_bins = buy_bins + sell_bins
    net_bins = buy_bins - sell_bins
    max_total = float(np.max(tot_bins)) if bins > 0 else 0.0
    max_abs_delta = float(np.max(np.abs(net_bins))) if bins > 0 else 0.0

    if max_total <= 0:
        return {
            "available": False,
            "leg_direction": piv["leg_direction"],
            "pivot_idx": start_idx,
            "pivot_label": piv["pivot_label"],
            "pivot_price": piv["pivot_price"],
            "bars_in_leg": len(leg_bars),
            "price_min": round(price_min, 4),
            "price_max": round(price_max, 4),
            "poc_price": None,
            "dpoc_price": None,
            "dpoc_delta": None,
            "dpoc_side": "NEUTRAL",
            "leg_net_delta": 0.0,
            "leg_total_vol": 0.0,
            "absorption_hint_zh": "当前波段成交量为零，无法计算净 Delta 价格剖面。",
            "rows": [],
        }

    poc_idx = int(np.argmax(tot_bins))
    dpoc_idx = int(np.argmax(np.abs(net_bins)))
    poc_price = round(price_min + (poc_idx + 0.5) * step, 4)
    dpoc_price = round(price_min + (dpoc_idx + 0.5) * step, 4)
    dpoc_delta = round(float(net_bins[dpoc_idx]), 2)
    dpoc_side = "BUY" if dpoc_delta > 0 else ("SELL" if dpoc_delta < 0 else "NEUTRAL")

    rows: List[Dict[str, Any]] = []
    for i in range(bins):
        tv = float(tot_bins[i])
        nd = float(net_bins[i])
        imb = abs(nd) / tv if tv > 0 else 0.0
        is_neutral = imb < neutral_band or tv <= 0
        side = "NEUTRAL" if is_neutral else ("BUY" if nd > 0 else "SELL")
        rows.append(
            {
                "bin_index": i,
                "price_low": round(price_min + i * step, 4),
                "price_high": round(price_min + (i + 1) * step, 4),
                "price_mid": round(price_min + (i + 0.5) * step, 4),
                "buy_vol": round(float(buy_bins[i]), 2),
                "sell_vol": round(float(sell_bins[i]), 2),
                "total_vol": round(tv, 2),
                "net_delta": round(nd, 2),
                "imbalance_ratio": round(imb, 3),
                "norm_width": round(abs(nd) / max(max_abs_delta, 1e-9), 3),
                "side": side,
                "is_neutral": bool(is_neutral),
                "is_poc": i == poc_idx,
                "is_dpoc": i == dpoc_idx,
            }
        )

    leg_net = round(float(np.sum(net_bins)), 2)
    leg_tot = round(float(np.sum(tot_bins)), 2)
    leg_dir = piv["leg_direction"]
    rel_dpoc = (dpoc_price - price_min) / max(price_max - price_min, 1e-9)

    if leg_dir == "UP" and dpoc_side == "SELL" and rel_dpoc >= 0.55:
        hint = (
            f"当前上行腿内最大净 Delta 争夺区（dPOC {dpoc_price:.2f}）呈卖方占优，"
            "提示高位存在限价卖盘吸收或获利派发压力。"
        )
    elif leg_dir == "DOWN" and dpoc_side == "BUY" and rel_dpoc <= 0.45:
        hint = (
            f"当前下行腿内最大净 Delta 争夺区（dPOC {dpoc_price:.2f}）呈买方占优，"
            "提示低位存在主动买盘承接吸收。"
        )
    elif dpoc_side == "BUY":
        hint = (
            f"当前波段最大净买压聚集在 dPOC {dpoc_price:.2f}（成交密集锚 POC {poc_price:.2f}），"
            "回踩该区若不破可视作买方成本防线。"
        )
    elif dpoc_side == "SELL":
        hint = (
            f"当前波段最大净卖压聚集在 dPOC {dpoc_price:.2f}（成交密集锚 POC {poc_price:.2f}），"
            "反抽至该区需警惕套牢/主动卖压。"
        )
    else:
        hint = f"当前波段多空交投相对均衡，成交密集锚位于 POC {poc_price:.2f}。"

    return {
        "available": True,
        "leg_direction": leg_dir,
        "pivot_idx": start_idx,
        "pivot_label": piv["pivot_label"],
        "pivot_price": piv["pivot_price"],
        "bars_in_leg": len(leg_bars),
        "price_min": round(price_min, 4),
        "price_max": round(price_max, 4),
        "poc_price": poc_price,
        "dpoc_price": dpoc_price,
        "dpoc_delta": dpoc_delta,
        "dpoc_side": dpoc_side,
        "leg_net_delta": leg_net,
        "leg_total_vol": leg_tot,
        "absorption_hint_zh": hint,
        "rows": rows,
    }
