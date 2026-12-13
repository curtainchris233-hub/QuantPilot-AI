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
import hashlib
import logging
import math
import re
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from config import resolve_llm_config
from data_gateway.gateway import gateway
from data_gateway.quality import QualityStatus
from data_gateway.symbols import resolve_symbol_identity
from decision.matrix import DecisionMatrixEngine
from research.prompt_hygiene import (
    UNTRUSTED_DATA_SYSTEM_GUARD,
    sanitize_untrusted_text,
    wrap_untrusted_data,
)
from scoring.financial_semantics import (
    PE_MISSING,
    PE_STATUS_LABELS_ZH,
    classify_pe,
)
from scoring.fusion import ScoreFusionEngine, _market_benchmark_symbol
from research.roles import derive_research_roles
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


def checked_evidence_refs(content: str, available: set[str]) -> List[str]:
    cited = list(dict.fromkeys(_EVIDENCE_REF_RE.findall(content)))
    return cited if set(cited) <= available else []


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
    if not valid_ids:
        return None, "error_fallback", "没有可引用的研究证据。"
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
        f"禁止给出确定性收益承诺或直接买入指令。{risk_cage}\n"
        f"{UNTRUSTED_DATA_SYSTEM_GUARD}"
    )
    safe_canonical = sanitize_untrusted_text(canonical, max_len=32)
    fenced_facts = wrap_untrusted_data("research_evidences", prompt_facts, max_len=4000)
    user_content = (
        f"请严格基于以下已核验实盘证据，为 {safe_canonical} 撰写 260 字以内的核心投研解读：\n"
        f"{fenced_facts}"
    )

    try:
        import httpx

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

        dedup_refs = checked_evidence_refs(content, valid_set)
        if not dedup_refs:
            return None, "error_fallback", "解读缺少有效引用或引用了不存在的证据，已保留原始研究材料。"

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


def _llm_config_fingerprint(llm_cfg: Optional[Dict[str, Any]] = None) -> str:
    """Stable hash of non-secret LLM routing config + key presence (never leaks raw secret)."""
    cfg = llm_cfg if isinstance(llm_cfg, dict) else resolve_llm_config()
    raw = "|".join(
        [
            "1" if cfg.get("configured") else "0",
            str(cfg.get("provider") or ""),
            str(cfg.get("model") or ""),
            str(cfg.get("base_url") or "").rstrip("/"),
            "1" if cfg.get("api_key") else "0",
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]


def _research_cache_key(
    canonical: str,
    as_of_utc: Optional[str],
    llm_fingerprint: Optional[str] = None,
) -> str:
    fp = llm_fingerprint if llm_fingerprint is not None else _llm_config_fingerprint()
    return f"{canonical}|{(as_of_utc or '').strip()}|{fp}"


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
    key = _research_cache_key(
        ident["canonical"],
        as_of_utc,
        llm_fingerprint=_llm_config_fingerprint(),
    )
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


def _fmt_pe_display(comparable_pe: Optional[float], pe_status: str) -> str:
    """Format comparable PE safely; never display negative/zero PE as a valid multiple."""
    if comparable_pe is not None and comparable_pe > 0:
        return f"{comparable_pe:.2f}x"
    if pe_status == PE_MISSING:
        return "数据暂缺"
    return PE_STATUS_LABELS_ZH.get(pe_status, "不适用")


def _extract_sec_evidence_meta(
    fund: Dict[str, Any],
    fact_keys: tuple[str, ...],
    trace_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Extract SEC EDGAR filing provenance & metric formula onto an evidence item when present."""
    if not isinstance(fund, dict):
        return {}
    facts_prov = fund.get("facts_provenance") if isinstance(fund.get("facts_provenance"), dict) else {}
    periods = fund.get("periods") if isinstance(fund.get("periods"), dict) else {}
    annual_periods = periods.get("annual") if isinstance(periods.get("annual"), list) else []
    latest_period = annual_periods[0] if annual_periods and isinstance(annual_periods[0], dict) else {}
    latest_period_facts = latest_period.get("facts") if isinstance(latest_period.get("facts"), dict) else {}
    sec_filing = fund.get("sec_filing") if isinstance(fund.get("sec_filing"), dict) else {}
    traces = fund.get("metric_traces") if isinstance(fund.get("metric_traces"), dict) else {}

    fact_node: Dict[str, Any] = {}
    for key in fact_keys:
        if isinstance(facts_prov.get(key), dict):
            fact_node = facts_prov[key]
            break
        if isinstance(latest_period_facts.get(key), dict):
            fact_node = latest_period_facts[key]
            break

    trace_node = traces.get(trace_key) if (trace_key and isinstance(traces.get(trace_key), dict)) else {}

    cik = fund.get("cik") or sec_filing.get("cik")
    form = fact_node.get("form") or sec_filing.get("form") or latest_period.get("form")
    accn = fact_node.get("accn") or sec_filing.get("accession_number") or latest_period.get("accn")
    filing_date = fact_node.get("filed") or sec_filing.get("filing_date") or latest_period.get("filed")
    report_period = fact_node.get("end") or sec_filing.get("report_period") or latest_period.get("end")
    url = fact_node.get("sec_url") or sec_filing.get("url") or latest_period.get("sec_url")
    xbrl_tag = fact_node.get("xbrl_tag") or sec_filing.get("xbrl_tag")
    currency = (
        fact_node.get("currency")
        or trace_node.get("currency")
        or sec_filing.get("currency")
        or fund.get("reporting_currency")
    )
    formula = trace_node.get("formula")

    meta: Dict[str, Any] = {}
    for k, v in (
        ("cik", cik),
        ("form", form),
        ("accession_number", accn),
        ("filing_date", filing_date),
        ("report_period", report_period),
        ("url", url),
        ("xbrl_tag", xbrl_tag),
        ("currency", currency),
        ("formula", formula),
    ):
        if v is not None and str(v).strip() != "":
            meta[k] = v
    return meta


def _filter_bars_as_of(bars: List[Dict[str, Any]], as_of_utc: Optional[str]) -> List[Dict[str, Any]]:
    if not bars or not as_of_utc:
        return list(bars)
    cutoff_date = str(as_of_utc)[:10]
    return [b for b in bars if isinstance(b, dict) and str(b.get("date") or "")[:10] <= cutoff_date]


def _percentile_stats(series: List[float], current_value: float) -> Dict[str, Any]:
    ordered = sorted(series)
    n = len(ordered)
    rank = sum(1 for x in ordered if x <= current_value) / n * 100.0

    def _q(p: float) -> float:
        idx = min(n - 1, max(0, int(round((n - 1) * p))))
        return round(ordered[idx], 2)

    return {
        "current": round(current_value, 2),
        "percentile": round(rank, 1),
        "min": round(ordered[0], 2),
        "p25": _q(0.25),
        "median": _q(0.50),
        "p75": _q(0.75),
        "max": round(ordered[-1], 2),
    }


def _compute_valuation_percentiles(
    bars: List[Dict[str, Any]],
    *,
    current_price: float,
    fund: Dict[str, Any],
    resolved_pe_ttm: Optional[float],
    resolved_market_cap: Optional[float],
    market: str,
    symbol: str,
    as_of_utc: Optional[str] = None,
    min_bars: int = 60,
) -> Dict[str, Any]:
    """Compute honest historical PE/PS valuation percentiles from closed bars + fundamentals.

    NEVER fabricates percentiles when history or positive trailing denominators are insufficient.
    """
    is_crypto = market == "crypto" or str(fund.get("asset_class") or "").lower() == "crypto"
    if is_crypto:
        return {
            "applicable": False,
            "pe_percentile": None,
            "ps_percentile": None,
            "pe_band": None,
            "ps_band": None,
            "sample_bars": 0,
            "methodology": None,
            "insufficient_history_reason": "加密现货资产不适用公司估值分位。",
        }

    pit_bars = _filter_bars_as_of(bars, as_of_utc)
    try:
        from data_gateway.closed_bars import select_closed_bars

        closed_bars = select_closed_bars(pit_bars, symbol=symbol, interval="1d") if not as_of_utc else pit_bars
    except Exception:
        closed_bars = pit_bars

    dated_closes: List[tuple[str, float]] = []
    for b in closed_bars:
        if not isinstance(b, dict):
            continue
        d_str = str(b.get("date") or "")[:10]
        c_val = _finite(b.get("close"))
        if len(d_str) == 10 and c_val is not None and c_val > 0:
            dated_closes.append((d_str, c_val))
    dated_closes.sort(key=lambda item: item[0])

    if len(dated_closes) < min_bars:
        return {
            "applicable": True,
            "pe_percentile": None,
            "ps_percentile": None,
            "pe_band": None,
            "ps_band": None,
            "sample_bars": len(dated_closes),
            "methodology": None,
            "insufficient_history_reason": (
                f"历史已收盘 K 线样本不足（当前 {len(dated_closes)} 根，至少需要 {min_bars} 根），无法计算可信历史估值分位。"
            ),
        }

    periods = fund.get("periods") if isinstance(fund.get("periods"), dict) else {}
    annual_periods = [
        p for p in (periods.get("annual") or []) if isinstance(p, dict)
    ]

    # Check if multi-period PIT EPS/RPS history is available
    eps_periods: List[tuple[str, float]] = []
    rps_periods: List[tuple[str, float]] = []
    for p in annual_periods:
        filed = str(p.get("filed") or p.get("end") or "")[:10]
        shares = _finite(p.get("diluted_shares"))
        ni = _finite(p.get("net_income"))
        rev = _finite(p.get("revenue"))
        if len(filed) == 10 and shares is not None and shares > 0:
            if ni is not None and ni > 0:
                eps_periods.append((filed, ni / shares))
            if rev is not None and rev > 0:
                rps_periods.append((filed, rev / shares))
    eps_periods.sort(key=lambda x: x[0])
    rps_periods.sort(key=lambda x: x[0])

    pe_band: Optional[Dict[str, Any]] = None
    ps_band: Optional[Dict[str, Any]] = None
    methodology_parts: List[str] = []

    if resolved_pe_ttm is not None and resolved_pe_ttm > 0 and current_price > 0:
        if len(eps_periods) >= 2:
            pe_series: List[float] = []
            for d_str, close_val in dated_closes:
                active_eps = None
                for f_date, eps_val in eps_periods:
                    if f_date <= d_str:
                        active_eps = eps_val
                if active_eps is not None and active_eps > 0:
                    pe_series.append(close_val / active_eps)
            if len(pe_series) >= min_bars:
                pe_band = _percentile_stats(pe_series, resolved_pe_ttm)
                pe_band["methodology"] = "pit_multi_period_eps"
                pe_band["basis_note_zh"] = "基于本地已收盘 K 线与分期已披露稀释 EPS 重建的历史 PE 分位"
                methodology_parts.append("pit_multi_period_eps")
        if pe_band is None:
            pe_series = [resolved_pe_ttm * (c / current_price) for _, c in dated_closes]
            pe_band = _percentile_stats(pe_series, resolved_pe_ttm)
            pe_band["methodology"] = "price_implied_over_current_ttm_eps"
            pe_band["basis_note_zh"] = "基于近窗已收盘价格相对当前 TTM EPS 隐含的 PE 区间分位（未含历史 EPS 变动）"
            methodology_parts.append("price_implied_over_current_ttm_eps")

    ps_val = _finite(fund.get("ps_ttm"))
    if (ps_val is None or ps_val <= 0) and resolved_market_cap is not None and resolved_market_cap > 0:
        tot_rev = _finite(fund.get("total_revenue"))
        if tot_rev is not None and tot_rev > 0:
            ps_val = round(resolved_market_cap / tot_rev, 4)

    if ps_val is not None and ps_val > 0 and current_price > 0:
        if len(rps_periods) >= 2:
            ps_series: List[float] = []
            for d_str, close_val in dated_closes:
                active_rps = None
                for f_date, rps_val in rps_periods:
                    if f_date <= d_str:
                        active_rps = rps_val
                if active_rps is not None and active_rps > 0:
                    ps_series.append(close_val / active_rps)
            if len(ps_series) >= min_bars:
                ps_band = _percentile_stats(ps_series, ps_val)
                ps_band["methodology"] = "pit_multi_period_rps"
                ps_band["basis_note_zh"] = "基于本地已收盘 K 线与分期已披露每股营收重建的历史 PS 分位"
                methodology_parts.append("pit_multi_period_rps")
        if ps_band is None:
            ps_series = [ps_val * (c / current_price) for _, c in dated_closes]
            ps_band = _percentile_stats(ps_series, ps_val)
            ps_band["methodology"] = "price_implied_over_current_ttm_rps"
            ps_band["basis_note_zh"] = "基于近窗已收盘价格相对当前 TTM 营收隐含的 PS 区间分位（未含历史营收变动）"
            methodology_parts.append("price_implied_over_current_ttm_rps")

    if pe_band is None and ps_band is None:
        return {
            "applicable": True,
            "pe_percentile": None,
            "ps_percentile": None,
            "pe_band": None,
            "ps_band": None,
            "sample_bars": len(dated_closes),
            "lookback_start": dated_closes[0][0],
            "lookback_end": dated_closes[-1][0],
            "methodology": None,
            "insufficient_history_reason": "当前缺少有效正值 PE(TTM) 或 PS(TTM)（例如亏损或基本面缺失），无法计算历史估值分位。",
        }

    return {
        "applicable": True,
        "pe_percentile": pe_band["percentile"] if pe_band else None,
        "ps_percentile": ps_band["percentile"] if ps_band else None,
        "pe_band": pe_band,
        "ps_band": ps_band,
        "sample_bars": len(dated_closes),
        "lookback_start": dated_closes[0][0],
        "lookback_end": dated_closes[-1][0],
        "methodology": "+".join(dict.fromkeys(methodology_parts)),
        "insufficient_history_reason": None,
    }


def _build_deterministic_bear_case(
    *,
    is_crypto: bool,
    resolved_pe_ttm: Optional[float],
    resolved_peg: Optional[float],
    fund: Dict[str, Any],
    indicators: Dict[str, Any],
    risk_lock: Dict[str, Any],
    rsk_score: float,
    unavailable_metrics: List[str],
    dig_str: str,
) -> List[Dict[str, Any]]:
    """Deterministic bear-case / risk arguments strictly grounded in [E1]..[E6] (offline-ready)."""
    items: List[Dict[str, Any]] = []
    if risk_lock.get("active"):
        items.append(
            {
                "category": "硬风控锁定",
                "severity": "CRITICAL",
                "point": f"硬风控锁定生效：{'；'.join(risk_lock.get('reasons') or [])} [E5]",
                "evidence_refs": ["E5"],
            }
        )
    if not is_crypto:
        if resolved_pe_ttm is not None and resolved_pe_ttm >= 35.0:
            items.append(
                {
                    "category": "高估值压缩风险",
                    "severity": "HIGH",
                    "point": f"PE(TTM) 为 {resolved_pe_ttm:.1f}x，25x 消化年限 {dig_str}，增长稍有不及预期即面临估值下修 [E3]",
                    "evidence_refs": ["E3"],
                }
            )
        elif resolved_peg is not None and resolved_peg >= 2.0:
            items.append(
                {
                    "category": "成长溢价透支",
                    "severity": "MEDIUM",
                    "point": f"PEG 达 {resolved_peg:.2f}，当前价格已透支较高盈利增长预期 [E3]",
                    "evidence_refs": ["E3"],
                }
            )
        fcf = _finite(fund.get("free_cash_flow"))
        if fcf is not None and fcf < 0:
            items.append(
                {
                    "category": "自由现金流为负",
                    "severity": "HIGH",
                    "point": f"自由现金流为负（{fcf:,.0f}），扩张依赖外部融资或现金消耗 [E2]",
                    "evidence_refs": ["E2"],
                }
            )
        d2e = _finite(fund.get("debt_to_equity"))
        if d2e is not None and d2e >= 120.0:
            items.append(
                {
                    "category": "财务杠杆偏高",
                    "severity": "MEDIUM",
                    "point": f"资产负债比(D/E) 达 {d2e:.1f}%，利率波动与再融资成本压力需警惕 [E4]",
                    "evidence_refs": ["E4"],
                }
            )
        rev_g = _finite(fund.get("revenue_growth_yoy"))
        if rev_g is not None and rev_g < 0:
            items.append(
                {
                    "category": "营收同比萎缩",
                    "severity": "HIGH",
                    "point": f"营业收入同比增速 {_fmt_pct(rev_g, signed=True)}，基本面景气度承压 [E3]",
                    "evidence_refs": ["E3"],
                }
            )
    mdd = _finite(indicators.get("max_drawdown_252d"))
    vol = _finite(indicators.get("annual_volatility_60d"))
    if mdd is not None and abs(mdd) >= 0.18:
        items.append(
            {
                "category": "深度历史回撤",
                "severity": "HIGH" if abs(mdd) >= 0.30 else "MEDIUM",
                "point": f"近 252 日最大回撤 {_fmt_pct(mdd)}，60 日年化波动率 {_fmt_pct(vol)} [E5]",
                "evidence_refs": ["E5"],
            }
        )
    if unavailable_metrics:
        items.append(
            {
                "category": "数据覆盖盲区",
                "severity": "MEDIUM",
                "point": f"共 {len(unavailable_metrics)} 项指标暂缺（如 {', '.join(unavailable_metrics[:3])}），决策置信度受限 [E5][E6]",
                "evidence_refs": ["E5", "E6"],
            }
        )
    if not items:
        items.append(
            {
                "category": "常规风险约束",
                "severity": "MEDIUM",
                "point": f"当前综合风险评分 {rsk_score:.1f}/100，仍须严格遵守止损与仓位纪律 [E5][E6]",
                "evidence_refs": ["E5", "E6"],
            }
        )
    return items[:6]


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

    if has_as_of_cutoff:
        bars = _filter_bars_as_of(bars, normalized_as_of)

    bench_sym = _market_benchmark_symbol(market)
    bench_bars: List[Dict[str, Any]] = []
    if canonical != bench_sym:
        try:
            bench_bars, _ = gateway.get_bars_with_provenance(
                bench_sym, period="1y", interval="1d", force_refresh=False
            )
            if has_as_of_cutoff:
                bench_bars = _filter_bars_as_of(bench_bars, normalized_as_of)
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
    raw_pe_candidate = (
        fund.get("pe_ttm")
        if (fund.get("pe_ttm") is not None or block_live_valuation)
        else quote.get("pe_ratio")
    )
    asset_cls = fund.get("asset_class") or ("crypto" if market == "crypto" else "equity")
    pe_status, resolved_pe_ttm = classify_pe(
        raw_pe_candidate,
        net_income=fund.get("net_income"),
        asset_class=asset_cls,
    )
    raw_fpe = _finite(fund.get("forward_pe"))
    resolved_forward_pe = raw_fpe if (raw_fpe is not None and raw_fpe > 0) else None
    raw_peg = _finite(fund.get("peg_ratio"))
    resolved_peg = raw_peg if (raw_peg is not None and raw_peg > 0) else None
    resolved_market_cap = (
        fund.get("market_cap")
        if (fund.get("market_cap") is not None or block_live_valuation)
        else quote.get("market_cap")
    )
    fund_src = str(fund_prov.get("source") or "unavailable")
    fund_as_of = str(
        fund.get("disclosed_at_utc")
        or fund.get("available_at_utc")
        or fund_prov.get("fetched_at")
        or generated_at
    )
    quote_src = str(quote.get("source") or "unknown")
    quote_as_of = str(quote.get("updated_at") or generated_at)
    bar_src = str((bar_prov or {}).get("source") or quote_src)
    bar_as_of = str(
        (indicators.get("last_date") or normalized_as_of)
        if has_as_of_cutoff
        else ((bar_prov or {}).get("fetched_at") or indicators.get("last_date") or generated_at)
    )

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
        digestion={**digestion, "pe_ttm": resolved_pe_ttm},
        fundamentals=fund,
    )
    inv_bd = (score_res.get("breakdown") or {}).get("investment") or {}
    rsk_bd = (score_res.get("breakdown") or {}).get("risk") or {}
    dq = score_res.get("data_quality") or {}

    fin_ccy = str(fund.get("reporting_currency") or fund.get("financial_currency") or currency)
    valuation_percentiles = _compute_valuation_percentiles(
        bars,
        current_price=price,
        fund=fund,
        resolved_pe_ttm=resolved_pe_ttm,
        resolved_market_cap=_finite(resolved_market_cap),
        market=market,
        symbol=canonical,
        as_of_utc=normalized_as_of,
    )
    pe_display = _fmt_pe_display(resolved_pe_ttm, pe_status)

    # 2. Deterministic Evidence Chain [E1]..[E6] (AI-8)
    vix_level = dq.get("vix_level")
    vix_str = _fmt_num(vix_level, digits=2) if dq.get("vix_available") else "不可用"
    earns_days = fund.get("next_earnings_days")
    earns_str = f"{int(earns_days)} 天后" if isinstance(earns_days, int) and not isinstance(earns_days, bool) else "数据暂缺"
    dig_years = digestion.get("digestion_years")
    dig_str = f"{dig_years:.2f} 年" if _finite(dig_years) is not None else "不可测算"

    e2_sec = _extract_sec_evidence_meta(
        fund,
        ("gross_profit", "operating_income", "net_income", "operating_cash_flow"),
        trace_key="gross_margin",
    )
    e3_sec = _extract_sec_evidence_meta(
        fund,
        ("total_revenue", "net_income"),
        trace_key="revenue_growth_yoy",
    )
    e4_sec = _extract_sec_evidence_meta(
        fund,
        ("shareholders_equity", "long_term_debt", "total_liabilities", "total_assets"),
        trace_key="debt_to_equity",
    )

    evidences: List[Dict[str, Any]] = [
        {
            "id": "E1",
            "category": "Market Quote & Technicals",
            "fact": (
                f"{canonical} 最新价格 {price:.2f} {currency}（涨跌幅 {_fmt_num(quote.get('change_percent'), '%')}），"
                f"20日涨跌幅 {_fmt_pct(indicators.get('return_20d'), signed=True)}，"
                f"MA20={_fmt_num(indicators.get('ma20'))}，MA60={_fmt_num(indicators.get('ma60'))}，"
                f"20日支撑位 {_fmt_num(indicators.get('support_20d'))}，"
                f"RSI14={_fmt_num(indicators.get('rsi_14'), digits=1)}，"
                f"归一化MACD柱={_fmt_pct(indicators.get('macd_hist_pct'), signed=True)}"
            ),
            "source": f"{quote_src} / {bar_src}",
            "as_of": quote_as_of,
            "currency": currency,
        },
        {
            "id": "E2",
            "category": "Profitability & Cash Flow",
            "observations": {
                "free_cash_flow": _finite(fund.get("free_cash_flow")),
                "gross_margin": _finite(fund.get("gross_margin")),
                "operating_margin": _finite(fund.get("operating_margin")),
                "roe": _finite(fund.get("roe")),
            },
            "fact": (
                f"毛利率 {_fmt_pct(fund.get('gross_margin'))}，"
                f"营业利润率 {_fmt_pct(fund.get('operating_margin'))}，"
                f"ROE {_fmt_pct(fund.get('roe'))}，"
                f"自由现金流 {_fmt_num(fund.get('free_cash_flow'))} {fin_ccy}，"
                f"自由现金流/营收 {_fmt_pct(fund.get('fcf_to_revenue'))}"
            ),
            "source": fund_src,
            "as_of": fund_as_of,
            "currency": fin_ccy,
            **e2_sec,
        },
        {
            "id": "E3",
            "category": "Growth, Valuation & Digestion",
            "observations": {
                "pe_ttm": _finite(resolved_pe_ttm),
                "pe_ttm_status": pe_status,
                "peg_ratio": _finite(resolved_peg),
                "revenue_growth_yoy": _finite(fund.get("revenue_growth_yoy")),
                "earnings_growth_yoy": _finite(fund.get("earnings_growth_yoy")),
            },
            "fact": (
                f"营收同比 {_fmt_pct(fund.get('revenue_growth_yoy'), signed=True)}，"
                f"利润同比 {_fmt_pct(fund.get('earnings_growth_yoy'), signed=True)}，"
                f"PE(TTM) {pe_display}，"
                f"Forward PE {_fmt_num(resolved_forward_pe, 'x')}，"
                f"PEG {_fmt_num(resolved_peg)}，"
                f"25x PE 估值消化年限 {dig_str}"
            ),
            "source": fund_src,
            "as_of": fund_as_of,
            "currency": fin_ccy,
            **e3_sec,
        },
        {
            "id": "E4",
            "category": "Financial Health & Profile",
            "observations": {
                "debt_to_equity": _finite(fund.get("debt_to_equity")),
                "current_ratio": _finite(fund.get("current_ratio")),
            },
            "fact": (
                f"行业 {fund.get('sector') or '未披露'} / {fund.get('industry') or '未披露'}，"
                f"市值 {_fmt_mcap(resolved_market_cap, currency)}，"
                f"资产负债比(D/E) {_fmt_num(fund.get('debt_to_equity'), '%')}，"
                f"流动比率 {_fmt_num(fund.get('current_ratio'))}"
            ),
            "source": fund_src,
            "as_of": fund_as_of,
            "currency": fin_ccy,
            **e4_sec,
        },
        {
            "id": "E5",
            "category": "Risk, Drawdown, Earnings & VIX",
            "observations": {
                "next_earnings_days": earns_days if isinstance(earns_days, int) and not isinstance(earns_days, bool) else None,
                "beta": _finite(fund.get("beta")),
                "risk_score": _finite(rsk_score),
            },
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
            "as_of": normalized_as_of if has_as_of_cutoff else generated_at,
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

    # The threshold is a rule; the references identify only the observations behind it.
    falsification_conditions = [
        f"{condition} {refs}" for condition, refs in zip(
            falsification_conditions, ("[E1]", "[E2][E3][E6]", "[E5][E6]"), strict=True
        )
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
                f"PE(TTM) {pe_display}，"
                f"Forward PE {_fmt_num(resolved_forward_pe, 'x')}，PEG {_fmt_num(resolved_peg)}，"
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
            "content": " ".join(falsification_conditions),
            "evidence_refs": checked_evidence_refs(" ".join(falsification_conditions), {e["id"] for e in evidences}),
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

    bear_case = _build_deterministic_bear_case(
        is_crypto=is_crypto,
        resolved_pe_ttm=resolved_pe_ttm,
        resolved_peg=resolved_peg,
        fund=fund,
        indicators=indicators,
        risk_lock=risk_lock,
        rsk_score=rsk_score,
        unavailable_metrics=unavailable_metrics,
        dig_str=dig_str,
    )
    fundamentals_snapshot: Dict[str, Any] = {
        **fund,
        "pe_ttm": resolved_pe_ttm,
        "pe_ttm_status": pe_status,
        "forward_pe": resolved_forward_pe,
        "peg_ratio": resolved_peg,
        "market_cap": _finite(resolved_market_cap),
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
        "bear_case": bear_case,
        "peer_context": peer_context,
        "periods": fund.get("periods") if isinstance(fund.get("periods"), dict) else {"annual": [], "quarterly": []},
        "metric_traces": fund.get("metric_traces") if isinstance(fund.get("metric_traces"), dict) else {},
        "valuation_percentiles": valuation_percentiles,
        "fundamentals_snapshot": fundamentals_snapshot,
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
