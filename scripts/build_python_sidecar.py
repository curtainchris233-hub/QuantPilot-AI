#!/usr/bin/env python3
"""
PyInstaller `one-dir` build orchestrator for QuantPilot AI's local Python research sidecar (`quantpilot-local-api`).

Supports:
  - `--check`: validates Python 3.12+ environment, `backend/quantpilot_local.spec` AST `COLLECT(...)` structure,
    required scientific packages, and entrypoint readiness without requiring PyInstaller to be installed.
  - `--dry-run`: prints the full deterministic build plan as JSON without invoking PyInstaller.
  - Real build mode: invokes PyInstaller `one-dir` build, verifies zero `.env`/`.db`/`vault.key`/`.agents`
    contamination in the output bundle, runs executable `--version` / `--self-check` smoke verification,
    and generates `sidecar-manifest.json` + `SHA256SUMS.txt`.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

REPO_ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE_PATH = REPO_ROOT / "VERSION"
DEFAULT_SPEC_PATH = REPO_ROOT / "backend" / "quantpilot_local.spec"
DEFAULT_ENTRYPOINT_PATH = REPO_ROOT / "desktop" / "scripts" / "sidecar_entrypoint.py"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "desktop" / "resources" / "python-sidecar"
DEFAULT_STRATEGY_MANIFEST_PATH = REPO_ROOT / "backend" / "build" / "strategy_code_manifest.json"
SIDECAR_NAME = "quantpilot-local-api"

REQUIRED_SCIENTIFIC_PACKAGES: Tuple[str, ...] = (
    "fastapi",
    "uvicorn",
    "pydantic",
    "pydantic_settings",
    "sqlalchemy",
    "alembic",
    "numpy",
    "pandas",
    "pyarrow",
    "polars",
    "exchange_calendars",
)

FORBIDDEN_BUNDLE_EXTENSIONS: Tuple[str, ...] = (
    ".db",
    ".db-wal",
    ".db-shm",
    ".sqlite",
    ".sqlite3",
    ".pem",
    ".key",
)


def parse_args(argv: List[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="build_python_sidecar.py",
        description="Build and verify the PyInstaller one-dir QuantPilot local Python research sidecar.",
    )
    parser.add_argument(
        "--spec",
        type=Path,
        default=DEFAULT_SPEC_PATH,
        help="Path to PyInstaller .spec file (default: backend/quantpilot_local.spec).",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_OUTPUT_DIR,
        help="Destination directory for PyInstaller --distpath (default: desktop/resources/python-sidecar).",
    )
    parser.add_argument(
        "--work-dir",
        type=Path,
        default=REPO_ROOT / "backend" / "build" / "pyinstaller_work",
        help="Temporary PyInstaller build work directory.",
    )
    parser.add_argument(
        "--python",
        default=sys.executable,
        help="Python interpreter executable to invoke PyInstaller with (default: current interpreter).",
    )
    parser.add_argument(
        "--manifest-out",
        type=Path,
        default=None,
        help="Optional explicit path for sidecar-manifest.json (defaults to <output-dir>/sidecar-manifest.json).",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Validate spec AST, entrypoint, and required packages without running PyInstaller.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate prerequisites and print the PyInstaller build plan JSON without executing a build.",
    )
    parser.add_argument(
        "--skip-smoke",
        action="store_true",
        help="Skip launching the built sidecar --self-check smoke probe (e.g. during cross-arch packaging).",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Clean existing output/work directories before building.",
    )
    return parser.parse_args(argv)


def read_repo_version() -> str:
    """Read the canonical application semantic version from repository-root VERSION."""
    if not VERSION_FILE_PATH.is_file():
        raise FileNotFoundError(f"Missing repository VERSION file: {VERSION_FILE_PATH}")
    val = VERSION_FILE_PATH.read_text(encoding="utf-8").strip()
    if not val:
        raise ValueError(f"Repository VERSION file is empty: {VERSION_FILE_PATH}")
    return val


def _import_strategy_registry():
    os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
    os.environ.setdefault("ENABLE_SCHEDULER", "false")
    backend_dir = str(REPO_ROOT / "backend")
    if backend_dir not in sys.path:
        sys.path.insert(0, backend_dir)
    from strategy_lab import registry as strategy_registry

    return strategy_registry


def generate_strategy_code_manifest(manifest_path: Path = DEFAULT_STRATEGY_MANIFEST_PATH) -> Dict[str, Any]:
    """Build and write the verified frozen strategy code-hash manifest before PyInstaller runs."""
    strategy_registry = _import_strategy_registry()
    return strategy_registry.write_code_hash_manifest(manifest_path)


def check_strategy_code_manifest_readiness() -> Dict[str, Any]:
    """Verify frozen strategy code-hash manifest generation in memory without touching build files."""
    strategy_registry = _import_strategy_registry()
    manifest = strategy_registry.build_code_hash_manifest()
    return {
        "schema": manifest["schema"],
        "app_version": manifest["app_version"],
        "strategy_count": len(manifest["strategies"]),
        "dependency_count": len(manifest["dependency_files"]),
        "manifest_sha256": manifest["manifest_sha256"],
    }


def validate_spec_file(spec_path: Path) -> Dict[str, Any]:
    """Parse PyInstaller .spec AST and assert one-dir COLLECT(...) bundle invariants."""
    if not spec_path.is_file():
        raise FileNotFoundError(f"Missing PyInstaller spec file: {spec_path}")
    src = spec_path.read_text(encoding="utf-8")
    tree = ast.parse(src, filename=str(spec_path))
    call_names = {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    missing_calls = sorted({"Analysis", "PYZ", "EXE", "COLLECT"} - call_names)
    if missing_calls:
        raise ValueError(f"Spec {spec_path} is missing required one-dir calls: {missing_calls}")
    if SIDECAR_NAME not in src:
        raise ValueError(f"Spec {spec_path} must declare bundle name '{SIDECAR_NAME}'")
    packages = next(
        (set(ast.literal_eval(node.value)) for node in tree.body
         if isinstance(node, ast.Assign) and any(
             isinstance(t, ast.Name) and t.id == "LOCAL_BACKEND_PACKAGES" for t in node.targets
         )),
        set(),
    )
    required = {"api", "quant_core"}
    if missing := required - packages:
        raise ValueError(f"Spec {spec_path} must include {sorted(missing)} in LOCAL_BACKEND_PACKAGES")
    if retired := packages & {"adapters", "onchain", "sync"}:
        raise ValueError(f"Remove retired packages from LOCAL_BACKEND_PACKAGES: {sorted(retired)}")
    runtime_assets = ["VERSION", "strategy_code_manifest.json", "alembic.ini", "env.py", "alembic/versions"]
    for required_asset in runtime_assets:
        if required_asset not in src:
            raise ValueError(f"Spec {spec_path} must bundle runtime asset '{required_asset}'")
    try:
        display_spec_path = spec_path.resolve().relative_to(REPO_ROOT.resolve()).as_posix()
    except ValueError:
        display_spec_path = spec_path.name
    return {
        "spec_path": display_spec_path,
        "mode": "one-dir",
        "bundle_name": SIDECAR_NAME,
        "ast_calls": sorted(call_names & {"Analysis", "PYZ", "EXE", "COLLECT"}),
        "required_local_packages_present": sorted(required),
        "required_runtime_assets_present": runtime_assets,
    }


def check_required_packages() -> Dict[str, Any]:
    """Check whether required API and scientific packages are importable in the active Python env."""
    found: Dict[str, bool] = {}
    missing: List[str] = []
    for pkg in REQUIRED_SCIENTIFIC_PACKAGES:
        available = importlib.util.find_spec(pkg) is not None
        found[pkg] = available
        if not available:
            missing.append(pkg)
    has_pyinstaller = importlib.util.find_spec("PyInstaller") is not None
    return {
        "python_version": platform.python_version(),
        "platform": platform.system().lower(),
        "machine": platform.machine().lower(),
        "packages": found,
        "missing_packages": missing,
        "pyinstaller_installed": has_pyinstaller,
    }


def scan_bundle_for_forbidden_files(bundle_dir: Path) -> List[str]:
    """Return list of relative paths inside bundle_dir that violate zero-secret/zero-DB hygiene."""
    violations: List[str] = []
    if not bundle_dir.is_dir():
        return violations
    for item in sorted(bundle_dir.rglob("*")):
        rel = item.relative_to(bundle_dir).as_posix()
        parts_lower = {p.lower() for p in item.relative_to(bundle_dir).parts}
        if ".agents" in parts_lower:
            violations.append(rel)
            continue
        if not item.is_file():
            continue
        name_lower = item.name.lower()
        if name_lower == "cacert.pem" and "certifi" in parts_lower:
            continue
        if name_lower == ".env" or (name_lower.startswith(".env.") and name_lower != ".env.example"):
            violations.append(rel)
            continue
        if name_lower == "vault.key" or any(name_lower.endswith(ext) for ext in FORBIDDEN_BUNDLE_EXTENSIONS):
            violations.append(rel)
            continue
    return violations


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def write_checksums_and_manifest(
    *,
    bundle_dir: Path,
    manifest_out: Path,
    spec_info: Dict[str, Any],
    exe_path: Path,
    version: str | None = None,
    strategy_code_manifest_sha256: str | None = None,
) -> Dict[str, Any]:
    files = sorted(p for p in bundle_dir.rglob("*") if p.is_file())
    checksum_lines: List[str] = []
    total_bytes = 0
    for f in files:
        rel = f.relative_to(bundle_dir).as_posix()
        digest = sha256_file(f)
        checksum_lines.append(f"{digest}  {rel}")
        total_bytes += f.stat().st_size

    sums_path = bundle_dir.parent / "SHA256SUMS.txt"
    sums_path.write_text("\n".join(checksum_lines) + "\n", encoding="utf-8")

    manifest: Dict[str, Any] = {
        "name": SIDECAR_NAME,
        "version": str(version or read_repo_version()),
        "built_at_utc": datetime.now(timezone.utc).isoformat(),
        "mode": "one-dir",
        "python_version": platform.python_version(),
        "platform": platform.system().lower(),
        "arch": platform.machine().lower(),
        "spec": spec_info,
        "executable": exe_path.relative_to(bundle_dir.parent).as_posix(),
        "executable_sha256": sha256_file(exe_path),
        "file_count": len(files),
        "total_bytes": total_bytes,
        "checksums_file": sums_path.name,
    }
    if strategy_code_manifest_sha256:
        manifest["strategy_code_manifest_sha256"] = strategy_code_manifest_sha256
    manifest_out.parent.mkdir(parents=True, exist_ok=True)
    manifest_out.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def main(argv: List[str] | None = None) -> int:
    args = parse_args(argv)
    spec_path = args.spec.resolve()
    output_dir = args.output_dir.resolve()
    work_dir = args.work_dir.resolve()
    manifest_out = (args.manifest_out or (output_dir / "sidecar-manifest.json")).resolve()

    if not DEFAULT_ENTRYPOINT_PATH.is_file():
        print(f"ERROR: Missing sidecar entrypoint: {DEFAULT_ENTRYPOINT_PATH}", file=sys.stderr)
        return 1

    repo_version = read_repo_version()
    spec_info = validate_spec_file(spec_path)
    env_info = check_required_packages()
    strategy_manifest_info = check_strategy_code_manifest_readiness()

    pyinstaller_cmd = [
        args.python,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--distpath",
        str(output_dir),
        "--workpath",
        str(work_dir),
        str(spec_path),
    ]

    plan = {
        "ok": len(env_info["missing_packages"]) == 0 and strategy_manifest_info["app_version"] == repo_version,
        "version": repo_version,
        "mode": "check" if args.check else ("dry_run" if args.dry_run else "build"),
        "entrypoint": str(DEFAULT_ENTRYPOINT_PATH),
        "spec": spec_info,
        "strategy_code_manifest": strategy_manifest_info,
        "strategy_code_manifest_path": str(DEFAULT_STRATEGY_MANIFEST_PATH),
        "environment": env_info,
        "output_dir": str(output_dir),
        "bundle_dir": str(output_dir / SIDECAR_NAME),
        "manifest_out": str(manifest_out),
        "command": pyinstaller_cmd,
    }

    if args.check or args.dry_run:
        print(json.dumps(plan, indent=2, ensure_ascii=False))
        return 0 if plan["ok"] else 1

    if env_info["missing_packages"]:
        print(
            f"ERROR: Missing required packages in {args.python}: {env_info['missing_packages']}",
            file=sys.stderr,
        )
        return 1

    if not env_info["pyinstaller_installed"]:
        print(
            "ERROR: PyInstaller is not installed in the target Python environment. "
            "Install with `pip install pyinstaller` before building.",
            file=sys.stderr,
        )
        return 1

    if args.clean:
        shutil.rmtree(output_dir / SIDECAR_NAME, ignore_errors=True)
        shutil.rmtree(work_dir, ignore_errors=True)

    output_dir.mkdir(parents=True, exist_ok=True)
    work_dir.mkdir(parents=True, exist_ok=True)

    # Generate verified strategy code-hash manifest right before invoking PyInstaller so the
    # frozen sidecar computes bit-identical strategy code hashes without .py source files.
    generated_strategy_manifest = generate_strategy_code_manifest(DEFAULT_STRATEGY_MANIFEST_PATH)

    proc = subprocess.run(pyinstaller_cmd, cwd=str(REPO_ROOT / "backend"), check=False)
    if proc.returncode != 0:
        print(f"ERROR: PyInstaller build failed with exit code {proc.returncode}", file=sys.stderr)
        return proc.returncode

    bundle_dir = output_dir / SIDECAR_NAME
    exe_name = f"{SIDECAR_NAME}.exe" if platform.system().lower() == "windows" else SIDECAR_NAME
    exe_path = bundle_dir / exe_name
    if not exe_path.is_file():
        print(f"ERROR: Expected one-dir sidecar executable missing at {exe_path}", file=sys.stderr)
        return 1

    violations = scan_bundle_for_forbidden_files(bundle_dir)
    if violations:
        print(f"ERROR: Forbidden secret/DB files detected in sidecar bundle: {violations}", file=sys.stderr)
        return 1

    if not args.skip_smoke:
        ver_smoke = subprocess.run(
            [str(exe_path), "--version"],
            cwd=str(bundle_dir),
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        if ver_smoke.returncode != 0:
            print(
                f"ERROR: Built sidecar --version failed ({ver_smoke.returncode}):\n"
                f"STDOUT: {ver_smoke.stdout}\nSTDERR: {ver_smoke.stderr}",
                file=sys.stderr,
            )
            return 1
        try:
            ver_payload = json.loads(ver_smoke.stdout.strip().splitlines()[-1])
        except Exception as exc:
            print(
                f"ERROR: Built sidecar --version emitted invalid JSON ({exc}): {ver_smoke.stdout!r}",
                file=sys.stderr,
            )
            return 1
        if str(ver_payload.get("version") or "").strip() != repo_version:
            print(
                f"ERROR: Built sidecar --version mismatch: expected {repo_version!r}, "
                f"got {ver_payload.get('version')!r}",
                file=sys.stderr,
            )
            return 1

        smoke = subprocess.run(
            [str(exe_path), "--self-check"],
            cwd=str(bundle_dir),
            capture_output=True,
            text=True,
            timeout=180,
            check=False,
        )
        if smoke.returncode != 0:
            print(
                f"ERROR: Built sidecar --self-check failed ({smoke.returncode}):\n"
                f"STDOUT: {smoke.stdout}\nSTDERR: {smoke.stderr}",
                file=sys.stderr,
            )
            return 1

    manifest = write_checksums_and_manifest(
        bundle_dir=bundle_dir,
        manifest_out=manifest_out,
        spec_info=spec_info,
        exe_path=exe_path,
        version=repo_version,
        strategy_code_manifest_sha256=str(generated_strategy_manifest["manifest_sha256"]),
    )
    print(json.dumps(manifest, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
