# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller `one-dir` specification for the QuantPilot AI local research Python sidecar (`quantpilot-local-api`).

Bundles FastAPI, Uvicorn, DuckDB, PyArrow, Polars, NumPy, Pandas, SQLAlchemy, Pydantic,
exchange_calendars, SciPy, scikit-learn, LightGBM, and local backend research packages
without embedding any `.env`, SQLite `.db`, `vault.key`, or cloud secrets.
"""

from __future__ import annotations

from pathlib import Path
from PyInstaller.utils.hooks import (
    collect_data_files,
    collect_dynamic_libs,
    collect_submodules,
)

SPEC_DIR = Path(SPECPATH).resolve()  # type: ignore[name-defined]  # noqa: F821
REPO_ROOT = SPEC_DIR.parent
ENTRYPOINT = REPO_ROOT / "desktop" / "scripts" / "sidecar_entrypoint.py"

FORBIDDEN_EXTENSIONS = (
    ".db",
    ".db-wal",
    ".db-shm",
    ".sqlite",
    ".sqlite3",
    ".pem",
    ".key",
)


def _is_forbidden_bundle_entry(dest_path: str, src_path: str) -> bool:
    norm_dest = dest_path.replace("\\", "/").lower()
    norm_src = src_path.replace("\\", "/").lower()
    base_src = Path(src_path).name.lower()
    # Allow Mozilla's public root CA certificate bundle shipped inside certifi
    if base_src == "cacert.pem" and ("certifi/" in norm_src or "certifi/" in norm_dest):
        return False
    if base_src == ".env" or (base_src.startswith(".env.") and base_src != ".env.example"):
        return True
    if base_src == "vault.key":
        return True
    if "/.agents/" in f"/{norm_src}/" or "/.agents/" in f"/{norm_dest}/":
        return True
    if "backend/data/" in norm_src or "backend/data/" in norm_dest:
        return True
    if any(base_src.endswith(ext) for ext in FORBIDDEN_EXTENSIONS):
        return True
    return False


def _safe_collect_submodules(pkg: str) -> list[str]:
    try:
        return list(collect_submodules(pkg))
    except Exception:
        return [pkg]


def _safe_collect_data_files(pkg: str) -> list[tuple[str, str]]:
    try:
        return [
            entry
            for entry in collect_data_files(pkg)
            if not _is_forbidden_bundle_entry(entry[1], entry[0])
        ]
    except Exception:
        return []


def _safe_collect_dynamic_libs(pkg: str) -> list[tuple[str, str]]:
    try:
        return list(collect_dynamic_libs(pkg))
    except Exception:
        return []


LOCAL_BACKEND_PACKAGES = (
    "api",
    "backtest",
    "data_gateway",
    "decision",
    "engine",
    "intelligence",
    "jobs",
    "library",
    "ml",
    "models",
    "observability",
    "onchain",
    "orderflow",
    "research",
    "schemas",
    "scoring",
    "security",
    "sentinel",
    "services",
    "storage",
    "strategy_lab",
    "sync",
    "trading",
    "trend",
)

CORE_THIRD_PARTY_HIDDEN_IMPORTS = [
    "fastapi",
    "starlette",
    "uvicorn",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.http.httptools_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "pydantic",
    "pydantic_settings",
    "sqlalchemy",
    "sqlalchemy.dialects.sqlite",
    "sqlite3",
    "duckdb",
    "pyarrow",
    "polars",
    "numpy",
    "numpy.testing",
    "pandas",
    "scipy",
    "scipy._external",
    "sklearn",
    "lightgbm",
    "exchange_calendars",
    "tzdata",
    "cryptography",
    "httpx",
    "requests",
    "multipart",
    "python_multipart",
    "ta",
    "quantstats",
    "dateutil",
    "opentelemetry",
    "opentelemetry.trace",
    "opentelemetry.sdk",
    "opentelemetry.sdk.trace",
]

hiddenimports: list[str] = list(CORE_THIRD_PARTY_HIDDEN_IMPORTS)
for pkg in (
    "uvicorn",
    "pydantic",
    "pydantic_settings",
    "sqlalchemy",
    "pyarrow",
    "polars",
    "duckdb",
    "exchange_calendars",
    "opentelemetry",
    "scipy._external",
):
    hiddenimports.extend(_safe_collect_submodules(pkg))

for local_pkg in LOCAL_BACKEND_PACKAGES:
    if (SPEC_DIR / local_pkg).is_dir():
        hiddenimports.extend(_safe_collect_submodules(local_pkg))

datas: list[tuple[str, str]] = []
for data_pkg in ("exchange_calendars", "tzdata", "pyarrow", "duckdb", "polars", "lightgbm", "certifi"):
    datas.extend(_safe_collect_data_files(data_pkg))
_watchlist_catalog = SPEC_DIR / "intelligence" / "default_watchlist_catalog.json"
if _watchlist_catalog.is_file():
    datas.append((str(_watchlist_catalog), "intelligence"))
for _lib_sub in ("strategies", "indicators"):
    _lib_dir = SPEC_DIR / "library" / _lib_sub
    if _lib_dir.is_dir():
        for _lib_file in sorted(_lib_dir.iterdir()):
            if _lib_file.is_file() and _lib_file.suffix in (".py", ".json"):
                datas.append((str(_lib_file), f"library/{_lib_sub}"))

binaries: list[tuple[str, str]] = []
for bin_pkg in ("duckdb", "pyarrow", "polars", "numpy", "scipy", "lightgbm", "cryptography"):
    binaries.extend(_safe_collect_dynamic_libs(bin_pkg))

# Deduplicate hiddenimports deterministically
hiddenimports = sorted(set(hiddenimports))

a = Analysis(  # type: ignore[name-defined]  # noqa: F821
    [str(ENTRYPOINT)],
    pathex=[str(SPEC_DIR)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "pytest",
        "_pytest",
        "hypothesis",
        "tkinter",
        "_tkinter",
        "IPython",
        "jupyter",
        "notebook",
    ],
    noarchive=False,
    optimize=0,
)

# Defense-in-depth: strip any secret, .env, or SQLite DB artifacts from collected datas
a.datas = [entry for entry in a.datas if not _is_forbidden_bundle_entry(entry[0], entry[1])]

pyz = PYZ(a.pure)  # type: ignore[name-defined]  # noqa: F821

exe = EXE(  # type: ignore[name-defined]  # noqa: F821
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="quantpilot-local-api",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(  # type: ignore[name-defined]  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="quantpilot-local-api",
)
