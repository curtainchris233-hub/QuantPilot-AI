#!/usr/bin/env python3
"""S3-A 自动化交易业务闭环基线证据（只读）。

采集 7 块事实：云端任务/股票池、信号生命周期、模拟账本（部署虚拟盘 + 券商模拟盘）、
组合风控、TradingView、Resend、日报/周报。数据库以只读 URI 打开，不写任何业务表。

用法：
    backend/.venv/bin/python docs/audit/evidence/v2-s3/run_s3_baseline.py
输出：
    docs/audit/evidence/v2-s3/s3_baseline_evidence.json
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[4]
BACKEND = REPO / "backend"
DB = BACKEND / "data" / "quantpilot.db"
OUT = Path(__file__).resolve().parent / "s3_baseline_evidence.json"
ABS_TOL = 0.05


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _connect() -> sqlite3.Connection:
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _rows(con: sqlite3.Connection, sql: str, params=()) -> list[dict]:
    return [dict(r) for r in con.execute(sql, params).fetchall()]


def _table_counts(con: sqlite3.Connection, names: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for name in names:
        try:
            out[name] = int(con.execute(f'select count(*) from "{name}"').fetchone()[0])
        except sqlite3.Error:
            out[name] = -1
    return out


def _code_anchor(rel: str, needle: str, *, window: int = 3) -> dict:
    """Return file/line/snippet for the first occurrence of `needle` (evidence pointer)."""
    path = BACKEND / rel
    if not path.is_file():
        return {"file": rel, "found": False}
    lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    for idx, line in enumerate(lines, start=1):
        if needle in line:
            start = max(0, idx - 1 - window)
            end = min(len(lines), idx + window)
            return {
                "file": rel,
                "line": idx,
                "snippet": "\n".join(lines[start:end]),
                "found": True,
            }
    return {"file": rel, "found": False}


def _job_section(con: sqlite3.Connection) -> dict:
    return {
        "background_job_runs": {
            "by_status": _rows(con, "select status, count(*) c from background_job_runs group by status"),
            "by_job": _rows(
                con,
                "select job_name, status, count(*) c from background_job_runs group by job_name, status order by job_name, status",
            ),
            "coverage_fields": _rows(
                con,
                """select job_name, count(*) n,
                          sum(started_at is not null) started,
                          sum(finished_at is not null) finished,
                          sum(duration_ms is not null) duration,
                          sum(stage is not null) stage,
                          sum(summary_json is not null) summary,
                          sum(error_detail is not null) errors
                   from background_job_runs group by job_name""",
            ),
            "duplicate_business_keys": _rows(
                con,
                "select job_name, business_key, count(*) c from background_job_runs "
                "where business_key is not null group by job_name, business_key having c > 1",
            ),
            "recent_non_ok": _rows(
                con,
                "select id, job_name, status, stage, errors_count, error_detail, summary_json "
                "from background_job_runs where status != 'OK' order by id desc limit 5",
            ),
        },
        "universe_scan_runs": _rows(
            con,
            """select run_id, idempotency_key, scope_type, scope_key, status, total_count, processed_count,
                      success_count, partial_count, failed_count, unresolved_count, pending_count,
                      truncated, source_digest, definition_json, last_error
               from universe_scan_runs order by id desc limit 5""",
        ),
        "universe_scan_items": {
            "by_status": _rows(con, "select status, count(*) c from universe_scan_items group by status"),
            "by_market": _rows(con, "select market, status, count(*) c from universe_scan_items group by market, status"),
            "simulation_eligible": _rows(
                con, "select simulation_eligible, count(*) c from universe_scan_items group by simulation_eligible"
            ),
        },
        "scheduler_ledger": json.loads((REPO / "scripts" / "scheduler_ledger.json").read_text(encoding="utf-8")),
        "anchors": {
            "claim_durable_job_run": _code_anchor("services/realtime_monitor.py", "def claim_durable_job_run"),
            "complete_durable_job_run": _code_anchor("services/realtime_monitor.py", "def complete_durable_job_run"),
            "recover_stale_job_runs": _code_anchor("services/realtime_monitor.py", "def recover_stale_job_runs"),
            "universe_resolver": _code_anchor("engine/universe_resolver.py", "def "),
        },
    }


def _signal_section(con: sqlite3.Connection) -> dict:
    return {
        "formal_signals": {
            "by_classification": _rows(con, "select classification, count(*) c from engine_formal_signals group by classification"),
            "by_action": _rows(con, "select action, count(*) c from engine_formal_signals group by action"),
            "by_status_matrix": _rows(
                con,
                """select opportunity_status, execution_status, delivery_status, outcome_status, count(*) c
                   from engine_formal_signals group by 1,2,3,4 order by c desc""",
            ),
            "duplicate_dedupe_keys": _rows(
                con,
                "select dedupe_key, count(*) c from engine_formal_signals group by dedupe_key having c > 1",
            ),
            "past_validity_still_active": _rows(
                con,
                """select id, symbol, action, valid_until_date, opportunity_status
                   from engine_formal_signals
                   where opportunity_status in ('NEW','ACTIVE') and valid_until_date < date('now')
                   limit 10""",
            ),
        },
        "research_trials": _rows(con, "select id, status, created_at from engine_research_trials order by id"),
        "signal_ledger_entries": {
            "by_source_status": _rows(
                con, "select source, status, is_simulation, count(*) c from signal_ledger_entries group by source, status, is_simulation"
            ),
            "duplicate_dedupe_keys": _rows(
                con, "select dedupe_key, count(*) c from signal_ledger_entries group by dedupe_key having c > 1"
            ),
        },
        "anchors": {
            "revoke_invalid_formal_signals": _code_anchor("engine/deployments/deployment_runner.py", "def revoke_invalid_formal_signals"),
            "signal_is_usable": _code_anchor("engine/deployments/deployment_runner.py", "def _signal_is_usable"),
            "opportunity_mailer_revoke": _code_anchor("engine/opportunity_mailer.py", "revoke_invalid_formal_signals"),
            "step_deployment_revoke": _code_anchor("engine/deployments/deployment_runner.py", "revoke_invalid_formal_signals("),
        },
    }


def _deployment_ledger(con: sqlite3.Connection) -> dict:
    deployments = _rows(con, "select * from engine_deployments order by id")
    latest_val: dict[int, dict] = {}
    for row in _rows(con, "select * from engine_virtual_valuations order by id"):
        latest_val[int(row["deployment_id"])] = row
    pos = {
        int(r["deployment_id"]): r
        for r in _rows(
            con,
            """select deployment_id, count(*) rows_total,
                      sum(case when quantity > 1e-9 then 1 else 0 end) holdings_count,
                      sum(market_value) market_value
               from engine_virtual_positions group by deployment_id""",
        )
    }
    orders: dict[int, list[dict]] = {}
    for row in _rows(
        con,
        """select deployment_id, side, status, sum(notional) notional, sum(fee) fee, sum(realized_pnl) pnl
           from engine_virtual_orders group by deployment_id, side, status""",
    ):
        orders.setdefault(int(row["deployment_id"]), []).append(row)

    checks = []
    for dep in deployments:
        did = int(dep["id"])
        val = latest_val.get(did)
        p = pos.get(did, {"rows_total": 0, "holdings_count": 0, "market_value": 0.0})
        item = {
            "deployment_id": did,
            "mode": dep.get("mode"),
            "status": dep.get("status"),
            "initial_capital": dep.get("initial_capital"),
            "cash": dep.get("cash"),
            "current_equity": dep.get("current_equity"),
            "latest_valuation": val,
            "positions": p,
        }
        if val:
            item["equity_equals_cash_plus_holdings"] = abs(
                (float(val["cash"]) + float(val["holdings_value"])) - float(val["equity"])
            ) <= ABS_TOL
            item["holdings_value_matches_positions"] = abs(
                float(p["market_value"] or 0.0) - float(val["holdings_value"])
            ) <= ABS_TOL
            item["holdings_count_matches_positions"] = int(p["holdings_count"] or 0) == int(val["holdings_count"] or 0)
            buys = sum(
                float(o["notional"] or 0.0) + float(o["fee"] or 0.0)
                for o in orders.get(did, [])
                if o["side"] == "BUY" and o["status"] == "FILLED"
            )
            sells = sum(
                float(o["notional"] or 0.0) - float(o["fee"] or 0.0)
                for o in orders.get(did, [])
                if o["side"] == "SELL" and o["status"] == "FILLED"
            )
            item["cash_replay_from_fills"] = {
                "expected_cash": round(float(dep["initial_capital"]) - buys + sells, 4),
                "recorded_cash": round(float(val["cash"]), 4),
                "matches": abs((float(dep["initial_capital"]) - buys + sells) - float(val["cash"])) <= ABS_TOL,
            }
        checks.append(item)

    return {
        "deployments": checks,
        "orders_by_status_side": _rows(
            con,
            """select status, side, count(*) c, sum(notional) notional, sum(fee) fee, sum(realized_pnl) pnl
               from engine_virtual_orders group by status, side""",
        ),
        "all_equity_consistent": all(c.get("equity_equals_cash_plus_holdings", False) for c in checks),
        "all_holdings_consistent": all(c.get("holdings_value_matches_positions", False) for c in checks),
        "all_holdings_count_consistent": all(c.get("holdings_count_matches_positions", False) for c in checks),
        "all_cash_replay_consistent": all(c.get("cash_replay_from_fills", {}).get("matches", False) for c in checks),
    }


def _broker_ledger(con: sqlite3.Connection) -> dict:
    return {
        "broker_accounts": _rows(
            con,
            "select id, name, broker, environment, access_mode, status, last_sync_at, last_error, is_default from broker_accounts",
        ),
        "account_snapshots": _rows(
            con,
            """select id, account_id, base_currency, total_equity, available_cash, holdings_value, unrealized_pnl,
                      positions_json, synced_at from account_snapshots order by id desc limit 5""",
        ),
        "execution_orders_count": int(con.execute("select count(*) from execution_orders").fetchone()[0]),
        "execution_fills_count": int(con.execute("select count(*) from execution_fills").fetchone()[0]),
        "orphan_fills": _rows(
            con,
            """select f.id, f.order_id, f.symbol, f.side, f.fill_qty, f.fill_price, f.filled_at
               from execution_fills f left join execution_orders o on o.id = f.order_id
               where o.id is null order by f.id""",
        ),
        "strategy_positions_count": int(con.execute("select count(*) from strategy_positions").fetchone()[0]),
        "legacy_simulated_account": _rows(con, "select * from simulated_account"),
        "shadow_tables": {
            "shadow_sessions": int(con.execute("select count(*) from shadow_sessions").fetchone()[0]),
            "shadow_trades": int(con.execute("select count(*) from shadow_trades").fetchone()[0]),
        },
        "anchors": {
            "record_execution_fills": _code_anchor("trading/execution_service.py", "def record_execution_fills"),
            "load_account_risk_context": _code_anchor("trading/execution_service.py", "def _load_account_risk_context"),
            "delete_broker_account": _code_anchor("trading/execution_service.py", "def delete_broker_account"),
            "deployment_step": _code_anchor("engine/deployments/deployment_runner.py", "def step_deployment"),
        },
    }


def _risk_section(con: sqlite3.Connection) -> dict:
    return {
        "risk_policies": _rows(con, "select * from risk_policies"),
        "anchors": {
            "valuation_trust_gate": _code_anchor("trading/risk_guard.py", "Valuation trust gate"),
            "equity_available_gate": _code_anchor("trading/risk_guard.py", "account_equity_available"),
            "risk_budget_gate": _code_anchor("trading/risk_guard.py", "max_risk_per_trade"),
            "position_limit": _code_anchor("trading/risk_guard.py", "max_position_pct"),
            "gross_limit": _code_anchor("trading/risk_guard.py", "max_gross_exposure_pct"),
            "drawdown_circuit_breaker": _code_anchor("trading/risk_guard.py", "total_drawdown_circuit_breaker"),
            "halve_drawdown_guard": _code_anchor("trading/risk_guard.py", "halve_drawdown_guard"),
            "mirror_conflict": _code_anchor("trading/risk_guard.py", "find_mirror_conflicts"),
            "risk_overlay": _code_anchor("engine/risk_overlay.py", "def apply_vol_target_overlay"),
            "daily_position_stops": _code_anchor("engine/risk_overlay.py", "def evaluate_daily_position_stops"),
        },
    }


def _tv_section(con: sqlite3.Connection) -> dict:
    return {
        "events": _rows(
            con,
            """select id, dedupe_key, raw_symbol, canonical_symbol, interval, signal_type, direction,
                      verdict, status, execution_policy, auto_executed, source_mode,
                      execution_order_id, ledger_entry_id, blocking_reasons_json, risk_guard_json,
                      note, received_at
               from tv_webhook_events order by id""",
        ),
        "duplicate_dedupe_keys": _rows(
            con, "select dedupe_key, count(*) c from tv_webhook_events group by dedupe_key having c > 1"
        ),
        "columns": [r["name"] for r in _rows(con, 'pragma table_info("tv_webhook_events")')],
        "anchors": {
            "verify_webhook_secret": _code_anchor("services/tv_webhook.py", "def verify_webhook_secret"),
            "dedupe_key_build": _code_anchor("services/tv_webhook.py", "dedupe_key = f\"tv:"),
            "ingest": _code_anchor("services/tv_webhook.py", "def ingest_tradingview_webhook"),
            "price_freshness_gate": _code_anchor("services/tv_webhook.py", "PRICE_STALE"),
            "route": _code_anchor("api/signals.py", "def api_ingest_tradingview_webhook"),
        },
    }


def _resend_section(con: sqlite3.Connection) -> dict:
    return {
        "service_connections": _rows(
            con,
            "select id, owner_scope, provider, status, masked_hint, last_verified_at, last_used_at, last_error "
            "from service_connections order by id",
        ),
        "daily_report_deliveries": _rows(
            con,
            """select id, report_date, kind, channel, provider, status, attempts, provider_message_id,
                      error_detail, trigger, claimed_at, sent_at, updated_at
               from daily_report_deliveries order by id desc limit 10""",
        ),
        "delivery_status_counts": _rows(
            con, "select status, count(*) c from daily_report_deliveries group by status"
        ),
        "provider_webhook_events_count": int(con.execute("select count(*) from provider_webhook_events").fetchone()[0]),
        "notification_deliveries_count": int(con.execute("select count(*) from notification_deliveries").fetchone()[0]),
        "anchors": {
            "resend_endpoint": _code_anchor("sentinel/email_providers.py", "RESEND_ENDPOINT"),
            "resend_configured": _code_anchor("sentinel/email_providers.py", "def _resend_configured"),
            "delivery_ledger": _code_anchor("sentinel/email_providers.py", "def "),
            "webhook_route": _code_anchor("api/settings_connections.py", "/api/webhooks/resend"),
            "webhook_signature": _code_anchor("api/settings_connections.py", "def _verify_resend_signature"),
            "report_delivery": _code_anchor("services/report_delivery.py", "def "),
        },
    }


def _reports_section(con: sqlite3.Connection) -> dict:
    return {
        "daily_briefs": _rows(con, "select id, date_str, l1_count, l2_count, l3_count, calendar_mode, created_at from daily_briefs order by id desc limit 10"),
        "daily_briefs_count": int(con.execute("select count(*) from daily_briefs").fetchone()[0]),
        "weekly_digests": _rows(
            con, "select id, period_key, week_start, week_end, length(full_markdown) len, created_at from weekly_digests order by id desc"
        ),
        "weekly_summary_keys": (
            list(json.loads(_rows(con, "select summary_json from weekly_digests order by id desc limit 1")[0]["summary_json"]).keys())
            if con.execute("select count(*) from weekly_digests").fetchone()[0]
            else []
        ),
        "anchors": {
            "daily_report": _code_anchor("decision/daily_report.py", "def generate_daily_report"),
            "watchlist_changes": _code_anchor("decision/daily_report.py", "def _compute_watchlist_changes"),
            "holdings_risk": _code_anchor("decision/daily_report.py", "持仓"),
            "shadow_section": _code_anchor("decision/daily_report.py", "shadow_info"),
            "v5_deployments_section": _code_anchor("decision/daily_report.py", "v5_deployments_info"),
            "weekly_generator": _code_anchor("decision/weekly_digest.py", "class WeeklyDigestGenerator"),
            "weekly_account_source": _code_anchor("decision/weekly_digest.py", "SimulatedAccount"),
            "weekly_push": _code_anchor("decision/weekly_digest.py", "def push_weekly_digest"),
        },
    }


def _independent_ledger() -> dict:
    script = REPO / "scripts" / "verify_ledger_independent.py"
    try:
        proc = subprocess.run(
            [str(BACKEND / ".venv" / "bin" / "python"), str(script), "--json"],
            cwd=str(REPO),
            capture_output=True,
            text=True,
            timeout=180,
        )
        try:
            parsed = json.loads(proc.stdout)
        except json.JSONDecodeError:
            parsed = {"raw_stdout": proc.stdout[:4000]}
        return {"exit_code": proc.returncode, "result": parsed, "stderr_tail": proc.stderr[-1500:]}
    except Exception as exc:  # pragma: no cover - evidence script must not crash
        return {"error": f"{type(exc).__name__}: {exc}"}


def main() -> int:
    con = _connect()
    try:
        evidence = {
            "generated_at_utc": datetime.now(timezone.utc).isoformat(),
            "repo_head": subprocess.run(
                ["git", "rev-parse", "HEAD"], cwd=str(REPO), capture_output=True, text=True
            ).stdout.strip(),
            "db": {
                "path": str(DB.relative_to(REPO)),
                "size_bytes": DB.stat().st_size,
                "sha256": _sha256(DB),
                "mtime_utc": datetime.fromtimestamp(DB.stat().st_mtime, timezone.utc).isoformat(),
            },
            "table_counts": _table_counts(
                con,
                [
                    "background_job_runs",
                    "universe_scan_runs",
                    "universe_scan_items",
                    "engine_deployments",
                    "engine_formal_signals",
                    "engine_virtual_orders",
                    "engine_virtual_positions",
                    "engine_virtual_valuations",
                    "engine_research_trials",
                    "signal_ledger_entries",
                    "simulated_account",
                    "broker_accounts",
                    "account_snapshots",
                    "execution_orders",
                    "execution_fills",
                    "strategy_positions",
                    "shadow_sessions",
                    "shadow_trades",
                    "risk_policies",
                    "tv_webhook_events",
                    "provider_webhook_events",
                    "service_connections",
                    "daily_briefs",
                    "daily_report_deliveries",
                    "weekly_digests",
                    "notification_deliveries",
                ],
            ),
            "jobs_and_universe": _job_section(con),
            "signals": _signal_section(con),
            "deployment_ledger": _deployment_ledger(con),
            "broker_ledger": _broker_ledger(con),
            "risk": _risk_section(con),
            "tradingview": _tv_section(con),
            "resend": _resend_section(con),
            "reports": _reports_section(con),
            "independent_ledger_verifier": _independent_ledger(),
        }
    finally:
        con.close()
    OUT.write_text(json.dumps(evidence, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote {OUT.relative_to(REPO)}")
    print(
        "deployment ledger:",
        {
            "equity": evidence["deployment_ledger"]["all_equity_consistent"],
            "holdings": evidence["deployment_ledger"]["all_holdings_consistent"],
            "holdings_count": evidence["deployment_ledger"]["all_holdings_count_consistent"],
            "cash_replay": evidence["deployment_ledger"]["all_cash_replay_consistent"],
        },
    )
    print("independent verifier:", evidence["independent_ledger_verifier"].get("exit_code"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
