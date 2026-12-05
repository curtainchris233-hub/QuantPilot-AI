"""Unified securities directory search and four-level data coverage.

The service is intentionally read-only and never issues upstream quote or bar
requests. Search reads the current catalog only. Coverage derives its facts from
persisted quote snapshots and locally available daily bars, so unavailable data
is reported as unavailable instead of being inferred from a ticker symbol.
"""

from __future__ import annotations

import json
import math
import re
import time
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from sqlalchemy import func, text

from data_gateway.providers import MARKET_BAR_PROVIDERS, MARKET_QUOTE_PROVIDERS
from data_gateway.access_policy import AccessOperation
from data_gateway.source_guard import stored_source_allowed
from data_gateway.symbols import (
    SUPPORT_INVALID,
    SUPPORT_NEEDS_MARKET,
    SUPPORT_NEEDS_OPTION,
    SUPPORT_SUPPORTED,
    SUPPORT_UNSUPPORTED,
    SUPPORT_UNRESOLVED,
    classify_instrument,
    has_disallowed_control_or_whitespace,
    resolve_symbol_identity,
)
from database import SessionLocal, ensure_intelligence_tables, ensure_market_tables
from intelligence.workbench_service import (
    get_public_watchlist,
    get_watchlist,
    list_public_watchlist_groups,
    list_watchlist_groups,
)
from models.market import HistoricalBar, StockQuote
from models.market_manifest import ParquetSnapshotManifest
from services.market_calendar import (
    QUOTE_FRESHNESS_EXPIRED,
    QUOTE_FRESHNESS_ALLOWED_QUALITY_STATUSES,
    assess_quote_freshness,
)
from storage.local_market_store import local_market_store

MIN_ANALYSIS_BARS = 250
MAX_SEARCH_LIMIT = 100
MAX_COVERAGE_ITEMS = 1000
MAX_QUERY_LENGTH = 80

CATALOG_SOURCE_OWNER = "personal_watchlist"
CATALOG_SOURCE_PUBLIC = "builtin_watchlist_catalog"

SIMULATION_SUPPORTED_MARKET_CODES = frozenset({"US", "HK", "CN", "CRYPTO"})
SIMULATION_SUPPORTED_INSTRUMENT_TYPES = frozenset({"equity", "etf", "crypto"})

MARKET_LABEL_ZH: Dict[str, str] = {
    "US": "美股",
    "HK": "港股",
    "CN": "A股",
    "CRYPTO": "加密现货",
    "UK": "英国",
    "DE": "德国",
    "AU": "澳大利亚",
    "JP": "日本",
    "FR": "法国",
    "NL": "荷兰",
    "CH": "瑞士",
    "CA": "加拿大",
    "SG": "新加坡",
    "IN": "印度",
    "UNKNOWN": "待识别",
}

MARKET_SEARCH_TERMS: Dict[str, Tuple[str, ...]] = {
    "US": ("美股", "美国", "us", "usa"),
    "HK": ("港股", "香港", "hk", "hkex"),
    "CN": ("a股", "沪深", "中国", "cn"),
    "CRYPTO": ("加密", "数字货币", "crypto", "okx"),
    "UK": ("英国", "英股", "uk", "lse"),
    "DE": ("德国", "德股", "de"),
    "AU": ("澳大利亚", "澳股", "au", "asx"),
    "JP": ("日本", "日股", "jp", "tse"),
    "UNKNOWN": ("待识别", "unknown", "未识别"),
}

MARKET_SORT_ORDER: Dict[str, int] = {
    "US": 0,
    "HK": 1,
    "CN": 2,
    "CRYPTO": 3,
    "UK": 4,
    "DE": 5,
    "AU": 6,
    "JP": 7,
    "FR": 8,
    "NL": 9,
    "CH": 10,
    "CA": 11,
    "SG": 12,
    "IN": 13,
    "UNKNOWN": 99,
}

LEVEL_DEFINITIONS: Dict[str, str] = {
    "A": "已出现在当前证券目录中。公开访问只使用内置目录，不读取个人自选。",
    "B": "本地行情表中已有一条真实、通过市场交易状态与时龄校验的最新报价快照。本次覆盖统计不代发网络行情请求。",
    "C": "本地历史日线表或本地 Parquet 快照中至少有 250 个有效收盘日。只读本地数据，不向供应商拉取。",
    "D": "身份门禁通过、属于本地模拟盘支持的股票、ETF 或加密现货，并同时具备新鲜报价和至少 250 根真实日线。",
}

_ASHARE_CANON_RE = re.compile(r"^(\d{6})\.(SH|SS|SZ|BJ)$")
_ASHARE_PREFIX_RE = re.compile(r"^(SH|SZ|BJ)(\d{6})$")
_ASHARE_SUFFIX_RE = re.compile(r"^(\d{6})(SH|SS|SZ|BJ)$")
_HK_CANON_RE = re.compile(r"^(\d{1,5})\.HK$")
_HK_PREFIX_RE = re.compile(r"^HK(\d{1,5})$")
_INDEX_LABEL_RE = re.compile(r"^\.([A-Z][A-Z0-9]{0,14})(?:\.US)?$")


class InvalidDirectoryQuery(ValueError):
    """Raised when a directory search query or filter is malformed."""


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(value: Optional[datetime] = None) -> str:
    return (value or _utc_now()).isoformat()


def _db_iso(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, datetime):
        dt = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc).isoformat()
    return str(value)


def _text(value: Any, limit: int = 160) -> str:
    if value is None or isinstance(value, bool):
        return ""
    return str(value).strip()[:limit]


def _norm(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).strip().casefold()
    return " ".join(text.split())


def _unique_strings(values: Iterable[Any], *, limit: int = 160) -> List[str]:
    out: List[str] = []
    seen = set()
    for value in values:
        text = _text(value, limit)
        key = _norm(text)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def _list_values(value: Any) -> List[Any]:
    if isinstance(value, (list, tuple)):
        return list(value)
    if isinstance(value, str) and value.strip():
        return [value]
    return []


def _market_label(market_code: str) -> str:
    return MARKET_LABEL_ZH.get(market_code, market_code or "待识别")


def _market_sort_key(market_code: str) -> Tuple[int, str]:
    return (MARKET_SORT_ORDER.get(market_code, 50), market_code)


def _normalize_market_filter(raw_market: Optional[str]) -> Optional[str]:
    if raw_market is None:
        return None
    clean = _text(raw_market, 24).upper()
    if not clean or clean == "ALL":
        return None
    if has_disallowed_control_or_whitespace(clean):
        raise InvalidDirectoryQuery("市场筛选包含控制字符或非常规空白。")
    return clean


def _validate_query(raw_query: str) -> str:
    if not isinstance(raw_query, str):
        raise InvalidDirectoryQuery("搜索关键词必须是文本。")
    if has_disallowed_control_or_whitespace(raw_query):
        raise InvalidDirectoryQuery("搜索关键词包含控制字符或非常规空白。")
    query = unicodedata.normalize("NFKC", raw_query).strip()
    if not query:
        raise InvalidDirectoryQuery("请输入证券代码、名称、交易所或分组。")
    if len(query) > MAX_QUERY_LENGTH:
        raise InvalidDirectoryQuery(f"搜索关键词最多 {MAX_QUERY_LENGTH} 个字符。")
    return query


def _clamp_int(value: Any, default: int, minimum: int, maximum: int) -> int:
    if isinstance(value, bool):
        return default
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return default
    return max(minimum, min(maximum, parsed))


def _finite_positive(value: Any) -> Optional[float]:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _normalize_explicit_code(source_code: str, source_market: str) -> str:
    upper = source_code.upper()
    if source_market in {"SH", "SS", "SZ", "BJ"} and re.fullmatch(r"\d{6}", upper):
        exchange = "SH" if source_market == "SS" else source_market
        return f"{upper}.{exchange}"
    if source_market == "HK" and upper.isdigit() and len(upper) <= 5:
        number = int(upper)
        if number > 0:
            return f"{number:04d}.HK"
    ashare_prefix = _ASHARE_PREFIX_RE.match(upper)
    if ashare_prefix:
        return f"{ashare_prefix.group(2)}.{ashare_prefix.group(1)}"
    ashare_suffix = _ASHARE_SUFFIX_RE.match(upper)
    if ashare_suffix:
        suffix = "SH" if ashare_suffix.group(2) == "SS" else ashare_suffix.group(2)
        return f"{ashare_suffix.group(1)}.{suffix}"
    hk_prefix = _HK_PREFIX_RE.match(upper)
    if hk_prefix:
        number = int(hk_prefix.group(1))
        if number > 0:
            return f"{number:04d}.HK"
    return source_code


def _classify_item(raw_item: Mapping[str, Any]) -> Dict[str, str]:
    source_market = _text(raw_item.get("source_market"), 24).upper()
    source_code = _text(
        raw_item.get("source_code")
        or raw_item.get("symbol")
        or raw_item.get("canonical_symbol"),
        80,
    )
    normalized_code = _normalize_explicit_code(source_code, source_market)
    classification = classify_instrument(normalized_code, source_market or None)
    if classification.get("support_status") == SUPPORT_INVALID:
        variants = [
            _text(raw_item.get("canonical_symbol"), 80),
            _text(raw_item.get("canonical_candidate"), 80),
        ]
        ashare_prefix = _ASHARE_PREFIX_RE.match(source_code.upper())
        ashare_suffix = _ASHARE_SUFFIX_RE.match(source_code.upper())
        if ashare_prefix:
            variants.append(f"{ashare_prefix.group(2)}.{ashare_prefix.group(1)}")
        if ashare_suffix:
            suffix = "SH" if ashare_suffix.group(2) == "SS" else ashare_suffix.group(2)
            variants.append(f"{ashare_suffix.group(1)}.{suffix}")
        hk_prefix = _HK_PREFIX_RE.match(source_code.upper())
        if hk_prefix:
            variants.append(f"{int(hk_prefix.group(1)):04d}.HK")
        if source_market == "HK" and source_code.isdigit() and len(source_code) <= 5:
            variants.append(f"{int(source_code):04d}.HK")
        for alternate in _unique_strings(variants, limit=80):
            if alternate in {source_code, normalized_code}:
                continue
            alt_classification = classify_instrument(alternate, source_market or None)
            if alt_classification.get("support_status") != SUPPORT_INVALID:
                classification = alt_classification
                break
    return classification


def _resolved_route_identity(canonical_symbol: str) -> Optional[Dict[str, str]]:
    try:
        return resolve_symbol_identity(canonical_symbol)
    except Exception:
        return None


def _quote_route_support(classification: Mapping[str, str]) -> Tuple[bool, str]:
    if classification.get("support_status") != SUPPORT_SUPPORTED:
        return False, _support_gate_reason(classification)
    canonical = _text(classification.get("canonical"), 80)
    ident = _resolved_route_identity(canonical)
    if ident is None:
        return False, "规范代码无法通过行情身份解析，不能发起报价请求。"
    market = ident.get("market") or ""
    if market not in MARKET_QUOTE_PROVIDERS:
        return False, f"行情路由尚未接入 {market or '未知'} 市场。"
    return True, ""


def _analysis_route_support(classification: Mapping[str, str]) -> Tuple[bool, str]:
    if classification.get("support_status") != SUPPORT_SUPPORTED:
        return False, _support_gate_reason(classification)
    canonical = _text(classification.get("canonical"), 80)
    ident = _resolved_route_identity(canonical)
    if ident is None:
        return False, "规范代码无法通过历史行情身份解析。"
    market = ident.get("market") or ""
    if market not in MARKET_BAR_PROVIDERS:
        return False, f"历史日线路由尚未接入 {market or '未知'} 市场。"
    return True, ""


def _simulation_route_support(classification: Mapping[str, str]) -> Tuple[bool, str]:
    gate_ok, gate_reason = _analysis_route_support(classification)
    if not gate_ok:
        return False, gate_reason
    instrument_type = classification.get("instrument_type") or "unknown"
    if instrument_type not in SIMULATION_SUPPORTED_INSTRUMENT_TYPES:
        return False, f"{instrument_type} 仅可研究，不属于本地模拟盘可买卖品种。"
    market_code = classification.get("market_code") or "UNKNOWN"
    if market_code not in SIMULATION_SUPPORTED_MARKET_CODES:
        return False, f"本地模拟盘尚未支持 {_market_label(market_code)} 市场。"
    canonical = _text(classification.get("canonical"), 80)
    ident = _resolved_route_identity(canonical)
    if ident is None or ident.get("market") not in {"us_equity", "hk_equity", "a_share", "crypto"}:
        return False, "规范代码不属于本地模拟盘支持的证券身份。"
    return True, ""


def _support_gate_reason(classification: Mapping[str, str]) -> str:
    status = classification.get("support_status") or SUPPORT_UNRESOLVED
    reason = _text(classification.get("reason_zh"), 180)
    if reason:
        return f"身份门禁未通过：{reason}"
    if status == SUPPORT_NEEDS_MARKET:
        return "身份门禁未通过：当前市场尚未接入。"
    if status == SUPPORT_NEEDS_OPTION:
        return "身份门禁未通过：期权行情权限尚未启用。"
    if status == SUPPORT_UNSUPPORTED:
        return "身份门禁未通过：当前行情接口不支持该品种。"
    if status == SUPPORT_UNRESOLVED:
        return "身份门禁未通过：无法确认真实标的身份。"
    if status == SUPPORT_INVALID:
        return "身份门禁未通过：代码格式无效。"
    return "身份门禁未通过。"


def _symbol_aliases(
    *,
    raw_code: str,
    canonical: str,
    source_market: str,
    classification: Mapping[str, str],
) -> List[str]:
    aliases: List[str] = []

    def add(value: Any) -> None:
        text = _text(value, 80).upper()
        if text:
            aliases.append(text)

    add(raw_code)
    add(canonical)
    add(_text(classification.get("venue"), 32))
    add(source_market)

    ashare_match = _ASHARE_CANON_RE.match(canonical.upper())
    if ashare_match:
        digits, exchange = ashare_match.group(1), ashare_match.group(2)
        exchange = "SH" if exchange == "SS" else exchange
        add(digits)
        add(f"{exchange}{digits}")
        add(f"{digits}{exchange}")
        if exchange == "SH":
            add(f"{digits}.SS")
            add(f"{digits}SS")

    hk_match = _HK_CANON_RE.match(canonical.upper())
    if hk_match:
        digits = hk_match.group(1)
        number = int(digits)
        add(digits)
        add(str(number))
        add(f"{number:04d}")
        add(f"{number:05d}")
        add(f"{number}.HK")
        add(f"{number:04d}.HK")
        add(f"{number:05d}.HK")
        add(f"HK{number:04d}")
        add(f"HK{number:05d}")

    upper_canonical = canonical.upper()
    if upper_canonical.startswith("^"):
        add(upper_canonical[1:])
    if upper_canonical.endswith(".US"):
        add(upper_canonical[:-3])
    else:
        resolved = _resolved_route_identity(upper_canonical)
        if resolved is not None and resolved.get("market") == "us_equity":
            add(f"{upper_canonical}.US")
    if "." in upper_canonical:
        add(upper_canonical.replace(".", "-"))
    if "-" in upper_canonical:
        add(upper_canonical.replace("-", "."))
    if classification.get("instrument_type") == "crypto":
        add(upper_canonical.replace("-", ""))
        add(upper_canonical.replace("-", "/"))

    index_label = _INDEX_LABEL_RE.match(upper_canonical)
    if index_label:
        base = index_label.group(1)
        add(f".{base}")
        add(base)
        add(f"^{base}")

    for suffix in (".US", ".UK", ".AU", ".JP", ".DE", ".L", ".AX", ".T", ".NA", ".HAS"):
        if upper_canonical.endswith(suffix) and len(upper_canonical) > len(suffix):
            base = upper_canonical[: -len(suffix)]
            if len(base) >= 2:
                add(base)
            break

    return _unique_strings(aliases, limit=80)


def _new_entry(item: Mapping[str, Any], classification: Mapping[str, str], catalog_source: str) -> Dict[str, Any]:
    source_market = _text(item.get("source_market"), 24).upper()
    source_exchange = _text(item.get("exchange") or item.get("venue"), 32)
    source_identity = bool(
        item.get("source_code")
        or item.get("source_codes")
        or item.get("source_rank") is not None
    )
    raw_code = _text(
        item.get("source_code")
        or item.get("symbol")
        or item.get("canonical_candidate")
        or item.get("canonical_symbol"),
        80,
    )
    canonical = _text(
        item.get("canonical_symbol")
        or item.get("canonical_candidate")
        or item.get("symbol")
        or classification.get("canonical"),
        80,
    )
    if classification.get("support_status") in {
        SUPPORT_SUPPORTED,
        SUPPORT_NEEDS_MARKET,
        SUPPORT_NEEDS_OPTION,
        SUPPORT_UNSUPPORTED,
        SUPPORT_UNRESOLVED,
    }:
        canonical = _text(classification.get("canonical") or canonical, 80)
    canonical = canonical or raw_code
    name = _text(item.get("name") or item.get("source_name"), 80) or canonical
    market_code = _text(classification.get("market_code"), 16) or "UNKNOWN"
    instrument_type = _text(classification.get("instrument_type"), 24) or "unknown"
    ident = _resolved_route_identity(canonical)
    internal_market = _text(ident.get("market"), 32) if ident else ""
    groups = _unique_strings(
        [
            item.get("group"),
            *_list_values(item.get("source_groups")),
            *_list_values(item.get("custom_groups")),
            *_list_values(item.get("system_groups")),
        ],
        limit=48,
    )
    quote_route_ok, quote_route_reason = _quote_route_support(classification)
    analysis_route_ok, analysis_route_reason = _analysis_route_support(classification)
    simulation_route_ok, simulation_route_reason = _simulation_route_support(classification)
    entry = {
        "identity_key": classification.get("identity_key") or f"{market_code}:{canonical}",
        "canonical_symbol": canonical,
        "raw_code": raw_code,
        "source_code": raw_code or canonical,
        "source_identity": source_identity,
        "source_row_count": 1 if source_identity else 0,
        "source_codes": _unique_strings(
            [raw_code, canonical, item.get("canonical_candidate")],
            limit=80,
        ),
        "source_markets": _unique_strings([source_market], limit=24),
        "source_market": source_market,
        "name": name,
        "names": _unique_strings([name], limit=80),
        "display_name": name or canonical,
        "market_code": market_code,
        "market_label_zh": _market_label(market_code),
        "internal_market": internal_market,
        "venue": _text(classification.get("venue"), 32),
        "exchange": source_exchange or _text(classification.get("venue"), 32) or source_market,
        "currency": _text(classification.get("currency"), 16),
        "timezone": _text(classification.get("timezone"), 64),
        "instrument_type": instrument_type,
        "support_status": classification.get("support_status") or SUPPORT_UNRESOLVED,
        "support_reason_zh": _text(classification.get("reason_zh"), 180),
        "directory_included": True,
        "catalog_origins": [catalog_source],
        "catalog_source": catalog_source,
        "source_rank": item.get("source_rank"),
        "import_status": _text(item.get("import_status"), 32),
        "pending": bool(item.get("pending", False)),
        "groups": groups,
        "quote_route_eligible": quote_route_ok,
        "quote_route_reason_zh": quote_route_reason,
        "analysis_route_eligible": analysis_route_ok,
        "analysis_route_reason_zh": analysis_route_reason,
        "simulation_route_eligible": simulation_route_ok,
        "simulation_route_reason_zh": simulation_route_reason,
        "_aliases": _symbol_aliases(
            raw_code=raw_code,
            canonical=canonical,
            source_market=source_market,
            classification=classification,
        ),
        "_name_keys": {_norm(name)},
        "_group_keys": {_norm(group) for group in groups},
        "_market_terms": {_norm(term) for term in MARKET_SEARCH_TERMS.get(market_code, ())},
    }
    return entry


def _merge_entry(target: Dict[str, Any], incoming: Mapping[str, Any]) -> None:
    for key in ("source_codes", "source_markets", "names", "groups", "catalog_origins"):
        combined = _unique_strings(
            [*(target.get(key) or []), *(incoming.get(key) or [])],
            limit=80 if key in {"source_codes", "names"} else 48,
        )
        target[key] = combined
    target["_aliases"] = _unique_strings(
        [*(target.get("_aliases") or []), *(incoming.get("_aliases") or [])],
        limit=80,
    )
    target["_name_keys"] = set(target.get("_name_keys") or set()) | set(incoming.get("_name_keys") or set())
    target["_group_keys"] = set(target.get("_group_keys") or set()) | set(incoming.get("_group_keys") or set())
    target["_market_terms"] = set(target.get("_market_terms") or set()) | set(incoming.get("_market_terms") or set())
    target["source_identity"] = bool(
        target.get("source_identity") or incoming.get("source_identity")
    )
    target["source_row_count"] = int(target.get("source_row_count") or 0) + int(
        incoming.get("source_row_count") or 0
    )
    if not target.get("name") or target.get("name") == target.get("canonical_symbol"):
        target["name"] = incoming.get("name") or target.get("name")
        target["display_name"] = target.get("name") or target.get("canonical_symbol")
    for key in (
        "venue",
        "exchange",
        "currency",
        "timezone",
        "source_market",
        "import_status",
    ):
        if not target.get(key) and incoming.get(key):
            target[key] = incoming[key]
    if incoming.get("source_rank") is not None and target.get("source_rank") is None:
        target["source_rank"] = incoming["source_rank"]


def _group_member_codes(raw_group: Mapping[str, Any]) -> List[str]:
    codes: List[str] = []
    symbols = raw_group.get("symbols")
    if isinstance(symbols, list):
        for symbol in symbols:
            text = _text(symbol, 80)
            if text:
                codes.append(text)
    members = raw_group.get("members")
    if isinstance(members, list):
        for member in members:
            if isinstance(member, Mapping):
                text = _text(member.get("source_code") or member.get("symbol"), 80)
                if text:
                    codes.append(text)
    return _unique_strings(codes, limit=80)


def build_catalog_entries(
    items: Sequence[Mapping[str, Any]],
    groups: Sequence[Mapping[str, Any]] = (),
    *,
    catalog_source: str,
    catalog_updated_at: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Build a de-duplicated, searchable directory from watchlist/source records."""
    entries: Dict[str, Dict[str, Any]] = {}
    lookup: Dict[str, str] = {}
    ordered_keys: List[str] = []

    for raw_item in items:
        if not isinstance(raw_item, Mapping):
            continue
        classification = _classify_item(raw_item)
        entry = _new_entry(raw_item, classification, catalog_source)
        entry["catalog_updated_at"] = catalog_updated_at
        key = entry["identity_key"]
        if key in entries:
            _merge_entry(entries[key], entry)
        else:
            entries[key] = entry
            ordered_keys.append(key)
        for code in (
            entry.get("source_code"),
            entry.get("raw_code"),
            entry.get("canonical_symbol"),
            *(entry.get("source_codes") or []),
            *(entry.get("_aliases") or []),
        ):
            normalized = _norm(code)
            if normalized:
                lookup.setdefault(normalized, key)

    for raw_group in groups:
        if not isinstance(raw_group, Mapping):
            continue
        group_name = _text(raw_group.get("name"), 48)
        if not group_name:
            continue
        for member_code in _group_member_codes(raw_group):
            key = lookup.get(_norm(member_code))
            if key is None:
                pseudo_item = {
                    "symbol": member_code,
                    "canonical_symbol": member_code,
                    "name": "",
                    "group": group_name,
                }
                classification = _classify_item(pseudo_item)
                entry = _new_entry(pseudo_item, classification, catalog_source)
                entry["catalog_updated_at"] = catalog_updated_at
                entry["catalog_origins"] = _unique_strings(
                    [catalog_source, f"group:{group_name}"], limit=80
                )
                key = entry["identity_key"]
                if key in entries:
                    _merge_entry(entries[key], entry)
                else:
                    entries[key] = entry
                    ordered_keys.append(key)
                for code in (
                    entry.get("source_code"),
                    entry.get("canonical_symbol"),
                    *(entry.get("_aliases") or []),
                ):
                    normalized = _norm(code)
                    if normalized:
                        lookup.setdefault(normalized, key)
            target = entries.get(key)
            if target is None:
                continue
            target["groups"] = _unique_strings([*(target.get("groups") or []), group_name], limit=48)
            target["_group_keys"] = set(target.get("_group_keys") or set()) | {_norm(group_name)}
            if f"group:{group_name}" not in target["catalog_origins"]:
                target["catalog_origins"].append(f"group:{group_name}")

    return [entries[key] for key in ordered_keys]


def load_catalog(public_only: bool) -> Dict[str, Any]:
    """Load the public built-in catalog or the owner's persisted personal catalog."""
    catalog_error: Optional[str] = None
    if public_only:
        watchlist = get_public_watchlist()
        group_payload = list_public_watchlist_groups()
        items = list(watchlist.get("items") or [])
        groups = list(group_payload.get("groups") or [])
        updated_at = None
        persisted = False
        source = CATALOG_SOURCE_PUBLIC
    else:
        try:
            ensure_intelligence_tables()
            db = SessionLocal()
            try:
                db.execute(text("SELECT 1"))
            finally:
                db.close()
        except Exception as exc:
            catalog_error = f"{type(exc).__name__}: {str(exc)[:180]}"

        if catalog_error:
            watchlist = {"items": [], "persisted": False, "updated_at": None}
            group_payload = {"groups": []}
        else:
            try:
                watchlist = get_watchlist()
            except Exception as exc:
                catalog_error = f"{type(exc).__name__}: {str(exc)[:180]}"
                watchlist = {"items": [], "persisted": False, "updated_at": None}
            try:
                group_payload = list_watchlist_groups()
            except Exception as exc:
                if catalog_error is None:
                    catalog_error = f"{type(exc).__name__}: {str(exc)[:180]}"
                group_payload = {"groups": []}
        items = list(watchlist.get("items") or [])
        groups = list(group_payload.get("groups") or [])
        updated_at = watchlist.get("updated_at")
        persisted = bool(watchlist.get("persisted"))
        source = CATALOG_SOURCE_OWNER
    entries = build_catalog_entries(
        items,
        groups,
        catalog_source=source,
        catalog_updated_at=updated_at,
    )
    return {
        "entries": entries,
        "scope": "public" if public_only else "owner",
        "catalog_source": source,
        "catalog_persisted": persisted,
        "catalog_updated_at": updated_at,
        "catalog_count": len(entries),
        "catalog_available": catalog_error is None,
        "catalog_error": catalog_error,
    }


def _clean_public_entry(entry: Mapping[str, Any]) -> Dict[str, Any]:
    return {key: value for key, value in entry.items() if not key.startswith("_")}


def _match_entry(entry: Mapping[str, Any], query_key: str) -> Tuple[int, List[str]]:
    score = 0
    fields: List[str] = []
    canonical_key = _norm(entry.get("canonical_symbol"))
    source_keys = {_norm(code) for code in entry.get("source_codes") or []}
    aliases = {_norm(alias) for alias in entry.get("_aliases") or []}
    numeric_aliases = {
        alias.lstrip("0") or "0"
        for alias in aliases
        if alias.isdigit() and len(alias) >= 3
    }
    names = set(entry.get("_name_keys") or set())
    groups = set(entry.get("_group_keys") or set())
    market_terms = set(entry.get("_market_terms") or set())
    venue_terms = {
        term
        for term in (
            _norm(entry.get("venue")),
            _norm(entry.get("exchange")),
            _norm(entry.get("source_market")),
        )
        if term
    }

    if query_key == _norm(entry.get("source_code")):
        score = 1400
        fields.append("source_code")
    elif query_key == canonical_key:
        score = 1350
        fields.append("canonical_symbol")
    elif query_key in aliases:
        score = 1200
        fields.append("symbol_alias")
    elif (
        len(query_key) >= 3
        and len(query_key) <= 6
        and query_key.isdigit()
        and (query_key.lstrip("0") or "0") in numeric_aliases
    ):
        score = 1180
        fields.append("numeric_zero_variant")
    elif query_key in names:
        score = 1150
        fields.append("name")
    elif len(query_key) >= 2 and any(alias.startswith(query_key) for alias in aliases):
        score = 1000
        fields.append("symbol_prefix")
    elif len(query_key) >= 2 and any(name.startswith(query_key) for name in names):
        score = 950
        fields.append("name_prefix")
    elif len(query_key) >= 2 and any(query_key in alias for alias in aliases):
        score = 850
        fields.append("symbol_substring")
    elif len(query_key) >= 2 and any(query_key in name for name in names):
        score = 800
        fields.append("name_substring")
    elif any(
        query_key == term or (len(query_key) >= 2 and query_key in term)
        for term in venue_terms
    ):
        score = 650
        fields.append("exchange")
    elif query_key in groups:
        score = 600
        fields.append("group")
    elif len(query_key) >= 2 and any(group.startswith(query_key) for group in groups):
        score = 560
        fields.append("group_prefix")
    elif len(query_key) >= 2 and any(query_key in group for group in groups):
        score = 520
        fields.append("group_substring")
    elif query_key in market_terms or any(
        len(query_key) >= 2 and term.startswith(query_key) for term in market_terms
    ):
        score = 450
        fields.append("market")

    if score and query_key in source_keys and "source_code" not in fields:
        fields.append("source_code_alias")
    return score, fields


def search_directory(
    query: str,
    *,
    public_only: bool,
    market: Optional[str] = None,
    limit: int = 20,
    include_unsupported: bool = True,
) -> Dict[str, Any]:
    """Search the catalog without issuing any quote or historical-bar request."""
    started = time.perf_counter()
    raw_query = _validate_query(query)
    query_key = _norm(raw_query)
    market_filter = _normalize_market_filter(market)
    clean_limit = _clamp_int(limit, 20, 1, MAX_SEARCH_LIMIT)
    catalog = load_catalog(public_only)
    ranked: List[Tuple[int, int, Tuple[int, str], Dict[str, Any], List[str]]] = []

    for entry in catalog["entries"]:
        if market_filter and entry.get("market_code") != market_filter:
            continue
        if not include_unsupported and entry.get("support_status") != SUPPORT_SUPPORTED:
            continue
        score, fields = _match_entry(entry, query_key)
        if not score:
            continue
        ranked.append(
            (
                -score,
                0 if entry.get("support_status") == SUPPORT_SUPPORTED else 1,
                _market_sort_key(entry.get("market_code") or "UNKNOWN"),
                entry,
                fields,
            )
        )
    ranked.sort(key=lambda item: (item[0], item[1], item[2], item[3]["canonical_symbol"]))
    total_matches = len(ranked)
    items = []
    for neg_score, _, _, entry, fields in ranked[:clean_limit]:
        result = _clean_public_entry(entry)
        result["symbol"] = entry.get("canonical_symbol")
        result["market"] = entry.get("market_code")
        result["reason_zh"] = entry.get("support_reason_zh") or None
        result["supported"] = entry.get("support_status") == SUPPORT_SUPPORTED
        result["relevance"] = -neg_score
        result["matched_fields"] = fields
        result["directory_groups"] = list(entry.get("groups") or [])
        result["coverage_note_zh"] = (
            "搜索只确认目录收录与身份门禁，不拉取行情或日线；四级数据状态请查看覆盖接口。"
        )
        items.append(result)

    return {
        "query": raw_query,
        "normalized_query": query_key,
        "market_filter": market_filter,
        "scope": catalog["scope"],
        "catalog_source": catalog["catalog_source"],
        "catalog_persisted": catalog["catalog_persisted"],
        "catalog_updated_at": catalog["catalog_updated_at"],
        "catalog_count": catalog["catalog_count"],
        "catalog_available": catalog["catalog_available"],
        "catalog_error": catalog["catalog_error"],
        "warnings": (
            ["个人自选目录暂时无法读取；未使用内置目录冒充个人目录。"]
            if catalog["catalog_error"]
            else []
        ),
        "count": len(items),
        "total": total_matches,
        "total_matches": total_matches,
        "limit": clean_limit,
        "include_unsupported": bool(include_unsupported),
        "coverage_evaluated": False,
        "quote_requests_issued": 0,
        "bar_requests_issued": 0,
        "items": items,
        "as_of": _utc_iso(),
        "duration_ms": round((time.perf_counter() - started) * 1000.0, 2),
    }


def search_catalog_entries(
    entries: Sequence[Mapping[str, Any]],
    query: str,
    *,
    market: Optional[str] = None,
    limit: int = 20,
    include_unsupported: bool = True,
) -> Dict[str, Any]:
    """Search an already-built catalog (used by external private-data verification)."""
    raw_query = _validate_query(query)
    query_key = _norm(raw_query)
    market_filter = _normalize_market_filter(market)
    clean_limit = _clamp_int(limit, 20, 1, MAX_SEARCH_LIMIT)
    ranked: List[Tuple[int, int, Tuple[int, str], Dict[str, Any], List[str]]] = []
    for entry in entries:
        if market_filter and entry.get("market_code") != market_filter:
            continue
        if not include_unsupported and entry.get("support_status") != SUPPORT_SUPPORTED:
            continue
        score, fields = _match_entry(entry, query_key)
        if score:
            ranked.append(
                (
                    -score,
                    0 if entry.get("support_status") == SUPPORT_SUPPORTED else 1,
                    _market_sort_key(entry.get("market_code") or "UNKNOWN"),
                    entry,
                    fields,
                )
            )
    ranked.sort(key=lambda item: (item[0], item[1], item[2], item[3]["canonical_symbol"]))
    items = []
    for neg_score, _, _, entry, fields in ranked[:clean_limit]:
        result = _clean_public_entry(entry)
        result["symbol"] = entry.get("canonical_symbol")
        result["market"] = entry.get("market_code")
        result["reason_zh"] = entry.get("support_reason_zh") or None
        result["supported"] = entry.get("support_status") == SUPPORT_SUPPORTED
        result["relevance"] = -neg_score
        result["matched_fields"] = fields
        items.append(result)
    return {
        "query": raw_query,
        "normalized_query": query_key,
        "market_filter": market_filter,
        "count": len(items),
        "total": len(ranked),
        "total_matches": len(ranked),
        "items": items,
    }


def _public_evidence_source_allowed(
    source: Optional[str],
    *,
    market: Optional[str],
    capability_kind: str = "quotes",
) -> bool:
    raw = str(source or "").strip()
    if not raw or raw.upper() == "USER_IMPORTED":
        return False
    return stored_source_allowed(
        raw,
        market=market,
        capability_kind=capability_kind,
        operation=AccessOperation.PUBLIC_DISPLAY.value,
    )


def _load_quote_evidence(
    symbols: Sequence[str],
    *,
    now: datetime,
    public_only: bool = False,
    markets: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    evidence: Dict[str, Dict[str, Any]] = {}
    source_state = {
        "source_id": "stock_quotes",
        "label_zh": "本地最新报价快照",
        "available": True,
        "checked_at": now.isoformat(),
        "error": None,
    }
    clean_symbols = _unique_strings(symbols, limit=80)
    if not clean_symbols:
        return {"items": evidence, "source": source_state}
    try:
        ensure_market_tables()
        db = SessionLocal()
        try:
            for start in range(0, len(clean_symbols), 500):
                chunk = clean_symbols[start : start + 500]
                rows = db.query(StockQuote).filter(StockQuote.symbol.in_(chunk)).all()
                for row in rows:
                    symbol_key = str(row.symbol or "").upper()
                    if not symbol_key:
                        continue
                    if public_only and not _public_evidence_source_allowed(
                        row.source,
                        market=(markets or {}).get(symbol_key),
                    ):
                        continue
                    price = _finite_positive(row.price)
                    if price is None:
                        continue
                    quality = _text(row.quality_status, 32).upper() or "UNAVAILABLE"
                    if quality not in QUOTE_FRESHNESS_ALLOWED_QUALITY_STATUSES:
                        continue
                    updated_at = _db_iso(row.updated_at)
                    age_seconds: Optional[float] = None
                    if row.updated_at is not None:
                        try:
                            stamp = row.updated_at
                            if stamp.tzinfo is None:
                                stamp = stamp.replace(tzinfo=timezone.utc)
                            age_seconds = max(0.0, (now - stamp.astimezone(timezone.utc)).total_seconds())
                        except Exception:
                            age_seconds = None
                    evidence[symbol_key] = {
                        "available": True,
                        "canonical_symbol": symbol_key,
                        "price": price,
                        "currency": _text(row.currency, 16),
                        "exchange": _text(row.exchange, 32),
                        "quality_status": quality,
                        "source": _text(row.source, 64) or "stock_quotes",
                        "updated_at": updated_at,
                        "age_seconds": round(age_seconds, 1) if age_seconds is not None else None,
                        "provenance_source": "stock_quotes",
                    }
        finally:
            db.close()
    except Exception as exc:
        source_state["available"] = False
        source_state["error"] = f"{type(exc).__name__}: {str(exc)[:180]}"
    return {"items": evidence, "source": source_state}


def _manifest_files_present(row: ParquetSnapshotManifest, root: Path) -> bool:
    try:
        partitions = json.loads(row.partition_files_json or "[]")
    except Exception:
        partitions = []
    if isinstance(partitions, list) and partitions:
        if all((root / str(rel)).is_file() for rel in partitions):
            return True
    immutable = _text(row.immutable_snapshot_relpath, 512)
    return bool(immutable and (root / immutable).is_file())


def _history_source_rows(
    db: Any,
    symbols: Sequence[str],
    *,
    public_only: bool = False,
    markets: Optional[Mapping[str, str]] = None,
) -> Dict[str, Dict[str, Any]]:
    output: Dict[str, Dict[str, Any]] = {}
    for start in range(0, len(symbols), 500):
        chunk = symbols[start : start + 500]
        aggregate_rows = (
            db.query(
                HistoricalBar.symbol,
                func.count(func.distinct(HistoricalBar.date)),
                func.min(HistoricalBar.date),
                func.max(HistoricalBar.date),
                func.max(HistoricalBar.updated_at),
            )
            .filter(
                HistoricalBar.symbol.in_(chunk),
                HistoricalBar.close > 0,
                HistoricalBar.date != "",
            )
            .group_by(HistoricalBar.symbol)
            .all()
        )
        source_rows = (
            db.query(
                HistoricalBar.symbol,
                HistoricalBar.source,
                func.count(func.distinct(HistoricalBar.date)),
            )
            .filter(
                HistoricalBar.symbol.in_(chunk),
                HistoricalBar.close > 0,
                HistoricalBar.date != "",
            )
            .group_by(HistoricalBar.symbol, HistoricalBar.source)
            .all()
        )
        sources_by_symbol: Dict[str, Counter] = defaultdict(Counter)
        for symbol, source, count in source_rows:
            symbol_key = str(symbol or "").upper()
            if symbol_key:
                sources_by_symbol[symbol_key][_text(source, 64) or "historical_bars"] += int(count or 0)
        for symbol, bar_count, first_date, last_date, updated_at in aggregate_rows:
            symbol_key = str(symbol or "").upper()
            if not symbol_key:
                continue
            provider_sources = sorted(sources_by_symbol.get(symbol_key, Counter()).keys())
            if public_only:
                provider_sources = [
                    source_name
                    for source_name in provider_sources
                    if _public_evidence_source_allowed(
                        source_name,
                        market=(markets or {}).get(symbol_key),
                        capability_kind="bars",
                    )
                ]
                if not provider_sources:
                    continue
                allowed_row = (
                    db.query(
                        func.count(func.distinct(HistoricalBar.date)),
                        func.min(HistoricalBar.date),
                        func.max(HistoricalBar.date),
                        func.max(HistoricalBar.updated_at),
                    )
                    .filter(
                        HistoricalBar.symbol == symbol,
                        HistoricalBar.source.in_(provider_sources),
                        HistoricalBar.close > 0,
                        HistoricalBar.date != "",
                    )
                    .one()
                )
                bar_count, first_date, last_date, updated_at = allowed_row
            output[symbol_key] = {
                "available": True,
                "bar_count": int(bar_count or 0),
                "first_date": str(first_date or "")[:10] or None,
                "last_date": str(last_date or "")[:10] or None,
                "source_id": "historical_bars",
                "storage_source": "historical_bars",
                "source": provider_sources[0] if provider_sources else "historical_bars",
                "provider_sources": provider_sources,
                "observed_at": _db_iso(updated_at),
                "allow_formal_signals": None,
            }
    return output


def _load_history_evidence(
    symbols: Sequence[str],
    *,
    now: datetime,
    public_only: bool = False,
    markets: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    evidence: Dict[str, Dict[str, Any]] = {}
    source_states = [
        {
            "source_id": "historical_bars",
            "label_zh": "本地历史日线表",
            "available": True,
            "checked_at": now.isoformat(),
            "error": None,
        },
        {
            "source_id": "local_market_store",
            "label_zh": "本地 Parquet 日线快照",
            "available": True,
            "checked_at": now.isoformat(),
            "error": None,
        },
    ]
    clean_symbols = _unique_strings(symbols, limit=80)
    if not clean_symbols:
        return {"items": evidence, "sources": source_states}

    try:
        ensure_market_tables()
        db = SessionLocal()
        try:
            evidence.update(
                _history_source_rows(
                    db,
                    clean_symbols,
                    public_only=public_only,
                    markets=markets,
                )
            )
        finally:
            db.close()
    except Exception as exc:
        source_states[0]["available"] = False
        source_states[0]["error"] = f"{type(exc).__name__}: {str(exc)[:180]}"

    try:
        ensure_market_tables()
        root = local_market_store.resolve_parquet_root()
        wanted_symbols = {symbol.upper() for symbol in clean_symbols}
        db = SessionLocal()
        try:
            rows = (
                db.query(ParquetSnapshotManifest)
                .filter(
                    ParquetSnapshotManifest.interval == "1d",
                    ParquetSnapshotManifest.is_latest.is_(True),
                )
                .all()
            )
        finally:
            db.close()
        for row in rows:
            symbol_key = str(row.symbol or "").upper()
            if not symbol_key or symbol_key not in wanted_symbols:
                continue
            if public_only and not _public_evidence_source_allowed(
                row.source_id,
                market=(markets or {}).get(symbol_key),
                capability_kind="bars",
            ):
                continue
            if not _manifest_files_present(row, root):
                continue
            candidate = {
                "available": True,
                "bar_count": int(row.row_count or 0),
                "first_date": _text(row.bar_start_utc, 40)[:10] or None,
                "last_date": _text(row.bar_end_utc, 40)[:10] or None,
                "source_id": _text(row.source_id, 64) or "local_market_store",
                "storage_source": "local_market_store",
                "source": _text(row.source_id, 64) or "local_market_store",
                "provider_sources": [_text(row.source_id, 64) or "local_market_store"],
                "observed_at": _text(row.fetched_at_utc, 48) or None,
                "allow_formal_signals": bool(row.allow_formal_signals),
                "quality": _text(row.quality, 32),
            }
            existing = evidence.get(symbol_key)
            if existing is None:
                evidence[symbol_key] = candidate
                continue
            existing_alternates = list(existing.get("alternate_sources") or [])
            if candidate["bar_count"] > int(existing.get("bar_count") or 0):
                candidate["alternate_sources"] = [
                    *existing_alternates,
                    {
                        "source_id": existing.get("source_id"),
                        "storage_source": existing.get("storage_source"),
                        "bar_count": existing.get("bar_count"),
                        "last_date": existing.get("last_date"),
                    },
                ]
                evidence[symbol_key] = candidate
            else:
                existing["alternate_sources"] = [
                    *existing_alternates,
                    {
                        "source_id": candidate.get("source_id"),
                        "storage_source": candidate.get("storage_source"),
                        "bar_count": candidate.get("bar_count"),
                        "last_date": candidate.get("last_date"),
                    },
                ]
    except Exception as exc:
        source_states[1]["available"] = False
        source_states[1]["error"] = f"{type(exc).__name__}: {str(exc)[:180]}"

    return {"items": evidence, "sources": source_states}


def _empty_level(code: str) -> Dict[str, Any]:
    return {
        "level": code,
        "label_zh": {
            "A": "目录收录",
            "B": "最新报价可查",
            "C": f">={MIN_ANALYSIS_BARS} 根真实日线可分析",
            "D": "模拟准入",
        }[code],
        "definition_zh": LEVEL_DEFINITIONS[code],
        "numerator": 0,
        "denominator": 0,
        "eligible_numerator": 0,
        "eligible_denominator": 0,
        "exclusion_counts": Counter(),
        "source_numerator": 0,
        "source_denominator": 0,
        "source_eligible_numerator": 0,
        "source_eligible_denominator": 0,
        "source_exclusion_counts": Counter(),
    }


def _add_level(
    stats: Dict[str, Dict[str, Any]],
    code: str,
    *,
    passed: bool,
    eligible: bool,
    source_row_count: int,
    exclusion_code: Optional[str] = None,
) -> None:
    stat = stats[code]
    clean_source_rows = max(0, int(source_row_count or 0))
    stat["denominator"] += 1
    if eligible:
        stat["eligible_denominator"] += 1
    if clean_source_rows:
        stat["source_denominator"] += clean_source_rows
        if eligible:
            stat["source_eligible_denominator"] += clean_source_rows
    if passed:
        stat["numerator"] += 1
        if eligible:
            stat["eligible_numerator"] += 1
        if clean_source_rows:
            stat["source_numerator"] += clean_source_rows
            if eligible:
                stat["source_eligible_numerator"] += clean_source_rows
    elif exclusion_code:
        stat["exclusion_counts"][exclusion_code] += 1
        if clean_source_rows:
            stat["source_exclusion_counts"][exclusion_code] += clean_source_rows


def _finalize_levels(stats: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    output: Dict[str, Dict[str, Any]] = {}
    for code in ("A", "B", "C", "D"):
        stat = stats[code]
        denominator = stat["denominator"]
        eligible_denominator = stat["eligible_denominator"]
        stat["coverage_pct"] = (
            round(stat["numerator"] / denominator * 100.0, 4) if denominator else None
        )
        stat["eligible_coverage_pct"] = (
            round(stat["eligible_numerator"] / eligible_denominator * 100.0, 4)
            if eligible_denominator
            else None
        )
        source_denominator = stat["source_denominator"]
        source_eligible_denominator = stat["source_eligible_denominator"]
        stat["source_coverage_pct"] = (
            round(stat["source_numerator"] / source_denominator * 100.0, 4)
            if source_denominator
            else None
        )
        stat["source_eligible_coverage_pct"] = (
            round(
                stat["source_eligible_numerator"] / source_eligible_denominator * 100.0,
                4,
            )
            if source_eligible_denominator
            else None
        )
        stat["exclusion_counts"] = dict(sorted(stat["exclusion_counts"].items()))
        stat["source_exclusion_counts"] = dict(
            sorted(stat["source_exclusion_counts"].items())
        )
        output[code] = stat
    return output


def _quote_for_entry(entry: Mapping[str, Any], quotes: Mapping[str, Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    for code in (
        entry.get("canonical_symbol"),
        entry.get("source_code"),
        *(entry.get("source_codes") or []),
    ):
        key = str(code or "").upper()
        if key and key in quotes:
            return quotes[key]
    return None


def _quote_with_freshness(
    quote: Optional[Mapping[str, Any]],
    entry: Mapping[str, Any],
    *,
    now: datetime,
) -> Optional[Dict[str, Any]]:
    if quote is None:
        return None
    enriched = dict(quote)
    market_code = str(entry.get("market_code") or "UNKNOWN").upper()
    if market_code not in {"US", "HK", "CN", "CRYPTO"}:
        enriched.update(
            {
                "fresh": False,
                "freshness_status": "STALE",
                "freshness_reason_zh": "该市场尚未接入可核验的交易状态与报价新鲜度日历。",
                "last_valid_at": quote.get("updated_at") or quote.get("observed_at"),
                "freshness_age_seconds": quote.get("age_seconds"),
                "freshness_max_age_seconds": None,
                "session_status": "UNSUPPORTED_MARKET",
            }
        )
        return enriched
    freshness = assess_quote_freshness(
        market_code,
        quote.get("updated_at") or quote.get("observed_at") or quote.get("last_valid_at"),
        now_utc=now,
        quality_status=quote.get("quality_status"),
    )
    enriched.update(
        {
            "fresh": bool(freshness.get("fresh")),
            "freshness_status": freshness.get("status"),
            "freshness_reason_zh": freshness.get("reason_zh"),
            "last_valid_at": freshness.get("last_valid_at"),
            "freshness_age_seconds": freshness.get("age_seconds"),
            "freshness_max_age_seconds": freshness.get("max_age_seconds"),
            "session_status": freshness.get("session_status"),
        }
    )
    if quote.get("updated_at") is None and freshness.get("updated_at"):
        enriched["updated_at"] = freshness.get("updated_at")
    return enriched


def _history_for_entry(
    entry: Mapping[str, Any], histories: Mapping[str, Mapping[str, Any]]
) -> Optional[Mapping[str, Any]]:
    for code in (
        entry.get("canonical_symbol"),
        entry.get("source_code"),
        *(entry.get("source_codes") or []),
    ):
        key = str(code or "").upper()
        if key and key in histories:
            return histories[key]
    return None


def _level_decision(
    entry: Mapping[str, Any],
    quote: Optional[Mapping[str, Any]],
    history: Optional[Mapping[str, Any]],
) -> Dict[str, Any]:
    support_ok = entry.get("support_status") == SUPPORT_SUPPORTED
    support_reason = entry.get("quote_route_reason_zh") or _support_gate_reason(entry)

    quote_is_fresh = bool(quote is not None and quote.get("fresh"))
    level_b = (
        support_ok
        and bool(entry.get("quote_route_eligible"))
        and quote is not None
        and quote_is_fresh
    )
    b_last_valid_at = (
        _text(quote.get("last_valid_at") or quote.get("updated_at"), 80)
        if quote is not None
        else ""
    )
    if not support_ok:
        b_code = "SUPPORT_GATE"
        b_reason = support_reason
    elif not entry.get("quote_route_eligible"):
        b_code = "QUOTE_ROUTE_UNAVAILABLE"
        b_reason = _text(entry.get("quote_route_reason_zh"), 180)
    elif quote is None:
        b_code = "QUOTE_SNAPSHOT_MISSING"
        b_reason = "本地没有可核验的成功报价快照；本次覆盖扫描未代发网络行情请求。"
    elif not quote_is_fresh:
        freshness = str(quote.get("freshness_status") or "STALE").upper()
        b_code = (
            "QUOTE_EXPIRED"
            if freshness == QUOTE_FRESHNESS_EXPIRED
            else "QUOTE_STALE"
        )
        b_reason = _text(quote.get("freshness_reason_zh"), 180) or (
            "报价已过期，不计入当前报价覆盖。"
            if freshness == QUOTE_FRESHNESS_EXPIRED
            else "报价不满足当前市场交易状态的新鲜度要求。"
        )
    else:
        b_code = ""
        b_reason = ""

    bar_count = int((history or {}).get("bar_count") or 0)
    level_c = (
        support_ok
        and bool(entry.get("analysis_route_eligible"))
        and bar_count >= MIN_ANALYSIS_BARS
    )
    if not support_ok:
        c_code = "SUPPORT_GATE"
        c_reason = _text(entry.get("analysis_route_reason_zh"), 180) or _support_gate_reason(entry)
    elif not entry.get("analysis_route_eligible"):
        c_code = "HISTORY_ROUTE_UNAVAILABLE"
        c_reason = _text(entry.get("analysis_route_reason_zh"), 180)
    elif history is None or bar_count <= 0:
        c_code = "HISTORY_UNAVAILABLE"
        c_reason = "本地没有可核验的日线数据；本次覆盖扫描未向供应商拉取历史行情。"
    elif bar_count < MIN_ANALYSIS_BARS:
        c_code = "HISTORY_BELOW_MIN_BARS"
        c_reason = f"本地真实日线只有 {bar_count} 根，少于分析所需的 {MIN_ANALYSIS_BARS} 根。"
    else:
        c_code = ""
        c_reason = ""

    level_d = (
        bool(entry.get("simulation_route_eligible"))
        and level_b
        and level_c
    )
    if not support_ok:
        d_code = "SUPPORT_GATE"
        d_reason = _text(entry.get("simulation_route_reason_zh"), 180) or _support_gate_reason(entry)
    elif not entry.get("simulation_route_eligible"):
        d_code = "SIMULATION_ROUTE_UNAVAILABLE"
        d_reason = _text(entry.get("simulation_route_reason_zh"), 180)
    elif not level_b:
        d_code = (
            "PREREQUISITE_QUOTE_MISSING"
            if quote is None
            else "PREREQUISITE_QUOTE_NOT_FRESH"
        )
        d_reason = b_reason
    elif not level_c:
        d_code = "PREREQUISITE_HISTORY_MISSING"
        d_reason = c_reason
    else:
        d_code = ""
        d_reason = ""

    highest = "A"
    if level_b:
        highest = "B"
    if level_c:
        highest = "C"
    if level_d:
        highest = "D"
    return {
        "levels": {"A": True, "B": level_b, "C": level_c, "D": level_d},
        "highest_level": highest,
        "exclusions": {
            "B": (
                {
                    "code": b_code,
                    "reason_zh": b_reason,
                    "last_valid_at": b_last_valid_at or None,
                }
                if not level_b
                else None
            ),
            "C": {"code": c_code, "reason_zh": c_reason} if not level_c else None,
            "D": (
                {
                    "code": d_code,
                    "reason_zh": d_reason,
                    "last_valid_at": b_last_valid_at or None,
                }
                if not level_d
                else None
            ),
        },
    }


def _catalog_item_output(
    entry: Mapping[str, Any],
    decision: Mapping[str, Any],
    quote: Optional[Mapping[str, Any]],
    history: Optional[Mapping[str, Any]],
    *,
    observed_at: str,
) -> Dict[str, Any]:
    result = _clean_public_entry(entry)
    quote_evidence = dict(quote) if quote is not None else {
        "available": False,
        "source": "stock_quotes",
        "observed_at": observed_at,
    }
    if quote_evidence.get("available") and not quote_evidence.get("observed_at"):
        quote_evidence["observed_at"] = quote_evidence.get("updated_at") or observed_at
    result.update(
        {
            "source_identity": bool(entry.get("source_identity")),
            "source_market": entry.get("source_market"),
            "directory_groups": list(entry.get("groups") or []),
            "levels": decision["levels"],
            "highest_level": decision["highest_level"],
            "exclusions": decision["exclusions"],
            "evidence": {
                "catalog": {
                    "included": True,
                    "source": entry.get("catalog_source"),
                    "origins": list(entry.get("catalog_origins") or []),
                    "observed_at": observed_at,
                },
                "quote": quote_evidence,
                "history": dict(history) if history is not None else {
                    "available": False,
                    "bar_count": 0,
                    "source": "local_history",
                    "observed_at": observed_at,
                },
                "simulation": {
                    "eligible": bool(entry.get("simulation_route_eligible")),
                    "source": "local_paper",
                    "reason_zh": entry.get("simulation_route_reason_zh"),
                    "observed_at": observed_at,
                },
            },
        }
    )
    return result


def get_coverage(
    *,
    public_only: bool,
    market: Optional[str] = None,
    include_items: bool = True,
    limit: int = MAX_COVERAGE_ITEMS,
) -> Dict[str, Any]:
    """Return A/B/C/D coverage with real numerators, denominators and per-item reasons."""
    started = time.perf_counter()
    now = _utc_now()
    observed_at = now.isoformat()
    market_filter = _normalize_market_filter(market)
    clean_limit = _clamp_int(limit, MAX_COVERAGE_ITEMS, 1, MAX_COVERAGE_ITEMS)
    catalog = load_catalog(public_only)
    entries = [
        entry
        for entry in catalog["entries"]
        if not market_filter or entry.get("market_code") == market_filter
    ]
    symbols = _unique_strings(
        [
            code
            for entry in entries
            for code in (
                entry.get("canonical_symbol"),
                entry.get("source_code"),
                *(entry.get("source_codes") or []),
            )
        ],
        limit=80,
    )
    symbol_markets: Dict[str, str] = {}
    for entry in entries:
        market_code = str(entry.get("market_code") or "UNKNOWN").upper()
        for code in (
            entry.get("canonical_symbol"),
            entry.get("source_code"),
            *(entry.get("source_codes") or []),
        ):
            key = str(code or "").upper()
            if key:
                symbol_markets.setdefault(key, market_code)
    if public_only:
        quote_result = _load_quote_evidence(
            symbols,
            now=now,
            public_only=True,
            markets=symbol_markets,
        )
        history_result = _load_history_evidence(
            symbols,
            now=now,
            public_only=True,
            markets=symbol_markets,
        )
    else:
        quote_result = _load_quote_evidence(symbols, now=now)
        history_result = _load_history_evidence(symbols, now=now)
    quote_map = quote_result["items"]
    history_map = history_result["items"]

    overall_stats = {code: _empty_level(code) for code in ("A", "B", "C", "D")}
    market_stats: Dict[str, Dict[str, Dict[str, Any]]] = {}
    source_market_counts: Dict[str, Counter] = defaultdict(Counter)
    market_source_identity_counts: Dict[str, int] = defaultdict(int)
    market_additional_counts: Dict[str, int] = defaultdict(int)
    item_outputs: List[Dict[str, Any]] = []

    for entry in entries:
        market_code = entry.get("market_code") or "UNKNOWN"
        stats = market_stats.setdefault(
            market_code, {code: _empty_level(code) for code in ("A", "B", "C", "D")}
        )
        source_market = entry.get("source_market") or "UNKNOWN"
        source_market_counts[market_code][source_market] += 1
        source_identity = bool(entry.get("source_identity"))
        source_row_count = (
            max(1, int(entry.get("source_row_count") or 1))
            if source_identity
            else 0
        )
        if source_row_count:
            market_source_identity_counts[market_code] += source_row_count
        else:
            market_additional_counts[market_code] += 1
        quote = _quote_with_freshness(
            _quote_for_entry(entry, quote_map),
            entry,
            now=now,
        )
        history = _history_for_entry(entry, history_map)
        decision = _level_decision(entry, quote, history)
        levels = decision["levels"]
        exclusions = decision["exclusions"]

        _add_level(
            overall_stats,
            "A",
            passed=True,
            eligible=True,
            source_row_count=source_row_count,
        )
        _add_level(
            overall_stats,
            "B",
            passed=levels["B"],
            eligible=bool(entry.get("quote_route_eligible")),
            source_row_count=source_row_count,
            exclusion_code=(exclusions["B"] or {}).get("code"),
        )
        _add_level(
            overall_stats,
            "C",
            passed=levels["C"],
            eligible=bool(entry.get("analysis_route_eligible")),
            source_row_count=source_row_count,
            exclusion_code=(exclusions["C"] or {}).get("code"),
        )
        _add_level(
            overall_stats,
            "D",
            passed=levels["D"],
            eligible=bool(entry.get("simulation_route_eligible")),
            source_row_count=source_row_count,
            exclusion_code=(exclusions["D"] or {}).get("code"),
        )

        _add_level(
            stats,
            "A",
            passed=True,
            eligible=True,
            source_row_count=source_row_count,
        )
        _add_level(
            stats,
            "B",
            passed=levels["B"],
            eligible=bool(entry.get("quote_route_eligible")),
            source_row_count=source_row_count,
            exclusion_code=(exclusions["B"] or {}).get("code"),
        )
        _add_level(
            stats,
            "C",
            passed=levels["C"],
            eligible=bool(entry.get("analysis_route_eligible")),
            source_row_count=source_row_count,
            exclusion_code=(exclusions["C"] or {}).get("code"),
        )
        _add_level(
            stats,
            "D",
            passed=levels["D"],
            eligible=bool(entry.get("simulation_route_eligible")),
            source_row_count=source_row_count,
            exclusion_code=(exclusions["D"] or {}).get("code"),
        )

        if include_items:
            item_outputs.append(
                _catalog_item_output(
                    entry,
                    decision,
                    quote,
                    history,
                    observed_at=observed_at,
                )
            )

    by_market: Dict[str, Any] = {}
    for market_code in sorted(market_stats, key=_market_sort_key):
        by_market[market_code] = {
            "market_code": market_code,
            "market_label_zh": _market_label(market_code),
            "catalog_count": market_stats[market_code]["A"]["denominator"],
            "source_identity_count": market_source_identity_counts[market_code],
            "additional_catalog_count": market_additional_counts[market_code],
            "source_market_counts": dict(sorted(source_market_counts[market_code].items())),
            "levels": _finalize_levels(market_stats[market_code]),
        }

    source_status = [
        {
            "source_id": catalog["catalog_source"],
            "label_zh": "公开内置证券目录" if public_only else "个人自选与分组目录",
            "available": catalog["catalog_available"],
            "checked_at": observed_at,
            "updated_at": catalog.get("catalog_updated_at"),
            "error": catalog["catalog_error"],
        },
        quote_result["source"],
        *history_result["sources"],
        {
            "source_id": "classify_instrument",
            "label_zh": "统一证券身份门禁",
            "available": True,
            "checked_at": observed_at,
            "error": None,
        },
        {
            "source_id": "local_paper",
            "label_zh": "内置本地模拟盘",
            "available": True,
            "checked_at": observed_at,
            "markets": sorted(SIMULATION_SUPPORTED_MARKET_CODES),
            "instrument_types": sorted(SIMULATION_SUPPORTED_INSTRUMENT_TYPES),
            "error": None,
        },
    ]

    item_outputs.sort(
        key=lambda item: (
            MARKET_SORT_ORDER.get(item.get("market_code") or "UNKNOWN", 50),
            item.get("canonical_symbol") or "",
        )
    )
    source_errors = [
        {
            "source_id": source["source_id"],
            "error": source["error"],
        }
        for source in source_status
        if source.get("error")
    ]
    return {
        "as_of": observed_at,
        "scope": catalog["scope"],
        "catalog_source": catalog["catalog_source"],
        "catalog_persisted": catalog["catalog_persisted"],
        "catalog_updated_at": catalog.get("catalog_updated_at"),
        "market_filter": market_filter,
        "catalog_count": len(entries),
        "source_identity_count": sum(market_source_identity_counts.values()),
        "additional_catalog_count": sum(market_additional_counts.values()),
        "levels": _finalize_levels(overall_stats),
        "by_market": by_market,
        "definitions_zh": dict(LEVEL_DEFINITIONS),
        "source_status": source_status,
        "source_errors": source_errors,
        "quote_requests_issued": 0,
        "bar_requests_issued": 0,
        "items_included": bool(include_items),
        "item_count": len(item_outputs),
        "items_returned": min(len(item_outputs), clean_limit) if include_items else 0,
        "limit": clean_limit,
        "items": item_outputs[:clean_limit] if include_items else [],
        "duration_ms": round((time.perf_counter() - started) * 1000.0, 2),
    }
