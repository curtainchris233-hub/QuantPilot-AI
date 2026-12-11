#!/usr/bin/env python3
"""S2-B live cross-check (read-only, network): compare persisted samples with live provider feeds.

Checks:
1. US daily 1d (NVDA/SPY) vs Yahoo chart 5d daily; US 1h vs Yahoo 5d hourly (last session).
2. HK/CN daily 1d vs Tencent qfq daily kline (overlapping days).
3. BTC-USDT 1h/4h vs OKX public candles (overlapping timestamps).
4. Persisted quote rows vs live quotes (staleness / drift).

Writes `s2b_live_crosscheck.json`. Does not modify product code or persisted data.
Networks calls are best-effort: failures are recorded, never silently ignored.
"""

from __future__ import annotations

import json
import sqlite3
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
DB = REPO / "backend" / "data" / "quantpilot.db"
PARQUET_ROOT = REPO / "backend" / "data" / "r2_local" / "market_parquet"
NOW = datetime.now(timezone.utc)
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"


def http_json(url: str, timeout: int = 10, encoding: str = "utf-8"):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode(encoding, errors="replace"))


def http_text(url: str, timeout: int = 10, encoding: str = "gbk") -> str:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode(encoding, errors="replace")


def sqlite_rows(sql: str, args: tuple = ()) -> list[dict]:
    con = sqlite3.connect(str(DB))
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA query_only=ON")
        return [dict(r) for r in con.execute(sql, args)]
    finally:
        con.close()


def d1(symbol: str) -> dict[str, dict]:
    rows = sqlite_rows(
        "select date, open, high, low, close, volume from historical_bars where symbol=? order by date",
        (symbol,),
    )
    return {str(r["date"]): r for r in rows}


def snapshot(symbol: str, interval: str):
    row = sqlite_rows(
        "select * from parquet_snapshot_manifests where symbol=? and interval=? and is_latest=1 order by id desc limit 1",
        (symbol, interval),
    )
    if not row:
        return {}, []
    m = row[0]
    import pyarrow.parquet as pq

    path = PARQUET_ROOT / str(m["immutable_snapshot_relpath"])
    if not path.exists():
        return m, []
    df = pq.read_table(path).to_pandas()
    return m, [r for r in df.to_dict("records")]


def yahoo_chart(ticker: str, interval: str, range_: str):
    url = (
        f"https://query2.finance.yahoo.com/v8/finance/chart/{ticker}"
        f"?range={range_}&interval={interval}&includePrePost=false&events=div%2Csplits"
    )
    data = http_json(url)
    res = (data.get("chart") or {}).get("result") or []
    if not res:
        raise RuntimeError(f"Yahoo empty result for {ticker}: {str(data)[:200]}")
    r = res[0]
    tz = ZoneInfo(r["meta"]["exchangeTimezoneName"])
    out = []
    for i, ts in enumerate(r.get("timestamp") or []):
        q = r["indicators"]["quote"][0]
        out.append(
            {
                "ts": int(ts),
                "local": datetime.fromtimestamp(int(ts), tz).isoformat(),
                "open": q["open"][i],
                "high": q["high"][i],
                "low": q["low"][i],
                "close": q["close"][i],
                "volume": q["volume"][i],
            }
        )
    return {"meta": r["meta"], "bars": out}


def tencent_daily(code: str, count: int = 20):
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={code},day,,,{count},qfq"
    if code.startswith("hk"):
        url = f"https://web.ifzq.gtimg.cn/appstock/app/hkfqkline/get?param={code},day,,,{count},qfq"
    if code.startswith("us"):
        url = f"https://web.ifzq.gtimg.cn/appstock/app/usfqkline/get?param={code},day,,,{count},qfq"
    data = http_json(url)
    node = (data.get("data") or {}).get(code) or {}
    rows = node.get("qfqday") or node.get("day") or []
    out = []
    for r in rows:
        if len(r) < 6:
            continue
        out.append({"date": r[0], "open": float(r[1]), "close": float(r[2]), "high": float(r[3]), "low": float(r[4]), "volume": float(r[5])})
    return out


def okx_candles(inst: str, bar: str, after_ms: int | None = None, limit: int = 100):
    url = f"https://www.okx.com/api/v5/market/candles?instId={inst}&bar={bar}&limit={limit}"
    if after_ms:
        url += f"&after={after_ms}"
    data = http_json(url)
    rows = []
    for r in data.get("data") or []:
        rows.append(
            {
                "ts": int(r[0]),
                "open": float(r[1]),
                "high": float(r[2]),
                "low": float(r[3]),
                "close": float(r[4]),
                "volume": float(r[5]),
                "confirm": r[8],
            }
        )
    return rows


def _cmp(a: float, b: float) -> float:
    return abs(float(a) - float(b)) / max(abs(float(b)), 1e-12)


def main() -> None:
    report: dict = {"generated_at_utc": NOW.isoformat(), "checks": {}, "quotes": {}, "errors": []}

    # 1) US daily + 1h vs Yahoo
    for sym in ("NVDA", "SPY"):
        try:
            y = yahoo_chart(sym, "1d", "5d")
            persisted = d1(sym)
            rows = []
            for b in y["bars"]:
                day = b["local"][:10]
                if day in persisted:
                    p = persisted[day]
                    rows.append(
                        {
                            "date": day,
                            "live_open": b["open"],
                            "mine_open": p["open"],
                            "live_close": b["close"],
                            "mine_close": p["close"],
                            "live_volume": b["volume"],
                            "mine_volume": p["volume"],
                            "close_rel_diff": round(_cmp(b["close"], p["close"]), 8),
                            "open_rel_diff": round(_cmp(b["open"], p["open"]), 8),
                        }
                    )
            report["checks"][f"{sym}|1d_vs_yahoo"] = {
                "live_last_dates": [b["local"][:10] for b in y["bars"]],
                "overlap": rows,
                "max_close_rel_diff": max((r["close_rel_diff"] for r in rows), default=None),
            }
            yh = yahoo_chart(sym, "1h", "5d")
            _, snap = snapshot(sym, "1h")
            snap_by_local = {str(r["date"]): r for r in snap}
            rows = []
            for b in yh["bars"]:
                key = b["local"][:16].replace("T", " ")
                # persisted local label is "YYYY-MM-DD HH:MM"
                if key in snap_by_local:
                    p = snap_by_local[key]
                    rows.append(
                        {
                            "label": key,
                            "live_close": b["close"],
                            "mine_close": p["close"],
                            "close_rel_diff": round(_cmp(b["close"], p["close"]), 8),
                            "live_volume": b["volume"],
                            "mine_volume": p["volume"],
                        }
                    )
            report["checks"][f"{sym}|1h_vs_yahoo"] = {
                "live_last_labels": [b["local"][:16].replace("T", " ") for b in yh["bars"]],
                "overlap_bars": len(rows),
                "max_close_rel_diff": max((r["close_rel_diff"] for r in rows), default=None),
                "sample": rows[:8] + rows[-8:] if rows else [],
            }
        except Exception as exc:  # record, never hide
            report["errors"].append({"check": f"{sym}|yahoo", "error": repr(exc)})

    # 2) HK/CN daily vs Tencent
    for sym, code in (("0700.HK", "hk" + "00700"), ("600519.SH", "sh" + "600519")):
        try:
            live = tencent_daily(code, 20)
            persisted = d1(sym)
            rows = []
            for r in live:
                if r["date"] in persisted:
                    p = persisted[r["date"]]
                    rows.append(
                        {
                            "date": r["date"],
                            "live_close": r["close"],
                            "mine_close": p["close"],
                            "close_rel_diff": round(_cmp(r["close"], p["close"]), 8),
                            "live_volume": r["volume"],
                            "mine_volume": p["volume"],
                            "volume_ratio": round(float(r["volume"]) / max(float(p["volume"]), 1e-12), 8),
                        }
                    )
            report["checks"][f"{sym}|1d_vs_tencent"] = {
                "live_last_date": live[-1]["date"] if live else None,
                "overlap": rows,
                "max_close_rel_diff": max((x["close_rel_diff"] for x in rows), default=None),
            }
        except Exception as exc:
            report["errors"].append({"check": f"{sym}|tencent", "error": repr(exc)})

    # 3) BTC 1h/4h vs OKX live
    try:
        _, snap1 = snapshot("BTC-USDT", "1h")
        # persisted window ends 2026-12-09T10:00Z; fetch 100 hourly candles before that + 48 after
        end_ts = int(datetime.fromisoformat("2026-12-09T11:00:00+00:00").timestamp() * 1000)
        live = {r["ts"]: r for r in okx_candles("BTC-USDT", "1H", after_ms=end_ts, limit=100)}
        rows = []
        for p in snap1:
            ts = int(datetime.fromisoformat(str(p["bar_start_utc"]).replace("Z", "+00:00")).timestamp() * 1000)
            if ts in live and live[ts]["confirm"] == "1":
                r = live[ts]
                rows.append(
                    {
                        "start_utc": p["bar_start_utc"],
                        "close_rel_diff": round(_cmp(r["close"], p["close"]), 10),
                        "open_rel_diff": round(_cmp(r["open"], p["open"]), 10),
                        "volume_rel_diff": round(_cmp(r["volume"], p["volume"]), 10),
                        "exact": abs(r["close"] - float(p["close"])) < 1e-9
                        and abs(r["open"] - float(p["open"])) < 1e-9
                        and abs(r["volume"] - float(p["volume"])) < 1e-6,
                    }
                )
        report["checks"]["BTC-USDT|1h_vs_okx"] = {
            "overlap_bars": len(rows),
            "exact_bars": int(sum(1 for r in rows if r["exact"])),
            "max_close_rel_diff": max((r["close_rel_diff"] for r in rows), default=None),
            "sample": rows[:5],
        }
        _, snap4 = snapshot("BTC-USDT", "4h")
        live4 = {r["ts"]: r for r in okx_candles("BTC-USDT", "4H", after_ms=end_ts, limit=100)}
        rows4 = []
        for p in snap4:
            ts = int(datetime.fromisoformat(str(p["bar_start_utc"]).replace("Z", "+00:00")).timestamp() * 1000)
            if ts in live4 and live4[ts]["confirm"] == "1":
                r = live4[ts]
                rows4.append(
                    {
                        "start_utc": p["bar_start_utc"],
                        "open_rel_diff": round(_cmp(r["open"], p["open"]), 10),
                        "close_rel_diff": round(_cmp(r["close"], p["close"]), 10),
                        "volume_rel_diff": round(_cmp(r["volume"], p["volume"]), 10),
                    }
                )
        report["checks"]["BTC-USDT|4h_vs_okx"] = {
            "overlap_bars": len(rows4),
            "max_close_rel_diff": max((r["close_rel_diff"] for r in rows4), default=None),
            "sample": rows4[:5],
        }
    except Exception as exc:
        report["errors"].append({"check": "BTC|okx", "error": repr(exc)})

    # 4) quotes: persisted vs live
    tencent_codes = {"NVDA": "usNVDA", "SPY": "usSPY", "0700.HK": "hk00700", "600519.SH": "sh" + "600519"}
    persisted_quotes = {q["symbol"]: q for q in sqlite_rows(
        "select symbol, price, updated_at, quality_status from stock_quotes where symbol in ('NVDA','SPY','0700.HK','600519.SH','BTC-USDT')"
    )}
    try:
        okx = http_json("https://www.okx.com/api/v5/market/ticker?instId=BTC-USDT")
        live_price = float(okx["data"][0]["last"])
        p = persisted_quotes.get("BTC-USDT", {})
        report["quotes"]["BTC-USDT"] = {
            "persisted_price": p.get("price"),
            "persisted_updated_at": p.get("updated_at"),
            "live_price": live_price,
            "drift_pct": round((live_price / float(p["price"]) - 1) * 100, 4) if p.get("price") else None,
        }
    except Exception as exc:
        report["errors"].append({"check": "quote|BTC", "error": repr(exc)})
    for sym, code in tencent_codes.items():
        try:
            text = http_text(f"https://qt.gtimg.cn/q={code}")
            payload = text.split('"', 2)[1] if '"' in text else text
            parts = payload.split("~")
            # tencent quote layout: [1]=name [2]=code [3]=last [4]=prev_close [5]=open [30]=timestamp
            live_price = float(parts[3])
            live_ts = parts[30] if len(parts) > 30 else None
            p = persisted_quotes.get(sym, {})
            report["quotes"][sym] = {
                "persisted_price": p.get("price"),
                "persisted_updated_at": p.get("updated_at"),
                "live_price": live_price,
                "live_ts": live_ts,
                "drift_pct": round((live_price / float(p["price"]) - 1) * 100, 4) if p.get("price") else None,
            }
        except Exception as exc:
            report["errors"].append({"check": f"quote|{sym}", "error": repr(exc)})

    # 5) bar-store freshness vs live provider dates
    lag = {}
    us_live_last = None
    try:
        us_live_last = report["checks"]["NVDA|1d_vs_yahoo"]["live_last_dates"][-1]
    except Exception:
        pass
    for sym, live_last, persisted_last in (
        ("NVDA", us_live_last, max(d1("NVDA").keys()) if d1("NVDA") else None),
        ("SPY", us_live_last, max(d1("SPY").keys()) if d1("SPY") else None),
        ("0700.HK", (report["checks"].get("0700.HK|1d_vs_tencent") or {}).get("live_last_date"), max(d1("0700.HK").keys())),
        ("600519.SH", (report["checks"].get("600519.SH|1d_vs_tencent") or {}).get("live_last_date"), max(d1("600519.SH").keys())),
        ("BTC-USDT", "2026-12-11 06:00 UTC (1h live)", max(d1("BTC-USDT").keys())),
    ):
        try:
            miss = 0
            if live_last and len(str(live_last)) == 10 and persisted_last:
                from datetime import date, timedelta

                d0 = date.fromisoformat(persisted_last) + timedelta(days=1)
                d1_ = date.fromisoformat(str(live_last))
                cur = d0
                while cur <= d1_:
                    if cur.weekday() < 5 or sym == "BTC-USDT":
                        miss += 1
                    cur += timedelta(days=1)
            lag[sym] = {"persisted_last_1d": persisted_last, "live_last_1d": live_last, "calendar_days_between": miss}
        except Exception as exc:
            lag[sym] = {"persisted_last_1d": persisted_last, "live_last_1d": live_last, "error": repr(exc)}
    report["bar_store_lag"] = lag

    out = HERE / "s2b_live_crosscheck.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({"path": str(out), "checks": list(report["checks"]), "quotes": list(report["quotes"]), "errors": report["errors"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
