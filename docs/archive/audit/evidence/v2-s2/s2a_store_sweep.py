#!/usr/bin/env python3
"""S2-A 只读存储巡检：Parquet 分组契约快检 + 1d 全库契约健康 + 会话新鲜度。

只读 backend/data。输出 s2a_store_sweep.json。
运行（仓库根目录）：
    backend/.venv/bin/python docs/audit/evidence/v2-s2/s2a_store_sweep.py
"""

from __future__ import annotations

import glob
import json
import os
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

REPO_ROOT = Path(__file__).resolve().parents[4]
BACKEND = REPO_ROOT / "backend"
DB_PATH = BACKEND / "data" / "quantpilot.db"
PARQUET_ROOT = BACKEND / "data" / "r2_local" / "market_parquet"
OUT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BACKEND))

from data_gateway.bar_contract import audit_bars  # noqa: E402
from services.market_calendar import previous_session, session_close_utc  # noqa: E402


def parquet_groups() -> List[Dict[str, Any]]:
    groups: List[Dict[str, Any]] = []
    for market_dir in sorted(PARQUET_ROOT.glob("market=*")):
        market = market_dir.name.split("=", 1)[1]
        for inst_dir in sorted(market_dir.glob("instrument=*")):
            instrument_id = inst_dir.name.split("=", 1)[1]
            symbol = instrument_id.split("_", 2)[-1]
            for iv_dir in sorted(inst_dir.glob("interval=*")):
                interval = iv_dir.name.split("=", 1)[1]
                for src_dir in sorted(iv_dir.glob("source=*")):
                    source = src_dir.name.split("=", 1)[1]
                    for adj_dir in sorted(src_dir.glob("adjustment=*")):
                        adjustment = adj_dir.name.split("=", 1)[1]
                        files = sorted(glob.glob(str(adj_dir / "**" / "*.parquet"), recursive=True))
                        if not files:
                            continue
                        groups.append(
                            {
                                "market": market,
                                "instrument_id": instrument_id,
                                "symbol": symbol,
                                "interval": interval,
                                "source": source,
                                "adjustment": adjustment,
                                "files": [str(Path(f).relative_to(REPO_ROOT)) for f in files],
                            }
                        )
    return groups


def check_group(group: Dict[str, Any], pd) -> Dict[str, Any]:
    frames = [pd.read_parquet(f) for f in group["files"]]
    df = pd.concat(frames, ignore_index=True)
    sort_col = "bar_start_utc" if "bar_start_utc" in df.columns else "date"
    df = df.sort_values(sort_col).reset_index(drop=True)
    bars = df.to_dict("records")
    audit = audit_bars(bars, interval=group["interval"], symbol=group["symbol"])
    dates = [str(x)[:19] for x in df["date"].tolist()]
    closed = Counter(str(v) for v in df["closed"].tolist()) if "closed" in df.columns else Counter()
    quality = Counter(str(v) for v in df["quality"].tolist()) if "quality" in df.columns else Counter()
    fetched = str(df["fetched_at_utc"].max()) if "fetched_at_utc" in df.columns else None
    return {
        **{k: group[k] for k in ("market", "symbol", "instrument_id", "interval", "source", "adjustment")},
        "files": group["files"],
        "rows": len(df),
        "first_date": dates[0] if dates else None,
        "last_date": dates[-1] if dates else None,
        "dataset_versions": sorted(set(str(v) for v in df["dataset_version"].tolist()))[:5]
        if "dataset_version" in df.columns
        else [],
        "fetched_at_latest": fetched,
        "closed_values": dict(closed),
        "quality_values": dict(quality),
        "zero_volume_bars": int((df["volume"] == 0).sum()) if "volume" in df.columns else None,
        "audit_ok": bool(audit.get("ok")),
        "audit_errors": [
            {"code": i["code"], "detail": str(i.get("detail"))[:160]}
            for i in audit.get("issues", [])
            if i.get("severity") == "error"
        ],
        "audit_warnings": [i["code"] for i in audit.get("issues", []) if i.get("severity") == "warn"],
    }


def daily_universe_health() -> Dict[str, Any]:
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        symbols = [
            r[0]
            for r in con.execute(
                "select symbol from historical_bars where interval='1d' group by symbol having count(*) >= 50"
            )
        ]
        by_symbol: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for sym in symbols:
            rows = con.execute(
                "select date,is_closed,open,high,low,close,volume from historical_bars where symbol=? and interval='1d' order by date",
                (sym,),
            ).fetchall()
            by_symbol[sym] = [
                {"date": r[0], "closed": bool(r[1]), "open": r[2], "high": r[3], "low": r[4],
                 "close": r[5], "volume": r[6]}
                for r in rows
            ]
        code_counter: Counter = Counter()
        bad: List[Dict[str, Any]] = []
        for sym, bars in by_symbol.items():
            audit = audit_bars(bars, interval="1d", symbol=sym)
            errors = [i for i in audit.get("issues", []) if i.get("severity") == "error"]
            for e in errors:
                code_counter[e["code"]] += 1
            if errors:
                bad.append({"symbol": sym, "rows": len(bars), "codes": sorted({e["code"] for e in errors})[:6],
                            "first": bars[0]["date"], "last": bars[-1]["date"]})
        return {
            "symbols_checked": len(symbols),
            "error_code_counts": dict(code_counter),
            "symbols_with_errors": len(bad),
            "worst": sorted(bad, key=lambda x: x["rows"], reverse=True)[:15],
        }
    finally:
        con.close()


def freshness(now: datetime) -> Dict[str, Any]:
    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        last = {}
        for mkt, syms in {
            "US": ["NVDA", "SPY"],
            "HK": ["0700.HK"],
            "CN": ["600519.SH"],
            "CRYPTO": ["BTC-USDT", "LINK-USDT"],
        }.items():
            for sym in syms:
                row = con.execute(
                    "select max(date), max(updated_at) from historical_bars where symbol=? and interval='1d'", (sym,)
                ).fetchone()
                last[sym] = {"last_date": row[0], "last_updated_at": row[1], "market": mkt}
        out: Dict[str, Any] = {"now_utc": now.isoformat(), "markets": {}, "symbols": last}
        for mkt in ("US", "HK", "CN", "CRYPTO"):
            today = now.date()
            if mkt == "CRYPTO":
                expected = (today - timedelta(days=1)).isoformat()
                out["markets"][mkt] = {"expected_last_completed_daily": expected, "calendar": "24x7"}
                continue
            cand = previous_session(mkt, today)
            if cand is None:
                continue
            close_utc = session_close_utc(mkt, cand)
            if close_utc and close_utc > now:
                cand = previous_session(mkt, cand, inclusive=False)
                close_utc = session_close_utc(mkt, cand) if cand else None
            out["markets"][mkt] = {
                "expected_last_completed_daily": cand.isoformat() if cand else None,
                "expected_session_close_utc": close_utc.isoformat() if close_utc else None,
            }
        return out
    finally:
        con.close()


def main() -> None:
    import pandas as pd

    result: Dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "generator": "docs/audit/evidence/v2-s2/s2a_store_sweep.py",
        "parquet_groups": [],
        "daily_universe": daily_universe_health(),
        "freshness": freshness(datetime.now(timezone.utc)),
    }
    for group in parquet_groups():
        try:
            result["parquet_groups"].append(check_group(group, pd))
        except Exception as exc:  # pragma: no cover - corrupt file reporting
            result["parquet_groups"].append({**group, "error": f"{type(exc).__name__}: {exc}"})

    out = OUT_DIR / "s2a_store_sweep.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {out.relative_to(REPO_ROOT)}")
    bad = [g for g in result["parquet_groups"] if not g.get("audit_ok")]
    print(f"parquet groups: {len(result['parquet_groups'])}, failing contract: {len(bad)}")
    for g in bad:
        print("  FAIL", g["market"], g["symbol"], g["interval"], g["source"][:10], g["rows"],
              [e["code"] for e in g.get("audit_errors", [])])
    print("daily universe:", json.dumps(result["daily_universe"], ensure_ascii=False)[:400])
    print("freshness:", json.dumps(result["freshness"]["markets"], ensure_ascii=False))


if __name__ == "__main__":
    main()
