"""Evidence-Grounded Market Event Impact Analyzer (`POST /api/intelligence/analyze-event`).

Transforms any news headline or market dynamic into a traceable, 6-category
separated impact brief:
- `event_fact`: exact unmodified news headline, source, timestamp, URL.
- `affected_assets`: live quotes, 3D scores, watchlist/portfolio exposure (zero fabrication).
- `evidences`: `[E1]..[En]` verifiable data anchors.
- `deterministic_analysis`: rule-based impact dimensions, watch triggers,
  and falsification conditions (always available with zero LLM key).
- `ai_interpretation`: strictly separated optional LLM synthesis grounded on
  `[E1]..[En]` (`None` whenever unconfigured or on error, zero secret leakage).
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

import httpx

from config import resolve_llm_config
from data_gateway.gateway import gateway
from data_gateway.quality import QualityStatus
from data_gateway.symbols import InvalidSymbolError, resolve_symbol_identity
from database import SessionLocal, ensure_intelligence_tables
from intelligence.workbench_service import _load_holding_map, get_watchlist
from models.intelligence import EventAnalysisCache, MarketNewsItem
from research.prompt_hygiene import UNTRUSTED_DATA_SYSTEM_GUARD, wrap_untrusted_data
from research.service import _EVIDENCE_REF_RE, checked_evidence_refs, sanitize_llm_error
from scoring.fusion import ScoreFusionEngine

logger = logging.getLogger(__name__)

_CATEGORY_IMPACT_MAP: Dict[str, List[str]] = {
    "财报业绩": ["盈利预期与 EPS 修正", "估值倍数（PE/PEG）重估", "财报后跳空与隐含波动率变化"],
    "宏观政策": ["无风险利率与贴现率重定价", "成长股 vs 价值股风格轮动", "跨市场汇率与资金流向"],
    "风险监管": ["风险溢价抬升与估值折价", "潜在合规成本或业务受限", "短期资金避险与回撤风险"],
    "并购重组": ["资本结构与股东回报变化", "协同效应与整合执行风险", "事件驱动套利与溢价波动"],
    "行业催化": ["行业景气度与订单预期上修", "产业链上下游估值外溢", "量价突破与资金关注度变化"],
    "市场动态": ["短期情绪与资金流向变化", "关联标的量价趋势延续或反转", "持仓集中度与波动风险管理"],
}


def _invoke_llm_event_synthesis(
    llm_cfg: Dict[str, Any],
    event_fact: Dict[str, Any],
    evidences: List[Dict[str, Any]],
) -> tuple[Optional[Dict[str, Any]], str, Optional[str]]:
    """Invoke configured LLM (OpenAI-compatible or Anthropic) with strict evidence grounding."""
    api_key = llm_cfg.get("api_key") or ""
    if not api_key:
        return None, "not_configured", None

    provider = str(llm_cfg.get("active_provider") or llm_cfg.get("provider") or "openai_compatible")
    model = str(llm_cfg.get("active_model") or llm_cfg.get("model") or "gpt-4o-mini")
    base_url = str(llm_cfg.get("base_url") or "https://api.openai.com/v1").rstrip("/")
    timeout = float(llm_cfg.get("timeout_seconds") or 15.0)

    valid_ids = [e["id"] for e in evidences]
    valid_set = set(valid_ids)
    id_range = f"[{valid_ids[0]}]-[{valid_ids[-1]}]" if valid_ids else "[E1]"
    evidence_lines = "\n".join(
        f"[{e['id']}] ({e['category']}) {e['fact']} (Source: {e['source']}, AsOf: {e['as_of']})"
        for e in evidences
    )
    system_prompt = (
        "你是 QuantPilot AI 投资工作台事件影响分析师。严禁编造任何未出现在证据中的价格、财报数字或新闻细节。"
        f"核心结论必须标注证据编号 {id_range}，用 220 字以内分点说明：1) 直接影响路径 2) 需核验的观察点与证伪信号。"
        "不得给出确定性收益承诺或直接买入/卖出指令。\n"
        f"{UNTRUSTED_DATA_SYSTEM_GUARD}"
    )
    fenced_title = wrap_untrusted_data("event_title", event_fact.get("title") or "", max_len=400)
    fenced_summary = wrap_untrusted_data("event_summary", event_fact.get("summary") or "无", max_len=1000)
    fenced_evidences = wrap_untrusted_data("event_evidences", evidence_lines, max_len=3500)
    user_prompt = (
        f"事件标题：\n{fenced_title}\n"
        f"事件摘要：\n{fenced_summary}\n"
        f"已核验证据：\n{fenced_evidences}"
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
                    "max_tokens": 500,
                    "temperature": 0.2,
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
            resp = httpx.post(
                f"{base_url}/chat/completions",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "temperature": 0.2,
                    "max_tokens": 500,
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
            msg = choices[0].get("message") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else None
            content = str(msg.get("content") or "").strip() if isinstance(msg, dict) else ""

        if not content:
            return None, "error_fallback", "LLM returned empty content"

        raw_cited = list(dict.fromkeys(_EVIDENCE_REF_RE.findall(content)))
        if not raw_cited:
            return (
                None,
                "error_fallback",
                "AI 事件解读未标注有效证据编号 [E#]，已拒绝无引用解读并保留确定性事件分析。",
            )
        refs = checked_evidence_refs(content, valid_set)
        if not refs:
            return (
                None,
                "error_fallback",
                "AI 事件解读引用了不存在的证据编号，已拦截并保留确定性事件分析。",
            )
        return (
            {
                "type": "ai_interpretation",
                "provider": provider,
                "model": model,
                "content": content,
                "evidence_refs": refs,
            },
            "ok",
            None,
        )
    except Exception as exc:
        err_msg = sanitize_llm_error(f"{type(exc).__name__}: {exc}", api_key)
        logger.warning("Event LLM synthesis failed: %s", err_msg)
        return None, "error_fallback", err_msg


def _lookup_news_record(news_id: str) -> Optional[Dict[str, Any]]:
    ensure_intelligence_tables()
    db = SessionLocal()
    try:
        rec = db.query(MarketNewsItem).filter_by(news_id=news_id).first()
        if rec is None:
            return None
        try:
            syms = json.loads(rec.symbols_json or "[]")
        except json.JSONDecodeError:
            syms = []
        return {
            "news_id": rec.news_id,
            "title": rec.title,
            "summary": rec.summary or "",
            "url": rec.url,
            "source": rec.source,
            "market": rec.market,
            "category": rec.category,
            "symbols": syms if isinstance(syms, list) else [],
            "published_at": rec.published_at.replace(tzinfo=timezone.utc).isoformat()
            if rec.published_at
            else datetime.now(timezone.utc).isoformat(),
        }
    finally:
        db.close()


def analyze_market_event(
    *,
    news_id: Optional[str] = None,
    title: Optional[str] = None,
    summary: Optional[str] = None,
    source: Optional[str] = None,
    url: Optional[str] = None,
    published_at: Optional[str] = None,
    market: Optional[str] = None,
    category: Optional[str] = None,
    symbols: Optional[Sequence[str]] = None,
    force_refresh: bool = False,
    public_only: bool = False,
) -> Dict[str, Any]:
    """Generate a strictly grounded impact analysis for a news event or market dynamic."""
    ensure_intelligence_tables()

    record: Dict[str, Any] = {}
    if news_id:
        found = _lookup_news_record(news_id.strip())
        if found:
            record = found

    final_title = (title or record.get("title") or "").strip()
    if not final_title:
        raise ValueError("Either a valid news_id or non-empty event title is required.")

    final_summary = (summary if summary is not None else record.get("summary") or "").strip()
    final_source = (source or record.get("source") or "用户提交事件").strip()
    final_url = url if url is not None else record.get("url")
    final_pub = (published_at or record.get("published_at") or datetime.now(timezone.utc).isoformat()).strip()
    final_market = (market or record.get("market") or "macro").strip()
    final_category = (category or record.get("category") or "市场动态").strip()

    raw_symbols = list(symbols or []) or list(record.get("symbols") or [])
    canonical_symbols: List[str] = []
    for s in raw_symbols:
        try:
            canon = resolve_symbol_identity(str(s))["canonical"]
            if canon not in canonical_symbols:
                canonical_symbols.append(canon)
        except InvalidSymbolError:
            continue

    # If macro event has no explicit ticker, evaluate key cross-market bellwethers
    is_macro_fallback = False
    if not canonical_symbols:
        is_macro_fallback = True
        canonical_symbols = ["SPY", "2800.HK", "000300.SH"]

    resolved_news_id = (
        (news_id or record.get("news_id") or "").strip()
        or hashlib.sha256(f"{final_source}|{final_title}".encode("utf-8")).hexdigest()[:16]
    )

    llm_cfg = resolve_llm_config()
    llm_configured = bool(llm_cfg.get("configured"))
    mode_tag = "llm" if llm_configured else "det"
    scope_tag = "pub" if public_only else "priv"
    cache_key = f"{resolved_news_id}:{mode_tag}:{','.join(canonical_symbols[:3])}:{scope_tag}"

    if not force_refresh:
        db = SessionLocal()
        try:
            cached_row = db.query(EventAnalysisCache).filter_by(cache_key=cache_key).first()
            if cached_row and cached_row.payload_json:
                cached_payload = json.loads(cached_row.payload_json)
                if isinstance(cached_payload, dict):
                    cached_payload["cache_hit"] = True
                    return cached_payload
        except Exception:
            pass
        finally:
            db.close()

    if public_only:
        from intelligence.workbench_service import DEFAULT_STARTER_WATCHLIST

        wl_set = {str(it.get("symbol") or "").upper() for it in DEFAULT_STARTER_WATCHLIST}
        holdings: Dict[str, Dict[str, Any]] = {}
        try:
            from models.engine_models import EngineVirtualPosition

            db = SessionLocal()
            try:
                v_rows = db.query(EngineVirtualPosition).filter(EngineVirtualPosition.quantity > 1e-9).all()
                for vr in v_rows:
                    sym_u = str(vr.symbol or "").upper()
                    prev_q = float((holdings.get(sym_u) or {}).get("quantity") or 0.0)
                    holdings[sym_u] = {"quantity": round(prev_q + float(vr.quantity or 0.0), 4)}
            finally:
                db.close()
        except Exception:
            holdings = {}
    else:
        wl_set = {it["canonical_symbol"] for it in get_watchlist()["items"]}
        holdings = _load_holding_map()

    event_fact = {
        "news_id": resolved_news_id,
        "title": final_title,
        "summary": final_summary,
        "source": final_source,
        "url": final_url,
        "published_at": final_pub,
        "market": final_market,
        "category": final_category,
    }

    evidences: List[Dict[str, Any]] = [
        {
            "id": "E1",
            "category": "新闻原文事实",
            "fact": f"来源 {final_source} 发布：{final_title}" + (f"（摘要：{final_summary[:180]}）" if final_summary else ""),
            "source": final_source,
            "as_of": final_pub,
        }
    ]

    affected_assets: List[Dict[str, Any]] = []
    unavailable_metrics: List[str] = []
    ev_idx = 2

    for sym in canonical_symbols[:3]:
        holding = holdings.get(sym)
        try:
            quote = gateway.get_quote(sym)
        except Exception:
            quote = {"symbol": sym, "price": None, "quality_status": QualityStatus.UNAVAILABLE}

        q_status = quote.get("quality_status") or QualityStatus.UNAVAILABLE
        price = quote.get("price") if q_status != QualityStatus.UNAVAILABLE and isinstance(quote.get("price"), (int, float)) and quote["price"] > 0 else None
        chg = quote.get("change_percent") if price is not None and isinstance(quote.get("change_percent"), (int, float)) else None
        ccy = quote.get("currency") or "USD"

        score_data: Optional[Dict[str, Any]] = None
        if price is not None:
            try:
                score_data = ScoreFusionEngine.evaluate_symbol(sym, save_to_db=False)
            except Exception:
                score_data = None

        comp = score_data.get("composite_score") if score_data and score_data.get("data_quality", {}).get("score_status") != "UNAVAILABLE" else None
        risk = score_data.get("risk_score") if score_data and score_data.get("data_quality", {}).get("score_status") != "UNAVAILABLE" else None
        earns = (score_data.get("fundamentals_summary") or {}).get("next_earnings_days") if score_data else None

        asset_row = {
            "symbol": sym,
            "name": quote.get("name") or sym,
            "currency": ccy,
            "price": round(float(price), 4) if price is not None else None,
            "change_percent": round(float(chg), 2) if chg is not None else None,
            "quality_status": q_status,
            "composite_score": comp,
            "risk_score": risk,
            "next_earnings_days": earns,
            "in_watchlist": sym in wl_set,
            "in_portfolio": holding is not None,
            "holding_quantity": holding["quantity"] if holding else 0.0,
        }
        affected_assets.append(asset_row)

        if price is not None:
            score_part = f"，综合评分 {comp} / 风险评分 {risk}" if comp is not None and risk is not None else "（评分暂缺）"
            hold_part = f"，当前模拟持仓 {holding['quantity']:g} 股" if holding else ""
            earns_part = f"，距下次财报约 {earns} 天" if isinstance(earns, int) else ""
            evidences.append(
                {
                    "id": f"E{ev_idx}",
                    "category": f"实盘与量化快照 ({sym})",
                    "fact": (
                        f"{sym} 当前参考价 {price:.2f} {ccy}"
                        f"{f'（日涨跌 {chg:+.2f}%）' if chg is not None else ''}"
                        f"{score_part}{hold_part}{earns_part}。"
                    ),
                    "source": f"gateway:{quote.get('source', 'unknown')} / measured_v2",
                    "as_of": quote.get("updated_at") or datetime.now(timezone.utc).isoformat(),
                }
            )
            ev_idx += 1
        else:
            unavailable_metrics.append(f"{sym} 实时报价与量化评分不可用")

    # Add market VIX / volatility anchor if available
    overview = gateway.get_market_overview()
    if overview.get("vix_available") and overview.get("vix_level") is not None:
        evidences.append(
            {
                "id": f"E{ev_idx}",
                "category": "市场波动背景",
                "fact": f"当前 VIX 为 {overview['vix_level']:.2f}，市场波动状态判定为 {overview.get('market_regime')}。",
                "source": "gateway:overview",
                "as_of": overview.get("timestamp") or datetime.now(timezone.utc).isoformat(),
            }
        )
    else:
        unavailable_metrics.append("VIX 波动率指数暂不可用")

    impact_dims = _CATEGORY_IMPACT_MAP.get(final_category, _CATEGORY_IMPACT_MAP["市场动态"])
    held_assets = [a["symbol"] for a in affected_assets if a["in_portfolio"]]
    watched_assets = [a["symbol"] for a in affected_assets if a["in_watchlist"]]
    exposure_note = (
        f"涉及你的模拟持仓：{', '.join(held_assets)}，建议优先复核仓位与止损边界。"
        if held_assets
        else (
            f"涉及你的自选观察标的：{', '.join(watched_assets)}，当前无直接持仓敞口。"
            if watched_assets
            else (
                "属于宏观/跨市场动态，已关联主要市场风向标用于对照观察。"
                if is_macro_fallback
                else "关联标的暂不在你的自选或持仓列表中。"
            )
        )
    )

    deterministic_analysis = {
        "type": "inference",
        "event_category": final_category,
        "exposure_summary": exposure_note,
        "impact_dimensions": impact_dims,
        "watch_triggers": [
            f"观察关联标的（{', '.join(a['symbol'] for a in affected_assets)}）在消息消化后 1–3 个交易日的量价确认 [E1]。",
            "对照三维评分中的风险分项与财报窗口，避免在事件波动放大期追高或忽视止损纪律。",
        ],
        "falsification_conditions": [
            "若后续官方公告/财报实际口径与当前快讯预期相反，则该事件催化逻辑失效。",
            "若相关标的放量跌破 20 日均线且相对强弱持续转弱，则市场未认可利好传导。",
        ],
        "evidence_refs": [e["id"] for e in evidences],
    }

    ai_interp, llm_status, llm_error = _invoke_llm_event_synthesis(llm_cfg, event_fact, evidences)
    generation_mode = "llm_synthesized" if ai_interp is not None else "deterministic_event_brief"

    payload: Dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "cache_hit": False,
        "generation_mode": generation_mode,
        "llm_configured": llm_configured,
        "llm_provider": llm_cfg.get("provider"),
        "llm_model": llm_cfg.get("model"),
        "llm_status": llm_status,
        "llm_error": llm_error,
        "event_fact": event_fact,
        "affected_assets": affected_assets,
        "evidences": evidences,
        "deterministic_analysis": deterministic_analysis,
        "ai_interpretation": ai_interp,
        "unavailable_metrics": unavailable_metrics,
        "disclaimer": "本分析严格区分新闻原文事实、量化实盘数据、规则推断与 AI 解读，仅作研究参考，不构成投资建议。",
    }

    # Cache only when there was no transient LLM error so retries work after fixing LLM config
    if llm_status in ("not_configured", "ok"):
        db = SessionLocal()
        try:
            serialized = json.dumps(payload, ensure_ascii=False)
            existing = db.query(EventAnalysisCache).filter_by(cache_key=cache_key).first()
            now_naive = datetime.now(timezone.utc).replace(tzinfo=None)
            if existing is None:
                db.add(
                    EventAnalysisCache(
                        cache_key=cache_key,
                        news_id=resolved_news_id,
                        generation_mode=generation_mode,
                        payload_json=serialized,
                        created_at=now_naive,
                    )
                )
            else:
                existing.generation_mode = generation_mode
                existing.payload_json = serialized
                existing.created_at = now_naive
            db.commit()
        except Exception as exc:
            logger.warning("Failed to cache event analysis: %s", exc)
            db.rollback()
        finally:
            db.close()

    return payload
