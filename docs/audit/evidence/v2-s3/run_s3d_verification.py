#!/usr/bin/env python3
"""S3-D independent verification evidence (t46) — read-only on the repo lake.

Covers t44/t45 fixes:
- independent deployment-ledger recomputation and CNY view vs daily/weekly reports;
- orphan-fill isolation and referential integrity;
- deployment RiskGuard counterexamples;
- overdue-signal expiry job state;
- TradingView raw payload/time/order-ref checks;
- Resend receipt -> daily_report_deliveries transition (temp SQLite);
- history counts (no deletion).

Writes only s3d_verification_evidence.json.
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
BACKEND = REPO / "backend"
DB = BACKEND / "data" / "quantpilot.db"
sys.path.insert(0, str(BACKEND))

from database import SessionLocal  # noqa: E402
from engine.deployments.deployment_runner import _deployment_risk_gate  # noqa: E402
from models.engine_models import EngineDeployment  # noqa: E402


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sql_rows(sql: str, params=()):
    import sqlite3

    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(sql, params)]
    finally:
        con.close()


def main() -> None:
    ev: dict = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "db_sha256": sha(DB),
        "ledger": {},
        "reports": {},
        "orphans": {},
        "risk": {},
        "expiry": {},
        "tv": {},
        "resend": {},
        "history": {},
    }

    # 1) independent deployment ledger recomputation
    deps = sql_rows("select * from engine_deployments order by id")
    latest = {}
    for v in sql_rows("select * from engine_virtual_valuations order by id"):
        latest[int(v["deployment_id"])] = v
    ledger_rows = []
    fails = 0
    for d in deps:
        orders = sql_rows("select * from engine_virtual_orders where deployment_id=? order by id", (d["id"],))
        positions = sql_rows("select * from engine_virtual_positions where deployment_id=? order by id", (d["id"],))
        cash = float(d["initial_capital"])
        qty: dict[str, float] = defaultdict(float)
        fees = 0.0
        for o in orders:
            if o["status"] != "FILLED":
                continue
            fq = float(o["filled_qty"] or 0)
            notional = float(o["notional"] or 0)
            fee = float(o["fee"] or 0)
            fees += fee
            if str(o["side"]).upper() == "BUY":
                cash -= notional + fee
                qty[o["symbol"]] += fq
            else:
                cash += notional - fee
                qty[o["symbol"]] -= fq
        holdings = sum(float(p["quantity"]) * float(p["last_price"] or 0) for p in positions)
        equity = cash + holdings
        val = latest.get(int(d["id"]))
        checks = {
            "cash": abs(cash - float(d["cash"])) < 0.01,
            "equity": abs(equity - float(d["current_equity"])) < 0.01,
            "position_qty": all(
                abs(qty[s] - {p["symbol"]: float(p["quantity"]) for p in positions}.get(s, 0.0)) < 1e-6
                for s in set(qty) | {p["symbol"] for p in positions}
            ),
            "valuation_equity": bool(val) and abs(float(val["equity"]) - equity) < 0.01,
            "valuation_cash": bool(val) and abs(float(val["cash"]) - cash) < 0.01,
            "holdings_count": bool(val)
            and int(val["holdings_count"]) == sum(1 for s, v in qty.items() if abs(v) > 1e-9),
        }
        bad = [k for k, ok in checks.items() if not ok]
        fails += 1 if bad else 0
        ledger_rows.append(
            {
                "deployment_id": d["id"],
                "name": d["name_zh"],
                "currency": "CNY"
                if "POOL:CN" in str(d["universe_ref"]).upper() or str(d["universe_ref"]).upper().startswith("CN")
                else "HKD"
                if "POOL:HK" in str(d["universe_ref"]).upper() or str(d["universe_ref"]).upper().startswith("HK")
                else "USD",
                "calc_cash": round(cash, 2),
                "stored_cash": round(float(d["cash"]), 2),
                "calc_equity": round(equity, 2),
                "stored_equity": round(float(d["current_equity"]), 2),
                "positions": len(positions),
                "filled": sum(1 for o in orders if o["status"] == "FILLED"),
                "checks": checks,
                "failed": bad,
            }
        )
    ev["ledger"] = {"deployments": len(deps), "failed_deployments": fails, "rows": ledger_rows}

    # 2) CNY view vs daily/weekly reports
    weekly = json.loads(sql_rows("select summary_json from weekly_digests order by id desc limit 1")[0]["summary_json"])
    rates = dict(weekly["portfolio_fx"]["rates_per_usd"])
    cny = 0.0
    native: dict[str, float] = defaultdict(float)
    for row in ledger_rows:
        ccy = row["currency"]
        native[ccy] += row["calc_equity"]
        cny += row["calc_equity"] / float(rates[ccy]) * float(rates["CNY"])
    weekly_nav = float(weekly["portfolio_fx"]["views"]["CNY"]["total_nav"])
    shadow_nav = float((weekly.get("shadow") or {}).get("fleet", {}).get("total_equity_cny") or 0)
    brief = sql_rows("select * from daily_briefs order by id desc limit 1")[0]
    daily_text = (brief.get("text_body") or "") + " " + (brief.get("html_body") or "")
    ev["reports"] = {
        "weekly_cny_nav": weekly_nav,
        "independent_cny_nav": round(cny, 2),
        "weekly_shadow_fleet_cny_nav": shadow_nav,
        "weekly_vs_independent_diff": round(weekly_nav - cny, 2),
        "shadow_vs_independent_diff": round(shadow_nav - cny, 2),
        "weekly_holdings_count": weekly["portfolio_fx"]["views"]["CNY"].get("holdings_count"),
        "weekly_journal": {
            "closed_roundtrips_total": weekly.get("journal", {}).get("closed_roundtrips_total"),
            "closed_roundtrips_7d": weekly.get("journal", {}).get("closed_roundtrips_7d"),
            "realized": weekly.get("journal", {}).get("fx_views", {}).get("CNY", {}).get("cumulative_realized_pnl"),
        },
        "weekly_legacy_strings": {
            "1,332,500": "1,332,500" in json.dumps(weekly, ensure_ascii=False),
            "200,000": "200,000" in json.dumps(weekly, ensure_ascii=False),
        },
        "daily_brief_id": brief["id"],
        "daily_date": brief.get("date_str"),
        "daily_no_holdings_legacy_text": "当前账户暂无记录在册的持仓" in daily_text,
        "daily_has_11_holdings": "共 11 只在册持仓" in daily_text,
        "daily_has_legacy_numbers": ("1,332,500" in daily_text) or ("200,000" in daily_text),
        "daily_has_fleet_ledger": "部署舰队统一账本" in daily_text,
    }

    # 3) orphan-fill isolation + referential integrity (read-only service calls)
    from trading.execution_service import (  # noqa: E402
        list_execution_fills,
        reconcile_execution_fills,
        verify_execution_referential_integrity,
    )

    fills_dry = reconcile_execution_fills(apply=False)
    ev["orphans"] = {
        "fills_total": sql_rows("select count(*) c from execution_fills")[0]["c"],
        "orphan_reason_counts": {r["orphan_reason"]: r["c"] for r in sql_rows("select orphan_reason,count(*) c from execution_fills group by orphan_reason")},
        "fills_null_reason": sql_rows("select count(*) c from execution_fills where orphan_reason is null")[0]["c"],
        "orders": sql_rows("select count(*) c from execution_orders")[0]["c"],
        "list_default": {k: v for k, v in list_execution_fills(limit=5).items() if k in ("count", "valid_count", "orphan_count")},
        "list_include_orphans": {k: v for k, v in list_execution_fills(limit=5, include_orphans=True).items() if k in ("count", "valid_count", "orphan_count")},
        "dry_reconcile": {k: fills_dry[k] for k in ("total", "valid", "repaired", "orphans", "cleared")},
        "integrity": {k: v for k, v in verify_execution_referential_integrity().items() if k in ("ok", "issue_count", "orphan_marked_count", "isolated_orphan_count", "counts")},
    }

    # deployment refs
    ev["orphans"]["deployment_refs"] = {
        "virtual_orders_missing_signal": sql_rows(
            "select count(*) c from engine_virtual_orders o left join engine_formal_signals s on o.signal_id=s.id where o.signal_id is not null and s.id is null"
        )[0]["c"],
        "positions_missing_deployment": sql_rows(
            "select count(*) c from engine_virtual_positions p left join engine_deployments d on p.deployment_id=d.id where d.id is null"
        )[0]["c"],
        "valuations_missing_deployment": sql_rows(
            "select count(*) c from engine_virtual_valuations v left join engine_deployments d on v.deployment_id=d.id where d.id is null"
        )[0]["c"],
    }

    # 4) deployment RiskGuard counterexamples
    db = SessionLocal()
    try:
        dep = db.query(EngineDeployment).order_by(EngineDeployment.id.asc()).first()

        def gate(**kw):
            base = dict(
                symbol="NVDA",
                side="BUY",
                quantity=100.0,
                price=100.0,
                current_equity=100000.0,
                existing_qty=0.0,
                existing_value=0.0,
                holdings_value=0.0,
                held_symbols=[],
                prices_unreliable=False,
            )
            base.update(kw)
            r = _deployment_risk_gate(db, dep, **base)
            return {"allowed": r["allowed"], "size_multiplier": r["size_multiplier"], "reason": str(r["reason"])[:180]}

        ev["risk"] = {
            "baseline": gate(),
            "equity_zero": gate(current_equity=0.0),
            "prices_unreliable": gate(prices_unreliable=True),
            "concentration_65pct": gate(quantity=650.0),
            "drawdown_50pct": gate(current_equity=50000.0),
            "sell_allowed": gate(side="SELL", quantity=50.0),
        }
    finally:
        db.close()

    # 5) overdue signal expiry
    job = sql_rows("select * from background_job_runs where job_name='signal_expiry' order by id desc limit 1")[0]
    ev["expiry"] = {
        "job": {
            "id": job["id"],
            "status": job["status"],
            "summary_json": json.loads(job["summary_json"] or "{}"),
        },
        "status_counts": {r["opportunity_status"]: r["c"] for r in sql_rows("select opportunity_status,count(*) c from engine_formal_signals group by opportunity_status")},
        "overdue_active": sql_rows("select count(*) c from engine_formal_signals where opportunity_status='ACTIVE' and valid_until_date < '2026-12-11'")[0]["c"],
        "target_rows": sql_rows(
            "select id,symbol,classification,opportunity_status,valid_until_date from engine_formal_signals where id in (35,109,110) order by id"
        ),
    }

    # 6) TradingView raw/time/order refs
    from datetime import datetime as dt
    from datetime import timezone as tz

    from services import tv_webhook as tv  # noqa: E402

    now = dt(2026, 12, 11, 8, 0, tzinfo=tz.utc)
    bounded, digest = tv._bounded_raw_payload({"symbol": "NASDAQ:NVDA", "webhook_secret": "super-secret", "note": "x" * 9000})
    skew_checks = {}
    for label, ms in (
        ("future_10m", int((now.timestamp() + 600) * 1000)),
        ("old_2d", int((now.timestamp() - 2 * 86400) * 1000)),
        ("ok_1h", int((now.timestamp() - 3600) * 1000)),
    ):
        try:
            iso, skew = tv._validate_bar_time(ms, interval="1d", now_utc=now, is_admin_simulation=False)
            skew_checks[label] = {"accepted": True, "bar_time_utc": iso, "skew_seconds": skew}
        except Exception as exc:  # noqa: BLE001
            skew_checks[label] = {"accepted": False, "error": str(exc)[:120]}
    ev["tv"] = {
        "events": len(sql_rows("select id from tv_webhook_events")),
        "ref_status_counts": {r["execution_order_ref_status"]: r["c"] for r in sql_rows("select execution_order_ref_status,count(*) c from tv_webhook_events group by execution_order_ref_status")},
        "historical_raw_null": sql_rows("select count(*) c from tv_webhook_events where raw_payload_json is null")[0]["c"],
        "historical_bar_time_null": sql_rows("select count(*) c from tv_webhook_events where bar_time_utc is null")[0]["c"],
        "bounded_raw": {"len": len(bounded), "secret_leaked": "super-secret" in bounded, "sha256_len": len(digest)},
        "bar_time_checks": skew_checks,
        "order_ref_999": tv._validate_execution_order_ref(999),
        "order_ref_none": tv._validate_execution_order_ref(None),
    }

    # 7) Resend receipt -> daily_report_deliveries (temp SQLite only)
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from models.signal import DailyReportDelivery
    from sentinel.receipts import apply_resend_receipt

    tmp = Path(tempfile.mkdtemp(prefix="t46_resend_"))
    engine = create_engine(f"sqlite:///{tmp / 'receipts.db'}")
    DailyReportDelivery.__table__.create(engine)
    Session = sessionmaker(bind=engine)
    tdb = Session()
    tdb.add(
        DailyReportDelivery(
            report_date="2026-12-11",
            kind="SCHEDULED",
            channel="email",
            provider="resend",
            status="SENT",
            provider_message_id="msg_t46",
            attempts=1,
        )
    )
    tdb.commit()
    transitions = []
    for tag, kw in (
        ("accepted", dict(mapped_status="PROVIDER_ACCEPTED", event_type="email.sent")),
        ("delivered", dict(mapped_status="DELIVERED", event_type="email.delivered")),
        ("delayed_accepted", dict(mapped_status="PROVIDER_ACCEPTED", event_type="email.sent")),
        ("bounced", dict(mapped_status="BOUNCED", event_type="email.bounced")),
    ):
        result = apply_resend_receipt(tdb, provider_message_id="msg_t46", **kw)
        row = tdb.query(DailyReportDelivery).filter_by(provider_message_id="msg_t46").one()
        transitions.append({"event": tag, "result": result, "status": row.status, "error_detail": row.error_detail})
    tdb.close()
    engine.dispose()
    ev["resend"] = {
        "real_status_counts": {r["status"]: r["c"] for r in sql_rows("select status,count(*) c from daily_report_deliveries group by status")},
        "real_notification_deliveries": sql_rows("select count(*) c from notification_deliveries")[0]["c"],
        "temp_transitions": transitions,
    }

    # 8) history counts
    ev["history"] = {
        "counts": {
            t: sql_rows(f"select count(*) c from {t}")[0]["c"]
            for t in (
                "engine_deployments",
                "engine_virtual_orders",
                "engine_virtual_positions",
                "engine_formal_signals",
                "tv_webhook_events",
                "execution_fills",
                "execution_orders",
                "daily_report_deliveries",
                "daily_briefs",
                "weekly_digests",
                "simulated_account",
            )
        },
        "daily_brief_ids": [r["id"] for r in sql_rows("select id from daily_briefs order by id")],
        "signal_status_counts": {r["opportunity_status"]: r["c"] for r in sql_rows("select opportunity_status,count(*) c from engine_formal_signals group by opportunity_status")},
    }

    out = HERE / "s3d_verification_evidence.json"
    out.write_text(json.dumps(ev, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({
        "path": str(out),
        "ledger": {"deployments": ev["ledger"]["deployments"], "failed": ev["ledger"]["failed_deployments"]},
        "reports": {k: ev["reports"][k] for k in ("weekly_cny_nav", "independent_cny_nav", "weekly_shadow_fleet_cny_nav", "weekly_vs_independent_diff", "shadow_vs_independent_diff", "daily_no_holdings_legacy_text", "daily_has_11_holdings")},
        "orphans": {k: ev["orphans"][k] for k in ("fills_total", "orphan_reason_counts", "orders", "list_default", "dry_reconcile", "integrity", "deployment_refs")},
        "risk": ev["risk"],
        "expiry": {"status_counts": ev["expiry"]["status_counts"], "overdue_active": ev["expiry"]["overdue_active"], "job": ev["expiry"]["job"]},
        "tv": ev["tv"],
        "resend": ev["resend"],
        "history": ev["history"],
    }, ensure_ascii=False, indent=1)[:7000])


if __name__ == "__main__":
    main()
