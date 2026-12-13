"""Fail-fast runtime checks for the Python process that executes research backtests.

The API process and the isolated strategy worker can have different Python
environments in production.  Importing NumPy in the API process is therefore
not enough evidence that a requested backtest can actually execute.  This
module probes the same interpreter in a clean, credential-free child process
before any expensive market-data work starts.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional


PROBE_TIMEOUT_SEC = 8.0
PROBE_CACHE_TTL_SEC = 30.0

_PROBE_ARGS = (sys.executable, "-P", "-B", "-c")

_PROBE_CODE = r"""
import json
import platform
import sys

mods = {}
for name in ("numpy", "pandas"):
    try:
        mod = __import__(name)
        mods[name] = {
            "available": True,
            "version": str(getattr(mod, "__version__", "unknown")),
        }
    except Exception as exc:
        mods[name] = {
            "available": False,
            "error_type": type(exc).__name__,
        }

print(json.dumps({
    "python_version": platform.python_version(),
    "implementation": platform.python_implementation(),
    "dependencies": mods,
}, ensure_ascii=True))
"""


class BacktestRuntimeError(RuntimeError):
    """A dependency/runtime failure that must block a research backtest."""

    code = "BACKTEST_RUNTIME_UNAVAILABLE"

    def __init__(self, health: Dict[str, Any]):
        self.health = health
        missing = ", ".join(health.get("missing_dependencies") or [])
        if missing:
            message = f"回测运行环境缺少必要组件：{missing}。已阻止生成任何结果。"
        else:
            message = str(
                health.get("message_zh")
                or "回测运行环境不可用。已阻止生成任何结果。"
            )
        super().__init__(message)


def _clean_env() -> Dict[str, str]:
    """Return a credential-free environment that preserves interpreter package paths."""
    out: Dict[str, str] = {
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
    }
    package_paths = []
    seen = set()
    for entry in sys.path:
        if not entry:
            continue
        absolute = os.path.abspath(entry)
        if absolute in seen or not os.path.isdir(absolute):
            continue
        seen.add(absolute)
        package_paths.append(absolute)
    if package_paths:
        out["PYTHONPATH"] = os.pathsep.join(package_paths)
    for key in ("PATH", "HOME", "TMPDIR", "SYSTEMROOT", "LANG", "LC_ALL"):
        if key in os.environ:
            out[key] = os.environ[key]
    return out


def _build_probe_command() -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--probe-backtest-runtime"]
    return [*_PROBE_ARGS, _PROBE_CODE]


def _probe_uncached() -> Dict[str, Any]:
    checked_at = datetime.now(timezone.utc).isoformat()
    base: Dict[str, Any] = {
        "status": "UNAVAILABLE",
        "ready": False,
        "checked_at_utc": checked_at,
        "cache_ttl_sec": int(PROBE_CACHE_TTL_SEC),
        "dependencies": {},
        "missing_dependencies": [],
        "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
    }
    try:
        proc = subprocess.run(
            _build_probe_command(),
            cwd=tempfile.gettempdir(),
            env=_clean_env(),
            capture_output=True,
            text=True,
            timeout=PROBE_TIMEOUT_SEC,
            check=False,
        )
    except subprocess.TimeoutExpired:
        base.update(
            {
                "error_code": "RUNTIME_PROBE_TIMEOUT",
                "message_zh": f"回测运行环境自检超过 {PROBE_TIMEOUT_SEC:.0f} 秒，已阻止生成结果。",
            }
        )
        return base
    except Exception as exc:
        base.update(
            {
                "error_code": "RUNTIME_PROBE_FAILED",
                "message_zh": f"无法启动回测运行环境自检（{type(exc).__name__}），已阻止生成结果。",
            }
        )
        return base

    if proc.returncode != 0:
        # Do not expose stderr because it can contain workstation paths.
        base.update(
            {
                "error_code": "RUNTIME_PROBE_EXIT_NONZERO",
                "probe_exit_code": int(proc.returncode),
                "message_zh": "回测进程无法完成依赖自检，已阻止生成结果。",
            }
        )
        return base

    try:
        payload = json.loads((proc.stdout or "").strip() or "{}")
    except json.JSONDecodeError:
        base.update(
            {
                "error_code": "RUNTIME_PROBE_INVALID_RESPONSE",
                "message_zh": "回测进程返回了无法识别的自检结果，已阻止生成结果。",
            }
        )
        return base

    deps = payload.get("dependencies") if isinstance(payload.get("dependencies"), dict) else {}
    missing = [name for name in ("numpy", "pandas") if not bool((deps.get(name) or {}).get("available"))]
    base.update(
        {
            "status": "READY" if not missing else "UNAVAILABLE",
            "ready": not missing,
            "dependencies": deps,
            "missing_dependencies": missing,
            "python_version": str(payload.get("python_version") or base["python_version"]),
            "implementation": str(payload.get("implementation") or ""),
            "probe_exit_code": 0,
        }
    )
    if missing:
        base["error_code"] = "RUNTIME_DEPENDENCY_MISSING"
        base["message_zh"] = (
            "回测运行环境缺少必要组件："
            + ", ".join(missing)
            + "。接口不会返回预制收益或虚假成功状态。"
        )
    else:
        base["error_code"] = None
        base["message_zh"] = "回测运行环境可用。"
    return base


_cache_lock = threading.Lock()
_cache: Dict[str, Any] = {"checked_monotonic": 0.0, "health": None}


def probe_backtest_runtime(*, force: bool = False) -> Dict[str, Any]:
    """Probe NumPy/Pandas availability in an isolated child interpreter.

    Results are cached briefly so normal API traffic does not spawn a Python
    process on every request.  ``force=True`` is used by diagnostics.
    """
    now = time.monotonic()
    with _cache_lock:
        cached: Optional[Dict[str, Any]] = _cache.get("health")
        age = now - float(_cache.get("checked_monotonic") or 0.0)
        if not force and cached is not None and age < PROBE_CACHE_TTL_SEC:
            return dict(cached)
        health = _probe_uncached()
        _cache["health"] = health
        _cache["checked_monotonic"] = now
        return dict(health)


def ensure_backtest_runtime() -> Dict[str, Any]:
    """Return verified runtime metadata or raise a structured fail-fast error."""
    health = probe_backtest_runtime()
    if not bool(health.get("ready")):
        raise BacktestRuntimeError(health)
    return health
