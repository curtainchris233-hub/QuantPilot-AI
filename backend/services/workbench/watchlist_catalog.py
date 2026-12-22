"""Starter watchlist, market mappings and normalized watchlist entries."""

from __future__ import annotations

import json
import logging
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from data_gateway.symbols import InvalidSymbolError, has_disallowed_control_or_whitespace, resolve_symbol_identity

logger = logging.getLogger("intelligence.workbench_service")

WATCHLIST_ROW_KEY = "personal_watchlist"
MAX_WATCHLIST_ITEMS = 1000
MAX_WATCHLIST_GROUPS = 40
MAX_GROUP_SYMBOLS = 200
MAX_PULSE_LIVE_QUOTES = 36

_FALLBACK_STARTER_WATCHLIST: List[Dict[str, Any]] = [
    {"symbol": "NVDA", "name": "NVIDIA", "group": "00｜核心投资池", "pinned": False},
    {"symbol": "AAPL", "name": "Apple", "group": "01｜科技巨头与核心关注", "pinned": False},
    {"symbol": "MSFT", "name": "Microsoft", "group": "00｜核心投资池", "pinned": False},
    {"symbol": "0700.HK", "name": "腾讯控股", "group": "13｜港股中概与全球个股", "pinned": False},
    {"symbol": "9988.HK", "name": "阿里巴巴-W", "group": "13｜港股中概与全球个股", "pinned": False},
    {"symbol": "600519.SH", "name": "贵州茅台", "group": "13｜港股中概与全球个股", "pinned": False},
    {"symbol": "SPY", "name": "SPDR S&P 500 ETF", "group": "14｜宽基与核心ETF", "pinned": False},
    {"symbol": "QQQ", "name": "Invesco QQQ Trust", "group": "14｜宽基与核心ETF", "pinned": True},
]

_FALLBACK_STARTER_GROUPS: List[Dict[str, Any]] = [
    {
        "id": "ai-core",
        "name": "AI 核心算力",
        "description": "美股 AI 基础设施与科技龙头",
        "symbols": ["NVDA", "MSFT", "AAPL", "QQQ"],
    },
    {
        "id": "hk-cn-core",
        "name": "港A 精选",
        "description": "港股科技与 A 股核心蓝筹",
        "symbols": ["0700.HK", "9988.HK", "600519.SH"],
    },
]


def _load_default_watchlist_catalog() -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    catalog_path = Path(__file__).resolve().parents[2] / "intelligence" / "default_watchlist_catalog.json"
    try:
        if catalog_path.is_file():
            raw = json.loads(catalog_path.read_text(encoding="utf-8"))
            items = raw.get("items")
            groups = raw.get("groups")
            if isinstance(items, list) and items and isinstance(groups, list) and groups:
                return items, groups
    except Exception as exc:
        logger.warning("Failed to load default_watchlist_catalog.json, using fallback: %s", exc)
    return list(_FALLBACK_STARTER_WATCHLIST), list(_FALLBACK_STARTER_GROUPS)


DEFAULT_STARTER_WATCHLIST, DEFAULT_STARTER_GROUPS = _load_default_watchlist_catalog()

# Built-in catalog group ids (defaults, not user-authored). A source import rebuilds these
# memberships exactly instead of union-merging stale built-in members into the imported groups.
BUILTIN_DEFAULT_GROUP_IDS = frozenset(
    str(group.get("id") or "").strip()
    for group in DEFAULT_STARTER_GROUPS
    if isinstance(group, dict) and str(group.get("id") or "").strip()
)

_DEFAULT_NAME_BY_SYMBOL: Dict[str, str] = {
    str(it.get("symbol") or "").upper(): str(it.get("name") or "").strip()
    for it in DEFAULT_STARTER_WATCHLIST
    if it.get("symbol") and it.get("name")
}

PULSE_BENCHMARKS: Dict[str, List[Dict[str, str]]] = {
    "us": [
        {"symbol": "SPY", "label": "SPY", "name": "标普 500 ETF", "unit": "USD"},
        {"symbol": "QQQ", "label": "QQQ", "name": "纳指 100 ETF", "unit": "USD"},
        {"symbol": "DIA", "label": "DIA", "name": "道指 ETF", "unit": "USD"},
        {"symbol": "^VIX", "label": "VIX", "name": "波动率指数", "unit": "INDEX"},
    ],
    "hk": [
        {"symbol": "2800.HK", "label": "2800.HK", "name": "盈富基金 · 恒指", "unit": "HKD"},
        {"symbol": "3033.HK", "label": "3033.HK", "name": "恒生科技 ETF", "unit": "HKD"},
    ],
    "cn": [
        {"symbol": "000300.SH", "label": "000300.SH", "name": "沪深 300", "unit": "CNY"},
        {"symbol": "399006.SZ", "label": "399006.SZ", "name": "创业板指", "unit": "CNY"},
    ],
    "macro": [
        {"symbol": "^TNX", "label": "US10Y", "name": "美债 10Y 收益率", "unit": "YIELD"},
        {"symbol": "GLD", "label": "GLD", "name": "黄金 ETF", "unit": "USD"},
    ],
}

CRYPTO_PULSE_BENCHMARKS: List[Dict[str, str]] = [
    {"symbol": "BTC-USDT", "label": "BTC-USDT", "name": "比特币现货", "unit": "USD"},
    {"symbol": "ETH-USDT", "label": "ETH-USDT", "name": "以太坊现货", "unit": "USD"},
]


def _default_group_for_market(market: str) -> str:
    if market == "hk_equity":
        return "港股"
    if market == "a_share":
        return "A股"
    if market == "crypto":
        return "加密现货"
    return "美股"


# Provenance fields carried alongside watchlist entries (source identity & historical data).
# They never replace user-authored fields (note / group / pinned / added_at / name).
_WATCHLIST_PROVENANCE_FIELDS: Tuple[str, ...] = (
    "source_code",
    "source_market",
    "instrument_type",
    "mapping_status",
    "source_rank",
    "followed_price_original_currency",
    "followed_at_beijing",
    "followed_price_is_historical",
    "quote_eligible",
    "source_groups",
    "system_groups",
    "import_status",
    "import_run_id",
    "imported_at",
)

_PENDING_IMPORT_STATUSES = frozenset({"UNRESOLVED", "INVALID"})

# Source-market codes used by the imported watchlist export -> (internal market, currency).
_SOURCE_MARKET_PROFILES: Dict[str, Tuple[str, str]] = {
    "US": ("us_equity", "USD"),
    "HK": ("hk_equity", "HKD"),
    "SH": ("a_share", "CNY"),
    "SZ": ("a_share", "CNY"),
    "HAS": ("crypto", "USD"),
    "AU": ("australia_equity", "AUD"),
    "DE": ("germany_equity", "EUR"),
    "UK": ("uk_equity", "GBP"),
    "JP": ("japan_equity", "JPY"),
    "NA": ("unlisted_reference", ""),
}

_MAPPING_STATUS_PENDING_REASON: Dict[str, str] = {
    "needs_option_support": "待处理：期权合约暂不支持，已保留原始代码与历史关注价",
    "needs_market_support": "待处理：暂不支持该市场，已保留原始代码与历史关注价",
    "needs_identity_resolution": "待处理：无法确认真实标的身份，已保留平台原始记录",
    "pending_provider_validation": "待处理：行情源尚未完成代码映射，已保留原始记录",
}

_SOURCE_MARKET_LABEL_ZH: Dict[str, str] = {
    "US": "美股",
    "HK": "港股",
    "SH": "沪市",
    "SZ": "深市",
    "HAS": "数字资产",
    "AU": "澳股",
    "DE": "德股",
    "UK": "英股",
    "JP": "日股",
    "NA": "未上市/场外",
}


def _clean_provenance_value(value: Any) -> Any:
    """Return a JSON-safe, bounded provenance value (lists reduced to short string lists)."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, str)):
        return value[:160] if isinstance(value, str) else value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (list, tuple)):
        out: List[str] = []
        for item in value[:12]:
            text = str(item).strip()[:80]
            if text:
                out.append(text)
        return out
    return None


def _copy_provenance_fields(target: Dict[str, Any], raw: Dict[str, Any]) -> Dict[str, Any]:
    for key in _WATCHLIST_PROVENANCE_FIELDS:
        if key in raw and raw[key] is not None:
            cleaned = _clean_provenance_value(raw[key])
            if cleaned is not None:
                target[key] = cleaned
    return target


def _looks_like_pending_entry(raw: Dict[str, Any]) -> bool:
    """True only for entries explicitly persisted by the bulk importer as awaiting resolution."""
    if not isinstance(raw, dict):
        return False
    if raw.get("pending") is True:
        return True
    return str(raw.get("import_status") or "").strip().upper() in _PENDING_IMPORT_STATUSES


def _pending_reason_zh(
    *,
    mapping_status: str = "",
    instrument_type: str = "",
    source_market: str = "",
    resolve_error: Optional[BaseException] = None,
    provided_reason: str = "",
) -> str:
    reason = str(provided_reason or "").strip()
    if reason:
        return reason[:160]
    mapping = str(mapping_status or "").strip().lower()
    if mapping in _MAPPING_STATUS_PENDING_REASON:
        return _MAPPING_STATUS_PENDING_REASON[mapping]
    if str(instrument_type or "").strip().lower() == "option_contract":
        return _MAPPING_STATUS_PENDING_REASON["needs_option_support"]
    market_label = _SOURCE_MARKET_LABEL_ZH.get(str(source_market or "").strip().upper())
    if market_label and str(source_market or "").strip().upper() not in {"US", "HK", "SH", "SZ", "HAS"}:
        return f"待处理：暂不支持{market_label}市场的代码格式，已保留原始记录"
    detail = str(resolve_error or "").strip().splitlines()[0][:80] if resolve_error else ""
    return f"待处理：无法规范化代码{('（' + detail + '）') if detail else ''}，已保留原始记录"


def _normalize_pending_watchlist_entry(raw: Dict[str, Any], now_iso: Optional[str] = None) -> Dict[str, Any]:
    """Preserve an un-normalizable source item as a visible `待处理` watchlist entry.

    Raises ``InvalidSymbolError`` when there is no usable raw source identity at all, so callers
    can keep their existing drop-corrupt-row behaviour for arbitrary payloads.
    """
    if not isinstance(raw, dict):
        raise InvalidSymbolError("Pending watchlist entry must be an object.")
    code = ""
    for key in ("symbol", "source_code", "canonical_symbol"):
        candidate = raw.get(key)
        if isinstance(candidate, str) and candidate.strip():
            code = candidate.strip()
            break
    if not code:
        raise InvalidSymbolError("Pending watchlist entry is missing a source code.")
    if has_disallowed_control_or_whitespace(code):
        raise InvalidSymbolError(f"Invalid control or whitespace characters in pending code: {code!r}")
    if len(code) > 64:
        raise InvalidSymbolError(f"Pending source code too long (max 64 chars): {code!r}")

    source_market = str(raw.get("source_market") or "").strip().upper()
    market, currency = _SOURCE_MARKET_PROFILES.get(
        source_market,
        (f"{source_market.lower()}_market" if source_market else "unresolved", ""),
    )
    source_groups = _clean_provenance_value(raw.get("source_groups") or raw.get("custom_groups")) or []
    if not isinstance(source_groups, list):
        source_groups = []
    group = str(raw.get("group") or "").strip()
    if not group:
        group = str(source_groups[0]).strip() if source_groups else "待处理（未识别）"
    reason = _pending_reason_zh(
        mapping_status=str(raw.get("mapping_status") or ""),
        instrument_type=str(raw.get("instrument_type") or ""),
        source_market=source_market,
        provided_reason=str(raw.get("pending_reason") or raw.get("note") or ""),
    )
    added_at = str(raw.get("added_at") or "").strip() or (now_iso or datetime.now(timezone.utc).isoformat())
    entry: Dict[str, Any] = {
        "symbol": code,
        "canonical_symbol": code,
        "name": str(raw.get("name") or "").strip()[:80] or code,
        "market": market,
        "currency": currency,
        "market_timezone": "",
        "group": group[:48],
        "note": reason[:120],
        "pinned": bool(raw.get("pinned", False)),
        "added_at": added_at,
        "pending": True,
        "import_status": str(raw.get("import_status") or "UNRESOLVED").strip().upper() or "UNRESOLVED",
        "pending_reason": reason[:160],
    }
    _copy_provenance_fields(entry, raw)
    return entry


def _normalize_watchlist_entry(raw: Dict[str, Any], now_iso: Optional[str] = None) -> Dict[str, Any]:
    sym_raw = str(raw.get("symbol") or raw.get("canonical_symbol") or "").strip()
    ident = resolve_symbol_identity(sym_raw)
    canon = ident["canonical"]
    group = str(raw.get("group") or "").strip() or _default_group_for_market(ident["market"])
    name = str(raw.get("name") or "").strip()[:80] or _DEFAULT_NAME_BY_SYMBOL.get(canon, "")
    note = str(raw.get("note") or "").strip()[:120]
    pinned = bool(raw.get("pinned", False))
    added_at = str(raw.get("added_at") or "").strip() or (now_iso or datetime.now(timezone.utc).isoformat())
    entry = {
        "symbol": canon,
        "canonical_symbol": canon,
        "name": name or canon,
        "market": ident["market"],
        "currency": ident["currency"],
        "market_timezone": ident["timezone"],
        "group": group,
        "note": note,
        "pinned": pinned,
        "added_at": added_at,
    }
    return _copy_provenance_fields(entry, raw)
