"""Curated 20-Factor Transparent Cross-Market Catalog for QuantPilot AI V5.2.

Follows Manual §10.1–10.3:
- Prioritizes 20 transparent, auditable factors over black-box 100+ factor dumps.
- Every factor documents exact formula, economic direction (+1 higher-is-bullish vs -1 lower-is-better),
  unit, warmup bars, supported markets, missing-value rule (strict NaN exclusion, zero 0-imputation),
  and Point-in-Time (PIT) disclosure requirement for fundamentals.
- Every `factor_id` maps 1:1 to `DEFAULT_DSL_FIELDS` so researched factors compile directly into
  unified `dsl_cross_section` portfolio strategies without translation drift.
"""

from __future__ import annotations

from typing import Any, Dict, List, Tuple

FACTOR_FAMILIES: Dict[str, str] = {
    "momentum": "动量与趋势强弱",
    "volatility_risk": "低波与抗跌风控",
    "liquidity_volume": "量能与流动性冲击",
    "mean_reversion": "超跌与区间均值回归",
    "fundamental_pit": "估值与质量（需财报披露时点）",
}

FACTOR_CATALOG: Tuple[Dict[str, Any], ...] = (
    # 1. Momentum & Trend (8 factors)
    {
        "factor_id": "ret_5d",
        "name_zh": "5日短线动量",
        "family": "momentum",
        "direction": 1,
        "unit": "比例",
        "warmup_bars": 6,
        "supported_markets": ["US", "CN", "HK", "CRYPTO"],
        "requires_pit_fundamentals": False,
        "formula_plain_zh": "过去 5 个交易日累计涨跌幅：(当日收盘价 / 5日前收盘价) - 1",
        "economic_rationale_zh": "捕捉近一周资金顺势推动的短线强势度；在震荡市也可能表现为短期反转，需结合样本外 IC 方向判断。",
    },
    {
        "factor_id": "ret_20d",
        "name_zh": "20日月度动量",
        "family": "momentum",
        "direction": 1,
        "unit": "比例",
        "warmup_bars": 21,
        "supported_markets": ["US", "CN", "HK", "CRYPTO"],
        "requires_pit_fundamentals": False,
        "formula_plain_zh": "过去 20 个交易日累计涨跌幅：(当日收盘价 / 20日前收盘价) - 1",
        "economic_rationale_zh": "衡量近一个月趋势延续性，是行业与主题轮动最常用的中短周期动量基准。",
    },
    {
        "factor_id": "ret_60d",
        "name_zh": "60日季度动量",
        "family": "momentum",
        "direction": 1,
        "unit": "比例",
        "warmup_bars": 61,
        "supported_markets": ["US", "CN", "HK", "CRYPTO"],
        "requires_pit_fundamentals": False,
        "formula_plain_zh": "过去 60 个交易日累计涨跌幅：(当日收盘价 / 60日前收盘价) - 1",
        "economic_rationale_zh": "对应一个财季尺度的中期主线强弱，换手率显著低于短周期动量。",
    },
    {
        "factor_id": "ret_120d",
        "name_zh": "120日半年动量",
        "family": "momentum",
        "direction": 1,
        "unit": "比例",
        "warmup_bars": 121,
        "supported_markets": ["US", "CN", "HK", "CRYPTO"],
        "requires_pit_fundamentals": False,
        "formula_plain_zh": "过去 120 个交易日累计涨跌幅：(当日收盘价 / 120日前收盘价) - 1",
        "economic_rationale_zh": "刻画半年度产业景气趋势，适合低换手周频或月频截面调仓。",
    },
    {
        "factor_id": "dist_high_252d",
        "name_zh": "252日新高接近度",
        "family": "momentum",
        "direction": 1,
        "unit": "比例 [-1, 0]",
        "warmup_bars": 25,
        "supported_markets": ["US", "CN", "HK", "CRYPTO"],
        "requires_pit_fundamentals": False,
        "formula_plain_zh": "(当日收盘价 - 过去最多252日最高价) / 过去最多252日最高价（越接近 0 越临近一年新高）",
        "economic_rationale_zh": "经典锚定动量效应：越接近近一年高点的标的上方套牢筹码越轻。",
    },
    {
        "factor_id": "dist_sma_50",
        "name_zh": "50日均线乖离强弱",
        "family": "momentum",
        "direction": 1,
        "unit": "比例",
        "warmup_bars": 50,
        "supported_markets": ["US", "CN", "HK", "CRYPTO"],
        "requires_pit_fundamentals": False,
        "formula_plain_zh": "(当日收盘价 / 50日简单均线) - 1",
        "economic_rationale_zh": "衡量股价相对中期均线生命线的趋势位置，大于 0 代表处于中期上升通道。",
    },
    {
        "factor_id": "adx_14",
        "name_zh": "14日趋势纯粹度 ADX",
        "family": "momentum",
        "direction": 1,
        "unit": "指数 [0, 100]",
        "warmup_bars": 20,
        "supported_markets": ["US", "CN", "HK", "CRYPTO"],
        "requires_pit_fundamentals": False,
        "formula_plain_zh": "Wilder 14 日平均趋向指数 ADX（仅由当日及历史高低收计算）",
        "economic_rationale_zh": "区分单边趋势行情与横盘拉锯噪音，常作为动量策略的趋势过滤器。",
    },
    {
        "factor_id": "macd_hist",
        "name_zh": "MACD动能柱加速",
        "family": "momentum",
        "direction": 1,
        "unit": "价格差",
        "warmup_bars": 35,
        "supported_markets": ["US", "CN", "HK", "CRYPTO"],
        "requires_pit_fundamentals": False,
        "formula_plain_zh": "(EMA12 - EMA26) - EMA9(EMA12 - EMA26)",
        "economic_rationale_zh": "衡量短中期指数均线差值的边际加速或减速。",
    },
    # 2. Volatility & Risk Control (4 factors)
    {
        "factor_id": "volatility_20d",
        "name_zh": "20日低波动率防御",
        "family": "volatility_risk",
        "direction": -1,
        "unit": "年化波动率",
        "warmup_bars": 20,
        "supported_markets": ["US", "CN", "HK", "CRYPTO"],
        "requires_pit_fundamentals": False,
        "formula_plain_zh": "过去 20 日日收益率标准差 × √252（方向为负：波动率越低排名越靠前）",
        "economic_rationale_zh": "低波异象：剔除高波动彩票型标的通常能显著降低组合最大回撤并提升夏普比。",
    },
    {
        "factor_id": "atr_pct",
        "name_zh": "14日日内真实波幅比 ATR%",
        "family": "volatility_risk",
        "direction": -1,
        "unit": "比例",
        "warmup_bars": 15,
        "supported_markets": ["US", "CN", "HK", "CRYPTO"],
        "requires_pit_fundamentals": False,
        "formula_plain_zh": "14日平均真实波幅 ATR / 当日收盘价（方向为负：日内剧烈震荡越小越稳健）",
        "economic_rationale_zh": "控制跳空与日内振幅风险，避免调仓买入正处于极端宽幅震荡的标的。",
    },
    {
        "factor_id": "drawdown_60d",
        "name_zh": "60日抗跌浅回撤",
        "family": "volatility_risk",
        "direction": -1,
        "unit": "比例 [0, 1]",
        "warmup_bars": 20,
        "supported_markets": ["US", "CN", "HK", "CRYPTO"],
        "requires_pit_fundamentals": False,
        "formula_plain_zh": "(过去60日最高价 - 当日收盘价) / 过去60日最高价（方向为负：回撤越浅越抗跌）",
        "economic_rationale_zh": "在大盘回调期筛选回撤最浅的抗跌领涨股，避开深跌破位标的。",
    },
    {
        "factor_id": "bb_width",
        "name_zh": "20日布林波动收敛度",
        "family": "volatility_risk",
        "direction": -1,
        "unit": "比例",
        "warmup_bars": 20,
        "supported_markets": ["US", "CN", "HK", "CRYPTO"],
        "requires_pit_fundamentals": False,
        "formula_plain_zh": "(布林上轨 - 布林下轨) / 布林中轨（方向为负：通道越窄代表筹码波动越收敛）",
        "economic_rationale_zh": "识别盘整蓄势与低波平台，规避通道极度张口后的高位追涨。",
    },
    # 3. Liquidity & Volume Flow (4 factors)
    {
        "factor_id": "volume_ratio_5_20",
        "name_zh": "5/20日温和量比",
        "family": "liquidity_volume",
        "direction": 1,
        "unit": "倍数",
        "warmup_bars": 20,
        "supported_markets": ["US", "CN", "HK", "CRYPTO"],
        "requires_pit_fundamentals": False,
        "formula_plain_zh": "近 5 日平均成交量 / 近 20 日平均成交量",
        "economic_rationale_zh": "衡量近一周相对近一月是否有真实增量成交配合。",
    },
    {
        "factor_id": "cmf_20",
        "name_zh": "20日蔡金资金流 CMF",
        "family": "liquidity_volume",
        "direction": 1,
        "unit": "区间 [-1, 1]",
        "warmup_bars": 20,
        "supported_markets": ["US", "CN", "HK", "CRYPTO"],
        "requires_pit_fundamentals": False,
        "formula_plain_zh": "20日累计 [((收盘-最低)-(最高-收盘))/(最高-最低) × 成交量] / 20日总成交量",
        "economic_rationale_zh": "用标准K线收盘在高低点中的位置加权成交量，估算主动承接力度（不伪造逐笔大单）。",
    },
    {
        "factor_id": "dollar_vol",
        "name_zh": "当日成交额流动性",
        "family": "liquidity_volume",
        "direction": 1,
        "unit": "计价货币金额",
        "warmup_bars": 5,
        "supported_markets": ["US", "CN", "HK", "CRYPTO"],
        "requires_pit_fundamentals": False,
        "formula_plain_zh": "当日收盘价 × 当日成交量",
        "economic_rationale_zh": "确保组合优先配置流动性充裕、滑点损耗低的活跃标的。",
    },
    {
        "factor_id": "amihud_20d",
        "name_zh": "20日Amihud低冲击成本",
        "family": "liquidity_volume",
        "direction": -1,
        "unit": "冲击系数",
        "warmup_bars": 20,
        "supported_markets": ["US", "CN", "HK", "CRYPTO"],
        "requires_pit_fundamentals": False,
        "formula_plain_zh": "20日均值(|日涨跌幅| / 成交额 × 10⁸)（方向为负：数值越低代表单位资金推动价格冲击越小）",
        "economic_rationale_zh": "经典微观结构流动性因子，过滤无量空涨或流动性枯竭标的。",
    },
    # 4. Mean Reversion (2 factors)
    {
        "factor_id": "rsi_14",
        "name_zh": "14日RSI超卖回归",
        "family": "mean_reversion",
        "direction": -1,
        "unit": "区间 [0, 100]",
        "warmup_bars": 15,
        "supported_markets": ["US", "CN", "HK", "CRYPTO"],
        "requires_pit_fundamentals": False,
        "formula_plain_zh": "Wilder 14 日相对强弱指标 RSI（方向为负：RSI 越低代表短线超卖越显著）",
        "economic_rationale_zh": "用于震荡或上升趋势回调中的短线超跌均值回归检验，并可防止在 RSI>75 极度超买时追高。",
    },
    {
        "factor_id": "bb_pct_b",
        "name_zh": "布林通道位置 %B 回归",
        "family": "mean_reversion",
        "direction": -1,
        "unit": "比例",
        "warmup_bars": 20,
        "supported_markets": ["US", "CN", "HK", "CRYPTO"],
        "requires_pit_fundamentals": False,
        "formula_plain_zh": "(收盘价 - 布林下轨) / (布林上轨 - 布林下轨)（方向为负：越靠近下轨越具备短线回归弹性）",
        "economic_rationale_zh": "刻画股价在 20 日波动通道内的相对高低位置。",
    },
    # 5. Point-in-Time Fundamentals (2 factors — strictly gated on PIT disclosure timestamps!)
    {
        "factor_id": "pe_ratio",
        "name_zh": "披露时点市盈率估值 PE",
        "family": "fundamental_pit",
        "direction": -1,
        "unit": "倍",
        "warmup_bars": 5,
        "supported_markets": ["US", "CN", "HK"],
        "requires_pit_fundamentals": True,
        "formula_plain_zh": "仅读取截至当日已公开披露（filing_date <= t）的滚动市盈率（方向为负：估值越低越具安全边际）",
        "economic_rationale_zh": "价值安全边际因子；若当前环境仅有今日静态快照而无历史财报披露日序列，系统严格保留空值，绝不回填过去伪造历史 IC。",
    },
    {
        "factor_id": "roe_ttm",
        "name_zh": "披露时点净资产收益率 ROE",
        "family": "fundamental_pit",
        "direction": 1,
        "unit": "比例",
        "warmup_bars": 5,
        "supported_markets": ["US", "CN", "HK"],
        "requires_pit_fundamentals": True,
        "formula_plain_zh": "仅读取截至当日已公开披露（filing_date <= t）的 ROE(TTM)",
        "economic_rationale_zh": "盈利质量核心因子；严格遵守财报真实披露时点，缺失历史披露日时诚实标记不可回测。",
    },
)

FACTOR_META_BY_ID: Dict[str, Dict[str, Any]] = {}
for _raw in FACTOR_CATALOG:
    _fid = _raw["factor_id"]
    _dir = int(_raw["direction"])
    enriched = {
        **_raw,
        "family_label_zh": FACTOR_FAMILIES.get(_raw["family"], _raw["family"]),
        "direction_label_zh": "正向（数值越大越看多）" if _dir > 0 else "反向（数值越小越占优）",
        "missing_rule_zh": "缺失或未满预热期严格保留 NaN 并从当日截面剔除，绝不填 0 伪造排名。",
        "dsl_rank_expr": f"rank({_fid})" if _dir > 0 else f"(1 - rank({_fid}))",
        "version": "v5.2.0",
    }
    FACTOR_META_BY_ID[_fid] = enriched


def get_factor_catalog_payload() -> Dict[str, Any]:
    """Return structured 20-factor catalog and family definitions for API & UI."""
    families_out: List[Dict[str, Any]] = []
    for fam_key, fam_label in FACTOR_FAMILIES.items():
        items = [f for f in FACTOR_META_BY_ID.values() if f["family"] == fam_key]
        families_out.append(
            {
                "family": fam_key,
                "label_zh": fam_label,
                "count": len(items),
            }
        )
    return {
        "version": "v5.2.0",
        "count": len(FACTOR_META_BY_ID),
        "families": families_out,
        "honesty_pledge_zh": (
            "所有量价因子均严格按截至当日收盘的历史前缀计算（零未来函数），前向收益统一从次日开盘（NEXT_OPEN）起算；"
            "缺失值保留空值绝不填 0；财务估值因子若无真实财报披露日（PIT）序列则诚实标注缺历史披露时点，绝不用今日静态估值倒推过去。"
        ),
        "factors": list(FACTOR_META_BY_ID.values()),
    }
