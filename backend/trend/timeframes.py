"""Per-timeframe deterministic analysis for the unified stock page (V2.0 ST-02).

Rules:
- Only closed bars are used (`closed_only=True`); the last bar time is disclosed.
- Every dimension is computed from the same OHLCV series with the single indicator source
  (`quant_core.indicators`); no default values when data is insufficient.
- Unsupported market/timeframe combinations (HK/A-share 4h) return `available=false`
  with a human reason instead of a fake series.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from data_gateway.bar_contract import audit_bars
from data_gateway.gateway import gateway
from data_gateway.symbols import resolve_symbol_identity
from quant_core.indicators import atr, ema, rsi

# (interval, label, default period, minimum closed bars for EMA60 + RSI warmup)
TIMEFRAME_SPECS: tuple[tuple[str, str, str, int], ...] = (
    ("1d", "日线", "1y", 60),
    ("4h", "4 小时", "6mo", 60),
    ("1h", "1 小时", "3mo", 60),
)

_UNAVAILABLE_BY_MARKET = {
    ("hk_equity", "4h"): "港股午间休市让 240 分钟桶无法与小时线对齐，4 小时周期不提供；请使用午盘/日线判断结构。",
    ("a_share", "4h"): "A 股每日连续交易 4 小时，4 小时线等价于当日一根日线，不单独提供 4h 分析。",
}


def _finite(value: Any) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if np.isfinite(out) else None


def _unavailable(interval: str, label: str, reason: str, *, bars_count: int = 0) -> Dict[str, Any]:
    return {
        "interval": interval,
        "label_zh": label,
        "available": False,
        "reason_zh": reason,
        "bars_count": int(bars_count),
        "last_closed_at": None,
        "close": None,
        "trend": {},
        "momentum": {},
        "volatility": {},
        "structure": {},
        "quality": "UNAVAILABLE",
    }


def _last_bar_time(bar: Dict[str, Any]) -> Optional[str]:
    for key in ("date", "time", "datetime", "timestamp"):
        value = bar.get(key)
        if value is None:
            continue
        text = str(value).strip()
        if text:
            return text
    return None


def _structure(highs: Sequence[float], lows: Sequence[float]) -> Dict[str, Any]:
    """Compare last 10 bars with the preceding 10: higher highs / higher lows, or not."""
    if len(highs) < 20 or len(lows) < 20:
        return {"state": "UNKNOWN", "label_zh": "样本不足", "higher_highs": None, "higher_lows": None}
    recent_high = max(highs[-10:])
    prior_high = max(highs[-20:-10])
    recent_low = min(lows[-10:])
    prior_low = min(lows[-20:-10])
    higher_highs = recent_high > prior_high
    higher_lows = recent_low > prior_low
    if higher_highs and higher_lows:
        state, label = "UPTREND", "高低点同步抬高"
    elif not higher_highs and not higher_lows:
        state, label = "DOWNTREND", "高低点同步下移"
    elif higher_highs and not higher_lows:
        state, label = "EXPANDING", "高点抬高、低点下移（扩张）"
    else:
        state, label = "CONTRACTING", "高点下移、低点抬高（收敛）"
    return {
        "state": state,
        "label_zh": label,
        "higher_highs": higher_highs,
        "higher_lows": higher_lows,
    }


def analyze_timeframe(
    canonical: str,
    market: str,
    interval: str,
    label: str,
    period: str,
    min_bars: int,
) -> Dict[str, Any]:
    reason = _UNAVAILABLE_BY_MARKET.get((market, interval))
    if reason:
        return _unavailable(interval, label, reason)

    try:
        bars = gateway.get_historical_bars(
            canonical,
            period=period,
            interval=interval,
            closed_only=True,
        )
    except Exception as exc:  # provider/contract rejection -> explicit unavailable
        return _unavailable(interval, label, f"行情未取得：{exc}")

    rows = list(bars or [])
    if len(rows) < min_bars:
        return _unavailable(
            interval,
            label,
            f"已闭合 K 线只有 {len(rows)} 根，少于计算所需的 {min_bars} 根；样本不足不生成结论。",
            bars_count=len(rows),
        )

    audit = audit_bars(rows, interval=interval, symbol=canonical, market=market)
    if not audit.get("ok"):
        issues = audit.get("issues") or []
        detail = str((issues[0] or {}).get("detail") if issues else "行情契约未通过")
        return _unavailable(interval, label, f"行情契约未通过：{detail}", bars_count=len(rows))

    df = pd.DataFrame(
        [
            {
                "open": _finite(b.get("open")),
                "high": _finite(b.get("high")),
                "low": _finite(b.get("low")),
                "close": _finite(b.get("close")),
                "volume": _finite(b.get("volume")),
            }
            for b in rows
        ]
    ).dropna(subset=["open", "high", "low", "close"])
    if len(df) < min_bars:
        return _unavailable(
            interval,
            label,
            f"有效 OHLC 只有 {len(df)} 根，少于计算所需的 {min_bars} 根；样本不足不生成结论。",
            bars_count=len(df),
        )

    close = df["close"]
    last_close = _finite(close.iloc[-1])
    ema20 = _finite(ema(close, 20).iloc[-1])
    ema60 = _finite(ema(close, 60).iloc[-1])
    rsi14 = _finite(rsi(close, 14).iloc[-1])
    atr14 = _finite(atr(df, 14).iloc[-1])
    roc10 = None
    if len(close) > 10 and float(close.iloc[-11]) != 0:
        roc10 = _finite((float(close.iloc[-1]) / float(close.iloc[-11]) - 1.0) * 100.0)

    if last_close is None or ema20 is None or ema60 is None:
        return _unavailable(interval, label, "指标预热不足，无法生成趋势结论。", bars_count=len(df))

    if last_close > ema20 > ema60:
        trend_state, trend_label = "BULL", "多头排列"
    elif last_close < ema20 < ema60:
        trend_state, trend_label = "BEAR", "空头排列"
    else:
        trend_state, trend_label = "RANGE", "均线纠缠"

    if rsi14 is None:
        momentum_state, momentum_label = "UNKNOWN", "动量未就绪"
    elif rsi14 >= 55:
        momentum_state, momentum_label = "BULL", "动量偏强"
    elif rsi14 <= 45:
        momentum_state, momentum_label = "BEAR", "动量偏弱"
    else:
        momentum_state, momentum_label = "NEUTRAL", "动量中性"

    atr_pct = _finite((atr14 / last_close) * 100.0) if atr14 is not None and last_close else None

    last_bar = rows[-1]
    return {
        "interval": interval,
        "label_zh": label,
        "available": True,
        "reason_zh": None,
        "bars_count": int(len(df)),
        "last_closed_at": _last_bar_time(last_bar),
        "close": round(last_close, 6),
        "trend": {
            "state": trend_state,
            "label_zh": trend_label,
            "ema20": round(ema20, 6),
            "ema60": round(ema60, 6),
        },
        "momentum": {
            "state": momentum_state,
            "label_zh": momentum_label,
            "rsi14": round(rsi14, 4) if rsi14 is not None else None,
            "roc10_pct": round(roc10, 4) if roc10 is not None else None,
        },
        "volatility": {
            "state": "MEASURED" if atr_pct is not None else "UNKNOWN",
            "label_zh": f"ATR14 {atr_pct:.2f}%" if atr_pct is not None else "波动未就绪",
            "atr14": round(atr14, 6) if atr14 is not None else None,
            "atr14_pct": round(atr_pct, 4) if atr_pct is not None else None,
        },
        "structure": _structure(
            [float(v) for v in df["high"].tolist()],
            [float(v) for v in df["low"].tolist()],
        ),
        "quality": "OK",
    }


def analyze_symbol_timeframes(
    symbol: str,
    intervals: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    ident = resolve_symbol_identity(symbol)
    canonical = str(ident["canonical"])
    market = str(ident["market"])
    requested = {str(iv).strip().lower() for iv in (intervals or []) if str(iv).strip()}
    specs = [spec for spec in TIMEFRAME_SPECS if not requested or spec[0] in requested]
    if not specs:
        specs = list(TIMEFRAME_SPECS)
    def _run(spec: Tuple[str, str, str, int]) -> Dict[str, Any]:
        interval, label, period, min_bars = spec
        try:
            return analyze_timeframe(canonical, market, interval, label, period, min_bars)
        except Exception as exc:  # one bad timeframe must not break the others
            return _unavailable(interval, label, f"该周期分析失败：{exc}")

    if len(specs) > 1:
        with ThreadPoolExecutor(max_workers=len(specs)) as pool:
            timeframes: List[Dict[str, Any]] = list(pool.map(_run, specs))
    else:
        timeframes = [_run(spec) for spec in specs]
    return {
        "symbol": symbol.strip().upper(),
        "canonical_symbol": canonical,
        "name": ident.get("name"),
        "market": market,
        "currency": ident.get("currency"),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "timeframes": timeframes,
        "note_zh": (
            "只使用已闭合 K 线；每个周期独立计算趋势/动量/波动/结构。"
            "日线判断环境、4 小时判断结构、1 小时判断触发只是研究模板，不是硬编码交易规则。"
        ),
    }
