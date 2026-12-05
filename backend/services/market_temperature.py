"""Index-Futures Lead Sentinel (`NQ=F` / `ES=F`) & Pure-US-Equity 4D Market Thermometer (`v3.5`).

Design Principles (100% original MIT implementation):
1. 24H Index Futures Lead Sentinel:
   - Independently tracks Nasdaq-100 E-Mini (`NQ=F`) and S&P 500 E-Mini (`ES=F`) with 180s TTL
     cache (30s negative cache on outage), providing overnight/pre-market directional lead without
     polluting the tradable equity stock universe.
2. Zero Cross-Asset Contamination (`is_pure_us_equity_symbol`):
   - Explicitly strips Crypto (`BTC*`, `ETH*`, `*-USD`, `*-USDT`, `IBIT`, `MSTR`, `COIN`, ...),
     Commodities/Bonds/FX (`GLD`, `SLV`, `TLT`, `IEF`, `HYG`, `USO`, `UUP`, `*=F`, `*=X`),
     Inverse/Leveraged Volatility & Hedge ETFs (`SQQQ`, `TQQQ`, `SOXS`, `SOXL`, `VIXY`, `UVXY`, `^VIX*`),
     and non-US tickers (`*.HK`, `*.SH`, `*.SZ`) before computing all 4 equity temperature dimensions.
   - Guarantees `0.0` score perturbation when crypto, gold, bonds, or inverse ETFs experience extreme swings.
3. 4D Clamped `[0, 100]` Scores + Hard Risk Caps:
   - `macro_bubble_score` (mid-cycle crowding & valuation/momentum extension)
   - `intraday_bubble_score` (short-horizon euphoria, seamlessly incorporating `NQ=F/ES=F` off-hours)
   - `macro_bottom_score` (right-side washout recovery; capped `<= 50.0` under VIX backwardation brake)
   - `intraday_bottom_score` (intraday stabilization; capped `<= 50.0` under VIX brake or unilateral plunge)
"""

from __future__ import annotations

import logging
import math
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from data_gateway.source_guard import evaluate_provider_access, provider_authorization_summary
from services.market_regime import (
    DEFAULT_CACHE_TTL_SECONDS,
    NEGATIVE_CACHE_TTL_SECONDS,
    _fetch_series_batch,
    _us_market_session_code,
    get_vix_regime_snapshot,
)

logger = logging.getLogger(__name__)

FUTURES_SENTINEL_SYMBOLS: Tuple[str, ...] = ("NQ=F", "ES=F")

PURE_US_EQUITY_BENCHMARKS: Tuple[str, ...] = (
    "SPY",
    "QQQ",
    "NVDA",
    "AAPL",
    "MSFT",
    "AMZN",
    "GOOGL",
    "META",
    "AVGO",
    "AMD",
    "TSLA",
    "XLK",
    "XLF",
    "XLI",
    "XLV",
)

NON_PURE_US_EQUITY_EXACT = frozenset(
    {
        # Crypto & high-beta crypto proxies
        "BTC",
        "ETH",
        "SOL",
        "DOGE",
        "XRP",
        "IBIT",
        "FBTC",
        "GBTC",
        "BITO",
        "ETHA",
        "MSTR",
        "COIN",
        "MARA",
        "RIOT",
        "CLSK",
        # Commodities, Bonds, Credit & FX ETFs
        "GLD",
        "IAU",
        "SLV",
        "USO",
        "UNG",
        "DBC",
        "TLT",
        "IEF",
        "SHY",
        "AGG",
        "BND",
        "HYG",
        "LQD",
        "UUP",
        "FXY",
        "XAUUSD",
        # Leveraged, Inverse & Volatility ETPs
        "SQQQ",
        "TQQQ",
        "SOXS",
        "SOXL",
        "SPXU",
        "UPRO",
        "SDOW",
        "SH",
        "PSQ",
        "QID",
        "SDS",
        "VIXY",
        "UVXY",
        "SVXY",
        "VXX",
        "UVIX",
    }
)

_TEMP_CACHE_LOCK = threading.Lock()
_TEMP_CACHE: Optional[Tuple[float, float, Dict[str, Any], str]] = None
_TEMP_SERIES_OVERRIDE: Optional[Callable[[Sequence[str]], Dict[str, List[Tuple[str, float]]]]] = None
_YAHOO_PROVIDER = "yahoo_v8"


def _temperature_access_decision():
    return evaluate_provider_access(
        _YAHOO_PROVIDER,
        market="US",
        capability_kind="bars",
    )


def _authorization_unavailable(decision) -> Dict[str, Any]:
    summary = provider_authorization_summary(_YAHOO_PROVIDER)
    return {
        "available": False,
        "degraded": True,
        "cache_hit": False,
        "reason_zh": "市场温度与期货哨兵来源未获授权，本次不读取上游，也不返回旧缓存。",
        "authorization_status": str(
            decision.data_authorization or summary["authorization_status"]
        ),
        "authorization_label_zh": summary["authorization_label_zh"],
        "authorization_note_zh": summary["authorization_note_zh"],
        "public_display_allowed": False,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def set_temperature_series_fetcher(
    fn: Optional[Callable[[Sequence[str]], Dict[str, List[Tuple[str, float]]]]]
) -> None:
    """Test seam: inject deterministic `(date, close)` daily series dictionary."""
    global _TEMP_SERIES_OVERRIDE
    _TEMP_SERIES_OVERRIDE = fn


def clear_market_temperature_cache() -> None:
    """Clear in-memory market thermometer TTL cache."""
    global _TEMP_CACHE
    with _TEMP_CACHE_LOCK:
        _TEMP_CACHE = None


def _clamp_100(val: float) -> float:
    if not math.isfinite(val):
        return 0.0
    return round(float(np.clip(val, 0.0, 100.0)), 1)


def is_pure_us_equity_symbol(symbol: str) -> bool:
    """Return True ONLY for unleveraged US equities & pure US equity index/sector ETFs."""
    raw = str(symbol or "").strip().upper()
    if not raw:
        return False
    if raw.startswith("^") or "=" in raw or "/" in raw:
        return False
    if raw.endswith((".HK", ".SH", ".SZ", ".SS", "-USD", "-USDT", "USDT")):
        return False
    if raw.startswith(("BTC", "ETH", "SOL", "DOGE", "XAU", "XAG")):
        return False
    if raw in NON_PURE_US_EQUITY_EXACT:
        return False
    return True


def _clean_close_series(pts: Optional[Sequence[Tuple[str, float]]]) -> List[Tuple[str, float]]:
    if not pts:
        return []
    by_d: Dict[str, float] = {}
    for d_raw, v_raw in pts:
        d = str(d_raw or "")[:10]
        try:
            v = float(v_raw)
        except (TypeError, ValueError):
            continue
        if len(d) == 10 and math.isfinite(v) and v > 0:
            by_d[d] = v
    return sorted(by_d.items(), key=lambda x: x[0])


def _series_diagnostics(pts: List[Tuple[str, float]]) -> Optional[Dict[str, float]]:
    if len(pts) < 2:
        return None
    closes = np.asarray([v for _, v in pts], dtype=float)
    spot = float(closes[-1])
    prev = float(closes[-2])
    chg_1d = ((spot - prev) / prev) * 100.0 if prev > 0 else 0.0

    ref_5 = float(closes[-6]) if len(closes) >= 6 else float(closes[0])
    chg_5d = ((spot - ref_5) / ref_5) * 100.0 if ref_5 > 0 else chg_1d

    win20 = closes[-min(20, len(closes)) :]
    sma20 = float(np.mean(win20))
    sma20_gap_pct = ((spot - sma20) / sma20) * 100.0 if sma20 > 0 else 0.0

    win60 = closes[-min(60, len(closes)) :]
    sma60 = float(np.mean(win60))
    sma60_gap_pct = ((spot - sma60) / sma60) * 100.0 if sma60 > 0 else sma20_gap_pct

    # Causal Wilder/rolling 14D RSI from closes
    diffs = np.diff(closes[-min(16, len(closes)) :])
    gains = float(np.mean(np.maximum(diffs, 0.0))) if len(diffs) > 0 else 0.0
    losses = float(np.mean(np.maximum(-diffs, 0.0))) if len(diffs) > 0 else 0.0
    if gains == 0.0 and losses == 0.0:
        rsi14 = 50.0
    elif losses == 0.0:
        rsi14 = 95.0
    else:
        rs = gains / losses
        rsi14 = 100.0 - (100.0 / (1.0 + rs))

    # Close-to-close realized daily move proxy for ATR% when only close series is fetched
    pct_abs = np.abs(np.diff(closes[-min(15, len(closes)) :]) / closes[-min(15, len(closes)) : -1]) * 100.0
    sigma_1d_pct = float(np.clip(np.mean(pct_abs) * 1.25 if len(pct_abs) > 0 else 1.5, 0.4, 12.0))

    return {
        "spot": round(spot, 2),
        "change_1d_pct": round(chg_1d, 2),
        "change_5d_pct": round(chg_5d, 2),
        "sma20_gap_pct": round(sma20_gap_pct, 2),
        "sma60_gap_pct": round(sma60_gap_pct, 2),
        "rsi_14": round(rsi14, 1),
        "atr_proxy_pct": round(sigma_1d_pct, 2),
    }


def _zone_label_bubble(score: float) -> Tuple[str, str]:
    if score >= 75.0:
        return "EXTREME_EUPHORIA", "极度过热 · 严防追高拥挤"
    if score >= 58.0:
        return "ELEVATED_CROWDING", "情绪偏热 · 分批止盈保护"
    if score >= 35.0:
        return "HEALTHY_NEUTRAL", "温度适中 · 正常轮动"
    return "COOL_UNTOUCHED", "情绪偏冷 · 未见泡沫化"


def _zone_label_bottom(score: float, capped: bool) -> Tuple[str, str]:
    if capped:
        return "CAPPED_BY_RISK_LOCK", "风控封顶 (≤50) · 严禁左侧接刀"
    if score >= 70.0:
        return "RIGHT_SIDE_WASHOUT", "恐慌出清 · 右侧试错观察窗"
    if score >= 52.0:
        return "STABILIZING_WATCH", "超跌减速 · 等待企稳确认"
    return "NO_BOTTOM_EDGE", "暂无赔率优势 · 耐心观望"


def compute_market_temperature_from_inputs(
    series_by_symbol: Dict[str, Sequence[Tuple[str, float]]],
    *,
    vix_regime: Optional[Dict[str, Any]] = None,
    session_code: Optional[str] = None,
) -> Dict[str, Any]:
    """Pure, deterministic computation of Futures Sentinel + 4D Pure-Equity Market Thermometer."""
    now_iso = datetime.now(timezone.utc).isoformat()
    sess = (session_code or _us_market_session_code()).strip().upper()
    vix_info = vix_regime or {}

    # 1. Index Futures Sentinel (`NQ=F`, `ES=F`) — strictly non-tradable lead indicators
    futures_items: List[Dict[str, Any]] = []
    fut_diag_map: Dict[str, Dict[str, float]] = {}
    for fut_sym, name_zh in (("NQ=F", "纳指100期货"), ("ES=F", "标普500期货")):
        pts = _clean_close_series(series_by_symbol.get(fut_sym))
        diag = _series_diagnostics(pts)
        if diag is not None:
            fut_diag_map[fut_sym] = diag
            futures_items.append(
                {
                    "symbol": fut_sym,
                    "name_zh": name_zh,
                    "available": True,
                    **diag,
                    "as_of": pts[-1][0],
                }
            )
        else:
            futures_items.append(
                {
                    "symbol": fut_sym,
                    "name_zh": name_zh,
                    "available": False,
                    "spot": None,
                    "change_1d_pct": None,
                    "change_5d_pct": None,
                    "sma20_gap_pct": None,
                    "atr_proxy_pct": None,
                    "as_of": None,
                }
            )

    fut_1d_vals = [d["change_1d_pct"] for d in fut_diag_map.values()]
    fut_mean_1d = float(np.mean(fut_1d_vals)) if fut_1d_vals else None
    if fut_mean_1d is None:
        lead_state = "UNAVAILABLE"
        lead_badge_zh = "期货先导暂缺"
    elif fut_mean_1d >= 0.65:
        lead_state = "RISK_ON_LEAD"
        lead_badge_zh = f"夜盘/期货先导领涨 ({fut_mean_1d:+.2f}%)"
    elif fut_mean_1d <= -0.65:
        lead_state = "RISK_OFF_LEAD"
        lead_badge_zh = f"夜盘/期货先导承压 ({fut_mean_1d:+.2f}%)"
    else:
        lead_state = "NEUTRAL"
        lead_badge_zh = f"期货先导平稳 ({fut_mean_1d:+.2f}%)"

    # 2. Pure-US-Equity Universe Filter (strictly strips Crypto, Gold, Bonds, Inverse/Vol ETFs, HK/CN)
    equity_diags: Dict[str, Dict[str, float]] = {}
    excluded_symbols: List[str] = []
    for raw_sym, raw_pts in (series_by_symbol or {}).items():
        sym_up = str(raw_sym or "").strip().upper()
        if sym_up in FUTURES_SENTINEL_SYMBOLS:
            continue
        if not is_pure_us_equity_symbol(sym_up):
            excluded_symbols.append(sym_up)
            continue
        pts = _clean_close_series(raw_pts)
        diag = _series_diagnostics(pts)
        if diag is not None:
            equity_diags[sym_up] = diag

    if not equity_diags:
        return {
            "available": False,
            "degraded": True,
            "session_code": sess,
            "basis": "PURE_US_EQUITY_ONLY",
            "tradable_universe_contaminated": False,
            "pure_equity_count": 0,
            "excluded_non_equity_symbols": sorted(set(excluded_symbols)),
            "futures_sentinel": {
                "available": bool(fut_diag_map),
                "lead_state": lead_state,
                "lead_badge_zh": lead_badge_zh,
                "contracts": futures_items,
            },
            "scores": None,
            "reason": "纯美股基准序列暂不可用，已诚实降级不输出虚构温度值。",
            "updated_at": now_iso,
        }

    all_eq = list(equity_diags.values())
    mean_sma20_gap = float(np.mean([d["sma20_gap_pct"] for d in all_eq]))
    mean_sma60_gap = float(np.mean([d["sma60_gap_pct"] for d in all_eq]))
    mean_rsi = float(np.mean([d["rsi_14"] for d in all_eq]))
    mean_1d = float(np.mean([d["change_1d_pct"] for d in all_eq]))
    mean_5d = float(np.mean([d["change_5d_pct"] for d in all_eq]))
    pct_overbought = float(np.mean([1.0 if d["rsi_14"] >= 70.0 else 0.0 for d in all_eq]) * 100.0)
    pct_oversold = float(np.mean([1.0 if d["rsi_14"] <= 34.0 else 0.0 for d in all_eq]) * 100.0)
    pct_up_today = float(np.mean([1.0 if d["change_1d_pct"] > 0.0 else 0.0 for d in all_eq]) * 100.0)
    pct_surging = float(np.mean([1.0 if d["change_1d_pct"] >= 2.2 else 0.0 for d in all_eq]) * 100.0)

    vix_spot = vix_info.get("vix_spot")
    vix_hard_brake = bool(vix_info.get("hard_brake") or vix_info.get("state") == "BACKWARDATION_BRAKE")
    vix_washout_ok = bool(vix_info.get("state") == "WASHOUT_BOTTOM_WINDOW")
    vix_complacent_boost = 10.0 if (isinstance(vix_spot, (int, float)) and 0 < vix_spot <= 14.0) else 0.0

    # Dimension 1: Macro Bubble Score (mid-cycle crowding & SMA20/SMA60/RSI extension)
    raw_macro_bubble = (
        28.0
        + max(0.0, mean_sma20_gap) * 5.2
        + max(0.0, mean_sma60_gap) * 2.4
        + max(0.0, mean_rsi - 55.0) * 1.45
        + pct_overbought * 0.25
        + vix_complacent_boost
        - max(0.0, -mean_sma20_gap) * 3.5
    )
    macro_bubble_score = _clamp_100(raw_macro_bubble)

    # Dimension 2: Intraday Bubble Score (blends futures lead more heavily outside US regular session)
    fut_impulse = fut_mean_1d if fut_mean_1d is not None else mean_1d
    intraday_driver = (0.65 * fut_impulse + 0.35 * mean_1d) if sess != "REGULAR" else (0.70 * mean_1d + 0.30 * fut_impulse)
    raw_intraday_bubble = (
        30.0
        + max(0.0, intraday_driver) * 15.5
        + max(0.0, mean_5d) * 3.8
        + pct_surging * 0.32
        - max(0.0, -intraday_driver) * 9.0
    )
    intraday_bubble_score = _clamp_100(raw_intraday_bubble)

    # Dimension 3: Macro Bottom Score (right-side washout recovery; HARD-CAPPED <= 50 under VIX brake)
    raw_macro_bottom = (
        22.0
        + max(0.0, -mean_sma20_gap) * 5.5
        + pct_oversold * 0.42
        + max(0.0, 50.0 - mean_rsi) * 1.35
        + (16.0 if vix_washout_ok else 0.0)
        + (6.0 if mean_1d >= -0.25 and mean_sma20_gap < -2.0 else 0.0)
    )
    macro_bottom_capped = bool(vix_hard_brake)
    macro_bottom_score = _clamp_100(min(raw_macro_bottom, 50.0) if macro_bottom_capped else raw_macro_bottom)

    # Dimension 4: Intraday Bottom Score (stabilizing after dip; HARD-CAPPED <= 50 under plunge/brake)
    unilateral_plunge = bool(
        vix_hard_brake
        or (fut_mean_1d is not None and fut_mean_1d <= -1.8)
        or (mean_1d <= -2.0 and pct_up_today < 22.0)
    )
    stabilizing_rebound = 14.0 if (mean_5d <= -2.5 and intraday_driver >= -0.20) else 0.0
    raw_intraday_bottom = (
        24.0
        + max(0.0, -mean_5d) * 5.0
        + max(0.0, -mean_sma20_gap) * 2.8
        + stabilizing_rebound
        + (pct_oversold * 0.25)
    )
    intraday_bottom_capped = unilateral_plunge
    intraday_bottom_score = _clamp_100(
        min(raw_intraday_bottom, 50.0) if intraday_bottom_capped else raw_intraday_bottom
    )

    mb_zone, mb_label = _zone_label_bubble(macro_bubble_score)
    ib_zone, ib_label = _zone_label_bubble(intraday_bubble_score)
    mbot_zone, mbot_label = _zone_label_bottom(macro_bottom_score, macro_bottom_capped)
    ibot_zone, ibot_label = _zone_label_bottom(intraday_bottom_score, intraday_bottom_capped)

    return {
        "available": True,
        "degraded": False,
        "session_code": sess,
        "basis": "PURE_US_EQUITY_ONLY",
        "basis_label_zh": "纯美股口径（已剔除加密/商品/债券/反向与波动率 ETF，零跨资产污染）",
        "tradable_universe_contaminated": False,
        "pure_equity_count": len(equity_diags),
        "pure_equity_symbols": sorted(equity_diags.keys()),
        "excluded_non_equity_symbols": sorted(set(excluded_symbols)),
        "vix_hard_brake_active": vix_hard_brake,
        "futures_sentinel": {
            "available": bool(fut_diag_map),
            "lead_state": lead_state,
            "lead_badge_zh": lead_badge_zh,
            "mean_change_1d_pct": round(fut_mean_1d, 2) if fut_mean_1d is not None else None,
            "contracts": futures_items,
        },
        "scores": {
            "macro_bubble_score": macro_bubble_score,
            "intraday_bubble_score": intraday_bubble_score,
            "macro_bottom_score": macro_bottom_score,
            "intraday_bottom_score": intraday_bottom_score,
        },
        "dimensions": [
            {
                "key": "macro_bubble_score",
                "title_zh": "大盘中期泡沫度",
                "score": macro_bubble_score,
                "zone": mb_zone,
                "status_zh": mb_label,
                "capped": False,
            },
            {
                "key": "intraday_bubble_score",
                "title_zh": "日内情绪过热度",
                "score": intraday_bubble_score,
                "zone": ib_zone,
                "status_zh": ib_label,
                "capped": False,
            },
            {
                "key": "macro_bottom_score",
                "title_zh": "大盘右侧抄底度",
                "score": macro_bottom_score,
                "zone": mbot_zone,
                "status_zh": mbot_label,
                "capped": macro_bottom_capped,
            },
            {
                "key": "intraday_bottom_score",
                "title_zh": "日内超跌企稳度",
                "score": intraday_bottom_score,
                "zone": ibot_zone,
                "status_zh": ibot_label,
                "capped": intraday_bottom_capped,
            },
        ],
        "breadth_snapshot": {
            "mean_change_1d_pct": round(mean_1d, 2),
            "mean_change_5d_pct": round(mean_5d, 2),
            "mean_sma20_gap_pct": round(mean_sma20_gap, 2),
            "mean_rsi_14": round(mean_rsi, 1),
            "up_breadth_pct": round(pct_up_today, 1),
            "overbought_pct": round(pct_overbought, 1),
            "oversold_pct": round(pct_oversold, 1),
        },
        "updated_at": now_iso,
    }


def get_market_temperature_snapshot(force_refresh: bool = False) -> Dict[str, Any]:
    """Fetch & cache (`180s` TTL) `NQ=F / ES=F` futures sentinel + 4D pure-equity thermometer."""
    global _TEMP_CACHE
    decision = _temperature_access_decision()
    if not decision.allowed:
        return _authorization_unavailable(decision)
    summary = provider_authorization_summary(_YAHOO_PROVIDER)
    authorization_status = str(
        decision.data_authorization or summary["authorization_status"]
    )
    authorization_signature = (
        f"{int(decision.allowed)}:{decision.code}:{authorization_status}"
    )
    now = time.monotonic()
    if not force_refresh:
        with _TEMP_CACHE_LOCK:
            if (
                _TEMP_CACHE is not None
                and _TEMP_CACHE[3] == authorization_signature
                and (now - _TEMP_CACHE[0]) < _TEMP_CACHE[1]
            ):
                cached = dict(_TEMP_CACHE[2])
                cached["cache_hit"] = True
                return cached

    fetch_symbols = [*FUTURES_SENTINEL_SYMBOLS, *PURE_US_EQUITY_BENCHMARKS]
    if _TEMP_SERIES_OVERRIDE is not None:
        raw_series = _TEMP_SERIES_OVERRIDE(fetch_symbols)
    else:
        raw_series = _fetch_series_batch(fetch_symbols, range_str="3mo", timeout=5.0)

    vix_snap = get_vix_regime_snapshot(force_refresh=force_refresh)
    snap = compute_market_temperature_from_inputs(raw_series, vix_regime=vix_snap)
    snap["cache_hit"] = False
    snap["authorization_status"] = authorization_status
    snap["authorization_label_zh"] = summary["authorization_label_zh"]
    snap["authorization_note_zh"] = summary["authorization_note_zh"]
    snap["public_display_allowed"] = False

    ttl = DEFAULT_CACHE_TTL_SECONDS if snap.get("available") else NEGATIVE_CACHE_TTL_SECONDS
    with _TEMP_CACHE_LOCK:
        _TEMP_CACHE = (
            time.monotonic(),
            float(ttl),
            dict(snap),
            authorization_signature,
        )
    return snap
