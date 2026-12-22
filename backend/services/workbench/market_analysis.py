"""Instrument resolution and objective market regimes from closed bars."""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

import pandas as pd

from data_gateway.symbols import resolve_bar_instrument_meta
from quant_core import indicators as qind

from .catalog import INSTRUMENT_METADATA, SYMBOL_TO_THEMES, _MARKET_FILTER_ALIASES, _REGIME_LABELS_ZH

# ---------------------------------------------------------------------------
# Pure Utility & Objective Indicator Helpers (quant_core.indicators ONLY)
# ---------------------------------------------------------------------------


def _utc_iso_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _finite_float(val: Any, digits: Optional[int] = None) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    return round(num, digits) if digits is not None else num


def _last_finite(series: pd.Series, digits: int = 4) -> Optional[float]:
    if series is None or len(series) == 0:
        return None
    return _finite_float(series.iloc[-1], digits=digits)


def _normalize_market_filter(market: Optional[str]) -> Optional[str]:
    if market is None:
        return None
    key = str(market).strip().upper()
    if not key or key == "ALL":
        return None
    return _MARKET_FILTER_ALIASES.get(key, key)


def _infer_instrument_info(symbol: str, market_hint: Optional[str] = None) -> Dict[str, Any]:
    canon = str(symbol or "").strip().upper()
    curated = INSTRUMENT_METADATA.get(canon)
    if curated is not None:
        return {
            "symbol": canon,
            "name": curated["name"],
            "name_zh": curated["name_zh"],
            "pinyin": curated["pinyin"],
            "market": curated["market"],
            "sector": curated["sector"],
            "sector_zh": curated["sector_zh"],
            "themes": list(SYMBOL_TO_THEMES.get(canon, ())),
        }

    inferred_market = (market_hint or "").strip().upper()
    if not inferred_market:
        try:
            inferred_market = resolve_bar_instrument_meta(canon)["market_code"]
        except Exception:
            inferred_market = "US"

    if inferred_market == "CRYPTO":
        sector, sector_zh = "Digital Assets", "数字资产"
    elif canon.startswith("^"):
        sector, sector_zh = "Macro Index", "宏观指数"
    else:
        sector, sector_zh = "Other Equity", "其他证券"

    return {
        "symbol": canon,
        "name": canon,
        "name_zh": canon,
        "pinyin": canon.lower(),
        "market": inferred_market,
        "sector": sector,
        "sector_zh": sector_zh,
        "themes": list(SYMBOL_TO_THEMES.get(canon, ())),
    }


def _classify_regime_from_frame(
    df: pd.DataFrame,
    *,
    market: str,
    benchmark_symbol: Optional[str] = None,
) -> Dict[str, Any]:
    """Compute strictly causal objective Trend x Volatility regime via quant_core.indicators."""
    n = len(df)
    if n < 20:
        return {
            "code": "UNAVAILABLE",
            "trend": "UNAVAILABLE",
            "volatility": "UNAVAILABLE",
            "label_zh": "本地数据不足（预热期）",
            "benchmark_symbol": benchmark_symbol,
            "as_of_date": str(df["session_date"].iloc[-1]) if n > 0 else None,
            "bars_used": n,
            "evidence": {},
        }

    closes = df["close"].astype(float)
    ema20_s = qind.ema(closes, 20)
    ema50_s = qind.ema(closes, 50)
    atr14_s = qind.atr(df, 14)
    adx_pack = qind.adx(df, 14)
    rsi14_s = qind.rsi(closes, 14)

    close_val = _finite_float(closes.iloc[-1], 4)
    ema20_val = _last_finite(ema20_s, 4)
    ema50_val = _last_finite(ema50_s, 4)
    atr14_val = _last_finite(atr14_s, 4)
    adx14_val = _last_finite(adx_pack["adx"], 2)
    rsi14_val = _last_finite(rsi14_s, 2)
    atr_pct = (
        round((atr14_val / close_val) * 100.0, 2)
        if (atr14_val is not None and close_val is not None and close_val > 0.0)
        else None
    )
    as_of_date = str(df["session_date"].iloc[-1])

    if close_val is None or ema20_val is None:
        return {
            "code": "UNAVAILABLE",
            "trend": "UNAVAILABLE",
            "volatility": "UNAVAILABLE",
            "label_zh": "本地数据不足（预热期）",
            "benchmark_symbol": benchmark_symbol,
            "as_of_date": as_of_date,
            "bars_used": n,
            "evidence": {},
        }

    # Causal trend classification
    if ema50_val is not None:
        if close_val > ema20_val and ema20_val > ema50_val:
            trend = "UPTREND"
        elif close_val < ema20_val and ema20_val < ema50_val:
            trend = "DOWNTREND"
        else:
            trend = "RANGE"
    else:
        ema20_prev = _finite_float(ema20_s.iloc[max(0, n - 6)], 4)
        if ema20_prev is not None and close_val > ema20_val and ema20_val > ema20_prev:
            trend = "UPTREND"
        elif ema20_prev is not None and close_val < ema20_val and ema20_val < ema20_prev:
            trend = "DOWNTREND"
        else:
            trend = "RANGE"

    # Causal volatility classification from Wilder ATR%
    if atr_pct is None:
        volatility = "UNAVAILABLE"
    else:
        high_th, low_th = (5.5, 2.2) if market == "CRYPTO" else (3.2, 1.2)
        if atr_pct >= high_th:
            volatility = "HIGH_VOL"
        elif atr_pct <= low_th:
            volatility = "LOW_VOL"
        else:
            volatility = "NORMAL_VOL"

    code = f"{trend}_{volatility}" if volatility != "UNAVAILABLE" else f"{trend}_UNAVAILABLE"
    label_zh = _REGIME_LABELS_ZH.get((trend, volatility), f"{trend} · {volatility}")

    return {
        "code": code,
        "trend": trend,
        "volatility": volatility,
        "label_zh": label_zh,
        "benchmark_symbol": benchmark_symbol,
        "as_of_date": as_of_date,
        "bars_used": n,
        "evidence": {
            "close": close_val,
            "ema20": ema20_val,
            "ema50": ema50_val,
            "adx14": adx14_val,
            "atr_pct": atr_pct,
            "rsi14": rsi14_val,
        },
    }


def _analyze_closed_bars(
    bars: Sequence[Mapping[str, Any]],
    *,
    symbol: str,
    market: str,
) -> Dict[str, Any]:
    """Compute strictly causal closed-bar metrics, regime, and deterministic rule matches."""
    closed_rows: List[Dict[str, Any]] = []
    for row in bars:
        if row.get("closed") is False or row.get("is_closed") is False:
            continue
        o = _finite_float(row.get("open"))
        h = _finite_float(row.get("high"))
        lo = _finite_float(row.get("low"))
        c = _finite_float(row.get("close"))
        v = _finite_float(row.get("volume"))
        if o is None or h is None or lo is None or c is None or c <= 0.0:
            continue
        session_d = str(row.get("session_date") or row.get("date") or "")[:10]
        sort_key = str(row.get("bar_start_utc") or session_d)
        closed_rows.append(
            {
                "sort_key": sort_key,
                "session_date": session_d,
                "open": o,
                "high": h,
                "low": lo,
                "close": c,
                "volume": max(0.0, v if v is not None else 0.0),
                "source_id": str(row.get("source_id") or "local_parquet"),
            }
        )

    closed_rows.sort(key=lambda r: r["sort_key"])
    n = len(closed_rows)
    if n == 0:
        return {
            "bars_count": 0,
            "as_of_date": None,
            "source_id": None,
            "price": None,
            "prev_close": None,
            "change_pct": None,
            "ret_5d_pct": None,
            "ret_20d_pct": None,
            "volume_ratio": None,
            "rsi14": None,
            "atr_pct": None,
            "ema20": None,
            "ema50": None,
            "adx14": None,
            "sparkline": [],
            "regime": {
                "code": "UNAVAILABLE",
                "trend": "UNAVAILABLE",
                "volatility": "UNAVAILABLE",
                "label_zh": "本地数据不足",
                "benchmark_symbol": None,
                "as_of_date": None,
                "bars_used": 0,
                "evidence": {},
            },
            "strategy_signals": [],
            "breakout_triggered": False,
            "squeeze_released": False,
        }

    df = pd.DataFrame(closed_rows)
    closes = df["close"].astype(float)
    price = _finite_float(closes.iloc[-1], 4)
    prev_close = _finite_float(closes.iloc[-2], 4) if n >= 2 else None
    change_pct = (
        round(((price - prev_close) / prev_close) * 100.0, 2)
        if (price is not None and prev_close is not None and prev_close > 0.0)
        else None
    )
    ret_5d_pct = (
        round(((price / float(closes.iloc[-6])) - 1.0) * 100.0, 2)
        if (price is not None and n >= 6 and float(closes.iloc[-6]) > 0.0)
        else None
    )
    ret_20d_pct = (
        round(((price / float(closes.iloc[-21])) - 1.0) * 100.0, 2)
        if (price is not None and n >= 21 and float(closes.iloc[-21]) > 0.0)
        else None
    )

    sparkline = [round(float(x), 4) for x in closes.iloc[-16:].tolist()]
    as_of_date = closed_rows[-1]["session_date"] or None
    source_id = closed_rows[-1]["source_id"]

    # Compute indicators strictly from quant_core.indicators (honest None during warmup)
    rsi14 = _last_finite(qind.rsi(closes, 14), 2) if n >= 15 else None
    atr14 = _last_finite(qind.atr(df, 14), 4) if n >= 14 else None
    atr_pct = (
        round((atr14 / price) * 100.0, 2)
        if (atr14 is not None and price is not None and price > 0.0)
        else None
    )
    ema20 = _last_finite(qind.ema(closes, 20), 4) if n >= 20 else None
    ema50 = _last_finite(qind.ema(closes, 50), 4) if n >= 50 else None
    adx14 = _last_finite(qind.adx(df, 14)["adx"], 2) if n >= 28 else None

    vol_ratio: Optional[float] = None
    if n >= 10 and float(df["volume"].iloc[-1]) > 0.0:
        vol_ratio = _last_finite(qind.volume_ratio(df, short_win=1, long_win=20), 2)

    cmf20 = _last_finite(qind.cmf(df, 20), 4) if (n >= 20 and float(df["volume"].iloc[-1]) > 0.0) else None
    donchian_upper = _last_finite(qind.donchian_channel(df, 20)["upper"], 4) if n >= 21 else None

    squeeze_released = False
    if n >= 21:
        sq = qind.ttm_squeeze(df, bb_len=20, bb_mult=2.0, kc_len=20, kc_mult=1.5)
        squeeze_released = bool(sq["squeeze_release"].iloc[-1])

    breakout_triggered = bool(
        donchian_upper is not None
        and price is not None
        and price > donchian_upper
    )

    regime = _classify_regime_from_frame(df, market=market, benchmark_symbol=None)

    # Objective deterministic strategy rule matches (ZERO subjective scores)
    strategy_signals: List[Dict[str, Any]] = []
    if (
        price is not None
        and ema20 is not None
        and ema50 is not None
        and price > ema20 > ema50
        and adx14 is not None
        and adx14 >= 20.0
    ):
        strategy_signals.append(
            {
                "family_id": "trend_following",
                "family_name_zh": "趋势跟踪",
                "direction": "LONG",
                "classification": "RESEARCH_OBSERVE",
                "rule_summary": f"Close > EMA20 > EMA50 且 Wilder ADX14={adx14:.1f} >= 20",
                "bar_date": as_of_date,
            }
        )

    if (
        ret_5d_pct is not None
        and ret_5d_pct >= 2.0
        and vol_ratio is not None
        and vol_ratio >= 1.15
        and rsi14 is not None
        and rsi14 <= 78.0
    ):
        strategy_signals.append(
            {
                "family_id": "short_term_momentum",
                "family_name_zh": "短线动量",
                "direction": "LONG",
                "classification": "RESEARCH_OBSERVE",
                "rule_summary": f"5D收益 +{ret_5d_pct:.2f}% · 量比 {vol_ratio:.2f}x · RSI14={rsi14:.1f}",
                "bar_date": as_of_date,
            }
        )

    if (
        rsi14 is not None
        and rsi14 <= 34.0
        and (ema50 is None or (price is not None and price >= ema50 * 0.92))
    ):
        strategy_signals.append(
            {
                "family_id": "mean_reversion",
                "family_name_zh": "均值回归",
                "direction": "LONG",
                "classification": "RESEARCH_OBSERVE",
                "rule_summary": f"Wilder RSI14={rsi14:.1f} <= 34（顺趋势均值回归观察）",
                "bar_date": as_of_date,
            }
        )

    if squeeze_released or (breakout_triggered and (vol_ratio is None or vol_ratio >= 1.15)):
        reason = (
            "TTM 波动率挤压释放"
            if squeeze_released
            else f"收盘突破 20D 唐奇安上轨 ({donchian_upper:.2f})"
        )
        strategy_signals.append(
            {
                "family_id": "volatility_breakout",
                "family_name_zh": "波动率突破",
                "direction": "LONG",
                "classification": "RESEARCH_OBSERVE",
                "rule_summary": reason,
                "bar_date": as_of_date,
            }
        )

    if vol_ratio is not None and vol_ratio >= 1.5 and cmf20 is not None and cmf20 > 0.05:
        strategy_signals.append(
            {
                "family_id": "volume_orderflow",
                "family_name_zh": "量价与订单流",
                "direction": "LONG",
                "classification": "RESEARCH_OBSERVE",
                "rule_summary": f"量比 {vol_ratio:.2f}x 且 CMF20={cmf20:.2f} > 0.05 (BAR_PROXY)",
                "bar_date": as_of_date,
            }
        )

    return {
        "bars_count": n,
        "as_of_date": as_of_date,
        "source_id": source_id,
        "price": price,
        "prev_close": prev_close,
        "change_pct": change_pct,
        "ret_5d_pct": ret_5d_pct,
        "ret_20d_pct": ret_20d_pct,
        "volume_ratio": vol_ratio,
        "rsi14": rsi14,
        "atr_pct": atr_pct,
        "ema20": ema20,
        "ema50": ema50,
        "adx14": adx14,
        "sparkline": sparkline,
        "regime": regime,
        "strategy_signals": strategy_signals,
        "breakout_triggered": breakout_triggered,
        "squeeze_released": squeeze_released,
    }
