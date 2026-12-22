# -*- mode: python ; coding: utf-8 -*-
"""
PyInstaller `one-dir` specification for the QuantPilot AI local research Python sidecar (`quantpilot-local-api`).

Bundles FastAPI, Uvicorn, Polars 2.2, PyArrow, NumPy, Pandas, SQLAlchemy, Pydantic,
exchange_calendars, SciPy, scikit-learn, skfolio, cvxpy, clarabel, LightGBM, lxml (required by yfinance 1.8.0),
and local backend research packages without embedding DuckDB, Plotly, Pillow, boto3/botocore,
psycopg2, redis, quantstats, ta, opentelemetry.sdk, `.env`, SQLite `.db`, `vault.key`, or cloud secrets (ADR-06 / ADR-07).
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

SLIMMABLE_DEV_EXTENSIONS = (
    ".pyx",
    ".pxd",
    ".pxi",
    ".h",
    ".hpp",
    ".a",
)

UNUSED_PYARROW_SHARED_LIB_PREFIXES = (
    "libarrow_flight",
    "arrow_flight",
    "libarrow_python_flight",
    "arrow_python_flight",
    "libarrow_s3",
    "arrow_s3",
    "libarrow_python_parquet_encryption",
    "arrow_python_parquet_encryption",
)

UNUSED_PYARROW_EXT_PREFIXES = (
    "_flight",
    "_orc",
    "_dataset_orc",
    "_gcsfs",
    "_azurefs",
    "_hdfs",
    "_s3fs",
    "_substrait",
    "_pyarrow_cpp_tests",
    "_parquet_encryption",
    "_dataset_parquet_encryption",
)

UNUSED_PYARROW_SUBMODULE_PREFIXES = (
    "pyarrow.tests",
    "pyarrow.flight",
    "pyarrow._flight",
    "pyarrow.orc",
    "pyarrow._orc",
    "pyarrow._dataset_orc",
    "pyarrow._gcsfs",
    "pyarrow._azurefs",
    "pyarrow._hdfs",
    "pyarrow._s3fs",
    "pyarrow.substrait",
    "pyarrow._substrait",
    "pyarrow._pyarrow_cpp_tests",
    "pyarrow._parquet_encryption",
    "pyarrow._dataset_parquet_encryption",
)


def _is_slimmable_bundle_entry(dest_path: str, src_path: str) -> bool:
    """Strip compile-time headers, Cython sources, unit tests, and unused PyArrow Flight/cloud/ORC extensions.

    Explicitly preserves PyArrow core runtime shared libraries (`libarrow`, `libarrow_compute`,
    `libarrow_dataset`, `libarrow_acero`, `libparquet`, `libarrow_python`, `libarrow_substrait`)
    and core extensions (`_parquet`, `_compute`, `_dataset`, `_dataset_parquet`, `_fs`, `_csv`,
    `_json`, `_acero`, `lib`).
    """
    norm_dest = dest_path.replace("\\", "/").lower()
    norm_src = src_path.replace("\\", "/").lower()
    parts_dest = [p for p in norm_dest.split("/") if p]
    parts_src = [p for p in norm_src.split("/") if p]
    base_dest = Path(dest_path).name.lower()
    base_src = Path(src_path).name.lower()

    if "tests" in parts_dest or "tests" in parts_src:
        return True
    if (
        "pyarrow/include/" in norm_dest
        or "pyarrow/includes/" in norm_dest
        or "pyarrow/include/" in norm_src
        or "pyarrow/includes/" in norm_src
    ):
        return True
    if base_dest.endswith(SLIMMABLE_DEV_EXTENSIONS) or base_src.endswith(SLIMMABLE_DEV_EXTENSIONS):
        return True
    if any(
        base_dest.startswith(pfx) or base_src.startswith(pfx)
        for pfx in UNUSED_PYARROW_SHARED_LIB_PREFIXES
    ):
        return True
    if "pyarrow" in parts_dest or "pyarrow" in parts_src:
        for pfx in UNUSED_PYARROW_EXT_PREFIXES:
            if (
                base_dest == pfx
                or base_src == pfx
                or base_dest.startswith((f"{pfx}.", f"{pfx}_"))
                or base_src.startswith((f"{pfx}.", f"{pfx}_"))
            ):
                return True
    return False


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
        mods = list(collect_submodules(pkg))
        if pkg == "pyarrow":
            mods = [
                m
                for m in mods
                if not any(
                    m == pfx or m.startswith(f"{pfx}.")
                    for pfx in UNUSED_PYARROW_SUBMODULE_PREFIXES
                )
            ]
        return mods
    except Exception:
        return [pkg]


def _safe_collect_data_files(pkg: str) -> list[tuple[str, str]]:
    try:
        return [
            entry
            for entry in collect_data_files(pkg)
            if not _is_forbidden_bundle_entry(entry[1], entry[0])
            and not _is_slimmable_bundle_entry(entry[1], entry[0])
        ]
    except Exception:
        return []


def _safe_collect_dynamic_libs(pkg: str) -> list[tuple[str, str]]:
    try:
        return [
            entry
            for entry in collect_dynamic_libs(pkg)
            if not _is_slimmable_bundle_entry(entry[1], entry[0])
        ]
    except Exception:
        return []


LOCAL_BACKEND_PACKAGES = (
    "api",
    "backtest",
    "data_gateway",
    "decision",
    "engine",
    "factor_lab",
    "intelligence",
    "jobs",
    "library",
    "ml",
    "models",
    "observability",
    "orderflow",
    "quant_core",
    "quant_engine",
    "research",
    "schemas",
    "scoring",
    "security",
    "sentinel",
    "services",
    "storage",
    "strategy_lab",
    "strategy_spec",
    "trading",
    "trend",
    "vps",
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
    "alembic.ddl.sqlite",
    "sqlite3",
    "pyarrow",
    "polars",
    "numpy",
    "numpy.testing",
    "pandas",
    "scipy",
    "scipy._external",
    "sklearn",
    "skfolio",
    "cvxpy",
    "clarabel",
    "lightgbm",
    "exchange_calendars",
    "tzdata",
    "cryptography",
    "httpx",
    "requests",
    "yfinance",
    "lxml",
    "lxml.etree",
    "lxml.html",
    "multipart",
    "python_multipart",
    "dateutil",
]

hiddenimports: list[str] = list(CORE_THIRD_PARTY_HIDDEN_IMPORTS)
for pkg in (
    "uvicorn",
    "pydantic",
    "pydantic_settings",
    "sqlalchemy",
    "pyarrow",
    "polars",
    "exchange_calendars",
    "scipy._external",
    "skfolio",
    "cvxpy",
    "clarabel",
    "lxml",
):
    hiddenimports.extend(_safe_collect_submodules(pkg))

for local_pkg in LOCAL_BACKEND_PACKAGES:
    if (SPEC_DIR / local_pkg).is_dir():
        hiddenimports.extend(_safe_collect_submodules(local_pkg))

datas: list[tuple[str, str]] = []
# Alembic loads its environment and linear revisions from disk during SQLite startup.
datas.append((str(SPEC_DIR / "alembic.ini"), "."))
datas.append((str(SPEC_DIR / "alembic" / "env.py"), "alembic"))
for _revision in sorted((SPEC_DIR / "alembic" / "versions").glob("*.py")):
    datas.append((str(_revision), "alembic/versions"))
for data_pkg in ("exchange_calendars", "tzdata", "pyarrow", "polars", "lightgbm", "certifi", "skfolio", "cvxpy", "clarabel", "lxml"):
    datas.extend(_safe_collect_data_files(data_pkg))
# Python 3.12+ cvxpy/utilities/warn.py calls os.listdir(os.path.dirname(cvxpy.__file__)) at import time.
# Collecting cvxpy's non-test .py entries ensures _internal/cvxpy exists cleanly in frozen one-dir bundles.
try:
    for _src_p, _dst_p in collect_data_files("cvxpy", include_py_files=True):
        if "/tests" not in _src_p.replace("\\", "/") and not _is_forbidden_bundle_entry(_dst_p, _src_p):
            datas.append((_src_p, _dst_p))
except Exception:
    pass
_version_file = REPO_ROOT / "VERSION"
if not _version_file.is_file():
    raise FileNotFoundError(f"Missing repository VERSION file: {_version_file}")
datas.append((str(_version_file), "."))
_strategy_code_manifest = SPEC_DIR / "build" / "strategy_code_manifest.json"
import os as _os
import sys as _sys

_os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
_os.environ.setdefault("ENABLE_SCHEDULER", "false")
if str(SPEC_DIR) not in _sys.path:
    _sys.path.insert(0, str(SPEC_DIR))
from strategy_lab.registry import write_code_hash_manifest as _write_code_hash_manifest

_write_code_hash_manifest(_strategy_code_manifest)
datas.append((str(_strategy_code_manifest), "."))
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
for bin_pkg in ("pyarrow", "polars", "numpy", "scipy", "lightgbm", "cryptography", "clarabel", "lxml"):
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
    # ADR-06 / ADR-07 sidecar slimming: retire DuckDB and unused cloud/charting libs.
    # IMPORTANT: Explicitly KEEP `lxml` (hard runtime dependency of `yfinance 1.8.0`),
    # `opentelemetry` API stubs (unconditionally imported by `fastapi 0.165+`),
    # `polars`, `pyarrow`, `skfolio`, `cvxpy`, and `clarabel`.
    excludes=[
        "duckdb",
        "plotly",
        "PIL",
        "Pillow",
        "botocore",
        "boto3",
        "psycopg2",
        "redis",
        "quantstats",
        "ta",
        "opentelemetry.sdk",
        "opentelemetry.exporter",
        "pytest",
        "_pytest",
        "hypothesis",
        "tkinter",
        "_tkinter",
        "IPython",
        "jupyter",
        "notebook",
        "matplotlib",
        "seaborn",
        *UNUSED_PYARROW_SUBMODULE_PREFIXES,
    ],
    noarchive=False,
    optimize=0,
)

# Defense-in-depth: strip any secret, .env, SQLite DB, dev headers/tests, or unused Arrow Flight/cloud libs
a.binaries = [
    entry
    for entry in a.binaries
    if not _is_forbidden_bundle_entry(entry[0], entry[1])
    and not _is_slimmable_bundle_entry(entry[0], entry[1])
]
a.datas = [
    entry
    for entry in a.datas
    if not _is_forbidden_bundle_entry(entry[0], entry[1])
    and not _is_slimmable_bundle_entry(entry[0], entry[1])
]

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
