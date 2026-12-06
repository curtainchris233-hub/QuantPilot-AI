"""Unified Data Source Capability, Entitlement & Honesty Registry (`v4.6.0` · I01–I02).

Classifies every active and planned market/intelligence data source into four clear tiers:
- ``S0``: Official public filings, regulators, central banks, and exchange calendars
  (SEC EDGAR, Federal Reserve H.15, FINRA public files, CNINFO/HKEXnews links).
- ``S1``: User-authorized broker/exchange credentials (only active when user configures them).
- ``S2``: Free public research feeds (Yahoo Finance, Tencent quotes, Nasdaq public summary,
  CBOE CDN, OKX/Binance public spot, Stooq archive).
- ``S3``: Observation-only / user-imported local files (strictly isolated from formal signals).

Also explicitly declares high-cost licensed feeds (OPRA live options flow, SIP tick orderflow,
real-time dark pool prints, institutional analyst consensus) as ``UNAVAILABLE`` when not
subscribed so the UI explains honestly in plain Chinese what is free vs not subscribed,
and never fabricates missing data.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

SOURCE_TIER_META: Dict[str, Dict[str, str]] = {
    "S0": {
        "code": "S0",
        "label_zh": "官方权威公开源",
        "plain_desc_zh": "来自证监会、央行、交易所或监管机构的免费公开披露，最适合用来查财报和公告原文。",
    },
    "S1": {
        "code": "S1",
        "label_zh": "你自行授权的券商/接口",
        "plain_desc_zh": "需要你在设置里填入自己的账号或密钥才会启用，不填也能正常免费研究。",
    },
    "S2": {
        "code": "S2",
        "label_zh": "免费公开行情研究源",
        "plain_desc_zh": "零门槛免费可用的公开行情与新闻接口，可能有轻微延迟，适合日常看盘和研究。",
    },
    "S3": {
        "code": "S3",
        "label_zh": "本地上传 / 观察辅助源",
        "plain_desc_zh": "你自己上传的表格或仅作观察提醒的辅助数据，系统不会拿它直接发正式交易信号。",
    },
}


def _env_present(name: str) -> bool:
    return bool((os.getenv(name) or "").strip())


def get_source_registry_entries() -> List[Dict[str, Any]]:
    """Return authoritative static + env-aware data source capability definitions."""
    finnhub_ready = _env_present("FINNHUB_API_KEYS") or _env_present("FINNHUB_API_KEY")
    fred_ready = _env_present("FRED_API_KEY")
    polygon_ready = _env_present("POLYGON_API_KEY")
    fmp_ready = _env_present("FMP_API_KEY")
    av_ready = _env_present("ALPHA_VANTAGE_API_KEY")
    alpaca_ready = _env_present("ALPACA_API_KEY") and _env_present("ALPACA_API_SECRET")
    any_optional_key = bool(
        finnhub_ready or fred_ready or polygon_ready or fmp_ready or av_ready or alpaca_ready
    )

    return [
        # ---- S0 Official Free Public Sources ----
        {
            "source_id": "sec_edgar",
            "name_zh": "美国证监会官方公告与财报库（SEC EDGAR）",
            "tier": "S0",
            "tier_label_zh": SOURCE_TIER_META["S0"]["label_zh"],
            "entitlement": "FREE_PUBLIC",
            "configured": True,
            "available": True,
            "markets": ["US"],
            "market_labels_zh": ["美股"],
            "delay_label_zh": "官方披露后同步（无需付费）",
            "capabilities_zh": ["年报/季报（10-K / 10-Q）", "重大事项公告（8-K）", "高管增减持记录（Form 4）"],
            "plain_summary_zh": "免费直连美国证监会官方数据库，查美股财报原文和高管是否真金白银买卖。",
            "limitations_zh": "仅覆盖在美上市或提交 SEC 报表的公司；不含付费分析师盈利预测。",
            "formal_signal_eligible": True,
        },
        {
            "source_id": "federal_reserve_h15",
            "name_zh": "美联储官方利率与宏观经济指标（Fed H.15 / SOFR / FRED）",
            "tier": "S0",
            "tier_label_zh": SOURCE_TIER_META["S0"]["label_zh"],
            "entitlement": "FREE_PUBLIC",
            "configured": True,
            "available": True,
            "markets": ["MACRO"],
            "market_labels_zh": ["宏观利率", "通胀就业"],
            "delay_label_zh": "官方按工作日/月度公布",
            "capabilities_zh": ["美债收益率曲线", "10年-2年利差与 SOFR", "美国 CPI 通胀与失业率/非农就业"],
            "plain_summary_zh": "直接读取美联储 H.15、NY Fed 与 FRED 官方公开数据，实时跟踪利率、通胀与就业周期。",
            "limitations_zh": "宏观通胀与就业指标按官方月度周期发布，非秒级变动。",
            "formal_signal_eligible": True,
        },
        {
            "source_id": "finra_public_short_ats",
            "name_zh": "FINRA 官方做空仓位与场外周报口径",
            "tier": "S0",
            "tier_label_zh": SOURCE_TIER_META["S0"]["label_zh"],
            "entitlement": "FREE_PUBLIC",
            "configured": True,
            "available": True,
            "markets": ["US"],
            "market_labels_zh": ["美股"],
            "delay_label_zh": "做空总仓位每半月公布；场外交易周报固定延迟 2–4 周",
            "capabilities_zh": ["区分做空总仓位与当日卖空占比", "场外周报滞后复盘说明"],
            "plain_summary_zh": "严格按美国金融业监管局官方定义展示，绝不把延迟周报冒充成“实时暗池大单”。",
            "limitations_zh": "ATS 场外周报天然延迟 2–4 周，仅适合复盘参考。",
            "formal_signal_eligible": False,
        },
        {
            "source_id": "bls_official_macro",
            "name_zh": "美国劳工部官方宏观就业与通胀统计（BLS / ETA）",
            "tier": "S0",
            "tier_label_zh": SOURCE_TIER_META["S0"]["label_zh"],
            "entitlement": "FREE_PUBLIC",
            "configured": True,
            "available": True,
            "markets": ["US", "MACRO"],
            "market_labels_zh": ["美股", "宏观就业通胀"],
            "delay_label_zh": "官方按月/周定时发布（含官方发布日程）",
            "capabilities_zh": ["非农就业与失业率", "CPI / 核心 CPI / PPI 通胀", "官方发布日历与黑窗校验"],
            "plain_summary_zh": "直连美国劳工统计局官方接口，严格遵守每日 25 次限额并保留官方取数署名。",
            "limitations_zh": "每日最多 25 次实时拉取，系统内置 1 小时本地缓存避免触碰限额。",
            "formal_signal_eligible": True,
        },
        {
            "source_id": "bis_ecb_global_rates",
            "name_zh": "全球央行政策利率与欧洲央行汇率（BIS / ECB 官方统计）",
            "tier": "S0",
            "tier_label_zh": SOURCE_TIER_META["S0"]["label_zh"],
            "entitlement": "FREE_PUBLIC",
            "configured": True,
            "available": True,
            "markets": ["MACRO"],
            "market_labels_zh": ["全球利率", "外汇宏观"],
            "delay_label_zh": "官方按工作日/调息日公开",
            "capabilities_zh": ["38+ 经济体央行政策利率（BIS）", "ECB 三大关键利率与欧元参考汇率"],
            "plain_summary_zh": "直连国际清算银行与欧洲央行官方统计接口，保留原始口径与出处署名。",
            "limitations_zh": "部分经济体在 BIS 统计中存在数个工作日滞后，以返回日期为准。",
            "formal_signal_eligible": True,
        },
        {
            "source_id": "eia_weekly_energy",
            "name_zh": "美国能源信息署周度原油与天然气库存（EIA WPSR / WNGSR）",
            "tier": "S0",
            "tier_label_zh": SOURCE_TIER_META["S0"]["label_zh"],
            "entitlement": "FREE_PUBLIC",
            "configured": True,
            "available": True,
            "markets": ["MACRO", "US"],
            "market_labels_zh": ["能源商品", "宏观库存"],
            "delay_label_zh": "每周三石油库存 / 每周四天然气储量官方公布",
            "capabilities_zh": ["商业原油与战略储备周度变化", "美国本土天然气储量与五年均值对比", "WTI/布伦特/Henry Hub 研究参考现货价"],
            "plain_summary_zh": "免费直连美国能源信息署周报数据，追踪能源供需周期变化。",
            "limitations_zh": "周度库存为官方公共域；现货日价含第三方转载口径，仅供个人研究参考。",
            "formal_signal_eligible": True,
        },
        {
            "source_id": "twse_tpex_openapi",
            "name_zh": "台湾证交所与柜买中心官方开放接口（TWSE / TPEx OpenAPI）",
            "tier": "S0",
            "tier_label_zh": SOURCE_TIER_META["S0"]["label_zh"],
            "entitlement": "FREE_PUBLIC",
            "configured": True,
            "available": True,
            "markets": ["TW"],
            "market_labels_zh": ["台股"],
            "delay_label_zh": "官方最新交易日收盘快照（10 分钟缓存复用）",
            "capabilities_zh": ["上市/上柜最新收盘行情", "本益比 / 股价净值比 / 殖利率估值快照"],
            "plain_summary_zh": "直连台湾证券交易所与证券柜台买卖中心官方 OpenAPI，自动转换民国纪年并保留来源标注。",
            "limitations_zh": "仅含最新一个交易日快照，不包含历史逐日 K 线。",
            "formal_signal_eligible": False,
        },
        {
            "source_id": "cn_hk_official_disclosures",
            "name_zh": "A 股巨潮资讯 / 港股披露易官方入口",
            "tier": "S0",
            "tier_label_zh": SOURCE_TIER_META["S0"]["label_zh"],
            "entitlement": "FREE_PUBLIC",
            "configured": True,
            "available": True,
            "markets": ["CN", "HK"],
            "market_labels_zh": ["A 股", "港股"],
            "delay_label_zh": "直达交易所法定披露页",
            "capabilities_zh": ["直达法定公告原文", "财报与增减持官方检索"],
            "plain_summary_zh": "为 A 股和港股提供一键直达官方披露网站的链接，方便核对公告原文，不搬运付费版权内容。",
            "limitations_zh": "需要点开官方链接阅读完整 PDF 公告。",
            "formal_signal_eligible": False,
        },
        # ---- S2 Free Public Research Feeds ----
        {
            "source_id": "yahoo_finance",
            "name_zh": "跨市场免费行情与历史 K 线（Yahoo / Nasdaq / CBOE）",
            "tier": "S2",
            "tier_label_zh": SOURCE_TIER_META["S2"]["label_zh"],
            "entitlement": "FREE_PUBLIC",
            "configured": True,
            "available": True,
            "markets": ["US", "HK", "CN", "MACRO"],
            "market_labels_zh": ["美股", "港股", "A 股", "全球指数"],
            "delay_label_zh": "日线复权完整，盘中可能延迟约 15 分钟",
            "capabilities_zh": ["跨市场日线/周线/月线及分钟线", "板块与主题强弱计算", "财报日期与期权链快照"],
            "plain_summary_zh": "最省心的免费跨市场数据源，覆盖美股、港股、A 股及主要指数，支持前复权与异常校验。",
            "limitations_zh": "属于免费公开行情，不保证毫秒级成交价；网络波动时会自动切换备用源。",
            "formal_signal_eligible": True,
        },
        {
            "source_id": "tencent_cn_hk",
            "name_zh": "A 股与港股实时行情（腾讯公开行情）",
            "tier": "S2",
            "tier_label_zh": SOURCE_TIER_META["S2"]["label_zh"],
            "entitlement": "FREE_PUBLIC",
            "configured": True,
            "available": True,
            "markets": ["CN", "HK"],
            "market_labels_zh": ["A 股", "港股"],
            "delay_label_zh": "盘中准实时（秒级刷新）",
            "capabilities_zh": ["A/H 盘中报价", "前复权日线", "市盈率/市净率/市值补全"],
            "plain_summary_zh": "针对 A 股和港股优化的免费行情源，自动换算手数与涨跌停口径。",
            "limitations_zh": "仅含公开盘口与日线，不含付费 Level-2 逐笔大单。",
            "formal_signal_eligible": True,
        },
        {
            "source_id": "cboe_public_vol_options",
            "name_zh": "CBOE 公开波动率期限结构与延迟期权链",
            "tier": "S2",
            "tier_label_zh": SOURCE_TIER_META["S2"]["label_zh"],
            "entitlement": "FREE_PUBLIC",
            "configured": True,
            "available": True,
            "markets": ["US", "MACRO"],
            "market_labels_zh": ["美股期权", "波动率指数"],
            "delay_label_zh": "公开延迟 15 分钟 / 日频收盘更新",
            "capabilities_zh": ["VIX9D~VIX1Y 期限结构与升贴水判定", "美股延迟全链 Greeks 与期权主力墙"],
            "plain_summary_zh": "直接读取 CBOE 公开 CDN 指数与延迟期权快照，用于辅助判断市场恐慌结构与期权压力位。",
            "limitations_zh": "属于延迟公开快照，非实时付费 OPRA 逐笔期权扫单。",
            "formal_signal_eligible": True,
        },
        {
            "source_id": "toolkits_v2_research_pack",
            "name_zh": "本地研究免费多源增强包（新浪 / 腾讯三入口 / 通达信 / 巨潮 / 财联社 / 见闻 / 东财）",
            "tier": "S2",
            "tier_label_zh": SOURCE_TIER_META["S2"]["label_zh"],
            "entitlement": "FREE_PUBLIC",
            "configured": True,
            "available": True,
            "markets": ["CN", "HK", "US", "MACRO"],
            "market_labels_zh": ["A 股", "港股", "美股", "宏观快讯"],
            "delay_label_zh": "本机个人研究启用，按源串行限速与盘后单次归档",
            "capabilities_zh": [
                "A/H/美多源行情与真实成交额/换手率",
                "通达信盘后包与新浪 ETF/正股精确复权",
                "A 股当日逐笔对账与巨潮/财联社/见闻公告快讯",
                "A 股涨跌停四池情绪、全市场龙虎榜、可转债溢价率、国内期货/黄金现货及沪深互动问答",
            ],
            "plain_summary_zh": "专为本地研究工作站设计的免密钥增强源，覆盖 A 股科创板成交量修正、北交所盘后包与中文公告快讯。",
            "limitations_zh": "仅限个人本地研究环境使用，不用于公网多用户商用再分发。",
            "formal_signal_eligible": False,
        },
        {
            "source_id": "crypto_spot_public",
            "name_zh": "主流加密现货公开行情（OKX / Binance 公开接口）",
            "tier": "S2",
            "tier_label_zh": SOURCE_TIER_META["S2"]["label_zh"],
            "entitlement": "FREE_PUBLIC",
            "configured": True,
            "available": True,
            "markets": ["CRYPTO"],
            "market_labels_zh": ["加密现货"],
            "delay_label_zh": "7×24 小时实时公开报价",
            "capabilities_zh": ["现货实时价", "日线/4小时/1小时/分钟级 K 线", "现货成交量异动"],
            "plain_summary_zh": "免密钥读取主流加密现货公开行情，只做现货研究与风控，不支持高杠杆合约实盘。",
            "limitations_zh": "只读公开行情，不连接任何实盘资金钱包或私钥。",
            "formal_signal_eligible": True,
        },
        # ---- S1 Optional User-Authorized Feeds ----
        {
            "source_id": "user_broker_optional",
            "name_zh": "可选增强密钥（Polygon / FMP / Alpha Vantage / Finnhub / FRED）",
            "tier": "S1",
            "tier_label_zh": SOURCE_TIER_META["S1"]["label_zh"],
            "entitlement": "USER_KEY_OPTIONAL",
            "configured": any_optional_key,
            "available": any_optional_key,
            "markets": ["US", "MACRO"],
            "market_labels_zh": ["美股", "宏观"],
            "delay_label_zh": "取决于你自己填入的接口套餐",
            "capabilities_zh": ["可选机构级美股报价与分钟线", "可选 FMP 财报比率与估值补全", "可选 FRED 官方 API 序列"],
            "plain_summary_zh": (
                "检测到你已配置部分可选增强密钥，系统会在需要时自动作为备用/增强源接入。"
                if any_optional_key
                else "完全可选——不填也能免费使用全部核心看盘、研究和回测功能。"
            ),
            "limitations_zh": "密钥仅保存在你的本地或安全服务端，不会暴露给浏览器。",
            "formal_signal_eligible": True,
        },
        # ---- S3 User Imported Local Files ----
        {
            "source_id": "USER_IMPORTED",
            "name_zh": "你自己上传的本地行情表格（CSV / Parquet）",
            "tier": "S3",
            "tier_label_zh": SOURCE_TIER_META["S3"]["label_zh"],
            "entitlement": "LOCAL_ONLY",
            "configured": True,
            "available": True,
            "markets": ["US", "CN", "HK", "CRYPTO"],
            "market_labels_zh": ["任意自备数据"],
            "delay_label_zh": "由你上传的文件内容决定",
            "capabilities_zh": ["本地回测与参数研究", "无损导出备份"],
            "plain_summary_zh": "仅限你自己在本地研究使用，系统会严格隔离，不会拿它混进正式买卖信号。",
            "limitations_zh": "不能直接晋升为云端正式交易策略，避免不可复现数据误导交易。",
            "formal_signal_eligible": False,
        },
        # ---- Explicitly Unlicensed Paid Feeds (HONEST UNAVAILABLE) ----
        {
            "source_id": "opra_live_options_flow",
            "name_zh": "美股实时期权扫单流（OPRA 付费专业源）",
            "tier": "S1",
            "tier_label_zh": "未接入的付费专业源",
            "entitlement": "UNAVAILABLE",
            "configured": False,
            "available": False,
            "markets": ["US"],
            "market_labels_zh": ["美股期权"],
            "delay_label_zh": "当前未接入（需商业 OPRA 订阅）",
            "capabilities_zh": ["逐笔期权扫单", "实时隐含波动率曲面"],
            "plain_summary_zh": "这是需要高额月费的交易所专业期权流数据。目前免费版未接入，因此系统只展示公开期权链快照，绝不编造“实时期权大单”。",
            "limitations_zh": "未订阅付费源时保持诚实关闭状态。",
            "formal_signal_eligible": False,
        },
        {
            "source_id": "sip_tick_orderflow",
            "name_zh": "逐笔成交与实时暗池大单（SIP / L2 付费源）",
            "tier": "S1",
            "tier_label_zh": "未接入的付费专业源",
            "entitlement": "UNAVAILABLE",
            "configured": polygon_ready,
            "available": False,
            "markets": ["US", "CN", "HK"],
            "market_labels_zh": ["美股", "A 股", "港股"],
            "delay_label_zh": "当前未接入（需付费逐笔行情授权）",
            "capabilities_zh": ["实时大单净流入", "真实逐笔挂单簿", "实时暗池成交"],
            "plain_summary_zh": "真实“主力资金净流入”和“实时暗池”必须购买交易所逐笔授权。我们坚持不拿普通 K 线冒充“实时主力大单”，当前用成交量倍率（放量/缩量）做透明替代。",
            "limitations_zh": "未订阅付费逐笔源时，一律明确标注为“仅参考成交量变化”，绝不误导。",
            "formal_signal_eligible": False,
        },
        {
            "source_id": "institutional_analyst_consensus",
            "name_zh": "华尔街分析师一致预期与盈利预测库（付费源）",
            "tier": "S1",
            "tier_label_zh": "未接入的付费专业源",
            "entitlement": "UNAVAILABLE",
            "configured": False,
            "available": False,
            "markets": ["US", "HK", "CN"],
            "market_labels_zh": ["美股", "港股", "A 股"],
            "delay_label_zh": "当前未接入（需商业一致预期授权）",
            "capabilities_zh": ["机构一致目标价", "季度 EPS 一致预期修正"],
            "plain_summary_zh": "机构一致预期通常属于付费版权数据。未接入时系统不会自己编造“一致目标价”，而是直接展示官方历史财报与估值区间。",
            "limitations_zh": "在接入正规授权前，一致预期字段统一显示“暂未接入”。",
            "formal_signal_eligible": False,
        },
    ]


def build_data_source_catalog_report(gateway_health: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Assemble the complete user-facing data transparency & entitlement report."""
    entries = get_source_registry_entries()
    free_active = [e for e in entries if e["available"] and e["entitlement"] in ("FREE_PUBLIC", "LOCAL_ONLY")]
    optional_keys = [e for e in entries if e["entitlement"] == "USER_KEY_OPTIONAL"]
    unlicensed_paid = [e for e in entries if e["entitlement"] == "UNAVAILABLE"]

    return {
        "as_of": datetime.now(timezone.utc).isoformat(),
        "tiers": list(SOURCE_TIER_META.values()),
        "summary_zh": (
            f"当前共有 {len(free_active)} 类免费/本地数据源可直接正常使用；"
            f"另有 {len(unlicensed_paid)} 类高价付费专业数据未接入，系统已如实标注，绝不编造虚假数据。"
        ),
        "honesty_pledge_zh": (
            "透明承诺：所有行情与公告都写明来源和更新时间；没有付费授权的“实时暗池、逐笔主力大单、分析师目标价”"
            "一律如实显示暂未接入，绝不用猜测数字冒充真实数据。"
        ),
        "counts": {
            "total": len(entries),
            "free_active": len(free_active),
            "optional_configured": sum(1 for e in optional_keys if e["configured"]),
            "unlicensed_paid": len(unlicensed_paid),
        },
        "sources": entries,
        "live_provider_health": gateway_health or {},
    }
