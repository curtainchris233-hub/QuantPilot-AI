#!/usr/bin/env python3
"""S2-A 只读行情基线审查：四市场 × 三周期。

不修改任何产品数据：只读 backend/data/quantpilot.db 与 backend/data/r2_local/market_parquet，
并可选调用真实报价接口（--quotes）。输出 JSON 证据到本目录。

运行（仓库根目录）：
    backend/.venv/bin/python docs/audit/evidence/v2-s2/s2a_market_audit.py
    backend/.venv/bin/python docs/audit/evidence/v2-s2/s2a_market_audit.py --quotes
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sqlite3
import sys
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

REPO_ROOT = Path(__file__).resolve().parents[4]
BACKEND = REPO_ROOT / "backend"
DB_PATH = BACKEND / "data" / "quantpilot.db"
PARQUET_ROOT = BACKEND / "data" / "r2_local" / "market_parquet"
OUT_DIR = Path(__file__).resolve().parent

TARGETS: List[Tuple[str, str, str]] = [
    ("NVDA", "US", "US_NMS_NVDA"),
    ("SPY", "US", "US_NMS_SPY"),
    ("0700.HK", "HK", "HK_HKEX_0700.HK"),
    ("600519.SH", "CN", "CN_SSE_600519.SH"),
    ("BTC-USDT", "CRYPTO", "CRYPTO_OKX_BTC-USDT"),
    ("LINK-USDT", "CRYPTO", "CRYPTO_OKX_LINK-USDT"),
]
INTERVALS = ["1d", "4h", "1h"]


# ---------------------------------------------------------------------------
# loaders
# ---------------------------------------------------------------------------
def load_daily(symbol: str) -> List[Dict[str, Any]]:
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        rows = con.execute(
            "select date, is_closed, open, high, low, close, adj_close, volume, source,"
            " adjustment_mode, market_tz, currency, bar_end"
            " from historical_bars where symbol=? and interval='1d' order by date",
            (symbol,),
        ).fetchall()
    finally:
        con.close()
    keys = ["date", "closed", "open", "high", "low", "close", "adj_close", "volume",
            "source", "adjustment", "timezone", "currency", "bar_end"]
    return [dict(zip(keys, r)) for r in rows]


def load_parquet(market: str, instrument_id: str, interval: str) -> Tuple[List[Dict[str, Any]], List[str]]:
    pattern = str(
        PARQUET_ROOT / f"market={market}" / f"instrument={instrument_id}" / f"interval={interval}" / "**" / "*.parquet"
    )
    files = sorted(glob.glob(pattern, recursive=True))
    if not files:
        return [], []
    import pandas as pd

    frames = [pd.read_parquet(f) for f in files]
    df = pd.concat(frames, ignore_index=True)
    if "bar_start_utc" in df.columns:
        df = df.sort_values(["bar_start_utc", "date"]).drop_duplicates(subset=["bar_start_utc"], keep="last")
    return df.to_dict("records"), files


# ---------------------------------------------------------------------------
# checks
# ---------------------------------------------------------------------------
def _num(v: Any) -> Optional[float]:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f


def integrity(series: List[Dict[str, Any]], *, key: str) -> Dict[str, Any]:
    n = len(series)
    if n == 0:
        return {"n": 0}
    dates = [str(b.get(key) or "")[:19] for b in series]
    dupes = [d for d, c in Counter(dates).items() if c > 1]
    sorted_ok = all(dates[i] <= dates[i + 1] for i in range(n - 1))
    ohlc_bad: List[Dict[str, Any]] = []
    nonpositive = 0
    nonfinite = 0
    zero_vol = 0
    neg_vol = 0
    flat = 0
    for b in series:
        o, h, l, c = (_num(b.get(k)) for k in ("open", "high", "low", "close"))
        v = _num(b.get("volume"))
        if None in (o, h, l, c):
            nonfinite += 1
            continue
        if any(x <= 0 for x in (o, h, l, c)):
            nonpositive += 1
        if not all(math.isfinite(x) for x in (o, h, l, c)):
            nonfinite += 1
        if h < max(o, c) - 1e-9 or l > min(o, c) + 1e-9 or h < l - 1e-9:
            if len(ohlc_bad) < 5:
                ohlc_bad.append({"date": str(b.get(key))[:19], "o": o, "h": h, "l": l, "c": c})
        if v is None or v == 0:
            zero_vol += 1
        elif v < 0:
            neg_vol += 1
        if o == h == l == c:
            flat += 1
    closed_vals = Counter(str(b.get("closed")) for b in series) if "closed" in series[0] else Counter()
    quality_vals = Counter(str(b.get("quality")) for b in series) if "quality" in series[0] else Counter()
    return {
        "n": n,
        "first": dates[0],
        "last": dates[-1],
        "duplicates": len(dupes),
        "duplicate_samples": dupes[:5],
        "sorted_ascending": sorted_ok,
        "ohlc_violations": len(ohlc_bad),
        "ohlc_violation_samples": ohlc_bad,
        "nonpositive_prices": nonpositive,
        "nonfinite_prices": nonfinite,
        "zero_volume_bars": zero_vol,
        "negative_volume_bars": neg_vol,
        "flat_ohlc_bars": flat,
        "closed_values": dict(closed_vals),
        "quality_values": dict(quality_vals),
        "sources": sorted({str(b.get("source") or b.get("source_id") or "") for b in series}),
        "adjustments": sorted({str(b.get("adjustment") or "") for b in series}),
        "timezones": sorted({str(b.get("timezone") or b.get("exchange_timezone") or "") for b in series}),
        "currencies": sorted({str(b.get("currency") or b.get("quote_currency") or "") for b in series}),
        "dataset_versions": len({str(b.get("dataset_version") or "") for b in series}),
    }


def trading_day_gaps(market: str, first: str, last: str, actual: List[str]) -> Dict[str, Any]:
    """Compare actual session dates against exchange calendar sessions (fallback: weekdays)."""
    d0 = date.fromisoformat(first[:10])
    d1 = date.fromisoformat(last[:10])
    actual_set = {d[:10] for d in actual}
    mode = "weekday_fallback"
    expected: List[str] = []
    try:
        sys.path.insert(0, str(BACKEND))
        from services.market_calendar import _get_exchange_calendar, MARKET_EXCHANGE_CODE, _calendar_covers

        code = MARKET_EXCHANGE_CODE.get(market)
        cal = _get_exchange_calendar(code) if code else None
        if cal is not None and _calendar_covers(cal, d0) and _calendar_covers(cal, d1):
            expected = [str(s.date()) for s in cal.sessions_in_range(d0.isoformat(), d1.isoformat())]
            mode = "exchange_calendars"
    except Exception:
        expected = []
    if not expected:
        cur = d0
        while cur <= d1:
            if market == "CRYPTO" or cur.weekday() < 5:
                expected.append(cur.isoformat())
            cur += timedelta(days=1)
        mode = "24x7" if market == "CRYPTO" else "weekday_fallback"
    missing = [d for d in expected if d not in actual_set]
    extra = [d for d in actual_set if d not in set(expected)]
    return {
        "calendar_mode": mode,
        "expected_sessions": len(expected),
        "actual_sessions": len(actual_set),
        "missing_dates": len(missing),
        "missing_samples": missing[:10],
        "unexpected_dates": len(extra),
        "unexpected_samples": extra[:10],
    }


def intraday_session_profile(series: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Per-day bar counts and local start-time distribution (session alignment)."""
    from zoneinfo import ZoneInfo

    tz_name = str(series[0].get("exchange_timezone") or "UTC")
    tz = ZoneInfo(tz_name)
    per_day: Counter = Counter()
    starts: Counter = Counter()
    for b in series:
        ts = b.get("bar_start_utc") or b.get("date")
        try:
            dt = datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
        local = dt.astimezone(tz)
        per_day[local.date().isoformat()] += 1
        starts[local.strftime("%H:%M")] += 1
    counts = Counter(per_day.values())
    return {
        "timezone": tz_name,
        "days": len(per_day),
        "bars_per_day_distribution": dict(sorted(counts.items())),
        "local_start_times": dict(sorted(starts.items())),
        "days_with_unusual_count": [
            {"date": d, "bars": c} for d, c in sorted(per_day.items()) if c not in counts.most_common(1)[0][0:1]
        ][:10],
    }


def four_hour_vs_hourly(
    h4: List[Dict[str, Any]], h1: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """Verify every 4h bar equals the aggregation of the 1h bars inside its UTC window."""
    if not h4 or not h1:
        return {"available": False}
    by_start = {}
    for b in h1:
        try:
            by_start[datetime.fromisoformat(str(b["bar_start_utc"]).replace("Z", "+00:00"))] = b
        except (KeyError, ValueError):
            continue
    matched = mismatched = empty = 0
    samples: List[Dict[str, Any]] = []
    for b4 in h4:
        try:
            start = datetime.fromisoformat(str(b4["bar_start_utc"]).replace("Z", "+00:00"))
            end = datetime.fromisoformat(str(b4["bar_end_utc"]).replace("Z", "+00:00"))
        except (KeyError, ValueError):
            continue
        members = sorted(
            (dt, bb) for dt, bb in by_start.items() if start <= dt < end
        )
        if not members:
            empty += 1
            continue
        bars = [bb for _, bb in members]
        agg = {
            "open": _num(bars[0].get("open")),
            "high": max(_num(x.get("high")) or -1e18 for x in bars),
            "low": min(_num(x.get("low")) or 1e18 for x in bars),
            "close": _num(bars[-1].get("close")),
            "volume": sum(_num(x.get("volume")) or 0.0 for x in bars),
        }
        ok = (
            abs((_num(b4.get("open")) or 0) - (agg["open"] or 0)) < 1e-6
            and abs((_num(b4.get("high")) or 0) - agg["high"]) < 1e-6
            and abs((_num(b4.get("low")) or 0) - agg["low"]) < 1e-6
            and abs((_num(b4.get("close")) or 0) - (agg["close"] or 0)) < 1e-6
            and abs((_num(b4.get("volume")) or 0) - agg["volume"]) <= max(1.0, agg["volume"] * 1e-6)
        )
        if ok:
            matched += 1
        else:
            mismatched += 1
            if len(samples) < 5:
                samples.append({"bar_start": str(b4["bar_start_utc"]), "n_1h": len(bars), "agg": agg,
                                "bar_4h": {k: _num(b4.get(k)) for k in ("open", "high", "low", "close", "volume")}})
    return {
        "available": True,
        "4h_bars": len(h4),
        "matched": matched,
        "mismatched": mismatched,
        "empty_windows": empty,
        "mismatch_samples": samples,
    }


def cross_period_close(
    daily: List[Dict[str, Any]], h4: List[Dict[str, Any]], h1: List[Dict[str, Any]]
) -> Dict[str, Any]:
    """For shared sessions compare 1d close with last 1h/4h close of that session."""
    def by_session(rows: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        out: Dict[str, Dict[str, Any]] = {}
        for b in rows:
            sd = str(b.get("session_date") or b.get("date") or "")[:10]
            if not sd:
                continue
            prev = out.get(sd)
            ts = str(b.get("bar_end_utc") or b.get("date") or "")
            if prev is None or ts >= str(prev.get("bar_end_utc") or prev.get("date") or ""):
                out[sd] = b
        return out

    d_by = {str(b["date"])[:10]: b for b in daily}
    h4_by = by_session(h4) if h4 else {}
    h1_by = by_session(h1) if h1 else {}
    result: Dict[str, Any] = {}
    for label, mapping in (("1h", h1_by), ("4h", h4_by)):
        checked = mismatch = 0
        samples = []
        for sd, b in mapping.items():
            if sd not in d_by:
                continue
            checked += 1
            d_close = _num(d_by[sd].get("close"))
            o_close = _num(b.get("close"))
            if d_close is None or o_close is None or abs(d_close - o_close) > 1e-6:
                mismatch += 1
                if len(samples) < 5:
                    samples.append({"session": sd, "daily_close": d_close, "intraday_close": o_close})
        result[label] = {"checked_sessions": checked, "close_mismatch": mismatch, "samples": samples}
    return result


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--quotes", action="store_true", help="also probe live quote status (network)")
    args = parser.parse_args()

    result: Dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "generator": "docs/audit/evidence/v2-s2/s2a_market_audit.py",
        "db": str(DB_PATH.relative_to(REPO_ROOT)),
        "parquet_root": str(PARQUET_ROOT.relative_to(REPO_ROOT)),
        "targets": {},
    }

    for symbol, market, instrument_id in TARGETS:
        entry: Dict[str, Any] = {"market": market, "instrument_id": instrument_id, "intervals": {}}
        daily = load_daily(symbol)
        if daily:
            prof = integrity(daily, key="date")
            prof.update(trading_day_gaps(market, prof["first"], prof["last"], [str(b["date"]) for b in daily]))
            adj = [b for b in daily if b.get("adj_close") is not None]
            prof["adj_close_null_ratio"] = round(1 - len(adj) / max(1, len(daily)), 4)
            prof["unclosed_bars"] = sum(1 for b in daily if str(b.get("closed")) in ("0", "False", "false"))
            prof["unclosed_samples"] = [str(b["date"]) for b in daily if str(b.get("closed")) in ("0", "False", "false")][:5]
            entry["intervals"]["1d"] = prof
        else:
            entry["intervals"]["1d"] = {"n": 0, "available": False}

        series_cache: Dict[str, List[Dict[str, Any]]] = {}
        for iv in ("4h", "1h"):
            rows, files = load_parquet(market, instrument_id, iv)
            series_cache[iv] = rows
            if not rows:
                entry["intervals"][iv] = {"n": 0, "available": False}
                continue
            prof = integrity(rows, key="date")
            prof.update(intraday_session_profile(rows))
            prof["files"] = [str(Path(f).relative_to(REPO_ROOT)) for f in files]
            entry["intervals"][iv] = prof
        entry["intervals"]["4h_vs_1h"] = four_hour_vs_hourly(series_cache.get("4h", []), series_cache.get("1h", []))
        entry["intervals"]["cross_period_close"] = cross_period_close(
            daily, series_cache.get("4h", []), series_cache.get("1h", [])
        )
        result["targets"][symbol] = entry

    if args.quotes:
        sys.path.insert(0, str(BACKEND))
        from data_gateway.gateway import gateway

        quotes: Dict[str, Any] = {}
        for symbol, *rest in TARGETS:
            t0 = datetime.now(timezone.utc)
            try:
                q = gateway.get_quote(symbol, force_refresh=True)
                quotes[symbol] = {
                    "ok": True,
                    "price": q.get("price"),
                    "prev_close": q.get("prev_close"),
                    "quality_status": q.get("quality_status"),
                    "source": q.get("source") or q.get("provider"),
                    "currency": q.get("currency"),
                    "quote_time": q.get("quote_time") or q.get("quote_time_utc"),
                    "fetched_at": q.get("fetched_at") or q.get("fetched_at_utc"),
                    "session_status": q.get("session_status") or q.get("market_status"),
                    "latency_ms": round((datetime.now(timezone.utc) - t0).total_seconds() * 1000, 1),
                }
            except Exception as exc:
                quotes[symbol] = {
                    "ok": False,
                    "error_type": type(exc).__name__,
                    "error": str(exc)[:300],
                    "latency_ms": round((datetime.now(timezone.utc) - t0).total_seconds() * 1000, 1),
                }
        result["quotes"] = quotes

    out = OUT_DIR / "s2a_market_audit.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {out.relative_to(REPO_ROOT)}")
    for symbol, entry in result["targets"].items():
        line = [symbol]
        for iv in INTERVALS:
            prof = entry["intervals"].get(iv) or {}
            line.append(f"{iv}:{prof.get('n', 0)}@{prof.get('last', '-')[:10]}")
        x = entry["intervals"].get("4h_vs_1h") or {}
        if x.get("available"):
            line.append(f"4h==1h:{x['matched']}/{x['matched'] + x['mismatched']}")
        print(" | ".join(line))


if __name__ == "__main__":
    main()
