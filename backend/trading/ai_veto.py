"""AI Black-Swan Veto Filter & Devil's Advocate / Pre-Mortem Thesis Stress-Tester.

Design principles (Phase C + TradingAgents adversarial risk committee):
1. Deterministic hard rules ALWAYS execute first with zero LLM dependency:
   - Earnings blackout (<= 48h => VETO_BLOCK; 3-5d => REDUCE_HALF)
   - Bilingual severe black-swan news scanner (delisting, hack, SEC charges, bankruptcy, etc.)
   - Risk-reduction SELL orders are NEVER blocked by entry black-swan rules.
2. Optional LLM semantic risk review can only ESCALATE caution (strict monotonicity:
   an LLM can never override a deterministic VETO_BLOCK into ALLOW).
3. Fail-Safe degradation: LLM timeout / HTTP failure / unparseable JSON never fabricates
   an "all clear"; it records `llm_veto_degraded=True` with sanitized errors and, under
   `FORCE_SEMI_AUTO`, escalates `force_human_confirm=True` for manual approval.
4. `run_thesis_stress_test()` equips `/research` with a Bull vs. Devil's Advocate debate
   and 6-month Pre-Mortem failure analysis grounded in `[E1]..[En]` evidence anchors.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

import httpx

from config import resolve_llm_config
from data_gateway.gateway import gateway
from data_gateway.symbols import resolve_symbol_identity
from research.prompt_hygiene import (
    UNTRUSTED_DATA_SYSTEM_GUARD,
    filter_valid_evidence_refs,
    sanitize_untrusted_text,
    wrap_untrusted_data,
)
from research.service import checked_evidence_refs, generate_research_brief, sanitize_llm_error

logger = logging.getLogger(__name__)

VALID_VETO_DECISIONS = ("ALLOW", "REDUCE_HALF", "VETO_BLOCK")
_DECISION_RANK = {"ALLOW": 0, "REDUCE_HALF": 1, "VETO_BLOCK": 2}
VALID_FAIL_SAFE_MODES = ("DETERMINISTIC_ONLY", "FORCE_SEMI_AUTO")

_CRITICAL_BLACK_SWAN_KEYWORDS: Tuple[Tuple[str, str], ...] = (
    ("delist", "退市风险"),
    ("delisting", "退市风险"),
    ("bankruptcy", "破产重组"),
    ("chapter 11", "破产保护"),
    ("insolvency", "资不抵债"),
    ("accounting fraud", "财务造假"),
    ("fraud charges", "欺诈指控"),
    ("sec charges", "SEC 正式起诉"),
    ("indictment", "刑事起诉"),
    ("exchange hack", "交易所安全事件"),
    ("hacked", "安全漏洞/被盗"),
    ("exploit", "合约/协议被攻击"),
    ("withdrawals halted", "暂停提币/流动性冻结"),
    ("halted trading", "紧急停牌"),
    ("trading halt", "紧急停牌"),
    ("sanction", "制裁限制"),
    ("退市", "退市风险"),
    ("破产", "破产重组"),
    ("立案调查", "监管立案调查"),
    ("财务造假", "财务造假"),
    ("交易所被盗", "交易所安全事件"),
    ("暂停提币", "流动性冻结"),
    ("暴雷", "重大信用/财务暴雷"),
    ("强制停牌", "强制停牌"),
    ("流动性危机", "流动性危机"),
)

_ELEVATED_RISK_KEYWORDS: Tuple[Tuple[str, str], ...] = (
    ("antitrust", "反垄断审查"),
    ("regulatory probe", "监管调查"),
    ("sec inquiry", "SEC 问询"),
    ("investigation", "合规/监管调查"),
    ("class action", "集体诉讼"),
    ("lawsuit", "重大诉讼"),
    ("downgrade", "评级下调"),
    ("profit warning", "盈利预警"),
    ("guidance cut", "业绩指引下调"),
    ("recall", "产品召回"),
    ("tariff", "关税冲击"),
    ("监管调查", "监管调查"),
    ("业绩下修", "业绩预告下修"),
    ("下调评级", "机构评级下调"),
    ("重大诉讼", "重大诉讼"),
    ("大额减持", "股东大额减持"),
    ("亏损预警", "亏损预警"),
)

# Optional test seam for mocking httpx.post in unit tests without live network calls
_VETO_LLM_POST_FN: Optional[Callable[..., Any]] = None


def set_veto_llm_post_fn(fn: Optional[Callable[..., Any]]) -> None:
    global _VETO_LLM_POST_FN
    _VETO_LLM_POST_FN = fn


def _higher_decision(a: str, b: str) -> str:
    ra = _DECISION_RANK.get(a, 0)
    rb = _DECISION_RANK.get(b, 0)
    return a if ra >= rb else b


def _extract_json_object(raw_text: str) -> Optional[Dict[str, Any]]:
    """Extract first valid JSON object from raw LLM response (handles markdown code fences)."""
    if not raw_text:
        return None
    text = raw_text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL | re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def _scan_news_black_swans(news_items: List[Dict[str, Any]]) -> Tuple[str, int, List[Dict[str, Any]], List[str]]:
    """Scan news headlines/summaries for deterministic critical or elevated black-swan events."""
    decision = "ALLOW"
    risk_score = 0
    matched_rules: List[Dict[str, Any]] = []
    evidence_lines: List[str] = []

    for idx, item in enumerate(news_items[:10], start=1):
        title = str(item.get("title") or "").strip()
        summary = str(item.get("summary") or "").strip()
        blob = f"{title} {summary}".lower()
        ev_id = f"N{idx}"
        evidence_lines.append(f"[{ev_id}] {title} ({item.get('source') or 'news'}, {item.get('published_at') or ''})")

        crit_hit = next(((kw, label) for kw, label in _CRITICAL_BLACK_SWAN_KEYWORDS if kw in blob), None)
        if crit_hit:
            decision = _higher_decision(decision, "VETO_BLOCK")
            risk_score = max(risk_score, 92)
            matched_rules.append(
                {
                    "rule": "BLACK_SWAN_NEWS_CRITICAL",
                    "severity": "CRITICAL",
                    "decision": "VETO_BLOCK",
                    "label": crit_hit[1],
                    "keyword": crit_hit[0],
                    "evidence_ref": ev_id,
                    "detail": f"快讯命中高危黑天鹅关键词「{crit_hit[0]}」({crit_hit[1]})：{title[:120]}",
                }
            )
            continue

        elev_hit = next(((kw, label) for kw, label in _ELEVATED_RISK_KEYWORDS if kw in blob), None)
        if elev_hit:
            decision = _higher_decision(decision, "REDUCE_HALF")
            risk_score = max(risk_score, 64)
            matched_rules.append(
                {
                    "rule": "ELEVATED_NEWS_RISK",
                    "severity": "HIGH",
                    "decision": "REDUCE_HALF",
                    "label": elev_hit[1],
                    "keyword": elev_hit[0],
                    "evidence_ref": ev_id,
                    "detail": f"快讯命中风险警示关键词「{elev_hit[0]}」({elev_hit[1]})：{title[:120]}",
                }
            )

    return decision, risk_score, matched_rules, evidence_lines


def _call_llm_veto_review(
    llm_cfg: Dict[str, Any],
    *,
    symbol: str,
    side: str,
    strategy_id: str,
    entry_price: Optional[float],
    stop_loss_price: Optional[float],
    take_profit_price: Optional[float],
    next_earnings_days: Optional[int],
    news_evidence_lines: List[str],
    deterministic_summary: str,
) -> Tuple[Optional[Dict[str, Any]], str, Optional[str]]:
    """Invoke configured LLM as a skeptical Black-Swan Risk Officer & Devil's Advocate."""
    api_key = llm_cfg.get("api_key") or ""
    if not api_key:
        return None, "not_configured", None

    provider = str(llm_cfg.get("provider") or "openai_compatible")
    model = str(llm_cfg.get("model") or "gpt-4o-mini")
    base_url = str(llm_cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
    timeout = float(llm_cfg.get("timeout_seconds") or 12.0)

    post_fn = _VETO_LLM_POST_FN or httpx.post

    system_prompt = (
        "你是 QuantPilot AI 自动交易系统的【黑天鹅风控官与魔鬼代言人（Devil's Advocate）】。"
        "你的职责不是预测涨跌，而是审查一笔即将执行的交易意图是否存在突发黑天鹅、财报跳空、监管打击、"
        "流动性崩溃或严重逻辑漏洞。严禁编造证据中不存在的事实。\n"
        f"{UNTRUSTED_DATA_SYSTEM_GUARD}\n"
        "请严格只输出一个 JSON 对象，不要输出其他解释文字，字段格式如下：\n"
        '{"decision": "ALLOW" | "REDUCE_HALF" | "VETO_BLOCK", '
        '"risk_score": 0到100整数, '
        '"reason": "一句话核心风控理由", '
        '"devils_advocate": ["反方质疑1", "反方质疑2"], '
        '"evidence_refs": ["N1"]}'
    )
    allowed_refs = set(
        re.findall(r"\[([NE]\d+)\]", "\n".join(news_evidence_lines or []))
    )
    news_block = "\n".join(news_evidence_lines) if news_evidence_lines else "（当前未检索到该标的近期快讯）"
    fenced_news = wrap_untrusted_data("news_headlines", news_block, max_len=3000)
    fenced_precheck = wrap_untrusted_data("deterministic_precheck", deterministic_summary, max_len=1200)
    safe_symbol = sanitize_untrusted_text(symbol, max_len=32)
    safe_strategy = sanitize_untrusted_text(strategy_id, max_len=64)
    user_prompt = (
        f"标的：{safe_symbol} | 方向：{side} | 策略：{safe_strategy}\n"
        f"计划入场价：{entry_price} | 止损价：{stop_loss_price} | 止盈价：{take_profit_price}\n"
        f"距离下次财报天数：{next_earnings_days if next_earnings_days is not None else '未知'}\n"
        f"确定性风控预检结论：\n{fenced_precheck}\n"
        f"最新关联快讯证据：\n{fenced_news}"
    )

    try:
        if provider == "anthropic":
            resp = post_fn(
                f"{base_url}/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "max_tokens": 420,
                    "temperature": 0.1,
                    "system": system_prompt,
                    "messages": [{"role": "user", "content": user_prompt}],
                },
                timeout=timeout,
            )
            if resp.status_code != 200:
                return None, "error_fallback", sanitize_llm_error(f"HTTP {resp.status_code}", api_key)
            body = resp.json()
            blocks = body.get("content") if isinstance(body, dict) else None
            texts = [b.get("text", "") for b in (blocks or []) if isinstance(b, dict) and b.get("type") == "text"]
            raw_text = "\n".join(t.strip() for t in texts if t and t.strip()).strip()
        else:
            resp = post_fn(
                f"{base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "temperature": 0.1,
                    "max_tokens": 420,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
                timeout=timeout,
            )
            if resp.status_code != 200:
                return None, "error_fallback", sanitize_llm_error(f"HTTP {resp.status_code}", api_key)
            body = resp.json()
            choices = body.get("choices") if isinstance(body, dict) else None
            if not choices or not isinstance(choices, list):
                return None, "error_fallback", "LLM response missing choices"
            msg = choices[0].get("message") if isinstance(choices[0], dict) else {}
            raw_text = str((msg or {}).get("content") or "").strip()

        parsed = _extract_json_object(raw_text)
        if not parsed:
            return None, "error_fallback", "LLM 返回非合法 JSON 结构，已触发安全降级"

        dec = str(parsed.get("decision") or "").strip().upper()
        if dec not in VALID_VETO_DECISIONS:
            return None, "error_fallback", f"LLM 返回非法 decision={dec!r}，已触发安全降级"

        try:
            score = max(0, min(100, int(float(parsed.get("risk_score", 50)))))
        except (TypeError, ValueError):
            score = 50

        da_list = parsed.get("devils_advocate")
        if not isinstance(da_list, list):
            da_list = []
        refs = parsed.get("evidence_refs")
        validated_refs = filter_valid_evidence_refs(refs, allowed_refs)[:6]

        return (
            {
                "decision": dec,
                "risk_score": score,
                "reason": str(parsed.get("reason") or "").strip()[:300] or f"LLM 判定为 {dec}",
                "devils_advocate": [str(x).strip()[:200] for x in da_list if str(x).strip()][:4],
                "evidence_refs": validated_refs,
                "provider": provider,
                "model": model,
            },
            "ok",
            None,
        )
    except Exception as exc:
        return None, "error_fallback", sanitize_llm_error(f"{type(exc).__name__}: {exc}", api_key)


def evaluate_trade_veto(
    *,
    symbol: str,
    side: str = "BUY",
    strategy_id: str = "chanlun_structure",
    entry_price: Optional[float] = None,
    stop_loss_price: Optional[float] = None,
    take_profit_price: Optional[float] = None,
    fail_safe_mode: str = "DETERMINISTIC_ONLY",
    news_items: Optional[List[Dict[str, Any]]] = None,
    fundamentals: Optional[Dict[str, Any]] = None,
    market_regime: Optional[Dict[str, Any]] = None,
    crash_halt: Optional[Dict[str, Any]] = None,
    macro_calendar: Optional[Dict[str, Any]] = None,
    bars: Optional[List[Dict[str, Any]]] = None,
    include_live_regime: Optional[bool] = None,
    enable_llm: bool = True,
) -> Dict[str, Any]:
    """Run deterministic Black-Swan + Macro Regime + Devil's Advocate checks followed by optional LLM review."""
    from services.macro_calendar import get_macro_calendar_snapshot
    from services.market_regime import (
        evaluate_crash_halt,
        get_cross_market_liquidity,
        get_vix_regime_snapshot,
    )

    ident = resolve_symbol_identity(symbol)
    canonical = ident["canonical"]
    market = ident["market"]
    norm_side = str(side or "BUY").strip().upper()
    norm_fail_safe = (
        fail_safe_mode.strip().upper()
        if fail_safe_mode and fail_safe_mode.strip().upper() in VALID_FAIL_SAFE_MODES
        else "DETERMINISTIC_ONLY"
    )
    now_iso = datetime.now(timezone.utc).isoformat()

    # Risk-reduction exits are never blocked by entry black-swan checks
    if norm_side == "SELL":
        return {
            "symbol": canonical,
            "side": norm_side,
            "strategy_id": strategy_id,
            "decision": "ALLOW",
            "risk_score": 0,
            "reason": "卖出平仓属于降险操作，黑天鹅开仓过滤器直接放行。",
            "deterministic_decision": "ALLOW",
            "triggered_rules": [],
            "devils_advocate": [],
            "news_checked_count": 0,
            "next_earnings_days": None,
            "regime_snapshot": None,
            "llm_status": "skipped_exit",
            "llm_veto_degraded": False,
            "llm_error": None,
            "llm_review": None,
            "force_human_confirm": False,
            "evaluated_at": now_iso,
        }

    # 1. Gather fundamentals (for next_earnings_days) if not injected
    fund_data: Dict[str, Any] = fundamentals if fundamentals is not None else {}
    if fundamentals is None and market != "crypto":
        try:
            fund_data = gateway.get_fundamentals(canonical) or {}
        except Exception as exc:
            logger.debug("Veto fundamentals fetch skipped for %s: %s", canonical, exc)
            fund_data = {}

    next_earnings_days: Optional[int] = None
    raw_ed = fund_data.get("next_earnings_days")
    if raw_ed is not None and not isinstance(raw_ed, bool):
        try:
            next_earnings_days = int(raw_ed)
        except (TypeError, ValueError):
            next_earnings_days = None

    # 2. Gather recent symbol news if not injected
    news_list: List[Dict[str, Any]]
    news_unavailable = False
    if news_items is not None:
        news_list = list(news_items)
    else:
        try:
            from intelligence.news_service import get_market_news

            res = get_market_news(scope="all", symbol=canonical, limit=8, force_refresh=False)
            news_list = list(res.get("items") or [])
            if res.get("quality_status") == "UNAVAILABLE":
                news_unavailable = True
        except Exception as exc:
            logger.debug("Veto news fetch skipped for %s: %s", canonical, exc)
            news_list = []
            news_unavailable = True

    # 2b. Gather live macro regime / crash halt / macro calendar when running live (or explicitly injected)
    auto_live_regime = (
        bool(include_live_regime)
        if include_live_regime is not None
        else (fundamentals is None and news_items is None)
    )
    vix_snap: Optional[Dict[str, Any]] = None
    liq_snap: Optional[Dict[str, Any]] = None
    if market_regime is not None:
        if "vix_regime" in market_regime or "cross_market_liquidity" in market_regime:
            vix_snap = market_regime.get("vix_regime")
            liq_snap = market_regime.get("cross_market_liquidity")
        else:
            vix_snap = market_regime
    elif auto_live_regime:
        try:
            vix_snap = get_vix_regime_snapshot(force_refresh=False)
        except Exception as exc:
            logger.debug("Veto VIX regime fetch skipped: %s", exc)
        try:
            liq_snap = get_cross_market_liquidity(force_refresh=False)
        except Exception as exc:
            logger.debug("Veto liquidity fetch skipped: %s", exc)

    crash_snap: Optional[Dict[str, Any]] = crash_halt
    if crash_snap is None:
        use_bars = bars
        if use_bars is None and auto_live_regime:
            try:
                use_bars = gateway.get_historical_bars(canonical, period="1mo", interval="1d", force_refresh=False)
            except Exception as exc:
                logger.debug("Veto crash bars fetch skipped for %s: %s", canonical, exc)
                use_bars = None
        if use_bars:
            from data_gateway.closed_bars import select_closed_bars

            use_bars = select_closed_bars(use_bars, symbol=canonical, interval="1d")
        if use_bars:
            crash_snap = evaluate_crash_halt(canonical, use_bars, live_price=entry_price)

    cal_snap: Optional[Dict[str, Any]] = macro_calendar
    if cal_snap is None and auto_live_regime:
        try:
            cal_snap = get_macro_calendar_snapshot(force_refresh=False)
        except Exception as exc:
            logger.debug("Veto macro calendar fetch skipped: %s", exc)

    # 3. Deterministic hard rules
    det_decision = "ALLOW"
    risk_score = 12
    triggered_rules: List[Dict[str, Any]] = []
    devils_advocate: List[str] = []
    force_human_confirm = False

    # 3a. Earnings window blackout
    if next_earnings_days is not None and 0 <= next_earnings_days <= 2:
        det_decision = _higher_decision(det_decision, "VETO_BLOCK")
        risk_score = max(risk_score, 88)
        triggered_rules.append(
            {
                "rule": "EARNINGS_48H_BLACKOUT",
                "severity": "CRITICAL",
                "decision": "VETO_BLOCK",
                "label": "48小时财报黑窗",
                "detail": f"{canonical} 将在 {next_earnings_days} 天内发布财报，存在跳空穿仓风险，硬规则禁止自动新开仓。",
            }
        )
        devils_advocate.append(f"财报倒计时仅 {next_earnings_days} 天：盘后跳空可能直接击穿止损位导致实际亏损远超预算。")
    elif next_earnings_days is not None and 3 <= next_earnings_days <= 5:
        det_decision = _higher_decision(det_decision, "REDUCE_HALF")
        risk_score = max(risk_score, 58)
        triggered_rules.append(
            {
                "rule": "EARNINGS_5D_CAUTION",
                "severity": "HIGH",
                "decision": "REDUCE_HALF",
                "label": "财报临近半仓保护",
                "detail": f"{canonical} 将在 {next_earnings_days} 天内发布财报，自动触发仓位减半保护（REDUCE_HALF）。",
            }
        )
        devils_advocate.append(f"财报临近（{next_earnings_days} 天）：隐含波动率抬升，需防事件前资金获利回吐。")

    # 3b. News black-swan scan
    news_dec, news_score, news_rules, news_ev_lines = _scan_news_black_swans(news_list)
    det_decision = _higher_decision(det_decision, news_dec)
    risk_score = max(risk_score, news_score)
    triggered_rules.extend(news_rules)
    for nr in news_rules:
        devils_advocate.append(nr["detail"])

    # 3c. Structural Devil's Advocate sanity challenges
    if entry_price and stop_loss_price and entry_price > 0 and stop_loss_price > 0:
        sl_dist_pct = abs(entry_price - stop_loss_price) / entry_price * 100.0
        if sl_dist_pct < 1.5:
            devils_advocate.append(
                f"止损距离仅 {sl_dist_pct:.2f}%，极易在正常盘中噪声或插针行情中被扫损出局。"
            )
            risk_score = max(risk_score, 28)
        elif sl_dist_pct > 15.0:
            devils_advocate.append(
                f"止损幅度高达 {sl_dist_pct:.2f}%，若仓位未严格按止损反算将显著放大回撤。"
            )
            risk_score = max(risk_score, 35)
        if take_profit_price and take_profit_price > entry_price and entry_price > stop_loss_price:
            rr = (take_profit_price - entry_price) / max(entry_price - stop_loss_price, 1e-9)
            if rr < 1.2:
                devils_advocate.append(
                    f"当前计划盈亏比仅 {rr:.2f}:1（低于 1.2:1 经验下限），需要较高胜率才能维持正期望。"
                )
                risk_score = max(risk_score, 32)
    else:
        devils_advocate.append("未显式提供结构化止损/止盈参考位，建议依赖硬风控闸门强制校验止损。")

    # 3d. VIX term-structure backwardation / extreme panic hard brake -> VETO_BLOCK
    if isinstance(vix_snap, dict):
        if vix_snap.get("hard_brake"):
            det_decision = _higher_decision(det_decision, "VETO_BLOCK")
            risk_score = max(risk_score, 90)
            ratio = vix_snap.get("vix_term_ratio")
            spot = vix_snap.get("vix_spot")
            detail = (
                f"VIX 期限结构倒挂或极端恐慌硬刹车生效（VIX={spot}, VIX/VIX3M={ratio}），硬规则禁止自动新开仓。"
                if ratio is not None
                else f"VIX 极端恐慌硬刹车生效（VIX={spot} ≥ 30），硬规则禁止自动新开仓。"
            )
            triggered_rules.append(
                {
                    "rule": "VIX_BACKWARDATION_BRAKE",
                    "severity": "CRITICAL",
                    "decision": "VETO_BLOCK",
                    "label": "VIX 期限倒挂硬刹车",
                    "detail": detail,
                }
            )
            devils_advocate.append(detail)
        elif vix_snap.get("degraded"):
            devils_advocate.append("VIX 期限结构源暂不可用（盲区降级），请手动关注大盘波动风险。")

    # 3e. Single-stock ATR crash halt / 3-day anti-knife cooldown -> VETO_BLOCK
    if isinstance(crash_snap, dict) and (crash_snap.get("halt_active") or crash_snap.get("cooldown_active")):
        det_decision = _higher_decision(det_decision, "VETO_BLOCK")
        risk_score = max(risk_score, 92)
        rule_code = "ATR_CRASH_HALT" if crash_snap.get("halt_active") else "CRASH_3D_COOLDOWN"
        label = "单标暴跌熔断防接刀" if crash_snap.get("halt_active") else "3日暴跌防接刀冷却"
        detail = crash_snap.get("reason") or f"{canonical} 处于单标暴跌防接飞刀保护期，禁止左侧新开仓。"
        triggered_rules.append(
            {
                "rule": rule_code,
                "severity": "CRITICAL",
                "decision": "VETO_BLOCK",
                "label": label,
                "detail": detail,
            }
        )
        devils_advocate.append(detail)

    # 3f. Tier-1 US macro release 15-minute anti-whipsaw blackout -> VETO_BLOCK
    if isinstance(cal_snap, dict):
        if cal_snap.get("blackout_active"):
            det_decision = _higher_decision(det_decision, "VETO_BLOCK")
            risk_score = max(risk_score, 86)
            detail = cal_snap.get("banner_zh") or "美国重磅宏观数据发布前 15 分钟防插针黑窗生效，硬规则暂停新开仓。"
            triggered_rules.append(
                {
                    "rule": "MACRO_EVENT_15M_BLACKOUT",
                    "severity": "CRITICAL",
                    "decision": "VETO_BLOCK",
                    "label": "宏观重磅数据 15 分钟黑窗",
                    "detail": detail,
                }
            )
            devils_advocate.append(detail)
        elif cal_snap.get("upcoming_warning") and cal_snap.get("banner_zh"):
            devils_advocate.append(cal_snap["banner_zh"])
            risk_score = max(risk_score, 36)

    # 3g. Cross-market liquidity tightening (HYG/IEF, DXY, USD/JPY) -> REDUCE_HALF (+ force human confirm if >=2)
    if isinstance(liq_snap, dict) and int(liq_snap.get("stress_count") or 0) >= 1:
        stress_cnt = int(liq_snap["stress_count"])
        flags_txt = "、".join(liq_snap.get("stress_flags") or [])
        det_decision = _higher_decision(det_decision, "REDUCE_HALF")
        risk_score = max(risk_score, 74 if stress_cnt >= 2 else 54)
        if stress_cnt >= 2:
            force_human_confirm = True
        detail = (
            f"跨市场流动性多因子共振收紧（{flags_txt}），触发半仓保护（REDUCE_HALF）并强制转入人工复核。"
            if stress_cnt >= 2
            else f"跨市场流动性局部收紧（{flags_txt}），自动触发仓位减半保护（REDUCE_HALF）。"
        )
        triggered_rules.append(
            {
                "rule": "CROSS_MARKET_LIQUIDITY_STRESS",
                "severity": "HIGH" if stress_cnt >= 2 else "MEDIUM",
                "decision": "REDUCE_HALF",
                "label": "跨市场流动性收紧保护",
                "detail": detail,
            }
        )
        devils_advocate.append(detail)

    if news_unavailable or not news_list:
        devils_advocate.append("当前未拉取到该标的最新快讯，黑天鹅事件覆盖存在信息盲区，请保持仓位克制。")

    det_summary = (
        "；".join(r["detail"] for r in triggered_rules[:2])
        if triggered_rules
        else f"确定性黑天鹅预检通过（已扫描 {len(news_list)} 条快讯，无高危事件、VIX 倒挂、暴跌熔断或 48h 财报窗口）"
    )

    # 4. Optional LLM semantic risk review
    llm_review: Optional[Dict[str, Any]] = None
    llm_status = "disabled"
    llm_error: Optional[str] = None
    llm_degraded = False
    final_decision = det_decision

    if enable_llm:
        llm_cfg = resolve_llm_config()
        llm_review, llm_status, llm_error = _call_llm_veto_review(
            llm_cfg,
            symbol=canonical,
            side=norm_side,
            strategy_id=strategy_id,
            entry_price=entry_price,
            stop_loss_price=stop_loss_price,
            take_profit_price=take_profit_price,
            next_earnings_days=next_earnings_days,
            news_evidence_lines=news_ev_lines,
            deterministic_summary=det_summary,
        )
        if llm_status == "ok" and llm_review:
            # Strict monotonicity: LLM can only maintain or escalate caution
            final_decision = _higher_decision(det_decision, llm_review["decision"])
            risk_score = max(risk_score, int(llm_review["risk_score"]))
            for da in llm_review.get("devils_advocate") or []:
                if da not in devils_advocate:
                    devils_advocate.append(da)
        elif llm_status == "error_fallback":
            llm_degraded = True
            if norm_fail_safe == "FORCE_SEMI_AUTO" and final_decision != "VETO_BLOCK":
                force_human_confirm = True

    if final_decision == "VETO_BLOCK":
        block_rule = next((r for r in triggered_rules if r["decision"] == "VETO_BLOCK"), None)
        reason = (
            block_rule["detail"]
            if block_rule is not None
            else (llm_review["reason"] if llm_review else "黑天鹅风控官已拦截该开仓委托")
        )
    elif final_decision == "REDUCE_HALF":
        half_rule = next((r for r in triggered_rules if r["decision"] == "REDUCE_HALF"), None)
        reason = (
            half_rule["detail"]
            if half_rule is not None
            else (llm_review["reason"] if llm_review else "存在中度事件风险，触发仓位减半保护")
        )
    else:
        reason = det_summary
        if llm_degraded and force_human_confirm:
            reason = f"LLM 风控复核异常降级（{llm_error}），按保守策略自动转入待人工确认队列。"

    regime_snapshot = {
        "vix_state": vix_snap.get("state") if isinstance(vix_snap, dict) else None,
        "vix_term_ratio": vix_snap.get("vix_term_ratio") if isinstance(vix_snap, dict) else None,
        "vix_hard_brake": bool(vix_snap.get("hard_brake")) if isinstance(vix_snap, dict) else False,
        "liquidity_stress_level": liq_snap.get("stress_level") if isinstance(liq_snap, dict) else None,
        "liquidity_stress_count": int(liq_snap.get("stress_count") or 0) if isinstance(liq_snap, dict) else 0,
        "crash_halt_active": bool(crash_snap.get("halt_active")) if isinstance(crash_snap, dict) else False,
        "crash_cooldown_active": bool(crash_snap.get("cooldown_active")) if isinstance(crash_snap, dict) else False,
        "macro_blackout_active": bool(cal_snap.get("blackout_active")) if isinstance(cal_snap, dict) else False,
    }

    return {
        "symbol": canonical,
        "market": market,
        "side": norm_side,
        "strategy_id": strategy_id,
        "decision": final_decision,
        "risk_score": int(risk_score),
        "reason": reason[:320],
        "deterministic_decision": det_decision,
        "triggered_rules": triggered_rules,
        "devils_advocate": devils_advocate[:8],
        "news_checked_count": len(news_list),
        "next_earnings_days": next_earnings_days,
        "regime_snapshot": regime_snapshot,
        "llm_status": llm_status,
        "llm_veto_degraded": llm_degraded,
        "llm_error": llm_error,
        "llm_review": llm_review,
        "force_human_confirm": force_human_confirm,
        "fail_safe_mode": norm_fail_safe,
        "evaluated_at": now_iso,
    }


def _call_llm_adversarial_debate(
    llm_cfg: Dict[str, Any],
    canonical: str,
    evidences: List[Dict[str, Any]],
    devils_advocate: List[Dict[str, Any]],
    pre_mortem: List[Dict[str, Any]],
) -> Tuple[Optional[Dict[str, Any]], str, Optional[str]]:
    """Optional separated LLM adversarial synthesis (Bull vs. Devil's Advocate)."""
    api_key = llm_cfg.get("api_key") or ""
    if not api_key:
        return None, "not_configured", None

    provider = str(llm_cfg.get("provider") or "openai_compatible")
    model = str(llm_cfg.get("model") or "gpt-4o-mini")
    base_url = str(llm_cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
    timeout = float(llm_cfg.get("timeout_seconds") or 15.0)
    post_fn = _VETO_LLM_POST_FN or httpx.post

    valid_ids = [e["id"] for e in evidences]
    valid_set = set(valid_ids)
    ev_text = "\n".join(f"[{e['id']}] ({e['category']}) {e['fact']}" for e in evidences[:12])
    da_text = "\n".join(f"- {d['challenge']}" for d in devils_advocate[:5])
    pm_text = "\n".join(f"- {p['title']}: {p['failure_path']}" for p in pre_mortem[:3])

    system_prompt = (
        "你是 QuantPilot AI 投委会【魔鬼代言人（Devil's Advocate）与事前验尸评审官】。"
        "严格基于提供的已核验证据 [E1]..[En] 进行正反方压力测试，严禁编造新数字。"
        "用 260 字以内输出：1) 多头论点最脆弱的 1-2 个假设 2) 未来 6 个月最值得盯防的证伪拐点 3) 仓位与风控应对建议。\n"
        f"{UNTRUSTED_DATA_SYSTEM_GUARD}"
    )
    safe_canonical = sanitize_untrusted_text(canonical, max_len=32)
    fenced_ev = wrap_untrusted_data("research_evidences", ev_text, max_len=3500)
    fenced_da = wrap_untrusted_data("deterministic_challenges", da_text, max_len=1500)
    fenced_pm = wrap_untrusted_data("pre_mortem_scenarios", pm_text, max_len=1500)
    user_prompt = (
        f"标的：{safe_canonical}\n已核验证据：\n{fenced_ev}\n\n"
        f"确定性反方质疑：\n{fenced_da}\n\n事前验尸情景：\n{fenced_pm}"
    )

    try:
        if provider == "anthropic":
            resp = post_fn(
                f"{base_url}/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "temperature": 0.2,
                    "max_tokens": 550,
                    "system": system_prompt,
                    "messages": [{"role": "user", "content": user_prompt}],
                },
                timeout=timeout,
            )
            if resp.status_code != 200:
                return None, "error_fallback", sanitize_llm_error(f"HTTP {resp.status_code}", api_key)
            body = resp.json()
            blocks = body.get("content") if isinstance(body, dict) else None
            texts = [b.get("text", "") for b in (blocks or []) if isinstance(b, dict) and b.get("type") == "text"]
            content = "\n".join(t.strip() for t in texts if t and t.strip()).strip()
        else:
            resp = post_fn(
                f"{base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "temperature": 0.2,
                    "max_tokens": 550,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                },
                timeout=timeout,
            )
            if resp.status_code != 200:
                return None, "error_fallback", sanitize_llm_error(f"HTTP {resp.status_code}", api_key)
            body = resp.json()
            choices = body.get("choices") if isinstance(body, dict) else None
            if not choices:
                return None, "error_fallback", "LLM response missing choices"
            content = str(((choices[0] or {}).get("message") or {}).get("content") or "").strip()

        if not content:
            return None, "error_fallback", "LLM 返回空内容"

        cited = checked_evidence_refs(content, valid_set)
        if not cited:
            return None, "error_fallback", "反方解读缺少有效证据引用，已保留规则分析。"
        return (
            {
                "type": "ai_adversarial_debate",
                "provider": provider,
                "model": model,
                "content": content,
                "evidence_refs": list(dict.fromkeys(cited)),
            },
            "ok",
            None,
        )
    except Exception as exc:
        return None, "error_fallback", sanitize_llm_error(f"{type(exc).__name__}: {exc}", api_key)


def run_thesis_stress_test(symbol: str, force_refresh: bool = False) -> Dict[str, Any]:
    """Run TradingAgents-inspired Devil's Advocate & 6-Month Pre-Mortem thesis stress test."""
    brief = generate_research_brief(symbol, force_refresh=force_refresh)
    canonical = brief["canonical_symbol"]
    evidences = list(brief.get("evidences") or [])
    available = {e["id"] for e in evidences}

    def financial_ref(key: str, value: float) -> List[str]:
        # The stress test may have fetched a newer snapshot than the brief.
        return [e["id"] for e in evidences if (e.get("observations") or {}).get(key) == value]

    dims = list(brief.get("ten_dimensions") or [])
    unavailable = list(brief.get("unavailable_metrics") or [])

    # Reuse the brief's single-pass fundamentals snapshot whenever present to prevent evidence_refs mismatch
    fund: Dict[str, Any] = {}
    if isinstance(brief.get("fundamentals_snapshot"), dict):
        fund = dict(brief["fundamentals_snapshot"])
    elif brief.get("market") != "crypto":
        try:
            fund = gateway.get_fundamentals(canonical) or {}
        except Exception:
            fund = {}

    veto_snap = evaluate_trade_veto(
        symbol=canonical,
        side="BUY",
        strategy_id="research_stress_test",
        fundamentals=fund,
        enable_llm=False,  # Deterministic news/earnings snapshot; LLM debate runs separately below
    )

    # 1. Bull case anchors (strictly from factual / inference evidence in brief)
    bull_case: List[Dict[str, Any]] = []
    for d in dims:
        if d.get("type") in ("fact", "inference") and len(bull_case) < 4:
            bull_case.append(
                {
                    "title": d.get("title") or "核心依据",
                    "point": d.get("content") or "",
                    "evidence_refs": d.get("evidence_refs") or [],
                }
            )

    # 2. Devil's Advocate challenges (systematically attacks thesis weak spots)
    devils_advocate: List[Dict[str, Any]] = []
    vuln_score = 22

    pe = fund.get("pe_ttm")
    peg = fund.get("peg_ratio")
    if isinstance(pe, (int, float)) and pe > 35:
        vuln_score += 18
        devils_advocate.append(
            {
                "category": "估值压缩",
                "severity": "HIGH",
                "challenge": f"当前静态市盈率 PE(TTM) 达 {pe:.1f}x，市场已隐含极高增长预期；一旦增速小幅放缓，将面临杀估值与杀盈利的戴维斯双杀。",
                "evidence_refs": financial_ref("pe_ttm", pe),
            }
        )
    elif isinstance(peg, (int, float)) and peg > 2.2:
        vuln_score += 12
        devils_advocate.append(
            {
                "category": "估值消化",
                "severity": "MEDIUM",
                "challenge": f"PEG 估值比达 {peg:.2f}，当前价格对未来盈利兑现的容错空间偏窄。",
                "evidence_refs": financial_ref("peg_ratio", peg),
            }
        )

    fcf = fund.get("free_cash_flow")
    d2e = fund.get("debt_to_equity")
    if isinstance(fcf, (int, float)) and fcf < 0:
        vuln_score += 16
        devils_advocate.append(
            {
                "category": "现金流造血",
                "severity": "HIGH",
                "challenge": "自由现金流（FCF）为负，扩张高度依赖外部融资或账面现金消耗，在紧缩周期抗冲击能力脆弱。",
                "evidence_refs": financial_ref("free_cash_flow", fcf),
            }
        )
    if isinstance(d2e, (int, float)) and d2e > 150:
        vuln_score += 12
        devils_advocate.append(
            {
                "category": "资产负债杠杆",
                "severity": "MEDIUM",
                "challenge": f"负债权益比达 {d2e:.1f}%，高利率环境下再融资成本与财务费用压力不容忽视。",
                "evidence_refs": financial_ref("debt_to_equity", d2e),
            }
        )

    # Event & Black-Swan vulnerabilities from veto_snap
    for rule in veto_snap.get("triggered_rules") or []:
        vuln_score += 22 if rule.get("severity") == "CRITICAL" else 12
        devils_advocate.append(
            {
                "category": rule.get("label") or "事件黑天鹅",
                "severity": rule.get("severity") or "HIGH",
                "challenge": rule.get("detail") or "",
                "evidence_refs": [rule["evidence_ref"]] if rule.get("evidence_ref") else [],
            }
        )

    # Data blind-spots challenge
    if unavailable:
        vuln_score += min(15, len(unavailable) * 2)
        devils_advocate.append(
            {
                "category": "数据覆盖盲区",
                "severity": "MEDIUM",
                "challenge": f"共有 {len(unavailable)} 项关键指标数据暂缺（如 {', '.join(unavailable[:4])}），基于不完整信息做重仓决策存在未知尾险。",
                "evidence_refs": [],
            }
        )

    # Ensure at least 3 sharp Devil's Advocate questions using falsification conditions
    for fals in brief.get("falsification_conditions") or []:
        if len(devils_advocate) >= 5:
            break
        devils_advocate.append(
            {
                "category": "逻辑证伪红线",
                "severity": "MEDIUM",
                "challenge": f"若出现以下情形，需要重新评估原有判断。{fals}",
                "evidence_refs": checked_evidence_refs(fals, available),
            }
        )

    # 3. 6-Month Pre-Mortem Scenarios ("Assume we lost 30% in 6 months — how did this trade die?")
    val_refs = [eid for eid in ("E3", "E2") if eid in available]
    macro_refs = [eid for eid in ("E5", "E1") if eid in available]
    veto_news_refs = [
        str(rule["evidence_ref"])
        for rule in (veto_snap.get("triggered_rules") or [])
        if isinstance(rule, dict) and rule.get("evidence_ref")
    ]
    event_refs = list(dict.fromkeys([eid for eid in ("E5",) if eid in available] + veto_news_refs))

    pre_mortem_scenarios: List[Dict[str, Any]] = [
        {
            "title": "情景一 · 预期增速证伪与估值中枢下移",
            "failure_path": (
                f"假设 6 个月后 {canonical} 亏损 30%：最可能源于季度营收/盈利指引不及一致预期，导致资金从成长叙事切回保守估值锚，"
                "即便公司未亏损，估值倍数收缩 25%~35% 即足以造成深度回撤。"
            ),
            "early_warning_trigger": "单季营收同比增速连续两季减速、或财报后放量跌破周线中枢下沿（ZD）。",
            "falsification_threshold": "财报后 5 日内无法收复跳空缺口，或 20 日均线拐头向下且成交量放大。",
            "probability_tier": "估值风险" if (isinstance(pe, (int, float)) and pe > 30) else "常规关注",
            "evidence_refs": val_refs,
            "evidence_note": "假设情景，未估算发生概率。",
        },
        {
            "title": "情景二 · 宏观流动性与行业贝塔共振杀跌",
            "failure_path": (
                f"即使 {canonical} 基本面无重大瑕疵，若利率预期反复、汇率波动或板块拥挤度出清，高 Beta 资产往往在 2~4 周内同步回撤 20%+，"
                "此时未严格执行硬止损的仓位将被迫在底部恐慌离场。"
            ),
            "early_warning_trigger": "VIX 恐慌指数突破 25 或基准指数（SPY/HSI/BTC）日线级别走出三卖（3S）结构。",
            "falsification_threshold": "组合总回撤触及 RiskGuard 设定红线（默认 -10%）或单笔跌破结构止损位。",
            "probability_tier": "市场风险",
            "evidence_refs": macro_refs,
            "evidence_note": "假设情景，未估算发生概率。",
        },
        {
            "title": "情景三 · 突发监管/竞争格局或事件黑天鹅",
            "failure_path": (
                "突发反垄断/关税制裁、核心大客户砍单、管理层变动或安全漏洞等非财务黑天鹅，会在盘前/24h 市场直接制造流动性真空，"
                "令传统滞后指标完全来不及反应。"
            ),
            "early_warning_trigger": "AI 黑天鹅 Veto 命中高危关键词、或财报前 48 小时黑窗未主动降仓。",
            "falsification_threshold": "触发 `VETO_BLOCK` 告警或单日异常跌幅超过历史 95% CVaR 尾险阈值。",
            "probability_tier": "高危已触发" if veto_snap["decision"] != "ALLOW" else "尾部黑天鹅",
            "evidence_refs": event_refs,
            "evidence_note": "假设情景，未估算发生概率。",
        },
    ]

    for item in devils_advocate:
        if not item["evidence_refs"]:
            item["evidence_note"] = "规则推断，缺少可核对的直接引用。"

    vuln_score = max(10, min(98, int(vuln_score)))
    if vuln_score >= 68:
        verdict = "HIGH_VULNERABILITY"
        verdict_label = "高脆弱性 · 严禁重仓 / 优先观望"
    elif vuln_score >= 42:
        verdict = "MODERATE_VULNERABILITY"
        verdict_label = "中等脆弱性 · 严格控仓与强制止损"
    else:
        verdict = "LOW_VULNERABILITY"
        verdict_label = "相对稳健 · 仍须紧盯证伪红线"

    llm_cfg = resolve_llm_config()
    ai_debate, llm_status, llm_error = _call_llm_adversarial_debate(
        llm_cfg,
        canonical=canonical,
        evidences=evidences,
        devils_advocate=devils_advocate,
        pre_mortem=pre_mortem_scenarios,
    )

    return {
        "symbol": brief["symbol"],
        "canonical_symbol": canonical,
        "name": brief["name"],
        "market": brief["market"],
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "vulnerability_score": vuln_score,
        "verdict": verdict,
        "verdict_label": verdict_label,
        "bull_case": bull_case,
        "devils_advocate": devils_advocate,
        "pre_mortem_scenarios": pre_mortem_scenarios,
        "veto_snapshot": veto_snap,
        "llm_status": llm_status,
        "llm_error": llm_error,
        "ai_adversarial_debate": ai_debate,
    }
