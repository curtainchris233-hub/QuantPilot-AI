"""Evidence-Grounded AI Research Summary Service (PRD V2.1 §3.3).

Enforces strict anti-hallucination rules:
1. Every factual metric is pre-computed deterministically and tagged `[E1]..[En]`.
2. Distinguishes Facts (实证数据), Quantitative Inferences (模型推断), and Falsification Conditions (证伪条件).
3. Supports configurable OpenAI-compatible Chat Completions LLM synthesis when an
   API key is configured on the server; otherwise outputs a transparent 10-dimension
   Deterministic Evidence Brief without pretending an LLM wrote prose.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

import httpx

from app.config import settings
from app.db import db, utc_now_iso
from app.services.indicators import compute_technical_snapshot
from app.services.market_data import market_gateway
from app.services.scoring_engine import scoring_engine

logger = logging.getLogger(__name__)


def get_llm_runtime_config() -> Dict[str, str]:
    saved = db.get_setting("llm_config") or {}
    return {
        "provider": str(saved.get("provider") or settings.llm_provider),
        "base_url": str(saved.get("base_url") or settings.llm_base_url).rstrip("/"),
        "model": str(saved.get("model") or settings.llm_model),
        "api_key": str(saved.get("api_key") or settings.llm_api_key).strip(),
    }


def _fmt_pct(v: Optional[float]) -> str:
    return f"{v * 100:.1f}%" if v is not None else "数据暂缺"


def _fmt_num(v: Optional[float], suffix: str = "") -> str:
    return f"{v:.2f}{suffix}" if v is not None else "数据暂缺"


def generate_research_summary(raw_symbol: str) -> Dict[str, Any]:
    score_resp = scoring_engine.score_stock(raw_symbol, persist_history=False)
    bars, bar_prov = market_gateway.get_daily_bars(raw_symbol, lookback_years=2)
    tech = compute_technical_snapshot(bars)
    try:
        fund = market_gateway.get_fundamentals(raw_symbol)
    except Exception:
        fund = None

    evidences: List[Dict[str, str]] = [
        {
            "id": "E1",
            "category": "Market Quote",
            "fact": f"{score_resp.canonical_symbol} 最新收盘价 {score_resp.price:.2f} {score_resp.currency}，20日涨跌幅 {_fmt_pct(tech.get('return_20d'))}，60日年化波动率 {_fmt_pct(tech.get('annual_volatility_60d'))}",
            "source": f"{bar_prov.source} ({bar_prov.fetched_at})",
        },
        {
            "id": "E2",
            "category": "Profitability & Cash Flow",
            "fact": (
                f"毛利率 {_fmt_pct(fund.gross_margin if fund else None)}，营业利润率 {_fmt_pct(fund.operating_margin if fund else None)}，"
                f"ROE {_fmt_pct(fund.roe if fund else None)}，FCF/营收 {_fmt_pct(fund.fcf_to_revenue if fund else None)}"
            ),
            "source": fund.provenance.source if fund else "unavailable",
        },
        {
            "id": "E3",
            "category": "Growth & Valuation",
            "fact": (
                f"营收同比 {_fmt_pct(fund.revenue_growth_yoy if fund else None)}，利润同比 {_fmt_pct(fund.earnings_growth_yoy if fund else None)}，"
                f"PE(TTM) {_fmt_num(fund.pe_ttm if fund else None, 'x')}，PB {_fmt_num(fund.pb if fund else None, 'x')}，PEG {_fmt_num(fund.peg_ratio if fund else None)}"
            ),
            "source": fund.provenance.source if fund else "unavailable",
        },
        {
            "id": "E4",
            "category": "3D Quant Scores",
            "fact": (
                f"Investment={score_resp.investment.total_score:.1f}/100, "
                f"Timing={score_resp.timing.total_score:.1f}/100, "
                f"Risk={score_resp.risk.total_score:.1f}/100 -> {score_resp.signal_level} ({score_resp.decision_label})"
            ),
            "source": "QuantPilot 3D Fusion Engine",
        },
    ]

    ten_dimensions = [
        {
            "index": 1,
            "title": "商业模式与行业定位",
            "type": "fact",
            "content": f"所属板块：{fund.sector or '未披露'} / {fund.industry or '未披露'} [E2]。市值规模：{f'{fund.market_cap/1e9:.2f}B {score_resp.currency}' if (fund and fund.market_cap) else '数据暂缺'}。",
        },
        {
            "index": 2,
            "title": "收入结构与增长质量",
            "type": "fact",
            "content": f"最新季度营收同比增速 {_fmt_pct(fund.revenue_growth_yoy if fund else None)}，净利润同比增速 {_fmt_pct(fund.earnings_growth_yoy if fund else None)} [E3]。",
        },
        {
            "index": 3,
            "title": "盈利壁垒与护城河代理指标",
            "type": "inference",
            "content": f"毛利率 {_fmt_pct(fund.gross_margin if fund else None)}、ROE {_fmt_pct(fund.roe if fund else None)} [E2]，对应投资评分中的盈利与品质子项分别为 {score_resp.investment.factors[1].score:.1f} 与 {score_resp.investment.factors[0].score:.1f}。",
        },
        {
            "index": 4,
            "title": "财务健康与自由现金流",
            "type": "fact",
            "content": f"资产负债比 (D/E) {_fmt_num(fund.debt_to_equity if fund else None, '%')}，流动比率 {_fmt_num(fund.current_ratio if fund else None)}，自由现金流占营收比 {_fmt_pct(fund.fcf_to_revenue if fund else None)} [E2]。",
        },
        {
            "index": 5,
            "title": "估值水平与安全边际",
            "type": "fact",
            "content": f"PE(TTM) {_fmt_num(fund.pe_ttm if fund else None, 'x')}，Forward PE {_fmt_num(fund.forward_pe if fund else None, 'x')}，PEG {_fmt_num(fund.peg_ratio if fund else None)} [E3]。估值风险子项得分 {score_resp.risk.factors[2].score:.1f}/100。",
        },
        {
            "index": 6,
            "title": "技术趋势与关键交易价位",
            "type": "fact",
            "content": f"现价 {score_resp.price:.2f}，MA20={_fmt_num(tech.get('ma20'))}，MA60={_fmt_num(tech.get('ma60'))}，20日支撑位 {_fmt_num(tech.get('support_20d'))}，20日阻力位 {_fmt_num(tech.get('resistance_20d'))}，RSI14={tech.get('rsi_14'):.1f} [E1]。",
        },
        {
            "index": 7,
            "title": "多流派评审团交叉验证",
            "type": "inference",
            "content": f"{score_resp.investment.modifiers[0].source} 修正值 {score_resp.investment.modifiers[0].delta:+.1f} 分（{score_resp.investment.modifiers[0].rationale}）[E4]。",
        },
        {
            "index": 8,
            "title": "波动回撤与事件风险",
            "type": "fact",
            "content": f"过去 252 日最大回撤 -{_fmt_pct(tech.get('max_drawdown_252d'))}，60日年化波动率 {_fmt_pct(tech.get('annual_volatility_60d'))} [E1]，综合风险分 {score_resp.risk.total_score:.1f}/100。",
        },
        {
            "index": 9,
            "title": "量化决策矩阵结论",
            "type": "inference",
            "content": f"触发规则 `{score_resp.matched_rule}` -> 输出 **{score_resp.signal_level} ({score_resp.decision_label})**，建议动作：{score_resp.decision_action} [E4]。",
        },
        {
            "index": 10,
            "title": "核心投资逻辑证伪信号",
            "type": "falsification",
            "content": " | ".join(score_resp.trade_plan.invalidation_conditions) if score_resp.trade_plan else "跌破关键均线支撑或基本面评分低于60分。",
        },
    ]

    llm_cfg = get_llm_runtime_config()
    llm_narrative: Optional[str] = None
    generation_mode = "deterministic_evidence_brief"

    if llm_cfg["api_key"]:
        prompt_facts = "\n".join(f"[{e['id']}] {e['fact']} (Source: {e['source']})" for e in evidences)
        try:
            resp = httpx.post(
                f"{llm_cfg['base_url']}/chat/completions",
                headers={"Authorization": f"Bearer {llm_cfg['api_key']}", "Content-Type": "application/json"},
                json={
                    "model": llm_cfg["model"],
                    "temperature": 0.2,
                    "max_tokens": 600,
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "你是 QuantPilot AI 机构级投研分析师。严禁编造任何未在证据列表中出现的财务或价格数字。"
                                "所有关键数据必须标注 [E1]-[E4] 证据编号，并清晰区分【事实】【推断】【证伪条件】。"
                            ),
                        },
                        {
                            "role": "user",
                            "content": f"请基于以下已核验实盘证据，撰写 250 字以内的个股核心投研摘要：\n{prompt_facts}",
                        },
                    ],
                },
                timeout=15.0,
            )
            if resp.status_code == 200:
                choices = resp.json().get("choices") or []
                if choices:
                    llm_narrative = choices[0].get("message", {}).get("content")
                    generation_mode = f"llm_synthesized ({llm_cfg['model']})"
        except Exception as exc:
            logger.warning("LLM synthesis call degraded to deterministic brief: %s", exc)

    return {
        "symbol": score_resp.canonical_symbol,
        "name": score_resp.name,
        "generated_at": utc_now_iso(),
        "generation_mode": generation_mode,
        "llm_configured": bool(llm_cfg["api_key"]),
        "llm_narrative": llm_narrative,
        "evidences": evidences,
        "ten_dimensions": ten_dimensions,
        "phase_note": "首期（Phase 1-3）提供基于实盘证据链的十维结构化摘要；完整多阶段财报原文拆解与同业矩阵工作台列入 Phase 4 AI Research 专页。",
    }
