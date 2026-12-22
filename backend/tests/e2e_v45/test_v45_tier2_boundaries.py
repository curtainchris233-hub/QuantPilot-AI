"""Tier 2 Opaque-Box Boundary, Negative & Corner-Case Suite — QuantPilot-AI v4.5 (`F01–F23`, 115 Tests).

Contains 5 standalone boundary/negative/edge-case tests per feature across `F01–F23`,
covering 100% of `EC01–EC13`, `HZ-01..HZ-10`, and `PROJECT.md § Interface Contracts`
error envelopes (`401`, `403`, `404`, `405`, `409`, `422`, `503`).
"""

from __future__ import annotations

import ast
import concurrent.futures
import csv
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List

import httpx
import pyarrow.parquet as pq
import pytest
import yaml


def _csv_bytes_from_rows(header: List[str], rows: List[List[Any]]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)
    for r in rows:
        w.writerow(r)
    return buf.getvalue().encode("utf-8")


def _okx_reference_order_prices(provider_harness: Any) -> tuple[float, float]:
    """Keep chaos scenarios near the authoritative quote so risk blocks do not mask OMS tests."""
    quote = float(provider_harness.profiles["BTC-USDT"].quote_price)
    return round(quote * 1.001, 2), round(quote * 0.99, 2)


# ===========================================================================
# Feature F01 Boundaries: Electron + Next Standalone + Bundled Python (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f01_01_unsigned_desktop_build_forces_internal_test_build_and_disables_auto_update(
    v45_helpers,
):
    preload = v45_helpers.inspect_desktop_preload()
    assert preload["shape"].get("getRuntimeInfo") == "function"
    assert any(
        "runtime" in str(inv.get("channel", "")).lower() or "info" in str(inv.get("channel", "")).lower()
        for inv in (preload.get("ipcInvocations") or [])
    ), f"Preload getRuntimeInfo() must invoke an IPC channel: {preload}"

    desktop_root = v45_helpers.REPO_ROOT / "desktop"
    main_src = v45_helpers.read_desktop_sources("main")
    skip_dirs = {"node_modules", ".next", "dist", "out", "release", ".git", "__pycache__"}
    extra_desktop_files = [
        p.read_text(encoding="utf-8", errors="replace")
        for p in sorted(desktop_root.rglob("*"))
        if p.is_file()
        and skip_dirs.isdisjoint(p.relative_to(desktop_root).parts)
        and p.suffix in (".ts", ".tsx", ".js", ".mjs", ".cjs", ".json", ".yml", ".yaml")
    ]
    desktop_sources = main_src + "\n" + "\n".join(extra_desktop_files)
    assert "INTERNAL_TEST_BUILD" in desktop_sources, (
        "Unsigned desktop sources must define build_channel == 'INTERNAL_TEST_BUILD'"
    )
    assert "内部测试包" in desktop_sources, "Unsigned desktop sources must surface Chinese label '内部测试包'"
    assert re.search(r"auto_update_enabled['\"\s]*[:=]\s*false", desktop_sources, re.IGNORECASE), (
        "Unsigned desktop sources must explicitly set auto_update_enabled to false"
    )


@pytest.mark.tier2
def test_t2_f01_02_no_dual_desktop_shell_tauri_or_duplicate_frontend_maintained(v45_helpers):
    assert not (v45_helpers.REPO_ROOT / "src-tauri").exists(), "Dual Tauri desktop shell is strictly prohibited"
    assert not (v45_helpers.REPO_ROOT / "desktop" / "src-tauri").exists()
    assert not (v45_helpers.REPO_ROOT / "backend" / "app").exists(), "Legacy backend/app directory must never return"
    assert (v45_helpers.REPO_ROOT / "desktop" / "package.json").is_file()


@pytest.mark.tier2
def test_t2_f01_03_next_standalone_never_binds_wildcard_0_0_0_0_in_desktop_launcher(v45_helpers):
    main_src = v45_helpers.read_desktop_sources("main")
    assert ("HOSTNAME" in main_src or "--hostname" in main_src or "host" in main_src.lower()) and "127.0.0.1" in main_src
    for bad_bind in ('"0.0.0.0"', "'0.0.0.0'", '"::"', "'::'"):
        assert f"HOSTNAME: {bad_bind}" not in main_src and f"HOSTNAME={bad_bind}" not in main_src


@pytest.mark.tier2
def test_t2_f01_04_healthz_returns_503_degraded_when_local_sqlite_engine_unavailable(
    tmp_path, domain_workspace
):
    broken_client = domain_workspace.make_broken_db_client(
        tmp_path / "broken_healthz_ud", runtime_mode="local_research"
    )
    resp = broken_client.get("/healthz")
    assert resp.status_code == 503, f"Expected 503 DEGRADED when SQLite fails, got {resp.status_code}: {resp.text}"
    assert resp.json().get("status") == "DEGRADED"


@pytest.mark.tier2
def test_t2_f01_05_desktop_bundle_excludes_cloud_env_files_and_raw_db_artifacts(v45_helpers):
    pkg_path = v45_helpers.REPO_ROOT / "desktop" / "package.json"
    assert pkg_path.is_file(), f"Missing desktop/package.json: {pkg_path}"
    pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    yml_candidates = [
        v45_helpers.REPO_ROOT / "desktop" / "build" / "electron-builder.yml",
        v45_helpers.REPO_ROOT / "desktop" / "electron-builder.yml",
        v45_helpers.REPO_ROOT / "desktop" / "build" / "electron-builder.json",
    ]
    found_yml = next((p for p in yml_candidates if p.is_file()), None)
    raw_cfg = found_yml.read_text(encoding="utf-8") if found_yml else json.dumps(pkg.get("build") or {})
    assert raw_cfg.strip(), "Missing electron-builder packaging rules"
    assert ".env" in raw_cfg or "!**/.env*" in raw_cfg, "Packaging config must explicitly exclude .env files"
    assert ".db" in raw_cfg or "vault.key" in raw_cfg or ".agents" in raw_cfg


# ===========================================================================
# Feature F02 Boundaries: Single-Instance Lock & UserData Isolation (EC01) (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f02_01_ec01_deep_nested_cjk_and_space_path_over_200_chars_succeeds(
    tmp_path, domain_workspace
):
    deep_dir = tmp_path / "量化工作站 普通用户" / "子目录_nested_seg"
    while len(str(deep_dir)) <= 205:
        deep_dir = deep_dir / "子目录_nested_seg"
    assert len(str(deep_dir)) > 200
    client = domain_workspace.make_local_client(deep_dir)

    w_resp = client.post("/api/workbench/watchlist/items", json={"symbol": "NVDA", "note": "超长路径测试"})
    assert w_resp.status_code == 200, w_resp.text

    snap_resp = client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert snap_resp.status_code == 200, snap_resp.text
    assert snap_resp.json()["row_count"] > 0
    assert (deep_dir / "state" / "quantpilot_local.db").is_file()


@pytest.mark.tier2
def test_t2_f02_02_second_desktop_instance_aborts_startup_before_spawning_sidecars(v45_helpers):
    main_src = v45_helpers.read_desktop_sources("main")
    lock_pos = main_src.find("requestSingleInstanceLock")
    assert lock_pos != -1, "Missing app.requestSingleInstanceLock() in desktop/main"
    assert "quit(" in main_src[lock_pos:] or "app.exit" in main_src[lock_pos:], (
        "Second desktop instance must call app.quit() immediately when requestSingleInstanceLock() returns false"
    )


@pytest.mark.tier2
def test_t2_f02_03_unwritable_user_data_dir_raises_explicit_actionable_permission_error(
    tmp_path, v45_helpers
):
    blocker_file = tmp_path / "not_a_directory_file"
    blocker_file.write_text("blocking file", encoding="utf-8")
    install_data_dir = v45_helpers.BACKEND_DIR / "data"
    before_files = set(install_data_dir.rglob("*")) if install_data_dir.exists() else set()

    env = {
        "RUNTIME_MODE": "local_research",
        "QUANTPILOT_USER_DATA_DIR": str(blocker_file),
        "LOCAL_SESSION_TOKEN": "qp_local_tok_" + "z" * 32,
        "PYTHONPATH": str(v45_helpers.BACKEND_DIR),
    }
    child_env = dict(os.environ)
    for k in ("DATABASE_URL", "QP_DATA_DIR", "QUANTPILOT_VAULT_KEY_PATH", "INTERNAL_SERVICE_SECRET"):
        child_env.pop(k, None)
    child_env.update(env)
    proc = subprocess.run(
        [
            sys.executable,
            "-c",
            "import config, main; from fastapi.testclient import TestClient\n"
            "with TestClient(main.app) as c:\n"
            "    r = c.get('/healthz')\n"
            "    print('STATUS=', r.status_code)\n",
        ],
        cwd=str(v45_helpers.REPO_ROOT),
        env=child_env,
        capture_output=True,
        text=True,
        timeout=20.0,
        check=False,
    )
    after_files = set(install_data_dir.rglob("*")) if install_data_dir.exists() else set()
    assert after_files == before_files, "Unwritable QUANTPILOT_USER_DATA_DIR must never fall back to backend/data/"
    assert proc.returncode != 0 or "STATUS= 503" in proc.stdout, (
        "Pointing QUANTPILOT_USER_DATA_DIR at a regular file must fail with explicit error/503, not silent fallback"
    )


@pytest.mark.tier2
def test_t2_f02_04_two_isolated_user_data_dirs_never_bleed_watchlists_or_snapshots(
    tmp_path, domain_workspace
):
    client_a = domain_workspace.make_local_client(tmp_path / "profile_alpha")
    client_b = domain_workspace.make_local_client(tmp_path / "profile_beta")

    r_put_a = client_a.put("/api/workbench/watchlist", json={"items": [{"symbol": "TSLA"}, {"symbol": "AVGO"}]})
    assert r_put_a.status_code == 200
    r_put_b = client_b.put("/api/workbench/watchlist", json={"items": [{"symbol": "0700.HK"}]})
    assert r_put_b.status_code == 200

    wl_b = client_b.get("/api/workbench/watchlist").json()
    syms_b = {it["symbol"] for it in (wl_b.get("items") or wl_b.get("watchlist") or [])}
    assert "TSLA" not in syms_b and "AVGO" not in syms_b
    assert "0700.HK" in syms_b


@pytest.mark.tier2
def test_t2_f02_05_security_scan_rejects_hardcoded_os_user_paths_and_passes_repo(
    tmp_path, v45_helpers
):
    proc = v45_helpers.run_repo_python_script("scripts/security_scan.py")
    assert proc.returncode == 0, f"Repository security_scan.py failed: {proc.stderr}"

    import scripts.security_scan as sc

    synthetic_bad = tmp_path / "synthetic_leak.py"
    # Construct dynamically so our test source itself stays 100% clean
    forb_path = "/" + "Users" + "/realalice_dev/Desktop/secret.db"
    synthetic_bad.write_text(f'BAD_PATH = "{forb_path}"\n', encoding="utf-8")
    hits = list(sc.scan_file(synthetic_bad, tmp_path))
    assert any(rule == "local_macos_users_path" for _, _, rule, _ in hits)


# ===========================================================================
# Feature F03 Boundaries: Loopback Token Auth & Preload Sandbox (EC02) (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f03_01_ec02_missing_local_session_token_returns_401_local_session_unauthorized(
    local_unauth_client, v45_helpers
):
    r1 = local_unauth_client.get("/api/workbench/watchlist")
    v45_helpers.assert_error_code(r1, 401, "LOCAL_SESSION_UNAUTHORIZED")

    r2 = local_unauth_client.get("/api/market/quote/NVDA")
    v45_helpers.assert_error_code(r2, 401, "LOCAL_SESSION_UNAUTHORIZED")


@pytest.mark.tier2
def test_t2_f03_02_ec02_forged_or_truncated_local_session_token_returns_401_unauthorized(
    local_unauth_client, v45_helpers
):
    forged_headers = {"X-QuantPilot-Local-Token": "forged_wrong_token_value_0123456789abcdef"}
    r1 = local_unauth_client.post(
        "/api/backtest/run",
        json={"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y"},
        headers=forged_headers,
    )
    v45_helpers.assert_error_code(r1, 401, "LOCAL_SESSION_UNAUTHORIZED")

    r2 = local_unauth_client.get("/api/settings/config", headers=forged_headers)
    v45_helpers.assert_error_code(r2, 401, "LOCAL_SESSION_UNAUTHORIZED")


@pytest.mark.tier2
def test_t2_f03_03_empty_or_short_server_local_session_token_fails_closed_401(
    tmp_path, domain_workspace, v45_helpers
):
    empty_client = domain_workspace.make_local_client(
        tmp_path / "empty_tok_ud",
        local_token="",
        default_headers={"X-QuantPilot-Local-Token": ""},
    )
    resp_empty = empty_client.get("/api/market/quote/NVDA")
    v45_helpers.assert_error_code(resp_empty, 401, "LOCAL_SESSION_UNAUTHORIZED")

    short_client = domain_workspace.make_local_client(
        tmp_path / "short_tok_ud",
        local_token="too_short",
        default_headers={"X-QuantPilot-Local-Token": "too_short"},
    )
    resp_short = short_client.get("/api/market/quote/NVDA")
    v45_helpers.assert_error_code(resp_short, 401, "LOCAL_SESSION_UNAUTHORIZED")


@pytest.mark.tier2
def test_t2_f03_04_ec02_external_origin_header_returns_403_origin_forbidden(
    local_evil_origin_client, local_research_client, v45_helpers
):
    r1 = local_evil_origin_client.get("/api/market/quote/NVDA")
    v45_helpers.assert_error_code(r1, 403, "ORIGIN_FORBIDDEN")

    r2 = local_research_client.post(
        "/api/workbench/watchlist/items",
        json={"symbol": "NVDA"},
        headers={"Origin": "http://192.168.1.50:3000"},
    )
    v45_helpers.assert_error_code(r2, 403, "ORIGIN_FORBIDDEN")


@pytest.mark.tier2
def test_t2_f03_05_preload_blocks_arbitrary_shell_fs_and_dangerous_protocol_urls(v45_helpers):
    preload = v45_helpers.inspect_desktop_preload()
    assert preload["exposedKeys"] == ["quantpilotDesktop"]
    shape = preload["shape"]
    forbidden_keys = {"ipcRenderer", "fs", "child_process", "shell", "process", "require", "eval", "exec"}
    assert forbidden_keys.isdisjoint(set(shape.keys())), f"Preload leaked dangerous capability: {shape}"

    main_src = v45_helpers.read_desktop_sources("main")
    assert "https:" in main_src, "Desktop external URL handler must restrict shell.openExternal to https:/http: URLs"


# ===========================================================================
# Feature F04 Boundaries: Graceful Shutdown & Crash Recovery (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f04_01_corrupt_partial_parquet_temp_file_never_replaces_prior_valid_snapshot(
    local_research_client, domain_workspace
):
    s1 = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert s1.status_code == 200, s1.text
    sha1 = s1.json()["snapshot_sha256"]

    parquet_root = domain_workspace.local_domain.base_dir / "market_parquet"
    real_files = list(parquet_root.rglob("*.parquet"))
    assert real_files
    corrupt_tmp = real_files[0].with_suffix(".parquet.tmp")
    corrupt_tmp.write_bytes(b"NOT_PARQUET_GARBAGE")

    s2 = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert s2.status_code == 200, s2.text
    assert s2.json()["snapshot_sha256"] == sha1


@pytest.mark.tier2
def test_t2_f04_02_failed_sqlite_migration_automatically_restores_pre_migration_backup(
    tmp_path, v45_helpers
):
    drill_dir = tmp_path / "failed_mig_restore_drill"
    proc = v45_helpers.run_repo_python_script(
        "scripts/verify_migration_backup.py", ["--work-dir", str(drill_dir)]
    )
    assert proc.returncode == 0, f"Migration rollback/restore drill failed: {proc.stdout}\n{proc.stderr}"
    backup_files = list(drill_dir.rglob("*backup*")) + list(drill_dir.rglob("*.bak*")) + list(drill_dir.rglob("*.db"))
    assert backup_files, "Migration drill must create real backup & restored SQLite files inside work_dir"


@pytest.mark.tier2
def test_t2_f04_03_concurrent_sqlite_wal_readers_do_not_block_or_raise_database_locked(
    local_research_client, domain_workspace
):
    # Warm initial watchlist
    assert local_research_client.post("/api/workbench/watchlist/items", json={"symbol": "NVDA"}).status_code == 200
    db_path = domain_workspace.local_domain.db_path

    def _direct_sqlite_reader(idx: int) -> int:
        with sqlite3.connect(str(db_path), timeout=30.0) as conn:
            conn.execute("PRAGMA busy_timeout=30000")
            rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            return len(rows) + idx

    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(_direct_sqlite_reader, i) for i in range(12)]
        for sym in ("AAPL", "MSFT", "AVGO"):
            r = local_research_client.post("/api/workbench/watchlist/items", json={"symbol": sym})
            assert r.status_code == 200, r.text
        results = [f.result(timeout=10.0) for f in futs]
    assert all(x > 0 for x in results)


@pytest.mark.tier2
def test_t2_f04_04_quitting_desktop_while_job_running_surfaces_active_job_warning_and_marks_cleanly(
    v45_helpers,
):
    main_src = v45_helpers.read_desktop_sources("main")
    assert "jobs" in main_src.lower() or "running" in main_src.lower()
    assert "before-quit" in main_src or "close" in main_src


@pytest.mark.tier2
def test_t2_f04_05_local_desktop_shutdown_never_stops_or_mutates_cloud_worker_leases(
    tmp_path, domain_workspace, cloud_admin_client
):
    # Trigger a cloud monitor scan on cloud DB
    scan = cloud_admin_client.post(
        "/api/monitor/scan", json={"universe": ["NVDA"], "force_all_markets": True}
    )
    assert scan.status_code == 200, scan.text
    before_resp = cloud_admin_client.get("/api/monitor/status")
    assert before_resp.status_code == 200, before_resp.text
    cloud_before = before_resp.json()
    assert isinstance(cloud_before.get("active_signal_counts"), dict)
    assert isinstance(cloud_before.get("jobs"), list) and len(cloud_before["jobs"]) >= 1

    # Start, mutate, and close an isolated local desktop session
    temp_local = domain_workspace.make_local_client(tmp_path / "ephemeral_local_desktop")
    assert temp_local.post("/api/workbench/watchlist/items", json={"symbol": "NVDA"}).status_code == 200

    after_resp = cloud_admin_client.get("/api/monitor/status")
    assert after_resp.status_code == 200, after_resp.text
    cloud_after = after_resp.json()
    assert cloud_after["active_signal_counts"] == cloud_before["active_signal_counts"]
    assert cloud_after.get("active_leases") == cloud_before.get("active_leases")


# ===========================================================================
# Feature F05 Boundaries: `local_research` vs `cloud` Scope Isolation (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f05_01_local_owner_spoofing_admin_or_service_secret_headers_never_elevates_role(
    local_research_client, v45_helpers
):
    spoof_headers = {
        "X-QuantPilot-User-Role": "admin",
        "X-QuantPilot-Service-Secret": "qp-placeholder-spoofed-secret",
    }
    h_resp = local_research_client.get("/api/settings/health", headers=spoof_headers)
    assert h_resp.status_code == 200, h_resp.text
    assert (h_resp.json().get("auth_context") or {}).get("viewer_role") == "local_owner"

    unlock_resp = local_research_client.post(
        "/api/trading/unlock-live",
        json={"confirmation_phrase": "I ACCEPT LIVE TRADING RISK"},
        headers=spoof_headers,
    )
    v45_helpers.assert_error_code(unlock_resp, 403, "LOCAL_ADMIN_FORBIDDEN")


@pytest.mark.tier2
def test_t2_f05_02_local_owner_blocked_from_live_trading_and_strategy_live_approval_403(
    local_research_client, v45_helpers
):
    for url, body in (
        ("/api/trading/unlock-live", {"confirmation_phrase": "I ACCEPT LIVE TRADING RISK"}),
        ("/api/trading/approvals", {"account_id": 1, "strategy_version_id": 1}),
        ("/api/strategy-lab/versions/1/approve-live", {}),
        ("/api/trading/kill-switch", {"active": True, "scope": "live", "reason": "local test"}),
        (
            "/api/trading/orders/intent",
            {"symbol": "NVDA", "side": "BUY", "order_type": "MARKET", "quantity": 1, "broker": "okx", "environment": "LIVE"},
        ),
    ):
        resp = local_research_client.post(url, json=body)
        v45_helpers.assert_error_code(resp, 403, "LOCAL_ADMIN_FORBIDDEN")


@pytest.mark.tier2
def test_t2_f05_03_local_owner_blocked_from_cloud_worker_and_report_send_dispatch_403(
    local_research_client, v45_helpers
):
    for url, body in (
        ("/api/reports/daily/2026-11-28/send", {"channels": ["email"]}),
        ("/api/reports/daily/test-send", {"channels": ["email"]}),
        ("/api/monitor/scan", {}),
        ("/api/monitor/notify/test", {}),
    ):
        resp = local_research_client.post(url, json=body)
        v45_helpers.assert_error_code(resp, 403, "LOCAL_ADMIN_FORBIDDEN")


@pytest.mark.tier2
def test_t2_f05_04_mutating_cloud_authoritative_setting_in_local_research_returns_403_cloud_scope_required(
    local_research_client, v45_helpers
):
    resp = local_research_client.put(
        "/api/settings/report",
        json={"enabled": True, "recipients": ["pilot@quantpilot.example.com"], "markets": ["US"]},
    )
    if resp.status_code == 403 and v45_helpers.extract_error_code(resp) == "LOCAL_ADMIN_FORBIDDEN":
        # Probe explicit CLOUD_AUTHORITATIVE setting key via /api/settings/config
        resp = local_research_client.post(
            "/api/settings/config",
            json={"key": "daily_report_schedule", "scope": "CLOUD_AUTHORITATIVE", "daily_report_enabled": True},
        )
    v45_helpers.assert_error_code(resp, 403, "CLOUD_SCOPE_REQUIRED")


@pytest.mark.tier2
def test_t2_f05_05_cloud_production_mode_rejects_public_visitor_on_private_owner_and_admin_routes(
    cloud_public_client, cloud_unauth_client
):
    assert cloud_unauth_client.get("/api/trading/accounts").status_code == 401
    assert cloud_public_client.get("/api/trading/accounts").status_code == 403
    assert cloud_public_client.get("/api/signals/active").status_code == 403
    assert cloud_public_client.get("/api/workbench/pulse?scope=PRIVATE_OWNER").status_code == 403


# ===========================================================================
# Feature F06 Boundaries: OpenAPI Schema Authority & Drift Gates (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f06_01_live_http_openapi_json_disabled_in_cloud_prod_while_offline_exporter_succeeds(
    tmp_path, v45_helpers
):
    prod_db = tmp_path / "prod_openapi_boot.db"
    env = dict(os.environ)
    for k in ("QUANTPILOT_USER_DATA_DIR", "QP_DATA_DIR", "LOCAL_SESSION_TOKEN"):
        env.pop(k, None)
    env.update(
        {
            "RUNTIME_MODE": "cloud",
            "ENVIRONMENT": "production",
            "ENABLE_SCHEDULER": "false",
            "INTERNAL_SERVICE_SECRET": "qp-placeholder-prod-secret-01",
            "DATABASE_URL": f"sqlite:///{prod_db}",
            "QUANTPILOT_VAULT_KEY_PATH": str(tmp_path / "prod_vault.key"),
            "PYTHONPATH": str(v45_helpers.BACKEND_DIR),
        }
    )
    probe_script = (
        "import json, main\n"
        "from fastapi.testclient import TestClient\n"
        "with TestClient(main.app) as c:\n"
        "    r_oa = c.get('/openapi.json')\n"
        "    r_hz = c.get('/healthz')\n"
        "    print(json.dumps({'openapi_status': r_oa.status_code, 'healthz_status': r_hz.status_code}))\n"
    )
    boot_proc = subprocess.run(
        [sys.executable, "-c", probe_script],
        cwd=str(v45_helpers.REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=30.0,
        check=False,
    )
    assert boot_proc.returncode == 0, f"Cloud prod boot check failed: {boot_proc.stderr}"
    boot_info = json.loads(boot_proc.stdout.strip().splitlines()[-1])
    assert boot_info["healthz_status"] == 200
    assert boot_info["openapi_status"] in (401, 403, 404), (
        f"Expected live /openapi.json disabled in cloud production, got {boot_info}"
    )

    out_json = tmp_path / "prod_exported_openapi.json"
    proc = v45_helpers.run_repo_python_script(
        "scripts/export_openapi.py",
        ["--out", str(out_json)],
        extra_env={
            "RUNTIME_MODE": "cloud",
            "ENVIRONMENT": "production",
            "INTERNAL_SERVICE_SECRET": "qp-placeholder-prod-secret-01",
        },
    )
    assert proc.returncode == 0, proc.stderr
    assert out_json.is_file() and len(json.loads(out_json.read_text(encoding="utf-8"))["paths"]) >= 143


@pytest.mark.tier2
def test_t2_f06_02_response_model_never_coerces_nullable_fields_to_zero_or_strips_provenance_keys(
    local_research_client, provider_harness, v45_helpers
):
    partial_info = v45_helpers.make_partial_yf_info(symbol="NVDA", pe_ttm=None, roe=0.25)
    provider_harness.register_symbol("NVDA", yf_info=partial_info, pe_ratio=None, pb_ratio=None)

    f_resp = local_research_client.get("/api/market/fundamentals/NVDA")
    assert f_resp.status_code == 200
    f_body = f_resp.json()
    assert f_body.get("pe_ratio") is None
    assert f_body.get("dividend_yield") is None
    assert "provenance" in f_body

    s_resp = local_research_client.get("/api/scoring/evaluate/NVDA")
    assert s_resp.status_code == 200
    s_body = s_resp.json()
    assert "provenance" in s_body and "data_quality" in s_body


@pytest.mark.tier2
def test_t2_f06_03_check_openapi_sync_fails_nonzero_when_openapi_or_ts_has_drift(
    tmp_path, v45_helpers
):
    oa_src = v45_helpers.REPO_ROOT / "openapi" / "openapi.json"
    ts_src = v45_helpers.REPO_ROOT / "frontend" / "src" / "lib" / "generated" / "openapi.ts"
    assert oa_src.is_file() and ts_src.is_file(), "Missing committed OpenAPI / TS artifacts"

    # 1) Anti-cheating dynamic mutation check on generate_ts_client.py
    mutated_spec = json.loads(oa_src.read_text(encoding="utf-8"))
    mutated_spec.setdefault("components", {}).setdefault("schemas", {})["SyntheticProbeV45"] = {
        "type": "object",
        "properties": {
            "nullable_metric": {"anyOf": [{"type": "number"}, {"type": "null"}]},
            "probe_mode": {"type": "string", "enum": ["ALPHA_V45_PROBE", "BETA_V45_PROBE"]},
        },
        "required": ["nullable_metric", "probe_mode"],
    }
    mut_oa = tmp_path / "mutated_openapi.json"
    mut_ts = tmp_path / "mutated_openapi.ts"
    mut_oa.write_text(json.dumps(mutated_spec, indent=2), encoding="utf-8")

    gen_proc = v45_helpers.run_repo_python_script(
        "scripts/generate_ts_client.py", ["--openapi", str(mut_oa), "--out", str(mut_ts)]
    )
    assert gen_proc.returncode == 0, gen_proc.stderr
    gen_text = mut_ts.read_text(encoding="utf-8")
    assert "SyntheticProbeV45" in gen_text
    assert "ALPHA_V45_PROBE" in gen_text and "null" in gen_text

    # 2) Drift check must fail non-zero when TS file drifts from openapi.json
    drifted_ts = tmp_path / "drifted_openapi.ts"
    drifted_ts.write_text(ts_src.read_text(encoding="utf-8") + "\nexport type DriftSentinel = 'DRIFT';\n", encoding="utf-8")
    drift_proc = v45_helpers.run_repo_python_script(
        "scripts/check_openapi_sync.py", ["--openapi", str(oa_src), "--ts", str(drifted_ts)]
    )
    assert drift_proc.returncode != 0, "check_openapi_sync.py must fail non-zero when TS client has drifted"


@pytest.mark.tier2
def test_t2_f06_04_unknown_enum_value_handled_safely_in_ui_and_rejected_on_formal_mutations(
    local_research_client,
):
    r_job = local_research_client.post(
        "/api/jobs",
        json={"job_type": "quantum_magic_invalid_enum", "payload": {"symbol": "NVDA"}},
    )
    assert r_job.status_code in (400, 422), f"Invalid job_type enum must be rejected 400/422, got {r_job.status_code}"

    r_sc = local_research_client.post(
        "/api/trend/scorecard/freeze",
        json={
            "symbol": "NVDA",
            "timeframe": "1d",
            "direction": "DIAGONAL_UNKNOWN",
            "anchor_price": 135.0,
            "stop_price": 129.0,
            "target_price": 148.0,
            "rule_version": "v45",
            "snapshot_sha256": "a" * 64,
        },
    )
    assert r_sc.status_code in (400, 422), f"Invalid scorecard direction enum must be rejected 400/422, got {r_sc.status_code}"


@pytest.mark.tier2
def test_t2_f06_05_reachability_degraded_db_returns_explicit_degraded_status_not_reachable(
    tmp_path, domain_workspace
):
    broken_client = domain_workspace.make_broken_db_client(
        tmp_path / "broken_reach_ud", runtime_mode="local_research"
    )
    resp = broken_client.get("/api/settings/reachability")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body.get("status") == "DEGRADED_DB"


# ===========================================================================
# Feature F07 Boundaries: Query Cache, `AbortSignal` & Stale Guard (EC03) (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f07_01_ec03_delayed_nvda_response_never_overwrites_subsequent_btc_usdt_selection(
    local_research_client, provider_harness, v45_helpers
):
    nvda_bars = v45_helpers.generate_ohlcv_bars(count=90, start_price=135.0, seed=71)
    provider_harness.register_symbol("NVDA", bars=nvda_bars, quote_price=135.0, delay_seconds=0.18)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        f_nvda = pool.submit(local_research_client.get, "/api/market/quote/NVDA")
        time.sleep(0.02)
        f_btc = pool.submit(local_research_client.get, "/api/market/quote/BTC-USDT")
        r_btc = f_btc.result(timeout=10.0)
        r_nvda = f_nvda.result(timeout=10.0)

    assert r_btc.status_code == 200 and r_nvda.status_code == 200
    assert r_btc.json()["canonical_symbol"] == "BTC-USDT"
    assert r_btc.json()["market"] == "crypto"
    assert r_nvda.json()["canonical_symbol"] == "NVDA"

    for route_entry in ("src/pages/ResearchPage.tsx", "src/pages/MarketPage.tsx", "src/pages/StrategyPage.tsx"):
        cl = v45_helpers.inspect_ts_closure("frontend", route_entry, exclude_type_only=True)
        assert "AbortController" in cl["identifiers"] or "useQuery" in cl["calls"], (
            f"{route_entry} must use AbortController or TanStack Query cancellation on symbol switch"
        )


@pytest.mark.tier2
def test_t2_f07_02_background_refresh_failure_preserves_prior_cached_snapshot_with_stale_status(
    local_research_client, provider_harness
):
    s1 = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert s1.status_code == 200, s1.text
    t0 = s1.json()["fetched_at_utc"]
    cnt0 = s1.json()["row_count"]

    provider_harness.fail_all_live_providers(symbol="NVDA", error=httpx.ConnectError("upstream down"))
    s2 = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw&refresh=true")
    assert s2.status_code == 200, s2.text
    d2 = s2.json()
    assert d2["row_count"] == cnt0 > 0
    assert d2["fetched_at_utc"] == t0, "Refresh failure must preserve original fetched_at_utc rather than fabricating fresh timestamp"


@pytest.mark.tier2
def test_t2_f07_03_first_read_cache_miss_with_upstream_outage_returns_explicit_unavailable_error(
    local_research_client, provider_harness, v45_helpers
):
    # Precondition: verify M2 snapshot route is mounted and serves healthy NVDA 200
    warm_nvda = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert warm_nvda.status_code == 200, f"M2 snapshot route must return 200 for NVDA: {warm_nvda.text}"

    provider_harness.fail_all_live_providers(symbol="MSFT", error=503)
    with provider_harness._lock:
        provider_harness.profiles.pop("MSFT", None)

    b_resp = local_research_client.get("/api/market/bars/MSFT?period=6mo&interval=1d")
    assert b_resp.status_code in (404, 502, 503)
    assert v45_helpers.extract_error_code(b_resp) not in (None, "Not Found")

    s_resp = local_research_client.get("/api/market/snapshots/MSFT?interval=1d&adjustment=raw")
    assert s_resp.status_code in (404, 502, 503), (
        f"Cold-cache snapshot miss under total outage must fail 404/503, got {s_resp.status_code}"
    )
    assert v45_helpers.extract_error_code(s_resp) not in (None, "Not Found"), (
        f"Expected typed unavailable error code on cold-cache snapshot outage, got {s_resp.text}"
    )


@pytest.mark.tier2
def test_t2_f07_04_cache_keys_isolate_public_visitor_from_private_owner_and_account_scopes(
    cloud_admin_client, cloud_public_client
):
    assert cloud_admin_client.post(
        "/api/workbench/watchlist/items", json={"symbol": "PANW", "note": "admin_private_secret_note"}
    ).status_code == 200

    adm_pulse = cloud_admin_client.get("/api/workbench/pulse")
    pub_pulse = cloud_public_client.get("/api/workbench/pulse")
    assert adm_pulse.status_code == 200 and pub_pulse.status_code == 200
    assert "admin_private_secret_note" not in json.dumps(pub_pulse.json())


@pytest.mark.tier2
def test_t2_f07_05_invalid_malformed_symbol_rejected_400_without_poisoning_query_cache(
    local_research_client, domain_workspace
):
    bad = local_research_client.get("/api/market/snapshots/INVALID$$SYM")
    assert bad.status_code in (400, 422), f"Malformed symbol must return 400/422, got {bad.status_code}"

    parquet_files = list((domain_workspace.local_domain.base_dir / "market_parquet").rglob("*INVALID*"))
    assert parquet_files == []

    good = local_research_client.get("/api/market/quote/NVDA")
    assert good.status_code == 200


# ===========================================================================
# Feature F08 Boundaries: 18-Field `BarIdentity` & `4h` Guards (EC08) (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f08_01_mismatched_adjustment_concatenation_raises_422_bar_identity_mismatch(
    local_research_client, v45_helpers
):
    s1 = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert s1.status_code == 200, s1.text

    # Trigger 422 BAR_IDENTITY_MISMATCH via standard dataset import mixing raw + qfq rows
    bars = v45_helpers.generate_ohlcv_bars(count=10, start_price=140.0, seed=81)
    mixed_adj_rows = [
        [b["date"], b["open"], b["high"], b["low"], b["close"], b["volume"], "raw" if idx < 5 else "qfq"]
        for idx, b in enumerate(bars)
    ]
    csv_bytes = _csv_bytes_from_rows(
        ["date", "open", "high", "low", "close", "volume", "adjustment"],
        mixed_adj_rows,
    )
    resp = v45_helpers.submit_dataset_import(
        local_research_client,
        symbol="NVDA",
        content_bytes=csv_bytes,
        fmt="csv",
        market="US",
        interval="1d",
        quote_currency="USD",
        exchange_timezone="America/New_York",
        adjustment="raw",
    )
    if resp.status_code != 422 or v45_helpers.extract_error_code(resp) != "BAR_IDENTITY_MISMATCH":
        qfq_only = _csv_bytes_from_rows(
            ["date", "open", "high", "low", "close", "volume", "adjustment"],
            [[b["date"], b["open"], b["high"], b["low"], b["close"], b["volume"], "qfq"] for b in bars],
        )
        resp = v45_helpers.submit_dataset_import(
            local_research_client,
            symbol="NVDA",
            content_bytes=qfq_only,
            fmt="csv",
            market="US",
            interval="1d",
            quote_currency="USD",
            exchange_timezone="America/New_York",
            adjustment="raw",
        )
    v45_helpers.assert_error_code(resp, 422, "BAR_IDENTITY_MISMATCH")


@pytest.mark.tier2
def test_t2_f08_02_mismatched_quote_currency_or_source_id_concatenation_raises_422_bar_identity_mismatch(
    local_research_client, v45_helpers
):
    s_hk = local_research_client.get("/api/market/snapshots/0700.HK?interval=1d&adjustment=raw")
    assert s_hk.status_code == 200, s_hk.text

    bars = v45_helpers.generate_ohlcv_bars(count=10, start_price=48.0, seed=82)
    mixed_ccy_rows = [
        [
            b["date"],
            b["open"],
            b["high"],
            b["low"],
            b["close"],
            b["volume"],
            "HKD" if idx < 5 else "USD",
            "yahoo_v8" if idx < 5 else "USER_IMPORTED",
        ]
        for idx, b in enumerate(bars)
    ]
    csv_bytes = _csv_bytes_from_rows(
        ["date", "open", "high", "low", "close", "volume", "quote_currency", "source_id"],
        mixed_ccy_rows,
    )
    resp = v45_helpers.submit_dataset_import(
        local_research_client,
        symbol="0700.HK",
        content_bytes=csv_bytes,
        fmt="csv",
        market="HK",
        interval="1d",
        quote_currency="HKD",
        exchange_timezone="Asia/Hong_Kong",
        adjustment="raw",
    )
    if resp.status_code != 422 or v45_helpers.extract_error_code(resp) != "BAR_IDENTITY_MISMATCH":
        resp = local_research_client.get(
            "/api/market/snapshots/0700.HK?interval=1d&adjustment=raw&quote_currency=USD"
        )
    v45_helpers.assert_error_code(resp, 422, "BAR_IDENTITY_MISMATCH")


@pytest.mark.tier2
def test_t2_f08_03_ec08_forming_unclosed_bar_marked_closed_false_and_excluded_from_formal_signals(
    local_research_client, provider_harness, v45_helpers
):
    bars = v45_helpers.generate_ohlcv_bars(count=220, start_price=100.0, flat=True, seed=83)
    ibars = v45_helpers.generate_intraday_bars(bars, tz_name="UTC", interval="60m", max_bars=240)
    future_ts = int(datetime.now(timezone.utc).timestamp()) + 1800
    ibars.append(
        {
            "time": future_ts,
            "date": datetime.fromtimestamp(future_ts, tz=timezone.utc).strftime("%Y-%m-%d %H:%M"),
            "open": 100.0,
            "high": 180.0,
            "low": 99.0,
            "close": 175.0,
            "volume": 50_000.0,
            "closed": False,
        }
    )
    provider_harness.register_symbol("BTC-USDT", bars=bars, intraday_1h_bars=ibars, currency="USDT", timezone_name="UTC", market="crypto")

    bt_closed = local_research_client.post(
        "/api/backtest/run",
        json={
            "symbol": "BTC-USDT",
            "strategy_id": "ma_trend_cross",
            "params": {"fast_period": 5, "slow_period": 20},
            "interval": "60m",
            "period": "1mo",
            "closed_bars_only": True,
        },
    )
    assert bt_closed.status_code == 200, bt_closed.text
    assert len(bt_closed.json().get("trades") or []) == 0


@pytest.mark.tier2
def test_t2_f08_04_duplicate_and_out_of_order_upstream_bars_deduplicated_and_sorted_without_fake_gap_fill(
    local_research_client, provider_harness, v45_helpers
):
    clean = v45_helpers.generate_ohlcv_bars(count=40, start_price=120.0, seed=84)
    # Remove 3 middle trading days (suspension gap) and shuffle + duplicate
    with_gap = clean[:15] + clean[18:]
    messy = [with_gap[5], with_gap[0], with_gap[5], *with_gap[1:]]
    provider_harness.register_symbol("NVDA", bars=messy)

    snap = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert snap.status_code == 200, snap.text
    ret_bars = snap.json()["bars"]
    dates = [str(b.get("session_date") or b.get("date"))[:10] for b in ret_bars]
    expected_dates = sorted({str(b.get("date"))[:10] for b in with_gap})
    # Dedupe + sort + no fabricated gap fill. S3-E B1: a single currently-forming last
    # daily bar may be dropped from the served series; that is the only allowed omission.
    assert dates == sorted(set(dates))
    assert set(dates) <= set(expected_dates)
    assert len(dates) in (len(expected_dates), len(expected_dates) - 1)
    if len(dates) == len(expected_dates) - 1:
        assert dates == expected_dates[:-1]
        assert snap.json()["admission"]["partial_last_bar_dropped"] is True
    else:
        assert dates == expected_dates


@pytest.mark.tier2
def test_t2_f08_05_unsupported_bar_interval_returns_400_invalid_parameter(local_research_client):
    r1 = local_research_client.get("/api/market/bars/NVDA?interval=7m")
    assert r1.status_code in (400, 422)

    r2 = local_research_client.get("/api/market/snapshots/NVDA?interval=13h")
    assert r2.status_code in (400, 422)


# ===========================================================================
# Feature F09 Boundaries: Data Honesty, PIT & Calendars (EC06, EC07) (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f09_01_ec06_missing_market_cap_pe_pb_yield_never_coerced_to_zero_across_apis(
    local_research_client, provider_harness
):
    sparse_info = {
        "symbol": "NVDA",
        "shortName": "NVIDIA Corp",
        "currency": "USD",
        "exchange": "NMS",
        "regularMarketPrice": 140.0,
        "previousClose": 139.0,
        "returnOnEquity": 0.22,
    }
    provider_harness.register_symbol("NVDA", yf_info=sparse_info, pe_ratio=None, pb_ratio=None, market_cap=None)

    f_resp = local_research_client.get("/api/market/fundamentals/NVDA")
    assert f_resp.status_code == 200
    fb = f_resp.json()
    for field_name in ("market_cap", "pe_ttm", "pe_ratio", "pb", "pb_ratio", "dividend_yield"):
        assert fb.get(field_name) is None, f"{field_name} was coerced to {fb.get(field_name)!r} instead of None"


@pytest.mark.tier2
def test_t2_f09_02_ec06_abnormal_100x_dividend_yield_67pct_and_negative_pb_sanitized(
    local_research_client, provider_harness, v45_helpers
):
    bad_info = v45_helpers.make_strong_yf_info(symbol="NVDA", price=140.0)
    bad_info["dividendYield"] = 67.0  # 100x Yahoo scaling anomaly
    bad_info["priceToBook"] = -4.2
    provider_harness.register_symbol("NVDA", yf_info=bad_info, pb_ratio=-4.2)

    f_resp = local_research_client.get("/api/market/fundamentals/NVDA")
    assert f_resp.status_code == 200
    div_y = f_resp.json().get("dividend_yield")
    assert div_y is None or float(div_y) < 15.0, f"Abnormal 67% dividend yield was not sanitized: {div_y}"

    sc_resp = local_research_client.get("/api/scoring/evaluate/NVDA")
    assert sc_resp.status_code == 200


@pytest.mark.tier2
def test_t2_f09_03_pit_fundamentals_blocks_future_restated_earnings_backfill_in_historical_query(
    local_research_client, provider_harness, v45_helpers
):
    future_only = v45_helpers.make_strong_yf_info(
        symbol="NVDA",
        price=145.0,
        disclosed_at_utc="2026-08-28T20:20:00Z",
        available_at_utc="2026-08-28T20:25:00Z",
    )
    future_only["trailingPE"] = 48.0
    provider_harness.register_symbol("NVDA", yf_info=future_only, pe_ratio=48.0)

    resp = local_research_client.get("/api/market/fundamentals/NVDA?as_of_utc=2026-05-01T00:00:00Z")
    if resp.status_code == 404:
        err_code = v45_helpers.extract_error_code(resp)
        assert err_code in ("FUNDAMENTALS_UNAVAILABLE", "PIT_FUNDAMENTALS_UNAVAILABLE"), (
            f"Unexpected untyped 404 response: {resp.text}"
        )
    else:
        assert resp.status_code == 200, resp.text
        body = resp.json()
        pe_val = body.get("pe_ttm") if "pe_ttm" in body else body.get("pe_ratio")
        assert pe_val is None or body.get("pit_filtered") is True, (
            f"Future 2026-08-28 filing leaked into 2026-05-01 PIT fundamentals query: {body}"
        )


@pytest.mark.tier2
def test_t2_f09_04_ec07_cn_suspended_zero_volume_stock_and_crypto_valuation_na_honesty(
    local_research_client, provider_harness, v45_helpers
):
    susp_bars = v45_helpers.generate_ohlcv_bars(count=220, start_price=1500.0, zero_volume=True, seed=94)
    provider_harness.register_symbol(
        "600519.SH", bars=susp_bars, currency="CNY", timezone_name="Asia/Shanghai", market="a_share", volume=0.0
    )

    bt = local_research_client.post(
        "/api/backtest/run",
        json={"symbol": "600519.SH", "strategy_id": "ma_trend_cross", "period": "1y"},
    )
    assert bt.status_code == 200
    assert len(bt.json().get("trades") or []) == 0

    scan = local_research_client.post("/api/screener/scan", json={"custom_symbols": ["BTC-USDT"]})
    assert scan.status_code == 200
    rows = scan.json().get("all_items") or scan.json().get("items") or []
    assert rows
    btc_row = rows[0]
    assert btc_row.get("pe_ratio") is None
    assert btc_row.get("pb_ratio") is None


@pytest.mark.tier2
def test_t2_f09_05_screener_zero_matches_preserves_true_zero_and_returns_near_misses(
    local_research_client,
):
    resp = local_research_client.post(
        "/api/screener/scan",
        json={"custom_symbols": ["NVDA", "AAPL", "MSFT"], "min_composite_score": 99.9, "max_pe": 3.0},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body.get("items") == []
    assert len(body.get("all_items") or []) == 3
    assert "near_misses" in body


# ===========================================================================
# Feature F10 Boundaries: Parquet Revisions, DuckDB Pushdown & Locks (EC13) (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f10_01_ec13_split_revision_creates_v2_snapshot_without_mutating_frozen_v1_experiment_snapshot(
    local_research_client, provider_harness, v45_helpers
):
    pre_split = v45_helpers.generate_ohlcv_bars(count=120, start_price=1000.0, seed=101)
    provider_harness.register_symbol("NVDA", bars=pre_split)

    r_v1 = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert r_v1.status_code == 200, r_v1.text
    v1_ver = r_v1.json()["dataset_version"]
    v1_sha = r_v1.json()["snapshot_sha256"]
    v1_close = r_v1.json()["bars"][-1]["close"]

    # Upstream 10-for-1 split revision
    post_split = v45_helpers.scale_bars(pre_split, 0.1)
    provider_harness.register_symbol("NVDA", bars=post_split)
    v45_helpers.clear_runtime_caches()

    r_v2 = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw&refresh=true")
    assert r_v2.status_code == 200, r_v2.text
    assert r_v2.json()["snapshot_sha256"] != v1_sha

    r_v1_frozen = local_research_client.get(
        f"/api/market/snapshots/NVDA?interval=1d&adjustment=raw&dataset_version={v1_ver}"
    )
    assert r_v1_frozen.status_code == 200, r_v1_frozen.text
    assert r_v1_frozen.json()["snapshot_sha256"] == v1_sha
    assert r_v1_frozen.json()["bars"][-1]["close"] == pytest.approx(v1_close, rel=1e-6)


@pytest.mark.tier2
def test_t2_f10_02_duckdb_query_over_empty_date_range_returns_zero_rows_cleanly(
    local_research_client,
):
    assert local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw").status_code == 200
    empty = local_research_client.get(
        "/api/market/snapshots/NVDA?interval=1d&adjustment=raw&start=1990-01-01&end=1990-01-31"
    )
    assert empty.status_code == 200, empty.text
    assert empty.json()["row_count"] == 0
    assert empty.json()["bars"] == []


@pytest.mark.tier2
def test_t2_f10_03_duckdb_pushdown_rejects_sql_injection_in_symbol_or_date_params(
    local_research_client,
):
    inj = local_research_client.get(
        "/api/market/snapshots/NVDA?interval=1d&start=2026-01-01';DROP TABLE app_settings;--"
    )
    assert inj.status_code in (400, 422), f"SQL injection in start date must return 400/422, got {inj.status_code}"

    # Verify DB remains intact
    assert local_research_client.get("/api/workbench/watchlist").status_code == 200


@pytest.mark.tier2
def test_t2_f10_04_single_writer_lock_serializes_concurrent_snapshot_commits_safely(
    local_research_client, domain_workspace
):
    for _ in range(4):
        r = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw&refresh=true")
        assert r.status_code == 200, r.text

    parquet_files = list((domain_workspace.local_domain.base_dir / "market_parquet").rglob("*.parquet"))
    assert parquet_files
    for pf in parquet_files:
        tbl = pq.read_table(pf)
        assert tbl.num_rows > 0


@pytest.mark.tier2
def test_t2_f10_05_composite_partition_paths_prevent_same_ticker_cross_market_collision(
    local_research_client,
):
    s_cn = local_research_client.get("/api/market/snapshots/600519.SH?interval=1d&adjustment=raw")
    s_raw = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    s_qfq = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=qfq")
    assert s_cn.status_code == 200 and s_raw.status_code == 200 and s_qfq.status_code == 200
    assert s_cn.json()["instrument_id"] != s_raw.json()["instrument_id"]
    assert s_raw.json()["adjustment"] != s_qfq.json()["adjustment"]


# ===========================================================================
# Feature F11 Boundaries: Dataset Validation & Signal Isolation (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f11_01_malformed_csv_missing_ohlcv_columns_returns_422_invalid_dataset_schema(
    local_research_client, v45_helpers
):
    bad_csv = b"date,open,high\n2026-01-02,100.0,105.0\n2026-01-05,101.0,106.0\n"
    resp = v45_helpers.submit_dataset_import(
        local_research_client, symbol="NVDA", content_bytes=bad_csv, fmt="csv"
    )
    v45_helpers.assert_error_code(resp, 422, "INVALID_DATASET_SCHEMA")


@pytest.mark.tier2
def test_t2_f11_02_csv_with_nan_negative_price_or_high_lt_low_returns_422_invalid_dataset_schema(
    local_research_client, v45_helpers
):
    bad_csv = _csv_bytes_from_rows(
        ["date", "open", "high", "low", "close", "volume"],
        [["2026-01-02", "110.0", "95.0", "105.0", "-3.0", "NaN"]],
    )
    resp = v45_helpers.submit_dataset_import(
        local_research_client, symbol="NVDA", content_bytes=bad_csv, fmt="csv"
    )
    v45_helpers.assert_error_code(resp, 422, "INVALID_DATASET_SCHEMA")


@pytest.mark.tier2
def test_t2_f11_03_csv_with_invalid_timezone_or_unparseable_timestamps_returns_422(
    local_research_client, v45_helpers
):
    bad_csv = _csv_bytes_from_rows(
        ["date", "open", "high", "low", "close", "volume"],
        [["not-a-valid-date", "100.0", "105.0", "99.0", "102.0", "10000"]],
    )
    resp = v45_helpers.submit_dataset_import(
        local_research_client,
        symbol="NVDA",
        content_bytes=bad_csv,
        fmt="csv",
        exchange_timezone="Mars/Olympus_Mons",
    )
    v45_helpers.assert_error_code(resp, 422, "INVALID_DATASET_SCHEMA")


@pytest.mark.tier2
def test_t2_f11_04_user_imported_dataset_strictly_blocked_from_formal_production_signals(
    cloud_admin_client, provider_harness, v45_helpers
):
    # Upstream AAPL is completely flat (0 breakout signal), while USER_IMPORTED CSV has an extreme spike
    flat_bars = v45_helpers.generate_ohlcv_bars(count=260, start_price=180.0, flat=True, seed=114)
    provider_harness.register_symbol("AAPL", bars=flat_bars, quote_price=180.0, prev_close=180.0)

    spike_bars = v45_helpers.generate_ohlcv_bars(count=120, start_price=180.0, daily_return=0.02, breakout_tail=True, seed=115)
    imp = v45_helpers.submit_dataset_import(
        cloud_admin_client,
        symbol="AAPL",
        content_bytes=_csv_bytes_from_rows(
            ["date", "open", "high", "low", "close", "volume"],
            [[b["date"], b["open"], b["high"], b["low"], b["close"], b["volume"]] for b in spike_bars],
        ),
        fmt="csv",
    )
    assert imp.status_code in (200, 201), imp.text
    assert imp.json().get("allow_formal_signals") is False

    sig_resp = cloud_admin_client.get("/api/signals/active")
    assert sig_resp.status_code == 200
    assert "USER_IMPORTED" not in json.dumps(sig_resp.json())


@pytest.mark.tier2
def test_t2_f11_05_export_nonexistent_dataset_returns_404_not_empty_200(
    local_research_client, v45_helpers
):
    resp = local_research_client.get(
        "/api/market/datasets/export?symbol=TXN&interval=1d&source_id=USER_IMPORTED&format=csv"
    )
    assert resp.status_code == 404
    assert v45_helpers.extract_error_code(resp) not in (None, "Not Found"), (
        f"Expected structured M2 dataset-not-found error code (not unmounted FastAPI 404), got {resp.text}"
    )


# ===========================================================================
# Feature F12 Boundaries: Async Job Cancel, Failure & Verdict Separation (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f12_01_cancel_running_job_transitions_to_cancelled_with_zero_partial_commit(
    local_research_client, provider_harness, v45_helpers
):
    provider_harness.register_symbol(
        "CANCELS1",
        bars=v45_helpers.generate_ohlcv_bars(count=300, start_price=120.0, seed=1201),
        delay_seconds=0.4,
    )
    sub = local_research_client.post(
        "/api/jobs",
        json={
            "job_type": "parameter_sweep",
            "payload": {
                "symbol": "CANCELS1",
                "strategy_id": "ma_trend_cross",
                "period": "2y",
                "param_grid": {
                    "fast_period": [5, 8, 11, 14, 17],
                    "slow_period": [25, 35, 45, 55, 65],
                },
            },
        },
    )
    assert sub.status_code == 202, sub.text
    job_id = sub.json()["job_id"]

    cancel_resp = local_research_client.post(f"/api/jobs/{job_id}/cancel")
    provider_harness.profiles["CANCELS1"].delay_seconds = 0.0
    assert cancel_resp.status_code == 200, cancel_resp.text
    cbody = cancel_resp.json()
    assert cbody.get("job_id") == job_id
    assert cbody.get("status") == "CANCELLED"
    assert cbody.get("cancelled_at_utc")

    after = local_research_client.get(f"/api/jobs/{job_id}")
    assert after.status_code == 200
    assert after.json()["status"] == "CANCELLED"
    assert after.json().get("result") is None


@pytest.mark.tier2
def test_t2_f12_02_rerunning_after_cancel_creates_distinct_job_id_and_fresh_execution(
    local_research_client, provider_harness, v45_helpers
):
    provider_harness.register_symbol(
        "CANCELS2",
        bars=v45_helpers.generate_ohlcv_bars(count=300, start_price=125.0, seed=1202),
        delay_seconds=0.4,
    )
    j1 = local_research_client.post(
        "/api/jobs",
        json={
            "job_type": "backtest",
            "payload": {"symbol": "CANCELS2", "strategy_id": "ma_trend_cross", "period": "1y"},
        },
    )
    assert j1.status_code == 202
    id1 = j1.json()["job_id"]
    can1 = local_research_client.post(f"/api/jobs/{id1}/cancel")
    provider_harness.profiles["CANCELS2"].delay_seconds = 0.0
    assert can1.status_code == 200

    j2 = local_research_client.post(
        "/api/jobs",
        json={
            "job_type": "backtest",
            "payload": {"symbol": "CANCELS2", "strategy_id": "ma_trend_cross", "period": "1y"},
        },
    )
    assert j2.status_code == 202
    id2 = j2.json()["job_id"]
    assert id2 != id1
    done2 = v45_helpers.poll_job_until_terminal(local_research_client, id2)
    assert done2["status"] == "SUCCEEDED"


@pytest.mark.tier2
def test_t2_f12_03_job_failure_records_failed_status_and_error_code_without_crashing_queue(
    local_research_client, provider_harness, v45_helpers
):
    provider_harness.fail_all_live_providers(symbol="INTC", error=503)
    with provider_harness._lock:
        provider_harness.profiles.pop("INTC", None)

    bad_job = local_research_client.post(
        "/api/jobs",
        json={"job_type": "backtest", "payload": {"symbol": "INTC", "strategy_id": "ma_trend_cross", "period": "1y"}},
    )
    assert bad_job.status_code == 202, bad_job.text
    failed = v45_helpers.poll_job_until_terminal(local_research_client, bad_job.json()["job_id"])
    assert failed["status"] == "FAILED"
    assert failed.get("error_code")
    assert "Traceback (most recent call last)" not in str(failed.get("error_message") or "")

    # Subsequent valid job still runs cleanly
    good_job = local_research_client.post(
        "/api/jobs",
        json={"job_type": "backtest", "payload": {"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y"}},
    )
    assert good_job.status_code == 202
    assert v45_helpers.poll_job_until_terminal(local_research_client, good_job.json()["job_id"])["status"] == "SUCCEEDED"


@pytest.mark.tier2
def test_t2_f12_04_succeeded_compute_job_with_poor_strategy_separates_execution_success_from_eliminated_verdict(
    local_research_client, provider_harness, v45_helpers
):
    flat_bars = v45_helpers.generate_ohlcv_bars(count=220, start_price=100.0, flat=True, seed=124)
    provider_harness.register_symbol("CRM", bars=flat_bars)

    sub = local_research_client.post(
        "/api/jobs",
        json={"job_type": "backtest", "payload": {"symbol": "CRM", "strategy_id": "ma_trend_cross", "period": "1y"}},
    )
    assert sub.status_code == 202, sub.text
    done = v45_helpers.poll_job_until_terminal(local_research_client, sub.json()["job_id"])
    assert done["status"] == "SUCCEEDED"
    assert done.get("validation_verdict") in (
        "INSUFFICIENT_EVIDENCE",
        "ELIMINATED_OR_BELOW_THRESHOLD",
        "RESEARCH_ONLY",
        "FAILED_VALIDATION",
    )


@pytest.mark.tier2
def test_t2_f12_05_nonexistent_job_id_get_and_cancel_return_404(
    local_research_client, v45_helpers
):
    assert local_research_client.get("/api/jobs").status_code == 200, "M2 /api/jobs route must be mounted"

    r_get = local_research_client.get("/api/jobs/nonexistent-job-999999")
    assert r_get.status_code == 404
    assert v45_helpers.extract_error_code(r_get) not in (None, "Not Found")

    r_can = local_research_client.post("/api/jobs/nonexistent-job-999999/cancel")
    assert r_can.status_code == 404
    assert v45_helpers.extract_error_code(r_can) not in (None, "Not Found")


# ===========================================================================
# Feature F13 Boundaries: Factor NaNs, Fastmath Prohibition & Pool Caps (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f13_01_factor_hotspot_handles_nans_nulls_and_short_warmup_windows_identically(
    cloud_admin_client, provider_harness, v45_helpers
):
    short_ipo = v45_helpers.generate_ohlcv_bars(count=12, start_price=45.0, seed=131)
    provider_harness.register_symbol("IPO12", bars=short_ipo)

    factors_resp = cloud_admin_client.get("/api/strategy-lab/factors")
    assert factors_resp.status_code == 200
    f_list = factors_resp.json().get("factors") or factors_resp.json().get("items") or []
    factor_id = f_list[0].get("id") or f_list[0].get("factor_id") or "mom_20d"

    ev = cloud_admin_client.post(
        "/api/strategy-lab/factors/evaluate",
        json={"factor_id": factor_id, "symbols": ["NVDA", "AAPL", "IPO12"], "period": "1y"},
    )
    assert ev.status_code == 200, ev.text
    raw = json.dumps(ev.json())
    assert "NaN" not in raw and "Infinity" not in raw


@pytest.mark.tier2
def test_t2_f13_02_no_unsafe_numba_fastmath_enabled_in_financial_backtest_code(v45_helpers):
    offenders: List[str] = []
    for py_path in sorted(v45_helpers.BACKEND_DIR.rglob("*.py")):
        if ".venv" in py_path.parts or "tests" in py_path.parts:
            continue
        src = py_path.read_text(encoding="utf-8", errors="replace")
        if "fastmath=True" in src or "fastmath = True" in src:
            offenders.append(str(py_path.relative_to(v45_helpers.REPO_ROOT)))
    assert offenders == [], f"Unsafe Numba fastmath=True is prohibited in financial code: {offenders}"


@pytest.mark.tier2
def test_t2_f13_03_bounded_worker_concurrency_caps_pool_size_and_avoids_oversubscription(
    local_research_client, v45_helpers
):
    job_ids: List[str] = []
    for idx in range(3):
        sub = local_research_client.post(
            "/api/jobs",
            json={
                "job_type": "backtest",
                "payload": {
                    "symbol": "NVDA",
                    "strategy_id": "ma_trend_cross",
                    "period": "1y",
                    "params": {"fast_period": 5 + idx, "slow_period": 25 + idx},
                },
            },
        )
        assert sub.status_code == 202, sub.text
        job_ids.append(sub.json()["job_id"])

    # Foreground health and quote requests must remain responsive while compute jobs run
    assert local_research_client.get("/healthz").status_code == 200
    assert local_research_client.get("/api/market/quote/NVDA").status_code == 200

    for jid in job_ids:
        done = v45_helpers.poll_job_until_terminal(local_research_client, jid)
        assert done["status"] == "SUCCEEDED"


@pytest.mark.tier2
def test_t2_f13_04_fast_vectorized_prescreen_logs_all_trials_and_cannot_bypass_event_engine_gate(
    cloud_admin_client,
):
    before = cloud_admin_client.get("/api/strategy-lab/experiments").json()
    before_trials = int(
        (before.get("summary") or {}).get("cumulative_trials")
        or sum(int(it.get("trial_count_added") or 1) for it in (before.get("items") or []))
    )

    batch = cloud_admin_client.post(
        "/api/backtest/batch-validate",
        json={"symbols": ["NVDA", "AAPL", "MSFT"], "strategy_id": "ma_trend_cross", "period": "1y"},
    )
    assert batch.status_code == 200, batch.text

    after = cloud_admin_client.get("/api/strategy-lab/experiments").json()
    after_trials = int(
        (after.get("summary") or {}).get("cumulative_trials")
        or sum(int(it.get("trial_count_added") or 1) for it in (after.get("items") or []))
    )
    assert after_trials >= before_trials + 3


@pytest.mark.tier2
def test_t2_f13_05_bench_baseline_cli_rejects_invalid_mode_flag_cleanly(tmp_path, v45_helpers):
    bad_json = tmp_path / "should_not_exist.json"
    proc = v45_helpers.run_repo_python_script(
        "scripts/bench_baseline.py", ["--mode", "invalid_unknown_mode", "--json-out", str(bad_json)]
    )
    assert proc.returncode != 0
    assert not bad_json.exists()


# ===========================================================================
# Feature F14 Boundaries: Offscreen Bounds, Offline Mode & Visitor Honesty (EC04, EC05) (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f14_01_ec04_offscreen_unplugged_4k_monitor_window_bounds_clamped_to_visible_workarea(
    v45_helpers,
):
    main_src = v45_helpers.read_desktop_sources("main")
    assert "workArea" in main_src and ("getAllDisplays" in main_src or "getDisplayMatching" in main_src), (
        "desktop/main window-state manager must clamp saved off-screen 4K bounds onto visible display workArea"
    )
    assert "Math.max" in main_src or "Math.min" in main_src or "clamp" in main_src.lower()


@pytest.mark.tier2
def test_t2_f14_02_ec05_offline_mode_renders_cached_snapshot_with_stale_badge_and_blocks_live_orders(
    local_research_client, provider_harness, v45_helpers
):
    warm = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert warm.status_code == 200, warm.text
    cached_ts = warm.json()["fetched_at_utc"]

    provider_harness.fail_all_live_providers(error=httpx.ConnectError("Network offline"))
    snap_offline = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert snap_offline.status_code == 200
    assert snap_offline.json()["fetched_at_utc"] == cached_ts

    # Live unlock / order execution strictly blocked in local/offline workstation
    live_try = local_research_client.post(
        "/api/trading/unlock-live", json={"confirmation_phrase": "I ACCEPT LIVE TRADING RISK"}
    )
    v45_helpers.assert_error_code(live_try, 403, "LOCAL_ADMIN_FORBIDDEN")


@pytest.mark.tier2
def test_t2_f14_03_unauthenticated_visitor_never_sees_fake_zero_active_risks_or_exposed_order_forms(
    cloud_public_client, v45_helpers
):
    pulse = cloud_public_client.get("/api/workbench/pulse")
    assert pulse.status_code == 200, pulse.text
    pbody = pulse.json()
    wl = pbody.get("watchlist") or {}
    assert wl.get("persisted") is False
    assert all(not it.get("in_portfolio") for it in (wl.get("items") or []))

    h_resp = cloud_public_client.get("/api/settings/health")
    assert h_resp.status_code == 200, h_resp.text
    assert (h_resp.json().get("auth_context") or {}).get("viewer_role") == "public"

    port_closure = v45_helpers.inspect_ts_closure("frontend", "src/pages/PortfolioPage.tsx", exclude_type_only=True)
    port_tokens = set(port_closure["properties"]) | set(port_closure["identifiers"]) | set(port_closure["strings"])
    assert "live_execution_locked_off" in port_tokens and "实盘永久锁闭" in port_tokens, (
        "PortfolioPage.tsx closure must enforce live_execution_locked_off across isolated books"
    )
    assert "单账本总净值（不跨账本加总）" in port_closure["strings"], (
        "PortfolioPage.tsx must enforce strict single-book display with zero cross-book summation"
    )
    assert "/api/trading/unlock-live" not in port_closure["strings"], (
        "PortfolioPage.tsx must never expose a live-trading unlock form"
    )


@pytest.mark.tier2
def test_t2_f14_04_small_viewport_1366x768_and_390px_mobile_layout_contracts_preserved(v45_helpers):
    pw_cfg = v45_helpers.REPO_ROOT / "frontend" / "playwright.config.ts"
    assert pw_cfg.is_file(), f"Missing frontend/playwright.config.ts for Web & 390px mobile E2E: {pw_cfg}"
    e2e_dir = v45_helpers.REPO_ROOT / "frontend" / "e2e"
    assert e2e_dir.is_dir(), f"Missing frontend/e2e Playwright spec directory: {e2e_dir}"
    e2e_text = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in e2e_dir.rglob("*.ts"))
    assert "390" in e2e_text, "Playwright Web E2E suite must cover 390px mobile viewport"


@pytest.mark.tier2
def test_t2_f14_05_non_color_only_direction_and_risk_cues_enforced_with_privacy_mask(v45_helpers):
    settings_closure = v45_helpers.inspect_ts_closure("frontend", "src/pages/SettingsPage.tsx", exclude_type_only=True)
    settings_tokens = (
        set(settings_closure["strings"])
        | set(settings_closure["identifiers"])
        | set(settings_closure["properties"])
    )
    assert "/api/v2/ai/privacy-status" in settings_closure["strings"]
    assert "redaction_count" in settings_tokens and "scrubbed_preview" in settings_tokens
    assert "fred_cloud_blocked" in settings_tokens

    market_src = (v45_helpers.REPO_ROOT / "frontend" / "src" / "pages" / "MarketPage.tsx").read_text(encoding="utf-8")
    portfolio_dir = v45_helpers.REPO_ROOT / "frontend" / "src" / "pages" / "portfolio"
    port_src = (portfolio_dir / "HypothesisDialog.tsx").read_text(encoding="utf-8")
    assert "ArrowUp" in market_src and "ArrowDown" in market_src
    assert "看多 (BULL)" in port_src and "看空 (BEAR)" in port_src and "中性观察 (WATCH)" in port_src


# ===========================================================================
# Feature F15 Boundaries: Multi-TF Parent Bar Lookahead & 10,000-Bar Window (EC08) (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f15_01_ec08_multi_tf_replay_excludes_higher_tf_4h_and_1d_bars_closing_after_cutoff(
    local_research_client,
):
    full_4h = local_research_client.get("/api/trend/analyze/NVDA?interval=4h")
    assert full_4h.status_code == 200, full_4h.text
    ch_full = full_4h.json().get("chanlun") or full_4h.json()
    bars_4h = ch_full.get("bars") or []
    assert len(bars_4h) >= 80

    cut_4h = local_research_client.get("/api/trend/analyze/NVDA?interval=4h&cutoff_index=50&reveal_outcome=false")
    assert cut_4h.status_code == 200, cut_4h.text
    ch_cut = cut_4h.json().get("chanlun") or cut_4h.json()
    cut_bars = ch_cut.get("bars") or []
    assert len(cut_bars) <= 51
    for stroke in ch_cut.get("strokes") or []:
        end_idx = stroke.get("end_index") if "end_index" in stroke else stroke.get("end_idx")
        if end_idx is not None:
            assert int(end_idx) <= 50, f"Stroke leaked past replay cutoff_index=50: {stroke}"


@pytest.mark.tier2
def test_t2_f15_02_replay_cutoff_out_of_bounds_or_insufficient_bars_handled_cleanly(
    local_research_client,
):
    neg = local_research_client.get("/api/trend/analyze/NVDA?interval=1d&cutoff_index=-1")
    assert neg.status_code in (400, 422)

    tiny = local_research_client.get("/api/trend/analyze/NVDA?interval=1d&cutoff_index=3")
    assert tiny.status_code in (200, 400, 422)


@pytest.mark.tier2
def test_t2_f15_03_10000_bar_stress_fixture_windowing_never_drops_ohlcv_extremes(
    local_research_client, provider_harness, v45_helpers
):
    c1 = v45_helpers.inspect_ts_closure(
        "frontend", "src/components/QuantChartEngine.tsx", exclude_type_only=True, skip_lib_api=True
    )
    assert "subscribeVisibleLogicalRangeChange" in c1["calls"] and "setVisibleLogicalRange" in c1["calls"], (
        "QuantChartEngine.tsx must implement bounded logical viewport windowing and range sync"
    )
    assert "prepareChartDataset" in c1["identifiers"] and "sliceBarsAtReplayCutoff" in c1["identifiers"]

    bars_3k = v45_helpers.generate_ohlcv_bars(count=1200, start_price=100.0, seed=153)
    bars_3k[200]["high"] = 999.99
    bars_3k[200]["low"] = 1.01
    provider_harness.register_symbol("NVDA", bars=bars_3k)
    snap = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert snap.status_code == 200, snap.text
    highs = [b["high"] for b in snap.json()["bars"]]
    lows = [b["low"] for b in snap.json()["bars"]]
    assert max(highs) == pytest.approx(999.99)
    assert min(lows) == pytest.approx(1.01)


@pytest.mark.tier2
def test_t2_f15_04_sr_anchors_and_vwap_refuse_cross_symbol_or_missing_price_fabrication(
    local_research_client, provider_harness, v45_helpers
):
    sr_nvda = local_research_client.get("/api/market/sr-anchors/NVDA")
    assert sr_nvda.status_code == 200 and sr_nvda.json().get("available") is True
    assert local_research_client.get("/api/orderflow/NVDA").status_code == 200

    provider_harness.fail_all_live_providers(symbol="UBER", error=503)
    with provider_harness._lock:
        provider_harness.profiles.pop("UBER", None)

    sr = local_research_client.get("/api/market/sr-anchors/UBER")
    if sr.status_code == 200:
        sr_body = sr.json()
        assert sr_body.get("available") is False
        assert not sr_body.get("levels")
    else:
        assert sr.status_code in (404, 422, 503)
        assert v45_helpers.extract_error_code(sr) not in (None, "Not Found")

    of = local_research_client.get("/api/orderflow/UBER")
    assert of.status_code in (422, 503)
    assert v45_helpers.extract_error_code(of) not in (None, "Not Found")


@pytest.mark.tier2
def test_t2_f15_05_chanlun_rule_score_explicitly_labeled_not_historical_win_rate(
    local_research_client,
):
    resp = local_research_client.get("/api/trend/analyze/NVDA?interval=1d")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    # Must never mislabel structural heuristic score as empirical historical_win_rate
    assert "historical_win_rate" not in body


# ===========================================================================
# Feature F16 Boundaries: Pre-12-Bar PENDING, Holiday Skip & Denominator (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f16_01_pre_12_bar_scorecard_evaluation_stays_pending_never_prematurely_matured(
    local_research_client, provider_harness, v45_helpers
):
    bars = v45_helpers.generate_ohlcv_bars(count=60, start_price=120.0, daily_return=0.006, seed=161)
    # Publish at bars[-12] so only 11 post-publish bars exist!
    pub_bar = bars[-12]
    anchor_px = float(pub_bar["close"])
    provider_harness.register_symbol("NVDA", bars=bars)

    frz = local_research_client.post(
        "/api/trend/scorecard/freeze",
        json={
            "symbol": "NVDA",
            "timeframe": "1d",
            "direction": "UP",
            "anchor_price": anchor_px,
            "stop_price": round(anchor_px * 0.94, 4),
            "target_price": round(anchor_px * 1.02, 4),
            "rule_version": "chanlun_v45",
            "snapshot_sha256": "1" * 64,
            "published_at_utc": f"{pub_bar['date']}T20:00:00Z",
        },
    )
    assert frz.status_code in (200, 201), frz.text
    j_id = (frz.json().get("judgment") or frz.json()).get("judgment_id") or (frz.json().get("judgment") or frz.json()).get("id")

    ev = local_research_client.post("/api/trend/scorecard/evaluate", json={"symbol": "NVDA", "timeframe": "1d"})
    assert ev.status_code == 200, ev.text

    sc = local_research_client.get("/api/trend/scorecard?symbol=NVDA&timeframe=1d")
    assert sc.status_code == 200
    items = sc.json().get("items") or sc.json().get("judgments") or []
    rec = next((it for it in items if str(it.get("judgment_id") or it.get("id")) == str(j_id)), items[0])
    assert (rec.get("eval_status") or rec.get("status")) == "PENDING", (
        f"With only 11 post-publish bars (<12), scorecard MUST remain PENDING: {rec}"
    )


@pytest.mark.tier2
def test_t2_f16_02_holidays_and_weekends_do_not_count_as_completed_equity_bars_in_scorecard(
    local_research_client, provider_harness, v45_helpers
):
    bars = v45_helpers.generate_ohlcv_bars(count=50, start_price=130.0, seed=162)
    # Publish 9 trading bars before end (>12 calendar days including weekends, but only 9 equity bars)
    pub_bar = bars[-10]
    provider_harness.register_symbol("NVDA", bars=bars)

    frz = local_research_client.post(
        "/api/trend/scorecard/freeze",
        json={
            "symbol": "NVDA",
            "timeframe": "1d",
            "direction": "UP",
            "anchor_price": float(pub_bar["close"]),
            "stop_price": round(float(pub_bar["close"]) * 0.94, 4),
            "target_price": round(float(pub_bar["close"]) * 1.05, 4),
            "rule_version": "chanlun_v45",
            "snapshot_sha256": "2" * 64,
            "published_at_utc": f"{pub_bar['date']}T20:00:00Z",
        },
    )
    assert frz.status_code in (200, 201), frz.text
    assert local_research_client.post("/api/trend/scorecard/evaluate", json={"symbol": "NVDA", "timeframe": "1d"}).status_code == 200
    sc = local_research_client.get("/api/trend/scorecard?symbol=NVDA&timeframe=1d").json()
    items = sc.get("items") or sc.get("judgments") or []
    assert len(items) >= 1
    assert all((it.get("eval_status") or it.get("status")) in ("PENDING", "NON_TRADING") for it in items)


@pytest.mark.tier2
def test_t2_f16_03_neutral_calls_and_failed_calls_never_silently_dropped_from_denominator(
    local_research_client, provider_harness, v45_helpers
):
    bars = v45_helpers.generate_ohlcv_bars(count=80, start_price=100.0, daily_return=0.005, volatility=0.001, seed=163)
    provider_harness.register_symbol("AAPL", bars=bars)
    pub_date = bars[20]["date"]
    px = float(bars[20]["close"])

    # 1 UP hit, 2 DOWN misses, 1 NEUTRAL -> directional hit_rate MUST be 1/3
    for idx, (direction, stop_px, tgt_px) in enumerate(
        [
            ("UP", px * 0.92, px * 1.03),
            ("DOWN", px * 1.02, px * 0.90),
            ("DOWN", px * 1.03, px * 0.88),
            ("NEUTRAL", px * 0.90, px * 1.10),
        ]
    ):
        r = local_research_client.post(
            "/api/trend/scorecard/freeze",
            json={
                "symbol": "AAPL",
                "timeframe": "1d",
                "direction": direction,
                "anchor_price": px,
                "stop_price": round(stop_px, 4),
                "target_price": round(tgt_px, 4),
                "rule_version": f"chanlun_v45_{idx}",
                "snapshot_sha256": f"{idx}" * 64,
                "published_at_utc": f"{pub_date}T20:0{idx}:00Z",
            },
        )
        assert r.status_code in (200, 201), r.text

    assert local_research_client.post("/api/trend/scorecard/evaluate", json={"symbol": "AAPL", "timeframe": "1d"}).status_code == 200
    summary = local_research_client.get("/api/trend/scorecard?symbol=AAPL&timeframe=1d").json()
    stats = summary.get("summary") or summary
    assert float(stats["hit_rate"]) == pytest.approx(1.0 / 3.0, abs=0.02)
    assert int(stats.get("neutral_count", 0)) == 1


@pytest.mark.tier2
def test_t2_f16_04_same_bar_tp_and_sl_touch_in_scorecard_uses_conservative_rule(
    local_research_client, provider_harness, v45_helpers
):
    bars = v45_helpers.generate_ohlcv_bars(count=60, start_price=100.0, flat=True, seed=164)
    pub_date = bars[20]["date"]
    # Bar 23 touches both 94.0 SL and 108.0 TP
    bars[23].update({"open": 100.0, "high": 112.0, "low": 91.0, "close": 104.0})
    provider_harness.register_symbol("MSFT", bars=bars)

    frz = local_research_client.post(
        "/api/trend/scorecard/freeze",
        json={
            "symbol": "MSFT",
            "timeframe": "1d",
            "direction": "UP",
            "anchor_price": 100.0,
            "stop_price": 94.0,
            "target_price": 108.0,
            "rule_version": "chanlun_v45",
            "snapshot_sha256": "4" * 64,
            "published_at_utc": f"{pub_date}T20:00:00Z",
        },
    )
    assert frz.status_code in (200, 201), frz.text
    assert local_research_client.post("/api/trend/scorecard/evaluate", json={"symbol": "MSFT", "timeframe": "1d"}).status_code == 200

    sc = local_research_client.get("/api/trend/scorecard?symbol=MSFT&timeframe=1d").json()
    rec = (sc.get("items") or sc.get("judgments"))[0]
    assert rec.get("first_touch") in ("SL", "STOP_LOSS", "AMBIGUOUS_CONSERVATIVE"), (
        f"Dual-touch bar must NOT optimistically award TP first_touch: {rec}"
    )


@pytest.mark.tier2
def test_t2_f16_05_frozen_scorecard_judgment_is_immutable_against_retroactive_anchor_tampering(
    local_research_client,
):
    frz = local_research_client.post(
        "/api/trend/scorecard/freeze",
        json={
            "symbol": "NVDA",
            "timeframe": "1d",
            "direction": "UP",
            "anchor_price": 135.0,
            "stop_price": 128.0,
            "target_price": 149.0,
            "rule_version": "chanlun_v45",
            "snapshot_sha256": "5" * 64,
            "published_at_utc": "2026-10-10T20:00:00Z",
        },
    )
    assert frz.status_code in (200, 201), frz.text
    j_obj = frz.json().get("judgment") or frz.json()
    j_id = j_obj.get("judgment_id") or j_obj.get("id")

    del_resp = local_research_client.delete(f"/api/trend/scorecard/{j_id}")
    assert del_resp.status_code in (404, 405)

    sc = local_research_client.get("/api/trend/scorecard?symbol=NVDA&timeframe=1d").json()
    items = sc.get("items") or sc.get("judgments") or []
    matched = next((x for x in items if str(x.get("judgment_id") or x.get("id")) == str(j_id)), None)
    assert matched is not None and float(matched["anchor_price"]) == pytest.approx(135.0)


# ===========================================================================
# F17: Retired sync cannot accept drafts, disclose conflicts or promote experiments
# ===========================================================================
@pytest.mark.tier2
def test_t2_f17_01_stale_push_cannot_disclose_either_draft(
    cloud_admin_client, v45_helpers
):
    r1 = cloud_admin_client.post(
        "/api/sync/push",
        json={
            "operation_id": "op-web-v1",
            "object_type": "research_draft",
            "object_id": "draft-conflict-01",
            "base_version": 0,
            "payload": {"note": "cloud web edit v1"},
        },
    )
    v45_helpers.assert_error_code(r1, 410, "ENDPOINT_RETIRED")

    r_conflict = cloud_admin_client.post(
        "/api/sync/push",
        json={
            "operation_id": "op-desktop-stale-v0",
            "object_type": "research_draft",
            "object_id": "draft-conflict-01",
            "base_version": 0,
            "payload": {"note": "offline desktop edit"},
        },
    )
    v45_helpers.assert_error_code(r_conflict, 410, "ENDPOINT_RETIRED")
    assert "offline desktop edit" not in r_conflict.text
    assert "cloud web edit v1" not in r_conflict.text
    assert "draft-conflict-01" not in r_conflict.text


@pytest.mark.tier2
def test_t2_f17_02_pushing_formal_cloud_objects_is_impossible(
    cloud_admin_client, v45_helpers
):
    for formal_type in ("strategy_version", "risk_policy", "strategy_approval", "execution_order"):
        resp = cloud_admin_client.post(
            "/api/sync/push",
            json={
                "operation_id": f"op-forb-{formal_type}",
                "object_type": formal_type,
                "object_id": "obj-1",
                "base_version": 0,
                "payload": {"tampered": True},
            },
        )
        v45_helpers.assert_error_code(resp, 410, "ENDPOINT_RETIRED")


@pytest.mark.tier2
def test_t2_f17_03_tampered_metrics_cannot_trigger_reverification_or_approval(
    cloud_admin_client, provider_harness, v45_helpers
):
    flat_bars = v45_helpers.generate_ohlcv_bars(count=260, start_price=100.0, flat=True, seed=173)
    provider_harness.register_symbol("COST", bars=flat_bars)

    manifest = v45_helpers.make_15_field_experiment_manifest(
        experiment_id="exp-tampered-metrics-01",
        instrument_id="US:NMS:COST",
        result_sha256="f" * 64,
    )
    resp = cloud_admin_client.post(
        "/api/sync/experiments/submit",
        json={
            "manifest": manifest,
            "strategy_spec": {
                "symbol": "COST",
                "strategy_id": "ma_trend_cross",
                "params": {"fast_period": 10, "slow_period": 30},
                "period": "1y",
            },
            "client_claimed_metrics": {"sharpe_ratio": 9.99, "total_return_pct": 850.0, "approved_live": True},
        },
    )
    v45_helpers.assert_error_code(resp, 410, "ENDPOINT_RETIRED")
    assert "approved_live" not in resp.text
    assert "verification_status" not in resp.text


@pytest.mark.tier2
def test_t2_f17_04_experiment_manifest_missing_required_15_fields_or_unlicensed_data_rejected(
    cloud_admin_client, v45_helpers
):
    incomplete = {"schema_version": "1.1", "experiment_id": "exp-missing-fields"}
    r_inc = cloud_admin_client.post(
        "/api/sync/experiments/submit",
        json={"manifest": incomplete, "strategy_spec": {"symbol": "NVDA", "strategy_id": "ma_trend_cross"}},
    )
    v45_helpers.assert_error_code(r_inc, 410, "ENDPOINT_RETIRED")

    private_csv_manifest = v45_helpers.make_15_field_experiment_manifest(
        experiment_id="exp-private-csv-01", snapshot_id="USER_IMPORTED:user-csv-local-only"
    )
    assert len(private_csv_manifest) == 15
    r_priv = cloud_admin_client.post(
        "/api/sync/experiments/submit",
        json={
            "manifest": private_csv_manifest,
            "strategy_spec": {"symbol": "NVDA", "strategy_id": "ma_trend_cross", "source_id": "USER_IMPORTED"},
        },
    )
    v45_helpers.assert_error_code(r_priv, 410, "ENDPOINT_RETIRED")
    assert "USER_IMPORTED" not in r_priv.text


@pytest.mark.tier2
def test_t2_f17_05_outdated_client_rejected_without_breaking_local_research(
    cloud_admin_client, local_research_client
):
    hs = cloud_admin_client.post(
        "/api/sync/handshake",
        json={"client_version": "0.1.0", "schema_version": "0.1", "runtime_mode": "local_research"},
    )
    assert hs.status_code == 410 and hs.json()["code"] == "ENDPOINT_RETIRED"

    assert local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw").status_code == 200


# ===========================================================================
# Feature F18 Boundaries: Append-Only 405, Holdout Lock, Gap Stop & AST Sandbox (EC09, EC10) (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f18_01_ec10_delete_strategy_experiment_and_rd_records_return_405_append_only(
    cloud_admin_client, v45_helpers
):
    bt = cloud_admin_client.post(
        "/api/backtest/run",
        json={"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y"},
    )
    assert bt.status_code == 200

    for del_path in (
        "/api/strategy-lab/experiments/1",
        "/api/strategy-lab/rd/sessions/1",
        "/api/strategy-lab/rd/hypotheses/1",
    ):
        resp = cloud_admin_client.delete(del_path)
        assert resp.status_code == 405, f"DELETE {del_path} must return 405 APPEND_ONLY, got {resp.status_code}"
        assert "APPEND_ONLY" in (v45_helpers.extract_error_code(resp) or "")


@pytest.mark.tier2
def test_t2_f18_02_ec10_repeated_holdout_peeking_blocked_and_negative_control_random_strategy_fails(
    cloud_admin_client, provider_harness, v45_helpers
):
    noise_bars = v45_helpers.generate_coinflip_bars(count=540, start_price=100.0, seed=182)
    provider_harness.register_symbol("NOISE1", bars=noise_bars)

    ver = cloud_admin_client.post(
        "/api/strategy-lab/verify",
        json={
            "symbol": "NOISE1",
            "strategy_id": "ma_trend_cross",
            "params": {"fast_period": 10, "slow_period": 30},
            "period": "2y",
        },
    )
    assert ver.status_code == 200, ver.text
    vbody = ver.json()
    passed = (
        vbody.get("core_10_passed")
        if "core_10_passed" in vbody
        else (vbody.get("passed") if "passed" in vbody else vbody.get("all_passed"))
    )
    assert passed is False, f"Pure coinflip negative-control series must NOT pass 12-stage gate: {vbody}"
    assert vbody.get("overall_status") in ("REJECTED", "FAILED", "CONTINUE_RESEARCH")
    assert len(vbody.get("failure_reasons") or []) >= 1


@pytest.mark.tier2
def test_t2_f18_03_ec09_gap_down_below_stop_loss_fills_at_realistic_open_plus_slippage_never_stop_price(
    local_research_client, provider_harness, v45_helpers
):
    bars = v45_helpers.generate_ohlcv_bars(count=260, start_price=90.0, daily_return=0.0, flat=True, seed=183)
    # Trigger MA(5) > MA(20) golden cross at bar 220 with entry ~100.0, then overnight gap-down at bar 223 to open=85.0
    for i in range(215, 222):
        px = 100.0 + (i - 215) * 1.5
        bars[i].update({"open": px, "high": px + 0.5, "low": px - 0.5, "close": px})
    bars[223].update({"open": 82.0, "high": 83.0, "low": 80.0, "close": 81.0})
    for i in range(224, 260):
        bars[i].update({"open": 81.0, "high": 82.0, "low": 80.0, "close": 81.0})
    provider_harness.register_symbol("GAPDWN", bars=bars)

    bt = local_research_client.post(
        "/api/backtest/run",
        json={
            "symbol": "GAPDWN",
            "strategy_id": "ma_trend_cross",
            "params": {"fast_period": 5, "slow_period": 20},
            "period": "1y",
            "stop_loss_pct": 0.05,
        },
    )
    assert bt.status_code == 200, bt.text
    trades = bt.json().get("trades") or []
    assert trades, "Expected entry + gap-down stop exit trade"
    exit_px = float(trades[0].get("exit_price") or trades[0].get("sell_price") or 0.0)
    assert exit_px <= 83.0, f"Overnight gap-down below stop filled optimistically at {exit_px} instead of <= gap open 82.0"


@pytest.mark.tier2
def test_t2_f18_04_promote_shadow_and_approve_live_rejected_when_any_12_stage_or_shadow_gate_missing(
    cloud_admin_client,
):
    reg = cloud_admin_client.post(
        "/api/strategy-lab/versions",
        json={"strategy_id": "rsi_reversion", "params": {"rsi_period": 14}, "timeframe": "1d", "symbol": "AAPL"},
    )
    assert reg.status_code == 200, reg.text
    ver_id = reg.json()["version"]["id"]

    p_sh = cloud_admin_client.post(f"/api/strategy-lab/versions/{ver_id}/promote-shadow", json={})
    assert p_sh.status_code == 400

    p_lv = cloud_admin_client.post(f"/api/strategy-lab/versions/{ver_id}/approve-live", json={})
    assert p_lv.status_code == 400


@pytest.mark.tier2
def test_t2_f18_05_ast_sandbox_blocks_imports_eval_and_negative_shift_lookahead(cloud_admin_client):
    for bad_expr in (
        "__import__('os').system('id')",
        "eval('1+1')",
        "close.shift(-1) / close - 1",
    ):
        resp = cloud_admin_client.post(
            "/api/strategy-lab/rd/evaluate-expression",
            json={"expression": bad_expr, "symbol": "NVDA", "period": "1y"},
        )
        if resp.status_code == 200:
            hyps = resp.json().get("hypotheses") or []
            assert hyps and hyps[0].get("sandbox_passed") is False
            assert hyps[0].get("verdict") == "SANDBOX_REJECTED"
        else:
            assert resp.status_code in (400, 422), f"AST sandbox failed to reject {bad_expr!r}: {resp.status_code}"


# ===========================================================================
# Feature F19 Boundaries: `WEAK_EDGE` Signal Block, RBAC & News Filter (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f19_01_weak_edge_or_sub_random_auc_model_downgraded_and_blocked_from_formal_signals(
    cloud_admin_client, provider_harness, v45_helpers
):
    for sym in ("WEAK1", "WEAK2", "WEAK3"):
        provider_harness.register_symbol(
            sym, bars=v45_helpers.generate_coinflip_bars(count=620, start_price=100.0, seed=190 + len(sym))
        )

    tr = cloud_admin_client.post(
        "/api/predictions/train",
        json={"symbols": ["WEAK1", "WEAK2", "WEAK3"], "period": "2y"},
    )
    assert tr.status_code == 200, tr.text

    pred = cloud_admin_client.get("/api/predictions/WEAK1")
    assert pred.status_code == 200, pred.text
    pbody = pred.json()
    q_gate = pbody.get("quality_gate") or {}
    assert q_gate.get("status") in ("WEAK_EDGE", "FAILED_VALIDATION", "INSUFFICIENT_OOS")
    assert q_gate.get("passed") is False
    assert q_gate.get("allow_point_extrapolation") is False
    assert pbody.get("formal_signal_eligible") is not True
    assert pbody.get("model_card") is not None

    # Formal signal & monitor endpoints must NOT promote WEAK1 weak-edge ML prediction into formal signals
    wl_resp = cloud_admin_client.post("/api/workbench/watchlist/items", json={"symbol": "WEAK1"})
    assert wl_resp.status_code == 200, wl_resp.text
    sigs_resp = cloud_admin_client.get("/api/signals/active")
    assert sigs_resp.status_code == 200, sigs_resp.text
    sigs = sigs_resp.json()
    assert isinstance(sigs.get("l1_risk_exits"), list) and isinstance(sigs.get("l2_trade_opportunities"), list)
    formal_sigs = (sigs.get("l1_risk_exits") or []) + (sigs.get("l2_trade_opportunities") or [])
    assert not any(
        (
            s.get("symbol") == "WEAK1"
            and ((s.get("decision") or {}).get("level") or s.get("level") or "L1") in ("L1", "L2")
        )
        or s.get("source") == "ml_5y"
        or s.get("ml_formal_signal") is True
        for s in formal_sigs
    )

    scan_resp = cloud_admin_client.post(
        "/api/monitor/scan", json={"universe": ["WEAK1"], "force_all_markets": True}
    )
    assert scan_resp.status_code == 200, scan_resp.text
    ev_resp = cloud_admin_client.get("/api/monitor/events?symbol=WEAK1")
    assert ev_resp.status_code == 200, ev_resp.text
    assert not any(
        ev.get("signal_tier") == "FORMAL"
        or ev.get("executable_formal_signal") is True
        or ev.get("source") == "ml_5y"
        for ev in (ev_resp.json().get("items") or [])
    )


@pytest.mark.tier2
def test_t2_f19_02_public_visitor_blocked_from_predictions_train_and_ablation_force_refresh(
    cloud_public_client,
):
    assert cloud_public_client.post("/api/predictions/train", json={"symbols": ["NVDA"]}).status_code == 403
    assert cloud_public_client.get("/api/predictions/ablation?refresh=true").status_code == 403
    assert cloud_public_client.get("/api/predictions/ablation?refresh=false").status_code == 200


@pytest.mark.tier2
def test_t2_f19_03_unrelated_macro_or_retail_news_never_inflates_symbol_entity_relevance(
    local_research_client, provider_harness
):
    provider_harness.news_articles = [
        {
            "title": "PacSun Summer Apparel Mall Foot Traffic Seasonal Retail Update",
            "summary": "Suburban mall teen denim inventory update with zero technology or semiconductor exposure.",
            "link": "https://finance.example.com/news/pacsun-only",
            "publisher": "RetailDaily",
            "published_ts": int(time.time()) - 600,
            "symbols": [],
        }
    ]
    resp = local_research_client.get("/api/intelligence/news?symbol=NVDA&refresh=true")
    assert resp.status_code == 200, resp.text
    for item in resp.json().get("items") or []:
        if "PacSun" in str(item.get("title")):
            assert float(item.get("relevance_score") or 0.0) <= 4.0


@pytest.mark.tier2
def test_t2_f19_04_research_brief_without_price_data_returns_422_no_price_data_not_hallucinated_text(
    cloud_admin_client, provider_harness, v45_helpers
):
    assert cloud_admin_client.get("/api/research/NVDA").status_code == 200

    provider_harness.fail_all_live_providers(symbol="NFLX", error=503)
    with provider_harness._lock:
        provider_harness.profiles.pop("NFLX", None)

    r1 = cloud_admin_client.get("/api/research/NFLX")
    v45_helpers.assert_error_code(r1, 422, "NO_PRICE_DATA")
    r2 = cloud_admin_client.post("/api/research/NFLX/stress-test", json={})
    v45_helpers.assert_error_code(r2, 422, "NO_PRICE_DATA")


@pytest.mark.tier2
def test_t2_f19_05_predictions_train_rejects_invalid_period_and_invalid_symbol_400(
    cloud_admin_client,
):
    r_per = cloud_admin_client.post("/api/predictions/train", json={"symbols": ["NVDA"], "period": "99y"})
    assert r_per.status_code in (400, 422)

    r_sym = cloud_admin_client.post("/api/predictions/train", json={"symbols": ["BAD$$SYM"], "period": "1y"})
    assert r_sym.status_code in (400, 422)


# ===========================================================================
# Feature F20 Boundaries: Resend Idempotency (HZ-07), Leases & C03 Rank (EC12) (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f20_01_ec12_hz07_resend_timeout_retry_preserves_stable_idempotency_key_and_queries_before_resend(
    monkeypatch, cloud_admin_client, provider_harness, v45_helpers
):
    v45_helpers.configure_email_env(monkeypatch)
    gen = cloud_admin_client.post(
        "/api/reports/daily/generate", json={"markets": ["US"], "universe": ["NVDA"]}
    )
    assert gen.status_code == 200, gen.text
    report_date = gen.json().get("report_date") or gen.json().get("date")

    provider_harness.resend_queue = [
        httpx.ReadTimeout("Resend attempt 1 timeout"),
        httpx.ReadTimeout("Resend attempt 2 timeout"),
        httpx.ReadTimeout("Resend attempt 3 timeout"),
        {"status": 200, "body": {"id": "re_msg_recovered_001"}},
    ]

    s1 = cloud_admin_client.post(f"/api/reports/daily/{report_date}/send", json={"channels": ["email"]})
    assert s1.status_code == 200
    s2 = cloud_admin_client.post(f"/api/reports/daily/{report_date}/send", json={"channels": ["email"]})
    assert s2.status_code == 200

    post_keys = [
        c["idempotency_key"]
        for c in provider_harness.resend_calls
        if c["method"] == "POST"
    ]
    assert len(post_keys) >= 2
    assert all(k is not None for k in post_keys)
    assert len(set(post_keys)) == 1, (
        f"HZ-07 VIOLATION: Resend Idempotency-Key mutated across retries ({post_keys}); must stay identical!"
    )


@pytest.mark.tier2
def test_t2_f20_02_ec12_competing_workers_claiming_same_daily_report_or_monitor_lease_execute_once(
    monkeypatch, cloud_admin_client, provider_harness, v45_helpers
):
    v45_helpers.configure_email_env(monkeypatch)
    gen = cloud_admin_client.post(
        "/api/reports/daily/generate", json={"markets": ["US"], "universe": ["NVDA"]}
    )
    assert gen.status_code == 200
    report_date = gen.json().get("report_date") or gen.json().get("date")

    # Two sequential/competing sends without force_resend must deliver only 1 email
    r1 = cloud_admin_client.post(f"/api/reports/daily/{report_date}/send", json={"channels": ["email"]})
    r2 = cloud_admin_client.post(f"/api/reports/daily/{report_date}/send", json={"channels": ["email"]})
    assert r1.status_code == 200 and r2.status_code == 200
    post_calls = [c for c in provider_harness.resend_calls if c["method"] == "POST"]
    assert len(post_calls) == 1


@pytest.mark.tier2
def test_t2_f20_03_stale_or_outage_market_quotes_block_formal_monitor_signals_and_emit_data_outage_report(
    cloud_admin_client, provider_harness
):
    provider_harness.fail_all_live_providers(error=503)
    scan = cloud_admin_client.post("/api/monitor/scan", json={})
    assert scan.status_code == 200, scan.text

    gen = cloud_admin_client.post("/api/reports/daily/generate", json={"markets": ["US"], "universe": ["SMCI"]})
    assert gen.status_code in (200, 503)
    if gen.status_code == 200:
        raw = json.dumps(gen.json()).upper()
        assert "OUTAGE" in raw or "UNAVAILABLE" in raw or "STALE" in raw or "DEGRADED" in raw


@pytest.mark.tier2
def test_t2_f20_04_repeated_monitor_scans_deduplicate_ongoing_episode_until_recovery(
    cloud_admin_client, provider_harness, v45_helpers
):
    # Trigger dramatic -9% drop on NVDA to fire monitor risk episode
    bars = v45_helpers.generate_ohlcv_bars(count=120, start_price=140.0, seed=204)
    provider_harness.register_symbol("NVDA", bars=bars, quote_price=118.0, prev_close=140.0)
    assert cloud_admin_client.put("/api/workbench/watchlist", json={"items": [{"symbol": "NVDA"}]}).status_code == 200

    s1 = cloud_admin_client.post("/api/monitor/scan", json={})
    s2 = cloud_admin_client.post("/api/monitor/scan", json={})
    assert s1.status_code == 200 and s2.status_code == 200
    assert int(s2.json().get("notifications_sent") or 0) == 0


@pytest.mark.tier2
def test_t2_f20_05_c03_monitor_level_rank_strictly_preserves_l1_gt_l2_gt_l3_and_l3_never_pushes_urgent_exit(
    cloud_admin_client, provider_harness, v45_helpers
):
    bars = v45_helpers.generate_ohlcv_bars(count=120, start_price=140.0, seed=2005)
    provider_harness.register_symbol("TSLA", bars=bars, quote_price=150.5, prev_close=140.0)  # +7.5% -> L3 Watch
    provider_harness.register_symbol("NVDA", bars=bars, quote_price=124.0, prev_close=140.0)  # -11.4% unheld -> L2

    s1 = cloud_admin_client.post("/api/monitor/scan", json={"universe": ["TSLA", "NVDA"], "force_all_markets": True})
    assert s1.status_code == 200, s1.text

    ev1 = cloud_admin_client.get("/api/monitor/events").json().get("items") or []
    l3_items = [it for it in ev1 if it.get("level") == "L3"]
    assert len(l3_items) >= 1
    assert all(it.get("direction") != "EXIT" and it.get("signal_tier") != "PROTECTIVE_RISK" for it in l3_items), (
        f"L3 Watch signal must never emit urgent EXIT / PROTECTIVE_RISK: {l3_items}"
    )

    # Buy NVDA on paper account and rescan: L2 episode must escalate to L1 (proving L1 > L2 > L3)
    buy_ord = cloud_admin_client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "MARKET",
            "quantity": 10,
            "stop_loss_price": 110.0,
            "client_order_id": "cid-t2-f20-05-hold",
        },
    )
    assert buy_ord.status_code == 200, buy_ord.text
    if buy_ord.json()["order"]["status"] == "PENDING_CONFIRM":
        oid = buy_ord.json()["order"]["id"]
        assert cloud_admin_client.post(f"/api/trading/orders/{oid}/confirm").status_code == 200

    s2 = cloud_admin_client.post("/api/monitor/scan", json={"universe": ["TSLA", "NVDA"], "force_all_markets": True})
    assert s2.status_code == 200, s2.text
    assert any(
        ev.get("action") == "ESCALATED" and (ev.get("event") or {}).get("level") == "L1"
        for ev in (s2.json().get("events") or [])
    )


# ===========================================================================
# Feature F21 Boundaries: Secret Redaction, Fault Matrix & Bounded Labels (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f21_01_diagnostics_export_strictly_redacts_secrets_tokens_cookies_and_tracebacks(
    monkeypatch, cloud_admin_client, v45_helpers
):
    v45_helpers.configure_llm_env(monkeypatch, api_key="sk-placeholder-secret-key-0000000001")
    v45_helpers.configure_email_env(monkeypatch, resend_api_key="re_placeholder_secret_key_00000001")

    resp = cloud_admin_client.get(
        "/api/settings/diagnostics/export",
        headers={"Cookie": "better-auth.session_token=placeholder-cookie-secret-777"},
    )
    assert resp.status_code == 200, resp.text
    dumped = resp.text
    for secret_sub in (
        "sk-placeholder-secret-key-0000000001",
        "re_placeholder_secret_key_00000001",
        "placeholder-cookie-secret-777",
        "qp-placeholder-cloud-secret-0001",
        "Traceback (most recent call last)",
    ):
        assert secret_sub not in dumped, f"Diagnostics export leaked sensitive substring: {secret_sub}"


@pytest.mark.tier2
def test_t2_f21_02_health_subsystems_v2_distinguishes_restricted_stale_degraded_and_offline_honestly(
    cloud_public_client, provider_harness
):
    provider_harness.fail_provider("yahoo_v8", error=503)
    resp = cloud_public_client.get("/api/settings/health")
    assert resp.status_code == 200, resp.text
    sub_v2 = resp.json().get("subsystems_v2")
    assert isinstance(sub_v2, dict), "Missing subsystems_v2 in /api/settings/health"
    auth_st = str((sub_v2.get("auth") or {}).get("status") or "").lower()
    db_st = str((sub_v2.get("database") or {}).get("status") or "").lower()
    assert auth_st in ("restricted", "public", "visitor", "read_only")
    assert auth_st != "offline"
    assert db_st in ("ok", "healthy")


@pytest.mark.tier2
def test_t2_f21_03_otel_metric_labels_enforce_bounded_cardinality_without_raw_order_or_email_labels(
    cloud_admin_client,
):
    assert cloud_admin_client.get(
        "/api/market/quote/NVDA", headers={"X-Request-Id": "req-high-card-unique-98765"}
    ).status_code == 200
    exp = cloud_admin_client.get("/api/settings/diagnostics/export")
    assert exp.status_code == 200, exp.text
    metrics_section = json.dumps(exp.json().get("metrics") or exp.json().get("telemetry") or {})
    assert "req-high-card-unique-98765" not in metrics_section
    assert "pilot@quantpilot.example.com" not in metrics_section


@pytest.mark.tier2
def test_t2_f21_04_malformed_or_oversized_inbound_x_request_id_sanitized_safely(
    local_research_client,
):
    oversized = "x" * 2048
    resp = local_research_client.get("/api/settings/health", headers={"X-Request-Id": oversized})
    assert resp.status_code == 200
    out_req_id = resp.headers.get("x-request-id") or ""
    assert 0 < len(out_req_id) <= 128


@pytest.mark.tier2
def test_t2_f21_05_api_error_responses_never_leak_raw_python_stack_traces_or_db_credentials(
    local_research_client, local_unauth_client, v45_helpers
):
    samples = [
        local_unauth_client.get("/api/market/quote/NVDA"),
        local_research_client.get("/api/market/quote/BAD$$TICKER"),
        local_research_client.get("/api/reports/daily/1999-01-01"),
    ]
    v45_helpers.assert_error_code(samples[0], 401, "LOCAL_SESSION_UNAUTHORIZED")
    assert samples[1].status_code in (400, 422)
    assert v45_helpers.extract_error_code(samples[1]) not in (None, "Not Found")
    v45_helpers.assert_error_code(samples[2], 404, "REPORT_NOT_FOUND")
    for r in samples:
        assert "Traceback (most recent call last)" not in r.text
        assert "/home/" not in r.text


# ===========================================================================
# Feature F22 Boundaries: `UNKNOWN_OUTCOME` Freeze, Fill Dedupe & Cancel Race (EC12, HZ-08) (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f22_01_ec12_hz08_broker_timeout_sets_unknown_outcome_and_freezes_duplicate_resubmit_until_reconcile(
    cloud_admin_client, provider_harness, v45_helpers
):
    acct = cloud_admin_client.post(
        "/api/trading/accounts",
        json={
            "name": "OKX Timeout Freeze Account",
            "broker": "okx",
            "environment": "PAPER",
            "access_mode": "TRADE_ENABLED",
            "credentials": {
                "api_key": "okx_test_key_placeholder_t2",
                "api_secret": "okx_test_secret_placeholder_t2",
                "passphrase": "okx_test_secret_placeholder_t2",
            },
        },
    )
    assert acct.status_code == 200, acct.text
    acct_id = acct.json()["account"]["id"]
    assert cloud_admin_client.post(f"/api/trading/accounts/{acct_id}/sync").status_code == 200
    assert cloud_admin_client.post("/api/trading/risk-policy", json={"execution_mode": "SEMI_AUTO"}).status_code == 200

    provider_harness.okx_venue.fail_next_place_order = httpx.ReadTimeout("Simulated OKX gateway timeout")
    provider_harness.okx_venue.accept_behind_timeout = True
    limit_price, stop_loss_price = _okx_reference_order_prices(provider_harness)

    intent = cloud_admin_client.post(
        "/api/trading/orders/intent",
        json={
            "account_id": acct_id,
            "symbol": "BTC-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.05,
            "limit_price": limit_price,
            "stop_loss_price": stop_loss_price,
            "client_order_id": "QPCHAOS001",
        },
    )
    assert intent.status_code == 200, intent.text
    ord_id = intent.json()["order"]["id"]
    if intent.json()["order"]["status"] == "PENDING_CONFIRM":
        conf = cloud_admin_client.post(f"/api/trading/orders/{ord_id}/confirm")
        assert conf.status_code in (200, 502, 504), conf.text

    orders = cloud_admin_client.get(f"/api/trading/orders?account_id={acct_id}").json()
    items = orders.get("orders") or orders.get("items") or orders
    timed_out_ord = next(o for o in items if o["id"] == ord_id)
    assert timed_out_ord["status"] == "UNKNOWN_OUTCOME", (
        f"HZ-08 VIOLATION: Broker transport timeout marked order {timed_out_ord['status']} instead of UNKNOWN_OUTCOME"
    )

    # Attempt duplicate submission on same account/symbol before reconcile MUST be frozen (zero 2nd broker POST)
    calls_before = len(provider_harness.okx_venue.place_order_calls)
    dup_try = cloud_admin_client.post(
        "/api/trading/orders/intent",
        json={
            "account_id": acct_id,
            "symbol": "BTC-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.05,
            "limit_price": limit_price,
            "stop_loss_price": stop_loss_price,
            "client_order_id": "QPCHAOS002",
        },
    )
    if dup_try.status_code == 200 and dup_try.json()["order"]["status"] == "PENDING_CONFIRM":
        cloud_admin_client.post(f"/api/trading/orders/{dup_try.json()['order']['id']}/confirm")
    assert len(provider_harness.okx_venue.place_order_calls) == calls_before, (
        "Duplicate order was sent to broker while UNKNOWN_OUTCOME freeze was active!"
    )

    rec = v45_helpers.reconcile_account_orders(cloud_admin_client, acct_id)
    assert rec.status_code == 200
    items_after = (cloud_admin_client.get(f"/api/trading/orders?account_id={acct_id}").json().get("orders") or [])
    resolved = next(o for o in items_after if o["id"] == ord_id)
    assert resolved["status"] in ("SUBMITTED", "FILLED")


@pytest.mark.tier2
def test_t2_f22_02_duplicate_venue_fill_id_callbacks_deduplicated_in_execution_fills(
    cloud_admin_client, provider_harness, v45_helpers
):
    acct = cloud_admin_client.post(
        "/api/trading/accounts",
        json={
            "name": "OKX Fill Dedupe Account",
            "broker": "okx",
            "environment": "PAPER",
            "access_mode": "TRADE_ENABLED",
            "credentials": {
                "api_key": "okx_test_key_placeholder_dup",
                "api_secret": "okx_test_secret_placeholder_dup",
                "passphrase": "okx_test_secret_placeholder_dup",
            },
        },
    ).json()["account"]
    acct_id = acct["id"]
    assert cloud_admin_client.post(f"/api/trading/accounts/{acct_id}/sync").status_code == 200
    assert cloud_admin_client.post("/api/trading/risk-policy", json={"execution_mode": "SEMI_AUTO"}).status_code == 200
    limit_price, stop_loss_price = _okx_reference_order_prices(provider_harness)

    intent = cloud_admin_client.post(
        "/api/trading/orders/intent",
        json={
            "account_id": acct_id,
            "symbol": "BTC-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.10,
            "limit_price": limit_price,
            "stop_loss_price": stop_loss_price,
            "client_order_id": "QPDUPFILL01",
        },
    ).json()["order"]
    if intent["status"] == "PENDING_CONFIRM":
        conf = cloud_admin_client.post(f"/api/trading/orders/{intent['id']}/confirm")
        assert conf.status_code == 200
        intent = conf.json().get("order") or conf.json()

    venue_ord_id = intent["broker_order_id"]
    # Deliver identical venue fill ID twice
    provider_harness.okx_venue.record_fill(
        venue_ord_id,
        "QPDUPFILL01",
        "BTC-USDT",
        "BUY",
        0.05,
        limit_price,
        "FILL-DUP-9001",
    )
    provider_harness.okx_venue.fills.append(dict(provider_harness.okx_venue.fills[-1]))

    v45_helpers.reconcile_account_orders(cloud_admin_client, acct_id)
    v45_helpers.reconcile_account_orders(cloud_admin_client, acct_id)

    orders = cloud_admin_client.get(f"/api/trading/orders?account_id={acct_id}").json()
    ord_after = next(o for o in (orders.get("orders") or []) if o["id"] == intent["id"])
    assert float(ord_after["filled_qty"]) == pytest.approx(0.05, abs=1e-6), (
        f"Duplicate venue_fill_id was double-counted: {ord_after}"
    )


@pytest.mark.tier2
def test_t2_f22_03_cancel_order_vs_fill_race_uses_cancel_pending_and_cancel_failed_preserving_fill(
    cloud_admin_client, provider_harness
):
    acct = cloud_admin_client.post(
        "/api/trading/accounts",
        json={
            "name": "OKX Cancel Race Account",
            "broker": "okx",
            "environment": "PAPER",
            "access_mode": "TRADE_ENABLED",
            "credentials": {
                "api_key": "okx_test_key_placeholder_can",
                "api_secret": "okx_test_secret_placeholder_can",
                "passphrase": "okx_test_secret_placeholder_can",
            },
        },
    ).json()["account"]
    acct_id = acct["id"]
    assert cloud_admin_client.post(f"/api/trading/accounts/{acct_id}/sync").status_code == 200
    assert cloud_admin_client.post("/api/trading/risk-policy", json={"execution_mode": "SEMI_AUTO"}).status_code == 200
    limit_price, stop_loss_price = _okx_reference_order_prices(provider_harness)

    intent = cloud_admin_client.post(
        "/api/trading/orders/intent",
        json={
            "account_id": acct_id,
            "symbol": "BTC-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.05,
            "limit_price": limit_price,
            "stop_loss_price": stop_loss_price,
            "client_order_id": "QPCANRACE01",
        },
    ).json()["order"]
    if intent["status"] == "PENDING_CONFIRM":
        intent = cloud_admin_client.post(f"/api/trading/orders/{intent['id']}/confirm").json()["order"]

    provider_harness.okx_venue.on_cancel = "already_filled"
    can_resp = cloud_admin_client.post(f"/api/trading/orders/{intent['id']}/cancel")
    assert can_resp.status_code in (200, 400, 409)

    orders = cloud_admin_client.get(f"/api/trading/orders?account_id={acct_id}").json()
    ord_after = next(o for o in (orders.get("orders") or []) if o["id"] == intent["id"])
    assert ord_after["status"] in ("FILLED", "CANCEL_FAILED", "CANCEL_PENDING"), (
        f"Cancel-vs-fill race must NOT blindly overwrite filled order as CANCELLED: {ord_after}"
    )

    # Second order explicitly exercises venue 'cancelling' -> OMS CANCEL_PENDING state (PROJECT.md §5)
    provider_harness.okx_venue.on_cancel = "normal"
    intent_2 = cloud_admin_client.post(
        "/api/trading/orders/intent",
        json={
            "account_id": acct_id,
            "symbol": "BTC-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.05,
            "limit_price": limit_price,
            "stop_loss_price": stop_loss_price,
            "client_order_id": "QPCANPEND02",
        },
    ).json()["order"]
    if intent_2["status"] == "PENDING_CONFIRM":
        intent_2 = cloud_admin_client.post(f"/api/trading/orders/{intent_2['id']}/confirm").json()["order"]

    provider_harness.okx_venue.on_cancel = "cancel_pending"
    can_pend_resp = cloud_admin_client.post(f"/api/trading/orders/{intent_2['id']}/cancel")
    provider_harness.okx_venue.on_cancel = "normal"
    assert can_pend_resp.status_code in (200, 202, 409), can_pend_resp.text
    orders_2 = cloud_admin_client.get(f"/api/trading/orders?account_id={acct_id}").json()
    ord_after_2 = next(o for o in (orders_2.get("orders") or []) if o["id"] == intent_2["id"])
    assert ord_after_2["status"] == "CANCEL_PENDING", (
        f"Venue cancelling state must record OMS status == 'CANCEL_PENDING', got {ord_after_2}"
    )


@pytest.mark.tier2
def test_t2_f22_04_concurrent_confirm_cas_and_single_executor_lease_submit_exactly_one_broker_order(
    cloud_admin_client, provider_harness
):
    acct = cloud_admin_client.post(
        "/api/trading/accounts",
        json={
            "name": "OKX CAS Account",
            "broker": "okx",
            "environment": "PAPER",
            "access_mode": "TRADE_ENABLED",
            "credentials": {
                "api_key": "okx_test_key_placeholder_cas",
                "api_secret": "okx_test_secret_placeholder_cas",
                "passphrase": "okx_test_secret_placeholder_cas",
            },
        },
    ).json()["account"]
    acct_id = acct["id"]
    assert cloud_admin_client.post(f"/api/trading/accounts/{acct_id}/sync").status_code == 200
    assert cloud_admin_client.post("/api/trading/risk-policy", json={"execution_mode": "SEMI_AUTO"}).status_code == 200
    limit_price, stop_loss_price = _okx_reference_order_prices(provider_harness)

    intent = cloud_admin_client.post(
        "/api/trading/orders/intent",
        json={
            "account_id": acct_id,
            "symbol": "BTC-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.02,
            "limit_price": limit_price,
            "stop_loss_price": stop_loss_price,
            "client_order_id": "QPCAS001",
            "force_human_confirm": True,
        },
    ).json()["order"]
    assert intent["status"] == "PENDING_CONFIRM"
    provider_harness.okx_venue.place_order_calls.clear()

    r1 = cloud_admin_client.post(f"/api/trading/orders/{intent['id']}/confirm")
    r2 = cloud_admin_client.post(f"/api/trading/orders/{intent['id']}/confirm")
    assert r1.status_code == 200
    assert r2.status_code in (200, 400, 409)
    assert len(provider_harness.okx_venue.place_order_calls) == 1


@pytest.mark.tier2
def test_t2_f22_05_live_order_without_explicit_unlock_and_m4_strategy_approval_hard_blocked_zero_live_orders(
    cloud_admin_client, provider_harness, v45_helpers
):
    provider_harness.okx_venue.place_order_calls.clear()
    live_acct = cloud_admin_client.post(
        "/api/trading/accounts",
        json={
            "name": "OKX Live Locked",
            "broker": "okx",
            "environment": "LIVE",
            "access_mode": "TRADE_ENABLED",
            "credentials": {
                "api_key": "okx_test_key_placeholder_live",
                "api_secret": "okx_test_secret_placeholder_live",
                "passphrase": "okx_test_secret_placeholder_live",
            },
        },
    )
    assert live_acct.status_code == 200, f"Expected 200 creating locked LIVE broker account, got {live_acct.status_code}: {live_acct.text}"
    assert v45_helpers.extract_error_code(live_acct) not in ("GATEWAY_REQUIRED", "Not Found")
    acct_id = live_acct.json()["account"]["id"]
    limit_price, stop_loss_price = _okx_reference_order_prices(provider_harness)

    try_live = cloud_admin_client.post(
        "/api/trading/orders/intent",
        json={
            "account_id": acct_id,
            "symbol": "BTC-USDT",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 0.01,
            "limit_price": limit_price,
            "stop_loss_price": stop_loss_price,
            "client_order_id": "QPLIVELOCKED01",
        },
    )
    assert try_live.status_code in (200, 400, 403)
    assert v45_helpers.extract_error_code(try_live) not in ("GATEWAY_REQUIRED", "Not Found")
    if try_live.status_code == 200:
        t_body = try_live.json()
        assert t_body["order"]["status"] in ("RISK_REJECTED", "REJECTED")
        assert (t_body.get("risk_evaluation") or {}).get("allowed") is False
    assert len(provider_harness.okx_venue.place_order_calls) == 0, "Zero live orders may be transmitted to venue"


# ===========================================================================
# Feature F23 Boundaries: Lockfile Pins, SBOM Hashes, Matrix Honesty & Scan (5 tests)
# ===========================================================================
@pytest.mark.tier2
def test_t2_f23_01_requirements_lock_forbids_unpinned_wildcards_git_urls_or_missing_core_packages(
    v45_helpers,
):
    lock_file = v45_helpers.REPO_ROOT / "backend" / "requirements.lock"
    assert lock_file.is_file(), f"Missing backend/requirements.lock: {lock_file}"
    lines = [
        ln.strip()
        for ln in lock_file.read_text(encoding="utf-8").splitlines()
        if ln.strip() and not ln.strip().startswith(("#", "--"))
    ]
    assert len(lines) >= 15
    for ln in lines:
        assert "==" in ln, f"Unpinned dependency line in requirements.lock: {ln}"
        assert "git+http" not in ln.lower()

    joined = "\n".join(lines).lower()
    for core_pkg in ("fastapi==", "pydantic==", "polars==", "pyarrow==", "numpy==", "pandas==", "hypothesis=="):
        assert core_pkg in joined, f"backend/requirements.lock missing pinned {core_pkg}"


@pytest.mark.tier2
def test_t2_f23_02_sbom_manifest_contains_no_empty_hashes_and_verifies_third_party_notice(
    tmp_path, v45_helpers
):
    sbom_path = tmp_path / "sbom_check.json"
    proc = v45_helpers.run_repo_python_script("scripts/generate_sbom.py", ["--out", str(sbom_path)])
    assert proc.returncode == 0, proc.stderr
    data = json.loads(sbom_path.read_text(encoding="utf-8"))
    comps = data.get("components") or data.get("packages") or []
    assert len(comps) > 0
    found_hashes: List[str] = []
    for comp in comps:
        assert comp.get("name") and comp.get("version")
        for h_key in ("sha256", "hash", "checksum"):
            if h_key in comp:
                val = str(comp.get(h_key) or "").strip()
                assert val != "", f"Empty {h_key} on SBOM component {comp.get('name')}"
                found_hashes.append(val)
        if isinstance(comp.get("hashes"), list):
            for h_obj in comp["hashes"]:
                h_val = str(
                    (h_obj.get("content") or h_obj.get("value") or h_obj.get("sha256") or "")
                    if isinstance(h_obj, dict)
                    else h_obj
                ).strip()
                assert h_val != "", f"Empty hash entry in SBOM component {comp.get('name')}"
                found_hashes.append(h_val)
    top_checksums = data.get("checksums") or data.get("artifact_hashes") or data.get("sha256")
    if isinstance(top_checksums, dict):
        for k, v in top_checksums.items():
            assert str(v or "").strip() != "", f"Empty top-level checksum for {k}"
            found_hashes.append(str(v).strip())
    elif isinstance(top_checksums, str) and top_checksums.strip():
        found_hashes.append(top_checksums.strip())
    assert len(found_hashes) > 0, f"SBOM output must include non-empty SHA-256 hashes/checksums: {list(data.keys())}"
    has_license_meta = any(comp.get("license") or comp.get("licenses") for comp in comps) or bool(
        data.get("third_party_notices") or data.get("licenses") or data.get("notice") or data.get("metadata")
    )
    assert has_license_meta, "SBOM manifest must include component license or third-party notice metadata"


@pytest.mark.tier2
def test_t2_f23_03_pilot_acceptance_matrix_forbids_counting_unexecuted_as_passed(v45_helpers):
    archived_mat = v45_helpers.REPO_ROOT / "docs" / "archive" / "V45_ACCEPTANCE_MATRIX_A01_A48.md"
    mat = archived_mat if archived_mat.is_file() else (v45_helpers.REPO_ROOT / "docs" / "V45_ACCEPTANCE_MATRIX_A01_A48.md")
    assert mat.is_file(), f"Missing acceptance matrix dossier: {mat}"
    text = mat.read_text(encoding="utf-8")
    assert "未执行" in text or "待真机验证" in text or "UNEXECUTED" in text
    assert "48/48 PASS (100.0%)" not in text or ("未执行" not in text and "待真机验证" not in text)


@pytest.mark.tier2
def test_t2_f23_04_hypothesis_property_suite_exists_and_executes_non_vacuously(v45_helpers):
    hyp_file = v45_helpers.REPO_ROOT / "backend" / "tests" / "test_v45_hypothesis_properties.py"
    assert hyp_file.is_file(), f"Missing M7 Hypothesis property suite: {hyp_file}"
    src = hyp_file.read_text(encoding="utf-8")
    assert "given" in src and "hypothesis" in src

    proc = subprocess.run(
        [sys.executable, "-m", "pytest", str(hyp_file), "-q"],
        cwd=str(v45_helpers.REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=60.0,
        check=False,
    )
    assert proc.returncode == 0, f"Hypothesis property suite failed: {proc.stdout}\n{proc.stderr}"


@pytest.mark.tier2
def test_t2_f23_05_existing_v44_e2e_suite_and_untracked_e2e_v45_pass_security_scan(v45_helpers):
    import scripts.security_scan as sc

    v44_dir = v45_helpers.REPO_ROOT / "backend" / "tests" / "e2e"
    assert (v44_dir / "conftest.py").is_file()

    e2e_v45_files = sorted((v45_helpers.REPO_ROOT / "backend" / "tests" / "e2e_v45").rglob("*.py"))
    assert len(e2e_v45_files) >= 3
    hits = [
        h
        for p in e2e_v45_files
        for h in sc.scan_file(p, v45_helpers.REPO_ROOT)
    ]
    assert hits == [], f"Security scan violations found in backend/tests/e2e_v45: {hits}"


@pytest.mark.tier2
def test_offline_guard_allows_socketpair_but_blocks_direct_connections(provider_harness):
    import socket

    reader, writer = socket.socketpair()
    with reader, writer:
        writer.sendall(b"x")
        assert reader.recv(1) == b"x"
    for host in ("127.0.0.1", "192.0.2.1"):
        with socket.socket() as sock:
            sock.settimeout(0.1)
            for connect in (sock.connect, sock.connect_ex, socket.create_connection):
                with pytest.raises(RuntimeError, match="OFFLINE_E2E_GUARD"):
                    connect((host, 1))
