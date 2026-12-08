"""Evidence-Grounded AI Research Brief Service (`GET /api/research/{symbol}`).

Enforces non-negotiable data-honesty & security invariants:
- Single-pass data fetch (AI-5): fetches quote, bars, benchmark bars,
  fundamentals, and market overview once and passes them into `ScoreFusionEngine`.
- Deterministic `[E1]..[En]` evidence anchors (INV-06, AI-8) covering market
  quote/technicals, profitability/cashflow, growth/valuation/digestion,
  financial health, risk/drawdown/earnings/VIX, and 3D quant scores/consensus.
- Strict separation of `facts`, `inferences`, `falsification_conditions`, and
  optional `ai_interpretation` (LLM prose NEVER bleeds into deterministic blocks).
- Full null safety (AI-1..AI-4): missing metrics format explicitly as "数据暂缺"
  and are listed in `unavailable_metrics`.
- Server-side credential isolation (INV-07, AI-6, AI-7): raw API keys NEVER
  appear in responses, errors, or logs; LLM errors degrade cleanly to
  `generation_mode="deterministic_evidence_brief"`, `llm_status="error_fallback"`,
  `ai_interpretation=None` with sanitized `llm_error`.
"""

from __future__ import annotations

import copy
import logging
import math
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from config import resolve_llm_config
from data_gateway.gateway import gateway
from data_gateway.quality import QualityStatus
from data_gateway.symbols import resolve_symbol_identity
from decision.matrix import DecisionMatrixEngine
from scoring.fusion import ScoreFusionEngine, _market_benchmark_symbol
from scoring.indicators import compute_technical_indicators

logger = logging.getLogger(__name__)

_SECRET_PATTERN = re.compile(
    r"(?:Bearer\s+\S+|sk-[A-Za-z0-9_\-]{6,}|api[_-]?key\s*[:=]\s*\S+)",
    re.IGNORECASE,
)
_EVIDENCE_REF_RE = re.compile(r"\[(E\d+)\]")


class ResearchDataUnavailableError(RuntimeError):
    """Raised when no valid price/quote data can be retrieved for a symbol."""


def sanitize_llm_error(raw_error: str, secret: str = "") -> str:
    """Remove any credential or Bearer token fragments before returning/logging."""
    text = str(raw_error or "").strip()
    if secret:
        text = text.replace(secret, "[REDACTED]")
    text = _SECRET_PATTERN.sub("[REDACTED]", text)
    if len(text) > 220:
        text = text[:220] + "..."
    return text or "LLM request failed"


def _finite(val: Any) -> Optional[float]:
    if val is None or isinstance(val, bool):
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _fmt_pct(val: Any, signed: bool = False) -> str:
    v = _finite(val)
    if v is None:
        return "数据暂缺"
    pct = v * 100.0
    return f"{pct:+.1f}%" if signed else f"{pct:.1f}%"


def _fmt_num(val: Any, suffix: str = "", digits: int = 2) -> str:
    v = _finite(val)
    if v is None:
        return "数据暂缺"
    return f"{v:.{digits}f}{suffix}"


def _fmt_mcap(val: Any, currency: str) -> str:
    v = _finite(val)
    if v is None or v <= 0:
        return "数据暂缺"
    if v >= 1e12:
        return f"{v / 1e12:.2f}T {currency}"
    if v >= 1e9:
        return f"{v / 1e9:.2f}B {currency}"
    if v >= 1e6:
        return f"{v / 1e6:.2f}M {currency}"
    return f"{v:,.0f} {currency}"


def _call_llm_synthesis(
    llm_cfg: Dict[str, Any],
    canonical: str,
    evidences: List[Dict[str, Any]],
    risk_lock_reasons: Optional[List[str]] = None,
) -> tuple[Optional[Dict[str, Any]], str, Optional[str]]:
    """Invoke OpenAI-compatible chat completions endpoint with strict grounding."""
    api_key = llm_cfg.get("api_key") or ""
    if not api_key:
        return None, "not_configured", None

    provider = str(llm_cfg.get("provider") or "openai_compatible")
    model = str(llm_cfg.get("model") or "gpt-4o-mini")
    base_url = str(llm_cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
    timeout = float(llm_cfg.get("timeout_seconds") or 15.0)

    valid_ids = [e["id"] for e in evidences]
    valid_set = set(valid_ids)
    prompt_facts = "\n".join(
        f"[{e['id']}] ({e['category']}) {e['fact']} (Source: {e['source']}, AsOf: {e['as_of']})"
        for e in evidences
    )
    id_range = f"[{valid_ids[0]}]-[{valid_ids[-1]}]"

    risk_cage = ""
    if risk_lock_reasons:
        risk_cage = (
            f" 【系统硬风控锁定生效：{'；'.join(risk_lock_reasons)}】"
            "当前严禁任何左侧抄底、重仓买入或加杠杆做多建议，必须优先强调防守与等待右侧企稳。"
        )

    system_content = (
        "你是 QuantPilot AI 机构级投研分析师。严禁编造任何未在证据列表中出现的财务、估值或行情数字。"
        f"所有引用的核心结论必须标注 {id_range} 证据编号，并清晰区分【事实】【推断】【证伪条件】。"
        f"禁止给出确定性收益承诺或直接买入指令。{risk_cage}"
    )
    user_content = (
        f"请严格基于以下已核验实盘证据，为 {canonical} 撰写 260 字以内的核心投研解读：\n"
        f"{prompt_facts}"
    )

    try:
        if provider == "anthropic":
            resp = httpx.post(
                f"{base_url}/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "temperature": 0.2,
                    "max_tokens": 600,
                    "system": system_content,
                    "messages": [{"role": "user", "content": user_content}],
                },
                timeout=timeout,
            )
            if resp.status_code != 200:
                err_msg = sanitize_llm_error(f"HTTP {resp.status_code}", api_key)
                logger.warning("LLM synthesis HTTP error for %s: %s", canonical, err_msg)
                return None, "error_fallback", err_msg
            body = resp.json()
            blocks = body.get("content") if isinstance(body, dict) else None
            texts = [b.get("text", "") for b in (blocks or []) if isinstance(b, dict) and b.get("type") == "text"]
            content = "\n".join(t.strip() for t in texts if t and t.strip()).strip()
            if not content:
                return None, "error_fallback", "LLM returned empty content"
        else:
            headers = {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            }
            payload = {
                "model": model,
                "temperature": 0.2,
                "max_tokens": 600,
                "messages": [
                    {"role": "system", "content": system_content},
                    {"role": "user", "content": user_content},
                ],
            }
            resp = httpx.post(
                f"{base_url}/chat/completions",
                headers=headers,
                json=payload,
                timeout=timeout,
            )
            if resp.status_code != 200:
                err_msg = sanitize_llm_error(f"HTTP {resp.status_code}", api_key)
                logger.warning("LLM synthesis HTTP error for %s: %s", canonical, err_msg)
                return None, "error_fallback", err_msg

            body = resp.json()
            choices = body.get("choices") if isinstance(body, dict) else None
            if not isinstance(choices, list) or not choices:
                return None, "error_fallback", "LLM returned empty choices"

            msg = choices[0].get("message") if isinstance(choices[0], dict) else None
            content = msg.get("content") if isinstance(msg, dict) else None
            if not isinstance(content, str) or not content.strip():
                return None, "error_fallback", "LLM returned empty content"
            content = content.strip()

        cited = [m for m in _EVIDENCE_REF_RE.findall(content) if m in valid_set]
        # Preserve deduplicated order; if model omitted explicit tags, anchor to all provided evidences
        dedup_refs = list(dict.fromkeys(cited)) if cited else list(valid_ids)

        return (
            {
                "type": "ai_interpretation",
                "provider": provider,
                "model": model,
                "content": content,
                "evidence_refs": dedup_refs,
            },
            "ok",
            None,
        )
    except Exception as exc:
        err_msg = sanitize_llm_error(f"{type(exc).__name__}: {exc}", api_key)
        logger.warning("LLM synthesis degraded to deterministic brief for %s: %s", canonical, err_msg)
        return None, "error_fallback", err_msg


_STANCE_LABEL: Dict[str, str] = {"BULLISH": "偏多", "NEUTRAL": "中性", "BEARISH": "偏空"}


def _research_stance(
    decision: Dict[str, Any],
    inv_score: float,
    tim_score: float,
    rsk_score: float,
) -> str:
    """把研究结论压成三档立场（确定性规则，可被测试与审计）。

    与决策矩阵同源：阈值优先取 decision["thresholds"]，改配置即改口径。
    - L1 或风险 >= L1 警戒线 → 偏空；
    - L2 或 (投资 >= L2 线 且 时机 >= L2 线 且 风险 <= L2 线) → 偏多；
    - 其余 → 中性。
    """
    thresholds = (decision or {}).get("thresholds") or {}
    l1_risk = float(thresholds.get("l1_max_risk_trigger", 75.0))
    l2_inv = float(thresholds.get("l2_min_investment", 75.0))
    l2_tim = float(thresholds.get("l2_min_timing", 68.0))
    l2_risk = float(thresholds.get("l2_max_risk", 45.0))
    level = str((decision or {}).get("level") or "").upper()
    if level == "L1" or rsk_score >= l1_risk:
        return "BEARISH"
    if level == "L2" or (inv_score >= l2_inv and tim_score >= l2_tim and rsk_score <= l2_risk):
        return "BULLISH"
    return "NEUTRAL"


def _signal_direction(action: Optional[str]) -> str:
    act = str(action or "").strip().upper()
    if act in ("ENTRY", "INCREASE", "BUY", "LONG"):
        return "LONG"
    if act in ("EXIT", "REDUCE", "SELL", "STOP", "CLOSE"):
        return "EXIT"
    return "UNKNOWN"


def _latest_formal_signal(
    canonical: str,
) -> tuple[Optional[Dict[str, Any]], Optional[str]]:
    """最新一条策略账本信号，返回 `(signal, error)`。

    必须区分"没有信号"与"账本读不到"：前者是 NO_FORMAL_SIGNAL，后者只能说
    账本不可用，绝不能把取数失败写成"没有信号"（红线：缺数据不得伪装成结论）。
    """
    try:
        from engine.deployments.deployment_runner import list_formal_signals_ledger

        res = list_formal_signals_ledger(symbol=canonical, limit=1)
        items = res.get("items") or []
        if items and isinstance(items[0], dict):
            return items[0], None
        return None, None
    except Exception as exc:  # 账本不可用不应影响研究简报
        logger.debug("Research signal ledger unavailable for %s: %s", canonical, exc)
        return None, type(exc).__name__


def _signal_consistency(
    stance: str,
    signal: Optional[Dict[str, Any]],
    ledger_error: Optional[str] = None,
) -> Dict[str, Any]:
    """研究立场与策略账本的方向对照。

    严格区分"正式策略信号"与"研究观察"：只有 classification == "FORMAL" 才叫正式信号。
    方向相反时按更保守的一方处理，并如实写"冲突"，不强行统一口径。
    """
    label = _STANCE_LABEL.get(stance, "中性")
    if ledger_error:
        return {
            "research_stance": stance,
            "research_stance_label_zh": label,
            "status": "LEDGER_UNAVAILABLE",
            "status_label_zh": "账本不可用",
            "formal": False,
            "formal_signal": None,
            "explanation_zh": (
                f"无法读取策略账本（{ledger_error}），本次不能判断研究结论与信号是否一致；"
                "这不等同于「没有信号」。"
            ),
        }
    if not signal:
        return {
            "research_stance": stance,
            "research_stance_label_zh": label,
            "status": "NO_FORMAL_SIGNAL",
            "status_label_zh": "无策略信号",
            "formal": False,
            "formal_signal": None,
            "explanation_zh": "策略账本当前没有该标的的信号可对照；本结论仅为研究观察。",
        }

    classification = str(signal.get("classification") or "").upper()
    is_formal = classification == "FORMAL"
    prefix = "正式策略信号" if is_formal else "研究观察信号"
    direction = _signal_direction(signal.get("action"))
    formal = {
        "id": signal.get("id"),
        "uid": signal.get("signal_uid"),
        "strategy_name_zh": signal.get("strategy_name_zh"),
        "classification": classification,
        "is_formal": is_formal,
        "action": signal.get("action"),
        "direction": direction,
        "bar_date": signal.get("bar_date"),
        "valid_until_date": signal.get("valid_until_date"),
        "timeframe": signal.get("timeframe"),
        "reference_price": signal.get("reference_price"),
        "invalidation_price": signal.get("invalidation_price"),
        "opportunity_status": signal.get("opportunity_status"),
        "reason_zh": signal.get("reason_zh"),
    }

    if stance == "NEUTRAL":
        status, status_label = "RESEARCH_NEUTRAL", "研究未确认"
        explanation = (
            f"研究立场中性；最新{prefix}为 {signal.get('action')}（{signal.get('bar_date')}），"
            "未形成同向确认。"
        )
    elif direction == "UNKNOWN":
        status, status_label = "UNKNOWN_DIRECTION", "方向未标注"
        explanation = f"最新{prefix}未标注可比较的方向（action={signal.get('action')}）。"
    elif (stance == "BULLISH" and direction == "LONG") or (
        stance == "BEARISH" and direction == "EXIT"
    ):
        status, status_label = "ALIGNED", "方向一致"
        explanation = (
            f"研究立场{label}，与最新{prefix}（{signal.get('action')}，{signal.get('bar_date')}）方向一致。"
        )
    else:
        status, status_label = "CONFLICT", "方向冲突"
        explanation = (
            f"研究立场{label}，但最新{prefix}为 {signal.get('action')}（{signal.get('bar_date')}）："
            "两者方向相反，按更保守的一方处理。"
        )

    return {
        "research_stance": stance,
        "research_stance_label_zh": label,
        "status": status,
        "status_label_zh": status_label,
        "formal": is_formal,
        "formal_signal": formal,
        "explanation_zh": explanation,
    }


#: 研究简报缓存：同一标的 + 同一 as_of 在 TTL 内复用同一份结果。
#: 目的不是省算力，而是让"个股研究 / 交易机会 / 日报"看到同一份结论，
#: 避免同一时刻两个页面各算一遍、结论还不一致。价格与数据时间随简报返回，
#: 缓存块如实写出 hit / stored_at，不伪装成实时。
RESEARCH_CACHE_TTL_SECONDS = 120.0
RESEARCH_CACHE_MAX_ENTRIES = 128

_RESEARCH_CACHE: Dict[str, Dict[str, Any]] = {}
_RESEARCH_CACHE_LOCK = threading.Lock()


def clear_research_cache() -> None:
    with _RESEARCH_CACHE_LOCK:
        _RESEARCH_CACHE.clear()


def _research_cache_key(canonical: str, as_of_utc: Optional[str]) -> str:
    return f"{canonical}|{(as_of_utc or '').strip()}"


def _research_cache_get(key: str) -> Optional[tuple[Dict[str, Any], float]]:
    """返回 `(payload, stored_at)`；命中时 stored_at 必须是写入时间，不能取当前时间。"""
    with _RESEARCH_CACHE_LOCK:
        entry = _RESEARCH_CACHE.get(key)
        if entry is None:
            return None
        stored_at = float(entry.get("stored_at") or 0.0)
        if time.time() - stored_at > RESEARCH_CACHE_TTL_SECONDS:
            _RESEARCH_CACHE.pop(key, None)
            return None
        payload = entry.get("payload")
        if not isinstance(payload, dict):
            return None
        return copy.deepcopy(payload), stored_at


def _research_cache_put(key: str, payload: Dict[str, Any], stored_at: float) -> None:
    with _RESEARCH_CACHE_LOCK:
        if len(_RESEARCH_CACHE) >= RESEARCH_CACHE_MAX_ENTRIES and key not in _RESEARCH_CACHE:
            oldest = min(
                _RESEARCH_CACHE.items(), key=lambda item: item[1].get("stored_at", 0.0)
            )[0]
            _RESEARCH_CACHE.pop(oldest, None)
        _RESEARCH_CACHE[key] = {"stored_at": stored_at, "payload": copy.deepcopy(payload)}


def _with_cache_meta(
    payload: Dict[str, Any], *, hit: bool, stored_at: Optional[float] = None
) -> Dict[str, Any]:
    result = copy.deepcopy(payload)
    stamp = stored_at if stored_at is not None else time.time()
    result["cache"] = {
        "hit": bool(hit),
        "ttl_seconds": RESEARCH_CACHE_TTL_SECONDS,
        "stored_at": datetime.fromtimestamp(stamp, tz=timezone.utc).isoformat(),
        "note_zh": (
            "命中进程内缓存：结论与上次生成时完全一致；价格与数据时间见 provenance。"
            if hit
            else "本次重新计算并写入缓存（120 秒内同标的同切点复用）。"
        ),
    }
    return result



# ---------------------------------------------------------------------------
# 六维研究角色（确定性）：基本面 / 估值 / 趋势 / 量价 / 事件 / 波动
# ---------------------------------------------------------------------------
# 产品要求：不同研究角色基于结构化事实独立判断，允许相互矛盾，不强制达成一致。
# 这些角色不调用 LLM，只做可复现的规则判断；每条结论都能指回真实输入或明确说"缺数据"。

_ROLE_LABELS: Dict[str, str] = {
    "fundamentals": "基本面与财务质量",
    "valuation": "估值与成长预期",
    "trend": "趋势与价格结构",
    "volume": "成交量与资金行为",
    "events": "事件与新闻信息",
    "volatility": "波动率与风险敞口",
}

_STANCE_TEXT: Dict[str, str] = {"BULLISH": "偏多", "NEUTRAL": "中性", "BEARISH": "偏空"}


def _band(
    value: Any,
    thresholds: List[tuple[float, float]],
    *,
    higher_is_better: bool = True,
) -> Optional[float]:
    """按阈值给 0..1 分；value 缺失返回 None。

    - higher_is_better=True：阈值从高到低，返回第一个"value >= threshold"的分；
    - higher_is_better=False：阈值从低到高，返回第一个"value <= threshold"的分（越低越好）。
    """
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    if higher_is_better:
        for threshold, score in thresholds:
            if number >= threshold:
                return score
    else:
        for threshold, score in thresholds:
            if number <= threshold:
                return score
    return 0.0


def _avg(values: List[Optional[float]]) -> Optional[float]:
    usable = [value for value in values if value is not None]
    if not usable:
        return None
    return sum(usable) / len(usable)


def _role_entry(
    role: str,
    score: Optional[float],
    points: List[str],
    missing: List[str],
    evidence_refs: List[str],
    *,
    note_zh: Optional[str] = None,
) -> Dict[str, Any]:
    if score is None:
        stance = "NEUTRAL"
        confidence = "LOW"
    else:
        stance = "BULLISH" if score >= 0.67 else ("BEARISH" if score <= 0.34 else "NEUTRAL")
        confidence = "HIGH" if (not missing and len(points) >= 2) else ("MEDIUM" if len(missing) <= 2 else "LOW")
    return {
        "role": role,
        "label_zh": _ROLE_LABELS[role],
        "stance": stance,
        "stance_label_zh": _STANCE_TEXT[stance],
        "score": round(score, 4) if score is not None else None,
        "confidence": confidence,
        "points": points,
        "missing": missing,
        "evidence_refs": evidence_refs,
        "note_zh": note_zh,
    }


def derive_research_roles(
    *,
    score_res: Dict[str, Any],
    indicators: Dict[str, Any],
    digestion: Dict[str, Any],
    fundamentals: Dict[str, Any],
) -> Dict[str, Any]:
    """把真实输入拆成六个角色的独立判断，并显式列出互相矛盾之处。"""
    prov = score_res.get("provenance") or {}
    inv_inputs = (prov.get("investment") or {}).get("measured_inputs") or {}
    tim_inputs = (prov.get("timing") or {}).get("measured_inputs") or {}
    rsk_inputs = (prov.get("risk") or {}).get("measured_inputs") or {}

    roles: List[Dict[str, Any]] = []

    # 1) 基本面与财务质量
    fund_checks = [
        ("毛利率", _band(inv_inputs.get("gross_margin"), [(0.4, 1.0), (0.2, 0.5)])),
        ("营业利润率", _band(inv_inputs.get("operating_margin"), [(0.15, 1.0), (0.05, 0.5)])),
        ("ROE", _band(inv_inputs.get("roe"), [(0.15, 1.0), (0.08, 0.5)])),
        ("营收同比", _band(inv_inputs.get("revenue_growth_yoy"), [(0.10, 1.0), (0.0, 0.5)])),
        ("净利同比", _band(inv_inputs.get("earnings_growth_yoy"), [(0.10, 1.0), (0.0, 0.5)])),
        ("资产负债率", _band(inv_inputs.get("debt_to_equity"), [(50.0, 1.0), (100.0, 0.5)], higher_is_better=False)),
        ("流动比率", _band(inv_inputs.get("current_ratio"), [(1.5, 1.0), (1.0, 0.5)])),
        ("自由现金流/营收", _band(inv_inputs.get("fcf_to_revenue"), [(0.10, 1.0), (0.0, 0.5)])),
    ]
    fund_scores = {name: value for name, value in fund_checks}
    fund_missing = [name for name, value in fund_checks if value is None]
    fund_points = []
    for name, key in (("毛利率", "gross_margin"), ("ROE", "roe"), ("营收同比", "revenue_growth_yoy")):
        raw = inv_inputs.get(key)
        if raw is not None:
            fund_points.append(f"{name} {float(raw) * 100:.1f}%")
    roles.append(
        _role_entry(
            "fundamentals",
            _avg(list(fund_scores.values())),
            fund_points,
            fund_missing,
            ["E2", "E3"],
        )
    )

    # 2) 估值与成长预期
    pe = inv_inputs.get("pe_ttm", digestion.get("pe_ttm"))
    peg = digestion.get("peg", inv_inputs.get("peg_ratio"))
    digestion_years = digestion.get("digestion_years")
    val_checks = {
        "PE(TTM)": _band(pe, [(15.0, 1.0), (25.0, 0.25), (40.0, 0.0)], higher_is_better=False),
        "PEG": _band(peg, [(1.0, 1.0), (2.0, 0.5)], higher_is_better=False),
        "估值消化年限": _band(digestion_years, [(1.0, 1.0), (3.0, 0.5)], higher_is_better=False),
    }
    val_missing = [name for name, value in val_checks.items() if value is None]
    val_points = []
    if pe is not None:
        val_points.append(f"PE(TTM) {float(pe):.1f}x")
    if peg is not None:
        val_points.append(f"PEG {float(peg):.2f}")
    if digestion.get("status"):
        val_points.append(f"估值消化状态 {digestion.get('status')}")
    roles.append(
        _role_entry("valuation", _avg(list(val_checks.values())), val_points, val_missing, ["E3"])
    )

    # 3) 趋势与价格结构
    close = indicators.get("close")
    ma20 = tim_inputs.get("ma20")
    ma60 = tim_inputs.get("ma60")
    trend_checks: Dict[str, Optional[float]] = {
        "价格>MA20": None,
        "MA20>MA60": None,
        "60日收益": _band(tim_inputs.get("return_60d"), [(0.0, 1.0)], higher_is_better=True),
        "MACD 多头": None,
    }
    if close is not None and ma20 is not None:
        trend_checks["价格>MA20"] = 1.0 if float(close) > float(ma20) else 0.0
    if ma20 is not None and ma60 is not None:
        trend_checks["MA20>MA60"] = 1.0 if float(ma20) > float(ma60) else 0.0
    macd_bullish = tim_inputs.get("macd_bullish")
    if isinstance(macd_bullish, bool):
        trend_checks["MACD 多头"] = 1.0 if macd_bullish else 0.0
    trend_missing = [name for name, value in trend_checks.items() if value is None]
    trend_points = []
    if close is not None and ma20 is not None and ma60 is not None:
        trend_points.append(f"现价 {float(close):.2f} vs MA20 {float(ma20):.2f} / MA60 {float(ma60):.2f}")
    if tim_inputs.get("return_60d") is not None:
        trend_points.append(f"60日收益 {float(tim_inputs['return_60d']) * 100:+.1f}%")
    roles.append(
        _role_entry("trend", _avg(list(trend_checks.values())), trend_points, trend_missing, ["E1"])
    )

    # 4) 成交量与资金行为
    vol_checks: Dict[str, Optional[float]] = {
        "量比": None,
        "MACD 柱": _band(tim_inputs.get("macd_hist_pct"), [(0.0, 1.0)]),
    }
    volume_ratio = tim_inputs.get("volume_ratio_20d")
    ret20 = tim_inputs.get("return_20d")
    if volume_ratio is not None and ret20 is not None:
        vr = float(volume_ratio)
        r20 = float(ret20)
        if vr >= 1.2 and r20 > 0:
            vol_checks["量比"] = 1.0
        elif vr >= 1.5 and r20 < 0:
            vol_checks["量比"] = 0.0  # 放量下跌
        else:
            vol_checks["量比"] = 0.5
    vol_missing = [name for name, value in vol_checks.items() if value is None]
    vol_points = []
    if volume_ratio is not None:
        vol_points.append(f"量比(5/20) {float(volume_ratio):.2f}")
    if ret20 is not None:
        vol_points.append(f"20日涨跌 {float(ret20) * 100:+.1f}%")
    roles.append(_role_entry("volume", _avg(list(vol_checks.values())), vol_points, vol_missing, ["E1"]))

    # 5) 事件与新闻信息（缺数据就明说，不编事件）
    earnings_days = rsk_inputs.get("next_earnings_days")
    event_points: List[str] = []
    event_missing: List[str] = []
    if earnings_days is not None:
        days = float(earnings_days)
        event_points.append(f"距下次财报 {days:.0f} 天")
        event_note = "财报临近，方向不确定，事件角色只提示不确定性。" if days <= 7 else None
        event_score = 0.5
    else:
        event_missing = ["下次财报日期", "新闻/公告"]
        event_note = "未取得财报日期与新闻数据，本角色不给出方向。"
        event_score = None
    roles.append(
        _role_entry("events", event_score, event_points, event_missing, ["E5"], note_zh=event_note)
    )

    # 6) 波动率与风险敞口（风险分越低越安全）
    risk_score = score_res.get("risk_score")
    vol_score = None
    if risk_score is not None:
        vol_score = max(0.0, min(1.0, (75.0 - float(risk_score)) / 50.0))
    vol_points = []
    if risk_score is not None:
        vol_points.append(f"风险评分 {float(risk_score):.1f}/100")
    if indicators.get("annual_volatility_60d") is not None:
        vol_points.append(f"60日年化波动 {float(indicators['annual_volatility_60d']) * 100:.1f}%")
    if rsk_inputs.get("vix") is not None:
        vol_points.append(f"VIX {float(rsk_inputs['vix']):.1f}")
    roles.append(
        _role_entry(
            "volatility",
            vol_score,
            vol_points,
            [] if risk_score is not None else ["风险评分"],
            ["E5"],
        )
    )

    # 冲突：只报"方向相反"，不强行统一
    conflicts: List[Dict[str, Any]] = []
    for i in range(len(roles)):
        for j in range(i + 1, len(roles)):
            a, b = roles[i], roles[j]
            if {a["stance"], b["stance"]} == {"BULLISH", "BEARISH"}:
                conflicts.append(
                    {
                        "role_a": a["role"],
                        "role_a_label_zh": a["label_zh"],
                        "role_b": b["role"],
                        "role_b_label_zh": b["label_zh"],
                        "summary_zh": (
                            f"{a['label_zh']}判{a['stance_label_zh']}，"
                            f"{b['label_zh']}判{b['stance_label_zh']}：两者方向相反，"
                            "按更保守的一方处理，不强制统一。"
                        ),
                    }
                )
    summary_parts = [f"{role['label_zh']}{role['stance_label_zh']}" for role in roles]
    summary_zh = "六维角色：" + "、".join(summary_parts) + "。"
    if conflicts:
        summary_zh += " 主要冲突：" + conflicts[0]["summary_zh"]

    return {
        "roles": roles,
        "conflicts": conflicts[:3],
        "summary_zh": summary_zh,
        "methods": "确定性规则（阈值与输入见各角色 points/missing）；不调用 LLM，不做仓位决策。",
    }


def generate_research_brief(
    raw_symbol: str,
    force_refresh: bool = False,
    as_of_utc: Optional[str] = None,
) -> Dict[str, Any]:
    """对外入口：先查研究缓存，未命中再计算；`force_refresh=True` 跳过缓存。"""
    ident = resolve_symbol_identity(raw_symbol)
    # 历史切点（as_of_utc）不缓存：PIT 请求的全部意义就是"按当时可见的数据重算"，
    # 上游一旦失败或补齐，缓存会把错误的历史结论再端出去 2 分钟。宁可慢，不可错。
    is_pit_request = bool(str(as_of_utc or "").strip())
    key = _research_cache_key(ident["canonical"], as_of_utc)
    if not is_pit_request and not force_refresh:
        cached = _research_cache_get(key)
        if cached is not None:
            cached_payload, cached_at = cached
            return _with_cache_meta(cached_payload, hit=True, stored_at=cached_at)
    payload = _build_research_brief(
        raw_symbol, force_refresh=force_refresh, as_of_utc=as_of_utc
    )
    stored_at = time.time()
    if is_pit_request:
        result = _with_cache_meta(payload, hit=False, stored_at=stored_at)
        result["cache"]["note_zh"] = "历史切点（as_of_utc）不缓存：每次都按当时可见数据重算。"
        result["cache"]["ttl_seconds"] = 0.0
        return result
    _research_cache_put(key, payload, stored_at)
    return _with_cache_meta(payload, hit=False, stored_at=stored_at)


def _build_research_brief(
    raw_symbol: str,
    force_refresh: bool = False,
    as_of_utc: Optional[str] = None,
) -> Dict[str, Any]:
    """Build a single-pass evidence-grounded 10-dimension research brief."""
    from data_gateway.pit_fundamentals import apply_fundamentals_pit_guard, validate_as_of_utc

    ident = resolve_symbol_identity(raw_symbol)
    canonical = ident["canonical"]
    market = ident["market"]
    currency = ident["currency"]
    market_tz = ident["timezone"]
    normalized_as_of = validate_as_of_utc(as_of_utc)
    has_as_of_cutoff = normalized_as_of is not None
    generated_at = datetime.now(timezone.utc).isoformat()

    # 1. Single-pass upstream data fetch (AI-5)
    quote = gateway.get_quote(canonical, force_refresh=force_refresh)
    price = _finite(quote.get("price"))
    quote_quality = str(quote.get("quality_status") or QualityStatus.UNAVAILABLE)
    if quote_quality == QualityStatus.UNAVAILABLE or price is None or price <= 0.0:
        raise ResearchDataUnavailableError(
            f"未取得 {canonical} 的有效实时或缓存行情，无法生成证据链投研简报。"
        )

    try:
        bars, bar_prov = gateway.get_bars_with_provenance(
            canonical, period="2y", interval="1d", force_refresh=force_refresh
        )
    except Exception as exc:
        logger.warning("Bars fetch failed during research brief for %s: %s", canonical, exc)
        bars, bar_prov = [], {"source": "unavailable", "quality_status": QualityStatus.UNAVAILABLE}

    bench_sym = _market_benchmark_symbol(market)
    bench_bars: List[Dict[str, Any]] = []
    if canonical != bench_sym:
        try:
            bench_bars, _ = gateway.get_bars_with_provenance(
                bench_sym, period="1y", interval="1d", force_refresh=False
            )
        except Exception:
            bench_bars = []

    try:
        if has_as_of_cutoff:
            try:
                fundamentals = gateway.get_fundamentals(
                    canonical, force_refresh=force_refresh, as_of_utc=normalized_as_of
                )
            except TypeError:
                fundamentals = gateway.get_fundamentals(canonical, force_refresh=force_refresh)
        else:
            fundamentals = gateway.get_fundamentals(canonical, force_refresh=force_refresh)
        if isinstance(fundamentals, dict) and has_as_of_cutoff:
            fundamentals = apply_fundamentals_pit_guard(fundamentals, as_of_utc=normalized_as_of)
    except ValueError:
        raise
    except Exception as exc:
        logger.warning("Fundamentals fetch failed during research brief for %s: %s", canonical, exc)
        fundamentals = None

    if has_as_of_cutoff and not isinstance(fundamentals, dict):
        fundamentals = {
            "symbol": canonical,
            "canonical_symbol": canonical,
            "market": market,
            "as_of_utc": normalized_as_of,
            "pit_filtered": True,
            "pit_status": "UNAVAILABLE_AT_AS_OF",
            "provenance": {
                "source": "unavailable",
                "quality_status": QualityStatus.UNAVAILABLE,
                "as_of_utc": normalized_as_of,
                "pit_filtered": True,
                "pit_status": "UNAVAILABLE_AT_AS_OF",
            },
        }

    overview = gateway.get_market_overview()
    indicators = compute_technical_indicators(bars, benchmark_bars=bench_bars)

    score_res = ScoreFusionEngine.evaluate_symbol(
        canonical,
        save_to_db=False,
        force_refresh=force_refresh,
        as_of_utc=normalized_as_of,
        _prefetched={
            "quote": quote,
            "bars": bars,
            "bar_provenance": bar_prov,
            "benchmark_bars": bench_bars,
            "fundamentals": fundamentals,
            "overview": overview,
            "indicators": indicators,
        },
    )
    decision = DecisionMatrixEngine.evaluate(canonical, score_res)

    fund = fundamentals if isinstance(fundamentals, dict) else {}
    fund_prov = fund.get("provenance") if isinstance(fund.get("provenance"), dict) else {}
    is_pit_filtered = bool(fund.get("pit_filtered") or fund_prov.get("pit_filtered"))
    block_live_valuation = bool(
        is_pit_filtered
        or has_as_of_cutoff
        or fund.get("as_of_utc")
        or fund_prov.get("as_of_utc")
    )
    resolved_pe_ttm = (
        fund.get("pe_ttm")
        if (fund.get("pe_ttm") is not None or block_live_valuation)
        else quote.get("pe_ratio")
    )
    resolved_market_cap = (
        fund.get("market_cap")
        if (fund.get("market_cap") is not None or block_live_valuation)
        else quote.get("market_cap")
    )
    fund_src = str(fund_prov.get("source") or "unavailable")
    fund_as_of = str(fund_prov.get("fetched_at") or generated_at)
    quote_src = str(quote.get("source") or "unknown")
    quote_as_of = str(quote.get("updated_at") or generated_at)
    bar_src = str((bar_prov or {}).get("source") or quote_src)
    bar_as_of = str((bar_prov or {}).get("fetched_at") or indicators.get("last_date") or generated_at)

    currency = str(quote.get("currency") or currency)
    name = str(quote.get("name") or canonical)

    inv_score = score_res["investment_score"]
    tim_score = score_res["timing_score"]
    rsk_score = score_res["risk_score"]
    comp_score = score_res["composite_score"]

    # 研究立场 vs 策略账本：只做对照，不强行统一；正式信号与研究观察严格区分。
    _latest_signal, _ledger_error = _latest_formal_signal(canonical)
    signal_consistency = _signal_consistency(
        _research_stance(decision, inv_score, tim_score, rsk_score),
        _latest_signal,
        _ledger_error,
    )
    consensus = score_res.get("consensus") or {}
    digestion = score_res.get("valuation_digestion") or {}

    # 六维研究角色：独立判断、允许矛盾；结论只做研究参考，不参与仓位决策。
    research_roles = derive_research_roles(
        score_res=score_res,
        indicators={**indicators, "close": score_res.get("price")},
        digestion={**digestion, "pe_ttm": (score_res.get("fundamentals_summary") or {}).get("pe_ttm")},
        fundamentals=fund,
    )
    inv_bd = (score_res.get("breakdown") or {}).get("investment") or {}
    rsk_bd = (score_res.get("breakdown") or {}).get("risk") or {}
    dq = score_res.get("data_quality") or {}

    # 2. Deterministic Evidence Chain [E1]..[E6] (AI-8)
    vix_level = dq.get("vix_level")
    vix_str = _fmt_num(vix_level, digits=2) if dq.get("vix_available") else "不可用"
    earns_days = fund.get("next_earnings_days")
    earns_str = f"{int(earns_days)} 天后" if isinstance(earns_days, int) and not isinstance(earns_days, bool) else "数据暂缺"
    dig_years = digestion.get("digestion_years")
    dig_str = f"{dig_years:.2f} 年" if _finite(dig_years) is not None else "不可测算"

    evidences: List[Dict[str, Any]] = [
        {
            "id": "E1",
            "category": "Market Quote & Technicals",
            "fact": (
                f"{canonical} 最新价格 {price:.2f} {currency}（涨跌幅 {_fmt_num(quote.get('change_percent'), '%')}），"
                f"20日涨跌幅 {_fmt_pct(indicators.get('return_20d'), signed=True)}，"
                f"MA20={_fmt_num(indicators.get('ma20'))}，MA60={_fmt_num(indicators.get('ma60'))}，"
                f"RSI14={_fmt_num(indicators.get('rsi_14'), digits=1)}，"
                f"归一化MACD柱={_fmt_pct(indicators.get('macd_hist_pct'), signed=True)}"
            ),
            "source": f"{quote_src} / {bar_src}",
            "as_of": quote_as_of,
        },
        {
            "id": "E2",
            "category": "Profitability & Cash Flow",
            "fact": (
                f"毛利率 {_fmt_pct(fund.get('gross_margin'))}，"
                f"营业利润率 {_fmt_pct(fund.get('operating_margin'))}，"
                f"ROE {_fmt_pct(fund.get('roe'))}，"
                f"自由现金流/营收 {_fmt_pct(fund.get('fcf_to_revenue'))}"
            ),
            "source": fund_src,
            "as_of": fund_as_of,
        },
        {
            "id": "E3",
            "category": "Growth, Valuation & Digestion",
            "fact": (
                f"营收同比 {_fmt_pct(fund.get('revenue_growth_yoy'), signed=True)}，"
                f"利润同比 {_fmt_pct(fund.get('earnings_growth_yoy'), signed=True)}，"
                f"PE(TTM) {_fmt_num(resolved_pe_ttm, 'x')}，"
                f"Forward PE {_fmt_num(fund.get('forward_pe'), 'x')}，"
                f"PEG {_fmt_num(fund.get('peg_ratio'))}，"
                f"25x PE 估值消化年限 {dig_str}"
            ),
            "source": fund_src,
            "as_of": fund_as_of,
        },
        {
            "id": "E4",
            "category": "Financial Health & Profile",
            "fact": (
                f"行业 {fund.get('sector') or '未披露'} / {fund.get('industry') or '未披露'}，"
                f"市值 {_fmt_mcap(resolved_market_cap, currency)}，"
                f"资产负债比(D/E) {_fmt_num(fund.get('debt_to_equity'), '%')}，"
                f"流动比率 {_fmt_num(fund.get('current_ratio'))}"
            ),
            "source": fund_src,
            "as_of": fund_as_of,
        },
        {
            "id": "E5",
            "category": "Risk, Drawdown, Earnings & VIX",
            "fact": (
                f"60日年化波动率 {_fmt_pct(indicators.get('annual_volatility_60d'))}，"
                f"252日最大回撤 {_fmt_pct(indicators.get('max_drawdown_252d'))}，"
                f"距离下次财报 {earns_str}，Beta {_fmt_num(fund.get('beta'))}，"
                f"市场恐慌指数 VIX {vix_str}，风险评分 {rsk_score:.1f}/100"
            ),
            "source": f"{bar_src} / market_overview",
            "as_of": bar_as_of,
        },
        {
            "id": "E6",
            "category": "3D Quant Scores & Multi-School Consensus",
            "fact": (
                f"投资价值(measured_v2)={inv_score:.1f}/100，交易时机={tim_score:.1f}/100，"
                f"风险={rsk_score:.1f}/100，综合={comp_score:.1f}/100；"
                f"决策矩阵={decision['level']} ({decision['type']})；"
                f"多流派共识修正 投资={consensus.get('investment_modifier', 0.0):+.2f}、"
                f"时机={consensus.get('timing_modifier', 0.0):+.2f}"
            ),
            "source": f"QuantPilot 3D Fusion Engine / {consensus.get('source', 'Builtin Jury')}",
            "as_of": generated_at,
        },
    ]

    # 3. Concrete Falsification Conditions
    stop_ref = round(price * 0.945, 2)
    support_20d = indicators.get("support_20d")
    thresholds = decision.get("thresholds") or {}
    l2_min_inv = thresholds.get("l2_min_investment", 75.0)
    l1_max_risk = thresholds.get("l1_max_risk_trigger", 75.0)

    falsification_conditions: List[str] = [
        (
            f"价格风控证伪：日线收盘价跌破 20 日支撑位 {_fmt_num(support_20d)} {currency} 或默认止损参考位 {stop_ref:.2f} {currency}。"
            if support_20d is not None
            else f"价格风控证伪：日线收盘价跌破默认 5.5% 止损参考位 {stop_ref:.2f} {currency}。"
        ),
        f"基本面证伪：后续季报导致投资价值评分跌破 {l2_min_inv:.0f} 分或营收/毛利率持续恶化。",
        f"风险越界证伪：波动率、最大回撤或 VIX 飙升导致风险评分达到或超过 L1 警戒线 {l1_max_risk:.0f} 分。",
    ]

    votes_summary = "；".join(
        f"{v.get('school')}: {v.get('stance')} ({v.get('score', 0.0):+.2f})"
        for v in (consensus.get("school_votes") or [])
    ) or "暂无流派投票"

    # 4. 10-Dimension Structured Brief (strictly typed: fact | inference | falsification)
    ten_dimensions: List[Dict[str, Any]] = [
        {
            "index": 1,
            "title": "商业模式与行业定位",
            "type": "fact",
            "content": (
                f"{name} ({canonical}) 所属板块为 {fund.get('sector') or '未披露'} / {fund.get('industry') or '未披露'}，"
                f"当前市值 {_fmt_mcap(resolved_market_cap, currency)}，交易币种 {currency} [E4]。"
            ),
            "evidence_refs": ["E4"],
        },
        {
            "index": 2,
            "title": "收入结构与增长质量",
            "type": "fact",
            "content": (
                f"营收同比增速 {_fmt_pct(fund.get('revenue_growth_yoy'), signed=True)}，"
                f"净利润同比增速 {_fmt_pct(fund.get('earnings_growth_yoy'), signed=True)} [E3]。"
            ),
            "evidence_refs": ["E3"],
        },
        {
            "index": 3,
            "title": "盈利壁垒与护城河评估",
            "type": "inference",
            "content": (
                f"结合毛利率 {_fmt_pct(fund.get('gross_margin'))}、营业利润率 {_fmt_pct(fund.get('operating_margin'))} "
                f"与 ROE {_fmt_pct(fund.get('roe'))} [E2]，量化模型给出质量分 {_fmt_num(inv_bd.get('quality'), digits=1)} "
                f"与盈利分 {_fmt_num(inv_bd.get('profitability'), digits=1)} [E6]。"
            ),
            "evidence_refs": ["E2", "E6"],
        },
        {
            "index": 4,
            "title": "财务健康与自由现金流",
            "type": "fact",
            "content": (
                f"资产负债比(D/E) {_fmt_num(fund.get('debt_to_equity'), '%')}，流动比率 {_fmt_num(fund.get('current_ratio'))} [E4]；"
                f"自由现金流占营收比例 {_fmt_pct(fund.get('fcf_to_revenue'))} [E2]。"
            ),
            "evidence_refs": ["E2", "E4"],
        },
        {
            "index": 5,
            "title": "估值水平与安全边际",
            "type": "fact",
            "content": (
                f"PE(TTM) {_fmt_num(resolved_pe_ttm, 'x')}，"
                f"Forward PE {_fmt_num(fund.get('forward_pe'), 'x')}，PEG {_fmt_num(fund.get('peg_ratio'))}，"
                f"锚定 25x PE 消化年限 {dig_str} [E3]；估值风险子分 {_fmt_num(rsk_bd.get('valuation_risk'), digits=1)}/100 [E5]。"
            ),
            "evidence_refs": ["E3", "E5"],
        },
        {
            "index": 6,
            "title": "技术趋势与关键交易价位",
            "type": "fact",
            "content": (
                f"现价 {price:.2f} {currency}，MA20={_fmt_num(indicators.get('ma20'))}，MA60={_fmt_num(indicators.get('ma60'))}，"
                f"20日支撑位 {_fmt_num(indicators.get('support_20d'))}，20日阻力位 {_fmt_num(indicators.get('resistance_20d'))}，"
                f"RSI14={_fmt_num(indicators.get('rsi_14'), digits=1)}，60日相对强弱 {_fmt_pct(indicators.get('relative_strength_60d'), signed=True)} [E1]。"
            ),
            "evidence_refs": ["E1"],
        },
        {
            "index": 7,
            "title": "多流派评审团交叉验证",
            "type": "inference",
            "content": (
                f"{consensus.get('source', 'QuantPilot Builtin Jury')} 给出投资修正 "
                f"{consensus.get('investment_modifier', 0.0):+.2f} 分、时机修正 {consensus.get('timing_modifier', 0.0):+.2f} 分"
                f"（{votes_summary}）[E6]。"
                f"六维角色独立判断：{research_roles['summary_zh']}"
            ),
            "evidence_refs": ["E6"],
        },
        {
            "index": 8,
            "title": "波动回撤与事件风险",
            "type": "fact",
            "content": (
                f"60日年化波动率 {_fmt_pct(indicators.get('annual_volatility_60d'))}，"
                f"252日最大回撤 {_fmt_pct(indicators.get('max_drawdown_252d'))}，距离下次财报 {earns_str}，"
                f"市场 VIX {vix_str}，综合风险评分 {rsk_score:.1f}/100 [E5]。"
            ),
            "evidence_refs": ["E1", "E5"],
        },
        {
            "index": 9,
            "title": "量化决策矩阵结论",
            "type": "inference",
            "content": (
                f"综合评分 {comp_score:.1f}/100，触发 {decision['level']} ({decision['type']})："
                f"{decision['rationale']}（仅作规则复核参考，非买入指令）[E6]。"
                f"策略账本对照：{signal_consistency['status_label_zh']} —— "
                f"{signal_consistency['explanation_zh']}"
            ),
            "evidence_refs": ["E6"],
        },
        {
            "index": 10,
            "title": "核心投资逻辑证伪信号",
            "type": "falsification",
            "content": " ".join(falsification_conditions) + " [E1][E5][E6]",
            "evidence_refs": ["E1", "E5", "E6"],
        },
    ]

    facts = [d for d in ten_dimensions if d["type"] == "fact"]
    inferences = [d for d in ten_dimensions if d["type"] == "inference"]

    # 5. Collect unavailable metrics transparently
    unavailable_metrics: List[str] = []
    for dim_key in ("investment", "timing", "risk"):
        dim_prov = (score_res.get("provenance") or {}).get(dim_key) or {}
        for item in dim_prov.get("unavailable_inputs") or []:
            if item not in unavailable_metrics:
                unavailable_metrics.append(str(item))

    # 5b. Deterministic Hard Risk Lock (VIX backwardation / extreme VIX / single-stock ATR crash halt)
    from services.market_regime import (
        apply_post_risk_safety_net,
        evaluate_crash_halt,
        evaluate_llm_risk_lock,
        peek_cached_vix_regime,
    )

    crash_halt = evaluate_crash_halt(
        canonical,
        bars,
        live_price=price,
        live_change_pct=_finite(quote.get("change_percent")),
        intraday_high=_finite(quote.get("high")),
    )
    vix_regime_snap: Optional[Dict[str, Any]] = peek_cached_vix_regime()

    ov_vix = _finite((overview or {}).get("vix_level"))
    if (not vix_regime_snap or not vix_regime_snap.get("available")) and ov_vix is not None:
        vix_regime_snap = {
            "available": True,
            "vix_spot": ov_vix,
            "vix_term_ratio": None,
            "hard_brake": ov_vix >= 30.0,
        }

    risk_lock = evaluate_llm_risk_lock(vix_regime=vix_regime_snap, crash_halt=crash_halt)

    # 6. Optional Server-Side LLM Synthesis (strictly isolated into `ai_interpretation`)
    llm_cfg = resolve_llm_config()
    ai_interpretation, llm_status, llm_error = _call_llm_synthesis(
        llm_cfg=llm_cfg,
        canonical=canonical,
        evidences=evidences,
        risk_lock_reasons=risk_lock["reasons"] if risk_lock["active"] else None,
    )
    if ai_interpretation is not None and isinstance(ai_interpretation.get("content"), str):
        safe_content, override_applied = apply_post_risk_safety_net(
            ai_interpretation["content"],
            risk_lock_active=bool(risk_lock["active"]),
            reasons=risk_lock["reasons"],
        )
        ai_interpretation["content"] = safe_content
        ai_interpretation["risk_override_applied"] = override_applied
        risk_lock["override_applied"] = override_applied

    generation_mode = (
        "llm_synthesized"
        if llm_status == "ok" and ai_interpretation is not None
        else "deterministic_evidence_brief"
    )

    is_crypto = market == "crypto" or fund.get("asset_class") == "crypto"
    fin_ccy = str(fund.get("financial_currency") or currency)
    ret_20d = _finite(indicators.get("return_20d"))
    rs_60d = _finite(indicators.get("relative_strength_60d"))
    vol_60d = _finite(indicators.get("annual_volatility_60d"))
    mdd_252d = _finite(indicators.get("max_drawdown_252d"))
    pe_eff = _finite(resolved_pe_ttm)
    fpe_eff = _finite(fund.get("forward_pe"))
    gm_eff = _finite(fund.get("gross_margin"))
    roe_eff = _finite(fund.get("roe"))
    rev_g_eff = _finite(fund.get("revenue_growth_yoy"))
    fcf_r_eff = _finite(fund.get("fcf_to_revenue"))

    # Build strictly evidence-backed 3-Minute Executive Summary (P1-10 / T26 — never pad unsupported bullets!)
    opp_drivers: List[str] = []
    if not is_crypto:
        if gm_eff is not None and gm_eff >= 0.35:
            opp_drivers.append(f"盈利壁垒扎实：毛利率 {_fmt_pct(gm_eff)}" + (f"、ROE {_fmt_pct(roe_eff)}" if roe_eff is not None else "") + " [E2]")
        elif roe_eff is not None and roe_eff >= 0.14:
            opp_drivers.append(f"资本回报稳健：ROE {_fmt_pct(roe_eff)} [E2]")
        if rev_g_eff is not None and rev_g_eff >= 0.08:
            opp_drivers.append(f"业务增长驱动：营收同比 {_fmt_pct(rev_g_eff, signed=True)} [E3]")
        if fcf_r_eff is not None and fcf_r_eff >= 0.10 and len(opp_drivers) < 3:
            opp_drivers.append(f"现金流转化健康：自由现金流/营收 {_fmt_pct(fcf_r_eff)} [E2]")
    if rs_60d is not None and rs_60d > 0.02 and len(opp_drivers) < 3:
        opp_drivers.append(f"中期相对强势：60 日相对基准超额 {_fmt_pct(rs_60d, signed=True)} [E1]")
    elif ret_20d is not None and ret_20d > 0.03 and len(opp_drivers) < 3:
        opp_drivers.append(f"近月量价动能改善：20 日涨跌幅 {_fmt_pct(ret_20d, signed=True)}，时机分 {tim_score:.1f} [E1][E6]")

    key_risks: List[str] = []
    if risk_lock.get("active"):
        key_risks.append(f"硬风控锁定激活：{'；'.join(risk_lock.get('reasons') or [])} [E5]")
    if mdd_252d is not None and abs(mdd_252d) >= 0.18:
        key_risks.append(f"历史回撤幅度较大：近 252 日最大回撤 {_fmt_pct(mdd_252d)}" + (f"、60 日年化波动率 {_fmt_pct(vol_60d)}" if vol_60d is not None else "") + " [E5]")
    elif vol_60d is not None and vol_60d >= 0.32:
        key_risks.append(f"价格波动偏高：60 日年化波动率 {_fmt_pct(vol_60d)}，综合风险分 {rsk_score:.1f}/100 [E5]")
    if not is_crypto and pe_eff is not None and pe_eff >= 35.0 and len(key_risks) < 3:
        key_risks.append(f"估值容错率偏低：PE(TTM) {pe_eff:.1f}x，25x PE 消化年限 {dig_str}，业绩一旦减速易引发杀估值 [E3]")
    if unavailable_metrics and len(key_risks) < 3:
        key_risks.append(f"数据覆盖缺口：共 {len(unavailable_metrics)} 项指标暂缺（含{unavailable_metrics[0]}等），缺失子项按中性 50 分降级 [E5][E6]")
    if not key_risks:
        key_risks.append(f"常规市场波动约束：当前综合风险分 {rsk_score:.1f}/100，须严守止损与仓位上限 [E5][E6]")

    if risk_lock.get("active") or decision["level"] == "L1":
        worth_status = "PAUSE_HIGH_RISK"
        worth_label = "暂缓介入 · 优先控险"
        worth_reason = f"触发 {decision['level']} 风险约束或硬风控锁（风险分 {rsk_score:.1f}），等待波动收敛后再评估。"
    elif decision["level"] == "L2" and comp_score >= 62.0:
        worth_status = "YES_PRIORITY"
        worth_label = "值得重点跟踪研究"
        worth_reason = f"综合分 {comp_score:.1f}/100 达 L2 研究复核条件（价值 {inv_score:.1f} · 时机 {tim_score:.1f}），可结合策略回测与支撑阻力制定复核计划。"
    elif len(unavailable_metrics) >= 5 and not is_crypto:
        worth_status = "INSUFFICIENT_DATA"
        worth_label = "关键数据不足 · 仅作观察"
        worth_reason = f"缺少 {len(unavailable_metrics)} 项核心财报/事件数据，暂不具备高置信度定量决策条件。"
    else:
        worth_status = "YES_WATCH"
        worth_label = "纳入观察池等待催化"
        worth_reason = f"当前处于 {decision['level']} 观察档（综合 {comp_score:.1f} · 价值 {inv_score:.1f} · 时机 {tim_score:.1f}），等待赔率或趋势共振改善。"

    bench_label = bench_sym
    peer_parts: List[str] = []
    if rs_60d is not None:
        peer_parts.append(f"近 60 日相对市场基准 ({bench_label}) 超额收益 {_fmt_pct(rs_60d, signed=True)} [E1]")
    if is_crypto:
        peer_parts.append("加密现货不适用同行股票 PE/PB 比较，重点跟踪 BTC/ETH 相对强弱与链上/现货深度")
    else:
        if pe_eff is not None and fpe_eff is not None and pe_eff > 0 and fpe_eff > 0:
            chg_pe = ((fpe_eff - pe_eff) / pe_eff) * 100.0
            peer_parts.append(f"远期估值 Forward PE {fpe_eff:.1f}x 较 TTM {pe_eff:.1f}x 变动 {chg_pe:+.1f}% [E3]")
        if _finite(dig_years) is not None:
            peer_parts.append(f"按当前增长率锚定 25x 基准估值需消化 {dig_str} [E3]")
    peer_context = "；".join(peer_parts) if peer_parts else f"所属 {fund.get('sector') or '未披露'} 板块，暂无完整同行相对估值分位数据 [E4]。"

    if not is_crypto and isinstance(earns_days, int) and not isinstance(earns_days, bool):
        next_event = f"未来 {int(earns_days)} 天内披露新一期财报（关注指引与毛利率变化）[E5]"
    elif support_20d is not None:
        next_event = f"跟踪 20 日关键支撑 {_fmt_num(support_20d)} {currency} 与阻力 {_fmt_num(indicators.get('resistance_20d'))} {currency} 的量价得失 [E1]"
    else:
        next_event = f"关注宏观利率日历及价格相对止损参考位 {stop_ref:.2f} {currency} 的结构表现 [E1][E5]"

    one_line_conclusion = (
        f"{name} ({canonical}) 当前综合评分 {comp_score:.1f}/100（{worth_label}）："
        + (
            f"加密现货时机 {tim_score:.1f}、波动风险 {rsk_score:.1f}（财报估值 N/A）[E1][E5][E6]。"
            if is_crypto
            else f"实测投资价值 {inv_score:.1f}、交易时机 {tim_score:.1f}、风险指数 {rsk_score:.1f}，触发 {decision['level']} 级研究裁决 [E2][E5][E6]。"
        )
    )

    executive_summary: Dict[str, Any] = {
        "one_line_conclusion": one_line_conclusion,
        "worth_continuing_status": worth_status,
        "worth_continuing_label_zh": worth_label,
        "worth_continuing_reason_zh": worth_reason,
        "opportunity_drivers": opp_drivers,
        "opportunity_evidence_sufficient": len(opp_drivers) > 0,
        "key_risks": key_risks[:3],
        "peer_valuation_context": peer_context,
        "next_watch_event": next_event,
        "falsification_summary": falsification_conditions[:3],
    }

    return {
        "symbol": canonical,
        "canonical_symbol": canonical,
        "name": name,
        "market": market,
        "asset_class": "crypto" if is_crypto else "equity",
        "currency": currency,
        "financial_currency": fin_ccy,
        "market_timezone": market_tz,
        "generated_at": generated_at,
        "generation_mode": generation_mode,
        "llm_configured": bool(llm_cfg["configured"]),
        "llm_provider": llm_cfg["provider"],
        "llm_model": llm_cfg["model"],
        "llm_status": llm_status,
        "llm_error": llm_error,
        "executive_summary": executive_summary,
        "research_roles": research_roles,
        "signal_consistency": signal_consistency,
        "evidences": evidences,
        "ten_dimensions": ten_dimensions,
        "facts": facts,
        "inferences": inferences,
        "falsification_conditions": falsification_conditions,
        "ai_interpretation": ai_interpretation,
        "risk_lock": risk_lock,
        "crash_halt": crash_halt,
        "scores": {
            "investment_score": inv_score,
            "timing_score": tim_score,
            "risk_score": rsk_score,
            "composite_score": comp_score,
            "decision": decision,
        },
        "valuation_digestion": digestion,
        "consensus": consensus,
        "data_quality": dq,
        "provenance": {
            "quote_source": quote_src,
            "quote_quality": quote_quality,
            "quote_as_of": quote_as_of,
            "bars_source": bar_src,
            "bars_quality": (bar_prov or {}).get("quality_status"),
            "fundamentals_source": fund_src,
            "fundamentals_quality": fund_prov.get("quality_status"),
            "fundamentals_pit_filtered": is_pit_filtered,
            "fundamentals_pit_status": fund.get("pit_status") or fund_prov.get("pit_status"),
            "as_of_utc": normalized_as_of,
            "scoring": score_res.get("provenance"),
        },
        "unavailable_metrics": unavailable_metrics,
    }
