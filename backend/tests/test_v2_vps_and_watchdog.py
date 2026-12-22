"""Tests for QuantPilot AI 2.0 optional 2c/2.5GB VPS plugin, `--job-worker`, and zero-orphan watchdog.

Verifies:
  - VPS default `UNCONFIGURED` state (zero errors, zero UI noise, live execution locked off)
  - All 7 honest heartbeat states (`UNCONFIGURED`, `HEALTHY`, `STALE`, `DEGRADED_MEMORY_PRESSURE`,
    `SYNC_CONFLICT`, `AUTH_FAILED`, `OFFLINE`), including `available_ram_mb < 350 -> DEGRADED_MEMORY_PRESSURE`
  - Deterministic SHA-256 content-addressed `FrozenWorkerBundle` (no SQLite files, no secrets)
  - Idempotent `REMOTE_VPS` result pull keyed by `(idempotency_key, bundle_sha256)`
  - Hard 2c / 2.5 GB quota rejection -> HTTP 422 `WORKLOAD_EXCEEDS_VPS_QUOTA` for:
      * `symbol_count > 100`
      * `job_type in {"ml_retrain", "large_evolution", "full_universe_factor_ml"}`
      * `trial_count > 100`
      * `estimated_peak_rss_mb > 1350`
      * `available_ram_mb < 350`
  - FastAPI endpoints `/api/v2/vps/status`, `/api/v2/vps/bundle/build`, `/api/v2/vps/workload/admit`
    with explicit Pydantic v2 `response_model`
  - Minimal 2c / 2.5 GB deployment templates in `deploy/vps/`
  - `sidecar_entrypoint.py --self-check` passes with `lxml`, `polars`, `pyarrow`, `cvxpy`, `skfolio`
    and WITHOUT requiring `duckdb`
  - `--job-worker` isolated execution (`ping_sleep`, `factor_scan`, `backtest`) and `SIGTERM -> SIGKILL`
    cancellation terminating within 3 seconds
  - Real `SIGKILL` (`kill -9`) parent watchdog test proving child exits automatically within 3 seconds (0 orphans)
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest
from starlette.exceptions import HTTPException as StarletteHTTPException

from api.v2_workbench import router as v2_workbench_router
from jobs.runner import _terminate_subprocess_hard, spawn_isolated_job_worker
from main import app as main_app
from main import quantpilot_http_exception_handler
from schemas.v2_vps import (
    V2FrozenBundleResponse,
    V2VpsAdmissionResponse,
    V2VpsStatusResponse,
)
from vps.remote_worker import (
    VPS_QUOTA_ERROR_CODE,
    VpsHeartbeatState,
    VpsQuotaExceededError,
    VpsSyncConflictError,
    admit_vps_workload,
    build_frozen_worker_bundle,
    evaluate_vps_heartbeat,
    get_vps_status,
    ingest_remote_result_idempotent,
    reset_remote_result_registry,
    verify_frozen_worker_bundle,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
SIDECAR_ENTRY = REPO_ROOT / "desktop" / "scripts" / "sidecar_entrypoint.py"
DEPLOY_VPS_DIR = REPO_ROOT / "deploy" / "vps"


def _make_v2_vps_client() -> TestClient:
    app = FastAPI()
    app.add_exception_handler(StarletteHTTPException, quantpilot_http_exception_handler)
    app.include_router(v2_workbench_router)
    return TestClient(app)


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        # os.kill(pid, 0) terminates a process on Windows. Only observe its handle.
        import _winapi

        try:
            handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, pid)
        except PermissionError:
            return True
        except OSError as exc:
            if exc.winerror == 87:  # ERROR_INVALID_PARAMETER for a nonexistent PID
                return False
            raise
        try:
            return _winapi.WaitForSingleObject(handle, 0) == _winapi.WAIT_TIMEOUT
        finally:
            _winapi.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _synthetic_bars(count: int = 80, base_price: float = 100.0) -> List[Dict[str, Any]]:
    start = datetime(2025, 1, 2, tzinfo=timezone.utc)
    bars: List[Dict[str, Any]] = []
    price = base_price
    for idx in range(count):
        day = start + timedelta(days=idx)
        delta = 1.2 if (idx % 7) in (0, 1, 2, 3, 4) else -1.5
        open_p = round(price, 4)
        close_p = round(max(5.0, price + delta), 4)
        high_p = round(max(open_p, close_p) + 0.8, 4)
        low_p = round(max(1.0, min(open_p, close_p) - 0.7), 4)
        bars.append(
            {
                "date": day.strftime("%Y-%m-%d"),
                "open": open_p,
                "high": high_p,
                "low": low_p,
                "close": close_p,
                "volume": float(1_000_000 + idx * 5_000),
            }
        )
        price = close_p
    return bars


def test_vps_default_unconfigured_and_7_state_heartbeat_transitions(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("QUANTPILOT_VPS_URL", raising=False)
    monkeypatch.delenv("QP_VPS_URL", raising=False)

    expected_states = {
        "UNCONFIGURED",
        "HEALTHY",
        "STALE",
        "DEGRADED_MEMORY_PRESSURE",
        "SYNC_CONFLICT",
        "AUTH_FAILED",
        "OFFLINE",
    }
    assert {s.value for s in VpsHeartbeatState} == expected_states

    default_status = get_vps_status()
    assert default_status["state"] == VpsHeartbeatState.UNCONFIGURED.value
    assert default_status["configured"] is False
    assert default_status["can_dispatch"] is False
    assert default_status["dispatch_paused"] is True
    assert default_status["ui_noise_suppressed"] is True
    assert default_status["live_execution_locked_off"] is True
    assert default_status["bidirectional_sqlite_sync_allowed"] is False

    # HEALTHY
    healthy = evaluate_vps_heartbeat(
        configured=True,
        reachable=True,
        auth_ok=True,
        available_ram_mb=920.0,
        rss_mb=380.0,
        heartbeat_age_seconds=12.0,
    )
    assert healthy["state"] == VpsHeartbeatState.HEALTHY.value
    assert healthy["can_dispatch"] is True
    assert healthy["dispatch_paused"] is False

    # DEGRADED_MEMORY_PRESSURE (available_ram_mb < 350 forces paused dispatch)
    degraded = evaluate_vps_heartbeat(
        configured=True,
        reachable=True,
        auth_ok=True,
        available_ram_mb=349.0,
        rss_mb=1180.0,
        heartbeat_age_seconds=10.0,
    )
    assert degraded["state"] == VpsHeartbeatState.DEGRADED_MEMORY_PRESSURE.value
    assert degraded["can_dispatch"] is False
    assert degraded["dispatch_paused"] is True

    # Boundary: available_ram_mb == 350 remains HEALTHY
    boundary_ok = evaluate_vps_heartbeat(
        configured=True,
        reachable=True,
        auth_ok=True,
        available_ram_mb=350.0,
        heartbeat_age_seconds=10.0,
    )
    assert boundary_ok["state"] == VpsHeartbeatState.HEALTHY.value
    assert boundary_ok["can_dispatch"] is True

    # STALE (> 60s heartbeat age)
    stale = evaluate_vps_heartbeat(
        configured=True,
        reachable=True,
        auth_ok=True,
        available_ram_mb=900.0,
        heartbeat_age_seconds=75.0,
    )
    assert stale["state"] == VpsHeartbeatState.STALE.value
    assert stale["dispatch_paused"] is True

    # SYNC_CONFLICT
    conflict = evaluate_vps_heartbeat(
        configured=True,
        reachable=True,
        auth_ok=True,
        sync_conflict=True,
        available_ram_mb=900.0,
        heartbeat_age_seconds=5.0,
    )
    assert conflict["state"] == VpsHeartbeatState.SYNC_CONFLICT.value
    assert conflict["dispatch_paused"] is True

    # AUTH_FAILED
    auth_fail = evaluate_vps_heartbeat(
        configured=True,
        reachable=True,
        auth_ok=False,
        available_ram_mb=900.0,
    )
    assert auth_fail["state"] == VpsHeartbeatState.AUTH_FAILED.value
    assert auth_fail["dispatch_paused"] is True

    # OFFLINE
    offline = evaluate_vps_heartbeat(
        configured=True,
        reachable=False,
        auth_ok=True,
    )
    assert offline["state"] == VpsHeartbeatState.OFFLINE.value
    assert offline["dispatch_paused"] is True


def test_frozen_worker_bundle_deterministic_sha256_and_security_guards():
    snaps = [
        {"snapshot_id": "snap_001", "family": "trend", "params": {"fast": 10, "slow": 30}},
    ]
    b1 = build_frozen_worker_bundle(
        snaps,
        ["MSFT", "nvda", "AVGO"],
        "1D",
        {"job_type": "scheduled_signal_scan", "lookback_years": 3, "trial_count": 1},
        created_at_utc="2026-12-13T01:00:00Z",
    )
    b2 = build_frozen_worker_bundle(
        snaps,
        ["AVGO", "NVDA", "MSFT", "NVDA"],
        "1d",
        {"job_type": "scheduled_signal_scan", "lookback_years": 3, "trial_count": 1},
        created_at_utc="2026-12-13T02:30:00Z",
    )

    assert b1["bundle_sha256"] == b2["bundle_sha256"]
    assert len(b1["bundle_sha256"]) == 64
    assert b1["idempotency_key"] == b2["idempotency_key"]
    assert b1["symbols"] == ["AVGO", "MSFT", "NVDA"]
    assert b1["estimated_peak_rss_mb"] > 0
    assert b1["contains_sqlite_files"] is False
    assert b1["contains_secrets"] is False
    assert b1["live_execution_locked_off"] is True
    assert verify_frozen_worker_bundle(b1) is True

    tampered = dict(b1)
    tampered["symbols"] = ["AVGO", "MSFT", "TSM"]
    assert verify_frozen_worker_bundle(tampered) is False

    # Must reject SQLite files/URIs and secrets
    with pytest.raises(ValueError, match="FORBIDDEN_SQLITE_ARTIFACT"):
        build_frozen_worker_bundle(
            snaps,
            ["NVDA"],
            "1d",
            {"job_type": "signal_scan", "sync_target": "quantpilot_local.db"},
        )
    with pytest.raises(ValueError, match="FORBIDDEN_SECRET_IN_BUNDLE"):
        build_frozen_worker_bundle(
            snaps,
            ["NVDA"],
            "1d",
            {"job_type": "signal_scan", "api_key": "your_placeholder_value"},
        )


def test_idempotent_remote_result_pull_and_zero_bidirectional_sqlite():
    reset_remote_result_registry()
    bundle = build_frozen_worker_bundle(
        [{"snapshot_id": "snap_alpha"}],
        ["NVDA", "MSFT"],
        "1d",
        {"job_type": "scheduled_signal_scan"},
    )
    payload = {
        "signals": [{"symbol": "NVDA", "direction": "LONG", "bar_date": "2026-12-12"}],
        "book_type": "SHADOW_VIRTUAL",
    }

    first = ingest_remote_result_idempotent(bundle["idempotency_key"], bundle["bundle_sha256"], payload)
    assert first["accepted"] is True
    assert first["deduplicated"] is False
    assert first["source"] == "REMOTE_VPS"
    assert first["bidirectional_sqlite_write"] is False
    assert first["ingest_count"] == 1

    second = ingest_remote_result_idempotent(bundle["idempotency_key"], bundle["bundle_sha256"], payload)
    assert second["accepted"] is True
    assert second["deduplicated"] is True
    assert second["source"] == "REMOTE_VPS"
    assert second["bidirectional_sqlite_write"] is False
    assert second["ingest_count"] == 2
    assert second["result_sha256"] == first["result_sha256"]

    # Same idempotency key with different bundle_sha256 triggers SYNC_CONFLICT
    other_bundle_sha = "a" * 64
    with pytest.raises(VpsSyncConflictError):
        ingest_remote_result_idempotent(bundle["idempotency_key"], other_bundle_sha, payload)

    # Must never allow targeting protected local books
    with pytest.raises(ValueError, match="FORBIDDEN_PROTECTED_BOOK_WRITE"):
        ingest_remote_result_idempotent(
            "idem_protected_book_attempt",
            "b" * 64,
            {"book_type": "MANUAL_IMPORTED", "fills": []},
        )


def test_vps_api_endpoints_and_http_422_quota_enforcement(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.delenv("QUANTPILOT_VPS_URL", raising=False)
    monkeypatch.delenv("QP_VPS_URL", raising=False)

    # Confirm explicit Pydantic v2 response_model on all 3 endpoints and OpenAPI exposure in main_app
    route_models = {
        route.path: getattr(route, "response_model", None)
        for route in v2_workbench_router.routes
        if getattr(route, "path", "").startswith("/api/v2/vps/")
    }
    assert route_models["/api/v2/vps/status"] is V2VpsStatusResponse
    assert route_models["/api/v2/vps/bundle/build"] is V2FrozenBundleResponse
    assert route_models["/api/v2/vps/workload/admit"] is V2VpsAdmissionResponse

    openapi_paths = main_app.openapi()["paths"]
    for vps_path in ("/api/v2/vps/status", "/api/v2/vps/bundle/build", "/api/v2/vps/workload/admit"):
        assert vps_path in openapi_paths, f"{vps_path} missing from main_app OpenAPI schema"

    client = _make_v2_vps_client()

    # 1. GET /api/v2/vps/status -> UNCONFIGURED by default
    status_resp = client.get("/api/v2/vps/status")
    assert status_resp.status_code == 200
    status_body = status_resp.json()
    assert status_body["state"] == "UNCONFIGURED"
    assert status_body["configured"] is False
    assert status_body["live_execution_locked_off"] is True

    # 2. POST /api/v2/vps/workload/admit -> 200 on lightweight workload
    ok_admit = client.post(
        "/api/v2/vps/workload/admit",
        json={
            "job_type": "scheduled_signal_scan",
            "symbol_count": 50,
            "lookback_years": 3,
            "trial_count": 1,
            "available_ram_mb": 900.0,
        },
    )
    assert ok_admit.status_code == 200
    admit_body = ok_admit.json()
    assert admit_body["admitted"] is True
    assert admit_body["estimated_peak_rss_mb"] <= 1350.0

    # 3. Hard HTTP 422 WORKLOAD_EXCEEDS_VPS_QUOTA rejections
    oversized_cases = [
        {"job_type": "scheduled_signal_scan", "symbol_count": 101, "lookback_years": 3, "trial_count": 1},
        {"job_type": "ml_retrain", "symbol_count": 10, "lookback_years": 3, "trial_count": 1},
        {"job_type": "large_evolution", "symbol_count": 10, "lookback_years": 3, "trial_count": 5},
        {"job_type": "full_universe_factor_ml", "symbol_count": 20, "lookback_years": 3, "trial_count": 1},
        {"job_type": "light_backtest", "symbol_count": 20, "lookback_years": 3, "trial_count": 101},
        {"job_type": "light_backtest", "symbol_count": 100, "lookback_years": 10, "trial_count": 80},
        {
            "job_type": "scheduled_signal_scan",
            "symbol_count": 10,
            "lookback_years": 3,
            "trial_count": 1,
            "available_ram_mb": 280.0,
        },
    ]
    for case in oversized_cases:
        resp = client.post("/api/v2/vps/workload/admit", json=case)
        assert resp.status_code == 422, f"Expected 422 for {case}, got {resp.status_code}: {resp.text}"
        body = resp.json()
        assert body["code"] == VPS_QUOTA_ERROR_CODE
        assert body["detail"]["code"] == VPS_QUOTA_ERROR_CODE
        assert "16 GB+" in body["detail"]["guidance"]

    # 4. POST /api/v2/vps/bundle/build -> 200 for valid, 422 for oversized (>100 symbols / ml_retrain)
    ok_bundle = client.post(
        "/api/v2/vps/bundle/build",
        json={
            "strategy_snapshots": [{"snapshot_id": "snap_1", "version": "2.0.0"}],
            "symbols": ["NVDA", "MSFT", "AVGO"],
            "timeframe": "1d",
            "config": {"job_type": "scheduled_signal_scan", "lookback_years": 3, "trial_count": 1},
        },
    )
    assert ok_bundle.status_code == 200
    bundle_body = ok_bundle.json()
    assert len(bundle_body["bundle_sha256"]) == 64
    assert bundle_body["contains_sqlite_files"] is False

    too_many_symbols = [f"SYM{i:03d}" for i in range(105)]
    bad_bundle = client.post(
        "/api/v2/vps/bundle/build",
        json={
            "strategy_snapshots": [{"snapshot_id": "snap_big"}],
            "symbols": too_many_symbols,
            "timeframe": "1d",
            "config": {"job_type": "scheduled_signal_scan"},
        },
    )
    assert bad_bundle.status_code == 422
    assert bad_bundle.json()["code"] == VPS_QUOTA_ERROR_CODE

    with pytest.raises(VpsQuotaExceededError) as exc_info:
        admit_vps_workload("ml_retrain", symbol_count=5)
    assert exc_info.value.code == VPS_QUOTA_ERROR_CODE


def test_deploy_vps_minimal_templates_enforce_memory_and_stack_boundaries():
    caddy = (DEPLOY_VPS_DIR / "Caddyfile").read_text(encoding="utf-8")
    api_svc = (DEPLOY_VPS_DIR / "quantpilot-vps-api.service").read_text(encoding="utf-8")
    worker_svc = (DEPLOY_VPS_DIR / "quantpilot-vps-worker.service").read_text(encoding="utf-8")
    readme = (DEPLOY_VPS_DIR / "README.md").read_text(encoding="utf-8")

    assert ":443" in caddy and "127.0.0.1:" in caddy and "tls1.3" in caddy
    assert "MemoryMax=320M" in api_svc and "TasksMax=64" in api_svc
    assert "TRADING_LIVE_ENABLED=false" in api_svc
    assert "MemoryMax=1400M" in worker_svc
    assert "POLARS_MAX_THREADS=2" in worker_svc
    assert "OMP_NUM_THREADS=1" in worker_svc
    assert "TRADING_LIVE_ENABLED=false" in worker_svc
    for forbidden in ("Next.js", "PostgreSQL", "Redis", "Celery", "DuckDB"):
        assert forbidden in readme


def test_sidecar_self_check_requires_lxml_and_not_duckdb():
    assert SIDECAR_ENTRY.is_file()
    proc = subprocess.run(
        [sys.executable, str(SIDECAR_ENTRY), "--self-check"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )
    assert proc.returncode == 0, f"sidecar --self-check failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    assert payload["ok"] is True
    for required_mod in ("lxml", "polars", "pyarrow", "cvxpy", "skfolio", "fastapi", "uvicorn"):
        assert required_mod in payload["modules"], f"Missing required sidecar module: {required_mod}"
    assert "duckdb" not in payload["modules"]


def test_isolated_job_worker_execution_and_sigterm_sigkill_cancellation():
    # 1. ping_sleep succeeds cleanly
    ping_res = spawn_isolated_job_worker(
        "ping_sleep",
        {"sleep_seconds": 0.05, "echo": "vps_worker_ok"},
        timeout_sec=15.0,
    )
    assert ping_res["ok"] is True
    assert ping_res["status"] == "SUCCEEDED"
    assert ping_res["echo"] == "vps_worker_ok"

    # 2. factor_scan computes canonical quant_core.indicators in isolated subprocess
    bars = _synthetic_bars(count=60)
    scan_res = spawn_isolated_job_worker(
        "factor_scan",
        {"bars_by_symbol": {"NVDA": bars}, "interval": "1d", "closed_bars_only": False},
        timeout_sec=30.0,
    )
    assert scan_res["ok"] is True
    assert scan_res["symbols_evaluated"] == 1
    item = scan_res["items"][0]
    assert item["symbol"] == "NVDA"
    assert item["rsi14"] is not None
    assert item["ema20"] is not None
    assert item["atr14"] is not None

    # 3. backtest executes BacktestEngine cleanly in isolated subprocess
    bt_res = spawn_isolated_job_worker(
        "backtest",
        {
            "symbol": "NVDA",
            "strategy_id": "ma_trend_cross",
            "bars": _synthetic_bars(count=90),
            "closed_bars_only": False,
        },
        timeout_sec=30.0,
    )
    assert bt_res["ok"] is True
    assert bt_res["status"] == "SUCCEEDED"
    assert bt_res["result"]["success"] is True

    # 4. Cooperative SIGTERM cancellation terminates within 3s
    cancel_evt = threading.Event()

    def _trigger_cancel() -> None:
        time.sleep(0.25)
        cancel_evt.set()

    canceller = threading.Thread(target=_trigger_cancel, daemon=True)
    canceller.start()
    t0 = time.monotonic()
    cancel_res = spawn_isolated_job_worker(
        "ping_sleep",
        {"sleep_seconds": 30.0},
        timeout_sec=30.0,
        cancel_event=cancel_evt,
    )
    elapsed = time.monotonic() - t0
    canceller.join(timeout=2.0)

    assert cancel_res["ok"] is False
    assert cancel_res["status"] == "CANCELLED"
    assert cancel_res["cancelled"] is True
    assert elapsed < 3.0, f"Isolated worker cancellation took too long: {elapsed:.2f}s"
    assert not _is_pid_alive(int(cancel_res["pid"]))

    # 5. Hard SIGTERM -> SIGKILL escalation kills an uncooperative worker within < 3s
    stubborn_code = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(30)"
    stubborn_proc = subprocess.Popen(
        [sys.executable, "-c", stubborn_code],
        start_new_session=(os.name != "nt"),
        text=True,
    )
    try:
        time.sleep(0.15)
        forced_kill, term_elapsed = _terminate_subprocess_hard(stubborn_proc, grace_sec=0.35)
        assert forced_kill is True
        assert term_elapsed < 3.0
        assert not _is_pid_alive(stubborn_proc.pid)
    finally:
        if stubborn_proc.poll() is None:
            stubborn_proc.kill()
            stubborn_proc.wait(timeout=2.0)


@pytest.mark.skipif(os.name == "nt", reason="POSIX SIGKILL parent watchdog test")
def test_real_sigkill_parent_watchdog_exits_with_zero_orphans():
    helper_parent_code = f"""
import json, os, subprocess, sys, time

parent_pid = os.getpid()
child = subprocess.Popen(
    [
        sys.executable,
        {str(SIDECAR_ENTRY)!r},
        "--job-worker",
        "--parent-pid",
        str(parent_pid),
        "--job-payload-json",
        json.dumps({{"job_type": "ping_sleep", "payload": {{"sleep_seconds": 30.0}}}}),
    ],
    stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
    start_new_session=True,
)
print(json.dumps({{"parent_pid": parent_pid, "child_pid": child.pid}}), flush=True)
time.sleep(30.0)
"""
    parent_proc = subprocess.Popen(
        [sys.executable, "-c", helper_parent_code],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
    )
    child_pid = 0
    try:
        assert parent_proc.stdout is not None
        line = parent_proc.stdout.readline().strip()
        assert line, f"Helper parent emitted no PID line; stderr={parent_proc.stderr.read() if parent_proc.stderr else ''}"
        info = json.loads(line)
        child_pid = int(info["child_pid"])
        assert child_pid > 1

        # Wait briefly so sidecar_entrypoint starts its watchdog thread
        time.sleep(0.4)
        assert _is_pid_alive(parent_proc.pid)
        assert _is_pid_alive(child_pid)

        # Simulate hard Electron crash (`kill -9`)
        kill_started = time.monotonic()
        os.kill(parent_proc.pid, signal.SIGKILL)
        parent_proc.wait(timeout=3.0)

        # Child MUST self-terminate automatically within 3.0 seconds (zero orphans)
        deadline = kill_started + 3.0
        while time.monotonic() < deadline:
            if not _is_pid_alive(child_pid):
                break
            time.sleep(0.05)

        elapsed = time.monotonic() - kill_started
        assert not _is_pid_alive(child_pid), (
            f"Orphan sidecar child PID {child_pid} still alive {elapsed:.2f}s after SIGKILL on parent!"
        )
        assert elapsed < 3.0
    finally:
        if parent_proc.poll() is None:
            parent_proc.kill()
            parent_proc.wait(timeout=2.0)
        if child_pid > 1 and _is_pid_alive(child_pid):
            try:
                os.kill(child_pid, signal.SIGKILL)
            except OSError:
                pass
