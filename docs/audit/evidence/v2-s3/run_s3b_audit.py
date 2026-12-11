#!/usr/bin/env python3
"""S3-B independent audit evidence (t40) — read-only.

1) independently recompute deployment virtual cash/positions/equity from orders;
2) reconcile broker/local-paper tables (fills vs orders vs positions);
3) signal admission/lifecycle counts and code-path checks;
4) RiskGuard counterexamples (untrusted marks, zero equity, concentration, drawdown);
5) TradingView signature/dedupe/raw-retention/dangling refs;
6) Resend accepted-vs-delivered state machine and report-ledger linkage;
7) daily/weekly report ledger sources vs real tables.

Writes only s3b_audit_evidence.json.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
BACKEND = REPO / "backend"
DB = BACKEND / "data" / "quantpilot.db"
sys.path.insert(0, str(BACKEND))

from trading.brokers.base import OrderRequest  # noqa: E402
from trading.risk_guard import RiskGuard  # noqa: E402


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def connect():
    import sqlite3

    return sqlite3.connect(f"file:{DB}?mode=ro", uri=True)


def rows(con, sql, params=()):
    con.row_factory = __import__("sqlite3").Row
    return [dict(r) for r in con.execute(sql, params)]


def code_has(path: str, needle: str) -> bool:
    return needle in (BACKEND / path).read_text(encoding="utf-8", errors="ignore")


def main() -> None:
    con = connect()
    ev: dict = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "db_sha256": sha(DB),
        "ledger": {},
        "local_paper": {},
        "signals": {},
        "risk": {},
        "tv": {},
        "resend": {},
        "reports": {},
        "code_refs": {},
    }

    # 1) independent deployment ledger recomputation
    deps = rows(con, "select * from engine_deployments order by id")
    ledger_rows = []
    fails = 0
    for d in deps:
        orders = rows(con, "select * from engine_virtual_orders where deployment_id=? order by id", (d["id"],))
        positions = rows(con, "select * from engine_virtual_positions where deployment_id=? order by id", (d["id"],))
        vals = rows(con, "select * from engine_virtual_valuations where deployment_id=? order by bar_date,id", (d["id"],))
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
        last = vals[-1] if vals else None
        checks = {
            "cash": abs(cash - float(d["cash"])) < 0.01,
            "equity": abs(equity - float(d["current_equity"])) < 0.01,
            "position_qty": all(
                abs(qty[s] - {p["symbol"]: float(p["quantity"]) for p in positions}.get(s, 0.0)) < 1e-6
                for s in set(qty) | {p["symbol"] for p in positions}
            ),
            "valuation_equity": bool(last) and abs(float(last["equity"]) - equity) < 0.01,
            "valuation_cash": bool(last) and abs(float(last["cash"]) - cash) < 0.01,
            "holdings_count": bool(last)
            and int(last["holdings_count"]) == sum(1 for s, v in qty.items() if abs(v) > 1e-9),
        }
        bad = [k for k, ok in checks.items() if not ok]
        if bad:
            fails += 1
        ledger_rows.append(
            {
                "deployment_id": d["id"],
                "name": d["name_zh"],
                "orders": len(orders),
                "filled_orders": sum(1 for o in orders if o["status"] == "FILLED"),
                "positions": len(positions),
                "calc_cash": round(cash, 2),
                "stored_cash": round(float(d["cash"]), 2),
                "calc_equity": round(equity, 2),
                "stored_equity": round(float(d["current_equity"]), 2),
                "fees": round(fees, 2),
                "checks": checks,
                "failed": bad,
            }
        )
    ev["ledger"] = {
        "deployments": len(deps),
        "failed_deployments": fails,
        "rows": ledger_rows,
    }

    # 2) broker/local-paper reconciliation
    ev["local_paper"] = {
        "execution_orders": rows(con, "select count(*) c from execution_orders")[0]["c"],
        "execution_fills": rows(con, "select count(*) c from execution_fills")[0]["c"],
        "fills_with_missing_order": rows(
            con,
            "select count(*) c from execution_fills f left join execution_orders o on f.order_id=o.id where o.id is null",
        )[0]["c"],
        "strategy_positions": rows(con, "select count(*) c from strategy_positions")[0]["c"],
        "simulated_account": rows(con, "select * from simulated_account order by id limit 1"),
        "account_snapshots": rows(con, "select id,account_id,total_equity,available_cash,holdings_value,positions_json from account_snapshots order by id"),
        "trade_journal": rows(con, "select count(*) c from trade_journal")[0]["c"] if rows(con, "select name from sqlite_master where type='table' and name='trade_journal'") else 0,
    }

    # 3) signal admission / lifecycle
    sigs = rows(con, "select classification,opportunity_status,execution_status,delivery_status,valid_until_date from engine_formal_signals")
    ev["signals"] = {
        "total": len(sigs),
        "classification": dict(rows(con, "select classification,count(*) c from engine_formal_signals group by classification").__iter__().__next__().items()) if False else {},
        "expired_active": rows(
            con,
            "select id,symbol,classification,action,valid_until_date from engine_formal_signals "
            "where opportunity_status='ACTIVE' and valid_until_date < '2026-12-11'",
        ),
        "delivery_not_configured": rows(con, "select count(*) c from engine_formal_signals where delivery_status='NOT_CONFIGURED'")[0]["c"],
        "classification_counts": {r["classification"]: r["c"] for r in rows(con, "select classification,count(*) c from engine_formal_signals group by classification")},
        "opportunity_counts": {r["opportunity_status"]: r["c"] for r in rows(con, "select opportunity_status,count(*) c from engine_formal_signals group by opportunity_status")},
        "execution_counts": {r["execution_status"]: r["c"] for r in rows(con, "select execution_status,count(*) c from engine_formal_signals group by execution_status")},
        "delivery_counts": {r["delivery_status"]: r["c"] for r in rows(con, "select delivery_status,count(*) c from engine_formal_signals group by delivery_status")},
    }

    # 4) RiskGuard counterexamples
    policy = {
        "execution_mode": "READ_ONLY_PAPER",
        "kill_switch_active": False,
        "max_risk_per_trade_pct": 1.5,
        "max_position_pct": 20.0,
        "max_gross_exposure_pct": 95.0,
        "max_daily_loss_pct": 4.0,
        "halve_drawdown_pct": 5.0,
        "max_total_drawdown_pct": 10.0,
        "max_adv_pct": 2.0,
        "max_daily_orders": 15,
        "pending_order_ttl_minutes": 60,
        "require_stop_loss": False,
    }

    def evaluate(**kw):
        base = dict(
            order_req=OrderRequest(
                client_order_id="audit",
                symbol="NVDA",
                market="US",
                side="BUY",
                order_type="MARKET",
                quantity=100,
                reference_price=100.0,
            ),
            account_broker="paper",
            account_environment="PAPER",
            account_access_mode="FULL",
            policy=policy,
            current_equity=100000.0,
            day_start_equity=100000.0,
            peak_equity=100000.0,
            held_symbols=[],
            prices_unreliable=False,
        )
        base.update(kw)
        r = RiskGuard.evaluate(**base)
        return {
            "allowed": r.allowed,
            "size_multiplier": r.size_multiplier,
            "failed_rules": [c.rule for c in r.checks if not c.passed],
            "summary": r.summary,
        }

    ev["risk"] = {
        "baseline": evaluate(),
        "prices_unreliable": evaluate(prices_unreliable=True),
        "equity_zero": evaluate(current_equity=0.0),
        "concentration_30pct": evaluate(
            order_req=OrderRequest(
                client_order_id="audit",
                symbol="NVDA",
                market="US",
                side="BUY",
                order_type="MARKET",
                quantity=300,
                reference_price=100.0,
            )
        ),
        "drawdown_15pct": evaluate(current_equity=85000.0, peak_equity=100000.0),
        "halve_only_7pct": evaluate(current_equity=93000.0, day_start_equity=93000.0, peak_equity=100000.0),
        "deployment_runner_calls_risk_guard": code_has("engine/deployments/deployment_runner.py", "RiskGuard"),
    }

    # 5) TradingView
    tv = rows(con, "select * from tv_webhook_events order by id")
    order_ids = {r["id"] for r in rows(con, "select id from execution_orders")}
    ev["tv"] = {
        "events": len(tv),
        "unique_dedupe_keys": len({r["dedupe_key"] for r in tv}),
        "verdicts": {r["verdict"]: sum(1 for x in tv if x["verdict"] == r["verdict"]) for r in tv},
        "statuses": {r["status"]: sum(1 for x in tv if x["status"] == r["status"]) for r in tv},
        "auto_executed": sum(int(r["auto_executed"] or 0) for r in tv),
        "dangling_execution_order_ids": [
            {"id": r["id"], "execution_order_id": r["execution_order_id"]}
            for r in tv
            if r["execution_order_id"] is not None and r["execution_order_id"] not in order_ids
        ],
        "raw_body_persisted": any(c["name"] in ("raw_body", "raw_payload", "payload_json") for c in rows(con, "pragma table_info(tv_webhook_events)")),
        "bar_time_persisted": any(c["name"] == "bar_time" for c in rows(con, "pragma table_info(tv_webhook_events)")),
        "code_bar_time_used_only_for_dedupe": "raw_bar_time" in (BACKEND / "services/tv_webhook.py").read_text(encoding="utf-8")
        and "bar_time_persisted" not in (BACKEND / "services/tv_webhook.py").read_text(encoding="utf-8"),
        "signature_compare_digest": code_has("services/tv_webhook.py", "hmac.compare_digest"),
        "signature_fail_closed": code_has("services/tv_webhook.py", "WEBHOOK_SECRET_UNCONFIGURED"),
    }

    # 6) Resend accepted vs delivered + report ledger linkage
    from sentinel.email_providers import classify_delivery_stage

    deliveries = rows(con, "select id,status,provider_message_id,error_detail from daily_report_deliveries order by id")
    notif = rows(con, "select count(*) c from notification_deliveries")[0]["c"]
    match = rows(
        con,
        "select count(*) c from notification_deliveries where provider_message_id in "
        "(select provider_message_id from daily_report_deliveries where provider_message_id is not null)",
    )[0]["c"]
    ev["resend"] = {
        "daily_report_deliveries": deliveries,
        "status_counts": {s: sum(1 for d in deliveries if d["status"] == s) for s in {d["status"] for d in deliveries}},
        "notification_deliveries": notif,
        "report_msg_ids_matching_notification_rows": match,
        "stage_for_sent_msg_id": classify_delivery_stage("SENT", provider_message_id="msg_recovered_1"),
        "stage_for_delivered_prefix": classify_delivery_stage("SENT", provider_message_id="delivered:abc"),
        "receipt_updates_notification_delivery_only": code_has("api/settings_connections.py", "db.query(NotificationDelivery)")
        and not code_has("api/settings_connections.py", "DailyReportDelivery"),
        "error_detail_present": [d["error_detail"] for d in deliveries if d["error_detail"]],
    }

    # 7) daily / weekly reports
    brief = rows(con, "select * from daily_briefs order by id desc limit 1")[0]
    text = (brief.get("text_body") or "") + " " + (brief.get("html_body") or "")
    weekly = json.loads(rows(con, "select summary_json from weekly_digests order by id desc limit 1")[0]["summary_json"])
    positions = rows(con, "select count(*) c from engine_virtual_positions")[0]["c"]
    deps_eq = sum(float(d["current_equity"]) for d in deps)
    ev["reports"] = {
        "daily_brief_id": brief["id"],
        "daily_generated_at": brief.get("generated_at"),
        "daily_declares_no_holdings": "当前账户暂无记录在册的持仓" in text,
        "deployment_positions": positions,
        "daily_watchlist_mentions": "观察池" in text,
        "weekly_portfolio_fx": weekly.get("portfolio_fx"),
        "weekly_journal": weekly.get("journal"),
        "weekly_shadow_fleet": (weekly.get("shadow") or {}).get("fleet"),
        "weekly_signals": weekly.get("signals"),
        "deployment_equity_sum": round(deps_eq, 2),
    }

    # code references for findings
    ev["code_refs"] = {
        "deployment_signal_classification": "engine/deployments/deployment_runner.py:1461,2164",
        "deployment_runner_risk_guard": "engine/deployments/deployment_runner.py (no RiskGuard reference)",
        "daily_report_legacy_account": "decision/daily_report.py:1397-1401",
        "daily_report_no_holdings_note": "decision/daily_report.py:629",
        "weekly_digest_legacy_account": "decision/weekly_digest.py:95",
        "tv_bar_time_only_bucket": "services/tv_webhook.py:854-856",
        "resend_receipt_updates": "api/settings_connections.py:577-581",
    }

    out = HERE / "s3b_audit_evidence.json"
    out.write_text(json.dumps(ev, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "path": str(out),
                "ledger": {"deployments": ev["ledger"]["deployments"], "failed": ev["ledger"]["failed_deployments"]},
                "local_paper": {k: ev["local_paper"][k] for k in ("execution_orders", "execution_fills", "fills_with_missing_order", "strategy_positions")},
                "signals": {k: ev["signals"][k] for k in ("total", "expired_active", "delivery_not_configured", "classification_counts")},
                "risk": {k: v["failed_rules"] for k, v in ev["risk"].items() if isinstance(v, dict)},
                "tv": {k: ev["tv"][k] for k in ("events", "unique_dedupe_keys", "auto_executed", "dangling_execution_order_ids", "raw_body_persisted", "bar_time_persisted")},
                "resend": {k: ev["resend"][k] for k in ("status_counts", "notification_deliveries", "report_msg_ids_matching_notification_rows", "receipt_updates_notification_delivery_only")},
                "reports": {k: ev["reports"][k] for k in ("daily_declares_no_holdings", "deployment_positions", "weekly_portfolio_fx", "weekly_shadow_fleet")},
            },
            ensure_ascii=False,
            indent=1,
        )[:6000]
    )


if __name__ == "__main__":
    main()
