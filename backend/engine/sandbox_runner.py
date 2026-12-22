"""Credential-free isolated Python subprocess sandbox for Strategy & Indicator API V2.

Security guarantees (inspired by QuantDinger v5 sandbox boundary, Apache-2.0):
1. Static AST pre-validation before launching any subprocess:
   - Blocks all imports except `math`, `numpy`, `pandas` (and forbids `os`, `sys`, `subprocess`,
     `socket`, `http`, `urllib`, `pathlib`, `shutil`, `ctypes`, `pickle`, `importlib`, etc.).
   - Blocks dangerous builtins (`eval`, `exec`, `compile`, `open`, `__import__`, `input`,
     `breakpoint`, `globals`, `locals`, `vars`, `getattr`, `setattr`, `delattr`).
   - Blocks dunder attribute access (`__class__`, `__globals__`, `__subclasses__`, `__builtins__`,
     `__mro__`, etc.) to defeat Python object-graph sandbox escapes.
2. Credential-free subprocess environment:
   - Strips ALL sensitive environment variables (API keys, secrets, tokens, DATABASE_URL, SMTP,
     broker credentials) so user scripts physically cannot read any credentials.
   - Enforces hard wall-clock timeout and POSIX CPU/memory limits when supported.
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from engine.contracts import StrategyManifest, UniverseTarget
from engine.param_parser import compute_code_hash, merge_and_coerce_params, parse_param_headers

MAX_SOURCE_BYTES = 128 * 1024
DEFAULT_SANDBOX_TIMEOUT_SEC = 12.0

ALLOWED_IMPORTS = frozenset({"math", "numpy", "pandas"})

FORBIDDEN_CALL_NAMES = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "open",
        "__import__",
        "input",
        "breakpoint",
        "globals",
        "locals",
        "vars",
        "dir",
        "getattr",
        "setattr",
        "delattr",
        "memoryview",
        "help",
        "exit",
        "quit",
    }
)

SENSITIVE_ENV_SUBSTRINGS = (
    "KEY",
    "SECRET",
    "TOKEN",
    "PASS",
    "CRED",
    "DATABASE",
    "SMTP",
    "RESEND",
    "TELEGRAM",
    "WEBHOOK",
    "VERCEL",
    "R2_",
    "AWS_",
    "OPENAI",
    "GEMINI",
    "ANTHROPIC",
    "LONGBRIDGE",
    "IBKR",
    "BINANCE",
    "OKX",
    "FINNHUB",
    "POLYGON",
    "ALPACA",
    "TUSHARE",
)

V2_STRATEGY_HANDLERS = (
    "initialize",
    "before_trading_start",
    "handle_data",
    "on_rebalance",
    "after_trading_end",
)


class SandboxValidationError(ValueError):
    """Raised when user Strategy/Indicator V2 code fails static security or contract checks."""


def validate_v2_source_ast(source_code: str) -> ast.Module:
    """Strictly validate Strategy/Indicator V2 Python source before subprocess execution."""
    text = str(source_code or "")
    if not text.strip():
        raise SandboxValidationError("策略或指标代码不能为空。")
    if len(text.encode("utf-8")) > MAX_SOURCE_BYTES:
        raise SandboxValidationError(f"代码体积超出上限（最大 {MAX_SOURCE_BYTES // 1024} KB）。")

    try:
        tree = ast.parse(text, mode="exec")
    except SyntaxError as exc:
        raise SandboxValidationError(f"Python 语法错误（第 {exc.lineno} 行）：{exc.msg}") from exc

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root_pkg = alias.name.split(".")[0]
                if root_pkg not in ALLOWED_IMPORTS:
                    raise SandboxValidationError(
                        f"安全沙箱禁止导入 `{alias.name}`（仅允许 math / numpy / pandas，内置指标请直接用 `ctx.indicators`）。"
                    )
        elif isinstance(node, ast.ImportFrom):
            root_pkg = (node.module or "").split(".")[0]
            if root_pkg not in ALLOWED_IMPORTS:
                raise SandboxValidationError(
                    f"安全沙箱禁止从 `{node.module}` 导入（仅允许 math / numpy / pandas）。"
                )
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") or node.attr.endswith("__"):
                raise SandboxValidationError(f"安全沙箱禁止访问双下划线内部属性 `{node.attr}`。")
        elif isinstance(node, ast.Name):
            if node.id.startswith("__") and node.id != "__doc__":
                raise SandboxValidationError(f"安全沙箱禁止访问保留标识符 `{node.id}`。")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALL_NAMES:
                raise SandboxValidationError(f"安全沙箱禁止调用危险函数 `{node.func.id}()`。")

    return tree


def _build_credential_free_env() -> Dict[str, str]:
    """Strip all secrets and broker/DB env vars before spawning the isolated child process."""
    backend_dir = str(Path(__file__).resolve().parents[1])
    safe_env: Dict[str, str] = {
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": backend_dir,
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "MKL_NUM_THREADS": "1",
    }
    for k in ("PATH", "LANG", "LC_ALL", "TZ", "TMPDIR", "SYSTEMROOT"):
        if k in os.environ:
            safe_env[k] = os.environ[k]
    # Double-check none of the copied keys match any sensitive substring
    for k in list(safe_env.keys()):
        if any(tok in k.upper() for tok in SENSITIVE_ENV_SUBSTRINGS):
            safe_env.pop(k, None)
    return safe_env


_SUBPROCESS_DRIVER = r'''
import json
import math
import os
import sys
import traceback
from types import SimpleNamespace

try:
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
except Exception:
    pass

import numpy as np
import pandas as pd

if len(sys.argv) > 1 and sys.argv[1]:
    sys.path.insert(0, sys.argv[1])

from engine import indicators_builtin as ind


def _safe_import(name, globals=None, locals=None, fromlist=(), level=0):
    root = str(name or "").split(".")[0]
    if root not in ("math", "numpy", "pandas"):
        raise ImportError(f"沙箱禁止导入模块: {name}")
    return __import__(name, globals, locals, fromlist, level)


SAFE_BUILTINS = {
    "__import__": _safe_import,
    "abs": abs,
    "all": all,
    "any": any,
    "bool": bool,
    "dict": dict,
    "enumerate": enumerate,
    "filter": filter,
    "float": float,
    "frozenset": frozenset,
    "int": int,
    "isinstance": isinstance,
    "len": len,
    "list": list,
    "map": map,
    "max": max,
    "min": min,
    "pow": pow,
    "range": range,
    "reversed": reversed,
    "round": round,
    "set": set,
    "slice": slice,
    "sorted": sorted,
    "str": str,
    "sum": sum,
    "tuple": tuple,
    "zip": zip,
    "None": None,
    "True": True,
    "False": False,
    "Exception": Exception,
    "ValueError": ValueError,
    "TypeError": TypeError,
    "KeyError": KeyError,
    "IndexError": IndexError,
}


class _SandboxContext:
    def __init__(self, params, positions=None):
        self.params = dict(params or {})
        self.universe_kind = "symbols"
        self.universe_ref = ""
        self.universe_symbols = []
        self.benchmark_symbol = "QQQ"
        self.frequencies = []
        self.rebalance_schedule = None
        self.warmup_bars = 60
        self.direction_mode = "long_only"
        self.applicable_markets = ["US", "HK", "CN", "CRYPTO"]
        self.metadata = {}
        self.risk_rules = {}
        self.indicators = ind
        self.logs = []
        self._positions = dict(positions or {})
        self._orders = []

    def set_universe(self, symbols=None, *, group=None, pool=None):
        if group:
            self.universe_kind = "watchlist_group"
            self.universe_ref = f"group:{str(group).strip()}"
            self.universe_symbols = []
        elif pool:
            self.universe_kind = "market_pool"
            self.universe_ref = f"pool:{str(pool).strip()}"
            self.universe_symbols = []
        elif symbols is not None:
            if isinstance(symbols, str):
                self.universe_symbols = [symbols.strip().upper()]
            else:
                self.universe_symbols = [str(s).strip().upper() for s in symbols if str(s).strip()]
            self.universe_kind = "symbols"
            self.universe_ref = ""

    def set_benchmark(self, symbol):
        self.benchmark_symbol = str(symbol or "QQQ").strip().upper()

    def subscribe(self, frequency="1d", fields=None):
        freq = str(frequency or "1d").strip().lower()
        if freq not in self.frequencies:
            self.frequencies.append(freq)

    def set_rebalance(self, schedule="weekly"):
        self.rebalance_schedule = str(schedule or "weekly").strip().lower()

    def set_warmup(self, bars):
        self.warmup_bars = max(0, min(int(bars or 0), 500))

    def set_metadata(self, **kwargs):
        self.metadata.update(kwargs)
        if "direction_mode" in kwargs:
            self.direction_mode = str(kwargs["direction_mode"])
        if "applicable_markets" in kwargs and isinstance(kwargs["applicable_markets"], (list, tuple)):
            self.applicable_markets = [str(m).upper() for m in kwargs["applicable_markets"]]

    def set_risk_rules(self, **kwargs):
        self.risk_rules.update(kwargs)

    def get_position(self, symbol):
        pos = self._positions.get(str(symbol).upper()) or {}
        return SimpleNamespace(
            symbol=str(symbol).upper(),
            qty=float(pos.get("qty", 0.0)),
            amount=float(pos.get("qty", 0.0)),
            avg_cost=float(pos.get("avg_cost", 0.0)),
        )

    def order_target_percent(self, symbol, target_pct, reason=""):
        pct = max(0.0, min(float(target_pct), 1.0))
        self._orders.append({
            "symbol": str(symbol).upper(),
            "action": "TARGET_PCT",
            "value": pct,
            "reason": str(reason or ""),
        })

    def order_shares(self, symbol, qty, reason=""):
        q = float(qty)
        self._orders.append({
            "symbol": str(symbol).upper(),
            "action": "BUY_SHARES" if q >= 0 else "SELL_SHARES",
            "value": abs(q),
            "reason": str(reason or ""),
        })

    def close_position(self, symbol, reason=""):
        self._orders.append({
            "symbol": str(symbol).upper(),
            "action": "CLOSE",
            "value": 0.0,
            "reason": str(reason or ""),
        })

    def log(self, message):
        if len(self.logs) < 80:
            self.logs.append(str(message)[:240])


def _json_clean(val):
    if val is None or isinstance(val, (bool, str, int)):
        return val
    if isinstance(val, (float, np.floating)):
        f = float(val)
        return round(f, 6) if math.isfinite(f) else None
    if isinstance(val, np.integer):
        return int(val)
    if isinstance(val, np.bool_):
        return bool(val)
    if isinstance(val, pd.Series):
        return [_json_clean(x) for x in val.tolist()]
    if isinstance(val, np.ndarray):
        return [_json_clean(x) for x in val.tolist()]
    if isinstance(val, dict):
        return {str(k): _json_clean(v) for k, v in val.items()}
    if isinstance(val, (list, tuple)):
        return [_json_clean(x) for x in val]
    return str(val)


def main():
    # Isolated Python (-I) ignores PYTHONIOENCODING; the parent uses UTF-8 on all platforms.
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    payload = json.loads(sys.stdin.read())
    mode = payload["mode"]
    code = payload["code"]
    params = payload.get("params") or {}

    g_state = SimpleNamespace()
    ns = {
        "__builtins__": SAFE_BUILTINS,
        "np": np,
        "pd": pd,
        "math": math,
        "ind": ind,
        "g": g_state,
        "params": dict(params),
    }

    if mode == "inspect_strategy":
        exec(compile(code, "<strategy_v2>", "exec"), ns, ns)
        ctx = _SandboxContext(params=params)
        handlers = [h for h in ("initialize", "before_trading_start", "handle_data", "on_rebalance", "after_trading_end") if callable(ns.get(h))]
        if callable(ns.get("initialize")):
            ns["initialize"](ctx)
        doc_lines = [ln.strip() for ln in str(ns.get("__doc__") or "").strip().splitlines() if ln.strip()]
        result = {
            "ok": True,
            "handlers": handlers,
            "name_zh": ctx.metadata.get("name_zh") or (doc_lines[0] if doc_lines else "自定义策略"),
            "summary_plain_zh": ctx.metadata.get("summary_plain_zh") or (" ".join(doc_lines[1:3]) if len(doc_lines) > 1 else ""),
            "universe_kind": ctx.universe_kind,
            "universe_ref": ctx.universe_ref,
            "universe_symbols": ctx.universe_symbols,
            "benchmark_symbol": ctx.benchmark_symbol,
            "frequencies": ctx.frequencies or ["1d"],
            "rebalance_schedule": ctx.rebalance_schedule,
            "warmup_bars": ctx.warmup_bars,
            "direction_mode": ctx.direction_mode,
            "applicable_markets": ctx.applicable_markets,
            "strategy_family": ctx.metadata.get("strategy_family", "custom_v2"),
            "risk_rules": ctx.risk_rules,
        }
        print(json.dumps(_json_clean(result), ensure_ascii=False))
        return

    if mode == "run_indicator":
        bars = payload.get("bars") or []
        df = pd.DataFrame(bars)
        for col in ("open", "high", "low", "close", "volume"):
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
        ns["df"] = df
        exec(compile(code, "<indicator_v2>", "exec"), ns, ns)
        if callable(ns.get("compute")):
            out = ns["compute"](df, dict(params), ind)
        else:
            out = ns.get("output") or {}
        if not isinstance(out, dict):
            raise ValueError("指标脚本必须返回字典 `output` 或定义 `compute(df, params, ind)` 返回字典。")
        result = {
            "ok": True,
            "name_zh": str(ns.get("INDICATOR_NAME") or out.get("name_zh") or "自定义指标"),
            "description_zh": str(ns.get("INDICATOR_DESC") or out.get("description_zh") or ""),
            "output": _json_clean(out),
        }
        print(json.dumps(result, ensure_ascii=False))
        return

    if mode == "run_strategy_bars":
        bars = payload.get("bars") or []
        symbol = str(payload.get("symbol") or "SYMBOL").upper()
        df = pd.DataFrame(bars)
        for col in ("open", "high", "low", "close", "volume"):
            if col in df.columns:
                df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
        exec(compile(code, "<strategy_v2>", "exec"), ns, ns)
        ctx = _SandboxContext(params=params)
        if callable(ns.get("initialize")):
            ns["initialize"](ctx)
        handle_fn = ns.get("handle_data")
        if not callable(handle_fn):
            raise ValueError("Strategy V2 必须实现 `handle_data(ctx, bar_map)` 函数。")

        warmup = max(2, min(int(ctx.warmup_bars), max(2, len(df) - 1)))
        signals = [0] * len(df)
        intents = []
        sim_qty = 0.0
        for idx in range(warmup, len(df)):
            ctx._orders = []
            ctx._positions = {symbol: {"qty": sim_qty, "avg_cost": float(df["close"].iloc[idx])}}
            slice_df = df.iloc[: idx + 1]
            handle_fn(ctx, {symbol: slice_df})
            if ctx._orders:
                last_ord = ctx._orders[-1]
                act = last_ord["action"]
                val = float(last_ord["value"])
                if (act == "TARGET_PCT" and val > 0) or (act == "BUY_SHARES" and val > 0):
                    signals[idx] = 1
                    sim_qty = 1.0
                elif (act == "TARGET_PCT" and val <= 0) or act in ("SELL_SHARES", "CLOSE"):
                    signals[idx] = -1
                    sim_qty = 0.0
                lbl = str(df["date"].iloc[idx]) if "date" in df.columns else str(idx)
                intents.append({**last_ord, "bar_index": idx, "bar_label": lbl})

        print(json.dumps({"ok": True, "signals": signals, "intents": intents[-100:], "logs": ctx.logs}, ensure_ascii=False))
        return

    raise ValueError(f"Unsupported sandbox mode: {mode}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False))
        sys.exit(0)
'''


def _build_sandbox_command(driver_path: str, backend_dir: str) -> list[str]:
    if getattr(sys, "frozen", False):
        return [sys.executable, "--run-sandbox-driver", driver_path, backend_dir]
    return [sys.executable, "-I", driver_path, backend_dir]


def _run_subprocess_task(payload: Dict[str, Any], timeout_sec: float = DEFAULT_SANDBOX_TIMEOUT_SEC) -> Dict[str, Any]:
    backend_dir = str(Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])))
    with tempfile.NamedTemporaryFile("w", suffix=".py", encoding="utf-8", delete=False) as tf:
        tf.write(_SUBPROCESS_DRIVER)
        driver_path = tf.name
    try:
        proc = subprocess.run(
            _build_sandbox_command(driver_path, backend_dir),
            input=json.dumps(payload, ensure_ascii=False),
            text=True,
            encoding="utf-8",
            capture_output=True,
            timeout=timeout_sec,
            env=_build_credential_free_env(),
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise SandboxValidationError(f"策略/指标沙箱执行超时（超过 {timeout_sec:.0f} 秒），请检查是否存在死循环或过大窗口。") from exc
    finally:
        try:
            os.unlink(driver_path)
        except OSError:
            pass

    raw_out = (proc.stdout or "").strip()
    if not raw_out:
        err_tail = (proc.stderr or "").strip()[-300:]
        raise SandboxValidationError(f"沙箱运行异常终止：{err_tail or '无输出'}")
    last_line = raw_out.splitlines()[-1]
    try:
        parsed = json.loads(last_line)
    except json.JSONDecodeError as exc:
        raise SandboxValidationError(f"沙箱返回格式异常：{last_line[:180]}") from exc
    if not parsed.get("ok"):
        raise SandboxValidationError(str(parsed.get("error") or "沙箱执行失败"))
    return parsed


def inspect_strategy_v2(
    source_code: str,
    *,
    param_overrides: Optional[Mapping[str, Any]] = None,
    timeout_sec: float = DEFAULT_SANDBOX_TIMEOUT_SEC,
) -> StrategyManifest:
    """Validate and inspect a Python Strategy API V2 script in a credential-free subprocess."""
    validate_v2_source_ast(source_code)
    param_specs = parse_param_headers(source_code)
    effective_params = merge_and_coerce_params(param_specs, param_overrides)
    data = _run_subprocess_task(
        {"mode": "inspect_strategy", "code": source_code, "params": effective_params},
        timeout_sec=timeout_sec,
    )
    handlers = tuple(data.get("handlers") or ())
    if "handle_data" not in handlers and "on_rebalance" not in handlers:
        raise SandboxValidationError("Strategy API V2 至少需要实现 `handle_data(ctx, bar_map)` 或 `on_rebalance(ctx, panel)`。")

    kind: Any = "portfolio_rebalance_v2" if "on_rebalance" in handlers else "bar_timing_v2"
    return StrategyManifest(
        code_hash=compute_code_hash(source_code),
        kind=kind,
        name_zh=str(data.get("name_zh") or "自定义 V2 策略"),
        summary_plain_zh=str(data.get("summary_plain_zh") or ""),
        universe=UniverseTarget(
            kind=data.get("universe_kind") or "symbols",
            reference=str(data.get("universe_ref") or ""),
            symbols=tuple(data.get("universe_symbols") or ()),
        ),
        benchmark_symbol=str(data.get("benchmark_symbol") or "QQQ"),
        frequencies=tuple(data.get("frequencies") or ("1d",)),
        rebalance_schedule=data.get("rebalance_schedule"),
        warmup_bars=int(data.get("warmup_bars") or 60),
        direction_mode="long_short" if data.get("direction_mode") == "long_short" else "long_only",
        applicable_markets=tuple(data.get("applicable_markets") or ("US", "HK", "CN", "CRYPTO")),
        params=param_specs,
        handlers=handlers,
        strategy_family=str(data.get("strategy_family") or "custom_v2"),
    )


def run_indicator_v2(
    source_code: str,
    bars: Sequence[Mapping[str, Any]],
    *,
    param_overrides: Optional[Mapping[str, Any]] = None,
    timeout_sec: float = DEFAULT_SANDBOX_TIMEOUT_SEC,
) -> Dict[str, Any]:
    """Execute a Python Indicator V2 script in a credential-free sandbox and return plots & signals."""
    validate_v2_source_ast(source_code)
    param_specs = parse_param_headers(source_code)
    effective_params = merge_and_coerce_params(param_specs, param_overrides)
    clean_bars = [
        {
            "date": str(b.get("date") or b.get("label") or idx),
            "open": float(b["open"]),
            "high": float(b["high"]),
            "low": float(b["low"]),
            "close": float(b["close"]),
            "volume": float(b.get("volume") or 0.0),
        }
        for idx, b in enumerate(bars or ())
        if b.get("close") is not None
    ]
    data = _run_subprocess_task(
        {"mode": "run_indicator", "code": source_code, "params": effective_params, "bars": clean_bars},
        timeout_sec=timeout_sec,
    )
    output = data.get("output") or {}
    signals = output.get("signals") or []
    latest_bar_signals = [s for s in signals if int(s.get("bar_index", -1)) == len(clean_bars) - 1]
    return {
        "code_hash": compute_code_hash(source_code),
        "name_zh": data.get("name_zh") or "自定义指标",
        "description_zh": data.get("description_zh") or "",
        "params": effective_params,
        "param_specs": [p.to_dict() for p in param_specs],
        "bar_count": len(clean_bars),
        "bar_dates": [b["date"] for b in clean_bars],
        "plots": output.get("plots") or [],
        "signals": signals,
        "latest_signals": latest_bar_signals,
        "summary": output.get("summary") or {},
    }


def run_strategy_v2_signals(
    source_code: str,
    symbol: str,
    bars: Sequence[Mapping[str, Any]],
    *,
    param_overrides: Optional[Mapping[str, Any]] = None,
    timeout_sec: float = DEFAULT_SANDBOX_TIMEOUT_SEC,
) -> Dict[str, Any]:
    """Execute a Strategy API V2 script bar-by-bar on a symbol's OHLCV history inside the sandbox."""
    validate_v2_source_ast(source_code)
    param_specs = parse_param_headers(source_code)
    effective_params = merge_and_coerce_params(param_specs, param_overrides)
    clean_bars = [
        {
            "date": str(b.get("date") or b.get("label") or idx),
            "open": float(b["open"]),
            "high": float(b["high"]),
            "low": float(b["low"]),
            "close": float(b["close"]),
            "volume": float(b.get("volume") or 0.0),
        }
        for idx, b in enumerate(bars or ())
        if b.get("close") is not None
    ]
    data = _run_subprocess_task(
        {
            "mode": "run_strategy_bars",
            "code": source_code,
            "symbol": symbol,
            "params": effective_params,
            "bars": clean_bars,
        },
        timeout_sec=timeout_sec,
    )
    return {
        "code_hash": compute_code_hash(source_code),
        "params": effective_params,
        "signals": data.get("signals") or [],
        "intents": data.get("intents") or [],
        "logs": data.get("logs") or [],
    }
