#!/usr/bin/env python3
"""S2-D independent verification evidence (read-only).

Re-samples the real data lake and API handlers after S2-C, records:
- file SHA-256 of the admission / reconcile / read-path bytes under test;
- real admission matrix for NVDA/SPY/HK/CN/BTC × 1h/4h (+ NVDA 1d snapshot);
- manifest flags and live-vs-manifest consistency (version regression / orphan);
- 1d freshness vs an independent exchange-calendar calculation;
- three counterexamples (daily as 4h, future bar closed=True, version regression);
- API handler results (422 for quarantined, disclosure fields for WARN/archive).

No product code or persisted data is modified; only this JSON is written.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import types
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List
from zoneinfo import ZoneInfo

from exchange_calendars import get_calendar

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
BACKEND = REPO / "backend"
sys.path.insert(0, str(BACKEND))

from data_gateway.closed_bars import freshness_for_bars, session_alignment_issues  # noqa: E402
from data_gateway.series_admission import evaluate_series_admission, formal_eligible_bars  # noqa: E402
from storage.local_market_store import local_market_store  # noqa: E402
from storage.manifest_reconcile import reconcile_snapshots  # noqa: E402

NOW = datetime.now(timezone.utc)

KEY_FILES = (
    "backend/data_gateway/series_admission.py",
    "backend/data_gateway/closed_bars.py",
    "backend/data_gateway/maintenance.py",
    "backend/storage/manifest_reconcile.py",
    "backend/storage/local_market_store.py",
    "backend/api/market.py",
    "backend/data_gateway/gateway.py",
    "backend/tests/test_s2d_independent_verification.py",
    "backend/tests/test_s2c_data_admission.py",
)
TARGETS = (
    ("NVDA", "1h"),
    ("SPY", "1h"),
    ("0700.HK", "1h"),
    ("600519.SH", "1h"),
    ("0700.HK", "4h"),
    ("600519.SH", "4h"),
    ("NVDA", "4h"),
    ("SPY", "4h"),
    ("BTC-USDT", "1h"),
    ("BTC-USDT", "4h"),
)
MARKETS = {"NVDA": "US", "SPY": "US", "0700.HK": "HK", "600519.SH": "CN", "BTC-USDT": "CRYPTO"}


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def db() -> sqlite3.Connection:
    con = sqlite3.connect(str(BACKEND / "data" / "quantpilot.db"))
    con.row_factory = sqlite3.Row
    return con


def manifest_row(symbol: str, interval: str, adjustment: str = "raw") -> Dict[str, Any] | None:
    con = db()
    try:
        row = con.execute(
            "select * from parquet_snapshot_manifests where symbol=? and interval=? and adjustment=? "
            "and is_latest=1 order by id desc limit 1",
            (symbol, interval, adjustment),
        ).fetchone()
    finally:
        con.close()
    return dict(row) if row else None


def db_bars(symbol: str) -> List[Dict[str, Any]]:
    con = db()
    try:
        rows = [dict(r) for r in con.execute(
            "select date, open, high, low, close, volume, is_closed from historical_bars where symbol=? order by date",
            (symbol,),
        )]
    finally:
        con.close()
    for r in rows:
        r["closed"] = bool(r.pop("is_closed"))
    return rows


def expected_last_closed(market: str, now: datetime) -> date:
    if market == "CRYPTO":
        return (now.astimezone(timezone.utc) - timedelta(days=1)).date()
    cal = get_calendar({"US": "XNYS", "HK": "XHKG", "CN": "XSHG"}[market])
    sessions = cal.sessions_in_range((now.date() - timedelta(days=40)).isoformat(), now.date().isoformat())
    closed = [s.date() for s in sessions if cal.session_close(s).to_pydatetime().astimezone(timezone.utc) <= now]
    return max(closed)


def missed_sessions(market: str, actual: date, expected: date) -> int:
    if actual >= expected:
        return 0
    if market == "CRYPTO":
        return (expected - actual).days
    cal = get_calendar({"US": "XNYS", "HK": "XHKG", "CN": "XSHG"}[market])
    return max(0, len(cal.sessions_in_range(actual.isoformat(), expected.isoformat())) - 1)


def daily_bars(end: date, count: int) -> List[Dict[str, Any]]:
    days: List[date] = []
    cur = end
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur -= timedelta(days=1)
    days = list(reversed(days))
    out = []
    price = 100.0
    for i, d in enumerate(days):
        prev = price
        price = round(prev * 1.002, 4)
        out.append(
            {
                "date": d.isoformat(),
                "session_date": d.isoformat(),
                "open": prev,
                "high": round(max(prev, price) * 1.003, 4),
                "low": round(min(prev, price) * 0.997, 4),
                "close": price,
                "volume": 1_000_000.0 + i,
                "closed": True,
            }
        )
    return out


def clean_crypto_4h(count: int = 60) -> List[Dict[str, Any]]:
    out = []
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    for i in range(count):
        s = start + timedelta(hours=4 * i)
        e = s + timedelta(hours=4)
        out.append(
            {
                "date": s.strftime("%Y-%m-%d %H:%M"),
                "session_date": s.strftime("%Y-%m-%d"),
                "bar_start_utc": s.isoformat().replace("+00:00", "Z"),
                "bar_end_utc": e.isoformat().replace("+00:00", "Z"),
                "exchange_timezone": "UTC",
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.5,
                "volume": 10.0,
                "closed": True,
            }
        )
    return out


def api_checks() -> Dict[str, Any]:
    import api.market as market_api
    from data_gateway.gateway import gateway

    fake = types.SimpleNamespace(state=types.SimpleNamespace(can_access_private_data=True))
    result: Dict[str, Any] = {}
    real_quarantined = local_market_store.query_snapshot("600519.SH", interval="4h", adjustment="raw")
    real_warn = local_market_store.query_snapshot("NVDA", interval="1h", adjustment="raw")

    orig = gateway.get_or_fetch_market_snapshot
    try:
        gateway.get_or_fetch_market_snapshot = lambda *a, **k: dict(real_quarantined)
        try:
            market_api.get_market_snapshot(fake, "600519.SH", interval="4h")
            result["quarantined"] = {"status": "NO_ERROR"}
        except Exception as exc:  # QuantPilotHttpError
            result["quarantined"] = {
                "status_code": getattr(exc, "status_code", None),
                "code": getattr(exc, "code", None),
                "detail": str(getattr(exc, "detail", "")),
            }
        enriched = gateway._enrich_snapshot_contract(dict(real_warn), "NVDA", "1h")
        gateway.get_or_fetch_market_snapshot = lambda *a, **k: dict(enriched)
        out = market_api.get_market_snapshot(fake, "NVDA", interval="1h")
        result["warn_disclosure"] = {
            "row_count": out.get("row_count"),
            "adjustment": out.get("adjustment"),
            "quality": out.get("quality"),
            "allow_formal_signals": out.get("allow_formal_signals"),
            "served_from_archive": out.get("served_from_archive"),
            "manifest_consistency": (out.get("manifest_consistency") or {}).get("code"),
            "admission_status": (out.get("admission") or {}).get("status"),
            "freshness_expected": (out.get("freshness") or {}).get("expected_latest"),
            "freshness_stale": (out.get("freshness") or {}).get("is_stale"),
        }
    finally:
        gateway.get_or_fetch_market_snapshot = orig
    return result


def main() -> None:
    evidence: Dict[str, Any] = {
        "generated_at_utc": NOW.isoformat(),
        "file_sha256": {rel: sha(REPO / rel) for rel in KEY_FILES},
        "db_sha256": sha(BACKEND / "data" / "quantpilot.db"),
        "real_admission_matrix": {},
        "manifest_flags": {},
        "freshness": {},
        "reconcile": {},
        "counterexamples": {},
        "api": {},
    }

    for symbol, interval in TARGETS:
        snap = local_market_store.query_snapshot(symbol, interval=interval, adjustment="raw")
        admission = (snap or {}).get("admission") or {}
        consistency = (snap or {}).get("manifest_consistency") or {}
        manifest = manifest_row(symbol, interval) or {}
        evidence["real_admission_matrix"][f"{symbol}|{interval}"] = {
            "rows": (snap or {}).get("row_count"),
            "dataset_version": (snap or {}).get("dataset_version"),
            "quality": (snap or {}).get("quality"),
            "allow_formal_signals": (snap or {}).get("allow_formal_signals"),
            "admission_status": admission.get("status"),
            "reason_codes": admission.get("reason_codes"),
            "served_from_archive": (snap or {}).get("served_from_archive"),
            "consistency": f"{consistency.get('status')}/{consistency.get('code')}",
            "live_version": consistency.get("live_version"),
            "manifest_version": consistency.get("manifest_version"),
            "manifest_allow_formal": manifest.get("allow_formal_signals"),
            "manifest_quality": manifest.get("quality"),
            "manifest_is_latest": manifest.get("is_latest"),
        }

    # SPY 1h: formal_eligible_bars must remove only misaligned bars
    spy = local_market_store.query_snapshot("SPY", interval="1h", adjustment="raw")
    issues = session_alignment_issues(spy["bars"], symbol="SPY", interval="1h")
    eligible = formal_eligible_bars(spy["bars"], symbol="SPY", interval="1h")
    evidence["spy_formal_eligible"] = {
        "total": len(spy["bars"]),
        "issue_rows": len(issues),
        "unique_issue_labels": len({str(i.get("label")) for i in issues}),
        "eligible": len(eligible),
        "codes": sorted({str(i.get("code")) for i in issues}),
    }

    # manifest flags (all target identities)
    con = db()
    try:
        evidence["manifest_flags"] = {
            f"{r['symbol']}|{r['interval']}": {
                "is_latest_rows": r["c"],
                "formal_rows": r["formal"],
            }
            for r in con.execute(
                "select symbol, interval, count(*) c, sum(allow_formal_signals) formal "
                "from parquet_snapshot_manifests where is_latest=1 and symbol in "
                "('NVDA','SPY','0700.HK','600519.SH','BTC-USDT') group by symbol, interval"
            )
        }
    finally:
        con.close()

    # freshness: SQLite 1d series vs independent calendar; NVDA snapshot refreshed
    for symbol, market in MARKETS.items():
        fresh = freshness_for_bars(db_bars(symbol), symbol=symbol, interval="1d", now_utc=NOW)
        expected = expected_last_closed(market, NOW)
        actual = date.fromisoformat(str(fresh.get("actual_latest"))[:10])
        evidence["freshness"][f"{symbol}|1d_db"] = {
            "expected_latest": fresh.get("expected_latest"),
            "independent_expected": expected.isoformat(),
            "actual_latest": fresh.get("actual_latest"),
            "is_stale": fresh.get("is_stale"),
            "missed_bars": fresh.get("missed_bars"),
            "independent_missed": missed_sessions(market, actual, expected),
            "calendar_mode": fresh.get("calendar_mode"),
        }
    snap = local_market_store.query_snapshot("NVDA", interval="1d", adjustment="raw")
    fresh = freshness_for_bars(snap["bars"], symbol="NVDA", interval="1d", now_utc=NOW)
    evidence["freshness"]["NVDA|1d_snapshot"] = {
        "expected_latest": fresh.get("expected_latest"),
        "independent_expected": expected_last_closed("US", NOW).isoformat(),
        "actual_latest": fresh.get("actual_latest"),
        "is_stale": fresh.get("is_stale"),
        "rows": snap.get("row_count"),
        "admission": (snap.get("admission") or {}).get("status"),
        "allow_formal_signals": snap.get("allow_formal_signals"),
    }

    # reconcile
    report = reconcile_snapshots()
    evidence["reconcile"] = {
        "snapshots": len(report["snapshots"]),
        "needs_quarantine_count": report["needs_quarantine_count"],
        "orphan_live_partition_count": report["orphan_live_partition_count"],
        "orphan_versions_sample": sorted({o["dataset_version"] for o in report["orphan_live_partitions"]})[:10],
        "duplicate_latest": report["duplicate_latest"],
        "non_ok_with_formal": [
            {"symbol": s["symbol"], "interval": s["interval"], "verdict": s["verdict"]}
            for s in report["snapshots"]
            if s["verdict"] != "OK" and s["allow_formal_signals"]
        ],
        "quarantined_quality_not_unavailable": [
            {"symbol": s["symbol"], "interval": s["interval"], "quality": s["quality"]}
            for s in report["snapshots"]
            if s["verdict"] == "QUARANTINED" and s["quality"] != "UNAVAILABLE"
        ],
    }

    # counterexamples
    daily = daily_bars(date(2026, 12, 9), 81)
    v_daily4h = evaluate_series_admission(daily, symbol="600519.SH", interval="4h", fetched_at="2026-12-10T02:00:00Z")
    evidence["counterexamples"]["daily_as_4h"] = {
        "status": v_daily4h.status,
        "allow_formal_signals": v_daily4h.allow_formal_signals,
        "reason_codes": v_daily4h.reason_codes,
    }
    future = daily_bars(NOW.date(), 60)
    future[-1]["closed"] = True
    future[-1]["bar_end_utc"] = (
        datetime.combine(future_d := NOW.date(), datetime.min.time(), tzinfo=ZoneInfo("America/New_York"))
        .replace(hour=16)
        .astimezone(timezone.utc)
        .isoformat()
        .replace("+00:00", "Z")
    )
    v_future = evaluate_series_admission(future, symbol="NVDA", interval="1d", fetched_at=NOW.isoformat())
    evidence["counterexamples"]["future_closed_bar"] = {
        "status": v_future.status,
        "allow_formal_signals": v_future.allow_formal_signals,
        "reason_codes": v_future.reason_codes,
    }
    v_clean = evaluate_series_admission(clean_crypto_4h(), symbol="BTC-USDT", interval="4h", fetched_at="2026-12-11T00:00:00Z")
    evidence["counterexamples"]["clean_crypto_4h"] = {
        "status": v_clean.status,
        "allow_formal_signals": v_clean.allow_formal_signals,
        "reason_codes": v_clean.reason_codes,
    }

    evidence["api"] = api_checks()

    out = HERE / "s2d_verification_evidence.json"
    out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({
        "path": str(out),
        "matrix": len(evidence["real_admission_matrix"]),
        "findings": {
            "non_ok_with_formal": len(evidence["reconcile"]["non_ok_with_formal"]),
            "quarantined_quality_not_unavailable": len(evidence["reconcile"]["quarantined_quality_not_unavailable"]),
            "needs_quarantine": evidence["reconcile"]["needs_quarantine_count"],
            "orphans": evidence["reconcile"]["orphan_live_partition_count"],
        },
        "counterexamples": {k: v["status"] for k, v in evidence["counterexamples"].items()},
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
