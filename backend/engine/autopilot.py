"""Autonomous Shadow / Virtual-Paper Autopilot Engine (V5.5).

Makes QuantPilot AI default out-of-the-box to **zero-real-money Autonomous Shadow Testing**
(`VIRTUAL_PAPER`), with live real-money broker execution strictly locked/off by default:

1. Idempotently seeds a curated, orthogonal 3-strategy **Shadow Alpha Fleet** into
   `EngineStrategyVersion` + `EngineDeployment` (local DB only, <20ms, zero network I/O on boot).
2. Runs full closed-bar causal推演 (`step_deployment`) across all active virtual-paper deployments,
   queueing & filling realistic `NEXT_OPEN` virtual orders under four-market rules, updating the
   Strategy Health Guardian, and backfilling 1D/5D/20D posterior win rates.
3. Dispatches plain-Chinese **Trade Opportunity Alert Emails** via **Resend API-Key first**
   whenever new `ENTRY` / `INCREASE` / `REDUCE` / `EXIT` / `RISK_STOP` opportunities appear.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

import database
from data_gateway.pit_release_gate import assert_pit_release_allowed
from engine.builtin_portfolio_adapters import compile_builtin_portfolio_spec
from engine.deployments.deployment_runner import (
    build_public_deployment_query,
    list_formal_signals_ledger,
    serialize_deployment,
    serialize_formal_signal,
    step_deployment,
)
from engine.dsl_compiler import compile_strategy_dsl
from engine.opportunity_mailer import dispatch_opportunity_alert_emails, send_test_opportunity_email
from engine.risk_overlay import default_risk_overlay_for_market
from models.engine_models import (
    EngineDeployment,
    EngineFormalSignal,
    EngineStrategyVersion,
    EngineVirtualOrder,
    EngineVirtualValuation,
    STRATEGY_VISIBILITY_PUBLIC,
)
from sentinel.email_providers import email_config_public, resolve_alert_recipients

logger = logging.getLogger(__name__)

_BENCHMARK_MANIFEST_PATH = Path(__file__).resolve().with_name("shadow_fleet_benchmarks.json")


def load_shadow_fleet_benchmarks() -> Dict[str, Any]:
    """Load pre-computed real-data empirical IS/OOS/Holdout/plateau benchmarks (zero boot network I/O)."""
    try:
        if _BENCHMARK_MANIFEST_PATH.is_file():
            raw = json.loads(_BENCHMARK_MANIFEST_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                return raw
    except Exception as exc:
        logger.debug("Could not read shadow_fleet_benchmarks.json: %s", exc)
    return {"strategies": {}, "correlation_matrix": {}, "high_correlation_pairs": []}


DEFAULT_SHADOW_FLEET: List[Dict[str, Any]] = [
    # ------------------------------------------------------------------
    # US Equities — 6 Orthogonal Strategy Families (5-Pillar Modern Quant)
    # ------------------------------------------------------------------
    {
        "template_id": "autopilot_us_core_trend_v1",
        "version_tag": "v2.1-five-pillars",
        "kind": "dsl_cross_section",
        "market_group": "US",
        "strategy_family": "trend_low_vol",
        "strategy_family_zh": "机构吸收与路径效率主力",
        "name_zh": "美股机构买盘吸收与高效趋势（五维主力）",
        "summary_plain_zh": "放弃预测短线涨跌，专注捕捉路径效率清晰（Kaufman ER）、买盘持续吸收筹码且冲击成本收敛的高质量趋势龙头；机会不足时保留空位停泊超短美债 SGOV，叠加保本棘轮与宽幅移动止盈获取右尾不对称收益。",
        "universe_ref": "pool:US",
        "benchmark_symbol": "QQQ",
        "initial_capital": 100000.0,
        "max_allowed_dd_pct": 16.0,
        "five_pillars": {
            "price_formation_zh": "追踪 20 日收盘位置×相对放量的买盘筹码吸收强度（orderflow_absorption_20d）与机构 VWAP 成本支撑",
            "liquidity_change_zh": "要求边际冲击成本改善（liquidity_improvement_20d > -0.50），剔除缩量虚涨与流动性脆弱标的",
            "market_regime_zh": "考夫曼路径效率比（efficiency_ratio_20d >= 0.20）过滤无序拉锯震荡 + QQQ 弱势保护伞自动切 SGOV",
            "opportunity_quality_zh": "五维综合机会质量分（setup_quality_score >= 42）把关，宁缺毋滥，单票上限 35%，余钱停泊短债",
            "payoff_asymmetry_zh": "优选上行/下行波动偏度比占优标的 + 浮盈 11% 启动保本棘轮截断左尾 + 2.4×ATR 移动止盈放飞右尾",
        },
        "risk_overlay": {
            **default_risk_overlay_for_market(
                "US",
                cash_parking_symbol="SGOV",
                regime_cash_shield=True,
                daily_atr_stop_enabled=True,
                target_vol_pct=0.22,
            ).to_dict(),
            "regime_bear_scale": 0.25,
        },
        "dsl": {
            "name_zh": "美股机构买盘吸收与高效趋势（五维主力）",
            "summary_plain_zh": "路径效率过滤 + 机构买盘吸收 + 边际流动性改善 + 上下行波动偏度优选（Top 5 + SGOV）",
            "universe": "pool:US",
            "benchmark_symbol": "QQQ",
            "filter": "close > sma_50 and efficiency_ratio_20d >= 0.20 and liquidity_improvement_20d > -0.50 and setup_quality_score >= 42 and rsi_14 < 78",
            "order_by": "0.30 * rank(orderflow_absorption_20d) + 0.30 * rank(efficiency_ratio_20d) + 0.25 * rank(upside_downside_vol_ratio) - 0.15 * rank(volatility_20d)",
            "top_n": 5,
            "rebalance": "weekly",
            "weight_scheme": "inverse_vol",
            "cash_parking_symbol": "SGOV",
            "target_vol_pct": 0.22,
            "risk_overlay": {
                **default_risk_overlay_for_market(
                    "US",
                    cash_parking_symbol="SGOV",
                    regime_cash_shield=True,
                    daily_atr_stop_enabled=True,
                    target_vol_pct=0.22,
                ).to_dict(),
                "regime_bear_scale": 0.25,
            },
        },
        "verdict_summary_zh": "五维趋势主力：路径效率识别趋势态 + 买盘吸收与边际流动性验证成色 + 保本棘轮截断左尾。",
    },
    {
        "template_id": "autopilot_us_vol_squeeze_v1",
        "version_tag": "v2.1-five-pillars",
        "kind": "dsl_cross_section",
        "market_group": "US",
        "strategy_family": "vol_squeeze_breakout",
        "strategy_family_zh": "波动压缩凸性突破",
        "name_zh": "美股波动压缩与流动性扩张凸性突破",
        "summary_plain_zh": "研究波动率收敛蓄势后的供需失衡释放机制：在短长周期波动压缩、站上 20 日机构 VWAP 且流动性加深时顺势切入，以紧凑初始止损博取波动率扩张期的右尾正偏度爆发。",
        "universe_ref": "pool:US_BROAD",
        "benchmark_symbol": "QQQ",
        "initial_capital": 100000.0,
        "max_allowed_dd_pct": 18.0,
        "five_pillars": {
            "price_formation_zh": "布林带宽压缩蓄势后向布林上沿放量释放（bb_pct_b >= 0.65 & 站稳 VWAP），捕捉筹码锁定后的供需失衡点",
            "liquidity_change_zh": "边际冲击成本稳定与短周期成交量放大（volume_ratio_5_20 >= 0.95）共振，拒绝无量假突破",
            "market_regime_zh": "ADX >= 18 趋势启动状态确认 + QQQ 宏观保护伞",
            "opportunity_quality_zh": "优先选择前期带宽最紧（-rank(bb_width)）的高压缩蓄势形态，低质量杂波期自动留空停泊 SGOV",
            "payoff_asymmetry_zh": "窄幅蓄势带提供天然近端止损（-8% / 2.2×ATR）+ 浮盈 12% 启动宽幅移动止盈吃足波动扩张右尾",
        },
        "risk_overlay": {
            **default_risk_overlay_for_market(
                "US",
                cash_parking_symbol="SGOV",
                regime_cash_shield=True,
                daily_atr_stop_enabled=True,
                target_vol_pct=0.22,
            ).to_dict(),
            "regime_bear_scale": 0.25,
            "atr_stop_mult": 2.2,
            "trailing_activate_pct": 0.12,
        },
        "dsl": {
            "name_zh": "美股波动压缩与流动性扩张凸性突破",
            "summary_plain_zh": "带宽收窄蓄势 + 放量释放突破 + 边际流动性稳定（Top 4 + SGOV）",
            "universe": "pool:US_BROAD",
            "benchmark_symbol": "QQQ",
            "filter": "close > sma_20 and dist_vwap_20 > 0 and adx_14 >= 18 and bb_pct_b >= 0.65 and volume_ratio_5_20 >= 0.95 and liquidity_improvement_20d > -0.60 and rsi_14 < 80",
            "order_by": "0.40 * rank(ret_10d) + 0.25 * rank(adx_14) - 0.25 * rank(bb_width) + 0.10 * rank(upside_downside_vol_ratio)",
            "top_n": 4,
            "rebalance": "weekly",
            "weight_scheme": "inverse_vol",
            "cash_parking_symbol": "SGOV",
            "target_vol_pct": 0.22,
            "risk_overlay": {
                **default_risk_overlay_for_market(
                    "US",
                    cash_parking_symbol="SGOV",
                    regime_cash_shield=True,
                    daily_atr_stop_enabled=True,
                    target_vol_pct=0.22,
                ).to_dict(),
                "regime_bear_scale": 0.25,
                "atr_stop_mult": 2.2,
                "trailing_activate_pct": 0.12,
            },
        },
        "verdict_summary_zh": "凸性突破家族：以低波收敛带的窄止损换取波动扩张期的右尾爆发（典型高盈亏比结构）。",
    },
    {
        "template_id": "autopilot_us_pullback_reversion_v1",
        "version_tag": "v2.1-five-pillars",
        "kind": "dsl_cross_section",
        "market_group": "US",
        "strategy_family": "pullback_mean_reversion",
        "strategy_family_zh": "流动性承接回踩回归",
        "name_zh": "美股跨行业长牛缩量回踩与资金承接",
        "summary_plain_zh": "在跨行业蓝筹池中识别长期上升通道（站稳 200 日均线）内的短期情绪错杀：仅在抛压衰竭、边际流动性未恶化且资金流企稳时低吸，以近端支撑止损博取均值修复。",
        "universe_ref": "pool:US_BROAD",
        "benchmark_symbol": "SPY",
        "initial_capital": 100000.0,
        "max_allowed_dd_pct": 15.0,
        "five_pillars": {
            "price_formation_zh": "捕捉长期机构底仓（>SMA200）未松动前提下的短线散户恐慌回吐与逢低承接（CMF 企稳）",
            "liquidity_change_zh": "要求回调过程未伴随冲击成本失控恶化（liquidity_improvement_20d > -0.65），排除基本面崩塌式出逃",
            "market_regime_zh": "跨行业多头结构过滤 + SPY 宏观保护伞，在大盘系统性去杠杆期自动退守 SGOV",
            "opportunity_quality_zh": "严卡超卖深度与流动性承接共振，无符合回踩形态标的时绝不勉强满仓",
            "payoff_asymmetry_zh": "紧贴均线/下轨低吸（1.8×ATR / -7% 近端止损 + 8% 保本棘轮），与动量突破形成天然低相关对冲",
        },
        "risk_overlay": {
            **default_risk_overlay_for_market(
                "US",
                cash_parking_symbol="SGOV",
                regime_cash_shield=True,
                daily_atr_stop_enabled=True,
                target_vol_pct=0.18,
            ).to_dict(),
            "regime_bear_scale": 0.25,
            "atr_stop_mult": 1.8,
            "max_stop_loss_pct": 0.07,
            "breakeven_activate_pct": 0.08,
        },
        "dsl": {
            "name_zh": "美股跨行业长牛缩量回踩与资金承接",
            "summary_plain_zh": "跨行业长期多头回调抛压衰竭 + 边际流动性稳定 + CMF 资金承接（Top 5 + SGOV）",
            "universe": "pool:US_BROAD",
            "benchmark_symbol": "SPY",
            "filter": "close > sma_200 and rsi_14 < 48 and bb_pct_b < 0.45 and liquidity_improvement_20d > -0.65 and cmf_20 > -0.10",
            "order_by": "-0.40 * rank(rsi_14) - 0.25 * rank(ret_5d) + 0.20 * rank(cmf_20) + 0.15 * rank(liquidity_improvement_20d)",
            "top_n": 5,
            "rebalance": "weekly",
            "weight_scheme": "inverse_vol",
            "cash_parking_symbol": "SGOV",
            "target_vol_pct": 0.18,
            "risk_overlay": {
                **default_risk_overlay_for_market(
                    "US",
                    cash_parking_symbol="SGOV",
                    regime_cash_shield=True,
                    daily_atr_stop_enabled=True,
                    target_vol_pct=0.18,
                ).to_dict(),
                "regime_bear_scale": 0.25,
                "atr_stop_mult": 1.8,
                "max_stop_loss_pct": 0.07,
                "breakeven_activate_pct": 0.08,
            },
        },
        "verdict_summary_zh": "缩量承接均值回归：靠价格错杀后的供需再平衡获利，与趋势策略高度互补。",
    },
    {
        "template_id": "autopilot_us_etf_dual_mom_v1",
        "version_tag": "v2.1-five-pillars",
        "kind": "builtin_portfolio",
        "market_group": "US",
        "strategy_family": "etf_dual_momentum",
        "strategy_family_zh": "宏观状态与跨资产轮动",
        "name_zh": "美股跨资产市场状态与股债金双动量",
        "summary_plain_zh": "以宏观市场状态为核心锚点：当风险资产处于正期望趋势态时持有最强宽基/行业 ETF；一旦权益端绝对动量转负，立即切换至黄金 GLD、长债 TLT 或超短美债 SGOV 规避系统性熊市。",
        "universe_ref": "pool:US_ETF",
        "benchmark_symbol": "SPY",
        "initial_capital": 100000.0,
        "max_allowed_dd_pct": 12.0,
        "five_pillars": {
            "price_formation_zh": "机构大类资产再平衡驱动的中期跨资产资金迁徙（权益 vs 黄金 vs 国债）",
            "liquidity_change_zh": "全池限定高流动性核心指数/商品/国债 ETF，冲击成本极低、容量充裕",
            "market_regime_zh": "相对动量（优选最强进攻端）+ 绝对动量（识别风险资产整体牛熊状态）双层状态机",
            "opportunity_quality_zh": "权益端无正动量标的时主动放弃进攻，切换避险资产吃票息/避险溢价",
            "payoff_asymmetry_zh": "月频低换手截断熊市深幅左尾回撤 + 16% 目标波动率控仓稳健复利",
        },
        "risk_overlay": default_risk_overlay_for_market(
            "US_ETF", regime_cash_shield=False, daily_atr_stop_enabled=True, target_vol_pct=0.16
        ).to_dict(),
        "builtin_spec": {
            "adapter_id": "etf_dual_momentum_rotation",
            "name_zh": "美股跨资产市场状态与股债金双动量",
            "summary_plain_zh": "美股宽基/行业 ETF 进攻 + GLD/TLT/SGOV 市场状态自动防御切换（Top 3）",
            "universe": "pool:US_ETF",
            "benchmark_symbol": "SPY",
            "top_n": 3,
            "rebalance": "monthly",
            "weight_scheme": "inverse_vol",
            "params": {},
            "risk_overlay": default_risk_overlay_for_market(
                "US_ETF", regime_cash_shield=False, daily_atr_stop_enabled=True, target_vol_pct=0.16
            ).to_dict(),
        },
        "verdict_summary_zh": "宏观市场状态压舱石：不猜顶底，按股债金资金迁徙状态自动攻防转换。",
    },
    {
        "template_id": "autopilot_us_pead_drift_v1",
        "version_tag": "v2.1-five-pillars",
        "kind": "builtin_portfolio",
        "market_group": "US",
        "strategy_family": "pead_catalyst_drift",
        "strategy_family_zh": "信息定价与催化漂移",
        "name_zh": "美股催化定价不足与放量吸收漂移（PEAD）",
        "summary_plain_zh": "直接利用经典价格形成机制（重大财报/催化后市场对新基本面信息渐进式重估）：仅参与向上跳空、放量且收在日内高位的真吸收突破，持有 10 日窗口，无高分催化时资金停泊 SGOV。",
        "universe_ref": "pool:US_BROAD",
        "benchmark_symbol": "SPY",
        "initial_capital": 100000.0,
        "max_allowed_dd_pct": 16.0,
        "five_pillars": {
            "price_formation_zh": "财报/重大事件后的信息反应不足与机构分批建仓引发的持续定价漂移（Post-Catalyst Drift）",
            "liquidity_change_zh": "要求跳空当日成交量 ≥ 20 日均量 1.35 倍且收盘位于日内振幅上沿（≥58%），确认主动买盘真实承接",
            "market_regime_zh": "个股站稳 20 日均线 + SPY 弱势保护伞双重护航，逆风市况自动缩减单笔暴露",
            "opportunity_quality_zh": "纯事件机会驱动：无合格跳空催化标的时保持空仓停泊 SGOV，资金使用效率极高",
            "payoff_asymmetry_zh": "缺口支撑破位即快刀止损 + 浮盈 10% 保本棘轮 + 10 日时间止盈锁定事件重估右尾",
        },
        "risk_overlay": {
            **default_risk_overlay_for_market(
                "US",
                cash_parking_symbol="SGOV",
                regime_cash_shield=True,
                daily_atr_stop_enabled=True,
                target_vol_pct=0.20,
            ).to_dict(),
            "regime_bear_scale": 0.25,
            "breakeven_activate_pct": 0.10,
        },
        "builtin_spec": {
            "adapter_id": "pead_catalyst_drift",
            "name_zh": "美股催化定价不足与放量吸收漂移（PEAD）",
            "summary_plain_zh": "严格因果跳空放量真吸收 + 10 日机构重估漂移（Top 4 + 20%控波 + SGOV 停泊）",
            "universe": "pool:US_BROAD",
            "benchmark_symbol": "SPY",
            "top_n": 4,
            "rebalance": "daily",
            "weight_scheme": "equal",
            "params": {"gap_pct": 0.015, "vol_mult": 1.35, "hold_bars": 10},
            "risk_overlay": {
                **default_risk_overlay_for_market(
                    "US",
                    cash_parking_symbol="SGOV",
                    regime_cash_shield=True,
                    daily_atr_stop_enabled=True,
                    target_vol_pct=0.20,
                ).to_dict(),
                "regime_bear_scale": 0.25,
                "breakeven_activate_pct": 0.10,
            },
        },
        "verdict_summary_zh": "价格形成机制代表策略：赚取信息渐进重估与机构建仓漂移的高确定性窗口。",
    },
    {
        "template_id": "autopilot_us_chanlun_resonance_v1",
        "version_tag": "v2.1-five-pillars",
        "kind": "builtin_portfolio",
        "market_group": "US",
        "strategy_family": "chanlun_resonance",
        "strategy_family_zh": "中枢供需结构共振",
        "name_zh": "美股多周期中枢筹码沉淀与结构共振",
        "summary_plain_zh": "从多空筹码交换与中枢平衡打破机制出发：在跨行业蓝筹池高周期多头状态下，严格等待闭合 K 线确认的二买（回踩抬高底分型）或三买（脱离中枢上沿）结构信号，破结构低点即离场。",
        "universe_ref": "pool:US_BROAD",
        "benchmark_symbol": "SPY",
        "initial_capital": 100000.0,
        "max_allowed_dd_pct": 16.0,
        "five_pillars": {
            "price_formation_zh": "中枢区间充分换手后的供需平衡打破（三买）与回抽确认买盘支撑抬升（二买）",
            "liquidity_change_zh": "跨行业高流动性龙头池逆波动配权，规避低流动性小票毛刺假分型",
            "market_regime_zh": "高周期 50 日均线多头 + ADX >= 18 趋势强度共振，拒绝下跌中继弱反弹",
            "opportunity_quality_zh": "严格因果分型（仅用已闭合 K 线、零重绘）+ 最小笔跨度过滤低级别噪音",
            "payoff_asymmetry_zh": "以前底分型结构位与 2.2×ATR 作刚性防守，以中枢脱离后的趋势延伸获取高盈亏比",
        },
        "risk_overlay": {
            **default_risk_overlay_for_market(
                "US",
                cash_parking_symbol="SGOV",
                regime_cash_shield=True,
                daily_atr_stop_enabled=True,
                target_vol_pct=0.20,
            ).to_dict(),
            "regime_bear_scale": 0.25,
            "atr_stop_mult": 2.2,
            "max_stop_loss_pct": 0.08,
            "breakeven_activate_pct": 0.10,
        },
        "builtin_spec": {
            "adapter_id": "chanlun_multitimeframe_resonance",
            "name_zh": "美股多周期中枢筹码沉淀与结构共振",
            "summary_plain_zh": "因果缠论二买/三买供需结构突破 + 高周期趋势状态共振（跨行业 Top 4 + SGOV）",
            "universe": "pool:US_BROAD",
            "benchmark_symbol": "SPY",
            "top_n": 4,
            "rebalance": "weekly",
            "weight_scheme": "inverse_vol",
            "params": {"min_bi_bars": 5, "min_adx": 18.0, "max_hold_bars": 25},
            "risk_overlay": {
                **default_risk_overlay_for_market(
                    "US",
                    cash_parking_symbol="SGOV",
                    regime_cash_shield=True,
                    daily_atr_stop_enabled=True,
                    target_vol_pct=0.20,
                ).to_dict(),
                "regime_bear_scale": 0.25,
                "atr_stop_mult": 2.2,
                "max_stop_loss_pct": 0.08,
                "breakeven_activate_pct": 0.10,
            },
        },
        "verdict_summary_zh": "供需结构正交家族：不靠滞后均线交叉，靠中枢换手结构突破与严格结构止损取胜。",
    },
    # ------------------------------------------------------------------
    # Crypto Spot 7x24 — 2 Orthogonal Strategy Families (10 Liquid Majors)
    # ------------------------------------------------------------------
    {
        "template_id": "autopilot_crypto_trend_7x24_v1",
        "version_tag": "v2.1-five-pillars",
        "kind": "dsl_cross_section",
        "market_group": "CRYPTO",
        "strategy_family": "crypto_trend_vol_target",
        "strategy_family_zh": "加密路径效率与右尾凸性",
        "name_zh": "主流加密现货路径效率与右尾凸性趋势（7×24）",
        "summary_plain_zh": "针对加密市场高偏度、强状态分化特征：在 10 大主流现货中仅参与路径效率达标、边际流动性充沛且上行波动占优的币种，叠加 45% 目标波动率控仓与 BTC 弱势保护伞截断熊市回撤。",
        "universe_ref": "pool:CRYPTO",
        "benchmark_symbol": "BTC-USDT",
        "initial_capital": 100000.0,
        "max_allowed_dd_pct": 22.0,
        "five_pillars": {
            "price_formation_zh": "7×24 全球增量资金入场驱动的持续单边定价与主升动量扩散",
            "liquidity_change_zh": "监控 Amihud 边际流动性改善度（> -0.75），避开深度枯竭插针币种",
            "market_regime_zh": "BTC 牛熊状态保护伞 + 20 日均线多头过滤加密深熊磨损期",
            "opportunity_quality_zh": "优选上行波动偏度占优的高流动性主流现货，弱势期自动退守 USDT",
            "payoff_asymmetry_zh": "0× 纯现货无杠杆清算 + 45% 目标波动控仓 + 宽幅 2.5×ATR 吊灯止盈完整捕捉加密大级别右尾",
        },
        "risk_overlay": default_risk_overlay_for_market(
            "CRYPTO", regime_cash_shield=True, daily_atr_stop_enabled=True, target_vol_pct=0.45
        ).to_dict(),
        "dsl": {
            "name_zh": "主流加密现货路径效率与右尾凸性趋势（7×24）",
            "summary_plain_zh": "10 大主流现货右侧趋势 + 边际流动性过滤 + 右尾偏度优选 + 45% 控波（Top 3）",
            "universe": "pool:CRYPTO",
            "benchmark_symbol": "BTC-USDT",
            "filter": "close > sma_20 and liquidity_improvement_20d > -0.75 and rsi_14 < 80",
            "order_by": "0.50 * rank(ret_20d) + 0.25 * rank(ret_60d) + 0.10 * rank(upside_downside_vol_ratio) - 0.15 * rank(volatility_20d)",
            "top_n": 3,
            "rebalance": "weekly",
            "weight_scheme": "inverse_vol",
            "target_vol_pct": 0.45,
            "risk_overlay": default_risk_overlay_for_market(
                "CRYPTO", regime_cash_shield=True, daily_atr_stop_enabled=True, target_vol_pct=0.45
            ).to_dict(),
        },
        "verdict_summary_zh": "加密右尾凸性主力：45% 波动控仓截断深熊左尾，保留牛市主升段完整右尾弹性。",
    },
    {
        "template_id": "autopilot_crypto_liquidity_flow_v1",
        "version_tag": "v2.1-five-pillars",
        "kind": "builtin_portfolio",
        "market_group": "CRYPTO",
        "strategy_family": "crypto_liquidity_flow",
        "strategy_family_zh": "加密订单流吸收与流动性护盾",
        "name_zh": "加密现货订单流吸收与冲击成本护盾（0× 现货）",
        "summary_plain_zh": "直接建模加密市场微观流动性变化与主动买盘吸收（CLV×相对量能 Z-Score）：仅在主动买盘显著吸收抛压且 Amihud 冲击成本平稳时顺势持仓，一旦流动性恶化立即清仓防守。",
        "universe_ref": "pool:CRYPTO",
        "benchmark_symbol": "BTC-USDT",
        "initial_capital": 100000.0,
        "max_allowed_dd_pct": 22.0,
        "five_pillars": {
            "price_formation_zh": "收盘相对振幅位置（CLV）乘以相对成交量 Z-Score，识别大资金挂单吸收与主动扫盘",
            "liquidity_change_zh": "内嵌 Amihud 非流动性冲击 Z-Score 硬护盾（illiq_z >= 2.2 立即熔断清仓防闪崩）",
            "market_regime_zh": "双周期均线守护 + BTC 大盘风险状态缩放",
            "opportunity_quality_zh": "周频低换手抑制双倍滑点损耗，仅在 flow_z >= 0.55 高置信吸收区出手",
            "payoff_asymmetry_zh": "0× 现货杜绝杠杆清算 + 45% 目标波动控仓 + -14% 防插针止损与 16% 保本棘轮",
        },
        "risk_overlay": default_risk_overlay_for_market(
            "CRYPTO", regime_cash_shield=True, daily_atr_stop_enabled=True, target_vol_pct=0.45
        ).to_dict(),
        "builtin_spec": {
            "adapter_id": "crypto_liquidity_orderflow",
            "name_zh": "加密现货订单流吸收与冲击成本护盾（0× 现货）",
            "summary_plain_zh": "10 大加密现货 CLV 订单流吸收 Z-Score + Amihud 冲击成本护盾（周频 Top 3）",
            "universe": "pool:CRYPTO",
            "benchmark_symbol": "BTC-USDT",
            "top_n": 3,
            "rebalance": "weekly",
            "weight_scheme": "inverse_vol",
            "params": {"flow_window": 16, "entry_z": 0.55, "exit_z": -0.30},
            "risk_overlay": default_risk_overlay_for_market(
                "CRYPTO", regime_cash_shield=True, daily_atr_stop_enabled=True, target_vol_pct=0.45
            ).to_dict(),
        },
        "verdict_summary_zh": "加密微观流动性正交家族：专注主动吸收流与冲击成本突变防护。",
    },
    # ------------------------------------------------------------------
    # HK & CN Baselines — Upgraded with 5-Pillar Liquidity & State Gates
    # ------------------------------------------------------------------
    {
        "template_id": "autopilot_hk_tech_core_v1",
        "version_tag": "v2.1-five-pillars",
        "kind": "dsl_cross_section",
        "market_group": "HK",
        "strategy_family": "hk_tech_trend",
        "strategy_family_zh": "港股流动性与趋势基线",
        "name_zh": "港股核心龙头流动性改善与趋势双核",
        "summary_plain_zh": "港股高度受离岸流动性驱动：在恒指核心龙头中要求边际流动性改善、路径效率达标且买盘吸收转正时才参与波段，大盘弱势期严格控仓（真实计入港股整手与双边印花税）。",
        "universe_ref": "pool:HK",
        "benchmark_symbol": "2800.HK",
        "initial_capital": 585000.0,
        "max_allowed_dd_pct": 15.0,
        "five_pillars": {
            "price_formation_zh": "离岸外资与南向资金合力推动的买盘吸收（orderflow_absorption_20d）",
            "liquidity_change_zh": "港股易现流动性折价陷阱，强制要求 liquidity_improvement_20d > -0.55",
            "market_regime_zh": "2800.HK 盈富基金牛熊保护伞 + 路径效率过滤港股阴跌震荡",
            "opportunity_quality_zh": "高印花税环境下严卡 setup_quality_score >= 42，低质量期宁可持现",
            "payoff_asymmetry_zh": "2.0×ATR / -8% 刚性止损 + 浮盈 11% 保本棘轮防港股冲高回落",
        },
        "risk_overlay": default_risk_overlay_for_market("HK", target_vol_pct=0.22).to_dict(),
        "dsl": {
            "name_zh": "港股核心龙头流动性改善与趋势双核",
            "summary_plain_zh": "港股龙头边际流动性改善 + 买盘吸收 + 路径效率优选（Top 3）",
            "universe": "pool:HK",
            "benchmark_symbol": "2800.HK",
            "filter": "close > sma_20 and efficiency_ratio_20d >= 0.18 and liquidity_improvement_20d > -0.55 and setup_quality_score >= 42 and rsi_14 < 75",
            "order_by": "0.35 * rank(orderflow_absorption_20d) + 0.30 * rank(liquidity_improvement_20d) + 0.20 * rank(upside_downside_vol_ratio) - 0.15 * rank(volatility_20d)",
            "top_n": 3,
            "rebalance": "weekly",
            "weight_scheme": "inverse_vol",
            "target_vol_pct": 0.22,
            "risk_overlay": default_risk_overlay_for_market("HK", target_vol_pct=0.22).to_dict(),
        },
        "verdict_summary_zh": "港股流动性驱动基线（HK$585k）：真实港股整手与印花税计费 + 离岸流动性枯竭过滤。",
    },
    {
        "template_id": "autopilot_cn_bluechip_shield_v1",
        "version_tag": "v2.1-five-pillars",
        "kind": "dsl_cross_section",
        "market_group": "CN",
        "strategy_family": "cn_bluechip_shield",
        "strategy_family_zh": "A股结构承接稳健基线",
        "name_zh": "A 股核心蓝筹资金吸收与稳健趋势",
        "summary_plain_zh": "精选沪深高流动性龙头与宽基 ETF（严格遵循 T+1 与 100 股整手规则），结合资金吸收强度、边际流动性改善与 510300.SH 市场状态保护伞，震荡弱市握现防守、主升期稳步跟随。",
        "universe_ref": "pool:CN",
        "benchmark_symbol": "510300.SH",
        "initial_capital": 540000.0,
        "max_allowed_dd_pct": 12.0,
        "five_pillars": {
            "price_formation_zh": "机构底仓稳固前提下的量价买盘吸收与 20 日均线成本支撑",
            "liquidity_change_zh": "过滤缩量阴跌与冲击成本放大标的（liquidity_improvement_20d > -0.55）",
            "market_regime_zh": "沪深 300（510300.SH）市场状态保护伞 + 20% 目标波动控仓",
            "opportunity_quality_zh": "T+1 隔夜风险约束下严选 setup_quality_score >= 42 的高质量形态",
            "payoff_asymmetry_zh": "严守 -8% / 2.0×ATR 隔夜次日止损 + 浮盈 11% 保本棘轮稳固波段胜果",
        },
        "risk_overlay": default_risk_overlay_for_market("CN", target_vol_pct=0.20).to_dict(),
        "dsl": {
            "name_zh": "A 股核心蓝筹资金吸收与稳健趋势",
            "summary_plain_zh": "沪深龙头买盘吸收 + 边际流动性健康 + 低波风险平价周频精选（Top 3）",
            "universe": "pool:CN",
            "benchmark_symbol": "510300.SH",
            "filter": "close > sma_20 and efficiency_ratio_20d >= 0.16 and liquidity_improvement_20d > -0.55 and setup_quality_score >= 42 and rsi_14 < 74",
            "order_by": "0.35 * rank(orderflow_absorption_20d) + 0.30 * rank(efficiency_ratio_20d) + 0.20 * rank(upside_downside_vol_ratio) - 0.15 * rank(volatility_20d)",
            "top_n": 3,
            "rebalance": "weekly",
            "weight_scheme": "inverse_vol",
            "target_vol_pct": 0.20,
            "risk_overlay": default_risk_overlay_for_market("CN", target_vol_pct=0.20).to_dict(),
        },
        "verdict_summary_zh": "A 股五维稳健基线（¥540k）：严格 A 股 T+1 / 涨跌停规则 + 资金吸收与状态控仓。",
    },
]


def _spec_source_and_params(spec: Mapping[str, Any]) -> tuple[str, str, str, Dict[str, Any]]:
    """Return `(kind, source_json, code_hash, params_dict)` for any DEFAULT_SHADOW_FLEET entry."""
    kind = str(spec.get("kind") or "dsl_cross_section").strip().lower()
    overlay = dict(spec.get("risk_overlay") or {})
    if kind == "builtin_portfolio":
        src_obj = dict(spec["builtin_spec"])
        src_json = json.dumps(src_obj, ensure_ascii=False, sort_keys=True)
        compiled = compile_builtin_portfolio_spec(src_json)
        params = {
            **compiled.params,
            "top_n": compiled.top_n,
            "rebalance": compiled.rebalance,
            "weight_scheme": compiled.weight_scheme,
            "risk_overlay": overlay,
            "market_group": spec.get("market_group") or "US",
            "strategy_family": spec.get("strategy_family") or "",
        }
        return kind, src_json, compiled.code_hash, params

    src_obj = dict(spec["dsl"])
    src_json = json.dumps(src_obj, ensure_ascii=False, sort_keys=True)
    compiled_dsl = compile_strategy_dsl(src_json)
    params = {
        "top_n": compiled_dsl.top_n,
        "rebalance": compiled_dsl.rebalance,
        "weight_scheme": compiled_dsl.weight_scheme,
        "risk_overlay": overlay,
        "market_group": spec.get("market_group") or "US",
        "strategy_family": spec.get("strategy_family") or "",
    }
    return "dsl_cross_section", src_json, compiled_dsl.code_hash, params


def list_orthogonal_strategy_templates() -> Dict[str, Any]:
    """Return all 10 orthogonal strategy templates enriched with authentic empirical benchmarks."""
    manifest = load_shadow_fleet_benchmarks()
    bench_map = manifest.get("strategies") or {}
    items: List[Dict[str, Any]] = []
    for spec in DEFAULT_SHADOW_FLEET:
        tpl_id = spec["template_id"]
        kind, src_json, code_hash, params = _spec_source_and_params(spec)
        bm = bench_map.get(tpl_id) or {}
        honest_verdict = str(bm.get("verdict") or "WARN").upper()
        if honest_verdict not in ("PASS", "WARN", "REJECT"):
            honest_verdict = "WARN"
        items.append(
            {
                "template_id": tpl_id,
                "version_tag": spec["version_tag"],
                "name_zh": spec["name_zh"],
                "summary_plain_zh": spec["summary_plain_zh"],
                "kind": kind,
                "market_group": spec.get("market_group") or "US",
                "strategy_family": spec.get("strategy_family") or "",
                "strategy_family_zh": spec.get("strategy_family_zh") or "",
                "five_pillars": spec.get("five_pillars") or {},
                "universe_ref": spec["universe_ref"],
                "benchmark_symbol": spec["benchmark_symbol"],
                "initial_capital": float(spec["initial_capital"]),
                "max_allowed_dd_pct": float(spec["max_allowed_dd_pct"]),
                "code_hash": code_hash,
                "source_code": src_json,
                "params": params,
                "risk_overlay": spec.get("risk_overlay") or {},
                "verdict": honest_verdict,
                "verdict_summary_zh": str(bm.get("verdict_summary_zh") or spec["verdict_summary_zh"]),
                "metrics_full_1x": bm.get("metrics_full_1x"),
                "metrics_oos": bm.get("metrics_oos"),
                "metrics_holdout": bm.get("metrics_holdout"),
                "cost_stress_2x": bm.get("cost_stress_2x"),
                "plateau": bm.get("plateau"),
                "benchmark_generated_at": manifest.get("generated_at"),
                "benchmark_data_source": manifest.get("data_source"),
            }
        )
    return {
        "count": len(items),
        "generated_at": manifest.get("generated_at"),
        "data_source": manifest.get("data_source"),
        "avg_abs_pairwise_corr": manifest.get("avg_abs_pairwise_corr"),
        "correlation_matrix": manifest.get("correlation_matrix") or {},
        "high_correlation_pairs": manifest.get("high_correlation_pairs") or [],
        "combined_equal_weight_metrics": manifest.get("combined_equal_weight_metrics") or {},
        "items": items,
    }


def _iso_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc).isoformat()


_FLEET_SEED_LOCK = threading.Lock()
_PG_FLEET_ADVISORY_LOCK_KEY = 705501
_SYSTEM_SEED_OWNER_ID = "system"
_SYSTEM_SEED_TEMPLATE_PREFIX = "system_seed_"


def _acquire_pg_fleet_advisory_lock(db: Any) -> None:
    try:
        bind = db.get_bind()
        if bind is not None and getattr(bind.dialect, "name", "") == "postgresql":
            db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _PG_FLEET_ADVISORY_LOCK_KEY})
    except Exception:
        pass


def _seed_template_id(spec: Mapping[str, Any], code_hash: str) -> str:
    """Return a stable, non-autopilot namespace for a content-addressed system seed."""
    canonical = str(spec.get("template_id") or "strategy").strip()
    digest = str(code_hash or "").strip()[:16]
    return f"{_SYSTEM_SEED_TEMPLATE_PREFIX}{canonical}_{digest}"[:120]


def _query_system_seed_version(
    db: Any,
    *,
    template_id: str,
    kind: str,
    source_code_snapshot: str,
    code_hash: str,
    params_dict: Mapping[str, Any],
    universe_ref: str,
    benchmark_symbol: str,
) -> Optional[EngineStrategyVersion]:
    expected_params_json = json.dumps(dict(params_dict), ensure_ascii=False, sort_keys=True)
    candidates = (
        db.query(EngineStrategyVersion)
        .filter(
            EngineStrategyVersion.template_id == template_id,
            EngineStrategyVersion.owner_id == _SYSTEM_SEED_OWNER_ID,
            EngineStrategyVersion.visibility == STRATEGY_VISIBILITY_PUBLIC,
            EngineStrategyVersion.is_archived.is_(False),
        )
        .order_by(EngineStrategyVersion.id.asc())
        .all()
    )
    for row in candidates:
        if (
            str(row.code_hash or "") == code_hash
            and str(row.source_code_snapshot or "") == source_code_snapshot
            and str(row.params_json or "") == expected_params_json
            and str(row.kind or "") == kind
            and str(row.universe_ref or "") == universe_ref
            and str(row.benchmark_symbol or "") == benchmark_symbol
        ):
            return row
    return None


def _resolve_system_seed_version(
    db: Any,
    *,
    spec: Mapping[str, Any],
    kind: str,
    src_json: str,
    code_hash: str,
    params_dict: Mapping[str, Any],
    oos_json: Optional[str],
    hold_json: Optional[str],
    verdict: str,
    verdict_summary: str,
) -> tuple[EngineStrategyVersion, bool]:
    """Reuse only an exact system-owned seed; never adopt or mutate caller-owned rows."""
    canonical_tpl = str(spec["template_id"])
    query_kwargs = {
        "kind": kind,
        "source_code_snapshot": src_json,
        "code_hash": code_hash,
        "params_dict": params_dict,
        "universe_ref": str(spec["universe_ref"]),
        "benchmark_symbol": str(spec["benchmark_symbol"]),
    }
    exact = _query_system_seed_version(
        db,
        template_id=canonical_tpl,
        **query_kwargs,
    )
    if exact is not None:
        return exact, False

    canonical_occupied = (
        db.query(EngineStrategyVersion.id)
        .filter(
            EngineStrategyVersion.template_id == canonical_tpl,
        )
        .first()
        is not None
    )
    seed_tpl = _seed_template_id(spec, code_hash) if canonical_occupied else canonical_tpl
    exact = _query_system_seed_version(
        db,
        template_id=seed_tpl,
        **query_kwargs,
    )
    if exact is not None:
        return exact, False
    namespace_occupied = (
        db.query(EngineStrategyVersion.id)
        .filter(EngineStrategyVersion.template_id == seed_tpl)
        .first()
        is not None
    )
    if namespace_occupied:
        raise ValueError(f"系统种子模板命名空间被占用且内容不匹配：{seed_tpl}")

    ver = EngineStrategyVersion(
        owner_id=_SYSTEM_SEED_OWNER_ID,
        visibility=STRATEGY_VISIBILITY_PUBLIC,
        template_id=seed_tpl,
        version_tag=str(spec["version_tag"]),
        name_zh=str(spec["name_zh"]),
        kind=kind,
        universe_ref=str(spec["universe_ref"]),
        benchmark_symbol=str(spec["benchmark_symbol"]),
        code_hash=code_hash,
        source_code_snapshot=src_json,
        params_json=json.dumps(dict(params_dict), ensure_ascii=False, sort_keys=True),
        metrics_oos_json=oos_json,
        metrics_holdout_json=hold_json,
        verdict=verdict,
        verdict_summary_zh=verdict_summary,
        lifecycle_status="PAPER",
        note_zh=str(spec["summary_plain_zh"]),
        is_archived=False,
    )
    try:
        with db.begin_nested():
            db.add(ver)
            db.flush()
    except IntegrityError:
        ver = _query_system_seed_version(
            db,
            template_id=seed_tpl,
            **query_kwargs,
        )
        if ver is None:
            raise
        return ver, False
    return ver, True


def _system_seed_deployment_matches(
    dep: EngineDeployment,
    *,
    spec: Mapping[str, Any],
    version_id: int,
    name_zh: str,
) -> bool:
    return bool(
        str(dep.owner_id or "") == _SYSTEM_SEED_OWNER_ID
        and str(dep.visibility or "") == STRATEGY_VISIBILITY_PUBLIC
        and int(dep.version_id) == int(version_id)
        and str(dep.mode or "") == "VIRTUAL_PAPER"
        and str(dep.name_zh or "") == name_zh
        and str(dep.universe_ref or "") == str(spec["universe_ref"])
        and str(dep.benchmark_symbol or "") == str(spec["benchmark_symbol"])
        and str(dep.timeframe or "") == "1d"
        and abs(float(dep.initial_capital) - float(spec["initial_capital"])) <= 1e-6
        and abs(float(dep.max_allowed_dd_pct) - float(spec["max_allowed_dd_pct"])) <= 1e-6
        and bool(dep.realistic_costs)
        and not bool(dep.is_archived)
    )


def _resolve_system_seed_deployment(
    db: Any,
    *,
    spec: Mapping[str, Any],
    version_id: int,
) -> tuple[EngineDeployment, bool]:
    """Create or reuse only a public system-owned deployment for the exact seed version."""
    canonical_name = str(spec["name_zh"])
    fallback_name = f"{canonical_name}（系统种子）"[:140]
    versioned_name = f"{canonical_name[:110]}（系统种子 {int(version_id)}）"[:140]
    for name_zh in (canonical_name, fallback_name, versioned_name):
        candidates = (
            db.query(EngineDeployment)
            .filter(
                EngineDeployment.version_id == int(version_id),
                EngineDeployment.mode == "VIRTUAL_PAPER",
                EngineDeployment.name_zh == name_zh,
                EngineDeployment.owner_id == _SYSTEM_SEED_OWNER_ID,
                EngineDeployment.visibility == STRATEGY_VISIBILITY_PUBLIC,
                EngineDeployment.is_archived.is_(False),
            )
            .order_by(EngineDeployment.id.asc())
            .all()
        )
        for candidate in candidates:
            if _system_seed_deployment_matches(
                candidate,
                spec=spec,
                version_id=version_id,
                name_zh=name_zh,
            ):
                return candidate, False

    name_zh = canonical_name
    collision = (
        db.query(EngineDeployment.id)
        .filter(
            EngineDeployment.version_id == int(version_id),
            EngineDeployment.mode == "VIRTUAL_PAPER",
            EngineDeployment.name_zh == canonical_name,
            EngineDeployment.is_archived.is_(False),
        )
        .first()
        is not None
    )
    if collision:
        name_zh = versioned_name

    assert_pit_release_allowed()
    init_cap = float(spec["initial_capital"])
    dep = EngineDeployment(
        owner_id=_SYSTEM_SEED_OWNER_ID,
        visibility=STRATEGY_VISIBILITY_PUBLIC,
        name_zh=name_zh,
        version_id=int(version_id),
        mode="VIRTUAL_PAPER",
        universe_ref=str(spec["universe_ref"]),
        benchmark_symbol=str(spec["benchmark_symbol"]),
        timeframe="1d",
        initial_capital=init_cap,
        cash=init_cap,
        current_equity=init_cap,
        peak_equity=init_cap,
        max_drawdown_pct=0.0,
        max_allowed_dd_pct=float(spec["max_allowed_dd_pct"]),
        realistic_costs=True,
        status="RUNNING",
        guardian_state="HEALTHY",
        guardian_reason_zh="自动影子盘默认已启动，等待最新闭合日线推演并自动记账模拟单。",
        last_watermark_date=None,
        last_summary_zh="默认自动影子虚拟盘已就绪，等待定时巡检或管理员触发更新。",
        is_archived=False,
    )
    try:
        with db.begin_nested():
            db.add(dep)
            db.flush()
    except IntegrityError:
        candidates = (
            db.query(EngineDeployment)
            .filter(
                EngineDeployment.version_id == int(version_id),
                EngineDeployment.mode == "VIRTUAL_PAPER",
                EngineDeployment.name_zh.in_((canonical_name, fallback_name, versioned_name)),
                EngineDeployment.owner_id == _SYSTEM_SEED_OWNER_ID,
                EngineDeployment.visibility == STRATEGY_VISIBILITY_PUBLIC,
                EngineDeployment.is_archived.is_(False),
            )
            .order_by(EngineDeployment.id.asc())
            .all()
        )
        for candidate in candidates:
            candidate_name = str(candidate.name_zh or "")
            if _system_seed_deployment_matches(
                candidate,
                spec=spec,
                version_id=version_id,
                name_zh=candidate_name,
            ):
                return candidate, False
        raise
    return dep, True


def dedupe_default_shadow_fleet(*, dry_run: bool = False) -> Dict[str, Any]:
    """Archive duplicate unarchived default-autopilot shadow strategy versions & deployments, keeping the earliest primary row."""
    database.ensure_engine_tables()
    db = database.SessionLocal()
    archived_versions: List[int] = []
    archived_deployments: List[int] = []
    try:
        _acquire_pg_fleet_advisory_lock(db)
        seen_tpl: Dict[str, int] = {}
        autopilot_version_ids: set[int] = set()
        active_versions = (
            db.query(EngineStrategyVersion)
            .filter(
                EngineStrategyVersion.is_archived.is_(False),
                EngineStrategyVersion.owner_id == _SYSTEM_SEED_OWNER_ID,
            )
            .order_by(EngineStrategyVersion.id.asc())
            .all()
        )
        dup_version_ids: set[int] = set()
        for ver in active_versions:
            tpl = str(ver.template_id or "").strip()
            if not tpl:
                continue
            autopilot_version_ids.add(int(ver.id))
            if tpl in seen_tpl:
                archived_versions.append(int(ver.id))
                dup_version_ids.add(int(ver.id))
                if not dry_run:
                    ver.is_archived = True
            else:
                seen_tpl[tpl] = int(ver.id)

        seen_autopilot_dep: Dict[tuple[int, str], int] = {}
        seen_named_dep: Dict[tuple[int, str, str], int] = {}
        active_deps = (
            db.query(EngineDeployment)
            .filter(
                EngineDeployment.is_archived == False,  # noqa: E712
                EngineDeployment.owner_id == _SYSTEM_SEED_OWNER_ID,
                EngineDeployment.visibility == STRATEGY_VISIBILITY_PUBLIC,
            )
            .order_by(EngineDeployment.id.asc())
            .all()
        )
        for dep in active_deps:
            vid = int(dep.version_id)
            mode = str(dep.mode or "VIRTUAL_PAPER")
            name_zh = str(dep.name_zh or "")
            is_dup = False
            if vid in dup_version_ids:
                is_dup = True
            elif vid in autopilot_version_ids:
                ap_key = (vid, mode)
                if ap_key in seen_autopilot_dep:
                    is_dup = True
                else:
                    seen_autopilot_dep[ap_key] = int(dep.id)
            else:
                named_key = (vid, mode, name_zh)
                if named_key in seen_named_dep:
                    is_dup = True
                else:
                    seen_named_dep[named_key] = int(dep.id)

            if is_dup:
                archived_deployments.append(int(dep.id))
                if not dry_run:
                    dep.is_archived = True
                    dep.status = "STOPPED"

        if not dry_run and (archived_versions or archived_deployments):
            db.commit()
        return {
            "dry_run": dry_run,
            "archived_version_ids": archived_versions,
            "archived_deployment_ids": archived_deployments,
            "archived_versions_count": len(archived_versions),
            "archived_deployments_count": len(archived_deployments),
        }
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def ensure_default_shadow_fleet() -> Dict[str, Any]:
    """Atomically & idempotently ensure the default Virtual-Paper shadow strategies & deployments exist.

    System seeds are content-addressed and independently owned. Caller versions, deployments, visibility and
    ownership are never adopted or mutated; a reserved system namespace is used when the canonical template id
    is already occupied.
    """
    database.ensure_engine_tables()
    with _FLEET_SEED_LOCK:
        db = database.SessionLocal()
        created_versions = 0
        created_deployments = 0
        deployment_ids: List[int] = []
        try:
            _acquire_pg_fleet_advisory_lock(db)
            assert_pit_release_allowed()
            bench_manifest = load_shadow_fleet_benchmarks()
            bench_by_tpl = bench_manifest.get("strategies") or {}
            for spec in DEFAULT_SHADOW_FLEET:
                tpl_id = spec["template_id"]
                kind, src_json, code_hash, params_dict = _spec_source_and_params(spec)
                bm = bench_by_tpl.get(tpl_id) or {}
                honest_verdict = str(bm.get("verdict") or "WARN").upper()
                if honest_verdict not in ("PASS", "WARN", "REJECT"):
                    honest_verdict = "WARN"
                verdict_summary = str(bm.get("verdict_summary_zh") or spec["verdict_summary_zh"])
                oos_json = (
                    json.dumps(bm["metrics_oos"], ensure_ascii=False, sort_keys=True)
                    if isinstance(bm.get("metrics_oos"), Mapping)
                    else None
                )
                hold_json = (
                    json.dumps(bm["metrics_holdout"], ensure_ascii=False, sort_keys=True)
                    if isinstance(bm.get("metrics_holdout"), Mapping)
                    else None
                )

                ver, version_created = _resolve_system_seed_version(
                    db,
                    spec=spec,
                    kind=kind,
                    src_json=src_json,
                    code_hash=code_hash,
                    params_dict=params_dict,
                    oos_json=oos_json,
                    hold_json=hold_json,
                    verdict=honest_verdict,
                    verdict_summary=verdict_summary,
                )
                if version_created:
                    created_versions += 1
                dep, deployment_created = _resolve_system_seed_deployment(
                    db,
                    spec=spec,
                    version_id=int(ver.id),
                )
                if deployment_created:
                    created_deployments += 1
                deployment_ids.append(int(dep.id))

            if created_versions or created_deployments:
                db.commit()
            return {
                "ensured": True,
                "created_versions": created_versions,
                "created_deployments": created_deployments,
                "default_deployment_ids": deployment_ids,
            }
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()


def _infer_deployment_currency(universe_ref: Optional[str], benchmark_symbol: Optional[str]) -> str:
    u = str(universe_ref or "").strip().lower()
    b = str(benchmark_symbol or "").strip().upper()
    if u == "pool:cn" or b.endswith((".SH", ".SZ", ".BJ", ".SS")):
        return "CNY"
    if u == "pool:hk" or b.endswith(".HK"):
        return "HKD"
    return "USD"


def _fast_fx_rates_to_usd_and_cny() -> Dict[str, Any]:
    """Non-blocking FX rates with explicit source & timestamp provenance (DATA-02)."""
    usd_cny = 7.20
    hkd_usd = 0.128205  # 1 / 7.80 -> HK$585,000 == $75,000.00
    fx_source = "fallback_reference_anchor"
    fx_updated_at: Optional[str] = None
    try:
        from services import fx_rates as _fx_mod

        mem = getattr(_fx_mod, "_FX_CACHE", None)
        if isinstance(mem, dict) and isinstance(mem.get("rates_vs_usd"), dict):
            r_map = mem["rates_vs_usd"]
            if r_map.get("CNY") and float(r_map["CNY"]) > 1.0:
                usd_cny = float(r_map["CNY"])
                fx_source = str(mem.get("source") or "cached_live_fx")
                fx_updated_at = mem.get("fetched_at_utc") or _iso_utc(datetime.now(timezone.utc))
            if r_map.get("HKD") and float(r_map["HKD"]) > 1.0:
                hkd_usd = 1.0 / float(r_map["HKD"])
    except Exception:
        pass
    return {
        "USD_TO_USD": 1.0,
        "CNY_TO_USD": 1.0 / max(usd_cny, 1e-6),
        "HKD_TO_USD": hkd_usd,
        "USD_CNY": round(usd_cny, 4),
        "fx_source": fx_source,
        "fx_updated_at": fx_updated_at,
    }


def _compute_merged_portfolio_max_drawdown_pct(
    db: Any,
    deps: Sequence[EngineDeployment],
    fx: Mapping[str, Any],
) -> Optional[float]:
    """Compute true combined portfolio max drawdown across same-currency/same-timestamp merged equity curves (DATA-02).

    Returns `None` honestly when fewer than 2 valuation dates exist rather than fabricating or conflating
    with single-strategy `worst_drawdown_pct`.
    """
    if not deps:
        return None
    dep_ids = [int(d.id) for d in deps]
    to_usd_by_dep: Dict[int, float] = {}
    last_eq_usd: Dict[int, float] = {}
    for d in deps:
        ccy = _infer_deployment_currency(d.universe_ref, d.benchmark_symbol)
        rate = float(fx.get(f"{ccy}_TO_USD", 1.0))
        to_usd_by_dep[int(d.id)] = rate
        last_eq_usd[int(d.id)] = float(d.initial_capital or 0.0) * rate

    vals = (
        db.query(EngineVirtualValuation)
        .filter(EngineVirtualValuation.deployment_id.in_(dep_ids))
        .order_by(EngineVirtualValuation.bar_date.asc(), EngineVirtualValuation.id.asc())
        .all()
    )
    if not vals:
        return None

    by_date: Dict[str, Dict[int, float]] = {}
    for v in vals:
        dt = str(v.bar_date or "").strip()
        if not dt:
            continue
        by_date.setdefault(dt, {})[int(v.deployment_id)] = float(v.equity or 0.0) * to_usd_by_dep.get(
            int(v.deployment_id), 1.0
        )

    dates = sorted(by_date.keys())
    if len(dates) < 2:
        return None

    peak_total = sum(last_eq_usd.values())
    max_dd = 0.0
    for dt in dates:
        for dep_id, eq_usd in by_date[dt].items():
            last_eq_usd[dep_id] = eq_usd
        total_eq = sum(last_eq_usd.values())
        if total_eq > peak_total:
            peak_total = total_eq
        if peak_total > 0:
            dd_pct = max(0.0, ((peak_total - total_eq) / peak_total) * 100.0)
            if dd_pct > max_dd:
                max_dd = dd_pct
    return round(max_dd, 2)


def _build_email_status_summary() -> Dict[str, Any]:
    meta = email_config_public()
    recips = resolve_alert_recipients()
    has_recips = len(recips) > 0
    ready = bool(meta.get("configured") and has_recips)
    key_source = str(meta.get("key_source") or "NONE")
    if ready and meta.get("provider") == "resend":
        src_tag = "环境变量" if key_source == "ENV" else "安全密文库"
        status_zh = f"邮件外发已就绪（{src_tag} · 交易机会与风控提醒自动推送）"
        delivery_stage = "READY"
    elif ready:
        status_zh = "邮件外发已就绪（已配置收件邮箱与发信服务）"
        delivery_stage = "READY"
    elif meta.get("configured") and not has_recips:
        status_zh = "已检测到发信密钥，但尚未配置收件邮箱（当前仅站内生成）"
        delivery_stage = "NOT_CONFIGURED"
    else:
        status_zh = "当前为站内生成模式，未配置邮件外发（管理员登录后可配置）"
        delivery_stage = "NOT_CONFIGURED"
    return {
        "provider": meta.get("provider"),
        "configured": bool(meta.get("configured")),
        "ready_to_send": ready,
        "delivery_stage": delivery_stage,
        "resend_priority": bool(meta.get("resend_priority")),
        "key_source": key_source,
        "env_key_locked": bool(meta.get("env_key_locked")),
        "requires_email_verification_to_modify": bool(meta.get("requires_email_verification_to_modify")),
        "priority_label_zh": meta.get("priority_label_zh"),
        "sender_masked": meta.get("sender_masked"),
        "using_default_resend_from": bool(meta.get("using_default_resend_from")),
        "sandbox_sender": bool(meta.get("sandbox_sender")),
        "sandbox_note_zh": meta.get("sandbox_note_zh"),
        "recipients_masked": meta.get("default_recipients_masked") or [],
        "recipient_count": len(recips),
        "status_plain_zh": status_zh,
    }


def _build_public_email_status_summary() -> Dict[str, Any]:
    """Expose delivery readiness without sender, recipient, or provider provenance."""
    meta = email_config_public()
    configured = bool(meta.get("configured"))
    ready = bool(configured and resolve_alert_recipients())
    if ready:
        delivery_stage = "READY"
        status_zh = "邮件外发已就绪（交易机会与风控提醒自动推送）"
    elif configured:
        delivery_stage = "NOT_CONFIGURED"
        status_zh = "已配置发信服务，但尚未配置收件邮箱（当前仅站内生成）"
    else:
        delivery_stage = "NOT_CONFIGURED"
        status_zh = "当前为站内生成模式，未配置邮件外发（管理员登录后可配置）"
    return {
        "configured": configured,
        "ready_to_send": ready,
        "delivery_stage": delivery_stage,
        "status_plain_zh": status_zh,
    }


def get_shadow_autopilot_status(
    *,
    ensure_fleet: bool = True,
    public_only: bool = False,
) -> Dict[str, Any]:
    """Return complete plain-Chinese cockpit state for the Autonomous Shadow Autopilot."""
    if ensure_fleet:
        try:
            ensure_default_shadow_fleet()
        except Exception as exc:
            logger.warning("Default shadow fleet bootstrap skipped: %s", exc)

    fx = _fast_fx_rates_to_usd_and_cny()
    usd_cny = float(fx["USD_CNY"])

    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        if public_only:
            dep_q = build_public_deployment_query(db).filter(
                EngineDeployment.is_archived == False  # noqa: E712
            )
        else:
            dep_q = db.query(EngineDeployment).filter(
                EngineDeployment.is_archived == False  # noqa: E712
            )
        deps = dep_q.order_by(EngineDeployment.id.asc()).all()
        dep_ids = [int(dep.id) for dep in deps]
        ver_ids = list({d.version_id for d in deps})
        vers = (
            {v.id: v for v in db.query(EngineStrategyVersion).filter(EngineStrategyVersion.id.in_(ver_ids)).all()}
            if ver_ids
            else {}
        )
        dep_items: List[Dict[str, Any]] = []
        total_init_usd = 0.0
        total_eq_usd = 0.0

        for d in deps:
            ser = serialize_deployment(d, vers.get(d.version_id))
            ccy = _infer_deployment_currency(d.universe_ref, d.benchmark_symbol)
            to_usd = float(fx.get(f"{ccy}_TO_USD", 1.0))
            init_local = float(d.initial_capital or 0.0)
            eq_local = float(d.current_equity or 0.0)
            ser["account_currency"] = ccy
            ser["equity_usd"] = round(eq_local * to_usd, 2)
            ser["equity_cny"] = round(eq_local * to_usd * usd_cny, 2)
            dep_items.append(ser)
            total_init_usd += init_local * to_usd
            total_eq_usd += eq_local * to_usd

        total_pnl_usd = total_eq_usd - total_init_usd
        total_ret_pct = ((total_eq_usd / total_init_usd) - 1.0) * 100.0 if total_init_usd > 0 else 0.0
        total_init_cny = total_init_usd * usd_cny
        total_eq_cny = total_eq_usd * usd_cny
        total_pnl_cny = total_pnl_usd * usd_cny

        worst_dd = max((float(d.max_drawdown_pct or 0.0) for d in deps), default=0.0)
        portfolio_dd = _compute_merged_portfolio_max_drawdown_pct(db, deps, fx)
        total_trades = sum(int(d.total_virtual_trades or 0) for d in deps)
        running_cnt = sum(1 for d in deps if d.status == "RUNNING")
        paused_cnt = sum(1 for d in deps if d.status != "RUNNING")
        guardian_alerts = sum(1 for d in deps if d.guardian_state in ("WATCH", "PAUSED_BY_GUARDIAN"))
        latest_eval_dt = max((d.last_evaluated_at for d in deps if d.last_evaluated_at is not None), default=None)
        latest_watermark = max((d.last_watermark_date for d in deps if d.last_watermark_date), default=None)

        rejected_orders_count = (
            db.query(EngineFormalSignal)
            .filter(
                EngineFormalSignal.execution_status == "VIRTUAL_REJECTED",
                EngineFormalSignal.deployment_id.in_(dep_ids or [-1]),
            )
            .count()
        )
        filled_orders_count = (
            db.query(EngineVirtualOrder)
            .filter(
                EngineVirtualOrder.status == "FILLED",
                EngineVirtualOrder.deployment_id.in_(dep_ids or [-1]),
            )
            .count()
        )

        recent_orders_rows = (
            db.query(EngineVirtualOrder)
            .filter(EngineVirtualOrder.deployment_id.in_(dep_ids or [-1]))
            .order_by(EngineVirtualOrder.id.desc())
            .limit(15)
            .all()
        )
        dep_name_map = {d.id: d.name_zh for d in deps}
        recent_orders = [
            {
                "id": o.id,
                "order_uid": o.order_uid,
                "deployment_id": o.deployment_id,
                "deployment_name_zh": dep_name_map.get(o.deployment_id, f"模拟策略 #{o.deployment_id}"),
                "symbol": o.symbol,
                "market": o.market,
                "side": o.side,
                "signal_bar_date": o.signal_bar_date,
                "filled_bar_date": o.filled_bar_date,
                "target_weight_pct": round(float(o.target_weight_pct or 0.0), 2),
                "filled_qty": round(float(o.filled_qty or 0.0), 4),
                "reference_close_price": round(float(o.reference_close_price or 0.0), 4),
                "fill_price": round(float(o.fill_price), 4) if o.fill_price is not None else None,
                "notional": round(float(o.notional or 0.0), 2),
                "realized_pnl": round(float(o.realized_pnl), 2) if o.realized_pnl is not None else None,
                "status": o.status,
                "reason_zh": o.reason_zh,
            }
            for o in recent_orders_rows
        ]
    finally:
        db.close()

    ledger = list_formal_signals_ledger(
        classification="ALL",
        opportunity_status="ALL",
        limit=20,
        public_only=public_only,
    )
    formal_cnt = int(ledger.get("formal_active_count", 0))
    research_cnt = int(ledger.get("research_active_count", 0))
    active_cnt = formal_cnt + research_cnt
    email_status = (
        _build_public_email_status_summary()
        if public_only
        else _build_email_status_summary()
    )

    dd_phrase = (
        f"组合最大回撤 -{portfolio_dd:.1f}%（单策略最深回撤 -{worst_dd:.1f}%）"
        if portfolio_dd is not None
        else f"单策略最深回撤 -{worst_dd:.1f}%"
    )
    if total_trades > 0:
        headline = (
            f"模拟交易（影子盘）已运行 {running_cnt}/{len(dep_items)} 套跨市场策略，"
            f"折合总资产 ${total_eq_usd:,.0f}（约 ¥{total_eq_cny:,.0f}，累计收益 {total_ret_pct:+.2f}%，{dd_phrase}），"
            f"累计模拟成交 {total_trades} 笔，正式策略信号 {formal_cnt} 条、研究观察 {research_cnt} 条、风控拦截 {rejected_orders_count} 条。实盘通道保持安全锁定。"
        )
    else:
        headline = (
            f"已就绪 {running_cnt} 套跨市场模拟策略（总折合 ${total_init_usd:,.0f} / ¥{total_init_cny:,.0f}），"
            "内置大盘弱势减仓保护与单票波动止损止盈；管理员可手动推演或由后台定时自动更新。"
        )

    return {
        "autopilot_enabled": True,
        "default_execution_mode": "VIRTUAL_PAPER",
        "live_trading_locked": True,
        "live_trading_note_zh": "当前系统默认运行虚拟模拟交易（影子盘，零真金风险），真实资金券商通道严格锁定；公开研究数据无需登录即可浏览。",
        "fleet_count": len(dep_items),
        "running_count": running_cnt,
        "paused_count": paused_cnt,
        "guardian_alert_count": guardian_alerts,
        "usd_cny_rate": usd_cny,
        "fx_source": fx["fx_source"],
        "fx_updated_at": fx["fx_updated_at"],
        "total_initial_capital": round(total_init_usd, 2),
        "total_equity": round(total_eq_usd, 2),
        "total_pnl": round(total_pnl_usd, 2),
        "total_initial_capital_cny": round(total_init_cny, 2),
        "total_equity_cny": round(total_eq_cny, 2),
        "total_pnl_cny": round(total_pnl_cny, 2),
        "total_return_pct": round(total_ret_pct, 2),
        "worst_drawdown_pct": round(worst_dd, 2),
        "portfolio_max_drawdown_pct": portfolio_dd,
        "total_virtual_trades": total_trades,
        "active_opportunities_count": active_cnt,
        "formal_active_count": formal_cnt,
        "research_active_count": research_cnt,
        "rejected_orders_count": rejected_orders_count,
        "filled_orders_count": filled_orders_count,
        "latest_watermark_date": latest_watermark,
        "last_evaluated_at": _iso_utc(latest_eval_dt),
        "posterior_stats": ledger.get("posterior_stats") or {},
        "email_status": email_status,
        "headline_plain_zh": headline,
        "deployments": dep_items,
        "recent_signals": (ledger.get("items") or [])[:12],
        "recent_orders": recent_orders,
    }


def run_shadow_autopilot_cycle(
    *,
    lookback_bars: int = 15,
    dispatch_email: bool = True,
    force_email_resend: bool = False,
    override_recipients: Any = None,
    bars_by_symbol_override: Optional[Mapping[str, Sequence[Mapping[str, Any]]]] = None,
    include_legacy_shadow: bool = True,
) -> Dict[str, Any]:
    """Execute one full causal shadow autopilot cycle across all active virtual-paper deployments."""
    ensure_res = ensure_default_shadow_fleet()

    database.ensure_engine_tables()
    db = database.SessionLocal()
    try:
        deps = (
            db.query(EngineDeployment)
            .filter(
                EngineDeployment.is_archived.is_(False),
                EngineDeployment.status.in_(("RUNNING", "DATA_BLOCKED")),
            )
            .order_by(EngineDeployment.id.asc())
            .all()
        )
        dep_ids = [int(d.id) for d in deps]
    finally:
        db.close()

    per_deployment: List[Dict[str, Any]] = []
    emitted_signal_dicts: List[Dict[str, Any]] = []
    total_processed_bars = 0
    total_new_signals = 0
    total_filled_orders = 0
    errors: List[Dict[str, Any]] = []

    for dep_id in dep_ids:
        try:
            res = step_deployment(
                dep_id,
                bars_by_symbol=bars_by_symbol_override,
                lookback_bars=max(1, min(int(lookback_bars or 15), 60)),
                enforce_freshness=False,
            )
            dep_obj = res.get("deployment") or {}
            per_deployment.append(
                {
                    "deployment_id": dep_id,
                    "name_zh": dep_obj.get("name_zh"),
                    "processed_bars": int(res.get("processed_bars") or 0),
                    "already_up_to_date": bool(res.get("already_up_to_date")),
                    "data_blocked": bool(res.get("data_blocked")),
                    "new_signals_count": int(res.get("new_signals_count") or 0),
                    "filled_virtual_orders": int(res.get("filled_virtual_orders") or 0),
                    "summary_plain_zh": res.get("summary_plain_zh"),
                }
            )
            total_processed_bars += int(res.get("processed_bars") or 0)
            total_new_signals += int(res.get("new_signals_count") or 0)
            total_filled_orders += int(res.get("filled_virtual_orders") or 0)
            for sig in res.get("new_signals") or []:
                if sig.get("id") is not None:
                    emitted_signal_dicts.append({**sig, "_dep_meta": dep_obj})
        except Exception as exc:
            logger.warning("Shadow autopilot step skipped for deployment %s: %s", dep_id, exc)
            errors.append({"deployment_id": dep_id, "error": str(exc)[:240]})

    legacy_shadow_result: Optional[Dict[str, Any]] = None
    if include_legacy_shadow and bars_by_symbol_override is None:
        try:
            from trading.shadow_engine import step_all_running_shadow_sessions

            legacy_shadow_result = step_all_running_shadow_sessions(force_refresh=False)
        except Exception as exc:
            logger.debug("Legacy shadow session step skipped: %s", exc)

    status_after = get_shadow_autopilot_status(ensure_fleet=False)

    # High-conviction instant email filter (V7.0 anti-spam rule):
    # Always send RISK_STOP / EXIT / REDUCE risk & profit-locking alerts;
    # for ENTRY / INCREASE, send if strategy guardian is healthy (dd < 85% of budget) or multi-strategy consensus!
    bull_sym_counts: Dict[str, int] = {}
    for s in emitted_signal_dicts:
        if str(s.get("action") or "").upper() in ("ENTRY", "INCREASE"):
            sym_u = str(s.get("symbol") or "").upper()
            bull_sym_counts[sym_u] = bull_sym_counts.get(sym_u, 0) + 1

    filtered_sig_ids: List[int] = []
    for s in emitted_signal_dicts:
        sid = int(s["id"])
        act = str(s.get("action") or "").upper()
        dep_m = s.get("_dep_meta") or {}
        g_state = str(dep_m.get("guardian_state") or "HEALTHY").upper()
        cur_dd = float(dep_m.get("max_drawdown_pct") or 0.0)
        lim_dd = max(1.0, float(dep_m.get("max_allowed_dd_pct") or 15.0))
        sym_u = str(s.get("symbol") or "").upper()
        if act in ("RISK_STOP", "EXIT", "REDUCE"):
            filtered_sig_ids.append(sid)
        elif g_state != "PAUSED_BY_GUARDIAN" and (cur_dd <= 0.85 * lim_dd or bull_sym_counts.get(sym_u, 0) >= 2):
            filtered_sig_ids.append(sid)

    email_delivery: Dict[str, Any]
    if dispatch_email:
        target_sig_ids = list(filtered_sig_ids)
        if not target_sig_ids and force_email_resend:
            target_sig_ids = [
                int(s["id"])
                for s in (status_after.get("recent_signals") or [])[:6]
                if s.get("id") is not None and s.get("opportunity_status") in ("NEW", "ACTIVE")
            ]
        email_delivery = dispatch_opportunity_alert_emails(
            target_sig_ids,
            fleet_summary=status_after,
            force_resend=force_email_resend,
            override_recipients=override_recipients,
        )
        if email_delivery.get("attempted"):
            status_after = get_shadow_autopilot_status(ensure_fleet=False)
    else:
        email_delivery = {
            "attempted": False,
            "status": "SKIPPED_BY_OPTION",
            "signals_count": len(filtered_sig_ids),
            "message_plain_zh": "本次推演已按参数关闭邮件外发。",
        }

    if total_new_signals > 0 or total_filled_orders > 0:
        summary_zh = (
            f"自动影子盘推演完成：扫描 {len(dep_ids)} 套策略，推进 {total_processed_bars} 个交易日，"
            f"新增交易机会 {total_new_signals} 条，完成模拟盘次日开盘成交 {total_filled_orders} 笔。"
            f"{email_delivery.get('message_plain_zh') or ''}"
        )
    elif errors and len(errors) == len(dep_ids):
        summary_zh = f"行情拉取受限，{len(errors)} 套影子盘本次未能获取最新闭合日线，请稍后重试。"
    else:
        summary_zh = (
            f"全部 {len(dep_ids)} 套自动影子盘已对齐至最新闭合行情（水位 {status_after.get('latest_watermark_date') or '等待中'}），"
            "无重复下单或重复告警。"
        )

    return {
        "ok": len(errors) < max(1, len(dep_ids)),
        "ensured_fleet": ensure_res,
        "deployments_scanned": len(dep_ids),
        "total_processed_bars": total_processed_bars,
        "total_new_signals": total_new_signals,
        "total_filled_orders": total_filled_orders,
        "per_deployment": per_deployment,
        "errors": errors,
        "legacy_shadow": legacy_shadow_result,
        "email_delivery": email_delivery,
        "summary_plain_zh": summary_zh,
        "status": status_after,
    }


def trigger_test_opportunity_email(
    *,
    to: Any = None,
    enforce_daily_limit: bool = True,
    actor: str = "admin",
) -> Dict[str, Any]:
    """Send a plain-Chinese test trade opportunity alert email with live fleet stats (daily-limited & audited)."""
    fleet = get_shadow_autopilot_status(ensure_fleet=False)
    return send_test_opportunity_email(
        to=to,
        fleet_summary=fleet,
        enforce_daily_limit=enforce_daily_limit,
        actor=actor,
    )
