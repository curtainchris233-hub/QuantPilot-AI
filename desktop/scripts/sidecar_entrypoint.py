#!/usr/bin/env python3
"""
Frozen & development entrypoint for the QuantPilot AI local research Python sidecar (`quantpilot-local-api`).

Guarantees:
- Calls `multiprocessing.freeze_support()` before importing compute engines (required on Windows/macOS PyInstaller).
- Enforces `RUNTIME_MODE=local_research`, `ENABLE_SCHEDULER=false`, and `DEBUG=false`.
- Refuses any non-loopback `--host` binding (only `127.0.0.1` or `localhost` allowed).
- Supports `--self-check` to verify scientific & API runtime imports cleanly in CI smoke tests.
"""

from __future__ import annotations

import argparse
import importlib
import json
import multiprocessing
import os
import sys
from pathlib import Path

ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})
REQUIRED_MODULES = (
    "fastapi",
    "uvicorn",
    "pydantic",
    "sqlalchemy",
    "numpy",
    "pandas",
    "pyarrow",
    "duckdb",
    "polars",
    "exchange_calendars",
)


def _configure_backend_sys_path() -> Path:
    """Ensure the backend package root is importable in both frozen and repo dev runs."""
    if getattr(sys, "frozen", False):
        meipass = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
        if str(meipass) not in sys.path:
            sys.path.insert(0, str(meipass))
        return meipass

    repo_root = Path(__file__).resolve().parents[2]
    backend_dir = repo_root / "backend"
    if str(backend_dir) not in sys.path:
        sys.path.insert(0, str(backend_dir))
    return backend_dir


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="quantpilot-local-api",
        description="QuantPilot AI Desktop Local Research Python Sidecar",
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("HOST", "127.0.0.1"),
        help="Loopback host to bind (strictly restricted to 127.0.0.1 or localhost).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PORT", "8000")),
        help="TCP port on loopback interface.",
    )
    parser.add_argument(
        "--user-data-dir",
        default=os.environ.get("QUANTPILOT_USER_DATA_DIR", ""),
        help="OS user-data directory for SQLite WAL, partitioned Parquet, logs, and backups.",
    )
    parser.add_argument(
        "--log-level",
        default="warning",
        choices=("critical", "error", "warning", "info", "debug"),
        help="Uvicorn log verbosity.",
    )
    parser.add_argument(
        "--self-check",
        action="store_true",
        help="Verify bundled FastAPI and scientific modules load cleanly and exit 0.",
    )
    parser.add_argument(
        "--version",
        action="store_true",
        help="Print sidecar version metadata JSON and exit 0.",
    )
    return parser.parse_args(argv)


def _run_self_check() -> int:
    versions: dict[str, str] = {}
    missing: list[str] = []
    for mod_name in REQUIRED_MODULES:
        try:
            mod = importlib.import_module(mod_name)
            versions[mod_name] = str(getattr(mod, "__version__", "installed"))
        except Exception as exc:  # pragma: no cover - defensive runtime check
            missing.append(f"{mod_name}: {exc}")

    import main as qp_main  # noqa: E402

    report = {
        "ok": len(missing) == 0 and getattr(qp_main, "app", None) is not None,
        "frozen": bool(getattr(sys, "frozen", False)),
        "python": sys.version.split()[0],
        "runtime_mode": os.environ.get("RUNTIME_MODE", "local_research"),
        "app_title": getattr(qp_main.app, "title", "QuantPilot AI"),
        "route_count": len(getattr(qp_main.app, "routes", [])),
        "modules": versions,
        "missing": missing,
    }
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["ok"] else 1


def main(argv: list[str] | None = None) -> int:
    multiprocessing.freeze_support()
    args = parse_args(argv)

    if args.version:
        print(
            json.dumps(
                {
                    "name": "quantpilot-local-api",
                    "version": "4.5.0",
                    "frozen": bool(getattr(sys, "frozen", False)),
                    "python": sys.version.split()[0],
                }
            )
        )
        return 0

    host = str(args.host or "").strip().lower()
    if host not in ALLOWED_LOOPBACK_HOSTS:
        print(
            f"ERROR: LOOPBACK_ONLY_REQUIRED — refusing non-loopback host {args.host!r}. "
            "Allowed hosts: 127.0.0.1, localhost.",
            file=sys.stderr,
        )
        return 2

    if not (1 <= int(args.port) <= 65535):
        print(f"ERROR: INVALID_PORT — port {args.port!r} out of range 1..65535.", file=sys.stderr)
        return 2

    # Enforce local research runtime invariants before importing backend config/main
    os.environ["RUNTIME_MODE"] = "local_research"
    os.environ["ENABLE_SCHEDULER"] = "false"
    os.environ["DEBUG"] = "false"
    os.environ.setdefault("MPLBACKEND", "Agg")
    os.environ["HOST"] = host
    os.environ["PORT"] = str(args.port)
    if args.user_data_dir:
        os.environ["QUANTPILOT_USER_DATA_DIR"] = str(Path(args.user_data_dir).expanduser().resolve())

    _configure_backend_sys_path()

    if args.self_check:
        if not os.environ.get("QUANTPILOT_USER_DATA_DIR"):
            import tempfile

            with tempfile.TemporaryDirectory(prefix="qp_sidecar_selfcheck_") as tmp_dir:
                os.environ["QUANTPILOT_USER_DATA_DIR"] = tmp_dir
                os.environ.setdefault("LOCAL_SESSION_TOKEN", "qp_selfcheck_" + "0" * 32)
                return _run_self_check()
        return _run_self_check()

    import uvicorn
    import main as qp_main

    uvicorn.run(
        qp_main.app,
        host=host,
        port=int(args.port),
        reload=False,
        log_level=args.log_level,
        access_log=False,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
