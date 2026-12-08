"""市场标识、年化因子与无风险利率的唯一真源（quant_core v1.0.0）。

这些口径必须全平台一致：同一份 Sharpe / 年化收益 / 回撤，不能因为调用方不同
而换一套 `periods_per_year`。新增市场或周期时只改这里。
"""

from __future__ import annotations

MARKETS: tuple[str, ...] = ("CN", "HK", "US", "CRYPTO")


def normalize_market_code(market_or_symbol: str, market_hint: str | None = None) -> str:
    """把任意市场标签或代码规范成 `CN | HK | US | CRYPTO`。"""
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


#: 各市场常规交易时段小时数（用于把 1h bar 折算成年化 bar 数）
SESSION_HOURS: dict[str, float] = {"US": 6.5, "HK": 5.5, "CN": 4.0, "CRYPTO": 24.0}
TRADING_DAYS: dict[str, int] = {"US": 252, "HK": 252, "CN": 242, "CRYPTO": 365}


def periods_per_year_for(market_or_symbol: str, interval: str = "1d") -> int:
    """Return the annualized bar count for `(market, interval)`.

    Hourly counts use real session hours (US 6.5h ≈ 7 bars/day, HK 5.5h ≈ 6, CN 4h ≈ 4)
    instead of a flat multiplier, so Sharpe/Sortino annualization is comparable
    across markets. Intraday crypto trades 24/7.
    """
    mkt = normalize_market_code(market_or_symbol)
    iv = str(interval or "1d").strip().lower()
    if iv in ("1wk", "1w"):
        return 52
    if iv in ("1mo", "1m_bar"):
        return 12
    days = TRADING_DAYS.get(mkt, 252)
    if iv in ("60m", "1h"):
        if mkt == "CRYPTO":
            return 365 * 24
        return int(round(days * SESSION_HOURS[mkt]))
    if iv in ("240m", "4h"):
        hourly = periods_per_year_for(mkt, "60m")
        return max(12, int(round(hourly / 4)))
    if iv in ("30m",):
        return periods_per_year_for(mkt, "60m") * 2
    if iv in ("15m",):
        return periods_per_year_for(mkt, "60m") * 4
    if iv in ("5m",):
        return periods_per_year_for(mkt, "60m") * 12
    return 365 if mkt == "CRYPTO" else days


def risk_free_rate_for(market_or_symbol: str) -> float:
    """年化无风险利率（按计价货币）：CN 1.8%，HK 3.5%，US/CRYPTO 4.0%。"""
    mkt = normalize_market_code(market_or_symbol)
    if mkt == "CN":
        return 0.018
    if mkt == "HK":
        return 0.035
    return 0.04


__all__ = [
    "MARKETS",
    "SESSION_HOURS",
    "TRADING_DAYS",
    "normalize_market_code",
    "periods_per_year_for",
    "risk_free_rate_for",
]
