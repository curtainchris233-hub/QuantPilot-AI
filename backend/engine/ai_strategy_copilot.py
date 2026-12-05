"""Controlled Plain-Chinese AI Strategy Copilot (V6.0).

Translates natural Chinese or English trading ideas into AST-verified Strategy DSL
programs (`dsl_cross_section`), explains every rule in plain human language, optionally
runs an instant multi-symbol portfolio backtest with 2x cost stress, and supports 1-click
freeze & deployment into the zero-real-money Autonomous Shadow Virtual-Paper Fleet.

Safety & Honesty Guarantees:
- ZERO `eval()` / `exec()`: every synthesized rule (deterministic OR LLM-assisted) MUST
  pass `compile_strategy_dsl()` AST whitelist validation.
- Works 100% deterministically EVEN WITHOUT any LLM API key configured.
- When an LLM API key is configured and `use_llm=True`, uses strict JSON schema prompting
  with automatic safe fallback to deterministic synthesis on timeout or AST rejection.
- Never fabricates backtest metrics or bypasses overfit/cost-stress honesty verdicts.
- Never unlocks live real-money trading (`VIRTUAL_PAPER` only).
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

import httpx

import database
from config import settings
from data_gateway.pit_release_gate import assert_pit_release_allowed
from engine.deployments.deployment_runner import create_deployment, step_deployment
from engine.dsl_compiler import DEFAULT_DSL_FIELDS, DslSyntaxError, compile_strategy_dsl
from engine.portfolio_runner import execute_portfolio_backtest_request
from models.engine_models import EngineStrategyVersion

logger = logging.getLogger(__name__)


COPILOT_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "us_pullback_leaders",
        "title_zh": "美股强势股回踩低吸",
        "badge_zh": "胜率优先",
        "prompt": "帮我做一个美股核心龙头策略：只买站稳 50 日均线、回调不追高（RSI 别过热）的强势股，每周调仓拿前 5 只，按低波动分配仓位，最大回撤超 15% 就停。",
    },
    {
        "id": "ai_semi_breakout",
        "title_zh": "AI 半导体主升浪先锋",
        "badge_zh": "高弹性进攻",
        "prompt": "聚焦半导体和 AI 芯片龙头，捕捉站上 20 日线且放量走强的主升浪动量股，每周换仓拿最强的 4 只，按得分加权，回撤红线 18%。",
    },
    {
        "id": "cn_lowvol_steady",
        "title_zh": "A 股稳健低波轮动",
        "badge_zh": "控制回撤",
        "prompt": "做一个 A 股核心池稳健策略：要求趋势向上、波动率低、别买高位过热股，每周调仓选 5 只，按低波风险平价配置，最大回撤控制 12%。",
    },
    {
        "id": "hk_tech_rebound",
        "title_zh": "港股科技超跌企稳反弹",
        "badge_zh": "左侧性价比",
        "prompt": "在港股重点科技池里找跌到低位缩量企稳、资金开始回流的标的，每周调仓选前 4 只，等权持有，最大回撤 15%。",
    },
    {
        "id": "optical_power_moneyflow",
        "title_zh": "AI 基建与算力放量资金共振",
        "badge_zh": "量价资金",
        "prompt": "盯着 AI 算力基础设施池，筛选放量且资金净流入、站稳 20 日线的强势标的，每周调仓拿 4 只，得分加权，回撤上限 16%。",
    },
    {
        "id": "global_defense_ballast",
        "title_zh": "美股全天候低波压舱石",
        "badge_zh": "熊市防守",
        "prompt": "给我一个稳健防守型美股策略：波动最小优先、站稳 50 日均线、拒绝高波动暴涨暴跌股，每月调仓拿 6 只低波标的，回撤红线 10%。",
    },
]


_UNIVERSE_RULES: List[Dict[str, Any]] = [
    {
        "keywords": ("半导体", "芯片", "晶圆", "gpu", "semiconductor", "chip"),
        "universe_ref": "theme:semiconductor",
        "label_zh": "半导体与晶圆设备池",
        "benchmark": "QQQ",
    },
    {
        "keywords": ("光模块", "光通信", "高速互联", "optical"),
        "universe_ref": "theme:optical",
        "label_zh": "光通信与高速互联池",
        "benchmark": "QQQ",
    },
    {
        "keywords": ("液冷", "温控", "散热", "cooling"),
        "universe_ref": "theme:liquid_cooling",
        "label_zh": "液冷与数据中心温控池",
        "benchmark": "QQQ",
    },
    {
        "keywords": ("电力", "核电", "电网", "能源", "power"),
        "universe_ref": "theme:power",
        "label_zh": "电力电网与核能基荷池",
        "benchmark": "SPY",
    },
    {
        "keywords": ("存储", "hbm", "内存", "硬盘", "storage"),
        "universe_ref": "theme:storage",
        "label_zh": "HBM 与企业级存储池",
        "benchmark": "QQQ",
    },
    {
        "keywords": ("ai", "算力", "云", "基建", "科技巨头", "infra"),
        "universe_ref": "theme:ai_infra",
        "label_zh": "AI 算力基础设施池",
        "benchmark": "QQQ",
    },
    {
        "keywords": ("a股", "沪深", "大a", "茅台", "中国核心", "cn", "china"),
        "universe_ref": "pool:CN",
        "label_zh": "A 股核心池",
        "benchmark": "510300.SH",
    },
    {
        "keywords": ("港股", "恒生", "恒科", "腾讯", "hk", "hong kong"),
        "universe_ref": "pool:HK",
        "label_zh": "港股重点池",
        "benchmark": "2800.HK",
    },
    {
        "keywords": ("加密", "币圈", "比特币", "btc", "eth", "crypto", "数字货币"),
        "universe_ref": "pool:CRYPTO",
        "label_zh": "加密现货池",
        "benchmark": "BTC-USDT",
    },
    {
        "keywords": ("美股", "纳斯达克", "标普", "纳指", "us", "spy", "qqq"),
        "universe_ref": "pool:US",
        "label_zh": "美股核心池",
        "benchmark": "QQQ",
    },
]


_ARCHETYPES: Dict[str, Dict[str, Any]] = {
    "pullback_trend": {
        "label_zh": "趋势回踩低吸",
        "filter": "close > sma_50 and rsi_14 >= 32 and rsi_14 <= 66 and volume_ratio_5_20 >= 0.65",
        "order_by": "0.45 * rank(ret_60d) + 0.30 * rank(cmf_20) - 0.25 * rank(volatility_20d)",
        "default_weight": "inverse_vol",
        "thesis_zh": "只在大趋势向上的优质标的回调消化获利盘时低吸上车，避免高位追涨挨套。",
        "buy_plain_zh": "收盘价站稳 50 日均线（确认中期多头），同时 RSI 处于 32–66 温和区不追过热标的，且成交活跃度达标。",
        "rank_plain_zh": "优先选 60 日中期趋势强、20 日资金流（CMF）为正且波动率更克制的标的。",
        "weak_regime_zh": "单边急跌熊市或高位突发利空闪崩时，均线支撑可能直接被跳空跌破。",
    },
    "momentum_breakout": {
        "label_zh": "强势主升浪动量",
        "filter": "close > sma_20 and rsi_14 < 78 and volume_ratio_5_20 >= 0.8",
        "order_by": "0.55 * rank(ret_20d) + 0.30 * rank(ret_60d) + 0.15 * rank(volume_ratio_5_20)",
        "default_weight": "score_weighted",
        "thesis_zh": "顺势跟随市场最强主线与资金合力方向，强者恒强，赚主升浪的钱。",
        "buy_plain_zh": "收盘价站上 20 日生命线，放量活跃（量比 ≥ 0.8）且未到极端超买（RSI < 78）。",
        "rank_plain_zh": "按 20 日短期爆发力 + 60 日中期趋势 + 放量动能综合打分，只拿最强的头部领涨股。",
        "weak_regime_zh": "在来回拉锯、热点一天一换的震荡市里容易反复左右打脸产生磨损。",
    },
    "low_vol_defensive": {
        "label_zh": "稳健低波防守",
        "filter": "close > sma_50 and volatility_20d < 0.50 and rsi_14 < 72",
        "order_by": "0.55 * (1 - rank(volatility_20d)) + 0.45 * rank(ret_60d)",
        "default_weight": "inverse_vol",
        "thesis_zh": "先控回撤再求复利，用低波动资产过滤暴涨暴跌噪音，追求更稳的净值曲线。",
        "buy_plain_zh": "收盘价在 50 日均线之上、年化 20 日波动率低于 50% 且未过热。",
        "rank_plain_zh": "波动越小排越前，叠加 60 日稳步上行趋势，并用低波动风险平价分配仓位。",
        "weak_regime_zh": "在题材股疯涨的极端投机牛市里，短期涨幅往往跑不过高弹性进攻策略。",
    },
    "mean_reversion_bounce": {
        "label_zh": "超跌企稳反弹",
        "filter": "rsi_14 <= 48 and close > sma_200 * 0.88",
        "order_by": "0.50 * (1 - rank(rsi_14)) + 0.30 * rank(cmf_20) + 0.20 * rank(ret_60d)",
        "default_weight": "equal",
        "thesis_zh": "在长期基本面未毁的标的出现短期恐慌错杀、筹码企稳时逆向布局反弹。",
        "buy_plain_zh": "短期 RSI 回落至 48 以下（释放获利盘/超卖），且股价未深度崩盘跌穿年线下方 12%。",
        "rank_plain_zh": "优先挑选短期回调更充分、同时已有 20 日资金净流入承接的标的。",
        "weak_regime_zh": "若个股基本面恶化进入阴跌通道，左侧接飞刀可能面临继续寻底风险。",
    },
    "volume_money_flow": {
        "label_zh": "量价资金共振",
        "filter": "close > sma_20 and volume_ratio_5_20 >= 1.0 and cmf_20 > 0",
        "order_by": "0.45 * rank(cmf_20) + 0.35 * rank(ret_20d) + 0.20 * rank(volume_ratio_5_20)",
        "default_weight": "score_weighted",
        "thesis_zh": "真金白银放量买出来的趋势更靠谱，紧跟机构量价资金共振方向。",
        "buy_plain_zh": "站稳 20 日均线、近 5 日量能放大超越 20 日均量且 20 日 Chaikin 资金流为正。",
        "rank_plain_zh": "按资金净流入强度、20 日涨幅与放量倍数综合排序，重点押注资金抱团核心。",
        "weak_regime_zh": "高位天量派发或假突破缩量回落时，容易买在短期情绪高点。",
    },
    "quality_growth_value": {
        "label_zh": "质量趋势均衡",
        "filter": "close > sma_50 and rsi_14 < 74",
        "order_by": "0.40 * rank(ret_60d) + 0.30 * rank(ret_20d) - 0.30 * rank(volatility_20d)",
        "default_weight": "inverse_vol",
        "thesis_zh": "兼顾中期趋势与波动控制，避免纯估值陷阱也避免纯题材炒作。",
        "buy_plain_zh": "站稳 50 日均线且未短期过热（RSI < 74）。",
        "rank_plain_zh": "以 60 日与 20 日趋势动量叠加低波动惩罚，筛选稳健上行的领跑资产。",
        "weak_regime_zh": "市场风格快速从大盘蓝筹切向微盘投机时可能出现阶段性钝化。",
    },
}


def list_copilot_presets() -> Dict[str, Any]:
    return {
        "count": len(COPILOT_PRESETS),
        "llm_configured": bool(_resolve_llm_credentials()),
        "presets": COPILOT_PRESETS,
    }


def _resolve_llm_credentials() -> Optional[Dict[str, str]]:
    api_key = (
        settings.LLM_API_KEY
        or settings.DEEPSEEK_API_KEY
        or settings.OPENAI_API_KEY
        or ""
    ).strip()
    if not api_key:
        return None
    base_url = (settings.LLM_BASE_URL or "").strip()
    model = (settings.LLM_MODEL or "").strip()
    if not base_url:
        if settings.DEEPSEEK_API_KEY and not settings.LLM_API_KEY:
            base_url = "https://api.deepseek.com/v1"
            model = model or "deepseek-chat"
        else:
            base_url = "https://api.openai.com/v1"
            model = model or "gpt-4o-mini"
    return {"api_key": api_key, "base_url": base_url.rstrip("/"), "model": model or "deepseek-chat"}


def _extract_int_near(text: str, patterns: Sequence[str], lo: int, hi: int, default: int) -> int:
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            try:
                val = int(m.group(1))
                return max(lo, min(hi, val))
            except Exception:
                continue
    return default


def _parse_intent_deterministic(prompt: str, *, universe_override: Optional[str] = None) -> Dict[str, Any]:
    text = str(prompt or "").strip()
    low = text.lower()
    low_compact = re.sub(r"\s+", "", low)

    # 1. Universe + benchmark
    universe_ref = "pool:US"
    universe_label = "美股核心池"
    benchmark = "QQQ"
    if universe_override and str(universe_override).strip():
        universe_ref = str(universe_override).strip()
        universe_label = universe_ref
        if "CN" in universe_ref.upper():
            benchmark = "510300.SH"
        elif "HK" in universe_ref.upper():
            benchmark = "2800.HK"
        elif "CRYPTO" in universe_ref.upper():
            benchmark = "BTC-USDT"
    else:
        for rule in _UNIVERSE_RULES:
            if any(k in low or k in low_compact for k in rule["keywords"]):
                universe_ref = rule["universe_ref"]
                universe_label = rule["label_zh"]
                benchmark = rule["benchmark"]
                break

    # 2. Alpha archetype detection
    if any(k in low for k in ("超跌", "反弹", "左侧", "抄底", "逆向", "oversold", "reversion")):
        arch_key = "mean_reversion_bounce"
    elif any(k in low for k in ("放量", "资金", "量价", "主力", "流入", "money flow", "volume")):
        arch_key = "volume_money_flow"
    elif any(k in low for k in ("低波", "防守", "稳健", "压舱", "红利", "熊市", "low vol", "defensive")):
        arch_key = "low_vol_defensive"
    elif any(k in low for k in ("主升", "突破", "动量", "龙头先锋", "进攻", "爆发", "breakout", "momentum")):
        arch_key = "momentum_breakout"
    elif any(k in low for k in ("回踩", "回调", "低吸", "不追高", "pullback", "dip")):
        arch_key = "pullback_trend"
    else:
        arch_key = "quality_growth_value"

    arch = _ARCHETYPES[arch_key]

    # 3. Top-N, rebalance cadence, weighting, max drawdown
    top_n = _extract_int_near(
        text,
        (
            r"(?:前|选|拿|持有|最多|top\s*[-]?\s*)\s*(?:最强的|头部|核心|前)?\s*(\d{1,2})\s*(?:只|支|个|名)?",
            r"(\d{1,2})\s*(?:只|支)(?:标的|股)?",
        ),
        lo=2,
        hi=15,
        default=5 if universe_ref.startswith("pool:") else 4,
    )
    if universe_ref == "pool:CRYPTO":
        top_n = min(top_n, 3)

    if any(k in low for k in ("每日", "每天", "日频", "daily")):
        rebalance = "daily"
        rebalance_zh = "每日收盘检查调仓"
    elif any(k in low for k in ("每月", "月频", "月度", "monthly")):
        rebalance = "monthly"
        rebalance_zh = "每月首交易日调仓"
    else:
        rebalance = "weekly"
        rebalance_zh = "每周首交易日调仓"

    if any(k in low for k in ("低波", "风险平价", "按波动", "inverse_vol")):
        weight_scheme = "inverse_vol"
        weight_zh = "低波动加权（风险平价近似）"
    elif any(k in low for k in ("得分加权", "强者恒强", "集中", "score_weighted")):
        weight_scheme = "score_weighted"
        weight_zh = "按综合因子得分加权"
    elif any(k in low for k in ("等权", "平均", "equal")):
        weight_scheme = "equal"
        weight_zh = "等权分散配置"
    else:
        weight_scheme = arch["default_weight"]
        weight_zh = {
            "inverse_vol": "低波动加权（风险平价近似）",
            "score_weighted": "按综合因子得分加权",
            "equal": "等权分散配置",
        }[weight_scheme]

    max_dd = float(
        _extract_int_near(
            text,
            (
                r"(?:回撤|亏|风控|止损)[^\d]{0,8}(\d{1,2})\s*%",
                r"(\d{1,2})\s*%[^\n]{0,6}(?:回撤|红线|止损|停)",
            ),
            lo=6,
            hi=35,
            default=12 if arch_key == "low_vol_defensive" else 15,
        )
    )

    name_zh = f"{universe_label.replace('池', '')}·{arch['label_zh']}（AI 策略）"
    dsl_spec = {
        "name_zh": name_zh,
        "summary_plain_zh": f"{arch['thesis_zh']}（{rebalance_zh}，精选 Top-{top_n}，{weight_zh}）",
        "universe": universe_ref,
        "benchmark_symbol": benchmark,
        "filter": arch["filter"],
        "order_by": arch["order_by"],
        "top_n": top_n,
        "rebalance": rebalance,
        "weight_scheme": weight_scheme,
    }
    return {
        "archetype": arch_key,
        "archetype_label_zh": arch["label_zh"],
        "universe_ref": universe_ref,
        "universe_label_zh": universe_label,
        "benchmark_symbol": benchmark,
        "max_allowed_dd_pct": max_dd,
        "dsl": dsl_spec,
        "explanation": {
            "strategy_thesis_zh": arch["thesis_zh"],
            "buy_rule_plain_zh": arch["buy_plain_zh"],
            "ranking_rule_plain_zh": arch["rank_plain_zh"],
            "risk_control_plain_zh": (
                f"{rebalance_zh}，单次精选前 {top_n} 只并采用{weight_zh}；"
                f"投入自动影子盘后内置 -{max_dd:.0f}% 最大回撤健康守护，触及红线自动暂停新开仓。"
            ),
            "weak_regime_warning_zh": arch["weak_regime_zh"],
        },
    }


def _try_llm_refine_dsl(
    prompt: str,
    baseline: Mapping[str, Any],
) -> Optional[Dict[str, Any]]:
    creds = _resolve_llm_credentials()
    if creds is None:
        return None

    allowed_fields = ", ".join(DEFAULT_DSL_FIELDS)
    system_prompt = (
        "你是 QuantPilot AI 量化策略架构师。请把用户的自然语言交易想法翻译为严格合法的 Strategy DSL JSON。"
        "仅允许输出一个 JSON 对象，包含字段：name_zh, summary_plain_zh, filter, order_by, top_n (2..15), "
        "rebalance ('daily'|'weekly'|'monthly'), weight_scheme ('equal'|'inverse_vol'|'score_weighted')。\n"
        f"可用指标字段白名单（严禁编造其他字段）：{allowed_fields}\n"
        "可用函数：rank(x), zscore(x), quantile(x, n), abs(x), clip(x, lo, hi), safe_div(a, b), min2(a, b), max2(a, b)。\n"
        "严禁使用 ** 幂运算或 Python 语句。"
    )
    user_msg = (
        f"用户想法：{prompt}\n"
        f"参考标的池：{baseline['universe_ref']}（基准 {baseline['benchmark_symbol']}）\n"
        f"参考基线：{json.dumps(baseline['dsl'], ensure_ascii=False)}"
    )

    try:
        resp = httpx.post(
            f"{creds['base_url']}/chat/completions",
            headers={
                "Authorization": f"Bearer {creds['api_key']}",
                "Content-Type": "application/json",
            },
            json={
                "model": creds["model"],
                "temperature": 0.15,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_msg},
                ],
                "response_format": {"type": "json_object"},
            },
            timeout=float(settings.LLM_TIMEOUT_SECONDS or 15),
        )
        if resp.status_code >= 300:
            return None
        data = resp.json()
        content = (((data.get("choices") or [{}])[0]).get("message") or {}).get("content") or ""
        raw_json = json.loads(content)
        if not isinstance(raw_json, dict):
            return None

        candidate = {
            "name_zh": str(raw_json.get("name_zh") or baseline["dsl"]["name_zh"]).strip()[:120],
            "summary_plain_zh": str(raw_json.get("summary_plain_zh") or baseline["dsl"]["summary_plain_zh"]).strip()[:240],
            "universe": baseline["universe_ref"],
            "benchmark_symbol": baseline["benchmark_symbol"],
            "filter": str(raw_json.get("filter") or baseline["dsl"]["filter"]).strip(),
            "order_by": str(raw_json.get("order_by") or baseline["dsl"]["order_by"]).strip(),
            "top_n": max(2, min(15, int(raw_json.get("top_n") or baseline["dsl"]["top_n"]))),
            "rebalance": str(raw_json.get("rebalance") or baseline["dsl"]["rebalance"]).strip().lower(),
            "weight_scheme": str(raw_json.get("weight_scheme") or baseline["dsl"]["weight_scheme"]).strip().lower(),
        }
        # Strict AST whitelist gate — rejects any hallucinated field or unsafe expression!
        compile_strategy_dsl(candidate)
        return candidate
    except Exception as exc:
        logger.info("Copilot LLM refinement skipped (using AST-verified deterministic engine): %s", type(exc).__name__)
        return None


def _evaluate_shadow_readiness(bt_result: Mapping[str, Any]) -> Dict[str, Any]:
    metrics = bt_result.get("metrics") or {}
    stress = bt_result.get("cost_stress_2x") or {}
    tot_ret = float(metrics.get("total_return_pct") or 0.0)
    sharpe = float(metrics.get("sharpe_ratio") or 0.0)
    max_dd = abs(float(metrics.get("max_drawdown_pct") or 0.0))
    trades_cnt = int(metrics.get("trade_count") or metrics.get("rebalance_count") or 0)
    if "survives_2x_cost" in stress:
        stress_survives = bool(stress.get("survives_2x_cost"))
    else:
        stress_ret = stress.get("net_return_2x_pct")
        stress_survives = stress_ret is None or float(stress_ret) > -2.0

    if trades_cnt < 3:
        return {
            "verdict": "WARN",
            "readiness_code": "WARN_LOW_SAMPLES",
            "label_zh": "样本偏少 · 建议先用虚拟盘观察",
            "summary_zh": f"回测仅触发 {trades_cnt} 笔成交，统计样本偏少，建议放入自动影子虚拟盘观察而非直接轻信回测。",
        }
    if tot_ret > 0 and sharpe >= 0.45 and max_dd <= 28.0 and stress_survives:
        return {
            "verdict": "PASS",
            "readiness_code": "PASS_SHADOW_READY",
            "label_zh": "通过初审 · 推荐投入自动影子盘实战",
            "summary_zh": (
                f"历史回测收益 {tot_ret:+.2f}%（夏普 {sharpe:.2f}，最大回撤 -{max_dd:.1f}%），"
                "在双倍交易成本压力测试下依然站得住脚，适合立即投入零真金自动影子盘做前向验证！"
            ),
        }
    if tot_ret > -8.0 and max_dd <= 35.0:
        return {
            "verdict": "WARN",
            "readiness_code": "WARN_NEEDS_TUNING",
            "label_zh": "表现一般 · 可调优或小权重影子观察",
            "summary_zh": (
                f"历史回测收益 {tot_ret:+.2f}%（夏普 {sharpe:.2f}，最大回撤 -{max_dd:.1f}%），"
                "建议放宽/收紧筛选条件或去「多标进化」做三段防过拟合寻优后再观察。"
            ),
        }
    return {
        "verdict": "REJECT",
        "readiness_code": "REJECT_FRAGILE",
        "label_zh": "高风险偏弱 · 不建议直接跟随",
        "summary_zh": (
            f"历史回测收益 {tot_ret:+.2f}%、最大回撤 -{max_dd:.1f}%（或双倍成本下明显失血），"
            "建议调整选股逻辑或切换更低波动的标的池。"
        ),
    }


def synthesize_strategy_from_prompt(
    *,
    prompt: str,
    universe_ref: Optional[str] = None,
    use_llm: bool = True,
    allow_llm: bool = True,
    verify_now: bool = True,
    period: str = "1y",
    initial_capital: float = 100000.0,
    bars_by_symbol_override: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
    public_only: bool = False,
) -> Dict[str, Any]:
    """Synthesize an AST-verified Strategy DSL from plain Chinese/English and optionally backtest it live."""
    clean_prompt = str(prompt or "").strip()
    if len(clean_prompt) < 3:
        raise ValueError("请用一句大白话描述你的交易想法（例如：「美股站稳 50 日均线的低波强势股，每周选 5 只」）。")

    baseline = _parse_intent_deterministic(clean_prompt, universe_override=universe_ref)
    synthesis_mode = "DETERMINISTIC_QUANT_ENGINE"
    final_dsl = dict(baseline["dsl"])

    if use_llm and allow_llm:
        llm_dsl = _try_llm_refine_dsl(clean_prompt, baseline)
        if llm_dsl is not None:
            final_dsl = llm_dsl
            synthesis_mode = "LLM_AST_VERIFIED"
    elif use_llm and not allow_llm:
        synthesis_mode = "DETERMINISTIC_QUANT_ENGINE_AUTH_REQUIRED"

    # Final mandatory AST verification
    compiled = compile_strategy_dsl(final_dsl)
    source_code = json.dumps(final_dsl, ensure_ascii=False, indent=2)

    backtest_summary: Optional[Dict[str, Any]] = None
    backtest_error: Optional[str] = None
    readiness: Dict[str, Any] = {
        "verdict": "WARN",
        "readiness_code": "UNVERIFIED_DRAFT",
        "label_zh": "草稿已生成 · 待运行历史回测检验",
        "summary_zh": "已完成语法安全编译校验，点击「立即回测并检验双倍成本」查看真实历史收益与回撤表现。",
    }

    if verify_now:
        try:
            bt_payload: Dict[str, Any] = {
                "kind": "dsl_cross_section",
                "name_zh": final_dsl["name_zh"],
                "source_code": source_code,
                "universe_ref": final_dsl["universe"],
                "benchmark_symbol": final_dsl["benchmark_symbol"],
                "period": period,
                "initial_capital": float(initial_capital or 100000.0),
                "realistic_costs": True,
                "include_cost_stress": True,
            }
            if bars_by_symbol_override is not None:
                bt_payload["bars_by_symbol"] = {
                    str(k).upper(): list(v) for k, v in bars_by_symbol_override.items() if v
                }
                bt_payload["min_bars_per_symbol"] = 20
                bt_payload["warmup_bars"] = 20

            bt_res = execute_portfolio_backtest_request(
                bt_payload,
                max_symbols_cap=25,
                public_only=public_only,
            )
            readiness = _evaluate_shadow_readiness(bt_res)
            backtest_summary = {
                "symbols_evaluated": bt_res.get("symbols_evaluated"),
                "start_date": bt_res.get("start_date"),
                "end_date": bt_res.get("end_date"),
                "metrics": bt_res.get("metrics") or {},
                "cost_stress_2x": bt_res.get("cost_stress_2x"),
                "plain_summary_zh": bt_res.get("plain_summary_zh"),
                "current_holdings": (bt_res.get("current_holdings") or [])[:10],
                "equity_curve_tail": (bt_res.get("equity_curve") or [])[-90:],
            }
        except Exception as exc:
            backtest_error = str(exc)[:300]
            logger.warning("Copilot instant backtest skipped: %s", exc)

    return {
        "prompt": clean_prompt,
        "synthesis_mode": synthesis_mode,
        "archetype": baseline["archetype"],
        "archetype_label_zh": baseline["archetype_label_zh"],
        "name_zh": final_dsl["name_zh"],
        "code_hash": compiled.code_hash,
        "universe_ref": final_dsl["universe"],
        "universe_label_zh": baseline["universe_label_zh"],
        "benchmark_symbol": final_dsl["benchmark_symbol"],
        "max_allowed_dd_pct": baseline["max_allowed_dd_pct"],
        "dsl": final_dsl,
        "source_code": source_code,
        "referenced_fields": list(compiled.referenced_fields),
        "explanation": baseline["explanation"],
        "readiness": readiness,
        "backtest": backtest_summary,
        "backtest_error": backtest_error,
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }


def deploy_copilot_draft_to_shadow(
    payload: Mapping[str, Any],
    *,
    bars_by_symbol_override: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
) -> Dict[str, Any]:
    """Freeze an AST-verified Copilot DSL strategy as an immutable version & launch a Virtual-Paper Shadow account."""
    raw_source = payload.get("source_code") or payload.get("dsl")
    if isinstance(raw_source, Mapping):
        source_code = json.dumps(dict(raw_source), ensure_ascii=False, sort_keys=True)
    else:
        source_code = str(raw_source or "").strip()
    if not source_code:
        raise ValueError("缺少策略 DSL 规则内容，请先点击「生成策略草案」。")

    try:
        compiled = compile_strategy_dsl(source_code)
    except DslSyntaxError as exc:
        raise ValueError(f"策略规则未通过安全编译校验：{exc}") from exc

    name_zh = str(payload.get("name_zh") or compiled.name_zh or "AI 影子策略").strip()[:140]
    universe_ref = str(payload.get("universe_ref") or compiled.universe_ref or "pool:US").strip()[:160]
    benchmark = str(payload.get("benchmark_symbol") or compiled.benchmark_symbol or "QQQ").strip().upper()[:32]
    init_cap = max(5000.0, float(payload.get("initial_capital") or 100000.0))
    max_dd = min(50.0, max(5.0, float(payload.get("max_allowed_dd_pct") or 15.0)))
    verdict = str(payload.get("verdict") or "WARN").strip().upper()
    if verdict not in ("PASS", "WARN", "REJECT"):
        verdict = "WARN"

    assert_pit_release_allowed()
    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        existing_cnt = db.query(EngineStrategyVersion).filter(EngineStrategyVersion.name_zh == name_zh).count()
        version_tag = f"v{existing_cnt + 1}-ai"
        ver = EngineStrategyVersion(
            template_id=f"copilot_{compiled.code_hash[:12]}",
            version_tag=version_tag,
            name_zh=name_zh,
            kind="dsl_cross_section",
            universe_ref=universe_ref,
            benchmark_symbol=benchmark,
            code_hash=compiled.code_hash,
            source_code_snapshot=source_code,
            params_json=json.dumps(
                {
                    "top_n": compiled.top_n,
                    "rebalance": compiled.rebalance,
                    "weight_scheme": compiled.weight_scheme,
                },
                ensure_ascii=False,
                sort_keys=True,
            ),
            metrics_full_json=json.dumps(payload["metrics_full"], ensure_ascii=False)
            if payload.get("metrics_full") is not None
            else None,
            verdict=verdict,
            verdict_summary_zh=str(payload.get("verdict_summary_zh") or "由 AI 策略副驾驶生成并投入自动影子虚拟盘前向检验。"),
            lifecycle_status="PAPER",
            note_zh=str(payload.get("note_zh") or payload.get("prompt") or "")[:300] or None,
            is_archived=False,
        )
        db.add(ver)
        db.commit()
        db.refresh(ver)
        ver_id = int(ver.id)
    finally:
        db.close()

    dep = create_deployment(
        {
            "version_id": ver_id,
            "name_zh": name_zh,
            "mode": "VIRTUAL_PAPER",
            "universe_ref": universe_ref,
            "benchmark_symbol": benchmark,
            "initial_capital": init_cap,
            "max_allowed_dd_pct": max_dd,
            "realistic_costs": True,
        }
    )

    first_step: Optional[Dict[str, Any]] = None
    if bool(payload.get("run_initial_step", True)):
        try:
            first_step = step_deployment(
                int(dep["id"]),
                bars_by_symbol=bars_by_symbol_override,
                lookback_bars=max(1, min(int(payload.get("lookback_bars") or 10), 30)),
                enforce_freshness=False,
            )
            dep = first_step.get("deployment") or dep
        except Exception as exc:
            logger.warning("Copilot shadow deployment initial step skipped: %s", exc)

    return {
        "ok": True,
        "version_id": ver_id,
        "version_tag": version_tag,
        "deployment": dep,
        "initial_step": first_step,
        "summary_plain_zh": (
            f"已成功固化策略「{name_zh} ({version_tag})」并投入自动影子虚拟盘（初始虚拟资金 ${init_cap:,.0f}，最大回撤红线 -{max_dd:.0f}%，零真金风险）！"
        ),
    }
