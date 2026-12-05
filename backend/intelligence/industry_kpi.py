"""Structured Industry KPI Dictionary & Verifiable Starter Observations (`v4.6.0` · I09).

Provides a clean, versioned, audit-friendly industry KPI dictionary for our first two
high-demand themes:
1. `storage`: Memory / HBM / DRAM / NAND cycle indicators.
2. `ai_infra`: Big-4 Cloud Hyperscaler Quarterly CapEx (verifiable directly from SEC 10-Q/10-K).

Honesty Rules (`A63`):
- Every metric explicitly declares its unit, reporting frequency, official/public source name,
  clickable source URL, publication date, and plain-Chinese investor takeaway.
- Where paid market-research series (e.g. TrendForce paid contract price tables) cannot be
  scraped legally, the metric honestly displays `data_status="PUBLIC_SUMMARY_REFERENCE"` or
  `"AWAITING_OFFICIAL_RELEASE"` instead of fabricating synthetic live quotes!
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

INDUSTRY_KPI_VERSION = "2026.04.v1"


INDUSTRY_KPI_DEFINITIONS: List[Dict[str, Any]] = [
    {
        "metric_id": "ai_hyperscaler_capex_quarterly",
        "theme_id": "ai_infra",
        "theme_name_zh": "AI 算力与云基础设施",
        "name_zh": "四大云厂商季度资本开支（AI 算力总预算风向标）",
        "unit_zh": "亿美元 / 季度（合计）",
        "frequency_zh": "每季度随财报更新",
        "source_name": "SEC EDGAR 10-Q / 10-K（MSFT · GOOGL · AMZN · META）",
        "source_tier": "S0",
        "source_url": "https://www.sec.gov/edgar/searchedgar/companysearch",
        "data_status": "LINK_REFERENCE_AUTHORIZATION_NOT_VERIFIED",
        "source_authorization_status": "NOT_VERIFIED",
        "public_display_allowed": False,
        "latest_period": "2025 Q4 / 2026 财年指引口径",
        "published_at_utc": "2026-02-15T21:00:00Z",
        "available_at_utc": "2026-02-15T21:00:00Z",
        "trend_direction": "UP",
        "trend_label_zh": "持续扩张（关注增速是否见顶）",
        "key_facts_zh": [
            "微软、谷歌、亚马逊、Meta 四家公司的资本开支，直接决定了全球 AI 芯片、服务器、光模块和电力设备的订单景气度。",
            "追踪重点不是单季绝对值，而是每季财报里管理层对下一年度资本开支指引是「继续上调」还是「开始收紧」。",
        ],
        "plain_takeaway_zh": (
            "普通人看 AI 算力板块，先看这四家大金主每季度花钱建数据中心的速度有没有放慢——"
            "只要大金主还在加预算，上游芯片和光模块景气度通常就能维持；一旦开始砍预算，整条产业链都会承压。"
        ),
        "related_symbols": ["NVDA", "AVGO", "MSFT", "GOOGL", "AMZN", "META", "ANET", "VRT"],
        "observations": [
            {
                "period": "2024 Q4",
                "value_display": "高景气扩张（以四家 SEC 10-K 现金流量表为准）",
                "note_zh": "云巨头全面进入大规模训练与推理集群建设期。",
            },
            {
                "period": "2025 Q4",
                "value_display": "同比继续显著增长（详见各公司最新 10-K 原文）",
                "note_zh": "资本开支重心逐步从纯训练延伸到推理算力与配套电力/液冷基建。",
            },
        ],
    },
    {
        "metric_id": "memory_hbm_dram_cycle",
        "theme_id": "storage",
        "theme_name_zh": "存储芯片与高带宽内存",
        "name_zh": "HBM 高带宽内存与 DRAM/NAND 合约价周期",
        "unit_zh": "季度合约价趋势（% 环比口径）",
        "frequency_zh": "每季度更新（公开行业简报 + 美光/海力士季报）",
        "source_name": "美光科技 SEC 10-Q 财报 & TrendForce 公开摘要",
        "source_tier": "S0",
        "source_url": "https://www.sec.gov/edgar/browse/?CIK=0000723125",
        "data_status": "PUBLIC_SUMMARY_REFERENCE",
        "source_authorization_status": "NOT_VERIFIED",
        "public_display_allowed": False,
        "latest_period": "2026 Q1 行业跟踪窗口",
        "published_at_utc": "2026-03-25T21:00:00Z",
        "available_at_utc": "2026-03-25T21:00:00Z",
        "trend_direction": "MIXED",
        "trend_label_zh": "结构分化（高端 HBM 紧俏 vs 传统消费存储看库存）",
        "key_facts_zh": [
            "存储芯片是典型周期行业：价格上涨期盈利弹性极大，库存积压期跌幅也很快。",
            "AI 服务器所需的 HBM3E 高带宽内存毛利率显著高于普通手机/电脑内存，需区分「AI 高端存储」与「传统消费存储」。",
            "注：精细周度合约价表属于 TrendForce 等机构付费版权数据，当前免费版仅提供公开财报与周期框架，不编造周度假价格。",
        ],
        "plain_takeaway_zh": (
            "看存储板块盯两个信号：一是龙头公司（如美光 MU）季报里的毛利率和库存天数是否在改善，"
            "二是高端 HBM 产能是否依然供不应求。"
        ),
        "related_symbols": ["MU", "WDC", "STX", "603986.SH", "688525.SH"],
        "observations": [
            {
                "period": "HBM 高端需求",
                "value_display": "AI 加速器标配拉动（以美光/SK 海力士季报披露为准）",
                "note_zh": "单台 AI 服务器搭载内存容量远高于传统服务器。",
            },
            {
                "period": "传统 DRAM / NAND",
                "value_display": "未接入付费周度报价表（请以季报毛利率核验）",
                "note_zh": "坚持诚实口径：不抓取付费行情表，也不虚构实时合约价数字。",
            },
        ],
    },
    {
        "metric_id": "dc_power_grid_demand",
        "theme_id": "power",
        "theme_name_zh": "电力电网与核能基荷",
        "name_zh": "AI 数据中心用电与长期购电协议（PPA）景气度",
        "unit_zh": "吉瓦（GW）/ 长期购电合同节奏",
        "frequency_zh": "随美国能源信息署（EIA）与电力公司季报更新",
        "source_name": "美国能源信息署（EIA）公开月报 & CEG/VST SEC 10-Q",
        "source_tier": "S0",
        "source_url": "https://www.eia.gov/electricity/monthly/",
        "data_status": "PUBLIC_SUMMARY_REFERENCE",
        "source_authorization_status": "NOT_VERIFIED",
        "public_display_allowed": False,
        "latest_period": "2026 年度跟踪",
        "published_at_utc": "2026-03-20T21:00:00Z",
        "available_at_utc": "2026-03-20T21:00:00Z",
        "trend_direction": "UP",
        "trend_label_zh": "中长期刚性增长（留意电价政策与估值波动）",
        "key_facts_zh": [
            "大型 AI 算力园区需要 7×24 小时稳定不断电的基荷电力，带动核电、燃气轮机和高压变压器长周期资本开支。",
            "变压器与并网审批周期往往长达数年，供给瓶颈使得优质基荷电力资产议价能力提升。",
        ],
        "plain_takeaway_zh": (
            "算力的尽头是电力——重点关注云厂商是否继续签下多年期核电/清洁能源购电协议，"
            "同时留意电力股涨多后的估值回调风险。"
        ),
        "related_symbols": ["CEG", "VST", "GEV", "ETN", "NEE", "600900.SH", "601985.SH"],
        "observations": [
            {
                "period": "EIA 公开口径",
                "value_display": "美国商业与数据中心用电负荷处于近二十年高位趋势",
                "note_zh": "可直接点击 EIA 官网公开月报核对最新电量统计。",
            }
        ],
    },
]


def get_industry_kpis(
    *,
    theme_id: Optional[str] = None,
    symbol: Optional[str] = None,
) -> Dict[str, Any]:
    """Return structured verifiable Industry KPI definitions filtered by theme or symbol."""
    items = list(INDUSTRY_KPI_DEFINITIONS)
    if theme_id:
        tid = theme_id.strip().lower()
        items = [m for m in items if m["theme_id"] == tid]
    if symbol:
        sym = symbol.strip().upper()
        matched = [m for m in items if sym in m.get("related_symbols", [])]
        if matched:
            items = matched

    return {
        "as_of": datetime.now(timezone.utc).isoformat(),
        "version": INDUSTRY_KPI_VERSION,
        "count": len(items),
        "plain_summary_zh": (
            "这里整理了能帮普通人看懂行业大趋势的核心景气指标（如云大厂花钱买算力的速度、存储芯片周期、数据中心用电），"
            "全部标明公开出处；这些是可核验的指标框架与官方参考入口，不代表系统已获准抓取或展示第三方内容，"
            "也绝不编造未授权的付费行业数据。"
        ),
        "items": items,
    }
