"""Multi-Horizon Sector & Theme Rotation + Market Breadth Engine (`v4.6.0` · I05).

Measures multi-horizon (`1d` / `5d` / `20d` / `60d`) strength across versioned thematic
baskets and broad US sectors with strict quantitative honesty:
1. Relative Strength (`RS`) is explicitly computed against the market benchmark (`SPY`)
   over the exact same trading-day horizon — never mislabeling raw return as RS.
2. Separates equal-weight return from leader-weighted return so investors immediately see
   whether a move is broad-based ("板块普涨") or carried by 1–3 mega-caps ("少数龙头拉动").
3. Computes advancing/declining/flat/missing breadth counts and top-3 contribution share.
4. Coverage Guard (`A56`): if valid constituent coverage is below 60% (or fewer than 3 valid
   symbols), the theme is marked `eligible_for_ranking=False`, `quality_status="DEGRADED"`,
   and excluded from Top-Ranked winners so missing data NEVER fakes #1!
"""

from __future__ import annotations

import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from data_gateway.gateway import gateway
from intelligence.themes import (
    STANDARD_US_SECTORS,
    THEME_VERSION,
    VERSIONED_THEMES,
    compute_theme_overlap_warnings,
)

logger = logging.getLogger(__name__)

HORIZON_TRADING_DAYS: Dict[str, int] = {
    "1d": 1,
    "5d": 5,
    "20d": 20,
    "60d": 60,
}

HORIZON_LABEL_ZH: Dict[str, str] = {
    "1d": "近 1 个交易日",
    "5d": "近 1 周（5 个交易日）",
    "20d": "近 1 个月（20 个交易日）",
    "60d": "近 1 季度（60 个交易日）",
}

MIN_COVERAGE_RATIO = 0.60
MIN_VALID_CONSTITUENTS = 3

# Short TTL in-memory cache to keep repeated UI tab switches snappy
_ROTATION_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_CACHE_TTL_SECONDS = 180.0


def compute_horizon_return_pct(closes: Sequence[float], trading_days: int) -> Optional[float]:
    """Compute exact percentage return over the trailing `trading_days` valid closes."""
    valid = [float(x) for x in closes if x is not None and float(x) > 0]
    if len(valid) < trading_days + 1:
        return None
    end_p = valid[-1]
    start_p = valid[-(trading_days + 1)]
    if start_p <= 0:
        return None
    return round(((end_p / start_p) - 1.0) * 100.0, 2)


def _describe_breadth_pattern(
    adv: int,
    dec: int,
    valid: int,
    eq_ret: Optional[float],
    top3_share_pct: Optional[float],
) -> Tuple[str, str]:
    """Return `(pattern_code, plain_zh)` distinguishing broad rally vs few-leader pull."""
    if valid == 0 or eq_ret is None:
        return "INSUFFICIENT", "样本不足，暂无法判断"
    adv_ratio = adv / valid
    if adv_ratio >= 0.70 and eq_ret > 0.3:
        if top3_share_pct is not None and top3_share_pct >= 75.0:
            return "LEADER_LED_UP", "多数上涨，但主要由前 3 只龙头拉动"
        return "BROAD_RALLY", "板块普涨（多数成分股同步走强）"
    if adv_ratio >= 0.45 and eq_ret > 0.3:
        if top3_share_pct is not None and top3_share_pct >= 65.0:
            return "FEW_LEADERS", "少数龙头拉动（其余成分股跟涨有限）"
        return "MIXED_POSITIVE", "偏强分化（涨多跌少）"
    if (dec / valid) >= 0.70 and eq_ret < -0.3:
        return "BROAD_PULLBACK", "板块普跌（多数成分股同步回调）"
    if eq_ret < -0.3:
        return "MIXED_NEGATIVE", "偏弱回调（跌多涨少）"
    return "CONSOLIDATING", "横盘震荡（涨跌互现）"


def compute_theme_rotation_from_series(
    price_series_by_symbol: Mapping[str, Sequence[float]],
    *,
    horizon: str = "5d",
    benchmark_symbol: str = "SPY",
    themes: Optional[Mapping[str, Dict[str, Any]]] = None,
    include_sectors: bool = True,
    watchlist_symbols: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Pure, deterministic rotation & breadth engine operating on close price series."""
    h_key = horizon if horizon in HORIZON_TRADING_DAYS else "5d"
    days = HORIZON_TRADING_DAYS[h_key]
    theme_map = themes or VERSIONED_THEMES

    bench_ret = compute_horizon_return_pct(price_series_by_symbol.get(benchmark_symbol, ()), days)

    theme_rows: List[Dict[str, Any]] = []
    for theme_id, meta in theme_map.items():
        constituents = meta.get("constituents") or []
        total = len(constituents)
        member_results: List[Dict[str, Any]] = []
        adv = dec = flat = missing = 0

        for c in constituents:
            sym = str(c["symbol"]).upper()
            ret = compute_horizon_return_pct(price_series_by_symbol.get(sym, ()), days)
            if ret is None:
                missing += 1
            else:
                if ret > 0.15:
                    adv += 1
                elif ret < -0.15:
                    dec += 1
                else:
                    flat += 1
            member_results.append(
                {
                    "symbol": sym,
                    "name_zh": c.get("name_zh") or sym,
                    "role_zh": c.get("role_zh") or "",
                    "market": c.get("market") or "US",
                    "weight_hint": float(c.get("weight_hint") or 1.0),
                    "return_pct": ret,
                    "available": ret is not None,
                }
            )

        valid_members = [m for m in member_results if m["available"] and m["return_pct"] is not None]
        valid_count = len(valid_members)
        coverage_ratio = round(valid_count / total, 3) if total > 0 else 0.0
        eligible = valid_count >= min(MIN_VALID_CONSTITUENTS, total) and coverage_ratio >= MIN_COVERAGE_RATIO

        if valid_count > 0:
            eq_ret = round(sum(float(m["return_pct"]) for m in valid_members) / valid_count, 2)
            w_sum = sum(float(m["weight_hint"]) for m in valid_members)
            w_ret = (
                round(
                    sum(float(m["return_pct"]) * float(m["weight_hint"]) for m in valid_members) / w_sum,
                    2,
                )
                if w_sum > 0
                else eq_ret
            )
            rs_vs_bench = round(eq_ret - bench_ret, 2) if bench_ret is not None else None
            # Compute Top-3 contribution share on positive (or dominant-direction) moves
            if eq_ret >= 0:
                sorted_m = sorted(valid_members, key=lambda x: float(x["return_pct"]), reverse=True)
                pos_total = sum(max(0.0, float(x["return_pct"])) for x in valid_members)
                top3_pos = sum(max(0.0, float(x["return_pct"])) for x in sorted_m[:3])
                top3_share = round(100.0 * top3_pos / pos_total, 1) if pos_total > 1e-6 else None
            else:
                sorted_m = sorted(valid_members, key=lambda x: float(x["return_pct"]))
                neg_total = sum(abs(min(0.0, float(x["return_pct"]))) for x in valid_members)
                top3_neg = sum(abs(min(0.0, float(x["return_pct"]))) for x in sorted_m[:3])
                top3_share = round(100.0 * top3_neg / neg_total, 1) if neg_total > 1e-6 else None

            leaders = sorted(valid_members, key=lambda x: float(x["return_pct"]), reverse=True)[:3]
            laggards = sorted(valid_members, key=lambda x: float(x["return_pct"]))[:2]
        else:
            eq_ret = None
            w_ret = None
            rs_vs_bench = None
            top3_share = None
            leaders = []
            laggards = []

        pattern_code, pattern_zh = _describe_breadth_pattern(adv, dec, valid_count, eq_ret, top3_share)
        adv_ratio_pct = round(100.0 * adv / valid_count, 1) if valid_count > 0 else None

        if not eligible:
            quality_status = "UNAVAILABLE" if valid_count == 0 else "DEGRADED"
            plain_summary = (
                f"样本不足（仅取到 {valid_count}/{total} 只成分股行情），暂不参与强弱排名，避免误导。"
            )
        else:
            quality_status = "OK" if missing == 0 else "PARTIAL"
            rs_txt = (
                f"跑赢大盘 {rs_vs_bench:+.2f}%"
                if (rs_vs_bench is not None and rs_vs_bench >= 0)
                else f"跑输大盘 {rs_vs_bench:+.2f}%"
                if rs_vs_bench is not None
                else "大盘基准暂缺"
            )
            plain_summary = f"{HORIZON_LABEL_ZH[h_key]}平均 {eq_ret:+.2f}%（{rs_txt}），{adv} 涨 / {dec} 跌，属于「{pattern_zh}」。"

        theme_rows.append(
            {
                "theme_id": theme_id,
                "name_zh": meta["name_zh"],
                "short_name_zh": meta.get("short_name_zh") or meta["name_zh"],
                "version": meta.get("version") or THEME_VERSION,
                "plain_desc_zh": meta.get("plain_desc_zh") or "",
                "horizon": h_key,
                "equal_weight_return_pct": eq_ret,
                "weighted_return_pct": w_ret,
                "relative_strength_pct": rs_vs_bench,
                "benchmark_symbol": benchmark_symbol,
                "benchmark_return_pct": bench_ret,
                "breadth": {
                    "advancing": adv,
                    "declining": dec,
                    "flat": flat,
                    "missing": missing,
                    "valid": valid_count,
                    "total": total,
                    "advancing_ratio_pct": adv_ratio_pct,
                },
                "top3_contribution_pct": top3_share,
                "breadth_pattern": pattern_code,
                "breadth_pattern_zh": pattern_zh,
                "coverage_ratio": coverage_ratio,
                "eligible_for_ranking": eligible,
                "quality_status": quality_status,
                "plain_summary_zh": plain_summary,
                "leaders": [
                    {"symbol": x["symbol"], "name_zh": x["name_zh"], "return_pct": x["return_pct"]}
                    for x in leaders
                ],
                "laggards": [
                    {"symbol": x["symbol"], "name_zh": x["name_zh"], "return_pct": x["return_pct"]}
                    for x in laggards
                ],
                "constituents": member_results,
            }
        )

    # Sort eligible themes first by RS (fallback equal-weight return); ineligible themes ALWAYS last!
    theme_rows.sort(
        key=lambda r: (
            0 if r["eligible_for_ranking"] else 1,
            -(r["relative_strength_pct"] if r["relative_strength_pct"] is not None else (r["equal_weight_return_pct"] if r["equal_weight_return_pct"] is not None else -9999.0)),
        )
    )
    rank_idx = 0
    for row in theme_rows:
        if row["eligible_for_ranking"]:
            rank_idx += 1
            row["rank"] = rank_idx
        else:
            row["rank"] = None

    sector_rows: List[Dict[str, Any]] = []
    if include_sectors:
        for s_meta in STANDARD_US_SECTORS:
            sym = s_meta["symbol"]
            ret = compute_horizon_return_pct(price_series_by_symbol.get(sym, ()), days)
            rs = round(ret - bench_ret, 2) if (ret is not None and bench_ret is not None) else None
            sector_rows.append(
                {
                    "symbol": sym,
                    "name_zh": s_meta["name_zh"],
                    "short_name_zh": s_meta["short_name_zh"],
                    "return_pct": ret,
                    "relative_strength_pct": rs,
                    "available": ret is not None,
                }
            )
        sector_rows.sort(
            key=lambda x: (0 if x["available"] else 1, -(x["return_pct"] if x["return_pct"] is not None else -9999.0))
        )

    eligible_themes = [r for r in theme_rows if r["eligible_for_ranking"]]
    top_theme = eligible_themes[0] if eligible_themes else None
    bottom_theme = eligible_themes[-1] if len(eligible_themes) >= 2 else None

    if top_theme is not None:
        lead_takeaway = (
            f"{HORIZON_LABEL_ZH[h_key]}最强主线是「{top_theme['name_zh']}」"
            f"（平均 {top_theme['equal_weight_return_pct']:+.2f}%，{top_theme['breadth_pattern_zh']}）"
        )
        if bottom_theme is not None:
            lead_takeaway += (
                f"；相对偏弱的是「{bottom_theme['name_zh']}」"
                f"（平均 {bottom_theme['equal_weight_return_pct']:+.2f}%）。"
            )
        else:
            lead_takeaway += "。"
    else:
        lead_takeaway = "当前主线行情样本暂不足，系统未强行排名，请稍后刷新查看。"

    overlap_warnings = compute_theme_overlap_warnings(watchlist_symbols or ())

    return {
        "as_of": datetime.now(timezone.utc).isoformat(),
        "theme_version": THEME_VERSION,
        "horizon": h_key,
        "horizon_label_zh": HORIZON_LABEL_ZH[h_key],
        "benchmark_symbol": benchmark_symbol,
        "benchmark_return_pct": bench_ret,
        "plain_takeaway_zh": lead_takeaway,
        "honesty_note_zh": (
            "所有强弱排名均扣除大盘基准（SPY）同周期涨跌幅；成分股缺失超过 40% 的主题会自动标为“样本不足，暂不排名”。"
        ),
        "themes": theme_rows,
        "sectors": sector_rows,
        "overlap_warnings": overlap_warnings,
    }


def _fetch_close_series(symbol: str, period: str = "6mo") -> Tuple[str, List[float]]:
    try:
        bars = gateway.get_historical_bars(symbol, period=period, interval="1d") or []
        closes = [
            float(b["close"])
            for b in bars
            if isinstance(b, dict) and b.get("close") is not None and float(b["close"]) > 0
        ]
        return symbol, closes
    except Exception as exc:  # noqa: BLE001
        logger.debug("Rotation series fetch failed for %s: %s", symbol, type(exc).__name__)
        return symbol, []


def get_theme_rotation(
    *,
    horizon: str = "5d",
    include_sectors: bool = True,
    watchlist_symbols: Optional[Sequence[str]] = None,
    refresh: bool = False,
) -> Dict[str, Any]:
    """Fetch live historical bars via `gateway` and compute multi-horizon theme & sector rotation."""
    h_key = horizon if horizon in HORIZON_TRADING_DAYS else "5d"
    cache_key = f"theme_rotation:{h_key}:{int(bool(include_sectors))}:{','.join(sorted(watchlist_symbols or ()))}"
    now = time.monotonic()
    stale_snapshot: Optional[Dict[str, Any]] = None
    if cache_key in _ROTATION_CACHE:
        ts, cached = _ROTATION_CACHE[cache_key]
        stale_snapshot = cached
        if not refresh and (now - ts < 600.0):
            return cached
    if not refresh:
        shared = gateway.cache.get(cache_key)
        if isinstance(shared, dict):
            _ROTATION_CACHE[cache_key] = (now, shared)
            return shared

    all_symbols = {"SPY"}
    for t in VERSIONED_THEMES.values():
        for c in t["constituents"]:
            all_symbols.add(str(c["symbol"]).upper())
    if include_sectors:
        for s in STANDARD_US_SECTORS:
            all_symbols.add(s["symbol"])

    period = "6mo" if h_key == "60d" else "3mo"
    series_map: Dict[str, List[float]] = {}
    with ThreadPoolExecutor(max_workers=12) as pool:
        for sym, closes in pool.map(lambda s: _fetch_close_series(s, period=period), sorted(all_symbols)):
            series_map[sym] = closes

    result = compute_theme_rotation_from_series(
        series_map,
        horizon=h_key,
        benchmark_symbol="SPY",
        include_sectors=include_sectors,
        watchlist_symbols=watchlist_symbols,
    )
    has_valid_theme = any(bool(t.get("eligible_for_ranking")) for t in result.get("themes", []))
    if not has_valid_theme and stale_snapshot is not None:
        return stale_snapshot

    _ROTATION_CACHE[cache_key] = (now, result)
    gateway.cache.set(cache_key, result, ttl_seconds=600)
    return result
