"""Bar-level data contract (W1).

Why this module exists: the product's credibility rests on every consumer (chart, scoring,
backtest, signal) reading the *same* bar facts. Before this, each endpoint trusted whatever
the provider returned; duplicate timestamps, inverted high/low, a daily series labelled 4h,
or a still-forming last bar could each reach the rating engine unnoticed.

`audit_bars` is deliberately pure and dependency-free so the CLI script, the API and the
tests all use one implementation.
"""

from __future__ import annotations

import math
import statistics
from datetime import datetime
from typing import Any, Dict, Iterable, List, Mapping, Optional

#: Expected spacing in minutes for each supported interval.
EXPECTED_INTERVAL_MINUTES = {
    "1m": 1,
    "5m": 5,
    "15m": 15,
    "30m": 30,
    "1h": 60,
    "4h": 240,
    "1d": 1440,
    "1wk": 10080,
}

#: A gap larger than this many expected intervals is reported as a coverage hole.
#: A series shorter than this cannot honestly support a period claim.
MIN_BARS_FOR_PERIOD = 20

COVERAGE_GAP_FACTOR = {"1d": 10, "1wk": 4}
DEFAULT_COVERAGE_GAP_FACTOR = 6

#: Daily series legitimately skip weekends/holidays, so their spacing tolerance is looser.
SPACING_TOLERANCE = {"1d": (0.9, 5.0), "1wk": (0.9, 2.0)}


def _to_float(value: Any) -> Optional[float]:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def _parse_ts(raw: Any) -> Optional[datetime]:
    if raw in (None, ""):
        return None
    if isinstance(raw, (int, float)):
        try:
            return datetime.utcfromtimestamp(float(raw))
        except (OverflowError, OSError, ValueError):
            return None
    text = str(raw).strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M", "%Y%m%d"):
            try:
                return datetime.strptime(text, fmt)
            except ValueError:
                continue
        return None
    return parsed.replace(tzinfo=None) if parsed.tzinfo is not None else parsed


def _canonical_audit_interval(interval: str) -> str:
    raw = str(interval or "1d").strip()
    if raw in ("1M", "1MO", "1Mo", "1mo"):
        return "1mo"
    low = raw.lower()
    if low == "60m":
        return "1h"
    if low == "240m":
        return "4h"
    if low in ("1w", "1wk"):
        return "1wk"
    return low


def audit_bars(
    bars: Optional[Iterable[Mapping[str, Any]]],
    *,
    interval: str,
    symbol: str = "",
    market: str = "",
    require_closed_flag: Optional[bool] = None,
) -> Dict[str, Any]:
    """Return `{ok, issues, stats}` for one bar series.

    `ok` is False when any issue has severity `error`; warnings never fail the audit.
    """
    interval = _canonical_audit_interval(interval)
    rows: List[Mapping[str, Any]] = list(bars or [])
    issues: List[Dict[str, str]] = []

    def add(code: str, severity: str, detail: str) -> None:
        issues.append({"code": code, "severity": severity, "detail": detail})

    stats: Dict[str, Any] = {
        "symbol": symbol,
        "market": market,
        "interval": interval,
        "bars": len(rows),
        "first": None,
        "last": None,
        "gaps": 0,
        "duplicates": 0,
        "unclosed_bars": 0,
        "median_spacing_minutes": None,
    }

    if not rows:
        add("EMPTY", "error", "没有任何 K 线：不能把空数据当成可用数据。")
        return {"ok": False, "issues": issues, "stats": stats}

    timestamps: List[datetime] = []
    previous_close: Optional[float] = None
    for index, bar in enumerate(rows):
        label = str(bar.get("date") or bar.get("time") or bar.get("label") or index)

        o, h, l, c = (_to_float(bar.get(k)) for k in ("open", "high", "low", "close"))
        if None in (o, h, l, c):
            add("MISSING_FIELD", "error", f"{label}: OHLC 字段缺失或不是有限数值。")
            continue
        if min(o, h, l, c) <= 0:
            add("NON_POSITIVE_PRICE", "error", f"{label}: 存在非正价格 {[o, h, l, c]}。")
        if not (l <= min(o, c) and max(o, c) <= h):
            add("OHLC_INVALID", "error", f"{label}: 价格关系不成立 low={l} open={o} close={c} high={h}。")
        volume = _to_float(bar.get("volume"))
        if volume is not None and volume < 0:
            add("NEGATIVE_VOLUME", "error", f"{label}: 成交量为负 {volume}。")

        ts = _parse_ts(bar.get("date") or bar.get("time"))
        if ts is None:
            add("TIME_UNPARSEABLE", "error", f"{label}: 时间无法解析。")
        else:
            timestamps.append(ts)

        closed = bar.get("is_closed")
        if closed is None:
            closed = bar.get("closed")
        if closed is None:
            stats["missing_closed_flags"] = int(stats.get("missing_closed_flags") or 0) + 1
        elif closed is False:
            stats["unclosed_bars"] += 1

        # A new bar must not silently overwrite the previous close; flag exact duplicates.
        if previous_close is not None and c == previous_close and index > 0:
            stats["identical_closes"] = int(stats.get("identical_closes") or 0) + 1
        previous_close = c

    if timestamps:
        stats["first"] = timestamps[0].isoformat()
        stats["last"] = timestamps[-1].isoformat()
        for prev, cur in zip(timestamps, timestamps[1:]):
            if cur < prev:
                add("UNSORTED", "error", f"时间倒序：{prev.isoformat()} → {cur.isoformat()}。")
                break
        seen: Dict[datetime, int] = {}
        for ts in timestamps:
            seen[ts] = seen.get(ts, 0) + 1
        stats["duplicates"] = sum(count - 1 for count in seen.values() if count > 1)
        if stats["duplicates"]:
            add("DUPLICATE_TIMESTAMP", "error", f"存在 {stats['duplicates']} 个重复时间戳。")

        gaps_minutes = [
            (cur - prev).total_seconds() / 60.0 for prev, cur in zip(timestamps, timestamps[1:]) if cur > prev
        ]
        if gaps_minutes:
            expected = EXPECTED_INTERVAL_MINUTES.get(interval)
            stats["median_spacing_minutes"] = round(statistics.median(gaps_minutes), 2)
            tightest = min(gaps_minutes)
            stats["min_spacing_minutes"] = round(tightest, 2)
            if expected:
                # A session-based series interleaves the expected gap with long overnight
                # gaps (and a shortened closing bar), so neither median nor minimum alone is
                # honest. Require a meaningful share of gaps to match the declared interval:
                # a daily series labelled 4h matches 0% and is rejected.
                matching = sum(1 for gap in gaps_minutes if expected * 0.9 <= gap <= expected * 1.15)
                ratio = matching / float(len(gaps_minutes))
                stats["matching_spacing_ratio"] = round(ratio, 3)
                if ratio < 0.25:
                    add(
                        "INTERVAL_MISMATCH",
                        "error",
                        f"标注为 {interval}，但只有 {ratio * 100:.0f}% 的间隔接近 {expected} 分钟"
                        f"（最小 {tightest:.0f}、中位 {statistics.median(gaps_minutes):.0f}），"
                        "可能是用其他周期冒充。",
                    )
            gap_factor = COVERAGE_GAP_FACTOR.get(interval, DEFAULT_COVERAGE_GAP_FACTOR)
            if expected:
                holes = [gap for gap in gaps_minutes if gap > expected * gap_factor]
                stats["gaps"] = len(holes)
                if holes:
                    add(
                        "COVERAGE_GAP",
                        "warn",
                        f"存在 {len(holes)} 处超过 {expected * gap_factor:.0f} 分钟的缺口"
                        f"（最大 {max(holes):.0f} 分钟），需按停牌/假期解释。",
                    )

    missing_flags = int(stats.get("missing_closed_flags") or 0)
    if require_closed_flag is None:
        require_closed_flag = interval in ("1m", "5m", "15m", "30m", "1h", "4h")
    if require_closed_flag and missing_flags:
        add(
            "MISSING_CLOSED_FLAG",
            "error",
            f"{missing_flags}/{len(rows)} 根 K 线没有 is_closed 标记，盘中未收盘数据可能被当作收盘数据。",
        )
    elif missing_flags:
        add(
            "MISSING_CLOSED_FLAG",
            "warn",
            f"{missing_flags}/{len(rows)} 根 K 线没有 is_closed 标记（日线按交易日推断收盘，需在契约中说明）。",
        )

    if stats["unclosed_bars"]:
        add(
            "UNCLOSED_BARS_PRESENT",
            "warn" if interval not in ("1d",) else "error",
            f"包含 {stats['unclosed_bars']} 根未收盘 K 线，评级/信号必须显式排除。",
        )

    if len(rows) < MIN_BARS_FOR_PERIOD:
        add(
            "INSUFFICIENT_HISTORY",
            "error",
            f"只有 {len(rows)} 根 K 线（至少 {MIN_BARS_FOR_PERIOD} 根），不足以支撑该周期的评级/回测，"
            "应明确标记不可用而不是给出一根的结果。",
        )

    ok = not any(issue["severity"] == "error" for issue in issues)
    return {"ok": ok, "issues": issues, "stats": stats}


def summarize_matrix(results: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate per-series audit results into one reviewable matrix."""
    rows = list(results)
    errors = sum(1 for row in rows if not row.get("ok"))
    return {
        "series": len(rows),
        "passed": len(rows) - errors,
        "failed": errors,
        "errors": [issue for row in rows for issue in row.get("issues", []) if issue["severity"] == "error"],
        "warnings": [issue for row in rows for issue in row.get("issues", []) if issue["severity"] == "warn"],
    }
