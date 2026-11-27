"""Shared strictly-causal indicator & market annualization library (`v4.1`).

Eliminates duplicated and divergent RSI/ATR/MACD/annualization implementations across
backtest, shadow trading, bot runner, scoring, and ML feature builders.

Guarantees:
1. Strict causality: output at index `t` depends exclusively on `0..t`.
2. Flat-price honesty: `gain == 0` and `loss == 0` yields `RSI = 50.0` (never `0.0` or `100.0`).
3. Accurate frequency scaling across daily (`252`/`365`), hourly (`60m`), weekly (`52`), and monthly (`12`).
"""

from __future__ import annotations

from typing import Tuple

import numpy as np
import pandas as pd


def causal_rsi(closes: pd.Series, period: int = 14, method: str = "wilder") -> pd.Series:
    """Compute strictly causal RSI with flat-price `50.0` guard (never `0.0` on zero movement)."""
    p = max(2, int(period or 14))
    s = pd.to_numeric(closes, errors="coerce").astype(float)
    delta = s.diff()
    gain = delta.where(delta > 0.0, 0.0)
    loss = (-delta).where(delta < 0.0, 0.0)

    if method == "sma":
        avg_gain = gain.rolling(window=p, min_periods=p).mean()
        avg_loss = loss.rolling(window=p, min_periods=p).mean()
    else:
        avg_gain = gain.ewm(alpha=1.0 / p, min_periods=p, adjust=False).mean()
        avg_loss = loss.ewm(alpha=1.0 / p, min_periods=p, adjust=False).mean()

    both_zero = (avg_gain <= 1e-12) & (avg_loss <= 1e-12)
    only_loss_zero = (~both_zero) & (avg_loss <= 1e-12)

    with np.errstate(divide="ignore", invalid="ignore"):
        rs = avg_gain / np.where(avg_loss > 1e-12, avg_loss, np.nan)
        rsi = 100.0 - (100.0 / (1.0 + rs))

    rsi = pd.Series(rsi, index=s.index, dtype=float)
    rsi = rsi.mask(only_loss_zero, 100.0)
    rsi = rsi.mask(both_zero & avg_gain.notna(), 50.0)
    rsi.iloc[:p] = np.nan
    return rsi


def causal_atr(df: pd.DataFrame, period: int = 14, method: str = "wilder") -> pd.Series:
    """Compute strictly causal Average True Range (`ATR`)."""
    p = max(2, int(period or 14))
    high = pd.to_numeric(df["high"], errors="coerce").astype(float)
    low = pd.to_numeric(df["low"], errors="coerce").astype(float)
    close = pd.to_numeric(df["close"], errors="coerce").astype(float)
    prev_close = close.shift(1)

    tr = pd.concat(
        [
            (high - low).abs(),
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)

    if method == "sma":
        return tr.rolling(window=p, min_periods=p).mean()
    return tr.ewm(alpha=1.0 / p, min_periods=p, adjust=False).mean()


def causal_macd(
    closes: pd.Series,
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> Tuple[pd.Series, pd.Series, pd.Series]:
    """Return `(dif, dea, hist)` using standard causal EMA recursion."""
    s = pd.to_numeric(closes, errors="coerce").astype(float)
    ema_fast = s.ewm(span=max(2, int(fast)), adjust=False).mean()
    ema_slow = s.ewm(span=max(3, int(slow)), adjust=False).mean()
    dif = ema_fast - ema_slow
    dea = dif.ewm(span=max(2, int(signal)), adjust=False).mean()
    hist = (dif - dea) * 2.0
    return dif, dea, hist


def normalize_market_code(market_or_symbol: str, market_hint: str | None = None) -> str:
    """Normalize arbitrary market tags or ticker strings into `CN | HK | US | CRYPTO`."""
    for candidate in (market_or_symbol, market_hint):
        raw = str(candidate or "").strip()
        if not raw:
            continue
        up = raw.upper()
        low = raw.lower()
        if low in ("crypto", "cex_crypto", "onchain") or up == "CRYPTO":
            return "CRYPTO"
        if low in ("a_share", "cn_equity", "cn") or up == "CN":
            return "CN"
        if low in ("hk_equity", "hk") or up == "HK":
            return "HK"
        if low in ("us_equity", "us") or up == "US":
            return "US"
        if up.endswith((".SH", ".SZ", ".BJ", ".SS")):
            return "CN"
        if up.endswith(".HK"):
            return "HK"
        if up.endswith(("-USDT", "-USDC", "-USD")) and len(up) >= 6:
            return "CRYPTO"
    return "US"


def periods_per_year_for(market_or_symbol: str, interval: str = "1d") -> int:
    """Return accurate annual bar count for `(market, interval)`."""
    mkt = normalize_market_code(market_or_symbol)
    iv = str(interval or "1d").strip().lower()
    if iv in ("1wk", "1w"):
        return 52
    if iv in ("1mo", "1m_bar"):
        return 12
    if iv in ("60m", "1h"):
        if mkt == "CRYPTO":
            return 365 * 24
        if mkt == "CN":
            return 252 * 4
        if mkt == "HK":
            return 252 * 6
        return 252 * 7
    if iv in ("30m",):
        return periods_per_year_for(mkt, "60m") * 2
    if iv in ("15m",):
        return periods_per_year_for(mkt, "60m") * 4
    return 365 if mkt == "CRYPTO" else 252


def risk_free_rate_for(market_or_symbol: str) -> float:
    """Return realistic annualized risk-free benchmark rate by market currency."""
    mkt = normalize_market_code(market_or_symbol)
    if mkt == "CN":
        return 0.018
    if mkt == "HK":
        return 0.035
    if mkt == "CRYPTO":
        return 0.04
    return 0.04
