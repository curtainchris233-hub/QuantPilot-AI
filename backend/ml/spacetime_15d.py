"""15-Day Spacetime Cycle Projection & Millisecond Live Price Re-Anchoring (`backend/ml/spacetime_15d.py`).

Combines two strictly causal (`<= t`) trajectory estimators inspired by `us-market-radar`:
1. `KNN-5` Historical Analog Matching (`sklearn.neighbors.NearestNeighbors`) over non-overlapping
   completed historical 20-bar state vectors (`i + horizon < n`), shrunk by James-Stein factor `0.55`
   to extract realistic `P25 / P50 / P75` cumulative return corridors.
2. Zero-Drift EMA20-Detrended `scipy.fft.rfft` Short-Cycle Harmonic Envelope extracting the top 3
   dominant 4–25 bar cycles (automatically zeroed out when `regime_brake=True` so crash halts /
   VIX backwardation never hallucinate harmonic V-bounces).
3. Market-calendar awareness: Crypto (`-USD` / `-USDT` / `-USDC`) projects along a 7x24 continuous
   natural-day axis; US / HK / CN equities skip weekends along a trading-day axis.
4. `<5ms` intraday re-anchoring (`reanchor_projection_to_spot`): shifts `anchor_price` and scales
   the precomputed percentage corridor to live spot quotes without recomputing KNN or FFT.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Sequence

import numpy as np
import pandas as pd


def is_continuous_24x7_symbol(symbol: str) -> bool:
    s = str(symbol or "").strip().upper()
    return s.endswith(("-USD", "-USDT", "-USDC"))


def build_future_date_axis(last_date_str: str, horizon_days: int, continuous_24x7: bool) -> List[str]:
    """Generate T+1 .. T+horizon date strings (7x24 natural days for crypto, weekdays for equities)."""
    try:
        cur = date.fromisoformat(str(last_date_str)[:10])
    except ValueError:
        cur = datetime.utcnow().date()

    out: List[str] = []
    while len(out) < horizon_days:
        cur = cur + timedelta(days=1)
        if not continuous_24x7 and cur.weekday() >= 5:
            continue
        out.append(cur.isoformat())
    return out


def _extract_zero_drift_fft_wave(closes: np.ndarray, horizon_days: int) -> Dict[str, Any]:
    """Extract zero-drift short-cycle (4..25 bar) harmonic wave via scipy.fft.rfft on <= t closes."""
    recent_n = min(120, len(closes))
    if recent_n < 32:
        return {"wave_pct": np.zeros(horizon_days, dtype=float), "dominant_periods": []}

    seg = closes[-recent_n:].astype(float)
    s_close = pd.Series(seg)
    ema20 = s_close.ewm(span=20, adjust=False).mean().to_numpy(dtype=float)
    det_pct = (seg - ema20) / np.maximum(ema20, 1e-9)

    # Remove linear drift & mean so harmonic extrapolation is strictly zero-drift
    x = np.arange(recent_n, dtype=float)
    slope, intercept = np.polyfit(x, det_pct, 1)
    det_clean = det_pct - (slope * x + intercept)

    from scipy import fft as sp_fft

    fft_vals = sp_fft.rfft(det_clean)
    freqs = sp_fft.rfftfreq(recent_n, d=1.0)
    mags = np.abs(fft_vals)

    candidates = []
    for idx in range(1, len(freqs)):
        f = float(freqs[idx])
        if f <= 0:
            continue
        period = 1.0 / f
        if 4.0 <= period <= 25.0:
            candidates.append((float(mags[idx]), idx, round(period, 1)))

    if not candidates:
        return {"wave_pct": np.zeros(horizon_days, dtype=float), "dominant_periods": []}

    candidates.sort(key=lambda item: item[0], reverse=True)
    top = candidates[:3]

    t_anchor = float(recent_n - 1)
    t_future = np.arange(recent_n, recent_n + horizon_days, dtype=float)

    def _eval_at(t_arr: np.ndarray) -> np.ndarray:
        acc = np.zeros_like(t_arr, dtype=float)
        for _, idx, _ in top:
            amp = (2.0 / float(recent_n)) * float(mags[idx])
            phase = float(np.angle(fft_vals[idx]))
            acc += amp * np.cos(2.0 * np.pi * float(freqs[idx]) * t_arr + phase)
        return acc

    anchor_val = float(_eval_at(np.array([t_anchor]))[0])
    raw_wave = _eval_at(t_future) - anchor_val
    # Dampen harmonic amplitude conservatively by 1 / sqrt(1 + step/10)
    steps = np.arange(1, horizon_days + 1, dtype=float)
    damped_wave = raw_wave / np.sqrt(1.0 + steps / 10.0)
    # Clamp harmonic contribution to +/- 8%
    damped_wave = np.clip(damped_wave, -0.08, 0.08)

    return {
        "wave_pct": damped_wave * 100.0,
        "dominant_periods": [p for _, _, p in top],
    }


def compute_15d_spacetime_projection(
    bars: Sequence[Dict[str, Any]],
    *,
    symbol: str,
    horizon_days: int = 15,
    k_neighbors: int = 5,
    regime_brake: bool = False,
) -> Dict[str, Any]:
    """Compute strictly causal 15-day KNN-5 + Zero-Drift FFT trajectory corridor."""
    cleaned = []
    for b in bars or []:
        if not isinstance(b, dict):
            continue
        d = str(b.get("date") or b.get("time") or "")[:10]
        c = b.get("close")
        if not d or c is None:
            continue
        try:
            cf = float(c)
            if np.isfinite(cf) and cf > 0:
                cleaned.append({"date": d, "close": cf})
        except (TypeError, ValueError):
            continue

    n = len(cleaned)
    sym = str(symbol or "").strip().upper()
    cont_24h = is_continuous_24x7_symbol(sym)
    cal_mode = "CONTINUOUS_24X7" if cont_24h else "TRADING_DAYS"

    if n < 55:
        return {
            "available": False,
            "symbol": sym,
            "reason": f"历史有效 K 线不足（{n} < 55），暂无法生成 15 日时空周期推演",
            "calendar_mode": cal_mode,
            "horizon_days": horizon_days,
            "points": [],
        }

    closes = np.array([r["close"] for r in cleaned], dtype=float)
    dates = [r["date"] for r in cleaned]
    anchor_price = float(closes[-1])
    anchor_date = dates[-1]
    lookback = 20
    h = max(5, int(horizon_days))

    # Build strictly non-future-leaking historical 20-bar state vectors where i + h < n
    # State vector: 20 normalized cumulative log-returns from window start + realized vol
    X_hist: List[np.ndarray] = []
    Y_paths_pct: List[np.ndarray] = []
    analog_dates: List[str] = []

    max_hist_end = n - h - 1
    for end_idx in range(lookback, max_hist_end + 1):
        win = closes[end_idx - lookback : end_idx + 1]
        base = win[0]
        if base <= 0:
            continue
        norm_curve = np.log(win / base)
        vol = float(np.std(np.diff(norm_curve)))
        vec = np.append(norm_curve[1:], vol * 5.0)
        fut = closes[end_idx + 1 : end_idx + h + 1]
        fut_ret_pct = ((fut / closes[end_idx]) - 1.0) * 100.0
        if len(fut_ret_pct) == h and np.all(np.isfinite(vec)) and np.all(np.isfinite(fut_ret_pct)):
            X_hist.append(vec)
            Y_paths_pct.append(fut_ret_pct)
            analog_dates.append(dates[end_idx])

    if len(X_hist) < 8:
        return {
            "available": False,
            "symbol": sym,
            "reason": "历史可比完整周期窗口不足，暂无法匹配 KNN 相似形态",
            "calendar_mode": cal_mode,
            "horizon_days": h,
            "points": [],
        }

    cur_win = closes[n - lookback - 1 : n]
    cur_norm = np.log(cur_win / cur_win[0])
    cur_vol = float(np.std(np.diff(cur_norm)))
    q_vec = np.append(cur_norm[1:], cur_vol * 5.0).reshape(1, -1)

    from sklearn.neighbors import NearestNeighbors

    k_eff = min(int(k_neighbors), len(X_hist))
    X_mat = np.vstack(X_hist)
    nn_all = NearestNeighbors(n_neighbors=len(X_hist), metric="euclidean")
    nn_all.fit(X_mat)
    all_dists, all_idxs = nn_all.kneighbors(q_vec)

    # Greedily select up to k_eff non-overlapping historical analogs (>= max(15, h) bars apart)
    min_sep = max(15, h)
    selected_idx: List[int] = []
    selected_dists: List[float] = []
    for d_val, cand_i in zip(all_dists[0], all_idxs[0]):
        ci = int(cand_i)
        if all(abs(ci - prev_i) >= min_sep for prev_i in selected_idx):
            selected_idx.append(ci)
            selected_dists.append(float(d_val))
            if len(selected_idx) >= k_eff:
                break
    # Fallback if total series is too short to satisfy min_sep for all k_eff neighbors
    if len(selected_idx) < max(1, min(3, k_eff)):
        for d_val, cand_i in zip(all_dists[0], all_idxs[0]):
            ci = int(cand_i)
            if ci not in selected_idx:
                selected_idx.append(ci)
                selected_dists.append(float(d_val))
                if len(selected_idx) >= k_eff:
                    break

    matched_paths = np.vstack([Y_paths_pct[i] for i in selected_idx])
    matched_dates = [analog_dates[i] for i in selected_idx]
    dists = np.asarray([selected_dists], dtype=float)

    # Consistent 0.55 James-Stein out-of-sample shrinkage across P25 / P50 / P75
    js_shrink = 0.55
    knn_p25 = np.percentile(matched_paths, 25, axis=0) * js_shrink
    knn_p50 = np.median(matched_paths, axis=0) * js_shrink
    knn_p75 = np.percentile(matched_paths, 75, axis=0) * js_shrink

    fft_info = _extract_zero_drift_fft_wave(closes, h)
    fft_weight = 0.0 if regime_brake else 0.45
    fft_wave = fft_info["wave_pct"] * fft_weight

    p50_ret = knn_p50 + fft_wave
    half_band_down = np.maximum(np.abs(knn_p50 - knn_p25), 0.6 * np.sqrt(np.arange(1, h + 1)))
    half_band_up = np.maximum(np.abs(knn_p75 - knn_p50), 0.6 * np.sqrt(np.arange(1, h + 1)))
    p25_ret = p50_ret - half_band_down
    p75_ret = p50_ret + half_band_up

    future_dates = build_future_date_axis(anchor_date, h, cont_24h)
    points: List[Dict[str, Any]] = []
    for step_idx in range(h):
        r25 = round(float(p25_ret[step_idx]), 3)
        r50 = round(float(p50_ret[step_idx]), 3)
        r75 = round(float(p75_ret[step_idx]), 3)
        points.append(
            {
                "step": step_idx + 1,
                "date": future_dates[step_idx],
                "p25_ret_pct": r25,
                "p50_ret_pct": r50,
                "p75_ret_pct": r75,
                "p25_price": round(anchor_price * (1.0 + r25 / 100.0), 4),
                "p50_price": round(anchor_price * (1.0 + r50 / 100.0), 4),
                "p75_price": round(anchor_price * (1.0 + r75 / 100.0), 4),
            }
        )

    # Identify cycle peak (resistance window) and trough (pullback support window) on projected P50 price series
    p50_prices = [pt["p50_price"] for pt in points]
    peak_i = int(np.argmax(p50_prices))
    trough_i = int(np.argmin(p50_prices))

    history_tail = [
        {"date": r["date"], "close": round(float(r["close"]), 4)}
        for r in cleaned[-25:]
    ]

    return {
        "available": True,
        "symbol": sym,
        "calendar_mode": cal_mode,
        "calendar_label_zh": "7×24 连续自然日推演" if cont_24h else "交易日推演（自动跳过周末）",
        "anchor_date": anchor_date,
        "anchor_price": round(anchor_price, 4),
        "reanchored_live": False,
        "horizon_days": h,
        "k_neighbors": k_eff,
        "analog_match_dates": matched_dates,
        "mean_neighbor_distance": round(float(np.mean(dists[0])), 4),
        "dominant_cycle_days": fft_info["dominant_periods"],
        "fft_weight": fft_weight,
        "regime_brake_applied": bool(regime_brake),
        "cycle_resistance_window": {
            "step": points[peak_i]["step"],
            "date": points[peak_i]["date"],
            "price": points[peak_i]["p50_price"],
            "ret_pct": points[peak_i]["p50_ret_pct"],
        },
        "cycle_support_window": {
            "step": points[trough_i]["step"],
            "date": points[trough_i]["date"],
            "price": points[trough_i]["p50_price"],
            "ret_pct": points[trough_i]["p50_ret_pct"],
        },
        "history_tail": history_tail,
        "points": points,
    }


def reanchor_projection_to_spot(
    projection: Dict[str, Any],
    live_price: Optional[float],
) -> Dict[str, Any]:
    """Re-anchor a precomputed 15D projection onto the latest intraday spot price in <1ms."""
    if (
        not projection
        or not projection.get("available")
        or live_price is None
        or not np.isfinite(float(live_price))
        or float(live_price) <= 0
    ):
        return projection

    spot = float(live_price)
    old_anchor = float(projection.get("anchor_price") or spot)
    if abs(spot - old_anchor) <= 1e-9:
        return projection

    re_points: List[Dict[str, Any]] = []
    for pt in projection.get("points") or []:
        r25 = float(pt["p25_ret_pct"])
        r50 = float(pt["p50_ret_pct"])
        r75 = float(pt["p75_ret_pct"])
        re_points.append(
            {
                **pt,
                "p25_price": round(spot * (1.0 + r25 / 100.0), 4),
                "p50_price": round(spot * (1.0 + r50 / 100.0), 4),
                "p75_price": round(spot * (1.0 + r75 / 100.0), 4),
            }
        )

    updated = {
        **projection,
        "model_anchor_price": round(old_anchor, 4),
        "anchor_price": round(spot, 4),
        "reanchored_live": True,
        "points": re_points,
    }
    if re_points:
        p50s = [p["p50_price"] for p in re_points]
        pi = int(np.argmax(p50s))
        ti = int(np.argmin(p50s))
        updated["cycle_resistance_window"] = {
            "step": re_points[pi]["step"],
            "date": re_points[pi]["date"],
            "price": re_points[pi]["p50_price"],
            "ret_pct": re_points[pi]["p50_ret_pct"],
        }
        updated["cycle_support_window"] = {
            "step": re_points[ti]["step"],
            "date": re_points[ti]["date"],
            "price": re_points[ti]["p50_price"],
            "ret_pct": re_points[ti]["p50_ret_pct"],
        }
    return updated
