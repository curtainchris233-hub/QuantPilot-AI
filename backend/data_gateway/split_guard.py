"""Stock Split / Reverse-Split Anomaly Detection & Self-Healing Guard.

Protects historical OHLCV bars and automated stop-loss/price alerts against
unadjusted corporate split discontinuities (e.g., 1-for-10 or 1-for-8 splits):
- Zero network overhead when no >= ±40% discontinuity exists (O(n) scan).
- When a discontinuity (ratio <= 0.60 or >= 1.67) is detected:
  1. Matches against standard split/reverse-split factors within ±4% tolerance.
  2. If confirmed via explicit/upstream split factor, heals prior unadjusted OHLC (/= factor)
     and Volume (*= factor) cleanly and records `split_healed=True`.
  3. If unconfirmed, NEVER silently corrupts bars; flags `split_suspect_unhealed=True` so
     downstream stop-loss alerts suppress false panic triggers.
"""

from __future__ import annotations

import logging
import math
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import requests

from data_gateway.source_guard import provider_source_allowed
from data_gateway.providers import HTTP_HEADERS

logger = logging.getLogger(__name__)

# Common forward splits (>1) and reverse splits (<1)
STANDARD_SPLIT_FACTORS: Tuple[float, ...] = (
    2.0,
    3.0,
    4.0,
    5.0,
    6.0,
    7.0,
    8.0,
    10.0,
    15.0,
    20.0,
    25.0,
    0.5,
    1.0 / 3.0,
    0.25,
    0.2,
    0.1,
    0.05,
)

# Relative jump bounds triggering inspection (ratio = prev / curr for forward splits)
JUMP_RATIO_LOW = 0.60   # >= 40% single-step drop (e.g. 2:1 split -> 0.50)
JUMP_RATIO_HIGH = 1.67  # >= 67% single-step jump (e.g. 1:2 reverse split -> 2.00)
FACTOR_MATCH_TOLERANCE = 0.045

_SPLIT_LOOKUP_OVERRIDE: Optional[Callable[[str], Optional[float]]] = None


def set_split_lookup_fn(fn: Optional[Callable[[str], Optional[float]]]) -> None:
    """Test seam: inject offline split factor lookup fn(yahoo_symbol) -> Optional[float]."""
    global _SPLIT_LOOKUP_OVERRIDE
    _SPLIT_LOOKUP_OVERRIDE = fn


def match_standard_split_factor(observed_factor: float) -> Optional[float]:
    """Match an observed price factor (prev_close / curr_close) to a standard corporate split ratio."""
    if not math.isfinite(observed_factor) or observed_factor <= 0:
        return None
    best: Optional[float] = None
    best_err = FACTOR_MATCH_TOLERANCE + 1.0
    for cand in STANDARD_SPLIT_FACTORS:
        rel_err = abs(observed_factor - cand) / cand
        if rel_err <= FACTOR_MATCH_TOLERANCE and rel_err < best_err:
            best_err = rel_err
            best = cand
    return best


def fetch_latest_yahoo_split_factor(yahoo_symbol: str, timeout: float = 4.0) -> Optional[float]:
    """Fetch the most recent split ratio via Yahoo only when the registered policy allows."""
    if _SPLIT_LOOKUP_OVERRIDE is not None:
        return _SPLIT_LOOKUP_OVERRIDE(yahoo_symbol)
    if not provider_source_allowed(
        "yahoo_v8",
        market="US",
        capability_kind="bars",
    ):
        logger.warning("Yahoo split lookup blocked by source authorization policy for %s", yahoo_symbol)
        return None
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_symbol}"
        resp = requests.get(
            url,
            params={"interval": "1d", "range": "3mo", "events": "splits"},
            headers=HTTP_HEADERS,
            timeout=timeout,
        )
        if resp.status_code != 200:
            return None
        results = ((resp.json().get("chart") or {}).get("result") or [])
        if not results:
            return None
        splits = ((results[0].get("events") or {}).get("splits") or {})
        if not isinstance(splits, dict) or not splits:
            return None
        latest_ts = max(splits.keys(), key=lambda k: int(k))
        sp = splits[latest_ts]
        num = float(sp.get("numerator") or 0)
        den = float(sp.get("denominator") or 0)
        if num > 0 and den > 0 and num != den:
            return num / den
    except Exception as exc:
        logger.debug("Yahoo split lookup failed for %s: %s", yahoo_symbol, exc)
    return None


def _is_jump(curr_price: float, prev_price: float) -> bool:
    if curr_price <= 0 or prev_price <= 0:
        return False
    ratio = curr_price / prev_price
    return ratio <= JUMP_RATIO_LOW or ratio >= JUMP_RATIO_HIGH


def detect_and_heal_bars(
    symbol: str,
    market: str,
    bars: Sequence[Dict[str, Any]],
    *,
    yahoo_symbol: Optional[str] = None,
    live_price: Optional[float] = None,
    confirmed_split_factor: Optional[float] = None,
    allow_network_lookup: bool = False,
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Inspect daily OHLCV bars (and optional live price) for unadjusted split jumps.

    Returns `(bars_out, guard_meta)` where `bars_out` is a shallow copy with healed
    historical bars if a split was confirmed, or unmodified bars with `split_suspect_unhealed=True`
    if an unverified >= ±40% jump occurred.
    """
    meta: Dict[str, Any] = {
        "split_detected": False,
        "split_healed": False,
        "split_factor": None,
        "healed_bars": 0,
        "split_date": None,
        "split_suspect_unhealed": False,
        "suspect_ratio": None,
        "warning_zh": None,
    }

    sym = (symbol or "").strip().upper()
    out_bars = [dict(b) for b in (bars or [])]
    if market == "crypto" or sym.startswith("^") or "=" in sym or len(out_bars) < 3:
        return out_bars, meta

    # 1. Scan trailing window (last 30 bars) for most recent >= ±40% close-to-close jump
    jump_idx: Optional[int] = None
    observed_factor: Optional[float] = None
    live_jump = False

    scan_start = max(1, len(out_bars) - 30)
    for i in range(len(out_bars) - 1, scan_start - 1, -1):
        c_curr = float(out_bars[i].get("close") or 0.0)
        c_prev = float(out_bars[i - 1].get("close") or 0.0)
        if _is_jump(c_curr, c_prev):
            jump_idx = i
            observed_factor = c_prev / c_curr  # e.g. 800 -> 100 gives factor 8.0
            break

    # Also check live_price vs last_close if no historical bar jump was found
    if jump_idx is None and live_price is not None and live_price > 0:
        last_close = float(out_bars[-1].get("close") or 0.0)
        if _is_jump(live_price, last_close):
            jump_idx = len(out_bars)
            observed_factor = last_close / live_price
            live_jump = True

    if jump_idx is None or observed_factor is None:
        return out_bars, meta

    meta["split_detected"] = True
    meta["suspect_ratio"] = round(1.0 / observed_factor, 4)

    matched_std = match_standard_split_factor(observed_factor)
    verified_factor: Optional[float] = None

    if confirmed_split_factor is not None and confirmed_split_factor > 0:
        if abs(observed_factor - confirmed_split_factor) / confirmed_split_factor <= 0.12:
            verified_factor = float(confirmed_split_factor)
    elif allow_network_lookup and matched_std is not None:
        upstream_factor = fetch_latest_yahoo_split_factor(yahoo_symbol or sym)
        if upstream_factor is not None and abs(observed_factor - upstream_factor) / upstream_factor <= 0.12:
            verified_factor = float(upstream_factor)

    if verified_factor is not None:
        # Heal all bars strictly before jump_idx
        for idx in range(0, jump_idx):
            b = out_bars[idx]
            for fld in ("open", "high", "low", "close"):
                val = b.get(fld)
                if isinstance(val, (int, float)) and val > 0:
                    b[fld] = round(float(val) / verified_factor, 6)
            vol = b.get("volume")
            if isinstance(vol, (int, float)) and vol >= 0:
                b["volume"] = int(round(float(vol) * verified_factor))

        meta["split_healed"] = True
        meta["split_factor"] = round(verified_factor, 4)
        meta["healed_bars"] = jump_idx
        meta["split_date"] = None if live_jump else out_bars[jump_idx].get("date")
        meta["warning_zh"] = (
            f"检测到 {sym} 约 {verified_factor:g}:1 拆合股除权跳变，已自动自愈前序 {jump_idx} 根历史 K 线。"
        )
        return out_bars, meta

    # Unverified jump: never corrupt bars; surface suspect flag to suppress false stop-loss alerts
    pct_jump = round(((1.0 / observed_factor) - 1.0) * 100.0, 1)
    meta["split_suspect_unhealed"] = True
    meta["warning_zh"] = (
        f"检测到 {sym} 出现 {pct_jump:+.1f}% 剧烈价差跳变（疑似未除权拆合股或数据异常），"
        "未篡改 K 线并已暂停下破类止损误触发，请人工核对除权状态。"
    )
    return out_bars, meta
