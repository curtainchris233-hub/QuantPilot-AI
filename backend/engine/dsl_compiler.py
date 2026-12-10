"""Clean-room AST-whitelisted declarative Strategy DSL compiler (`v5.0`).

Compiles human-readable and AI-generated screening & cross-sectional rotation rules
(`filter` + `order_by` + `top_n` + `weight_scheme`) directly into vectorized Pandas
closures without ever calling `eval()` or `exec()`.

Supported grammar:
- Identifiers: any canonical feature field (e.g. `close`, `ret_20d`, `rsi_14`,
  `sma_50`, `volume_ratio_5_20`, `volatility_20d`, `pe_ratio`, `roe_ttm`, ...)
- Arithmetic: `+`, `-`, `*`, `/` (exponent `**` intentionally forbidden against DoS)
- Comparisons & logic (filter only): `>`, `>=`, `<`, `<=`, `==`, `!=`, `and`, `or`, `not`
- Cross-sectional functions:
    * `rank(x)` — ascending percentile rank in `[0, 1]` across the current universe
    * `zscore(x)` — cross-sectional z-score clipped to `[-4, 4]`
    * `quantile(x, n)` — equal-frequency bucket index `0 .. n-1` (2 <= n <= 20)
- Scalar / element-wise functions:
    * `abs(x)`, `clip(x, lo, hi)`, `safe_div(a, b)`, `min2(a, b)`, `max2(a, b)`, `log1p_abs(x)`

Determinism & NaN semantics:
- Any symbol with `NaN` in a field evaluated by `filter` evaluates to False (excluded,
  never imputed with 0).
- `order_by` sorts strictly descending, pushing `NaN` to the bottom, with symbol
  code ascending tie-breaker for 100% reproducibility.
"""

from __future__ import annotations

import ast
import json
import math
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

import numpy as np
import pandas as pd

from engine.contracts import StrategyManifest, UniverseTarget
from engine.param_parser import compute_code_hash
from engine.universe_scope import (
    DEFAULT_SCOPE_LIMIT,
    MAX_SCOPE_LIMIT,
    SCOPE_MODE_FULL,
    SCOPE_MODE_LIMITED,
    VALID_SCOPE_MODES,
    normalize_scope_request,
)

MAX_DSL_EXPR_LEN = 600
MAX_DSL_AST_DEPTH = 14
MAX_DSL_AST_NODES = 120

DEFAULT_DSL_FIELDS: Tuple[str, ...] = (
    "open",
    "high",
    "low",
    "close",
    "volume",
    "dollar_vol",
    "ret_1d",
    "ret_5d",
    "ret_10d",
    "ret_20d",
    "ret_60d",
    "ret_120d",
    "volatility_20d",
    "sma_20",
    "sma_50",
    "sma_200",
    "ema_12",
    "ema_26",
    "dist_sma_20",
    "dist_sma_50",
    "dist_high_252d",
    "rsi_14",
    "atr_14",
    "atr_pct",
    "adx_14",
    "macd_hist",
    "bb_width",
    "bb_pct_b",
    "cmf_20",
    "volume_ratio_5_20",
    "volume_ratio_1_20",
    "amihud_20d",
    "drawdown_60d",
    "orderflow_absorption_20d",
    "dist_vwap_20",
    "liquidity_improvement_20d",
    "efficiency_ratio_20d",
    "vol_compression_ratio",
    "upside_downside_vol_ratio",
    "setup_quality_score",
    "pe_ratio",
    "pb_ratio",
    "roe_ttm",
    "revenue_growth",
    "market_cap",
    "dividend_yield",
)

DSL_FUNCTION_SPECS: Dict[str, Dict[str, Any]] = {
    "rank": {"arity": 1, "desc_zh": "截面百分位排名 [0, 1]（数值越大越接近 1）"},
    "zscore": {"arity": 1, "desc_zh": "截面标准化 Z 分数（截断在 [-4, 4]）"},
    "quantile": {"arity": 2, "desc_zh": "截面等频分桶 0..n-1（如 quantile(ret_20d, 5)）"},
    "abs": {"arity": 1, "desc_zh": "绝对值"},
    "clip": {"arity": 3, "desc_zh": "区间截断 clip(x, lo, hi)"},
    "safe_div": {"arity": 2, "desc_zh": "安全除法 safe_div(a, b)，零分母返回 NaN"},
    "min2": {"arity": 2, "desc_zh": "逐元素较小值 min2(a, b)"},
    "max2": {"arity": 2, "desc_zh": "逐元素较大值 max2(a, b)"},
    "log1p_abs": {"arity": 1, "desc_zh": "符号保留对数压缩 sign(x) * log(1 + |x|)"},
}


class DslSyntaxError(ValueError):
    """Human-readable Chinese DSL validation or compilation error."""


def _ensure_series(val: Any, index: pd.Index) -> pd.Series:
    if isinstance(val, pd.Series):
        return pd.to_numeric(val, errors="coerce").astype(float)
    return pd.Series(float(val), index=index, dtype=float)


def _cs_rank(s: pd.Series) -> pd.Series:
    valid = s.dropna()
    if valid.empty:
        return pd.Series(np.nan, index=s.index, dtype=float)
    return s.rank(pct=True, method="average")


def _cs_zscore(s: pd.Series) -> pd.Series:
    valid = s.dropna()
    if len(valid) < 2:
        return pd.Series(0.0, index=s.index, dtype=float).where(s.notna(), np.nan)
    mu = float(valid.mean())
    sd = float(valid.std(ddof=1))
    if not math.isfinite(sd) or sd <= 1e-12:
        return pd.Series(0.0, index=s.index, dtype=float).where(s.notna(), np.nan)
    return ((s - mu) / sd).clip(-4.0, 4.0)


def _cs_quantile(s: pd.Series, buckets: int) -> pd.Series:
    n = int(buckets)
    if n < 2 or n > 20:
        raise DslSyntaxError(f"quantile 分桶数必须在 2 到 20 之间，当前收到 {n}。")
    pct = _cs_rank(s)
    out = np.floor((pct - 1e-12).clip(lower=0.0) * n).clip(upper=n - 1)
    return pd.Series(out, index=s.index, dtype=float).where(s.notna(), np.nan)


class _AstDslCompiler:
    def __init__(self, allowed_fields: Set[str]) -> None:
        self.allowed_fields = allowed_fields
        self.referenced_fields: Set[str] = set()
        self.node_count = 0

    def compile_numeric(self, expression: str) -> Callable[[pd.DataFrame], pd.Series]:
        tree = self._parse(expression)
        return self._compile(tree.body, depth=0, allow_bool=False)

    def compile_boolean(self, expression: str) -> Callable[[pd.DataFrame], pd.Series]:
        tree = self._parse(expression)
        fn = self._compile(tree.body, depth=0, allow_bool=True)

        def _eval_bool(df: pd.DataFrame) -> pd.Series:
            res = fn(df)
            if isinstance(res, pd.Series) and res.dtype == bool:
                return res.fillna(False)
            return pd.Series(res, index=df.index).fillna(False).astype(bool)

        return _eval_bool

    def _parse(self, expression: str) -> ast.Expression:
        text = str(expression or "").strip()
        if not text:
            raise DslSyntaxError("表达式不能为空。")
        if len(text) > MAX_DSL_EXPR_LEN:
            raise DslSyntaxError(f"表达式长度不能超过 {MAX_DSL_EXPR_LEN} 字符。")
        try:
            return ast.parse(text, mode="eval")
        except SyntaxError as exc:
            raise DslSyntaxError(f"表达式语法错误：{exc.msg}") from exc

    def _bump(self, depth: int) -> None:
        self.node_count += 1
        if self.node_count > MAX_DSL_AST_NODES:
            raise DslSyntaxError(f"表达式过于复杂（节点数超过 {MAX_DSL_AST_NODES}），请简化条件。")
        if depth > MAX_DSL_AST_DEPTH:
            raise DslSyntaxError(f"表达式嵌套超过 {MAX_DSL_AST_DEPTH} 层，请精简括号。")

    def _compile(self, node: ast.AST, depth: int, allow_bool: bool) -> Callable[[pd.DataFrame], pd.Series]:
        self._bump(depth)

        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                raise DslSyntaxError(f"只允许数字常量，不支持 {type(node.value).__name__}。")
            val = float(node.value)
            if not math.isfinite(val):
                raise DslSyntaxError("不允许 NaN 或无穷大常量。")
            return lambda df, _v=val: pd.Series(_v, index=df.index, dtype=float)

        if isinstance(node, ast.Name):
            field_name = node.id.strip()
            if field_name.startswith("_") or field_name not in self.allowed_fields:
                sample = ", ".join(sorted(self.allowed_fields)[:12])
                raise DslSyntaxError(f"未知字段 `{field_name}`。可用字段示例：{sample} ...")
            self.referenced_fields.add(field_name)
            return lambda df, _f=field_name: (
                pd.to_numeric(df[_f], errors="coerce").astype(float)
                if _f in df.columns
                else pd.Series(np.nan, index=df.index, dtype=float)
            )

        if isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.Not):
                if not allow_bool:
                    raise DslSyntaxError("`not` 逻辑非只能写在筛选条件（filter）中，不能写在排序得分（order_by）中。")
                inner = self._compile(node.operand, depth + 1, allow_bool=True)
                return lambda df, _fn=inner: (~_fn(df).fillna(False).astype(bool))
            if isinstance(node.op, (ast.UAdd, ast.USub)):
                inner = self._compile(node.operand, depth + 1, allow_bool=False)
                sign = 1.0 if isinstance(node.op, ast.UAdd) else -1.0
                return lambda df, _fn=inner, _s=sign: _s * _ensure_series(_fn(df), df.index)
            raise DslSyntaxError("不支持该一元运算符。")

        if isinstance(node, ast.BinOp):
            left = self._compile(node.left, depth + 1, allow_bool=False)
            right = self._compile(node.right, depth + 1, allow_bool=False)
            if isinstance(node.op, ast.Add):
                return lambda df, _l=left, _r=right: _ensure_series(_l(df), df.index) + _ensure_series(_r(df), df.index)
            if isinstance(node.op, ast.Sub):
                return lambda df, _l=left, _r=right: _ensure_series(_l(df), df.index) - _ensure_series(_r(df), df.index)
            if isinstance(node.op, ast.Mult):
                return lambda df, _l=left, _r=right: _ensure_series(_l(df), df.index) * _ensure_series(_r(df), df.index)
            if isinstance(node.op, ast.Div):
                return lambda df, _l=left, _r=right: _ensure_series(_l(df), df.index) / _ensure_series(_r(df), df.index).replace(0.0, np.nan)
            raise DslSyntaxError("算术运算仅支持加(+)、减(-)、乘(*)、除(/)，禁止幂运算(**)。")

        if isinstance(node, ast.BoolOp):
            if not allow_bool:
                raise DslSyntaxError("`and` / `or` 逻辑组合只能写在筛选条件（filter）中。")
            parts = [self._compile(v, depth + 1, allow_bool=True) for v in node.values]
            if isinstance(node.op, ast.And):
                def _eval_and(df: pd.DataFrame, _parts=parts) -> pd.Series:
                    acc = pd.Series(True, index=df.index, dtype=bool)
                    for p in _parts:
                        acc = acc & p(df).fillna(False).astype(bool)
                    return acc
                return _eval_and
            if isinstance(node.op, ast.Or):
                def _eval_or(df: pd.DataFrame, _parts=parts) -> pd.Series:
                    acc = pd.Series(False, index=df.index, dtype=bool)
                    for p in _parts:
                        acc = acc | p(df).fillna(False).astype(bool)
                    return acc
                return _eval_or
            raise DslSyntaxError("仅支持 `and` 和 `or` 逻辑连接。")

        if isinstance(node, ast.Compare):
            if not allow_bool:
                raise DslSyntaxError("比较运算符（>, >=, <, <=, ==, !=）只能写在筛选条件（filter）中。")
            operands = [self._compile(node.left, depth + 1, allow_bool=False)] + [
                self._compile(c, depth + 1, allow_bool=False) for c in node.comparators
            ]
            ops = list(node.ops)

            def _eval_cmp(df: pd.DataFrame, _ops=ops, _fns=operands) -> pd.Series:
                vals = [_ensure_series(fn(df), df.index) for fn in _fns]
                acc = pd.Series(True, index=df.index, dtype=bool)
                for idx, op in enumerate(_ops):
                    a, b = vals[idx], vals[idx + 1]
                    valid_pair = a.notna() & b.notna()
                    if isinstance(op, ast.Gt):
                        step = a > b
                    elif isinstance(op, ast.GtE):
                        step = a >= b
                    elif isinstance(op, ast.Lt):
                        step = a < b
                    elif isinstance(op, ast.LtE):
                        step = a <= b
                    elif isinstance(op, ast.Eq):
                        step = (a - b).abs() <= 1e-9
                    elif isinstance(op, ast.NotEq):
                        step = (a - b).abs() > 1e-9
                    else:
                        raise DslSyntaxError("不支持该比较运算符。")
                    acc = acc & valid_pair & step.fillna(False)
                return acc

            return _eval_cmp

        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name):
                raise DslSyntaxError("不允许对象方法调用或动态函数，仅可使用白名单内置函数。")
            if node.keywords:
                raise DslSyntaxError("DSL 函数仅支持位置参数，不支持关键字参数。")
            fn_name = node.func.id
            spec = DSL_FUNCTION_SPECS.get(fn_name)
            if not spec:
                raise DslSyntaxError(f"不支持的函数 `{fn_name}`。允许的函数：{', '.join(sorted(DSL_FUNCTION_SPECS))}。")
            if len(node.args) != int(spec["arity"]):
                raise DslSyntaxError(f"函数 `{fn_name}` 需要 {spec['arity']} 个参数，当前传入 {len(node.args)} 个。")

            if fn_name == "quantile":
                arg0 = self._compile(node.args[0], depth + 1, allow_bool=False)
                arg1_node = node.args[1]
                if not isinstance(arg1_node, ast.Constant) or isinstance(arg1_node.value, bool) or not isinstance(arg1_node.value, int):
                    raise DslSyntaxError("`quantile(x, n)` 的第二个参数必须是 2~20 的整数常量。")
                n_buckets = int(arg1_node.value)
                if n_buckets < 2 or n_buckets > 20:
                    raise DslSyntaxError("`quantile` 分桶数必须在 2 到 20 之间。")
                return lambda df, _a0=arg0, _n=n_buckets: _cs_quantile(_ensure_series(_a0(df), df.index), _n)

            compiled_args = [self._compile(a, depth + 1, allow_bool=False) for a in node.args]
            if fn_name == "rank":
                return lambda df, _a=compiled_args[0]: _cs_rank(_ensure_series(_a(df), df.index))
            if fn_name == "zscore":
                return lambda df, _a=compiled_args[0]: _cs_zscore(_ensure_series(_a(df), df.index))
            if fn_name == "abs":
                return lambda df, _a=compiled_args[0]: _ensure_series(_a(df), df.index).abs()
            if fn_name == "log1p_abs":
                return lambda df, _a=compiled_args[0]: np.sign(_ensure_series(_a(df), df.index)) * np.log1p(_ensure_series(_a(df), df.index).abs())
            if fn_name == "safe_div":
                return lambda df, _a=compiled_args[0], _b=compiled_args[1]: _ensure_series(_a(df), df.index) / _ensure_series(_b(df), df.index).replace(0.0, np.nan)
            if fn_name == "min2":
                return lambda df, _a=compiled_args[0], _b=compiled_args[1]: np.minimum(_ensure_series(_a(df), df.index), _ensure_series(_b(df), df.index))
            if fn_name == "max2":
                return lambda df, _a=compiled_args[0], _b=compiled_args[1]: np.maximum(_ensure_series(_a(df), df.index), _ensure_series(_b(df), df.index))
            if fn_name == "clip":
                return lambda df, _x=compiled_args[0], _lo=compiled_args[1], _hi=compiled_args[2]: _ensure_series(_x(df), df.index).clip(
                    lower=_ensure_series(_lo(df), df.index),
                    upper=_ensure_series(_hi(df), df.index),
                )

        raise DslSyntaxError(f"安全沙箱禁止使用语法结构 `{type(node).__name__}`。")


@dataclass
class CompiledDslProgram:
    """Executable declarative strategy DSL program."""

    name_zh: str
    summary_plain_zh: str
    universe_ref: str
    filter_expr: str
    order_by_expr: str
    top_n: int
    rebalance: str
    weight_scheme: str
    benchmark_symbol: str
    referenced_fields: Tuple[str, ...]
    code_hash: str
    _filter_fn: Optional[Callable[[pd.DataFrame], pd.Series]]
    _order_fn: Callable[[pd.DataFrame], pd.Series]
    risk_overlay: Optional[Dict[str, Any]] = None
    cash_parking_symbol: Optional[str] = None
    target_vol_pct: Optional[float] = None
    scope_mode: str = SCOPE_MODE_LIMITED
    scope_limit: Optional[int] = DEFAULT_SCOPE_LIMIT

    def evaluate_cross_section(self, panel_df: pd.DataFrame) -> Dict[str, Any]:
        """Evaluate filter + order_by + top_n + target weights on a cross-sectional snapshot DataFrame.

        Expects `panel_df` to contain a `symbol` column and numeric feature columns.
        """
        if panel_df is None or panel_df.empty:
            return {
                "total_evaluated": 0,
                "passed_filter_count": 0,
                "selected_count": 0,
                "selected": [],
                "rejected_sample": [],
            }
        df = panel_df.copy().reset_index(drop=True)
        if "symbol" not in df.columns:
            raise DslSyntaxError("截面数据缺少 `symbol` 列。")

        # Compute cross-sectional rank/zscore on the FULL universe first before slicing,
        # OR filter then score consistently. Computing filter mask & score over full valid panel:
        mask = self._filter_fn(df) if self._filter_fn is not None else pd.Series(True, index=df.index, dtype=bool)
        scores = self._order_fn(df)
        df["_dsl_passed"] = mask.fillna(False).astype(bool)
        df["_dsl_score"] = pd.to_numeric(scores, errors="coerce")

        passed_df = df[df["_dsl_passed"]].copy()
        passed_df = passed_df.sort_values(
            by=["_dsl_score", "symbol"],
            ascending=[False, True],
            na_position="last",
        )
        selected_df = passed_df.head(max(1, int(self.top_n))).copy()

        # Assign target weights
        weights = self._compute_weights(selected_df)
        selected_rows: List[Dict[str, Any]] = []
        for idx, (_, row) in enumerate(selected_df.iterrows()):
            score_val = float(row["_dsl_score"]) if pd.notna(row["_dsl_score"]) and math.isfinite(float(row["_dsl_score"])) else None
            feat_preview = {
                f: (round(float(row[f]), 4) if f in row and pd.notna(row[f]) and math.isfinite(float(row[f])) else None)
                for f in self.referenced_fields
            }
            selected_rows.append(
                {
                    "rank": idx + 1,
                    "symbol": str(row["symbol"]),
                    "name": str(row.get("name") or row["symbol"]),
                    "close": round(float(row["close"]), 4) if pd.notna(row.get("close")) else None,
                    "score": round(score_val, 4) if score_val is not None else None,
                    "target_weight_pct": round(float(weights[idx]) * 100.0, 2),
                    "features": feat_preview,
                }
            )

        rejected_df = df[~df["_dsl_passed"]].head(12)
        rejected_sample = [
            {
                "symbol": str(r["symbol"]),
                "name": str(r.get("name") or r["symbol"]),
                "close": round(float(r["close"]), 4) if pd.notna(r.get("close")) else None,
            }
            for _, r in rejected_df.iterrows()
        ]
        return {
            "total_evaluated": int(len(df)),
            "passed_filter_count": int(len(passed_df)),
            "selected_count": int(len(selected_rows)),
            "selected": selected_rows,
            "rejected_sample": rejected_sample,
            "referenced_fields": list(self.referenced_fields),
        }

    def _compute_weights(self, selected_df: pd.DataFrame) -> List[float]:
        n = len(selected_df)
        if n == 0:
            return []
        if self.weight_scheme == "inverse_vol" and "volatility_20d" in selected_df.columns:
            vols = pd.to_numeric(selected_df["volatility_20d"], errors="coerce").to_numpy(dtype=np.float64)
            inv = np.where(np.isfinite(vols) & (vols > 1e-4), 1.0 / vols, np.nan)
            valid = inv[np.isfinite(inv)]
            if len(valid) > 0:
                fill_v = float(np.median(valid))
                inv = np.where(np.isfinite(inv), inv, fill_v)
                total = float(inv.sum())
                if total > 0:
                    return [float(x / total) for x in inv]
        if self.weight_scheme == "score_weighted":
            sc = pd.to_numeric(selected_df["_dsl_score"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
            shifted = sc - float(np.min(sc)) + 0.25
            total = float(shifted.sum())
            if total > 0:
                return [float(x / total) for x in shifted]
        return [1.0 / n] * n

    def to_manifest(self) -> StrategyManifest:
        u_kind: Any = "symbols"
        if self.universe_ref.startswith("group:"):
            u_kind = "watchlist_group"
        elif self.universe_ref == "watchlist:all":
            u_kind = "watchlist_all"
        elif self.universe_ref.startswith("pool:"):
            u_kind = "market_pool"
        return StrategyManifest(
            code_hash=self.code_hash,
            kind="dsl_cross_section",
            name_zh=self.name_zh,
            summary_plain_zh=self.summary_plain_zh,
            universe=UniverseTarget(
                kind=u_kind,
                reference=self.universe_ref,
                scope_mode=self.scope_mode,
                scope_limit=self.scope_limit,
            ),
            benchmark_symbol=self.benchmark_symbol,
            frequencies=("1d",),
            rebalance_schedule=self.rebalance,
            warmup_bars=60,
            direction_mode="long_only",
            strategy_family="dsl_rotation",
            tags=("DSL", self.rebalance, self.weight_scheme),
        )


def compile_strategy_dsl(
    spec: Mapping[str, Any] | str,
    *,
    extra_allowed_fields: Optional[Iterable[str]] = None,
) -> CompiledDslProgram:
    """Parse and compile a Strategy DSL dictionary or JSON string into an executable program."""
    if isinstance(spec, str):
        try:
            data = json.loads(spec)
        except json.JSONDecodeError as exc:
            raise DslSyntaxError(f"DSL 配置不是有效的 JSON：{exc.msg}") from exc
    elif isinstance(spec, Mapping):
        data = dict(spec)
    else:
        raise DslSyntaxError("DSL 配置必须是对象或 JSON 字符串。")

    filter_expr = str(data.get("filter") or "").strip()
    order_by_expr = str(data.get("order_by") or "").strip()
    if not order_by_expr:
        raise DslSyntaxError("请填写排序表达式 `order_by`（例如：`rank(ret_20d) - 0.3 * rank(volatility_20d)`）。")

    allowed = set(DEFAULT_DSL_FIELDS)
    if extra_allowed_fields:
        allowed.update(str(f).strip() for f in extra_allowed_fields if str(f).strip())

    compiler = _AstDslCompiler(allowed)
    filter_fn = compiler.compile_boolean(filter_expr) if filter_expr else None
    order_fn = compiler.compile_numeric(order_by_expr)

    top_n = max(1, min(int(data.get("top_n") or 10), 100))
    rebalance = str(data.get("rebalance") or "weekly").strip().lower()
    if rebalance not in ("daily", "weekly", "monthly"):
        rebalance = "weekly"
    weight_scheme = str(data.get("weight_scheme") or "equal").strip().lower()
    if weight_scheme in ("inv_vol", "risk_parity"):
        weight_scheme = "inverse_vol"
    if weight_scheme not in ("equal", "inverse_vol", "score_weighted"):
        weight_scheme = "equal"

    raw_parking = str(data.get("cash_parking_symbol") or "").strip().upper()
    cash_parking_symbol = raw_parking if (raw_parking and raw_parking not in ("NONE", "CASH", "NULL")) else None
    target_vol_pct: Optional[float] = None
    if data.get("target_vol_pct") is not None and data.get("target_vol_pct") != "":
        try:
            tv = float(data["target_vol_pct"])
            if math.isfinite(tv) and tv > 0:
                target_vol_pct = max(0.05, min(1.50, tv))
        except (TypeError, ValueError):
            target_vol_pct = None
    risk_overlay: Optional[Dict[str, Any]] = (
        dict(data["risk_overlay"]) if isinstance(data.get("risk_overlay"), Mapping) else None
    )

    try:
        scope_mode, scope_limit = normalize_scope_request(
            data.get("scope_mode"),
            data.get("scope_limit"),
        )
    except ValueError as exc:
        raise DslSyntaxError(str(exc)) from exc

    universe_ref = str(data.get("universe") or "watchlist:all").strip()
    benchmark_symbol = str(data.get("benchmark_symbol") or "QQQ").strip().upper()
    raw_custom_symbols = data.get("custom_symbols") or data.get("symbols")
    if isinstance(raw_custom_symbols, str):
        raw_custom_symbols = raw_custom_symbols.replace(";", ",").split(",")
    custom_symbols = (
        list(
            dict.fromkeys(
                str(symbol).strip().upper()
                for symbol in raw_custom_symbols
                if str(symbol).strip()
            )
        )
        if isinstance(raw_custom_symbols, Sequence) and not isinstance(raw_custom_symbols, (str, bytes))
        else []
    )
    canonical_obj: Dict[str, Any] = {
        "universe_ref": universe_ref,
        "benchmark_symbol": benchmark_symbol,
        "filter": filter_expr,
        "order_by": order_by_expr,
        "top_n": top_n,
        "rebalance": rebalance,
        "weight_scheme": weight_scheme,
        "scope_mode": scope_mode,
        "scope_limit": scope_limit,
    }
    if custom_symbols:
        canonical_obj["custom_symbols"] = custom_symbols
    if cash_parking_symbol:
        canonical_obj["cash_parking_symbol"] = cash_parking_symbol
    if target_vol_pct is not None:
        canonical_obj["target_vol_pct"] = round(target_vol_pct, 4)
    if risk_overlay:
        canonical_obj["risk_overlay"] = risk_overlay
    canonical_payload = json.dumps(canonical_obj, sort_keys=True, ensure_ascii=False)

    return CompiledDslProgram(
        name_zh=str(data.get("name_zh") or data.get("name") or "自定义选股轮动策略").strip(),
        summary_plain_zh=str(
            data.get("summary_plain_zh")
            or data.get("description")
            or f"按条件筛选后取前 {top_n} 只标的，执行 {rebalance} 调仓。"
        ).strip(),
        universe_ref=universe_ref,
        filter_expr=filter_expr,
        order_by_expr=order_by_expr,
        top_n=top_n,
        rebalance=rebalance,
        weight_scheme=weight_scheme,
        benchmark_symbol=benchmark_symbol,
        referenced_fields=tuple(sorted(compiler.referenced_fields)),
        code_hash=compute_code_hash(canonical_payload),
        _filter_fn=filter_fn,
        _order_fn=order_fn,
        risk_overlay=risk_overlay,
        cash_parking_symbol=cash_parking_symbol,
        target_vol_pct=target_vol_pct,
        scope_mode=scope_mode,
        scope_limit=scope_limit,
    )


def get_dsl_reference_spec() -> Dict[str, Any]:
    """Return user-friendly & AI-friendly DSL syntax reference metadata."""
    return {
        "fields": list(DEFAULT_DSL_FIELDS),
        "functions": [
            {"name": k, "arity": v["arity"], "description_zh": v["desc_zh"]}
            for k, v in DSL_FUNCTION_SPECS.items()
        ],
        "rebalance_options": [
            {"value": "daily", "label_zh": "每日调仓"},
            {"value": "weekly", "label_zh": "每周调仓"},
            {"value": "monthly", "label_zh": "每月调仓"},
        ],
        "weight_schemes": [
            {"value": "equal", "label_zh": "等权分配"},
            {"value": "inverse_vol", "label_zh": "低波动加权（风险平价近似）"},
            {"value": "score_weighted", "label_zh": "按因子得分加权"},
        ],
        "scope_options": [
            {
                "value": SCOPE_MODE_LIMITED,
                "label_zh": "限定范围（按顺序取前 N 只）",
                "default_limit": DEFAULT_SCOPE_LIMIT,
                "max_limit": MAX_SCOPE_LIMIT,
            },
            {
                "value": SCOPE_MODE_FULL,
                "label_zh": "全量范围（标的池全部参与，超出能力上限时明确拒绝）",
                "max_limit": MAX_SCOPE_LIMIT,
            },
        ],
        "scope_modes": list(VALID_SCOPE_MODES),
        "examples": [
            {
                "name_zh": "趋势动量低波优选",
                "filter": "close > sma_50 and rsi_14 < 72 and volume_ratio_5_20 >= 0.8",
                "order_by": "0.6 * rank(ret_20d) - 0.4 * rank(volatility_20d)",
                "top_n": 8,
                "rebalance": "weekly",
                "weight_scheme": "inverse_vol",
            },
            {
                "name_zh": "回调缩量企稳性价比",
                "filter": "close > sma_200 and drawdown_60d >= 0.05 and drawdown_60d <= 0.22 and rsi_14 <= 52",
                "order_by": "0.5 * rank(ret_60d) + 0.5 * rank(cmf_20)",
                "top_n": 10,
                "rebalance": "weekly",
                "weight_scheme": "equal",
            },
        ],
    }
