"""Daily Static Support/Resistance (S/R) Anchor Engine & 5-State Polarity Flip Machine (`v3.5`).

Design Principles (100% original MIT implementation):
1. Zero Intraday Drift & Zero Look-Ahead:
   - Anchors (`S1`, `S2`, `R1`, `R2`) for `(symbol, trading_date)` are computed EXCLUSIVELY from
     completed historical daily bars strictly prior to `trading_date` (`bar.date < trading_date`,
     up to 60 settled trading days).
   - Once locked for `(symbol, trading_date)`, the levels are persisted to `r2_client`
     (`anchors/daily_sr_anchors.json`) and cached in memory so intraday price swings NEVER shift
     the anchor coordinates.
2. Honest Level Provenance:
   - `REAL_CHIPS`: 60-day Volume-Profile High-Volume Nodes (HVN) / Point of Control (VP-POC)
   - `GAP_PULLBACK`: Confirmed historical unfilled price gaps & causal 3-bar swing pivots
   - `ATR_ESTIMATE`: Bounded 14-day ATR volatility fallback when structural levels are absent
3. 5-State Polarity Flip Machine:
   - `INTACT` | `S1_BREACHED` | `ALL_SUPPORT_BREACHED` | `R1_BROKEN` | `ALL_RESISTANCE_BROKEN`
   - Tracks `flipped_resistance` (broken support turning into overhead supply) and
     `flipped_support` (cleared resistance turning into tactical support).
4. Hard Macro & Crash-Halt Linkage:
   - Suppresses bullish support-bottom resonance badges whenever VIX is in `BACKWARDATION_BRAKE`
     or the single-stock ATR crash cooldown (`crash_halt.halt_active`) is active.
"""

from __future__ import annotations

import logging
import math
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

import numpy as np

from data_gateway.symbols import resolve_symbol_identity
from storage.r2_client import R2StorageClient, r2_client

logger = logging.getLogger(__name__)

DAILY_ANCHORS_KEY = "anchors/daily_sr_anchors.json"
MAX_STORED_ANCHOR_ENTRIES = 240

_MARKET_TZ_MAP: Dict[str, ZoneInfo] = {
    "us_equity": ZoneInfo("America/New_York"),
    "hk_equity": ZoneInfo("Asia/Hong_Kong"),
    "a_share": ZoneInfo("Asia/Shanghai"),
    "cn_equity": ZoneInfo("Asia/Shanghai"),
    "crypto": ZoneInfo("UTC"),
}

SOURCE_LABELS_ZH: Dict[str, str] = {
    "REAL_CHIPS": "筹码峰 POC",
    "GAP_PULLBACK": "缺口/结构位",
    "ATR_ESTIMATE": "ATR 波动估算",
}

STATE_META: Dict[str, Tuple[str, str]] = {
    "INTACT": ("箱体完好 · 支撑有效", "neutral"),
    "S1_BREACHED": ("跌破 S1 · 顶底互换反压", "caution"),
    "ALL_SUPPORT_BREACHED": ("双支撑失守 · 严禁接刀", "negative"),
    "R1_BROKEN": ("突破 R1 · 阻力转支撑", "positive"),
    "ALL_RESISTANCE_BROKEN": ("双阻力突破 · 主升加速", "positive"),
}

_ANCHOR_MEM_LOCK = threading.Lock()
_ANCHOR_MEM_CACHE: Dict[str, Dict[str, Any]] = {}


def clear_sr_anchor_cache() -> None:
    """Clear in-memory daily S/R anchor cache (used in deterministic unit tests)."""
    with _ANCHOR_MEM_LOCK:
        _ANCHOR_MEM_CACHE.clear()


def _safe_float(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _price_digits(ref_price: float) -> int:
    if ref_price >= 500.0:
        return 2
    if ref_price >= 1.0:
        return 2
    return 4


def current_market_trading_date(market: str, now_utc: Optional[datetime] = None) -> str:
    """Return `YYYY-MM-DD` trading date in the instrument's native exchange timezone."""
    dt = now_utc or datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    tz = _MARKET_TZ_MAP.get(market, ZoneInfo("America/New_York"))
    return dt.astimezone(tz).strftime("%Y-%m-%d")


def _normalize_settled_bars(
    bars: Sequence[Dict[str, Any]],
    *,
    trading_date: str,
    lookback: int = 60,
) -> List[Dict[str, Any]]:
    """Extract strictly settled daily bars (`date < trading_date`), sorted chronologically."""
    by_date: Dict[str, Dict[str, Any]] = {}
    for raw in bars or []:
        if not isinstance(raw, dict):
            continue
        d = str(raw.get("date") or "")[:10]
        if len(d) < 10 or d >= trading_date:
            continue
        c = _safe_float(raw.get("close"))
        if c is None or c <= 0:
            continue
        o = _safe_float(raw.get("open")) or c
        h = _safe_float(raw.get("high")) or max(o, c)
        l = _safe_float(raw.get("low")) or min(o, c)
        v = _safe_float(raw.get("volume")) or 0.0
        by_date[d] = {
            "date": d,
            "open": float(o),
            "high": float(max(h, o, c)),
            "low": float(min(l, o, c)),
            "close": float(c),
            "volume": float(max(0.0, v)),
        }
    ordered = [by_date[k] for k in sorted(by_date.keys())]
    return ordered[-lookback:]


def _settled_atr_14(settled: Sequence[Dict[str, Any]], ref_close: float) -> float:
    """Canonical Wilder ATR(14) over settled bars, clipped to a sane band.

    Previously averaged the last 14 true ranges (a different statistic), so support /
    resistance ladders and stop distances disagreed with the backtest engine.
    """
    import pandas as pd

    from quant_core.indicators import atr as canonical_atr

    if len(settled) < 15:
        return max(ref_close * 0.022, 1e-4)
    frame = pd.DataFrame(
        [{"high": float(b["high"]), "low": float(b["low"]), "close": float(b["close"])} for b in settled]
    )
    raw_atr = canonical_atr(frame, 14).iloc[-1]
    if not np.isfinite(raw_atr):
        return max(ref_close * 0.022, 1e-4)
    return float(np.clip(float(raw_atr), ref_close * 0.008, ref_close * 0.12))


def _extract_volume_profile_candidates(
    settled: Sequence[Dict[str, Any]],
    bins: int = 28,
) -> List[Dict[str, Any]]:
    """Compute 60D Volume-Profile High-Volume Nodes (`REAL_CHIPS` / `VP-POC`)."""
    if len(settled) < 10:
        return []
    total_vol = sum(b["volume"] for b in settled)
    if total_vol <= 0:
        return []

    low_min = min(b["low"] for b in settled)
    high_max = max(b["high"] for b in settled)
    span = high_max - low_min
    if span <= 1e-8:
        return []

    edges = np.linspace(low_min, high_max, bins + 1)
    centers = 0.5 * (edges[:-1] + edges[1:])
    bin_width = span / bins
    hist = np.zeros(bins, dtype=float)

    n_bars = len(settled)
    for idx, bar in enumerate(settled):
        vol = bar["volume"]
        if vol <= 0:
            continue
        # Slight recency boost so recent 20D chip peaks rank higher than stale 60D nodes
        recency = 0.75 + 0.50 * (idx / max(1, n_bars - 1))
        lo, hi, cl = bar["low"], bar["high"], bar["close"]
        typ = (hi + lo + 2.0 * cl) / 4.0

        b_start = int(np.clip(math.floor((lo - low_min) / bin_width), 0, bins - 1))
        b_end = int(np.clip(math.floor((hi - low_min) / bin_width), 0, bins - 1))
        if b_start == b_end:
            hist[b_start] += vol * recency
        else:
            sub_centers = centers[b_start : b_end + 1]
            prox = 1.0 / (1.0 + np.abs(sub_centers - typ) / max(bin_width, 1e-8))
            weights = prox / float(np.sum(prox))
            hist[b_start : b_end + 1] += vol * recency * weights

    # Smooth with [0.25, 0.50, 0.25] kernel to avoid single-tick noise
    smoothed = np.convolve(hist, np.array([0.25, 0.50, 0.25]), mode="same")
    max_v = float(np.max(smoothed))
    med_v = float(np.median(smoothed[smoothed > 0])) if np.any(smoothed > 0) else 0.0
    if max_v <= 0:
        return []

    poc_idx = int(np.argmax(smoothed))
    candidates: List[Dict[str, Any]] = []
    for i in range(bins):
        left = smoothed[i - 1] if i > 0 else -1.0
        right = smoothed[i + 1] if i < bins - 1 else -1.0
        is_peak = smoothed[i] >= left and smoothed[i] >= right
        if i == poc_idx or (is_peak and smoothed[i] >= max(med_v * 1.08, max_v * 0.35)):
            candidates.append(
                {
                    "price": float(centers[i]),
                    "source": "REAL_CHIPS",
                    "strength": round(float(smoothed[i] / max_v), 3),
                }
            )
    return candidates


def _extract_gap_and_swing_candidates(settled: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Extract unfilled daily gaps & confirmed causal 3-bar swing pivots (`GAP_PULLBACK`)."""
    n = len(settled)
    if n < 7:
        return []

    candidates: List[Dict[str, Any]] = []
    # 1. Unfilled gaps (check subsequent settled bars haven't completely crossed through)
    for i in range(1, n):
        prev_hi = settled[i - 1]["high"]
        prev_lo = settled[i - 1]["low"]
        cur_lo = settled[i]["low"]
        cur_hi = settled[i]["high"]
        later = settled[i + 1 :]

        # Gap up: support near top/midpoint of gap if not decisively broken
        if cur_lo > prev_hi * 1.0035:
            gap_anchor = 0.5 * (prev_hi + cur_lo)
            unfilled = all(b["close"] >= prev_hi * 0.997 for b in later)
            if unfilled:
                candidates.append(
                    {
                        "price": float(gap_anchor),
                        "source": "GAP_PULLBACK",
                        "strength": round(0.65 + 0.25 * (i / n), 3),
                    }
                )
        # Gap down: overhead resistance near gap ceiling
        elif cur_hi < prev_lo * 0.9965:
            gap_anchor = 0.5 * (prev_lo + cur_hi)
            unfilled = all(b["close"] <= prev_lo * 1.003 for b in later)
            if unfilled:
                candidates.append(
                    {
                        "price": float(gap_anchor),
                        "source": "GAP_PULLBACK",
                        "strength": round(0.65 + 0.25 * (i / n), 3),
                    }
                )

    # 2. Causal 2-bar-each-side swing highs & lows (confirmed strictly within settled window)
    for i in range(2, n - 2):
        win_hi = max(settled[j]["high"] for j in range(i - 2, i + 3))
        win_lo = min(settled[j]["low"] for j in range(i - 2, i + 3))
        recency = 0.55 + 0.30 * (i / n)
        if settled[i]["high"] >= win_hi:
            candidates.append(
                {
                    "price": float(settled[i]["high"]),
                    "source": "GAP_PULLBACK",
                    "strength": round(recency, 3),
                }
            )
        if settled[i]["low"] <= win_lo:
            candidates.append(
                {
                    "price": float(settled[i]["low"]),
                    "source": "GAP_PULLBACK",
                    "strength": round(recency, 3),
                }
            )

    return candidates


def _select_best_candidate(
    pool: Sequence[Dict[str, Any]],
    *,
    low_bound: float,
    high_bound: float,
    ideal_price: float,
    atr: float,
) -> Optional[Dict[str, Any]]:
    """Pick highest-utility candidate inside `[low_bound, high_bound]`, preferring `REAL_CHIPS`."""
    valid = [c for c in pool if low_bound <= c["price"] <= high_bound and c["price"] > 0]
    if not valid:
        return None

    def _utility(c: Dict[str, Any]) -> float:
        source_bonus = 0.22 if c["source"] == "REAL_CHIPS" else 0.0
        dist_penalty = 0.18 * abs(c["price"] - ideal_price) / max(atr, 1e-8)
        return float(c["strength"]) + source_bonus - dist_penalty

    best = max(valid, key=_utility)
    return dict(best)


def compute_locked_daily_anchors(
    bars: Sequence[Dict[str, Any]],
    *,
    symbol: str,
    market: str = "us_equity",
    trading_date: str,
) -> Dict[str, Any]:
    """Deterministically compute static `S1 / S2 / R1 / R2` strictly from `date < trading_date`."""
    settled = _normalize_settled_bars(bars, trading_date=trading_date, lookback=60)
    if len(settled) < 5:
        return {
            "available": False,
            "symbol": symbol,
            "market": market,
            "trading_date": trading_date,
            "reason": f"结算历史日线不足（{len(settled)} < 5），无法锁定当日静态支撑阻力锚点",
        }

    ref_close = float(settled[-1]["close"])
    settled_as_of = str(settled[-1]["date"])
    atr = _settled_atr_14(settled, ref_close)
    digits = _price_digits(ref_close)

    min_gap = max(0.35 * atr, ref_close * 0.006)
    min_step = max(0.55 * atr, ref_close * 0.010)

    pool = [
        *_extract_volume_profile_candidates(settled, bins=28),
        *_extract_gap_and_swing_candidates(settled),
    ]

    # S1: [ref_close - 2.6 * atr, ref_close - min_gap]
    s1_cand = _select_best_candidate(
        pool,
        low_bound=max(ref_close * 0.50, ref_close - 2.6 * atr),
        high_bound=ref_close - min_gap,
        ideal_price=ref_close - 1.15 * atr,
        atr=atr,
    ) or {
        "price": max(ref_close * 0.50, ref_close - 1.20 * atr),
        "source": "ATR_ESTIMATE",
        "strength": 0.45,
    }

    # S2: [s1 - 2.8 * atr, s1 - min_step]
    s2_cand = _select_best_candidate(
        pool,
        low_bound=max(ref_close * 0.35, s1_cand["price"] - 2.8 * atr),
        high_bound=s1_cand["price"] - min_step,
        ideal_price=s1_cand["price"] - 1.25 * atr,
        atr=atr,
    ) or {
        "price": max(ref_close * 0.35, s1_cand["price"] - 1.30 * atr),
        "source": "ATR_ESTIMATE",
        "strength": 0.40,
    }

    # R1: [ref_close + min_gap, ref_close + 2.6 * atr]
    r1_cand = _select_best_candidate(
        pool,
        low_bound=ref_close + min_gap,
        high_bound=ref_close + 2.6 * atr,
        ideal_price=ref_close + 1.15 * atr,
        atr=atr,
    ) or {
        "price": ref_close + 1.20 * atr,
        "source": "ATR_ESTIMATE",
        "strength": 0.45,
    }

    # R2: [r1 + min_step, r1 + 2.8 * atr]
    r2_cand = _select_best_candidate(
        pool,
        low_bound=r1_cand["price"] + min_step,
        high_bound=r1_cand["price"] + 2.8 * atr,
        ideal_price=r1_cand["price"] + 1.25 * atr,
        atr=atr,
    ) or {
        "price": r1_cand["price"] + 1.30 * atr,
        "source": "ATR_ESTIMATE",
        "strength": 0.40,
    }

    def _fmt_level(code: str, role_zh: str, cand: Dict[str, Any]) -> Dict[str, Any]:
        px = round(float(cand["price"]), digits)
        dist_pct = round(((px - ref_close) / ref_close) * 100.0, 2)
        src = str(cand["source"])
        return {
            "level": code,
            "role_zh": role_zh,
            "price": px,
            "distance_from_ref_pct": dist_pct,
            "source": src,
            "source_label_zh": SOURCE_LABELS_ZH.get(src, src),
            "strength": round(float(cand.get("strength", 0.5)), 3),
        }

    s1_obj = _fmt_level("S1", "第一防守支撑", s1_cand)
    s2_obj = _fmt_level("S2", "极限防线支撑", s2_cand)
    r1_obj = _fmt_level("R1", "第一颈线阻力", r1_cand)
    r2_obj = _fmt_level("R2", "主升加速阻力", r2_cand)

    return {
        "available": True,
        "symbol": symbol,
        "market": market,
        "trading_date": trading_date,
        "settled_as_of_date": settled_as_of,
        "settled_bars_used": len(settled),
        "reference_close": round(ref_close, digits),
        "atr_14": round(atr, digits),
        "atr_pct_14": round((atr / ref_close) * 100.0, 2),
        "static_locked": True,
        "s1": s1_obj["price"],
        "s2": s2_obj["price"],
        "r1": r1_obj["price"],
        "r2": r2_obj["price"],
        "levels": {
            "R2": r2_obj,
            "R1": r1_obj,
            "S1": s1_obj,
            "S2": s2_obj,
        },
        "locked_at": datetime.now(timezone.utc).isoformat(),
    }


def evaluate_sr_flip_state(
    locked_anchor: Dict[str, Any],
    *,
    spot_price: Optional[float],
    vix_hard_brake: bool = False,
    crash_halt_active: bool = False,
    crash_halt_reason: Optional[str] = None,
) -> Dict[str, Any]:
    """Evaluate real-time 5-state S/R polarity flip & macro bottom-signal suppression without mutating anchors."""
    if not locked_anchor.get("available"):
        return dict(locked_anchor)

    ref_close = float(locked_anchor["reference_close"])
    spot = float(spot_price) if (spot_price is not None and spot_price > 0) else ref_close
    digits = _price_digits(ref_close)
    s1 = float(locked_anchor["s1"])
    s2 = float(locked_anchor["s2"])
    r1 = float(locked_anchor["r1"])
    r2 = float(locked_anchor["r2"])
    atr = float(locked_anchor["atr_14"])

    flipped_resistance: Optional[float] = None
    flipped_support: Optional[float] = None

    if spot < s2:
        flip_state = "ALL_SUPPORT_BREACHED"
        flipped_resistance = s2
    elif spot < s1:
        flip_state = "S1_BREACHED"
        flipped_resistance = s1
    elif spot > r2:
        flip_state = "ALL_RESISTANCE_BROKEN"
        flipped_support = r2
    elif spot > r1:
        flip_state = "R1_BROKEN"
        flipped_support = r1
    else:
        flip_state = "INTACT"

    state_label_zh, tone = STATE_META[flip_state]

    # Check proximity to support (`S1` or `S2`) and whether bullish bottom resonance must be suppressed
    near_support = bool((s1 <= spot <= s1 + 0.55 * atr) or (s2 <= spot <= s2 + 0.45 * atr))
    bottom_signal_suppressed = bool(vix_hard_brake or crash_halt_active)
    suppression_reason_zh: Optional[str] = None
    if vix_hard_brake and crash_halt_active:
        suppression_reason_zh = "VIX 期限倒挂硬刹车 + 单标 ATR 暴跌冷却双锁生效，压制左侧见底绿标"
    elif vix_hard_brake:
        suppression_reason_zh = "VIX 期限倒挂硬刹车生效，压制支撑位左侧抄底绿标"
    elif crash_halt_active:
        suppression_reason_zh = crash_halt_reason or "单标 ATR 暴跌 3 日防接刀冷却生效，压制左侧见底信号"

    support_rebound_watch = bool(near_support and flip_state in {"INTACT", "S1_BREACHED"} and not bottom_signal_suppressed)
    if bottom_signal_suppressed and tone == "positive":
        tone = "caution"

    # Distance from live spot to each static level
    enriched_levels: Dict[str, Dict[str, Any]] = {}
    for code, lvl in (locked_anchor.get("levels") or {}).items():
        lvl_px = float(lvl["price"])
        dist_spot_pct = round(((lvl_px - spot) / spot) * 100.0, 2)
        dynamic_role = lvl["role_zh"]
        if code == "S1" and flip_state in {"S1_BREACHED", "ALL_SUPPORT_BREACHED"}:
            dynamic_role = "已跌破 · 顶底互换反压位"
        elif code == "S2" and flip_state == "ALL_SUPPORT_BREACHED":
            dynamic_role = "已失守 · 强反压警戒位"
        elif code == "R1" and flip_state in {"R1_BROKEN", "ALL_RESISTANCE_BROKEN"}:
            dynamic_role = "已突破 · 顶底互换防守位"
        elif code == "R2" and flip_state == "ALL_RESISTANCE_BROKEN":
            dynamic_role = "已突破 · 主升回踩支撑"

        enriched_levels[code] = {
            **lvl,
            "dynamic_role_zh": dynamic_role,
            "distance_from_spot_pct": dist_spot_pct,
        }

    if flip_state == "ALL_SUPPORT_BREACHED":
        action_hint_zh = f"现价已跌破 S2（{s2}），下方无历史筹码承接，严禁左侧接飞刀，原 S2 转为上方反压。"
    elif flip_state == "S1_BREACHED":
        action_hint_zh = f"现价失守 S1（{s1}），原支撑顶底互换为短线反压；下方最后防线看 S2（{s2}）。"
    elif flip_state == "ALL_RESISTANCE_BROKEN":
        action_hint_zh = f"放量突破双阻力 R2（{r2}），上方筹码压力打开，R2 转为右侧回踩防守位。"
    elif flip_state == "R1_BROKEN":
        action_hint_zh = f"现价站上 R1（{r1}），R1 完成阻力转支撑互换，上方目标观察 R2（{r2}）。"
    else:
        action_hint_zh = f"现价运行于当日静态锁定区间 [{s1}, {r1}] 内，锚点盘中恒定不随波动漂移。"

    return {
        **locked_anchor,
        "spot_price": round(spot, digits),
        "flip_state": flip_state,
        "state_label_zh": state_label_zh,
        "tone": tone,
        "flipped_resistance": flipped_resistance,
        "flipped_support": flipped_support,
        "near_support_zone": near_support,
        "support_rebound_watch": support_rebound_watch,
        "bottom_signal_suppressed": bottom_signal_suppressed,
        "suppression_reason_zh": suppression_reason_zh,
        "action_hint_zh": action_hint_zh,
        "levels": enriched_levels,
    }


def get_or_lock_daily_sr_anchors(
    symbol: str,
    *,
    bars: Optional[Sequence[Dict[str, Any]]] = None,
    spot_price: Optional[float] = None,
    trading_date: Optional[str] = None,
    force_recompute: bool = False,
    storage: Optional[R2StorageClient] = None,
) -> Dict[str, Any]:
    """Lock daily `S1/S2/R1/R2` once per `(symbol, trading_date)` and evaluate real-time S/R flip state."""
    from data_gateway.gateway import gateway
    from services.market_regime import evaluate_crash_halt, peek_cached_vix_regime

    ident = resolve_symbol_identity(symbol)
    canonical = ident["canonical"]
    market = ident["market"]
    t_date = trading_date or current_market_trading_date(market)
    cache_key = f"{canonical}:{t_date}"
    store = storage or r2_client

    locked: Optional[Dict[str, Any]] = None
    if not force_recompute:
        with _ANCHOR_MEM_LOCK:
            cached = _ANCHOR_MEM_CACHE.get(cache_key)
            if cached is not None:
                locked = dict(cached)

        if locked is None:
            persisted_map = store.get_json(DAILY_ANCHORS_KEY)
            if isinstance(persisted_map, dict) and isinstance(persisted_map.get(cache_key), dict):
                locked = dict(persisted_map[cache_key])
                with _ANCHOR_MEM_LOCK:
                    _ANCHOR_MEM_CACHE[cache_key] = dict(locked)

    hist_bars: List[Dict[str, Any]] = list(bars) if bars is not None else []
    if locked is None:
        if not hist_bars:
            hist_bars = gateway.get_historical_bars(canonical, period="6mo", interval="1d") or []
        locked = compute_locked_daily_anchors(
            hist_bars,
            symbol=canonical,
            market=market,
            trading_date=t_date,
        )
        if locked.get("available"):
            with _ANCHOR_MEM_LOCK:
                _ANCHOR_MEM_CACHE[cache_key] = dict(locked)
            try:
                persisted_map = store.get_json(DAILY_ANCHORS_KEY)
                if not isinstance(persisted_map, dict):
                    persisted_map = {}
                persisted_map[cache_key] = locked
                if len(persisted_map) > MAX_STORED_ANCHOR_ENTRIES:
                    keep_keys = sorted(persisted_map.keys())[-MAX_STORED_ANCHOR_ENTRIES:]
                    persisted_map = {k: persisted_map[k] for k in keep_keys}
                store.put_json(DAILY_ANCHORS_KEY, persisted_map)
            except Exception as exc:
                logger.debug("Daily S/R anchor persistence skipped: %s", exc)

    if not locked.get("available"):
        return locked

    live_px = spot_price
    live_chg: Optional[float] = None
    live_hi: Optional[float] = None
    if live_px is None:
        try:
            q = gateway.get_quote(canonical, force_refresh=False) or {}
            px = _safe_float(q.get("price"))
            if px is not None and px > 0 and q.get("quality_status") != "UNAVAILABLE":
                live_px = px
                live_chg = _safe_float(q.get("change_percent"))
                live_hi = _safe_float(q.get("high"))
        except Exception:
            live_px = None

    vix_snap = peek_cached_vix_regime() or {}
    vix_hard_brake = bool(vix_snap.get("hard_brake") or vix_snap.get("state") == "BACKWARDATION_BRAKE")

    crash_bars = hist_bars if hist_bars else []
    if not crash_bars and bars is None:
        try:
            crash_bars = gateway.get_historical_bars(canonical, period="1mo", interval="1d") or []
        except Exception:
            crash_bars = []
    crash_info = (
        evaluate_crash_halt(
            canonical,
            crash_bars,
            live_price=live_px,
            live_change_pct=live_chg,
            intraday_high=live_hi,
        )
        if crash_bars
        else {"halt_active": False}
    )

    result = evaluate_sr_flip_state(
        locked,
        spot_price=live_px,
        vix_hard_brake=vix_hard_brake,
        crash_halt_active=bool(crash_info.get("halt_active")),
        crash_halt_reason=crash_info.get("reason_zh"),
    )

    # Strictly additive causal orderflow confirmation badge on S/R flip state (never alters S1/S2/R1/R2)
    of_bars = hist_bars if len(hist_bars) >= 15 else crash_bars
    if len(of_bars) >= 15:
        try:
            from orderflow.service import compute_orderflow_bundle

            of_bundle = compute_orderflow_bundle(of_bars[-90:], delta_source="BAR_PROXY")
            of_sum = of_bundle.get("summary") or {}
            dz = float(of_sum.get("latest_delta_z") or 0.0)
            flip_st = result.get("flip_state")
            if flip_st in ("R1_BROKEN", "ALL_RESISTANCE_BROKEN"):
                if dz >= 0.4 or of_sum.get("stance") == "BULLISH":
                    dc_status, dc_lbl = "CONFIRMED", f"突破获买方净 Delta 确认 (Z={dz:+.2f})"
                elif dz <= -0.8:
                    dc_status, dc_lbl = "DIVERGENT", f"警惕假突破：净 Delta 偏空背离 (Z={dz:+.2f})"
                else:
                    dc_status, dc_lbl = "NEUTRAL", f"突破净 Delta 中性 (Z={dz:+.2f})"
            elif flip_st in ("S1_BREACHED", "ALL_SUPPORT_BREACHED"):
                if dz <= -0.4 or of_sum.get("stance") == "BEARISH":
                    dc_status, dc_lbl = "CONFIRMED", f"破位伴随主动抛压确认 (Z={dz:+.2f})"
                elif dz >= 0.8:
                    dc_status, dc_lbl = "DIVERGENT", f"破位低位现买盘承接背离 (Z={dz:+.2f})"
                else:
                    dc_status, dc_lbl = "NEUTRAL", f"破位净 Delta 中性 (Z={dz:+.2f})"
            else:
                dc_status = "NEUTRAL"
                dc_lbl = f"箱体内净 Delta Z={dz:+.2f}（{of_sum.get('stance_label_zh', '均衡')}）"
            result["delta_confirmation"] = {
                "status": dc_status,
                "label_zh": dc_lbl,
                "recent_delta_z": round(dz, 2),
                "delta_source": of_bundle.get("delta_source", "BAR_PROXY"),
                "delta_source_badge_zh": of_bundle.get("delta_source_badge_zh", "OHLCV 近似"),
            }
        except Exception:
            pass

    return result
