"""Unified data-source capability and authorization transparency registry.

Source availability, transport configuration, authentication and legal data-use
authorization are separate facts.  A reachable public URL, a configured adapter or
an API key never grants the right to display, redistribute or use data in production.

The registry therefore attaches policy-backed authorization metadata to every
user-visible source.  Remote sources that are ``PROHIBITED`` or ``NOT_VERIFIED``
are never presented as usable, live or authorized.  User-imported local files are
private and are omitted from anonymous responses unless the caller explicitly has
owner/admin access.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from data_gateway.access_policy import (
    AuthorizationStatus,
    get_upstream_source_policy,
)
from data_gateway.source_guard import provider_authorization_summary

SOURCE_TIER_META: Dict[str, Dict[str, str]] = {
    "S0": {
        "code": "S0",
        "label_zh": "官方披露入口（展示授权仍需核验）",
        "plain_desc_zh": "来自监管机构或交易所的官方页面。官方公开不等于本系统已获准抓取、缓存或公开展示其数据。",
    },
    "S1": {
        "code": "S1",
        "label_zh": "可选密钥 / 商业接口",
        "plain_desc_zh": "填写密钥只代表完成接口配置，不代表数据使用、再分发或公开展示授权已经核验。",
    },
    "S2": {
        "code": "S2",
        "label_zh": "公开接口研究源（授权待核验）",
        "plain_desc_zh": "公开网页或接口通常有访问条款；在逐项授权核验前，只能按研究环境的受限策略使用。",
    },
    "S3": {
        "code": "S3",
        "label_zh": "本地上传 / 观察辅助源",
        "plain_desc_zh": "你自己上传的表格仅供本人研究，不会被匿名接口读取，也不会直接生成正式交易信号。",
    },
}

ACCESS_SCOPE_META: Dict[str, Dict[str, str]] = {
    "PUBLIC_DISPLAY": {
        "code": "PUBLIC_DISPLAY",
        "label_zh": "公开展示已授权",
        "plain_desc_zh": "只有明确登记的逐能力授权，才允许在生产页面展示。",
    },
    "RESEARCH_ONLY": {
        "code": "RESEARCH_ONLY",
        "label_zh": "仅研究环境受限使用",
        "plain_desc_zh": "数据授权尚未核验，只能在研究策略允许的范围内使用，不能公开展示。",
    },
    "PROHIBITED": {
        "code": "PROHIBITED",
        "label_zh": "明确禁止使用",
        "plain_desc_zh": "上游条款明确禁止未经许可的自动抓取或使用，系统不得联网请求或展示。",
    },
    "EXTERNAL_LINK_ONLY": {
        "code": "EXTERNAL_LINK_ONLY",
        "label_zh": "仅提供官方外链",
        "plain_desc_zh": "系统只提供官方页面入口，不在站内复制、缓存或展示数据。",
    },
    "OPTIONAL_UNVERIFIED": {
        "code": "OPTIONAL_UNVERIFIED",
        "label_zh": "可选密钥，授权未核验",
        "plain_desc_zh": "是否配置密钥与是否获准使用数据相互独立。",
    },
    "NOT_REGISTERED": {
        "code": "NOT_REGISTERED",
        "label_zh": "未登记授权",
        "plain_desc_zh": "尚未登记逐能力授权，默认拒绝联网请求和公开展示。",
    },
    "LOCAL_PRIVATE": {
        "code": "LOCAL_PRIVATE",
        "label_zh": "仅管理员 / 本机可见",
        "plain_desc_zh": "仅本人研究使用；匿名接口不会返回该来源或任何导入元数据。",
    },
    "UNLICENSED": {
        "code": "UNLICENSED",
        "label_zh": "未接入付费源",
        "plain_desc_zh": "未订阅或未接入，系统不会生成替代数字。",
    },
}

_AUTHORIZATION_LABELS_ZH: Dict[str, str] = {
    AuthorizationStatus.VERIFIED_PUBLIC.value: "公开展示已授权",
    AuthorizationStatus.LICENSED.value: "商业授权已登记",
    AuthorizationStatus.USER_AUTHORIZED.value: "用户授权已登记",
    AuthorizationStatus.NOT_VERIFIED.value: "授权未核验",
    AuthorizationStatus.PROHIBITED.value: "禁止使用",
    "UNREGISTERED": "未登记授权",
    "LOCAL_PRIVATE": "仅管理员 / 本机可见",
    "UNAVAILABLE": "未接入",
}

_DISPLAY_ALLOWED_STATUSES = {
    AuthorizationStatus.VERIFIED_PUBLIC,
    AuthorizationStatus.LICENSED,
    AuthorizationStatus.USER_AUTHORIZED,
}

_SOURCE_ACCESS_BINDINGS: Dict[str, tuple[tuple[str, str], ...]] = {
    "sec_edgar": (("global_stock_data", "sec_edgar"),),
    "federal_reserve_h15": (("global_stock_data", "us_macro"),),
    "yahoo_finance": (
        ("global_stock_data", "us_hk_bars"),
        ("legacy_public_feeds", "market_bars"),
        ("legacy_public_feeds", "market_quotes"),
    ),
    "tencent_cn_hk": (
        ("a_stock_data", "a_quote"),
        ("a_stock_data", "a_bars"),
        ("global_stock_data", "hk_quote"),
    ),
    "crypto_spot_public": (
        ("legacy_public_feeds", "market_bars"),
        ("legacy_public_feeds", "market_quotes"),
    ),
}

_OPTIONAL_SOURCE_IDS = {"user_broker_optional"}
_EXTERNAL_LINK_SOURCE_IDS = {"cn_hk_official_disclosures"}
_UNAVAILABLE_SOURCE_IDS = {
    "opra_live_options_flow",
    "sip_tick_orderflow",
    "institutional_analyst_consensus",
}


def _env_present(name: str) -> bool:
    return bool((os.getenv(name) or "").strip())


def _authorization_snapshot(source_id: str) -> Dict[str, Any]:
    """Resolve one registry entry against the deny-by-default access policy."""
    if source_id == "USER_IMPORTED":
        return {
            "authorization_status": "LOCAL_PRIVATE",
            "authorization_label_zh": _AUTHORIZATION_LABELS_ZH["LOCAL_PRIVATE"],
            "authorization_note_zh": (
                "仅允许当前管理员或本机用户阅读；匿名接口不会返回该来源、"
                "数据集名称、标的列表、行数或更新时间。"
            ),
            "access_scope": "LOCAL_PRIVATE",
            "access_scope_label_zh": ACCESS_SCOPE_META["LOCAL_PRIVATE"]["label_zh"],
            "public_display_allowed": False,
            "research_network_allowed": True,
            "production_network_allowed": False,
            "fallback_allowed": False,
        }
    if source_id in _UNAVAILABLE_SOURCE_IDS:
        return {
            "authorization_status": "UNAVAILABLE",
            "authorization_label_zh": _AUTHORIZATION_LABELS_ZH["UNAVAILABLE"],
            "authorization_note_zh": "未订阅或未接入该付费专业源；系统不会生成替代数据。",
            "access_scope": "UNLICENSED",
            "access_scope_label_zh": ACCESS_SCOPE_META["UNLICENSED"]["label_zh"],
            "public_display_allowed": False,
            "research_network_allowed": False,
            "production_network_allowed": False,
            "fallback_allowed": False,
        }
    if source_id in _OPTIONAL_SOURCE_IDS:
        return {
            "authorization_status": AuthorizationStatus.NOT_VERIFIED.value,
            "authorization_label_zh": _AUTHORIZATION_LABELS_ZH[AuthorizationStatus.NOT_VERIFIED.value],
            "authorization_note_zh": (
                "密钥只证明接口已完成配置，不等同于数据使用或公开展示授权；"
                "核验前不得作为已授权来源展示。"
            ),
            "access_scope": "OPTIONAL_UNVERIFIED",
            "access_scope_label_zh": ACCESS_SCOPE_META["OPTIONAL_UNVERIFIED"]["label_zh"],
            "public_display_allowed": False,
            "research_network_allowed": False,
            "production_network_allowed": False,
            "fallback_allowed": False,
        }
    if source_id in _EXTERNAL_LINK_SOURCE_IDS:
        return {
            "authorization_status": AuthorizationStatus.NOT_VERIFIED.value,
            "authorization_label_zh": _AUTHORIZATION_LABELS_ZH[AuthorizationStatus.NOT_VERIFIED.value],
            "authorization_note_zh": (
                "仅提供官方披露网页入口；系统不搬运、缓存或公开展示其公告内容。"
            ),
            "access_scope": "EXTERNAL_LINK_ONLY",
            "access_scope_label_zh": ACCESS_SCOPE_META["EXTERNAL_LINK_ONLY"]["label_zh"],
            "public_display_allowed": False,
            "research_network_allowed": False,
            "production_network_allowed": False,
            "fallback_allowed": False,
        }

    bindings = _SOURCE_ACCESS_BINDINGS.get(source_id, ())
    capabilities = []
    for policy_source_id, capability_name in bindings:
        policy = get_upstream_source_policy(policy_source_id)
        capability = policy.capability(capability_name) if policy is not None else None
        if capability is not None:
            capabilities.append(capability)

    if not capabilities:
        return {
            "authorization_status": "UNREGISTERED",
            "authorization_label_zh": _AUTHORIZATION_LABELS_ZH["UNREGISTERED"],
            "authorization_note_zh": "该来源尚未登记逐能力授权，默认拒绝生产请求与公开展示。",
            "access_scope": "NOT_REGISTERED",
            "access_scope_label_zh": ACCESS_SCOPE_META["NOT_REGISTERED"]["label_zh"],
            "public_display_allowed": False,
            "research_network_allowed": False,
            "production_network_allowed": False,
            "fallback_allowed": False,
        }

    statuses = {item.data_authorization for item in capabilities}
    if AuthorizationStatus.PROHIBITED in statuses:
        status = AuthorizationStatus.PROHIBITED
        access_scope = "PROHIBITED"
        note = "来源中至少有一项被上游条款明确禁止；按最严格状态拒绝联网请求、公开展示和正式信号使用。"
    elif AuthorizationStatus.NOT_VERIFIED in statuses:
        status = AuthorizationStatus.NOT_VERIFIED
        access_scope = "RESEARCH_ONLY"
        note = "数据使用与再分发授权尚未核验；仅研究环境可按策略受限使用，不得公开展示或作为已授权实时数据。"
    elif statuses and statuses.issubset(_DISPLAY_ALLOWED_STATUSES):
        status = sorted(statuses, key=lambda item: item.value)[0]
        access_scope = "PUBLIC_DISPLAY"
        note = "该来源的逐能力数据显示授权已登记。"
    else:
        status = AuthorizationStatus.NOT_VERIFIED
        access_scope = "RESEARCH_ONLY"
        note = "授权状态不完整，按未核验处理，不得公开展示。"

    public_display_allowed = all(
        item.public_display_allowed
        and item.data_authorization in _DISPLAY_ALLOWED_STATUSES
        for item in capabilities
    )
    research_network_allowed = all(
        item.research_network_allowed
        and item.data_authorization is not AuthorizationStatus.PROHIBITED
        for item in capabilities
    )
    production_network_allowed = all(
        item.production_network_allowed
        and item.data_authorization in _DISPLAY_ALLOWED_STATUSES
        for item in capabilities
    )
    fallback_allowed = all(
        item.fallback_allowed
        and item.data_authorization in _DISPLAY_ALLOWED_STATUSES
        for item in capabilities
    )
    return {
        "authorization_status": status.value,
        "authorization_label_zh": _AUTHORIZATION_LABELS_ZH[status.value],
        "authorization_note_zh": note,
        "access_scope": access_scope,
        "access_scope_label_zh": ACCESS_SCOPE_META[access_scope]["label_zh"],
        "public_display_allowed": public_display_allowed,
        "research_network_allowed": research_network_allowed,
        "production_network_allowed": production_network_allowed,
        "fallback_allowed": fallback_allowed,
    }


def _normalize_registry_entry(entry: Dict[str, Any]) -> Dict[str, Any]:
    authorization = _authorization_snapshot(str(entry["source_id"]))
    normalized = {**entry, **authorization}
    normalized["available"] = bool(
        authorization["public_display_allowed"]
        or authorization["access_scope"] == "LOCAL_PRIVATE"
    )
    normalized["formal_signal_eligible"] = bool(
        authorization["public_display_allowed"]
        and entry.get("formal_signal_eligible", False)
    )
    return normalized


def _provider_health_summary(
    gateway_health: Optional[Dict[str, Any]],
    *,
    include_private: bool,
) -> Dict[str, Any]:
    providers = gateway_health.get("providers") if isinstance(gateway_health, dict) else None
    provider_rows = providers if isinstance(providers, list) else []
    if not include_private:
        status_counts: Dict[str, int] = {}
        for provider in provider_rows:
            if not isinstance(provider, dict):
                continue
            status = str(provider.get("runtime_status") or provider.get("status") or "UNKNOWN")
            status_counts[status] = status_counts.get(status, 0) + 1
        return {
            "scope": "anonymous_summary",
            "detail_visibility": "aggregate_only",
            "provider_count": len(provider_rows),
            "observed_provider_count": sum(
                count
                for status, count in status_counts.items()
                if status not in {"NOT_OBSERVED", "OPTIONAL_UNCONFIGURED", "UNCONFIGURED"}
            ),
            "connectivity_status_counts": dict(sorted(status_counts.items())),
            "note_zh": (
                "匿名视图只展示接口调用的聚合计数，不暴露提供方标识、"
                "逐项状态、最近同步时间或内部失败原因。"
            ),
        }

    sanitized = []
    for provider in provider_rows:
        if not isinstance(provider, dict):
            continue
        provider_id = str(provider.get("id") or "")
        policy_authorization = provider_authorization_summary(provider_id)
        authorization_status = provider.get("authorization_status")
        if authorization_status is None:
            authorization_status = policy_authorization["authorization_status"]
        public_display_allowed = provider.get("public_display_allowed")
        if public_display_allowed is None:
            public_display_allowed = policy_authorization["public_display_allowed"]
        sanitized.append(
            {
                "id": provider.get("id"),
                "connectivity_status": provider.get("runtime_status") or provider.get("status"),
                "last_attempt_at": provider.get("last_sync"),
                "authorization_status": authorization_status,
                "public_display_allowed": bool(public_display_allowed),
            }
        )
    return {
        "scope": "owner",
        "detail_visibility": "admin_or_local",
        "providers": sanitized,
        "note_zh": (
            "逐项状态只表示最近一次接口调用记录，不代表数据使用或公开展示授权；"
            "这里不包含用户导入数据集名称、标的、行数或更新时间。"
        ),
    }


def get_source_registry_entries(*, include_private: bool = False) -> List[Dict[str, Any]]:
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

    entries = [
        # ---- S0 Official Free Public Sources ----
        {
            "source_id": "sec_edgar",
            "name_zh": "美国证监会公开披露适配器（SEC EDGAR）",
            "tier": "S0",
            "tier_label_zh": SOURCE_TIER_META["S0"]["label_zh"],
            "entitlement": "PUBLIC_SOURCE",
            "configured": True,
            "available": False,
            "markets": ["US"],
            "market_labels_zh": ["美股"],
            "delay_label_zh": "数据使用与展示授权未核验",
            "capabilities_zh": ["10-K / 10-Q 披露字段", "8-K 披露字段", "Form 4 交易字段"],
            "plain_summary_zh": "已配置 SEC 官方披露适配器，但公开展示授权尚未核验；当前只能按研究环境策略受限使用，不能当作已授权或实时可用数据。",
            "limitations_zh": "授权未核验；不得进入生产公共页面或正式信号；公开页只保留官方入口链接。",
            "formal_signal_eligible": False,
        },
        {
            "source_id": "federal_reserve_h15",
            "name_zh": "美联储公开利率与宏观接口（H.15 / SOFR / FRED）",
            "tier": "S0",
            "tier_label_zh": SOURCE_TIER_META["S0"]["label_zh"],
            "entitlement": "PUBLIC_SOURCE",
            "configured": True,
            "available": False,
            "markets": ["MACRO"],
            "market_labels_zh": ["宏观利率", "通胀就业"],
            "delay_label_zh": "数据使用与展示授权未核验",
            "capabilities_zh": ["美债收益率曲线字段", "10年-2年利差与 SOFR 字段", "CPI、失业率与非农字段"],
            "plain_summary_zh": "已配置美联储与宏观公开接口，但授权核验尚未完成；数据不能被描述为已授权、实时或可直接公开展示。",
            "limitations_zh": "授权未核验；应按研究策略受限使用，并由管理流程另行确认披露范围。",
            "formal_signal_eligible": False,
        },
        {
            "source_id": "finra_public_short_ats",
            "name_zh": "FINRA 做空与场外口径（参考说明）",
            "tier": "S0",
            "tier_label_zh": SOURCE_TIER_META["S0"]["label_zh"],
            "entitlement": "PUBLIC_SOURCE",
            "configured": True,
            "available": False,
            "markets": ["US"],
            "market_labels_zh": ["美股"],
            "delay_label_zh": "授权未登记：仅保留术语与风险说明",
            "capabilities_zh": ["区分做空总仓位与当日卖空占比", "解释场外周报的 2–4 周滞后"],
            "plain_summary_zh": "当前只保留 FINRA 口径说明和官方参考入口，不宣称已接入或可公开展示未经核验的数据。",
            "limitations_zh": "未登记逐能力数据授权；任何具体数值缺失时保持空值。",
            "formal_signal_eligible": False,
        },
        {
            "source_id": "cn_hk_official_disclosures",
            "name_zh": "A 股巨潮资讯 / 港股披露易官方入口",
            "tier": "S0",
            "tier_label_zh": SOURCE_TIER_META["S0"]["label_zh"],
            "entitlement": "PUBLIC_SOURCE",
            "configured": True,
            "available": False,
            "markets": ["CN", "HK"],
            "market_labels_zh": ["A 股", "港股"],
            "delay_label_zh": "直达交易所法定披露页",
            "capabilities_zh": ["直达法定公告原文", "财报与增减持官方检索"],
            "plain_summary_zh": "为 A 股和港股提供一键直达官方披露网站的链接；这不等同于系统已获准转载、缓存或展示公告内容。",
            "limitations_zh": "仅官方外链模式，需点开官方页面阅读完整公告。",
            "formal_signal_eligible": False,
        },
        # ---- S2 Free Public Research Feeds ----
        {
            "source_id": "yahoo_finance",
            "name_zh": "跨市场行情研究适配器（Yahoo / Nasdaq / CBOE）",
            "tier": "S2",
            "tier_label_zh": SOURCE_TIER_META["S2"]["label_zh"],
            "entitlement": "PUBLIC_SOURCE",
            "configured": True,
            "available": False,
            "markets": ["US", "HK", "CN", "MACRO"],
            "market_labels_zh": ["美股", "港股", "A 股", "全球指数"],
            "delay_label_zh": "Yahoo 明确禁止：不得请求或展示",
            "capabilities_zh": ["日线与分钟线字段定义", "板块强弱字段定义", "期权链字段定义"],
            "plain_summary_zh": "该组适配器包含被上游条款明确禁止的 Yahoo 行情链路；不能把连通、免密钥或历史缓存写成已授权可用。",
            "limitations_zh": "策略状态为 PROHIBITED：不得发起自动抓取、不得公开展示、不得用于正式信号；同组其他来源也尚未完成授权核验。",
            "formal_signal_eligible": False,
        },
        {
            "source_id": "tencent_cn_hk",
            "name_zh": "A 股与港股公开行情适配器（腾讯）",
            "tier": "S2",
            "tier_label_zh": SOURCE_TIER_META["S2"]["label_zh"],
            "entitlement": "PUBLIC_SOURCE",
            "configured": True,
            "available": False,
            "markets": ["CN", "HK"],
            "market_labels_zh": ["A 股", "港股"],
            "delay_label_zh": "授权未核验：不得公开展示",
            "capabilities_zh": ["A/H 报价字段", "K 线字段", "估值补全字段"],
            "plain_summary_zh": "腾讯公开网页接口的数据使用与再分发授权尚未核验，不能描述为已授权、实时或可直接展示。",
            "limitations_zh": "仅研究环境可按策略受限使用；不得进入生产公共页面、备用展示链或正式信号。",
            "formal_signal_eligible": False,
        },
        {
            "source_id": "crypto_spot_public",
            "name_zh": "加密现货公开接口适配器（OKX / Binance）",
            "tier": "S2",
            "tier_label_zh": SOURCE_TIER_META["S2"]["label_zh"],
            "entitlement": "PUBLIC_SOURCE",
            "configured": True,
            "available": False,
            "markets": ["CRYPTO"],
            "market_labels_zh": ["加密现货"],
            "delay_label_zh": "授权未核验：不得公开展示",
            "capabilities_zh": ["现货报价字段", "多周期 K 线字段", "成交量字段"],
            "plain_summary_zh": "公开接口与免密钥不等于已获准公开展示；该组来源仍处于授权未核验状态。",
            "limitations_zh": "不得作为已授权或实时数据展示；不连接实盘钱包或私钥。",
            "formal_signal_eligible": False,
        },
        # ---- S1 Optional User-Authorized Feeds ----
        {
            "source_id": "user_broker_optional",
            "name_zh": "可选增强密钥（Polygon / FMP / Alpha Vantage / Finnhub / FRED）",
            "tier": "S1",
            "tier_label_zh": SOURCE_TIER_META["S1"]["label_zh"],
            "entitlement": "USER_KEY_OPTIONAL",
            "configured": any_optional_key,
            "available": False,
            "markets": ["US", "MACRO"],
            "market_labels_zh": ["美股", "宏观"],
            "delay_label_zh": "取决于你自己填入的接口套餐",
            "capabilities_zh": ["可选机构级美股报价与分钟线", "可选 FMP 财报比率与估值补全", "可选 FRED 官方 API 序列"],
            "plain_summary_zh": (
                "检测到你已配置部分可选增强密钥，但这只表示接口已配置，不代表数据使用或公开展示授权已核验。"
                if any_optional_key
                else "这些密钥完全可选；填写密钥仍不能替代数据使用与再展示授权。"
            ),
            "limitations_zh": "密钥仅保存在本地或安全服务端；授权未核验前不得公开展示。",
            "formal_signal_eligible": False,
        },
        # ---- S3 User Imported Local Files ----
        {
            "source_id": "USER_IMPORTED",
            "name_zh": "你自己上传的本地行情表格（CSV / Parquet）",
            "tier": "S3",
            "tier_label_zh": SOURCE_TIER_META["S3"]["label_zh"],
            "entitlement": "LOCAL_PRIVATE",
            "configured": True,
            "available": True,
            "markets": ["US", "CN", "HK", "CRYPTO"],
            "market_labels_zh": ["任意自备数据"],
            "delay_label_zh": "由你上传的文件内容决定",
            "capabilities_zh": ["本地回测与参数研究", "无损导出备份"],
            "plain_summary_zh": "仅限当前管理员或本机用户阅读；匿名接口不会返回这个来源或任何导入元数据。",
            "limitations_zh": "不能直接晋升为云端正式交易策略，也不会混入正式买卖信号。",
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
            "plain_summary_zh": "这是需要高额月费的交易所专业期权流数据。当前未接入该付费源，系统不会用其他快照冒充实时流，也不会编造“实时期权大单”。",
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
    normalized = [_normalize_registry_entry(entry) for entry in entries]
    if not include_private:
        normalized = [
            entry for entry in normalized
            if entry["access_scope"] != "LOCAL_PRIVATE"
        ]
    return normalized


def build_data_source_catalog_report(
    gateway_health: Optional[Dict[str, Any]] = None,
    *,
    include_private: bool = False,
) -> Dict[str, Any]:
    """Assemble an authorization-first transparency report.

    ``include_private`` may only be true after the request has passed the
    admin/local-owner gate.  Anonymous callers receive no ``USER_IMPORTED``
    entry and only aggregate provider-health counts.
    """
    entries = get_source_registry_entries(include_private=include_private)
    display_authorized = [e for e in entries if e["public_display_allowed"]]
    research_only = [e for e in entries if e["access_scope"] == "RESEARCH_ONLY"]
    prohibited = [e for e in entries if e["access_scope"] == "PROHIBITED"]
    not_registered = [
        e for e in entries
        if e["access_scope"] in {"NOT_REGISTERED", "EXTERNAL_LINK_ONLY"}
    ]
    optional_keys = [e for e in entries if e["access_scope"] == "OPTIONAL_UNVERIFIED"]
    local_private = [e for e in entries if e["access_scope"] == "LOCAL_PRIVATE"]
    unlicensed_paid = [e for e in entries if e["access_scope"] == "UNLICENSED"]

    return {
        "as_of": datetime.now(timezone.utc).isoformat(),
        "view_scope": "owner" if include_private else "public",
        "private_sources_included": bool(local_private),
        "tiers": list(SOURCE_TIER_META.values()),
        "access_scopes": list(ACCESS_SCOPE_META.values()),
        "summary_zh": (
            f"当前公开展示已授权 {len(display_authorized)} 类；"
            f"仅研究环境受限使用 {len(research_only)} 类；"
            f"明确禁止 {len(prohibited)} 类；"
            f"未登记或仅提供官方外链 {len(not_registered)} 类；"
            f"未接入付费源 {len(unlicensed_paid)} 类。"
            "接口可连通、无需密钥或最近调用成功，均不代表已获得公开展示授权。"
        ),
        "honesty_pledge_zh": (
            "透明承诺：把“接口是否连通”“账号或密钥是否配置”“是否允许生产请求”和"
            "“是否允许公开展示”分开说明。未核验、被禁止或未接入的数据不会被写成可用、"
            "已授权或实时数据，也不会用猜测数字补空白。"
        ),
        "counts": {
            "total": len(entries),
            "display_authorized": len(display_authorized),
            "research_only": len(research_only),
            "prohibited": len(prohibited),
            "not_registered": len(not_registered),
            "optional_configured": sum(1 for e in optional_keys if e["configured"]),
            "local_private": len(local_private),
            "unlicensed_paid": len(unlicensed_paid),
        },
        "sources": entries,
        "live_provider_health": _provider_health_summary(
            gateway_health,
            include_private=include_private,
        ),
    }
