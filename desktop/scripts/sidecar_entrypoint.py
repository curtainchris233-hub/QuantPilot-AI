#!/usr/bin/env python3
"""
Frozen & development entrypoint for the QuantPilot AI local research Python sidecar (`quantpilot-local-api`).

Guarantees:
- Calls `multiprocessing.freeze_support()` before importing compute engines (required on Windows/macOS PyInstaller).
- Enforces `RUNTIME_MODE=local_research`, `ENABLE_SCHEDULER=false`, and `DEBUG=false`.
- Refuses any non-loopback `--host` binding (only `127.0.0.1` or `localhost` allowed).
- Supports `--parent-pid <pid>` zero-orphan watchdog exiting cleanly (<1.5s) if parent dies via `SIGKILL`.
- Supports `--job-worker` isolated compute execution (`backtest`, `factor_scan`, `ping_sleep`) with `os.nice(10)`
  and clean `SIGTERM` handling.
- Supports `--self-check` to verify scientific & API runtime imports cleanly in CI smoke tests (with `lxml`, without `duckdb`).
"""

from __future__ import annotations

import argparse
import importlib
import importlib.abc
import importlib.machinery
import importlib.util
import json
import math
import multiprocessing
import os
import signal
import sys
import threading
import time
import types
from pathlib import Path
from typing import Any, Mapping

ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})
REQUIRED_MODULES = (
    "fastapi",
    "uvicorn",
    "pydantic",
    "sqlalchemy",
    "numpy",
    "pandas",
    "pyarrow",
    "polars",
    "lxml",
    "exchange_calendars",
    "cvxpy",
    "skfolio",
)


class _WorkerSignalInterrupt(BaseException):
    """Raised inside `--job-worker` when SIGTERM/SIGINT arrives for immediate clean shutdown."""

    def __init__(self, signum: int) -> None:
        super().__init__(f"Terminated by signal {signum}")
        self.signum = int(signum)


class _HeadlessPlotlyStub(types.ModuleType):
    """Minimal headless shim for `skfolio`'s top-level plotting imports when `plotly` is excluded (ADR-07)."""

    __path__: list[str] = []

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__") and name.endswith("__"):
            raise AttributeError(name)
        sub = _HeadlessPlotlyStub(f"{self.__name__}.{name}")
        setattr(self, name, sub)
        return sub

    def __iter__(self):
        return iter(())

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("plotly plotting is disabled in the headless QuantPilot 2.0 sidecar (ADR-07).")


class _HeadlessPlotlyFinder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, fullname: str, path: Any, target: Any = None):
        if fullname == "plotly" or fullname.startswith("plotly."):
            spec = importlib.machinery.ModuleSpec(fullname, self, is_package=True)
            spec.submodule_search_locations = []
            return spec
        return None

    def create_module(self, spec: Any) -> types.ModuleType:
        return _HeadlessPlotlyStub(spec.name)

    def exec_module(self, module: types.ModuleType) -> None:
        return None


def _install_headless_plotly_shim_if_absent() -> None:
    """Allow `skfolio` math optimizers to run without bundling 12.67 MB `plotly` (ADR-07)."""
    if "plotly" in sys.modules:
        return
    if importlib.util.find_spec("plotly") is not None:
        return
    if not any(isinstance(f, _HeadlessPlotlyFinder) for f in sys.meta_path):
        sys.meta_path.append(_HeadlessPlotlyFinder())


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


def _is_parent_alive(parent_pid: int, *, expected_ppid: int | None = None) -> bool:
    """Return True while `parent_pid` is alive and this process has not been orphaned."""
    if parent_pid <= 1:
        return False

    if os.name == "nt":
        try:
            import ctypes

            process_query_limited = 0x1000
            still_active = 259
            handle = ctypes.windll.kernel32.OpenProcess(process_query_limited, False, int(parent_pid))
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong(0)
                if not ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return False
                return int(exit_code.value) == still_active
            finally:
                ctypes.windll.kernel32.CloseHandle(handle)
        except Exception:
            return True

    current_ppid = os.getppid()
    if current_ppid == 1:
        return False
    if expected_ppid is not None and current_ppid != expected_ppid:
        return False

    try:
        os.kill(parent_pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _start_parent_watchdog(
    parent_pid: int | None,
    *,
    watch_stdin: bool = False,
    poll_interval: float = 0.25,
) -> threading.Thread | None:
    """Start daemon watchdog thread(s) that call `os._exit(0)` promptly when the parent process dies."""
    has_valid_parent = parent_pid is not None and int(parent_pid) > 1 and int(parent_pid) != os.getpid()
    if not has_valid_parent and not watch_stdin:
        return None

    interval = max(0.05, min(float(poll_interval), 0.5))

    if watch_stdin:
        def _stdin_eof_loop() -> None:
            try:
                stream = getattr(sys.stdin, "buffer", None)
                if stream is None:
                    return
                while True:
                    chunk = stream.read(1)
                    if not chunk:
                        os._exit(0)
            except Exception:
                os._exit(0)

        stdin_thread = threading.Thread(
            target=_stdin_eof_loop,
            name="qp-stdin-eof-watchdog",
            daemon=True,
        )
        stdin_thread.start()
        if not has_valid_parent:
            return stdin_thread

    target_pid = int(parent_pid)  # type: ignore[arg-type]
    initial_ppid = os.getppid() if os.name != "nt" else None
    expected_ppid = target_pid if (initial_ppid is not None and initial_ppid == target_pid) else None

    def _poll_parent_loop() -> None:
        while True:
            if not _is_parent_alive(target_pid, expected_ppid=expected_ppid):
                os._exit(0)
            time.sleep(interval)

    watchdog = threading.Thread(
        target=_poll_parent_loop,
        name="qp-parent-pid-watchdog",
        daemon=True,
    )
    watchdog.start()
    return watchdog


def _init_windows_job_object_guard() -> Any:
    """Initialize process-wide Win32 Job Object guard (KILL_ON_JOB_CLOSE) on Windows (ADR-03).

    Guarantees any child `--job-worker` process spawned by the sidecar is terminated
    immediately by the Windows kernel if the sidecar exits or crashes. Safe no-op on POSIX.
    """
    if sys.platform != "win32":
        return None
    try:
        from security.win_job_object import get_process_job_guard

        return get_process_job_guard()
    except Exception:
        return None


def assign_worker_pid_to_job(pid: int) -> bool:
    """Bind a spawned worker PID to the Windows Job Object guard (no-op on POSIX)."""
    guard = _init_windows_job_object_guard()
    if guard is None:
        return False
    return bool(guard.assign_pid(pid))


def _sanitize_json_value(obj: Any) -> Any:
    """Recursively replace non-finite floats and NumPy scalars for strict JSON output."""
    if obj is None or isinstance(obj, (bool, str, int)):
        return obj
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if hasattr(obj, "item") and callable(obj.item) and type(obj).__module__.startswith("numpy"):
        return _sanitize_json_value(obj.item())
    if hasattr(obj, "tolist") and callable(obj.tolist) and type(obj).__module__.startswith("numpy"):
        return _sanitize_json_value(obj.tolist())
    if isinstance(obj, Mapping):
        return {str(k): _sanitize_json_value(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_sanitize_json_value(v) for v in obj]
    return str(obj)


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
        "--parent-pid",
        type=int,
        default=None,
        help="Parent PID to supervise; exits cleanly within <1.5s if parent process terminates.",
    )
    parser.add_argument(
        "--watch-stdin",
        action="store_true",
        help="Also exit cleanly if stdin reaches EOF.",
    )
    parser.add_argument(
        "--job-worker",
        action="store_true",
        help="Execute a single isolated compute job payload (`backtest`, `factor_scan`, `ping_sleep`) and exit.",
    )
    parser.add_argument(
        "--job-payload-json",
        default=None,
        help="JSON payload string for --job-worker, or '-' to read JSON from stdin.",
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
    parser.add_argument(
        "--probe-backtest-runtime",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    parser.add_argument(
        "--run-sandbox-driver",
        nargs=2,
        metavar=("DRIVER_PATH", "BACKEND_DIR"),
        help=argparse.SUPPRESS,
    )
    return parser.parse_args(argv)


def _resolve_sidecar_version() -> str:
    """Resolve canonical application version from bundled VERSION or config.settings.APP_VERSION."""
    candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "VERSION")
    if getattr(sys, "frozen", False):
        candidates.append(Path(sys.executable).resolve().parent / "VERSION")
    here = Path(__file__).resolve()
    if len(here.parents) >= 3:
        candidates.append(here.parents[2] / "VERSION")
    candidates.append(here.parent / "VERSION")

    for cand in candidates:
        try:
            if cand.is_file():
                val = cand.read_text(encoding="utf-8").strip()
                if val:
                    return val
        except OSError:
            continue

    _configure_backend_sys_path()
    from config import settings as qp_settings  # noqa: E402

    app_version = str(getattr(qp_settings, "APP_VERSION", "") or "").strip()
    if not app_version:
        raise RuntimeError(
            "Unable to resolve QuantPilot sidecar version from VERSION file or config.settings.APP_VERSION."
        )
    return app_version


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
        "version": _resolve_sidecar_version(),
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


def _run_backtest_runtime_probe() -> int:
    import platform

    mods: dict[str, dict[str, object]] = {}
    for name in ("numpy", "pandas"):
        try:
            mod = importlib.import_module(name)
            mods[name] = {
                "available": True,
                "version": str(getattr(mod, "__version__", "unknown")),
            }
        except Exception as exc:  # pragma: no cover - defensive runtime check
            mods[name] = {
                "available": False,
                "error_type": type(exc).__name__,
            }
    print(
        json.dumps(
            {
                "python_version": platform.python_version(),
                "implementation": platform.python_implementation(),
                "dependencies": mods,
            },
            ensure_ascii=True,
        )
    )
    return 0


def _run_sandbox_driver(driver_path: str, backend_dir: str) -> int:
    import runpy

    _configure_backend_sys_path()
    sys.argv = [driver_path, backend_dir]
    runpy.run_path(driver_path, run_name="__main__")
    return 0


def _load_worker_payload(payload_arg: str | None) -> dict[str, Any]:
    raw_text = ""
    if payload_arg is None or str(payload_arg).strip() == "-":
        raw_text = sys.stdin.read()
    else:
        raw_text = str(payload_arg)
    raw_text = raw_text.strip()
    if not raw_text:
        return {"job_type": "ping_sleep", "payload": {"sleep_seconds": 0.0}}
    parsed = json.loads(raw_text)
    if not isinstance(parsed, dict):
        raise ValueError("Job payload JSON must decode to a JSON object.")
    return parsed


def _execute_worker_ping_sleep(
    job_payload: Mapping[str, Any],
    cancel_event: threading.Event,
    *,
    parent_pid: int | None,
) -> dict[str, Any]:
    raw_sec = job_payload.get("sleep_seconds", job_payload.get("seconds", 0.05))
    sleep_seconds = max(0.0, float(raw_sec))
    started = time.monotonic()
    deadline = started + sleep_seconds
    while True:
        if cancel_event.is_set():
            raise _WorkerSignalInterrupt(int(signal.SIGTERM))
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        cancel_event.wait(timeout=min(remaining, 0.05))
    elapsed = round(time.monotonic() - started, 4)
    return {
        "ok": True,
        "status": "SUCCEEDED",
        "job_type": "ping_sleep",
        "pid": os.getpid(),
        "parent_pid": parent_pid,
        "slept_seconds": elapsed,
        "echo": job_payload.get("echo"),
    }


def _execute_worker_backtest(
    job_payload: Mapping[str, Any],
    cancel_event: threading.Event,
) -> dict[str, Any]:
    from backtest.engine import BacktestEngine
    from storage.local_market_store import local_market_store

    symbol = str(job_payload.get("symbol") or "NVDA").strip().upper()
    interval = str(job_payload.get("interval") or "1d").strip().lower()
    strategy_id = str(job_payload.get("strategy_id") or "ma_trend_cross").strip()
    params = dict(job_payload.get("params") or {})
    initial_capital = float(job_payload.get("initial_capital") or 100000.0)
    closed_bars_only = bool(job_payload.get("closed_bars_only", True))

    bars = job_payload.get("bars")
    if not isinstance(bars, list) or not bars:
        snap = local_market_store.query_snapshot(symbol, interval=interval, adjustment=None, include_user_imported=True)
        bars = list(snap["bars"]) if snap and snap.get("bars") else []
    if not bars:
        raise ValueError(f"No historical bars available for isolated backtest symbol={symbol!r}.")
    if cancel_event.is_set():
        raise _WorkerSignalInterrupt(int(signal.SIGTERM))

    res = BacktestEngine.run_backtest(
        symbol=symbol,
        bars=bars,
        interval=interval,
        strategy_id=strategy_id,
        strategy_params=params,
        initial_capital=initial_capital,
        closed_bars_only=closed_bars_only,
    )
    return {
        "ok": bool(res.get("success", True)),
        "status": "SUCCEEDED" if res.get("success", True) else "FAILED",
        "job_type": "backtest",
        "pid": os.getpid(),
        "symbol": symbol,
        "strategy_id": strategy_id,
        "result": _sanitize_json_value(res),
    }


def _execute_worker_factor_scan(
    job_payload: Mapping[str, Any],
    cancel_event: threading.Event,
) -> dict[str, Any]:
    import pandas as pd
    import polars as pl
    from backtest.closed_bars import select_closed_bars
    from quant_core import indicators as qc_ind
    from storage.local_market_store import local_market_store

    interval = str(job_payload.get("interval") or "1d").strip().lower()
    closed_bars_only = bool(job_payload.get("closed_bars_only", True))
    bars_by_symbol = job_payload.get("bars_by_symbol")
    symbols_map: dict[str, list[dict[str, Any]]] = {}

    if isinstance(bars_by_symbol, Mapping) and bars_by_symbol:
        for sym, sym_bars in bars_by_symbol.items():
            if isinstance(sym_bars, list):
                symbols_map[str(sym).strip().upper()] = sym_bars
    else:
        for sym in job_payload.get("symbols") or []:
            sym_clean = str(sym).strip().upper()
            if not sym_clean:
                continue
            snap = local_market_store.query_snapshot(
                sym_clean,
                interval=interval,
                adjustment=None,
                include_user_imported=True,
            )
            symbols_map[sym_clean] = list(snap["bars"]) if snap and snap.get("bars") else []

    items: list[dict[str, Any]] = []
    for sym in sorted(symbols_map.keys()):
        if cancel_event.is_set():
            raise _WorkerSignalInterrupt(int(signal.SIGTERM))
        raw_bars = symbols_map[sym]
        bars = select_closed_bars(raw_bars, symbol=sym, interval=interval) if (closed_bars_only and raw_bars) else raw_bars
        if not bars:
            items.append(
                {
                    "symbol": sym,
                    "bar_count": 0,
                    "latest_close": None,
                    "ema20": None,
                    "rsi14": None,
                    "atr14": None,
                }
            )
            continue

        pl_df = pl.DataFrame(bars)
        pd_df = pd.DataFrame(
            {
                "high": pl_df["high"].cast(pl.Float64).to_list(),
                "low": pl_df["low"].cast(pl.Float64).to_list(),
                "close": pl_df["close"].cast(pl.Float64).to_list(),
            }
        )
        ema20_val = qc_ind.ema(pd_df["close"], length=20).iloc[-1]
        rsi14_val = qc_ind.rsi(pd_df["close"], length=14).iloc[-1]
        atr14_val = qc_ind.atr(pd_df, length=14).iloc[-1]
        close_val = float(pd_df["close"].iloc[-1])

        items.append(
            _sanitize_json_value(
                {
                    "symbol": sym,
                    "bar_count": len(bars),
                    "latest_close": close_val,
                    "ema20": float(ema20_val),
                    "rsi14": float(rsi14_val),
                    "atr14": float(atr14_val),
                }
            )
        )

    return {
        "ok": True,
        "status": "SUCCEEDED",
        "job_type": "factor_scan",
        "pid": os.getpid(),
        "indicator_source": "quant_core.indicators",
        "indicator_version": qc_ind.INDICATOR_VERSION,
        "symbols_evaluated": len(items),
        "items": items,
    }


def _run_job_worker(
    payload_arg: str | None,
    *,
    parent_pid: int | None = None,
    watch_stdin: bool = False,
) -> int:
    """Run an isolated low-priority compute worker with SIGTERM handling & parent watchdog."""
    if hasattr(os, "nice"):
        try:
            os.nice(10)
        except OSError:
            pass

    os.environ["RUNTIME_MODE"] = "local_research"
    os.environ["ENABLE_SCHEDULER"] = "false"
    os.environ["DEBUG"] = "false"
    os.environ.setdefault("MPLBACKEND", "Agg")
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    _configure_backend_sys_path()

    # Load payload before starting stdin watchdog (if reading payload from stdin)
    reading_payload_from_stdin = payload_arg is None or str(payload_arg).strip() == "-"
    cancel_event = threading.Event()

    def _handle_signal(signum: int, _frame: object) -> None:
        cancel_event.set()
        raise _WorkerSignalInterrupt(signum)

    signal.signal(signal.SIGTERM, _handle_signal)
    if hasattr(signal, "SIGINT"):
        signal.signal(signal.SIGINT, _handle_signal)

    _start_parent_watchdog(
        parent_pid,
        watch_stdin=(watch_stdin and not reading_payload_from_stdin),
    )

    try:
        envelope = _load_worker_payload(payload_arg)
        job_type = str(envelope.get("job_type") or "ping_sleep").strip().lower()
        inner = envelope.get("payload")
        job_payload: Mapping[str, Any] = inner if isinstance(inner, Mapping) else envelope

        if job_type == "ping_sleep":
            out = _execute_worker_ping_sleep(job_payload, cancel_event, parent_pid=parent_pid)
        elif job_type == "backtest":
            out = _execute_worker_backtest(job_payload, cancel_event)
        elif job_type == "factor_scan":
            out = _execute_worker_factor_scan(job_payload, cancel_event)
        else:
            print(
                json.dumps(
                    {
                        "ok": False,
                        "status": "FAILED",
                        "job_type": job_type,
                        "error_code": "UNSUPPORTED_JOB_TYPE",
                        "error_message": f"Unsupported isolated worker job_type: {job_type!r}",
                        "pid": os.getpid(),
                    },
                    ensure_ascii=False,
                ),
                flush=True,
            )
            return 2

        print(json.dumps(_sanitize_json_value(out), ensure_ascii=False, allow_nan=False), flush=True)
        return 0 if out.get("ok") else 1
    except _WorkerSignalInterrupt as exc:
        sig_name = signal.Signals(exc.signum).name if exc.signum else "SIGTERM"
        print(
            json.dumps(
                {
                    "ok": False,
                    "status": "CANCELLED",
                    "signal": sig_name,
                    "pid": os.getpid(),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        return 128 + int(exc.signum or signal.SIGTERM)
    except Exception as exc:
        print(
            json.dumps(
                {
                    "ok": False,
                    "status": "FAILED",
                    "error_code": type(exc).__name__,
                    "error_message": str(exc)[:480],
                    "pid": os.getpid(),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        return 1


def main(argv: list[str] | None = None) -> int:
    multiprocessing.freeze_support()
    args = parse_args(argv)

    if args.probe_backtest_runtime:
        return _run_backtest_runtime_probe()

    if args.run_sandbox_driver:
        return _run_sandbox_driver(args.run_sandbox_driver[0], args.run_sandbox_driver[1])

    if args.version:
        print(
            json.dumps(
                {
                    "name": "quantpilot-local-api",
                    "version": _resolve_sidecar_version(),
                    "frozen": bool(getattr(sys, "frozen", False)),
                    "python": sys.version.split()[0],
                }
            )
        )
        return 0

    if args.job_worker:
        if args.user_data_dir:
            os.environ["QUANTPILOT_USER_DATA_DIR"] = str(Path(args.user_data_dir).expanduser().resolve())
        return _run_job_worker(
            args.job_payload_json,
            parent_pid=args.parent_pid,
            watch_stdin=bool(args.watch_stdin),
        )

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
    _install_headless_plotly_shim_if_absent()

    if args.self_check:
        if not os.environ.get("QUANTPILOT_USER_DATA_DIR"):
            import tempfile

            with tempfile.TemporaryDirectory(prefix="qp_sidecar_selfcheck_") as tmp_dir:
                os.environ["QUANTPILOT_USER_DATA_DIR"] = tmp_dir
                os.environ.setdefault("LOCAL_SESSION_TOKEN", "qp_selfcheck_" + "0" * 32)
                return _run_self_check()
        return _run_self_check()

    _start_parent_watchdog(args.parent_pid, watch_stdin=bool(args.watch_stdin))
    _init_windows_job_object_guard()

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
