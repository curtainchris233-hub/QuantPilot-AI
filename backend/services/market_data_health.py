"""全局行情新鲜度：我们手里的行情停在哪一天，比"应到日期"落后多少。

为什么需要它：单条行情响应会标 is_stale，但运维/设置页看不到"全市场是否过期"。
审计里出现过"行情已过期 26 小时却没人知道"的情况，本模块把这件事变成一个
可查询、可测试的对象，并接入系统健康面板的 data_feeds 子系统。

约定：
- 每个市场取 1–2 个基准标的（SPY/2800.HK/000300.SH/BTC-USDT 等），
  用 `data_gateway.freshness.assess_bar_freshness` 与交易所日历比较；
- 只读数据库，不联网、不触发拉取；
- 没有数据就是 MISSING，不把"没抓到"写成"新鲜"。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from data_gateway.freshness import assess_bar_freshness

#: 每个市场的体检基准（都是该市场最有代表性的宽基/龙头）。
BENCHMARKS: Dict[str, tuple[str, ...]] = {
    "us_equity": ("SPY", "NVDA"),
    "hk_equity": ("2800.HK", "0700.HK"),
    "a_share": ("000300.SH", "600519.SH"),
    "crypto": ("BTC-USDT",),
}
BENCHMARK_SYMBOLS: tuple[str, ...] = tuple(
    symbol for symbols in BENCHMARKS.values() for symbol in symbols
)
MARKET_LABEL_ZH: Dict[str, str] = {
    "us_equity": "美股",
    "hk_equity": "港股",
    "a_share": "A股",
    "crypto": "加密",
}


def summarize_market_data_health(
    bars_by_symbol: Dict[str, Sequence[Dict[str, Any]]],
    *,
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """把"每个基准标的最新几根日线"汇总成逐市场新鲜度。纯函数，便于测试。"""
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    now = now.astimezone(timezone.utc)

    markets: Dict[str, Any] = {}
    stale_markets: List[str] = []
    missing_markets: List[str] = []
    for market, symbols in BENCHMARKS.items():
        entries: List[Dict[str, Any]] = []
        stale = False
        missing = False
        for symbol in symbols:
            bars = list(bars_by_symbol.get(symbol) or [])
            verdict = assess_bar_freshness(bars, market=market, interval="1d", now_utc=now)
            if not bars:
                missing = True
            if verdict.get("is_stale"):
                stale = True
            last = bars[-1] if bars else {}
            entries.append(
                {
                    "symbol": symbol,
                    "is_stale": bool(verdict.get("is_stale")),
                    "expected_latest": verdict.get("expected_latest"),
                    "actual_latest": verdict.get("actual_latest"),
                    "lag_seconds": verdict.get("lag_seconds"),
                    "missed_bars": verdict.get("missed_bars"),
                    "reason": verdict.get("reason"),
                    "reason_zh": verdict.get("reason_zh"),
                    "source": last.get("source"),
                    "updated_at": last.get("updated_at"),
                }
            )
        # 没有数据是"缺失"，不能因为 assess 把它算成 stale 就当成"落后"：
        # 落后意味着"我们有旧数据"，缺失意味着"根本没有"，处置方式不同。
        status = "MISSING" if missing else ("STALE" if stale else "OK")
        if status == "STALE":
            stale_markets.append(market)
        elif status == "MISSING":
            missing_markets.append(market)
        markets[market] = {
            "market": market,
            "label_zh": MARKET_LABEL_ZH.get(market, market),
            "status": status,
            "symbols": entries,
        }

    return {
        "ok": not stale_markets and not missing_markets,
        "markets": markets,
        "stale_markets": stale_markets,
        "missing_markets": missing_markets,
        "benchmarks": list(BENCHMARK_SYMBOLS),
        "checked_at": now.isoformat(),
    }


def load_market_data_health(db: Any = None, *, now_utc: Optional[datetime] = None) -> Dict[str, Any]:
    """从数据库读取基准标的最新日线并汇总；`db` 为空时自建会话。"""
    import database
    from models.market import HistoricalBar

    owns_session = db is None
    session = db or database.SessionLocal()
    try:
        bars_by_symbol: Dict[str, List[Dict[str, Any]]] = {}
        for symbol in BENCHMARK_SYMBOLS:
            rows = (
                session.query(HistoricalBar)
                .filter(HistoricalBar.symbol == symbol, HistoricalBar.interval == "1d")
                .order_by(HistoricalBar.date.desc())
                .limit(10)
                .all()
            )
            bars_by_symbol[symbol] = [
                {
                    "date": row.date,
                    "open": row.open,
                    "high": row.high,
                    "low": row.low,
                    "close": row.close,
                    "volume": row.volume,
                    "source": getattr(row, "source", None),
                    "updated_at": (
                        row.updated_at.isoformat() if getattr(row, "updated_at", None) else None
                    ),
                }
                for row in reversed(rows)
            ]
        return summarize_market_data_health(bars_by_symbol, now_utc=now_utc)
    finally:
        if owns_session:
            session.close()


def describe_staleness(summary: Dict[str, Any]) -> str:
    """一句人话：哪个市场的最新行情落后到哪一天。"""
    parts: List[str] = []
    for market in summary.get("stale_markets") or []:
        entry = (summary.get("markets") or {}).get(market) or {}
        label = entry.get("label_zh") or market
        worst = None
        for item in entry.get("symbols") or []:
            if item.get("is_stale"):
                worst = item
                break
        if worst:
            parts.append(
                f"{label} {worst.get('symbol')} 最新 {worst.get('actual_latest') or '无数据'}，"
                f"应到 {worst.get('expected_latest') or '未知'}"
            )
        else:
            parts.append(f"{label} 行情缺失")
    return "；".join(parts)
