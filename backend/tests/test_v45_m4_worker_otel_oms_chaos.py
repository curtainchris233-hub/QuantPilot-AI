"""Milestone M4 comprehensive unit & isolated paper chaos test suite (v4.5.0).

Covers:
  - F20 (B03, E06): Durable BackgroundJobRun atomic lease / heartbeat / stale recovery,
    strict C03 signal tier rank (L1=3 > L2=2 > L3=1), honest quant_worker.yml guards,
    HZ-07 stable provider idempotency_key across retries, and Resend query-before-retry
    reconciliation.
  - F21 (E07): Unified 9-subsystem health matrix (`subsystems_v2`), restricted vs offline
    semantics, OTel correlation headers (`X-Request-Id` / `X-Trace-Id`), oversized ID
    sanitization, traceback suppression, 7-domain bounded-cardinality metrics, and
    fail-closed secret-redacted `GET /api/settings/diagnostics/export`.
  - F22 (T01, T02): Freeze-on-Unknown OMS (`UNKNOWN_OUTCOME`), duplicate submission freeze,
    reconcile by `client_order_id`, `ExecutionFill` unique `venue_fill_id` deduplication,
    cancel-vs-fill race (`FILLED` / `CANCEL_PENDING` / `CANCEL_FAILED`), concurrent confirm
    CAS (`PENDING_CONFIRM -> CONFIRMING`), DB single-executor `ExecutorLease` with monotonic
    fencing tokens, Kill-Switch audit, and hard zero-live-orders invariant.

All external HTTP calls are deterministically mocked in-process (ZERO live orders,
ZERO real network calls).
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs

import httpx
import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

import database  # noqa: E402
import worker  # noqa: E402
from api.settings import router as settings_router  # noqa: E402
from config import settings  # noqa: E402
from models.monitor import BackgroundJobRun  # noqa: E402
from models.signal import DailyBrief, DailyReportDelivery  # noqa: E402
from models.trading import ExecutionFill, ExecutionOrder, ExecutorLease, StrategyPosition  # noqa: E402
from observability.telemetry import (  # noqa: E402
    OTEL_METRIC_DOMAINS,
    build_diagnostics_bundle,
    emit_structured_event,
    install_telemetry_middleware,
    metrics_registry,
    redact_sensitive_payload,
    sanitize_request_id,
)
from sentinel import email_providers  # noqa: E402
from services import realtime_monitor, report_delivery  # noqa: E402
from trading import execution_service  # noqa: E402


# ---------------------------------------------------------------------------
# Shared isolated DB fixture & deterministic in-process OKX Paper Chaos Venue
# ---------------------------------------------------------------------------


@pytest.fixture()
def isolated_m4_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Bind every test to an isolated SQLite database and reset adapter hooks."""
    db_file = tmp_path / "qp_m4_unit.sqlite3"
    db_url = f"sqlite:///{db_file}"
    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("RUNTIME_MODE", "cloud")
    monkeypatch.setenv("ALLOW_LIVE_TRADING", "false")
    monkeypatch.setenv("ENABLE_REAL_BROKER_TRADING", "false")

    database.rebind_database_engine(db_url)
    database.init_db()
    realtime_monitor.ensure_durable_job_run_schema()
    execution_service.ensure_trading_tables()
    execution_service.set_adapter_http_client_factory(None)
    # These chaos tests exercise OMS state transitions, not market-data discovery.
    # Pin the authoritative quote and ADV so an external provider's cached BTC price
    # cannot change the risk verdict before the broker fault is injected.
    monkeypatch.setattr(
        execution_service.gateway,
        "get_quote",
        lambda symbol, force_refresh=False: dict(
            {
                "symbol": symbol,
                "canonical_symbol": symbol,
                "quality_status": "REALTIME",
                "status": "OK",
            },
            price={
                "BTC-USDT": 68_000.0,
                "ETH-USDT": 3_200.0,
            }.get(str(symbol).upper(), 100.0),
        ),
    )
    monkeypatch.setattr(execution_service, "_estimate_20d_adv", lambda symbol: 10_000_000.0)

    yield db_url

    execution_service.set_adapter_http_client_factory(None)


class MockOkxPaperChaosVenue:
    """Deterministic in-process OKX V5 Demo/Paper venue with fault injection (ZERO live orders)."""

    def __init__(self) -> None:
        self.usdt_balance: float = 100_000.0
        self.spot_holdings: Dict[str, float] = {}
        self.orders_by_id: Dict[str, Dict[str, Any]] = {}
        self.orders_by_cl_id: Dict[str, str] = {}
        self.fills: List[Dict[str, Any]] = []
        self.place_order_calls: List[Dict[str, Any]] = []
        self.cancel_order_calls: List[Dict[str, Any]] = []
        self.order_query_calls: List[Dict[str, Any]] = []
        self.fail_next_place_order: Optional[Exception] = None
        self.accept_behind_timeout: bool = False
        self.on_cancel: str = "normal"  # normal | already_filled | cancel_pending | reject | timeout
        self.next_seq: int = 80001
        self._lock = threading.Lock()

    def record_fill(
        self,
        ord_id: str,
        cl_ord_id: str,
        inst_id: str,
        side: str,
        fill_sz: float,
        fill_px: float,
        fill_id: str,
        fee: float = -0.15,
    ) -> Dict[str, Any]:
        with self._lock:
            entry = {
                "instType": "SPOT",
                "instId": inst_id,
                "ordId": str(ord_id),
                "clOrdId": str(cl_ord_id),
                "tradeId": str(fill_id),
                "fillId": str(fill_id),
                "side": side.lower(),
                "fillSz": str(fill_sz),
                "fillPx": str(fill_px),
                "fee": str(fee),
                "feeCcy": "USDT",
                "ts": str(int(time.time() * 1000)),
            }
            self.fills.append(entry)
            row = self.orders_by_id.get(str(ord_id))
            if row is not None:
                seen = row.setdefault("_seen_fill_ids", set())
                if fill_id not in seen:
                    seen.add(fill_id)
                    new_acc = round(float(row.get("accFillSz") or 0.0) + fill_sz, 8)
                    row["accFillSz"] = str(new_acc)
                    row["avgPx"] = str(fill_px)
                    total_sz = float(row.get("sz") or fill_sz)
                    row["state"] = "filled" if new_acc >= total_sz - 1e-9 else "partially_filled"
                    base = inst_id.split("-")[0]
                    if side.upper() == "BUY":
                        self.spot_holdings[base] = round(self.spot_holdings.get(base, 0.0) + fill_sz, 8)
                        self.usdt_balance = max(0.0, round(self.usdt_balance - fill_sz * fill_px, 4))
            return entry

    def _serialize_order(self, row: Dict[str, Any]) -> Dict[str, Any]:
        return {k: v for k, v in row.items() if not k.startswith("_")}

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        method = request.method.upper()
        qs = parse_qs(request.url.query.decode("utf-8") if isinstance(request.url.query, bytes) else str(request.url.query))

        if path == "/api/v5/account/balance":
            details = [
                {
                    "ccy": "USDT",
                    "cashBal": f"{self.usdt_balance:.4f}",
                    "availBal": f"{self.usdt_balance:.4f}",
                    "frozenBal": "0",
                    "eqUsd": f"{self.usdt_balance:.4f}",
                }
            ]
            for ccy, qty in self.spot_holdings.items():
                if qty > 0:
                    details.append(
                        {
                            "ccy": ccy,
                            "cashBal": f"{qty:.8f}",
                            "availBal": f"{qty:.8f}",
                            "frozenBal": "0",
                            "eqUsd": f"{qty * 68000.0:.4f}",
                        }
                    )
            return httpx.Response(200, json={"code": "0", "msg": "", "data": [{"totalEq": "100000", "details": details}]})

        if path == "/api/v5/account/positions":
            return httpx.Response(200, json={"code": "0", "msg": "", "data": []})

        if path == "/api/v5/trade/orders-pending":
            with self._lock:
                open_rows = [
                    self._serialize_order(r)
                    for r in self.orders_by_id.values()
                    if r.get("state") in ("live", "partially_filled", "cancelling")
                ]
            return httpx.Response(200, json={"code": "0", "msg": "", "data": open_rows})

        if path == "/api/v5/trade/order" and method == "POST":
            body = json.loads(request.content.decode("utf-8") or "{}")
            with self._lock:
                self.place_order_calls.append(body)
                exc = self.fail_next_place_order
                self.fail_next_place_order = None
                accept_behind = self.accept_behind_timeout
                self.accept_behind_timeout = False

                def _create_venue_order() -> Dict[str, Any]:
                    cl_id = str(body.get("clOrdId") or "")
                    if cl_id and cl_id in self.orders_by_cl_id:
                        return self.orders_by_id[self.orders_by_cl_id[cl_id]]
                    oid = str(self.next_seq)
                    self.next_seq += 1
                    row = {
                        "ordId": oid,
                        "clOrdId": cl_id,
                        "instId": str(body.get("instId") or "BTC-USDT"),
                        "side": str(body.get("side") or "buy"),
                        "ordType": str(body.get("ordType") or "limit"),
                        "sz": str(body.get("sz") or "0"),
                        "px": str(body.get("px") or "68000"),
                        "accFillSz": "0",
                        "avgPx": "0",
                        "state": "live",
                    }
                    self.orders_by_id[oid] = row
                    if cl_id:
                        self.orders_by_cl_id[cl_id] = oid
                    return row

                if exc is not None:
                    if accept_behind:
                        _create_venue_order()
                    raise exc

                row = _create_venue_order()
                return httpx.Response(
                    200,
                    json={"code": "0", "msg": "", "data": [{"ordId": row["ordId"], "clOrdId": row["clOrdId"], "sCode": "0", "sMsg": ""}]},
                )

        if path == "/api/v5/trade/order" and method == "GET":
            ord_id = (qs.get("ordId") or [""])[0]
            cl_id = (qs.get("clOrdId") or [""])[0]
            with self._lock:
                self.order_query_calls.append({"ordId": ord_id, "clOrdId": cl_id})
                row = self.orders_by_id.get(ord_id) if ord_id else None
                if row is None and cl_id and cl_id in self.orders_by_cl_id:
                    row = self.orders_by_id.get(self.orders_by_cl_id[cl_id])
                if row is None:
                    return httpx.Response(200, json={"code": "51603", "msg": "Order does not exist", "data": []})
                return httpx.Response(200, json={"code": "0", "msg": "", "data": [self._serialize_order(row)]})

        if path == "/api/v5/trade/fills" and method == "GET":
            ord_id = (qs.get("ordId") or [""])[0]
            with self._lock:
                rows = [dict(f) for f in self.fills if not ord_id or f.get("ordId") == ord_id]
            return httpx.Response(200, json={"code": "0", "msg": "", "data": rows})

        if path == "/api/v5/trade/cancel-order" and method == "POST":
            body = json.loads(request.content.decode("utf-8") or "{}")
            with self._lock:
                self.cancel_order_calls.append(body)
                mode = self.on_cancel
                ord_id = str(body.get("ordId") or "")
                row = self.orders_by_id.get(ord_id)

            if mode == "timeout":
                raise httpx.ReadTimeout("Simulated OKX cancel timeout")

            if mode == "already_filled":
                if row is not None:
                    sz = float(row.get("sz") or 0.05)
                    px = float(row.get("px") or 68000.0)
                    self.record_fill(ord_id, row.get("clOrdId", ""), row.get("instId", "BTC-USDT"), row.get("side", "buy"), sz, px, f"FILL-RACE-{ord_id}")
                return httpx.Response(
                    200,
                    json={
                        "code": "0",
                        "msg": "",
                        "data": [{"ordId": ord_id, "sCode": "51400", "sMsg": "Cancellation failed as the order has been filled"}],
                    },
                )

            if mode == "cancel_pending":
                if row is not None:
                    row["state"] = "cancelling"
                return httpx.Response(
                    200,
                    json={"code": "0", "msg": "", "data": [{"ordId": ord_id, "sCode": "0", "sMsg": "", "state": "cancelling"}]},
                )

            if mode == "reject":
                return httpx.Response(
                    200,
                    json={"code": "0", "msg": "", "data": [{"ordId": ord_id, "sCode": "51402", "sMsg": "Cancel rejected by risk engine"}]},
                )

            if row is not None:
                row["state"] = "canceled"
            return httpx.Response(
                200,
                json={"code": "0", "msg": "", "data": [{"ordId": ord_id, "sCode": "0", "sMsg": ""}]},
            )

        return httpx.Response(404, json={"code": "404", "msg": f"Unhandled mock path {path}"})

    def make_client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self.handler), base_url="https://www.okx.com")


def _create_okx_paper_account(name: str = "OKX Paper Chaos") -> int:
    acct = execution_service.create_broker_account(
        {
            "name": name,
            "broker": "okx",
            "environment": "PAPER",
            "access_mode": "TRADE_ENABLED",
            "credentials": {
                "api_key": "okx_placeholder_key_m4",
                "api_secret": "okx_placeholder_secret_m4",
                "passphrase": "okx_placeholder_passphrase_m4",
            },
        }
    )
    execution_service.sync_broker_account(acct["id"])
    execution_service.update_risk_policy({"execution_mode": "SEMI_AUTO", "kill_switch_active": False})
    return int(acct["id"])


# ===========================================================================
# Section A: F20 — Durable Cloud Worker Lease, Heartbeat, Stale Recovery & CI
# ===========================================================================


def test_f20_durable_job_run_atomic_lease_claim_and_contention(isolated_m4_db):
    c1 = realtime_monitor.claim_durable_job_run(
        "daily_report_morning",
        business_key="daily-report:2026-11-28",
        owner_id="worker-alpha",
        ttl_seconds=120,
        input_version="v1",
    )
    assert c1["acquired"] is True
    assert c1["attempts"] == 1
    assert c1["lease_owner"] == "worker-alpha"

    # Competing worker MUST be blocked while lease is active
    c2 = realtime_monitor.claim_durable_job_run(
        "daily_report_morning",
        business_key="daily-report:2026-11-28",
        owner_id="worker-beta",
        ttl_seconds=120,
    )
    assert c2["acquired"] is False
    assert c2["reason"] == "LEASE_HELD"
    assert (c2["holder"] or {}).get("owner_id") == "worker-alpha"

    # Heartbeat by owner extends lease & advances stage; wrong owner is rejected
    assert (
        realtime_monitor.heartbeat_durable_job_run(
            c1["run_id"], "worker-beta", stage="HIJACK", lease_name=c1["lease_name"]
        )
        is False
    )
    assert (
        realtime_monitor.heartbeat_durable_job_run(
            c1["run_id"], "worker-alpha", stage="DELIVERING", ttl_seconds=180, lease_name=c1["lease_name"]
        )
        is True
    )

    # Completing marks OK and releases lease_expires_at
    realtime_monitor.complete_durable_job_run(
        c1["run_id"],
        "worker-alpha",
        status="OK",
        stage="COMPLETED",
        scanned_count=12,
        summary={"ok": True},
        lease_name=c1["lease_name"],
    )

    db = database.SessionLocal()
    try:
        row = db.query(BackgroundJobRun).filter_by(id=c1["run_id"]).first()
        assert row is not None
        assert row.status == "OK"
        assert row.stage == "COMPLETED"
        assert row.lease_owner == "worker-alpha"
        assert row.heartbeat_at is not None
        assert row.finished_at is not None
        assert row.lease_expires_at is None or row.lease_expires_at <= row.finished_at
    finally:
        db.close()

    # After release, another worker can acquire cleanly
    c3 = realtime_monitor.claim_durable_job_run(
        "daily_report_morning",
        business_key="daily-report:2026-11-28",
        owner_id="worker-gamma",
        ttl_seconds=120,
    )
    assert c3["acquired"] is True
    assert c3["attempts"] == 2
    realtime_monitor.complete_durable_job_run(
        c3["run_id"], "worker-gamma", status="OK", stage="COMPLETED", lease_name=c3["lease_name"]
    )


def test_f20_stale_lease_recovery_and_safe_takeover(isolated_m4_db):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    db = database.SessionLocal()
    try:
        stale = BackgroundJobRun(
            job_name="monitor_cycle",
            business_key="monitor:2026-11-28T08:00",
            status="RUNNING",
            stage="FETCHING_QUOTES",
            attempts=1,
            lease_owner="crashed-worker-01",
            heartbeat_at=now - timedelta(minutes=10),
            lease_expires_at=now - timedelta(minutes=5),
            started_at=now - timedelta(minutes=10),
        )
        db.add(stale)
        db.commit()
        stale_id = stale.id
    finally:
        db.close()

    recovered = realtime_monitor.recover_stale_job_runs(job_name="monitor_cycle")
    recovered_ids = [r["run_id"] for r in recovered]
    assert stale_id in recovered_ids

    # Takeover worker cleanly acquires a fresh lease on the same business_key
    takeover = realtime_monitor.claim_durable_job_run(
        "monitor_cycle",
        business_key="monitor:2026-11-28T08:00",
        owner_id="takeover-worker-02",
        ttl_seconds=120,
    )
    assert takeover["acquired"] is True
    assert takeover["lease_owner"] == "takeover-worker-02"
    assert takeover["run_id"] != stale_id
    assert takeover["attempts"] == 2

    db = database.SessionLocal()
    try:
        old_row = db.query(BackgroundJobRun).filter_by(id=stale_id).first()
        assert old_row.status == "FAILED"
        assert old_row.stage == "RECOVERED_STALE"
    finally:
        db.close()


def test_f20_worker_guard_and_monitor_status_exposes_lease_and_heartbeat(
    isolated_m4_db, monkeypatch: pytest.MonkeyPatch
):
    def fake_cycle(*, force_all_markets: bool = False, dispatch_notifications: bool = True):
        return {
            "status": "OK",
            "duration_ms": 42,
            "scanned_count": 5,
            "events_count": 1,
            "notifications_sent": 0,
        }

    monkeypatch.setattr(realtime_monitor, "run_monitor_cycle", fake_cycle)
    res = worker.run_monitor_daemon(once=True, include_alerts=False)
    assert res["status"] == "OK"
    assert res["lease_owner"]
    assert res["heartbeat_at"] is not None

    status = realtime_monitor.get_system_reliability_status()
    assert "worker_lease_summary" in status
    assert status["worker_lease_summary"]["latest_heartbeat_at"] is not None
    assert status["signal_tier_rank_policy"]["L1"] == 3
    assert status["signal_tier_rank_policy"]["L2"] == 2
    assert status["signal_tier_rank_policy"]["L3"] == 1

    job_map = {j["job_name"]: j for j in status["jobs"]}
    assert "monitor_cycle" in job_map
    mon_job = job_map["monitor_cycle"]
    assert mon_job["lease_owner"]
    assert mon_job["heartbeat_at"] is not None
    assert mon_job["latest_status"] == "OK"


def test_f20_signal_tier_rank_strict_c03_preservation(isolated_m4_db):
    assert realtime_monitor.LEVEL_RANK == {"L3": 1, "L2": 2, "L1": 3}
    assert realtime_monitor.LEVEL_RANK["L1"] > realtime_monitor.LEVEL_RANK["L2"] > realtime_monitor.LEVEL_RANK["L3"]

    # Insert L3 Watch then escalate to L1 Critical Exit — rank must never downgrade!
    res_l3 = realtime_monitor.upsert_signal_event(
        {
            "symbol": "AAPL",
            "market": "US",
            "strategy_name": "m4_c03_guard",
            "direction": "EXIT",
            "level": "L3",
            "category": "STRATEGY_SIGNAL",
            "title": "Watchlist touch",
            "reason": "Price near EMA20",
            "trigger_price": 215.0,
            "payload": {"t_quote_fetched_at": "2026-11-28T01:00:00Z"},
        },
        dispatch_notifications=False,
    )
    assert res_l3["action"] == "CREATED"
    assert res_l3["event"]["level"] == "L3"
    assert res_l3["event"]["level_rank"] == 1
    assert "latency_stages" in res_l3["event"]
    assert "confirmed_ts" in res_l3["event"]["latency_stages"]

    res_l1 = realtime_monitor.upsert_signal_event(
        {
            "symbol": "AAPL",
            "market": "US",
            "strategy_name": "m4_c03_guard",
            "direction": "EXIT",
            "level": "L1",
            "category": "HOLDING_RISK",
            "sub_type": "RISK_EXIT",
            "title": "Stop-loss breached",
            "reason": "Critical exit trigger",
            "trigger_price": 198.0,
        },
        dispatch_notifications=False,
    )
    assert res_l1["action"] == "ESCALATED"
    assert res_l1["event"]["level"] == "L1"
    assert res_l1["event"]["level_rank"] == 3

    # Attempting to overwrite with lower L3 on same active series MUST dedupe and keep L1 rank 3
    res_after = realtime_monitor.upsert_signal_event(
        {
            "symbol": "AAPL",
            "market": "US",
            "strategy_name": "m4_c03_guard",
            "direction": "EXIT",
            "level": "L3",
            "category": "STRATEGY_SIGNAL",
            "title": "Downgrade attempt",
            "reason": "Should keep L1",
            "trigger_price": 200.0,
        },
        dispatch_notifications=False,
    )
    assert res_after["action"] == "DEDUPED"
    assert res_after["event"]["level"] == "L1"
    assert res_after["event"]["level_rank"] == 3


def test_f20_quant_worker_workflow_honest_secret_and_shared_db_guards():
    # QuantPilot AI 2.0 retired 1.x cloud GitHub cron workflows in favor of the local isolated
    # sidecar `--job-worker`, optional 2c/2.5GB systemd VPS templates, and strict CI gates.
    wf_dir = REPO_ROOT / ".github" / "workflows"
    assert not (wf_dir / "quant_worker.yml").exists(), "Retired 1.x quant_worker.yml must remain absent in 2.0"
    assert not (wf_dir / "cron-daily-pipeline.yml").exists(), (
        "Retired 1.x cron-daily-pipeline.yml must remain absent in 2.0"
    )
    assert sorted(p.name for p in wf_dir.glob("*.yml")) == ["ci.yml", "desktop_packaging.yml"]

    ci_raw = (wf_dir / "ci.yml").read_text(encoding="utf-8")
    ci_parsed = yaml.safe_load(ci_raw)
    ci_triggers = ci_parsed.get("on") or ci_parsed.get(True) or {}
    assert "workflow_dispatch" in ci_triggers
    assert "schedule" not in ci_triggers
    assert "python scripts/security_scan.py" in ci_raw
    assert "python scripts/check_noqa_budget.py" in ci_raw
    assert "python scripts/check_openapi_sync.py" in ci_raw
    assert "sqlite:///${{ runner.temp }}/qp_independent_verify.db" in ci_raw

    sidecar_src = (REPO_ROOT / "desktop" / "scripts" / "sidecar_entrypoint.py").read_text(encoding="utf-8")
    assert '"--job-worker"' in sidecar_src
    assert 'ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})' in sidecar_src
    assert 'os.environ["RUNTIME_MODE"] = "local_research"' in sidecar_src
    assert 'os.environ["ENABLE_SCHEDULER"] = "false"' in sidecar_src
    assert "os.nice(10)" in sidecar_src
    assert "signal.SIGTERM" in sidecar_src

    vps_worker = (REPO_ROOT / "deploy" / "vps" / "quantpilot-vps-worker.service").read_text(encoding="utf-8")
    vps_api = (REPO_ROOT / "deploy" / "vps" / "quantpilot-vps-api.service").read_text(encoding="utf-8")
    vps_readme = (REPO_ROOT / "deploy" / "vps" / "README.md").read_text(encoding="utf-8")
    assert 'Environment="RUNTIME_MODE=vps_worker"' in vps_worker
    assert 'Environment="TRADING_LIVE_ENABLED=false"' in vps_worker
    assert 'Environment="ENABLE_SCHEDULER=false"' in vps_worker
    assert "--job-worker" in vps_worker
    assert "EnvironmentFile=-/etc/quantpilot-vps/env" in vps_worker
    assert "MemoryMax=1400M" in vps_worker
    assert "NoNewPrivileges=true" in vps_worker and "ProtectSystem=strict" in vps_worker
    assert "--host 127.0.0.1" in vps_api and 'Environment="TRADING_LIVE_ENABLED=false"' in vps_api
    assert "Zero Bidirectional SQLite Sync" in vps_readme


# ===========================================================================
# Section B: F20 — Provider-Idempotent Report Delivery (HZ-07) & Reconcile
# ===========================================================================


def _seed_daily_brief(date_str: str = "2026-11-28") -> Dict[str, Any]:
    payload = {
        "schema_version": "3.9",
        "date": date_str,
        "generated_at_bjt": f"{date_str} 08:00 BJT",
        "market_regime": "NORMAL",
        "vix_level": 16.2,
        "overview_summary": "M4 idempotency verification summary.",
        "focus_picks": [],
        "sections": {},
    }
    md_text = f"# QuantPilot Daily Report {date_str}\nSummary."
    html_text = f"<html><body><h1>QuantPilot Daily Report {date_str}</h1></body></html>"
    db = database.SessionLocal()
    try:
        row = DailyBrief(
            date_str=date_str,
            market_overview_json=json.dumps({"regime": "NORMAL", "vix": 16.2}),
            l1_count=0,
            l2_count=0,
            l3_count=0,
            full_markdown=md_text,
            report_json=json.dumps(payload, ensure_ascii=False),
            html_body=html_text,
            text_body=md_text,
            generated_at=datetime.now(timezone.utc).replace(tzinfo=None),
            calendar_mode="EXCHANGE_CALENDAR",
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        return {
            "id": int(row.id),
            "date": date_str,
            "markdown": md_text,
            "html": html_text,
            "text": md_text,
            "structured": payload,
        }
    finally:
        db.close()


def test_f20_hz07_stable_provider_idempotency_key_across_retries_and_reclaim(
    isolated_m4_db, monkeypatch: pytest.MonkeyPatch
):
    brief = _seed_daily_brief("2026-11-28")
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "resend")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_placeholder_m4_hz07_0001")
    monkeypatch.setattr(settings, "ALERT_EMAIL_FROM", "QuantPilot <reports@example.com>")
    monkeypatch.setattr(settings, "ALERT_EMAIL_TO", "ops@example.com")
    monkeypatch.setattr(report_delivery.time, "sleep", lambda _s: None)

    seen_keys: List[str] = []
    call_idx = {"n": 0}

    def fake_post(url: str, *, headers=None, json=None, timeout=None):  # noqa: A002
        call_idx["n"] += 1
        seen_keys.append((headers or {}).get("Idempotency-Key", ""))
        if call_idx["n"] <= 3:
            # Fail all 3 attempts on first delivery run -> row ends in FAILED
            return httpx.Response(503, text="Upstream busy", request=httpx.Request("POST", url))
        return httpx.Response(200, json={"id": "re_msg_ok_001"}, request=httpx.Request("POST", url))

    def fake_get(url: str, *, headers=None, timeout=None):
        return httpx.Response(200, json={"data": []}, request=httpx.Request("GET", url))

    monkeypatch.setattr(email_providers.httpx, "post", fake_post)
    monkeypatch.setattr(report_delivery.httpx, "get", fake_get)

    res1 = report_delivery.deliver_daily_report(
        report_date="2026-11-28",
        kind="SCHEDULED",
        channels=["email"],
        retry_backoff=(0.0, 0.0),
        brief_payload=brief,
    )
    assert res1["results"][0]["status"] == "FAILED"
    assert len(seen_keys) == 3

    # Second run reclaims the FAILED row and succeeds on attempt 4 — key MUST STILL BE IDENTICAL!
    res2 = report_delivery.deliver_daily_report(
        report_date="2026-11-28",
        kind="SCHEDULED",
        channels=["email"],
        retry_backoff=(0.0, 0.0),
        brief_payload=brief,
    )
    assert res2["results"][0]["status"] == "SENT"
    assert len(seen_keys) == 4
    assert len(set(seen_keys)) == 1, f"HZ-07 VIOLATION: Idempotency-Key mutated across retries: {seen_keys}"
    assert seen_keys[0] == "qp-daily-2026-11-28-email"
    assert "-a" not in seen_keys[0]


def test_f20_query_before_retry_reconciles_provider_accepted_behind_timeout(
    isolated_m4_db, monkeypatch: pytest.MonkeyPatch
):
    brief = _seed_daily_brief("2026-11-29")
    monkeypatch.setattr(settings, "EMAIL_PROVIDER", "resend")
    monkeypatch.setattr(settings, "RESEND_API_KEY", "re_placeholder_m4_qbr_0002")
    monkeypatch.setattr(settings, "ALERT_EMAIL_FROM", "QuantPilot <reports@example.com>")
    monkeypatch.setattr(settings, "ALERT_EMAIL_TO", "ops@example.com")
    monkeypatch.setattr(report_delivery.time, "sleep", lambda _s: None)

    post_calls: List[Dict[str, Any]] = []
    get_calls: List[str] = []

    def fake_post(url: str, *, headers=None, json=None, timeout=None):  # noqa: A002
        post_calls.append({"headers": dict(headers or {}), "body": dict(json or {})})
        raise httpx.ReadTimeout("Resend timed out after accepting email")

    def fake_get(url: str, *, headers=None, timeout=None):
        get_calls.append(url)
        expected_subject = post_calls[0]["body"]["subject"] if post_calls else "2026-11-29"
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "id": "msg_accepted_behind_timeout_777",
                        "to": ["ops@example.com"],
                        "subject": expected_subject,
                        "last_event": "accepted",
                    }
                ]
            },
            request=httpx.Request("GET", url),
        )

    monkeypatch.setattr(email_providers.httpx, "post", fake_post)
    monkeypatch.setattr(report_delivery.httpx, "get", fake_get)

    res = report_delivery.deliver_daily_report(
        report_date="2026-11-29",
        kind="SCHEDULED",
        channels=["email"],
        retry_backoff=(0.0, 0.0),
        brief_payload=brief,
    )
    item = res["results"][0]
    assert item["status"] == "SENT"
    assert item["delivery"]["delivery_stage"] == "PROVIDER_ACCEPTED"
    assert item["delivery"]["provider_message_id"] == "msg_accepted_behind_timeout_777"
    assert len(post_calls) == 1, "Query-before-retry must prevent duplicate POST after provider acceptance"
    assert len(get_calls) >= 1

    db = database.SessionLocal()
    try:
        row = db.query(DailyReportDelivery).filter_by(report_date="2026-11-29", channel="email").first()
        assert row is not None
        assert row.status == "SENT"
        assert row.provider_message_id == "msg_accepted_behind_timeout_777"
    finally:
        db.close()


# ===========================================================================
# Section C: F21 — Unified 9-Subsystem Health Matrix, OTel & Redaction
# ===========================================================================


def _build_observability_test_app(*, public_read_only: bool = False) -> FastAPI:
    app = FastAPI()
    install_telemetry_middleware(app)
    if public_read_only:
        @app.middleware("http")
        async def _inject_public_auth(request, call_next):
            request.state.can_access_private_data = False
            request.state.viewer_role = "public"
            return await call_next(request)
    app.include_router(settings_router)

    @app.get("/api/test/boom")
    def boom_route():
        raise RuntimeError("Synthetic failure carrying sk-placeholder-boom-secret-1234567890")

    return app


def test_f21_health_exposes_exact_9_subsystems_v2_and_distinguishes_restricted_vs_offline(
    isolated_m4_db,
):
    app = _build_observability_test_app(public_read_only=True)
    client = TestClient(app)

    resp = client.get("/api/settings/health", headers={"X-Request-Id": "req-m4-health-001"})
    assert resp.status_code == 200, resp.text
    assert resp.headers.get("X-Request-Id") == "req-m4-health-001"
    assert resp.headers.get("X-Trace-Id") and len(resp.headers["X-Trace-Id"]) >= 16

    body = resp.json()
    sub_v2 = body.get("subsystems_v2")
    assert isinstance(sub_v2, dict)
    expected_keys = {
        "auth",
        "local_engine",
        "data_feeds",
        "cloud_api",
        "background_scan",
        "daily_report_scheduler",
        "notification_channels",
        "broker_execution",
        "database",
    }
    assert set(sub_v2.keys()) == expected_keys
    assert sub_v2["database"]["status"] == "healthy"
    assert sub_v2["cloud_api"]["status"] == "healthy"
    # Public unauthenticated visitor in cloud mode MUST see auth=restricted (NOT offline)
    assert sub_v2["auth"]["status"] == "restricted"
    assert sub_v2["auth"]["status"] != "offline"
    for key, item in sub_v2.items():
        assert item["status"] in (
            "healthy",
            "idle",
            "disabled",
            "not_applicable",
            "degraded",
            "stale",
            "restricted",
            "unconfigured",
            "offline",
        ), key
        assert isinstance(item.get("label_zh"), str) and item["label_zh"]


def test_f21_telemetry_middleware_sanitizes_oversized_request_id_and_suppresses_tracebacks(
    isolated_m4_db,
):
    app = _build_observability_test_app()
    client = TestClient(app, raise_server_exceptions=False)

    oversized_id = "bad_req_" + ("A" * 2048) + "\r\nInjected: true"
    sanitized = sanitize_request_id(oversized_id)
    assert len(sanitized) <= 128
    assert "\r" not in sanitized and "\n" not in sanitized

    resp = client.get("/api/settings/health", headers={"X-Request-Id": "X" * 1024})
    assert resp.status_code == 200
    echoed_id = resp.headers.get("X-Request-Id", "")
    assert 0 < len(echoed_id) <= 128
    assert resp.headers.get("X-Trace-Id")

    boom = client.get("/api/test/boom")
    assert boom.status_code == 500
    assert "Traceback (most recent call last)" not in boom.text
    assert "sk-placeholder-boom-secret-1234567890" not in boom.text
    assert boom.headers.get("X-Request-Id")
    assert boom.headers.get("X-Trace-Id")


def test_f21_diagnostics_export_strict_redaction_and_bounded_cardinality(
    isolated_m4_db, monkeypatch: pytest.MonkeyPatch
):
    llm_secret = "sk-placeholder-m4-llm-11111111111111111111"
    resend_secret = "re_placeholder_m4_resend_22222222222222222"
    internal_secret = "placeholder-internal-service-secret-333333"
    local_token = "placeholder-local-desktop-token-4444444444"
    cookie_secret = "qp_session_placeholder_cookie_555555555555"

    monkeypatch.setenv("LLM_API_KEY", llm_secret)
    monkeypatch.setenv("RESEND_API_KEY", resend_secret)
    monkeypatch.setenv("INTERNAL_SERVICE_SECRET", internal_secret)
    monkeypatch.setenv("LOCAL_API_TOKEN", local_token)

    # Emit metrics across all 7 domains and attempt high-cardinality label pollution
    for dom in OTEL_METRIC_DOMAINS:
        metrics_registry.increment(dom, "m4_domain_probe_total", 1.0, labels={"status": "ok", "channel": "unit"})
    metrics_registry.increment(
        "data_requests",
        "http_requests_total",
        1.0,
        labels={"status": "200", "request_id": "raw-req-leak-999", "email": "user@example.com"},
    )
    emit_structured_event(
        "cloud_api",
        "diagnostic_secret_probe",
        fields={
            "note": f"Attempted leak {llm_secret} and {resend_secret} and {internal_secret}",
            "api_key": llm_secret,
            "cookie": f"qp_session={cookie_secret}",
        },
    )

    app = _build_observability_test_app()
    client = TestClient(app)

    # Send 80 requests with distinct X-Request-Id values to verify metrics remain bounded
    for i in range(80):
        r = client.get("/api/settings/health", headers={"X-Request-Id": f"high-card-req-{i:04d}"})
        assert r.status_code == 200

    export = client.get(
        "/api/settings/diagnostics/export",
        headers={
            "Authorization": f"Bearer {local_token}",
            "Cookie": f"qp_session={cookie_secret}",
            "X-Internal-Service-Secret": internal_secret,
        },
    )
    assert export.status_code == 200, export.text
    body = export.json()
    raw_dump = json.dumps(body, ensure_ascii=False)

    # 1) Strict fail-closed secret redaction
    for secret in (llm_secret, resend_secret, internal_secret, local_token, cookie_secret):
        assert secret not in raw_dump, f"Secret leaked in diagnostics export: {secret[:12]}..."

    # 2) All 7 OTel observability domains present
    domains = body["metrics"]["domains"]
    assert set(domains.keys()) == set(OTEL_METRIC_DOMAINS)
    assert set(body["telemetry"]["domains"].keys()) == set(OTEL_METRIC_DOMAINS)

    # 3) Bounded cardinality: raw request IDs & emails must NOT appear in metrics snapshot
    metrics_dump = json.dumps(body["metrics"], ensure_ascii=False)
    assert "raw-req-leak-999" not in metrics_dump
    assert "user@example.com" not in metrics_dump
    assert "high-card-req-0079" not in metrics_dump

    # 4) Verify redact_sensitive_payload preserves non-secret subsystem structure ("auth" key intact!)
    redacted_check = redact_sensitive_payload({"subsystems_v2": {"auth": {"status": "restricted"}}})
    assert redacted_check["subsystems_v2"]["auth"]["status"] == "restricted"


# ===========================================================================
# Section D: F22 — Freeze-on-Unknown OMS & Isolated Paper Chaos Suite
# ===========================================================================


def test_f22_chaos_broker_timeout_sets_unknown_outcome_freezes_resubmit_and_reconciles_by_clordid(
    isolated_m4_db,
):
    venue = MockOkxPaperChaosVenue()
    execution_service.set_adapter_http_client_factory(lambda _acct: venue.make_client())
    acct_id = _create_okx_paper_account("OKX Timeout Freeze Chaos")

    # 1) Inject ReadTimeout AFTER venue accepts order behind timeout
    venue.fail_next_place_order = httpx.ReadTimeout("Simulated OKX gateway timeout")
    venue.accept_behind_timeout = True

    intent_res = execution_service.submit_order_intent(
        {
            "account_id": acct_id,
            "symbol": "BTC-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.05,
            "limit_price": 68000.0,
            "stop_loss_price": 65000.0,
            "client_order_id": "QPCHAOSM4001",
        }
    )
    ord_id = intent_res["order"]["id"]
    assert intent_res["order"]["status"] == "PENDING_CONFIRM"

    conf_res = execution_service.confirm_pending_order(ord_id)
    assert conf_res["order"]["status"] == "UNKNOWN_OUTCOME"
    assert len(venue.place_order_calls) == 1

    # 2) Attempt duplicate resubmit on same (account_id, symbol) MUST be frozen (0 extra broker POSTs)
    dup_res = execution_service.submit_order_intent(
        {
            "account_id": acct_id,
            "symbol": "BTC-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.05,
            "limit_price": 68000.0,
            "stop_loss_price": 65000.0,
            "client_order_id": "QPCHAOSM4002",
        }
    )
    assert dup_res["order"]["status"] == "RISK_REJECTED"
    assert dup_res["risk_evaluation"]["allowed"] is False
    assert len(venue.place_order_calls) == 1, "Duplicate order transmitted while UNKNOWN_OUTCOME freeze active!"

    # 3) Reconcile queries venue by clOrdId, backfills broker_order_id, and unfreezes to SUBMITTED
    rec = execution_service.reconcile_account_orders(acct_id)
    assert rec["reconciled_unknown_count"] == 1
    assert any(q["clOrdId"] == "QPCHAOSM4001" for q in venue.order_query_calls)

    orders = execution_service.list_execution_orders(account_id=acct_id)["orders"]
    resolved = next(o for o in orders if o["id"] == ord_id)
    assert resolved["status"] == "SUBMITTED"
    assert resolved["broker_order_id"]

    # 4) Second timeout where venue did NOT accept (51603 confirmed not-found) -> resolves to FAILED
    venue.fail_next_place_order = httpx.ReadTimeout("Dropped before venue ingress")
    venue.accept_behind_timeout = False
    intent2 = execution_service.submit_order_intent(
        {
            "account_id": acct_id,
            "symbol": "ETH-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 1.0,
            "limit_price": 3200.0,
            "stop_loss_price": 2900.0,
            "client_order_id": "QPCHAOSM451603",
        }
    )
    conf2 = execution_service.confirm_pending_order(intent2["order"]["id"])
    assert conf2["order"]["status"] == "UNKNOWN_OUTCOME"

    rec2 = execution_service.reconcile_account_orders(acct_id)
    assert rec2["reconciled_unknown_count"] == 1
    orders2 = execution_service.list_execution_orders(account_id=acct_id)["orders"]
    resolved2 = next(o for o in orders2 if o["id"] == intent2["order"]["id"])
    assert resolved2["status"] == "FAILED"


def test_f22_chaos_duplicate_venue_fill_id_deduplicated_in_execution_fills(isolated_m4_db):
    venue = MockOkxPaperChaosVenue()
    execution_service.set_adapter_http_client_factory(lambda _acct: venue.make_client())
    acct_id = _create_okx_paper_account("OKX Fill Dedupe Chaos")

    intent = execution_service.submit_order_intent(
        {
            "account_id": acct_id,
            "symbol": "BTC-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.10,
            "limit_price": 68000.0,
            "stop_loss_price": 65000.0,
            "client_order_id": "QPDUPM401",
            "strategy_id": "momentum_m4",
        }
    )["order"]
    confirmed = execution_service.confirm_pending_order(intent["id"])["order"]
    venue_ord_id = confirmed["broker_order_id"]
    assert venue_ord_id

    # Inject duplicate identical venue_fill_id twice into venue fills stream
    venue.record_fill(venue_ord_id, "QPDUPM401", "BTC-USDT", "BUY", 0.05, 68000.0, "FILL-M4-DUP-9001")
    venue.fills.append(dict(venue.fills[-1]))

    r1 = execution_service.reconcile_account_orders(acct_id)
    r2 = execution_service.reconcile_account_orders(acct_id)
    assert r1["fills_inserted_count"] == 1
    assert r1["fills_deduped_count"] >= 1
    assert r2["fills_inserted_count"] == 0
    assert r2["fills_deduped_count"] >= 2

    fills_list = execution_service.list_execution_fills(order_id=intent["id"])
    assert fills_list["count"] == 1
    assert fills_list["items"][0]["venue_fill_id"] == "FILL-M4-DUP-9001"

    orders = execution_service.list_execution_orders(account_id=acct_id)["orders"]
    ord_after = next(o for o in orders if o["id"] == intent["id"])
    assert ord_after["status"] == "PARTIALLY_FILLED"
    assert float(ord_after["filled_qty"]) == pytest.approx(0.05, abs=1e-6)

    db = database.SessionLocal()
    try:
        assert db.query(ExecutionFill).filter_by(venue_fill_id="FILL-M4-DUP-9001").count() == 1
        pos = db.query(StrategyPosition).filter_by(account_id=acct_id, symbol="BTC-USDT", strategy_id="momentum_m4").first()
        assert pos is not None
        assert float(pos.quantity) == pytest.approx(0.05, abs=1e-6)
    finally:
        db.close()


def test_f22_chaos_cancel_vs_fill_race_already_filled_cancel_pending_and_cancel_failed(
    isolated_m4_db,
):
    venue = MockOkxPaperChaosVenue()
    execution_service.set_adapter_http_client_factory(lambda _acct: venue.make_client())
    acct_id = _create_okx_paper_account("OKX Cancel Race Chaos")

    # 1) Already filled race (51400): MUST preserve FILLED & never mark CANCELLED
    o1 = execution_service.submit_order_intent(
        {
            "account_id": acct_id,
            "symbol": "BTC-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.05,
            "limit_price": 68000.0,
            "stop_loss_price": 65000.0,
            "client_order_id": "QPRACEFILL01",
        }
    )["order"]
    o1 = execution_service.confirm_pending_order(o1["id"])["order"]

    venue.on_cancel = "already_filled"
    c1 = execution_service.cancel_execution_order(o1["id"])
    assert c1["order"]["status"] == "FILLED"
    assert float(c1["order"]["filled_qty"]) == pytest.approx(0.05, abs=1e-6)

    # 2) Venue cancelling -> OMS CANCEL_PENDING, then reconcile completes CANCELLED
    venue.on_cancel = "normal"
    o2 = execution_service.submit_order_intent(
        {
            "account_id": acct_id,
            "symbol": "BTC-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.05,
            "limit_price": 67500.0,
            "stop_loss_price": 65000.0,
            "client_order_id": "QPRACEPEND02",
        }
    )["order"]
    o2 = execution_service.confirm_pending_order(o2["id"])["order"]

    venue.on_cancel = "cancel_pending"
    c2 = execution_service.cancel_execution_order(o2["id"])
    assert c2["order"]["status"] == "CANCEL_PENDING"

    # Once venue transitions from cancelling -> canceled, reconcile finalizes CANCELLED
    venue.orders_by_id[o2["broker_order_id"]]["state"] = "canceled"
    rec = execution_service.reconcile_account_orders(acct_id)
    assert rec["reconciled_cancelled_count"] == 1
    o2_after = next(o for o in execution_service.list_execution_orders(account_id=acct_id)["orders"] if o["id"] == o2["id"])
    assert o2_after["status"] == "CANCELLED"

    # 3) Venue rejects cancel without fill -> OMS CANCEL_FAILED (never silently CANCELLED)
    venue.on_cancel = "normal"
    o3 = execution_service.submit_order_intent(
        {
            "account_id": acct_id,
            "symbol": "ETH-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 1.0,
            "limit_price": 3100.0,
            "stop_loss_price": 2900.0,
            "client_order_id": "QPRACEFAIL03",
        }
    )["order"]
    o3 = execution_service.confirm_pending_order(o3["id"])["order"]

    venue.on_cancel = "reject"
    c3 = execution_service.cancel_execution_order(o3["id"])
    assert c3["order"]["status"] == "CANCEL_FAILED"

    # 4) Cancel transport timeout -> OMS CANCEL_PENDING (safe pending reconciliation)
    venue.on_cancel = "timeout"
    c3_timeout = execution_service.cancel_execution_order(o3["id"])
    assert c3_timeout["order"]["status"] == "CANCEL_PENDING"


def test_f22_chaos_concurrent_confirm_cas_submits_exactly_one_broker_order(isolated_m4_db):
    venue = MockOkxPaperChaosVenue()
    execution_service.set_adapter_http_client_factory(lambda _acct: venue.make_client())
    acct_id = _create_okx_paper_account("OKX CAS Concurrency Chaos")

    intent = execution_service.submit_order_intent(
        {
            "account_id": acct_id,
            "symbol": "BTC-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.02,
            "limit_price": 68000.0,
            "stop_loss_price": 65000.0,
            "client_order_id": "QPCASM4001",
            "force_human_confirm": True,
        }
    )["order"]
    assert intent["status"] == "PENDING_CONFIRM"
    venue.place_order_calls.clear()

    n_threads = 6
    barrier = threading.Barrier(n_threads)
    results: List[str] = []
    lock = threading.Lock()

    def worker_confirm() -> None:
        barrier.wait()
        try:
            res = execution_service.confirm_pending_order(intent["id"])
            with lock:
                results.append(f"OK:{res['order']['status']}")
        except ValueError as exc:
            with lock:
                results.append(f"CONFLICT:{exc}")

    threads = [threading.Thread(target=worker_confirm) for _ in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=15)

    assert len(results) == n_threads
    assert len(venue.place_order_calls) == 1, f"CAS violation: sent {len(venue.place_order_calls)} broker orders!"
    assert any(r == "OK:SUBMITTED" for r in results)


def test_f22_chaos_db_single_executor_lease_blocks_split_brain_and_monotonic_fencing(isolated_m4_db):
    venue = MockOkxPaperChaosVenue()
    execution_service.set_adapter_http_client_factory(lambda _acct: venue.make_client())
    acct_id = _create_okx_paper_account("OKX Lease Split-Brain Chaos")
    lease_key = f"oms:account:{acct_id}"

    # Primary executor holds the DB single-executor lease
    with execution_service.executor_lease_guard(lease_key, owner_id="executor-primary", ttl_seconds=60) as lease1:
        assert lease1["acquired"] is True
        token1 = int(lease1["fencing_token"])
        assert token1 >= 1

        # Competing executor cannot steal active lease
        contend = execution_service.acquire_executor_lease(lease_key, owner_id="executor-rogue", ttl_seconds=60)
        assert contend["acquired"] is False
        assert (contend["holder"] or {}).get("owner_id") == "executor-primary"

        # Executing an order while another executor holds the lease MUST fail safely with 0 broker POSTs
        intent = execution_service.submit_order_intent(
            {
                "account_id": acct_id,
                "symbol": "BTC-USDT",
                "side": "BUY",
                "order_type": "LIMIT",
                "quantity": 0.02,
                "limit_price": 68000.0,
                "stop_loss_price": 65000.0,
                "client_order_id": "QPLEASEBLOCK01",
                "force_human_confirm": True,
            }
        )["order"]
        venue.place_order_calls.clear()
        blocked = execution_service.confirm_pending_order(intent["id"])
        assert blocked["order"]["status"] == "RISK_REJECTED"
        assert "EXECUTOR_LEASE_CONFLICT" in (blocked["order"].get("reject_reason") or "")
        assert len(venue.place_order_calls) == 0

    # After release, secondary acquires with strictly monotonic fencing_token
    lease2 = execution_service.acquire_executor_lease(lease_key, owner_id="executor-secondary", ttl_seconds=60)
    assert lease2["acquired"] is True
    assert int(lease2["fencing_token"]) == token1 + 1
    assert execution_service.release_executor_lease(lease_key, "executor-secondary") is True

    db = database.SessionLocal()
    try:
        row = db.query(ExecutorLease).filter_by(lease_key=lease_key).first()
        assert row is not None
        assert row.fencing_token == token1 + 1
    finally:
        db.close()


def test_f22_chaos_kill_switch_audit_and_zero_live_order_hard_block(isolated_m4_db):
    venue = MockOkxPaperChaosVenue()
    execution_service.set_adapter_http_client_factory(lambda _acct: venue.make_client())
    paper_id = _create_okx_paper_account("OKX KillSwitch Paper")

    # Submit one normal SUBMITTED order and one UNKNOWN_OUTCOME order
    o_open = execution_service.submit_order_intent(
        {
            "account_id": paper_id,
            "symbol": "BTC-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.02,
            "limit_price": 67000.0,
            "stop_loss_price": 64000.0,
            "client_order_id": "QPKSOPEN01",
        }
    )["order"]
    o_open = execution_service.confirm_pending_order(o_open["id"])["order"]
    assert o_open["status"] == "SUBMITTED"

    venue.fail_next_place_order = httpx.ReadTimeout("Timeout before kill-switch")
    o_unk = execution_service.submit_order_intent(
        {
            "account_id": paper_id,
            "symbol": "ETH-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.5,
            "limit_price": 3100.0,
            "stop_loss_price": 2800.0,
            "client_order_id": "QPKSUNK02",
        }
    )["order"]
    o_unk = execution_service.confirm_pending_order(o_unk["id"])["order"]
    assert o_unk["status"] == "UNKNOWN_OUTCOME"

    ks = execution_service.set_kill_switch(active=True, reason="M4 Chaos Drill", cancel_open_orders=True)
    assert ks["policy"]["kill_switch_active"] is True
    assert ks["scope"]["liquidates_existing_positions"] is False
    assert ks["audit"]["trace_id"]
    assert o_open["id"] in ks["audit"]["cancelled_order_ids"]
    assert o_unk["id"] in ks["audit"]["unknown_frozen_order_ids"]

    # Confirm UNKNOWN_OUTCOME order remained frozen and untouched
    orders = execution_service.list_execution_orders(account_id=paper_id)["orders"]
    assert next(o for o in orders if o["id"] == o_unk["id"])["status"] == "UNKNOWN_OUTCOME"

    # Re-disable kill-switch, create a locked LIVE account, and verify ZERO live orders can transmit
    execution_service.set_kill_switch(active=False, reason="Reset after drill", cancel_open_orders=False)
    live_acct = execution_service.create_broker_account(
        {
            "name": "OKX Live Hard-Blocked",
            "broker": "okx",
            "environment": "LIVE",
            "access_mode": "TRADE_ENABLED",
            "credentials": {
                "api_key": "okx_placeholder_live_key",
                "api_secret": "okx_placeholder_live_secret",
                "passphrase": "okx_placeholder_live_passphrase",
            },
        }
    )
    venue.place_order_calls.clear()
    live_try = execution_service.submit_order_intent(
        {
            "account_id": live_acct["id"],
            "symbol": "BTC-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.01,
            "limit_price": 68000.0,
            "stop_loss_price": 65000.0,
            "client_order_id": "QPLIVEM4BLOCK",
        }
    )
    assert live_try["order"]["status"] == "RISK_REJECTED"
    assert live_try["risk_evaluation"]["allowed"] is False
    assert len(venue.place_order_calls) == 0, "ZERO live orders may ever be transmitted!"
