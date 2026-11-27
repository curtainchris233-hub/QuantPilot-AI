"""Safe AST-Whitelisted Causal Factor & Strategy Expression Sandbox (`v4.3.0` · Milestone M3).

Designed to replace arbitrary `exec()` / `eval()` / Docker-in-Docker code execution for
controlled RD-Agent hypothesis testing:
- Parses expressions strictly via Python's `ast.parse(..., mode="eval")` and recursively
  interprets ONLY whitelisted node types (`BinOp`, `UnaryOp`, `Call`, `Name`, numeric `Constant`).
- Zero attribute access (`ast.Attribute` forbidden), zero subscripting, zero imports,
  zero lambdas/comprehensions, zero string literals, zero keyword arguments.
- Every time-series operator enforces a positive bounded integer lookback `1 <= d <= 120`,
  making negative shifts (future look-ahead) syntactically and mathematically impossible.
- Every compiled `SandboxFactorStrategy` produces strictly causal `1 / -1 / 0` signals
  over bounded rolling windows so warmup stability and prefix-truncation invariance hold.
"""

from __future__ import annotations

import ast
import math
from typing import Any, Callable, Dict, List, Mapping, Optional, Sequence, Tuple, Union

import numpy as np
import pandas as pd

from backtest.strategies import BaseStrategy
from strategy_lab.factors import (
    _prepare_ohlcv_df,
    ts_argmax,
    ts_argmin,
    ts_corr,
    ts_decay_linear,
    ts_delay,
    ts_delta,
    ts_max,
    ts_mean,
    ts_min,
    ts_rank,
    ts_std,
    ts_zscore,
)
from strategy_lab.indicators import causal_atr, causal_rsi

MAX_EXPRESSION_LENGTH = 420
MAX_AST_NODES = 72
MAX_AST_DEPTH = 14
MIN_WINDOW = 1
MAX_WINDOW = 120

ALLOWED_VARIABLES: Tuple[str, ...] = (
    "open",
    "high",
    "low",
    "close",
    "volume",
    "vwap",
    "ret1",
    "dollar_vol",
    "clv",
)

# Operator metadata exposed via GET /api/strategy-lab/rd/sandbox-spec
ALLOWED_FUNCTIONS_SPEC: Dict[str, Dict[str, Any]] = {
    "ts_delay": {"arity": 2, "desc": "时序滞后 d 根闭合 K 线（仅允许正整数 1..120）"},
    "ts_delta": {"arity": 2, "desc": "当前值减去 d 根前值（严格因果）"},
    "ts_mean": {"arity": 2, "desc": "过去 d 根滚动均值"},
    "ts_std": {"arity": 2, "desc": "过去 d 根滚动标准差（ddof=1，平盘返回 0）"},
    "ts_min": {"arity": 2, "desc": "过去 d 根滚动最小值"},
    "ts_max": {"arity": 2, "desc": "过去 d 根滚动最大值"},
    "ts_argmax": {"arity": 2, "desc": "过去 d 根滚动最大值相对位置 [0, 1]"},
    "ts_argmin": {"arity": 2, "desc": "过去 d 根滚动最小值相对位置 [0, 1]"},
    "ts_rank": {"arity": 2, "desc": "当前值在过去 d 根窗口内的因果分位秩 [0, 1]"},
    "ts_corr": {"arity": 3, "desc": "两序列在过去 d 根窗口内的因果相关系数"},
    "ts_decay_linear": {"arity": 2, "desc": "过去 d 根线性衰减加权均值"},
    "ts_zscore": {"arity": 2, "desc": "过去 d 根有界因果 Z 分数 [-4, 4]"},
    "rsi": {"arity": 2, "desc": "平盘安全因果 Wilder RSI(series, d)"},
    "atr": {"arity": 1, "desc": "因果真实波幅均值 ATR(d)"},
    "abs": {"arity": 1, "desc": "逐元素绝对值"},
    "sign": {"arity": 1, "desc": "逐元素符号 {-1, 0, +1}"},
    "log1p_abs": {"arity": 1, "desc": "逐元素 log(1 + |x|) 压缩重尾"},
    "clip": {"arity": 3, "desc": "逐元素截断 clip(x, lo, hi)"},
    "safe_div": {"arity": 2, "desc": "安全除法 safe_div(a, b)，零分母返回 0"},
    "max2": {"arity": 2, "desc": "逐元素最大值 max2(a, b)"},
    "min2": {"arity": 2, "desc": "逐元素最小值 min2(a, b)"},
}


class SandboxSecurityError(ValueError):
    """Raised whenever an expression violates AST whitelist, window bounds, or causality safety."""


ScalarOrSeries = Union[float, pd.Series]


def get_sandbox_specification() -> Dict[str, Any]:
    """Return human-readable & machine-auditable AST sandbox policy for UI/API transparency."""
    return {
        "sandbox_engine": "QuantPilot Safe AST Causal Evaluator (Zero exec/eval/Docker)",
        "max_expression_length": MAX_EXPRESSION_LENGTH,
        "max_ast_nodes": MAX_AST_NODES,
        "max_ast_depth": MAX_AST_DEPTH,
        "window_bounds": [MIN_WINDOW, MAX_WINDOW],
        "allowed_variables": list(ALLOWED_VARIABLES),
        "allowed_functions": [
            {"name": k, "arity": v["arity"], "description_zh": v["desc"]}
            for k, v in ALLOWED_FUNCTIONS_SPEC.items()
        ],
        "forbidden_constructs": [
            "ast.Attribute (禁止 __class__/__globals__/方法调用/df.shift(-1))",
            "ast.Import / ast.ImportFrom / eval / exec / open / __import__",
            "ast.Subscript / ast.Lambda / Comprehensions / Keyword arguments",
            "Negative or zero lookback windows (严格杜绝负向滞后未来泄漏)",
        ],
    }


def _to_series(val: ScalarOrSeries, index: pd.Index) -> pd.Series:
    if isinstance(val, pd.Series):
        return pd.to_numeric(val, errors="coerce").astype(float)
    return pd.Series(float(val), index=index, dtype=float)


def _require_window(arg_val: Any, fn_name: str, *, min_w: int = MIN_WINDOW, max_w: int = MAX_WINDOW) -> int:
    if isinstance(arg_val, pd.Series):
        raise SandboxSecurityError(f"函数 {fn_name} 的窗口参数必须为正整数常量，禁止传入动态序列。")
    if isinstance(arg_val, bool) or not isinstance(arg_val, (int, float)):
        raise SandboxSecurityError(f"函数 {fn_name} 的窗口参数类型非法。")
    if not math.isfinite(float(arg_val)) or abs(float(arg_val) - round(float(arg_val))) > 1e-9:
        raise SandboxSecurityError(f"函数 {fn_name} 的窗口参数必须为整数，收到 {arg_val}。")
    w = int(round(float(arg_val)))
    if w < min_w or w > max_w:
        raise SandboxSecurityError(
            f"函数 {fn_name} 窗口长度 {w} 越界（严格限定 [{min_w}, {max_w}]，禁止负滞后或零窗口）。"
        )
    return w


def validate_ast_expression(expression: str) -> ast.Expression:
    """Parse and strictly validate `expression` against the AST whitelist before evaluation."""
    if not isinstance(expression, str) or not expression.strip():
        raise SandboxSecurityError("表达式为空。")
    expr = expression.strip()
    if len(expr) > MAX_EXPRESSION_LENGTH:
        raise SandboxSecurityError(f"表达式长度超出上限 ({len(expr)} > {MAX_EXPRESSION_LENGTH})。")

    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise SandboxSecurityError(f"表达式语法无效：{exc.msg}") from exc

    node_count = 0

    def _walk(node: ast.AST, depth: int) -> None:
        nonlocal node_count
        node_count += 1
        if node_count > MAX_AST_NODES:
            raise SandboxSecurityError(f"AST 节点数超出上限 ({MAX_AST_NODES})，拒绝执行过复杂表达式。")
        if depth > MAX_AST_DEPTH:
            raise SandboxSecurityError(f"AST 嵌套深度超出上限 ({MAX_AST_DEPTH})。")

        if isinstance(node, ast.Expression):
            _walk(node.body, depth + 1)
            return

        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise SandboxSecurityError(f"禁止非数值常量：{type(node.value).__name__}。")
            if not math.isfinite(float(node.value)):
                raise SandboxSecurityError("禁止 NaN / Inf 常量。")
            return

        if isinstance(node, ast.Name):
            if not isinstance(node.ctx, ast.Load):
                raise SandboxSecurityError("禁止写入/删除变量。")
            if node.id.startswith("_") or node.id not in ALLOWED_VARIABLES:
                raise SandboxSecurityError(f"未在白名单中的变量：{node.id}（允许：{', '.join(ALLOWED_VARIABLES)}）。")
            return

        if isinstance(node, ast.UnaryOp):
            if not isinstance(node.op, (ast.UAdd, ast.USub)):
                raise SandboxSecurityError(f"禁止一元运算符：{type(node.op).__name__}。")
            _walk(node.operand, depth + 1)
            return

        if isinstance(node, ast.BinOp):
            if not isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
                raise SandboxSecurityError(f"禁止二元运算符：{type(node.op).__name__}（仅允许 + - * /）。")
            _walk(node.left, depth + 1)
            _walk(node.right, depth + 1)
            return

        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise SandboxSecurityError("禁止属性方法调用、动态函数或嵌套可调用对象（仅允许白名单因果算子名）。")
            fn_name = node.func.id
            if fn_name not in ALLOWED_FUNCTIONS_SPEC:
                raise SandboxSecurityError(f"禁止调用未授权函数：{fn_name}。")
            if node.keywords:
                raise SandboxSecurityError(f"安全沙箱禁止关键字参数（函数 {fn_name} 仅支持位置参数）。")
            expected_arity = ALLOWED_FUNCTIONS_SPEC[fn_name]["arity"]
            if len(node.args) != expected_arity:
                raise SandboxSecurityError(
                    f"函数 {fn_name} 需要 {expected_arity} 个参数，实际传入 {len(node.args)} 个。"
                )
            for arg in node.args:
                if isinstance(arg, ast.Starred):
                    raise SandboxSecurityError("禁止星号参数解包。")
                _walk(arg, depth + 1)
            return

        raise SandboxSecurityError(f"安全沙箱拦截非法语法节点：{type(node).__name__}。")

    _walk(tree, 0)
    return tree


def _build_env_series(df: pd.DataFrame) -> Dict[str, pd.Series]:
    open_s = df["open"].astype(float)
    high_s = df["high"].astype(float)
    low_s = df["low"].astype(float)
    close_s = df["close"].astype(float).clip(lower=1e-9)
    vol_s = df["volume"].astype(float).clip(lower=0.0)
    typ = (high_s + low_s + close_s) / 3.0
    tpv = (typ * vol_s).rolling(5, min_periods=1).sum()
    vsum = vol_s.rolling(5, min_periods=1).sum()
    vwap_s = pd.Series(
        np.where(vsum > 0.0, tpv / vsum.replace(0.0, np.nan), typ),
        index=df.index,
        dtype=float,
    )
    ret1_s = close_s.pct_change().fillna(0.0)
    dvol_s = (close_s * vol_s).clip(lower=0.0)
    rng = (high_s - low_s).replace(0.0, np.nan)
    clv_s = (((close_s - low_s) - (high_s - close_s)) / rng).fillna(0.0).clip(-1.0, 1.0)
    return {
        "open": open_s,
        "high": high_s,
        "low": low_s,
        "close": close_s,
        "volume": vol_s,
        "vwap": vwap_s,
        "ret1": ret1_s,
        "dollar_vol": dvol_s,
        "clv": clv_s,
    }


def evaluate_sandbox_expression(
    expression: str,
    bars_or_df: pd.DataFrame | Sequence[Mapping[str, Any]],
) -> pd.Series:
    """Validate and safely evaluate a causal factor expression on OHLCV bars."""
    tree = validate_ast_expression(expression)
    df = _prepare_ohlcv_df(bars_or_df)
    idx = df.index
    env = _build_env_series(df)

    def _safe_div(a: ScalarOrSeries, b: ScalarOrSeries) -> pd.Series:
        sa = _to_series(a, idx).to_numpy(dtype=np.float64)
        sb = _to_series(b, idx).to_numpy(dtype=np.float64)
        res = np.divide(sa, sb, out=np.zeros(len(idx), dtype=np.float64), where=(np.abs(sb) > 1e-12) & np.isfinite(sa) & np.isfinite(sb))
        return pd.Series(np.clip(res, -1e6, 1e6), index=idx, dtype=float)

    def _eval(node: ast.AST) -> ScalarOrSeries:
        if isinstance(node, ast.Expression):
            return _eval(node.body)
        if isinstance(node, ast.Constant):
            return float(node.value)
        if isinstance(node, ast.Name):
            return env[node.id]
        if isinstance(node, ast.UnaryOp):
            v = _eval(node.operand)
            return v if isinstance(node.op, ast.UAdd) else -v
        if isinstance(node, ast.BinOp):
            lv = _eval(node.left)
            rv = _eval(node.right)
            if isinstance(node.op, ast.Add):
                return lv + rv
            if isinstance(node.op, ast.Sub):
                return lv - rv
            if isinstance(node.op, ast.Mult):
                return lv * rv
            if isinstance(node.op, ast.Div):
                return _safe_div(lv, rv)
        if isinstance(node, ast.Call):
            fn_name = node.func.id  # validated as ast.Name
            args = [_eval(a) for a in node.args]

            if fn_name == "ts_delay":
                return ts_delay(_to_series(args[0], idx), _require_window(args[1], fn_name))
            if fn_name == "ts_delta":
                return ts_delta(_to_series(args[0], idx), _require_window(args[1], fn_name))
            if fn_name == "ts_mean":
                return ts_mean(_to_series(args[0], idx), _require_window(args[1], fn_name))
            if fn_name == "ts_std":
                return ts_std(_to_series(args[0], idx), _require_window(args[1], fn_name, min_w=2))
            if fn_name == "ts_min":
                return ts_min(_to_series(args[0], idx), _require_window(args[1], fn_name))
            if fn_name == "ts_max":
                return ts_max(_to_series(args[0], idx), _require_window(args[1], fn_name))
            if fn_name == "ts_argmax":
                return ts_argmax(_to_series(args[0], idx), _require_window(args[1], fn_name, min_w=2))
            if fn_name == "ts_argmin":
                return ts_argmin(_to_series(args[0], idx), _require_window(args[1], fn_name, min_w=2))
            if fn_name == "ts_rank":
                return ts_rank(_to_series(args[0], idx), _require_window(args[1], fn_name, min_w=2))
            if fn_name == "ts_corr":
                return ts_corr(
                    _to_series(args[0], idx),
                    _to_series(args[1], idx),
                    _require_window(args[2], fn_name, min_w=3),
                )
            if fn_name == "ts_decay_linear":
                return ts_decay_linear(_to_series(args[0], idx), _require_window(args[1], fn_name, min_w=2))
            if fn_name == "ts_zscore":
                return ts_zscore(_to_series(args[0], idx), _require_window(args[1], fn_name, min_w=3))
            if fn_name == "rsi":
                return causal_rsi(_to_series(args[0], idx), period=_require_window(args[1], fn_name, min_w=2))
            if fn_name == "atr":
                return causal_atr(df, period=_require_window(args[0], fn_name, min_w=2), method="sma")
            if fn_name == "abs":
                return _to_series(args[0], idx).abs()
            if fn_name == "sign":
                return pd.Series(np.sign(_to_series(args[0], idx).fillna(0.0).to_numpy(dtype=np.float64)), index=idx, dtype=float)
            if fn_name == "log1p_abs":
                return pd.Series(np.log1p(_to_series(args[0], idx).abs().to_numpy(dtype=np.float64)), index=idx, dtype=float)
            if fn_name == "clip":
                lo = float(args[1]) if not isinstance(args[1], pd.Series) else -4.0
                hi = float(args[2]) if not isinstance(args[2], pd.Series) else 4.0
                if lo > hi:
                    lo, hi = hi, lo
                return _to_series(args[0], idx).clip(lo, hi)
            if fn_name == "safe_div":
                return _safe_div(args[0], args[1])
            if fn_name == "max2":
                return pd.Series(
                    np.maximum(_to_series(args[0], idx).to_numpy(dtype=np.float64), _to_series(args[1], idx).to_numpy(dtype=np.float64)),
                    index=idx,
                    dtype=float,
                )
            if fn_name == "min2":
                return pd.Series(
                    np.minimum(_to_series(args[0], idx).to_numpy(dtype=np.float64), _to_series(args[1], idx).to_numpy(dtype=np.float64)),
                    index=idx,
                    dtype=float,
                )
        raise SandboxSecurityError(f"无法求值的 AST 节点：{type(node).__name__}。")

    raw = _eval(tree)
    out = _to_series(raw, idx).replace([np.inf, -np.inf], np.nan)
    return out


class SandboxFactorStrategy(BaseStrategy):
    """Causal `BaseStrategy` adapter compiled directly from an AST-whitelisted factor expression.

    Uses strictly bounded rolling `ts_zscore(..., norm_window)` cross-over thresholds (`entry_z` /
    `exit_z`) with optional volatility-ceiling protection so warmup stability is deterministic.
    """

    def __init__(
        self,
        *,
        expression: str,
        name: str = "RD-Agent Candidate Factor Strategy",
        entry_z: float = 0.60,
        exit_z: float = -0.15,
        norm_window: int = 20,
        max_ann_vol: float = 1.15,
    ):
        # Validate AST eagerly at construction time so illegal expressions fail immediately
        validate_ast_expression(expression)
        clean_entry = float(entry_z)
        clean_exit = float(exit_z)
        if clean_exit >= clean_entry:
            clean_exit = clean_entry - 0.35
        clean_win = max(6, min(60, int(norm_window)))
        super().__init__(
            name,
            {
                "expression": expression.strip(),
                "entry_z": round(clean_entry, 4),
                "exit_z": round(clean_exit, 4),
                "norm_window": clean_win,
                "max_ann_vol": round(float(max_ann_vol), 4),
            },
        )
        self.expression = expression.strip()
        self.entry_z = clean_entry
        self.exit_z = clean_exit
        self.norm_window = clean_win
        self.max_ann_vol = float(max_ann_vol)

    def generate_signals(self, df: pd.DataFrame) -> pd.Series:
        raw_factor = evaluate_sandbox_expression(self.expression, df)
        score_z = ts_zscore(raw_factor, self.norm_window)

        closes = df["close"].astype(float).clip(lower=1e-9)
        per_year = float(df.attrs.get("periods_per_year") or 252.0)
        ann_vol = closes.pct_change().rolling(20, min_periods=15).std(ddof=1) * math.sqrt(per_year)

        signals = pd.Series(0, index=df.index, dtype=int)
        buy = (score_z >= self.entry_z) & (score_z.shift(1) < self.entry_z) & (ann_vol.fillna(0.0) < self.max_ann_vol)
        sell = ((score_z <= self.exit_z) & (score_z.shift(1) > self.exit_z)) | (ann_vol.fillna(0.0) > self.max_ann_vol * 1.25)
        signals[buy] = 1
        signals[sell] = -1
        return signals
