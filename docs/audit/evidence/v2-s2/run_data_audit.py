#!/usr/bin/env python3
"""S2-B independent data audit — read-only.

Samples four markets x three intervals from the LOCAL persisted sources only
(SQLite `historical_bars` for 1d, Parquet snapshots for 1h/4h), and computes
quality checks with independent code:

- coverage / duplicates / ordering / OHLC invariants / volume / gaps vs
  exchange_calendars sessions / session windows / timezone mapping
- cross-interval and adjusted-vs-raw consistency
- unclosed flags and quote/status freshness
- independent EMA / RSI / ATR vs `quant_core.indicators` (reported as error)

No scoring / backtest / strategy module is used to reach conclusions.
Writes JSON evidence next to this file; does not modify product code.
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from exchange_calendars import get_calendar  # independent reference calendar

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
sys.path.insert(0, str(REPO / "backend"))  # for the indicator true-source comparison only
DB = REPO / "backend" / "data" / "quantpilot.db"
PARQUET_ROOT = REPO / "backend" / "data" / "r2_local" / "market_parquet"
NOW = datetime.now(timezone.utc)

TARGETS = [
    # symbol, market, timezone, exchange calendar, currency
    ("NVDA", "US", "America/New_York", "XNYS", "USD"),
    ("SPY", "US", "America/New_York", "XNYS", "USD"),
    ("0700.HK", "HK", "Asia/Hong_Kong", "XHKG", "HKD"),
    ("600519.SH", "CN", "Asia/Shanghai", "XSHG", "CNY"),
    ("BTC-USDT", "CRYPTO", "UTC", None, "USDT"),
]
INTERVALS = ["1d", "4h", "1h"]
SESSION_WINDOWS = {
    "US": [(time(9, 30), time(12, 0)), (time(12, 0), time(13, 0)), (time(13, 0), time(16, 0))],
    "HK": [(time(9, 30), time(12, 0)), (time(13, 0), time(16, 0))],
    "CN": [(time(9, 30), time(11, 30)), (time(13, 0), time(15, 0))],
}


def _iso(dt: datetime | None) -> str | None:
    return dt.astimezone(timezone.utc).isoformat() if dt else None


def _sqlite_rows(sql: str, args: tuple = ()) -> list[dict]:
    con = sqlite3.connect(str(DB))
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA query_only=ON")  # read-only: never write to the audit source
        return [dict(r) for r in con.execute(sql, args)]
    finally:
        con.close()


def load_1d(symbol: str) -> pd.DataFrame:
    rows = _sqlite_rows(
        "select date, open, high, low, close, adj_close, volume, is_closed, "
        "source, adjustment_mode, market_tz, currency, updated_at "
        "from historical_bars where symbol=? order by date",
        (symbol,),
    )
    df = pd.DataFrame(rows)
    if not df.empty:
        df["ts"] = pd.to_datetime(df["date"] + " 00:00:00")
    return df


def latest_manifest(symbol: str, interval: str) -> tuple[dict, pd.DataFrame]:
    rows = _sqlite_rows(
        "select * from parquet_snapshot_manifests where symbol=? and interval=? "
        "and is_latest=1 order by id desc limit 1",
        (symbol, interval),
    )
    if not rows:
        return {}, pd.DataFrame()
    m = rows[0]
    path = PARQUET_ROOT / str(m["immutable_snapshot_relpath"])
    if not path.exists():
        return m, pd.DataFrame()
    df = pq.read_table(path).to_pandas()
    return m, df


def bars_snapshot_sha256(df: pd.DataFrame) -> str:
    """Independent copy of the documented canonical row hash (no import of the store)."""
    import hashlib

    h = hashlib.sha256()
    for _, b in df.iterrows():
        rec = (
            f"{b.get('instrument_id','')}|{b.get('interval','')}|"
            f"{b.get('source_id','')}|{b.get('adjustment','')}|{b.get('quote_currency','')}|"
            f"{b.get('session_date','')}|{b.get('bar_start_utc','')}|{b.get('bar_end_utc','')}|"
            f"{float(b['open']):.10f}|{float(b['high']):.10f}|"
            f"{float(b['low']):.10f}|{float(b['close']):.10f}|"
            f"{float(b['volume']):.10f}|{1 if b.get('closed', True) else 0}\n"
        )
        h.update(rec.encode("utf-8"))
    return h.hexdigest()


def basic_bar_checks(df: pd.DataFrame, ts_col: str = "ts") -> dict:
    out: dict = {"rows": int(len(df))}
    if df.empty:
        return out
    ts = pd.to_datetime(df[ts_col])
    out["first"] = str(df["date"].iloc[0])
    out["last"] = str(df["date"].iloc[-1])
    out["duplicates"] = int(ts.duplicated().sum())
    out["out_of_order"] = int((ts.diff().dropna() < pd.Timedelta(0)).sum())
    o = df["open"].astype(float)
    h = df["high"].astype(float)
    l = df["low"].astype(float)
    c = df["close"].astype(float)
    v = df["volume"].astype(float)
    eps = 1e-9
    out["nonpositive_price"] = int(((o <= 0) | (h <= 0) | (l <= 0) | (c <= 0)).sum())
    out["bad_high"] = int((h + eps < np.maximum(o, c)).sum())
    out["bad_low"] = int((l - eps > np.minimum(o, c)).sum())
    out["bad_high_low"] = int((h + eps < l).sum())
    out["negative_volume"] = int((v < 0).sum())
    out["zero_volume"] = int((v == 0).sum())
    out["flat_ohlc"] = int(((h - l).abs() <= eps).sum())
    out["price_fields_null"] = int(df[["open", "high", "low", "close", "volume"]].isna().any(axis=1).sum())
    return out


def coverage_1d(df: pd.DataFrame, calendar: str | None) -> dict:
    dates = [str(x)[:10] for x in df["date"].tolist()]
    actual = set(dates)
    first, last = dates[0], dates[-1]
    if calendar:
        cal = get_calendar(calendar)
        expected = {s.date().isoformat() for s in cal.sessions_in_range(first, last)}
    else:
        d0, d1 = date.fromisoformat(first), date.fromisoformat(last)
        expected = set()
        cur = d0
        while cur <= d1:
            expected.add(cur.isoformat())
            cur += timedelta(days=1)
    missing = sorted(expected - actual)
    extra = sorted(actual - expected)
    return {
        "expected_sessions": len(expected),
        "actual_rows": len(actual),
        "missing_count": len(missing),
        "missing_first": missing[:30],
        "extra_count": len(extra),
        "extra_first": extra[:30],
        "coverage_ratio": round(len(actual) / max(1, len(expected)), 6),
    }


def _parse_utc(s: str) -> datetime:
    return datetime.fromisoformat(str(s).replace("Z", "+00:00"))


def intraday_checks(df: pd.DataFrame, market: str, tz: str, interval: str) -> dict:
    out: dict = {"rows": int(len(df))}
    if df.empty:
        return out
    step = timedelta(minutes=60 if interval == "1h" else 240)
    local_dt = pd.to_datetime(df["date"].astype(str), errors="coerce")
    starts = [datetime.fromisoformat(str(x)) for x in df["date"]]
    ends = [_parse_utc(x) for x in df["bar_end_utc"]]
    starts_utc = [_parse_utc(x) for x in df["bar_start_utc"]]
    tzinfo = ZoneInfo(tz)
    local_to_utc_mismatch = 0
    for s, su in zip(starts, starts_utc):
        calc = s.replace(tzinfo=tzinfo).astimezone(timezone.utc)
        if abs((calc - su).total_seconds()) > 1:
            local_to_utc_mismatch += 1
    out["local_to_bar_start_utc_mismatch"] = local_to_utc_mismatch
    dur = [(e - s).total_seconds() / 60.0 for s, e in zip(starts_utc, ends)]
    out["duration_minutes"] = {
        "min": round(min(dur), 1),
        "median": round(float(np.median(dur)), 1),
        "max": round(max(dur), 1),
        "not_equal_interval": int(sum(abs(d - step.total_seconds() / 60.0) > 1 for d in dur)),
    }
    # session-window violations: bar start/end must lie inside regular trading windows
    # (US uses exchange calendar close to honour early closes).
    cal = get_calendar("XNYS") if market == "US" else None
    violations: list[dict] = []
    windows = SESSION_WINDOWS.get(market)
    for s, e, s_utc in zip(starts, ends, starts_utc):
        d = s.date()
        if market == "US" and cal is not None:
            try:
                close_local = cal.session_close(d.isoformat()).to_pydatetime().astimezone(tzinfo)
                allowed = [(datetime.combine(d, time(9, 30), tzinfo=tzinfo), close_local)]
            except Exception:
                allowed = [(datetime.combine(d, time(9, 30), tzinfo=tzinfo), datetime.combine(d, time(16, 0), tzinfo=tzinfo))]
        elif windows:
            allowed = [(datetime.combine(d, a, tzinfo=tzinfo), datetime.combine(d, b, tzinfo=tzinfo)) for a, b in windows]
        else:
            continue
        s_loc = s.replace(tzinfo=tzinfo)
        e_loc = e.astimezone(tzinfo)
        inside = any(s_loc >= a and e_loc <= b + timedelta(seconds=1) for a, b in allowed)
        if not inside:
            violations.append({"date": str(s), "start_utc": s_utc.isoformat(), "end_utc": e.isoformat()})
    out["session_window_violations"] = len(violations)
    out["session_violation_first"] = violations[:15]
    # bars per session day
    per_day = df.groupby("session_date").size()
    out["days"] = int(per_day.size)
    out["bars_per_day"] = {
        "min": int(per_day.min()),
        "median": float(per_day.median()),
        "max": int(per_day.max()),
        "mode": int(per_day.mode().iloc[0]) if not per_day.mode().empty else None,
        "days_not_mode": int((per_day != per_day.mode().iloc[0]).sum()) if not per_day.mode().empty else 0,
    }
    # biggest gap between consecutive bar starts (UTC)
    diffs = np.diff([x.timestamp() for x in starts_utc]) / 60.0
    out["start_gap_minutes"] = {
        "max": round(float(diffs.max()), 1) if len(diffs) else None,
        "median": round(float(np.median(diffs)), 1) if len(diffs) else None,
        "gaps_gt_interval": int((diffs > step.total_seconds() / 60.0 + 1).sum()),
    }
    out["closed_flags"] = {
        "true": int((df["closed"].astype(bool)).sum()),
        "false": int((~df["closed"].astype(bool)).sum()),
    }
    return out


def last_close_by_session(df: pd.DataFrame, interval: str) -> pd.Series:
    d = pd.to_datetime(df["date"].astype(str), errors="coerce")
    tmp = pd.DataFrame({"session_date": df["session_date"].astype(str), "ts": d, "close": df["close"].astype(float)})
    return tmp.sort_values("ts").groupby("session_date")["close"].last()


def first_open_by_session(df: pd.DataFrame) -> pd.Series:
    d = pd.to_datetime(df["date"].astype(str), errors="coerce")
    tmp = pd.DataFrame({"session_date": df["session_date"].astype(str), "ts": d, "open": df["open"].astype(float)})
    return tmp.sort_values("ts").groupby("session_date")["open"].first()


# ---------------------------------------------------------------------------
# Independent indicator implementations (no import of quant_core)
# ---------------------------------------------------------------------------
def ema_indep(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    if len(x) == 0:
        return out
    alpha = 2.0 / (n + 1.0)
    e = float(x[0])
    for i, v in enumerate(x):
        if i > 0:
            e = alpha * float(v) + (1.0 - alpha) * e
        if i >= n - 1:
            out[i] = e
    return out


def rsi_conventional_wilder(close: np.ndarray, n: int = 14) -> np.ndarray:
    """Textbook Wilder RSI: first average = SMA of first n gains/losses (TA-Lib/TradingView)."""
    out = np.full(len(close), np.nan)
    delta = np.diff(close, prepend=np.nan)
    gain = np.where(np.isfinite(delta), np.clip(delta, 0, None), np.nan)
    loss = np.where(np.isfinite(delta), np.clip(-delta, 0, None), np.nan)
    if len(close) < n + 1:
        return out
    ag = float(np.nanmean(gain[1 : n + 1]))
    al = float(np.nanmean(loss[1 : n + 1]))
    for i in range(n, len(close)):
        if i > n:
            ag = (ag * (n - 1) + float(gain[i])) / n
            al = (al * (n - 1) + float(loss[i])) / n
        if ag <= 1e-12 and al <= 1e-12:
            out[i] = 50.0
        elif al <= 1e-12:
            out[i] = 100.0
        else:
            out[i] = 100.0 - 100.0 / (1.0 + ag / al)
    return out


def rsi_source_style(close: np.ndarray, n: int = 14) -> np.ndarray:
    """Copy of the *documented* repo formula (ewm alpha=1/n, adjust=False), for comparison."""
    s = pd.Series(close, dtype=float)
    delta = s.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    ag = gain.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean().to_numpy()
    al = loss.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean().to_numpy()
    out = np.full(len(s), np.nan)
    valid = np.isfinite(ag) & np.isfinite(al)
    flat = valid & (ag <= 1e-12) & (al <= 1e-12)
    up = valid & (ag > 1e-12) & (al <= 1e-12)
    normal = valid & (al > 1e-12)
    out[flat] = 50.0
    out[up] = 100.0
    out[normal] = 100.0 - 100.0 / (1.0 + ag[normal] / al[normal])
    return out


def atr_indep(df: pd.DataFrame, n: int = 14) -> np.ndarray:
    h = df["high"].astype(float).to_numpy()
    l = df["low"].astype(float).to_numpy()
    c = df["close"].astype(float).to_numpy()
    tr = np.empty(len(c))
    tr[0] = h[0] - l[0]
    for i in range(1, len(c)):
        tr[i] = max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1]))
    out = np.full(len(c), np.nan)
    if len(c) < n:
        return out
    y = float(np.mean(tr[:n]))
    out[n - 1] = y
    for i in range(n, len(c)):
        y = (y * (n - 1) + tr[i]) / n
        out[i] = y
    return out


def compare(a: np.ndarray, b: np.ndarray) -> dict:
    mask = np.isfinite(a) & np.isfinite(b)
    nan_mismatch = int((np.isfinite(a) != np.isfinite(b)).sum())
    if not mask.any():
        return {"overlap": 0, "nan_mismatch": nan_mismatch, "max_abs": None, "max_rel": None}
    diff = np.abs(a[mask] - b[mask])
    denom = np.maximum(np.abs(b[mask]), 1e-12)
    return {
        "overlap": int(mask.sum()),
        "nan_mismatch": nan_mismatch,
        "first_valid_index_same": int(np.argmax(np.isfinite(a))) == int(np.argmax(np.isfinite(b))),
        "max_abs": float(diff.max()),
        "mean_abs": float(diff.mean()),
        "max_rel": float((diff / denom).max()),
    }


def indicator_audit(name: str, df: pd.DataFrame) -> dict:
    from quant_core.indicators import atr as src_atr, ema as src_ema, rsi as src_rsi

    close = df["close"].astype(float).to_numpy()
    ema_mine = ema_indep(close, 20)
    ema_src = src_ema(pd.Series(close), length=20).to_numpy()
    rsi_mine = rsi_conventional_wilder(close, 14)
    rsi_src = src_rsi(pd.Series(close), length=14).to_numpy()
    rsi_style = rsi_source_style(close, 14)
    atr_mine = atr_indep(df, 14)
    atr_src = src_atr(df, length=14).to_numpy()
    return {
        "series": name,
        "EMA20_vs_source": compare(ema_mine, ema_src),
        "RSI14_conventional_vs_source": compare(rsi_mine, rsi_src),
        "RSI14_source_formula_replica_vs_source": compare(rsi_style, rsi_src),
        "ATR14_vs_source": compare(atr_mine, atr_src),
        "last_values": {
            "EMA20_mine": None if not np.isfinite(ema_mine[-1]) else round(float(ema_mine[-1]), 6),
            "EMA20_source": None if not np.isfinite(ema_src[-1]) else round(float(ema_src[-1]), 6),
            "RSI14_mine": None if not np.isfinite(rsi_mine[-1]) else round(float(rsi_mine[-1]), 6),
            "RSI14_source": None if not np.isfinite(rsi_src[-1]) else round(float(rsi_src[-1]), 6),
            "ATR14_mine": None if not np.isfinite(atr_mine[-1]) else round(float(atr_mine[-1]), 6),
            "ATR14_source": None if not np.isfinite(atr_src[-1]) else round(float(atr_src[-1]), 6),
        },
    }


def main() -> None:
    evidence: dict = {
        "generated_at_utc": NOW.isoformat(),
        "environment": {
            "repo": "<repo-root>",  # relative placeholder: never store local absolute paths
            "db": str(DB.relative_to(REPO)),
            "parquet_root": str(PARQUET_ROOT.relative_to(REPO)),
            "python": __import__("sys").version.split()[0],
            "numpy": np.__version__,
            "pandas": pd.__version__,
            "pyarrow": __import__("pyarrow").__version__,
        },
        "data_sources": {},
        "series": {},
        "cross_checks": {},
        "adjustment": {},
        "indicators": [],
        "quotes": {},
        "source_health": _sqlite_rows("select * from data_source_health order by source_name"),
        "findings": [],
    }

    # ---- manifests used ---------------------------------------------------
    for sym, market, tz, _cal, ccy in TARGETS:
        for iv in ("1h", "4h"):
            m, df = latest_manifest(sym, iv)
            if not m:
                evidence["data_sources"][f"{sym}|{iv}"] = {"available": False, "reason": "no manifest"}
                continue
            recomputed = bars_snapshot_sha256(df) if not df.empty else None
            evidence["data_sources"][f"{sym}|{iv}"] = {
                "available": not df.empty,
                "dataset_version": m["dataset_version"],
                "manifest_sha256": m["snapshot_sha256"],
                "recomputed_sha256": recomputed,
                "sha256_match": bool(recomputed == m["snapshot_sha256"]) if recomputed else None,
                "manifest_row_count": int(m["row_count"]),
                "actual_rows": int(len(df)),
                "bar_start_utc": m["bar_start_utc"],
                "bar_end_utc": m["bar_end_utc"],
                "available_at_utc": m["available_at_utc"],
                "fetched_at_utc": m["fetched_at_utc"],
                "quality": m["quality"],
                "allow_formal_signals": bool(m["allow_formal_signals"]),
                "adjustment": m["adjustment"],
                "exchange_timezone": m["exchange_timezone"],
                "quote_currency": m["quote_currency"],
                "source_id_masked": True,
                "fetched_lag_hours_vs_bar_end": round(
                    (_parse_utc(m["fetched_at_utc"]) - _parse_utc(m["bar_end_utc"])).total_seconds() / 3600, 3
                ),
            }

    # ---- per series checks ------------------------------------------------
    for sym, market, tz, cal_code, ccy in TARGETS:
        d1 = load_1d(sym)
        if not d1.empty:
            chk = basic_bar_checks(d1, "ts")
            chk.update(coverage_1d(d1, cal_code))
            chk["unclosed_rows"] = int((d1["is_closed"].astype(int) == 0).sum())
            chk["unclosed_dates"] = d1.loc[d1["is_closed"].astype(int) == 0, "date"].astype(str).tolist()[:10]
            chk["adjustment_modes"] = sorted({str(x) for x in d1["adjustment_mode"].dropna().unique()})
            chk["tz_labels"] = sorted({str(x) for x in d1["market_tz"].dropna().unique()})
            chk["currency_labels"] = sorted({str(x) for x in d1["currency"].dropna().unique()})
            chk["updated_at_min"] = str(d1["updated_at"].dropna().min())
            chk["updated_at_max"] = str(d1["updated_at"].dropna().max())
            evidence["series"][f"{sym}|1d"] = chk

        for iv in ("4h", "1h"):
            m, df = latest_manifest(sym, iv)
            if df.empty:
                evidence["series"][f"{sym}|{iv}"] = {"available": False}
                continue
            df = df.copy()
            df["ts"] = pd.to_datetime(df["date"].astype(str), errors="coerce")
            chk = basic_bar_checks(df, "ts")
            chk.update(intraday_checks(df, market, tz, iv))
            chk["unclosed_rows"] = int((~df["closed"].astype(bool)).sum())
            evidence["series"][f"{sym}|{iv}"] = chk

    # ---- cross-interval / adjusted-vs-raw checks --------------------------
    for sym, market, tz, cal_code, ccy in TARGETS:
        d1 = load_1d(sym)
        _, h1 = latest_manifest(sym, "1h")
        _, h4 = latest_manifest(sym, "4h")
        entry: dict = {}
        if not d1.empty and not h1.empty:
            close_1d = pd.Series(d1["close"].astype(float).to_numpy(), index=d1["date"].astype(str)).sort_index()
            last_1h = last_close_by_session(h1, "1h")
            joined = pd.concat([close_1d.rename("d1"), last_1h.rename("h1")], axis=1).dropna()
            if not joined.empty:
                rel = (joined["h1"] - joined["d1"]).abs() / joined["d1"].abs().clip(lower=1e-9)
                entry["1d_close_vs_last_1h_close"] = {
                    "overlap_days": int(len(joined)),
                    "max_rel_diff": float(rel.max()),
                    "median_rel_diff": float(rel.median()),
                    "days_rel_gt_1e-4": int((rel > 1e-4).sum()),
                    "example_worst": joined.loc[rel.idxmax()].to_dict() if len(joined) else None,
                }
        if not h1.empty and not h4.empty:
            first4 = first_open_by_session(h4)
            first1 = first_open_by_session(h1)
            last4 = last_close_by_session(h4, "4h")
            last1 = last_close_by_session(h1, "1h")
            j_open = pd.concat([first4.rename("h4"), first1.rename("h1")], axis=1).dropna()
            j_close = pd.concat([last4.rename("h4"), last1.rename("h1")], axis=1).dropna()
            entry["4h_vs_1h"] = {
                "open_overlap_days": int(len(j_open)),
                "open_max_abs_diff": float((j_open["h4"] - j_open["h1"]).abs().max()) if len(j_open) else None,
                "close_overlap_days": int(len(j_close)),
                "close_max_abs_diff": float((j_close["h4"] - j_close["h1"]).abs().max()) if len(j_close) else None,
                "4h_rows": int(len(h4)),
            }
        if not d1.empty:
            adj = d1["adj_close"].astype(float)
            close = d1["close"].astype(float)
            mask = adj.notna()
            diff = (adj[mask] - close[mask]).abs()
            ratio = (adj[mask] / close[mask].clip(lower=1e-12))
            entry["1d_adj_close"] = {
                "rows_with_adj": int(mask.sum()),
                "rows_adj_differs": int((diff > 1e-9).sum()),
                "max_abs_diff": float(diff.max()) if mask.any() else None,
                "ratio_min": float(ratio.min()) if mask.any() else None,
                "ratio_max": float(ratio.max()) if mask.any() else None,
            }
        evidence["cross_checks"][sym] = entry

    # NVDA split sanity (10:1 split 2024-06-10)
    nv = load_1d("NVDA")
    if not nv.empty:
        try:
            a = float(nv.loc[nv["date"] == "2024-06-07", "close"].iloc[0])
            b = float(nv.loc[nv["date"] == "2024-06-10", "close"].iloc[0])
            evidence["adjustment"]["NVDA_split_2024_06_10_close_ratio"] = round(b / a, 6)
        except Exception:
            pass
    # adjusted 1d vs raw intraday at overlap dates (dividend/split adjustment signal)
    for sym in ("NVDA", "0700.HK", "600519.SH", "BTC-USDT"):
        d1 = load_1d(sym)
        _, h1 = latest_manifest(sym, "1h")
        if d1.empty or h1.empty:
            continue
        close_1d = pd.Series(d1["close"].astype(float).to_numpy(), index=d1["date"].astype(str))
        last_1h = last_close_by_session(h1, "1h")  # same timestamp: official session close
        joined = pd.concat([close_1d.rename("d1_close"), last_1h.rename("h1_close")], axis=1).dropna()
        if joined.empty:
            continue
        ratio = joined["d1_close"] / joined["h1_close"].clip(lower=1e-12)
        evidence["adjustment"][f"{sym}_1d_adjusted_vs_1h_raw"] = {
            "overlap_days": int(len(joined)),
            "ratio_median": round(float(ratio.median()), 8),
            "ratio_min": round(float(ratio.min()), 8),
            "ratio_max": round(float(ratio.max()), 8),
            "rel_diff_median": round(float(((joined["d1_close"] - joined["h1_close"]).abs() / joined["d1_close"].abs()).median()), 8),
            "note": "1d close (adjusted) vs last 1h close (raw) at the same session close; ratio != 1 means adjustment/vendor mismatch",
        }

    # ---- indicators -------------------------------------------------------
    indicator_series: list[tuple[str, pd.DataFrame]] = []
    for sym, *_ in TARGETS:
        d1 = load_1d(sym)
        if not d1.empty:
            indicator_series.append((f"{sym}|1d", d1))
    for sym in ("NVDA", "BTC-USDT"):
        _, h1 = latest_manifest(sym, "1h")
        if not h1.empty:
            indicator_series.append((f"{sym}|1h", h1))
    for name, df in indicator_series:
        try:
            evidence["indicators"].append(indicator_audit(name, df))
        except Exception as exc:  # never let one series hide the rest
            evidence["indicators"].append({"series": name, "error": repr(exc)})

    # ---- quotes / freshness ----------------------------------------------
    q_rows = _sqlite_rows(
        "select symbol, name, exchange, currency, price, previous_close, volume, quality_status, "
        "source, updated_at from stock_quotes where symbol in (%s)"
        % ",".join("?" * len(TARGETS)),
        tuple(t[0] for t in TARGETS),
    )
    for q in q_rows:
        try:
            upd = datetime.fromisoformat(str(q["updated_at"])).replace(tzinfo=timezone.utc)
            q["age_hours_vs_audit"] = round((NOW - upd).total_seconds() / 3600, 2)
        except Exception:
            q["age_hours_vs_audit"] = None
        d1 = load_1d(q["symbol"])
        if not d1.empty:
            q["last_1d_close"] = float(d1["close"].astype(float).iloc[-1])
            q["price_vs_last_1d_close_pct"] = round(
                (float(q["price"]) / q["last_1d_close"] - 1.0) * 100.0, 4
            )
            q["last_1d_date"] = str(d1["date"].iloc[-1])
        evidence["quotes"][q["symbol"]] = q

    # ---- targeted cross-source checks ------------------------------------
    targeted: dict = {}
    for sym, market, tz, cal_code, ccy in TARGETS:
        d1 = load_1d(sym)
        _, h1 = latest_manifest(sym, "1h")
        _, h4 = latest_manifest(sym, "4h")
        if not h4.empty and not d1.empty and len(h4) >= 20:
            # aggregate 4h rows to one day first (first open / last close / summed volume),
            # so multi-bar days are compared fairly against the daily bar.
            h4s = h4.assign(ts=pd.to_datetime(h4["date"])).sort_values("ts")
            day4 = h4s.groupby("session_date").agg(open=("open", "first"), close=("close", "last"), volume=("volume", "sum"))
            d = d1.set_index("date")
            j = day4.join(
                d[["open", "close", "volume"]].rename(columns={"open": "open_1d", "close": "close_1d", "volume": "volume_1d"}),
                how="inner",
            )
            if not j.empty:
                vol_ratio = (j["volume"] / j["volume_1d"].replace(0, np.nan)).replace([np.inf, -np.inf], np.nan)
                # relative tolerance 0.1% so adjusted-vs-raw factor does not create false positives
                open_rel = ((j["open"] - j["open_1d"]).abs() / j["open_1d"].abs().clip(lower=1e-12))
                close_rel = ((j["close"] - j["close_1d"]).abs() / j["close_1d"].abs().clip(lower=1e-12))
                targeted[f"{sym}|4h_vs_1d"] = {
                    "overlap_days": int(len(j)),
                    "rows_4h": int(len(h4)),
                    "rows_per_day": round(len(h4) / max(1, len(j)), 4),
                    "open_match_rel_le_1e-3": round(float((open_rel <= 1e-3).mean()), 4),
                    "close_match_rel_le_1e-3": round(float((close_rel <= 1e-3).mean()), 4),
                    "volume_ratio_median": round(float(vol_ratio.median()), 8),
                }
        if not h1.empty and not d1.empty:
            # raw intraday first open vs adjusted daily open (corporate-action signal)
            f1 = first_open_by_session(h1)
            d_open = d1.set_index("date")["open"].astype(float)
            j = pd.concat([f1.rename("h1_open"), d_open.rename("d1_open")], axis=1).dropna()
            if not j.empty:
                rel = ((j["h1_open"] - j["d1_open"]).abs() / j["d1_open"].abs().clip(lower=1e-12))
                targeted[f"{sym}|1h_open_vs_1d_open"] = {
                    "overlap_days": int(len(j)),
                    "median_rel_diff": round(float(rel.median()), 8),
                    "max_rel_diff": round(float(rel.max()), 8),
                    "worst_day": None if not len(rel) else str(rel.idxmax()),
                }
        if not h1.empty and not d1.empty:
            sums = h1.groupby("session_date")["volume"].sum()
            v1d = d1.set_index("date")["volume"]
            j = pd.concat([sums.rename("v_1h"), v1d.rename("v_1d")], axis=1).dropna()
            if not j.empty:
                ratio = (j["v_1h"] / j["v_1d"].replace(0, np.nan)).replace([np.inf, -np.inf], np.nan)
                targeted[f"{sym}|1h_volume_vs_1d"] = {
                    "days": int(len(j)),
                    "ratio_median": round(float(ratio.median()), 6),
                    "days_within_2pct": int((abs(ratio - 1.0) <= 0.02).sum()),
                }
        if not h1.empty and not h4.empty and len(h1) > 5 and len(h4) > 5:
            per1 = h1.groupby("session_date").size()
            per4 = h4.groupby("session_date").size()
            mode1 = int(per1.mode().iloc[0]) if not per1.mode().empty else 0
            mode4 = int(per4.mode().iloc[0]) if not per4.mode().empty else 0
            complete = set(per1[per1 == mode1].index) & set(per4[per4 == mode4].index)
            h1c = h1[h1["session_date"].isin(complete)].assign(ts=pd.to_datetime(h1["date"]))
            h4c = h4[h4["session_date"].isin(complete)].assign(ts=pd.to_datetime(h4["date"]))
            f4 = h4c.sort_values("ts").groupby("session_date")["open"].first()
            f1 = h1c.sort_values("ts").groupby("session_date")["open"].first()
            l4 = h4c.sort_values("ts").groupby("session_date")["close"].last()
            l1 = h1c.sort_values("ts").groupby("session_date")["close"].last()
            jo = pd.concat([f4.rename("h4"), f1.rename("h1")], axis=1).dropna()
            jc = pd.concat([l4.rename("h4"), l1.rename("h1")], axis=1).dropna()
            targeted[f"{sym}|4h_vs_1h_complete_days"] = {
                "complete_days": int(len(complete)),
                "open_overlap": int(len(jo)),
                "open_max_abs_diff": float((jo["h4"] - jo["h1"]).abs().max()) if len(jo) else None,
                "close_overlap": int(len(jc)),
                "close_max_abs_diff": float((jc["h4"] - jc["h1"]).abs().max()) if len(jc) else None,
            }
    evidence["targeted_checks"] = targeted

    # manifest governance: is_latest must be unique per (symbol, interval, source) at least
    evidence["manifest_latest_summary"] = {
        "latest_rows": _sqlite_rows(
            "select symbol, interval, count(*) as latest_count from parquet_snapshot_manifests "
            "where is_latest=1 group by symbol, interval order by symbol, interval"
        ),
        "duplicate_latest": _sqlite_rows(
            "select symbol, interval, count(*) as latest_count from parquet_snapshot_manifests "
            "where is_latest=1 group by symbol, interval having count(*) > 1"
        ),
    }

    # ---- automated findings (evidence only; no product change) -----------
    f: list[dict] = []

    def add(code: str, severity: str, detail: str, data: dict | None = None) -> None:
        f.append({"code": code, "severity": severity, "detail": detail, "data": data or {}})

    for key, src in evidence["data_sources"].items():
        if src.get("available") and src.get("sha256_match") is False:
            add("SNAPSHOT_HASH_MISMATCH", "high", f"{key} 的 snapshot_sha256 与重算值不一致", src)
        if src.get("available") and src.get("manifest_row_count") != src.get("actual_rows"):
            add("MANIFEST_ROW_COUNT_MISMATCH", "high", f"{key} 清单行数与文件行数不一致", src)
    for key, s in evidence["series"].items():
        if not isinstance(s, dict) or not s:
            continue
        if s.get("duplicates"):
            add("DUPLICATE_TIMESTAMPS", "high", f"{key} 存在重复时间戳", s)
        if s.get("out_of_order"):
            add("OUT_OF_ORDER", "high", f"{key} 存在乱序", s)
        if s.get("bad_high") or s.get("bad_low") or s.get("bad_high_low"):
            add("OHLC_INVARIANT", "high", f"{key} OHLC 不变量被破坏", s)
        if s.get("nonpositive_price"):
            add("NONPOSITIVE_PRICE", "high", f"{key} 存在非正价格", s)
        if s.get("negative_volume"):
            add("NEGATIVE_VOLUME", "high", f"{key} 存在负成交量", s)
        if s.get("price_fields_null"):
            add("MISSING_PRICE", "high", f"{key} 存在空价格字段", s)
        if s.get("missing_count"):
            add("CALENDAR_GAPS", "medium", f"{key} 相对交易所日历缺 {s['missing_count']} 个交易日", s)
        if s.get("unclosed_rows"):
            add("UNCLOSED_BAR", "medium", f"{key} 含未收盘 bar", s)
        if s.get("session_window_violations"):
            mislabeled = any(
                k == key.replace("|4h", "|4h_vs_1d") and v.get("rows_per_day", 99) <= 1.2 and v.get("open_match_rel_le_1e-3", 0) >= 0.8
                for k, v in targeted.items()
                if k.startswith(key.split("|")[0])
            )
            add(
                "SESSION_WINDOW_VIOLATION",
                "low" if mislabeled else "medium",
                f"{key} 有 {s['session_window_violations']} 根 bar 的起止时间落在常规交易时段之外"
                + ("（已单独判定该 4h 序列实为日线，此处从轻）" if mislabeled else ""),
                s.get("session_violation_first"),
            )
        if s.get("local_to_bar_start_utc_mismatch"):
            add("TIMEZONE_MISMATCH", "high", f"{key} 本地时间与 bar_start_utc 不一致", s)
        if s.get("duration_minutes", {}).get("not_equal_interval"):
            add(
                "BAR_DURATION_MISMATCH",
                "info",
                f"{key} 有 {s['duration_minutes']['not_equal_interval']} 根 bar 时长不等于名义周期"
                "（多为收盘前最后一根按剩余时长截断，属常见约定，需下游知晓）",
                s.get("duration_minutes"),
            )

    for key, t in targeted.items():
        if (
            key.endswith("|4h_vs_1d")
            and t.get("rows_per_day", 99) <= 1.2
            and t.get("open_match_rel_le_1e-3", 0) >= 0.8
            and t.get("close_match_rel_le_1e-3", 0) >= 0.8
            and 0.98 <= t.get("volume_ratio_median", 0) <= 1.02
        ):
            add(
                "FOUR_HOUR_SERIES_IS_DAILY",
                "high",
                f"{key.split('|')[0]} 的 4h 快照每天只有 {t['rows_per_day']} 根，且与 1d 逐日 OHLCV 基本相同"
                f"（open 匹配 {t['open_match_rel_le_1e-3']:.0%}、close 匹配 {t['close_match_rel_le_1e-3']:.0%}、量比 {t['volume_ratio_median']}），"
                "是把日线标成 4h，不能当作 4 小时周期使用",
                t,
            )
        if key.endswith("|1h_volume_vs_1d") and abs(t["ratio_median"] - 1.0) > 0.02:
            add(
                "INTRADAY_VOLUME_MISMATCH",
                "medium",
                f"{key.split('|')[0]} 的 1h 成交量按日累计 / 日线成交量 中位 {t['ratio_median']}，"
                f"仅 {t['days_within_2pct']}/{t['days']} 天在 ±2% 内",
                t,
            )
        if key.endswith("|4h_vs_1h_complete_days") and t["complete_days"] >= 10 and (t["close_max_abs_diff"] or 0) > 0.2:
            add(
                "CROSS_INTERVAL_INCONSISTENT",
                "medium",
                f"{key.split('|')[0]} 的 4h 与 1h 完整交易日 OHLC 不一致：open 最大差 {t['open_max_abs_diff']}，close 最大差 {t['close_max_abs_diff']}",
                t,
            )

    for key, src in evidence["data_sources"].items():
        if not src.get("available"):
            continue
        if src.get("actual_rows", 0) < 10:
            add(
                "FOUR_HOUR_SERIES_INSUFFICIENT",
                "medium",
                f"{key} 只有 {src['actual_rows']} 根 bar，不能作为该周期的有效样本",
                {k: src.get(k) for k in ("actual_rows", "bar_start_utc", "bar_end_utc", "dataset_version")},
            )
        lag = src.get("fetched_lag_hours_vs_bar_end")
        if lag is not None and lag < 0:
            add(
                "SNAPSHOT_FETCHED_BEFORE_BAR_END",
                "high",
                f"{key} 的 fetched_at_utc 早于 bar_end_utc {abs(lag):.3f} 小时，最后一根 bar 在抓取时不可能已形成，却被标 closed=True",
                {k: src.get(k) for k in ("bar_end_utc", "fetched_at_utc", "quality", "allow_formal_signals")},
            )

    for sym, q in evidence["quotes"].items():
        age = q.get("age_hours_vs_audit")
        if age is not None and age > 24:
            add(
                "QUOTE_STALE",
                "high" if str(q.get("quality_status")) == "REALTIME" else "medium",
                f"{sym} 报价 updated_at={q.get('updated_at')}，距核验时刻 {age} 小时；quality_status={q.get('quality_status')}",
                {k: q.get(k) for k in ("price", "quality_status", "updated_at", "age_hours_vs_audit", "last_1d_date")},
            )

    for key, t in targeted.items():
        if key.endswith("|1h_open_vs_1d_open") and t.get("median_rel_diff", 0) > 1e-4:
            add(
                "OPEN_PRICE_CROSS_SERIES_MISMATCH",
                "medium",
                f"{key.split('|')[0]} 的 1h 首根开盘（原始）与日线开盘（复权）中位相对差 {t['median_rel_diff']}，最大 {t['max_rel_diff']}（{t['worst_day']}）",
                t,
            )

    for ind in evidence["indicators"]:
        if "error" in ind:
            add("INDICATOR_COMPARE_ERROR", "medium", f"{ind['series']} 指标对比失败：{ind['error']}", {})
            continue
        ema = ind.get("EMA20_vs_source") or {}
        rsi = ind.get("RSI14_conventional_vs_source") or {}
        rsi_replica = ind.get("RSI14_source_formula_replica_vs_source") or {}
        atr = ind.get("ATR14_vs_source") or {}
        if ema.get("max_abs") is not None and ema["max_abs"] > 1e-9:
            add("EMA_MISMATCH", "high", f"{ind['series']} EMA20 与真源最大绝对误差 {ema['max_abs']}", ema)
        if atr.get("max_abs") is not None and atr["max_abs"] > 1e-9:
            add("ATR_MISMATCH", "high", f"{ind['series']} ATR14 与真源最大绝对误差 {atr['max_abs']}", atr)
        if rsi_replica.get("max_abs") not in (None, 0.0):
            add("RSI_REPLICA_MISMATCH", "high", f"{ind['series']} 按仓库公式独立复写 RSI 仍与真源不一致：{rsi_replica['max_abs']}", rsi_replica)
        if rsi.get("max_abs") is not None and rsi["max_abs"] > 1e-6:
            add(
                "RSI_SEED_CONVENTION",
                "medium",
                f"{ind['series']}：教科书 Wilder（SMA 种子）与真源 RSI14 前段最大差 {rsi['max_abs']:.4f} 点；"
                "按仓库公式独立复写则误差 0，说明差异来自种子约定（真源用 ewm 递推，不是 SMA 种子），长序列会收敛",
                {"conventional_wilder": rsi, "source_formula_replica": rsi_replica},
            )

    for key, a in evidence["adjustment"].items():
        if key.endswith("_1d_adjusted_vs_1h_raw") and a.get("rel_diff_median", 0) > 1e-4:
            add(
                "CROSS_SERIES_ADJUSTMENT_MISMATCH",
                "medium",
                f"{key.split('_')[0]} 的日线收盘（复权）与 1h 原始收盘中位相对差 {a['rel_diff_median']:.6f}，最大区间 {a['ratio_min']}..{a['ratio_max']}；"
                "同一标的不同周期价格口径不一致，跨周期信号会看到不同价位",
                a,
            )

    for sym, entry in evidence["cross_checks"].items():
        adj = entry.get("1d_adj_close") or {}
        if adj.get("rows_with_adj") and adj.get("rows_adj_differs") == 0:
            add(
                "ADJ_CLOSE_NOT_SEPARATE",
                "low",
                f"{sym} 的 adj_close 与 close 全量相同（{adj['rows_with_adj']} 行），存储层没有保留“原始价 vs 复权价”的对照，复权因子无法从数据中独立复核",
                adj,
            )

    for row in evidence["manifest_latest_summary"]["duplicate_latest"]:
        add(
            "MULTIPLE_LATEST_MANIFESTS",
            "medium",
            f"{row['symbol']}|{row['interval']} 同时存在 {row['latest_count']} 个 is_latest=1 快照，latest 指针不唯一",
            row,
        )

    severity_order = {"high": 0, "medium": 1, "low": 2, "info": 3}
    f.sort(key=lambda x: (severity_order.get(x["severity"], 9), x["code"]))
    evidence["findings"] = f

    out_path = HERE / "s2b_data_audit_evidence.json"
    out_path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({"evidence_path": str(out_path), "series": list(evidence["series"]), "findings": len(f)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
