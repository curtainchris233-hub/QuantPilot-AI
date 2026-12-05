"""Shared, deny-by-default authorization guard for market-data providers."""

from __future__ import annotations

import os
from typing import Dict, Optional, Tuple

from config import get_effective_runtime_mode
from data_gateway.access_policy import (
    AccessDecision,
    AccessOperation,
    AuthorizationStatus,
    evaluate_source_access,
    get_upstream_source_policy,
)


_PROVIDER_ALIASES: Dict[str, str] = {
    "yahoo": "yahoo_v8",
    "yahoo_finance": "yahoo_v8",
    "yahoo_rss": "yahoo_rss",
    "yfinance_news": "yfinance_news",
    "yf": "yfinance",
    "tencent_cn_hk": "tencent",
    "tencent_rt": "tencent_rt",
    "tencent_valuation": "tencent_valuation",
    "forexfactory": "forexfactory_calendar",
    "okx": "okx_public",
    "binance": "binance_public",
    "cboe": "cboe_cdn",
    "nasdaq": "nasdaq_api",
    "fed_h15": "federal_reserve",
    "federal_reserve_h15": "federal_reserve",
    "nyfed_sofr": "nyfed",
    "fred_public_csv": "fred",
    "fred_public": "fred",
    "fred_api": "fred",
}

_LEGACY_PROVIDERS = {
    "cboe_cdn",
    "nasdaq_api",
    "stooq",
    "finnhub",
    "polygon",
    "fmp",
    "alpha_vantage",
    "okx_public",
    "binance_public",
}

_MACRO_PROVIDERS = {
    "federal_reserve",
    "fred",
    "nyfed",
    "treasury",
}

_MARKET_ALIASES: Dict[str, str] = {
    "US": "US",
    "US_EQUITY": "US",
    "US_STOCK": "US",
    "NASDAQ": "US",
    "NYSE": "US",
    "HK": "HK",
    "HK_EQUITY": "HK",
    "HK_STOCK": "HK",
    "CN": "CN",
    "CN_EQUITY": "CN",
    "A_SHARE": "CN",
    "A_STOCK": "CN",
    "SH": "CN",
    "SZ": "CN",
    "CRYPTO": "CRYPTO",
    "CRYPTO_SPOT": "CRYPTO",
    "MACRO": "MACRO",
}

_PROVIDER_POLICY_MARKETS: Dict[str, str] = {
    "yahoo_v8": "US",
    "yahoo_rss": "US",
    "yfinance_news": "US",
    "yfinance": "US",
    "cboe_cdn": "US",
    "nasdaq_api": "US",
    "sec_edgar": "US",
    "federal_reserve": "MACRO",
    "fred": "MACRO",
    "tencent": "CN",
    "tencent_rt": "CN",
    "tencent_valuation": "CN",
    "okx_public": "CRYPTO",
    "binance_public": "CRYPTO",
    "stooq": "US",
    "finnhub": "US",
    "polygon": "US",
    "fmp": "US",
    "alpha_vantage": "US",
    "forexfactory_calendar": "MACRO",
    "google_news_rss": "MACRO",
}

_PROVIDER_POLICY_CAPABILITIES: Dict[str, str] = {
    "tencent_rt": "quotes",
    "tencent_valuation": "fundamentals",
    "federal_reserve": "bars",
    "fred": "bars",
}

_AUTHORIZATION_LABELS_ZH: Dict[str, str] = {
    AuthorizationStatus.VERIFIED_PUBLIC.value: "公开展示已授权",
    AuthorizationStatus.LICENSED.value: "商业授权已登记",
    AuthorizationStatus.USER_AUTHORIZED.value: "用户授权已登记",
    AuthorizationStatus.NOT_VERIFIED.value: "授权未核验",
    AuthorizationStatus.PROHIBITED.value: "禁止使用",
    "UNREGISTERED": "未登记授权",
}

_DISPLAY_ALLOWED_STATUSES = {
    AuthorizationStatus.VERIFIED_PUBLIC,
    AuthorizationStatus.LICENSED,
    AuthorizationStatus.USER_AUTHORIZED,
}


def normalize_provider_name(provider_name: str) -> str:
    """Normalize common provenance labels to the gateway provider vocabulary."""
    cleaned = str(provider_name or "").strip().lower().replace("-", "_")
    return _PROVIDER_ALIASES.get(cleaned, cleaned)


def normalize_market_code(market: Optional[str]) -> str:
    """Normalize gateway instrument markets to the policy vocabulary."""
    raw = str(market or "").strip().upper().replace("-", "_").replace(" ", "_")
    return _MARKET_ALIASES.get(raw, raw)


def provider_authorization_summary(provider_name: str) -> Dict[str, object]:
    """Return the policy-backed authorization view for one provider.

    Connectivity, a configured key, or a historical successful request never
    grants data-use or public-display permission.  Unknown providers fail closed.
    """
    provider = normalize_provider_name(provider_name)
    target = _provider_target(
        provider,
        market=_PROVIDER_POLICY_MARKETS.get(provider),
        capability_kind=_PROVIDER_POLICY_CAPABILITIES.get(provider, "bars"),
    )
    if target is None:
        return {
            "policy_source_id": None,
            "policy_capability": None,
            "authorization_status": "UNREGISTERED",
            "authorization_label_zh": _AUTHORIZATION_LABELS_ZH["UNREGISTERED"],
            "authorization_note_zh": "该提供方未登记数据使用授权，默认拒绝生产请求与公开展示。",
            "public_display_allowed": False,
            "research_network_allowed": False,
            "production_network_allowed": False,
            "fallback_allowed": False,
        }

    source_id, capability = target
    policy = get_upstream_source_policy(source_id)
    capability_policy = policy.capability(capability) if policy is not None else None
    if capability_policy is None:
        return {
            "policy_source_id": source_id,
            "policy_capability": capability,
            "authorization_status": "UNREGISTERED",
            "authorization_label_zh": _AUTHORIZATION_LABELS_ZH["UNREGISTERED"],
            "authorization_note_zh": "该能力未登记数据使用授权，默认拒绝生产请求与公开展示。",
            "public_display_allowed": False,
            "research_network_allowed": False,
            "production_network_allowed": False,
            "fallback_allowed": False,
        }

    status = capability_policy.data_authorization
    public_display_allowed = bool(
        capability_policy.public_display_allowed
        and status in _DISPLAY_ALLOWED_STATUSES
    )
    research_network_allowed = bool(
        capability_policy.research_network_allowed
        and status is not AuthorizationStatus.PROHIBITED
    )
    production_network_allowed = bool(
        capability_policy.production_network_allowed
        and status in _DISPLAY_ALLOWED_STATUSES
    )
    return {
        "policy_source_id": source_id,
        "policy_capability": capability,
        "authorization_status": status.value,
        "authorization_label_zh": _AUTHORIZATION_LABELS_ZH[status.value],
        "authorization_note_zh": capability_policy.notes_zh,
        "public_display_allowed": public_display_allowed,
        "research_network_allowed": research_network_allowed,
        "production_network_allowed": production_network_allowed,
        "fallback_allowed": bool(capability_policy.fallback_allowed),
    }


def _provider_target(
    provider_name: str,
    *,
    market: Optional[str],
    capability_kind: str,
) -> Optional[Tuple[str, str]]:
    provider = normalize_provider_name(provider_name)
    market_code = normalize_market_code(market)
    kind = str(capability_kind or "bars").strip().lower()

    if provider in {"yahoo_v8", "yfinance", "yahoo_rss", "yfinance_news"}:
        return "global_stock_data", "us_hk_bars"
    if provider in {"tencent", "tencent_rt", "tencent_valuation"}:
        if market_code == "CN":
            return "a_stock_data", (
                "a_quote" if kind in {"quotes", "fundamentals"} else "a_bars"
            )
        if market_code == "HK":
            return "global_stock_data", (
                "hk_quote" if kind in {"quotes", "fundamentals"} else "us_hk_tencent_bars"
            )
        if market_code == "US":
            return "global_stock_data", (
                "us_quote" if kind in {"quotes", "fundamentals"} else "us_hk_tencent_bars"
            )
        return "legacy_public_feeds", (
            {"quotes": "market_quotes", "fundamentals": "fundamentals"}.get(
                kind,
                "market_bars",
            )
        )
    if provider == "sec_edgar":
        return "global_stock_data", "sec_edgar"
    if provider == "nasdaq_fundamentals":
        return "legacy_public_feeds", "fundamentals"
    if provider in _MACRO_PROVIDERS:
        return "global_stock_data", "us_macro"
    if provider == "forexfactory_calendar":
        return "legacy_public_feeds", "economic_calendar"
    if provider == "google_news_rss":
        return "legacy_public_feeds", "news_headlines"
    if provider in _LEGACY_PROVIDERS:
        if kind == "quotes":
            capability = "market_quotes"
        elif kind == "fundamentals":
            capability = "fundamentals"
        else:
            capability = "market_bars"
        return "legacy_public_feeds", capability
    return None


def _runtime_context(
    *,
    operation: Optional[str],
    environment: Optional[str],
) -> Tuple[str, str]:
    explicit_environment = str(environment or "").strip().lower()
    if explicit_environment:
        return explicit_environment, str(
            operation
            or (
                AccessOperation.PRODUCTION_NETWORK.value
                if explicit_environment == "production"
                else AccessOperation.RESEARCH_NETWORK.value
            )
        )

    # A pytest process may exercise an explicitly injected offline executor. Never let
    # that test convenience override an explicitly configured production runtime.
    mode = get_effective_runtime_mode()
    if mode == "cloud":
        return "production", str(operation or AccessOperation.PRODUCTION_NETWORK.value)

    if (
        os.getenv("PYTEST_CURRENT_TEST")
        or os.getenv("QUANTPILOT_DATA_ENV", "").strip().lower() == "test"
    ):
        return "test", str(operation or AccessOperation.PRODUCTION_NETWORK.value)

    return "research", str(operation or AccessOperation.RESEARCH_NETWORK.value)


def evaluate_provider_access(
    provider_name: str,
    *,
    market: Optional[str],
    capability_kind: str = "bars",
    operation: Optional[str] = None,
    environment: Optional[str] = None,
    fallback: bool = False,
) -> AccessDecision:
    """Return a policy decision for one concrete provider request."""
    provider = normalize_provider_name(provider_name)
    resolved_environment, resolved_operation = _runtime_context(
        operation=operation,
        environment=environment,
    )
    target = _provider_target(
        provider,
        market=market,
        capability_kind=capability_kind,
    )
    if target is None:
        return AccessDecision(
            False,
            "UNKNOWN_PROVIDER",
            f"未登记的数据提供方 {provider or '<empty>'} 默认拒绝。",
            provider,
            capability_kind,
            resolved_operation,
            resolved_environment,
        )
    source_id, capability = target
    return evaluate_source_access(
        source_id,
        capability,
        operation=resolved_operation,
        environment=resolved_environment,
        fallback=fallback,
    )


def provider_source_allowed(
    provider_name: str,
    *,
    market: Optional[str],
    capability_kind: str = "bars",
    operation: Optional[str] = None,
    environment: Optional[str] = None,
) -> bool:
    return evaluate_provider_access(
        provider_name,
        market=market,
        capability_kind=capability_kind,
        operation=operation,
        environment=environment,
    ).allowed


def stored_source_allowed(
    source: Optional[str],
    *,
    market: Optional[str],
    capability_kind: str = "bars",
    operation: Optional[str] = None,
    environment: Optional[str] = None,
) -> bool:
    """Validate a stored provenance label; unknown or mixed labels fail closed."""
    raw = str(source or "").strip()
    if not raw:
        return False
    parts = [
        part.strip()
        for part in raw.replace("/", "+").replace(",", "+").split("+")
        if part.strip()
    ]
    if not parts:
        return False
    if any(
        part.lower() in {"local_db_cache", "local_parquet_store", "historical_bars", "stock_quotes"}
        for part in parts
    ):
        return False
    return all(
        provider_source_allowed(
            part,
            market=market,
            capability_kind=capability_kind,
            operation=operation,
            environment=environment,
        )
        for part in parts
    )
