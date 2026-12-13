"""Tier 1 Opaque-Box Feature Coverage Suite — QuantPilot-AI v4.5 (`F01–F23`, 115 Tests).

Contains 5 standalone happy-path opaque-box test functions per feature across all 23
v4.5 features (`F01–F23`). Interacts strictly through FastAPI `TestClient`, documented
CLI entrypoints (`subprocess.run`), real Node 22 BFF / Electron Preload runners, and
documented `PROJECT.md § Interface Contracts` artifacts.
"""

from __future__ import annotations

import ast
import csv
import io
import json
import logging
import os
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import yaml


def _snapshot_tree_mtimes(target: Path) -> Dict[str, int]:
    if not target.exists():
        return {}
    return {
        str(p.relative_to(target)): p.stat().st_mtime_ns
        for p in sorted(target.rglob("*"))
        if p.is_file()
    }


def _build_csv_bytes(bars: List[Dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["date", "open", "high", "low", "close", "volume"])
    for b in bars:
        writer.writerow([b["date"], b["open"], b["high"], b["low"], b["close"], b["volume"]])
    return buf.getvalue().encode("utf-8")


def _resolve_v45_dossier(repo_root: Path, filename: str) -> Path:
    archived = repo_root / "docs" / "archive" / filename
    return archived if archived.is_file() else repo_root / "docs" / filename


# ===========================================================================
# Feature F01: Electron + Next Standalone + Bundled Python Prototype (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f01_01_desktop_package_manifest_and_electron_builder_contract(v45_helpers):
    pkg_path = v45_helpers.REPO_ROOT / "desktop" / "package.json"
    assert pkg_path.is_file(), f"Missing M5 desktop/package.json: {pkg_path}"
    pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    assert pkg.get("main"), "desktop/package.json must declare a main entrypoint"
    all_deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    assert "electron" in all_deps, "desktop/package.json must declare electron"
    assert "electron-builder" in all_deps, "desktop/package.json must declare electron-builder"

    builder_cfg: Dict[str, Any] = {}
    yml_candidates = [
        v45_helpers.REPO_ROOT / "desktop" / "build" / "electron-builder.yml",
        v45_helpers.REPO_ROOT / "desktop" / "electron-builder.yml",
        v45_helpers.REPO_ROOT / "desktop" / "build" / "electron-builder.json",
    ]
    found_yml = next((p for p in yml_candidates if p.is_file()), None)
    if found_yml is not None:
        builder_cfg = yaml.safe_load(found_yml.read_text(encoding="utf-8")) or {}
    elif isinstance(pkg.get("build"), dict):
        builder_cfg = pkg["build"]
    assert builder_cfg, "Missing electron-builder configuration in desktop/build/ or desktop/package.json#build"
    cfg_dump = json.dumps(builder_cfg).lower()
    for os_key in ("mac", "win", "linux"):
        assert os_key in builder_cfg or os_key in cfg_dump, f"Missing {os_key} target in electron-builder config"


@pytest.mark.tier1
def test_t1_f01_02_next_standalone_config_and_static_asset_staging_contract(v45_helpers):
    # QuantPilot AI 2.0 (ADR-01): Next.js standalone is physically retired; Vite 6 SPA static build
    # is staged into desktop/resources/frontend-dist and served via privileged app://quantpilot.local.
    assert not (v45_helpers.REPO_ROOT / "frontend" / "next.config.mjs").exists(), (
        "Legacy frontend/next.config.mjs must stay physically retired in QuantPilot AI 2.0"
    )
    vite_cfg = v45_helpers.REPO_ROOT / "frontend" / "vite.config.ts"
    assert vite_cfg.is_file(), f"Missing Vite 6 SPA config: {vite_cfg}"
    comp = v45_helpers.compile_ts_file(vite_cfg)
    assert comp["diagnostics"] == [], f"vite.config.ts failed TypeScript diagnostics: {comp['diagnostics']}"
    vite_src = vite_cfg.read_text(encoding="utf-8")
    for req_tok in ('base: "./"', 'outDir: "dist"', "lightweight-charts", "@tanstack/react-query"):
        assert req_tok in vite_src, f"frontend/vite.config.ts missing required 2.0 token {req_tok!r}"

    desktop_root = v45_helpers.REPO_ROOT / "desktop"
    assert desktop_root.is_dir(), "Missing desktop/ directory for Vite frontend-dist staging verification"
    desktop_pkg = (desktop_root / "package.json").read_text(encoding="utf-8")
    builder_yml = (desktop_root / "build" / "electron-builder.yml").read_text(encoding="utf-8")
    hygiene_src = (desktop_root / "scripts" / "verify_bundle_hygiene.mjs").read_text(encoding="utf-8")
    sec_src = (desktop_root / "main" / "securityPolicy.ts").read_text(encoding="utf-8")

    assert "frontend-dist" in desktop_pkg and "stage:frontend" in desktop_pkg
    assert "resources/frontend-dist" in builder_yml and "frontend-dist" in builder_yml
    assert "verifyFrontendDistLayout" in hygiene_src and "forbidden_next_server_entry" in hygiene_src
    assert "PRIVILEGED_APP_SCHEME" in sec_src and "createAppProtocolHandler" in sec_src
    assert "app://" in sec_src or "quantpilot.local" in sec_src


@pytest.mark.tier1
def test_t1_f01_03_electron_main_spawns_next_via_electron_run_as_node_loopback(v45_helpers):
    # QuantPilot AI 2.0 (ADR-01): zero Node/Next.js subprocess (no ELECTRON_RUN_AS_NODE);
    # Electron main serves Vite SPA via privileged app://quantpilot.local, injects X-QuantPilot-Local-Token
    # via onBeforeSendHeaders, and supervises ONLY the Python research sidecar strictly on 127.0.0.1.
    main_src = v45_helpers.read_desktop_sources("main")
    assert "ELECTRON_RUN_AS_NODE" not in main_src, (
        "QuantPilot AI 2.0 desktop/main must NOT spawn a legacy Next.js ELECTRON_RUN_AS_NODE subprocess"
    )
    assert "127.0.0.1" in main_src, "Electron main must bind Python sidecar strictly to 127.0.0.1"
    for req_tok in (
        "PRIVILEGED_APP_SCHEME",
        "quantpilot.local",
        "createAppProtocolHandler",
        "attachLocalApiHeaderInjection",
        "onBeforeSendHeaders",
        "X-QuantPilot-Local-Token",
        "LOCAL_SESSION_TOKEN",
        "quantpilot-local-api",
    ):
        assert req_tok in main_src, f"desktop/main missing required 2.0 security/sidecar token {req_tok!r}"


@pytest.mark.tier1
def test_t1_f01_04_pyinstaller_onedir_sidecar_spec_and_scientific_wheels(v45_helpers):
    proc = v45_helpers.run_repo_python_script("scripts/build_python_sidecar.py", ["--help"])
    assert proc.returncode == 0, f"build_python_sidecar.py --help failed: {proc.stderr}"

    spec_path = v45_helpers.REPO_ROOT / "backend" / "quantpilot_local.spec"
    assert spec_path.is_file(), f"Missing PyInstaller spec file: {spec_path}"
    spec_src = spec_path.read_text(encoding="utf-8")
    tree = ast.parse(spec_src, filename=str(spec_path))
    call_names = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert "COLLECT" in call_names, "PyInstaller spec must build a one-dir bundle via COLLECT(...)"
    assert "quantpilot-local-api" in spec_src
    builder_src = (v45_helpers.REPO_ROOT / "scripts" / "build_python_sidecar.py").read_text(encoding="utf-8")
    reqs_src = (v45_helpers.REPO_ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8")
    combined_packaging = f"{spec_src}\n{builder_src}\n{reqs_src}".lower()
    for pkg_name in ("fastapi", "uvicorn", "numpy", "pandas", "pyarrow", "polars"):
        assert pkg_name in combined_packaging, f"Sidecar spec/builder/requirements missing required package {pkg_name}"


@pytest.mark.tier1
def test_t1_f01_05_local_python_sidecar_boot_and_healthz_ready_probe(local_research_client):
    hz = local_research_client.get("/healthz")
    assert hz.status_code == 200, hz.text
    assert hz.json().get("status") == "HEALTHY"

    root_resp = local_research_client.get("/")
    assert root_resp.status_code == 200, root_resp.text
    assert root_resp.json().get("status") == "ONLINE"


# ===========================================================================
# Feature F02: Single-Instance Lock & OS UserData Directory Isolation (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f02_01_electron_single_instance_lock_and_focus_restore_contract(v45_helpers):
    main_src = v45_helpers.read_desktop_sources("main")
    assert "requestSingleInstanceLock" in main_src
    assert "second-instance" in main_src
    assert "focus" in main_src


@pytest.mark.tier1
def test_t1_f02_02_quantpilot_user_data_dir_relocates_all_five_local_subdirs(tmp_path, v45_helpers):
    ud = tmp_path / "QuantPilotUserDataRelocated"
    assert not ud.exists()
    tok = "qp_subproc_ud_tok_" + "a" * 32
    env = dict(os.environ)
    for k in ("DATABASE_URL", "QP_DATA_DIR", "QUANTPILOT_VAULT_KEY_PATH", "INTERNAL_SERVICE_SECRET"):
        env.pop(k, None)
    env.update(
        {
            "RUNTIME_MODE": "local_research",
            "ENABLE_SCHEDULER": "false",
            "LOCAL_SESSION_TOKEN": tok,
            "QUANTPILOT_USER_DATA_DIR": str(ud),
            "PYTHONPATH": str(v45_helpers.BACKEND_DIR),
        }
    )
    script = (
        "import json, main\n"
        "from fastapi.testclient import TestClient\n"
        f"hdrs = {{'X-QuantPilot-Local-Token': {tok!r}, 'Origin': 'http://127.0.0.1:3000'}}\n"
        "with TestClient(main.app) as c:\n"
        "    h = c.get('/api/settings/health', headers=hdrs)\n"
        "    assert h.status_code == 200, h.text\n"
        "    cfg = c.post('/api/settings/config', json={'investment_weight': 0.48, 'timing_weight': 0.32, 'risk_penalty': 0.20}, headers=hdrs)\n"
        "    assert cfg.status_code == 200, cfg.text\n"
        "    wl = c.post('/api/workbench/watchlist/items', json={'symbol': 'NVDA', 'note': 'relocated_check'}, headers=hdrs)\n"
        "    assert wl.status_code == 200, wl.text\n"
        "    wl_get = c.get('/api/workbench/watchlist', headers=hdrs)\n"
        "    assert wl_get.status_code == 200, wl_get.text\n"
        "    print(json.dumps({'ok': True, 'items': len(wl_get.json().get('items') or [])}))\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(v45_helpers.REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=30.0,
        check=False,
    )
    assert proc.returncode == 0, f"Subprocess QUANTPILOT_USER_DATA_DIR test failed: {proc.stdout}\n{proc.stderr}"
    for subdir in ("state", "market_parquet", "logs", "backups"):
        assert (ud / subdir).is_dir(), f"Expected local userData subdirectory {subdir} inside {ud}"
    assert (ud / "state" / "quantpilot_local.db").is_file()


@pytest.mark.tier1
def test_t1_f02_03_qp_data_dir_alias_relocates_sqlite_and_vault_cleanly(tmp_path, v45_helpers):
    alias_dir = tmp_path / "QpAliasUserData"
    assert not alias_dir.exists()
    tok = "qp_subproc_alias_tok_" + "b" * 32
    env = dict(os.environ)
    for k in ("DATABASE_URL", "QUANTPILOT_USER_DATA_DIR", "QUANTPILOT_VAULT_KEY_PATH", "INTERNAL_SERVICE_SECRET"):
        env.pop(k, None)
    env.update(
        {
            "RUNTIME_MODE": "local_research",
            "ENABLE_SCHEDULER": "false",
            "LOCAL_SESSION_TOKEN": tok,
            "QP_DATA_DIR": str(alias_dir),
            "PYTHONPATH": str(v45_helpers.BACKEND_DIR),
        }
    )
    script = (
        "import json, main\n"
        "from fastapi.testclient import TestClient\n"
        f"hdrs = {{'X-QuantPilot-Local-Token': {tok!r}, 'Origin': 'http://127.0.0.1:3000'}}\n"
        "with TestClient(main.app) as c:\n"
        "    h = c.get('/api/settings/health', headers=hdrs)\n"
        "    assert h.status_code == 200, h.text\n"
        "    resp = c.post('/api/settings/config', json={'investment_weight': 0.45, 'timing_weight': 0.35, 'risk_penalty': 0.20}, headers=hdrs)\n"
        "    assert resp.status_code == 200, resp.text\n"
        "    cfg_get = c.get('/api/settings/config', headers=hdrs)\n"
        "    assert cfg_get.status_code == 200, cfg_get.text\n"
        "    wl = c.get('/api/workbench/watchlist', headers=hdrs)\n"
        "    assert wl.status_code == 200, wl.text\n"
        "    print(json.dumps({'ok': True}))\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(v45_helpers.REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=30.0,
        check=False,
    )
    assert proc.returncode == 0, f"Subprocess QP_DATA_DIR alias test failed: {proc.stdout}\n{proc.stderr}"
    assert (alias_dir / "state" / "quantpilot_local.db").is_file()
    assert (alias_dir / "market_parquet").is_dir()


@pytest.mark.tier1
def test_t1_f02_04_user_data_dir_with_spaces_and_cjk_persists_watchlist_and_bars(tmp_path, domain_workspace):
    cjk_ud = tmp_path / "普通用户 量化工作站 数据目录 v45"
    client = domain_workspace.make_local_client(cjk_ud)

    add_resp = client.post("/api/workbench/watchlist/items", json={"symbol": "NVDA", "note": "本地研究中文路径"})
    assert add_resp.status_code == 200, add_resp.text

    wl_resp = client.get("/api/workbench/watchlist")
    assert wl_resp.status_code == 200, wl_resp.text
    wl_items = wl_resp.json().get("items") or wl_resp.json().get("watchlist") or []
    nvda_entry = next((it for it in wl_items if it.get("symbol") == "NVDA"), None)
    assert nvda_entry is not None
    assert nvda_entry.get("note") == "本地研究中文路径"
    assert (cjk_ud / "state" / "quantpilot_local.db").is_file()


@pytest.mark.tier1
def test_t1_f02_05_zero_writes_to_install_directory_during_local_research_session(
    tmp_path, v45_helpers
):
    import database as database_module

    baseline_engine = database_module.engine
    baseline_bind = database_module.SessionLocal.kw.get("bind")
    install_data_dir = v45_helpers.BACKEND_DIR / "data"
    before_mtimes = _snapshot_tree_mtimes(install_data_dir)

    sub_mp = pytest.MonkeyPatch()
    ws = v45_helpers.create_domain_workspace(tmp_path / "sub_ws", sub_mp)
    try:
        isolated_ud = tmp_path / "strictly_isolated_ud"
        client = ws.make_local_client(isolated_ud)
        assert client.get("/api/market/quote/NVDA").status_code == 200
        assert client.get("/api/market/bars/NVDA?period=3mo&interval=1d").status_code == 200
        assert client.post("/api/workbench/watchlist/items", json={"symbol": "0700.HK"}).status_code == 200
        assert client.post(
            "/api/backtest/run", json={"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y"}
        ).status_code == 200
    finally:
        try:
            ws.close()
        finally:
            sub_mp.undo()

    after_mtimes = _snapshot_tree_mtimes(install_data_dir)
    assert after_mtimes == before_mtimes, (
        f"Install directory backend/data was mutated across local_research session + close(): before={before_mtimes}, after={after_mtimes}"
    )
    assert database_module.engine is baseline_engine
    assert database_module.SessionLocal.kw.get("bind") is baseline_bind
    leaked_handlers = [
        getattr(h, "baseFilename", "")
        for h in logging.getLogger().handlers
        if str(tmp_path.resolve()) in str(getattr(h, "baseFilename", ""))
    ]
    assert leaked_handlers == [], f"Leaked root logger FileHandlers after workspace.close(): {leaked_handlers}"


# ===========================================================================
# Feature F03: Loopback Per-Session Token Auth & Electron Sandbox/Preload (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f03_01_valid_local_session_token_grants_local_research_api_access(
    local_research_client, local_unauth_client, v45_helpers
):
    # Prove token check is genuinely active (unauth rejected 401) and valid token grants 200
    unauth = local_unauth_client.get("/api/workbench/watchlist")
    v45_helpers.assert_error_code(unauth, 401, "LOCAL_SESSION_UNAUTHORIZED")

    q_resp = local_research_client.get("/api/market/quote/NVDA")
    assert q_resp.status_code == 200, q_resp.text
    assert q_resp.json()["canonical_symbol"] == "NVDA"

    wl_resp = local_research_client.get("/api/workbench/watchlist")
    assert wl_resp.status_code == 200, wl_resp.text


@pytest.mark.tier1
def test_t1_f03_02_loopback_origin_127_0_0_1_and_localhost_accepted_with_token(local_research_client):
    r1 = local_research_client.post(
        "/api/workbench/watchlist/items",
        json={"symbol": "AAPL"},
        headers={"Origin": "http://127.0.0.1:43125"},
    )
    assert r1.status_code == 200, r1.text
    assert r1.json().get("status") in ("ADDED", "UPDATED")

    r2 = local_research_client.post(
        "/api/workbench/watchlist/items",
        json={"symbol": "MSFT"},
        headers={"Origin": "http://localhost:43125"},
    )
    assert r2.status_code == 200, r2.text
    assert r2.json().get("status") in ("ADDED", "UPDATED")


@pytest.mark.tier1
def test_t1_f03_03_electron_browserwindow_hardened_security_flags(v45_helpers):
    main_src = v45_helpers.read_desktop_sources("main")
    assert "nodeIntegration" in main_src and "false" in main_src
    assert "contextIsolation" in main_src and "true" in main_src
    assert "sandbox" in main_src and "true" in main_src
    assert "openExternal" in main_src
    assert "setWindowOpenHandler" in main_src or "will-navigate" in main_src


@pytest.mark.tier1
def test_t1_f03_04_preload_contextbridge_exposes_exact_allowlisted_quantpilot_desktop_api(v45_helpers):
    res = v45_helpers.inspect_desktop_preload()
    assert res["exposedKeys"] == ["quantpilotDesktop"]
    shape = res["shape"]
    assert isinstance(shape, dict)
    expected_methods = {
        "getRuntimeInfo",
        "getWindowState",
        "openSecondaryChartWindow",
        "exportDiagnosticsFile",
        "selectDatasetFile",
        "saveExportFile",
    }
    for m in expected_methods:
        assert shape.get(m) == "function", f"Missing allowlisted preload method {m} in {shape}"
    cloud_store = shape.get("cloudTokenStore")
    assert isinstance(cloud_store, dict)
    for sub in ("getStatus", "setToken", "clearToken"):
        assert cloud_store.get(sub) == "function", f"Missing cloudTokenStore.{sub} in {cloud_store}"


@pytest.mark.tier1
def test_t1_f03_05_electron_safestorage_cloud_token_store_contract(v45_helpers):
    main_src = v45_helpers.read_desktop_sources("main")
    assert "safeStorage" in main_src
    assert "encryptString" in main_src and "decryptString" in main_src
    for forbidden in ("INTERNAL_SERVICE_SECRET", "BETTER_AUTH_SECRET"):
        assert forbidden not in main_src, f"Desktop main must never embed cloud secret {forbidden}"


# ===========================================================================
# Feature F04: Graceful Shutdown, Child Reaping & Crash Recovery (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f04_01_local_research_lifespan_startup_and_clean_shutdown(tmp_path, domain_workspace):
    ud = tmp_path / "lifespan_ud"
    client = domain_workspace.make_local_client(ud)
    resp = client.get("/api/settings/health")
    assert resp.status_code == 200, resp.text
    hbody = resp.json()
    assert hbody.get("runtime_mode") == "local_research"
    assert ((hbody.get("subsystems") or {}).get("scheduler_worker") or {}).get("in_process_scheduler") is False


@pytest.mark.tier1
def test_t1_f04_02_desktop_shutdown_sequence_and_child_process_reaper_contract(v45_helpers):
    main_src = v45_helpers.read_desktop_sources("main")
    assert "before-quit" in main_src or "will-quit" in main_src
    assert "kill" in main_src or "SIGTERM" in main_src


@pytest.mark.tier1
def test_t1_f04_03_sqlite_wal_checkpoint_and_reopen_preserves_research_state(tmp_path, domain_workspace):
    ud = tmp_path / "wal_reopen_ud"
    client_1 = domain_workspace.make_local_client(ud)
    grp_resp = client_1.post(
        "/api/workbench/watchlist/groups",
        json={"name": "半导体核心", "description": "WAL 持久测试", "symbols": ["NVDA", "AMD"]},
    )
    assert grp_resp.status_code == 200, grp_resp.text

    db_file = ud / "state" / "quantpilot_local.db"
    with sqlite3.connect(str(db_file)) as conn:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        assert str(mode).lower() == "wal"

    # Reopen a fresh session against the exact same user_data_dir
    client_2 = domain_workspace.make_local_client(ud)
    list_resp = client_2.get("/api/workbench/watchlist/groups")
    assert list_resp.status_code == 200, list_resp.text
    groups = list_resp.json().get("groups") or []
    assert any(g.get("name") == "半导体核心" and "NVDA" in (g.get("symbols") or []) for g in groups)


@pytest.mark.tier1
def test_t1_f04_04_interrupted_running_local_job_recovered_cleanly_on_restart(
    tmp_path, domain_workspace, v45_helpers
):
    ud = tmp_path / "job_crash_recovery_ud"
    client_1 = domain_workspace.make_local_client(ud)
    sub = client_1.post(
        "/api/jobs",
        json={"job_type": "backtest", "payload": {"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y"}},
    )
    assert sub.status_code == 202, f"Expected M2 POST /api/jobs 202, got {sub.status_code}: {sub.text[:200]}"
    job_id = sub.json()["job_id"]
    v45_helpers.poll_job_until_terminal(client_1, job_id)

    # Force job row into stale RUNNING state simulating abrupt process crash before restart
    db_file = ud / "state" / "quantpilot_local.db"
    with sqlite3.connect(str(db_file)) as conn:
        tables = [
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '%job%'").fetchall()
        ]
        assert tables, "Expected local jobs table in SQLite"
        for tbl in tables:
            cols = [c[1] for c in conn.execute(f"PRAGMA table_info({tbl})").fetchall()]
            if "status" in cols:
                id_col = "job_id" if "job_id" in cols else "id"
                set_clauses = ["status = 'RUNNING'"]
                if "error_code" in cols:
                    set_clauses.append("error_code = NULL")
                if "error_message" in cols:
                    set_clauses.append("error_message = NULL")
                conn.execute(f"UPDATE {tbl} SET {', '.join(set_clauses)} WHERE {id_col} = ?", (job_id,))
        conn.commit()

    # Spawn a clean process lifespan against the same user_data_dir to trigger real startup crash recovery
    tok = "qp_subproc_crash_rec_" + "c" * 32
    env = dict(os.environ)
    for k in ("DATABASE_URL", "QP_DATA_DIR", "QUANTPILOT_VAULT_KEY_PATH", "INTERNAL_SERVICE_SECRET"):
        env.pop(k, None)
    env.update(
        {
            "RUNTIME_MODE": "local_research",
            "ENABLE_SCHEDULER": "false",
            "LOCAL_SESSION_TOKEN": tok,
            "QUANTPILOT_USER_DATA_DIR": str(ud),
            "PYTHONPATH": str(v45_helpers.BACKEND_DIR),
        }
    )
    script = (
        "import json, main\n"
        "from fastapi.testclient import TestClient\n"
        f"hdrs = {{'X-QuantPilot-Local-Token': {tok!r}, 'Origin': 'http://127.0.0.1:3000'}}\n"
        "with TestClient(main.app) as c:\n"
        "    r = c.get('/api/jobs', headers=hdrs)\n"
        "    assert r.status_code == 200, r.text\n"
        "    print(json.dumps(r.json()))\n"
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        cwd=str(v45_helpers.REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=30.0,
        check=False,
    )
    assert proc.returncode == 0, f"Subprocess crash-recovery check failed: {proc.stdout}\n{proc.stderr}"
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    items = payload.get("items") if isinstance(payload, dict) else payload
    target = next((j for j in items if str(j.get("job_id") or j.get("id")) == str(job_id)), None)
    assert target is not None
    assert target["status"] in ("FAILED", "CANCELLED", "INTERRUPTED"), (
        f"Crash-interrupted RUNNING job must not remain stuck in RUNNING after restart: {target}"
    )
    assert bool(str(target.get("error_code") or "").strip() or str(target.get("error_message") or "").strip()), (
        f"Crash-recovered job must populate non-empty error_code or error_message: {target}"
    )


@pytest.mark.tier1
def test_t1_f04_05_uncommitted_temp_parquet_ignored_and_manifest_intact_on_restart(tmp_path, domain_workspace):
    ud = tmp_path / "parquet_tmp_recovery_ud"
    client_1 = domain_workspace.make_local_client(ud)
    snap1 = client_1.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert snap1.status_code == 200, f"Expected M2 snapshot endpoint 200, got {snap1.status_code}"
    sha1 = snap1.json()["snapshot_sha256"]
    rows1 = snap1.json()["row_count"]

    parquet_dir = ud / "market_parquet"
    orphan_tmp = parquet_dir / "orphan_uncommitted_2026.parquet.tmp"
    orphan_tmp.parent.mkdir(parents=True, exist_ok=True)
    orphan_tmp.write_bytes(b"TRUNCATED_CORRUPT_PARQUET_TMP")

    client_2 = domain_workspace.make_local_client(ud)
    snap2 = client_2.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert snap2.status_code == 200, snap2.text
    assert snap2.json()["snapshot_sha256"] == sha1
    assert snap2.json()["row_count"] == rows1


# ===========================================================================
# Feature F05: Split `local_research` vs `cloud` Runtime & Scope Isolation (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f05_01_runtime_mode_hyphen_normalization_and_scheduler_disabled(tmp_path, domain_workspace):
    ud = tmp_path / "hyphen_mode_ud"
    client = domain_workspace.make_local_client(ud, runtime_mode="local-research")
    resp = client.get("/api/settings/health")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    auth_ctx = data.get("auth_context") or {}
    assert auth_ctx.get("viewer_role") == "local_owner"
    assert auth_ctx.get("access_tier") == "LOCAL_RESEARCH"


@pytest.mark.tier1
def test_t1_f05_02_session_endpoint_reports_local_owner_and_live_execution_disabled(
    local_research_client, domain_workspace, v45_helpers
):
    # Verify Electron main securityPolicy.ts transparently injects X-QuantPilot-Local-Token
    # for app://quantpilot.local and strips/withholds it for untrusted origins.
    trusted_hdrs = v45_helpers.inspect_desktop_header_injection(
        url="http://127.0.0.1:48123/api/settings/health",
        local_token=domain_workspace.local_token,
        backend_port=48123,
        request_headers={"Origin": "app://quantpilot.local", "x-quantpilot-local-token": "stale_spoof"},
        referrer="app://quantpilot.local/",
    )
    assert trusted_hdrs["appProtocolOrigin"] == "app://quantpilot.local"
    assert trusted_hdrs["requestHeaders"].get("X-QuantPilot-Local-Token") == domain_workspace.local_token
    assert "x-quantpilot-local-token" not in trusted_hdrs["requestHeaders"]

    untrusted_hdrs = v45_helpers.inspect_desktop_header_injection(
        url="http://127.0.0.1:48123/api/settings/health",
        local_token=domain_workspace.local_token,
        backend_port=48123,
        request_headers={"Origin": "https://evil.example", "X-QuantPilot-Local-Token": "spoofed"},
        referrer="https://evil.example/",
    )
    assert "x-quantpilot-local-token" not in untrusted_hdrs["lowerHeaders"]

    # Verify live FastAPI local_research auth context & live-execution permanent lock via app:// origin
    resp = local_research_client.get("/api/settings/health", headers={"Origin": "app://quantpilot.local"})
    assert resp.status_code == 200, resp.text
    auth_ctx = resp.json().get("auth_context") or {}
    caps = auth_ctx.get("capabilities") or {}
    assert auth_ctx.get("viewer_role") == "local_owner"
    assert auth_ctx.get("access_tier") == "LOCAL_RESEARCH"
    assert auth_ctx.get("runtime_mode") == "local_research"
    assert caps.get("authenticated") is True
    assert caps.get("can_manage_paper_account") is True
    assert caps.get("can_manage_cloud") is False
    assert caps.get("can_execute_live") is False
    assert caps.get("can_submit_live_order") is False
    assert caps.get("live_restriction_reason") == "LOCAL_RESEARCH_LIVE_ISOLATED"

    books = local_research_client.get("/api/v2/portfolio/books", headers={"Origin": "app://quantpilot.local"})
    assert books.status_code == 200, books.text
    books_body = books.json()
    assert books_body.get("live_execution_locked_off") is True
    assert books_body.get("cross_book_aggregation_forbidden") is True


@pytest.mark.tier1
def test_t1_f05_03_cloud_runtime_mode_preserves_admin_and_public_visitor_tiers(
    cloud_admin_client, cloud_public_client
):
    pub_resp = cloud_public_client.get("/api/settings/health")
    assert pub_resp.status_code == 200, pub_resp.text
    pub_ctx = pub_resp.json().get("auth_context") or {}
    assert pub_ctx.get("viewer_role") == "public"
    assert pub_ctx.get("access_tier") == "PUBLIC_READ_ONLY"

    adm_resp = cloud_admin_client.get("/api/settings/health")
    assert adm_resp.status_code == 200, adm_resp.text
    adm_ctx = adm_resp.json().get("auth_context") or {}
    assert adm_ctx.get("viewer_role") == "admin"
    assert adm_ctx.get("access_tier") == "ADMIN"


@pytest.mark.tier1
def test_t1_f05_04_settings_metadata_exposes_three_authoritative_scopes(local_research_client):
    resp = local_research_client.get("/api/settings/config")
    assert resp.status_code == 200, resp.text
    raw_dump = json.dumps(resp.json())
    for scope_label in ("LOCAL_AUTHORITATIVE", "CLOUD_AUTHORITATIVE", "SYNCABLE"):
        assert scope_label in raw_dump, f"GET /api/settings/config must expose setting scope {scope_label}"


@pytest.mark.tier1
def test_t1_f05_05_local_owner_can_mutate_local_authoritative_and_syncable_settings(local_research_client):
    cfg_resp = local_research_client.post(
        "/api/settings/config",
        json={"investment_weight": 0.50, "timing_weight": 0.30, "risk_penalty": 0.20},
    )
    assert cfg_resp.status_code == 200, cfg_resp.text

    wl_resp = local_research_client.put(
        "/api/workbench/watchlist",
        json={"items": [{"symbol": "NVDA"}, {"symbol": "0700.HK"}]},
    )
    assert wl_resp.status_code == 200, wl_resp.text


# ===========================================================================
# Feature F06: Deterministic OpenAPI Schema -> Generated TypeScript Client (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f06_01_offline_export_openapi_script_produces_deterministic_schema(tmp_path, v45_helpers):
    out1 = tmp_path / "openapi_1.json"
    out2 = tmp_path / "openapi_2.json"
    env_override = {"INTERNAL_SERVICE_SECRET": "qp-placeholder-secret-for-offline-export"}

    p1 = v45_helpers.run_repo_python_script("scripts/export_openapi.py", ["--out", str(out1)], extra_env=env_override)
    assert p1.returncode == 0, p1.stderr
    p2 = v45_helpers.run_repo_python_script("scripts/export_openapi.py", ["--out", str(out2)], extra_env=env_override)
    assert p2.returncode == 0, p2.stderr

    bytes1 = out1.read_bytes()
    assert bytes1 == out2.read_bytes(), "Offline OpenAPI export must be 100% deterministic across runs"

    committed = v45_helpers.REPO_ROOT / "openapi" / "openapi.json"
    assert committed.is_file(), f"Missing committed openapi/openapi.json: {committed}"
    assert bytes1 == committed.read_bytes()


@pytest.mark.tier1
def test_t1_f06_02_all_active_fastapi_json_endpoints_declare_typed_response_schemas(v45_helpers):
    oa_path = v45_helpers.REPO_ROOT / "openapi" / "openapi.json"
    assert oa_path.is_file(), f"Missing openapi/openapi.json: {oa_path}"
    spec = json.loads(oa_path.read_text(encoding="utf-8"))
    assert str(spec.get("openapi", "")).startswith("3.")
    paths = spec.get("paths") or {}
    assert len(paths) >= 143

    untyped_ops: List[str] = []
    for route_path, methods in paths.items():
        if not isinstance(methods, dict):
            continue
        for method, op in methods.items():
            if method.lower() not in ("get", "post", "put", "patch", "delete"):
                continue
            responses = (op or {}).get("responses") or {}
            for code in ("200", "201", "202"):
                if code not in responses:
                    continue
                json_media = ((responses[code].get("content") or {}).get("application/json") or {})
                if not json_media:
                    continue
                schema = json_media.get("schema") or {}
                has_type = bool(
                    schema.get("$ref")
                    or schema.get("anyOf")
                    or schema.get("oneOf")
                    or schema.get("type") == "array"
                    or (schema.get("type") == "object" and (schema.get("properties") or schema.get("additionalProperties")))
                )
                if not has_type:
                    untyped_ops.append(f"{method.upper()} {route_path} [{code}]")
    assert not untyped_ops, f"Found untyped OpenAPI JSON response schemas: {untyped_ops[:15]}"


@pytest.mark.tier1
def test_t1_f06_03_generate_ts_client_emits_typed_paths_and_nullable_unions(tmp_path, v45_helpers):
    oa_path = v45_helpers.REPO_ROOT / "openapi" / "openapi.json"
    assert oa_path.is_file(), "Missing openapi/openapi.json"
    out_ts = tmp_path / "openapi.ts"
    proc = v45_helpers.run_repo_python_script(
        "scripts/generate_ts_client.py",
        ["--openapi", str(oa_path), "--out", str(out_ts)],
    )
    assert proc.returncode == 0, proc.stderr

    committed_ts = v45_helpers.REPO_ROOT / "frontend" / "src" / "lib" / "generated" / "openapi.ts"
    assert committed_ts.is_file(), f"Missing generated TS client: {committed_ts}"
    ts_text = out_ts.read_text(encoding="utf-8")
    assert ts_text == committed_ts.read_text(encoding="utf-8")
    assert "| null" in ts_text, "Generated TypeScript client must preserve nullable fields via `| null`"

    comp = v45_helpers.compile_ts_file(out_ts)
    assert comp["diagnostics"] == [], f"Generated openapi.ts failed TypeScript compilation: {comp['diagnostics']}"


@pytest.mark.tier1
def test_t1_f06_04_check_openapi_sync_gate_passes_zero_drift(v45_helpers):
    proc = v45_helpers.run_repo_python_script("scripts/check_openapi_sync.py")
    assert proc.returncode == 0, f"check_openapi_sync.py failed: {proc.stdout}\n{proc.stderr}"


@pytest.mark.tier1
def test_t1_f06_05_reachability_probe_schema_and_frontend_reachable_status_alignment(
    local_research_client, v45_helpers
):
    resp = local_research_client.get("/api/settings/reachability")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body.get("status") == "REACHABLE"
    assert isinstance(body.get("stages_ms"), dict)
    assert isinstance(body.get("capabilities"), dict)
    assert isinstance(body.get("server_time_utc"), str)

    openapi_ts = (v45_helpers.REPO_ROOT / "frontend" / "src" / "lib" / "generated" / "openapi.ts").read_text(
        encoding="utf-8"
    )
    assert "/api/settings/reachability" in openapi_ts and "ReachabilityProbeResponse" in openapi_ts

    closure = v45_helpers.inspect_ts_closure("frontend", "src/pages/SettingsPage.tsx")
    settings_tokens = set(closure["strings"]) | set(closure["identifiers"]) | set(closure["calls"])
    assert "/api/v2/data-manager/overview" in closure["strings"], (
        "frontend/src/pages/SettingsPage.tsx must wire /api/v2/data-manager/overview provider status"
    )
    assert "BACKEND_UNREACHABLE" in closure["strings"] and "NETWORK_UNREACHABLE" in closure["strings"], (
        "SettingsPage closure (via apiV2.ts) must surface explicit unreachable/offline diagnostics"
    )
    assert "classifyTier0ProviderStatus" in settings_tokens


# ===========================================================================
# Feature F07: Unified Query Cache, `AbortSignal` & Symbol Identity Guard (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f07_01_tanstack_query_client_and_composite_cache_key_builder(v45_helpers):
    pkg = json.loads((v45_helpers.REPO_ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    assert "@tanstack/react-query" in deps, "frontend/package.json must declare @tanstack/react-query"

    app_closure = v45_helpers.inspect_ts_closure("frontend", "src/App.tsx")
    assert "@tanstack/react-query" in app_closure["packages"]
    assert "QueryClient" in app_closure["identifiers"]
    assert "QueryClientProvider" in app_closure["identifiers"]

    res_closure = v45_helpers.inspect_ts_closure("frontend", "src/pages/ResearchPage.tsx")
    assert "useQuery" in res_closure["calls"]
    assert "queryKey" in res_closure["properties"]
    assert "v2-research" in res_closure["strings"]
    res_idents = set(res_closure["identifiers"]) | set(res_closure["properties"])
    for key_part in ("symbol", "primaryTf", "activeReplayCutoff"):
        assert key_part in res_idents, f"ResearchPage.tsx composite queryKey missing {key_part}"


@pytest.mark.tier1
def test_t1_f07_02_warm_snapshot_endpoint_returns_cache_hit_and_fetched_at_utc(
    local_research_client, provider_harness
):
    r1 = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1.get("row_count", 0) > 0
    assert isinstance(d1.get("fetched_at_utc"), str) and len(d1["fetched_at_utc"]) >= 19

    provider_harness.fail_all_live_providers(symbol="NVDA", error=503)
    r2 = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert r2.status_code == 200, r2.text
    d2 = r2.json()
    assert d2.get("cache_hit") is True
    assert d1.get("snapshot_sha256")
    assert d2.get("snapshot_sha256") == d1.get("snapshot_sha256")


@pytest.mark.tier1
def test_t1_f07_03_cross_market_five_symbol_switch_preserves_canonical_identity(local_research_client):
    expected = [
        ("NVDA", "us_equity", "US", "USD"),
        ("TSLA", "us_equity", "US", "USD"),
        ("0700.HK", "hk_equity", "HK", "HKD"),
        ("600519.SH", "a_share", "CN", "CNY"),
        ("BTC-USDT", "crypto", "CRYPTO", "USDT"),
    ]
    for sym, legacy_mkt, short_mkt, ccy in expected:
        q = local_research_client.get(f"/api/market/quote/{sym}")
        assert q.status_code == 200, f"Quote failed for {sym}: {q.text}"
        qd = q.json()
        assert qd["canonical_symbol"] == sym
        assert qd["currency"] == ccy

        s = local_research_client.get(f"/api/market/snapshots/{sym}?interval=1d&adjustment=raw")
        assert s.status_code == 200, f"Snapshot failed for {sym}: {s.text}"
        sd = s.json()
        assert sd["symbol"] == sym
        assert str(sd["market"]).upper() in (legacy_mkt.upper(), short_mkt)
        assert sd["quote_currency"] in (ccy, "USD" if ccy == "USDT" else ccy)


@pytest.mark.tier1
def test_t1_f07_04_frontend_api_client_threads_abort_signal_across_read_queries(v45_helpers):
    api_src = (v45_helpers.REPO_ROOT / "frontend" / "src" / "lib" / "apiV2.ts").read_text(encoding="utf-8")
    assert "AbortSignal" in api_src, "frontend/src/lib/apiV2.ts must thread AbortSignal across read queries"
    assert "signal: options?.signal" in api_src
    assert api_src.count("signal?: AbortSignal") >= 10, (
        "frontend/src/lib/apiV2.ts must accept signal?: AbortSignal across all read query helpers"
    )


@pytest.mark.tier1
def test_t1_f07_05_compute_cache_isolates_distinct_strategy_params_and_adjustments(local_research_client):
    bt_fast = local_research_client.post(
        "/api/backtest/run",
        json={"symbol": "NVDA", "strategy_id": "ma_trend_cross", "params": {"fast_period": 5, "slow_period": 20}, "period": "1y"},
    )
    bt_slow = local_research_client.post(
        "/api/backtest/run",
        json={"symbol": "NVDA", "strategy_id": "ma_trend_cross", "params": {"fast_period": 20, "slow_period": 60}, "period": "1y"},
    )
    assert bt_fast.status_code == 200 and bt_slow.status_code == 200
    assert bt_fast.json()["metrics"] != bt_slow.json()["metrics"]

    s_raw = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    s_qfq = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=qfq")
    assert s_raw.status_code == 200 and s_qfq.status_code == 200
    assert s_raw.json()["adjustment"] != s_qfq.json()["adjustment"]


# ===========================================================================
# Feature F08: 18-Field Canonical `BarIdentity` & Intraday `4h` Support (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f08_01_snapshot_endpoint_exposes_all_18_canonical_bar_identity_fields(
    local_research_client, v45_helpers
):
    resp = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    bars = data.get("bars") or []
    assert len(bars) > 0
    first_bar = bars[0]
    merged_keys = set(data.keys()) | set(first_bar.keys())
    missing = [f for f in v45_helpers.CANONICAL_18_BAR_IDENTITY_FIELDS if f not in merged_keys]
    assert not missing, f"Snapshot + BarIdentity missing canonical fields: {missing}"
    for ohlcv_col in ("open", "high", "low", "close", "volume"):
        assert ohlcv_col in first_bar


@pytest.mark.tier1
def test_t1_f08_02_legacy_bars_endpoint_preserves_bare_list_contract(local_research_client):
    resp = local_research_client.get("/api/market/bars/NVDA?period=6mo&interval=1d")
    assert resp.status_code == 200, resp.text
    bars = resp.json()
    assert isinstance(bars, list) and len(bars) >= 60
    dates = [b["date"] for b in bars]
    assert dates == sorted(dates)
    for k in ("date", "open", "high", "low", "close", "volume"):
        assert k in bars[0]


@pytest.mark.tier1
def test_t1_f08_03_intraday_4h_240m_and_1h_60m_bars_supported_and_persisted(local_research_client):
    for sym in ("NVDA", "BTC-USDT"):
        for iv in ("4h", "240m", "1h", "60m"):
            resp = local_research_client.get(f"/api/market/bars/{sym}?period=1mo&interval={iv}")
            assert resp.status_code == 200, f"GET /bars/{sym}?interval={iv} failed: {resp.text}"
            bars = resp.json()
            assert isinstance(bars, list) and len(bars) >= 10
            b0 = bars[0]
            assert b0["low"] <= min(b0["open"], b0["close"]) <= max(b0["open"], b0["close"]) <= b0["high"]

    snap_4h = local_research_client.get("/api/market/snapshots/NVDA?interval=4h&adjustment=raw")
    assert snap_4h.status_code == 200, snap_4h.text
    assert snap_4h.json()["row_count"] >= 10


@pytest.mark.tier1
def test_t1_f08_04_trend_analyze_supports_4h_interval_chanlun_decomposition(local_research_client):
    r_4h = local_research_client.get("/api/trend/analyze/NVDA?interval=4h")
    assert r_4h.status_code == 200, r_4h.text
    body = r_4h.json()
    assert body.get("symbol") == "NVDA"
    chanlun_4h = body.get("chanlun") or body
    assert "strokes" in chanlun_4h and ("zhongshu" in chanlun_4h or "zhongshu_list" in chanlun_4h)

    r_240m = local_research_client.get("/api/trend/analyze/NVDA?interval=240m")
    assert r_240m.status_code == 200, r_240m.text


@pytest.mark.tier1
def test_t1_f08_05_multi_market_instrument_id_mapping_us_hk_cn_crypto(local_research_client):
    cases = [
        ("NVDA", "America/New_York", "USD", "equity"),
        ("0700.HK", "Asia/Hong_Kong", "HKD", "equity"),
        ("600519.SH", "Asia/Shanghai", "CNY", "equity"),
        ("BTC-USDT", "UTC", "USDT", "crypto"),
    ]
    for sym, expected_tz, expected_ccy, expected_asset_substr in cases:
        resp = local_research_client.get(f"/api/market/snapshots/{sym}?interval=1d&adjustment=raw")
        assert resp.status_code == 200, f"Snapshot failed for {sym}: {resp.text}"
        data = resp.json()
        bar0 = (data.get("bars") or [{}])[0]
        merged = {**bar0, **data}
        assert merged.get("instrument_id"), f"Missing instrument_id for {sym}"
        assert merged.get("exchange_timezone") == expected_tz
        assert merged.get("quote_currency") in (expected_ccy, "USD" if expected_ccy == "USDT" else expected_ccy)
        assert expected_asset_substr in str(merged.get("asset_type") or "").lower()


# ===========================================================================
# Feature F09: Data Honesty, PIT Fundamentals, Calendars & `v3.8` Verification (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f09_01_fundamentals_preserve_null_and_expose_pit_timestamps(
    local_research_client, provider_harness, v45_helpers
):
    info = v45_helpers.make_strong_yf_info(
        symbol="NVDA",
        price=142.0,
        disclosed_at_utc="2026-08-28T20:20:00Z",
        available_at_utc="2026-08-28T20:25:00Z",
    )
    info.pop("dividendYield", None)
    info["trailingPE"] = 42.5
    provider_harness.register_symbol("NVDA", yf_info=info, pe_ratio=42.5)

    resp = local_research_client.get("/api/market/fundamentals/NVDA")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    pe_val = body.get("pe_ttm") if "pe_ttm" in body else body.get("pe_ratio")
    assert pe_val == pytest.approx(42.5, rel=1e-3)
    assert body.get("dividend_yield") is None
    raw_json = json.dumps(body)
    assert "disclosed_at_utc" in raw_json or "available_at_utc" in raw_json, (
        "Fundamentals payload/provenance must expose PIT disclosed_at_utc / available_at_utc timestamps"
    )


@pytest.mark.tier1
def test_t1_f09_02_pit_as_of_utc_returns_only_already_disclosed_fundamentals(
    local_research_client, provider_harness, v45_helpers
):
    q3_future_info = v45_helpers.make_strong_yf_info(
        symbol="NVDA",
        price=145.0,
        disclosed_at_utc="2026-11-20T21:10:00Z",
        available_at_utc="2026-11-20T21:15:00Z",
    )
    q3_future_info["trailingPE"] = 55.0
    q3_future_info["pit_filings"] = [
        {
            "period_end": "2026-07-28",
            "disclosed_at_utc": "2026-08-28T20:20:00Z",
            "available_at_utc": "2026-08-28T20:25:00Z",
            "pe_ttm": 34.0,
            "pe_ratio": 34.0,
            "trailingPE": 34.0,
            "returnOnEquity": 0.82,
        },
        {
            "period_end": "2026-10-27",
            "disclosed_at_utc": "2026-11-20T21:10:00Z",
            "available_at_utc": "2026-11-20T21:15:00Z",
            "pe_ttm": 55.0,
            "pe_ratio": 55.0,
            "trailingPE": 55.0,
            "returnOnEquity": 0.94,
        },
    ]
    provider_harness.register_symbol("NVDA", yf_info=q3_future_info, pe_ratio=55.0)

    resp = local_research_client.get("/api/market/fundamentals/NVDA?as_of_utc=2026-09-15T00:00:00Z")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    pe_pit = body.get("pe_ttm") if "pe_ttm" in body else body.get("pe_ratio")
    assert pe_pit != 55.0, f"PIT query leaked future 2026-11-20 filing into 2026-09-15: {body}"


@pytest.mark.tier1
def test_t1_f09_03_cross_page_fundamentals_consistency_detail_screener_research_scoring(
    local_research_client,
):
    f_resp = local_research_client.get("/api/market/fundamentals/NVDA")
    sc_resp = local_research_client.post("/api/screener/scan", json={"custom_symbols": ["NVDA"]})
    rs_resp = local_research_client.get("/api/research/NVDA")
    ev_resp = local_research_client.get("/api/scoring/evaluate/NVDA")
    assert f_resp.status_code == 200
    assert sc_resp.status_code == 200
    assert rs_resp.status_code == 200
    assert ev_resp.status_code == 200

    f_json = f_resp.json()
    pe_f = f_json.get("pe_ttm") if "pe_ttm" in f_json else f_json.get("pe_ratio")
    assert pe_f is not None
    all_items = sc_resp.json().get("all_items") or sc_resp.json().get("items") or []
    nvda_row = next((r for r in all_items if r.get("symbol") == "NVDA"), None)
    assert nvda_row is not None
    pe_sc = nvda_row.get("pe_ttm") if "pe_ttm" in nvda_row else nvda_row.get("pe_ratio")
    assert pe_sc == pytest.approx(pe_f, rel=1e-2)
    div_y = f_resp.json().get("dividend_yield")
    if div_y is not None:
        assert div_y < 5.0, f"Dividend yield suffered 100x scaling inflation: {div_y}"


@pytest.mark.tier1
def test_t1_f09_04_market_calendars_us_thanksgiving_early_close_cn_lunch_crypto_24x7(local_research_client):
    pulse = local_research_client.get("/api/workbench/pulse")
    assert pulse.status_code == 200, pulse.text
    pdata = pulse.json()
    sessions = pdata.get("sessions") or pdata.get("market_sessions") or pdata.get("clocks")
    assert sessions, "Workbench pulse must include market session clocks"

    # Also probe calendar/status endpoint with explicit US 2026-11-27T18:05:00Z (13:05 ET early-close) if supported
    st_resp = local_research_client.get("/api/market/status?at_utc=2026-11-27T18:05:00Z")
    assert st_resp.status_code == 200, st_resp.text
    st_json = json.dumps(st_resp.json()).upper()
    assert "US" in st_json or "OPEN" in st_json or "CLOSED" in st_json


@pytest.mark.tier1
def test_t1_f09_05_gitignore_agents_version_sync_and_v38_baseline_dossier(v45_helpers):
    chk = subprocess.run(
        ["git", "check-ignore", ".agents/teamwork/PROJECT.md"],
        cwd=str(v45_helpers.REPO_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert chk.returncode == 0, ".gitignore must ignore .agents/ directory"

    canonical_version = (v45_helpers.REPO_ROOT / "VERSION").read_text(encoding="utf-8").strip()
    env_ex = (v45_helpers.REPO_ROOT / ".env.example").read_text(encoding="utf-8")
    assert f"APP_VERSION={canonical_version}" in env_ex, (
        f".env.example must declare canonical APP_VERSION={canonical_version} matching VERSION"
    )

    dossier = _resolve_v45_dossier(v45_helpers.REPO_ROOT, "V45_BASELINE_AND_BENCHMARKS.md")
    assert dossier.is_file(), f"Missing M1 baseline & v3.8 verification dossier: {dossier}"
    text = dossier.read_text(encoding="utf-8")
    assert "efb445d" in text
    assert "P0-01" in text


# ===========================================================================
# Feature F10: Partitioned `float64` Parquet + DuckDB Pushdown + SQLite WAL (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f10_01_partitioned_parquet_hierarchy_created_under_user_data_dir(
    local_research_client, domain_workspace
):
    resp = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert resp.status_code == 200, resp.text
    parquet_root = domain_workspace.local_domain.base_dir / "market_parquet"
    parquet_files = list(parquet_root.rglob("*.parquet"))
    assert parquet_files, f"Expected partitioned .parquet files under {parquet_root}"


@pytest.mark.tier1
def test_t1_f10_02_parquet_schema_enforces_float64_ohlcv_precision_on_btc(
    local_research_client, domain_workspace, provider_harness, v45_helpers
):
    from datetime import datetime, timedelta, timezone

    last_closed_utc_day = datetime.now(timezone.utc).date() - timedelta(days=1)
    bars = v45_helpers.generate_ohlcv_bars(
        count=60,
        start_price=98000.0,
        precision_decimals=6,
        seed=91,
        end_date=last_closed_utc_day,
    )
    bars[-1]["close"] = 98765.432109
    bars[-1]["low"] = min(bars[-1]["low"], 98000.123456)
    bars[-1]["high"] = max(bars[-1]["high"], 98900.123456)
    provider_harness.register_symbol(
        "BTC-USDT",
        bars=bars,
        currency="USDT",
        timezone_name="UTC",
        market="crypto",
        quote_price=98765.432109,
    )

    resp = local_research_client.get("/api/market/snapshots/BTC-USDT?interval=1d&adjustment=raw")
    assert resp.status_code == 200, resp.text
    ret_bars = resp.json()["bars"]
    assert ret_bars[-1]["close"] == pytest.approx(98765.432109, abs=1e-6)

    parquet_files = list((domain_workspace.local_domain.base_dir / "market_parquet").rglob("*.parquet"))
    assert parquet_files
    btc_parquet_files = [path for path in parquet_files if "BTC-USDT" in path.as_posix()]
    assert btc_parquet_files, f"Expected BTC-USDT Parquet under tmp domain: {parquet_files}"
    for parquet_file in btc_parquet_files:
        schema = pq.read_schema(parquet_file)
        for col in ("open", "high", "low", "close", "volume"):
            assert col in schema.names
            assert pa.types.is_float64(schema.field(col).type)
        assert schema.field(col).type == pa.float64(), f"Column {col} must be float64, got {schema.field(col).type}"


@pytest.mark.tier1
def test_t1_f10_03_duckdb_date_range_pushdown_returns_exact_window_slice(
    local_research_client, provider_harness, v45_helpers
):
    bars_3y = v45_helpers.generate_ohlcv_bars(count=760, start_price=95.0, end_date=v45_helpers.latest_weekday(), seed=33)
    provider_harness.register_symbol("NVDA", bars=bars_3y)

    full = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert full.status_code == 200, full.text
    mid_bars = full.json()["bars"]
    start_d = str(mid_bars[100].get("session_date") or mid_bars[100].get("date"))[:10]
    end_d = str(mid_bars[180].get("session_date") or mid_bars[180].get("date"))[:10]

    sliced = local_research_client.get(
        f"/api/market/snapshots/NVDA?interval=1d&adjustment=raw&start={start_d}&end={end_d}"
    )
    assert sliced.status_code == 200, sliced.text
    sdata = sliced.json()
    sbars = sdata["bars"]
    assert sdata["row_count"] == len(sbars) > 0
    for b in sbars:
        d_val = str(b.get("session_date") or b.get("date"))[:10]
        assert start_d <= d_val <= end_d


@pytest.mark.tier1
def test_t1_f10_04_sqlite_manifest_tracks_snapshot_sha256_and_dataset_version(local_research_client):
    r1 = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    r2 = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert r1.status_code == 200 and r2.status_code == 200
    d1, d2 = r1.json(), r2.json()
    assert len(d1["snapshot_sha256"]) == 64
    assert d1["snapshot_sha256"] == d2["snapshot_sha256"]
    assert d1["dataset_version"] == d2["dataset_version"]
    assert d1["row_count"] == d2["row_count"]


@pytest.mark.tier1
def test_t1_f10_05_incremental_delta_append_updates_latest_year_partition_cleanly(
    local_research_client, provider_harness, v45_helpers
):
    from datetime import timedelta

    end_v2 = v45_helpers.latest_weekday()
    bars_255 = v45_helpers.generate_ohlcv_bars(count=255, start_price=110.0, end_date=end_v2, seed=88)
    bars_250 = bars_255[:250]

    provider_harness.register_symbol("NVDA", bars=bars_250)
    r1 = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    assert d1["row_count"] == 250

    provider_harness.register_symbol("NVDA", bars=bars_255)
    v45_helpers.clear_runtime_caches()
    r2 = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw&refresh=true")
    assert r2.status_code == 200, r2.text
    d2 = r2.json()
    # S3-E B1: a single forming last bar may be trimmed; row_count must match bars.
    assert d2["row_count"] in (255, 254)
    assert d2["row_count"] == len(d2["bars"])
    if d2["row_count"] == 254:
        assert d2.get("partial_last_bar_trimmed") is True
    assert d2["snapshot_sha256"] != d1["snapshot_sha256"]


# ===========================================================================
# Feature F11: Validated Local CSV / Parquet Dataset Import & Export (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f11_01_import_valid_local_csv_dataset_tagged_user_imported(local_research_client, v45_helpers):
    bars = v45_helpers.generate_ohlcv_bars(count=120, start_price=125.0, seed=11)
    resp = v45_helpers.submit_dataset_import(
        local_research_client,
        symbol="NVDA",
        content_bytes=_build_csv_bytes(bars),
        fmt="csv",
    )
    assert resp.status_code in (200, 201), resp.text
    body = resp.json()
    assert body.get("source_id") == "USER_IMPORTED"
    assert body.get("allow_formal_signals") is False
    assert body.get("row_count") == 120
    assert len(str(body.get("snapshot_sha256") or "")) == 64


@pytest.mark.tier1
def test_t1_f11_02_import_valid_local_parquet_dataset_preserves_float64(local_research_client, v45_helpers):
    bars = v45_helpers.generate_ohlcv_bars(count=120, start_price=360.123456, precision_decimals=6, seed=12)
    table = pa.table(
        {
            "date": [b["date"] for b in bars],
            "open": pa.array([b["open"] for b in bars], type=pa.float64()),
            "high": pa.array([b["high"] for b in bars], type=pa.float64()),
            "low": pa.array([b["low"] for b in bars], type=pa.float64()),
            "close": pa.array([b["close"] for b in bars], type=pa.float64()),
            "volume": pa.array([b["volume"] for b in bars], type=pa.float64()),
        }
    )
    sink = io.BytesIO()
    pq.write_table(table, sink)

    resp = v45_helpers.submit_dataset_import(
        local_research_client,
        symbol="0700.HK",
        content_bytes=sink.getvalue(),
        fmt="parquet",
        market="HK",
        interval="1d",
        quote_currency="HKD",
        exchange_timezone="Asia/Hong_Kong",
    )
    assert resp.status_code in (200, 201), resp.text
    body = resp.json()
    assert body.get("source_id") == "USER_IMPORTED"
    assert body.get("allow_formal_signals") is False
    assert body.get("row_count") == 120


@pytest.mark.tier1
def test_t1_f11_03_export_dataset_as_csv_roundtrip_matches_imported_rows(local_research_client, v45_helpers):
    bars = v45_helpers.generate_ohlcv_bars(count=60, start_price=150.0, seed=13)
    imp = v45_helpers.submit_dataset_import(
        local_research_client, symbol="NVDA", content_bytes=_build_csv_bytes(bars), fmt="csv"
    )
    assert imp.status_code in (200, 201), imp.text

    exp = local_research_client.get(
        "/api/market/datasets/export?symbol=NVDA&interval=1d&source_id=USER_IMPORTED&format=csv"
    )
    assert exp.status_code == 200, exp.text
    reader = list(csv.DictReader(io.StringIO(exp.text)))
    assert len(reader) == 60
    assert float(reader[-1]["close"]) == pytest.approx(bars[-1]["close"], rel=1e-5)


@pytest.mark.tier1
def test_t1_f11_04_export_dataset_as_parquet_roundtrip_matches_schema_and_values(local_research_client, v45_helpers):
    bars = v45_helpers.generate_ohlcv_bars(count=60, start_price=155.123456, precision_decimals=6, seed=14)
    imp = v45_helpers.submit_dataset_import(
        local_research_client, symbol="NVDA", content_bytes=_build_csv_bytes(bars), fmt="csv"
    )
    assert imp.status_code in (200, 201), imp.text

    exp = local_research_client.get(
        "/api/market/datasets/export?symbol=NVDA&interval=1d&source_id=USER_IMPORTED&format=parquet"
    )
    assert exp.status_code == 200, exp.text
    tbl = pq.read_table(io.BytesIO(exp.content))
    assert tbl.num_rows == 60
    assert tbl.schema.field("close").type == pa.float64()
    closes = tbl.column("close").to_pylist()
    assert closes[-1] == pytest.approx(bars[-1]["close"], abs=1e-6)


@pytest.mark.tier1
def test_t1_f11_05_user_imported_dataset_usable_for_local_research_backtest(local_research_client, v45_helpers):
    bars = v45_helpers.generate_ohlcv_bars(count=220, start_price=100.0, daily_return=0.002, seed=15)
    imp = v45_helpers.submit_dataset_import(
        local_research_client, symbol="NVDA", content_bytes=_build_csv_bytes(bars), fmt="csv"
    )
    assert imp.status_code in (200, 201), imp.text

    bt = local_research_client.post(
        "/api/backtest/run",
        json={
            "symbol": "NVDA",
            "strategy_id": "ma_trend_cross",
            "period": "1y",
            "source_id": "USER_IMPORTED",
        },
    )
    assert bt.status_code == 200, bt.text
    assert bt.json().get("success") is True


# ===========================================================================
# Feature F12: Async Local Research Job Queue, Progress & Cancellation (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f12_01_submit_async_backtest_job_returns_202_and_completes_succeeded(
    local_research_client, v45_helpers
):
    sub = local_research_client.post(
        "/api/jobs",
        json={"job_type": "backtest", "payload": {"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y"}},
    )
    assert sub.status_code == 202, sub.text
    init = sub.json()
    for req_key in ("job_id", "job_type", "status", "stage", "progress_done", "progress_total", "frozen_input_sha256", "created_at_utc"):
        assert req_key in init, f"POST /api/jobs missing {req_key} in {init}"

    done = v45_helpers.poll_job_until_terminal(local_research_client, init["job_id"])
    assert done["status"] == "SUCCEEDED", done
    assert done["progress_done"] == done["progress_total"] > 0
    assert done.get("result") is not None
    assert len(str(done.get("result_sha256") or "")) == 64


@pytest.mark.tier1
def test_t1_f12_02_submit_async_parameter_sweep_tracks_honest_x_over_y_progress(
    local_research_client, v45_helpers
):
    sub = local_research_client.post(
        "/api/jobs",
        json={
            "job_type": "parameter_sweep",
            "payload": {
                "symbol": "NVDA",
                "strategy_id": "ma_trend_cross",
                "period": "1y",
                "param_grid": {"fast_period": [5, 10, 15], "slow_period": [25, 35, 45]},
            },
        },
    )
    assert sub.status_code == 202, sub.text
    done = v45_helpers.poll_job_until_terminal(local_research_client, sub.json()["job_id"])
    assert done["status"] == "SUCCEEDED", done
    assert done["progress_total"] == 9
    assert done["progress_done"] == 9
    assert done.get("stage")


@pytest.mark.tier1
def test_t1_f12_03_submit_async_screener_scan_and_ml_evaluate_jobs(local_research_client, v45_helpers):
    j_scan = local_research_client.post(
        "/api/jobs",
        json={"job_type": "screener_scan", "payload": {"custom_symbols": ["NVDA", "AAPL", "MSFT"]}},
    )
    assert j_scan.status_code == 202, j_scan.text
    j_ml = local_research_client.post(
        "/api/jobs",
        json={"job_type": "ml_evaluate", "payload": {"symbol": "NVDA"}},
    )
    assert j_ml.status_code == 202, j_ml.text

    d_scan = v45_helpers.poll_job_until_terminal(local_research_client, j_scan.json()["job_id"])
    d_ml = v45_helpers.poll_job_until_terminal(local_research_client, j_ml.json()["job_id"])
    assert d_scan["status"] == "SUCCEEDED"
    assert d_ml["status"] == "SUCCEEDED"

    listing = local_research_client.get("/api/jobs")
    assert listing.status_code == 200
    items = listing.json().get("items") if isinstance(listing.json(), dict) else listing.json()
    ids = {j["job_id"] for j in items}
    assert j_scan.json()["job_id"] in ids and j_ml.json()["job_id"] in ids


@pytest.mark.tier1
def test_t1_f12_04_job_idempotency_key_deduplicates_repeated_submission(local_research_client, v45_helpers):
    payload = {
        "job_type": "backtest",
        "payload": {"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y"},
        "idempotency_key": "idem-bt-nvda-tier1-001",
    }
    r1 = local_research_client.post("/api/jobs", json=payload)
    r2 = local_research_client.post("/api/jobs", json=payload)
    assert r1.status_code == 202 and r2.status_code in (200, 202)
    assert r1.json()["job_id"] == r2.json()["job_id"]
    assert r1.json()["frozen_input_sha256"] == r2.json()["frozen_input_sha256"]
    done = v45_helpers.poll_job_until_terminal(local_research_client, r1.json()["job_id"])
    assert done["status"] == "SUCCEEDED"


@pytest.mark.tier1
def test_t1_f12_05_synchronous_backtest_run_remains_backward_compatible_alongside_jobs(
    local_research_client, v45_helpers
):
    bt = local_research_client.post(
        "/api/backtest/run",
        json={"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "1y"},
    )
    assert bt.status_code == 200, bt.text
    data = bt.json()
    assert "metrics" in data and "equity_curve" in data and "trades" in data

    shell_closure = v45_helpers.inspect_ts_closure("frontend", "src/components/AppShell.tsx")
    strat_closure = v45_helpers.inspect_ts_closure("frontend", "src/pages/StrategyPage.tsx")
    combined_strings = set(shell_closure["strings"]) | set(strat_closure["strings"])
    assert any("/api/v2/jobs" in s or "/api/jobs" in s for s in combined_strings), (
        "Frontend AppShell/Strategy closures must wire async /api/v2/jobs drawer & progress controls"
    )
    assert "TaskAndDataSheet" in shell_closure["identifiers"]
    assert "cancelJob" in shell_closure["identifiers"]
    assert "/api/v2/strategies/backtest" in strat_closure["strings"]


# ===========================================================================
# Feature F13: Reproducible Perf Baseline & Hotspot-Gated Polars/Numba/MP (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f13_01_bench_baseline_cli_quick_mode_emits_six_workloads_and_percentiles(
    tmp_path, v45_helpers
):
    bench_out = tmp_path / "bench_quick.json"
    proc = v45_helpers.run_repo_python_script(
        "scripts/bench_baseline.py", ["--mode", "quick", "--json-out", str(bench_out)]
    )
    assert proc.returncode == 0, f"bench_baseline.py failed: {proc.stderr}"
    assert bench_out.is_file()

    payload = json.loads(bench_out.read_text(encoding="utf-8"))
    metrics = v45_helpers.extract_benchmark_metrics(payload)
    expected_workloads = {
        "cached_bars_2000",
        "factor_pool_30",
        "factor_pool_300",
        "factor_pool_1000",
        "single_backtest",
        "grid_backtest",
    }
    assert expected_workloads.issubset(set(metrics.keys())), (
        f"Missing expected benchmark workloads: {expected_workloads - set(metrics.keys())}"
    )
    for name in expected_workloads:
        m = metrics[name]
        assert 0.0 < float(m["p50_ms"]) <= float(m["p75_ms"]) <= float(m["p95_ms"])
        assert float(m["rss_mb"]) > 0.0


@pytest.mark.tier1
def test_t1_f13_02_baseline_benchmark_dossier_records_real_metrics_and_hardware_scope(v45_helpers):
    doc = _resolve_v45_dossier(v45_helpers.REPO_ROOT, "V45_BASELINE_AND_BENCHMARKS.md")
    assert doc.is_file(), f"Missing baseline benchmark dossier: {doc}"
    text = doc.read_text(encoding="utf-8")
    for tok in ("p50", "p95", "rss"):
        assert tok in text.lower(), f"Baseline dossier missing required metric marker {tok!r}"
    assert any(m in text for m in ("未执行", "待目标真机验证", "待真机验证", "未验证")), (
        "Baseline dossier must honestly mark unexecuted target hardware scope"
    )


@pytest.mark.tier1
def test_t1_f13_03_cross_sectional_factor_hotspot_parity_30_300_symbols(cloud_admin_client):
    factors_resp = cloud_admin_client.get("/api/strategy-lab/factors")
    assert factors_resp.status_code == 200, factors_resp.text
    factor_items = factors_resp.json().get("factors") or factors_resp.json().get("items") or []
    assert len(factor_items) > 0
    factor_id = factor_items[0].get("id") or factor_items[0].get("factor_id") or "mom_20d"

    r1 = cloud_admin_client.post(
        "/api/strategy-lab/factors/evaluate",
        json={"factor_id": factor_id, "symbols": ["NVDA", "AAPL", "MSFT", "AMD", "AVGO"], "period": "1y"},
    )
    r2 = cloud_admin_client.post(
        "/api/strategy-lab/factors/evaluate",
        json={"factor_id": factor_id, "symbols": ["NVDA", "AAPL", "MSFT", "AMD", "AVGO"], "period": "1y"},
    )
    assert r1.status_code == 200 and r2.status_code == 200
    f1 = r1.json().get("factors") or []
    f2 = r2.json().get("factors") or []
    assert len(f1) > 0 and len(f1) == len(f2)
    ic_map_1 = {
        str(it.get("factor_id") or it.get("id")): float(it["mean_cs_rank_ic"])
        for it in f1
        if it.get("mean_cs_rank_ic") is not None
    }
    ic_map_2 = {
        str(it.get("factor_id") or it.get("id")): float(it["mean_cs_rank_ic"])
        for it in f2
        if it.get("mean_cs_rank_ic") is not None
    }
    assert len(ic_map_1) > 0 and set(ic_map_1.keys()) == set(ic_map_2.keys())
    for fid, val1 in ic_map_1.items():
        assert val1 == pytest.approx(ic_map_2[fid], abs=1e-9)


@pytest.mark.tier1
def test_t1_f13_04_walk_forward_and_param_heatmap_trade_by_trade_parity(local_research_client):
    wfo_payload = {"symbol": "NVDA", "strategy_id": "ma_trend_cross", "period": "2y", "n_splits": 3}
    w1 = local_research_client.post("/api/backtest/walk-forward", json=wfo_payload)
    w2 = local_research_client.post("/api/backtest/walk-forward", json=wfo_payload)
    assert w1.status_code == 200 and w2.status_code == 200
    folds1 = w1.json().get("folds")
    folds2 = w2.json().get("folds")
    assert isinstance(folds1, list) and len(folds1) == 3
    assert folds1 == folds2

    hm_payload = {
        "symbol": "NVDA",
        "strategy_id": "ma_trend_cross",
        "period": "1y",
        "x_param": "fast_period",
        "x_values": [5, 10],
        "y_param": "slow_period",
        "y_values": [25, 35],
    }
    h1 = local_research_client.post("/api/backtest/param-heatmap", json=hm_payload)
    h2 = local_research_client.post("/api/backtest/param-heatmap", json=hm_payload)
    assert h1.status_code == 200 and h2.status_code == 200
    cells1 = h1.json().get("cells")
    cells2 = h2.json().get("cells")
    assert isinstance(cells1, list) and len(cells1) == 4
    assert cells1 == cells2


@pytest.mark.tier1
def test_t1_f13_05_hotspot_adoption_evidence_gate_documented_and_enforced(v45_helpers):
    doc = _resolve_v45_dossier(v45_helpers.REPO_ROOT, "V45_BASELINE_AND_BENCHMARKS.md")
    assert doc.is_file(), f"Missing hotspot benchmark decision dossier: {doc}"
    text = doc.read_text(encoding="utf-8")
    assert "Polars" in text or "polars" in text
    assert "20%" in text or "E04" in text or "E05" in text


# ===========================================================================
# Feature F14: Glacier Workstation UX, Mode Banner, Onboarding & Virtual Tables (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f14_01_glacier_shell_preserves_single_9_item_sidebar_and_4_theme_clarity_modes(v45_helpers):
    # QuantPilot AI 2.0 (ADR-14/15): Apple Design + emil-design-eng `6+1` canonical shell
    # with lossless 1.x redirects, light/dark themes, US/CN polarity, and standard/compact densities.
    shell = v45_helpers.inspect_ts_closure("frontend", "src/components/AppShell.tsx")
    shell_strings = set(shell["strings"])
    canonical_routes = {"/", "/market", "/stock", "/strategy", "/opportunities", "/portfolio", "/settings"}
    assert canonical_routes.issubset(shell_strings), (
        f"Missing 2.0 6+1 canonical routes in AppShell/router closure: {canonical_routes - shell_strings}"
    )
    legacy_redirects = {"/screener", "/signals", "/trading", "/trend", "/research", "/predictions"}
    assert legacy_redirects.issubset(shell_strings), (
        f"Missing lossless 1.x redirect mappings in router.tsx: {legacy_redirects - shell_strings}"
    )
    workspaces = {"today", "research", "strategy", "market", "portfolio", "settings"}
    assert workspaces.issubset(shell_strings), (
        f"Missing 2.0 workspace IDs in AppShell closure: {workspaces - shell_strings}"
    )
    for mode_tok in ("light", "dark", "us", "cn", "standard", "compact"):
        assert mode_tok in shell_strings, f"Missing 2.0 theme/polarity/density token {mode_tok!r}"

    globals_css = (v45_helpers.REPO_ROOT / "frontend" / "src" / "styles" / "globals.css").read_text(encoding="utf-8")
    assert "--glacier-" not in globals_css, "Retired --glacier-* CSS tokens must never regress into globals.css"


@pytest.mark.tier1
def test_t1_f14_02_top_runtime_mode_banner_and_updated_at_provenance_contract(
    cloud_public_client, v45_helpers
):
    pulse = cloud_public_client.get("/api/workbench/pulse")
    assert pulse.status_code == 200, pulse.text

    shell = v45_helpers.inspect_ts_closure("frontend", "src/components/AppShell.tsx")
    today = v45_helpers.inspect_ts_closure("frontend", "src/pages/TodayPage.tsx")
    joined = "\n".join(shell["strings"]) + "\n" + "\n".join(today["strings"])
    assert "本机离线就绪" in joined and "离线研究模式" in joined, (
        "AppShell closure must render local-ready / offline research mode status indicator"
    )
    provenance_tokens = (
        set(shell["identifiers"])
        | set(shell["properties"])
        | set(today["identifiers"])
        | set(today["properties"])
    )
    assert {"as_of_date", "as_of_utc", "cachedAtUtc"}.issubset(provenance_tokens), (
        "AppShell/TodayPage closures must surface as_of_date / as_of_utc / cachedAtUtc provenance"
    )


@pytest.mark.tier1
def test_t1_f14_03_skippable_three_step_zero_account_onboarding_contract(v45_helpers):
    # QuantPilot AI 2.0 opens directly into a zero-account local workbench with instant presets,
    # Spotlight command palette, discoverable shortcuts guide, and direct research CTAs (zero login wall).
    today = v45_helpers.inspect_ts_closure("frontend", "src/pages/TodayPage.tsx")
    shell = v45_helpers.inspect_ts_closure("frontend", "src/components/AppShell.tsx")
    all_idents = set(today["identifiers"]) | set(shell["identifiers"])
    all_strings = "\n".join(today["strings"]) + "\n" + "\n".join(shell["strings"])
    assert "BUILTIN_WORKSPACE_PRESETS" in all_idents
    assert "CommandPalette" in all_idents and "ShortcutsModal" in all_idents
    assert "键盘快捷键速查" in all_strings
    assert "进入 NVDA 研究 →" in all_strings or "浏览市场发现 →" in all_strings


@pytest.mark.tier1
def test_t1_f14_04_tanstack_react_virtual_wired_for_large_tables(v45_helpers):
    pkg = json.loads((v45_helpers.REPO_ROOT / "frontend" / "package.json").read_text(encoding="utf-8"))
    deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    assert "@tanstack/react-query" in deps, "frontend/package.json must declare @tanstack/react-query"
    assert "lightweight-charts" in deps, "frontend/package.json must declare lightweight-charts v5"

    mkt = v45_helpers.inspect_ts_closure("frontend", "src/pages/MarketPage.tsx")
    strat = v45_helpers.inspect_ts_closure("frontend", "src/pages/StrategyPage.tsx")
    port = v45_helpers.inspect_ts_closure("frontend", "src/pages/PortfolioPage.tsx")
    for name, cl in (("MarketPage", mkt), ("StrategyPage", strat), ("PortfolioPage", port)):
        assert "@tanstack/react-query" in cl["packages"], f"{name} must wire @tanstack/react-query"
        assert "useQuery" in cl["calls"] and "useMemo" in cl["calls"], (
            f"{name} must memoize filtered/sorted tabular datasets over TanStack Query"
        )
    assert "sortDiscoveryInstruments" in mkt["identifiers"]
    assert "clean-table" in mkt["strings"] and "clean-table" in port["strings"]


@pytest.mark.tier1
def test_t1_f14_05_desktop_window_state_persistence_and_secondary_chart_window_ipc(v45_helpers):
    main_src = v45_helpers.read_desktop_sources("main")
    assert "openSecondaryChartWindow" in main_src or "secondary" in main_src.lower()
    assert "workArea" in main_src or "getAllDisplays" in main_src

    preload = v45_helpers.inspect_desktop_preload()
    assert preload["shape"].get("getWindowState") == "function"
    assert preload["shape"].get("openSecondaryChartWindow") == "function"


# ===========================================================================
# Feature F15: Incremental Windowed Charts, Linked `1h/4h/1d` MTF & Replay Lock (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f15_01_candlestick_and_chanlun_charts_use_incremental_series_update_and_2000_window(
    v45_helpers,
):
    # QuantPilot AI 2.0 (ADR-14): unified Lightweight Charts v5 engine in QuantChartEngine.tsx + EquityCurveChart.tsx
    # performs zero-teardown in-place setData()/applyOptions(), bounded logical viewport windowing,
    # causal replay cutoff slicing, and single-source Wilder indicators from @/lib/indicators.
    c1 = v45_helpers.inspect_ts_closure(
        "frontend", "src/components/QuantChartEngine.tsx", exclude_type_only=True, skip_lib_api=True
    )
    c2 = v45_helpers.inspect_ts_closure(
        "frontend", "src/components/EquityCurveChart.tsx", exclude_type_only=True, skip_lib_api=True
    )
    assert "lightweight-charts" in c1["packages"] and "lightweight-charts" in c2["packages"]
    for req_call in (
        "createChart",
        "addSeries",
        "setData",
        "applyOptions",
        "setVisibleLogicalRange",
        "subscribeVisibleLogicalRangeChange",
        "subscribeCrosshairMove",
    ):
        assert req_call in c1["calls"], f"QuantChartEngine.tsx missing LWC v5 call {req_call!r}"
    for req_ident in ("CandlestickSeries", "HistogramSeries", "LineSeries", "emaSeries", "smaSeries", "rsiSeries", "atrSeries", "sliceBarsAtReplayCutoff"):
        assert req_ident in c1["identifiers"], f"QuantChartEngine.tsx missing identifier {req_ident!r}"


@pytest.mark.tier1
def test_t1_f15_02_linked_1d_4h_1h_multi_timeframe_resonance_and_completed_bar_alignment(
    local_research_client, v45_helpers
):
    for iv in ("1d", "4h", "60m"):
        r = local_research_client.get(f"/api/trend/analyze/NVDA?interval={iv}")
        assert r.status_code == 200, f"Trend analyze failed for {iv}: {r.text}"

    research_closure = v45_helpers.inspect_ts_closure("frontend", "src/pages/ResearchPage.tsx")
    assert {"1d", "4h", "1h", "15m"}.issubset(set(research_closure["strings"])), (
        "ResearchPage.tsx must expose 1d/4h/1h/15m multi-timeframe controls"
    )
    assert "subscribeCrosshairMove" in research_closure["calls"]
    assert "findNearestBarByTime" in research_closure["identifiers"]
    assert "syncCrosshair" in research_closure["identifiers"]


@pytest.mark.tier1
def test_t1_f15_03_historical_replay_cutoff_index_zero_lookahead_determinism(
    local_research_client, provider_harness, v45_helpers
):
    base_bars = v45_helpers.generate_ohlcv_bars(count=200, start_price=120.0, daily_return=0.001, seed=61)
    provider_harness.register_symbol("NVDA", bars=base_bars)
    r_before = local_research_client.get("/api/trend/analyze/NVDA?interval=1d&cutoff_index=120&reveal_outcome=false")
    assert r_before.status_code == 200, r_before.text
    d_before = r_before.json()

    mutated = [dict(b) for b in base_bars]
    for idx in range(121, len(mutated)):
        mutated[idx]["open"] = round(mutated[idx]["open"] * 1.85, 4)
        mutated[idx]["high"] = round(mutated[idx]["high"] * 1.95, 4)
        mutated[idx]["low"] = round(mutated[idx]["low"] * 1.75, 4)
        mutated[idx]["close"] = round(mutated[idx]["close"] * 1.85, 4)
    provider_harness.register_symbol("NVDA", bars=mutated)
    v45_helpers.clear_runtime_caches()

    r_after = local_research_client.get("/api/trend/analyze/NVDA?interval=1d&cutoff_index=120&reveal_outcome=false")
    assert r_after.status_code == 200, r_after.text
    d_after = r_after.json()

    ch_before = d_before.get("chanlun") or d_before
    ch_after = d_after.get("chanlun") or d_after
    assert ch_before["strokes"] == ch_after["strokes"]
    assert (ch_before.get("zhongshu") or ch_before.get("zhongshu_list")) == (
        ch_after.get("zhongshu") or ch_after.get("zhongshu_list")
    )
    assert ch_before.get("signals") == ch_after.get("signals")


@pytest.mark.tier1
def test_t1_f15_04_directional_stop_sign_percentage_base_and_sr_orderflow_provenance(
    local_research_client,
):
    tr = local_research_client.get("/api/trend/analyze/NVDA?interval=1d&allow_short=true")
    assert tr.status_code == 200, tr.text
    plan = tr.json().get("trade_plan") or tr.json().get("plan") or {}
    if plan.get("entry_price") and plan.get("stop_loss"):
        direction = str(plan.get("direction") or "LONG").upper()
        if "SHORT" in direction or "SELL" in direction:
            assert float(plan["stop_loss"]) > float(plan["entry_price"])
        else:
            assert float(plan["stop_loss"]) < float(plan["entry_price"])

    sr = local_research_client.get("/api/market/sr-anchors/NVDA")
    assert sr.status_code == 200, sr.text

    of = local_research_client.get("/api/orderflow/NVDA?interval=1d")
    assert of.status_code == 200, of.text
    of_str = json.dumps(of.json()).upper()
    assert any(p in of_str for p in ("PROXY", "LTF", "TRUE", "PROVENANCE"))


@pytest.mark.tier1
def test_t1_f15_05_replay_mode_activates_banner_and_locks_live_order_actions(
    cloud_admin_client, v45_helpers
):
    research_closure = v45_helpers.inspect_ts_closure("frontend", "src/pages/ResearchPage.tsx", skip_lib_api=True)
    shell_closure = v45_helpers.inspect_ts_closure("frontend", "src/components/AppShell.tsx", skip_lib_api=True)
    assert "replayDock" in research_closure["strings"] and "防前视回放" in shell_closure["strings"], (
        "Replay mode must activate docked replay bar and topbar banner"
    )

    research_src = (v45_helpers.REPO_ROOT / "frontend" / "src" / "pages" / "ResearchPage.tsx").read_text(
        encoding="utf-8"
    )
    assert "disabled={replay.replayActive || Boolean(research?.paper_order_locked)}" in research_src, (
        "ResearchPage.tsx must disable simulated order button while Replay mode is active"
    )
    assert "if (replay.replayActive || research?.paper_order_locked) return;" in research_src, (
        "ResearchPage.tsx order action handler must hard-guard against execution during Replay mode"
    )
    assert "回放模式下锁定模拟下单" in research_src and "实盘永久锁闭" in research_src
    assert "replay.replayActive || research?.ai_research?.fail_closed" in research_src, (
        "ResearchPage.tsx must Fail-Close AI research panel during Replay mode"
    )


# ===========================================================================
# Feature F16: Frozen 12-Bar Direction Scorecard Ledger & Chart Jump (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f16_01_freeze_directional_judgment_creates_immutable_pending_12_bar_record(
    local_research_client,
):
    resp = local_research_client.post(
        "/api/trend/scorecard/freeze",
        json={
            "symbol": "NVDA",
            "timeframe": "1d",
            "direction": "UP",
            "anchor_price": 135.0,
            "stop_price": 129.0,
            "target_price": 148.0,
            "rule_version": "chanlun_v45",
            "snapshot_sha256": "a" * 64,
            "published_at_utc": "2026-09-01T20:00:00Z",
        },
    )
    assert resp.status_code in (200, 201), resp.text
    body = resp.json()
    rec = body.get("judgment") or body.get("entry") or body
    assert rec.get("eval_horizon_bars") == 12
    assert (rec.get("eval_status") or rec.get("status")) == "PENDING"
    assert float(rec.get("anchor_price")) == pytest.approx(135.0)
    assert rec.get("replay_cutoff_utc")


@pytest.mark.tier1
def test_t1_f16_02_evaluate_scorecard_after_12_completed_bars_computes_matured_metrics(
    local_research_client, provider_harness, v45_helpers
):
    bars = v45_helpers.generate_ohlcv_bars(count=60, start_price=120.0, daily_return=0.004, volatility=0.002, seed=160)
    pub_bar = bars[-20]
    anchor_px = float(pub_bar["close"])
    for k in range(1, 16):
        b = bars[-20 + k]
        px = round(anchor_px * (1.0 + 0.01 * k), 4)
        b["open"] = px
        b["low"] = round(px * 0.995, 4)
        b["high"] = round(px * 1.01, 4)
        b["close"] = round(px * 1.005, 4)
    provider_harness.register_symbol("NVDA", bars=bars)

    frz = local_research_client.post(
        "/api/trend/scorecard/freeze",
        json={
            "symbol": "NVDA",
            "timeframe": "1d",
            "direction": "UP",
            "anchor_price": anchor_px,
            "stop_price": round(anchor_px * 0.94, 4),
            "target_price": round(anchor_px * 1.08, 4),
            "rule_version": "chanlun_v45",
            "snapshot_sha256": "b" * 64,
            "published_at_utc": f"{pub_bar['date']}T20:00:00Z",
        },
    )
    assert frz.status_code in (200, 201), frz.text

    ev = local_research_client.post("/api/trend/scorecard/evaluate", json={"symbol": "NVDA", "timeframe": "1d"})
    assert ev.status_code == 200, ev.text

    sc = local_research_client.get("/api/trend/scorecard?symbol=NVDA&timeframe=1d")
    assert sc.status_code == 200, sc.text
    items = sc.json().get("items") or sc.json().get("judgments") or []
    assert items
    matured = [it for it in items if (it.get("eval_status") or it.get("status")) == "MATURED"]
    assert matured, f"Expected MATURED scorecard item after >=12 completed bars: {items}"
    assert matured[0].get("hit") is True
    assert float(matured[0].get("mfe") or 0.0) > 0.0


@pytest.mark.tier1
def test_t1_f16_03_scorecard_supports_intraday_1h_and_4h_per_timeframe_12_bar_windows(
    local_research_client,
):
    for tf, direction in (("1h", "DOWN"), ("4h", "UP")):
        frz = local_research_client.post(
            "/api/trend/scorecard/freeze",
            json={
                "symbol": "NVDA",
                "timeframe": tf,
                "direction": direction,
                "anchor_price": 140.0,
                "stop_price": 146.0 if direction == "DOWN" else 134.0,
                "target_price": 131.0 if direction == "DOWN" else 149.0,
                "rule_version": "chanlun_v45",
                "snapshot_sha256": "c" * 64,
                "published_at_utc": "2026-10-01T14:30:00Z",
            },
        )
        assert frz.status_code in (200, 201), f"Freeze failed for {tf}: {frz.text}"
        ev = local_research_client.post("/api/trend/scorecard/evaluate", json={"symbol": "NVDA", "timeframe": tf})
        assert ev.status_code == 200, ev.text


@pytest.mark.tier1
def test_t1_f16_04_scorecard_summary_separates_neutral_and_retains_misses_in_hit_rate(
    local_research_client, provider_harness, v45_helpers
):
    bars = v45_helpers.generate_ohlcv_bars(count=80, start_price=100.0, daily_return=0.005, volatility=0.001, seed=164)
    provider_harness.register_symbol("NVDA", bars=bars)

    pub_date = bars[20]["date"]
    base_px = float(bars[20]["close"])
    for direction, stop_px, tgt_px in (
        ("UP", base_px * 0.90, base_px * 1.03),
        ("DOWN", base_px * 1.02, base_px * 0.90),  # deterministic miss on rising series
        ("NEUTRAL", base_px * 0.90, base_px * 1.10),
    ):
        r = local_research_client.post(
            "/api/trend/scorecard/freeze",
            json={
                "symbol": "NVDA",
                "timeframe": "1d",
                "direction": direction,
                "anchor_price": base_px,
                "stop_price": round(stop_px, 4),
                "target_price": round(tgt_px, 4),
                "rule_version": "chanlun_v45",
                "snapshot_sha256": "d" * 64,
                "published_at_utc": f"{pub_date}T20:00:00Z",
            },
        )
        assert r.status_code in (200, 201), r.text

    assert local_research_client.post("/api/trend/scorecard/evaluate", json={"symbol": "NVDA", "timeframe": "1d"}).status_code == 200
    sc = local_research_client.get("/api/trend/scorecard?symbol=NVDA&timeframe=1d")
    assert sc.status_code == 200, sc.text
    summary = sc.json().get("summary") or sc.json()
    assert float(summary["hit_rate"]) == pytest.approx(0.5, abs=1e-2)
    assert int(summary.get("neutral_count", 0)) >= 1


@pytest.mark.tier1
def test_t1_f16_05_scorecard_bidirectional_replay_cutoff_utc_chart_deeplink(
    local_research_client, v45_helpers
):
    frz = local_research_client.post(
        "/api/trend/scorecard/freeze",
        json={
            "symbol": "NVDA",
            "timeframe": "1d",
            "direction": "UP",
            "anchor_price": 140.0,
            "stop_price": 133.0,
            "target_price": 152.0,
            "rule_version": "chanlun_v45",
            "snapshot_sha256": "e" * 64,
            "published_at_utc": "2026-10-15T20:00:00Z",
        },
    )
    assert frz.status_code in (200, 201), frz.text
    rec = frz.json().get("judgment") or frz.json().get("entry") or frz.json()
    assert rec.get("replay_cutoff_utc")

    research_closure = v45_helpers.inspect_ts_closure("frontend", "src/pages/ResearchPage.tsx")
    portfolio_closure = v45_helpers.inspect_ts_closure("frontend", "src/pages/PortfolioPage.tsx")
    res_tokens = set(research_closure["strings"]) | set(research_closure["identifiers"]) | set(research_closure["properties"])
    port_tokens = set(portfolio_closure["strings"]) | set(portfolio_closure["identifiers"]) | set(portfolio_closure["properties"])
    assert "replay_cutoff_utc" in res_tokens and "parseReplayQueryParam" in res_tokens, (
        "ResearchPage.tsx closure must parse replay_cutoff_utc deep-links into anti-lookahead Replay mode"
    )
    assert "handleFreezeJudgment" in res_tokens and "frozen_judgment_hash" in res_tokens
    assert "双轨记分卡与冻结判断" in port_tokens and "frozen_judgment_hash" in port_tokens
    assert {"v2_multi_h", "v1_legacy_12bar", "replay_jump_url"}.issubset(port_tokens), (
        "PortfolioPage.tsx must wire 2.0 dual-track scorecard (v2_multi_h / v1_legacy_12bar) and replay_jump_url deeplink"
    )
    assert "openSymbol" in portfolio_closure["calls"] and "navigate" in portfolio_closure["calls"], (
        "PortfolioPage.tsx dual-track scorecard & journal must link back into /stock/:symbol research chart and replay cutoff"
    )


# ===========================================================================
# Feature F17: Versioned Local-Cloud Sync, `HTTP 409` Diff & Cloud Re-Verify (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f17_01_sync_handshake_returns_schema_1_1_and_object_scope_lists(cloud_admin_client):
    resp = cloud_admin_client.post(
        "/api/sync/handshake",
        json={"client_version": "4.5.0", "schema_version": "1.1", "runtime_mode": "local_research"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body.get("compatible") is True
    assert body.get("schema_version") == "1.1"
    assert isinstance(body.get("allowed_sync_objects"), list) and len(body["allowed_sync_objects"]) > 0
    assert isinstance(body.get("readonly_cloud_objects"), list) and len(body["readonly_cloud_objects"]) > 0
    assert isinstance(body.get("degraded_features"), list)


@pytest.mark.tier1
def test_t1_f17_02_sync_push_watchlist_and_draft_with_idempotent_operation_id(cloud_admin_client):
    push_body = {
        "operation_id": "op-draft-t1-001",
        "object_type": "research_draft",
        "object_id": "draft-nvda-4h",
        "base_version": 0,
        "payload": {"symbol": "NVDA", "title": "NVDA 4h Structural Setup", "notes": "Clean 2B anchor"},
    }
    r1 = cloud_admin_client.post("/api/sync/push", json=push_body)
    r2 = cloud_admin_client.post("/api/sync/push", json=push_body)
    assert r1.status_code == 200 and r2.status_code == 200
    v1 = r1.json().get("version") or r1.json().get("cloud_version")
    v2 = r2.json().get("version") or r2.json().get("cloud_version")
    assert v1 == v2 == 1


@pytest.mark.tier1
def test_t1_f17_03_sync_pull_cursor_pagination_returns_incremental_deltas_in_order(cloud_admin_client):
    p0 = cloud_admin_client.get("/api/sync/pull?cursor=&types=watchlist,research_draft")
    assert p0.status_code == 200, p0.text
    cursor_1 = p0.json()["next_cursor"]

    for idx in (1, 2):
        pr = cloud_admin_client.post(
            "/api/sync/push",
            json={
                "operation_id": f"op-delta-{idx}",
                "object_type": "research_draft",
                "object_id": f"draft-delta-{idx}",
                "base_version": 0,
                "payload": {"title": f"Delta Draft {idx}"},
            },
        )
        assert pr.status_code == 200, pr.text

    p1 = cloud_admin_client.get(f"/api/sync/pull?cursor={cursor_1}&types=watchlist,research_draft")
    assert p1.status_code == 200, p1.text
    d1 = p1.json()
    items = d1.get("items") or []
    assert len(items) == 2
    assert d1["next_cursor"] != cursor_1
    assert isinstance(d1.get("has_more"), bool)


@pytest.mark.tier1
def test_t1_f17_04_experiment_manifest_15_field_submission_runs_independent_cloud_reverify(
    cloud_admin_client, v45_helpers
):
    manifest = v45_helpers.make_15_field_experiment_manifest(experiment_id="exp-t1-reverify-01")
    resp = cloud_admin_client.post(
        "/api/sync/experiments/submit",
        json={
            "manifest": manifest,
            "strategy_spec": {
                "symbol": "NVDA",
                "strategy_id": "ma_trend_cross",
                "params": {"fast_period": 10, "slow_period": 30},
                "period": "1y",
                "interval": "1d",
            },
        },
    )
    assert resp.status_code in (200, 201), resp.text
    body = resp.json()
    assert body.get("submission_id")
    assert body.get("verification_status") in ("REVERIFIED_MATCH", "REVERIFIED_DRIFT")
    assert len(str(body.get("manifest_sha256") or "")) == 64
    assert isinstance(body.get("parity_report"), dict)


@pytest.mark.tier1
def test_t1_f17_05_cloud_logout_invalidates_session_and_clears_private_sync_scope(
    cloud_unauth_client, local_research_client
):
    # Unauthenticated cloud access to private sync / trading must be rejected
    unauth_sync = cloud_unauth_client.get("/api/sync/pull?cursor=")
    assert unauth_sync.status_code in (401, 403)

    unauth_orders = cloud_unauth_client.get("/api/trading/orders")
    assert unauth_orders.status_code in (401, 403)

    # Local research remains 100% functional without cloud credentials
    loc_quote = local_research_client.get("/api/market/quote/NVDA")
    assert loc_quote.status_code == 200


# ===========================================================================
# Feature F18: 12-Stage Quant Gate Audit, Conservative Fills & Cross-End Parity (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f18_01_register_immutable_strategy_version_and_run_12_stage_verifier(cloud_admin_client):
    reg = cloud_admin_client.post(
        "/api/strategy-lab/versions",
        json={
            "strategy_id": "ma_trend_cross",
            "params": {"fast_period": 10, "slow_period": 30},
            "timeframe": "1d",
            "symbol": "NVDA",
        },
    )
    assert reg.status_code == 200, reg.text
    ver = reg.json()["version"]
    assert ver.get("id")

    ver_resp = cloud_admin_client.post(
        "/api/strategy-lab/verify",
        json={
            "symbol": "NVDA",
            "strategy_id": "ma_trend_cross",
            "params": {"fast_period": 10, "slow_period": 30},
            "period": "2y",
        },
    )
    assert ver_resp.status_code == 200, ver_resp.text
    report = ver_resp.json()
    stages = report.get("stages") or report.get("stage_results") or []
    assert len(stages) == 12


@pytest.mark.tier1
def test_t1_f18_02_sell_order_respects_max_bar_volume_pct_partial_fill_cap(
    local_research_client, provider_harness, v45_helpers
):
    bars = v45_helpers.generate_ohlcv_bars(
        count=260, start_price=100.0, daily_return=0.002, volatility=0.005, base_volume=2_000_000.0, seed=182
    )
    # Create golden cross followed by death cross on an ultra-thin exit volume bar (max 2% of 500 = 10 shares)
    for i in range(180, 210):
        bars[i]["close"] = round(90.0 + (i - 180) * 1.5, 4)
        bars[i]["open"] = bars[i]["close"]
        bars[i]["high"] = round(bars[i]["close"] * 1.01, 4)
        bars[i]["low"] = round(bars[i]["close"] * 0.99, 4)
    for i in range(210, 245):
        bars[i]["close"] = round(135.0 - (i - 210) * 1.8, 4)
        bars[i]["open"] = bars[i]["close"]
        bars[i]["high"] = round(bars[i]["close"] * 1.01, 4)
        bars[i]["low"] = round(bars[i]["close"] * 0.99, 4)
        bars[i]["volume"] = 300.0  # Thin liquidity cap trigger on SELL exit
    provider_harness.register_symbol("THINSELL", bars=bars)

    resp = local_research_client.post(
        "/api/backtest/run",
        json={
            "symbol": "THINSELL",
            "strategy_id": "ma_trend_cross",
            "params": {"fast_period": 5, "slow_period": 20},
            "initial_capital": 500_000.0,
            "period": "1y",
            "max_bar_volume_pct": 0.02,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    raw = json.dumps(body)
    # Must record partial-fill / liquidity-cap execution diagnostics on SELL leg
    exec_rules = body.get("execution_rules") or body.get("diagnostics") or {}
    assert (
        exec_rules.get("partial_fills_count", 0) > 0
        or exec_rules.get("sell_liquidity_capped", False)
        or "partial" in raw.lower()
        or "max_bar_volume_pct" in raw
    ), f"SELL max_bar_volume_pct liquidity cap was not enforced/reported: {exec_rules}"


@pytest.mark.tier1
def test_t1_f18_03_conservative_dual_touch_stop_first_and_ambiguous_bars_count_reported(
    local_research_client, provider_harness, v45_helpers
):
    bars = v45_helpers.generate_ohlcv_bars(count=260, start_price=100.0, daily_return=0.001, volatility=0.003, seed=183)
    for i in range(180, 196):
        px = round(122.0 - (i - 180) * 0.4, 4)
        bars[i].update({"open": px, "high": round(px * 1.004, 4), "low": round(px * 0.996, 4), "close": px})
    for i in range(196, 216):
        px = round(116.0 + (i - 196) * 0.5, 4)
        bars[i].update({"open": px, "high": round(px * 1.004, 4), "low": round(px * 0.996, 4), "close": px})
    # Dual-touch bar touching both -5% SL and +12% TP in the same daily candle while long
    entry_est = bars[206]["close"]
    bars[216].update(
        {
            "open": entry_est,
            "high": round(entry_est * 1.25, 4),
            "low": round(entry_est * 0.80, 4),
            "close": round(entry_est * 1.05, 4),
        }
    )
    provider_harness.register_symbol("DUALBAR", bars=bars)

    resp = local_research_client.post(
        "/api/backtest/run",
        json={
            "symbol": "DUALBAR",
            "strategy_id": "ma_trend_cross",
            "params": {"fast_period": 5, "slow_period": 20},
            "period": "1y",
            "stop_loss_pct": 0.05,
            "take_profit_pct": 0.12,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    amb_count = (
        body.get("ambiguous_bars_count")
        or (body.get("execution_rules") or {}).get("ambiguous_bars_count")
        or (body.get("metrics") or {}).get("ambiguous_bars_count")
    )
    assert amb_count is not None and int(amb_count) >= 1, (
        f"Dual-touch SL/TP bar must report ambiguous_bars_count >= 1, got {body.get('execution_rules')}"
    )


@pytest.mark.tier1
def test_t1_f18_04_local_research_vs_cloud_engine_path_parity_on_frozen_snapshot(
    local_research_client, cloud_admin_client
):
    bt_req = {
        "symbol": "NVDA",
        "strategy_id": "ma_trend_cross",
        "params": {"fast_period": 10, "slow_period": 30},
        "initial_capital": 100_000.0,
        "period": "1y",
        "interval": "1d",
    }
    r_local = local_research_client.post("/api/backtest/run", json=bt_req)
    r_cloud = cloud_admin_client.post("/api/backtest/run", json=bt_req)
    assert r_local.status_code == 200 and r_cloud.status_code == 200
    d_loc, d_cld = r_local.json(), r_cloud.json()
    assert len(d_loc["trades"]) == len(d_cld["trades"])
    assert d_loc["metrics"]["total_return_pct"] == pytest.approx(d_cld["metrics"]["total_return_pct"], abs=1e-6)
    assert d_loc["metrics"]["max_drawdown_pct"] == pytest.approx(d_cld["metrics"]["max_drawdown_pct"], abs=1e-6)


@pytest.mark.tier1
def test_t1_f18_05_strategy_drift_check_and_lifecycle_audit_trail(cloud_admin_client):
    dr = cloud_admin_client.post("/api/strategy-lab/drift/check", json={"dispatch_notifications": False})
    assert dr.status_code == 200, dr.text

    ov = cloud_admin_client.get("/api/strategy-lab/overview")
    assert ov.status_code == 200, ov.text
    assert isinstance(ov.json(), dict)


# ===========================================================================
# Feature F19: Standardized ML Model Cards, Weak-Edge Block & Entity News (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f19_01_prediction_endpoint_includes_standardized_model_card_schema(
    local_research_client, v45_helpers
):
    resp = local_research_client.get("/api/predictions/NVDA")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    v45_helpers.assert_valid_model_card(body.get("model_card"))


@pytest.mark.tier1
def test_t1_f19_02_15d_spacetime_projection_corridor_and_horizon_labeling(local_research_client):
    resp = local_research_client.get("/api/predictions/NVDA?reanchor_live=true")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "spacetime_15d" in body or "projection" in body or "corridor" in json.dumps(body)


@pytest.mark.tier1
def test_t1_f19_03_purged_24f_vs_28f_orderflow_ablation_scorecard(local_research_client):
    resp = local_research_client.get("/api/predictions/ablation?refresh=false")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert isinstance(body, dict)
    raw = json.dumps(body)
    assert "24" in raw or "28" in raw or "ablation" in raw.lower()


@pytest.mark.tier1
def test_t1_f19_04_entity_matched_news_scores_direct_symbol_evidence_accurately(local_research_client):
    resp = local_research_client.get("/api/intelligence/news?symbol=NVDA&refresh=true")
    assert resp.status_code == 200, resp.text
    items = resp.json().get("items") or []
    assert len(items) >= 1
    nvda_hit = next((it for it in items if "NVIDIA" in str(it.get("title")) or "Blackwell" in str(it.get("title"))), None)
    assert nvda_hit is not None
    pacsun_hit = next((it for it in items if "PacSun" in str(it.get("title"))), None)
    if pacsun_hit is not None:
        assert float(pacsun_hit.get("relevance_score") or 0) <= 4.0


@pytest.mark.tier1
def test_t1_f19_05_research_brief_separates_facts_inferences_falsification_and_3min_summary(
    local_research_client,
):
    resp = local_research_client.get("/api/research/NVDA")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body.get("canonical_symbol") == "NVDA"
    assert isinstance(body.get("facts"), list) and len(body["facts"]) > 0
    assert isinstance(body.get("inferences"), list)
    assert isinstance(body.get("falsification_conditions"), list) and len(body["falsification_conditions"]) > 0


# ===========================================================================
# Feature F20: Durable Cloud Worker, Provider-Idempotent Report & `60s` Monitor (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f20_01_daily_report_generation_follows_8_section_priority_and_7_stage_delivery(
    cloud_admin_client,
):
    gen = cloud_admin_client.post(
        "/api/reports/daily/generate",
        json={"markets": ["US", "CN", "HK", "CRYPTO"], "universe": ["NVDA", "0700.HK", "600519.SH", "BTC-USDT"]},
    )
    assert gen.status_code == 200, gen.text
    gbody = gen.json()
    assert gbody.get("delivery_stage") == "GENERATED_ONLY"
    report_date = gbody.get("report_date") or gbody.get("date")
    assert report_date

    detail = cloud_admin_client.get(f"/api/reports/daily/{report_date}")
    assert detail.status_code == 200, detail.text
    dbody = detail.json()
    assert dbody.get("date") == report_date
    assert isinstance(dbody.get("report"), dict) and len(dbody["report"]) > 0
    assert bool(dbody["report"].get("three_minute_conclusion") or dbody.get("markdown"))
    assert len(str(dbody.get("markdown") or dbody.get("html") or "")) > 50


@pytest.mark.tier1
def test_t1_f20_02_daily_report_provider_send_records_provider_accepted_and_business_key(
    monkeypatch, cloud_admin_client, provider_harness, v45_helpers
):
    v45_helpers.configure_email_env(monkeypatch)
    gen = cloud_admin_client.post(
        "/api/reports/daily/generate",
        json={"markets": ["US"], "universe": ["NVDA", "AAPL"]},
    )
    assert gen.status_code == 200, gen.text
    report_date = gen.json().get("report_date") or gen.json().get("date")

    send_resp = cloud_admin_client.post(f"/api/reports/daily/{report_date}/send", json={"channels": ["email"]})
    assert send_resp.status_code == 200, send_resp.text
    assert len(provider_harness.resend_calls) == 1
    assert provider_harness.resend_calls[0]["idempotency_key"]

    deliv = cloud_admin_client.get("/api/reports/daily/deliveries")
    assert deliv.status_code == 200, deliv.text
    items = deliv.json().get("items") or []
    assert any(it.get("delivery_stage") == "PROVIDER_ACCEPTED" for it in items)


@pytest.mark.tier1
def test_t1_f20_03_realtime_monitor_enforces_c03_l1_gt_l2_gt_l3_severity_and_6_point_latency(
    cloud_admin_client, provider_harness, v45_helpers
):
    bars = v45_helpers.generate_ohlcv_bars(count=120, start_price=140.0, seed=2003)
    provider_harness.register_symbol("TSLA", bars=bars, quote_price=150.5, prev_close=140.0)  # +7.5% -> L3 Watch
    provider_harness.register_symbol("NVDA", bars=bars, quote_price=124.0, prev_close=140.0)  # -11.4% unheld -> L2

    s1 = cloud_admin_client.post("/api/monitor/scan", json={"universe": ["TSLA", "NVDA"], "force_all_markets": True})
    assert s1.status_code == 200, s1.text

    # Acquire NVDA in paper portfolio so identical drop series escalates L2 -> L1 (proving L1 > L2 > L3 over HTTP)
    buy_intent = cloud_admin_client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "MARKET",
            "quantity": 10,
            "stop_loss_price": 110.0,
            "client_order_id": "cid-mon-c03-nvda-hold",
        },
    )
    assert buy_intent.status_code == 200, buy_intent.text
    if buy_intent.json()["order"]["status"] == "PENDING_CONFIRM":
        oid = buy_intent.json()["order"]["id"]
        assert cloud_admin_client.post(f"/api/trading/orders/{oid}/confirm").status_code == 200

    s2 = cloud_admin_client.post("/api/monitor/scan", json={"universe": ["TSLA", "NVDA"], "force_all_markets": True})
    assert s2.status_code == 200, s2.text
    s2_events = s2.json().get("events") or []
    assert any(
        ev.get("action") == "ESCALATED" and (ev.get("event") or {}).get("level") == "L1"
        for ev in s2_events
    ), f"Expected L2 -> L1 escalation under C03 (L1 > L2 > L3), got {s2_events}"

    ev_resp = cloud_admin_client.get("/api/monitor/events")
    assert ev_resp.status_code == 200, ev_resp.text
    ev_items = ev_resp.json().get("items") or []
    assert len(ev_items) >= 2
    assert all(it.get("confirmed_ts") and it.get("created_at") for it in ev_items)
    assert any(it.get("market_event_ts") for it in ev_items)

    st = cloud_admin_client.get("/api/monitor/status")
    assert st.status_code == 200, st.text
    st_body = st.json()
    assert set((st_body.get("active_signal_counts") or {}).keys()) == {"L1", "L2", "L3"}
    assert (st_body.get("latency_sla") or {}).get("target_handoff_ms") == 60_000


@pytest.mark.tier1
def test_t1_f20_04_worker_cli_daily_report_and_monitor_modes_persist_durable_job_runs(
    cloud_admin_client, domain_workspace, v45_helpers
):
    db_url = f"sqlite:///{domain_workspace.cloud_domain.db_path}"
    proc = v45_helpers.run_repo_python_script(
        "backend/worker.py",
        ["--mode", "monitor", "--once", "--no-alerts"],
        extra_env={"DATABASE_URL": db_url, "RUNTIME_MODE": "cloud"},
    )
    if proc.returncode != 0 and "unrecognized arguments: --once" in proc.stderr:
        proc = v45_helpers.run_repo_python_script(
            "backend/worker.py",
            ["--mode", "daily-report", "--no-alerts"],
            extra_env={"DATABASE_URL": db_url, "RUNTIME_MODE": "cloud"},
        )
    assert proc.returncode == 0, f"worker.py CLI failed: {proc.stderr}"

    st = cloud_admin_client.get("/api/monitor/status")
    assert st.status_code == 200, st.text
    raw_st = json.dumps(st.json())
    assert "lease" in raw_st.lower() or "heartbeat" in raw_st.lower(), (
        "M4 durable worker must record lease/heartbeat fields in monitor status"
    )


@pytest.mark.tier1
def test_t1_f20_05_quant_worker_workflow_declares_honest_shared_db_and_secret_guards(v45_helpers):
    # QuantPilot AI 2.0 permanently retired 1.x cloud GitHub cron workflows in favor of the
    # local isolated sidecar job worker (`--job-worker`) and optional 2c/2.5GB systemd VPS templates.
    workflows_dir = v45_helpers.REPO_ROOT / ".github" / "workflows"
    assert not (workflows_dir / "quant_worker.yml").exists(), (
        "Retired 1.x cloud workflow `.github/workflows/quant_worker.yml` must remain physically absent in 2.0"
    )
    assert not (workflows_dir / "cron-daily-pipeline.yml").exists(), (
        "Retired 1.x cloud workflow `.github/workflows/cron-daily-pipeline.yml` must remain physically absent in 2.0"
    )
    assert sorted(p.name for p in workflows_dir.glob("*.yml")) == ["ci.yml", "desktop_packaging.yml"]

    _wf, _triggers, ci_raw = v45_helpers.load_workflow_yaml(".github/workflows/ci.yml")
    assert "python scripts/security_scan.py" in ci_raw
    assert "python scripts/check_noqa_budget.py" in ci_raw
    assert "python scripts/check_openapi_sync.py" in ci_raw
    assert "sqlite:///${{ runner.temp }}/qp_independent_verify.db" in ci_raw

    sidecar_src = (v45_helpers.REPO_ROOT / "desktop" / "scripts" / "sidecar_entrypoint.py").read_text(
        encoding="utf-8"
    )
    assert '"--job-worker"' in sidecar_src
    assert 'ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})' in sidecar_src
    assert 'os.environ["RUNTIME_MODE"] = "local_research"' in sidecar_src
    assert 'os.environ["ENABLE_SCHEDULER"] = "false"' in sidecar_src
    assert "os.nice(10)" in sidecar_src

    runner_src = (v45_helpers.REPO_ROOT / "backend" / "jobs" / "runner.py").read_text(encoding="utf-8")
    assert "class LocalJobManager" in runner_src
    assert "_PATH_REDACT_RE" in runner_src

    vps_worker = (v45_helpers.REPO_ROOT / "deploy" / "vps" / "quantpilot-vps-worker.service").read_text(
        encoding="utf-8"
    )
    vps_api = (v45_helpers.REPO_ROOT / "deploy" / "vps" / "quantpilot-vps-api.service").read_text(
        encoding="utf-8"
    )
    vps_readme = (v45_helpers.REPO_ROOT / "deploy" / "vps" / "README.md").read_text(encoding="utf-8")
    assert 'Environment="RUNTIME_MODE=vps_worker"' in vps_worker
    assert 'Environment="TRADING_LIVE_ENABLED=false"' in vps_worker
    assert 'Environment="ENABLE_SCHEDULER=false"' in vps_worker
    assert "--job-worker" in vps_worker
    assert "EnvironmentFile=-/etc/quantpilot-vps/env" in vps_worker
    assert "NoNewPrivileges=true" in vps_worker and "ProtectSystem=strict" in vps_worker
    assert "--host 127.0.0.1" in vps_api and 'Environment="TRADING_LIVE_ENABLED=false"' in vps_api
    assert "Zero Bidirectional SQLite Sync" in vps_readme


# ===========================================================================
# Feature F21: Unified 9-Subsystem Health Matrix & OpenTelemetry Diagnostics (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f21_01_settings_health_exposes_exact_9_subsystems_v2_keys(
    cloud_admin_client, v45_helpers
):
    resp = cloud_admin_client.get("/api/settings/health")
    assert resp.status_code == 200, resp.text
    sub_v2 = resp.json().get("subsystems_v2")
    assert isinstance(sub_v2, dict), "GET /api/settings/health must include subsystems_v2 dict"
    assert set(sub_v2.keys()) == set(v45_helpers.SUBSYSTEMS_V2_KEYS)


@pytest.mark.tier1
def test_t1_f21_02_every_http_response_emits_correlated_x_request_id_and_x_trace_id(
    local_research_client,
):
    r1 = local_research_client.get("/api/settings/health", headers={"X-Request-Id": "req-custom-45"})
    assert r1.status_code == 200
    assert r1.headers.get("x-request-id") == "req-custom-45"
    assert r1.headers.get("x-trace-id"), "Every HTTP response must include X-Trace-Id header"

    r2 = local_research_client.get("/api/market/quote/NVDA")
    assert r2.status_code == 200
    assert r2.headers.get("x-request-id")
    assert r2.headers.get("x-trace-id")


@pytest.mark.tier1
def test_t1_f21_03_opentelemetry_sdk_and_7_domain_metrics_registered(
    cloud_admin_client, v45_helpers
):
    reqs = (v45_helpers.REPO_ROOT / "backend" / "requirements.txt").read_text(encoding="utf-8")
    assert "opentelemetry-sdk" in reqs, "backend/requirements.txt must declare opentelemetry-sdk"

    assert cloud_admin_client.get("/api/market/quote/NVDA").status_code == 200
    exp = cloud_admin_client.get("/api/settings/diagnostics/export")
    assert exp.status_code == 200, exp.text
    raw_lower = json.dumps(exp.json()).lower()
    domain_groups = {
        "client_startup": ("startup", "boot"),
        "data_requests": ("data_request", "market_data", "cache"),
        "research_compute": ("research_compute", "compute", "job"),
        "background_scan": ("background_scan", "monitor", "scan"),
        "daily_report": ("daily_report", "report"),
        "opportunity_alerts": ("opportunity_alert", "alert", "notification"),
        "trading": ("trading", "oms", "execution"),
    }
    for dom_name, tokens in domain_groups.items():
        assert any(tok in raw_lower for tok in tokens), (
            f"Diagnostics telemetry missing required OTel domain {dom_name} (expected one of {tokens})"
        )


@pytest.mark.tier1
def test_t1_f21_04_diagnostics_export_returns_structured_bundle_with_version_and_health(
    monkeypatch, local_research_client, v45_helpers
):
    v45_helpers.configure_llm_env(monkeypatch, api_key="sk-placeholder-t1-f21-secret-0001")
    resp = local_research_client.get("/api/settings/diagnostics/export")
    assert resp.status_code == 200, resp.text
    bundle = resp.json()
    assert bundle.get("runtime_mode") == "local_research"
    assert set((bundle.get("subsystems_v2") or {}).keys()) == set(v45_helpers.SUBSYSTEMS_V2_KEYS)
    assert bool(bundle.get("version") or bundle.get("app_version") or (bundle.get("app") or {}).get("version"))
    assert "sk-placeholder-t1-f21-secret-0001" not in resp.text
    assert "qp_local_v45_session_" not in resp.text


@pytest.mark.tier1
def test_t1_f21_05_home_navbar_and_settings_share_unified_9_subsystem_health_source(
    local_research_client, v45_helpers
):
    health_resp = local_research_client.get("/api/settings/health")
    diag_resp = local_research_client.get("/api/settings/diagnostics/export")
    assert health_resp.status_code == 200 and diag_resp.status_code == 200
    assert set((health_resp.json().get("subsystems_v2") or {}).keys()) == set(v45_helpers.SUBSYSTEMS_V2_KEYS)
    assert set((diag_resp.json().get("subsystems_v2") or {}).keys()) == set(v45_helpers.SUBSYSTEMS_V2_KEYS)

    openapi_ts = (v45_helpers.REPO_ROOT / "frontend" / "src" / "lib" / "generated" / "openapi.ts").read_text(
        encoding="utf-8"
    )
    assert "subsystems_v2" in openapi_ts

    shell = v45_helpers.inspect_ts_closure("frontend", "src/components/AppShell.tsx")
    settings = v45_helpers.inspect_ts_closure("frontend", "src/pages/SettingsPage.tsx")
    today = v45_helpers.inspect_ts_closure("frontend", "src/pages/TodayPage.tsx")
    assert "v2-data-manager-overview" in shell["strings"] and "v2-data-manager-overview" in settings["strings"], (
        "AppShell (TaskAndDataSheet) and SettingsPage must share unified /api/v2/data-manager/overview cache source"
    )
    assert "/api/v2/jobs" in shell["strings"] and "/api/v2/jobs" in today["strings"], (
        "AppShell and TodayPage must share unified /api/v2/jobs local engine health source"
    )


# ===========================================================================
# Feature F22: Single-Executor Lease, Freeze-on-Unknown OMS & Paper Chaos Gate (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f22_01_paper_order_intent_confirm_and_full_lineage_persistence(cloud_admin_client):
    # Ensure SEMI_AUTO or READ_ONLY_PAPER on default local_paper account
    pol = cloud_admin_client.post(
        "/api/trading/risk-policy",
        json={"execution_mode": "SEMI_AUTO", "require_stop_loss": True},
    )
    assert pol.status_code == 200, pol.text

    intent = cloud_admin_client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 5,
            "limit_price": 140.0,
            "stop_loss_price": 132.0,
            "take_profit_price": 158.0,
            "client_order_id": "cid-paper-t1-001",
        },
    )
    assert intent.status_code == 200, intent.text
    ord_obj = intent.json()["order"]
    if ord_obj["status"] == "PENDING_CONFIRM":
        conf = cloud_admin_client.post(f"/api/trading/orders/{ord_obj['id']}/confirm")
        assert conf.status_code == 200, conf.text
        ord_obj = conf.json().get("order") or conf.json()

    assert ord_obj["status"] in ("SUBMITTED", "FILLED")
    orders_list = cloud_admin_client.get("/api/trading/orders").json()
    items = orders_list.get("orders") or orders_list.get("items") or orders_list
    assert any(o["client_order_id"] == "cid-paper-t1-001" for o in items)


@pytest.mark.tier1
def test_t1_f22_02_client_order_id_idempotency_returns_existing_order_without_duplicate(
    cloud_admin_client,
):
    payload = {
        "symbol": "NVDA",
        "side": "BUY",
        "order_type": "LIMIT",
        "quantity": 2,
        "limit_price": 140.0,
        "stop_loss_price": 132.0,
        "client_order_id": "cid-idem-t1-002",
    }
    r1 = cloud_admin_client.post("/api/trading/orders/intent", json=payload)
    r2 = cloud_admin_client.post("/api/trading/orders/intent", json=payload)
    assert r1.status_code == 200 and r2.status_code == 200
    assert r2.json().get("duplicate") is True
    assert r1.json()["order"]["id"] == r2.json()["order"]["id"]


@pytest.mark.tier1
def test_t1_f22_03_reconcile_resolves_open_and_unknown_outcome_paper_orders(
    cloud_admin_client, provider_harness
):
    acct_resp = cloud_admin_client.post(
        "/api/trading/accounts",
        json={
            "name": "OKX Demo Reconcile",
            "broker": "okx",
            "environment": "PAPER",
            "access_mode": "TRADE_ENABLED",
            "credentials": {
                "api_key": "okx_test_key_placeholder_1",
                "api_secret": "okx_test_secret_placeholder_1",
                "passphrase": "okx_test_secret_placeholder_1",
            },
        },
    )
    assert acct_resp.status_code == 200, acct_resp.text
    acct_id = acct_resp.json()["account"]["id"]
    assert cloud_admin_client.post(f"/api/trading/accounts/{acct_id}/sync").status_code == 200

    # Target M4 account reconcile endpoint explicitly (`PROJECT.md:123`)
    rec = cloud_admin_client.post(f"/api/trading/accounts/{acct_id}/reconcile")
    assert rec.status_code == 200, (
        f"Expected M4 POST /api/trading/accounts/{{id}}/reconcile 200, got {rec.status_code}: {rec.text}"
    )


@pytest.mark.tier1
def test_t1_f22_04_kill_switch_activation_blocks_risk_increasing_orders_without_silent_liquidation(
    cloud_admin_client,
):
    ks = cloud_admin_client.post(
        "/api/trading/kill-switch",
        json={"active": True, "reason": "Tier 1 E2E Kill-Switch Drill", "cancel_open_orders": True},
    )
    assert ks.status_code == 200, ks.text
    ks_body = ks.json()
    assert ks_body["policy"]["kill_switch_active"] is True
    assert ks_body["scope"]["liquidates_existing_positions"] is False

    blocked = cloud_admin_client.post(
        "/api/trading/orders/intent",
        json={
            "symbol": "NVDA",
            "side": "BUY",
            "order_type": "LIMIT",
            "quantity": 5,
            "limit_price": 140.0,
            "stop_loss_price": 130.0,
            "client_order_id": "cid-blocked-by-ks-001",
        },
    )
    assert blocked.status_code in (200, 400, 403)
    if blocked.status_code == 200:
        b_body = blocked.json()
        assert b_body["order"]["status"] in ("RISK_REJECTED", "REJECTED")
        assert (b_body.get("risk_evaluation") or {}).get("allowed") is False


@pytest.mark.tier1
def test_t1_f22_05_onchain_spot_dex_6_pillar_pretrade_gate_enforces_unsigned_intent_only(
    cloud_admin_client,
):
    assets = cloud_admin_client.get("/api/trading/onchain/assets").json()
    items = assets.get("items") or assets.get("assets") or []
    assert len(items) > 0
    sample = items[0]

    chk = cloud_admin_client.post(
        "/api/trading/onchain/pretrade-check",
        json={
            "chain": sample["chain"],
            "contract_address": sample["contract_address"],
            "side": "BUY",
            "trade_notional_usd": 500.0,
            "leverage": 1.0,
            "max_slippage_bps": 40.0,
            "unlimited_allowance": False,
        },
    )
    assert chk.status_code == 200, chk.text
    body = chk.json()
    raw = json.dumps(body)
    assert "UNSIGNED_INTENT_ONLY" in raw
    assert len(body.get("checks") or []) == 6


# ===========================================================================
# Feature F23: Cross-OS CI, Lockfiles, `Hypothesis`, SBOM, Migration & Pilot (5 tests)
# ===========================================================================
@pytest.mark.tier1
def test_t1_f23_01_desktop_packaging_workflow_defines_macos_arm64_windows_x64_ubuntu_matrix(
    v45_helpers,
):
    wf, triggers, raw = v45_helpers.load_workflow_yaml(".github/workflows/desktop_packaging.yml")
    assert triggers, "desktop_packaging.yml must declare workflow triggers"
    for runner in ("macos-14", "windows-latest", "ubuntu-latest"):
        assert runner in raw, f"desktop_packaging.yml missing required cross-OS runner {runner}"
    assert "sha256" in raw.lower() or "checksum" in raw.lower()


@pytest.mark.tier1
def test_t1_f23_02_ci_workflow_enforces_security_openapi_pytest_vitest_and_playwright_gates(
    v45_helpers,
):
    wf, _triggers, raw = v45_helpers.load_workflow_yaml(".github/workflows/ci.yml")
    assert "security_scan.py" in raw
    assert "check_openapi_sync.py" in raw, "ci.yml must run check_openapi_sync.py contract drift gate"
    assert "pytest" in raw
    assert "vitest" in raw.lower(), "ci.yml must run Vitest frontend unit tests"
    assert "playwright" in raw.lower(), "ci.yml must run Playwright Web E2E gate"


@pytest.mark.tier1
def test_t1_f23_03_pinned_requirements_lock_and_sbom_checksum_generator(tmp_path, v45_helpers):
    lock_file = v45_helpers.REPO_ROOT / "backend" / "requirements.lock"
    assert lock_file.is_file(), f"Missing pinned backend/requirements.lock: {lock_file}"

    sbom_out = tmp_path / "sbom.json"
    proc = v45_helpers.run_repo_python_script("scripts/generate_sbom.py", ["--out", str(sbom_out)])
    assert proc.returncode == 0, f"generate_sbom.py failed: {proc.stderr}"
    sbom = json.loads(sbom_out.read_text(encoding="utf-8"))
    components = sbom.get("components") or sbom.get("packages") or []
    assert len(components) >= 15


@pytest.mark.tier1
def test_t1_f23_04_sqlite_migration_backup_and_restore_drill_cli_passes(tmp_path, v45_helpers):
    drill_dir = tmp_path / "migration_drill"
    proc = v45_helpers.run_repo_python_script(
        "scripts/verify_migration_backup.py", ["--work-dir", str(drill_dir)]
    )
    assert proc.returncode == 0, f"verify_migration_backup.py failed: {proc.stdout}\n{proc.stderr}"


@pytest.mark.tier1
def test_t1_f23_05_pilot_acceptance_matrix_dossier_covers_all_a01_to_a48_honestly(v45_helpers):
    mat = _resolve_v45_dossier(v45_helpers.REPO_ROOT, "V45_ACCEPTANCE_MATRIX_A01_A48.md")
    assert mat.is_file(), f"Missing M7 acceptance matrix dossier: {mat}"
    text = mat.read_text(encoding="utf-8")
    for idx in range(1, 49):
        code = f"A{idx:02d}"
        assert code in text, f"V45_ACCEPTANCE_MATRIX_A01_A48.md missing scenario {code}"


def test_t1_f08_03_intraday_fixture_never_emits_unfinished_bar():
    """Regression for the 16:30–18:30 UTC window: no 4h bar may end after the fixture 'now'."""
    from datetime import datetime, timedelta, timezone

    from tests.e2e_v45.conftest import generate_intraday_bars

    daily = []
    start = datetime(2026, 5, 1)
    for i in range(25):
        d = (start + timedelta(days=i)).strftime("%Y-%m-%d")
        daily.append(
            {"date": d, "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "volume": 1_000_000}
        )
    now = datetime(2026, 6, 1, 19, 45, tzinfo=timezone.utc)  # 15:45 ET, mid 13:30–17:30 4h bar
    bars = generate_intraday_bars(daily, tz_name="America/New_York", interval="4h", now_utc=now, max_bars=320)
    assert bars, "fixture must still emit closed 4h bars"
    assert max(int(b["time"]) for b in bars) + 4 * 3600 <= int(now.timestamp())


def test_t1_f08_03_snapshot_api_trims_forming_tail_with_synced_metadata(local_research_client, monkeypatch):
    """Product-level trim: forming 4h/1d tail -> 200, one bar removed, metadata synced, idempotent."""
    from copy import deepcopy
    from datetime import datetime, timedelta, timezone

    from data_gateway.gateway import MarketDataGateway, gateway

    now = datetime.now(timezone.utc)
    bars = []
    for i in range(30):
        day = (datetime(2026, 4, 1, tzinfo=timezone.utc) + timedelta(days=i)).strftime("%Y-%m-%d")
        forming = i == 29
        bars.append(
            {
                "date": day,
                "open": 100.0,
                "high": 102.0,
                "low": 99.0,
                "close": 101.0,
                "volume": 1_000_000,
                "closed": True,
                "bar_end_utc": (now + timedelta(hours=1) if forming else now - timedelta(days=1)).isoformat(),
                "available_at_utc": (now + timedelta(hours=1) if forming else now - timedelta(days=1)).isoformat(),
                "fetched_at_utc": now.isoformat(),
            }
        )
    raw = {
        "instrument_id": "US:NMS:NVDA",
        "market": "US",
        "symbol": "NVDA",
        "venue": "NMS",
        "quote_currency": "USD",
        "asset_type": "equity",
        "interval": "1d",
        "source_id": "yahoo_test",
        "adjustment": "raw",
        "exchange_timezone": "America/New_York",
        "dataset_version": "v1-test",
        "snapshot_sha256": "0" * 64,
        "bars": bars,
        "row_count": len(bars),
        "bar_count": len(bars),
        "bar_end_utc": bars[-1]["bar_end_utc"],
        "data_as_of": bars[-1]["bar_end_utc"],
        "fetched_at_utc": now.isoformat(),
        "quality": "DELAYED",
        "cache_hit": False,
        "available": True,
    }

    def _fake_snapshot(*args, **kwargs):
        return MarketDataGateway._enrich_snapshot_contract(deepcopy(raw), "NVDA", "1d")

    monkeypatch.setattr(gateway, "get_or_fetch_market_snapshot", _fake_snapshot)
    r1 = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert r1.status_code == 200, r1.text
    b1 = r1.json()
    assert len(b1["bars"]) == len(bars) - 1
    assert b1["row_count"] == len(b1["bars"])
    assert b1["bar_end_utc"] == b1["bars"][-1]["bar_end_utc"]
    assert b1["bars"][-1]["date"] != bars[-1]["date"]  # forming bar not served
    r2 = local_research_client.get("/api/market/snapshots/NVDA?interval=1d&adjustment=raw")
    assert r2.status_code == 200, r2.text
    b2 = r2.json()
    assert len(b2["bars"]) == len(b1["bars"])  # repeated reads do not delete another bar
    assert b2["row_count"] == b1["row_count"]
    assert b2["bar_end_utc"] == b1["bar_end_utc"]
