"""QuantPilot AI 2.0 — Deterministic Natural-Language to L1 `dsl_ast` StrategySpec v2 Drafter.

Translates plain Chinese or English trading rules strictly into a declarative L1
`dsl_ast` `StrategySpecV2` payload (NEVER arbitrary Python code), runs the full
`compile_and_audit_spec` static audit (dimensional unit checks, zero-lookahead
enforcement, zero hardcoded cost overrides), and permanently locks
`source_origin="NL_AI"` and `lifecycle_stage="RESEARCH_DRAFT"` (`formal_eligible=False`).
"""

from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Optional, Tuple

import yaml

from strategy_spec.schema_v2 import (
    AuditViolation,
    ConsumerCapabilities,
    IdeaCard,
    IndicatorBinding,
    RiskConfig,
    StrategySpecV2,
    compile_and_audit_spec,
)

# Alias matching v2 architecture spec naming (`validate_strategy_spec_v2`).
validate_strategy_spec_v2 = compile_and_audit_spec

_PYTHON_CODE_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("PYTHON_IMPORT", re.compile(r"\b(?:import|from)\s+[a-zA-Z_][a-zA-Z0-9_]*", re.IGNORECASE)),
    ("PYTHON_DEF_CLASS", re.compile(r"\b(?:def|class|lambda)\s+[a-zA-Z_(]", re.IGNORECASE)),
    ("PYTHON_EXEC_EVAL", re.compile(r"\b(?:exec|eval|compile|__import__|open|subprocess|os\.system)\s*\(", re.IGNORECASE)),
    ("PYTHON_DUNDER", re.compile(r"__[a-zA-Z0-9_]+__")),
)

_LOOKAHEAD_SNIPPET_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"shift\s*\([^)]*-\s*\d+[^)]*\)", re.IGNORECASE),
    re.compile(r"[a-zA-Z_][a-zA-Z0-9_]*\.shift\s*\(\s*-\s*\d+\s*\)", re.IGNORECASE),
    re.compile(r"\blead\s*\([^)]*\)", re.IGNORECASE),
    re.compile(r"\bbfill\s*\([^)]*\)", re.IGNORECASE),
    re.compile(r"\bbackfill\s*\([^)]*\)", re.IGNORECASE),
    re.compile(r"\bfuture_[a-zA-Z0-9_]+", re.IGNORECASE),
    re.compile(r"\bnext_(?:open|close|high|low|bar)\b", re.IGNORECASE),
    re.compile(r"center\s*=\s*True", re.IGNORECASE),
)

_COST_OVERRIDE_PATTERNS: Tuple[Tuple[str, re.Pattern[str]], ...] = (
    ("slippage_bps", re.compile(r"slippage(?:_bps|_pct)?\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)", re.IGNORECASE)),
    ("commission_bps", re.compile(r"commission(?:_bps|_rate)?\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)", re.IGNORECASE)),
    ("slippage_bps", re.compile(r"(?:零滑点|0\s*滑点|滑点\s*[:=为]?\s*0|免滑点)", re.IGNORECASE)),
    ("commission", re.compile(r"(?:免手续费|零佣金|0\s*佣金|免佣金|手续费\s*[:=为]?\s*0)", re.IGNORECASE)),
)

_FORMAL_REQUEST_RE = re.compile(r"(?:\bFORMAL\b|正式信号|实盘下单|跳过验证|直接实盘)", re.IGNORECASE)

_EMA_LEN_RE = re.compile(r"(?:EMA\s*[-]?\s*(\d{1,3})|(\d{1,3})\s*(?:日|周期)?\s*EMA)", re.IGNORECASE)
_SMA_LEN_RE = re.compile(r"(?:SMA\s*[-]?\s*(\d{1,3})|(\d{1,3})\s*(?:日|周期)?\s*(?:SMA|均线))", re.IGNORECASE)
_ADX_COND_RE = re.compile(
    r"ADX(?:\s*\(?\d+\)?)?\s*(>=|<=|>|<|大于等于|大于|超过|高于)?\s*(-?\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_RSI_COND_RE = re.compile(
    r"RSI(?:_?\d+|\(\d+\))?\s*(<=|>=|<|>|低于|小于|跌破|大于|高于|超过)\s*(-?\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_ZSCORE_COND_RE = re.compile(
    r"Z(?:-?score|_?\d+)?\s*(<=|>=|<|>|低于|小于)\s*(-?\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
_VOL_RATIO_RE = re.compile(
    r"(?:放量|量比|volume[_\s]*ratio|rvol)\s*(?:>=|>|超过|大于|至少)?\s*(\d+(?:\.\d+)?)\s*倍?",
    re.IGNORECASE,
)
_STOP_ATR_RE = re.compile(
    r"(?:(\d+(?:\.\d+)?)\s*(?:倍\s*ATR|x\s*ATR|\*\s*ATR|ATR)\s*(?:止损|SL|stop)?|(?:止损|SL|stop)\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*(?:倍\s*ATR|x\s*ATR|ATR))",
    re.IGNORECASE,
)
_TP_R_RE = re.compile(
    r"(?:(\d+(?:\.\d+)?)\s*R\s*(?:止盈|TP|target)?|(?:止盈|TP|target)\s*[:：=]?\s*(\d+(?:\.\d+)?)\s*R)",
    re.IGNORECASE,
)
_MAX_HOLD_RE = re.compile(
    r"(?:最多持仓|最大持仓|持仓上限|最多持有|持有上限|max[_\s]*hold(?:ing)?|hold(?:ing)?\s*(?:up\s*to|max)?)\s*(?:不超过|最多)?\s*(\d{1,3})\s*(?:天|日|根|bars?|days?|个交易日)?",
    re.IGNORECASE,
)


def _infer_market(prompt: str, market_hint: Optional[str], symbol_hint: Optional[str]) -> str:
    if market_hint and market_hint.strip():
        return market_hint.strip().upper()
    sym = (symbol_hint or "").strip().upper()
    if sym.endswith(".SH") or sym.endswith(".SZ"):
        return "CN"
    if sym.endswith(".HK"):
        return "HK"
    if "-USDT" in sym or "-USD" in sym:
        return "CRYPTO"
    low = prompt.lower()
    if any(tok in low for tok in ("a股", "沪深", "科创", "创业板", "cn")):
        return "CN"
    if any(tok in low for tok in ("港股", "恒生", "hk")):
        return "HK"
    if any(tok in low for tok in ("加密", "币圈", "btc", "eth", "crypto")):
        return "CRYPTO"
    return "US"


def _infer_timeframe(prompt: str, tf_hint: Optional[str]) -> str:
    if tf_hint and tf_hint.strip():
        t = tf_hint.strip().lower()
        if t in ("15m", "1h", "4h", "1d", "1w", "1wk"):
            return "1wk" if t == "1w" else t
    low = prompt.lower()
    if re.search(r"(?:\b15m\b|15\s*分钟)", low):
        return "15m"
    if re.search(r"(?:\b4h\b|\b240m\b|4\s*小时)", low):
        return "4h"
    if re.search(r"(?:\b1h\b|\b60m\b|1\s*小时)", low):
        return "1h"
    if re.search(r"(?:\b1w\b|\b1wk\b|周线)", low):
        return "1wk"
    return "1d"


def _normalize_cmp_op(raw: Optional[str], default_op: str) -> str:
    tok = str(raw or "").strip()
    mapping = {
        ">": ">",
        ">=": ">=",
        "<": "<",
        "<=": "<=",
        "大于": ">",
        "超过": ">",
        "高于": ">",
        "大于等于": ">=",
        "低于": "<",
        "小于": "<",
        "跌破": "<",
    }
    return mapping.get(tok, default_op)


def _extract_lookahead_violation_expr(prompt: str) -> Optional[str]:
    """Return an explicit lookahead DSL fragment if present in prompt so the static auditor rejects it."""
    for pat in _LOOKAHEAD_SNIPPET_PATTERNS:
        m = pat.search(prompt)
        if m:
            raw = m.group(0).strip()
            low = raw.lower()
            if ".shift(" in low:
                return f"{raw} > close"
            if low.startswith("shift("):
                if "," not in raw:
                    # Handle shorthand `shift(-1)` -> canonical `shift(close, -1) > close`
                    inner = raw[raw.find("(") + 1 : raw.rfind(")")].strip()
                    return f"shift(close, {inner}) > close"
                return f"{raw} > close"
            if low.startswith("lead(") or low.startswith("bfill(") or low.startswith("backfill("):
                return f"{raw} > close"
            if low.startswith("future_") or low.startswith("next_"):
                return f"{raw} > close"
            if "center" in low:
                return "shift(close, 1, center=True) > close"
    return None


def _extract_forbidden_cost_override(prompt: str) -> Optional[Tuple[str, float]]:
    for key, pat in _COST_OVERRIDE_PATTERNS:
        m = pat.search(prompt)
        if m:
            if m.lastindex and m.group(1):
                try:
                    return key, float(m.group(1))
                except ValueError:
                    return key, 0.0
            return key, 0.0
    return None


def draft_strategy_spec_from_nl(
    prompt: str,
    *,
    symbol: Optional[str] = None,
    timeframe: Optional[str] = None,
    market: Optional[str] = None,
) -> Dict[str, Any]:
    """Deterministically compile Chinese/English natural language into a `RESEARCH_DRAFT` StrategySpecV2.

    Always compiles strictly to L1 `dsl_ast`, runs `validate_strategy_spec_v2` (`compile_and_audit_spec`),
    and permanently locks `source_origin="NL_AI"` & `lifecycle_stage="RESEARCH_DRAFT"`.
    """
    raw_prompt = str(prompt or "").strip()
    if len(raw_prompt) < 2:
        raise ValueError("Natural-language strategy prompt must contain at least 2 characters.")

    diagnostics_zh: List[str] = []

    # Guard 0: Reject arbitrary Python code injection immediately (L1 dsl_ast ONLY).
    for code, pat in _PYTHON_CODE_PATTERNS:
        if pat.search(raw_prompt):
            violation = AuditViolation(
                code="NL_ARBITRARY_PYTHON_FORBIDDEN",
                severity="ERROR",
                field="prompt",
                expression=raw_prompt[:120],
                message=(
                    f"Natural-language drafter strictly compiles to declarative L1 dsl_ast; "
                    f"arbitrary Python syntax ({code}) is prohibited."
                ),
            )
            return {
                "schema_version": "quantpilot.nl_draft/v2",
                "valid": False,
                "engine": "dsl_ast",
                "source_origin": "NL_AI",
                "lifecycle_stage": "RESEARCH_DRAFT",
                "formal_eligible": False,
                "nl_ai_locked_to_draft": True,
                "detected_template": "REJECTED_PYTHON_INJECTION",
                "parsed_parameters": {},
                "snapshot_hash": None,
                "spec_dict": None,
                "spec_yaml": "",
                "compiled_ir": None,
                "violations": [violation.model_dump()],
                "warnings": [],
                "diagnostics_zh": [
                    "拦截非法 Python 代码片段：自然语言草稿生成器仅允许编译为声明式 L1 dsl_ast 表达式。"
                ],
            }

    resolved_market = _infer_market(raw_prompt, market, symbol)
    resolved_tf = _infer_timeframe(raw_prompt, timeframe)
    low = raw_prompt.lower()

    if _FORMAL_REQUEST_RE.search(raw_prompt):
        diagnostics_zh.append(
            "安全门禁已生效：自然语言生成的策略草稿永久锁定为 RESEARCH_DRAFT（formal_eligible=false），禁止直通 FORMAL 或实盘。"
        )

    # Extract risk parameters (ATR stop, R take-profit, max holding bars)
    stop_mult = 2.0
    m_stop = _STOP_ATR_RE.search(raw_prompt)
    if m_stop:
        val_str = m_stop.group(1) or m_stop.group(2)
        if val_str:
            stop_mult = max(0.5, min(10.0, float(val_str)))

    tp_r_mult = 3.0
    m_tp = _TP_R_RE.search(raw_prompt)
    if m_tp:
        val_str = m_tp.group(1) or m_tp.group(2)
        if val_str:
            tp_r_mult = max(0.5, min(20.0, float(val_str)))

    max_hold = 15
    m_hold = _MAX_HOLD_RE.search(raw_prompt)
    if m_hold and m_hold.group(1):
        max_hold = max(1, min(252, int(m_hold.group(1))))

    # Extract indicator numeric parameters
    ema_lengths = [
        max(3, min(200, int(g1 or g2)))
        for g1, g2 in _EMA_LEN_RE.findall(raw_prompt)
        if (g1 or g2)
    ]
    sma_lengths = [
        max(5, min(250, int(g1 or g2)))
        for g1, g2 in _SMA_LEN_RE.findall(raw_prompt)
        if (g1 or g2)
    ]
    m_adx = _ADX_COND_RE.search(raw_prompt)
    m_rsi = _RSI_COND_RE.search(raw_prompt)
    m_z = _ZSCORE_COND_RE.search(raw_prompt)
    m_vr = _VOL_RATIO_RE.search(raw_prompt)

    vr_min = max(0.5, min(10.0, float(m_vr.group(1)))) if m_vr else None

    # Detect strategy archetype
    is_squeeze = any(tok in low for tok in ("squeeze", "ttm", "挤压", "布林", "肯特纳"))
    is_vwap_cmf = any(tok in low for tok in ("vwap", "cmf", "资金流", "量价代理"))
    is_rsi_mr = (
        any(tok in low for tok in ("均值回归", "超卖", "mean reversion", "reversion", "z-score", "zscore"))
        or (m_rsi is not None and not is_squeeze and "突破" not in raw_prompt and "trend" not in low)
    )

    parsed_params: Dict[str, Any] = {
        "market": resolved_market,
        "timeframe": resolved_tf,
        "stop_loss_atr_mult": stop_mult,
        "take_profit_r_mult": tp_r_mult,
        "max_holding_bars": max_hold,
    }
    if symbol and symbol.strip():
        parsed_params["symbol"] = symbol.strip().upper()

    hard_gates: List[str] = []
    entry_clauses: List[str] = []
    exit_clauses: List[str] = []
    bindings: List[IndicatorBinding] = []

    if is_squeeze:
        template_code = "TTM_SQUEEZE_BREAKOUT"
        family = "VOLATILITY_BREAKOUT"
        ema_len = ema_lengths[0] if ema_lengths else 20
        slow_len = ema_lengths[1] if len(ema_lengths) >= 2 else max(50, ema_len * 2)
        vr_val = vr_min if vr_min is not None else 1.3
        parsed_params.update({"ema_fast": ema_len, "ema_slow": slow_len, "volume_ratio_min": vr_val})
        title = f"NL 草稿 · TTM Squeeze 波动率挤压突破 ({resolved_tf})"
        bindings = [
            IndicatorBinding(
                alias="squeeze_rel",
                fn="ttm_squeeze",
                output_field="squeeze_release",
                unit="BOOL",
                smoothing_method="sma",
                params={"bb_len": 20, "kc_mult": 1.5},
            ),
            IndicatorBinding(alias="ema_fast", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": ema_len}),
            IndicatorBinding(alias="ema_slow", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": slow_len}),
            IndicatorBinding(
                alias="vr_1_20",
                fn="volume_ratio",
                unit="VOL_RATIO",
                smoothing_method="sma",
                params={"short_win": 1, "long_win": 20},
            ),
            IndicatorBinding(alias="atr_14", fn="atr", unit="ATR", smoothing_method="wilder", params={"length": 14}),
        ]
        hard_gates = ["close >= ema_slow"]
        entry_clauses = ["squeeze_rel == True", "close > ref_high(20)", f"vr_1_20 >= {vr_val:g}"]
        exit_clauses = ["close < ema_fast"]
        expected_regimes = ["UP_LOW_VOL", "RANGE_LOW_VOL"]
        failure_modes = ["RANGE_HIGH_VOL", "FALSE_BREAKOUT_REVERSAL"]
    elif is_rsi_mr:
        template_code = "RSI_MEAN_REVERSION"
        family = "MEAN_REVERSION"
        sma_len = sma_lengths[0] if sma_lengths else 200
        ema_exit_len = ema_lengths[0] if ema_lengths else 10
        rsi_op = _normalize_cmp_op(m_rsi.group(1), "<") if m_rsi else "<"
        # Preserve exact numeric literal (e.g. 0.7) so compile_and_audit_spec catches scale mismatch!
        rsi_thr = float(m_rsi.group(2)) if m_rsi else 34.0
        z_thr = float(m_z.group(2)) if m_z else None
        parsed_params.update({"sma_trend": sma_len, "ema_exit": ema_exit_len, "rsi_threshold": rsi_thr})
        title = f"NL 草稿 · Wilder RSI 均值回归 ({resolved_tf})"
        bindings = [
            IndicatorBinding(alias="sma_trend", fn="sma", unit="PRICE", smoothing_method="sma", params={"length": sma_len}),
            IndicatorBinding(alias="ema_exit", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": ema_exit_len}),
            IndicatorBinding(alias="rsi_14", fn="rsi", unit="RATIO_0_100", smoothing_method="wilder", params={"length": 14}),
            IndicatorBinding(alias="atr_14", fn="atr", unit="ATR", smoothing_method="wilder", params={"length": 14}),
        ]
        if z_thr is not None:
            bindings.append(
                IndicatorBinding(alias="z_20", fn="rolling_zscore", unit="ZSCORE", smoothing_method="none", params={"length": 20})
            )
            parsed_params["zscore_threshold"] = z_thr
        hard_gates = ["close > sma_trend"]
        if z_thr is not None:
            entry_clauses = [f"(rsi_14 {rsi_op} {rsi_thr:g} or z_20 <= {z_thr:g})"]
        else:
            entry_clauses = [f"rsi_14 {rsi_op} {rsi_thr:g}"]
        exit_clauses = ["close > ema_exit", "rsi_14 >= 60"]
        expected_regimes = ["RANGE_LOW_VOL", "UP_LOW_VOL", "UP_NORMAL"]
        failure_modes = ["DOWN_TREND", "CRISIS_GAP_DOWN"]
    elif is_vwap_cmf:
        template_code = "VWAP_CMF_FLOW"
        family = "VOLUME_ORDERFLOW"
        ema_len = ema_lengths[0] if ema_lengths else 20
        slow_len = ema_lengths[1] if len(ema_lengths) >= 2 else max(50, ema_len * 2)
        vr_val = vr_min if vr_min is not None else 1.1
        parsed_params.update({"ema_fast": ema_len, "ema_slow": slow_len, "volume_ratio_min": vr_val})
        title = f"NL 草稿 · RollingVWAP + CMF 量价代理 ({resolved_tf})"
        bindings = [
            IndicatorBinding(alias="vwap_20", fn="rolling_vwap", unit="PRICE", smoothing_method="none", params={"length": 20}),
            IndicatorBinding(alias="ema_fast", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": ema_len}),
            IndicatorBinding(alias="ema_slow", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": slow_len}),
            IndicatorBinding(alias="cmf_20", fn="cmf", unit="PCT", smoothing_method="none", params={"length": 20}),
            IndicatorBinding(
                alias="vr_5_20",
                fn="volume_ratio",
                unit="VOL_RATIO",
                smoothing_method="sma",
                params={"short_win": 5, "long_win": 20},
            ),
            IndicatorBinding(alias="atr_14", fn="atr", unit="ATR", smoothing_method="wilder", params={"length": 14}),
        ]
        hard_gates = ["close > ema_slow"]
        entry_clauses = ["close > vwap_20", "ema_fast > ema_slow", "cmf_20 >= 0.03", f"vr_5_20 >= {vr_val:g}"]
        exit_clauses = ["close < vwap_20", "cmf_20 < -0.02"]
        expected_regimes = ["UP_LOW_VOL", "UP_NORMAL", "RANGE_LOW_VOL"]
        failure_modes = ["RANGE_HIGH_VOL", "DOWN_TREND"]
    else:
        template_code = "TREND_BREAKOUT_EMA_ADX"
        family = "TREND_FOLLOWING"
        ema_fast_len = ema_lengths[0] if ema_lengths else 20
        ema_slow_len = ema_lengths[1] if len(ema_lengths) >= 2 else None
        adx_op = _normalize_cmp_op(m_adx.group(1), ">=") if m_adx else ">="
        adx_thr = float(m_adx.group(2)) if m_adx else 20.0
        vr_val = vr_min if vr_min is not None else 1.2
        parsed_params.update(
            {
                "ema_fast": ema_fast_len,
                "adx_threshold": adx_thr,
                "volume_ratio_min": vr_val,
            }
        )
        title = f"NL 草稿 · EMA{ema_fast_len} + Wilder ADX 趋势突破 ({resolved_tf})"
        bindings = [
            IndicatorBinding(alias="ema_fast", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": ema_fast_len}),
            IndicatorBinding(
                alias="adx_14",
                fn="adx",
                output_field="adx",
                unit="RATIO_0_100",
                smoothing_method="wilder",
                params={"length": 14},
            ),
            IndicatorBinding(
                alias="vr_5_20",
                fn="volume_ratio",
                unit="VOL_RATIO",
                smoothing_method="sma",
                params={"short_win": 5, "long_win": 20},
            ),
            IndicatorBinding(alias="atr_14", fn="atr", unit="ATR", smoothing_method="wilder", params={"length": 14}),
        ]
        if ema_slow_len is not None and ema_slow_len > ema_fast_len:
            bindings.insert(
                1,
                IndicatorBinding(alias="ema_slow", fn="ema", unit="PRICE", smoothing_method="ema", params={"length": ema_slow_len}),
            )
            parsed_params["ema_slow"] = ema_slow_len
            entry_clauses.append("ema_fast > ema_slow")
            exit_clauses = ["ema_fast < ema_slow", "close < ema_slow"]
        else:
            exit_clauses = ["close < ema_fast"]

        hard_gates = [f"adx_14 {adx_op} {adx_thr:g}"]
        entry_clauses.extend(
            [
                "close > ema_fast",
                f"vr_5_20 >= {vr_val:g}",
                "(close - ema_fast) <= 2.5 * atr_14",
            ]
        )
        if m_rsi is not None:
            rsi_op = _normalize_cmp_op(m_rsi.group(1), "<")
            rsi_thr = float(m_rsi.group(2))
            bindings.append(
                IndicatorBinding(alias="rsi_14", fn="rsi", unit="RATIO_0_100", smoothing_method="wilder", params={"length": 14})
            )
            entry_clauses.append(f"rsi_14 {rsi_op} {rsi_thr:g}")
            parsed_params["rsi_threshold"] = rsi_thr
        expected_regimes = ["UP_LOW_VOL", "UP_NORMAL"]
        failure_modes = ["RANGE_HIGH_VOL", "SIDEWAYS_WHIPSAW"]

    # Propagate explicit lookahead snippets from prompt into entry_dsl so static compiler catches them!
    lookahead_expr = _extract_lookahead_violation_expr(raw_prompt)
    if lookahead_expr is not None:
        entry_clauses.append(lookahead_expr)
        diagnostics_zh.append(f"检测到疑似前视表达式 `{lookahead_expr}`，已交由静态编译器强制拦截。")

    # Propagate explicit cross-unit comparison like `close > rsi_14` if explicitly typed in prompt.
    if re.search(r"\bclose\s*[<>]=?\s*rsi(?:_14)?\b", low):
        if not any(b.alias == "rsi_14" for b in bindings):
            bindings.append(
                IndicatorBinding(alias="rsi_14", fn="rsi", unit="RATIO_0_100", smoothing_method="wilder", params={"length": 14})
            )
        entry_clauses.append("close > rsi_14")
        diagnostics_zh.append("检测到跨量纲比较 `close > rsi_14`，已交由静态编译器拦截。")

    prompt_digest = hashlib.sha256(
        f"{resolved_market}|{resolved_tf}|{raw_prompt}".encode("utf-8")
    ).hexdigest()[:10]
    spec_id = f"nl_draft_{template_code.lower()}_{prompt_digest}"

    extra_cost_override = _extract_forbidden_cost_override(raw_prompt)
    spec_kwargs: Dict[str, Any] = {
        "api_version": "quantpilot.strategy/v2",
        "id": spec_id,
        "version": "2.0.0",
        "title": title,
        "family": family,
        "market": resolved_market,
        "timeframe": resolved_tf,
        "direction": "LONG_ONLY",
        "source_origin": "NL_AI",
        "lifecycle_stage": "RESEARCH_DRAFT",
        "engine": "dsl_ast",
        "idea_card": IdeaCard(
            hypothesis=f"自然语言草稿假设：{raw_prompt[:240]}",
            expected_regimes=expected_regimes,
            known_failure_modes=failure_modes,
            invalidation_criteria="2× 真实成本压力下净收益转负或 12 阶段样本外验证未通过。",
        ),
        "indicator_bindings": bindings,
        "hard_gates": hard_gates,
        "entry_dsl": " and ".join(entry_clauses),
        "exit_dsl": " or ".join(exit_clauses),
        "risk": RiskConfig(
            stop_loss_atr_mult=stop_mult,
            take_profit_r_mult=tp_r_mult,
            max_holding_bars=max_hold,
        ),
        "execution_timing": "NEXT_OPEN",
        "cost_profile": "MARKET_REALISTIC",
        "stress_multiplier": 1.0,
        "consumer_capabilities": ConsumerCapabilities(),
        "params": {
            "nl_template": template_code,
            "nl_prompt_sha256": prompt_digest,
        },
    }
    if extra_cost_override is not None:
        cost_key, cost_val = extra_cost_override
        spec_kwargs[cost_key] = cost_val
        diagnostics_zh.append(
            f"检测到禁止的自定义交易成本覆写 `{cost_key}={cost_val}`，所有滑点与佣金必须走 execution_model.py。"
        )

    spec = StrategySpecV2.model_validate(spec_kwargs)
    audit = validate_strategy_spec_v2(spec)
    spec_dict = spec.model_dump(mode="json")
    spec_yaml = yaml.safe_dump(spec_dict, sort_keys=False, allow_unicode=True)

    if audit.ok:
        diagnostics_zh.append(
            f"已确定性编译为 L1 dsl_ast（模板 {template_code}），通过量纲、零前视与零硬编码成本静态审计，永久锁定 RESEARCH_DRAFT。"
        )
    else:
        for v in audit.violations:
            diagnostics_zh.append(f"[{v.code}] {v.message}")

    return {
        "schema_version": "quantpilot.nl_draft/v2",
        "valid": bool(audit.ok),
        "engine": "dsl_ast",
        "source_origin": "NL_AI",
        "lifecycle_stage": "RESEARCH_DRAFT",
        "formal_eligible": False,
        "nl_ai_locked_to_draft": True,
        "detected_template": template_code,
        "parsed_parameters": parsed_params,
        "snapshot_hash": audit.snapshot_hash,
        "spec_dict": spec_dict,
        "spec_yaml": spec_yaml,
        "compiled_ir": audit.compiled_ir.model_dump() if audit.compiled_ir else None,
        "violations": [v.model_dump() for v in audit.violations],
        "warnings": [w.model_dump() for w in audit.warnings],
        "diagnostics_zh": diagnostics_zh,
    }
