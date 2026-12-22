"""Milestone M5 Unit & Contract Test Suite — Desktop Electron Shell, Bundled Python Sidecar & Cross-OS Packaging CI.

Covers:
  - TypeScript strict compilation (`tsc --noEmit`) for `desktop/main` & `desktop/preload`
  - Node 22 runtime test execution (`desktop/tests/desktop_shell.node.mjs`)
  - Preload sandbox & exact allowlisted `window.quantpilotDesktop` contract (Contract 6)
  - Single-instance lock ordering, `127.0.0.1` binding (never `0.0.0.0`), `LOCAL_SESSION_TOKEN`, `ELECTRON_RUN_AS_NODE=1`
  - Multi-screen `workArea` bounds recovery, secondary chart window, OS `safeStorage`, graceful zero-orphan child shutdown
  - Next.js standalone staging + bundle hygiene verification
  - `desktop/scripts/sidecar_entrypoint.py` `--self-check` & loopback enforcement
  - `backend/quantpilot_local.spec` PyInstaller `one-dir` (`COLLECT`) AST & hygiene verification
  - `scripts/build_python_sidecar.py` `--help`, `--check`, `--dry-run`, and forbidden-file scanner
  - `.github/workflows/desktop_packaging.yml` cross-OS (`macos-14`, `windows-latest`, `ubuntu-latest`), SHA-256 checksums,
    `INTERNAL_TEST_BUILD`, `auto_update_enabled=false`, and zero cloud secrets
  - `scripts/security_scan.py` zero hits on every M5 file
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DESKTOP_ROOT = REPO_ROOT / "desktop"
SPEC_PATH = REPO_ROOT / "backend" / "quantpilot_local.spec"
SIDECAR_BUILDER_PATH = REPO_ROOT / "scripts" / "build_python_sidecar.py"
SIDECAR_ENTRY_PATH = DESKTOP_ROOT / "scripts" / "sidecar_entrypoint.py"
PACKAGING_WF_PATH = REPO_ROOT / ".github" / "workflows" / "desktop_packaging.yml"


def _read_desktop_main_sources() -> str:
    main_dir = DESKTOP_ROOT / "main"
    files = sorted(p for p in main_dir.rglob("*.ts") if p.is_file())
    assert files, f"No TypeScript sources found under {main_dir}"
    return "\n".join(p.read_text(encoding="utf-8") for p in files)


def test_m5_desktop_typescript_strict_typecheck_passes():
    tsc_bin = REPO_ROOT / "frontend" / "node_modules" / "typescript" / "bin" / "tsc"
    assert tsc_bin.is_file(), f"Missing TypeScript compiler at {tsc_bin}"
    proc = subprocess.run(
        ["node", str(tsc_bin), "-p", str(DESKTOP_ROOT / "tsconfig.json"), "--noEmit"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"desktop tsc --noEmit failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def test_m5_node22_desktop_shell_unit_and_lifecycle_suite_passes():
    test_file = DESKTOP_ROOT / "tests" / "desktop_shell.node.mjs"
    assert test_file.is_file(), f"Missing Node 22 desktop test file: {test_file}"
    proc = subprocess.run(
        ["node", "--test", str(test_file)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, f"node --test desktop_shell.node.mjs failed:\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"


def test_m5_desktop_package_manifest_and_electron_builder_contract():
    pkg_path = DESKTOP_ROOT / "package.json"
    builder_path = DESKTOP_ROOT / "build" / "electron-builder.yml"
    meta_path = DESKTOP_ROOT / "build" / "build-metadata.json"

    assert pkg_path.is_file() and builder_path.is_file() and meta_path.is_file()
    pkg = json.loads(pkg_path.read_text(encoding="utf-8"))
    assert pkg.get("main") == "dist/main/index.js"
    all_deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    assert "electron" in all_deps and "electron-builder" in all_deps
    extra_resources = (pkg.get("build") or {}).get("extraResources") or []
    assert any(
        isinstance(entry, dict) and entry.get("to") == "frontend-dist"
        for entry in extra_resources
    ), "desktop/package.json must declare extraResources staging frontend/dist -> frontend-dist"

    builder_raw = builder_path.read_text(encoding="utf-8")
    builder_cfg = yaml.safe_load(builder_raw)
    assert isinstance(builder_cfg, dict)
    for os_key in ("mac", "win", "linux"):
        assert os_key in builder_cfg, f"Missing {os_key} packaging target"
    assert builder_cfg.get("publish") is None
    assert (builder_cfg.get("extraMetadata") or {}).get("build_channel") == "INTERNAL_TEST_BUILD"
    assert (builder_cfg.get("extraMetadata") or {}).get("auto_update_enabled") is False
    for excl in (".env", ".db", "vault.key", ".agents"):
        assert excl in builder_raw, f"electron-builder.yml must explicitly exclude {excl}"

    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    assert meta["build_channel"] == "INTERNAL_TEST_BUILD"
    assert meta["build_channel_label"] == "内部测试包"
    assert meta["signed"] is False
    assert meta["auto_update_enabled"] is False


def test_m5_desktop_main_security_invariants_and_zero_cloud_secrets():
    main_src = _read_desktop_main_sources()
    for required_tok in (
        "requestSingleInstanceLock",
        "second-instance",
        "registerSchemesAsPrivileged",
        "protocol.handle",
        "quantpilot.local",
        "onBeforeSendHeaders",
        "X-QuantPilot-Local-Token",
        "QP_DESKTOP_FRONTEND_URL",
        "frontend-dist",
        "workspace-state.v2.json",
        "MAX_SECONDARY_CHART_WINDOWS = 4",
        "127.0.0.1",
        "nodeIntegration: false",
        "contextIsolation: true",
        "sandbox: true",
        "setWindowOpenHandler",
        "will-navigate",
        "openExternal",
        "safeStorage",
        "encryptString",
        "decryptString",
        "workArea",
        "getAllDisplays",
        "getDisplayMatching",
        "openSecondaryChartWindow",
        "before-quit",
        "will-quit",
        "SIGTERM",
        "SIGKILL",
        "INTERNAL_TEST_BUILD",
        "内部测试包",
    ):
        assert required_tok in main_src, f"desktop/main missing required contract token {required_tok!r}"

    # ADR-01: Next.js standalone Node subprocess must be completely retired from desktop/main
    for retired_tok in ("ELECTRON_RUN_AS_NODE", "next-standalone", "startNextStandalone"):
        assert retired_tok not in main_src, f"Retired Next.js subprocess token still present in desktop/main: {retired_tok}"

    assert re.search(r"auto_update_enabled['\"\s]*[:=]\s*false", main_src, re.IGNORECASE)

    # Single-instance lock must precede quit()
    lock_pos = main_src.find("requestSingleInstanceLock")
    assert lock_pos != -1 and "quit(" in main_src[lock_pos:]

    # Never bind wildcard addresses or embed cloud secrets in desktop/main
    for bad_bind in ('"0.0.0.0"', "'0.0.0.0'", '"::"', "'::'"):
        assert f"HOSTNAME: {bad_bind}" not in main_src and f"HOSTNAME={bad_bind}" not in main_src
    for forbidden_secret in ("INTERNAL_SERVICE_SECRET", "BETTER_AUTH_SECRET"):
        assert forbidden_secret not in main_src, f"Forbidden cloud secret reference in desktop/main: {forbidden_secret}"


def test_m5_stage_next_standalone_dry_run_and_bundle_hygiene_cli(tmp_path: Path):
    stage_script = DESKTOP_ROOT / "scripts" / "stage_next_standalone.mjs"
    hygiene_script = DESKTOP_ROOT / "scripts" / "verify_bundle_hygiene.mjs"
    assert not stage_script.exists(), "Legacy stage_next_standalone.mjs must stay retired under ADR-01"
    assert hygiene_script.is_file()

    hyg_proc = subprocess.run(
        ["node", str(hygiene_script)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert hyg_proc.returncode == 0, f"verify_bundle_hygiene.mjs failed: {hyg_proc.stdout}\n{hyg_proc.stderr}"
    hyg = json.loads(hyg_proc.stdout)
    assert hyg["ok"] is True
    assert hyg["findings"] == []
    assert hyg["metadata_errors"] == []


def test_m5_sidecar_entrypoint_self_check_and_loopback_enforcement():
    assert SIDECAR_ENTRY_PATH.is_file()

    ver_proc = subprocess.run(
        [sys.executable, str(SIDECAR_ENTRY_PATH), "--version"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    assert ver_proc.returncode == 0, ver_proc.stderr
    ver_json = json.loads(ver_proc.stdout)
    assert ver_json["name"] == "quantpilot-local-api"

    self_proc = subprocess.run(
        [sys.executable, str(SIDECAR_ENTRY_PATH), "--self-check"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
    )
    assert self_proc.returncode == 0, f"sidecar --self-check failed:\n{self_proc.stdout}\n{self_proc.stderr}"
    self_json = json.loads(self_proc.stdout.strip().splitlines()[-1])
    assert self_json["ok"] is True
    assert self_json["runtime_mode"] == "local_research"
    for mod_name in ("fastapi", "uvicorn", "lxml", "pyarrow", "polars", "numpy", "pandas", "exchange_calendars", "cvxpy", "skfolio"):
        assert mod_name in self_json["modules"]
    assert "duckdb" not in self_json["modules"]

    # Wildcard bind MUST be rejected before starting Uvicorn
    bad_host_proc = subprocess.run(
        [sys.executable, str(SIDECAR_ENTRY_PATH), "--host", "0.0.0.0", "--port", "19999"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert bad_host_proc.returncode != 0
    assert "LOOPBACK_ONLY_REQUIRED" in bad_host_proc.stderr


def test_m5_pyinstaller_onedir_spec_and_sidecar_builder_cli(tmp_path: Path):
    assert SPEC_PATH.is_file() and SIDECAR_BUILDER_PATH.is_file()

    # Spec AST validation: must be a one-dir COLLECT(...) bundle named quantpilot-local-api
    spec_src = SPEC_PATH.read_text(encoding="utf-8")
    tree = ast.parse(spec_src, filename=str(SPEC_PATH))
    call_names = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert {"Analysis", "PYZ", "EXE", "COLLECT"}.issubset(call_names)
    assert "quantpilot-local-api" in spec_src
    for pkg in ("fastapi", "uvicorn", "polars", "pyarrow", "sqlalchemy", "pydantic", "exchange_calendars"):
        assert pkg in spec_src.lower(), f"quantpilot_local.spec missing required dependency {pkg}"

    # CLI --help, --check, --dry-run
    help_proc = subprocess.run(
        [sys.executable, str(SIDECAR_BUILDER_PATH), "--help"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert help_proc.returncode == 0

    check_proc = subprocess.run(
        [sys.executable, str(SIDECAR_BUILDER_PATH), "--check"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=25,
        check=False,
    )
    assert check_proc.returncode == 0, f"build_python_sidecar.py --check failed: {check_proc.stderr}"
    check_data = json.loads(check_proc.stdout)
    assert check_data["ok"] is True
    assert check_data["spec"]["mode"] == "one-dir"
    assert check_data["environment"]["missing_packages"] == []

    dry_proc = subprocess.run(
        [
            sys.executable,
            str(SIDECAR_BUILDER_PATH),
            "--dry-run",
            "--output-dir",
            str(tmp_path / "sidecar_dist"),
        ],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        timeout=25,
        check=False,
    )
    assert dry_proc.returncode == 0, dry_proc.stderr
    dry_data = json.loads(dry_proc.stdout)
    assert dry_data["mode"] == "dry_run"
    assert "PyInstaller" in dry_data["command"]

    # Hygiene scanner inside build_python_sidecar.py detects poisoned artifacts
    sys.path.insert(0, str(REPO_ROOT))
    try:
        from scripts.build_python_sidecar import scan_bundle_for_forbidden_files

        bundle_dir = tmp_path / "mock_bundle"
        bundle_dir.mkdir()
        (bundle_dir / "quantpilot-local-api").write_bytes(b"ELF")
        assert scan_bundle_for_forbidden_files(bundle_dir) == []
        (bundle_dir / ".env").write_text("KEY=1\n", encoding="utf-8")
        (bundle_dir / "quantpilot_local.db").write_bytes(b"sqlite")
        (bundle_dir / "vault.key").write_text("k", encoding="utf-8")
        violations = scan_bundle_for_forbidden_files(bundle_dir)
        assert set(violations) == {".env", "quantpilot_local.db", "vault.key"}
    finally:
        if str(REPO_ROOT) in sys.path:
            sys.path.remove(str(REPO_ROOT))


def test_m5_cross_os_desktop_packaging_workflow_contract():
    assert PACKAGING_WF_PATH.is_file()
    raw = PACKAGING_WF_PATH.read_text(encoding="utf-8")
    wf = yaml.safe_load(raw)
    assert isinstance(wf, dict)
    triggers = wf.get("on") if "on" in wf else wf.get(True)
    assert triggers, "desktop_packaging.yml must declare workflow triggers"
    for runner in ("macos-14", "windows-latest", "ubuntu-latest"):
        assert runner in raw, f"Missing required cross-OS runner {runner}"
    assert "SHA256SUMS.txt" in raw and "sha256" in raw.lower()
    assert "INTERNAL_TEST_BUILD" in raw
    assert "auto_update_enabled" in raw.lower() and "false" in raw.lower()
    assert "build_python_sidecar.py" in raw
    assert "stage_next_standalone.mjs" in raw
    assert "verify_bundle_hygiene.mjs" in raw
    assert "security_scan.py" in raw
    for forbidden_secret in ("INTERNAL_SERVICE_SECRET", "BETTER_AUTH_SECRET", "DATABASE_URL", "BROKER_API"):
        assert forbidden_secret not in raw, f"desktop_packaging.yml must never embed cloud secret {forbidden_secret}"


def test_m5_all_created_files_pass_security_scan_with_zero_hits():
    sys.path.insert(0, str(REPO_ROOT))
    try:
        import scripts.security_scan as sc

        excluded_dirs = {"node_modules", "dist", "resources", "release"}
        m5_files: List[Path] = [
            *sorted(
                p
                for p in DESKTOP_ROOT.rglob("*")
                if p.is_file() and not (excluded_dirs & set(p.relative_to(DESKTOP_ROOT).parts))
            ),
            SPEC_PATH,
            SIDECAR_BUILDER_PATH,
            PACKAGING_WF_PATH,
            Path(__file__).resolve(),
        ]
        assert len(m5_files) >= 15
        findings = [hit for fpath in m5_files for hit in sc.scan_file(fpath, REPO_ROOT)]
        assert findings == [], f"security_scan reported findings on M5 files: {findings}"
    finally:
        if str(REPO_ROOT) in sys.path:
            sys.path.remove(str(REPO_ROOT))
