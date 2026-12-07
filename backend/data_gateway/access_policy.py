"""Upstream source authorization, licence and rate-limit policy.

The source-code licence of an upstream repository is deliberately kept separate
from the permission to fetch, store or redistribute the data returned by the
providers that repository calls.  A permissive source licence does not grant a
data licence.

All access is deny-by-default:

* unknown sources and capabilities are rejected;
* unverified capabilities may be parsed and used in local research, but must
  never make production network requests or enter a fallback chain;
* public display requires an explicit per-capability grant.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Mapping, Optional, Tuple


class AuthorizationStatus(str, Enum):
    """Legal/contractual status of a data capability (not its source licence)."""

    VERIFIED_PUBLIC = "VERIFIED_PUBLIC"
    LICENSED = "LICENSED"
    USER_AUTHORIZED = "USER_AUTHORIZED"
    NOT_VERIFIED = "NOT_VERIFIED"
    PROHIBITED = "PROHIBITED"


class AccessOperation(str, Enum):
    PARSE = "parse"
    RESEARCH_NETWORK = "research_network"
    PRODUCTION_NETWORK = "production_network"
    PUBLIC_DISPLAY = "public_display"
    FALLBACK = "fallback"


class SourceAccessDenied(PermissionError):
    """Raised when a source capability fails the deny-by-default policy gate."""

    def __init__(self, decision: "AccessDecision") -> None:
        self.decision = decision
        super().__init__(f"{decision.code}: {decision.reason_zh}")


@dataclass(frozen=True)
class RateLimitPolicy:
    scope: str
    requests: int
    window_seconds: float
    burst: Optional[int]
    evidence_url: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "scope": self.scope,
            "requests": self.requests,
            "window_seconds": self.window_seconds,
            "burst": self.burst,
            "evidence_url": self.evidence_url,
        }


@dataclass(frozen=True)
class CapabilityPolicy:
    name: str
    functions: Tuple[str, ...]
    markets: Tuple[str, ...]
    data_sources: Tuple[str, ...]
    data_authorization: AuthorizationStatus
    production_network_allowed: bool
    research_network_allowed: bool
    public_display_allowed: bool
    fallback_allowed: bool
    rate_limits: Tuple[RateLimitPolicy, ...]
    evidence_urls: Tuple[str, ...]
    notes_zh: str

    def as_dict(self) -> Dict[str, Any]:
        return {
            "name": self.name,
            "functions": list(self.functions),
            "markets": list(self.markets),
            "data_sources": list(self.data_sources),
            "data_authorization": self.data_authorization.value,
            "production_network_allowed": self.production_network_allowed,
            "research_network_allowed": self.research_network_allowed,
            "public_display_allowed": self.public_display_allowed,
            "fallback_allowed": self.fallback_allowed,
            "rate_limits": [item.as_dict() for item in self.rate_limits],
            "evidence_urls": list(self.evidence_urls),
            "notes_zh": self.notes_zh,
        }


@dataclass(frozen=True)
class UpstreamSourcePolicy:
    source_id: str
    display_name_zh: str
    repository: str
    commit: str
    version: str
    code_license: str
    code_license_scope: str
    license_url: str
    license_verified_at: str
    reviewed_at: str
    capabilities: Tuple[CapabilityPolicy, ...]
    notes_zh: str

    def capability(self, name: str) -> Optional[CapabilityPolicy]:
        for item in self.capabilities:
            if item.name == name:
                return item
        return None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "display_name_zh": self.display_name_zh,
            "repository": self.repository,
            "commit": self.commit,
            "version": self.version,
            "code_license": self.code_license,
            "code_license_scope": self.code_license_scope,
            "license_url": self.license_url,
            "license_verified_at": self.license_verified_at,
            "reviewed_at": self.reviewed_at,
            "capabilities": [item.as_dict() for item in self.capabilities],
            "notes_zh": self.notes_zh,
        }


@dataclass(frozen=True)
class AccessDecision:
    allowed: bool
    code: str
    reason_zh: str
    source_id: str
    capability: str
    operation: str
    environment: str
    source_version: Optional[str] = None
    data_authorization: Optional[str] = None

    def as_dict(self) -> Dict[str, Any]:
        return {
            "allowed": self.allowed,
            "code": self.code,
            "reason_zh": self.reason_zh,
            "source_id": self.source_id,
            "capability": self.capability,
            "operation": self.operation,
            "environment": self.environment,
            "source_version": self.source_version,
            "data_authorization": self.data_authorization,
        }


_GLOBAL_COMMIT = "b7f22029660769baa29a4403cc61c285f35f8905"
_A_STOCK_COMMIT = "0121f1ed0fa44025c13f96cb8b03062b31fc3938"
_REVIEWED_AT = "2026-12-05"


GLOBAL_STOCK_DATA_POLICY = UpstreamSourcePolicy(
    source_id="global_stock_data",
    display_name_zh="global-stock-data 美股/港股数据工具包",
    repository="https://github.com/simonlin1212/global-stock-data",
    commit=_GLOBAL_COMMIT,
    version="v2.3.0",
    code_license="Apache-2.0",
    code_license_scope="source_code_only",
    license_url=(
        "https://github.com/simonlin1212/global-stock-data/blob/"
        f"{_GLOBAL_COMMIT}/LICENSE"
    ),
    license_verified_at=_REVIEWED_AT,
    reviewed_at=_REVIEWED_AT,
    capabilities=(
        CapabilityPolicy(
            name="us_quote",
            functions=("us_stock_quote_tencent", "us_stock_quote_sina"),
            markets=("US",),
            data_sources=("Tencent", "Sina"),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="provider",
                    requests=1,
                    window_seconds=1.0,
                    burst=1,
                    evidence_url=(
                        "https://github.com/simonlin1212/global-stock-data/blob/"
                        f"{_GLOBAL_COMMIT}/SKILL.md#数据源合规分级"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/global-stock-data/blob/"
                f"{_GLOBAL_COMMIT}/README_zh.md#数据源合规分级",
            ),
            notes_zh="腾讯/新浪为站点前端接口，上游标为 C 级；代码许可不授予数据生产使用权。",
        ),
        CapabilityPolicy(
            name="hk_quote",
            functions=("hk_stock_quote_tencent", "hk_stock_quote_sina"),
            markets=("HK",),
            data_sources=("Tencent", "Sina"),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="provider",
                    requests=1,
                    window_seconds=1.0,
                    burst=1,
                    evidence_url=(
                        "https://github.com/simonlin1212/global-stock-data/blob/"
                        f"{_GLOBAL_COMMIT}/SKILL.md#数据源合规分级"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/global-stock-data/blob/"
                f"{_GLOBAL_COMMIT}/README_zh.md#数据源合规分级",
            ),
            notes_zh="港股行情与 A 股/美股共用腾讯、新浪公开网页接口，未取得生产再分发授权。",
        ),
        CapabilityPolicy(
            name="us_hk_bars",
            functions=("stock_kline_yahoo",),
            markets=("US", "HK"),
            data_sources=("Yahoo Finance",),
            data_authorization=AuthorizationStatus.PROHIBITED,
            production_network_allowed=False,
            research_network_allowed=False,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="provider",
                    requests=1,
                    window_seconds=1.0,
                    burst=1,
                    evidence_url=(
                        "https://github.com/simonlin1212/global-stock-data/blob/"
                        f"{_GLOBAL_COMMIT}/SKILL.md#数据源合规分级"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/global-stock-data/blob/"
                f"{_GLOBAL_COMMIT}/README_zh.md#数据源合规分级",
            ),
            notes_zh="上游明确标注 Yahoo 条款禁止未经许可的自动抓取，因此连研究网络请求也默认关闭。",
        ),
        CapabilityPolicy(
            name="sec_edgar",
            functions=("sec_filings", "sec_xbrl_facts", "insider_trades", "holdings_13f"),
            markets=("US",),
            data_sources=("SEC EDGAR",),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="sec_edgar",
                    requests=10,
                    window_seconds=1.0,
                    burst=1,
                    evidence_url=(
                        "https://github.com/simonlin1212/global-stock-data/blob/"
                        f"{_GLOBAL_COMMIT}/README_zh.md#数据源合规分级"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/global-stock-data/blob/"
                f"{_GLOBAL_COMMIT}/README_zh.md#数据源合规分级",
            ),
            notes_zh="SEC 官方条款允许脚本访问，但本仓库尚未完成署名/联系信息与生产落库的单独授权核验。",
        ),
        CapabilityPolicy(
            name="us_macro",
            functions=("us_macro", "us_macro_latest", "bls_series", "bls_release_calendar", "us_jobless_claims"),
            markets=("US", "MACRO"),
            data_sources=("BLS", "US Department of Labor ETA"),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="bls_public_api",
                    requests=25,
                    window_seconds=86400.0,
                    burst=25,
                    evidence_url=(
                        "https://github.com/simonlin1212/global-stock-data/blob/"
                        f"{_GLOBAL_COMMIT}/README_zh.md#数据源合规分级"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/global-stock-data/blob/"
                f"{_GLOBAL_COMMIT}/README_zh.md#数据源合规分级",
            ),
            notes_zh="BLS 官方限制每日 25 次、每次 25 个序列；生产使用还须落实取数日期署名的授权核验。",
        ),
        CapabilityPolicy(
            name="us_hk_bars_toolkit",
            functions=("us_kline_sina", "hk_kline_tencent"),
            markets=("US", "HK"),
            data_sources=("Sina", "Tencent"),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="provider",
                    requests=1,
                    window_seconds=1.0,
                    burst=1,
                    evidence_url=(
                        "https://github.com/simonlin1212/global-stock-data/blob/"
                        f"{_GLOBAL_COMMIT}/SKILL.md#数据源合规分级"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/global-stock-data/blob/"
                f"{_GLOBAL_COMMIT}/README_zh.md#数据源合规分级",
            ),
            notes_zh="新浪美股日线与腾讯港股前复权 K 线仅供本地个人研究环境启用，生产直连默认关闭。",
        ),
        CapabilityPolicy(
            name="us_hk_fundamentals",
            functions=("us_financials_em", "hk_financials_em", "us_quote_em", "hk_quote_em"),
            markets=("US", "HK"),
            data_sources=("Eastmoney",),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="eastmoney",
                    requests=1,
                    window_seconds=1.0,
                    burst=1,
                    evidence_url=(
                        "https://github.com/simonlin1212/global-stock-data/blob/"
                        f"{_GLOBAL_COMMIT}/SKILL.md#数据源合规分级"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/global-stock-data/blob/"
                f"{_GLOBAL_COMMIT}/README_zh.md#数据源合规分级",
            ),
            notes_zh="东财美/港股行情与核心财务指标须串行抖动限速，403 立即停止重试，仅限个人研究。",
        ),
        CapabilityPolicy(
            name="cboe_vol_options",
            functions=("cboe_vix_term", "cboe_options_chain"),
            markets=("US", "MACRO"),
            data_sources=("CBOE",),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="cboe",
                    requests=2,
                    window_seconds=1.0,
                    burst=2,
                    evidence_url=(
                        "https://github.com/simonlin1212/global-stock-data/blob/"
                        f"{_GLOBAL_COMMIT}/SKILL.md#数据源合规分级"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/global-stock-data/blob/"
                f"{_GLOBAL_COMMIT}/README_zh.md#数据源合规分级",
            ),
            notes_zh="CBOE 公开延迟期权链与 VIX 期限结构仅供研究使用，未获得商用再分发授权。",
        ),
        CapabilityPolicy(
            name="finra_short_volume",
            functions=("finra_daily_short_volume",),
            markets=("US",),
            data_sources=("FINRA",),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="finra",
                    requests=2,
                    window_seconds=1.0,
                    burst=2,
                    evidence_url=(
                        "https://github.com/simonlin1212/global-stock-data/blob/"
                        f"{_GLOBAL_COMMIT}/SKILL.md#数据源合规分级"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/global-stock-data/blob/"
                f"{_GLOBAL_COMMIT}/README_zh.md#数据源合规分级",
            ),
            notes_zh="FINRA Reg SHO 每日空头成交量文件为 B 级非商用公开数据，仅限研究环境使用。",
        ),
        CapabilityPolicy(
            name="tw_openapi",
            functions=("tw_stock", "tw_market"),
            markets=("TW",),
            data_sources=("TWSE OpenAPI", "TPEx OpenAPI"),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="tw_openapi",
                    requests=2,
                    window_seconds=1.0,
                    burst=2,
                    evidence_url=(
                        "https://github.com/simonlin1212/global-stock-data/blob/"
                        f"{_GLOBAL_COMMIT}/SKILL.md#数据源合规分级"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/global-stock-data/blob/"
                f"{_GLOBAL_COMMIT}/README_zh.md#数据源合规分级",
            ),
            notes_zh="台湾证交所与柜买中心 OpenAPI 须显名注明来源并保持数据完整，研究环境按 10 分钟快照缓存复用。",
        ),
        CapabilityPolicy(
            name="eia_energy",
            functions=("energy_inventories", "energy_prices"),
            markets=("MACRO", "US"),
            data_sources=("EIA",),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="eia",
                    requests=2,
                    window_seconds=1.0,
                    burst=2,
                    evidence_url=(
                        "https://github.com/simonlin1212/global-stock-data/blob/"
                        f"{_GLOBAL_COMMIT}/SKILL.md#数据源合规分级"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/global-stock-data/blob/"
                f"{_GLOBAL_COMMIT}/README_zh.md#数据源合规分级",
            ),
            notes_zh="EIA 周度库存属美国联邦公共域，现货价含第三方 Refinitiv 数据仅限个人研究。",
        ),
        CapabilityPolicy(
            name="global_central_bank_rates",
            functions=("policy_rates", "ecb_key_rates", "ecb_fx"),
            markets=("MACRO",),
            data_sources=("BIS", "ECB"),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="central_banks",
                    requests=2,
                    window_seconds=1.0,
                    burst=2,
                    evidence_url=(
                        "https://github.com/simonlin1212/global-stock-data/blob/"
                        f"{_GLOBAL_COMMIT}/SKILL.md#数据源合规分级"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/global-stock-data/blob/"
                f"{_GLOBAL_COMMIT}/README_zh.md#数据源合规分级",
            ),
            notes_zh="BIS 与 ECB 公开统计须注明来源且不得篡改原始数值。",
        ),
    ),
    notes_zh=(
        "上游 README 声称 Apache-2.0 代码许可且只分发代码、不分发数据；"
        "其内部合规表仍将腾讯/新浪标为 C 级、Yahoo 标为 D 级。"
    ),
)


A_STOCK_DATA_POLICY = UpstreamSourcePolicy(
    source_id="a_stock_data",
    display_name_zh="a-stock-data A 股数据工具包",
    repository="https://github.com/simonlin1212/a-stock-data",
    commit=_A_STOCK_COMMIT,
    version="v3.10.5",
    code_license="Apache-2.0",
    code_license_scope="source_code_only",
    license_url=(
        "https://github.com/simonlin1212/a-stock-data/blob/"
        f"{_A_STOCK_COMMIT}/LICENSE"
    ),
    license_verified_at=_REVIEWED_AT,
    reviewed_at=_REVIEWED_AT,
    capabilities=(
        CapabilityPolicy(
            name="a_quote",
            functions=("tencent_quote",),
            markets=("CN",),
            data_sources=("Tencent",),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="provider",
                    requests=1,
                    window_seconds=1.0,
                    burst=1,
                    evidence_url=(
                        "https://github.com/simonlin1212/a-stock-data/blob/"
                        f"{_A_STOCK_COMMIT}/README.md"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/a-stock-data/blob/"
                f"{_A_STOCK_COMMIT}/LICENSE",
                "https://github.com/simonlin1212/a-stock-data/blob/"
                f"{_A_STOCK_COMMIT}/README.md",
                "https://github.com/simonlin1212/a-stock-data/blob/"
                f"{_A_STOCK_COMMIT}/SKILL.md",
            ),
            notes_zh="腾讯 A 股公开网页接口没有随代码许可获得生产再分发授权。",
        ),
        CapabilityPolicy(
            name="a_bars",
            functions=("tencent_kline", "tdx_daily_package"),
            markets=("CN",),
            data_sources=("Tencent", "TDX public archive"),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="tencent_kline",
                    requests=1,
                    window_seconds=1.0,
                    burst=1,
                    evidence_url=(
                        "https://github.com/simonlin1212/a-stock-data/blob/"
                        f"{_A_STOCK_COMMIT}/SKILL.md"
                    ),
                ),
                RateLimitPolicy(
                    scope="tdx_daily_package",
                    requests=1,
                    window_seconds=86400.0,
                    burst=1,
                    evidence_url=(
                        "https://github.com/simonlin1212/a-stock-data/blob/"
                        f"{_A_STOCK_COMMIT}/SKILL.md"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/a-stock-data/blob/"
                f"{_A_STOCK_COMMIT}/LICENSE",
                "https://github.com/simonlin1212/a-stock-data/blob/"
                f"{_A_STOCK_COMMIT}/README.md",
                "https://github.com/simonlin1212/a-stock-data/blob/"
                f"{_A_STOCK_COMMIT}/SKILL.md",
            ),
            notes_zh="腾讯 K 线三个入口共享上游限额；通达信盘后包只应按交易日抓取一次并复用。",
        ),
        CapabilityPolicy(
            name="a_research",
            functions=("eastmoney_reports", "eastmoney_datacenter"),
            markets=("CN",),
            data_sources=("Eastmoney",),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="eastmoney",
                    requests=1,
                    window_seconds=1.0,
                    burst=1,
                    evidence_url=(
                        "https://github.com/simonlin1212/a-stock-data/blob/"
                        f"{_A_STOCK_COMMIT}/SKILL.md"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/a-stock-data/blob/"
                f"{_A_STOCK_COMMIT}/LICENSE",
                "https://github.com/simonlin1212/a-stock-data/blob/"
                f"{_A_STOCK_COMMIT}/README.md",
                "https://github.com/simonlin1212/a-stock-data/blob/"
                f"{_A_STOCK_COMMIT}/SKILL.md",
            ),
            notes_zh="东财接口须串行限流并带随机抖动；未完成授权前不得进入生产或公共兜底列表。",
        ),
        CapabilityPolicy(
            name="a_adjust_factors",
            functions=("sina_adjust_factor",),
            markets=("CN",),
            data_sources=("Sina",),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="sina",
                    requests=2,
                    window_seconds=1.0,
                    burst=2,
                    evidence_url=(
                        "https://github.com/simonlin1212/a-stock-data/blob/"
                        f"{_A_STOCK_COMMIT}/SKILL.md"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/a-stock-data/blob/"
                f"{_A_STOCK_COMMIT}/SKILL.md",
            ),
            notes_zh="新浪前/后复权因子（含 ETF 份额折算 s 与分红 u）仅限个人研究使用。",
        ),
        CapabilityPolicy(
            name="a_ticks",
            functions=("tencent_ticks",),
            markets=("CN",),
            data_sources=("Tencent",),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="tencent_ticks",
                    requests=1,
                    window_seconds=1.0,
                    burst=1,
                    evidence_url=(
                        "https://github.com/simonlin1212/a-stock-data/blob/"
                        f"{_A_STOCK_COMMIT}/SKILL.md"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/a-stock-data/blob/"
                f"{_A_STOCK_COMMIT}/SKILL.md",
            ),
            notes_zh="腾讯 getMingxiV2 当日逐笔成交须按整秒接头拼接并对账成交额，仅限个人研究。",
        ),
        CapabilityPolicy(
            name="a_fundamentals_cn",
            functions=("sina_cn_financials",),
            markets=("CN",),
            data_sources=("Sina",),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="sina",
                    requests=1,
                    window_seconds=1.0,
                    burst=1,
                    evidence_url=(
                        "https://github.com/simonlin1212/a-stock-data/blob/"
                        f"{_A_STOCK_COMMIT}/SKILL.md"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/a-stock-data/blob/"
                f"{_A_STOCK_COMMIT}/SKILL.md",
            ),
            notes_zh="新浪 A 股核心财务指标接口仅用于个人研究补全。",
        ),
        CapabilityPolicy(
            name="a_calendar_announcements_news",
            functions=(
                "szse_trading_calendar",
                "cninfo_announcements",
                "cls_telegraph",
                "wallstreetcn_news",
                "wallstreetcn_macro",
            ),
            markets=("CN", "MACRO"),
            data_sources=("SZSE", "CNINFO", "CLS", "WallstreetCN"),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="cn_news_calendar",
                    requests=2,
                    window_seconds=1.0,
                    burst=2,
                    evidence_url=(
                        "https://github.com/simonlin1212/a-stock-data/blob/"
                        f"{_A_STOCK_COMMIT}/SKILL.md"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/a-stock-data/blob/"
                f"{_A_STOCK_COMMIT}/SKILL.md",
            ),
            notes_zh="深交所日历、巨潮公告、财联社电报与华尔街见闻快讯/宏观日历仅限本地研究环境。",
        ),
        CapabilityPolicy(
            name="a_limit_pools",
            functions=("em_zt_pool", "em_zb_pool", "em_dt_pool", "em_yzt_pool", "limit_up_sentiment"),
            markets=("CN",),
            data_sources=("Eastmoney",),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="eastmoney",
                    requests=1,
                    window_seconds=1.0,
                    burst=1,
                    evidence_url=(
                        "https://github.com/simonlin1212/a-stock-data/blob/"
                        f"{_A_STOCK_COMMIT}/SKILL.md"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/a-stock-data/blob/"
                f"{_A_STOCK_COMMIT}/SKILL.md",
            ),
            notes_zh="东财涨跌停四池走串行抖动限速，403 立即熔断，仅限个人研究。",
        ),
        CapabilityPolicy(
            name="a_dragon_tiger",
            functions=("dragon_tiger_board", "daily_dragon_tiger"),
            markets=("CN",),
            data_sources=("Eastmoney",),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="eastmoney",
                    requests=1,
                    window_seconds=1.0,
                    burst=1,
                    evidence_url=(
                        "https://github.com/simonlin1212/a-stock-data/blob/"
                        f"{_A_STOCK_COMMIT}/SKILL.md"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/a-stock-data/blob/"
                f"{_A_STOCK_COMMIT}/SKILL.md",
            ),
            notes_zh="东财数据中心龙虎榜全市场及个股买卖席位，仅限个人研究。",
        ),
        CapabilityPolicy(
            name="a_convertible_bonds",
            functions=("convertible_bonds",),
            markets=("CN",),
            data_sources=("Eastmoney",),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="eastmoney",
                    requests=1,
                    window_seconds=1.0,
                    burst=1,
                    evidence_url=(
                        "https://github.com/simonlin1212/a-stock-data/blob/"
                        f"{_A_STOCK_COMMIT}/SKILL.md"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/a-stock-data/blob/"
                f"{_A_STOCK_COMMIT}/SKILL.md",
            ),
            notes_zh="东财可转债条款与实时转股溢价率全表，仅限个人研究。",
        ),
        CapabilityPolicy(
            name="a_futures_gold",
            functions=("futures_realtime", "futures_kline", "a50_futures", "sge_spot"),
            markets=("CN", "FUTURES"),
            data_sources=("Sina", "SGE"),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="futures",
                    requests=2,
                    window_seconds=1.0,
                    burst=2,
                    evidence_url=(
                        "https://github.com/simonlin1212/a-stock-data/blob/"
                        f"{_A_STOCK_COMMIT}/SKILL.md"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/a-stock-data/blob/"
                f"{_A_STOCK_COMMIT}/SKILL.md",
            ),
            notes_zh="国内六大期货交易所主力/合约新浪行情与日 K、A50 期指及上金所黄金现货，仅限个人研究。",
        ),
        CapabilityPolicy(
            name="a_investor_qa",
            functions=("cninfo_irm", "sse_e_interaction"),
            markets=("CN",),
            data_sources=("CNINFO IRM", "SSE e-Interaction"),
            data_authorization=AuthorizationStatus.NOT_VERIFIED,
            production_network_allowed=False,
            research_network_allowed=True,
            public_display_allowed=False,
            fallback_allowed=False,
            rate_limits=(
                RateLimitPolicy(
                    scope="investor_qa",
                    requests=1,
                    window_seconds=1.0,
                    burst=1,
                    evidence_url=(
                        "https://github.com/simonlin1212/a-stock-data/blob/"
                        f"{_A_STOCK_COMMIT}/SKILL.md"
                    ),
                ),
            ),
            evidence_urls=(
                "https://github.com/simonlin1212/a-stock-data/blob/"
                f"{_A_STOCK_COMMIT}/SKILL.md",
            ),
            notes_zh="深市巨潮互动易与沪市上证 e 互动问答检索，仅限个人研究。",
        ),
    ),
    notes_zh=(
        "Apache-2.0 仅覆盖工具包源码。README/SKILL 同时记录了多个第三方网页接口、"
        "IP 风控和按源限速；数据使用授权必须逐能力另行核验。"
    ),
)


UPSTREAM_SOURCE_POLICIES: Dict[str, UpstreamSourcePolicy] = {
    GLOBAL_STOCK_DATA_POLICY.source_id: GLOBAL_STOCK_DATA_POLICY,
    A_STOCK_DATA_POLICY.source_id: A_STOCK_DATA_POLICY,
}


# Existing production adapters are the only code allowed to own raw egress.
# This is a code-location boundary, not a statement of data authorization.
APPROVED_PROVIDER_MODULES: Tuple[str, ...] = (
    "backend/data_gateway/providers.py",
    "backend/data_gateway/commercial_providers.py",
    "backend/data_gateway/openbb_providers.py",
    "backend/data_gateway/split_guard.py",
    "backend/data_gateway/transport.py",
    "backend/data_gateway/global_sources.py",
    "backend/data_gateway/cn_sources.py",
    "backend/data_gateway/cn_phase2_sources.py",
    "backend/data_gateway/global_phase2_sources.py",
)

# Literal hosts that the approved market-data provider modules may target.  The
# static boundary checker fails on a new host or a new call site in another
# production module.
APPROVED_PROVIDER_HOSTS: Tuple[str, ...] = (
    "alphavantage.co",
    "api-one-wscn.awtmt.com",
    "api.binance.com",
    "api.bitget.com",
    "api.bls.gov",
    "api.coinbase.com",
    "api.exchange.coinbase.com",
    "api.nasdaq.com",
    "api.polygon.io",
    "api.stlouisfed.org",
    "api.twelvedata.com",
    "cdn.cboe.com",
    "cdn.finra.org",
    "data-api.ecb.europa.eu",
    "data.sec.gov",
    "datacenter-web.eastmoney.com",
    "finance.sina.com.cn",
    "financialmodelingprep.com",
    "finnhub.io",
    "fred.stlouisfed.org",
    "gu.qq.com",
    "hq.sinajs.cn",
    "ifzq.gtimg.cn",
    "ir.eia.gov",
    "irm.cninfo.com.cn",
    "markets.newyorkfed.org",
    "money.finance.sina.com.cn",
    "openapi.twse.com.tw",
    "proxy.finance.qq.com",
    "push2.eastmoney.com",
    "push2ex.eastmoney.com",
    "qt.gtimg.cn",
    "query1.finance.yahoo.com",
    "quote.eastmoney.com",
    "sns.sseinfo.com",
    "static.cninfo.com.cn",
    "stats.bis.org",
    "stock.finance.sina.com.cn",
    "stock2.finance.sina.com.cn",
    "stooq.com",
    "wallstreetcn.com",
    "web.ifzq.gtimg.cn",
    "www.alphavantage.co",
    "www.bls.gov",
    "www.cboe.com",
    "www.cls.cn",
    "www.cninfo.com.cn",
    "www.eia.gov",
    "www.federalreserve.gov",
    "www.nasdaq.com",
    "www.okx.com",
    "www.sec.gov",
    "www.sge.com.cn",
    "www.szse.cn",
    "www.tdx.com.cn",
    "www.tpex.org.tw",
)


def get_upstream_source_inventory() -> Dict[str, Any]:
    """Return a stable, machine-readable inventory for review and CI checks."""
    sources = [UPSTREAM_SOURCE_POLICIES[key].as_dict() for key in sorted(UPSTREAM_SOURCE_POLICIES)]
    return {
        "schema_version": "1",
        "reviewed_at": _REVIEWED_AT,
        "default_decision": "DENY",
        "sources": sources,
        "approved_provider_modules": list(APPROVED_PROVIDER_MODULES),
        "approved_provider_hosts": list(APPROVED_PROVIDER_HOSTS),
    }


def get_upstream_source_policy(source_id: str) -> Optional[UpstreamSourcePolicy]:
    return UPSTREAM_SOURCE_POLICIES.get(str(source_id or "").strip())


def _normalised_environment(environment: Optional[str] = None) -> str:
    raw = (
        environment
        or os.getenv("QUANTPILOT_DATA_ENV")
        or os.getenv("ENVIRONMENT")
        or os.getenv("RUNTIME_MODE")
        or "development"
    )
    value = str(raw).strip().lower()
    if value in ("prod", "production", "staging", "preview", "hosted"):
        return "production"
    if value in ("test", "testing", "ci"):
        return "test"
    if value in ("local", "local_research", "research", "development", "dev"):
        return "research"
    return "unknown"


def evaluate_source_access(
    source_id: str,
    capability: str,
    *,
    operation: str = AccessOperation.PRODUCTION_NETWORK.value,
    environment: Optional[str] = None,
    fallback: bool = False,
    now_utc: Optional[datetime] = None,
    policies: Optional[Mapping[str, UpstreamSourcePolicy]] = None,
) -> AccessDecision:
    """Evaluate one access request without performing any network I/O.

    The decision is returned as data so callers can map it to the unified
    result contract.  Unknown sources/capabilities are always denied.
    """
    env = _normalised_environment(environment)
    registry = policies if policies is not None else UPSTREAM_SOURCE_POLICIES
    raw_operation = operation.value if isinstance(operation, AccessOperation) else operation
    op = str(raw_operation or "").strip().lower()
    source_key = str(source_id or "").strip()
    capability_key = str(capability or "").strip()
    version: Optional[str] = None
    auth_status: Optional[str] = None

    policy = registry.get(source_key)
    if policy is None:
        return AccessDecision(
            False,
            "UNKNOWN_SOURCE",
            f"未登记的数据源 {source_key or '<empty>'} 默认拒绝。",
            source_key,
            capability_key,
            op,
            env,
        )
    version = policy.commit
    capability_policy = policy.capability(capability_key)
    if capability_policy is None:
        return AccessDecision(
            False,
            "UNKNOWN_CAPABILITY",
            f"{policy.source_id} 未登记能力 {capability_key or '<empty>'}，默认拒绝。",
            source_key,
            capability_key,
            op,
            env,
            version,
        )
    auth_status = capability_policy.data_authorization.value
    effective_fallback = bool(fallback) or op == AccessOperation.FALLBACK.value

    if op not in {item.value for item in AccessOperation}:
        return AccessDecision(
            False,
            "UNKNOWN_OPERATION",
            f"未知访问操作 {op or '<empty>'}，默认拒绝。",
            source_key,
            capability_key,
            op,
            env,
            version,
            auth_status,
        )

    if effective_fallback and not capability_policy.fallback_allowed:
        return AccessDecision(
            False,
            "FALLBACK_NOT_AUTHORIZED",
            "该能力尚未取得备用源授权，不得进入自动回退链。",
            source_key,
            capability_key,
            op,
            env,
            version,
            auth_status,
        )

    if op == AccessOperation.PARSE.value:
        return AccessDecision(
            True,
            "ALLOWED_OFFLINE_PARSE",
            "只解析已取得的离线/注入负载，不发起上游请求。",
            source_key,
            capability_key,
            op,
            env,
            version,
            auth_status,
        )

    if op == AccessOperation.PUBLIC_DISPLAY.value:
        allowed = (
            capability_policy.public_display_allowed
            and capability_policy.data_authorization
            in (
                AuthorizationStatus.VERIFIED_PUBLIC,
                AuthorizationStatus.LICENSED,
                AuthorizationStatus.USER_AUTHORIZED,
            )
        )
        if not allowed:
            return AccessDecision(
                False,
                "PUBLIC_DISPLAY_NOT_AUTHORIZED",
                "该能力的数据授权尚未核验，禁止在生产公共页面展示。",
                source_key,
                capability_key,
                op,
                env,
                version,
                auth_status,
            )
        return AccessDecision(
            True,
            "ALLOWED_PUBLIC_DISPLAY",
            "已登记的公开展示授权允许该能力。",
            source_key,
            capability_key,
            op,
            env,
            version,
            auth_status,
        )

    if op in (AccessOperation.RESEARCH_NETWORK.value, AccessOperation.FALLBACK.value):
        if env not in ("research", "test"):
            return AccessDecision(
                False,
                "UNKNOWN_ENVIRONMENT",
                "无法确认运行环境，联网研究访问默认拒绝。",
                source_key,
                capability_key,
                op,
                env,
                version,
                auth_status,
            )
        allowed = bool(capability_policy.research_network_allowed) and (
            capability_policy.data_authorization != AuthorizationStatus.PROHIBITED
        )
        if env == "production":
            allowed = False
        if not allowed:
            return AccessDecision(
                False,
                "RESEARCH_NETWORK_NOT_AUTHORIZED",
                "该能力不允许主动联网（条款未核验或明确禁止自动抓取）。",
                source_key,
                capability_key,
                op,
                env,
                version,
                auth_status,
            )
        return AccessDecision(
            True,
            "ALLOWED_RESEARCH_NETWORK",
            "研究环境的主动联网已按能力登记，生产仍需独立授权。",
            source_key,
            capability_key,
            op,
            env,
            version,
            auth_status,
        )

    if op != AccessOperation.PRODUCTION_NETWORK.value:
        return AccessDecision(
            False,
            "UNKNOWN_OPERATION",
            f"未知访问操作 {op or '<empty>'}，默认拒绝。",
            source_key,
            capability_key,
            op,
            env,
            version,
            auth_status,
        )

    # production_network
    allowed = bool(capability_policy.production_network_allowed) and (
        capability_policy.data_authorization
        in (
            AuthorizationStatus.VERIFIED_PUBLIC,
            AuthorizationStatus.LICENSED,
            AuthorizationStatus.USER_AUTHORIZED,
        )
    )
    if env == "test":
        # Test environments may exercise an injected offline executor only; the
        # adapter itself has no network client.  This is not a production grant.
        allowed = True
        code = "ALLOWED_TEST_INJECTED"
        reason = "测试环境仅允许显式注入的离线执行器；不会直连第三方。"
    elif not allowed:
        code = "PRODUCTION_NETWORK_NOT_AUTHORIZED"
        reason = "该能力的生产主动请求授权未核验，默认拒绝。"
    else:
        code = "ALLOWED_PRODUCTION_NETWORK"
        reason = "生产主动请求授权已登记。"

    return AccessDecision(
        allowed,
        code,
        reason,
        source_key,
        capability_key,
        op,
        env,
        version,
        auth_status,
    )


def assert_source_access_allowed(
    source_id: str,
    capability: str,
    *,
    operation: str = AccessOperation.PRODUCTION_NETWORK.value,
    environment: Optional[str] = None,
    fallback: bool = False,
    now_utc: Optional[datetime] = None,
    policies: Optional[Mapping[str, UpstreamSourcePolicy]] = None,
) -> AccessDecision:
    decision = evaluate_source_access(
        source_id,
        capability,
        operation=operation,
        environment=environment,
        fallback=fallback,
        now_utc=now_utc,
        policies=policies,
    )
    if not decision.allowed:
        raise SourceAccessDenied(decision)
    return decision
